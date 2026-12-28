"""computer_panel: what Settings -> Advanced -> "Operate this computer" shows and does (api_computer.py is the thin door).

The settings switch (`settings.computer_use.enabled`) is a convenience, not a boundary. An AI program in a tab runs as
the same account and can edit config.json. Every real decision is made inside the native helper "ShellBot Computer"
and needs the person's click in its own window; nothing here grants or checks anything.

Two things only:
  * `snapshot`: the state of the three steps (is the helper installed, is it running, does it hold the two
    permissions). On Windows there are no permissions to hold. The helper's own `status` tool is asked once over its socket, with a 2 second limit, on a worker
    thread. This module never starts the helper: it has no opener and never runs `open -a` on the app. A helper that is
    not running is reported as "not_running"; the first AI call that needs it starts it (computer_upstream does that).
    The helper's `status` is L0 and answers a caller outside a tab, so no session or approval is involved.
  * `open_pane`: the two System Settings panes, by a fixed id (`accessibility`, `screen_recording`). The page never
    passes a URL. Opening a pane only shows it: nothing in this module asks macOS for a permission (no prompting
    accessibility check, no screen capture call; Python has neither here).

stdlib only. Leaf: imports nothing from main. `computer_upstream` is imported inside functions, so the settings window
does not load the MCP gateway unless the section is used.
"""
import json
import os
import socket
import subprocess
import sys
import threading
import uuid
from pathlib import Path

BUILD_CMD = "scripts/build_computer_helper.sh build/computer"
APP_REL = "build/computer/ShellBot Computer.app"
WIN_BUILD_CMD = "powershell -ExecutionPolicy Bypass -File scripts\\build_computer_helper.ps1"
WIN_APP_REL = "build/computer/ShellBotComputer.exe"
STATE_TIMEOUT_S = 2.0
MAX_REPLY = 256 * 1024
PANES = {
    "accessibility": "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
    "screen_recording": "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
}
OPEN_BIN = "/usr/bin/open"
OPEN_TIMEOUT_S = 5


def _fail(message: str, code: str) -> dict:
    return {"ok": False, "code": code, "error": message}


def _running_tests() -> bool:
    try:
        import sf_config
        return bool(sf_config._running_tests())
    except Exception:
        return os.environ.get("SHELLFRAME_TESTS") == "1"


def _defaults():
    """(where the helper listens, its app). On Windows the first is None: computer_upstream_win knows its pipe."""
    if sys.platform == "win32":
        import computer_upstream_win
        return None, computer_upstream_win.DEFAULT_APP
    import computer_upstream
    return computer_upstream.default_socket(), computer_upstream.DEFAULT_APP


def ask_status(socket_path, timeout: float = STATE_TIMEOUT_S):
    """One `status` request to the helper. None when nobody listens (no socket, refused): the helper is not running.
    A dict when something is there: the helper's reply, or {"ok": False} when it did not answer properly in time.
    Never starts anything."""
    return ask(socket_path, "status", {}, timeout)


VOICE_ACTIONS = ("stop", "state", "waiting", "switched")


def voice(action: str, timeout: float = STATE_TIMEOUT_S, on: bool = None, switched: dict = None):
    """Voice mode's one way to the helper (its `voice` tool, which takes calls from ShellBot itself and not from a tab):
    "stop" ends every session, like the stop key; "state" reads how many there are and why the last one ended;
    "waiting" with `on` puts the red banner's fixed "the AI has stopped, say the next sentence" phrase up or down;
    "switched" with `switched` ({"sid", "tab", "score"}) says the person moved the screen to one of ShellBot's tabs by
    voice, so a step the AI aims at ShellBot is refused with that reason (it was refused anyway), and `on=False` takes
    that back. Nothing else: it cannot start or lengthen a session. Same answers as ask_status; None for any other
    action."""
    if action not in VOICE_ACTIONS:
        return None
    if action != "switched" and (action == "waiting") != isinstance(on, bool):
        return None
    if action == "switched":
        if on is False:
            args = {"action": action, "on": False}
        elif isinstance(switched, dict) and switched.get("sid") and switched.get("tab"):
            args = {"action": action, "sid": str(switched["sid"]), "tab": str(switched["tab"]),
                    "score": float(switched.get("score") or 0.0)}
        else:
            return None
    else:
        args = {"action": action, "on": on} if action == "waiting" else {"action": action}
    return ask(_defaults()[0], "voice", args, timeout)


