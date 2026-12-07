#!/usr/bin/env python3
"""Waking a bot twice at once opens one tab (api_bots.bots_open).

Measured: a double click on a sleeping bot's row opened two tabs 238 ms apart. bots_open looked for the
bot's tab, found none, opened one and only then bound it; pywebview runs each js_api call on its own
thread, so the second call passed the look before the first had bound anything. The phone, Telegram and
the Even panel reach the same function, so the fix is in it, not only in the page.

  - two calls at the same moment: one tab opened, both succeed with the same sid, the second says
    it is already awake
  - the open that fails (new_session raises) frees the bot's slot: a later wake opens a tab
  - the second caller of a failed open gets a tab of its own instead of an error
  - a slot that is never freed ends in a clear failure after the wait, not a second tab
  - a tab whose process ended is still closed and reopened, once, when two calls race over it
  - two different bots wake side by side (one is not held back by the other)

Demo roster and fake tabs. Run: .venv/bin/python tests_bots_wake_once.py
"""
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-bots-once-"))
os.environ["SHELLFRAME_BOTS_DIR"] = str(TMP / "bots")
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "debug.log")
import api_bots  # noqa: E402
import main  # noqa: E402
import tmux_sessions  # noqa: E402
from main import Api  # noqa: E402

main.CONFIG_FILE = TMP / "config.json"
api_bots._CLIS.update(at=1e12, list=[{"key": "codex", "label": "Codex", "installed": True, "models": False}])
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


class Tab:
    def __init__(self, sid, cmd, label="", alive=True):
        self.sid, self.cmd, self._custom_label, self.alive = sid, cmd, label, alive
        self._tmux_name, self._recent, self.lock = None, bytearray(), threading.Lock()
        self._startup_trust_pending, self._init_pending = True, True
        self._last_output_activity_time = 0.0


ROSTER = {"Scribe": {"label": "Scribe", "cmd": "sf-codex", "bot": {"memory": True}},
          "Planner": {"label": "Planner", "cmd": "sf-codex", "bot": {"memory": True}}}


def write_config(bound=()):
    main.CONFIG_FILE.write_text(json.dumps({"settings": {"experimental_bots": True}, "agent_roster": ROSTER,
                                            "bots_sessions": dict(bound)}), encoding="utf-8")


api = Api.__new__(Api)
api.sessions = {}
api.bridge = api.line_bridge = None
api._window = None
api.opened, api.closed = [], []
counter = [10]
slow = {"sec": 0.3, "fail": 0}


def new_session(cmd, cols, rows, source="manual", handoff=False, inherit_accounts=True):
    api.opened.append(cmd)
    time.sleep(slow["sec"])                 # tmux and the PTY take their time: this is the window the race lived in
    if slow["fail"]:
        slow["fail"] -= 1
        raise RuntimeError("tmux would not start")
    counter[0] += 1
    sid = f"s{counter[0]}"
    api.sessions[sid] = Tab(sid, cmd)
    return sid


def close_session(sid, reason="manual", **k):
    api.closed.append((sid, reason))
    api.sessions.pop(sid, None)


api.new_session = new_session
api.close_session = close_session
api.rename_session = lambda sid, name, manual=False: (setattr(api.sessions[sid], "_custom_label", name), '{"success": true}')[1]
api._send_text_to_session = lambda s, text, submit=False: True
api._wait_until_ready = lambda sid, timeout=45.0: sid in api.sessions
api._bots_notify_ui = lambda: None
api.preset_groups = lambda: json.dumps([{"provider": "codex", "items": [{"cmd": "sf-codex"}]}])
main._tmux_bin = lambda: "/usr/bin/tmux"
tmux_sessions.session_gone = lambda tmux, name, timeout=3.0: False


def slots():
    return getattr(api_bots, "_OPENING", {})      # getattr: the test also runs against code without the slots


