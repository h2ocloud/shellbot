#!/usr/bin/env python3
"""Remove comments from ShellBot's source files without changing what they do.

    python3 scripts/strip_comments.py --check [paths...]    dry run: what would go, what is skipped and why (exit 0)
    python3 scripts/strip_comments.py --write [paths...]    apply
    options: --include-tests  --exclude GLOB  --keep-pattern REGEX  --keep-file FILE  --report FILE.md  --require-js

With no paths: every tracked `*.py` (not tests) plus the `*.js` / `*.css` / `*.html` under `web/`.

What is handled
  *.py    tokenize finds the COMMENT tokens. The shebang, the encoding line and directive comments (noqa, type:, pragma,
          pylint:, fmt:, nosec ...) stay; docstrings are strings, not comments, and stay.
  *.js    scripts/strip_comments_js.js (node + acorn). Banners (/*!, @license), eslint-, @ts- and source-map comments stay.
  *.css   a small state machine that respects strings, escapes and url(...).
  *.html  only the bodies of `<script>` blocks without `src` (as JS) and of `<style>` blocks (as CSS). HTML comments stay.

Safety: every file is proven before it is written, and a file that fails any proof is left untouched and reported.
  Python  ast.dump equal, the token stream (minus comments and NL) equal, and the result compiles.
  JS      parses, token stream (type + source) equal, AST (positions dropped) equal.
  CSS     the text with all comments removed is equal with whitespace runs collapsed; a second, regex based scanner must
          find the same comments as the state machine.
  HTML    each processed block passes its proof, and the text outside the processed blocks is byte-identical.

Never touched: json, md, sh, qa-shots/, vendored or minified files (a line over 2000 characters, a vendor / lib /
node_modules folder, *.min.*), tests (unless --include-tests) and anything matched by --exclude.

Keep list: scripts/strip_comments.keep (one regex per line, [py] [js] [css] [all] sections) plus --keep-pattern. A pattern
is searched in the comment as written, delimiters included ("# foo", "// foo", "/* foo */"). JS patterns run in node, so
write them in the common subset of Python re and JavaScript RegExp.
"""
import argparse
import ast
import bisect
import fnmatch
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tokenize
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
JS_HELPER = HERE / "strip_comments_js.js"
DEFAULT_KEEP_FILE = HERE / "strip_comments.keep"
LONG_LINE = 2000
SELF_FILES = {"scripts/strip_comments.py", "scripts/strip_comments_js.js", "tests_strip_comments.py"}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "qa-shots", ".idea", ".pytest_cache"}
TERM_RE = re.compile(r"\r\n|\r|\n")

# Python comments that are directives for a tool. Searched at the start of the comment, or after another '#'.
PY_DIRECTIVE = re.compile(
    r"(?:^#|\s#)\s*(?:noqa|nosec|type:|pragma\b|pylint:|fmt:|isort:|mypy:|pyright:|flake8:|ruff:|yapf:)", re.I)
PY_CODING = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+")


class Skip(Exception):
    """A file (or block) that is left as it is, with the reason."""


# --------------------------------------------------------------------------------------------- shared line editor

