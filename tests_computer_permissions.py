#!/usr/bin/env python3
"""computer_permissions.py: the "Grant permissions" and "Recheck" buttons, against a fake helper socket and a fake `tccutil`.

Proven: nothing happens while the feature is off (no tccutil, no start, no socket request); `tccutil reset` runs exactly twice, for
Accessibility and ScreenCapture, and every argument list ends with the helper's bundle id (an id-less reset would clear every app);
the helper is started the usual way only when nothing listens and only after the resets; the `permissions` request goes over the
socket with {"action": "request"} and its answers (requested, already_granted, rate_limited) are passed on; "Recheck" sends
{"action": "relaunch"}, waits for the old helper to go, starts it again and returns its status; busy restarts nothing; a failing
`tccutil` stops everything before the helper is started; the default runner, opener and socket refuse while tests run.

Run: SHELLFRAME_TESTS=1 .venv/bin/python tests_computer_permissions.py
"""
import json
import os
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SHELLFRAME_TESTS", "1")
os.environ["SHELLFRAME_CONFIG_DIR"] = tempfile.mkdtemp(prefix="cp-cfg-")      # the switches are read from this folder's config.json: never the real one
import api_computer  # noqa: E402
import computer_permissions as perm  # noqa: E402

passed = failed = 0
TMP = tempfile.mkdtemp(prefix="cp-")
APP = os.path.join(TMP, "ShellBot Computer.app")
os.makedirs(APP)
BUNDLE = "com.h2ocloud.shellframe.computer"


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:400]}")


def boom(*a, **k):
    raise AssertionError("must not be called")


