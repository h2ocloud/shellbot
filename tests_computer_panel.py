#!/usr/bin/env python3
"""The settings panel of "Operate this computer", Python side (computer_panel.py, api_computer.py).

Proven: the state of the three steps comes from one `status` call to the helper's socket (a fake helper here), with a 2 s
limit; a helper that is not installed is never asked; a socket nobody listens on is "not_running"; a helper that hangs is
"error" within the limit; the default socket is never used while tests run; nothing here can start the helper (no opener,
subprocess is patched to fail); the two System Settings panes are opened by fixed ids only, with no shell and no URL
from the page; the mixin has exactly the two methods and nothing outside the app's own window can reach them; the
experimental flag is off by default. Nothing real is started, opened or connected to.

Run: .venv/bin/python tests_computer_panel.py
"""
import ast
import json
import os
import re
import shutil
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
import api_computer  # noqa: E402
import computer_panel as cp  # noqa: E402

passed = failed = 0
TMP = tempfile.mkdtemp(prefix="cp-")


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:400]}")


class FakeHelper:
    def __init__(self, reply=None, silent=0.0):
        self.reply = reply
        self.silent = silent
        self.requests = []
        self.path = os.path.join(tempfile.mkdtemp(prefix="h-", dir=TMP), "h.sock")
        outer = self

        class H(socketserver.StreamRequestHandler):
            def handle(self):
                req = json.loads(self.rfile.readline())
                outer.requests.append(req)
                if outer.silent:
                    time.sleep(outer.silent)
                    return
                body = outer.reply if outer.reply is not None else {"ok": True, "status": "ok", "result": {
                    "version": "0.1.0", "accessibility": True, "screen_recording": False, "stop_key_ok": True}}
                self.wfile.write((json.dumps({"id": req["id"], **body}) + "\n").encode())

        class S(socketserver.ThreadingUnixStreamServer):
            daemon_threads = True

        self.server = S(self.path, H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


APP = Path(TMP) / "ShellBot Computer.app"
APP.mkdir()
NOAPP = Path(TMP) / "missing.app"


def boom(*a, **k):
    raise AssertionError("must not run")


print("the state")
r = cp.snapshot(socket_path="x", app_path=APP, platform="win32", asker=lambda s, t: {"ok": True, "result": {"accessibility": True, "screen_recording": True, "stop_key_ok": True, "version": "1"}})
check("Windows: supported, its own build command and file, the helper's own words", r["supported"] and r["helper"] == "running" and r["stop_key_ok"] is True
      and r["build_cmd"] == cp.WIN_BUILD_CMD and r["app_rel"] == cp.WIN_APP_REL, r)
r = cp.snapshot(socket_path=os.path.join(TMP, "x.sock"), app_path=APP, platform="linux")
check("not macOS: unsupported, nothing asked", r["supported"] is False and r["helper"] == "unsupported" and r["installed"] is False, r)
r = cp.snapshot(socket_path=os.path.join(TMP, "x.sock"), app_path=NOAPP, platform="darwin", asker=boom)
check("not installed: installed false and the helper is not asked at all",
      r["ok"] and r["supported"] and r["installed"] is False and r["helper"] == "not_running" and r["accessibility"] is None, r)
check("the answer carries the developer command and the app's place, for the page to show", r["build_cmd"] == "scripts/build_computer_helper.sh build/computer"
      and r["app_rel"] == "build/computer/ShellBot Computer.app", r)
r = cp.snapshot(socket_path=os.path.join(TMP, "nobody.sock"), app_path=APP, platform="darwin")
check("installed, nobody listens: not_running, permissions unknown (null)", r["installed"] and r["helper"] == "not_running"
      and r["accessibility"] is None and r["screen_recording"] is None, r)
H = FakeHelper()
r = cp.snapshot(socket_path=H.path, app_path=APP, platform="darwin")
check("installed and running: the helper's own answer, permissions as booleans", r["helper"] == "running" and r["accessibility"] is True
      and r["screen_recording"] is False and r["stop_key_ok"] is True and r["version"] == "0.1.0", r)
check("one request, the helper's L0 `status`, no arguments", len(H.requests) == 1 and H.requests[0]["tool"] == "status" and H.requests[0]["args"] == {}, H.requests)
check("the request carries the two visual-effect switches (fx), on when nothing is saved, outside the arguments",
      H.requests[0].get("fx") == {"cursor": True, "screen": True}, H.requests)
H.stop()
H = FakeHelper({"ok": False, "status": "bad_request", "error": "x"})
r = cp.snapshot(socket_path=H.path, app_path=APP, platform="darwin")
check("an error answer is helper 'error', no permission values", r["helper"] == "error" and r["accessibility"] is None, r)
H.stop()
H = FakeHelper({"ok": True, "status": "ok", "result": {"accessibility": "yes", "screen_recording": 1}})
r = cp.snapshot(socket_path=H.path, app_path=APP, platform="darwin")
check("a value that is not a boolean is null, not guessed", r["accessibility"] is None and r["screen_recording"] is None, r)
H.stop()
H = FakeHelper(silent=3)
t0 = time.monotonic()
r = cp.snapshot(socket_path=H.path, app_path=APP, platform="darwin", timeout=0.5)
took = time.monotonic() - t0
check("a helper that never answers: 'error' within the limit (not 2 s later than asked)", r["helper"] == "error" and took < 2.0, (r, took))
H.stop()

def slow(path, timeout):
    time.sleep(1.5)
    return {"id": "x", "ok": True}
t0 = time.monotonic()
r = cp.snapshot(socket_path="x", app_path=APP, platform="darwin", timeout=0.3, asker=slow)
check("the worker thread is joined with the same limit (a stuck asker cannot hang the window)", r["helper"] == "error" and time.monotonic() - t0 < 1.0, r)
r = cp.snapshot(app_path=APP, platform="darwin", asker=boom)
check("the default socket is never used while tests run", r["helper"] == "not_running" and r["installed"] is True, r)

print("it cannot start the helper")
src = (HERE / "computer_panel.py").read_text(encoding="utf-8")
code = "\n".join(re.sub(r"#.*", "", ln) for ln in src.splitlines())
idents = {n.id for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Attribute)} \
    | {a.arg for n in ast.walk(ast.parse(src)) if isinstance(n, ast.arguments) for a in n.args + n.kwonlyargs}
