/* Settings -> Advanced -> "Operate this computer" (experimental, off by default). Python side: api_computer.py / computer_panel.py.
 *
 * Two layers, both injected into the Advanced tab (the page's index.html only loads this file):
 *   - a row with the switch settings.experimental_computer_use (macOS only). It is what the guide entry "computer-use" points at.
 *   - while that switch is on, the section #sfcu-panel: the switch settings.computer_use.enabled (what the AI side reads), the plain
 *     warnings, and three steps with a live status line each: the helper app is installed; it has the two permissions
 *     (Accessibility, Screen Recording: for "ShellBot Computer", not for ShellBot and not for tmux); try it from an AI tab.
 *
 * The enabled switch is a convenience, not a boundary: an AI in a tab runs as the same account and can edit config.json. Every real
 * decision is made inside the helper and needs the person's click in its own window. The page says so in the switch's hint and never
 * words anything as if impersonation were blocked for good (DESIGN-v3 section 9.7, the residual list).
 *
 * What it asks Python: computer_panel_state() (one answer per trigger: the section becoming visible, the recheck button, the window
 * getting focus again at most once a second; nothing at all while the section is hidden) and
 * computer_panel_open('accessibility' | 'screen_recording'). It never passes a path or a URL and never runs a build: with no helper
 * app it shows the developer command as text to copy. Two more doors, each only from a click of the person's (computer_permissions.py):
 * computer_permissions_grant() ("Grant permissions": resets the helper's two permissions, starts the helper, has it show the macOS
 * prompts) and computer_permissions_relaunch() ("Recheck": the helper restarts so macOS applies what was switched on, then its state).
 * The only timer: after "Grant permissions" the state is read every 3 seconds for at most 2 minutes, while the section is visible,
 * and it stops when both permissions show allowed.
 *
 * Two more switches, settings.computer_use.fx_cursor ("Glow around the pointer") and fx_screen ("Frame around the screen"), both on unless
 * saved as false: purely visual, the helper draws them while an AI moves the mouse / while a live session exists. They never decide anything.
 *
 * A third switch, settings.computer_use.live ("Live view (experimental)"; the guide entry "computer-use" describes it, since the row exists only while the section shows), is what lets the AI side
 * offer mac_look / mac_click ...; the person still ticks a Live box in the helper's window for each session.
 */