def edit_lines(text, spans, protected_lines=frozenset()):
    """Delete the comment `spans` ((start, end), sorted, disjoint) from text.

    A line left with only whitespace is dropped whole; otherwise only the comment goes, with the whitespace before it
    when it ends the line. A multi-line comment that joined two lines of code leaves the line break. Leading blank
    lines left by a removal at the top go; 3 or more blank lines next to a removal shrink to 2 (never inside
    `protected_lines`, the 0-based lines that sit inside a string). Returns (new_text, whole_lines_dropped)."""
    lines, ls = [], 0
    for m in TERM_RE.finditer(text):
        lines.append((ls, m.start(), m.end()))
        ls = m.end()
    lines.append((ls, len(text), len(text)))
    starts = [x[0] for x in lines]
    per_line = {}
    for s, e in spans:
        a = bisect.bisect_right(starts, s) - 1
        b = bisect.bisect_right(starts, max(s, e - 1)) - 1
        for k in range(a, b + 1):
            per_line.setdefault(k, []).append((max(s, lines[k][0]), min(e, lines[k][1]), -1 if k == a else a))
    out = []                                  # [text, term, protected, gap_before]
    gap = False
    dropped = 0
    for k, (ls, le, te) in enumerate(lines):
        term = text[le:te]
        runs = per_line.get(k)
        if not runs:
            out.append([text[ls:le], term, k in protected_lines, gap])
            gap = False
            continue
        segs, at = [], ls
        for s, e, _ in runs:
            segs.append(text[at:s])
            at = e
        segs.append(text[at:le])
        if all(not x.strip() for x in segs):
            gap = True
            dropped += 1
            continue
        line = ""
        if runs[0][0] == ls and runs[0][2] != -1:          # the line starts inside a comment begun above
            f = lines[runs[0][2]]
            line = re.match(r"[ \t]*", text[f[0]:f[1]]).group()
        for i, seg in enumerate(segs):
            if i == 0:
                line += seg
                continue
            if not seg.strip():
                line, seg = line.rstrip(), ""
            elif not line.strip():
                seg = seg.lstrip()
            elif line[-1].isspace():
                seg = seg.lstrip()
            elif not seg[0].isspace():
                line += " "
            line += seg
        out.append([line, term, False, gap])
        gap = False
    blank = [(not o[0].strip()) and not o[2] for o in out]
    keep = [True] * len(out)
    if out and out[0][3]:
        i = 0
        while i < len(out) and blank[i]:
            keep[i] = False
            i += 1
    i = 0
    while i < len(out):
        if not blank[i]:
            i += 1
            continue
        j, touched = i, out[i][3]
        while j + 1 < len(out) and blank[j + 1]:
            j += 1
            touched = touched or out[j][3]
        if j + 1 < len(out) and out[j + 1][3]:
            touched = True
        if touched and j - i + 1 >= 3:
            for q in range(i + 2, j + 1):
                keep[q] = False
        i = j + 1
    return "".join(o[0] + o[1] for o, k in zip(out, keep) if k), dropped


def make_rule(line):
    """A keep-list line -> {label, src, flags, re}. `/pattern/i` sets a flag (only `i`); anything else is the pattern."""
    m = re.fullmatch(r"/(.*)/(i?)", line, re.S)
    src, flags = (m.group(1), m.group(2)) if m else (line, "")
    try:
        rx = re.compile(src, re.I if "i" in flags else 0)
    except re.error as e:
        sys.exit(f"strip_comments: bad keep pattern {line!r}: {e}")
    return dict(label=line, src=src, flags=flags, re=rx)


def match_rule(rules, s):
    for r in rules:
        if r["re"].search(s):
            return r["label"]
    return None


def compile_keep(lines):
    """Keep-list lines -> rules (see make_rule)."""
    return [make_rule(x) for x in lines]


def js_rules(lines):
    """Keep-list lines -> the plain {src, flags, label} the node helper turns into RegExp objects."""
    return [dict(src=r["src"], flags=r["flags"], label=r["label"]) for r in compile_keep(lines)]


def tally(stats, label):
    stats.setdefault("kept_by", {})
    stats["kept_by"][label] = stats["kept_by"].get(label, 0) + 1


def count_lines(text, spans):
    starts = [0] + [m.end() for m in TERM_RE.finditer(text)]
    seen = set()
    for s, e in spans:
        seen.update(range(bisect.bisect_right(starts, s) - 1, bisect.bisect_right(starts, max(s, e - 1))))
    return len(seen)


# --------------------------------------------------------------------------------------------------------- Python

