/* Settings -> Telegram Bridge -> the speech-to-text card: "Voice control (experimental)" (off by default, macOS only).
 * Python side: api_voice_control.py (voice_control_status, and the hotkey itself), voice_control.py, voice_hotkey.py.
 *
 * One row with the switch settings.voice_control.enabled; while it is on, a second row: where the words go
 * (settings.voice_control.target, "primary" | "active"), whether the on-device speech engine is installed (with the existing
 * "Install local STT" button one click away) and whether the hotkey is registered. The switch does what the whole feature
 * hangs on: the hotkey exists only while it is on (save_settings registers or drops it). Nothing here records or sends audio.
 */
(function (root) {
  'use strict';
  const doc = root.document;
  if (!doc) return;
  const host = () => root.__sfHost || null;
  const api = () => (root.pywebview && root.pywebview.api) || null;
  const t = (en, zh) => (root.SFJa ? root.SFJa.pair(en, zh) : en);
  const isMac = () => /Mac/i.test((root.navigator && (root.navigator.platform || root.navigator.userAgent)) || '');
  let wired = false, status = null;

  const block = () => {
    const H = host(), c = H && H.cfg && H.cfg(), s = c && c.settings, b = s && s.voice_control;
    return b && typeof b === 'object' ? b : {};
  };
  const enabled = () => block().enabled === true;
  const target = () => (block().target === 'active' ? 'active' : 'primary');

  async function save(patch) {
    const H = host(), c = H && H.cfg && H.cfg(), a = api();
    if (!c) return;
    c.settings = c.settings || {};
    c.settings.voice_control = Object.assign({}, block(), patch);
    try { if (a) await a.save_settings(JSON.stringify(c.settings)); } catch (_) { }
  }

  async function load() {
    const a = api();
    if (!a || !a.voice_control_status) return;
    try { status = JSON.parse(await a.voice_control_status()); } catch (_) { status = null; }
    render();
  }

  function rows() {
    const sel = doc.getElementById('stt-backend');
    const card = sel && sel.closest('.sx-card');
    if (!card) return null;
    let flag = doc.getElementById('sfvc-flag');
    if (!flag) {
      flag = doc.createElement('div');
      flag.id = 'sfvc-flag'; flag.className = 'sx-row';
      flag.innerHTML = '<div class="sx-txt"><div class="sx-label"></div><div class="sx-hint"></div></div>' +
        '<div class="sx-ctl"><button type="button" class="toggle-switch" id="setting-voice-control" role="switch" data-guide="voice-control"></button></div>';
      const actions = card.querySelector('.sx-actions');
      if (actions) card.insertBefore(flag, actions); else card.appendChild(flag);
      flag.querySelector('button').addEventListener('click', async () => {
        await save({ enabled: !enabled() });
        render();
        setTimeout(load, 400);               // the save registered or dropped the hotkey: ask again
      });
    }
    let more = doc.getElementById('sfvc-more');
    if (!more) {
      more = doc.createElement('div');
      more.id = 'sfvc-more'; more.className = 'sx-row sx-stack';
      flag.after(more);
      more.addEventListener('change', async e => {
        if (e.target && e.target.id === 'sfvc-target') await save({ target: e.target.value === 'active' ? 'active' : 'primary' });
      });
      more.addEventListener('click', e => {
        if (e.target.closest('[data-act="install"]')) { const b = doc.getElementById('btn-stt-install'); if (b) b.click(); setTimeout(load, 6000); }
        if (e.target.closest('[data-act="recheck"]')) load();
      });
    }
    return { flag, more };
  }

  function line(ok, text) { return `<div class="sx-hint">${ok === true ? '✓' : ok === false ? '✗' : '·'} ${text}</div>`; }
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function render() {
    const mac = isMac() && !(status && status.supported === false);
    const r = mac ? rows() : null;
    if (!mac) {
      ['sfvc-flag', 'sfvc-more'].forEach(id => { const n = doc.getElementById(id); if (n) n.remove(); });
      return;
    }
    if (!r) return;
    const on = enabled();
    r.flag.querySelector('.sx-label').textContent = t('Voice control (experimental)', '語音控制（實驗性）');
    r.flag.querySelector('.sx-hint').textContent = t(
      'Press Ctrl+Option+V, speak, press it again: check the words and press Enter to type them into a tab. Speech is turned into text on this Mac only, and the recording is deleted right after. Off by default. macOS only.',
      '按 Ctrl+Option+V 說話，再按一次，看過文字後按 Enter，就會打進一個分頁。語音只在這台 Mac 上轉成文字，錄音轉完就刪。預設關閉，只有 macOS 有。');
    const sw = r.flag.querySelector('.toggle-switch');
    sw.classList.toggle('on', on);
    sw.setAttribute('aria-checked', String(on));
    sw.setAttribute('aria-label', r.flag.querySelector('.sx-label').textContent);
    r.more.style.display = on ? '' : 'none';
    if (!on) return;
    const known = !!status;
    const engine = known ? status.engine === true : null;
    const reg = known ? status.registered === true : null;
    r.more.innerHTML =
      `<div class="sx-txt"><label class="sx-label" for="sfvc-target">${esc(t('Send the words to', '把話送到'))}</label></div>` +
      '<div class="sx-ctl"><select id="sfvc-target" class="sx-input">' +
        `<option value="primary">${esc(t('The primary bot\'s tab', '主要 bot 的分頁'))}</option>` +
        `<option value="active">${esc(t('The tab on screen', '畫面上的分頁'))}</option></select></div>` +
      line(engine, esc(!known ? t('Checking…', '檢查中…')
        : engine ? t('On-device speech engine: ready', '這台電腦上的語音辨識：已就緒')
        : t('On-device speech engine: not installed. Voice control only uses this one, never a remote service.', '這台電腦上的語音辨識：尚未安裝。語音控制只用這一個，不會用遠端服務。'))) +
      (known && !engine ? `<div class="sx-actions"><button type="button" class="btn btn-ghost" data-act="install">${esc(t('Install local STT', '安裝本地 STT'))}</button></div>` : '') +
      (known && status.stt_off ? line(false, esc(t('Speech-to-text is set to Off above, so voice control cannot listen.', '上面的語音轉文字設成「Off」，語音控制沒辦法聽。'))) : '') +
      (known && !status.ffmpeg ? line(false, esc(t('ffmpeg is missing (the microphone button in a terminal offers to install it)', '缺少 ffmpeg（終端機裡的麥克風按鈕可以幫你安裝）'))) : '') +
      line(reg, esc(!known ? '' : reg ? t('Hotkey Ctrl+Option+V is on', '快速鍵 Ctrl+Option+V 已啟用')
        : t('Hotkey Ctrl+Option+V could not be registered (another app may be using it)', '快速鍵 Ctrl+Option+V 註冊失敗（可能被別的 App 佔用）'))) +
      `<div class="sx-actions"><button type="button" class="btn btn-ghost" data-act="recheck">${esc(t('Check again', '重新檢查'))}</button></div>`;
    const sel = r.more.querySelector('#sfvc-target');
    if (sel) sel.value = target();
  }

  function boot(tries) {
    const H = host();
    if (!H || !H.cfg() || !doc.getElementById('stt-backend')) { if (tries < 240) setTimeout(() => boot(tries + 1), 250); return; }
    render();
    if (wired) return;
    wired = true;
    const gear = doc.getElementById('btn-settings');
    if (gear) gear.addEventListener('click', () => setTimeout(() => { render(); if (enabled()) load(); }, 0));
    doc.addEventListener('sf-lang', render);
    root.addEventListener('focus', () => { if (enabled() && doc.getElementById('sfvc-more') && doc.getElementById('sfvc-more').getClientRects().length) load(); });
    if (enabled()) load();
  }

  root.SFVoiceControl = { render, load, state: () => status };
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', () => boot(0));
  else boot(0);
})(typeof window !== 'undefined' ? window : globalThis);
