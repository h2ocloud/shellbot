// Japanese UI strings. Keys are the English source text, including {} slots.
// The extracted settings table is filled as English fallbacks so a new English
// label never leaks Traditional Chinese into the Japanese surface.
(function (root) {
  window.SF_JA = {
    "Language": "言語",
    "English": "English",
    "繁體中文": "繁體中文",
    "日本語": "日本語",
    "Settings": "設定",
    "General": "一般",
    "Save": "保存",
    "Close": "閉じる",
    "Cancel": "キャンセル",
    "Add": "追加",
    "Delete": "削除",
    "Update": "更新",
    "Loading…": "読み込み中…",
    "Working…": "処理中…",
    "All": "すべて",
    "Task board": "タスクボード",
    "Schedules": "スケジュール",
    "Office": "オフィス",
    "Bots": "ボット",
    "Primary bot": "メインボット",
    "Waiting for you": "あなたの判断待ち",
    "Sent {} answers": "{} 件の回答を送信しました",
    "From {} to {}": "{1} から {0} まで",
    "No groups yet. Name one, select roles, and click “Add / update”.": "グループはまだありません。名前を付け、役割を選んで「追加／更新」を押してください。",
    "Could not read groups: ": "グループを読み込めませんでした：",
    "No roles in the roster yet": "名簿に役割がまだありません",
    "Voice transcription (STT)": "音声文字起こし（STT）",
    "Check": "確認",
    "Install local STT": "ローカルSTTをインストール",
    "Skill": "スキル",
    "Copy for AI": "AI用にコピー",
    "View content": "内容を表示",
    "Refresh": "再読み込み",
    "New session": "新しいセッション",
    "Run": "実行",
    "Terminal font": "ターミナルのフォント",
    "Interface size": "インターフェースの大きさ",
    "Update notify (no auto-pull)": "更新通知（自動取得なし）",
    "What's new": "更新内容",
    "Got it": "了解",
    "No tasks": "タスクはありません",
    "Reply": "返信",
    "Mark done": "完了にする",
    "Comment": "コメント",
    "Open": "開く",
    "Ask": "依頼する",
    "Connect": "接続",
    "Not connected yet": "まだ接続されていません",
    "It did not connect": "接続できませんでした",
    "In use": "使用中",
    "What you should see": "表示される内容",
    "Good to know": "知っておくこと",
    "Choose file": "ファイルを選択",
    "Send": "送信",
    "Search": "検索",
    "Next": "次へ",
    "Back": "戻る",
    "Skip": "スキップ",
    "Done": "完了"
  };
  const overrides = window.SF_JA;
  const table = Object.assign({}, overrides);
  const extracted = root.SF_I18N && root.SF_I18N.en;
  if (extracted) Object.keys(extracted).forEach(key => {
    const value = String(extracted[key] == null ? '' : extracted[key]);
    if (value && !Object.prototype.hasOwnProperty.call(table, value)) table[value] = value;
  });

  const cache = new Map();
  const patterns = Object.keys(table).filter(key => key.includes('{}')).map(key => ({
    key,
    re: new RegExp('^' + key.split('{}').map(part => part.replace(/[.*+?^${}()|[\\]\\]/g, '\\$&')).join('(.+?)') + '$')
  }));
  function fill(value, captures) {
    let i = 0;
    return String(value).replace(/\{(\d+)?\}/g, (_, index) => {
      const at = index == null ? i++ : Number(index);
      return String(captures[at] == null ? '' : captures[at]);
    });
  }
  function lookup(text, values) {
    const source = String(text == null ? '' : text);
    const cacheKey = source + '\u0000' + JSON.stringify(values == null ? null : values);
    if (cache.has(cacheKey)) return cache.get(cacheKey);
    let result = table[source];
    if (result != null && Array.isArray(values)) result = fill(result, values);
    if (result == null && Array.isArray(values)) {
      const key = Object.keys(table).find(k => k.includes('{}') && fill(k, values) === source);
      if (key) result = fill(table[key], values);
    }
    if (result == null) {
      for (const item of patterns) {
        const match = item.re.exec(source);
        if (match) { result = fill(table[item.key], match.slice(1)); break; }
      }
    }
    result = result == null ? source : String(result);
    cache.set(cacheKey, result);
    return result;
  }
  function currentLanguage() {
    try { return root.__sfLang ? root.__sfLang() : (root.navigator && root.navigator.language) || ''; }
    catch (_) { return ''; }
  }
  function pair(en, zh, current) {
    const language = String(current == null ? currentLanguage() : current).toLowerCase();
    return language.startsWith('zh') ? zh : language.startsWith('ja') ? lookup(en) : en;
  }
  function pairPick(value, current) {
    if (value == null) return '';
    if (typeof value === 'string') return pair(value, value, current);
    const language = String(current == null ? currentLanguage() : current).toLowerCase();
    if (language.startsWith('zh')) return value.zh || value.en || '';
    return lookup(value.en || value.zh || '');
  }
  root.SF_JA = table;
  root.SFJa = { lookup, pair, pairPick, table };
})(window);
