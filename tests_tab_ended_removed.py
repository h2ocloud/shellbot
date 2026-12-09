#!/usr/bin/env python3
"""A tab whose program ended normally is removed from the app, not just left out of two lists.

Seen on v0.75.1: the tmux watch marked a tab ended (the agent's /exit) and the next manifest write
dropped it, but the Session object stayed in `Api.sessions` until a restart. `sfctl list` still listed it
with "-", `sfctl state --all` called it stuck, `bots_state` kept a row for it, and its id stayed in
`session_labels`, `accounts.sessions` and `bots_sessions`.

The watch now removes it (`Api._forget_session`, the same helper `close_session` uses) and nothing else:
it never kills, and never starts the bot-closing flow (the program is already gone).

  1. after the watch marks a tab ended: gone from `sessions`, `list_sessions`, `sfctl list`,
     `sfctl state --all`, `bots_state`, the manifest and the config tables; nothing killed or diverted
  2. a resting bot whose tab ended is woken on a NEW tab: the binding moves, the avatar is kept
  3. an id that was removed is never handed out again, in this run or after a restart (a high-water
     mark in the config: the tables an id leaves are what the restart used to count)
  4. no ghost after a restart: the restore brings back the live tab only, and writes a manifest without
     the removed one
  5. the last tab, idle, server gone, after another tab ended: the watch's "alone" rule counts
     only tabs that are still there

No tmux is started: the watch's `list-sessions` is replaced by a fake answer.
Run: .venv/bin/python tests_tab_ended_removed.py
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
TMP = Path(tempfile.mkdtemp(prefix="sf-ended-removed-"))
os.environ["SHELLFRAME_BOTS_DIR"] = str(TMP / "bots")
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
sys.modules["webview"] = MagicMock()
sys.modules["bridge_telegram"] = MagicMock()
sys.path.insert(0, str(HERE))
os.environ.pop("SHELLFRAME_CONFIG_DIR", None)   # run directly from a shell that has it: never that folder, a test folder of its own (sf_config)
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "debug.log")
import api_bots  # noqa: E402
import api_status  # noqa: E402
import main  # noqa: E402
import tmux_watch  # noqa: E402
from main import Api  # noqa: E402

if os.name == "nt":
    print("SKIP: the tmux watch does not run on Windows")
    sys.exit(0)

main.CONFIG_FILE = TMP / "config.json"
main.CONFIG_DIR = TMP / "cfg"
api_bots._CLIS.update(at=1e12, list=[{"key": "codex", "label": "Codex", "installed": True, "models": False}])
passed = failed = 0
AVATAR = {"shape": "circle", "color": "blue"}
CLAUDE = "claude --permission-mode bypassPermissions"


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


class Tab:
    """Stands in for Session: no pty, no tmux; records a kill."""

    def __init__(self, sid, cmd=CLAUDE, alive=True, label="", tmux=None, cols=120, rows=30,
                 on_data=None, tmux_name=None, account_refs=None, **kw):
        self.sid, self.cmd, self.alive, self._custom_label = sid, cmd, alive, label
        self._tmux_name = tmux or tmux_name or f"sf_{sid}"
        self.account_refs = dict(account_refs or {})
        self.cols, self.rows = cols, rows
        self.session_id = ""
        self._recent, self.lock = bytearray(), threading.Lock()
        self._startup_trust_pending, self._init_pending = True, True
        self._last_output_activity_time = 0.0
        self.killed = False

    def kill(self):
        self.killed = True
        self.alive = False


def cfg_now():
    return json.loads(main.CONFIG_FILE.read_text(encoding="utf-8"))


def write_config(bound=(), labels=("s1", "s5"), extra=None):
    roster = {"Scribe": {"label": "Scribe", "cmd": "sf-codex", "bot": {"memory": True, "avatar": AVATAR}}}
    cfg = {"settings": {"experimental_bots": True}, "agent_roster": roster,
           "bots_sessions": {sid: {"bot": "Scribe"} for sid in bound},
           "session_labels": {sid: f"tab {sid}" for sid in labels},
           "accounts": {"sessions": {sid: {} for sid in labels}},
           "session_order": list(labels)}
    cfg.update(extra or {})
    main.CONFIG_FILE.write_text(json.dumps(cfg), encoding="utf-8")


def make_api(tabs=()):
    api = Api.__new__(Api)
    api.sessions = {t.sid: t for t in tabs}
    api._disconnected = {}
    api._counter = max([int(t.sid[1:]) for t in tabs] or [0])    # the counter has been through every tab it handed out
    api.bridge = api.line_bridge = None
    api._window = None
    api._output_event = threading.Event()
    api._status_tracker = main.agent_status.StatusTracker()
    api._hook_events, api._status_cache = {}, {}
    api._manifest_hold_until = 0.0
    api._notify_ui_sessions_changed = lambda: None
    api._plugin_dispatch_session_close = lambda sid: None
    api.diverted = []
    api._bots_divert_close = lambda sid, reason: api.diverted.append((sid, reason)) or False
    api.notices = []
    api._tmux_lost_notice = lambda sids, server_gone: api.notices.append((sorted(sids), server_gone))
    api._start_startup_trust_watcher = lambda sid, s: None
    api._sync_bridge_sessions = lambda: None
    api._bots_notify_ui = lambda: None
    api._agent_state_for_list = lambda sid: "idle"
    api._agent_activity_for_list = lambda sid: ""
    api._agent_blocked_for_list = lambda sid: ""
    api._state_row = lambda sid, s, now=None, with_error=True, stale_min=0: {
        "sid": sid, "label": sid, "agent_state": "idle", "needs_attention": False, "idle_for_s": 0}
    return api


class Watcher:
    """Drives `_tmux_watch_tick` with a fake `list-sessions`."""

    def __init__(self, api):
        self.api, self.clock, self.status, self.names = api, [1000.0], tmux_watch.OK, set()
        self._real = tmux_watch.probe
        tmux_watch.probe = lambda tmux_bin, timeout=3.0: (self.status, set(self.names))
        api._tmux_watch_bin = lambda: "fake-tmux"

    def tick(self, n=1):
        for _ in range(n):
            self.clock[0] += tmux_watch.CHECK_EVERY_S + 0.1
            self.api._tmux_watch_tick(self.clock[0])
            time.sleep(0.05)               # the notice goes out on its own thread

    def close(self):
        tmux_watch.probe = self._real


def sids_in(rows):
    return [r["sid"] for r in rows]


# ── 1. the tab is removed everywhere ────────────────────────────────────────
print("1. a tab marked ended is removed, not just hidden")
write_config(bound=["s5"])
live, dead = Tab("s1", label="live"), Tab("s5", alive=False, label="Scribe")
api = make_api([live, dead])
api._last_states().update({"s1": "idle", "s5": "idle"})
api._status_tracker._last["s5"] = ("idle", 0)
api._hook_events["s5"] = {"state": "done"}
w = Watcher(api)
w.names = {"sf_s1"}                        # s5's session is gone; the server answers
api._persist_session_manifest()
check("before: the manifest has both tabs", [e["sid"] for e in cfg_now()["session_manifest"]] == ["s1", "s5"])
w.tick(2)
check("the ended tab is gone from Api.sessions", "s5" not in api.sessions and "s1" in api.sessions, sorted(api.sessions))
check("nothing was killed", not dead.killed and not live.killed)
check("the bot-closing flow did not run (the program is already gone)", api.diverted == [], api.diverted)
check("no lost-tab notice for a normal end", api.notices == [], api.notices)
check("its per-tab status is forgotten", "s5" not in api._status_tracker._last and "s5" not in api._hook_events)
rows = api._execute_sfctl_cmd("list")["details"]["sessions"]
check("sfctl list does not show it", sids_in(rows) == ["s1"], sids_in(rows))
st = api._execute_sfctl_cmd("state", {"all": True})
check("sfctl state --all does not check it", st["success"] and st["details"]["checked"] == 1, st)
bs = json.loads(api.bots_state())
check("bots_state has no row for it", "s5" not in bs["sessions"] and "s5" not in bs["kinds"], bs["sessions"])
check("list_sessions does not show it", sids_in(json.loads(api.list_sessions())) == ["s1"])
c = cfg_now()
check("the manifest does not have it", [e["sid"] for e in c["session_manifest"]] == ["s1"], c["session_manifest"])
check("session_order does not have it", c["session_order"] == ["s1"], c["session_order"])
check("session_labels does not have it", "s5" not in c["session_labels"] and "s1" in c["session_labels"], c["session_labels"])
check("accounts.sessions does not have it", "s5" not in c["accounts"]["sessions"] and "s1" in c["accounts"]["sessions"],
      c["accounts"]["sessions"])
check("the bot's face stays with the bot, not the binding",
      c["agent_roster"]["Scribe"]["bot"]["avatar"] == AVATAR)

# ── 2. the bot can be woken ─────────────────────────────────────────────────
print("2. a resting bot whose tab ended is woken on a new tab")
opened, closed = [], []


def new_session(cmd, cols, rows, source="manual", handoff=False, inherit_accounts=True):
    sid = f"s{9 + len(opened)}"
    api.sessions[sid] = Tab(sid, cmd)
    opened.append(sid)
    return sid


api.new_session = new_session
api.close_session = lambda sid, reason="manual", **k: closed.append((sid, reason))
api.rename_session = lambda sid, name, manual=False: (setattr(api.sessions[sid], "_custom_label", name), '{"success": true}')[1]
api._send_text_to_session = lambda s, text, submit=False: True
api._wait_until_ready = lambda sid, timeout=45.0: sid in api.sessions
api.preset_groups = lambda: json.dumps([{"provider": "codex", "items": [{"cmd": "sf-codex"}]}])
main._tmux_bin = lambda: "/usr/bin/false"
res = json.loads(api.bots_open("Scribe"))
check("bots_open opens a new tab", res["success"] and not res["details"].get("existed") and opened == [res["details"]["sid"]], res)
check("it had no dead tab to close", closed == [], closed)
new_sid = res["details"]["sid"]
bound = cfg_now()["bots_sessions"]
check("the binding is on the new tab and not on the old one", bound.get(new_sid, {}).get("bot") == "Scribe" and "s5" not in bound, bound)
check("the bot's avatar is still set", cfg_now()["agent_roster"]["Scribe"]["bot"]["avatar"] == AVATAR)
rows = {r["role"]: r for r in api._bots_list_for_sfctl()["details"]["bots"]}
check("sfctl bots says it is awake in the new tab", rows["Scribe"]["state"] == "awake" and rows["Scribe"]["sid"] == new_sid, rows["Scribe"])
w.close()

# ── 3. an id that was removed is not handed out again ───────────────────────
print("3. a removed id is not reused (this run, after a restart)")
check("in this run the next id is above the removed one", api._next_sid() == "s6", api._counter)

FAKE_TMUX = {"sessions": []}
main.Session = Tab
main._has_tmux = lambda: True
main._list_tmux_sessions = lambda: list(FAKE_TMUX["sessions"])
main._tmux_get_env = lambda name, key: ""
main.IS_WIN = False
main.tab_delivery.resume = lambda api: None
main._claude_newest_transcript = lambda csid: ""
main._claude_home_of_transcript = lambda path: ""


def restart(listing):
    """A new app run over the same config: the restore with `listing` as tmux's sessions."""
    FAKE_TMUX["sessions"] = listing
    a = make_api()
    a._manifest_hold_until = time.monotonic() + a._MANIFEST_HOLD_S
    a._retry_failed_attach = lambda failed: None
    a._claude_transcript_exists = lambda csid: bool(csid)
    a._bots_tab_launch_cmd = lambda sid, cmd: cmd
    a.restore_tmux_sessions(120, 30)
    return a


