#!/usr/bin/env python3
""""#520" in a conversation opens that card (web/card_links.js), in the terminal and in the chat view.

Asked for: a reply says "#520" and the person cannot tell what it is; it should say so and open from there.
  - terminal (the real xterm): the pointer on "#32" shows the card's state, title and next step; a plain click opens the board
    on that card; a number no card has, a picture's number and a paired computer's tab give nothing
  - chat view: the same numbers are links in the bubbles, also by keyboard; not in a code block
  - a card that is closed, or past the board's first hundred, opens too: marked done, with nothing to press; one that is gone says so
  - the card's words are text, never HTML: a card whose title, next step, names and history hold <img onerror=alert(1)> runs nothing,
    pointed at or opened, open or closed, in the terminal and in the chat view
Demo data only. Needs playwright; SKIP without it. Chromium and WebKit. Run: .venv/bin/python tests_card_links_ui.py
"""
import copy
import json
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

task, NOW = H.task, H.NOW
D32 = task(32, "示範：要不要<b>先</b>出樣本", "waiting", "user", "chief", "user", "回「要」或「不要」", None, 800, "decision")
DONE = task(486, "示範：已經做完的那件", "done", "eng", "user", "", "", NOW - 9000, 90000)
FAR = task(77, "示範：排在一百張以後的那件", "todo", "eng", "user", "", "排隊中", None, 90000)
BAD = "<img src=x onerror=alert(1)>"
EVIL = task(66, BAD + "示範壞標題", "todo", "eng" + BAD, "chief" + BAD, "res" + BAD, BAD + "示範壞下一步", None, 900)
EVIL_DONE = task(67, BAD + "示範壞標題，做完的", "done", "eng" + BAD, "user", "", BAD + "示範壞下一步", None, 90000)
OPEN = [x for x in H.T_OPEN if x["id"] != 32] + [D32, EVIL]
TASKS = {"success": True, "decisions": [D32], "stuck": [], "open": OPEN}
CARDS = {str(x["id"]): x for x in OPEN + [D32, DONE, FAR, EVIL_DONE, task(88, "示範：洪水後面的那張", "todo", "eng", "user", "", "看一下", None, 900)]}
for k in ("66", "67"):
    CARDS[k] = {**CARDS[k], "detail": BAD, "events": [{"id": 1, "task_id": int(k), "ts": NOW - 60, "actor": "eng" + BAD, "kind": "note", "text": BAD + "示範壞歷程"}]}
WORDS = "還在等你：樣本（#32）、做完的 #486、後面的 #77、沒有的 #9999、[Image #32]"
TURNS = [{"kind": "user_msg", "ts": NOW - 60, "text": "我哪知道 #32 是什麼"},
         {"kind": "assistant_text", "ts": NOW - 50, "text": WORDS + "\n\n```\ncode #32\n```"}]


def stub():
    s = H.stub()
    a = "      case 'task_detail': return R({success: true, task: {id: +args[0], title: 'x', events: window.__events}});\n"
    assert s.count(a) == 1 and s.count("      default: return R('{}');") == 1
    s = s.replace(a, """      case 'task_detail': { window.__asked.push(+args[0]); const c = window.__cards[args[0]];
        return R(c ? {success: true, task: Object.assign({events: []}, c)} : {success: false, code: 'not_found', message: '沒有這件任務。'}); }
      case 'link_chat': case 'chat_view': return R({success: true, readable: true, provider: 'claude', activity: 'idle', decision: null, turns: window.__turns, rev: window.__rev || 'r1'});
""")
    return s + ("\nwindow.__asked = []; window.__cards = %s; window.__turns = %s;\n"
                % (json.dumps(CARDS, ensure_ascii=False), json.dumps(TURNS, ensure_ascii=False)))


def new_page(browser, errors, style):
    cfg = copy.deepcopy(H.CFG)
    cfg["settings"].update({"experimental_office": False, "ui_style": style})
    H.CFG, H.PEERS, H.TASKS, H.EVENTS = cfg, {"peers": {}}, copy.deepcopy(TASKS), []
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
    page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
    page.dialogs = []
    page.on("dialog", lambda d: (page.dialogs.append(d.message), d.dismiss()))
    page.add_init_script(stub())
    return page


