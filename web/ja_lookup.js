// Look up a whole English UI string and interpolate its translated template.
(function (root) {
  const table = root.SF_JA || {};
  const cache = new Map();
  // The most specific pattern first (the most fixed text): "waiting {} min" before "{} min", whatever the order of
  // the table, or "waiting 5 min" would read as "{}"="waiting 5".
  const patterns = Object.keys(table).filter(key => key.includes('{}') && !key.includes('||')).map(key => {
    const parts = key.split('{}').map(part => part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    return { key, fixed: key.replace(/\{\}/g, '').length, pattern: new RegExp('^' + parts.join('(.+?)') + '$') };
  }).sort((a, b) => b.fixed - a.fixed);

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
    if (lang.startsWith('ja')) {
      if (en && zh) {
        const key = en + '||' + zh;
        if (Object.prototype.hasOwnProperty.call(table, key)) return table[key];
      }
      return lookup(en);
    }
    return lang.startsWith('zh') ? zh : en;
  }

  function pairPick(value, current) {
    if (value == null) return '';
    const lang = language(current);
    if (typeof value === 'string') return lang.startsWith('ja') ? lookup(value) : value;
    if (lang.startsWith('ja')) return pair(value.en, value.zh, lang);
    return lang.startsWith('zh') ? value.zh || value.en || '' : value.en || value.zh || '';
  }

  // Pass a named desktop catalog entry to the page's usual bilingual selector.
  const source = key => [root.SF_I18N.en[key], root.SF_I18N['zh-TW'][key]];
  root.SFJa = { lookup, pair, pairPick, source, fill, table };
})(window);
