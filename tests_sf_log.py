#!/usr/bin/env python3
"""_dlog (sf_log.py): one RotatingFileHandler behind one lock, created 0600, never raises.

The old version opened and stat'ed the log for every line, read the whole file back to cut it at
1 MB, and two threads could drop each other's lines. Checked here: the line format, rotation to
.1, no lines lost by concurrent threads, a changed DEBUG_LOG path followed, a log that was deleted
or truncated while the app runs, a second process writing the same file, 0600, and that no test
line goes to the real /tmp/shellframe_debug.log. Modes only; nothing here is a secret.

Run: .venv/bin/python tests_sf_log.py
"""
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sf_config  # noqa: E402
import sf_log  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="sf-log-test-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def mode(p):
    return os.stat(p).st_mode & 0o777


WIN = sys.platform == "win32"
if WIN:
    print("  (Windows has no POSIX file modes: the 0600 checks pass without looking; sf_config.tighten() is a no-op there)")


def private(p):
    return WIN or mode(p) == 0o600


def use(path, max_bytes=None):
    """Point _dlog at `path` (a new handler), optionally with a small rotation size."""
    if max_bytes:
        sf_log._LOG_MAX_BYTES = max_bytes
    sf_log.DEBUG_LOG = str(path)


# 0. The tests' log is never the app's own.
REAL = str(sf_log.TMP_DIR / "shellframe_debug.log")
check("a test process's default log is not the app's /tmp log", sf_log._debug_log_path() != REAL, sf_log._debug_log_path())
opened = []
_orig_open_private = sf_config.open_private
sf_config.open_private = lambda p, *a, **k: (opened.append(os.fspath(p)), _orig_open_private(p, *a, **k))[1]

# 1. Format and mode.
log = TMP / "a.log"
use(log)
sf_log._dlog("cat", "hello 100% {x} %s")
text = log.read_text(encoding="utf-8")
check("line format is HH:MM:SS.mmm [category] msg",
      re.fullmatch(r"\d\d:\d\d:\d\d\.\d{3} \[cat\] hello 100% \{x\} %s\n", text) is not None, repr(text))
check("a new log is 0600", private(log), oct(mode(log)))

# 2. An older 0644 log is tightened on first write (and its .1).
old = TMP / "old.log"
old.write_text("x\n")
Path(str(old) + ".1").write_text("y\n")
os.chmod(old, 0o644)
os.chmod(str(old) + ".1", 0o644)
use(old)
sf_log._dlog("cat", "after")
check("an existing 0644 log is made 0600", private(old), oct(mode(old)))
check("…and so is its rotated .1", private(str(old) + ".1"), oct(mode(str(old) + ".1")))
check("…and the earlier content is kept", old.read_text().startswith("x\n"))

# 3. Rotation: past the size the file goes to .1 (0600), the new file starts small.
rot = TMP / "rot.log"
use(rot, max_bytes=4000)
for i in range(300):
    sf_log._dlog("rot", f"line {i:04d} " + "x" * 40)
one = Path(str(rot) + ".1")
check("past the limit the log rotates to .1", one.exists())
check("the rotated file is 0600", one.exists() and private(one))
check("the live log stays near the limit", rot.stat().st_size <= 4100, rot.stat().st_size)
check("nothing beyond .1 is kept", not Path(str(rot) + ".2").exists())
check("the newest line is in the live log", "line 0299" in rot.read_text())

# 4. Concurrent writers lose nothing below the rotation size.
sf_log._LOG_MAX_BYTES = 1024 * 1024
conc = TMP / "conc.log"
use(conc)
THREADS, EACH = 8, 250


def writer(n):
    for i in range(EACH):
        sf_log._dlog("conc", f"t{n} i{i}")


ts = [threading.Thread(target=writer, args=(n,)) for n in range(THREADS)]
[t.start() for t in ts]
[t.join() for t in ts]
lines = conc.read_text(encoding="utf-8").splitlines()
check(f"{THREADS} threads x {EACH} lines: every line is there", len(lines) == THREADS * EACH, len(lines))
check("…each whole and distinct", len(set(lines)) == len(lines) and all(re.match(r"\d\d:\d\d:\d\d\.\d{3} \[conc\] t\d i\d+$", l) for l in lines))

# 5. Concurrent writers across rotations: no exception, no unbounded growth.
many = TMP / "many.log"
use(many, max_bytes=20000)
errs = []


def hammer(n):
    try:
        for i in range(400):
            sf_log._dlog("many", f"t{n} i{i} " + "y" * 30)
    except BaseException as e:      # _dlog must never raise
        errs.append(e)


