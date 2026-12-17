#!/usr/bin/env python3
"""The voice hotkey (Ctrl+Option+V) shows the words so far while it records, and a review box after the second press.

The app drives the page through two hooks (evaluate_js): window.__sfVoiceLive(on) and window.__sfVoiceReview(text, sid, label).
Page side (web/index.html in Chromium, demo data, `window.pywebview.api` stubbed), terminal view AND chat view:
  - __sfVoiceLive(true) shows the words from mic_partial in the live box, __sfVoiceLive(false) puts it away
  - __sfVoiceReview opens the box with the words, the cursor in it, and a title that names the tab
  - Enter sends [sid, edited words] with voice_control_send and NOT mic_send_text; the Send button too
  - Esc and the Cancel button send nothing; an Enter that picks a Zhuyin/IME candidate does not send
  - the boxes are really on top (not under the chat layer) in the chat view
  - the microphone button still sends with mic_send_text
Screenshots: qa-shots/voice-live-terminal.png, voice-review-terminal.png, voice-live-chat.png, voice-review-chat.png.
Needs playwright (SKIP without it). Run: SHELLFRAME_TESTS=1 .venv/bin/python tests_voice_review.py
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:300]}")


try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP  (no playwright)")
    sys.exit(0)

SESSIONS = [{"sid": "s501", "cmd": "claude", "alive": True, "label": "Demo tab", "bridge_enabled": True}]
HEARD = "open the notepad please"


def stub(ui_style):
    cfg = {"settings": {"language": "en", "sidebar_open": False, "ui_style": ui_style},
           "presets": [{"name": "Claude", "cmd": "claude", "icon": "C"}], "agent_roster": {}}
    view = {"success": True, "readable": True, "provider": "claude", "activity": "done", "decision": None, "rev": "r1",
            "turns": [{"kind": "user_msg", "ts": 1794190841, "text": "hello"}]}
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
      case 'mic_partial': return R({ok: true, text: 'open the note'});
      case 'mic_record_stop': return R(args[1] ? {ok: true, cancelled: true} : {ok: true, text: %s, injected: false});
      case 'mic_send_text': return R({ok: true, injected: true});
      case 'voice_control_send': return R({ok: true, injected: true});
      default: return R('{}');
    }
  };
}})};
""" % (json.dumps(cfg), json.dumps(SESSIONS), json.dumps(view), json.dumps(HEARD))


CALLS = "name => window.__calls.filter(c => c[0] === name).map(c => c[1])"


def shown(page, sel):
    return page.evaluate(f"getComputedStyle(document.querySelector('{sel}')).display") != "none"


def on_top(page, sel):
    """The element at the middle of the box is the box (or something in it), so nothing covers it."""
    return page.evaluate("""sel => { const b = document.querySelector(sel).getBoundingClientRect();
      const e = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
      return !!e && document.querySelector(sel).contains(e); }""", sel)


def ime_enter(page):
    page.evaluate("""() => { const t = document.getElementById('mic-review-text');
      t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', isComposing: true, bubbles: true, cancelable: true})); }""")


def open_page(browser, style, wait):
    page = browser.new_page(viewport={"width": 1100, "height": 700})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(stub(style))
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function(wait, timeout=15000)
    page.wait_for_timeout(800)
    page.evaluate("window.activeId = 's501'")
    return page, errors


