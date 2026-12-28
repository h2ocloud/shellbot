#!/usr/bin/env python3
"""End to end on a real Windows desktop: the gateway's `win_*` tools, the pipe, the helper, and a window that writes down what
really happened to it. It takes the mouse and the keyboard for about half a minute, so it runs only when asked for:

    python tests_computer_win_live.py --run [--root <the ShellBot folder whose tab this runs in>] [--only window|chrome]

Run it from an AI in a ShellBot tab (the helper takes requests from nowhere else). It builds a test helper that answers its own
approval windows, and only for the test's window; the helper people use is built without that code.
"""
import ctypes
import ctypes.wintypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if sys.platform != "win32" or "--run" not in sys.argv:
    print("  (needs a Windows desktop and --run: skipped)\nALL PASS")
    sys.exit(0)

import computer_upstream_win as win  # noqa: E402

APP = "sbc-test-target.exe"
user32 = ctypes.WinDLL("user32")
root = Path(sys.argv[sys.argv.index("--root") + 1]) if "--root" in sys.argv else ROOT
tmp = Path(tempfile.mkdtemp(prefix="sbc-live-"))
passed = failed = 0


def check(what, ok, more=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("  ok   " if ok else "  FAIL ") + what + ("" if ok else f"   {str(more)[:400]}"))


ps = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / "build_computer_helper.ps1"), "-NoTest", "-Define", "TESTBUILD", "-Out", str(tmp)]
built = subprocess.run(ps, capture_output=True)
assert built.returncode == 0, built.stdout.decode("utf-8", "replace")
csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
subprocess.run([str(csc), "-nologo", "-target:winexe", f"-out:{tmp / APP}", str(ROOT / "windows/test_target/Target.cs")], check=True, capture_output=True)

os.environ["SBC_TEST_ROOT"] = str(root)
log, asked_file = tmp / "log.txt", Path(tempfile.gettempdir()) / "sbc-test-asked.txt"
log.write_text("", encoding="utf-8")
started = []


