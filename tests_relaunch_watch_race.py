#!/usr/bin/env python3
"""Relaunching a tab while the tmux watch runs: the tab and its config rows stay.

A relaunch (`sfctl relaunch --if-idle`, the page's restart-CLI button, an account switch) kills the old
Session (its tmux session goes with it), builds a new one under the same id and tmux name, and only then
puts it in `Api.sessions`. The tmux watch runs every few seconds on the status monitor's thread. When a
round lands in that gap, the tab is missing from `list-sessions`, it was idle and it is the only one
missing: the watch's rule for a program that ended normally. The app then removed the tab by id, taking
the new tab or the config rows that belong to it (label, bot binding and avatar, account row).

  1. a watch round between the old Session's kill and the new one being put back
  2. a program that ended on its own, judged by the watch before a relaunch reads it, and the removal coming
     after the relaunch started: the relaunch decides, the rows stay
  3. a tab whose program really ended, relaunched while the watch is removing it: only the old object goes
  4. close_session kills the program even when the config cannot be written
  5. the page is told when the watch removes a tab
  6. every place that adds or pops a tab goes through one helper each, under the lock the watch compares in
  7. a program that ended on its own, a relaunch reading it, and a watch round before the kill: no verdict
  8. a tab closed while it is being relaunched stays closed: the new program is killed, the relaunch fails
  9. a relaunched tab whose new program exits at once: kept and marked disconnected, told once, rows kept
 10. a relaunch whose new program cannot start after the kill: kept and marked disconnected, rows kept, and
     another tab that ends normally afterwards is still removed quietly
 11. a bridge that fails to let go of a closed tab: the program is still killed
 12. a relaunch, the old program's SessionEnd hook arriving after the new one is put there, and the new program
     exiting at once: kept and marked disconnected, told once, rows kept
 13. a relaunch, a screen read showing the new program idle, and the program exiting within tmux_watch.FRESH_S: the same
 14. a program put there more than tmux_watch.FRESH_SEEN_S ago that ends while idle: still removed within seconds
 15. a program that vanishes at 29 s, idle: the check after 30 s that would mark it judges it the same, kept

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
import api_status  # noqa: E402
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

# ── 2. judged before the relaunch reads it, removed after the relaunch started ─
print("2. the watch judges an ended tab, a relaunch starts on it, then the watch comes to remove it")
write_config()
api = make_api()
old = api.sessions["s5"]
old.exit()                               # the CLI ended on its own, idle: the watch's rule for a normal end
mark = len(log_text())
judged, go, started, go_on = threading.Event(), threading.Event(), threading.Event(), threading.Event()
_real_persist = api._persist_session_manifest
watch, relaunch = {}, {}


def _persist(*a, **k):
    if threading.current_thread() is watch.get("thread") and not judged.is_set():
        judged.set()                     # the round has judged it ended, and has not removed it yet
        go.wait(5)
    return _real_persist(*a, **k)


def _launch_cmd(sid, cmd):               # inside the relaunch: it has read the tab, nothing is killed yet
    started.set()
    go_on.wait(5)
    return cmd


api._persist_session_manifest = _persist
api._bots_tab_launch_cmd = _launch_cmd
watch["thread"] = threading.Thread(target=tick, args=(api,), daemon=True)
watch["thread"].start()
judged.wait(5)
relaunch["thread"] = threading.Thread(target=lambda: relaunch.update(res=json.loads(api.relaunch_session("s5"))),
                                      daemon=True)
relaunch["thread"].start()
started.wait(5)
go.set()                                 # the watch goes on to remove what it judged
watch["thread"].join(5)
go_on.set()
relaunch["thread"].join(5)
check("the watch really judged the tab ended", judged.is_set() and getattr(old, "_ended", False) is True
      and "tmux sessions: ended ['s5']" in log_text()[mark:], log_text()[mark:][-300:])
check("the relaunch reports success", (relaunch.get("res") or {}).get("success") is True, relaunch)
kept(api, old, "judged, then relaunched before the removal")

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

# ── 6. one helper each for putting and popping tabs, under one lock ─────────
# The watch compares the object under an id and pops it under Api._SESSIONS_LOCK (Api._take_session). Every put
# goes through Api._put_session, under the same lock, which also drops the id's last known state.
print("6. every `self.sessions[id] = …` is in _put_session and every `self.sessions.pop(…)` in _take_session, under the lock")


def _is_sessions(node):
    return isinstance(node, ast.Attribute) and node.attr == "sessions" and isinstance(node.value, ast.Name) \
        and node.value.id == "self"


wrong, where = [], {"put": [], "pop": []}
for _p in sorted(HERE.glob("*.py")):
    if _p.name.startswith(("tests_", "test_")):
        continue
    tree = ast.parse(_p.read_text(encoding="utf-8"))
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    for node in ast.walk(tree):
        kind = None
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Subscript) and _is_sessions(t.value) for t in node.targets):
            kind = "put"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "pop" \
                and _is_sessions(node.func.value):
            kind = "pop"
        if kind is None:
            continue
        up, locked = parents.get(node), False
        while up is not None and not isinstance(up, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if isinstance(up, ast.With) and any(isinstance(i.context_expr, ast.Attribute)
                                                and i.context_expr.attr == "_SESSIONS_LOCK" for i in up.items):
                locked = True
            up = parents.get(up)
        fn = up.name if up is not None else "<module>"
        where[kind].append(f"{_p.name}:{fn}")
        if not locked or fn != {"put": "_put_session", "pop": "_take_session"}[kind]:
            wrong.append(f"{_p.name}:{node.lineno} {kind} in {fn} locked={locked}")
check("none elsewhere, none outside the lock", wrong == [], wrong)
check("and both helpers are there", where["put"] == ["main.py:_put_session"] and where["pop"] == ["main.py:_take_session"],
      where)
api = make_api()
api._last_states()["s5"] = "idle"
if hasattr(api, "_put_session"):
    api._put_session("s5", Tab("s5"))
check("a put drops the id's last known state (a new program is judged as unknown)", "s5" not in api._last_states(),
      api._last_states())

# ── 7. ended on its own, a relaunch reads it, a watch round before the kill ─
print("7. a program that ended on its own; a relaunch has read the tab; a watch round runs before the kill")
write_config()
api = make_api()
old = api.sessions["s5"]
old.exit()
mark = len(log_text())
seen = {}


def _round_before_kill(sid, cmd):
    seen["before_kill"] = not getattr(old, "_killed", False) and api.sessions.get("s5") is old
    tick(api)
    return cmd


api._bots_tab_launch_cmd = _round_before_kill
res = json.loads(api.relaunch_session("s5"))
check("the round ran after the relaunch read the tab and before its kill", seen.get("before_kill") is True, seen)
check("the watch did not judge it (a relaunch had started on it)", "tmux sessions: ended" not in log_text()[mark:],
      log_text()[mark:][-300:])
check("the relaunch reports success", res.get("success") is True, res)
kept(api, old, "ended, relaunch read it, round before the kill")

# ── 8. closed while being relaunched ────────────────────────────────────────
print("8. a tab closed while it is being relaunched stays closed")
write_config()
api = make_api()
old = api.sessions["s5"]
mark = len(log_text())


def _close_meanwhile(sid, cmd):
    api.close_session("s5")
    return cmd


api._bots_tab_launch_cmd = _close_meanwhile
res = json.loads(api.relaunch_session("s5"))
check("the relaunch reports a failure", res.get("success") is False, res)
check("the tab stays out of the app", "s5" not in api.sessions, sorted(api.sessions))
check("the new program was killed (no tmux session left under its name)", "sf_s5" not in TMUX, sorted(TMUX))
check("its rows went with the close", (cfg_now().get("bots_sessions") or {}).get("s5") is None
      and "s5" not in (cfg_now().get("session_labels") or {}), cfg_now().get("bots_sessions"))


def wait_notices(api, n, secs=1.0):
    deadline = time.time() + secs
    while time.time() < deadline and len(api.notices) < n:
        time.sleep(0.01)


def disconnected_and_kept(api, what, obj=None):
    s = api.sessions.get("s5")
    cfg = cfg_now()
    check(f"{what}: the tab is kept", s is not None and (obj is None or s is obj), sorted(api.sessions))
    check(f"{what}: marked disconnected (Reconnect)", getattr(s, "_tmux_gone", False) is True)
    check(f"{what}: its label, bot binding and account row are kept",
          (cfg.get("session_labels") or {}).get("s5") == "Scribe tab"
          and (cfg.get("bots_sessions") or {}).get("s5") == {"bot": "Scribe", "avatar": AVATAR}
          and "s5" in ((cfg.get("accounts") or {}).get("sessions") or {}), cfg)


# ── 9. the relaunched program exits at once ─────────────────────────────────
print("9. a relaunched tab whose new program exits at once (a --resume that finds nothing, a broken update)")
write_config()
api = make_api()
mark = len(log_text())
res = json.loads(api.relaunch_session("s5"))
new = api.sessions.get("s5")
check("the relaunch reports success", res.get("success") is True, res)
check("the old tab's 'idle' is not the new program's", "s5" not in api._last_states(), api._last_states())
new.exit()
for _ in range(4):
    tick(api)
wait_notices(api, 1)
check("not taken for a normal end", "tmux sessions: ended" not in log_text()[mark:], log_text()[mark:][-300:])
check("told once", api.notices == [["s5"]], api.notices)
disconnected_and_kept(api, "exits at once", new)

# ── 10. the new program cannot start after the kill ─────────────────────────
print("10. a relaunch whose new program cannot start after the old one was killed")
write_config()
api = make_api()
old = api.sessions["s5"]
mark = len(log_text())


def _cannot_start(new):
    raise RuntimeError("cannot start")


Tab.hook = _cannot_start
res = json.loads(api.relaunch_session("s5"))
Tab.hook = None
check("the relaunch reports a failure", res.get("success") is False, res)
check("no relaunch is left marked on it", getattr(old, "_relaunching", False) is False)
for _ in range(4):
    tick(api)
wait_notices(api, 1)
check("the watch keeps it: never taken for a normal end", "tmux sessions: ended" not in log_text()[mark:],
      log_text()[mark:][-300:])
check("told once", api.notices == [["s5"]], api.notices)
disconnected_and_kept(api, "cannot start", old)
api.sessions["s1"].exit()
tick(api)
wait_notices(api, 2, 0.3)
check("another tab that then ends normally is removed quietly", "s1" not in api.sessions and api.notices == [["s5"]],
      (sorted(api.sessions), api.notices))

# ── 11. a bridge that fails to let go ───────────────────────────────────────
print("11. closing a tab whose bridge fails to let go still kills its program")
write_config()
api = make_api()
gone = api.sessions["s5"]


class _Bridge:
    def unregister_session(self, sid):
        raise RuntimeError("bridge busy")

    def refresh_commands(self):
        pass


api.bridge = _Bridge()
api._persist_session_manifest = lambda *a, **k: None
_real_swallow = main._swallow
main._swallow = lambda ctx: None
try:
    api.close_session("s5")
    raised = ""
except Exception as e:                  # noqa: BLE001
    raised = repr(e)
finally:
    main._swallow = _real_swallow
check("the program is killed", getattr(gone, "_killed", False) and "sf_s5" not in TMUX, (raised, sorted(TMUX)))
check("the tab is out of the app and its rows are gone", "s5" not in api.sessions
      and (cfg_now().get("bots_sessions") or {}).get("s5") is None, sorted(api.sessions))

FRESH = getattr(tmux_watch, "FRESH_S", 30.0)
FRESH_SEEN = getattr(tmux_watch, "FRESH_SEEN_S", FRESH)


def relaunched_then(api, before_exit):
    """Relaunch s5, run `before_exit` on the new tab, let it exit at once, and run four watch rounds."""
    res = json.loads(api.relaunch_session("s5"))
    new = api.sessions.get("s5")
    check("the relaunch reports success", res.get("success") is True, res)
    before_exit(new)
    new.exit()
    for _ in range(4):
        tick(api)
    wait_notices(api, 1)
    return new


# ── 12. the old program's SessionEnd after the put ──────────────────────────
print("12. relaunched; the old program's SessionEnd hook comes in after the new one is put there; the new one exits at once")
write_config()
api = make_api()
mark = len(log_text())
hook = {}


def _late_session_end(new):
    hook["res"] = api._on_agent_event({"sid": "s5", "event": "SessionEnd"})      # the real hook path
    hook["state"] = api._last_states().get("s5")


new = relaunched_then(api, _late_session_end)
check("the hook did write its state for the id", hook.get("state") == "done", hook)
check("not taken for a normal end", "tmux sessions: ended" not in log_text()[mark:], log_text()[mark:][-300:])
check("told once", api.notices == [["s5"]], api.notices)
disconnected_and_kept(api, "late SessionEnd", new)

# ── 13. a screen read showing the new program idle, then it exits ──────────
print("13. relaunched; the status monitor reads the new program as idle; it exits within FRESH_S")
write_config()
api = make_api()
mark = len(log_text())


def _seen_idle(new):
    api._last_states()["s5"] = "idle"            # what the status monitor writes for a live screen it reads as idle


new = relaunched_then(api, _seen_idle)
check("not taken for a normal end", "tmux sessions: ended" not in log_text()[mark:], log_text()[mark:][-300:])
check("told once", api.notices == [["s5"]], api.notices)
disconnected_and_kept(api, "seen idle, exits early", new)

# ── 14. older than FRESH_S, idle, ends: removed as before ───────────────────
print("14. a program put there more than FRESH_SEEN_S ago ends while idle: removed within seconds, no notice")
write_config()
api = make_api()
mark = len(log_text())


def _aged_and_idle(new):
    new._put_at = getattr(new, "_put_at", time.monotonic()) - (FRESH_SEEN + 1)
    api._last_states()["s5"] = "idle"


new = relaunched_then(api, _aged_and_idle)
check("judged a normal end", "tmux sessions: ended ['s5']" in log_text()[mark:], log_text()[mark:][-300:])
check("removed, with no notice", "s5" not in api.sessions and api.notices == [], (sorted(api.sessions), api.notices))
check("its rows went with it", (cfg_now().get("bots_sessions") or {}).get("s5") is None
      and "s5" not in (cfg_now().get("session_labels") or {}), cfg_now().get("bots_sessions"))

# ── 15. vanishes at 29 s; the second check comes after 30 s ────────────────
print("15. a relaunched program, idle, vanishes at 29 s: the next check (after 30 s) still holds it as unknown")
write_config()
api = make_api()
mark = len(log_text())
res = json.loads(api.relaunch_session("s5"))
new = api.sessions.get("s5")
check("the relaunch reports success", res.get("success") is True, res)
put_at = getattr(new, "_put_at", time.monotonic())
api._last_states()["s5"] = "idle"            # the status monitor has seen it idle by then
new._put_at = put_at - 29                    # 29 s in the table when it vanishes
new.exit()
tick(api)                                    # the first check finds it gone at 29 s
check("one check: not judged yet", "tmux sessions: ended" not in log_text()[mark:] and "s5" in api.sessions,
      log_text()[mark:][-300:])
new._put_at = put_at - 32.5                  # the next check, 3.5 s later: past FRESH_S
for _ in range(3):
    tick(api)
wait_notices(api, 1)
check("not taken for a normal end after FRESH_S either", "tmux sessions: ended" not in log_text()[mark:],
      log_text()[mark:][-300:])
check("told once", api.notices == [["s5"]], api.notices)
disconnected_and_kept(api, "vanished at 29 s", new)

# ── 16. two relaunches on the same tab overlap ──────────────────────────────
print("16. two overlapping relaunches on the same tab: the second fails as already relaunching, the tab stays alive")
write_config()
api = make_api()
old = api.sessions["s5"]
entered_a, release_a = threading.Event(), threading.Event()
res_a = {}


def _hold_a(sid, cmd):
    entered_a.set()
    release_a.wait(5)
    return cmd


api._bots_tab_launch_cmd = _hold_a
th_a = threading.Thread(target=lambda: res_a.update(json.loads(api.relaunch_session("s5"))), daemon=True)
th_a.start()
entered_a.wait(5)
res_b = json.loads(api.relaunch_session("s5"))
check("second relaunch fails and says the tab is already being relaunched",
      res_b.get("success") is False and "already being relaunched" in (res_b.get("message") or "").lower(), res_b)
check("first relaunch's mark was not cleared by the second", getattr(old, "_relaunching", False) is True)
release_a.set()
th_a.join(5)
check("first relaunch succeeds", res_a.get("success") is True, res_a)
check("tab stays alive in the app and in tmux",
      api.sessions.get("s5") is not None and api.sessions["s5"].alive and "sf_s5" in TMUX,
      (sorted(api.sessions), sorted(TMUX)))
kept(api, old, "overlapping relaunch")

# ── 17. put fails when another Session object already holds the id ──────────
print("17. put fails because another Session object took the id: its shared tmux session is not killed")
write_config()
api = make_api()
old = api.sessions["s5"]
winner = Tab("s5", label="Scribe tab")


def _swap_in_winner(new):
    api._put_session("s5", winner)


Tab.hook = _swap_in_winner
res_loser = json.loads(api.relaunch_session("s5"))
Tab.hook = None
check("loser relaunch reports failure", res_loser.get("success") is False, res_loser)
check("winner object stays in the tab table", api.sessions.get("s5") is winner, api.sessions.get("s5"))
check("shared tmux session is kept alive for the winner", "sf_s5" in TMUX, sorted(TMUX))

# ── 18. old Stop hook (done) does not leak into the new program via monitor ─
print("18. old program's done hook is cleared on put, so the status monitor does not mark the new program done")
write_config()
api = make_api()
api._on_agent_event({"sid": "s5", "event": "Stop"})
api._status_cache["s5"] = {
    "out_ts": 0.0, "computed_at": time.time(), "since_ts": time.time(),
    "result": {"state": "done", "dot": "", "summary": "", "activity": {}, "elapsed": 0}, "screen": "old",
}
res = json.loads(api.relaunch_session("s5"))
new = api.sessions.get("s5")
check("relaunch reports success", res.get("success") is True, res)
check("old hook event and status cache were dropped on put",
      "s5" not in api._hook_events and "s5" not in api._status_cache,
      (api._hook_events.get("s5"), api._status_cache.get("s5")))
seen_monitor = threading.Event()


class _MonitorWindow:
    def evaluate_js(self, js):
        seen_monitor.set()


api._blocked_cache = {}
api._status_started = False
api._CLAUDE_SETTINGS_PATH = TMP / "claude" / "settings.json"
api._CLAUDE_PROFILES_ROOT = TMP / "profiles"
api._sync_status_hooks_to_profiles = lambda: 0
api._notify_transitions = lambda out: None
api._connect_tick = lambda now: None
api._tasks_tick = lambda now: None
api._mention_names_tick = lambda now: None
api._blocked_reason_cached = lambda sid, out_ts, now: ""
api._push_observe = lambda out: None
api._auto_accept_startup_trust_prompt = lambda sid, s: None
real_watch_tick = api._tmux_watch_tick
api._tmux_watch_tick = lambda now: None
real_capture = api_status.capture_panes_tail
real_auto = list(api_status._AUTO_STATUS)
api_status._AUTO_STATUS[:] = [time.time() + 60, True]
api_status.capture_panes_tail = lambda names: {n: "Starting..." for n in names}
api._window = _MonitorWindow()
try:
    api._start_status_monitor()
    check("status monitor read the new program's screen", seen_monitor.wait(5))
finally:
    api._window = None
    api._tmux_watch_tick = real_watch_tick
    api_status.capture_panes_tail = real_capture
    api_status._AUTO_STATUS[:] = real_auto
check("after reading the new program's screen, _last_state is not done",
      api._last_states().get("s5") != "done", api._last_states())

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else "FAILED")
sys.exit(1 if failed else 0)
