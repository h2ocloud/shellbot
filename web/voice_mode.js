/* Voice mode (experimental, macOS only, off by default): hands-free control of this Mac by voice.
 * Python side: voice_mode_state / voice_mode_toggle / voice_mode_halt (api_voice_mode.py). The words in the floating bar are drawn by a
 * native helper, not by this page; each sentence goes, without a review box, to one chosen "operation tab" where an AI operates the computer.
 *
 * Here: (1) Settings -> Advanced, directly after "Operate this computer" (computer_use.js: #sfcu-flag, #sfcu-panel), since
 * voice mode is that feature driven by voice: a switch (settings.voice_mode.enabled; disabled, with the reason, until both
 * "Operate this computer" switches are on) and, while it is on, the operation tab (settings.voice_mode.target, "active" | a
 * tab's sid) with the hints; (2) a toggle button at the right end of the tab bar, or of the conversation style's header (#term-head) where the tab bar is
 * hidden (so it is there in the terminal and the chat view alike, unlike #mic-fab, which the chat view hides), shown only while the
 * feature is switched on and supported; (3) Esc while voice mode is on and nothing is asking for Esc calls voice_mode_halt; when the
 * operation tab is the one on screen the key goes no further, as Python sends that tab exactly one Esc (two would open the AI's own
 * menus); on another tab it still reaches that tab; (4) window.__sfVoiceMode({on, why, label, sid}),
 * which Python calls whenever voice mode turns on or off by itself (hotkey, stop key, screen lock, session over).
 * Nothing here records or sends audio.
 */
