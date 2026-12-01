#!/usr/bin/env python3
"""The office on a phone: it opens on this computer's own building, not on the whole floor.

Reported from an iPhone held upright: the app's office opened on the whole floor, which holds the rooms of every paired
computer (six here), so the floor was a small strip in the middle of the screen ("too hard to see"). Measured on the
page's demo data with six paired computers: the fit zoom was 0.17 at 390x844 and 0.16 at 844x390 (the desktop's
default at 1194x834 is 0.47).

In the app on a phone (`SFOfficeApp.idiom` has "phone", or says nothing and the short side is 500px or less) the page now:
  - opens on "這台電腦" (`own`: the lobby and the groups, not the rooms next door) when that fits at the zoom from which the
    page draws its name plates (0.36 flat, 0.7 isometric: `nameZ`); otherwise on the lobby; with no paired computer it is the
    whole floor, as it was
  - keeps the bottom buttons off the building in portrait (the fit stops above them)
  - leaves the choice to the person once they pick an area (the menu or 全景), through a turn of the phone
A pad (`idiom` has "pad") and the desktop page are not touched: the whole floor, no "這台電腦" in the menu.

Demo data only (made-up names). Headless Chromium and WebKit (the app's engine). Screenshots (Chromium):
qa-shots/office-phone-portrait.png (390x844), office-phone-landscape.png (844x390, isometric: the lobby),
office-phone-landscape-flat.png (opened upright, then turned: flat), office-phone-pad.png (1194x834),
office-phone-lobby.png (six groups: the building is too wide for a portrait phone, so the lobby), office-phone-whole.png
(the person chose 全景). Needs playwright; SKIP without it. Run: .venv/bin/python tests_office_phone_ui.py
"""
import copy
import pathlib
import sys
import types

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP  tests_office_phone_ui.py（沒裝 playwright）")
    sys.exit(0)

HERE = pathlib.Path(__file__).resolve().parent
SHOTS = HERE / "qa-shots"
_src = (HERE / "tests_office_app_mode_ui.py").read_text(encoding="utf-8")
H = types.ModuleType("office_app_harness")
H.__file__ = str(HERE / "tests_office_app_mode_ui.py")
exec(compile(_src[:_src.index("\ndef run(")], H.__file__, "exec"), H.__dict__)   # its stand-in host, server and helpers, not its run
exec(_src[_src.index("def snapshot("):_src.index("\n\nsrv = serve()")], H.__dict__)  # …and the demo snapshot

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def with_peers(snap, n, teams=False):
    """The demo snapshot with `n` paired computers (copies of its one), and optionally six teams for the local bots."""
    s = copy.deepcopy(snap)
    base = copy.deepcopy(s["peers"][0])
    s["peers"] = []
    for i in range(n):
        p = copy.deepcopy(base)
        p["id"], p["name"] = f"peer{i + 1}", f"示範電腦{i + 1}"
        for b in p["bots"]:
            b["id"] = f"{b['id']}{i}"
        for t in p.get("temps", []):
            t["id"] = f"{t['id']}{i}"
        s["peers"].append(p)
    if teams:
        for i, b in enumerate(s["bots"]):
            b["team"] = "組" + "ABCDEF"[i % 6]
    return s


STATE = """() => ({ area: document.getElementById('area').value, z: __office.cam().z,
  opts: [...document.querySelectorAll('#area option')].map(o => o.value),
  labels: [...document.querySelectorAll('#area option')].map(o => o.textContent) })"""
# where this computer's bots are on screen, the free band between the top bar and the bottom buttons
OWN = """() => { const top = document.getElementById('top').getBoundingClientRect().bottom;
  const tools = document.getElementById('tools').getBoundingClientRect(), legend = document.getElementById('legend').getBoundingClientRect();
  const bottom = Math.min(...[tools, legend].filter(r => r.width > 0 && r.top > top + 120).map(r => r.top), innerHeight);
  const keys = Object.keys(__office.assignments()).map(id => 'b:' + id);
  const pts = keys.map(k => __office.entScreen(k)).filter(Boolean);
  return { top, bottom, W: innerWidth, H: innerHeight, n: pts.length, minX: Math.min(...pts.map(p => p.x)), maxX: Math.max(...pts.map(p => p.x)),
           minY: Math.min(...pts.map(p => p.y)), maxY: Math.max(...pts.map(p => p.y)) }; }"""


def name_z(page):
    """The zoom from which the page draws its name plates: flat 0.36, isometric 0.7 (office.html nameZ)."""
    return 0.36 if page.evaluate("document.querySelector('#mode button[aria-pressed=true]').dataset.m") == "flat" else 0.7


def describe(page, st):
    return f"{st['area']} at {st['z']:.2f}, plates from {name_z(page)}"