def strip_python(text, keep_res):
    """-> (new_text, stats). Raises Skip when a proof fails."""
    lines, rows = [], io.StringIO(text, newline="")
    for ln in iter(rows.readline, ""):
        lines.append(ln)
    offsets, at = [], 0
    for ln in lines:
        offsets.append(at)
        at += len(ln)
    pos = iter(lines)

    def readline():
        return next(pos, "")

    try:
        toks = list(tokenize.generate_tokens(readline))
    except (tokenize.TokenError, SyntaxError) as e:
        raise Skip(f"does not tokenize: {e}")
    spans, kept, protected, kstat = [], 0, set(), {}
    for t in toks:
        if t.type == tokenize.STRING or t.type == getattr(tokenize, "FSTRING_MIDDLE", -1):
            if t.end[0] > t.start[0]:
                protected.update(range(t.start[0], t.end[0]))            # 0-based rows start+1 .. end
        if t.type != tokenize.COMMENT:
            continue
        row, col = t.start
        s = t.string
        why = ("shebang" if row == 1 and s.startswith("#!") else
               "encoding line" if row <= 2 and PY_CODING.match(lines[row - 1]) else
               "tool directive (noqa, type:, pragma, pylint:, fmt: ...)" if PY_DIRECTIVE.search(s) else
               match_rule(keep_res, s))
        if why:
            kept += 1
            tally(kstat, why)
            continue
        a = offsets[row - 1] + col
        spans.append((a, a + len(s)))
    if not spans:
        return text, dict(removed=0, kept=kept, comment_lines=0, whole_lines=0, **kstat)
    new, dropped = edit_lines(text, spans, protected)
    try:
        t1, t2 = ast.parse(text), ast.parse(new)
    except SyntaxError as e:
        raise Skip(f"the stripped text does not parse: {e}")
    if ast.dump(t1) != ast.dump(t2):
        raise Skip("ast.dump differs after stripping")
    try:
        compile(new, "<stripped>", "exec", dont_inherit=True)
    except (SyntaxError, ValueError) as e:
        raise Skip(f"the stripped text does not compile: {e}")
    try:
        toks2 = list(tokenize.generate_tokens(io.StringIO(new, newline="").readline))
    except (tokenize.TokenError, SyntaxError) as e:
        raise Skip(f"the stripped text does not tokenize: {e}")
    sig = lambda ts: [(t.type, t.string) for t in ts if t.type not in (tokenize.COMMENT, tokenize.NL)]  # noqa: E731
    if sig(toks) != sig(toks2):
        raise Skip("token stream differs after stripping")
    if sum(1 for t in toks2 if t.type == tokenize.COMMENT) != kept:
        raise Skip("comment count after stripping is not the kept count")
    return new, dict(removed=len(spans), kept=kept, comment_lines=count_lines(text, spans), whole_lines=dropped, **kstat)


# ----------------------------------------------------------------------------------------------------------- CSS

_URL_BOUNDARY = re.compile(r"[A-Za-z0-9_\-\\\u0080-\U0010ffff]")


def css_scan(text):
    """Comment spans of a CSS text. Raises ValueError for an unterminated comment."""
    i, n, spans = 0, len(text), []
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
        elif c == "/" and text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                raise ValueError("unterminated comment")
            spans.append((i, j + 2))
            i = j + 2
        elif c in "\"'":
            i += 1
            while i < n:
                d = text[i]
                if d == "\\":
                    i += 2
                    continue
                if d == c:
                    i += 1
                    break
                if d in "\n\r\f":
                    break
                i += 1
        elif c in "uU" and text[i:i + 4].lower() == "url(" and not (i and _URL_BOUNDARY.match(text[i - 1])):
            k = i + 4
            while k < n and text[k] in " \t\r\n\f":
                k += 1
            if k < n and text[k] in "\"'":
                i = k                                 # url("...") : the string is scanned as a string
            else:                                     # unquoted: runs to the ')', no comments inside
                while k < n and text[k] != ")":
                    k += 2 if text[k] == "\\" else 1
                i = k + 1
        else:
            i += 1
    return spans


_CSS_RE = re.compile(
    r"""(?P<c>/\*.*?\*/)|\\.|"(?:\\.|[^"\\\n\r\f])*"?|'(?:\\.|[^'\\\n\r\f])*'?"""
    r"""|(?<![\w\-\\\u0080-\U0010ffff])[uU][rR][lL]\((?!\s*["'])(?:\\.|[^)\\])*\)?""", re.S)


