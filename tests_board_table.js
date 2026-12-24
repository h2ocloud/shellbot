/**
 * The board table's pure parts (web/board_table.js), in node.
 *
 *   - parseOptions: the options a question lists become quick picks: ①②③, 1. 2. / 1、2、 / (1)(2), A. B. / A) B) / (A)(B), in a
 *     line each or all in one line (the store keeps one line); none for plain text, for "方案 A 或 B", for a version number, for one
 *     marker, or for a list that does not start at the first marker; the option's own words stop at a full stop and lose a trailing 或
 *   - groupRows: the same asker together, groups and rows oldest first (by when it was asked, else last touched)
 *   - relationsOf: parent / child / depends_on of the store and the notes' 相關 links, both ways, only to open tasks, never itself,
 *     one chip per target with every relation in it and the reason of the note
 *   - waitedWords: minutes, hours, days, in both languages
 *   - idleWords: how long since a task last moved (the other sheets' rows), in both languages
 * Demo data only. Run: node tests_board_table.js
 */
const path = require('path');
const T = require(path.join(__dirname, 'web/board_table.js'));

let fails = 0;
function check(name, ok, detail) {
  console.log(`  [${ok ? 'PASS' : 'FAIL'}] ${name}${ok ? '' : '  ' + JSON.stringify(detail === undefined ? '' : detail)}`);
  if (!ok) fails++;
}
const labels = o => o.map(x => x.label).join(',');
const texts = o => o.map(x => x.text).join('|');

console.log('parseOptions');
let o = T.parseOptions('示範：上線時間 ① 週四 ② 週五');
check('circled digits in one line: two options with their words', labels(o) === '①,②' && texts(o) === '週四|週五', o);
check('…the pick puts the marker and the words into the box', o[0].insert === '① 週四' && o[1].insert === '② 週五', o);
o = T.parseOptions('哪一版？\n1. 先上第一版\n2. 等第二版\n3. 都不要');
check('1. 2. 3. on lines', labels(o) === '1,2,3' && texts(o) === '先上第一版|等第二版|都不要' && o[1].insert === '2. 等第二版', o);
o = T.parseOptions('選哪個 1、保留舊版；2、改新版；3、再想想');
check('1、 in one line; the ； between them is not part of the words', labels(o) === '1,2,3' && texts(o) === '保留舊版|改新版|再想想', o);
o = T.parseOptions('要不要升級 (1) 現在 (2) 下週');
check('(1) (2) inline and （1）（2）', labels(o) === '1,2' && labels(T.parseOptions('要不要升級（1）現在（2）下週')) === '1,2', o);
o = T.parseOptions('方案：\nA. 用舊的資料庫\nB. 換新的\nC. 先不動');
check('A. B. C. on lines', labels(o) === 'A,B,C' && texts(o) === '用舊的資料庫|換新的|先不動' && o[0].insert === 'A. 用舊的資料庫', o);
check('A) B) and (A) (B)', labels(T.parseOptions('走哪邊 A) 左邊 B) 右邊')) === 'A,B' && labels(T.parseOptions('走哪邊 (A) 左邊 (B) 右邊')) === 'A,B');
o = T.parseOptions('現在上線還是等一週？ ① 現在上線 或 ② 等一週。請回覆');
check('an option stops at a full stop; a trailing 或 goes', texts(o) === '現在上線|等一週', o);
for (const [name, text] of [['plain text', '示範：這份文件要寄給誰'], ['方案 A 或 B (no markers)', '示範方案 A 或 B'], ['a version number', '升到版本 1.2 還是 1.3'],
  ['one marker only', '只有 ① 一個選項'], ['one numbered line', '1. 只有一個'], ['a list that does not start at the first', '2. 第二個 3. 第三個'],
  ['a count in words', '第 1 題和第 2 題'], ['empty', ''], ['null', null], ['an initial, not a list', 'Reviewed by A. Smith']])
  check(`no picks for ${name}`, T.parseOptions(text).length === 0, T.parseOptions(text));
