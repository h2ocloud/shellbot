"""restart_wait: a restart on macOS / Linux that never leaves zero instances running.

The race it closes: the old instance gets SIGTERM and takes its time to die (it closes
every tab first; measured over 10 s). The relaunch helper used to wait 8 s and then run
`open -n` anyway, and the new instance found the old pid still alive, sent it SIGUSR1
and exited. The old one then died, and nothing was running until a person noticed.

Now, in three parts:

* The relaunch helper (a small /bin/sh script, `relaunch_script`) waits for the old pid
  for up to RELAUNCH_WAIT_S, sends SIGKILL to that exact pid if it is still there (the
  tabs live in tmux and survive), waits until it is gone, runs `open -n`, then watches
  for the new instance to claim the pid file, and tries `open -n` once more if it never
  does. Each step is a line in the debug log.
* A restart leaves a marker file beside the pid file (`write_marker`: the old pid and
  the time). The new instance reads and deletes it first thing (`adopt`, from
  sf_trail.start), so the start line says `restarted_from=<old pid>`.
* A new instance that was started by a restart waits for the old pid to go
  (`wait_for_exit`, up to RESTART_WAIT_S) instead of stepping aside. A second launch from
  a person, with no marker, still sends SIGUSR1 and exits.

A marker older than MARKER_FRESH_S is ignored, and so is one naming a pid other than the
one in the pid file (main._ensure_single_instance compares them).

Two restarts racing each other are guarded three times over: the helper takes a `mkdir`
lock beside the marker (`lock_path`, stale after LOCK_STALE_S) and a second one exits at
once; before an `open -n` it checks whether the pid file already names a live new instance
(the identity rule below); and the marker is claimed by `os.rename` before it is read, so
only one of two starters takes it. api_update.restart_app has the same guard in front of
it (a second call while one is in progress returns "already restarting").

Before any signal, `is_app_pid` verifies the pid really is the app: the process started no
later than the pid file's mtime + IDENTITY_GRACE_S (a reused pid is not ours), and its
command line names the app (`main.py`, `ShellFrame` or `ShellBot`). The relaunch helper
can only re-check the pid's `lstart` before SIGKILL; sfctl and the helper never signal a
pid that fails the check.

Leaf module: stdlib only, no `import main`.
"""

import json
import os
import shlex
import subprocess
import time

import tmux_guard  # noqa: F401  (test mode: tmux cannot reach the app's server; no-op otherwise)

from win_instance import RESTART_ENV

MARKER_NAME = "shellframe.restart"
MARKER_FRESH_S = 120.0        # a marker older than this is left over from a restart that never came
LOCK_STALE_S = 120.0          # a helper's lock directory older than this is from a helper that died
RELAUNCH_WAIT_S = 30.0        # the helper waits this long for the old pid before it sends SIGKILL
KILL_GRACE_S = 5.0            # ... and this long after SIGKILL before it opens the app anyway
VERIFY_S = 20.0               # after `open -n`: how long it waits for the new instance to claim the pid file
OPEN_ATTEMPTS = 3             # `open -n` runs at most this many times (a failed open, or no instance showed up)
RESTART_WAIT_S = 45.0         # a new instance started by a restart waits this long for the old one
POLL_S = 0.1
IDENTITY_GRACE_S = 2.0        # a process that started after the pid file's mtime + this is not ours
PS_TIMEOUT_S = 5.0            # `ps -p <pid> -o lstart=,command=` gets this long before "unknown"


def marker_path(pid_file) -> str:
    """The marker sits beside the pid file, so it follows whatever folder the app uses."""
    return os.path.join(os.path.dirname(str(pid_file)), MARKER_NAME)


def lock_path(pid_file) -> str:
    """The helper's lock: a directory beside the marker (`mkdir` is atomic, `rmdir` frees it)."""
    return marker_path(pid_file) + ".lock"


def drop_marker(pid_file) -> bool:
    """Remove the marker again (a restart that wrote it and then failed to launch)."""
    try:
        os.unlink(marker_path(pid_file))
        return True
    except OSError:
        return False


