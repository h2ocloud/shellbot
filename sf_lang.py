"""Which language ShellFrame writes in when it writes to an agent.

Every brief, playbook, banner and prompt ShellFrame injects into a tab follows the
operating system's preferred language: Traditional Chinese on a Chinese system,
English everywhere else, so the same build works for anyone. The page has its own
language setting (Settings → language); this module is only about the text an
agent reads.

SHELLFRAME_PROMPT_LANG=en|zh overrides the detection (tests pin it with this).

Leaf module: stdlib plus an optional PyObjC import, no `import main`.
"""

import contextlib
import functools
import json
import os
import re
import subprocess
import sys
import threading

ENV = "SHELLFRAME_PROMPT_LANG"
_UI_LANG = ""


def _short(lang) -> str:
    """The settings' language ("zh-TW", "ja", "en", "") as the "zh" / "ja" / "en" this module compares with."""
    tag = str(lang or "").strip().lower()
    for short in ("zh", "ja", "en"):
        if tag == short or tag.startswith(short + "-") or tag.startswith(short + "_"):
            return short
    return ""


def set_ui_language(lang: str) -> None:
    """Set the desktop language for user-visible backend replies."""
    global _UI_LANG
    _UI_LANG = _short(lang)


def _os_tag() -> str:
    """The OS's first preferred language as a tag ('zh-Hant-TW', 'en-US', …), or ''."""
    if sys.platform == "darwin":
        try:
            from Foundation import NSLocale
            langs = list(NSLocale.preferredLanguages() or [])
            if langs:
                return str(langs[0])
        except Exception:
            pass
        try:
            out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"],
                                 capture_output=True, text=True, timeout=2).stdout
            first = next((t.strip(' "()\n\t') for t in out.split(",") if t.strip(' "()\n\t')), "")
            if first:
                return first
        except Exception:
            pass
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(key):
            return os.environ[key]
    try:
        import locale
        return str(locale.getlocale()[0] or "")
    except Exception:
        return ""


@functools.lru_cache(maxsize=1)
def _detected() -> str:
    tag = _os_tag().lower()
    # Windows spells it out ("Chinese (Traditional)_Taiwan"); everyone else uses zh-*.
    return "zh" if tag.startswith(("zh", "chinese")) else "en"


def prompt_lang() -> str:
    """'zh' or 'en'."""
    forced = os.environ.get(ENV, "").strip().lower()
    if forced in ("en", "zh"):
        return forced
    if forced == "ja":
        return "en"
    return _detected()


def default_ui_lang() -> str:
    """Return the new-install page locale, honoring the test/diagnostic override."""
    forced = os.environ.get(ENV, "").strip().lower()
    if forced == "zh":
        return "zh-TW"
    if forced == "en":
        return "en"
    return "ja" if _os_tag().lower().startswith(("ja", "japanese")) else prompt_lang() == "zh" and "zh-TW" or "en"


@functools.lru_cache(maxsize=1)
def _ja_table() -> dict:
    """Read the literal Japanese source once; missing entries safely fall back."""
    path = os.path.join(os.path.dirname(__file__), "web", "i18n_ja.js")
    try:
        with open(path, encoding="utf-8") as source:
            text = source.read()
        assignment = re.search(r"^\s*window\.SF_JA\s*=\s*(?=\{)", text, re.M)
        if not assignment:
            return {}
        table, _ = json.JSONDecoder().raw_decode(text, assignment.end())
        return table
    except (OSError, ValueError, TypeError):
        return {}


@functools.lru_cache(maxsize=1)
def _ja_patterns() -> tuple:
    """The table's `{}` sentences, the most fixed text first, as web/ja_lookup.js orders them: "waiting {} min"
    is tried before "{} min", or "waiting 5 min" would read as "{}" = "waiting 5"."""
    found = []
    for key in _ja_table():
        if "{}" in key and "||" not in key:
            parts = [re.escape(part) for part in key.split("{}")]
            found.append((len(key.replace("{}", "")), key, re.compile("^" + "(.+?)".join(parts) + "$", re.S)))
    found.sort(key=lambda row: -row[0])
    return tuple((key, rx) for _, key, rx in found)


def _fill(template: str, values) -> str:
    """`{}` takes the next value, `{1}` a given one (Japanese often puts them in another order)."""
    values, order = list(values), iter(range(len(values)))

    def one(m):
        i = next(order, None) if m.group(1) is None else int(m.group(1))
        return "" if i is None or i >= len(values) else str(values[i])
    return re.sub(r"\{(\d+)?\}", one, template)


def _ja(en: str, zh: str) -> str:
    table = _ja_table()
    if en and zh and f"{en}||{zh}" in table:
        return table[f"{en}||{zh}"]
    if en in table:
        return table[en]
    for key, rx in _ja_patterns():
        m = rx.match(en or "")
        if m:
            return _fill(table[key], m.groups())
    return en


# Text a command asked for (sfctl, the local HTTP API, a paired computer or phone, Telegram through sfctl) is read
# by an AI or another machine: it stays English on a Japanese desktop, as the agent-facing text does. _execute_sfctl
# runs inside plain(); the page's own calls do not, so the same sentence is Japanese in the window.
_PLAIN = threading.local()


@contextlib.contextmanager
def plain():
    before = getattr(_PLAIN, "on", False)
    _PLAIN.on = True
    try:
        yield
    finally:
        _PLAIN.on = before


def ui(en: str, zh: str, lang: str = None, screen: bool = False) -> str:
    """Choose a user-visible string; Japanese falls back to English.

    Inside plain(), Japanese gives the English unless `screen` says a person reads it on a screen whoever asked
    for it (a phone notification raised by `sfctl notify`)."""
    chosen = _short(lang) or _short(_UI_LANG) or prompt_lang()
    if chosen == "zh":
        return zh
    if chosen == "ja":
        if getattr(_PLAIN, "on", False) and not screen and not lang:
            return en
        return _ja(en, zh)
    return en


def pick(en: str, zh: str, lang: str = None) -> str:
    return zh if (lang or prompt_lang()) == "zh" else en
