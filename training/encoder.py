"""Build the row-model runner and read the fixed corpus splits."""

import csv
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def split(name):
    with (HERE / "split.csv").open() as source:
        return [row for row in csv.DictReader(source) if row["split"] == name]


def build():
    target = HERE / "work/target"
    subprocess.run(
        ["cargo", "build", "--release", "--locked", "--target-dir", target],
        cwd=HERE,
        check=True,
    )
    return target / "release/row-model"
