#!/usr/bin/env python3
"""Operate this computer on Windows, the MCP side: `WinUpstream`, the `win_*` tools of ShellBot's gateway.

The tools, their schemas, the switches and the words are `computer_upstream`'s (the Mac's); this module holds what differs:

  * The helper is `build/computer/ShellBotComputer.exe` (windows/computer_helper/, built by scripts/build_computer_helper.ps1).
  * It is reached over a named pipe that only this account can open, one name for each account and ShellBot folder. The
    connection is made from the process that runs the tool, in the calling thread, because the helper finds out who is
    asking from that process and the programs above it. The program at the other end is checked to be that helper.
  * App ids are program names ("notepad.exe"), keys are Windows keys ("ctrl+t").

Windows does not ask for a permission before a program may look at the screen or use the mouse, so the helper governs what an
AI does through these tools, not what a program could do by itself.

stdlib only.
"""
import ctypes
import hashlib
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import computer_upstream as cu

ROOT = Path(__file__).resolve().parent
DEFAULT_APP = ROOT / "build" / "computer" / "ShellBotComputer.exe"

# What the shared texts say about the Mac, in Windows' words. In this order.
_WORDS = [
    (r" Never run screencapture:\n   macOS would ask the person for a screen recording permission\. mac_look gives the picture \(live view\)\.",
     "\n   mac_look gives the picture (live view); do not take one another way."),
    (r"\bmac_", "win_"),
    (r"com\.apple\.\w+", "notepad.exe"),
    (r"\bcmd\+shift\+4\b", "ctrl+shift+s"), (r"\bcmd\+", "ctrl+"),
    (r"Ctrl\+Option\+Esc", "Ctrl+Alt+Esc"),
    (r"\b([Aa]pp) bundle id", r"\1 id"), (r"[Bb]undle id", lambda m: "App id" if m.group()[0] == "B" else "app id"),
    (r"System Settings", "Windows Settings"),
    (r"\(menu bar first\)", "(open menus first)"),
    (r"With no window, use the app's menu bar\. ", ""),
    (r"only available on macOS for now", "only available on Windows and macOS"),
    (r"the Mac slept", "the PC slept"), (r"this Mac\b", "this PC"), (r"這台 Mac", "這台電腦"),
    (r"(\"apps\" is a list of) app ids", r"\1 app ids (a program's file name, for example notepad.exe or chrome.exe)"),
    (r"Do not start your own tmux or session ", "Do not start your own session "),
]

SENTENCES = {
    "app_not_found": "That app is not on this PC, or has no window. Ask the person to open it; do not guess another app id.",
    "blocked_app": "That app is on the block list (Windows Settings, the registry and system consoles, password apps, sign-in and security windows, "
                   "remote desktop and VPN clients, ShellBot itself). Stop, tell the person, and do not try another way.",
    "elevated_app": "That app runs as administrator, and Windows drops the mouse and keyboard of other programs there, so nothing was done. "
                    "Stop and tell the person: they do this step, or start that app without administrator rights.",
    "not_in_tab": "This only works from a ShellBot tab the person can see. In Git Bash run sfctl by itself, not behind a pipe or `timeout`: "
                  "those lose the link to the tab.",
    "no_frame": "The screen could not be captured (it may show a Windows security question or be locked). Wait a moment and try once more; if it stays, tell the person.",
}


def words(text: str) -> str:
    for pattern, to in _WORDS:
        text = re.sub(pattern, to, text)
    return text


def pipe_name(profile=None, root=None) -> str:
    """The same name the helper makes (Program.PipeName)."""
    text = str(profile or Path.home()).lower() + "|" + str(root or ROOT).lower()
    return "\\\\.\\pipe\\shellbot-computer-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


