#!/usr/bin/env python3
"""The sfctl command watcher (cmd_poll.py + api_remote's `_start_command_watcher`).

Idle, it used to run exists + mkdir + glob on the command folder every 0.5 s and log every command,
so the read-only `list` the Telegram bridge sends every few seconds filled the debug log. Now an idle
tick is a stat (the folder is listed when it changed, or every 2 s as a safety net), and a read-only
query that worked is not logged. Failures, crashes and every other command still are.

Run: .venv/bin/python tests_cmd_poll.py
"""
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-cmdpoll-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")
import cmd_poll  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


# ── FolderWatch, with a clock the test moves ──────────────────────────────
class Clock:
    t = 100.0

    def __call__(self):
        return self.t


clock = Clock()
folder, legacy = TMP / "cmds", TMP / "cmd.json"
folder.mkdir()
w = cmd_poll.FolderWatch(folder, legacy, safety_s=2.0, clock=clock)
check("the first tick lists (nothing has been listed yet)", w.due())
w.listing_started()
check("right after a listing, an idle tick does not list", not w.due())
listings = 0
for _ in range(20):                       # 10 s of idle ticks at 0.5 s
    clock.t += 0.5
    if w.due():
        listings += 1
        w.listing_started()
check("10 s idle: about one listing per 2 s, not one per tick", 4 <= listings <= 6, listings)

(folder / "shellframe_cmd_1.json").write_text("{}")
check("a new command file is noticed on the very next tick (folder mtime)", w.due())
w.listing_started()
check("…and once listed, quiet again", not w.due())
legacy.write_text("{}")
check("the legacy command file (the Telegram bridge's) is noticed on the next tick", w.due())
legacy.unlink()
w.listing_started()
check("…and gone again: quiet", not w.due())
import shutil  # noqa: E402
shutil.rmtree(folder)
check("a missing command folder is listed (so it is created again)", w.due())

# ── the read-only set ─────────────────────────────────────────────────────
check("list is read-only", cmd_poll.is_read_only("list") and cmd_poll.is_quiet("list", {"success": True}))
check("a failed read-only query is not quiet", not cmd_poll.is_quiet("list", {"success": False, "message": "x"}))
check("send, restart, delegate are not read-only", not any(cmd_poll.is_read_only(c) for c in ("send", "restart", "delegate", "new_session", "close_session", "relaunch")))
check("a non-string command does not raise", cmd_poll.is_read_only(["list"]) is False and cmd_poll.is_read_only(None) is False)
check("usage (it can refresh from the network) is not on the list", not any(cmd_poll.is_read_only(c) for c in ("usage", "usage_accounts")))
src = (HERE / "api_remote.py").read_text(encoding="utf-8")
missing = [c for c in sorted(cmd_poll.READ_ONLY) if f'cmd == "{c}"' not in src]
check("every read-only name is a command api_remote really has", not missing, missing)
hold = ["send", "raw_input", "save_paste", "voice_inject", "rename", "reorder", "delay_schedule", "delay_cancel"]
check("…and no command that changes something is on it", not [c for c in hold if c in cmd_poll.READ_ONLY])

# ── the watcher thread, on a temporary command folder ─────────────────────
cmd_poll.TICK_S = 0.02
import main  # noqa: E402,F401  (binds api_host, which api_remote needs)
import api_remote  # noqa: E402

CMDS, RES = TMP / "watch_cmds", TMP / "results"
RES.mkdir()


class Watcher(api_remote.RemoteApiMixin):
    _CMD_FILE = str(TMP / "watch_cmd.json")
    _CMD_DIR = str(CMDS)
    _RESULT_FILE = str(RES / "default.json")
    ran = []

    def _execute_sfctl(self, cmd, args):
        self.ran.append(cmd)
        if cmd == "boom":
            raise RuntimeError("kaboom")
        if cmd == "peek":
            return {"success": False, "message": "No such session: s9"}
        if cmd in ("a2a_result", "rename"):
            return {"success": False, "message": "can never go through"}
        return {"success": True}

    notices = []

    def _push_notify(self, payload):
        self.notices.append(payload)


w = Watcher()
w._cmd_watcher_stop = threading.Event()
globs = []
_orig_glob = Path.glob
Path.glob = lambda self, pat: (globs.append(str(self)), _orig_glob(self, pat))[1]
w._start_command_watcher()
time.sleep(0.5)                                            # ~25 idle ticks
idle_globs = len(globs)
check("idle for ~25 ticks: the folder was listed once or twice, not every tick", 1 <= idle_globs <= 3, idle_globs)


