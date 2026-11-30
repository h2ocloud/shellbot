#!/usr/bin/env python3
"""The chat view's pictures (web/chat_images.js) in the real page, with a stand-in Python side.

Asked for: pictures the person sends look like a chat app's (thumbnails over their words, click to see one full size);
the terminal stays as it is.
  - a message with one picture: a rounded thumbnail (up to 240px) over its words, on the right, no [Image #n] marks
  - three pictures: a grid of 120px squares; one that cannot be read is a small chip, not a hole
  - a picture-only message has no empty bubble; a computer that is another one's shows a chip, nothing is asked
  - loading shows a skeleton; each picture is asked for once, however often the view is drawn
  - the lightbox: arrows and keys step through every picture of the conversation (the person's and a bot's) with a
    counter; Esc, the close button and the backdrop close it; Esc and the arrows never reach the terminal;
    "show in Finder" only for a picture whose file is there
  - the box: a picture becomes a 64px tile with a remove button on hover or focus; it opens the same lightbox;
    other files keep their chip
  - the message just sent shows its pictures (not 「附件：」) and leaves when the record has it
Demo data only. Needs playwright; SKIP without it. Run: .venv/bin/python tests_chat_images_ui.py
Screenshots: qa-shots/chat_images_*.png
"""
import base64
import json
import pathlib
import struct
import sys
import zlib

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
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
    print("SKIP  tests_chat_images_ui.py（沒裝 playwright）")
    sys.exit(0)


