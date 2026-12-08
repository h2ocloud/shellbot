#!/usr/bin/env python3
"""A restart on macOS / Linux never leaves zero instances running (restart_wait).

The incident: `sfctl restart` sent SIGTERM, the relaunch helper waited 8 s and ran
`open -n`, the old instance needed over 10 s to close its tabs, the new one found the
old pid alive, sent it SIGUSR1 and exited, and then the old one exited too. Nothing ran.

No real app, and no signal to any process this test did not start: the "old instance" is
a child that ignores SIGTERM, the "app" is a stub script, `open` is a recording script,
and the pid file and marker are in a temp folder.

  1. the helper script: waits for the old pid, SIGKILLs exactly that pid after its limit,
     opens the app only once the old one is gone, tries again when no instance shows up,
     and says each step in the log
  2. the marker: written, read once, ignored when stale or garbage
  3. main._ensure_single_instance (the real function, run against fakes): a restart waits
     for the old pid and claims the pid file; a second launch still signals and exits;
     a marker naming another pid does not count; giving up exits non-zero
  4. `sfctl restart` end to end against an old instance that ignores SIGTERM for 14 s
  5. api_update's relaunch uses the same helper

Run: .venv/bin/python tests_restart_wait.py
"""
import sys

if sys.platform == "win32":      # the relaunch helper is a POSIX shell script; Windows restarts through win_instance (tests_win_restart*.py)
    print("SKIP: macOS / Linux only")
    sys.exit(0)

import ast
import errno
import importlib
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

import restart_wait as R  # noqa: E402

passed = failed = 0
ROOT = Path(tempfile.mkdtemp(prefix="sf-restart-wait-"))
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