def css_scan_regex(text):
    """An independent, regex based scan used to cross-check css_scan."""
    return [m.span() for m in _CSS_RE.finditer(text) if m.group("c") is not None]


def _without(text, spans):
    parts, at = [], 0
    for s, e in spans:
        parts.append(text[at:s])
        at = e
    parts.append(text[at:])
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def strip_css(text, keep_res):
    try:
        spans = css_scan(text)
    except ValueError as e:
        raise Skip(str(e))
    if spans != css_scan_regex(text):
        raise Skip("the two CSS scanners disagree on where the comments are")
    drop, kept, fused, kstat = [], 0, 0, {}
    for s, e in spans:
        src = text[s:e]
        before, after = text[s - 1:s], text[e:e + 1]
        why = "css /*! banner" if src.startswith("/*!") else match_rule(keep_res, src)
        if why:
            kept += 1
            tally(kstat, why)
        elif before and after and not before.isspace() and not after.isspace() and before not in "{};," \
                and after not in "{};,":
            kept += 1
            fused += 1                                  # a/**/b: whitespace would change what it means
            tally(kstat, "css comment between two tokens (a/**/b)")
        else:
            drop.append((s, e))
    if not drop:
        return text, dict(removed=0, kept=kept, comment_lines=0, whole_lines=0, fused=fused, **kstat)
    new, dropped = edit_lines(text, drop)
    try:
        spans2 = css_scan(new)
    except ValueError as e:
        raise Skip(f"the stripped text does not scan: {e}")
    if _without(text, spans) != _without(new, spans2):
        raise Skip("the non-comment text differs after stripping")
    if len(spans2) != kept or spans2 != css_scan_regex(new):
        raise Skip("comments left after stripping are not exactly the kept ones")
    return new, dict(removed=len(drop), kept=kept, comment_lines=count_lines(text, drop), whole_lines=dropped, fused=fused, **kstat)


# ------------------------------------------------------------------------------------------------------------ JS

_js_state = {}


def js_available():
    if "ok" not in _js_state:
        try:
            r = subprocess.run(["node", str(JS_HELPER), "--check"], capture_output=True, text=True, timeout=60)
            _js_state["ok"] = r.returncode == 0
            _js_state["msg"] = (r.stdout.strip() if r.returncode == 0 else r.stderr.strip())
        except (OSError, subprocess.SubprocessError) as e:
            _js_state["ok"] = False
            _js_state["msg"] = f"node is not available: {e}"
    return _js_state["ok"], _js_state["msg"]


def run_js(jobs):
    """jobs: [{code, module, keep}] -> [result dict]. Raises Skip when node or acorn is missing."""
    ok, msg = js_available()
    if not ok:
        raise Skip("JavaScript needs node + acorn: " + (msg.splitlines()[0] if msg else "unavailable"))
    r = subprocess.run(["node", str(JS_HELPER)], input=json.dumps({"jobs": jobs}), capture_output=True, text=True,
                       encoding="utf-8", timeout=600)
    if r.returncode != 0:
        raise Skip("strip_comments_js.js failed: " + r.stderr.strip()[:300])
    return json.loads(r.stdout)["results"]


def strip_js(text, js_keep, module=False):
    res = run_js([dict(code=text, module=module, keep=js_rules(js_keep))])[0]
    if not res["ok"]:
        raise Skip(res["reason"])
    return res["out"], js_stats(res)


def js_stats(res):
    return dict(removed=res["removed"], kept=res["keptCount"], comment_lines=res["commentLines"],
                whole_lines=res["wholeLines"], kept_by=dict(res.get("keptBy", {})))


# ---------------------------------------------------------------------------------------------------------- HTML

_HTML_TOK = re.compile(r"<!--|<script\b|<style\b", re.I)
_JS_TYPES = {"", "text/javascript", "application/javascript", "application/x-javascript", "text/ecmascript",
             "application/ecmascript", "module"}
_ATTR = re.compile(r"""([^\s"'<>/=]+)(?:\s*=\s*("[^"]*"|'[^']*'|[^\s"'>]+))?""")


