(function () {
  'use strict';

  const host = () => window.__sfHost || null;
  const isZh = () => {
    const h = host();
    const l = (h && h.lang && h.lang()) || navigator.language || '';
    return /^zh/i.test(l);
  };
  const t = (en, zh) => SFJa.pair(en, zh);
  const pick = (o) => SFJa.pairPick(o);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
    c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const rich = (s) => esc(s).replace(/`([^`]+)`/g, '<code>$1</code>');
  const api = () => (window.pywebview && window.pywebview.api) || null;

  let data = null;
  let layer = null;
  let openedSettings = false;

  const vt = (v) => (String(v || '').match(/\d+/g) || ['0']).slice(0, 3).map(Number);
  const newer = (a, b) => {
    const x = vt(a), y = vt(b);
    for (let i = 0; i < 3; i++) { if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0); }
    return false;
  };
  const isNew = (f) => !!(data && data.state.seen && newer(f.since, data.state.seen));
  const byId = (id) => (data ? data.features.find(f => f.id === id) : null);

  function visible(el) {
    if (!el || !el.getClientRects().length) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
  }
  function onScreen(el) {
    const r = el.getBoundingClientRect();
    return r.bottom > 4 && r.right > 4 && r.top < innerHeight - 4 && r.left < innerWidth - 4;
  }
  function reach(id, ms) {
    return new Promise(done => {
      const end = Date.now() + ms;
      const look = () => {
        const el = anchor(id);
        if (el) {
          try { el.scrollIntoView({ block: 'nearest', inline: 'nearest' }); } catch (_) {}
          if (onScreen(el)) { done(el); return; }
        }
        if (Date.now() > end) { done(null); return; }
        setTimeout(look, 60);
      };
      look();
    });
  }
  function anchor(id) {
    return Array.from(document.querySelectorAll(`[data-guide="${id}"]`)).find(visible) || null;
  }
  function settingsOpen() {
    const m = document.getElementById('modal-settings');
    return !!(m && m.classList.contains('open'));
  }
  async function reveal(f) {
    if (f.open === 'external:local-dot') {          // the panel of an existing local Dot role; sends nothing
      const sidebar = document.getElementById('sidebar');
      if (sidebar?.classList.contains('collapsed')) document.getElementById('btn-sidebar')?.click();
      await window.SFBots?.openGuideDot('local-dot');
      return;
    }
    const m = /^settings:([a-z]+)$/.exec(f.open || '');
    if (!m) return;
    if (!settingsOpen()) {
      const b = document.getElementById('btn-settings');
      if (b) { b.click(); openedSettings = true; }
    }
    const tab = document.querySelector(`#modal-settings .settings-tab[data-tab="${m[1]}"]`);
    if (tab && !tab.classList.contains('active')) tab.click();
  }
  function unreveal() {
    if (openedSettings && settingsOpen()) {
      const c = document.getElementById('btn-close-settings');
      if (c) c.click();
    }
    openedSettings = false;
  }

  let lingerTimer = 0;
  function linger(el) {
    document.querySelectorAll('.sfg-linger').forEach(x => x.classList.remove('sfg-linger'));
    clearTimeout(lingerTimer);
    if (!el || !el.isConnected || !visible(el) || !onScreen(el)) return;
    el.classList.add('sfg-linger');
    lingerTimer = setTimeout(() => el.classList.remove('sfg-linger'), 3000);
  }
  // With Settings left open the focus must not fall back to the terminal under it (Esc and keys would reach the
  function focusInSettings(el) {
    if (!settingsOpen()) return;
    const ok = el && el.isConnected && el.matches('input:not([disabled]), button:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]');
    const to = ok ? el : document.querySelector('#modal-settings .settings-tab.active');
    if (to) setTimeout(() => { try { if (to.isConnected) to.focus({ preventScroll: true }); } catch (e) { } }, 0);
  }

  function clear() {
    if (!layer) return;
    layer.root.remove();
    window.removeEventListener('resize', layer.place);
    document.removeEventListener('keydown', layer.keys, true);
    layer = null;
  }

  function show(f, el, step, buttons, onEsc) {
    clear();
    const root = document.createElement('div');
    root.className = 'sfg-layer';
    root.innerHTML = `<div class="sfg-spot${el ? '' : ' none'}"></div>` +
      `<div class="sfg-card" role="dialog" aria-label="${esc(pick(f.title))}">` +
      `<div class="sfg-title">${esc(pick(f.title))}${f.on === false ? `<span class="sfg-chip off">${t('off', '未開啟')}</span>` : ''}</div>` +
      `<div class="sfg-body">${rich(pick(f.body))}</div>` +
      (f.on === false ? `<div class="sfg-hint">${t('Turn it on with its switch here.', '用這裡的開關打開。')}</div>` : '') +
      `<div class="sfg-foot"><span class="sfg-step">${esc(step || '')}</span><span class="sfg-acts"></span></div></div>`;
    const acts = root.querySelector('.sfg-acts');
    buttons.forEach(b => {
      const btn = document.createElement('button');
      btn.className = 'sfg-btn' + (b.primary ? ' primary' : '');
      btn.textContent = b.label;
      btn.addEventListener('click', (e) => { e.stopPropagation(); b.run(); });
      acts.appendChild(btn);
    });
    document.body.appendChild(root);
    const spot = root.querySelector('.sfg-spot'), card = root.querySelector('.sfg-card');
    const place = () => {
      const vw = window.innerWidth, vh = window.innerHeight, pad = 6, gap = 12, m = 12;
      const cw = Math.min(340, vw - 2 * m);
      card.style.width = cw + 'px';
      if (!el || !visible(el) || !onScreen(el)) {
        card.style.left = Math.max(m, (vw - cw) / 2) + 'px';
        card.style.top = Math.max(m, (vh - card.offsetHeight) / 2) + 'px';
        return;
      }
      const r = el.getBoundingClientRect();
      Object.assign(spot.style, { left: (r.left - pad) + 'px', top: (r.top - pad) + 'px',
                                  width: (r.width + 2 * pad) + 'px', height: (r.height + 2 * pad) + 'px' });
      const ch = card.offsetHeight;
      let top = r.bottom + pad + gap;
      if (top + ch > vh - m) top = r.top - pad - gap - ch;
      if (top < m) top = Math.min(vh - m - ch, Math.max(m, r.top));
      let left = r.left + r.width / 2 - cw / 2;
      if (top === Math.min(vh - m - ch, Math.max(m, r.top)) && r.right + gap + cw < vw - m) left = r.right + gap;
      card.style.left = Math.max(m, Math.min(left, vw - cw - m)) + 'px';
      card.style.top = top + 'px';
    };
    const keys = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onEsc(); }
      else if (e.key === 'ArrowRight' || e.key === 'Enter') { const p = buttons.find(b => b.primary); if (p) { e.preventDefault(); e.stopPropagation(); p.run(); } }
      else if (e.key === 'ArrowLeft') { const b = buttons.find(x => x.back); if (b) { e.preventDefault(); e.stopPropagation(); b.run(); } }
    };
    layer = { root, place, keys };
    place();
    window.addEventListener('resize', place);
    document.addEventListener('keydown', keys, true);
    const primary = acts.querySelector('.sfg-btn.primary');
    if (primary) primary.focus();
  }

  function mark(args) {
    const a = api();
    if (!a || !a.guide_mark) return Promise.resolve(null);
    return a.guide_mark(args.tour || '', !!args.seen).then(r => {
      try { const o = JSON.parse(r); if (o && o.state && data) data.state = o.state; } catch (e) { }
      badge();
      return r;
    }).catch(() => null);
  }

  function tour(name) {
    if (!data) return;
    const h = host();
    const sb = document.getElementById('sidebar');
    if (sb && sb.classList.contains('collapsed') && !tour._opening) {
      const b = document.getElementById('btn-sidebar');
      if (b) { b.click(); tour._opening = true; setTimeout(() => { tour._opening = false; tour(name); }, 350); return; }
    }
    const noTab = () => { const s = h && h.sessions ? h.sessions() : null; return !!s && !Object.keys(s).length; };
    const launcher = (open) => {
      const m = document.getElementById('modal-new');
      if (!m || m.classList.contains('open') === open) return;
      if (open) { const b = document.getElementById('btn-new-tab'); if (b) b.click(); }
      else if (h && h.closeModal) h.closeModal();
    };
    const steps = ((data.tours && data.tours[name]) || []).map(byId)
      .filter(f => f && (f.open || anchor(f.id) || (f.id === 'new-tab' && noTab())));
    let i = 0, turn = 0, cur = null;
    const busy = () => { if (layer) layer.root.classList.add('sfg-busy'); };
    const end = () => {
      turn++;
      clear();
      const el = cur; cur = null;
      if (noTab()) { unreveal(); launcher(true); }
      else { openedSettings = false; linger(el); focusInSettings(el); }
      mark({ tour: 'done', seen: true });
    };
    // the screen is never left dimmed without a card (reported: "1 / 8", then a dark screen after 5).
    const go = async (dir) => {
      const mine = ++turn;
      while (i >= 0 && i < steps.length) {
        const f = steps[i];
        if (noTab()) launcher(f.id === 'new-tab');
        if (f.open) await reveal(f); else unreveal();
        const el = await reach(f.id, f.open ? 1500 : 600);
        if (mine !== turn) return;
        if (!el) {
          steps.splice(i, 1);
          if (dir < 0) i--;
          continue;
        }
        const at = i, last = at === steps.length - 1;
        cur = el;
        show(f, el, `${at + 1} / ${steps.length}`, [
          { label: t('Skip', '略過'), run: end },
          ...(at > 0 ? [{ label: t('Back', '上一步'), back: true, run: () => { busy(); i = at - 1; go(-1); } }] : []),
          { label: last ? t('Done', '完成') : t('Next', '下一步'), primary: true,
            run: () => { if (last) end(); else { busy(); i = at + 1; go(1); } } },
        ], end);
        return;
      }
      if (dir < 0 && steps.length) { i = 0; go(1); return; }
      end();
    };
    go(1);
  }

  async function point(id) {
    const f = byId(id);
    if (!f) return;
    const back = help ? helpBack : document.activeElement;
    closeHelp();
    await reveal(f);
    const external = /^external:/.test(f.open || '');
    const el = external ? await reach(f.id, 1500) : null;
    const run = () => {
      const target = external ? el : anchor(f.id);
      const done = () => {
        clear();
        if (settingsOpen() && /^settings:/.test(f.open || '')) { openedSettings = false; linger(target); focusInSettings(target); }
        else { unreveal(); linger(target); refocusLater(back); }
      };
      // No local Dot role on this Mac: say so instead of pointing at nothing.
      const card = !target && external ? {...f, body: {
        en: 'No local Dot mailbox is set up on this Mac. Add an external bot with the webhook shellbot://dot-local first.',
        zh: '這台 Mac 還沒設定 Dot 本機收件匣。請先新增一個外部 bot，Webhook 填 shellbot://dot-local。',
      }} : f;
      show(card, target, '', [{ label: t('Got it', '知道了'), primary: true, run: done }], done);
    };
    if (external) run(); else setTimeout(run, f.open ? 120 : 0);
  }

  let help = null, helpBack = null;
  function helpKeys(e) {
    if (e.key !== 'Escape' || e.isComposing || !help || layer) return;
    e.preventDefault(); e.stopPropagation(); closeHelp(true);
  }
  function closeHelp(refocus) {
    if (!help) return;
    help.remove(); help = null;
    document.removeEventListener('keydown', helpKeys, true);
    const back = helpBack; helpBack = null;
    if (refocus) refocusLater(back);
  }
  function refocusLater(el) {
    if (el && el.isConnected) setTimeout(() => { try { if (el.isConnected) el.focus({ preventScroll: true }); } catch (e) { } }, 0);
  }
  function openHelp() {
    if (!data) { load().then(() => data && openHelp()); return; }
    closeHelp();
    const fresh = data.features.filter(isNew);
    const row = (f) => `<div class="sfg-row" data-id="${esc(f.id)}">` +
      `<div class="sfg-row-head"><span class="sfg-row-title">${esc(pick(f.title))}</span>` +
      (isNew(f) ? `<span class="sfg-chip new">${t('new', '新')}</span>` : '') +
      (f.on === false ? `<span class="sfg-chip off">${t('off · Settings', '未開啟・在設定裡')}</span>` : '') +
      `<button class="sfg-btn sfg-show" data-show="${esc(f.id)}">${t('Show me', '指給我看')}</button></div>` +
      `<div class="sfg-row-body">${rich(pick(f.body))}</div></div>`;
    help = document.createElement('div');
    help.className = 'sfg-help-veil';
    help.innerHTML = `<div class="sfg-help" role="dialog" aria-label="${t('Guide', '導覽')}">` +
      `<div class="sfg-help-head"><span>${t('Guide', '導覽')}</span>` +
      `<button class="sfg-btn primary" data-act="tour">${t('Take the tour', '看一次導覽')}</button>` +
      `<button class="sfg-x" data-act="close" aria-label="${t('Close', '關閉')}">${SFIcons.html('close')}</button></div>` +
      (fresh.length ? `<div class="sfg-sec">${t('New since you last looked', '上次看過之後的新功能')}</div>` + fresh.map(row).join('') : '') +
      `<div class="sfg-sec">${t('Everything', '全部功能')}</div>` +
      data.features.filter(f => !isNew(f)).map(row).join('') + `</div>`;
    help.addEventListener('click', (e) => {
      const s = e.target.closest('[data-show]');
      if (s) { point(s.getAttribute('data-show')); return; }
      const a = e.target.closest('[data-act]');
      if (a && a.getAttribute('data-act') === 'tour') { closeHelp(); tour('first_run'); return; }
      if ((a && a.getAttribute('data-act') === 'close') || e.target === help) closeHelp(true);
    });
    helpBack = document.activeElement;
    document.body.appendChild(help);
    document.addEventListener('keydown', helpKeys, true);
    const x = help.querySelector('.sfg-x'); if (x) { try { x.focus({ preventScroll: true }); } catch (e) { } }
    mark({ seen: true });
  }

  function badge() {
    const b = document.getElementById('btn-guide');
    if (!b || !data) return;
    const n = data.features.filter(isNew).length;
    let chip = b.querySelector('.sfg-badge');
    if (!n) { if (chip) chip.remove(); return; }
    if (!chip) { chip = document.createElement('span'); chip.className = 'sfg-badge'; b.appendChild(chip); }
    chip.textContent = String(n);
    chip.title = t(`${n} new since you last looked`, `有 ${n} 個新功能`);
  }

  function load() {
    const a = api();
    if (!a || !a.guide_data) return Promise.resolve(null);
    return a.guide_data().then(r => {
      const o = JSON.parse(r);
      if (o && o.success) data = o;
      badge();
      return data;
    }).catch(() => null);
  }

  function boot() {
    const ready = () => api() && host();
    const start = () => load().then(d => {
      if (!d || !d.state) return;
      if (d.state.tour === 'pending') { setTimeout(() => tour('first_run'), 400); return; }
      const ids = (d.tours && d.tours.entry) || [];
      if (ids.length && ids.some(id => { const f = byId(id); return f && isNew(f); })) setTimeout(() => tour('entry'), 400);
    });
    let tries = 0;
    const wait = () => {
      if (ready()) { setTimeout(start, 1500); return; }
      if (++tries < 120) setTimeout(wait, 250);
    };
    wait();
  }

  window.SFGuide = { boot, tour, openHelp, point, reload: load, _anchor: anchor };
  document.addEventListener('click', (e) => {
    if (e.target.closest && e.target.closest('#btn-guide')) { e.preventDefault(); openHelp(); }
  });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
