#!/usr/bin/env python3
"""The task board's table, sheet by sheet (web/board_table.js, web/board_table.css, wired in web/office.html), in the real page
with a stand-in Python side.

Asked for: the table answered only the urgent tasks (the questions waiting on the person). The other tasks get a tab, like the
sheets of a workbook, to look at them and answer several at once.
  - tabs across the top: 等你決定 (the questions, as before), then 緊急 重要 進行中 不急: the sticky notes' lanes (same classification, same
    order, one lane per task); a question sits only under 等你決定, so 等你決定 + 緊急 is the sticky 緊急 lane; each tab has its count;
    the last tab is remembered (office.json: boardSheet); Arrow keys move between the tabs; zh and en
  - a row in the other sheets: #id, why it is in the lane, status, owner (face, name), how long since it moved, the full title (wrapped,
    scrolls when long), 背景 (next step, latest notes), related chips; no quick picks; the answer box has 留言 (default) or 「我做好了」
    (only where the sticky card offers it: the task is the person's or waits on them)
  - the footer and Shift+Enter send the CURRENT sheet's filled rows only ({id, text, action}); a note leaves the task open and the box
    usable with 「已留言」, a done may be empty; drafts and each row's action survive switching sheets and closing the board, and go
    when the task closes; the footer says how many are filled in other sheets
  - 請主要 bot 標出相關題目 is on 等你決定 only; a question still sends as a reply
  - no sideways scroll at 800 and 560 px; no page error
Demo data only (made-up names). Headless Chromium (WebKit when playwright has it). Screenshots: qa-shots/board-sheets-*.png.
Run: .venv/bin/python tests_board_sheets_ui.py
"""
import copy
import json
import pathlib
import sys
import time
import types

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_src = (HERE / "tests_board_table_ui.py").read_text(encoding="utf-8")
T = types.ModuleType("board_table_harness")
T.__file__ = str(HERE / "tests_board_table_ui.py")
exec(compile(_src[:_src.index("\ndef run(")], T.__file__, "exec"), T.__dict__)   # its stand-in Python side and helpers, not its run
H = T.H
NOW = time.time()
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:500]}")


# ── the data: two questions, and one to three tasks in each lane ───────────────────────────────────────────────────────
LONG = "示範：很長的進行中任務。" + "這一段說明沒有空白而且很長很長所以一定要換行才放得下" * 14 + " ① 方案甲 ② 方案乙"
DEC = T.DEC[:2]                                                                           # 41 and 42 (the questions)
OTHERS = {
    60: H.task(60, "示範：報價單已經過期了，要補寄", "doing", "eng", "chief", "", "補寄給客戶", NOW - 7200, 7200),           # 緊急: overdue
    61: H.task(61, "示範：登入頁改版（卡在驗證）", "doing", "eng", "chief", "", "補上表單驗證", None, 90000),              # 重要: stuck
    62: H.task(62, "示範：週報要在明天中午前寄出", "doing", "res", "user", "", "整理本週數字", NOW + 4 * 3600, 900),      # 重要: due soon
    63: H.task(63, LONG, "doing", "eng", "chief", "", "先把方案甲做完再看乙", None, 600),                                   # 進行中 (not the person's)
    64: H.task(64, "示範：等你確認版型", "waiting", "res", "chief", "user", "等你看過版型", None, 1800),                    # 進行中: waits on the person
    65: H.task(65, "示範：回覆客戶的信", "doing", "user", "chief", "", "寫完寄出", None, 4000),                             # 進行中: the person's own
    66: H.task(66, "示範：整理素材", "todo", "res", "user", "", "列清單", None, 20000),                                    # 不急
    67: H.task(67, "示範：換一張封面圖", "todo", "eng", "chief", "", "", None, 30000),                                    # 不急
}
STUCK = [dict(OTHERS[61], idle_s=90000)]
OPEN = [t for i, t in OTHERS.items() if i != 61]
TASKS = {"success": True, "decisions": DEC, "stuck": STUCK, "open": DEC + OPEN + STUCK}
QIDS = [41, 42]
LANES = {"ask": [41, 42], "p1": [60], "p2": [61, 62], "p3": [63, 64, 65], "p4": [66, 67]}