ts = [threading.Thread(target=hammer, args=(n,)) for n in range(6)]
[t.start() for t in ts]
[t.join() for t in ts]
sizes = [p.stat().st_size for p in (many, Path(str(many) + ".1")) if p.exists()]
check("concurrent writes across rotations raise nothing", not errs, errs)
check("…and the files stay bounded", sizes and max(sizes) < 20000 + 200, sizes)

# 6. A changed DEBUG_LOG is followed (a test points it at its own folder after the import).
p1, p2 = TMP / "p1.log", TMP / "p2.log"
use(p1, max_bytes=1024 * 1024)
sf_log._dlog("p", "one")
use(p2)
sf_log._dlog("p", "two")
check("a changed DEBUG_LOG path is honoured",
      "one" in p1.read_text() and "two" not in p1.read_text() and "two" in p2.read_text())

# 7. A log deleted while the process runs gets a fresh file.
gone = TMP / "gone.log"
use(gone)
sf_log._dlog("g", "before")
gone.unlink()
sf_log._dlog("g", "after")
check("a deleted log is recreated with the next line", gone.exists() and "after" in gone.read_text() and "before" not in gone.read_text())
check("…0600", gone.exists() and private(gone))

# 8. A log truncated in place: the next line is at the start, not after a hole of NULs.
tr = TMP / "tr.log"
use(tr)
for i in range(20):
    sf_log._dlog("t", f"fill {i}")
os.truncate(tr, 0)
sf_log._dlog("t", "fresh")
body = tr.read_bytes()
check("a truncated log restarts without a gap", b"\x00" not in body and body.count(b"\n") == 1 and b"fresh" in body, body[:80])

# 9. A rotation by another process: this one follows the new file.
rp = TMP / "rp.log"
use(rp, max_bytes=1024 * 1024)
sf_log._dlog("r", "mine 1")
os.replace(rp, str(rp) + ".1")          # what a second process's rollover does
sf_log._dlog("r", "mine 2")
check("after another process rotated it, the next line lands in the new live file",
      rp.exists() and "mine 2" in rp.read_text() and "mine 1" not in rp.read_text())

# 10. A second process appending to the same log: no exception, bounded growth.
sp = TMP / "shared.log"
use(sp, max_bytes=30000)
child_src = (
    "import sys, os\n"
    f"sys.path.insert(0, {str(HERE)!r})\n"
    "os.environ['SHELLFRAME_TESTS']='1'\n"
    "import sf_log\n"
    f"sf_log.DEBUG_LOG = {str(sp)!r}\n"
    f"sf_log._LOG_MAX_BYTES = 30000\n"
    "for i in range(1500):\n"
    "    sf_log._dlog('child', 'c %05d ' % i + 'z' * 30)\n"
)
env = dict(os.environ, SHELLFRAME_TESTS="1")
proc = subprocess.Popen([sys.executable, "-I", "-c", child_src], env=env, stderr=subprocess.PIPE)
perr = []
try:
    for i in range(1500):
        sf_log._dlog("parent", f"p {i:05d} " + "w" * 30)
except BaseException as e:
    perr.append(e)
_, child_err = proc.communicate(timeout=60)
sizes = [q.stat().st_size for q in (sp, Path(str(sp) + ".1")) if q.exists()]
check("two processes on one log: the parent raised nothing", not perr, perr)
check("…the child exited cleanly and printed nothing to stderr", proc.returncode == 0 and not child_err, (proc.returncode, child_err[:200]))
check("…and neither file grew past the limit", sizes and max(sizes) < 30000 + 400, sizes)
kept = sp.read_text(encoding="utf-8").splitlines() + (Path(str(sp) + ".1").read_text(encoding="utf-8").splitlines() if Path(str(sp) + ".1").exists() else [])
if WIN:
    print("  (Windows: two processes appending to one file can tear a line, as in v0.74; the whole-line check is not run there)")
else:
    check("…and every line that is kept is whole (no torn or doubled line)",
          kept and all(re.match(r"\d\d:\d\d:\d\d\.\d{3} \[(parent|child)\] [pc] \d{5} [wz]{30}$", l) for l in kept), len(kept))

# 10b. A rename that fails on macOS or Linux (should it ever): lines keep coming, appended to the same
# file, and the rename is tried again later, not before every line. (Windows: 10c.)
was_win = sf_log.IS_WIN
sf_log.IS_WIN = False
wlog = TMP / "win.log"
use(wlog, max_bytes=2000)
with sf_log._log_lock:
    h = sf_log._handler_for(str(wlog))
