/**
 * web/sync_gate.js: synchronized output (DEC 2026) for xterm.js 5.5. Pure logic, no browser; a fake clock.
 *
 * The replay is the order Codex 0.159's frames came through Windows ConPTY (pywinpty 3.0.3), piece by piece,
 * measured on a Windows machine: each frame arrived as two to four pushes about 1.5 ms apart.
 *
 * Run: node tests_sync_gate.js
 */
const G = require('./web/sync_gate.js');

let fails = 0, passes = 0;
function check(name, ok, detail) {
  if (ok) { passes++; console.log('  [PASS] ' + name); }
  else { fails++; console.log('  [FAIL] ' + name + (detail !== undefined ? '  ' + JSON.stringify(detail) : '')); }
}

function rig(holdMs) {
  const writes = [], timers = [];
  let now = 0;
  const gate = G.create(t => writes.push(t), {
    holdMs,
    setTimer: (fn, ms) => { const t = { fn, at: now + ms, live: true }; timers.push(t); return t; },
    clearTimer: t => { if (t) t.live = false; },
  });
  const tick = ms => {
    now += ms;
    for (const t of timers.slice()) if (t.live && t.at <= now) { t.live = false; t.fn(); }
  };
  return { gate, writes, tick, live: () => timers.filter(t => t.live).length };
}
const ON = '\x1b[?2026h', OFF = '\x1b[?2026l';

console.log('1. text outside a frame goes straight through');
{
  const r = rig();
  r.gate.write('hello\r\n');
  check('plain text is written at once, in one call', r.writes.length === 1 && r.writes[0] === 'hello\r\n', r.writes);
  check('…and nothing is held, no timer', r.gate.pending() === '' && r.live() === 0);
  r.gate.write(ON + 'frame' + OFF);
  check('a whole frame in one push is written at once', r.writes.length === 2 && r.writes[1] === ON + 'frame' + OFF, r.writes);
}

console.log('2. the replay: Codex frames through ConPTY, in their pieces');
{
  const r = rig();
  const pieces = [
    '\x1b[?2004h', '\x1b[?1004l\x1b[?1004h',
    ON + '\x1b[?25l', '\x1b[?1049h\x1b[?1007l', '\x1b[?25l', '\x1b[1;1H', '\x1b[J',
    ON + '\x1b[?25l', '\x1b[2;3H>_ OpenAI Codex\x1b[27;3HAsk Codex to do anything', '\x1b[?25h' + OFF + OFF,
    ON + '\x1b[39m\x1b[49m\x1b[0m\x1b[27;3H', '\x1b[?25h' + OFF,
    ON + '\x1b[39m\x1b[49m\x1b[0m\x1b[27;3H', '\x1b[?25h', OFF,
  ];
  const seen = [];
  for (const p of pieces) { r.gate.write(p); seen.push(r.writes.length); r.tick(1.5); }
  check('the two marks of mode set before any frame go straight through', r.writes[0] === '\x1b[?2004h' && r.writes[1] === '\x1b[?1004l\x1b[?1004h', r.writes.slice(0, 2));
  const frames = r.writes.slice(2);
  check('every frame reached the writer whole: it starts with the opening mark and ends with a closing one',
        frames.every(f => f.startsWith(ON) && f.endsWith(OFF)), frames);
  check('the drawing and the cursor shown again arrive in the same write (no half frame, no cursor left away from the box)',
        frames.some(f => f.includes('Ask Codex to do anything') && f.includes('\x1b[27;3H') && f.includes('\x1b[?25h')), frames);
  check('a frame split in three is written once', frames[frames.length - 1] === ON + '\x1b[39m\x1b[49m\x1b[0m\x1b[27;3H\x1b[?25h' + OFF, frames[frames.length - 1]);
  check('nothing left held at the end, no timer', r.gate.pending() === '' && r.live() === 0, r.gate.pending());
  check('the first frame, opened and reopened before it closed, still came out once it closed', frames[0].includes('\x1b[1;1H') && frames[0].includes('>_ OpenAI Codex'), frames[0]);
}

console.log('3. what comes before a frame is not held back');
{
  const r = rig();
  r.gate.write('line before\r\n' + ON + 'half');
  check('the text before the opening mark is written now', r.writes.length === 1 && r.writes[0] === 'line before\r\n', r.writes);
  check('…the open frame is held', r.gate.pending() === ON + 'half');
  r.gate.write(' rest' + OFF + 'after');
  check('closing writes the frame and what follows in one call', r.writes.length === 2 && r.writes[1] === ON + 'half rest' + OFF + 'after', r.writes);
}

console.log('4. a frame that never closes is written after the hold');
{
  const r = rig(100);
  r.gate.write(ON + 'never closed');
  r.tick(99);
  check('within 100 ms it waits', r.writes.length === 0);
  r.tick(2);
  check('at 100 ms it is written as it is', r.writes.length === 1 && r.writes[0] === ON + 'never closed', r.writes);
  r.gate.write('next output');
  check('…and later output is not held because of it', r.writes.length === 2 && r.writes[1] === 'next output', r.writes);
  r.gate.write(ON + 'a');
  r.tick(60);
  r.gate.write('b');
  r.tick(60);
  check('more of an open frame does not stretch the wait past its time from the last piece by much (written within two holds)', r.writes.length === 3, r.writes);
}

console.log('5. a mark cut across two pushes');
{
  const r = rig();
  r.gate.write('text\x1b[?20');
  check('the start of a possible mark at the end is kept back; the text before it is written', r.writes.length === 1 && r.writes[0] === 'text' && r.gate.pending() === '\x1b[?20', [r.writes, r.gate.pending()]);
  r.gate.write('26hdraw');
  check('…it was an opening mark: the frame is held', r.writes.length === 1 && r.gate.pending() === ON + 'draw');
  r.gate.write(OFF);
  check('…and written whole on its close', r.writes[1] === ON + 'draw' + OFF, r.writes);
  r.gate.write('a\x1b');
  r.tick(16);
  check('a lone Esc at the very end is written within about a frame (16 ms)', r.writes[2] === 'a' && r.writes[3] === '\x1b', r.writes);
  r.gate.write('x\x1b[?2026lz');
  check('a closing mark with no frame open is just text', r.writes[r.writes.length - 1] === 'x\x1b[?2026lz', r.writes);
}

console.log('6. flush');
{
  const r = rig();
  r.gate.write(ON + 'held');
  r.gate.flush();
  check('flush writes what is held at once and clears the timer', r.writes[0] === ON + 'held' && r.gate.pending() === '' && r.live() === 0, r.writes);
  r.gate.flush();
  check('flushing again writes nothing', r.writes.length === 1);
}

console.log('7. split, the rule itself');
check('two frames, the second open: the first goes out whole', JSON.stringify(G.split('', ON + 'a' + OFF + ON + 'b')) === JSON.stringify({ out: ON + 'a' + OFF, hold: ON + 'b' }));
check('no marks: all out', JSON.stringify(G.split('', 'abc')) === JSON.stringify({ out: 'abc', hold: '' }));
check('held text joins the new', JSON.stringify(G.split(ON + 'a', 'b' + OFF)) === JSON.stringify({ out: ON + 'ab' + OFF, hold: '' }));

console.log(`\nResults: ${passes} passed, ${fails} failed`);
process.exit(fails ? 1 : 0);
