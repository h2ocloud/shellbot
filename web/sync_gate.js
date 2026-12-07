(function (root) {
  'use strict';
  const ON = '\x1b[?2026h', OFF = '\x1b[?2026l';
  const HOLD_MS = 100;
  const TAIL_MS = 16;

  function partial(s) {
    for (let n = Math.min(ON.length - 1, s.length); n > 0; n--) {
      if (ON.startsWith(s.slice(s.length - n))) return n;
    }
    return 0;
  }

  function split(held, data) {
    const buf = (held || '') + (data || '');
    const off = buf.lastIndexOf(OFF);
    const on = buf.indexOf(ON, off === -1 ? 0 : off + OFF.length);
    if (on !== -1) return { out: buf.slice(0, on), hold: buf.slice(on) };
    const n = partial(buf);
    return { out: buf.slice(0, buf.length - n), hold: buf.slice(buf.length - n) };
  }

  function create(write, opts) {
    const o = opts || {};
    const holdMs = o.holdMs != null ? o.holdMs : HOLD_MS;
    const setT = o.setTimer || ((fn, ms) => setTimeout(fn, ms));
    const clearT = o.clearTimer || (t => clearTimeout(t));
    let held = '', timer = null, kind = '';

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
