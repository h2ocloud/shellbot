/**
 * The chat view's rules for pictures (web/chat_rules.js), run in node.
 *
 *   - a message's pictures (the turn's `images`, never their bytes) go on its timeline item with the record's `ref`
 *   - "[Image #n]" and "[Image: source: …]" are no words: gone from what is drawn
 *   - a message of pictures only is an item with no words (the view draws no empty bubble)
 *   - a text-only turn, and a picture's path as its own record, are as before
 *   - the message just sent leaves once the record has it, a picture-only one by the record's pictures
 *
 * Run: node tests_chat_images.js
 */
const path = require('path');
const R = require(path.join(__dirname, 'web', 'chat_rules.js'));

let fails = 0, passes = 0;
function check(name, ok, detail) {
  console.log(`  [${ok ? 'PASS' : 'FAIL'}] ${name}${ok ? '' : '  ' + JSON.stringify(detail)}`);
  if (ok) passes++; else fails++;
}
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

console.log('a message with a picture');
{
  const t = R.buildTimeline([{ kind: 'user_msg', ts: 5, text: '[Image #206]幾根長條？ [Image: source: /demo/a.png]', ref: 'u-1', images: [{ n: 0, path: '/demo/a.png' }] }]);
  check('one item, the words without the marks', t.length === 1 && t[0].type === 'user' && t[0].text === '幾根長條？', t);
  check('…the pictures and the record\'s ref ride on it', same(t[0].images, [{ n: 0, path: '/demo/a.png' }]) && t[0].ref === 'u-1', t[0]);
}
{
  const t = R.buildTimeline([{ kind: 'user_msg', ts: 5, text: '[Image #1][Image #2]兩張', ref: 'u-2', images: [{ n: 0, path: '' }, { n: 1, path: '' }] }]);
  check('several: both are on the item, in order', t[0].text === '兩張' && same(t[0].images.map(x => x.n), [0, 1]), t);
}
{
  const wrapped = '[Image #1]看這段 <pasted_content id="77b1">\n第一行\n第二行\n</pasted_content id="77b1">';
  const t = R.buildTimeline([{ kind: 'user_msg', ts: 5, text: wrapped, ref: 'u-5', images: [{ n: 0, path: '' }] }]);
  check('pictures and a paste: the paste is still a block of its own, the mark is not in the words',
    t[0].parts && t[0].parts.length === 2 && t[0].parts[0].text === '看這段' && t[0].parts[1].paste === '第一行\n第二行', t[0]);
  const w = R.buildTimeline([{ kind: 'user_msg', ts: 5, text: '[Image #1]\n\n<pasted_content id="1">\n一\n二\n</pasted_content id="1">', ref: 'u-5', images: [{ n: 0, path: '' }] }]);
  check('…a paste alone after a picture: no empty words in front of it', w[0].parts && w[0].parts.every(x => x.paste !== undefined || x.text), w[0]);
}
console.log('pictures alone');
{
  const t = R.buildTimeline([{ kind: 'user_msg', ts: 5, text: '[Image #3] [Image: source: /demo/a.png]', ref: 'u-3', images: [{ n: 0, path: '/demo/a.png' }] }]);
  check('an item with no words and its picture', t.length === 1 && t[0].type === 'user' && t[0].text === '' && t[0].images.length === 1, t);
  const m = R.buildTimeline([{ kind: 'user_msg', ts: 5, text: '[Image #4]', ref: 'u-4', images: [{ n: 0, path: '' }] }]);
  check('a message taken in mid-turn (no path) too', m.length === 1 && m[0].text === '' && m[0].images[0].path === '', m);
}
console.log('as before');
{
  const t = R.buildTimeline([{ kind: 'user_msg', ts: 1, text: '一般的訊息' }]);
  check('text only: no images, no ref', t.length === 1 && t[0].text === '一般的訊息' && !('images' in t[0]) && !('ref' in t[0]), t);
  const f = R.buildTimeline([{ kind: 'user_msg', text: '[Image: source: /demo/a.png]' }]);
  check("a picture's path as its own record is still a file", f.length === 1 && f[0].type === 'file' && f[0].path === '/demo/a.png', f);
  const both = R.buildTimeline([{ kind: 'user_msg', ts: 1, text: '[Image #1]看 [Image: source: /demo/a.png]', ref: 'u', images: [{ n: 0, path: '/demo/a.png' }] },
                                { kind: 'user_msg', ts: 1, text: '[Image: source: /demo/a.png]' }]);
  check('…unless the message before it already shows that picture', both.length === 1 && both[0].type === 'user', both);
  const old = R.buildTimeline([{ kind: 'user_msg', text: '[Image #1]看一下' }]);
  check('a computer that sends no images: the text is as it was, marks and all', old.length === 1 && old[0].text === '[Image #1]看一下' && !old[0].images, old);
  check('empty or odd `images` are no pictures', R.buildTimeline([{ kind: 'user_msg', text: 'hi', images: [{ n: 'x' }, null, {}] }])[0].images === undefined);
  const peer = R.buildTimeline([{ kind: 'user_msg', text: '[[A2A: 「研究」 sent you a message]]\n結果在這裡', from: { kind: 'a2a', name: '研究' } }]);
  check('another agent\'s message is as before', peer.length === 1 && peer[0].type === 'peer', peer);
  check('the one-line preview is the same rule as ever', R.preview('[Image #1]\n週報做好了嗎', 40) === '週報做好了嗎');
}
console.log('the message just sent');
{
  const items = R.buildTimeline([{ kind: 'user_msg', ts: 1000, text: '[Image #1]看一下 [Image: source: /tmp/c.png]', ref: 'u', images: [{ n: 0, path: '/tmp/c.png' }] }]);
  check('by its words', R.sentIn(items, { text: '看一下', key: '看一下', words: true, files: [{ path: '/tmp/c.png' }], at: 999000 }));
  check('…other words are not it', !R.sentIn(items, { text: '別的', key: '別的', words: true, files: [], at: 999000 }));
  const only = R.buildTimeline([{ kind: 'user_msg', ts: 1000, text: '[Image #1]', ref: 'u', images: [{ n: 0, path: '' }] }]);
  check('pictures only: by the record\'s pictures that came after the send', R.sentIn(only, { text: 'c.png', key: 'c.png', words: false, files: [{ path: '/tmp/c.png' }], at: 999000 }));
  check('…not by one from long before', !R.sentIn(only, { text: 'c.png', key: 'c.png', words: false, files: [{ path: '/tmp/c.png' }], at: 1000 * 1000 + 60000 }));
  check('…and words sent with pictures are not matched by a picture alone', !R.sentIn(only, { text: '看', key: '看', words: true, files: [{ path: '/tmp/c.png' }], at: 999000 }));
}
console.log('a message sent while the agent works: its picture has no path, the source record comes after it');
{
  const mid = R.buildTimeline([
    { kind: 'user_msg', ts: 1, text: '[Image #216] 字會被卡掉，看是不是可以滾動', ref: 'q-1', images: [{ n: 0, path: '' }] },
    { kind: 'user_msg', ts: 2, text: '[Image: source: /demo/clip_216.png]' }]);
  check('drawn once: the source record names the message\'s picture, it is no second picture',
        mid.length === 1 && mid[0].type === 'user' && mid[0].images.length === 1 && mid[0].images[0].path === '/demo/clip_216.png', mid);
  const between = R.buildTimeline([
    { kind: 'user_msg', ts: 1, text: '[Image #3] 看這張', ref: 'q-2', images: [{ n: 0, path: '' }] },
    { kind: 'tool_call', ts: 2, tool: 'Read', target: 'x' },
    { kind: 'user_msg', ts: 3, text: '[Image: source: /demo/clip_3.png]' }]);
  check('…also with the agent\'s tool calls in between', between.filter(x => x.type === 'file').length === 0
        && between[0].images[0].path === '/demo/clip_3.png', between);
  const two = R.buildTimeline([
    { kind: 'user_msg', ts: 1, text: '[Image #4]', ref: 'q-3', images: [{ n: 0, path: '/demo/a.png' }] },
    { kind: 'user_msg', ts: 2, text: '[Image: source: /demo/b.png]' }]);
  check('a picture the message does not hold is still drawn (its own record)', two.filter(x => x.type === 'file' && x.path === '/demo/b.png').length === 1, two);
}
console.log('the office\'s one-line chat');
{
  const OC = require(path.join(__dirname, 'web', 'office_core.js'));
  const shape = OC.chatShape({ readable: true, turns: [{ kind: 'user_msg', ts: 1, text: '[Image #1]', ref: 'u', images: [{ n: 0, path: '' }] }] }, R, 'en', 'x', 0);
  check('a picture-only message is not an empty line', shape.items.length === 1 && shape.items[0].html === 'Sent a picture', shape.items);
}

console.log(fails ? `\n${fails} failed, ${passes} passed` : `\nALL PASS (${passes})`);
process.exit(fails ? 1 : 0);
