#!/usr/bin/env python3
"""The office's festival decorations (web/office_holidays.js calendar, web/office_holiday_draw.js drawings, office.html section 12.5,
Settings → Office → 節慶裝飾 in web/office.js).

Dates are always pinned (`__office.setNow`): today's date never decides a result.

What this checks, on office.html on its own (demo host) unless it says otherwise:
  - an ordinary day draws nothing; Christmas (Dec 1, 15, 26) draws the tree, the gifts, wreaths, the lights and the Santa hats; Dec 27
    nothing; Dec 31 and Jan 1 draw the party hats, confetti and the banner "新年快樂 / Happy New Year" with the coming year (2027 on both days
    of the 2026/27 turn) and no Christmas things; a festival the calendar knows but has no drawings (Dragon Boat, Lunar New Year,
    Halloween) draws nothing on its dates
  - Off draws nothing; a preview shows any festival with drawings right now (even while Off), a festival without drawings or an unknown id
    shows nothing; the preview is not written anywhere
  - the far view draws nothing but the tree
  - the twinkle: under "reduce motion" the lights hold still (the tree's pixels do not change); without it they change slowly
  - nobody's own accessories change (the automatic and chosen items are the same on and off a festival; the page writes nothing)
  - the decorations stay off the lobby's furniture, the seats, the rug and the wall pieces (the tree and gifts, the wreath and the banner
    against `lobbyLayout`); the room plates and labels are where they were
  - with a host: the settings' own mode and the preview picker; in the phone app (read only) the desktop's Off is honoured and the page
    writes nothing; the standalone page, a host page and the app page raise no error
  - Settings → Office → 節慶裝飾: choices, saved as `holiday: 'off'` with the seats (auto = no key), the preview never saved
Screenshots (Chromium): qa-shots/office-xmas-lobby.png, office-xmas-nordic.png, office-xmas-flat.png, office-newyear.png,
office-holiday-settings.png.
Needs playwright; SKIP without it. Run: .venv/bin/python tests_office_holidays_ui.py
"""
import functools
import http.server
import json
import pathlib
import sys
import threading

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP: playwright not installed")
    sys.exit(0)

HERE = pathlib.Path(__file__).resolve().parent
SHOTS = HERE / "qa-shots"
passed = failed = 0
ZERO = {"tree": 0, "gifts": 0, "wreaths": 0, "bulbs": 0, "hats": 0, "banner": 0, "confetti": 0}


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:500]}")


def serve():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    class Server(http.server.ThreadingHTTPServer):
        request_queue_size = 64
        daemon_threads = True
    srv = Server(("127.0.0.1", 0), functools.partial(Quiet, directory=str(HERE / "web")))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def new_page(browser, base, rm=False, w=1280, h=800):
    ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1, reduced_motion="reduce" if rm else "no-preference", locale="zh-TW")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
    page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
    page.goto(base + "/office.html")
    page.wait_for_function("window.__office && Object.keys(__office.assignments()).length >= 3", timeout=15000)
    page.evaluate("__office.pause(true)")
    page.wait_for_timeout(300)
    return ctx, page, errors


def day(page, y, m, d, hour=12):
    page.evaluate("(a) => __office.setNow(new Date(a[0], a[1] - 1, a[2], a[3]).getTime())", [y, m, d, hour])
    page.wait_for_timeout(650)
    return page.evaluate("__office.holiday()")


def stats(h):
    return {k: h["stats"].get(k, 0) for k in ZERO}


def far(page):
    page.mouse.move(640, 420)
    for _ in range(14):
        if page.evaluate("__office.lod()") == "far":
            break
        page.mouse.wheel(0, 500)
        page.wait_for_timeout(120)
    page.wait_for_timeout(900)
    return page.evaluate("__office.lod()") == "far"