check('an out-of-order number is skipped, the chain still counts 1, 2', labels(T.parseOptions('1. 甲 5. 雜 2. 乙')) === '1,2');
check('the stronger family wins (three circled over two numbers)', labels(T.parseOptions('1. 甲 2. 乙 ① a ② b ③ c')) === '①,②,③');
check('an option with no words still gets a pick (its marker)', T.parseOptions('① ②').length === 2 && T.parseOptions('① ②')[0].insert === '①');
check('a long option is cut to 60 characters', T.parseOptions('① ' + 'x'.repeat(200) + ' ② y')[0].text.length <= 60);

console.log('groupRows');
const row = (id, req, key, upd) => ({ id, title: 't' + id, requester: req, requester_key: key, updated_at: upd });
const rows = [row(1, 'eng', 'b:eng', 500), row(2, 'res', 'b:res', 100), row(3, 'eng', 'b:eng', 50), row(4, 'ops', 'b:ops', 300), row(5, '', '', 400)];
let g = T.groupRows(rows, new Map());
check('the same asker together (3 groups of the 4 askers, eng once); the group with the oldest row first', g.map(x => x.key).join(',') === 'b:eng,b:res,b:ops,raw:'
  || g.map(x => x.key).join(',') === 'b:eng,b:res,b:ops,raw:', g.map(x => x.key));
check('…oldest first inside a group (by last touched when nothing else is known)', g[0].rows.map(r => r.id).join() === '3,1', g[0].rows.map(r => r.id));
const data = new Map([[1, { created_at: 10 }], [3, { created_at: 900 }], [2, { created_at: 5 }]]);
g = T.groupRows(rows, data);
check('created_at (when it was asked) beats updated_at', g[0].key === 'b:res' && g[1].key === 'b:eng' && g[1].rows.map(r => r.id).join() === '1,3', g.map(x => x.key + ':' + x.rows.map(r => r.id)));
check('a row with no requester is its own group with an empty name', g.some(x => x.key === 'raw:' && x.rows[0].id === 5));

console.log('relationsOf');
const qs = [row(10, 'eng', 'b:eng', 1), row(11, 'eng', 'b:eng', 2), row(12, 'res', 'b:res', 3)];
const all = qs.concat([{ id: 20, title: '上層的事', updated_at: 1 }, { id: 21, title: '先做的事', updated_at: 1 }, { id: 22, title: '做到一半的子項', updated_at: 1 }]);
const d = new Map([[10, { parent_id: 20, children: [22], depends_on: [21, 99], related: [{ id: 11, why: '同一個上線窗口' }, { id: 10, why: '自己' }, { id: 77, why: '已結束' }] }],
                   [11, { parent_id: null, children: [], depends_on: [12], related: [] }], [12, { related: [{ id: 10, why: '要一起看' }] }]]);
const rel = T.relationsOf(qs, all, d);
const of = (id, to) => (rel.get(id) || []).find(c => c.id === to);
check('parent, child, depends_on of the store point at open tasks (a closed or unknown one is not drawn)',
  of(10, 20).rels.join() === 'parent' && of(10, 22).rels.join() === 'child' && of(10, 21).rels.join() === 'needs' && !of(10, 99) && !of(10, 77), rel.get(10));
check('…a task that is not a question is marked so (the chip opens its card)', of(10, 20).isRow === false && of(10, 11).isRow === true);
check('a note\'s 相關 shows on the row that has it, with the reason', of(10, 11).rels.includes('note') && of(10, 11).why === '同一個上線窗口', of(10, 11));
check('…and on the other row too (both ways), with the same reason', of(11, 10) && of(11, 10).rels.includes('note') && of(11, 10).why === '同一個上線窗口', rel.get(11));
check('depends_on is shown from the other side as "waited for"', of(12, 11) && of(12, 11).rels.join() === 'neededby', rel.get(12));
check('a note on 12 naming 10 shows on both (12 → 10 and 10 → 12)', of(12, 10).why === '要一起看' && of(10, 12).why === '要一起看', [of(12, 10), of(10, 12)]);
check('never itself', ![...rel.values()].some(l => l.some(c => false)) && !of(10, 10));
check('one chip per target: 10 → 11 has one chip (note); chips sorted by number', rel.get(10).filter(c => c.id === 11).length === 1 && rel.get(10).map(c => c.id).join() === rel.get(10).map(c => c.id).sort((a, b) => a - b).join());
check('a question with no links has none', !rel.get(99) && T.relationsOf([row(30, 'x', 'b:x', 1)], [row(30, 'x', 'b:x', 1)], new Map()).size === 0);

