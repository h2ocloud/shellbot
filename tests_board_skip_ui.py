#!/usr/bin/env python3
"""The board table's 「不用管」 (Not needed): clearing old questions in one go, in the real page with a stand-in Python side.

Asked for: the board always said 50 waiting questions and many of them no longer mattered; the tidy could not help, because a bot may
never close a question that waits on the person. So:
  - the 等你決定 sheet's count is the real number: when the list the page got was cut, it says shown/total (tasks_overview `totals`)
  - every question has a 「不用管」 pick that puts 「不用管」 in its box
  - a bar above the table: 舊題目：[問了 3 / 7 / 14 天以上 | 全部] 「這 N 題填『不用管』」 fills the EMPTY boxes of the questions asked that
    long ago (a box with the person's own words is left alone), 「收回『不用管』（M）」 takes those fills back; the choice is remembered
    (office.json: boardSkipDays, 7 being the default and not stored); the bar has its guide mark (board-skip)
  - nothing closes until 送出: then each is an ordinary reply; an asker with several 「不用管」 hears ONE line naming them, not one each
  - English too
Demo data only (made-up names). Headless Chromium, and WebKit when playwright has it.
Screenshots (Chromium): qa-shots/board-skip-*.png. Needs playwright; SKIP without it. Run: .venv/bin/python tests_board_skip_ui.py
"""
import copy
import pathlib
import sys
import types

HERE = pathlib.Path(__file__).resolve().parent
_src = (HERE / "tests_board_table_ui.py").read_text(encoding="utf-8")
T = types.ModuleType("board_table_harness")
T.__file__ = str(HERE / "tests_board_table_ui.py")
exec(compile(_src[:_src.index("\ndef run(")], T.__dict__["__file__"], "exec"), T.__dict__)   # its data, stand-in side and helpers
H, D = T.H, 86400

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:400]}")


# Old questions this time: 41 asked 10 days ago, 43 nine, 42 eight, 44 two, 45 an hour ago. The store has two more than the list.
T.AGE.update({41: 10 * D, 42: 8 * D, 43: 9 * D, 44: 2 * D, 45: 3600})
T.DEC = [T.decision(i) for i in (41, 42, 43, 44, 45)]
_tdata0 = T.tdata


def tdata():                                     # 44 has a bot's 「整理：建議不用管」 note (board_table.table_rows → skip_hint)
    out = _tdata0()
    out["44"]["skip_hint"] = {"why": "客戶已改用別的寄送名單", "actor": "chief", "ts": T.NOW - 3600}
    return out


T.tdata = tdata
TASKS = {"success": True, "decisions": T.DEC, "stuck": [], "open": T.DEC + T.WORK, "totals": {"decisions": 7, "open": 9, "max": 300}}
FILL, UNDO, DAYS = '[data-act="btskipfill"]', '[data-act="btskipundo"]', "select.btskd"


def boxes(fr):
    return fr.evaluate("Object.fromEntries([...document.querySelectorAll('textarea.btbox')].map(t => [t.dataset.id, t.value]))")


def bar(fr):
    return fr.evaluate(f"""() => {{ const f = document.querySelector('{FILL}'), u = document.querySelector('{UNDO}');
        return {{fill: f && f.textContent.trim(), fillOff: !!(f && f.disabled), undo: u && u.textContent.trim(), undoOff: !!(u && u.disabled),
                 days: document.querySelector('{DAYS}') && document.querySelector('{DAYS}').value}}; }}""")


def shot(page, name, shoot):
    if shoot:
        H.SHOTS.mkdir(exist_ok=True)
        page.screenshot(path=str(H.SHOTS / f"board-skip-{name}.png"))