def ended_and_removed(highest="s5", others=("s1",), labels=None):
    """A fresh config; `highest` ends normally and is removed by the watch; returns the api."""
    write_config(bound=[highest], labels=labels or (*others, highest))
    tabs = [Tab(s) for s in others] + [Tab(highest, alive=False)]
    a = make_api(tabs)
    a._last_states().update({t.sid: "idle" for t in tabs})
    wt = Watcher(a)
    wt.names = {f"sf_{s}" for s in others}
    a._persist_session_manifest()
    wt.tick(2)
    wt.close()
    return a


a1 = ended_and_removed()
check("the removed id left every table the restart used to count",
      "s5" not in json.dumps({k: cfg_now().get(k) for k in ("session_labels", "session_order", "session_manifest", "bots_sessions")})
      and "s5" not in cfg_now()["accounts"]["sessions"])
a2 = restart([{"name": "sf_s1", "cmd": CLAUDE}])
check("after a restart the next id is still above the removed one", a2._next_sid() == "s6", a2._counter)
check("…and it stays so across a second restart with nothing new", restart([{"name": "sf_s1", "cmd": CLAUDE}])._next_sid() == "s6")

print("   a tab closed on purpose, or a disconnected one dropped, leaves the same mark")
write_config(bound=[], labels=("s1", "s7"))
a3 = make_api([Tab("s1"), Tab("s7")])
a3._persist_session_manifest()
a3.close_session("s7", reason="manual")
check("close_session of the highest id: the next run still goes above it",
      restart([{"name": "sf_s1", "cmd": CLAUDE}])._next_sid() == "s8")
