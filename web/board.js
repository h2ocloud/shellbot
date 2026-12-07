(function (root) {
  'use strict';
  const host = () => root.__sfHost || null;
  const api = () => (root.pywebview && root.pywebview.api) || null;
  const t = (en, zh) => SFJa.pair(en, zh);
  const isMac = () => /Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent || '');

  function isKey(e) {
    if (!e || e.altKey || !e.shiftKey || e.isComposing) return false;
    const mod = isMac() ? (e.metaKey && !e.ctrlKey) : (e.ctrlKey && !e.metaKey);
    return mod && (String(e.key || '').toLowerCase() === 'b' || e.code === 'KeyB');
  }
  const keyName = () => (isMac() ? '⌘⇧B' : 'Ctrl+Shift+B');

  let count = 0, avail = true, btn = null, timer = 0, list = [], peers = {}, deliv = null;
  const subs = [];
  const tell = () => subs.forEach(fn => { try { fn(); } catch (_) {} });

  function paint() {
    if (!btn) return;
    btn.hidden = !avail;
    const name = t('Board', '看板'), tip = count > 0
      ? t(`Board: ${count} waiting on you (${keyName()})`, `看板：${count} 件等你決定（${keyName()}）`)
      : t(`Board (${keyName()})`, `看板（${keyName()}）`);
    btn.title = tip;
    btn.setAttribute('aria-label', tip);
    btn.querySelector('.sfe-label').textContent = name;
    const b = btn.querySelector('.sfb-badge');
    b.hidden = count <= 0;
    b.textContent = count > 99 ? '99+' : String(count);
  }
  function note(n, decisions) {
    const v = Math.max(0, Number(n) || 0);
    avail = true;
    if (Array.isArray(decisions)) list = decisions.slice();
    if (v !== count || !btn || btn.hidden) { count = v; paint(); }
    tell();
  }
  function noteDeliv(d) {
    deliv = d && typeof d === 'object' ? d : null;
    tell();
  }
  function notePeers(p) {
    peers = p && typeof p === 'object' ? p : {};
    tell();
  }
  const peersPaired = () => { const B = root.SFBots; return !!(B && B.peerBots && Object.keys(B.peerBots() || {}).length); };
  async function poll() {
    const a = api();
    if (!a || !a.tasks_overview) { avail = false; paint(); return; }
    let r = null;
    try { r = JSON.parse(await a.tasks_overview()); } catch (_) { return; }
    if (r && r.success === false) { avail = false; list = []; deliv = null; paint(); tell(); }
    else if (r && r.success) { deliv = r.deliverables || null; note((r.decisions || []).length, r.decisions || []); }
    if (a.link_peer_tasks && peersPaired()) {
      let q = null;
      try { q = JSON.parse(await a.link_peer_tasks()); } catch (_) { return; }
      if (q && q.peers && typeof q.peers === 'object') notePeers(q.peers);
    }
  }
  const O = () => root.SFOffice || null;
  function toggle() {
    const o = O();
    if (!o) return;
    if (!o.isOpen()) o.openBoard();
    else if (o.isBoard()) o.close();
    else o.toggleBoard();
  }
  function place() {
    btn = document.getElementById('btn-taskboard');
    if (!btn) return false;
    btn.addEventListener('click', toggle);
    document.addEventListener('sf-lang', paint);
    paint();
    return true;
  }
  function boot(tries) {
    if (!btn && !(api() && host() && place())) { if (tries < 240) setTimeout(() => boot(tries + 1), 250); return; }
    poll();
    timer = setInterval(() => { if (!document.hidden && !(O() && O().isOpen())) poll(); }, 20000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden && !(O() && O().isOpen())) poll(); });
    const s = document.getElementById('btn-settings');
    if (s) s.addEventListener('click', () => setTimeout(paint, 0));
  }
  root.addEventListener('keydown', e => {
    if (!isKey(e)) return;
    e.preventDefault(); e.stopPropagation();
    if (!e.repeat) toggle();
  }, true);

  root.SFBoard = { isKey, note, noteDeliv, deliv: () => deliv, notePeers, poll, toggle, count: () => count, keyName, isShown: () => !!btn && !btn.hidden,
                   decisions: () => list.slice(), peers: () => peers, avail: () => avail, onData: fn => { subs.push(fn); } };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => boot(0));
  else boot(0);
})(typeof window !== 'undefined' ? window : globalThis);
