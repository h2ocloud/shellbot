"""The sync gate (web/sync_gate.js) in front of the real xterm.js 5.5.0: no half-drawn frame reaches the screen.

The pieces replayed are the order Codex 0.159's frames came through Windows ConPTY (pywinpty 3.0.3), measured on a
Windows machine: two to four pushes per frame, about 1.5 ms apart, here 3 ms apart (each its own task, the way
evaluate_js delivers them). Every xterm render is recorded with whether a frame was still open in what had been
written so far. Without the gate (the page before) renders land inside open frames; with it, none do, and the
picture at the end is the same.

Needs playwright; SKIP without it. Run: .venv/bin/python tests_sync_gate_ui.py
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
fails = 0


def check(name, ok, detail=""):
    global fails
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  {detail}" if not ok and detail != "" else ""))
    if not ok:
        fails += 1


try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP  tests_sync_gate_ui.py（沒裝 playwright）")
    sys.exit(0)

ON, OFF = "\x1b[?2026h", "\x1b[?2026l"
FRAME = [ON + "\x1b[?25l", "\x1b[25;1H\x1b[K\x1b[2m  Working (3s • esc to interrupt)\x1b[0m\x1b[27;1H\x1b[K> draft text",
         "\x1b[28;1H\x1b[K\x1b[2m  ctrl+j newline\x1b[0m", "\x1b[27;13H\x1b[?25h" + OFF]
PIECES = ["\x1b[?2004h", ON + "\x1b[?25l", "\x1b[1;1H", "\x1b[J",
          ON + "\x1b[?25l", "\x1b[2;3H>_ Demo Codex\x1b[27;1H> ", "\x1b[?25h" + OFF + OFF] + FRAME * 12

PAGE = """<!doctype html><html><head>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0/css/xterm.min.css"/>
<script src="https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0/lib/xterm.min.js"></script>
<script>__GATE__</script></head><body><div id="t" style="width:900px;height:600px"></div><script>
const term = new Terminal({cols: 100, rows: 30}); term.open(document.getElementById('t'));
window.renders = []; window.written = '';
const openNow = () => { const w = window.written, off = w.lastIndexOf('\\x1b[?2026l'); return w.indexOf('\\x1b[?2026h', off === -1 ? 0 : off + 9) !== -1; };
term.onRender(() => window.renders.push(openNow()));
const raw = text => { window.written += text; term.write(text); };
window.run = (pieces, gated) => new Promise(done => {
  // The gate's own time limit is tests_sync_gate.js's; here a slow computer must not reach it.
  const gate = gated ? SFSyncGate.create(raw, { holdMs: 60000 }) : { write: raw };
  let i = 0;
  const next = () => { if (i < pieces.length) { gate.write(pieces[i++]); term.write('', () => requestAnimationFrame(() => requestAnimationFrame(next))); } else setTimeout(() => done(), 300); };
  next();
});
window.screen = () => { const b = term.buffer.active, out = []; for (let y = 0; y < term.rows; y++) out.push(b.getLine(y).translateToString(true)); return out.join('\\n') + '|' + b.cursorX + ',' + b.cursorY; };
</script></body></html>"""


def run(browser, gated):
    page = browser.new_page()
    page.set_content(PAGE.replace("__GATE__", (HERE / "web" / "sync_gate.js").read_text(encoding="utf-8")))
    page.wait_for_function("window.Terminal && window.SFSyncGate", timeout=20000)
    page.evaluate("(a) => window.run(a[0], a[1])", [PIECES, gated])
    renders, screen = page.evaluate("window.renders"), page.evaluate("window.screen()")
    page.close()
    return renders, screen


with sync_playwright() as p:
    for engine in ("chromium", "webkit"):
        print(f"[{engine}] the Codex frames, piece by piece")
        browser = getattr(p, engine).launch()
        before, scr0 = run(browser, False)
        after, scr1 = run(browser, True)
        browser.close()
        mid0, mid1 = sum(1 for x in before if x), sum(1 for x in after if x)
        print(f"    without the gate: {len(before)} renders, {mid0} inside an open frame; with it: {len(after)} renders, {mid1} inside")
        check("without the gate (the page before), xterm draws half frames: renders inside an open frame", mid0 > 0, before)
        check("with the gate, no render lands inside an open frame", mid1 == 0, after)
        check("…and the picture at the end is the same (the draft line, its cursor)", scr0 == scr1 and "> draft text" in scr1 and scr1.endswith("|12,26"), (scr0[-80:], scr1[-80:]))

print(f"\n{'FAIL' if fails else 'ALL PASS'}" + (f" ({fails})" if fails else ""))
sys.exit(1 if fails else 0)
