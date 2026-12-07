(function (root) {
  'use strict';
  const doc = root.document;
  if (!doc) return;

  let cur = null;

  function isOpen() { return !!cur; }

  function close(why) {
    const c = cur;
    if (!c) return;
    cur = null;
    c.off();
    if (c.el.parentNode) c.el.parentNode.removeChild(c.el);
    const back = c.prev;
    if (why !== 'outside' && back && back.isConnected && typeof back.focus === 'function') {
      try { back.focus({ preventScroll: true }); } catch (_) { }
    }
    if (c.onClose) { try { c.onClose(why || 'other'); } catch (_) { /* a caller's bug must not leave the menu up */ } }
  }

  function open(x, y, items, opts) {
    close('other');
    items = (items || []).filter(it => it && it.label);
    if (!items.length) return null;
    const el = doc.createElement('div');
    el.className = 'sf-menu';
    el.setAttribute('role', 'menu');
    const buttons = items.map(it => {
      const b = doc.createElement('button');
      b.type = 'button';
      b.className = 'sf-menu-item';
      b.setAttribute('role', 'menuitem');
      const label = doc.createElement('span');
      label.textContent = it.label;
      b.appendChild(label);
      if (it.hint) {
        const h = doc.createElement('span');
        h.className = 'sf-menu-hint';
        h.textContent = it.hint;
        b.appendChild(h);
      }
      b.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        close('select');
        if (it.onSelect) { try { it.onSelect(); } catch (_) { } }
      });
      el.appendChild(b);
      return b;
    });
    doc.body.appendChild(el);

    // appears, and its release must not land on an item), kept inside the window
    const vw = root.innerWidth || doc.documentElement.clientWidth;
    const vh = root.innerHeight || doc.documentElement.clientHeight;
    const w = el.offsetWidth, h = el.offsetHeight;
    let left = x + 2, top = y + 2;
    if (left + w > vw - 4) left = x - w - 2;
    if (top + h > vh - 4) top = y - h - 2;
    el.style.left = Math.max(4, left) + 'px';
    el.style.top = Math.max(4, top) + 'px';

    const onDown = (e) => { if (!el.contains(e.target)) close('outside'); };
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();           // never on to the CLI under it
        close('escape');
      } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        e.stopPropagation();
        const i = buttons.indexOf(doc.activeElement);
        const n = buttons.length;
        const down = e.key === 'ArrowDown';
        buttons[i < 0 ? (down ? 0 : n - 1) : (i + (down ? 1 : n - 1)) % n].focus();
      } else if (e.key === 'Tab') {
        e.preventDefault();
        close('escape');
      }
    };
    const onOther = () => close('other');
    doc.addEventListener('mousedown', onDown, true);
    doc.addEventListener('keydown', onKey, true);
    doc.addEventListener('wheel', onOther, { capture: true, passive: true });
    root.addEventListener('blur', onOther);
    root.addEventListener('resize', onOther);
    cur = {
      el, onClose: opts && opts.onClose, prev: doc.activeElement,
      off() {
        doc.removeEventListener('mousedown', onDown, true);
        doc.removeEventListener('keydown', onKey, true);
        doc.removeEventListener('wheel', onOther, { capture: true });
        root.removeEventListener('blur', onOther);
        root.removeEventListener('resize', onOther);
      },
    };
    try { buttons[0].focus({ preventScroll: true }); } catch (_) { }
    return { close };
  }

  root.SFMenu = { open, close, isOpen };
})(typeof window !== 'undefined' ? window : globalThis);
