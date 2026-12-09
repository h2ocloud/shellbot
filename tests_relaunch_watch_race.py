#!/usr/bin/env python3
"""Relaunching a tab while the tmux watch runs: the tab and its config rows stay.

A relaunch (`sfctl relaunch --if-idle`, the page's restart-CLI button, an account switch) kills the old
Session (its tmux session goes with it), builds a new one under the same id and tmux name, and only then
puts it in `Api.sessions`. The tmux watch runs every few seconds on the status monitor's thread. When a
round lands in that gap, the tab is missing from `list-sessions`, it was idle and it is the only one
missing: the watch's rule for a program that ended normally. The app then removed the tab by id, taking
the new tab or the config rows that belong to it (label, bot binding and avatar, account row).

  1. a watch round between the old Session's kill and the new one being put back
  2. a round that judges the old Session in that gap, and removes after the new one is back
  3. a tab whose program really ended, relaunched while the watch is removing it: only the old object goes
  4. close_session kills the program even when the config cannot be written
  5. the page is told when the watch removes a tab
  6. every place that adds or pops a tab does it under the lock the watch compares in

No tmux is started: `list-sessions` is a fake answer, and the Session class a stand-in.
Run: .venv/bin/python tests_relaunch_watch_race.py
"""
import ast
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-relaunch-race-"))
os.environ["SHELLFRAME_BOTS_DIR"] = str(TMP / "bots")
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
sys.modules["webview"] = MagicMock()
sys.modules["bridge_telegram"] = MagicMock()
sys.path.insert(0, str(HERE))
os.environ.pop("SHELLFRAME_CONFIG_DIR", None)   # run directly from a shell that has it: never that folder, a test folder of its own (sf_config)
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "debug.log")
import main  # noqa: E402
import tmux_watch  # noqa: E402
from main import Api  # noqa: E402

if os.name == "nt":
    print("SKIP: the tmux watch does not run on Windows")
    sys.exit(0)

main.CONFIG_FILE = TMP / "config.json"
main.CONFIG_DIR = TMP / "cfg"
# A relaunch reads the account settings (`_account_config` → ACCOUNT_MANAGER.ensure), which looks for the
# machine's CLI logins and copies them into the config folder. This test is about tabs, not accounts:
# it must never read or copy a real login.
main.ACCOUNT_MANAGER.ensure = lambda cfg: False
passed = failed = 0
AVATAR = {"shape": "circle", "color": "blue"}
TMUX = set()            # the tmux sessions that exist: what the fake list-sessions answers


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


class Tab:
    """Stands in for Session. Its kill does what Session.kill does in that order (`_killed`, then `alive`, then
    the tmux session goes); building one runs `Tab.hook` first, while the old tab is dead and the new one
    is not in Api.sessions yet, and creates its tmux session after."""
    hook = None

    def __init__(self, sid, cmd="bash", cols=120, rows=30, on_data=None, tmux_name=None, account_refs=None,
                 label="", **kw):
        self.sid, self.cmd, self.cols, self.rows = sid, cmd, cols, rows
        self._tmux_name = tmux_name or f"sf_{sid}"
        self.account_refs = dict(account_refs or {})
        self._custom_label = label or None
        self.session_id = ""
        self._recent, self.lock = bytearray(), threading.Lock()
        self._startup_trust_pending, self._init_pending = True, True
        self._last_output_activity_time = 0.0
        self.alive = True
        hook, Tab.hook = Tab.hook, None
        if hook:
            hook(self)
        TMUX.add(self._tmux_name)

    def kill(self, kill_tmux=True):
        self._killed = True
        self.alive = False
        if kill_tmux:
            TMUX.discard(self._tmux_name)

    def exit(self):
        """Its program ends on its own (the person typed /exit): no `_killed`."""
        self.alive = False
        TMUX.discard(self._tmux_name)

    def write(self, text):
        pass


main.Session = Tab


def cfg_now():
    return json.loads(main.CONFIG_FILE.read_text(encoding="utf-8"))


def write_config():
    roster = {"Scribe": {"label": "Scribe", "cmd": "bash", "bot": {"memory": True, "avatar": AVATAR}}}
    cfg = {"settings": {"experimental_bots": True}, "agent_roster": roster,
           "bots_sessions": {"s5": {"bot": "Scribe", "avatar": AVATAR}},
           "session_labels": {"s1": "tab s1", "s5": "Scribe tab"},
           "accounts": {"sessions": {"s1": {}, "s5": {}}},
           "session_order": ["s1", "s5"]}
    main.CONFIG_FILE.write_text(json.dumps(cfg), encoding="utf-8")