check("no opener, no `open -a`, no Popen in the module", not any("opener" in i.lower() for i in idents) and "Popen" not in idents
      and not re.search(r"\"-a\"|'-a'|shell=True", code), sorted(idents))
real_run, real_popen = subprocess.run, subprocess.Popen
subprocess.run = subprocess.Popen = boom
try:
    H = FakeHelper()
    cp.snapshot(socket_path=H.path, app_path=APP, platform="darwin")
    cp.snapshot(socket_path=os.path.join(TMP, "none.sock"), app_path=APP, platform="darwin")
    cp.snapshot(socket_path=os.path.join(TMP, "none.sock"), app_path=NOAPP, platform="darwin")
    H.stop()
    ok = True
except AssertionError:
    ok = False
finally:
    subprocess.run, subprocess.Popen = real_run, real_popen
check("snapshot starts no process, in any of its branches (subprocess patched to fail)", ok)
check("nothing in it asks macOS for a permission (no prompting accessibility call, no capture call)",
      not re.search(r"AXIsProcessTrusted|CGRequestScreenCapture|CGPreflight|ScreenCaptureAccess", code))

print("the two panes")
calls = []
def fake_run(argv, **kw):
    calls.append((argv, kw))
    return subprocess.CompletedProcess(argv, 0)
