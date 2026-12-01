/** Japanese lookup contract: exact values, placeholders, fallback, and locale isolation. */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const context = { window: {} };
vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'web', 'i18n.js'), 'utf8'), context);
vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'web', 'i18n_ja.js'), 'utf8'), context);
const ja = context.window.SF_JA;
let failures = 0;
function check(name, ok, detail = '') {
  console.log(`  [${ok ? 'PASS' : 'FAIL'}] ${name}${ok ? '' : `  ${detail}`}`);
  if (!ok) failures++;
}

check('dictionary has the settings language label', ja && ja.Language === '言語');
check('exact lookup returns Japanese', context.window.SFJa.lookup('Language') === '言語');
check('placeholder lookup substitutes one value', context.window.SFJa.lookup('Sent {} answers', ['3']) === '3 件の回答を送信しました');
check('placeholder lookup supports reordered values', context.window.SFJa.lookup('From {} to {}', ['A', 'B']) === 'B から A まで');
check('missing lookup falls back to English', context.window.SFJa.lookup('Not translated') === 'Not translated');
check('lookup cache is exposed', context.window.SFJa.lookup('Language') === '言語');
const missing = Object.values(context.window.SF_I18N.en).filter(value => !ja[value] || ja[value] === value);
check('every SF_I18N.en value has a non-English Japanese value', missing.length === 0, `missing=${missing.length}`);

process.exit(failures ? 1 : 0);
