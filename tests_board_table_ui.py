#!/usr/bin/env python3
"""The task board's table view (web/board_table.js, web/board_table.css, wired in web/office.html and web/office.js), in the real
page with a stand-in Python side.

Asked for: with many questions waiting on the person, answering one sticky note at a time is tiring and nothing says which
questions depend on each other. A second way to look at the board: a table of every open question, answered one by one and
sent together.
  - a switch 便利貼 / 表格 in the board's header (this computer's board only), remembered (office.json: boardView), kept when the
    board is closed and opened again; a paired computer's board and the phone app are sticky notes only (no switch, no inputs)
  - one row per open question (what the board marks 等你決定): #id, the FULL text (wrapped, line breaks kept, never clipped), who asked
    (face, name) and how long it has waited, the related questions, a collapsible 背景 (next step, latest notes), the answer box
  - rows of the same asker sit together, oldest first; chips 相關 #N with parent / child / waits-for in words and the notes' reasons
    on hover (both ways); a chip scrolls to and highlights that row, or opens the card of a task that is not a question
  - quick picks for ①②③, 1. / (1) and A. / B. lists put the option in the box (editable); none for plain text
  - 已填 N／M and 送出 N 題; Shift/⌘/Ctrl+Enter in any box sends every filled answer, Enter is a new line, no send during an IME
    composition or while sending; empty answers are not sent; each row that failed keeps its text and says why; the asker of each
    answer is told, and the round's one summary to the primary bot is in the result line (or why there is none)
  - drafts survive closing the board and switching views, are dropped when the task is no longer open
  - 請主要 bot 標出相關題目: one request; unavailable with the reason in words (no primary bot, fewer than two questions, asked
    less than 30 minutes ago); a refusal is shown
  - no sideways scroll at 1280, 800 and 560 px, a very long word included; English too
Demo data only (made-up names). Headless Chromium, and WebKit when playwright has it.
Screenshots (Chromium): qa-shots/board-table-*.png. Needs playwright; SKIP without it. Run: .venv/bin/python tests_board_table_ui.py
"""
import copy
import json
import pathlib
import sys
import time
import types

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_src = (HERE / "tests_office_board_ui.py").read_text(encoding="utf-8")
H = types.ModuleType("office_board_harness")
H.__file__ = str(HERE / "tests_office_board_ui.py")
exec(compile(_src[:_src.index("\ndef run(")], H.__dict__["__file__"], "exec"), H.__dict__)   # its stand-in Python side and helpers, not its run
_app = (HERE / "tests_office_app_mode_ui.py").read_text(encoding="utf-8")
A = types.ModuleType("office_app_harness")
A.__file__ = str(HERE / "tests_office_app_mode_ui.py")
exec(compile(_app[:_app.index("\ndef run(")], A.__dict__["__file__"], "exec"), A.__dict__)        # the phone app's stand-in host

passed = failed = 0
NOW = time.time()
H_ = 3600


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:400]}")


# ── the data ──────────────────────────────────────────────────────────────────────────────────────────────────────
LONG = "示範：很長的問題。" + "這一段說明沒有任何空白而且很長很長所以一定要換行才放得下" * 24 + "\n第二行：" + "x" * 140 + "\n第三行要保留"
RAW = {   # what the store has: the full text, with line breaks in two of them (the list rows have it collapsed)
    41: "示範：上線時間 ① 週四 ② 週五",
    42: "示範：資料庫升級\n要不要一起帶上？\n(1) 帶上\n(2) 先不要",
    43: "示範：公告文案 A. 正式版 B. 輕鬆版",
    44: "示範：這份摘要要寄給誰",
    45: LONG,
}
ASKER = {41: "eng", 42: "res", 43: "eng", 44: "chief", 45: "chief"}
AGE = {41: 6.5 * H_, 42: 4.2 * H_, 43: 2.1 * H_, 44: 50 * 60, 45: 10 * 60}


CFG0 = copy.deepcopy(H.CFG)
BOTS0 = copy.deepcopy(H.BOTS)


def decision(i):
    t = H.task(i, " ".join(RAW[i].split()), "waiting", "user", ASKER[i], "user", "等你決定", None, 300, "decision")
    t["created_at"] = NOW - AGE[i]
    return t


DEC = [decision(i) for i in (41, 42, 43, 44, 45)]
WORK = [H.task(50, "示範：整理上線清單", "doing", "eng", "chief"), H.task(51, "示範：先把備份做完", "doing", "eng", "chief")]
TASKS = {"success": True, "decisions": DEC, "stuck": [], "open": DEC + WORK}


def tdata():
    out = {}
    for t in DEC:
        i = t["id"]
        out[str(i)] = {"id": i, "title": RAW[i], "next_step": "等你決定", "status": "waiting", "created_at": NOW - AGE[i], "updated_at": t["updated_at"],
                       "parent_id": None, "children": [], "depends_on": [], "notes": [], "related": []}
    out["41"].update(parent_id=50, depends_on=[51], related=[{"id": 42, "why": "同一個上線窗口，資料庫沒升級就不能週四上"}],
                     next_step="週四是客戶的窗口；週五要看資料庫升級有沒有帶上。",
                     notes=[{"ts": NOW - 900, "actor": "eng", "kind": "note", "text": "客戶說週四下午比較方便"},
                            {"ts": NOW - 2400, "actor": "chief", "kind": "result", "text": "備份已經做完"}])
    return out