def make_api():
    TMUX.clear()
    tabs = [Tab("s1", label="tab s1"), Tab("s5", label="Scribe tab")]
    api = Api.__new__(Api)
    api.sessions = {t.sid: t for t in tabs}
    api._disconnected = {}
    api._counter = 5
    api.bridge = api.line_bridge = None
    api._window = None
    api._output_event = threading.Event()
    api._status_tracker = main.agent_status.StatusTracker()
    api._hook_events, api._status_cache = {}, {}
    api._manifest_hold_until = 0.0
    api.ui_told = []
    api._notify_ui_sessions_changed = lambda: api.ui_told.append(time.time())
    api._plugin_dispatch_session_close = lambda sid: None
    api._bots_divert_close = lambda sid, reason: False
    api.notices = []
    api._tmux_lost_notice = lambda sids, server_gone: api.notices.append(sorted(sids))
    api._start_startup_trust_watcher = lambda sid, s: None
    api._bots_tab_launch_cmd = lambda sid, cmd: cmd
    api._sync_bridge_sessions = lambda: None
    api._tmux_watch_bin = lambda: "fake-tmux"
    api._last_states().update({"s1": "idle", "s5": "idle"})      # the status monitor saw both idle
    api.clock = 1000.0
    return api


def tick(api):
    api.clock += tmux_watch.CHECK_EVERY_S + 0.1
    api._tmux_watch_tick(api.clock)


tmux_watch.probe = lambda tmux_bin, timeout=3.0: (tmux_watch.OK, set(TMUX))


def log_text():
    try:
        return Path(sf_log.DEBUG_LOG).read_text(encoding="utf-8")
    except OSError:
        return ""


def kept(api, old, what):
    """The tab and everything the app keeps for it are there, under a new object."""
    cfg = cfg_now()
    new = api.sessions.get("s5")
    manifest = [e.get("sid") for e in cfg.get("session_manifest") or []]
    check(f"{what}: the tab is still in the app, as the new object", new is not None and new is not old, sorted(api.sessions))
    check(f"{what}: its label is kept", (cfg.get("session_labels") or {}).get("s5") == "Scribe tab", cfg.get("session_labels"))
    check(f"{what}: its bot binding and avatar are kept",
          (cfg.get("bots_sessions") or {}).get("s5") == {"bot": "Scribe", "avatar": AVATAR}, cfg.get("bots_sessions"))
    check(f"{what}: its account row is kept", "s5" in ((cfg.get("accounts") or {}).get("sessions") or {}),
          cfg.get("accounts"))
    check(f"{what}: the manifest has it", "s5" in manifest, manifest)


# ── 1. a watch round in the gap ─────────────────────────────────────────────
print("1. a watch round between the old tab's kill and the new tab being put back")
write_config()
api = make_api()
old = api.sessions["s5"]
mark = len(log_text())
seen = {}


def _round_in_gap(new):
    seen["old_killed"] = getattr(old, "_killed", False) and "sf_s5" not in TMUX and api.sessions.get("s5") is old
    tick(api)


Tab.hook = _round_in_gap
res = json.loads(api.relaunch_session("s5"))
check("the round ran while the old tab was killed and its tmux session gone", seen.get("old_killed") is True, seen)
check("the relaunch reports success", res.get("success") is True, res)
kept(api, old, "relaunch")
check("the watch did not call it ended", "tmux sessions: ended" not in log_text()[mark:], log_text()[mark:][-300:])
tick(api)
check("the next round, with the new tmux session there, leaves it alone",
      api.sessions.get("s5") is not None and api.sessions["s5"].alive and api.notices == [], api.notices)

# ── 2. judged in the gap, removed after the new tab is back ─────────────────
print("2. a round that judges the old tab in the gap and removes after the relaunch finished")
write_config()
api = make_api()
old = api.sessions["s5"]
marked, go = threading.Event(), threading.Event()
_real_persist = api._persist_session_manifest
watch = {}


def _persist(*a, **k):
    if threading.current_thread() is watch.get("thread"):
        marked.set()                     # the round has judged it ended; the relaunch now finishes
        go.wait(5)
    return _real_persist(*a, **k)


api._persist_session_manifest = _persist


