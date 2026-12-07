#!/usr/bin/env node
'use strict';
/*
 * JavaScript half of scripts/strip_comments.py.
 *
 *   node scripts/strip_comments_js.js --check   print the acorn version (exit 3 and a message when acorn is missing)
 *   node scripts/strip_comments_js.js           read {"jobs":[{"code","module","keep":[regex source,...]}]} on stdin,
 *                                               write {"results":[...]} on stdout, one result per job
 *
 * acorn is NOT part of this repo. It resolves the way any `require` does (a node_modules folder next to or above this
 * script, or NODE_PATH); STRIP_COMMENTS_ACORN can name it explicitly. Without it this script fails closed: the
 * Python side then leaves every JS and HTML file untouched and says so.
 *
 * A job result is {ok:true, out, removed, keptCount, commentLines, wholeLines} or {ok:false, reason}. A job is accepted
 * only when the stripped text still parses AND has the same token stream (type + source text) AND the same AST
 * (positions dropped) as the original. The AST check is what catches a changed automatic semicolon insertion, which an
 * identical token stream does not.
 */

let acorn;
try {
  acorn = require(process.env.STRIP_COMMENTS_ACORN || 'acorn');
} catch (e) {
  process.stderr.write(
    'strip_comments_js: the "acorn" package is not available (' + String(e && e.message).split('\n')[0] + ').\n' +
    '  It is not part of this repository. Install it somewhere node can find it, for example\n' +
    '  `npm install acorn` in a scratch folder and then NODE_PATH=<that folder>/node_modules, or point\n' +
    '  STRIP_COMMENTS_ACORN at it. JavaScript and HTML files are left untouched until then.\n');
  process.exit(3);
}

if (process.argv.includes('--check')) {
  process.stdout.write(String(acorn.version) + '\n');
  process.exit(0);
}

const TERMINATOR = /\r\n|[\n\r\u2028\u2029]/g;

