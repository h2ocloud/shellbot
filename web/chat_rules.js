(function (root) {
  'use strict';

  const isZh = lang => /^zh/i.test(String(lang || ''));
  const CHAT_PROVIDERS = ['claude', 'codex', 'opencode', 'grok', 'cursor', 'pi'];
  const PROVIDER_NAME = { claude: 'Claude', codex: 'Codex', opencode: 'OpenCode', grok: 'Grok', pi: 'Pi',
                          cursor: 'Cursor', agy: 'Antigravity' };

  const KEY_HINT = /\s*\((?:esc|tab|shift\+tab|enter|[a-z])\)\s*$/i;
  const OPTION_RULES = [
    [/^Yes$/, 'Allow', '允許', 'yes'],
    [/^No$/, "Don't allow", '不允許', 'no'],
    [/^No, and tell Claude what to do differently$/, "Don't allow, and tell it what to do instead", '不允許，告訴它要怎麼改', 'no'],
    [/^Yes, allow all edits during this session$/, 'Allow, and allow every edit this session', '允許，這次工作階段的修改都不再問', 'yes'],
    [/^Yes, and switch to accept edits \(auto-approve file edits and common file commands\) for this session$/,
      'Allow, and allow edits and common file commands this session', '允許，這次工作階段的修改和常用檔案指令都不再問', 'yes'],
    [/^Yes, and don't ask again for (.+) commands in (.+)$/, "Allow, and don't ask again for $1 commands in $2", '允許，之後在 $2 執行 $1 指令都不再問', 'yes'],
    [/^Yes, and don't ask again for (.+) commands on (.+)$/, "Allow, and don't ask again for $1 commands on $2", '允許，之後在 $2 執行 $1 指令都不再問', 'yes'],
    [/^Yes, and always allow access to (.+) from this project$/, 'Allow, and let this project always reach $1', '允許，而且這個專案以後都能存取 $1', 'yes'],
    [/^Yes, allow reading from (.+) from this project$/, 'Allow, and let this project always read $1', '允許，而且這個專案以後都能讀取 $1', 'yes'],
    [/^Yes, and always allow access to (.+) for this session$/, 'Allow, and let it reach $1 this session', '允許，這次工作階段都能存取 $1', 'yes'],
    [/^Yes, and switch to auto mode(?: · .*)?$/, 'Allow, and switch to auto mode (it decides these itself from now on)', '允許，並切到自動模式（之後這類詢問由它自己判斷）', 'yes'],
    [/^Yes, proceed$/, 'Allow', '允許', 'yes'],
    [/^Yes, just this once$/, 'Allow this once', '只允許這一次', 'yes'],
    [/^Yes, and don't ask again for this command in this session$/, "Allow, and don't ask again for this command this session", '允許，這次工作階段這個指令不再問', 'yes'],
    [/^Yes, and don't ask again for commands that start with `(.+)`$/, "Allow, and don't ask again for commands starting with $1", '允許，之後 $1 開頭的指令都不再問', 'yes'],
    [/^Yes, and don't ask again for these files$/, "Allow, and don't ask again for these files", '允許，這些檔案之後都不再問', 'yes'],
    [/^Yes, and allow this host for this conversation$/, 'Allow, and allow this site for this conversation', '允許，這次對話都能連這個網站', 'yes'],
    [/^Yes, and allow this host in the future$/, 'Allow, and always allow this site', '允許，以後都能連這個網站', 'yes'],
    [/^No, and block this host in the future$/, "Don't allow, and always block this site", '不允許，以後都擋掉這個網站', 'no'],
    [/^Yes, (?:and allow|grant) these permissions for this session$/, 'Allow, and keep these permissions this session', '允許，這次工作階段都給這些權限', 'yes'],
    [/^No, continue without running it$/, "Don't run it, and let it go on", '不執行，讓它繼續', 'no'],
    [/^No, continue without permissions$/, "Don't grant them, and let it go on", '不給權限，讓它繼續', 'no'],
    [/^No, and tell Codex what to do differently$/, "Don't allow, and tell it what to do instead", '不允許，告訴它要怎麼改', 'no'],
  ];
  const QUESTION_RULES = [
    [/^Do you want to proceed\?$/, 'Let it go ahead?', '要讓它繼續嗎？'],
    [/^Do you want to make this edit to (.+)\?$/, 'Let it edit $1?', '要讓它修改 $1 嗎？'],
    [/^Do you want to create (.+)\?$/, 'Let it create $1?', '要讓它建立 $1 嗎？'],
    [/^Do you want to allow Claude to fetch this content\?$/, 'Let it read this web page?', '要讓它讀取這個網頁嗎？'],
    [/^Would you like to run the following command\?$/, 'Let it run this command?', '要讓它執行這個指令嗎？'],
    [/^Would you like to make the following edits\?$/, 'Let it make these edits?', '要讓它做這些修改嗎？'],
    [/^Would you like to grant these permissions\?$/, 'Give it these permissions?', '要給它這些權限嗎？'],
    [/^Do you want to approve network access to "(.+)"\?$/, 'Let it connect to $1?', '要讓它連到 $1 嗎？'],
  ];
  const fill = (tpl, m) => tpl.replace(/\$(\d)/g, (_, i) => m[+i] || '');

  function mapOption(text, zh) {
    const core = String(text || '').replace(KEY_HINT, '').trim();
    for (const [re, en, cn, tone] of OPTION_RULES) {
      const m = core.match(re);
      if (m) return { label: fill(zh ? cn : en, m), tone };
    }
    return null;
  }
  function mapQuestion(text, zh) {
    const core = String(text || '').trim();
    for (const [re, en, cn] of QUESTION_RULES) {
      const m = core.match(re);
      if (m) return fill(zh ? cn : en, m);
    }
    return '';
  }
  // `n` is always the option's own number, never its position on screen. Which menu, and
  function mapDecision(decision, lang) {
    const zh = isZh(lang);
    const d = decision || {};
    const raw = (d.options || []).map(o => ({ n: o.n, raw: String(o.text == null ? '' : o.text) }));
    const known = raw.map(o => mapOption(o.raw, zh));
    const translated = raw.length > 0 && known.every(Boolean);
    const question = mapQuestion(d.reason, zh);
    return {
      id: d.id || '',
      question: question || String(d.reason || ''),
      questionTranslated: !!question,
      translated,
      options: raw.map((o, i) => ({ n: o.n, raw: o.raw,
                                    label: translated ? known[i].label : o.raw,
                                    tone: translated ? known[i].tone : '' })),
    };
  }

  const TOOL_KIND = {
    Read: 'read', NotebookRead: 'read', read_file: 'read', view_image: 'read',
    Edit: 'edit', MultiEdit: 'edit', Write: 'edit', NotebookEdit: 'edit', apply_patch: 'edit',
    Bash: 'run', BashOutput: 'run', KillShell: 'run', exec_command: 'run', shell: 'run',
    local_shell: 'run', write_stdin: 'run',
    Grep: 'search', Glob: 'search', LS: 'search', tool_search: 'search',
    WebSearch: 'web', WebFetch: 'web', web_search: 'web',
    Task: 'agent', Agent: 'agent',
    TodoWrite: 'plan', update_plan: 'plan', ExitPlanMode: 'plan',
    AskUserQuestion: 'ask', mcp: 'mcp', image_generation_call: 'image',
  };
  const TOOL_KIND_LC = {
    bash: 'run', shell: 'run', run_terminal_cmd: 'run', run_terminal_command: 'run', run_command: 'run', execute: 'run',
    read: 'read', read_file: 'read', view: 'read', cat: 'read',
    write: 'edit', edit: 'edit', multiedit: 'edit', patch: 'edit', edit_file: 'edit', write_file: 'edit',
    str_replace: 'edit', str_replace_editor: 'edit', search_replace: 'edit', create_file: 'edit', delete_file: 'edit',
    grep: 'search', glob: 'search', list: 'search', ls: 'search', list_dir: 'search', list_directory: 'search',
    file_search: 'search', codebase_search: 'search', grep_search: 'search', find: 'search',
    webfetch: 'web', websearch: 'web', fetch: 'web', web_fetch: 'web', fetch_url: 'web',
    task: 'agent', todowrite: 'plan', todoread: 'plan', todo_write: 'plan',
  };
  function toolKind(name) {
    if (!name) return 'other';
    if (TOOL_KIND[name]) return TOOL_KIND[name];
    if (TOOL_KIND_LC[String(name).toLowerCase()]) return TOOL_KIND_LC[String(name).toLowerCase()];
    return /^mcp__/.test(name) ? 'mcp' : 'other';
  }
  const SUMMARY_ORDER = ['read', 'search', 'web', 'edit', 'run', 'agent', 'mcp', 'image', 'ask', 'other', 'plan'];
  const SUMMARY = {
    edit:   [n => `changed ${n} file${n > 1 ? 's' : ''}`, n => `改了 ${n} 個檔案`],
    run:    [n => `ran ${n} command${n > 1 ? 's' : ''}`, n => `跑了 ${n} 個指令`],
    read:   [n => `looked at ${n} file${n > 1 ? 's' : ''}`, n => `查了 ${n} 個檔案`],
    search: [n => `searched ${n} time${n > 1 ? 's' : ''}`, n => `搜尋了 ${n} 次`],
    web:    [n => `checked ${n} web page${n > 1 ? 's' : ''}`, n => `查了 ${n} 個網頁`],
    agent:  [n => `handed off ${n} sub-task${n > 1 ? 's' : ''}`, n => `派出 ${n} 個子任務`],
    mcp:    [n => `used ${n} connected tool${n > 1 ? 's' : ''}`, n => `用了 ${n} 個外部工具`],
    image:  [n => `made ${n} image${n > 1 ? 's' : ''}`, n => `做了 ${n} 張圖`],
    ask:    [() => 'asked you', () => '問了你'],
    other:  [n => `used ${n} tool${n > 1 ? 's' : ''}`, n => `用了 ${n} 個工具`],
    plan:   [() => 'updated its plan', () => '更新了計畫'],
  };
  function toolSummary(calls, lang) {
    const zh = isZh(lang);
    const counts = {};
    const files = { read: new Set(), edit: new Set() };
    for (const c of calls || []) {
      const k = toolKind(c.tool);
      if (files[k] && c.target) {
        if (files[k].has(c.target)) continue;
        files[k].add(c.target);
      }
      counts[k] = (counts[k] || 0) + 1;
    }
    const parts = SUMMARY_ORDER.filter(k => counts[k]).map(k => SUMMARY[k][zh ? 1 : 0](counts[k]));
    const s = parts.join(zh ? '、' : ', ');
    return zh ? s : s.charAt(0).toUpperCase() + s.slice(1);
  }

  const VERB_KIND = { Reading: 'read', Editing: 'edit', Writing: 'edit', Running: 'run', Searching: 'search',
                      Fetching: 'web', Delegating: 'agent', Planning: 'plan', Asking: 'ask', Calling: 'mcp',
                      Generating: 'image' };
  const RUN_KINDS = [
    [/(?:^|[\s;&|(])(?:(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?test|pytest|go\s+test|cargo\s+test|jest|vitest|run_tests|make\s+test)\b|\btests?_\w+\.(?:py|js)\b/i, 'test'],
    [/(?:^|[\s;&|(])(?:(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?build|cargo\s+build|go\s+build|make|xcodebuild|gradle|mvn|tsc)\b/i, 'build'],
    [/(?:^|[\s;&|(])(?:(?:npm|pnpm|yarn|bun)\s+(?:install|add|ci|i)|pip3?\s+install|brew\s+install|uv\s+(?:pip|add|sync))\b/i, 'install'],
    [/(?:^|[\s;&|(])git\s+\w/i, 'git'],
    [/(?:^|[\s;&|(])(?:curl|wget)\b/i, 'net'],
    [/^(?:ls|cat|head|tail|find|grep|rg|wc|tree|sed\s+-n)\b/i, 'look'],
  ];
  const RUN_WORDS = {
    test: ['Running the tests', '正在跑測試'], build: ['Building', '正在建置'],
    install: ['Installing packages', '正在安裝套件'], git: ['Working with git', '正在處理 git'],
    net: ['Fetching from the network', '正在連網路'], look: ['Looking through files', '正在翻檔案'],
  };
  function runWords(cmd, zh, translate = (en, cn) => zh ? cn : en) {
    const c = String(cmd || '').trim();
    for (const [re, kind] of RUN_KINDS) if (re.test(c)) return translate(...RUN_WORDS[kind]);
    return translate('Running a command', '正在執行指令');
  }
  function plainDoing(st, lang) {
    const zh = isZh(lang);
    const v = st || {};
    const copy = (en, cn) => root.SFJa ? root.SFJa.pair(en, cn, lang || 'en') : (zh ? cn : en);
    const t = (en, cn, detail = '') => ({ text: copy(en, cn), detail });
    if (v.state === 'decision') return t('Waiting for you', '等你決定');
    if (v.state === 'stuck') return t('Seems stuck', '好像卡住了');
    if (v.state !== 'working') return { text: '', detail: '' };
    const act = v.activity || {};
    let kind = act.tool ? toolKind(act.tool) : '';
    let target = act.target || '';
    if (!kind && v.action) {
      const [verb, ...rest] = String(v.action).split(' ');
      kind = VERB_KIND[verb] || '';
      target = rest.join(' ');
    }
    switch (kind) {
      case 'read': return t('Reading', '正在看', target);
      case 'edit': return t('Editing', '正在改', target);
      case 'run': return { text: runWords(target, zh, copy), detail: target };
      case 'search': return t('Searching', '正在搜尋', target);
      case 'web': return t('Looking it up online', '正在查網路', target);
      case 'agent': return t('Handing off a sub-task', '正在派子任務', target);
      case 'plan': return t('Updating its plan', '正在整理待辦');
      case 'ask': return t('Asking you something', '正在問你問題');
      case 'mcp': return t('Using a connected tool', '正在用外部工具', target);
      case 'image': return t('Making an image', '正在做圖', target);
      case 'other': return t('Using a tool', '正在用工具', act.tool || '');
      default: return t('Thinking…', '正在想…');
    }
  }

  function launched(cmd) {
    const words = String(cmd || '').split(/&&|;/).pop().trim().split(/\s+/);
    let i = 0;
    for (let env = false; i < words.length; i++) {
      const w = words[i];
      if (/(^|\/)env$/.test(w)) env = true;
      else if (env && /^(-[uCPS]|--unset|--chdir)$/.test(w)) i++;
      else if (!(env && w.startsWith('-')) && !/^\w+=/.test(w)) break;
    }
    return (words[i] || '').split(/[\\/]/).pop().replace(/\.(cmd|exe|ps1)$/i, '').toLowerCase();
  }
  function guessProvider(cmd) {
    const base = launched(cmd);
    if (/claude/.test(base)) return 'claude';
    if (/codex/.test(base)) return 'codex';
    if (base === 'cursor-agent') return 'cursor';
    return base;
  }
  const SHELLS = new Set(['bash', 'zsh', 'sh', 'fish', 'powershell', 'pwsh', 'cmd', 'nu']);
  function commandNamed(label, cmd) {
    const l = String(label || '').trim().toLowerCase();
    if (!l) return true;
    const first = launched(cmd);
    return l === first || l === guessProvider(cmd) || (SHELLS.has(l) && SHELLS.has(first));
  }
  function plainName(cmd, zh) {
    const prov = guessProvider(cmd);
    if (PROVIDER_NAME[prov]) return zh ? `${PROVIDER_NAME[prov]} 對話` : `${PROVIDER_NAME[prov]} chat`;
    return zh ? '終端機' : 'Terminal';
  }

  const COMPACT_PREFIX = 'This session is being continued from a previous conversation';
  const isCompaction = t => !!t && t.kind === 'user_msg' && String(t.text || '').startsWith(COMPACT_PREFIX);
  const TG_TOKEN = /(?:\[\[|<<)\/?TG_REPLY_[0-9a-fA-F]+(?:\]\]|>>)/;
  const CODEX_CONTEXT = /^\s*(?:<environment_context>|<user_instructions>|<permissions instructions>|# AGENTS\.md instructions)/;
  const RED_MARK = /^[\s>❯›⏺•*-]*\[\[\s*SF\s*:\s*RED\s*(?::[^\]]*)?\]\]\s*$/i;
  // own. The tags are never shown, and the CLI keeps the text as it got it. (agent_link.unwrap_paste
  const PASTE_TAG = /<pasted_content(?:\s[^>]*)?>\n?|\n?<\/pasted_content(?:\s[^>]*)?>/g;
  const PASTE_OPEN = /<pasted_content(?:\s[^>]*)?>/g;
  const PASTE_BLOCK = /<pasted_content(?:\s[^>]*)?>\n?([\s\S]*?)\n?<\/pasted_content(?:\s[^>]*)?>/g;
  const PASTE_WHOLE = /^\s*<pasted_content(?:\s[^>]*)?>\n?([\s\S]*?)\n?<\/pasted_content(?:\s[^>]*)?>\s*$/;
  function pasteParts(t) {
    const opens = (t.match(PASTE_OPEN) || []).length;
    const whole = opens === 1 && t.match(PASTE_WHOLE);
    if (!opens || whole) return { inner: whole ? whole[1] : t, parts: null };
    const parts = [];
    let at = 0;
    for (const m of t.matchAll(PASTE_BLOCK)) {
      if (t.slice(at, m.index).trim()) parts.push({ text: t.slice(at, m.index).trim() });
      parts.push({ paste: m[1] });
      at = m.index + m[0].length;
    }
    if (t.slice(at).trim()) parts.push({ text: t.slice(at).trim() });
    return { inner: t.replace(PASTE_TAG, ''), parts: parts.some(x => x.paste !== undefined) ? parts : null };
  }

  // never closes. (agent_link.header_parts is the same rule.)
  function a2aHeader(t) {
    const open = t.match(/^\s*\[\[A2A(?:[:：]|\s*[（(](?:未轉達|not passed on)[)）]\s*[:：])/);
    if (!open) return null;
    let depth = 1, i = open[0].length;
    while (i < t.length && depth) {
      if (t.startsWith('[[', i)) { depth++; i += 2; } else if (t.startsWith(']]', i)) { depth--; i += 2; } else i++;
    }
    if (depth) return null;
    const rest = t.slice(i).replace(/^\s+/, '');
    return { inner: t.slice(open[0].length, i - 2), length: t.length - rest.length, blocked: /未轉達|not passed on/.test(open[0]) };
  }

  const pastedLabel = (n, zh) => (zh ? `貼上的內容 · ${n} 行` : `Pasted · ${n} ${n === 1 ? 'line' : 'lines'}`);

  function userView(text) {
    const pasted = pasteParts(String(text || ''));
    let t = pasted.inner;
    const tags = [];
    const a2a = pasted.parts ? null : a2aHeader(t);
    if (a2a) {
      const who = a2a.inner.match(/「([^」]+)」|"([^"]+)"/) || [];
      const tag = { kind: 'a2a', who: who[1] || who[2] || '' };
      if (a2a.blocked) tag.blocked = true;
      tags.push(tag);
      t = t.slice(a2a.length);
    }
    t = t.replace(/^\s*<timestamp>[^<]*<\/timestamp>\s*/i, '');
    const q = t.match(/^\s*<user_query>([\s\S]*)<\/user_query>\s*$/i);
    if (q) t = q[1];
    if (TG_TOKEN.test(t)) {
      t = t.split(/\n{2,}/).filter(p => !TG_TOKEN.test(p)).join('\n\n');
      tags.push({ kind: 'telegram' });
    }
    return pasted.parts ? { text: t.trim(), tags, parts: pasted.parts } : { text: t.trim(), tags };
  }
  function botView(text, foldRed, drawn) {
    let lines = String(text || '').replace(/(?:\[\[|<<)\/?TG_REPLY_[0-9a-fA-F]+(?:\]\]|>>)/g, '').split('\n');
    const red = lines.findIndex(l => RED_MARK.test(l));
    if (red >= 0) lines = foldRed ? lines.slice(0, red) : lines.filter((_, i) => i !== red);
    return lines.join('\n')
      .replace(/\[\[\s*SF\s*:\s*(?:GREEN|WORKING|MEMORY\s*:\s*SAVED)\s*\]\]/gi, '')
      .replace(/\[\[\s*SF\s*:\s*YELLOW\s*:\s*([^\]]*)\]\]/gi, (_, why) => (drawn ? '⏳\u2060 ' : '⏳ ') + why.trim())
      .trim();
  }

  const MEMORY_MARK = '[[ShellBot: memory autosave]]';
  const NOISE_LINE = ['---', '[[SF:', '<', '[Image'];
  const NOTICE = /^\[\[ShellBot[:：].*\]\]$/;
  const READ_MAX = 20000;      // characters read: a line of at most `limit` never depends on more, and a paste can be megabytes
  function preview(text, limit, opts) {
    const o = opts || {};
    const zh = isZh(o.lang);
    if (!(limit > 0)) return '';
    text = String(text || '');
    if (text.length > READ_MAX) text = Array.from(text).slice(0, READ_MAX).join('');
    let who = null, blocked = false, words;
    if (o.agent) {
      words = botView(text, false);
    } else {
      const u = userView(text);
      if (u.text.startsWith(MEMORY_MARK)) return '';
      const a = u.tags.find(x => x.kind === 'a2a');
      if (a) { who = a.who || ''; blocked = !!a.blocked; }
      words = u.parts ? u.parts.map(x => (x.paste !== undefined ? pastedLabel(x.paste.split('\n').length, zh) : x.text)).join('\n') : u.text;
      const lines = words.replace(/<system-reminder>[\s\S]*?<\/system-reminder>/g, '').split('\n').map(l => l.trim())
        .filter(l => l && !NOISE_LINE.some(n => l.startsWith(n)) && !l.includes('system-reminder'));
      const plain = lines.filter(l => !NOTICE.test(l));
      words = (plain.length ? plain : lines.map(l => l.slice(2, -2))).join('\n');
    }
    let line = words.replace(/\s+/g, ' ').trim();
    if (who !== null) {
      const name = (who || (zh ? '另一個 AI' : 'Another agent')) + (blocked ? (zh ? '（未轉達）' : ' (not passed on)') : '');
      line = line ? name + (zh ? '：' : ': ') + line : name;
    }
    const chars = Array.from(line);
    return chars.length <= limit ? line : chars.slice(0, limit - 1).join('').trimEnd() + '…';
  }

  const pictureList = v => (Array.isArray(v) ? v : []).filter(x => x && Number.isInteger(x.n) && x.n >= 0).map(x => ({ n: x.n, path: String(x.path || '') }));
  const PIC_MARKS = /\[Image #\d+\]|\[Image: source: [^\]\n]+\]/g;
  function stripMarks(text) {
    const raw = String(text || '');
    const bare = raw.replace(PIC_MARKS, '');
    return bare === raw ? raw : bare.trim();
  }
  function sentIn(items, p) {
    const w = p.key || p.text;
    return (items || []).some(it => it.type === 'user' && (sameWords(it.text, w) ||
      (!p.words && (p.files || []).length > 0 && (it.images || []).length > 0 && (it.ts || 0) * 1000 >= (p.at || 0) - 5000)));
  }

  function buildTimeline(turns, opts) {
    const o = opts || {};
    const out = [];
    let lastUser = '';
    let saving = false;
    const list = turns || [];
    const lastBot = (() => { for (let i = list.length - 1; i >= 0; i--) if (list[i].kind === 'assistant_text' && String(list[i].text || '').trim()) return i; return -1; })();
    list.forEach((t, i) => {
      const kind = t && t.kind;
      if (saving && (kind === 'tool_call' || kind === 'assistant_text')) return;
      if (kind === 'user_msg') saving = false;
      if (kind === 'tool_call') {
        const prev = out[out.length - 1];
        const call = { tool: t.tool || '', target: t.target || '', ts: t.ts || 0 };
        if (prev && prev.type === 'tools') prev.calls.push(call);
        else out.push({ type: 'tools', calls: [call], ts: t.ts || 0 });
      } else if (kind === 'user_msg') {
        if (isCompaction(t)) { out.push({ type: 'compact', text: String(t.text || ''), ts: t.ts || 0 }); return; }
        const imgs = pictureList(t.images);
        const pic = String(t.text || '').match(/^\s*\[Image: source: ([^\]\n]+)\]\s*$/);
        if (pic && !imgs.length) {
          const path = pic[1].trim();
          for (let k = out.length - 1; k >= 0 && k >= out.length - 4; k--) {
            const p = out[k];
            if (p.type === 'tools') continue;
            if (p.type !== 'user') break;
            const ims = p.images || [];
            if (ims.some(x => x.path === path)) return;
            const blank = ims.find(x => !x.path);
            if (blank) { blank.path = path; return; }
            break;
          }
          out.push({ type: 'file', path, ts: t.ts || 0 });
          return;
        }
        const u = userView(t.text);
        if (imgs.length) {
          u.text = stripMarks(u.text, true);
          if (u.parts) u.parts = u.parts.map(x => (x.text !== undefined ? { text: stripMarks(x.text, true) } : x)).filter(x => x.paste !== undefined || x.text);
        }
        if (!u.text && !imgs.length) return;
        if (u.text.startsWith(MEMORY_MARK)) { saving = true; out.push({ type: 'memory', ts: t.ts || 0 }); return; }
        lastUser = u.text;
        const a2aTag = u.tags.find(x => x.kind === 'a2a') || {};
        const peer = (t.from && t.from.kind === 'a2a') ? t.from.name : a2aTag.who;
        if (peer !== undefined) {
          const item = { type: 'peer', who: peer || '', text: u.text, ts: t.ts || 0 };
          if ((t.from && t.from.kind === 'a2a' && t.from.blocked) || a2aTag.blocked) item.blocked = true;
          out.push(item);
          return;
        }
        const mine = u.parts ? { type: 'user', text: u.text, tags: u.tags, parts: u.parts, ts: t.ts || 0 }
                             : { type: 'user', text: u.text, tags: u.tags, ts: t.ts || 0 };
        if (imgs.length) { mine.images = imgs; mine.ref = String(t.ref || ''); }      // where the pictures are (chat_image); never their bytes
        out.push(mine);
      } else if (kind === 'assistant_text') {
        const raw = String(t.text || '').trim();
        if (!raw || CODEX_CONTEXT.test(raw)) return;
        if (raw === lastUser) return;
        const prev = out[out.length - 1];
        const text = botView(raw, !!o.foldRed && i === lastBot, true);
        if (!text) return;
        if (prev && prev.type === 'bot' && prev.text === text) return;
        out.push({ type: 'bot', text, ts: t.ts || 0 });
      } else if (kind === 'ext_you' || kind === 'ext_bot') {
        // An external bot's conversation (web/chat_ext.js): the person's words and the bot's, kept as they came.
        // Never read through userView: the bot's text is untrusted, so it can neither hide a turn nor pose as a tag.
        const text = String(t.text || '');
        if (kind === 'ext_bot') out.push({ type: 'peer', who: String(t.who || ''), text, ts: t.ts || 0, external: true });
        else out.push({ type: 'user', text, tags: [], ts: t.ts || 0, ext: { id: String(t.id || ''), status: String(t.status || ''), reason: String(t.reason || '') } });
      } else if (kind === 'error') {
        const prev = out[out.length - 1];
        if (prev && prev.type === 'error' && prev.text === String(t.text || '')) { prev.times = (prev.times || 1) + 1; return; }
        out.push({ type: 'error', text: String(t.text || ''), ts: t.ts || 0 });
      }
    });
    return out;
  }
  // differ between what was typed and what the record keeps (a message with pictures taken in mid-turn), so they do not count.
  const wordsOf = s => String(s || '').replace(/\[Image #\d+\]/g, ' ').replace(/\s+/g, ' ').trim();
  function sameWords(recorded, sent) {
    const w = wordsOf(sent);
    return wordsOf(recorded).includes(w);
  }
  function pendingCall(turns) {
    const list = turns || [];
    for (let i = list.length - 1; i >= 0; i--) {
      if (list[i].kind === 'user_msg') return null;
      if (list[i].kind === 'tool_call') return { tool: list[i].tool || '', target: list[i].target || '' };
    }
    return null;
  }

  const escHtml = s => String(s == null ? '' : s).replace(/[&<>"']/g,
    c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  // Code and links are held aside as `\0n\0` while the other marks are read. A link can hold code, so each link
  // fills its own placeholders before it is held: the words get the drawn code, the address the text as written.
  function inline(src) {
    const keep = [], typed = [];
    const hold = (html, raw) => { typed.push(raw); return `\u0000${keep.push(html) - 1}\u0000`; };
    const fill = (t, from) => t.replace(/\u0000(\d+)\u0000/g, (_, i) => from[+i]);
    let s = escHtml(src).replace(/\u0000/g, '\ufffd');        // a typed NUL cannot forge a placeholder
    s = s.replace(/`([^`\n]+)`/g, (m, c) => hold(`<code>${c}</code>`, m));
    s = s.replace(/\[([^\]\n]{1,300})\]\((https?:\/\/[^\s)]+)\)/g, (m, label, held) => {
      const url = fill(held, typed);
      return /[\s)]/.test(url) ? m : hold(`<a class="cm-link" href="#" data-url="${url}">${fill(label, keep)}</a>`, m);
    });
    s = s.replace(/(^|[\s(（])(https?:\/\/[^\s<()（）\u0000]+[^\s<()（）.,;:!?。，；：！？'"\u0000])/g,
      (_, pre, url) => pre + hold(`<a class="cm-link" href="#" data-url="${url}">${url}</a>`, url));
    s = s.replace(/\*\*([^*\n]+?)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^*\w])\*([^*\s][^*\n]*?)\*(?![\w*])/g, '$1<em>$2</em>');
    s = s.replace(/~~([^~\n]+?)~~/g, '<del>$1</del>');
    return fill(s, keep);
  }
  // An outside bot's link whose words are not its address ([https://a.example](https://b.example), [log in](…)) shows
  // where it really goes: the real host after the words, the whole address on hover. md() makes every link the same
  // way (`<a class="cm-link" href="#" data-url="…">words</a>`, the address already escaped), so this reads that back.
  const unesc = t => String(t).replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&');
  function linkHosts(html) {
    return String(html || '').replace(/<a class="cm-link" href="#" data-url="([^"]*)">([\s\S]*?)<\/a>/g, (whole, url, label) => {
      const words = unesc(label.replace(/<[^>]*>/g, '')).trim();
      const addr = unesc(url);
      if (words === addr) return whole;
      let host = '';
      try { host = new URL(addr).host; } catch (e) { host = ''; }
      if (!host) return whole;
      return `<a class="cm-link" href="#" data-url="${url}" title="${url}">${label}<span class="cm-link-host"> (${escHtml(host)})</span></a>`;
    });
  }
  const CODE_FOLD = 24;
  function codeBlock(body, lang, zh) {
    const lines = body.split('\n');
    const long = lines.length > CODE_FOLD;
    const more = zh ? `顯示全部 ${lines.length} 行` : `Show all ${lines.length} lines`;
    return `<div class="cm-code${long ? ' is-long' : ''}">` +
      (lang ? `<span class="cm-code-lang">${escHtml(lang)}</span>` : '') +
      `<button class="cm-copy" data-act="copy-code" data-label="${zh ? '複製' : 'Copy'}" aria-label="${zh ? '複製程式碼' : 'Copy the code'}"></button>` +
      `<pre><code>${escHtml(body)}</code></pre>` +
      (long ? `<button class="cm-more" data-act="code-more">${more}</button>` : '') + '</div>';
  }
  const TABLE_SEP = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
  const cells = l => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
  function md(src, zh, depth) {
    const lines = String(src || '').replace(/\r\n?/g, '\n').split('\n');
    const para = [];
    let html = '', i = 0;
    const flush = () => { if (para.length) { html += `<p>${para.map(inline).join('<br>')}</p>`; para.length = 0; } };
    while (i < lines.length) {
      const line = lines[i];
      const fence = line.match(/^\s*(`{3,}|~{3,})\s*([\w+#.-]*)/);
      if (fence) {
        flush();
        const body = [];
        i++;
        while (i < lines.length && !lines[i].trim().startsWith(fence[1])) body.push(lines[i++]);
        i++;
        html += codeBlock(body.join('\n'), fence[2], zh);
        continue;
      }
      if (!line.trim()) { flush(); i++; continue; }
      const h = line.match(/^\s{0,3}(#{1,6})\s+(.*)$/);
      if (h) { flush(); html += `<div class="cm-h cm-h${h[1].length}">${inline(h[2])}</div>`; i++; continue; }
      if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) { flush(); html += '<hr>'; i++; continue; }
      if (/^\s*>/.test(line) && (depth || 0) < 3) {
        flush();
        const q = [];
        while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ''));
        html += `<blockquote>${md(q.join('\n'), zh, (depth || 0) + 1)}</blockquote>`;
        continue;
      }
      if (line.includes('|') && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1])) {
        flush();
        const head = cells(line);
        i += 2;
        let body = '';
        while (i < lines.length && lines[i].includes('|') && lines[i].trim()) {
          body += `<tr>${cells(lines[i++]).map(c => `<td>${inline(c)}</td>`).join('')}</tr>`;
        }
        html += `<div class="cm-table"><table><thead><tr>${head.map(c => `<th>${inline(c)}</th>`).join('')}</tr></thead>` +
                `<tbody>${body}</tbody></table></div>`;
        continue;
      }
      const li = line.match(/^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$/);
      if (li) {
        flush();
        const lvl = Math.min(4, Math.floor(li[1].replace(/\t/g, '  ').length / 2));
        const mark = /\d/.test(li[2]) ? escHtml(li[2]) : '•';
        html += `<div class="cm-li" style="--lvl:${lvl}"><span class="cm-mark">${mark}</span><span>${inline(li[3])}</span></div>`;
        i++;
        continue;
      }
      para.push(line);
      i++;
    }
    flush();
    return html;
  }

  function callWord(call, lang) {
    const w = { run: ['Command', '指令'], edit: ['File', '檔案'], read: ['File', '檔案'], web: ['Web', '網址'],
                search: ['Looking for', '要找'], agent: ['Sub-task', '子任務'], mcp: ['Tool', '工具'] }[toolKind(call.tool)];
    return w ? w[isZh(lang) ? 1 : 0] : call.tool;
  }
  function askContext(d, m, call, lang) {
    const zh = isZh(lang);
    const toTerm = `<button class="cm-more-text" data-act="to-term">${escHtml(zh ? '完整內容看終端機' : 'See it all in the terminal')}</button>`;
    const asked = !m.questionTranslated && m.question && m.translated
      ? `<div class="cm-ask-ctx"><code>${escHtml(m.question)}</code></div>` : '';
    if (d && d.detail) return `<pre class="cm-ask-detail">${escHtml(d.detail)}</pre>` + asked + (/…$/.test(d.detail) ? toTerm : '');
    if (asked || !call || !call.target) return asked;
    const whole = ['edit', 'read'].includes(toolKind(call.tool));
    return `<div class="cm-ask-ctx"><span class="cm-ask-k">${escHtml(callWord(call, lang) + (whole ? '' : zh ? '開頭' : ' (start)'))}</span>` +
      `<code>${escHtml(call.target + (whole ? '' : '…'))}</code></div>` + (whole ? '' : toTerm);
  }

  const RULES = { isZh, CHAT_PROVIDERS, guessProvider, commandNamed, plainName, mapOption, mapQuestion, mapDecision, toolKind, toolSummary,
                  plainDoing, runWords, isCompaction, userView, botView, preview, pastedLabel, buildTimeline, pendingCall, sameWords, sentIn, stripMarks, askContext,
                  md, inline, linkHosts, escHtml, OPTION_RULES, QUESTION_RULES };

  if (typeof module === 'object' && module.exports) module.exports = RULES;
  root.SFChatRules = RULES;
})(typeof window !== 'undefined' ? window : globalThis);
