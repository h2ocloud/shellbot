#!/usr/bin/env python3
"""The guide on the page (web/guide.js): web/index.html in a browser with a stand-in Python side.

Asked for: a newly installed ShellBot walks its person through the features, and every feature
has its help, kept with the feature (guide.json; tests_guide.py binds the two).
  - a first launch (guide state "pending", no tab yet): the launcher steps aside, the folded
    sidebar opens, and a spotlight walks the first-run tour; a step in Settings opens that tab;
    "Done" records the tour done and opens the launcher again
  - a computer that already ran ShellBot ("skip"): nothing pops up; the Guide button shows how
    many features are new since the version last looked at; it opens the help list, which
    records that version as seen
  - "show me" on a feature behind a switch that is off opens Settings and points at the switch
  - closing the card (知道了, Esc, Skip, Done) stays where it pointed: Settings stays open on that tab, the
    place is ringed for about 3 s; only a first launch with no tab goes back to the launcher
  - English and Chinese follow the page's language; the card stays inside a small window
Run in Chromium, and in WebKit (the Mac app's engine) when playwright has it installed.
Demo data only. Needs playwright; SKIP without it. Run: .venv/bin/python tests_guide_ui.py
"""
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import guide  # noqa: E402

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
    print("SKIP  tests_guide_ui.py（沒裝 playwright）")
    sys.exit(0)

DATA = guide.load()
DESK = [f for f in DATA["features"] if "desktop" in f["surfaces"]]   # the phone's entries are the app's
VERSION = guide.app_version()


def stub(lang, tour, seen, sessions, settings_extra=None, entry_tour=True):
    settings = {"language": lang, "ui_style": "chat", "experimental_bots": True, "experimental_a2a": False}
    settings.update(settings_extra or {})
    cfg = {"settings": settings, "presets": [{"name": "Claude", "cmd": "claude", "icon": "C"}],
           "agent_roster": {}, "guide": {"tour": tour, "seen": seen}}
    gdata = {"success": True, "features": guide.for_surface("desktop", settings, DATA),
             "tours": DATA.get("tours") if entry_tour else {k: v for k, v in DATA["tours"].items() if k != "entry"}, "state": {"tour": tour, "seen": seen, "version": VERSION}}
    return """
window.__calls = []; window.__cfg = %s; window.__sessions = %s; window.__guide = %s;
const R = v => Promise.resolve(typeof v === 'string' ? v : JSON.stringify(v));
window.pywebview = { api: new Proxy({}, { get: (t, prop) => {
  if (prop === 'then') return undefined;
  return (...args) => {
    switch (prop) {
      case 'get_config': return R(window.__cfg);
      case 'list_sessions': return R(window.__sessions);
      case 'get_active_tab': return R({sid: window.__sessions[0] ? window.__sessions[0].sid : ''});
      case 'read_output': case 'plugin_sidebar_badges': return R('');
      case 'guide_data': return R(window.__guide);
      case 'preset_groups': return R([]);
      case 'guide_mark':
        window.__calls.push(['guide_mark', args[0], args[1]]);
        if (args[0]) window.__guide.state.tour = args[0];
        if (args[1]) window.__guide.state.seen = window.__guide.state.version;
        return R({success: true, changed: true, state: window.__guide.state});
      case 'bots_state': return R({enabled: true, roster: window.__cfg.agent_roster, sessions: {}});
      case 'bots_external_info': case 'bots_edit_options':
        window.__calls.push([prop, ...args]);
        return R({success: true, log: []});
      default:
        if (prop === 'bots_external_send') window.__calls.push([prop, ...args]);
        return R('{}');
    }
  };
}})};
""" % tuple(json.dumps(x, ensure_ascii=False) for x in (cfg, sessions, gdata))


DEMO_TAB = [{"sid": "s501", "cmd": "claude", "alive": True, "label": "示範分頁"}]
CARD_TITLE = "document.querySelector('.sfg-card .sfg-title') && document.querySelector('.sfg-card .sfg-title').textContent"


def title(page):
    return page.evaluate(f"({CARD_TITLE}) || ''")


def inside(page):
    return page.evaluate("""(() => { const c = document.querySelector('.sfg-card'); if (!c) return false;
      const r = c.getBoundingClientRect(); return r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight; })()""")


def spot_on(page, sel):
    return page.evaluate("""(sel) => { const s = document.querySelector('.sfg-spot'), el = document.querySelector(sel);
      if (!s || !el) return false; const a = s.getBoundingClientRect(), b = el.getBoundingClientRect();
      return a.left <= b.left && a.top <= b.top && a.right >= b.right && a.bottom >= b.bottom && a.width < b.width + 30; }""", sel)


