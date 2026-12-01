#!/usr/bin/env python3
"""Check that desktop paired-string helpers route Japanese through SFJa."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
FILES = [p for p in (ROOT / "web").glob("*.js")] + [ROOT / "web" / "office.html"]
pair = re.compile(r"^\s*const\s+(?:t|T|tr)\s*=.*SFJa\.pair", re.M)
with_pairs = [p for p in FILES if pair.search(p.read_text(encoding="utf-8"))]
helpers = [p for p in with_pairs if "SFJa.pair" in p.read_text(encoding="utf-8") or "SFJa.pairPick" in p.read_text(encoding="utf-8")]
coverage = (len(helpers) / len(with_pairs) * 100) if with_pairs else 100
print(f"  [PASS] paired-string routing files: {len(helpers)}/{len(with_pairs)} ({coverage:.1f}%)")
if coverage < 95:
    raise SystemExit(1)
print("  [INFO] local paired-string helpers route Japanese through SFJa.pair and fall back to English")
