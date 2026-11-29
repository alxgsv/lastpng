"""Color inputs for the native PNG residual model, in their training order."""

import struct
from pathlib import Path

import numpy as np


types = (0, 2, 3, 4, 6)
depths = (1, 2, 4, 8, 16)
stats = (
    "nonopaque_fraction",
    "visible_rgb_log2_count_over_24",
    "pearson_rg",
    "pearson_rb",
    "pearson_gb",
)
names = (
    [f"png_type_{n}" for n in types]
    + [f"png_depth_{n}" for n in depths]
    + ["alpha_channel", "trns", "palette_entries_over_256"]
    + [f"{scope}_{stat}" for scope in ("image", "row") for stat in stats]
)


def summarize(nonopaque, total, colors, cov):
    var = np.maximum(0, cov.diagonal())
    denom = np.sqrt(var[[0, 0, 1]] * var[[1, 2, 2]])
    corr = np.divide(cov[[0, 0, 1], [1, 2, 2]], denom, out=np.zeros(3), where=denom > 0)
    return [nonopaque / total, np.log2(1 + colors) / 24, *np.clip(corr, -1, 1)]


def color_features(path, native, *, standalone_window=False):
    data = Path(path).read_bytes()
    w, h, depth, color = struct.unpack_from(">IIBB", data, 16)
    palette = None
    trns = None
    pos = 8
    while pos < len(data):
        n, tag = struct.unpack_from(">I4s", data, pos)
        if tag == b"IDAT":
            break
        if tag == b"PLTE":
            palette = np.frombuffer(data, np.uint8, n, pos + 8).reshape(-1, 3)
        if tag == b"tRNS":
            trns = data[pos + 8 : pos + 8 + n]
        pos += 12 + n
    _, pixels, stride, _, height = native
    if standalone_window:
        assert 0 < height <= h
        h = height
    else:
        assert height == h
    rows = np.frombuffer(pixels, np.uint8).reshape(h, stride - 1)
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    maximum = (1 << depth) - 1
    if color == 3:
        palette_alpha = np.full(len(palette), 255, np.uint8)
        if trns is not None:
            palette_alpha[: len(trns)] = np.frombuffer(trns, np.uint8)
    key = np.frombuffer(trns, ">u2") if trns is not None and color in (0, 2) else None
    head = (
        [int(color == k) for k in types]
        + [int(depth == d) for d in depths]
        + [
            int(color in (4, 6)),
            int(trns is not None),
            len(palette) / 256 if palette is not None else 0,
        ]
    )
    result = np.empty((h, len(names)), np.float32)
    result[:, : len(head)] = head
    image_mean = np.zeros(3)
    image_cov = np.zeros((3, 3))
    visible = 0
    nonopaque_total = 0
    unique = []
    for y, row in enumerate(rows):
        if depth < 8:
            shifts = np.arange(8 - depth, -1, -depth)
            samples = ((row[:, None] >> shifts) & maximum).ravel()[:w, None]
        else:
            samples = row.view(">u2" if depth == 16 else np.uint8).reshape(w, channels)
        if color == 3:
            index = samples[:, 0]
            rgb = palette[index]
            alpha = palette_alpha[index]
            opaque = 255
        else:
            rgb = (
                samples[:, :3]
                if color in (2, 6)
                else np.broadcast_to(samples[:, :1], (w, 3))
            )
            alpha = samples[:, -1] if color in (4, 6) else None
            if key is not None:
                alpha = np.where((samples == key).all(axis=1), 0, maximum)
            opaque = maximum
        nonopaque = 0 if alpha is None else np.count_nonzero(alpha < opaque)
        if alpha is not None:
            rgb = rgb[alpha != 0]
        nonopaque_total += nonopaque
        n = len(rgb)
        cov = np.zeros((3, 3))
        count = 0
        if n:
            encoded = rgb.astype(np.uint64)
            keys = np.unique(
                (encoded[:, 0] << 32) | (encoded[:, 1] << 16) | encoded[:, 2]
            )
            unique.append(keys)
            count = len(keys)
            mean = rgb.mean(axis=0)
            centered = rgb - mean
            cov = centered.T @ centered
            delta = mean - image_mean
            image_cov += cov + np.outer(delta, delta) * (visible * n / (visible + n))
            image_mean += delta * (n / (visible + n))
            visible += n
        result[y, -len(stats) :] = summarize(nonopaque, w, count, cov)
    count = len(np.unique(np.concatenate(unique))) if unique else 0
    result[:, len(head) : -len(stats)] = summarize(
        nonopaque_total, w * h, count, image_cov
    )
    return result
