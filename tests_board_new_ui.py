#!/usr/bin/env python3
"""The board's 「＋ 開卡」 form (web/board_new.js, web/board_new.css, wired in web/office.html and web/office.js), in the real page with a
stand-in Python side. Asked for: the person opens cards on the board themselves, quickly: only the title is required.
  - a 「＋ 開卡」 button in the header of both views (sticky notes and table), this computer's board only: not on a paired computer's board, not in
    the phone app (its code is not even loaded there), not on a host that cannot create
  - the form: title (required; empty is refused in words and nothing is sent), 「細節」 opens a box and a picture pasted there becomes its path,
    交給誰 (first choice 「主要 bot 分派」, then the bots), Token 預算 (1 / 3 / 5 / 10 / 自訂, the account's use and reset date next to it, following
    the bot; 「讀不到額度」 when unreadable), 預期交件 (quick picks and a custom time), 急不急 (three, deselectable), 怎樣算做完
  - only a title: one call with everything else empty; all six: every field in the call; Esc closes only the form; Shift+Enter sends, a plain Enter
    in the title sends, Enter during an IME composition does not; a refusal is shown and the typed text is kept; a double click sends once
  - the new card shows on the board with 「你開的」, in the lane its urgency asks for; its budget (red once over), due, done-when and detail are on the
    sticky note, in the popup and in the table row; a card a bot made has none of it
  - zh and en; no sideways scroll at 800 and 560 px; no page error
Demo data only (made-up names). Headless Chromium and WebKit. Screenshots (Chromium): qa-shots/board-selfcard-*.png. Run: .venv/bin/python tests_board_new_ui.py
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
exec(compile(_src[:_src.index("\ndef run_read_only(")], T.__file__, "exec"), T.__dict__)   # its stand-in Python side and helpers (and the phone app's), not its runs
H, A = T.H, T.A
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


# ── the data: two questions, a bot's tasks, and two cards the person opened earlier (one over its budget) ───────────────
def mine(tid, title, **kw):
    t = H.task(tid, title, kw.pop("status", "doing"), kw.pop("owner", "eng"), "user", "", kw.pop("next_step", ""), kw.pop("due", None), kw.pop("ago", 1200))
    t.update(origin="board", own=True, urgency=None, budget_pct=None, budget_used=None, budget_over=False, done_when=None, has_detail=False)
    t.update(kw)
    return t


DEC = T.DEC[:2]
BOT = [H.task(50, "示範：機器人自己記的任務", "doing", "eng", "chief", "", "往下做", None, 900),
       H.task(51, "示範：等一下的整理", "todo", "res", "chief", "", "", None, 20000)]
OVER = mine(70, "示範：改版首頁", urgency="urgent", budget_pct=5, budget_used=6, budget_over=True, done_when="要截圖", has_detail=True, due=NOW + 3 * 86400)
CALM = mine(71, "示範：整理素材", status="todo", urgency="low", budget_pct=3, has_detail=False, done_when="先給我看")
TASKS = {"success": True, "decisions": DEC, "stuck": [], "open": DEC + BOT + [OVER, CALM]}
DETAIL70 = "首頁的主視覺換成新版。\n參考這張圖：/demo/state/board-images/board_0.png\n\n不要動導覽列。"
USAGE = {"chief": {"cli": "Claude Code", "account": "demo@example.com", "pct": 41, "reset_epoch": int(NOW + 5 * 86400)},
         "eng": {"cli": "Claude Code", "account": "demo@example.com", "pct": 41, "reset_epoch": int(NOW + 5 * 86400)},
         "res": {"cli": "Codex", "account": "codex-demo@example.com", "pct": 12, "reset_epoch": int(NOW + 2 * 86400)}}      # no entry: unreadable


def tdata():
    out = T.__dict__["_tdata0"]()
    for t in (OVER, CALM, *BOT):
        out[str(t["id"])] = {"id": t["id"], "title": t["title"], "next_step": t["next_step"], "status": t["status"], "created_at": NOW - 90000, "updated_at": t["updated_at"],
                             "parent_id": None, "children": [], "depends_on": [], "notes": [], "related": [], "own": bool(t.get("own")), "detail": "", "done_when": t.get("done_when") or "",
                             "budget_pct": t.get("budget_pct"), "budget_used": t.get("budget_used"), "budget_over": bool(t.get("budget_over")), "urgency": t.get("urgency") or "", "due_at": t.get("due_at")}
    out["70"]["detail"] = DETAIL70
    return out


T.__dict__["_tdata0"] = T.tdata
T.tdata = tdata

STUB_NEW = """
      case 'task_card_form': return R({success: true, primary: 'chief', bots: [
        {role: 'chief', label: '示範秘書長', primary: true, awake: true}, {role: 'eng', label: '示範工程師', primary: false, awake: true}, {role: 'res', label: '示範研究員', primary: false, awake: false}]});
      case 'task_card_usage': { const role = args[0] || 'chief'; window.__usageCalls.push(role);
        return (async () => { if (window.__usageDelay) await new Promise(r => setTimeout(r, window.__usageDelay));
          const u = window.__usage[role]; return JSON.stringify(u && !(window.__usageOff || []).includes(role) ? Object.assign({success: true, role}, u) : {success: false, role, error: 'no_data'}); })(); }
      case 'task_user_create': { const f = JSON.parse(args[0]); window.__createCalls.push(f);
        return (async () => { if (window.__createDelay) await new Promise(r => setTimeout(r, window.__createDelay));
          if (window.__createFail) return JSON.stringify({success: false, code: 'owner', message: window.__createFail});
          const id = window.__nextId++, now = Date.now() / 1000, owner = f.owner || 'chief';
          let due = null; if (f.due) { const d = new Date(f.due.includes(' ') ? f.due.replace(' ', 'T') : f.due + 'T23:59'); due = d.getTime() / 1000; }
          const t = {id, title: f.title, kind: 'work', status: 'todo', owner, requester: 'user', waiting_on: '', next_step: f.owner ? '' : '分派給合適的 bot', due_at: due, created_at: now, updated_at: now,
                     origin: 'board', own: true, urgency: f.urgency || null, budget_pct: f.budget_pct, done_when: f.done_when || null, has_detail: !!f.detail, budget_used: null, budget_over: false};
          window.__tasks.open.push(t);
          window.__tdata[id] = {id, title: f.title, next_step: t.next_step, status: 'todo', created_at: now, updated_at: now, parent_id: null, children: [], depends_on: [], notes: [], related: [],
                                own: true, detail: f.detail, done_when: f.done_when || '', budget_pct: f.budget_pct, budget_used: null, budget_over: false, urgency: f.urgency || '', due_at: due};
          window.__details[id] = f.detail || '';
          return JSON.stringify({success: true, task: t, to: owner, awake: true, assign: !f.owner, message: 'ok'}); })(); }
