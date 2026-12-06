/* The Even Realities glasses endpoint's panel: Settings → Advanced, under its switch (docs/even-agent.md, even_panel.py).
 *
 * Shown while the switch (#setting-even-agent) is on, hidden when it is off (index.html calls SFEven.sync(on)). Four parts:
 *   status       running, listening on Tailscale (and the LAN) / not running and why, with the port
 *   URLs         one row per address the glasses' app can use (Tailscale IP and name, each private LAN IP, the .local name):
 *                the full URL as selectable text, 複製, and a chip: usable / LAN receiving is off / endpoint not running
 *   LAN switch   「也在區網上接收」; turning it on asks first (the LAN is plain HTTP)
 *   connections  one row each (name, mode, bots, last used) with Copy token, Regenerate, Bots, Delete, and an add form
 * plus a collapsed 「眼鏡 App 怎麼填」 helper, and at the very top a Tailscale guide (state.tailscale.state: missing /
 * stopped / needs_login / running): a three-step checklist (install, sign in and connect, install on the iPhone) while
 * Tailscale is not up, one collapsed line 「Tailscale 已連上 ✓」 once it is. Its buttons call even_panel_open(id) with a
 * fixed id (download, app, ios, admin_dns): the page never hands Python a URL. The iPhone step's QR code of the App Store
 * link uses the qrcode-generator the page already loads for pairing (no new dependency); without it the QR is left out.
 *
 * This file never holds a token: the Python side (the even_panel_* js_api methods) puts one on the clipboard and answers
 * ok or an error. With no clipboard tool the answer is an error that says so; nothing is shown instead. A URL is not a
 * secret, so Copy URL tries Python first and the page's own clipboard second.
 * The state is read when the panel becomes visible and every 5 s while it stays visible (an IntersectionObserver starts and
 * stops that loop: nothing is asked while the panel is hidden, the switch is off, the settings window is closed or another
 * tab of it is open), and again after each action. Words follow the page's language: t(english, chinese).
 */
