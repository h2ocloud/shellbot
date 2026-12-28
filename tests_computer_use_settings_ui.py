#!/usr/bin/env python3
"""Settings -> Advanced -> "Operate this computer" (web/computer_use.js, computer_use.css), in the real page with a stand-in Python side.

Asked for: "I can turn the feature on in Settings, see the three steps with where each one stands, open the two System Settings
panes from there, and read plainly what it does and does not protect." Checked:
  - the experimental switch (settings.experimental_computer_use, off by default) is a row in Advanced, on a Mac only, carrying the guide's
    data-guide="computer-use"; with it off the section is not there and the page asks Python nothing about it; on a Windows or Linux
    page there is no row at all
  - the switch saves the flag with every other setting kept; the section's own switch saves settings.computer_use.enabled, off at the
    start, with the other settings and the other keys of that block kept
  - the three steps and their states from faked helper answers: not installed (the developer command as text, a signed build later,
    nothing is built from the page), not running (「未啟動（第一次有 AI 用到時會自動開）」, the page never starts it), permissions
    missing, ready
  - the two pane buttons call computer_panel_open('accessibility' | 'screen_recording') and nothing else (no URL, no other opener)
  - the state is asked once per trigger (the section becoming visible, 重新檢查, the window's focus at most once a second), never while
    the section is hidden
  - the warnings are in zh-Hant, English and Japanese; nothing claims impersonation is blocked for good; the gaps are named
  - no page error; screenshots in Chromium
Demo data only. Headless Chromium, and WebKit when playwright has it. Screenshots (Chromium): qa-shots/computer-use-settings-*.png.
Run: .venv/bin/python tests_computer_use_settings_ui.py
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
exec(compile(_src[:_src.index("\ndef run(")], H.__file__, "exec"), H.__dict__)   # its stand-in Python side and helpers, not its run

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
CMD = "scripts/build_computer_helper.sh build/computer"
BASE = {"ok": True, "supported": True, "installed": True, "build_cmd": CMD, "app_rel": "build/computer/ShellBot Computer.app",
        "helper": "running", "accessibility": True, "screen_recording": True, "stop_key_ok": True, "version": "0.1.0"}
NOT_INSTALLED = dict(BASE, installed=False, helper="not_running", accessibility=None, screen_recording=None, stop_key_ok=None, version="")
NOT_RUNNING = dict(BASE, helper="not_running", accessibility=None, screen_recording=None, stop_key_ok=None, version="")
MISSING = dict(BASE, accessibility=False, screen_recording=False)
READY = dict(BASE)

# computer_panel_state / computer_panel_open of the stand-in: the answer is whatever window.__cu_state holds; the ids are recorded
PATCH = """
if (window.top === window) {
  window.__cu_state = %s; window.__cu_opened = []; window.__cu_grant = {ok: true, status: 'requested'}; window.__cu_relaunch = {ok: false, code: 'busy'};
  const base = window.pywebview.api;
  window.pywebview.api = new Proxy({}, { get: (t, prop) => {
    if (prop === 'then') return undefined;
    if (prop === 'computer_panel_state') return (...args) => { window.__calls.push(prop); window.__args.push([prop, args]); return Promise.resolve(JSON.stringify(window.__cu_state)); };
    if (prop === 'computer_panel_open') return (...args) => { window.__calls.push(prop); window.__args.push([prop, args]); window.__cu_opened.push(args[0]); return Promise.resolve('{"ok":true}'); };
    if (prop === 'computer_permissions_grant') return (...args) => { window.__calls.push(prop); window.__args.push([prop, args]); return Promise.resolve(JSON.stringify(window.__cu_grant)); };
    if (prop === 'computer_permissions_relaunch') return (...args) => { window.__calls.push(prop); window.__args.push([prop, args]); return Promise.resolve(JSON.stringify(window.__cu_relaunch)); };
    return base[prop];
  } });
}
"""


def new_page(browser, errors, lang="zh-TW", settings=None, platform="MacIntel", state=READY, width=1280, height=900, scale=1):
    cfg = copy.deepcopy(H.CFG)
    cfg["settings"] = {k: v for k, v in cfg["settings"].items() if k not in ("experimental_computer_use", "computer_use")}
    cfg["settings"].update({"language": lang, "ui_style": "cli"})
    cfg["settings"].update(settings or {})
    H.CFG = cfg
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=scale)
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
    page.wait_for_function("window.SFComputerUse && window.__sfHost && Object.keys(window.__sfHost.sessions()).length >= 3", timeout=20000)
    page.wait_for_timeout(600)


def open_advanced(page):
    page.click("#btn-settings")
    page.click('#settings-tabs-bar [data-tab="advanced"]')
    page.wait_for_timeout(300)


def calls(page, name):
    return H.calls(page, name)


def panel_text(page):
    return page.evaluate("(document.getElementById('sfcu-panel') || {}).innerText || ''")


def step_text(page, n):
    return page.evaluate("(n) => { const e = document.querySelector('#sfcu-panel .sfcu-step[data-step=\"' + n + '\"]'); return e ? e.innerText : ''; }", n)


def set_state(page, state, wait_for):
    page.evaluate("(s) => { window.__cu_state = s; }", state)
    page.click('#sfcu-panel [data-act="recheck"]')
    try:
        page.wait_for_function("(w) => document.getElementById('sfcu-panel').innerText.includes(w)", arg=wait_for, timeout=5000)
    except Exception:
        pass


def shot(page, name, engine, part="steps"):
    """The settings window: the switches at its top (part="top"), the whole warning box (part="warnings") or the three steps
    (part="steps") in view."""
    if engine != "chromium":
        return
    page.locator({"top": "#sfcu-flag", "warnings": "#sfcu-panel .sfcu-warn"}.get(part, "#sfcu-panel .sfcu-steps")).scroll_into_view_if_needed()
    if part == "steps":
        page.evaluate("document.querySelector('#sfcu-panel .sfcu-steps').scrollIntoView({block: 'start'})")
    if part == "warnings":
        page.evaluate("document.querySelector('#sfcu-panel .sfcu-warn').scrollIntoView({block: 'center'})")
    page.wait_for_timeout(250)
    page.locator("#modal-settings .modal").screenshot(path=str(SHOTS / name))


# What the page may claim follows the residual list R1-R9 (design §9.7 item 6): nothing is blocked for good, and an AI
# that was misled is not something the tab check stops (it runs as the same account, like a deliberate attacker).
BAD_CLAIMS = re.compile(r"cannot be impersonated|can't be impersonated|impossible to impersonate|fully blocked|completely blocked|"
                        r"impersonation is blocked|完全擋|完全阻擋|無法冒充|不可能冒充|なりすましは完全|なりすましを防|"
                        r"(stops|blocks|stop|block)[^.]{0,40}misled AI|擋得住[^。；]{0,20}被誘導|防げる[^。]{0,30}だまされたAI|止められる[^。]{0,30}だまされた")


def run(browser, base, engine):
    shot_on = engine == "chromium"
    errors = []
    tag = f"[{engine}]"

    # ── off: nothing of the section, nothing asked ────────────────────────
    print(f"{tag} the experimental switch is off: a row in Advanced, no section, nothing asked")
    page = new_page(browser, errors)
    start(page, base)
    open_advanced(page)
    row = page.evaluate("""() => { const b = document.getElementById('setting-experimental-computer-use'); if (!b) return null; const r = b.closest('.sx-row');
        return {on: b.classList.contains('on'), aria: b.getAttribute('aria-checked'), guide: b.dataset.guide, label: r.querySelector('.sx-label').textContent,
                hint: r.querySelector('.sx-hint').textContent, inAdvanced: !!b.closest('#settings-panel-advanced'), vis: r.getBoundingClientRect().height > 0}; }""")
    check("the row is in Settings → Advanced, off, worded 「操作這台電腦（實驗性）」 and carries data-guide=computer-use",
          row and row["inAdvanced"] and row["vis"] and not row["on"] and row["aria"] == "false" and row["label"] == "操作這台電腦（實驗性）" and row["guide"] == "computer-use", row)
    check("the hint says it is off by default and macOS only", row and "預設關閉" in row["hint"] and "macOS" in row["hint"], row)
    check("the section is not on the page", page.evaluate("!document.getElementById('sfcu-panel')"))
    page.wait_for_timeout(1300)
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(300)
    check("no computer_panel_* call while the section is hidden (not at start, not on focus)", not any(c.startswith("computer_panel_") for c in page.evaluate("window.__calls")),
          [c for c in page.evaluate("window.__calls") if c.startswith("computer_panel_")])
    page.close()

    print(f"{tag} not a Mac: no row, no section, even with the flag set")
    for plat in ("Linux x86_64",):
        page = new_page(browser, errors, platform=plat, settings={"experimental_computer_use": True})
        start(page, base)
        open_advanced(page)
        check(f"{plat}: no row and no section, no call", page.evaluate("!document.getElementById('sfcu-flag') && !document.getElementById('sfcu-panel')")
              and calls(page, "computer_panel_state") == 0)
        page.close()

    print(f"{tag} Windows: the same section without the permissions, with the win_* names")
    for state, want in ((dict(READY, accessibility=True, screen_recording=True), "準備好"), (dict(READY, installed=False, helper="not_running", build_cmd="powershell build"), "先完成步驟 1"),
                        (dict(READY, stop_key_ok=False), "Ctrl+Alt+Esc 被別的程式占用")):
        page = new_page(browser, errors, platform="Win32", state=state, settings={"experimental_computer_use": True, "computer_use": {"enabled": True}})
        start(page, base)
        open_advanced(page)
        page.wait_for_function("window.__calls.filter(c => c === 'computer_panel_state').length >= 1", timeout=5000)
        page.wait_for_timeout(200)
        text = page.inner_text("#sfcu-panel")
        check(f"Windows: {want}", want in text and page.evaluate("document.querySelectorAll('#sfcu-panel .sfcu-step').length") == 2
              and not page.evaluate("!!document.querySelector('#sfcu-panel [data-pane], #sfcu-panel [data-act=grant]')")
              and "win_status" in text and "mac_" not in text and "Option" not in text and "macOS" not in text and "tmux" not in text, text)
        page.close()

    # ── the flag switch ───────────────────────────────────────────────────
    print(f"{tag} the experimental switch saves the flag, other settings kept")
    page = new_page(browser, errors, settings={"computer_use": {"enabled": False, "keep": "me"}})
    start(page, base)
    open_advanced(page)
    before = page.evaluate("JSON.parse(JSON.stringify(window.__cfg.settings))")
    page.click("#setting-experimental-computer-use")
    page.wait_for_selector("#sfcu-panel", timeout=5000)
    page.wait_for_function("window.__calls.filter(c => c === 'computer_panel_state').length >= 1", timeout=5000)
    after = page.evaluate("window.__cfg.settings")
    check("experimental_computer_use is saved true and nothing else changed", after.get("experimental_computer_use") is True
          and {k: v for k, v in after.items() if k != "experimental_computer_use"} == before, (before, after))
    check("the section appears, and the state was asked once for it", page.evaluate("!!document.getElementById('sfcu-panel')") and calls(page, "computer_panel_state") == 1, calls(page, "computer_panel_state"))

    # ── the section's own switch ──────────────────────────────────────────
    print(f"{tag} the section's switch saves computer_use.enabled")
    sw = page.evaluate("(() => { const b = document.getElementById('setting-computer-use-enabled'); return {on: b.classList.contains('on'), aria: b.getAttribute('aria-checked')}; })()")
    check("it starts off", not sw["on"] and sw["aria"] == "false", sw)
    page.click("#setting-computer-use-enabled")
    page.wait_for_timeout(300)
    s1 = page.evaluate("window.__cfg.settings")
    check("on: computer_use.enabled true, the block's other key and every other setting kept",
          s1["computer_use"] == {"enabled": True, "keep": "me"} and s1.get("experimental_computer_use") is True and s1.get("language") == "zh-TW"
          and {k: v for k, v in s1.items() if k not in ("computer_use",)} == {k: v for k, v in after.items() if k not in ("computer_use",)}, s1)
    check("the switch shows on", page.evaluate("document.getElementById('setting-computer-use-enabled').classList.contains('on')"))
    page.click("#setting-computer-use-enabled")
    page.wait_for_timeout(300)
    check("off again: enabled false, the other key still there", page.evaluate("window.__cfg.settings.computer_use") == {"enabled": False, "keep": "me"})
    page.close()

    page = new_page(browser, errors, settings={"experimental_computer_use": True})
    start(page, base)
    open_advanced(page)
    page.wait_for_selector("#sfcu-panel")
    check("with no computer_use block at all the switch is off", not page.evaluate("document.getElementById('setting-computer-use-enabled').classList.contains('on')")
          and page.evaluate("window.__cfg.settings.computer_use") is None)
    page.click("#setting-computer-use-enabled")
    page.wait_for_timeout(300)
    check("turning it on makes the block {enabled: true}", page.evaluate("window.__cfg.settings.computer_use") == {"enabled": True})
    page.close()

    # ── the three steps ───────────────────────────────────────────────────
    print(f"{tag} the three steps, with faked helper answers")
    page = new_page(browser, errors, settings={"experimental_computer_use": True}, state=NOT_INSTALLED, scale=2 if shot_on else 1, height=900)
    start(page, base)
    open_advanced(page)
    page.wait_for_function("document.getElementById('sfcu-panel') && document.getElementById('sfcu-panel').innerText.includes('尚未安裝')", timeout=5000)
    s1_, s2_, s3_ = step_text(page, 1), step_text(page, 2), step_text(page, 3)
    cmd = page.evaluate("(document.querySelector('#sfcu-panel .sfcu-cmd') || {}).textContent")
    check("not installed: step 1 says so and shows the developer command as text", "尚未安裝" in s1_ and cmd == CMD and "簽章過的版本之後才會有" in s1_, (s1_, cmd))
    check("…the command is selectable text (not a button), and the page never runs a build", page.evaluate(
        "(() => { const c = document.querySelector('#sfcu-panel .sfcu-cmd'); return c.tagName !== 'BUTTON' && getComputedStyle(c).userSelect !== 'none'; })()"))
    check("…step 2 says it cannot read the permissions yet; step 3 says to finish 1 and 2", s2_.count("要等輔助程式執行後才讀得到") == 2 and "先完成步驟 1 和 2" in s3_, (s2_, s3_))
    check("…step 2 names the helper, not ShellBot and not tmux", "給「ShellBot Computer」的權限（不是給 ShellBot，也不是給 tmux）" in s2_, s2_)
    check("…step 3 tells the person what to ask an AI tab", "用 mac_status 看看操作電腦的狀態" in s3_, s3_)
    if shot_on:
        shot(page, "computer-use-settings-not-installed-zh.png", engine)
        shot(page, "computer-use-settings-top-zh.png", engine, "top")
        shot(page, "computer-use-settings-warnings-zh.png", engine, "warnings")
    set_state(page, NOT_RUNNING, "未啟動")
    s1_, s2_ = step_text(page, 1), step_text(page, 2)
    check("installed, not running: step 1 installed, step 2 「未啟動（第一次有 AI 用到時會自動開）」, the command is gone",
          "已安裝" in s1_ and "未啟動（第一次有 AI 用到時會自動開）" in s2_ and page.evaluate("!document.querySelector('#sfcu-panel .sfcu-cmd')"), (s1_, s2_))
    set_state(page, MISSING, "還沒允許")
    s2_, s3_ = step_text(page, 2), step_text(page, 3)
    check("running, permissions missing: both lines say 「還沒允許」 in red, step 3 not ready",
          "輔助使用: 還沒允許" in s2_ and "螢幕錄製: 還沒允許" in s2_ and "執行中" in s2_ and "先完成步驟 1 和 2" in s3_
          and page.evaluate("document.querySelectorAll('#sfcu-panel .sfcu-st.bad').length") == 2, (s2_, s3_))
    page.evaluate("window.__cu_state = Object.assign({}, window.__cu_state, {accessibility: true})")
    page.click('#sfcu-panel [data-act="recheck"]')
    page.wait_for_function("document.getElementById('sfcu-panel').innerText.includes('輔助使用: 已允許')", timeout=5000)
    check("one permission given: it shows allowed, the other still not", "螢幕錄製: 還沒允許" in step_text(page, 2) and "輔助使用: 已允許" in step_text(page, 2))
    set_state(page, READY, "上面的開關還沒開")
    s2_, s3_ = step_text(page, 2), step_text(page, 3)
    step3_badge = "document.querySelector('#sfcu-panel [data-step=\"3\"] .sfcu-st').className"
    check("test_step3_not_ready_while_switch_off: both allowed but the section's switch off: step 3 says the switch is off, not ready, not green",
          "輔助使用: 已允許" in s2_ and "螢幕錄製: 已允許" in s2_ and "上面的開關還沒開" in s3_ and "準備好了" not in s3_
          and "上面的開關還沒打開" in s3_ and " ok" not in page.evaluate(step3_badge), (s2_, s3_, page.evaluate(step3_badge)))
    if shot_on:
        shot(page, "computer-use-settings-ready-zh.png", engine)
    page.click("#setting-computer-use-enabled")
    page.wait_for_timeout(300)
    s3_ = step_text(page, 3)
    check("test_step3_ready_only_with_both_switches: switch on: step 3 says ready in green, and the 'switch is off' note goes",
          "準備好了" in s3_ and "上面的開關還沒" not in s3_ and page.evaluate(step3_badge).endswith(" ok"), (s3_, page.evaluate(step3_badge)))
    if shot_on:
        shot(page, "computer-use-settings-ready-on-zh.png", engine)
    set_state(page, {"ok": True, "supported": True, "installed": True, "helper": "error", "build_cmd": CMD}, "沒有回應")
    check("a helper that did not answer is said so, nothing is claimed about the permissions", "它沒有回應，請稍後再試一次。" in step_text(page, 2)
          and "要等輔助程式執行後才讀得到" in step_text(page, 2), step_text(page, 2))

    # ── the pane buttons ──────────────────────────────────────────────────
    print(f"{tag} the pane buttons open the two panes and nothing else")
    n0 = len(page.evaluate("window.__calls"))
    page.click('#sfcu-panel [data-pane="accessibility"]')
    page.click('#sfcu-panel [data-pane="screen_recording"]')
    page.wait_for_timeout(300)
    made = page.evaluate("(n) => window.__args.slice(n)", n0)
    ours = [c for c in made if "computer" in c[0] or re.search(r"open|url|build|start|helper|launch|run", c[0])]       # the page's own polling goes on in between
    check("exactly two calls of the section's, computer_panel_open('accessibility') and computer_panel_open('screen_recording'), no opener among the rest",
          ours == [["computer_panel_open", ["accessibility"]], ["computer_panel_open", ["screen_recording"]]], made)
    check("page.__cu_opened holds those two ids and no URL", page.evaluate("window.__cu_opened") == ["accessibility", "screen_recording"])
    labels = page.evaluate("[...document.querySelectorAll('#sfcu-panel [data-pane]')].map(b => b.textContent)")
    check("the buttons are worded 打開輔助使用設定 and 打開螢幕錄製設定", labels == ["打開輔助使用設定", "打開螢幕錄製設定"], labels)
    check("no other opener was called (open_url, open_local_file) by anything of the section",
          not any(c in ("open_url", "open_local_file", "open_path") for c in page.evaluate("window.__calls")))

    # ── the live switch and the two permission buttons ────────────────────
    print(f"{tag} the live switch, and Grant permissions / Recheck")
    check("test_permissions_buttons_only_on_click: nothing called the two permission doors so far",
          calls(page, "computer_permissions_grant") == 0 and calls(page, "computer_permissions_relaunch") == 0)
    lv = page.evaluate("""() => { const b = document.getElementById('setting-computer-use-live'); if (!b) return null;
        const r = b.closest('.sfcu-live'); return {on: b.classList.contains('on'), aria: b.getAttribute('aria-checked'), guide: b.dataset.guide,
        label: r.querySelector('.sx-label').textContent, hint: r.querySelector('.sx-hint').textContent}; }""")
    check("the Live view switch is in the section, off by default, worded 「即時畫面（實驗性）」, no guide mark of its own (the row exists only "
          "while the section shows; the entry \"computer-use\" describes it)",
          lv and not lv["on"] and lv["aria"] == "false" and lv["label"] == "即時畫面（實驗性）" and not lv["guide"], lv)
    check("its hint says one Allow per session is enough, important actions still ask, the stop key, off by default",
          lv and "按一次允許" in lv["hint"] and "重要動作照樣會問你" in lv["hint"] and "Ctrl+Option+Esc" in lv["hint"] and "預設關閉" in lv["hint"], lv)
    before = page.evaluate("JSON.parse(JSON.stringify(window.__cfg.settings))")
    page.click("#setting-computer-use-live")
    page.wait_for_timeout(300)
    s_live = page.evaluate("window.__cfg.settings")
    check("on: computer_use.live true, enabled and every other setting kept",
          s_live["computer_use"] == dict(before["computer_use"], live=True) and {k: v for k, v in s_live.items() if k != "computer_use"} == {k: v for k, v in before.items() if k != "computer_use"}, s_live["computer_use"])
    check("the switch shows on", page.evaluate("document.getElementById('setting-computer-use-live').classList.contains('on')"))
    if shot_on:
        shot(page, "computer-use-settings-live-zh.png", engine, "top")
    page.click("#setting-computer-use-live")
    page.wait_for_timeout(300)
    check("off again: live false", page.evaluate("window.__cfg.settings.computer_use.live") is False)

    # ── the two visual-effect switches: on unless saved as false, saved next to the other keys, each its own ─────────────
    print(f"{tag} the two visual-effect switches")
    fx = page.evaluate("""() => ['cursor', 'screen'].map(k => { const b = document.getElementById('setting-computer-use-fx-' + k); if (!b) return null;
        const r = b.closest('.sfcu-fx'); return {on: b.classList.contains('on'), aria: b.getAttribute('aria-checked'), label: r.querySelector('.sx-label').textContent,
        hint: r.querySelector('.sx-hint').textContent, role: b.getAttribute('role')}; })""")
    check("both switches are in the section, ON by default (nothing saved), worded 指標光暈 / 螢幕邊緣光框, role switch",
          all(fx) and all(f["on"] and f["aria"] == "true" and f["role"] == "switch" for f in fx) and fx[0]["label"] == "指標光暈" and fx[1]["label"] == "螢幕邊緣光框", fx)
    check("the hints say it is only a visual effect, how long the glow stays, and that the frame does not cover content",
          fx[0] and "1.5 秒" in fx[0]["hint"] and "只是視覺效果" in fx[0]["hint"] and "不會蓋住內容" in fx[1]["hint"] and "只是視覺效果" in fx[1]["hint"], fx)
    base_cu = page.evaluate("JSON.parse(JSON.stringify(window.__cfg.settings.computer_use))")
    state_calls = calls(page, "computer_panel_state")
    page.click("#setting-computer-use-fx-cursor")
    page.wait_for_timeout(300)
    cu1 = page.evaluate("window.__cfg.settings.computer_use")
    check("cursor off: fx_cursor false saved, fx_screen untouched, the other computer_use keys and all other settings kept",
          cu1 == dict(base_cu, fx_cursor=False) and {k: v for k, v in page.evaluate("window.__cfg.settings").items() if k != "computer_use"} == {k: v for k, v in before.items() if k != "computer_use"}, cu1)
    check("the cursor switch shows off, the screen switch still on",
          page.evaluate("[document.getElementById('setting-computer-use-fx-cursor').classList.contains('on'), document.getElementById('setting-computer-use-fx-screen').classList.contains('on')]") == [False, True])
    check("a click asks Python for the state once more (the helper learns the switch from that request), nothing else of the section is called",
          calls(page, "computer_panel_state") == state_calls + 1, (state_calls, calls(page, "computer_panel_state")))
    page.click("#setting-computer-use-fx-screen")
    page.wait_for_timeout(300)
    cu2 = page.evaluate("window.__cfg.settings.computer_use")
    check("screen off too: both false, nothing else changed", cu2 == dict(base_cu, fx_cursor=False, fx_screen=False), cu2)
    if shot_on:
        shot(page, "computer-use-settings-fx-off-zh.png", engine, "top")
    page.click("#setting-computer-use-fx-cursor")
    page.click("#setting-computer-use-fx-screen")
    page.wait_for_timeout(300)
    cu3 = page.evaluate("window.__cfg.settings.computer_use")
    check("both back on: saved as true, the switches show on", cu3 == dict(base_cu, fx_cursor=True, fx_screen=True)
          and page.evaluate("document.getElementById('setting-computer-use-fx-cursor').classList.contains('on') && document.getElementById('setting-computer-use-fx-screen').classList.contains('on')"), cu3)
    if shot_on:
        shot(page, "computer-use-settings-fx-on-zh.png", engine, "top")
    set_state(page, MISSING, "還沒允許")
    check("before Grant permissions: the button is there, Recheck is not, and no note",
          page.evaluate("!!document.querySelector('#sfcu-panel [data-act=\"grant\"]:not([disabled])')") and page.evaluate("!document.querySelector('#sfcu-panel [data-act=\"relaunch\"]')")
          and page.evaluate("!document.querySelector('#sfcu-panel .sfcu-permnote')"))
    check("the button's text says what it does, once, in the person's words", "授予權限" in step_text(page, 2) and "只在你按下時才向 macOS 要求一次" in step_text(page, 2), step_text(page, 2))
    page.click('#sfcu-panel [data-act="grant"]')
    page.wait_for_function("document.querySelector('#sfcu-panel .sfcu-permnote') && document.querySelector('#sfcu-panel .sfcu-permnote').innerText.includes('重新確認權限')", timeout=5000)
    check("Grant permissions called the door once; the note says switch on both lists and press Recheck; Recheck appears",
          calls(page, "computer_permissions_grant") == 1 and "在兩個清單（輔助使用、螢幕錄製）裡都把「ShellBot Computer」打開" in step_text(page, 2)
          and page.evaluate("!!document.querySelector('#sfcu-panel [data-act=\"relaunch\"]')") and calls(page, "computer_permissions_relaunch") == 0, step_text(page, 2))
    if shot_on:
        shot(page, "computer-use-settings-granted-zh.png", engine)
    page.evaluate("window.__cu_state = Object.assign({}, window.__cu_state, {accessibility: true, screen_recording: true})")
    page.wait_for_function("document.getElementById('sfcu-panel').innerText.includes('輔助使用: 已允許')", timeout=6500)
    check("after Grant the state is read by itself every few seconds (no click): the page shows what the person switched on", "螢幕錄製: 已允許" in step_text(page, 2), step_text(page, 2))
    page.evaluate("window.__cu_state = Object.assign({}, window.__cu_state, {accessibility: false, screen_recording: false})")
    page.evaluate("window.__cu_relaunch = {ok: false, code: 'busy'}")
    page.click('#sfcu-panel [data-act="relaunch"]')
    page.wait_for_function("document.querySelector('#sfcu-panel .sfcu-permnote').innerText.includes('還有 session')", timeout=5000)
    check("Recheck while a session is open: busy is said in words, nothing else changed", calls(page, "computer_permissions_relaunch") == 1 and "Ctrl+Option+Esc" in step_text(page, 2)
          and page.evaluate("!!document.querySelector('#sfcu-panel [data-act=\"relaunch\"]')"))
    page.evaluate("window.__cu_relaunch = {ok: true, state: %s}" % json.dumps(READY))
    page.click('#sfcu-panel [data-act="relaunch"]')
    page.wait_for_function("document.querySelector('#sfcu-panel .sfcu-permnote') && document.querySelector('#sfcu-panel .sfcu-permnote').innerText.includes('兩個權限都已允許')", timeout=5000)
    check("Recheck with the helper restarted: the new state is shown (both allowed), the note says so, Recheck goes",
          calls(page, "computer_permissions_relaunch") == 2 and "輔助使用: 已允許" in step_text(page, 2) and "螢幕錄製: 已允許" in step_text(page, 2)
          and page.evaluate("!document.querySelector('#sfcu-panel [data-act=\"relaunch\"]')"), step_text(page, 2))
    for code, word in (("off", "請先打開上面的兩個開關"), ("rate_limited", "等 20 秒"), ("not_started", "沒有啟動"), ("tccutil_failed", "自己在兩個清單裡")):
        page.evaluate("(c) => { window.__cu_grant = {ok: false, code: c}; }", code)
        page.click('#sfcu-panel [data-act="grant"]')
        page.wait_for_function("(w) => (document.querySelector('#sfcu-panel .sfcu-permnote') || {innerText: ''}).innerText.includes(w)", arg=word, timeout=5000)
        check(f"Grant permissions answered {code}: said in words, in red", page.evaluate("document.querySelector('#sfcu-panel .sfcu-permnote').classList.contains('bad')"))
    page.evaluate("window.__cu_grant = {ok: true, status: 'requested'}")
    set_state(page, READY, "準備好了")

    # ── when the state is asked ───────────────────────────────────────────
    print(f"{tag} the state is asked once per trigger")
    page.evaluate("window.__cu_state = Object.assign({}, window.__cu_state, {helper: 'running'})")
    page.wait_for_timeout(1200)
    c0 = calls(page, "computer_panel_state")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(400)
    c1 = calls(page, "computer_panel_state")
    page.evaluate("window.dispatchEvent(new Event('focus')); window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(300)
    c2 = calls(page, "computer_panel_state")
    check("the window's focus asks once; focus again within a second asks nothing more", c1 == c0 + 1 and c2 == c1, (c0, c1, c2))
    page.click('#sfcu-panel [data-act="recheck"]')
    page.wait_for_timeout(300)
    check("the 重新檢查 button asks once, whenever pressed", calls(page, "computer_panel_state") == c2 + 1)
    page.click('#settings-tabs-bar [data-tab="general"]')
    page.wait_for_timeout(1300)
    c3 = calls(page, "computer_panel_state")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(300)
    check("another Settings tab open (the section hidden): a focus asks nothing", calls(page, "computer_panel_state") == c3)
    page.click('#settings-tabs-bar [data-tab="advanced"]')
    page.wait_for_timeout(500)
    check("back on Advanced the section is visible again and asks once", calls(page, "computer_panel_state") == c3 + 1, (c3, calls(page, "computer_panel_state")))
    check("nothing the section does can start the helper: the only calls are the two named ones",
          {c for c in page.evaluate("window.__calls") if "computer" in c or "helper" in c}
          == {"computer_panel_state", "computer_panel_open", "computer_permissions_grant", "computer_permissions_relaunch"})
    page.close()

    # ── the words ─────────────────────────────────────────────────────────
    print(f"{tag} the warnings, in three languages")
    texts = {}
    for lang in ("zh-TW", "en", "ja"):
        page = new_page(browser, errors, lang=lang, settings={"experimental_computer_use": True}, state=NOT_RUNNING, scale=2 if shot_on else 1, height=900)
        start(page, base)
        open_advanced(page)
        page.wait_for_selector("#sfcu-panel .sfcu-warn li")
        page.wait_for_timeout(400)
        warn = page.evaluate("[...document.querySelectorAll('#sfcu-panel .sfcu-warn li')].map(l => l.textContent)")
        full = page.evaluate("document.getElementById('sfcu-flag').innerText + '\\n' + document.getElementById('sfcu-panel').innerText")
        texts[lang] = (warn, full)
        if lang != "zh-TW" and shot_on:
            shot(page, f"computer-use-settings-{'ja' if lang == 'ja' else 'en'}.png", engine)
            shot(page, f"computer-use-settings-top-{'ja' if lang == 'ja' else 'en'}.png", engine, "top")
            shot(page, f"computer-use-settings-warnings-{'ja' if lang == 'ja' else 'en'}.png", engine, "warnings")
        page.close()
    zh, en, ja = texts["zh-TW"][0], texts["en"][0], texts["ja"][0]
    check("six warnings in each language", len(zh) == len(en) == len(ja) == 6, (len(zh), len(en), len(ja)))
    check("zh: provider named, cannot turn off, hard check vs label, the two gaps, the last line",
          "Anthropic、OpenAI、xAI" in zh[0] and "沒辦法關掉" in zh[1] and "對 pi 和 opencode 只是標示" in zh[2] and "冒用 ShellBot 識別碼的假 App" in zh[3]
          and "被改過的安裝檔" in zh[3] and "一般的冒用" in zh[4] and "被誘導、照著攻擊步驟做的 AI 也算在內" in zh[4] and "親手按" in zh[4]
          and "點下去前才移開" in zh[5], zh)
    check("en: the same six", "Anthropic, OpenAI, xAI" in en[0] and "You cannot turn that off" in en[1] and "For pi and opencode it is only a label" in en[2]
          and "a fake app that uses ShellBot's identifier" in en[3] and "an edited install" in en[3] and "can still use the known gaps" in en[4]
          and "misled into following attack steps counts as one" in en[4] and "by hand" in en[4] and "just before your click" in en[5], en)
    check("ja: translated (no English sentence left, and not the English text)", all(a != b for a, b in zip(ja, en)) and not any(re.search(r"[A-Za-z]{4,} [a-z]{3,} [a-z]{3,}", w.replace("ShellBot Computer", "")) for w in ja)
          and "Anthropic、OpenAI、xAI" in ja[0] and "最後の砦" in ja[4] and "だまされて" in ja[4] and "直前" in ja[5] and "pi" in ja[2], ja)
    for lang in ("zh-TW", "en", "ja"):
        full = texts[lang][1]
        check(f"{lang}: test_page_claims_follow_the_residual_list: nothing says impersonation or a misled AI is blocked",
              not BAD_CLAIMS.search(full), BAD_CLAIMS.findall(full))
    check("ja: the section's own words are Japanese (step titles, buttons)", "ヘルパーをインストールする" in texts["ja"][1] and "アクセシビリティの設定を開く" in texts["ja"][1]
          and "操作這台電腦" not in texts["ja"][1], texts["ja"][1][:300])
    check("en: the section's own words", "1. The helper is installed" in texts["en"][1] and "Open the Screen Recording settings" in texts["en"][1]
          and "Not running (it starts by itself the first time an AI needs it)" in texts["en"][1], texts["en"][1][:300])
    check("the live switch and the permission button are worded in all three languages", "Live view (experimental)" in texts["en"][1] and "Grant permissions" in texts["en"][1]
          and "即時畫面（實驗性）" in texts["zh-TW"][1] and "授予權限" in texts["zh-TW"][1] and "ライブ画面（試験的）" in texts["ja"][1] and "権限を付与" in texts["ja"][1], texts["ja"][1][:600])
    check("the two effect switches are worded in all three languages",
          "Glow around the pointer" in texts["en"][1] and "Frame around the screen" in texts["en"][1] and "指標光暈" in texts["zh-TW"][1]
          and "螢幕邊緣光框" in texts["zh-TW"][1] and "ポインターの光" in texts["ja"][1] and "画面の縁の光のフレーム" in texts["ja"][1], texts["ja"][1][:900])
    check("the enable switch's hint says it is a convenience, not a lock (zh, en)", "它不是鎖" in texts["zh-TW"][1] and "It is not a lock" in texts["en"][1])

    check(f"{tag} no page error or console error", not errors, errors[:5])


SHOTS.mkdir(exist_ok=True)
srv = H.serve()
base = f"http://127.0.0.1:{srv.server_port}"
with sync_playwright() as pw:
    try:
        for engine in ("chromium", "webkit"):
            try:
                browser = getattr(pw, engine).launch()
            except Exception as e:                       # webkit is optional: `playwright install webkit`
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
