#!/usr/bin/env python3
"""Japanese for the text the computer itself writes (sf_lang.ui), and English for the text a command asks for.

On a Japanese desktop:
  - what the window and the phone show (usage, accounts, install notes, the microphone, skills, chat, phone
    notifications) is Japanese: every sentence those modules pass to sf_lang.ui has a Japanese entry, a sentence
    with values in it included (looked up the way web/ja_lookup.js does: the most specific `{}` pattern first);
  - what sfctl, the local HTTP API, paired computers and Telegram get (api_remote, api_connect) stays English:
    _execute_sfctl runs inside sf_lang.plain(), and no Japanese pattern takes over those sentences;
  - Chinese and English do not change.

Run: .venv/bin/python tests_ja_backend.py
"""
import ast
import os
import re
import sys
from pathlib import Path

os.environ.setdefault("SHELLFRAME_PROMPT_LANG", "en")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sf_lang  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}")
        for line in str(detail).splitlines()[:12]:
            print(f"         {line}")


JAPANESE = re.compile(r"[぀-ヿ㐀-鿿]")
SHOWN = ("agent_cursor.py", "agent_grok.py", "usage_probe.py", "api_accounts.py", "api_voice.py",
         "api_extensions.py", "api_push.py", "api_chat.py", "cli_install.py")
COMMAND_TEXT = ("api_remote.py", "api_connect.py")


def text_of(node):
    """A string literal as it is, an f-string with each value as 3 (the sentence the user could get)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "3" for v in node.values)
    return None


def sentences(name):
    """(line, English, Chinese) for every sf_lang.ui / _lang call, and every (English, Chinese) pair of literals
    the module hands to one later (the push word table, the install notes)."""
    tree = ast.parse((HERE / name).read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            fn = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if fn in ("ui", "_lang") and len(node.args) >= 2:
                en, zh = text_of(node.args[0]), text_of(node.args[1])
                if en and re.search(r"[A-Za-z]{2}", en):
                    out.append((node.lineno, en, zh or ""))
        elif isinstance(node, ast.Tuple) and len(node.elts) == 2 and all(text_of(e) for e in node.elts):
            en, zh = text_of(node.elts[0]), text_of(node.elts[1])
            if re.search(r"[A-Za-z]{2}", en) and JAPANESE.search(zh) and not JAPANESE.search(en):
                out.append((node.lineno, en, zh))
    return out


saved = sf_lang._UI_LANG
try:
    print("lookup, as web/ja_lookup.js does it")
    real_table = sf_lang._ja_table
    sf_lang._ja_table = lambda: {"{} min": "{}分", "waiting {} min": "{}分待ち", "{} on {}": "{1}の{0}",
                                 "Keep": "保存", "Keep||先放著": "机に残す"}
    sf_lang._ja_patterns.cache_clear()
    try:
        check("the most specific pattern wins, whatever the table's order", sf_lang.ui("waiting 5 min", "", "ja") == "5分待ち",
              sf_lang.ui("waiting 5 min", "", "ja"))
        check("…and the shorter one still answers its own sentences", sf_lang.ui("5 min", "", "ja") == "5分")
        check("{1}{0}: the values in Japanese order", sf_lang.ui("Alice on desk", "", "ja") == "deskのAlice")
        check("an English||Chinese entry first, then the English one",
              sf_lang.ui("Keep", "先放著", "ja") == "机に残す" and sf_lang.ui("Keep", "保留", "ja") == "保存")
        check("no entry: the English", sf_lang.ui("Nothing here", "沒有", "ja") == "Nothing here")
    finally:
        sf_lang._ja_table = real_table
        sf_lang._ja_patterns.cache_clear()

    print("what the window and the phone show is Japanese")
    for name in SHOWN:
        rows = sentences(name)
        missing = [f"{name}:{ln} {en[:70]!r} → {sf_lang.ui(en, zh, 'ja')[:40]!r}" for ln, en, zh in rows
                   if not JAPANESE.search(sf_lang.ui(en, zh, "ja")) or sf_lang.ui(en, zh, "ja") == en]
        check(f"{name}: {len(rows)} sentences, every one Japanese", rows and not missing, "\n".join(missing))
    check("the usage modules follow the desktop's language, not the system's",
          all("return sf_lang.ui(en, zh)" in (HERE / f).read_text(encoding="utf-8")
              for f in ("agent_grok.py", "agent_cursor.py", "usage_probe.py")))

    print("what a command asks for stays English")
    sf_lang.set_ui_language("ja")
    for name in COMMAND_TEXT:
        rows = sentences(name)
        with sf_lang.plain():
            changed = [f"{name}:{ln} {en[:70]!r} → {sf_lang.ui(en, zh)[:40]!r}" for ln, en, zh in rows if sf_lang.ui(en, zh) != en]
        check(f"{name}: {len(rows)} sentences stay English inside plain()", rows and not changed, "\n".join(changed))
    # api_connect also tells Telegram and asks a bot outside a command: nothing in the table may answer those
    rows = sentences("api_connect.py")
    taken = [f"{ln} {en[:70]!r} → {sf_lang.ui(en, zh)[:40]!r}" for ln, en, zh in rows if sf_lang.ui(en, zh) != en]
    check("api_connect's Telegram and bot text: no Japanese entry or pattern takes it", not taken, "\n".join(taken))

    import api_remote  # noqa: E402

    class Fake:
        def _execute_sfctl_cmd(self, cmd, args=None):
            return {"plain": getattr(sf_lang._PLAIN, "on", False), "ja": sf_lang.ui("has a question", "有問題"),
                    "shown": sf_lang.ui("has a question", "有問題", screen=True)}
    got = api_remote.RemoteApiMixin._execute_sfctl(Fake(), "x", {})
    check("_execute_sfctl runs its command inside plain()", got["plain"] and got["ja"] == "has a question", got)
    check("…a phone notification raised there is still Japanese (screen=True)", got["shown"] == "質問があります", got)
    check("…and plain() ends with the command", not getattr(sf_lang._PLAIN, "on", False))
    push_calls = [n for n in ast.walk(ast.parse((HERE / "api_push.py").read_text(encoding="utf-8")))
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "ui"
                  and getattr(n.func.value, "id", "") == "sf_lang"]
    bare = [n.lineno for n in push_calls
            if not any(k.arg == "screen" and getattr(k.value, "value", None) is True for k in n.keywords)]
    check(f"api_push: every sf_lang.ui call ({len(push_calls)}) says screen=True", len(push_calls) >= 4 and not bare,
          f"lines without it: {bare}")

    print("Chinese and English do not change")
    for lang, want in (("zh-TW", "有問題"), ("en", "has a question")):
        sf_lang.set_ui_language(lang)
        with sf_lang.plain():
            inside = sf_lang.ui("has a question", "有問題")
        check(f"{lang}: the same inside and outside plain()", inside == want == sf_lang.ui("has a question", "有問題"))
finally:
    sf_lang._UI_LANG = saved

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
