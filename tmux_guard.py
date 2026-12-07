"""Tests never reach the tmux server that holds the app's tabs.

Every program in a tab inherits $TMUX, the socket of the server that holds all the tabs, and
tmux uses it before TMUX_TMPDIR whenever a command names no -L/-S. A probe started from a tab
with SHELLFRAME_TESTS=1 and a private TMUX_TMPDIR still sent `tmux kill-server` to that server
and closed every tab (2026-12-08). In test mode (SHELLFRAME_TESTS=1, or a tests_*.py run by
hand) importing this module:

  1. drops TMUX and TMUX_PANE and points TMUX_TMPDIR at a folder of this test process, so a
     tmux with no -L/-S, or with a -L name, reaches a private server. The processes it starts
     inherit that folder (a child test process keeps its parent's).
  2. refuses, with TmuxGuardError and before anything runs, every tmux command that is not
     read-only (kill-server, kill-session, new-session, send-keys, respawn-pane, a bare `tmux`,
     an abbreviation such as `kill-ser`, ...) when its socket is one this test did not make:
     the default folder, the folder the run started with, or the server named by the $TMUX it
     started with. Read-only commands (list-*, has-session, capture-pane, display-message,
     show-*) pass. Covers subprocess (run, Popen, check_output, asyncio) and os.system.

Outside test mode it does nothing: the app's tmux calls are exactly as before. Leaf module
(standard library only) so every module that runs tmux can import it first.
"""
import atexit
import os
import shlex
import shutil
import subprocess
import sys
import tempfile

_DIR_ENV = "SHELLFRAME_TEST_TMUX_TMPDIR"        # this run's private TMUX_TMPDIR, for child processes
_PROTECTED_ENV = "SHELLFRAME_TEST_TMUX_PROTECTED"  # sockets / socket folders the run must not change

# The only tmux commands (full names and aliases, exact: tmux also takes any unambiguous
# abbreviation, so a deny list could be dodged with `kill-ser`) a test may send to a server it
# did not start. Everything else, and a bare `tmux` (= new-session), is refused there.
READ_ONLY = frozenset((
    "list-sessions", "ls", "list-windows", "lsw", "list-panes", "lsp", "list-clients", "lsc",
    "list-buffers", "lsb", "list-commands", "lscm", "list-keys", "lsk", "has-session", "has",
    "capture-pane", "capturep", "display-message", "display", "show-options", "show",
    "show-window-options", "showw", "show-environment", "showenv", "show-buffer", "showb",
    "show-hooks", "show-messages", "showmsgs", "server-info", "info",
))
_TMUX_NAMES = ("tmux", "tmux.exe")
_ARG_FLAGS = ("-L", "-S", "-f", "-c", "-T")
_SHELL_SEPARATORS = ("&&", "||", "|", "&")   # `;` is also tmux's own separator: kept (over-cautious)

_installed = False
_protected: set = set()          # socket paths and socket folders, realpath'd


class TmuxGuardError(RuntimeError):
    """A test tried to change a tmux server it did not start."""


def running_tests() -> bool:
    """Same rule as sf_config._running_tests: run_tests.sh says so, or a tests_*.py is the program."""
    if os.environ.get("SHELLFRAME_TESTS") == "1":
        return True
    entry = getattr(sys.modules.get("__main__"), "__file__", "") or (sys.argv[0] if sys.argv else "")
    return os.path.basename(entry or "").startswith(("tests_", "test_"))


def _uid() -> int:
    return os.getuid() if hasattr(os, "getuid") else 0


def _socket_dir(tmpdir) -> str:
    """The folder tmux keeps its sockets in for this TMUX_TMPDIR (tmux's own default is /tmp)."""
    return os.path.join(tmpdir or "/tmp", f"tmux-{_uid()}")


def _real(path: str) -> str:
    return os.path.realpath(os.path.expanduser(path))


def _parse(argv):
    """(-L name, -S path, other global flags, index of the first command word) of a tmux argv."""
    name = path = None
    flags = []
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--" or not a.startswith("-") or a == "-":
            break
        flag = a[:2]
        if flag in _ARG_FLAGS:
            if len(a) > 2:
                val, i = a[2:], i + 1
            else:
                val, i = (argv[i + 1] if i + 1 < len(argv) else ""), i + 2
            if flag == "-L":
                name = val
            elif flag == "-S":
                path = val
            continue
        flags.append(a)
        i += 1
    return name, path, flags, i


def commands(argv) -> list:
    """The command words of a tmux argv: the first after the global flags, and the first after
    each `;` separator. [] for a bare `tmux` (which means new-session)."""
    *_, i = _parse(argv)
    out, expect = [], True
    for tok in argv[i:]:
        if expect:
            out.append(tok.rstrip(";"))
            expect = False
        if tok in (";", "\\;") or (tok.endswith(";") and not tok.endswith("\\;")):
            expect = True
    return [c for c in out if c]


def target_socket(argv, env) -> str:
    """The socket a tmux argv reaches with this environment: -S path, else -L name in
    TMUX_TMPDIR, else the server named by $TMUX, else TMUX_TMPDIR's default."""
    name, path, _flags, _i = _parse(argv)
    if path:
        return path
    if name is None and env.get("TMUX"):
        return env["TMUX"].split(",")[0]
    return os.path.join(_socket_dir(env.get("TMUX_TMPDIR")), name or "default")


def _is_protected(socket: str) -> bool:
    s = _real(socket)
    return any(s == p or s.startswith(p.rstrip(os.sep) + os.sep) for p in _protected)