tries = []


def _no_rename(src, dst):
    tries.append(dst)
    raise PermissionError(32, "The process cannot access the file because it is being used by another process")


h.rotate = _no_rename
for i in range(120):
    sf_log._dlog("win", f"w {i:05d} " + "x" * 30)
wlines = wlog.read_text(encoding="utf-8").splitlines()
check("a failed rollover rename drops no line", len(wlines) == 120, len(wlines))
check("…and is not retried for every line", len(tries) == 1, len(tries))
h._roll_retry_at = 0.0
del h.rotate                     # the rename works again (the other process let go)
sf_log._dlog("win", "after")
check("…and once the rename works the log rotates", Path(str(wlog) + ".1").exists() and wlog.read_text(encoding="utf-8").count("\n") == 1)
sf_log.IS_WIN = was_win
use(TMP / "after-win.log", max_bytes=1024 * 1024)

# 10c. Windows closes the file after each line, so a second process can rotate it (two writers that
# both held it open never rotated, and the log grew without limit). Simulated here on any system.
was_win = sf_log.IS_WIN
sf_log.IS_WIN = True
try:
    wl = TMP / "win-close.log"
    use(wl, max_bytes=2000)
    sf_log._dlog("wc", "one")
    with sf_log._log_lock:
        wh = sf_log._handler_for(str(wl))
    held_one = wh.stream is not None
    for i in range(80):
        sf_log._dlog("wc", f"w {i:05d} " + "y" * 30)
    held_many = wh.stream is not None
    rotated = Path(str(wl) + ".1").exists() and wl.stat().st_size <= 2100
    tries.clear()
    wh.rotate = _no_rename                 # the other process is writing at that moment
    for i in range(120):
        sf_log._dlog("wc", f"z {i:05d} " + "y" * 30)
    del wh.rotate
finally:
    sf_log.IS_WIN = was_win
check("Windows: the log is not held open between lines", not held_one and not held_many, (held_one, held_many))
check("…and it still rotates past the limit", rotated)
wlines = wl.read_text(encoding="utf-8").splitlines()
check("…a failed rename keeps the newer half in place: the log stays under the limit", wl.stat().st_size <= 2100, wl.stat().st_size)
check("…from a line start, with the newest line kept",
      wlines and all(re.match(r"\d\d:\d\d:\d\d\.\d{3} \[wc\] z \d{5} y{30}$", l) for l in wlines) and wlines[-1].split()[3] == "00119", wlines[:2])
check("…and it is tried when the limit is reached again, not before every line", 1 <= len(tries) <= 20, len(tries))
use(TMP / "after-win-close.log", max_bytes=1024 * 1024)

# 11. Never raises on an impossible path (a directory).
use(TMP)
try:
    sf_log._dlog("bad", "x")
    ok = True
except BaseException:
    ok = False
check("_dlog never raises, even when the path is a directory", ok)

# 11b. A fork while another thread holds _log_lock (pty.fork when a tab opens): the child must get a
# free lock and its own file handle, or its first _dlog waits for a lock that is held forever.
if not hasattr(os, "fork"):
    print("  [SKIP] fork test: no os.fork")
else:
    fl = TMP / "fork.log"
    use(fl)
    held = threading.Event()
    release = threading.Event()

    def hold_lock():
        with sf_log._log_lock:
            held.set()
            release.wait(10)

    th = threading.Thread(target=hold_lock, daemon=True)
    th.start()
    held.wait(10)
    pid = os.fork()
    if pid == 0:
        try:
            sf_log._dlog("test", "child line")
            os._exit(0)
        except BaseException:
            os._exit(1)
    deadline = time.monotonic() + 10
    status = None
    while time.monotonic() < deadline:
        done, st = os.waitpid(pid, os.WNOHANG)
        if done:
            status = st
            break
        time.sleep(0.05)
    if status is None:                     # the child deadlocked on the inherited lock
        os.kill(pid, 9)
        os.waitpid(pid, 0)
    release.set()
    th.join(10)
    check("a fork while _log_lock is held: the child exits by itself with status 0", status == 0, status)
    check("…and its line is in the log", fl.exists() and "child line" in fl.read_text(encoding="utf-8"))

# 12. Nothing above touched the app's own log.
check("no test line was opened at the app's /tmp log", REAL not in opened, opened[:3])
check("…every log this test opened is under its own folder", all(o.startswith(str(TMP)) for o in opened), len(opened))

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
