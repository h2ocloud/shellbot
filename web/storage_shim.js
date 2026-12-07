(function (root) {
  try { if (root.localStorage) return; } catch (e) { }
  const items = new Map();
  const store = {
    getItem: (k) => (items.has(String(k)) ? items.get(String(k)) : null),
    setItem: (k, v) => { items.set(String(k), String(v)); },
    removeItem: (k) => { items.delete(String(k)); },
    clear: () => { items.clear(); },
    key: (i) => { const keys = Array.from(items.keys()); return i >= 0 && i < keys.length ? keys[i] : null; },
    get length() { return items.size; },
  };
  try {
    Object.defineProperty(root, 'localStorage', { value: store, configurable: true, writable: true });
  } catch (e) {
    root.localStorage = store;
  }
})(typeof window !== 'undefined' ? window : globalThis);