def png(w, h, pal):
    """A demo picture: diagonal bands in two colours, so a crop and a stretch both show."""
    rows = b""
    for y in range(h):
        row = b"\0"
        for x in range(w):
            c = pal[0] if ((x + y) // 40) % 2 == 0 else pal[1]
            row += bytes(c)
        rows += row

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                                                       + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")).decode()


PICS = {"wide": png(600, 400, ((122, 162, 247), (36, 40, 59))), "tall": png(300, 450, ((158, 206, 106), (36, 40, 59))),
        "warm": png(400, 400, ((224, 175, 104), (36, 40, 59))), "rose": png(400, 300, ((247, 118, 142), (36, 40, 59))),
        "bot": png(480, 300, ((187, 154, 247), (36, 40, 59)))}

CFG = {"settings": {"language": "zh-TW", "sidebar_open": False, "ui_style": "chat"},
       "presets": [{"name": "Claude", "cmd": "claude", "icon": "C"}], "agent_roster": {}}
SESSIONS = [{"sid": "s501", "cmd": "claude", "alive": True, "label": "示範分頁", "bridge_enabled": True}]
TURNS = [
    {"kind": "user_msg", "ts": 1794190800, "text": "幫我看看這週的圖表"},
    {"kind": "assistant_text", "ts": 1794190802, "text": "好的，請把圖貼給我。"},
    {"kind": "user_msg", "ts": 1794190810, "text": "[Image #1]這張的長條圖怎麼看？ [Image: source: /demo/clip_wide.png]", "ref": "r1",
     "images": [{"n": 0, "path": "/demo/clip_wide.png"}]},
    {"kind": "assistant_text", "ts": 1794190812, "text": "左邊最高的是第三週，截圖我存在 `/demo/shot.png`。"},
    {"kind": "user_msg", "ts": 1794190820, "text": "[Image #2][Image #3][Image #4]三張一起比較", "ref": "r2",
     "images": [{"n": 0, "path": ""}, {"n": 1, "path": ""}, {"n": 2, "path": ""}]},
    {"kind": "user_msg", "ts": 1794190830, "text": "[Image #5]", "ref": "r3", "images": [{"n": 0, "path": ""}]},
    {"kind": "user_msg", "ts": 1794190840, "text": "[Image #6][Image #7]這兩張的檔案已經刪了", "ref": "r4",
     "images": [{"n": 0, "path": "/demo/gone.png"}, {"n": 1, "path": ""}]},
]
STUB = """
window.__calls = []; window.__imgCalls = []; window.__writes = []; window.__revealed = []; window.__prev = 0;
window.__cfg = %s; window.__sessions = %s; window.__turns = %s; window.__pics = %s;
const R = v => Promise.resolve(typeof v === 'string' ? v : JSON.stringify(v));
const later = (ms, v) => new Promise(r => setTimeout(() => r(v), ms));
const view = () => ({success: true, readable: true, provider: 'claude', activity: 'idle', decision: null,
                     rev: 'r' + window.__turns.length, turns: window.__turns, queue: {queued: [], given_up: []}});
window.pywebview = { api: new Proxy({}, { get: (t, prop) => {
  if (prop === 'then') return undefined;
  return (...args) => {
    switch (prop) {
      case 'get_config': return R(window.__cfg);
      case 'list_sessions': return R(window.__sessions);
      case 'get_active_tab': return R({sid: 's501'});
      case 'read_output': case 'plugin_sidebar_badges': return R('');
      case 'chat_view': return args[2] && args[2] === view().rev ? R({success: true, unchanged: true, rev: args[2]}) : R(view());
      case 'link_chat':
        if (args[2] === 'send') { window.__calls.push({text: JSON.parse(args[3]).text, remote: args.slice(0, 2)}); return R({success: true, queued: false}); }
        return R(view());
      case 'link_remote_attach_file':
        window.__carried = (window.__carried || []).concat([args]);
        return R(window.__carryFail ? {success: false, message: '對方沒有回應'} : {success: true, path: '/far/framelink-paste/1_' + args[2].split('/').pop()});
      case 'write_input': window.__writes.push(args); return R('');
      case 'chat_image': {
        const [sid, ref, n] = args;
        window.__imgCalls.push(ref + ':' + n);
        const key = ref + ':' + n;
        const map = {'r1:0': ['wide', '/demo/clip_wide.png'], 'r2:0': ['warm', ''], 'r2:1': ['tall', ''], 'r2:2': ['rose', ''],
                     'r3:0': ['rose', ''], 'r4:1': ['tall', ''], 'r7:0': ['tall', '']};
        if (!map[key]) return R({success: false, code: 'missing'});
        const v = {success: true, data: window.__pics[map[key][0]], path: map[key][1]};
        return key === 'r2:1' ? later(700, JSON.stringify(v)) : R(v);
      }
      case 'chat_file_preview':
        window.__asked = (window.__asked || 0) + 1;
        if (args[0] === '/demo/shot.png') return R({success: true, kind: 'image', name: 'shot.png', data: window.__pics.bot});
        if (args[0].endsWith('p3.png')) return R({success: true, kind: 'image', name: 'p3.png', data: window.__pics.warm});
        return R({success: false, code: 'missing'});
      case 'chat_reveal': window.__revealed.push(args[0]); return R(window.__revealGone ? {success: false, code: 'missing'} : {success: true});
      case 'chat_send': window.__calls.push({text: args[1]}); return R({success: true, queued: false});
      case 'save_image': return R('/tmp/demo/clip_' + (window.__prev++) + '.png');
      default: return R('{}');
    }
  };
}})};
""" % tuple(json.dumps(x, ensure_ascii=False) for x in (CFG, SESSIONS, TURNS, PICS))
PIN = "(() => { const s = document.getElementById('chat-scroll'); return s.scrollHeight - s.scrollTop - s.clientHeight; })()"
SHOWN = "(() => { const l = document.getElementById('chat-layer'); return l && !l.hidden; })()"
LIST = "#chat-list"


def box(page, sel):
    return page.locator(sel).first.bounding_box()


def run(browser, engine):
    page = browser.new_page(viewport={"width": 1100, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(STUB)
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function(SHOWN, timeout=15000)
    page.wait_for_selector(f"{LIST} .cm-pic", timeout=8000)
    page.wait_for_timeout(300)
    shots = engine == "webkit"

    print(f"[{engine}] 1. one picture over its words")
    rows = page.locator(f"{LIST} .cm-row.cm-user")
    row = rows.nth(1)
    check("a thumbnail in the message", row.locator(".cm-pics.is-one .cm-pic").count() == 1)
    page.wait_for_function("document.querySelectorAll('#chat-list .cm-row.cm-user')[1].querySelector('.cm-pic img')", timeout=5000)
    pb, bb = row.locator(".cm-pic").bounding_box(), row.locator(".cm-bubble").bounding_box()
    check("…at most 240px wide, rounded", 100 < pb["width"] <= 241, pb)
    check("…rounded corners", row.locator(".cm-pic").evaluate("e => parseFloat(getComputedStyle(e).borderTopLeftRadius)") >= 10)
    check("…keeps its proportions (3:2)", abs(pb["width"] / pb["height"] - 1.5) < 0.05, pb)
    check("…above its words", pb["y"] + pb["height"] <= bb["y"] + 1, (pb, bb))
    check("…on the right, level with the bubble's right edge", abs((pb["x"] + pb["width"]) - (bb["x"] + bb["width"])) < 3, (pb, bb))
    check("…no [Image] mark in the words", "[Image" not in row.inner_text() and "這張的長條圖怎麼看？" in row.inner_text(), row.inner_text())

    print(f"[{engine}] 2. three pictures, and one that cannot be read")
    grid = rows.nth(2)
    page.wait_for_function("document.querySelectorAll('#chat-list .cm-row.cm-user')[2].querySelectorAll('.cm-pic img').length === 3", timeout=5000)
    sq = grid.locator(".cm-pics.is-grid .cm-pic")
    sizes = [sq.nth(i).bounding_box() for i in range(3)]
    check("a grid of three 120px squares", sq.count() == 3 and all(abs(b["width"] - 120) < 1 and abs(b["height"] - 120) < 1 for b in sizes), sizes)
    check("…cropped to fill (object-fit: cover)", sq.first.locator("img").evaluate("e => getComputedStyle(e).objectFit") == "cover")
    lost = rows.nth(4)
    page.wait_for_selector(f"{LIST} .cm-pic.is-lost", timeout=5000)
    check("a picture that cannot be read is a chip with its words", lost.locator(".cm-pic.is-lost .cm-pic-chip").inner_text().strip() == "圖片（讀不到）"
          and lost.locator(".cm-pic.is-ready").count() == 1, lost.inner_html()[:300])
    check("…and it cannot be clicked", lost.locator(".cm-pic.is-lost").evaluate("e => e.disabled"))

    print(f"[{engine}] 3. pictures alone, and the asking")
    only = rows.nth(3)
    check("a picture-only message draws no empty bubble", only.locator(".cm-pic").count() == 1 and only.locator(".cm-bubble").count() == 0)
    check("each picture was asked for once (the view was drawn more than once)", sorted(page.evaluate("window.__imgCalls")) ==
          sorted(["r1:0", "r2:0", "r2:1", "r2:2", "r3:0", "r4:0", "r4:1"]), page.evaluate("window.__imgCalls"))
    page.evaluate("window.__turns = window.__turns.concat([{kind: 'assistant_text', ts: 1794190850, text: '收到了'}])")
    page.wait_for_function("document.querySelectorAll('#chat-list .cm-row').length > 0 && document.body.innerText.includes('收到了')", timeout=6000)
    check("…a redraw asks for none again, and the pictures stay", len(page.evaluate("window.__imgCalls")) == 7 and page.locator(f"{LIST} .cm-pic.is-ready").count() == 6,
          (page.evaluate("window.__imgCalls"), page.locator(f"{LIST} .cm-pic.is-ready").count()))
    page.wait_for_function("!document.querySelector('#chat-list .cm-pic.is-wait')", timeout=5000)
    page.wait_for_timeout(200)
    check("the view stays at the bottom once the pictures have loaded, after the first draw and after a redraw", page.evaluate(PIN) < 4, page.evaluate(PIN))
    if shots:
        page.locator("#chat-layer").screenshot(path=str(HERE / "qa-shots" / "chat_images_bubbles.png"))

    print(f"[{engine}] 4. the lightbox")
    page.evaluate("window.__keys = []; document.addEventListener('keydown', e => window.__keys.push(e.key), true)")      # what a page-level listener (the terminal's) would see
    page.locator(f"{LIST} .cm-pic").first.click()
    lb = page.locator(".cm-lightbox")
    check("a click opens it: a dark dialog over the page", lb.count() == 1 and lb.get_attribute("role") == "dialog" and lb.get_attribute("aria-modal") == "true")
    page.wait_for_function("document.querySelector('.cm-lightbox img') && !document.querySelector('.cm-lightbox img').hidden", timeout=5000)
    # the person's six readable pictures, and the bot's one
    check("the counter counts every picture of the conversation, the bot's too", page.locator(".cm-lb-count").inner_text() == "1 / 7", page.locator(".cm-lb-count").inner_text())
    ib = page.locator(".cm-lightbox img").bounding_box()
    check("the picture is fitted into the window", ib["width"] <= 1100 and ib["height"] <= 900 and ib["width"] > 300, ib)
    check("…the file is there: a 「在 Finder 中顯示」 button", page.locator(".cm-lb-reveal").is_visible() and "Finder" in page.locator(".cm-lb-reveal").inner_text())
    check("…the previous arrow waits at the first", page.locator(".cm-lb-prev").is_disabled())
    if shots:
        page.screenshot(path=str(HERE / "qa-shots" / "chat_images_lightbox.png"))
    src1 = page.locator(".cm-lightbox img").get_attribute("src")
    page.keyboard.press("ArrowRight")
    page.wait_for_function("document.querySelector('.cm-lb-count').textContent === '2 / 7'", timeout=3000)
    page.wait_for_function("!document.querySelector('.cm-lightbox img').hidden && document.querySelector('.cm-lightbox img').src !== %s" % json.dumps(src1), timeout=3000)
    check("→ steps to the next, a different picture: the bot's, in its place in the conversation", True)
    page.locator(".cm-lb-reveal").click()
    page.wait_for_timeout(150)
    check("「在 Finder 中顯示」 asks the app to show the file", page.evaluate("window.__revealed") == ["/demo/shot.png"], page.evaluate("window.__revealed"))
    page.keyboard.press("ArrowRight")
    page.wait_for_function("document.querySelector('.cm-lb-count').textContent === '3 / 7'", timeout=3000)
    page.wait_for_function("!document.querySelector('.cm-lightbox img').hidden", timeout=3000)
    check("…a picture with no file (a mid-turn message): no Finder button", not page.locator(".cm-lb-reveal").is_visible())
    page.locator(".cm-lb-next").click()
    page.keyboard.press("ArrowRight")
    page.wait_for_function("document.querySelector('.cm-lb-count').textContent === '5 / 7'", timeout=3000)
    page.keyboard.press("ArrowLeft")
    page.wait_for_function("document.querySelector('.cm-lb-count').textContent === '4 / 7'", timeout=3000)
    check("the arrow buttons and ← → both step", True)
    for _ in range(8):
        page.keyboard.press("ArrowRight")
    page.wait_for_function("document.querySelector('.cm-lb-count').textContent === '7 / 7'", timeout=3000)
    page.wait_for_function("!document.querySelector('.cm-lightbox img').hidden", timeout=3000)
    check("…the last one stops: the next arrow waits", page.locator(".cm-lb-next").is_disabled())
    page.keyboard.press("Escape")
    page.wait_for_timeout(150)
    check("Esc closes it", page.locator(".cm-lightbox").count() == 0)
    check("…and neither Esc nor the arrows reached the terminal: no listener under the window saw them, nothing was written",
          page.evaluate("window.__writes") == [] and not any(k == "Escape" or k.startswith("Arrow") for k in page.evaluate("window.__keys")), page.evaluate("window.__keys"))
    page.locator(f"{LIST} .cm-pic").first.click()
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    check("(the spy works: an Esc with the lightbox shut is seen)", page.evaluate("window.__keys.filter(k => k === 'Escape').length") == 1, page.evaluate("window.__keys"))
    page.locator(f"{LIST} .cm-pic").nth(1).click()
    page.locator(".cm-lb-close").click()
    check("the close button closes it", page.locator(".cm-lightbox").count() == 0)
    page.locator(f"{LIST} .cm-pic").nth(1).click()
    page.locator(".cm-lightbox img").click()
    check("a click on the picture itself does not", page.locator(".cm-lightbox").count() == 1)
    page.mouse.click(1050, 200)
    page.wait_for_timeout(100)
    check("a click on the backdrop does", page.locator(".cm-lightbox").count() == 0)
    page.locator(f"{LIST} .cm-thumb").click()
    page.wait_for_selector(".cm-lightbox", timeout=3000)
    check("a bot's picture opens the same lightbox, at its place in the set", page.locator(".cm-lb-count").inner_text() == "2 / 7", page.locator(".cm-lb-count").inner_text())
    page.evaluate("window.__revealGone = true")
    page.locator(".cm-lb-reveal").click()
    page.wait_for_timeout(200)
    check("a file that went since it was read: the button goes, and the lightbox says so", not page.locator(".cm-lb-reveal").is_visible()
          and page.locator(".cm-lb-gone").is_visible(), page.locator(".cm-lightbox").inner_text())
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowRight")
    page.wait_for_function("!document.querySelector('.cm-lightbox img').hidden", timeout=3000)
    check("…and it does not come back for that picture", not page.locator(".cm-lb-reveal").is_visible())
    page.evaluate("window.__revealGone = false")
    page.keyboard.press("Escape")
    check("the bot's picture path keeps its style (rounded like the others)", page.locator(f"{LIST} .cm-thumb").evaluate("e => parseFloat(getComputedStyle(e).borderTopLeftRadius)") >= 10)

    print(f"[{engine}] 5. the box")
    page.evaluate("""() => { SFChat.attach('/tmp/demo/clip_0.png', %s); SFChat.attach('/tmp/demo/notes.txt', ''); SFChat.attach('/tmp/demo/p3.png', ''); }""" % json.dumps(PICS["wide"]))
    page.wait_for_selector("#chat-attach .cm-tile-open.is-ready", timeout=3000)
    page.wait_for_function("document.querySelectorAll('#chat-attach .cm-tile-open.is-ready').length === 2", timeout=3000)
    tiles = page.locator("#chat-attach .cm-tile")
    tb = tiles.first.bounding_box()
    check("a picture is a 64px square tile; a dropped one (no data yet) too", tiles.count() == 2 and abs(tb["width"] - 64) < 1 and abs(tb["height"] - 64) < 1, tb)
    check("…another file keeps its chip", page.locator("#chat-attach .cm-file").count() == 1 and "notes.txt" in page.locator("#chat-attach .cm-file").inner_text())
    x = tiles.first.locator(".cm-tile-x")
    page.mouse.move(5, 5)
    check("the remove button is hidden until hover", x.evaluate("e => getComputedStyle(e).opacity") == "0")
    tiles.first.hover()
    page.wait_for_timeout(250)
    check("…shown on hover", x.evaluate("e => getComputedStyle(e).opacity") == "1")
    page.mouse.move(5, 5)
    tiles.nth(1).locator(".cm-tile-x").focus()          # what Tab does (WebKit does not Tab to buttons by default)
    page.wait_for_timeout(250)
    check("…and when keyboard focus is inside the tile", tiles.nth(1).locator(".cm-tile-x").evaluate("e => getComputedStyle(e).opacity") == "1",
          page.evaluate("document.activeElement.className + '|' + document.activeElement.dataset.i"))
    check("…named for a screen reader", "移除" in (x.get_attribute("aria-label") or ""))
    if shots:
        page.locator("#chat-compose").screenshot(path=str(HERE / "qa-shots" / "chat_images_composer.png"))
    tiles.first.locator(".cm-tile-open").click()
    page.wait_for_selector(".cm-lightbox", timeout=3000)
    check("a tile opens the lightbox over the box's pictures", page.locator(".cm-lb-count").inner_text() == "1 / 2", page.locator(".cm-lb-count").inner_text())
    page.keyboard.press("Escape")
    x.click(force=True)
    check("the remove button takes it out", page.locator("#chat-attach .cm-tile").count() == 1)

    print(f"[{engine}] 6. the message just sent")
    page.fill("#chat-input", "")
    page.locator("#chat-attach .cm-file button").click()
    page.locator("#chat-send").click()
    page.wait_for_selector(f"{LIST} .is-pending", timeout=3000)
    pend = page.locator(f"{LIST} .is-pending")
    page.wait_for_selector(f"{LIST} .is-pending .cm-pic.is-ready", timeout=3000)
    check("shows its picture, not an 「附件：」 line", pend.locator(".cm-pic img").count() == 1 and "附件" not in pend.inner_text(), pend.inner_text())
    check("…a picture alone has no empty bubble", pend.locator(".cm-bubble").count() == 0)
    check("…and it went in as the file's path", page.evaluate("window.__calls")[-1]["text"] == "/tmp/demo/clip_0.png" or "p3.png" in page.evaluate("window.__calls")[-1]["text"],
          page.evaluate("window.__calls"))
    if shots:
        page.locator("#chat-layer").screenshot(path=str(HERE / "qa-shots" / "chat_images_pending.png"))
    check("…and with the message just sent on screen", page.evaluate(PIN) < 4, page.evaluate(PIN))
    page.evaluate("window.__turns = window.__turns.concat([{kind: 'user_msg', ts: Date.now() / 1000 + 1, text: '[Image #9]', ref: 'r3', images: [{n: 0, path: ''}]}])")
    page.wait_for_function("document.querySelectorAll('#chat-list .is-pending').length === 0", timeout=6000)
    check("…and goes when the record has it (a message of pictures, no words to match)", True)

    print(f"[{engine}] 7. a long conversation: pictures far up are asked for when they come near, whatever else redraws")
    fill = [{"kind": "assistant_text", "ts": 1794191000 + i, "text": f"填充回覆 {i}\n\n第二段，讓它長一點。\n\n第三段。"} for i in range(40)]
    page.evaluate("window.__turns = %s.concat([{kind: 'user_msg', ts: 1794190990, text: '[Image #20]很早以前的圖', ref: 'r7', images: [{n: 0, path: ''}]}], %s, [{kind: 'user_msg', ts: 1794192000, text: '最後一句'}])"
                  % (json.dumps([]), json.dumps(fill, ensure_ascii=False)))
    page.wait_for_function("document.body.innerText.includes('最後一句')", timeout=6000)
    page.wait_for_timeout(300)
    check("the picture far above the window is not asked for yet", "r7:0" not in page.evaluate("window.__imgCalls") and page.locator(f"{LIST} .cm-pic[data-ref='r7']").count() == 1)
    page.evaluate("SFChat.attach('/tmp/demo/clip_9.png', %s)" % json.dumps(PICS["rose"]))
    page.wait_for_selector("#chat-attach .cm-tile-open.is-ready", timeout=3000)
    page.evaluate("document.getElementById('chat-scroll').scrollTop = 0")
    page.wait_for_selector(f"{LIST} .cm-pic[data-ref='r7'].is-ready", timeout=5000)
    check("…and the box being drawn meanwhile does not leave it a skeleton for good", True)
    page.locator("#chat-attach .cm-tile-x").click(force=True)
    page.evaluate("document.getElementById('chat-scroll').scrollTop = document.getElementById('chat-scroll').scrollHeight")

    print(f"[{engine}] 8. a tab on another computer")
    page.evaluate("Object.assign(__sfHost.sessions()['s501'], {isRemote: true, peerId: 'p1', rsid: 's9', peerName: '隔壁電腦'})")
    n = len(page.evaluate("window.__imgCalls"))
    page.evaluate("window.__turns = window.__turns.concat([{kind: 'user_msg', ts: 1794190900, text: '[Image #10]遠端的圖', ref: 'r9', images: [{n: 0, path: '/x/a.png'}]}])")
    page.wait_for_function("document.body.innerText.includes('圖片在另一台電腦')", timeout=6000)
    check("shows a chip, and asks for nothing", len(page.evaluate("window.__imgCalls")) == n and page.locator(f"{LIST} .cm-pic-chip", has_text="圖片在另一台電腦").count() >= 1)
    # A picture pasted here for a tab over there: this computer's path means nothing there.
    page.evaluate("window.__carryFail = true")
    page.evaluate("SFChat.attach('/tmp/demo/clip_far.png', %s)" % json.dumps(PICS["rose"]))
    page.fill("#chat-input", "放在這")
    sent = len(page.evaluate("window.__calls"))
    page.locator("#chat-send").click()
    page.wait_for_function("document.body.innerText.includes('檔案沒有傳到 隔壁電腦')", timeout=4000)
    check("if the file cannot get there: nothing is sent, the words and the picture stay in the box",
          len(page.evaluate("window.__calls")) == sent and page.input_value("#chat-input") == "放在這"
          and page.locator("#chat-attach .cm-tile").count() == 1, page.evaluate("window.__calls")[sent:])
    page.evaluate("window.__carryFail = false")
    page.locator("#chat-send").click()
    page.wait_for_function("window.__calls.length === %d" % (sent + 1), timeout=4000)
    last = page.evaluate("window.__calls")[-1]
    check("the picture goes to that computer first (kept there, not typed into its terminal)",
          page.evaluate("window.__carried")[-1] == ["p1", "", "/tmp/demo/clip_far.png"], page.evaluate("window.__carried"))
    check("…and the message carries its path over there, not this computer's",
          last["remote"] == ["p1", "s9"] and last["text"] == "/far/framelink-paste/1_clip_far.png\n\n放在這" and "/tmp/demo" not in last["text"], last)
    check("no page errors", not errors, errors)
    page.close()


with sync_playwright() as pw:
    for engine in ("chromium", "webkit"):
        try:
            browser = getattr(pw, engine).launch()
        except Exception as e:
            print(f"SKIP  {engine}: {str(e).splitlines()[0][:80]}")
            continue
        try:
            run(browser, engine)
        finally:
            browser.close()

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