def html_blocks(text):
    """-> [(tag, attrs dict, body_start, body_end)] for every <script> / <style> element, found sequentially (a tag
    inside an HTML comment or inside another block's body is not a block)."""
    blocks, pos = [], 0
    while True:
        m = _HTML_TOK.search(text, pos)
        if not m:
            return blocks
        if m.group().startswith("<!--"):
            j = text.find("-->", m.end())
            if j < 0:
                raise Skip("unterminated HTML comment")
            pos = j + 3
            continue
        tag = m.group()[1:].lower()
        j, quote = m.end(), None
        while j < len(text):
            ch = text[j]
            if quote:
                if ch == quote:
                    quote = None
            elif ch in "\"'":
                quote = ch
            elif ch == ">":
                break
            j += 1
        else:
            raise Skip(f"unterminated <{tag}> tag")
        attrs = {a.group(1).lower(): (a.group(2) or "").strip("\"'") for a in _ATTR.finditer(text[m.end():j])}
        e = re.compile(r"</" + tag + r"[\s/>]", re.I).search(text, j + 1)
        if not e:
            raise Skip(f"unterminated <{tag}> element")
        blocks.append((tag, attrs, j + 1, e.start()))
        pos = e.start()


def strip_html(text, js_keep, css_keep):
    """-> (new_text, stats, notes). Blocks that cannot be processed are listed in notes and left as they are."""
    blocks = html_blocks(text)
    notes, jobs, plan = [], [], []
    stats = dict(removed=0, kept=0, comment_lines=0, whole_lines=0, blocks_done=0, blocks_skipped=0)
    for n, (tag, attrs, a, b) in enumerate(blocks, 1):
        body = text[a:b]
        label = f"<{tag}> #{n} (offset {a})"
        if not body.strip():
            continue
        if tag == "script":
            if "src" in attrs:
                notes.append(f"{label}: external script (src), untouched")
                continue
            if attrs.get("type", "").lower() not in _JS_TYPES:
                notes.append(f"{label}: type={attrs['type']!r} is not JavaScript, untouched")
                stats["blocks_skipped"] += 1
                continue
        elif attrs.get("type", "text/css").lower() not in ("", "text/css"):
            notes.append(f"{label}: type={attrs['type']!r} is not CSS, untouched")
            stats["blocks_skipped"] += 1
            continue
        if "<!--" in body:
            notes.append(f"{label}: contains '<!--' (HTML parsing rules differ inside a script), untouched")
            stats["blocks_skipped"] += 1
            continue
        plan.append((a, b, tag, label, attrs.get("type", "").lower() == "module"))
    js_results = {}
    js_idx = [i for i, p in enumerate(plan) if p[2] == "script"]
    if js_idx:
        try:
            rs = run_js([dict(code=text[plan[i][0]:plan[i][1]], module=plan[i][4], keep=js_rules(js_keep)) for i in js_idx])
            js_results = dict(zip(js_idx, rs))
        except Skip as e:
            for i in js_idx:
                js_results[i] = dict(ok=False, reason=str(e))
    pieces, at = [], 0
    for i, (a, b, tag, label, module) in enumerate(plan):
        body = text[a:b]
        try:
            if tag == "script":
                r = js_results[i]
                if not r["ok"]:
                    raise Skip(r["reason"])
                new, st = r["out"], js_stats(r)
            else:
                new, st = strip_css(body, css_keep)
        except Skip as e:
            notes.append(f"{label}: left untouched: {e}")
            stats["blocks_skipped"] += 1
            continue
        stats["blocks_done"] += 1
        for k in ("removed", "kept", "comment_lines", "whole_lines"):
            stats[k] += st[k]
        for lab, n in st.get("kept_by", {}).items():
            stats.setdefault("kept_by", {})
            stats["kept_by"][lab] = stats["kept_by"].get(lab, 0) + n
        pieces.append(text[at:a])
        pieces.append(new)
        at = b
    pieces.append(text[at:])
    new_text = "".join(pieces)
    if new_text != text:
        # the HTML outside the processed bodies must be byte-identical
        nb = html_blocks(new_text)
        if [(t, a) for t, a, _, _ in blocks] != [(t, a) for t, a, _, _ in nb]:
            if len(blocks) != len(nb) or [t for t, *_ in blocks] != [t for t, *_ in nb]:
                raise Skip("the set of <script>/<style> blocks changed")
        outside = lambda src, bl: [src[x:y] for x, y in zip([0] + [b[3] for b in bl], [b[2] for b in bl] + [len(src)])]  # noqa: E731
        if outside(text, blocks) != outside(new_text, nb):
            raise Skip("text outside the script/style bodies changed")
    return new_text, stats, notes


