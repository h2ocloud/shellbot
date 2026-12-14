#!/usr/bin/env python3
"""The little office in the terminal's bottom-right corner (web/office_mini.js, office_mini.css), in the real page with a stand-in
Python side.

Asked for: "I can see this tab's working bot from the office, working, in the bottom-right corner of my terminal; clicking it takes
me into its office area; it can be turned off in Settings." Checked:
  - a bot tab in the terminal view shows it: the bot's own face (the sidebar's), its name and its state word; an AI tab that is not a
    bot (the office's intern) has a desk too; a plain terminal has none, so nothing shows
  - the state follows the status the page already receives: working, waiting on you, done, idle, and a tab quiet for a while dozes
  - switching tabs switches the bot
  - settings.office_mini off: nothing (and Settings → Office has the switch, which removes it at once and saves the key with the other
    settings kept); experimental_office off: nothing, whatever office_mini says
  - placement: inside the terminal pane, above the microphone button (no overlap), clear of the terminal's last row; the terminal's
    cols and rows are the same with it on and off and no resize call reaches the tab
  - a click opens the office with that person followed (the floor's `following()` is that bot's key); Enter and Space on the focused
    button do the same and write nothing to the terminal; the click does not reach the terminal
  - no animation runs with the window hidden, under "reduce motion", and the script asks for no animation frame and polls no js_api
  - drag (asked for: "it sits in the bottom-right and covers the conversation; let me drag it"): it goes where it is dropped and
    stays inside the pane; the drag opens nothing and writes nothing; a 2 px press is still a click; the place is saved in
    settings.office_mini_pos (other settings kept), a new window shows it there, a saved place outside a smaller pane is pulled
    back in, and Settings → Office 「放回右下角」 puts it back above the microphone
  - the chat view does not show it (the composer is down there)
  - Japanese words exist; no page error
Demo data only. Headless Chromium, and WebKit when playwright has it. Screenshots (Chromium): qa-shots/office-mini-*.png.
Run: .venv/bin/python tests_office_mini_ui.py
"""
import copy
import pathlib
import sys
import types

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_src = (HERE / "tests_office_board_ui.py").read_text(encoding="utf-8")
H = types.ModuleType("office_board_harness")
H.__file__ = str(HERE / "tests_office_board_ui.py")
exec(compile(_src[:_src.index("\ndef run(")], H.__file__, "exec"), H.__dict__)   # its stand-in Python side and helpers, not its run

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
    print("SKIP: playwright not installed")
    sys.exit(0)

BASE_STATUS = copy.deepcopy(H.STATUS)
WORKING = {"state": "working", "dot": "sig-working", "action": "Running the demo tests"}
WAITING = {"state": "decision", "dot": "sig-decision", "narration": "示範：要選方案 A 還是 B？"}
DONE = {"state": "done", "dot": "sig-done", "summary": "done"}
IDLE = {"state": "idle", "dot": "", "summary": "idle"}
SHOTS = H.SHOTS


def new_page(browser, errors, lang="zh-TW", settings=None, width=1280, height=800, scale=1, reduced=False):
    cfg = copy.deepcopy(H.CFG)
    cfg["settings"].update({"experimental_office": True, "language": lang, "stt_mic_button": True, "ui_style": "cli"})   # the terminal view (the default is chat)
    cfg["settings"].pop("office_mini", None)
    cfg["settings"].pop("office_mini_pos", None)
    cfg["settings"].update(settings or {})
    H.CFG = cfg
    H.TASKS = copy.deepcopy(H.EMPTY)
    H.EVENTS = H.EVENTS
    H.STATUS = copy.deepcopy(BASE_STATUS)
    H.STATUS["s701"] = dict(WORKING)
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=scale,
                              reduced_motion="reduce" if reduced else "no-preference")
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
    page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
    # every animation frame a script asks for, by the file that asked (a stack line naming office_mini.js)
    page.add_init_script("""
window.__rafBy = [];
const _raf = window.requestAnimationFrame.bind(window);
window.requestAnimationFrame = cb => { try { if (/office_mini/.test(new Error().stack || '')) window.__rafBy.push(1); } catch (e) {} return _raf(cb); };
""")
    page.add_init_script(H.stub())
    return page