def run(browser, engine):
    shoot = engine == "chromium"
    errors = []
    print(f"[{engine}] the real count and the bar")
    page = T.new_page(browser, errors, tasks=copy.deepcopy(TASKS))
    fr = T.open_board(page, table=True)
    cnt = fr.evaluate("document.querySelector('#bt-tab-ask .cnt').textContent")
    check("等你決定 says how many are shown of how many when the list was cut (5/7)", cnt == "5/7", cnt)
    check("the bar is above the table, with its guide mark", fr.evaluate("!!document.querySelector('.btskip[data-guide=board-skip] + .bttable')"))
    b = bar(fr)
    check("default: questions asked 7+ days ago; three of them (41, 42, 43) can be filled; nothing to take back",
          b["days"] == "7" and b["fill"] == "這 3 題填「不用管」" and not b["fillOff"] and b["undoOff"], b)
    check("every question has a 「不用管」 pick", fr.evaluate("document.querySelectorAll('.btr .btskip1').length") == 5)
    hint = fr.evaluate("[...document.querySelectorAll('.bthint')].map(p => p.closest('.btr').dataset.id + ':' + p.textContent.trim())")
    check("a bot's suggestion shows on its question, with who and why", hint == ["44:示範秘書長 建議不用管 客戶已改用別的寄送名單"], hint)
    opts = fr.evaluate("[...document.querySelectorAll('select.btskd option')].map(o => o.value + ':' + o.textContent.trim())")
    check("the choices: what a bot suggested, 3 / 7 / 14 days, all", opts == ["-1:bot 建議不用管的", "3:問了 3 天以上", "7:問了 7 天以上", "14:問了 14 天以上", "0:全部"], opts)
    fr.evaluate("document.querySelector('#bt-row-42 textarea').__mark = 1")

    fr.fill("#bt-row-42 textarea", "先不要，等下週")
    page.wait_for_timeout(150)
    b = bar(fr)
    check("a box with the person's own words does not count", b["fill"] == "這 2 題填「不用管」", b)
    check("…the bar follows the typing in place: the box is the same element (the table was not redrawn)", fr.evaluate("document.querySelector('#bt-row-42 textarea').__mark === 1"))
    fr.click(FILL)
    page.wait_for_timeout(250)
    v = boxes(fr)
    check("filling: 41 and 43 get 「不用管」, 42 keeps what was typed, the newer ones stay empty",
          v["41"] == "不用管" and v["43"] == "不用管" and v["42"] == "先不要，等下週" and v["44"] == "" and v["45"] == "", v)
    b = bar(fr)
    check("…then nothing is left to fill, and 收回 says how many it would take back", b["fillOff"] and b["undo"] == "收回「不用管」（2）" and not b["undoOff"], b)
    foot = fr.evaluate("document.querySelector('[data-act=btsend]').textContent.trim()")
    check("nothing is sent yet: the footer offers 送出 3 題", foot == "送出 3 題" and T.answer_calls(page) == [], foot)
    shot(page, "filled", shoot)

    fr.select_option(DAYS, "0")
    page.wait_for_timeout(700)
    b = bar(fr)
    check("全部: the two newer questions can be filled too, and the choice is remembered (boardSkipDays = 0)",
          b["fill"] == "這 2 題填「不用管」" and T.prefs(page).get("boardSkipDays") == 0, [b, T.prefs(page)])
    fr.click(FILL)
    page.wait_for_timeout(250)
    check("…filled", boxes(fr)["44"] == "不用管" and boxes(fr)["45"] == "不用管", boxes(fr))
    fr.click(UNDO)
    page.wait_for_timeout(250)
    v = boxes(fr)
    check("收回 empties every 「不用管」 box and leaves the typed answer", v == {"41": "", "42": "先不要，等下週", "43": "", "44": "", "45": ""}, v)
    fr.select_option(DAYS, "-1")
    page.wait_for_timeout(400)
    check("bot 建議不用管的: only 44", bar(fr)["fill"] == "這 1 題填「不用管」", bar(fr))
    fr.evaluate("document.querySelector('#bt-row-44').scrollIntoView({block: 'center'})")
    page.wait_for_timeout(200)
    shot(page, "bot-hint", shoot)
    fr.select_option(DAYS, "7")
    page.wait_for_timeout(700)
    check("back to 7 days: the default is not stored", "boardSkipDays" not in T.prefs(page), T.prefs(page))

    fr.click('#bt-row-44 .btskip1')
    page.wait_for_timeout(150)
    check("the row's 「不用管」 pick puts it in that box", T.val(fr, 44) == "不用管", T.val(fr, 44))
    fr.click(FILL)
    page.wait_for_timeout(250)

    print(f"[{engine}] sending")
    before = len(T.sent(page))
    fr.focus("#bt-row-41 textarea")
    page.keyboard.press("Shift+Enter")
    fr.wait_for_selector('[data-act="btskipyes"]', timeout=5000)
    ask = fr.evaluate("document.querySelector('.btask').textContent")
    check("three 「不用管」 in one round: asked once more first (also from Shift+Enter in one box), with the count and what it means",
          "這次有 3 題是「不用管」" in ask and "維持現狀" in ask and T.answer_calls(page) == [], ask)
    check("…the focus is on 先不要, not on the send button", fr.evaluate("document.activeElement && document.activeElement.dataset.act") == "btskipno")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    check("an Enter still held there is 先不要: nothing is sent, the answers stay", T.answer_calls(page) == [] and T.val(fr, 41) == "不用管" and not fr.query_selector(".btask"))
    fr.click('[data-act="btsend"]')
    fr.wait_for_selector('[data-act="btskipyes"]', timeout=5000)
    fr.click('#bt-tab-p3')
    page.wait_for_timeout(300)
    fr.click('#bt-tab-ask')
    page.wait_for_timeout(300)
    check("switching sheets drops the question (it was about that round only)", not fr.query_selector(".btask") and T.answer_calls(page) == [])
    fr.click('[data-act="btsend"]')
    fr.wait_for_selector('[data-act="btskipyes"]', timeout=5000)
    fr.click('[data-act="btskipyes"]')
    fr.wait_for_function("!document.querySelector('[data-act=btsend]') || document.querySelector('.btres').textContent.includes('已送出')", timeout=8000)
    page.wait_for_timeout(600)
    calls = T.answer_calls(page)
    got = {r["id"]: r["text"] for r in (calls[0] if calls else [])}
    check("one round: four replies, three of them 「不用管」 (41, 43, 44) and 42 with its own words",
          got == {41: "不用管", 42: "先不要，等下週", 43: "不用管", 44: "不用管"} and all(r["action"] == "reply" for r in calls[0]), calls)
    lines = [ln for _, ln in T.sent(page)[before:]]
    l41 = [ln for ln in lines if "#41" in ln]
    check("the asker of 41 and 43 hears ONE line naming both, and that it means: nothing to do", len(l41) == 1 and "#43" in l41[0] and "這 2 題我標成「不用管」" in l41[0]
          and "維持現狀，不要因此動手" in l41[0]
          and not [ln for ln in lines if "#43" in ln and ln is not l41[0]], lines)
    check("an asker with one 「不用管」 hears the usual reply line, with what it means", any("#44" in ln and "我的回覆：不用管（＝這件不做、維持現狀；不是同意，不要因此動手）" in ln for ln in lines), lines)
    check("two lines for the three 「不用管」, not three (42's asker has no open tab in this stand-in)", len(lines) == 2, lines)
    shot(page, "sent", shoot)
    check("no page error", not errors, errors[:5])
    page.close()

    print(f"[{engine}] the first of a group fails")
    errors = []
    page = T.new_page(browser, errors, tasks=copy.deepcopy(TASKS))
    fr = T.open_board(page, table=True)
    fr.click(FILL)
    page.wait_for_timeout(250)
    page.evaluate("window.__fail = {41: '#41 已經結束了。'}")
    before = len(T.sent(page))
    fr.click('[data-act="btsend"]')
    fr.wait_for_selector('[data-act="btskipyes"]', timeout=5000)
    fr.click('[data-act="btskipyes"]')
    fr.wait_for_function("document.querySelector('.btres') && document.querySelector('.btres').textContent.includes('沒成功')", timeout=8000)
    page.wait_for_timeout(600)
    lines = [ln for _, ln in T.sent(page)[before:]]
    check("41 failed: its asker is still told about 43, in the usual line, and 41 is not called closed", any("#43" in ln and "我的回覆：不用管（" in ln for ln in lines)
          and not any("#41" in ln for ln in lines), lines)
    check("…and 41 says why under it", "已經結束了" in fr.evaluate("document.querySelector('.btmsg[data-id=\"41\"]').textContent"))
    check("no page error (a failure)", not errors, errors[:5])
    page.close()

    print(f"[{engine}] a long board: 130 old questions")
    errors = []
    many = [T.decision(41)]
    extra = {}
    for i in range(1000, 1130):
        t = T.H.task(i, f"示範：舊題目 {i}", "waiting", "user", "eng", "user", "等你決定", None, 300, "decision")
        t["created_at"] = T.NOW - 20 * D
        if i == 1007:
            t["urgency"] = "urgent"
        many.append(t)
        extra[str(i)] = {"id": i, "title": t["title"], "next_step": "等你決定", "status": "waiting", "created_at": T.NOW - 20 * D, "updated_at": t["updated_at"],
                         "parent_id": None, "children": [], "depends_on": [], "notes": [], "related": []}
    page = T.new_page(browser, errors, tasks={"success": True, "decisions": many, "stuck": [], "open": list(many), "totals": {"decisions": 131, "open": 131, "max": 300}})
    page.evaluate("(x) => Object.assign(window.__tdata, x)", extra)
    fr = T.open_board(page, table=True, wait_rows=False)
    fr.wait_for_function("document.querySelectorAll('.btr').length === 131", timeout=10000)
    fr.wait_for_function("document.querySelectorAll('.btwait').length === 131 && [...document.querySelectorAll('.btwait')].every(e => e.textContent.includes('天'))", timeout=10000)
    fr.select_option(DAYS, "0")
    page.wait_for_timeout(600)
    fr.click(FILL)
    page.wait_for_timeout(800)
    n = fr.evaluate("[...document.querySelectorAll('textarea.btbox')].filter(t => t.value === '不用管').length")
    kept = len([k for k, v in (T.prefs(page).get("boardDrafts") or {}).items() if v == "不用管"])
    check("130 filled (the one marked urgent is left alone), and every draft is kept (none dropped for being old)",
          n == 130 and kept == 130 and T.val(fr, 1007) == "", (n, kept))
    tag = fr.evaluate("[...document.querySelectorAll('.bturg')].map(e => [e.closest('.btr') && e.closest('.btr').dataset.id, e.textContent, e.title])")
    check("…and that row says why: a red 緊急 tag (its tooltip: bulk 「不用管」 leaves it alone); no other row has one",
          len(tag) == 1 and tag[0][0] == "1007" and tag[0][1] == "緊急" and "不會填它" in tag[0][2], tag)
    before = len(T.sent(page))
    fr.click('[data-act="btsend"]')
    fr.wait_for_selector('[data-act="btskipyes"]', timeout=5000)
    shot(page, "confirm", shoot)
    fr.click('[data-act="btskipyes"]')
    fr.wait_for_function("document.querySelector('.btres') && document.querySelector('.btres').textContent.includes('已送出')", timeout=15000)
    page.wait_for_timeout(800)
    calls = T.answer_calls(page)
    check("one round with all 130", len(calls) == 1 and len(calls[0]) == 130, [len(c) for c in calls])
    lines = [ln for _, ln in T.sent(page)[before:]]
    check("their one asker hears one line", len(lines) == 1 and "這 130 題我標成「不用管」" in lines[0] and "另外 90 題" in lines[0], [ln[:80] for ln in lines])
    shot(page, "many", shoot)
    check("no page error (long board)", not errors, errors[:5])
    page.close()

    print(f"[{engine}] English")
    errors = []
    page = T.new_page(browser, errors, locale="en-US", tasks=copy.deepcopy(TASKS))
    fr = T.open_board(page, table=True)
    b = bar(fr)
    check("English: the bar and the pick", b["fill"] == "Fill “Not needed” into 3 questions" and
          fr.evaluate("document.querySelector('#bt-row-41 .btskip1').textContent.trim()") == "Not needed", b)
    fr.click(FILL)
    page.wait_for_timeout(250)
    check("…and it fills the English words", T.val(fr, 41) == "Not needed", T.val(fr, 41))
    shot(page, "en", shoot)
    check("no page error (English)", not errors, errors[:5])
    page.close()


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
