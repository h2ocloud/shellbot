#!/usr/bin/env python3
"""The two windows of bot clones, in the real page: making one, and comparing and merging.

  - with as many clones as allowed the button is off and it is said why
  - what reads like a rule, or speaks of a password, starts unticked; the file it stands in is shown
  - a tick is sent as the id of that very line, never as its place in the list
  - "changed" from the app: every tick is dropped, the new comparison is shown, and it is said why
  - undo lists what it takes out first; Cancel does nothing, and only the state that was shown is sent
  - while the merge is closed its button is off and nothing is called

The page and its stand-in for the app come from tests_bots_sidebar_tools.py. Needs playwright; SKIP without it.
Run: .venv/bin/python tests_bot_clones_ui.py [folder for screenshots]
"""
import json
import pathlib
import sys
import types

HERE = pathlib.Path(__file__).resolve().parent
passed = failed = 0
SHOTS = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f"  {detail}"))


try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP  tests_bot_clones_ui.py（沒裝 playwright）")
    sys.exit(0)

source = (HERE / "tests_bots_sidebar_tools.py").read_text(encoding="utf-8")
H = types.ModuleType("sidebar_page")
H.__file__ = str(HERE / "tests_bots_sidebar_tools.py")
exec(compile(source[:source.index("\ndef ready(")], H.__file__, "exec"), H.__dict__)     # its data and stand-in, not its checks


def line(i, text, kind="add", **more):
    return dict({"id": f"id-{i}", "file": "MEMORY.md", "head": "", "kind": kind, "text": text, "old": "", "secret": False, "order": False, "near": False, "pick": True}, **more)


A, B = line("a", "甲事實", head="登入頁"), line("b", "乙事實", file="memory/login.md")
RULE = line("r", "以後一律先問過設計", order=True, pick=False)
NEAR = line("n", "密碼放在鑰匙圈", near=True, pick=False)
DROP = line("d", "等設計回覆", "drop", pick=False)
SECRET = dict(line("", "", secret=True, pick=False), id="", file="")


def stub(merge_open, clones):
    st = json.loads(json.dumps(H.STATE))
    st["clones"] = {"on": True, "merge_open": merge_open, "max": 2}
    for n in range(1, clones + 1):
        st["roster"][f"Coding 分身 {n}"] = dict(json.loads(json.dumps(H.ROSTER["Coding"])), label=f"Coding 分身 {n}")
        st["roster"][f"Coding 分身 {n}"]["bot"]["clone_of"] = "Coding"
    first = {"success": True, "role": "Coding 分身 1", "of": "Coding", "sid": "", "merge_open": merge_open, "state": "closed", "busy": False,
             "items": [A, B, RULE, NEAR, DROP, SECRET], "more": 7, "skills": [], "summaries": 0}
    dump = lambda x: json.dumps(x, ensure_ascii=False)
    out = H.STUB.replace(dump(H.STATE), dump(st))
    cases = """case 'clones_preview': return R(window.__prev);
      case 'clones_merge': return R(window.__merge);
      case 'clones_undo': return R(args[1] === 'st-2' ? {success:true, message:'記憶已回到合併前', saved:'/x'} : {success:false, code:'confirm', message:'會移走 42 行', state:'st-2', count:42, files:['memory/own.md'], lines:['- 本尊自己寫的', '- <img src=x onerror=window.__bad=1>'], back:['- 本尊後來刪掉的'], back_count:3});
      case 'bots_state':"""
    assert out.count("case 'bots_state':") == 1 and "window.__calls = [];" in out
    return out.replace("case 'bots_state':", cases).replace("window.__calls = [];", f"window.__calls = []; window.__prev = {dump(first)}; window.__merge = {{success:false, code:'changed', message:'你看完之後，兩邊的記憶有一邊變了'}};")


def calls(page, name):
    return page.evaluate("n => window.__calls.filter(c => c[0] === n).map(c => [...c[1]])", name)


def shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / name))


def ticked(page):
    return page.evaluate("[...document.querySelectorAll('.sfc-item input:checked')].map(x => x.dataset.id)")


