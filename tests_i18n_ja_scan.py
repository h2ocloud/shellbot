#!/usr/bin/env python3
"""Measure Japanese coverage by source string, not by helper wiring."""
from pathlib import Path
import json
import re
import subprocess

ROOT = Path(__file__).resolve().parent


def js_table():
    script = """
const fs=require('fs'),vm=require('vm');
const c={window:{}}; vm.createContext(c);
vm.runInContext(fs.readFileSync('web/i18n.js','utf8'),c);
vm.runInContext(fs.readFileSync('web/i18n_ja.js','utf8'),c);
process.stdout.write(JSON.stringify({en:Object.values(c.window.SF_I18N.en), ja:c.window.SF_JA}));
"""
    return json.loads(subprocess.check_output(["node", "-e", script], cwd=ROOT, text=True))


data = js_table()
def is_source(value):
    value = str(value)
    return bool(value.strip()) and not re.search(r"[\u4e00-\u9fff]", value)

sources = {str(value) for value in data["en"] if is_source(value)}
index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
inline = index[index.index("const I18N = {"):index.index("Object.assign(I18N.en")]
sources.update(m.group(2) for m in re.finditer(r"^\s*[A-Za-z][\w]*:\s*(['\"])(.*?)\1", inline, re.M)
               if is_source(m.group(2)))

pair = re.compile(r"\b(?:t|T|tr)\s*\(\s*(['\"])(.*?)\1\s*,", re.S)
for path in list((ROOT / "web").glob("*.js")) + [ROOT / "web" / "office.html"]:
    sources.update(m.group(2) for m in pair.finditer(path.read_text(encoding="utf-8"))
                   if is_source(m.group(2)))

ja = data["ja"]
missing = sorted(value for value in sources if value not in ja or not str(ja[value]).strip())
translated = len(sources) - len(missing)
coverage = translated / len(sources) * 100 if sources else 100
print(f"  sources={len(sources)} translated={translated} missing={len(missing)} coverage={coverage:.1f}%")
if missing:
    print("  missing:")
    print("\n".join(f"    - {value}" for value in missing))
if coverage < 95:
    raise SystemExit(1)
