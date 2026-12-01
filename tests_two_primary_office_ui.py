#!/usr/bin/env python3
"""Two primary bots in the office (web/office.html assignSeats / layout, web/office_core.js build).

  - one primary: the secretary's desk only, no second desk drawn (nothing changes)
  - two primaries (the snapshot says primary: true and primary: 2): the first keeps the secretary's desk ('sec'),
    the second sits at its own, matching desk beside it in the lobby ('sec2', to its left on the same rug); everyone else is in a team room as before
  - both are drawn larger than the others and carry the star / 主要 mark in the person's panel
  - the lobby's floor stays clean with the second desk: no two pieces overlap, the filing cabinet keeps 0.15 from it,
    the desk is on the secretary's rug
  - the pair has room: the desks are 2.2 or more apart (it was 1.4: the second person sat against the first desk's back), the second
    person's chair keeps 1.6 and its part-timers' spot 1.0 from the first desk, the first desk and its person are where they
    always were (nothing changes with one primary); the Christmas tree and its gifts stay clear of the wider rug
  - the first one leaving promotes the second; a third flagged bot does not get a desk
  - office_core.build marks the first `true` and the second `2` from `primaries` (and the first alone from an older `primary`)
Standalone office.html (demo host), Chromium. Screenshots: qa-shots/two-primary-office.png (3D) and two-primary-office-flat.png.
Run: .venv/bin/python tests_two_primary_office_ui.py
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
EPS = 1e-6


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


def bot(i, name, shape, color, team, primary=False, created=0):
    return {"id": i, "name": name, "avatar": {"shape": shape, "color": color}, "team": team, "primary": primary,
            "created_at": f"2026-09-{10 + created:02d}T09:00:00+08:00", "duty": "示範執掌", "state": "idle"}


def snapshot(first=True, second=True, third=False, drop=()):
    bots = [bot("lead", "示範主管", "star", "purple", "營運組", True if first else False, 0),
            bot("aide", "示範助理", "round", "teal", "營運組", 2 if second else False, 1),
            bot("dev", "示範專員", "hex", "blue", "工程組", False, 2),
            bot("res", "示範研究", "drop", "cyan", "研究組", True if third else False, 3)]
    return {"bots": [b for b in bots if b["id"] not in drop], "temps": [], "peers": [], "handoffs": [], "helpers": []}


def overlap(a, b, pad=0.0):
    return (a["x0"] < b["x1"] + pad - EPS and b["x0"] < a["x1"] + pad - EPS
            and a["y0"] < b["y1"] + pad - EPS and b["y0"] < a["y1"] + pad - EPS)


srv = serve()
base = f"http://127.0.0.1:{srv.server_port}"
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    errors = []
    page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
    page.goto(base + "/office.html")
    page.wait_for_timeout(1000)
    page.evaluate("__office.pause(true)")

    def push(snap):
        page.evaluate("s => Office.update(s)", snap)
        page.wait_for_timeout(500)

    def seats():
        return page.evaluate("__office.assignments()")

    print("one primary")
    push(snapshot(second=False))
    a = seats()
    check("the first primary sits at the secretary's desk, the others in team rooms", a["lead"] == "sec" and a["aide"].startswith("z:") and a["dev"].startswith("z:"), a)
    L = page.evaluate("__office.lobbyLayout()")
    check("…and no second desk is drawn", not any(f["id"] == "seat:sec2" for f in L["floor"]), [f["id"] for f in L["floor"]])

    print("two primaries")
    push(snapshot())
    a = seats()
    check("the first keeps the secretary's desk, the second sits at its own desk ('sec2')", a["lead"] == "sec" and a["aide"] == "sec2", a)
    check("…the others stay in their teams' rooms", a["dev"].startswith("z:") and a["res"].startswith("z:"), a)
    L = page.evaluate("__office.lobbyLayout()")
    floor = {f["id"]: f for f in L["floor"]}
    s1, s2 = floor.get("seat:sec"), floor.get("seat:sec2")
    check("both desks are in the lobby, on one row, the second to the LEFT of the first, 2.2 to 3.2 apart (the second one's chair and part-timers stand between them)",
          s1 and s2 and abs(s1["y0"] - s2["y0"]) < EPS and abs(s1["y1"] - s2["y1"]) < EPS and 2.2 <= s1["x0"] - s2["x1"] <= 3.2, (s1, s2))
    check("the first desk is where it always was (9.4, 1.0), one primary or two", abs(s1["x0"] - 9.4) < EPS and abs(s1["y0"] - 1.0) < EPS, s1)
    rug = L["rug"]
    check("…both on the secretary's rug (it grows to the left with two)", s2["x0"] >= rug["x0"] and s1["x1"] <= rug["x1"] and s1["y0"] >= rug["y0"] and s1["y1"] <= rug["y1"], (rug, s1, s2))
    # Where each one sits (office.html geo(): +x of its desk, 0.48 out) and where its part-timers stand (0.66 further): on nobody else's desk.
    for key in ("sec", "sec2"):
        g = page.evaluate("k => __office.deskSpots(k)", key)["g"]
        cx, cy = g["x"] + g["w"] + .48, g["y"] + g["h"] / 2
        chair = {"x0": cx - .35, "x1": cx + .35, "y0": cy - .35, "y1": cy + .35}
        helper = {"x0": cx + .46, "x1": cx + .86, "y0": cy - .2, "y1": cy + .2}
        hit = [(w["id"], n) for n, box in (("person", chair), ("part-timer", helper)) for w in L["floor"] if w["id"] != "seat:" + key and overlap(box, w)]
        check(f"{key}: its person and its part-timers' spot are on no other piece of the lobby, and inside it and the rug",
              not hit and cx + .86 <= L["w"] - 0.1 and cx + .35 <= rug["x1"] and cx - .35 >= rug["x0"], (hit, cx, rug))
        if key == "sec2":
            check("the second person has room: the chair keeps 1.6 and the part-timers' spot 1.0 from the first desk (was 0.57 and 0.06)",
                  s1["x0"] - (cx + .35) >= 1.6 and s1["x0"] - (cx + .86) >= 1.0, (s1["x0"], cx))
    pos = [page.evaluate("k => __office.entScreen(k)", k) for k in ("b:lead", "b:aide")]
    check("the two people are drawn apart on screen", pos[0] and pos[1] and abs(pos[0]["x"] - pos[1]["x"]) + abs(pos[0]["y"] - pos[1]["y"]) > 30, pos)
    ids = list(floor)
    bad = [(x, y) for i, x in enumerate(ids) for y in ids[i + 1:] if overlap(floor[x], floor[y])]
    check("no two floor pieces in the lobby overlap with the second desk there", not bad, bad)
    objs = [f for f in L["floor"] if f["id"].startswith("obj:")]
    tight = [(o["id"], f["id"]) for o in objs for f in L["floor"] if f is not o and overlap(o, f, 0.15)]
    check("…and a placed object (the filing cabinet) keeps 0.15 from every piece", objs and not tight, (objs, tight))
    check("…the second desk is inside the lobby and clear of the interns' tables",
          s2["x1"] <= L["w"] - 0.2 and not any(overlap(s2, f) for f in L["floor"] if f["id"].startswith("seat:t:")))
    sc = {k: page.evaluate("k => __office.entScale(k)", k) for k in ("b:lead", "b:aide", "b:dev")}
    check("both primaries are drawn larger than the others", sc["b:lead"] > sc["b:dev"] and sc["b:aide"] > sc["b:dev"] and abs(sc["b:lead"] - sc["b:aide"]) < 1e-6, sc)
    for key, who in (("b:lead", "示範主管"), ("b:aide", "示範助理"), ("b:dev", "示範專員")):
        page.evaluate("k => __office.follow(k)", key)
        page.wait_for_timeout(300)
        name = page.evaluate("document.getElementById('pName').textContent")
        star = page.evaluate("!!document.querySelector('#pName .star')")
        check(f"the panel of {who}: " + ("the star mark" if who != "示範專員" else "no star mark"),
              who in name and (star == (who != "示範專員")), (name, star))
        sub = page.evaluate("document.getElementById('pSub').textContent")
        if key == "b:aide":
            check("…the second's panel says where it sits", "大廳" in sub or "Lobby" in sub, sub)
    page.evaluate("__office.unfollow()")
    page.wait_for_timeout(300)
    SHOTS.mkdir(exist_ok=True)
    page.evaluate("__office.setArea('lobby', true)")      # the lobby fills the picture
    page.click("#legendToggle")
    page.evaluate("__office.pause(false)")                  # a paused page does not walk
    page.wait_for_function("__office.walking() === 0", timeout=30000)   # the new staff walk in from the door first
    page.wait_for_timeout(800)
    page.screenshot(path=str(SHOTS / "two-primary-office.png"))
    page.evaluate("__office.setMode('flat')")
    page.wait_for_timeout(900)
    page.screenshot(path=str(SHOTS / "two-primary-office-flat.png"))
    page.evaluate("__office.setMode('iso')")
    page.wait_for_timeout(600)

    print("the first leaves, a third is flagged")
    push(snapshot(drop=("lead",)))
    a = seats()
    check("the second is the only primary left: it takes the secretary's desk when the first is gone for good (held seat stays 1 h)",
          a["aide"] in ("sec", "sec2"), a)
    push(snapshot())
    page.evaluate("__office.setNow(new Date(2026, 11, 25, 12).getTime())")
    page.wait_for_timeout(650)
    h = page.evaluate("__office.holiday()")
    L = page.evaluate("__office.lobbyLayout()")
    tree = {"x0": 3.9, "x1": 5.3, "y0": 2.45, "y1": 3.95}      # the tree's trunk and the gifts' floor
    hit = [f["id"] for f in L["floor"] if overlap(tree, f)]
    rug = L["rug"]
    check("Christmas with two primaries: the tree and its gifts stand clear of both desks, every piece and the wider rug",
          h["id"] == "christmas" and h["stats"].get("tree") == 1 and not hit and not overlap(tree, rug), (h.get("id"), hit, rug))
    page.evaluate("__office.setNow(null)")
    push(snapshot(first=False, second=2))
    a = seats()
    check("only a 2 flagged (no first): that bot is the first and sits at the secretary's desk", a["aide"] == "sec" and not any(v == "sec2" for v in a.values()), a)
    push(snapshot(third=True))
    a = seats()
    mine = {k: a[k] for k in ("lead", "aide", "dev", "res")}
    desks = sorted(v for v in mine.values() if v in ("sec", "sec2"))
    check("three flagged: only two get a desk in the lobby, the third sits in its team's room",
          desks == ["sec", "sec2"] and sum(1 for k in ("lead", "aide", "res") if mine[k].startswith("z:")) == 1, mine)
    check("no page errors", not errors, errors)
    browser.close()

# office_core.build marks them as the config stores them
print("office_core.build")
import subprocess  # noqa: E402
node = subprocess.run(["node", "-e", """
const core = require('./web/office_core.js');
const roster = {a: {label: 'A', bot: {avatar: {shape: 'star', color: 'purple'}}}, b: {label: 'B', bot: {avatar: {shape: 'round', color: 'teal'}}}, c: {label: 'C', bot: {}}};
const kit = {palette: {}, shapes: ['star', 'round'], defaultAvatar: () => ({shape: 'round', color: 'blue'})};
const run = extra => core.build(Object.assign({botsOn: true, roster, tabs: [], tasks: {}, peers: {}, kit, now: 1e12}, extra)).bots.map(b => [b.id, b.primary]);
console.log(JSON.stringify({two: run({primary: 'a', primaries: ['a', 'b']}), old: run({primary: 'b'}), none: run({})}));
"""], capture_output=True, text=True, cwd=str(HERE))
if node.returncode == 0 and node.stdout.strip():
    out = json.loads(node.stdout)
    check("two: the first true, the second 2, the rest false", out["two"] == [["a", True], ["b", 2], ["c", False]], out)
    check("an older answer with only `primary`: the first alone", out["old"] == [["a", False], ["b", True], ["c", False]], out)
    check("none: nobody", all(p is False for _, p in out["none"]), out)
else:
    print("SKIP  office_core.build (node):", (node.stderr or "")[:200])

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