def standalone(browser, base, shoot):
    print("dates")
    ctx, page, errors = new_page(browser, base)
    base_items = page.evaluate("__office.allItems()")
    base_signs = page.evaluate("__office.signs().map(s => [s.id, Math.round(s.x), Math.round(s.y), Math.round(s.w)])")
    for y, m, d, what in [(2026, 11, 10, "an ordinary day"), (2027, 3, 15, "an ordinary day in March"), (2026, 11, 30, "the day before Christmas"), (2026, 12, 27, "the day after Christmas"),
                          (2026, 12, 30, "Dec 30"), (2027, 1, 2, "Jan 2"), (2027, 6, 9, "Dragon Boat (no drawings yet)"), (2027, 2, 6, "Lunar New Year (no drawings yet)"),
                          (2026, 10, 31, "Halloween (no drawings yet)"), (2027, 9, 15, "Mid-Autumn (no drawings yet)"), (2026, 11, 26, "Thanksgiving (no drawings yet)"), (2027, 7, 4, "Independence Day (no drawings yet)")]:
        h = day(page, y, m, d)
        check(f"{y}-{m:02d}-{d:02d} {what}: nothing is drawn", h["id"] is None and stats(h) == ZERO, h)
    seated = sum(1 for p in page.evaluate("__office.people()") if p["kind"] in ("bot", "temp", "peertemp") and not p["gone"] and p["state"] != "asleep")
    for y, m, d in [(2026, 12, 1), (2026, 12, 15), (2026, 12, 26)]:
        h = day(page, y, m, d)
        s = stats(h)
        check(f"{y}-{m:02d}-{d:02d}: Christmas: a tree, 4 gifts, wreaths, a string of lights, Santa hats; no banner, no confetti",
              h["id"] == "christmas" and s["tree"] == 1 and s["gifts"] == 4 and s["wreaths"] >= 8 and s["bulbs"] >= 40 and 5 <= s["hats"] <= len(page.evaluate("__office.people()")) and s["banner"] == 0 and s["confetti"] == 0, h)
    check("…and the Santa hats are one to a person drawn (at most as many as there are seated people and walkers)", stats(day(page, 2026, 12, 15))["hats"] <= seated + 4, (stats(day(page, 2026, 12, 15)), seated))
    check("nobody's accessories changed on Christmas (automatic and chosen)", page.evaluate("__office.allItems()") == base_items)
    check("…and the room plates are where they were", page.evaluate("__office.signs().map(s => [s.id, Math.round(s.x), Math.round(s.y), Math.round(s.w)])") == base_signs)
    for y, m, d, yr in [(2026, 12, 31, 2027), (2027, 1, 1, 2027)]:
        h = day(page, y, m, d)
        s = stats(h)
        check(f"{y}-{m:02d}-{d:02d}: New Year: party hats, confetti, the banner with {yr}; no tree, wreaths or lights",
              h["id"] == "newyear" and h["year"] == yr and s["banner"] == 1 and s["confetti"] > 20 and s["hats"] >= 5 and s["tree"] == 0 and s["wreaths"] == 0 and s["bulbs"] == 0 and s["gifts"] == 0
              and "新年快樂" in h["stats"]["bannerText"] and "Happy New Year" in h["stats"]["bannerText"] and str(yr) in h["stats"]["bannerText"], h)
    check("nobody's accessories changed at New Year either", page.evaluate("__office.allItems()") == base_items)
    check("the page wrote nothing (no accessory or seat is kept for a festival)", page.evaluate("Object.keys(localStorage).filter(k => /items|seats/.test(k))") == [])

    print("off and preview")
    day(page, 2026, 12, 15)
    page.evaluate("__office.setHoliday({ mode: 'off' })")
    page.wait_for_timeout(600)
    h = page.evaluate("__office.holiday()")
    check("Off at Christmas: nothing is drawn", h["id"] is None and stats(h) == ZERO and h["mode"] == "off", h)
    page.evaluate("__office.setHoliday({ preview: 'christmas' })")
    page.wait_for_timeout(600)
    h = page.evaluate("__office.holiday()")
    check("…a preview shows Christmas even while Off (it is asked for on purpose)", h["id"] == "christmas" and stats(h)["tree"] == 1, h)
    page.evaluate("__office.setHoliday({ mode: 'auto', preview: null })")
    page.wait_for_timeout(600)
    check("auto again and no preview: Christmas by the date", page.evaluate("__office.holiday()")["id"] == "christmas")
    day(page, 2026, 11, 10)
    for pv, want in [("christmas", "christmas"), ("newyear", "newyear"), ("dragonBoat", None), ("lunarNewYear", None), ("nope", None), (None, None)]:
        page.evaluate("(p) => __office.setHoliday({ preview: p })", pv)
        page.wait_for_timeout(600)
        h = page.evaluate("__office.holiday()")
        check(f"on an ordinary day the preview {pv!r} shows {want or 'nothing'}", h["id"] == want and (want is not None or stats(h) == ZERO), h)
    page.evaluate("__office.setHoliday({ preview: 'newyear' })")
    page.wait_for_timeout(600)
    h = page.evaluate("__office.holiday()")
    check("the New Year preview says the coming year (2027 on Nov 10, 2026)", h["year"] == 2027 and "2027" in h["stats"]["bannerText"], h)
    page.evaluate("__office.setHoliday({ preview: null })")
    check("the preview is memory only: nothing in localStorage", page.evaluate("Object.keys(localStorage).filter(k => /holiday/i.test(k))") == [])

    print("far view and furniture")
    day(page, 2026, 12, 15)
    ok_far = far(page)
    h = page.evaluate("__office.holiday()")
    check("zoomed out (far view): only the tree is drawn", ok_far and h["stats"]["tree"] == 1 and all(stats(h)[k] == 0 for k in ("gifts", "wreaths", "bulbs", "hats", "banner", "confetti")), (ok_far, h))
    day(page, 2026, 12, 31)
    h = page.evaluate("__office.holiday()")
    check("…and nothing at all at New Year", stats(h) == ZERO, h)
    page.evaluate("__office.setMode('iso')")
    page.evaluate("__office.camTo('b:sec')")
    page.wait_for_timeout(600)
    lay = page.evaluate("__office.lobbyLayout()")
    tree_fp = (5.9, 7.3, 2.45, 3.95)      # the tree's trunk and the gifts' floor (x0, x1, y0, y1), world units
    hit = [f["id"] for f in lay["floor"] if f["x0"] < tree_fp[1] and f["x1"] > tree_fp[0] and f["y0"] < tree_fp[3] and f["y1"] > tree_fp[2]]
    rug = lay["rug"]
    check("the tree and its gifts stand clear of every piece of lobby furniture, every seat and the rug", not hit and not (rug["x0"] < tree_fp[1] and rug["x1"] > tree_fp[0] and rug["y0"] < tree_fp[3] and rug["y1"] > tree_fp[2]), (hit, rug))
    walls = lay["wall"]
    ban = (6.45, 8.14)
    wreath = (7.76, 8.16)
    clash = [w["id"] for w in walls if w["x0"] < ban[1] and w["x1"] > ban[0] or w["x0"] < wreath[1] and w["x1"] > wreath[0]]
    check("the banner and the lobby wreath hang clear of the whiteboard, the calendar and the TV", not clash, (clash, walls))
    ctx.close()
    return errors


