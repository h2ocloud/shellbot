/* The Grok Bot card and the Dot / Muse cards: Settings → Connect, under the catalog (docs/bots.md, grok_link.py, api_grok.py).
 *
 * Grok Bot, three steps, a fold and a status line: 1 make a routine with a Webhook trigger and paste its address and key (saved as
 * an external bot; the key goes to the key store and is never shown again), with one checkbox, UNCHECKED until you tick it, that
 * turns the reply address on when you save (replies over Tailscale, the same switch as ever); once it is on, the routine
 * instructions can be copied (the reply address and token are put on the clipboard by Python; this file never holds a token),
 * 2 add the Grok Bot device to your Tailscale network (links, and the state of the device read from Tailscale), 3 test the
 * connection (one message through the webhook, up to five minutes for its code to come back, and the leg that failed). Each step
 * shows a check icon when it is done. 「進階」 (closed) holds the name, the Tailscale access rule, the new reply token and
 * Disconnect. A line at the top says: webhook set, listening, device online, last round trip, and the shared Grok weekly pool.
 * Nothing here pings by itself: a message costs the shared pool, so the status is the free checks plus the last round trip.
 * New reply token and Disconnect ask first (SFDialog). Saving never turns replies on by itself: only the ticked box does.
 * Dot and Muse are cards that say 「尚未開放」 with one line why, and nothing to press.
 *
 * It mounts itself under #settings-panel-connect (connect.js's catalog is untouched), asks grok_link_state when the card is
 * visible and every 5 s while it stays visible (2 s while a test runs), and the pool reading at most every minute. Every link
 * goes through grok_link_open(id) with a fixed id: the page never hands Python a URL. Words follow the page: t(english, chinese).
 */
