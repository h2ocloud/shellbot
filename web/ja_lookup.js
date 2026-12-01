// Look up a whole English UI string and interpolate its translated template.
(function (root) {
  const table = root.SF_JA || {};
  const cache = new Map();
  const patterns = Object.keys(table).filter(key => key.includes('{}')).map(key => {
    const parts = key.split('{}').map(part => part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    return { key, pattern: new RegExp('^' + parts.join('(.+?)') + '$') };
  });

  function fill(template, values) {
    let next = 0;
    return template.replace(/\{(\d+)?\}/g, (_, index) => {
      const value = values[index == null ? next++ : Number(index)];
      return value == null ? '' : String(value);
    });
  }

  function translate(source, values) {
    if (Object.prototype.hasOwnProperty.call(table, source)) {
      return Array.isArray(values) ? fill(table[source], values) : table[source];
    }
    if (Array.isArray(values)) {
      const explicit = patterns.find(({ key }) => fill(key, values) === source);
      if (explicit) return fill(table[explicit.key], values);
    }
    for (const { key, pattern } of patterns) {
      const match = pattern.exec(source);
      if (match) return fill(table[key], match.slice(1));
    }
    return source;
  }

  function lookup(text, values) {
    const source = String(text == null ? '' : text);
    const cacheKey = JSON.stringify([source, values]);
    if (!cache.has(cacheKey)) cache.set(cacheKey, translate(source, values));
    return cache.get(cacheKey);
  }

  function language(current) {
    if (current == null) current = root.__sfLang ? root.__sfLang() : root.navigator?.language;
    return String(current || '').toLowerCase();
  }

  function pair(en, zh, current) {
    const lang = language(current);
    if (lang.startsWith('ja')) return lookup(en);
    return lang.startsWith('zh') ? zh : en;
  }

  function pairPick(value, current) {
    if (value == null) return '';
    if (typeof value === 'string') return pair(value, value, current);
    const lang = language(current);
    if (lang.startsWith('ja')) return lookup(value.en || '');
    return lang.startsWith('zh') ? value.zh || value.en || '' : value.en || value.zh || '';
  }

  root.SFJa = { lookup, pair, pairPick, table };
})(window);
