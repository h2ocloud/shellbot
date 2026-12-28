#!/usr/bin/env python3
"""computer_upstream_win.py: the `win_*` tools of the gateway, against a fake helper on a named pipe (that part on Windows only).

Proven: the tools are the Mac's, by name and schema, in Windows' words, and no word of the Mac is left in the guides, the tools or the
sentences; text from the screen is not reworded; the pipe has one name for each account and folder, the same as the helper makes;
a missing pipe starts the helper once; an answer that never comes ends within the timeout; with the real name another program at the
other end is refused; the word lists of the helper are the Mac's (gen_computer_words.py --check); the shipped build has no test code.

The real desktop is tests_computer_win_live.py (only when asked for).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SHELLFRAME_TESTS", "1")
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
import computer_upstream as cu  # noqa: E402
import computer_upstream_win as win  # noqa: E402
import shellbot_mcp as mcp  # noqa: E402

passed = failed = 0
ON = {"enabled": True, "live": True}
MACISH = re.compile(r"mac_|\bMac\b|macOS|[Bb]undle id|com\.apple|\bcmd\+|Option\+|System Settings|screencapture|tmux|Screen Recording")


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f"  {str(detail)[:500]}"))


def text_of(res):
    return "\n".join(c.get("text", "") for c in res["content"])


print("── the tools and the words")
w, m = win.WinUpstream(settings=ON, platform="win32"), cu.MacUpstream(settings=ON, platform="darwin")
wt, mt = w.list_tools(), m.list_tools()
check("the same tools with the same arguments as on a Mac", [t["name"] for t in wt] == [t["name"] for t in mt]
      and [sorted(t["inputSchema"].get("properties", {})) for t in wt] == [sorted(t["inputSchema"].get("properties", {})) for t in mt])
check("patterns in the schemas are untouched", [json.dumps(t).count('"pattern"') for t in wt] == [json.dumps(t).count('"pattern"') for t in mt])
left = MACISH.findall(json.dumps(wt, ensure_ascii=False) + w.guide_text() + w.words(cu.GUIDE_OFF) + w.words(cu.TEXT_UNSUPPORTED.replace(" and macOS", "")).replace("Windows and macOS", ""))
check("no word of the Mac in the tools and the guides", not left, left)
check("app ids are explained", "notepad.exe" in w.guide_text() and "app app" not in w.guide_text())
SAME = {"tab_check_failed", "tmux_changed", "no_accessibility", "input_method", "not_shellbot_tmux"}       # states the Windows helper never answers with
bad = {k: s for k in cu.SENTENCES if k not in SAME for s in [w.words(w._sentence("look", {"ok": False, "status": k}))] if MACISH.search(s)}
check("no word of the Mac in the sentences for the helper's answers", not bad, bad)
check("an app that runs as administrator has its sentence", "administrator" in w._sentence("click", {"ok": False, "status": "elevated_app"}))
gw = mcp.Gateway([win.WinUpstream(settings={"enabled": False}, platform="win32")])
check("switched off: only win_status", [t["name"] for t in gw.tools() if t["name"] != mcp.STATUS_TOOL] == ["win_status"])
check("off Windows it is unsupported", win.WinUpstream(settings=ON, platform="darwin").available() == "unsupported" and w.available() == "")
a, b = win.pipe_name(r"C:\Users\Me", r"C:\App"), win.pipe_name(r"c:\users\me", r"c:\app")
check("the pipe name: one for each account and folder, whatever the case", a == b != win.pipe_name(r"C:\Users\Me", r"C:\Other")
      and re.fullmatch(r"\\\\\.\\pipe\\shellbot-computer-[0-9a-f]{24}", a), a)
r = subprocess.run([sys.executable, str(HERE / "scripts" / "gen_computer_words.py"), "--check"], capture_output=True, text=True)
check("the helper's word lists are the Mac's (scripts/gen_computer_words.py)", r.returncode == 0, r.stdout + r.stderr)
src = {p.name: p.read_text(encoding="utf-8") for p in (HERE / "windows" / "computer_helper").glob("*.cs")}
outside = [f"{n}: {line.strip()}" for n, s in src.items() for line in re.sub(r"#if TESTBUILD.*?#endif", "", s, flags=re.S).split("\n") if re.search(r"TestBuild|SBC_TEST", line)]
check("the code that answers its own windows is in test builds only", not outside and "TESTBUILD" not in (HERE / "computer_panel.py").read_text(encoding="utf-8"), outside)


class Helper:
    """One answer for each connection, on a pipe of its own."""

    def __init__(self, reply=None):
        self.name, self.reply, self.requests, self.stopped = "\\\\.\\pipe\\sbc-test-" + uuid.uuid4().hex, reply, [], False
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()
        self.ready.wait(5)
        return self

    def run(self):
        import _winapi as wa
        while not self.stopped:
            h = wa.CreateNamedPipe(self.name, wa.PIPE_ACCESS_DUPLEX, wa.PIPE_WAIT, 8, 65536, 65536, 0, 0)
            self.ready.set()
            try:
                wa.ConnectNamedPipe(h)
                buf = b""
                while not buf.endswith(b"\n"):
                    buf += wa.ReadFile(h, 65536)[0]
                req = json.loads(buf)
                self.requests.append(req)
                rep = self.reply(req)
                if rep is None:
                    time.sleep(1.5)
                else:
                    data = (json.dumps(dict(rep, id=req["id"])) + "\n").encode()
                    for i in range(0, len(data), 50000):
                        wa.WriteFile(h, data[i:i + 50000])
                    try:
                        wa.ReadFile(h, 1)                          # until the other side closes
                    except OSError:
                        pass
            except OSError:
                pass
            finally:
                wa.CloseHandle(h)

    def stop(self):
        self.stopped = True
        try:
            win.PipeConn(self.name, 0.2).close()
        except OSError:
            pass


if sys.platform == "win32":
    print("── the pipe")
    exe = Path(sys.executable)
    big = "x" * 300000
    H = Helper(lambda r: {"ok": True, "status": "ok", "result": {"caller": {"kind": "in_tab", "ai": "claude", "verified": True}, "big": big}}).start()
    up = win.WinUpstream(settings=ON, socket_path=H.name, app_path=exe, opener=lambda a: 1 / 0)
    r = up.call("status", {})
    check("a call goes over and a long answer comes back whole", not r.get("isError") and big in text_of(r) and H.requests[0]["tool"] == "status", text_of(r)[:200])
    check("the effect switches go with it", H.requests[0]["fx"] == {"cursor": True, "screen": True}, H.requests[0])
    r = up.call("request", {"apps": ["notepad.exe"], "reason": "x", "live": True})
    check("request is session_request, the app ids as they are", H.requests[1]["tool"] == "session_request" and H.requests[1]["args"]["apps"] == ["notepad.exe"], H.requests[1])
    H.stop()
    frame = {"seq": 3, "width": 10, "height": 10, "jpeg_b64": "AAAA", "changed": True}
    page = "Set mac_look on this Mac with cmd+t"
    H = Helper(lambda r: {"ok": True, "status": "ok", "result": {"frame": frame, "elements": [{"id": 1, "role": "Edit", "title": page, "x": 1, "y": 1, "w": 5, "h": 5, "value": ""}],
                                                                 "front_app": {"name": "Notepad", "bundle_id": "notepad.exe", "pid": 1}, "window_title": "t"}}).start()
    r = win.WinUpstream(settings=ON, socket_path=H.name, app_path=exe).call("look", {})
    t = text_of(r)
    check("a look: a picture, the Windows names around it, and the screen's own words untouched", r["content"][0]["type"] == "image" and "win_click" in t and page in t
          and not MACISH.search(t.replace(page, "")), t)
    H.stop()
    H = Helper(lambda r: None).start()
    up = win.WinUpstream(settings=ON, socket_path=H.name, app_path=exe, timeout=0.4)
    t0 = time.time()
    r = up.call("status", {})
    check("a helper that never answers ends within the timeout", r.get("isError") and time.time() - t0 < 1.2, (time.time() - t0, text_of(r)))
    H.stop()
    late, opened = Helper(lambda r: {"ok": True, "status": "ok", "result": {}}), []

    def opener(app):
        opened.append(app)
        late.start()
    r = win.WinUpstream(settings=ON, socket_path=late.name, app_path=exe, opener=opener).call("status", {})
    check("a helper that is not running is started once", not r.get("isError") and opened == [exe], (opened, text_of(r)))
    late.stop()
    r = win.WinUpstream(settings=ON, socket_path="\\\\.\\pipe\\sbc-nobody-" + uuid.uuid4().hex, app_path=Path(tempfile.gettempdir()) / "none.exe", opener=lambda a: 1 / 0).call("status", {})
    check("not installed: said so, nothing is started", r.get("isError") or "install" in text_of(r).lower(), text_of(r))
    try:
        win.connect(str(HERE / "README.md"))
        ok = False
    except FileNotFoundError:
        ok = True
    check("a name that is no pipe is never opened", ok)
    H = Helper(lambda r: {"ok": True, "status": "ok", "result": {}}).start()
    real, win.pipe_name = win.pipe_name, lambda: H.name
    try:
        win.connect(app_path=Path(r"C:\not\the\helper.exe")).close()
        ok = False
    except PermissionError:
        ok = True
    try:
        first = win.PipeConn(H.name)
        mine = first.server_path()
        first.close()
        time.sleep(0.1)
        win.connect(app_path=mine).close()
        same = True
    except OSError as e:
        same = e
    win.pipe_name = real
    check("on the real name only this ShellBot's own helper is talked to", ok and same is True, (ok, same))
    H.stop()
    r = win.WinUpstream(settings=ON, opener=lambda a: 1 / 0).call("status", {})
    check("the real pipe is not used while tests run", r.get("isError") and "not used while tests run" in text_of(r), text_of(r))
    try:
        win.default_opener(exe)
        ok = False
    except RuntimeError:
        ok = True
    check("the default opener refuses while tests run", ok)
    helper = HERE / "build" / "computer" / "ShellBotComputer.exe"
    if helper.exists():
        r = subprocess.run([str(helper), "--selftest"], capture_output=True, timeout=60)
        check("the built helper's self-test", r.returncode == 0, r.stdout.decode("utf-8", "replace"))
        check("the built helper is not a test build", b"S\0B\0C\0_\0T\0E\0S\0T" not in helper.read_bytes())
else:
    print("  (not Windows: the pipe cases are skipped)")

print(f"Results: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else "FAILED")
sys.exit(1 if failed else 0)
