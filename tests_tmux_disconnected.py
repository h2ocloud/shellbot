#!/usr/bin/env python3
"""Tabs whose tmux session is gone are never dropped: they stay, marked disconnected, until reconnected.

Seen on v0.74.0: the tmux server died while the app ran. Two sessions came back later; a restart
would then have reattached those two and rewritten the tab manifest from them alone, dropping the
other 24 tabs for good (the restore from the manifest ran only when tmux had no session at all).

  1. restore with 2 live tmux sessions + N missing: the 2 are attached, the N are kept in the
     manifest and listed as disconnected (sfctl list too), and a later persist does not drop them
  2. reconnect brings one back under the same sid with its conversation resumed; sfctl relaunch
     on a disconnected tab does the same; closing a disconnected tab removes it from the manifest
  3. the reboot path (tmux has no session at all) still recreates every tab
  4. while the app runs: the isolated tmux server is killed; the status monitor's check (one
     list-sessions per check) marks every tab disconnected after two checks, sends exactly one
     notice for the incident (phones, desktop, Telegram), sfctl list / state say disconnected
     (never idle or stuck), a slow tmux changes nothing, a tab whose session is back is cleared

tmux runs on an isolated server (`tmux -L <unique>`) created and killed here; skipped without tmux.
Run: .venv/bin/python tests_tmux_disconnected.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-tmuxgone-"))
sys.modules["webview"] = MagicMock()
sys.modules["bridge_telegram"] = MagicMock()
sys.path.insert(0, str(HERE))
os.environ.pop("SHELLFRAME_CONFIG_DIR", None)   # run directly from a shell that has it: never that folder, a test folder of its own (sf_config)
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "debug.log")
import main  # noqa: E402
import api_remote  # noqa: E402
from main import Api  # noqa: E402

REAL_TMUX = shutil.which("tmux")
if os.name == "nt" or not REAL_TMUX:
    print("SKIP: no tmux here")
    sys.exit(0)

main.CONFIG_FILE = TMP / "config.json"
main.CONFIG_DIR = TMP / "cfg"
LABEL = f"sfgone-{os.getpid()}"           # an isolated tmux server, never the app's own
WRAP = TMP / "tmux"
WRAP.write_text(f'#!/bin/sh\nunset TMUX TMUX_PANE\nexec "{REAL_TMUX}" -L {LABEL} "$@"\n')
WRAP.chmod(0o755)
os.environ["PATH"] = f"{TMP}{os.pathsep}{os.environ.get('PATH', '')}"   # a bare `tmux` anywhere reaches the isolated server
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def tmux(*args):
    return subprocess.run([str(WRAP), *args], capture_output=True, text=True, timeout=10)


def kill_isolated_server():
    tmux("kill-server")        # the wrapper always adds -L <LABEL>: only this test's server


class FakeSession:
    """Stands in for Session: no pty, no `tmux attach`; records how the tab was (re)created."""
    made = []

    def __init__(self, sid, cmd, cols, rows, on_data=None, tmux_name=None, account_refs=None, **kw):
        self.sid, self.cmd, self._tmux_name = sid, cmd, tmux_name or f"sf_{sid}"
        self.account_refs = dict(account_refs or {})
        self.alive = True
        self.cols, self.rows = cols, rows
        self.session_id = ""
        FakeSession.made.append((sid, cmd, tmux_name))

    def kill(self):
        self.alive = False


REAL_SESSION = main.Session                  # kept for the exact-name check, which runs the real kill()
main.Session = FakeSession
main._tmux_bin = lambda: str(WRAP)
main._has_tmux = lambda: True
main.IS_WIN = False
main._tmux_get_env = lambda name, key: ""
main.tab_delivery.resume = lambda api: None
main._claude_newest_transcript = lambda csid: ""
main._claude_home_of_transcript = lambda path: ""

CLAUDE = "claude --permission-mode bypassPermissions"
UUIDS = {f"s{i}": f"{i:08d}-aaaa-4aaa-8aaa-{i:012d}" for i in range(1, 7)}


def make_api():
    api = object.__new__(Api)
    api.sessions = {}
    api._disconnected = {}
    api._counter = 0
    api._output_event = threading.Event()
    api._start_startup_trust_watcher = lambda sid, s: None
    api._sync_bridge_sessions = lambda: None
    api._notify_ui_sessions_changed = lambda: None
    api._plugin_dispatch_session_close = lambda sid: None
    api._bots_divert_close = lambda sid, reason: False
    api._bots_tab_launch_cmd = lambda sid, cmd: cmd
    api._retry_failed_attach = lambda failed: None
    api._claude_transcript_exists = lambda csid: bool(csid)
    api.bridge = api.line_bridge = None
    api._hook_events = {}
    api._status_cache = {}
    api._manifest_hold_until = 0.0
    return api


def manifest():
    return json.loads(main.CONFIG_FILE.read_text(encoding="utf-8")).get("session_manifest") or []


def write_manifest(sids):
    entries = [{"sid": sid, "cmd": CLAUDE, "tmux_name": f"sf_{sid}", "label": f"tab {sid}",
                "claude_session_id": UUIDS[sid], "bridge_enabled": True, "order": i,
                "account_refs": {}} for i, sid in enumerate(sids)]
    main.CONFIG_FILE.write_text(json.dumps({
        "settings": {}, "session_manifest": entries, "session_order": list(sids),
        "session_labels": {sid: f"tab {sid}" for sid in sids}}), encoding="utf-8")


ALL = ["s1", "s2", "s3", "s4", "s5", "s6"]
try:
    print("1. restore: 2 tmux sessions alive, 4 gone")
    kill_isolated_server()
    for sid in ("s2", "s5"):
        r = tmux("new-session", "-d", "-s", f"sf_{sid}", "sleep 600")
        check(f"isolated tmux has sf_{sid}", r.returncode == 0, r.stderr)
    write_manifest(ALL)
    api = make_api()
    api._manifest_hold_until = time.monotonic() + api._MANIFEST_HOLD_S   # what the app's start sets
    out = json.loads(api.restore_tmux_sessions(120, 30))
    check("the 2 live sessions are attached", sorted(api.sessions) == ["s2", "s5"], sorted(api.sessions))
    check("the restore with live tmux sessions ends the manifest hold", api._manifest_hold_until == 0,
          api._manifest_hold_until)
    check("the restore answer lists the 2 attached", sorted(r["sid"] for r in out) == ["s2", "s5"], out)
    gone = api._disconnected_entries()
    check("the 4 missing are marked disconnected", sorted(gone) == ["s1", "s3", "s4", "s6"], sorted(gone))
    m = manifest()
    check("the manifest still has all 6 tabs, in their order", [e["sid"] for e in m] == ALL, [e["sid"] for e in m])
    by = {e["sid"]: e for e in m}
    check("a disconnected tab keeps its label, cmd and conversation id",
          by["s3"].get("label") == "tab s3" and by["s3"].get("cmd") == CLAUDE
          and by["s3"].get("claude_session_id") == UUIDS["s3"], by["s3"])
    check("no tab was spawned for the missing ones (no silent auto-restart)",
          sorted(sid for sid, _c, _t in FakeSession.made) == ["s2", "s5"], FakeSession.made)
    check("a new tab's id goes above the disconnected ones", api._next_sid() == "s7", api._counter)

    api._persist_session_manifest()                                  # any later write (a rename, a drag, ...)
    check("a later persist keeps the disconnected tabs", [e["sid"] for e in manifest()] == ALL,
          [e["sid"] for e in manifest()])
    api._persist_session_manifest(preferred_order=["s5", "s2"])     # a drag from the page: only the tabs it shows
    order = [e["sid"] for e in manifest()]
    check("a drag that names only the live tabs keeps the disconnected ones",
          sorted(order) == sorted(ALL) and order.index("s5") < order.index("s2"), order)
    write_manifest(ALL)                                              # back to the saved order for what follows
    api._persist_session_manifest()

    print("   sfctl list")
    res = api_remote.RemoteApiMixin._execute_sfctl(api, "list", {})
    rows = {r["sid"]: r for r in res["details"]["sessions"]}
    check("sfctl list shows all 6 tabs", sorted(rows) == ALL, sorted(rows))
    check("a disconnected tab is listed as disconnected, not idle",
          rows["s3"].get("disconnected") is True and rows["s3"]["agent_state"] == "disconnected"
          and rows["s3"]["alive"] is False and rows["s3"]["label"] == "tab s3", rows["s3"])
    check("a live tab is not marked disconnected", not rows["s2"].get("disconnected"), rows["s2"])
    page = {r["sid"]: r for r in json.loads(api.list_sessions())}
    check("the page's tab list has all 6, the 4 missing marked disconnected (shown with Reconnect)",
          sorted(page) == ALL and all(page[x].get("disconnected") is True for x in ("s1", "s3", "s4", "s6"))
          and not page["s2"].get("disconnected") and page["s3"].get("label") == "tab s3", page)
    st = api_remote.RemoteApiMixin._execute_sfctl(api, "state", {"sid": "s3"})
    row = (st.get("details") or {}).get("states", [{}])[0]
    check("sfctl state on a restored-disconnected tab answers disconnected (not 'no such session')",
          st.get("success") and row.get("agent_state") == "disconnected" and row.get("needs_attention") is True, st)

    print("2. reconnect")
    FakeSession.made.clear()
    r = json.loads(api.reconnect_session("s3"))
    check("reconnect succeeds", r.get("success") is True, r)
    s3 = api.sessions.get("s3")
    check("it comes back under the same sid, on the same tmux name",
          s3 is not None and FakeSession.made and FakeSession.made[0][0] == "s3"
          and FakeSession.made[0][2] == "sf_s3", FakeSession.made)
    check("its conversation is resumed (--resume <its uuid>)",
          s3 is not None and f"--resume {UUIDS['s3']}" in s3.cmd and r.get("resumed") == UUIDS["s3"], (s3 and s3.cmd, r))
    check("its label comes back", getattr(s3, "_custom_label", None) == "tab s3")
    check("it is no longer disconnected", "s3" not in api._disconnected_entries())
    check("the manifest still has all 6", [e["sid"] for e in manifest()] == ALL)

    res = api_remote.RemoteApiMixin._execute_sfctl(api, "relaunch", {"sid": "s4"})
    check("sfctl relaunch on a disconnected tab reconnects it (same sid, resumed)",
          res.get("success") is True and "s4" in api.sessions
          and f"--resume {UUIDS['s4']}" in api.sessions["s4"].cmd, res)

    r = json.loads(api.reconnect_session("s99"))
    check("reconnect of an unknown tab fails cleanly", r.get("success") is False, r)

    api.close_session("s6", reason="manual")
    check("closing a disconnected tab removes it from the manifest",
          [e["sid"] for e in manifest()] == ["s1", "s2", "s3", "s4", "s5"], [e["sid"] for e in manifest()])
    check("and from the disconnected list", "s6" not in api._disconnected_entries())
    labels = json.loads(main.CONFIG_FILE.read_text(encoding="utf-8")).get("session_labels", {})
    check("and its saved label", "s6" not in labels, labels)
    api.close_session("s5", reason="manual")
    check("a live tab closed right after the restore leaves the manifest",
          [e["sid"] for e in manifest()] == ["s1", "s2", "s3", "s4"], [e["sid"] for e in manifest()])

    print("   a bare tmux name also matches a longer one: every session target is exact")
    kill_isolated_server()
    tmux("new-session", "-d", "-s", "sf_s25", "sleep 600")
    check("tmux itself: a bare `has-session -t sf_s2` finds sf_s25 (why the app must write =sf_s2)",
          tmux("has-session", "-t", "sf_s2").returncode == 0)
    check("the app does not take sf_s25 for the gone sf_s2", main._tmux_session_exists("sf_s2") is False)
    check("…and still finds sf_s25 itself", main._tmux_session_exists("sf_s25") is True)
    ks = object.__new__(REAL_SESSION)
    ks._killed, ks.alive, ks.master_fd, ks.child_pid, ks._tmux_name = False, True, None, None, "sf_s2"
    ks.kill()
    check("closing the gone tab s2 does not close sf_s25", tmux("has-session", "-t", "=sf_s25").returncode == 0,
          tmux("ls").stdout)
    gone2 = FakeSession("s2", CLAUDE, 120, 30, tmux_name="sf_s2")
    gone2.alive, gone2._tmux_gone = False, True
    sent = make_api()._send_text_to_session(gone2, "echo HIT-S25", submit=True)
    pane = tmux("capture-pane", "-p", "-t", "=sf_s25:").stdout
    check("a send to the gone tab is refused before tmux runs (nothing reaches sf_s25)",
          sent is False and "HIT-S25" not in pane, (sent, pane[-200:]))
    kill_isolated_server()

    print("3. reboot path: tmux has no session at all")
    kill_isolated_server()
    write_manifest(ALL)
    FakeSession.made.clear()
    api = make_api()
    api._manifest_hold_until = time.monotonic() + api._MANIFEST_HOLD_S
    out = json.loads(api.restore_tmux_sessions(120, 30))
    check("every tab is recreated", sorted(api.sessions) == ALL, sorted(api.sessions))
    check("the hold ends when the whole restore is done", api._manifest_hold_until == 0, api._manifest_hold_until)
    check("each resumes its conversation",
          all(f"--resume {UUIDS[sid]}" in api.sessions[sid].cmd for sid in ALL),
          {sid: api.sessions[sid].cmd for sid in api.sessions})
    check("none is left disconnected", not api._disconnected_entries())
    check("the manifest has all 6", [e["sid"] for e in manifest()] == ALL)

    print("4. the tmux server dies while the app runs")
    import tmux_watch  # noqa: E402
    import api_status  # noqa: E402
    kill_isolated_server()
    api = make_api()
    labels = {"s1": "writer", "s2": "research", "s3": "shell"}
    for sid in ("s1", "s2", "s3"):
        r = tmux("new-session", "-d", "-s", f"sf_{sid}", "sleep 600")
        check(f"isolated tmux has sf_{sid}", r.returncode == 0, r.stderr)
        fs = FakeSession(sid, CLAUDE, 120, 30, tmux_name=f"sf_{sid}")
        fs._custom_label = labels[sid]
        api.sessions[sid] = fs
    notices = []
    api._tmux_lost_notice = lambda sids, server_gone: notices.append((sorted(sids), server_gone))
    probes = []
    real_probe = tmux_watch.probe
    tmux_watch.probe = lambda t, timeout=3.0: probes.append(t) or real_probe(t, timeout)
    clock = [1000.0]

    def tick():
        clock[0] += tmux_watch.CHECK_EVERY_S + 0.1
        api._tmux_watch_tick(clock[0])
        time.sleep(0.05)                  # the notice runs on its own thread

    tick(); tick()
    check("all sessions alive: nothing marked", not any(api._tab_disconnected(x) for x in labels))
    n0 = len(probes)
    api._tmux_watch_tick(clock[0] + 0.1)
    check("checks are rate-limited (no tmux call within CHECK_EVERY_S)", len(probes) == n0, probes)
    check("one list-sessions per check, not one per tab", n0 == 2, n0)
    kill_isolated_server()
    tick()
    check("one missed check is not enough (a relaunch replaces a session for a moment)",
          not any(api._tab_disconnected(x) for x in labels) and not notices)
    tick()
    check("the second missed check marks every tab disconnected",
          all(api._tab_disconnected(x) for x in labels), {x: api._tab_disconnected(x) for x in labels})
    check("the tabs are kept (never closed or killed)",
          sorted(api.sessions) == ["s1", "s2", "s3"] and all(s.alive for s in api.sessions.values()))
    check("exactly one notice, naming all tabs, saying the server stopped",
          notices == [(["s1", "s2", "s3"], True)], notices)
    for _ in range(4):
        tick()
    check("no further notice while they stay disconnected", len(notices) == 1, notices)

    for x in api.sessions.values():
        x.alive = False                   # what the tmux attach clients do when the server dies
    page = {r["sid"]: r for r in json.loads(api.list_sessions())}
    check("the page keeps the tabs (process ended with the server) and marks them disconnected",
          sorted(page) == ["s1", "s2", "s3"] and all(r.get("disconnected") is True for r in page.values()), page)

    print("   sfctl list / state")
    main.agent_status.last_error = lambda ctx: ""
    res = api_remote.RemoteApiMixin._execute_sfctl(api, "list", {})
    rows = {r["sid"]: r for r in res["details"]["sessions"]}
    check("sfctl list: every tab is disconnected, none idle or stuck",
          all(rows[x]["agent_state"] == "disconnected" and rows[x]["disconnected"] is True for x in labels), rows)
    st = api_remote.RemoteApiMixin._execute_sfctl(api, "state", {"sid": "s2"})
    row = (st.get("details") or {}).get("states", [{}])[0]
    check("sfctl state <tab>: disconnected and needs attention",
          st.get("success") and row.get("agent_state") == "disconnected" and row.get("needs_attention") is True, st)
    st = api_remote.RemoteApiMixin._execute_sfctl(api, "state", {"all": True})
    check("sfctl state --all lists the 3 as needing attention",
          st.get("success") and len(st["details"]["states"]) == 3, st)

    relaunched = []
    api.relaunch_session = lambda sid: relaunched.append(sid) or json.dumps({"success": True, "sid": sid})
    r = json.loads(api.reconnect_session("s2"))          # a tab lost while the app ran: the relaunch path
    check("reconnect on a tab lost while the app ran goes through relaunch_session (same sid, --resume)",
          relaunched == ["s2"] and r.get("success") is True, (relaunched, r))
    del api.relaunch_session

    print("   the page: a disconnected tab is shown with a Reconnect button")
    page_src = (HERE / "web" / "index.html").read_text(encoding="utf-8")
    sync = page_src.split("const backendSids = new Set(", 1)[1].split("if (Date.now() - _localOrderPushedAt > 3000) {", 1)[0]
    start = page_src.split("const existing = JSON.parse(await pywebview.api.list_sessions());", 1)[1][:900]
    check("the 1.5 s sync and the start-up restore both mark disconnected tabs",
          "markDisconnected(s.sid, !!s.disconnected)" in sync and "markDisconnected(s.sid, !!s.disconnected)" in start)
    helper = page_src.split("function markDisconnected(", 1)[1].split("async function _reconnectSession(", 1)[0]
    check("the banner's button calls reconnect_session (same sid, resumed)",
          "pywebview.api.reconnect_session(sid" in helper and "t('tabReconnect')" in helper
          and "t('tabDisconnectedHint')" in helper)
    check("the tab bar marks a disconnected tab", "s.disconnected ? ' disconnected' : ''" in page_src
          and "t('tabDisconnected')" in page_src.split("function renderTabs()", 1)[1][:2500])

    print("   a program that exits alone is not an incident")
    OK, GONE = tmux_watch.OK, tmux_watch.GONE
    three = {"a": "sf_a", "b": "sf_b", "c": "sf_c"}
    w = tmux_watch.Watch()
    w.observe(OK, {"sf_a", "sf_b", "sf_c"}, three)
    out = [w.observe(OK, {"sf_a", "sf_b"}, three) for _ in range(4)]
    check("one session ending while the server answers (/exit) marks nothing and tells no one",
          not w.flagged and all(o == ([], [], []) for o in out), (w.flagged, out))
    out = [w.observe(GONE, set(), three) for _ in range(2)]
    check("the server going later marks the other tabs, not the one whose program exited",
          w.flagged == {"a", "b"} and out[1] == (["a", "b"], [], []), (w.flagged, out))
    w = tmux_watch.Watch()
    w.observe(OK, {"sf_a", "sf_b", "sf_c"}, three)
    first, second = w.observe(OK, {"sf_c"}, three), w.observe(OK, {"sf_c"}, three)
    check("two sessions going in the same check are an incident (marked on the second check)",
          first == ([], [], []) and second == (["a", "b"], [], []), (first, second))
    one = {"a": "sf_a"}
    w = tmux_watch.Watch()
    w.observe(OK, {"sf_a"}, one)
    out = [w.observe(GONE, set(), one) for _ in range(3)]
    check("the last tab's program exiting (tmux stops with its last session) marks nothing",
          not w.flagged and all(o == ([], [], []) for o in out), out)
    w.observe(OK, {"sf_a"}, one)
    check("a tab that ended alone and has a session again is watched again", not w.ended, w.ended)

    print("   a slow tmux, a tab that comes back, a new incident")
    tmux_watch.probe = lambda t, timeout=3.0: (tmux_watch.UNKNOWN, set())
    api2 = make_api()
    api2.sessions["s9"] = FakeSession("s9", CLAUDE, 120, 30, tmux_name="sf_s9")
    api2._tmux_lost_notice = lambda sids, server_gone: notices.append(("api2", sids))
    for _ in range(5):
        clock[0] += tmux_watch.CHECK_EVERY_S + 0.1
        api2._tmux_watch_tick(clock[0])
    check("a tmux that does not answer (timeout, error) marks nothing",
          not api2._tab_disconnected("s9") and len(notices) == 1, notices)
    tmux_watch.probe = real_probe
    r = tmux("new-session", "-d", "-s", "sf_s1", "sleep 600")
    tick()
    check("a tab whose session is back is no longer disconnected",
          not api._tab_disconnected("s1") and api._tab_disconnected("s2"))
    tick()
    check("no notice when tabs come back", len(notices) == 1, notices)
    api.sessions["s2"] = FakeSession("s2", CLAUDE, 120, 30, tmux_name="sf_s2")   # what a relaunch does
    api.sessions.pop("s3")                                                       # closed
    tmux("new-session", "-d", "-s", "sf_s2", "sleep 600")
    tick()
    check("relaunched and closed tabs end the incident", not api._tmux_watch.flagged, api._tmux_watch.flagged)
    kill_isolated_server()
    tick(); tick()
    check("a new incident later gets its own single notice",
          len(notices) == 2 and notices[1] == (["s1", "s2"], True), notices)
    for sid in ("s7", "s8"):                                         # s1 and s2 stay disconnected, unhandled
        tmux("new-session", "-d", "-s", f"sf_{sid}", "sleep 600")
        api.sessions[sid] = FakeSession(sid, CLAUDE, 120, 30, tmux_name=f"sf_{sid}")
        api._last_states()[sid] = "working"                            # killed while working = an incident
    tick(); tick()
    check("two more tabs, alive: no notice", len(notices) == 2 and not api._tab_disconnected("s7"), notices)
    tmux("kill-session", "-t", "sf_s7")
    tmux("kill-session", "-t", "sf_s8")
    tick(); tick()
    check("tabs still disconnected from an earlier incident do not silence a new one",
          len(notices) == 3 and notices[2][0] == ["s7", "s8"], notices)
    for sid in ("s7", "s8"):
        api.sessions.pop(sid)

    print("5. a tab that ended normally never comes back as a ghost")
    kill_isolated_server()
    tmux("new-session", "-d", "-s", "keeper", "sleep 600")             # another session keeps the server up
    tmux("new-session", "-d", "-s", "sf_s1", "sleep 600")
    write_manifest(["s1", "s2"])
    api4 = make_api()
    api4._manifest_hold_until = time.monotonic() + api4._MANIFEST_HOLD_S
    api4.restore_tmux_sessions(120, 30)
    check("s1 attached, s2 kept as disconnected", sorted(api4.sessions) == ["s1"]
          and "s2" in api4._disconnected_entries(), (sorted(api4.sessions), api4._disconnected))
    s1 = api4.sessions["s1"]
    # attached at the start, its program long running: past the watch's first seconds (FRESH_S), where an end is
    # kept and marked disconnected (tests_relaunch_watch_race 12-14)
    s1._put_at = getattr(s1, "_put_at", time.monotonic()) - getattr(tmux_watch, "FRESH_S", 0.0) - 1
    s1.alive = False                                                  # the program exited; the reader ended
    api4._last_states()["s1"] = "idle"                                # the state before the session vanished
    api4._status_cache.pop("s1", None)                                # the display cache may be empty: not used
    clock[0] += tmux_watch.CHECK_EVERY_S + 0.1
    api4._tmux_watch_tick(clock[0])
    tmux("kill-session", "-t", "sf_s1")
    clock[0] += tmux_watch.CHECK_EVERY_S + 0.1
    api4._tmux_watch_tick(clock[0])
    check("the ended tab is marked ended (not disconnected) and removed from the app",
          getattr(s1, "_ended", False) is True and not api4._tab_disconnected("s1") and "s1" not in api4.sessions)
    check("the manifest no longer has it", [e["sid"] for e in manifest()] == ["s2"], [e["sid"] for e in manifest()])
    page = {r["sid"]: r for r in json.loads(api4.list_sessions())}
    check("the page no longer lists it", "s1" not in page, page)
    kill_isolated_server()
    api5 = make_api()
    api5._manifest_hold_until = time.monotonic() + api5._MANIFEST_HOLD_S
    api5.restore_tmux_sessions(120, 30)
    check("a simulated restart restores no ghost (only s2, from the manifest)",
          sorted(api5.sessions) == ["s2"] and "s1" not in api5._disconnected_entries(),
          (sorted(api5.sessions), api5._disconnected))

    print("   a relaunched tab (alive briefly False) stays in the manifest")
    api6 = make_api()
    api6.sessions["s1"] = FakeSession("s1", CLAUDE, 120, 30, tmux_name="sf_s1")
    api6._persist_session_manifest()
    check("a live tab is in the manifest", [e["sid"] for e in manifest()] == ["s1"])
    api6.sessions["s1"] = FakeSession("s1", CLAUDE, 120, 30, tmux_name="sf_s1")
    api6.sessions["s1"].alive = False                                  # the old Session, killed by the relaunch
    api6._persist_session_manifest()
    check("a tab whose process ended but the watch did not classify stays in the manifest",
          [e["sid"] for e in manifest()] == ["s1"], [e["sid"] for e in manifest()])
    kill_isolated_server()

    print("6. the last state survives the display cache; no state = kept")
    kill_isolated_server()
    api7 = make_api()
    tmux("new-session", "-d", "-s", "keeper", "sleep 600")             # the server stays up (other tabs)
    for sid in ("s1", "s2", "s3"):
        tmux("new-session", "-d", "-s", f"sf_{sid}", "sleep 600")
        api7.sessions[sid] = FakeSession(sid, CLAUDE, 120, 30, tmux_name=f"sf_{sid}")
    notices7 = []
    api7._tmux_lost_notice = lambda sids, server_gone: notices7.append((sorted(sids), server_gone))
    api7._status_cache["s1"] = {"result": {"state": "idle"}}
    api7._on_agent_event({"sid": "s1", "event": "PreToolUse", "tool_name": "Bash"})   # a hook clears the cache
    check("a hook empties the display cache but records the last state",
          "s1" not in api7._status_cache and api7._last_states().get("s1") == "working",
          (api7._status_cache.get("s1"), api7._last_states()))
    api7._last_states()["s3"] = "idle"
    persisted7 = []
    real_persist7 = api7._persist_session_manifest
    api7._persist_session_manifest = lambda *a, **k: persisted7.append(1) or real_persist7(*a, **k)
    clock7 = [5000.0]

    def tick7():
        clock7[0] += tmux_watch.CHECK_EVERY_S + 0.1
        api7._tmux_watch_tick(clock7[0])
        time.sleep(0.05)

    tmux("new-session", "-d", "-s", "sf_s4", "sleep 600")
    api7.sessions["s4"] = FakeSession("s4", CLAUDE, 120, 30, tmux_name="sf_s4")
    api7._last_states()["s4"] = "idle"
    tick7()
    for sid in ("s1", "s2", "s3"):
        api7.sessions[sid].alive = False                              # each program died; the reader ended
        tmux("kill-session", "-t", f"sf_{sid}")
    tick7(); tick7(); tick7()
    check("working (from the hook) -> disconnected, kept", api7._tab_disconnected("s1") and not getattr(api7.sessions["s1"], "_ended", False))
    check("no state at all -> disconnected, kept (never dropped on a guess)",
          api7._tab_disconnected("s2") and not getattr(api7.sessions["s2"], "_ended", False))
    check("idle, but gone in the same check as others -> disconnected, kept (a kill takes many at once)",
          api7._tab_disconnected("s3") and not getattr(api7.sessions["s3"], "_ended", False))
    check("one notice for the three kept tabs", notices7 == [(["s1", "s2", "s3"], False)], notices7)
    s4 = api7.sessions["s4"]
    s4.alive = False                                                  # later, an idle tab exits alone
    tmux("kill-session", "-t", "sf_s4")
    tick7(); tick7()
    check("idle and alone -> ended, not disconnected", getattr(s4, "_ended", False) and not api7._tab_disconnected("s4"))
    check("…and removed from the app (not left in sessions until a restart)", "s4" not in api7.sessions, sorted(api7.sessions))
    check("no second notice", len(notices7) == 1, notices7)
    check("the manifest keeps s1, s2 and s3, drops s4", sorted(e["sid"] for e in manifest()) == ["s1", "s2", "s3"],
          [e["sid"] for e in manifest()])
    print("   an ended tab whose client still runs is not marked yet, and is judged again")
    kill_isolated_server()
    api8 = make_api()
    tmux("new-session", "-d", "-s", "keeper", "sleep 600")
    tmux("new-session", "-d", "-s", "sf_s1", "sleep 600")
    s8 = api8.sessions["s1"] = FakeSession("s1", CLAUDE, 120, 30, tmux_name="sf_s1")
    api8._last_states()["s1"] = "done"
    clock8 = [9000.0]
    clock8[0] += tmux_watch.CHECK_EVERY_S + 0.1; api8._tmux_watch_tick(clock8[0])
    tmux("kill-session", "-t", "sf_s1")
    clock8[0] += tmux_watch.CHECK_EVERY_S + 0.1; api8._tmux_watch_tick(clock8[0])
    check("client alive: not marked ended", not getattr(s8, "_ended", False) and "s1" in api8.sessions)
    s8.alive = False
    clock8[0] += tmux_watch.CHECK_EVERY_S + 0.1; api8._tmux_watch_tick(clock8[0])
    check("next check, client gone: marked ended and removed", getattr(s8, "_ended", False) is True and "s1" not in api8.sessions)
    print("   the last tab, idle, server gone: kept and flagged without a notice")
    kill_isolated_server()
    api9 = make_api()
    tmux("new-session", "-d", "-s", "sf_s1", "sleep 600")
    api9.sessions["s1"] = FakeSession("s1", CLAUDE, 120, 30, tmux_name="sf_s1")
    api9._last_states()["s1"] = "idle"
    notices9 = []
    api9._tmux_lost_notice = lambda sids, server_gone: notices9.append(sids)
    clock9 = [12000.0]
    clock9[0] += tmux_watch.CHECK_EVERY_S + 0.1; api9._tmux_watch_tick(clock9[0])
    kill_isolated_server()
    api9.sessions["s1"].alive = False
    for _ in range(3):
        clock9[0] += tmux_watch.CHECK_EVERY_S + 0.1; api9._tmux_watch_tick(clock9[0]); time.sleep(0.05)
    check("disconnected, not ended, no notice", api9._tab_disconnected("s1") and not getattr(api9.sessions["s1"], "_ended", False)
          and not notices9, (notices9,))
    api9._persist_session_manifest()
    check("and still in the manifest", [e["sid"] for e in manifest()] == ["s1"], [e["sid"] for e in manifest()])
    kill_isolated_server()

    print("   the notice reaches the phones, the desktop and Telegram")
    sent = {"push": [], "desk": [], "tg": []}
    api3 = make_api()
    api3.sessions["s1"] = FakeSession("s1", CLAUDE, 120, 30, tmux_name="sf_s1")
    api3.sessions["s1"]._custom_label = "writer"
    api3._push_notify = lambda args: sent["push"].append(args)
    fake_desktop = MagicMock()
    fake_desktop.send = lambda title, text: sent["desk"].append(text)
    sys.modules["desktop_notify"] = fake_desktop
    sys.modules["bridge_telegram"].tg_api = lambda token, method, payload, timeout=0: sent["tg"].append((method, payload))
    api3.bridge = MagicMock()
    api3.bridge.config.bot_token = "x"
    api3.bridge._user_chat = {1: 100, 2: 100, 3: 200}
    Api._tmux_lost_notice(api3, ["s1"], True)
    check("one push to the phones", len(sent["push"]) == 1 and "writer" in sent["push"][0]["message"], sent["push"])
    check("one desktop notification", len(sent["desk"]) == 1, sent["desk"])
    sent["tg"].clear()
    api3.bridge._user_chat = {}
    api3.bridge.config.allowed_users = [300]
    Api._tmux_lost_notice(api3, ["s1"], True)
    check("no chat yet since the start: Telegram goes to the allowed users' private chats",
          [p["chat_id"] for _m, p in sent["tg"]] == [300], sent["tg"])
    sent["tg"].clear()
    api3.bridge._user_chat = {1: 100, 2: 100, 3: 200}
    Api._tmux_lost_notice(api3, ["s1"], True)
    check("one Telegram message per chat", sorted(p["chat_id"] for _m, p in sent["tg"]) == [100, 200]
          and all(m == "sendMessage" and "writer" in p["text"] for m, p in sent["tg"]), sent["tg"])
    check("the notice says how to bring them back", "relaunch" in sent["push"][0]["message"], sent["push"][0])

    print("   the monitor reports disconnected tabs without reading their screen")
    src = Path(api_status.__file__).read_text(encoding="utf-8")
    mon = src.split("def monitor():", 1)[1]
    check("the check runs before the auto-status gate",
          mon.find("_tmux_watch_tick(") != -1 and mon.find("_tmux_watch_tick(") < mon.find("_auto_status_enabled()"))
    check("a disconnected tab skips capture-pane", mon.find('"state": "disconnected"') < mon.find('"capture-pane"'))
    check("disconnected is a state that needs attention",
          Api._state_row_is_problem(api, {"agent_state": "disconnected"}) is True)
finally:
    kill_isolated_server()

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