STUB_ADD = """
      case 'office_prefs': return R({success: true, prefs: window.__prefs});
      case 'office_prefs_save': window.__prefs = JSON.parse(args[0]); window.__saves++; return R({success: true});
      case 'task_table_data': { const ids = JSON.parse(args[0]), out = {}; window.__tdCalls.push(ids); for (const i of ids) if (window.__tdata[i]) out[i] = window.__tdata[i];
        return R({success: true, tasks: out, related_last: window.__relLast || null}); }
      case 'task_answer_all': { const a = JSON.parse(args[0]).answers; window.__answerCalls.push(a);
        return (async () => { if (window.__delay) await new Promise(r => setTimeout(r, window.__delay));
            while (window.__hold) await new Promise(r => setTimeout(r, 20));
          const fail = window.__fail || {}, results = a.map(x => fail[x.id] ? {id: x.id, success: false, code: 'closed', message: fail[x.id], tell: ''}
            : x.text.trim() ? {id: x.id, success: true, code: 'sent', message: 'ok', tell: ''} : {id: x.id, success: false, code: 'empty', message: 'empty'});
          // the backend tells an asker whose tab is here in the same call (api_tasks._answer_tell → chat_send)
          for (const r of results) { const x = a.find(y => y.id === r.id); if (r.success && x && x.tell) { window.__sent.push([x.tell.sid, x.tell.line]); window.__toldByBackend = (window.__toldByBackend || 0) + 1; r.told = true; } }
          const ok = results.filter(r => r.success).map(r => r.id);
          for (const k of ['decisions', 'stuck', 'open']) window.__tasks[k] = window.__tasks[k].filter(t => !ok.includes(t.id));
          const sum = !ok.length ? {success: false, code: 'none', message: '', to: ''} : window.__noPrimary ? {success: false, code: 'no_primary', message: '還沒有主要 bot，所以沒有送摘要。', to: ''}
            : {success: true, code: 'sent', message: '已把這一輪的摘要交給 示範秘書長。', to: '示範秘書長'};
          return JSON.stringify({success: ok.length > 0, sent: ok.length, failed: results.filter(r => !r.success && r.code !== 'empty').length, skipped: 0, results, summary: sum}); })(); }
      case 'task_related_request': { window.__relCalls.push(1); const r = window.__relReply;
        if (r.success) window.__relLast = {at: Date.now() / 1000, to: '示範秘書長', count: 5}; return R(r); }
      case 'chat_send': window.__sent.push([args[0], args[1]]); return R({success: true});
      case 'task_save_image': window.__saved = (window.__saved || 0) + 1; return R(String(args[0]).startsWith('data:image/') ? {success: true, path: '/demo/state/board-images/board_' + window.__saved + '.png'} : {success: false, code: 'not_image'});
      default: return R('{}');"""


def stub(prefs=None):
    s = H.stub()
    for old in ("      case 'office_prefs': return R({success: true, prefs: {mode: 'iso'}});\n", "      case 'office_prefs_save': return R({success: true});\n"):
        assert s.count(old) == 1
        s = s.replace(old, "")
    assert s.count("      default: return R('{}');") == 1
    s = s.replace("      default: return R('{}');", STUB_ADD)
    return s + ("\nif (window.top === window) { window.__prefs = %s; window.__saves = 0; window.__sent = []; window.__tdCalls = []; window.__answerCalls = []; window.__relCalls = [];\n"
                "  window.__tdata = %s; window.__relReply = {success: true, code: 'sent', message: '已請 示範秘書長 標出相關題目。', count: 5, to: '示範秘書長'}; }\n"
                % (json.dumps(dict({"mode": "iso"}, **(prefs or {})), ensure_ascii=False), json.dumps(tdata(), ensure_ascii=False)))


def new_page(browser, errors, *, width=1280, height=820, locale="zh-TW", prefs=None, tasks=None, primary=True):
    H.TASKS = copy.deepcopy(tasks if tasks is not None else TASKS)
    cfg = copy.deepcopy(CFG0)
    cfg["settings"]["language"] = "en" if locale.startswith("en") else "zh-TW"
    H.CFG = cfg
    bots = copy.deepcopy(BOTS0)
    if not primary:
        bots["primary"] = ""
        for r in bots["roster"].values():
            r["bot"].pop("primary", None)
    H.BOTS = bots
    page = browser.new_page(viewport={"width": width, "height": height}, locale=locale)
    page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
    page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
    page.add_init_script(stub(prefs))
    page.goto(BASE + "/index.html")
    page.wait_for_selector("#sb-footer-row", timeout=20000)
    page.wait_for_function("window.SFOffice && window.SFBots && SFBots.enabled()", timeout=20000)
    return page


DATA_IN = "document.querySelector('#bt-row-42 .btt') && document.querySelector('#bt-row-42 .btt').textContent.includes('\\n')"   # the store's text (line breaks) has replaced the list row's collapsed title


def open_board(page, table=None, wait_rows=True):
    fr = H.open_office(page)
    fr.evaluate("__office.openView('board')")
    fr.wait_for_selector("#vBody .wb", timeout=5000)
    if table:
        if not fr.query_selector(".bttable"):
            fr.click('#vHeadX [data-act="bmode"][data-mode="table"]')
        fr.wait_for_selector(".bttable, .btempty", timeout=5000)
        if wait_rows:
            fr.wait_for_function(DATA_IN, timeout=8000)
    page.wait_for_timeout(200)
    return fr


def board_alone(page):
    page.evaluate("SFOffice.openBoard()")
    page.wait_for_selector("#sfo-overlay iframe", timeout=5000)
    page.wait_for_function("(() => { const f = document.querySelector('#sfo-overlay iframe'); try { return !!f.contentWindow.__office; } catch (e) { return false; } })()", timeout=8000)
    return H.office(page)


def ids(fr):
    return fr.evaluate("[...document.querySelectorAll('.btr')].map(r => +r.dataset.id)")


def val(fr, i):
    return fr.evaluate("(i) => document.querySelector(`#bt-row-${i} textarea`).value", i)


def shot(page, name, shoot):
    if shoot:
        H.SHOTS.mkdir(exist_ok=True)
        page.screenshot(path=str(H.SHOTS / f"board-table-{name}.png"))


def prefs(page):
    return page.evaluate("window.__prefs")


def sent(page):
    return page.evaluate("window.__sent")


def answer_calls(page):
    return page.evaluate("window.__answerCalls")


def overflow(fr):
    return fr.evaluate("""() => { const b = document.getElementById('vBody'); const w = document.getElementById('wBox').getBoundingClientRect();
        const bad = [...document.querySelectorAll('#vBody .btr, #vBody .btfoot, #vBody .btt, #vBody .btbox')].filter(e => e.getBoundingClientRect().right > w.right + 1 || e.scrollWidth > e.clientWidth + 1);
        return {scroll: b.scrollWidth - b.clientWidth, bad: bad.map(e => e.className + ':' + e.scrollWidth + '/' + e.clientWidth)}; }""")