console.log('waitedWords');
check('zh: now, minutes, hours, days', T.waitedWords(10, true) === '剛剛問的' && T.waitedWords(600, true) === '等了 10 分鐘' && T.waitedWords(7300, true) === '等了 2 小時' && T.waitedWords(3 * 86400 + 5, true) === '等了 3 天');
check('en: now, minutes, hours, days', T.waitedWords(10, false) === 'just asked' && T.waitedWords(600, false) === 'waiting 10 min' && T.waitedWords(7300, false) === 'waiting 2 h' && T.waitedWords(86400, false) === 'waiting 1 d');

console.log('idleWords');
check('zh: just now, minutes, hours, days', T.idleWords(10, true) === '剛剛動過' && T.idleWords(600, true) === '10 分鐘沒動' && T.idleWords(7300, true) === '2 小時沒動' && T.idleWords(3 * 86400 + 5, true) === '3 天沒動');
check('en: just now, minutes, hours, days', T.idleWords(10, false) === 'moved just now' && T.idleWords(600, false) === 'idle 10 min' && T.idleWords(7300, false) === 'idle 2 h' && T.idleWords(86400, false) === 'idle 1 d');
check('a negative or missing age is just now', T.idleWords(-5, true) === '剛剛動過' && T.idleWords(undefined, false) === 'moved just now');

// 「不用管」: which questions the bar fills, the words it recognises, and the askers told in one line.
{
  const D = 86400, now = 100 * D;
  const rows = [{ id: 1, updated_at: now - 10 * D }, { id: 2, updated_at: now - 2 * D }, { id: 3, updated_at: now - 8 * D }, { id: 4, updated_at: now - 1 }];
  const data = new Map([[2, { created_at: now - 20 * D }]]);
  check('skip: asked 7+ days ago, oldest first; the asked time (created_at) wins over the row\'s', JSON.stringify(T.skipCandidates(rows, data, 7, now)) === '[2,1,3]');
  check('skip: a question marked urgent is never filled in bulk', JSON.stringify(T.skipCandidates(rows.concat([{ id: 9, updated_at: now - 30 * D, urgency: 'urgent' }]), data, 7, now)) === '[2,1,3]');
  check('skip: 0 days = all of them', JSON.stringify(T.skipCandidates(rows, null, 0, now)) === '[1,3,2,4]');
  check('skip: BOT (-1) = the questions a bot suggested 「不用管」 for (skip_hint), oldest first', JSON.stringify(T.skipCandidates(rows, new Map([[3, { skip_hint: { why: 'x' } }], [4, { skip_hint: null }]]), -1, now)) === '[3]');
  check('skip: only the exact words, trimmed', T.isSkip(' 不用管\n') && T.isSkip('Not needed') && T.isSkip('対応不要') && !T.isSkip('不用管，先放著') && !T.isSkip('不要') && !T.isSkip(''));
  const items = [1, 2, 3, 4, 5].map(id => ({ id, text: id === 4 ? '先不要' : '不用管', action: 'reply' })).concat([{ id: 6, text: '不用管', action: 'note' }]);
  const plans = new Map([[1, { sid: 's1', line: 'x' }], [2, { sid: 's1', line: 'x' }], [3, { key: 'b:a', line: 'x' }], [4, { sid: 's1', line: 'x' }], [5, { key: 'b:a', line: 'x' }], [6, { sid: 's1', line: 'x' }]]);
  const g = T.skipGroups(items, plans).map(x => x.map(i => i.id).join(','));
  check('skip: one group per asker, 「不用管」 replies only (not the typed answer, not a note)', JSON.stringify(g) === '["1,2","3,5"]');
  check('skip: one alone, or no line to send, is no group', T.skipGroups(items.slice(0, 1), plans).length === 0 && T.skipGroups(items, new Map([[1, { told: false }]])).length === 0);
}

console.log(fails ? `\n${fails} failed` : '\nALL PASS');
process.exit(fails ? 1 : 0);