"""


def stub(prefs=None):
    s = T.__dict__["_stub0"](prefs)
    old = "      case 'task_detail': return R({success: true, task: {id: +args[0], title: 'x', events: window.__events}});\n"
    assert s.count(old) == 1
    s = s.replace(old, "      case 'task_detail': return R({success: true, task: {id: +args[0], title: 'x', events: window.__events, detail: window.__details[+args[0]] || ''}});\n")
    assert s.count("      case 'office_prefs': return") == 1
    s = s.replace("      case 'office_prefs': return", STUB_NEW + "      case 'office_prefs': return")
    return s + ("\nif (window.top === window) { window.__usageCalls = []; window.__createCalls = []; window.__nextId = 100; window.__usage = %s; window.__details = {70: %s}; }\n"
                % (json.dumps(USAGE), json.dumps(DETAIL70, ensure_ascii=False)))


T.__dict__["_stub0"] = T.stub
T.stub = stub


def page_of(browser, errors, *, table=False, locale="zh-TW", width=1280, height=820):
    page = T.new_page(browser, errors, locale=locale, width=width, height=height, tasks=TASKS, prefs={"boardView": "table"} if table else None)
    fr = T.open_board(page, table=table)
    fr.wait_for_selector(".bn-open", timeout=10000)          # the form's files load a moment after the page
    return page, fr


def shot(page, name, shoot):
    if shoot:
        H.SHOTS.mkdir(exist_ok=True)
        page.screenshot(path=str(H.SHOTS / f"board-selfcard-{name}.png"))


def open_form(fr, page, usage=True):
    fr.click(".bn-open")
    fr.wait_for_selector(".bnf", timeout=5000)
    fr.wait_for_function("document.querySelectorAll('#bnOwner option').length >= 4", timeout=5000)
    if usage:
        fr.wait_for_function("document.querySelector('.bn-usage') && !document.querySelector('.bn-usage.loading')", timeout=5000)
    page.wait_for_timeout(150)


def creates(page):
    return page.evaluate("window.__createCalls")


def usage_text(fr):
    return fr.inner_text(".bn-usage")


def lanes_of(fr):
    return {f"p{l['p']}": l["ids"] for l in fr.evaluate("__office.lanes()")}


def no_sideways(fr):
    return fr.evaluate("(() => { const f = document.querySelector('.bnf'); return f.scrollWidth <= f.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth + 1; })()")


def run(browser, engine):
    shoot = engine == "chromium"
    errors = []

    print(f"[{engine}] the button and the empty form")
    page, fr = page_of(browser, errors)
    check("a 「＋ 開卡」 button in the sticky-note view's header, next to the view switch", fr.evaluate("!!document.querySelector('#vHeadX .bnhead .bn-open') && !!document.querySelector('#vHeadX .bnhead [data-act=bmode]')")
          and "開卡" in fr.inner_text(".bn-open") and fr.get_attribute(".bn-open", "data-guide") == "board-new-card")
    open_form(fr, page)
    check("the form is a dialog with the six fields: title, details (closed), who, budget chips, due chips, urgency chips, done-when",
          fr.evaluate("""(() => { const f = document.querySelector('.bnf'); return f.getAttribute('role') === 'dialog' && !!f.querySelector('#bnTitle') && document.querySelector('#bnDetail').hidden
            && !!f.querySelector('#bnOwner') && f.querySelectorAll('[data-bn=budget]').length === 5 && f.querySelectorAll('[data-bn=due]').length >= 4 && f.querySelectorAll('[data-bn=urgency]').length === 3 && !!f.querySelector('#bnDone'); })()"""))
    check("only the title is marked required", fr.evaluate("document.querySelectorAll('.bn-req').length === 1 && document.querySelector('#bnTitle').getAttribute('aria-required') === 'true'"))
    check("the budget chips are 1% 3% 5% 10% 自訂, none chosen", fr.evaluate("[...document.querySelectorAll('[data-bn=budget]')].map(b => b.textContent + b.getAttribute('aria-pressed')).join(',')") == "1%false,3%false,5%false,10%false,自訂false")
    check("the due chips: 今天下班前 (while before 18:00) 明天 這週五 下週一 自訂", fr.evaluate("[...document.querySelectorAll('[data-bn=due]')].map(b => b.textContent).join(',')") in
          ("今天下班前,明天,這週五,下週一,自訂", "明天,這週五,下週一,自訂"), fr.evaluate("[...document.querySelectorAll('[data-bn=due]')].map(b => b.textContent).join(',')"))
    opts = fr.evaluate("[...document.querySelectorAll('#bnOwner option')].map(o => o.textContent)")
    check("交給誰: 「主要 bot 分派」 first (with the primary bot's name), then the local bots", opts[0].startswith("主要 bot 分派") and "示範秘書長" in opts[0] and opts[1:] == ["示範秘書長（主要）", "示範工程師", "示範研究員"], opts)
    check("the focus is in the title box", fr.evaluate("document.activeElement.id") == "bnTitle")
    check("the usage line is the first primary bot's account: the CLI, the account, this week's use, the reset date",
          usage_text(fr).startswith("Claude Code · demo@example.com · 這週已用 41% · ") and usage_text(fr).endswith("重置") and page.evaluate("window.__usageCalls") == ["chief"], (usage_text(fr), page.evaluate("window.__usageCalls")))
    shot(page, "form-empty", shoot)
    check("no sideways scroll", no_sideways(fr))

    print(f"[{engine}] an empty title is refused, Esc closes only the form")
    fr.click(".bn-go")
    page.wait_for_timeout(200)
    check("sending with no title says so, sends nothing, keeps the form and puts the focus in the title",
          "要先寫下要做什麼" in fr.inner_text(".bn-msg") and creates(page) == [] and fr.evaluate("document.activeElement.id") == "bnTitle" and fr.evaluate("!!document.querySelector('.bnf')"))
    fr.press("#bnTitle", "Escape")
    page.wait_for_timeout(200)
    check("Esc closes the form and nothing else: the board is still open, its button has the focus back",
          fr.evaluate("!document.querySelector('.bnf') && !document.querySelector('#wall').hidden && document.activeElement.classList.contains('bn-open')"))
    open_form(fr, page)
    fr.focus(".bn-chip[data-bn=budget]")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    check("…also with the focus on a chip (it does not reach the board)", fr.evaluate("!document.querySelector('.bnf') && !document.querySelector('#wall').hidden"))

    print(f"[{engine}] only a title")
    open_form(fr, page)
    fr.fill("#bnTitle", "示範：把報價單補寄出去")
    fr.evaluate("document.querySelector('#bnTitle').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, isComposing: true, keyCode: 229}))")
    page.wait_for_timeout(200)
    check("Enter while an IME is choosing a word does not send", creates(page) == [] and fr.evaluate("!!document.querySelector('.bnf')"))
    fr.press("#bnTitle", "Enter")
    fr.wait_for_selector(".bnf", state="detached", timeout=5000)
    check("one call, everything else empty (main bot assigns, no budget, no due, no urgency, no done-when)",
          creates(page) == [{"title": "示範：把報價單補寄出去", "detail": "", "owner": "", "budget_pct": None, "due": "", "urgency": "", "done_when": ""}], creates(page))
    fr.wait_for_selector('#vBody .nt[data-id="100"]', timeout=10000)
    check("the card is on the board, tagged 「你開的」, owned by the primary bot, in 不急 (a to-do with nothing marked)",
          fr.evaluate("""(() => { const n = document.querySelector('#vBody .nt[data-id="100"]'); return !!n.querySelector('.own') && n.querySelector('.own').textContent === '你開的' && n.querySelector('.tt').textContent === '示範：把報價單補寄出去'; })()""")
          and 100 in lanes_of(fr)["p4"], lanes_of(fr))
    check("…and a card a bot made has no tag", fr.evaluate("!document.querySelector('#vBody .nt[data-id=\"50\"] .own')"))
    shot(page, "title-only-sent", shoot)

    print(f"[{engine}] all six")
    open_form(fr, page)
    fr.fill("#bnTitle", "示範：改版首頁 Banner")
    fr.click("[data-bn=more]")
    fr.wait_for_function("!document.querySelector('#bnDetail').hidden", timeout=3000)
    fr.fill("#bnDetail", "主視覺換新版。\n不要動導覽列。")
    fr.select_option("#bnOwner", "eng")
    fr.click('[data-bn=budget][data-v="5"]')
    fr.click('[data-bn=due][data-v="friday"]')
    fr.click("[data-u=urgent]")
    fr.click('[data-bn=done][data-v="要截圖"]')
    fr.wait_for_function("document.querySelector('#bnDone').value === '要截圖'", timeout=3000)
    check("the chips are pressed and the example filled the done-when line", fr.evaluate("""['[data-bn=budget][data-v="5"]', '[data-bn=due][data-v=friday]', '[data-u=urgent]'].every(s => document.querySelector(s).getAttribute('aria-pressed') === 'true')"""))
    fri = fr.evaluate("SFBoardNew.dueChoices(new Date()).find(c => c.id === 'friday').value")
    shot(page, "form-all-six", shoot)
    check("no sideways scroll with everything filled", no_sideways(fr))
    fr.press("#bnDone", "Shift+Enter")
    fr.wait_for_selector(".bnf", state="detached", timeout=5000)
    check("every field is in the call: the bot's name, 5, this Friday's date, urgent, 要截圖, the detail with its line break",
          creates(page)[-1] == {"title": "示範：改版首頁 Banner", "detail": "主視覺換新版。\n不要動導覽列。", "owner": "eng", "budget_pct": 5, "due": fri, "urgency": "urgent", "done_when": "要截圖"}, creates(page)[-1])
    fr.wait_for_selector('#vBody .nt[data-id="101"]', timeout=10000)
    check("the card lands in 緊急 because of its urgency, with its budget on the note", 101 in lanes_of(fr)["p1"] and "預算 5%" in fr.inner_text('#vBody .nt[data-id="101"] .bud'), lanes_of(fr))
    check("…and the sticky note carries the tag, the due time and the budget", fr.evaluate("""(() => { const n = document.querySelector('#vBody .nt[data-id="101"]'); return !!n.querySelector('.own') && !!n.querySelector('.due') && !!n.querySelector('.bud'); })()"""))
    page.close()

    print(f"[{engine}] the urgency picks, and what is deselected")
    page, fr = page_of(browser, errors)
    for pick, lane, want in (("important", "p2", 100), ("low", "p4", 101)):
        open_form(fr, page, usage=False)
        fr.fill("#bnTitle", f"示範：{pick}")
        fr.click(f"[data-u={pick}]")
        fr.press("#bnTitle", "Enter")
        fr.wait_for_selector(".bnf", state="detached", timeout=5000)
        fr.wait_for_selector(f'#vBody .nt[data-id="{want}"]', timeout=10000)
        check(f"{pick}: the card lands in lane {lane}", want in lanes_of(fr)[lane], lanes_of(fr))
    open_form(fr, page, usage=False)
    fr.click("[data-u=urgent]")
    fr.click("[data-u=urgent]")
    fr.click('[data-bn=budget][data-v="3"]')
    fr.click('[data-bn=budget][data-v="3"]')
    fr.click('[data-bn=due][data-v="tomorrow"]')
    fr.click('[data-bn=due][data-v="tomorrow"]')
    check("a second press takes a pick back (empty means none)", fr.evaluate("[...document.querySelectorAll('.bn-chip[aria-pressed=true]')].length === 0"))
    page.close()

    print(f"[{engine}] the budget line follows who gets it")
    page, fr = page_of(browser, errors)
    open_form(fr, page)
    first = usage_text(fr)
    shot(page, "budget-line-primary", shoot)
    fr.select_option("#bnOwner", "res")
    fr.wait_for_function("document.querySelector('.bn-usage').textContent.includes('Codex')", timeout=5000)
    second = usage_text(fr)
    check("choosing another bot shows that bot's account: its CLI, its account, its use and its reset date",
          first.startswith("Claude Code") and "41%" in first and second.startswith("Codex · codex-demo@example.com · 這週已用 12%") and second != first and page.evaluate("window.__usageCalls") == ["chief", "res"], (first, second))
    shot(page, "budget-line-other", shoot)
    fr.select_option("#bnOwner", "")
    fr.wait_for_function("document.querySelector('.bn-usage').textContent.includes('Claude Code')", timeout=5000)
    check("「主要 bot 分派」 again: the first primary bot's account", usage_text(fr) == first)
    page.evaluate("window.__usageOff = ['eng']")
    fr.select_option("#bnOwner", "eng")
    fr.wait_for_function("document.querySelector('.bn-usage').textContent.includes('讀不到額度')", timeout=5000)
    check("a bot whose quota cannot be read: 「讀不到額度」", usage_text(fr) == "讀不到額度" and fr.evaluate("document.querySelector('.bn-usage').classList.contains('none')"))
    shot(page, "budget-line-unreadable", shoot)
    page.evaluate("window.__usageDelay = 600")
    fr.select_option("#bnOwner", "res")
    check("while it is asked the line says so, and the form is still usable (the box takes text)",
          "讀取額度中" in usage_text(fr) and fr.evaluate("(() => { const t = document.querySelector('#bnTitle'); t.focus(); return !t.disabled; })()"))
    page.evaluate("window.__usageDelay = 0")
    fr.select_option("#bnOwner", "chief")
    fr.select_option("#bnOwner", "res")
    page.wait_for_timeout(900)
    check("an answer that comes late for a bot already left does not overwrite the line", "Codex" in usage_text(fr), usage_text(fr))
    fr.click('[data-bn=budget][data-v="custom"]')
    fr.fill("#bnBudget", "7.5")
    fr.fill("#bnTitle", "示範：自訂預算")
    fr.click('[data-bn=due][data-v="custom"]')
    fr.fill("#bnDue", "2026-12-24T18:00")
    fr.press("#bnTitle", "Enter")
    fr.wait_for_selector(".bnf", state="detached", timeout=5000)
    last = creates(page)[-1]
    check("a custom budget is a number, a custom due is 'date time'", last["budget_pct"] == 7.5 and last["due"] == "2026-12-24 18:00" and last["owner"] == "res", last)
    page.close()

    print(f"[{engine}] a refusal, a double click, a picture in the details")
    page, fr = page_of(browser, errors)
    page.evaluate("window.__createFail = '「不存在」不是這台電腦上的 bot。'")
    open_form(fr, page, usage=False)
    fr.fill("#bnTitle", "示範：會被拒絕")
    fr.click(".bn-go")
    fr.wait_for_function("document.querySelector('.bn-msg').textContent.includes('不是這台電腦上的 bot')", timeout=5000)
    check("the backend's refusal is shown in the form, which stays open with the typed text, and no card appeared",
          fr.evaluate("document.querySelector('#bnTitle').value") == "示範：會被拒絕" and fr.evaluate("document.querySelector('.bn-msg').classList.contains('bad')") and not fr.query_selector('#vBody .nt[data-id="100"]'))
    page.evaluate("window.__createFail = ''; window.__createDelay = 700; window.__createCalls = []")
    fr.click(".bn-go")
    fr.click(".bn-go", force=True, timeout=1500) if fr.evaluate("!document.querySelector('.bn-go').disabled") else None
    check("while sending the controls are disabled and the call goes once", fr.evaluate("document.querySelector('.bn-go').disabled && document.querySelector('#bnTitle').disabled") and len(creates(page)) == 1, creates(page))
    fr.wait_for_selector(".bnf", state="detached", timeout=5000)
    page.evaluate("window.__createDelay = 0")
    open_form(fr, page, usage=False)
    fr.click("[data-bn=more]")
    fr.fill("#bnDetail", "看這張")
    made = fr.evaluate("""() => { try { const dt = new DataTransfer();
        dt.items.add(new File([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])], 'shot.png', {type: 'image/png'}));
        const ta = document.querySelector('#bnDetail'); ta.focus(); ta.setSelectionRange(3, 3);
        return ta.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true})) === false; } catch (e) { return 'no:' + e; } }""")
    if made is True:
        fr.wait_for_function("document.querySelector('#bnDetail').value.includes('board-images')", timeout=5000)
        v = fr.evaluate("document.querySelector('#bnDetail').value")
        check("a picture pasted into the details becomes the path of a kept file, after the words", v == "看這張 /demo/state/board-images/board_1.png", v)
        fr.fill("#bnTitle", "示範：附圖")
        fr.press("#bnTitle", "Enter")
        fr.wait_for_selector(".bnf", state="detached", timeout=5000)
        check("…and the path goes with the card's detail", "board_1.png" in creates(page)[-1]["detail"], creates(page)[-1])
    else:
        print(f"  (this engine cannot build a paste event with a file: {made}; skipped)")
    page.close()

    print(f"[{engine}] the card in the sticky-note view, its popup, and the table")
    page, fr = page_of(browser, errors)
    n70 = '#vBody .nt[data-id="70"]'
    check("a card the person opened earlier: the tag, its budget with the use, and a red mark since it went over",
          fr.evaluate(f"""(() => {{ const n = document.querySelector('{n70}'); return !!n && n.querySelector('.own').textContent === '你開的' && n.classList.contains('over') && n.querySelector('.bud').textContent.includes('預算 5%') && n.querySelector('.bud').textContent.includes('約用了 6%'); }})()"""))
    check("…in 緊急 (urgency) and a calm one in 不急", 70 in lanes_of(fr)["p1"] and 71 in lanes_of(fr)["p4"], lanes_of(fr))
    shot(page, "card-notes-zh", shoot)
    fr.click(f"{n70} .nb")
    fr.wait_for_selector("#vOver .wcard", timeout=5000)
    fr.wait_for_function("document.querySelector('#vOver .tdet') && document.querySelector('#vOver .tdet').textContent.includes('不要動導覽列')", timeout=8000)
    pop = fr.inner_text("#vOver .wcard")
    check("the popup says: opened by you, the due time, the budget with the use and 'over', the done-when and the whole detail",
          "你開的" in pop and "期限" in pop and "預算 5%；約用了 6%（概略）；已超過預算" in pop and "要截圖" in pop and "首頁的主視覺換成新版。" in pop and "不要動導覽列" in pop and "緊急" in pop, pop)
    page.wait_for_timeout(700)                                      # the card has settled (it fades in)
    shot(page, "card-popup-zh", shoot)
    page.keyboard.press("Escape")
    fr.click('#vBody .nt[data-id="50"] .nb')
    fr.wait_for_selector("#vOver .wcard", timeout=5000)
    check("a task a bot made: none of those rows", not any(w in fr.inner_text("#vOver .wcard") for w in ("你開的", "預算", "怎樣算做完")))
    page.keyboard.press("Escape")
    page.close()
    page, fr = page_of(browser, errors, table=True)
    check("the table view has the button too, in the same row as its switch", fr.evaluate("!!document.querySelector('#vHeadX .bnhead .bn-open') && !!document.querySelector('#vHeadX .bnhead [data-act=bmode]')"))
    fr.click('.btsheet[data-sheet="p1"]')
    fr.wait_for_function("document.querySelector('#bt-row-70')", timeout=5000)
    fr.wait_for_function("document.querySelector('#bt-row-70 .btmine')", timeout=5000)
    row = fr.evaluate("""(() => { const r = document.querySelector('#bt-row-70'); return {tag: r.querySelector('.btmine').textContent, bud: r.querySelector('.btbud').textContent, over: r.classList.contains('over') && r.querySelector('.btbud').classList.contains('over'),
        due: !!r.querySelector('.btdue'), bg: r.querySelector('.btbgb') ? r.querySelector('.btbgb').textContent : ''}; })()""")
    check("the table row: the tag, the budget with the use and 'over', the due time", row["tag"] == "你開的" and row["bud"] == "預算 5%，約用了 6%・超過" and row["over"] and row["due"], row)
    fr.evaluate("document.querySelector('#bt-row-70 .btbg').open = true")
    page.wait_for_timeout(200)
    row = fr.inner_text("#bt-row-70 .btbgb")
    check("…and under 背景: what counts as done and the whole detail", "怎樣算做完 要截圖" in row and "首頁的主視覺換成新版。" in row and "不要動導覽列" in row, row)
    shot(page, "card-table-zh", shoot)
    fr.click('.btsheet[data-sheet="p3"]')
    page.wait_for_timeout(300)
    check("a task a bot made has no tag in the table", not fr.query_selector(".btmine"))
    open_form(fr, page, usage=False)
    fr.fill("#bnTitle", "示範：從表格開的卡")
    fr.click("[data-u=urgent]")
    fr.press("#bnTitle", "Enter")
    fr.wait_for_selector(".bnf", state="detached", timeout=5000)
    fr.click('.btsheet[data-sheet="p1"]')
    fr.wait_for_function("document.querySelector('#bt-row-100')", timeout=10000)
    check("a card opened from the table view shows in the sheet of its lane", fr.evaluate("!!document.querySelector('#bt-row-100 .btmine')"))
    page.close()

    print(f"[{engine}] widths")
    for w, h in ((800, 700), (560, 740)):
        page, fr = page_of(browser, errors, width=w, height=h)
        open_form(fr, page)
        fr.click("[data-bn=more]")
        fr.click('[data-bn=budget][data-v="custom"]')
        fr.click('[data-bn=due][data-v="custom"]')
        check(f"no sideways scroll at {w} px, and the send button can be reached", no_sideways(fr) and fr.evaluate("(() => { const b = document.querySelector('.bn-go').getBoundingClientRect(); return b.right <= innerWidth + 1; })()"))
        if w == 560:
            shot(page, "form-narrow", shoot)
        page.close()

    print(f"[{engine}] English")
    page, fr = page_of(browser, errors, locale="en-US")
    check("the button says New card", "New card" in fr.inner_text(".bn-open"))
    open_form(fr, page)
    fr.fill("#bnTitle", "Demo: send the quote again")
    fr.click("[data-bn=more]")
    fr.fill("#bnDetail", "Use the new template.")
    fr.click('[data-bn=budget][data-v="3"]')
    fr.click('[data-bn=due][data-v="tomorrow"]')
    fr.click("[data-u=important]")
    fr.fill("#bnDone", "Show me first")
    txt = fr.inner_text(".bnf")
    check("the form is in English: fields, chips, usage line, hint",
          all(w in txt for w in ("What needs doing", "Hand it to", "Token budget", "Custom", "Due", "How urgent", "Counts as done when", "Open the card", "Cancel", "of this week used", "resets"))
          and "Let the main bot assign it" in fr.inner_text("#bnOwner"), txt)
    shot(page, "form-en", shoot)
    fr.press("#bnDone", "Control+Enter")
    fr.wait_for_selector(".bnf", state="detached", timeout=5000)
    fr.wait_for_selector('#vBody .nt[data-id="100"]', timeout=10000)
    check("…and the card shows in English (Opened by you, Budget 3%)", fr.inner_text('#vBody .nt[data-id="100"] .own') == "Opened by you" and "Budget 3%" in fr.inner_text('#vBody .nt[data-id="100"] .bud'))
    page.close()
    check(f"[{engine}] no page error", not errors, errors[:5])


def run_read_only(browser, engine):
    """A paired computer's board, the phone app and a host that cannot create: no button, and the form's code is not even loaded in the app."""
    print(f"[{engine}] the phone app, a paired computer's board and a host that cannot create have no button")
    snap = T.snapshot(browser)

    def open_page(app):
        ctx = browser.new_context(viewport={"width": 1100, "height": 760}, locale="zh-TW")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
        page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
        page.add_init_script(A.STUB % (json.dumps(snap, ensure_ascii=False), json.dumps({}), "true" if app else "false"))
        return ctx, page, errors

    ctx, page, errors = open_page(False)
    page.goto(T.BASE + "/office.html")
    page.wait_for_function("window.Office && window.__office", timeout=15000)
    page.evaluate("(s) => Office.update(s)", snap)
    page.wait_for_function("Object.keys(__office.assignments()).length >= 8", timeout=10000)
    page.evaluate("__office.openView('board')")
    page.wait_for_selector("#vBody .wb", timeout=5000)
    page.wait_for_timeout(700)
    check("a host with no cardCreate (the demo's): no button, even though the form's code is there", not page.query_selector("#vHeadX .bn-open") and page.evaluate("typeof window.SFBoardNew") == "object")
    page.evaluate("""(() => { const b = window.SFOfficeHost.board; b.cardCreate = async () => ({success: true}); b.cardForm = async () => ({success: true, bots: [], primary: ''}); b.cardUsage = async () => ({success: false}); })()""")
    page.evaluate("__office.openView('board'); __office.openView('board')")
    page.wait_for_selector("#vBody .wb", timeout=5000)
    page.wait_for_selector("#vHeadX .bn-open", timeout=5000)
    check("control: a host that can create gets the button", True)
    peer = page.evaluate("(() => { const p = [...__office.db().peers].find(x => x.board && x.boardState === 'ok'); return p ? p.id : null; })()")
    if peer:
        page.evaluate("(p) => __office.openView('board:' + p)", peer)
        page.wait_for_timeout(500)
        check("a paired computer's board: no button", not page.query_selector("#vHeadX .bn-open"))
    else:
        check("the stand-in has a paired computer's board to look at", False, "no peer with a board in the demo data")
    check("no page error (desktop control)", not errors, errors[:5])
    ctx.close()
    ctx, page, errors = open_page(True)
    page.goto(T.BASE + "/office.html")
    page.wait_for_function("window.Office && window.__office", timeout=15000)
    page.evaluate("(s) => Office.update(s)", snap)
    page.wait_for_function("Object.keys(__office.assignments()).length >= 8", timeout=10000)
    page.evaluate("__office.openView('board')")
    page.wait_for_selector("#vBody .wb", timeout=5000)
    page.wait_for_timeout(700)
    check("the phone app (SFOfficeApp): no button, and the form's code is not even loaded", not page.query_selector("#vHeadX .bn-open") and page.evaluate("typeof window.SFBoardNew") == "undefined"
          and not page.evaluate("!!document.querySelector('script[src*=board_new], link[href*=board_new]')"))
    check("no page error (phone app)", not errors, errors[:5])
    ctx.close()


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
                run_read_only(browser, engine)
            finally:
                browser.close()
    finally:
        srv.shutdown()

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
