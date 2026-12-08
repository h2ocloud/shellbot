#!/usr/bin/env python3
"""`sfctl config-history`: list, inspect and restore saved versions of config.json.

The app-side handler (Api._execute_sfctl("config_history", …)) is called directly the way the
other tests call api_remote commands, with the versions recorded in the test's own history db:

  - list returns the versions newest first
  - show returns a summary (names and counts) and never the version's text, so a token kept in
    the config stays inside the app
  - restore brings the version's agent_roster back into main.load_config(), and versions() then
    contains the pre-restore config too (the restore is itself undoable)
  - a version without agent_roster is refused and config.json is unchanged
  - record(..., force=True) keeps a version within 60 seconds of the newest one

sfctl.py builds its parser inside main() (no build_parser()), so the parser-acceptance part of
the task is skipped: see the report.

Run: .venv/bin/python tests_config_history_cli.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-cfghist-cli-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
os.environ["SHELLFRAME_CONFIG_DIR"] = str(TMP / "config")
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")  # the restore's log line stays out of the real log
import sf_config_history as hist  # noqa: E402
import main  # noqa: E402
from main import Api  # noqa: E402

main.CONFIG_FILE = TMP / "config" / "config.json"
api = Api.__new__(Api)
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def run(**kw):
    return api._execute_sfctl("config_history", kw) or {}


def cfg_text(roster=0, peers=0, tabs=0, token="", presets=("Bash", "Claude")):
    """A config JSON with the given counts; the token (when given) is the secret `show` must not leak."""
    return json.dumps({
        "settings": {"token": token} if token else {},
        "agent_roster": {f"role{i}": {"label": f"role{i}"} for i in range(roster)},
        "frame_link": {"peers": {f"p{i}": {"name": f"peer{i}"} for i in range(peers)}},
        "session_manifest": [{} for _ in range(tabs)],
        "presets": [{"name": n} for n in presets],
    })


T0 = 2_000_000.0

# Two versions in the test's own history db: v1 has the roster, peers and a secret token;
# v2 has a different roster/peers count, so both are kept.
text_v1 = cfg_text(roster=2, peers=1, tabs=0, token="tok-SECRET-123")
check("v1 is recorded", hist.record(text_v1, now=T0) is True)
text_v2 = cfg_text(roster=0, peers=0, tabs=2)
check("v2 is recorded", hist.record(text_v2, now=T0 + 10) is True)
v1_id = hist.versions()[1]["id"]
v2_id = hist.versions()[0]["id"]

# list returns the versions newest first
r = run(action="list")
vs = (r.get("details") or {}).get("versions") or []
check("list succeeds", r.get("success") is True, r)
check("list returns the versions newest first",
      [v["id"] for v in vs] == [v2_id, v1_id], vs)
check("list carries no text", all("text" not in v for v in vs), vs)

# show returns names and counts, never the text (the token stays inside the app)
r = run(action="show", id=v1_id)
summary = (r.get("details") or {}).get("summary") or {}
check("show succeeds", r.get("success") is True, r)
check("show returns the roster names", summary.get("roster") == ["role0", "role1"], summary)
check("show returns the peer names", summary.get("peers") == ["peer0"], summary)
check("show returns the tab count", summary.get("tabs") == 0, summary)
check("show returns the preset names", summary.get("presets") == ["Bash", "Claude"], summary)
check("show returns the sorted top-level keys",
      summary.get("top_keys") == sorted(json.loads(text_v1).keys()), summary)
check("show returns the version's ts", summary.get("ts") == T0, summary)
check("show does not contain the token", "tok-SECRET-123" not in json.dumps(r), r)

# show of an unknown id is refused
check("show of an unknown id is refused",
      run(action="show", id=999999).get("success") is False)

# restore: the current config.json is kept first, then the version is written back
current = {"settings": {}, "agent_roster": {"now": {}}, "frame_link": {"peers": {}},
           "session_manifest": [{}], "presets": []}
main.save_config(current)
current_text = main.CONFIG_FILE.read_text(encoding="utf-8")
r = run(action="restore", id=v1_id)
check("restore succeeds", r.get("success") is True, r)
check("restore reports the restored version's counts",
      (r.get("details") or {}).get("roster") == 2
      and (r.get("details") or {}).get("peers") == 1
      and (r.get("details") or {}).get("tabs") == 0, r)
check("restore says a restart is not needed",
      "restart" in ((r.get("details") or {}).get("note") or ""), r)
restored = main.load_config()
check("the version's agent_roster is back in load_config()",
      sorted((restored.get("agent_roster") or {}).keys()) == ["role0", "role1"],
      restored.get("agent_roster"))
texts = {hist.get(v["id"]) for v in hist.versions(limit=1000)}
check("versions() contains the pre-restore config too", current_text in texts)

# restore of a version without agent_roster is refused and config.json is unchanged
no_roster = json.dumps({"settings": {}, "frame_link": {"peers": {}}, "session_manifest": []})
check("the no-roster version is recorded", hist.record(no_roster, now=T0 + 500) is True)
nr_id = hist.versions()[0]["id"]
before = main.CONFIG_FILE.read_text(encoding="utf-8")
r = run(action="restore", id=nr_id)
check("restore of a version without agent_roster is refused", r.get("success") is False, r)
check("…and config.json is unchanged", main.CONFIG_FILE.read_text(encoding="utf-8") == before)

# force=True keeps a version within 60 seconds of the newest one
text_f1 = cfg_text(roster=1, peers=0, tabs=0, token="f1")
check("the first forced-test version is kept", hist.record(text_f1, now=T0 + 1000) is True)
text_f2 = cfg_text(roster=1, peers=0, tabs=0, token="f2")   # same counts, 5 s later
check("…without force the same counts 5 s later is not kept",
      hist.record(text_f2, now=T0 + 1005) is False)
check("…with force=True it is kept", hist.record(text_f2, now=T0 + 1005, force=True) is True)

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