(function (root) {
  'use strict';
  const doc = root.document;
  if (!doc) return;
  const api = () => (root.pywebview && root.pywebview.api) || null;
  const t = (en, zh) => SFJa.pair(en, zh);
  const fill = (text, ...vals) => SFJa.fill(text, vals);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const lang = () => (/^zh/i.test((root.__sfHost && root.__sfHost.lang && root.__sfHost.lang()) || (root.navigator && root.navigator.language) || '') ? 'zh' : 'en');
  const POLL_MS = 5000, POLL_TEST_MS = 2000, POOL_MS = 60000;

  let sec = null, state = null, pool = null, poolAt = 0, visible = false, timer = 0, busy = false, toastEl = null, toastTimer = 0;
  const form = { name: '', url: '', key: '', reply: null };   // reply: null follows the saved switch; true / false is the box as ticked
  let formTouched = false;

  const ERR = {
    bad_url: () => t('The webhook address must start with https://', 'webhook 位址要以 https:// 開頭。'),
    key_required: () => t('Paste the routine key too.', '請一併貼上 routine 的 key。'),
    name_taken: () => t('That name belongs to another bot. Pick another name.', '這個名字是別的 bot 在用，請換一個。'),
    name_fixed: () => t('The name cannot change once saved.', '存好之後名字就不能改了。'),
    bad_name: () => t('That name cannot be used.', '這個名字不能用。'),
    no_bot: () => t('Save the webhook first (step 1).', '請先存好 webhook（步驟 1）。'),
    no_token: () => t('Tick the reply box in step 1 and save first.', '請先在步驟 1 勾選回覆並儲存。'),
    no_dns: () => t('Tailscale has no MagicDNS name for this computer, so Grok Bot has no address to use.', 'Tailscale 沒有這台電腦的 MagicDNS 名稱，Grok Bot 就沒有位址可以用。'),
    copy_failed: () => t('Could not copy to the clipboard.', '複製到剪貼簿失敗。'),
    store_failed: () => t('The key store refused it.', '鑰匙圈不收這筆資料。'),
    busy: () => t('A test is already running.', '已經有一個測試在跑了。'),
    open_failed: () => t('Could not open it.', '打不開。'),
  };
  const errText = r => (r && ERR[r.code] ? ERR[r.code]() : (r && r.error) || t('Something went wrong.', '出了點問題。'));

  function toast(text, bad) {
    if (!toastEl) { toastEl = doc.createElement('div'); toastEl.className = 'gl-toast'; doc.body.appendChild(toastEl); }
    toastEl.classList.toggle('bad', !!bad);
    toastEl.textContent = text;
    toastEl.style.display = 'block';
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toastEl.style.display = 'none'; }, 3600);
  }
  async function call(name, ...args) {
    const a = api();
    if (!a || !a[name]) return { ok: false, code: 'error', error: '' };
    try { return JSON.parse(await a[name](...args)); } catch (_) { return { ok: false, code: 'error', error: '' }; }
  }
  const confirmIt = (msg, ok) => {
    if (typeof SFDialog === 'undefined') return Promise.resolve(false);
    return SFDialog.confirm(msg, { ok, cancel: t('Cancel', '取消') });
  };
  const link = (id, label) => '<button type="button" class="gl-link" data-open="' + id + '">' + esc(label) + '</button>';
  const btn = (act, label, cls) => '<button type="button" class="btn ' + (cls || 'btn-ghost') + ' gl-btn" data-act="' + act + '">' + esc(label) + '</button>';
  const chip = (tone, label, id) => '<span class="gl-chip ' + tone + '"' + (id ? ' data-chip="' + id + '"' : '') + '>' + esc(label) + '</span>';

  // ── the test's words: which leg failed ──
  const LEGS = ['webhook', 'endpoint', 'device', 'reply'];
  function legName(l) {
    return { webhook: t('Webhook', 'Webhook'), endpoint: t('Reply address', '回覆位址'), device: t('Grok device', 'Grok 裝置'), reply: t('Reply', '回覆') }[l];
  }
  function failText(s) {
    const k = s.leg + '/' + s.detail;
    const M = {
      'webhook/not_set': () => t('The webhook is not set. Save it in step 1.', '還沒設定 webhook，請在步驟 1 存好。'),
      'webhook/not_2xx': () => t('The webhook did not answer with a success code. Check the address and the key of the routine.', 'webhook 沒有回成功碼。請檢查 routine 的位址和 key。'),
      'a2a_off/': () => t('A2A is off, so a reply could not be delivered. Turn on A2A in Settings → Advanced and test again.', 'A2A 是關的，回覆會送不進來。請到 設定 → 進階 打開 A2A 再測一次。'),
      'endpoint/switch_off': () => t('The reply address is off. Tick the reply box in step 1 and save.', '回覆位址是關的，請在步驟 1 勾選回覆並儲存。'),
      'endpoint/no_ip': () => t('This computer has no Tailscale address, so the reply address is not listening.', '這台電腦沒有 Tailscale 位址，回覆位址沒有在聽。'),
      'endpoint/waiting_ip': () => t('This computer has no Tailscale address, so the reply address is not listening.', '這台電腦沒有 Tailscale 位址，回覆位址沒有在聽。'),
      'endpoint/cannot_bind': () => t('The reply address could not start listening on its port (is something else using it?).', '回覆位址沒辦法在它的埠上開始聽（有別的程式佔用嗎？）。'),
      'endpoint/no_dns': () => t('Tailscale has no MagicDNS name for this computer. Turn MagicDNS on in Tailscale, then test again.', 'Tailscale 沒有這台電腦的 MagicDNS 名稱。請在 Tailscale 打開 MagicDNS 再測一次。'),
      'device/no_device': () => t('No Grok Bot device is in your Tailscale network, so it cannot reach this computer. Do step 2, then test again.', 'Tailscale 網路裡沒有 Grok Bot 的裝置，它就連不到這台電腦。請做完步驟 2 再測。'),
      'reply/device_offline': () => t('No reply in five minutes, and the Grok device shows offline.', '五分鐘內沒有回覆，而且 Grok 裝置顯示離線。'),
      'reply/timeout': () => t('No reply in five minutes. The webhook was accepted, so check the routine and that its instructions are the copied ones.', '五分鐘內沒有回覆。webhook 有收到，請檢查 routine 和裡面是不是貼了複製的指令。'),
      'reply/wrong_text': () => t('A reply came back, but without the test code. The path works; the routine answered something else.', '有回覆回來，但沒有測試代碼。路是通的，是 routine 回了別的內容。'),
      'cancelled/': () => t('Test stopped.', '測試已停止。'),
    };
    return (M[k] || M[s.leg + '/'] || (() => t('The test failed.', '測試沒通過。')))();
  }
  function legsHtml(s) {
    const failing = s && s.state === 'failed' ? s.leg : '';
    const reached = s && s.state === 'ok' ? LEGS.length : (s && s.state === 'running' ? (s.phase === 'waiting' ? 3 : (s.phase === 'sending' ? 1 : 0)) : (failing ? LEGS.indexOf(failing) : 0));
    return '<ol class="gl-legs">' + LEGS.map((l, i) => {
      const bad = failing === l || (failing === 'a2a_off' && l === 'endpoint');
      const ok = s && !bad && (s.state === 'ok' || i < reached);
      return '<li class="' + (bad ? 'bad' : ok ? 'ok' : (s && s.state === 'running' && i === reached ? 'cur' : '')) + '" data-leg="' + l + '"><span class="gl-leg-dot">' + (bad ? SFIcons.html('close') : ok ? SFIcons.html('check') : (i + 1)) + '</span>' + esc(legName(l)) + '</li>';
    }).join('') + '</ol>';
  }
  const clock = secs => Math.floor(secs / 60) + ':' + String(secs % 60).padStart(2, '0');

  function ago(ts) {
    if (!ts) return t('never', '還沒有');
    const secs = Math.max(0, Math.floor(Date.now() / 1000 - ts));
    if (secs < 90) return t('just now', '剛剛');
    if (secs < 3600) return fill(t('{} min ago', '{} 分鐘前'), Math.round(secs / 60));
    if (secs < 86400) return fill(t('{} h ago', '{} 小時前'), Math.round(secs / 3600));
    return fill(t('{} d ago', '{} 天前'), Math.round(secs / 86400));
  }

  // ── the card ──
  function shell() {
    const head = (n, w) => '<div class="gl-st"><span class="gl-n" data-n="' + n + '">' + n + '</span><span data-w="' + w + '"></span></div>';
    sec.innerHTML =
      '<div class="gl-head"><h3 data-w="h"></h3><p class="gl-intro" data-w="intro"></p></div>' +
      '<div class="gl-card gl-grok" id="gl-grok">' +
      '<div class="gl-title"><span class="gl-name" data-w="gname"></span><span id="gl-state"></span></div>' +
      '<div class="gl-status" id="gl-status"></div><div class="gl-pool" id="gl-pool"></div>' +
      '<ol class="gl-steps">' +
      '<li class="gl-step" data-step="1">' + head(1, 's1') + '<div class="gl-body"><div><span id="gl-l1"></span></div>' +
      '<div class="gl-form"><label><span data-w="furl"></span><input id="gl-url" type="text" autocomplete="off" spellcheck="false" placeholder="https://…"></label>' +
      '<label><span data-w="fkey"></span><input id="gl-key" type="password" autocomplete="off" spellcheck="false"></label></div>' +
      '<label class="gl-check"><input type="checkbox" id="gl-reply"><span data-w="reply"></span></label>' +
      '<div class="gl-hint" id="gl-noreply" data-w="noreply"></div>' +
      '<div class="gl-row"><span id="gl-save"></span><span class="gl-muted" id="gl-saved"></span></div>' +
      '<div class="gl-copy" id="gl-copy"><div class="gl-hint" data-w="copyhint"></div><div class="gl-row" id="gl-s4btns"></div><div class="gl-warn" data-w="warn"></div></div>' +
      '</div></li>' +
      '<li class="gl-step" data-step="2">' + head(2, 's2') + '<div class="gl-body">' +
      '<div class="gl-hint" data-w="s2d"></div><div class="gl-row" id="gl-l3"></div><div class="gl-row" id="gl-dev"></div></div></li>' +
      '<li class="gl-step" data-step="3">' + head(3, 's3') + '<div class="gl-body">' +
      '<div class="gl-row" id="gl-testbtns"></div><div class="gl-hint" id="gl-testwhy"></div><div id="gl-test"></div></div></li></ol>' +
      '<details class="gl-adv" id="gl-adv"><summary data-w="adv"></summary><div class="gl-advbody">' +
      '<div class="gl-form"><label><span data-w="fname"></span><input id="gl-name" type="text" maxlength="40" autocomplete="off" spellcheck="false"></label></div>' +
      '<div class="gl-acl"><div class="gl-h" data-w="aclh"></div><pre class="gl-pre" id="gl-acl"></pre><div class="gl-row"><span id="gl-aclbtn"></span><span class="gl-muted" data-w="aclw"></span></div></div>' +
      '<div class="gl-row gl-advbtns" id="gl-advbtns"></div></div></details></div>' +
      '<div class="gl-soonrow" id="gl-soon"></div>';
    words();
    for (const id of ['name', 'url', 'key']) {
      sec.querySelector('#gl-' + id).addEventListener('input', e => { form[id] = e.target.value; formTouched = true; });
    }
    sec.querySelector('#gl-reply').addEventListener('change', e => { form.reply = e.target.checked; render(); });
  }
  function words() {
    const W = {
      h: t('Bots in the cloud', '雲端的 Bot'),
      intro: t('Connect a cloud bot that lives outside ShellBot, so your bots can message it and its replies come back to the bot that asked.',
        '連結住在 ShellBot 外面的雲端 bot，讓你的 bot 能傳訊息給它，它的回覆會回到發問的那個 bot。'),
      gname: t('Grok Bot', 'Grok Bot'),
      s1: t('In Grok Bot, make a routine with a Webhook trigger, then paste its address and key here', '在 Grok Bot 建一個 Webhook 觸發的 routine，把位址和 key 貼過來'),
      fname: t('Name in ShellBot', '在 ShellBot 裡的名字'),
      furl: t('Webhook address (POST to)', 'Webhook 位址（POST to）'),
      fkey: t('Key', 'Key'),
      reply: t('Also let Grok Bot reply over Tailscale (this computer listens only on its Tailscale address, on one port, for its replies)',
        '同時讓 Grok Bot 經 Tailscale 回覆（只在這台的 Tailscale 位址、一個埠，接收它的回覆）'),
      noreply: t('Without this, Grok Bot can receive your messages but cannot answer back.', '不勾的話，Grok Bot 收得到訊息，但沒辦法回覆你。'),
      copyhint: t('Paste this text into the routine\'s instructions.', '把這段文字貼進 routine 的指令欄。'),
      s2: t('In Grok Bot settings, add its device to your Tailscale', '在 Grok Bot 設定把它的裝置加進你的 Tailscale'),
      s2d: t('Done in Grok Bot settings (xAI official steps) and in the Tailscale admin console, by you. ShellBot only reads whether the device is there.',
        '這一步由你在 Grok Bot 設定（xAI 官方流程）和 Tailscale 管理頁完成。ShellBot 只讀裝置在不在。'),
      adv: t('Advanced', '進階'),
      aclh: t('Tailscale access rule (optional, recommended)', 'Tailscale 存取規則（選用，建議）'),
      aclw: t('Paste it into the policy file in the Tailscale admin console, and replace the source with your Grok device.', '貼到 Tailscale 管理頁的政策檔，把來源換成你的 Grok 裝置。'),
      warn: t('Every Bot on that Grok account can read the routine, so each of them can read the reply token. Use it only on an account you trust.',
        '同一個 Grok 帳號底下的每個 Bot 都讀得到這個 routine，也就讀得到回覆 token。只用在你信任的帳號。'),
      s3: t('Test the connection', '測試連線'),
    };
    sec.querySelectorAll('[data-w]').forEach(el => { el.textContent = W[el.dataset.w] || ''; });
    sec.querySelector('#gl-l1').innerHTML = link('routine_doc', t('Open the official page about routine triggers', '開啟官方說明：routine 觸發方式'));
  }

  function statusHtml(s) {
    const dev = s.device || { state: 'unknown' };
    const devChip = dev.state === 'online' ? chip('ok', t('Grok device online', 'Grok 裝置在線'), 'device')
      : dev.state === 'offline' ? chip('idle', t('Grok device offline', 'Grok 裝置離線'), 'device')
      : dev.state === 'absent' ? chip('idle', t('No Grok device in the network', '網路裡還沒有 Grok 裝置'), 'device')
      : chip('idle', t('Grok device unknown', '看不到 Grok 裝置狀態'), 'device');
    const lis = s.reply.state === 'listening';
    return chip(s.webhook.set ? 'ok' : 'idle', s.webhook.set ? t('Webhook set', 'Webhook 已設') : t('Webhook not set', 'Webhook 還沒設'), 'webhook') +
      chip(lis ? 'ok' : (s.reply.on ? 'bad' : 'idle'), lis ? t('Reply address listening', '回覆位址在聽') : s.reply.on ? t('Reply address not listening', '回覆位址沒在聽') : t('Reply address off', '回覆位址關閉'), 'listen') +
      devChip +
      chip(s.last_reply_at ? 'ok' : 'idle', fill(t('Last round trip: {}', '上次來回：{}'), ago(s.last_reply_at)), 'last');
  }
  function poolHtml() {
    if (!pool) return '';
    if (pool.ok) return esc(fill(t('Grok shared quota (Grok Build / Grok Bot): {}% used this week, resets {}', 'Grok 共用額度（Grok Build／Grok Bot）本週已用 {}%，{} 重置'), pool.pct, pool.reset)) +
      (pool.stale ? ' ' + esc(t('(last reading)', '（上次的讀數）')) : '');
    return esc(t('Grok shared quota: not available (it is read through the Grok Build login)', 'Grok 共用額度：讀不到（要靠 Grok Build 的登入）'));
  }

  function render() {
    const s = state;
    if (!s || !sec.querySelector('#gl-grok')) return;
    const saved = !!s.role;
    sec.querySelector('#gl-state').innerHTML = !saved ? chip('idle', t('Not connected', '尚未連結'))
      : s.test && s.test.state === 'ok' ? chip('ok', t('Connected', '已連結')) : chip('warn', t('Set up, not tested', '已設定，還沒測過'));
    sec.querySelector('#gl-status').innerHTML = statusHtml(s);
    sec.querySelector('#gl-pool').innerHTML = poolHtml();
    if (!formTouched) { form.name = s.name || 'Grok Bot'; form.url = ''; form.key = ''; }
    const nameEl = sec.querySelector('#gl-name'), urlEl = sec.querySelector('#gl-url'), keyEl = sec.querySelector('#gl-key');
    if (doc.activeElement !== nameEl) nameEl.value = form.name;
    nameEl.disabled = saved;
    urlEl.placeholder = saved && s.webhook.set ? s.webhook.mask : 'https://…';
    keyEl.placeholder = saved && s.webhook.key_set ? t('saved (leave empty to keep it)', '已存好（留空就沿用）') : '';
    const replyOn = saved && s.reply.on;
    const wantReply = form.reply === null ? replyOn : form.reply;
    sec.querySelector('#gl-reply').checked = wantReply;
    sec.querySelector('#gl-noreply').style.display = wantReply ? 'none' : '';
    sec.querySelector('#gl-save').innerHTML = btn('save', saved ? t('Save changes', '儲存變更') : t('Save', '儲存'), 'btn-primary');
    sec.querySelector('#gl-saved').textContent = saved && s.webhook.set ? fill(t('Saved as an external bot: {}', '已存成外部 bot：{}'), s.name) : '';
    const canCopy = replyOn && s.reply.has_token;
    sec.querySelector('#gl-copy').style.display = replyOn ? '' : 'none';
    sec.querySelector('#gl-s4btns').innerHTML = btn('copy-routine', t('Copy routine instructions', '複製 routine 指令'), 'btn-primary') +
      (canCopy && !s.reply.dns ? '<span class="gl-muted">' + esc(t('Needs a MagicDNS name from Tailscale.', '需要 Tailscale 的 MagicDNS 名稱。')) + '</span>' : '');
    sec.querySelector('[data-act="copy-routine"]').disabled = !canCopy;
    sec.querySelector('#gl-l3').innerHTML = link('grok_integrations', t('Open Grok settings', '開啟 Grok 設定')) + link('tailnet_doc', t('Official page', '官方說明')) +
      link('tailscale_machines', t('Open the Tailscale machines page', '開啟 Tailscale 裝置頁'));
    const dev = s.device || {};
    sec.querySelector('#gl-dev').innerHTML = dev.state === 'online' ? chip('ok', fill(t('Device online: {}', '裝置在線：{}'), dev.host))
      : dev.state === 'offline' ? chip('idle', fill(t('Device in the network, offline: {}', '裝置在網路裡，但離線：{}'), dev.host))
      : dev.state === 'absent' ? chip('idle', t('No device whose name starts with grokbot is in your network yet.', '網路裡還沒有名字以 grokbot 開頭的裝置。'))
      : chip('idle', t('Tailscale did not answer, so the device cannot be seen.', 'Tailscale 沒有回應，看不到裝置。'));
    sec.querySelector('#gl-acl').textContent = s.acl || '';
    sec.querySelector('#gl-aclbtn').innerHTML = btn('copy-acl', t('Copy the rule', '複製規則'));
    sec.querySelector('#gl-advbtns').innerHTML = btn('regenerate', t('New reply token', '重新產生回覆 token')) + btn('disconnect', t('Disconnect', '中斷連線'), 'btn-ghost gl-danger');
    sec.querySelector('[data-act="regenerate"]').disabled = !canCopy;
    sec.querySelector('[data-act="disconnect"]').disabled = !saved;
    const running = s.test && s.test.state === 'running';
    sec.querySelector('#gl-testbtns').innerHTML = running ? btn('cancel-test', t('Stop', '停止')) : btn('test', t('Test connection', '測試連線'), 'btn-primary') +
      '<span class="gl-muted">' + esc(t('Sends one message to Grok Bot and waits for its reply (uses a little of the shared quota).', '會傳一則訊息給 Grok Bot 並等它回覆（會用到一點共用額度）。')) + '</span>';
    const testBtn = sec.querySelector('[data-act="test"]');
    if (testBtn) testBtn.disabled = !replyOn;
    sec.querySelector('#gl-testwhy').textContent = running || replyOn ? '' : !saved ? t('Save the webhook in step 1 first.', '先在步驟 1 存好 webhook。')
      : t('Tick the reply box in step 1 and save, then you can test.', '先在步驟 1 勾選回覆並儲存，才能測試。');
    const done = { 1: replyOn && !!s.webhook.set, 2: dev.state === 'online', 3: !!((s.test && s.test.state === 'ok') || (s.last_test && s.last_test.ok)) };
    sec.querySelectorAll('.gl-n').forEach(n => {
      const on = done[n.dataset.n];
      n.classList.toggle('done', on);
      n.innerHTML = on ? SFIcons.html('check') : n.dataset.n;
      n.closest('.gl-step').dataset.done = on ? '1' : '0';
    });
    drawTest(s);
    sec.querySelector('#gl-soon').innerHTML = (s.soon || []).map(x =>
      '<div class="gl-card gl-soon" data-soon="' + esc(x.id) + '"><div class="gl-title"><span class="gl-name">' + esc(x.name) + '</span>' +
      chip('idle', t('Not available yet', '尚未開放')) + '</div><div class="gl-hint">' +
      esc(x.id === 'dot' ? t('OpenAI has no official way for another app to message a Dot and get its answer.', 'OpenAI 沒有官方的方式，讓別的程式傳訊息給 Dot 並取回答案。')
        : t('Muse only offers a Linux and Bluetooth SDK, which a Mac cannot use.', 'Muse 官方只有 Linux 加藍牙的 SDK，Mac 用不了。')) + '</div></div>').join('');
  }
  function drawTest(s) {
    const el = sec.querySelector('#gl-test');
    const ts = s.test;
    if (!ts) { el.innerHTML = ''; return; }
    let msg = '';
    if (ts.state === 'running') {
      msg = ts.phase === 'waiting' ? fill(t('Waiting for the reply… {} of {}', '等待回覆中… {} / {}'), clock(ts.elapsed), clock(ts.timeout))
        : ts.phase === 'sending' ? t('Sending the message…', '傳送訊息中…') : t('Checking…', '檢查中…');
    } else if (ts.state === 'ok') {
      msg = fill(t('It works: the reply came back in {}.', '通了：回覆在 {} 內回來。'), clock(ts.elapsed));
    } else {
      msg = failText(ts);
    }
    const pct = ts.state === 'running' ? Math.min(100, Math.round(ts.elapsed / ts.timeout * 100)) : 100;
    el.innerHTML = legsHtml(ts) + '<div class="gl-bar ' + (ts.state === 'running' ? 'run' : ts.state === 'ok' ? 'ok' : 'bad') + '"><i style="width:' + pct + '%"></i></div>' +
      '<div class="gl-testmsg ' + (ts.state === 'ok' ? 'ok' : ts.state === 'failed' ? 'bad' : '') + '" role="status">' + esc(msg) + '</div>';
  }

  // ── reading ──
  async function refresh(force) {
    if (busy && !force) return;
    const next = await call('grok_link_state', force === true, lang());
    if (next && next.ok) { state = next; render(); }
    if (Date.now() - poolAt > POOL_MS && visible) { poolAt = Date.now(); call('grok_link_pool').then(r => { pool = r; if (state) render(); }); }
  }
  function loop() {
    clearTimeout(timer);
    timer = 0;
    if (!visible) return;
    const fast = state && state.test && state.test.state === 'running';
    timer = setTimeout(async () => { if (visible) { await refresh(false); loop(); } }, fast ? POLL_TEST_MS : POLL_MS);
  }
  function setVisible(v) {
    if (v === visible) return;
    visible = v;
    if (v) { poolAt = 0; refresh(true).then(loop); } else { clearTimeout(timer); timer = 0; }
  }

  // ── clicks ──
  async function act(name) {
    if (name === 'save') {
      const cur = state, saved = !!(cur && cur.role), was = !!(saved && cur.reply.on);
      const want = form.reply === null ? was : form.reply;
      if (!saved || form.url.trim() || form.key.trim()) {
        const r = await call('grok_link_save', form.name, form.url, form.key);
        if (!r.ok) { toast(errText(r), true); return; }
      }
      // the box alone decides the reply address: saving the webhook never turns it on
      if (want !== was) {
        const r = await call('grok_link_set_return', want);
        if (!r.ok) { toast(errText(r), true); await refresh(true); return; }
      }
      form.url = ''; form.key = ''; formTouched = false; form.reply = null;
      sec.querySelector('#gl-url').value = ''; sec.querySelector('#gl-key').value = '';
      toast(t('Saved.', '已儲存。'));
    } else if (name === 'copy-routine') {
      const r = await call('grok_link_copy_routine', lang());
      toast(r.ok ? t('Routine instructions copied. Paste them into the routine.', '已複製 routine 指令，貼進 routine 即可。') : errText(r), !r.ok);
    } else if (name === 'copy-acl') {
      const r = await call('grok_link_copy_acl', lang());
      toast(r.ok ? t('Rule copied.', '規則已複製。') : errText(r), !r.ok);
    } else if (name === 'regenerate') {
      if (!(await confirmIt(t('Make a new reply token? The old one stops working at once, and the routine must get the new instructions (they are copied for you).',
        '要重新產生回覆 token 嗎？舊的會馬上失效，routine 要換成新的指令（會幫你複製好）。'), t('New token', '重新產生')))) return;
      const r = await call('grok_link_regenerate', lang());
      toast(r.ok ? t('New instructions copied. Paste them into the routine.', '新的指令已複製，貼進 routine。') : errText(r), !r.ok);
    } else if (name === 'test') {
      const r = await call('grok_link_test');
      if (!r.ok) { toast(errText(r), true); return; }
    } else if (name === 'cancel-test') {
      await call('grok_link_test_cancel');
    } else if (name === 'disconnect') {
      if (!(await confirmIt(t('Disconnect Grok Bot? The webhook key and the reply token are deleted from this computer, and the reply address stops listening. The routine on the Grok side is not touched.',
        '要中斷 Grok Bot 的連線嗎？這台電腦上的 webhook key 和回覆 token 會刪除，回覆位址也會停止監聽。Grok 那邊的 routine 不會動。'), t('Disconnect', '中斷連線')))) return;
      const r = await call('grok_link_disconnect');
      if (!r.ok) toast(errText(r), true); else { formTouched = false; toast(t('Disconnected.', '已中斷連線。')); }
    }
    await refresh(true);
    loop();
  }
  async function onClick(e) {
    const o = e.target.closest('[data-open]');
    if (o) { const r = await call('grok_link_open', o.dataset.open); if (!r.ok) toast(errText(r), true); return; }
    const b = e.target.closest('[data-act]');
    if (!b || b.disabled) return;
    busy = true;
    try { await act(b.dataset.act); } finally { busy = false; }
  }

  // ── mounting under Settings → Connect ──
  function mount() {
    const host = doc.getElementById('settings-panel-connect');
    if (!host) return false;
    if (doc.getElementById('gl-section')) return true;
    sec = doc.createElement('section');
    sec.id = 'gl-section';
    sec.className = 'gl';
    sec.setAttribute('data-guide', 'grok-link');
    host.appendChild(sec);
    sec.addEventListener('click', onClick);
    shell();
    if (root.IntersectionObserver) new root.IntersectionObserver(entries => setVisible(entries[entries.length - 1].isIntersecting)).observe(sec);
    doc.addEventListener('sf-lang', () => { if (sec) { shell(); if (state) render(); } });
    return true;
  }
  function boot() {
    if (mount()) return;
    let tries = 0;
    const iv = setInterval(() => { if (mount() || ++tries > 40) clearInterval(iv); }, 250);
  }
  root.SFGrokLink = { mount, refresh: () => refresh(true) };
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', boot); else boot();
})(window);
