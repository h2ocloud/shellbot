#!/usr/bin/env python3
"""QA manifest for the Japanese desktop screenshots."""
from hashlib import md5
from pathlib import Path
import struct

ROOT = Path(__file__).parent
names = ["main", "settings", "office", "board-sticky", "board-table", "chat"]
files = [ROOT / "qa-shots" / f"ja-{name}.png" for name in names]
missing = [str(path) for path in files if not path.is_file()]
digests = {path.name: md5(path.read_bytes()).hexdigest() for path in files if path.is_file()}
sizes = {}
for path in files:
    if path.is_file():
        width, height = struct.unpack(">II", path.read_bytes()[16:24])
        sizes[path.name] = (width, height)
print("  md5:", digests)
print("  sizes:", sizes)
if missing or len(set(digests.values())) != len(files):
    raise SystemExit(f"missing={missing} duplicate_md5={len(files) - len(set(digests.values()))}")
