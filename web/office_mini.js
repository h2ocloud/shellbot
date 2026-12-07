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
 */
(function (root) {
  'use strict';
  const doc = root.document;
  if (!doc) return;
  const host = () => root.__sfHost || null;
  const api = () => (root.pywebview && root.pywebview.api) || null;
  const t = (en, zh) => (root.SFJa ? root.SFJa.pair(en, zh) : en);
  const NAP_MS = 10 * 60 * 1000;            // an idle tab that has printed nothing for this long dozes
  const STATES = { working: ['Working', '在忙'], decision: ['Waiting on you', '等你決定'], stuck: ['Stuck', '卡住了'],
                   done: ['Done', '做完了'], idle: ['Idle', '閒著'], asleep: ['Dozing', '打盹中'] };
  const wordOf = st => { const w = STATES[st] || STATES.idle; return t(w[0], w[1]); };

  let el = null, sig = '', theme = 'night', themeAsked = false, napTimer = 0, napMs = NAP_MS, shown = false;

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

  // Who sits in the corner: the active tab's bot or intern, with the face the sidebar draws; null when it has no desk.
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
    doc.addEventListener('visibilitychange', onVisible);
    doc.addEventListener('sf-office-theme', e => { theme = String((e && e.detail) || 'night'); if (el) el.setAttribute('data-theme', theme); });
    doc.addEventListener('sf-lang', () => sync(true));
    onVisible();
    return true;
  }
  // The window hidden: nothing moves (body.sf-still does it too; this one does not wait for its 2 s check)
  function onVisible() { if (el) el.classList.toggle('om-paused', !!doc.hidden); }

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
    const [a, b, c = ''] = t('{}: {}. Open the office at its desk', '{}：{}。打開辦公室，看它的位子').split('{}');   // not replace(): a name may hold $& or {}
    const label = a + w.name + (b == null ? '' : b) + wordOf(w.state) + c;
    el.setAttribute('aria-label', label);
    el.title = label;
    el.hidden = false;
  }
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // Redraw from what the page holds. Cheap when nothing changed (one comparison of strings), so it may be called freely.
  function sync(force) {
    if (!cfgOn()) { hide(); return; }
    const w = who();
    if (!w || !mount()) { hide(); return; }
    if (force) sig = '';
    if (!themeAsked && root.SFOffice && root.SFOffice.themeId) {      // once: the office's style from office.json (the same call Settings → Office makes)
      themeAsked = true;
      root.SFOffice.themeId().then(id => { if (id && id !== theme) { theme = id; sig = ''; sync(); } }).catch(() => {});
    }
    render(w);
    if (napTimer) { clearTimeout(napTimer); napTimer = 0; }
    if (w.state === 'idle' && w.s._lastOutputTs > 0) {                // dozes off when the quiet time is up: one timeout, not a poll
      napTimer = setTimeout(() => { napTimer = 0; sync(); }, Math.max(1000, napMs - (Date.now() - w.s._lastOutputTs) + 300));
    }
  }

  function open(e) {
    if (e) { e.preventDefault(); e.stopPropagation(); }
    const w = who(), O = root.SFOffice;
    if (!w || !O || !O.open) return;
    O.open({ focus: w.key });
  }

  // ── the switch (Settings → Office) ───────────────────────────────────────
  function injectSettings() {
    const box = doc.getElementById('sx-office');
    if (!box) return;
    let row = doc.getElementById('sfo-mini');
    if (!row) {
      row = doc.createElement('div');
      row.id = 'sfo-mini'; row.className = 'sx-row';
      row.innerHTML = '<div class="sx-txt"><div class="sx-label"></div><div class="sx-hint"></div></div>' +
        '<div class="sx-ctl"><button type="button" class="toggle-switch" id="setting-office-mini" role="switch" data-guide="office-mini"></button></div>';
      const after = doc.getElementById('sfo-setting');
      if (after && after.parentNode === box) after.after(row); else box.appendChild(row);
      row.querySelector('button').addEventListener('click', async function () {
        const H = host(), c = H && H.cfg && H.cfg(), a = api();
        if (!c) return;
        c.settings = c.settings || {};
        c.settings.office_mini = c.settings.office_mini === false;       // absent = on
        injectSettings();
        sync(true);                                                      // gone (or back) at once, no restart
        try { if (a) await a.save_settings(JSON.stringify(c.settings)); } catch (_) { /* the page keeps it; the next save carries it */ }
      });
    }
    const H = host(), c = H && H.cfg && H.cfg(), on = !(c && c.settings && c.settings.office_mini === false);
    row.querySelector('.sx-label').textContent = t('A small office in the terminal\'s corner', '終端機右下角的小辦公室');
    row.querySelector('.sx-hint').textContent = t(
      'While the office is on, the bottom-right corner of the terminal shows this tab\'s bot at its desk: typing while it works, a red question mark when it waits on you, a tick when it is done. Click it to open the office at that bot. Tabs that are plain terminals show nothing.',
      '辦公室開著時，終端機右下角會有一個小畫面，顯示這個分頁的 bot 坐在位子上：在忙就打字，等你決定就冒出紅色問號，做完就打勾。點它會打開辦公室、直接帶你到那個 bot。只是終端機的分頁不會顯示。');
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