(function (root) {
  'use strict';
  const doc = root.document;
  if (!doc) return;
  const host = () => root.__sfHost || null;
  const api = () => (root.pywebview && root.pywebview.api) || null;
  const t = (en, zh) => (root.SFJa ? root.SFJa.pair(en, zh) : en);
  const isMac = () => /Mac/i.test((root.navigator && (root.navigator.platform || root.navigator.userAgent)) || '');
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  let wired = false, status = null, on = false, onLabel = '', onSid = '', toggling = false;

  const block = () => {
    const H = host(), c = H && H.cfg && H.cfg(), s = c && c.settings, b = s && s.voice_mode;
    return b && typeof b === 'object' ? b : {};
  };
  const enabled = () => block().enabled === true;
  // both "Operate this computer" switches (Settings -> Advanced): voice mode has the AI operate this Mac
  const computerOn = () => {
    const H = host(), c = H && H.cfg && H.cfg(), s = c && c.settings, b = s && s.computer_use;
    return !!(s && s.experimental_computer_use === true && b && typeof b === 'object' && b.enabled === true);
  };
  const target = () => (typeof block().target === 'string' && block().target ? block().target : 'active');
  const supported = () => !!status && status.supported === true;

  async function save(patch) {
    const H = host(), c = H && H.cfg && H.cfg(), a = api();
    if (!c) return;
    c.settings = c.settings || {};
    c.settings.voice_mode = Object.assign({}, block(), patch);
    try { if (a) await a.save_settings(JSON.stringify(c.settings)); } catch (_) { }
  }

  async function load() {
    const a = api();
    if (!a || !a.voice_mode_state) return;
    try { status = JSON.parse(await a.voice_mode_state()); } catch (_) { status = null; }
    if (status && typeof status.on === 'boolean') { on = status.on; onSid = on ? String(status.sid || '') : ''; if (!on) onLabel = ''; }
    render();
  }

  // The words for each reason Python gives (why: the settings row; the others: what a refused toggle says).
  function reasonText(code) {
    switch (code) {
      case 'unsupported': return t('Voice mode needs macOS 26 or later.', '聲控模式需要 macOS 26 以上。');
      case 'no_ffmpeg': return t('ffmpeg is missing (the microphone button in a terminal offers to install it)', '缺少 ffmpeg（終端機裡的麥克風按鈕可以幫你安裝）');
      case 'no_speech': return t('The on-device speech helper is not available on this Mac.', '這台 Mac 上沒有可用的語音辨識輔助程式。');
      case 'disabled': return t('Voice mode is switched off. Turn it on in Settings → Advanced first.', '聲控模式還沒開啟。請先到「設定 → 進階」開啟。');
      case 'no_computer': return t('Turn on "Operate this computer" above first: voice mode has the AI operate this Mac.', '請先打開上面的「操作電腦」：聲控模式是用說的讓 AI 操作這台 Mac。');
      case 'no_target': return t('There is no tab to operate: the chosen tab is gone, or no tab is on screen.', '沒有可以操作的分頁：選的分頁已經不在，或畫面上沒有分頁。');
      case 'not_ai': return t('That tab does not run an AI, so there is nothing to operate the computer with. Pick a tab that runs one.', '那個分頁沒有在跑 AI，沒辦法拿來操作電腦。請改選有 AI 的分頁。');
      case 'busy': return t('The microphone is recording for the microphone button. Finish that first.', '麥克風正在替麥克風按鈕錄音，請先結束那一段。');
      case 'ended': return t('The microphone or the speech helper did not start.', '麥克風或語音辨識程式沒有啟動。');
      default: return '';
    }
  }

  // Python turned the microphone off by itself (the person's own switch, hotkey or setting needs no message).
  function offText(code) {
    switch (code) {
      case 'stop_key': return t('The stop key ended voice mode: the microphone is off.', '停止鍵結束了聲控模式，麥克風已關閉。');
      case 'banner_stop': return t('You pressed Stop on the red bar: operating this computer and voice mode are off.', '你按了紅條上的停止：操作電腦和聲控模式都已關閉。');
      case 'screen_locked': return t('The screen locked: voice mode and the microphone are off.', '螢幕鎖定了，聲控模式和麥克風已關閉。');
      case 'expired': return t('The live session ran out: voice mode and the microphone are off.', '即時工作階段時間到了，聲控模式和麥克風已關閉。');
      case 'idle': return t('Nothing heard for 15 minutes: voice mode and the microphone are off.', '15 分鐘沒聽到聲音，聲控模式和麥克風已關閉。');
      case 'ended': return t('The microphone stopped: voice mode is off.', '麥克風停止了，聲控模式已關閉。');
      case 'no_target': return t('The operation tab is gone: voice mode and the microphone are off.', '操作分頁不見了，聲控模式和麥克風已關閉。');
      case 'voice': return t('You said to turn voice mode off: the microphone is off.', '你說了關閉聲控，麥克風已關閉。');
      case 'sfctl': return t('The AI in the operation tab turned voice mode off, as you asked: the microphone is off.', '操作分頁的 AI 照你的要求關閉了聲控，麥克風已關閉。');
      default: return '';
    }
  }

  // ---- the toggle button, at the right end of the tab bar -------------------------------------------------
  const ICON = '<svg class="sfi vm-svg" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' +
    '<rect x="9.5" y="3" width="5" height="10" rx="2.5"/><path d="M7 11a5 5 0 0 0 10 0"/><path d="M12 16v3.5M9.5 19.5h5"/>' +
    '<path d="M4.2 8.5a5 5 0 0 0 0 5M19.8 8.5a5 5 0 0 1 0 5"/></svg>';

  function css() {
    if (doc.getElementById('sfvm-css')) return;
    const st = doc.createElement('style');
    st.id = 'sfvm-css';
    st.textContent =
      // a labelled pill, not a bare icon: it is the one control to start voice mode, and must not look like the push-to-talk microphone
      '#btn-voice-mode { position: relative; display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; font-weight: 600; line-height: 1;' +
      ' padding: 5px 12px; margin: 0 4px; border-radius: 999px; border: 1px solid #7aa2f7; background: rgba(122,162,247,.16); color: #c0caf5; white-space: nowrap; }' +
      '#btn-voice-mode:hover { background: rgba(122,162,247,.28); color: #fff; }' +
      '#btn-voice-mode .vm-svg { width: 15px; height: 15px; color: #7aa2f7; flex: none; }' +
      '#btn-voice-mode .vm-to { font-weight: 400; color: #a9b1d6; max-width: 10em; overflow: hidden; text-overflow: ellipsis; }' +
      '#btn-voice-mode .vm-key { font-weight: 400; color: #737aa2; font-size: 11.5px; }' +
      '#btn-voice-mode .vm-dot { display: none; width: 8px; height: 8px; border-radius: 50%; background: #fff; flex: none; }' +
      '#btn-voice-mode.vm-on { background: #db4b6b; border-color: #f7768e; color: #fff; }' +
      '#btn-voice-mode.vm-on .vm-svg, #btn-voice-mode.vm-on .vm-to, #btn-voice-mode.vm-on .vm-key { color: #fff; }' +
      '#btn-voice-mode.vm-on .vm-dot { display: block; animation: vmpulse 1.4s ease-in-out infinite; }' +
      '@keyframes vmpulse { 0%, 100% { opacity: 1; } 50% { opacity: .35; } }' +
      'body.sf-still #btn-voice-mode.vm-on .vm-dot { animation: none; }' +
      '#sfvm-toast { position: fixed; top: 52px; left: 50%; transform: translateX(-50%); z-index: 300; max-width: min(520px, calc(100vw - 32px)); padding: 8px 14px;' +
      ' border-radius: 8px; background: #1f2335; border: 1px solid #3b4261; color: #c0caf5; font-size: 12.5px; line-height: 1.5; box-shadow: 0 4px 16px rgba(0,0,0,.35); }';
    doc.head.appendChild(st);
  }

  function button() {
    let b = doc.getElementById('btn-voice-mode');
    if (b) return b;
    const bar = doc.getElementById('tab-bar');
    if (!bar) return null;
    css();
    b = doc.createElement('button');
    b.id = 'btn-voice-mode'; b.type = 'button';
    b.innerHTML = '<span class="vm-dot"></span>' + ICON + '<span class="vm-text"></span><span class="vm-to"></span><span class="vm-key"></span>';
    b.style.display = 'none';
    b.addEventListener('click', toggle);
    place(b);
    return b;
  }

  // The tab bar in the terminal style; in the conversation style the tab bar is hidden and the chat view parks its own controls in
  // #term-head (web/chat.js), so the button goes there, next to the Chat / Terminal switch.
  function place(b) {
    const bar = doc.getElementById('tab-bar'), head = doc.getElementById('term-head');
    if (doc.body.classList.contains('sf-chat-style') && head) {
      const sw = doc.getElementById('chat-switch');
      if (b.parentNode !== head) head.insertBefore(b, sw && sw.parentNode === head ? sw : null);
    } else if (bar && b.parentNode !== bar) {
      const spacer = bar.querySelector('.tab-spacer');
      if (spacer) spacer.after(b); else bar.appendChild(b);
    }
  }

  function syncButton() {
    const b = button();
    if (!b) return;
    place(b);
    b.style.display = enabled() && supported() && computerOn() ? '' : 'none';
    b.classList.toggle('vm-on', on);
    b.setAttribute('aria-pressed', String(on));
    // the words on the pill: what a click does, and where the sentences go
    const cur = target(), named = cur !== 'active' ? (tabs().find(x => x.sid === cur) || {}).label : '';
    const to = on ? onLabel : named;
    b.querySelector('.vm-text').textContent = on ? t('Voice mode on · click to stop', '聲控中・點一下關閉') : t('Start voice mode', '開始聲控');
    b.querySelector('.vm-to').textContent = to ? '→ ' + to : '';
    b.querySelector('.vm-key').textContent = on ? '' : '⌃⌥M';
    const title = on ? t('Voice mode is listening — click to turn off', '聲控模式聆聽中，點一下關閉') + (onLabel ? ' · ' + onLabel : '')
      : t('Voice mode (Ctrl+Option+M)', '聲控模式（Ctrl+Option+M）') + (named ? ' → ' + named : '');
    b.title = title;
    b.setAttribute('aria-label', title);
  }

  function toast(msg) {
    if (!msg) return;
    css();
    let n = doc.getElementById('sfvm-toast');
    if (n) n.remove();
    n = doc.createElement('div');
    n.id = 'sfvm-toast'; n.setAttribute('role', 'status');
    n.textContent = msg;
    doc.body.appendChild(n);
    setTimeout(() => { if (n.parentNode) n.remove(); }, 7000);
  }

  function setOn(next, label, sid) {
    on = !!next;
    onLabel = on ? String(label || '') : '';
    if (sid !== undefined) onSid = on ? String(sid || '') : '';
    if (status) status.on = on;
    syncButton();
    render();
  }

  async function toggle() {
    const a = api(), H = host();
    if (!a || !a.voice_mode_toggle || toggling) return;
    toggling = true;
    let r;
    try { r = JSON.parse(await a.voice_mode_toggle((H && H.active && H.active()) || '')); } catch (_) { r = { ok: false, reason: 'error' }; }
    toggling = false;
    r = r || {};
    if (typeof r.on === 'boolean') setOn(r.on, r.target_label, r.sid);
    if (r.ok) return;
    const why = reasonText(r.reason) || (t('Voice mode could not start', '聲控模式沒辦法開始') + (r.reason ? ' (' + r.reason + ')' : ''));
    if (root.SFDialog && SFDialog.alert) await SFDialog.alert(why); else toast(why);
  }

  // Python turned voice mode on or off by itself.
  root.__sfVoiceMode = function (p) {
    p = p || {};
    setOn(p.on === true, p.label, p.sid);
    if (p.on !== true && p.why) {
      // Voice mode off ends operating this computer too (Python, _vm_end_computer): say so when a session ended.
      const stopped = p.computer_stopped === true
        ? t('Operating this computer stopped too.', '操作電腦也停止了。') : '';
      const said = offText(p.why);
      const text = said && stopped ? said + ' ' + stopped
        : said || (stopped ? t('Voice mode is off, and operating this computer stopped too.', '已關閉聲控，也停止了操作電腦。') : '');
      if (text) toast(text);
    }
  };

  // ---- Esc: stop the current operation ---------------------------------------------------------------------
  const shown = sel => Array.prototype.some.call(doc.querySelectorAll(sel), n => n.getClientRects().length > 0);
  function askingForEsc() {
    if (root.SFDialog && SFDialog.isOpen && SFDialog.isOpen()) return true;
    return shown('.modal-overlay.open, .sf-dialog, #sfo-overlay, .sfg-layer, .sfg-help-veil, .sf-menu, #mic-review, #paste-confirm-bar');
  }
  function onEsc(e) {
    if (e.key !== 'Escape' || e.repeat || e.isComposing || e.keyCode === 229 || !on || askingForEsc()) return;
    const H = host(), here = (H && H.active && H.active()) || '';
    if (onSid && here === onSid) {   // the operation tab is on screen: Python sends it its one Esc, so this one goes no further
      e.preventDefault();
      e.stopImmediatePropagation();
    }
    const a = api();
    if (a && a.voice_mode_halt) { try { Promise.resolve(a.voice_mode_halt()).catch(() => { }); } catch (_) { } }
  }

  // ---- Settings rows -----------------------------------------------------------------------------------------
  function rows() {
    const card = doc.querySelector('#settings-panel-advanced .sx-card');
    if (!card) return null;
    let flag = doc.getElementById('sfvm-flag');
    if (!flag) {
      flag = doc.createElement('div');
      flag.id = 'sfvm-flag'; flag.className = 'sx-row';
      flag.innerHTML = '<div class="sx-txt"><div class="sx-label"></div><div class="sx-hint"></div></div>' +
        '<div class="sx-ctl"><button type="button" class="toggle-switch" id="setting-voice-mode" role="switch" data-guide="voice-mode"></button></div>';
      flag.querySelector('button').addEventListener('click', async ev => {
        if (ev.currentTarget.disabled) return;
        await save({ enabled: !enabled() });
        render();
        setTimeout(load, 400);               // the save registered or dropped the hotkey: ask again
      });
    }
    let more = doc.getElementById('sfvm-more');
    if (!more) {
      more = doc.createElement('div');
      more.id = 'sfvm-more'; more.className = 'sx-row sx-stack';
      more.addEventListener('change', async e => {
        if (e.target && e.target.id === 'sfvm-target') await save({ target: e.target.value || 'active' });
      });
    }
    // directly after "Operate this computer" (computer_use.js may draw its rows a moment later: keep the order whichever came first)
    const anchor = doc.getElementById('sfcu-panel') || doc.getElementById('sfcu-flag');
    if (anchor) { if (flag.previousElementSibling !== anchor) anchor.after(flag); }
    else if (!flag.parentNode) {
      const actions = card.querySelector('.sx-actions');
      if (actions) card.insertBefore(flag, actions); else card.appendChild(flag);
    }
    if (more.previousElementSibling !== flag) flag.after(more);
    return { flag, more };
  }

  // the tabs as the sidebar names them: local tabs, in the sidebar's order
  function tabs() {
    const H = host();
    if (!H || !H.sessions) return [];
    const all = H.sessions() || {};
    const order = (H.order && H.order()) || Object.keys(all);
    const label = (sid, s) => ((root.SFChat && SFChat.label) ? SFChat.label(sid, s.label) : s.label) || sid;
    return order.filter(sid => all[sid] && !all[sid].isRemote).map(sid => ({ sid, label: label(sid, all[sid]) }));
  }

  function render() {
    const r = isMac() ? rows() : null;
    if (!isMac()) {
      ['sfvm-flag', 'sfvm-more'].forEach(id => { const n = doc.getElementById(id); if (n) n.remove(); });
      syncButton();
      return;
    }
    if (!r) { syncButton(); return; }
    const isOn = enabled(), noComputer = !computerOn(), unsupported = (!!status && status.supported === false) || noComputer;
    r.flag.querySelector('.sx-label').textContent = t('Voice mode (experimental)', '聲控模式（實驗性）');
    r.flag.querySelector('.sx-hint').textContent = noComputer ? reasonText('no_computer') : unsupported
      ? (reasonText(status.why) || reasonText('unsupported'))
      : t('Control this Mac hands-free: the microphone listens, and each sentence goes to one tab where an AI operates the computer. Speech is recognised on this Mac. Off by default. macOS only.',
          '用說的控制這台 Mac：麥克風持續聆聽，每說完一句就送到一個分頁，由裡面的 AI 操作電腦。語音在這台 Mac 上辨識。預設關閉，只有 macOS 有。');
    const sw = r.flag.querySelector('.toggle-switch');
    sw.classList.toggle('on', isOn && !unsupported);
    sw.disabled = unsupported;
    sw.setAttribute('aria-disabled', String(unsupported));
    sw.setAttribute('aria-checked', String(isOn && !unsupported));
    sw.setAttribute('aria-label', r.flag.querySelector('.sx-label').textContent);
    r.more.style.display = isOn && !unsupported ? '' : 'none';
    syncButton();
    if (!isOn || unsupported) return;
    const list = tabs();
    const cur = target();
    let opts = `<option value="active">${esc(t('The tab on screen when you turn it on', '開啟時畫面上的分頁'))}</option>` +
      list.map(x => `<option value="${esc(x.sid)}">${esc(x.label)}</option>`).join('');
    if (cur !== 'active' && !list.some(x => x.sid === cur)) opts += `<option value="${esc(cur)}">${esc(t('A tab that is closed', '已經關閉的分頁'))}</option>`;
    const key = JSON.stringify([opts, cur]);
    if (r.more.dataset.key !== key) {
      r.more.dataset.key = key;
      r.more.innerHTML =
        `<div class="sx-txt"><label class="sx-label" for="sfvm-target">${esc(t('Operation tab', '操作分頁'))}</label></div>` +
        `<div class="sx-ctl"><select id="sfvm-target" class="sx-input">${opts}</select></div>` +
        `<div class="sx-hint">${esc(t('Hotkey: Ctrl+Option+M turns voice mode on and off.', '快速鍵：Ctrl+Option+M 開啟或關閉聲控模式。'))}</div>` +
        `<div class="sx-hint">${esc(t('To stop what it is doing: say 「停」, press Esc while the ShellBot window is in front, or press Ctrl+Option+Esc (that one also turns the microphone off).',
          '要讓它停下來：說「停」、在 ShellBot 視窗最上層時按 Esc，或按 Ctrl+Option+Esc（這個同時會關掉麥克風）。'))}</div>` +
        `<div class="sx-hint">${esc(t('The words are sent without a review box. Sounds from the speakers are heard and sent too.', '說的話不會先給你確認就直接送出。喇叭播出來的聲音也會被聽到、被送出。'))}</div>` +
        `<div class="sx-hint">${esc(t('The first command asks for a live session in the helper\'s window: tick Live and allow it. It lasts 15 minutes. In browsers, mail, chat, files, terminals and AI apps every step then asks you there.', '第一次下指令時，助手視窗會請你允許：勾「即時模式」再按允許，有效 15 分鐘。之後在瀏覽器、郵件、聊天、檔案、終端機和 AI 類 App 裡，每一步都會在那裡問你。'))}</div>`;
    }
    const s = r.more.querySelector('#sfvm-target');
    if (s) s.value = cur;
  }

  function boot(tries) {
    const H = host();
    if (!H || !H.cfg() || !doc.getElementById('settings-panel-advanced') || !doc.getElementById('tab-bar')) { if (tries < 240) setTimeout(() => boot(tries + 1), 250); return; }
    render();
    if (wired) return;
    wired = true;
    const gear = doc.getElementById('btn-settings');
    if (gear) gear.addEventListener('click', () => setTimeout(() => { render(); if (enabled()) load(); }, 0));
    doc.addEventListener('sf-lang', render);
    // "Operate this computer" switched on or off: the voice mode row follows (its save is awaited there, then drawn again)
    doc.addEventListener('click', e => {
      const id = e.target && e.target.closest && (e.target.closest('button') || {}).id;
      if (id === 'setting-experimental-computer-use' || id === 'setting-computer-use-enabled') setTimeout(render, 400);
    });
    root.addEventListener('focus', () => { if (enabled()) load(); });
    root.addEventListener('keydown', onEsc, true);
    if (root.MutationObserver) new MutationObserver(syncButton).observe(doc.body, { attributes: true, attributeFilter: ['class'] });
    if (enabled()) load();
  }

  root.SFVoiceMode = { render, load, state: () => status, isOn: () => on };
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', () => boot(0));
  else boot(0);
})(typeof window !== 'undefined' ? window : globalThis);