def run(browser, engine):
    shoot = engine == "chromium"
    errors = []

    print(f"[{engine}] the switch")
    page = new_page(browser, errors)
    fr = open_board(page)
    heads = fr.evaluate("[...document.querySelectorAll('#vHeadX [data-act=bmode]')].map(b => b.textContent.trim() + ':' + b.getAttribute('aria-pressed'))")
    check("this computer's board has 便利貼 / 表格 in its header; the sticky notes are the default and what shows",
          heads == ["便利貼:true", "表格:false"] and fr.evaluate("!!document.querySelector('#vBody .wb-lanes') && !document.querySelector('.bttable')"), heads)
    check("the switch has its guide mark (data-guide) so the guide can name it", fr.evaluate("!!document.querySelector('#vHeadX [data-guide=board-table]')"))
    fr.click('#vHeadX [data-act="bmode"][data-mode="table"]')
    fr.wait_for_selector(".bttable", timeout=5000)
    check("表格 shows the table in place of the lanes, and is the pressed one", fr.evaluate("!document.querySelector('#vBody .wb-lanes')")
          and fr.evaluate("document.querySelector('#vHeadX [data-mode=table]').getAttribute('aria-pressed')") == "true")
    page.wait_for_timeout(700)
    check("…and it is remembered (office.json: boardView = table)", prefs(page).get("boardView") == "table", prefs(page))
    fr.evaluate("__office.closeView()")
    fr.evaluate("__office.openView('board')")
    fr.wait_for_selector("#vBody .wb", timeout=5000)
    check("closing the board and opening it again: still the table", fr.evaluate("!!document.querySelector('.bttable')"))
    fr = open_board(page, wait_rows=False)
    check("closing the office and opening it again: still the table", fr.evaluate("!!document.querySelector('.bttable')"))
    fr.click('#vHeadX [data-act="bmode"][data-mode="notes"]')
    fr.wait_for_selector("#vBody .wb-lanes", timeout=5000)
    page.wait_for_timeout(700)
    check("便利貼 puts the sticky notes back (unchanged: four lanes, one note per task) and forgets the choice",
          fr.evaluate("document.querySelectorAll('#vBody .nt').length") == 7 and "boardView" not in prefs(page), prefs(page))
    page.close()

    print(f"[{engine}] the rows")
    page = new_page(browser, errors, prefs={"boardView": "table"})
    fr = open_board(page, table=True)
    check("a saved choice opens the table at once", ids(fr) != [])
    check("one row per open question (the five decisions, not the two work tasks), asker's group first, oldest first inside a group",
          ids(fr) == [41, 43, 42, 44, 45], ids(fr))
    grp = fr.evaluate("[...document.querySelectorAll('.btg')].map(g => g.innerText.replace(/\\s+/g, ' ').trim())")
    check("each group has a header: who (face and name) and how many", fr.evaluate("[...document.querySelectorAll('.btg .cnt')].map(c => c.textContent)") == ["2", "1", "2"]
          and "示範工程師" in grp[0] and "示範研究員" in grp[1] and "示範秘書長" in grp[2] and fr.evaluate("document.querySelectorAll('.btg img').length") == 3, grp)
    row41 = fr.evaluate("document.querySelector('#bt-row-41').innerText")
    check("a row: #id, how long it waited, the question", "#41" in row41 and "等了 6 小時" in row41 and "示範：上線時間 ① 週四 ② 週五" in row41, row41)
    waits = {i: fr.evaluate("document.querySelector('#bt-row-%d .btwait').textContent" % i) for i in (42, 43, 44)}
    check("…the others' waits: 4 hours, 2 hours, 50 minutes", waits[42] == "等了 4 小時" and waits[43] == "等了 2 小時" and waits[44] in ("等了 50 分鐘", "等了 51 分鐘", "等了 52 分鐘"), waits)
    t45 = fr.evaluate("""() => { const e = document.querySelector('#bt-row-45 .btt'); const cs = getComputedStyle(e);
        e.scrollTop = e.scrollHeight; const end = e.scrollTop > 0 && Math.abs(e.scrollTop + e.clientHeight - e.scrollHeight) <= 2;
        return {text: e.textContent, ws: cs.whiteSpace, clamp: cs.webkitLineClamp, over: cs.overflowY, tall: e.getBoundingClientRect().height, lines: e.scrollHeight / parseFloat(cs.lineHeight), end}; }""")
    # Reported: a long question was cut off; asked: let it scroll when it is long. All of it is in the cell, a very long
    # one scrolls inside it (to its last word) instead of stretching the row past twelve lines.
    check("the full text of a long question is there (600+ characters), no line clamp; a very long one scrolls in its cell to its last word",
          t45["text"] == LONG and len(t45["text"]) > 600 and t45["clamp"] in ("none", "") and t45["over"] == "auto" and 150 < t45["tall"] < 330
          and t45["lines"] > 12 and t45["end"], {k: v for k, v in t45.items() if k != "text"})
    check("…line breaks are kept (pre-wrap), here and in a short question from the store", t45["ws"].startswith("pre-wrap")
          and fr.evaluate("document.querySelector('#bt-row-42 .btt').textContent") == RAW[42], t45["ws"])
    check("no sideways scroll with a 140-character word in it (1280 px)", overflow(fr)["scroll"] <= 0 and not overflow(fr)["bad"], overflow(fr))
    bg = fr.evaluate("(() => { const d = document.querySelector('#bt-row-41 .btbg'); return {open: d.open, text: d.innerText}; })()")
    check("背景 is collapsed at first", bg["open"] is False)
    fr.click("#bt-row-41 .btbg summary")
    bg = fr.evaluate("document.querySelector('#bt-row-41 .btbg').innerText")
    check("…it opens to the full next step and the latest notes, newest first, with who wrote them",
          "週四是客戶的窗口；週五要看資料庫升級有沒有帶上。" in bg and bg.index("客戶說週四下午比較方便") < bg.index("備份已經做完") and "示範工程師" in bg, bg)
    check("a row with no next-step beyond the stored one and no notes still has 背景 (its next step)", fr.evaluate("!!document.querySelector('#bt-row-44 .btbg')"))
    shot(page, "table-1280", shoot)

    print(f"[{engine}] related questions, shown by the program")
    chips = fr.evaluate("[...document.querySelectorAll('#bt-row-41 .btchip')].map(c => c.textContent.trim())")
    check("row 41: 相關 chips for the parent (上層), what it waits for (要先做) and a related note, by number", chips == ["相關 #42", "相關 #50（上層）", "相關 #51（要先做）"], chips)
    tip = fr.evaluate("document.querySelector('#bt-row-41 .btchip[data-id=\"42\"]').title")
    check("…the note's reason is on the chip (hover)", "同一個上線窗口，資料庫沒升級就不能週四上" in tip and tip.startswith("#42 "), tip)
    check("…the other way too: row 42 has the chip back (相關 #41, same reason)",
          fr.evaluate("[...document.querySelectorAll('#bt-row-42 .btchip')].map(c => c.textContent.trim())") == ["相關 #41"] and "同一個上線窗口" in fr.evaluate("document.querySelector('#bt-row-42 .btchip').title"))
    check("…and waited-for from the other side is not drawn for a task that is not a question's row (row 44, 45 have none)", fr.evaluate("document.querySelectorAll('#bt-row-44 .btchip, #bt-row-45 .btchip').length") == 0)
    fr.click('#bt-row-41 .btchip[data-id="42"]')
    page.wait_for_timeout(500)
    hl = fr.evaluate("""() => { const r = document.getElementById('bt-row-42'), b = document.getElementById('vBody').getBoundingClientRect(), q = r.getBoundingClientRect();
        return {hl: r.classList.contains('hl'), inView: q.top >= b.top - 2 && q.bottom <= b.bottom + 2, focus: document.activeElement === r.querySelector('textarea')}; }""")
    check("a chip to another question highlights that row, brings it into view and puts the cursor in its box", hl["hl"] and hl["inView"] and hl["focus"], hl)
    fr.click('#bt-row-41 .btchip[data-id="50"]')
    fr.wait_for_selector("#vOver .wcard", timeout=4000)
    check("a chip to a task that is not a question opens its card", "#50" in fr.evaluate("document.querySelector('#vOver .wcard').innerText"))
    fr.evaluate("__office.closeDetail ? __office.closeDetail() : document.querySelector('#vOver [data-act=dclose]').click()")
    page.wait_for_timeout(200)
    page.close()

    print(f"[{engine}] quick picks")
    page = new_page(browser, errors, prefs={"boardView": "table"})
    fr = open_board(page, table=True)
    pk = lambda i: fr.evaluate("(i) => [...document.querySelectorAll(`#bt-row-${i} .btpick:not(.btskip1)`)].map(b => b.textContent.trim())", i)   # 不用管 (every row): tests_board_skip_ui.py
    check("①② in one line: two buttons", pk(41) == ["① 週四", "② 週五"], pk(41))
    check("(1) (2) on lines: two buttons", pk(42) == ["1 帶上", "2 先不要"], pk(42))
    check("A. B.: two buttons", pk(43) == ["A 正式版", "B 輕鬆版"], pk(43))
    check("plain text has none (and neither the long question): only the 不用管 every question has", pk(44) == [] and pk(45) == [] and fr.evaluate("[...document.querySelectorAll('#bt-row-44 .btpick')].map(b => b.textContent.trim()).join()") == "不用管"
          and pk(41) != [], (pk(44), pk(45)))
    fr.click('#bt-row-41 .btpick >> nth=0')
    check("a pick puts the option into the box", val(fr, 41) == "① 週四", val(fr, 41))
    fr.click('#bt-row-41 .btpick >> nth=1')
    check("…another pick replaces it", val(fr, 41) == "② 週五", val(fr, 41))
    fr.fill("#bt-row-43 textarea", "先看過再決定")
    fr.click('#bt-row-43 .btpick >> nth=1')
    check("…after the person typed their own words, a pick is added on a new line (the person can still edit)", val(fr, 43) == "先看過再決定\nB. 輕鬆版", val(fr, 43))
    check("a pick counts as filled (已填)", fr.inner_text(".btcount") == "已填 2／5", fr.inner_text(".btcount"))
    page.close()

    print(f"[{engine}] sending")
    page = new_page(browser, errors, prefs={"boardView": "table"})
    fr = open_board(page, table=True)
    check("nothing filled: 已填 0／5, and the send button is off", fr.inner_text(".btcount") == "已填 0／5" and fr.evaluate("document.querySelector('[data-act=btsend]').disabled"))
    fr.press("#bt-row-41 textarea", "Shift+Enter")
    page.wait_for_timeout(300)
    check("Shift+Enter with nothing filled sends nothing (no call), and says so", answer_calls(page) == [] and "先填好至少一題" in fr.inner_text("#toast"), answer_calls(page))
    fr.click("#bt-row-41 textarea")
    page.keyboard.type("週四")
    page.keyboard.press("Enter")
    page.keyboard.type("下午")
    check("plain Enter is a new line, not a send", val(fr, 41) == "週四\n下午" and answer_calls(page) == [], (val(fr, 41), answer_calls(page)))
    page.keyboard.press("Tab")
    check("Tab moves to the next box (past the quick picks and chips)", fr.evaluate("document.activeElement && document.activeElement.closest('.btr') && +document.activeElement.closest('.btr').dataset.id") == 43,
          fr.evaluate("document.activeElement.outerHTML.slice(0, 80)"))
    page.keyboard.type("A")
    fr.press("#bt-row-45 textarea", "Tab")
    check("…and on from the last box: Tab leaves it (to the footer's buttons; WebKit skips buttons, so out of the table)", fr.evaluate("!document.activeElement.classList.contains('btbox') || +document.activeElement.closest('.btr').dataset.id !== 45"),
          fr.evaluate("document.activeElement.outerHTML.slice(0, 100)"))
    fr.fill("#bt-row-43 textarea", "A. 正式版")
    check("已填 2／5, 送出 2 題", fr.inner_text(".btcount") == "已填 2／5" and fr.inner_text("[data-act=btsend]") == "送出 2 題", (fr.inner_text(".btcount"), fr.inner_text("[data-act=btsend]")))
    fr.fill("#bt-row-43 textarea", "")
    check("a box emptied again no longer counts: 已填 1／5 and the button reads 送出 1 題", fr.inner_text(".btcount") == "已填 1／5" and fr.inner_text("[data-act=btsend]") == "送出 1 題",
          (fr.inner_text(".btcount"), fr.inner_text("[data-act=btsend]")))
    fr.fill("#bt-row-43 textarea", "A. 正式版")
    fr.focus("#bt-row-43 textarea")
    page.keyboard.press("Escape")
    check("Esc in a box leaves the box and keeps the board (the next Esc closes it)", fr.evaluate("document.activeElement.tagName") != "TEXTAREA" and fr.evaluate("!document.getElementById('wall').hidden"),
          fr.evaluate("document.activeElement.tagName"))
    page.wait_for_timeout(500)
    check("the unsent answers are drafts in the same store (boardDrafts), saved as they are typed", prefs(page).get("boardDrafts") == {"41": "週四\n下午", "43": "A. 正式版"}, prefs(page).get("boardDrafts"))
    shot(page, "filled", shoot)
    # IME: never send while composing
    fr.evaluate("""() => { const ta = document.querySelector('#bt-row-41 textarea'); ta.focus();
        ta.dispatchEvent(new CompositionEvent('compositionstart', {bubbles: true}));
        ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', shiftKey: true, isComposing: true, keyCode: 229, bubbles: true, cancelable: true})); }""")
    page.wait_for_timeout(200)
    check("Shift+Enter during an IME composition does not send", answer_calls(page) == [], answer_calls(page))
    fr.evaluate("""() => { const ta = document.querySelector('#bt-row-41 textarea');
        ta.dispatchEvent(new CompositionEvent('compositionend', {bubbles: true}));
        ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', shiftKey: true, keyCode: 229, bubbles: true, cancelable: true})); }""")
    page.wait_for_timeout(200)
    check("…nor the Enter that confirms the composition (keyCode 229, right after it ends)", answer_calls(page) == [], answer_calls(page))
    page.evaluate("window.__delay = 500; window.__hold = true")      # held until the sending state was looked at: 500 ms can pass before that on a busy computer
    fr.click("#bt-row-41 textarea")
    page.wait_for_timeout(120)
    page.keyboard.press("Shift+Enter")
    page.keyboard.press("Shift+Enter")
    page.wait_for_timeout(150)
    mid = fr.evaluate("({res: document.querySelector('.btres').textContent, ro: document.querySelector('#bt-row-41 textarea').readOnly, dis: document.querySelector('[data-act=btsend]').disabled})")
    page.evaluate("window.__hold = false")
    check("while sending: 送出中…, the boxes are read only, the button is off, and a second Shift+Enter is ignored (one call)",
          mid["res"] == "送出中…" and mid["ro"] and mid["dis"] and len(answer_calls(page)) == 1, (mid, answer_calls(page)))
    page.wait_for_function("window.__sent.length >= 2", timeout=6000)
    page.wait_for_timeout(300)
    calls = answer_calls(page)
    check("ONE call with exactly the two filled answers (not the three empty ones), in table order",
          len(calls) == 1 and [(c["id"], c["text"]) for c in calls[0]] == [(41, "週四\n下午"), (43, "A. 正式版")], calls)
    lines = sent(page)
    check("each answer went to its asker's tab, in the board's own wording (the engineer: s701)",
          len(lines) == 2 and all(l[0] == "s701" for l in lines) and lines[0][1].startswith("（看板）#41「示範：上線時間 ① 週四 ② 週五」我的回覆：週四") and "#43" in lines[1][1], lines)
    check("…told by the backend in the same call as the answers (the page passed the tab and the line), not by the page after it",
          page.evaluate("window.__toldByBackend") == 2 and all((c.get("tell") or {}).get("sid") == "s701" for c in calls[0]), calls)
    res = fr.inner_text(".btres")
    check("the result line: sent 2, and the summary to the primary bot", "已送出 2 題" in res and "已把這一輪的摘要交給 示範秘書長" in res, res)
    fr.wait_for_function("document.querySelectorAll('.btr').length === 3", timeout=15000)
    check("the two sent rows are gone after the refresh; the others stay", ids(fr) == [42, 44, 45], ids(fr))
    page.wait_for_timeout(600)
    check("their drafts are cleared (nothing left in the store)", not prefs(page).get("boardDrafts"), prefs(page).get("boardDrafts"))
    check("the footer counts the rest: 已填 0／3", fr.inner_text(".btcount") == "已填 0／3")
    shot(page, "sent", shoot)
    page.close()

    print(f"[{engine}] a failure on one row, an asker that cannot be told, no primary bot")
    page = new_page(browser, errors, prefs={"boardView": "table"}, primary=False)
    page.evaluate("window.__fail = {43: '#43 已經結束了。'}; window.__noPrimary = true")
    fr = open_board(page, table=True)
    for i, t in ((41, "週四"), (42, "(1) 帶上"), (43, "B. 輕鬆版")):
        fr.fill(f"#bt-row-{i} textarea", t)
    fr.press("#bt-row-42 textarea", "Control+Enter")
    page.wait_for_function("window.__answerCalls.length === 1", timeout=5000)
    page.wait_for_timeout(900)
    check("Ctrl+Enter sends too (the same one call, three answers)", [c["id"] for c in answer_calls(page)[0]] == [41, 42, 43])
    res = fr.inner_text(".btres")
    check("the result says 2 went through and 1 did not, and where to look", "已送出 2 題" in res and "1 題沒成功（原因在各題下面）" in res, res)
    check("…the failed row keeps its text and shows the reason under its box; the sent ones are not drawn as failed",
          val(fr, 43) == "B. 輕鬆版" and "#43 已經結束了。" in fr.inner_text("#bt-row-43 .btmsg") and fr.evaluate("document.querySelector('#bt-row-43 .btmsg').classList.contains('bad')"), fr.inner_text("#bt-row-43 .btmsg"))
    check("…and its draft is still saved (a failure never loses what was typed)", (prefs(page).get("boardDrafts") or {}).get("43") == "B. 輕鬆版", prefs(page).get("boardDrafts"))
    check("the summary's own outcome shows: no primary bot, so none was sent (the answers still count)", "還沒有主要 bot，所以沒有送摘要" in res, res)
    check("an asker with no open tab (the researcher, #42) is named in the result, not skipped silently", "沒能告訴 示範研究員" in res, res)
    check("…and the engineer (#41) was told", [l for l in sent(page) if l[0] == "s701" and "#41" in l[1]] != [], sent(page))
    shot(page, "failed", shoot)
    check("typing in the failed row clears its message", (fr.fill("#bt-row-43 textarea", "B. 輕鬆版 就這樣") or True) and fr.inner_text("#bt-row-43 .btmsg") == "")
    page.close()

    print(f"[{engine}] drafts")
    page = new_page(browser, errors, prefs={"boardView": "table"})
    fr = open_board(page, table=True)
    fr.fill("#bt-row-44 textarea", "寄給兩位主管")
    fr.fill("#bt-row-45 textarea", "之後再說")
    page.wait_for_timeout(600)
    fr.evaluate("__office.closeView()")
    fr.evaluate("__office.openView('board')")
    fr.wait_for_selector(".bttable", timeout=5000)
    page.wait_for_timeout(300)
    check("a draft survives closing the board and opening it again", val(fr, 44) == "寄給兩位主管" and val(fr, 45) == "之後再說", (val(fr, 44), val(fr, 45)))
    fr.click('#vHeadX [data-act="bmode"][data-mode="notes"]')
    fr.wait_for_selector(".wb-lanes", timeout=5000)
    fr.click('#vHeadX [data-act="bmode"][data-mode="table"]')
    fr.wait_for_selector(".bttable", timeout=5000)
    check("…and switching to the sticky notes and back", val(fr, 44) == "寄給兩位主管" and fr.inner_text(".btcount") == "已填 2／5", fr.inner_text(".btcount"))
    fr = open_board(page, table=True)
    check("…and closing the whole office and opening it again", val(fr, 44) == "寄給兩位主管")
    saved = prefs(page)
    page.close()
    page = new_page(browser, errors, prefs=saved)
    fr = open_board(page, table=True)
    check("…and a restart of the app (the same office.json)", val(fr, 44) == "寄給兩位主管" and val(fr, 45) == "之後再說", (val(fr, 44), val(fr, 45)))
    page.evaluate("(t) => { window.__tasks = t; }", {"success": True, "decisions": [d for d in DEC if d["id"] != 44], "stuck": [], "open": [d for d in DEC if d["id"] != 44] + WORK})
    page.wait_for_function("window.__prefs.boardDrafts && !('44' in window.__prefs.boardDrafts)", timeout=20000)
    check("a draft of a question that is no longer open is dropped (#44 answered elsewhere); the other stays",
          ids(fr) == [41, 43, 42, 45] and prefs(page)["boardDrafts"] == {"45": "之後再說"}, (ids(fr), prefs(page).get("boardDrafts")))
    page.close()

    print(f"[{engine}] the main bot is asked to find the related questions")
    page = new_page(browser, errors, prefs={"boardView": "table"})
    fr = open_board(page, table=True)
    b = fr.evaluate("(() => { const x = document.querySelector('[data-act=btrel]'); return {t: x.textContent.trim(), dis: x.disabled, title: x.title}; })()")
    check("the button is on, with the main bot's name in its title", b["t"] == "請主要 bot 標出相關題目" and not b["dis"] and "示範秘書長" in b["title"], b)
    fr.click("[data-act=btrel]")
    page.wait_for_function("window.__relCalls.length === 1", timeout=5000)
    page.wait_for_timeout(500)
    off = fr.evaluate("(() => { const x = document.querySelector('[data-act=btrel]'); return {dis: x.disabled, why: document.querySelector('.btoff').textContent}; })()")
    check("one request goes out; the button then says why it is off (asked at HH:MM, not again for 30 minutes), in words on the page, not a grey button",
          len(page.evaluate("window.__relCalls")) == 1 and off["dis"] and "已請 示範秘書長 標出相關題目" in off["why"], off)
    shot(page, "related-asked", shoot)
    page.close()
    page = new_page(browser, errors, prefs={"boardView": "table"})
    page.evaluate("window.__relLast = {at: Date.now() / 1000 - 600, to: '示範秘書長', count: 5}")
    fr = open_board(page, table=True)
    off = fr.evaluate("(() => { const x = document.querySelector('[data-act=btrel]'); return {dis: x.disabled, why: document.querySelector('.btoff').textContent}; })()")
    check("asked 10 minutes ago (the backend's cooldown, read with the rows): off, with the time and 30 minutes in words", off["dis"] and "已請 示範秘書長 標過了，30 分鐘內不用再請" in off["why"], off)
    page.close()
    page = new_page(browser, errors, prefs={"boardView": "table"}, primary=False)
    fr = open_board(page, table=True)
    off = fr.evaluate("(() => { const x = document.querySelector('[data-act=btrel]'); return {dis: x.disabled, why: document.querySelector('.btoff').textContent, n: document.querySelectorAll('.btr').length}; })()")
    check("no primary bot: off, and the page says 還沒有主要 bot (with the questions there to compare)", off["dis"] and off["why"] == "還沒有主要 bot。" and off["n"] == 5, off)
    page.close()
    one = {"success": True, "decisions": DEC[:1], "stuck": [], "open": DEC[:1] + WORK}
    page = new_page(browser, errors, prefs={"boardView": "table"}, tasks=one)
    fr = H.open_office(page)
    fr.evaluate("__office.openView('board')")
    fr.wait_for_selector(".bttable", timeout=5000)
    page.wait_for_timeout(500)
    off = fr.evaluate("(() => { const x = document.querySelector('[data-act=btrel]'); return {dis: x.disabled, why: document.querySelector('.btoff').textContent}; })()")
    check("only one question: off, and it says two are needed", off["dis"] and "兩題以上" in off["why"], off)
    page.close()
    page = new_page(browser, errors, prefs={"boardView": "table"})
    page.evaluate("window.__relReply = {success: false, code: 'send_failed', message: '送不進 示範秘書長 的分頁：tab gone'}")
    fr = open_board(page, table=True)
    fr.click("[data-act=btrel]")
    page.wait_for_function("window.__relCalls.length === 1", timeout=5000)
    page.wait_for_timeout(500)
    st = fr.evaluate("(() => ({dis: document.querySelector('[data-act=btrel]').disabled, why: document.querySelector('.btoff').textContent}))()")
    check("a refusal is shown in the backend's words and the button stays usable", "tab gone" in st["why"] and not st["dis"], st)
    page.close()

    print(f"[{engine}] the answers of the main bot come back as chips")
    page = new_page(browser, errors, prefs={"boardView": "table"})
    fr = open_board(page, table=True)
    check("before: row 44 has no chips", fr.evaluate("document.querySelectorAll('#bt-row-44 .btchip').length") == 0)
    td = json.loads(page.evaluate("JSON.stringify(window.__tdata)"))
    td["44"]["related"] = [{"id": 45, "why": "同一份摘要的收件人"}]
    page.evaluate("(d) => { window.__tdata = d; window.__tasks.decisions.find(t => t.id === 44).updated_at += 5; window.__tasks.open.find(t => t.id === 44).updated_at += 5; }", td)
    page.wait_for_function("document.querySelector('#sfo-overlay iframe').contentDocument.querySelectorAll('#bt-row-44 .btchip').length === 1", timeout=25000)
    check("a 「相關 #」 note written later shows up as a chip, both ways (44 → 45 and 45 → 44), without the person doing anything",
          fr.evaluate("[...document.querySelectorAll('#bt-row-44 .btchip, #bt-row-45 .btchip')].map(c => c.closest('.btr').dataset.id + c.textContent.trim())") == ["44相關 #45", "45相關 #44"])
    why = fr.evaluate("[...document.querySelectorAll('#bt-row-44 .btwhy')].map(p => p.textContent.trim())")
    check("…and its reason is on the page under the chips, not only in a hover tip (touch screens have none)", why == ["#45 同一份摘要的收件人"], why)
    page.close()

    print(f"[{engine}] a request whose wake failed does not lock the button")
    page = new_page(browser, errors, prefs={"boardView": "table"})
    page.evaluate("window.__relLast = {at: Date.now() / 1000 - 60, to: '示範秘書長', count: 5}")
    fr = open_board(page, table=True)
    check("asked a minute ago: off", fr.evaluate("document.querySelector('[data-act=btrel]').disabled"))
    fr.evaluate("window.__sfRelPollMs = 1500")
    page.evaluate("() => { window.__relLast = null; }")                    # the wake failed: no task changes at all
    page.wait_for_function("!document.querySelector('#sfo-overlay iframe').contentDocument.querySelector('[data-act=btrel]').disabled", timeout=25000)
    check("…with no task changing at all, the table asks again while the button is off and frees it (not after half an hour)",
          not fr.evaluate("document.querySelector('[data-act=btrel]').disabled"))
    page.evaluate("window.__relLast = {at: Date.now() / 1000 - 60, to: '示範秘書長', count: 5}")
    page.close()
    page = new_page(browser, errors, prefs={"boardView": "table"})
    page.evaluate("window.__relLast = {at: Date.now() / 1000 - 60, to: '示範秘書長', count: 5}")
    fr = open_board(page, table=True)
    page.evaluate("() => { window.__relLast = null; window.__tasks.decisions.find(t => t.id === 44).updated_at += 5; window.__tasks.open.find(t => t.id === 44).updated_at += 5; }")
    page.wait_for_function("!document.querySelector('#sfo-overlay iframe').contentDocument.querySelector('[data-act=btrel]').disabled", timeout=25000)
    check("the backend then says no request is out (its wake failed): the button is free again in the same board, without reopening it",
          not fr.evaluate("document.querySelector('[data-act=btrel]').disabled"))
    page.close()

    print(f"[{engine}] a picture pasted into an answer box becomes its path")
    page = new_page(browser, errors, prefs={"boardView": "table"})
    fr = open_board(page, table=True)
    fr.click("#bt-row-42 textarea")
    fr.evaluate("document.querySelector('#bt-row-42 textarea').value = '看這張'")
    made = fr.evaluate("""() => { try { const dt = new DataTransfer();
        dt.items.add(new File([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])], 'shot.png', {type: 'image/png'}));
        const ta = document.querySelector('#bt-row-42 textarea'); ta.setSelectionRange(3, 3);
        return ta.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true})) === false; } catch (e) { return 'no:' + e; } }""")
    if made is True:
        fr.wait_for_function("document.querySelector('#bt-row-42 textarea').value.includes('board-images')", timeout=5000)
        v = fr.evaluate("document.querySelector('#bt-row-42 textarea').value")
        check("the picture is kept as a file and its path typed in after the words (no image in the box)", v == "看這張 /demo/state/board-images/board_1.png", v)
        page.wait_for_timeout(400)
        check("…and it is the row's draft (filled count and store)", fr.inner_text(".btcount").startswith("已填 1") and "board-images" in json.dumps(prefs(page).get("boardDrafts") or {}, ensure_ascii=False),
              (fr.inner_text(".btcount"), prefs(page).get("boardDrafts")))
        fr.evaluate("""() => { const dt = new DataTransfer(); dt.setData('text/plain', '純文字');
            document.querySelector('#bt-row-44 textarea').dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true})); }""")
        page.wait_for_timeout(200)
        check("text pastes as text (no save call)", page.evaluate("window.__saved || 0") == 1)
        prevented = fr.evaluate("""() => { const dt = new DataTransfer(); dt.setData('text/plain', 'A1 表格的一格');
            dt.items.add(new File([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])], 'cell.png', {type: 'image/png'}));
            const ev = new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true});
            document.querySelector('#bt-row-44 textarea').dispatchEvent(ev); return ev.defaultPrevented; }""")
        page.wait_for_timeout(300)
        check("a copy from a sheet or a note (words and a picture of them) pastes as words, no picture saved",
              prevented is False and page.evaluate("window.__saved || 0") == 1, (prevented, page.evaluate("window.__saved || 0")))
    else:
        print(f"  (this engine cannot build a paste event with a file: {made}; skipped)")
    page.close()

    print(f"[{engine}] widths")
    for width in (800, 560):
        page = new_page(browser, errors, width=width, height=760, prefs={"boardView": "table"})
        fr = open_board(page, table=True)
        o = overflow(fr)
        check(f"{width} px: no sideways scroll, nothing wider than the board, the long question included", o["scroll"] <= 0 and not o["bad"], o)
        check(f"{width} px: every row has its question, its box and the footer's send button inside the board",
              fr.evaluate("document.querySelectorAll('.btr').length") == 5 and fr.evaluate("(() => { const w = document.getElementById('wBox').getBoundingClientRect(), b = document.querySelector('[data-act=btsend]').getBoundingClientRect(); return b.right <= w.right && b.left >= w.left; })()"))
        shot(page, f"table-{width}", shoot)
        page.close()

    print(f"[{engine}] English")
    page = new_page(browser, errors, locale="en-US", prefs={"boardView": "table"})
    fr = open_board(page, table=True)
    en = fr.evaluate("""() => ({sw: [...document.querySelectorAll('#vHeadX [data-act=bmode]')].map(b => b.textContent.trim()), count: document.querySelector('.btcount').textContent,
        send: document.querySelector('[data-act=btsend]').textContent, rel: document.querySelector('[data-act=btrel]').textContent.trim(), ph: document.querySelector('.btbox').placeholder,
        wait: document.querySelector('#bt-row-41 .btwait').textContent, chips: [...document.querySelectorAll('#bt-row-41 .btchip')].map(c => c.textContent.trim()),
        from: document.querySelector('.btg .by').textContent, bg: document.querySelector('#bt-row-41 .btbg summary').textContent.trim()})""")
    check("English: the switch, the count, the buttons, the placeholder, the wait, the chips and the group header",
          en["sw"] == ["Sticky notes", "Table"] and en["count"] == "Filled 0 / 5" and en["send"] == "Send 0 answers" and en["rel"] == "Ask the main bot to mark related questions"
          and en["ph"] == "Your decision or answer" and en["wait"] == "waiting 6 h" and en["chips"] == ["Related #42", "Related #50 (parent)", "Related #51 (do first)"] and en["from"] == "From" and en["bg"] == "Background", en)
    shot(page, "table-en", shoot)
    page.close()

    print(f"[{engine}] the board on its own (the sidebar's 看板 button)")
    page = new_page(browser, errors, prefs={"boardView": "table"})
    fr = board_alone(page)
    fr.wait_for_selector(".bttable", timeout=8000)
    fr.wait_for_function(DATA_IN, timeout=8000)
    check("the board alone shows the table too (board only: no floor)", fr.evaluate("document.documentElement.classList.contains('bo')") and ids(fr) == [41, 43, 42, 44, 45], ids(fr))
    fr.fill("#bt-row-44 textarea", "從看板單獨打的")
    page.evaluate("SFOffice.close()")
    page.wait_for_timeout(300)
    fr = board_alone(page)
    fr.wait_for_selector(".bttable", timeout=8000)
    fr.wait_for_selector("#bt-row-44 textarea", timeout=5000)
    check("…and a draft typed there survives closing it (the iframe is gone, the draft is not)", val(fr, 44) == "從看板單獨打的", val(fr, 44))
    page.evaluate("SFOffice.close()")
    page.close()
    check(f"[{engine}] no page error or console error", not errors, errors[:5])