def _fx_flags() -> dict:
    """The two visual-effect switches (settings.computer_use.fx_cursor / fx_screen), sent with every request so the helper follows the
    settings page too (it reads no config). Absent is on."""
    try:
        import computer_upstream
        return computer_upstream.MacUpstream().fx_flags()
    except Exception:
        return {"cursor": True, "screen": True}


def _connect(socket_path, timeout: float):
    """A connection to the helper. FileNotFoundError or ConnectionRefusedError when none is running."""
    if sys.platform == "win32":
        import computer_upstream_win
        return computer_upstream_win.connect(socket_path, timeout=timeout)
    if not hasattr(socket, "AF_UNIX"):
        raise FileNotFoundError("no such connection here")
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(timeout)
        s.connect(str(socket_path))
    except BaseException:
        s.close()
        raise
    return s


def ask(socket_path, tool: str, args: dict, timeout: float = STATE_TIMEOUT_S):
    """One request to the helper, from ShellBot itself (not a tab): `status`, or `voice` (through voice()). Same answers
    as ask_status. Never starts anything."""
    request = {"id": str(uuid.uuid4()), "tool": tool, "args": dict(args or {}), "fx": _fx_flags()}
    try:
        s = _connect(socket_path, timeout)
    except (FileNotFoundError, ConnectionRefusedError):
        return None
    except OSError:
        return {"ok": False}
    try:
        s.sendall(json.dumps(request, separators=(",", ":")).encode("utf-8") + b"\n")
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(65536)
            if not chunk:
                return {"ok": False}
            buf += chunk
            if len(buf) > MAX_REPLY:
                return {"ok": False}
        reply = json.loads(buf.split(b"\n", 1)[0].decode("utf-8", "replace"))
    except (OSError, ValueError):
        return {"ok": False}
    finally:
        try:
            s.close()
        except OSError:
            pass
    return reply if isinstance(reply, dict) and reply.get("id") == request["id"] else {"ok": False}


def _bool_or_none(v):
    return v if isinstance(v, bool) else None


def snapshot(socket_path=None, app_path=None, platform=None, timeout: float = STATE_TIMEOUT_S, asker=None) -> dict:
    """The panel's state. `asker(socket_path, timeout)` is the status call (a test passes its own); the default socket is
    never used while tests run, as in computer_upstream."""
    platform = platform or sys.platform
    win = platform == "win32"
    out = {"ok": True, "supported": win or platform == "darwin", "installed": False,
           "build_cmd": WIN_BUILD_CMD if win else BUILD_CMD, "app_rel": WIN_APP_REL if win else APP_REL,
           "helper": "not_running", "accessibility": None, "screen_recording": None, "stop_key_ok": None, "version": ""}
    if not out["supported"]:
        out["helper"] = "unsupported"
        return out
    injected = socket_path is not None
    if socket_path is None or app_path is None:
        d_sock, d_app = _defaults()
        socket_path = socket_path if socket_path is not None else d_sock
        app_path = app_path if app_path is not None else d_app
    out["installed"] = Path(app_path).exists()
    if not out["installed"]:
        return out                                   # nothing to ask: no helper without its app
    if not injected and _running_tests():
        return out                                   # the real socket is never used by a test
    box = []
    ask = asker or ask_status
    worker = threading.Thread(target=lambda: box.append(ask(socket_path, timeout)), name="computer-panel-status", daemon=True)
    worker.start()
    worker.join(timeout)
    reply = box[0] if box else None
    if worker.is_alive():
        out["helper"] = "error"
        return out
    if not isinstance(reply, dict):
        return out                                   # no socket, refused, closed: the helper is not running
    res = reply.get("result") if isinstance(reply.get("result"), dict) else {}
    if reply.get("ok") is not True:
        out["helper"] = "error"
        return out
    out.update({"helper": "running", "accessibility": _bool_or_none(res.get("accessibility")),
                "screen_recording": _bool_or_none(res.get("screen_recording")),
                "stop_key_ok": _bool_or_none(res.get("stop_key_ok")),
                "version": res.get("version") if isinstance(res.get("version"), str) else ""})
    return out


def open_pane(which, run=subprocess.run, platform=None) -> dict:
    """`which` is `accessibility` or `screen_recording`; the URL is chosen here. `run(argv, **kw)` runs /usr/bin/open (no shell)."""
    which = which if isinstance(which, str) else ""
    if which not in PANES:
        return _fail("unknown target", "bad_target")
    if (platform or sys.platform) != "darwin":
        return _fail("this computer has no such settings pane", "unsupported")
    try:
        run([OPEN_BIN, PANES[which]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=OPEN_TIMEOUT_S, check=False)
    except Exception:
        return _fail("could not open System Settings", "open_failed")
    return {"ok": True}
