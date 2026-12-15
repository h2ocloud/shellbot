#!/usr/bin/env python3
"""The desktop says so when Apple refuses the push key: one warning line under the paired phones (sidebar,
"Mobile devices"), in Chinese, English and Japanese, in Chromium and WebKit.

  - the line shows while /link status carries push_key_blocked (Apple's reason), also while the phones are folded
  - it is the same sentence the phone gets from /link/push/status, with Apple's reason in it
  - it never names a key id, team id, key path or topic (the page is never given them)
  - it is absent when nothing is blocked, and when no phone is paired
  - it appears and goes away by itself while the page is open (a send being refused raises no link event)
Demo data only. Run: SHELLFRAME_TEST_ROOT=$(mktemp -d) .venv/bin/python tests_push_blocked_ui.py
Screenshots: qa-shots/push-key-blocked-{zh,en}-{chromium,webkit}.png
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
SHOTS = HERE / "qa-shots"
passed = failed = 0

ZH = "推播 key 不能用（Apple：TopicDisallowed）：請到 Apple 後台換一把能推這個 App 的 key，再重跑 sfctl push-setup"
EN = ("The push key cannot be used (Apple: TopicDisallowed): get a key that can push this app from the "
      "Apple developer site, then run sfctl push-setup again")
JA_HEAD = "プッシュ通知のキーが使えません（Apple：TopicDisallowed）"
SECRETS = ("DEMOKEY001", "DEMOTEAM01", "AuthKey_DEMO000001.p8", "com.example.demo")


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


PEERS = [
    {"id": "mac1", "name": "示範桌機", "host": "198.51.100.7", "port": 8767, "reachable": True, "can_control": True, "mode": "duplex"},
    {"id": "ph1", "name": "示範手機", "host": "", "port": 0, "reachable": True, "can_control": True, "mode": "duplex", "kind": "ios"},
    {"id": "tb1", "name": "示範平板", "host": "", "port": 0, "reachable": False, "can_control": True, "mode": "duplex", "kind": "ios"},
]
LOCAL = [{"sid": "s101", "cmd": "claude", "alive": True, "label": "本機分頁", "bridge_enabled": True}]

STUB = """
window.__cfg = %s; window.__sessions = %s; window.__link = %s;
const R = v => Promise.resolve(typeof v === 'string' ? v : JSON.stringify(v));
window.pywebview = { api: new Proxy({}, { get: (t, prop) => {
  if (prop === 'then') return undefined;
  return (...args) => {
    switch (prop) {
      case 'get_config': return R(window.__cfg);
      case 'list_sessions': return R(window.__sessions);
      case 'get_active_tab': return R({sid: 's101'});
      case 'read_output': case 'plugin_sidebar_badges': return R('');
      case 'link_status': return R(window.__link);
      default: return R('{}');
    }
  };
}})};
"""


def stub(lang, peers, reason):
    cfg = {"settings": {"language": lang, "sidebar_open": True}, "presets": [{"name": "Claude", "cmd": "claude", "icon": "C"}],
           "agent_roster": {}}
    link = {"enabled": True, "peers": peers, "push_key_blocked": reason}
    return STUB % (json.dumps(cfg, ensure_ascii=False), json.dumps(LOCAL, ensure_ascii=False),
                   json.dumps(link, ensure_ascii=False))


def open_page(browser, errors, lang, peers=PEERS, reason="TopicDisallowed"):
    page = browser.new_page(viewport={"width": 380, "height": 640}, device_scale_factor=2)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("window.SF_PUSH_POLL_MS = 300;" + stub(lang, peers, reason))
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function("document.querySelectorAll('#sidebar-sessions .sb-mobile-head').length === 1"
                           " || document.querySelectorAll('#sidebar-sessions .sb-peer-head').length >= 1", timeout=30000)
    page.wait_for_timeout(400)
    return page


def run(browser, engine):
    errors = []
    print(f"{engine}")
    for lang, want in (("zh-TW", ZH), ("en", EN)):
        tag = "zh" if lang == "zh-TW" else "en"
        page = open_page(browser, errors, lang)
        warn = page.locator("#sidebar-sessions .sb-push-blocked")
        text = warn.inner_text() if warn.count() else ""
        check(f"[{tag}] one warning line under the phones, the sentence the phone gets", warn.count() == 1 and text == want, text)
        check(f"[{tag}] it shows although the phones are folded",
              page.locator("#sidebar-sessions .sb-mobile-row").count() == 0 and warn.is_visible())
        check(f"[{tag}] it follows the phones' row", page.evaluate(
            "document.querySelector('.sb-push-blocked').previousElementSibling.classList.contains('sb-mobile-head')"))
        check(f"[{tag}] it holds no key id, team id, key path or topic",
              not any(x in text for x in SECRETS) and not any(x in page.content() for x in SECRETS))
        color = page.evaluate("getComputedStyle(document.querySelector('.sb-push-blocked')).color")
        check(f"[{tag}] it is the warning colour, not the dim hint colour", color == "rgb(224, 175, 104)", color)
        fits = page.evaluate("(() => { const e = document.querySelector('.sb-push-blocked'); return e.scrollWidth <= e.clientWidth + 1; })()")
        check(f"[{tag}] it wraps inside the sidebar instead of running off it", fits)
        page.locator("#sidebar").screenshot(path=str(SHOTS / f"push-key-blocked-{tag}-{engine}.png"))
        page.close()
    page = open_page(browser, errors, "ja")
    text = page.locator("#sidebar-sessions .sb-push-blocked").inner_text()
    check("[ja] the Japanese sentence, with Apple's reason", text.startswith(JA_HEAD) and "sfctl push-setup" in text, text)
    page.close()
    page = open_page(browser, errors, "zh-TW", reason="")
    check("nothing blocked: no warning", page.locator("#sidebar-sessions .sb-push-blocked").count() == 0)
    page.close()
    page = open_page(browser, errors, "zh-TW", reason="")
    page.evaluate("window.__link = {...window.__link, push_key_blocked: 'BadEnvironmentKeyInToken'}")
    page.wait_for_selector("#sidebar-sessions .sb-push-blocked", timeout=5000)
    check("a refusal that happens while the page is open shows up by itself, with its own reason",
          "BadEnvironmentKeyInToken" in page.locator("#sidebar-sessions .sb-push-blocked").inner_text())
    page.evaluate("window.__link = {...window.__link, push_key_blocked: ''}")
    page.wait_for_function("document.querySelectorAll('#sidebar-sessions .sb-push-blocked').length === 0", timeout=5000)
    check("…and goes away by itself once push-setup (or a good send) clears it",
          page.locator("#sidebar-sessions .sb-push-blocked").count() == 0)
    page.close()
    page = open_page(browser, errors, "zh-TW", peers=PEERS[:1])
    check("blocked but no phone paired: no warning (there is nobody to tell)",
          page.locator("#sidebar-sessions .sb-push-blocked").count() == 0)
    page.close()
    check("no page errors", not errors, errors[:3])


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP  tests_push_blocked_ui.py（沒裝 playwright）")
        return 0
    SHOTS.mkdir(exist_ok=True)
    ran = 0
    with sync_playwright() as pw:
        for engine in ("chromium", "webkit"):
            try:
                browser = getattr(pw, engine).launch()
            except Exception as e:
                print(f"SKIP  {engine}: {str(e).splitlines()[0][:80]}")
                continue
            ran += 1
            try:
                run(browser, engine)
            finally:
                browser.close()
    print(f"\n{passed} passed, {failed} failed")
    if failed or not ran:
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
