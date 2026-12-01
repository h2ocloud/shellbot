/* The task board's table view (web/office.html shows it in place of the sticky notes; web/office.js is its host).
 *
 * With many questions waiting on the person, answering one card at a time is tiring and nothing says which questions
 * depend on each other. The table lists every open question (what the board marks 等你決定) once: its full text, who asked
 * and how long it has waited, the related questions, quick picks when the text lists options, and an answer box. 「送出 N 題」
 * (Shift/⌘/Ctrl+Enter in any box) sends every filled answer in one call (host.answerAll → task_answer_all: each is a single
 * 回覆, then one summary to the primary bot); the asker of each one is told the way a single reply tells them (env.tellAsker).
 * 「請主要 bot 標出相關題目」 asks the primary bot (host.relatedRequest → task_related_request) to write `相關 #M：原因` notes,
 * which come back as chips (host.tableData → task_table_data).
 *
 * This file owns the table only. The page gives it what it knows through `env` (create below) and asks it for `html()`, `sig()`
 * (what the markup depends on, never the typed text), `after(body)` (after the markup went in: values, focus, size) and
 * `step()` (every frame: reads what is missing, ticks the waited times). Typed text is kept in `drafts` (env.store, 'boardDrafts':
 * the same office.json the other board preferences live in), so it survives closing the board and switching views.
 * The pure parts (parseOptions, groupRows, relationsOf, waitedWords) are exported for node: tests_board_table.js.
 */
