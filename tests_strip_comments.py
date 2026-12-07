"""Tests for scripts/strip_comments.py (and its node helper): what goes, what stays, and that a file whose proof
fails is left as it was.

    python3 tests_strip_comments.py

The JavaScript / HTML-script cases need node + acorn; without them they are reported as SKIP and the rest still runs.
"""
import importlib.util
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("strip_comments", HERE / "scripts" / "strip_comments.py")
sc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc)

passed = failed = skipped = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def skip(name, why):
    global skipped
    skipped += 1
    print(f"  SKIP  {name}  ({why})")


def py(src, keep=()):
    return sc.strip_python(src, sc.compile_keep(list(keep)))[0]


def css(src, keep=()):
    return sc.strip_css(src, sc.compile_keep(list(keep)))[0]


print("1. Python")
src = (
    "#!/usr/bin/env python3\n"
    "# -*- coding: utf-8 -*-\n"
    '"""Module docstring stays."""\n'
    "# a plain comment\n"
    "import os  # trailing comment\n"
    "x = '# not a comment'\n"
    'y = f"{x} # also not a comment {len(\'#\')}"\n'
    "z = 1  # noqa: E501\n"
    "w = []  # type: list\n"
    "if x:  # pragma: no cover\n"
    "    pass\n"
    "def f():\n"
    '    """Function docstring stays (argparse and __doc__ read these)."""\n'
    "    # inside\n"
    "    return 1\n"
)
out = py(src)
check("the shebang stays", out.startswith("#!/usr/bin/env python3\n"))
check("the encoding line stays", "# -*- coding: utf-8 -*-" in out)
check("docstrings stay", '"""Module docstring stays."""' in out and "Function docstring stays" in out)
check("plain and trailing comments go", "a plain comment" not in out and "trailing comment" not in out and "# inside" not in out)
check("a line that held only a comment goes whole", "\n\n    return 1" not in out and "    return 1" in out)
check("'#' inside a string stays", "x = '# not a comment'" in out)
check("'#' inside an f-string stays", "# also not a comment" in out and "len('#')" in out)
check("directives stay (noqa, type:, pragma)", "# noqa: E501" in out and "# type: list" in out and "# pragma: no cover" in out)
check("the code after a trailing comment is unchanged", "import os\n" in out)
check("http:// in a string is not a comment", "http://x" in py("u = 'http://x'  # gone\n") and "gone" not in py("u = 'http://x'  # gone\n"))

blank = "a = 1\n\n\n# one\n# two\n\n\nb = 2\n"
check("3+ blank lines left by a removal shrink to 2", py(blank) == "a = 1\n\n\nb = 2\n", repr(py(blank)))
inner = 's = """\n\n\n\n# kept: inside a string\n"""\n# gone\n'
check("blank lines and '#' inside a triple-quoted string are untouched", py(inner) == 's = """\n\n\n\n# kept: inside a string\n"""\n')
check("a keep pattern keeps a comment", "# NEVER log the token" in py("x = 1  # NEVER log the token\n# plain\n", [r"/never|token/i"]))
check("…and only that one", "# plain" not in py("x = 1  # NEVER log the token\n# plain\n", [r"/never|token/i"]))

print("2. A file that fails its proof is left untouched")
d = Path(tempfile.mkdtemp(prefix="strip-test-"))
try:
    (d / "scripts").mkdir()
    f = d / "bad.py"
    original = "x = 1  # a comment\n"
    f.write_text(original)
    real = sc.edit_lines
    sc.edit_lines = lambda text, spans, prot=frozenset(): ("x = 2\n", 1)       # a broken editor: changes the code
    try:
        try:
            sc.strip_python(original, [])
            check("a changed AST raises Skip", False, "no Skip")
        except sc.Skip as e:
            check("a changed AST raises Skip", "ast.dump differs" in str(e), str(e))
        res = sc.process(f, "bad.py", "py", {"py": [], "js": [], "css": [], "files": []})
        check("process() reports the file as skipped with the reason", res["status"] == "skipped" and "ast" in res["reason"], res)
        sc.main(["--write", "--keep-file", "", str(f)])
        check("--write leaves the file byte-identical", f.read_text() == original)
    finally:
        sc.edit_lines = real
    sc.main(["--write", "--keep-file", "", str(f)])
    check("with the real editor --write strips it", f.read_text() == "x = 1\n", repr(f.read_text()))
    g = d / "broken.py"
    g.write_text("def (:\n  # c\n")
    res = sc.process(g, "broken.py", "py", {"py": [], "js": [], "css": [], "files": []})
    check("a file that does not parse is skipped, not changed", res["status"] == "skipped", res)
finally:
    shutil.rmtree(d, ignore_errors=True)

