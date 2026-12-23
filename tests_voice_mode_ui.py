#!/usr/bin/env python3
"""Settings and the tab-bar button for "Voice mode (experimental)" (web/voice_mode.js), in the real page with a stand-in Python side.

Checked:
  - the switch row is in Settings -> Advanced, directly after "Operate this computer" (disabled until both of its switches are on), off by default,
    on a Mac only, carrying the guide's data-guide="voice-mode"; off: no second row
  - not supported (unsupported / no_ffmpeg / no_speech): the row is there, the switch disabled, the hint says why; no second row, no button
  - the switch saves settings.voice_mode.enabled with every other setting kept; on: the operation tab select lists "the tab on screen"
    and each open tab, and saves "active" or the tab's sid; a saved tab that is gone is still shown
  - the tab-bar button shows only while enabled and supported, calls voice_mode_toggle with the sid of the tab on screen, turns red on
    __sfVoiceMode({on: true}) and back on {on: false}, follows voice_mode_state, and in the chat view is still there
  - every reason a refused toggle can give shows its own sentence (in a dialog); a pushed off-reason shows a notice
  - Esc calls voice_mode_halt only while voice mode is on and no dialog, settings window or review box wants Esc
  - the words are in zh-Hant, English and Japanese
  - the button is a labelled pill (「開始聲控」, the operation tab when one is chosen, ⌃⌥M), red with 「聲控中・點一下關閉」 while on
  - no page error; screenshots in Chromium: qa-shots/voice-mode-settings.png, qa-shots/voice-mode-button-off.png, qa-shots/voice-mode-button-on.png
Demo data only. Run: .venv/bin/python tests_voice_mode_ui.py
"""
import copy
import json
import pathlib
import re
import sys
import types

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_src = (HERE / "tests_office_board_ui.py").read_text(encoding="utf-8")
H = types.ModuleType("office_board_harness")
H.__file__ = str(HERE / "tests_office_board_ui.py")
exec(compile(_src[:_src.index("\ndef run(")], H.__file__, "exec"), H.__dict__)

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP: playwright not installed")
    sys.exit(0)

SHOTS = H.SHOTS
READY = {"supported": True, "enabled": True, "on": False, "target": "active", "hotkey": "Ctrl+Option+M", "why": ""}
TOGGLE_OK = {"ok": True, "on": True, "reason": "", "target_label": "示範工程師"}

PATCH = """
if (window.top === window) {
  window.__vm = %s;
  const base = window.pywebview.api;
  const R = v => Promise.resolve(JSON.stringify(v));
  window.pywebview.api = new Proxy({}, { get: (t, prop) => {
    if (prop === 'then') return undefined;
    if (prop === 'voice_mode_state') return () => { window.__calls.push(prop); return R(window.__vm.state); };
    if (prop === 'voice_mode_toggle') return (...args) => { window.__calls.push(prop); window.__args.push([prop, args]); if (window.__vm.toggle.ok) window.__vm.state.on = window.__vm.toggle.on; return R(window.__vm.toggle); };
    if (prop === 'voice_mode_halt') return () => { window.__calls.push(prop); return R({ok: true, stopped: true}); };
    return base[prop];
  } });
}
"""

SENTENCES = {
    "disabled": "聲控模式還沒開啟",
    "unsupported": "聲控模式需要 macOS 26 以上",
    "no_ffmpeg": "缺少 ffmpeg",
    "no_speech": "沒有可用的語音辨識輔助程式",
    "no_target": "沒有可以操作的分頁",
    "not_ai": "沒有在跑 AI",
    "busy": "麥克風正在替麥克風按鈕錄音",
}


def new_page(browser, errors, lang="zh-TW", settings=None, platform="MacIntel", state=READY, toggle=TOGGLE_OK, ui_style="cli"):
    cfg = copy.deepcopy(H.CFG)
    cfg["settings"] = {k: v for k, v in cfg["settings"].items() if k not in ("voice_mode", "voice_control")}
    cfg["settings"].update({"language": lang, "ui_style": ui_style, "experimental_computer_use": True, "computer_use": {"enabled": True}})
    cfg["settings"].update(settings or {})
    H.CFG = cfg
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
    page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
    page.add_init_script("Object.defineProperty(navigator, 'platform', {configurable: true, get: () => %s});" % json.dumps(platform))
    page.add_init_script(H.stub())
    page.add_init_script(PATCH % json.dumps({"state": state, "toggle": toggle}))
    return page