write_config(bound=[], labels=("s1",), extra={"session_labels": {"s1": "tab s1", "s9": "gone"}})
a4 = make_api([Tab("s1")])
a4._disconnected["s9"] = {"sid": "s9", "cmd": CLAUDE, "label": "gone"}
a4._persist_session_manifest()
a4.close_session("s9", reason="manual")
check("closing a disconnected tab: the same",
      restart([{"name": "sf_s1", "cmd": CLAUDE}])._next_sid() == "s10")

# ── 4. no ghost after a restart ─────────────────────────────────────────────
print("4. no tab comes back as disconnected after a restart")
ended_and_removed()
a5 = restart([{"name": "sf_s1", "cmd": CLAUDE}])
check("the restore attaches the live tab only", sorted(a5.sessions) == ["s1"], sorted(a5.sessions))
check("…and has no disconnected row for the removed one", a5._disconnected_entries() == {}, a5._disconnected)
check("…and the manifest it writes has no s5", [e["sid"] for e in cfg_now()["session_manifest"]] == ["s1"], cfg_now()["session_manifest"])
check("…the page lists one tab, sfctl list one row",
      sids_in(json.loads(a5.list_sessions())) == ["s1"] and sids_in(a5._execute_sfctl_cmd("list")["details"]["sessions"]) == ["s1"])
