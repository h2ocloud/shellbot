#!/usr/bin/env python3
"""The desktop microphone shows the words while it records, and the person sends them (or not) after looking.

Asked for on 12/17: "while recording, show the text as it is worked out, so I can decide whether to send it".
Python side (stand-ins for ffmpeg and whisper, no audio):
  - it records raw PCM; stopping turns it into a .wav and removes the .pcm
  - mic_partial: only while recording; under a second gives no text yet; the local engine only (a remote provider is
    never asked); one at a time (a second call gets the last text at once); a long recording uses its last two minutes
  - mic_send_text: nothing for empty text or an unknown tab; otherwise into the tab like the microphone did before
Page side (web/index.html in Chromium, terminal view, demo data):
  - while recording a box shows the words so far
  - stopping asks for the words without a tab (nothing typed into it) and opens the review box with them
  - Esc closes it and sends nothing; Enter sends them (edited) to the tab that was active; an Enter that picks a
    Zhuyin/IME candidate does not send; the Send button does
  - the chat view shows the words so far on its note line
Screenshots: qa-shots/mic-live.png, qa-shots/mic-review.png. Needs playwright for the page part (SKIP without it).
Run: .venv/bin/python tests_mic_review.py
"""
import json
import os
import pathlib
import struct
import sys
import tempfile
import threading
import types
from unittest.mock import MagicMock, patch

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.modules.setdefault("webview", MagicMock())
sys.modules["bridge_telegram"] = MagicMock()
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:300]}")


import main  # noqa: E402
from main import Api  # noqa: E402

print("── Python side")
api = Api()
tmp = pathlib.Path(tempfile.mkdtemp(prefix="sf-micrev-"))
pcm = tmp / "sf_mic_1700000000.pcm"
running = types.SimpleNamespace(poll=lambda: None)

check("not recording: no words", json.loads(api.mic_partial()) == {"ok": False, "reason": "not_recording"})

seen = {}


def fake_local(shim, path):
    data = pathlib.Path(path).read_bytes()
    seen["path"], seen["size"], seen["head"] = path, len(data), data[:44]
    return "今天下午"


tb = types.SimpleNamespace(_stt_local_binary=lambda: "/fake/whisper-cli", _stt_local_model_path=lambda: "/fake/m.bin",
                           _transcribe_local=fake_local, _transcribe_remote=MagicMock(return_value="REMOTE"),
                           _transcribe_voice=MagicMock(return_value="REMOTE"))
with patch.object(main, "TelegramBridge", tb):
    api._mic_proc, api._mic_path = running, str(pcm)
    pcm.write_bytes(b"\1\0" * 8000)                       # half a second
    check("under a second: no words yet", json.loads(api.mic_partial()) == {"ok": True, "text": ""})
    pcm.write_bytes(b"\1\0" * 48000)                      # three seconds
    r = json.loads(api.mic_partial())
    check("the words so far, from the local engine", r == {"ok": True, "text": "今天下午"}, r)
    check("…never a remote provider", not tb._transcribe_remote.called and not tb._transcribe_voice.called)
    head = seen.get("head", b"")
    ok_head = (head[:4] == b"RIFF" and head[8:16] == b"WAVEfmt " and struct.unpack("<HHII", head[20:32]) == (1, 1, 16000, 32000)
               and head[36:40] == b"data" and struct.unpack("<I", head[40:44])[0] == 96000 and seen["size"] == 96044)
    check("…on a 16 kHz mono .wav of what was recorded so far", ok_head, (head, seen.get("size")))
    check("…and that copy is removed", not pathlib.Path(seen["path"]).exists())
    pcm.write_bytes(b"\1\0" * (16000 * 150))              # 150 s
    r = json.loads(api.mic_partial())
    check("a long recording: its last two minutes, marked as cut", r["text"].startswith("…") and seen["size"] == 44 + 120 * 32000, (r, seen.get("size")))
    lock = api._mic_partial_lock
    lock.acquire()
    r = json.loads(api.mic_partial())
    lock.release()
    check("one at a time: a second call gets the last words at once", r.get("busy") is True and r.get("text") == "…今天下午", r)
    tb._stt_local_binary = lambda: ""
    check("no local engine: says so (no captions, nothing sent anywhere)", json.loads(api.mic_partial()) == {"ok": False, "reason": "no_local"})

api._mic_proc = None
pcm.write_bytes(b"\1\0" * 32000)
api._mic_path = str(pcm)
got = {}
with patch.object(Api, "_mic_transcribe_inject", lambda self, path, sid: (got.update(path=path, data=pathlib.Path(path).read_bytes()),
                                                                          json.dumps({"ok": True, "text": "x"}))[1]):
    api.mic_record_stop("")
check("stopping turns the PCM into a .wav and removes the .pcm",
      got.get("path", "").endswith(".wav") and got["data"][:4] == b"RIFF" and len(got["data"]) == 44 + 64000 and not pcm.exists(), got.get("path"))

api.sessions = {"s501": types.SimpleNamespace(cmd="claude")}
sent = []
with patch.object(Api, "_mic_inject_text", lambda self, sid, text: (sent.append((sid, text)), json.dumps({"ok": True, "injected": True}))[1]):
    check("empty words: nothing", json.loads(api.mic_send_text("s501", "  ")) == {"ok": False, "reason": "empty"} and not sent)
    check("an unknown tab: nothing", json.loads(api.mic_send_text("s999", "hi")) == {"ok": False, "reason": "no_session"} and not sent)
    r = json.loads(api.mic_send_text("s501", " 明天開會 "))
    check("otherwise into the tab, trimmed", r.get("ok") and sent == [("s501", "明天開會")], sent)
