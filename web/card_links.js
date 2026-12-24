/* "#520" in a conversation is a card on the task board: hovering says what the card is about, a click opens it.
 *
 * Terminal: a link provider per local tab (attach, called where the terminal is made, after the file links: xterm waits for
 * the providers before it, and this one asks Python). Chat view: decorate() turns the
 * numbers in the bubbles into links. A number is a link only when this computer's board has that card, so a paired
 * computer's tab and an outside bot's text get none: their numbers belong to another board. A plain click opens it (no ⌘):
 * nothing leaves the app. The card's words are drawn as text, never as HTML.
 * The pure part (find) runs in node.
 */
(function (root) {
  'use strict';

  // The word before says it is another kind of number: a picture, a pull request, something on a bot's desk.
  const OTHER = /(?:\b(?:image|images|picture|prs?|mrs?|pull requests?|merge requests?|issues?|commit|build|desk|deliverables?)|圖|圖片|桌上|桌子|交付|議題)\s*$/i;
  const BEFORE = /[A-Za-z0-9/&=?_.\-#]/;
  function find(text) {
    const s = String(text == null ? '' : text), out = [], re = /#([1-9]\d{0,5})(?![\w]|-\w|\.\d)/g;
    for (let m; (m = re.exec(s));) {
      if (m.index && BEFORE.test(s[m.index - 1])) continue;
      if (OTHER.test(s.slice(Math.max(0, m.index - 24), m.index))) continue;
      out.push({ index: m.index, length: m[0].length, id: Number(m[1]) });
    }
    return out;
  }
  if (typeof module !== 'undefined' && module.exports) { module.exports = { find }; return; }
  const doc = root.document;
  if (!doc) return;

  const api = () => (root.pywebview && root.pywebview.api) || null;
  const t = (en, zh) => SFJa.pair(en, zh);
  const canOpen = () => !!(root.SFOffice && root.SFOffice.openBoard);

  const FRESH_MS = 20000, MAX_KEPT = 500, kept = new Map();      // id -> { at, p, has: true | false | undefined }
  function look(id) {
    const old = kept.get(id), now = Date.now();
    if (old && now - old.at < FRESH_MS) return old.p;
    const e = { at: now, has: old && old.has, p: null };
    e.p = (async () => {
      const a = api();
      if (!a || !a.task_detail || !canOpen()) return null;
      try {
        const r = JSON.parse(await a.task_detail(String(id)));
        const card = r && r.success && r.task ? r.task : null;
        e.has = !!card;
        return card;
      } catch (_) { e.has = false; return null; }
    })();
    kept.delete(id); kept.set(id, e);
    if (kept.size > MAX_KEPT) kept.delete(kept.keys().next().value);
    return e.p;
  }

  const STATE = { todo: ['To do', '待辦'], doing: ['In progress', '進行中'], waiting: ['Waiting', '等待中'], done: ['Done', '已完成'], dropped: ['Dropped', '已放棄'] };
  function stateWords(c) {
    if (c.kind === 'decision' && c.owner === 'user' && c.status !== 'done' && c.status !== 'dropped') return t('Waiting for your decision', '等你決定');
    const w = STATE[c.status]; return w ? t(w[0], w[1]) : String(c.status || '');
  }

  let tip = null, tipFor = 0;
  function hideTip() { tipFor = 0; if (tip) tip.hidden = true; }
  async function showTip(id, x, y) {
    const mine = tipFor = id, c = await look(id);
    if (tipFor !== mine || !c) return;
    if (!tip) { tip = doc.createElement('div'); tip.className = 'sf-card-tip'; tip.id = 'sf-card-tip'; tip.setAttribute('role', 'tooltip'); doc.body.appendChild(tip); }
    tip.textContent = '';
    const line = (cls, words) => { if (!words) return; const d = doc.createElement('div'); d.className = cls; d.textContent = words; tip.appendChild(d); };
    line('ct-head', `#${id} · ${stateWords(c)}`);
    line('ct-title', String(c.title || t('(No title)', '（沒有標題）')));
    line('ct-next', c.next_step ? t('Next step', '下一步') + ' · ' + c.next_step : '');
    line('ct-how', t('Click to open the card', '點一下打開這張便利貼'));
    tip.hidden = false;
    const r = tip.getBoundingClientRect(), gap = 14;
    tip.style.left = Math.max(8, Math.min(x, root.innerWidth - r.width - 8)) + 'px';
    tip.style.top = (y + gap + r.height > root.innerHeight ? Math.max(8, y - gap - r.height) : y + gap) + 'px';
  }
  function open(id) { hideTip(); if (canOpen()) root.SFOffice.openBoard({ task: id }); }

  // ── the terminal ──
  const attached = new WeakSet();
  function attach(term) {
    if (!term || !term.registerLinkProvider || attached.has(term)) return;
    attached.add(term);
    term.registerLinkProvider({
      async provideLinks(y, callback) {
        const buf = term.buffer.active, line = buf.getLine(y - 1), text = line ? line.translateToString(true) : '';
        let hits = text.includes('#') ? find(text) : [];
        if (hits.length) {                                       // the number may go on in the next line: then it is not this one
          const next = buf.getLine(y), end = line.translateToString(false).length;
          if (next && /^\d/.test(next.translateToString(true))) hits = hits.filter(h => h.index + h.length < end);
        }
        const cards = await Promise.all(hits.map(h => look(h.id)));
        hits = hits.filter((_, i) => cards[i]);
        if (!hits.length) { callback(undefined); return; }
        const col = [];
        let c = 0;
        for (let i = 0; i < text.length; i++) { col.push(c); const cell = line.getCell(c); c += cell && cell.getWidth() > 1 ? 2 : 1; }
        col.push(c);
        callback(hits.map(h => ({
          range: { start: { x: col[h.index] + 1, y }, end: { x: col[h.index + h.length], y } },
          text: text.substr(h.index, h.length),
          activate() { if (!(term.hasSelection && term.hasSelection())) open(h.id); },
          hover(ev) { showTip(h.id, ev.clientX, ev.clientY); },
          leave: hideTip,
        })));
      },
    });
  }

  // ── the chat view ──
  // A message can hold thousands of numbers (anyone's text can): one redraw asks about the newest MAX_ASK it does not know,
  // and the pass that puts in what came back asks about none. The rest get their turn at later redraws.
  const SKIP = 'a, pre, button, .cm-path, .sf-card-link', MAX_ASK = 40;
  function decorate(box, answered) {
    if (!box || !canOpen()) return;
    const ask = new Set();
    box.querySelectorAll('.cm-bubble').forEach(bubble => {
      if (!bubble.textContent.includes('#')) return;
      const walk = doc.createTreeWalker(bubble, NodeFilter.SHOW_TEXT), nodes = [];
      while (walk.nextNode()) { const n = walk.currentNode; if (n.data.includes('#') && !n.parentElement.closest(SKIP)) nodes.push(n); }
      nodes.forEach(node => {
        const hits = find(node.data).filter(h => {
          const has = (kept.get(h.id) || {}).has;
          if (has === undefined) { ask.delete(h.id); ask.add(h.id); }           // in the order last seen
          return has;
        });
        if (!hits.length) return;
        const frag = doc.createDocumentFragment();
        let at = 0;
        hits.forEach(h => {
          frag.append(node.data.slice(at, h.index));
          const a = doc.createElement('span');                    // no href: there is no address to open, copy or drag out
          a.className = 'sf-card-link'; a.setAttribute('data-guide', 'card-link'); a.setAttribute('role', 'link'); a.tabIndex = 0; a.dataset.card = String(h.id); a.textContent = node.data.substr(h.index, h.length);
          frag.append(a); at = h.index + h.length;
        });
        frag.append(node.data.slice(at));
        node.replaceWith(frag);
      });
    });
    if (answered || !ask.size) return;
    Promise.all([...ask].slice(-MAX_ASK).map(look)).then(found => { if (found.some(Boolean) && box.isConnected) decorate(box, true); });
  }
  const linkAt = e => (e.target && e.target.closest ? e.target.closest('.sf-card-link') : null);
  doc.addEventListener('click', e => { const a = linkAt(e); if (!a) return; e.preventDefault(); e.stopPropagation(); open(Number(a.dataset.card)); }, true);
  doc.addEventListener('keydown', e => { const a = e.key === 'Enter' && linkAt(e); if (!a) return; e.preventDefault(); e.stopPropagation(); open(Number(a.dataset.card)); }, true);
  const over = e => { const a = linkAt(e); if (!a) return; const r = a.getBoundingClientRect(); showTip(Number(a.dataset.card), r.left, r.bottom - 8); };
  doc.addEventListener('mouseover', over);
  doc.addEventListener('focusin', over);
  doc.addEventListener('mouseout', e => { if (linkAt(e)) hideTip(); });
  doc.addEventListener('focusout', e => { if (linkAt(e)) hideTip(); });

  root.SFCardLinks = { find, attach, decorate: box => decorate(box), open };
})(typeof window !== 'undefined' ? window : globalThis);
