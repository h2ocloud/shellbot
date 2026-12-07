/**
 * The board's 「＋ 開卡」 form, its pure parts (web/board_new.js) and the table row's card words (web/board_table.js cardBits), in node.
 *
 *   - dueChoices: 今天下班前 (18:00 today, only while it is before 18:00), 明天, 這週五 (today when it is a Friday), 下週一 (the Monday after today); a
 *     date alone, which `--due` reads as the end of that day, and 18:00 as a date and a time; month and year ends
 *   - payload: the form's state as task_user_create takes it: empty stays empty, a quick budget is a number, a custom one is read as a number,
 *     a quick due is the pick's value, a custom one has no T, the title is trimmed
 *   - usageLine: the account, the week's use and the reset date; 「讀不到額度」 when the reading failed; reading while it is asked
 *   - cardBits: the tag, the budget words with what was used and 'over', done-when and detail; nothing for a task a bot made
 * Demo data only. Run: node tests_board_new.js
 */
const path = require('path');
const N = require(path.join(__dirname, 'web/board_new.js'));
const T = require(path.join(__dirname, 'web/board_table.js'));

let fails = 0;
function check(name, ok, detail) {
  console.log(`  [${ok ? 'PASS' : 'FAIL'}] ${name}${ok ? '' : '  ' + JSON.stringify(detail === undefined ? '' : detail)}`);
  if (!ok) fails++;
}
const zh = (en, cn) => cn, en = (e, cn) => e;
const vals = c => c.map(x => `${x.id}=${x.value}`).join(' ');

console.log('dueChoices');
let c = N.dueChoices(new Date(2026, 11, 7, 10, 30));          // Monday 7 Dec 2026, 10:30
check('a Monday morning: 18:00 today, tomorrow, this Friday, next Monday', vals(c) === 'today=2026-12-07 18:00 tomorrow=2026-12-08 friday=2026-12-11 monday=2026-12-14', vals(c));
check('…with their words', c.map(x => x.zh).join(',') === '今天下班前,明天,這週五,下週一' && c.map(x => x.en).join(',') === 'Before 6 pm today,Tomorrow,This Friday,Next Monday');
c = N.dueChoices(new Date(2026, 11, 7, 18, 0));
check('at 18:00 sharp or later, 今天下班前 is left out', c[0].id === 'tomorrow' && c.length === 3, vals(c));
c = N.dueChoices(new Date(2026, 11, 11, 9, 0));              // Friday
check('on a Friday, 這週五 is today (the end of it) and 下週一 is three days on', vals(c) === 'today=2026-12-11 18:00 tomorrow=2026-12-12 friday=2026-12-11 monday=2026-12-14', vals(c));
c = N.dueChoices(new Date(2026, 11, 12, 9, 0));              // Saturday
check('on a Saturday, this Friday is the next one, next Monday is the day after tomorrow', vals(c).includes('friday=2026-12-18') && vals(c).includes('monday=2026-12-14'), vals(c));
c = N.dueChoices(new Date(2026, 11, 13, 9, 0));              // Sunday
check('on a Sunday, next Monday is tomorrow', vals(c).includes('tomorrow=2026-12-14') && vals(c).includes('monday=2026-12-14') && vals(c).includes('friday=2026-12-18'), vals(c));
c = N.dueChoices(new Date(2026, 11, 31, 9, 0));              // New Year's Eve, a Thursday
check('across the year end', vals(c) === 'today=2026-12-31 18:00 tomorrow=2027-01-01 friday=2027-01-01 monday=2027-01-04', vals(c));
check('the budget quick picks are 1, 3, 5, 10', N.budgetChoices().join(',') === '1,3,5,10');

