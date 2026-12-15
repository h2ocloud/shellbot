#!/usr/bin/env python3
"""office.json (api_office.office_prefs / office_prefs_save): which keys survive a save.

The office page and Settings → Office keep the office style (`theme`, night blue = no key) and the festival decorations (`holiday`, "off" =
the key, auto = none) in these prefs; a key the backend does not know is dropped on every save, so the choice would be gone after a
restart. This is the round trip through the real mixin (the page tests use a stand-in that keeps everything). Run: .venv/bin/python tests_office_prefs.py
"""
import json
import os
import sys

os.environ.setdefault("SHELLFRAME_TESTS", "1")
import api_office  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:300]}")


m = api_office.OfficeApiMixin()


def roundtrip(prefs):
    r = json.loads(m.office_prefs_save(json.dumps(prefs)))
    return r, json.loads(m.office_prefs())["prefs"]


r, got = roundtrip({"seats": {"b:a": "z:all:1"}, "theme": "wood", "holiday": "off", "mode": "iso"})
check("the office style and the festival decorations survive a save (with the seats)", r["success"] and got == {"seats": {"b:a": "z:all:1"}, "theme": "wood", "holiday": "off", "mode": "iso"}, got)
r, got = roundtrip({"seats": {"b:a": "z:all:1"}})
check("auto / night blue are no key: saving without them removes them", "holiday" not in got and "theme" not in got and got["seats"], got)
r, got = roundtrip({"seats": {}, "holiday": "off", "preview": "christmas", "somethingElse": 1})
check("an unknown key (a preview is memory only, never a pref) is dropped", got == {"seats": {}, "holiday": "off"}, got)
r, got = roundtrip({"seats": {"b:a": "z:all:1"}, "boardView": "table", "boardDrafts": {"15": "週四", "16": "第二版"}})
check("the task board's view and the table's unsent answers survive a save (the table's drafts outlive the board's window)",
      r["success"] and got.get("boardView") == "table" and got.get("boardDrafts") == {"15": "週四", "16": "第二版"} and got["seats"], got)
r, got = roundtrip({"seats": {}, "boardView": "table", "boardSheet": "p3", "boardActs": {"15": "done"}})
check("the table's last sheet and the rows set to 我做好了 survive a save too (a key not listed is silently dropped)",
      r["success"] and got.get("boardSheet") == "p3" and got.get("boardActs") == {"15": "done"}, got)
r, got = roundtrip({"seats": {}, "tidyDays": 43200})
check("the task board's 整理 range (tidyDays, in seconds) survives a save: the choice outlives an app restart", r["success"] and got.get("tidyDays") == 43200, got)
print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