(function (root) {
  'use strict';
  const doc = root.document;
  if (!doc) return;
  const host = () => root.__sfHost || null;
  const api = () => (root.pywebview && root.pywebview.api) || null;
  const t = (en, zh) => (root.SFJa ? root.SFJa.pair(en, zh) : en);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const isMac = () => /Mac/i.test((root.navigator && (root.navigator.platform || root.navigator.userAgent)) || '');
  const FOCUS_GAP_MS = 1000;

  const POLL_MS = 3000, POLL_MAX_MS = 120000;
  let state = null, busy = false, lastLoad = 0, observer = null, wired = false;
  let pstate = { note: '', bad: false, asked: false, working: false }, pollTimer = null, pollEnd = 0;
  const settings = () => { const H = host(), c = H && H.cfg && H.cfg(); return (c && c.settings) || null; };
  const flagOn = () => { const s = settings(); return !!s && s.experimental_computer_use === true; };
  const enabledOn = () => { const s = settings(), b = s && s.computer_use; return !!(b && typeof b === 'object' && b.enabled === true); };
  const liveOn = () => { const s = settings(), b = s && s.computer_use; return !!(b && typeof b === 'object' && b.live === true); };
  // The two visual effects (the helper draws them; computer_upstream.fx_flags sends the switches with every request): absent means on.
  const fxOn = key => { const s = settings(), b = s && s.computer_use; return !(b && typeof b === 'object' && b[key] === false); };

  async function save(mutate) {
    const H = host(), c = H && H.cfg && H.cfg(), a = api();
    if (!c) return;
    c.settings = c.settings || {};
    mutate(c.settings);
    try { if (a) await a.save_settings(JSON.stringify(c.settings)); } catch (_) { }
  }

  // ---- words -------------------------------------------------------------------------------------------------------
  const WARNINGS = () => [
    t('Once you allow an app, its screen and interface text are sent to the AI in that tab, and so to its provider (Anthropic, OpenAI, xAI ...).',
      '你允許某個 App 之後，它的畫面和介面文字會送給那個分頁的 AI，也就會送到它的供應商（Anthropic、OpenAI、xAI……）。'),
    t('In browsers, mail, chat, money and file apps, terminals and AI apps, every step asks you in a ShellBot Computer window. In other apps it asks before a step it can tell is important (send, delete, pay ...); it cannot tell when a button\'s name cannot be read, so watch what it does there.',
      '在瀏覽器、郵件、聊天、金錢、檔案、終端機和 AI 類 App 裡，每一步都會在「ShellBot Computer」的視窗問你。其他 App 只有認得出是重要步驟（送出、刪除、付款……）時才問；讀不到名稱的按鈕認不出來，請看著它做。'),
    t('Limiting an app to one AI is a hard check for Claude Code, Codex, Grok and Antigravity. For pi and opencode it is only a label.',
      '把某個 App 限制給某一種 AI 用，對 Claude Code、Codex、Grok、Antigravity 是硬性檢查；對 pi 和 opencode 只是標示。'),
    t('Two known gaps until ShellBot is signed with a Team ID: a fake app that uses ShellBot\'s identifier, or an edited install, could pass the tab check.',
      'ShellBot 還沒有用 Team ID 簽章，所以有兩個已知缺口：冒用 ShellBot 識別碼的假 App，或被改過的安裝檔，可能通過分頁檢查。'),
    t('The tab check stops mistakes and casual misuse. A program on the same account that attacks on purpose can still use the known gaps above, and an AI that was misled into following attack steps counts as one. The real last line is your own click, by hand, in the ShellBot Computer window, every time.',
      '分頁檢查擋得住誤觸和一般的冒用；同一個帳號下刻意攻擊的程式，還是可以利用上面這些已知缺口，被誘導、照著攻擊步驟做的 AI 也算在內。真正的最後一道，是每次都要你在「ShellBot Computer」視窗親手按。'),
    t('A window that covers the ShellBot Computer window while you read and moves away just before your click is not caught, so read it first, then click.',
      '如果有視窗在你閱讀時蓋住「ShellBot Computer」視窗、點下去前才移開，系統抓不到，所以請先看清楚再按。'),
  ];

  // ---- the page -----------------------------------------------------------------------------------------------------
  function flagRow() {
    const card = doc.querySelector('#settings-panel-advanced .sx-card');
    if (!card) return null;
    let row = doc.getElementById('sfcu-flag');
    if (!row) {
      row = doc.createElement('div');
      row.id = 'sfcu-flag'; row.className = 'sx-row';
      row.innerHTML = '<div class="sx-txt"><div class="sx-label"></div><div class="sx-hint"></div></div>' +
        '<div class="sx-ctl"><button type="button" class="toggle-switch" id="setting-experimental-computer-use" role="switch" data-guide="computer-use"></button></div>';
      const after = doc.getElementById('even-panel');
      if (after && after.parentNode === card) after.after(row); else card.appendChild(row);
      row.querySelector('button').addEventListener('click', async () => {
        await save(s => { s.experimental_computer_use = s.experimental_computer_use !== true; });
        inject();
      });
    }
    return row;
  }

  function panelEl(row) {
    let p = doc.getElementById('sfcu-panel');
    if (!p) {
      p = doc.createElement('div');
      p.id = 'sfcu-panel'; p.className = 'sx-row sx-stack sfcu-panel';
      row.after(p);
      p.addEventListener('click', onClick);
      if (root.IntersectionObserver) {
        observer = new root.IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) load(); });
        observer.observe(p);
      }
    }
    return p;
  }

  function statusOf(ok, text) { return `<span class="sfcu-st ${ok === true ? 'ok' : ok === false ? 'bad' : 'wait'}">${esc(text)}</span>`; }

  function render() {
    const p = doc.getElementById('sfcu-panel');
    if (!p) return;
    const s = state, known = !!s;
    const installed = known && s.installed === true;
    const running = known && s.helper === 'running';
    const perm = v => (v === true ? t('allowed', '已允許') : v === false ? t('not allowed yet', '還沒允許') : null);
    const permLine = (name, v) => {
      const word = perm(v);
      return `<div class="sfcu-line">${statusOf(v === true ? true : v === false ? false : null,
        name + ': ' + (word || (known ? t('cannot be read until the helper runs', '要等輔助程式執行後才讀得到') : t('checking…', '檢查中…'))))}</div>`;
    };
    let helperLine = '';
    if (!known) helperLine = statusOf(null, t('Checking…', '檢查中…'));
    else if (!installed) helperLine = '';
    else if (running) helperLine = statusOf(true, t('Running', '執行中'));
    else if (s.helper === 'error') helperLine = statusOf(false, t('It did not answer. Try again in a moment.', '它沒有回應，請稍後再試一次。'));
    else helperLine = statusOf(null, t('Not running (it starts by itself the first time an AI needs it)', '未啟動（第一次有 AI 用到時會自動開）'));
    const ready = installed && running && s.accessibility === true && s.screen_recording === true;

    const warn = WARNINGS().map(w => `<li>${esc(w)}</li>`).join('');
    p.innerHTML =
      '<div class="sfcu-enable"><div class="sx-txt">' +
        `<div class="sx-label">${esc(t('Let AI tabs ask to operate this computer', '讓 AI 分頁可以要求操作這台電腦'))}</div>` +
        `<div class="sx-hint">${esc(t('This switch only decides whether the AI tools (mac_*) are offered. It is not a lock: the real checks are in ShellBot Computer, and every session, and every step it asks about, needs your click there.',
          '這個開關只決定要不要把操作電腦的 AI 工具（mac_*）提供出去。它不是鎖：真正的檢查在「ShellBot Computer」裡，每一次 session，還有它問你的每一步，都要你在那裡按。'))}</div>` +
      '</div><button type="button" class="toggle-switch" id="setting-computer-use-enabled" role="switch"></button></div>' +
      '<div class="sfcu-enable sfcu-live"><div class="sx-txt">' +
        `<div class="sx-label">${esc(t('Live view (experimental)', '即時畫面（實驗性）'))}</div>` +
        `<div class="sx-hint">${esc(t('Lets an AI see the whole screen and use the mouse and keyboard while you watch. Each session needs you to tick the Live box in the ShellBot Computer window, every step in browsers, mail, chat, files and terminals asks you, and Ctrl+Option+Esc stops it. Off by default.',
          '讓 AI 在你看著的時候，看整個畫面、使用滑鼠和鍵盤。每次 session 都要你在「ShellBot Computer」視窗勾選「即時」，瀏覽器、郵件、聊天、檔案和終端機裡的每一步都會問你，按 Ctrl+Option+Esc 就會停止。預設關閉。'))}</div>` +
      '</div><button type="button" class="toggle-switch" id="setting-computer-use-live" role="switch"></button></div>' +
      '<div class="sfcu-enable sfcu-fx"><div class="sx-txt">' +
        `<div class="sx-label">${esc(t('Glow around the pointer', '指標光暈'))}</div>` +
        `<div class="sx-hint">${esc(t('While an AI moves or clicks the mouse, a soft glow follows the pointer and ripples on each click, so you can tell it is not you. It fades about 1.5 seconds after the last move. Only a visual effect. On by default.',
          'AI 動滑鼠或點擊時，指標周圍會有一圈柔和的光暈跟著走，每次點擊還有一圈漣漪，讓你看得出這不是你在操作；最後一個動作後約 1.5 秒淡出。只是視覺效果，預設開啟。'))}</div>` +
      '</div><button type="button" class="toggle-switch" id="setting-computer-use-fx-cursor" role="switch"></button></div>' +
      '<div class="sfcu-enable sfcu-fx"><div class="sx-txt">' +
        `<div class="sx-label">${esc(t('Frame around the screen', '螢幕邊緣光框'))}</div>` +
        `<div class="sx-hint">${esc(t('While an AI session is live, a thin glowing frame runs along the edges of your screens. It does not cover your content and goes away when the session ends. Only a visual effect. On by default.',
          'AI 的即時 session 進行中，螢幕邊緣會有一圈細細的發光外框，不會蓋住內容，session 結束就消失。只是視覺效果，預設開啟。'))}</div>` +
      '</div><button type="button" class="toggle-switch" id="setting-computer-use-fx-screen" role="switch"></button></div>' +
      `<div class="sfcu-warn"><div class="sfcu-h">${esc(t('Read this first', '先看這幾點'))}</div><ul>${warn}</ul></div>` +
      '<ol class="sfcu-steps">' +
        `<li class="sfcu-step" data-step="1"><div class="sfcu-sh"><b>${esc(t('1. The helper is installed', '1. 安裝輔助程式'))}</b></div>` +
          (known ? `<div class="sfcu-line">${statusOf(installed, installed ? t('Installed', '已安裝') : t('Not installed', '尚未安裝'))}</div>` : `<div class="sfcu-line">${helperLine}</div>`) +
          (known && !installed
            ? `<div class="sfcu-line sfcu-note">${esc(t('For now it is built from the source, in a terminal in the ShellBot folder:', '目前要從原始碼自己建置，在 ShellBot 資料夾的終端機裡執行：'))}</div>` +
              `<div class="sfcu-cmd" data-sfcu="cmd">${esc(s.build_cmd || 'scripts/build_computer_helper.sh build/computer')}</div>` +
              `<div class="sfcu-line sfcu-note">${esc(t('A signed build comes later. ShellBot never runs the build for you.', '簽章過的版本之後才會有。ShellBot 不會幫你執行建置。'))}</div>`
            : '') +
        '</li>' +
        `<li class="sfcu-step" data-step="2"><div class="sfcu-sh"><b>${esc(t('2. Permissions for “ShellBot Computer” (not for ShellBot, not for tmux)', '2. 給「ShellBot Computer」的權限（不是給 ShellBot，也不是給 tmux）'))}</b></div>` +
          (known && installed ? `<div class="sfcu-line">${helperLine}</div>` : '') +
          permLine(t('Accessibility', '輔助使用'), known ? s.accessibility : null) +
          permLine(t('Screen Recording', '螢幕錄製'), known ? s.screen_recording : null) +
          '<div class="sfcu-btns">' +
            `<button type="button" class="btn btn-ghost sfcu-btn" data-pane="accessibility">${esc(t('Open the Accessibility settings', '打開輔助使用設定'))}</button>` +
            `<button type="button" class="btn btn-ghost sfcu-btn" data-pane="screen_recording">${esc(t('Open the Screen Recording settings', '打開螢幕錄製設定'))}</button>` +
          '</div>' +
          `<div class="sfcu-line sfcu-note">${esc(t('In the list, switch on “ShellBot Computer”. Opening a settings page asks macOS for nothing.', '在清單裡把「ShellBot Computer」打開。打開設定頁本身不會向 macOS 要求任何權限。'))}</div>` +
          '<div class="sfcu-btns">' +
            `<button type="button" class="btn btn-ghost sfcu-btn" data-act="grant"${known && installed && !pstate.working ? '' : ' disabled'}>${esc(t('Grant permissions', '授予權限'))}</button>` +
            (pstate.asked ? `<button type="button" class="btn btn-ghost sfcu-btn" data-act="relaunch"${pstate.working ? ' disabled' : ''}>${esc(t('Recheck', '重新確認權限'))}</button>` : '') +
          '</div>' +
          `<div class="sfcu-line sfcu-note">${esc(t('Grant permissions asks macOS once, only when you press it: a permission that already works is left alone; one that does not is cleared for ShellBot Computer only and asked for again.', '「授予權限」只在你按下時才向 macOS 要求一次：已經生效的權限不動；沒生效的那一項，只清掉「ShellBot Computer」自己的舊項目，再跳出 macOS 的詢問視窗。'))}</div>` +
          (pstate.note ? `<div class="sfcu-line sfcu-permnote ${pstate.bad ? 'bad' : ''}" role="status">${esc(pstate.note)}</div>` : '') +
        '</li>' +
        `<li class="sfcu-step" data-step="3"><div class="sfcu-sh"><b>${esc(t('3. Try it', '3. 試一下'))}</b></div>` +
          `<div class="sfcu-line">${statusOf(known && ready && enabledOn() ? true : null, !known ? t('Checking…', '檢查中…') : !ready ? t('Finish steps 1 and 2 first', '先完成步驟 1 和 2') : enabledOn() ? t('Ready', '準備好了') : t('The switch above is off', '上面的開關還沒開'))}</div>` +
          `<div class="sfcu-line">${esc(t('Ask an AI tab: “use mac_status to check the state of operating this computer”.', '去問一個 AI 分頁：「用 mac_status 看看操作電腦的狀態」。'))}</div>` +
          (enabledOn() ? '' : `<div class="sfcu-line sfcu-note">${esc(t('The switch above is off, so AI tabs are told this feature is off.', '上面的開關還沒打開，AI 分頁會被告知這個功能是關閉的。'))}</div>`) +
        '</li>' +
      '</ol>' +
      `<div class="sfcu-foot"><button type="button" class="btn btn-ghost sfcu-btn" data-act="recheck">${esc(t('Check again', '重新檢查'))}</button></div>`;
    const sw = p.querySelector('#setting-computer-use-enabled');
    sw.classList.toggle('on', enabledOn());
    sw.setAttribute('aria-checked', String(enabledOn()));
    sw.setAttribute('aria-label', t('Let AI tabs ask to operate this computer', '讓 AI 分頁可以要求操作這台電腦'));
    const lv = p.querySelector('#setting-computer-use-live');
    lv.classList.toggle('on', liveOn());
    lv.setAttribute('aria-checked', String(liveOn()));
    lv.setAttribute('aria-label', t('Live view (experimental)', '即時畫面（實驗性）'));
    for (const [id, key, en, zh] of [['setting-computer-use-fx-cursor', 'fx_cursor', 'Glow around the pointer', '指標光暈'],
      ['setting-computer-use-fx-screen', 'fx_screen', 'Frame around the screen', '螢幕邊緣光框']]) {
      const b = p.querySelector('#' + id);
      b.classList.toggle('on', fxOn(key));
      b.setAttribute('aria-checked', String(fxOn(key)));
      b.setAttribute('aria-label', t(en, zh));
    }
  }

  async function onClick(e) {
    const pane = e.target.closest('[data-pane]');
    if (pane) {
      const a = api();
      try { if (a) await a.computer_panel_open(pane.dataset.pane); } catch (_) { }
      return;
    }
    if (e.target.closest('[data-act="recheck"]')) { load(true); return; }
    if (e.target.closest('[data-act="grant"]')) { grantPermissions(); return; }
    if (e.target.closest('[data-act="relaunch"]')) { recheckPermissions(); return; }
    if (e.target.closest('#setting-computer-use-live')) {
      await save(s => {
        const b = s.computer_use && typeof s.computer_use === 'object' ? s.computer_use : {};
        s.computer_use = Object.assign({}, b, { live: b.live !== true });
      });
      render();
      return;
    }
    const fxBtn = e.target.closest('#setting-computer-use-fx-cursor, #setting-computer-use-fx-screen');
    if (fxBtn) {
      const key = fxBtn.id === 'setting-computer-use-fx-cursor' ? 'fx_cursor' : 'fx_screen';
      await save(s => {
        const b = s.computer_use && typeof s.computer_use === 'object' ? s.computer_use : {};
        s.computer_use = Object.assign({}, b, { [key]: !fxOn(key) });
      });
      render();
      load(true);          // the state read also tells a running helper the new switch (computer_panel.ask carries the flags)
      return;
    }
    if (e.target.closest('#setting-computer-use-enabled')) {
      await save(s => {
        const b = s.computer_use && typeof s.computer_use === 'object' ? s.computer_use : {};
        s.computer_use = Object.assign({}, b, { enabled: b.enabled !== true });
      });
      render();
    }
  }

  // ---- the two buttons of the person's (computer_permissions.py) -----------------------------------------------------------
  const GRANT_ERRORS = () => ({
    off: t('Turn on the two switches above first.', '請先打開上面的兩個開關。'),
    not_installed: t('The helper is not installed yet (step 1).', '還沒安裝輔助程式（步驟 1）。'),
    not_started: t('The helper did not start. Try again in a moment.', '輔助程式沒有啟動，請稍後再試一次。'),
    tccutil_failed: t('Could not reset the old entries. Switch ShellBot Computer on in the two lists by hand, then press Recheck.', '清不掉舊的授權項目。請自己在兩個清單裡把「ShellBot Computer」打開，再按「重新確認權限」。'),
    rate_limited: t('Asked a moment ago. Wait 20 seconds, then press Grant permissions again.', '剛剛才要求過。等 20 秒再按「授予權限」。'),
    not_available: t('This helper is too old for that. Build it again.', '這個輔助程式太舊，不支援。請重新建置。'),
    busy: t('A session or an approval is still open. End it (Ctrl+Option+Esc), then press Recheck again.', '還有 session 或核准沒有結束。先結束它（Ctrl+Option+Esc），再按一次「重新確認權限」。'),
    unsupported: t('Only on a Mac.', '只有 Mac 有。'),
  });
  const ASKED_NOTE = () => t('Switch on ShellBot Computer in both lists (Accessibility and Screen Recording), then press Recheck.',
    '在兩個清單（輔助使用、螢幕錄製）裡都把「ShellBot Computer」打開，然後按「重新確認權限」。');
  const refreshPanel = () => { if (doc.getElementById('sfcu-panel')) render(); };

  function stopPoll() { if (pollTimer) { root.clearInterval(pollTimer); pollTimer = null; } }
  function startPoll() {
    stopPoll();
    pollEnd = Date.now() + POLL_MAX_MS;
    pollTimer = root.setInterval(() => {
      const p = doc.getElementById('sfcu-panel');
      const both = state && state.accessibility === true && state.screen_recording === true;
      if (!p || !flagOn() || both || Date.now() > pollEnd) { stopPoll(); return; }
      if (p.getClientRects().length) load(true);
    }, POLL_MS);
  }

  async function grantPermissions() {
    const a = api();
    if (pstate.working || !a || !a.computer_permissions_grant) return;
    pstate = Object.assign({}, pstate, { working: true, note: t('Working…', '處理中…'), bad: false });
    refreshPanel();
    let r = null;
    try { r = JSON.parse(await a.computer_permissions_grant()); } catch (_) { r = null; }
    if (r && r.ok === true) {
      pstate = { working: false, asked: true, bad: false,
        note: (r.status === 'already_granted' ? t('Already allowed.', '已經允許了。') + ' ' : '') + ASKED_NOTE() };
      startPoll();
    } else {
      const known = r && GRANT_ERRORS()[r.code];
      pstate = { working: false, asked: pstate.asked, bad: true, note: known || t('It did not work. Try again.', '沒有成功，請再試一次。') };
    }
    refreshPanel();
    load(true);
  }

  async function recheckPermissions() {
    const a = api();
    if (pstate.working || !a || !a.computer_permissions_relaunch) return;
    pstate = Object.assign({}, pstate, { working: true, note: t('Restarting the helper…', '正在重新啟動輔助程式…'), bad: false });
    refreshPanel();
    let r = null;
    try { r = JSON.parse(await a.computer_permissions_relaunch()); } catch (_) { r = null; }
    if (r && r.ok === true && r.state && typeof r.state === 'object') {
      state = r.state;
      lastLoad = Date.now();
      const both = state.accessibility === true && state.screen_recording === true;
      pstate = { working: false, asked: !both, bad: false, note: both ? t('Both permissions are allowed.', '兩個權限都已允許。') : ASKED_NOTE() };
      if (both) stopPoll();
    } else {
      const known = r && GRANT_ERRORS()[r.code];
      pstate = { working: false, asked: true, bad: true, note: known || t('It did not work. Try again.', '沒有成功，請再試一次。') };
    }
    if (state && state.supported === false) { inject(); return; }
    refreshPanel();
  }

  async function load(force) {
    const p = doc.getElementById('sfcu-panel');
    if (busy || !flagOn() || !p || !p.getClientRects().length) return;      // nothing is asked while the section is hidden
    if (!force && Date.now() - lastLoad < FOCUS_GAP_MS) return;
    const a = api();
    if (!a || !a.computer_panel_state) return;
    busy = true;
    try {
      const r = JSON.parse(await a.computer_panel_state(false));
      state = r && typeof r === 'object' ? r : null;
    } catch (_) { state = null; }
    busy = false;
    lastLoad = Date.now();
    if (state && state.supported === false) { inject(); return; }
    render();
  }

  function inject() {
    const mac = isMac() && !(state && state.supported === false);
    const row = mac ? flagRow() : null;
    if (!mac) {
      const f = doc.getElementById('sfcu-flag'), p = doc.getElementById('sfcu-panel');
      if (f) f.remove();
      if (p) p.remove();
      return;
    }
    if (!row) return;
    const on = flagOn();
    row.querySelector('.sx-label').textContent = t('Operate this computer (experimental)', '操作這台電腦（實驗性）');
    row.querySelector('.sx-hint').textContent = t(
      'Lets AI tabs ask to operate apps on this Mac. You allow each session in a ShellBot Computer window, and every step in browsers, mail, chat, files and terminals asks you again. Off by default. macOS only.',
      '讓 AI 分頁可以要求操作這台 Mac 上的 App。每次 session 都由你在「ShellBot Computer」視窗允許，瀏覽器、郵件、聊天、檔案和終端機裡的每一步還會再問你。預設關閉，只有 macOS 有。');
    const sw = row.querySelector('.toggle-switch');
    sw.classList.toggle('on', on);
    sw.setAttribute('aria-checked', String(on));
    sw.setAttribute('aria-label', row.querySelector('.sx-label').textContent);
    const existing = doc.getElementById('sfcu-panel');
    if (!on) { stopPoll(); if (existing) existing.remove(); return; }
    const first = !existing;
    panelEl(row);
    render();
    if (first && observer == null) load(true);          // no IntersectionObserver (an old WebView): ask once now
  }

  function boot(tries) {
    const H = host();
    if (!H || !H.cfg() || !doc.getElementById('settings-panel-advanced')) { if (tries < 240) setTimeout(() => boot(tries + 1), 250); return; }
    inject();
    if (wired) return;
    wired = true;
    const gear = doc.getElementById('btn-settings');
    if (gear) gear.addEventListener('click', () => setTimeout(inject, 0));
    doc.addEventListener('sf-lang', () => { if (doc.getElementById('sfcu-panel')) inject(); });
    root.addEventListener('focus', () => { load(false); });
  }

  root.SFComputerUse = { inject, load, state: () => state, isMac };
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', () => boot(0));
  else boot(0);
})(typeof window !== 'undefined' ? window : globalThis);
