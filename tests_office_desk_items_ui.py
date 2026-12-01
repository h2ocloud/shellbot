#!/usr/bin/env python3
"""Accessories on the lobby's big desks (web/office.html: deskRoom, autoItems, toggleItem, drawSeatNear) and on a normal desk.

Reported as: "the lamp on his desk by default cannot be swapped out and it overlaps" and "some of the new accessories I cannot put
on: I pick them and nothing changes". What this checks, on office.html on its own (demo host), Chromium, two primary bots so both
big desks ('sec', 'sec2') and a normal team desk are there:
  - the big desk's lamp is an ordinary accessory (the first corner of an automatic list), not a fixture painted by the desk:
    it is in the person's list and drawn on the first corner, picking it in the library takes it off and the desk is then bare
    (no lamp-coloured pixels left), a second accessory goes on that corner without a lamp under it
  - capacity is the desk's own spots: a big desk has 2 corners (it used to count 3, so the 3rd pick was never drawn), minus the
    one the deliverables pile takes; the wall board of a bot that runs a loop shows the calendar
  - every item of the library, picked one after the other (two rounds, so the slots fill up and replace each other), on a normal desk
    and on both big desks, with nothing special, with a deliverables pile on the desk, and with a loop running: the pick is either
    drawn by the desk (and in the person's list) or refused with a message that says why; nothing in the list is left undrawn
    without the chip saying so; never a click that does nothing and says nothing
  - the picture really changes when a floor item, a 3rd corner item and a wall item are picked on a big desk, 3D and flat
Needs playwright; SKIP without it. Run: .venv/bin/python tests_office_desk_items_ui.py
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
passed = failed = 0
DUTY = "工程 程式 研究 文件 秘書 行政 設計 閱讀 排程 維運 監控 編輯"   # matches many items, so the automatic lists are full
SEATS = (("b:dev", "a normal desk"), ("b:lead", "the secretary's desk"), ("b:aide", "the second primary's desk"))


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


def bot(i, name, shape, color, team, primary, created):
    return {"id": i, "name": name, "avatar": {"shape": shape, "color": color}, "team": team, "primary": primary,
            "created_at": f"2026-09-{10 + created:02d}T09:00:00+08:00", "duty": DUTY, "state": "idle"}


SNAP = {"bots": [bot("lead", "示範主管", "star", "purple", "營運組", True, 0), bot("aide", "示範助理", "round", "teal", "營運組", 2, 1),
                 bot("dev", "示範專員", "hex", "blue", "工程組", False, 2)], "temps": [], "peers": [], "handoffs": [], "helpers": []}

# a region of the canvas: what changed since grab(), and the lamp-coloured pixels in it
JS = """
window.__grab = (name, r) => { const c = document.getElementById('stage'), x = c.getContext('2d'); window.__g = window.__g || {};
  window.__g[name] = x.getImageData(Math.max(0, r.x0 | 0), Math.max(0, r.y0 | 0), Math.max(1, (r.x1 - r.x0) | 0), Math.max(1, (r.y1 - r.y0) | 0)).data; };
window.__diff = (name, r) => { const c = document.getElementById('stage'), x = c.getContext('2d'), a = window.__g[name],
  b = x.getImageData(Math.max(0, r.x0 | 0), Math.max(0, r.y0 | 0), Math.max(1, (r.x1 - r.x0) | 0), Math.max(1, (r.y1 - r.y0) | 0)).data; let n = 0;
  for (let i = 0; i < a.length; i += 4) if (Math.abs(a[i] - b[i]) + Math.abs(a[i + 1] - b[i + 1]) + Math.abs(a[i + 2] - b[i + 2]) > 40) n++; return n; };
window.__warm = r => { const c = document.getElementById('stage'), x = c.getContext('2d'),
  d = x.getImageData(Math.max(0, r.x0 | 0), Math.max(0, r.y0 | 0), Math.max(1, (r.x1 - r.x0) | 0), Math.max(1, (r.y1 - r.y0) | 0)).data; let n = 0;
  for (let i = 0; i < d.length; i += 4) if (d[i] > 175 && d[i + 1] > 135 && d[i + 1] < 205 && d[i + 2] < 135 && d[i] - d[i + 2] > 70) n++; return n; };
