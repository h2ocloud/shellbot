/**
 * An outside bot's links show where they really go (web/chat_rules.js linkHosts, applied by web/chat.js to an
 * external bot's bubble only), run in node.
 *
 *   - a link whose words are another address, or words that are not an address, gets the real host after the
 *     words and the whole address as its title
 *   - a bare address, and a link whose words are exactly its address, are left as they were
 *   - the host is the browser's reading of the address: a look-alike name shows in its punycode form
 *   - nothing in the words or the address can make markup: what md() escaped stays escaped
 *   - md() itself is unchanged: an agent's own bubble draws its links as before
 *
 * Run: node tests_chat_link_hosts.js
 */
const path = require('path');
const R = require(path.join(__dirname, 'web', 'chat_rules.js'));

let fails = 0, passes = 0;
function check(name, ok, detail) {
  console.log(`  [${ok ? 'PASS' : 'FAIL'}] ${name}${ok ? '' : '  ' + JSON.stringify(detail)}`);
  if (ok) passes++; else fails++;
}
const ext = s => R.linkHosts(R.md(s, false));

console.log('words that are not where the link goes');
{
  const h = ext('[https://bank.example/login](https://evil.example/x?a=1&b=2)');
  check('another address as the words: the real host after them', h.includes('https://bank.example/login<span class="cm-link-host"> (evil.example)</span></a>'), h);
  check('…the whole address (still escaped) is the title, the click target is unchanged',
        h.includes('data-url="https://evil.example/x?a=1&amp;b=2" title="https://evil.example/x?a=1&amp;b=2"'), h);
  const g = ext('see [the guide](https://docs.example:8443/a)');
  check('words that are not an address: the host, with its port', g.includes('the guide<span class="cm-link-host"> (docs.example:8443)</span>'), g);
}

console.log('left as they were');
{
  const bare = 'open https://plain.example/page now';
  check('a bare address', ext(bare) === R.md(bare, false) && !ext(bare).includes('cm-link-host'), ext(bare));
  const same = '[https://same.example/p](https://same.example/p)';
  check('words that are exactly the address', ext(same) === R.md(same, false), ext(same));
  check('text with no link', ext('**bold** and `code`') === R.md('**bold** and `code`', false));
  check('empty and undefined are empty', R.linkHosts('') === '' && R.linkHosts(undefined) === '');
}

console.log('look-alike names');
{
  const h = ext('[https://apple.example](https://\u0430pple.example/)');   // the first letter is Cyrillic
  check('the host is shown the way the browser reads it (punycode)', /cm-link-host"> \(xn--pple-[a-z0-9]+\.example\)/.test(h), h);
}

console.log('no markup from the words or the address');
{
  const h = ext('[<img src=x onerror=alert(1)>](https://evil.example/"onmouseover="x)');
  check('the words stay escaped', h.includes('&lt;img src=x onerror=alert(1)&gt;') && !h.includes('<img'), h);
  check('…the address cannot leave its attribute', !/title="[^"]*"onmouseover/.test(h) && h.includes('&quot;onmouseover=&quot;x'), h);
}

console.log('an agent of this computer');
{
  const s = '[https://bank.example/login](https://evil.example/)';
  check('md() alone draws the link as before (linkHosts is only for an outside bot)',
        R.md(s, false) === '<p><a class="cm-link" href="#" data-url="https://evil.example/">https://bank.example/login</a></p>', R.md(s, false));
}

console.log(fails ? `\n${fails} failed, ${passes} passed` : `\nALL PASS (${passes})`);
process.exit(fails ? 1 : 0);
