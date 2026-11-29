"""Historical native-raster features and counterfactual row encoder."""

import ctypes as ct
import struct
import subprocess
import zlib
from pathlib import Path

import numpy as np
from colors import color_features

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
backend = None


def build_backend(directory):
    global backend
    src = ROOT / "vendor/libdeflate/lib"
    path = directory / "teacher.so"
    subprocess.run(
        [
            "cc",
            "-O3",
            "-shared",
            "-fPIC",
            str(HERE / "labels.c"),
            str(src / "adler32.c"),
            str(src / "arm/cpu_features.c"),
            str(src / "x86/cpu_features.c"),
            "-o",
            str(path),
        ],
        check=True,
    )
    backend = ct.CDLL(str(path))
    p, s, u = ct.c_void_p, ct.c_size_t, ct.c_uint

    def bind(name, result, *args):
        fn = getattr(backend, name)
        fn.argtypes, fn.restype = args, result

    bind("live_encode", s, p, s, s, p, p, s, u, p, p, p, s)
    bind("row11_filters", None, p, s, s, s, p)
    bind("live_training_noise", None, p)
    bind("live_extra_features", None, p, u, u)
    bind("full_row_scores", None, p, ct.c_int, ct.c_int, p)
    bind("lastpng_compress_rows", s, ct.c_int, p, s, s, p, s)


def compressed_size(raw):
    out = ct.create_string_buffer(2 * len(raw) + 1024)
    size = backend.lastpng_compress_rows(11, raw, len(raw), 0, out, len(out))
    if not size:
        raise RuntimeError("band compression failed")
    return size


