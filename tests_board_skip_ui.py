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

    fr.fill("#bt-row-42 textarea", "先不要，等下週")
    page.wait_for_timeout(150)
    b = bar(fr)
    check("a box with the person's own words does not count", b["fill"] == "這 2 題填「不用管」", b)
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
    fr.click('[data-act="btsend"]')
    fr.wait_for_function("!document.querySelector('[data-act=btsend]') || document.querySelector('.btres').textContent.includes('已送出')", timeout=8000)
    page.wait_for_timeout(600)
    calls = T.answer_calls(page)
    got = {r["id"]: r["text"] for r in (calls[0] if calls else [])}
    check("one round: four replies, three of them 「不用管」 (41, 43, 44) and 42 with its own words",
          got == {41: "不用管", 42: "先不要，等下週", 43: "不用管", 44: "不用管"} and all(r["action"] == "reply" for r in calls[0]), calls)
    lines = [ln for _, ln in T.sent(page)[before:]]
    l41 = [ln for ln in lines if "#41" in ln]
    check("the asker of 41 and 43 hears ONE line naming both", len(l41) == 1 and "#43" in l41[0] and "這 2 題我標成「不用管」" in l41[0]
          and not [ln for ln in lines if "#43" in ln and ln is not l41[0]], lines)
    check("an asker with one 「不用管」 hears the usual reply line", any("#44" in ln and "我的回覆：不用管" in ln for ln in lines), lines)
    check("two lines for the three 「不用管」, not three (42's asker has no open tab in this stand-in)", len(lines) == 2, lines)
    shot(page, "sent", shoot)
    check("no page error", not errors, errors[:5])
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