def banner_clear(browser, base):
    print("the banner and the calendar's count badge")
    ctx, page, errors = new_page(browser, base)
    day(page, 2026, 12, 31)
    rows = []
    for theme in ("night", "wood", "nordic"):
        for mode in ("iso", "flat"):
            page.evaluate(f"__office.setTheme('{theme}')")
            page.evaluate(f"__office.setMode('{mode}')")
            page.wait_for_timeout(1400)
            for zoomed in (False, True):
                if zoomed:
                    page.evaluate("__office.camTo('b:sec')")
                else:
                    page.evaluate("__office.camTo('b:sec')")
                    page.mouse.move(640, 420)
                    for _ in range(3):
                        page.mouse.wheel(0, 200)
                        page.wait_for_timeout(150)
                page.wait_for_timeout(900)
                cal = page.evaluate("__office.wallQuads().cal")
                ban = page.evaluate("__office.holiday().banner")
                z = page.evaluate("__office.cam().z")
                right = max(p["x"] for p in cal)
                gap = ban["x0"] - right                       # the badge sits on the calendar's top right corner, 10 px (at the plate's scale) in radius
                rows.append((theme, mode, round(z, 2), round(gap, 1)))
    bad = [r for r in rows if r[3] < min(1.12, max(.72, r[2] * .95)) * 10 + 3]               # the badge is a 10 px (x the plates' scale) circle on the calendar's corner: its edge plus 3 px
    print('     gaps (style, view, zoom, px):', rows)
    check("the banner clears the calendar and its red badge with a gap, in 3D and flat, in all three styles, zoomed in and out", not bad and len(rows) == 12, (bad, rows))
    check("…no page error", not errors, errors[:3])
    ctx.close()