def tdata():
    out = T.__dict__["_tdata0"]()
    for i, t in OTHERS.items():
        out[str(i)] = {"id": i, "title": t["title"], "next_step": t["next_step"], "status": t["status"], "created_at": NOW - 90000, "updated_at": t["updated_at"],
                       "parent_id": None, "children": [], "depends_on": [], "notes": [], "related": []}
    out["63"].update(parent_id=60, depends_on=[66], next_step="先把方案甲做完再看乙",
                     notes=[{"ts": NOW - 700, "actor": "eng", "kind": "note", "text": "甲的畫面已經好了"}, {"ts": NOW - 5000, "actor": "chief", "kind": "note", "text": "乙等客戶回覆"}],
                     related=[{"id": 64, "why": "版型沒確認就不能收尾"}])
    return out


T.__dict__["_tdata0"] = T.tdata
T.tdata = tdata
# the stand-in's answer-all that knows the actions: a reply closes the question, a done closes the person's own task (a task waiting on them goes on),
# a note changes nothing; a reply / note needs its text, a done does not
T.STUB_ADD = """
      case 'task_answer_all': { const a = JSON.parse(args[0]).answers; window.__answerCalls.push(a);
        return (async () => {
          const all = () => [].concat(window.__tasks.decisions, window.__tasks.stuck, window.__tasks.open), find = id => all().find(t => t.id === id);
          const results = a.map(x => { const act = x.action || 'reply', t = find(x.id);
            if (!['reply', 'note', 'done'].includes(act)) return {id: x.id, success: false, code: 'invalid', message: 'bad action'};
            if (!t) return {id: x.id, success: false, code: 'not_found', message: 'gone'};
            if (act !== 'done' && !x.text.trim()) return {id: x.id, success: false, code: 'empty', message: 'empty', action: act};
            if (act === 'done' && t.owner !== 'user' && t.waiting_on !== 'user') return {id: x.id, success: false, code: 'not_waiting', message: '這件不是在等你', action: act};
            return {id: x.id, action: act, success: true, code: 'sent', message: 'ok', tell: ''}; });
          for (const r of results) { const x = a.find(y => y.id === r.id); if (r.success && x && x.tell) { window.__sent.push([x.tell.sid, x.tell.line]); window.__toldByBackend = (window.__toldByBackend || 0) + 1; r.told = true; } }
          for (const r of results.filter(r => r.success)) { const t = find(r.id);
            if (r.action === 'reply' || (r.action === 'done' && t.owner === 'user')) for (const k of ['decisions', 'stuck', 'open']) window.__tasks[k] = window.__tasks[k].filter(y => y.id !== r.id);
            else if (r.action === 'done') { t.waiting_on = ''; t.status = 'doing'; } }
          const ok = results.filter(r => r.success).map(r => r.id);
          return JSON.stringify({success: ok.length > 0, sent: ok.length, failed: results.filter(r => !r.success && r.code !== 'empty').length, skipped: results.filter(r => r.code === 'empty').length, results,
            summary: ok.length ? {success: true, code: 'sent', message: '已把這一輪的摘要交給 示範秘書長。', to: '示範秘書長'} : {success: false, code: 'none', message: '', to: ''}}); })(); }
""" + T.STUB_ADD


def start(browser, errors, sheet="ask", **kw):
    extra = kw.pop("extra", None)
    pf = {"boardView": "table"}
    if sheet != "ask":
        pf["boardSheet"] = sheet
    pf.update(extra or {})
    page = T.new_page(browser, errors, prefs=pf, tasks=kw.pop("tasks", TASKS), **kw)
    fr = H.open_office(page)
    fr.evaluate("__office.openView('board')")
    fr.wait_for_selector("#vBody .bttable, #vBody .btempty", timeout=8000)
    fr.wait_for_function("document.querySelector('.btsheet')", timeout=5000)
    page.wait_for_timeout(500)
    return page, fr


def tabs(fr):
    return fr.evaluate("[...document.querySelectorAll('.btsheet')].map(b => [b.dataset.sheet, b.querySelector('.btsn').textContent, +b.querySelector('.cnt').textContent, b.getAttribute('aria-selected') === 'true'])")


def go(fr, page, sheet):
    fr.click(f'.btsheet[data-sheet="{sheet}"]')
    fr.wait_for_function("(s) => { const b = document.querySelector('.btsheet.on'); return b && b.dataset.sheet === s; }", arg=sheet, timeout=5000)
    page.wait_for_timeout(250)


def ids(fr):
    return fr.evaluate("[...document.querySelectorAll('.btr')].map(r => +r.dataset.id)")