console.log('payload');
const base = { title: '  寫週報  ', detail: '', owner: '', budget: '', budgetCustom: '', due: '', dueCustom: '', dueList: N.dueChoices(new Date(2026, 11, 7, 10, 0)), urgency: '', doneWhen: '' };
let p = N.payload(base);
check('only a title: everything else empty, the title trimmed', JSON.stringify(p) === JSON.stringify({ title: '寫週報', detail: '', owner: '', budget_pct: null, due: '', urgency: '', done_when: '' }), p);
p = N.payload(Object.assign({}, base, { budget: '5', due: 'friday', urgency: 'urgent', owner: 'bot-a', doneWhen: ' 要截圖 ', detail: '一\n二\n' }));
check('a quick budget is a number, a quick due is the pick\'s value, the rest is carried', p.budget_pct === 5 && p.due === '2026-12-11' && p.urgency === 'urgent' && p.owner === 'bot-a' && p.done_when === '要截圖' && p.detail === '一\n二', p);
p = N.payload(Object.assign({}, base, { budget: 'custom', budgetCustom: '7.5', due: 'custom', dueCustom: '2026-12-24T18:00' }));
check('a custom budget is read as a number, a custom due loses its T', p.budget_pct === 7.5 && p.due === '2026-12-24 18:00', p);
p = N.payload(Object.assign({}, base, { budget: 'custom', budgetCustom: '  ', due: 'custom', dueCustom: '' }));
check('a custom pick left empty is nothing', p.budget_pct === null && p.due === '', p);
p = N.payload(Object.assign({}, base, { budget: 'custom', budgetCustom: 'abc' }));
check('a custom budget that is not a number stays NaN for the form to refuse', Number.isNaN(p.budget_pct), p);
p = N.payload(Object.assign({}, base, { due: 'today' }));
check('18:00 today is a date and a time', p.due === '2026-12-07 18:00', p);

console.log('usageLine');
let u = N.usageLine(null, zh);
check('while it is asked: reading', u.state === 'loading' && u.text === '讀取額度中…', u);
u = N.usageLine({ success: false, error: 'no_data' }, zh);
check('a failed reading: 讀不到額度', u.state === 'none' && u.text === '讀不到額度', u);
check('…in English too', N.usageLine({ success: false }, en).text === 'Cannot read the quota');
u = N.usageLine({ success: true, cli: 'Claude Code', account: 'demo@example.com', pct: 41, reset_epoch: Date.UTC(2026, 11, 12, 12) / 1000 }, zh);
check('the account, this week\'s use and the reset date', u.state === 'ok' && u.text === 'Claude Code · demo@example.com · 這週已用 41% · 12/12 重置', u);
u = N.usageLine({ success: true, cli: 'Codex', pct: 12.5, reset: '12/09 10:00' }, en);
check('no epoch: the reading\'s own reset text; no account: left out', u.text === 'Codex · 12.5% of this week used · resets 12/09 10:00', u);
check('a reading with no percent is unreadable', N.usageLine({ success: true, cli: 'x' }, zh).state === 'none');

console.log('cardBits');
const row = { own: true, budget_pct: 5, budget_used: 2.5, budget_over: false, done_when: '要截圖' };
let b = T.cardBits(row, { detail: '第一行\n第二行' }, zh);
check('a card of the person\'s: tag, budget with what was used, done-when, detail', b.own && b.bud === '預算 5%，約用了 2.5%' && b.done === '要截圖' && b.detail === '第一行\n第二行' && !b.over && b.any, b);
b = T.cardBits(Object.assign({}, row, { budget_over: true, budget_used: 6 }), null, en);
check('over budget: marked, in words', b.over && b.bud === 'Budget 5%, about 6% used · over', b);
b = T.cardBits({ own: true, budget_pct: '', budget_used: '', budget_over: '', done_when: '' }, undefined, zh);
check('no budget, nothing else: only the tag', b.own && b.bud === '' && !b.over && !b.any, b);
b = T.cardBits({ own: '', budget_pct: '', done_when: '' }, { detail: 'x' }, zh);
check('a task a bot made: nothing', !b.own && b.bud === '' && b.done === '' && b.detail === '' && !b.any, b);
b = T.cardBits({ own: true, budget_pct: 0, budget_used: '', budget_over: false }, null, zh);
check('a budget of 0 is a budget', b.bud === '預算 0%', b);

console.log(fails ? `\n${fails} failed` : '\nALL PASS');
process.exit(fails ? 1 : 0);