def twinkle(browser, base):
    print("twinkle")
    for rm in (True, False):
        ctx, page, errors = new_page(browser, base, rm=rm)
        day(page, 2026, 12, 15)
        page.evaluate("__office.camTo('b:sec')")
        page.wait_for_timeout(800)
        box = page.evaluate("__office.holiday().tree")
        clip = {"x": max(0, box["x0"]), "y": max(0, box["y0"]), "width": box["x1"] - box["x0"], "height": box["y1"] - box["y0"]}
        a = page.screenshot(clip=clip)
        page.wait_for_timeout(1700)
        b = page.screenshot(clip=clip)
        al = [page.evaluate("([i, t]) => __office.bulbAlpha(i, t)", [0, t]) for t in (0, 1.5, 3.7)]
        if rm:
            check("reduce motion: the page knows it, a bulb's light is the same at any time, and the tree's pixels do not change", page.evaluate("__office.reducedMotion()") and len(set(al)) == 1 and a == b, (al, a == b))
        else:
            check("without it the lights change slowly: a bulb's light differs over the seconds (but never jumps: 0.45–1) and the tree's pixels change", len(set(al)) == 3 and all(.44 <= v <= 1.0 for v in al) and a != b, (al, a == b))
        check(f"no page error (reduced motion {rm})", not errors, errors[:3])
        ctx.close()


def shots(browser, base):
    print("screenshots")
    for name, ms, theme, mode in [("office-xmas-lobby", (2026, 12, 15), "night", "iso"), ("office-xmas-nordic", (2026, 12, 15), "nordic", "iso"), ("office-xmas-flat", (2026, 12, 15), "wood", "flat"),
                                  ("office-newyear", (2026, 12, 31), "night", "iso")]:
        ctx, page, errors = new_page(browser, base, w=1280, h=800)
        day(page, *ms)
        page.evaluate(f"__office.setTheme('{theme}')")
        page.evaluate(f"__office.setMode('{mode}')")
        page.wait_for_timeout(1500)
        page.evaluate("__office.camTo('b:sec')")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(SHOTS / f"{name}.png"), clip={"x": 60, "y": 60, "width": 1160, "height": 560})
        check(f"{name}.png saved, no page error", not errors, errors[:3])
        ctx.close()


HOST_STUB = r"""
(() => {
const PREFS = %s, APPMODE = %s;
window.__calls = [];
const rec = (n, ...a) => window.__calls.push([n, ...a]);
if (APPMODE) window.SFOfficeApp = { v: 1, lang: 'zh', uiScale: 1, idiom: 'pad', prefs: PREFS, pairedIds: [], caps: { editBot: false, openChat: false }, active() {} };
window.SFOfficeHost = {
  lang: () => 'zh', uiScale: () => 1, boardOnly: () => false, isBoardKey: () => false,
  get: k => (rec('get', k), Object.prototype.hasOwnProperty.call(PREFS, k) ? PREFS[k] : null),
  set: (k, v) => rec('set', k),
  holidayPreview: () => %s,
  close: () => {}, objectsChanged: () => {}, editBot: () => false, md: t => t,
  sky: () => Promise.resolve({ success: true, place: { lat: 25, lon: 121, tz: 'Asia/Taipei', source: 'tz' }, weather: null, weather_on: true, credit: 'MET Norway' }),
  chat: { has: () => false, open: () => false, openUrl: () => {} },
  board: { detail: async () => ({ success: false }), schedules: async () => ({ ok: true, rows: [] }), canRequest: () => false, takeFocus: () => null },
  objects: { list: async () => ({ success: true, groups: [], items: [], total: 0 }), item: async () => ({ success: false }), action: async () => ({ success: false }), view: async () => ({ success: false }), live: async () => ({ success: true }) },
};
})();
"""


