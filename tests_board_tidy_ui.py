#!/usr/bin/env python3
"""The task board's 「整理」 button (web/office.html, web/office.js), in the real page with a stand-in Python
side, and in the demo page on its own.

Asked for: many tasks sit idle for days; one click hands them to the primary bot, which checks each and closes
the ones already resolved.
  - the button is in the board's header on this computer's board only: not on a paired computer's board, not in
    the phone app (read only: office_app_host.js has no tidy), and only when the page's host has board.tidy
  - disabled, with a title that says why: no task quiet for 3 days (「沒有 3 天以上沒動的任務」), no primary bot
    (「還沒有主要 bot」), or a request less than 30 minutes ago (label 「整理中」)
  - a click opens a small confirm under the button, with the primary bot's name and the number of tasks;
    送出 asks the host (task_tidy) once, 取消 and Esc close only the confirm (not the board, not the office);
    focus goes to 送出 when it opens and back to the button when it closes
  - sent: a toast 「已請 X 整理 N 件」, the button reads 整理中, the sub-line says 「HH:MM 已請 X 整理 N 件」, and
    it stays after the store's own answer (tasks_overview.tidy) arrives; a refusal shows the backend's words
    and leaves the button usable; a request from 40 minutes ago does not disable it
  - the demo page (no host) does the same against its own demo host, in English too
Demo data only (made-up names). Headless Chromium, and WebKit when playwright has it.
Screenshots (Chromium, zh-TW): qa-shots/board_tidy_*.png.
Needs playwright; SKIP without it. Run: .venv/bin/python tests_board_tidy_ui.py
"""
import json
import pathlib
import re
import sys
import time
import types

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_src = (HERE / "tests_office_board_ui.py").read_text(encoding="utf-8")
H = types.ModuleType("office_board_harness")
H.__file__ = str(HERE / "tests_office_board_ui.py")
exec(compile(_src[:_src.index("\ndef run(")], H.__dict__["__file__"], "exec"), H.__dict__)   # its stand-in Python side and helpers, not its run

passed = failed = 0
DAY = 86400


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


task = H.task
A1 = task(50, "示範：舊的登入頁改版", "doing", "eng", "chief", next_step="補上表單驗證", ago=5 * DAY)
A2 = task(51, "示範：待辦很久的比較表", "todo", "res", "user", ago=4 * DAY)
A3 = task(52, "示範：選方案 A 或 B", "waiting", "user", "res", "user", "等你選一個", None, 9 * DAY, "decision")
YOUNG = task(14, "示範單元測試", "doing", "eng", "chief", ago=300)
AGED = {"success": True, "decisions": [dict(A3, idle_s=9 * DAY)], "stuck": [dict(A1, idle_s=5 * DAY), dict(A2, idle_s=4 * DAY)],
        "open": [A1, A2, A3, YOUNG]}
NONE = H.TASKS                                  # the youngest of its stuck ones is 25 h
BLURB = "請 示範秘書長 檢查 3 件 3 天以上沒動的任務：做完的關掉、還在做的補上進度。等你決定的不會被關掉。"
# Points of the open confirm, on a 7×5 grid inset 4px from its edges, where what is drawn is not the confirm: [x, y, what is there]
COVERED = """() => { const p = document.querySelector('#vTidy .wtpop'); if (!p) return ['no confirm'];
    const r = p.getBoundingClientRect(), out = [];
    for (let i = 0; i < 7; i++) for (let j = 0; j < 5; j++) {
      const x = r.left + 4 + (r.width - 8) * i / 6, y = r.top + 4 + (r.height - 8) * j / 4, e = document.elementFromPoint(x, y);
      if (!e || !p.contains(e)) out.push([Math.round(x), Math.round(y), e ? (e.className || e.tagName) + '' : null]);
    }
    return out; }"""