ended_and_removed()
a6 = restart([])           # a reboot: tmux has no session at all; the manifest recreates the tabs
check("a reboot restore recreates the live tab only", sorted(a6.sessions) == ["s1"] and a6._disconnected_entries() == {},
      (sorted(a6.sessions), a6._disconnected))

# ── 5. the last tab ─────────────────────────────────────────────────────────
print("5. the last tab, idle, server gone, after another tab ended")
write_config(bound=[], labels=("s1", "s2"))
x, y = Tab("s1", alive=False), Tab("s2")
a7 = make_api([x, y])
a7._last_states().update({"s1": "idle", "s2": "idle"})
w7 = Watcher(a7)
w7.names = {"sf_s2"}
w7.tick(2)                                   # s1 ends normally while s2 keeps the server up
check("s1 ended and is gone", "s1" not in a7.sessions and "s2" in a7.sessions, sorted(a7.sessions))
y.alive = False                              # now s2 exits: it was the server's last session, the server is gone
w7.status, w7.names = tmux_watch.GONE, set()
w7.tick(3)
check("the watch counted one tab, not the ended one: s2 is kept, disconnected",
      a7._tab_disconnected("s2") and "s2" in a7.sessions, (a7._tab_disconnected("s2"), sorted(a7.sessions)))