def spawn_named(folder, code):
    """A child started through a symlink to python, so its command line carries no install
    path: the identity rule then sees only what a real app's command line looks like."""
    link = Path(folder) / "py"
    if not link.exists():
        os.symlink(sys.executable, link)
    p = subprocess.Popen([str(link), "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    KIDS.append(p)
    threading.Thread(target=p.wait, daemon=True).start()
    return p


def stubborn(seconds):
    """Ignores SIGTERM for `seconds`, then exits by itself. Returns once the handler is in
    place: a SIGTERM that arrives while python is still starting would end it."""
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


def fake_open(folder, starts_instance, old_pid=0):
    """An `open` that records each call (and whether the old pid was still alive), and, when
    asked, starts a stand-in new instance that writes its pid into the pid file."""
    rec = folder / "open.calls"
    pidfile = folder / "shellframe.pid"
    body = f'#!/bin/sh\necho "$(date +%s) $* old_alive=$(kill -0 {old_pid} 2>/dev/null && echo yes || echo no)" >> {rec}\n'
    if starts_instance:
        body += f'sleep 30 & echo $! > {pidfile}\n'
    return write_exec(folder / "open", body), rec, pidfile


def run_script(folder, old, *, starts_instance=True, **limits):
    opener, rec, pidfile = fake_open(folder, starts_instance, old.pid)
    log = folder / "debug.log"
    pidfile.write_text(str(old.pid))
    script = R.relaunch_script(old.pid, folder / "Stub.app", log, pidfile, open_cmd=opener, poll_s=0.05, **limits)
    t0 = time.time()
    r = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=60)
    took = time.time() - t0
    calls = rec.read_text().splitlines() if rec.exists() else []
    logtext = log.read_text() if log.exists() else ""
    cur = pidfile.read_text().strip()
    if starts_instance and cur.isdigit() and int(cur) != old.pid:
        try:
            os.kill(int(cur), signal.SIGTERM)       # the stand-in this test's fake open started
        except OSError:
            pass
    return r, took, calls, logtext


def new_folder(name):
    d = ROOT / name
    d.mkdir()
    return d


print("1. the relaunch helper script")
f = new_folder("stubborn")
old = stubborn(60)
bystander = spawn("import time; time.sleep(60)")
r, took, calls, logtext = run_script(f, old, wait_s=1.5, grace_s=3, verify_s=2)
check("it waits the whole limit for an old pid that will not go", took >= 1.5, f"took {took:.2f}s")
check("then sends SIGKILL to that pid, and it is gone", gone(old), logtext)
check("it opens the app exactly once, with -n and the app path",
      len(calls) == 1 and " -n " in calls[0] and "Stub.app" in calls[0], str(calls))
check("and only after the old pid is gone", calls and calls[0].endswith("old_alive=no"), str(calls))
check("the log says it waited and killed that pid", "still running after 1.5s" in logtext and "SIGKILL" in logtext
      and f"pid={old.pid}" in logtext, logtext)
check("and that the new instance is up", "new instance pid=" in logtext and "is up" in logtext, logtext)
check("a process that is not the old pid is left alone", R.pid_alive(bystander.pid))
check("the helper exits 0", r.returncode == 0, f"rc={r.returncode} {r.stderr}")

f = new_folder("polite")
old = spawn("import time; time.sleep(1.2)")
r, took, calls, logtext = run_script(f, old, wait_s=10, grace_s=3, verify_s=2)
check("an old pid that exits by itself is waited for, not killed",
      "SIGKILL" not in logtext and "exited after" in logtext and 1.0 <= took < 8, f"{took:.2f}s {logtext}")
check("the app is opened once it has gone", len(calls) == 1 and calls[0].endswith("old_alive=no"), str(calls))

f = new_folder("already-gone")
old = spawn("pass")
assert gone(old)
r, took, calls, logtext = run_script(f, old, wait_s=10, grace_s=3, verify_s=2)
check("an old pid that is already gone does not delay the open", took < 3 and len(calls) == 1, f"{took:.2f}s {calls}")

f = new_folder("no-instance")
old = spawn("pass")
assert gone(old)
r, took, calls, logtext = run_script(f, old, starts_instance=False, wait_s=1, grace_s=1, verify_s=0.5, attempts=2)
check("when no new instance shows up it opens once more, then gives up in the log",
      len(calls) == 2 and "no new instance within" in logtext and "gave up" in logtext, f"{calls} {logtext}")

f = new_folder("open-fails")
old = spawn("pass")
assert gone(old)
opener = write_exec(f / "open", f'#!/bin/sh\necho x >> {f / "n"}\nexit 1\n')
pidfile = f / "shellframe.pid"
script = R.relaunch_script(old.pid, f / "Stub.app", f / "debug.log", pidfile, open_cmd=opener,
                           wait_s=1, grace_s=1, verify_s=0.5, attempts=2, poll_s=0.05)
subprocess.run(["/bin/sh", "-c", script], timeout=30)
check("a failing `open` is retried and logged",
      len((f / "n").read_text().splitlines()) == 2 and "open failed" in (f / "debug.log").read_text())
check("the script never matches by name, and re-checks the pid's lstart before SIGKILL",
      "pkill" not in script and "killall" not in script
      and "kill -KILL \"$pid\"" in script and "lstart" in script)

f = new_folder("reused-pid")
old = stubborn(60)
fakebin = f / "bin"
fakebin.mkdir()
counter = f / "ps.count"
write_exec(fakebin / "ps", f'''#!/bin/sh
n=$(cat "{counter}" 2>/dev/null || echo 0)
n=$((n + 1))
echo "$n" > "{counter}"
if [ "$n" -le 1 ]; then echo "Tue Dec  8 10:15:19 2026"; else echo "Tue Dec  8 11:00:00 2026"; fi
''')
opener, rec, pidfile = fake_open(f, True, old.pid)
log = f / "debug.log"
pidfile.write_text(str(old.pid))
script = R.relaunch_script(old.pid, f / "Stub.app", log, pidfile, open_cmd=opener,
                           wait_s=0.5, grace_s=1, verify_s=0.5, poll_s=0.05)
env = dict(os.environ, PATH=f"{fakebin}:{os.environ['PATH']}")
r = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=30, env=env)
logtext = log.read_text() if log.exists() else ""
check("a pid reused by a later-started process is not SIGKILLed",
      "SIGKILL" not in logtext and "reused" in logtext, logtext)
check("and the process that took the pid is left alone", R.pid_alive(old.pid))

print("1b. the identity rule (is_app_pid)")
d = new_folder("identity")
pidfile = d / "shellframe.pid"

genuine = spawn_named(d, "import time; time.sleep(60)  # main.py")
pidfile.write_text(str(genuine.pid))
time.sleep(0.05)
ok, why = R.is_app_pid(genuine.pid, pidfile)
check("a genuine app pid (main.py in its command line, started before the pid file) is signalled",
      ok is True, why)