def unfilter(raw, stride, bpp):
    pixels = bytearray()
    prev = bytes(stride - 1)
    for pos in range(0, len(raw), stride):
        kind = raw[pos]
        row = bytearray(raw[pos + 1 : pos + stride])
        for x, residual in enumerate(row):
            a = row[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            p = a + b - c
            da, db, dc = abs(p - a), abs(p - b), abs(p - c)
            paeth = a if da <= db and da <= dc else b if db <= dc else c
            row[x] = (residual + (0, a, b, (a + b) // 2, paeth)[kind]) & 255
        pixels.extend(row)
        prev = row
    return bytes(pixels)


def read_pixels(path):
    png = path.read_bytes()
    w, h, depth, color = struct.unpack_from(">IIBB", png, 16)
    bits = depth * {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    stride, bpp = (w * bits + 7) // 8 + 1, (bits + 7) // 8
    pos, idat = 8, bytearray()
    while pos < len(png):
        n, tag = struct.unpack_from(">I4s", png, pos)
        if tag == b"IDAT":
            idat.extend(png[pos + 8 : pos + 8 + n])
        pos += n + 12
    raw = zlib.decompress(idat)
    size = stride * h
    assert len(raw) == size
    pixels = unfilter(raw, stride, bpp)
    return raw, pixels, stride, bpp, h


class Image:
    def __init__(self, path, native_window=None):
        self.path = path
        native = read_pixels(path) if native_window is None else native_window
        raw, pix, stride, bpp, h = native
        self.stride = stride
        self.h = h
        planes = np.empty((h, 5, stride), np.uint8)
        self.planes = planes
        backend.row11_filters(pix, stride - 1, h, bpp, planes.ctypes.data)
        assert (
            planes[np.arange(h), np.frombuffer(raw, np.uint8)[::stride]].tobytes()
            == raw
        )
        image = self.x = np.empty((h, 5, 39), np.float32)
        image[:, :, :23] = color_features(
            self.path, native, standalone_window=native_window is not None
        )[:, None, :]
        width = min(12, stride - 1)
        at = (2 * np.arange(8) + 1) * (stride - 1 - width) // 16 + 1
        sample = planes[:, :, at[:, None] + np.arange(width)]
        magnitude = np.minimum(sample, 256 - sample.astype(np.int16))
        image[:, :, 23] = magnitude.mean(axis=(2, 3)) / 128
        image[:, :, 24] = (sample == 0).mean(axis=(2, 3))
        image[:, :, 25] = (magnitude <= 2).mean(axis=(2, 3))
        image[:, :, 26] = (
            (sample[:, :, :, 1:] == sample[:, :, :, :-1]).mean(axis=(2, 3))
            if width > 1
            else 0
        )
        for n, offset in ((1, 27), (4, 29)):
            image[:, :, offset : offset + 2] = image[
                np.minimum(np.arange(h) + n, h - 1), :, 23:25
            ]
        image[:, :, 31:36] = np.eye(5)
        image[:, :, 36] = bpp / 8
        image[:, :, 37] = np.log2(stride) / 16
        image[:, :, 38] = np.arange(h)[:, None] / h

    def run(
        self, net=None, forced=-1, action=0, capture=False, extra=None, correction=None
    ):
        h = self.h
        ids = np.empty(h, "B")
        cap = 2 * h * self.stride + 1024
        out = ct.create_string_buffer(cap)
        trace = np.empty((h, 5, 47), np.float32) if capture else None
        count = extra.shape[2] if extra is not None else 0
        backend.live_extra_features(extra.ctypes.data if count else None, count, count)
        backend.live_training_noise(
            correction.ctypes.data if correction is not None else None
        )
        n = backend.live_encode(
            self.planes.ctypes.data,
            self.stride,
            h,
            self.x.ctypes.data,
            net.ctypes.data if net is not None else None,
            forced,
            action,
            trace.ctypes.data if capture else None,
            ids.ctypes.data,
            out,
            cap,
        )
        assert (
            n
            and zlib.decompress(out.raw[:n], -15)
            == self.planes[np.arange(h), ids].tobytes()
        )
        return n + 6, ids, trace


def model_features(im):
    values = np.empty((im.h, 5, 3), np.int32)
    backend.full_row_scores(im.planes.ctypes.data, im.h, im.stride, values.ctypes.data)
    row = np.asarray(
        (values.max(axis=1, keepdims=True) - values) / im.stride, np.float32
    )
    sums = np.concatenate((np.zeros_like(row[:1]), row)).cumsum(axis=0, dtype=float)
    starts = np.minimum(np.arange(im.h) + 1, im.h - 1)
    ends = np.minimum(starts + 8, im.h)
    future = (sums[ends] - sums[starts]) / (ends - starts)[:, None, None]
    return np.ascontiguousarray(np.concatenate((row, future), axis=2), np.float32)


def student_features(im, features):
    rules = features[:, :, :3].argmin(axis=1)
    rules[~im.planes[:, 0, 1:].any(axis=1)] = 0
    votes = (rules[:, None, :] == np.arange(5)[None, :, None]).astype(np.float32)
    rows = np.arange(im.h)
    starts = np.maximum(0, rows - 8)
    ends = np.minimum(im.h, rows + 9)
    counts = np.concatenate((np.zeros_like(votes[:1]), votes)).cumsum(axis=0)
    local = (counts[ends] - counts[starts]) / (ends - starts)[:, None, None]
    return np.ascontiguousarray(
        np.concatenate(
            (features, votes, local, np.broadcast_to(votes.mean(axis=0), votes.shape)),
            axis=2,
        ),
        np.float32,
    )


def row_design(im, features, projection, bias):
    rows = np.arange(im.h)
    rules = features[:, :, :3].argmin(axis=1)
    rules[~im.planes[:, 0, 1:].any(axis=1)] = 0
    local = np.column_stack(
        (
            im.x[:, :, 23:27].reshape(im.h, -1),
            features[:, :, :3].reshape(im.h, -1),
            im.x[:, 0, :13],
            np.eye(5)[rules].reshape(im.h, -1),
        )
    )
    starts = np.maximum(0, rows - 8)
    ends = np.minimum(im.h, rows + 9)
    cumulative = np.vstack((np.zeros(33), local[:, :33])).cumsum(axis=0)
    z = np.column_stack(
        (local, (cumulative[ends] - cumulative[starts]) / (ends - starts)[:, None])
    )
    z[:, -15:] = 0.5 * (z[:, -15:] + local[:, :15].mean(axis=0))
    return np.column_stack((np.ones(im.h), z, np.tanh(z @ projection + bias)))