def write_marker(pid_file, old_pid, now=time.time) -> bool:
    """Say that a restart is under way and which pid it replaces."""
    try:
        path = marker_path(pid_file)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"pid": int(old_pid), "ts": now()}, f)
        os.replace(tmp, path)
        return True
    except Exception:
        return False


def take_marker(pid_file, now=time.time, fresh_s=MARKER_FRESH_S) -> int:
    """The old pid a fresh marker names, else 0. The marker belongs to one start: it is
    claimed by `os.rename` to a per-process name before it is read, so two processes
    racing on one marker leave exactly one with a pid. The claimed file is deleted either
    way; a rename that fails means another process got there first → 0."""
    path = marker_path(pid_file)
    claimed = f"{path}.{os.getpid()}"
    try:
        os.rename(path, claimed)
    except OSError:
        return 0
    try:
        with open(claimed, encoding="utf-8") as f:
            data = json.load(f)
        pid = int(data.get("pid") or 0)
        ts = float(data.get("ts") or 0)
    except Exception:
        pid, ts = 0, 0.0
    finally:
        try:
            os.unlink(claimed)
        except OSError:
            pass
    if pid <= 0 or now() - ts > fresh_s or ts - now() > fresh_s:
        return 0
    return pid


def adopt(pid_file, environ=None, now=time.time) -> int:
    """First thing at start (POSIX): turn a fresh marker into RESTART_ENV, the same
    variable Windows uses, so the start line shows `restarted_from=<pid>` and
    main._ensure_single_instance can tell a restart from a second launch. Returns the pid."""
    env = os.environ if environ is None else environ
    if os.name == "nt":
        return 0
    pid = take_marker(pid_file, now=now)
    if pid:
        env[RESTART_ENV] = str(pid)
    return pid


def restart_from(environ=None) -> int:
    """The pid this process was started to replace (0: none), and the variable cleared:
    the tabs this process opens must not inherit it."""
    env = os.environ if environ is None else environ
    raw = str(env.pop(RESTART_ENV, "") or "").strip()
    try:
        return max(int(raw), 0)
    except ValueError:
        return 0


def pid_alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def ps_line(pid, timeout_s=PS_TIMEOUT_S):
    """The `ps -p <pid> -o lstart=,command=` line for pid, or ("", why) when ps itself
could not be read (missing, timeout, or ps failed). A pid that is gone makes ps exit
non-zero with no output: ("", "")."""
    try:
        # LC_ALL=C: under zh_TW / ja_JP ps prints lstart in that language ("三 12月/ 9 01:47:40 2026"),
        # which the English parse below cannot read.
        r = subprocess.run(["ps", "-p", str(int(pid)), "-o", "lstart=", "-o", "command="],
                           capture_output=True, text=True, timeout=timeout_s,
                           env=dict(os.environ, LC_ALL="C"))
    except FileNotFoundError:
        return "", "ps not found"
    except subprocess.TimeoutExpired:
        return "", "ps timed out"
    except (OSError, ValueError):
        return "", "ps failed"
    if r.returncode != 0:
        return "", ""
    return r.stdout.strip(), ""