stranger = spawn_named(d, "import time; time.sleep(60)")
pidfile.write_text(str(stranger.pid))
time.sleep(0.05)
ok, why = R.is_app_pid(stranger.pid, pidfile)
check("a process whose command is not ShellBot is not signalled",
      ok is False and "not ShellBot" in why, why)

reused = spawn_named(d, "import time; time.sleep(60)  # main.py")
pidfile.write_text(str(reused.pid))
past = time.time() - 10
os.utime(pidfile, (past, past))
ok, why = R.is_app_pid(reused.pid, pidfile)
check("a pid reused by a later-started process is not the app",
      ok is False and "reused" in why, why)

if sys.platform == "darwin":
    zh = dict(os.environ, LC_ALL="zh_TW.UTF-8", LANG="zh_TW.UTF-8", LC_TIME="zh_TW.UTF-8")
    raw = subprocess.run(["ps", "-p", str(genuine.pid), "-o", "lstart="], capture_output=True, text=True, env=zh).stdout.strip()
    saved = dict(os.environ)
    os.environ.update({"LC_ALL": "zh_TW.UTF-8", "LANG": "zh_TW.UTF-8", "LC_TIME": "zh_TW.UTF-8"})
    try:
        pidfile.write_text(str(genuine.pid))
        ok, why = R.is_app_pid(genuine.pid, pidfile)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    check(f"under zh_TW (ps alone prints {raw!r}) the genuine app is still recognised", ok is True, why)
script = R.relaunch_script(1, "/Applications/X.app", "/dev/null", str(pidfile)) if hasattr(R, "relaunch_script") else ""
check("every ps in the helper script runs with LC_ALL=C",
      script.count("ps -p") >= 3 and script.count("ps -p") == script.count("LC_ALL=C ps -p"),
      (script.count("ps -p"), script.count("LC_ALL=C ps -p")))

print("2. the marker")
pf = ROOT / "marker" / "shellframe.pid"
pf.parent.mkdir()
check("no marker, no restart", R.take_marker(pf) == 0)
R.write_marker(pf, 4242)
check("a fresh marker names the old pid", R.take_marker(pf) == 4242)
check("and is gone after one read", not os.path.exists(R.marker_path(pf)) and R.take_marker(pf) == 0)
R.write_marker(pf, 4242, now=lambda: time.time() - 600)
check("a stale marker (10 minutes) is ignored, and deleted", R.take_marker(pf) == 0 and not os.path.exists(R.marker_path(pf)))
Path(R.marker_path(pf)).write_text("not json")
check("a garbled marker is ignored", R.take_marker(pf) == 0 and not os.path.exists(R.marker_path(pf)))
R.write_marker(pf, 4242)
env = {}
check("adopt puts the pid in the restart variable (the start line's restarted_from)",
      R.adopt(pf, environ=env) == 4242 and env.get(R.RESTART_ENV) == "4242", str(env))
check("restart_from reads it and clears it", R.restart_from(env) == 4242 and R.RESTART_ENV not in env)
env = {}
R.write_marker(pf, 4242, now=lambda: time.time() - 600)
check("a stale marker sets nothing", R.adopt(pf, environ=env) == 0 and not env)

print("3. main._ensure_single_instance")
if sys.platform == "win32":
    print("  (skipped: Windows has its own guard, win_instance)")