"""


def seat_of(page, key):
    """The seat key (deskSpots) of a person's entity key."""
    return page.evaluate("__office.assignments()")[key[2:]]


def region(page, seat_key, what):
    """Screen rectangle around a desk spot ('side0', 'side1', 'floor', 'wall'), up to 30 px above it (things stand on the desk)."""
    d = page.evaluate("k => __office.deskSpots(k)", seat_of(page, seat_key))
    sp = d["spots"]
    if what.startswith("side"):
        s = sp["side"][int(what[4:])]
    else:
        s = sp[what]
    if what == "wall":
        xs = [(s["x0"], s["y0"], s["z"]), (s["x1"], s["y1"], s["z"]), (s["x0"], s["y0"], s["z"] + 26), (s["x1"], s["y1"], s["z"] + 26)]
    else:
        xs = [(s["x"] + u * s["w"], s["y"] + v * s["h"], s["z"] + z) for u in (0, 1) for v in (0, 1) for z in (0, 30)]
    pts = [page.evaluate("p => __office.proj(p[0], p[1], p[2])", p) for p in xs]
    return {"x0": min(p["x"] for p in pts) - 3, "x1": max(p["x"] for p in pts) + 3, "y0": min(p["y"] for p in pts) - 3, "y1": max(p["y"] for p in pts) + 3}