def is_app_pid(pid, pid_file, *, grace_s=IDENTITY_GRACE_S, timeout_s=PS_TIMEOUT_S):
    """Is the pid in the pid file really the ShellBot app? One rule, used before any signal:

    (a) the process started no later than the pid file's mtime + grace_s — a pid reused by
        a process that started after the pid file was written is not ours (the primary,
        platform-independent check);
    (b) its command line contains `main.py`, or `ShellFrame`/`ShellBot` (case-insensitive)
        — covers `.venv/bin/ShellFrame main.py`, a Python launcher and an app bundle.

    Returns (ok, why): ok is True, False (not the app), or None (unknown — ps could not be
    read; do not signal). `why` is a short reason for the log: the pid and which check
    failed, basenames only, never a full command line.
    """
    line, err = ps_line(pid, timeout_s=timeout_s)
    if err:
        return None, f"pid {int(pid)}: cannot read ps ({err})"
    if not line:
        return False, f"pid {int(pid)}: the process is gone"
    fields = line.split(None, 5)
    if len(fields) < 6:
        return None, f"pid {int(pid)}: ps output unreadable"
    try:
        started = time.mktime(time.strptime(" ".join(fields[:5]), "%a %b %d %H:%M:%S %Y"))
    except ValueError:
        return None, f"pid {int(pid)}: start time unreadable"
    try:
        mtime = os.path.getmtime(str(pid_file))
    except OSError:
        return None, f"pid {int(pid)}: pid file unreadable"
    if started > mtime + grace_s:
        return False, f"pid {int(pid)}: started after the pid file was written (pid reused)"
    low = fields[5].lower()
    if "main.py" not in low and "shellframe" not in low and "shellbot" not in low:
        name = os.path.basename(fields[5].split()[0])
        return False, f"pid {int(pid)}: {name} is not ShellBot"
    return True, ""


def log_restart(log_path, msg):
    """One `[restart]` line in the debug log, the same shape the relaunch helper writes."""
    try:
        with open(str(log_path), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} [restart] {msg}\n")
    except OSError:
        pass


def wait_for_exit(pid, wait_s=None, poll_s=0.25, alive=pid_alive,
                  now=time.monotonic, sleep=time.sleep):
    """(gone, seconds waited): poll until `pid` has exited or wait_s (RESTART_WAIT_S) has passed."""
    wait_s = RESTART_WAIT_S if wait_s is None else wait_s
    start = now()
    while alive(pid):
        if now() - start >= wait_s:
            return False, now() - start
        sleep(poll_s)
    return True, now() - start


def _ticks(seconds, poll_s) -> int:
    return max(int(round(float(seconds) / float(poll_s))), 0)