# task_tidy for the stand-in: answers what window.__tidyReply says and, like the store, remembers a success for tasks_overview
TIDY_STUB = """
if (window.top === window && window.pywebview) {
  const base = window.pywebview.api;
  window.__tidyReply = {success: true, code: 'sent', message: 'ok', count: 3, to: '示範秘書長'};
  window.pywebview.api = new Proxy({}, { get: (t, prop) => {
    if (prop !== 'task_tidy') return base[prop];
    return (...args) => {
      window.__calls.push(prop); window.__args.push([prop, args]);
      const r = window.__tidyReply;
      if (r.success) window.__tasks = Object.assign({}, window.__tasks, {tidy: {at: Date.now() / 1000, to: r.to, count: r.count}});
      return Promise.resolve(JSON.stringify(r));
    };
  }});
}
"""


def shot_dir():
    H.SHOTS.mkdir(exist_ok=True)
    return H.SHOTS


def run(browser, base, engine):
    shoot = engine == "chromium"
    page = browser.new_page(locale="zh-TW", viewport={"width": 1280, "height": 800})
    errors = []
    page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
    page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
    page.add_init_script(H.stub())
    page.add_init_script(TIDY_STUB)
    page.goto(base + "/index.html")
    page.wait_for_selector("#sb-footer-row", timeout=20000)
    page.wait_for_function("window.SFOffice && window.SFBots && SFBots.enabled()", timeout=20000)

    def board(tasks):
        fr = H.open_office(page, tasks)
        fr.evaluate("__office.openView('board')")
        page.wait_for_selector("#sfo-overlay iframe", timeout=5000)
        fr.wait_for_selector("#vBody .wb", timeout=5000)
        page.wait_for_timeout(500)
        return fr

    def btn(fr):
        return fr.locator('#vTidy [data-act="tidy"]')

    def state(fr):
        return fr.evaluate("""() => { const b = document.querySelector('#vTidy [data-act="tidy"]'); if (!b) return null;
            return {text: b.textContent.trim(), title: b.title, disabled: b.disabled, svg: !!b.querySelector('svg'),
                    pop: document.querySelector('#vTidy .wtpop') ? document.querySelector('#vTidy .wtpop').innerText : null,
                    sub: document.getElementById('vNote').textContent, focus: document.activeElement && (document.activeElement.dataset.act || document.activeElement.id)}; }""")

    print(f"[{engine}] nothing quiet for 3 days: it still works, and offers every open task (reported: a grey button, no reason)")
    fr = board(NONE)
    s = state(fr)
    n_open = fr.evaluate("__office.tidyState().all")
    check("this computer's board has a 整理 button in its header, enabled, with an icon", s and s["text"] == "整理" and not s["disabled"] and s["svg"], s)
    check("…its title offers all the open tasks", s["title"].endswith(f"把開著的 {n_open} 件全部檢查一次") and n_open > 0, (s, n_open))
    btn(fr).click()
    s = state(fr)
    check("…the confirm says no task is 3 days quiet, how long the quietest has been (hours under two days), and asks to check them all",
          s["pop"] and "目前沒有 3 天以上沒動的任務（最久 25 小時沒動）" in s["pop"] and f"開著的 {n_open} 件全部檢查一次" in s["pop"] and "等你決定的不會被關掉" in s["pop"], s["pop"])
    check("…its button says 全部檢查", fr.evaluate("document.querySelector('#vTidy [data-act=tidyok]').textContent.trim()") == "全部檢查")
    if shoot:
        page.screenshot(path=str(shot_dir() / "board_tidy_all.png"))
    fr.click('#vTidy [data-act="tidyno"]')
    fr = board({"success": True, "decisions": [], "stuck": [], "open": []})
    s = state(fr)
    check("no open task at all: disabled, and the title says so", s is None or (s["disabled"] and s["title"] == "沒有開著的任務"), s)

    print(f"[{engine}] enabled with tasks quiet for 3+ days")
    fr = board(AGED)
    s = state(fr)
    check("three tasks are 3+ days quiet (a decision, a todo, a doing one; the 5-minute-old one is not): the button is enabled",
          s and not s["disabled"] and s["text"] == "整理" and s["title"] == "請 示範秘書長 檢查 3 件 3 天以上沒動的任務", s)
    check("the sub-line is only the lane counts (nothing was asked yet)", "已請" not in s["sub"], s["sub"])
    if shoot:
        page.screenshot(path=str(shot_dir() / "board_tidy_button.png"))

    print(f"[{engine}] the confirm")
    btn(fr).click()
    page.wait_for_timeout(200)
    s = state(fr)
    check("a click opens a small confirm with the bot's name, the number and what happens",
          s["pop"] is not None and BLURB in s["pop"].replace("\n", ""), s["pop"])
    check("…with 送出 and 取消", fr.evaluate("[...document.querySelectorAll('#vTidy .wtpop button')].map(b => b.textContent.trim())") == ["送出", "取消"])
    check("…it sits under the button, inside the sheet (not clipped)", fr.evaluate("""() => { const b = document.querySelector('#vTidy [data-act=tidy]').getBoundingClientRect(),
        p = document.querySelector('#vTidy .wtpop').getBoundingClientRect(), w = document.getElementById('wBox').getBoundingClientRect();
        return p.top >= b.bottom && p.right <= w.right + 1 && p.left >= w.left && p.bottom <= w.bottom; }"""))
    check("…the text wraps in full (the header's one-line ellipsis rule does not reach it)", fr.evaluate("""() => { const m = document.querySelector('#vTidy .wtmsg'), c = getComputedStyle(m);
        return c.whiteSpace === 'normal' && m.scrollHeight <= m.clientHeight + 1 && m.getBoundingClientRect().height > 40; }"""))
    check("…and focus is on 送出", s["focus"] == "tidyok", s["focus"])
    check("…the button says it has a popup open", fr.evaluate("document.querySelector('#vTidy [data-act=tidy]').getAttribute('aria-expanded')") == "true")
    if shoot:
        page.screenshot(path=str(shot_dir() / "board_tidy_popover.png"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(250)
    s = state(fr)
    check("Esc closes only the confirm: the board and the office stay", s["pop"] is None and fr.evaluate("__office.view()") == "board"
          and page.evaluate("SFOffice.isOpen()"), s)
    check("…focus is back on the button, and nothing was asked", s["focus"] == "tidy" and H.calls(page, "task_tidy") == 0, s)
    btn(fr).click()
    fr.click('#vTidy [data-act="tidyno"]')
    page.wait_for_timeout(200)
    check("取消 closes it too, nothing asked", state(fr)["pop"] is None and H.calls(page, "task_tidy") == 0 and fr.evaluate("__office.view()") == "board")
    btn(fr).click()
    btn(fr).click()
    check("the button again closes it", state(fr)["pop"] is None)
    btn(fr).click()
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    check("a second Esc (the confirm already closed) closes the board, as before", fr.evaluate("__office.view()") is None and page.evaluate("SFOffice.isOpen()"))

    print(f"[{engine}] the confirm is drawn on top of the board under it (reported: in the table the sheet tabs covered its second line)")
    for mode in ("table", "notes"):
        fr = board(AGED)
        fr.click(f'#vHeadX [data-act="bmode"][data-mode="{mode}"]')
        fr.wait_for_selector("#vBody .btsheets" if mode == "table" else "#vBody .wb", timeout=5000)
        page.wait_for_timeout(300)
        btn(fr).click()
        page.wait_for_timeout(200)
        hidden = fr.evaluate(COVERED)
        check(f"{mode}: every point of the confirm shows the confirm (nothing from the board is drawn over it)", hidden == [], hidden[:6])
        if mode == "table":
            check("…the table's sheet tabs are still pinned (sticky) above its rows", fr.evaluate("getComputedStyle(document.querySelector('#vBody .btsheets')).position") == "sticky")
            if shoot:
                page.screenshot(path=str(shot_dir() / "board_tidy_popover_table.png"))
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)
    fr.evaluate("__office.closeView()")

    print(f"[{engine}] 送出")
    fr = board(AGED)
    btn(fr).click()
    fr.click('#vTidy [data-act="tidyok"]')
    page.wait_for_function("window.__calls.filter(c => c === 'task_tidy').length >= 1", timeout=5000)
    page.wait_for_timeout(500)
    s = state(fr)
    check("送出 asks the host once, for the tasks quiet for 3 days (task_tidy(3))", H.calls(page, "task_tidy") == 1 and page.evaluate("window.__args.filter(a => a[0] === 'task_tidy')[0][1]") == [3],
          page.evaluate("window.__args.filter(a => a[0] === 'task_tidy')"))
    check("…the confirm closes, the toast says 已請 示範秘書長 整理 3 件", s["pop"] is None and "已請 示範秘書長 整理 3 件" in fr.inner_text("#toast"), fr.inner_text("#toast"))
    check("…the sub-line ends with HH:MM 已請 示範秘書長 整理 3 件 (the time it was asked)", re.search(r"\d\d:\d\d 已請 示範秘書長 整理 3 件$", s["sub"]) is not None
          and re.search(r"(\d\d:\d\d) 已請", s["sub"]).group(1) in (time.strftime("%H:%M"), time.strftime("%H:%M", time.localtime(time.time() - 60))), s["sub"])
    check("…the button reads 整理中, disabled, and its title says no need to ask for 30 minutes", s["text"] == "整理中" and s["disabled"]
          and "30 分鐘內不用再請" in s["title"] and "已請 示範秘書長 整理" in s["title"], s)
    page.wait_for_timeout(1800)
    s2 = state(fr)
    check("…after the store's own answer arrives (tasks_overview.tidy) it is all still there", "已請 示範秘書長 整理 3 件" in s2["sub"] and s2["disabled"]
          and fr.evaluate("__office.board().tidy && __office.board().tidy.count") == 3, (s2, fr.evaluate("__office.board().tidy")))
    counts = fr.evaluate("document.getElementById('vSub').textContent")
    check("…the board's close button stays at the head's right edge", fr.evaluate("""() => { const x = document.getElementById('vClose').getBoundingClientRect(),
        h = document.querySelector('#wall .vhead').getBoundingClientRect(), sub = document.getElementById('vSub').getBoundingClientRect();
        return h.right - x.right < 40 && x.left > sub.right + 100; }"""))
    check("…the lane counts keep the sub-line to themselves (the tidy line is its own, under it)",
          counts.startswith("緊急") and "已請" not in counts and fr.evaluate("!document.getElementById('vNote').hidden"), (counts, s2["sub"]))
    if shoot:
        page.screenshot(path=str(shot_dir() / "board_tidy_sent.png"))
    fr.evaluate("__office.closeView()")

    print(f"[{engine}] a request 10 minutes ago, one 40 minutes ago")
    now = time.time()
    fr = board(dict(AGED, tidy={"at": now - 600, "to": "示範秘書長", "count": 3}))
    s = state(fr)
    check("asked 10 minutes ago (the store remembers it across a reopen): 整理中, disabled, the line in the header",
          s["text"] == "整理中" and s["disabled"] and "已請 示範秘書長 整理 3 件" in s["sub"], s)
    fr = board(dict(AGED, tidy={"at": now - 2400, "to": "示範秘書長", "count": 3}))
    s = state(fr)
    check("asked 40 minutes ago: usable again (整理), and the header still says when", s["text"] == "整理" and not s["disabled"] and "已請 示範秘書長 整理 3 件" in s["sub"], s)

    print(f"[{engine}] a refusal")
    page.evaluate("window.__tidyReply = {success: false, code: 'send_failed', message: '送不進 示範秘書長 的分頁：示範原因'}")
    fr = board(AGED)
    btn(fr).click()
    fr.click('#vTidy [data-act="tidyok"]')
    page.wait_for_timeout(700)
    s = state(fr)
    check("the toast shows the backend's own words", "送不進 示範秘書長 的分頁：示範原因" in fr.inner_text("#toast"), fr.inner_text("#toast"))
    check("…nothing is remembered: no header line, the button is usable again", "已請" not in s["sub"] and not s["disabled"] and s["text"] == "整理", s)
    page.evaluate("window.__tidyReply = {success: true, code: 'sent', message: 'ok', count: 3, to: '示範秘書長'}")

    print(f"[{engine}] no primary bot")
    page.evaluate("""() => { window.__bots = JSON.parse(JSON.stringify(window.__bots)); window.__bots.primary = '';
        for (const r of Object.values(window.__bots.roster)) if (r.bot) r.bot.primary = false; }""")
    page.evaluate("SFBots.refresh(true)")
    page.wait_for_function("SFBots.state().primary === ''", timeout=5000)
    fr = board(AGED)
    s = state(fr)
    check("no primary bot: disabled, 還沒有主要 bot", s and s["disabled"] and s["title"] == "還沒有主要 bot", s)
    check("no error from the page or the office", not errors, errors[:5])
    page.close()

    print(f"[{engine}] 全部檢查 sends every open task (days 0)")
    page = browser.new_page(locale="zh-TW", viewport={"width": 1280, "height": 800})
    page.add_init_script(H.stub())
    page.add_init_script(TIDY_STUB)
    page.goto(base + "/index.html")
    page.wait_for_selector("#sb-footer-row", timeout=20000)
    page.wait_for_function("window.SFOffice && window.SFBots && SFBots.enabled()", timeout=20000)
    fr = board(NONE)
    fr.click('#vTidy [data-act="tidy"]')
    fr.click('#vTidy [data-act="tidyok"]')
    page.wait_for_function("window.__calls.filter(c => c === 'task_tidy').length >= 1", timeout=5000)
    check("全部檢查 asks the host once, for every open task (task_tidy(0))", page.evaluate("window.__args.filter(a => a[0] === 'task_tidy').map(a => a[1])") == [[0]],
          page.evaluate("window.__args.filter(a => a[0] === 'task_tidy')"))
    fr.wait_for_function("document.getElementById('vNote') && !document.getElementById('vNote').hidden", timeout=6000)
    check("…and the header line says it was asked", "已請" in fr.evaluate("document.getElementById('vNote').textContent"))
    page.close()


def run_demo(browser, base, engine):
    shoot = engine == "chromium"
    print(f"[{engine}] the demo page (no host: its own demo host), a paired computer's board, English")
    errors = []

    def new_page(locale):
        page = browser.new_page(locale=locale, viewport={"width": 1280, "height": 800})
        page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
        page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
        page.goto(base + "/office.html")
        page.wait_for_function("window.__office && __office.board() !== null", timeout=20000)
        page.evaluate("__office.pause(true)")
        page.wait_for_timeout(500)
        return page

    aged = lambda: json.dumps({"decisions": [], "stuck": [dict(A1, idle_s=5 * DAY, owner_key="b:eng", requester_key="b:chief", waiting_key="")],
                               "open": [dict(A2, owner_key="b:res", requester_key="user", waiting_key=""), dict(YOUNG, owner_key="b:eng", requester_key="b:chief", waiting_key="")]})
    page = new_page("zh-TW")
    page.evaluate("__office.openView('board')")
    page.wait_for_selector("#vBody .wb", timeout=5000)
    s = page.evaluate("""() => { const b = document.querySelector('#vTidy [data-act=tidy]'); return b && {disabled: b.disabled, title: b.title, text: b.textContent.trim()}; }""")
    check("the demo board has the button; two of its demo tasks are 3+ days old, so it is enabled",
          s and not s["disabled"] and s["title"].endswith("檢查 2 件 3 天以上沒動的任務"), s)
    page.evaluate("(b) => __office.setBoard(JSON.parse(b))", json.dumps({"decisions": [], "stuck": [], "open": [dict(YOUNG, owner_key="b:eng", requester_key="b:chief", waiting_key="")]}))
    page.wait_for_timeout(400)
    s = page.evaluate("__office.tidyState()")
    check("with only a young task it offers that one: 全部檢查", s["off"] == "" and s["n"] == 0 and s["all"] == 1
          and page.evaluate("document.querySelector('#vTidy [data-act=tidy]').title").endswith("把開著的 1 件全部檢查一次"), s)
    page.evaluate("(b) => __office.setBoard(JSON.parse(b))", aged())
    page.wait_for_timeout(400)
    s = page.evaluate("__office.tidyState()")
    check("with two tasks quiet for 3+ days it counts two, and the demo's primary bot is the one asked", s and s["n"] == 2 and s["name"] and not s["off"], s)
    name = s["name"]
    page.click('#vTidy [data-act="tidy"]')
    page.click('#vTidy [data-act="tidyok"]')
    page.wait_for_timeout(500)
    check("送出 reaches the demo host once", page.evaluate("__office.acted().filter(a => a.action === 'tidy').length") == 1)
    sub = page.evaluate("document.getElementById('vNote').textContent")
    check("…the toast and the sub-line say who was asked and how many", f"已請 {name} 整理 2 件" in page.inner_text("#toast") and f"已請 {name} 整理 2 件" in sub, (sub, page.inner_text("#toast")))
    check("…the button is 整理中", page.evaluate("document.querySelector('#vTidy [data-act=tidy]').disabled") and page.inner_text('#vTidy [data-act="tidy"]').strip() == "整理中")
    page.evaluate("__office.closeView()")
    page.evaluate("__office.openView('board:peer1')")
    page.wait_for_selector("#vBody .wb", timeout=5000)
    check("a paired computer's board has no 整理 button (read only)", page.evaluate("__office.view()") == "board" and page.evaluate("__office.viewScope()") == "peer1"
          and page.evaluate("document.querySelectorAll('#vTidy [data-act^=tidy]').length") == 0)
    page.evaluate("__office.closeView()")
    page.evaluate("__office.openView('cal')")
    check("the calendar view has none either", page.evaluate("document.querySelectorAll('#vTidy [data-act^=tidy]').length") == 0)
    page.evaluate("__office.closeView()")
    page.evaluate("__office.openView('board')")
    page.wait_for_selector("#vBody .wb", timeout=5000)
    check("back on this computer's board the button is there (and still 整理中)", page.evaluate("document.querySelectorAll('#vTidy [data-act=tidy]').length") == 1)
    page.close()

    page = new_page("en-US")
    page.evaluate("__office.openView('board')")
    page.wait_for_selector("#vBody .wb", timeout=5000)
    page.evaluate("(b) => __office.setBoard(JSON.parse(b))", aged())
    page.wait_for_timeout(400)
    st = page.evaluate("__office.tidyState()")
    check("English: the button reads Tidy, with a title in English",
          page.inner_text('#vTidy [data-act="tidy"]').strip() == "Tidy" and page.evaluate("document.querySelector('#vTidy [data-act=tidy]').title") == f"Ask {st['name']} to check the 2 tasks quiet for 3+ days", st)
    page.click('#vTidy [data-act="tidy"]')
    pop = page.inner_text("#vTidy .wtpop").replace("\n", " ")
    check("…the confirm is in English too, with Send / Cancel", pop.startswith(f"Ask {st['name']} to check 2 tasks quiet for 3+ days: close the ones that are done")
          and "Tasks waiting for your decision are not closed." in pop and pop.rstrip().endswith("Send Cancel"), pop)
    page.keyboard.press("Escape")
    page.click('#vTidy [data-act="tidy"]')
    page.click('#vTidy [data-act="tidyok"]')
    page.wait_for_timeout(400)
    check("…and its toast and header line", f"Asked {st['name']} to tidy 2" in page.inner_text("#toast") and f"asked {st['name']} to tidy 2" in page.evaluate("document.getElementById('vNote').textContent"))
    check("no page error", not errors, errors[:5])
    page.close()


app_host = (HERE / "web" / "office_app_host.js").read_text(encoding="utf-8")
check("the phone app's host has no tidy (read only)", "tidy" not in app_host.lower() and "task_tidy" not in app_host)
office_html = (HERE / "web" / "office.html").read_text(encoding="utf-8")
check("the button is gated on !APP, this computer's board and board.tidy", "if (APP || view !== 'board' || viewPeer() || !h || typeof h.tidy !== 'function') return null;" in office_html)

H.SHOTS.mkdir(exist_ok=True)
srv = H.serve()
base = f"http://127.0.0.1:{srv.server_port}"
with H.sync_playwright() as pw:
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
                run_demo(browser, base, engine)
            finally:
                browser.close()
    finally:
        srv.shutdown()

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
