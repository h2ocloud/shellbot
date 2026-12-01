#!/usr/bin/env python3
"""Report Python user-facing localisation coverage.

Prompt/protocol modules are intentionally excluded: their English is sent to an
AI or is a wire/log marker, not shown as desktop UI.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
PROTECTED = {"api_bots.py", "api_bots_primary.py", "api_bot_memory.py",
             "api_tasks.py", "main.py", "sf_push.py"}
files = [p for p in ROOT.glob("api_*.py") if p.name not in PROTECTED]
files += [ROOT / "api_deliverables.py", ROOT / "api_ops.py"]
files = sorted(set(files))
calls = ui_calls = 0
for path in files:
    text = path.read_text(encoding="utf-8")
    calls += len(re.findall(r"sf_lang\.pick\s*\(", text))
    ui_calls += len(re.findall(r"sf_lang\.ui\s*\(", text))
    ui_calls += len(re.findall(r"def\s+_lang\s*\([^)]*\):", text))
total = calls + ui_calls
coverage = ui_calls / total * 100 if total else 100
print(f"  python user-visible call sites={total} routed-through-ui={ui_calls} coverage={coverage:.1f}%")
print("  excluded prompt/protocol modules:", ", ".join(sorted(PROTECTED)))
if coverage < 95:
    raise SystemExit(1)
