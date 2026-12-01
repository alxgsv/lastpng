"""Copy the selected PNGs into the Docker build context in subset manifest order."""
import json
from pathlib import Path
import shutil
import sys

root = Path(__file__).resolve().parents[2]
destination = Path(sys.argv[1])
if destination.exists():
    shutil.rmtree(destination)
destination.mkdir(parents=True)
with (root / 'corpus/subset.jsonl').open() as source:
    paths = [json.loads(line)['path'] for line in source]
for path in paths:
    target = destination / path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / 'corpus' / path, target)
(destination / 'paths.txt').write_text(''.join(path + '\n' for path in paths))
