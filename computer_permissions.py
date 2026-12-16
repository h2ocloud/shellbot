"""computer_permissions: the "Grant permissions" and "Recheck" buttons of Settings -> Advanced -> "Operate this computer".

Both are the work of one click by the person, from ShellBot's own settings window (api_computer.py is the thin door). Nothing here
runs on its own, at start-up or from an AI: `computer_upstream` is the only other code that starts the helper, and it never touches
permissions.

  * `grant`: the person pressed "Grant permissions".
      1. Both switches (`experimental_computer_use`, `computer_use.enabled`) must be on, else `off` and nothing at all happens.
      2. The helper is started the usual way (`open -g -a <helper app>`) when it is not running, and its `status` is read.
         Both permissions already work: `already_granted`, and nothing is reset (a live session keeps what it uses).
      3. For each permission that does not work: `tccutil reset <service> <bundle id>`, ALWAYS with the helper's bundle id.
         Without an id `tccutil reset` clears the permission of every app. The argument lists are built here from constants.
         Then the helper is restarted (`permissions` relaunch; skipped while it is busy), so a process started after the reset asks.
      4. One socket request, `permissions` with `{"action": "request"}`: the helper itself calls the macOS prompting functions.
         It answers `requested`, `already_granted` or `rate_limited` (once per 20 seconds).
  * `relaunch`: the person pressed "Recheck" after switching the helper on in both lists. macOS applies a new permission only to a NEW
    process, so the helper is asked to restart (`permissions` with `{"action": "relaunch"}`: it answers `relaunching` and exits about
    0.3 s later; `busy` while any session or approval is live, and then nothing is restarted), started again, and its `status` is read.

Never reached from `_execute_sfctl`, the local HTTP API, Frame Link, a phone or an AI tool. The default runner, opener and socket refuse
while tests run, like `computer_upstream`'s.

stdlib only. Leaf (`computer_upstream` and `computer_panel` are imported inside functions).
"""
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

BUNDLE_ID = "com.h2ocloud.shellframe.computer"
TCC_BIN = "/usr/bin/tccutil"
SERVICES = ("Accessibility", "ScreenCapture")
ASK_TIMEOUT_S = 5.0
START_WAIT_S = 5.0
GONE_WAIT_S = 3.0
MAX_REPLY = 256 * 1024


def _fail(message: str, code: str, **extra) -> dict:
    return {"ok": False, "code": code, "error": message, **extra}


def _running_tests() -> bool:
    try:
        import sf_config
        return bool(sf_config._running_tests())
    except Exception:
        return os.environ.get("SHELLFRAME_TESTS") == "1"


def default_runner(argv, **kw):
    """`subprocess.run` for the two `tccutil` calls. Refuses while tests run (a test passes its own)."""
    if _running_tests():
        raise RuntimeError("the default runner refuses while tests run")
    return subprocess.run(argv, **kw)


def tccutil_argv(service: str) -> list:
    """The one argument list that is ever run: always ends with the helper's bundle id."""
    if service not in SERVICES:
        raise ValueError("unknown service")
    return [TCC_BIN, "reset", service, BUNDLE_ID]


def _on() -> bool:
    import computer_upstream
    return computer_upstream.MacUpstream().enabled()


def ask(socket_path, tool: str, args: dict, timeout: float = ASK_TIMEOUT_S):
    """One request to the helper. None when nobody listens; {"ok": False} when it did not answer properly; else its reply."""
    if not hasattr(socket, "AF_UNIX"):
        return None
    request = {"id": str(uuid.uuid4()), "tool": tool, "args": args}
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(timeout)
        try:
            s.connect(str(socket_path))
        except (FileNotFoundError, ConnectionRefusedError):
            return None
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


class _Ctx:
    def __init__(self, socket_path, app_path, opener, asker, platform, enabled, sleep, start_wait, gone_wait):
        import computer_upstream
        injected = socket_path is not None
        self.socket_path = Path(socket_path) if injected else computer_upstream.default_socket()
        self.app_path = Path(app_path) if app_path is not None else computer_upstream.DEFAULT_APP
        self.opener = opener or computer_upstream.default_opener
        self.ask = asker or ask
        self.platform = platform or sys.platform
        self.enabled = enabled or _on
        self.sleep = sleep
        self.start_wait = start_wait
        self.gone_wait = gone_wait
        self.default_socket_ok = injected or not _running_tests()

    def refusal(self):
        if self.platform != "darwin":
            return _fail("operating this computer is only available on macOS", "unsupported")
        if not self.enabled():
            return _fail("operating this computer is turned off", "off")
        if not self.app_path.exists():
            return _fail("the helper app is not installed", "not_installed")
        if not self.default_socket_ok:
            return _fail("the default socket is not used while tests run", "tests")
        return None

    def running(self) -> bool:
        return self.ask(self.socket_path, "status", {}, 2.0) is not None

    def start(self):
        """Start the helper the usual way when nothing listens; wait for the socket. None when it is up, else an error answer."""
        if self.running():
            return None
        try:
            self.opener(self.app_path)
        except Exception:
            return _fail("the helper did not start", "not_started")
        deadline = time.monotonic() + self.start_wait
        while time.monotonic() < deadline:
            if self.running():
                return None
            self.sleep(0.1)
        return _fail("the helper did not start", "not_started")