(function (root) {
  'use strict';
  const doc = root.document;
  if (!doc) return;
  const api = () => (root.pywebview && root.pywebview.api) || null;
  const t = (en, zh) => SFJa.pair(en, zh);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const POLL_MS = 5000;
  const IOS_URL = 'https://apps.apple.com/app/tailscale/id1470499037';      // only for the QR; the button opens it through Python by id

  let panel = null, state = null, visible = false, timer = 0, busy = false, editing = '', lastSig = {}, toastEl = null, toastTimer = 0, tsOpen = false;
  let form = { name: '', mode: 'live', bots: [] };

  // ── words ──
  const ERR = {
    no_clipboard: () => t('No clipboard tool was found on this computer, so the token cannot be copied.', '這台電腦找不到剪貼簿工具，沒辦法複製 token。'),
    copy_failed: () => t('Could not copy to the clipboard.', '複製到剪貼簿失敗。'),
    no_token: () => t('No token is stored for this connection. Regenerate it.', '這條連線沒有存 token，請重新產生。'),
    gone: () => t('That connection or address is gone.', '找不到這條連線或這個位址了。'),
    name_empty: () => t('Give the connection a name.', '請幫連線取個名字。'),
    name_long: () => t('That name is too long (40 characters at most).', '名字太長了（最多 40 個字）。'),
    name_reserved: () => t('The Even app does not accept that name for an agent.', 'Even App 不接受這個名字當 agent 名稱。'),
    name_taken: () => t('A connection with that name already exists.', '已經有同名的連線了。'),
    no_bots: () => t('Pick at least one bot.', '至少要選一個 bot。'),
    one_bot: () => t('A read-only connection takes exactly one bot.', '唯讀連線只能選一個 bot。'),
    bad_bot: () => t('That bot is not one of this computer\'s bots.', '這個 bot 不是這台電腦的 bot。'),
    save_failed: () => t('Could not save. Try again.', '儲存失敗，請再試一次。'),
    open_failed: () => t('Could not open it.', '打不開。'),
    no_app: () => t('The Tailscale app was not found on this computer.', '這台電腦找不到 Tailscale App。'),
  };
  const errText = r => (r && ERR[r.code] ? ERR[r.code]() : (r && r.error) || t('Something went wrong.', '出了點問題。'));

  function toast(text, bad) {
    if (!toastEl) {
      toastEl = doc.createElement('div');
      toastEl.className = 'ev-toast';
      doc.body.appendChild(toastEl);
    }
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

  // ── drawing ──
  const KIND = {
    ts_ip: () => t('Tailscale address', 'Tailscale 位址'),
    ts_name: () => t('Tailscale name', 'Tailscale 名稱'),
    lan_ip: () => t('Local network address', '區網位址'),
    lan_name: () => t('Local network name', '區網名稱'),
  };
  const CHIP = {
    usable: () => [t('Ready', '可用'), 'ok'],
    lan_off: () => [t('Local network receiving is off', '區網接收未開'), 'idle'],
    down: () => [t('Endpoint not running', '端點沒在跑'), 'bad'],
  };

  function statusText(s) {
    if (s.state === 'running') {
      return s.lan ? t('Running, listening on Tailscale and the local network', '執行中，在 Tailscale 和區網上接收')
        : t('Running, listening on Tailscale', '執行中，在 Tailscale 上接收');
    }
    if (s.reason === 'off') return t('Not running: the switch is off', '沒在跑：開關是關的');
    if (s.reason === 'no_tailscale') return t('Not running: no Tailscale address on this computer', '沒在跑：這台電腦沒有 Tailscale 位址');
    return t('Not running: cannot listen on the port (or still starting)', '沒在跑：綁不上這個埠（或還在啟動）');
  }

  const fill = (text, ...vals) => SFJa.fill(text, vals);
  function ago(ts) {
    if (!ts) return t('never used', '還沒用過');
    const secs = Math.max(0, Math.floor(Date.now() / 1000 - ts));
    if (secs < 90) return t('used just now', '剛剛用過');
    if (secs < 3600) return fill(t('used {} min ago', '用過：{} 分鐘前'), Math.round(secs / 60));
    if (secs < 86400) return fill(t('used {} h ago', '用過：{} 小時前'), Math.round(secs / 3600));
    return fill(t('used {} d ago', '用過：{} 天前'), Math.round(secs / 86400));
  }

  function shell() {
    panel.innerHTML =
      '<div class="ev-ts" id="ev-ts"></div>' +
      '<div class="ev-status" id="ev-status" role="status"></div>' +
      '<div class="ev-sec"><div class="ev-h" data-w="urlsH"></div><div id="ev-urls"></div><div class="ev-hint ev-magic" id="ev-magic"></div><div class="ev-hint" data-w="urlsHint"></div></div>' +
      '<div class="ev-sec ev-lanrow"><div class="ev-lantxt"><div class="ev-h" data-w="lanH"></div><div class="ev-hint" data-w="lanHint"></div></div>' +
      '<button class="toggle-switch" id="ev-lan" type="button" aria-label="LAN"></button></div>' +
      '<div class="ev-sec"><div class="ev-h" data-w="connH"></div><div id="ev-conns"></div>' +
      '<div class="ev-add" id="ev-add"></div></div>' +
      '<details class="ev-help" id="ev-help"><summary data-w="helpH"></summary><div class="ev-helpbody" id="ev-helpbody"></div></details>';
    words();
    panel.querySelector('#ev-lan').addEventListener('click', onLan);
    drawAdd();
  }

  function words() {
    const W = {
      urlsH: t('URLs for the glasses app', '眼鏡 App 要填的網址'),
      urlsHint: t('Tailscale URLs need the Tailscale app on the iPhone, signed in to the same tailnet with its VPN on. Local network URLs need the same Wi-Fi. The computer must not be asleep.',
        'Tailscale 網址要求 iPhone 上的 Tailscale App 登入同一個 tailnet 並開著 VPN；區網網址要連同一個 Wi-Fi；電腦不能在睡眠。'),
      lanH: t('Also listen on the local network', '也在區網上接收'),
      lanHint: t('Off: only Tailscale can reach this computer. On: also the private addresses of this computer\'s networks (never a public one). The local network is plain HTTP.',
        '關閉：只有 Tailscale 連得到。開啟：也聽這台電腦各個網路的私有位址（不會聽公開位址）。區網是不加密的 HTTP。'),
      connH: t('Connections', '連線'),
      helpH: t('How to fill in the glasses app', '眼鏡 App 怎麼填'),
    };
    panel.querySelectorAll('[data-w]').forEach(el => { el.textContent = W[el.dataset.w] || ''; });
    const body = panel.querySelector('#ev-helpbody');
    if (body) {
      const reserved = ((state && state.reserved) || []).join(', ');
      body.innerHTML = '<ol>' +
        '<li><b>' + esc(t('Name', '名稱')) + '</b>: ' + esc(t('one of your connection names below', '填下面其中一條連線的名字')) +
        (reserved ? ' ' + esc(fill(t('(the Even app does not accept: {})', '（Even App 不接受：{}）'), reserved)) : '') + '</li>' +
        '<li><b>URL</b>: ' + esc(t('copy one from the list above', '從上面的清單複製一個')) + '</li>' +
        '<li><b>Token</b>: ' + esc(t('press 「Copy token」 on the connection, then paste', '按連線上的「複製 token」再貼上')) + '</li></ol>';
    }
  }

  function chipHtml(kind, label, tone) { return '<span class="ev-chip ' + tone + '" data-kind="' + kind + '">' + esc(label) + '</span>'; }

  // ── the Tailscale guide ──
  function qrSvg(text) {
    try {
      if (typeof root.qrcode !== 'function') return '';
      const q = root.qrcode(0, 'M'); q.addData(text); q.make();
      return q.createSvgTag({ cellSize: 3, margin: 0, scalable: true });
    } catch (_) { return ''; }
  }
  function tsStep(n, done, current, title, body) {
    return '<li class="ev-step' + (done ? ' done' : '') + (current ? ' cur' : '') + '" data-step="' + n + '">' +
      '<span class="ev-num">' + (done ? '✓' : n) + '</span><div class="ev-stepbody"><div class="ev-steptitle">' + esc(title) + '</div>' + body + '</div></li>';
  }
  const openBtn = (id, label) => '<button class="btn btn-ghost ev-btn" type="button" data-open="' + id + '">' + esc(label) + '</button>';
  function iphoneStep(done, current) {
    const qr = qrSvg(IOS_URL);
    return tsStep(3, done, current, t('Install Tailscale on the iPhone too', 'iPhone 也裝 Tailscale'),
      '<div class="ev-stepdesc">' + esc(t('Install it from the App Store, sign in to the same account, and turn the VPN on.',
        '從 App Store 安裝，登入同一個帳號，並把 VPN 打開。')) + '</div>' +
      '<div class="ev-stepact">' + openBtn('ios', t('Open the App Store page', '打開 App Store 頁')) +
      (qr ? '<span class="ev-qr" title="' + esc(t('Scan with the iPhone camera', '用 iPhone 相機掃描')) + '">' + qr + '</span>' : '') + '</div>');
  }
  function drawTs() {
    const el = panel.querySelector('#ev-ts');
    const ts = state && state.tailscale;
    const sig = JSON.stringify([ts, tsOpen, SFJa.pair('en', 'zh')]);
    if (lastSig.ts === sig) return;
    lastSig.ts = sig;
    if (!ts || !ts.state) { el.innerHTML = ''; el.style.display = 'none'; return; }
    el.style.display = '';
    const redetect = '<button class="btn btn-ghost ev-btn" type="button" data-act="redetect">' + esc(t('Check again', '重新偵測')) + '</button>';
    if (ts.state === 'running') {
      el.className = 'ev-ts ok';
      el.innerHTML = '<details class="ev-tsrun" id="ev-tsrun"' + (tsOpen ? ' open' : '') + '><summary><span class="ev-tsok">' + esc(t('Tailscale is connected ✓', 'Tailscale 已連上 ✓')) +
        '</span><span class="ev-tsnote">' + esc(t('The iPhone needs Tailscale too: same account, VPN on.', 'iPhone 也要裝 Tailscale、登入同一個帳號、開 VPN。')) + '</span></summary>' +
        '<ol class="ev-steps">' +
        tsStep(1, true, false, t('Tailscale is installed on this computer', '這台電腦已安裝 Tailscale'), '') +
        tsStep(2, true, false, t('Signed in and connected', '已登入並連上'), '') +
        iphoneStep(false, true) + '</ol><div class="ev-stepact">' + redetect + '</div></details>';
      return;
    }
    const missing = ts.state === 'missing';
    el.className = 'ev-ts todo';
    const why = ts.state === 'needs_login' ? t('Tailscale is installed but not signed in yet.', 'Tailscale 已安裝，但還沒登入。')
      : t('Tailscale is installed but not connected. Open it and turn it on.', 'Tailscale 已安裝，但還沒連上。打開它並按連線。');
    el.innerHTML = '<div class="ev-h">' + esc(t('Set up Tailscale to get the address for the glasses', '先設好 Tailscale，才拿得到眼鏡要填的網址')) + '</div>' +
      '<ol class="ev-steps">' +
      tsStep(1, !missing, missing, t('Install Tailscale on this computer', '這台電腦安裝 Tailscale'),
        '<div class="ev-stepact">' + openBtn('download', t('Open the download page', '打開下載頁')) + '</div>') +
      tsStep(2, false, !missing, t('Sign in and connect', '登入並連上'),
        '<div class="ev-stepdesc">' + (missing ? '' : esc(why) + ' ') + esc(t('Sign in with the account you will also use on the iPhone.', '用你也會在 iPhone 上用的那個帳號登入。')) + '</div>' +
        '<div class="ev-stepact">' + openBtn('app', t('Open Tailscale', '打開 Tailscale')) + '</div>') +
      iphoneStep(false, false) + '</ol><div class="ev-stepact">' + redetect + '</div>';
  }

  function drawMagic() {
    const el = panel.querySelector('#ev-magic');
    const ts = state && state.tailscale;
    const show = !!(ts && ts.state === 'running' && !ts.magicdns);
    if (!show) { el.innerHTML = ''; el.style.display = 'none'; return; }
    el.style.display = '';
    el.innerHTML = '<span>' + esc(t('Want a name URL? Turn on MagicDNS on the Tailscale admin page.', '想用名稱網址：到 Tailscale 管理頁打開 MagicDNS')) + '</span> ' +
      openBtn('admin_dns', t('Open the admin DNS page', '打開管理頁'));
  }

  function drawStatus() {
    const s = state.status;
    const el = panel.querySelector('#ev-status');
    const sig = JSON.stringify(s);
    if (lastSig.status === sig) return;
    lastSig.status = sig;
    el.className = 'ev-status ' + (s.state === 'running' ? 'ok' : 'bad');
    el.innerHTML = '<span class="ev-dot"></span><span class="ev-st">' + esc(statusText(s)) + '</span><span class="ev-port">' + esc(t('Port', '埠')) + ' ' + esc(s.port) + '</span>';
  }

  function drawUrls() {
    const sig = JSON.stringify(state.urls);
    if (lastSig.urls === sig) return;
    lastSig.urls = sig;
    const rows = state.urls.map(u => {
      const [label, tone] = CHIP[u.state] ? CHIP[u.state]() : CHIP.down();
      return '<div class="ev-url' + (u.state === 'lan_off' ? ' dim' : '') + '" data-ev-url="' + esc(u.id) + '" data-state="' + esc(u.state) + '">' +
        '<div class="ev-ulabel">' + esc(KIND[u.kind] ? KIND[u.kind]() : u.kind) + '</div>' +
        '<code class="ev-uval">' + esc(u.url) + '</code>' +
        '<button class="btn btn-ghost ev-btn" type="button" data-act="copy-url" data-id="' + esc(u.id) + '">' + esc(t('Copy', '複製')) + '</button>' +
        chipHtml(u.state, label, tone) + '</div>';
    });
    panel.querySelector('#ev-urls').innerHTML = rows.join('') ||
      '<div class="ev-empty">' + esc(t('No address to show yet. Is Tailscale running on this computer?', '還沒有可以顯示的位址。這台電腦的 Tailscale 有開嗎？')) + '</div>';
  }

  function botBoxes(name, picked, radio) {
    const bots = (state && state.bots) || [];
    if (!bots.length) return '<span class="ev-muted">' + esc(t('No local bots yet: add a bot first (Settings → Bots).', '還沒有本機 bot：先建立一個 bot（設定 →「Bots」）。')) + '</span>';
    return bots.map(b => '<label class="ev-pick"><input type="' + (radio ? 'radio' : 'checkbox') + '" name="' + name + '" value="' + esc(b.role) + '"' +
      (picked.includes(b.role) ? ' checked' : '') + '/> ' + esc(b.label) + '</label>').join('');
  }

  function drawConns() {
    const sig = JSON.stringify([state.connections, state.bots, editing]);
    if (lastSig.conns === sig) return;
    lastSig.conns = sig;
    const list = panel.querySelector('#ev-conns');
    if (!state.connections.length) {
      list.innerHTML = '<div class="ev-empty">' + esc(t('No connections yet. Add one below.', '還沒有連線，在下面新增一條。')) + '</div>';
      return;
    }
    list.innerHTML = state.connections.map(c => {
      const bots = c.allow.map(a => a.label).join(', ');
      const ed = editing === c.id;
      return '<div class="ev-conn" data-conn="' + esc(c.id) + '"><div class="ev-chead"><b class="ev-cname">' + esc(c.name) + '</b>' +
        chipHtml('mode', c.mode === 'live' ? t('Live', '即時') : t('Read-only', '唯讀'), c.mode === 'live' ? 'ok' : 'idle') +
        '<span class="ev-bots">' + esc(bots) + '</span><span class="ev-muted ev-used">' + esc(ago(c.last_used)) + '</span></div>' +
        '<div class="ev-cbtns">' +
        '<button class="btn btn-ghost ev-btn" type="button" data-act="copy-token" data-id="' + esc(c.id) + '">' + esc(t('Copy token', '複製 token')) + '</button>' +
        '<button class="btn btn-ghost ev-btn" type="button" data-act="regen" data-id="' + esc(c.id) + '">' + esc(t('Regenerate token', '重新產生 token')) + '</button>' +
        '<button class="btn btn-ghost ev-btn" type="button" data-act="bots" data-id="' + esc(c.id) + '">' + esc(t('Bots it may call', '可叫的 bot')) + '</button>' +
        '<button class="btn btn-ghost ev-btn ev-del" type="button" data-act="remove" data-id="' + esc(c.id) + '">' + esc(t('Delete', '刪除')) + '</button></div>' +
        (ed ? '<div class="ev-editor" data-editor="' + esc(c.id) + '">' + botBoxes('ev-ed-' + c.id, c.allow.map(a => a.role), c.mode === 'readonly') +
          '<span class="ev-edbtns"><button class="btn btn-primary ev-btn" type="button" data-act="bots-save" data-id="' + esc(c.id) + '">' + esc(t('Save', '儲存')) + '</button>' +
          '<button class="btn btn-ghost ev-btn" type="button" data-act="bots-cancel">' + esc(t('Cancel', '取消')) + '</button></span></div>' : '') + '</div>';
    }).join('');
  }

  function drawAdd() {
    const el = panel.querySelector('#ev-add');
    const radio = form.mode === 'readonly';
    el.innerHTML = '<div class="ev-addh">' + esc(t('Add a connection', '新增連線')) + '</div>' +
      '<div class="ev-addrow"><input class="sx-input ev-name" id="ev-new-name" maxlength="40" placeholder="Office Mac" value="' + esc(form.name) + '" aria-label="' + esc(t('Connection name', '連線名稱')) + '"/>' +
      '<select class="sx-input" id="ev-new-mode" aria-label="' + esc(t('Mode', '模式')) + '"><option value="live"' + (radio ? '' : ' selected') + '>' + esc(t('Live: types into the bot\'s tab', '即時：打進 bot 的分頁')) +
      '</option><option value="readonly"' + (radio ? ' selected' : '') + '>' + esc(t('Read-only: answers without acting', '唯讀：只回答不動手')) + '</option></select></div>' +
      '<div class="ev-picks" id="ev-new-bots">' + botBoxes('ev-new', form.bots, radio) + '</div>' +
      '<div class="ev-addrow"><button class="btn btn-primary ev-btn" type="button" data-act="create">' + esc(t('Add and copy token', '新增並複製 token')) + '</button></div>';
  }

  function render() {
    if (!panel || !state) return;
    drawTs();
    drawStatus();
    drawUrls();
    drawMagic();
    drawConns();
    const lan = panel.querySelector('#ev-lan');
    lan.classList.toggle('on', state.lan === true);
    if (lastSig.bots !== JSON.stringify(state.bots)) {
      lastSig.bots = JSON.stringify(state.bots);
      form.bots = form.bots.filter(r => (state.bots || []).some(b => b.role === r));
      drawAdd();
    }
    if (lastSig.reserved !== JSON.stringify(state.reserved)) { lastSig.reserved = JSON.stringify(state.reserved); words(); }
  }

  // ── reading ──
  async function refresh(force) {
    if (busy && !force) return;
    const next = await call('even_panel_state', force === true);
    if (next && next.status) { state = next; render(); }
  }
  function loop() {
    clearTimeout(timer);
    timer = 0;
    if (!visible) return;
    timer = setTimeout(async () => { if (visible) { await refresh(false); loop(); } }, POLL_MS);
  }
  function setVisible(v) {
    if (v === visible) return;
    visible = v;
    if (v) { refresh(true).then(loop); } else { clearTimeout(timer); timer = 0; }
  }

  // ── clicks ──
  async function copyUrl(id) {
    const r = await call('even_panel_copy_url', id);
    if (r.ok) { toast(t('URL copied', '網址已複製')); return; }
    const row = state && state.urls.find(u => u.id === id);
    if (row && await pageCopy(row.url)) { toast(t('URL copied', '網址已複製')); return; }
    toast(errText(r), true);
  }
  async function pageCopy(text) {
    try { if (root.navigator && root.navigator.clipboard) { await root.navigator.clipboard.writeText(text); return true; } } catch (_) { /* below */ }
    try {
      const ta = doc.createElement('textarea');
      ta.value = text; ta.style.cssText = 'position:fixed;opacity:0;left:-9999px';
      doc.body.appendChild(ta); ta.select();
      const ok = doc.execCommand('copy');
      ta.remove();
      return !!ok;
    } catch (_) { return false; }
  }
  const confirmIt = (msg, ok) => {
    if (typeof SFDialog === 'undefined') return Promise.resolve(false);
    return SFDialog.confirm(msg, { ok, cancel: t('Cancel', '取消') });
  };

  async function onLan() {
    const want = !(state && state.lan === true);
    if (want && !(await confirmIt(t('The local network is plain HTTP: anyone on the same Wi-Fi can see what you say and your token. Turn it on only on a network you trust.',
      '區網是不加密的 HTTP：同一個 Wi-Fi 上的人看得到你說的話和 token。只在信任的網路上打開。'), t('Turn on', '打開')))) return;
    const r = await call('even_panel_set_lan', want);
    if (!r.ok) toast(errText(r), true);
    await refresh(true);
  }

  async function onClick(ev) {
    const o = ev.target.closest && ev.target.closest('[data-open]');
    if (o) { const r = await call('even_panel_open', o.dataset.open); if (!r.ok) toast(errText(r), true); return; }
    const b = ev.target.closest && ev.target.closest('[data-act]');
    if (!b || busy) return;
    const act = b.dataset.act, id = b.dataset.id || '';
    busy = true;
    try {
      if (act === 'redetect') { await refresh(true); toast(t('Checked again', '已重新偵測')); }
      else if (act === 'copy-url') await copyUrl(id);
      else if (act === 'copy-token') {
        const r = await call('even_panel_copy_token', id);
        toast(r.ok ? t('Token copied', 'token 已複製') : errText(r), !r.ok);
      } else if (act === 'regen') {
        if (await confirmIt(t('The old token stops working; the glasses need the new one pasted.', '舊 token 會失效，眼鏡要重新貼新的'), t('Regenerate', '重新產生'))) {
          const r = await call('even_panel_regenerate', id);
          toast(r.ok ? t('New token copied. Paste it into the Even app.', '新 token 已複製，貼到 Even App 的 Token 欄') : errText(r), !r.ok);
          await refresh(true);
        }
      } else if (act === 'remove') {
        const c = state.connections.find(x => x.id === id);
        if (await confirmIt(t('Delete this connection? Its token stops working and is removed.', '刪除這條連線？它的 token 會失效並被移除。') + (c ? '\n' + c.name : ''), t('Delete', '刪除'))) {
          const r = await call('even_panel_remove', id);
          toast(r.ok ? t('Connection deleted', '連線已刪除') : errText(r), !r.ok);
          if (editing === id) editing = '';
          await refresh(true);
        }
      } else if (act === 'bots') { editing = editing === id ? '' : id; lastSig.conns = ''; drawConns(); }
      else if (act === 'bots-cancel') { editing = ''; lastSig.conns = ''; drawConns(); }
      else if (act === 'bots-save') {
        const picked = [...panel.querySelectorAll('[data-editor="' + id + '"] input:checked')].map(i => i.value);
        const r = await call('even_panel_set_bots', id, picked);
        if (r.ok) { editing = ''; toast(t('Saved', '已儲存')); await refresh(true); } else toast(errText(r), true);
      } else if (act === 'create') {
        const r = await call('even_panel_create', form.name, form.mode, form.bots);
        if (r.ok) {
          toast(t('Token copied. Paste it into the Even app\'s Token field.', 'token 已複製，貼到 Even App 的 Token 欄'));
          form = { name: '', mode: form.mode, bots: [] };
          drawAdd();
        } else toast(errText(r), true);
        await refresh(true);
      }
    } finally { busy = false; }
  }

  function onInput(ev) {
    const el = ev.target;
    if (el.id === 'ev-new-name') form.name = el.value;
    else if (el.id === 'ev-new-mode') { form.mode = el.value; if (form.mode === 'readonly') form.bots = form.bots.slice(0, 1); drawAdd(); }
    else if (el.name === 'ev-new') form.bots = [...panel.querySelectorAll('#ev-new-bots input:checked')].map(i => i.value);
  }

  // ── the page's hooks ──
  function init() {
    panel = doc.getElementById('even-panel');
    if (!panel || panel.dataset.ready) return;
    panel.dataset.ready = '1';
    panel.addEventListener('click', onClick);
    panel.addEventListener('toggle', ev => { if (ev.target && ev.target.id === 'ev-tsrun') tsOpen = ev.target.open; }, true);
    panel.addEventListener('input', onInput);
    panel.addEventListener('change', onInput);
    shell();
    if (root.IntersectionObserver) {
      new root.IntersectionObserver(entries => setVisible(entries[entries.length - 1].isIntersecting)).observe(panel);
    }
    doc.addEventListener('sf-lang', () => { if (panel) { shell(); lastSig = {}; if (state) render(); } });
  }
  function sync(on) {
    if (!panel) init();
    if (!panel) return;
    panel.style.display = on ? '' : 'none';
    if (!on) { clearTimeout(timer); timer = 0; visible = false; }
  }

  root.SFEven = { sync, init, refresh: () => refresh(true) };
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', init); else init();
})(window);
