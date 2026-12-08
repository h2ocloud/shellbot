"""The one lock every config.json writer holds.

config.json is written from several places: main.py's save_config / update_config,
the Api mixins, and the Telegram bridge's settings writer. Each read-modify-write
must hold this lock from the read through the write, otherwise two writers that
read the same version silently drop one another's change. Reads do not take it;
writes are atomic (temp file + os.replace), so a reader never sees a torn file.

It lives in its own leaf module so the mixins and the bridge can import it
directly (neither may import main.py). Re-entrant: save_config and the
migrations inside load_config may run while it is held.
"""
import os
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path

import tmux_guard  # noqa: F401  (test mode: tmux cannot reach the app's server; no-op otherwise)

CONFIG_LOCK = threading.RLock()

# Only the app process may write the real config.json. Set in-process by main.py's entry point;
# never put in os.environ, so a child process (a terminal tab) does not inherit it.
_APP_PROCESS = False


def mark_app_process() -> None:
    """Say: this process is the ShellBot app, so it may write the real config.json."""
    global _APP_PROCESS
    _APP_PROCESS = True


def may_write_config(path) -> bool:
    """May this process write `path`? The app always may; so may a caller that chose the folder
    itself (SHELLFRAME_CONFIG_DIR, which test mode sets); so may any other file. The real
    ~/.config/shellframe/config.json is the app's alone."""
    if _APP_PROCESS or os.environ.get("SHELLFRAME_CONFIG_DIR"):
        return True
    real = Path.home() / ".config" / "shellframe" / "config.json"
    try:
        return Path(path).resolve() != real.resolve()
    except OSError:
        return Path(path) != real


def _running_tests() -> bool:
    """A test is the program: run_tests.sh says so, or a tests_*.py was started by hand."""
    if os.environ.get("SHELLFRAME_TESTS") == "1":
        return True
    entry = getattr(sys.modules.get("__main__"), "__file__", "") or (sys.argv[0] if sys.argv else "")
    return os.path.basename(entry).startswith(("tests_", "test_"))


def config_dir() -> Path:
    """The app's folder: ~/.config/shellframe (config.json, account profiles, Telegram state),
    or SHELLFRAME_CONFIG_DIR. A test never gets the real one: tests that loaded main read the
    running app's config.json, and one migration wrote into it. Without the variable each test
    process gets a folder of its own, and the processes it starts inherit it."""
    env = os.environ.get("SHELLFRAME_CONFIG_DIR")
    if env:
        return Path(env).expanduser()
    if _running_tests():
        root = os.environ.get("SHELLFRAME_TEST_ROOT") or None
        os.environ["SHELLFRAME_CONFIG_DIR"] = tempfile.mkdtemp(prefix="shellframe-test-config-", dir=root)
        return Path(os.environ["SHELLFRAME_CONFIG_DIR"])
    return Path.home() / ".config" / "shellframe"


def config_file() -> Path:
    return config_dir() / "config.json"


def state_dir() -> Path:
    """~/.local/state/shellframe: what the app keeps between runs (the A2A log, handoffs). A test
    gets a folder inside its own config folder: the suite wrote its refusals into the real A2A
    log, where `sfctl a2a-log` showed them as the app's own."""
    if _running_tests():
        return config_dir() / "state"
    return Path.home() / ".local" / "state" / "shellframe"


# ── Files that hold secrets or private text: 0600 ────────────────────────────
# config.json carries bot tokens, the API token and the Frame Link peer secrets; the debug,
# (chmod only toggles read-only there), so every call is a best-effort no-op that never raises.
PRIVATE_MODE = 0o600
_tightened = set()
_tightened_lock = threading.Lock()


class NotPrivate(OSError):
    """The path names a file this user may not write: a symlink planted by someone else, a file
    owned by another user, a FIFO or a directory. Every caller of open_private already treats an
    OSError as "this log is not writable" and carries on."""


def _posix() -> bool:
    """POSIX has O_NOFOLLOW, an owner uid and file modes; Windows has none of the three."""
    return sys.platform != "win32"


def _euid() -> int:
    return os.geteuid() if hasattr(os, "geteuid") else 0


def _mine(st) -> bool:
    """A regular file this user owns: not a symlink, a FIFO or a directory, and not someone else's."""
    return stat.S_ISREG(st.st_mode) and st.st_uid == _euid()


def tighten(path) -> bool:
    """chmod 0600 an existing file; a missing file is skipped. Never raises. True when it is 0600 now.
    A symlink or a file of another user is left alone: the path is not ours to chmod."""
    if not _posix():
        return False
    try:
        st = os.lstat(path)                 # lstat: a symlink is never followed here
        if not stat.S_ISREG(st.st_mode) or st.st_uid != _euid():
            return False
        if (st.st_mode & 0o777) == PRIVATE_MODE:
            return True
        os.chmod(path, PRIVATE_MODE)
        return True
    except OSError:
        return False


