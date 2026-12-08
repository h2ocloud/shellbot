#!/usr/bin/env python3
"""In test mode tmux cannot change a server the test did not start; the app is unchanged.

Reported (2026-12-08): a probe run from a tab with SHELLFRAME_TESTS=1 and a private
TMUX_TMPDIR sent `tmux kill-server`. The tab's $TMUX named the server holding every tab, tmux
prefers it to TMUX_TMPDIR when no -L/-S is given, and every tab closed. tmux_guard.py, imported
by sf_config / sfctl / tcc_check / restart_wait:
  - test mode: TMUX and TMUX_PANE are dropped, TMUX_TMPDIR is a private folder (children share it)
  - test mode: a server-changing command (kill-server, kill-session, new-session, send-keys,
    respawn-pane, ...) aimed at a server the test did not start is refused before it runs,
    through subprocess (list, string, shell, `sh -c`) and os.system; read-only commands pass
  - a server the test made (-L name in the private folder, -S in a temp folder) works as usual
  - the app (no SHELLFRAME_TESTS, not a tests_*.py): nothing is patched, the environment is
    untouched, and tmux on an explicit -S socket behaves as before

The servers here are the test's own: a decoy started with -S in a temp folder (then treated as
"not ours" to prove the refusal; if the guard failed, only the decoy would die) and a -L server
in the private folder. Needs tmux for the live part; skips it cleanly without (Windows).

Run: .venv/bin/python tests_tmux_guard.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
OUTER_TMUX = os.environ.get("TMUX")
import tmux_guard  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  ok   {name}")
    else:
        failed += 1
        print(f"  FAIL {name}" + (f"\n       {detail}" if detail else ""))


def refused(args, env=None, shell=False):
    try:
        tmux_guard.check_command(args, env, shell)
    except tmux_guard.TmuxGuardError as e:
        return str(e)
    return ""


UID = os.getuid() if hasattr(os, "getuid") else 0
REAL_DEFAULT = f"/tmp/tmux-{UID}/default"
PRIVATE = os.environ.get("TMUX_TMPDIR", "")

print("test mode: the environment")
check("the guard is on in a tests_*.py", tmux_guard.running_tests() and tmux_guard._installed)
check("TMUX and TMUX_PANE are gone", "TMUX" not in os.environ and "TMUX_PANE" not in os.environ)
check("TMUX_TMPDIR is a private folder of this run",
      os.path.isdir(PRIVATE) and os.path.basename(PRIVATE).startswith("sf-test-tmux-"), PRIVATE)
check("a tmux with no -L/-S now reaches the private folder, not the tabs' server",
      tmux_guard.target_socket(["tmux", "new-session"], os.environ).startswith(PRIVATE))
check("a -L name too", tmux_guard.target_socket(["tmux", "-L", "x", "ls"], os.environ)
      == os.path.join(PRIVATE, f"tmux-{UID}", "x"))
if OUTER_TMUX:
    check("the $TMUX this run started under is protected",
          tmux_guard._is_protected(OUTER_TMUX.split(",")[0]))

print("the private folder's parent")
real_platform, real_isdir = sys.platform, os.path.isdir
sys.platform = "win32"
os.path.isdir = lambda p: True                    # the Windows trap: C:\tmp exists
try:
    win_parent = tmux_guard._private_parent()
finally:
    sys.platform, os.path.isdir = real_platform, real_isdir
check("on Windows the private folder goes to the default temp dir, not /tmp", win_parent != "/tmp")
if real_platform != "win32":
    check("on macOS/Linux the parent is /tmp", tmux_guard._private_parent() == "/tmp")

print("test mode: refused before anything runs")
in_tab = {"PATH": os.environ.get("PATH", ""), "TMUX": f"{REAL_DEFAULT},4242,0",
          "TMUX_TMPDIR": PRIVATE}                     # the incident: private folder + a tab's $TMUX
no_tmpdir = {"PATH": os.environ.get("PATH", "")}       # tmux's own default folder
cases = [
    ("the incident: [tmux, kill-server] in a tab with a private TMUX_TMPDIR", ["tmux", "kill-server"], in_tab, False),
    ("kill-session on the default socket", ["tmux", "kill-session", "-t", "sf_s1"], no_tmpdir, False),
    ("new-session on the default socket", ["/opt/homebrew/bin/tmux", "new-session", "-d"], no_tmpdir, False),
    ("send-keys through $TMUX", ["tmux", "send-keys", "-t", "sf_s1", "x", "Enter"], in_tab, False),
    ("respawn-pane through $TMUX", ["tmux", "respawn-pane", "-k"], in_tab, False),
    ("-S at the default socket", ["tmux", "-S", REAL_DEFAULT, "kill-server"], os.environ, False),
    ("-L name in tmux's default folder", ["tmux", "-L", "other", "kill-server"], no_tmpdir, False),
    ("a shell string", "tmux kill-server", in_tab, True),
    ("a chained shell string", "echo hi; tmux -u kill-session -t x", in_tab, True),
    ("sh -c", ["sh", "-c", "tmux kill-server"], in_tab, False),
    ("env tmux", ["env", "tmux", "kill-server"], in_tab, False),
    ("a plain string program", "tmux kill-server", no_tmpdir, False),
    ("an abbreviation tmux accepts (kill-ser)", ["tmux", "kill-ser"], in_tab, False),
    ("a bare tmux (means new-session)", ["tmux"], in_tab, False),
    ("a read-only command chained to a kill", ["tmux", "ls", ";", "kill-server"], in_tab, False),
    ("an unknown command", ["tmux", "-u", "killp", "-a"], in_tab, False),
]
for name, args, env, shell in cases:
    msg = refused(args, env, shell)
    check(name, bool(msg), "not refused")
msg = refused(["tmux", "kill-server"], in_tab)
check("the error names the command, the socket and the way out",
      "kill-server" in msg and REAL_DEFAULT in msg and "-L" in msg, msg)

print("test mode: allowed")
for name, args, env in [
    ("read-only on the tabs' server (list-sessions)", ["tmux", "list-sessions"], in_tab),
    ("read-only capture-pane", ["tmux", "capture-pane", "-p", "-t", "sf_s1"], no_tmpdir),
    ("tmux -V", ["tmux", "-V"], in_tab),
    ("a command word only as an argument", ["tmux", "display-message", "-p", "kill-server"], in_tab),
    ("kill-server on a -L server in the private folder", ["tmux", "-L", "mine", "kill-server"], os.environ),
    ("no -L/-S once the guard has isolated the env", ["tmux", "kill-server"], os.environ),
    ("-S in a temp folder", ["tmux", "-S", "/tmp/sf-own-x/s", "new-session", "-d"], os.environ),
    ("not tmux", ["echo", "kill-server"], in_tab),
]:
    check(name, not refused(args, env), refused(args, env))

print("test mode: a child process shares the run's folder and its protection")
child = subprocess.run(
    [sys.executable, "-c",
     "import sys, os, json; sys.path.insert(0, sys.argv[1]); import tmux_guard as g\n"
     "try:\n    g.check_command(['tmux', 'kill-server'], {'TMUX': sys.argv[2] + ',1,0'}); r = ''\n"
     "except g.TmuxGuardError as e:\n    r = str(e)\n"
     "print(json.dumps({'on': g._installed, 'dir': os.environ.get('TMUX_TMPDIR'), 'refused': bool(r)}))",
     str(HERE), REAL_DEFAULT],
    capture_output=True, text=True, env={**os.environ, "SHELLFRAME_TESTS": "1"}, timeout=30)
try:
    info = json.loads(child.stdout.strip().splitlines()[-1])
except (ValueError, IndexError):
    info = {}
check("the child is guarded, keeps the parent's folder and refuses the default server",
      info == {"on": True, "dir": PRIVATE, "refused": True}, child.stdout + child.stderr)

print("the app (no SHELLFRAME_TESTS): unchanged")
app_env = {k: v for k, v in os.environ.items()
           if k not in ("SHELLFRAME_TESTS", "TMUX_TMPDIR") and not k.startswith("SHELLFRAME_TEST")}
app_env["TMUX"] = "/nonexistent/tmux-guard-test/sock,1,0"      # a tab's value, never used here
app_env["TMUX_PANE"] = "%9"
APP_PROBE = r"""
import json, os, subprocess, sys, tempfile, shutil
sys.path.insert(0, sys.argv[1])
popen_init, system = subprocess.Popen.__init__, os.system
import tmux_guard, sf_config, tcc_check, restart_wait
out = {"on": tmux_guard._installed, "popen_same": subprocess.Popen.__init__ is popen_init,
       "system_same": os.system is system, "TMUX": os.environ.get("TMUX"),
       "TMUX_PANE": os.environ.get("TMUX_PANE"), "TMUX_TMPDIR": os.environ.get("TMUX_TMPDIR")}
