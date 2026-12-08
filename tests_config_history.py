#!/usr/bin/env python3
"""config.json keeps a local history in SQLite, so a wiped or broken config can be brought back.

sf_config_history.record() keeps the JSON just written when its sha256 differs from the newest
kept version AND (60 seconds passed since that version OR its roster/peers count differs).
After inserting, the table is pruned to the newest 300 rows plus the newest row of each calendar
day (local time) for the last 30 days. main._save_config_locked offers every real write to it.

Run: .venv/bin/python tests_config_history.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-cfghist-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
os.environ["SHELLFRAME_CONFIG_DIR"] = str(TMP / "config")
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_config_history as hist  # noqa: E402
import main  # noqa: E402

main.CONFIG_FILE = TMP / "config" / "config.json"
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def cfg_text(roster=0, peers=0, tabs=0, tag=""):
    """A config JSON with the given counts and a tag so the text differs."""
    return json.dumps({"settings": {}, "tag": tag,
                       "agent_roster": {f"r{i}": {} for i in range(roster)},
                       "frame_link": {"peers": {f"p{i}": {} for i in range(peers)}},
                       "session_manifest": [{} for _ in range(tabs)]})


T0 = 1_000_000.0

# the first record is kept
text_a = cfg_text(2, 1, 0, "a")
check("the first record is kept", hist.record(text_a, now=T0) is True)

# the same text again is not kept
check("the same text again is not kept", hist.record(text_a, now=T0 + 5) is False)

# different text 10 s later with the same counts is not kept
check("different text 10 s later with the same counts is not kept",
      hist.record(cfg_text(2, 1, 0, "b"), now=T0 + 10) is False)

# different text 10 s later with roster 2 -> 0 IS kept
text_c = cfg_text(0, 1, 0, "c")
check("different text 10 s later with roster 2 -> 0 is kept",
      hist.record(text_c, now=T0 + 20) is True)

# different text 61 s later is kept
text_d = cfg_text(0, 1, 0, "d")
check("different text 61 s later is kept", hist.record(text_d, now=T0 + 81) is True)

# versions() is newest first and carries the counts
vs = hist.versions()
check("versions() has the three kept versions", len(vs) == 3, vs)
check("…newest first, with the counts",
      len(vs) == 3 and vs[0]["roster"] == 0 and vs[0]["peers"] == 1 and vs[0]["tabs"] == 0
      and vs[1]["roster"] == 0 and vs[2]["roster"] == 2 and vs[2]["peers"] == 1, vs)
check("…and no text", len(vs) == 3 and "text" not in vs[0], vs)

# get(id) returns the exact text
check("get(id) returns the exact text", hist.get(vs[0]["id"]) == text_d, hist.get(vs[0]["id"]))

# the db file is 0600
db = hist.db_path()
if sys.platform == "win32":
    print("  [SKIP] the db file is 0600 (win32)")
else:
    check("the db file is 0600", os.stat(db).st_mode & 0o777 == 0o600,
          oct(os.stat(db).st_mode & 0o777))

# after 400 records spread over 2 days only the newest 300 plus the day-newest rows remain
os.environ["SHELLFRAME_CONFIG_DIR"] = str(TMP / "prune")
base = T0 + 100000.0
for i in range(50):                                    # day 1
    hist.record(cfg_text(1, 1, 1, f"d1-{i}"), now=base + i * 60)
for i in range(350):                                    # day 2
    hist.record(cfg_text(1, 1, 1, f"d2-{i}"), now=base + 86400 + i * 60)
all_vs = hist.versions(limit=1000)
ids = {v["id"] for v in all_vs}
check("after 400 records only the newest 300 plus the day-newest rows remain",
      len(all_vs) == 301 and 50 in ids, f"{len(all_vs)} rows, id 50 present: {50 in ids}")

# a broken db file makes record() return False without raising
os.environ["SHELLFRAME_CONFIG_DIR"] = str(TMP / "broken")
(TMP / "broken" / "state").mkdir(parents=True)
(TMP / "broken" / "state" / "config_history.db").write_text("not a database", encoding="utf-8")
check("a broken db file makes record() return False without raising",
      hist.record(cfg_text(1, 0, 0, "x"), now=T0) is False)

# main.save_config writes a version
os.environ["SHELLFRAME_CONFIG_DIR"] = str(TMP / "config")
before = len(hist.versions(limit=1000))
main.save_config({"settings": {}, "agent_roster": {}, "frame_link": {"peers": {}},
                 "session_manifest": []})
check("main.save_config writes a version", len(hist.versions(limit=1000)) == before + 1,
      f"{before} -> {len(hist.versions(limit=1000))}")

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)