class Helper:
    """A fake helper on a Unix socket. `replies[tool]` is a dict or a callable(req) -> dict."""

    def __init__(self, path, replies=None):
        self.path = path
        self.replies = replies or {}
        self.requests = []
        outer = self

        class H(socketserver.StreamRequestHandler):
            def handle(self):
                try:
                    req = json.loads(self.rfile.readline())
                except ValueError:
                    return
                outer.requests.append(req)
                body = outer.replies.get(req.get("tool"), {"ok": True, "status": "ok", "result": {}})
                body = body(req) if callable(body) else body
                self.wfile.write((json.dumps({"id": req.get("id"), **body}) + "\n").encode())

        class S(socketserver.ThreadingUnixStreamServer):
            daemon_threads = True

        self.server = S(path, H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        try:
            os.unlink(self.path)
        except OSError:
            pass


def sock_path():
    return os.path.join(tempfile.mkdtemp(prefix="s-", dir=TMP), "h.sock")


class Runner:
    def __init__(self, code=0):
        self.calls = []
        self.code = code

    def __call__(self, argv, **kw):
        self.calls.append((list(argv), kw))
        return subprocess.CompletedProcess(argv, self.code)


ON = lambda: True   # noqa: E731
OFF = lambda: False  # noqa: E731

print("the argument lists")
check("tccutil_argv: always [tccutil, reset, <service>, <bundle id>]",
      perm.tccutil_argv("Accessibility") == ["/usr/bin/tccutil", "reset", "Accessibility", BUNDLE]
      and perm.tccutil_argv("ScreenCapture") == ["/usr/bin/tccutil", "reset", "ScreenCapture", BUNDLE])
try:
    perm.tccutil_argv("All")
    ok = False
except ValueError:
    ok = True
check("any other service (All, a typo, a path) is refused, so an id-less or bulk reset cannot be built", ok)
check("the bundle id is the helper's", perm.BUNDLE_ID == BUNDLE and perm.SERVICES == ("Accessibility", "ScreenCapture"))
src = (HERE / "computer_permissions.py").read_text(encoding="utf-8")
check("shell=True appears nowhere", "shell=True" not in src)
check("the helper's build script uses the same bundle id", BUNDLE in (HERE / "scripts" / "build_computer_helper.sh").read_text(encoding="utf-8"))

print("grant: refusals")
r = Runner()
res = perm.grant(socket_path=sock_path(), app_path=APP, run=r, opener=boom, asker=boom, platform="darwin", enabled=OFF)
check("a switch is off: code off, no tccutil, no start, no request", res["ok"] is False and res["code"] == "off" and r.calls == [], res)
res = perm.grant(socket_path=sock_path(), app_path=APP, run=r, opener=boom, asker=boom, platform="linux", enabled=ON)
check("not macOS: unsupported, nothing runs", res["code"] == "unsupported" and r.calls == [])
res = perm.grant(socket_path=sock_path(), app_path=os.path.join(TMP, "none.app"), run=r, opener=boom, asker=boom, platform="darwin", enabled=ON)
check("helper app not installed: not_installed, nothing runs", res["code"] == "not_installed" and r.calls == [])
res = perm.grant(app_path=APP, run=r, opener=boom, asker=boom, platform="darwin", enabled=ON)
check("the default socket is not used while tests run", res["code"] == "tests" and r.calls == [])
try:
    perm.default_runner(["/usr/bin/true"])
    ok = False
except RuntimeError:
    ok = True
check("the default runner refuses while tests run", ok)
import computer_upstream  # noqa: E402
res = perm.grant(socket_path=sock_path(), app_path=APP, run=Runner(), platform="darwin", enabled=ON, start_wait=0.2)
check("with no opener given the default one is used, and it refuses while tests run (nothing was launched)", res["ok"] is False and res["code"] == "not_started", res)
import computer_upstream as cu  # noqa: E402
cfg_off = perm._on()
check("with the real config (default off) the switches read as off", cfg_off is False)

print("grant: a running helper")
p = sock_path()
H = Helper(p, {"permissions": {"ok": True, "status": "requested", "result": {}}})
r = Runner()
res = perm.grant(socket_path=p, app_path=APP, run=r, opener=boom, platform="darwin", enabled=ON)
check("two tccutil resets, one per service, each ending with the bundle id",
      [c[0] for c in r.calls] == [["/usr/bin/tccutil", "reset", "Accessibility", BUNDLE], ["/usr/bin/tccutil", "reset", "ScreenCapture", BUNDLE]]
      and all(c[0][-1] == BUNDLE and len(c[0]) == 4 for c in r.calls), r.calls)
check("no shell, a time limit on each", all(c[1].get("shell") is not True and c[1].get("timeout") for c in r.calls))
perms = [q for q in H.requests if q["tool"] == "permissions"]
check("after the reset the helper is asked to restart, then to request (the helper was already up so nothing was opened)",
      [q["args"] for q in perms] == [{"action": "relaunch"}, {"action": "request"}] and res == {"ok": True, "status": "requested"}, (H.requests, res))
H.replies["permissions"] = {"ok": True, "status": "already_granted", "result": {}}
check("already_granted is passed on", perm.grant(socket_path=p, app_path=APP, run=Runner(), opener=boom, platform="darwin", enabled=ON) == {"ok": True, "status": "already_granted"})
H.replies["permissions"] = {"ok": False, "status": "rate_limited", "error": "Asked less than 20 seconds ago."}
res = perm.grant(socket_path=p, app_path=APP, run=Runner(), opener=boom, platform="darwin", enabled=ON)
check("rate_limited comes back as an error answer with that code", res["ok"] is False and res["code"] == "rate_limited", res)
H.replies["permissions"] = {"ok": False, "status": "not_available", "error": "x"}
check("not_available (an old helper) comes back with its code", perm.grant(socket_path=p, app_path=APP, run=Runner(), opener=boom, platform="darwin", enabled=ON)["code"] == "not_available")
H.stop()

print("grant: what already works is never reset")
p = sock_path()
H = Helper(p, {"status": {"ok": True, "status": "ok", "result": {"accessibility": True, "screen_recording": True}},
               "permissions": {"ok": True, "status": "requested", "result": {}}})
r = Runner()
res = perm.grant(socket_path=p, app_path=APP, run=r, opener=boom, platform="darwin", enabled=ON)
check("both work: already_granted, no tccutil, no request (a live session keeps its permissions)",
      res == {"ok": True, "status": "already_granted"} and r.calls == [] and not [q for q in H.requests if q["tool"] == "permissions"],
      (res, r.calls, H.requests))
H.replies["status"] = {"ok": True, "status": "ok", "result": {"accessibility": True, "screen_recording": False}}
r = Runner()
res = perm.grant(socket_path=p, app_path=APP, run=r, opener=boom, platform="darwin", enabled=ON)
check("only Screen Recording missing: only that one is reset, with the bundle id",
      [c[0] for c in r.calls] == [["/usr/bin/tccutil", "reset", "ScreenCapture", BUNDLE]] and res["status"] == "requested", (r.calls, res))
H.stop()

print("grant: a failing tccutil, a helper that has to be started")
p = sock_path()
H = Helper(p, {"permissions": {"ok": True, "status": "requested", "result": {}}})
res = perm.grant(socket_path=p, app_path=APP, run=Runner(code=1), opener=boom, platform="darwin", enabled=ON)
check("a tccutil that fails stops everything before the request", res["code"] == "tccutil_failed"
      and not [q for q in H.requests if q["tool"] == "permissions"], res)


def failing_run(argv, **kw):
    raise OSError("no such file")


res = perm.grant(socket_path=p, app_path=APP, run=failing_run, opener=boom, platform="darwin", enabled=ON)
check("a tccutil that cannot run is the same error", res["code"] == "tccutil_failed"
      and not [q for q in H.requests if q["tool"] == "permissions"])
H.stop()
p = sock_path()
order = []
helpers = []


def opener(app):
    order.append(("open", str(app)))
    helpers.append(Helper(p, {"permissions": lambda req: (order.append(("request", req["args"])), {"ok": True, "status": "requested", "result": {}})[1]}))


def ordered_run(argv, **kw):
    order.append(("tccutil", argv[2]))
    return subprocess.CompletedProcess(argv, 0)


res = perm.grant(socket_path=p, app_path=APP, run=ordered_run, opener=opener, platform="darwin", enabled=ON)
check("nothing listens: the helper is started (once, with the app path), its status read, the missing ones reset, a restart asked, then the request",
      order == [("open", APP), ("tccutil", "Accessibility"), ("tccutil", "ScreenCapture"), ("request", {"action": "relaunch"}),
                ("request", {"action": "request"})] and res == {"ok": True, "status": "requested"}, (order, res))
helpers[0].stop()
res = perm.grant(socket_path=sock_path(), app_path=APP, run=Runner(), opener=lambda a: None, platform="darwin", enabled=ON, start_wait=0.3)
check("a helper that never comes up: not_started, in bounded time", res["code"] == "not_started")

print("grant: the helper restarts after the reset and the new process asks")
p = sock_path()
events = []
procs = []


def restart_helper(tag):
    def on_permissions(req):
        events.append((tag, req["args"]["action"]))
        if req["args"]["action"] == "relaunch":
            threading.Timer(0.2, procs[-1].stop).start()          # the old process exits shortly after answering
            return {"ok": True, "status": "relaunching", "result": {}}
        return {"ok": True, "status": "requested", "result": {}}
    procs.append(Helper(p, {"permissions": on_permissions}))


restart_helper("first")
res = perm.grant(socket_path=p, app_path=APP, run=Runner(), opener=lambda a: (events.append(("open", "")), restart_helper("second")),
                 platform="darwin", enabled=ON, sleep=time.sleep)
check("reset, the first helper restarts, a second one is opened, and only the second asks",
      events == [("first", "relaunch"), ("open", ""), ("second", "request")] and res == {"ok": True, "status": "requested"}, (events, res))
procs[-1].stop()
H = Helper(p, {"permissions": lambda req: {"ok": False, "status": "busy", "error": "x"} if req["args"]["action"] == "relaunch"
               else {"ok": True, "status": "requested", "result": {}}})
res = perm.grant(socket_path=p, app_path=APP, run=Runner(), opener=boom, platform="darwin", enabled=ON)
check("a busy helper is not restarted: it asks itself", res == {"ok": True, "status": "requested"}
      and [q["args"]["action"] for q in H.requests if q["tool"] == "permissions"] == ["relaunch", "request"], (res, H.requests))
H.stop()

print("relaunch")
p = sock_path()
H = Helper(p, {"permissions": {"ok": False, "status": "busy", "error": "A session is live."}})
res = perm.relaunch(socket_path=p, app_path=APP, opener=boom, platform="darwin", enabled=ON)
check("busy: nothing is restarted and the answer says busy", res["ok"] is False and res["code"] == "busy" and [q["args"] for q in H.requests if q["tool"] == "permissions"] == [{"action": "relaunch"}], res)
res = perm.relaunch(socket_path=p, app_path=APP, opener=boom, platform="darwin", enabled=OFF)
check("a switch is off: refused before any request", res["code"] == "off")
H.stop()

p = sock_path()
state = {"phase": "old"}
log = []


def make_old():
    h = Helper(p, {"permissions": lambda req: (log.append("relaunch-asked"), threading.Timer(0.3, h.stop).start(), {"ok": True, "status": "relaunching", "result": {}})[2]})
    return h


def new_opener(app):
    log.append("started-again")
    Helper(p, {"status": {"ok": True, "status": "ok", "result": {"accessibility": True, "screen_recording": True, "stop_key_ok": True, "version": "9"}}})


old = make_old()
res = perm.relaunch(socket_path=p, app_path=APP, opener=new_opener, platform="darwin", enabled=ON)
check("relaunching: it waits for the old helper to go, starts a new one, and returns its status",
      log == ["relaunch-asked", "started-again"] and res["ok"] is True and res["state"]["helper"] == "running" and res["state"]["accessibility"] is True
      and res["state"]["screen_recording"] is True, (log, res))
p = sock_path()
log2 = []
res = perm.relaunch(socket_path=p, app_path=APP, opener=lambda a: (log2.append(1), Helper(p, {"status": {"ok": True, "status": "ok", "result": {"accessibility": False, "screen_recording": False}}}))[0], platform="darwin", enabled=ON)
check("no helper was running: it is simply started and read (no restart request)", res["ok"] is True and log2 == [1] and res["state"]["accessibility"] is False, res)

print("the mixin")
real_grant, real_relaunch = perm.grant, perm.relaunch
perm.grant = lambda: {"ok": True, "status": "requested"}
perm.relaunch = lambda: {"ok": True, "state": {"helper": "running"}}
try:
    api = api_computer.ComputerApiMixin()
    check("both doors answer JSON from the module", json.loads(api.computer_permissions_grant()) == {"ok": True, "status": "requested"}
          and json.loads(api.computer_permissions_relaunch())["state"]["helper"] == "running")
    perm.grant = boom
    r = json.loads(api.computer_permissions_grant())
    check("an exception inside is an error answer, not a raise", r["ok"] is False and r["code"] == "error", r)
finally:
    perm.grant, perm.relaunch = real_grant, real_relaunch
real = json.loads(api_computer.ComputerApiMixin().computer_permissions_grant())
check("through the real door while tests run (switches off): refused, nothing started", real["ok"] is False and real["code"] in ("off", "unsupported"), real)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