def reset():
    api.sessions.clear()
    api.opened.clear()
    api.closed.clear()
    slow.update(sec=0.3, fail=0)
    slots().clear()
    write_config()


def race(*roles):
    """bots_open for each role on its own thread, started together. Results in call order."""
    out, gate = [None] * len(roles), threading.Barrier(len(roles))

    def go(i, role):
        gate.wait()
        try:
            out[i] = json.loads(api.bots_open(role))
        except Exception as e:           # noqa: BLE001
            out[i] = {"success": False, "message": repr(e)}
    ts = [threading.Thread(target=go, args=(i, r)) for i, r in enumerate(roles)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    return out


print("two wakes at the same moment")
reset()
a, b = race("Scribe", "Scribe")
check("one tab is opened", len(api.opened) == 1 and len(api.sessions) == 1, (api.opened, list(api.sessions)))
check("both calls succeed", a["success"] and b["success"], (a, b))
check("both name the same tab", a["details"]["sid"] == b["details"]["sid"] and a["details"]["sid"] in api.sessions, (a, b))
first, second = sorted((a, b), key=lambda r: bool(r["details"].get("existed")))
check("one woke it, the other found it awake", not first["details"].get("existed") and second["details"].get("existed") is True
      and "already awake" in second["message"] and "Waking" in first["message"], (first, second))
check("the tab is bound to the bot once", [k for k, v in json.loads(main.CONFIG_FILE.read_text())["bots_sessions"].items()
                                           if v.get("bot") == "Scribe"] == [first["details"]["sid"]])
r3 = race("Scribe", "Scribe", "Scribe", "Scribe", "Scribe")
check("five more at once: still one tab, all already awake", len(api.opened) == 1 and all(r["details"].get("existed") for r in r3), r3)
check("the slot is free afterwards", not slots())

print("an open that fails")
reset()
slow["fail"] = 1
try:
    api.bots_open("Scribe")
    raised = False
except RuntimeError:
    raised = True
check("the failure still reaches the caller", raised)
check("…and left no slot behind", not slots(), slots())
res = json.loads(api.bots_open("Scribe"))
check("a later wake opens a tab", res["success"] and not res["details"].get("existed") and len(api.sessions) == 1, res)

print("the second caller of a failed open")
reset()
slow["fail"] = 1
a, b = race("Scribe", "Scribe")
ok = [r for r in (a, b) if r["success"]]
check("the failed call errors, the other one gets a tab of its own", len(ok) == 1 and len(api.sessions) == 1 and len(api.opened) == 2, (a, b, api.opened))

print("a slot that never frees")
reset()
slots()["Scribe"] = threading.Event()
saved = getattr(api_bots, "OPEN_WAIT_SEC", 20)
api_bots.OPEN_WAIT_SEC = 0.4
t0 = time.monotonic()
res = json.loads(api.bots_open("Scribe"))
api_bots.OPEN_WAIT_SEC = saved
check("it gives up with a message, after the wait, and opens nothing",
      not res["success"] and "still being woken" in res["message"] and not api.opened and 0.3 < time.monotonic() - t0 < 3, (res, api.opened))

print("a tab whose process ended, woken twice at once")
reset()
api.sessions["s1"] = Tab("s1", "sf-codex", "Scribe", alive=False)
write_config({"s1": {"bot": "Scribe"}})
a, b = race("Scribe", "Scribe")
check("closed once, one new tab", api.closed == [("s1", "bot-dead")] and len(api.opened) == 1 and a["success"] and b["success"]
      and a["details"]["sid"] == b["details"]["sid"], (api.closed, api.opened, a, b))

print("two different bots")
reset()
t0 = time.monotonic()
a, b = race("Scribe", "Planner")
check("each gets its own tab, side by side", len(api.opened) == 2 and a["details"]["sid"] != b["details"]["sid"]
      and time.monotonic() - t0 < 0.55, (api.opened, a, b, time.monotonic() - t0))

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else "FAILED")
sys.exit(1 if failed else 0)
