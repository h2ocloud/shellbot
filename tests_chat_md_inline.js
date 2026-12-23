/**
 * Inline code inside links (web/chat_rules.js inline()), run in node.
 *
 *   - code in a link's words is drawn as code, never as the NUL placeholder that held it
 *   - code in an address stays the address as written (backticks and all), never markup
 *   - NULs typed in the text cannot forge a placeholder
 *   - nothing in code or link words becomes markup
 *
 * Run: node tests_chat_md_inline.js
 */
const path = require('path');
const R = require(path.join(__dirname, 'web', 'chat_rules.js'));

let fails = 0, passes = 0;
function check(name, ok, detail) {
  console.log(`  [${ok ? 'PASS' : 'FAIL'}] ${name}${ok ? '' : '  ' + JSON.stringify(detail)}`);
  if (ok) passes++; else fails++;
}
// Every case goes through here, so no case can leave a placeholder (or an out-of-range one) behind.
function md(src) {
  const h = R.md(src, false);
  check(`no placeholder left: ${JSON.stringify(src)}`, !/\u0000|undefined/.test(h), h);
  return h;
}
const A = (url, words) => `<a class="cm-link" href="#" data-url="${url}">${words}</a>`;
const U = 'https://x.example/';
// The only tags these cases may produce; anything else came from the text.
const onlyOurTags = h => h.replace(/<\/?(p|code|strong|em|del|br)>|<a class="cm-link" href="#" data-url="[^"<>]*">|<\/a>/g, '').indexOf('<') < 0;

console.log('code in the words of a link');
{
  const h = md(`[see \`foo()\` here](${U})`);
  check('the code is drawn inside the link', h === `<p>${A(U, 'see <code>foo()</code> here')}</p>`, h);
  const two = md(`[\`a\` and \`b\`](${U}) then \`c\``);
  check('two code spans in one link, and one after it', two === `<p>${A(U, '<code>a</code> and <code>b</code>')} then <code>c</code></p>`, two);
  check('in a heading', md(`# [\`h\`](${U})`).includes(A(U, '<code>h</code>')));
  check('in a table cell', md(`| [\`t\`](${U}) |\n|---|\n| x |`).includes(A(U, '<code>t</code>')));
  check('inside bold', md(`**[\`c\`](${U})**`) === `<p><strong>${A(U, '<code>c</code>')}</strong></p>`);
  check('image alt text (drawn as ! and a link)', md(`![the \`alt\`](${U}i.png)`) === `<p>!${A(U + 'i.png', 'the <code>alt</code>')}</p>`);
  md(`[**bold** *it* ~~d~~](${U})`);
}

console.log('code in an address');
{
  const h = md(`[a](${U}\`b\`)`);
  check('a Markdown link keeps the address as written', h === `<p>${A(U + '`b`', 'a')}</p>`, h);
  const bare = md(`${U}\`b\``);
  check('a bare address ends where the code starts', bare === `<p>${A(U, U)}<code>b</code></p>`, bare);
  const spaced = md(`[a](${U}\`b c\`)`);
  check('an address with a space inside code is no Markdown link', spaced.startsWith('<p>[a](') && spaced.includes('<code>b c</code>)'), spaced);
  const q = md(`[a](${U}\`"onmouseover="x\`)`);
  check('the address cannot leave its attribute', q === `<p>${A(U + '`&quot;onmouseover=&quot;x`', 'a')}</p>`, q);
}

console.log('NULs in the text');
{
  const h = md('\u00000\u0000 `z`');
  check('a typed placeholder does not copy the code', h.split('<code>').length === 2, h);
  md(`\u00007\u0000 [w](${U})`);
  md('`\u00000\u0000`');
  md(`[\`\u00000\u0000\`](${U}\`\u00000\u0000\`)`);
}

console.log('no markup from code or link words');
for (const bad of ['<script>alert(1)</script>', '<img src=x onerror=alert(1)>']) {
  const esc = R.escHtml(bad);
  const h = md(`[see \`${bad}\` and ${bad}](${U})`);
  check(`shown as text: ${bad}`, h === `<p>${A(U, `see <code>${esc}</code> and ${esc}`)}</p>` && onlyOurTags(h), h);
  const inUrl = md(`[a](https://x.example/\`${bad.replace(/[ ()]/g, '')}\`)`);
  check('…also from code in the address', onlyOurTags(inUrl), inUrl);
}

console.log('an outside bot');
{
  const h = R.linkHosts(md('[`https://bank.example`](https://evil.example/)'));
  check('the real host still follows code words', h.includes('<code>https://bank.example</code><span class="cm-link-host"> (evil.example)</span>'), h);
}

console.log(fails ? `\n${fails} failed, ${passes} passed` : `\nALL PASS (${passes})`);
process.exit(fails ? 1 : 0);
