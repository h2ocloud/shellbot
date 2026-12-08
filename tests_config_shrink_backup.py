#!/usr/bin/env python3
"""A save that would empty the bot roster or the paired machines keeps the old config.json.

Deleting the last bot or the last peer is allowed, but the roster and the Frame Link peers are
what a mistaken save usually loses. Before writing, _save_config_locked compares the counts in the
file on disk with the counts in the new dict; when the roster or the peers go to zero it copies the
old text to config.json.bak-shrink-<stamp> (0600, at most 5 kept). The copy is a safety net: an
unreadable old file or a failing copy never stops the save.

Run: .venv/bin/python tests_config_shrink_backup.py
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-shrink-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")
import main  # noqa: E402

main.CONFIG_FILE = TMP / "config.json"
CFG = main.CONFIG_FILE.parent
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def baks():
    return sorted(p.name for p in CFG.glob("config.json.bak-shrink-*"))


def roster(n):
    return {f"role{i}": {"name": f"bot{i}"} for i in range(n)}


def cfg_with(n_roster, n_peers):
    return {"settings": {}, "agent_roster": roster(n_roster),
            "frame_link": {"peers": {f"peer{i}": {"secret": "x"} for i in range(n_peers)}}}


def read_config():
    return json.loads(main.CONFIG_FILE.read_text(encoding="utf-8"))


# a save that empties the roster keeps the old file
main.save_config(cfg_with(2, 1))
check("no backup before a save that keeps everything", not baks(), baks())
main.save_config(cfg_with(0, 1))
check("one backup exists after the roster is emptied", len(baks()) == 1, baks())
kept = json.loads((CFG / baks()[0]).read_text(encoding="utf-8")) if baks() else {}
check("…its content has the 2 roster entries", len(kept.get("agent_roster") or {}) == 2, kept)
check("…the new config.json has 0", len(read_config().get("agent_roster") or {}) == 0, read_config())
if sys.platform != "win32":          # Windows has no 0600: chmod there only sets or clears read-only
    check("…the backup is 0600", os.stat(CFG / baks()[0]).st_mode & 0o777 == 0o600,
          oct(os.stat(CFG / baks()[0]).st_mode & 0o777))

# a second save from an already-empty roster makes no new backup
main.save_config(cfg_with(0, 1))
check("saving again with 0 roster creates no new backup", len(baks()) == 1, baks())

# a save that keeps the roster creates none
main.save_config(cfg_with(2, 1))
main.save_config(cfg_with(1, 1))
check("a save that keeps the roster creates none", len(baks()) == 1, baks())

# at most 5 backups are kept
_orig = time.strftime
_counter = [0]


def _fake_stamp(fmt, *a, **k):
    _counter[0] += 1
    return "20261208-%06d" % _counter[0]


time.strftime = _fake_stamp
try:
    for i in range(7):
        main.save_config(cfg_with(2, 1))
        main.save_config(cfg_with(0, 1))
finally:
    time.strftime = _orig
check("after 7 shrink events at most 5 backups remain", len(baks()) == 5, baks())
check("…the newest ones are kept", baks() == sorted(baks())[-5:], baks())

# an unreadable old file does not stop the save
main.CONFIG_FILE.write_text("{ broken", encoding="utf-8")
main.save_config(cfg_with(0, 0))
check("an unreadable old file does not stop the save", read_config().get("settings") == {}, read_config())
check("…and adds no backup", len(baks()) == 5, baks())

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