def start(page, base):
    page.goto(base + "/index.html")
    page.wait_for_selector("#sb-footer-row", timeout=20000)
    page.wait_for_function("window.SFOfficeMini && window.SFBots && SFBots.enabled() && window.__sfHost && Object.keys(window.__sfHost.sessions()).length >= 3", timeout=20000)
    page.wait_for_timeout(1200)


def mini(page):
    return page.evaluate("""() => { const e = document.getElementById('omini'); if (!e) return null; const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
        const svg = e.querySelector('svg.sfb');
        return {hid: e.hidden, body: document.body.className, disp: cs.display, vis: !e.hidden && cs.display !== 'none' && r.width > 0, l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height, st: e.dataset.st, theme: e.dataset.theme,
                shape: svg ? svg.dataset.shape : '', label: e.getAttribute('aria-label') || '', cap: (e.querySelector('.om-cap') || {}).textContent || '',
                asleep: !!(svg && svg.classList.contains('is-asleep')), dot: (e.querySelector('.busy-dot') || {}).className || ''}; }""")


def vis(page):
    m = mini(page)
    return bool(m and m["vis"])


def rect(page, sel):
    return page.evaluate("""(sel) => { const e = document.querySelector(sel); if (!e) return null; const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
        return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height, vis: cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0}; }""", sel)


def setst(page, sid, st):
    page.evaluate("([sid, st]) => { window.__status[sid] = st; }", [sid, st])


def waitst(page, st, timeout=8000):
    try:
        page.wait_for_function("(st) => { const e = document.getElementById('omini'); return e && !e.hidden && e.dataset.st === st; }", arg=st, timeout=timeout)
        return True
    except Exception:
        return False


def term_size(page, sid="s701"):
    return page.evaluate("(sid) => { const t = window.__sfHost.sessions()[sid].term; return [t.cols, t.rows]; }", sid)


def running(page):
    return page.evaluate("document.getElementById('omini').getAnimations({subtree: true}).filter(a => a.playState === 'running').length")


def clip_br(page, w=440, h=300):
    vp = page.viewport_size
    return {"x": vp["width"] - w, "y": vp["height"] - h, "width": w, "height": h}