def shot(page, engine, name):
    if engine == "webkit" or not WEBKIT:
        page.screenshot(path=str(HERE / "qa-shots" / name))


def run(browser, engine):
    zh = {f["id"]: f["title"]["zh"] for f in DESK}
    print(f"[{engine}] 1. a first launch: the tour")
    page = browser.new_page(viewport={"width": 1100, "height": 720})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(stub("zh-TW", "pending", "", []))
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_selector(".sfg-card", timeout=15000)
    page.wait_for_timeout(400)
    check("it starts by itself, on the first step: open a tab", title(page).startswith(zh["new-tab"]), title(page))
    check("…no tab yet, so the + is hidden: the spotlight is on the launcher", spot_on(page, "#modal-new .modal"))
    check("…and the folded sidebar opened", not page.query_selector("#sidebar.collapsed"))
    shot(page, engine, "guide-tour-first-step.png")
    seen, settings_tab = [], None
    for _ in range(16):
        seen.append(title(page))
        if title(page).startswith(zh["telegram"]):
            settings_tab = page.evaluate("document.querySelector('#modal-settings.open .settings-tab.active')?.dataset.tab || ''")
            shot(page, engine, "guide-tour-telegram-step.png")
        if len(seen) == 2:
            check("the next step puts the launcher away", not page.query_selector("#modal-new.open"))
        btn = page.query_selector(".sfg-card .sfg-btn.primary")
        last = btn.inner_text() == "完成"
        check(f"step '{seen[-1]}': the card is inside the window", inside(page))
        btn.click()
        page.wait_for_timeout(300)
        if last:
            break
    got = [s.split("未開啟")[0] for s in seen]
    want = [zh[i] for i in DATA["tours"]["first_run"] if i != "chat-view" and (i != "usage" or zh["usage"] in got)]
    check("the steps on the page, in the tour's order (no tab yet: no chat switch)", got == want, seen)
    check("the Telegram step opened Settings on its tab", settings_tab == "bridge", settings_tab)
    check("'Done' records the tour done and the version seen", ["guide_mark", "done", True] in page.evaluate("window.__calls"),
          page.evaluate("window.__calls"))
    check("…Settings is closed again and the launcher is back (still no tab)",
          not page.query_selector("#modal-settings.open") and page.query_selector("#modal-new.open") is not None)
    check("no page errors", not errors, errors)
    page.close()

    print(f"[{engine}] 2. a computer that already ran ShellBot: no tour, the Guide button")
    page = browser.new_page(viewport={"width": 1100, "height": 720})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(stub("zh-TW", "skip", "0.44.5", DEMO_TAB, {"sidebar_open": True}, entry_tour=False))   # the update tour: 2b
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_selector("#btn-guide .sfg-badge", timeout=15000)
    page.wait_for_timeout(800)
    check("nothing pops up", not page.query_selector(".sfg-layer"))
    n = len(DESK)
    check(f"the Guide button counts what is new since 0.44.5 ({n})", page.inner_text("#btn-guide .sfg-badge") == str(n),
          page.inner_text("#btn-guide .sfg-badge"))
    page.click("#btn-guide")
    page.wait_for_selector(".sfg-help", timeout=4000)
    txt = page.inner_text(".sfg-help")
    check("the help list: what is new first, every feature", "上次看過之後的新功能" in txt and all(zh[i] in txt for i in zh), txt[:200])
    check("…a feature behind a switch that is off says so", "未開啟・在設定裡" in page.inner_text('.sfg-row[data-id="a2a"]'))
    shot(page, engine, "guide-help-list.png")
    page.wait_for_timeout(300)
    check("opening it records this version as seen; the count goes away",
          ["guide_mark", "", True] in page.evaluate("window.__calls") and not page.query_selector("#btn-guide .sfg-badge"))

    print(f"[{engine}] 2b. after an update: the short tour of the ways in, once")
    page2 = browser.new_page(viewport={"width": 1100, "height": 720})
    errors2 = []
    page2.on("pageerror", lambda e: errors2.append(str(e)))
    page2.add_init_script(stub("zh-TW", "skip", "0.57.0", DEMO_TAB, {"sidebar_open": True}))
    page2.goto((HERE / "web" / "index.html").as_uri())
    page2.wait_for_selector(".sfg-card", timeout=15000)
    page2.wait_for_timeout(400)
    steps2 = []
    while True:
        steps2.append(page2.inner_text(".sfg-card .sfg-step") + " " + title(page2))
        last = page2.inner_text(".sfg-card .sfg-btn.primary") == "完成"
        cur = page2.inner_text(".sfg-card .sfg-step")
        page2.click(".sfg-card .sfg-btn.primary")
        if last:
            page2.wait_for_timeout(150)
            lit = page2.evaluate("document.querySelector('.sfg-linger') && document.querySelector('.sfg-linger').getAttribute('data-guide')")
            check("ending it stays on the last step's place: card gone, that place ringed", not page2.query_selector(".sfg-layer")
                  and lit == DATA["tours"]["entry"][-1], lit)
            break
        page2.wait_for_function("(s) => document.querySelector('.sfg-card .sfg-step') && document.querySelector('.sfg-card .sfg-step').textContent !== s", arg=cur, timeout=5000)
    check("an older seen version gets a 3-step tour: Bots, 辦公室, 看板", steps2 == ["1 / 3 Bots", "2 / 3 辦公室", "3 / 3 看板"], steps2)
    page2.wait_for_timeout(300)
    check("…its end records the tour done and this version seen", ["guide_mark", "done", True] in page2.evaluate("window.__calls"))
    check("…and it does not come back on a reload of the guide's data", page2.evaluate("SFGuide.reload().then(() => !document.querySelector('.sfg-layer'))"))
    check("no page errors", not errors2, errors2)
    page2.close()

    print(f"[{engine}] 3. show me: a switch that is off")
    page.click('.sfg-row[data-id="a2a"] [data-show]')
    page.wait_for_selector(".sfg-card", timeout=4000)
    page.wait_for_timeout(300)
    check("Settings opens and the spotlight is on its switch",
          page.query_selector("#modal-settings.open") is not None and spot_on(page, "#setting-experimental-a2a"))
    check("…the card says it is off and how to turn it on", "用這裡的開關打開" in page.inner_text(".sfg-card"))
    shot(page, engine, "guide-show-me-a2a.png")
    alpha = page.evaluate("""(() => { const m = /rgba\\(\\s*\\d+,\\s*\\d+,\\s*\\d+,\\s*([\\d.]+)\\)/.exec(getComputedStyle(document.querySelector('.sfg-spot')).boxShadow);
      return m ? parseFloat(m[1]) : -1; })()""")
    check("the dim behind the spotlight is light enough to read the page through (alpha <= 0.6)", 0 < alpha <= 0.6, alpha)
    page.keyboard.press("Escape")
    page.wait_for_timeout(250)
    tab = lambda: page.evaluate("document.querySelector('#modal-settings.open .settings-tab.active')?.dataset.tab || ''")
    on_screen = lambda sel: page.evaluate("""(sel) => { const e = document.querySelector(sel); if (!e) return false; const r = e.getBoundingClientRect();
      return r.width > 0 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth; }""", sel)
    in_settings = lambda: page.evaluate("!!document.activeElement && !!document.activeElement.closest('#modal-settings')")
    shot(page, engine, "guide-show-me-stays.png")
    check("Esc takes the spotlight away and stays where it pointed: Settings open on its tab",
          not page.query_selector(".sfg-layer") and page.query_selector("#modal-settings.open") is not None and tab() == "bots", tab())
    check("…the item is on screen and ringed", on_screen("#setting-experimental-a2a")
          and page.evaluate("document.getElementById('setting-experimental-a2a').classList.contains('sfg-linger')"))
    check("…the focus is inside Settings, not on the terminal under it", in_settings())
    page.wait_for_timeout(3500)
    check("…the ring goes away by itself after about 3 s", not page.query_selector(".sfg-linger"))
    page.keyboard.press("Escape")                      # an ordinary Esc now: the Settings window closes, as always
    page.wait_for_timeout(250)
    check("…and Settings closes with its own Esc (nothing is left of the guide to hold it)", not page.query_selector("#modal-settings.open"))

    print(f"[{engine}] 3b. show me, then 知道了: another tab; a feature outside Settings")
    other = next(f for f in DESK if re.match(r"settings:[a-z]+$", f.get("open", "")) and f["open"] != "settings:bots" and f["id"] != "a2a")
    want_tab = other["open"].split(":")[1]
    page.evaluate("SFGuide.openHelp()")
    page.wait_for_selector(".sfg-help", timeout=4000)
    page.click(f'.sfg-row[data-id="{other["id"]}"] [data-show]')
    page.wait_for_selector(".sfg-card", timeout=4000)
    page.wait_for_timeout(300)
    page.click(".sfg-card .sfg-btn.primary")
    page.wait_for_timeout(250)
    check(f"知道了 stays too: Settings open on '{want_tab}', the card gone", not page.query_selector(".sfg-layer")
          and page.query_selector("#modal-settings.open") is not None and tab() == want_tab, tab())
    lit = page.evaluate("document.querySelector('.sfg-linger') && document.querySelector('.sfg-linger').getAttribute('data-guide')")
    check("…its item is ringed and the focus is inside Settings", lit == other["id"] and in_settings(), lit)
    page.click("#btn-close-settings")
    page.wait_for_timeout(300)
    outside = next((f for f in DESK if not f.get("open") and f.get("on") is not False and page.evaluate("(id) => !!SFGuide._anchor(id)", f["id"])), None)
    if outside:
        page.evaluate("SFGuide.openHelp()")
        page.wait_for_selector(".sfg-help", timeout=4000)
        page.click(f'.sfg-row[data-id="{outside["id"]}"] [data-show]')
        page.wait_for_selector(".sfg-card", timeout=4000)
        page.keyboard.press("Escape")
        page.wait_for_timeout(250)
        check("a feature that is not in Settings: Esc leaves Settings shut and the card gone",
              not page.query_selector(".sfg-layer") and not page.query_selector("#modal-settings.open"))
    check("no page errors", not errors, errors)
    page.close()

    print(f"[{engine}] 3c. English: the same, and a picture of it")
    page = browser.new_page(viewport={"width": 1100, "height": 720})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(stub("en", "skip", VERSION, DEMO_TAB, {"sidebar_open": True}))
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_selector("#btn-guide", timeout=15000)
    page.wait_for_timeout(1800)
    page.evaluate("SFGuide.openHelp()")
    page.wait_for_selector(".sfg-help", timeout=4000)
    page.click('.sfg-row[data-id="a2a"] [data-show]')
    page.wait_for_selector(".sfg-card", timeout=4000)
    page.wait_for_timeout(300)
    check("English: 'Got it' is the card's button", page.inner_text(".sfg-card .sfg-btn.primary") == "Got it")
    shot(page, engine, "guide-show-me-a2a-en.png")
    page.click(".sfg-card .sfg-btn.primary")
    page.wait_for_timeout(250)
    shot(page, engine, "guide-show-me-stays-en.png")
    check("English: Settings stays open with the item ringed", not page.query_selector(".sfg-layer")
          and page.query_selector("#modal-settings.open") is not None
          and page.evaluate("document.getElementById('setting-experimental-a2a').classList.contains('sfg-linger')"))
    check("no page errors", not errors, errors)
    page.close()

    print(f"[{engine}] 4. English, a small window")
    page = browser.new_page(viewport={"width": 640, "height": 520})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(stub("en", "pending", "", []))
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_selector(".sfg-card", timeout=15000)
    page.wait_for_timeout(400)
    en = {f["id"]: f["title"]["en"] for f in DESK}
    check("the words are English", title(page).startswith(en["new-tab"]) and "Next" in page.inner_text(".sfg-card"), title(page))
    check("the card is inside a 640×520 window", inside(page))
    page.click(".sfg-card .sfg-btn:not(.primary)")       # Skip
    page.wait_for_timeout(300)
    check("Skip ends it as done too", ["guide_mark", "done", True] in page.evaluate("window.__calls"))
    check("no page errors", not errors, errors)
    page.close()

    print(f"[{engine}] 5. a computer in use, a long sidebar, a step that goes away (reported: '1 / 8', dark after 5)")
    tabs = [{"sid": f"s7{i:02d}", "cmd": "claude", "alive": True, "label": f"示範分頁 {i}"} for i in range(1, 19)]
    page = browser.new_page(viewport={"width": 1100, "height": 620})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(stub("zh-TW", "skip", VERSION, tabs, {"sidebar_open": True}))
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function("document.querySelectorAll('#sidebar-sessions .sb-item[data-sid]').length >= 18", timeout=20000)
    page.wait_for_timeout(800)
    page.evaluate("window.SFGuide.reload().then(() => window.SFGuide.tour('first_run'))")
    page.wait_for_selector(".sfg-card", timeout=6000)
    page.evaluate("(() => { const u = document.getElementById('usage-brief'); if (u) u.style.display = 'none'; })()")
    shown, totals, dark = 0, [], False
    for _ in range(14):
        ok = page.wait_for_function("!!document.querySelector('.sfg-card') || !document.querySelector('.sfg-layer')", timeout=4000)
        if not page.query_selector(".sfg-layer"):
            break
        if not page.query_selector(".sfg-card"):
            dark = True
            break
        shown += 1
        step = page.inner_text(".sfg-card .sfg-step")
        totals.append(int(step.split("/")[1]))
        check(f"step {step}: its card is inside the window", inside(page))
        btn = page.query_selector(".sfg-card .sfg-btn.primary")
        last = btn.inner_text() == "完成"
        was_open = page.query_selector("#modal-settings.open") is not None
        btn.click()
        if last:
            page.wait_for_timeout(200)
            check("a tour that ends with tabs open leaves Settings as the last step had it",
                  (page.query_selector("#modal-settings.open") is not None) == was_open, was_open)
            break
        page.wait_for_function("(s) => !document.querySelector('.sfg-layer') || !document.querySelector('.sfg-busy')"
                               " && (document.querySelector('.sfg-card .sfg-step') || {}).textContent !== s", arg=step, timeout=5000)
        check("…the card waits greyed out while the next one is found, then it is the next step",
              page.inner_text(".sfg-card .sfg-step") != step if page.query_selector(".sfg-card") else True)
    check("never a dimmed screen without a card", not dark)
    check("the count it shows is the steps it shows (one that went away is taken off)",
          shown >= 5 and totals[-1] == shown, (shown, totals))
    check("it ends, nothing left over the page", not page.query_selector(".sfg-layer"))
    check("no page errors", not errors, errors)
    page.close()


    print(f"[{engine}] 6. Show me reaches the local Dot mailbox panel and sends nothing")
    page = browser.new_page(viewport={"width": 1100, "height": 720})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(stub("zh-TW", "skip", VERSION, DEMO_TAB, {"sidebar_open": True}) + '''
    window.__cfg.agent_roster = {
      "Local inbox": {label: "Local inbox", bot: {external: {kind: "local-dot"}}}
    };
    ''')
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function("window.SFBots && SFBots.state().roster['Local inbox']")
    page.wait_for_timeout(900)          # the sidebar finishes sliding in: the note's place no longer moves under the highlight
    page.locator("#btn-guide").evaluate("(button) => button.click()")
    page.locator('[data-show="dot-local-mailbox"]').first.click(timeout=5000)
    page.locator(".sfg-card").wait_for()
    page.wait_for_timeout(350)
    check("local guide opens the mailbox conversation, Connection open, and highlights its note",
          spot_on(page, '#chat-ext [data-guide="dot-local-mailbox"]'))
    shot(page, engine, "guide-show-me-dot-local.png")
    page.locator(".sfg-card .sfg-btn.primary").click()
    page.locator('#chat-layer [data-act="ext-close"]').click()
    check("the guide sent nothing and changed no bot",
          all(c[0] not in {"bots_external_send", "bots_edit_options"} for c in page.evaluate("window.__calls")))
    check("no page errors", not errors, errors)
    page.close()

    print(f"[{engine}] 7. Show me with no local Dot role says how to add one")
    page = browser.new_page(viewport={"width": 1100, "height": 720})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(stub("zh-TW", "skip", VERSION, DEMO_TAB, {"sidebar_open": True}) + "window.__cfg.agent_roster = {};")
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function("window.SFBots")
    page.locator("#btn-guide").evaluate("(button) => button.click()")
    page.locator('[data-show="dot-local-mailbox"]').first.click(timeout=5000)
    page.locator(".sfg-card").wait_for()
    check("no role: the card tells where to set one up and nothing opens",
          "shellbot://dot-local" in page.locator(".sfg-body").inner_text() and not page.locator(".sfb-modal").count() and not page.locator("#chat-ext:not([hidden])").count())
    page.locator(".sfg-card .sfg-btn.primary").click()
    check("no page errors", not errors, errors)
    page.close()


WEBKIT = False
with sync_playwright() as pw:
    browsers = []
    for engine in ("chromium", "webkit"):
        try:
            browsers.append((engine, getattr(pw, engine).launch()))
        except Exception as e:                       # webkit is optional: `playwright install webkit`
            print(f"SKIP  {engine}: {str(e).splitlines()[0][:80]}")
    WEBKIT = any(e == "webkit" for e, _ in browsers)
    for engine, browser in browsers:
        try:
            run(browser, engine)
        finally:
            browser.close()

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