# --------------------------------------------------------------------------------------------------- file handling

def read_keep_file(path):
    """-> {"py": [...], "js": [...], "css": [...], "files": [...]}.

    `file:GLOB` lines name files that are skipped entirely (whatever section they are in); other lines are comment
    regexes for the current section ([py] [js] [css] [all], default all). Blank lines and lines starting with '#' are
    ignored, so a pattern that must start with '#' is written `[#]...`."""
    sections = {"py": [], "js": [], "css": [], "files": []}
    cur = ["py", "js", "css"]
    if not path:
        return sections
    if not Path(path).is_file():
        sys.exit(f"strip_comments: keep file not found: {path}")
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("file:"):
            sections["files"].append(line[5:].strip())
            continue
        m = re.fullmatch(r"\[(py|js|css|all)\]", line)
        if m:
            cur = ["py", "js", "css"] if m.group(1) == "all" else [m.group(1)]
            continue
        for k in cur:
            sections[k].append(line)
    return sections


def rel_of(path):
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return Path(path).as_posix()


def is_test(rel):
    name = rel.rsplit("/", 1)[-1]
    return bool(re.match(r"tests?_.*\.(py|js)$", name))


def vendored(rel):
    parts = [p.lower() for p in rel.split("/")]
    return any(p in ("vendor", "lib", "node_modules", "vendored", "third_party") for p in parts[:-1]) \
        or ".min." in parts[-1]


def default_files():
    try:
        r = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True)
        names = [x for x in r.stdout.decode("utf-8").split("\0") if x]
        return [ROOT / n for n in names if (ROOT / n).is_file()]
    except (OSError, subprocess.SubprocessError):
        return walk(ROOT)


def walk(d):
    out = []
    for dp, dn, fn in os.walk(d):
        dn[:] = sorted(x for x in dn if x not in SKIP_DIRS)
        out += [Path(dp) / f for f in sorted(fn)]
    return out


def collect(paths):
    """-> [(Path, explicit)]"""
    if not paths:
        return [(p, False) for p in default_files()]
    out = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            out += [(q, False) for q in walk(p)]
        elif p.is_file():
            out.append((p, True))
        else:
            print(f"strip_comments: no such path: {p}", file=sys.stderr)
    return out


def kind_of(rel):
    ext = rel.rsplit(".", 1)[-1].lower() if "." in rel.rsplit("/", 1)[-1] else ""
    return ext if ext in ("py", "js", "css", "html") else None


def process(path, rel, kind, keep):
    """-> dict(status, reason, stats, notes, new bytes). Never raises for a file that merely cannot be processed."""
    res = dict(rel=rel, kind=kind, status="skipped", reason="", stats={}, notes=[], new=None, old_bytes=0, new_bytes=0)
    try:
        raw = path.read_bytes()
    except OSError as e:
        res["reason"] = f"unreadable: {e}"
        return res
    res["old_bytes"] = len(raw)
    try:
        if kind == "py":
            enc = tokenize.detect_encoding(io.BytesIO(raw).readline)[0]
        else:
            enc = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        text = raw.decode(enc)
    except (SyntaxError, UnicodeDecodeError, LookupError) as e:
        res["reason"] = f"cannot decode: {e}"
        return res
    longest = max((len(x) for x in text.splitlines()), default=0)
    if longest > LONG_LINE:
        res["reason"] = f"vendored or minified (a line is {longest} characters)"
        return res
    try:
        notes = []
        if kind == "py":
            new, st = strip_python(text, compile_keep(keep["py"]))
        elif kind == "css":
            new, st = strip_css(text, compile_keep(keep["css"]))
        elif kind == "js":
            new, st = strip_js(text, keep["js"])
        else:
            new, st, notes = strip_html(text, keep["js"], compile_keep(keep["css"]))
    except Skip as e:
        res["reason"] = str(e)
        return res
    res["notes"] = notes
    res["stats"] = st
    new_raw = new.encode(enc)
    res["new_bytes"] = len(new_raw)
    res["status"] = "changed" if new_raw != raw else "unchanged"
    if new_raw != raw:
        res["new"] = new_raw
    return res


