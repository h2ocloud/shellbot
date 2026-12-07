#!/usr/bin/env python3
"""Two primary bots in the sidebar (web/bots.js renderPrimary, web/bots.css .sfb-pair).

Asked for: the top card is a centred card of a fixed width with empty space on both sides; with two primary bots
the two cards sit side by side in that row, the first on the left, each the same card as before.
  - one primary: one centred card, as before; dragging a bot shows the free space beside it as the second slot
  - two primaries: two cards side by side, the same width, centred, on one row; both rows are not in the list
  - a sidebar too narrow for two full cards: both shrink equally; no sideways scroll, nothing past the sidebar
    (260 px and a normal width, and a very narrow one)
  - both cards open their bot; the pencil edits it; the phone opens the same Telegram panel
  - drag: a bot onto the left card = first, onto the right = second, into the free space = second; a card onto
    the other card swaps; a card into the list takes that card off
  - the editor's Primary switch will not turn on a third (and says why); the popover's "Make primary" asks the
    next free slot
  - a paired computer's two primaries both get the star
Demo data only. Needs playwright; SKIP without it. Screenshots go to qa-shots/.
Run: .venv/bin/python tests_two_primary_ui.py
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
    print("SKIP  tests_two_primary_ui.py（沒裝 playwright）")
    sys.exit(0)


def bot(color, shape, **kw):
    return {"avatar": {"shape": shape, "color": color}, "memory": True, **kw}


ROSTER = {
    "demo-lead": {"label": "示範主管", "responsibility": "盤點與派工", "cmd": "claude", "bot": bot("purple", "star", primary=True)},
    "demo-aide": {"label": "示範助理", "responsibility": "收發與提醒", "cmd": "claude", "bot": bot("teal", "round", primary=2)},
    "demo-dev": {"label": "示範專員", "responsibility": "程式", "cmd": "claude", "bot": bot("red", "pill")},
    "demo-res": {"label": "示範研究", "responsibility": "調研", "cmd": "claude", "bot": bot("blue", "hex")},
}
SESSIONS = [{"sid": "s603", "cmd": "claude", "alive": True, "label": "示範專員", "bridge_enabled": True},
            {"sid": "s604", "cmd": "claude", "alive": True, "label": "示範分頁", "bridge_enabled": True}]
STATE = {"enabled": True, "roster": ROSTER, "primary": "demo-lead", "primaries": ["demo-lead", "demo-aide"],
         "memory_root": "~/.config/shellframe/bots", "sessions": {"s603": {"bot": "demo-dev"}}}
CFG = {"settings": {"experimental_bots": True, "language": "zh-TW", "sidebar_open": True},
       "presets": [{"name": "Claude", "cmd": "claude", "icon": "C"}], "agent_roster": {}}
LINK = {"enabled": True, "running": True, "frame_id": "me", "frame_name": "desk-here", "addresses": [], "peers": [
    {"id": "pb1", "name": "desk-b", "host": "192.0.2.2", "port": 8767, "kind": "", "reachable": True,
     "mode": "duplex", "can_control": True, "via_relay": False}]}
REMOTE_TABS = [{"sid": "s1", "label": "遠端一", "agent_state": "idle", "cmd": "claude"},
               {"sid": "s2", "label": "遠端二", "agent_state": "idle", "cmd": "claude"},
               {"sid": "s3", "label": "遠端三", "agent_state": "idle", "cmd": "claude"}]
PEER_BOTS = {"pending": 0, "peers": {"pb1": {
    "name": "desk-b", "addr": "desk-b", "enabled": True, "primary": "p-one", "primaries": ["p-one", "p-two"],
    "bots": [{"role": "p-one", "label": "遠端一", "avatar": {"shape": "star", "color": "red"}, "primary": True, "state": "awake", "sid": "s1"},
             {"role": "p-two", "label": "遠端二", "avatar": {"shape": "hex", "color": "blue"}, "primary": False, "state": "awake", "sid": "s2"},
             {"role": "p-three", "label": "遠端三", "avatar": {"shape": "pill", "color": "sky"}, "primary": False, "state": "awake", "sid": "s3"}],
    "tabs": {"s1": {"bot": "p-one", "avatar": {"shape": "star", "color": "red"}, "kind": "bot"},
             "s2": {"bot": "p-two", "avatar": {"shape": "hex", "color": "blue"}, "kind": "bot"},
             "s3": {"bot": "p-three", "avatar": {"shape": "pill", "color": "sky"}, "kind": "bot"}}}}}

# bots_set_primary here does what the backend does (bots_primary.place / remove), so the page redraws from its answer.
STUB = """
window.__calls = [];
window.__cfg = %s; window.__sessions = %s; window.__bots = %s; window.__link = %s; window.__rtabs = %s; window.__peerBots = %s;
const R = v => Promise.resolve(typeof v === 'string' ? v : JSON.stringify(v));
function setPrimary(role, slot) {
  let cur = window.__bots.primaries.slice();
  if (!role) cur = slot ? cur.filter((_, i) => i !== slot - 1) : [];
  else if (!slot) { if (!cur.includes(role)) { if (cur.length >= 2) return {success: false, message: 'full'}; cur.push(role); } }
  else { const s = [cur[0] || null, cur[1] || null], i = s.indexOf(role);
         if (i >= 0) [s[i], s[slot - 1]] = [s[slot - 1], s[i]]; else s[slot - 1] = role; cur = s.filter(Boolean); }
  window.__bots.primaries = cur; window.__bots.primary = cur[0] || '';
  for (const k of Object.keys(window.__bots.roster)) window.__bots.roster[k].bot.primary = cur.indexOf(k) < 0 ? false : (cur.indexOf(k) ? 2 : true);
  return {success: true, message: 'ok'};
}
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
      case 'bots_set_primary': return R(setPrimary(args[0], args[1]));
      case 'bots_open': return R({success: true, details: {sid: 's9'}});
      case 'tg_home_status': return R({success: true, connected: false, users: [], allow_all: true, primary: 'x', settings: {}});
      case 'link_status': return R(window.__link);
      case 'link_remote_tabs': return R({success: true, details: {sessions: args[0] === 'pb1' ? window.__rtabs : []}});
      case 'link_peer_bots': return R(window.__peerBots);
      case 'bots_skill_catalog': return R({skills: []});
      default: return R('{}');
    }
  };
}})};
""" % tuple(json.dumps(x, ensure_ascii=False) for x in (CFG, SESSIONS, STATE, LINK, REMOTE_TABS, PEER_BOTS))

LAYOUT = """() => {
  const sb = document.getElementById('sidebar'), bar = document.getElementById('sfb-primary'), sr = sb.getBoundingClientRect();
  const cards = [...document.querySelectorAll('#sfb-primary .sfb-card[data-role]')].map(c => {
    const r = c.getBoundingClientRect();
    const inner = [...c.querySelectorAll('.sfb-avatar, .sfb-card-name, .sfb-card-sub')].filter(e => e.getClientRects().length)
      .map(e => e.getBoundingClientRect()).filter(q => q.right > r.right + 0.5 || q.left < r.left - 0.5).length;
    return { role: c.dataset.role, slot: c.dataset.slot, l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, inner };
  });
  return { sb: [sr.left, sr.right], cards, rows: new Set(cards.map(c => Math.round(c.t))).size,
           barOver: bar.scrollWidth - bar.clientWidth, sbOver: sb.scrollWidth - sb.clientWidth,
           docOver: document.documentElement.scrollWidth - window.innerWidth,
           bar: (() => { const b = bar.getBoundingClientRect(); return [b.left, b.right]; })() };
}"""
SHOWN = """() => [...document.querySelectorAll('#sidebar-sessions .sb-item[data-section="local"][data-sid], #sidebar-sessions .sfb-sleeper')]
  .filter(r => r.offsetParent !== null).map(r => r.dataset.sid || ('zz:' + r.dataset.sfbRole))"""


def open_page(browser, width=1100, state=None):
    page = browser.new_page(viewport={"width": width, "height": 760})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    stub = STUB if state is None else STUB.replace(json.dumps(STATE, ensure_ascii=False), json.dumps(state, ensure_ascii=False))
    page.add_init_script(stub)
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function("document.querySelector('#sfb-primary .sfb-card')", timeout=20000)
    page.wait_for_timeout(700)
    return page, errors


def set_width(page, px):
    page.evaluate(f"document.getElementById('sidebar').style.setProperty('--sidebar-w', '{px}px')")
    page.wait_for_timeout(250)


def calls(page, name="bots_set_primary"):
    return [c[1] for c in page.evaluate("window.__calls") if c[0] == name]


def drag(page, src, dst, hold=False, dx=0.5):
    a = page.locator(src).first.bounding_box()
    page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
    page.mouse.down()
    page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2 + 15, steps=3)
    b = page.locator(dst).first.bounding_box()           # looked up once the drag runs: the free space only exists then
    page.mouse.move(b["x"] + b["width"] * dx, b["y"] + b["height"] / 2, steps=8)
    if not hold:
        page.mouse.up()
        page.wait_for_timeout(350)


SHOTS.mkdir(exist_ok=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch()

    print("two cards, side by side")
    page, errors = open_page(browser)
    lay = page.evaluate(LAYOUT)
    c = lay["cards"]
    check("two cards, first on the left", [x["role"] for x in c] == ["demo-lead", "demo-aide"] and c[0]["l"] < c[1]["l"], c)
    check("…on one row, the same width, a gap between them", lay["rows"] == 1 and abs(c[0]["w"] - c[1]["w"]) < 1 and c[1]["l"] - c[0]["r"] >= 4, lay)
    mid = (c[0]["l"] + c[1]["r"]) / 2
    check("…the pair is centred in the sidebar", abs(mid - (lay["bar"][0] + lay["bar"][1]) / 2) < 2, (mid, lay["bar"]))
    check("…each card is the card it was (up to 132 px wide, face and name inside it)", all(x["w"] <= 132.5 and x["inner"] == 0 for x in c), c)
    names = page.evaluate("[...document.querySelectorAll('#sfb-primary .sfb-card-name')].map(e => e.textContent)")
    check("…names", names == ["示範主管", "示範助理"], names)
    check("…each has the pencil and the phone", page.evaluate("document.querySelectorAll('#sfb-primary .sfb-card-edit').length") == 2
          and page.evaluate("document.querySelectorAll('#sfb-primary .sfb-card-tg').length") == 2)
    check("…the free-space slot is not there", page.evaluate("document.querySelectorAll('#sfb-primary .sfb-slot2').length") == 0)
    shown = page.evaluate(SHOWN)
    check("neither primary is in the list again; the others are", {"zz:demo-lead", "zz:demo-aide"}.isdisjoint(shown) and "s603" in shown and "zz:demo-res" in shown, shown)

    for px in (220, 260, 400):
        set_width(page, px)
        lay = page.evaluate(LAYOUT)
        c = lay["cards"]
        ok = (lay["rows"] == 1 and len(c) == 2 and abs(c[0]["w"] - c[1]["w"]) < 1 and lay["barOver"] <= 0 and lay["sbOver"] <= 0
              and lay["docOver"] <= 0 and all(x["l"] >= lay["sb"][0] - 0.5 and x["r"] <= lay["sb"][1] + 0.5 for x in c)
              and all(x["inner"] == 0 for x in c))
        check(f"sidebar {px}px: one row, equal widths ({c[0]['w']:.0f}px), nothing past the sidebar, no sideways scroll", ok, lay)
        if px == 260:
            check("…at 260 the cards shrank to fit (two full cards do not)", c[0]["w"] < 130, c)
            page.locator("#sidebar").screenshot(path=str(SHOTS / "two-primary-sidebar.png"))
        if px == 400:
            check("…at a wide sidebar they are the full 132", abs(c[0]["w"] - 132) < 1.5, c)
    set_width(page, 150)
    lay = page.evaluate(LAYOUT)
    check("a very narrow sidebar (150px): still one row, nothing past it", lay["rows"] == 1 and lay["barOver"] <= 0 and lay["sbOver"] <= 0
          and all(x["r"] <= lay["sb"][1] + 0.5 for x in lay["cards"]), lay)
    set_width(page, 260)

    print("both cards work")
    page.click("#sfb-primary .sfb-card[data-role='demo-lead'] .sfb-card-name")
    page.wait_for_timeout(300)
    page.click("#sfb-primary .sfb-card[data-role='demo-aide'] .sfb-card-name")
    page.wait_for_timeout(300)
    check("clicking each card wakes its own bot", [c[1][0] for c in page.evaluate("window.__calls") if c[0] == "bots_open"] == ["demo-lead", "demo-aide"],
          [c for c in page.evaluate("window.__calls") if c[0] == "bots_open"])
    page.click("#sfb-primary .sfb-card[data-role='demo-aide'] .sfb-card-edit")
    page.wait_for_timeout(400)
    check("the second card's pencil edits the second bot", page.evaluate("(document.getElementById('sfb-ed-name') || {}).value") == "demo-aide")
    check("…its Primary switch is on", page.evaluate("document.getElementById('sfb-ed-primary').classList.contains('on')"))
    page.keyboard.press("Escape")
    page.evaluate("document.querySelectorAll('.sfb-modal').forEach(m => m.remove())")
    for role in ("demo-lead", "demo-aide"):
        page.evaluate("document.querySelectorAll('.sfb-modal').forEach(m => m.remove())")
        page.click(f"#sfb-primary .sfb-card[data-role='{role}'] .sfb-card-tg")
        page.wait_for_timeout(300)
        check(f"the phone on {role}'s card opens the Telegram panel", page.evaluate("!!document.querySelector('.sfb-tg')"))
    page.evaluate("document.querySelectorAll('.sfb-modal').forEach(m => m.remove())")

    print("the Primary switch with two already")
    page.evaluate("SFBots.editBot('demo-dev')")
    page.wait_for_timeout(400)
    page.click("#sfb-ed-primary")
    page.wait_for_timeout(200)
    check("a third cannot be switched on", not page.evaluate("document.getElementById('sfb-ed-primary').classList.contains('on')"))
    msg = page.evaluate("document.getElementById('sfb-ed-msg').textContent")
    check("…and it says why", "兩個主要 Bot" in msg, msg)
    page.evaluate("document.querySelectorAll('.sfb-modal').forEach(m => m.remove())")
    page.click("#sidebar-sessions .sb-item[data-sid='s603'] .sb-label")
    page.wait_for_timeout(200)
    page.click("#sfb-convo")
    page.wait_for_timeout(300)
    check("the popover offers Make primary on a plain bot", page.evaluate("!!document.querySelector('.sfb-pop [data-act=\"primary\"]')"))
    page.click(".sfb-pop [data-act='primary']")
    page.wait_for_timeout(300)
    check("…it asks for the next free slot (slot 0), the backend refuses with two", calls(page)[-1:] == [["demo-dev", 0]], calls(page))
    check("…and nothing moved", page.evaluate("window.__bots.primaries") == ["demo-lead", "demo-aide"])

    print("drag")
    drag(page, "#sfb-primary .sfb-card[data-role='demo-aide'] .sfb-card-name", "#sfb-primary .sfb-card[data-role='demo-lead']", hold=True)
    check("a card over the other card marks it as a swap", page.evaluate(
        "document.querySelector('#sfb-primary .sfb-card[data-role=\"demo-lead\"]').classList.contains('sfb-swap')"))
    page.mouse.up()
    page.wait_for_timeout(400)
    check("dropping a card on the other card asks for its slot (first)", calls(page)[-1] == ["demo-aide", 1], calls(page))
    check("…the order is swapped on screen", [x["role"] for x in page.evaluate(LAYOUT)["cards"]] == ["demo-aide", "demo-lead"])
    drag(page, ".sfb-sleeper[data-sfb-role='demo-res'] .sfb-name", "#sfb-primary .sfb-card[data-role='demo-lead']")
    check("a sleeping bot dropped on the RIGHT card becomes the second", calls(page)[-1] == ["demo-res", 2], calls(page))
    drag(page, "#sidebar-sessions .sb-item[data-sid='s603'] .sb-label", "#sfb-primary .sfb-card[data-role='demo-aide']")
    check("a bot dropped on the LEFT card becomes the first", calls(page)[-1] == ["demo-dev", 1], calls(page))
    drag(page, "#sfb-primary .sfb-card[data-role='demo-res'] .sfb-card-name", "#sidebar-sessions .sb-item[data-sid='s604']", hold=True)
    check("a card dragged over the list marks the list", page.evaluate("document.getElementById('sidebar-sessions').classList.contains('sfb-drop-list')"))
    page.mouse.up()
    page.wait_for_timeout(400)
    check("…dropped there it takes that card off (its slot)", calls(page)[-1] == ["", 2], calls(page))
    check("…leaving one primary", page.evaluate("window.__bots.primaries") == ["demo-dev"] or len(page.evaluate("window.__bots.primaries")) == 1,
          page.evaluate("window.__bots.primaries"))
    check("no page errors", not errors, errors)
    page.close()

    print("one primary: the free space beside the card")
    one = dict(STATE, primary="demo-lead", primaries=["demo-lead"])
    page, errors = open_page(browser, state=one)
    set_width(page, 260)
    lay = page.evaluate(LAYOUT)
    c = lay["cards"]
    check("one card, centred, its old width (not the full row)", len(c) == 1 and abs(c[0]["w"] - 132) < 1.5
          and abs((c[0]["l"] + c[0]["r"]) / 2 - (lay["bar"][0] + lay["bar"][1]) / 2) < 2, lay)
    check("…the free space shows nothing until a bot is dragged", page.evaluate(
        "getComputedStyle(document.querySelector('#sfb-primary .sfb-slot2')).display") == "none")
    page.locator("#sidebar").screenshot(path=str(SHOTS / "two-primary-sidebar-one.png"))
    drag(page, ".sfb-sleeper[data-sfb-role='demo-res'] .sfb-name", "#sfb-primary .sfb-slot2", hold=True)
    lay = page.evaluate(LAYOUT)
    slot = page.evaluate("(() => { const s = document.querySelector('#sfb-primary .sfb-slot2'); const r = s.getBoundingClientRect();"
                         " return {shown: getComputedStyle(s).display !== 'none', w: r.width, on: s.classList.contains('sfb-drop-on'),"
                         " label: getComputedStyle(s, '::after').content}; })()")
    check("while dragging, the free space beside the card is the second slot's drop target, labelled",
          slot["shown"] and slot["on"] and "第二位主要 Bot" in slot["label"], slot)
    check("…the card and the slot are on one row inside the sidebar", lay["rows"] == 1 and lay["barOver"] <= 0 and lay["sbOver"] <= 0, lay)
    page.locator("#sidebar").screenshot(path=str(SHOTS / "two-primary-sidebar-drag.png"))
    page.mouse.up()
    page.wait_for_timeout(400)
    check("dropped in the free space: second slot", calls(page)[-1] == ["demo-res", 2], calls(page))
    check("…and now there are two cards", len(page.evaluate(LAYOUT)["cards"]) == 2)
    check("no page errors", not errors, errors)
    page.close()

    print("a paired computer's primaries")
    page = browser.new_page(viewport={"width": 1100, "height": 760})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(STUB)
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function("document.querySelectorAll('#sidebar-sessions .sfb-peer-primary').length > 0", timeout=20000)
    tags = page.evaluate("[...document.querySelectorAll('#sidebar-sessions .sb-remote[data-rsid]')].map(r => [r.dataset.rsid, !!r.querySelector('.sfb-peer-primary')])")
    check("both of that computer's primary bots get the star tag, the third does not", tags == [["s1", True], ["s2", True], ["s3", False]], tags)
    check("no page errors", not errors, errors)
    page.close()
    browser.close()

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
