"""
Telegram Bridge for ShellFrame.
Routes one TG bot across multiple PTY sessions with slash-command switching.
Zero external dependencies (uses urllib).
"""

import itertools
import json
import os as _os
import queue as _queue
import re
import shutil
import subprocess
import sys as _sys
import tempfile
import threading
import time
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass

import sf_config as _sf_config
import term_text
import tmux_sessions
from usage_probe import detect_ai as _detect_ai

_IS_WIN = _sys.platform == "win32"
_TMP_DIR = tempfile.gettempdir() if _IS_WIN else "/tmp"
_LOG_FILE = _os.path.join(_TMP_DIR, "shellframe_bridge.log")
_LOG_MAX = 1 * 1024 * 1024
_log_write_count = 0

def _blog(msg: str):
    """Append to bridge log with auto-truncation. Best-effort."""
    global _log_write_count
    try:
        if not msg.endswith('\n'):
            msg = msg + '\n'
        with _sf_config.open_private(_LOG_FILE, 'a') as f:
            f.write(time.strftime("%m-%d %H:%M:%S ") + msg)
        _log_write_count += 1
        if _log_write_count % 200 == 0:
            try:
                if _os.path.getsize(_LOG_FILE) > _LOG_MAX:
                    with open(_LOG_FILE, 'r', encoding='utf-8') as f:
                        content = f.read()
                    with open(_LOG_FILE, 'w', encoding='utf-8') as f:
                        f.write(content[len(content) // 2:])
            except Exception:
                pass
    except Exception:
        pass

import pyte

from bridge_base import BridgeBase, BridgeConfigBase
import bridge_delivery
import bridge_home
import bridge_menu
import bridge_queue
import tg_reply_route
from tg_origins import split_for_telegram  # noqa: F401  (moved to the leaf sfctl tg-push shares)

try:
    import agent_link
except Exception:
    agent_link = None


import os as _os
from pathlib import Path as _Path

_FILTERS_FILE = _Path(__file__).parent / "filters.json"
_FILTERS_URL = "https://raw.githubusercontent.com/h2ocloud/shellbot/main/filters.json"
_filters_cache = None


def _load_filters():
    """Load filter rules from local file, fetch remote if newer."""
    global _filters_cache
    if _filters_cache:
        return _filters_cache

    try:
        with open(_FILTERS_FILE, encoding='utf-8') as f:
            _filters_cache = json.load(f)
    except:
        _filters_cache = {}

    def _fetch_remote():
        global _filters_cache
        try:
            req = urllib.request.Request(_FILTERS_URL, headers={"User-Agent": "shellframe"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                remote = json.loads(resp.read().decode())
            if remote.get("version", 0) > _filters_cache.get("version", 0):
                _filters_cache = remote
                with open(_FILTERS_FILE, 'w', encoding='utf-8') as f:
                    json.dump(remote, f, indent=2, ensure_ascii=False)
        except:
            pass
    threading.Thread(target=_fetch_remote, daemon=True).start()

    return _filters_cache


def _build_regex():
    """Build compiled regexes from filter rules."""
    f = _load_filters()

    spinner_chars = f.get("spinner_chars", "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏⠛⠿✢✳✶✻✽·⏺⏵▐▛▜▝▘█")
    loading_words = f.get("loading_words", ["Channelling", "Undulating", "Gitifying", "Thinking", "Initializing"])
    box_chars = f.get("box_drawing_chars", "╭╮╰╯│─┌┐└┘┤├┬┴┼═║╔╗╚╝╠╣╦╩╬")
    mcp_pats = f.get("mcp_patterns", ["plugin:.*MCP", "MCP server failed", "reply failed", "allowlisted"])
    status_pats = ['^' + p if p.startswith('.*') else p
                   for p in f.get("status_bar_patterns", [])]
    osc_pats = f.get("osc_cleanup_patterns", [])

    return {
        "ansi": re.compile(
            r'\x1b\[[\d;?]*[A-Za-z~]'
            r'|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)'
            r'|\x1b[()][A-Z0-9]'
            r'|\x1b[78=>NOMDEHc]'
            r'|\r|\x07|\x08'
            r'|\[\??[\d; ]+[A-Za-z]'
        , re.DOTALL),
        "spinner": re.compile(f'[{re.escape(spinner_chars)}]+'),
        "loading": re.compile(
            '(?:' + '|'.join(re.escape(w) for w in loading_words) + r')(?:…|\.\.\.)?'
            r'|[A-Z]\w{2,40}(?:ing|ling|ting|ning|ring)(?:…|\.\.\.)'  # catch any Xxxing… (incl. accented chars); 上界 40 防長 token 回溯
        ),
        "tui": re.compile(f'[{re.escape(box_chars)}]+'),
        "mcp": re.compile('|'.join(mcp_pats)),
        "status": re.compile('|'.join(status_pats), re.MULTILINE) if status_pats else None,
        "osc": [re.compile(p) for p in osc_pats],
        "echo_keywords": f.get("echo_keywords", []),
        "skip_chars": set(f.get("skip_line_chars", "›•\\/⎿M")),
        "decoration_chars": set(f.get("decoration_chars", "─━═│║╭╮╰╯┌┐└┘ |-_")),
    }


_compiled = None

def _get_compiled():
    global _compiled
    if not _compiled:
        _compiled = _build_regex()
    return _compiled


def reload_filters():
    """Force reload filters from disk/remote."""
    global _filters_cache, _compiled
    _filters_cache = None
    _compiled = None
    _load_filters()


def strip_ansi(text, sent_texts=None):
    """Clean terminal output down to the lines that look like AI prose.

    ⚠ 2026-08-17 P0-1：這裡曾有一段 legacy「Strategy 1」——
        m = re.search(r'>>>\\s*(.*?)\\s*<<<', clean, re.DOTALL)
        if m: return m.group(1).strip()
    它是舊 `>>> response <<<` marker 方案的殘骸（現行 marker 是
    `[[TG_REPLY_<uuid8>]]`），已無人使用卻保有破壞性副作用：只要 120KB
    pending_raw 裡任何位置出現一組 `>>>` … `<<<`（Python REPL 提示、
    bash here-string `cmd <<< "x"`、git conflict、diff 輸出——agent 畫面
    上極常見），整個 buffer 就只剩那一小段，`[[TG_REPLY_…]]` 區塊被完全
    抹除 → marker 路徑永遠抽不到 → marker_forwarded 永遠 False → fallback
    又卡在 turn_ended 前提 → **完全靜默、零 log 的永久失聯**（tab 11/s87
    「愛回不回」根因）。刪掉同時省下每次 marker scan 一次 120KB 的 DOTALL
    全 buffer 搜尋。**不要再加回來。**
    """
    c = _get_compiled()

    clean = c["ansi"].sub('', text)
    clean = c["spinner"].sub('', clean)

    clean = c["loading"].sub('', clean)
    clean = c["tui"].sub('', clean)
    clean = c["mcp"].sub('', clean)
    if c["status"]:
        clean = c["status"].sub('', clean)
    for osc_re in c["osc"]:
        clean = osc_re.sub('', clean)
    clean = re.sub(r'\(thinking\)', '', clean)
    clean = re.sub(r'\(thought for \d+s?\)', '', clean)
    clean = re.sub(r'[•›]\s*$', '', clean, flags=re.MULTILINE)

    lines = []
    for l in clean.split('\n'):
        stripped = l.strip()
        if not stripped or stripped in c["skip_chars"] or len(stripped) <= 1:
            continue
        if len(stripped) > 2 and all(ch in c["decoration_chars"] for ch in stripped):
            continue
        if re.search(r'\[sf_[^\]]+\].*\[[0-9]+,[0-9]+\].*"[^"]+"', stripped):
            continue
        if re.match(r'^\[[^\]]+\]\s+\[sf_[^\]]+\]\s+\d+:', stripped):
            continue
        if re.match(r'^\[[0-9]+,[0-9]+\]\s+"[^"]+"\s+\d{1,2}:\d{2}\b', stripped):
            continue
        if re.match(r'^\[[^\]]+\]\s+Ran\s+', stripped):
            continue
        if stripped.startswith(("Ran ", "Bash(", "Read ", "Search ", "Explored ", "Edited ", "Write ", "Update ")):
            continue
        if re.match(r'^[-+]\s*(ssh|scp|curl|tmux|cd|mvn|git|python|sleep)\b', stripped):
            continue
        if re.search(r'\b(max_output_tokens|yield_time_ms|session_id|exec_command|write_stdin)\b', stripped):
            continue
        if re.search(r'\.\.\. \+\d+ lines\b|\(ctrl \+ t to view transcript\)|gpt-[\w.-]+ high', stripped):
            continue
        if stripped.startswith('› '):
            stripped = stripped[2:]
        elif stripped.startswith('• '):
            stripped = stripped[2:]
        elif stripped.startswith('\u23fa '):
            stripped = stripped[2:]

        if stripped.startswith('[TG @') or stripped.startswith('[TG@'):
            continue
        lower = stripped.lower()
        lower_nospace = lower.replace(' ', '')
        if any(kw in lower or kw.replace(' ', '') in lower_nospace for kw in c["echo_keywords"]):
            continue
        if sent_texts:
            is_echo = False
            for sent in sent_texts:
                norm_line = stripped.replace(' ', '').lower()
                norm_sent = sent.replace(' ', '').lower()
                if len(norm_line) > 3 and (norm_line in norm_sent or norm_sent[:25] in norm_line):
                    is_echo = True
                    break
            if is_echo:
                continue

        lines.append(stripped)
    return '\n'.join(lines)


# 正常回應絕不會含這些字串，故就地截斷整段尾巴最安全。
_TUI_SENTINEL_RE = re.compile(
    r'(?:how is claude doing this session)'
    r'|(?:\b\d\s*:\s*(?:bad|fine|good|dismiss)\b.*\b\d\s*:\s*(?:bad|fine|good|dismiss)\b)'
    r'|(?:^\s*\d\s*:\s*(?:bad|fine|good|dismiss)\s*$)'
    r'|(?:\besc to interrupt\b)'
    r'|(?:^[✻✢✳∗✽·●⏺•*─\-\s]{0,3}\w+(?:ed|ing)\s+for\s+(?:\d+[hm]\s*)*\d+(?:\.\d+)?s?\s*(?:[·(].*)?$)'
    r'|(?:new task\?\s*/clear)|(?:/clear to save)',
    re.IGNORECASE)

_TURN_BUSY_RE = re.compile(r"esc to interrupt|Ctrl\+c:cancel|ctrl\+c to stop", re.I)

# Stray reply-marker tokens that can leak into a span when a TUI repaint nests
_REPLY_MARKER_TOKEN_RE = re.compile(
    r'(?:\[\[|<<)/?TG_REPLY_[0-9a-fA-F]+(?:\]\]|>>)')

# 到 / 要自己 /fetch」）。token 本身是 8 位 hex 亂數，換個括號不可能撞到別
_REPLY_MARKER_ALT_RE = re.compile(r'<<(/?TG_REPLY_[0-9a-fA-F]+)>>')


def normalize_reply_markers(text: str) -> str:
    """`<<TG_REPLY_x>>` → `[[TG_REPLY_x]]`（見 _REPLY_MARKER_ALT_RE）。"""
    return _REPLY_MARKER_ALT_RE.sub(r'[[\1]]', text or "")


def _is_marker_fragment(line: str, markers) -> bool:
    """這一行是否只是某個 reply marker 打到一半的殘骸。

    line-oriented agent（pi）是**逐字元 flush** end marker 的，原始 PTY 串流
    因此留下 `[[` → `[[/` → `[[/TG` → … → `[[/TG_REPLY_3ca65bb9]` 這一整串
    中間狀態，而且它們全都落在 start／end 之間 → 被當成回覆內容送出
    （2026-08-31 實案，一則訊息塞了 20 行碎片）。
    既有的 `_REPLY_MARKER_TOKEN_RE` 要求 `]]` 結尾，擋不到半截；
    `clean_mobile_marker_response` 的去重也擋不住——每一行都不一樣。
    這裡用「是不是某個 marker 的前綴」判斷，精準且不會誤刪正文
    （正常內容不會整行只有 `[[/TG_REPL`）。
    """
    s = line.strip()
    if len(s) < 2 or not s.startswith("[["):
        return False
    for m in markers:
        if m and (m.startswith(s) or m.rstrip("]").startswith(s.rstrip("]"))):
            return True
    return False


_STREAM_FOLD_WINDOW = 40
_STREAM_FOLD_MIN_LEN = 12


def _fold_streaming_prefixes(lines):
    """丟掉「是後面某行嚴格前綴」的行，只留最完整的那一版。"""
    keep = []
    n = len(lines)
    for i, ln in enumerate(lines):
        s = ln.strip()
        if len(s) >= _STREAM_FOLD_MIN_LEN:
            hi = min(n, i + 1 + _STREAM_FOLD_WINDOW)
            superseded = False
            for j in range(i + 1, hi):
                later = lines[j].strip()
                if len(later) > len(s) and later.startswith(s):
                    superseded = True
                    break
            if superseded:
                continue
        keep.append(ln)
    return keep


def clean_mobile_marker_response(text: str, markers=()) -> str:
    """Light cleanup for text already isolated by a mobile reply marker.

    Also hard-truncates at the first Claude Code/Codex TUI sentinel line: when
    the terminal repaints after the reply, the rating prompt + duplicated reply
    text can land between the [[TG_REPLY]] start/end markers in the linearized
    PTY stream. Cutting there removes the leak (and the trailing repaint dup).
    """
    lines = []
    seen = set()
    for line in _fold_streaming_prefixes((text or "").splitlines()):
        # Drop any residual reply-marker token that leaked into the span
        stripped = _REPLY_MARKER_TOKEN_RE.sub("", line).strip()
        if not stripped:
            continue
        if _is_marker_fragment(stripped, markers):
            continue
        if _TUI_SENTINEL_RE.search(stripped):
            break
        if re.match(r"^\[(TG|LINE)[^\]]*\]:", stripped):
            continue
        if stripped.startswith(("Ran ", "Bash(", "Read ", "Search ", "Explored ", "Edited ", "Write ", "Update ")):
            continue
        if re.match(r'^[-+]\s*(ssh|scp|curl|tmux|cd|mvn|git|python|sleep)\b', stripped):
            continue
        if re.search(r'\b(max_output_tokens|yield_time_ms|session_id|exec_command|write_stdin)\b', stripped):
            continue
        if stripped in seen:
            continue
        seen.add(stripped)
        lines.append(stripped)
    return "\n".join(lines).strip()



def _parse_duration(s: str):
    """'30m'/'2h'/'90s'/'1h30m'/'45'(=分) → 秒數；無法解析回 None。上限 24h。"""
    s = (s or "").strip().lower()
    if not s:
        return None
    if s.isdigit():
        return min(int(s) * 60, 86400)
    total, matched = 0, False
    for num, unit in re.findall(r"(\d+)\s*([hms])", s):
        matched = True
        total += int(num) * {"h": 3600, "m": 60, "s": 1}[unit]
    if not matched:
        return None
    return min(total, 86400) if total > 0 else None


def tg_api(token: str, method: str, data=None, timeout: float = 35) -> dict:
    """Telegram Bot API call. Default timeout=35s suits long-poll getUpdates
    (server-side wait=30 + slack). Fire-and-forget calls (sendChatAction,
    completion pings) should pass timeout=3 — a long timeout on a stuck
    socket otherwise backpressures whatever loop dispatched the call."""
    url = f"https://api.telegram.org/bot{token}/{method}"
    if data:
        payload = json.dumps(data).encode()
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    else:
        req = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode() if e.fp else ""
        return {"ok": False, "description": f"HTTP {e.code}: {body[:200]}"}
    except Exception as e:
        return {"ok": False, "description": str(e)}


# getMe at start: a failure of the network is tried again, 5 s doubling to 5 min, until it works or the bridge is stopped.
GETME_RETRY_FIRST_S = 5.0
GETME_RETRY_MAX_S = 300.0


def getme_failure_is_lasting(result: dict) -> bool:
    """A getMe that failed for the token itself (HTTP 401, 404, any other 4xx but 429), not for the network.

    tg_api says "HTTP <code>: ..." for an answer from Telegram and the exception's own words for no answer (a timeout,
    no route, a DNS failure): only the first, with a 4xx code other than 429 (too many requests), will not get better
    by asking again. A 5xx, a 429 and no answer at all are tried again."""
    m = re.match(r"HTTP (\d{3})\b", str((result or {}).get("description") or ""))
    if not m:
        return False
    code = int(m.group(1))
    return 400 <= code < 500 and code != 429


_DEFAULT_USER_PROMPT_PATHS = ["~/.claude/CLAUDE.md"]

_TG_PROMPT_BASE = (
    "[TG] Replying to Telegram mobile — keep responses short and "
    "skimmable: bullets > paragraphs, fence code blocks, no tables (TG "
    "can't render them), no ASCII-art dividers. Long reply → lead with a "
    "one-line takeaway the user can stop at.\n\n"
    "You can self-modify shellframe at `~/.local/apps/shellframe/` when "
    "asked. Apply changes with:\n"
    "  • `sfctl reload` — hot-reload bridge_telegram.py / filters.json\n"
    "  • `sfctl restart` — full restart for main.py / web/index.html / "
    "sfctl.py (tmux sessions survive)\n"
    "Straightforward asks — just edit + reload, don't ask permission. "
    "Bump `version.json` + CHANGELOG.md for anything user-visible.\n\n"
)

_TG_COORD_MANUAL = (
    "Coordination: handle the "
    "work in THIS tab by default. Use `sfctl delegate` / `sfctl new` only when "
    "the user explicitly asks for a worker / parallel tab（如「派工」「開分頁」"
    "「開 worker」）. `sfctl list` / `sfctl peek` for answering questions about "
    "other tabs is always fine."
)


def _read_config() -> dict:
    """Read ~/.config/shellframe/config.json without importing main.py."""
    try:
        cfg_file = _sf_config.config_file()
        if cfg_file.exists():
            cfg = json.loads(cfg_file.read_text(encoding='utf-8'))
            return cfg if isinstance(cfg, dict) else {}
    except Exception:
        pass
    return {}


_SETTINGS_CACHE = {"ts": 0.0, "val": {}}
_SETTINGS_CACHE_TTL = 1.0


def _read_settings() -> dict:
    """Read ~/.config/shellframe/config.json settings dict. Empty on failure.

    Cached for _SETTINGS_CACHE_TTL seconds: the flush loop calls this per slot
    every 2s (auto-compact) plus the board check, so an uncached read meant
    8+ file-open+JSON-parse cycles every couple seconds. A 1s TTL keeps UI
    toggles feeling instant while removing that idle-floor I/O."""
    now = time.monotonic()
    if now - _SETTINGS_CACHE["ts"] < _SETTINGS_CACHE_TTL:
        return _SETTINGS_CACHE["val"]
    val = (_read_config().get("settings", {}) or {})
    _SETTINGS_CACHE["ts"] = now
    _SETTINGS_CACHE["val"] = val
    return val


import sf_config as _sf_config


def _update_settings(patch: dict) -> bool:
    """Read-modify-write config.json settings with the given key/value patch.
    Returns True on success. Used by TG /voice to switch refine model live."""
    with _sf_config.CONFIG_LOCK:
        try:
            cfg_file = _sf_config.config_file()
            cfg = _read_config()
            if not cfg and cfg_file.exists() and cfg_file.stat().st_size > 0:
                _blog("  _update_settings: config.json unreadable; not overwriting it\n")
                return False
            settings = cfg.get("settings") or {}
            settings.update(patch)
            cfg["settings"] = settings
            cfg_file.parent.mkdir(parents=True, exist_ok=True)
            # 0600 and a unique temp name (config.json holds tokens; main.py's writer does the same)
            _sf_config.write_private_atomic(cfg_file, json.dumps(cfg, ensure_ascii=False, indent=2))
            _SETTINGS_CACHE["ts"] = 0.0
            return True
        except Exception as e:
            _blog(f"  _update_settings failed: {e}\n")
            return False


# ── Line-oriented agents: instructions must not look like user messages ──
# lets such an agent route it to its system prompt instead. Agents that don't
# understand the markers never see them — the gate is the launch command.
SYSTEM_DIRECTIVE_START = "<<<SF:SYSTEM>>>"
SYSTEM_DIRECTIVE_END = "<<<SF:/SYSTEM>>>"
_DEFAULT_DIRECTIVE_AGENTS = ("sparkagent",)


def system_directive_agents() -> tuple:
    """Launch-command substrings whose agents want framed instructions."""
    configured = _read_settings().get("system_directive_agents")
    if isinstance(configured, list):
        return tuple(str(x).lower() for x in configured if str(x).strip())
    return _DEFAULT_DIRECTIVE_AGENTS


def wants_system_directive(cmd: str) -> bool:
    c = (cmd or "").lower()
    return any(name in c for name in system_directive_agents())


# 清單**刻意分開**——那個管「指令要不要加框」，這個管「送達驗證適不適用」，
_DEFAULT_LINE_ORIENTED_AGENTS = (
    "sparkagent", "sf-sparkagent", "pi", "sf-pi-spark",
)


def line_oriented_agents() -> tuple:
    """Launch-command basenames whose agents are line-oriented REPLs."""
    configured = _read_settings().get("line_oriented_agents")
    if isinstance(configured, list):
        return tuple(str(x).lower() for x in configured if str(x).strip())
    return _DEFAULT_LINE_ORIENTED_AGENTS


def is_line_oriented(cmd: str) -> bool:
    """Exact basename match on the launch command's first token.

    **不能用 substring**：pi 分頁的啟動指令就是裸字串 `pi`，用 `in` 比對會把
    `pip install …`／`api-server`／`raspi-config` 一起誤判成 line-oriented，
    那些分頁就會失去送達驗證。
    """
    first = (cmd or "").strip().split()
    if not first:
        return False
    base = _os.path.basename(first[0]).lower()
    if base.endswith(".exe"):
        base = base[:-4]
    return base in line_oriented_agents()


def frame_system_directive(payload: str, user_text: str) -> str:
    """Wrap everything preceding ``user_text`` as a system directive block.

    Returns ``payload`` unchanged when there is nothing to frame, so a plain
    forwarded message never grows markers.
    """
    if not user_text or user_text not in payload:
        return payload
    head, _, tail = payload.rpartition(user_text)
    instructions = head.strip()
    if not instructions:
        return payload
    return (
        f"{SYSTEM_DIRECTIVE_START}\n{instructions}\n{SYSTEM_DIRECTIVE_END}"
        f"\n\n{user_text}{tail}"
    )


def show_tg_wrapper() -> bool:
    settings = _read_settings()
    return settings.get("show_tg_wrapper", True) is not False


def voice_apply_gate() -> bool:
    """語音轉錄後是否要先跳「✅ Apply」確認按鈕再送進 session。預設 True
    （STT 有誤差，確認過再送較安全）。關閉時轉錄完直接自動送出。"""
    return _read_settings().get("voice_apply_gate", True) is not False


def get_tg_prompt() -> str:
    """TG per-turn preamble. User config > built-in. Empty string = built-in.

    The built-in one ends with the coordination part (_TG_COORD_MANUAL): work in this tab,
    another tab only when the person asks. A custom tg_prompt is used word for word."""
    settings = _read_settings()
    custom = settings.get("tg_prompt")
    if isinstance(custom, str) and custom.strip():
        return custom.strip()
    return _TG_PROMPT_BASE + _TG_COORD_MANUAL


def get_user_prompt_paths() -> list[str]:
    raw = _read_config().get("user_prompt_paths", _DEFAULT_USER_PROMPT_PATHS)
    if not isinstance(raw, list):
        return list(_DEFAULT_USER_PROMPT_PATHS)
    return [str(p).strip() for p in raw if str(p or "").strip()]


def load_user_instructions(max_chars: "int | None" = None) -> str:  # quoted: sfctl may run on Python 3.9
    chunks: list[str] = []
    for raw_path in get_user_prompt_paths():
        try:
            path = _Path(raw_path).expanduser()
            if not path.exists() or not path.is_file():
                continue
            text = path.read_text(encoding='utf-8').strip()
            if text:
                chunks.append(f"### {raw_path}\n{text}")
        except Exception:
            continue
    combined = "\n\n".join(chunks).strip()
    if max_chars is not None and max_chars > 0 and len(combined) > max_chars:
        return combined[:max_chars].rstrip()
    return combined


_WHISPER_STAMP = re.compile(r"^\[\d{2}:\d{2}(?::\d{2})?\.\d{3} --> \d{2}:\d{2}(?::\d{2})?\.\d{3}\]\s*")
_WHISPER_MARK = re.compile(r"^[\[(][A-Z_ ]+[\])]$")   # [BLANK_AUDIO], [MUSIC], (SILENCE)
_CJK = re.compile(r"[\u3000-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef]")


def _whisper_text(out: str) -> str:
    """The words in whisper-cli's printout: its log lines, timestamps and markers left out; segments joined with a
    space, except between Chinese or Japanese characters."""
    text = ""
    for line in (out or "").splitlines():
        line = line.strip()
        if not line or line.startswith("whisper_") or line.startswith("system_info"):
            continue
        line = _WHISPER_STAMP.sub("", line).strip()
        if not line or _WHISPER_MARK.match(line):
            continue
        if text and not (_CJK.match(text[-1]) and _CJK.match(line[0])):
            text += " "
        text += line
    return text.strip()


@dataclass
class TelegramBridgeConfig(BridgeConfigBase):
    bot_token: str = ""
    stt_backend: str = "auto"


_NOISE_TOOLCALL_RE = re.compile(r'^[A-Z][\w\s]*\(.+\)$')
_NOISE_LINES_EXPAND_RE = re.compile(r'^(?:\.\.\. )?\+\d+\s+lines?\s+\(ctrl[+ ]o to expand\)')
_NOISE_MODE_RE = re.compile(r'\b(?:auto mode on|esc to interrupt|shift\+tab to cycle)\b')
_NOISE_THOUGHT_RE = re.compile(r'\b(?:thought|thinking) for \d+s\b')
_NOISE_SESSION_END_RE = re.compile(
    r'^[✻✢✳∗✽·●⏺•*─\-\s]{0,3}[a-z]+(?:ed|ing)\s+for\s+(?:\d+[hm]\s*)*\d+(?:\.\d+)?s?\b')
_NOISE_RATING_NUM_RE = re.compile(r'^\d+:\s*\w+')
_NOISE_RATING_OPT_RE = re.compile(r'\d+:\s*(?:bad|fine|good|dismiss)')
_TOOLCALL_PREFIX_RE = re.compile(r'^[A-Z][\w\s]*\(')
_NUMBERED_ITEM_RE = re.compile(r'\d+\.?\s')
_USERNAME_PREFIX_RE = re.compile(r'^(\w+):\s')
_MENU_ITEM_RE = re.compile(r'^(\d+)[\.\)]\s+(.+)$')
_MENU_END_RE = re.compile(r'esc|cancel|tab|enter', re.I)
_MENU_END_WORD_RE = re.compile(r'\b(?:esc|cancel|tab|enter)\b', re.I)
_KEY_HINT_TAIL_RE = re.compile(r'\s*\((?:esc|tab|shift\+tab|enter|[a-z])\)\s*$', re.I)
_MENU_CHROME_RE = re.compile(r'[◉○←→]|to adjust', re.I)
_MENU_ACTION_RE = re.compile(
    r'Action Required|Would you like|Do you want|approval|approve|permission', re.I)


def menu_options(lines) -> list:
    """[{"num", "text"}…] of the numbered menu waiting on screen (two items or more), else [].
    Shared by Telegram's menu push and the phone's /link/bots decision (see menu_block)."""
    return menu_block(lines)[0]


def menu_block(lines):
    """(options, first line, last line) of the menu being asked, or ([], -1, -1).
    - The last menu on the screen: earlier text may hold an answered menu scrolled up, or a
      numbered list in the agent's own answer (measured: Codex's update menu, offered over
      the approval under it).
    - A line indented under an option's text is that option, wrapped (measured: Claude Code,
      80 columns, a long folder; read as a new line it dropped the options above it). A cut
      at the screen's edge joins without a space, one between words with a space. Its own
      words may hold "(shift+tab)" or "description": only a footer's whole word ends it.
    - Its numbers run 1, 2, 3…: a list that starts later has its top off the screen."""
    width = max((len(ln.rstrip()) for ln in lines), default=0)
    edge = sum(1 for ln in lines if len(ln.rstrip()) >= width - 1) >= 2
    best, opts, first, last, col = ([], -1, -1), [], -1, -1, 0

    def done():
        nonlocal best
        if len(opts) >= 2 and all(int(o["num"]) == i + 1 for i, o in enumerate(opts)):
            best = (list(opts), first, last)
    for i, line in enumerate(lines):
        body = line.lstrip().lstrip('❯›').lstrip()
        m = _MENU_ITEM_RE.match(body)
        if m:
            if opts and m.group(1) == "1":
                done()
                opts = []
            if not opts:
                first = i
            opts.append({"num": m.group(1), "text": m.group(2).strip()})
            last, col = i, len(line) - len(body) + len(m.group(1)) + 2
        elif opts:
            text = line.strip()
            indent = len(line) - len(line.lstrip())
            if text and indent >= col - 1 and not _MENU_END_WORD_RE.search(_KEY_HINT_TAIL_RE.sub("", line)):
                cut = edge and len(lines[last].rstrip()) >= width - 1
                opts[-1]["text"] += ("" if cut else " ") + text
                last = i
            elif ('Esc to cancel' in line or 'Tab to' in line or not text) and len(opts) >= 2:
                done()
                opts = []
            elif text and not _MENU_END_RE.search(line) and not _MENU_CHROME_RE.search(line):
                opts = []
    done()
    return best

_RATE_LIMIT_RE = re.compile(
    r"hit your (?:session|usage) limit|/rate-limit-options|/usage-credits to finish",
    re.I)
_RATE_LIMIT_RESET_RE = re.compile(r'resets?\s+([^\n·]+?)(?:\s*[\|·]|$)', re.I | re.MULTILINE)
_RATE_LIMIT_CLEARED_RE = re.compile(r'limit\s+reset(?!s)\b', re.I)
_INPUT_BOX_RULE_RE = re.compile(r'^\s*[\u2500-\u257f\-=_]{20,}\s*$')
# conversation has moved on and the banner is scrollback — which never ages
_RATE_LIMIT_LIVE_TAIL = 6


class _OrderedSet:
    """Insertion-ordered set — `slot.sent_responses` 的容器。

    為什麼不是 `set`：去重集合同時要 O(1) membership **和確定的順序**。
    舊版是 plain set，兩處行為因此不確定：
      1. 溢位裁切 `set(list(s)[-100:])` 的「最後 100 筆」是任意迭代順序，
         可能丟掉最新的回覆、留下遠古的 → 舊內容重被判定為「沒送過」。
      2. superset/subset 迴圈 `for prev in list(s): … break` 先撞到誰是隨機的。
    P0-2 修好 pyte history 失明後會**刻意重掃 scrollback 尾端 64 行**，
    完全依賴這個集合擋重複；集合不可靠就會把「靜默丟訊」換成「隨機重複洗版」
    （SA A8 風險表明列，實作順序不可顛倒的理由）。dict 天生保序且 O(1)。
    """

    __slots__ = ("_d",)

    def __init__(self, items=()):
        self._d = dict.fromkeys(items)

    def add(self, item):
        self._d[item] = None

    def discard(self, item):
        self._d.pop(item, None)

    def __contains__(self, item):
        return item in self._d

    def __iter__(self):
        return iter(self._d)

    def __len__(self):
        return len(self._d)

    def __repr__(self):
        return f"_OrderedSet({list(self._d)!r})"


# below the viewport — stale "ghost" text that never gets cleared. `_live_tail`
_SCREEN_ROWS_DEFAULT = 50
_SCREEN_ROWS_MIN, _SCREEN_ROWS_MAX = 10, 200
_SCREEN_COLS_MIN, _SCREEN_COLS_MAX = 200, 500


def _screen_dims(cols, rows):
    """(cols, rows) for a slot's pyte screen, clamped to sane bounds.

    Unknown/absurd height falls back to the historical 50 rows — better a few
    ghost rows than a screen shorter than the viewport (which would clip the
    live footer outright)."""
    try:
        rows = int(rows or 0)
    except (TypeError, ValueError):
        rows = 0
    if not (_SCREEN_ROWS_MIN <= rows <= _SCREEN_ROWS_MAX):
        rows = _SCREEN_ROWS_DEFAULT
    try:
        cols = int(cols or 0)
    except (TypeError, ValueError):
        cols = 0
    cols = max(_SCREEN_COLS_MIN, min(cols, _SCREEN_COLS_MAX))
    return cols, rows


class SessionSlot:
    """One session registered with the bridge."""

    def __init__(self, sid: str, label: str, write_fn, index: int, peek_fn=None,
                 prepare_fn=None, cmd: str = "", cols: int = 0, rows: int = 0):
        self.sid = sid
        self.label = label
        self.cmd = cmd
        self.write_fn = write_fn
        self.peek_fn = peek_fn
        self.prepare_fn = prepare_fn
        self.index = index
        self.output_lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.last_output_time = 0
        self.first_output_time = 0
        self.sent_texts = []
        self.has_user_msg = False
        self.pending_menu = False
        self.pending_menu_options = []
        self.last_signal = ""
        self.awaiting_response = False
        self.pending_raw = ""
        self.expect_marker = False
        self.reply_start_marker = ""
        self.reply_end_marker = ""
        self.marker_prompt = ""
        self.turn_epoch = 0
        self.reply_markers = []
        self.marker_next_scan_ts = 0.0
        self.marker_scan_gen = -1
        self._fb_next_ts = 0.0
        self.msg_sent_ts = 0.0
        self.marker_forwarded = False
        self.turn_sent = []
        self.inject_pending = False
        self.last_extraction_ts = 0.0
        self.last_typing_ts = 0.0
        # cycle (v0.11.60) was wrong precisely because we never measured.
        self.last_extracted_text = ""
        self.recent_extractions = []
        self.last_write_ts = 0.0
        self.last_chunk_ts = 0.0
        self.stall_warned = False
        # slot. Used as cooldown so we don't spam the command while context
        self.last_compact_ts = 0.0
        self.last_notify_ts = 0.0
        self.ready_confirmed = False
        self.trust_prompt_sent = False
        self.screen_cols, self.screen_rows = _screen_dims(cols, rows)
        self.screen = pyte.HistoryScreen(self.screen_cols, self.screen_rows,
                                         history=800)
        self.stream = pyte.Stream(self.screen)
        self._history_offset = 0
        self._hist_scan_gen = -1
        self._dbg_clean_has = None
        self.sent_responses = _OrderedSet(("Understood.", "Understood"))
        # The Claude token gauge only changes when the session produces output,
        self.scan_dirty = True
        self._feed_gen = 0
        self._display_cache = None
        self._display_cache_gen = -1
        self._hb_next_ts = 0.0
        self._hb_count = 0
        self._hb_interval = 0.0
        self._hb_last_hash = ""
        self._hb_last_sent_ts = 0.0
        self._hb_quiet = False
        self._preview_count = 0
        self._preview_gen = -1
        self._preview_last = ""
        self._send_fail_warn_ts = 0.0


class TelegramBridge(BridgeBase):
    """
    Multi-session Telegram bridge.
    One bot manages all sessions. Users switch with slash commands.
    """

    PLATFORM = "telegram"

    def __init__(self, bridge_id: str, config: TelegramBridgeConfig, on_status_change=None, on_reload=None, on_close_session=None, on_restart=None, on_check_update=None, on_new_session=None, on_consume_init=None, on_model_info=None, on_agent_status=None, on_input_blocked=None,
                 on_answer_dialog=None):
        super().__init__(bridge_id, config, write_fn=None, on_status_change=on_status_change)
        self.bot_info = {}
        self._thread = None
        self._stop_event = threading.Event()
        # getMe did not get through at start (the network): a thread asks again until it does or stop() (issue #23)
        self.connecting = False
        self._connect_thread = None
        self._start_lock = threading.Lock()   # going live after a retry and stop() do not cross
        self._on_reload = on_reload
        self._on_close_session = on_close_session
        self._on_restart = on_restart
        self._on_check_update = on_check_update
        self._on_new_session = on_new_session
        self._on_model_info = on_model_info
        self._on_agent_status = on_agent_status
        self._on_input_blocked = on_input_blocked
        self._on_answer_dialog = on_answer_dialog
        self._offset = 0
        self._flush_thread = None
        self._watchdog_thread = None
        self._last_poll_tick = 0.0

        self.slots = {}
        self._slot_order = []
        self._user_active = {}
        self._user_chat = {}
        self._rate_limit_seen = {}
        self._slots_lock = threading.Lock()
        self._last_prune_ts = 0.0

        self._reaction_disabled = False
        self._reaction_fail = {}

        # before being forwarded to the session. token -> {text, user_id, chat_id}
        self._pending_voice = {}
        self._voice_seq = 0

        self._perf = {}
        self._perf_enabled = False
        self._perf_window_start = 0.0
        self._perf_ticks = 0

        self._flush_wake = threading.Event()

        #      = never re-fetched);
        self._update_queue = _queue.Queue()


    def _perf_t(self):
        """Return a monotonic start stamp when perf_debug is on, else None.

        getattr 而非直接取值：測試大量用 `object.__new__(TelegramBridge)` 造
        假 bridge，`__init__` 沒跑過。計時是純觀測，缺欄位時安靜關掉即可，
        不該讓被測路徑炸掉。"""
        return time.monotonic() if getattr(self, "_perf_enabled", False) else None

    def _perf_end(self, name: str, t0):
        """Accumulate elapsed time for phase `name` (no-op when t0 is None)."""
        if t0 is None:
            return
        dt = time.monotonic() - t0
        perf = getattr(self, "_perf", None)
        if perf is None:
            return
        b = perf.get(name)
        if b is None:
            perf[name] = [dt, 1]
        else:
            b[0] += dt
            b[1] += 1

    def _perf_maybe_emit(self):
        """Once per 60s: refresh the perf_debug flag and, if on, write a
        summary line (per-phase total ms + call count + mean µs) to the log."""
        now = time.monotonic()
        if self._perf_window_start == 0.0:
            self._perf_window_start = now
            try:
                self._perf_enabled = bool(_read_settings().get("perf_debug", False))
            except Exception:
                self._perf_enabled = False
            return
        if now - self._perf_window_start < 60.0:
            return
        window = now - self._perf_window_start
        if self._perf_enabled and self._perf:
            parts = []
            for name, (tot, cnt) in sorted(
                    self._perf.items(), key=lambda kv: kv[1][0], reverse=True):
                mean_us = (tot / cnt * 1e6) if cnt else 0.0
                parts.append(f"{name}={tot*1e3:.1f}ms/{cnt}x({mean_us:.0f}µs)")
            _blog(f"[perf] window={window:.0f}s ticks={self._perf_ticks} slots={len(self.slots)} "
                  + " ".join(parts) + "\n")
        self._perf.clear()
        self._perf_ticks = 0
        self._perf_window_start = now
        try:
            self._perf_enabled = bool(_read_settings().get("perf_debug", False))
        except Exception:
            self._perf_enabled = False


    _CMD_FILE = _os.path.join(_TMP_DIR, "shellframe_cmd.json")
    _RESULT_FILE = _os.path.join(_TMP_DIR, "shellframe_result.json")

    def _sfctl_call(self, cmd: str, args: dict = None, timeout: float = 5.0) -> dict:
        """Send a command to main.py via sfctl IPC and wait for result."""
        import os as _os
        try:
            _os.unlink(self._RESULT_FILE)
        except OSError:
            pass
        with open(self._CMD_FILE, 'w', encoding='utf-8') as f:
            json.dump({"cmd": cmd, "args": args or {}, "ts": time.time()}, f, ensure_ascii=False)
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(0.2)
            if _os.path.exists(self._RESULT_FILE):
                try:
                    with open(self._RESULT_FILE, encoding='utf-8') as f:
                        result = json.load(f)
                    _os.unlink(self._RESULT_FILE)
                    return result
                except (json.JSONDecodeError, IOError):
                    pass
        return {"success": False, "message": "Timeout waiting for main.py"}


    def register_session(self, sid: str, label: str, write_fn, peek_fn=None,
                         prepare_fn=None, cmd: str = "", cols: int = 0,
                         rows: int = 0):
        """Register a session tab with the bridge.

        cols/rows are the session's live PTY geometry — the virtual screen is
        built (or re-sized) to match, see _screen_dims."""
        if sid in self.slots and rows:
            # re-register must not reset a correctly sized screen back to the
            self.resize_session(sid, cols, rows)
        with self._slots_lock:
            if sid in self.slots:
                self.slots[sid].label = label
                self.slots[sid].write_fn = write_fn
                if peek_fn:
                    self.slots[sid].peek_fn = peek_fn
                if prepare_fn:
                    self.slots[sid].prepare_fn = prepare_fn
                if cmd:
                    self.slots[sid].cmd = cmd
                return
            idx = len(self._slot_order) + 1
            self.slots[sid] = SessionSlot(sid, label, write_fn, idx,
                                          peek_fn=peek_fn, prepare_fn=prepare_fn,
                                          cmd=cmd, cols=cols, rows=rows)
            self._slot_order.append(sid)
        self._apply_pending_routing(sid)

    def _apply_pending_routing(self, sid: str):
        """Apply a restart-time routing choice whose tab registered only now."""
        pending = getattr(self, "_pending_user_active", None) or {}
        applied = []
        for uid, psid in list(pending.items()):
            if psid != sid:
                continue
            pending.pop(uid, None)
            if uid not in self._user_active:
                self._user_active[uid] = sid
                applied.append(uid)
        pdef = getattr(self, "_pending_default_sid", None)
        if pdef and pdef == sid:
            self._pending_default_sid = None
            if not getattr(self, "_default_active_sid", None):
                self._default_active_sid = sid
                applied.append("default")
        if applied:
            _blog(f"[restore] late-applied {sid} → {applied}\n")
            try:
                self._save_state()
            except Exception:
                pass

    def resize_session(self, sid: str, cols: int, rows: int):
        """PTY resized → rebuild the slot's virtual screen at the new geometry.

        Not pyte's own screen.resize(): shrinking there deletes rows from the
        TOP (50→31 keeps rows 19-49), i.e. it throws the live viewport away and
        *keeps* the ghost rows — the exact opposite of what we need. Swapping in
        a fresh screen is safe because the same resize sends SIGWINCH to the
        CLI, which repaints the whole viewport within a second; scrollback is
        carried over so long-reply extraction keeps its history.
        """
        slot = self.slots.get(sid)
        if slot is None:
            return
        new_cols, new_rows = _screen_dims(cols, rows)
        if (new_cols == getattr(slot, "screen_cols", 0)
                and new_rows == getattr(slot, "screen_rows", 0)):
            return
        with slot.output_lock:
            old = slot.screen
            screen = pyte.HistoryScreen(new_cols, new_rows, history=800)
            try:
                screen.history.top.extend(old.history.top)
            except Exception:
                pass
            slot.screen = screen
            slot.stream = pyte.Stream(screen)
            slot.screen_cols, slot.screen_rows = new_cols, new_rows
            slot._feed_gen += 1
            slot._display_cache = None
            slot.scan_dirty = True
        _blog(f"[resize] {sid} virtual screen → {new_cols}x{new_rows}\n")

    def unregister_session(self, sid: str):
        """Remove a session from the bridge."""
        with self._slots_lock:
            self._remove_slots_locked([sid])

    def _remove_slots_locked(self, sids):
        """Remove slots while self._slots_lock is held."""
        removed = False
        gone_labels = {}
        for sid in sids:
            if sid in self.slots:
                slot = self.slots[sid]
                gone_labels[sid] = slot.label
                try:
                    tail = (self._live_tail(slot, rows=8) or "").strip()
                except Exception:
                    tail = ""
                _blog(f"[slot-gone] {sid} '{slot.label}' last screen:\n"
                      f"{tail[-800:]}\n")
                self.slots.pop(sid, None)
                removed = True
            if sid in self._slot_order:
                self._slot_order.remove(sid)
                removed = True
        if not removed:
            return
        for i, s in enumerate(self._slot_order):
            if s in self.slots:
                self.slots[s].index = i + 1
        reroutes = []
        for uid, active_sid in list(self._user_active.items()):
            if active_sid in self.slots:
                continue
            gone = gone_labels.get(active_sid, active_sid)
            if self._slot_order:
                self._user_active[uid] = self._slot_order[0]
                reroutes.append((uid, gone, self._slot_order[0]))
            else:
                del self._user_active[uid]
                reroutes.append((uid, gone, ""))
        if reroutes:
            threading.Thread(target=self._notify_active_slot_gone,
                             args=(reroutes,), daemon=True).start()
        default = getattr(self, '_default_active_sid', None)
        if default and default not in self.slots:
            self._default_active_sid = self._slot_order[0] if self._slot_order else ""

    def _prune_stale_slots(self, force: bool = False):
        """Drop bridge slots that main.py no longer considers alive/bridged."""
        now = time.time()
        if not force and now - self._last_prune_ts < 5.0:
            return
        self._last_prune_ts = now
        result = self._sfctl_call("list", timeout=1.2)
        if not result.get("success"):
            return
        sessions = ((result.get("details") or {}).get("sessions") or [])
        live = {
            s.get("sid") for s in sessions
            if s.get("sid") and s.get("alive") and s.get("bridge_enabled", True)
        }
        known = {s.get("sid") for s in sessions if s.get("sid")}
        with self._slots_lock:
            stale = [
                sid for sid in self._slot_order
                if sid not in live and (sid in known or sessions)
            ]
            if stale:
                self._remove_slots_locked(stale)

    def _notify_active_slot_gone(self, reroutes):
        """分頁在使用者手上消失（CLI 退出／分頁被關）→ 明講訊息改送去哪。

        舊版靜默把 _user_active 改指 _slot_order[0]：手機端只看得到 👀／🫡，
        下一則工作指令就悄悄落進別的分頁。日常使用中的實例：新開的分頁
        3 分鐘後死掉，接著丟的任務跑進另一個分頁，直到 /10 打不開才發現
        分頁不見了。跑在背景 thread：呼叫端還握著
        _slots_lock，而 tg_api 可能卡到 35s。"""
        for uid, gone_label, new_sid in reroutes:
            chat_id = self._user_chat.get(uid)
            if not chat_id:
                continue
            slot = self.slots.get(new_sid) if new_sid else None
            if slot is not None:
                body = (f"⚠ 分頁「{gone_label}」已經結束（CLI 退出或分頁被關）。\n"
                        f"之後的訊息會自動送到「{slot.label}」(/{slot.index})，"
                        f"要換請用下面的編號。\n\n{self._slot_menu_text(uid)}")
            else:
                body = (f"⚠ 分頁「{gone_label}」已經結束，"
                        "目前沒有其他分頁可以接手。")
            try:
                tg_api(self.config.bot_token, "sendMessage",
                       {"chat_id": chat_id, "text": body}, timeout=10)
            except Exception:
                pass

    def reorder_slots(self, ordered_sids: list):
        """Reorder session slots to match the given sid list. Reindexes /1, /2, etc."""
        with self._slots_lock:
            new_order = [s for s in ordered_sids if s in self.slots]
            for s in self._slot_order:
                if s not in new_order and s in self.slots:
                    new_order.append(s)
            self._slot_order = new_order
            for i, s in enumerate(self._slot_order):
                self.slots[s].index = i + 1

    def get_active_sid(self, user_id: int) -> str:
        """Get the active session for a user. Defaults to UI-selected or first slot."""
        self._prune_stale_slots()
        sid = next((x for x in (self._user_active.get(user_id), bridge_home.primary_slot(self)) if x in self.slots), "")
        if sid and sid in self.slots:
            return sid
        default = getattr(self, '_default_active_sid', None)
        if default and default in self.slots:
            return default
        if self._slot_order:
            return self._slot_order[0]
        return ""


    def start(self):
        """Connect: getMe, then the poll, flush, dispatch and watchdog threads.

        A getMe that fails for the token (getme_failure_is_lasting) is an error and the bridge stays off. One that fails
        for the network leaves it `connecting`: a thread asks again, 5 s doubling to 5 min, and goes on as below once it
        gets through, or ends when the bridge is stopped. Before, one failed getMe stopped the bridge for good: a watchdog
        self-reload during a network stall left Telegram down until the app was restarted (issue #23)."""
        if self.active or self.connecting:
            return

        self._load_rate_limit_seen()

        if not self.config.allowed_users:
            _blog("allowed_users is empty: every Telegram user is refused until someone pairs with /start <code>")

        self._stop_event.clear()
        token = self.config.bot_token
        if not token.isascii() or any(c.isspace() or not c.isprintable() for c in token):
            self._emit_status({"state": "error", "message": "Invalid bot token: it has a space or a character that cannot be in a token"})
            return
        result = tg_api(token, "getMe")
        if result.get("ok"):
            with self._start_lock:
                if self._stop_event.is_set():
                    return
                self._mark_live(result.get("result") or {})
            self._go_live()
            return
        if getme_failure_is_lasting(result):
            self._emit_status({"state": "error", "message": f"Invalid bot token: {result.get('description', 'unknown')}"})
            return
        why = str(result.get("description") or "unknown")[:200]
        _blog(f"[start] getMe did not get through ({why}): trying again in {GETME_RETRY_FIRST_S:.0f}s\n")
        self.connecting = True
        self._emit_status({"state": "connecting", "message": f"Telegram cannot be reached ({why}); trying again"})
        self._connect_thread = threading.Thread(target=self._connect_retry_loop, daemon=True)
        self._connect_thread.start()

    def _connect_retry_loop(self):
        """Ask getMe again until it gets through (then go live) or the bridge is stopped; a token failure ends it."""
        delay = GETME_RETRY_FIRST_S
        while not self._stop_event.wait(delay):
            result = tg_api(self.config.bot_token, "getMe")
            if result.get("ok"):
                with self._start_lock:
                    if self._stop_event.is_set():
                        return
                    self.connecting = False
                    self._mark_live(result.get("result") or {})
                _blog("[start] getMe got through: connected\n")
                self._go_live()
                return
            if getme_failure_is_lasting(result):
                with self._start_lock:
                    if self._stop_event.is_set():
                        return
                    self.connecting = False
                self._emit_status({"state": "error", "message": f"Invalid bot token: {result.get('description', 'unknown')}"})
                return
            delay = min(delay * 2, GETME_RETRY_MAX_S)
            _blog(f"[start] getMe still not through ({str(result.get('description') or '')[:120]}): next try in {delay:.0f}s\n")

    def _mark_live(self, bot_info: dict):
        """Under _start_lock: the bridge is running from here on, so a stop() after this point stops it."""
        self.bot_info = bot_info
        self.connected = True
        self.active = True
        self.paused = False

    def _go_live(self):
        """After _mark_live, outside the lock (network calls): commands, the threads, the status and the greeting."""
        self._set_bot_commands()

        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()

        self._flush_thread = threading.Thread(target=self._flush_loop, daemon=True)
        self._flush_thread.start()

        self._dispatch_thread = threading.Thread(target=self._dispatch_loop, daemon=True)
        self._dispatch_thread.start()

        self._watchdog_thread = threading.Thread(target=self._watchdog_loop, daemon=True)
        self._watchdog_thread.start()

        if self._stop_event.is_set():
            return
        self._emit_status({"state": "connected", "bot": self.bot_info.get("username", "")})

        bridge_home.announce_start(self)

    def stop(self):
        with self._start_lock:
            self.active = False
            self.connecting = False
            self._stop_event.set()
        self.connected = False
        self._persist_pending_updates()
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.0)
        self._emit_status({"state": "stopped"})

    def _set_bot_commands(self):
        """Register slash commands with Telegram.

        Order: numbered session switchers FIRST (v0.11.57 — the user mostly
        opens the picker to swap sessions, so /1 /2 ... should be the
        thumb-reachable top of the menu). Generic ops follow.

        Menu trimmed (v0.11.55): /help, /pause, /resume, /reload removed from
        the visible menu — reported they cluttered the picker without
        being used. Their handlers stay (typed by hand or from old shortcuts
        they still respond), they just aren't suggested.
        """
        commands = []
        with self._slots_lock:
            for sid in self._slot_order:
                slot = self.slots[sid]
                desc = f"Switch to {slot.label}"
                commands.append({
                    "command": str(slot.index),
                    "description": desc[:256],
                })
        commands.extend([
            {"command": "home", "description": "⭐ Back to the primary bot"},
            {"command": "fetch", "description": "Fetch latest AI reply"},
            {"command": "usage", "description": "Current tab AI usage (水位)"},
            {"command": "list", "description": "List sessions + bridge state"},
            {"command": "restart", "description": "Full app restart (sessions preserved)"},
            {"command": "update", "description": "Check & apply ShellBot updates"},
            {"command": "new", "description": "New session (default: claude)"},
            {"command": "rename", "description": "Rename tab: /rename <新名> 或 /rename <編號> <新名>"},
            {"command": "effort", "description": "調推理深度（claude/codex，inline 按鈕）"},
            {"command": "quiet", "description": "這一輪別再提醒進度（心跳靜音）"},
            {"command": "delay", "description": "排程晚點送 prompt：/delay 30m <prompt>；/delay 看清單"},
            {"command": "relaunch", "description": "重啟此分頁的 CLI 套用更新（接回對話）"},
            {"command": "link", "description": "跨機配對：/link pair、/link join <host> <碼>"},
            {"command": "group", "description": "角色群組（實驗性）：/group 看清單、/group <名稱> <訊息> 群發"},
            {"command": "close", "description": "Close current session (with confirm)"},
        ])
        # The claude-plugins-official telegram plugin shares this bot token
        cmds = commands[:30]
        tg_api(self.config.bot_token, "setMyCommands", {"commands": cmds})
        for uid in (self.config.allowed_users or []):
            tg_api(self.config.bot_token, "setMyCommands", {
                "commands": cmds,
                "scope": {"type": "chat", "chat_id": uid},
            })
        tg_api(self.config.bot_token, "setChatMenuButton", {
            "menu_button": {"type": "commands"},
        })

    def _slot_model_suffix(self, slot):
        """' · Opus 4.8 · xhigh' for a slot (mirrors the desktop sidebar
        badge), or '' when unknown / non-AI. Cheap; main.py mtime-caches."""
        # 不要各有一套狀態：日常使用中回報本地早就關掉了，TG 卻還在顯示一個
        if _read_settings().get("show_model_badge") is False:
            return ""
        if not self._on_model_info:
            return ""
        try:
            mi = self._on_model_info(slot.sid)
        except Exception:
            mi = None
        if not mi or not mi.get("name"):
            return ""
        eff = mi.get("effort")
        return f" · {mi['name']} · {eff}" if eff else f" · {mi['name']}"

    def refresh_commands(self):
        """Re-register commands after sessions change: returns at once, bridge_menu sends them."""
        bridge_menu.request(self)


    # Cooldown so multi-chunk extractions don't stack notifications.
    _COMPLETE_NOTIFY_COOLDOWN = 30.0

    def _maybe_notify_completion(self, slot):
        """Post a macOS banner when an AI session finishes a reply AND
        shellframe isn't in the foreground. Lets the user walk away (⌘H /
        ⌃⌥Space hidden) and come back when work's done.

        macOS only. Gated by settings.completion_notifications (default on).
        Click handler: osascript-originated banners reliably activate the
        sender .app bundle on click, so tapping it raises shellframe.
        """
        if _sys.platform != "darwin":
            return
        settings = _read_settings()
        if not settings.get("completion_notifications", True):
            return
        now = time.time()
        if now - getattr(slot, "last_notify_ts", 0.0) < self._COMPLETE_NOTIFY_COOLDOWN:
            return
        try:
            from AppKit import NSApp
            if NSApp is not None and NSApp.isActive():
                return
        except Exception:
            pass
        import desktop_notify
        if desktop_notify.recently(slot.sid):        # the status monitor's notice for this turn already went out
            return
        desktop_notify.note(slot.sid)
        slot.last_notify_ts = now
        label = (slot.label or slot.sid or "session").replace('"', "'")
        try:
            import subprocess as _sp
            script = (
                f'display notification "AI reply ready — click to view" '
                f'with title "ShellBot" '
                f'subtitle "{label}" '
                f'sound name "Glass"'
            )
            _sp.Popen(
                ["osascript", "-e", script],
                stdout=_sp.DEVNULL, stderr=_sp.DEVNULL,
            )
        except Exception as e:
            _blog(f"[notify] failed: {e}\n")

    def _signal_desktop_notify(self, slot, state: str, reason: str = ""):
        """Post a macOS banner for an explicit agent signal (GREEN/RED/YELLOW)
        so the user doesn't have to watch Telegram — the desktop pops『做完了／
        要我決策／卡住』. Reuses the osascript path from _maybe_notify_completion;
        unlike completion banners this fires even when ShellFrame is frontmost
        (the user may be on a different tab) but still respects the
        completion_notifications toggle. Called once per state transition
        (caller dedups via slot.last_signal). macOS only."""
        if _sys.platform != "darwin":
            return
        settings = _read_settings()
        if not settings.get("completion_notifications", True):
            return
        label = (slot.label or slot.sid or "session").replace('"', "'")
        reason = (reason or "").replace('"', "'")
        if state == "GREEN":
            title, body = f"✅ {label} 完成", "任務完成，可回收"
        elif state == "RED":
            title, body = f"🔴 {label} 需要你決策", "點開選單做決定"
        elif state == "YELLOW":
            title, body = f"🟡 {label} 卡住", (reason or "等待外部條件")
        else:
            return
        import desktop_notify
        if state == "GREEN" and desktop_notify.recently(slot.sid):    # one banner per finished turn
            return
        desktop_notify.note(slot.sid)
        try:
            import subprocess as _sp
            script = (
                f'display notification "{body}" '
                f'with title "{title}" '
                f'sound name "Glass"'
            )
            _sp.Popen(
                ["osascript", "-e", script],
                stdout=_sp.DEVNULL, stderr=_sp.DEVNULL,
            )
        except Exception as e:
            _blog(f"[signal-notify] failed: {e}\n")

    def _maybe_auto_compact(self, slot):
        """If this slot is a Claude Code session running low on context,
        auto-send `/compact` to summarise + free tokens. Gated behind
        settings.claude_auto_compact (default on) and a user-tunable
        percent threshold (default 15).

        Detection: matches the Claude status bar's "<model> … <N>% left"
        line in pyte screen's last rows. The model name in the same line
        (sonnet / opus / haiku / claude-…) is our signal that this is
        actually Claude Code and not some other CLI. We fire only while
        the slot is idle (no in-flight response, no recent PTY chunk),
        and obey a cooldown so post-compact settling doesn't re-trigger.
        """
        settings = _read_settings()
        if not settings.get('claude_auto_compact', True):
            return
        try:
            threshold = int(settings.get(
                'claude_auto_compact_threshold',
                self._AUTO_COMPACT_DEFAULT_THRESHOLD,
            ))
        except (TypeError, ValueError):
            threshold = self._AUTO_COMPACT_DEFAULT_THRESHOLD
        now = time.time()
        if now - getattr(slot, 'last_compact_ts', 0.0) < self._AUTO_COMPACT_COOLDOWN:
            return
        # Don't step on an in-flight response — /compact would land as the
        if slot.awaiting_response:
            return
        if slot.last_chunk_ts > 0 and now - slot.last_chunk_ts < 2.0:
            return
        # this is a real scan — clear the dirty flag so we don't re-render an
        _t_disp = self._perf_t()
        try:
            tail = '\n'.join(self._slot_display(slot)[-8:])
        except Exception:
            return
        finally:
            self._perf_end("screen_display", _t_disp)
        slot.scan_dirty = False
        m = self._CLAUDE_TOKEN_RE.search(tail)
        if not m:
            return
        try:
            pct_left = int(m.group(1))
        except (TypeError, ValueError):
            return
        if pct_left > threshold:
            return
        _blog(f"[auto-compact] sid={slot.sid} label={slot.label!r} "
              f"pct_left={pct_left} threshold={threshold} — sending /compact\n")
        slot.last_compact_ts = now
        try:
            slot.write_fn('/compact\r')
        except Exception as e:
            _blog(f"[auto-compact] write failed: {e}\n")

    def _send_typing(self, sid: str):
        """Send typing indicator to users watching this session.

        Throttled to 4s per slot (TG auto-clears the bubble at ~5s; the old
        unthrottled 0.5s flush-tick rhythm sent 10× the calls needed). Each
        recipient gets its own thread with a short 3s timeout so one slow
        chat can't stack latency onto the rest, and so the caller (flush
        loop / feed_output) never blocks waiting on TG."""
        slot = self.slots.get(sid)
        if not slot:
            return
        now = time.time()
        if now - slot.last_typing_ts < 4.0:
            return
        slot.last_typing_ts = now
        token = self.config.bot_token
        for uid, active_sid in list(self._user_active.items()):
            if active_sid != sid:
                continue
            chat_id = self._user_chat.get(uid)
            if not chat_id:
                continue
            threading.Thread(
                target=tg_api,
                args=(token, "sendChatAction",
                      {"chat_id": chat_id, "action": "typing"}),
                kwargs={"timeout": 3},
                daemon=True,
            ).start()

    # so we don't cry wolf on long-running AI tasks.
    _POPUP_OWNERS = frozenset({
        "CoreServicesUIAgent",
        "SecurityAgent",
        "universalAccessAuthWarn",
        # false "blocking popup" alarm; banners don't block foreground work and
        # actually block and are effectively never spurious.
        # whenever the model thinks for >25s. Real lock-screen blocking can't
    })

    # (loginwindow's 0x0, transparent transition surfaces) do not. Require a
    _POPUP_MIN_W = 120
    _POPUP_MIN_H = 60

    # 已驗證；🫡 於 2026-08-17 用真實 bot token 實測 setMessageReaction 回
    REACTION_SEEN = "👀"
    REACTION_DELIVERED = "🫡"
    _REACTION_FAIL_LIMIT = 3

    def _reactions_enabled(self) -> bool:
        """Emoji receipts on the user's own messages. Off unless asked for."""
        try:
            return bool(_read_settings().get("tg_reactions", False))
        except Exception:
            return False

    def _set_reaction(self, chat_id, message_id, emoji):
        """設 / 清一則訊息上的 reaction。emoji 傳 None 或 '' = 清空（T2）。

        硬性要求（repo 血案）：timeout=5、且**永遠在 slot.write_lock 之外**
        呼叫——tg_api 最長可以卡 35 秒，握著 write_lock 會把該分頁後續所有
        訊息排在一個死掉的 HTTPS 後面。

        perf 計時：**刻意不進 `_perf_*`**（SA A3.6 明文如此）。這是純網路往返、
        在背景 thread、不在 flush loop；一次 HTTPS 300ms 若計進 60s 摘要，
        會直接吃掉整條 150ms 的預算、把真正的 CPU 迴歸淹掉。改以 `[reaction]`
        log 行記錄延遲與失敗。"""
        if getattr(self, "_reaction_disabled", False) or not chat_id or not message_id:
            return False
        data = {"chat_id": chat_id, "message_id": message_id,
                "reaction": [{"type": "emoji", "emoji": emoji}] if emoji else []}
        t0 = time.time()
        resp = tg_api(self.config.bot_token, "setMessageReaction", data, timeout=5)
        if resp.get("ok"):
            self._reaction_fail.pop(chat_id, None)
            _blog(f"[reaction] {chat_id} msg={message_id} "
                  f"{emoji or 'clear'} ok ({(time.time() - t0) * 1000:.0f}ms)\n")
            return True
        desc = str(resp.get("description") or "")
        n = self._reaction_fail.get(chat_id, 0) + 1
        self._reaction_fail[chat_id] = n
        _blog(f"[reaction] {chat_id} {emoji or 'clear'} failed ({n}): {desc[:120]}\n")
        if n >= self._REACTION_FAIL_LIMIT and not self._reaction_disabled:
            self._reaction_disabled = True
            _blog("[reaction] disabled (TG API keeps rejecting)\n")
            try:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": ("送達回執（訊息上的 👀 / 🫡 標記）不可用——Telegram API "
                             "連續拒絕，已停用。訊息本身仍正常轉送。"),
                }, timeout=5)
            except Exception:
                pass
        return False

    def _react_async(self, chat_id, message_id, emoji):
        """背景 thread 版的 _set_reaction。不阻塞任何路徑。
        Clearing a reaction (emoji=None) is always allowed, so a receipt left by
        an earlier run is still tidied up after the setting is turned off."""
        if emoji is not None and not self._reactions_enabled():
            return
        if getattr(self, "_reaction_disabled", False) or not chat_id or not message_id:
            return
        threading.Thread(target=self._set_reaction,
                         args=(chat_id, message_id, emoji), daemon=True).start()

    def _detect_blocking_popup(self):
        """Return owner name of a visible system popup, or None.

        Uses CGWindowListCopyWindowInfo (no Accessibility/Screen Recording
        permission required for owner names). Returns None on non-macOS or
        if Quartz is unavailable so callers fall back to silence, not noise.
        """
        if _sys.platform != "darwin":
            return None
        try:
            from Quartz import (
                CGWindowListCopyWindowInfo,
                kCGWindowListOptionOnScreenOnly,
                kCGNullWindowID,
            )
        except Exception:
            return None
        try:
            wins = CGWindowListCopyWindowInfo(
                kCGWindowListOptionOnScreenOnly, kCGNullWindowID,
            ) or []
        except Exception:
            return None
        for w in wins:
            owner = w.get("kCGWindowOwnerName", "")
            if owner not in self._POPUP_OWNERS:
                continue
            if float(w.get("kCGWindowAlpha", 1.0)) <= 0.0:
                continue
            b = w.get("kCGWindowBounds", {}) or {}
            if (b.get("Width", 0) >= self._POPUP_MIN_W
                    and b.get("Height", 0) >= self._POPUP_MIN_H):
                return owner
        return None

    def _warn_stalled(self, sid: str, age_s: int):
        """Notify user that a session hasn't responded — but only when we
        can actually see a blocking popup. A plain long-running task should
        not trigger noise."""
        slot = self.slots.get(sid)
        if not slot:
            return
        label = slot.label or sid

        popup_owner = self._detect_blocking_popup()
        if not popup_owner:
            _blog(f"[stall] {label} no reply ~{age_s}s — no popup detected, staying silent\n")
            return

        msg = (f"⚠️ [{label}] no reply for ~{age_s}s\n"
               f"macOS popup detected ({popup_owner}) — bring shellframe to "
               f"the front and dismiss it.")

        target_chats = set()
        for uid, active_sid in list(self._user_active.items()):
            if active_sid == sid and uid in self._user_chat:
                target_chats.add(self._user_chat[uid])
        if not target_chats and self._slot_order and sid == self._slot_order[0]:
            for chat_id in self._user_chat.values():
                target_chats.add(chat_id)
        for chat_id in target_chats:
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id, "text": msg,
            })

        try:
            import subprocess as _sp
            note = (f'display notification "Session {label} stalled — '
                    f'{popup_owner} popup is blocking" '
                    f'with title "shellframe" sound name "Ping"')
            _sp.run(["osascript", "-e", note],
                    capture_output=True, timeout=3)
        except (FileNotFoundError, OSError, Exception):
            pass

    def feed_output(self, sid: str, raw_text: str):
        """Feed PTY output through virtual terminal for screen-based extraction."""
        if not self.active:
            return
        slot = self.slots.get(sid)
        if not slot:
            return
        with slot.output_lock:
            was_empty = slot.last_output_time == 0
            try:
                slot.stream.feed(raw_text)
            except Exception:
                pass
            slot.pending_raw += raw_text
            if len(slot.pending_raw) > self._PENDING_RAW_MAX:
                keep = slot.pending_raw[-self._PENDING_RAW_MAX:]
                starts = [m.get("start") for m in (getattr(slot, "reply_markers", None) or [])
                          if not m.get("answered")]
                starts.append(slot.reply_start_marker)
                for sm in dict.fromkeys(starts):
                    if sm and sm not in keep and sm in slot.pending_raw:
                        keep = sm + "\n" + keep
                slot.pending_raw = keep
            now_ts = time.time()
            slot.last_output_time = now_ts
            slot.last_chunk_ts = now_ts
            slot.scan_dirty = True
            slot._feed_gen += 1
            if was_empty or slot.first_output_time == 0:
                slot.first_output_time = now_ts
        self._flush_wake.set()
        if was_empty and slot.awaiting_response:
            threading.Thread(target=self._send_typing, args=(sid,), daemon=True).start()

    def _slot_display(self, slot):
        """Return slot.screen.display (list of rendered rows), cached against
        the slot's feed generation. Repeated reads of an unchanged screen skip
        pyte's full re-render. Best-effort: a concurrent feed just misses the
        cache, never corrupts (matches the existing lock-free display reads)."""
        gen = slot._feed_gen
        cache = slot._display_cache
        if cache is not None and slot._display_cache_gen == gen:
            return cache
        try:
            disp = list(slot.screen.display)
        except (IndexError, KeyError):
            return cache or []
        slot._display_cache = disp
        slot._display_cache_gen = gen
        return disp

    AI_MARKERS = ('• ', '⏺ ', '⏺')
    PROMPT_MARKERS = ('› ', '❯ ', '> ', '›', '❯')

    _FILTERED_RESPONSES = {"Understood.", "Understood"}


    # Claude Code status-bar token gauge:
    # We don't bind to colour / unicode bullets so the bar's many cosmetic
    _CLAUDE_TOKEN_RE = re.compile(
        r'(?:sonnet|opus|haiku|claude[-\s])[^%\n]{0,160}?(\d+)\s*%\s*left',
        re.IGNORECASE,
    )
    _AUTO_COMPACT_DEFAULT_THRESHOLD = 15
    _AUTO_COMPACT_COOLDOWN = 90.0

    _SPINNER_VERBS = {
        'Accomplishing', 'Actioning', 'Actualizing', 'Baking', 'Brewing',
        'Calculating', 'Cerebrating', 'Churning', 'Clauding', 'Coalescing',
        'Cogitating', 'Computing', 'Conjuring', 'Considering', 'Cooking',
        'Crafting', 'Creating', 'Crunching', 'Deliberating', 'Determining',
        'Doing', 'Effecting', 'Finagling', 'Forging', 'Forming',
        'Generating', 'Hatching', 'Herding', 'Honking', 'Hustling',
        'Ideating', 'Inferring', 'Manifesting', 'Marinating', 'Moseying',
        'Mulling', 'Mustering', 'Musing', 'Noodling', 'Percolating',
        'Pondering', 'Processing', 'Puttering', 'Reticulating', 'Ruminating',
        'Schlepping', 'Shucking', 'Simmering', 'Smooshing', 'Spinning',
        'Stewing', 'Synthesizing', 'Thinking', 'Transmuting', 'Vibing',
        'Working',
        'Channelling', 'Undulating', 'Gitifying', 'Unfurling', 'Sautéing',
    }

    @staticmethod
    def _is_tool_call(text):
        """Detect tool calls: ToolName(params) pattern."""
        if _TOOLCALL_PREFIX_RE.match(text):
            return True
        if text.startswith(('Searching ', 'Searched ')):
            return True
        if text.startswith('⎿'):
            return True
        return False

    @staticmethod
    def _ai_marker_prefix(line: str) -> str:
        """Return the AI marker only when it starts at column 0.

        Codex echoes TG prompts as a wrapped terminal prompt. Continuation
        lines are indented, so bullet-list items from ShellFrame's TG
        preamble look like "  • `sfctl reload` ..." after rendering. If we
        strip indentation before marker detection, those prompt bullets are
        misread as assistant replies and the bridge forwards the preamble
        plus tool/status noise back to Telegram.
        """
        if line != line.lstrip():
            return ""
        for marker in TelegramBridge.AI_MARKERS:
            if line.startswith(marker):
                return marker
        return ""

    @staticmethod
    def _is_bridge_noise_line(text: str) -> bool:
        """Drop ShellFrame/TG prompt echoes and Codex TUI status/tool lines."""
        s = (text or "").strip()
        if not s:
            return True
        lower = s.lower()
        if (
            lower.startswith("[tg] replying to telegram mobile")
            or lower.startswith("you can self-modify shellframe")
            or lower.startswith("asked. apply changes with:")
            or lower.startswith("straightforward asks")
            or lower.startswith("bump `version.json`")
            or "hot-reload bridge_telegram.py" in lower
            or "full restart for main.py" in lower
        ):
            return True
        if _NOISE_TOOLCALL_RE.match(s):
            return True
        if _NOISE_LINES_EXPAND_RE.match(lower):
            return True
        if _NOISE_MODE_RE.search(lower):
            return True
        if _NOISE_THOUGHT_RE.search(lower):
            return True
        if s.startswith(('└', '╰', '⎿')):
            return True
        if _NOISE_SESSION_END_RE.match(lower):
            return True
        if 'how is claude doing this session' in lower:
            return True
        if _NOISE_RATING_NUM_RE.match(s) and _NOISE_RATING_OPT_RE.search(lower):
            return True
        return False

    _HISTORY_SATURATED_TAIL = 64

    def _extract_new_text(self, slot):
        """Scan screen + scrollback history for AI responses not yet sent.

        Logic:
        1. Combine scrollback history (lines scrolled off top) + current screen
        2. Find a line starting with AI_MARKERS (• / ⏺) = start of response block
        3. Collect ALL subsequent lines until hitting a prompt marker (› / ❯) or another AI marker
        4. Join collected lines as one response; skip if already in sent_responses
        """
        if not isinstance(slot.sent_responses, _OrderedSet):
            slot.sent_responses = _OrderedSet(slot.sent_responses)

        all_lines = []

        htop = slot.screen.history.top
        hlen = len(htop)
        cols = slot.screen.columns
        if slot._history_offset > hlen:
            slot._history_offset = 0
        start = slot._history_offset
        maxlen = getattr(htop, "maxlen", None) or 0
        if maxlen and hlen >= maxlen:
            gen = getattr(slot, "_feed_gen", 0)
            if gen != slot._hist_scan_gen:
                slot._hist_scan_gen = gen
                start = min(start, max(0, hlen - self._HISTORY_SATURATED_TAIL))
        if start < hlen:
            for hist_line in itertools.islice(htop, start, hlen):
                text = "".join(hist_line[col].data for col in range(cols)).rstrip()
                all_lines.append(text)
            slot._history_offset = hlen

        _t_disp = self._perf_t()
        for line in self._slot_display(slot):
            all_lines.append(line.rstrip())
        self._perf_end("screen_display", _t_disp)

        blocks = []
        current_block = None

        for line in all_lines:
            stripped = line.rstrip().strip()

            if any(stripped.startswith(s) for s in ('✻ ', '✢ ', '✳ ', '∗ ', '✽ ', '· ')):
                continue
            first_word = stripped.split('…')[0].split('(')[0].split(' ')[0].rstrip('.')
            if first_word in self._SPINNER_VERBS:
                continue

            if stripped.startswith(self.PROMPT_MARKERS):
                after_prompt = stripped.lstrip('›❯ ')
                if current_block is not None and _NUMBERED_ITEM_RE.match(after_prompt):
                    current_block.append(after_prompt)
                else:
                    if current_block is not None:
                        blocks.append((current_block, True))
                        current_block = None
                continue

            marker_hit = False
            marker = self._ai_marker_prefix(line.rstrip())
            if marker:
                if current_block is not None:
                    blocks.append((current_block, True))
                current_block = [stripped[len(marker):].strip()]
                marker_hit = True

            if marker_hit:
                continue

            if current_block is not None:
                current_block.append(stripped)

        # Don't forget the last block — 沒有被任何東西終結，內容可能還在長
        if current_block is not None:
            blocks.append((current_block, False))

        new_texts = []
        for block_lines, block_closed in blocks:
            while block_lines and not block_lines[-1]:
                block_lines.pop()
            while block_lines and not block_lines[0]:
                block_lines.pop(0)

            if not block_lines:
                continue

            block_lines = [l for l in block_lines if not (
                (l and all(c in '─━═│║╭╮╰╯┌┐└┘ |-_' for c in l)) or
                self._is_bridge_noise_line(l) or
                l.strip().startswith('⎿') or
                l.strip().startswith('Sources:') or
                l.strip().startswith('- http')
            )]
            while block_lines and not block_lines[-1]:
                block_lines.pop()
            while block_lines and not block_lines[0]:
                block_lines.pop(0)
            if not block_lines:
                continue

            text = '\n'.join(block_lines)

            for sent in slot.sent_texts:
                m = _USERNAME_PREFIX_RE.match(sent)
                if m:
                    prefix = m.group(0)
                    if text.startswith(prefix):
                        text = text[len(prefix):]
                        block_lines[0] = block_lines[0][len(prefix):]
                    break

            first_line = block_lines[0].strip() if block_lines else ""
            if text.strip() in self._FILTERED_RESPONSES:
                slot.sent_responses.add(text)
                continue
            if self._is_tool_call(first_line):
                slot.sent_responses.add(text)
                continue

            if text in slot.sent_responses:
                continue
            already_sent = False
            supersets = []
            for prev in slot.sent_responses:
                if text in prev:
                    already_sent = True
                    break
                if prev in text:
                    supersets.append(prev)
            if already_sent:
                continue
            # ── B-1（QA Blocker）：內容還在增長時，不要把每一版都當「加長版、該送」──
            if supersets and not block_closed:
                continue
            for prev in supersets:
                slot.sent_responses.discard(prev)

            ECHO_CHUNK_MIN = 30
            is_echo = False
            nr = text.replace(' ', '').replace('\n', '').lower()
            for sent in slot.sent_texts:
                ns = sent.replace(' ', '').lower()
                if not ns or len(nr) <= 3:
                    continue
                if nr in ns or ns[:25] in nr:
                    is_echo = True
                    break
                if len(ns) >= ECHO_CHUNK_MIN:
                    step = 5
                    for i in range(0, len(ns) - ECHO_CHUNK_MIN + 1, step):
                        if ns[i:i + ECHO_CHUNK_MIN] in nr:
                            is_echo = True
                            break
                    if is_echo:
                        break
            if is_echo:
                continue

            new_texts.append(text)

        for text in new_texts:
            slot.sent_responses.add(text)
        if len(slot.sent_responses) > 200:
            slot.sent_responses = _OrderedSet(list(slot.sent_responses)[-100:])

        if not new_texts:
            rate_limit_active = _RATE_LIMIT_RE.search(
                "\n".join(l.rstrip() for l in self._slot_display(slot)))
            if not rate_limit_active:
                menu = self._detect_menu_prompt(slot)
                if menu and menu not in slot.sent_responses:
                    slot.sent_responses.add(menu)
                    slot.pending_menu = True
                    new_texts.append(menu)
        else:
            slot.pending_menu = False
            slot.pending_menu_options = []

        return new_texts

    _MAX_INFLIGHT_MARKERS = 3
    _INFLIGHT_MARKER_TTL = 600.0

    def _begin_turn(self, slot, marker=None, track_texts=()):
        """Arm a new user turn on `slot` atomically (under output_lock).

        marker: {"start","end","prompt"} when the reply comes back between reply
        markers, else None. track_texts: what we inject this turn, for the echo
        filter. Everything the flush loop reads to decide "is this a new turn,
        which marker, should I fall back" changes in one locked step, and the
        turn number moves so a commit still in flight for an older turn can tell
        its reset no longer applies.
        """
        now = time.time()
        with slot.output_lock:
            slot.turn_epoch = getattr(slot, "turn_epoch", 0) + 1
            inflight = [m for m in (getattr(slot, "reply_markers", None) or [])
                        if not m.get("answered")
                        and now - m.get("ts", now) < self._INFLIGHT_MARKER_TTL
                        ][-self._MAX_INFLIGHT_MARKERS:]
            if marker and inflight:
                slot.reply_markers = inflight + [
                    dict(marker, epoch=slot.turn_epoch, answered=False, ts=now)]
            else:
                slot.pending_raw = ""
                slot.first_output_time = 0
                slot.last_output_time = 0
                slot.reply_markers = ([dict(marker, epoch=slot.turn_epoch, answered=False, ts=now)]
                                      if marker else [])
            slot.msg_sent_ts = now
            slot.has_user_msg = True
            slot.awaiting_response = True
            slot.turn_sent = []
            slot._hb_next_ts = 0.0
            slot._hb_count = 0
            slot._hb_interval = 0.0
            slot._hb_last_hash = ""
            slot._hb_last_sent_ts = 0.0
            slot._hb_quiet = False
            slot._preview_count = 0
            slot._preview_gen = -1
            slot._preview_last = ""
            if marker:
                slot.expect_marker = True
                slot.reply_start_marker = marker["start"]
                slot.reply_end_marker = marker["end"]
                slot.marker_prompt = marker.get("prompt", "")
                slot.marker_next_scan_ts = 0.0
                slot.marker_scan_gen = -1
                slot._fb_next_ts = 0.0
                slot.marker_forwarded = False
            else:
                slot.expect_marker = False
                slot.reply_start_marker = ""
                slot.reply_end_marker = ""
                slot.marker_prompt = ""
            slot.sent_texts.extend(t for t in track_texts if t)
            if len(slot.sent_texts) > 30:
                slot.sent_texts = slot.sent_texts[-30:]
            slot.last_write_ts = now
            slot.stall_warned = False
        return slot.turn_epoch

    @staticmethod
    def _marker_spans(clean_raw: str, start_m: str, end_m: str):
        """Return [(start_idx, end_idx, inner_text)] for every start→end pair in
        order. A trailing start with no matching end yields end_idx=-1 (an
        in-progress reply still streaming).

        Each end is paired with the NEAREST preceding start (tightest block),
        not the first one seen. A TUI repaint can re-emit a fresh start marker
        while an earlier block is still open in the linearized stream; greedy
        first-start→end pairing would then swallow everything in between
        (duplicate scroll frames, the composer footer). Pairing the last start
        before each end keeps the span to the actual reply."""
        spans = []
        i = 0
        n = len(start_m)
        m = len(end_m)
        while True:
            e = clean_raw.find(end_m, i)
            if e < 0:
                s = clean_raw.find(start_m, i)
                if s >= 0:
                    spans.append((s, -1, ""))
                break
            s = clean_raw.rfind(start_m, i, e)
            if s < 0:
                i = e + m
                continue
            spans.append((s, e, clean_raw[s + n:e]))
            i = e + m
        return spans

    def _pick_marker_reply(self, slot, allow_inprogress: bool):
        """Choose the real marked reply from the raw PTY buffer, robust across
        streaming repaints and the wrapper instruction's own echoed example.

        Collects ALL [[start]]…[[end]] pairs, drops any whose content is part of
        the injected instruction text (the echoed "{start} 和 {end}" example that
        used to leak as a bare 「和」), and returns the LAST complete real reply.
        Returns (reply, has_open) where has_open means a newer reply is still
        streaming (unclosed start) — callers wait for it unless forcing.
        """
        if not slot.expect_marker or not slot.reply_start_marker or not slot.reply_end_marker:
            return "", False
        raw = slot.pending_raw
        if slot.peek_fn:
            try:
                raw += "\n" + (slot.peek_fn() or "")
            except Exception:
                pass
        clean_raw = normalize_reply_markers(strip_ansi(raw, sent_texts=[]))
        if getattr(self, "_perf_enabled", False):
            slot._dbg_clean_has = slot.reply_start_marker in clean_raw
        entries = [m for m in (getattr(slot, "reply_markers", None) or [])
                   if m.get("start") and m.get("end")]
        if not entries or entries[-1]["start"] != slot.reply_start_marker:
            entries = [{"start": slot.reply_start_marker, "end": slot.reply_end_marker,
                        "prompt": getattr(slot, "marker_prompt", "") or "",
                        "epoch": getattr(slot, "turn_epoch", 0)}]
        sent = getattr(slot, "sent_responses", ())
        slot._picked_marker = None
        last = ("", False)
        for entry in entries:
            reply, has_open = self._marker_entry_reply(clean_raw, entry)
            if reply and reply not in sent:
                slot._picked_marker = entry
                return reply, has_open
            last = (reply, has_open)
        return last

    def _marker_entry_reply(self, clean_raw: str, entry: dict):
        """Last complete reply between one marker pair, and whether a newer one is
        still streaming (unclosed start). Drops spans whose content is part of the
        injected instruction (the echoed "{start} 和 {end}" example)."""
        start_m, end_m = entry["start"], entry["end"]
        spans = self._marker_spans(clean_raw, start_m, end_m)
        has_open = any(e < 0 for _, e, _ in spans)
        instr_n = (entry.get("prompt") or "").replace(" ", "")
        candidates = []
        for _, e, inner in spans:
            if e < 0:
                continue
            cleaned = clean_mobile_marker_response(inner, (start_m, end_m))
            if not cleaned:
                continue
            # instruction prose (e.g. bare 「和」). Real replies are never a
            if instr_n and cleaned.replace(" ", "") in instr_n:
                continue
            candidates.append(cleaned)
        if not candidates:
            return "", has_open
        return candidates[-1], has_open

    _PENDING_RAW_MAX = 120000

    _MARKER_RESCAN_INTERVAL = 3.0
    _MARKER_PROBE_TAIL = 16384
    _MARKER_PROBE_BACKOFF = 15.0

    _OPEN_SPAN_WAIT_S = 30.0

    def _is_forward_noise_line(self, s: str) -> bool:
        """轉發前最後防線：marker token 行、turn 結束 footer、含分頁標題的
        分隔線——這些是畫面 chrome 不是回覆內容（回報 2026-07-24 截圖：
        [[TG_REPLY]]／✳ Cogitated for…／「──── 標題 ──」全混進 TG 訊息）。"""
        s = (s or "").strip()
        if "TG_REPLY_" in s:
            return True
        if _TUI_SENTINEL_RE.search(s):
            return True
        rule_chars = sum(c in "─━—═-" for c in s)
        return rule_chars >= 6 and rule_chars >= len(s.replace(" ", "")) * 0.5

    _MAX_FOLLOWUPS = 3
    _FOLLOWUP_CAP_NOTICE = ("（這個分頁後續輸出太多，已停止自動轉發這一輪。"
                            "要看最新內容請用 /fetch）")

    @staticmethod
    def _end_marker_turn(slot):
        """Stop listening for this turn's reply markers. Caller holds output_lock."""
        slot.pending_raw = slot.reply_start_marker = slot.reply_end_marker = ""
        slot.marker_prompt, slot.expect_marker, slot.has_user_msg = "", False, False
        slot.reply_markers = []
        slot.marker_next_scan_ts, slot.marker_scan_gen, slot._fb_next_ts = 0.0, -1, 0.0

    def _try_marker_extract(self, slot, now: float, total: float) -> str:
        """Throttled, dirty-gated marker extraction for the flush-loop hot path.

        Runs ONE _pick_marker_reply pass (the old code ran it twice — once
        normal, once force). A failed scan re-arms only after
        _MARKER_RESCAN_INTERVAL AND once new PTY bytes landed (_feed_gen
        advanced): rescanning an unchanged buffer can't find a marker that
        wasn't there. Streaming guard preserved: an unclosed start marker
        means a newer reply is still painting — wait for it, unless we've
        been waiting `total` ≥ 30s (force: take the last complete reply)."""
        if now < slot.marker_next_scan_ts:
            return ""
        gen = getattr(slot, "_feed_gen", 0)
        if gen == slot.marker_scan_gen:
            return ""
        # 丟訊（那是這個檔案修了一整輪的東西）。marker token 的 `TG_REPLY_`
        probe = (slot.reply_start_marker or "")[:9]
        if probe and probe not in slot.pending_raw:
            tail = slot.pending_raw[-self._MARKER_PROBE_TAIL:]
            if probe not in strip_ansi(tail, sent_texts=[]):
                slot.marker_next_scan_ts = now + self._MARKER_PROBE_BACKOFF
                slot.marker_scan_gen = gen
                return ""
        reply, has_open = self._pick_marker_reply(slot, allow_inprogress=False)
        miss_reason = ""
        waited_since_msg = now - (getattr(slot, "msg_sent_ts", 0.0) or now)
        if has_open and waited_since_msg < self._OPEN_SPAN_WAIT_S:
            reply = ""
            miss_reason = "open-span-wait"
        if reply and reply in getattr(slot, "sent_responses", ()):
            reply = ""
            miss_reason = "dup"
        if (reply and getattr(slot, "marker_forwarded", False)
                and bridge_delivery.repaint_of(reply, getattr(slot, "turn_sent", ()))):
            reply = ""
            miss_reason = "repaint"
        if not reply:
            if getattr(self, "_perf_enabled", False):
                raw_has = slot.reply_start_marker in slot.pending_raw
                clean_has = getattr(slot, "_dbg_clean_has", None)
                _blog(f"[marker-miss] {slot.sid} raw={raw_has} clean={clean_has} "
                      f"rawlen={len(slot.pending_raw)} gen={gen} open={has_open}"
                      f" why={miss_reason or 'no-span'}\n")
            slot.marker_next_scan_ts = now + self._MARKER_RESCAN_INTERVAL
            slot.marker_scan_gen = gen
            return ""
        slot.marker_next_scan_ts = 0.0
        slot.marker_scan_gen = -1
        return reply

    _MARKER_FALLBACK_SECS = 30.0

    def _marker_fallback_text(self, slot) -> str:
        """marker 抽取失敗時的兜底回覆文字：等同 /fetch 讀的最後一則 AI 回應
        （_peek_last_response），但清掉任何殘留的 [[TG_REPLY_xxx]] token 與
        wrapper 指示回顯，避免把 marker 碎片或指示原文送給使用者。回 '' 表示
        連畫面上都沒有可轉發的內容（此時維持原本的等待，不亂送）。"""
        try:
            raw = self._peek_last_response(slot) or ""
        except Exception:
            return ""
        if not raw.strip():
            return ""
        cleaned = _REPLY_MARKER_TOKEN_RE.sub("", raw)
        # 指示比對基準也要先去掉 marker token（畫面上的指示回顯已被上面清掉
        # token），否則兩邊對不上、指示原文會被誤當回覆送出。
        instr = _REPLY_MARKER_TOKEN_RE.sub(
            "", getattr(slot, "marker_prompt", "") or "").replace(" ", "")
        kept = []
        for ln in cleaned.splitlines():
            s = ln.strip()
            if not s:
                continue
            if instr and s.replace(" ", "") in instr:
                continue
            if self._is_forward_noise_line(s):
                continue
            kept.append(s)
        return "\n".join(kept).strip()

    # inline inside prose) never match.
    _SIGNAL_RE = re.compile(
        r'^[\s>❯›⏺•*\-]*\[\[\s*SF\s*:\s*(WORKING|GREEN|RED|YELLOW)\s*'
        r'(?::\s*([^\]]*?))?\s*\]\]\s*$',
        re.IGNORECASE)

    def _detect_and_fire_signal(self, slot, new_lines):
        """Detect a [[SF:STATE]] transition in freshly extracted lines and,
        once per transition, fire its notifications: a macOS desktop banner
        (GREEN/RED/YELLOW) and — for GREEN/YELLOW — a Telegram banner broadcast
        to every known chat. RED's TG side is the existing numbered-menu push.

        Broadcasts rather than routing by active tab because a master-delegated
        worker has no active-chat mapping (has_user_msg stays False) — yet its
        「done / stuck」signal is exactly what the user wants pushed proactively.
        Returns new_lines with the raw marker line(s) stripped out."""
        sig_state, sig_reason, kept = self._detect_signal_in_lines(new_lines)
        if sig_state and sig_state != getattr(slot, "last_signal", ""):
            slot.last_signal = sig_state
            if sig_state == "RED" and not slot.has_user_msg:
                bridge_home.push_decision(self, slot, sig_reason)
            _blog(f"[signal] {slot.sid} state={sig_state} reason={sig_reason!r}\n")
            try:
                import api_server
                extra = {}
                if sig_state == "RED":
                    self._detect_menu_prompt(slot)
                    extra = {"role": bridge_home.role_of(self, slot.sid), "options": [
                        {"n": int(o["num"]), "text": o["text"]} for o in slot.pending_menu_options or []]}
                api_server.EVENT_BUS.push(
                    sid=slot.sid,
                    label=getattr(slot, "label", slot.sid),
                    state=sig_state,
                    reason=sig_reason,
                    **extra,
                )
            except Exception as e:
                _blog(f"[signal-api] {slot.sid} failed: {e}\n")
            try:
                self._signal_desktop_notify(slot, sig_state, sig_reason)
            except Exception as e:
                _blog(f"[signal-notify] {slot.sid} failed: {e}\n")
            banner = ""
            if sig_state == "GREEN":
                banner = f"✅ {slot.label} 已完成（可回收）"
            elif sig_state == "YELLOW":
                banner = (f"🟡 {slot.label} 卡住"
                          + (f"：{sig_reason}" if sig_reason else ""))
            if banner:
                for chat_id in set(self._user_chat.values()):
                    try:
                        r = tg_api(self.config.bot_token, "sendMessage",
                                   {"chat_id": chat_id, "text": banner})
                        tg_reply_route.note_tab(self, slot.sid, chat_id, banner, r)
                        _blog(f"[signal-tg] {slot.sid} {sig_state} "
                              f"chat={chat_id} ok={r.get('ok')}\n")
                    except Exception as e:
                        _blog(f"[signal-tg] {slot.sid} failed: {e}\n")
        return kept

    def _detect_signal_in_lines(self, lines):
        """Scan a list of freshly extracted output lines for [[SF:STATE]] /
        [[SF:STATE:reason]] markers. Returns (state_upper, reason, kept_lines)
        where kept_lines is the input with all marker-only lines removed (so the
        raw marker is never forwarded to TG as noise). The LAST marker wins —
        WORKING is printed at turn start, GREEN/RED/YELLOW at turn end."""
        state, reason = "", ""
        kept = []
        for line in lines:
            m = self._SIGNAL_RE.match(line)
            if m:
                state = m.group(1).upper()
                reason = (m.group(2) or "").strip()
            else:
                kept.append(line)
        return state, reason, kept

    _A2A_RE = re.compile(
        r'^[\s>❯›⏺•*\-]*\[\[\s*SF\s*:\s*TO\s*:\s*([^|\]]+?)\s*\|\s*(.+?)\s*\]\]\s*$',
        re.IGNORECASE | re.DOTALL)

    def _detect_and_route_a2a(self, slot, new_lines):
        """Scan freshly extracted lines for [[SF:TO:role|text]] markers and hand
        the text to that role's tab. Returns new_lines with marker lines stripped
        so they are never forwarded to Telegram as noise.

        Gated by settings.experimental_a2a; a no-op otherwise. Every decision,
        including refusals, goes through agent_link.authorize() and is recorded
        there — delivery writes into another agent's prompt, so it is worth being
        able to answer 'who told it to do that' afterwards."""
        if agent_link is None or not new_lines:
            return new_lines
        try:
            enabled = bool(_read_settings().get("experimental_a2a", False))
        except Exception:
            return new_lines
        if not enabled:
            return [ln for ln in new_lines if not self._A2A_RE.match(ln)]

        kept = []
        from_sid = getattr(slot, "sid", "") or ""
        from_label = getattr(slot, "label", None) or from_sid
        for line in new_lines:
            m = self._A2A_RE.match(line)
            if not m:
                kept.append(line)
                continue
            to_role = (m.group(1) or "").strip()
            text = (m.group(2) or "").strip()
            try:
                self._route_a2a(from_sid, from_label, to_role, text)
            except Exception as e:
                _blog(f"[a2a] {from_sid} route failed: {e}\n")
        return kept

    def _route_a2a(self, from_sid: str, from_label: str, to_role: str, text: str):
        """規則在 a2a_host。目標可以是角色，也可以是 peer/角色。"""
        try:
            self._sfctl_call("a2a_send", {
                "target": to_role, "text": text,
                "from_sid": from_sid, "from_label": from_label,
            }, timeout=30.0)
        except Exception as e:
            _blog(f"[a2a] {from_sid} route failed: {e}\n")

    def _detect_menu_prompt(self, slot) -> str:
        """Detect a numbered menu prompt waiting for user input.
        Returns formatted menu string or empty if none found."""
        lines = [l.rstrip() for l in self._slot_display(slot)]
        slot.pending_menu_options = menu_options(lines)
        if slot.pending_menu_options:
            is_action = _MENU_ACTION_RE.search("\n".join(lines))
            title = "待決策：請選一個動作" if is_action else "請選一個選項"
            return f"❓ {title}\n" + "\n".join(f"{o['num']}. {o['text']}" for o in slot.pending_menu_options)
        return ""

    @staticmethod
    def _rate_limit_signature(info: dict) -> str:
        """Identity of one rate-limit episode.

        The reset time alone is not enough — a limit hit twice in the same
        window carries the same time — so the banner line rides along, and the
        interactive flag distinguishes a plain banner from a menu that wants an
        answer.
        """
        return "|".join((info.get("reset", ""),
                         "1" if info.get("interactive") else "0",
                         info.get("signal", "")))

    def _detect_rate_limit(self, slot):
        """Scan the live screen for Claude rate-limit / session-limit signals.

        Reads directly from _slot_display (not from the _extract_new_text path
        which filters ⎿ lines) so the banner is never missed.

        A banner that is merely *visible* is not an episode: the text stays on
        screen for the rest of the conversation, so the match is only taken as
        live when nothing below it says the window rolled over and the prompt
        is still close underneath.

        Returns {"reset": str|"", "interactive": bool, "signal": str} on match,
        or None when no live rate-limit signal is on screen.
        """
        rows = [l.rstrip() for l in self._slot_display(slot)]
        hit_idx = -1
        for i, row in enumerate(rows):
            if _RATE_LIMIT_RE.search(row):
                hit_idx = i
        if hit_idx < 0:
            return None
        for row in rows[hit_idx + 1:]:
            if _RATE_LIMIT_CLEARED_RE.search(row):
                return None
        box_top = len(rows)
        rule_idx = [i for i, row in enumerate(rows) if _INPUT_BOX_RULE_RE.match(row)]
        for a, b in zip(rule_idx, rule_idx[1:]):
            if b - a <= 12:
                box_top = a
        if sum(1 for row in rows[hit_idx + 1:box_top] if row.strip()) > _RATE_LIMIT_LIVE_TAIL:
            return None
        screen_text = "\n".join(rows)
        reset = ""
        m = _RATE_LIMIT_RESET_RE.search(screen_text)
        if m:
            reset = m.group(1).strip().rstrip(".")
        interactive = bool(
            re.search(r'/rate-limit-options', screen_text, re.I)
            or re.search(r'stop and wait|switch to usage credits', screen_text, re.I)
        )
        return {"reset": reset, "interactive": interactive,
                "signal": rows[hit_idx].strip()}

    def _notify_rate_limit(self, slot, info: dict):
        """Send a TG notification for a rate-limit episode.

        For interactive menus (/rate-limit-options with 1./2. choices) we also
        attach inline buttons so the user can pick remotely.
        """
        label = slot.label or slot.sid
        reset_str = info["reset"]
        reset_part = f"，{reset_str} 重置" if reset_str else ""
        msg = f"🚫 [{label}] 撞到 Claude 額度上限{reset_part}。"
        if info["interactive"]:
            msg += "\n請選擇如何繼續："
        target_chats = set()
        for uid, active_sid in list(self._user_active.items()):
            if active_sid == slot.sid and uid in self._user_chat:
                target_chats.add(self._user_chat[uid])
        if not target_chats and self._slot_order and slot.sid == self._slot_order[0]:
            for chat_id in self._user_chat.values():
                target_chats.add(chat_id)
        for chat_id in target_chats:
            try:
                if info["interactive"]:
                    r = tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": msg,
                        "reply_markup": {"inline_keyboard": [
                            [{"text": "⏳ 等待重置",
                              "callback_data": f"rlchoice:{slot.sid}:1"}],
                            [{"text": "💳 改用 usage credits",
                              "callback_data": f"rlchoice:{slot.sid}:2"}],
                        ]},
                    })
                else:
                    r = tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id, "text": msg,
                    })
                tg_reply_route.note_tab(self, slot.sid, chat_id, msg, r)
                _blog(f"[rate-limit] {slot.sid} notified chat={chat_id}\n")
            except Exception as e:
                _blog(f"[rate-limit] {slot.sid} notify failed: {e}\n")

    @staticmethod
    def _tmux_capture(sid: str, history_lines: int = 3000) -> str:
        """Capture a tmux pane's rendered scrollback as plain text. Returns ''
        if tmux unavailable or session missing. Uses sf_<sid> naming convention.
        On Windows tmux doesn't exist — return immediately so the caller falls
        back to pyte parsing."""
        if _IS_WIN or not shutil.which("tmux"):
            return ""
        try:
            r = subprocess.run(
                ["tmux", "capture-pane", "-p", "-J",
                 "-t", tmux_sessions.pane_target(f"sf_{sid}"),
                 "-S", f"-{history_lines}"],
                capture_output=True, text=True, timeout=3)
            if r.returncode == 0:
                return r.stdout
        except (subprocess.TimeoutExpired, OSError, FileNotFoundError):
            pass
        return ""

    def _peek_last_response(self, slot) -> str:
        """Read-only peek at the last AI response block on screen (no state mutation).

        Strategy:
        1. Prefer tmux capture-pane (battle-tested renderer, handles all TUI cases)
        2. Else scan pyte screen+history for AI marker blocks (• / ⏺)
        3. Fallback: return last ~12 meaningful lines from whichever source
        4. Last resort: read raw PTY ring buffer via peek_fn
        """
        all_lines = []
        captured = self._tmux_capture(slot.sid)
        if captured:
            all_lines = captured.split('\n')
        if not all_lines:
            history = list(slot.screen.history.top)
            cols = slot.screen.columns
            for hist_line in history[-200:]:
                text = "".join(hist_line[col].data for col in range(cols)).rstrip()
                all_lines.append(text)
            for line in self._slot_display(slot):
                all_lines.append(line.rstrip())

        blocks = []
        current_block = None
        for line in all_lines:
            stripped = line.strip()
            first_word = stripped.split('…')[0].split('(')[0].split(' ')[0].rstrip('.')
            if first_word in self._SPINNER_VERBS:
                continue
            if stripped.startswith(('› ', '❯ ', '›', '❯')):
                if current_block is not None:
                    blocks.append(current_block)
                    current_block = None
                continue

            marker_hit = False
            marker = self._ai_marker_prefix(line.rstrip())
            if marker:
                if current_block is not None:
                    blocks.append(current_block)
                current_block = [stripped[len(marker):].strip()]
                marker_hit = True
            if not marker_hit and current_block is not None:
                current_block.append(stripped)

        if current_block is not None:
            blocks.append(current_block)

        if blocks:
            last = blocks[-1]
            while last and not last[-1]:
                last.pop()
            while last and not last[0]:
                last.pop(0)
            last = [l for l in last if not (
                (l and all(c in '─━═│║╭╮╰╯┌┐└┘ |-_' for c in l)) or
                self._is_bridge_noise_line(l) or
                self._is_forward_noise_line(l)
            )]
            text = '\n'.join(last).strip()
            if text and text not in self._FILTERED_RESPONSES and not self._is_tool_call(last[0].strip() if last else ""):
                return text

        meaningful = self._extract_meaningful_lines(all_lines)
        if meaningful:
            return '\n'.join(meaningful[-12:])

        if slot.peek_fn:
            raw = slot.peek_fn()
            if raw:
                clean = strip_ansi(raw)
                if clean.strip():
                    lines = self._extract_meaningful_lines(clean.split('\n'))
                    if lines:
                        return '\n'.join(lines[-12:])
        return ""

    def _extract_meaningful_lines(self, lines):
        """Filter screen lines to keep only meaningful conversation content.
        Drops: empty, spinners, prompts, tool-call status, decoration boxes."""
        result = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            if all(c in '─━═│║╭╮╰╯┌┐└┘ |-_' for c in stripped):
                continue
            first_word = stripped.split('…')[0].split('(')[0].split(' ')[0].rstrip('.')
            if first_word in self._SPINNER_VERBS:
                continue
            if self._is_bridge_noise_line(stripped):
                continue
            if self._is_forward_noise_line(stripped):
                continue
            if stripped in ('›', '❯', '> ', '>'):
                continue
            if stripped.startswith(('? for shortcuts', 'esc to ', '⏵⏵ accept')):
                continue
            marker = self._ai_marker_prefix(line.rstrip())
            if marker:
                stripped = stripped[len(marker):].strip()
            if stripped.startswith('› '):
                stripped = stripped[2:]
            elif stripped.startswith('❯ '):
                stripped = stripped[2:]
            if not stripped:
                continue
            result.append(stripped)
        return result

    STALL_WRITE_MIN_AGE = 15.0
    STALL_SILENCE_MIN = 10.0

    FLUSH_INTERVAL_BUSY = 0.5
    FLUSH_INTERVAL_IDLE = 2.0
    FLUSH_IDLE_TICKS = 6
    STALL_PERIOD = 2.0
    COMPACT_PERIOD = 8.0

    HEARTBEAT_FIRST_S = 180.0
    HEARTBEAT_INTERVAL_S = 300.0
    HEARTBEAT_BACKOFF = 1.5
    HEARTBEAT_MAX_S = 1800.0
    HEARTBEAT_STATUS_MAX_AGE_S = 30.0
    PREVIEW_AFTER_S = 900.0
    PREVIEW_MAX = 2
    PREVIEW_CHARS = 300

    # 背景 agent 進度行：「Waiting for N background agent…」「↓ 933.7k tokens」
    _BG_AGENT_RE = re.compile(
        r'waiting for (\d+) background agent', re.I)
    _BG_TOKENS_RE = re.compile(r'([↓↑]\s*[\d.]+[kKmM]?)\s*tokens', re.I)

    def _target_chats_for(self, sid: str) -> set:
        """哪些 chat 會收到這個 slot 的回覆／心跳。

        規則沿用原本 flush 迴圈裡的兩段邏輯（抽出來共用，心跳的 G5 閘門也用
        它，避免對空氣心跳）：把這個 slot 設為 active 的使用者，加上——若它是
        第一個 slot——所有還沒明確選過分頁的使用者。

        perf 計時：不自己開 phase。兩個呼叫點都已經被外層計時包住
        （心跳閘門在 `heartbeat_gate` 內、flush 送出路徑在 per-slot 迴圈內），
        巢狀再計一次只會重複計算。成本是 O(使用者數)，個位數 dict 走訪。"""
        chats = set()
        for uid, active_sid in list(self._user_active.items()):
            if active_sid == sid and uid in self._user_chat:
                chats.add(self._user_chat[uid])
        if sid == bridge_home.home_slot(self):
            for uid, chat_id in list(self._user_chat.items()):
                if uid not in self._user_active:
                    chats.add(chat_id)
        return chats | tg_reply_route.guest_chats(sid)

    _RETRY_AFTER_RE = re.compile(r'retry after (\d+)', re.I)
    _SEND_INLINE_RETRY_MAX_S = 3.0
    _SEND_TIMEOUT_S = 10.0
    _SEND_FAIL_NOTIFY_INTERVAL_S = 300.0

    _PERMANENT_SEND_RE = re.compile(
        r"bot was blocked by the user|user is deactivated|chat not found"
        r"|bot was kicked|have no rights to send|PEER_ID_INVALID", re.I)

    def _send_text_checked(self, sid: str, chat_id, text: str):
        """sendMessage + **檢查回傳值**。回 (ok, retry_after_seconds, permanent)。

        P0-3：舊版是 fire-and-forget——`tg_api` 把 429 / 400 / 逾時 / DNS 全部
        轉成 {"ok": False, …} 回傳值，而呼叫端完全不看，回覆卻已經先進了
        `sent_responses` → **永不重送、也永不會被重新抽取**（全 repo grep
        429|retry_after 零命中）。"""
        resp = tg_api(self.config.bot_token, "sendMessage",
                      {"chat_id": chat_id, "text": text},
                      timeout=self._SEND_TIMEOUT_S)
        if resp.get("ok"):
            tg_reply_route.note_tab(self, sid, chat_id, text, resp)
            return True, 0.0, False
        desc = str(resp.get("description") or "")
        m = self._RETRY_AFTER_RE.search(desc)
        wait = float(m.group(1)) if m else 0.0
        if wait and wait <= self._SEND_INLINE_RETRY_MAX_S:
            _blog(f"[send] {sid} → {chat_id} flood-wait {wait:.0f}s, retrying once\n")
            time.sleep(wait)
            resp = tg_api(self.config.bot_token, "sendMessage",
                          {"chat_id": chat_id, "text": text},
                          timeout=self._SEND_TIMEOUT_S)
            if resp.get("ok"):
                tg_reply_route.note_tab(self, sid, chat_id, text, resp)
                return True, 0.0, False
            desc = str(resp.get("description") or "")
            m = self._RETRY_AFTER_RE.search(desc)
            wait = float(m.group(1)) if m else 0.0
        permanent = bool(self._PERMANENT_SEND_RE.search(desc))
        _blog(f"[send] {sid} → {chat_id} sendMessage NOT ok"
              f"{' (PERMANENT)' if permanent else ''}: {desc[:160]}\n")
        return False, wait, permanent

    @staticmethod
    def _fmt_waited(sec: float) -> str:
        sec = int(max(0, sec))
        if sec < 60:
            return f"{sec} 秒"
        if sec < 3600:
            return f"{sec // 60} 分 {sec % 60} 秒"
        return f"{sec // 3600} 小時 {(sec % 3600) // 60} 分"

    def _heartbeat_status_line(self, sid: str):
        """狀態行（第 2 行）——只讀 main.py monitor thread 已經算好的
        StatusTracker 快取，**不觸發** transcript 解析。拿不到就回 ''，心跳
        照發不誤（降級成第 1 行 + 出口提示，絕不因此靜默）。"""
        cb = getattr(self, "_on_agent_status", None)
        if not cb:
            return ""
        t0 = self._perf_t()
        try:
            got = cb(sid)
        except Exception:
            return ""
        finally:
            self._perf_end("heartbeat_status", t0)
        if not got:
            return ""
        res, age = got if isinstance(got, tuple) else (got, 0.0)
        if not res:
            return ""
        if age is not None and age > self.HEARTBEAT_STATUS_MAX_AGE_S:
            return ""
        state = res.get("state") or ""
        action = res.get("action") or res.get("summary") or ""
        task = res.get("task") or ""
        bits = [b for b in (state, action) if b]
        line = " · ".join(bits)
        if task and task not in line:
            line = f"{line} — {task}" if line else task
        return line[:180]

    def _heartbeat_bg_line(self, slot):
        """第 3 行：畫面尾端的「等 N 個背景 agent / ↓ tokens」。走既有
        _live_tail（_feed_gen display 快取），不新增 render。"""
        t0 = self._perf_t()
        try:
            tail = self._live_tail(slot, rows=6) or ""
        except Exception:
            return ""
        finally:
            self._perf_end("heartbeat_bg", t0)
        m = self._BG_AGENT_RE.search(tail)
        if not m:
            return ""
        out = f"在等 {m.group(1)} 個背景 agent"
        t = self._BG_TOKENS_RE.search(tail)
        if t:
            out += f"（{t.group(1).replace(' ', '')} tokens）"
        return out

    def _send_heartbeat(self, sid: str, waited: float):
        """背景 thread：發一則「還在跑」的心跳。閘門在 _flush_loop（A4.2）。

        perf 計時：**整支函式刻意不計時**。2026-08-17 實機量到
        `heartbeat_send=945.6ms/1x` —— 那 945ms 幾乎全是 sendMessage 的 HTTPS
        往返，在背景 thread、不吃 flush loop 的 CPU，卻會把 60s 摘要的合計
        直接推爆 150ms 紅線、淹掉真正的迴歸訊號。改成只計 CPU 段
        （`heartbeat_status` / `heartbeat_bg` / `preview_peek`），送出本身以
        `[heartbeat]` log 行記錄。`_set_reaction` 同理（SA A3.6 亦如此規定）。
        """
        slot = self.slots.get(sid)
        if not slot:
            return
        chats = self._target_chats_for(sid)
        if not chats:
            return
        status_line = self._heartbeat_status_line(sid)
        bg_line = self._heartbeat_bg_line(slot)

        now = time.time()
        sig = f"{status_line}|{bg_line}"
        informative = bool(status_line or bg_line)
        interval = slot._hb_interval or self.HEARTBEAT_INTERVAL_S
        if (informative and sig == slot._hb_last_hash
                and slot._hb_last_sent_ts
                and (now - slot._hb_last_sent_ts) < 2 * interval):
            _blog(f"[heartbeat] {sid} skipped (same content, "
                  f"{now - slot._hb_last_sent_ts:.0f}s < 2×{interval:.0f}s) "
                  f"waited={waited:.0f}s\n")
            return
        slot._hb_last_hash = sig
        slot._hb_last_sent_ts = now

        lines = [f"⏳「{slot.label}」還在跑 · 已 {self._fmt_waited(waited)}"]
        if status_line:
            lines.append(f"   {status_line}")
        if bg_line:
            lines.append(f"   {bg_line}")

        preview = self._maybe_preview(slot, waited)
        if preview:
            lines.append("   ── 進行中預覽（非最終回覆）──")
            lines.append(f"   {preview}")

        lines.append(f"   /{slot.index} 切過去看 · /fetch 抓現況 · /quiet 這輪別再提醒")
        text = "\n".join(lines)
        _blog(f"[heartbeat] {sid} waited={waited:.0f}s n={slot._hb_count} "
              f"state={status_line[:40]!r} preview={bool(preview)}\n")
        for chat_id in chats:
            try:
                tg_reply_route.note_tab(self, sid, chat_id, text, tg_api(
                    self.config.bot_token, "sendMessage", {"chat_id": chat_id, "text": text}, timeout=10))
            except Exception as e:
                _blog(f"[heartbeat] {sid} send to {chat_id} failed: {e}\n")

    def _maybe_preview(self, slot, waited: float) -> str:
        """A5.2 折衷：超長回合的「進行中預覽」。

        ⚠ **S1（唯一不可退讓）：預覽內容絕對不進 `slot.sent_responses`。**
        它走的是心跳訊息，不是回覆路徑——一旦進了去重集合，真正的完整回覆
        來的時候會被當成「已送過」永久壓制（洞 #13/#10）。
        S2：不動 expect_marker / pending_raw / marker_forwarded（不中止監聽）。
        S3：呼叫端一定加「進行中預覽（非最終回覆）」字樣。
        S4：每 epoch 上限 PREVIEW_MAX 次。
        S5+S6：_feed_gen dirty gate ＋ 與上次相同就跳過（tmux capture 3000 行很貴）。
        """
        if waited < self.PREVIEW_AFTER_S:
            return ""
        if slot._preview_count >= self.PREVIEW_MAX:
            return ""
        gen = getattr(slot, "_feed_gen", 0)
        if gen == slot._preview_gen:
            return ""
        slot._preview_gen = gen
        t0 = self._perf_t()
        try:
            raw = self._marker_fallback_text(slot) or ""
        except Exception:
            raw = ""
        finally:
            self._perf_end("preview_peek", t0)
        raw = " ".join(raw.split())
        if not raw:
            return ""
        body = raw[:self.PREVIEW_CHARS] + ("…" if len(raw) > self.PREVIEW_CHARS else "")
        if body == slot._preview_last:
            return ""
        slot._preview_last = body
        slot._preview_count += 1
        return body

    def _flush_loop(self):
        """Extract new text from virtual terminal and send to TG."""
        tick = 0
        idle_streak = 0
        last_stall_mono = 0.0
        last_compact_mono = 0.0
        while self.active and not self._stop_event.is_set():
            if idle_streak >= self.FLUSH_IDLE_TICKS:
                self._flush_wake.wait(timeout=self.FLUSH_INTERVAL_IDLE)
            else:
                time.sleep(self.FLUSH_INTERVAL_BUSY)
            self._flush_wake.clear()
            tick += 1
            self._perf_ticks += 1
            self._perf_maybe_emit()
            now_mono = time.monotonic()
            # the token gauge is slow-moving, so an 8s scan is plenty and it's
            stall_tick = (now_mono - last_stall_mono) >= self.STALL_PERIOD
            compact_tick = (now_mono - last_compact_mono) >= self.COMPACT_PERIOD
            if stall_tick:
                last_stall_mono = now_mono
            if compact_tick:
                last_compact_mono = now_mono
            slow_tick = stall_tick
            if slow_tick:
                self._prune_stale_slots()
            with self._slots_lock:
                sids = list(self._slot_order)
            tick_busy = False

            if slow_tick:
                _t_st = self._perf_t()
                now_stall = time.time()
                for sid in sids:
                    slot = self.slots.get(sid)
                    if not slot or slot.stall_warned or slot.last_write_ts <= 0:
                        continue
                    write_age = now_stall - slot.last_write_ts
                    silence = now_stall - slot.last_chunk_ts if slot.last_chunk_ts > 0 else write_age
                    if write_age > self.STALL_WRITE_MIN_AGE and silence > self.STALL_SILENCE_MIN:
                        slot.stall_warned = True
                        threading.Thread(
                            target=self._warn_stalled,
                            args=(sid, int(write_age)),
                            daemon=True,
                        ).start()
                self._perf_end("stall_detect", _t_st)

            if slow_tick:
                _t_hb = self._perf_t()
                now_hb = time.time()
                for sid in sids:
                    slot = self.slots.get(sid)
                    if not slot:
                        continue
                    if not slot.awaiting_response or getattr(slot, "inject_pending", False):
                        continue
                    if slot._hb_quiet:
                        continue
                    if slot.marker_forwarded:
                        continue
                    if slot.last_extraction_ts > slot.msg_sent_ts:
                        continue
                    waited = now_hb - (slot.msg_sent_ts or now_hb)
                    if waited < self.HEARTBEAT_FIRST_S:
                        continue
                    if now_hb < slot._hb_next_ts:
                        continue
                    # G5 有人收（不要對空氣心跳）
                    if not self._target_chats_for(sid):
                        continue
                    interval = min(
                        self.HEARTBEAT_MAX_S,
                        self.HEARTBEAT_INTERVAL_S
                        * (self.HEARTBEAT_BACKOFF ** slot._hb_count))
                    slot._hb_next_ts = now_hb + interval
                    slot._hb_interval = interval
                    slot._hb_count += 1
                    threading.Thread(target=self._send_heartbeat,
                                     args=(sid, waited), daemon=True).start()
                self._perf_end("heartbeat_gate", _t_hb)

            if slow_tick and _read_settings().get("rate_limit_notify", True):
                for sid in sids:
                    slot = self.slots.get(sid)
                    if not slot:
                        continue
                    try:
                        info = self._detect_rate_limit(slot)
                    except Exception as e:
                        _blog(f"[rate-limit] {sid} detect failed: {e}\n")
                        continue
                    if info is not None:
                        sig = self._rate_limit_signature(info)
                        if self._rate_limit_seen.get(sid) != sig:
                            self._rate_limit_seen[sid] = sig
                            self._save_state()
                            threading.Thread(
                                target=self._notify_rate_limit,
                                args=(slot, info),
                                daemon=True,
                            ).start()
                    else:
                        if self._rate_limit_seen.pop(sid, None) is not None:
                            self._save_state()

            if compact_tick:
                _t_ac = self._perf_t()
                for sid in sids:
                    slot = self.slots.get(sid)
                    if not slot:
                        continue
                    # settled scan can't have changed its token gauge — skip the
                    if not slot.scan_dirty:
                        continue
                    try:
                        self._maybe_auto_compact(slot)
                    except Exception as e:
                        _blog(f"[auto-compact] {sid} check failed: {e}\n")
                self._perf_end("auto_compact", _t_ac)

            for sid in sids:
                slot = self.slots.get(sid)
                if not slot:
                    continue

                # sendChatAction can never backpressure `feed_output` (PTY
                if slot.awaiting_response:
                    self._send_typing(sid)
                    tick_busy = True

                dedup_pending = []
                commit_fallback_reset = False
                commit_marker_forwarded = False
                picked_marker = None
                older_turn_reply = False

                with slot.output_lock:
                    if slot.last_output_time == 0:
                        continue
                    epoch_at_extract = getattr(slot, "turn_epoch", 0)
                    tick_busy = True
                    if not slot.has_user_msg:
                        # Master-delegated workers live here (the maintainer never DM'd
                        now = time.time()
                        idle = now - slot.last_output_time
                        if idle >= 1.0:
                            _t_ex = self._perf_t()
                            drained = self._extract_new_text(slot)
                            self._perf_end("extract_new_text", _t_ex)
                            try:
                                _t_b = self._perf_t()
                                drained = self._detect_and_route_a2a(slot, drained)
                                self._perf_end("detect_a2a", _t_b)
                                _t_s = self._perf_t()
                                self._detect_and_fire_signal(slot, drained)
                                self._perf_end("detect_signal", _t_s)
                            except Exception as e:
                                _blog(f"[signal] {sid} drain-detect failed: {e}\n")
                            slot.last_output_time = 0
                            slot.first_output_time = 0
                        continue
                    now = time.time()
                    idle = now - slot.last_output_time
                    total = now - slot.first_output_time
                    if idle < 3.0 and total < 120.0:
                        continue

                    if slot.expect_marker:
                        if slot.marker_forwarded and bridge_delivery.turn_superseded(
                                getattr(self, "_on_agent_status", None), sid,
                                [m.get("start") for m in getattr(slot, "reply_markers", None) or []]
                                + [slot.reply_start_marker], slot.last_extraction_ts):
                            _blog(f"[turn] {sid} newer prompt from elsewhere — "
                                  f"stop forwarding this Telegram turn\n")
                            self._end_marker_turn(slot)
                            continue
                        _t_mk = self._perf_t()
                        marked_reply = self._try_marker_extract(slot, now, total)
                        self._perf_end("extract_marker", _t_mk)
                        if marked_reply and len(getattr(slot, "turn_sent", ())) > self._MAX_FOLLOWUPS:
                            _blog(f"[turn] {sid} follow-up cap reached — stop forwarding\n")
                            new_lines, dedup_pending = [self._FOLLOWUP_CAP_NOTICE], []
                            commit_fallback_reset = True
                        elif not marked_reply:
                            turn_ended = not _TURN_BUSY_RE.search(self._live_tail(slot))
                            if slot.marker_forwarded:
                                continue
                            waited = now - (slot.msg_sent_ts or now)
                            if not (turn_ended and waited >= self._MARKER_FALLBACK_SECS):
                                continue
                            if now < getattr(slot, "_fb_next_ts", 0.0):
                                continue
                            slot._fb_next_ts = now + 3.0
                            fb = self._marker_fallback_text(slot)
                            if not fb or fb in slot.sent_responses:
                                continue
                            _blog(f"[send] {sid} marker missing → fallback "
                                  f"forward ({len(fb)} chars) after {total:.0f}s\n")
                            new_lines = [fb]
                            dedup_pending = [fb]
                            commit_fallback_reset = True
                        else:
                            try:
                                self._extract_new_text(slot)
                            except Exception:
                                pass
                            new_lines = [marked_reply]
                            dedup_pending = [marked_reply]
                            commit_marker_forwarded = True
                            picked_marker = getattr(slot, "_picked_marker", None)
                            older_turn_reply = bool(
                                picked_marker
                                and picked_marker.get("epoch", epoch_at_extract) < epoch_at_extract)
                            # 才重置 token / marker_forwarded。marker_forwarded 讓
                    else:
                        _t_ex = self._perf_t()
                        try:
                            new_lines = self._extract_new_text(slot)
                        except Exception as e:
                            _blog(f"[flush] {sid} extract_new_text failed "
                                  f"(loop survives): {type(e).__name__}: {e}\n")
                            new_lines = []
                        self._perf_end("extract_new_text", _t_ex)
                        for _t in new_lines:
                            slot.sent_responses.discard(_t)
                        dedup_pending = list(new_lines)
                    if not older_turn_reply:
                        slot.sent_texts.clear()
                    slot.last_output_time = 0
                    slot.first_output_time = 0
                    if new_lines and not older_turn_reply:
                        was_awaiting = slot.awaiting_response
                        slot.last_write_ts = 0.0
                        slot.stall_warned = False
                        slot.awaiting_response = False
                        slot.last_extraction_ts = now
                        extracted = '\n'.join(new_lines)
                        slot.last_extracted_text = extracted
                        slot.recent_extractions.append((now, extracted))
                        if len(slot.recent_extractions) > 5:
                            slot.recent_extractions = slot.recent_extractions[-5:]
                        if was_awaiting:
                            try:
                                self._maybe_notify_completion(slot)
                            except Exception as e:
                                _blog(f"[notify] scheduling failed: {e}\n")

                if new_lines:
                    log_msg = (f"flush {sid}: new_lines={len(new_lines)} "
                               f"users={dict(self._user_active)} has_msg={slot.has_user_msg}\n")
                    for l in new_lines[:5]:
                        log_msg += f"  [{l}]\n"
                    _blog(log_msg)
                else:
                    continue

                # path (2467) — an a2a/signal error must not kill the flush
                try:
                    _t_b = self._perf_t()
                    new_lines = self._detect_and_route_a2a(slot, new_lines)
                    self._perf_end("detect_a2a", _t_b)
                    _t_s = self._perf_t()
                    new_lines = self._detect_and_fire_signal(slot, new_lines)
                    self._perf_end("detect_signal", _t_s)
                except Exception as e:
                    _blog(f"[flush] {sid} a2a/signal detect failed "
                          f"(loop survives): {type(e).__name__}: {e}\n")
                if not new_lines:
                    for _t in dedup_pending:
                        slot.sent_responses.add(_t)
                    continue

                clean = '\n'.join(new_lines)
                is_menu_prompt = bool(
                    slot.pending_menu
                    and new_lines
                    and len(new_lines) == 1
                    and new_lines[0].startswith("❓ ")
                )

                # pathological reply content must not kill the flush thread.
                try:
                    file_paths = self._extract_file_paths(clean)
                except Exception as e:
                    _blog(f"[flush] {sid} extract_file_paths failed: "
                          f"{type(e).__name__}: {e}\n")
                    file_paths = []

                prefix = f"[{slot.label}] " if len(self.slots) > 1 else ""
                msg = prefix + clean

                # never truncated. Menu prompts stay single (kept short by design).
                try:
                    msg_parts = [msg] if is_menu_prompt else split_for_telegram(msg)
                except Exception as e:
                    _blog(f"[flush] {sid} split_for_telegram failed: "
                          f"{type(e).__name__}: {e}\n")
                    msg_parts = [msg[:3900]]

                target_chats = self._target_chats_for(sid)

                # ── P0-4：沒有任何收件人 → 保留，不要標記成已送 ──
                if not target_chats:
                    _blog(f"[flush] {sid} no target chat, keep for /fetch "
                          f"({len(new_lines)} block(s) held)\n")
                    continue

                any_ok = False
                retryable_fail = False
                dead_chats = set()
                retry_after = 0.0
                for chat_id in target_chats:
                    try:
                        if is_menu_prompt:
                            self._send_choice_menu(chat_id, slot, msg)
                            any_ok = True
                        else:
                            for part in msg_parts:
                                ok, ra, perm = self._send_text_checked(
                                    sid, chat_id, part)
                                if ok:
                                    any_ok = True
                                elif perm:
                                    dead_chats.add(chat_id)
                                else:
                                    retryable_fail = True
                                    retry_after = max(retry_after, ra)
                        for fp in file_paths:
                            tg_reply_route.note_tab(self, sid, chat_id, _Path(fp).name,
                                                 self._send_tg_file(chat_id, fp))
                    except Exception as e:
                        retryable_fail = True
                        _blog(f"[flush] {sid} send to {chat_id} failed "
                              f"(loop survives): {type(e).__name__}: {e}\n")

                if dead_chats:
                    for _uid, _cid in list(self._user_chat.items()):
                        if _cid in dead_chats:
                            self._user_chat.pop(_uid, None)
                            self._user_active.pop(_uid, None)
                    _blog(f"[flush] {sid} dropped dead chat(s) "
                          f"{sorted(dead_chats)} — blocked/invalid, unrouted\n")

                if any_ok or not retryable_fail:
                    for _t in dedup_pending:
                        slot.sent_responses.add(_t)
                    if getattr(slot, "turn_epoch", 0) == epoch_at_extract:
                        slot.turn_sent = list(getattr(slot, "turn_sent", ())) + dedup_pending
                    with slot.output_lock:
                        same_turn = getattr(slot, "turn_epoch", 0) == epoch_at_extract
                        if picked_marker is not None:
                            picked_marker["answered"] = True
                        if commit_marker_forwarded and same_turn and not older_turn_reply:
                            slot.marker_forwarded = True
                        if commit_fallback_reset and same_turn:
                            self._end_marker_turn(slot)
                    if same_turn and not older_turn_reply:
                        slot._hb_count = 0
                        slot._hb_next_ts = 0.0
                        slot._hb_interval = 0.0
                        slot._hb_last_hash = ""
                        slot._hb_last_sent_ts = 0.0
                else:
                    back = max(30.0, retry_after + 1.0)
                    slot.marker_next_scan_ts = max(
                        slot.marker_next_scan_ts, time.time() + back)
                    slot._fb_next_ts = max(
                        getattr(slot, "_fb_next_ts", 0.0), time.time() + back)
                    _blog(f"[flush] {sid} send FAILED → kept out of dedup, "
                          f"will re-extract\n")
                    now_fail = time.time()
                    if now_fail >= slot._send_fail_warn_ts:
                        slot._send_fail_warn_ts = (
                            now_fail + self._SEND_FAIL_NOTIFY_INTERVAL_S)
                        warn = (f"⚠ 「{slot.label}」的回覆送出失敗（Telegram "
                                "拒收或逾時）。內容沒有遺失——用 /fetch 重取。")
                        for chat_id in (target_chats - dead_chats):
                            threading.Thread(
                                target=tg_api,
                                args=(self.config.bot_token, "sendMessage",
                                      {"chat_id": chat_id, "text": warn}),
                                kwargs={"timeout": 5}, daemon=True).start()

            idle_streak = 0 if tick_busy else (idle_streak + 1)

    _MODEL_PICKER_HEADER_RE = re.compile(r'Select model', re.I)
    _MODEL_EFFORT_RE = re.compile(r'[◉○].*effort', re.I)

    def _parse_model_menu(self, lines):
        """從 live display 解析 Claude Code /model picker。
        回 (options, effort_line) 或 None。options=[{num,label,desc,current}]。
        實測（CC 2.1.x）：選項為「N. Name[ ✔]   描述」、游標 ❯、footer 有
        Esc to cancel；「◉ xHigh effort ←/→」是 chrome。"""
        text = "\n".join(lines)
        if not self._MODEL_PICKER_HEADER_RE.search(text):
            return None
        options = []
        effort_line = ""
        for line in lines:
            stripped = line.lstrip().lstrip('❯›').lstrip()
            m = _MENU_ITEM_RE.match(stripped)
            if m:
                num, rest = m.group(1), m.group(2).strip()
                parts = re.split(r'\s{2,}', rest, maxsplit=1)
                name = parts[0].strip()
                desc = parts[1].strip() if len(parts) > 1 else ""
                options.append({
                    "num": num,
                    "label": name.replace("✔", "").strip(),
                    "desc": desc,
                    "current": "✔" in rest,
                })
            elif self._MODEL_EFFORT_RE.search(line):
                effort_line = line.strip()
        if len(options) < 2:
            return None
        return options, effort_line

    def _handle_model_command(self, user_id: int, chat_id: int):
        """TG /model：把原生 /model 送進 active 分頁、等 picker 出現、
        把選項變成 inline 按鈕。按鈕→送數字（picker 數字鍵＝立即選定）。"""
        active_sid = self.get_active_sid(user_id)
        slot = self.slots.get(active_sid) if active_sid else None
        if not slot:
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id, "text": "沒有 active session，先用 /list 選一個。"})
            return

        def _run():
            with slot.write_lock:
                disp = "\n".join(self._slot_display(slot))
                if _TURN_BUSY_RE.search(disp):
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": f"「{slot.label}」正在跑回合中，等它結束再 /model。"})
                    return
                slot.write_fn("\x15")
                time.sleep(0.15)
                slot.write_fn("/model")
                time.sleep(0.3)
                slot.write_fn("\r")
            menu = None
            for _ in range(16):
                time.sleep(0.3)
                try:
                    menu = self._parse_model_menu(self._slot_display(slot))
                except Exception:
                    menu = None
                if menu:
                    break
            if not menu:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": (f"已把 /model 送進「{slot.label}」，但沒偵測到選單"
                             "（分頁可能不是 claude、或畫面被其他東西佔住）。")})
                return
            options, effort_line = menu
            slot.pending_menu = True
            slot.pending_menu_options = [
                {"num": o["num"], "text": o["label"]} for o in options]
            lines = [f"🎛 {slot.label} — 選擇模型（點按鈕立即生效，並存為新 session 預設）"]
            for o in options:
                mark = " ✔（目前）" if o["current"] else ""
                desc = f" — {o['desc']}" if o["desc"] else ""
                lines.append(f"{o['num']}. {o['label']}{mark}{desc}")
            if effort_line:
                lines.append(f"（{effort_line}，effort 調整請在桌面端操作）")
            keyboard = []
            for o in options[:9]:
                mark = " ✔" if o["current"] else ""
                keyboard.append([{
                    "text": f"{o['num']}. {o['label']}{mark}",
                    "callback_data": f"mchoice:{slot.sid}:{o['num']}"}])
            keyboard.append([{"text": "✖ 取消（Esc）",
                              "callback_data": f"mcancel:{slot.sid}"}])
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": "\n".join(lines),
                "reply_markup": {"inline_keyboard": keyboard},
            })
        threading.Thread(target=_run, daemon=True).start()

    _EFFORT_CLAUDE = [
        ("low", "Low 最快"), ("medium", "Medium"), ("high", "High（預設）"),
        ("xhigh", "xHigh"), ("max", "Max 最深"), ("ultracode", "Ultracode（+workflows）"),
    ]
    _EFFORT_CODEX = [
        ("1", "Low 最快"), ("2", "Medium"), ("3", "High"),
        ("4", "Extra high"), ("5", "Max 最深"),
    ]

    def _handle_effort_command(self, user_id: int, chat_id: int):
        """TG /effort：把 active 分頁目前的 AI（claude/codex）推理深度層級
        變成 inline 按鈕；點按鈕即套用（efchoice callback 各自驅動原生 UX）。"""
        active_sid = self.get_active_sid(user_id)
        slot = self.slots.get(active_sid) if active_sid else None
        if not slot:
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id, "text": "沒有 active session，先用 /list 選一個。"})
            return
        kind = _detect_ai(getattr(slot, "cmd", "") or "")
        if kind not in ("claude", "codex"):
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": f"「{slot.label}」不是 claude/codex 分頁，沒有推理深度可調。"})
            return
        if _TURN_BUSY_RE.search(self._live_tail(slot)):
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": f"「{slot.label}」正在跑回合中，等它結束再 /effort。"})
            return
        levels = self._EFFORT_CLAUDE if kind == "claude" else self._EFFORT_CODEX
        cur = ""
        try:
            disp = "\n".join(self._slot_display(slot))
            m = re.search(r'[◈◉]\s*(low|medium|high|xhigh|max|ultracode)\b', disp, re.I)
            if m:
                cur = m.group(1).lower()
            elif kind == "codex":
                m = re.search(r'model:\s*\S+\s+(low|medium|high|extra high|\S+)',
                              disp, re.I)
                if m:
                    cur = m.group(1).lower()
        except Exception:
            pass
        keyboard = []
        for token, label in levels:
            mark = " ✔" if cur and (cur in label.lower() or label.lower().startswith(cur)) else ""
            keyboard.append([{"text": f"{label}{mark}",
                              "callback_data": f"efchoice:{kind}:{slot.sid}:{token}"}])
        keyboard.append([{"text": "✖ 取消", "callback_data": f"efcancel:{slot.sid}"}])
        head = f"🧠 {slot.label}（{kind}）— 選推理深度" + (f"　目前：{cur}" if cur else "")
        tg_api(self.config.bot_token, "sendMessage", {
            "chat_id": chat_id, "text": head,
            "reply_markup": {"inline_keyboard": keyboard}})

    def _apply_effort_claude(self, slot, level: str):
        """claude：送 /effort <level>，若跳 Yes/No 確認就答 1。回確認字串或 ''。"""
        with slot.write_lock:
            slot.write_fn("\x15")
            time.sleep(0.15)
            slot.write_fn(f"/effort {level}")
            time.sleep(0.3)
            slot.write_fn("\r")
        for _ in range(14):
            time.sleep(0.4)
            tail = self._live_tail(slot, rows=14)
            if re.search(r"Change effort level\?", tail, re.I):
                with slot.write_lock:
                    slot.write_fn("1\r")
                continue
            m = re.search(r'(?:effort level (?:as|to)|thinking with)\s+(\w+)', tail, re.I)
            if m:
                return m.group(1)
        return ""

    def _apply_effort_codex(self, slot, num: str):
        """codex：/model → Enter 保留模型 → reasoning 編號選單 → num → Enter。"""
        with slot.write_lock:
            slot.write_fn("\x15")
            time.sleep(0.15)
            slot.write_fn("/model")
            time.sleep(0.3)
            slot.write_fn("\r")
        got_reasoning = False
        for _ in range(14):
            time.sleep(0.4)
            tail = self._live_tail(slot, rows=16)
            if re.search(r"Select Reasoning Level", tail, re.I):
                got_reasoning = True
                break
            if re.search(r"Select Model and Effort|Select Model", tail, re.I):
                with slot.write_lock:
                    slot.write_fn("\r")
        if not got_reasoning:
            return ""
        with slot.write_lock:
            slot.write_fn(num)
            time.sleep(0.2)
            slot.write_fn("\r")
        for _ in range(10):
            time.sleep(0.4)
            tail = self._live_tail(slot, rows=16)
            m = re.search(r'model:\s*\S+\s+(low|medium|high|extra high|\w+)', tail, re.I)
            if m:
                return m.group(1)
        return "已送出"

    def _send_choice_menu(self, chat_id: int, slot, text: str):
        """Send a detected CLI approval/menu prompt as Telegram inline buttons."""
        options = list(getattr(slot, 'pending_menu_options', []) or [])
        if not options:
            tg_reply_route.note_tab(self, slot.sid, chat_id, text, tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": text + "\n\n回覆數字也可以。",
            }))
            return
        keyboard = []
        row = []
        for opt in options[:9]:
            num = str(opt.get("num", "")).strip()
            label = str(opt.get("text", "")).strip()
            if not num:
                continue
            btn_text = f"{num}. {label}"
            if len(btn_text) > 48:
                btn_text = btn_text[:45] + "..."
            row.append({"text": btn_text, "callback_data": f"choice:{slot.sid}:{num}"})
            if len(row) == 1:
                keyboard.append(row)
                row = []
        if row:
            keyboard.append(row)
        bridge_home.opened(self, slot.sid, text, chat_id, tg_api(self.config.bot_token, "sendMessage", {
            "chat_id": chat_id,
            "text": text,
            "reply_markup": {"inline_keyboard": keyboard},
        }))


    _SENDABLE_EXTS = {
        '.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.bmp',
        '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx',
        '.zip', '.tar', '.gz', '.7z', '.rar',
        '.txt', '.csv', '.json', '.xml', '.yaml', '.yml',
        '.mp3', '.mp4', '.wav', '.ogg', '.webm',
        '.py', '.js', '.ts', '.html', '.css', '.md', '.sh',
    }

    _FILE_PATH_RE = re.compile(
        r'(?:^|\s|`)'
        r'((?:/[\w.\-]+)+(?:\.\w{1,10})?'
        r'|~(?:/[\w.\-]+)+(?:\.\w{1,10})?)'
        r'(?=\s|`|$|[)\]},;:])'
    )

    def _extract_file_paths(self, text: str) -> list:
        """Find real file paths in AI response text that exist on disk."""
        paths = []
        seen = set()
        for m in self._FILE_PATH_RE.finditer(text):
            raw = m.group(1)
            expanded = _os.path.expanduser(raw)
            if expanded in seen:
                continue
            seen.add(expanded)
            if not _os.path.isfile(expanded):
                continue
            ext = _Path(expanded).suffix.lower()
            if ext not in self._SENDABLE_EXTS:
                continue
            try:
                if _os.path.getsize(expanded) > 50 * 1024 * 1024:
                    continue
            except OSError:
                continue
            paths.append(expanded)
        return paths

    def _send_tg_file(self, chat_id: int, file_path: str):
        """Send a local file to TG chat as document (or photo for images)."""
        import mimetypes
        try:
            fname = _Path(file_path).name
            mime = mimetypes.guess_type(file_path)[0] or 'application/octet-stream'
            ext = _Path(file_path).suffix.lower()

            is_image = ext in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp')
            method = "sendPhoto" if is_image else "sendDocument"
            field = "photo" if is_image else "document"

            import uuid
            boundary = uuid.uuid4().hex
            with open(file_path, 'rb') as f:
                file_data = f.read()

            body = (
                f'--{boundary}\r\n'
                f'Content-Disposition: form-data; name="chat_id"\r\n\r\n'
                f'{chat_id}\r\n'
                f'--{boundary}\r\n'
                f'Content-Disposition: form-data; name="{field}"; filename="{fname}"\r\n'
                f'Content-Type: {mime}\r\n\r\n'
            ).encode() + file_data + f'\r\n--{boundary}--\r\n'.encode()

            url = f"https://api.telegram.org/bot{self.config.bot_token}/{method}"
            req = urllib.request.Request(
                url, data=body,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except Exception as e:
            _blog(f"_send_tg_file error: {file_path} -> {e}\n")

    _OFFSET_FILE = _sf_config.config_dir() / "tg_offset.json"

    @classmethod
    def _load_persisted(cls) -> dict:
        try:
            return json.loads(cls._OFFSET_FILE.read_text(encoding='utf-8'))
        except Exception:
            return {}

    @classmethod
    def _load_offset(cls) -> int:
        return int(cls._load_persisted().get("offset", 0) or 0)

    _PENDING_FILE = _sf_config.config_dir() / "tg_pending.json"
    _PENDING_MAX = 20
    _PENDING_SKIP_CMDS = ("/restart", "/reload", "/update_now", "/update")

    def _persist_pending_updates(self):
        left = []
        try:
            while True:
                left.append(self._update_queue.get_nowait())
        except _queue.Empty:
            pass
        except Exception:
            pass
        if not left:
            return
        try:
            self._PENDING_FILE.parent.mkdir(parents=True, exist_ok=True)
            self._PENDING_FILE.write_text(
                json.dumps(left[-self._PENDING_MAX:], ensure_ascii=False),
                encoding='utf-8')
            _blog(f"[poll] stop: persisted {len(left)} queued update(s) for replay\n")
        except Exception as e:
            _blog(f"[poll] stop: persist pending failed: {e}\n")

    def _replay_pending_updates(self):
        try:
            if not self._PENDING_FILE.exists():
                return 0
            data = json.loads(self._PENDING_FILE.read_text(encoding='utf-8'))
        except Exception:
            data = None
        try:
            self._PENDING_FILE.unlink()
        except Exception:
            pass
        n = 0
        for upd in (data or []):
            if not isinstance(upd, dict):
                continue
            text = ((upd.get("message") or {}).get("text") or "").strip().lower()
            cmd = text.split()[0].split("@")[0] if text else ""
            if cmd in self._PENDING_SKIP_CMDS:
                _blog(f"[poll] replay: skipping self-restart cmd {cmd}\n")
                continue
            self._update_queue.put(upd)
            n += 1
        if n:
            _blog(f"[poll] replayed {n} queued update(s) from previous run\n")
        return n

    def _save_offset(self):
        """Persist offset + user routing state. Called on every update handled
        and also from mutation sites (via _save_state)."""
        self._save_state()

    def _save_state(self):
        try:
            self._OFFSET_FILE.parent.mkdir(parents=True, exist_ok=True)
            ua = {str(uid): sid for uid, sid in
                  (getattr(self, "_pending_user_active", None) or {}).items()}
            ua.update({str(uid): sid for uid, sid in self._user_active.items()})
            data = {
                "offset": self._offset,
                "user_active": ua,
                "user_chat": {str(uid): cid for uid, cid in self._user_chat.items()},
                "default_active_sid": (getattr(self, '_default_active_sid', None)
                                       or getattr(self, '_pending_default_sid', None)),
                "rate_limit_seen": dict(getattr(self, '_rate_limit_seen', {})),
            }
            self._OFFSET_FILE.write_text(
                json.dumps(data, ensure_ascii=False),
                encoding='utf-8',
            )
        except Exception:
            pass

    def _load_rate_limit_seen(self):
        """Bring already-announced rate-limit episodes back from disk."""
        try:
            for sid, sig in (self._load_persisted().get("rate_limit_seen") or {}).items():
                if sid in self.slots and sid not in self._rate_limit_seen:
                    self._rate_limit_seen[sid] = sig
        except Exception as e:
            _blog(f"[rate-limit] load seen failed: {e}\n")

    def _restore_user_routing(self):
        """Called from _poll_loop entry once slots are registered. Restores
        user_active + user_chat mappings from disk, filtering out sids that
        no longer exist."""
        try:
            data = self._load_persisted()
            saved = data.get("user_active", {}) or {}
            saved_chat = data.get("user_chat", {}) or {}
            saved_default = data.get("default_active_sid")
            slot_keys = list(self.slots.keys())
            _blog(f"[restore] slots={slot_keys} saved_user_active={saved} "
                  f"saved_chat={saved_chat} saved_default={saved_default!r}\n")
            restored = {}
            pending = {}
            for uid_str, sid in saved.items():
                try:
                    uid = int(uid_str)
                except (TypeError, ValueError):
                    continue
                if sid in self.slots and uid not in self._user_active:
                    self._user_active[uid] = sid
                    restored[uid] = sid
                elif sid and uid not in self._user_active:
                    pending[uid] = sid
            self._pending_user_active = pending
            for uid_str, cid in saved_chat.items():
                try:
                    uid = int(uid_str)
                except (TypeError, ValueError):
                    continue
                if uid not in self._user_chat and cid:
                    self._user_chat[uid] = cid
            if saved_default and saved_default in self.slots and not getattr(self, '_default_active_sid', None):
                self._default_active_sid = saved_default
            elif saved_default and not getattr(self, '_default_active_sid', None):
                self._pending_default_sid = saved_default
            self._load_rate_limit_seen()
            _blog(f"[restore] applied restored={restored} user_chat={dict(self._user_chat)} "
                  f"default={getattr(self, '_default_active_sid', None)!r} "
                  f"pending={pending} pending_default={getattr(self, '_pending_default_sid', None)!r}\n")
        except Exception as e:
            _blog(f"[restore] FAILED: {e}\n")

    def _poll_loop(self):
        if self._offset == 0:
            self._offset = self._load_offset()
        self._restore_user_routing()
        self._replay_pending_updates()
        first_batch = True
        self._last_poll_tick = time.time()
        conflict_warned = False
        backoff = 1.0
        BACKOFF_MAX = 15.0
        consecutive_errors = 0
        while self.active and not self._stop_event.is_set():
            try:
                result = tg_api(self.config.bot_token, "getUpdates", {
                    "offset": self._offset,
                    "timeout": 30,
                    "allowed_updates": ["message", "callback_query"],
                })
                if self._stop_event.is_set() or not self.active:
                    break
                self._last_poll_tick = time.time()
                if not result.get("ok"):
                    desc = str(result.get("description", ""))
                    # token on another machine. Surface it loudly so the user
                    if "409" in desc or "Conflict" in desc:
                        if not conflict_warned:
                            _blog(f"[poll] 409 Conflict — another poller has the bot: {desc}\n")
                            self._emit_status({
                                "state": "error",
                                "message": "Another process is polling this bot. Stop the other shellframe/bot instance or use a different token.",
                                "conflict": True,
                            })
                            for uid in (self.config.allowed_users or []):
                                try:
                                    tg_api(self.config.bot_token, "sendMessage", {
                                        "chat_id": self._user_chat.get(uid, uid),
                                        "text": "⚠️ Bot conflict: another ShellBot/bot is polling this token. Messages will be flaky until the other instance stops.",
                                    })
                                except Exception:
                                    pass
                            conflict_warned = True
                        time.sleep(30)  # back off — don't spam Telegram with conflicting requests
                        continue
                    time.sleep(5)
                    continue
                if conflict_warned:
                    _blog("[poll] conflict cleared\n")
                    self._emit_status({"state": "connected", "bot": self.bot_info.get("username", "")})
                    conflict_warned = False
                updates = result.get("result", [])
                for update in updates:
                    self._offset = update["update_id"] + 1
                    self._save_offset()
                    if first_batch:
                        msg = update.get("message", {})
                        text = (msg.get("text") or "").strip().lower()
                        cmd = text.split()[0] if text else ""
                        if cmd in ("/restart", "/update_now", "/reload"):
                            _blog(f"  startup safety: skipping {cmd}\n")
                            continue
                    # Hand off to the dispatch worker — NEVER handle inline.
                    self._update_queue.put(update)
                    self._save_offset()
                first_batch = False
                if consecutive_errors:
                    _blog(f"[poll] recovered after {consecutive_errors} consecutive errors\n")
                    consecutive_errors = 0
                    backoff = 1.0
            except Exception as e:
                consecutive_errors += 1
                if consecutive_errors <= 3 or consecutive_errors % 10 == 0:
                    _blog(f"[poll] exception #{consecutive_errors} "
                          f"({type(e).__name__}): {e} — sleeping {backoff:.1f}s\n")
                time.sleep(backoff)
                backoff = min(backoff * 2, BACKOFF_MAX)

    def _dispatch_loop(self):
        """FIFO worker for inbound TG updates (see _update_queue in __init__).

        One update at a time — preserves arrival order for rapid message
        bursts into the same tab. A handler crash logs the traceback AND
        tells the sender to resend (the offset is already saved, so the
        message will NOT be re-fetched — silence here = permanent loss)."""
        while self.active and not self._stop_event.is_set():
            try:
                update = self._update_queue.get(timeout=1.0)
            except _queue.Empty:
                continue
            try:
                self._handle_update(update)
            except Exception as e:
                import traceback
                _blog(f"[dispatch] _handle_update crashed ({type(e).__name__}): {e}\n"
                      + traceback.format_exc() + "\n")
                chat_id = ((update.get("message") or {}).get("chat") or {}).get("id")
                if chat_id:
                    try:
                        tg_api(self.config.bot_token, "sendMessage", {
                            "chat_id": chat_id,
                            "text": f"⚠ 這則訊息處理時出錯（{type(e).__name__}），沒有送進分頁，請重發。",
                        })
                    except Exception:
                        pass

    def _watchdog_loop(self):
        """Monitor poll liveness. If `_last_poll_tick` goes stale (>120s with no
        network round-trip), the poll thread is wedged — trigger a hot-reload to
        reset it so /reload and /restart from TG keep working even after a bad
        network blip or system sleep."""
        STALL_THRESHOLD = 60.0
        while self.active and not self._stop_event.is_set():
            # Check every 30s — cheap, never itself hangs
            for _ in range(30):
                if self._stop_event.is_set() or not self.active:
                    return
                time.sleep(1)
            try:
                age = time.time() - getattr(self, '_last_poll_tick', time.time())
                if age > STALL_THRESHOLD:
                    _blog(f"[watchdog] poll stalled {age:.0f}s — triggering self-reload\n")
                    if self._on_reload:
                        threading.Thread(target=self._on_reload, daemon=True).start()
                        return
            except Exception as e:
                _blog(f"[watchdog] exception: {e}\n")

    LOCAL_MODEL_DIR = _Path.home() / ".local" / "share" / "shellframe" / "whisper-models"
    LOCAL_MODEL_NAME = "ggml-base.bin"
    LOCAL_MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin"
    LOCAL_MODEL_FALLBACKS = (
        _Path.home() / ".cache" / "whisper-models" / "ggml-base.bin",
        _Path("/opt/homebrew/share/whisper-cpp/ggml-base.bin"),
    )
    PLUGIN_FILE = _Path.home() / ".config" / "shellframe" / "stt_plugin.py"

    @classmethod
    def _stt_providers_from_config(cls) -> list:
        """Read provider chain from config.bridge.stt_providers, applying defaults."""
        try:
            from main import load_config
            cfg = load_config()
        except Exception:
            cfg = {}
        raw = (cfg.get("bridge", {}) or {}).get("stt_providers") or []
        normalized = []
        for p in raw:
            if not isinstance(p, dict) or not p.get("url"):
                continue
            normalized.append({
                "name": p.get("name") or p["url"],
                "url": p["url"].rstrip("/"),
                "health": p.get("health") or p["url"],
                "field": p.get("field") or "audio",
                "query": p.get("query") or None,
                "result_keys": p.get("result_keys") or ["text", "transcript"],
            })
        return normalized

    @classmethod
    def _stt_local_binary(cls):
        """Return path to whisper-cli binary if installed, else ''."""
        for name in ("whisper-cli", "whisper-cpp", "main"):
            p = shutil.which(name)
            if p:
                return p
        return ""

    @classmethod
    def _stt_local_model_path(cls):
        """Return path to local whisper model. Checks the shellframe-owned dir
        first, then common shared locations (yt-notion / brew / etc.), so a
        pre-existing download isn't redundantly duplicated."""
        primary = cls.LOCAL_MODEL_DIR / cls.LOCAL_MODEL_NAME
        if primary.exists():
            return str(primary)
        for fb in cls.LOCAL_MODEL_FALLBACKS:
            if fb.exists():
                return str(fb)
        return ""

    @classmethod
    def stt_status(cls, remote_url: str = "") -> dict:
        """Diagnostic: return state of local + plugin + remote provider chain."""
        local_bin = cls._stt_local_binary()
        local_model = cls._stt_local_model_path()
        local_ok = bool(local_bin and local_model)
        plugin_ok = cls.PLUGIN_FILE.exists()

        providers = cls._stt_providers_from_config()
        if remote_url:
            providers = [{
                "name": "custom",
                "url": remote_url.rstrip("/"),
                "health": remote_url.rstrip("/"),
                "field": "audio",
                "query": None,
            }] + providers

        endpoints_status = []
        first_ok = None
        for ep in providers:
            ep_ok = False
            ep_err = ""
            try:
                req = urllib.request.Request(ep["health"])
                with urllib.request.urlopen(req, timeout=3) as resp:
                    ep_ok = 200 <= resp.status < 500
            except Exception as e:
                ep_err = str(e)
            endpoints_status.append({
                "name": ep["name"],
                "url": ep["url"],
                "ready": ep_ok,
                "error": ep_err,
            })
            if ep_ok and first_ok is None:
                first_ok = ep

        return {
            "local": {
                "binary": local_bin,
                "model": local_model,
                "ready": local_ok,
            },
            "plugin": {
                "path": str(cls.PLUGIN_FILE),
                "ready": plugin_ok,
            },
            "remote": {
                "url": first_ok["url"] if first_ok else "",
                "active": first_ok["name"] if first_ok else "",
                "ready": first_ok is not None,
                "endpoints": endpoints_status,
                "configured": len(providers),
                "error": "" if first_ok else ("no providers configured" if not providers else "all unreachable"),
            },
        }

    def _transcribe_local(self, audio_path: str, resident: bool = True) -> str:
        """The words in an audio file, made on this computer: the resident engine (stt_server: a whisper-server kept
        running for a few minutes) when it runs here, else whisper-cli. Returns '' on failure. `resident` False: the
        caller already tried it (the live words)."""
        binary = self._stt_local_binary()
        model = self._stt_local_model_path()
        if not binary or not model:
            _blog(f"  local STT skipped: binary={binary!r} model={model!r}\n")
            return ""
        try:
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                _blog(f"  local STT: ffmpeg not found\n")
                return ""
            # A file of its own: the desktop microphone records .wav, and writing back onto the input made ffmpeg fail,
            # so the local engine never ran (12/17).
            wav_path = audio_path.rsplit(".", 1)[0] + ".sf16k.wav"
            r = subprocess.run(
                [ffmpeg, "-y", "-i", audio_path, "-ar", "16000", "-ac", "1", wav_path],
                capture_output=True, timeout=60,
            )
            if r.returncode != 0 or not _Path(wav_path).exists():
                _blog(f"  ffmpeg convert failed: {r.stderr[:200]}\n")
                _Path(wav_path).unlink(missing_ok=True)
                return ""
            if resident:
                try:
                    import stt_server
                    text = stt_server.resident(wav_path, final=True)
                except Exception as e:
                    _blog(f"  resident STT failed: {e}\n")
                    text = None
                if text is not None:
                    _Path(wav_path).unlink(missing_ok=True)
                    _blog(f"  local STT (resident) transcribed: {len(text)} chars\n")
                    return text

            # no --output-txt: whisper-cli prints the text, and "--output-txt false" left a .txt next to the audio.
            # No -nt either: decoding without timestamps drops the first sentence of a recording (12/17, measured on
            # the same audio with auto and zh); the timestamps it prints instead are taken off below.
            try:
                r = subprocess.run(
                    [binary, "-m", model, "-f", wav_path, "-l", "auto", "-np"],
                    capture_output=True, text=True, timeout=180,
                )
            finally:
                _Path(wav_path).unlink(missing_ok=True)
            text = _whisper_text(r.stdout)   # module level: mic_partial calls this method on a stand-in object
            _blog(f"  local STT transcribed: {len(text)} chars\n")
            return text
        except Exception as e:
            _blog(f"  local STT failed: {e}\n")
            return ""

    def _transcribe_plugin(self, audio_path: str) -> str:
        """Run a user-provided STT plugin if installed.

        Plugin contract: ~/.config/shellframe/stt_plugin.py exports
        `transcribe(audio_path: str) -> str` returning the recognized text
        (or empty string on failure)."""
        if not self.PLUGIN_FILE.exists():
            return ""
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("sf_stt_plugin", str(self.PLUGIN_FILE))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            if not hasattr(mod, "transcribe"):
                _blog(f"  STT plugin missing transcribe(): {self.PLUGIN_FILE}\n")
                return ""
            text = (mod.transcribe(audio_path) or "").strip()
            _blog(f"  STT plugin transcribed: {len(text)} chars\n")
            return text
        except Exception as e:
            _blog(f"  STT plugin failed: {e}\n")
            return ""

    def _transcribe_remote(self, audio_path: str, url: str = "") -> str:
        """Try the configured remote provider chain in order.
        Returns transcribed text, or '' if all providers fail."""
        chain = self._stt_providers_from_config()
        if url:
            chain = [{
                "name": "override",
                "url": url.rstrip("/"),
                "health": url.rstrip("/"),
                "field": "audio",
                "query": None,
                "result_keys": ["text", "transcript"],
            }] + chain

        if not chain:
            _blog(f"  remote STT: no providers configured\n")
            return ""

        import uuid, mimetypes, urllib.parse
        fname = _Path(audio_path).name
        ctype = mimetypes.guess_type(fname)[0] or "application/octet-stream"
        with open(audio_path, "rb") as f:
            file_data = f.read()

        last_err = ""
        for ep in chain:
            name = ep["name"]
            try:
                boundary = f"----sf{uuid.uuid4().hex}"
                body = (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{ep["field"]}"; filename="{fname}"\r\n'
                    f"Content-Type: {ctype}\r\n\r\n"
                ).encode("utf-8") + file_data + f"\r\n--{boundary}--\r\n".encode("utf-8")

                target = ep["url"]
                if ep.get("query"):
                    sep = "&" if "?" in target else "?"
                    target = target + sep + urllib.parse.urlencode(ep["query"])

                req = urllib.request.Request(
                    target,
                    data=body,
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                )
                with urllib.request.urlopen(req, timeout=180) as resp:
                    result = json.loads(resp.read().decode("utf-8"))
                text = ""
                for k in ep.get("result_keys", ["text", "transcript"]):
                    if result.get(k):
                        text = str(result[k]).strip()
                        break
                _blog(f"  remote STT [{name}] transcribed: {len(text)} chars\n")
                if text:
                    return text
                last_err = f"{name}: empty response"
            except Exception as e:
                last_err = f"{name}: {e}"
                _blog(f"  remote STT [{name}] failed: {e}\n")
                continue
        _blog(f"  all remote STT providers failed; last={last_err}\n")
        return ""

    def _transcribe_voice(self, audio_path: str) -> str:
        """Transcribe audio using configured backend. Returns '' on failure.

        Backend strategy from config.stt_backend:
          - 'auto'   (default): plugin → local → remote chain
          - 'plugin': user plugin only
          - 'local':  local whisper-cli only
          - 'remote': remote provider chain only
          - 'off':    disabled
        """
        backend = getattr(self.config, "stt_backend", "auto") or "auto"

        if backend == "off":
            return ""
        if backend == "plugin":
            return self._transcribe_plugin(audio_path)
        if backend == "local":
            return self._transcribe_local(audio_path)
        if backend == "remote":
            return self._transcribe_remote(audio_path)
        if backend == "remote_first":
            text = self._transcribe_plugin(audio_path)
            if text:
                return text
            text = self._transcribe_remote(audio_path)
            if text:
                return text
            return self._transcribe_local(audio_path)
        text = self._transcribe_plugin(audio_path)
        if text:
            return text
        text = self._transcribe_local(audio_path)
        if text:
            return text
        return self._transcribe_remote(audio_path)

    # any failure so a refine outage never drops the message.
    _REFINE_DEFAULT_URL = "http://127.0.0.1:1234/v1/chat/completions"
    _REFINE_SYS_CLEAN = (
        "你是語音輸入整理器。使用者剛用語音講了一段話，這是語音轉文字(STT)的逐字稿，"
        "可能有口語贅字(嗯、那個、就是、這樣子、然後)、重複、明顯的同音辨識錯字、缺標點、沒分段。"
        "請輸出整理後的版本：修正明顯辨識錯誤、去除口語贅字與重複、補上完整標點符號"
        "(，。、？！：「」)與適當分行，讓語意通順好讀。嚴格保留原意與所有具體資訊(數字、名稱、路徑、需求細節)，"
        "不要摘要、不要刪減內容、不要加入使用者沒講的東西、不要回答或執行其中的問題。"
        "只輸出整理後的文字本身，使用繁體中文，不要任何前言或解釋。"
    )
    _REFINE_SYS_SUMMARY = (
        "你是語音輸入整理器。使用者剛用語音講了一段話(STT 逐字稿)。"
        "先理解他的真實意圖，再輸出結構化的整理：用一句話點出重點，必要時用條列列出要點/需求/待辦。"
        "修正辨識錯字、去除口語贅字。保留所有具體資訊，不要加入沒講的內容、不要回答問題。"
        "只輸出整理後的文字，使用繁體中文，不要任何前言。"
    )

    def _refine_settings(self) -> dict:
        s = _read_settings()
        return {
            "enabled": s.get("voice_refine", True) is not False,
            "url": (s.get("voice_refine_url") or self._REFINE_DEFAULT_URL).rstrip("/"),
            "model": s.get("voice_refine_model") or "",
            "style": s.get("voice_refine_style") or "clean",
        }

    def _refine_pick_model(self, base_url: str) -> str:
        """Ask the OpenAI-compatible endpoint for a usable chat model id
        (skips embedding models). Returns '' if none/unreachable."""
        try:
            models_url = base_url.rsplit("/chat/completions", 1)[0] + "/models"
            req = urllib.request.Request(models_url)
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode())
            for m in data.get("data", []):
                mid = m.get("id", "")
                low = mid.lower()
                if mid and not any(x in low for x in ("embed", "ocr", "vision", "-vl", "rerank")):
                    return mid
        except Exception:
            pass
        return ""

    def _refine_transcript(self, text: str) -> str:
        """Rewrite a raw STT transcript into clean intended text via a local
        LLM. Returns the original text unchanged on disable or any failure."""
        cfg = self._refine_settings()
        if not cfg["enabled"] or not (text or "").strip():
            return text
        model = cfg["model"] or self._refine_pick_model(cfg["url"])
        if not model:
            _blog("  refine skipped: no chat model at endpoint\n")
            return text
        system = self._REFINE_SYS_SUMMARY if cfg["style"] == "summary" else self._REFINE_SYS_CLEAN
        payload = json.dumps({
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": text},
            ],
            "temperature": 0.2,
            "stream": False,
        }).encode()
        try:
            req = urllib.request.Request(
                cfg["url"], data=payload,
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode())
            refined = (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
            refined = re.sub(r'^```[\w]*\n?|\n?```$', '', refined).strip().strip('"').strip()
            if refined:
                _blog(f"  refine ok: {len(text)}→{len(refined)} chars via {model}\n")
                return refined
        except Exception as e:
            _blog(f"  refine failed ({model}): {e}\n")
        return text

    _TG_GETFILE_MAX = 20 * 1024 * 1024

    def _fetch_media(self, media: dict, default_ext: str, chat_id, label: str) -> str:
        """下載一個 TG 媒體物件（photo/document/video/audio…）到本地，回本地路徑
        或 ''。任何失敗都會**主動通知使用者**（絕不靜默丟棄）：檔案超過 20MB
        getFile 上限、getFile/下載失敗，都回一則說明。media 是 TG 的媒體 dict
        （含 file_id、可能有 file_size / file_name / mime_type）。"""
        if not isinstance(media, dict) or not media.get("file_id"):
            return ""
        size = media.get("file_size") or 0
        if size and size > self._TG_GETFILE_MAX:
            mb = size / 1024 / 1024
            _blog(f"  {label} too big: {mb:.1f}MB > 20MB getFile 上限\n")
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": (f"⚠ 收到{label}（{mb:.0f}MB），但超過 Telegram bot 的 "
                         "20MB 下載上限，無法取得。\n改用其他方式傳：把檔案存到共用"
                         "位置貼路徑、或壓縮/裁短到 20MB 以下再傳。"),
            })
            return ""
        ext = _Path(media.get("file_name", "")).suffix or default_ext
        path = self._download_tg_file(media["file_id"], ext)
        if not path:
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": (f"⚠ 收到{label}但下載失敗（可能超過 20MB、網路逾時或 "
                         "Telegram 暫時性錯誤），沒有送進分頁，請重試或改貼路徑。"),
            })
        return path

    def _download_tg_file(self, file_id: str, ext: str = "") -> str:
        """Download a Telegram file by file_id, save to CLAUDE_TMP. Returns local path or ''."""
        try:
            result = tg_api(self.config.bot_token, "getFile", {"file_id": file_id})
            if not result.get("ok"):
                _blog(f"  getFile failed: {result.get('description','?')}\n")
                return ""
            file_path = result["result"].get("file_path", "")
            if not file_path:
                return ""
            if not ext:
                ext = _Path(file_path).suffix or ".bin"
            elif not ext.startswith("."):
                ext = "." + ext
            url = f"https://api.telegram.org/file/bot{self.config.bot_token}/{file_path}"
            req = urllib.request.Request(url)
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
            from datetime import datetime
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            tmp_dir = _Path.home() / ".claude" / "tmp"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            local = tmp_dir / f"tg_{ts}{ext}"
            local.write_bytes(data)
            return str(local)
        except Exception:
            return ""

    @staticmethod
    def _load_presets() -> list:
        """Load presets from main config.json (for inline keyboard pickers)."""
        try:
            from main import load_config
            cfg = load_config()
            return cfg.get("presets", []) or []
        except Exception:
            return []

    def _handle_callback_query(self, cq: dict):
        """Handle inline keyboard button taps."""
        cq_id = cq.get("id", "")
        data = cq.get("data", "")
        user = cq.get("from", {})
        user_id = user.get("id", 0)
        message = cq.get("message", {}) or {}
        chat_id = message.get("chat", {}).get("id", 0)
        message_id = message.get("message_id", 0)

        _blog(f"_handle_callback_query: data={data!r} user={user_id}\n")

        if user_id not in (self.config.allowed_users or []):
            tg_api(self.config.bot_token, "answerCallbackQuery", {
                "callback_query_id": cq_id, "text": "Access denied"})
            return

        if (bridge_home.on_choice(self, data, chat_id, message_id, cq_id) or bridge_home.on_list_button(self, data, chat_id, cq_id)
                or tg_reply_route.on_callback(self, data, chat_id, message_id, cq_id)):
            return
        tg_api(self.config.bot_token, "answerCallbackQuery", {"callback_query_id": cq_id})
        if bridge_queue.on_callback(self, data, chat_id, message_id):
            return
        bridge_home.person_tapped(self, data)

        if data.startswith("new:"):
            choice = data[4:]
            if choice == "cancel":
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": "✕ 已取消",
                })
                return
            presets = self._load_presets()
            preset = next((p for p in presets if p.get("name") == choice), None)
            if not preset:
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": f"❌ Preset not found: {choice}",
                })
                return
            preset_cmd = preset.get("cmd", "")
            if not preset_cmd:
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": f"❌ Preset has no cmd",
                })
                return
            self._user_chat[user_id] = chat_id
            def _do_create():
                new_sid = ""
                err = ""
                if self._on_new_session:
                    try:
                        new_sid = self._on_new_session(preset_cmd)
                    except Exception as e:
                        err = str(e)
                else:
                    result = self._sfctl_call("new_session", {"cmd": preset_cmd})
                    if result.get("success"):
                        new_sid = result.get("details", {}).get("sid", "")
                    else:
                        err = result.get("message", "")
                if new_sid:
                    self._user_active[user_id] = new_sid
                    self._default_active_sid = new_sid
                    slot = self.slots.get(new_sid)
                    idx = f"（/{slot.index}）" if slot else ""
                    tg_api(self.config.bot_token, "editMessageText", {
                        "chat_id": chat_id, "message_id": message_id,
                        "text": (f"✚ {preset.get('icon', '▶')} "
                                 f"{preset.get('name')} 已建立{idx}\n"
                                 "已切到這個分頁（/list 可看全部）"),
                    })
                    if self._on_input_blocked:
                        for _ in range(16):
                            time.sleep(0.5)
                            try:
                                reason = self._on_input_blocked(new_sid) or ""
                            except Exception:
                                reason = ""
                            if reason:
                                self._offer_trust_buttons(
                                    new_sid, chat_id,
                                    (self.slots[new_sid].label
                                     if new_sid in self.slots
                                     else preset.get("name") or new_sid),
                                    reason)
                                break
                else:
                    tg_api(self.config.bot_token, "editMessageText", {
                        "chat_id": chat_id, "message_id": message_id,
                        "text": f"❌ Create failed: {err or 'unknown error'}",
                    })
            threading.Thread(target=_do_create, daemon=True).start()
            return

        if data.startswith("trust:"):
            parts = data.split(":", 2)
            sid = parts[1] if len(parts) > 1 else ""
            want = (parts[2] if len(parts) > 2 else "") == "yes"
            slot = self.slots.get(sid)
            label = slot.label if slot else sid
            ok = False
            if self._on_answer_dialog and sid:
                try:
                    ok = bool(self._on_answer_dialog(sid, want))
                except Exception as e:
                    _blog(f"[trust] answer failed sid={sid}: {e}\n")
            if ok and want:
                text = (f"✅ 已替「{label}」選「Yes, I trust this folder」，"
                        "分頁可以用了，直接把訊息發過來。")
            elif ok:
                text = f"✕ 已替「{label}」選「No, exit」，分頁會關掉。"
            else:
                text = (f"⚠ 沒能替「{label}」按下去——對話框可能已經不在，"
                        "或畫面讀不到選項。到桌面看一下比較快。")
            tg_api(self.config.bot_token, "editMessageText", {
                "chat_id": chat_id, "message_id": message_id, "text": text,
            })
            return

        if data.startswith("close:"):
            parts = data.split(":", 2)
            choice = parts[1] if len(parts) > 1 else ""
            if choice == "no":
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": "✕ 取消",
                })
                return
            if choice == "yes":
                target_sid = parts[2] if len(parts) > 2 else self.get_active_sid(user_id)
                if not target_sid or target_sid not in self.slots:
                    tg_api(self.config.bot_token, "editMessageText", {
                        "chat_id": chat_id, "message_id": message_id,
                        "text": "Session already gone.",
                    })
                    return
                label = self.slots[target_sid].label
                def _do_close():
                    ok = False
                    err = ""
                    if self._on_close_session:
                        try:
                            self._on_close_session(target_sid)
                            ok = True
                        except Exception as e:
                            err = str(e)
                    else:
                        result = self._sfctl_call("close_session", {"sid": target_sid})
                        ok = result.get("success", False)
                        err = result.get("message", "")
                    if ok:
                        new_sid = self.get_active_sid(user_id)
                        new_label = self.slots[new_sid].label if new_sid and new_sid in self.slots else "none"
                        tg_api(self.config.bot_token, "editMessageText", {
                            "chat_id": chat_id, "message_id": message_id,
                            "text": f"✕ Closed {label}\nSwitched to {new_label}",
                        })
                    else:
                        tg_api(self.config.bot_token, "editMessageText", {
                            "chat_id": chat_id, "message_id": message_id,
                            "text": f"❌ Close failed: {err or 'unknown error'}",
                        })
                threading.Thread(target=_do_close, daemon=True).start()
                return

        if data.startswith("update:"):
            choice = data[7:]
            if choice == "no":
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": "✕ 取消",
                })
                return
            if choice == "now":
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": "⬇️ 拉取更新中…",
                })
                self._user_chat[user_id] = chat_id
                self._apply_update(chat_id)
                return

        if data.startswith("vcancel:"):
            token = data.split(":", 1)[1]
            self._pending_voice.pop(token, None)
            tg_api(self.config.bot_token, "editMessageText", {
                "chat_id": chat_id, "message_id": message_id,
                "text": "✕ 已取消（未送出）",
            })
            return

        if data.startswith("vapply:"):
            token = data.split(":", 1)[1]
            pending = self._pending_voice.pop(token, None)
            if not pending:
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": "⚠ 這則語音已失效（可能重啟過），請重錄。",
                })
                return
            self._user_chat[user_id] = chat_id
            preview = pending["text"][:120] + ('…' if len(pending["text"]) > 120 else '')
            tg_api(self.config.bot_token, "editMessageText", {
                "chat_id": chat_id, "message_id": message_id,
                "text": f"✅ 已送出：{preview}",
            })
            synthetic = {"message": {
                "text": pending["text"],
                "from": {"id": pending["user_id"]},
                "chat": {"id": pending["chat_id"]},
                "reply_to_message": pending.get("reply_to"),
            }}
            threading.Thread(
                target=self._handle_update, args=(synthetic,), daemon=True).start()
            return

        if data.startswith("mchoice:"):
            parts = data.split(":", 2)
            if len(parts) < 3:
                return
            sid, choice = parts[1], parts[2]
            slot = self.slots.get(sid)
            if not slot:
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": "Session already gone."})
                return
            self._user_chat[user_id] = chat_id
            self._user_active[user_id] = sid
            slot.pending_menu = False
            slot.pending_menu_options = []
            try:
                slot.write_fn(choice)
            except Exception as e:
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": f"送出失敗：{e}"})
                return
            tg_api(self.config.bot_token, "editMessageText", {
                "chat_id": chat_id, "message_id": message_id,
                "text": f"✅ 已選 {choice}，確認中…"})

            def _confirm(slot=slot, chat_id=chat_id, message_id=message_id, choice=choice):
                for _ in range(12):
                    time.sleep(0.5)
                    try:
                        tail = self._live_tail(slot, rows=12)
                    except Exception:
                        continue
                    m = re.search(r'Set model to\s+([^\n]+?)\s*(?:and saved[^\n]*)?$',
                                  tail, re.M)
                    if m:
                        tg_api(self.config.bot_token, "editMessageText", {
                            "chat_id": chat_id, "message_id": message_id,
                            "text": (f"✅ {slot.label} 模型已切換：{m.group(1).strip()}"
                                     "（已存為新 session 預設）")})
                        return
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": (f"✳ 已送出選擇 {choice}，但 6 秒內沒在畫面看到確認。"
                             f"用 /{slot.index} 切過去或 /fetch 檢查。")})
            threading.Thread(target=_confirm, daemon=True).start()
            return

        if data.startswith("mcancel:"):
            sid = data.split(":", 1)[1]
            slot = self.slots.get(sid)
            if slot:
                slot.pending_menu = False
                slot.pending_menu_options = []
                try:
                    slot.write_fn("\x1b")
                except Exception:
                    pass
            tg_api(self.config.bot_token, "editMessageText", {
                "chat_id": chat_id, "message_id": message_id,
                "text": "已取消，模型未變更。"})
            return

        if data.startswith("efchoice:"):
            # /effort：efchoice:<kind>:<sid>:<token>。claude token=層級字串、
            # codex token=reasoning 選單編號。各自驅動原生 UX（見 _apply_effort_*）。
            parts = data.split(":", 3)
            if len(parts) < 4:
                return
            kind, sid, token = parts[1], parts[2], parts[3]
            slot = self.slots.get(sid)
            if not slot:
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": "Session already gone."})
                return
            self._user_chat[user_id] = chat_id
            self._user_active[user_id] = sid
            tg_api(self.config.bot_token, "editMessageText", {
                "chat_id": chat_id, "message_id": message_id,
                "text": f"🧠 套用推理深度中…（{slot.label}）"})

            def _run(kind=kind, slot=slot, token=token,
                     chat_id=chat_id, message_id=message_id):
                try:
                    if kind == "claude":
                        got = self._apply_effort_claude(slot, token)
                        label = token
                    else:
                        got = self._apply_effort_codex(slot, token)
                        label = dict(self._EFFORT_CODEX).get(token, token)
                except Exception as e:
                    tg_api(self.config.bot_token, "editMessageText", {
                        "chat_id": chat_id, "message_id": message_id,
                        "text": f"❌ 套用失敗：{type(e).__name__}: {e}"})
                    return
                if got:
                    tg_api(self.config.bot_token, "editMessageText", {
                        "chat_id": chat_id, "message_id": message_id,
                        "text": f"✅ {slot.label} 推理深度 → {got}"})
                else:
                    tg_api(self.config.bot_token, "editMessageText", {
                        "chat_id": chat_id, "message_id": message_id,
                        "text": (f"✳ 已送出（{label}），但沒在畫面看到確認。"
                                 f"用 /{slot.index} 切過去或 /fetch 檢查。")})
            threading.Thread(target=_run, daemon=True).start()
            return

        if data.startswith("efcancel:"):
            sid = data.split(":", 1)[1]
            slot = self.slots.get(sid)
            if slot:
                try:
                    slot.write_fn("\x1b")
                except Exception:
                    pass
            tg_api(self.config.bot_token, "editMessageText", {
                "chat_id": chat_id, "message_id": message_id,
                "text": "已取消，推理深度未變更。"})
            return

        if data.startswith("rlchoice:"):
            parts = data.split(":", 2)
            if len(parts) < 3:
                return
            sid, choice = parts[1], parts[2]
            slot = self.slots.get(sid)
            if not slot:
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": "Session already gone."})
                return
            self._user_chat[user_id] = chat_id
            self._user_active[user_id] = sid
            label_map = {"1": "⏳ 等待重置", "2": "💳 改用 usage credits"}
            label_text = label_map.get(choice, choice)
            try:
                slot.write_fn(f"{choice}\r")
                # don't stay silent (shouldn't happen, but cheap insurance).
                self._rate_limit_seen.pop(sid, None)
                self._save_state()
            except Exception as e:
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": f"送出失敗：{e}"})
                return
            tg_api(self.config.bot_token, "editMessageText", {
                "chat_id": chat_id, "message_id": message_id,
                "text": f"✅ 已選「{label_text}」，送出中…"})
            _blog(f"[rate-limit] {sid} user chose {choice!r}\n")
            return

        if data.startswith("choice:"):
            parts = data.split(":", 2)
            if len(parts) < 3:
                return
            sid, choice = parts[1], parts[2]
            slot = self.slots.get(sid)
            if not slot:
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id, "message_id": message_id,
                    "text": "Session already gone.",
                })
                return
            self._user_chat[user_id] = chat_id
            self._user_active[user_id] = sid
            self._default_active_sid = sid
            on_screen = bool(slot.pending_menu or slot.pending_menu_options)
            slot.pending_menu = False
            slot.pending_menu_options = []
            try:
                api = bridge_home._api(self)
                if api is not None:
                    import tab_delivery
                    tab_delivery.answer_choice(api, sid, choice, "menu" if on_screen else "red", write=slot.write_fn)
                else:
                    slot.write_fn(f"{choice}\r")
                with slot.output_lock:
                    slot.turn_epoch += 1
                    slot.has_user_msg = True
                    slot.awaiting_response = True
                    slot.last_write_ts = time.time()
                    slot.stall_warned = False
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": f"已送出選項 {choice} → [{slot.label}]",
                })
            except Exception as e:
                tg_api(self.config.bot_token, "editMessageText", {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": f"❌ Send failed: {e}",
                })
            self._save_state()
            return

    def _apply_update(self, chat_id: int):
        """Pull + restart if needed. Shared by /update inline button and the
        back-compat /update_now command."""
        if not self._on_restart or not self._on_check_update:
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id, "text": "Update not available.",
            })
            return
        def _do():
            try:
                result = self._sfctl_call("do_update", {})
                if not result.get("success"):
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": f"❌ {result.get('message', 'Update failed')}",
                    })
                    return
                details = result.get("details", {})
                new_ver = details.get("version", "?")
                needs_restart = details.get("needs_restart", False)
                if needs_restart:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": f"✅ 拉到 v{new_ver} — 觸發重啟（session 會保留）",
                    })
                    self._on_restart()
                else:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": f"✅ 拉到 v{new_ver} — 純 UI 改動，下次 reload 即可",
                    })
            except Exception as e:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": f"❌ Update failed: {e}",
                })
        threading.Thread(target=_do, daemon=True).start()

    def _handle_update(self, update: dict):
        cq = update.get("callback_query")
        if cq:
            self._handle_callback_query(cq)
            return

        msg = update.get("message")
        if not msg:
            return

        user = msg.get("from", {})
        user_id = user.get("id", 0)
        chat_id = msg.get("chat", {}).get("id", 0)
        text = msg.get("text", "")
        caption = msg.get("caption", "")

        self._user_chat[user_id] = chat_id

        file_paths = list(msg.get("_sf_files") or [])
        has_photo = bool(msg.get("photo"))
        has_doc = bool(msg.get("document"))
        has_voice = bool(msg.get("voice"))
        has_audio = bool(msg.get("audio"))
        has_video = bool(msg.get("video"))
        has_video_note = bool(msg.get("video_note"))
        has_animation = bool(msg.get("animation"))
        media_present = any((has_photo, has_doc, has_voice, has_audio,
                             has_video, has_video_note, has_animation))
        _blog(f"_handle_update: text={text!r} caption={caption!r} photo={has_photo} "
              f"doc={has_doc} voice={has_voice} audio={has_audio} video={has_video} "
              f"video_note={has_video_note} animation={has_animation}\n")
        if has_photo:
            path = self._fetch_media(msg["photo"][-1], ".png", chat_id, "圖片")
            if path:
                file_paths.append(path)
        if has_doc:
            path = self._fetch_media(msg["document"], ".bin", chat_id, "檔案")
            if path:
                file_paths.append(path)
        if has_video:
            path = self._fetch_media(msg["video"], ".mp4", chat_id, "影片")
            if path:
                file_paths.append(path)
        if has_video_note:
            path = self._fetch_media(msg["video_note"], ".mp4", chat_id, "圓形短片")
            if path:
                file_paths.append(path)
        if has_animation:
            path = self._fetch_media(msg["animation"], ".mp4", chat_id, "動圖")
            if path:
                file_paths.append(path)

        if has_voice or has_audio:
            media = msg.get("voice") or msg.get("audio")
            ext = ".oga" if has_voice else (_Path(media.get("file_name", "")).suffix or ".mp3")
            audio_path = self._download_tg_file(media["file_id"], ext)
            _blog(f"  voice download: path={audio_path!r}\n")
            if not audio_path:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": "⚠ 語音檔下載失敗（Telegram getFile 沒拿到檔案），"
                            "這則沒有送進 session。請再錄一次或改打字。",
                }, timeout=10)
                return
            if audio_path:
                refine_on = self._refine_settings()["enabled"]
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": "🎙 轉錄整理中…" if refine_on else "🎙 轉錄中…",
                })
                transcribed = self._transcribe_voice(audio_path)
                if transcribed:
                    refined = self._refine_transcript(transcribed)
                    if text:
                        fwd_text = text + " " + refined
                    else:
                        fwd_text = f"🎙 {refined}"
                    if not voice_apply_gate():
                        text = fwd_text
                        _blog(f"  voice auto-submit (gate off): {fwd_text[:60]!r}\n")
                    else:
                        self._voice_seq += 1
                        token = str(self._voice_seq)
                        self._pending_voice[token] = {
                            "text": fwd_text, "user_id": user_id, "chat_id": chat_id,
                            "reply_to": msg.get("reply_to_message"),
                        }
                        body = f"🎙 {refined[:800]}{'…' if len(refined) > 800 else ''}"
                        if refined.strip() != transcribed.strip():
                            raw_preview = transcribed[:200] + ('…' if len(transcribed) > 200 else '')
                            body += f"\n\n原稿：{raw_preview}"
                        body += "\n\n送出到 session？"
                        tg_api(self.config.bot_token, "sendMessage", {
                            "chat_id": chat_id,
                            "text": body,
                            "reply_markup": {"inline_keyboard": [[
                                {"text": "✅ Apply", "callback_data": f"vapply:{token}"},
                                {"text": "✕ Cancel", "callback_data": f"vcancel:{token}"},
                            ]]},
                        })
                        return
                else:
                    status = self.stt_status()
                    backend = getattr(self.config, "stt_backend", "auto") or "auto"
                    plugin_ok = status.get("plugin", {}).get("ready", False)
                    local_ok = status.get("local", {}).get("ready", False)
                    remote = status.get("remote", {}) or {}
                    remote_ok = remote.get("ready", False)
                    eps = remote.get("endpoints", []) or []
                    lines = ["⚠ 語音轉錄失敗", f"Mode: {backend}"]
                    lines.append(f"Plugin: {'✓' if plugin_ok else '✗'}")
                    lines.append(f"Local:  {'✓' if local_ok else '✗ not installed'}")
                    if not eps:
                        lines.append("Remote: ✗ no providers configured")
                    else:
                        for ep in eps:
                            mark = '✓' if ep.get("ready") else '✗'
                            lines.append(f"  {mark} {ep.get('name')}")
                    if not (plugin_ok or local_ok or remote_ok):
                        lines.append("")
                        lines.append("💡 設定 → Telegram Bridge → 🎙 STT")
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": "\n".join(lines),
                    })
                    return

        if not text and not file_paths:
            if media_present and not caption:
                _blog("  media-only message: all downloads failed, nothing forwarded\n")
            return

        if bridge_home.try_pair(self, user_id, chat_id, text):
            return
        if user_id not in (self.config.allowed_users or []):
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": "Access denied.",
            })
            return

        if self.paused and self.config.auto_resume_on_message:
            self.paused = False
            self._emit_status({"state": "connected", "bot": self.bot_info.get("username", ""), "auto_resumed": True})

        if not text and caption:
            text = caption

        escaped_slash = bool(text) and text.startswith("//") and len(text) > 2
        if escaped_slash:
            text = text[1:]

        if text and text.startswith("/") and not file_paths and not escaped_slash:
            cmd = text.split()[0][1:].split("@")[0].lower()
            if cmd in ('list', 'status', 'pause', 'resume', 'start', 'help', 'reload', 'close', 'new', 'restart', 'update', 'update_now', 'fetch', 'usage', '水位', 'model', 'effort', '推理', 'rename', '改名', 'break', 'stop', 'esc', 'interrupt', '中斷', '打斷', 'voice', '語音', 'quiet', '安靜', 'delay', 'link', 'relaunch', 'group', 'groups', 'home') or cmd.isdigit():
                # Non-blocking: reaction failures don't block command dispatch.
                message_id = msg.get("message_id")
                if message_id:
                    threading.Thread(
                        target=lambda: tg_api(self.config.bot_token, "setMessageReaction", {
                            "chat_id": chat_id,
                            "message_id": message_id,
                            "reaction": [{"type": "emoji", "emoji": "👀"}],
                        }),
                        daemon=True,
                    ).start()
                self._handle_command(cmd, user_id, chat_id, text)
                return
            # Don't add prefix — send the raw slash command to the CLI

        if self.paused:
            return

        route = tg_reply_route.intercept(self, update, msg, user_id, chat_id, text, file_paths)
        if route is tg_reply_route.STOP:
            return
        if route:
            text = tg_reply_route.wrap(self, route, text)
        if not route and bridge_home.wake_for(self, user_id, chat_id, update):
            return
        active_sid = self.get_active_sid(user_id)
        # Ensure user is tracked in _user_active (so flush/typing can find them)
        # ——但重啟後使用者原本選的分頁還沒註冊（pending）時不要把「第一格」
        if (active_sid and not route and user_id not in self._user_active
                and user_id not in (getattr(self, "_pending_user_active", None) or {})):
            self._user_active[user_id] = active_sid
        if route:
            active_sid = route["sid"]
        if not active_sid or active_sid not in self.slots:
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": "No active session. Use /list to see available sessions.",
            })
            return

        slot = self.slots[active_sid]
        username = user.get("username") or user.get("first_name", "user")

        parts = []
        wrap_with_preamble = False
        if text:
            is_cli_cmd = text.startswith("/")
            is_menu_choice = (
                slot.pending_menu
                and text.strip().isdigit()
                and 1 <= int(text.strip()) <= 9
            )
            if is_cli_cmd:
                parts.append(text)
            elif is_menu_choice:
                parts.append(text.strip())
                slot.pending_menu = False
            elif self.config.prefix_enabled:
                parts.append(f"{username}: {text}")
                wrap_with_preamble = True
            else:
                parts.append(text)
                wrap_with_preamble = True
        for fp in file_paths:
            parts.append(fp)
        forwarded = " ".join(parts)

        if not forwarded.strip():
            return

        if file_paths:
            count = len(file_paths)
            names = ", ".join(_Path(p).name for p in file_paths)
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": f"📎 {count} file{'s' if count > 1 else ''} received: {names}",
            })

        track = []
        origin_msg_id = msg.get("message_id")
        if self._reactions_enabled():
            self._react_async(chat_id, origin_msg_id, self.REACTION_SEEN)
        track.append(forwarded)

        if wrap_with_preamble:
            preamble = get_tg_prompt()
            if preamble:
                track.append(preamble)
                payload = preamble + "\n\n" + forwarded
            else:
                payload = forwarded
        else:
            payload = forwarded

        if wrap_with_preamble:
            marker_token = f"TG_REPLY_{uuid.uuid4().hex[:8]}"
            start_marker = f"[[{marker_token}]]"
            end_marker = f"[[/{marker_token}]]"
            marker_prompt = (
                f"最終要回 Telegram 的文字請放在 {start_marker} 和 {end_marker} 之間。"
                "標記外可以思考或操作，但手機只會收到標記內文字。"
            )
            # 語意：進度不要包。follow-up 能力本身保留——背景任務真的完成時
            if is_line_oriented(slot.cmd or ""):
                marker_prompt += (
                    "（重要）標記只用在**最終回覆**：進度、「正在檢查…」、"
                    "「讓我先讀…」這類過程說明請寫在標記外，不要包進標記，"
                    "否則手機會收到一堆半成品訊息。一個任務完成才包一次。"
                )
            payload = marker_prompt + "\n\n" + payload
            track.append(marker_prompt)
            marker = {"start": start_marker, "end": end_marker, "prompt": marker_prompt}
        else:
            marker = None

        show_wrapper = show_tg_wrapper()
        visible_payload = payload
        if wrap_with_preamble and show_wrapper and payload != forwarded:
            tag = "[SF-TG wrapper]"
            visible_payload = f"{tag}\n{payload}"
            track.append(tag)
        elif wrap_with_preamble and not show_wrapper:
            visible_payload = payload

        if wants_system_directive(slot.cmd) and visible_payload != forwarded:
            framed = frame_system_directive(visible_payload, forwarded)
            if framed != visible_payload:
                visible_payload = framed
                track.append(SYSTEM_DIRECTIVE_START)
                track.append(SYSTEM_DIRECTIVE_END)
        # Pasted as words between ESC[200~ and ESC[201~ below: no ESC, C1 or other control inside (an ESC[201~ in a
        # message would end the paste early), a carriage return a newline (term_text.paste_safe).
        visible_payload = term_text.paste_safe(visible_payload)

        self._begin_turn(slot, marker, track)

        def _send():
            notify_failed = False
            defer_unconfirmed = False
            write_error = ""
            with slot.write_lock:
                if slot.prepare_fn:
                    try:
                        slot.prepare_fn()
                    except Exception:
                        pass
                if (not slot.ready_confirmed
                        and _detect_ai(getattr(slot, "cmd", "") or "")):
                    blocked = self._wait_input_safe(slot)
                    if not blocked:
                        slot.ready_confirmed = True
                    else:
                        _blog(f"[ready] {slot.sid} 未就緒，這則不注入\n")
                        self._react_async(chat_id, origin_msg_id, None)
                        threading.Thread(
                            target=self._notify_input_blocked,
                            args=(slot, chat_id, blocked), daemon=True).start()
                        return False
                if bridge_queue.wait_turn(self, slot, chat_id) == "expired":
                    bridge_queue.abandon(self, slot, marker)
                    self._react_async(chat_id, origin_msg_id, None)
                    return False

                def _inject():
                    nonlocal write_error
                    try:
                        slot.write_fn("\x15")
                        time.sleep(0.05)
                        # atomically so embedded newlines don't prematurely submit
                        slot.write_fn("\x1b[200~" + visible_payload + "\x1b[201~")
                        self._wait_paste_drain(slot, len(visible_payload))
                        _blog(f"[send] {slot.sid} submit CR len={len(visible_payload)}\n")
                        slot.write_fn("\r")
                    except Exception as e:
                        write_error = f"{type(e).__name__}: {e}"
                        _blog(f"[send] {slot.sid} write_fn FAILED: {write_error}\n")
                        return False
                    time.sleep(0.6)
                    after = self._live_tail(slot)
                    if (
                        re.search(r'\[Pasted (?:Content|text)[^\]]*\]', after or "", re.I)
                        and not _TURN_BUSY_RE.search(after or "")
                    ):
                        _blog(f"[send] {slot.sid} submit LF fallback after paste chip\n")
                        try:
                            slot.write_fn("\n")
                        except Exception as e:
                            write_error = f"{type(e).__name__}: {e}"
                            return False
                    return True

                inject_t0 = time.time()
                delivered = None
                injected = _inject()
                _slot_cmd = getattr(slot, "cmd", "") or ""
                if injected and is_line_oriented(_slot_cmd):
                    _blog(f"[send] {slot.sid} line-oriented agent → "
                          f"skip delivery verification\n")
                elif injected and _detect_ai(_slot_cmd):
                    delivered, residue = self._verify_injection(
                        slot, visible_payload, inject_t0)
                    if not delivered and residue:
                        # 全量重貼安全（Ctrl-U 對多行 composer 可能只清一行，
                        _blog(f"[send] {slot.sid} residue → bare Enter nudge\n")
                        try:
                            slot.write_fn("\r")
                        except Exception as e:
                            write_error = f"{type(e).__name__}: {e}"
                            _blog(f"[send] {slot.sid} nudge write failed: {write_error}\n")
                        delivered, residue = self._verify_injection(
                            slot, visible_payload, inject_t0, window=4.0)
                    if not delivered and residue:
                        _blog(f"[send] {slot.sid} delivery unconfirmed + residue → retry\n")
                        if slot.prepare_fn:
                            try:
                                slot.prepare_fn()
                            except Exception:
                                pass
                        inject_t0 = time.time()
                        _inject()
                        delivered, residue = self._verify_injection(
                            slot, visible_payload, inject_t0)
                        if not delivered and residue:
                            _blog(f"[send] {slot.sid} delivery FAILED after retry\n")
                            notify_failed = True
                    elif not delivered:
                        # 無殘留可安全重試（重試有重複送出風險），但也不能
                        _blog(f"[send] {slot.sid} delivery UNCONFIRMED (no residue) → deferred verdict\n")
                        defer_unconfirmed = True
            if write_error:
                self._react_async(chat_id, origin_msg_id, None)
                try:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": (f"⚠ 寫入「{slot.label}」失敗，訊息沒有送出"
                                 f"（分頁可能已關閉／tmux session 不在了）。\n"
                                 f"原因：{write_error[:120]}"),
                    }, timeout=10)
                except Exception:
                    pass
            elif notify_failed:
                self._react_async(chat_id, origin_msg_id, None)
                try:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": (f"⚠ 無法確認訊息已送進「{slot.label}」。"
                                 f"若該分頁沒動靜請直接重發，或用 /{slot.index} "
                                 "切過去看狀態、/fetch 看最新回覆。"),
                    })
                except Exception:
                    pass
            elif defer_unconfirmed:
                threading.Thread(
                    target=self._deferred_delivery_verdict,
                    args=(slot, chat_id, inject_t0, 45.0, origin_msg_id),
                    daemon=True).start()
            elif delivered or delivered is None:
                self._react_async(chat_id, origin_msg_id, self.REACTION_DELIVERED)

        def _send_tracked():
            slot.inject_pending = True
            try:
                _send()
            finally:
                slot.inject_pending = False

        threading.Thread(target=_send_tracked, daemon=True).start()

    _INJECT_ANSI_RE = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07')

    def _wait_paste_drain(self, slot, nchars: int):
        """貼上後、送 Enter 前的等待——等 composer echo「安靜」而非固定 0.3s。

        Windows/ConPTY 把整段 payload 逐字合成 key events，client 端（尤其
        codex/crossterm 讀 win32 事件、拿不到 bracketed-paste 框架，靠連續
        輸入 burst 偵測貼上）drain 大 payload 常超過 0.3s；CR 在 burst 窗內
        到達會被當成「換行」插進 composer 而不是送出——訊息整段卡在輸入框
        （Windows 掉訊主因）。改成等最後一個輸出 chunk 靜止 >= QUIET 才視為
        ingest 完成；idle 動畫（spinner/游標重繪）可能讓畫面永不安靜，
        cap 保底、按 payload 長度放大。"""
        QUIET = 0.25
        t0 = time.time()
        floor = t0 + 0.3
        cap = t0 + (3.0 if _IS_WIN else 1.0) + min(3.0, nchars / 4000.0)
        while True:
            now = time.time()
            if now >= cap:
                break
            last = getattr(slot, "last_chunk_ts", 0.0) or 0.0
            if now >= floor and (now - last) >= QUIET:
                break
            time.sleep(0.05)

    def _live_tail(self, slot, rows: int = 10) -> str:
        """注入訊號用的「現在畫面尾端」文字（footer 區）。

        v0.29.1 之前這裡用 peek_fn()（最後 ~1KB 原始 PTY bytes）——那是
        「歷史」不是「現在」：turn 結束後的收尾重繪若不足 1KB，舊的
        'esc to interrupt' footer 會殘留在 ring 裡，idle 分頁被 busy guard
        誤擋最多 120s（回報：「/fetch 之後訊息送不進去、沒反應」），送達
        驗證也會拿殘影假 delivered → 真失敗不重試不通知。live pyte screen
        沒有記憶效應，footer 在就是在。取最後 rows 個非空行，避免對話
        內文提到 'esc to interrupt' 造成誤判。無 pyte screen 時（測試
        fake slot）退回 ring bytes。

        rows=10（原本 6）：footer 區在 tmux 狀態列 + 「bypass permissions」
        提示 + composer 上下框線 + 輸入行之後，spinner 剛好卡在第 6 行——
        任何一條額外 chrome（「✔ Update installed」、排隊訊息提示）就把它
        擠出取樣窗。螢幕高度已對齊真實 PTY，多取幾行不會撈到畫面外的殘影。"""
        if getattr(slot, "screen", None) is not None:
            try:
                lines = [l for l in self._slot_display(slot) if l.strip()]
                return "\n".join(lines[-rows:])
            except Exception:
                pass
        try:
            return (slot.peek_fn() or "") if slot.peek_fn else ""
        except Exception:
            return ""

    def _notify_input_blocked(self, slot, chat_id, reason: str):
        """被啟動對話框擋下：先把選項帶回 TG，帶不動才退回純文字說明。

        信任按鈕只給真的信任對話框。以前任何原因都套「停在信任對話框」＋按鈕，
        被一般選單（或誤判）擋下時也這樣講，使用者照著按「信任」什麼都不會發生，
        訊息也沒送進去。"""
        is_trust = "信任" in (reason or "") or "No, exit" in (reason or "")
        if is_trust and self._offer_trust_buttons(slot.sid, chat_id, slot.label, reason):
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": f"（剛剛那則沒有送進「{slot.label}」，回答完再重發一次）",
            }, timeout=10)
            return
        text = (f"⚠「{slot.label}」還卡在{reason}，這則沒有送進去。\n"
                "先把那個對話框處理掉再重發——硬送會被當成在對話框裡選"
                "項目，分頁可能因此被關掉。")
        tg_reply_route.note_tab(self, slot.sid, chat_id, text, tg_api(
            self.config.bot_token, "sendMessage", {"chat_id": chat_id, "text": text}, timeout=10))

    def _offer_trust_buttons(self, sid: str, chat_id, label: str, reason: str = ""):
        """把 CLI 的啟動信任對話框帶回 TG，用 inline 按鈕讓使用者直接回答。

        這個對話框的游標**預設停在 No, exit**，所以既不能盲按 Enter，也不能
        叫使用者「硬送一則訊息」——兩者都會把分頁關掉。純手機操作時桌面根本
        不在手邊，選項一定要帶回來。"""
        if not self._on_answer_dialog:
            return False
        slot = self.slots.get(sid)
        if slot is not None:
            if slot.trust_prompt_sent:
                return False
            slot.trust_prompt_sent = True
        tail = f"（{reason}）" if reason else ""
        ask = (f"❓「{label}」停在 Claude Code 的信任對話框{tail}。\n"
               "這個對話框游標預設在「No, exit」，硬送訊息會把分頁關掉，"
               "所以先在這裡回答：")
        tg_reply_route.note_tab(self, sid, chat_id, ask, tg_api(self.config.bot_token, "sendMessage", {
            "chat_id": chat_id,
            "text": ask,
            "reply_markup": {"inline_keyboard": [[
                {"text": "✅ 信任這個資料夾", "callback_data": f"trust:{sid}:yes"},
                {"text": "✕ 關掉分頁", "callback_data": f"trust:{sid}:no"},
            ]]},
        }))
        return True

    def _wait_input_safe(self, slot, timeout: float = 20.0) -> str:
        """新分頁的第一則訊息：確認畫面不是卡在會吃掉輸入的啟動對話框。

        沒有這道閘門時，訊息會直接打進 trust prompt 之類的選單——Ctrl-U ＋
        一整段文字 ＋ Enter 在選單裡就是「選一個選項」，而 Claude Code 信任
        對話框第 2 項是 **No, exit**：分頁被自己收到的訊息關掉，訊息也一起
        消失。日常使用中，手機端 /new 開的分頁就是這樣沒的（注入後畫面
        沒殘留、沒開回合，3 分鐘後 tmux session 直接不見）。

        回傳擋下的原因，空字串＝可以送。偵測不到危險就放行（fail open），
        所以偵測失準最多是退回舊行為，不會把正常分頁的訊息擋死。
        只擋第一次：放行過就記在 slot.ready_confirmed，之後不再 capture-pane。
        """
        if not self._on_input_blocked:
            return ""
        deadline = time.time() + timeout
        reason = ""
        while time.time() < deadline:
            try:
                reason = self._on_input_blocked(slot.sid) or ""
            except Exception as e:
                _blog(f"[ready] {slot.sid} check failed ({type(e).__name__}: {e})"
                      " → 放行\n")
                return ""
            if not reason:
                return ""
            time.sleep(1.0)
        return reason

    def _deferred_delivery_verdict(self, slot, chat_id, injected_at,
                                   extra_wait: float = 45.0, origin_msg_id=None):
        """「不確定且無殘留」的延遲判定——先不吵，再觀察最長 extra_wait 秒。

        8s 驗證窗有結構性盲區：快回合在兩次 0.5s poll 之間就開始又結束
        （footer 抓不到），而 extraction 走 marker 路徑最長要等 30s 的
        fallback 才會發生 → 假警報「⚠ 無法確認已送進」發完、回覆才進來
        （回報 2026-07-24 截圖，HR 分頁連兩天中招）。這裡看到 turn 訊號
        或「這次注入之後」的 extraction 就靜默收工；真的全程無聲才警告。"""
        deadline = time.time() + extra_wait
        while time.time() < deadline:
            try:
                if getattr(slot, "last_extraction_ts", 0.0) > injected_at:
                    _blog(f"[send] {slot.sid} deferred verdict: reply extracted → OK\n")
                    self._react_async(chat_id, origin_msg_id, self.REACTION_DELIVERED)
                    return
                if _TURN_BUSY_RE.search(self._live_tail(slot) or ""):
                    _blog(f"[send] {slot.sid} deferred verdict: turn running → OK\n")
                    self._react_async(chat_id, origin_msg_id, self.REACTION_DELIVERED)
                    return
                if self._hook_says_working(slot, injected_at):
                    _blog(f"[send] {slot.sid} deferred verdict: hook says working → OK\n")
                    self._react_async(chat_id, origin_msg_id, self.REACTION_DELIVERED)
                    return
            except Exception:
                pass
            time.sleep(1.0)
        _blog(f"[send] {slot.sid} deferred verdict: still silent after "
              f"{extra_wait:.0f}s → notify\n")
        self._react_async(chat_id, origin_msg_id, None)
        try:
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": (f"⚠ 無法確認訊息已送進「{slot.label}」。"
                         f"若該分頁沒動靜請直接重發，或用 /{slot.index} "
                         "切過去看狀態、/fetch 看最新回覆。"),
            })
        except Exception:
            pass

    def _hook_says_working(self, slot, injected_at: float) -> bool:
        """True when the agent hooks report this tab working since the injection.

        This is the same signal the status badge uses, and unlike the screen it
        does not depend on a particular CLI printing a particular string."""
        cb = getattr(self, "_on_agent_status", None)
        if not cb:
            return False
        try:
            got = cb(slot.sid)
            res, age = got if isinstance(got, tuple) else (got, 0.0)
            if not res:
                return False
            if age is not None and age > 30:
                return False
            if (res.get("state") or "").lower() not in ("working", "busy", "running"):
                return False
            since = res.get("since") or res.get("ts") or 0
            return (not since) or float(since) >= injected_at - 2.0
        except Exception:
            return False

    def _verify_injection(self, slot, payload, injected_at, window=8.0):
        """(delivered, residue) — 送達驗證。

        delivered=True 只憑強訊號：turn 開始（esc to interrupt footer）或
        「這次注入之後」bridge 抽到新回覆（last_extraction_ts > injected_at
        —— 不能跟 slot.last_write_ts 比：extraction loop 抽到前一輪回覆時
        會把 last_write_ts 歸零，任何舊 extraction 都會假 delivered）。
        residue=True＝驗證窗結束時 payload 尾段仍掛在畫面上且無 turn 訊號
        —— 幾乎確定沒送進去，可安全重試（重試前 Ctrl-U 會清掉殘文，不會
        變成重複送出）。兩者皆 False＝不確定（極短回合／畫面已捲走）：
        不重試、不吵人，交給既有 stall watchdog。

        殘留取樣用 payload「最後一個非空行」而非跨行尾段——composer 摺疊
        顯示時畫面上只有最後一行，跨行取樣會漏判。"""
        tail = ""
        for ln in reversed((payload or "").splitlines()):
            ln_norm = re.sub(r"\s+", "", ln)
            if len(ln_norm) >= 6:
                tail = ln_norm[-24:]
                break
        if not tail:
            tail = re.sub(r"\s+", "", payload or "")[-24:]
        recent = ""
        t0 = time.time()
        while time.time() - t0 < window:
            recent = self._live_tail(slot)
            if _TURN_BUSY_RE.search(recent or ""):
                return True, False
            if getattr(slot, "last_extraction_ts", 0.0) > injected_at:
                return True, False
            if bridge_delivery.prompt_accepted(getattr(self, "_on_agent_status", None), getattr(slot, "sid", ""), injected_at):
                return True, False
            time.sleep(0.5)
        return False, bridge_delivery.residue_in_composer(
            self._INJECT_ANSI_RE.sub('', recent or ""), tail)

    def _slot_menu_text(self, user_id) -> str:
        """編號→分頁名的精簡清單（不含回覆預覽，/N 打錯時直接附上）。"""
        active_sid = self.get_active_sid(user_id)
        with self._slots_lock:
            rows = [(self.slots[sid].index, self.slots[sid].label,
                     sid == active_sid) for sid in self._slot_order]
        if not rows:
            return "（目前沒有任何分頁）"
        return "\n".join(f"/{i}  {label}{'  ◀ 現在在這' if act else ''}"
                          for i, label, act in rows)

    def _handle_command(self, cmd: str, user_id: int, chat_id: int, text: str = ""):
        """Handle slash commands. `text` is the full message text (for argv parsing)."""
        if bridge_home.handle_command(self, cmd, user_id, chat_id):
            return

        if cmd in ("list", "status"):
            self._prune_stale_slots(force=True)
            state = "paused ⏸" if self.paused else "connected ●"
            bot = self.bot_info.get("username", "?")
            active_sid = self.get_active_sid(user_id)
            with self._slots_lock:
                slots_snapshot = [(sid, self.slots[sid]) for sid in self._slot_order]
            lines = [f"📋 ShellBot — {state} @ @{bot}", ""]
            for sid, slot in slots_snapshot:
                marker = " ◀ active" if sid == active_sid else ""
                model = self._slot_model_suffix(slot).lstrip(" ·").strip()
                model_tag = f"  〔{model}〕" if model else ""
                lines.append(f"\n/{slot.index}  {slot.label}{bridge_home.kind_note(self, sid)}{model_tag}{marker}")
                lines.append(bridge_home.list_snippet(self._peek_last_response(slot)))
            if not slots_snapshot:
                lines.append("  (no sessions)")
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id, "text": "\n".join(lines),
            })
            bridge_home.after_list(self, chat_id)

        elif cmd == "model":
            self._handle_model_command(user_id, chat_id)

        elif cmd in ("effort", "推理"):
            self._handle_effort_command(user_id, chat_id)

        elif cmd in ("usage", "水位"):
            # take several seconds) so the poll loop never blocks. Result goes
            # back to the TG user, never into the agent's conversation.
            active_sid = self.get_active_sid(user_id)
            if not active_sid or active_sid not in self.slots:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": "No active session. Use /list to see available sessions.",
                })
                return

            def _do_usage(sid=active_sid, chat_id=chat_id):
                result = self._sfctl_call("usage", {"sid": sid}, timeout=30.0)
                text = result.get("message") or "用量查詢失敗"
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": text,
                })

            threading.Thread(target=_do_usage, daemon=True).start()

        elif cmd in ("quiet", "安靜"):
            active_sid = self.get_active_sid(user_id)
            slot = self.slots.get(active_sid) if active_sid else None
            if not slot:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": "沒有 active session。"})
            else:
                slot._hb_quiet = True
                _blog(f"[heartbeat] {slot.sid} /quiet — muted for this epoch\n")
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": (f"🔕 這一輪不再提醒「{slot.label}」的進度。"
                             "回覆好了還是會送給你；下一則訊息自動恢復。"),
                })

        elif cmd == "pause":
            self.pause()
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id, "text": "Bridge paused ⏸",
            })

        elif cmd == "resume":
            self.resume()
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id, "text": "Bridge resumed ●",
            })

        elif cmd.isdigit():
            idx = int(cmd)
            switch_msg = None
            switch_slot = None
            switch_head = ""
            out_of_range = 0
            with self._slots_lock:
                if 1 <= idx <= len(self._slot_order):
                    sid = self._slot_order[idx - 1]
                    self._user_active[user_id] = sid
                    slot = self.slots[sid]
                    switch_slot = slot
                    last_resp = self._peek_last_response(slot)
                    switch_head = f"Switched to {slot.label} (/{slot.index})"
                    switch_msg = ""
                    if last_resp:
                        preview = last_resp[:3000] + "\n...(truncated)" if len(last_resp) > 3000 else last_resp
                        switch_msg = f"\n\n💬 Last AI response:\n{preview}"
                else:
                    out_of_range = -1
            if switch_slot is not None:
                switch_msg = (switch_head
                              + self._slot_model_suffix(switch_slot)
                              + switch_msg)
            if switch_msg:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": switch_msg,
                })
            if out_of_range:
                n = len(self._slot_order)
                head = (f"⚠ 沒有 /{idx} —— 目前 {n} 個分頁（/1–/{n}）。"
                        if n else "⚠ 目前沒有任何分頁。")
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": f"{head}\n分頁關掉後編號會往前遞補，舊清單會過期。"
                            f"\n\n{self._slot_menu_text(user_id)}",
                })

        elif cmd == "relaunch":
            active_sid = self.get_active_sid(user_id)
            slot = self.slots.get(active_sid) if active_sid else None
            if not active_sid or not slot:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": "沒有 active 分頁，先 /list 選一個。"})
                return

            def _do_relaunch(sid=active_sid, chat_id=chat_id):
                res = self._sfctl_call("relaunch", {"sid": sid}, timeout=30.0)
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": res.get("message") or "重啟失敗"})

            threading.Thread(target=_do_relaunch, daemon=True).start()

        elif cmd == "delay":
            argv = (text or "").split(maxsplit=2)[1:]
            sub = (argv[0].lower() if argv else "list")

            if sub == "list" or not argv:
                res = self._sfctl_call("delay_list", {}, timeout=10.0)
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": res.get("message") or "查詢失敗"})
                return
            if sub == "cancel":
                did = argv[1].strip() if len(argv) > 1 else ""
                if not did:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id, "text": "用法：/delay cancel <id>（/delay 看 id）"})
                    return
                res = self._sfctl_call("delay_cancel", {"id": did}, timeout=10.0)
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": res.get("message") or "取消失敗"})
                return

            delay_sec = _parse_duration(argv[0])
            prompt = argv[1] if len(argv) > 1 else ""
            if delay_sec is None or not prompt.strip():
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": "用法：/delay 30m 你的 prompt\n（時間可 30m／2h／90s／1h30m）\n"
                            "查詢：/delay　收回：/delay cancel <id>"})
                return
            active_sid = self.get_active_sid(user_id)
            slot = self.slots.get(active_sid) if active_sid else None
            if not active_sid or not slot:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": "沒有 active 分頁，先 /list 選一個。"})
                return
            res = self._sfctl_call("delay_schedule", {
                "sid": active_sid, "text": prompt, "delay_sec": delay_sec,
                "chat_id": chat_id, "label": slot.label}, timeout=10.0)
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id, "text": res.get("message") or "排程失敗"})

        elif cmd in ("group", "groups"):
            argv = (text or "").split(None, 2)[1:]
            def _do_group(argv=argv, chat_id=chat_id):
                if not argv:
                    res = self._sfctl_call("group_list", {}, timeout=15.0)
                    det = (res.get("details") or {})
                    gs = det.get("groups") or []
                    if not res.get("success"):
                        msg = res.get("message") or "群組功能沒開"
                    elif not gs:
                        roles = "、".join(det.get("roles") or []) or "(名冊是空的)"
                        msg = ("還沒有任何群組。在電腦的設定 → Bots → 角色群組裡建立。\n"
                               f"可用角色：{roles}")
                    else:
                        lines = ["🧑‍🤝‍🧑 角色群組："]
                        for g in gs:
                            lines.append(f"• {g['name']}：{'、'.join(g.get('roles') or [])}")
                        lines.append("\n用法：/group <名稱> <訊息>")
                        msg = "\n".join(lines)
                    tg_api(self.config.bot_token, "sendMessage",
                           {"chat_id": chat_id, "text": msg})
                    return
                if len(argv) < 2:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": "用法：/group <群組名稱> <訊息>；/group 單獨用可看清單"})
                    return
                res = self._sfctl_call("group_send",
                                       {"name": argv[0], "text": argv[1]},
                                       timeout=90.0)
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": (res.get("message") or "群發失敗")
                            + ("\n各角色的回覆會照原本的方式分別回到這裡。"
                               if res.get("success") else "")})
            threading.Thread(target=_do_group, daemon=True).start()

        elif cmd == "link":
            argv = (text or "").split()[1:]
            sub = (argv[0].lower() if argv else "status")

            def _do_link(sub=sub, argv=argv, chat_id=chat_id):
                if sub == "pair":
                    result = self._sfctl_call("link_pair", {}, timeout=15.0)
                elif sub == "join" and len(argv) >= 2 and argv[1].startswith("shellframe://"):
                    result = self._sfctl_call("link_join", {"url": argv[1]}, timeout=45.0)
                elif sub == "join":
                    if len(argv) < 3:
                        tg_api(self.config.bot_token, "sendMessage", {
                            "chat_id": chat_id,
                            "text": "用法：/link join <host[:port]> <配對碼>\n"
                                    "　　　/link join shellframe://pair?d=…（貼配對連結）"})
                        return
                    hostport, code = argv[1], argv[2]
                    host, _, port = hostport.partition(":")
                    result = self._sfctl_call("link_join", {
                        "host": host, "port": int(port or 8767),
                        "code": code}, timeout=30.0)
                elif sub == "unpair":
                    if len(argv) < 2:
                        tg_api(self.config.bot_token, "sendMessage", {
                            "chat_id": chat_id,
                            "text": "用法：/link unpair <peer 名稱>"})
                        return
                    result = self._sfctl_call("link_unpair",
                                              {"peer": " ".join(argv[1:])},
                                              timeout=15.0)
                else:
                    result = self._sfctl_call("link_status", {}, timeout=15.0)
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": result.get("message") or "Frame Link 操作失敗",
                })

            threading.Thread(target=_do_link, daemon=True).start()

        elif cmd == "reload":
            if self._on_reload:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": "🔄 Hot-reloading bridge module...",
                })
                def _do_reload():
                    try:
                        result = self._on_reload()
                        if isinstance(result, str):
                            result = json.loads(result)
                        msg = result.get("message", "done") if isinstance(result, dict) else str(result)
                        tg_api(self.config.bot_token, "sendMessage", {
                            "chat_id": chat_id,
                            "text": f"✅ {msg}",
                        })
                    except Exception as e:
                        tg_api(self.config.bot_token, "sendMessage", {
                            "chat_id": chat_id,
                            "text": f"❌ Reload failed: {e}",
                        })
                threading.Thread(target=_do_reload, daemon=True).start()
            else:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": "Reload not available (no callback registered).",
                })

        elif cmd == "close":
            active_sid = self.get_active_sid(user_id)
            if not active_sid:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": "No active session to close.",
                })
                return
            slot = self.slots.get(active_sid)
            label = slot.label if slot else active_sid
            if len(self.slots) <= 1:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": "Can't close the last session.",
                })
                return
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": f"Close {label} ({active_sid})?\nThis kills the session — any unsaved CLI state is lost.",
                "reply_markup": {"inline_keyboard": [[
                    {"text": "✕ Close", "callback_data": f"close:yes:{active_sid}"},
                    {"text": "Cancel", "callback_data": "close:no"},
                ]]},
            })

        elif cmd == "new":
            parts = text.split(maxsplit=1) if text else []
            if len(parts) <= 1:
                presets = self._load_presets()
                if presets:
                    keyboard = []
                    row = []
                    for i, p in enumerate(presets):
                        icon = p.get("icon", "▶")
                        name = p.get("name", "preset")
                        row.append({
                            "text": f"{icon} {name}",
                            "callback_data": f"new:{name}",
                        })
                        if len(row) == 2:
                            keyboard.append(row)
                            row = []
                    if row:
                        keyboard.append(row)
                    keyboard.append([{"text": "❌ Cancel", "callback_data": "new:cancel"}])
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": "✚ 選擇 preset，或直接回 `/new <command>` 開自訂指令：",
                        "reply_markup": {"inline_keyboard": keyboard},
                    })
                    return
                preset_cmd = "claude"
            else:
                preset_cmd = parts[1]
            def _do_new():
                new_sid = ""
                err = ""
                if self._on_new_session:
                    try:
                        new_sid = self._on_new_session(preset_cmd)
                    except Exception as e:
                        err = str(e)
                else:
                    result = self._sfctl_call("new_session", {"cmd": preset_cmd})
                    if result.get("success"):
                        new_sid = result.get("details", {}).get("sid", "")
                    else:
                        err = result.get("message", "")
                if new_sid:
                    self._user_active[user_id] = new_sid
                    self._default_active_sid = new_sid
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": f"✚ Created new session: {preset_cmd}\nSwitched to it. Use /list to see all.",
                    })
                else:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": f"❌ Create failed: {err or 'unknown error'}",
                    })
            threading.Thread(target=_do_new, daemon=True).start()

        elif cmd == "restart":
            if not self._on_restart:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": "Restart not available.",
                })
                return
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": "♻️ 重啟 ShellBot 中… session 會自動 reattach",
            })
            def _do_restart():
                try:
                    self._on_restart()
                except Exception as e:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id, "text": f"❌ Restart failed: {e}",
                    })
            threading.Thread(target=_do_restart, daemon=True).start()

        elif cmd in ("update", "update_now"):
            if not self._on_check_update:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": "Update check not available.",
                })
                return
            if cmd == "update_now":
                self._apply_update(chat_id)
                return
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id, "text": "🔍 檢查更新中…",
            })
            def _do_update():
                try:
                    info = self._on_check_update()
                    if isinstance(info, str):
                        info = json.loads(info)
                    local = info.get("local", "?")
                    remote = info.get("remote", "?")
                    if info.get("update_available"):
                        tg_api(self.config.bot_token, "sendMessage", {
                            "chat_id": chat_id,
                            "text": f"⬆️ 有新版本\n本地: v{local}\n遠端: v{remote}",
                            "reply_markup": {"inline_keyboard": [[
                                {"text": "⬇️ Update Now", "callback_data": "update:now"},
                                {"text": "Cancel", "callback_data": "update:no"},
                            ]]},
                        })
                    else:
                        tg_api(self.config.bot_token, "sendMessage", {
                            "chat_id": chat_id, "text": f"✅ 已是最新版 (v{local})",
                        })
                except Exception as e:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id, "text": f"❌ Update check failed: {e}",
                    })
            threading.Thread(target=_do_update, daemon=True).start()

        elif cmd in ("voice", "語音"):
            parts = (text or "").split(maxsplit=1)
            arg = parts[1].strip() if len(parts) > 1 else ""
            cfg = self._refine_settings()
            if arg.lower() in ("on", "開"):
                _update_settings({"voice_refine": True})
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": "🎙 語音整理：已開啟 ✅"})
                return
            if arg.lower() in ("off", "關"):
                _update_settings({"voice_refine": False})
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": "🎙 語音整理：已關閉（送原始逐字稿）"})
                return
            if arg:
                _update_settings({"voice_refine_model": arg})
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": f"🎙 語音整理模型 → {arg}"})
                return
            def _do_voice_status(cfg=cfg, chat_id=chat_id):
                models = []
                try:
                    models_url = cfg["url"].rsplit("/chat/completions", 1)[0] + "/models"
                    req = urllib.request.Request(models_url)
                    with urllib.request.urlopen(req, timeout=6) as resp:
                        data = json.loads(resp.read().decode())
                    models = [m.get("id", "") for m in data.get("data", []) if m.get("id")]
                except Exception:
                    pass
                cur = cfg["model"] or "(自動挑選)"
                lines = [
                    "🎙 語音整理設定",
                    f"狀態：{'開 ✅' if cfg['enabled'] else '關'}",
                    f"模型：{cur}",
                    f"端點：{cfg['url']}",
                    "",
                ]
                if models:
                    lines.append("可用模型：")
                    for m in models:
                        lines.append(f"  {'▸' if m == cfg['model'] else '·'} {m}")
                    lines.append("")
                    lines.append("切換：/voice <模型名>　開關：/voice on|off")
                else:
                    lines.append("⚠ 端點連不到或沒模型")
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": "\n".join(lines)})
            threading.Thread(target=_do_voice_status, daemon=True).start()

        elif cmd in ("break", "stop", "esc", "interrupt", "中斷", "打斷"):
            active_sid = self.get_active_sid(user_id)
            if not active_sid or active_sid not in self.slots:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": "No active session.",
                })
                return
            slot = self.slots[active_sid]

            def _do_break(slot=slot, chat_id=chat_id):
                try:
                    with slot.write_lock:
                        if slot.prepare_fn:
                            try:
                                slot.prepare_fn()
                            except Exception:
                                pass
                        slot.write_fn("\x1b")
                    _blog(f"[break] {slot.sid} sent ESC (interrupt)\n")
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": f"⎋ 已送 ESC 中斷「{slot.label}」（/{slot.index}）",
                    })
                except Exception as e:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id, "text": f"❌ 中斷失敗: {e}",
                    })
            threading.Thread(target=_do_break, daemon=True).start()

        elif cmd == "fetch":
            active_sid = self.get_active_sid(user_id)
            if not active_sid or active_sid not in self.slots:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id, "text": "No active session.",
                })
                return
            slot = self.slots[active_sid]
            status = ""
            if getattr(slot, "inject_pending", False):
                status = "📨 你的訊息還在排隊（分頁回合進行中，尚未送入）\n"
            elif _TURN_BUSY_RE.search(self._live_tail(slot)):
                status = "⏳ 回合進行中，新回覆還在生成——以下是上一則回覆\n"
            reply_text = self._peek_last_response(slot)
            if not reply_text:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": (status or "") + "No AI reply found in current session.",
                })
                return
            if len(reply_text) > 4000:
                reply_text = reply_text[:4000] + "\n…(truncated)"
            header = f"📌 {slot.label} (/{slot.index})\n{status}" if status else f"📌 {slot.label} (/{slot.index})"
            msg_text = f"{header}\n\n{reply_text}"
            # Don't pin (v0.11.58: the pinned banner in chat is noisy
            tg_reply_route.note_tab(self, active_sid, chat_id, msg_text, tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id, "text": msg_text,
            }))

        elif cmd in ("rename", "改名"):
            parts = (text or "").split(maxsplit=2)
            args = parts[1:]
            target_slot = None
            if len(args) >= 2 and args[0].isdigit():
                idx = int(args[0])
                target_slot = next(
                    (s for s in self.slots.values() if s.index == idx), None)
                new_name = args[1].strip()
                if not target_slot:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id, "text": f"找不到編號 /{idx} 的分頁，先 /list 看一下。"})
                    return
            else:
                new_name = " ".join(args).strip()
                active_sid = self.get_active_sid(user_id)
                target_slot = self.slots.get(active_sid) if active_sid else None
                if not target_slot:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id, "text": "沒有 active session，先用 /list 選一個。"})
                    return
            if not new_name:
                tg_api(self.config.bot_token, "sendMessage", {
                    "chat_id": chat_id,
                    "text": "用法：/rename <新名稱>（改目前分頁）或 /rename <編號> <新名稱>"})
                return
            if len(new_name) > 60:
                new_name = new_name[:60]

            def _do_rename(slot=target_slot, name=new_name, chat_id=chat_id):
                old = slot.label
                result = self._sfctl_call("rename", {"sid": slot.sid, "name": name})
                if result.get("success"):
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": f"✏️ /{slot.index}「{old}」→「{name}」"})
                else:
                    tg_api(self.config.bot_token, "sendMessage", {
                        "chat_id": chat_id,
                        "text": f"❌ 改名失敗：{result.get('message', 'IPC timeout')}"})
            threading.Thread(target=_do_rename, daemon=True).start()

        elif cmd in ("start", "help"):
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": (
                    "ShellBot Bridge\n\n"
                    "Sessions:\n"
                    "  /list — sessions + bridge state (with last-response preview)\n"
                    "  /fetch — fetch latest AI reply\n"
                    "  /new [cmd] — new session (default: claude)\n"
                    "  /close — close current session (with confirm)\n"
                    "  /1, /2, … — switch session\n"
                    "  /rename <新名> — 改目前分頁名；/rename <編號> <新名> 改指定分頁（alias /改名）\n"
                    "  /effort — 調目前分頁推理深度（claude/codex，inline 按鈕；alias /推理）\n"
                    "  //xxx — 強制把 /xxx 原文送進分頁（例：//new 送分頁的 /new，"
                    "不會被 bridge 攔截）\n"
                    "  /break — 中斷目前分頁 AI（送 ESC；alias /stop /中斷）\n"
                    "  /voice — 語音整理設定/切模型（/voice <模型>、/voice on|off）\n\n"
                    "Bridge control:\n"
                    "  /pause — pause bridge (bot ignores non-slash messages)\n"
                    "  /resume — resume\n\n"
                    "App control:\n"
                    "  /reload — hot-reload bridge code (picks up bridge_telegram.py changes)\n"
                    "  /restart — full app restart (sessions persist via tmux)\n"
                    "  /update — check for updates; inline button to apply\n\n"
                    "Any other /slashcommand is forwarded to the active session as raw CLI input."
                ),
            })

        else:
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id,
                "text": f"Unknown command /{cmd}. Use /list to see sessions.",
            })


    def get_primary_active_sid(self) -> str:
        """Return the active session sid for the primary (first) TG user."""
        self._prune_stale_slots()
        if self._user_active:
            return next(iter(self._user_active.values()))
        default = getattr(self, '_default_active_sid', None)
        if default and default in self.slots:
            return default
        return self._slot_order[0] if self._slot_order else ""

    def switch_active_session(self, sid: str):
        """Switch all TG users to the given session and notify them."""
        if sid not in self.slots:
            return
        slot = self.slots[sid]
        self._default_active_sid = sid
        for uid in list(self._user_active):
            self._user_active[uid] = sid
        for uid in self._user_chat:
            self._user_active[uid] = sid
        last_resp = self._peek_last_response(slot)
        switch_msg = f"Switched to {slot.label} (/{slot.index})"
        if last_resp:
            preview = last_resp[:3000] + "\n...(truncated)" if len(last_resp) > 3000 else last_resp
            switch_msg += f"\n\n💬 Last AI response:\n{preview}"
        for chat_id in set(self._user_chat.values()):
            tg_api(self.config.bot_token, "sendMessage", {
                "chat_id": chat_id, "text": switch_msg,
            })

    def get_status(self) -> dict:
        return {
            "bridge_id": self.bridge_id,
            "state": "paused" if self.paused else ("connected" if self.connected else
                                                    ("connecting" if getattr(self, "connecting", False) else "stopped")),
            "connecting": bool(getattr(self, "connecting", False)),
            "bot": self.bot_info.get("username", ""),
            "bot_name": self.bot_info.get("first_name", ""),
            "paused": self.paused,
            "active": self.active,
            "sessions": len(self.slots),
            "active_sid": self.get_primary_active_sid(),
        }