def write_atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".strip-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, path.stat().st_mode & 0o7777)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def keep_file_glob(rel, globs):
    for g in globs:
        if fnmatch.fnmatch(rel, g) or rel.startswith(g.rstrip("/") + "/"):
            return g
    return None


def select(files, args, keep_files=()):
    """Split into (to_process [(path, rel, kind)], skipped [(rel, reason)])."""
    todo, skipped = [], []
    for p, explicit in files:
        rel = rel_of(p)
        kind = kind_of(rel)
        if kind is None:
            continue
        if rel in SELF_FILES:
            continue
        parts = rel.split("/")
        if any(x in SKIP_DIRS for x in parts[:-1]):
            continue
        if not explicit and kind != "py" and "web" not in parts[:-1]:
            continue
        if not explicit and kind == "py" and parts[0] in ("docs",):
            continue
        if is_test(rel) and not args.include_tests:
            continue
        if any(fnmatch.fnmatch(rel, g) or rel.startswith(g.rstrip("/") + "/") for g in args.exclude):
            skipped.append((rel, "excluded (--exclude)"))
            continue
        if vendored(rel):
            skipped.append((rel, "vendored or minified (path)"))
            continue
        g = keep_file_glob(rel, keep_files)
        if g:
            skipped.append((rel, f"kept on purpose (keep file `file:{g}`)"))
            continue
        todo.append((p, rel, kind))
    return todo, skipped


def fmt_bytes(n):
    return f"{n:,}"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Remove comments without changing behaviour (see the module docstring).")
    ap.add_argument("paths", nargs="*")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="dry run (the default)")
    mode.add_argument("--write", action="store_true", help="apply")
    ap.add_argument("--include-tests", action="store_true")
    ap.add_argument("--exclude", action="append", default=[], metavar="GLOB")
    ap.add_argument("--keep-pattern", action="append", default=[], metavar="REGEX")
    ap.add_argument("--keep-file", default=str(DEFAULT_KEEP_FILE))
    ap.add_argument("--report", metavar="FILE.md")
    ap.add_argument("--require-js", action="store_true", help="exit 1 when node or acorn is missing")
    args = ap.parse_args(argv)

    keep = read_keep_file(args.keep_file)
    for k in ("py", "js", "css"):
        keep[k] = keep[k] + args.keep_pattern
    compile_keep(keep["py"] + keep["js"] + keep["css"])       # fail early on a bad pattern
    todo, skipped = select(collect(args.paths), args, keep["files"])
    js_ok, js_msg = js_available() if any(k in ("js", "html") for _, _, k in todo) else (True, "")
    if not js_ok:
        print(f"WARNING: {js_msg}\n         JavaScript and HTML files will be skipped.", file=sys.stderr)
        if args.require_js:
            return 1
    results = []
    for path, rel, kind in todo:
        r = process(path, rel, kind, keep)
        if r["status"] == "changed" and args.write:
            try:
                write_atomic(path, r["new"])
            except OSError as e:
                r["status"], r["reason"] = "skipped", f"write failed: {e}"
        results.append(r)

    verb = "removed" if args.write else "would remove"
    tot = {}
    for r in results:
        if r["status"] == "changed":
            st = r["stats"]
            print(f"{verb} {st['comment_lines']} comment lines / {fmt_bytes(r['old_bytes'] - r['new_bytes'])} bytes: {r['rel']}")
        for n in r["notes"]:
            print(f"  note {r['rel']}: {n}")
        t = tot.setdefault(r["kind"], dict(files=0, changed=0, skipped=0, lines=0, bytes=0, kept=0, removed=0))
        t["files"] += 1
        if r["status"] == "changed":
            t["changed"] += 1
            t["lines"] += r["stats"]["comment_lines"]
            t["bytes"] += r["old_bytes"] - r["new_bytes"]
            t["removed"] += r["stats"]["removed"]
        if r["status"] in ("changed", "unchanged"):
            t["kept"] += r["stats"].get("kept", 0)
        if r["status"] == "skipped":
            t["skipped"] += 1
    all_skipped = skipped + [(r["rel"], r["reason"]) for r in results if r["status"] == "skipped"]
    if all_skipped:
        print("\nskipped (left untouched):")
        for rel, why in all_skipped:
            print(f"  {rel}: {why}")
    print("\nsummary:")
    for k in sorted(tot):
        t = tot[k]
        print(f"  {k:5} files {t['files']:4}  {verb.split()[0] if args.write else 'would change'} {t['changed']:4}  "
              f"comments {t['removed']:5}  comment lines {t['lines']:6}  bytes {fmt_bytes(t['bytes']):>10}  "
              f"kept {t['kept']:5}  skipped {t['skipped']}")
    gl = sum(t["lines"] for t in tot.values())
    gb = sum(t["bytes"] for t in tot.values())
    print(f"  total {sum(t['files'] for t in tot.values()):4} files, {sum(t['changed'] for t in tot.values())} "
          f"{'changed' if args.write else 'would change'}, {gl} comment lines, {fmt_bytes(gb)} bytes, "
          f"{len(all_skipped)} skipped")
    if args.report:
        write_report(args.report, results, all_skipped, tot, args)
    return 0


