#!/usr/bin/env python3
"""The status monitor reads the screens of the tabs that printed with ONE tmux fork, not one each.

The monitor forked `tmux capture-pane` once per working tab per 0.6 s pass (five working tabs:
~8 forks a second). Measured on a private tmux server: 5 panes 27.6 → 5.9 ms a pass, 26 panes
244 → 12 ms (docs/perf-2026-12-08.md). Now:
  - capture_panes_tail(names): one `tmux a ; display-message … ; capture-pane b …` run for all of them,
    each pane's last 20 lines, the same text one capture-pane gives
  - a pane that is gone stops tmux's run: the panes before it are kept, it is left out, the rest asked again
  - the real loop: six tabs that print every pass cost one fork a pass, and each gets its own screen
  - a closed tab: the tracker, the status cache and the blocked cache keep nothing for it
Run: .venv/bin/python tests_status_batch.py
"""
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-batch-"))
sys.modules["webview"] = MagicMock()
sys.modules["bridge_telegram"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")

import agent_status  # noqa: E402
import api_status  # noqa: E402
import main  # noqa: E402
from main import Api  # noqa: E402

main.CONFIG_FILE = TMP / "config.json"
main.CONFIG_FILE.write_text(json.dumps({"settings": {}, "agent_roster": {}}), encoding="utf-8")
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


DEAD = set()
RUNS = []


def fake_tmux(args, **kw):
    """tmux's own behaviour: commands split on ';', run in order, the first failure stops the run."""
    RUNS.append(list(args))
    cmds, cur = [], []
    for a in args[1:]:
        if a == ";":
            cmds.append(cur)
            cur = []
        else:
            cur.append(a)
    cmds.append(cur)
    out = ""
    for c in cmds:
        name = c[c.index("-t") + 1].removeprefix("=").removesuffix(":")
        if name in DEAD:
            return SimpleNamespace(returncode=1, stdout=out, stderr=f"can't find session: {name}")
        out += ("x\n" * 30 + f"screen of {name}\n" + "last line\n") if c[0] == "capture-pane" else c[-1] + "\n"
    return SimpleNamespace(returncode=0, stdout=out, stderr="")


api_status.subprocess.run = fake_tmux

print("capture_panes_tail (pure)")
got = api_status.capture_panes_tail(["sf_a", "sf_b", "sf_c"])
check("one fork for three panes", len(RUNS) == 1, len(RUNS))
check("each pane's last 20 lines", all(got[n].splitlines()[-1] == "last line" and len(got[n].splitlines()) == 20 for n in got), got)
check("every name answered", sorted(got) == ["sf_a", "sf_b", "sf_c"], sorted(got))
RUNS.clear()
DEAD.add("sf_b")
got = api_status.capture_panes_tail(["sf_a", "sf_b", "sf_c", "sf_d"])
check("a gone pane is left out, the others are read", sorted(got) == ["sf_a", "sf_c", "sf_d"], sorted(got))
check("…in two forks (the run stops at the gone pane, the rest asked again)", len(RUNS) == 2, len(RUNS))
RUNS.clear()
DEAD.add("sf_a")
got = api_status.capture_panes_tail(["sf_a", "sf_b", "sf_c", "sf_d"])
check("two gone panes: the live ones still come through", sorted(got) == ["sf_c", "sf_d"], sorted(got))
DEAD.clear()
RUNS.clear()
check("one name: nothing to batch, the caller reads it itself", api_status.capture_panes_tail(["sf_a"]) == {} and not RUNS)
check("a tmux that cannot run: empty, no exception", (lambda: (setattr(api_status.subprocess, "run", lambda *a, **k: 1 / 0),
                                                           api_status.capture_panes_tail(["a", "b"]))[1])() == {})
api_status.subprocess.run = fake_tmux

print("the loop")
RUNS.clear()


class Tab:
    def __init__(self, sid):
        p = TMP / f"{sid}.jsonl"
        ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 600))
        p.write_text("\n".join(json.dumps(r) for r in [
            {"type": "user", "timestamp": ts, "message": {"role": "user", "content": "整理筆記"}},
            {"type": "assistant", "timestamp": ts, "message": {"model": "claude-opus-4-8", "role": "assistant",
                                                              "content": [{"type": "text", "text": "整理好了。"}]}}]) + "\n")
        self.cmd, self.cwd, self.alive = "claude", str(TMP), True
        self.lock = threading.Lock()
        self._recent = bytearray(b"> \r\n")
        self._last_output_activity_time = time.time()
        self._tmux_name = f"sf_{sid}"
        self._hook_transcript_path = str(p)
        self.session_id = None
        self._config_dir_cache = ("claude", "")


