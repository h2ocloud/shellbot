"""ShellFrame logging primitives — shared by main.py and the Api mixin
modules (api_history / api_schedules) without circular imports.

Extracted from main.py in the God-class 分批拆解 (v0.23.0). `_dlog` appends one
timestamped line to the debug log through a standard RotatingFileHandler: one open
file kept behind one lock (the old version opened, stat'ed and, past 1 MB, read the
whole file back for every line, and two threads could drop each other's lines),
rotating to `.1` at 1 MB, created 0600. Best-effort: it never raises.
"""

import logging
import logging.handlers
import os
import sys
import tempfile as _tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
import tmux_guard  # noqa: F401  (test mode: tmux cannot reach the app's server; no-op otherwise)

import sf_config

IS_WIN = sys.platform == "win32"

TMP_DIR = Path("/tmp") if not IS_WIN else Path(_tempfile.gettempdir())


def _debug_log_path() -> str:
    """The app's log; a test process writes its own, in its run's folder (run_tests.sh
    removes it), so a test's lines never land in the log of the ShellBot running on that
    computer, where they read as the app's own (an unreadable config, a Traceback)."""
    if sf_config._running_tests():
        root = os.environ.get("SHELLFRAME_TEST_ROOT")
        return str(Path(root) / f"shellframe_debug-{os.getpid()}.log") if root \
            else str(Path(_tempfile.gettempdir()) / "shellframe_debug-tests.log")
    return str(TMP_DIR / "shellframe_debug.log")


DEBUG_LOG = _debug_log_path()

_LOG_MAX_BYTES = 1 * 1024 * 1024
_LOG_BACKUPS = 1
_ROLL_RETRY_S = 60.0


class PrivateRotatingHandler(logging.handlers.RotatingFileHandler):
    """RotatingFileHandler that creates its file 0600, writes quietly, and follows its path.

    * The file is opened with os.open(…, 0o600), and an older file is tightened once.
    * Before each line it checks that the path still names the open file. A log deleted while
      the app runs (a cleaner, a second process that rotated it) gets a fresh file instead of
      lines written into an unlinked one. A log truncated in place needs nothing: the file is
      opened for append, and the rollover test seeks to the real end.
    * On Windows the file is closed after each line, as before v0.75: Windows cannot rename a
      file another process holds open, so two writers that both kept it open never rotated.
      A rename that still fails there (the other process was writing) keeps the newer half in
      place, as before v0.75, instead of waiting to try again.
    * A failure is never printed (logging would write a traceback to stderr for each line)."""

    def _open(self):
        return sf_config.open_private(self.baseFilename, "a", self.encoding or "utf-8")

    def _stale(self) -> bool:
        """True when the file at baseFilename is not the one this handler holds open."""
        if self.stream is None or IS_WIN:
            return False
        try:
            on_disk = os.stat(self.baseFilename)
        except OSError:
            return True
        try:
            held = os.fstat(self.stream.fileno())
        except (OSError, ValueError):
            return True
        return (on_disk.st_ino, on_disk.st_dev) != (held.st_ino, held.st_dev)

    def emit(self, record):
        try:
            if self._stale():
                try:
                    self.stream.close()
                except Exception:
                    pass
                self.stream = None
            super().emit(record)
        except Exception:
            pass
        finally:
            if IS_WIN:
                self._let_go()

    def _let_go(self):
        """Close the file until the next line (Windows; every connector gateway writes this log too)."""
        if self.stream is not None:
            try:
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    _roll_retry_at = 0.0

    def shouldRollover(self, record):
        if time.monotonic() < self._roll_retry_at:
            return False
        return super().shouldRollover(record)

    def doRollover(self):
        try:
            super().doRollover()
        except OSError:
            if IS_WIN and self._cut_in_place():
                return
            self._roll_retry_at = time.monotonic() + _ROLL_RETRY_S

    def _cut_in_place(self) -> bool:
        """Windows, when the rename failed because another process had the file open: keep the
        newer half in place, from a line start, as before v0.75, so the log stays under its limit."""
        try:
            with open(self.baseFilename, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            cut = content.find("\n", len(content) // 2) + 1 or len(content) // 2
            with sf_config.open_private(self.baseFilename, "w") as f:
                f.write(content[cut:])
            return True
        except OSError:
            return False

    def handleError(self, record):
        pass


_log_lock = threading.RLock()
_handler = None
_handler_path = None


def _reset_after_fork():
    """Runs in the child after fork: a lock held by another thread at the fork moment stays held
    forever there (pty.fork when a tab opens), so the child's first _dlog would wait for it. The
    parent's handler and the lock inside it are not safe to reuse either. Start over."""
    global _log_lock, _handler, _handler_path
    _log_lock = threading.RLock()
    _handler = None
    _handler_path = None


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_after_fork)


def _handler_for(path: str):
    """The one handler for `path`: a changed DEBUG_LOG (a test points it at its own folder, after
    importing this module) closes the old file and opens the new one. Call with _log_lock held."""
    global _handler, _handler_path
    if _handler is not None and _handler_path == path:
        return _handler
    if _handler is not None:
        try:
            _handler.close()
        except Exception:
            pass
    _handler = PrivateRotatingHandler(path, mode="a", maxBytes=_LOG_MAX_BYTES, backupCount=_LOG_BACKUPS,
                                      encoding="utf-8", delay=True)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _handler_path = path
    return _handler


def _dlog(category: str, msg: str):
    """Append a timestamped line to the debug log. Best-effort, never raises.
    Rotates to `<log>.1` past _LOG_MAX_BYTES; the log and its rotated file are 0600."""
    try:
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        record = logging.makeLogRecord({"msg": f"{ts} [{category}] {msg}", "args": ()})
        with _log_lock:
            _handler_for(DEBUG_LOG).handle(record)
    except Exception:
        pass


def _swallow(context: str):
    """Log-and-swallow for known-safe except paths. The TG poll loop taught
    us that silent `except: pass` reads as "feels unstable, nothing in the
    logs" — same failure, now with a breadcrumb. Call from inside an except
    block; never raises."""
    try:
        import traceback
        exc = traceback.format_exc(limit=2).strip().splitlines()
        _dlog("swallow", f"{context}: {exc[-1] if exc else '?'}")
    except Exception:
        pass
