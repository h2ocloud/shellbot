#!/usr/bin/env python3
"""App names for speech recognition (app_names.py).

  - names(): the common words first, then the `.app` bundle names of the folders (one level plus one level of
    subfolders), without ".app", de-duplicated (case-insensitive), no hidden entries, no installers' helpers, no
    file that is not a bundle; `limit` keeps the first ones; the result is kept (a second call is the same list) and
    a caller cannot change the kept list
  - only names: the module has the standard library only (no network, no `import main`)

中文摘要：測語音辨識用的 App 名稱詞表：常用字在前、再來是各資料夾裡 .app 的名字（去掉 .app，最多再進一層子資料夾）、
去重、不收隱藏檔和非 .app；limit 只留前幾個；結果有快取而且呼叫端改不到快取；模組只用標準函式庫。

Run: .venv/bin/python tests_app_names.py
"""
import ast
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import app_names  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed += 1 if ok else 0
    failed += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if not ok and detail:
        print(f"         {str(detail)[:400]}")


TMP = Path(tempfile.mkdtemp(prefix="sf-appnames-"))
a, b = TMP / "Applications", TMP / "Other"
for d in ("Alpha.app", "Beta Tool.app", "Vendor/Gamma.app", "Vendor/Deep/Hidden.app", ".Secret.app", "Notes.app",
          "chrome.app", "Docs.txt.app", "Uninstall Alpha.app", "Alpha Helper.app", "Long" + "x" * 60 + ".app"):
    (a / d).mkdir(parents=True)
(a / "readme.txt").write_text("not an app")
(a / "Vendor" / "Delta.txt").write_text("x")
(b / "Epsilon.app").mkdir(parents=True)
(b / "alpha.app").mkdir()

print("── names()")
got = app_names.names(folders=[a, b])
check("the common words come first, in their order", got[:len(app_names.COMMON)] == list(app_names.COMMON), got[:5])
rest = got[len(app_names.COMMON):]
check("then the bundles, without .app, one subfolder level in", rest == ["Alpha", "Beta Tool", "Docs.txt", "Gamma", "Epsilon"], rest)
check("not a deeper one, a hidden one, a plain file, an uninstaller, a helper or a long name",
      not any(x in got for x in ("Hidden", ".Secret", "readme", "Delta", "Uninstall Alpha", "Alpha Helper"))
      and not any(len(x) > app_names.MAX_NAME for x in got))
check("de-duplicated, case-insensitive (Notes and chrome are common words already, alpha is Alpha)",
      len({x.casefold() for x in got}) == len(got) and got.count("Notes") == 1 and "chrome" not in got
      and "alpha" not in got, got)
check("limit keeps the first ones", app_names.names(limit=3, folders=[a]) == list(app_names.COMMON[:3]))
check("limit 0 is none", app_names.names(limit=0, folders=[a]) == [])
check("a missing folder is no names, no error", app_names.names(folders=[TMP / "nope"]) == list(app_names.COMMON))

print("── this Mac, kept for the process")
app_names.forget()
first = app_names.names()
t1 = time.time()
second = app_names.names()
check("the common words are in it, once each", all(c in first for c in app_names.COMMON[:10]) and len(set(first)) == len(first))
check("a second call is the same list and is cheap", first == second and time.time() - t1 < 0.01, time.time() - t1)
second.append("Tampered")
check("a caller cannot change the kept list", "Tampered" not in app_names.names())
check("the limit applies to the kept list", app_names.names(limit=5) == first[:5])

print("── the module")
tree = ast.parse((HERE / "app_names.py").read_text(encoding="utf-8"))
mods = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)} | \
       {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
check("standard library only (no main, no network)", mods <= {"os", "threading", "pathlib"}, mods)

shutil.rmtree(TMP, ignore_errors=True)
print(f"Results: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