def tighten_once(path) -> None:
    """tighten(), but only the first time this process meets `path` and its rotated `.1`."""
    key = os.fspath(path)
    with _tightened_lock:
        if key in _tightened:
            return
        _tightened.add(key)
    tighten(key)
    tighten(key + ".1")


def _win_append_fd(path):
    """Windows only: a C fd for `path` opened with FILE_APPEND_DATA and no FILE_WRITE_DATA, so every
    write is an atomic append at the end of the file and two processes appending to the same log
    never tear a line. None on any error (ctypes or msvcrt missing, INVALID_HANDLE_VALUE, OSError),
    after closing a handle it opened."""
    try:
        import ctypes
        import msvcrt
    except ImportError:
        return None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateFileW.restype = ctypes.c_void_p
        kernel32.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong,
                                         ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel32.CreateFileW(os.fspath(path),
                                      0x0004 | 0x00100000,               # FILE_APPEND_DATA | SYNCHRONIZE
                                      0x1 | 0x2 | 0x4,                   # FILE_SHARE_READ|WRITE|DELETE
                                      None, 0x00000002, 0x00000080, None)  # OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL
        if not handle or handle == ctypes.c_void_p(-1).value:
            return None
        try:
            return msvcrt.open_osfhandle(handle, os.O_APPEND | os.O_WRONLY)
        except Exception:
            kernel32.CloseHandle(handle)
            return None
    except Exception:                   # ctypes raises AttributeError/TypeError too, not only OSError
        return None


def open_private(path, mode: str = "a", encoding: str = "utf-8"):
    """open() for a log or state file that is private: created 0600 (os.open, so it is never
    readable by others even for an instant), an older file tightened once. mode 'a' or 'w'.

    On POSIX a symlink planted at the path is not followed (O_NOFOLLOW) and the file behind it is
    left as it is; after opening, fstat says whether the file is a regular file of ours, and a FIFO,
    a directory or another user's file is refused with NotPrivate (an OSError) instead of being
    written into. A file we own and looser than 0600 is tightened through the open descriptor.
    Windows has no O_NOFOLLOW and no uid: it keeps the plain behaviour it had."""
    if mode not in ("a", "w"):
        raise ValueError(mode)
    if sys.platform == "win32" and mode.startswith("a"):
        fd = _win_append_fd(path)
        if fd is not None:
            try:
                return open(fd, mode, encoding=encoding)
            except Exception:
                os.close(fd)            # then fall back to the ordinary open below
    flags = os.O_WRONLY | os.O_CREAT | (os.O_APPEND if mode == "a" else os.O_TRUNC) | getattr(os, "O_BINARY", 0)
    if _posix():
        flags |= getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)   # a FIFO at the path must be refused, not waited on
    fd = os.open(os.fspath(path), flags, PRIVATE_MODE)
    try:
        st = os.fstat(fd) if _posix() else None
        if st is not None and not _mine(st):
            raise NotPrivate(f"{path} is not a regular file of ours")
        if st is not None and (st.st_mode & 0o777) != PRIVATE_MODE:
            os.fchmod(fd, PRIVATE_MODE)    # ours and looser than 0600: tighten what we just opened
        f = os.fdopen(fd, mode, encoding=encoding)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    tighten_once(path)
    return f


def _replace_retrying(src, dst, sleep=time.sleep):
    """os.replace(src, dst), retried on Windows only: while another thread or process is reading
    the target, os.replace raises PermissionError (WinError 5). Up to 10 tries with a short growing
    sleep (20 ms, 40 ms, … capped at 200 ms); the last PermissionError is re-raised. Any other
    exception, and every exception on other platforms, is raised at once."""
    if sys.platform != "win32":
        return os.replace(src, dst)
    delay = 0.02
    for attempt in range(10):
        try:
            return os.replace(src, dst)
        except PermissionError:
            if attempt == 9:
                raise
            sleep(delay)
            delay = min(delay * 2, 0.2)


def write_private_atomic(path, text: str, *, fsync: bool = True) -> None:
    """Replace `path` with `text`, atomically and 0600: a unique temp file in the same folder
    (mkstemp creates it 0600 with O_EXCL, so two writers never share one name), flushed, then
    os.replace (retried on Windows; see _replace_retrying). The old file is untouched when anything
    fails; the temp file is removed."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            if fsync:
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
        _replace_retrying(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    tighten(path)
