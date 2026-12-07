#!/usr/bin/env python3
"""Close a primary bot from its card (web/bots.js primaryCard / onPrimaryClick, web/bots.css .sfb-card-close).

Asked for: a primary bot's own row in the list is hidden (it is on its card), and its tab's ✕ is often scrolled out of
sight in the tab bar, so the only way to close it was to drag its card into the list first. Now:
  - an awake primary card has a ✕: hidden until the card is hovered, shown on hover, on the active card, on focus
  - it closes through the tab's own path (host.closeTab -> SFBots.interceptClose): the memory-write question comes
    first and the backend call is bots_close(sid, 'save'); the card is not also clicked (no tab switch)
  - the card stays primary and shows the asleep state afterwards
  - an asleep card, an external one and one already writing its memory have no ✕
  - pressing the ✕ starts no drag
  - one card, and two cards in a 240 px sidebar: the ✕ overlaps neither the pencil, the phone, the name nor the face
  - Japanese string present; English label; no page errors
Demo data only. Needs playwright; SKIP without it. Screenshots go to qa-shots/. Engines: chromium and webkit.
Run: .venv/bin/python tests_primary_close_ui.py
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
SHOTS = HERE / "qa-shots"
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
    print("SKIP  tests_primary_close_ui.py（沒裝 playwright）")
    sys.exit(0)


def bot(color, shape, **kw):
    return {"avatar": {"shape": shape, "color": color}, "memory": True, **kw}


ROSTER = {
    "demo-lead": {"label": "示範主管", "responsibility": "盤點與派工", "cmd": "claude", "bot": bot("purple", "star", primary=True)},
    "demo-aide": {"label": "示範助理", "responsibility": "收發與提醒", "cmd": "claude", "bot": bot("teal", "round", primary=2)},
    "demo-dev": {"label": "示範專員", "responsibility": "程式", "cmd": "claude", "bot": bot("red", "pill")},
}
SESSIONS = [{"sid": "s601", "cmd": "claude", "alive": True, "label": "分頁一", "bridge_enabled": True},
            {"sid": "s602", "cmd": "claude", "alive": True, "label": "分頁二", "bridge_enabled": True},
            {"sid": "s603", "cmd": "claude", "alive": True, "label": "分頁三", "bridge_enabled": True},
            {"sid": "s604", "cmd": "claude", "alive": True, "label": "示範分頁", "bridge_enabled": True}]
STATE = {"enabled": True, "roster": ROSTER, "primary": "demo-lead", "primaries": ["demo-lead", "demo-aide"],
         "memory_root": "~/.config/shellframe/bots",
         "sessions": {"s601": {"bot": "demo-lead"}, "s602": {"bot": "demo-aide"}, "s603": {"bot": "demo-dev"}}}
CFG = {"settings": {"experimental_bots": True, "language": "zh-TW", "sidebar_open": True},
       "presets": [{"name": "Claude", "cmd": "claude", "icon": "C"}], "agent_roster": {}}

STUB = """
window.__calls = [];
window.__cfg = %s; window.__sessions = %s; window.__bots = %s;
const R = v => Promise.resolve(typeof v === 'string' ? v : JSON.stringify(v));
window.pywebview = { api: new Proxy({}, { get: (t, prop) => {
  if (prop === 'then') return undefined;
  return (...args) => {
    window.__calls.push([prop, args]);
    switch (prop) {
      case 'get_config': return R(window.__cfg);
      case 'list_sessions': return R(window.__sessions);
      case 'get_active_tab': return R({sid: 's604'});
      case 'read_output': case 'plugin_sidebar_badges': return R('');
      case 'bots_state': return R(window.__bots);
      case 'bots_close': return R({success: true, message: 'ok'});
      case 'close_session': return R({success: true});
      case 'bots_set_primary': return R({success: true, message: 'ok'});
      case 'bots_open': return R({success: true, details: {sid: 's9'}});
      case 'tg_home_status': return R({success: true, connected: false, users: [], allow_all: true, primary: 'x', settings: {}});
      case 'bots_skill_catalog': return R({skills: []});
      default: return R('{}');
    }
  };
}})};
""" % tuple(json.dumps(x, ensure_ascii=False) for x in (CFG, SESSIONS, STATE))

# Boxes (and the face's drawn shape) inside one card, for the overlap checks.
BOXES = """(role) => {
  const c = document.querySelector(`#sfb-primary .sfb-card[data-role="${role}"]`);
  const box = e => { if (!e) return null; const r = e.getBoundingClientRect(); return {l: r.left, r: r.right, t: r.top, b: r.bottom}; };
  const cs = c.querySelector('.sfb-card-close');
  const sv = c.querySelector('.sfb-avatar svg');
  return { card: box(c), close: box(cs), edit: box(c.querySelector('.sfb-card-edit')), tg: box(c.querySelector('.sfb-card-tg')),
           name: box(c.querySelector('.sfb-card-name')), sub: box(c.querySelector('.sfb-card-sub')),
           face: box(c.querySelector('.sfb-avatar')), faceSvg: box(sv),
           vis: cs ? getComputedStyle(cs).visibility : null };
}"""


def overlap(a, b):
    return a and b and a["l"] < b["r"] and b["l"] < a["r"] and a["t"] < b["b"] and b["t"] < a["b"]


def open_page(browser, state=None, lang="zh-TW", width=1100):
    page = browser.new_page(viewport={"width": width, "height": 760})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    stub = STUB
    if lang != "zh-TW":
        stub = stub.replace('"language": "zh-TW"', f'"language": "{lang}"')
    if state is not None:
        stub = stub.replace(json.dumps(STATE, ensure_ascii=False), json.dumps(state, ensure_ascii=False))
    page.add_init_script(stub)
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function("document.querySelector('#sfb-primary .sfb-card-name')", timeout=20000)
    page.wait_for_timeout(800)
    return page, errors


def set_width(page, px):
    page.evaluate(f"document.getElementById('sidebar').style.setProperty('--sidebar-w', '{px}px')")
    page.wait_for_timeout(250)


def refresh(page):
    page.evaluate("SFBots.refresh(true)")
    page.wait_for_timeout(500)


def calls(page, name):
    return [c[1] for c in page.evaluate("window.__calls") if c[0] == name]


CLOSE = "#sfb-primary .sfb-card[data-role='{}'] .sfb-card-close"
SHOTS.mkdir(exist_ok=True)


def run(engine, pw):
    print(f"== {engine}")
    browser = getattr(pw, engine).launch()
    shot = engine == "chromium"

    print("an awake primary card")
    page, errors = open_page(browser)
    has = page.evaluate("[...document.querySelectorAll('#sfb-primary .sfb-card[data-role]')].map(c => [c.dataset.role, !!c.querySelector('[data-sfb=close]')])")
    check("both awake cards have a ✕", has == [["demo-lead", True], ["demo-aide", True]], has)
    b = page.evaluate(BOXES, "demo-lead")
    check("…hidden until the card is hovered", b["vis"] == "hidden", b)
    page.hover("#sfb-primary .sfb-card[data-role='demo-lead'] .sfb-card-name")
    page.wait_for_timeout(150)
    check("…shown on hover", page.evaluate(BOXES, "demo-lead")["vis"] == "visible")
    check("…and only on the hovered card", page.evaluate(BOXES, "demo-aide")["vis"] == "hidden")
    lbl = page.evaluate("(() => { const b = document.querySelector('#sfb-primary .sfb-card-close'); return [b.getAttribute('aria-label'), b.title, b.querySelector('svg') ? 1 : 0]; })()")
    check("…with a label and title in Chinese, and an icon", lbl[0] == lbl[1] == "關閉：先寫記憶再關分頁，仍是主要 Bot" and lbl[2] == 1, lbl)
    if shot:
        page.locator("#sidebar").screenshot(path=str(SHOTS / "primary-card-close-hover.png"))
    page.mouse.move(700, 400)
    page.wait_for_timeout(150)
    page.evaluate("window.__sfHost.switchTab('s601')")
    page.wait_for_timeout(300)
    check("…shown on the active card without hover", page.evaluate(BOXES, "demo-lead")["vis"] == "visible"
          and page.evaluate(BOXES, "demo-aide")["vis"] == "hidden")
    page.evaluate("window.__sfHost.switchTab('s604')")
    page.wait_for_timeout(300)
    page.focus("#sfb-primary .sfb-card[data-role='demo-aide'] .sfb-card-edit")      # a hidden button cannot take focus: the card's other buttons bring it
    check("…shown when focus is on the card's pencil, and it can then take focus itself", page.evaluate(BOXES, "demo-aide")["vis"] == "visible"
          and page.evaluate("""(() => { const b = document.querySelector("#sfb-primary .sfb-card[data-role='demo-aide'] .sfb-card-close"); b.focus(); return document.activeElement === b; })()"""))
    page.evaluate("document.activeElement.blur()")

    print("pressing it")
    active0 = page.evaluate("window.__sfHost.active()")
    sw0 = len(calls(page, "switch_tab"))
    page.hover("#sfb-primary .sfb-card[data-role='demo-lead']")
    box = page.locator(CLOSE.format("demo-lead")).bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 2 + 3, box["y"] + box["height"] / 2 + 30, steps=4)   # a small shake, then up
    check("a press on the ✕ starts no drag", not page.evaluate("document.body.classList.contains('sfb-dragging')")
          and page.evaluate("!document.querySelector('.sfb-ghost')"))
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.up()
    page.wait_for_timeout(400)
    check("the memory question comes first (the tab's own close path)", page.evaluate("!!document.querySelector('.sfb-modal [data-act=\"save\"]')"))
    check("…nothing is closed or called before it is answered", not calls(page, "bots_close") and not calls(page, "close_session"))
    check("…the card did not switch to the tab", page.evaluate("window.__sfHost.active()") == active0 == "s604"
          and len(calls(page, "switch_tab")) == sw0, (active0, page.evaluate("window.__sfHost.active()")))
    page.click(".sfb-modal [data-act='save']")
    page.wait_for_timeout(400)
    check("saving calls bots_close(sid, 'save') for that bot", calls(page, "bots_close") == [["s601", "save"]], calls(page, "bots_close"))
    # the backend then writes the memory and the tab goes; the page hears of it on its next refresh
    page.evaluate("window.__bots.sessions.s601.closing = true")
    refresh(page)
    check("while it writes its memory the card has no ✕", page.evaluate("!document.querySelector(\"#sfb-primary .sfb-card[data-role='demo-lead'] .sfb-card-close\")"))
    check("…the other card still has one", page.evaluate("!!document.querySelector(\"#sfb-primary .sfb-card[data-role='demo-aide'] .sfb-card-close\")"))
    page.evaluate("window.__sessions = window.__sessions.filter(s => s.sid !== 's601'); delete window.__bots.sessions.s601")
    page.evaluate("window.__sfHost.renderSidebar()")
    refresh(page)
    sub = page.evaluate("document.querySelector('#sfb-primary .sfb-card[data-role=\"demo-lead\"] .sfb-card-sub').textContent")
    check("once closed the card stays primary and says asleep", sub == "休息中 · 點一下叫醒"
          and page.evaluate("window.__bots.primaries") == ["demo-lead", "demo-aide"], sub)
    check("…an asleep card has no ✕", page.evaluate("!document.querySelector(\"#sfb-primary .sfb-card[data-role='demo-lead'] .sfb-card-close\")"))
    check("…no other API call (no direct close, no un-primary)", not calls(page, "close_session") and not calls(page, "bots_set_primary"))
    page.click("#sfb-primary .sfb-card[data-role='demo-lead'] .sfb-card-name")
    page.wait_for_timeout(300)
    check("…and a click on it wakes it, as before", calls(page, "bots_open") == [["demo-lead"]], calls(page, "bots_open"))
    check("no page errors", not errors, errors)
    page.close()

    print("right-click and the pencil are as they were")
    page, errors = open_page(browser)
    page.click("#sfb-primary .sfb-card[data-role='demo-aide'] .sfb-card-edit")
    page.wait_for_timeout(400)
    check("the pencil still edits", page.evaluate("(document.getElementById('sfb-ed-name') || {}).value") == "demo-aide")
    page.evaluate("document.querySelectorAll('.sfb-modal').forEach(m => m.remove())")
    page.click("#sfb-primary .sfb-card[data-role='demo-aide'] .sfb-card-name", button="right")
    page.wait_for_timeout(300)
    check("right-click on the card still opens the conversation's settings", page.evaluate("!!document.querySelector('.sfb-pop')"))
    check("…and neither closed anything", not calls(page, "bots_close") and not calls(page, "close_session"))
    check("no page errors", not errors, errors)
    page.close()

    print("an external primary")
    ext_roster = json.loads(json.dumps(ROSTER))
    ext_roster["demo-aide"]["bot"]["external"] = True
    ext = dict(STATE, roster=ext_roster, sessions={"s601": {"bot": "demo-lead"}})
    page, errors = open_page(browser, state=ext)
    has = page.evaluate("[...document.querySelectorAll('#sfb-primary .sfb-card[data-role]')].map(c => [c.dataset.role, !!c.querySelector('[data-sfb=close]')])")
    check("an external card has no ✕; the awake one beside it has", has == [["demo-lead", True], ["demo-aide", False]], has)
    check("no page errors", not errors, errors)
    page.close()

    print("narrow sidebar, two cards")
    page, errors = open_page(browser)
    for px in (240, 260, 400):
        set_width(page, px)
        for role in ("demo-lead", "demo-aide"):
            page.hover(f"#sfb-primary .sfb-card[data-role='{role}']")
            page.wait_for_timeout(100)
            b = page.evaluate(BOXES, role)
            bad = [k for k in ("edit", "tg", "name", "sub", "faceSvg") if overlap(b["close"], b[k])]
            inside = b["close"]["l"] >= b["card"]["l"] and b["close"]["r"] <= b["card"]["r"] and b["close"]["t"] >= b["card"]["t"] and b["close"]["b"] <= b["card"]["b"]
            check(f"sidebar {px}px, {role}: the ✕ is visible, inside the card, and overlaps no pencil/phone/name/line/face",
                  b["vis"] == "visible" and inside and not bad, (bad, b))
        if px == 240:
            page.hover("#sfb-primary .sfb-card[data-role='demo-aide']")
            page.wait_for_timeout(150)
            if shot:
                page.locator("#sidebar").screenshot(path=str(SHOTS / "primary-card-close-two.png"))
    set_width(page, 220)
    b = page.evaluate(BOXES, "demo-aide")
    page.hover("#sfb-primary .sfb-card[data-role='demo-aide']")
    b = page.evaluate(BOXES, "demo-aide")
    check("even at 220px the ✕ clears the pencil, the phone and the face's shape",
          not any(overlap(b["close"], b[k]) for k in ("edit", "tg", "faceSvg")), b)
    check("no page errors", not errors, errors)
    page.close()

    print("one card, English")
    one = dict(STATE, primary="demo-lead", primaries=["demo-lead"])
    page, errors = open_page(browser, state=one, lang="en")
    page.hover("#sfb-primary .sfb-card[data-role='demo-lead']")
    page.wait_for_timeout(150)
    b = page.evaluate(BOXES, "demo-lead")
    check("one card: the ✕ overlaps nothing", b["vis"] == "visible" and not any(overlap(b["close"], b[k]) for k in ("edit", "tg", "name", "sub", "faceSvg")), b)
    lab = page.evaluate("document.querySelector('#sfb-primary .sfb-card-close').getAttribute('aria-label')")
    check("the English label", lab == "Close: it writes its memory, then its tab closes. It stays the primary bot", lab)
    if shot:
        page.locator("#sidebar").screenshot(path=str(SHOTS / "primary-card-close-en.png"))
    check("no page errors", not errors, errors)
    page.close()
    browser.close()


with sync_playwright() as pw:
    for eng in ("chromium", "webkit"):
        try:
            run(eng, pw)
        except Exception as e:                 # webkit is optional: `playwright install webkit`
            if eng == "chromium":
                raise
            print(f"  SKIP webkit: {str(e)[:120]}")

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
