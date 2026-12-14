/* The little office in the terminal's bottom-right corner (settings.office_mini, on by default while settings.experimental_office is on).
 *
 * The active tab's bot (or AI tab that is not a bot: the office's intern) at its desk, alive: its face (SFBots.face, the sidebar's),
 * a small desk and monitor in the office's colours (the style of office.json), and its state: working (the hands type), waiting on you
 * (a red question mark and the word), stuck, done, idle, asleep (a tab quiet for 10 minutes dozes). A click opens the office with that
 * person followed (SFOffice.open({focus})). The office's own rule decides who has a desk: a bot or an AI tab here; a plain terminal
 * and a paired computer's tab have none, so nothing shows.
 *
 * Nothing here reads Python on a timer and nothing loops in JavaScript. It redraws only when told to (sync()): by index.html when a
 * tab's light changes (the 400 ms loop that already runs, only on a change), when the active tab changes and when the sidebar is
 * drawn, by office.js when the switch changes, and by Settings. The motion is CSS (office_mini.css) and stops with the window.
 * The only timer is one setTimeout, set while the tab is idle, for the moment it dozes off.
 *
 * Keys: the button is focusable; Enter and Space open the office (web/termkeys.js lets them through to it, as it does not for
 * other buttons). A click on it never reaches the terminal under it.
 *
 * It can be dragged anywhere in the terminal pane ("it sits on the conversation in the corner"): a press that moves more than
 * DRAG_PX is a drag, and the click that ends it does not open the office. Where it was dropped is kept in the app's config
 * (settings.office_mini_pos: the pane corner it was dropped nearest and the distance from it, so a resize keeps it by that
 * corner; pywebview clears localStorage at every launch), and it is pulled back inside when the pane gets smaller. Settings →
 * Office puts it back in its corner. Without a saved place the CSS default stands (office_mini.css).
 */