def snapshot(browser):
    """The page's own demo data as a snapshot (made-up names), the way the app would hand it over."""
    page = browser.new_page(viewport={"width": 932, "height": 430})
    page.goto(BASE + "/office.html")
    page.wait_for_function("window.__office", timeout=15000)
    page.wait_for_timeout(800)
    snap = page.evaluate("__office.db()")
    page.close()
    snap["objects"] = A.OBJECTS
    return snap


def run_read_only(browser, engine):
    """The phone app (window.SFOfficeApp) and a paired computer's board: sticky notes only, nothing to answer in."""
    print(f"[{engine}] the phone app and a paired computer's board stay read only")
    snap = snapshot(browser)

    def open_page(app):
        ctx = browser.new_context(viewport={"width": 1100, "height": 760}, locale="zh-TW")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
        page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
        page.add_init_script(A.STUB % (json.dumps(snap, ensure_ascii=False), json.dumps({"prefs": {"boardView": "table"}} if app else {}), "true" if app else "false"))
        return ctx, page, errors

    # the desktop's page with a host that can answer: the control (the switch is there, and a peer's board has none)
    ctx, page, errors = open_page(False)
    page.add_init_script("""(() => { const b = window.SFOfficeHost.board; b.answerAll = async () => ({success: true}); b.tableData = async () => ({success: true, tasks: {}});
        const g = window.SFOfficeHost.get; window.SFOfficeHost.get = k => (k === 'boardView' ? 'table' : g(k)); })();""")
    page.goto(BASE + "/office.html")
    page.wait_for_function("window.Office && window.__office", timeout=15000)
    page.evaluate("(s) => Office.update(s)", snap)
    page.wait_for_function("Object.keys(__office.assignments()).length >= 8", timeout=10000)
    page.evaluate("__office.openView('board')")
    page.wait_for_selector("#vBody .wb", timeout=5000)
    page.wait_for_timeout(400)
    check("control: on the desktop's page a host that can answer gets the switch, and a saved 'table' shows the table",
          page.evaluate("!!document.querySelector('#vHeadX [data-act=bmode]') && !!document.querySelector('.bttable') && document.querySelectorAll('#vBody textarea').length > 0"))
    peer = page.evaluate("(() => { const p = [...__office.db().peers].find(x => x.board && x.boardState === 'ok'); return p ? p.id : null; })()")
    if peer:
        page.evaluate("(p) => __office.openView('board:' + p)", peer)
        page.wait_for_timeout(500)
        check("a paired computer's board with a saved 'table': sticky notes, no switch, no box to answer in",
              page.evaluate("!!document.querySelector('#vBody .wb-lanes') && !document.querySelector('#vHeadX [data-act=bmode]') && !document.querySelector('.bttable') && document.querySelectorAll('#vBody textarea').length === 0"))
    else:
        check("the stand-in has a paired computer's board to look at", False, "no peer with a board in the demo data")
    check("no page error (desktop control)", not errors, errors[:5])
    ctx.close()
    ctx, page, errors = open_page(True)
    page.goto(BASE + "/office.html")
    page.wait_for_function("window.Office && window.__office", timeout=15000)
    page.evaluate("(s) => Office.update(s)", snap)
    page.wait_for_function("Object.keys(__office.assignments()).length >= 8", timeout=10000)
    page.evaluate("__office.openView('board')")
    page.wait_for_selector("#vBody .wb", timeout=5000)
    page.wait_for_timeout(400)
    check("the phone app (SFOfficeApp), even with 'table' saved: sticky notes, no switch, no box, and the table's code is not even loaded",
          page.evaluate("!!document.querySelector('#vBody .wb-lanes') && !document.querySelector('#vHeadX [data-act=bmode]') && !document.querySelector('.bttable') && document.querySelectorAll('#vBody textarea').length === 0 && typeof window.SFBoardTable === 'undefined'"))
    check("no page error (phone app)", not errors, errors[:5])
    ctx.close()


H.SHOTS.mkdir(exist_ok=True)
srv = H.serve()
BASE = f"http://127.0.0.1:{srv.server_port}"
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
                run_read_only(browser, engine)
            finally:
                browser.close()
    finally:
        srv.shutdown()

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