a = cp.open_pane("accessibility", run=fake_run, platform="darwin")
b = cp.open_pane("screen_recording", run=fake_run, platform="darwin")
check("accessibility and screen_recording open their panes, by /usr/bin/open and a fixed URL",
      a == b == {"ok": True} and calls[0][0] == ["/usr/bin/open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"]
      and calls[1][0] == ["/usr/bin/open", "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"], calls)
check("no shell, a time limit", all(kw.get("shell") is not True and kw.get("timeout") for _, kw in calls), calls)
n = len(calls)
bad = [cp.open_pane(x, run=fake_run, platform="darwin") for x in ("https://example.com", "x-apple.systempreferences:com.apple.preference.security?Privacy_Camera",
                                                                  "", None, 5, ["accessibility"], "Accessibility", "accessibility ")]
check("any other id (a URL, a pane name, a list) is bad_target and nothing runs", all(x["ok"] is False and x["code"] == "bad_target" for x in bad) and len(calls) == n, bad)
check("off macOS: refused", cp.open_pane("accessibility", run=boom, platform="linux")["code"] == "unsupported")
def failing(argv, **kw):
    raise OSError("x")
check("an opener that fails is an error answer, not an exception", cp.open_pane("accessibility", run=failing, platform="darwin")["code"] == "open_failed")

print("the mixin")
api = api_computer.ComputerApiMixin()
real_snapshot, real_open = cp.snapshot, cp.open_pane
cp.snapshot = lambda: {"ok": True, "helper": "running"}
cp.open_pane = lambda which: {"ok": True, "which": which}
try:
    check("computer_panel_state answers JSON from snapshot()", json.loads(api.computer_panel_state()) == {"ok": True, "helper": "running"}
          and json.loads(api.computer_panel_state(True)) == {"ok": True, "helper": "running"})
    check("computer_panel_open hands the id on and nothing else", json.loads(api.computer_panel_open("accessibility")) == {"ok": True, "which": "accessibility"})
    cp.snapshot = boom
    r = json.loads(api.computer_panel_state())
    check("an exception inside is an error answer, not a raise", r["ok"] is False and r["code"] == "error", r)
finally:
    cp.snapshot, cp.open_pane = real_snapshot, real_open
mix = api_computer.ComputerApiMixin
METHODS = sorted(n for n in vars(mix) if not n.startswith("_") and callable(vars(mix)[n]))
check("the mixin has exactly four public methods: the panel's two and the two permission buttons",
      METHODS == ["computer_panel_open", "computer_panel_state", "computer_permissions_grant", "computer_permissions_relaunch"], METHODS)

print("no way to them from outside the app's own window")
allowed_files = {"api_computer.py", "computer_panel.py", "computer_permissions.py"}
hits = []
for p in sorted(HERE.glob("*.py")):
    if p.name.startswith(("tests_", "test_")) or p.name in allowed_files:
        continue
    text = p.read_text(encoding="utf-8")
    if p.name == "api_voice_mode.py":     # voice mode: the module's import and voice() (stop or state), nothing else of it
        text = text.replace("import computer_panel\n", "").replace("computer_panel.voice", "")
    if any(m in text for m in METHODS) or "computer_panel" in text or "api_computer" in text.replace("ComputerApiMixin", ""):
        hits.append(p.name)
check("no other Python module (sfctl dispatcher, command-file RPC, local HTTP API, Frame Link, A2A, phone and office lists, bridges) "
      "names the panel module or its methods; main.py only imports the mixin", hits == ["main.py"] or not hits, hits)
vm_src = (HERE / "api_voice_mode.py").read_text(encoding="utf-8")
check("voice mode names only computer_panel.voice, and the helper's voice tool only through it",
      "import computer_panel\n" in vm_src and vm_src.replace("computer_panel.voice", "").replace("import computer_panel\n", "").count("computer_panel") == 0
      and '"voice", {' not in vm_src)