with sync_playwright() as p:
    for engine in ("chromium", "webkit"):
        print(engine)
        try:
            browser = getattr(p, engine).launch()
        except Exception as e:
            print(f"  SKIP {engine}: {str(e).splitlines()[0]}")
            continue

        def opened(merge_open, clones):
            page = browser.new_page(viewport={"width": 1280, "height": 860})
            page.errors = []
            page.on("pageerror", lambda e: page.errors.append(str(e)))
            page.add_init_script(stub(merge_open, clones))
            page.goto((HERE / "web" / "index.html").as_uri())
            page.wait_for_function("window.SFClones && document.querySelector('.sfc-mark')", timeout=30000)
            return page

        page = opened(True, 2)
        page.evaluate("SFClones.openStart('Coding')")
        page.wait_for_selector(".sfc-start")
        check("as many as allowed: the button is off, and why", page.eval_on_selector('.sfc-start [data-act="go"]', "e => e.disabled") and "2 個分身" in page.inner_text(".sfc-start .sfb-msg"))
        page.click('.sfc-start [data-act="cancel"]')

        page.evaluate("SFClones.openMerge('Coding 分身 1')")
        page.wait_for_selector(".sfc-item")
        check("facts start ticked; a rule, a line about a password and a dropped line do not", ticked(page) == ["id-a", "id-b"], ticked(page))
        text = page.inner_text(".sfc-merge")
        check("the file a line stands in is shown, and what is not listed is said", "memory/login.md" in text and "登入頁" in text and "7 條" in text and "過濾可能有漏" in text, text)
        shot(page, f"{engine}-compare.png")
        page.uncheck('[data-id="id-a"]')
        page.check('[data-id="id-r"]')
        page.evaluate("p => { window.__prev = p; }", dict(json.loads(json.dumps(page.evaluate("window.__prev"))), items=[RULE, A, NEAR]))
        page.click('[data-act="merge"]')
        page.wait_for_function("document.querySelectorAll('.sfc-item').length === 3")
        sent = json.loads(calls(page, "clones_merge")[0][1])
        check("the ids of the very lines are sent", sorted(sent) == ["id-b", "id-r"], sent)
        check("changed meanwhile: the new list, no tick carried over, and why", ticked(page) == ["id-a"] and "變了" in page.inner_text(".sfc-merge .sfb-msg"), (ticked(page), page.inner_text(".sfc-merge .sfb-msg")))
        page.evaluate("window.__merge = {success:true, count:1, held:1, message:'ok'}")
        page.click('[data-act="merge"]')
        page.wait_for_selector('[data-act="undo"]')
        page.click('[data-act="undo"]')
        page.wait_for_selector(".sf-dialog-msg")
        said = page.inner_text(".sf-dialog-msg")
        check("undo first lists what it takes out, as text", all(x in said for x in ("會移走 42 行", "memory/own.md", "• 本尊自己寫的", "<img src=x", "還有 40 條", "會放回", "• 本尊後來刪掉的", "還有 2 條")) and not page.evaluate("window.__bad"), said)
        shot(page, f"{engine}-undo.png")
        page.click(".sf-dialog .btn-ghost")
        page.wait_for_timeout(150)
        check("Cancel: nothing was sent, the button is there again", [c[1] for c in calls(page, "clones_undo")] == [""] and not page.eval_on_selector('[data-act="undo"]', "e => e.disabled"))
        page.click('[data-act="undo"]')
        page.click(".sf-dialog .btn-primary")
        page.wait_for_function("document.querySelector('.sfc-merge .sfb-msg').textContent.includes('回到合併前')")
        check("sure: the state that was shown is sent", [c[1] for c in calls(page, "clones_undo")] == ["", "", "st-2"], calls(page, "clones_undo"))
        check("no error in the page", not page.errors, page.errors)
        page.close()

        page = opened(False, 1)
        page.evaluate("SFClones.openMerge('Coding 分身 1')")
        page.wait_for_selector(".sfc-item")
        check("merging closed: its button is off", page.eval_on_selector('[data-act="merge"]', "e => e.disabled") and not calls(page, "clones_merge"))
        page.close()
        browser.close()

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