(function (root) {
  'use strict';

  // ── pure: options in a question's text ────────────────────────────────────────────────────────────────────────
  const CIRCLED = '①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳';
  const BEFORE = '(^|[\\s，,；;：:。！？!?\\n])';
  // A marker after a space or punctuation (1.  1、  1)  A.  A)  A:), or in brackets anywhere ((1) （1） (A): CJK text runs straight into it).
  const RE_NUM = new RegExp(BEFORE + '(\\d{1,2})(?:[、)）]|[.．](?!\\d))', 'g'), RE_NUM_P = /[(（](\d{1,2})[)）]/g;
  const RE_LET = new RegExp(BEFORE + '([A-H])(?:[、)）:：]|[.．](?=\\s|[\\u4e00-\\u9fff]))', 'g'), RE_LET_P = /[(（]([A-H])[)）]/g;
  const clip = (s, n) => { const t = String(s || '').replace(/\s+/g, ' ').trim(); return t.length > n ? t.slice(0, n - 1) + '…' : t; };

  function chain(cands) {                 // the candidates that count 1, 2, 3… (or A, B, C…) in the order of the text
    const out = []; let want = 1;
    for (const c of cands) if (c.n === want) { out.push(c); want++; }
    return out;
  }
  // The options a question lists: ①②③, 1. 2. / 1、2、 / (1)(2), A. B. / A) B) / (A)(B): in order, starting at the first, at least two.
  // The stored text is one line (state_store collapses it), so the markers are found inline as well as at the start of a line.
  // → [{label, text, insert}] ([] when the text lists none: "方案 A 或 B" has no markers, "版本 1.2" is no list).
  function parseOptions(text) {
    const s = String(text || ''), fams = { c: [], d: [], l: [] };
    for (let i = 0; i < s.length; i++) { const k = CIRCLED.indexOf(s[i]); if (k >= 0) fams.c.push({ n: k + 1, label: s[i], start: i, end: i + 1 }); }
    for (const [fam, re, reP, nI] of [['d', RE_NUM, RE_NUM_P, 0], ['l', RE_LET, RE_LET_P, 1]]) {
      const at = raw => (nI ? raw.charCodeAt(0) - 64 : Number(raw));
      let m; re.lastIndex = 0; reP.lastIndex = 0;
      while ((m = re.exec(s))) fams[fam].push({ n: at(m[2]), label: m[2], start: m.index + m[1].length, end: m.index + m[0].length });
      while ((m = reP.exec(s))) fams[fam].push({ n: at(m[1]), label: m[1], start: m.index, end: m.index + m[0].length });
      fams[fam].sort((a, b) => a.start - b.start);
    }
    let best = null;
    for (const fam of ['c', 'd', 'l']) { const ch = chain(fams[fam]); if (ch.length >= 2 && (!best || ch.length > best.ch.length)) best = { fam, ch }; }
    if (!best) return [];
    return best.ch.map((c, i) => {
      const next = best.ch[i + 1];
      let seg = s.slice(c.end, next ? next.start : s.length);
      const cut = seg.search(/[\n。？?！!]/); if (cut >= 0) seg = seg.slice(0, cut);
      const text1 = clip(seg.replace(/[\s；;，,、]*(?:或是|還是|或|\bor\b)?[\s；;，,、]*$/i, ''), 60);
      return { label: c.label, text: text1, insert: c.label + (best.fam === 'c' ? ' ' : '. ') + text1 };
    }).map(o => (o.text ? o : { label: o.label, text: '', insert: o.label }));
  }

  // ── pure: groups and relations ────────────────────────────────────────────────────────────────────────────────
  const askedAt = (r, d) => Number((d && d.created_at) || r.updated_at) || 0;
  // Rows of the same asker sit together; groups and the rows inside them oldest first. → [{key, raw, rows: [row]}]
  function groupRows(rows, data) {
    const by = new Map();
    for (const r of rows) {
      const key = r.requester_key || ('raw:' + (r.requester || ''));
      if (!by.has(key)) by.set(key, { key, raw: r.requester || '', requesterKey: r.requester_key || '', rows: [] });
      by.get(key).rows.push(r);
    }
    const at = r => askedAt(r, data && data.get(r.id));
    const groups = [...by.values()];
    for (const g of groups) g.rows.sort((a, b) => at(a) - at(b) || a.id - b.id);
    groups.sort((a, b) => at(a.rows[0]) - at(b.rows[0]) || a.rows[0].id - b.rows[0].id);
    return groups;
  }
  // The links of every question row to other open tasks: from the store (parent_id, children, depends_on) both ways and from the
  // notes the primary bot wrote (相關 #M：…), both ways. → Map(row id → [{id, rels: ['parent'|'child'|'needs'|'neededby'|'note'], why, title, isRow}])
  function relationsOf(rows, all, data) {
    const open = new Map((all || []).map(t => [t.id, t])), isRow = new Set(rows.map(r => r.id)), out = new Map();
    const d = id => (data && data.get(id)) || null;
    const add = (from, to, rel, why) => {
      if (from === to || !open.has(to) || !isRow.has(from)) return;
      const list = out.get(from) || out.set(from, []).get(from);
      let c = list.find(x => x.id === to);
      if (!c) { c = { id: to, rels: [], why: '', title: open.get(to).title || '', isRow: isRow.has(to) }; list.push(c); }
      if (!c.rels.includes(rel)) c.rels.push(rel);
      if (why && !c.why) c.why = why;
    };
    for (const r of rows) {
      const x = d(r.id); if (!x) continue;
      if (x.parent_id) { add(r.id, x.parent_id, 'parent'); if (isRow.has(x.parent_id)) add(x.parent_id, r.id, 'child'); }
      for (const c of x.children || []) { add(r.id, c, 'child'); if (isRow.has(c)) add(c, r.id, 'parent'); }
      for (const b of x.depends_on || []) { add(r.id, b, 'needs'); if (isRow.has(b)) add(b, r.id, 'neededby'); }
      for (const n of x.related || []) { add(r.id, n.id, 'note', n.why); if (isRow.has(n.id)) add(n.id, r.id, 'note', n.why); }
    }
    for (const list of out.values()) list.sort((a, b) => a.id - b.id);
    return out;
  }
  function waitedWords(sec, zh) {
    sec = Math.max(0, Math.round(sec));
    const m = Math.floor(sec / 60), h = Math.floor(sec / 3600), d = Math.floor(sec / 86400);
    if (zh) return sec < 60 ? '剛剛問的' : sec < 3600 ? `等了 ${m} 分鐘` : sec < 86400 ? `等了 ${h} 小時` : `等了 ${d} 天`;
    return sec < 60 ? 'just asked' : sec < 3600 ? `waiting ${m} min` : sec < 86400 ? `waiting ${h} h` : `waiting ${d} d`;
  }

  const pure = { parseOptions, groupRows, relationsOf, waitedWords, clip };
  if (typeof module !== 'undefined' && module.exports) module.exports = pure;
  if (typeof document === 'undefined') return;

  // ── the table in the page ─────────────────────────────────────────────────────────────────────────────────────
  const DRAFT_MAX = 1000, DRAFT_KEEP = 60, REL_COOL_S = 1800, RETRY_MS = 8000;
  const MODES = ['notes', 'table'];
  const RELS_ZH = { parent: '上層', child: '子項', needs: '要先做', neededby: '被等著', note: '' };
  const RELS_EN = { parent: 'parent', child: 'child', needs: 'do first', neededby: 'waited for', note: '' };

  // env: { tr, esc, nowS, isZh, host(), store, rows() (the open questions, this computer's), all() (every open task), loaded(),
  //        whoBtn(key, raw), primaryName(), tellAsker(row, text) → Promise<{told, name}>, toast(msg), openCard(id), render() (the page redraws),
  //        hhmm(ms), actorName(name) → how the page calls an actor of a note, refreshBoard() (ask the store again now), lang() }
  function create(env) {
    const { tr, esc } = env;
    const st = { data: new Map(), fetching: false, tryAt: 0, drafts: null, msgs: new Map(), openBg: new Set(), sent: new Set(), busy: false,
                 result: null, rel: { busy: false, last: null, msg: '', bad: false, until: 0 }, ver: 0, composing: false, compEndAt: 0, hl: 0 };
    const bump = () => { st.ver++; };
    const host = () => env.host();
    const supported = () => { const h = host(); return !!(h && typeof h.answerAll === 'function'); };

    function drafts() {
      if (!st.drafts) { const v = env.store.get('boardDrafts', {}); st.drafts = v && typeof v === 'object' && !Array.isArray(v) ? Object.assign({}, v) : {}; }
      return st.drafts;
    }
    function saveDrafts() {
      const d = drafts(), keys = Object.keys(d).filter(k => !String(d[k]).trim());
      for (const k of keys) delete d[k];
      const all = Object.keys(d);
      if (all.length > DRAFT_KEEP) for (const k of all.slice(0, all.length - DRAFT_KEEP)) delete d[k];
      env.store.set('boardDrafts', Object.keys(d).length ? d : null);
    }
    const draftOf = id => String(drafts()[id] || '');
    const liveRows = () => env.rows().filter(r => !st.sent.has(r.id));
    const filled = () => liveRows().filter(r => draftOf(r.id).trim()).length;
    const dataOf = id => st.data.get(id) || null;

    // What the page tells us it has (and what it lacks) → the questions' data from the backend, when a row is new or changed.
    function ensureData() {
      const h = host(); if (!h || typeof h.tableData !== 'function' || st.fetching) return;
      const rows = env.rows(), need = rows.filter(r => { const d = st.data.get(r.id); return !d || d.upd !== r.updated_at; });
      // While the related request cools down, ask again every 20 s whether it really went out: when its wake failed no task
      // changes, so nothing else would bring the news, and the button would stay off for half an hour.
      const relPoll = !!st.rel.last && env.nowS() - st.rel.last.at < REL_COOL_S && performance.now() - (st.relPollAt || 0) > (root.__sfRelPollMs || 20000);   // tests shorten it
      if ((!need.length && !relPoll) || performance.now() - st.tryAt < RETRY_MS && st.tryAt) return;
      if (relPoll) st.relPollAt = performance.now();
      st.fetching = true; st.tryAt = performance.now();
      const upd = new Map(rows.map(r => [r.id, r.updated_at]));
      Promise.resolve(h.tableData(rows.map(r => r.id))).then(r => {
        if (r && r.success && r.tasks) {
          for (const k of Object.keys(r.tasks)) st.data.set(Number(k), Object.assign({}, r.tasks[k], { upd: upd.get(Number(k)) }));
          for (const [id, u] of upd) if (!r.tasks[id]) st.data.set(id, { id, upd: u, notes: [], related: [] });      // gone from the store: do not ask again
          if (r.related_last && Number(r.related_last.at) > 0) st.rel.last = { at: Number(r.related_last.at), to: String(r.related_last.to || ''), count: Number(r.related_last.count) || 0 };
          else if ('related_last' in r) st.rel.last = null;        // the request never went out (its wake failed): the button is free again
          st.tryAt = 0; bump();
        }
      }).catch(() => {}).then(() => { st.fetching = false; });
    }
    let pruneAt = 0;
    function prune() {                                   // a draft of a task that is no longer open goes (never against a board that has not loaded)
      if (!env.loaded() || performance.now() - pruneAt < 700) return;
      pruneAt = performance.now();
      const open = new Set(env.all().map(t => t.id)), d = drafts(); let dirty = false;
      for (const k of Object.keys(d)) if (!open.has(Number(k)) && !st.busy) { delete d[k]; dirty = true; }
      for (const k of [...st.sent]) if (!open.has(k)) st.sent.delete(k);
      for (const k of [...st.msgs.keys()]) if (!open.has(k)) st.msgs.delete(k);
      if (dirty) saveDrafts();
    }

    // ── the header's switch ──
    const mode = () => { const v = env.store.get('boardView', 'notes'); return MODES.includes(v) ? v : 'notes'; };
    const on = () => supported() && mode() === 'table';
    function setMode(m) { if (!MODES.includes(m) || m === mode()) return false; env.store.set('boardView', m === 'notes' ? null : m); bump(); return true; }
    function modeHtml() {
      if (!supported()) return '';
      const b = (id, w) => `<button type="button" class="wsc" data-act="bmode" data-mode="${id}" aria-pressed="${mode() === id}">${esc(w)}</button>`;
      return `<div class="wmode" role="group" aria-label="${esc(tr('How the board is shown', '看板的看法'))}" data-guide="board-table">${b('notes', tr('Sticky notes', '便利貼'))}${b('table', tr('Table', '表格'))}</div>`;
    }

    // ── the markup ──
    const ago = r => { const d = dataOf(r.id); return Math.max(0, env.nowS() - askedAt(r, d)); };
    function chipHtml(c) {
      const zh = env.isZh(), rels = c.rels.map(x => (zh ? RELS_ZH : RELS_EN)[x]).filter(Boolean).join(zh ? '／' : ' / ');
      const label = tr('Related', '相關') + ' #' + c.id + (rels ? (zh ? `（${rels}）` : ` (${rels})`) : '');
      const tip = `#${c.id} ${c.title}` + (c.why ? '\n' + c.why : '');
      return `<button type="button" class="btchip${c.why ? ' why' : ''}" data-act="btgo" data-id="${c.id}" data-row="${c.isRow ? 1 : 0}" tabindex="-1" title="${esc(tip)}" aria-label="${esc(label + (c.why ? '：' + c.why : ''))}">${esc(label)}</button>`;
    }
    function rowHtml(r, rel) {
      const d = dataOf(r.id), q = (d && d.title) || r.title || '', next = (d && d.next_step) || r.next_step || '', sent = st.sent.has(r.id);
      const opts = parseOptions(q + '\n' + next).slice(0, 12), msg = st.msgs.get(r.id), notes = (d && d.notes) || [], chips = rel.get(r.id) || [];
      const bgOn = st.openBg.has(r.id), hasBg = !!next || notes.length;
      const bg = hasBg ? `<details class="btbg" data-id="${r.id}"${bgOn ? ' open' : ''}><summary tabindex="-1">${esc(tr('Background', '背景'))}</summary><div class="btbgb">` +
        (next ? `<p><b>${esc(tr('Next step', '下一步'))}</b> ${esc(next)}</p>` : '') +
        notes.map(n => `<p class="btnote"><time>${esc(env.hhmm(n.ts * 1000))}</time> <b>${esc(n.actor ? env.actorName(n.actor) : '')}</b> ${esc(n.text)}</p>`).join('') + '</div></details>' : '';
      const picks = opts.length ? `<div class="btpicks" role="group" aria-label="${esc(tr('Quick picks from the question', '問題裡列的選項'))}">` +
        opts.map((o, i) => `<button type="button" class="btpick" data-act="btpick" data-id="${r.id}" data-i="${i}" tabindex="-1" title="${esc(o.insert)}">${esc(o.label + (o.text ? ' ' + clip(o.text, 14) : ''))}</button>`).join('') + '</div>' : '';
      const dis = st.busy || sent ? ' readonly' : '';
      return `<tr class="btr${sent ? ' sent' : ''}" id="bt-row-${r.id}" data-id="${r.id}">` +
        `<td class="btq"><div class="bth"><span class="nid">#${r.id}</span><span class="btwait" data-id="${r.id}">${esc(waitedWords(ago(r), env.isZh()))}</span>${sent ? `<span class="btdone">${esc(tr('Sent', '已送出'))}</span>` : ''}</div>` +
        `<p class="btt">${esc(q)}</p>${bg}` +
        (chips.length ? `<div class="btrel" role="group" aria-label="${esc(tr('Related questions', '相關的題目'))}">${chips.map(chipHtml).join('')}</div>` +
          chips.filter(c => c.why).map(c => `<p class="btwhy"><b>#${c.id}</b> ${esc(c.why)}</p>`).join('') : '') + '</td>' +
        `<td class="bta">${picks}<textarea class="btbox" data-id="${r.id}" rows="2" maxlength="${DRAFT_MAX}"${dis} placeholder="${esc(tr('Your decision or answer', '你的決定或回答'))}" aria-label="${esc(tr(`Answer to #${r.id}`, `#${r.id} 的回答`))}"></textarea>` +
        `<div class="btmsg${msg && msg.bad ? ' bad' : ''}" data-id="${r.id}" role="status">${msg ? esc(msg.text) : ''}</div></td></tr>`;
    }
    function relState() {
      const n = liveRows().length, name = env.primaryName(), last = st.rel.last, cool = !!last && env.nowS() - last.at < REL_COOL_S;
      const off = st.rel.busy ? 'busy' : !name ? 'nobot' : n < 2 ? 'none' : cool ? 'cool' : '';
      const why = off === 'nobot' ? tr('There is no primary bot yet.', '還沒有主要 bot。') : off === 'none' ? tr('Needs at least two questions to compare.', '要有兩題以上才有得比對。')
        : off === 'cool' ? tr(`Asked ${last.to || name} at ${env.hhmm(last.at * 1000)}; no need to ask again for 30 minutes.`, `${env.hhmm(last.at * 1000)} 已請 ${last.to || name} 標過了，30 分鐘內不用再請。`)
        : off === 'busy' ? tr('Sending…', '正在送出…') : '';
      return { off, why, name, n };
    }
    const sendLabel = f => tr(f === 1 ? 'Send 1 answer' : `Send ${f} answers`, `送出 ${f} 題`);
    function footHtml() {
      const rs = relState(), live = liveRows().length, f = filled(), res = st.result;
      const status = st.busy ? tr('Sending…', '送出中…') : res ? res.text : '';
      return `<div class="btfoot" role="group" aria-label="${esc(tr('Send', '送出'))}"><div class="btfl"><div class="btl1"><span class="btcount" role="status">${esc(tr(`Filled ${f} / ${live}`, `已填 ${f}／${live}`))}</span>` +
        `<span class="btkeys">${esc(tr('Shift + Enter in any box sends all filled answers; Enter is a new line.', '任一格按 Shift + Enter 送出所有填好的；Enter 是換行。'))}</span></div>` +
        `<span class="btres${res && res.bad ? ' bad' : ''}" role="status">${esc(status)}</span>` +
        `<span class="btoff" role="status">${esc(st.rel.msg || rs.why)}</span></div>` +
        `<div class="btfr"><button type="button" class="wa" data-act="btrel"${rs.off ? ' disabled' : ''} title="${esc(rs.off ? rs.why : tr(`Ask ${rs.name} to find questions that depend on each other`, `請 ${rs.name} 找出互相牽動的題目`))}">${SFIcons.html('sparkle')}${esc(tr('Ask the main bot to mark related questions', '請主要 bot 標出相關題目'))}</button>` +
        `<button type="button" class="wa ok" data-act="btsend"${st.busy || !f ? ' disabled' : ''}>${esc(sendLabel(f))}</button></div></div>`;
    }
    function html() {
      const rows = env.rows();
      if (!rows.length) return `<div class="wb wb-empty btempty"><p class="big">${esc(tr('Nothing is waiting for your decision', '沒有等你決定的題目'))}</p><p class="sm">${esc(tr('When a bot asks you something, it shows up here, all of it in one table.', 'bot 問你的事會出現在這裡，全部排在同一張表。'))}</p></div>`;
      const groups = groupRows(rows, st.data), rel = relationsOf(rows, env.all(), st.data);
      const body = groups.map(g => {
        const asker = g.key.startsWith('raw:') ? (g.raw ? `<span>${esc(g.raw)}</span>` : `<span class="dash">—</span>`) : env.whoBtn(g.requesterKey, g.raw);
        return `<tbody class="btgrp" data-key="${esc(g.key)}"><tr class="btg"><th colspan="2" scope="colgroup"><span class="by">${esc(tr('From', '來自'))}</span>${asker}<b class="cnt">${g.rows.length}</b></th></tr>` +
          g.rows.map(r => rowHtml(r, rel)).join('') + '</tbody>';
      }).join('');
      return `<div class="wb bt"><table class="bttable"><caption class="sr">${esc(tr('Questions waiting for your decision', '等你決定的題目'))}</caption>` +
        `<thead><tr><th scope="col">${esc(tr('Question', '問題'))}</th><th scope="col">${esc(tr('Your answer', '你的回答'))}</th></tr></thead>${body}</table>${footHtml()}</div>`;
    }
    function sig() {                                      // what the markup depends on, without the typed text
      const rows = env.rows(), rs = relState();
      return ['t', st.ver, rows.map(r => r.id + ':' + r.updated_at + ':' + (r.requester_key || r.requester)).join(','), env.all().length, st.busy, st.sent.size,
        rs.off, st.rel.msg, st.result ? st.result.text : '', env.lang ? env.lang() : ''].join('#');
    }
    const hold = () => st.composing;                      // an IME composition is open in a box: a rebuild now would drop it

    // ── after the markup went in / small updates in place ──
    const grow = ta => { ta.style.height = 'auto'; ta.style.height = Math.min(Math.max(ta.scrollHeight + 2, 56), 240) + 'px'; };
    function after(body, keep) {
      for (const ta of body.querySelectorAll('textarea.btbox')) { ta.value = draftOf(ta.dataset.id); grow(ta); }
      if (keep && keep.id != null) {
        const ta = body.querySelector(`textarea.btbox[data-id="${keep.id}"]`);
        if (ta && !ta.readOnly) { try { ta.focus({ preventScroll: true }); ta.setSelectionRange(keep.a, keep.b); } catch (e) {} }
      }
      syncFoot(body);
    }
    function focusInfo(body) {
      const a = document.activeElement;
      return a && a.classList && a.classList.contains('btbox') && body.contains(a) ? { id: a.dataset.id, a: a.selectionStart, b: a.selectionEnd } : null;
    }
    function syncFoot(body) {
      const live = liveRows().length, f = filled(), c = body.querySelector('.btcount'), s = body.querySelector('[data-act="btsend"]');
      if (c) c.textContent = tr(`Filled ${f} / ${live}`, `已填 ${f}／${live}`);
      if (s) { s.disabled = st.busy || !f; s.textContent = sendLabel(f); }
    }
    function step(body) {                                 // every frame: the waited times in place, what is missing asked for
      ensureData(); prune();
      if (st.rel.msg && env.nowS() > st.rel.until) { st.rel.msg = ''; bump(); }     // the answer to the request fades; the cooldown's own words stay
      if (!body) return;
      for (const el of body.querySelectorAll('.btwait[data-id]')) {
        const r = env.rows().find(x => x.id === Number(el.dataset.id)); if (!r) continue;
        const w = waitedWords(ago(r), env.isZh()); if (el.textContent !== w) el.textContent = w;
      }
    }

    // ── what the person does ──
    function pick(body, id, i) {
      const r = env.rows().find(x => x.id === id), d = dataOf(id); if (!r) return;
      const o = parseOptions(((d && d.title) || r.title || '') + '\n' + ((d && d.next_step) || r.next_step || ''))[i]; if (!o) return;
      const ta = body.querySelector(`textarea.btbox[data-id="${id}"]`); if (!ta || ta.readOnly) return;
      const cur = ta.value, all = parseOptions(((d && d.title) || r.title || '') + '\n' + ((d && d.next_step) || r.next_step || '')).map(x => x.insert);
      ta.value = !cur.trim() || all.includes(cur.trim()) ? o.insert : cur.replace(/\s+$/, '') + '\n' + o.insert;       // replace a pick, add to a typed note
      drafts()[id] = ta.value; saveDrafts(); grow(ta); syncFoot(body);
      try { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); } catch (e) {}
    }
    function go(body, id) {
      const row = body.querySelector(`#bt-row-${id}`);
      if (!row) { env.openCard(id); return; }
      row.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
      row.classList.add('hl'); clearTimeout(st.hl); st.hl = setTimeout(() => row.classList.remove('hl'), 1800);
      const ta = row.querySelector('textarea'); if (ta && !ta.readOnly) { try { ta.focus({ preventScroll: true }); } catch (e) {} }
    }
    async function sendAll(body) {
      if (st.busy) return;
      const rows = liveRows(), items = rows.map(r => ({ id: r.id, text: draftOf(r.id).trim(), row: r })).filter(x => x.text);
      if (!items.length) { env.toast(tr('Fill in at least one answer first.', '先填好至少一題的回答。')); return; }
      const h = host(); if (!h || typeof h.answerAll !== 'function') return;
      st.busy = true; st.result = null; st.msgs.clear();
      for (const ta of body.querySelectorAll('textarea.btbox')) ta.readOnly = true;
      syncFoot(body); const rs = body.querySelector('.btres'); if (rs) rs.textContent = tr('Sending…', '送出中…');
      const plans = new Map(items.map(it => [it.id, env.tellPlan ? env.tellPlan(it.row, it.text) : null]));
      // a tab here is told by the backend in the same call (closing the board mid-round loses nobody); a paired computer's after it
      let r; try { r = await h.answerAll(items.map(x => { const p = plans.get(x.id); return p && p.sid ? { id: x.id, text: x.text, tell: { sid: p.sid, line: p.line } } : { id: x.id, text: x.text }; })); } catch (e) { r = { success: false, message: String(e) }; }
      r = r || { success: false };
      const by = new Map((r.results || []).map(x => [Number(x.id), x]));
      let told = 0, noTell = [];
      await Promise.all(items.map(async it => {
        const x = by.get(it.id);
        if (x && x.success) {
          st.sent.add(it.id); delete drafts()[it.id];
          const p = plans.get(it.id);
          let t = null;
          if (p && p.sid) t = { told: !!x.told, name: p.name };
          else if (p && !p.line) t = { told: p.told, name: p.name };
          else { try { t = await env.tellAsker(it.row, it.text); } catch (e) { t = { told: false, name: '' }; } }
          if (t && t.told) told++; else if (t && t.told === false) noTell.push(t.name || String(it.row.requester || ''));
        } else if (x && x.code !== 'empty') st.msgs.set(it.id, { text: x.message || tr('It did not work.', '沒有成功。'), bad: true });
        else if (!x) st.msgs.set(it.id, { text: r.message || tr('It did not work. Try again later.', '沒有成功，稍後再試一次。'), bad: true });
      }));
      saveDrafts();
      const sent = items.filter(it => st.sent.has(it.id)).length, failed = items.length - sent, sm = r.summary || {};
      const parts = [];
      if (sent) parts.push(tr(`Sent ${sent} ${sent === 1 ? 'answer' : 'answers'}`, `已送出 ${sent} 題`));
      if (failed) parts.push(tr(`${failed} did not go through (the reason is under each)`, `${failed} 題沒成功（原因在各題下面）`));
      if (noTell.length) parts.push(tr(`could not tell ${[...new Set(noTell)].join(', ')}`, `沒能告訴 ${[...new Set(noTell)].join('、')}`));
      if (sent && sm.message) parts.push(sm.message);
      if (!sent && !failed) parts.push(r.message || tr('Nothing was sent.', '沒有送出任何一題。'));
      st.result = { text: parts.join(env.isZh() ? '；' : '; '), bad: !!failed || !sent };
      st.busy = false; bump(); env.toast(st.result.text); env.render(true); if (env.refreshBoard) env.refreshBoard();
    }
    async function askRelated(body) {
      const h = host(), rs = relState(); if (!h || typeof h.relatedRequest !== 'function' || rs.off) return;
      st.rel.busy = true; st.rel.msg = ''; bump(); env.render(true);
      let r; try { r = await h.relatedRequest(false); } catch (e) { r = { success: false, message: String(e) }; }
      st.rel.busy = false; r = r || { success: false };
      if (r.success) st.rel.last = { at: env.nowS(), to: r.to || rs.name, count: r.count || rs.n };
      st.rel.msg = r.message || (r.success ? '' : tr('Could not send the request.', '沒辦法送出請求。')); st.rel.bad = !r.success; st.rel.until = env.nowS() + 40;
      bump(); env.toast(st.rel.msg); env.render(true);
    }

    // The page's one listener set on #vBody (bind once).
    function bind(body) {
      if (body.__btBound) return; body.__btBound = true;
      body.addEventListener('click', ev => {
        const b = ev.target.closest('[data-act^="bt"]'); if (!b || !body.contains(b)) return;
        const a = b.dataset.act;
        if (a === 'btpick') pick(body, Number(b.dataset.id), Number(b.dataset.i));
        else if (a === 'btgo') go(body, Number(b.dataset.id));
        else if (a === 'btsend') sendAll(body);
        else if (a === 'btrel') askRelated(body);
      });
      body.addEventListener('input', ev => {
        const ta = ev.target.closest && ev.target.closest('textarea.btbox'); if (!ta) return;
        drafts()[ta.dataset.id] = ta.value; saveDrafts(); grow(ta); syncFoot(body);
        const m = body.querySelector(`.btmsg[data-id="${ta.dataset.id}"]`); if (m && m.textContent) { m.textContent = ''; st.msgs.delete(Number(ta.dataset.id)); }
      });
      body.addEventListener('toggle', ev => { const d = ev.target; if (d && d.classList && d.classList.contains('btbg')) { if (d.open) st.openBg.add(Number(d.dataset.id)); else st.openBg.delete(Number(d.dataset.id)); } }, true);
      body.addEventListener('compositionstart', ev => { if (ev.target.classList && ev.target.classList.contains('btbox')) st.composing = true; }, true);
      body.addEventListener('compositionend', ev => { if (ev.target.classList && ev.target.classList.contains('btbox')) { st.composing = false; st.compEndAt = performance.now(); } }, true);
      body.addEventListener('focusout', ev => { if (ev.target.classList && ev.target.classList.contains('btbox')) st.composing = false; });
      body.addEventListener('keydown', ev => {
        const ta = ev.target.closest && ev.target.closest('textarea.btbox'); if (!ta) return;
        const ime = ev.isComposing || ev.keyCode === 229 || st.composing || performance.now() - st.compEndAt < 40;
        if (ime) return;                                  // the IME's own keys (its Enter confirms a word): left alone, nothing sent
        if (ev.key === 'Enter' && (ev.shiftKey || ev.metaKey || ev.ctrlKey)) { ev.preventDefault(); if (!ev.repeat && !st.busy) sendAll(body); }
        else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); try { ta.blur(); } catch (e) {} }       // first Esc leaves the box, the next closes the board
      });
    }
    return { on, mode, setMode, modeHtml, html, sig, hold, after, focusInfo, step, bind, supported, filled, state: () => ({ drafts: Object.assign({}, drafts()), data: [...st.data.keys()], sent: [...st.sent], busy: st.busy, rel: relState(), result: st.result }) };
  }

  root.SFBoardTable = Object.assign({ create }, pure);
})(typeof window !== 'undefined' ? window : globalThis);