def start(page, base):
    page.goto(base + "/index.html")
    page.wait_for_function("window.SFOffice && window.SFCardLinks && window.__sfHost && Object.keys(__sfHost.sessions()).length >= 3", timeout=20000)
    page.wait_for_timeout(1200)


# where a piece of text is on the terminal, in page pixels
AT = """(words) => { const S = __sfHost.sessions(), T = S[__sfHost.active()].term, buf = T.buffer.active, el = T.element.querySelector('.xterm-screen').getBoundingClientRect();
  for (let y = 0; y < T.rows; y++) { const line = buf.getLine(buf.viewportY + y); if (!line) continue; const s = line.translateToString(true), i = s.indexOf(words); if (i < 0) continue;
    let c = 0; for (let k = 0; k < i; k++) { const cell = line.getCell(c); c += cell && cell.getWidth() > 1 ? 2 : 1; }
    return { x: el.left + (c + 1.5) * el.width / T.cols, y: el.top + (y + .5) * el.height / T.rows }; }
  return null; }"""
TIP = "(() => { const e = document.getElementById('sf-card-tip'); return e && !e.hidden ? e.innerText : ''; })()"
HAND = "!!document.querySelector('.xterm-cursor-pointer')"            # xterm's own mark: the pointer is on a link
CARD = """() => { const f = document.querySelector('#sfo-overlay iframe'); try { const c = f.contentWindow.document.querySelector('#vOver:not([hidden]) .wcard');
  return c ? c.innerText : ''; } catch (e) { return ''; } }"""


def hover(page, words):
    p = page.evaluate(AT, words)
    page.mouse.move(p["x"], p["y"] + 60)
    page.wait_for_timeout(120)
    page.mouse.move(p["x"] - 1, p["y"])
    page.mouse.move(p["x"], p["y"])
    page.wait_for_timeout(450)
    return p


def close_board(page):
    page.evaluate("SFOffice.close()")
    page.wait_for_function("!document.querySelector('#sfo-overlay')", timeout=8000)


# pictures the words turned into, in the page and in the board's frame (none may be there: not run, and not even drawn)
MADE = """() => { const docs = [document], f = document.querySelector('#sfo-overlay iframe'); if (f) docs.push(f.contentDocument);
  return docs.reduce((n, d) => n + d.querySelectorAll('img[src="x"], [onerror]').length, 0); }"""


def evil(page, point, tag):
    """Point at and open the two cards whose words are markup. `point(words)` puts the pointer on a number and gives its place."""
    for nid in (66, 67):
        p = point(f"#{nid}")
        tip = page.evaluate(TIP)
        check(f"{tag} #{nid}: pointed at, the markup is shown as written", tip.count(BAD) == 2 and page.evaluate(MADE) == 0, tip)
        page.mouse.click(p["x"], p["y"])
        card = wait_card(page, nid)
        page.wait_for_function(f"() => ({CARD})().includes('示範壞歷程')", timeout=8000)
        page.wait_for_timeout(400)
        check(f"{tag} #{nid}: opened, title, next step, names and history too", page.evaluate(CARD).count(BAD) >= 4 and page.evaluate(MADE) == 0, page.evaluate(CARD))
        close_board(page)
    check(f"{tag}: nothing ran", page.dialogs == [], page.dialogs)


def wait_card(page, nid):
    page.wait_for_function(f"() => ({CARD})().includes('#{nid}')", timeout=15000)
    return page.evaluate(CARD)