def rule_holds(page, st):
    """own needs the plates' zoom; the lobby is what is left when own cannot reach it (own, looked at, is smaller)."""
    if st["area"] == "own":
        return st["z"] >= name_z(page)
    if st["area"] != "lobby":
        return False
    own_z = page.evaluate("__office.fitZ('own')")      # what own would have been, without picking it
    return own_z < name_z(page) and st["z"] >= own_z


def run(browser, base, engine, snap):
    shoot = engine == "chromium"
    SHOTS.mkdir(exist_ok=True)
    six = with_peers(snap, 6)
    print(f"[{engine}] six paired computers, iPhone portrait 390x844")
    ctx, page, errors, _ = H.open_page(browser, base, six, flags={"idiom": "phone"}, size=(390, 844), touch=True)
    page.wait_for_timeout(1200)
    st = page.evaluate(STATE)
    check("the menu offers 這台電腦 first, then 全景, 大廳, the groups and the six rooms next door",
          st["opts"][:3] == ["own", "all", "lobby"] and st["labels"][0] == "這台電腦" and len([o for o in st["opts"] if o.startswith("peer:")]) == 6, st)
    check("it opens on 這台電腦, not the whole floor", st["area"] == "own", st)
    own = page.evaluate(OWN)
    check("every bot of this computer is on screen, between the top bar and the buttons at the bottom",
          own["n"] >= 8 and own["minX"] >= 0 and own["maxX"] <= own["W"] and own["minY"] >= own["top"] and own["maxY"] <= own["bottom"], own)
    spread = own["maxY"] - own["minY"]
    check("…and the building fills the height: its bots are spread over about half of the free band or more (the rest is the rooms' walls)",
          spread >= 0.45 * (own["bottom"] - own["top"]), own)
    check("no sideways scroll, no error on the page",
          page.evaluate("document.scrollingElement.scrollWidth <= innerWidth + 1") and not errors, errors)
    z_own = st["z"]
    if shoot:
        page.screenshot(path=str(SHOTS / "office-phone-portrait.png"))
    page.select_option("#area", "all")
    page.wait_for_timeout(1200)
    whole = page.evaluate(STATE)
    wown = page.evaluate(OWN)
    check("the whole floor is one pick away, and the building is much smaller there (zoom %.2f against %.2f; its bots are spread over %d px, not %d)"
          % (whole["z"], z_own, wown["maxY"] - wown["minY"], spread),
          whole["area"] == "all" and z_own >= 2 * whole["z"] and spread >= 2 * (wown["maxY"] - wown["minY"]), (whole, z_own, wown))
    if shoot:
        page.screenshot(path=str(SHOTS / "office-phone-whole.png"))
    page.set_viewport_size({"width": 844, "height": 390})
    page.wait_for_timeout(1000)
    check("…and a turn of the phone does not take the choice away", page.evaluate(STATE)["area"] == "all", page.evaluate(STATE))
    ctx.close()

    print(f"[{engine}] iPhone landscape 844x390 (the page opens isometric there: the name plates need a zoom of 0.7)")
    ctx, page, errors, _ = H.open_page(browser, base, six, flags={"idiom": "phone"}, size=(844, 390), touch=True)
    page.wait_for_timeout(1200)
    land = page.evaluate(STATE)
    check("it opens on one of the two views, not the whole floor", land["area"] in ("own", "lobby"), land)
    check("…" + describe(page, land) + ": own only when it reaches the plates' zoom, else the lobby, which is bigger than own would be",
          rule_holds(page, land), land)
    own = page.evaluate(OWN)
    check("…and what is drawn of this computer's bots is on screen",
          land["area"] == "lobby" or (own["minX"] >= 0 and own["maxX"] <= own["W"] and own["minY"] >= own["top"] and own["maxY"] <= own["H"]), own)
    check("no error on the page", not errors, errors)
    if shoot:
        page.screenshot(path=str(SHOTS / "office-phone-landscape.png"))
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(1200)
    back = page.evaluate(STATE)
    check("turned upright (still isometric, nothing was chosen): the same rule, " + describe(page, back), rule_holds(page, back), back)
    ctx.close()
    ctx, page, errors, _ = H.open_page(browser, base, six, flags={"idiom": "phone"}, size=(390, 844), touch=True)
    page.wait_for_timeout(1200)
    page.set_viewport_size({"width": 844, "height": 390})
    page.wait_for_timeout(1200)
    turned = page.evaluate(STATE)
    check("opened upright, then turned (flat): the same rule, " + describe(page, turned), rule_holds(page, turned), turned)
    check("…and the plates are drawn when the zoom allows (near view, a room's plate on screen)",
          turned["z"] < 0.36 or (page.evaluate("__office.lod()") == "near" and len(page.evaluate("__office.signs()")) >= 1), turned)
    if shoot:
        page.screenshot(path=str(SHOTS / "office-phone-landscape-flat.png"))
    ctx.close()

    print(f"[{engine}] a pad and the desktop page are as they were")
    ctx, page, errors, _ = H.open_page(browser, base, six, flags={"idiom": "pad"}, size=(1194, 834), touch=True)
    page.wait_for_timeout(1200)
    st = page.evaluate(STATE)
    check("a pad: the whole floor, and no 這台電腦 in the menu", st["area"] == "all" and "own" not in st["opts"], st)
    z0 = st["z"]
    page.evaluate("__office.setArea('all', true)")
    check("…at the fit of the whole floor, as before", abs(page.evaluate("__office.cam().z") - z0) < 0.01 * z0 + 1e-6, (z0, page.evaluate("__office.cam().z")))
    if shoot:
        page.screenshot(path=str(SHOTS / "office-phone-pad.png"))
    ctx.close()
    ctx, page, errors, _ = H.open_page(browser, base, six, app=False, size=(390, 844), touch=True)
    page.wait_for_timeout(1000)
    st = page.evaluate(STATE)
    check("the desktop page, even at a phone's size: the whole floor, no 這台電腦", st["area"] == "all" and "own" not in st["opts"], st)
    ctx.close()
    ctx, page, errors, _ = H.open_page(browser, base, six, flags={"idiom": "pad"}, size=(390, 844), touch=True)
    page.wait_for_timeout(1000)
    check("an app that says pad is a pad whatever the window size (split view)", page.evaluate(STATE)["area"] == "all", page.evaluate(STATE))
    ctx.close()
    ctx, page, errors, _ = H.open_page(browser, base, six, flags={"idiom": ""}, size=(390, 844), touch=True)
    page.wait_for_timeout(1000)
    check("an app that does not say: a short side of 390 is a phone", page.evaluate(STATE)["area"] == "own", page.evaluate(STATE))
    ctx.close()

    print(f"[{engine}] no paired computer")
    ctx, page, errors, _ = H.open_page(browser, base, with_peers(snap, 0), flags={"idiom": "phone"}, size=(390, 844), touch=True)
    page.wait_for_timeout(1000)
    st = page.evaluate(STATE)
    check("the whole floor is this computer's building: it opens there, and the menu has no 這台電腦", st["area"] == "all" and "own" not in st["opts"], st)
    check("no error on the page", not errors, errors)
    ctx.close()

    print(f"[{engine}] the other computers come later than the first snapshot (the app asks for them in a second round)")
    ctx, page, errors, _ = H.open_page(browser, base, with_peers(snap, 0), flags={"idiom": "phone"}, size=(390, 844), touch=True)
    page.wait_for_timeout(600)
    page.evaluate("(s) => Office.update(s)", six)
    page.wait_for_timeout(1500)
    st = page.evaluate(STATE)
    check("they arrive: the view moves to 這台電腦 by itself, not the whole floor with them in", st["area"] == "own" and st["z"] >= 0.35, st)
    page.select_option("#area", "lobby")
    page.wait_for_timeout(600)
    page.evaluate("(s) => Office.update(s)", with_peers(snap, 5))
    page.wait_for_timeout(1000)
    check("…and once the person has picked, a new snapshot does not move it", page.evaluate(STATE)["area"] == "lobby", page.evaluate(STATE))
    check("no error on the page", not errors, errors)
    ctx.close()

    print(f"[{engine}] six groups: the building is too wide for a portrait phone")
    wide = with_peers(snap, 6, teams=True)
    ctx, page, errors, _ = H.open_page(browser, base, wide, flags={"idiom": "phone", "prefs": {"zoning": "custom"}}, size=(390, 844), touch=True)
    page.evaluate("__office.setZoning('custom')")
    page.wait_for_timeout(1500)
    st = page.evaluate(STATE)
    check("it opens on the lobby, at the plates' zoom (0.36 flat: the page is flat at this width)", st["area"] == "lobby" and st["z"] >= 0.36, st)
    check("…and 這台電腦 is still in the menu", "own" in st["opts"], st["opts"])
    if shoot:
        page.screenshot(path=str(SHOTS / "office-phone-lobby.png"))
    page.select_option("#area", "own")
    page.wait_for_timeout(1000)
    st2 = page.evaluate(STATE)
    check("the person can still pick the whole building (smaller)", st2["area"] == "own" and st2["z"] < st["z"], (st, st2))
    check("no error on the page", not errors, errors)
    ctx.close()


with sync_playwright() as pw:
    srv = H.serve()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    for engine in ("chromium", "webkit"):
        try:
            browser = getattr(pw, engine).launch()
        except Exception as e:  # noqa: BLE001
            print(f"SKIP  {engine}: {str(e).splitlines()[0]}")
            continue
        try:
            run(browser, base, engine, H.snapshot(browser, base))
        finally:
            browser.close()
    srv.shutdown()

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
