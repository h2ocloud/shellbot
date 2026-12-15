/* The external-bot source of web/chat.js (docs/bots.md, "Talking to an external bot").
 *
 * An external bot has no tab. chat.js shows its conversation the way it shows any other conversation, through the
 * same seam a paired computer's tab uses (`call(sid, action, ...)`): the conversation gets the id `ext:<role>` and
 * this file answers for it. Nothing here draws a bubble; it only
 *   - turns bots_external_chat's rows into the turns chat_rules.buildTimeline knows (`ext_you`, `ext_bot`),
 *   - sends through bots_external_send (a failed send is a stored turn with its reason; "send again" is the person's click),
 *   - draws the collapsible "Connection" section: webhook state, copy the routine instructions, Edit, and the
 *     tab-to-bot messages the old panel listed.
 * What the bot wrote is untrusted: it reaches the page only as text (chat_rules.md escapes first and links only http/https).
 */
(function (root) {
  'use strict';
  if (typeof document === 'undefined' || !root) return;
  const PREFIX = 'ext:';
  const isSid = sid => typeof sid === 'string' && sid.startsWith(PREFIX);
  const roleOf = sid => String(sid).slice(PREFIX.length);
  const sidOf = role => PREFIX + role;
  let env = null;                       // { api, T, esc, redraw } from chat.js
  const T = (en, zh) => env.T(en, zh);
  const esc = s => env.esc(s);
  const objs = new Map();
  const conn = new Map();               // role -> { open, info, msg, tone }

  function entry(role) {
    const B = root.SFBots;
    const st = B && B.state && B.state();
    return (st && st.roster && st.roster[role]) || null;
  }
  const known = role => !!(entry(role) && entry(role).bot && entry(role).bot.external);
  const labelOf = role => (entry(role) && entry(role).label) || role;
  function session(role) {              // the stand-in for a tab in chat.js's tables: one object per role, so it compares equal
    let o = objs.get(role);
    if (!o) objs.set(role, o = { cmd: '', isExtBot: true, role, _serverStatus: {} });
    o.label = labelOf(role);
    return o;
  }
  function face(role) {
    const B = root.SFBots;
    const e = entry(role) || {};
    if (!B || !B.enabled || !B.enabled()) return '';
    try { return (B.faceSvg && B.faceSvg(e.bot && e.bot.avatar, { seed: role })) || ''; } catch (_) { return ''; }
  }
  const state = role => { let c = conn.get(role); if (!c) conn.set(role, c = { open: false, info: null, msg: '', tone: '' }); return c; };

  async function view(role, rev) {
    const r = JSON.parse(await env.api().bots_external_chat(role, rev || ''));
    if (!r || r.success === false || r.unchanged) return r || { success: false };
    const who = labelOf(role);
    return {
      success: true, rev: r.rev, readable: true, provider: 'ext', activity: '', decision: null,
      turns: (r.turns || []).map(t => ({ kind: t.who === 'bot' ? 'ext_bot' : 'ext_you', who, id: t.id, text: t.text, ts: t.at,
                                         status: t.status, reason: t.reason || '' })),
      ext: { waiting: r.waiting || null, error: r.error || '' },
    };
  }
  // A failed send is already a stored turn (with its reason), so a send that reached the store is "recorded" to chat.js.
  async function send(role, text, retry) {
    const a = env.api();
    const r = JSON.parse(await (retry ? a.bots_external_send(role, text, retry) : a.bots_external_send(role, text)));
    return { success: true, recorded: true, sent: !!r.success, message: r.message || '' };
  }
  function call(sid, action, args) {
    const role = roleOf(sid);
    const done = o => JSON.stringify(o);
    if (action === 'view') return view(role, args[1]).then(done);
    if (action === 'send') return send(role, args[0], args[2]).then(done);
    return Promise.resolve(done({ success: false }));
  }

  // ── the Connection section ──
  const code = s => `<code>${esc(s)}</code>`;
  function summary(role) {
    const ext = ((entry(role) || {}).bot || {}).external || {};
    if (ext.kind === 'local-dot') return { ok: true, text: T('Local mailbox', '本機收件匣') };
    if (ext.unsupported) return { ok: false, text: T('Address not supported', '位址不支援') };
    return { ok: !!ext.url_set, text: `${T('Webhook', 'Webhook')}${T(': ', '：')}${ext.url_set ? T('set', '已設定') : T('not set', '還沒設定')}` };
  }
  function notes(role) {
    const ext = ((entry(role) || {}).bot || {}).external || {};
    if (ext.kind === 'local-dot') {
      return `<p class="sfb-note" data-guide="dot-local-mailbox">${esc(T('Messages stay on this Mac until you ask Dot in ChatGPT to pick them up. Dot is not woken automatically.', '訊息會留在這台 Mac，請在 ChatGPT 叫 Dot 來收件。不會自動喚醒 Dot。'))}</p>`;
    }
    if (ext.unsupported) {
      return `<p class="sfb-note"><b class="cx-bad">${esc(T('Address not supported', '位址不支援'))}</b>${T(': ', '：')}${esc(T(
        'this bot has an address this version cannot send to (not an http:// or https:// webhook), so messages to it are refused. Edit it and paste a webhook, or delete it. Its settings are kept as they are.',
        '這個 bot 的位址這版送不了（不是 http:// 或 https:// 開頭的 webhook），傳給它的訊息都會被拒。請到「編輯」改貼 webhook，或刪掉它。它的設定原樣保留。'))}</p>`;
    }
    return `<p class="sfb-note">${T(`This bot is not in ShellBot. When a tab reaches it with ${code(`sfctl a2a-send ${role} "…"`)}, ShellBot POSTs its webhook; to answer or hand work off, it runs ${code(`sfctl a2a-send --as ${role} …`)} on this Mac (local execution).`,
        `這個 bot 不在 ShellBot 裡。分頁用 ${code(`sfctl a2a-send ${role} "…"`)} 找它時，ShellBot 會 POST 到它的 webhook；它要回覆或派工，就在這台 Mac 用「本機執行」跑 ${code(`sfctl a2a-send --as ${role} …`)}。`)}</p>` +
      `<p class="sfb-note">Webhook${T(': ', '：')}${ext.url_set ? `<b class="cx-ok">${esc(T('set', '已設定'))}</b> (${esc(ext.url_mask || '')})`
        : `<b class="cx-bad">${esc(T('not set', '還沒設定'))}</b>${esc(T(": paste the routine's webhook URL and key under Edit", '：到「編輯」貼上 routine 的 webhook URL 和 key'))}`}</p>`;
  }
  function logHtml(info) {
    const rows = ((info && info.log) || []).map(x =>
      `<div class="cx-log-item"><b>${esc(x.from_label || x.from_sid || '?')}${x.kind === 'result' ? esc(T(' replied', ' 回覆')) : ' → ' + esc(x.target || '')}</b>` +
      `<span>${esc(x.kind === 'failed' ? T('failed: ', '失敗：') + (x.reason || '') : (x.text || ''))}</span></div>`).join('');
    return `<div class="cx-log-head">${esc(T('Messages with your tabs', '和你的分頁之間的訊息'))}</div>` +
      (rows || `<span class="sfb-note">${esc(T('No messages yet', '還沒有往來紀錄'))}</span>`);
  }
  async function ensureInfo(role) {
    const c = state(role);
    if (c.info || c.loading) return;
    c.loading = true;
    try { c.info = JSON.parse(await env.api().bots_external_info(role)); } catch (_) { c.info = { success: false }; }
    c.loading = false;
    env.redraw();
  }
  function renderConn(el, role) {
    const c = state(role);
    const sum = summary(role);
    if (c.open) ensureInfo(role);
    const caret = root.SFIcons ? root.SFIcons.html(c.open ? 'chev-down' : 'chev-right') : (c.open ? '▾' : '▸');
    const html = `<div class="cx-bar"><button class="cx-toggle" data-act="ext-conn" aria-expanded="${c.open}">` +
      `<span class="cm-caret">${caret}</span>${esc(T('Connection', '連線'))}</button>` +
      `<span class="cx-pill ${sum.ok ? 'is-ok' : 'is-bad'}">${esc(sum.text)}</span></div>` +
      (c.open ? `<div class="cx-body">${notes(role)}<div class="cx-row">` +
        `<button class="btn btn-ghost" data-act="ext-routine" title="${esc(T('Paste it into the Grok Bot routine', '複製貼到 Grok Bot routine 的指令'))}">${esc(T('Copy routine instructions', '複製 routine 指令'))}</button>` +
        `<button class="btn btn-ghost" data-act="ext-edit">${esc(T('Edit', '編輯'))}</button></div>` +
        `<div class="cx-msg ${c.tone}" id="cx-msg">${esc(c.msg)}</div>` +
        `<div class="cx-log">${logHtml(c.info)}</div></div>` : '');
    if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
  }
  async function click(act, role) {
    const c = state(role);
    if (act === 'ext-conn') { c.open = !c.open; c.msg = ''; env.redraw(); return true; }
    if (act === 'ext-edit') { if (root.SFBots && root.SFBots.editBot) root.SFBots.editBot(role); return true; }
    if (act === 'ext-routine') {
      if (!c.info) await ensureInfo(role);
      const text = (c.info && c.info.routine) || '';
      try {
        await navigator.clipboard.writeText(text);
        c.tone = 'ok';
        c.msg = T("Copied: paste it into that routine's instructions in Grok Bot", '已複製，貼到 Grok Bot 那個 routine 的指令欄');
      } catch (_) { c.tone = 'warn'; c.msg = text; }
      env.redraw();
      return true;
    }
    return false;
  }
  function open(role, opts) {
    if (opts && opts.connection) state(role).open = true;
  }

  root.SFChatExt = { PREFIX, isSid, roleOf, sidOf, known, session, face, labelOf, call, renderConn, click, open,
                     init: e => { env = e; } };
})(typeof window !== 'undefined' ? window : null);