def start(page, base):
    page.goto(base + "/index.html")
    page.wait_for_selector("#sb-footer-row", timeout=20000)
    page.wait_for_function("window.SFVoiceMode && window.__sfHost && Object.keys(window.__sfHost.sessions()).length >= 3", timeout=20000)
    page.wait_for_timeout(600)


def open_tab(page, tab):
    page.click("#btn-settings")
    page.click(f'#settings-tabs-bar [data-tab="{tab}"]')
    page.wait_for_timeout(300)


def push(page, on, label="", why="", computer=False):
    """What Python does: remember the state (the page asks again when the window gets focus), then tell the page."""
    page.evaluate("(a) => { window.__vm.state.on = a[0]; window.__sfVoiceMode({on: a[0], label: a[1], why: a[2], computer_stopped: a[3]}); }",
                  [on, label, why, computer])


def count(page, name):
    return page.evaluate("(n) => window.__calls.filter(c => c === n).length", name)


def btn(page):
    return page.evaluate("""() => { const b = document.getElementById('btn-voice-mode'); if (!b) return null;
        return {shown: b.getClientRects().length > 0, on: b.classList.contains('vm-on'), title: b.title, pressed: b.getAttribute('aria-pressed'),
                dot: getComputedStyle(b.querySelector('.vm-dot')).display, color: getComputedStyle(b).color}; }""")


def more_text(page):
    return page.evaluate("(document.getElementById('sfvm-more') || {}).innerText || ''")