(function (root) {
  'use strict';
  const doc = root.document;
  if (!doc) return;
  const host = () => root.__sfHost || null;
  const api = () => (root.pywebview && root.pywebview.api) || null;
  const t = (en, zh) => (root.SFJa ? root.SFJa.pair(en, zh) : en);
  const NAP_MS = 10 * 60 * 1000;
  const STATES = { working: ['Working', '在忙'], decision: ['Waiting on you', '等你決定'], stuck: ['Stuck', '卡住了'],
                   done: ['Done', '做完了'], idle: ['Idle', '閒著'], asleep: ['Dozing', '打盹中'] };
  const wordOf = st => { const w = STATES[st] || STATES.idle; return t(w[0], w[1]); };

  let el = null, sig = '', theme = 'night', themeAsked = false, napTimer = 0, napMs = NAP_MS, shown = false;
  const DRAG_PX = 4;
  let drag = null, dragged = false, draggedTimer = 0;

  const cfgOn = () => {
    const H = host(), c = H && H.cfg && H.cfg();
    return !!(c && c.settings && c.settings.experimental_office === true && c.settings.office_mini !== false);
  };
  const stateOf = (s, dot) => {
    const O = root.SFOffice;
    const st = O && O.tabState ? O.tabState(dot) : 'idle';
    if (st === 'idle' && s._lastOutputTs > 0 && Date.now() - s._lastOutputTs > napMs) return 'asleep';
    return st;
  };

  function who() {
    const H = host(), B = root.SFBots;
    if (!H || !B || !B.enabled || !B.enabled() || !B.kindOf || !B.face) return null;
    const sid = H.active && H.active(), s = sid && (H.sessions() || {})[sid];
    if (!s || s.isRemote) return null;
    let kind = '';
    try { kind = B.kindOf(sid); } catch (_) { return null; }
    if (kind !== 'bot' && kind !== 'temp') return null;
    let face = '';
    try { face = B.face(sid); } catch (_) { face = ''; }
    if (!face || face.indexOf('<svg') < 0) return null;
    const role = kind === 'bot' ? B.botOf(sid) : '', e = role && ((B.state && B.state().roster) || {})[role];
    const dot = s._dotClass || '';
    return { sid, s, dot, face, key: role ? 'b:' + role : 't:' + sid, name: String((e && e.label) || s.label || sid), state: stateOf(s, dot) };
  }

  function mount() {
    if (el) return true;
    const wrap = doc.getElementById('terminal-wrap');
    if (!wrap) return false;
    el = doc.createElement('button');
    el.id = 'omini'; el.type = 'button'; el.hidden = true; el.setAttribute('data-theme', theme);
    wrap.appendChild(el);
    el.addEventListener('click', open);
    el.addEventListener('pointerdown', onDown);
    el.addEventListener('pointermove', onMove);
    el.addEventListener('pointerup', onUp);
    el.addEventListener('pointercancel', onCancel);
    root.addEventListener('resize', place);
    if (root.ResizeObserver) { try { new root.ResizeObserver(() => place()).observe(wrap); } catch (_) { } }
    doc.addEventListener('visibilitychange', onVisible);
    doc.addEventListener('sf-office-theme', e => { theme = String((e && e.detail) || 'night'); if (el) el.setAttribute('data-theme', theme); });
    doc.addEventListener('sf-lang', () => sync(true));
    onVisible();
    return true;
  }
  function onVisible() { if (el) el.classList.toggle('om-paused', !!doc.hidden); }

  // ── where it sits: dragged by the person, kept in settings.office_mini_pos ──
  const settings = () => { const H = host(), c = H && H.cfg && H.cfg(); return (c && c.settings) || null; };
  const validPos = p => !!(p && typeof p === 'object' && (p.x === 'left' || p.x === 'right') && (p.y === 'top' || p.y === 'bottom') &&
                          Number.isFinite(p.dx) && Number.isFinite(p.dy));
  const savedPos = () => { const s = settings(); return s && validPos(s.office_mini_pos) ? s.office_mini_pos : null; };
  function box() {
    const wrap = el.parentNode;
    return { W: wrap.clientWidth, H: wrap.clientHeight, w: el.offsetWidth, h: el.offsetHeight };
  }
  const clamp = (v, max) => Math.min(Math.max(0, v), Math.max(0, max));
  function place() {
    if (!el || drag) return;
    const p = savedPos(), st = el.style;
    if (!p) { st.left = st.top = st.right = st.bottom = ''; return; }
    if (el.hidden) return;                                  // no size while hidden: placed when it shows (render)
    const b = box(), dx = clamp(p.dx, b.W - b.w) + 'px', dy = clamp(p.dy, b.H - b.h) + 'px';
    st.left = p.x === 'left' ? dx : 'auto'; st.right = p.x === 'right' ? dx : 'auto';
    st.top = p.y === 'top' ? dy : 'auto'; st.bottom = p.y === 'bottom' ? dy : 'auto';
  }
  function savePos(pos) {
    const s = settings(), a = api();
    if (!s) return;
    if (pos) s.office_mini_pos = pos; else delete s.office_mini_pos;
    try { if (a && a.save_settings) Promise.resolve(a.save_settings(JSON.stringify(s))).catch(() => { }); } catch (_) { }
  }
  function onDown(e) {
    if (e.button !== 0 || e.isPrimary === false) return;
    const wr = el.parentNode.getBoundingClientRect(), r = el.getBoundingClientRect(), cl = el.parentNode.clientLeft, ct = el.parentNode.clientTop;
    drag = { id: e.pointerId, x0: e.clientX, y0: e.clientY, l: r.left - wr.left - cl, t: r.top - wr.top - ct, moved: false };
    dragged = false;
    try { el.setPointerCapture(e.pointerId); } catch (_) { }   // a fast first move leaves the button: the moves still come here
  }
  function onMove(e) {
    if (!drag || e.pointerId !== drag.id) return;
    const ddx = e.clientX - drag.x0, ddy = e.clientY - drag.y0;
    if (!drag.moved) {
      if (Math.abs(ddx) < DRAG_PX && Math.abs(ddy) < DRAG_PX) return;
      drag.moved = true;
      el.classList.add('om-dragging');
    }
    e.preventDefault();
    const b = box(), st = el.style;
    st.left = clamp(drag.l + ddx, b.W - b.w) + 'px'; st.top = clamp(drag.t + ddy, b.H - b.h) + 'px';
    st.right = st.bottom = 'auto';
  }
  function onUp(e) {
    if (!drag || e.pointerId !== drag.id) return;
    const d = drag;
    drag = null;
    if (!d.moved) return;
    el.classList.remove('om-dragging');
    dragged = true;                                         // the click that ends a drag is not a click on it
    if (draggedTimer) clearTimeout(draggedTimer);
    draggedTimer = setTimeout(() => { draggedTimer = 0; dragged = false; }, 300);
    const b = box(), l = parseFloat(el.style.left) || 0, t2 = parseFloat(el.style.top) || 0;
    const x = l + b.w / 2 < b.W / 2 ? 'left' : 'right', y = t2 + b.h / 2 < b.H / 2 ? 'top' : 'bottom';
    savePos({ x, y, dx: Math.round(x === 'left' ? l : b.W - l - b.w), dy: Math.round(y === 'top' ? t2 : b.H - t2 - b.h) });
    place();
    injectSettings();
  }
  function onCancel(e) {
    if (!drag || e.pointerId !== drag.id) return;
    drag = null;
    el.classList.remove('om-dragging');
    place();
  }

  function hide() {
    if (napTimer) { clearTimeout(napTimer); napTimer = 0; }
    sig = ''; shown = false;
    if (el) el.hidden = true;
  }

  function render(w) {
    const face = w.face.replace(/--t:-?\d+ms/, '');
    const key = [w.sid, w.key, w.name, w.state, w.dot, face, theme, wordOf('idle')].join('|');
    if (key === sig && shown) return;
    sig = key; shown = true;
    const asleep = w.state === 'asleep';
    const cls = asleep ? '' : w.dot;
    const tick = root.SFIcons ? root.SFIcons.html('check') : '';
    el.setAttribute('data-st', w.state);
    el.setAttribute('data-theme', theme);
    el.innerHTML =
      '<span class="om-scene" aria-hidden="true">' +
      '<i class="om-floor"></i><i class="om-body"></i>' +
      `<span class="om-who"><span class="busy-dot ${cls}">${w.face}</span></span>` +
      '<i class="om-stand"></i><i class="om-mon"><i class="om-screen"><b class="om-ln a"></b><b class="om-ln b"></b><b class="om-ln c"></b></i></i>' +
      '<i class="om-desk"></i><i class="om-deskf"></i><i class="om-hand l"></i><i class="om-hand r"></i>' +
      `<b class="om-z z1">z</b><b class="om-z z2">z</b><b class="om-z z3">Z</b>` +
      `<span class="om-mark">${w.state === 'decision' ? '?' : w.state === 'done' ? tick : ''}</span>` +
      '</span>' +
      `<span class="om-cap">${esc(wordOf(w.state))}</span>`;
    const svg = el.querySelector('svg.sfb');
    if (svg) {
      if (asleep) svg.classList.add('om-asleep', 'is-asleep');
      const c = svg.style.getPropertyValue('--c');
      if (c) el.style.setProperty('--omc', c);
    }
    const [a, b, c = ''] = t('{}: {}. Open the office at its desk', '{}：{}。打開辦公室，看它的位子').split('{}');
    const label = a + w.name + (b == null ? '' : b) + wordOf(w.state) + c;
    el.setAttribute('aria-label', label);
    el.title = label + '\n' + t('Drag it to move it', '拖曳可以移動');
    el.hidden = false;
    place();
  }
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function sync(force) {
    if (!cfgOn()) { hide(); return; }
    const w = who();
    if (!w || !mount()) { hide(); return; }
    if (force) sig = '';
    if (!themeAsked && root.SFOffice && root.SFOffice.themeId) {
      themeAsked = true;
      root.SFOffice.themeId().then(id => { if (id && id !== theme) { theme = id; sig = ''; sync(); } }).catch(() => {});
    }
    render(w);
    if (napTimer) { clearTimeout(napTimer); napTimer = 0; }
    if (w.state === 'idle' && w.s._lastOutputTs > 0) {
      napTimer = setTimeout(() => { napTimer = 0; sync(); }, Math.max(1000, napMs - (Date.now() - w.s._lastOutputTs) + 300));
    }
  }

  function open(e) {
    if (e) { e.preventDefault(); e.stopPropagation(); }
    if (dragged) { dragged = false; return; }
    const w = who(), O = root.SFOffice;
    if (!w || !O || !O.open) return;
    O.open({ focus: w.key });
  }

  function injectSettings() {
    const box = doc.getElementById('sx-office');
    if (!box) return;
    let row = doc.getElementById('sfo-mini');
    if (!row) {
      row = doc.createElement('div');
      row.id = 'sfo-mini'; row.className = 'sx-row';
      row.innerHTML = '<div class="sx-txt"><div class="sx-label"></div><div class="sx-hint"></div>' +
        '<button type="button" class="btn btn-ghost" id="setting-office-mini-reset" hidden></button></div>' +
        '<div class="sx-ctl"><button type="button" class="toggle-switch" id="setting-office-mini" role="switch" data-guide="office-mini"></button></div>';
      const after = doc.getElementById('sfo-setting');
      if (after && after.parentNode === box) after.after(row); else box.appendChild(row);
      row.querySelector('#setting-office-mini').addEventListener('click', async function () {
        const H = host(), c = H && H.cfg && H.cfg(), a = api();
        if (!c) return;
        c.settings = c.settings || {};
        c.settings.office_mini = c.settings.office_mini === false;
        injectSettings();
        sync(true);
        try { if (a) await a.save_settings(JSON.stringify(c.settings)); } catch (_) { }
      });
      row.querySelector('#setting-office-mini-reset').addEventListener('click', () => { savePos(null); place(); injectSettings(); });
    }
    const H = host(), c = H && H.cfg && H.cfg(), on = !(c && c.settings && c.settings.office_mini === false);
    row.querySelector('.sx-label').textContent = t('A small office in the terminal\'s corner', '終端機右下角的小辦公室');
    const reset = row.querySelector('#setting-office-mini-reset');
    reset.textContent = t('Put it back in the corner', '放回右下角');
    reset.hidden = !savedPos();
    row.querySelector('.sx-hint').textContent = t(
      'While the office is on, the bottom-right corner of the terminal shows this tab\'s bot at its desk: typing while it works, a red question mark when it waits on you, a tick when it is done. Click it to open the office at that bot; drag it anywhere in the terminal if it covers the conversation. Tabs that are plain terminals show nothing.',
      '辦公室開著時，終端機右下角會有一個小畫面，顯示這個分頁的 bot 坐在位子上：在忙就打字，等你決定就冒出紅色問號，做完就打勾。點它會打開辦公室、直接帶你到那個 bot；擋到對話的話，可以把它拖到終端機裡的任何地方。只是終端機的分頁不會顯示。');
    const sw = row.querySelector('.toggle-switch');
    sw.classList.toggle('on', on);
    sw.setAttribute('aria-checked', String(on));
    sw.setAttribute('aria-label', row.querySelector('.sx-label').textContent);
  }

  function boot(tries) {
    const H = host();
    if (!H || !H.cfg() || !doc.getElementById('terminal-wrap')) { if (tries < 240) setTimeout(() => boot(tries + 1), 250); return; }
    injectSettings();
    sync();
    const s = doc.getElementById('btn-settings');
    if (s) s.addEventListener('click', () => setTimeout(injectSettings, 0));
  }

  root.SFOfficeMini = { sync, open, who, isShown: () => !!(el && !el.hidden), state: () => (el && !el.hidden ? el.getAttribute('data-st') : ''),
                        napAfter: ms => { napMs = ms > 0 ? ms : NAP_MS; sync(true); } };
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', () => boot(0));
  else boot(0);
})(typeof window !== 'undefined' ? window : globalThis);
