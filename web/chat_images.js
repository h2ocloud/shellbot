/* The chat view's pictures (web/chat.js, docs/chat-shell.md): the ones the person sent as thumbnails over their words,
 * the tiles of the box, a bot's picture paths, and the one lightbox they all open.
 *
 *   gridHtml(sid, it, key)  the markup for a message's pictures (placeholders: the bytes are asked for as they scroll into view)
 *   pendingHtml(p)          the same for a message just sent from here, before the record has it
 *   tileHtml(f, i)          a picture waiting in the box (a square tile with its remove button)
 *   hydrate(root)           after any redraw: fill the placeholders (from what was already read, else ask: two at a time)
 *   open(el)                the lightbox over every picture of the open conversation, starting at `el`
 *
 * It holds no fact about the conversation: chat.js hands it what it needs (init). A picture of the person's comes from
 * `chat_image(sid, ref, n)`, a bot's from `chat_file_preview(path)`; neither ever travels in the turn list.
 * Esc and the arrow keys are taken at the window while the lightbox is open, so the terminal under the view never sees them.
 */
(function (root) {
  'use strict';
  if (!root || typeof document === 'undefined') return;
  let ctx = null;                            // { api, T, esc, remoteOf, sid, infoOf, reveal, files, pending, win }
  const T = (en, cn) => ctx.T(en, cn);
  const icon = (n, cls) => (root.SFIcons ? root.SFIcons.html(n, cls ? { cls } : undefined) : '');
  const imgIcon = () => (root.SFIcons ? root.SFIcons.html('image') : '');        // literal calls: tests_icons.py reads the names off them
  const IS_WIN = /Win/.test((root.navigator && root.navigator.platform) || '');
  const MAX_CACHE = 40, ERR_MS = 15000, PARALLEL = 2;

  // ── reading one picture, once ───────────────────────────────────────────
  const cache = new Map();                  // key → { res, at }
  const inflight = new Map();
  function keyOf(d) { return d.data ? '' : d.ref !== undefined ? `r|${d.sid}|${d.ref}|${d.n}` : `p|${d.path}`; }
  function cached(d) {                       // what was read before (a failure only for a while), kept as the newest
    const key = keyOf(d), hit = key && cache.get(key);
    if (!hit || (!hit.res.ok && Date.now() - hit.at >= ERR_MS)) return null;
    cache.delete(key); cache.set(key, hit);
    return hit.res;
  }
  function fetchPic(d) {
    if (d.data) return Promise.resolve({ ok: true, data: d.data, path: d.path || '' });
    const key = keyOf(d);
    const hit = cached(d);
    if (hit) return Promise.resolve(hit);
    if (inflight.has(key)) return inflight.get(key);
    const job = (async () => {
      let res = { ok: false, code: 'error' };
      try {
        if (d.ref !== undefined) {
          const r = JSON.parse(await ctx.api().chat_image(d.sid, d.ref, d.n));
          res = r && r.success ? { ok: true, data: r.data, path: r.path || '' } : { ok: false, code: (r && r.code) || 'error' };
        } else if (d.path) {
          const info = await ctx.infoOf(d.path);
          res = info && info.kind === 'image' && info.data ? { ok: true, data: info.data, path: d.path } : { ok: false, code: 'missing' };
        }
      } catch (_) { /* no backend: the chip says so */ }
      cache.delete(key);
      cache.set(key, { res, at: Date.now() });
      while (cache.size > MAX_CACHE) cache.delete(cache.keys().next().value);
      inflight.delete(key);
      return res;
    })();
    inflight.set(key, job);
    return job;
  }

  // ── what an element stands for ──────────────────────────────────────────
  function descOf(el) {
    const d = el.dataset;
    if (d.pend) { const [uid, i] = d.pend.split(':'); const f = ctx.pending(uid, +i); return f ? fileDesc(f, `pend|${uid}|${i}`) : null; }
    if (d.tile !== undefined) { const f = (ctx.files() || [])[+d.tile]; return f ? fileDesc(f, `tile|${d.tile}`) : null; }
    if (d.ref) return { sid: d.sid, ref: d.ref, n: +d.n, path: d.path || '' };
    return d.path ? { path: d.path } : null;
  }
  const fileDesc = (f, k) => (f.dataUrl ? { data: f.dataUrl, path: f.path, k } : { path: f.path, k });

  // ── markup ──────────────────────────────────────────────────────────────
  const chip = (text, why) => `<span class="cm-pic-chip" title="${ctx.esc(why || '')}">${imgIcon()}<span>${ctx.esc(text)}</span></span>`;
  const label = (n, of) => T(`Picture ${n} of ${of}, click to see it full size`, `第 ${n} 張圖（共 ${of} 張），點一下看大圖`);
  const grid = n => (n < 2 ? 'is-one' : n === 2 || n === 4 ? 'is-grid c2' : 'is-grid');       // one picture alone; several: 120px squares
  function gridHtml(sid, it) {
    const list = it.images || [];
    if (!list.length) return '';
    const far = ctx.remoteOf(sid);
    const cells = list.map((im, i) => {
      if (far) return chip(T('Picture on another computer', '圖片在另一台電腦'), far);
      const at = im.path || it.ref ? '' : ' data-lost="1"';
      return `<button type="button" class="cm-pic is-wait" data-sid="${ctx.esc(sid)}" data-ref="${ctx.esc(it.ref || '')}" data-n="${im.n}" ` +
        `data-path="${ctx.esc(im.path || '')}" aria-label="${ctx.esc(label(i + 1, list.length))}"${at}><span class="cm-pic-sk"></span></button>`;
    }).join('');
    return `<div class="cm-pics ${grid(list.length)}">${cells}</div>`;
  }
  function pendingHtml(p) {
    const files = (p.files || []).map((f, i) => [f, i]).filter(([f]) => f.dataUrl || IMG_RE.test(f.path));
    if (!files.length) return '';
    return `<div class="cm-pics ${grid(files.length)}">` + files.map(([, i], k) =>
      `<button type="button" class="cm-pic is-wait" data-pend="${ctx.esc(p.uid)}:${i}" aria-label="${ctx.esc(label(k + 1, files.length))}"><span class="cm-pic-sk"></span></button>`).join('') + '</div>';
  }
  const IMG_RE = /\.(png|jpe?g|gif|webp|bmp)$/i;
  const isPic = f => !!(f && (f.dataUrl || IMG_RE.test(f.path)));
  function tileHtml(f, i) {
    const name = String(f.path || '').split(/[\\/]/).pop();
    return `<span class="cm-tile" title="${ctx.esc(name)}"><button type="button" class="cm-tile-open" data-tile="${i}" aria-label="${ctx.esc(T('See it full size: ', '看大圖：') + name)}">` +
      `<span class="cm-pic-sk"></span></button><button type="button" class="cm-tile-x" data-act="unattach" data-i="${i}" aria-label="${ctx.esc(T('Remove ', '移除 ') + name)}" title="${ctx.esc(T('Remove', '移除'))}">${icon('close')}</button></span>`;
  }

  // ── filling the placeholders ────────────────────────────────────────────
  // A picture keeps its waiting box until it has decoded; its size is kept with the result, so a redraw gives the box
  // its real size at once. Whatever changes the height tells the view (ctx.settled), which stays at the bottom if it was.
  function show(el, res) {
    if (!el.isConnected) return;
    if (res.ok) {
      const img = document.createElement('img');
      const ready = () => {
        if (!el.isConnected) return;
        res.w = img.naturalWidth; res.h = img.naturalHeight;
        el.classList.remove('is-wait'); el.classList.add('is-ready');
        el.querySelectorAll('.cm-pic-sk').forEach(x => x.remove());
        ctx.settled();
      };
      img.alt = ''; img.draggable = false;
      if (res.w && res.h) { img.setAttribute('width', res.w); img.setAttribute('height', res.h); }
      img.addEventListener('load', ready, { once: true });
      img.addEventListener('error', () => show(el, { ok: false, code: 'error' }), { once: true });
      img.src = res.data;
      el.append(img);
      if (res.w && res.h) ready();
      return;
    }
    el.classList.remove('is-wait');
    el.classList.add('is-lost');
    el.replaceChildren();
    if (el.classList.contains('cm-pic')) {
      el.insertAdjacentHTML('beforeend', chip(T('Picture (cannot be read)', '圖片（讀不到）'),
        res.code === 'too_large' ? T('Too big to show here', '太大了，這裡不顯示') : T('It was moved or deleted, and the record does not keep it', '檔案被移走或刪除了，對話記錄裡也沒有')));
      el.disabled = true;
    } else {
      el.insertAdjacentHTML('beforeend', imgIcon());
    }
  }
  const queue = [], observers = new Map();        // the box and the list each have their own observer
  let running = 0;
  function pump() {
    while (running < PARALLEL && queue.length) {
      const el = queue.shift();
      const d = el.isConnected && el.classList.contains('is-wait') ? descOf(el) : null;
      if (!d) { if (el.isConnected && el.classList.contains('is-wait')) show(el, { ok: false, code: 'missing' }); continue; }
      running++;
      fetchPic(d).then(res => show(el, res)).finally(() => { running--; pump(); });
    }
  }
  function want(el) { if (!queue.includes(el)) queue.push(el); pump(); }
  function hydrate(rootEl) {
    if (!ctx || !rootEl) return;
    const old = observers.get(rootEl);
    if (old) old.disconnect();
    observers.delete(rootEl);
    const waiting = [];
    rootEl.querySelectorAll('.cm-pic.is-wait, .cm-tile-open:not(.is-ready):not(.is-lost)').forEach(el => {
      el.classList.add('is-wait');
      if (el.querySelector('img')) return;                  // on its way: waiting for its decode
      const d = descOf(el);
      const hit = d && (d.data ? { ok: true, data: d.data, path: d.path } : cached(d));
      if (hit) show(el, hit);                // read before: no flicker on a redraw
      else waiting.push(el);
    });
    if (!waiting.length) return;
    const scroller = rootEl.closest('#chat-scroll');
    if (!root.IntersectionObserver || !scroller || rootEl.id === 'chat-attach') { waiting.forEach(want); return; }
    const io = new root.IntersectionObserver(entries => entries.forEach(e => { if (e.isIntersecting) { io.unobserve(e.target); want(e.target); } }),
                                             { root: scroller, rootMargin: '600px 0px' });
    observers.set(rootEl, io);
    waiting.forEach(el => io.observe(el));
  }

  // ── the lightbox ────────────────────────────────────────────────────────
  let box = null;
  function setSet(from) {
    const scope = from.closest('#chat-attach') ? document.getElementById('chat-attach') : document.getElementById('chat-list');
    const els = [...scope.querySelectorAll('.cm-pic:not(.is-lost):not([data-lost]), .cm-thumb, .cm-tile-open')];
    const me = from.closest('.cm-pic, .cm-thumb, .cm-tile-open') || from;
    return els.includes(me) ? { els, at: els.indexOf(me) } : { els: [me], at: 0 };       // not on the page (yet): it alone
  }
  function open(from) {
    if (!ctx || !from) return;
    close();
    const set = setSet(from);
    const prevFocus = document.activeElement;
    let at = set.at, serial = 0;
    const ov = document.createElement('div');
    ov.className = 'cm-lightbox';
    ov.setAttribute('role', 'dialog');
    ov.setAttribute('aria-modal', 'true');
    ov.setAttribute('aria-label', T('Picture', '圖片'));
    const reveal = IS_WIN ? T('Show in Explorer', '在檔案總管中顯示') : T('Show in Finder', '在 Finder 中顯示');
    ov.innerHTML =
      `<button type="button" class="cm-lb-close" aria-label="${ctx.esc(T('Close', '關閉'))}" title="${ctx.esc(T('Close (Esc)', '關閉（Esc）'))}">${icon('close')}</button>` +
      `<button type="button" class="cm-lb-nav cm-lb-prev" aria-label="${ctx.esc(T('Previous picture', '上一張'))}">${icon('chev-left')}</button>` +
      '<div class="cm-lb-stage"><span class="cm-pic-sk"></span><img alt="" hidden><span class="cm-lb-lost" hidden></span></div>' +
      `<button type="button" class="cm-lb-nav cm-lb-next" aria-label="${ctx.esc(T('Next picture', '下一張'))}">${icon('chev-right')}</button>` +
      `<div class="cm-lb-bar"><span class="cm-lb-count"></span><button type="button" class="cm-lb-reveal" hidden>${icon('folder')}<span>${ctx.esc(reveal)}</span></button><span class="cm-lb-gone" hidden>${ctx.esc(T('That file is not there any more', '那個檔案已經不在了'))}</span></div>`;
    const q = s => ov.querySelector(s);
    const img = q('.cm-lb-stage img'), sk = q('.cm-lb-stage .cm-pic-sk'), lost = q('.cm-lb-lost');
    const many = set.els.length > 1;
    q('.cm-lb-prev').hidden = q('.cm-lb-next').hidden = !many;
    q('.cm-lb-count').hidden = !many;
    let shownPath = '', shownRes = null;
    function go(i) {
      if (i < 0 || i >= set.els.length) return;
      at = i;
      const my = ++serial;
      img.hidden = lost.hidden = true; sk.hidden = false;
      q('.cm-lb-reveal').hidden = q('.cm-lb-gone').hidden = true;
      q('.cm-lb-prev').disabled = at === 0;
      q('.cm-lb-next').disabled = at === set.els.length - 1;
      q('.cm-lb-count').textContent = `${at + 1} / ${set.els.length}`;
      const d = descOf(set.els[at]);
      (d ? fetchPic(d) : Promise.resolve({ ok: false })).then(res => {
        if (my !== serial || !ov.isConnected) return;
        sk.hidden = true;
        if (res.ok) { img.src = res.data; img.hidden = false; shownRes = res; shownPath = res.path || ''; q('.cm-lb-reveal').hidden = !shownPath; }
        else { lost.textContent = T('Picture (cannot be read)', '圖片（讀不到）'); lost.hidden = false; }
      });
    }
    const onKey = ev => {
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopImmediatePropagation(); shut(); return; }
      if (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') {
        ev.preventDefault(); ev.stopImmediatePropagation();
        go(at + (ev.key === 'ArrowLeft' ? -1 : 1));
      }
    };
    ov.addEventListener('click', ev => {
      const t = ev.target;
      if (t.closest('.cm-lb-close') || t === ov || t.classList.contains('cm-lb-stage')) return shut();
      if (t.closest('.cm-lb-prev')) return go(at - 1);
      if (t.closest('.cm-lb-next')) return go(at + 1);
      if (t.closest('.cm-lb-reveal') && shownPath) {
        const asked = shownRes;
        Promise.resolve(ctx.reveal(shownPath)).then(ok => {
          if (ok !== false) return;                           // it is gone since it was read: no button, and not again for this picture
          if (asked) asked.path = '';
          if (shownRes === asked) { shownPath = ''; q('.cm-lb-reveal').hidden = true; q('.cm-lb-gone').hidden = false; }
        });
      }
    });
    function shut() { ov.remove(); root.removeEventListener('keydown', onKey, true); if (box && box.ov === ov) box = null; try { if (prevFocus && prevFocus.isConnected) prevFocus.focus({ preventScroll: true }); } catch (_) { /* gone */ } }
    root.addEventListener('keydown', onKey, true);       // the window, before termkeys.js's document listener: Esc is "interrupt" to the CLI
    document.body.appendChild(ov);
    box = { ov, close: shut };
    q('.cm-lb-close').focus({ preventScroll: true });
    go(at);
  }
  function close() { if (box) box.close(); }

  root.SFChatImages = {
    init: c => { ctx = c; }, gridHtml, pendingHtml, tileHtml, isPic, hydrate, open, close, isOpen: () => !!box,
  };
})(typeof window !== 'undefined' ? window : null);