for p in tmp.iterdir():
    p.unlink()
tmp.rmdir()

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP  page part (no playwright)")
    print(f"Results: {passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)

SESSIONS = [{"sid": "s501", "cmd": "claude", "alive": True, "label": "示範分頁", "bridge_enabled": True}]
HEARD = "明天早上十點開會"


def stub(ui_style):
    cfg = {"settings": {"language": "zh-TW", "sidebar_open": False, "ui_style": ui_style},
           "presets": [{"name": "Claude", "cmd": "claude", "icon": "C"}], "agent_roster": {}}
    view = {"success": True, "readable": True, "provider": "claude", "activity": "done", "decision": None, "rev": "r1",
            "turns": [{"kind": "user_msg", "ts": 1794190841, "text": "你好"}]}
    return """
window.__calls = [];
window.__cfg = %s; window.__sessions = %s; window.__view = %s;
const R = v => Promise.resolve(typeof v === 'string' ? v : JSON.stringify(v));
window.pywebview = { api: new Proxy({}, { get: (t, prop) => {
  if (prop === 'then') return undefined;
  return (...args) => {
    window.__calls.push([prop, args]);
    switch (prop) {
      case 'get_config': return R(window.__cfg);
      case 'list_sessions': return R(window.__sessions);
      case 'get_active_tab': return R({sid: 's501'});
      case 'read_output': case 'plugin_sidebar_badges': return R('');
      case 'chat_view': return R(window.__view);
      case 'mic_record_start': return R({ok: true});
      case 'mic_partial': return R({ok: true, text: '明天早上'});
      case 'mic_record_stop': return R(args[1] ? {ok: true, cancelled: true} : {ok: true, text: %s, injected: false});
      case 'mic_send_text': return R({ok: true, injected: true});
      default: return R('{}');
    }
  };
}})};
""" % (json.dumps(cfg, ensure_ascii=False), json.dumps(SESSIONS, ensure_ascii=False), json.dumps(view, ensure_ascii=False),
       json.dumps(HEARD, ensure_ascii=False))


CALLS = "name => window.__calls.filter(c => c[0] === name).map(c => c[1])"


def shown(page, sel):
    return page.evaluate(f"getComputedStyle(document.querySelector('{sel}')).display") != "none"


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    print("── page: terminal view")
    page = browser.new_page(viewport={"width": 1100, "height": 700})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(stub("terminal"))
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function("getComputedStyle(document.getElementById('mic-fab')).display !== 'none'", timeout=15000)
    page.wait_for_timeout(800)
    page.evaluate("window.activeId = 's501'")
    page.click("#btn-mic")
    page.wait_for_timeout(1800)
    check("while recording, a box shows the words so far", shown(page, "#mic-live") and page.inner_text("#mic-live") == "明天早上",
          page.inner_text("#mic-live"))
    page.screenshot(path=str(HERE / "qa-shots" / "mic-live.png"))
    page.click("#btn-mic")
    page.wait_for_timeout(500)
    stops = page.evaluate(CALLS, "mic_record_stop")
    check("stopping asks for the words without a tab (nothing typed into it)", stops and stops[-1][0] == "", stops)
    check("…the live box goes, the review box opens with the words", not shown(page, "#mic-live") and shown(page, "#mic-review")
          and page.input_value("#mic-review-text") == HEARD, page.input_value("#mic-review-text"))
    check("…with the cursor in it", page.evaluate("document.activeElement && document.activeElement.id") == "mic-review-text")
    page.screenshot(path=str(HERE / "qa-shots" / "mic-review.png"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    check("Esc closes it and sends nothing", not shown(page, "#mic-review") and not page.evaluate(CALLS, "mic_send_text"))

    page.click("#btn-mic")
    page.wait_for_timeout(300)
    page.click("#btn-mic")
    page.wait_for_timeout(500)
    page.evaluate("""() => { const t = document.getElementById('mic-review-text');
      t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', isComposing: true, bubbles: true, cancelable: true})); }""")
    page.wait_for_timeout(200)
    check("an Enter that picks a Zhuyin/IME candidate does not send", shown(page, "#mic-review") and not page.evaluate(CALLS, "mic_send_text"))
    page.focus("#mic-review-text")
    page.keyboard.press("End")
    page.keyboard.type("，帶筆電")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    sent = page.evaluate(CALLS, "mic_send_text")
    check("Enter sends the edited words to the tab that was active", sent == [["s501", HEARD + "，帶筆電"]] and not shown(page, "#mic-review"), sent)

    page.click("#btn-mic")
    page.wait_for_timeout(300)
    page.click("#btn-mic")
    page.wait_for_timeout(500)
    page.click("#btn-mic-send")
    page.wait_for_timeout(300)
    check("the Send button sends too", len(page.evaluate(CALLS, "mic_send_text")) == 2)
    check("no page errors (terminal view)", not errors, errors)
    page.close()

    print("── page: chat view")
    page = browser.new_page(viewport={"width": 1100, "height": 700})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(stub("chat"))
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function("(() => { const l = document.getElementById('chat-layer'); return l && !l.hidden; })()", timeout=15000)
    page.wait_for_timeout(800)
    page.click("#chat-mic")
    page.wait_for_timeout(1800)
    check("the note line shows the words so far", "明天早上" in page.inner_text("#chat-note"), page.inner_text("#chat-note"))
    page.click("#chat-mic")
    page.wait_for_timeout(500)
    check("…and they land in the box at the end", page.input_value("#chat-input") == HEARD, page.input_value("#chat-input"))
    check("no page errors (chat view)", not errors, errors)
    page.close()
    browser.close()

print(f"Results: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