def grant(socket_path=None, app_path=None, run=None, opener=None, asker=None, platform=None, enabled=None, sleep=time.sleep,
          start_wait: float = START_WAIT_S) -> dict:
    """The "Grant permissions" button. {"ok": True, "status": "requested" | "already_granted" | "rate_limited"} or an error answer."""
    c = _Ctx(socket_path, app_path, opener, asker, platform, enabled, sleep, start_wait, GONE_WAIT_S)
    bad = c.refusal()
    if bad:
        return bad
    run = run or default_runner
    # Read what the helper has first: a permission that already works is never reset (that would pull it from under a live
    # session). Only a missing one is cleared — also the case of a stale switch after the helper was rebuilt — and asked again.
    bad = c.start()
    if bad:
        return bad
    st = c.ask(c.socket_path, "status", {}, ASK_TIMEOUT_S)
    result = st.get("result") if isinstance(st, dict) and isinstance(st.get("result"), dict) else {}
    missing = [svc for svc, key in (("Accessibility", "accessibility"), ("ScreenCapture", "screen_recording"))
               if result.get(key) is not True]
    if not missing:
        return {"ok": True, "status": "already_granted"}
    for service in missing:
        try:
            done = run(tccutil_argv(service), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
        except Exception:
            return _fail("could not reset the permission list", "tccutil_failed")
        if getattr(done, "returncode", 0) not in (0, None):
            return _fail("could not reset the permission list", "tccutil_failed")
    # Ask from a helper started AFTER the reset, the order measured on this Mac (12/17 probe: reset, a new process asks, the
    # person allows, restart). A helper busy with a session or an approval is not restarted; it asks itself.
    again = c.ask(c.socket_path, "permissions", {"action": "relaunch"}, ASK_TIMEOUT_S)
    if isinstance(again, dict) and again.get("status") == "relaunching":
        deadline = time.monotonic() + c.gone_wait
        while time.monotonic() < deadline and c.running():
            c.sleep(0.1)
        bad = c.start()
        if bad:
            return bad
    reply = c.ask(c.socket_path, "permissions", {"action": "request"}, ASK_TIMEOUT_S)
    if not isinstance(reply, dict) or reply.get("ok") is not True:
        status = reply.get("status") if isinstance(reply, dict) else None
        return _fail("the helper did not take the request", status if isinstance(status, str) and status else "helper_error")
    status = reply.get("status")
    return {"ok": True, "status": status if status in ("requested", "already_granted") else "requested"}


def relaunch(socket_path=None, app_path=None, opener=None, asker=None, platform=None, enabled=None, sleep=time.sleep,
             start_wait: float = START_WAIT_S, gone_wait: float = GONE_WAIT_S, snapshot=None) -> dict:
    """The "Recheck" button: restart the helper so macOS applies new permissions, start it again, read its status.
    {"ok": True, "state": <computer_panel.snapshot>} or {"ok": False, "code": "busy" | ...}."""
    c = _Ctx(socket_path, app_path, opener, asker, platform, enabled, sleep, start_wait, gone_wait)
    bad = c.refusal()
    if bad:
        return bad
    reply = c.ask(c.socket_path, "permissions", {"action": "relaunch"}, ASK_TIMEOUT_S)
    if isinstance(reply, dict):
        if reply.get("status") == "busy":
            return _fail("a session or an approval is still open", "busy")
        if reply.get("status") == "relaunching":
            deadline = time.monotonic() + gone_wait
            while time.monotonic() < deadline and c.running():
                c.sleep(0.1)
    bad = c.start()
    if bad:
        return bad
    import computer_panel
    snap = (snapshot or computer_panel.snapshot)(socket_path=c.socket_path, app_path=c.app_path, platform=c.platform)
    return {"ok": True, "state": snap}