def scenario(page, view, shot):
    live = "window.__sfVoiceLive(true)"
    page.evaluate(live)
    page.wait_for_timeout(300)
    check(f"{view}: __sfVoiceLive(true) opens the live box right away", shown(page, "#mic-live"), page.inner_text("#mic-live"))
    page.wait_for_timeout(1800)
    check(f"{view}: it shows the words so far from mic_partial", page.inner_text("#mic-live") == "open the note", page.inner_text("#mic-live"))
    check(f"{view}: the live box is on top", on_top(page, "#mic-live"))
    page.screenshot(path=str(HERE / "qa-shots" / f"voice-live-{shot}.png"))
    page.evaluate("window.__sfVoiceLive(false)")
    page.wait_for_timeout(200)
    n = len(page.evaluate(CALLS, "mic_partial"))
    check(f"{view}: __sfVoiceLive(false) puts it away", not shown(page, "#mic-live") and page.inner_text("#mic-live") == "")
    page.wait_for_timeout(1600)
    check(f"{view}: …and stops asking for words", len(page.evaluate(CALLS, "mic_partial")) == n)

    page.evaluate("window.__sfVoiceLive(true)")
    page.wait_for_timeout(200)
    page.evaluate("window.__sfVoiceReview(%s, 's501', 'Demo tab')" % json.dumps(HEARD))
    check(f"{view}: the review opens with the words; the live box goes", shown(page, "#mic-review") and not shown(page, "#mic-live")
          and page.input_value("#mic-review-text") == HEARD, page.input_value("#mic-review-text"))
    check(f"{view}: the title names the tab", "Demo tab" in page.inner_text("#mic-review-title"), page.inner_text("#mic-review-title"))
    check(f"{view}: the cursor is in the box", page.evaluate("document.activeElement && document.activeElement.id") == "mic-review-text")
    check(f"{view}: the review box is on top", on_top(page, "#mic-review"))
    inside = page.evaluate("""() => { const r = document.getElementById('mic-review').getBoundingClientRect();
      return r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight; }""")
    check(f"{view}: …and fully inside the window", inside)
    page.screenshot(path=str(HERE / "qa-shots" / f"voice-review-{shot}.png"))
    page.wait_for_timeout(1600)
    check(f"{view}: the live loop does not come back after the review opened", not shown(page, "#mic-live"))

    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    check(f"{view}: Esc closes it and sends nothing", not shown(page, "#mic-review")
          and not page.evaluate(CALLS, "voice_control_send") and not page.evaluate(CALLS, "mic_send_text"))

    page.evaluate("window.__sfVoiceReview(%s, 's501', 'Demo tab')" % json.dumps(HEARD))
    page.click("#btn-mic-discard")
    page.wait_for_timeout(200)
    check(f"{view}: the Cancel button sends nothing either", not shown(page, "#mic-review") and not page.evaluate(CALLS, "voice_control_send"))

    page.evaluate("window.__sfVoiceReview(%s, 's501', 'Demo tab')" % json.dumps(HEARD))
    ime_enter(page)
    page.wait_for_timeout(200)
    check(f"{view}: an Enter that picks a Zhuyin/IME candidate does not send", shown(page, "#mic-review")
          and not page.evaluate(CALLS, "voice_control_send"))
    page.focus("#mic-review-text")
    page.keyboard.press("Shift+Enter")
    page.keyboard.type("and wait")
    check(f"{view}: Shift+Enter is a new line, not a send", not page.evaluate(CALLS, "voice_control_send")
          and page.input_value("#mic-review-text") == HEARD + "\nand wait")
    page.fill("#mic-review-text", HEARD)
    page.keyboard.type(" now")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    sent = page.evaluate(CALLS, "voice_control_send")
    check(f"{view}: Enter sends [sid, edited words] with voice_control_send", sent == [["s501", HEARD + " now"]] and not shown(page, "#mic-review"), sent)
    check(f"{view}: …and never with mic_send_text", not page.evaluate(CALLS, "mic_send_text"))

    page.evaluate("window.__sfVoiceReview(%s, 's501')" % json.dumps(HEARD))
    check(f"{view}: no label: the plain title", "Demo tab" not in page.inner_text("#mic-review-title")
          and "send them to the tab" in page.inner_text("#mic-review-title"), page.inner_text("#mic-review-title"))
    page.click("#btn-mic-send")
    page.wait_for_timeout(300)
    check(f"{view}: the Send button sends with voice_control_send too", len(page.evaluate(CALLS, "voice_control_send")) == 2
          and not page.evaluate(CALLS, "mic_send_text"))
    page.evaluate("window.__sfVoiceReview('   ', 's501', 'Demo tab')")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    check(f"{view}: blank words send nothing", len(page.evaluate(CALLS, "voice_control_send")) == 2)


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    print("── terminal view")
    page, errors = open_page(browser, "terminal", "getComputedStyle(document.getElementById('mic-fab')).display !== 'none'")
    scenario(page, "terminal", "terminal")
    # the microphone button keeps its own path
    page.click("#btn-mic")
    page.wait_for_timeout(1800)
    check("terminal: the mic button's live box still works", shown(page, "#mic-live") and page.inner_text("#mic-live") == "open the note")
    page.evaluate("window.__sfVoiceLive(false)")
    page.wait_for_timeout(200)
    check("terminal: …a stray __sfVoiceLive(false) does not take it away", shown(page, "#mic-live"))
    page.click("#btn-mic")
    page.wait_for_timeout(500)
    check("terminal: the mic button's review has the plain title", "send them to the tab" in page.inner_text("#mic-review-title"))
    page.keyboard.type(" ok")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    check("terminal: the mic button sends with mic_send_text, not voice_control_send",
          page.evaluate(CALLS, "mic_send_text") == [["s501", HEARD + " ok"]] and len(page.evaluate(CALLS, "voice_control_send")) == 2,
          page.evaluate(CALLS, "mic_send_text"))
    check("no page errors (terminal view)", not errors, errors)
    page.close()

    print("── chat view")
    page, errors = open_page(browser, "chat", "(() => { const l = document.getElementById('chat-layer'); return l && !l.hidden; })()")
    check("chat: the layer is up and the floating mic is hidden", page.evaluate("document.body.classList.contains('sf-chat-shown')")
          and not shown(page, "#mic-fab"))
    scenario(page, "chat", "chat")
    check("chat: after the review closes the focus is in the chat box", page.evaluate("document.activeElement && document.activeElement.id") == "chat-input")
    check("no page errors (chat view)", not errors, errors)
    page.close()
    browser.close()

print(f"Results: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
