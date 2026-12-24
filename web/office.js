(function (root) {
  'use strict';

  const pure = (root && root.SFOfficeCore) || require('./office_core.js');
  const { build, track, chatShape, CHAT_LIMIT, boardOf, schedShape, whoOf } = pure;
  if (typeof module !== 'undefined' && module.exports) { module.exports = pure; return; }

  const host = () => root.__sfHost || null;
  const api = () => (root.pywebview && root.pywebview.api) || null;
  const source = {
    state() {
      const B = root.SFBots || {}, st = (B.state && B.state()) || {};
      return { enabled: !!(B.enabled && B.enabled()), roster: st.roster || {}, primary: st.primary || '', primaries: st.primaries || [], peers: (B.peerBots && B.peerBots()) || {} };
    },
    tabs: () => pageTabs(),
    kit() { const B = root.SFBots || {}; return { palette: B.PALETTE || {}, shapes: Object.keys(B.SHAPES || {}), defaultAvatar: B.defaultAvatar }; },
    has(m) { const a = api(); return !!(a && a[m]); },
    async call(m, ...args) { const r = await api()[m](...args); return typeof r === 'string' ? JSON.parse(r) : r; },
  };
  const isZh = () => /^zh/i.test((host() && host().lang && host().lang()) || navigator.language || '');
  const t = (en, zh) => SFJa.pair(en, zh);
  const cfg = () => (host() && host().cfg()) || null;
  const enabled = () => { const c = cfg(); return !!(c && c.settings && c.settings.experimental_office === true); };

  let prefs = null, saveTimer = 0;
  const tzName = () => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (_) { return ''; } };
  let prefsAsk = null;
  function loadPrefs() { return prefs ? Promise.resolve(true) : (prefsAsk = prefsAsk || readPrefs().finally(() => { prefsAsk = null; })); }
  async function readPrefs() {
    if (prefs) return true;
    if (!source.has('office_prefs')) return false;
    try { const r = await source.call('office_prefs'); if (!r || r.success === false || typeof r.prefs !== 'object') return false; prefs = prefs || r.prefs || {}; return true; } catch (_) { return false; }
  }
  const clone = v => (v == null ? v : JSON.parse(JSON.stringify(v)));
  function savePrefs(now) {
    clearTimeout(saveTimer);
    const go = () => { saveTimer = 0; const a = api(); if (a && a.office_prefs_save && prefs) a.office_prefs_save(JSON.stringify(prefs)).catch(() => {}); };
    if (now) go(); else saveTimer = setTimeout(go, 400);
  }
  function sidOf(key) {
    const k = String(key || ''), H = host(), S = (H && H.sessions()) || {};
    if (k.startsWith('t:')) { const sid = k.slice(2); return S[sid] && !S[sid].isRemote ? sid : ''; }
    if (k.startsWith('b:')) {
      if (!source.state().enabled) return '';
      const hit = source.tabs().find(x => x.role === k.slice(2));
      return hit ? hit.sid : '';
    }
    return '';
  }
  function peerOf(key) {
    const m = /^([pq]):([^/]+)\/(.+)$/.exec(String(key || ''));
    if (!m) return null;
    const p = source.state().peers[m[2]];
    if (!p) return null;
    if (m[1] === 'q') return (p.tabs || {})[m[3]] ? { peer: m[2], rsid: m[3] } : null;
    const b = (p.bots || []).find(x => x && String(x.role) === m[3]);
    return b && b.sid && b.state !== 'asleep' ? { peer: m[2], rsid: String(b.sid), label: String(b.label || b.role) } : null;
  }
  const targetOf = key => { const sid = sidOf(key); return sid ? { sid } : peerOf(key); };
  const REMOTE_ARGS = { view: ['limit', 'rev'], send: ['text', 'clear_draft'], answer: ['n', 'qid'] };
  function callOn(tg, action, ...args) {
    if (tg.sid) return chatOf().call(tg.sid, action, ...args);
    const named = {};
    (REMOTE_ARGS[action] || []).forEach((n, i) => { named[n] = args[i]; });
    return api().link_chat(tg.peer, tg.rsid, action, JSON.stringify(named));
  }
  const lang = () => (host() && host().lang && host().lang()) || 'en';
  const chatOf = () => { const C = root.SFChat; return C && C.call && C.rules ? C : null; };
  const chatHost = {
    async view(key, rev, name) {
      const tg = targetOf(key), C = chatOf();
      if (!tg) return { ok: false, why: 'no_tab' };
      if (!C) return { ok: false, why: 'no_chat' };
      let r = null;
      try { r = JSON.parse(await callOn(tg, 'view', CHAT_LIMIT, rev || '')); } catch (_) { r = null; }
      if (!r || r.success === false) return { ok: false, why: (r && r.code) || 'error' };
      const st = tg.sid ? ((host().sessions() || {})[tg.sid] || {})._serverStatus : (r.unchanged ? null : { state: r.activity });
      const doing = st ? C.rules.plainDoing(st, lang()) : null;
      if (r.unchanged) return { ok: true, unchanged: true, rev: r.rev, doing };
      return Object.assign({ ok: true, doing, remote: !tg.sid }, chatShape(r, C.rules, lang(), name || '', Date.now()));
    },
    async send(key, text, clearDraft) {
      const tg = targetOf(key);
      if (!tg || !chatOf()) return { success: false, code: 'no_tab' };
      try { return JSON.parse(await callOn(tg, 'send', String(text || ''), !!clearDraft)); }
      catch (e) { return { success: false, message: String(e) }; }
    },
    async answer(key, n, qid) {
      const tg = targetOf(key);
      if (!tg || !chatOf()) return { success: false, code: 'no_tab' };
      try { return JSON.parse(await callOn(tg, 'answer', n, qid)); }
      catch (e) { return { success: false, message: String(e) }; }
    },
    has: key => !!targetOf(key),
    sidOf: key => { const tg = targetOf(key); return tg && tg.sid ? tg.sid : ''; },
    open(key) {
      const tg = targetOf(key), H = host();
      if (!tg || !H) return false;
      if (tg.sid) {
        if (!H.switchTab) return false;
        close();
        H.switchTab(tg.sid);
        return true;
      }
      if (!H.openRemote || !H.openRemote(tg.peer, tg.rsid, tg.label)) return false;
      close();
      return true;
    },
    openUrl(url) { if (/^https?:\/\//i.test(String(url || ''))) { try { api().open_url(String(url)); } catch (_) {} } },
    async attach(key, dataUrl, name) {
      const tg = targetOf(key), a = api();
      if (!tg || !a) return { ok: false, message: '' };
      let paths = [];
      try {
        if (dataUrl) { const p = await a.save_image(dataUrl); if (p && !/^ERROR/.test(String(p))) paths = [String(p)]; }
        else paths = JSON.parse((await a.get_clipboard_files()) || '[]');
      } catch (e) { return { ok: false, message: String(e) }; }
      if (!paths.length) return { ok: false, message: '' };
      if (tg.sid) return { ok: true, files: paths.map(p => ({ path: p, name: name || p.split(/[\\/]/).pop() })) };
      const out = [];
      for (const p of paths) {
        let r = null;
        try { r = JSON.parse(await a.link_send_file(tg.peer, p)); } catch (_) { r = null; }
        if (!r || !r.success || !r.saved) return { ok: false, message: (r && r.message) || '' , remote: true };
        out.push({ path: String(r.saved), name: name || p.split(/[\\/]/).pop() });
      }
      return { ok: true, files: out };
    },
    async dismiss(key) {
      const k = String(key || ''), H = host();
      if (k.startsWith('t:')) {
        const sid = sidOf(k);
        if (!sid || !H || !H.closeTab) return { ok: false };
        try { await H.closeTab(sid); return { ok: true }; } catch (e) { return { ok: false, message: String(e) }; }
      }
      const m = /^q:([^/]+)\/(.+)$/.exec(k);
      if (!m || !peerOf(k)) return { ok: false };
      try { const r = JSON.parse(await api().link_remote_close(m[1], m[2])); return { ok: r && r.success !== false, message: (r && r.message) || '' }; }
      catch (e) { return { ok: false, message: String(e) }; }
    },
  };
  // typed it (the chat panel's send; never clears the person's unsent draft), canRequest says whether it has a tab to reach.
  const boardHost = {
    async pastePaths(dataUrls) {
      const a = api(); if (!a) return { error: '' };
      try {
        if (!dataUrls || !dataUrls.length) return JSON.parse((await a.get_clipboard_files()) || '[]').map(String);
        const out = [];
        for (const u of dataUrls) {
          const r = JSON.parse(await a.task_save_image(u));
          if (!r || !r.success || !r.path) return { error: (r && r.code) || '' };
          out.push(String(r.path));
        }
        return out;
      } catch (e) { return { error: String(e) }; }
    },
    async detail(id) {
      try { return await source.call('task_detail', String(id)); }
      catch (e) { return { success: false, message: String(e) }; }
    },
    // a card that is on none of the board's lists (closed, or past the first hundred): the row the board draws, or null
    async card(id) {
      const r = await boardHost.detail(id), x = r && r.success && r.task;
      if (!x) return null;
      const shut = x.status === 'done' || x.status === 'dropped';
      return boardRows({ [!shut && x.kind === 'decision' && x.owner === 'user' ? 'decisions' : 'open']: [shut ? Object.assign({}, x, { due_at: 0 }) : x] })[0] || null;
    },
    async act(id, action, text) {
      try {
        const r = JSON.parse(await api().task_user_act(String(id), String(action), String(text || '')));
        if (r && r.success) { tasksAt = 0; setTimeout(() => { tick(); }, 250); }
        return r;
      } catch (e) { return { success: false, message: String(e) }; }
    },
    async tidy(days) {
      try {
        const r = JSON.parse(await api().task_tidy(days == null ? 3 : days));
        if (r && r.success) { tasksAt = 0; setTimeout(() => { tick(); }, 250); }
        return r;
      } catch (e) { return { success: false, message: String(e) }; }
    },
    async tableData(ids) {
      try { return JSON.parse(await api().task_table_data(JSON.stringify(ids || []))); }
      catch (e) { return { success: false, message: String(e) }; }
    },
    async answerAll(items) {
      try {
        const r = JSON.parse(await api().task_answer_all(JSON.stringify({ answers: items || [] })));
        if (r && (r.sent || r.failed)) { tasksAt = 0; setTimeout(() => { tick(); }, 250); }
        return r;
      } catch (e) { return { success: false, message: String(e) }; }
    },
    async cardForm() {
      try { return JSON.parse(await api().task_card_form()); }
      catch (e) { return { success: false, message: String(e) }; }
    },
    async cardUsage(role) {
      try { return JSON.parse(await api().task_card_usage(String(role || ''))); }
      catch (e) { return { success: false, message: String(e) }; }
    },
    async cardCreate(form) {
      try {
        const r = JSON.parse(await api().task_user_create(JSON.stringify(form || {})));
        if (r && r.success) { tasksAt = 0; setTimeout(() => { tick(); }, 250); }
        return r;
      } catch (e) { return { success: false, message: String(e) }; }
    },
    async relatedRequest(force) {
      try { return JSON.parse(await api().task_related_request(!!force)); }
      catch (e) { return { success: false, message: String(e) }; }
    },
    lineOf(mode, id, title, text) {
      const ttl = String(title || '').slice(0, 40), body = String(text || '');
      const skip = ['不用管', 'Not needed', '対応不要'].includes(body.trim());      // the table's 「不用管」 (board_table.js SKIP_WORDS): say what it means
      return mode === 'reply' ? `（看板）#${id}「${ttl}」我的回覆：${body}${skip ? '（＝這件不做、維持現狀；不是同意，不要因此動手）' : ''}` : `（看板）#${id}「${ttl}」${mode === 'done' ? '我做好了' : '留言'}${body ? '：' + body : ''}`;
    },
    askerOf(task) {
      const row = boardRows({ decisions: [task] })[0], k = row && row.requester_key;
      if (!k || k === 'user' || !chatHost.has(k)) return null;
      return { key: k, name: nameOfKey(k) || String(task.requester || '') };
    },
    askerMiss(task) {
      const raw = String((task && task.requester) || '');
      if (!raw || raw === 'user' || boardHost.askerOf(task)) return null;
      const row = boardRows({ decisions: [task] })[0], k = row && row.requester_key;
      return k ? { name: nameOfKey(k) || raw, why: t('no tab of theirs is open (resting)', '他現在沒有開著的分頁（在休息）') }
        : { name: raw, why: t('no bot or tab here has that name', '這台找不到這個名字的 bot 或分頁') };
    },
    async reply(task, text, tell) {
      const body = String(text || '').trim();
      if (!body) return { success: false, code: 'empty', message: t('Write your answer first.', '要先寫下你的決定或回答。') };
      const r = await boardHost.act(task.id, 'done', body);
      if (!r || !r.success) return r || { success: false };
      let told = null;
      if (tell) {
        const a = boardHost.askerOf(task);
        told = false;
        if (a) { const q = await chatHost.send(a.key, boardHost.lineOf('reply', task.id, task.title, body), false); told = !!(q && q.success !== false); }
      }
      return Object.assign({}, r, { told });
    },
    takeFocus() { const f = boardFocus; boardFocus = null; return f; },
    async schedules() {
      try { return schedShape(await source.call('schedules_list')); }
      catch (e) { return { ok: false, unsupported: false, configured: true, launchd_ok: true, rows: [], at: Date.now() }; }
    },
    async setEnabled(label, on) {
      try { return JSON.parse(await api().schedule_set_enabled(String(label), !!on)); }
      catch (e) { return { success: false, message: String(e) }; }
    },
    canRequest: key => chatHost.has(key),
    request: (key, text) => chatHost.send(key, text, false),
  };
  function boardRows(tasks) {
    const st = source.state(), on = st.enabled;
    const roster = on ? st.roster : {};
    const roles = Object.keys(roster).filter(r => roster[r] && roster[r].bot && !roster[r].bot.external);
    const tabs = source.tabs().map(x => Object.assign({}, x, on ? {} : { role: '', kind: x.kind === 'bot' ? 'temp' : x.kind }));
    return boardOf(Object.assign({ open: [], stuck: [], decisions: [] }, tasks), whoOf(roles, roster, tabs), Date.now()).all;
  }
  function nameOfKey(key) {
    const k = String(key || ''), st = source.state();
    if (k.startsWith('b:')) { const e = st.roster[k.slice(2)]; return String((e && e.label) || k.slice(2)); }
    if (k.startsWith('t:')) { const s = ((host() && host().sessions()) || {})[k.slice(2)]; return String((s && s.label) || k.slice(2)); }
    return '';
  }
  // `objs` are their declarations with the badge (office_objects, asked at open and at most every 30 s, never for the board alone); a
  const OBJECTS_MS = 30000;
  const objectsHost = {
    async call(name, ...args) {
      if (!source.has(name)) return { success: false };
      try { return (await source.call(name, ...args, isZh() ? 'zh' : 'en')) || { success: false }; } catch (e) { return { success: false, message: String(e) }; }
    },
    list: (id, q) => objectsHost.call('office_object_list', String(id), JSON.stringify(q || {})),
    item: (id, iid) => objectsHost.call('office_object_item', String(id), String(iid)),
    action: (id, iid, aid, args) => objectsHost.call('office_object_action', String(id), String(iid), String(aid), JSON.stringify(args || {})),
    view: id => objectsHost.call('office_object_view', String(id)),
    async live(id, on) {
      if (!source.has('office_object_live')) return { success: false };
      try { return (await source.call('office_object_live', String(id), !!on)) || { success: false }; } catch (e) { return { success: false }; }
    },
    async peerView(pid, sort) {
      if (!source.has('ops_peer_view')) return { success: false, code: 'old' };
      try { return (await source.call('ops_peer_view', String(pid), isZh() ? 'zh' : 'en', String(sort || ''))) || { success: false }; } catch (e) { return { success: false, code: 'offline' }; }
    },
    async peerLive(pid, on) {
      if (!source.has('ops_peer_live')) return { success: false };
      try { return (await source.call('ops_peer_live', String(pid), !!on)) || { success: false }; } catch (e) { return { success: false }; }
    },
  };
  function noteDeliv(d) {
    const o = d && objs.find(x => x.id === 'deliverables');
    if (!o) return;
    o.badge = Number(d.new) || 0; o.by_task = d.by_task || {};
    o.by_owner = {};
    for (const k of Object.keys(d.by_owner || {})) { const v = d.by_owner[k]; o.by_owner[k] = { label: v.label, count: v.count, new: v.new, closed: !!v.closed, types: v.types || [] }; }
  }
  async function refreshObjects(force) {
    if (!source.has('office_objects') || boardMode || (!force && Date.now() - objsAt < OBJECTS_MS)) return;
    objsAt = Date.now();
    const r = await objectsHost.call('office_objects');
    objs = r && r.success && Array.isArray(r.objects) ? r.objects : [];
  }
  const officeHost = {
    get: k => (prefs && Object.prototype.hasOwnProperty.call(prefs, k) ? clone(prefs[k]) : null),
    set: (k, v) => { prefs = prefs || {}; if (v == null) delete prefs[k]; else prefs[k] = clone(v); savePrefs(false); },
    lang: () => lang(),
    setTheme: id => setTheme(id),
    close: () => close(),
    boardOnly: () => boardMode,
    holidayPreview: () => holidayPreview || '',
    isBoardKey: e => !!(root.SFBoard && root.SFBoard.isKey && root.SFBoard.isKey(e)),
    uiScale: () => parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--ui-scale')) || 1,
    chat: chatHost,
    board: boardHost,
    objects: objectsHost,
    objectsChanged() { objsAt = 0; refreshObjects(true).then(() => { if (root.SFBoard && root.SFBoard.poll) root.SFBoard.poll(); }); },
    md: text => { const C = chatOf(); return C ? C.rules.md(String(text || ''), isZh()) : null; },
    sky: () => (source.has('office_sky') ? source.call('office_sky', tzName(), true).catch(() => null) : Promise.resolve(null)),
    editBot(role) {
      const B = root.SFBots;
      if (!(B && B.editBot && role)) return false;
      close();
      B.editBot(String(role));
      return true;
    },
  };

  let overlay = null, frame = null, timer = 0, busy = false, lastPush = null, boardMode = false, boardFocus = null, pendingFocus = '', focusTries = 0;
  let objs = [], objsAt = 0;
  let tasks = { open: [], stuck: [], decisions: [] }, tasksAt = 0, helpers = {}, peerTasks = {}, peerTasksAt = 0, peerOps = {}, peerOpsAt = 0, peerOpsBusy = false;
  const seen = {}, mem = {};
  const TICK_MS = 3000, TASKS_MS = 9000;

  // What the tab itself last said (the status monitor's `narration`), one plain line: what a 做完了 event shows. Never the
  function saidOf(s) {
    const n = String(((s && s._serverStatus) || {}).narration || ''), R = root.SFChat && root.SFChat.rules;
    try { return R && R.preview ? R.preview(n, 140, { agent: true, lang: lang() }) : n; } catch (_) { return n; }
  }
  function pageTabs() {
    const H = host(), S = (H && H.sessions()) || {}, B = root.SFBots;
    const order = ((H && H.order && H.order()) || Object.keys(S)).filter(sid => S[sid]);
    for (const sid of Object.keys(S)) if (order.indexOf(sid) < 0) order.push(sid);
    return order.filter(sid => !S[sid].isRemote).map(sid => {
      const s = S[sid] || {};
      let role = '', kind = 'terminal', line = '';
      try { role = (B && B.botOf && B.botOf(sid)) || ''; kind = (B && B.kindOf && B.kindOf(sid)) || 'terminal'; line = (B && B.previewOf && B.previewOf(sid)) || ''; } catch (_) {}
      return { sid, label: s.label || '', kind, role, dot: s._dotClass || '', cmd: s.cmd || '', line, said: saidOf(s), loop: (s._serverStatus || {}).loop || null };
    });
  }
  function snapshot() {
    const st = source.state();
    const snap = build({
      botsOn: st.enabled, roster: st.roster, primary: st.primary, primaries: st.primaries,
      tabs: source.tabs(), tasks, peers: st.peers, peerTasks, peerOps, helpers, seen,
      kit: source.kit(),
      now: Date.now(),
    });
    snap.objects = clone(objs);
    return track(mem, snap, Date.now());
  }
  // this computer's own ops board is on (it is in the objects) and never for the board alone. Not awaited by the tick: a computer that does not
  // answer takes up to 6 s, and the 3 s push must not wait for it. A failure keeps the last good summary for 150 s, then the TV says why it is grey.
  const peerOpsTiming = { every: 60000, keep: 150 };
  function peerOpsState(prev, r, now) {
    if (r && r.success) return Object.assign({ state: 'ok', at: now }, r);
    const code = r && r.code, state = code === 'old' || code === 'denied' || code === 'offline' ? code : 'error';
    if ((state === 'offline' || state === 'error') && prev && prev.state === 'ok' && now - prev.at < peerOpsTiming.keep) return prev;
    return { state: state === 'error' ? 'offline' : state, at: now };
  }
  function refreshPeerOps() {
    if (!source.has('ops_peer') || boardMode || peerOpsBusy || Date.now() - peerOpsAt < peerOpsTiming.every || !objs.some(o => o.id === 'ops')) return;
    const pids = Object.keys(source.state().peers);
    peerOpsAt = Date.now(); peerOpsBusy = true;
    Promise.all(pids.map(async pid => {
      let r = null;
      try { r = await source.call('ops_peer', pid, isZh() ? 'zh' : 'en'); } catch (_) { r = null; }
      if (!overlay || (r && r.code === 'off')) return;
      peerOps[pid] = peerOpsState(peerOps[pid], r, Date.now() / 1000);
    })).then(() => { for (const pid of Object.keys(peerOps)) if (pids.indexOf(pid) < 0) delete peerOps[pid]; }).catch(() => {}).then(() => { peerOpsBusy = false; });
  }
  async function refreshData() {
    if (!api()) return;
    if (source.has('tasks_overview') && Date.now() - tasksAt >= TASKS_MS) {
      tasksAt = Date.now();
      try {
        const r = await source.call('tasks_overview');
        if (r && r.success) { tasks = { open: r.open || [], stuck: r.stuck || [], decisions: r.decisions || [], tidy: r.tidy || null, totals: r.totals || null }; if (root.SFBoard) { root.SFBoard.note(tasks.decisions.length, tasks.decisions); if (root.SFBoard.noteDeliv) root.SFBoard.noteDeliv(r.deliverables); } noteDeliv(r.deliverables); }
      } catch (_) {}
    }
    // as the local tasks, never on the 3 s tick; the answer is the host's own (it caches what it read from the other computers).
    if (source.has('link_peer_tasks') && Date.now() - peerTasksAt >= TASKS_MS) {
      peerTasksAt = Date.now();
      try { const r = await source.call('link_peer_tasks'); if (r && r.peers && typeof r.peers === 'object') { peerTasks = r.peers; if (root.SFBoard && root.SFBoard.notePeers) root.SFBoard.notePeers(r.peers); } } catch (_) {}
    }
    await refreshObjects(false);
    refreshPeerOps();
    if (source.has('office_helpers') && !boardMode) {
      try { const r = await source.call('office_helpers'); if (r && r.success) helpers = r.helpers || {}; } catch (_) {}
    }
  }
  function push() {
    if (!frame) return false;
    let O = null;
    try { O = frame.contentWindow && frame.contentWindow.Office; } catch (_) { O = null; }
    if (!O || typeof O.update !== 'function') return false;
    lastPush = snapshot();
    try { O.update(lastPush); } catch (e) { try { api().js_debug('office', 'update failed: ' + e); } catch (_) {} }
    if (pendingFocus) {
      let done = false;
      try { done = !!(O.focus && O.focus(pendingFocus)); } catch (_) { done = false; }
      if (done || ++focusTries > 4) pendingFocus = '';
    }
    return true;
  }
  async function tick() {
    if (!overlay || busy || document.hidden) return;
    busy = true;
    try { await refreshData(); if (overlay) push(); } finally { busy = false; }
  }
  function onKey(e) {
    if (!overlay) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); return; }
    if (!overlay.contains(e.target)) e.stopPropagation();   // keys meant for the office never reach the terminal under it
  }
  function onVisible() { if (!document.hidden && overlay) tick(); }

  async function open(opts) {
    const bo = !!(opts && opts.board), fk = !bo && opts && opts.focus ? String(opts.focus) : '';
    if (overlay && fk && !boardMode) { pendingFocus = fk; focusTries = 0; push(); return; }
    if ((!bo && !enabled()) || overlay) return;
    if (!prefs && source.has('office_prefs')) {
      try { const r = await source.call('office_prefs'); prefs = (r && r.prefs) || {}; } catch (_) { prefs = {}; }
    }
    if (overlay && fk && !boardMode) { pendingFocus = fk; focusTries = 0; push(); return; }
    if (overlay || (!bo && !enabled())) return;
    boardMode = bo; pendingFocus = fk; focusTries = 0;
    tasksAt = 0; peerTasksAt = 0; peerTasks = {}; peerOps = {}; peerOpsAt = 0; objsAt = 0; objs = [];
    overlay = document.createElement('div');
    overlay.id = 'sfo-overlay';
    overlay.tabIndex = -1;
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    const nm = bo ? t('Board', '看板') : t('Office', '辦公室');
    overlay.setAttribute('aria-label', nm);
    if (bo) overlay.classList.add('sfo-board');
    overlay.innerHTML = `<iframe class="sfo-frame" src="office.html" title="${nm}"></iframe>` +
      (bo ? '' : `<button class="sfo-close" type="button" aria-label="${t('Close the office (Esc)', '關閉辦公室（Esc）')}" title="${t('Close (Esc)', '關閉（Esc）')}">${SFIcons.html('close')}</button>`);
    document.body.appendChild(overlay);
    frame = overlay.querySelector('iframe');
    const x = overlay.querySelector('.sfo-close');
    if (x) x.addEventListener('click', () => close());
    frame.addEventListener('load', async () => {
      try { frame.contentWindow.focus(); } catch (_) {}
      busy = true;
      try { await refreshData(); } finally { busy = false; }
      push();
    });
    root.addEventListener('keydown', onKey, true);
    document.addEventListener('visibilitychange', onVisible);
    timer = setInterval(tick, TICK_MS);
    try { overlay.focus(); } catch (_) {}
  }
  function close() {
    if (!overlay) return;
    clearInterval(timer); timer = 0;
    root.removeEventListener('keydown', onKey, true);
    document.removeEventListener('visibilitychange', onVisible);
    overlay.remove();
    overlay = null; frame = null; busy = false; boardMode = false; pendingFocus = '';
    if (saveTimer) savePrefs(true);
    try { const H = host(), s = H && H.sessions()[H.active()]; if (s && s.term) s.term.focus(); } catch (_) {}
  }

  function placeButton() {
    if (!enabled() && !boardMode) close();
    try { if (root.SFEntry) root.SFEntry.paint(); } catch (_) {}
    try { if (root.SFOfficeMini) root.SFOfficeMini.sync(true); } catch (_) {}
  }

  function injectSettings() {
    let sw = document.getElementById('setting-experimental-office');
    if (!sw) {
      const box = document.getElementById('sx-office');
      if (!box) return;
      const wrap = document.createElement('div');
      wrap.id = 'sfo-setting';
      wrap.className = 'sx-row';
      wrap.innerHTML =
        '<div class="sx-txt"><div class="sx-label sfo-label"></div><div class="sx-hint sfo-hint"></div></div>' +
        '<div class="sx-ctl"><button class="toggle-switch" id="setting-experimental-office" data-guide="office"></button></div>';
      box.appendChild(wrap);
      sw = wrap.querySelector('#setting-experimental-office');
      sw.addEventListener('click', async function () {
        this.classList.toggle('on');
        const c = cfg();
        if (!c) return;
        c.settings = c.settings || {};
        c.settings.experimental_office = this.classList.contains('on');
        try { await api().save_settings(JSON.stringify(c.settings)); } catch (_) {}
        placeButton();
      });
    }
    const wrap = document.getElementById('sfo-setting');
    wrap.querySelector('.sfo-label').textContent = t('Office: your bots at their desks (experimental)', '辦公室：bot 坐在自己的桌子前（實驗性）');
    wrap.querySelector('.sfo-hint').textContent = t(
      'The 辦公室 button at the top of the sidebar opens an office floor: bots (staff) at their desks, AI tabs that are not bots (interns) at a long table, a Claude Code tab\'s subagents (part-timers) beside it; who is busy, waiting on you or stuck. On for a new install.',
      '側欄最上面的「辦公室」鈕會打開一層辦公室：bot（正職）坐自己的桌子，不是 bot 的 AI 分頁（實習生）坐長桌，Claude Code 分頁派出去的 subagent（工讀生）站在旁邊；誰在忙、誰在等你、誰卡住，看圖就知道。新安裝預設打開。');
    sw.classList.toggle('on', enabled());
    injectShare();
    injectTheme();
    injectWeather();
    injectHoliday();
  }

  const THEMES = [['night', 'Night blue', '夜藍'], ['wood', 'Warm wood', '暖木'], ['nordic', 'Nordic light', '北歐淺色']];
  const themeNow = () => { const v = prefs && prefs.theme; return THEMES.some(x => x[0] === v) ? v : 'night'; };
  async function setTheme(id) {
    if (!THEMES.some(x => x[0] === id)) return false;
    if (!(await loadPrefs())) return false;            // never a lone key over the seats
    if (id === 'night') delete prefs.theme; else prefs.theme = id;
    savePrefs(true);
    try { if (frame && frame.contentWindow && frame.contentWindow.Office && frame.contentWindow.Office.setTheme) frame.contentWindow.Office.setTheme(id); } catch (_) {}
    try { document.dispatchEvent(new CustomEvent('sf-office-theme', { detail: id })); } catch (_) {}
    injectWeather();
    return true;
  }
  function injectTheme() {
    const box = document.getElementById('sx-office');
    if (!box) return;
    let row = document.getElementById('sfo-theme');
    if (!row) {
      row = document.createElement('div');
      row.id = 'sfo-theme';
      row.className = 'sx-row';
      row.innerHTML = '<div class="sx-txt"><div class="sx-label"></div><div class="sx-hint"></div></div>' +
        '<div class="sx-ctl"><select id="setting-office-theme" class="sx-input" data-guide="office-style"></select></div>';
      box.appendChild(row);
      row.querySelector('select').addEventListener('change', async function () {
        const want = this.value;
        if (!(await setTheme(want))) this.value = themeNow();
      });
      loadPrefs().then(() => { const sel = document.getElementById('setting-office-theme'); if (sel) sel.value = themeNow(); });
    }
    row.querySelector('.sx-label').textContent = t('Office style', '辦公室風格');
    row.querySelector('.sx-hint').textContent = t(
      'Changes only the look: floor, walls, furniture and the view outside the windows. Seats and what the colours of the screens, the red ! and the signs mean stay the same. The phone app shows the same style.',
      '只換外觀：地板、牆、家具和窗外的景。座位，以及螢幕顏色、紅色 !、牌子代表的意思都不變。手機 App 看到的是同一個風格。');
    const sel = row.querySelector('select');
    sel.innerHTML = THEMES.map(([id, en, zh]) => `<option value="${id}">${t(en, zh)}</option>`).join('');
    sel.value = themeNow();
    sel.setAttribute('aria-label', t('Office style', '辦公室風格'));
  }

  const weatherOn = () => { const c = cfg(); return !(c && c.settings && c.settings.office_weather === false); };
  let placeWords = '', placeAsked = false;
  function injectWeather() {
    const box = document.getElementById('sx-office');
    if (!box) return;
    let row = document.getElementById('sfo-weather');
    if (!row) {
      row = document.createElement('div');
      row.id = 'sfo-weather';
      row.className = 'sx-row';
      row.innerHTML = '<div class="sx-txt"><div class="sx-label"></div><div class="sx-hint"></div></div>' +
        '<div class="sx-ctl"><button type="button" class="toggle-switch" id="setting-office-weather" role="switch"></button></div>';
      box.appendChild(row);
      row.querySelector('button').addEventListener('click', async function () {
        const c = cfg(), a = api();
        if (!c || !a) return;
        c.settings = c.settings || {};
        c.settings.office_weather = !weatherOn();
        injectWeather();
        try { await a.save_settings(JSON.stringify(c.settings)); } catch (_) { }
      });
    }
    if (!placeAsked && source.has('office_sky')) {      // the place only: asking it never fetches weather
      placeAsked = true;
      source.call('office_sky', tzName(), false).then(r => {
        const p = r && r.place;
        if (p && isFinite(p.lat) && isFinite(p.lon)) {
          const ns = p.lat >= 0 ? t('N', '北緯') : t('S', '南緯'), ew = p.lon >= 0 ? t('E', '東經') : t('W', '西經');
          placeWords = isZh() ? `${p.tz || ''}（${ns} ${Math.abs(p.lat).toFixed(1)}°、${ew} ${Math.abs(p.lon).toFixed(1)}°）` : `${p.tz || ''} (${Math.abs(p.lat).toFixed(1)}° ${ns}, ${Math.abs(p.lon).toFixed(1)}° ${ew})`;
          injectWeather();
        }
      }).catch(() => {});
    }
    row.querySelector('.sx-label').textContent = t('Weather outside the windows', '窗外天氣');
    const where = placeWords ? t(`Where: ${placeWords}, from this computer's time zone. `, `位置：${placeWords}，由這台電腦的時區估算。`) : '';
    row.querySelector('.sx-hint').textContent = t(
      `In every style but Night blue, the sun and moon outside rise in the east and set in the west at this computer's place and time. With this on, the windows also show the weather there (clouds, rain, snow, fog, thunder). ${where}Weather from MET Norway (CC BY 4.0): ShellBot asks at most every 30 minutes, only while the office is open with such a style, and sends only this approximate place.`,
      `夜藍以外的風格，窗外的太陽、月亮依這台電腦的位置和時間東升西落。打開時窗外也照當地的天氣畫（雲、雨、雪、霧、打雷）。${where}天氣資料來自 MET Norway（挪威氣象局，CC BY 4.0）：只在辦公室開著、用這類風格時才問，最多每 30 分鐘一次，只送這個大約的位置。`);
    const sw = row.querySelector('.toggle-switch');
    sw.classList.toggle('on', weatherOn());
    sw.setAttribute('aria-checked', String(weatherOn()));
    sw.setAttribute('aria-label', row.querySelector('.sx-label').textContent);
  }

  // in memory and handed to the office page (never written), so it is gone with the app. The festivals in the list are the ones that have
  // drawings (SFOfficeHolidays.readyList). The phone app only reads the mode; it never shows this control.
  let holidayPreview = '';
  const holidayMode = () => (prefs && prefs.holiday === 'off' ? 'off' : 'auto');
  const pushHoliday = () => { try { const o = frame && frame.contentWindow && frame.contentWindow.Office; if (o && o.setHoliday) o.setHoliday({ mode: holidayMode(), preview: holidayPreview || null }); } catch (_) {} };
  async function setHolidayMode(m) {
    if (m !== 'auto' && m !== 'off') return false;
    if (!(await loadPrefs())) return false;            // never a lone key over the seats
    if (m === 'auto') delete prefs.holiday; else prefs.holiday = 'off';
    savePrefs(true);
    pushHoliday();
    return true;
  }
  function injectHoliday() {
    const box = document.getElementById('sx-office');
    if (!box || !root.SFOfficeHolidays) return;
    let row = document.getElementById('sfo-holiday');
    if (!row) {
      row = document.createElement('div');
      row.id = 'sfo-holiday';
      row.className = 'sx-row';
      row.innerHTML = '<div class="sx-txt"><div class="sx-label"></div><div class="sx-hint"></div></div>' +
        '<div class="sx-ctl"><select id="setting-office-holiday" class="sx-input" data-guide="office-holidays"></select> ' +
        '<select id="setting-office-holiday-preview" class="sx-input"></select></div>';
      box.appendChild(row);
      row.querySelector('#setting-office-holiday').addEventListener('change', async function () {
        if (!(await setHolidayMode(this.value))) this.value = holidayMode();
      });
      row.querySelector('#setting-office-holiday-preview').addEventListener('change', function () { holidayPreview = this.value; pushHoliday(); });
      loadPrefs().then(() => { const sel = document.getElementById('setting-office-holiday'); if (sel) sel.value = holidayMode(); });
    }
    row.querySelector('.sx-label').textContent = t('Festival decorations', '節慶裝飾');
    row.querySelector('.sx-hint').textContent = t(
      'On the days of a festival the office wears its decorations: Christmas (Dec 1–26) and New Year (Dec 31 – Jan 1) so far, more to come. Hats go over the heads and nobody\'s own accessories change. Auto follows the date; Off turns them off. The second list shows a festival right now, for trying it out (not saved).',
      '節慶那幾天，辦公室會換上應景的裝飾：目前有聖誕節（12/1–12/26）和新年（12/31–1/1），之後會陸續增加。帽子是戴在頭上，大家自己的配件不會被換掉。「自動」依日期，「關閉」就都不放。第二個選單可以立刻看某個節慶的樣子，試完不會存起來。');
    const mode = row.querySelector('#setting-office-holiday'), pv = row.querySelector('#setting-office-holiday-preview');
    mode.innerHTML = `<option value="auto">${t('Auto (by date)', '自動（依日期）')}</option><option value="off">${t('Off', '關閉')}</option>`;
    mode.value = holidayMode();
    mode.setAttribute('aria-label', t('Festival decorations', '節慶裝飾'));
    pv.innerHTML = `<option value="">${t('Preview: none', '預覽：不看')}</option>` +
      root.SFOfficeHolidays.readyList().map(f => `<option value="${f.id}">${t('Preview: ', '預覽：')}${t(f.name.en, f.name.zh)}</option>`).join('');
    pv.value = holidayPreview;
    pv.setAttribute('aria-label', t('Preview a festival now', '立刻預覽節慶'));
  }

  function shareOff() { const c = cfg(); return !!(c && c.settings && c.settings.link_share_tasks_off === true); }
  function injectShare() {
    const box = document.getElementById('sx-office');
    if (!box) return;
    let row = document.getElementById('sfo-share');
    if (!row) {
      row = document.createElement('div');
      row.id = 'sfo-share';
      row.className = 'sx-row';
      row.innerHTML = '<div class="sx-txt"><div class="sx-label"></div><div class="sx-hint"></div></div>' +
        '<div class="sx-ctl"><button type="button" class="toggle-switch" id="setting-link-share-off" role="switch"></button></div>';
      box.appendChild(row);
      row.querySelector('#setting-link-share-off').addEventListener('click', async function () {
        const c = cfg(), a = api();
        if (!c || !a) return;
        c.settings = c.settings || {};
        c.settings.link_share_tasks_off = !shareOff();
        injectShare();
        try { await a.save_settings(JSON.stringify(c.settings)); } catch (_) { }
      });
    }
    row.querySelector('.sx-label').textContent = t("Don't share tasks with paired computers", '不分享任務給隔壁電腦');
    row.querySelector('.sx-hint').textContent = t(
      "A paired computer's office and board can't see this one's whiteboard; they say it is not open to them.",
      '開啟後，配對的電腦在辦公室和看板上看不到這台的白板，會顯示「這台沒有開放」。');
    const sw = row.querySelector('.toggle-switch');
    sw.classList.toggle('on', shareOff());
    sw.setAttribute('aria-checked', String(shareOff()));
    sw.setAttribute('aria-label', row.querySelector('.sx-label').textContent);
  }

  function boot(tries) {
    const H = host();
    if (!H || !H.cfg() || !api()) {
      if (tries < 240) setTimeout(() => boot(tries + 1), 250);
      return;
    }
    injectSettings();
    placeButton();
    const s = document.getElementById('btn-settings');
    if (s) s.addEventListener('click', () => setTimeout(() => { injectSettings(); placeButton(); }, 0));
  }

  function toggleBoard(focus) { try { frame.contentWindow.Office.board(focus); } catch (_) {} }
  function openBoard(focus) {
    const f = focus && (focus.task != null || focus.peer) ? { task: focus.task != null ? Number(focus.task) : null, peer: focus.peer ? String(focus.peer) : '' } : null;
    if (!overlay) { boardFocus = f; return open({ board: true }); }
    if (f) toggleBoard(f);
    return undefined;
  }
  root.SFOffice = Object.assign({ host: officeHost, open, close, isOpen: () => !!overlay, isBoard: () => !!overlay && boardMode,
                                  openBoard, toggleBoard, refresh: tick, boardRows,
                                  lastSnapshot: () => clone(lastPush), placeButton, peerOpsTiming,
                                  themeId: async () => { await loadPrefs(); return themeNow(); } }, pure);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => boot(0));
  else boot(0);
})(typeof window !== 'undefined' ? window : globalThis);