else:
    class Exited(BaseException):
        def __init__(self, code):
            self.code = code


    class FakeOs:
        """os, with kill recorded and _exit raising; everything else is the real one."""

        def __init__(self):
            self.signals = []

        def __getattr__(self, name):
            return getattr(os, name)

        def kill(self, pid, sig):
            if sig != 0:
                self.signals.append((pid, sig))
                return                      # a summon signal must not reach any real process
            return os.kill(pid, sig)

        def _exit(self, code):
            raise Exited(code)


    tree = ast.parse((HERE / "main.py").read_text(encoding="utf-8"))
    fn_src = next(ast.get_source_segment((HERE / "main.py").read_text(encoding="utf-8"), n)
                  for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_ensure_single_instance")

    def run_guard(pid_file, restart_from, old):
        """(what happened, fake os, log lines, claimed). The pid file names `old`."""
        pid_file.write_text(str(old.pid))
        fos, claimed, lines, trail = FakeOs(), [], [], []
        ns = {"os": fos, "sys": sys, "errno": errno, "signal": signal, "restart_wait": R,
              "_PID_FILE": pid_file, "_claim_pid_file": lambda: claimed.append(os.getpid()),
              "_dlog": lambda cat, msg: lines.append(f"[{cat}] {msg}"), "_swallow": lambda *_: None,
              "sf_trail": type("T", (), {"exiting": staticmethod(lambda m: trail.append(m))}),
              "_ensure_single_instance_windows": lambda: None}
        exec(compile(fn_src, "main.py", "exec"), ns)
        if restart_from:
            os.environ[R.RESTART_ENV] = str(restart_from)
        else:
            os.environ.pop(R.RESTART_ENV, None)
        try:
            ns["_ensure_single_instance"]()
            what = "returned"
        except Exited as e:
            what = f"exit {e.code}"
        return what, fos, lines, claimed, trail

    d = new_folder("guard")
    old = spawn("import time; time.sleep(1.5)")
    t0 = time.time()
    what, fos, lines, claimed, _ = run_guard(d / "a.pid", old.pid, old)
    check("started by a restart, it waits for the old pid and then takes over",
          what == "returned" and claimed and not R.pid_alive(old.pid) and time.time() - t0 >= 1.0, f"{what} {lines}")
    check("without signalling the old instance", not fos.signals, str(fos.signals))
    check("and says so in the log", any("taking over" in x for x in lines), str(lines))
    check("the restart variable is cleared (the tabs must not inherit it)", R.RESTART_ENV not in os.environ)

    old = stubborn(30)
    what, fos, lines, claimed, trail = run_guard(d / "b.pid", 0, old)
    check("a second launch (no marker) signals the running one and exits 0, as before",
          what == "exit 0" and fos.signals == [(old.pid, signal.SIGUSR1)] and not claimed, f"{what} {fos.signals}")
    check("and the exit line is the one sf_trail's test reads",
          trail and trail[0] == f"another instance (pid={old.pid}) is running", str(trail))

    what, fos, lines, claimed, _ = run_guard(d / "c.pid", old.pid + 1, old)
    check("a marker naming another pid does not count",
          what == "exit 0" and fos.signals == [(old.pid, signal.SIGUSR1)] and not claimed, f"{what}")

    saved = R.RESTART_WAIT_S
    R.RESTART_WAIT_S = 0.6
    try:
        what, fos, lines, claimed, trail = run_guard(d / "d.pid", old.pid, old)
    finally:
        R.RESTART_WAIT_S = saved
    check("giving up: it exits non-zero, claims nothing, and does not signal the old one",
          what == "exit 1" and not claimed and not fos.signals, f"{what} {fos.signals}")
    check("and logs that it gave up", any("giving up" in x for x in lines) and trail, str(lines))

    dead = spawn("pass")
    assert gone(dead)
    what, fos, lines, claimed, _ = run_guard(d / "f.pid", dead.pid, dead)
    check("an old pid that is already gone: it claims the pid file at once", what == "returned" and claimed and not fos.signals)

print("4. `sfctl restart` against an old instance that ignores SIGTERM for 14 s")
if sys.platform != "darwin":
    print("  (skipped: sfctl restart's direct path is macOS only)")
else:
    d = new_folder("sfctl")
    os.environ["SHELLFRAME_TESTS"] = "1"
    sfctl = importlib.import_module("sfctl")
    import app_bundle
    old = stubborn(14)
    opener, rec, _ = fake_open(d, True, old.pid)
    pidfile = d / "shellframe.pid"
    pidfile.write_text(str(old.pid))
    stub_app = write_exec(d / "Stub.app", "#!/bin/sh\n")
    saves = (sfctl.PID_FILE, sfctl._TMP, app_bundle.find, app_bundle.migrate, subprocess.Popen,
             R.RELAUNCH_WAIT_S, R.KILL_GRACE_S, R.VERIFY_S, R.POLL_S)
    scripts = []
    real_popen = subprocess.Popen

    def popen(argv, *a, **k):
        if isinstance(argv, list) and argv[:2] == ["/bin/sh", "-c"]:
            text = argv[2].replace("/usr/bin/open", opener)    # never the real `open`
            scripts.append(text)
            argv = ["/bin/sh", "-c", text]
        return real_popen(argv, *a, **k)

    try:
        sfctl.PID_FILE, sfctl._TMP = str(pidfile), str(d)
        app_bundle.find, app_bundle.migrate = (lambda **kw: stub_app), (lambda: False)
        R.RELAUNCH_WAIT_S, R.KILL_GRACE_S, R.VERIFY_S, R.POLL_S = 2.0, 3.0, 3.0, 0.05
        subprocess.Popen = popen
        res = sfctl._restart_macos_direct()
    finally:
        subprocess.Popen = real_popen
        (sfctl.PID_FILE, sfctl._TMP, app_bundle.find, app_bundle.migrate, _p,
         R.RELAUNCH_WAIT_S, R.KILL_GRACE_S, R.VERIFY_S, R.POLL_S) = saves
    check("the restart is reported as started", res.get("success") is True, str(res))
    t_end = time.time() + 20
    while time.time() < t_end and not rec.exists():
        time.sleep(0.1)
    time.sleep(0.5)
    calls = rec.read_text().splitlines() if rec.exists() else []
    check("the app is opened once, and only after the old instance is gone",
          len(calls) == 1 and calls[0].endswith("old_alive=no"), f"{calls}")
    check("the old instance is gone", gone(old, 5))
    check("a restart marker names the old pid for the new instance",
          R.take_marker(pidfile) == old.pid)
    new_pid = pidfile.read_text().strip()
    if new_pid.isdigit() and int(new_pid) != old.pid:
        try:
            os.kill(int(new_pid), signal.SIGTERM)
        except OSError:
            pass

print("4b. `sfctl restart` with a stale pid file")
if sys.platform != "darwin":
    print("  (skipped: sfctl restart's direct path is macOS only)")
else:
    d = new_folder("stale")
    os.environ["SHELLFRAME_TESTS"] = "1"
    sfctl = importlib.import_module("sfctl")
    import app_bundle
    stranger = spawn_named(d, "import time; time.sleep(60)")
    pidfile = d / "shellframe.pid"
    pidfile.write_text(str(stranger.pid))
    log = d / "shellframe_debug.log"
    opener, rec, _ = fake_open(d, True, stranger.pid)
    stub_app = write_exec(d / "Stub.app", "#!/bin/sh\n")
    saves = (sfctl.PID_FILE, sfctl._TMP, app_bundle.find, app_bundle.migrate, subprocess.Popen,
             R.RELAUNCH_WAIT_S, R.KILL_GRACE_S, R.VERIFY_S, R.POLL_S)
    real_popen = subprocess.Popen

    def popen(argv, *a, **k):
        if isinstance(argv, list) and argv[:2] == ["/bin/sh", "-c"]:
            argv = ["/bin/sh", "-c", argv[2].replace("/usr/bin/open", opener)]
        return real_popen(argv, *a, **k)

    try:
        sfctl.PID_FILE, sfctl._TMP = str(pidfile), str(d)
        app_bundle.find, app_bundle.migrate = (lambda **kw: stub_app), (lambda: False)
        R.RELAUNCH_WAIT_S, R.KILL_GRACE_S, R.VERIFY_S, R.POLL_S = 1.0, 1.0, 1.0, 0.05
        subprocess.Popen = popen
        res = sfctl._restart_macos_direct()
    finally:
        subprocess.Popen = real_popen
        (sfctl.PID_FILE, sfctl._TMP, app_bundle.find, app_bundle.migrate, _p,
         R.RELAUNCH_WAIT_S, R.KILL_GRACE_S, R.VERIFY_S, R.POLL_S) = saves
    check("a stale pid file is reported as stale, and the app is started",
          res.get("success") is True and "stale" in res.get("message", ""), str(res))
    logtext = log.read_text() if log.exists() else ""
    check("and the log says why, with the pid and the failed check",
          "[restart]" in logtext and "not ShellBot" in logtext and str(stranger.pid) in logtext, logtext)

print("5. the app's own restart uses the same helper")
upd = (HERE / "api_update.py").read_text(encoding="utf-8")
check("api_update hands the relaunch to restart_wait.spawn_relaunch with its own pid",
      "restart_wait.spawn_relaunch(os.getpid()," in upd and "-lt 80" not in upd)
check("and marks the restart before the fallback launches too", upd.count("restart_wait.write_marker(") == 2)
sc = (HERE / "sfctl.py").read_text(encoding="utf-8")
check("sfctl restart uses it, not its own 8-second loop", "restart_wait.spawn_relaunch(pid," in sc and "-lt 80" not in sc)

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
