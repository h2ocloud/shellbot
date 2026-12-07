(function (root) {
  'use strict';
  const doc = root && root.document;
  if (!doc) return;
  let idleMs = 60000;
  let lastInput = Date.now();
  let lastPress = 0;
  let still = false;
  const wakers = [];

  function why() {
    if (doc.hidden) return 'hidden';
    if (doc.hasFocus && !doc.hasFocus() && Date.now() - lastPress > 30000) return 'blurred';
    return Date.now() - lastInput > idleMs ? 'idle' : '';
  }
  function update() {
    const reason = why(), now = !!reason;
    if (now === still) return;
    still = now;
    if (doc.body) doc.body.classList.toggle('sf-still', still);
    try { root.pywebview.api.js_debug('quiet', still ? `still (${reason})` : 'awake'); } catch (_) {}
    if (!still) wakers.forEach(fn => { try { fn(); } catch (_) {} });
  }
  const touch = () => { lastInput = Date.now(); if (still) update(); };
  const press = () => { lastPress = Date.now(); touch(); };
  ['pointermove', 'wheel', 'compositionstart']
    .forEach(ev => root.addEventListener(ev, touch, { capture: true, passive: true }));
  ['keydown', 'pointerdown'].forEach(ev => root.addEventListener(ev, press, { capture: true, passive: true }));
  root.addEventListener('focus', () => { lastInput = Date.now(); update(); });
  root.addEventListener('blur', () => { lastPress = 0; setTimeout(update, 0); });
  doc.addEventListener('visibilitychange', update);
  setInterval(update, 2000);

  const css = doc.createElement('style');
  css.textContent = 'body.sf-still *, body.sf-still *::before, body.sf-still *::after { animation-play-state: paused !important; }' +
    ' body.sf-still #btn-mic.rec { animation-play-state: running !important; }';
  (doc.head || doc.documentElement).appendChild(css);

  function slow(fn, stillMs) {
    let last = 0;
    return function () {
      const now = Date.now();
      if (still && now - last < stillMs) return undefined;
      last = now;
      return fn.apply(this, arguments);
    };
  }

  root.SFQuiet = {
    still: () => still, why, slow,
    onWake: fn => { wakers.push(fn); },
    setIdleMs: ms => { idleMs = ms; update(); },
  };
})(typeof window !== 'undefined' ? window : null);