def run(browser, base, engine):
    tag, errors = f"[{engine}]", []
    print(f"{tag} 1. the terminal")
    page = new_page(browser, errors, "terminal")
    start(page, base)
    page.evaluate("(w) => __sfHost.sessions()[__sfHost.active()].term.write('\\r\\n' + w + '\\r\\n')", WORDS)
    page.wait_for_timeout(300)
    hover(page, "#32）")
    tip = page.evaluate(TIP)
    check("the pointer on #32 says its state, title and next step", all(w in tip for w in ("#32", "等你決定", "出樣本", "回「要」或「不要」", "點一下打開")), tip)
    check("…its words are text, not HTML", "<b>先</b>" in tip and page.evaluate("document.querySelectorAll('#sf-card-tip b').length") == 0, tip)
    page.screenshot(path=str(HERE / "qa-shots" / f"card-link-terminal-{engine}.png"))
    for words, why in (("#9999", "a number no card has"), ("#32]", "a picture's number")):
        p = hover(page, words)
        check(f"{why}: no words, no link", page.evaluate(TIP) == "" and not page.evaluate(HAND), (page.evaluate(TIP), page.evaluate(HAND)))
        page.mouse.click(p["x"], p["y"])
        page.wait_for_timeout(300)
        check("…and a click opens nothing", not page.evaluate("SFOffice.isOpen()"))
    p = hover(page, "#32）")
    check("(a card's number has the hand)", page.evaluate(HAND))
    page.mouse.click(p["x"], p["y"])
    card = wait_card(page, 32)
    check("a plain click opens the board on that card, with its answer button", "出樣本" in card and "回覆" in card, card)
    check("…and the tip is gone", page.evaluate(TIP) == "")
    page.screenshot(path=str(HERE / "qa-shots" / f"card-link-board-{engine}.png"))
    close_board(page)

    page.evaluate("() => __sfHost.sessions()[__sfHost.active()].term.write('\\r\\n壞的 #66 和 #67 兩張\\r\\n')")
    page.wait_for_timeout(300)
    evil(page, lambda w: hover(page, w), f"{tag} terminal")

    print(f"{tag} 2. cards that are on none of the board's lists")
    p = hover(page, "#486")
    check("a closed card says so", "已完成" in page.evaluate(TIP), page.evaluate(TIP))
    page.mouse.click(p["x"], p["y"])
    card = wait_card(page, 486)
    check("it opens: done, not overdue, nothing to press", "已經做完的那件" in card and "已完成" in card and "逾期" not in card
          and not any(w in card for w in ("我做好了", "回覆", "留言")), card)
    page.evaluate("SFOffice.openBoard({task: 77})")
    card = wait_card(page, 77)
    check("one past the first hundred opens as any open card (the board already up)", "一百張以後" in card and "待辦" in card and "留言" in card, card)
    page.evaluate("SFOffice.openBoard({task: 9999})")
    page.wait_for_timeout(600)
    fr = H.office(page)
    check("one that is gone says so and leaves the board up", "打不開 #9999" in fr.evaluate("document.body.innerText") and page.evaluate("SFOffice.isBoard()"))
    close_board(page)

    page.close()

    print(f"{tag} 3. the chat view")
    page = new_page(browser, errors, "chat")
    start(page, base)
    page.wait_for_selector("#chat-list .sf-card-link", timeout=10000)
    page.wait_for_timeout(400)
    got = page.evaluate("[...document.querySelectorAll('#chat-list .sf-card-link')].map(a => a.textContent)")
    check("the numbers with a card are links, in both sides' bubbles; a picture's, a missing one's and code are not", got == ["#32", "#32", "#486", "#77"], got)
    check("the words around them are as written", WORDS in page.evaluate("[...document.querySelectorAll('#chat-list .cm-bubble')].pop().innerText"))
    a = page.locator("#chat-list .sf-card-link", has_text="#486")
    a.hover()
    page.wait_for_timeout(300)
    check("hovering says what it is", "已經做完的那件" in page.evaluate(TIP), page.evaluate(TIP))
    page.screenshot(path=str(HERE / "qa-shots" / f"card-link-chat-{engine}.png"))
    a.click()
    check("a click opens it", "已經做完的那件" in wait_card(page, 486))
    close_board(page)
    page.mouse.move(5, 400)
    page.wait_for_timeout(600)
    page.locator("#chat-list .sf-card-link").first.focus()
    page.wait_for_timeout(200)
    check("the keyboard's focus says what it is too", "出樣本" in page.evaluate(TIP), page.evaluate(TIP))
    page.keyboard.press("Enter")
    check("…and Enter opens it", "出樣本" in wait_card(page, 32))
    close_board(page)
    page.evaluate("() => { __turns = __turns.concat([{ kind: 'assistant_text', ts: __turns[1].ts + 5, text: '壞的 #66 和 #67 兩張' }]); window.__rev = 'r1b'; }")
    page.wait_for_function("[...document.querySelectorAll('#chat-list .sf-card-link')].some(a => a.textContent === '#67')", timeout=15000)

    def on_link(words):
        page.mouse.move(5, 400)
        a = page.locator("#chat-list .sf-card-link", has_text=words).last
        a.hover()
        page.wait_for_timeout(350)
        b = a.bounding_box()
        return {"x": b["x"] + b["width"] / 2, "y": b["y"] + b["height"] / 2}
    evil(page, on_link, f"{tag} chat")
    # not an address: nothing for ⌘-click, the middle button or a drag to take anywhere
    got = page.evaluate("[...document.querySelectorAll('#chat-list .sf-card-link')].map(a => [a.hasAttribute('href'), a.getAttribute('role'), a.tabIndex])")
    check("a link has no href, and is still a link to the keyboard and a screen reader", got and all(x == [False, "link", 0] for x in got), got)
    here = page.url
    p = on_link("#32")
    page.mouse.click(p["x"], p["y"], button="middle")
    page.wait_for_timeout(300)
    check("the middle button opens nothing", not page.evaluate("SFOffice.isOpen()") and len(page.context.pages) == 1 and page.url == here)
    page.keyboard.down("Meta")
    page.mouse.click(p["x"], p["y"])
    page.keyboard.up("Meta")
    check("⌘-click opens the card, like a click, and no new page", "出樣本" in wait_card(page, 32) and len(page.context.pages) == 1 and page.url == here)
    close_board(page)
    # thousands of numbers (the chat view shows a long message's first part; "Show all" or many messages show the rest):
    # one redraw asks about a few, the newest first, and what comes back does not start another round
    page.evaluate("""() => { const b = document.createElement('div'); b.id = 'flood'; b.style.display = 'none';
      b.innerHTML = '<div class="cm-bubble"></div><div class="cm-bubble"></div>';
      b.children[0].textContent = Array.from({ length: 3000 }, (_, i) => '#' + (100000 + i)).join(' '); b.children[1].textContent = '最後是 #88';
      document.body.appendChild(b); window.__asked = []; SFCardLinks.decorate(b); }""")
    page.wait_for_function("[...document.querySelectorAll('#flood .sf-card-link')].some(a => a.textContent === '#88')", timeout=8000)
    page.wait_for_timeout(1200)
    n = page.evaluate("window.__asked.length")
    check("3000 numbers: one redraw asks about 40 at most, and the newest is a link", 1 <= n <= 40, n)
    page.evaluate("SFCardLinks.decorate(document.querySelector('#flood'))")
    page.wait_for_timeout(1200)
    m = page.evaluate("window.__asked.length")
    check("…the next redraw goes on with others, 40 at most", n < m <= n + 40 and page.evaluate("new Set(window.__asked).size") == m, (n, m))
    page.evaluate("document.querySelector('#flood').remove()")
    # the same words from a paired computer: its numbers are its own board's
    page.evaluate("() => { __sfHost.sessions()[__sfHost.active()].isRemote = true; __turns = __turns.map(t => ({ ...t, text: t.text + ' ' })); }")
    page.evaluate("document.querySelector('#chat-list').dataset.before = '1'; window.__rev = 'r2'")
    page.wait_for_function("!document.querySelector('#chat-list .sf-card-link')", timeout=15000)
    check("a paired computer's tab: the same words, no link", "#32" in page.inner_text("#chat-list"))
    asked = page.evaluate("window.__asked.filter(x => x === 9999).length")
    check("a number without a card is not asked about again and again", asked <= 2, asked)
    check("no page errors", not errors, errors[:3])
    page.close()


H.SHOTS.mkdir(exist_ok=True)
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