// A comment that is kept whatever the keep list says: banners, tool directives, source maps.
const ALWAYS_KEEP = [
  /^\/[*/]!/,                                   // /*! banner */
  /@(license|preserve|copyright|cc_on)\b/i,
  /@ts-/,
  /@(jsx|flow)\b/,
  /^\/\/\s*eslint-/,
  /^\/\*\s*eslint[-\s]/,
  /^\/\*\s*(globals?|exported|jshint|jslint|istanbul|c8|v8)\b/,
  /^\/\/\s*(istanbul|c8|v8)\s+ignore\b/,
  /^\/[*/]\s*prettier-ignore\b/,
  /^\/\/[#@]\s*source(Mapping)?URL=/,
  /^\/\*[#@]\s*source(Mapping)?URL=/,
  /^<!--/,                                      // HTML-like comments are not removed
  /^-->/,
];

function lineIndex(code) {
  const lines = [];
  let ls = 0;
  let m;
  TERMINATOR.lastIndex = 0;
  while ((m = TERMINATOR.exec(code)) !== null) {
    lines.push({ ls, le: m.index, te: m.index + m[0].length });
    ls = m.index + m[0].length;
  }
  lines.push({ ls, le: code.length, te: code.length });
  return lines;
}

function lineOf(lines, pos) {            // binary search: the line holding offset pos
  let lo = 0, hi = lines.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (lines[mid].ls <= pos) lo = mid; else hi = mid - 1;
  }
  return lo;
}

function parse(code, module) {
  const comments = [];
  const tokens = [];
  const ast = acorn.parse(code, {
    ecmaVersion: 'latest',
    sourceType: module ? 'module' : 'script',
    allowHashBang: true,
    onComment: (block, text, start, end) => comments.push({ block, start, end }),
    onToken: (t) => tokens.push(t),
  });
  return { ast, comments, tokens };
}

function tokenSig(code, tokens) {
  return tokens.map((t) => t.type.label + '\u0000' + code.slice(t.start, t.end));
}

function astSig(ast) {
  return JSON.stringify(ast, (k, v) => {
    if (k === 'start' || k === 'end' || k === 'loc' || k === 'range') return undefined;
    if (typeof v === 'bigint') return v.toString() + 'n';
    if (v instanceof RegExp) return 'RegExp:' + v.toString();
    return v;
  });
}

function tryParse(code, module) {
  try {
    return { parsed: parse(code, module), module };
  } catch (e) {
    return { error: String(e && e.message) };
  }
}

// Delete the comment spans from the text: whole lines when a line holds nothing else, otherwise just the comment,
// leaving a newline where a multi-line comment joined two lines of code and a space where two tokens would fuse.
function editText(code, spans, protectedLines) {
  const lines = lineIndex(code);
  const perLine = new Map();             // line index -> [[start,end,startedOnLine]]
  for (const [s, e] of spans) {
    const a = lineOf(lines, s);
    const b = lineOf(lines, Math.max(s, e - 1));
    for (let k = a; k <= b; k++) {
      if (!perLine.has(k)) perLine.set(k, []);
      perLine.get(k).push([Math.max(s, lines[k].ls), Math.min(e, lines[k].le), k === a ? -1 : a]);
    }
  }
  const out = [];                        // {text, term, prot, gap}
  let gap = false;
  for (let k = 0; k < lines.length; k++) {
    const L = lines[k];
    const term = code.slice(L.le, L.te);
    const runs = perLine.get(k);
    if (!runs) {
      out.push({ text: code.slice(L.ls, L.le), term, prot: protectedLines.has(k), gap });
      gap = false;
      continue;
    }
    const segs = [];
    let at = L.ls;
    for (const [s, e] of runs) { segs.push(code.slice(at, s)); at = e; }
    segs.push(code.slice(at, L.le));
    if (segs.every((x) => x.trim() === '')) { gap = true; continue; }       // the line held nothing but comments
    let text = '';
    if (runs[0][0] === L.ls && runs[0][2] !== -1) {                         // line begins inside a comment that started above
      const f = lines[runs[0][2]];
      text = (code.slice(f.ls, f.le).match(/^[ \t]*/) || [''])[0];
    }
    for (let i = 0; i < segs.length; i++) {
      let seg = segs[i];
      if (i === 0) { text += seg; continue; }
      if (seg.trim() === '') { text = text.replace(/\s+$/, ''); seg = ''; }
      else if (text.trim() === '') seg = seg.replace(/^\s+/, '');
      else if (/\s$/.test(text)) seg = seg.replace(/^\s+/, '');
      else if (!/^\s/.test(seg)) text += ' ';
      text += seg;
    }
    out.push({ text, term, prot: false, gap });
    gap = false;
  }
  // blank lines: drop leading ones left by a removal at the top, squeeze 3+ next to a removal down to 2
  const isBlank = (o) => o.text.trim() === '' && !o.prot;
  const keep = out.map(() => true);
  if (out.length && out[0].gap) {
    for (let i = 0; i < out.length && isBlank(out[i]); i++) keep[i] = false;
  }
  for (let i = 0; i < out.length;) {
    if (!isBlank(out[i])) { i++; continue; }
    let j = i;
    let touched = out[i].gap;
    while (j + 1 < out.length && isBlank(out[j + 1])) { j++; touched = touched || out[j].gap; }
    if (j + 1 < out.length && out[j + 1].gap) touched = true;
    if (touched && j - i + 1 >= 3) for (let q = i + 2; q <= j; q++) keep[q] = false;
    i = j + 1;
  }
  let res = '';
  for (let i = 0; i < out.length; i++) if (keep[i]) res += out[i].text + out[i].term;
  return res;
}

function strip(job) {
  const code = job.code;
  const keepRes = (job.keep || []).map((k) => (typeof k === 'string'
    ? { re: new RegExp(k), label: k }
    : { re: new RegExp(k.src, (k.flags || '').includes('i') ? 'iu' : 'u'), label: k.label || k.src }));
  const keptBy = {};
  const tally = (label) => { keptBy[label] = (keptBy[label] || 0) + 1; };
  let tried = tryParse(code, !!job.module);
  if (tried.error && !job.module) tried = tryParse(code, true);
  if (tried.error) return { ok: false, reason: 'acorn cannot parse it: ' + tried.error };
  const { parsed, module } = tried;
  const lines = lineIndex(code);
  const spans = [];
  let keptCount = 0;
  const commentLines = new Set();
  for (const c of parsed.comments) {
    const src = code.slice(c.start, c.end);
    const hashbang = c.start === 0 && src.startsWith('#!');
    let why = hashbang ? 'hashbang' : null;
    if (!why) { const r = ALWAYS_KEEP.find((x) => x.test(src)); if (r) why = 'js banner / tool directive ' + r.toString(); }
    if (!why) { const r = keepRes.find((x) => x.re.test(src)); if (r) why = r.label; }
    if (why) { keptCount++; tally(why); continue; }
    spans.push([c.start, c.end]);
    const a = lineOf(lines, c.start), b = lineOf(lines, Math.max(c.start, c.end - 1));
    for (let k = a; k <= b; k++) commentLines.add(k);
  }
  if (!spans.length) return { ok: true, out: code, removed: 0, keptCount, commentLines: 0, wholeLines: 0, keptBy };
  // lines inside a token (template text, a string continued over lines) or a kept comment must keep their blank lines
  const prot = new Set();
  const protect = (s, e) => {
    const a = lineOf(lines, s), b = lineOf(lines, Math.max(s, e - 1));
    for (let k = a + 1; k <= b; k++) prot.add(k);
  };
  for (const t of parsed.tokens) if (t.end - t.start > 1) protect(t.start, t.end);
  for (const c of parsed.comments) if (!spans.some(([s]) => s === c.start)) protect(c.start, c.end);
  const out = editText(code, spans, prot);
  let after;
  try {
    after = parse(out, module);
  } catch (e) {
    return { ok: false, reason: 'the stripped text does not parse: ' + String(e && e.message) };
  }
  const t1 = tokenSig(code, parsed.tokens);
  const t2 = tokenSig(out, after.tokens);
  if (t1.length !== t2.length) return { ok: false, reason: 'token count differs (' + t1.length + ' vs ' + t2.length + ')' };
  for (let i = 0; i < t1.length; i++) {
    if (t1[i] !== t2[i]) return { ok: false, reason: 'token ' + i + ' differs: ' + JSON.stringify(t1[i]) + ' vs ' + JSON.stringify(t2[i]) };
  }
  if (astSig(parsed.ast) !== astSig(after.ast)) return { ok: false, reason: 'the AST differs (automatic semicolon insertion?)' };
  if (after.comments.length !== keptCount) return { ok: false, reason: 'comment count after stripping (' + after.comments.length + ') is not the kept count (' + keptCount + ')' };
  const wholeLines = lines.length - lineIndex(out).length;
  return { ok: true, out, removed: spans.length, keptCount, commentLines: commentLines.size, wholeLines, keptBy };
}

let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', (d) => { input += d; });
process.stdin.on('end', () => {
  let jobs;
  try {
    jobs = JSON.parse(input).jobs;
  } catch (e) {
    process.stderr.write('strip_comments_js: bad input: ' + e.message + '\n');
    process.exit(2);
  }
  const results = jobs.map((j) => {
    try {
      return strip(j);
    } catch (e) {
      return { ok: false, reason: 'internal error: ' + String(e && e.message) };
    }
  });
  process.stdout.write(JSON.stringify({ results }));
});