def send(cmd, n, args=None):
    result = RES / f"r{n}.json"
    payload = {"cmd": cmd, "args": args or {}, "ts": time.time(), "request_id": str(n), "result_file": str(result)}
    tmp = CMDS / f"x{n}.tmp"
    tmp.write_text(json.dumps(payload))
    t0 = time.time()
    os.replace(tmp, CMDS / f"shellframe_cmd_{n}.json")
    while time.time() - t0 < 3:
        if result.exists():
            try:
                json.loads(result.read_text())
                return time.time() - t0
            except ValueError:
                pass
        time.sleep(0.005)
    return None


lat = [send(c, n) for n, c in enumerate(["list", "send", "peek", "boom", "list", "state"])]
check("every command was answered", all(x is not None for x in lat), lat)
check("…within a few ticks of arriving (a quiet folder does not delay a command)", all(x is not None and x < 0.5 for x in lat), lat)
check("…each command ran exactly once", Watcher.ran == ["list", "send", "peek", "boom", "list", "state"], Watcher.ran)
log = Path(sf_log.DEBUG_LOG).read_text(encoding="utf-8")
check("a successful `list` and `state` are not in the log", "cmd='list'" not in log and "cmd='state'" not in log, re.findall(r"exec cmd=\S+", log))
check("a `send` is logged before it runs", "exec cmd='send'" in log)
check("a failing read-only query is logged as failed", "exec cmd='peek' failed" in log)
check("a crash is logged with its traceback", "execute crashed cmd='boom'" in log and "kaboom" in log)

# the same failing command from one tab, again and again: run LIMIT times, then refused without running
import sfctl_repeat  # noqa: E402
Watcher.ran.clear()
same = {"id": "abc123", "text": "done", "from_sid": "s3"}
for n in range(10, 15):
    send("a2a_result", n, same)
answers = [json.loads((RES / f"r{n}.json").read_text()) for n in range(10, 15)]
check(f"a failing a2a_result from one tab runs {sfctl_repeat.LIMIT} times, then is not run again",
      Watcher.ran.count("a2a_result") == sfctl_repeat.LIMIT, Watcher.ran)
check("…the refused calls say it was not run and not to retry",
      all(a.get("details", {}).get("reason") == "repeated failure" and a["success"] is False for a in answers[3:]), answers[3:])
check("…the person is told once, not on every refused call",
      len(Watcher.notices) == 1 and "a2a_result" in Watcher.notices[0]["message"], Watcher.notices)
log = Path(sf_log.DEBUG_LOG).read_text(encoding="utf-8")
check("…and the refusal is in the debug log", "refused cmd='a2a_result'" in log)
send("a2a_result", 15, {"id": "abc123", "text": "done", "from_sid": "s4"})
send("a2a_result", 16, dict(same, text="something else"))
check("another tab, or the same tab with different arguments, still runs",
      Watcher.ran.count("a2a_result") == sfctl_repeat.LIMIT + 2, Watcher.ran)
for n in range(17, 21):
    send("peek", n, {"sid": "s9", "from_sid": "s3"})
check("a read-only query that keeps failing is not counted (a poll answering no is not a loop)",
      Watcher.ran.count("peek") == 4, Watcher.ran)
for n in range(21, 26):
    send("rename", n, {"sid": "s9", "name": "x"})
check("a failing command with no tab behind it (the Telegram bridge's) is not stopped",
      Watcher.ran.count("rename") == 5, Watcher.ran)
sfctl_repeat.reset()

# a command left in the legacy file is picked up too
Path(Watcher._CMD_FILE).write_text(json.dumps({"cmd": "send", "args": {}, "ts": time.time(), "result_file": str(RES / "legacy.json")}))
t0 = time.time()
while time.time() - t0 < 2 and not (RES / "legacy.json").exists():
    time.sleep(0.01)
check("a command in the legacy file is answered", (RES / "legacy.json").exists())

w._cmd_watcher_stop.set()
time.sleep(0.2)
Path.glob = _orig_glob
check("the test's folders are its own (the app's /tmp command folder was not used)", str(CMDS).startswith(str(TMP)))

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
