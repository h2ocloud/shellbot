/* ShellBot task board: 「＋ 開卡」, the person opens a card themselves (docs/ai-skill.md §4.9, board_card.py, js_api task_user_create).
 *
 * A button in the board's header (both the sticky-note view and the table, this computer's board only: not a paired computer's, not the
 * phone app, whose board only reads) opens a small form. Only 「要做什麼」 is required; everything else may stay empty, so it is quick:
 *
 *   1 要做什麼   one-line title + an expandable 「細節」 box (a picture pasted there is kept like one pasted into a card's note: its path is typed in)
 *   2 交給誰     the bots of this computer; first choice 「主要 bot 分派」 (the first primary bot gets it to hand out)
 *   3 Token 預算 1 / 3 / 5 / 10 % or a number, of the weekly quota of the account the chosen bot runs on, with that account's use this week and
 *                its reset date next to it (it follows field 2; unreadable: 「讀不到額度」); empty: no limit
 *   4 預期交件   今天下班前 / 明天 / 這週五 / 下週一 / 自訂; empty: none
 *   5 急不急     緊急 / 重要 / 不急 (the lane the card lands in); empty: as the board works it out
 *   6 怎樣算做完 one line (要截圖, 要部署, 先給我看…); empty: the owner decides
 *
 * It owns the form only: the page (office.html) gives it `env` (tr, esc, host = SFOffice.host.board with cardForm / cardUsage / cardCreate,
 * toast, paste, root) and asks for `btnHtml()`, `open()`, `close()`, `isOpen()`. The pure parts (`dueChoices`, `budgetChoices`, `payload`,
 * `usageLine`) are node-testable: tests_board_new.js. Not in link_office's asset list: the phone never gets the form.
 */
