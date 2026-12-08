#!/usr/bin/env python3
"""Two restarts racing each other: the small guards around the relaunch helper.

The race: a person clicks Restart while `sfctl restart` is already running, or the
update dialog is opened twice. Two helpers used to wait for the same old pid and then
each `open -n`, and two starters could both read the restart marker.

Guards under test (restart_wait.py + api_update.restart_app):
  1. the helper takes a `mkdir` lock beside the marker; a second helper exits at once,
     an older one (200 s) is stale and is taken over, and the lock is gone afterwards
  2. `take_marker` claims the marker by `os.rename` first: two processes, one pid
  3. `restart_app` refuses to run twice at once ("already restarting")
  4. a fallback launch that raises leaves no marker behind

No real app and no signal to a process this test did not start: the "old instance" is a
child that ignores SIGTERM, `open` is a recording script, and every file is in a temp
folder. `restart_app` runs against a stubbed launch, so it never starts an app, never
spawns the exit thread and never signals anything.

Run: .venv/bin/python tests_restart_guards.py
"""
import sys

if sys.platform == "win32":      # the relaunch helper is a POSIX shell script; Windows restarts through win_instance
    print("SKIP: macOS / Linux only")
    sys.exit(0)

import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SHELLFRAME_TESTS", "1")

import restart_wait as R  # noqa: E402

passed = failed = 0
ROOT = Path(tempfile.mkdtemp(prefix="sf-restart-guards-"))
KIDS = []


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def spawn(code):
    """A child this test owns; a thread reaps it (a zombie still answers kill -0)."""
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    KIDS.append(p)
    threading.Thread(target=p.wait, daemon=True).start()
    return p


def stubborn(seconds):
    """Ignores SIGTERM for `seconds`, then exits by itself; returns once the handler is up."""
    ready = ROOT / f"ready-{len(KIDS)}"
    p = spawn("import signal,time,pathlib; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
              f"pathlib.Path({str(ready)!r}).write_text('1'); time.sleep({seconds})  # main.py")
    end = time.time() + 10
    while not ready.exists() and time.time() < end:
        time.sleep(0.02)
    return p


def gone(p, within=3.0):
    end = time.time() + within
    while time.time() < end:
        if not R.pid_alive(p.pid):
            return True
        time.sleep(0.05)
    return False


def write_exec(path, text):
    Path(path).write_text(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return str(path)


def new_folder(name):
    d = ROOT / name
    d.mkdir()
    return d


def recording_open(folder, name="open", rec="open.calls", starts_instance=True):
    """An `open` that records every call, and (when asked) starts a stand-in instance."""
    rec_path = folder / rec
    body = f'#!/bin/sh\necho "$*" >> {rec_path}\n'
    if starts_instance:
        body += f"sleep 30 & echo $! > {folder / 'shellframe.pid'}\n"
    return write_exec(folder / name, body), rec_path


def run_helper(folder, old, opener, rec, log, **limits):
    """Run one helper script to completion and return (result, log text, open calls)."""
    pidfile = folder / "shellframe.pid"
    pidfile.write_text(str(old.pid))
    script = R.relaunch_script(old.pid, folder / "Stub.app", log, pidfile,
                              open_cmd=opener, poll_s=0.05, **limits)
    r = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=60)
    calls = rec.read_text().splitlines() if rec.exists() else []
    logtext = log.read_text() if log.exists() else ""
    return r, logtext, calls


print("1. two helpers racing on the lock")
d = new_folder("lock-race")
old = stubborn(60)
opener, rec = recording_open(d)
opener_b, rec_b = recording_open(d, "open_b", "b.calls")
log_a, log_b = d / "a.log", d / "b.log"
pidfile = d / "shellframe.pid"
pidfile.write_text(str(old.pid))
lock = Path(R.lock_path(pidfile))
script = R.relaunch_script(old.pid, d / "Stub.app", log_a, pidfile, open_cmd=opener,
                           wait_s=4, grace_s=1, verify_s=1, poll_s=0.05)
