#!/usr/bin/env python3
"""sfctl runs on whatever `python3` a computer has, and a Mac without Homebrew has the system Python 3.9.

1. No file outside the tests has a `X | None` annotation that Python evaluates when the module loads (function
   arguments and returns, module- and class-level annotated names) without `from __future__ import annotations`:
   3.9 raises TypeError there (v0.76.0: `sfctl call plaud` failed in usage_labels.py). A file with a dataclass that
   tests load by path (bridge_telegram.py) quotes the annotation instead: with the future import, the dataclass looks
   its module up in sys.modules, where such a load is not.
2. When this computer has a Python older than 3.10 (`/usr/bin/python3` on a Mac), the modules `sfctl call` goes
   through are imported with it. Elsewhere this part is skipped and says so.

中文摘要：sfctl 會用電腦上的 python3 跑，沒裝 Homebrew 的 Mac 是系統的 3.9。1) 測試以外的檔案，載入時就會求值的型別註記不能用
`X | None`，除非檔頭有 `from __future__ import annotations`。2) 這台有 3.10 以前的 Python 時，用它實際載入 sfctl call 會經過的模組。
"""

import ast
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"ok   {name}")
    else:
        failed += 1
        print(f"FAIL {name} {detail}")


def has_or(node):
    return node is not None and any(isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr) for n in ast.walk(node))


def evaluated_or_annotations(tree):
    """Lines of `|` annotations 3.9 evaluates at load or def time (not those inside a function body)."""
    hits = []

    def visit(node, in_func):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                a = ch.args
                every = a.posonlyargs + a.args + a.kwonlyargs + [x for x in (a.vararg, a.kwarg) if x]
                hits.extend(arg.annotation.lineno for arg in every if has_or(arg.annotation))
                if has_or(ch.returns):
                    hits.append(ch.returns.lineno)
                visit(ch, True)
            elif isinstance(ch, ast.AnnAssign):
                if not in_func and has_or(ch.annotation):
                    hits.append(ch.lineno)
            elif isinstance(ch, ast.ClassDef):
                visit(ch, False)
            else:
                visit(ch, in_func)

    visit(tree, False)
    return sorted(set(hits))


def future_annotations(tree):
    return any(isinstance(n, ast.ImportFrom) and n.module == "__future__" and any(a.name == "annotations" for a in n.names)
               for n in tree.body)


# the scan itself, on a sample: it must see what 3.9 trips on, and leave alone what it does not
sample = ast.parse("x: int | None = None\n"
                   "def f(a: str | None, *b: int | str, **c: dict | None) -> list | None:\n"
                   "    y: int | None = 1\n"
                   "    return None\n"
                   "class K:\n"
                   "    z: str | None = None\n")
check("the scan finds argument, return, module and class annotations, not one in a function body",
      evaluated_or_annotations(sample) == [1, 2, 6], evaluated_or_annotations(sample))
check("the scan lets a file with the future import be", future_annotations(ast.parse("from __future__ import annotations\nx: int | None = 1\n")))

skip = {".venv", "node_modules", "qa-shots", ".git", "build"}
files = sorted(p for p in ROOT.rglob("*.py")
               if not (set(p.relative_to(ROOT).parts) & skip) and not p.name.startswith(("tests_", "test_")))
bad = []
for p in files:
    tree = ast.parse(p.read_text(encoding="utf-8"), str(p))
    if future_annotations(tree):
        continue
    lines = evaluated_or_annotations(tree)
    if lines:
        bad.append(f"{p.relative_to(ROOT)}:{','.join(map(str, lines))}")
check(f"no `X | Y` annotation 3.9 evaluates on load, outside the tests ({len(files)} files)", not bad, bad)

# a real old Python, where there is one
old = None
for cand in ("/usr/bin/python3", "python3.9"):
    try:
        out = subprocess.run([cand, "-c", "import sys; print(sys.version_info[:2] < (3, 10))"],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        continue
    if out.returncode == 0 and out.stdout.strip() == "True":
        old = cand
        break
if old is None:
    print("skip no Python older than 3.10 here: the import check runs where there is one (a Mac's /usr/bin/python3)")
else:
    mods = ["usage_labels", "usage_probe", "connectors.clis", "shellbot_mcp", "plaud_upstream", "sfctl"]
    code = ("import sys; sys.path.insert(0, %r)\n" % str(ROOT)
            + "".join(f"import {m}\n" for m in mods) + "print('imported')")
    with tempfile.TemporaryDirectory(prefix="py39-") as home:
        env = {k: v for k, v in os.environ.items() if k not in ("SF_SID", "PYTHONPATH", "PYTHONHOME")}
        env.update(HOME=home, SHELLFRAME_TESTS="1")
        out = subprocess.run([old, "-I", "-c", code], capture_output=True, text=True, timeout=120, cwd=home, env=env)
    tail = (out.stderr.strip().splitlines() or [""])[-1]
    check(f"{old} imports what `sfctl call` goes through", out.returncode == 0 and "imported" in out.stdout, tail)

print(f"Results: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else "FAILED")
sys.exit(1 if failed else 0)