def _round_starts_in_gap(new):
    watch["thread"] = threading.Thread(target=tick, args=(api,), daemon=True)
    watch["thread"].start()
    deadline = time.time() + 3
    while time.time() < deadline and not marked.is_set() and watch["thread"].is_alive():
        time.sleep(0.01)


Tab.hook = _round_starts_in_gap
res = json.loads(api.relaunch_session("s5"))
go.set()
watch["thread"].join(5)
check("the relaunch reports success", res.get("success") is True, res)
kept(api, old, "judged in the gap")

# ── 3. a tab that really ended, relaunched while the watch removes it ───────
print("3. a tab whose program ended, relaunched between the watch's verdict and its removal")
write_config()
api = make_api()
old = api.sessions["s5"]
old.exit()
_real_persist = api._persist_session_manifest
during = {}


def _persist_and_relaunch(*a, **k):
    if not during:                       # the watch's own write, after its verdict: a relaunch lands here
        during["res"] = None             # (the relaunch's own write comes back through here)
        during["res"] = json.loads(api.relaunch_session("s5"))
    return _real_persist(*a, **k)


api._persist_session_manifest = _persist_and_relaunch
tick(api)
check("the watch judged the old tab ended (its program exited)", getattr(old, "_ended", False) is True)
check("the relaunch in between succeeded", (during.get("res") or {}).get("success") is True, during)
kept(api, old, "ended then relaunched")

# ── 4. close_session when the config cannot be written ──────────────────────
print("4. closing a tab kills its program even when the config cannot be written")
write_config()
api = make_api()
gone = api.sessions["s5"]
_save, _update = main.save_config, main.update_config


def _refuse(*a, **k):
    raise OSError("config not writable")


main.save_config = main.update_config = _refuse
api._persist_session_manifest = lambda *a, **k: None
_swallowed = []
_real_swallow = main._swallow
main._swallow = lambda ctx: _swallowed.append(ctx)
try:
    api.close_session("s5")
    raised = ""
except Exception as e:                  # noqa: BLE001
    raised = repr(e)
finally:
    main.save_config, main.update_config = _save, _update
    main._swallow = _real_swallow
check("the program is killed (its tmux session is gone)", getattr(gone, "_killed", False) and "sf_s5" not in TMUX,
      sorted(TMUX))
check("the tab is out of the app", "s5" not in api.sessions, sorted(api.sessions))
check("the close does not fail on the config write; the failure is logged with the tab's id",
      raised == "" and any("s5" in c for c in _swallowed), (raised, _swallowed))

# ── 5. the page is told ──────────────────────────────────────────────────────
print("5. the page is told when the watch removes a tab")
write_config()
api = make_api()
api.sessions["s5"].exit()
tick(api)
check("the ended tab is removed", "s5" not in api.sessions, sorted(api.sessions))
check("and the page is told the tab list changed", len(api.ui_told) >= 1, api.ui_told)

# ── 6. one lock for adding and popping tabs ─────────────────────────────────
# The watch compares the object under an id and pops it under Api._SESSIONS_LOCK. A place that puts a tab
# under an id outside that lock can slip between the compare and the pop.
print("6. every `self.sessions[id] = …` and `self.sessions.pop(…)` is under Api._SESSIONS_LOCK")


def _is_sessions(node):
    return isinstance(node, ast.Attribute) and node.attr == "sessions" and isinstance(node.value, ast.Name) \
        and node.value.id == "self"


outside, inside = [], 0
for _p in sorted(HERE.glob("*.py")):
    if _p.name.startswith(("tests_", "test_")):
        continue
    tree = ast.parse(_p.read_text(encoding="utf-8"))
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    for node in ast.walk(tree):
        hit = None
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Subscript) and _is_sessions(t.value) for t in node.targets):
            hit = node
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "pop" \
                and _is_sessions(node.func.value):
            hit = node
        if hit is None:
            continue
        up, locked = parents.get(hit), False
        while up is not None and not isinstance(up, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if isinstance(up, ast.With) and any(isinstance(i.context_expr, ast.Attribute)
                                                and i.context_expr.attr == "_SESSIONS_LOCK" for i in up.items):
                locked = True
                break
            up = parents.get(up)
        if locked:
            inside += 1
        else:
            outside.append(f"{_p.name}:{hit.lineno}")
check("none outside the lock", outside == [], outside)
check("and the lock is in use (restart, soft restore, tmux restore, new tab, removal)", inside >= 5, inside)

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else "FAILED")
sys.exit(1 if failed else 0)
