#!/usr/bin/env python3
"""Issue #20: a bot's roster command can carry the session id ShellBot pinned to a tab
(`claude --session-id <uuid>`). Waking the bot must drop that id — Claude Code will not start a
second conversation under the id of the first — and leave the rest of the command as written. The
one-time config-load tidy strips such ids from stored roster commands too.

Also confirms #21: a concurrent double `bots_open` (two threads, a spawn that blocks briefly)
opens exactly one tab.

Demo roster and fake tabs. Run: .venv/bin/python tests_bots_open_unpinned.py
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
TMP = Path(tempfile.mkdtemp(prefix="sf-bots-unpinned-"))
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
api_bots._CLIS.update(at=1e12, list=[{"key": "claude", "label": "Claude Code", "installed": True, "models": True}])
passed = failed = 0
UUID = "11111111-2222-3333-4444-555555555555"


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


class Tab:
    def __init__(self, sid, cmd, label=""):
        self.sid, self.cmd, self._custom_label = sid, cmd, label
        self._tmux_name, self._recent, self.lock = None, bytearray(), threading.Lock()
        self._startup_trust_pending, self._init_pending = True, True
        self._last_output_activity_time = 0.0


api = Api.__new__(Api)
api.sessions = {}
api.bridge = api.line_bridge = None
api._window = None
api.opened = []
counter = [10]


def new_session(cmd, cols, rows, source="manual", handoff=False, inherit_accounts=True):
    api.opened.append(cmd)
    counter[0] += 1
    sid = f"s{counter[0]}"
    api.sessions[sid] = Tab(sid, cmd)
    return sid


def close_session(sid, reason="manual", **k):
    api.sessions.pop(sid, None)


api.new_session = new_session
api.close_session = close_session
api.rename_session = lambda sid, name, manual=False: '{"success": true}'
api._send_text_to_session = lambda s, text, submit=False: True
api._wait_until_ready = lambda sid, timeout=45.0: sid in api.sessions
api._bots_notify_ui = lambda: None
api.preset_groups = lambda: json.dumps([{"provider": "claude", "items": [{"cmd": "claude"}]}])
main._tmux_bin = lambda: "/usr/bin/tmux"
tmux_sessions.session_gone = lambda tmux, name, timeout=3.0: False


def write_config(roster, unpinned=True):
    cfg = {"settings": {"experimental_bots": True}, "agent_roster": roster, "bots_sessions": {}}
    if unpinned:
        cfg["_roster_unpinned_v1"] = True          # the tidy already ran: bots_open must strip
    main.CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    main._cfg_forget()


print("bots_open drops a pinned session id from the roster command")
write_config({"Scribe": {"label": "Scribe", "cmd": f"claude --model haiku --session-id {UUID}",
                          "bot": {"memory": True}}})
api.opened.clear()
res = json.loads(api.bots_open("Scribe"))
spawned = api.opened[0] if api.opened else ""
check("the wake succeeds and spawns one tab", res.get("success") and len(api.opened) == 1, (res, api.opened))
check("…without the pinned id", UUID not in spawned and "--session-id" not in spawned, spawned)
check("…and the rest of the command is kept", "--model haiku" in spawned, spawned)

print("a wrapped command: the id inside the quotes is dropped too")
write_config({"Scribe": {"label": "Scribe",
                         "cmd": f"zsh -lc 'cd ~/x && claude --model haiku --session-id {UUID}'",
                         "bot": {"memory": True}}})
api.opened.clear()
res = json.loads(api.bots_open("Scribe"))
spawned = api.opened[0] if api.opened else ""
check("the wrapped id is dropped, the shell and the rest stay",
      res.get("success") and spawned == "zsh -lc 'cd ~/x && claude --model haiku'", spawned)

print("the one-time config-load tidy strips stored roster commands")
write_config({"Scribe": {"label": "Scribe", "cmd": f"claude --model haiku --session-id {UUID}",
                         "bot": {"memory": True}},
              "Writer": {"label": "Writer", "cmd": "claude --model sonnet"}},
             unpinned=False)
cfg = main.load_config()
check("…the stored command loses the id",
      (cfg.get("agent_roster") or {}).get("Scribe", {}).get("cmd") == "claude --model haiku",
      (cfg.get("agent_roster") or {}).get("Scribe", {}).get("cmd"))
check("…a command without an id is untouched",
      (cfg.get("agent_roster") or {}).get("Writer", {}).get("cmd") == "claude --model sonnet",
      (cfg.get("agent_roster") or {}).get("Writer", {}).get("cmd"))
check("…and it is marked done, so it runs once", cfg.get("_roster_unpinned_v1") is True,
      cfg.get("_roster_unpinned_v1"))
again = main.load_config()
check("…a second load changes nothing",
      (again.get("agent_roster") or {}).get("Scribe", {}).get("cmd") == "claude --model haiku", again)

print("#21: a concurrent double bots_open opens exactly one tab")
write_config({"Scribe": {"label": "Scribe", "cmd": "claude", "bot": {"memory": True}}})
api.opened.clear()
api.sessions.clear()
api_bots._OPENING.clear()
gate = threading.Barrier(2)
results = [None, None]


def go(i):
    gate.wait()
    results[i] = json.loads(api.bots_open("Scribe"))


def slow_new_session(cmd, cols, rows, source="manual", handoff=False, inherit_accounts=True):
    time.sleep(0.2)                                 # tmux and the PTY take their time
    return new_session(cmd, cols, rows, source, handoff, inherit_accounts)


saved_new = api.new_session
api.new_session = slow_new_session
t0, t1 = threading.Thread(target=go, args=(0,)), threading.Thread(target=go, args=(1,))
t0.start(); t1.start(); t0.join(10); t1.join(10)
api.new_session = saved_new
check("exactly one spawn", len(api.opened) == 1, api.opened)
check("both calls succeed", results[0]["success"] and results[1]["success"], results)
check("the slot is free afterwards", not api_bots._OPENING, api_bots._OPENING)

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else "FAILED")
sys.exit(1 if failed else 0)