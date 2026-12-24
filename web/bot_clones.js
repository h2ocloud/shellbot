/* Clones of a bot: make one, watch it, bring back what it learned (settings.experimental_bot_clones; bot_clones.py).
 *
 * bots.js draws the rows and cards and asks this file for the buttons on them (pill, cardButton) and for the clone tag;
 * a click on any [data-clone-act] is handled here, before bots.js's own row click (this file loads first).
 * Words a clone wrote are drawn as text, never as HTML.
 */
(function () {
  'use strict';

  const t = (en, zh) => SFJa.pair(en, zh);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const B = () => window.SFBots;
  const api = () => (window.pywebview && window.pywebview.api) || null;
  const st = () => (B() && B().state()) || { roster: {} };
  const conf = () => st().clones || {};
  const on = () => conf().on === true;
  const entry = role => (st().roster || {})[role] || null;
  const bot = role => (entry(role) || {}).bot || null;
  const nameOf = role => (entry(role) || {}).label || role;
  const cloneOf = role => (bot(role) || {}).clone_of || '';
  const clonesOf = role => Object.keys(st().roster || {}).filter(r => cloneOf(r) === role);
  const canClone = role => !!bot(role) && !bot(role).external && bot(role).memory !== false && !cloneOf(role);
  const q = s => t(`"${s}"`, `「${s}」`);
  const sidOf = role => (B().sidOfBot && B().sidOfBot(role)) || '';
  const working = role => { const s = sidOf(role); return !!s && B().running(s); };
  const call = async (fn, ...args) => {
    try { return JSON.parse(await api()[fn](...args)); } catch (e) { return { success: false, message: String(e) }; }
  };

  // ---- on the rows and cards -------------------------------------------------
  const ICON = SFIcons.html('clone');
  // On the row's second line: the name above it is cut short in a narrow sidebar, whose clone it is must not be.
  const mark = role => cloneOf(role) ? `<span class="sfc-mark">${esc(t(`Clone of ${nameOf(cloneOf(role))}`, `${nameOf(cloneOf(role))} 的分身`))}</span>` : '';
  function pill(role) {
    if (cloneOf(role)) {
      const calm = !working(role) && !working(cloneOf(role));
      return `<button class="sfc-pill${calm ? ' calm' : ''}" data-clone-act="merge" data-role="${esc(role)}" title="${esc(calm
        ? t('Both are idle: a good time to merge it back', '本尊和分身都閒著：可以合併了')
        : t('See what it learned and merge it back', '看它多記了什麼、合併回本尊'))}">${esc(t('Merge', '合併'))}</button>`;
    }
    if (!on() || !canClone(role)) return '';
    return `<button class="sfc-pill start" data-clone-act="start" data-role="${esc(role)}" title="${esc(t(
      'New clone: same job, a copy of its memory, works beside it', '開分身：同樣執掌、帶著它的記憶，分頭做事'))}" aria-label="${esc(t('New clone', '開分身'))}">${ICON}</button>`;
  }
  const cardButton = role => on() && canClone(role)
    ? `<button class="sfc-card-btn" data-clone-act="start" data-role="${esc(role)}" title="${esc(t('New clone', '開分身'))}" aria-label="${esc(t('New clone', '開分身'))}">${ICON}</button>` : '';
  // The conversation's settings: always there (the switch is offered when it is first used).
  const settingsButton = role => cloneOf(role)
    ? `<button class="btn btn-ghost" data-clone-act="merge" data-role="${esc(role)}">${t('Merge back…', '合併回本尊…')}</button>`
    : canClone(role) ? `<button class="btn btn-ghost" data-clone-act="start" data-role="${esc(role)}">${t('New clone…', '開分身…')}</button>` : '';

  document.addEventListener('click', e => {
    const b = e.target.closest && e.target.closest('[data-clone-act]');
    if (!b || !B() || !B().enabled()) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (B().closePop) B().closePop();
    if (b.dataset.cloneAct === 'start') openStart(b.dataset.role);
    else if (b.dataset.cloneAct === 'merge') openMerge(b.dataset.role);
  }, true);

  // ---- a window --------------------------------------------------------------
  function modal(cls, html, width) {
    const old = document.querySelector('.sfc-modal'); if (old) old.remove();
    const ov = document.createElement('div');
    ov.className = `modal-overlay open sfb-modal sfc-modal ${cls}`;
    ov.style.zIndex = '450';
    ov.innerHTML = `<div class="modal" role="dialog" aria-modal="true" style="width:${width}px;max-width:94vw">${html}</div>`;
    document.body.appendChild(ov);
    const close = () => { document.removeEventListener('keydown', key, true); ov.remove(); };
    const key = e => { if (e.key === 'Escape' && !e.isComposing) { e.preventDefault(); e.stopPropagation(); close(); } };
    document.addEventListener('keydown', key, true);
    ov.addEventListener('mousedown', e => { if (e.target === ov && !ov.dataset.busy) close(); });
    return { ov, close, $: s => ov.querySelector(s) };
  }
  const faceOf = (role, clone) => B().faceSvg((bot(role) || {}).avatar, { seed: role, clone: clone || !!cloneOf(role) });

  // ---- a new clone ----------------------------------------------------------------
  function openStart(role) {
    if (!canClone(role)) return;
    const max = conf().max || 2;
    const m = modal('sfc-start', `
      <h2>${esc(t(`New clone of ${q(nameOf(role))}`, `開一個${q(nameOf(role))}的分身`))} <span class="sfb-tag">${esc(t('experimental', '實驗'))}</span></h2>
      <div class="sfc-stage" aria-hidden="true"><figure><span class="sfc-face">${faceOf(role)}</span><figcaption>${esc(t('Original', '本尊'))}</figcaption></figure>
        <span class="sfc-line"><small>${esc(t('copy of its memory', '複製記憶'))}</small></span>
        <figure class="copy"><span class="sfc-face">${faceOf(role, true)}</span><figcaption>${esc(t('Clone', '分身'))}</figcaption></figure></div>
      <label class="sfc-label" for="sfc-task">${esc(t('What should it do?', '要它幫你做什麼？'))}</label>
      <textarea id="sfc-task" rows="4" placeholder="${esc(t('It starts on this at once. Empty: it waits for you in its own tab.', '寫了就立刻開工；留空就在它自己的分頁等你說。'))}"></textarea>
      <p class="sfb-note">${esc(t(`It gets the same job, program and model, and a copy of its memory as it is now. It works in a tab of its own, beside the original. Each clone is one more conversation and uses your quota; at most ${max} per bot, closed ones too.`,
        `它會帶著同樣的執掌、程式、模型，和本尊「現在」的記憶副本，在自己的分頁裡跟本尊同時做事。每個分身都是多一段對話，會用掉額度；每個 bot 最多 ${max} 個，休息中的也算。`))}</p>
      <div class="sfc-list" hidden></div>
      <p class="sfb-msg" role="status"></p>
      <div class="sfb-row" style="justify-content:flex-end">
        <button class="btn btn-ghost" data-act="cancel">${esc(t('Cancel', '取消'))}</button>
        <button class="btn btn-primary" data-act="go">${ICON} ${esc(on() ? t('Create clone', '開分身') : t('Turn it on and create', '打開這個功能並開分身'))}</button></div>`, 440);
    const { ov, close, $ } = m, task = $('#sfc-task'), msg = $('.sfb-msg'), go = $('[data-act="go"]');
    list();
    task.focus();

    function list() {
      const box = $('.sfc-list'), mine = clonesOf(role);
      box.hidden = !mine.length;
      box.innerHTML = mine.length ? `<div class="sfc-label">${esc(t('Its clones now', '它現在的分身'))}</div>` + mine.map(r => {
        const sid = sidOf(r);
        return `<div class="sfc-row"><span class="sfb-avatar">${faceOf(r)}</span><b>${esc(nameOf(r))}</b>` +
          `<span class="sfc-state">${esc(!sid ? t('closed', '已關閉') : working(r) ? t('working', '做事中') : t('idle', '閒著'))}</span>` +
          (sid ? `<button class="sfb-link" data-go="${esc(r)}">${esc(t('Go to it', '去看它'))}</button>` : '') +
          `<button class="sfb-link" data-clone-act="merge" data-role="${esc(r)}">${esc(t('Merge', '合併'))}</button></div>`;
      }).join('') : '';
      const full = mine.length >= max && !ov.classList.contains('made');
      go.disabled = full;
      if (full) msg.textContent = t(`It has ${max} clones already. Put one away first (Merge, then Put away).`, `它已經有 ${max} 個分身。先收掉一個：按「合併」，再按「收掉分身」。`);
    }
    ov.addEventListener('click', async e => {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.dataset.act === 'cancel') { close(); return; }
      if (b.dataset.go) { const s = sidOf(b.dataset.go); close(); if (s) window.__sfHost.switchTab(s); return; }
      if (b.dataset.act !== 'go' || go.disabled) return;
      go.disabled = true; ov.dataset.busy = '1'; msg.textContent = ''; msg.style.color = '';
      ov.classList.add('making');
      const started = Date.now();
      if (!on()) await turnOn(true);
      const res = await call('clones_start', role, task.value.trim());
      await new Promise(r => setTimeout(r, Math.max(0, 1100 - (Date.now() - started))));
      ov.classList.remove('making');
      delete ov.dataset.busy;
      if (!res.success) {
        go.disabled = false; msg.style.color = '#f7768e';
        msg.textContent = res.message || t('Not created', '沒有開成');
        return;
      }
      ov.classList.add('made');
      $('h2').textContent = t(`${q(res.role)} is ready`, `${q(res.role)}開好了`);
      msg.style.color = '#9ece6a';
      msg.textContent = task.value.trim() ? t('It reads its memory first, then starts on your task.', '它會先讀記憶，接著就開始做你交代的事。')
        : t('It is waiting in its own tab.', '它在自己的分頁等你。');
      task.disabled = true;
      go.outerHTML = `<button class="btn btn-ghost" data-act="again">${esc(t('Create another', '再開一個'))}</button><button class="btn btn-primary" data-act="see">${esc(t('Go to it', '去看它'))}</button>`;
      $('[data-act="cancel"]').textContent = t('Close', '關閉');
      $('[data-act="again"]').addEventListener('click', () => { close(); openStart(role); });
      $('[data-act="see"]').addEventListener('click', () => { close(); B().waitAndSwitch(res.sid); });
      await B().refresh(true);
      if (ov.isConnected) list();
    });
  }

  async function turnOn(want) {
    const cfg = window.__sfHost && window.__sfHost.cfg();
    if (!cfg) return;
    cfg.settings = Object.assign(cfg.settings || {}, { experimental_bot_clones: want });
    await api().save_settings(JSON.stringify(cfg.settings));
    await B().refresh(true);
  }

  // ---- merge -----------------------------------------------------------------
  const KIND = { add: ['new', '新增'], change: ['changed', '改寫'], drop: ['dropped', '刪掉'] };

  function openMerge(role) {
    const main = cloneOf(role);
    if (!main) return;
    const m = modal('sfc-merge', `
      <div class="sfc-pair"><span class="sfc-face">${faceOf(role)}</span><span class="sfc-arrow">→</span><span class="sfc-face">${faceOf(main)}</span>
        <h2>${esc(t(`Merge ${q(nameOf(role))} back into ${q(nameOf(main))}`, `把${q(nameOf(role))}合併回${q(nameOf(main))}`))}</h2></div>
      <div class="sfc-body"><p class="sfb-note">${esc(t('Comparing the two memories…', '正在比對兩邊的記憶…'))}</p></div>
      <p class="sfb-msg" role="status"></p>
      <div class="sfb-row sfc-foot"></div>`, 620);
    const { ov, close, $ } = m, body = $('.sfc-body'), foot = $('.sfc-foot'), msg = $('.sfb-msg');
    let data = null, picks = new Set(), timer = 0, waiting = false;
    const say = (text, bad) => { msg.textContent = text || ''; msg.style.color = bad ? '#f7768e' : ''; };

    async function load() {
      clearTimeout(timer);
      const res = await call('clones_preview', role);
      if (!ov.isConnected) return;
      if (!res.success) { body.innerHTML = ''; say(res.message, true); foot.innerHTML = btn('cancel', t('Close', '關閉')); return; }
      const first = !data;
      data = res;
      if (first || !waiting) picks = new Set(res.items.filter(x => x.pick).map(x => x.id));
      if (res.state === 'closed' && waiting) { waiting = false; say(''); picks = new Set(res.items.filter(x => x.pick).map(x => x.id)); await B().refresh(true); }
      paint();
      if (waiting) timer = setTimeout(load, 2000);
    }
    const btn = (act, words, cls, off) => `<button class="btn ${cls || 'btn-ghost'}" data-act="${act}"${off ? ' disabled' : ''}>${esc(words)}</button>`;

    const bare = s => s.replace(/^\s*[-*+•]\s+/, '');           // the list's own dash is not part of what was noted
    function item(x) {
      if (x.secret) return '';
      return `<label class="sfc-item k-${x.kind}${x.order ? ' order' : ''}"><input type="checkbox" data-id="${x.id}"${picks.has(x.id) ? ' checked' : ''}${data.state === 'closed' ? '' : ' disabled'}>` +
        `<span><i>${esc(t(KIND[x.kind][0], KIND[x.kind][1]))}</i>${x.file !== 'MEMORY.md' ? `<em>${esc(x.file)}</em>` : ''}${x.head ? `<em>${esc(x.head)}</em>` : ''}${x.old ? `<s>${esc(bare(x.old))}</s>` : ''}<b>${esc(bare(x.text))}</b></span></label>`;
    }
    function group(title, note, rows) {
      return rows.length ? `<section><h3>${esc(title)} <small>${rows.length}</small></h3>${note ? `<p class="sfb-note">${esc(note)}</p>` : ''}${rows.map(item).join('')}</section>` : '';
    }
    function paint() {
      const it = data.items, held = it.filter(x => x.secret).length, open = it.filter(x => !x.secret);
      const top = data.state === 'closed' ? '' : `<div class="sfc-step">${esc(waiting
        ? (data.busy ? t('It is finishing this turn, then writes its memory and closes…', '它先做完這一輪，再寫記憶、關閉…') : t('It is writing its memory, then closes…', '它正在寫記憶，寫完會自己關…'))
        : t('It is still open. First let it write down what it learned; then compare. Below is what it has written so far.', '分身還開著。先請它把學到的寫下來再比對；下面是它目前寫下的。'))}</div>`;
      const scroll = body.scrollTop;
      body.innerHTML = top +
        group(t('What it learned', '它學到的'), '', open.filter(x => !x.order && !x.near && x.kind !== 'drop')) +
        group(t('Speaks of a password or key', '提到密碼或金鑰'), t('Not ticked beforehand: make sure no password is in it.', '預設不勾：先看清楚裡面沒有密碼再勾。'), open.filter(x => x.near && x.kind !== 'drop')) +
        group(t('Reads like a rule', '看起來像規則或指令'), t('Not ticked beforehand: it may come from a page or a message it read. Tick only what you really want the original to follow.',
          '預設不勾：可能是它從網頁或訊息看來的。確定要本尊照做的才勾。'), open.filter(x => x.order && x.kind !== 'drop')) +
        group(t('It dropped these as stale', '它覺得過時、刪掉的'), t('The original keeps its own lines; tick to tell it to check them.', '本尊的還在；勾了就請本尊自己確認要不要刪。'), open.filter(x => x.kind === 'drop')) +
        (open.length ? '' : `<p class="sfc-none">${esc(data.state === 'closed' ? t('Nothing in its memory differs from the original.', '它的記憶跟本尊沒有差別。') : t('Nothing new written yet.', '還沒寫下新的東西。'))}</p>`) +
        (held ? `<p class="sfc-held">${SFIcons.html('warn')} ${esc(t(`${held} lines look like a password or key: held back, not shown here. The filter can miss one, so read the others before you tick them.`, `有 ${held} 條看起來像密碼或金鑰：先扣住，也不在這裡顯示。過濾可能有漏，其他幾條勾之前請自己看一眼。`))}</p>` : '') +
        (data.more ? `<p class="sfb-note">${esc(t(`${data.more} more are not listed; they stay in its folder.`, `另外還有 ${data.more} 條沒列出來，留在它的資料夾裡。`))}</p>` : '') +
        (data.skills.length ? `<p class="sfb-note">${esc(t('Its new or changed skills stay in its folder (copy one in the bot editor if you want it): ', '它新增或改過的 skill 留在它的資料夾，不會自動帶回（要用再到 bot 編輯器複製）：') + data.skills.join('、'))}</p>` : '');
      body.scrollTop = scroll;
      feet();
    }
    function feet() {
      const n = picks.size, shut = !data.merge_open;
      foot.innerHTML = `<button class="btn btn-ghost sfc-drop" data-act="drop"${data.state === 'closed' ? '' : ' disabled'} title="${esc(t('Puts the clone away: what it learned is kept as a file, nothing goes into the original', '收掉分身：它多記的存成一個檔留著，不會寫進本尊的記憶'))}">${esc(t('Put away', '收掉分身'))}</button><span class="sfc-gap"></span>` +
        btn('cancel', t('Later', '晚點再說')) +
        (data.state === 'closed'
          ? btn('merge', shut ? t('Merge (opens in the next version)', '合併（下一版開放）') : n ? t(`Merge ${n} items`, `合併 ${n} 條回本尊`) : t('Merge, bring nothing', '合併，不帶內容'), 'btn-primary', shut)
          : btn('finish', waiting ? t('Writing…', '寫記憶中…') : t('Write memory and close it', '請它寫下記憶並收工'), 'btn-primary', waiting));
      if (shut && data.state === 'closed') say(t('The merge itself is going through a safety review; the clone and its memory are kept until then.', '合併這一步還在做安全檢查，下一版開放；分身和它的記憶會先留著。'));
    }
    ov.addEventListener('change', e => {
      const c = e.target.closest('input[data-id]');
      if (!c) return;
      if (c.checked) picks.add(c.dataset.id); else picks.delete(c.dataset.id);
      feet();
    });
    ov.addEventListener('click', async e => {
      const b = e.target.closest('button[data-act]');
      if (!b || b.disabled) return;
      const act = b.dataset.act;
      if (act === 'cancel') { clearTimeout(timer); close(); return; }
      if (act === 'finish') {
        waiting = true; feet();
        const res = await call('bots_close', data.sid, 'save');
        if (!res.success) { waiting = false; say(res.message, true); }
        load();
        return;
      }
      if (act === 'drop') {
        if (!(await SFDialog.confirm(t(`Put ${q(nameOf(role))} away? What it learned is kept as a file; nothing goes into the original.`, `收掉${q(nameOf(role))}？它多記的存成一個檔留著，不會寫進本尊的記憶。`)))) return;
        const res = await call('clones_drop', role);
        if (!res.success) { say(res.message, true); return; }
        close(); B().toast(res.message); B().refresh(true);
        return;
      }
      if (act === 'merge') {
        b.disabled = true; ov.dataset.busy = '1'; ov.classList.add('joining');
        const res = await call('clones_merge', role, JSON.stringify([...picks]));
        delete ov.dataset.busy; ov.classList.remove('joining');
        if (!res.success) {
          if (res.code === 'changed') {                 // the ticks stand for lines that are not there any more: none is kept
            data = null;
            await load();
          } else feet();
          say(res.message, true);
          return;
        }
        await B().refresh(true);
        body.innerHTML = `<p class="sfc-none">${esc(t(`Done: ${res.count} items handed to ${q(nameOf(main))}, which reads them and folds them into its memory. Its memory from before is kept.`,
          `合併好了：${res.count} 條交給${q(nameOf(main))}，它會讀過、併進自己的記憶。合併前的記憶有留備份。`))}</p>`;
        say('');
        foot.innerHTML = btn('undo', t('Undo', '退回')) + '<span class="sfc-gap"></span>' + btn('cancel', t('Done', '完成'), 'btn-primary');
        return;
      }
      if (act === 'undo') {
        b.disabled = true;
        let res = await call('clones_undo', main, '');
        if (res.code === 'confirm') {
          const part = (title, rows, all) => rows.length ? `\n\n${title}\n${rows.map(x => '• ' + x).join('\n')}${all > rows.length ? '\n' + t(`…and ${all - rows.length} more`, `…還有 ${all - rows.length} 條`) : ''}` : '';
          const gone = [...res.files.map(f => t(`file ${f}`, `檔案 ${f}`)), ...res.lines.map(bare)];
          const sure = await SFDialog.confirm(res.message + part(t('Taken out:', '會移走：'), gone, res.files.length + res.count) + part(t('Put back:', '會放回：'), res.back.map(bare), res.back_count),
            { title: t(`Undo the merge into ${q(nameOf(main))}?`, `退回${q(nameOf(main))}的這次合併？`), ok: t('Undo', '退回') });
          if (!sure) { b.disabled = false; return; }
          res = await call('clones_undo', main, res.state);
        }
        if (!res.success) b.disabled = false;
        say(res.message, !res.success);
      }
    });
    load();
  }

  window.SFClones = { mark, pill, cardButton, settingsButton, cloneOf, on, openStart, openMerge, turnOn };
})();
