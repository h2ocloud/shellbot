#!/usr/bin/env python3
"""A tab whose tmux session is gone, in the real page with a stand-in Python side.

  - the tab stays in the tab bar, marked Disconnected (zh-TW: 已斷線, ja: 切断)
  - its terminal carries a banner with Reconnect; Reconnect calls reconnect_session for that tab
  - once the backend lists it as connected again, the mark and the banner go
  - in the chat view the same banner shows over the chat
Chromium only. Demo data only. Screenshots: qa-shots/tmux-disconnected-*.png.
Needs playwright; SKIP without it. Run: .venv/bin/python tests_tmux_disconnected_ui.py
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
        print(f"  [FAIL] {name}  {detail}")


try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP  tests_tmux_disconnected_ui.py (no playwright)")
    sys.exit(0)

SESSIONS = [{"sid": "s801", "cmd": "claude", "alive": True, "label": "writer"},
            {"sid": "s802", "cmd": "claude", "alive": False, "disconnected": True, "label": "research"}]


def stub(language, style="terminal"):
    cfg = {"settings": {"language": language, "sidebar_open": False, "ui_style": style},
           "presets": [{"name": "Claude", "cmd": "claude", "icon": "C"}], "agent_roster": {}}
    return """
window.__calls = []; window.__cfg = %s; window.__sessions = %s;
const R = v => Promise.resolve(typeof v === 'string' ? v : JSON.stringify(v));
window.pywebview = { api: new Proxy({}, { get: (t, prop) => {
  if (prop === 'then') return undefined;
  return (...args) => {
    switch (prop) {
      case 'get_config': return R(window.__cfg);
      case 'list_sessions': return R(window.__sessions);
      case 'get_active_tab': return R({sid: 's802'});
      case 'read_output': case 'plugin_sidebar_badges': return R('');
      case 'preset_groups': return R([]);
      case 'reconnect_session':
        window.__calls.push(['reconnect_session', args[0]]);
        window.__sessions = window.__sessions.map(s => s.sid === args[0] ? {sid: s.sid, cmd: s.cmd, alive: true, label: s.label} : s);
        return R({success: true, sid: args[0]});
      default: return R('{}');
    }
  };
}})};
""" % (json.dumps(cfg), json.dumps(SESSIONS))


def open_page(browser, language, style="terminal"):
    page = browser.new_page(viewport={"width": 1100, "height": 640})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(stub(language, style))
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_selector('.tab[data-sid="s802"]', timeout=20000, state="attached")
    try:                                   # the start-up restore marks it once the tab exists
        page.wait_for_selector('.tab[data-sid="s802"].disconnected', timeout=8000, state="attached")
    except Exception:
        pass                               # the checks below say what is missing
    page.wait_for_timeout(300)
    return page, errors


with sync_playwright() as pw:
    try:
        browser = pw.chromium.launch()
    except Exception as e:
        print(f"SKIP  chromium: {str(e).splitlines()[0][:80]}")
        sys.exit(0)
    try:
        (HERE / "qa-shots").mkdir(exist_ok=True)
        print("zh-TW")
        page, errors = open_page(browser, "zh-TW")
        tab = page.locator('.tab[data-sid="s802"]')
        check("the disconnected tab stays in the tab bar, marked 已斷線",
              "disconnected" in (tab.get_attribute("class") or "") and "已斷線" in tab.inner_text(), tab.inner_text())
        check("the live tab is not marked",
              "disconnected" not in (page.locator('.tab[data-sid="s801"]').get_attribute("class") or ""))
        tab.click()
        page.wait_for_timeout(300)
        banner = page.locator(".disc-banner")
        check("its terminal has the banner with 重新連線", banner.count() == 1 and banner.first.is_visible()
              and "重新連線" in banner.first.inner_text() and "tmux session" in banner.first.inner_text(),
              banner.count() and banner.first.inner_text())
        page.screenshot(path=str(HERE / "qa-shots" / "tmux-disconnected-1-zh.png"))
        page.click(".disc-banner .disc-reconnect")
        page.wait_for_timeout(2500)                     # the reconnect answer, then the 1.5 s sync
        check("Reconnect calls reconnect_session for that tab",
              ["reconnect_session", "s802"] in page.evaluate("window.__calls"), page.evaluate("window.__calls"))
        check("once connected again, the mark and the banner go",
              page.locator(".disc-banner").count() == 0
              and "disconnected" not in (page.locator('.tab[data-sid="s802"]').get_attribute("class") or ""))
        page.screenshot(path=str(HERE / "qa-shots" / "tmux-disconnected-2-reconnected.png"))
        check("no page errors (zh-TW)", not errors, errors)
        page.close()

        print("chat view")
        page, errors = open_page(browser, "zh-TW", style="chat")
        check("the banner shows over the chat view too", page.locator("#disc-banner").is_visible())
        page.screenshot(path=str(HERE / "qa-shots" / "tmux-disconnected-4-chat.png"))
        page.click("#disc-banner .disc-reconnect")
        page.wait_for_timeout(2500)
        check("its Reconnect calls reconnect_session",
              ["reconnect_session", "s802"] in page.evaluate("window.__calls"), page.evaluate("window.__calls"))
        check("no page errors (chat view)", not errors, errors)
        page.close()

        for language, word, button in (("en", "Disconnected", "Reconnect"), ("ja", "切断", "再接続")):
            print(language)
            page, errors = open_page(browser, language)
            tab = page.locator('.tab[data-sid="s802"]')
            tab.click()
            page.wait_for_timeout(300)
            text = page.locator(".disc-banner").first.inner_text() if page.locator(".disc-banner").count() else ""
            check(f"{language}: the tab and the banner speak the desktop's language",
                  word in tab.inner_text() and button in text, (tab.inner_text(), text))
            if language == "ja":
                page.screenshot(path=str(HERE / "qa-shots" / "tmux-disconnected-3-ja.png"))
            check(f"no page errors ({language})", not errors, errors)
            page.close()
    finally:
        browser.close()

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
