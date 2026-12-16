#!/usr/bin/env python3
"""Settings: "Voice control (experimental)" (web/voice_control.js) and "Send every update to the webhook" (#186), in the real page with a
stand-in Python side.

Checked:
  - the voice row is in the speech-to-text card of Settings -> Telegram Bridge, off by default, on a Mac only, carrying the guide's
    data-guide="voice-control"; off: no second row and the page asks Python nothing about it
  - the switch saves settings.voice_control.enabled with every other setting (and the other keys of that block) kept
  - on: the target select (primary | active) saves settings.voice_control.target; the engine / hotkey lines follow the faked status;
    with no on-device engine the "Install local STT" button clicks the page's existing install button
  - the words are in zh-Hant, English and Japanese (no English left in the Japanese page)
  - the webhook switch (settings.webhook_push_all) is in General, off by default, saves true and keeps the other settings
  - no page error; screenshots in Chromium: qa-shots/voice-control-settings.png, qa-shots/webhook-push-all-settings.png
Demo data only. Run: .venv/bin/python tests_voice_control_ui.py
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
READY = {"supported": True, "enabled": True, "target": "primary", "hotkey": "Ctrl+Option+V", "registered": True, "error": "",
         "engine": True, "ffmpeg": True, "stt_off": False}
NO_ENGINE = dict(READY, engine=False, registered=False, error="RegisterEventHotKey status=-9878")

PATCH = """
if (window.top === window) {
  window.__vc_state = %s;
  const base = window.pywebview.api;
  window.pywebview.api = new Proxy({}, { get: (t, prop) => {
    if (prop === 'then') return undefined;
    if (prop === 'voice_control_status') return (...args) => { window.__calls.push(prop); return Promise.resolve(JSON.stringify(window.__vc_state)); };
    return base[prop];
  } });
}
"""


def new_page(browser, errors, lang="zh-TW", settings=None, platform="MacIntel", state=READY):
    cfg = copy.deepcopy(H.CFG)
    cfg["settings"] = {k: v for k, v in cfg["settings"].items() if k not in ("voice_control", "webhook_push_all")}
    cfg["settings"].update({"language": lang, "ui_style": "cli"})
    cfg["settings"].update(settings or {})
    H.CFG = cfg
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
    page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
    page.add_init_script("Object.defineProperty(navigator, 'platform', {configurable: true, get: () => %s});" % json.dumps(platform))
    page.add_init_script(H.stub())
    page.add_init_script(PATCH % json.dumps(state))
    return page


def start(page, base):
    page.goto(base + "/index.html")
    page.wait_for_selector("#sb-footer-row", timeout=20000)
    page.wait_for_function("window.SFVoiceControl && window.__sfHost && Object.keys(window.__sfHost.sessions()).length >= 3", timeout=20000)
    page.wait_for_timeout(600)


def open_tab(page, tab):
    page.click("#btn-settings")
    page.click(f'#settings-tabs-bar [data-tab="{tab}"]')
    page.wait_for_timeout(300)


def more_text(page):
    return page.evaluate("(document.getElementById('sfvc-more') || {}).innerText || ''")


def run(browser, base, engine):
    errors = []
    tag = f"[{engine}]"

    print(f"{tag} off: a row in the speech card, nothing asked")
    page = new_page(browser, errors)
    start(page, base)
    open_tab(page, "bridge")
    row = page.evaluate("""() => { const b = document.getElementById('setting-voice-control'); if (!b) return null; const r = b.closest('.sx-row');
        return {on: b.classList.contains('on'), aria: b.getAttribute('aria-checked'), guide: b.dataset.guide, label: r.querySelector('.sx-label').textContent,
                hint: r.querySelector('.sx-hint').textContent, inCard: !!b.closest('#settings-panel-bridge .sx-card') && !!document.getElementById('stt-backend').closest('.sx-card').contains(b),
                vis: r.getBoundingClientRect().height > 0}; }""")
    check("the row is in the speech-to-text card, off, 「語音控制（實驗性）」, with data-guide=voice-control",
          row and row["inCard"] and row["vis"] and not row["on"] and row["aria"] == "false" and row["label"] == "語音控制（實驗性）" and row["guide"] == "voice-control", row)
    check("the hint names the key, says on this Mac only, deleted, off by default", row and "Ctrl+Option+V" in row["hint"] and "這台 Mac" in row["hint"]
          and "錄音轉完就刪" in row["hint"] and "預設關閉" in row["hint"], row)
    check("no second row while off, and no status call", page.evaluate("document.getElementById('sfvc-more').style.display === 'none'")
          and page.evaluate("window.__calls.filter(c => c === 'voice_control_status').length") == 0)
    page.close()

    print(f"{tag} not a Mac: no row")
    for plat in ("Win32", "Linux x86_64"):
        page = new_page(browser, errors, platform=plat)
        start(page, base)
        open_tab(page, "bridge")
        check(f"{plat}: no row", page.evaluate("!document.getElementById('sfvc-flag')"))
        page.close()

    print(f"{tag} the switch saves settings.voice_control.enabled, the rest kept")
    page = new_page(browser, errors, settings={"voice_control": {"enabled": False, "keep": "me"}})
    start(page, base)
    open_tab(page, "bridge")
    before = page.evaluate("JSON.parse(JSON.stringify(window.__cfg.settings))")
    page.click("#setting-voice-control")
    page.wait_for_function("window.__calls.filter(c => c === 'voice_control_status').length >= 1", timeout=5000)
    after = page.evaluate("window.__cfg.settings")
    check("enabled is true, the block's other key and every other setting kept",
          after["voice_control"] == {"enabled": True, "keep": "me"} and {k: v for k, v in after.items() if k != "voice_control"} == {k: v for k, v in before.items() if k != "voice_control"}, after.get("voice_control"))
    check("the switch shows on", page.evaluate("document.getElementById('setting-voice-control').classList.contains('on')"))
    txt = more_text(page)
    check("ready: target select, engine ready, hotkey on", "把話送到" in txt and "已就緒" in txt and "快速鍵 Ctrl+Option+V 已啟用" in txt, txt)
    check("the target starts at the primary bot's tab", page.evaluate("document.getElementById('sfvc-target').value") == "primary")
    page.select_option("#sfvc-target", "active")
    page.wait_for_timeout(200)
    check("choosing the tab on screen saves target=active, enabled kept", page.evaluate("window.__cfg.settings.voice_control") == {"enabled": True, "keep": "me", "target": "active"},
          page.evaluate("window.__cfg.settings.voice_control"))
    if engine == "chromium":
        page.locator("#sfvc-flag").scroll_into_view_if_needed()
        page.evaluate("document.getElementById('sfvc-flag').scrollIntoView({block: 'center'})")
        page.wait_for_timeout(250)
        page.locator("#modal-settings .modal").screenshot(path=str(SHOTS / "voice-control-settings.png"))
    page.click("#setting-voice-control")
    page.wait_for_timeout(200)
    check("switching off saves enabled=false and hides the second row", page.evaluate("window.__cfg.settings.voice_control.enabled") is False
          and page.evaluate("document.getElementById('sfvc-more').style.display === 'none'"))
    page.close()

    print(f"{tag} no engine / hotkey failed")
    page = new_page(browser, errors, settings={"voice_control": {"enabled": True}}, state=NO_ENGINE)
    start(page, base)
    open_tab(page, "bridge")
    page.wait_for_function("document.getElementById('sfvc-more').innerText.includes('尚未安裝')", timeout=5000)
    txt = more_text(page)
    check("says the engine is not installed and that only it is used, offers the install button; says the hotkey failed",
          "不會用遠端服務" in txt and "安裝本地 STT" in txt and "註冊失敗" in txt, txt)
    page.evaluate("window.__installClicks = 0; document.getElementById('btn-stt-install').addEventListener('click', e => { window.__installClicks++; e.stopImmediatePropagation(); }, true)")
    page.click('#sfvc-more [data-act="install"]')
    check("the button presses the page's existing Install local STT button", page.evaluate("window.__installClicks") == 1)
    page.close()

    print(f"{tag} words in each language")
    for lang, needles in (("en", ["Voice control (experimental)", "Send the words to", "On-device speech engine: ready", "Hotkey Ctrl+Option+V is on"]),
                          ("ja", ["音声コントロール（試験的）", "話した内容の送信先", "このMac上の音声認識：準備完了", "ホットキー Ctrl+Option+V は有効です"])):
        page = new_page(browser, errors, lang=lang, settings={"voice_control": {"enabled": True}})
        start(page, base)
        open_tab(page, "bridge")
        page.wait_for_function("document.getElementById('sfvc-more').innerText.length > 20", timeout=5000)
        txt = page.evaluate("document.getElementById('sfvc-flag').innerText + ' ' + document.getElementById('sfvc-more').innerText")
        check(f"{lang}: {needles[0]}…", all(n in txt for n in needles), txt)
        if lang == "ja":
            check("ja: no English sentence left", not re.search(r"[A-Za-z]{4,} [a-z]{3,} [a-z]{3,}", txt.replace("Ctrl+Option+V", "").replace("ffmpeg", "")), txt)
        page.close()

    print(f"{tag} the webhook switch (#186)")
    page = new_page(browser, errors, settings={"keep_me": 7})
    start(page, base)
    page.click("#btn-settings")
    page.click('#settings-tabs-bar [data-tab="general"]')
    page.wait_for_timeout(300)
    sw = page.evaluate("""() => { const b = document.getElementById('setting-webhook-push-all'); const r = b.closest('.sx-row');
        return {on: b.classList.contains('on'), inGeneral: !!b.closest('#settings-panel-general'), label: r.querySelector('.sx-label').textContent,
                hint: r.querySelector('.sx-hint').textContent}; }""")
    check("in General, off by default, worded 「每則更新都送到 webhook」", sw["inGeneral"] and not sw["on"] and sw["label"] == "每則更新都送到 webhook" and "卡住、有問題、出錯" in sw["hint"], sw)
    before = page.evaluate("JSON.parse(JSON.stringify(window.__cfg.settings))")
    page.click("#setting-webhook-push-all")
    page.wait_for_timeout(250)
    after = page.evaluate("window.__cfg.settings")
    check("saves webhook_push_all=true, everything else kept", after.get("webhook_push_all") is True
          and {k: v for k, v in after.items() if k != "webhook_push_all"} == before, (before, after))
    if engine == "chromium":
        page.evaluate("document.getElementById('setting-webhook-push-all').scrollIntoView({block: 'center'})")
        page.wait_for_timeout(250)
        page.locator("#modal-settings .modal").screenshot(path=str(SHOTS / "webhook-push-all-settings.png"))
    page.click("#setting-webhook-push-all")
    page.wait_for_timeout(250)
    check("clicking again saves false", page.evaluate("window.__cfg.settings.webhook_push_all") is False)
    page.close()
    for lang, label in (("en", "Send every update to the webhook"), ("ja", "すべての更新をwebhookに送る")):
        page = new_page(browser, errors, lang=lang)
        start(page, base)
        page.click("#btn-settings")
        page.wait_for_timeout(300)
        check(f"{lang}: the label is {label}", page.evaluate("document.querySelector('#setting-webhook-push-all').closest('.sx-row').querySelector('.sx-label').textContent") == label)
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