first = subprocess.Popen(["/bin/sh", "-c", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
deadline = time.time() + 10
while not lock.exists() and time.time() < deadline:
    time.sleep(0.05)
check("the first helper takes the lock directory beside the marker", lock.is_dir(), str(lock))
r_b, log_b_text, calls_b = run_helper(d, old, opener_b, rec_b, log_b, wait_s=1, grace_s=1, verify_s=0.5)
check("a second helper started while the first holds the lock exits at once",
      r_b.returncode == 0 and "another relaunch helper holds the lock" in log_b_text, log_b_text)
check("and it never opens the app", not rec_b.exists(), str(calls_b))
check("the old instance is still there for the first helper to deal with", R.pid_alive(old.pid))
first.wait(timeout=30)
check("only the first helper runs past the lock, and opens the app once",
      len(rec.read_text().splitlines()) == 1, rec.read_text() if rec.exists() else "")
check("the lock is gone after the helper exits", not lock.exists(), str(lock))

print("2. a stale lock is taken over")
d = new_folder("stale-lock")
old = spawn("pass")
assert gone(old)
opener, rec = recording_open(d)
log = d / "debug.log"
pidfile = d / "shellframe.pid"
stale = Path(R.lock_path(pidfile))
stale.mkdir()
past = time.time() - 200
os.utime(stale, (past, past))
r, logtext, calls = run_helper(d, old, opener, rec, log, wait_s=1, grace_s=1, verify_s=0.5)
check("a lock 200 s old is stale: the helper takes it and says so",
      "stale lock" in logtext and len(calls) == 1, f"{logtext} {calls}")
check("and releases it on the way out", not stale.exists(), str(stale))
check("the stale-lock limit is the one the brief asks for (120 s)", R.LOCK_STALE_S == 120.0,
      str(R.LOCK_STALE_S))

print("3. take_marker: one marker, two processes, one pid")
d = new_folder("marker-race")
pidfile = d / "shellframe.pid"
R.write_marker(pidfile, 4242)
code = ("import sys; sys.path.insert(0, %r); import restart_wait; "
        "print(restart_wait.take_marker(%r))" % (str(HERE), str(pidfile)))
outs = [subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30).stdout.strip()
        for _ in range(2)]
check("exactly one of the two processes gets the pid",
      sorted(outs) == ["0", "4242"], str(outs))
check("and the marker is gone either way", not Path(R.marker_path(pidfile)).exists(),
      str(sorted(p.name for p in d.iterdir())))
check("a marker nobody has claimed yet is still there for a third reader",
      R.write_marker(pidfile, 7) and R.take_marker(pidfile) == 7)

print("4. restart_app refuses to run twice at once")
import api_update  # noqa: E402
import main  # noqa: E402


class U(api_update.UpdateApiMixin):
    sessions = []


u = U()
d = new_folder("restart-app")
stub_app = write_exec(d / "Stub.app", "#!/bin/sh\n")
gate = threading.Event()
started = []


class _NoThread:
    """Stands in for threading.Thread: the exit thread must not run in this test."""

    def __init__(self, target=None, daemon=None):
        self.target = target

    def start(self):
        started.append(self.target)


class _FakeThreadModule:
    """A stand-in for the threading module: patching api_update.threading must not also
    replace the test's own threads."""
    Thread = _NoThread


def blocking_spawn(*a, **k):
    started.append("spawn_relaunch")
    gate.wait(10)
    return None


saves = (api_update.app_bundle.find, api_update.platform.system,
         api_update.restart_wait.spawn_relaunch, api_update.threading, api_update._PID_FILE)
try:
    api_update.app_bundle.find = lambda **kw: stub_app
    api_update.platform.system = lambda: "Darwin"
    api_update.restart_wait.spawn_relaunch = blocking_spawn
    api_update.threading = _FakeThreadModule()
    api_update._PID_FILE = d / "shellframe.pid"
    results = []
    first = threading.Thread(target=lambda: results.append(json.loads(u.restart_app())))
    first.start()
    deadline = time.time() + 10
    while not started and time.time() < deadline:
        time.sleep(0.02)
    second = json.loads(u.restart_app())
    check("a second restart_app while the first is in progress says 'already restarting'",
          second.get("success") is False and second.get("error") == "already restarting", str(second))
    check("…and it started nothing", started == ["spawn_relaunch"], str(started))
    gate.set()
    first.join(timeout=10)
    check("the first one went ahead", results and results[0].get("success") is True, str(results))
    third = json.loads(u.restart_app())
    check("after a successful start it is still refused: the app exits ~0.8 s after returning",
          third.get("error") == "already restarting" and started.count("spawn_relaunch") == 1, str(third))
    hold = api_update._RESTART_HOLD_S
    api_update._RESTART_HOLD_S = 0.0          # a success that never exited frees it after the hold
    try:
        fourth = json.loads(u.restart_app())
    finally:
        api_update._RESTART_HOLD_S = hold
    check("…until the hold runs out (the app never exited): then a restart is allowed again",
          fourth.get("success") is True, str(fourth))
    api_update._RESTARTING = 0.0
    real_find = api_update.app_bundle.find
    api_update.app_bundle.find = lambda **kw: (_ for _ in ()).throw(RuntimeError("no bundle"))
    try:
        bad = json.loads(u.restart_app())
    finally:
        api_update.app_bundle.find = real_find
    check("a restart that fails frees the guard at once, so it can be tried again",
          bad.get("success") is False and bad.get("error") != "already restarting"
          and api_update._RESTARTING == 0.0, str(bad))
finally:
    gate.set()
    first.join(timeout=10)
    (api_update.app_bundle.find, api_update.platform.system,
     api_update.restart_wait.spawn_relaunch, api_update.threading, api_update._PID_FILE) = saves

print("5. a fallback launch that raises leaves no marker behind")
d = new_folder("marker-cleanup")
pidfile = d / "shellframe.pid"
stub_app = write_exec(d / "Stub.app", "#!/bin/sh\n")


class _NoPopen:
    """subprocess with a Popen that raises: the launch fails, the marker must not stay."""
    DEVNULL = subprocess.DEVNULL

    def Popen(self, *a, **k):
        raise OSError("launch failed")


def raising_spawn(*a, **k):
    raise OSError("schedule failed")


saves = (api_update.app_bundle.find, api_update.platform.system,
         api_update.restart_wait.spawn_relaunch, api_update.subprocess, api_update._PID_FILE)
try:
    api_update.app_bundle.find = lambda **kw: stub_app
    api_update.platform.system = lambda: "Darwin"
    api_update.restart_wait.spawn_relaunch = raising_spawn
    api_update.subprocess = _NoPopen()
    api_update._PID_FILE = pidfile
    res = json.loads(u.restart_app())
    check("the failure is reported", res.get("success") is False and "launch failed" in res.get("message", ""), str(res))
    check("and the marker the fallback wrote is gone",
          not Path(R.marker_path(pidfile)).exists(), str(sorted(p.name for p in d.iterdir())))
    check("the marker is only there while the launch is under way",
          R.write_marker(pidfile, 1) and R.drop_marker(pidfile) and not Path(R.marker_path(pidfile)).exists())
finally:
    (api_update.app_bundle.find, api_update.platform.system,
     api_update.restart_wait.spawn_relaunch, api_update.subprocess, api_update._PID_FILE) = saves

print("6. the helper stops before an open when the pid file already names a new instance")
d = new_folder("already-up")
old = spawn("pass")
assert gone(old)
opener, rec = recording_open(d, starts_instance=False)
log = d / "debug.log"
pidfile = d / "shellframe.pid"
link = d / "py"
os.symlink(sys.executable, link)
new = subprocess.Popen([str(link), "-c", "import time; time.sleep(30)  # main.py"])
KIDS.append(new)
threading.Thread(target=new.wait, daemon=True).start()
pidfile.write_text(str(new.pid))
script = R.relaunch_script(old.pid, d / "Stub.app", log, pidfile, open_cmd=opener,
                           wait_s=1, grace_s=1, verify_s=0.5, attempts=2, poll_s=0.05)
r = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=30)
logtext = log.read_text() if log.exists() else ""
check("it does not open the app a second time", not (d / "open.calls").exists(), logtext)
check("and the log says the new instance is up",
      f"new instance pid={new.pid} is up" in logtext, logtext)
check("the helper exits 0", r.returncode == 0, f"rc={r.returncode} {r.stderr}")
try:
    os.kill(new.pid, signal.SIGTERM)
except OSError:
    pass

for p in KIDS:
    try:
        if p.poll() is None:
            p.kill()
    except Exception:
        pass
import shutil  # noqa: E402
shutil.rmtree(ROOT, ignore_errors=True)

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")