try:
    tmux_guard.check_command(["tmux", "kill-server"]); out["check_noop"] = True
except tmux_guard.TmuxGuardError:
    out["check_noop"] = False
tmux = shutil.which("tmux")
if tmux:                                       # tmux as before, on an explicit socket of its own
    d = tempfile.mkdtemp(prefix="sf-app-", dir="/tmp")
    s = os.path.join(d, "s")
    env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
    try:
        a = subprocess.run([tmux, "-S", s, "new-session", "-d", "-s", "keep", "sleep 30"], env=env, timeout=10)
        b = subprocess.run([tmux, "-S", s, "has-session", "-t", "keep"], env=env, timeout=10)
        c = subprocess.run([tmux, "-S", s, "kill-server"], env=env, timeout=10)
        out["tmux"] = [a.returncode, b.returncode, c.returncode]
    finally:
        subprocess.run([tmux, "-S", s, "kill-server"], capture_output=True, env=env, timeout=10)
        shutil.rmtree(d, ignore_errors=True)
print(json.dumps(out))
"""
app = subprocess.run([sys.executable, "-c", APP_PROBE, str(HERE)], capture_output=True, text=True,
                     env=app_env, cwd=tempfile.gettempdir(), timeout=60)
try:
    out = json.loads(app.stdout.strip().splitlines()[-1])
except (ValueError, IndexError):
    out = {}
check("nothing is installed or patched", out.get("on") is False and out.get("popen_same") is True
      and out.get("system_same") is True, app.stdout + app.stderr)
check("TMUX, TMUX_PANE and TMUX_TMPDIR are left as they were",
      out.get("TMUX") == app_env["TMUX"] and out.get("TMUX_PANE") == "%9"
      and out.get("TMUX_TMPDIR") is None, str(out))
check("check_command refuses nothing outside test mode", out.get("check_noop") is True, str(out))
if shutil.which("tmux"):
    check("tmux on an explicit socket: new-session, has-session, kill-server as before",
          out.get("tmux") == [0, 0, 0], str(out))

print("live: a server the test did not start survives")
tmux = shutil.which("tmux")
if not tmux:
    print("  skip: no tmux on PATH")
else:
    decoy_dir = tempfile.mkdtemp(prefix="sf-decoy-", dir="/tmp" if os.path.isdir("/tmp") else None)
    decoy = os.path.join(decoy_dir, "decoy")
    own = f"tmuxtests-guard-{os.getpid()}"
    try:
        r = subprocess.run([tmux, "-S", decoy, "new-session", "-d", "-s", "keep", "sleep 120"],
                           capture_output=True, text=True, timeout=10)
        check("the decoy server starts (a test may start its own -S server)", r.returncode == 0, r.stderr)
        tmux_guard.protect(decoy)                     # from here on: a server this test "did not start"
        as_tab = {**os.environ, "TMUX": f"{decoy},1,0"}
        attempts = {
            "subprocess.run([tmux, kill-server]) with a tab's $TMUX":
                lambda: subprocess.run([tmux, "kill-server"], env=as_tab, capture_output=True),
            "subprocess.run(shell=True)":
                lambda: subprocess.run("tmux kill-session -t keep", shell=True, env=as_tab),
            "subprocess.check_output(-S decoy send-keys)":
                lambda: subprocess.check_output([tmux, "-S", decoy, "send-keys", "-t", "keep", "x"]),
            "subprocess.Popen(-S decoy respawn-pane)":
                lambda: subprocess.Popen([tmux, "-S", decoy, "respawn-pane", "-k", "-t", "keep"]),
        }
        for name, attempt in attempts.items():
            try:
                attempt()
                check(f"{name} is refused", False, "ran")
            except tmux_guard.TmuxGuardError:
                check(f"{name} is refused", True)
        os.environ["TMUX"] = f"{decoy},1,0"
        try:
            os.system("tmux kill-server")
            check("os.system('tmux kill-server') with $TMUX is refused", False, "ran")
        except tmux_guard.TmuxGuardError:
            check("os.system('tmux kill-server') with $TMUX is refused", True)
        finally:
            os.environ.pop("TMUX", None)
        alive = subprocess.run([tmux, "-S", decoy, "has-session", "-t", "keep"], capture_output=True, timeout=10)
        check("the decoy server is still there (read-only has-session is allowed)", alive.returncode == 0)

        r1 = subprocess.run([tmux, "-L", own, "new-session", "-d", "-s", "t", "sleep 60"],
                            capture_output=True, text=True, timeout=10)
        sock = os.path.join(PRIVATE, f"tmux-{UID}", own)
        check("the test's own -L server starts, in the private folder", r1.returncode == 0
              and os.path.exists(sock), r1.stderr)
        r2 = subprocess.run([tmux, "-L", own, "kill-server"], capture_output=True, text=True, timeout=10)
        r3 = subprocess.run([tmux, "-L", own, "has-session"], capture_output=True, text=True, timeout=10)
        check("and its kill-server works and stops only it", r2.returncode == 0 and r3.returncode != 0
              and alive.returncode == 0, r2.stderr)
    finally:
        tmux_guard._protected.discard(tmux_guard._real(decoy))
        subprocess.run([tmux, "-S", decoy, "kill-server"], capture_output=True, timeout=10)
        subprocess.run([tmux, "-L", own, "kill-server"], capture_output=True, timeout=10)
        shutil.rmtree(decoy_dir, ignore_errors=True)

print("live: the incident in a fresh test process (TMUX names a server, TMUX_TMPDIR is private)")
if not tmux:
    print("  skip: no tmux on PATH")
else:
    decoy_dir = tempfile.mkdtemp(prefix="sf-decoy-", dir="/tmp" if os.path.isdir("/tmp") else None)
    decoy = os.path.join(decoy_dir, "decoy")
    own_tmp = tempfile.mkdtemp(prefix="sf-own-", dir="/tmp" if os.path.isdir("/tmp") else None)
    INCIDENT = r'''
import json, os, subprocess, sys
sys.path.insert(0, sys.argv[1])
decoy = sys.argv[2]
import tmux_guard as g
out = {"on": g._installed, "TMUX": os.environ.get("TMUX"), "protected": g._is_protected(decoy),
       "bare_private": g.target_socket(["tmux", "kill-server"], os.environ).startswith(os.environ["TMUX_TMPDIR"])}
for key, argv in (("S_kill", [sys.argv[3], "-S", decoy, "kill-server"]),
                  ("S_send", [sys.argv[3], "-S", decoy, "send-keys", "-t", "keep", "x"])):
    try:
        subprocess.run(argv, capture_output=True, timeout=10); out[key] = "ran"
    except g.TmuxGuardError:
        out[key] = "refused"
print(json.dumps(out))
'''
    try:
        r = subprocess.run([tmux, "-S", decoy, "new-session", "-d", "-s", "keep", "sleep 120"],
                           capture_output=True, text=True, timeout=10)
        env = {k: v for k, v in os.environ.items() if not k.startswith("SHELLFRAME_TEST_TMUX")}
        env.update({"SHELLFRAME_TESTS": "1", "TMUX": f"{decoy},4242,0", "TMUX_PANE": "%1",
                    "TMUX_TMPDIR": own_tmp})
        c = subprocess.run([sys.executable, "-c", INCIDENT, str(HERE), decoy, tmux], capture_output=True,
                           text=True, env=env, timeout=60)
        try:
            res = json.loads(c.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            res = {}
        check("the guard is on and $TMUX is gone", r.returncode == 0 and res.get("on") is True
              and res.get("TMUX") is None, c.stdout + c.stderr)
        check("the server $TMUX named is protected; a bare tmux now reaches the private folder",
              res.get("protected") is True and res.get("bare_private") is True, str(res))
        check("-S <that server> kill-server and send-keys are refused",
              res.get("S_kill") == "refused" and res.get("S_send") == "refused", str(res))
        alive = subprocess.run([tmux, "-S", decoy, "has-session", "-t", "keep"], capture_output=True, timeout=10)
        check("that server is still there", alive.returncode == 0)
    finally:
        subprocess.run([tmux, "-S", decoy, "kill-server"], capture_output=True, timeout=10)
        shutil.rmtree(decoy_dir, ignore_errors=True)
        shutil.rmtree(own_tmp, ignore_errors=True)

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