def shot(page, name, shoot):
    if shoot:
        H.SHOTS.mkdir(exist_ok=True)
        page.screenshot(path=str(H.SHOTS / f"board-sheets-{name}.png"))


def calls(page):
    return page.evaluate("window.__answerCalls")


def overflow(fr):
    return fr.evaluate("""() => { const b = document.getElementById('vBody'); const w = document.getElementById('wBox').getBoundingClientRect();
        const bad = [...document.querySelectorAll('#vBody .btr, #vBody .btfoot, #vBody .btt, #vBody .btbox, #vBody .btsheets, #vBody .btsheet')].filter(e => e.getBoundingClientRect().right > w.right + 1 || e.scrollWidth > e.clientWidth + 1);
        return {scroll: b.scrollWidth - b.clientWidth, bad: bad.map(e => e.className + ':' + e.scrollWidth + '/' + e.clientWidth)}; }""")


def run(browser, engine):
    shoot = engine == "chromium"
    errors = []

    print(f"[{engine}] the tabs")
    page, fr = start(browser, errors)
    tb = tabs(fr)
    check("five tabs: 等你決定, then the sticky notes' lanes 緊急 重要 進行中 不急, the first selected",
          [(k, n) for k, n, _, _ in tb] == [("ask", "等你決定"), ("p1", "緊急"), ("p2", "重要"), ("p3", "進行中"), ("p4", "不急")] and [x[3] for x in tb] == [True, False, False, False, False], tb)
    lanes = fr.evaluate("__office.lanes()")
    sticky = {f"p{l['p']}": l["ids"] for l in lanes}
    check("(control) the sticky notes' lanes hold what the data says, and the question is in the red lane there too",
          sticky["p1"] == [41, 42, 60] or sorted(sticky["p1"]) == [41, 42, 60], sticky)
    counts = {k: c for k, _, c, _ in tb}
    check("each tab has its count: the questions, and every other lane's own", counts == {k: len(v) for k, v in LANES.items()}, counts)
    check("等你決定 + 緊急 is the sticky 緊急 lane (a question counts once, under 等你決定); the other three lanes are the sticky lanes' counts",
          counts["ask"] + counts["p1"] == len(sticky["p1"]) and counts["p2"] == len(sticky["p2"]) and counts["p3"] == len(sticky["p3"]) and counts["p4"] == len(sticky["p4"]), (counts, sticky))
    check("the first sheet is today's table: the questions, unchanged", T.ids(fr) == [41, 42] and fr.evaluate("!!document.querySelector('.btg') && !!document.querySelector('.btpick')"), T.ids(fr))
    check("tabs are a tab list (role=tablist / tab, aria-selected, one tab stop)", fr.evaluate("""!!document.querySelector('[role=tablist] [role=tab][aria-selected=true]')
        && [...document.querySelectorAll('.btsheet')].filter(b => b.tabIndex === 0).length === 1 && !!document.querySelector('[role=tabpanel]')"""))
    shot(page, "ask", shoot)
    for key in ("p1", "p2", "p3", "p4"):
        go(fr, page, key)
        sheet_ids = ids(fr)
        want = [i for i in sticky[key] if i not in QIDS]
        check(f"the {key} sheet lists the sticky lane's tasks in the lane's own order, no question", sheet_ids == want and sorted(sheet_ids) == LANES[key], (sheet_ids, want))
    check("another sheet has no related-questions button, no quick picks, no asker groups",
          fr.evaluate("!document.querySelector('[data-act=btrel]') && !document.querySelector('.btpick') && !document.querySelector('.btg')"))
    go(fr, page, "ask")
    check("…and 等你決定 has the related-questions button", fr.evaluate("!!document.querySelector('[data-act=btrel]')"))
    page.close()

    print(f"[{engine}] the last sheet is remembered")
    page, fr = start(browser, errors)
    go(fr, page, "p3")
    page.wait_for_timeout(700)
    check("choosing a sheet is saved (office.json: boardSheet)", T.prefs(page).get("boardSheet") == "p3", T.prefs(page))
    fr.evaluate("__office.closeView()")
    fr.evaluate("__office.openView('board')")
    fr.wait_for_selector(".btsheet", timeout=5000)
    page.wait_for_timeout(300)
    check("closing the board and opening it again: the same sheet", [x[0] for x in tabs(fr) if x[3]] == ["p3"] and sorted(ids(fr)) == LANES["p3"], tabs(fr))
    fr.press('.btsheet[data-sheet="p3"]', "ArrowRight")
    page.wait_for_timeout(250)
    check("ArrowRight moves to the next tab and focuses it", [x[0] for x in tabs(fr) if x[3]] == ["p4"] and fr.evaluate("document.activeElement.dataset.sheet") == "p4", tabs(fr))
    fr.press('.btsheet[data-sheet="p4"]', "ArrowRight")
    page.wait_for_timeout(250)
    check("…and wraps from the last to the first", [x[0] for x in tabs(fr) if x[3]] == ["ask"], tabs(fr))
    go(fr, page, "ask")
    page.wait_for_timeout(700)
    check("back on 等你決定 forgets the choice (the default)", "boardSheet" not in T.prefs(page), T.prefs(page))
    page.close()

    print(f"[{engine}] a row in another sheet")
    page, fr = start(browser, errors, sheet="p3")
    fr.wait_for_function("document.querySelector('#bt-row-63 .btt') && document.querySelector('#bt-row-63 .btbg')", timeout=8000)
    r63 = fr.evaluate("document.querySelector('#bt-row-63').innerText")
    check("a row: #id, status, owner by name, how long since it moved, and the title in full",
          "#63" in r63 and "進行中" in r63 and "示範工程師" in r63 and "分鐘沒動" in r63 and "示範：很長的進行中任務。" in r63 and r63.rstrip().find("方案乙") > 0, r63[:300])
    check("…the owner has a face (an avatar) like the question rows' askers", fr.evaluate("!!document.querySelector('#bt-row-63 .btown img')"))
    t63 = fr.evaluate("""() => { const e = document.querySelector('#bt-row-63 .btt'), cs = getComputedStyle(e);
        e.scrollTop = e.scrollHeight; return {text: e.textContent, ws: cs.whiteSpace, over: cs.overflowY, tall: e.getBoundingClientRect().height, clamp: cs.webkitLineClamp,
          end: e.scrollTop > 0 && Math.abs(e.scrollTop + e.clientHeight - e.scrollHeight) <= 2}; }""")
    check("a long title is whole (no clamp), wraps, and scrolls inside its cell to its last word",
          t63["text"] == LONG and t63["over"] == "auto" and t63["clamp"] in ("none", "") and t63["ws"] == "pre-wrap" and 100 < t63["tall"] < 330 and t63["end"], t63)
    check("no quick picks on a task that is not a question, even when its title lists ① ②", fr.evaluate("!document.querySelector('#bt-row-63 .btpick')") and "①" in r63)
    fr.click("#bt-row-63 .btbg summary")
    bg = fr.evaluate("document.querySelector('#bt-row-63 .btbgb').innerText")
    check("背景 has the next step and the latest notes", "先把方案甲做完再看乙" in bg and "甲的畫面已經好了" in bg and "乙等客戶回覆" in bg, bg)
    chips = fr.evaluate("[...document.querySelectorAll('#bt-row-63 .btchip')].map(c => c.textContent)")
    check("related chips are there: the parent (緊急's task), what it waits for, and the note's reason (a row of this sheet)",
          "相關 #60（上層）" in chips and "相關 #66（要先做）" in chips and "相關 #64" in chips, chips)
    fr.click("#bt-row-63 .btchip[data-id='64']")
    page.wait_for_timeout(500)
    check("a chip to a row of this sheet scrolls to it and highlights it", fr.evaluate("document.querySelector('#bt-row-64').classList.contains('hl')"))
    check("a row with a lane reason shows it only in the red and orange lanes (進行中 repeats the status)", fr.evaluate("!document.querySelector('#bt-row-63 .btrsn')"))
    shot(page, "p3", shoot)
    go(fr, page, "p2")
    check("重要 rows say why: 卡住 and 今天到期 / 明天到期, with the due time",
          fr.evaluate("document.querySelector('#bt-row-61 .btrsn').textContent") == "卡住" and "到期" in fr.evaluate("document.querySelector('#bt-row-62 .btrsn').textContent")
          and "期限" in fr.evaluate("document.querySelector('#bt-row-62 .btdue').textContent"))
    go(fr, page, "p1")
    check("緊急 (the one that is not a question): 逾期, and its due time in red", fr.evaluate("document.querySelector('#bt-row-60 .btrsn').textContent") == "逾期"
          and fr.evaluate("document.querySelector('#bt-row-60 .btdue').classList.contains('late')"))
    shot(page, "p1", shoot)
    page.close()

    print(f"[{engine}] the row's action")
    page, fr = start(browser, errors, sheet="p3")
    has = fr.evaluate("(() => { const o = {}; for (const r of document.querySelectorAll('.btr')) o[r.dataset.id] = [...r.querySelectorAll('input[type=radio]')].map(i => i.value); return o; })()")
    check("every row can take a note; 我做好了 only where the sticky card has Done: the person's own task (65) and the one waiting on them (64), not 63",
          has == {"63": ["note"], "64": ["note", "done"], "65": ["note", "done"]}, has)
    only = fr.evaluate("document.querySelector('#bt-row-63 .btacts').innerText.trim()")
    check("…the row that cannot be done shows 留言 as its one action", only == "留言", only)
    check("留言 is the default (checked), and its box asks for a note", fr.evaluate("document.querySelector('#bt-row-64 input[value=note]').checked")
          and "留言" in fr.evaluate("document.querySelector('#bt-row-64 textarea').placeholder"))
    fr.check("#bt-row-64 input[value=done]")
    check("choosing 我做好了 says in the box that a word on the result is optional",
          "可以不寫" in fr.evaluate("document.querySelector('#bt-row-64 textarea').placeholder") and fr.evaluate("document.querySelector('#bt-row-64 input[value=done]').checked"))
    check("…and counts the row as filled even with no text (done may be empty): 已填 1／3", fr.inner_text(".btcount") == "已填 1／3" and fr.evaluate("!document.querySelector('[data-act=btsend]').disabled"), fr.inner_text(".btcount"))
    fr.check("#bt-row-64 input[value=note]")
    check("going back to 留言 with no text: nothing is filled again, the send button is off", fr.inner_text(".btcount") == "已填 0／3" and fr.evaluate("document.querySelector('[data-act=btsend]').disabled"))
    fr.fill("#bt-row-63 textarea", "   ")
    check("spaces are no note: still 已填 0／3", fr.inner_text(".btcount") == "已填 0／3")
    page.close()

    print(f"[{engine}] drafts and actions stay across sheets and a closed board")
    page, fr = start(browser, errors)
    fr.fill("#bt-row-41 textarea", "週四")
    go(fr, page, "p3")
    fr.fill("#bt-row-63 textarea", "乙先不做")
    fr.check("#bt-row-65 input[value=done]")
    fr.fill("#bt-row-65 textarea", "信寄出了")
    check("the footer counts this sheet's, and says how many are filled in other sheets (the one answer on 等你決定)",
          fr.inner_text(".btcount") == "已填 2／3" and "其他頁還有 1 項已填" in fr.inner_text(".btelse"), (fr.inner_text(".btcount"), fr.inner_text(".btelse")))
    check("a tab with something filled says so", "已填 1" in fr.inner_text('.btsheet[data-sheet="ask"]') and "已填" not in fr.inner_text('.btsheet[data-sheet="p4"]'), fr.inner_text('.btsheet[data-sheet="ask"]'))
    go(fr, page, "p4")
    go(fr, page, "p3")
    check("switching sheets and coming back keeps the text and the action",
          T.val(fr, 63) == "乙先不做" and T.val(fr, 65) == "信寄出了" and fr.evaluate("document.querySelector('#bt-row-65 input[value=done]').checked"))
    page.wait_for_timeout(700)
    d = T.prefs(page).get("boardDrafts") or {}
    check("…and they are in the same store as the questions' drafts (boardDrafts, boardActs)", d.get("41") == "週四" and d.get("63") == "乙先不做" and d.get("65") == "信寄出了"
          and T.prefs(page).get("boardActs") == {"65": "done"}, T.prefs(page))
    fr.evaluate("__office.closeView()")
    fr.evaluate("__office.openView('board')")
    fr.wait_for_selector(".btsheet", timeout=5000)
    page.wait_for_timeout(500)
    check("closing the board and opening it again: still there", T.val(fr, 63) == "乙先不做" and T.val(fr, 65) == "信寄出了" and fr.evaluate("document.querySelector('#bt-row-65 input[value=done]').checked"))
    page.evaluate("window.__tasks.open = window.__tasks.open.filter(t => t.id !== 63); window.__tasks.stuck = window.__tasks.stuck")
    fr.evaluate("__office.refresh && __office.refresh()")
    page.wait_for_function("!(window.__prefs.boardDrafts || {})['63']", timeout=10000)
    page.wait_for_timeout(500)
    check("a task that closes takes its draft with it; the others stay", "63" not in (T.prefs(page).get("boardDrafts") or {}) and (T.prefs(page).get("boardDrafts") or {}).get("65") == "信寄出了", T.prefs(page))
    page.close()

    print(f"[{engine}] sending: the current sheet only")
    page, fr = start(browser, errors)
    fr.fill("#bt-row-41 textarea", "週四")
    go(fr, page, "p3")
    fr.fill("#bt-row-63 textarea", "乙先不做")
    fr.check("#bt-row-64 input[value=done]")
    fr.check("#bt-row-65 input[value=done]")
    fr.fill("#bt-row-65 textarea", "信寄出了")
    shot(page, "p3-filled", shoot)
    order = ids(fr)
    fr.press("#bt-row-63 textarea", "Shift+Enter")
    page.wait_for_function("window.__answerCalls.length === 1", timeout=5000)
    page.wait_for_timeout(900)
    c = calls(page)
    want = {63: ("乙先不做", "note"), 64: ("", "done"), 65: ("信寄出了", "done")}
    check("Shift+Enter sends this sheet's filled rows in one call, each with its action, in table order, and not the question",
          len(c) == 1 and [(x["id"], x["text"], x["action"]) for x in c[0]] == [(i, *want[i]) for i in order], (order, c))
    lines = T.sent(page)
    check("the one to hear each is told in the same call (the backend), in the card's own words: 留言 / 我做好了",
          page.evaluate("window.__toldByBackend") >= 2 and any("#63" in l[1] and "留言：乙先不做" in l[1] for l in lines) and any("#65" in l[1] and "我做好了：信寄出了" in l[1] for l in lines), lines)
    check("a done with no text is told as 我做好了 with nothing after it", any("#64" in l[1] and l[1].endswith("我做好了") for l in lines) or not any("#64" in l[1] for l in lines), lines)
    res = fr.inner_text(".btres")
    check("the result line: sent 3 (1 note, 2 done) and the summary's outcome", "已送出 3 項" in res and "留言 1" in res and "做好了 2" in res and "已把這一輪的摘要交給 示範秘書長" in res, res)
    fr.wait_for_function("document.querySelectorAll('.btr').length === 2", timeout=15000)
    check("the person's own done is gone from the sheet (it closed); the noted task and the one waiting on them stay (they are still open)", sorted(ids(fr)) == [63, 64], ids(fr))
    check("a noted row stays usable: its draft is cleared, it says 已留言, and its box is not locked",
          T.val(fr, 63) == "" and "已留言" in fr.inner_text("#bt-row-63 .btmsg") and fr.evaluate("!document.querySelector('#bt-row-63 textarea').readOnly && !document.querySelector('#bt-row-63').classList.contains('sent')"))
    check("…the 我做好了 row that stays shows 已標成做好了 and goes back to 留言", "已標成做好了" in fr.inner_text("#bt-row-64 .btmsg") and fr.evaluate("document.querySelector('#bt-row-64 input[value=note]').checked"))
    page.wait_for_timeout(600)
    check("their drafts and actions are cleared from the store; the question's draft is still there (another sheet)",
          not any(k in (T.prefs(page).get("boardDrafts") or {}) for k in ("63", "65")) and (T.prefs(page).get("boardDrafts") or {}).get("41") == "週四" and not T.prefs(page).get("boardActs"), T.prefs(page))
    shot(page, "p3-sent", shoot)
    go(fr, page, "ask")
    check("the question on the other sheet was not sent, and still waits with its text", T.val(fr, 41) == "週四" and T.ids(fr) == [41, 42] and len(calls(page)) == 1)
    fr.press("#bt-row-41 textarea", "Shift+Enter")
    page.wait_for_function("window.__answerCalls.length === 2", timeout=5000)
    page.wait_for_timeout(500)
    c = calls(page)
    check("on 等你決定 Shift+Enter sends the question as a reply (as before, now with its action)", [(x["id"], x["text"], x["action"]) for x in c[1]] == [(41, "週四", "reply")], c[1])
    fr.wait_for_function("document.querySelectorAll('.btr').length === 1", timeout=15000)
    check("…and the answered question is gone (a reply closes it), with the old result line", "已送出 1 題" in fr.inner_text(".btres") and T.ids(fr) == [42], fr.inner_text(".btres"))
    page.close()

    print(f"[{engine}] a note that fails, an empty round")
    page, fr = start(browser, errors, sheet="p4")
    page.evaluate("window.__fail = {}")
    fr.fill("#bt-row-66 textarea", "先不急")
    go(fr, page, "p4")
    fr.press("#bt-row-66 textarea", "Shift+Enter")
    page.wait_for_function("window.__answerCalls.length === 1", timeout=5000)
    page.wait_for_timeout(600)
    check("a note on a 不急 task goes through and the task stays", [(x["id"], x["action"]) for x in calls(page)[0]] == [(66, "note")] and 66 in ids(fr), calls(page))
    fr.evaluate("document.querySelector('#bt-row-66 textarea').blur()")
    fr.press("#bt-row-67 textarea", "Shift+Enter")
    page.wait_for_timeout(300)
    check("Shift+Enter with nothing filled in this sheet sends nothing and says so", len(calls(page)) == 1 and "先填好至少一列" in fr.inner_text("#toast"), (len(calls(page)), fr.inner_text("#toast")))
    page.close()

    print(f"[{engine}] widths")
    for w in (800, 560):
        page, fr = start(browser, errors, sheet="p3", width=w, height=860)
        fr.wait_for_function("document.querySelector('#bt-row-63 .btt')", timeout=8000)
        fr.fill("#bt-row-65 textarea", "x" * 90)
        page.wait_for_timeout(300)
        o = overflow(fr)
        check(f"{w} px: the tabs, the long row and the footer fit: no sideways scroll", o["scroll"] <= 1 and not o["bad"], o)
        edge = fr.evaluate("getComputedStyle(document.querySelector('#bt-row-63 td')).borderLeftColor")
        check(f"{w} px: the row keeps its lane's colour on the left edge (進行中 yellow, not the red of a question)", edge == "rgb(230, 196, 60)", edge)
        shot(page, f"p3-{w}", shoot)
        go(fr, page, "ask")
        o = overflow(fr)
        check(f"{w} px: 等你決定 too", o["scroll"] <= 1 and not o["bad"], o)
        page.close()

    print(f"[{engine}] English")
    page, fr = start(browser, errors, locale="en-US", sheet="p3")
    fr.wait_for_function("document.querySelector('#bt-row-63 .btt')", timeout=8000)
    tb = tabs(fr)
    check("the tabs are in English: Waiting for you, Urgent, Important, In progress, To do", [n for _, n, _, _ in tb] == ["Waiting for you", "Urgent", "Important", "In progress", "To do"], tb)
    en = fr.evaluate("document.querySelector('#bt-row-64').innerText")
    acts = fr.evaluate("document.querySelector('#bt-row-64 .btacts').innerText")
    check("a row reads in English: owner, status, idle; the actions are 'Leave a note' / 'Done'", "Owner" in en and "In progress" in en or "Waiting" in en, en)
    check("…the actions", "Leave a note" in acts and "Done" in acts, acts)
    check("the footer and the hint are in English", fr.inner_text(".btcount").startswith("Filled 0 / 3") and "Shift + Enter in any box sends the filled rows of this sheet" in fr.inner_text(".btkeys"), fr.inner_text(".btkeys"))
    fr.fill("#bt-row-65 textarea", "sent the mail")
    fr.check("#bt-row-64 input[value=done]")
    fr.press("#bt-row-65 textarea", "Shift+Enter")
    page.wait_for_function("window.__answerCalls.length === 1", timeout=5000)
    page.wait_for_timeout(700)
    res = fr.inner_text(".btres")
    check("the result line is in English", "Sent 2 items" in res and "1 note" in res and "1 done" in res, res)
    shot(page, "en", shoot)
    page.close()
    check(f"[{engine}] no page error", not errors, errors[:5])


H.SHOTS.mkdir(exist_ok=True)
srv = H.serve()
T.BASE = f"http://127.0.0.1:{srv.server_port}"
with H.sync_playwright() as pw:
    try:
        for engine in (sys.argv[1:] or ("chromium", "webkit")):
            try:
                browser = getattr(pw, engine).launch()
            except Exception as e:                       # webkit is optional: `playwright install webkit`
                if engine == "chromium":
                    raise
                print(f"[{engine}] not installed, skipped: {str(e).splitlines()[0][:80]}")
                continue
            try:
                run(browser, engine)
            finally:
                browser.close()
    finally:
        srv.shutdown()

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
