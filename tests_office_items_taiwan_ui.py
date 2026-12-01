#!/usr/bin/env python3
"""The Taiwan batch of accessories (office.html section 7.5): bubble tea, electric cooker, striped canvas tote, Formosan black
bear plush, Taipei 101 model, temple charm.

What this checks, on office.html on its own (demo host):
  - stability: adding items does not reshuffle anyone. The automatic accessories of 60 made-up staff (both desk kinds), 22 made-up
    interns and the demo roster are compared with the lists recorded from v0.67.3 BEFORE the items existed
    (tests_office_items_baseline.json). Staff must match exactly and never get one of the new items; an intern keeps the old pick or
    gets the bubble tea (a separate hash gate; the old pick is untouched), and some do
  - the six are in the library, marked `manual` (never auto-assigned) with Chinese and English names, no brand text, each in its slot
  - every one draws inside its spot on a blank canvas: 3D and flat view, a normal desk ('ny') and the secretary's ('nx'), every desk
    corner; the paint stays in the spot's width and not too tall
  - the library grid: each under its slot heading; click adds it to a bot, click again takes it off
  - the bubble tea shows on the desks (3D and flat); no console error
Screenshots (Chromium): qa-shots/office-boba-desk.png, office-taiwan-items.png (the six thumbnails), office-taiwan-desk-{iso,flat}.png.
Needs playwright; SKIP without it. Run: .venv/bin/python tests_office_items_taiwan_ui.py
"""
import functools
import http.server
import json
import pathlib
import re
import sys
import threading

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP: playwright not installed")
    sys.exit(0)

HERE = pathlib.Path(__file__).resolve().parent
SHOTS = HERE / "qa-shots"
BASE = json.loads((HERE / "tests_office_items_baseline.json").read_text(encoding="utf-8"))
NEW = {"boba": "side", "blackBear": "side", "taipei101": "side", "riceCooker": "floor", "toteBag": "floor", "templeCharm": "body"}
STATUS = re.compile(r"COL\.red|COL\.yellow|#f7768e|#e0af68|#ff[0-9a-f]{4}\b|steam|smoke|clock|timer|hourglass|warning|coffee", re.I)
BRANDS = re.compile(r"tatung|大同", re.I)
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:700]}")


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


def item_source(src, iid):
    m = re.search(r"\{ id: '%s',.*?(?=\n  \{ id: '|\n  // ──|\n\];)" % re.escape(iid), src, re.S)
    return m.group(0) if m else ""


def new_page(browser, base, w=1280, h=900):
    ctx = browser.new_context(viewport={"width": w, "height": h}, locale="zh-TW", device_scale_factor=2)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
    page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
    page.goto(base + "/office.html")
    page.wait_for_timeout(1500)
    page.evaluate("__office.pause(true)")
    return ctx, page, errors