def relaunch_script(old_pid, app_path, log_path, pid_file, *, open_cmd="/usr/bin/open",
                    wait_s=None, grace_s=None, verify_s=None, attempts=None, poll_s=None) -> str:
    """The /bin/sh text of the relaunch helper. `kill -KILL` goes to this one pid only:
    never a match by name. Left out, the limits are the module's constants.

    Two restarts can race: the helper takes a `mkdir` lock beside the marker and a second
    one exits at once, and before every `open -n` it checks whether the pid file already
    names a live new instance (the same identity rule) instead of opening another.
    """
    wait_s = RELAUNCH_WAIT_S if wait_s is None else wait_s
    grace_s = KILL_GRACE_S if grace_s is None else grace_s
    verify_s = VERIFY_S if verify_s is None else verify_s
    attempts = OPEN_ATTEMPTS if attempts is None else attempts
    poll_s = POLL_S if poll_s is None else poll_s
    q = shlex.quote
    poll = f"{float(poll_s):g}"
    lock_s = int(LOCK_STALE_S)
    return "\n".join([
        f"pid={int(old_pid)}; app={q(str(app_path))}; log={q(str(log_path))}; pidfile={q(str(pid_file))}",
        f"open={q(str(open_cmd))}; lock={q(lock_path(pid_file))}",
        'say() { echo "$(date +%H:%M:%S) [restart] $1" >> "$log" 2>/dev/null; }',
        # 0. one helper at a time: a mkdir lock beside the marker, released on every exit
        'lock_age() { m=$(stat -f %m "$lock" 2>/dev/null || stat -c %Y "$lock" 2>/dev/null); '
        'if [ -n "$m" ]; then echo $(( $(date +%s) - m )); else echo 99999; fi; }',
        'take_lock() { mkdir "$lock" 2>/dev/null || return 1; trap \'rmdir "$lock" 2>/dev/null\' EXIT; }',
        "if take_lock; then",
        "  :",
        f'elif [ "$(lock_age)" -lt {lock_s} ]; then',
        '  say "another relaunch helper holds the lock; exiting"',
        "  exit 0",
        "else",
        '  say "taking over a stale lock ($(lock_age)s old)"',
        '  rm -rf "$lock" 2>/dev/null',
        '  if take_lock; then :; else say "another relaunch helper holds the lock; exiting"; exit 0; fi',
        "fi",
        # 1. when the old pid started: a pid reused by a later process is not the old app
        'old_lstart=$(LC_ALL=C ps -p "$pid" -o lstart= 2>/dev/null)',
        # 2. wait for the old instance to go
        "n=0",
        f'while kill -0 "$pid" 2>/dev/null && [ $n -lt {_ticks(wait_s, poll_s)} ]; do n=$((n+1)); sleep {poll}; done',
        'if kill -0 "$pid" 2>/dev/null; then',
        '  cur_lstart=$(LC_ALL=C ps -p "$pid" -o lstart= 2>/dev/null)',
        '  if [ -z "$cur_lstart" ] || [ "$cur_lstart" != "$old_lstart" ]; then',
        '    say "old pid=$pid is gone or the pid was reused; the old app has exited"',
        "  else",
        f'    say "old pid=$pid still running after {wait_s:g}s; sending SIGKILL to that pid (the tabs live in tmux)"',
        '    kill -KILL "$pid" 2>/dev/null',
        "    k=0",
        f'    while kill -0 "$pid" 2>/dev/null && [ $k -lt {_ticks(grace_s, poll_s)} ]; do k=$((k+1)); sleep {poll}; done',
        '    if kill -0 "$pid" 2>/dev/null; then say "old pid=$pid is still there after SIGKILL; opening the app anyway"',
        '    else say "old pid=$pid gone after SIGKILL"; fi',
        "  fi",
        "else",
        f'  say "old pid=$pid exited after $n polls of {poll}s"',
        "fi",
        # 3. a live new instance the pid file already names (identity rule: alive, not the
        #    old pid, and its command line names the app) — then there is nothing to open
        'new_instance_pid() {',
        '  cur=$(cat "$pidfile" 2>/dev/null)',
        '  [ -n "$cur" ] && [ "$cur" != "$pid" ] && kill -0 "$cur" 2>/dev/null || return 1',
        '  line=$(LC_ALL=C ps -p "$cur" -o lstart= -o command= 2>/dev/null)',
        '  [ -n "$line" ] || return 1',
        '  case "$(echo "$line" | tr \'A-Z\' \'a-z\')" in',
        '    *main.py*|*shellframe*|*shellbot*) echo "$cur"; return 0 ;;',
        "  esac",
        "  return 1",
        "}",
        # 4. open the app, and see that an instance took the pid file
        "a=1",
        f"while [ $a -le {int(attempts)} ]; do",
        '  up=$(new_instance_pid)',
        '  if [ -n "$up" ]; then say "new instance pid=$up is up; not opening again"; exit 0; fi',
        '  if "$open" -n "$app" >/dev/null 2>&1; then',
        '    say "opened $app (try $a)"',
        "    v=0",
        f"    while [ $v -lt {_ticks(verify_s, poll_s)} ]; do",
        '      cur=$(cat "$pidfile" 2>/dev/null)',
        '      if [ -n "$cur" ] && [ "$cur" != "$pid" ] && kill -0 "$cur" 2>/dev/null; then',
        '        say "new instance pid=$cur is up"; exit 0',
        "      fi",
        f"      v=$((v+1)); sleep {poll}",
        "    done",
        f'    say "no new instance within {verify_s:g}s of open (try $a)"',
        "  else",
        '    say "open failed (try $a)"; sleep 1',
        "  fi",
        "  a=$((a+1))",
        "done",
        'say "gave up: no instance is running; open the app by hand"',
        "",
    ])


def spawn_relaunch(old_pid, app_path, log_path, pid_file, **kw):
    """Mark the restart, then start the helper in a session of its own (it outlives the
    process that spawns it). The helper takes the lock itself; a second one exits at once."""
    write_marker(pid_file, old_pid)
    return subprocess.Popen(
        ["/bin/sh", "-c", relaunch_script(old_pid, app_path, log_path, pid_file, **kw)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
