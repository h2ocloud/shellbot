// "#520" in a conversation: which numbers are cards (web/card_links.js find). Run: node tests_card_links.js
const { find } = require('./web/card_links.js');
let pass = 0, fail = 0;
function check(name, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  ok ? pass++ : fail++;
  console.log(`  [${ok ? 'PASS' : 'FAIL'}] ${name}${ok ? '' : '  ' + JSON.stringify(got)}`);
}
const ids = s => find(s).map(h => h.id);
check('two cards in full-width brackets', ids('樣本要不要改（#520）、標題要不要換（#523）。'), [520, 523]);
check('its place and length', find('見 #520。'), [{ index: 2, length: 4, id: 520 }]);
check('at the start, at the end, after a bracket or a colon', ids('#5 和 [#6] 看板:#7'), [5, 6, 7]);
check('words right after it in Chinese are fine', ids('#486我驗收了'), [486]);
check('a picture, a pull request, an issue', ids('[Image #1] PR #27 PRs #28 pull request #29 issue #30 MR #31'), []);
check('something on a bot\'s desk is another number', ids('桌上 #190、已放上示範 bot 的桌子 #253'), []);
check('a link\'s part, a repository\'s issue, an entity, a colour name', ids('https://a.example/x#12 owner/repo#13 &#123; a#14 #1a2b3c'), []);
check('a version, a range, a zero, too long', ids('#1.5 #7-a #012 #1234567'), []);
check('a number at the end of a sentence', ids('Done with #12. Next #13, then #14!'), [12, 13, 14]);
check('no text', [find(''), find(null), find(undefined)], [[], [], []]);
console.log(`\nResults: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