def run(browser, base, engine):
    shoot = engine == "chromium"
    errors = []
    tag = f"[{engine}]"

    # ── a bot tab: shows, its face, its state ──────────────────────────────
    print(f"{tag} the active tab's bot, working")
    page = new_page(browser, errors, scale=2 if shoot else 1)
    start(page, base)
    check("shows for the bot tab in the terminal view", waitst(page, "working"), mini(page))
    m = mini(page)
    check("it is the engineer's face (the sidebar's: shape egg) and its name is in the label", m["shape"] == "egg" and "示範工程師" in m["label"] and "在忙" in m["label"], m)
    check("the state word is on it (在忙) and the face carries the working light", m["cap"] == "在忙" and "sig-working" in m["dot"], m)
    check("about 112 px wide, a real size", 96 <= m["w"] <= 130 and 70 <= m["h"] <= 100, m)
    check("it is a focusable button with an aria-label", page.evaluate("document.getElementById('omini').tagName") == "BUTTON" and m["label"])
    check("the hands type: animations run while it works", running(page) >= 3, running(page))
    if shoot:
        page.screenshot(path=str(SHOTS / "office-mini-working-zh.png"), clip=clip_br(page))

    # ── placement ──────────────────────────────────────────────────────────
    print(f"{tag} placement: inside the pane, above the microphone, clear of the last row, the terminal not resized")
    wrap, mic, m = rect(page, "#terminal-wrap"), rect(page, "#btn-mic"), mini(page)
    row = page.evaluate("""() => { const rows = document.querySelectorAll('.xterm-pane.active .xterm-rows > div, .pane.active .xterm-rows > div, .xterm-rows > div');
        const vis = [...rows].filter(r => r.getClientRects().length && r.offsetParent); const r = vis.length ? vis[vis.length - 1].getBoundingClientRect() : null;
        return r ? {t: r.top, b: r.bottom, l: r.left, r: r.right} : null; }""")
    check("inside the terminal pane", wrap and m["l"] >= wrap["l"] and m["r"] <= wrap["r"] and m["t"] >= wrap["t"] and m["b"] <= wrap["b"], (wrap, m))
    check("the microphone button is there and the two do not overlap", mic and mic["vis"] and (m["b"] <= mic["t"] + .5 or m["r"] <= mic["l"] or m["l"] >= mic["r"] or m["t"] >= mic["b"]), (m, mic))
    check("it sits just above the microphone (within 24 px), in its column", mic and 0 <= mic["t"] - m["b"] <= 24 and abs(m["r"] - mic["r"]) <= 24, (m, mic))
    check("it does not cover the terminal's last row", row is None or m["b"] <= row["t"] + .5 or m["r"] <= row["l"] or m["l"] >= row["r"], (m, row))
    size_on, rz_on = term_size(page), H.calls(page, "resize")
    page.evaluate("window.__sfHost.cfg().settings.office_mini = false; SFOfficeMini.sync(true)")   # the page's own config (window.__cfg is the stand-in's copy)
    page.wait_for_timeout(300)
    size_off, rz_off = term_size(page), H.calls(page, "resize")
    check("hidden by the setting: nothing is on screen", not vis(page))
    page.evaluate("delete window.__sfHost.cfg().settings.office_mini; SFOfficeMini.sync(true)")
    page.wait_for_timeout(300)
    check("the terminal's cols and rows are the same with it on and off", size_on == size_off == term_size(page), (size_on, size_off, term_size(page)))
    check("no resize reached the tab for it", rz_on == rz_off == H.calls(page, "resize"), (rz_on, rz_off, H.calls(page, "resize")))

    # ── states follow the status the page already gets ────────────────────
    print(f"{tag} the state follows the fed status")
    setst(page, "s701", WAITING)
    check("waiting on you: the state, the word, the red question mark", waitst(page, "decision") and mini(page)["cap"] == "等你決定"
          and page.evaluate("getComputedStyle(document.querySelector('#omini .om-mark'), '::before').content") != "none"
          and page.evaluate("document.querySelector('#omini .om-mark').textContent") == "?", mini(page))
    if shoot:
        page.screenshot(path=str(SHOTS / "office-mini-waiting-zh.png"), clip=clip_br(page))
    setst(page, "s701", DONE)
    check("done: the state and the tick", waitst(page, "done") and mini(page)["cap"] == "做完了" and page.evaluate("!!document.querySelector('#omini .om-mark svg')"), mini(page))
    setst(page, "s701", IDLE)
    check("idle: the state", waitst(page, "idle") and mini(page)["cap"] == "閒著", mini(page))
    page.evaluate("window.__sfHost.sessions().s701._lastOutputTs = Date.now() - 11 * 60 * 1000; SFOfficeMini.sync(true)")
    check("idle and quiet for 10 minutes: it dozes (asleep, the face asleep)", waitst(page, "asleep") and mini(page)["asleep"] and mini(page)["cap"] == "打盹中", mini(page))
    if shoot:
        page.screenshot(path=str(SHOTS / "office-mini-asleep-zh.png"), clip=clip_br(page))
    page.evaluate("window.__sfHost.sessions().s701._lastOutputTs = Date.now(); SFOfficeMini.sync(true)")
    setst(page, "s701", WORKING)
    check("working again wakes it", waitst(page, "working"))

    # ── tab switching ──────────────────────────────────────────────────────
    print(f"{tag} switching tabs switches the bot")
    page.evaluate("window.__sfHost.switchTab('s700')")
    page.wait_for_timeout(500)
    m = mini(page)
    check("the secretary's tab: the secretary's face (star) and name", m["vis"] and m["shape"] == "star" and "示範秘書長" in m["label"], m)
    page.evaluate("window.__sfHost.switchTab('s702')")
    page.wait_for_timeout(500)
    m = mini(page)
    check("an AI tab that is not a bot (the office's intern) has a desk too, and it waits on you", m["vis"] and "示範臨時分頁" in m["label"] and m["st"] == "decision", m)
    page.evaluate("window.__sfHost.switchTab('s703')")
    page.wait_for_timeout(500)
    check("a plain terminal has no desk: nothing is shown", not vis(page), mini(page))
    page.evaluate("window.__sfHost.switchTab('s701')")
    page.wait_for_timeout(500)
    check("back on the engineer: it is back", vis(page) and mini(page)["shape"] == "egg")

    # ── Settings: the switch, and the office switch ────────────────────────
    print(f"{tag} Settings → Office: the switch; the office switch")
    page.click("#btn-settings")
    page.click('#settings-tabs-bar [data-tab="office"]')
    page.wait_for_selector("#setting-office-mini", timeout=5000)
    sw = page.evaluate("(() => { const b = document.getElementById('setting-office-mini'); const r = b.closest('.sx-row'); return {on: b.classList.contains('on'), label: r.querySelector('.sx-label').textContent, guide: b.dataset.guide, panel: !!b.closest('#sx-office'), aria: b.getAttribute('aria-checked')}; })()")
    check("the switch is in Settings → 辦公室, worded 「終端機右下角的小辦公室」, on by default", sw["on"] and sw["label"] == "終端機右下角的小辦公室" and sw["panel"] and sw["aria"] == "true", sw)
    check("it carries the guide's data-guide=office-mini", sw["guide"] == "office-mini")
    if shoot:
        page.locator("#sfo-mini").scroll_into_view_if_needed()
        page.wait_for_timeout(200)
        box = page.locator("#sfo-mini").bounding_box()
        page.screenshot(path=str(SHOTS / "office-mini-settings-zh.png"), clip={"x": max(0, box["x"] - 40), "y": max(0, box["y"] - 150), "width": min(page.viewport_size["width"] - max(0, box["x"] - 40), box["width"] + 80), "height": 330})
    page.click("#setting-office-mini")
    page.wait_for_timeout(300)
    saved = page.evaluate("window.__cfg.settings")
    check("turning it off removes it at once (no restart) and saves office_mini=false, the other settings kept", not vis(page) and saved.get("office_mini") is False and saved.get("experimental_office") is True and saved.get("language") == "zh-TW", saved)
    if shoot:
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        page.screenshot(path=str(SHOTS / "office-mini-off-zh.png"), clip=clip_br(page))
        page.click("#btn-settings")
        page.click('#settings-tabs-bar [data-tab="office"]')
    page.click("#setting-office-mini")
    page.wait_for_timeout(300)
    check("turning it on again brings it back", vis(page) and page.evaluate("window.__cfg.settings.office_mini") is True)
    page.click("#setting-experimental-office")
    page.wait_for_timeout(400)
    check("the office switch off: nothing is shown, whatever office_mini says", not vis(page) and page.evaluate("window.__cfg.settings.office_mini") is True)
    page.click("#setting-experimental-office")
    page.wait_for_timeout(400)
    check("the office switch on again: it is back", vis(page))
    page.close()

    # ── click, keys ────────────────────────────────────────────────────────
    print(f"{tag} a click opens the office at that bot")
    page = new_page(browser, errors)
    start(page, base)
    waitst(page, "working")
    writes0 = H.calls(page, "write_input")
    page.click("#omini")
    page.wait_for_function("SFOffice.isOpen()", timeout=10000)
    page.wait_for_function("""() => { const f = document.querySelector('#sfo-overlay iframe'); try { return f.contentWindow.__office.following() === 'b:eng'; } catch (e) { return false; } }""", timeout=15000)
    check("the office is open and follows the engineer ('b:eng'): its panel is open", page.evaluate("""() => { const f = document.querySelector('#sfo-overlay iframe'); return f.contentWindow.__office.following() === 'b:eng' && f.contentWindow.__office.panelOpen(); }"""))
    check("the click wrote nothing to the terminal", H.calls(page, "write_input") == writes0)
    if shoot:
        page.wait_for_timeout(1200)
    page.evaluate("SFOffice.close()")
    page.wait_for_timeout(300)
    page.evaluate("window.__sfHost.switchTab('s702')")
    page.wait_for_timeout(400)
    page.click("#omini")
    page.wait_for_function("""() => { const f = document.querySelector('#sfo-overlay iframe'); try { return f.contentWindow.__office.following() === 't:s702'; } catch (e) { return false; } }""", timeout=15000)
    check("an intern's click follows the intern ('t:s702')", True)
    page.evaluate("SFOffice.close()")
    page.evaluate("window.__sfHost.switchTab('s701')")
    page.wait_for_timeout(400)

    for key in ("Enter", " "):
        page.evaluate("SFOffice.isOpen() && SFOffice.close()")
        page.wait_for_timeout(300)
        w0 = H.calls(page, "write_input")
        page.focus("#omini")
        page.keyboard.press(key)
        try:
            page.wait_for_function("SFOffice.isOpen()", timeout=8000)
            ok = True
        except Exception:
            ok = False
        check(f"focused, {'Enter' if key == 'Enter' else 'Space'} opens the office and writes nothing to the terminal", ok and H.calls(page, "write_input") == w0, (ok, w0, H.calls(page, "write_input")))
    page.evaluate("SFOffice.isOpen() && SFOffice.close()")
    page.wait_for_timeout(300)
    w0 = H.calls(page, "write_input")
    page.focus("#omini")
    page.keyboard.press("Escape")
    page.keyboard.press("a")
    page.wait_for_timeout(300)
    check("focused, Esc and a letter write nothing to the terminal (no Esc reaches the agent)", H.calls(page, "write_input") == w0 and not page.evaluate("SFOffice.isOpen()"), (w0, H.calls(page, "write_input")))
    page.close()

    # ── drag it out of the way ─────────────────────────────────────────────
    print(f"{tag} drag it out of the way: kept in the config, pulled back inside, a drag is not a click")
    page = new_page(browser, errors, scale=2 if shoot else 1)
    start(page, base)
    waitst(page, "working")
    m0, wrap = mini(page), rect(page, "#terminal-wrap")
    w0, rz0 = H.calls(page, "write_input"), H.calls(page, "resize")
    cx, cy = (m0["l"] + m0["r"]) / 2, (m0["t"] + m0["b"]) / 2
    tx, ty = wrap["l"] + 140, wrap["t"] + 110

    def drag_to(x0, y0, x1, y1, steps=10):
        page.mouse.move(x0, y0)
        page.mouse.down()
        for i in range(1, steps + 1):
            page.mouse.move(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps)
        page.mouse.up()
        page.wait_for_timeout(400)

    drag_to(cx, cy, tx, ty)
    m1 = mini(page)
    check("it moved to where it was dropped (its centre within 3 px)",
          abs((m1["l"] + m1["r"]) / 2 - tx) <= 3 and abs((m1["t"] + m1["b"]) / 2 - ty) <= 3, (m1, tx, ty))
    check("the drag did not open the office", not page.evaluate("SFOffice.isOpen()"))
    check("the drag wrote nothing to the terminal and resized nothing", H.calls(page, "write_input") == w0 and H.calls(page, "resize") == rz0,
          (w0, H.calls(page, "write_input"), rz0, H.calls(page, "resize")))
    saved = page.evaluate("window.__cfg.settings")
    pos = saved.get("office_mini_pos") or {}
    check("the place is saved in settings.office_mini_pos by the nearest corner (top-left), the other settings kept",
          pos.get("x") == "left" and pos.get("y") == "top" and abs(pos.get("dx", -99) - (m1["l"] - wrap["l"])) <= 2
          and abs(pos.get("dy", -99) - (m1["t"] - wrap["t"])) <= 2 and saved.get("experimental_office") is True and saved.get("language") == "zh-TW",
          (pos, m1, wrap))
    if shoot:
        page.screenshot(path=str(SHOTS / "office-mini-dragged-zh.png"))
    page.click("#omini")
    try:
        page.wait_for_function("SFOffice.isOpen()", timeout=8000)
        ok = True
    except Exception:
        ok = False
    check("after a drag, a plain click still opens the office", ok)
    page.evaluate("SFOffice.isOpen() && SFOffice.close()")
    page.wait_for_timeout(300)
    m2 = mini(page)
    drag_to((m2["l"] + m2["r"]) / 2, (m2["t"] + m2["b"]) / 2, (m2["l"] + m2["r"]) / 2 + 2, (m2["t"] + m2["b"]) / 2 + 1, steps=2)
    try:
        page.wait_for_function("SFOffice.isOpen()", timeout=8000)
        ok = True
    except Exception:
        ok = False
    check("a press that moves 2 px is still a click: the office opens", ok)
    page.evaluate("SFOffice.isOpen() && SFOffice.close()")
    page.wait_for_timeout(300)
    m3 = mini(page)
    drag_to((m3["l"] + m3["r"]) / 2, (m3["t"] + m3["b"]) / 2, wrap["r"] + 400, wrap["b"] + 400)
    m4, wrap4 = mini(page), rect(page, "#terminal-wrap")
    check("dragged past the pane's corner, it stops inside the pane", m4["r"] <= wrap4["r"] + .5 and m4["b"] <= wrap4["b"] + .5
          and m4["l"] >= wrap4["l"] - .5 and m4["t"] >= wrap4["t"] - .5, (m4, wrap4))
    page.evaluate("""() => { const s = window.__sfHost.cfg().settings; s.office_mini_pos = {x: 'left', y: 'top', dx: 5000, dy: 5000}; window.dispatchEvent(new Event('resize')); }""")
    page.wait_for_timeout(300)
    m5, wrap5 = mini(page), rect(page, "#terminal-wrap")
    check("a saved place outside the pane (a window made smaller) is pulled back inside", m5["r"] <= wrap5["r"] + .5 and m5["b"] <= wrap5["b"] + .5, (m5, wrap5))
    page.close()

    print(f"{tag} the place survives a restart; Settings puts it back in its corner")
    keep = {"x": "left", "y": "top", "dx": 60, "dy": 40}
    page = new_page(browser, errors, settings={"office_mini_pos": dict(keep)})
    start(page, base)
    waitst(page, "working")
    m6, wrap6 = mini(page), rect(page, "#terminal-wrap")
    check("a new window shows it at the saved place (60, 40 from the pane's top-left)",
          abs(m6["l"] - wrap6["l"] - 60) <= 2 and abs(m6["t"] - wrap6["t"] - 40) <= 2, (m6, wrap6))
    page.click("#btn-settings")
    page.click('#settings-tabs-bar [data-tab="office"]')
    page.wait_for_timeout(300)
    rb = rect(page, "#setting-office-mini-reset")
    word = page.evaluate("(document.getElementById('setting-office-mini-reset') || {}).textContent || ''")
    check("Settings → 辦公室 has 「放回右下角」 while it has a saved place", bool(rb and rb["vis"]) and word == "放回右下角", (rb, word))
    page.click("#setting-office-mini-reset")
    page.wait_for_timeout(300)
    saved = page.evaluate("window.__cfg.settings")
    check("the saved place is gone, the other settings kept", "office_mini_pos" not in saved and saved.get("experimental_office") is True, saved.get("office_mini_pos"))
    rb2 = rect(page, "#setting-office-mini-reset")
    check("the button goes away once it is in its corner", not (rb2 and rb2["vis"]), rb2)
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    m7, mic7 = mini(page), rect(page, "#btn-mic")
    check("back in its corner: just above the microphone again", mic7 and 0 <= mic7["t"] - m7["b"] <= 24 and abs(m7["r"] - mic7["r"]) <= 24, (m7, mic7))
    page.close()

    # ── the window hidden, reduced motion, the idle cost ───────────────────
    print(f"{tag} the window hidden and reduced motion: nothing moves")
    page = new_page(browser, errors)
    start(page, base)
    waitst(page, "working")
    run_before = running(page)
    calls0 = len(page.evaluate("window.__calls"))
    page.evaluate("Object.defineProperty(document, 'hidden', {configurable: true, get: () => true}); Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => 'hidden'}); document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(500)
    check("hidden: it was animating before and nothing runs now", run_before >= 3 and running(page) == 0 and page.evaluate("document.getElementById('omini').classList.contains('om-paused')"), (run_before, running(page)))
    setst(page, "s701", WAITING)
    page.wait_for_timeout(900)
    check("hidden: a state change still shows (a still frame), and still nothing runs", mini(page)["st"] == "decision" and running(page) == 0, (mini(page), running(page)))
    page.evaluate("Object.defineProperty(document, 'hidden', {configurable: true, get: () => false}); Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => 'visible'}); document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(300)
    check("visible again: it moves again", running(page) >= 1, running(page))
    check("the script never asked for an animation frame", page.evaluate("window.__rafBy.length") == 0)
    page.wait_for_timeout(3500)
    names = page.evaluate("(n) => window.__calls.slice(n)", calls0)
    check("a few seconds on: no js_api call but the page's own (nothing named for the corner)", not any(("mini" in c or "office" in c) for c in names), [c for c in names if "office" in c or "mini" in c])
    page.close()

    page = new_page(browser, errors, reduced=True)
    start(page, base)
    check("reduced motion: shown, as a still frame", waitst(page, "working") and running(page) == 0, running(page))
    page.close()

    # ── the chat view does not carry it ────────────────────────────────────
    print(f"{tag} the chat view has its composer down there: the corner stays out")
    page = new_page(browser, errors, settings={"ui_style": "chat"})
    start(page, base)
    page.wait_for_timeout(800)
    in_chat = page.evaluate("document.body.classList.contains('sf-chat-shown')")
    check("chat view: not shown (terminal view only)", (not in_chat) or not vis(page), (in_chat, mini(page)))
    page.close()

    # ── English, and the style ─────────────────────────────────────────────
    print(f"{tag} English; the office's style")
    page = new_page(browser, errors, lang="en", scale=2 if shoot else 1)
    start(page, base)
    check("English: the words", waitst(page, "working") and mini(page)["cap"] == "Working" and "Open the office" in mini(page)["label"], mini(page))
    setst(page, "s701", WAITING)
    check("English: waiting on you", waitst(page, "decision") and mini(page)["cap"] == "Waiting on you", mini(page))
    if shoot:
        page.screenshot(path=str(SHOTS / "office-mini-waiting-en.png"), clip=clip_br(page))
    page.evaluate("document.dispatchEvent(new CustomEvent('sf-office-theme', {detail: 'nordic'}))")
    page.wait_for_timeout(200)
    check("a style change in Settings is followed (data-theme)", mini(page)["theme"] == "nordic", mini(page))
    page.close()

    page = new_page(browser, errors, lang="ja")
    start(page, base)
    check("Japanese: the words are in the table", waitst(page, "working") and mini(page)["cap"] == "処理中", mini(page))
    page.close()

    check(f"{tag} no page error or console error", not errors, errors[:5])


SHOTS.mkdir(exist_ok=True)
srv = H.serve()
base = f"http://127.0.0.1:{srv.server_port}"
with sync_playwright() as pw:
    try:
        for engine in ("chromium", "webkit"):
            try:
                browser = getattr(pw, engine).launch()
            except Exception as e:                       # webkit is optional: `playwright install webkit`
                if engine == "chromium":
                    raise
                print(f"[{engine}] not installed, skipped: {str(e).splitlines()[0][:80]}")
                continue
            try:
                run(browser, base, engine)
            finally:
                browser.close()
    finally:
        srv.shutdown()

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