def opener(app):
    started.append(subprocess.Popen([str(app)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))


up = win.WinUpstream(settings={"enabled": True, "live": True}, socket_path=win.pipe_name(root=root), app_path=tmp / "ShellBotComputer.exe", opener=opener)
target = None
seq = 0


def ask(tool, **args):
    """The helper's own reply; the seq of the newest frame is kept."""
    global seq
    r = up._ask({"id": "t", "tool": {"request": "session_request"}.get(tool, tool), "args": args})
    f = ((r.get("result") or {}).get("frame") or ((r.get("result") or {}).get("action") or {}).get("frame") or {})
    seq = f.get("seq", seq)
    return r


def allowed(r):
    """An action that asked: the test helper says yes; what `wait` then says."""
    while r.get("status") in ("waiting_for_person", "still_waiting"):
        r = ask("wait", approval_id=r["result"]["approval_id"])
    return r


def pointer():
    p = ctypes.wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def happened(text, wait=1.5):
    end = time.time() + wait
    while time.time() < end:
        if text in log.read_text(encoding="utf-8").split("\n"):
            return True
        time.sleep(0.05)
    return False


def center(els, role, title):
    e = next(e for e in els if e["role"] == role and e["title"] == title)
    return e["x"] + e["w"] // 2, e["y"] + e["h"] // 2, e["id"]


def title():
    return str((ask("look")["result"] or {}).get("window_title", ""))


def step(tool, **a):
    return ask(tool, intent="test", **a)


def window_part():
    global target
    s = ask("status")
    check("status: this tab and its AI are recognised", s["ok"] and s["result"]["caller"]["kind"] == "in_tab" and s["result"]["caller"]["verified"], s)
    check("status: the stop key is there", s["result"]["stop_key_ok"], s)
    check("look without a session is refused", ask("look")["status"] == "no_session")
    target = subprocess.Popen([str(tmp / APP), str(log)])
    check("the test window is up", happened("shown", 8))
    r = allowed(ask("request", apps=[APP], live=True, reason="ask each step"))
    check("a live session, asked step by step", r["status"] == "approved" and r["result"]["session"]["live"] and not r["result"]["session"]["free_run"], r)
    r = step("open", app=APP)
    check("open brings the window forward", r["ok"] and r["result"].get("front"), r)
    r = ask("look", ocr=True)
    assert r["ok"], r
    els = r["result"]["elements"]
    names = {(e["role"], e["title"]) for e in els}
    check("look: the picture, the window and its elements", r["ok"] and len(r["result"]["frame"]["jpeg_b64"]) > 5000 and r["result"]["window_title"] == "SBC test window"
          and {("Button", "Next"), ("Edit", "Notes"), ("CheckBox", "Remember"), ("ListItem", "Row 1")} <= names, sorted(names))
    check("look: the text in the picture is read", {"Next", "Delete", "Send"} <= {o["text"] for o in r["result"]["ocr"]}, [o["text"] for o in r["result"]["ocr"]][:40])
    x, y, i = center(els, "Button", "Next")
    r = step("click", x=x, y=y, seq=seq)
    check("click", r["ok"] and r["result"]["hit"]["title"] == "Next" and happened("click Next"), r)
    check("the click's result carries the next frame", r["ok"] and "frame" in r["result"], r["status"])
    check("an old seq is refused", step("click", x=x, y=y, seq=seq - 1)["status"] == "stale_frame")
    ex, ey, ei = center(els, "Edit", "Notes")
    r = step("click", x=ex, y=ey, seq=seq)
    r = step("type", text="Hello 你好 123")
    check("type: any script, whatever the input method", r["ok"] and r["result"].get("typed") == "in_field" and happened("text Hello 你好 123"), (r.get("status"), log.read_text(encoding="utf-8")[-300:]))
    r = step("key", keys="ctrl+a")
    check("key", r["ok"] and happened("key ctrl+A"), r)
    r = ask("look")
    els = r["result"]["elements"]
    r = step("set_text", element=center(els, "Edit", "Notes")[2], seq=seq, text="set by id")
    check("set_text", r["ok"] and r["result"].get("typed") == "in_field" and happened("text set by id"), r)
    r = step("press", element=center(els, "CheckBox", "Remember")[2], seq=seq)
    check("press by id, no pointer", r["ok"] and happened("check True"), r)
    lx, ly, _ = center(els, "ListItem", "Row 3")
    r = step("scroll", x=lx, y=ly, seq=seq, dy=6)
    check("scroll down", r["ok"] and any(line.startswith("wheel -") for line in log.read_text(encoding="utf-8").split("\n")), r)
    f = r["result"]["frame"]
    k = f["width"] / r["result"]["screen"].get("width", 1920)
    bx = center(els, "Button", "Next")
    px, py = bx[0] + int((320 + 130 - 80) * k), bx[1] + int((170 + 60 - 40) * k)
    r = step("drag", x=px, y=py, x2=px + 60, y2=py + 40, seq=seq)
    text = log.read_text(encoding="utf-8")
    check("drag", r["ok"] and "down Left" in text and any(line.startswith("up ") and int(line.split()[1]) > 40 for line in text.split("\n")), (r.get("status"), text[-200:]))
    r = ask("look")
    els = r["result"]["elements"]
    x, y, i = center(els, "Button", "Delete")
    r = step("click", x=x, y=y, seq=seq)
    check("an important button waits for the person", r["status"] == "waiting_for_person" and "Delete" in asked_file.read_text(encoding="utf-8"), r)
    r = allowed(r)
    check("allowed, the helper does it once", r["status"] == "approved" and r["result"]["action"]["done"] and happened("click Delete")
          and log.read_text(encoding="utf-8").count("click Delete") == 1, r)
    r = ask("look")
    px, py, _ = center(r["result"]["elements"], "Edit", "Password")
    step("click", x=px, y=py, seq=seq)
    r = step("type", text="hunter2")
    check("a password field asks", r["status"] == "waiting_for_person", r)
    r = allowed(r)
    check("and its text is never said back", r["status"] == "approved" and happened("password 7") and "hunter2" not in json.dumps(r), r)
    r = ask("look")
    check("a password's value is not listed", all(e["value"] == "" for e in r["result"]["elements"] if e["title"] == "Password"), r["status"])
    r = ask("watch", timeout=1)
    check("watch: nothing changed", r["status"] == "unchanged", r["status"])
    r = step("open", app="regedit.exe")
    check("a blocked app is refused", r["status"] == "blocked_app", r)
    text = up.call("look", {})
    check("the gateway's own answer: a picture and the words", [c["type"] for c in text["content"]] == ["image", "text"] and "win_click" in text["content"][1]["text"] and "mac_" not in text["content"][1]["text"], text["content"][1]["text"][:300])
    check("stop ends it", ask("stop")["status"] == "stopped" and ask("look")["status"] == "no_session")
    r = allowed(ask("request", apps=[APP], live=True, reason="free"))
    check("a session without questions", r["result"]["session"]["free_run"], r)
    r = ask("look")
    r = step("click", x=center(r["result"]["elements"], "Button", "Send")[0], y=center(r["result"]["elements"], "Button", "Send")[1], seq=seq)
    check("Send still asks", r["status"] == "waiting_for_person", r)
    allowed(r)
    r = step("key", keys="win+r")
    check("a Windows key still asks", r["status"] == "waiting_for_person", r)
    ask("stop")
    r = allowed(ask("request", apps=[APP], live=True, background=True, reason="behind"))
    check("a background session", r["status"] == "approved" and r["result"]["session"].get("background"), r)
    check("background: an app the person has in front ends the session, as on a Mac", ask("look", app=APP)["status"] == "background_target_front" and ask("look", app=APP)["status"] == "no_session")
    shutil.copy(tmp / APP, tmp / "sbc-front.exe")                # another window in front
    other = subprocess.Popen([str(tmp / "sbc-front.exe"), str(tmp / "other.txt")])
    started.append(other)
    time.sleep(1.2)
    allowed(ask("request", apps=[APP], live=True, background=True, reason="behind"))
    before, front = pointer(), user32.GetForegroundWindow()
    r = ask("look", app=APP)
    assert r["ok"], r
    els = r["result"].get("elements", []) if r["ok"] else []
    check("background: the app's own window as a list, no picture", r["ok"] and any(e["title"] == "Next" for e in els) and not r["result"].get("frame", {}).get("jpeg_b64"), r)
    fronts = []

    def behind(tool, role, title, **more):
        """A step by id on a fresh look; whether anything else ever came to the front meanwhile."""
        got = ask("look", app=APP)
        assert got["ok"], got
        element = next(e["id"] for e in got["result"]["elements"] if e["role"] == role and title in (e["title"], ""))
        now = got["result"].get("seq", got["result"].get("frame", {}).get("seq", seq))
        over = threading.Event()

        def look_out():
            while not over.is_set():
                fronts.append(user32.GetForegroundWindow())
                time.sleep(0.005)
        t = threading.Thread(target=look_out)
        t.start()
        got = step(tool, element=element, seq=now, **more)
        time.sleep(0.4)
        over.set()
        t.join()
        return got

    n = log.read_text(encoding="utf-8").count("click Next")
    r = behind("press", "Button", "Next")
    check("background: a button is pressed once", r["ok"] and log.read_text(encoding="utf-8").count("click Next") == n + 1, r)
    r = behind("press", "CheckBox", "Remember")
    check("background: a check box is switched", r["ok"] and happened("check False"), r)
    r = behind("set_text", "Edit", "Notes", text="behind 背景")
    check("background: a field is set", r["ok"] and happened("text behind 背景"), r)
    check("background: the front window stayed in front all the time, the pointer where it was", set(fronts) <= {front, 0, None} and pointer() == before, (set(fronts), front, pointer(), before))
    fronts.clear()
    r = behind("press", "ListItem", "")                      # Windows itself brings this window forward: it goes back at once
    away = sum(f != front for f in fronts) / max(1, len(fronts))
    check("background: a window Windows brings forward goes back behind", r["ok"] and user32.GetForegroundWindow() == front and away < 0.5, (r, away))
    seq_now = seq
    check("background: no pointer and no keys", step("click", x=1, y=1, seq=seq_now)["status"] == "background_only" and step("key", keys="a")["status"] == "background_only")
    ask("stop")
    other.terminate()
    r = allowed(ask("request", apps=[APP], live=True, reason="free"))
    r = ask("ask_human", reason="test")
    hand = (r.get("result") or {}).get("handoff_id")
    check("ask_human opens a hand-over", r["status"] == "waiting_for_person" and hand, r)
    check("while it is open the session is frozen", ask("look")["status"] == "frozen" and step("key", keys="a")["status"] in ("frozen", "handoff_open"))
    for vk, flag in ((0x11, 0), (0x12, 0), (0x1B, 0), (0x1B, 2), (0x12, 2), (0x11, 2)):
        user32.keybd_event(vk, user32.MapVirtualKeyW(vk, 0), flag, 0)
        time.sleep(0.03)                                         # as a hand does it
    time.sleep(0.5)
    r = ask("wait", handoff_id=hand, timeout=1)
    check("the stop key ends the session and the hand-over, and it does not count as handed back", ask("look")["status"] == "no_session" and r["status"] in ("denied", "expired"), r)
    target.terminate()
    target = None


def chrome_part():
    global target
    chrome = next((x for x in (Path(os.environ.get(v, "")) / "Google/Chrome/Application/chrome.exe" for v in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData")) if x.exists()), None)
    if chrome:                                                   # its own empty profile, never the person's
        page = tmp / "page.html"
        page.write_text("<meta charset=utf-8><title>SBC page</title><input id=a aria-label=Notes style='width:500px;font-size:24px'>"
                        "<button onclick=\"document.title='SBC pressed'\">Next step</button><button onclick=\"document.title='SBC sent'\">Send</button>"
                        "<a href='#x'>Read more</a><script>a.oninput=()=>{document.title='SBC '+a.value}</script>", encoding="utf-8")
        target = subprocess.Popen([str(chrome), f"--user-data-dir={tmp / 'profile'}", "--no-first-run", "--no-default-browser-check", "--window-size=900,600",
                                   "--window-position=200,150", page.as_uri()])
        r = allowed(ask("request", apps=["chrome.exe"], live=True, reason="free"))
        check("Chrome: a session", r["status"] == "approved", r)
        end = time.time() + 12
        while time.time() < end:
            r = ask("look")
            if r["ok"] and str(r["result"].get("window_title", "")).startswith("SBC page") and any(e["title"] == "Next step" for e in r["result"]["elements"]):
                break
            time.sleep(0.4)
        assert r["ok"], r
        els = r["result"]["elements"]
        names = {(e["role"], e["title"]) for e in els}
        check("Chrome: the page's own buttons, field and link are read", {("Button", "Next step"), ("Button", "Send"), ("Edit", "Notes"), ("Hyperlink", "Read more")} <= names, sorted(names)[:60])
        x, y, _ = center(els, "Edit", "Notes")
        r = step("click", x=x, y=y, seq=seq, elements=True)
        check("Chrome: a click in a field", r["ok"], r.get("status"))
        r = step("type", text="Hello 你好 123", elements=True)
        check("Chrome: type", r["ok"] and title().startswith("SBC Hello 你好 123"), (r["status"], r.get("result") and r["result"].get("reasons"), title()))
        r = step("click", x=center(els, "Button", "Next step")[0], y=center(els, "Button", "Next step")[1], seq=seq)
        check("Chrome: an ordinary button is pressed without a question", r["ok"] and title().startswith("SBC pressed"), (r["status"], r.get("result") and r["result"].get("reasons"), title()))
        r = step("click", x=center(els, "Button", "Send")[0], y=center(els, "Button", "Send")[1], seq=seq)
        check("Chrome: Send on a page asks", r["status"] == "waiting_for_person", r.get("status"))
        ask("stop")
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(target.pid)], capture_output=True)
        target.wait(5)
        target = None


try:
    for part in (window_part, chrome_part):
        if "--only" not in sys.argv or part.__name__ == sys.argv[sys.argv.index("--only") + 1] + "_part":
            part()
finally:
    if target:
        target.terminate()
    for p in started:
        p.terminate()
        p.wait(5)
    asked_file.unlink(missing_ok=True)
    if failed == 0:
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        print("  left for a look:", tmp)
print(f"Results: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else "FAILED")
sys.exit(1 if failed else 0)