check("…and, being the last tab and idle, without a notice (the documented rule)", a7.notices == [], a7.notices)
w7.close()

# ── 6. one tab's removal failing does not stop the round ────────────────────
print("6. a removal that raises: the other ended tabs and the lost-tab notice still happen")
write_config(bound=[], labels=("s5", "s6", "s9"))
t5, t6, t9 = Tab("s5", alive=False), Tab("s6", alive=False), Tab("s9")
a8 = make_api([t5, t6, t9])


class _OneRound:
    """A watch that reports s5 and s6 ended and s9 newly lost in one round (the round's three outcomes)."""
    quiet = set()

    def __init__(self):
        self.done = False

    def observe(self, status, names, tabs, statuses):
        if self.done:
            return [], [], []
        self.done = True
        return ["s9"], [], ["s5", "s6"]

    def forget_ended(self, sid):
        pass


a8._tmux_watch = _OneRound()
a8._tmux_watch_bin = lambda: "fake-tmux"
_real_forget = a8._forget_session
a8._forget_session = lambda sid, expect=None: (_ for _ in ()).throw(OSError("config not writable")) if sid == "s5" \
    else _real_forget(sid, expect=expect)
_swallowed = []
_real_swallow = sf_log._swallow
sf_log._swallow = lambda ctx: _swallowed.append(ctx)
_probe = tmux_watch.probe
tmux_watch.probe = lambda tmux_bin, timeout=3.0: (tmux_watch.OK, {"sf_s5", "sf_s6"})
try:
    a8._tmux_watch_tick(5000.0)
    time.sleep(0.1)                              # the notice goes out on its own thread
finally:
    tmux_watch.probe = _probe
    sf_log._swallow = _real_swallow
check("the tab after the failing one is still removed", "s6" not in a8.sessions, sorted(a8.sessions))
check("the lost-tab notice of the same round still goes out", a8.notices == [(["s9"], False)], a8.notices)
check("the failure is logged with the tab's id", any("s5" in c for c in _swallowed), _swallowed)

# ── 7. nothing walks the live tab table without a copy ──────────────────────
# The tmux watch now removes tabs from Api.sessions on its own thread (close_session always could):
# a loop over the dict itself on another thread raises "dictionary changed size during iteration".
print("7. every loop over Api.sessions walks a copy")
import ast  # noqa: E402
_walks = []
for _p in sorted(HERE.glob("*.py")):
    if _p.name.startswith(("tests_", "test_")):
        continue
    for _node in ast.walk(ast.parse(_p.read_text(encoding="utf-8"))):
        if isinstance(_node, (ast.For, ast.AsyncFor)):
            _iters = [_node.iter]
        elif isinstance(_node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            _iters = [g.iter for g in _node.generators]
        else:
            continue
        for _it in _iters:
            _t = _it.func.value if (isinstance(_it, ast.Call) and isinstance(_it.func, ast.Attribute)
                                    and _it.func.attr in ("items", "values", "keys")) else _it
            if isinstance(_t, ast.Attribute) and _t.attr == "sessions" and isinstance(_t.value, ast.Name) \
                    and _t.value.id == "self":
                _walks.append(f"{_p.name}:{_it.lineno}")
check("no for-loop or comprehension iterates self.sessions directly (wrap it in list(...))", _walks == [], _walks)

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else "FAILED")
sys.exit(1 if failed else 0)
