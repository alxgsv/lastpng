"""Rebuild the 62-input teacher from the PNG corpus and fixed row origins."""

import argparse
import csv
import hashlib
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from images import (
    HERE,
    ROOT,
    Image,
    build_backend,
    compressed_size,
    model_features,
    row_design,
    student_features,
)
from optim import distill, fit_initial, fit_rows, score, update


def observations(im, net, rows, extra=None, centered=True):
    """Change one action and let the same policy finish the stream from that point."""
    base, filters, trace = im.run(net, capture=True, extra=extra)
    target = np.empty((len(rows), 5))
    for i, y in enumerate(rows):
        sizes = np.array(
            [
                base
                if f == filters[y]
                else im.run(net, forced=y, action=f, extra=extra)[0]
                for f in range(5)
            ]
        )
        target[i] = (sizes - (sizes.min() if centered else base)) / im.stride
    x = trace[rows]
    if extra is not None:
        x = np.concatenate((x, extra[rows]), axis=2)
    return x, target


def build(corpus, work, pool):
    with (HERE / "origins.csv").open() as source:
        origins = {}
        for row in csv.DictReader(source):
            origins.setdefault(row["stage"], []).append(
                (corpus / row["path"], np.fromstring(row["rows"], dtype=int, sep=" "))
            )

    initial = [(Image(path), rows) for path, rows in origins["initial"]]
    labels = list(
        pool.map(
            lambda item: observations(item[0], None, item[1], centered=False), initial
        )
    )
    net = fit_initial(labels)

    windows = []
    for path, starts in origins["window"]:
        im = Image(path)
        depth, color = im.path.read_bytes()[24:26]
        bpp = (depth * {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color] + 7) // 8
        crops = []
        for start in starts:
            none = np.ascontiguousarray(im.planes[start : start + 64, 0])
            crops.append(
                Image(
                    im.path,
                    (none.tobytes(), none[:, 1:].tobytes(), im.stride, bpp, len(none)),
                )
            )
        windows.append(crops)
    rng = np.random.default_rng(5122)
    mean = np.zeros(net.size)
    variance = mean.copy()
    step = 0
    for epoch in range(3):

        def uncertain(job):
            im, start = job
            _, _, x = im.run(net, capture=True)
            top = np.partition(score(x, net), 1, axis=1)[:, :2]
            margin = top[:, 1] - top[:, 0]
            y = (start + np.roll(margin, -start).argmin()) % im.h
            xx, yy = observations(im, net, [y], centered=False)
            return xx[0], yy[0]

        jobs = []
        for crops in windows:
            for j in range(len(crops)):
                im = crops[(j + epoch) % len(crops)]
                jobs.append((im, int(rng.integers(im.h))))
        step = update(net, mean, variance, step, list(pool.map(uncertain, jobs)), rng)
    del windows, initial

    def collect(item):
        path, rows = item
        im = Image(path)
        features = model_features(im)
        if stage == "wide":
            x, y = observations(im, net, rows)
            return np.concatenate((x, features[rows]), axis=2), y
        return observations(im, net, rows, features)

    all_x, all_y = [], []
    for stage in ("wide", "round1", "round2"):
        print("Collecting", stage, flush=True)
        records = list(pool.map(collect, origins[stage]))
        x, y = map(np.concatenate, zip(*records))
        if stage == "wide":
            net = np.r_[net[:-48], np.zeros(6 * 24, net.dtype), net[-48:]]
            mean = np.zeros(net.size)
            variance = mean.copy()
            rng = np.random.default_rng(5121)
            step = 0
            for _ in range(4):
                step = update(
                    net,
                    mean,
                    variance,
                    step,
                    list(zip(x, y)),
                    rng,
                    slice(47 * 24, 53 * 24),
                )
        else:
            all_x.append(x)
            all_y.append(y)
            net = fit_rows(
                net, np.concatenate(all_x), np.concatenate(all_y), int(stage[-1])
            )

    rng = np.random.default_rng(905)
    projection = rng.normal(0, 0.35, (96, 96))
    bias = rng.uniform(-1, 1, 96)

    def band_targets(path):
        """Accumulate the per-image ridge regression terms for the band correction."""
        im = Image(path)
        feat = model_features(im)
        rules = np.column_stack(
            (np.zeros(im.h, int), np.ones(im.h, int), feat[:, :, :3].argmin(axis=1))
        )
        rules[~im.planes[:, 0, 1:].any(axis=1), 2:] = 0
        target = np.empty(im.h, np.uint8)
        for start in range(0, im.h, 32):
            ys = np.arange(start, min(start + 32, im.h))
            target[ys] = min(
                rules[ys].T, key=lambda f: compressed_size(im.planes[ys, f].tobytes())
            )
        design = row_design(im, feat, projection, bias)
        return (1 / im.h) * (design.T @ design), (1 / im.h) * (
            design.T @ np.eye(5)[target]
        )

    paths = [path for path, _ in origins["round1"]]
    gram, target = map(sum, zip(*pool.map(band_targets, paths)))
    coef = np.linalg.solve(gram + 0.1 * np.eye(len(gram)), target)

    def distillation_targets(path):
        im = Image(path)
        feat = student_features(im, model_features(im))
        correction = np.ascontiguousarray(
            -(row_design(im, feat[:, :, :6], projection, bias) @ coef), np.float32
        )
        _, _, trace = im.run(
            net,
            capture=True,
            extra=np.ascontiguousarray(feat[:, :, :6]),
            correction=correction,
        )
        x = np.concatenate((trace, feat), axis=2)
        target = score(x[:, :, :53], net) + correction
        n = min(im.h, 256)
        ys = (2 * np.arange(n) + 1) * im.h // (2 * n)
        return x[ys], target[ys]

    x, y = map(np.concatenate, zip(*pool.map(distillation_targets, paths)))
    path = work / "teacher.f32le"
    distill(net, x, y).astype("<f4").tofile(path)
    print(path, hashlib.sha256(path.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus")
    parser.add_argument("--output", type=Path, default=HERE.parent / "work")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(args.workers) as pool:
        build_backend(Path(tmp))
        build(args.corpus.resolve(), args.output, pool)
