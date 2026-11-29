"""Collect teacher inputs and 32-row compression targets from the corpus."""

import argparse
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from encoder import HERE, ROOT, build, split


def band_targets(filters, costs):
    height = len(filters)
    count = min(height, 192)
    rows = (2 * np.arange(count) + 1) * height // (2 * count)
    bands = rows // 32
    cost_per_row = costs[bands] / np.minimum(32, height - 32 * bands)[:, None]
    candidates = filters[rows]
    winners = np.argmin(cost_per_row, axis=1)
    labels = candidates[np.arange(count), winners]
    alternative = np.where(candidates != labels[:, None], cost_per_row, np.inf).min(
        axis=1
    )
    gap = np.where(np.isfinite(alternative), alternative - cost_per_row.min(axis=1), 0)
    return labels, np.minimum(40, gap) * height / count


def prepare(corpus, output, teacher):
    examples, labels, importance, replay = [], [], [], []
    encoder = build()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for phase in ("train", "replay"):
            for row in split(phase):
                with tempfile.TemporaryDirectory(dir=root) as dest:
                    dest = Path(dest)
                    subprocess.run(
                        [encoder, phase, teacher, corpus / row["path"]],
                        cwd=dest,
                        stdout=subprocess.DEVNULL,
                        check=True,
                    )
                    x = np.fromfile(dest / "features.bin", dtype="<f4").reshape(
                        -1, 5, 64
                    )
                    if phase == "replay":
                        replay.append(x)
                        continue
                    filters = np.fromfile(dest / "filters.bin", dtype=np.uint8).reshape(
                        -1, 5
                    )
                    costs = np.fromfile(dest / "costs.bin", dtype="<u4").reshape(-1, 5)
                    target, weight = band_targets(filters, costs)
                    if len(target) != len(x):
                        raise ValueError(f"sample count mismatch for {row['path']}")
                    examples.append(x)
                    labels.append(target)
                    importance.append(weight)
    weight = np.concatenate(importance)
    output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        output,
        features=np.concatenate(examples),
        labels=np.concatenate(labels),
        importance=weight / weight.mean(),
        replay=np.concatenate(replay),
    )
    print(
        f"{len(weight)} labeled rows, {sum(map(len, replay))} replay rows -> {output}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus")
    parser.add_argument("--output", type=Path, default=HERE / "work/rows.npz")
    parser.add_argument("--teacher", type=Path, default=HERE / "work/teacher.f32le")
    args = parser.parse_args()
    prepare(args.corpus.resolve(), args.output, args.teacher.resolve())
