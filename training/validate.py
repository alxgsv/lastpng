"""Compare candidate checkpoints with recorded level 6 IDAT sizes, file by file."""

import argparse
import struct
import subprocess
from pathlib import Path

from encoder import ROOT, build, split


def idat_size(png):
    pos, total = 8, 0
    while pos < len(png):
        length, kind = struct.unpack_from(">I4s", png, pos)
        if kind == b"IDAT":
            total += length
        pos += 12 + length
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "weights", type=Path, nargs="*", default=[ROOT / "models/higher.f32le"]
    )
    parser.add_argument("--split", choices=["validation", "test"], default="validation")
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus")
    parser.add_argument(
        "--expect-reference",
        action="store_true",
        help="fail if any image differs from its recorded IDAT size",
    )
    args = parser.parse_args()
    encoder = build()
    images = split(args.split)
    reference = [int(row["reference_idat"]) for row in images]
    for weights in args.weights:
        sizes = [
            idat_size(
                subprocess.check_output(
                    [encoder, "validate", weights, args.corpus / row["path"]]
                )
            )
            for row in images
        ]
        delta = [size - baseline for size, baseline in zip(sizes, reference)]
        print(
            f"{weights.name}: {sum(sizes):,} IDAT bytes ({sum(delta):+,}); "
            f"{sum(d < 0 for d in delta)} smaller, {delta.count(0)} equal, "
            f"{sum(d > 0 for d in delta)} larger"
        )
        if args.expect_reference and any(delta):
            for image, change in zip(images, delta):
                if change:
                    print(f"{image['path']} {change:+} bytes")
            raise SystemExit(1)