sent_voice = []
real_ask = cp.ask
cp.ask = lambda sock, tool, args, timeout=1.0: sent_voice.append((tool, dict(args))) or {"ok": True}
try:
    check("voice(): stop and state go to the helper's voice tool", cp.voice("stop") == {"ok": True} and cp.voice("state") == {"ok": True}
          and sent_voice == [("voice", {"action": "stop"}), ("voice", {"action": "state"})], sent_voice)
    check("voice(): anything else is refused without asking (no start, no extend)",
          all(cp.voice(a) is None for a in ("start", "extend", "grant", "", "STOP")) and len(sent_voice) == 2, sent_voice)
    del sent_voice[:]
    check("voice waiting: only with on true or false, sent as exactly that; the other actions take no on",
          cp.voice("waiting", 0.2, on=True) == {"ok": True} and cp.voice("waiting", 0.2, on=False) == {"ok": True}
          and cp.voice("waiting") is None and cp.voice("waiting", on="yes") is None and cp.voice("stop", on=True) is None
          and sent_voice == [("voice", {"action": "waiting", "on": True}), ("voice", {"action": "waiting", "on": False})], sent_voice)
    del sent_voice[:]
    check("voice switched: the sid, the tab's name and the score, or off; nothing without a sid and a name",
          cp.voice("switched", 0.2, switched={"sid": "s2", "tab": "Research", "score": 0.93}) == {"ok": True}
          and cp.voice("switched", 0.2, on=False) == {"ok": True}
          and cp.voice("switched") is None and cp.voice("switched", switched={"sid": "s2"}) is None
          and cp.voice("switched", on=True) is None
          and sent_voice == [("voice", {"action": "switched", "sid": "s2", "tab": "Research", "score": 0.93}),
                             ("voice", {"action": "switched", "on": False})], sent_voice)
finally:
    cp.ask = real_ask
main_src = (HERE / "main.py").read_text(encoding="utf-8")
check("main.py defines none of the methods and only mixes the class in",
      not any(m in main_src for m in METHODS) and "from api_computer import ComputerApiMixin" in main_src
      and re.search(r"class Api\([^)]*ComputerApiMixin", main_src, re.S))
check("_execute_sfctl has no branch for it", "computer_panel" not in (HERE / "api_remote.py").read_text(encoding="utf-8"))
import link_office  # noqa: E402
check("the office / phone asset allow list has nothing of it", not any("computer" in k for k in link_office.ASSETS))
web_hits = [p.name for p in (HERE / "web").iterdir() if p.suffix in (".js", ".html") and p.name != "computer_use.js"
            and any(m in p.read_text(encoding="utf-8") for m in METHODS)]
check("only web/computer_use.js calls them (not the office page, nothing served to a phone or a paired computer)", not web_hits, web_hits)
js = (HERE / "web" / "computer_use.js").read_text(encoding="utf-8")
check("the page passes only fixed ids to computer_panel_open (data-pane), never a URL", "computer_panel_open(pane.dataset.pane)" in js
      and not re.search(r"computer_panel_open\(['\"]?(https?|x-apple)", js))
check("the page's pane buttons carry exactly the two ids", sorted(set(re.findall(r'data-pane="([a-z_]+)"', js))) == ["accessibility", "screen_recording"])

print("the switch")
tree = ast.parse(main_src)
default = next(n for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "DEFAULT_CONFIG" for t in n.targets))
settings = next(v for k, v in zip(default.value.keys, default.value.values) if isinstance(k, ast.Constant) and k.value == "settings")
flags = {k.value: v.value for k, v in zip(settings.keys, settings.values) if isinstance(k, ast.Constant) and isinstance(v, ast.Constant)}
check("experimental_computer_use is in DEFAULT_CONFIG and off", flags.get("experimental_computer_use") is False, flags.get("experimental_computer_use"))
check("DEFAULT_CONFIG has no computer_use block of its own (off until the person turns it on)", "computer_use" not in flags)
check("computer_panel.py says the switch is a convenience, not a boundary",
      "convenience, not a boundary" in src and "convenience, not a boundary" in js)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
