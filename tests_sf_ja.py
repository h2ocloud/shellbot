#!/usr/bin/env python3
"""Japanese user-visible Python translation boundary."""
import os
import sys

ROOT = os.path.dirname(__file__)
sys.path.insert(0, ROOT)
import sf_lang  # noqa: E402


def check(name, ok):
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    return ok


ok = True
ok &= check("ui translates a known string", sf_lang.ui("Language", "語言", "ja") == "言語")
ok &= check("ui falls back to English", sf_lang.ui("Not translated", "未翻譯", "ja") == "Not translated")
ok &= check("English remains English", sf_lang.ui("Language", "語言", "en") == "Language")
ok &= check("Traditional Chinese remains unchanged", sf_lang.ui("Language", "語言", "zh") == "語言")
old = os.environ.get("SHELLFRAME_PROMPT_LANG")
os.environ["SHELLFRAME_PROMPT_LANG"] = "ja"
sf_lang._detected.cache_clear()
ok &= check("agent prompt language stays English on ja", sf_lang.prompt_lang() == "en")
if old is None:
    os.environ.pop("SHELLFRAME_PROMPT_LANG", None)
else:
    os.environ["SHELLFRAME_PROMPT_LANG"] = old
print("  [INFO] protected agent-facing prompt strings continue to use prompt_lang/pick")
sys.exit(0 if ok else 1)