def with_host(browser, base):
    def page_with(prefs, app=False, preview="null"):
        page = browser.new_page(viewport={"width": 1100, "height": 760})
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.add_init_script(HOST_STUB % (json.dumps(prefs), json.dumps(app), preview))
        page.goto(base + "/office.html")
        page.wait_for_function("window.__office || window.Office", timeout=15000)
        page.wait_for_timeout(1200)
        page.evaluate("__office.pause(true)")
        return page, errs

    print("with a host / in the phone app")
    page, errs = page_with({})
    h = page.evaluate("(() => { __office.setNow(new Date(2026, 11, 15, 12).getTime()); return 1; })()")
    page.wait_for_timeout(700)
    check("the host keeps no choice: auto, Christmas is drawn", page.evaluate("__office.holiday().id") == "christmas")
    page.evaluate("Office.setHoliday({ mode: 'off' })")
    page.wait_for_timeout(600)
    check("Office.setHoliday (Settings while the office is open) takes them down at once", page.evaluate("__office.holiday().id") is None)
    check("…and the page itself never writes the choice", not page.evaluate("window.__calls.some(c => c[0] === 'set')"))
    check("…no page error", not errs, errs[:3])
    page.close()

    page, errs = page_with({"holiday": "off"})
    page.evaluate("__office.setNow(new Date(2026, 11, 15, 12).getTime())")
    page.wait_for_timeout(700)
    check("the host's prefs say off: nothing is drawn on Christmas", page.evaluate("__office.holiday().id") is None and page.evaluate("__office.holiday().mode") == "off")
    page.close()

    page, errs = page_with({}, preview='"newyear"')
    page.evaluate("__office.setNow(new Date(2026, 5, 1, 12).getTime())")
    page.wait_for_timeout(700)
    check("the settings' preview (host.holidayPreview) is picked up as the page loads: New Year in June", page.evaluate("__office.holiday().id") == "newyear")
    page.close()

    page, errs = page_with({"holiday": "off"}, app=True)
    page.evaluate("__office.setNow(new Date(2026, 11, 15, 12).getTime())")
    page.wait_for_timeout(700)
    check("the phone app honours the desktop's Off (read only)", page.evaluate("__office.holiday().id") is None)
    page.close()
    page, errs = page_with({"seats": {}}, app=True)
    page.evaluate("__office.setNow(new Date(2026, 11, 15, 12).getTime())")
    page.wait_for_timeout(700)
    h = page.evaluate("__office.holiday()")
    check("the phone app, auto: Christmas is drawn, and the page wrote nothing (no set call, no preview in the app)", h["id"] == "christmas" and not page.evaluate("window.__calls.some(c => c[0] === 'set')"), h)
    check("…no page error", not errs, errs[:3])
    page.close()


CFG = {"settings": {"language": "zh-TW", "experimental_bots": False, "experimental_office": True, "sidebar_open": True},
       "presets": [{"name": "Claude", "cmd": "claude", "icon": "C"}], "agent_roster": {}, "guide": {"tour": "done", "seen": "9.9.9"}}


def main_stub(prefs, prefs_ok=True):
    return """
if (window.top === window) {
window.__calls = []; window.__saved = []; window.__cfg = %s; window.__prefs = %s; const PREFS_OK = %s;
const R = v => Promise.resolve(typeof v === 'string' ? v : JSON.stringify(v));
window.pywebview = { api: new Proxy({}, { get: (t, prop) => {
  if (prop === 'then') return undefined;
  return (...args) => {
    window.__calls.push([prop, ...args]);
    switch (prop) {
      case 'get_config': return R(window.__cfg);
      case 'save_settings': window.__cfg.settings = JSON.parse(args[0]); return R(window.__cfg);
      case 'list_sessions': return R([]);
      case 'office_prefs': return PREFS_OK ? R({success: true, prefs: window.__prefs}) : Promise.reject(new Error('down'));
      case 'office_prefs_save': window.__saved.push(JSON.parse(args[0])); return R({success: true});
      case 'office_sky': return R({success: true, place: {lat: 25.05, lon: 121.5, tz: 'Asia/Taipei', source: 'tz'}, weather: null, weather_on: true, credit: 'MET Norway'});
      case 'guide_data': return R({success: true, features: [], tours: {}, state: {tour: 'done'}});
      default: return R('{}');
    }
  };
}})};
}
""" % (json.dumps(CFG), json.dumps(prefs), json.dumps(prefs_ok))


