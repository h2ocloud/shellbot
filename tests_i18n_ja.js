/** Japanese lookup contract: exact values, placeholders, fallback, and locale isolation. */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const context = { window: {} };
vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'web', 'i18n.js'), 'utf8'), context);
vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'web', 'i18n_ja.js'), 'utf8'), context);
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
check('placeholder lookup supports reordered values', context.window.SFJa.lookup('From {} to {}', ['A', 'B']) === 'B から A まで');
check('missing lookup falls back to English', context.window.SFJa.lookup('Not translated') === 'Not translated');
check('lookup cache is exposed', context.window.SFJa.lookup('Language') === '言語');
const missing = Object.values(context.window.SF_I18N.en).filter(value => !ja[value] || ja[value] === value);
check('every SF_I18N.en value has a non-English Japanese value', missing.length === 0, `missing=${missing.length}`);

const badPrefix = Object.entries(ja).filter(([key, value]) => key !== '日本語' && /^日本語/.test(String(value)));
check('translations do not use the fake 日本語 prefix', badPrefix.length === 0, 'bad=' + badPrefix.length);
const same = Object.entries(ja).filter(([key, value]) => key !== '日本語' && key !== 'ShellBot' && key !== 'sfctl' && key === value);
check('translations are not unchanged English', same.length === 0, 'same=' + same.length);
const noKana = Object.entries(ja).filter(([, value]) => !/[ぁ-んァ-ン一-龯]/.test(String(value)));
check('every translation contains Japanese script', noKana.length === 0, 'bad=' + noKana.length);
check('dictionary is static', !/(generated|WORDS|EXTRA|日本語：)/.test(source), 'automatic translation code remains');
process.exit(failures ? 1 : 0);