print("3. keep file and file selection")
d = Path(tempfile.mkdtemp(prefix="strip-test-"))
try:
    k = d / "keep"
    k.write_text("# comment line\nfile:secret_mod.py\nfile:connectors/*.py\n[py]\n/never/i\n[js]\n^// KEEP\n")
    ks = sc.read_keep_file(str(k))
    check("file: lines are globs", ks["files"] == ["secret_mod.py", "connectors/*.py"], ks)
    check("sections split the patterns", ks["py"] == ["/never/i"] and ks["js"] == ["^// KEEP"] and ks["css"] == [], ks)
    check("a keep-file glob matches", sc.keep_file_glob("connectors/secrets.py", ks["files"]) == "connectors/*.py")
    check("tests are recognised", sc.is_test("tests_foo.py") and sc.is_test("web/tests_x.js") and not sc.is_test("contest_x.py"))
    check("vendored paths are recognised", sc.vendored("web/vendor/x.js") and sc.vendored("web/a.min.js") and not sc.vendored("web/a.js"))
    default = sc.read_keep_file(str(sc.DEFAULT_KEEP_FILE))
    check("the default keep file skips the security modules",
          all(sc.keep_file_glob(x, default["files"]) for x in ("frame_link.py", "connectors/secrets.py", "a2a_reply.py")))
    check("the default keep file keeps security words in every language",
          all(any(sc.make_rule(r)["re"].search(s) for r in default[lang])
              for lang in ("py", "js", "css") for s in ("# do not log this", "// 不要刪", "/* Copyright 2026 */", "# SPDX-License-Identifier: MIT")))
    long = d / "long.py"
    long.write_text("x = '" + "a" * 2100 + "'  # c\n")
    res = sc.process(long, "long.py", "py", {"py": [], "js": [], "css": [], "files": []})
    check("a file with a line over 2000 characters is skipped as minified", res["status"] == "skipped" and "minified" in res["reason"], res)
finally:
    shutil.rmtree(d, ignore_errors=True)

print("4. CSS")
c = "a { background: url(//cdn.example/x.png); }  /* gone */\nb::after { content: \"/* not a comment */\"; }\n/* gone too */\nc { color: red; }\n"
out = css(c)
check("url(//x) is not a comment", "url(//cdn.example/x.png)" in out)
check("/* */ inside a string stays", '"/* not a comment */"' in out)
check("real comments go", "gone" not in out)
check("/*! banners stay", "/*! keep me */" in css("/*! keep me */\na{}\n"))
check("a comment fused between two tokens (a/**/b) stays", "a/**/b" in css("x { margin: a/**/b; }\n"))
try:
    sc.strip_css("a { /* never closed\n", [])
    check("an unterminated comment is a Skip", False)
except sc.Skip:
    check("an unterminated comment is a Skip", True)

print("5. JavaScript (node + acorn)")
ok, msg = sc.js_available()
if not ok:
    skip("JavaScript cases", msg.splitlines()[0] if msg else "node or acorn missing")
else:
    def js(src, keep=()):
        return sc.strip_js(src, list(keep))[0]
    out = js("const re = /https?:\\/\\/x/g; // gone\nconst s = 'http://x'; /* gone */\n")
    check("a regex literal containing // stays", "/https?:\\/\\/x/g" in out)
    check("http:// in a string stays", "'http://x'" in out)
    check("the comments go", "gone" not in out)
    out = js("const t = `a /* not */ b // not\n${1 /* gone */}`;\n")
    check("/* */ and // inside a template literal stay", "`a /* not */ b // not\n" in out and "gone" not in out, repr(out))
    out = js("let a = b/* x */+c; let d = typeof/* y */e;\n")
    check("a block comment between two tokens on one line leaves a space", "b +c" in out and "typeof e" in out, repr(out))
    out = js("function f() {\n  return /*\n  */ 1;\n}\n")
    check("a multi-line comment after return keeps the line break (ASI unchanged)", "return\n" in out.replace(" \n", "\n"), repr(out))
    out = js("/*! banner */\n// eslint-disable-next-line\nx();\n//# sourceMappingURL=x.map\n// @ts-check\n/** @license MIT */\n")
    check("banners, eslint-, sourceMappingURL, @ts- and @license stay",
          all(s in out for s in ("/*! banner */", "// eslint-disable", "//# sourceMappingURL", "// @ts-check", "@license")))
    check("a JS keep pattern keeps a comment", "// KEEP me" in js("// KEEP me\n// drop\nx();\n", ["^// KEEP"]))
    try:
        sc.strip_js("this is not ( javascript\n", [])
        check("unparseable JS is a Skip", False)
    except sc.Skip as e:
        check("unparseable JS is a Skip", "parse" in str(e), str(e))

    print("6. HTML")
    page = ('<!doctype html>\n<!-- an HTML comment stays -->\n<script src="x.js">// untouched</script>\n'
            '<style>\n/* gone */\na { color: red; }\n</style>\n<script>\n// gone\nvar a = 1; /* gone */\n</script>\n'
            '<script type="text/template">// not JS {{ x }}</script>\n')
    new, st, notes = sc.strip_html(page, [], [])
    check("HTML comments stay", "<!-- an HTML comment stays -->" in new)
    check("<script src> is untouched", '<script src="x.js">// untouched</script>' in new)
    check("<style> and inline <script> comments go", "gone" not in new, repr(new))
    check("a non-JS script type is untouched and noted", "// not JS {{ x }}" in new and any("text/template" in n for n in notes))
    new, st, notes = sc.strip_html("<script>\nvar a = {{ x }}; // c\n</script>\n", [], [])
    check("a script acorn cannot parse is left as it was and noted", "// c" in new and any("left untouched" in n for n in notes), notes)

print(f"\nResults: {passed} passed, {failed} failed, {skipped} skipped")
sys.exit(1 if failed else 0)