(function (root) {
  'use strict';

  const BUDGETS = [1, 3, 5, 10];
  const DONE_EXAMPLES = [['Needs a screenshot', '要截圖'], ['Needs deploying', '要部署'], ['Show me first', '先給我看']];
  const p2 = n => String(n).padStart(2, '0');
  const ymd = d => `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`;
  const hm = d => `${p2(d.getHours())}:${p2(d.getMinutes())}`;
  const clock = d => `${p2(d.getMonth() + 1)}/${p2(d.getDate())} ${hm(d)}`;

  // The quick picks for 預期交件, from `now` (a Date): the value is what `--due` takes. 今天下班前 is 18:00 today (while it is still before 18:00: after
  // that it would already be late, so that pick is left out); a date alone means the end of that day, as `--due 2026-11-20` does. 這週五 is the coming
  // Friday (today when it is Friday), 下週一 the Monday after today.
  function dueChoices(now) {
    const d0 = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const add = n => new Date(d0.getFullYear(), d0.getMonth(), d0.getDate() + n);
    const wd = d0.getDay();                                   // 0 Sunday … 6 Saturday
    const out = [];
    const six = new Date(d0.getFullYear(), d0.getMonth(), d0.getDate(), 18, 0);
    if (now < six) out.push({ id: 'today', en: 'Before 6 pm today', zh: '今天下班前', value: `${ymd(d0)} 18:00`, at: six });
    out.push({ id: 'tomorrow', en: 'Tomorrow', zh: '明天', value: ymd(add(1)), at: add(1) });
    const toFri = (5 - wd + 7) % 7, fri = add(toFri);
    out.push({ id: 'friday', en: 'This Friday', zh: '這週五', value: ymd(fri), at: fri });
    const toMon = (1 - wd + 7) % 7 || 7, mon = add(toMon);
    out.push({ id: 'monday', en: 'Next Monday', zh: '下週一', value: ymd(mon), at: mon });
    return out;
  }
  const budgetChoices = () => BUDGETS.slice();

  // The form's state → the JSON task_user_create takes. Empty things are left as '' / null: the backend reads them as "not given".
  function payload(s) {
    let budget = null;
    if (s.budget === 'custom') budget = String(s.budgetCustom || '').trim() === '' ? null : Number(s.budgetCustom);
    else if (s.budget) budget = Number(s.budget);
    let due = '';
    if (s.due === 'custom') due = String(s.dueCustom || '').trim();
    else if (s.due) { const c = (s.dueList || []).find(x => x.id === s.due); due = c ? c.value : ''; }
    return { title: String(s.title || '').trim(), detail: String(s.detail || '').trim(), owner: s.owner || '', budget_pct: budget,
      due: due.replace('T', ' '), urgency: s.urgency || '', done_when: String(s.doneWhen || '').trim() };
  }

  // What field 3 says next to the chips: the account, how much of the week is used and when it resets. u: task_card_usage's answer; null while asking.
  function usageLine(u, tr, nowMs) {
    if (!u) return { state: 'loading', text: tr('Reading the quota…', '讀取額度中…') };
    if (!u.success || u.pct == null) return { state: 'none', text: tr('Cannot read the quota', '讀不到額度') };
    const who = [u.cli || '', u.account || ''].filter(Boolean).join(' · ');
    let reset = '';
    if (u.reset_epoch) { const d = new Date(Number(u.reset_epoch) * 1000); if (!isNaN(d)) reset = tr(`resets ${p2(d.getMonth() + 1)}/${p2(d.getDate())}`, `${d.getMonth() + 1}/${d.getDate()} 重置`); }
    else if (u.reset) reset = tr(`resets ${u.reset}`, `${u.reset} 重置`);
    const used = tr(`${Number(u.pct)}% of this week used`, `這週已用 ${Number(u.pct)}%`);
    return { state: 'ok', text: [who, used, reset].filter(Boolean).join(' · ') };
  }

  const pure = { dueChoices, budgetChoices, payload, usageLine, BUDGETS, DONE_EXAMPLES };

  function create(env) {
    const { tr, esc } = env, doc = env.doc || document;
    let el = null, S = null, seq = 0, busy = false, returnTo = null;

    const host = () => (env.host && env.host() ? env.host() : null);
    const available = () => { const h = host(); return !!(h && typeof h.cardCreate === 'function' && typeof h.cardForm === 'function'); };
    const btnHtml = () => (available() ? `<button type="button" class="wsc bn-open" data-act="newcard" data-guide="board-new-card" title="${esc(tr('Open a card yourself', '自己開一張卡'))}">＋ ${esc(tr('New card', '開卡'))}</button>` : '');

    function fresh() {
      return { title: '', detail: '', more: false, owner: '', budget: '', budgetCustom: '', due: '', dueCustom: '', dueList: dueChoices(new Date()),
        urgency: '', doneWhen: '', bots: [], primary: '', usage: null, msg: '', bad: false };
    }
    const chip = (act, val, label, on, extra) => `<button type="button" class="bn-chip" data-bn="${act}" data-v="${esc(val)}" aria-pressed="${on}"${extra || ''}>${esc(label)}</button>`;

    function html() {
      const s = S, dis = busy ? ' disabled' : '';
      const prim = s.bots.find(b => b.role === s.primary);
      const owners = `<option value=""${s.owner === '' ? ' selected' : ''}>${esc(tr('Let the main bot assign it', '主要 bot 分派'))}${prim ? esc(` (${prim.label})`) : ''}</option>` +
        s.bots.map(b => `<option value="${esc(b.role)}"${s.owner === b.role ? ' selected' : ''}>${esc(b.label)}${b.primary ? esc(tr(' (primary)', '（主要）')) : ''}</option>`).join('');
      const u = usageLine(s.usage, tr, Date.now());
      const dueText = s.due === 'custom' ? s.dueCustom : (s.dueList.find(x => x.id === s.due) || {}).value || '';
      return `<form class="bnf" role="dialog" aria-modal="true" aria-labelledby="bnH" novalidate>` +
        `<h3 id="bnH">${esc(tr('Open a card', '開一張卡'))}</h3>` +
        `<label class="bn-l" for="bnTitle">${esc(tr('What needs doing', '要做什麼'))} <b class="bn-req">${esc(tr('required', '必填'))}</b></label>` +
        `<input id="bnTitle" class="bn-in" type="text" maxlength="200" autocomplete="off" value="${esc(s.title)}" placeholder="${esc(tr('One line', '一句話就好'))}" aria-required="true"${dis}>` +
        `<button type="button" class="bn-more" data-bn="more" aria-expanded="${s.more}" aria-controls="bnDetail">${esc(tr('Details', '細節'))}</button>` +
        `<textarea id="bnDetail" class="bn-ta" rows="5" maxlength="8000" placeholder="${esc(tr('Anything the bot should know. Paste a picture here to attach it.', '要讓 bot 知道的都可以寫。貼上圖片就會附上。'))}"${s.more ? '' : ' hidden'}${dis}>${esc(s.detail)}</textarea>` +
        `<label class="bn-l" for="bnOwner">${esc(tr('Hand it to', '交給誰'))}</label>` +
        `<select id="bnOwner" class="bn-in"${dis}>${owners}</select>` +
        `<div class="bn-l" id="bnBL">${esc(tr('Token budget', 'Token 預算'))} <span class="bn-opt">${esc(tr('of the weekly quota; empty = no limit', '週額度的百分比；不選 = 不限'))}</span></div>` +
        `<div class="bn-chips" role="group" aria-labelledby="bnBL">${BUDGETS.map(n => chip('budget', String(n), `${n}%`, s.budget === String(n), dis)).join('')}` +
        `${chip('budget', 'custom', tr('Custom', '自訂'), s.budget === 'custom', dis)}` +
        `${s.budget === 'custom' ? `<input id="bnBudget" class="bn-in bn-num" type="number" min="0" max="100" step="1" inputmode="decimal" value="${esc(s.budgetCustom)}" aria-label="${esc(tr('Budget in percent', '預算（百分比）'))}"${dis}><span class="bn-pc">%</span>` : ''}</div>` +
        `<p class="bn-usage ${u.state}" role="status" aria-live="polite">${esc(u.text)}</p>` +
        `<div class="bn-l" id="bnDL">${esc(tr('Due', '預期交件'))} <span class="bn-opt">${esc(tr('empty = none', '不選 = 沒有'))}</span></div>` +
        `<div class="bn-chips" role="group" aria-labelledby="bnDL">${s.dueList.map(c => chip('due', c.id, tr(c.en, c.zh), s.due === c.id, dis)).join('')}` +
        `${chip('due', 'custom', tr('Custom', '自訂'), s.due === 'custom', dis)}` +
        `${s.due === 'custom' ? `<input id="bnDue" class="bn-in bn-dt" type="datetime-local" value="${esc(String(s.dueCustom || '').replace(' ', 'T'))}" aria-label="${esc(tr('Due date and time', '交件日期與時間'))}"${dis}>` : ''}` +
        `${s.due && s.due !== 'custom' && dueText ? `<span class="bn-due">${esc(dueText.length > 10 ? dueText : tr(`end of ${dueText}`, `${dueText} 當天結束前`))}</span>` : ''}</div>` +
        `<div class="bn-l" id="bnUL">${esc(tr('How urgent', '急不急'))} <span class="bn-opt">${esc(tr('empty = as the board works it out', '不選 = 看板自己算'))}</span></div>` +
        `<div class="bn-chips" role="group" aria-labelledby="bnUL">${[['urgent', 'Urgent', '緊急'], ['important', 'Important', '重要'], ['low', 'Not urgent', '不急']].map(([id, en, zh]) => chip('urgency', id, tr(en, zh), s.urgency === id, ` data-u="${id}"${dis}`)).join('')}</div>` +
        `<label class="bn-l" for="bnDone">${esc(tr('Counts as done when', '怎樣算做完'))} <span class="bn-opt">${esc(tr('empty = the owner decides', '不寫 = 負責的 bot 決定'))}</span></label>` +
        `<input id="bnDone" class="bn-in" type="text" maxlength="200" autocomplete="off" value="${esc(s.doneWhen)}" placeholder="${esc(tr('e.g. needs a screenshot', '例如：要截圖'))}"${dis}>` +
        `<div class="bn-chips bn-ex">${DONE_EXAMPLES.map(([en, zh]) => chip('done', tr(en, zh), tr(en, zh), false, dis)).join('')}</div>` +
        `<div class="bn-msg${s.bad ? ' bad' : ''}" role="status" aria-live="polite">${esc(busy ? tr('Opening…', '開卡中…') : s.msg)}</div>` +
        `<div class="bn-row"><button type="submit" class="wa ok bn-go"${dis}>${esc(tr('Open the card', '開卡'))}</button><button type="button" class="wa" data-bn="cancel"${dis}>${esc(tr('Cancel', '取消'))}</button>` +
        `<span class="bn-k">${esc(tr('Shift + Enter to open', 'Shift + Enter 開卡'))}</span></div></form>`;
    }

    // Repaint the form but keep what is being typed: the focused control, its caret, and the detail box's scroll.
    function paint(keepFocus = true) {
      if (!el) return;
      const form = el.querySelector('.bnf'), a = doc.activeElement, id = form && form.contains(a) ? a.id || '' : '',
        sel = id && a.selectionStart != null ? [a.selectionStart, a.selectionEnd] : null, key = !id && form && form.contains(a) && a.dataset ? [a.dataset.bn, a.dataset.v] : null;
      el.innerHTML = html();
      if (!keepFocus) return;
      let t = id ? el.querySelector('#' + id) : key && key[0] ? el.querySelector(`[data-bn="${key[0]}"][data-v="${CSS.escape(key[1] || '')}"], [data-bn="${key[0]}"]`) : null;
      if (t && !t.disabled && !t.hidden) { try { t.focus({ preventScroll: true }); if (sel && t.setSelectionRange) t.setSelectionRange(sel[0], sel[1]); } catch (e) {} }
    }

    function askUsage() {
      const h = host(), n = ++seq; S.usage = null;
      if (!h || typeof h.cardUsage !== 'function') { S.usage = { success: false }; return; }
      Promise.resolve(h.cardUsage(S.owner)).then(u => { if (n === seq && el) { S.usage = u || { success: false }; paint(); } },
        () => { if (n === seq && el) { S.usage = { success: false }; paint(); } });
    }

    function open() {
      if (el || !available()) return;
      S = fresh(); returnTo = doc.activeElement;
      el = doc.createElement('div'); el.className = 'bnf-back'; el.id = 'bnBack';
      (doc.getElementById('wall') || doc.body).appendChild(el);
      el.innerHTML = html();
      bind(); try { el.querySelector('#bnTitle').focus({ preventScroll: true }); } catch (e) {}
      const h = host();
      Promise.resolve(h.cardForm()).then(f => {
        if (!el || !f || !f.success) { if (el) { S.msg = (f && f.message) || ''; S.bad = !!S.msg; paint(); } return; }
        S.bots = Array.isArray(f.bots) ? f.bots : []; S.primary = f.primary || '';
        paint();
      }, () => {});
      askUsage();
    }
    function close() {
      if (!el) return;
      seq++; el.remove(); el = null; S = null; busy = false;
      const back = returnTo && returnTo !== doc.body && returnTo.isConnected ? returnTo : doc.querySelector('.bn-open');   // (WebKit leaves a clicked button unfocused: the body was active)
      if (back) { try { back.focus({ preventScroll: true }); } catch (e) {} }
      returnTo = null;
      if (env.changed) env.changed();
    }

    async function submit() {
      if (!el || busy) return;
      const p = payload(S);
      const fail = m => { S.msg = m; S.bad = true; busy = false; paint(); };
      if (!p.title) { fail(tr('Write what needs doing first.', '要先寫下要做什麼。')); const t = el.querySelector('#bnTitle'); if (t) t.focus(); return; }
      if (p.budget_pct != null && !(p.budget_pct >= 0 && p.budget_pct <= 100)) { fail(tr('The budget is a number from 0 to 100.', '預算要是 0 到 100 的數字。')); return; }
      busy = true; S.msg = ''; S.bad = false; paint();
      let r = null;
      try { r = await host().cardCreate(p); } catch (e) { r = { success: false, message: String(e) }; }
      if (!el) return;
      if (!r || !r.success) { fail((r && r.message) || tr('It did not work. Try again.', '沒有成功，再試一次。')); return; }
      const id = r.task && r.task.id;
      close();
      if (env.toast) env.toast(id ? tr(`Opened #${id}`, `已開卡 #${id}`) : tr('Card opened', '已開卡'));
      if (env.opened) env.opened(r);
    }

    function bind() {
      el.addEventListener('click', ev => {
        if (ev.target === el) { if (!busy) close(); return; }                       // the dark outside the form
        const b = ev.target.closest('[data-bn]'); if (!b || busy || b.disabled) return;
        const k = b.dataset.bn, v = b.dataset.v;
        if (k === 'cancel') { close(); return; }
        if (k === 'more') { S.more = !S.more; paint(); if (S.more) { const t = el.querySelector('#bnDetail'); if (t) t.focus(); } return; }
        if (k === 'budget') { S.budget = S.budget === v ? '' : v; paint(); if (v === 'custom' && S.budget) { const t = el.querySelector('#bnBudget'); if (t) t.focus(); } return; }
        if (k === 'due') { S.due = S.due === v ? '' : v; paint(); if (v === 'custom' && S.due) { const t = el.querySelector('#bnDue'); if (t) t.focus(); } return; }
        if (k === 'urgency') { S.urgency = S.urgency === v ? '' : v; paint(); return; }
        if (k === 'done') { S.doneWhen = v; paint(); }
      });
      el.addEventListener('input', ev => {
        const t = ev.target;
        if (t.id === 'bnTitle') S.title = t.value; else if (t.id === 'bnDetail') S.detail = t.value; else if (t.id === 'bnDone') S.doneWhen = t.value;
        else if (t.id === 'bnBudget') S.budgetCustom = t.value; else if (t.id === 'bnDue') S.dueCustom = t.value;
      });
      el.addEventListener('change', ev => {
        const t = ev.target;
        if (t.id === 'bnOwner') { S.owner = t.value; askUsage(); paint(); }
        else if (t.id === 'bnDue') { S.dueCustom = t.value; paint(); }
      });
      el.addEventListener('submit', ev => { ev.preventDefault(); submit(); });
      el.addEventListener('keydown', ev => {
        if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); if (!busy) close(); return; }     // only the form: not the card, not the board
        if (ev.isComposing || ev.keyCode === 229) return;                                                         // an IME choice is not a send
        const t = ev.target;
        if (ev.key === 'Enter' && (ev.shiftKey || ev.metaKey || ev.ctrlKey)) { ev.preventDefault(); submit(); return; }
        if (ev.key === 'Enter' && t.tagName === 'INPUT' && (t.id === 'bnTitle' || t.id === 'bnDone' || t.id === 'bnBudget')) { ev.preventDefault(); submit(); }
        if (ev.key === 'Tab') {                                                                                    // keep the focus in the form
          const f = [...el.querySelectorAll('input,select,textarea,button')].filter(x => !x.disabled && !x.hidden && x.offsetParent !== null);
          if (!f.length) return;
          const first = f[0], last = f[f.length - 1];
          if (ev.shiftKey && doc.activeElement === first) { ev.preventDefault(); last.focus(); } else if (!ev.shiftKey && doc.activeElement === last) { ev.preventDefault(); first.focus(); }
        }
      });
      if (env.paste) el.addEventListener('paste', env.paste);
    }

    return { btnHtml, open, close, isOpen: () => !!el, available, sig: () => (available() ? 'n' : ''), state: () => (S ? Object.assign({}, S) : null) };
  }

  root.SFBoardNew = Object.assign({ create }, pure);
  if (typeof module !== 'undefined' && module.exports) module.exports = root.SFBoardNew;
})(typeof window !== 'undefined' ? window : globalThis);