def write_report(path, results, skipped, tot, args):
    L = ["# Strip comments run", "", f"mode: {'write' if args.write else 'check'}", "",
         "| type | files | changed | comments | comment lines | bytes | kept | skipped |", "|---|---|---|---|---|---|---|---|"]
    for k in sorted(tot):
        t = tot[k]
        L.append(f"| {k} | {t['files']} | {t['changed']} | {t['removed']} | {t['lines']} | {t['bytes']} | {t['kept']} | {t['skipped']} |")
    L += ["", "## Files", "", "| file | comment lines | bytes |", "|---|---|---|"]
    for r in results:
        if r["status"] == "changed":
            L.append(f"| {r['rel']} | {r['stats']['comment_lines']} | {r['old_bytes'] - r['new_bytes']} |")
    L += ["", "## Skipped", ""]
    L += [f"- `{rel}`: {why}" for rel, why in skipped] or ["- none"]
    L += ["", "## Kept on purpose", "",
          "Comments that stay, per rule: how many and in which files. Files skipped whole by a `file:` line of the keep",
          "file keep every comment and are listed first.", ""]
    whole = [rel for rel, why in skipped if why.startswith("kept on purpose")]
    if whole:
        L.append(f"- **keep file `file:` globs** ({len(whole)} files, all comments): " + ", ".join(f"`{x}`" for x in whole))
    by_rule = {}
    for r in results:
        if r["status"] not in ("changed", "unchanged"):
            continue
        for lab, n in r["stats"].get("kept_by", {}).items():
            c, files = by_rule.setdefault(lab, [0, {}])
            by_rule[lab][0] = c + n
            files[r["rel"]] = files.get(r["rel"], 0) + n
    for lab, (n, files) in sorted(by_rule.items(), key=lambda x: -x[1][0]):
        L.append(f"- `{lab}`: {n} comments in {len(files)} files: "
                 + ", ".join(f"`{f}` ({c})" for f, c in sorted(files.items())))
    if not whole and not by_rule:
        L.append("- none")
    notes = [(r["rel"], n) for r in results for n in r["notes"]]
    if notes:
        L += ["", "## Block notes (HTML)", ""] + [f"- `{rel}`: {n}" for rel, n in notes]
    Path(path).write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