api = Api.__new__(Api)
api.sessions = {f"q{i}": Tab(f"q{i}") for i in range(6)}
api.bridge = api.line_bridge = None
api._window = type("W", (), {"evaluate_js": lambda self, js: None})()
api._status_started = False
api._CLAUDE_SETTINGS_PATH = TMP / "claude" / "settings.json"
api._CLAUDE_PROFILES_ROOT = TMP / "profiles"
api._status_tracker = agent_status.StatusTracker()
api._hook_events, api._status_cache, api._blocked_cache = {}, {}, {}
api._connect_tick = lambda now: None
api._push_observe = lambda out: None
api._auto_accept_startup_trust_prompt = lambda sid, s: None
api_status._AUTO_STATUS[:] = [0.0, True]
stop = threading.Event()


def printer():                                     # the spinner: every tab prints between two passes
    while not stop.is_set():
        for s in api.sessions.values():
            s._last_output_activity_time = time.time()
        time.sleep(0.2)


threading.Thread(target=printer, daemon=True).start()
api._start_status_monitor()
deadline = time.time() + 10
while time.time() < deadline and len(api._status_cache) < 6:
    time.sleep(0.1)
check("first pass: every tab worked out", len(api._status_cache) == 6, len(api._status_cache))
# The tmux watch's one `list-sessions` per check (tmux_watch, every 3 s) is its own fork: only the screen reads count here.
CAPS = lambda: [r for r in RUNS if "capture-pane" in r]
check("…from one fork, not six", len(CAPS()) >= 1 and CAPS()[0].count("capture-pane") == 6, [r.count("capture-pane") for r in CAPS()[:3]])
RUNS.clear()
time.sleep(4.0)
stop.set()
passes = len(CAPS())
check("six tabs printing for several passes: one fork a pass", passes >= 3 and all(r.count("capture-pane") == 6 for r in CAPS()), [r.count("capture-pane") for r in CAPS()])
check("each tab has its own screen", all(f"screen of sf_q{i}" in api._status_cache[f"q{i}"]["screen"] for i in range(6)),
      {k: v["screen"][-40:] for k, v in api._status_cache.items()})

print("a closed tab's state is released")
tr = api._status_tracker
held = lambda sid: [n for n, d in vars(tr).items() if isinstance(d, dict) and sid in d]
check("a tab being watched has state in the tracker", bool(held("q5")), held("q5"))
api._blocked_cache["q5"] = (0.0, "")
del api.sessions["q5"]
deadline = time.time() + 5
while time.time() < deadline and (held("q5") or "q5" in api._status_cache or "q5" in api._blocked_cache):
    time.sleep(0.1)
check("closed: nothing kept for it in the tracker", not held("q5"), held("q5"))
check("…nor in the monitor's caches", "q5" not in api._status_cache and "q5" not in api._blocked_cache)
check("the open tabs keep theirs", all(held(f"q{i}") for i in range(5)), [held(f"q{i}") for i in range(5)])
t2 = agent_status.StatusTracker()
t2._last.update(a=1, b=2)
t2._last_result.update(a=1, c=3)
t2._agy_seen = {"c": 1}
check("retain(live) drops every other sid from every dict", t2.retain({"a"}) == 2 and t2._last == {"a": 1}
      and t2._last_result == {"a": 1} and t2._agy_seen == {})
print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