class PipeConn:
    """A named pipe with the few socket methods `MacUpstream._ask` uses. Raises FileNotFoundError when no helper listens."""

    def __init__(self, name: str, timeout: float = 5.0):
        import _winapi
        if not name.startswith("\\\\.\\pipe\\"):
            raise FileNotFoundError(name)
        self._w, self._timeout = _winapi, timeout
        deadline = time.monotonic() + min(timeout, 2.0)
        while True:
            try:
                # SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION: the other end may see who this is, never act as them
                self._h = _winapi.CreateFile(name, _winapi.GENERIC_READ | _winapi.GENERIC_WRITE, 0, _winapi.NULL, _winapi.OPEN_EXISTING,
                                             _winapi.FILE_FLAG_OVERLAPPED | 0x00100000 | 0x00010000, _winapi.NULL)
                return
            except OSError as e:
                if e.winerror != _winapi.ERROR_PIPE_BUSY or time.monotonic() >= deadline:
                    raise
            time.sleep(0.05)

    def settimeout(self, seconds: float) -> None:
        self._timeout = seconds

    def _finish(self, ov, err):
        w = self._w
        if err == w.ERROR_IO_PENDING and w.WaitForMultipleObjects([ov.event], False, max(0, int(self._timeout * 1000))) == w.WAIT_TIMEOUT:
            ov.cancel()
            try:
                ov.GetOverlappedResult(True)
            except OSError:
                pass
            raise socket.timeout("timed out")
        return ov.GetOverlappedResult(True)[0]

    def sendall(self, data: bytes) -> None:
        while data:
            n = self._finish(*self._w.WriteFile(self._h, data, overlapped=True))
            data = data[n:]

    def recv(self, size: int) -> bytes:
        try:
            ov, err = self._w.ReadFile(self._h, size, overlapped=True)
            n = self._finish(ov, err)
        except BrokenPipeError:
            return b""
        return bytes(ov.getbuffer()[:n])

    def server_path(self) -> str:
        """The program at the other end of the pipe; "" when it cannot be told."""
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = ctypes.c_void_p
        pid = ctypes.c_ulong(0)
        if not k.GetNamedPipeServerProcessId(ctypes.c_void_p(self._h), ctypes.byref(pid)):
            return ""
        h = k.OpenProcess(0x1000, False, pid.value)
        if not h:
            return ""
        try:
            buf, n = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
            return buf.value if k.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(n)) else ""
        finally:
            k.CloseHandle(ctypes.c_void_p(h))

    def close(self) -> None:
        h, self._h = self._h, None
        if h is not None:
            self._w.CloseHandle(h)


def connect(name=None, app_path=None, timeout: float = 5.0) -> PipeConn:
    """The helper's pipe. With no `name` (the real one) the program that answers must be this ShellBot's own helper."""
    conn = PipeConn(str(name or pipe_name()), timeout)
    if name is None:
        want, got = os.path.normcase(str(app_path or DEFAULT_APP)), os.path.normcase(conn.server_path())
        if got != want:
            conn.close()
            raise PermissionError("another program answers on the helper's pipe")
    return conn


def default_opener(app_path) -> None:
    """Start the helper, so that it outlives the tab that needed it. Refuses while tests run."""
    if cu._running_tests():
        raise RuntimeError("the default opener refuses while tests run")
    detached = 0x00000008 | 0x00000200                            # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True, "cwd": str(Path.home())}
    try:
        subprocess.Popen([str(app_path)], creationflags=detached | 0x01000000, **kw)     # CREATE_BREAKAWAY_FROM_JOB
    except OSError:
        subprocess.Popen([str(app_path)], creationflags=detached, **kw)


class WinUpstream(cu.MacUpstream):
    name = "win"

    def __init__(self, settings=None, socket_path=None, app_path=None, opener=None, platform=sys.platform, **kw):
        super().__init__(settings=settings, socket_path=socket_path, app_path=app_path or DEFAULT_APP, opener=opener or default_opener,
                         platform=platform, **kw)
        self.pipe = str(socket_path) if socket_path is not None else None

    def available(self) -> str:
        return "unsupported" if self.platform != "win32" else ""

    words = staticmethod(words)

    def list_tools(self) -> list:
        return _deep(super().list_tools())

    def _connect_once(self):
        return connect(self.pipe, self.app_path, min(self.timeout, 5.0))

    def _sentence(self, tool: str, reply: dict) -> str:
        res = reply.get("result") if isinstance(reply.get("result"), dict) else {}
        own = SENTENCES.get(str(reply.get("status") or ""))
        if own and reply.get("ok") is not True and not res.get("handoff_over"):
            return own
        return super()._sentence(tool, reply)


def _deep(v):
    """The tools as Windows words them: names, descriptions and schemas."""
    if isinstance(v, str):
        return words(v)
    if isinstance(v, dict):
        return {k: _deep(x) if k != "pattern" else x for k, x in v.items()}
    return [_deep(x) for x in v] if isinstance(v, list) else v