def run(browser, base, engine):
    errors = []
    tag = f"[{engine}]"

    print(f"{tag} off by default: in Advanced, the row after Operate this computer")
    page = new_page(browser, errors)
    start(page, base)
    open_tab(page, "advanced")
    row = page.evaluate("""() => { const b = document.getElementById('setting-voice-mode'); if (!b) return null; const r = b.closest('.sx-row');
        const cu = document.getElementById('sfcu-panel');
        return {on: b.classList.contains('on'), aria: b.getAttribute('aria-checked'), guide: b.dataset.guide, label: r.querySelector('.sx-label').textContent,
                hint: r.querySelector('.sx-hint').textContent, dis: b.disabled, vis: r.getBoundingClientRect().height > 0,
                inCard: document.querySelector('#settings-panel-advanced .sx-card').contains(b),
                afterVc: !!cu && cu.nextElementSibling === r,
                inBridge: !!document.querySelector('#settings-panel-bridge') && document.querySelector('#settings-panel-bridge').contains(b)}; }""")
    check("the row is in Advanced, right after Operate this computer (not in Telegram Bridge), off, 「聲控模式（實驗性）」, data-guide=voice-mode",
          row and row["inCard"] and row["afterVc"] and not row["inBridge"] and row["vis"] and not row["on"] and row["aria"] == "false" and not row["dis"]
          and row["label"] == "聲控模式（實驗性）" and row["guide"] == "voice-mode", row)
    check("the hint says what it does and that it is off by default", row and "麥克風持續聆聽" in row["hint"] and "預設關閉" in row["hint"], row)
    check("no second row, no button while off", page.evaluate("document.getElementById('sfvm-more').style.display === 'none'") and btn(page)["shown"] is False)
    page.close()

    print(f"{tag} Operate this computer off: the row is disabled and says why; no button")
    for over in ({"experimental_computer_use": False}, {"computer_use": {"enabled": False}}):
        page = new_page(browser, errors, settings=dict(over, voice_mode={"enabled": True}))
        start(page, base)
        open_tab(page, "advanced")
        row = page.evaluate("""() => { const b = document.getElementById('setting-voice-mode'); return {on: b.classList.contains('on'), dis: b.disabled,
            hint: b.closest('.sx-row').querySelector('.sx-hint').textContent, more: document.getElementById('sfvm-more').style.display}; }""")
        check(f"{list(over)[0]} off: switch disabled and off, the hint says to turn on 操作電腦 first, no second row",
              row["dis"] and not row["on"] and "請先打開上面的「操作電腦」" in row["hint"] and row["more"] == "none", row)
        check(f"{list(over)[0]} off: no tab-bar button although voice mode is on", btn(page)["shown"] is False)
        page.close()
    page = new_page(browser, errors, settings={"experimental_computer_use": False, "voice_mode": {"enabled": True}})
    start(page, base)
    open_tab(page, "advanced")
    page.click("#setting-experimental-computer-use")
    page.wait_for_function("!document.getElementById('setting-voice-mode').disabled", timeout=5000)
    check("turning Operate this computer on: the voice mode row comes alive, the button shows",
          page.evaluate("document.getElementById('setting-voice-mode').classList.contains('on')") and btn(page)["shown"] is True)
    page.close()

    print(f"{tag} not a Mac: no row")
    for plat in ("Win32", "Linux x86_64"):
        page = new_page(browser, errors, platform=plat)
        start(page, base)
        open_tab(page, "advanced")
        check(f"{plat}: no row", page.evaluate("!document.getElementById('sfvm-flag')"))
        page.close()

    print(f"{tag} not supported: disabled row with the reason")
    for why, needle in (("unsupported", "macOS 26"), ("no_ffmpeg", "缺少 ffmpeg"), ("no_speech", "語音辨識輔助程式")):
        page = new_page(browser, errors, settings={"voice_mode": {"enabled": True}}, state=dict(READY, supported=False, why=why))
        start(page, base)
        open_tab(page, "advanced")
        page.wait_for_function("document.getElementById('setting-voice-mode').disabled", timeout=5000)
        row = page.evaluate("""() => { const b = document.getElementById('setting-voice-mode'); return {on: b.classList.contains('on'), aria: b.getAttribute('aria-checked'),
            hint: b.closest('.sx-row').querySelector('.sx-hint').textContent, more: document.getElementById('sfvm-more').style.display}; }""")
        check(f"{why}: switch disabled and off, hint says why, no second row", not row["on"] and row["aria"] == "false" and needle in row["hint"] and row["more"] == "none", row)
        check(f"{why}: no tab-bar button although the setting is on", btn(page)["shown"] is False)
        before = page.evaluate("JSON.stringify(window.__cfg.settings)")
        page.click("#setting-voice-mode", force=True)
        page.wait_for_timeout(200)
        check(f"{why}: clicking the disabled switch saves nothing", page.evaluate("JSON.stringify(window.__cfg.settings)") == before)
        page.close()

    print(f"{tag} the switch saves settings.voice_mode.enabled, the rest kept")
    page = new_page(browser, errors, settings={"voice_mode": {"enabled": False, "keep": "me"}})
    start(page, base)
    open_tab(page, "advanced")
    before = page.evaluate("JSON.parse(JSON.stringify(window.__cfg.settings))")
    page.click("#setting-voice-mode")
    page.wait_for_function("window.__calls.filter(c => c === 'voice_mode_state').length >= 1", timeout=5000)
    after = page.evaluate("window.__cfg.settings")
    check("enabled is true, the block's other key and every other setting kept",
          after["voice_mode"] == {"enabled": True, "keep": "me"} and {k: v for k, v in after.items() if k != "voice_mode"} == {k: v for k, v in before.items() if k != "voice_mode"}, after.get("voice_mode"))
    check("the switch shows on", page.evaluate("document.getElementById('setting-voice-mode').classList.contains('on')"))
    opts = page.evaluate("[...document.querySelectorAll('#sfvm-target option')].map(o => [o.value, o.textContent])")
    check("the select lists the tab on screen first, then every open tab by its sidebar name",
          opts[0] == ["active", "開啟時畫面上的分頁"] and [o[0] for o in opts[1:]] == ["s700", "s701", "s702", "s703"]
          and [o[1] for o in opts[1:]] == ["示範秘書長", "示範工程師", "示範臨時分頁", "示範終端機"], opts)
    check("the target starts at the tab on screen", page.evaluate("document.getElementById('sfvm-target').value") == "active")
    txt = more_text(page)
    check("hints: the hotkey, the three ways to stop, no review box and the speakers, the live session",
          "操作分頁" in txt and "Ctrl+Option+M" in txt and "說「停」" in txt and "按 Esc" in txt and "Ctrl+Option+Esc" in txt
          and "不會先給你確認" in txt and "喇叭" in txt and "即時工作階段" in txt, txt)
    page.select_option("#sfvm-target", "s703")
    page.wait_for_timeout(200)
    check("choosing a tab saves its sid, enabled kept", page.evaluate("window.__cfg.settings.voice_mode") == {"enabled": True, "keep": "me", "target": "s703"},
          page.evaluate("window.__cfg.settings.voice_mode"))
    page.select_option("#sfvm-target", "active")
    page.wait_for_timeout(200)
    check("choosing the tab on screen saves active", page.evaluate("window.__cfg.settings.voice_mode.target") == "active")
    if engine == "chromium":
        page.evaluate("document.getElementById('sfvm-flag').scrollIntoView({block: 'center'})")
        page.wait_for_timeout(250)
        page.locator("#modal-settings .modal").screenshot(path=str(SHOTS / "voice-mode-settings.png"))
    page.click("#setting-voice-mode")
    page.wait_for_timeout(200)
    check("switching off saves enabled=false, hides the second row and the button", page.evaluate("window.__cfg.settings.voice_mode.enabled") is False
          and page.evaluate("document.getElementById('sfvm-more').style.display === 'none'") and btn(page)["shown"] is False)
    page.close()

    print(f"{tag} a saved tab that is gone stays visible")
    page = new_page(browser, errors, settings={"voice_mode": {"enabled": True, "target": "s999"}})
    start(page, base)
    open_tab(page, "advanced")
    page.wait_for_function("document.getElementById('sfvm-target')", timeout=5000)
    check("the select shows the closed tab, not the tab on screen",
          page.evaluate("document.getElementById('sfvm-target').value") == "s999" and "已經關閉的分頁" in page.evaluate("document.getElementById('sfvm-target').selectedOptions[0].textContent"))
    page.close()

    print(f"{tag} the tab-bar button names a chosen operation tab")
    page = new_page(browser, errors, settings={"voice_mode": {"enabled": True, "target": "s700"}})
    start(page, base)
    page.wait_for_function("document.getElementById('btn-voice-mode') && document.getElementById('btn-voice-mode').getClientRects().length", timeout=5000)
    txt = page.inner_text("#btn-voice-mode")
    check("a chosen operation tab (s700): the pill says 「開始聲控 → 示範秘書長」", "開始聲控" in txt and "→ 示範秘書長" in txt, txt)
    page.close()

    print(f"{tag} the tab-bar button")
    page = new_page(browser, errors, settings={"voice_mode": {"enabled": True}})
    start(page, base)
    page.wait_for_function("document.getElementById('btn-voice-mode') && document.getElementById('btn-voice-mode').getClientRects().length", timeout=5000)
    b = btn(page)
    check("shown while enabled and supported, off look, title 「聲控模式（Ctrl+Option+M）」", b["shown"] and not b["on"] and b["pressed"] == "false"
          and b["title"] == "聲控模式（Ctrl+Option+M）" and b["dot"] == "none", b)
    check("it sits in the tab bar, after the spacer", page.evaluate("(() => { const x = document.getElementById('btn-voice-mode'); return x.parentNode.id === 'tab-bar' && x.previousElementSibling.classList.contains('tab-spacer'); })()"))
    pill = page.evaluate("""() => { const x = document.getElementById('btn-voice-mode'), r = x.getBoundingClientRect();
        return {text: x.innerText.replace(/\\s+/g, ' ').trim(), w: r.width, h: r.height}; }""")
    check("a labelled button, not a bare icon: 「開始聲控」 and the hotkey ⌃⌥M, at least 100 px wide",
          "開始聲控" in pill["text"] and "⌃⌥M" in pill["text"] and pill["w"] >= 100, pill)
    if engine == "chromium":
        page.screenshot(path=str(SHOTS / "voice-mode-button-off.png"), clip={"x": 0, "y": 0, "width": 1280, "height": 120})
    active = page.evaluate("window.__sfHost.active()")
    page.click("#btn-voice-mode")
    page.wait_for_function("window.__calls.includes('voice_mode_toggle')", timeout=5000)
    args = page.evaluate("window.__args.filter(a => a[0] === 'voice_mode_toggle').map(a => a[1])")
    check("a click calls voice_mode_toggle with the sid of the tab on screen", args == [[active]] and active, (args, active))
    page.wait_for_timeout(150)
    b = btn(page)
    check("an ok answer turns it on: red, dot, 「聆聽中」 with the tab's name", b["on"] and b["pressed"] == "true" and b["dot"] == "block" and "聆聽中" in b["title"] and "示範工程師" in b["title"], b)
    check("…its words say so: 「聲控中・點一下關閉 → 示範工程師」", "聲控中・點一下關閉" in page.inner_text("#btn-voice-mode")
          and "→ 示範工程師" in page.inner_text("#btn-voice-mode"), page.inner_text("#btn-voice-mode"))
    check("no dialog for an ok answer", page.evaluate("!document.querySelector('.sf-dialog')"))
    push(page, False)
    check("a push of off turns it back", not btn(page)["on"] and btn(page)["title"] == "聲控模式（Ctrl+Option+M）")
    push(page, True, "示範秘書長")
    b = btn(page)
    check("a push of on (the hotkey) turns it red", b["on"] and "示範秘書長" in b["title"], b)
    if engine == "chromium":
        page.wait_for_timeout(200)
        page.screenshot(path=str(SHOTS / "voice-mode-button-on.png"), clip={"x": 0, "y": 0, "width": 1280, "height": 260})
    push(page, False, "", "stop_key")
    page.wait_for_selector("#sfvm-toast", timeout=3000)
    check("a push of off with a reason shows a notice, not a dialog", "停止鍵結束了聲控模式" in page.evaluate("document.getElementById('sfvm-toast').textContent")
          and page.evaluate("!document.querySelector('.sf-dialog')"))
    page.evaluate("document.getElementById('sfvm-toast').remove()")
    for why, words in (("voice", "你說了關閉聲控"), ("sfctl", "操作分頁的 AI 照你的要求關閉了聲控")):
        push(page, True, "x")
        push(page, False, "", why)
        page.wait_for_selector("#sfvm-toast", timeout=3000)
        check(f"off by {why}: the notice says who turned it off", words in page.evaluate("document.getElementById('sfvm-toast').textContent"))
        page.evaluate("document.getElementById('sfvm-toast').remove()")
    push(page, True, "x")
    push(page, False, "", "toggle")
    page.wait_for_timeout(200)
    check("the person's own switch needs no notice", page.evaluate("!document.getElementById('sfvm-toast')"))
    push(page, True, "x")
    push(page, False, "", "toggle", True)
    page.wait_for_selector("#sfvm-toast", timeout=3000)
    check("…unless it also ended operating this computer: then it says so",
          "已關閉聲控，也停止了操作電腦" in page.evaluate("document.getElementById('sfvm-toast').textContent"))
    page.evaluate("document.getElementById('sfvm-toast').remove()")
    push(page, True, "x")
    push(page, False, "", "voice", True)
    page.wait_for_selector("#sfvm-toast", timeout=3000)
    said = page.evaluate("document.getElementById('sfvm-toast').textContent")
    check("off by voice with a session ended: who turned it off, then that the computer stopped too",
          "你說了關閉聲控" in said and "操作電腦也停止了" in said, said)
    page.evaluate("document.getElementById('sfvm-toast').remove()")
    push(page, True, "x")
    push(page, False, "", "banner_stop")
    page.wait_for_selector("#sfvm-toast", timeout=3000)
    check("the red bar's Stop: the notice names it", "紅條上的停止" in page.evaluate("document.getElementById('sfvm-toast').textContent"))
    page.evaluate("document.getElementById('sfvm-toast').remove()")
    page.close()

    print(f"{tag} the button follows voice_mode_state and stays in the chat view")
    page = new_page(browser, errors, settings={"voice_mode": {"enabled": True}}, state=dict(READY, on=True))
    start(page, base)
    page.wait_for_function("document.getElementById('btn-voice-mode') && document.getElementById('btn-voice-mode').classList.contains('vm-on')", timeout=5000)
    check("state on at start: the button is red", btn(page)["on"])
    chat = new_page(browser, errors, settings={"voice_mode": {"enabled": True}}, ui_style="chat")
    start(chat, base)
    chat.wait_for_function("document.getElementById('btn-voice-mode') && document.getElementById('btn-voice-mode').getClientRects().length", timeout=5000)
    check("conversation style, chat view: the tab bar is hidden, the button is in the header beside the Chat / Terminal switch, #mic-fab is hidden",
          chat.evaluate("document.body.classList.contains('sf-chat-shown')") and btn(chat)["shown"]
          and chat.evaluate("document.getElementById('btn-voice-mode').parentNode.id") == "term-head"
          and chat.evaluate("getComputedStyle(document.getElementById('tab-bar')).display") == "none"
          and chat.evaluate("getComputedStyle(document.getElementById('mic-fab')).display") == "none", btn(chat))
    chat.evaluate("document.querySelector('#chat-switch [data-mode=cli]').click()")
    chat.wait_for_timeout(400)
    check("switching everything to terminals puts the tab bar back: the button follows it there and stays visible",
          btn(chat)["shown"] and chat.evaluate("document.getElementById('btn-voice-mode').parentNode.id") == "tab-bar", btn(chat))
    push(chat, True, "x")
    if engine == "chromium":
        chat.screenshot(path=str(SHOTS / "voice-mode-button-on-chat.png"), clip={"x": 0, "y": 0, "width": 1280, "height": 120})
    chat.close()
    page.close()

    print(f"{tag} every refused toggle says why")
    for reason, needle in SENTENCES.items():
        page = new_page(browser, errors, settings={"voice_mode": {"enabled": True}}, toggle={"ok": False, "on": False, "reason": reason, "target_label": ""})
        start(page, base)
        page.wait_for_function("document.getElementById('btn-voice-mode') && document.getElementById('btn-voice-mode').getClientRects().length", timeout=5000)
        page.click("#btn-voice-mode")
        page.wait_for_selector(".sf-dialog", timeout=5000)
        msg = page.evaluate("document.querySelector('.sf-dialog').innerText")
        check(f"{reason}: the dialog says 「{needle}」", needle in msg and not btn(page)["on"], msg)
        page.close()
    page = new_page(browser, errors, settings={"voice_mode": {"enabled": True}}, toggle={"ok": False, "on": False, "reason": "zzz", "target_label": ""})
    start(page, base)
    page.wait_for_function("document.getElementById('btn-voice-mode').getClientRects().length", timeout=5000)
    page.click("#btn-voice-mode")
    page.wait_for_selector(".sf-dialog", timeout=5000)
    check("an unknown reason still gets a sentence with the code", "聲控模式沒辦法開始" in page.evaluate("document.querySelector('.sf-dialog').innerText")
          and "zzz" in page.evaluate("document.querySelector('.sf-dialog').innerText"))
    page.close()

    print(f"{tag} Esc halts only while on and nothing else wants Esc")
    page = new_page(browser, errors, settings={"voice_mode": {"enabled": True}})
    start(page, base)
    page.wait_for_function("document.getElementById('btn-voice-mode').getClientRects().length", timeout=5000)
    page.keyboard.press("Escape")
    page.wait_for_timeout(150)
    check("off: Esc does not call voice_mode_halt", count(page, "voice_mode_halt") == 0)
    page.evaluate("window.__escSeen = 0; document.addEventListener('keydown', e => { if (e.key === 'Escape') window.__escSeen++; }, true)")
    page.evaluate("window.__vm.state.on = true; window.__vm.state.sid = 'elsewhere'; window.__sfVoiceMode({on: true, label: 'x', sid: 'elsewhere'})")
    page.keyboard.press("Escape")
    page.wait_for_function("window.__calls.includes('voice_mode_halt')", timeout=3000)
    check("on, another tab on screen: Esc halts and still reaches that tab", count(page, "voice_mode_halt") == 1
          and page.evaluate("window.__escSeen") == 1, (count(page, "voice_mode_halt"), page.evaluate("window.__escSeen")))
    page.evaluate("window.__calls = window.__calls.filter(c => c !== 'voice_mode_halt'); window.__escSeen = 0;"
                  "window.__vm.state.sid = window.__sfHost.active(); window.__sfVoiceMode({on: true, label: 'x', sid: window.__sfHost.active()})")
    page.keyboard.press("Escape")
    page.wait_for_function("window.__calls.includes('voice_mode_halt')", timeout=3000)
    check("on, the operation tab on screen: Esc calls voice_mode_halt once", count(page, "voice_mode_halt") == 1, count(page, "voice_mode_halt"))
    check("…and goes no further (Python sends that tab its one Esc)", page.evaluate("window.__escSeen") == 0)
    page.evaluate("void SFDialog.alert('demo')")
    page.wait_for_selector(".sf-dialog")
    page.keyboard.press("Escape")
    page.wait_for_timeout(250)
    check("a dialog is open: that Esc closes it and does not halt", count(page, "voice_mode_halt") == 1 and page.evaluate("!document.querySelector('.sf-dialog')"))
    page.click("#btn-settings")
    page.wait_for_selector("#modal-settings.open")
    page.keyboard.press("Escape")
    page.wait_for_timeout(250)
    check("the settings window is open: Esc closes it and does not halt", count(page, "voice_mode_halt") == 1 and page.evaluate("!document.getElementById('modal-settings').classList.contains('open')"))
    page.evaluate("document.getElementById('mic-review').style.display = 'flex'")
    page.keyboard.press("Escape")
    page.wait_for_timeout(250)
    check("the mic review box is open: no halt", count(page, "voice_mode_halt") == 1)
    page.evaluate("document.getElementById('mic-review').style.display = 'none'")
    page.keyboard.press("Escape")
    page.wait_for_function("window.__calls.filter(c => c === 'voice_mode_halt').length === 2", timeout=3000)
    check("all closed again: Esc halts again", count(page, "voice_mode_halt") == 2)
    push(page, False)
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    check("turned off again: no more halts", count(page, "voice_mode_halt") == 2)
    page.close()

    print(f"{tag} words in each language")
    for lang, needles, button in (
            ("en", ["Voice mode (experimental)", "Operation tab", "The tab on screen when you turn it on", "Hotkey: Ctrl+Option+M turns voice mode on and off.",
                    "say 「停」", "without a review box", "tick \"Don't ask each step for\""], "Voice mode (Ctrl+Option+M)"),
            ("ja", ["音声モード（試験的）", "操作するタブ", "オンにしたときに表示中のタブ", "ホットキー：Ctrl+Option+M", "確認ボックスなし", "「Don't ask each step for」"], "音声モード（Ctrl+Option+M）")):
        page = new_page(browser, errors, lang=lang, settings={"voice_mode": {"enabled": True}})
        start(page, base)
        open_tab(page, "advanced")
        page.wait_for_function("document.getElementById('sfvm-more').innerText.length > 20", timeout=5000)
        txt = page.evaluate("document.getElementById('sfvm-flag').innerText + ' ' + document.getElementById('sfvm-more').innerText")
        check(f"{lang}: {needles[0]}…", all(n in txt for n in needles), txt)
        check(f"{lang}: the button title is {button}", btn(page)["title"] == button, btn(page))
        if lang == "ja":
            check("ja: no English sentence left", not re.search(r"[A-Za-z]{4,} [a-z]{3,} [a-z]{3,}", txt.replace("Ctrl+Option+M", "").replace("Ctrl+Option+Esc", "").replace("ShellBot", "")
                                                       .replace("Don't ask each step for", "")), txt)   # the helper window's own label
        page.close()
    page = new_page(browser, errors, lang="en", settings={"voice_mode": {"enabled": True}},
                    toggle={"ok": False, "on": False, "reason": "not_ai", "target_label": ""})
    start(page, base)
    page.wait_for_function("document.getElementById('btn-voice-mode').getClientRects().length", timeout=5000)
    page.click("#btn-voice-mode")
    page.wait_for_selector(".sf-dialog")
    check("en: a refusal reads in English", "does not run an AI" in page.evaluate("document.querySelector('.sf-dialog').innerText"))
    page.close()

    check(f"{tag} no page error or console error", not errors, errors[:5])


SHOTS.mkdir(exist_ok=True)
srv = H.serve()
base = f"http://127.0.0.1:{srv.server_port}"
with sync_playwright() as pw:
    try:
        for engine in ("chromium", "webkit"):
            try:
                browser = getattr(pw, engine).launch()
            except Exception as e:
                if engine == "chromium":
                    raise
                print(f"[{engine}] not installed, skipped: {str(e).splitlines()[0][:80]}")
                continue
            try:
                run(browser, base, engine)
            finally:
                browser.close()
    finally:
        srv.shutdown()

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