def stability(page):
    # v0.69.x: the secretary desk's own lamp became the first accessory of a big-desk bot whenever a desk corner is left (there are two);
    # nothing else about the recorded lists changes
    side = {i["id"] for i in page.evaluate("__office.itemInfo()") if i["key"] == "side"}

    def recorded(items, big):
        return ["lamp"] + items if big and "lamp" not in items and sum(1 for i in items if i in side) < 2 else items
    people = page.evaluate("__office.people()")
    ny_seat = next(p["seat"] for p in people if p["kind"] == "bot" and p["seat"] and p["seat"].startswith("z:"))
    syn = [{"id": s["id"], "duty": s["duty"], "name": s["name"], "kind": s["kind"], "seat": ("sec" if s["seat"] == "sec" else ny_seat) if s["seat"] else None} for s in BASE["synthetic"]]
    got = page.evaluate("(l) => __office.autoFor(l)", syn)
    bots = [(b, g) for b, g in zip(BASE["synthetic"], got) if b["kind"] == "bot"]
    temps = [(b, g) for b, g in zip(BASE["synthetic"], got) if b["kind"] != "bot"]
    check(f"{len(bots)} made-up staff (normal and secretary desks) get exactly the accessories recorded from v0.67.3 (the secretary desk's lamp in front, now an accessory)",
          all(recorded(b["items"], b["seat"] == "sec") == g for b, g in bots), [(b["id"], b["items"], g) for b, g in bots if recorded(b["items"], b["seat"] == "sec") != g][:4])
    check("…the secretary desk gets the lamp in front, a normal desk never gets one that was not recorded", any(g[:1] == ["lamp"] and b["seat"] == "sec" for b, g in bots) and all(g == b["items"] for b, g in bots if b["seat"] != "sec"))
    check("…and none of them is ever given one of the six new items", not any(i in NEW for _, g in bots for i in g))
    check(f"{len(temps)} made-up interns keep the recorded pick or get the bubble tea", all(g == b["items"] or g == ["boba"] for b, g in temps), [(b["id"], b["items"], g) for b, g in temps if g != b["items"] and g != ["boba"]][:4])
    n_boba = sum(1 for b, g in temps if g == ["boba"])
    check(f"…some interns do get the bubble tea ({n_boba} of {len(temps)}), most do not", 1 <= n_boba <= len(temps) // 2, n_boba)
    check("…an intern that does not keep exactly the old pick (the pool did not move)", all(g == b["items"] for b, g in temps if g != ["boba"]))
    demo = page.evaluate("__office.allItems()")
    kinds = {p["key"]: p["kind"] for p in page.evaluate("__office.people()")}
    ok = all((demo[k] == recorded(v, k == "b:sec")) if kinds.get(k) not in ("temp", "peertemp") else (demo[k] == v or demo[k] == ["boba"]) for k, v in BASE["demo"].items() if k in demo)
    check(f"the demo roster ({len(BASE['demo'])} people): staff the same as recorded, an intern the same or the bubble tea", ok and set(BASE["demo"]) <= set(demo), {k: (v, demo.get(k)) for k, v in BASE["demo"].items() if demo.get(k) != (recorded(v, k == "b:sec") if kinds.get(k) not in ("temp", "peertemp") else v)}.__repr__())
    ids = page.evaluate("__office.itemIds()")
    check("the old thirty-nine items are still first, in the same order; the six come after", ids[:len(BASE["ids"])] == BASE["ids"] and set(ids[len(BASE["ids"]):]) == set(NEW), ids[len(BASE["ids"]):])


def probe(page, info):
    people = page.evaluate("__office.people()")
    ny_seat = next(p["seat"] for p in people if p["kind"] == "bot" and p["seat"] and p["seat"].startswith("z:"))
    seats = {"ny": ny_seat, "nx": "sec"}
    bad_throw, bad_empty, bad_out, bad_tall, seen = [], [], [], [], 0
    for iid, key in NEW.items():
        for face, seat in seats.items():
            for flat in (False, True):
                idx = 0
                while True:
                    try:
                        r = page.evaluate("([i, s, f, k]) => __office.itemProbe(i, s, f, k)", [iid, seat, flat, idx])
                    except Exception as e:
                        bad_throw.append((iid, face, flat, idx, str(e)[:120]))
                        break
                    tag = (iid, face, "flat" if flat else "iso", idx)
                    if r is None:
                        bad_throw.append((*tag, "no seat"))
                        break
                    if r.get("spot", 1) is None:
                        break
                    seen += 1
                    bb, rc = r["bbox"], r["rect"]
                    if bb is None:
                        bad_empty.append(tag)
                    else:
                        tol = 2.5
                        if bb["x0"] < rc["x0"] - tol or bb["x1"] > rc["x1"] + tol:
                            bad_out.append((*tag, "x", round(bb["x0"] - rc["x0"], 1), round(rc["x1"] - bb["x1"], 1)))
                        if key in ("side", "floor") and bb["y1"] > rc["y1"] + 3:
                            bad_out.append((*tag, "below", round(bb["y1"] - rc["y1"], 1)))
                        if key == "side" and rc["y1"] - bb["y0"] > 34:
                            bad_tall.append((*tag, round(rc["y1"] - bb["y0"], 1)))
                        if key == "floor" and rc["y1"] - bb["y0"] > 40:
                            bad_tall.append((*tag, round(rc["y1"] - bb["y0"], 1)))
                        if key == "body" and (bb["x0"] < rc["x0"] or bb["x1"] > rc["x1"] or bb["y0"] < rc["y0"] or bb["y1"] > rc["y1"]):
                            bad_out.append((*tag, "outside the body box", bb, rc))
                    if key != "side":
                        break
                    idx += 1
                    if idx > 4:
                        break
    check(f"the six draw without throwing and paint something: 3D and flat, 'ny' and the secretary's 'nx' desk ({seen} draws)", not bad_throw and not bad_empty and seen >= 6 * 4, (bad_throw[:3], bad_empty[:3], seen))
    check("…and stay inside their spot's width (and not below it), in every view", not bad_out, bad_out[:6])
    check("…and are not taller than a small desk object (34 px; a floor item 40 px)", not bad_tall, bad_tall[:4])


def run(browser, base, src, shoot):
    ctx, page, errors = new_page(browser, base)
    stability(page)
    info = page.evaluate("__office.itemInfo()")
    flags = {f["id"]: f for f in page.evaluate("__office.itemFlags()")}
    by = {i["id"]: i for i in info}
    check("the six are in the library, each in its own slot", all(i in by and by[i]["key"] == k for i, k in NEW.items()), {i: by.get(i) for i in NEW if i not in by or by[i]["key"] != NEW[i]})
    check("…every one is manual (never auto-assigned) with at least three keywords, the bubble tea is also an intern's alternative", all(flags[i]["manual"] and by[i]["tags"] >= 3 for i in NEW) and flags["boba"]["tempAlt"] and not any(f["manual"] for i, f in flags.items() if i not in NEW), {i: flags[i] for i in NEW})
    check("…none is a generic or temp item (the old pools are unchanged)", not any(by[i]["generic"] or by[i]["temp"] for i in NEW))
    check("…Chinese and English names, the English without CJK, no brand text in names or drawing code",
          all(re.search(r"[一-鿿]", by[i]["zh"]) and by[i]["en"] and not re.search(r"[一-鿿]", by[i]["en"]) and not BRANDS.search(by[i]["zh"] + by[i]["en"] + item_source(src, i)) for i in NEW))
    bad = [i for i in NEW if not item_source(src, i) or STATUS.search(item_source(src, i))]
    check("…and none draws a status sign (red!, warning yellow, steam, smoke, a clock, coffee)", not bad, [(i, STATUS.search(item_source(src, i))) for i in bad])
    probe(page, info)

    # ---- the library grid ----
    people = page.evaluate("__office.people()")
    bots = [p for p in people if p["kind"] == "bot" and not p["gone"]]
    loops = [m["key"] for m in page.evaluate("__office.loopMarks()")]
    free = [p for p in bots if p["seat"] and p["seat"].startswith("z:") and page.evaluate("(k) => __office.deskInfo(k)", p["key"]) is None and p["key"] not in loops]
    free.sort(key=lambda p: p["state"] not in ("working", "idle", "done"))      # a quiet one first: the red ! of a waiting bot sits over the desk in the screenshots
    bot = free[0]["key"]
    page.evaluate("(k) => __office.follow(k)", bot)
    page.wait_for_selector("#pItems [data-act=toggle]")
    page.click("#pItems [data-act=toggle]")
    page.wait_for_selector("#pItems .igrid button")
    under = page.evaluate("""() => { const out = []; let cur = null; for (const el of document.querySelectorAll('#pItems .igrid > *')) { if (el.classList.contains('ihead')) cur = el.dataset.slot; else out.push([el.dataset.item, cur]); } return out; }""")
    d = dict(under)
    check("the grid has the six, each under the heading of its own slot", all(d.get(i) == k for i, k in NEW.items()), {i: d.get(i) for i in NEW})

    def mine():
        return page.evaluate("(k) => __office.items(k)", bot)

    def press(iid):
        page.click(f"#pItems .igrid button[data-item='{iid}']")
        page.wait_for_timeout(100)
    for iid in NEW:
        press(iid)
        a = iid in mine()
        press(iid)
        check(f"[{iid}] click adds it to the bot, click again takes it off", a and iid not in mine(), mine())
    # a full desk with the new ones, then look at it
    for iid in ("boba", "blackBear", "riceCooker", "templeCharm"):
        press(iid)
    page.evaluate("__office.unfollow()")
    page.wait_for_timeout(300)
    for mode in ("iso", "flat"):
        page.evaluate("(m) => __office.setMode(m)", mode)
        page.wait_for_timeout(1300)
        page.evaluate("(k) => __office.camTo(k)", bot)
        page.wait_for_timeout(600)
        page.evaluate("__office.resetPerf()")
        page.wait_for_timeout(900)
        pf = page.evaluate("__office.perf()")
        check(f"[{mode}] the bot's desk with the new items draws (near view)", pf and pf["items"] >= 3 and pf["lod"] == "near", pf)
        if shoot:
            page.screenshot(path=str(SHOTS / f"office-taiwan-desk-{mode}.png"), clip={"x": 340, "y": 220, "width": 600, "height": 460})
    if shoot:   # the bubble tea on the secretary's desk (a quiet one: no red ! over it), and the six thumbnails side by side
        page.evaluate("__office.setMode('iso')")
        page.wait_for_timeout(1300)
        page.evaluate("() => __office.follow('b:sec')")
        page.wait_for_selector("#pItems [data-act=toggle]")
        if not page.query_selector("#pItems .igrid button"):
            page.click("#pItems [data-act=toggle]")
        page.wait_for_selector("#pItems .igrid button")
        for iid in ("boba", "blackBear"):
            if iid not in page.evaluate("() => __office.items('b:sec')"):
                press_sec = f"#pItems .igrid button[data-item='{iid}']"
                page.click(press_sec)
                page.wait_for_timeout(100)
        page.evaluate("__office.unfollow()")
        page.wait_for_timeout(300)
        page.evaluate("(k) => __office.camTo(k)", "b:sec")
        page.wait_for_timeout(900)
        page.screenshot(path=str(SHOTS / "office-boba-desk.png"), clip={"x": 440, "y": 270, "width": 400, "height": 300})
        page.evaluate("(k) => __office.follow(k)", bot)
        page.wait_for_selector("#pItems [data-act=toggle]")
        if not page.query_selector("#pItems .igrid button"):
            page.click("#pItems [data-act=toggle]")
        page.wait_for_selector("#pItems .igrid button")
        srcs = page.evaluate("(ids) => ids.map(i => [i, document.querySelector(`#pItems .igrid button[data-item='${i}'] span`).textContent, document.querySelector(`#pItems .igrid button[data-item='${i}'] img`).src])", list(NEW))
        sheet = ctx.new_page()
        sheet.set_viewport_size({"width": 960, "height": 690})
        cells = "".join(f"<div style='margin:8px;text-align:center;color:#c0caf5;font:13px sans-serif'><img src='{s}' style='width:288px;height:288px'><br>{n}</div>" for _, n, s in srcs)
        sheet.set_content(f"<body style='background:#14151f;margin:0;display:flex;flex-wrap:wrap;justify-content:center'>{cells}</body>")
        sheet.screenshot(path=str(SHOTS / "office-taiwan-items.png"))
        sheet.close()
    check("no console error", not errors, errors[:5])
    ctx.close()


def main():
    SHOTS.mkdir(exist_ok=True)
    src = (HERE / "web" / "office.html").read_text(encoding="utf-8")
    srv = serve()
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
                    print(f"[{engine}]")
                    run(browser, base, src, engine == "chromium")
                finally:
                    browser.close()
        finally:
            srv.shutdown()
    print(f"\nResults: {passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)


main()