def _tmux_argvs(args, shell=False):
    """Every tmux command line inside a subprocess argument: list or string, plain or through a
    shell (`sh -c "tmux kill-server"`, `env tmux ...`)."""
    if isinstance(args, bytes):
        args = args.decode(errors="replace")
    if isinstance(args, str):
        try:
            tokens = shlex.split(args, posix=True)
        except ValueError:
            tokens = args.split()
        if not shell and os.path.basename(tokens[0] if tokens else "") not in _TMUX_NAMES:
            return []
    else:
        try:
            tokens = [os.fspath(t) if not isinstance(t, bytes) else t.decode(errors="replace")
                      for t in args]
        except TypeError:
            tokens = [str(args)]
    stops = _SHELL_SEPARATORS if isinstance(args, str) else ()   # a list goes to tmux whole
    found = []
    for idx, tok in enumerate(tokens):
        if os.path.basename(tok) in _TMUX_NAMES:
            end = idx + 1
            while end < len(tokens) and tokens[end] not in stops:
                end += 1
            found.append(tokens[idx:end])
        elif idx and "tmux" in tok and any(c.isspace() for c in tok):
            found.extend(_tmux_argvs(tok, shell=True))          # `sh -c "tmux ..."`
    return found


def check_command(args, env=None, shell=False) -> None:
    """Raise TmuxGuardError when, in test mode, this command would change a tmux server the
    test did not start. Pure: runs nothing."""
    if not _installed:
        return
    env = os.environ if env is None else env
    for argv in _tmux_argvs(args, shell=shell):
        cmds = commands(argv)
        if cmds and all(c in READ_ONLY for c in cmds):
            continue
        if not cmds and any(f in ("-V",) for f in _parse(argv)[2]):
            continue                                    # tmux -V
        socket = target_socket(argv, env)
        if _is_protected(socket):
            raise TmuxGuardError(
                f"tmux guard (test mode): refused `{' '.join(argv)}`: it would reach {socket}, a "
                "tmux server this test did not start (the app's tabs live on the default server). "
                "Run tests' tmux on a server of their own: `tmux -L <unique name> ...`, or -S in a "
                "temp folder. See DEVELOPMENT.md, 'tmux in tests and probes'.")


def protect(path: str) -> None:
    """Treat this socket (or socket folder) as a server the test did not start (tests use it
    on a decoy server of their own)."""
    _protected.add(_real(path))
    os.environ[_PROTECTED_ENV] = os.pathsep.join(sorted(_protected))


def _wrap():
    orig_init = subprocess.Popen.__init__
    if getattr(orig_init, "_tmux_guard", False):
        return

    def __init__(self, args, *a, **kw):
        exe = kw.get("executable")
        if exe and os.path.basename(os.fspath(exe)) in _TMUX_NAMES and not isinstance(args, (str, bytes)):
            check_command(["tmux", *list(args)[1:]], kw.get("env"))
        check_command(args, kw.get("env"), kw.get("shell", False))
        orig_init(self, args, *a, **kw)

    __init__._tmux_guard = True
    __init__.__wrapped__ = orig_init
    subprocess.Popen.__init__ = __init__

    orig_system = os.system
    if not getattr(orig_system, "_tmux_guard", False):
        def system(command):
            check_command(command, shell=True)
            return orig_system(command)
        system._tmux_guard = True
        system.__wrapped__ = orig_system
        os.system = system


def _cleanup(private: str) -> None:
    """At exit of the process that made the folder: stop any server a test left in it (by
    explicit -S, only inside the folder) and remove it."""
    sockets = os.path.join(private, f"tmux-{_uid()}")
    tmux = shutil.which("tmux")
    if tmux and os.path.isdir(sockets):
        for name in os.listdir(sockets):
            try:
                subprocess.run([tmux, "-S", os.path.join(sockets, name), "kill-server"],
                               capture_output=True, timeout=5)
            except (OSError, subprocess.SubprocessError):
                pass
    shutil.rmtree(private, ignore_errors=True)


def install() -> bool:
    """Isolate this test process's tmux (see the module docstring). True when in test mode.
    Idempotent; does nothing outside test mode."""
    global _installed
    if _installed:
        return True
    if not running_tests():
        return False
    env = os.environ
    inherited = env.get(_DIR_ENV)
    if inherited and env.get("TMUX_TMPDIR") == inherited and os.path.isdir(inherited):
        private = inherited                     # a child of a guarded test: share its servers
    else:
        if env.get("TMUX"):
            _protected.add(_real(env["TMUX"].split(",")[0]))
        _protected.add(_real(_socket_dir(env.get("TMUX_TMPDIR"))))
        # /tmp, not $TMPDIR: a macOS $TMPDIR is ~50 characters and a socket path has 104.
        private = tempfile.mkdtemp(prefix="sf-test-tmux-", dir="/tmp" if os.path.isdir("/tmp") else None)
        atexit.register(_cleanup, private)
    _protected.add(_real(_socket_dir("/tmp")))                       # tmux's own default
    for p in (env.get(_PROTECTED_ENV) or "").split(os.pathsep):
        if p:
            _protected.add(p)
    env.pop("TMUX", None)
    env.pop("TMUX_PANE", None)
    env["TMUX_TMPDIR"] = private
    env[_DIR_ENV] = private
    env[_PROTECTED_ENV] = os.pathsep.join(sorted(_protected))
    _wrap()
    _installed = True
    return True


install()
