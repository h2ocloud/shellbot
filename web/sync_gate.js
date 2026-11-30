/* Whole frames into the terminal: synchronized output (DEC mode 2026) for xterm.js 5.5, which does not know it.
 *
 * A full-screen program (Codex is one) wraps each redraw in CSI ? 2026 h … CSI ? 2026 l: "show this as one
 * picture". Measured on Windows (Codex 0.159, pywinpty 3.0.3): ConPTY passes the two marks through but hands one
 * frame over in several reads about 1.5 ms apart (the opening mark and a hidden cursor, the drawing, then the
 * cursor shown again and the closing mark); while typing, every one of 11 keystroke frames came split. Each read can
 * reach the page as its own push, and xterm.js 5.5 ignores the marks and draws whatever it has at its next animation
 * frame, so a half-drawn frame, with the cursor away from the input box, can show. (Reported: on Windows the area
 * around Codex's input box shakes. Whether this is all of it is checked on that machine.)
 *
 * The gate holds what follows an opening mark until its closing mark arrives, then writes the frame in one call;
 * text outside a frame goes straight through. A frame not closed within HOLD_MS is written as it is, so a program
 * that forgets to close one costs at most that delay once. Only the explicit marks count: hiding the cursor is not
 * taken as a frame (some programs keep it hidden for minutes, and every write would wait).
 *
 *   SFSyncGate.create(write, opts) -> {write(data), flush(), pending()}
 *     write(text): the real writer (term.write and what goes with it); opts.holdMs, opts.setTimer/clearTimer (tests).
 *   SFSyncGate.split(held, data) -> {out, hold}: the pure rule (tests).
 */
(function (root) {
  'use strict';
  const ON = '\x1b[?2026h', OFF = '\x1b[?2026l';
  const HOLD_MS = 100;          // an open frame waits at most this long
  const TAIL_MS = 16;           // a possible start of a mark at the very end of a push: about one frame

  // The length of the end of `s` that could be the start of an opening mark cut across two pushes ('\x1b', '\x1b[?20', …).
  function partial(s) {
    for (let n = Math.min(ON.length - 1, s.length); n > 0; n--) {
      if (ON.startsWith(s.slice(s.length - n))) return n;
    }
    return 0;
  }

  // What to write now and what to keep, given what was kept before and what came in. The mode is a switch, not a
  // bracket: a second opening mark before the close changes nothing (Codex sends on, on, off, off), so an open frame
  // starts at the first opening mark after the last closing one.
  function split(held, data) {
    const buf = (held || '') + (data || '');
    const off = buf.lastIndexOf(OFF);
    const on = buf.indexOf(ON, off === -1 ? 0 : off + OFF.length);
    if (on !== -1) return { out: buf.slice(0, on), hold: buf.slice(on) };   // a frame still open: keep it from its first mark
    const n = partial(buf);
    return { out: buf.slice(0, buf.length - n), hold: buf.slice(buf.length - n) };
  }

  function create(write, opts) {
    const o = opts || {};
    const holdMs = o.holdMs != null ? o.holdMs : HOLD_MS;
    const setT = o.setTimer || ((fn, ms) => setTimeout(fn, ms));
    const clearT = o.clearTimer || (t => clearTimeout(t));
    let held = '', timer = null, kind = '';

    // The wait runs from when a frame opened (or a tail was kept), not from its latest piece: a frame that keeps
    // coming and never closes is still written within holdMs.
    function arm(released) {
      const want = !held ? '' : held.startsWith(ON) ? 'frame' : 'tail';
      if (timer !== null && (released || want !== kind)) { clearT(timer); timer = null; }
      kind = want;
      if (!want || timer !== null) return;
      timer = setT(() => { timer = null; kind = ''; flush(); }, want === 'frame' ? holdMs : TAIL_MS);
    }
    function flush() {
      if (timer !== null) { clearT(timer); timer = null; }
      kind = '';
      const out = held; held = '';
      if (out) write(out);
    }
    return {
      write(data) {
        if (!data) return;
        const r = split(held, data);
        held = r.hold;
        if (r.out) write(r.out);
        arm(!!r.out);
      },
      flush,
      pending: () => held,
    };
  }

  const api = { create, split, ON, OFF, HOLD_MS, TAIL_MS };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.SFSyncGate = api;
})(typeof window !== 'undefined' ? window : null);