srv = serve()
base = f"http://127.0.0.1:{srv.server_port}"
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    errors = []
    page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
    page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
    page.goto(base + "/office.html")
    page.wait_for_timeout(1000)
    page.evaluate("__office.pause(true)")
    page.evaluate("__office.setNow(new Date(2026, 5, 10, 12).getTime())")      # no festival: no hats, no tree
    page.add_script_tag(content=JS)
    page.evaluate("s => Office.update(s)", SNAP)
    page.wait_for_timeout(500)
    objs = page.evaluate("__office.objects().objects")
    ids = page.evaluate("__office.itemIds()")
    info = {i["id"]: i for i in page.evaluate("__office.itemInfo()")}

    def feed(pile=False, loop=False):
        s = json.loads(json.dumps(SNAP))
        for b in s["bots"]:
            if loop:
                b["loop"] = {"kind": "loop", "status": "sleeping", "next_ts": 1e12, "delay": 60, "rounds": 2}
        o = [x for x in objs if x.get("id") != "deliverables"]
        if pile:
            o.append({"id": "deliverables", "title": "交付物", "furniture": "none", "place": "button", "button": True, "badge": 1, "filters": [], "sorts": [], "actions": [],
                      "by_owner": {k: {"count": 2, "new": 1, "types": ["md"]} for k in ("b:lead", "b:aide", "b:dev")}})
        s["objects"] = o
        page.evaluate("s => Office.update(s)", s)
        page.wait_for_timeout(350)

    def open_panel(key):
        page.evaluate("k => __office.follow(k)", key)
        page.wait_for_timeout(200)
        if page.query_selector("#pItems [data-act=auto]"):
            page.click("#pItems [data-act=auto]")
            page.wait_for_timeout(80)
        if not page.query_selector("#pItems .igrid"):
            page.click("#pItems [data-act=toggle]")
            page.wait_for_timeout(80)

    def drawn(placed, i):
        return any(q["id"] == i and (q["spot"] or q["k"] in ("head", "body")) for q in placed)

    page.evaluate("__office.setArea('lobby', true)")
    page.wait_for_timeout(500)

    # ── the lamp ──
    print("the big desk's lamp is an accessory")
    feed()
    for key, who in SEATS[1:]:
        open_panel(key)
        items = page.evaluate("k => __office.items(k)", key)
        placed = page.evaluate("k => __office.placed(k)", key)
        side = [q["id"] for q in placed if q["k"] == "side"]
        check(f"{who}: the lamp is in the automatic list (not painted by the desk) and sits on the first corner", "lamp" in items and side[:1] == ["lamp"], (items, placed))
        # take everything off: the desk is bare, no lamp-coloured pixel is left
        for i in page.evaluate("k => __office.items(k)", key):
            if info[i]["key"] in ("side", "front", "floor", "wall"):
                page.click(f"#pItems [data-item={i}]")
        page.wait_for_timeout(250)
        r = region(page, key, "side0")
        warm = page.evaluate("r => __warm(r)", r)
        check(f"{who}: every accessory taken off in the library, the first corner is bare (no lamp is painted by the desk itself)", warm <= 2 and page.evaluate("k => __office.placed(k)", key) == [q for q in page.evaluate("k => __office.placed(k)", key) if q["k"] in ("head", "body")], warm)
        # the lamp back on: the picture changes; then a book stack on the same corner replaces nothing else and draws on its own
        page.evaluate("r => __grab('c', r)", r)
        page.click("#pItems [data-item=lamp]")
        page.wait_for_timeout(250)
        check(f"{who}: picking the lamp puts it back (it shows)", page.evaluate("r => __diff('c', r)", r) > 15, page.evaluate("r => __diff('c', r)", r))
        page.click("#pItems [data-item=lamp]")
        page.wait_for_timeout(200)
        page.click("#pItems [data-item=books]")
        page.wait_for_timeout(250)
        placed = page.evaluate("k => __office.placed(k)", key)
        check(f"{who}: another corner accessory takes the first corner on its own, no lamp under it", [q["id"] for q in placed if q["k"] == "side"] == ["books"], placed)

    # ── capacity is the desk's spots ──
    print("capacity")
    feed()
    for key, who in SEATS:
        open_panel(key)
        sp = page.evaluate("k => __office.deskSpots(k)", seat_of(page, key))["spots"]
        for i in [i for i in ids if info[i]["key"] == "side"][:6]:
            page.click(f"#pItems [data-item={i}]")
            page.wait_for_timeout(40)
        n_side = sum(1 for i in page.evaluate("k => __office.items(k)", key) if info[i]["key"] == "side")
        check(f"{who}: {len(sp['side'])} corner spots; after six corner picks the list holds {n_side}, never more than the spots", n_side <= len(sp["side"]) and len(sp["side"]) == 2, (n_side, sp["side"]))
    feed(pile=True)
    open_panel("b:lead")
    for i in ("dualMonitor", "duck", "books", "magnifier"):
        page.click(f"#pItems [data-item={i}]")
        page.wait_for_timeout(60)
    items = page.evaluate("__office.items('b:lead')")
    placed = page.evaluate("__office.placed('b:lead')")
    check("with a deliverables pile on the desk, the corners left for accessories is 1: the list holds one corner item and it is drawn",
          sum(1 for i in items if info[i]["key"] == "side") == 1 and all(drawn(placed, i) for i in items), (items, placed))

    # ── every item, picked one after the other ──
    print("every item in the library, picked on a normal desk and on both big desks")
    for scen, pile, loop in (("nothing special", False, False), ("a deliverables pile on the desk", True, False), ("a loop running", False, True)):
        feed(pile=pile, loop=loop)
        for key, who in SEATS:
            open_panel(key)
            bad, silent, undrawn_chip, picks = [], [], [], 0
            for rnd in range(2):
                for i in ids:
                    page.evaluate("document.getElementById('toast').innerHTML = ''")
                    before = page.evaluate("k => __office.items(k)", key)
                    page.click(f"#pItems [data-item={i}]")
                    page.wait_for_timeout(35)
                    after = page.evaluate("k => __office.items(k)", key)
                    if i in before:
                        continue                      # that click took it off
                    picks += 1
                    placed = page.evaluate("k => __office.placed(k)", key)
                    toast = page.evaluate("document.getElementById('toast').textContent")
                    if i in after:
                        if not drawn(placed, i):
                            bad.append((i, "picked, in the list, not drawn", toast))
                    elif not toast:
                        silent.append(i)              # refused with no message
                    # whatever the list holds must be drawn; an old pick the pile pushed off is allowed only if the chip is dimmed
                    off = [x for x in after if not drawn(placed, x)]
                    dim = page.evaluate("() => [...document.querySelectorAll('#pItems .ichip.off')].length")
                    if off and dim != len(off):
                        undrawn_chip.append((i, off, dim))
            check(f"{who}, {scen}: {picks} picks, each one is drawn or refused with a message", not bad and not silent, (bad[:3], silent[:3]))
            check(f"{who}, {scen}: nothing stays in the list undrawn without a dimmed chip", not undrawn_chip, undrawn_chip[:3])

    # ── the six Taiwan items (manual: true), one check each ──
    # Reported: bubble tea added to the first primary's desk (a chief of staff with a deliverables pile) changed nothing. The pile takes
    # the last desk corner, and the library still counted the corner it had taken; the three desk-corner items of the six
    # (bubble tea, black bear, Taipei 101) were picked, listed and never drawn. Floor and body items were never the problem.
    print("the six Taiwan items on a desk that has a deliverables pile")
    SIX = ("boba", "riceCooker", "toteBag", "blackBear", "taipei101", "templeCharm")
    feed(pile=True, loop=True)
    for i in SIX:
        res = []
        for key, who in SEATS[:2]:
            open_panel(key)
            page.evaluate("document.getElementById('toast').innerHTML = ''")
            page.click(f"#pItems [data-item={i}]")
            page.wait_for_timeout(80)
            toast = page.evaluate("document.getElementById('toast').textContent")
            items = page.evaluate("k => __office.items(k)", key)
            placed = page.evaluate("k => __office.placed(k)", key)
            res.append((who, i in items and drawn(placed, i), toast, [x for x in items if not drawn(placed, x)]))
        check(f"{i}: picked in the library on a normal desk and on the first primary's desk, both with a pile and a loop: it is on the desk and every old pick is too (or the message says what went)",
              all(ok and not undrawn for _, ok, _, undrawn in res), res)

    # ── the loop's wall board, said out loud ──
    print("loop: the wall board")
    feed(loop=True)
    open_panel("b:dev")
    page.evaluate("document.getElementById('toast').innerHTML = ''")
    page.click("#pItems [data-item=poster]")
    page.wait_for_timeout(100)
    msg = page.evaluate("document.getElementById('toast').textContent")
    check("a wall item for a bot that runs a loop is refused and the message says the wall board shows the calendar", "poster" not in page.evaluate("__office.items('b:dev')") and ("calendar" in msg.lower() or "行事曆" in msg), msg)
    page.evaluate("document.getElementById('toast').innerHTML = ''")
    page.click("#pItems [data-item=calendar]")
    page.wait_for_timeout(100)
    check("…the calendar itself goes on", "calendar" in page.evaluate("__office.items('b:dev')") and drawn(page.evaluate("__office.placed('b:dev')"), "calendar"))

    # ── the picture changes (3D and flat) ──
    print("the picture changes on a big desk")
    feed()
    for flat in (False, True):
        page.evaluate("f => __office.setMode(f ? 'flat' : 'iso')", flat)
        page.wait_for_timeout(900)
        for key, who in SEATS[1:]:
            open_panel(key)
            for i in page.evaluate("k => __office.items(k)", key):
                if info[i]["key"] in ("side", "floor", "wall"):
                    page.click(f"#pItems [data-item={i}]")
            page.wait_for_timeout(250)
            for pick, spot in (("books", "side0"), ("duck", "side1"), ("riceCooker", "floor"), ("toteBag", "floor"), ("corkBoard", "wall"), ("dino", "side1")):
                r = region(page, key, spot)
                page.evaluate("r => __grab('p', r)", r)
                page.click(f"#pItems [data-item={pick}]")
                page.wait_for_timeout(250)
                n = page.evaluate("r => __diff('p', r)", r)
                check(f"{'flat' if flat else '3D'}, {who}: picking {pick} ({spot}) changes the picture ({n} pixels)", n > 12, n)
    page.evaluate("__office.setMode('iso')")
    check("no page errors", not errors, errors)
    browser.close()

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
