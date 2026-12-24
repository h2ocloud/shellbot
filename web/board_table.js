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
 *
 * Sheets: the table has tabs like the sheets of a workbook. 「等你決定」 is the table above; 「緊急」「重要」「進行中」「不急」 are the sticky-note
 * view's lanes (env.sheets(): the same classification and order, a question only under 等你決定). A row there has the same pieces (#id, the
 * full title, owner and status, how long since it moved, 背景, related chips) and an answer box with a per-row action: 留言 (a note, the
 * default, text required) or 「我做好了」 (done, text optional; only where the sticky card offers it: env.canDone). The footer and
 * Shift+Enter send the CURRENT sheet's filled rows only (host.answerAll takes {id, text, action}); drafts of the other sheets stay
 * (boardDrafts), and so do the rows' actions (boardActs) and the last sheet (boardSheet), like the view mode.
 *
 * Old questions: on 等你決定 every row has a 「不用管」 (Not needed) pick, and a bar above the table fills 「不用管」 into every empty box of
 * the questions asked longer ago than the days chosen (3 / 7 / 14 days or all; 'boardSkipDays'), with a button that takes those fills
 * back. Nothing closes until 送出: then each is an ordinary reply (the person's own hand, the rule the tidy keeps), and the askers of
 * several 「不用管」 hear it in ONE line each (skipGroups), not a line per question.
 *
 * The pure parts (parseOptions, groupRows, relationsOf, waitedWords, idleWords, skipCandidates, isSkip, skipGroups) are exported for
 * node: tests_board_table.js.
 */
(function (root) {
  'use strict';

  const CIRCLED = '①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳';
  const BEFORE = '(^|[\\s，,；;：:。！？!?\\n])';
  const RE_NUM = new RegExp(BEFORE + '(\\d{1,2})(?:[、)）]|[.．](?!\\d))', 'g'), RE_NUM_P = /[(（](\d{1,2})[)）]/g;
  const RE_LET = new RegExp(BEFORE + '([A-H])(?:[、)）:：]|[.．](?=\\s|[\\u4e00-\\u9fff]))', 'g'), RE_LET_P = /[(（]([A-H])[)）]/g;
  const clip = (s, n) => { const t = String(s || '').replace(/\s+/g, ' ').trim(); return t.length > n ? t.slice(0, n - 1) + '…' : t; };

  function chain(cands) {
    const out = []; let want = 1;
    for (const c of cands) if (c.n === want) { out.push(c); want++; }
    return out;
  }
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

  const askedAt = (r, d) => Number((d && d.created_at) || r.updated_at) || 0;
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
  function waitedWords(sec, zh, tr = (en, cn) => zh ? cn : en) {
    sec = Math.max(0, Math.round(sec));
    const m = Math.floor(sec / 60), h = Math.floor(sec / 3600), d = Math.floor(sec / 86400);
    if (sec < 60) return tr('just asked', '剛剛問的');
    if (sec < 3600) return tr(`waiting ${m} min`, `等了 ${m} 分鐘`);
    if (sec < 86400) return tr(`waiting ${h} h`, `等了 ${h} 小時`);
    return tr(`waiting ${d} d`, `等了 ${d} 天`);
  }

  function idleWords(sec, zh, tr = (en, cn) => zh ? cn : en) {
    sec = Math.max(0, Math.round(Number(sec) || 0));
    const m = Math.floor(sec / 60), h = Math.floor(sec / 3600), d = Math.floor(sec / 86400);
    if (sec < 60) return tr('moved just now', '剛剛動過');
    if (sec < 3600) return tr(`idle ${m} min`, `${m} 分鐘沒動`);
    if (sec < 86400) return tr(`idle ${h} h`, `${h} 小時沒動`);
    return tr(`idle ${d} d`, `${d} 天沒動`);
  }

  function cardBits(r, d, tr) {
    const own = !!(r && r.own), has = v => v !== '' && v != null;
    const budN = own && has(r.budget_pct) ? Number(r.budget_pct) : null, usedN = own && has(r.budget_used) ? Number(r.budget_used) : null;
    const pct = n => (Number.isInteger(n) ? String(n) : n.toFixed(1)) + '%';
    let bud = '';
    if (budN != null) {
      bud = tr(`Budget ${pct(budN)}`, `預算 ${pct(budN)}`);
      if (usedN != null) bud += tr(`, about ${pct(usedN)} used`, `，約用了 ${pct(usedN)}`);
      if (r.budget_over) bud += tr(' · over', '・超過');
    }
    const done = own ? String((d && d.done_when) || r.done_when || '') : '', detail = own ? String((d && d.detail) || '') : '';
    return { own, bud, over: budN != null && !!r.budget_over, done, detail, any: !!(done || detail) };
  }
  const BOT = -1, SKIP_DAYS = [BOT, 3, 7, 14, 0], SKIP_WORDS = ['不用管', 'Not needed', '対応不要'];   // what the pick writes in each language (web/i18n_ja.js for the last)
  const isSkip = text => SKIP_WORDS.includes(String(text || '').trim());
  // The questions asked at least `days` days ago (0: all; BOT: the ones a bot suggested 「不用管」 for, data's skip_hint), oldest first,
  // never one marked urgent: what the bar fills 「不用管」 into.
  function skipCandidates(rows, data, days, nowS) {
    const at = r => askedAt(r, data && data.get(r.id)), hinted = r => { const d = data && data.get(r.id); return !!(d && d.skip_hint); };
    return rows.filter(r => r.urgency !== 'urgent' && (days === BOT ? hinted(r) : !days || nowS - at(r) >= days * 86400))
      .sort((a, b) => at(a) - at(b) || a.id - b.id).map(r => r.id);
  }
  // Items answered 「不用管」 that would tell the same asker, grouped by where the line goes (a tab's sid or a bot's key): a group of two
  // or more is told in one line, on its first item. Answers that are not 「不用管」, and an asker with one, stay as they are.
  function skipGroups(items, plans) {
    const by = new Map();
    for (const it of items) {
      const p = plans.get(it.id);
      if (it.action !== 'reply' || !isSkip(it.text) || !p || !p.line) continue;
      const k = p.sid ? 'sid:' + p.sid : p.key ? 'key:' + p.key : '';
      if (!k) continue;
      (by.get(k) || by.set(k, []).get(k)).push(it);
    }
    return [...by.values()].filter(g => g.length > 1);
  }
  const pure = { parseOptions, groupRows, relationsOf, waitedWords, idleWords, clip, cardBits, skipCandidates, isSkip, skipGroups, SKIP_DAYS };
  if (typeof module !== 'undefined' && module.exports) module.exports = pure;
  if (typeof document === 'undefined') return;

  const DRAFT_MAX = 1000, DRAFT_KEEP = 300, REL_COOL_S = 1800, RETRY_MS = 8000, DATA_MAX = 300;   // 300: a whole board list (api_tasks.BOARD_MAX), so 「不用管」 on all of them keeps every draft
  const MODES = ['notes', 'table'];
  const SHEETS = ['ask', 'p1', 'p2', 'p3', 'p4'];
  const REL_KEYS = { parent: 'boardParent', child: 'boardChild', needs: 'boardNeeds', neededby: 'boardNeededBy' };

  function create(env) {
    const { tr, esc } = env;
    const format = (key, ...values) => SFJa.fill(tr(...SFJa.source(key)), values);
    const st = { skipAsk: 0, data: new Map(), fetching: false, tryAt: 0, drafts: null, acts: null, msgs: new Map(), openBg: new Set(), sent: new Set(), busy: false,
                 result: null, rel: { busy: false, last: null, msg: '', bad: false, until: 0 }, ver: 0, composing: false, compEndAt: 0, hl: 0, focusTab: '' };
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
    function acts() {
      if (!st.acts) { const v = env.store.get('boardActs', {}); st.acts = v && typeof v === 'object' && !Array.isArray(v) ? Object.assign({}, v) : {}; }
      return st.acts;
    }
    function saveActs() { const a = acts(); env.store.set('boardActs', Object.keys(a).length ? a : null); }
    const draftOf = id => String(drafts()[id] || '');

    const skipWord = () => tr('Not needed', '不用管');
    const skipDays = () => { const v = Number(env.store.get('boardSkipDays', 7)); return SKIP_DAYS.includes(v) ? v : 7; };
    const daysWord = d => (d === BOT ? tr('Suggested by a bot', 'bot 建議不用管的') : d ? tr(`asked ${d}+ days ago`, `問了 ${d} 天以上`) : tr('all of them', '全部'));
    const skipLive = c => liveOf(c);
    function skipState(c) {
      const live = skipLive(c), cand = skipCandidates(live, st.data, skipDays(), env.nowS()), ids = new Set(cand);
      const empty = live.filter(r => ids.has(r.id) && !draftOf(r.id).trim()).length, filled = live.filter(r => isSkip(draftOf(r.id))).length;
      return { cand: cand.length, empty, filled };
    }
    const fillWord = n => (!n ? tr('No empty box to fill', '沒有空格可填') : n === 1 ? tr('Fill “Not needed” into 1 question', '這 1 題填「不用管」') : tr(`Fill “Not needed” into ${n} questions`, `這 ${n} 題填「不用管」`));
    const undoWord = n => tr(`Take back “Not needed” (${n})`, `收回「不用管」（${n}）`);
    function syncSkip(body) {                            // the bar's buttons follow the typing in place: the table is not redrawn for it
      const c = cur(), f = body.querySelector('[data-act="btskipfill"]'), u = body.querySelector('[data-act="btskipundo"]'); if (!c || c.key !== 'ask' || !f || !u) return;
      const s = skipState(c);
      if (f.disabled !== !s.empty) f.disabled = !s.empty; if (f.textContent !== fillWord(s.empty)) f.textContent = fillWord(s.empty);
      if (u.disabled !== !s.filled) u.disabled = !s.filled; if (u.textContent !== undoWord(s.filled)) u.textContent = undoWord(s.filled);
    }
    function hintHtml(d) {
      const h = d && d.skip_hint; if (!h) return '';
      return `<p class="bthint"><b>${esc(tr(`${h.actor ? env.actorName(h.actor) : 'A bot'} suggests: not needed`, `${h.actor ? env.actorName(h.actor) : 'bot'} 建議不用管`))}</b>${h.why ? ' ' + esc(h.why) : ''}</p>`;
    }
    function skipBarHtml(c) {
      const s = skipState(c), d = skipDays();
      const opt = v => `<option value="${v}"${v === d ? ' selected' : ''}>${esc(daysWord(v))}</option>`;
      return `<div class="btskip" role="group" data-guide="board-skip" aria-label="${esc(tr('Clear old questions', '清掉舊題目'))}">` +
        `<span class="btskl">${esc(tr('Old questions:', '舊題目：'))}</span>` +
        `<select class="btskd" data-act="btskipdays" aria-label="${esc(tr('Which questions', '哪些題目'))}">${SKIP_DAYS.map(opt).join('')}</select>` +
        `<button type="button" class="wa" data-act="btskipfill"${s.empty ? '' : ' disabled'}>${esc(fillWord(s.empty))}</button>` +
        `<button type="button" class="wa" data-act="btskipundo"${s.filled ? '' : ' disabled'}>${esc(undoWord(s.filled))}</button>` +
        `<span class="btskh">${esc(tr('Nothing closes until you send; boxes you already wrote in, and questions marked urgent, are left alone.', '按「送出」才會關掉；已經寫了字的格子、標緊急的題目不會被填。'))}</span></div>`;
    }
    const sheetLabel = key => (key === 'ask' ? tr('Waiting for you', '等你決定') : '');
    function sheets() {
      const lanes = env.sheets ? env.sheets() : [], by = new Map(lanes.map(l => [l.p, l]));
      const out = [{ key: 'ask', label: sheetLabel('ask'), rows: env.rows(), meta: new Map() }];
      for (const p of [1, 2, 3, 4]) {
        const l = by.get(p) || { label: '', items: [] };
        out.push({ key: 'p' + p, label: l.label, rows: l.items.map(i => i.t), meta: new Map(l.items.map(i => [i.t.id, i])) });
      }
      return out;
    }
    const sheetKey = () => { const v = env.store.get('boardSheet', 'ask'); return SHEETS.includes(v) ? v : 'ask'; };
    const cur = sh => (sh || sheets()).find(s => s.key === sheetKey());
    function setSheet(key) {
      if (!SHEETS.includes(key) || key === sheetKey()) return false;
      env.store.set('boardSheet', key === 'ask' ? null : key); st.result = null; st.skipAsk = 0; bump(); return true;   // a question about one sheet never sends another
    }
    const actOf = (r, key) => (key === 'ask' ? 'reply' : acts()[r.id] === 'done' && env.canDone(r) ? 'done' : 'note');
    const rowFilled = (r, key) => !!draftOf(r.id).trim() || actOf(r, key) === 'done';
    const liveOf = c => c.rows.filter(r => !st.sent.has(r.id));
    const filledOf = c => liveOf(c).filter(r => rowFilled(r, c.key)).length;
    const elsewhere = (sh, c) => sh.filter(s => s !== c).reduce((n, s) => n + filledOf(s), 0);
    const dataOf = id => st.data.get(id) || null;

    function ensureData() {
      const h = host(); if (!h || typeof h.tableData !== 'function' || st.fetching) return;
      const c = cur(), seen = new Set(), rows = env.rows().concat(c && c.key !== 'ask' ? c.rows : []).filter(r => !seen.has(r.id) && seen.add(r.id)).slice(0, DATA_MAX);
      const need = rows.filter(r => { const d = st.data.get(r.id); return !d || d.upd !== r.updated_at; });
      const relPoll = !!st.rel.last && env.nowS() - st.rel.last.at < REL_COOL_S && performance.now() - (st.relPollAt || 0) > (root.__sfRelPollMs || 20000);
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
      const open = new Set(env.all().map(t => t.id)); let dirty = false, dirtyA = false;
      for (const [d, mark] of [[drafts(), () => { dirty = true; }], [acts(), () => { dirtyA = true; }]])
        for (const k of Object.keys(d)) if (!open.has(Number(k)) && !st.busy) { delete d[k]; mark(); }
      for (const k of [...st.sent]) if (!open.has(k)) st.sent.delete(k);
      for (const k of [...st.msgs.keys()]) if (!open.has(k)) st.msgs.delete(k);
      if (dirty) saveDrafts();
      if (dirtyA) saveActs();
    }

    const mode = () => { const v = env.store.get('boardView', 'notes'); return MODES.includes(v) ? v : 'notes'; };
    const on = () => supported() && mode() === 'table';
    function setMode(m) { if (!MODES.includes(m) || m === mode()) return false; env.store.set('boardView', m === 'notes' ? null : m); bump(); return true; }
    function modeHtml() {
      if (!supported()) return '';
      const b = (id, w) => `<button type="button" class="wsc" data-act="bmode" data-mode="${id}" aria-pressed="${mode() === id}">${esc(w)}</button>`;
      return `<div class="wmode" role="group" aria-label="${esc(tr('How the board is shown', '看板的看法'))}" data-guide="board-table">${b('notes', tr('Sticky notes', '便利貼'))}${b('table', tr('Table', '表格'))}</div>`;
    }

    const ago = r => { const d = dataOf(r.id); return Math.max(0, env.nowS() - askedAt(r, d)); };
    function chipHtml(c) {
      const zh = env.isZh(), rels = c.rels.map(x => REL_KEYS[x] ? tr(...SFJa.source(REL_KEYS[x])) : '').filter(Boolean).join(zh ? '／' : ' / ');
      const label = tr('Related', '相關') + ' #' + c.id + (rels ? (zh ? `（${rels}）` : ` (${rels})`) : '');
      const tip = `#${c.id} ${c.title}` + (c.why ? '\n' + c.why : '');
      return `<button type="button" class="btchip${c.why ? ' why' : ''}" data-act="btgo" data-id="${c.id}" data-row="${c.isRow ? 1 : 0}" tabindex="-1" title="${esc(tip)}" aria-label="${esc(label + (c.why ? '：' + c.why : ''))}">${esc(label)}</button>`;
    }
    const boxPlaceholder = (r, key) => (key === 'ask' ? tr('Your decision or answer', '你的決定或回答')
      : actOf(r, key) === 'done' ? tr('A word on the result (optional)', '補一句結果（可以不寫）') : tr('Leave a note (required)', '留言（要寫）'));
    function bgHtml(r, d, next, notes) {
      const cb = cardBits(r, d, tr);
      if (!next && !notes.length && !cb.any) return '';
      return `<details class="btbg" data-id="${r.id}"${st.openBg.has(r.id) ? ' open' : ''}><summary tabindex="-1">${esc(tr('Background', '背景'))}</summary><div class="btbgb">` +
        (cb.done ? `<p><b>${esc(tr('Done when', '怎樣算做完'))}</b> ${esc(cb.done)}</p>` : '') +
        (cb.detail ? `<p class="btdet"><b>${esc(tr('Details', '細節'))}</b> ${esc(cb.detail)}</p>` : '') +
        (next ? `<p><b>${esc(tr('Next step', '下一步'))}</b> ${esc(next)}</p>` : '') +
        notes.map(n => `<p class="btnote"><time>${esc(env.hhmm(n.ts * 1000))}</time> <b>${esc(n.actor ? env.actorName(n.actor) : '')}</b> ${esc(n.text)}</p>`).join('') + '</div></details>';
    }
    function chipsHtml(chips) {
      return chips.length ? `<div class="btrel" role="group" aria-label="${esc(tr('Related questions', '相關的題目'))}">${chips.map(chipHtml).join('')}</div>` +
        chips.filter(c => c.why).map(c => `<p class="btwhy"><b>#${c.id}</b> ${esc(c.why)}</p>`).join('') : '';
    }
    function rowHtml(r, rel, c) {
      const key = c.key, ask = key === 'ask', d = dataOf(r.id), q = (d && d.title) || r.title || '', next = (d && d.next_step) || r.next_step || '', sent = st.sent.has(r.id);
      const cb = cardBits(r, d, tr), msg = st.msgs.get(r.id), notes = (d && d.notes) || [], chips = rel.get(r.id) || [], dis = st.busy || sent ? ' readonly' : '';
      const opts = ask ? parseOptions(q + '\n' + next).slice(0, 12) : [], m = c.meta.get(r.id);
      const picks = ask ? `<div class="btpicks" role="group" aria-label="${esc(tr('Quick picks from the question', '問題裡列的選項'))}">` +
        opts.map((o, i) => `<button type="button" class="btpick" data-act="btpick" data-id="${r.id}" data-i="${i}" tabindex="-1" title="${esc(o.insert)}">${esc(o.label + (o.text ? ' ' + clip(o.text, 14) : ''))}</button>`).join('') +
        `<button type="button" class="btpick btskip1" data-act="btpick" data-id="${r.id}" data-i="skip" tabindex="-1" title="${esc(tr('This question no longer matters: it closes when you send', '這題已經不需要了：送出後就關掉'))}">${esc(skipWord())}</button></div>` : '';
      const urg = ask && r.urgency === 'urgent' ? `<span class="bturg" title="${esc(tr('Marked urgent: filling “Not needed” in bulk leaves it alone', '標了緊急：一次填「不用管」不會填它'))}">${esc(tr('Urgent', '緊急'))}</span>` : '';
      const head = ask ? `<span class="nid">#${r.id}</span>${urg}<span class="btwait" data-id="${r.id}">${esc(waitedWords(ago(r), env.isZh(), tr))}</span>`
        : `<span class="nid">#${r.id}</span>${m && m.why ? `<span class="btrsn">${esc(m.why)}</span>` : ''}<span class="btst">${esc(env.statusLabel(r))}</span>` +
          (cb.own ? `<span class="btmine">${esc(tr('Opened by you', '你開的'))}</span>` : '') +
          `<span class="btown"><span class="by">${esc(tr('Owner', '負責'))}</span>${env.whoBtn(r.owner_key, r.owner)}</span>` +
          (cb.bud ? `<span class="btbud${cb.over ? ' over' : ''}">${esc(cb.bud)}</span>` : '') +
          `<span class="btidle" data-id="${r.id}">${esc(idleWords(env.idleOf(r), env.isZh(), tr))}</span>` +
          (m && m.due ? `<span class="btdue${m.due.late ? ' late' : ''}">${esc(tr('Due', '期限'))} ${esc(m.due.text)}</span>` : '');
      let act = '';
      if (!ask) {
        const a = actOf(r, key), name = `bta-${r.id}`, lbl = (v, w) => `<label class="btact${a === v ? ' on' : ''}"><input type="radio" name="${name}" value="${v}" data-act="btact" data-id="${r.id}"${a === v ? ' checked' : ''}${dis}> ${esc(w)}</label>`;
        act = `<div class="btacts" role="radiogroup" aria-label="${esc(tr(`What to do with #${r.id}`, `對 #${r.id} 要做的事`))}">${lbl('note', tr('Leave a note', '留言'))}` +
          (env.canDone(r) ? lbl('done', tr('Done', '我做好了')) : '') + '</div>';
      }
      const aria = ask ? tr(`Answer to #${r.id}`, `#${r.id} 的回答`) : tr(`Note on #${r.id}`, `#${r.id} 的留言`);
      return `<tr class="btr p${key === 'ask' ? 1 : key.slice(1)}${sent ? ' sent' : ''}${!ask && cb.over ? ' over' : ''}" id="bt-row-${r.id}" data-id="${r.id}">` +
        `<td class="btq"><div class="bth">${head}${sent ? `<span class="btdone">${esc(tr('Sent', '已送出'))}</span>` : ''}</div>` +
        `<p class="btt">${esc(q)}</p>${ask ? hintHtml(d) : ''}${bgHtml(r, d, next, notes)}${chipsHtml(chips)}</td>` +
        `<td class="bta">${picks}${act}<textarea class="btbox" data-id="${r.id}" rows="2" maxlength="${DRAFT_MAX}"${dis} placeholder="${esc(boxPlaceholder(r, key))}" aria-label="${esc(aria)}"></textarea>` +
        `<div class="btmsg${msg && msg.bad ? ' bad' : msg && msg.ok ? ' ok' : ''}" data-id="${r.id}" role="status">${msg ? esc(msg.text) : ''}</div></td></tr>`;
    }
    function relState() {
      const n = env.rows().filter(r => !st.sent.has(r.id)).length, name = env.primaryName(), last = st.rel.last, cool = !!last && env.nowS() - last.at < REL_COOL_S;
      const off = st.rel.busy ? 'busy' : !name ? 'nobot' : n < 2 ? 'none' : cool ? 'cool' : '';
      const why = off === 'nobot' ? tr('There is no primary bot yet.', '還沒有主要 bot。') : off === 'none' ? tr('Needs at least two questions to compare.', '要有兩題以上才有得比對。')
        : off === 'cool' ? format('boardRelatedCooldown', last.to || name, env.hhmm(last.at * 1000))
        : off === 'busy' ? tr('Sending…', '正在送出…') : '';
      return { off, why, name, n };
    }
    const sendLabel = (f, key) => (key === 'ask' ? tr(f === 1 ? 'Send 1 answer' : `Send ${f} answers`, `送出 ${f} 題`) : tr(f === 1 ? 'Send 1 item' : `Send ${f} items`, `送出 ${f} 項`));
    const elseText = n => (n ? tr(n === 1 ? '1 more is filled in another sheet; it is not sent now.' : `${n} more are filled in other sheets; they are not sent now.`, `其他頁還有 ${n} 項已填，這次不會送。`) : '');
    const keysText = key => (key === 'ask' ? tr('Shift + Enter in any box sends all filled answers; Enter is a new line.', '任一格按 Shift + Enter 送出所有填好的；Enter 是換行。')
      : tr('Shift + Enter in any box sends the filled rows of this sheet; Enter is a new line.', '任一格按 Shift + Enter 送出這一頁填好的；Enter 是換行。'));
    function footHtml(sh, c) {
      const ask = c.key === 'ask', rs = ask ? relState() : null, live = liveOf(c).length, f = filledOf(c), res = st.result;
      const status = st.busy ? tr('Sending…', '送出中…') : res ? res.text : '';
      const ask2 = st.skipAsk && !st.busy ? `<div class="btask" role="alertdialog" aria-label="${esc(tr('Send these?', '確定送出？'))}"><span>${esc(tr(`${st.skipAsk} of these are “Not needed”: they close, and nothing is done about them. Send?`, `這次有 ${st.skipAsk} 題是「不用管」：送出後就關掉，維持現狀、不會有人去做。確定送出？`))}</span>` +
        `<button type="button" class="wa ok" data-act="btskipyes">${esc(tr('Send', '確定送出'))}</button><button type="button" class="wa" data-act="btskipno">${esc(tr('Not yet', '先不要'))}</button></div>` : '';
      return ask2 + `<div class="btfoot" role="group" aria-label="${esc(tr('Send', '送出'))}"><div class="btfl"><div class="btl1"><span class="btcount" role="status">${esc(tr(`Filled ${f} / ${live}`, `已填 ${f}／${live}`))}</span>` +
        `<span class="btkeys">${esc(keysText(c.key))}</span></div>` +
        `<span class="btelse" role="status">${esc(elseText(elsewhere(sh, c)))}</span>` +
        `<span class="btres${res && res.bad ? ' bad' : ''}" role="status">${esc(status)}</span>` +
        `<span class="btoff" role="status">${esc(ask ? st.rel.msg || rs.why : '')}</span></div>` +
        `<div class="btfr">${ask ? `<button type="button" class="wa" data-act="btrel"${rs.off ? ' disabled' : ''} title="${esc(rs.off ? rs.why : tr(`Ask ${rs.name} to find questions that depend on each other`, `請 ${rs.name} 找出互相牽動的題目`))}">${SFIcons.html('sparkle')}${esc(tr('Ask the main bot to mark related questions', '請主要 bot 標出相關題目'))}</button>` : ''}` +
        `<button type="button" class="wa ok" data-act="btsend"${st.busy || !f ? ' disabled' : ''}>${esc(sendLabel(f, c.key))}</button></div></div>`;
    }
    // 等你決定's count is the real number: when the list the page got was cut, it says how many are shown of how many.
    const countOf = s => { const t = s.key === 'ask' && env.totals ? Number((env.totals() || {}).decisions) || 0 : 0; return t > s.rows.length ? `${s.rows.length}/${t}` : String(s.rows.length); };
    function tabsHtml(sh, c) {
      return `<div class="btsheets" role="tablist" aria-label="${esc(tr('Sheets of the table', '表格的分頁'))}">` + sh.map(s => {
        const on = s === c, f = on ? 0 : filledOf(s);
        return `<button type="button" role="tab" class="btsheet${on ? ' on' : ''}" id="bt-tab-${s.key}" data-act="btsheet" data-sheet="${s.key}" aria-selected="${on}" aria-controls="bt-panel" tabindex="${on ? 0 : -1}"${s.key === 'p1' ? ` title="${esc(tr('Overdue tasks. The questions waiting for you are on the first sheet, not counted here.', '逾期的任務。等你決定的題目在第一頁，不重複算在這裡。'))}"` : ''}>` +
          `<span class="btsn">${esc(s.label)}</span><b class="cnt">${esc(countOf(s))}</b>` +
          (f ? `<span class="btfl2" title="${esc(tr(`${f} filled`, `已填 ${f}`))}">${esc(tr(`${f} filled`, `已填 ${f}`))}</span>` : '') + '</button>';
      }).join('') + '</div>';
    }
    function emptyHtml(c) {
      return c.key === 'ask'
        ? `<div class="wb-empty btempty"><p class="big">${esc(tr('Nothing is waiting for your decision', '沒有等你決定的題目'))}</p><p class="sm">${esc(tr('When a bot asks you something, it shows up here, all of it in one table.', 'bot 問你的事會出現在這裡，全部排在同一張表。'))}</p></div>`
        : `<div class="wb-empty btempty"><p class="big">${esc(tr(`Nothing in ${c.label}`, `「${c.label}」沒有任務`))}</p><p class="sm">${esc(tr('Tasks of this kind show up here when there are any.', '有這一類的任務時，會排在這一頁。'))}</p></div>`;
    }
    function html() {
      const sh = sheets(), c = cur(sh), tabs = tabsHtml(sh, c), rows = c.rows;
      const panel = (inner, foot) => `<div class="wb bt">${tabs}<div class="btpanel" role="tabpanel" id="bt-panel" aria-labelledby="bt-tab-${c.key}">${inner}</div>${foot}</div>`;
      if (!rows.length) return panel(emptyHtml(c), '');
      const ask = c.key === 'ask', rel = relationsOf(rows, env.all(), st.data);
      const groups = ask ? groupRows(rows, st.data) : [{ key: 'rows', rows }];
      const body = groups.map(g => {
        const asker = !ask ? '' : g.key.startsWith('raw:') ? (g.raw ? `<span>${esc(g.raw)}</span>` : `<span class="dash">—</span>`) : env.whoBtn(g.requesterKey, g.raw);
        return `<tbody class="btgrp" data-key="${esc(g.key)}">` + (ask ? `<tr class="btg"><th colspan="2" scope="colgroup"><span class="by">${esc(tr('From', '來自'))}</span>${asker}<b class="cnt">${g.rows.length}</b></th></tr>` : '') +
          g.rows.map(r => rowHtml(r, rel, c)).join('') + '</tbody>';
      }).join('');
      const cap = ask ? tr('Questions waiting for your decision', '等你決定的題目') : c.label;
      const th = ask ? [tr('Question', '問題'), tr('Your answer', '你的回答')] : [tr('Task', '任務'), tr('Your note', '你的留言')];
      return panel((ask ? skipBarHtml(c) : '') + `<table class="bttable"><caption class="sr">${esc(cap)}</caption><thead><tr><th scope="col">${esc(th[0])}</th><th scope="col">${esc(th[1])}</th></tr></thead>${body}</table>`, footHtml(sh, c));
    }
    function sig() {
      const sh = sheets(), c = cur(sh), rs = relState();
      const rows = c.key === 'ask' ? c.rows.map(r => r.id + ':' + r.updated_at + ':' + (r.requester_key || r.requester)) : c.rows.map(r => r.id + ':' + r.updated_at + ':' + actOf(r, c.key));
      const sk = c.key === 'ask' ? [skipDays(), skipCandidates(skipLive(c), st.data, skipDays(), env.nowS()).length].join(':') : '';   // never the typed text (syncSkip)
      return ['t', st.ver, c.key, sh.map(s => s.key + countOf(s)).join(','), sk, rows.join(','), env.all().length, st.busy, st.sent.size, elsewhere(sh, c),
        rs.off, st.rel.msg, st.result ? st.result.text : '', st.skipAsk || 0, env.lang ? env.lang() : ''].join('#');
    }
    const hold = () => st.composing;

    const grow = ta => { ta.style.height = 'auto'; ta.style.height = Math.min(Math.max(ta.scrollHeight + 2, 56), 240) + 'px'; };
    function after(body, keep) {
      for (const ta of body.querySelectorAll('textarea.btbox')) { ta.value = draftOf(ta.dataset.id); grow(ta); }
      if (keep && keep.sel) {
        const el = body.querySelector(keep.sel);
        if (el && !el.readOnly && !el.disabled) { try { el.focus({ preventScroll: true }); if (keep.a != null) el.setSelectionRange(keep.a, keep.b); } catch (e) {} }
      }
      if (st.focusTab) { const b = body.querySelector(`.btsheet[data-sheet="${st.focusTab}"]`); st.focusTab = ''; if (b) { try { b.focus({ preventScroll: true }); } catch (e) {} } }
      syncFoot(body);
    }
    function focusInfo(body) {
      const a = document.activeElement; if (!a || !a.classList || !body.contains(a)) return null;
      if (a.classList.contains('btbox')) return { sel: `textarea.btbox[data-id="${a.dataset.id}"]`, a: a.selectionStart, b: a.selectionEnd };
      if (a.classList.contains('btsheet')) return { sel: `.btsheet[data-sheet="${a.dataset.sheet}"]` };
      if (a.dataset && a.dataset.act === 'btact') return { sel: `input[data-act="btact"][data-id="${a.dataset.id}"][value="${a.value}"]` };
      return null;
    }
    function syncFoot(body) {
      const sh = sheets(), c = cur(sh), live = liveOf(c).length, f = filledOf(c), n = body.querySelector('.btcount'), s = body.querySelector('[data-act="btsend"]'), e = body.querySelector('.btelse');
      if (n) n.textContent = tr(`Filled ${f} / ${live}`, `已填 ${f}／${live}`);
      if (s) { s.disabled = st.busy || !f; s.textContent = sendLabel(f, c.key); }
      if (e) e.textContent = elseText(elsewhere(sh, c));
      syncSkip(body);
    }
    function step(body) {
      ensureData(); prune();
      if (st.rel.msg && env.nowS() > st.rel.until) { st.rel.msg = ''; bump(); }
      if (!body) return;
      const c = cur();
      for (const el of body.querySelectorAll('.btwait[data-id], .btidle[data-id]')) {
        const r = c.rows.find(x => x.id === Number(el.dataset.id)); if (!r) continue;
        const w = el.classList.contains('btwait') ? waitedWords(ago(r), env.isZh(), tr) : idleWords(env.idleOf(r), env.isZh(), tr); if (el.textContent !== w) el.textContent = w;
      }
    }

    function pick(body, id, i) {
      const r = env.rows().find(x => x.id === id), d = dataOf(id); if (!r) return;
      const opts = parseOptions(((d && d.title) || r.title || '') + '\n' + ((d && d.next_step) || r.next_step || ''));
      const o = i === 'skip' ? { insert: skipWord() } : opts[Number(i)]; if (!o) return;
      const ta = body.querySelector(`textarea.btbox[data-id="${id}"]`); if (!ta || ta.readOnly) return;
      const cur0 = ta.value, all = opts.map(x => x.insert);
      ta.value = i === 'skip' || !cur0.trim() || all.includes(cur0.trim()) || isSkip(cur0) ? o.insert : cur0.replace(/\s+$/, '') + '\n' + o.insert;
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
    function chooseAct(body, id, v) {
      if (v === 'done') acts()[id] = 'done'; else delete acts()[id];
      saveActs(); st.msgs.delete(id);
      const c = cur(), r = c.rows.find(x => x.id === id), ta = body.querySelector(`textarea.btbox[data-id="${id}"]`);
      if (r && ta) ta.placeholder = boxPlaceholder(r, c.key);
      for (const l of body.querySelectorAll(`#bt-row-${id} label.btact`)) l.classList.toggle('on', l.querySelector('input').checked);
      const m = body.querySelector(`.btmsg[data-id="${id}"]`); if (m) { m.textContent = ''; m.className = 'btmsg'; }
      syncFoot(body);
    }
    function skipFill(body) {
      const c = cur(); if (!c || c.key !== 'ask' || st.busy) return;
      const ids = new Set(skipCandidates(skipLive(c), st.data, skipDays(), env.nowS())); let n = 0;
      for (const r of skipLive(c)) if (ids.has(r.id) && !draftOf(r.id).trim()) { drafts()[r.id] = skipWord(); n++; }
      saveDrafts(); bump(); env.render(true);
      env.toast(n ? tr(`Filled “Not needed” into ${n}. Check them, then send.`, `已在 ${n} 題填「不用管」。看過再按送出。`) : tr('Nothing to fill.', '沒有可以填的。'));
    }
    function skipUndo(body) {
      const c = cur(); if (!c || c.key !== 'ask' || st.busy) return; let n = 0;
      for (const r of skipLive(c)) if (isSkip(draftOf(r.id))) { delete drafts()[r.id]; n++; }
      saveDrafts(); bump(); env.render(true);
      env.toast(tr(`Took back ${n}.`, `已收回 ${n} 題。`));
    }
    function skipLine(group) {
      const shown = group.slice(0, 40), more = group.length - shown.length, zh = env.isZh();
      const list = shown.map(it => `#${it.id}${zh ? '「' : ' “'}${clip(it.row.title || '', 30)}${zh ? '」' : '”'}`).join(zh ? '、' : '; ');
      const tail = more ? tr(` and ${more} more`, `，另外 ${more} 題`) : '';
      return tr(`(Board) I marked these ${group.length} as not needed; they are closed: ${list}${tail}. That means: leave things as they are; do nothing because of it.`,
        `（看板）這 ${group.length} 題我標成「不用管」，已關：${list}${tail}。意思是這些不做、維持現狀，不要因此動手。`);
    }
    const OK_WORDS = { note: () => tr('Note added.', '已留言。'), done: () => tr('Marked done.', '已標成做好了。') };
    async function sendAll(body, sure) {
      if (st.busy) return;
      const c = cur(), key = c.key, rows = liveOf(c), items = rows.map(r => ({ id: r.id, text: draftOf(r.id).trim(), action: actOf(r, key), row: r })).filter(x => x.text || x.action === 'done');
      if (!items.length) { env.toast(key === 'ask' ? tr('Fill in at least one answer first.', '先填好至少一題的回答。') : tr('Fill in at least one row first.', '先填好至少一列。')); return; }
      // Two or more 「不用管」 in one round are asked about once more (a Shift+Enter in one box sends every filled one): the person says yes.
      const nSkip = items.filter(x => x.action === 'reply' && isSkip(x.text)).length;
      // The focus goes to 先不要, never to the send button: an Enter still held (or repeating) must not send them.
      if (nSkip >= 2 && !sure) { st.skipAsk = nSkip; bump(); env.render(true); const n = body.querySelector('[data-act="btskipno"]'); if (n) { try { n.focus({ preventScroll: true }); } catch (e) {} } return; }
      st.skipAsk = 0;
      const h = host(); if (!h || typeof h.answerAll !== 'function') return;
      st.busy = true; st.result = null; st.msgs.clear();
      for (const ta of body.querySelectorAll('textarea.btbox')) ta.readOnly = true;
      syncFoot(body); const rs = body.querySelector('.btres'); if (rs) rs.textContent = tr('Sending…', '送出中…');
      const plans = new Map(items.map(it => [it.id, env.tellPlan ? env.tellPlan(it.row, it.text, it.action) : null]));
      // An asker with several 「不用管」 is told once, after the answers came back, naming only the ones that went through.
      const groups = skipGroups(items, plans);
      for (const g of groups) for (const it of g) plans.set(it.id, Object.assign({ grouped: true }, plans.get(it.id)));
      let r; try { r = await h.answerAll(items.map(x => { const p = plans.get(x.id), o = { id: x.id, text: x.text, action: x.action }; if (p && p.sid && !p.grouped) o.tell = { sid: p.sid, line: p.line }; return o; })); } catch (e) { r = { success: false, message: String(e) }; }
      r = r || { success: false };
      const by = new Map((r.results || []).map(x => [Number(x.id), x]));
      let told = 0, noTell = []; const got = { reply: 0, note: 0, done: 0 };
      await Promise.all(items.map(async it => {
        const x = by.get(it.id);
        if (x && x.success) {
          got[it.action]++; delete drafts()[it.id]; delete acts()[it.id];
          if (it.action === 'reply') st.sent.add(it.id);
          else st.msgs.set(it.id, { text: OK_WORDS[it.action](), ok: true });
          const p = plans.get(it.id);
          let t = null;
          if (p && p.grouped) t = null;                   // told below, with its group
          else if (p && p.sid) t = { told: !!x.told, name: p.name };
          else if (p && !p.line) t = { told: p.told, name: p.name };
          else { try { t = await env.tellAsker(it.row, it.text, it.action, p && p.group ? p.line : ''); } catch (e) { t = { told: false, name: '' }; } }
          if (t && t.told) told++; else if (t && t.told === false) noTell.push(t.name || String(it.row.requester || it.row.owner || ''));
        } else if (x && x.code !== 'empty') st.msgs.set(it.id, { text: x.message || tr('It did not work.', '沒有成功。'), bad: true });
        else if (!x) st.msgs.set(it.id, { text: r.message || tr('It did not work. Try again later.', '沒有成功，稍後再試一次。'), bad: true });
      }));
      for (const g of groups) {
        const ok = g.filter(it => by.get(it.id) && by.get(it.id).success); if (!ok.length) continue;
        let t; try { t = await env.tellAsker(ok[0].row, ok[0].text, 'reply', ok.length > 1 ? skipLine(ok) : ''); } catch (e) { t = { told: false, name: '' }; }
        if (t && t.told) told++; else if (t && t.told === false) noTell.push(t.name || String(ok[0].row.requester || ''));
      }
      saveDrafts(); saveActs();
      const sent = items.filter(it => by.get(it.id) && by.get(it.id).success).length, failed = items.length - sent, sm = r.summary || {};
      const parts = [];
      if (sent) {
        const kinds = key === 'ask' ? '' : tr(` (${[got.note ? `${got.note} ${got.note === 1 ? 'note' : 'notes'}` : '', got.done ? `${got.done} done` : ''].filter(Boolean).join(', ')})`,
          `（${[got.note ? `留言 ${got.note}` : '', got.done ? `做好了 ${got.done}` : ''].filter(Boolean).join('、')}）`);
        parts.push(key === 'ask' ? tr(`Sent ${sent} ${sent === 1 ? 'answer' : 'answers'}`, `已送出 ${sent} 題`) : tr(`Sent ${sent} ${sent === 1 ? 'item' : 'items'}`, `已送出 ${sent} 項`) + kinds);
      }
      if (failed) parts.push(tr(`${failed} did not go through (the reason is under each)`, `${failed} ${key === 'ask' ? '題沒成功（原因在各題下面）' : '項沒成功（原因在各列下面）'}`));
      if (noTell.length) parts.push(tr(`could not tell ${[...new Set(noTell)].join(', ')}`, `沒能告訴 ${[...new Set(noTell)].join('、')}`));
      if (sent && sm.message) parts.push(sm.message);
      if (!sent && !failed) parts.push(r.message || tr('Nothing was sent.', '沒有送出任何一項。'));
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
    function showSheet(body, key, focus) {
      if (!setSheet(key)) { if (focus) { const b = body.querySelector(`.btsheet[data-sheet="${key}"]`); if (b) { try { b.focus({ preventScroll: true }); } catch (e) {} } } return; }
      st.focusTab = focus ? key : ''; env.render(true); body.scrollTop = 0;
    }

    function bind(body) {
      if (body.__btBound) return; body.__btBound = true;
      body.addEventListener('click', ev => {
        const b = ev.target.closest('[data-act^="bt"]'); if (!b || !body.contains(b)) return;
        const a = b.dataset.act;
        if (a === 'btpick') pick(body, Number(b.dataset.id), b.dataset.i === 'skip' ? 'skip' : Number(b.dataset.i));
        else if (a === 'btskipfill') skipFill(body);
        else if (a === 'btskipyes') sendAll(body, true);
        else if (a === 'btskipno') { st.skipAsk = 0; bump(); env.render(true); }
        else if (a === 'btskipundo') skipUndo(body);
        else if (a === 'btgo') go(body, Number(b.dataset.id));
        else if (a === 'btsend') sendAll(body);
        else if (a === 'btrel') askRelated(body);
        else if (a === 'btsheet') showSheet(body, b.dataset.sheet, true);
      });
      body.addEventListener('change', ev => {
        const t = ev.target; if (!t || !t.dataset) return;
        if (t.dataset.act === 'btact' && t.checked) chooseAct(body, Number(t.dataset.id), t.value);
        else if (t.dataset.act === 'btskipdays') { const v = Number(t.value); env.store.set('boardSkipDays', SKIP_DAYS.includes(v) && v !== 7 ? v : null); bump(); env.render(true); }
      });
      body.addEventListener('input', ev => {
        const ta = ev.target.closest && ev.target.closest('textarea.btbox'); if (!ta) return;
        drafts()[ta.dataset.id] = ta.value; saveDrafts(); grow(ta); syncFoot(body);
        const m = body.querySelector(`.btmsg[data-id="${ta.dataset.id}"]`); if (m && m.textContent) { m.textContent = ''; m.className = 'btmsg'; st.msgs.delete(Number(ta.dataset.id)); }
      });
      body.addEventListener('toggle', ev => { const d = ev.target; if (d && d.classList && d.classList.contains('btbg')) { if (d.open) st.openBg.add(Number(d.dataset.id)); else st.openBg.delete(Number(d.dataset.id)); } }, true);
      body.addEventListener('compositionstart', ev => { if (ev.target.classList && ev.target.classList.contains('btbox')) st.composing = true; }, true);
      body.addEventListener('compositionend', ev => { if (ev.target.classList && ev.target.classList.contains('btbox')) { st.composing = false; st.compEndAt = performance.now(); } }, true);
      body.addEventListener('focusout', ev => { if (ev.target.classList && ev.target.classList.contains('btbox')) st.composing = false; });
      body.addEventListener('keydown', ev => {
        const tab = ev.target.closest && ev.target.closest('.btsheet');
        if (tab && ['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(ev.key)) {
          const i = SHEETS.indexOf(tab.dataset.sheet), n = SHEETS.length, to = ev.key === 'Home' ? 0 : ev.key === 'End' ? n - 1 : (i + (ev.key === 'ArrowRight' ? 1 : n - 1)) % n;
          ev.preventDefault(); showSheet(body, SHEETS[to], true); return;
        }
        const ta = ev.target.closest && ev.target.closest('textarea.btbox'); if (!ta) return;
        const ime = ev.isComposing || ev.keyCode === 229 || st.composing || performance.now() - st.compEndAt < 40;
        if (ime) return;
        if (ev.key === 'Enter' && (ev.shiftKey || ev.metaKey || ev.ctrlKey)) { ev.preventDefault(); if (!ev.repeat && !st.busy) sendAll(body); }
        else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); try { ta.blur(); } catch (e) {} }
      });
    }
    return { on, mode, setMode, modeHtml, html, sig, hold, after, focusInfo, step, bind, supported, sheet: sheetKey, filled: () => filledOf(cur()),
      state: () => ({ drafts: Object.assign({}, drafts()), acts: Object.assign({}, acts()), sheet: sheetKey(), data: [...st.data.keys()], sent: [...st.sent], busy: st.busy, rel: relState(), result: st.result }) };
  }

  root.SFBoardTable = Object.assign({ create }, pure);
})(typeof window !== 'undefined' ? window : globalThis);