def main_window(browser, base, shoot):
    print("Settings → Office → 節慶裝飾")
    seats = {"seats": {"b:eng": "z:all:3"}, "mode": "iso"}

    def open_settings(prefs, ok=True):
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.add_init_script(main_stub(prefs, ok))
        page.goto(base + "/index.html")
        page.wait_for_function("window.SFOffice", timeout=20000)
        page.wait_for_timeout(500)
        page.evaluate("document.querySelectorAll('.modal-overlay.open').forEach(m => m.classList.remove('open'))")
        page.click("#btn-settings")
        page.click('#settings-tabs-bar [data-tab="office"]')
        page.wait_for_selector("#setting-office-holiday", state="attached", timeout=5000)
        page.wait_for_timeout(400)
        return page

    page = open_settings(seats)
    ui = page.evaluate("""() => { const m = document.getElementById('setting-office-holiday'), p = document.getElementById('setting-office-holiday-preview');
        return { mode: [...m.options].map(o => [o.value, o.textContent]), value: m.value, prev: [...p.options].map(o => [o.value, o.textContent]), pv: p.value,
                 panel: m.closest('.settings-tab-panel').id, label: document.querySelector('#sfo-holiday .sx-label').textContent, guide: m.dataset.guide }; }""")
    check("節慶裝飾 sits in Settings → Office: 自動（依日期） / 關閉, auto picked, with its guide mark",
          ui["panel"] == "settings-panel-office" and ui["mode"] == [["auto", "自動（依日期）"], ["off", "關閉"]] and ui["value"] == "auto" and ui["label"] == "節慶裝飾" and ui["guide"] == "office-holidays", ui)
    check("…the preview list has none and only the festivals that have drawings (聖誕節, 新年)", [o[0] for o in ui["prev"]] == ["", "newyear", "christmas"] and ui["pv"] == "" and "預覽" in ui["prev"][1][1], ui["prev"])
    if shoot:
        page.locator("#settings-panel-office .sx-card").screenshot(path=str(SHOTS / "office-holiday-settings.png"))
    page.select_option("#setting-office-holiday", "off")
    page.wait_for_timeout(400)
    saved = page.evaluate("window.__saved")
    check("Off is saved as holiday: 'off' together with the seats (office.json read first)", saved and saved[-1].get("holiday") == "off" and saved[-1].get("seats") == seats["seats"] and saved[-1].get("mode") == "iso", saved)
    n = len(saved)
    page.select_option("#setting-office-holiday-preview", "christmas")
    page.wait_for_timeout(300)
    check("the preview is held in memory only: nothing more is saved, and the office page is asked for it (host.holidayPreview)", len(page.evaluate("window.__saved")) == n and page.evaluate("SFOffice.host.holidayPreview()") == "christmas")
    page.select_option("#setting-office-holiday", "auto")
    page.wait_for_timeout(400)
    saved = page.evaluate("window.__saved")
    check("auto is saved as no key", "holiday" not in saved[-1] and saved[-1].get("seats") == seats["seats"], saved[-1])
    page.close()

    page = open_settings(dict(seats, holiday="off"))
    check("office.json says off: the picker starts on 關閉", page.evaluate("document.getElementById('setting-office-holiday').value") == "off")
    page.close()

    page = open_settings(seats, ok=False)
    page.select_option("#setting-office-holiday", "off")
    page.wait_for_timeout(500)
    check("office.json cannot be read: nothing is written, and the picker goes back", page.evaluate("window.__saved.length") == 0 and page.evaluate("document.getElementById('setting-office-holiday').value") == "auto")
    page.close()


def main():
    srv = serve()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    SHOTS.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        for engine in ("chromium", "webkit"):
            try:
                browser = getattr(pw, engine).launch()
            except Exception as e:
                print(f"SKIP {engine}: {str(e).splitlines()[0][:80]}")
                continue
            try:
                print(f"[{engine}]")
                errors = standalone(browser, base, engine == "chromium")
                check("no page error on the standalone page", not errors, errors[:3])
                twinkle(browser, base)
                banner_clear(browser, base)
                with_host(browser, base)
                main_window(browser, base, engine == "chromium")
                if engine == "chromium":
                    shots(browser, base)
            finally:
                browser.close()
    srv.shutdown()
    print(f"\nResults: {passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
