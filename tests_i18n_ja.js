/** Japanese lookup contract: exact values, placeholders, fallback, and locale isolation. */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const context = { window: {} };
vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'web', 'i18n.js'), 'utf8'), context);
vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'web', 'i18n_ja.js'), 'utf8'), context);
const lookupSource = fs.readFileSync(path.join(__dirname, 'web', 'ja_lookup.js'), 'utf8');
vm.runInNewContext(lookupSource, context);
const ja = context.window.SF_JA;
const source = fs.readFileSync(path.join(__dirname, 'web', 'i18n_ja.js'), 'utf8');
let failures = 0;
function check(name, ok, detail = '') {
  console.log(`  [${ok ? 'PASS' : 'FAIL'}] ${name}${ok ? '' : `  ${detail}`}`);
  if (!ok) failures++;
}

check('dictionary has the settings language label', ja && ja.Language === '言語');
check('exact lookup returns Japanese', context.window.SFJa.lookup('Language') === '言語');
check('placeholder lookup substitutes one value', context.window.SFJa.lookup('Sent {} answers', ['3']) === '3 件の回答を送信しました');
const fixture = { window: { SF_JA: { 'Move {} to {}': '{1}に{0}を移動' } } };
vm.runInNewContext(lookupSource, fixture);
check('placeholder lookup supports reordered values', fixture.window.SFJa.lookup('Move A to B') === 'BにAを移動');
// a short unit pattern listed first must not take a longer sentence that has its own pattern
const order = { window: { SF_JA: { '{} min': '{}分', 'waiting {} min': '回答待ち：{}分' } } };
vm.runInNewContext(lookupSource, order);
check('the most specific pattern wins, whatever the table order', order.window.SFJa.lookup('waiting 5 min') === '回答待ち：5分'
  && order.window.SFJa.lookup('5 min') === '5分');
check('missing lookup falls back to English', context.window.SFJa.lookup('Not translated') === 'Not translated');
const { pair, pairPick } = context.window.SFJa;
check('Keep saves a temporary bot', pair('Keep', '記住', 'ja') === 'ボットとして保存');
check('Keep leaves a deliverable on the desk', pair('Keep', '先放著', 'ja') === '机に残す');
check('an unlisted pair uses its English catalog entry', pair('Keep', '保留', 'ja') === ja.Keep);
check('a pair without a Chinese half uses its English entry', pair('Keep', undefined, 'ja') === ja.Keep);
check('an untranslated pair displays its English half', pair('Not translated', '未翻譯', 'ja') === 'Not translated');
check('paired labels preserve both original locales',
  pair('Keep', '先放著', 'en') === 'Keep' && pair('Keep', '先放著', 'zh-TW') === '先放著');
check('object labels use the same contextual lookup', pairPick({ en: 'Keep', zh: '先放著' }, 'ja') === '机に残す');
vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'web', 'chat_rules.js'), 'utf8'), context);
check('chat activity passes the desktop locale to paired lookup',
  context.window.SFChatRules.plainDoing({ state: 'working', activity: { tool: 'Edit' } }, 'ja').text === ja.Editing);
const activity = context.window.SFChatRules.plainDoing;
check('the chat and sidebar localize thinking and command status without changing the command',
  activity({ state: 'working' }, 'ja').text === '考え中…' &&
  activity({ state: 'working', action: 'Running npm test' }, 'ja').text === 'テストを実行中' &&
  activity({ state: 'working', action: 'Running npm test' }, 'ja').detail === 'npm test');
const { source: bilingual, fill } = context.window.SFJa;
const remoteHint = locale => fill(pair(...bilingual('chatComposeRemote'), locale), ['Bot {1}', 'Demo']);
check('the remote chat hint preserves literal user text and the order in each locale',
  remoteHint('ja').startsWith('DemoのBot {1}に') && remoteHint('en').startsWith('Message Bot {1} on Demo') &&
  remoteHint('zh-TW').startsWith('傳訊息給 Demo 上的 Bot {1}'));
check('office distinguishes a decision from inactivity',
  pair(...bilingual('officeDecisionCount'), 'ja') === '判断待ち' && pair('Idle', '閒置', 'ja') === '待機中');
const board = require('./web/board_table.js');
check('the live table tick localizes each waiting-time unit',
  [8, 120, 10800, 172800].map(s => board.waitedWords(s, false, (en, zh) => pair(en, zh, 'ja'))).join('/') ===
  'たった今届いた質問/回答待ち：2分/回答待ち：3時間/回答待ち：2日');
check('lookup cache is exposed', context.window.SFJa.lookup('Language') === '言語');
const missing = Object.values(context.window.SF_I18N.en).filter(value => !ja[value] || ja[value] === value);
check('every SF_I18N.en value has a non-English Japanese value', missing.length === 0, `missing=${missing.length}`);

const badPrefix = Object.entries(ja).filter(([key, value]) => key !== '日本語' && /^日本語/.test(String(value)));
check('translations do not use the fake 日本語 prefix', badPrefix.length === 0, 'bad=' + badPrefix.length);
const same = Object.entries(ja).filter(([key, value]) => key !== '日本語' && key !== 'ShellBot' && key !== 'sfctl' && key === value);
check('translations are not unchanged English', same.length === 0, 'same=' + same.length);
const punctuation = new Map([[', ', '、'], [': ', '：'], ['; ', '；'], ['?', '？']]);
const noKana = Object.entries(ja).filter(([key, value]) =>
  punctuation.has(key) ? value !== punctuation.get(key) : !/[ぁ-んァ-ン一-龯]/.test(value));
check('translations use Japanese text or the corresponding punctuation', noKana.length === 0, 'bad=' + noKana.length);
check('catalog consists of one JSON dictionary assignment',
  /^window\.SF_JA\s*=\s*(\{[\s\S]*\});$/.test(source.trim().split('\n').filter(line => !line.startsWith('//')).join('\n'))
  && JSON.stringify(JSON.parse(source.slice(source.indexOf('{'), source.lastIndexOf('}') + 1))) === JSON.stringify(ja));
check('catalog has no stock filler sentence', Object.values(ja).every(value =>
  !/詳細を確認してください。|ShellBotの機能について説明します。/.test(value)));
process.exit(failures ? 1 : 0);
