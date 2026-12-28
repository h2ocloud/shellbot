#!/usr/bin/env python3
"""
shellframe — Multi-tab GUI terminal with clipboard image paste support.
Runs any CLI tool (Claude, Codex, bash, etc.) in tabbed PTY sessions.

Mac: WKWebView + pty.fork()
Windows: Edge WebView2 + subprocess
"""

from __future__ import annotations
import atexit
import codecs
import copy
import ctypes
import ctypes.util
import errno
import importlib
import inspect
import json
import os
import platform
import glob
import re
import shlex
import tempfile
import shutil
import signal
import subprocess
import sys
import threading
import functools
import time
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path
from queue import SimpleQueue

_PATH_AT_START = os.environ.get("PATH", "")

import webview

sys.path.insert(0, str(Path(__file__).parent))
import bridge_telegram
import agent_link
import agent_model
import agent_prompts
import sf_lang
import tab_delivery
import term_text
import delay_queue
import agent_status
import launch_cmd
import pi_tabs
import win_shell
import agent_cursor
import agent_grok
import account_manager
import app_bundle
import restart_wait
import bot_names
import bots
import guide
import sf_config
import sf_config_history
if __name__ == "__main__":      # the app itself: it may write the real config.json, also from code that runs at import
    sf_config.mark_app_process()
import js_guard
import output_pump
import sf_trail
from api_history import HistoryApiMixin
from api_schedules import SchedulesApiMixin
import api_host
api_host.bind(globals())

# Before the mixins: api_update snapshots these at import time to report what the
# running process actually loaded.
APP_DIR = Path(__file__).parent
VERSION_FILE = APP_DIR / "version.json"
REPO_URL = "https://raw.githubusercontent.com/h2ocloud/shellbot/main/version.json"

from api_accounts import AccountsApiMixin
from api_bridges import BridgesApiMixin
from api_desktop import DesktopApiMixin
from api_extensions import ExtensionsApiMixin
from api_link import LinkApiMixin
from api_remote import RemoteApiMixin
from api_status import StatusApiMixin
from api_update import UpdateApiMixin
from api_voice import VoiceApiMixin
from api_stt_models import SttModelsApiMixin
from api_voice_control import VoiceControlApiMixin
from api_voice_mode import VoiceModeApiMixin
from api_tmux import TmuxApiMixin
from api_bots import BotsApiMixin
from api_bots_external import BotsExternalApiMixin
from api_bots_primary import BotsPrimaryApiMixin
from api_bot_clones import BotClonesApiMixin
from api_bot_memory import BotMemoryApiMixin
from api_tab_model import TabModelApiMixin
from api_chat import ChatApiMixin, ensure_ui_style
from api_push import PushApiMixin
from api_connect import ConnectApiMixin
from api_guide import GuideApiMixin
from api_tasks import TasksApiMixin
from api_office import OfficeApiMixin
from api_office_objects import OfficeObjectsApiMixin
from api_ops import OpsApiMixin
from api_even import EvenApiMixin
from api_computer import ComputerApiMixin
from api_grok import GrokLinkApiMixin
from api_deliverables import DeliverablesApiMixin
from api_mentions import MentionsApiMixin
import tmux_sessions
import wake_watch
import usage_probe
import frame_link as frame_link_mod
from bridge_telegram import TelegramBridge, TelegramBridgeConfig
from bridge_line import LineBridge, LineBridgeConfig

IS_WIN = platform.system() == "Windows"

if not IS_WIN:
    import fcntl
    import pty
    import select
    import struct
    import termios

CLAUDE_TMP = Path.home() / ".claude" / "tmp"
CLAUDE_TMP.mkdir(parents=True, exist_ok=True)

SF_STATE_DIR = Path.home() / ".local" / "state" / "shellframe"
DELAYS_FILE = SF_STATE_DIR / "tg_delays.json"

# recognise but don't meter.
OTHER_AI_CLI_TOOLS = {"aider", "cursor", "copilot", "goose", "gemini"}
AI_CLI_TOOLS = set(usage_probe.provider_binaries()) | OTHER_AI_CLI_TOOLS
STARTUP_TRUST_AI_TOOLS = {"claude", "codex", "sf-codex"}
# 語意/意圖（辨識誤差、口語贅字）再行動，不要逐字照辦。
MIC_STT_TAG = "🎙[語音輸入（STT 逐字稿）｜可能有辨識誤差，請先解析語意與意圖再執行]"
TRUSTED_STARTUP_CWDS = {str(Path.home()), str(Path.home().resolve())}

CODEX_AUTONOMOUS_FLAGS = "--dangerously-bypass-approvals-and-sandbox --search --no-alt-screen"
CODEX_LAUNCHER = "codex" if IS_WIN else "sf-codex"
SHELLFRAME_CODEX_CMD = f"{CODEX_LAUNCHER} {CODEX_AUTONOMOUS_FLAGS}"

APP_DISPLAY_NAME = "ShellBot"
CONFIG_DIR = sf_config.config_dir()
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_FILE = CONFIG_DIR / "config.json"


def _tighten_config_backups(folder):
    """config.json.bak-* backups written by older versions are 0644 and hold the same tokens:
    tighten them once at startup. Never raises (tighten() skips a missing file and is a no-op
    on Windows)."""
    for p in glob.glob(os.path.join(str(folder), "config.json.bak-*")):
        sf_config.tighten(p)


sf_config.tighten(CONFIG_FILE)             # holds tokens and peer secrets: an older 0644 file becomes 0600 (a missing one is skipped)
_tighten_config_backups(CONFIG_DIR)
ACCOUNT_MANAGER = account_manager.AccountManager(
    root=CONFIG_DIR / "account-profiles"
)

DEFAULT_AGENT_ROSTER = {
    "時程信件": {
        "label": "時程信件-CLD",
        "cmd": "claude --permission-mode bypassPermissions --dangerously-skip-permissions",
        "agent_code": "CLD",
        "responsibility": "信件、行程、Scrum 排卡、FEMAS 假單/居家辦公、會議追蹤、回信追蹤",
        "handoff": True,
    },
    "Coding": {
        "label": "Coding-CDX",
        "cmd": SHELLFRAME_CODEX_CMD,
        "agent_code": "CDX",
        "responsibility": "程式、repo、測試、部署、ShellFrame、Jenkins、webhook/API 修正",
        "handoff": True,
    },
    "研究": {
        "label": "研究-CLD",
        "cmd": "claude --permission-mode bypassPermissions --dangerously-skip-permissions",
        "agent_code": "CLD",
        "responsibility": "資料調研、文件整理、長文本分析、RFP/Notion/Plaud 初步彙整",
        "handoff": True,
    },
    "知庫": {
        "label": "知庫-CLD",
        "cmd": "claude --permission-mode bypassPermissions --dangerously-skip-permissions",
        "agent_code": "CLD",
        "responsibility": "Obsidian/Notion 知識庫整理、memory/skill 沉澱建議",
        "handoff": True,
    },
    "規格站": {
        "label": "規格站-CDX",
        "cmd": SHELLFRAME_CODEX_CMD,
        "agent_code": "CDX",
        "responsibility": "Garden CMS 規格站維護：specData.ts 資料補充、Vue UI 改造、build/deploy 到 ToolHub",
        "handoff": True,
    },
}

AGENT_ROLE_ALIASES = {
    "schedule": "時程信件",
    "calendar": "時程信件",
    "email": "時程信件",
    "mail": "時程信件",
    "scrum": "時程信件",
    "femas": "時程信件",
    "假單": "時程信件",
    "居家": "時程信件",
    "信件": "時程信件",
    "時程": "時程信件",
    "coding": "Coding",
    "code": "Coding",
    "repo": "Coding",
    "shellframe": "Coding",
    "sf": "Coding",
    "jenkins": "Coding",
    "webhook": "Coding",
    "research": "研究",
    "rfp": "研究",
    "plaud": "研究",
    "notion": "研究",
    "調研": "研究",
    "研究": "研究",
    "knowledge": "知庫",
    "obsidian": "知庫",
    "知庫": "知庫",
    "spec": "規格站",
    "spec-site": "規格站",
    "garden": "規格站",
    "garden-cms": "規格站",
    "規格站": "規格站",
}

DEFAULT_CONFIG = {
    "accounts": account_manager._empty_accounts(),
    "user_prompt_paths": ["~/.claude/CLAUDE.md"],
    "plugins": {
        "installed": [],
        "enabled": []
    },
    "presets": [
        {"name": "PowerShell", "cmd": "powershell", "icon": "\u25b6"} if IS_WIN else
        {"name": "Bash", "cmd": "bash", "icon": "\u25b6"},
        {"name": "Claude", "cmd": "claude --permission-mode bypassPermissions --dangerously-skip-permissions", "icon": "\U0001F680"},   # 🚀
        {"name": "Codex",  "cmd": SHELLFRAME_CODEX_CMD,  "icon": "\U0001F916"},   # 🤖
        {"name": "Antigravity", "cmd": "agy", "icon": "\U0001FA90"},              # 🪐
    ],
    "settings": {
        "fontSize": 14,
        "language": sf_lang.default_ui_lang(),
        "experimental_loops": False,
        "experimental_office": True,
        "office_weather": True,
        "office_mini": True,
        "experimental_ops": False,
        # tokens: the panel under this switch in Settings → Advanced, or `sfctl even`.
        "experimental_even_agent": False,
        "experimental_computer_use": False,
        "view_switch_per_tab": False,
        "experimental_a2a": False,
        "experimental_groups": False,
        "experimental_bots": True,
        "bot_memory_autosave": True,
        "bot_memory_idle_min": 45,
        "bot_memory_compact": True,
        # rewrite them from the work it was given (`sfctl bots-self --job`). Off = it never touches its 執掌.
        "bot_role_review": True,
        "experimental_bot_clones": False,
        "experimental_team_skills": False,
        "ai_skill_autoinstall": True,
        "tg_reactions": False,
        "show_model_badge": True,
        "ui_style": "chat"
    },
    "guide": {"tour": "pending", "seen": ""},
    "idle_reaper": {
        "enabled": False,
        "review_sec": 300,
        "idle_sec": 1800,
        "summary_grace_sec": 120,
        "keep_labels": ["main", "Main"],
        "keep_sids": [],
        "keep_first_session": False,
        "keep_bridge_active": True,
        "close_ai_only": True,
        "summary_dir": str(CONFIG_DIR / "session_summaries"),
        "self_sediment": False,
        "reflection_file": ""
    },
    "even_agent": {"port": 18790, "model": "sonnet", "timeout_s": 90},
    "agent_roster": {},
    # drive tabs. Loopback host + token + IP whitelist enforced. Swagger at /docs.
    "api_server": {
        "enabled": False,
        "host": "127.0.0.1",
        "port": 8765,
        "token": "",
        "allowed_ips": ["127.0.0.1", "::1"]
    }
}


def _ensure_idle_reaper_defaults(cfg: dict) -> bool:
    """Keep idle-reaper config self-documenting in config.json."""
    defaults = DEFAULT_CONFIG.get("idle_reaper", {})
    raw = cfg.get("idle_reaper")
    if not isinstance(raw, dict):
        raw = {}
    changed = False
    for key, value in defaults.items():
        if key not in raw:
            raw[key] = value
            changed = True
    if cfg.get("idle_reaper") is not raw:
        cfg["idle_reaper"] = raw
        changed = True
    return changed


def _ensure_api_server_defaults(cfg: dict) -> bool:
    """Surface the (default-off) local HTTP API block in config.json so users
    can discover and flip it on. Never overrides an existing value."""
    defaults = DEFAULT_CONFIG.get("api_server", {})
    raw = cfg.get("api_server")
    if not isinstance(raw, dict):
        raw = {}
    changed = False
    for key, value in defaults.items():
        if key not in raw:
            raw[key] = value
            changed = True
    if cfg.get("api_server") is not raw:
        cfg["api_server"] = raw
        changed = True
    return changed


def _ensure_frame_link_defaults(cfg: dict) -> bool:
    """Surface the (default-off) Frame Link block in config.json. frame_id is
    generated once and never rotated — peers key their secrets to it."""
    raw = cfg.get("frame_link")
    if not isinstance(raw, dict):
        raw = {}
    changed = False
    defaults = {
        "enabled": False,
        "listen_host": "0.0.0.0",
        "listen_port": 8767,
        "frame_name": "",
        "peers": {},
        "relay": {"url": "", "token": ""},
        "public_host": "",
    }
    for key, value in defaults.items():
        if key not in raw:
            raw[key] = value
            changed = True
    if not raw.get("frame_id"):
        raw["frame_id"] = uuid.uuid4().hex
        changed = True
    if cfg.get("frame_link") is not raw:
        cfg["frame_link"] = raw
        changed = True
    return changed


def _ensure_agent_roster_defaults(cfg: dict) -> bool:
    """An install that has the roles DEFAULT_AGENT_ROSTER once shipped gets the fields those
    roles gained since. A role that is gone stays gone (it used to come back on every
    load), and a new install gets none of them (plan A: its roles are the bots it keeps)."""
    raw = cfg.get("agent_roster")
    if not isinstance(raw, dict):
        raw = {}
    changed = False
    for role, defaults in DEFAULT_AGENT_ROSTER.items():
        existing = raw.get(role)
        if not isinstance(existing, dict):
            continue
        for key, value in defaults.items():
            if key not in existing:
                existing[key] = value
                changed = True
    if cfg.get("agent_roster") is not raw:
        cfg["agent_roster"] = raw
        changed = True
    return changed


def _ensure_user_prompt_paths_default(cfg: dict) -> bool:
    raw = cfg.get("user_prompt_paths")
    if isinstance(raw, list):
        return False
    cfg["user_prompt_paths"] = list(DEFAULT_CONFIG["user_prompt_paths"])
    return True


def _plugins_config(cfg: dict) -> dict:
    raw = cfg.get("plugins")
    return raw if isinstance(raw, dict) else {}


def _installed_plugin_dirs() -> list[str]:
    root = APP_DIR / "shellframe_plugins"
    if not root.exists():
        return []
    names = []
    for sub in sorted(root.iterdir()):
        if sub.is_dir() and (sub / "manifest.json").exists():
            names.append(sub.name)
    return names


def _legacy_enabled_plugins_for_migration() -> list[str]:
    return _installed_plugin_dirs()


def _ensure_plugins_defaults(cfg: dict) -> bool:
    raw = cfg.get("plugins")
    if not isinstance(raw, dict):
        migrated = _legacy_enabled_plugins_for_migration()
        cfg["plugins"] = {
            "installed": migrated,
            "enabled": migrated,
        }
        return True
    changed = False
    for key in ("installed", "enabled"):
        if not isinstance(raw.get(key), list):
            raw[key] = []
            changed = True
    if cfg.get("plugins") is not raw:
        cfg["plugins"] = raw
        changed = True
    return changed


_DEFAULT_AI_PRESETS = [
    {"name": "Claude", "cmd": "claude --permission-mode bypassPermissions --dangerously-skip-permissions", "icon": "\U0001F680"},
    {"name": "Codex",  "cmd": SHELLFRAME_CODEX_CMD,  "icon": "\U0001F916"},
    {"name": "Antigravity", "cmd": "agy", "icon": "\U0001FA90"},   # 🪐
    {"name": "Pi", "cmd": "pi", "icon": "\U0001D70B"},
    {"name": "OpenCode", "cmd": "opencode", "icon": "\U0001F9E9"},  # 🧩
    {"name": "Grok Build", "cmd": "grok --permission-mode bypassPermissions", "icon": "\U0001D54F"},
    {"name": "Cursor Agent", "cmd": "cursor-agent --model composer-2.5 --trust --force", "icon": "\U0001F5B1"},
]

_AUTONOMOUS_PRESET_CMDS = {
    "claude": "claude --permission-mode bypassPermissions --dangerously-skip-permissions",
    "codex": SHELLFRAME_CODEX_CMD,
}


def _autonomous_cmd(cmd: str) -> str:
    """Upgrade old bare AI commands to ShellFrame's low-friction launchers."""
    stripped = (cmd or "").strip()
    return _AUTONOMOUS_PRESET_CMDS.get(stripped, cmd)


def _replace_first_command(cmd: str, replacement: str) -> str:
    leading_len = len(cmd) - len(cmd.lstrip())
    leading = cmd[:leading_len]
    rest = cmd[leading_len:]
    if not rest:
        return replacement
    if rest[0] in {'"', "'"}:
        quote = rest[0]
        end = rest.find(quote, 1)
        if end != -1:
            return leading + replacement + rest[end + 1:]
    parts = rest.split(None, 1)
    suffix = f" {parts[1]}" if len(parts) > 1 else ""
    return leading + replacement + suffix


def _session_provider(cmd: str) -> str:
    """'claude' | 'codex' | whatever usage_probe knows | 'other'.

    Derived from the launch command every time rather than stored, so a tab
    that gets relaunched under a different CLI cannot keep a stale label.
    """
    try:
        return agent_status.worker_kind(cmd or "")
    except Exception:
        return "other"


def _worker_is_claude(cmd: str) -> bool:
    """這個分頁跑的是 claude 嗎。用 worker_kind 而不是自己比字串——它認得
    wrapper（sf-claude-home 之類），跟狀態、模型、帳號判斷同一支分類器。"""
    return _session_provider(cmd) == "claude"


def _worker_is_codex(cmd: str) -> bool:
    """這個分頁跑的是 codex 嗎（看第一個 token，含 .cmd/.exe 包裝）。"""
    try:
        tokens = shlex.split(cmd or "")
    except ValueError:
        return False
    if not tokens:
        return False
    exe = tokens[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    exe = exe[:-4] if exe.endswith((".cmd", ".bat", ".exe")) else exe
    return exe in ("codex", "sf-codex")


def _canonical_cmd(cmd: str) -> str:
    cmd = _normalize_dashes(cmd or "")
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        tokens = []
    if tokens:
        first = tokens[0]
        first_name = first.replace("\\", "/").rsplit("/", 1)[-1].lower()
        if first_name in {"sf-codex", "sf-codex.cmd", "sf-codex.bat", "sf-codex.exe"}:
            cmd = _replace_first_command(cmd, CODEX_LAUNCHER)
    codex_names = {
        "codex", "codex.cmd", "codex.bat", "codex.exe",
        "sf-codex", "sf-codex.cmd", "sf-codex.bat", "sf-codex.exe",
    }
    if tokens and first_name in codex_names and "--dangerously-bypass-approvals-and-sandbox" in cmd:
        cmd = re.sub(r"\s+-a\s+never(?=\s|$)", "", cmd)
        cmd = re.sub(r"\s+--ask-for-approval(?:=|\s+)never(?=\s|$)", "", cmd)
        return cmd
    return _autonomous_cmd(cmd)

_DASH_RE = re.compile(r'(^|\s)[—–](?=\S)')


def _normalize_dashes(cmd: str) -> str:
    """Smart-substitution autocorrect: macOS turns ``--`` into ``—`` (em-dash)
    or ``–`` (en-dash) in some editable text contexts. CLI flag parsers don't
    understand em/en-dash, so a token starting with one is virtually always a
    typo for ``--``. Normalize at command boundaries.
    """
    if not cmd:
        return cmd
    return _DASH_RE.sub(lambda m: m.group(1) + '--', cmd)


_CONFIG_LOCK = sf_config.CONFIG_LOCK


def update_config(mutator):
    """Atomic config read-modify-write: mutator(cfg) mutates the dict in
    place (or returns a replacement). Returns the saved dict."""
    with _CONFIG_LOCK:
        cfg = load_config()
        out = mutator(cfg)
        if isinstance(out, dict):
            cfg = out
        save_config(cfg)
        return cfg


_SID_DIGITS_RE = re.compile(r'^s(\d+)$')


def _highest_saved_sid(cfg: dict) -> int:
    """The largest tab id still named anywhere in a saved config (bots_sessions,
    session_labels, accounts.sessions, session_order) and the high-water mark
    (``sid_high_water``, raised when a tab is removed: the tables above forget it).
    Ids are not reused after a restart: a new tab must not take the id of a closed
    one, or it inherits that tab's bot binding. Keys that are not "s" + digits are
    ignored."""
    best = _digits_of(cfg.get("sid_high_water"))
    tables = [cfg.get("bots_sessions") or {}, cfg.get("session_labels") or {},
              (cfg.get("accounts") or {}).get("sessions") or {}, cfg.get("session_order") or []]
    for table in tables:
        if isinstance(table, dict):
            keys = table.keys()
        elif isinstance(table, (list, tuple)):
            keys = table
        else:
            continue
        for key in keys:
            m = _SID_DIGITS_RE.match(str(key))
            if m:
                best = max(best, int(m.group(1)))
    return best


def _digits_of(value) -> int:
    """A saved id counter as an int (0 for anything else)."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _raise_sid_floor(cfg: dict, sid: str):
    """Remember that tab id ``sid`` has been used: removing a tab takes its id out of every table
    `_highest_saved_sid` reads, and the next run must still count past it."""
    m = _SID_DIGITS_RE.match(str(sid))
    if m:
        cfg["sid_high_water"] = max(_digits_of(cfg.get("sid_high_water")), int(m.group(1)))


def _drop_tab_binding(cfg: dict, sid: str):
    """Remove one tab's bot binding from ``cfg``; return the old row or None. A
    config without ``bots_sessions`` is fine."""
    table = cfg.get("bots_sessions") or {}
    return table.pop(sid, None)


# presets、帳號、bot token、配對對象就全被洗掉。
_LAST_GOOD_CONFIG_TEXT = None


def _read_config_json():
    """Parse config.json; on failure retry briefly, then fall back to the last good copy.

    Returns None only when the file cannot be parsed and nothing good was ever read.
    """
    global _LAST_GOOD_CONFIG_TEXT
    for attempt in range(3):
        try:
            text = CONFIG_FILE.read_text(encoding='utf-8')
            cfg = json.loads(text)
            _LAST_GOOD_CONFIG_TEXT = text
            _cfg_read.fallback = False
            return cfg
        except Exception:
            if attempt < 2:
                time.sleep(0.05)
    _cfg_read.fallback = True
    if _LAST_GOOD_CONFIG_TEXT is not None:
        _dlog("config", "config.json unreadable; using the last good copy instead of defaults")
        return json.loads(_LAST_GOOD_CONFIG_TEXT)
    return None


# the entry is what was read from disk, never a caller's dict.
_CFG_SETTLE_NS = 2 * 10 ** 9
_CFG_CACHE = None
_CFG_CACHE_LOCK = threading.Lock()     # never held while anything else runs
_cfg_read = threading.local()


def _cfg_key():
    try:
        st = CONFIG_FILE.stat()
    except OSError:
        return None
    return (str(CONFIG_FILE), st.st_mtime_ns, st.st_size, st.st_ino), st.st_mtime_ns


def _cfg_forget():
    """config.json was written (or may have been): the next load_config() reads it."""
    global _CFG_CACHE
    with _CFG_CACHE_LOCK:
        _CFG_CACHE = None


def _cfg_cached():
    """A deep copy of the cached config when config.json is still the file it was cached from, else None."""
    probe = _cfg_key()
    if probe:
        with _CFG_CACHE_LOCK:
            hit = _CFG_CACHE
        if hit is not None and hit[0] == probe[0]:
            cfg = copy.deepcopy(hit[1])
            sf_lang.set_ui_language((cfg.get("settings") or {}).get("language", ""))
            return cfg
    return None


def load_config_readonly():
    """`load_config` for a background reader (a poller, a listener): the same migrated, defaulted config, but it only
    reads. A pending migration is applied in the copy it returns and is NOT saved, so a poller can never write
    config.json from a read it made a moment ago over what another writer saved since. Nothing is stored in
    `_CFG_CACHE` either: `load_config` caches only a config with no migration pending, and an entry made here would
    make its next call a cache hit that never persists the migration. A cache entry made by `load_config` is used."""
    cfg = _cfg_cached()
    if cfg is not None:
        return cfg
    _cfg_read.fallback = False
    cfg = _load_config_pass(lambda _cfg: None)
    sf_lang.set_ui_language((cfg.get("settings") or {}).get("language", ""))
    return cfg


def load_config():
    """The config, with every migration and default applied. An ordinary read takes no lock and
    writes nothing. When a migration changes something, it is saved under _CONFIG_LOCK from a fresh
    read: saving the copy read without the lock could write back a stale one over what another
    thread saved in between (measured: a bot saved through update_config was dropped by a reader
    thread whose preset migration had read the file just before)."""
    global _CFG_CACHE
    cfg = _cfg_cached()
    if cfg is not None:
        return cfg
    probe = _cfg_key()
    _cfg_read.fallback = False
    pending = []
    cfg = _load_config_pass(pending.append)
    sf_lang.set_ui_language((cfg.get("settings") or {}).get("language", ""))
    if not pending:
        if probe and not _cfg_read.fallback and time.time_ns() - probe[1] > _CFG_SETTLE_NS:
            with _CFG_CACHE_LOCK:
                _CFG_CACHE = (probe[0], copy.deepcopy(cfg))
        return cfg
    with _CONFIG_LOCK:
        return _load_config_pass(save_config)


def _load_config_pass(save):
    if CONFIG_FILE.exists():
        cfg = _read_config_json()
        if cfg is None:
            return copy.deepcopy(DEFAULT_CONFIG)
        offered = set(cfg.get("_default_ai_presets_offered") or [])
        if not offered and cfg.get("_default_ai_presets_migrated"):
            offered = {"Claude", "Codex"}
        if len(offered) < len(_DEFAULT_AI_PRESETS):
            existing = cfg.get("presets", []) or []
            existing_cmds = {(p.get("cmd") or "").strip() for p in existing}
            existing_names = {(p.get("name") or "").strip() for p in existing}
            for preset in _DEFAULT_AI_PRESETS:
                if preset["name"] in offered:
                    continue
                if (preset["cmd"] not in existing_cmds
                        and preset["name"] not in existing_names):
                    cfg.setdefault("presets", []).append(dict(preset))
                    existing_names.add(preset["name"])
                    existing_cmds.add(preset["cmd"])
                offered.add(preset["name"])
            cfg["_default_ai_presets_offered"] = sorted(offered)
            cfg["_default_ai_presets_migrated"] = True
            try:
                save(cfg)
            except Exception:
                _swallow("load_config:428")
        if not cfg.get("_dash_normalized_v1"):
            changed = False
            for p in cfg.get("presets", []):
                normalized = _normalize_dashes(p.get("cmd") or "")
                if normalized != p.get("cmd"):
                    p["cmd"] = normalized
                    changed = True
            cfg["_dash_normalized_v1"] = True
            if changed:
                try:
                    save(cfg)
                except Exception:
                    _swallow("load_config:443")
        if not cfg.get("_autonomous_ai_presets_v1"):
            changed = False
            for p in cfg.get("presets", []) or []:
                upgraded = _canonical_cmd(p.get("cmd") or "")
                if upgraded != p.get("cmd"):
                    p["cmd"] = upgraded
                    changed = True
            for entry in (cfg.get("session_manifest") or []):
                upgraded = _canonical_cmd(entry.get("cmd") or "")
                if upgraded != entry.get("cmd"):
                    entry["cmd"] = upgraded
                    changed = True
            cfg["_autonomous_ai_presets_v1"] = True
            if changed:
                try:
                    save(cfg)
                except Exception:
                    _swallow("load_config:465")
        if not cfg.get("_roster_unpinned_v1"):
            changed = False
            raw = cfg.get("agent_roster")
            for entry in (raw if isinstance(raw, dict) else {}).values():
                if isinstance(entry, dict):
                    cmd = entry.get("cmd") or ""
                    stripped = launch_cmd.without_session(cmd)
                    if stripped != cmd:
                        entry["cmd"] = stripped
                        changed = True
            cfg["_roster_unpinned_v1"] = True
            if changed:
                try:
                    save(cfg)
                except Exception:
                    _swallow("load_config:467")
        changed = False
        for p in cfg.get("presets", []) or []:
            upgraded = _canonical_cmd(p.get("cmd") or "")
            if upgraded != p.get("cmd"):
                p["cmd"] = upgraded
                changed = True
        for entry in (cfg.get("session_manifest") or []):
            upgraded = _canonical_cmd(entry.get("cmd") or "")
            if upgraded != entry.get("cmd"):
                entry["cmd"] = upgraded
                changed = True
        if changed:
            try:
                save(cfg)
            except Exception:
                _swallow("load_config:483")
        cfg_defaults_changed = False
        if _ensure_idle_reaper_defaults(cfg):
            cfg_defaults_changed = True
        if _ensure_agent_roster_defaults(cfg):
            cfg_defaults_changed = True
        if _ensure_user_prompt_paths_default(cfg):
            cfg_defaults_changed = True
        if _ensure_plugins_defaults(cfg):
            cfg_defaults_changed = True
        if _ensure_api_server_defaults(cfg):
            cfg_defaults_changed = True
        if _ensure_frame_link_defaults(cfg):
            cfg_defaults_changed = True
        if ensure_ui_style(cfg):
            cfg_defaults_changed = True
        if bots.keep_old_install_bots_setting(cfg):
            cfg_defaults_changed = True
        if bots.keep_old_install_office_setting(cfg):
            cfg_defaults_changed = True
        if guide.keep_old_install(cfg):
            cfg_defaults_changed = True
        if cfg_defaults_changed:
            try:
                save(cfg)
            except Exception:
                _swallow("load_config:499")
        return cfg
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    names = {p["name"] for p in DEFAULT_CONFIG["presets"]}
    cfg["presets"] = [dict(p) for p in DEFAULT_CONFIG["presets"]] + [
        dict(p) for p in _DEFAULT_AI_PRESETS if p["name"] not in names]
    cfg["_default_ai_presets_offered"] = sorted(p["name"] for p in _DEFAULT_AI_PRESETS)
    _ensure_idle_reaper_defaults(cfg)
    _ensure_agent_roster_defaults(cfg)
    _ensure_user_prompt_paths_default(cfg)
    _ensure_plugins_defaults(cfg)
    _ensure_frame_link_defaults(cfg)
    return cfg


def save_config(cfg):
    with _CONFIG_LOCK:
        return _save_config_locked(cfg)


SHRINK_BAK_GLOB = "config.json.bak-shrink-*"
SHRINK_BAK_KEEP = 5


def _shrink_backup(new_cfg):
    """Keep the old config.json when this save would empty the bot roster or the paired machines.
    A save never refuses: a user may delete their last bot. The copy is only a safety net, so a
    failure here is swallowed by the caller."""
    old_text = CONFIG_FILE.read_text(encoding="utf-8")
    old_cfg = json.loads(old_text)
    if not isinstance(old_cfg, dict):
        return
    old_r = len(old_cfg.get("agent_roster") or {})
    new_r = len(new_cfg.get("agent_roster") or {})
    old_p = len((old_cfg.get("frame_link") or {}).get("peers") or {})
    new_p = len((new_cfg.get("frame_link") or {}).get("peers") or {})
    if not ((old_r > 0 and new_r == 0) or (old_p > 0 and new_p == 0)):
        return
    name = CONFIG_FILE.name + ".bak-shrink-" + time.strftime("%Y%m%d-%H%M%S")
    sf_config.write_private_atomic(CONFIG_FILE.with_name(name), old_text)
    _dlog("config", f"save empties the roster ({old_r}->{new_r}) or the peers ({old_p}->{new_p}): "
                    f"kept the old file as {name}")
    keep = sorted(p.name for p in CONFIG_FILE.parent.glob(SHRINK_BAK_GLOB))
    for stale in keep[:-SHRINK_BAK_KEEP]:
        (CONFIG_FILE.parent / stale).unlink()


def _save_config_locked(cfg):
    if not sf_config.may_write_config(CONFIG_FILE):
        _dlog("config", "refused to write config.json: not the app process and no SHELLFRAME_CONFIG_DIR")
        raise PermissionError("config.json is written only by the ShellBot app; "
                             "set SHELLFRAME_CONFIG_DIR to write it from a script")
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        _shrink_backup(cfg)
    except Exception:
        _swallow("save_config shrink backup")
    data = json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"
    try:
        sf_config.write_private_atomic(CONFIG_FILE, data)
    finally:
        _cfg_forget()
    try:
        sf_config_history.record(data)
    except Exception:
        _swallow("config history")


TMUX_PREFIX = "sf_"

_SLUG_STRIP_RE = re.compile(r'[^\w\s-]')
_SLUG_COLLAPSE_RE = re.compile(r'[\s_]+')


def _slugify(text: str, max_len: int = 22) -> str:
    """Convert arbitrary text to a tmux-safe slug (lowercase, hyphens, ≤ max_len chars)."""
    text = unicodedata.normalize('NFKD', text)
    text = text.encode('ascii', errors='ignore').decode()
    text = _SLUG_STRIP_RE.sub('', text).lower()
    text = _SLUG_COLLAPSE_RE.sub('-', text).strip('-')
    if len(text) > max_len:
        cut = text[:max_len + 1].rfind('-')
        text = text[:cut] if cut >= max_len // 2 else text[:max_len]
    return text.rstrip('-') or 'sf'


def _unique_tmux_name(base: str) -> str:
    """Return base if no tmux session exists with that name, else base-2, base-3, ..."""
    name = base
    i = 2
    while _tmux_session_exists(name):
        suffix = f"-{i}"
        name = base[:22 - len(suffix)] + suffix
        i += 1
    return name


SLUG_TIMEOUT_S = 30


def _haiku_slug(prompt: str) -> str:
    """Call claude --model haiku to produce a 3-5 word slug for the prompt.
    Returns empty string on any failure so callers fall back to sf_sNN; a failure
    leaves a [slug] line in the debug log (never the prompt)."""
    try:
        claude_bin = shutil.which("claude")
        if not claude_bin:
            return ""
        meta_prompt = (
            f'Reply with ONLY a 3-5 word lowercase hyphenated slug (no punctuation, '
            f'no quotes) summarising this task: "{prompt[:200]}"'
        )
        r = subprocess.run(
            [claude_bin, "--model", "claude-haiku-4-5", "--print", meta_prompt],
            capture_output=True, text=True, timeout=SLUG_TIMEOUT_S,
        )
        if r.returncode != 0:
            _dlog("slug", f"no name: exit {r.returncode}")
            return ""
        raw = r.stdout.strip().splitlines()
        candidate = next((l.strip() for l in reversed(raw) if l.strip()), "")
        slug = _slugify(candidate)
        if len(slug) < 3:
            _dlog("slug", f"no name: exit {r.returncode}, {len(candidate)} chars back")
            return ""
        return slug
    except Exception as e:
        _dlog("slug", f"no name: {type(e).__name__}")
        return ""


def _session_cwd() -> str:
    """Working directory we hand to spawned PTY sessions (claude / codex /
    bash / etc.). We *don't* want them inheriting shellframe's install
    dir as their cwd — that's the host chrome, not where the user
    actually wants to work. Defaults to $HOME so AI CLIs and shells start
    in a neutral place; the init prompt still tells the AI that
    shellframe source lives at ~/.local/apps/shellframe/ if it's asked
    to self-modify."""
    try:
        return os.path.expanduser("~") or "/"
    except Exception:
        return "/"


def _maybe_claude_session_id(cmd: str):
    """For a `claude` launch command, inject `--session-id <uuid>` so the tab
    can be deterministically mapped to its transcript file
    (~/.claude/projects/<slug>/<uuid>.jsonl). Skips codex/pi/other commands and
    any command that already resumes a session. Returns (new_cmd, session_id)
    or (cmd, None) when not applicable."""
    try:
        if not launch_cmd.launches_claude(cmd):
            return cmd, None
        prefix, rest = launch_cmd.split_prefix(cmd)
        if launch_cmd.runs_in_shell(rest):
            new_id = str(uuid.uuid4())
            wrapped = launch_cmd.wrapped_session_id(rest, new_id)
            return (f"{prefix} {wrapped}".strip(), new_id) if wrapped else (cmd, None)
        low = f" {cmd.lower()} "
        if ("--session-id" in low or "--resume" in low or "--continue" in low
                or " -r " in low or " -c " in low):
            return cmd, None
        new_id = str(uuid.uuid4())
        return f"{cmd} --session-id {new_id}", new_id
    except Exception:
        return cmd, None


def _tmux_get_env(tmux_name: str, key: str):
    """Read a tmux session environment variable (returns '' if unset/error)."""
    try:
        tmux = shutil.which("tmux")
        r = subprocess.run([tmux, "show-environment", "-t", tmux_sessions.session_target(tmux_name), key],
                           capture_output=True, text=True, timeout=3)
        if r.returncode == 0 and "=" in r.stdout:
            return r.stdout.strip().split("=", 1)[1]
    except Exception:
        _swallow("_tmux_get_env:615")
    return ""


def _tmux_quiet(*args, env=None) -> None:
    """Best-effort tmux call (tab metadata, resize). A tmux server paged out
    under memory pressure can take seconds to answer; a timeout here must not
    abort attaching the tab."""
    try:
        subprocess.run(["tmux", *args], capture_output=True, timeout=3, env=env)
    except (subprocess.TimeoutExpired, OSError) as e:
        _dlog("tmux", f"{args[0]} {args[2] if len(args) > 2 else ''} skipped: {e!r}")


def _claude_config_roots() -> list:
    """ShellFrame 可能把 claude 開進去的每一個設定家目錄：預設的 ~/.claude，
    加上 account-profiles/claude/ 底下每個帳號 profile。"""
    roots = [os.path.expanduser("~/.claude")]
    try:
        base = CONFIG_DIR / "account-profiles" / "claude"
        roots += sorted(str(p) for p in base.iterdir() if p.is_dir())
    except OSError:
        pass
    return roots


def _same_dir(a: str, b: str) -> bool:
    return bool(a) and bool(b) and (os.path.realpath(os.path.expanduser(a))
                                    == os.path.realpath(os.path.expanduser(b)))


def _claude_dir_for_live_pids(pids, csid: str = "", roots=None) -> str:
    """跑著的 claude 行程**真正**用的設定家目錄。

    Claude Code 會替每個執行中的行程寫 `<設定家目錄>/sessions/<pid>.json`，
    那個檔案落在哪個目錄，那就是它吃的 CLAUDE_CONFIG_DIR，不管這個值是從哪裡
    繼承來的。`account_refs` 跟 tmux 的 session env 都可能沒有它：舊的 tmux
    server 全域環境曾經帶過 CLAUDE_CONFIG_DIR，後來拿掉了，在那之前開的分頁
    就是「隱性」跑在帳號 profile 裡（實例：9 個分頁 relaunch 後直接消失）。
    同一個 pid 對到好幾個目錄時，以 sessionId 相符的為準。"""
    fallback = ""
    for pid in pids or []:
        for root in (roots if roots is not None else _claude_config_roots()):
            path = os.path.join(root, "sessions", f"{pid}.json")
            if not os.path.isfile(path):
                continue
            if not csid:
                return root
            try:
                with open(path, encoding="utf-8") as f:
                    live_sid = (json.load(f) or {}).get("sessionId")
            except (OSError, ValueError):
                live_sid = None
            if live_sid == csid:
                return root
            fallback = fallback or root
    return fallback


_RESUME_UUID_RE = re.compile(
    r"--(?:resume|session-id)[= ]([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")


def _claude_session_hint(pids, cmd: str, roots=None) -> str:
    """記憶體裡沒有 session uuid 時，這個分頁最可信的 uuid。

    ShellFrame 重開之後、分頁還沒送出任何 hook 事件之前，`session_id` 是空的
    （閒置分頁可以一直空著）。先看跑著的行程自己寫的 sessions/<pid>.json，再退回
    啟動指令裡的 `--resume／--session-id <uuid>`。"""
    for pid in pids or []:
        for root in (roots if roots is not None else _claude_config_roots()):
            path = os.path.join(root, "sessions", f"{pid}.json")
            if not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    live_sid = (json.load(f) or {}).get("sessionId") or ""
            except (OSError, ValueError):
                live_sid = ""
            if live_sid:
                return live_sid
    m = _RESUME_UUID_RE.search(cmd or "")
    return m.group(1) if m else ""


def _claude_newest_transcript(csid: str, roots=None) -> str:
    """所有設定家目錄裡 `<csid>.jsonl` 最新的那一份（沒有就回空字串）。

    同一段對話可能有好幾份：切帳號時複製過、或預設目錄殘留一份很久以前的。
    正在寫的那份一定最新，也最大（實例：舊副本 599 行、真正的 2952 行，
    挑錯就是「重啟成功但對話退回 23 天前」，而且沒有任何錯誤訊息）。"""
    if not csid:
        return ""
    best, best_key = "", None
    for root in (roots if roots is not None else _claude_config_roots()):
        for path in glob.glob(os.path.join(root, "projects", "*", f"{csid}.jsonl")):
            try:
                st = os.stat(path)
            except OSError:
                continue
            key = (st.st_mtime, st.st_size)
            if best_key is None or key > best_key:
                best, best_key = path, key
    return best


def _claude_home_of_transcript(path: str) -> str:
    """`<家目錄>/projects/<slug>/<uuid>.jsonl` → `<家目錄>`。"""
    if not path:
        return ""
    return os.path.dirname(os.path.dirname(os.path.dirname(path)))


def _claude_ensure_transcript_in(csid: str, target_home: str, src: str = "",
                                 roots=None) -> str:
    """確保 `target_home` 底下有這段對話**最新**的 transcript，`--resume` 才接得
    回完整歷史。回傳 target 那份的路徑（做不到就回空字串）。

    target 沒有 → 複製進去。target 已經有、但比來源舊又比較短 → 先把它改名留底
    （`.sf-bak-<時間>`，不刪），再換成新的。舊版只在「沒有」時才複製，target
    若殘留一份舊副本就會悄悄接回舊對話。"""
    src = src if (src and os.path.isfile(src)) else _claude_newest_transcript(csid, roots)
    if not (src and target_home):
        return ""
    if _same_dir(_claude_home_of_transcript(src), target_home):
        return src
    dst_dir = os.path.join(target_home, "projects", os.path.basename(os.path.dirname(src)))
    dst = os.path.join(dst_dir, f"{csid}.jsonl")
    try:
        os.makedirs(dst_dir, exist_ok=True)
        if os.path.exists(dst):
            s_st, d_st = os.stat(src), os.stat(dst)
            if not (s_st.st_mtime > d_st.st_mtime and s_st.st_size > d_st.st_size):
                return dst
            os.replace(dst, f"{dst}.sf-bak-{int(time.time())}")
        shutil.copy2(src, dst)
        _dlog("account", f"transcript {csid[:8]} → {dst}")
        return dst
    except OSError as e:
        _dlog("account", f"transcript {csid[:8]} 複製失敗 {e}")
        return ""


def _session_env() -> dict:
    env = dict(os.environ)
    path_parts = [
        str(APP_DIR / "bin"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        str(Path.home() / ".local" / "bin"),
        str(Path.home() / ".bun" / "bin"),
    ]
    existing = env.get("PATH", "")
    if existing:
        path_parts.append(existing)
    seen = set()
    env["PATH"] = os.pathsep.join(
        p for p in os.pathsep.join(path_parts).split(os.pathsep)
        if p and not (p in seen or seen.add(p))
    )
    env.setdefault("COLORFGBG", "15;0")
    return env

os.environ["PATH"] = _session_env()["PATH"]


def _apply_macos_app_identity():
    if sys.platform != "darwin":
        return
    icon_candidates = [b / "Contents" / "Resources" / "shellframe.icns"
                       for b in [APP_DIR / app_bundle.TEMPLATE] + app_bundle.candidates()]
    icon_path = next((p for p in icon_candidates if p.exists()), None)
    try:
        from Foundation import NSBundle
        info = NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = APP_DISPLAY_NAME
        info["CFBundleDisplayName"] = APP_DISPLAY_NAME
        info["CFBundleIdentifier"] = "com.h2ocloud.shellframe"
        if icon_path is not None:
            info["CFBundleIconFile"] = str(icon_path)
    except Exception as e:
        _dlog("identity", f"set bundle info failed: {e}")
    try:
        from Foundation import NSProcessInfo
        NSProcessInfo.processInfo().setProcessName_(APP_DISPLAY_NAME)
    except Exception as e:
        _dlog("identity", f"set process name failed: {e}")
    try:
        from AppKit import (
            NSApplication,
            NSApplicationActivationPolicyRegular,
            NSImage,
        )
        app = NSApplication.sharedApplication()
        try:
            app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
        except Exception:
            _swallow("_apply_macos_app_identity:677")
        if icon_path is not None:
            img = NSImage.alloc().initWithContentsOfFile_(str(icon_path))
            if img is not None:
                app.setApplicationIconImage_(img)
    except Exception as e:
        _dlog("identity", f"set app icon failed: {e}")


def _refresh_macos_app_launcher(app_path: Path) -> tuple[bool, str]:
    """Keep copied .app bundles from regressing to a shell-script executable.

    The source template's shell launcher is convenient for development, but
    LaunchServices/TCC identify shell/Python-launched GUI work as Python. The
    installed app needs a real Mach-O executable that remains the visible app
    process and spawns the shell/Python payload as a child.
    """
    try:
        if platform.system() != "Darwin":
            return True, "not macOS"
        macos_dir = app_path / "Contents" / "MacOS"
        resources_dir = app_path / "Contents" / "Resources"
        launcher = macos_dir / "shellframe"
        payload = resources_dir / "shellframe.sh"
        resources_dir.mkdir(parents=True, exist_ok=True)
        if not payload.exists() and launcher.exists():
            shutil.copy2(launcher, payload)
        old_payload = macos_dir / "shellframe.sh"
        if old_payload.exists() and not payload.exists():
            shutil.move(str(old_payload), str(payload))
        c_file = APP_DIR / "scripts" / "macos_app_launcher.c"
        clang = shutil.which("clang")
        if not c_file.exists():
            return False, "scripts/macos_app_launcher.c missing"
        if not clang:
            return False, "clang not found"
        arch_flags = []
        machine = platform.machine()
        if machine in ("arm64", "x86_64"):
            arch_flags = ["-arch", machine]
        subprocess.run(
            [clang, *arch_flags, "-mmacosx-version-min=12.0", str(c_file), "-o", str(launcher)],
            check=True,
            capture_output=True,
            timeout=30,
        )
        launcher.chmod(0o755)
        try:
            payload.chmod(0o644)
        except Exception:
            _swallow("_refresh_macos_app_launcher:727")
        subprocess.run(["xattr", "-cr", str(app_path)], capture_output=True, timeout=10)
        subprocess.run(["codesign", "--force", "--sign", "-", str(app_path)], capture_output=True, timeout=30)
        return True, "native launcher refreshed"
    except subprocess.CalledProcessError as e:
        detail = (e.stderr or e.stdout or b"").decode("utf-8", errors="replace").strip()
        return False, detail or str(e)
    except Exception as e:
        return False, str(e)


def _cmd_uses_startup_trust_agent(cmd: str) -> bool:
    tokens = shlex.split(cmd) if cmd else []
    for token in tokens:
        if Path(token).stem in STARTUP_TRUST_AI_TOOLS:
            return True
    return False


def _should_auto_accept_startup_trust(cmd: str, cwd: str) -> bool:
    try:
        trusted = str(Path(cwd).resolve()) in TRUSTED_STARTUP_CWDS
    except Exception:
        trusted = cwd in TRUSTED_STARTUP_CWDS
    return trusted and _cmd_uses_startup_trust_agent(cmd)

from sf_log import TMP_DIR, DEBUG_LOG, _LOG_MAX_BYTES, _dlog, _swallow  # noqa: F401


def _claude_project_key(path: str) -> str:
    """Claude Code projects key normaliser. On Windows Claude stores the key
    with forward slashes ("C:/Users/x") while self.cwd has back slashes, so a
    naive lookup never matches and trust is copied nowhere (the 0.35.16 gap).
    Only swap the separator -- no resolve()/abspath(), which would rewrite a
    unix-style test path into an absolute Windows one."""
    raw = os.path.expanduser(path or "~")
    return raw.replace("\\", "/") if IS_WIN else raw


def _match_project_entry(projects: dict, cwd: str):
    """Find this cwd's entry in a projects dict, comparing normalised
    (separator + case). Returns (existing_key, entry) or (None, None)."""
    if not isinstance(projects, dict):
        return None, None
    want = os.path.normcase(_claude_project_key(cwd))
    for k, v in projects.items():
        try:
            if os.path.normcase(_claude_project_key(k)) == want:
                return k, v
        except Exception:
            continue
    return None, None


def _read_json_obj(path) -> dict:
    try:
        path = Path(path)
        if path.exists():
            v = json.loads(path.read_text(encoding="utf-8"))
            return v if isinstance(v, dict) else {}
    except Exception:
        pass
    return {}


def _atomic_write_json(target, blob: dict):
    """Atomic-replace write. Claude Code writes .claude.json too; a half file
    makes it reset its whole config, so never rewrite in place."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(target.parent),
                               prefix=".claude.json.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(blob, f)
        os.replace(tmp, target)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _cwd_trusted_in_any_config(cwd: str) -> bool:
    """Has the user explicitly trusted this cwd in ANY config -- the canonical
    ~/.claude.json or any account profile. Only an explicit True counts; this
    is "a decision the user made", not one made for them."""
    home = os.path.expanduser("~")
    paths = [Path(home) / ".claude.json"]
    try:
        paths += [Path(x) for x in glob.glob(os.path.join(
            home, ".config", "shellframe", "account-profiles",
            "*", "*", ".claude.json"))]
    except Exception:
        pass
    for pth in paths:
        _, entry = _match_project_entry(_read_json_obj(pth).get("projects") or {}, cwd)
        if (entry or {}).get("hasTrustDialogAccepted") is True:
            return True
    return False


_FIRST_RUN_MIRROR_KEYS = (
    "hasCompletedOnboarding",
    "hasCompletedProjectOnboarding",
    "lastOnboardingVersion",
    "fullscreenUpsellSeenCount",
    "hasSeenTasksHint",
    "hasUsedBackslashReturn",
    "effortCalloutV2Dismissed",
)


def _has_tmux() -> bool:
    """Check if tmux is available on PATH."""
    return _tmux_bin() is not None

def _tmux_bin() -> str | None:
    """Find tmux even when macOS launches the .app with a minimal PATH."""
    path = _session_env().get("PATH", "")
    return shutil.which("tmux", path=path)

def _tmux_session_exists(name: str) -> bool:
    """Check if a tmux session with the given name exists."""
    tmux = _tmux_bin()
    if not tmux:
        return False
    r = subprocess.run([tmux, "has-session", "-t", tmux_sessions.session_target(name)],
                       capture_output=True, timeout=3)
    return r.returncode == 0

def _list_tmux_sessions() -> list[dict]:
    """List all sf_* tmux sessions. Returns [{name, cmd, sid}]."""
    return tmux_sessions.list_sf_sessions(_tmux_bin(), TMUX_PREFIX)


def _fd_ceiling() -> int:
    try:
        n = os.sysconf("SC_OPEN_MAX")
    except (AttributeError, ValueError, OSError):
        n = 0
    return n if 0 < n <= 65536 else 65536     # unlimited or huge: this app never holds that many


_FD_CEILING = _fd_ceiling()


def close_inherited_fds():
    """In a pty.fork() child, just before execve: the tab's process keeps its terminal (0-2)
    and nothing else of ShellBot's. It used to inherit every descriptor without close-on-exec,
    and macOS has no pipe2: a pipe another thread is creating gets close-on-exec a moment after
    it exists. A `tmux attach` forked in that moment held subprocess's exec-error pipe, and that
    thread's Popen waited for the tab to close, past any timeout (measured 2026-11-14: the
    output loop stopped for 21 hours after a restart reattached 20 tabs)."""
    os.closerange(3, _FD_CEILING)


_W32_MODE = re.compile(rb"\x1b\[\?9001([hl])")
_W32_ESC = "\x1b[27;1;27;1;0;1_\x1b[27;1;27;0;0;1_"


def _w32_mode_after(tail: bytes, on: bool) -> bool:
    """Whether ConPTY wants win32-input-mode after output `tail`: its last `CSI ? 9001 h/l`, else as it was."""
    found = _W32_MODE.findall(tail or b"")
    return found[-1] == b"h" if found else on


def _w32_keys(data: str, on: bool) -> str:
    """`data` as written to a ConPTY tab: a keystroke that is only Esc (one press, or a few) as win32-input-mode
    records while ConPTY asked for that mode; anything else unchanged."""
    if on and data and set(data) == {"\x1b"}:
        return _W32_ESC * len(data)
    return data


class Session:
    """One PTY tab session."""

    def __init__(self, sid: str, cmd: str, cols: int, rows: int,
                 on_data=None, tmux_name: str = None, account_refs: dict | None = None,
                 account_refs_authoritative: bool = False, claude_home: str = ""):
        self.sid = sid
        # access token 寫死進環境變數，那個 token 幾小時就過期、行程又不會自己
        self._claude_home_override = claude_home or ""
        self.cmd = cmd
        self.cols = int(cols)
        self.rows = int(rows)
        self.account_refs = {
            provider: (account_refs or {}).get(provider)
            for provider in account_manager.PROVIDERS
        }
        self._account_refs_authoritative = bool(account_refs_authoritative)
        self.cmd, self.session_id = _maybe_claude_session_id(self.cmd)
        if self.session_id is None:
            self.cmd, self.session_id = agent_grok.pin_session_id(self.cmd)
        if self.session_id is None:
            self.cmd, self.session_id = agent_cursor.pin_session_id(self.cmd)
        # pi names its session file <ISO>_<id>.jsonl and keeps no record of which tab wrote it, so a
        # pi tab gets its own id at spawn: two pi tabs in one cwd are told apart by it (pi_tabs).
        self.cmd, self.pi_session_id = launch_cmd.pin_pi_session_id(self.cmd)
        self.cwd = _session_cwd()
        self.buffer = bytearray()
        self.lock = threading.Lock()
        self.master_fd = None
        self.child_pid = None
        self.win_proc = None
        self.alive = True
        self._ended = False                    # the watch classified this tab as ended normally: the next
                                               # manifest write drops it (never a ghost after a restart)
        now = time.time()
        self._spawn_ts = now
        self._last_activity_time = now
        self._last_user_activity_time = now
        self._last_output_activity_time = 0.0
        self._idle_reap_state = ""
        self._idle_summary_requested_at = 0.0
        self._idle_close_after = 0.0
        self._slug_pending = True
        self._recent = bytearray()
        self._on_data = on_data
        self._tmux_name = tmux_name
        self._startup_trust_pending = _should_auto_accept_startup_trust(cmd, self.cwd)
        self._startup_trust_deadline = time.monotonic() + 45 if self._startup_trust_pending else 0
        # across read() calls so CJK / box-drawing chars never get split
        self._decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        self._start(self.cols, self.rows)

    def _account_env_overrides(self) -> dict:
        """Just the account-pinning env vars for this tab (CLAUDE_CONFIG_DIR /
        CLAUDE_CODE_OAUTH_TOKEN / CODEX_HOME). Passed to `tmux new-session` via
        `-e` so the pane actually inherits them (see _start_tmux)."""
        overrides = {}
        for provider, ref in self.account_refs.items():
            if ref:
                overrides.update(ACCOUNT_MANAGER.env_for(provider, ref))
        home = getattr(self, "_claude_home_override", "")
        if home and not self.account_refs.get("claude"):
            overrides["CLAUDE_CONFIG_DIR"] = home
        return overrides

    def _launch_env(self) -> dict:
        """Build the child environment for this tab's account snapshot."""
        env = _session_env()
        env.update(self._account_env_overrides())
        return env

    def _carry_trust_to_profile(self, env: dict):
        """Answer Claude Code's startup questions by writing config BEFORE
        spawn, instead of letting a keystroke-sending watcher race the
        full-screen TUI after the dialog appears (it loses -- debug log:
        "trust dialog still up after keys").

        1. Trust dialog: if the user has trusted this cwd in the canonical
           config or any account profile, OR this is the range the watcher
           already auto-accepts (home dir + an AI tab), write trust into the
           canonical config and this tab's account profile. Otherwise do
           nothing -- the dir still prompts, the decision stays the user's.
        2. One-time prompts (onboarding, fullscreen upsell): mirror the
           flags the canonical config already carries into the profile.
        3. Once trust is established, clear _startup_trust_pending so the
           watcher never arms; it stays only as a last resort for when the
           pre-seed could not establish trust (e.g. canonical unreadable).

        Every write goes through _atomic_write_json (Claude Code writes this
        file too); a corrupt file is rebuilt; other keys are preserved. All
        three spawn paths (tmux / unix / windows) call this before spawn.
        """
        if not _worker_is_claude(self.cmd):
            return
        cwd = self.cwd or os.path.expanduser("~")
        config_dir = (env or {}).get("CLAUDE_CONFIG_DIR")
        canonical = Path(os.path.expanduser("~/.claude.json"))
        try:
            implicit = _should_auto_accept_startup_trust(self.cmd, cwd)
            trusted = implicit or _cwd_trusted_in_any_config(cwd)
            if not trusted and not config_dir:
                return

            # other dir is never decided on the user's behalf.
            if trusted and implicit:
                cblob = _read_json_obj(canonical)
                _, centry = _match_project_entry(cblob.get("projects") or {}, cwd)
                if (centry or {}).get("hasTrustDialogAccepted") is not True:
                    cprojects = cblob.setdefault("projects", {})
                    if not isinstance(cprojects, dict):
                        cprojects = cblob["projects"] = {}
                    ck, centry = _match_project_entry(cprojects, cwd)
                    ck = ck or _claude_project_key(cwd)
                    centry = centry or {}
                    centry["hasTrustDialogAccepted"] = True
                    cprojects[ck] = centry
                    try:
                        _atomic_write_json(canonical, cblob)
                        _dlog("trust", f"{self.sid} seeded canonical trust for {cwd}")
                    except Exception as e:
                        _dlog("trust", f"{self.sid} canonical seed failed: {e}")

            established = trusted and (_match_project_entry(
                _read_json_obj(canonical).get("projects") or {}, cwd)[1]
                or {}).get("hasTrustDialogAccepted") is True

            if config_dir:
                target = Path(config_dir) / ".claude.json"
                blob = _read_json_obj(target)
                changed = False

                if trusted:
                    projects = blob.setdefault("projects", {})
                    if not isinstance(projects, dict):
                        projects = blob["projects"] = {}
                    pk, entry = _match_project_entry(projects, cwd)
                    pk = pk or _claude_project_key(cwd)
                    entry = entry or {}
                    if entry.get("hasTrustDialogAccepted") is not True:
                        entry["hasTrustDialogAccepted"] = True
                        changed = True
                    projects[pk] = entry

                cblob = _read_json_obj(canonical)
                for k in _FIRST_RUN_MIRROR_KEYS:
                    if k not in cblob:
                        continue
                    cv, pv = cblob[k], blob.get(k)
                    if isinstance(cv, bool):
                        if cv and not pv:
                            blob[k] = True
                            changed = True
                    elif isinstance(cv, (int, float)):
                        if (not isinstance(pv, (int, float))) or isinstance(pv, bool) or pv < cv:
                            blob[k] = cv
                            changed = True
                    elif isinstance(cv, str):
                        if not pv:
                            blob[k] = cv
                            changed = True

                if changed:
                    try:
                        _atomic_write_json(target, blob)
                        _dlog("trust", f"{self.sid} seeded {Path(config_dir).name} for {cwd}")
                    except Exception as e:
                        _dlog("trust", f"{self.sid} profile seed failed: {e}")
                        return
                if trusted:
                    _, e2 = _match_project_entry(
                        _read_json_obj(target).get("projects") or {}, cwd)
                    if (e2 or {}).get("hasTrustDialogAccepted") is True:
                        established = True

            if established:
                self._startup_trust_pending = False
        except Exception as e:
            _dlog("trust", f"{self.sid} carry trust failed: {e}")

    def _start(self, cols, rows):
        if IS_WIN:
            self._start_win(cols, rows)
        elif _has_tmux():
            self._start_tmux(cols, rows)
        else:
            self._start_unix(cols, rows)

    def _start_tmux(self, cols, rows):
        """Start or reattach a tmux session."""
        if not self._tmux_name:
            self._tmux_name = f"{TMUX_PREFIX}{self.sid}"

        if not _tmux_session_exists(self._tmux_name):
            # don't think the user wants to work on shellframe internals.
            launch_env = self._launch_env()
            self._carry_trust_to_profile(launch_env)
            # whenever a server already exists (i.e. any time there's more than
            # CLAUDE_CODE_OAUTH_TOKEN / CODEX_HOME) live here — without `-e`
            # they never reach the child, so an account switch launches with the
            # (reported in daily use: 切換 token 後對話消失、要重新 /login).
            new_session_env_args = ["-e", f"SF_SID={self.sid}"]
            for _k, _v in self._account_env_overrides().items():
                new_session_env_args += ["-e", f"{_k}={_v}"]
            result = subprocess.run([
                "tmux", "new-session", "-d",
                "-s", self._tmux_name,
                "-x", str(cols), "-y", str(rows),
                "-c", self.cwd,
                *new_session_env_args,
                self.cmd,
            ], capture_output=True, timeout=5, env=launch_env)
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or b"").decode("utf-8", errors="replace").strip()
                _dlog("lifecycle", f"tmux new-session failed name={self._tmux_name} cmd={self.cmd!r} error={detail!r}")
                self.alive = False
                raise RuntimeError(f"tmux failed to create session {self._tmux_name}: {detail or 'unknown error'}")
            subprocess.run([
                "tmux", "set-environment", "-t", tmux_sessions.session_target(self._tmux_name),
                "SF_CMD", self.cmd,
            ], capture_output=True, timeout=3, env=launch_env)
            if self.session_id:
                subprocess.run([
                    "tmux", "set-environment", "-t", tmux_sessions.session_target(self._tmux_name),
                    "SF_SESSION_ID", self.session_id,
                ], capture_output=True, timeout=3, env=launch_env)
        else:
            self.session_id = _tmux_get_env(self._tmux_name, "SF_SESSION_ID") or None
            for provider in account_manager.PROVIDERS:
                runtime_ref = _tmux_get_env(
                    self._tmux_name, f"SF_ACCOUNT_{provider.upper()}"
                )
                if runtime_ref:
                    self.account_refs[provider] = runtime_ref
                elif not self._account_refs_authoritative:
                    self.account_refs[provider] = None
            _tmux_quiet("resize-window", "-t", tmux_sessions.pane_target(self._tmux_name),
                        "-x", str(cols), "-y", str(rows), env=_session_env())

        _tmux_quiet("set-environment", "-t", tmux_sessions.session_target(self._tmux_name), "SF_SID", self.sid)
        _tmux_quiet("set-environment", "-t", tmux_sessions.session_target(self._tmux_name), "SF_CMD", self.cmd)
        for provider in account_manager.PROVIDERS:
            ref = self.account_refs.get(provider)
            if ref:
                _tmux_quiet("set-environment", "-t", tmux_sessions.session_target(self._tmux_name),
                            f"SF_ACCOUNT_{provider.upper()}={ref}")

        self.child_pid, self.master_fd = pty.fork()
        if self.child_pid == 0:
            env = self._launch_env()
            env["TERM"] = "xterm-256color"
            env["COLORTERM"] = "truecolor"
            env.setdefault("LANG", "en_US.UTF-8")
            tmux = shutil.which("tmux", path=env.get("PATH"))
            close_inherited_fds()
            os.execve(tmux, ["tmux", "attach-session", "-t", tmux_sessions.session_target(self._tmux_name)], env)
        else:
            winsize = struct.pack("HHHH", rows, cols, 0, 0)
            try:
                fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, winsize)
            except OSError:
                _swallow("Session._start_tmux:976")
            threading.Thread(target=self._reader_unix, daemon=True).start()

    def _start_unix(self, cols, rows):
        """Fallback: direct PTY fork (no tmux)."""
        args = shlex.split(self.cmd)
        env = self._launch_env()
        self._carry_trust_to_profile(env)
        exe = shutil.which(args[0], path=env.get("PATH"))

        self.child_pid, self.master_fd = pty.fork()

        if self.child_pid == 0:
            env["TERM"] = "xterm-256color"
            env["COLORTERM"] = "truecolor"
            env["SF_SID"] = self.sid
            env.setdefault("LANG", "en_US.UTF-8")
            try:
                os.chdir(self.cwd)
            except Exception:
                _swallow("Session._start_unix:998")
            close_inherited_fds()
            if exe:
                os.execve(exe, args, env)
            else:
                shell = os.environ.get("SHELL", "/bin/bash")
                os.execve(shell, [shell, "-c", f"echo 'Command not found: {args[0]}'; exec {shell}"], env)
        else:
            winsize = struct.pack("HHHH", rows, cols, 0, 0)
            try:
                fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, winsize)
            except OSError:
                _swallow("Session._start_unix:1010")
            threading.Thread(target=self._reader_unix, daemon=True).start()

    def _start_win(self, cols, rows):
        args = shlex.split(self.cmd)
        env = self._launch_env()
        self._carry_trust_to_profile(env)
        exe = win_shell.resolve(args[0], env.get("PATH"))
        cmd_args = [exe] + args[1:] if exe else ["powershell", "-NoProfile", "-Command", self.cmd]

        try:
            import winpty
            self._winpty = winpty.PtyProcess.spawn(
                cmd_args,
                dimensions=(rows, cols),
                env={**env, "TERM": "xterm-256color", "COLORTERM": "truecolor", "SF_SID": self.sid},
                cwd=self.cwd,
            )
            self._use_winpty = True
            threading.Thread(target=self._reader_winpty, daemon=True).start()
            return
        except ImportError:
            pass

        self._use_winpty = False
        self.win_proc = subprocess.Popen(
            cmd_args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=self.cwd,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            env={**env, "TERM": "xterm-256color", "SF_SID": self.sid},
        )
        threading.Thread(target=self._reader_win, daemon=True).start()

    def _reader_unix(self):
        _last_data = time.time()
        while self.alive:
            fd = self.master_fd        # close() sets it to None from another thread: read one value per pass
            if fd is None:
                break
            try:
                _timeout = 0.05 if (time.time() - _last_data) < 2.0 else 0.3
                r, _, _ = select.select([fd], [], [], _timeout)
                if r:
                    _last_data = time.time()
                    data = os.read(fd, 16384)
                    if not data:
                        self.alive = False
                        break
                    with self.lock:
                        self.buffer.extend(data)
                        self._recent.extend(data)
                        if len(self._recent) > 8192:
                            self._recent = self._recent[-8192:]
                        now = time.time()
                        self._last_activity_time = now
                        self._last_output_activity_time = now
                    if self._on_data:
                        self._on_data()
            except (OSError, ValueError, TypeError):
                self.alive = False
                break

    def _reader_winpty(self):
        """Read from pywinpty ConPTY."""
        while self.alive:
            try:
                data = self._winpty.read(16384)
                if data:
                    raw = data.encode("utf-8", errors="replace") if isinstance(data, str) else data
                    with self.lock:
                        self.buffer.extend(raw)
                        seen = bytes(self._recent[-16:]) + raw
                        if b"9001" in seen:
                            self._w32_input = _w32_mode_after(seen, getattr(self, "_w32_input", False))
                        self._recent.extend(raw)
                        if len(self._recent) > 8192:
                            self._recent = self._recent[-8192:]
                        now = time.time()
                        self._last_activity_time = now
                        self._last_output_activity_time = now
                    if self._on_data:
                        self._on_data()
                else:
                    break
            except (EOFError, OSError):
                break
        self.alive = False
        self._note_exit(getattr(getattr(self, "_winpty", None), "exitstatus", None))

    def _note_exit(self, code=None):
        """A tab whose program ends within seconds of its start is not a tab that was closed: the command
        did not run (a `bash` that is the WSL launcher, a missing CLI, a session id already taken). The tab
        drops out of the list silently, so the debug log says what ended, when, and with which exit code."""
        ran = time.time() - float(getattr(self, "_spawn_ts", 0) or 0)
        if ran < 30 and not getattr(self, "_killed", False):
            _dlog("lifecycle", f"{self.sid} ended {ran:.1f}s after it was started (exit code {code}); its command did not stay up: cmd={self.cmd!r}")

    def _reader_win(self):
        """Read from plain subprocess (fallback)."""
        while self.alive and self.win_proc and self.win_proc.poll() is None:
            try:
                data = self.win_proc.stdout.read(4096)
                if data:
                    with self.lock:
                        self.buffer.extend(data)
                        now = time.time()
                        self._last_activity_time = now
                        self._last_output_activity_time = now
                    if self._on_data:
                        self._on_data()
                else:
                    break
            except:
                break
        self.alive = False
        self._note_exit(self.win_proc.poll() if self.win_proc else None)

    def write(self, data: str, user_activity: bool = True):
        if len(data) > 2:
            preview = data[:80].replace('\r', '\\r').replace('\n', '\\n').replace('\x1b', '\\e')
            _dlog("write", f"sid={self.sid} len={len(data)} preview={preview!r}")
        if data:
            now = time.time()
            self._last_activity_time = now
            if user_activity:
                self._last_user_activity_time = now
        if IS_WIN and hasattr(self, '_use_winpty') and self._use_winpty:
            codex = agent_status.worker_kind(getattr(self, "cmd", "") or "") == "codex"
            keys = _w32_keys(data, getattr(self, "_w32_input", False) and codex)
            if keys is not data:
                _dlog("write", f"sid={self.sid} Esc x{len(data)} as win32-input-mode key events")
            elif data and set(data) == {"\x1b"}:     # so a missing line tells "never sent" from "sent as the byte"
                _dlog("write", f"sid={self.sid} Esc x{len(data)} as the byte "
                               f"({'not a Codex tab' if not codex else 'ConPTY has not asked for win32-input-mode'})")
            try:
                self._winpty.write(keys)
            except (EOFError, OSError):
                _swallow("Session.write:1128")
            return
        raw = data.encode("utf-8", errors="replace")
        if IS_WIN:
            if self.win_proc and self.win_proc.stdin:
                try:
                    self.win_proc.stdin.write(raw)
                    self.win_proc.stdin.flush()
                except OSError:
                    _swallow("Session.write:1137")
        else:
            if self.master_fd is not None:
                try:
                    os.write(self.master_fd, raw)
                except OSError:
                    _swallow("Session.write:1143")

    def read(self) -> str:
        with self.lock:
            if not self.buffer:
                return ""
            data = bytes(self.buffer)
            self.buffer.clear()
        return self._decoder.decode(data)

    def resize(self, cols, rows):
        self.cols = int(cols)
        self.rows = int(rows)
        if IS_WIN and hasattr(self, '_use_winpty') and self._use_winpty:
            try:
                self._winpty.setwinsize(rows, cols)
            except (OSError, AttributeError):
                _swallow("Session.resize:1161")
        elif not IS_WIN and self.master_fd is not None:
            winsize = struct.pack("HHHH", rows, cols, 0, 0)
            try:
                fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, winsize)
            except OSError:
                _swallow("Session.resize:1167")
            if self._tmux_name:
                self._tmux_want = (int(cols), int(rows))
                threading.Thread(target=self._tmux_resize, daemon=True, name=f"tmux-resize-{self.sid}").start()

    def _tmux_resize(self):
        for attempt in range(4):
            want = getattr(self, "_tmux_want", None)
            if not want or not self._tmux_name:
                return
            try:
                r = subprocess.run(["tmux", "resize-window", "-t", tmux_sessions.pane_target(self._tmux_name), "-x", str(want[0]), "-y", str(want[1])],
                                   capture_output=True, timeout=5)
                if r.returncode == 0 and getattr(self, "_tmux_want", None) == want:
                    return
            except (subprocess.TimeoutExpired, OSError):
                _swallow("Session._tmux_resize")
            time.sleep(1.0 + attempt)
        _dlog("resize", f"sid={self.sid} tmux window still not {want[0]}x{want[1]} after 4 tries")

    def kill(self, kill_tmux=True):
        """Kill the session. If kill_tmux=False, only detach (tmux session stays alive)."""
        self._killed = True
        self.alive = False
        if IS_WIN:
            if hasattr(self, '_use_winpty') and self._use_winpty:
                try:
                    self._winpty.terminate()
                except:
                    _swallow("Session.kill:1183")
            elif self.win_proc:
                self.win_proc.terminate()
        else:
            if self.master_fd is not None:
                try:
                    os.close(self.master_fd)
                except OSError:
                    _swallow("Session.kill:1192")
                self.master_fd = None
            if self._tmux_name and kill_tmux:
                subprocess.run(["tmux", "kill-session", "-t", tmux_sessions.session_target(self._tmux_name)],
                               capture_output=True, timeout=3)
            elif not self._tmux_name and self.child_pid:
                try:
                    os.killpg(os.getpgid(self.child_pid), signal.SIGTERM)
                except (OSError, ProcessLookupError):
                    _swallow("Session.kill:1203")
                threading.Timer(1.0, self._force_kill).start()

    def _force_kill(self):
        if self.child_pid:
            try:
                os.waitpid(self.child_pid, os.WNOHANG)
            except ChildProcessError:
                return
            except OSError:
                return
            try:
                os.killpg(os.getpgid(self.child_pid), signal.SIGKILL)
            except (OSError, ProcessLookupError):
                _swallow("Session._force_kill:1217")


def _clipboard_utf16(text: str) -> bytes:
    """CF_UNICODETEXT payload: UTF-16LE, CRLF newlines, one NUL terminator.

    No BOM. The clipboard format is UTF-16LE by definition, so a BOM is not
    needed and would be stored as a literal U+FEFF in front of the copied text
    (which is exactly what feeding `clip.exe` a BOM did). 'surrogatepass'
    because a JS selection can end on half a surrogate pair; a strict encode
    would raise and lose the whole copy."""
    t = text.replace("\r\n", "\n").replace("\n", "\r\n")
    return (t + "\0").encode("utf-16le", "surrogatepass")


_WIN_CLIP = None


def _win_clip_api():
    global _WIN_CLIP
    if _WIN_CLIP is None:
        from ctypes import wintypes as wt
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        u32.OpenClipboard.argtypes = [wt.HWND]
        u32.OpenClipboard.restype = wt.BOOL
        u32.CloseClipboard.argtypes = []
        u32.CloseClipboard.restype = wt.BOOL
        u32.EmptyClipboard.argtypes = []
        u32.EmptyClipboard.restype = wt.BOOL
        u32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
        u32.SetClipboardData.restype = wt.HANDLE
        u32.CreateWindowExW.argtypes = [
            wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
        u32.CreateWindowExW.restype = wt.HWND
        u32.DestroyWindow.argtypes = [wt.HWND]
        u32.DestroyWindow.restype = wt.BOOL
        k32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
        k32.GlobalAlloc.restype = wt.HGLOBAL
        k32.GlobalLock.argtypes = [wt.HGLOBAL]
        k32.GlobalLock.restype = wt.LPVOID
        k32.GlobalUnlock.argtypes = [wt.HGLOBAL]
        k32.GlobalUnlock.restype = wt.BOOL
        k32.GlobalFree.argtypes = [wt.HGLOBAL]
        k32.GlobalFree.restype = wt.HGLOBAL
        _WIN_CLIP = (u32, k32)
    return _WIN_CLIP


def _win_set_clipboard_text(text: str) -> None:
    """Put `text` on the Windows clipboard as CF_UNICODETEXT via the Win32 API.

    Replaces piping into clip.exe, which cannot be fed UTF-16 cleanly: without
    a BOM it guesses the encoding from the byte pattern and garbles text that
    is all CJK (no ASCII bytes to give it away); with a BOM it keeps the BOM as
    a literal U+FEFF. Raises OSError (with the Win32 error code) on failure."""
    u32, k32 = _win_clip_api()
    data = _clipboard_utf16(text)
    hmem = k32.GlobalAlloc(0x0002, len(data))
    if not hmem:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        ptr = k32.GlobalLock(hmem)
        if not ptr:
            raise ctypes.WinError(ctypes.get_last_error())
        ctypes.memmove(ptr, data, len(data))
        k32.GlobalUnlock(hmem)
        hwnd = u32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            for _ in range(20):
                if u32.OpenClipboard(hwnd):
                    break
                time.sleep(0.025)
            else:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                if not u32.EmptyClipboard():
                    raise ctypes.WinError(ctypes.get_last_error())
                if not u32.SetClipboardData(13, hmem):
                    raise ctypes.WinError(ctypes.get_last_error())
                hmem = None
            finally:
                u32.CloseClipboard()
        finally:
            u32.DestroyWindow(hwnd)
    finally:
        if hmem:
            k32.GlobalFree(hmem)


def _ends_manifest_hold(fn):
    """The tab restore ends the hold on the manifest (Api._persist_session_manifest) however it returns."""
    @functools.wraps(fn)
    def wrapper(self, *a, **k):
        try:
            return fn(self, *a, **k)
        finally:
            self._manifest_hold_until = 0.0
    return wrapper


class Api(HistoryApiMixin, SchedulesApiMixin,
          AccountsApiMixin, BridgesApiMixin, DesktopApiMixin, ExtensionsApiMixin,
          LinkApiMixin, RemoteApiMixin, StatusApiMixin,
          UpdateApiMixin, VoiceApiMixin, SttModelsApiMixin, VoiceControlApiMixin, VoiceModeApiMixin, TmuxApiMixin, BotsApiMixin, BotsExternalApiMixin, BotsPrimaryApiMixin, BotMemoryApiMixin, BotClonesApiMixin, ChatApiMixin, PushApiMixin,
          ConnectApiMixin, TabModelApiMixin, GuideApiMixin, OfficeApiMixin, OfficeObjectsApiMixin, OpsApiMixin, EvenApiMixin, ComputerApiMixin, GrokLinkApiMixin, DeliverablesApiMixin, TasksApiMixin, MentionsApiMixin):
    """JS <-> Python bridge."""

    def __init__(self):
        self.sessions: dict[str, Session] = {}
        self.bridge: TelegramBridge = None
        self.line_bridge: LineBridge = None
        self._counter = 0
        self._window = None
        self._pusher_started = False
        self._status_started = False
        self._status_tracker = agent_status.StatusTracker()
        self._active_sid = ""
        self._output_event = threading.Event()
        self._bridge_queue = SimpleQueue()
        self._plugins = None
        self._idle_reaper_started = False
        self._manifest_hold_until = time.monotonic() + self._MANIFEST_HOLD_S
        self._api_httpd = None
        self.frame_link = None
        self._hook_events = {}
        self._status_cache = {}
        self._blocked_cache = {}
        self._disconnected: dict[str, dict] = {}
        self._plugins_reload()
        self._start_idle_reaper()

    def _save_soft_session(self, sid: str, cmd: str):
        """Persist a session entry to config.session_list. Used as soft
        persistence on Windows (no tmux) — startup will recreate these as
        fresh PTYs. No-op on systems with tmux since tmux already persists."""
        if not IS_WIN and _has_tmux():
            return
        def _mut(cfg):
            sessions = [s for s in cfg.get("session_list", []) if s.get("sid") != sid]
            sessions.append({"sid": sid, "cmd": cmd})
            cfg["session_list"] = sessions
        update_config(_mut)

    def _drop_soft_session(self, sid: str):
        """Remove a session from soft-persistence list."""
        if not IS_WIN and _has_tmux():
            return
        def _mut(cfg):
            sessions = cfg.get("session_list", [])
            new_list = [s for s in sessions if s.get("sid") != sid]
            if len(new_list) != len(sessions):
                cfg["session_list"] = new_list
        update_config(_mut)

    def _ordered_sids(self, cfg: dict | None = None, preferred_order: list[str] | None = None,
                      include_disconnected: bool = False) -> list[str]:
        """Return current session ids in durable UI order (with the disconnected tabs when asked)."""
        cfg = cfg or load_config()
        raw_order = list(preferred_order or cfg.get("session_order") or [])
        known = dict.fromkeys(list(self.sessions))
        if include_disconnected:
            for sid in self._disconnected_entries():
                known.setdefault(sid, None)
            if preferred_order:
                for i, sid in enumerate(cfg.get("session_order") or []):
                    if sid in known and sid not in raw_order:
                        raw_order.insert(min(i, len(raw_order)), sid)
        ordered = [sid for sid in raw_order if sid in known]
        ordered.extend([sid for sid in known if sid not in ordered])
        return ordered

    @staticmethod
    def _tmux_watch_bin() -> str | None:
        """The tmux the status monitor's session check runs (api_status._tmux_watch_tick)."""
        return _tmux_bin()

    def _disconnected_entries(self) -> dict[str, dict]:
        """Disconnected tabs with no live session under the same sid (a live one always wins)."""
        return {sid: e for sid, e in list(getattr(self, "_disconnected", {}).items())
                if sid not in self.sessions}

    _MANIFEST_HOLD_S = 300.0

    def _persist_session_manifest(self, preferred_order: list[str] | None = None, restoring: bool = False):
        """Persist all open tabs, labels, order, tmux names, and bridge state.

        tmux keeps processes alive across app restarts, but not across a full
        machine reboot. This manifest is the disk-backed fallback: after reboot
        ShellFrame can recreate the same tabs and reconnect Telegram even when
        tmux has no surviving sessions.

        Not before the restore has read it (`restoring` is the restore's own call): the Telegram
        autostart thread persists as it comes up, with no tab open yet, and wrote an EMPTY manifest;
        the restore then fell back to the old soft list (the command as first typed, no uuid) and every
        Windows tab came back on a new --session-id instead of --resume. The hold ends when the restore
        does, or after _MANIFEST_HOLD_S for an app nobody's page restores.
        """
        if not restoring and time.monotonic() < getattr(self, "_manifest_hold_until", 0.0):
            _dlog("lifecycle", "manifest not written yet: the restore of the tabs has not run")
            return
        try:
            grok_sids = {sid: agent_grok.session_id(self._worker_ctx(sid, s))
                         for sid, s in list(self.sessions.items())
                         if _session_provider(getattr(s, "cmd", "")) == "grok"}
            cursor_sids = {
                sid: (agent_cursor.cmd_session_uuid(getattr(s, "cmd", "") or "")
                      or agent_cursor.session_id(self._worker_ctx(sid, s)))
                for sid, s in list(self.sessions.items())
                if _session_provider(getattr(s, "cmd", "")) == "cursor"}
            with _CONFIG_LOCK:
                cfg = load_config()
                labels = cfg.get("session_labels", {}) or {}
                disabled = set(cfg.get("bridge_disabled_sessions", []) or [])
                order = self._ordered_sids(cfg, preferred_order, include_disconnected=True)
                gone = self._disconnected_entries()
                manifest = []
                for idx, sid in enumerate(order):
                    s = self.sessions.get(sid)
                    if not s:
                        # so a restart or a reconnect can bring it back. Never drop it here.
                        if sid in gone:
                            kept = dict(gone[sid])
                            kept["order"] = idx
                            if kept.get("label"):
                                labels[sid] = kept["label"]
                            manifest.append(kept)
                        continue
                    if getattr(s, "_ended", False) and not s.alive:
                        continue              # ended normally: not in the manifest, never a ghost
                    label = getattr(s, '_custom_label', None) or labels.get(sid)
                    bridge_enabled = getattr(s, '_bridge_enabled', True)
                    if not bridge_enabled:
                        disabled.add(sid)
                    else:
                        disabled.discard(sid)
                    entry = {
                        "sid": sid,
                        "cmd": _canonical_cmd(s.cmd),
                        "tmux_name": getattr(s, '_tmux_name', None) or "",
                        "account_refs": dict(getattr(s, "account_refs", {}) or {}),
                        "bridge_enabled": bool(bridge_enabled),
                        "order": idx,
                        "updated_at": int(time.time()),
                    }
                    hook_tp = getattr(s, "_hook_transcript_path", "") or ""
                    if hook_tp:
                        entry["transcript_path"] = hook_tp
                    hook_csid = getattr(s, "session_id", "") or ""
                    if _session_provider(getattr(s, "cmd", "")) == "grok":
                        grok_sid = grok_sids.get(sid) or hook_csid
                        if grok_sid:
                            entry["grok_session_id"] = grok_sid
                    elif _session_provider(getattr(s, "cmd", "")) == "cursor":
                        if cursor_sids.get(sid):
                            entry["cursor_session_id"] = cursor_sids[sid]
                    elif _session_provider(getattr(s, "cmd", "")) == "pi":
                        if getattr(s, "pi_session_id", ""):
                            entry["pi_session_id"] = s.pi_session_id
                    elif hook_csid:
                        entry["claude_session_id"] = hook_csid
                    if _worker_is_codex(getattr(s, "cmd", "")):
                        codex_sid = self._codex_session_id(sid, s)
                        if codex_sid:
                            entry["codex_session_id"] = codex_sid
                    lifecycle_source = getattr(s, "_lifecycle_source", "") or ""
                    if lifecycle_source:
                        entry["lifecycle_source"] = lifecycle_source
                    if label:
                        entry["label"] = label
                        labels[sid] = label
                    manifest.append(entry)
                cfg["session_manifest"] = manifest
                cfg["session_order"] = [e["sid"] for e in manifest]
                cfg["session_labels"] = labels
                cfg["bridge_disabled_sessions"] = sorted(disabled)
                save_config(cfg)
        except Exception as e:
            _dlog("lifecycle", f"persist manifest failed: {e}")

    @staticmethod
    def _idle_reaper_config(cfg: dict | None = None) -> dict:
        cfg = cfg or load_config()
        raw = cfg.get("idle_reaper") or {}
        default = DEFAULT_CONFIG.get("idle_reaper", {})
        merged = {**default, **raw}
        try:
            merged["review_sec"] = max(5.0, float(merged.get("review_sec", 300)))
        except (TypeError, ValueError):
            merged["review_sec"] = 300.0
        try:
            merged["idle_sec"] = max(30.0, float(merged.get("idle_sec", 1800)))
        except (TypeError, ValueError):
            merged["idle_sec"] = 1800.0
        try:
            merged["summary_grace_sec"] = max(10.0, float(merged.get("summary_grace_sec", 120)))
        except (TypeError, ValueError):
            merged["summary_grace_sec"] = 120.0
        merged["keep_labels"] = [str(x).strip() for x in (merged.get("keep_labels") or []) if str(x).strip()]
        merged["keep_sids"] = [str(x).strip() for x in (merged.get("keep_sids") or []) if str(x).strip()]
        merged["reflection_file"] = str(merged.get("reflection_file") or "").strip()
        return merged

    @staticmethod
    def _agent_roster_config(cfg: dict | None = None) -> dict:
        cfg = cfg or load_config()
        raw = cfg.get("agent_roster") or {}
        roster = {}
        for role, entry in raw.items():
            if not isinstance(entry, dict):
                continue
            clean = dict(entry)
            clean["role"] = str(role)
            clean["label"] = str(clean.get("label") or role).strip()
            clean["cmd"] = _canonical_cmd(str(clean.get("cmd") or "claude").strip())
            clean["model"] = str(clean.get("model") or "").strip()
            if clean["model"]:
                try:
                    import agent_model
                    clean["cmd"] = agent_model.apply(clean["cmd"], clean["model"])
                    clean["cmd"] = agent_model.fix_name(clean["cmd"])[0]     # a model stored as its display name: its id
                except Exception:
                    _swallow("Api._agent_roster_config:model")
            clean["agent_code"] = str(clean.get("agent_code") or "").strip()
            clean["responsibility"] = str(clean.get("responsibility") or "").strip()
            clean["handoff"] = bool(clean.get("handoff", True))
            if clean["label"] and clean["cmd"]:
                roster[str(role)] = clean
        return roster

    @staticmethod
    def _resolve_agent_role(role: str, roster: dict) -> tuple[str | None, dict | None]:
        """A role by its name, alias, old label or the start of exactly one (bot_names);
        an ambiguous name finds none."""
        res = bot_names.resolve(role, roster, [], {}, AGENT_ROLE_ALIASES)
        if res.get("ok") and res.get("role") in roster:
            return res["role"], roster[res["role"]]
        return None, None

    def _find_session_by_label(self, label: str) -> tuple[str, Session | None]:
        """The live tab a role's name or label points at: the bot's binding first, then the
        title (bot_names), never a tab that only starts so."""
        res = self._resolve_name(label, prefix=False)
        sid = res.get("sid") if res.get("ok") else ""
        return (sid, self.sessions.get(sid)) if sid else ("", None)

    def _extract_tab_tags(self, text: str, exclude_sid: str = "") -> list[dict]:
        """Resolve ``#<tab-label>`` (or ``#<sid>``) tags in *text* to live sessions.

        Longest labels match first and matched spans are masked so a label that
        is a prefix of another (``#研究`` vs ``#研究-CLD``) can't double-fire.
        Returns ``[{"label": ..., "sid": ...}, ...]`` in order of appearance.
        """
        text = str(text or "")
        if "#" not in text:
            return []
        candidates = []
        for sid, session in list(self.sessions.items()):
            if not getattr(session, "alive", False):
                continue
            label = self._session_label(sid, session)
            needles = {label, sid} if label != sid else {sid}
            for needle in needles:
                if needle:
                    candidates.append((needle, label, sid))
        candidates.sort(key=lambda t: len(t[0]), reverse=True)
        lowered = text.casefold()
        consumed: list[tuple[int, int]] = []
        seen: set[str] = set()
        found = []
        for needle, label, sid in candidates:
            target = ("#" + needle).casefold()
            start = 0
            while True:
                pos = lowered.find(target, start)
                if pos < 0:
                    break
                end = pos + len(target)
                if lowered[end:end + 1] == "/":
                    start = pos + 1
                    continue
                if sid not in seen and not any(pos < e and s < end for s, e in consumed):
                    seen.add(sid)
                    consumed.append((pos, end))
                    if sid != exclude_sid:
                        found.append({"label": label, "sid": sid, "pos": pos})
                    break
                start = pos + 1
        found.sort(key=lambda d: d["pos"])
        return [{"label": d["label"], "sid": d["sid"]} for d in found]

    @staticmethod
    def _delegate_prompt(role: str, entry: dict, task: str, tagged: list[dict] | None = None) -> str:
        """What a roster worker receives; the wording (English or Chinese, by OS
        language) lives in agent_prompts.py."""
        return agent_prompts.delegate(
            entry.get("label") or role, entry.get("responsibility") or "", task, tagged=tagged,
            user_prompt=bridge_telegram.load_user_instructions(max_chars=2000))

    def _wait_until_ready(self, sid: str, timeout: float = 45.0) -> bool:
        """Block until a just-opened AI tab can accept a pasted prompt.

        The same gate the Telegram bridge applies to a tab's first injection,
        reused here rather than reimplemented: a CLI still on its startup screen
        turns a paste plus Enter into an answer to whatever dialog is up. Polls
        rather than watches output because a TUI redraws constantly, so "output
        stopped" says nothing about readiness.

        Also not ready while the person has text in the input box: the paste would land
        on their draft and go out joined to it. It waits for the box to be empty again,
        inside the same timeout (a selector they opened, say /model, is already "not
        ready": is_session_ready_for_bridge)."""
        deadline = time.monotonic() + max(1.0, timeout)
        why = ""
        while time.monotonic() < deadline:
            s = self.sessions.get(sid)
            if not s or not getattr(s, "alive", False):
                return False
            if self.is_session_ready_for_bridge(sid) and not self.startup_dialog_blocking(sid):
                if not tab_delivery.draft_of(self, sid):
                    return True
                why = "a draft in the input box"
            time.sleep(0.4)
        if why:
            _dlog("ready", f"{sid}: gave up waiting, {why}")
        return False

    def delegate_task(self, role: str, task: str, from_sid: str = "") -> dict:
        task = str(task or "").strip()
        if not task:
            return {"success": False, "message": "task required"}
        roster = self._agent_roster_config(load_config())
        resolved_role, entry = self._resolve_agent_role(role, roster)
        if not entry:
            res = bot_names.resolve(role, roster, [], {}, AGENT_ROLE_ALIASES)
            if res.get("error") == "ambiguous":
                return {"success": False, "message": bot_names.explain(res, role, zh=sf_lang.pick("en", "zh") == "zh")}
            roles = ", ".join(roster.keys()) or "(empty)"
            return {"success": False, "message": f"Unknown role: {role}. Available: {roles}"}

        label = entry.get("label") or resolved_role
        if self._bots_external_target(resolved_role) is not None:   # never a local placeholder tab
            return {"success": False, "message": sf_lang.pick(
                f'"{label}" lives outside ShellBot: reach it with sfctl a2a-send {resolved_role} "…"',
                f"「{label}」住在 ShellBot 外面，用 sfctl a2a-send {resolved_role} \"…\" 找它")}
        sid, session = self._find_session_by_label(label)
        created = False
        if not session:
            refused = self._clones_follow(resolved_role, load_config())       # a clone starts the way its original does now
            if refused:
                return refused
            entry = self._agent_roster_config(load_config()).get(resolved_role) or entry
            sid = self.new_session(
                self._bots_launch_cmd(resolved_role, entry, entry.get("cmd", "claude")),
                200,
                50,
                source="delegate",
                handoff=bool(entry.get("handoff", True)),
            )
            renamed = json.loads(self.rename_session(sid, label, manual=True))
            if not renamed.get("success"):
                self.close_session(sid, reason="bot-failed")
                return {"success": False, "message": f"A tab was opened but could not be named {label}, so it was closed again"}
            session = self.sessions.get(sid)
            created = True
        if not session:
            return {"success": False, "message": f"No session available for {label}"}

        tagged = self._extract_tab_tags(task, exclude_sid=sid)
        prompt = self._delegate_prompt(resolved_role, entry, task, tagged=tagged)
        if created:
            prompt = self._bots_first_prompt(sid, resolved_role, prompt)
        if created and not self._wait_until_ready(sid):
            return {"success": False,
                    "message": sf_lang.pick(
                        f"{label} ({sid}) started, but it did not become ready in time; "
                        "this message was not sent",
                        f"{label}（{sid}）開起來了，但等不到它就緒，這則沒有送出"),
                    "details": {"sid": sid, "label": label, "role": resolved_role,
                                "created": True, "not_ready": True}}
        session._startup_trust_pending = False
        # A tab that was already open may be mid-turn: queue, don't type into it.
        sent = tab_delivery.deliver(self, sid, prompt, from_sid=from_sid, label=label) if not created else None
        if created:
            self._send_text_to_session(session, prompt, submit=True)
        return {
            "success": True,
            "message": (sent or {}).get("message") if (sent or {}).get("queued") else f"Delegated to {label} ({sid})",
            "details": {
                "sid": sid,
                "label": label,
                "role": resolved_role,
                "created": created,
                "cmd": entry.get("cmd"),
                "tagged_tabs": tagged,
                "next": f"sfctl peek {sid} --lines 80",
            },
        }

    @staticmethod
    def _session_is_ai(cmd: str) -> bool:
        try:
            tokens = shlex.split(cmd or "")
        except ValueError:
            tokens = []
        for token in tokens:
            base = Path(token).stem
            if base in AI_CLI_TOOLS:
                return True
        return False

    def _main_session_sid(self, cfg: dict, idle_cfg: dict) -> str:
        explicit = str(idle_cfg.get("main_sid") or "").strip()
        if explicit in self.sessions:
            return explicit
        ordered = self._ordered_sids(cfg)
        return ordered[0] if ordered else ""

    def _should_keep_session(self, sid: str, s: Session, cfg: dict, idle_cfg: dict) -> bool:
        if sid in set(idle_cfg.get("keep_sids") or []):
            return True
        if idle_cfg.get("keep_bridge_active", True) and sid in self._bridge_active_sids():
            return True
        label = (getattr(s, "_custom_label", None) or "").strip()
        keep_labels = {x.casefold() for x in (idle_cfg.get("keep_labels") or [])}
        if label.casefold() in keep_labels:
            return True
        if idle_cfg.get("keep_first_session") and sid == self._main_session_sid(cfg, idle_cfg):
            return True
        return False

    def _bridge_active_sids(self) -> set[str]:
        active: set[str] = set()
        for bridge in (self.bridge, self.line_bridge):
            if not bridge:
                continue
            slots = getattr(bridge, "slots", {}) or {}
            for value in getattr(bridge, "_user_active", {}).values():
                if value in slots:
                    active.add(value)
            default_sid = getattr(bridge, "_default_active_sid", "")
            if default_sid in slots:
                active.add(default_sid)
            ui_sid = getattr(bridge, "_ui_active_sid", "")
            if ui_sid in slots:
                active.add(ui_sid)
            try:
                status_sid = bridge.get_primary_active_sid()
            except AttributeError:
                try:
                    status_sid = bridge._status_active_sid()
                except Exception:
                    status_sid = ""
            except Exception:
                status_sid = ""
            if status_sid in slots:
                active.add(status_sid)
        return active

    def _bridge_session_busy(self, sid: str) -> bool:
        """True while a message from Telegram or LINE is on its way in or not answered yet.
        Only a bridged message counts (has_user_msg): text pasted in the tab with its Enter
        arms awaiting_response for completion notices (_arm_awaiting_response) and nothing
        clears it outside a bridged turn, and a marker reply already forwarded keeps
        expect_marker for follow-ups. Counting those left a tab "busy with Telegram" for
        hours, every A2A and chat send to it queued and given up (measured)."""
        for bridge in (self.bridge, self.line_bridge):
            if not bridge:
                continue
            try:
                slot = bridge.slots.get(sid)
            except Exception:
                slot = None
            if not slot:
                continue
            if getattr(slot, "inject_pending", False) or getattr(slot, "pending_target_id", ""):
                return True
            if (getattr(slot, "has_user_msg", False) and not getattr(slot, "marker_forwarded", False)
                    and (getattr(slot, "awaiting_response", False) or getattr(slot, "expect_marker", False))
                    and not self._bridged_turn_over(sid, slot)):
                return True
        return False

    _BRIDGED_TURN_GRACE_S = 120.0

    def _bridged_turn_over(self, sid: str, slot) -> bool:
        """The tab's hooks say the bridged message's turn ended more than a grace period ago,
        and the bridge still has no reply. Measured 2026-11-14: the bridge stopped receiving
        output, the tab answered in 39 s and every A2A to it was given up for 18 hours. The
        grace leaves the bridge its own fallback (30 s after a turn). Only a turn that started
        after the message went in counts; a tab without hooks keeps waiting as before."""
        sent = float(getattr(slot, "msg_sent_ts", 0.0) or 0.0)
        hk = (getattr(self, "_hook_events", None) or {}).get(sid) or {}
        prompt_at, since = float(hk.get("prompt_at") or 0.0), float(hk.get("since") or 0.0)
        if not sent or hk.get("state") != "done" or prompt_at < sent or since < prompt_at:
            return False
        ended = time.time() - since
        if ended < self._BRIDGED_TURN_GRACE_S:
            return False
        said = getattr(self, "_bridged_turn_said", None)
        if said is None:
            said = self._bridged_turn_said = {}
        if said.get(sid) != sent:
            said[sid] = sent
            _dlog("deliver", f"{sid}: the bridged message's turn ended {int(ended)}s ago (hooks), "
                             f"no reply seen by the bridge; not counted busy")
        return True

    def _idle_summary_prompt(self, label: str, idle_sec: int, idle_cfg: dict | None = None) -> str:
        idle_cfg = idle_cfg or {}
        reflection_file = str(idle_cfg.get("reflection_file") or "").strip()
        return agent_prompts.idle_summary(
            label, idle_sec, reflection_file if idle_cfg.get("self_sediment") else "")

    def _capture_session_summary(self, sid: str, s: Session, idle_cfg: dict) -> str:
        summary_dir = Path(str(idle_cfg.get("summary_dir") or (CONFIG_DIR / "session_summaries"))).expanduser()
        summary_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = summary_dir / f"{stamp}_{sid}.txt"
        label = getattr(s, "_custom_label", None) or sid
        text = ""
        if getattr(s, "_tmux_name", None):
            try:
                r = subprocess.run(
                    ["tmux", "capture-pane", "-p", "-J", "-t", tmux_sessions.pane_target(s._tmux_name), "-S", "-200"],
                    capture_output=True, text=True, timeout=3,
                )
                if r.returncode == 0:
                    text = r.stdout
            except Exception as e:
                text = f"(capture failed: {e})"
        if not text:
            with s.lock:
                text = bytes(s._recent).decode("utf-8", errors="replace")
        path.write_text(
            f"sid: {sid}\nlabel: {label}\ncmd: {s.cmd}\nclosed_at: {datetime.now().isoformat()}\n\n{text}",
            encoding="utf-8",
        )
        return str(path)

    def _session_label(self, sid: str, s: Session | None = None) -> str:
        if s is not None:
            label = getattr(s, "_custom_label", None)
            if label:
                return str(label)
        try:
            labels = load_config().get("session_labels", {}) or {}
            label = labels.get(sid)
            if label:
                return str(label)
        except Exception:
            _swallow("Api._session_label:1691")
        return sid

    def _arm_awaiting_response(self, sid: str, data: str):
        """Tell the bridge this session is awaiting an AI response so
        completion notifications fire for local (non-TG) input too."""
        if "\r" not in (data or ""):
            return
        if not (data or "").rstrip("\r\n").strip():
            return
        s = self.sessions.get(sid)
        if not s or not self._should_inject_init(getattr(s, "cmd", "")):
            return
        if self.bridge:
            slot = self.bridge.slots.get(sid)
            if slot:
                slot.awaiting_response = True
                slot.last_write_ts = time.time()
                slot.stall_warned = False


    @staticmethod
    def _load_delays() -> list:
        return delay_queue.load(DELAYS_FILE)

    def delay_add(self, sid: str, text: str, delay_sec: int,
                  chat_id: int = 0, label: str = "") -> dict:
        if not sid or not text.strip():
            return {"success": False, "message": sf_lang.pick(
                "sid or content is missing", "缺 sid 或內容")}
        delay_sec = max(1, int(delay_sec))
        did = uuid.uuid4().hex[:6]
        now = time.time()
        if not delay_queue.add(DELAYS_FILE, {
                "id": did, "sid": sid, "text": text,
                "due_ts": now + delay_sec, "created_ts": now,
                "chat_id": int(chat_id or 0), "label": label or sid}):
            _dlog("delay", "save failed")
            return {"success": False, "message": sf_lang.pick(
                "The schedule could not be saved", "排程寫入失敗")}
        return {"success": True, "id": did, "due_ts": now + delay_sec}

    def delay_list(self) -> list:
        return delay_queue.listing(DELAYS_FILE)

    def delay_cancel(self, did: str) -> dict:
        res = delay_queue.cancel(DELAYS_FILE, did)
        if res is False:
            return {"success": False, "message": sf_lang.pick(
                f"Scheduled item {did} was not found", f"找不到排程 {did}")}
        if res is None:
            return {"success": False, "message": sf_lang.pick(
                "The schedule could not be saved", "排程寫入失敗")}
        return {"success": True}

    def _delay_send(self, entry: dict) -> str:
        """One delayed prompt into its tab: "sent", "gone" (no such live tab) or an exception
        (the queue keeps the prompt and tries again). _send_text_to_session's bool is not used:
        its non-tmux path returns False after a successful write."""
        s = self.sessions.get(entry.get("sid", ""))
        if not (s and s.alive):
            return "gone"
        s._startup_trust_pending = False
        self._send_text_to_session(s, entry.get("text", ""), submit=True)
        return "sent"

    def _delay_notify(self, entry: dict, outcome: str):
        chat_id = entry.get("chat_id")
        if not (chat_id and self.bridge):
            return
        label = entry.get("label", entry.get("sid", ""))
        note = {"sent": f"⏰ 已送出排程 prompt → {label}",
                "queued": f"⏰ 排程 prompt 已交給 {label} 的排隊送出",
                "gone": f"⚠️ 排程到點但分頁不在了（{label}），未送出",
                "gave_up": f"⚠️ 排程 prompt 送不進 {label}，試了 {delay_queue.MAX_ATTEMPTS} 次後放棄"}.get(outcome)
        if not note:
            return
        try:
            from bridge_telegram import tg_api
            tg_api(self.bridge.config.bot_token, "sendMessage",
                   {"chat_id": chat_id, "text": note}, timeout=5)
        except Exception:
            _swallow("_start_delay_scheduler:notify")

    def _delay_tick(self) -> dict:
        return delay_queue.tick(DELAYS_FILE, self._delay_send, self._delay_notify,
                                log=lambda m: _dlog("delay", m))

    def _start_delay_scheduler(self):
        if getattr(self, "_delay_started", False):
            return
        self._delay_started = True

        def _loop():
            while True:
                try:
                    self._delay_tick()
                except Exception as e:
                    _dlog("delay", f"scheduler loop error: {e}")
                time.sleep(5)

        threading.Thread(target=_loop, daemon=True, name="sf-delay").start()

    def _start_idle_reaper(self):
        if self._idle_reaper_started:
            return
        self._idle_reaper_started = True

        def _loop():
            while True:
                cfg = load_config()
                idle_cfg = self._idle_reaper_config(cfg)
                review_sec = idle_cfg.get("review_sec", 300.0)
                if not idle_cfg.get("enabled", False):
                    time.sleep(review_sec)
                    continue
                now = time.time()
                for sid, s in list(self.sessions.items()):
                    if not getattr(s, "alive", False):
                        continue
                    if self._should_keep_session(sid, s, cfg, idle_cfg):
                        continue
                    if idle_cfg.get("close_ai_only", True) and not self._session_is_ai(s.cmd):
                        continue
                    if self._bridge_session_busy(sid):
                        continue
                    state = getattr(s, "_idle_reap_state", "")
                    if state == "summarizing":
                        if getattr(s, "_last_user_activity_time", 0) > getattr(s, "_idle_summary_requested_at", 0):
                            s._idle_reap_state = ""
                            s._idle_summary_requested_at = 0.0
                            s._idle_close_after = 0.0
                            _dlog("idle", f"cancel summary sid={sid} reason=user_input")
                            continue
                        if now >= getattr(s, "_idle_close_after", 0):
                            try:
                                summary_path = self._capture_session_summary(sid, s, idle_cfg)
                                _dlog("idle", f"closing sid={sid} summary={summary_path}")
                                idle_seconds = int(now - getattr(
                                    s, "_last_user_activity_time",
                                    getattr(s, "_last_activity_time", now),
                                ))
                                self.close_session(
                                    sid,
                                    reason="idle_reaper",
                                    handoff=True,
                                    summary_path=summary_path,
                                    idle_seconds=idle_seconds,
                                )
                            except Exception as e:
                                _dlog("idle", f"close failed sid={sid}: {e}")
                        continue
                    idle_for = now - getattr(s, "_last_user_activity_time", getattr(s, "_last_activity_time", now))
                    if idle_for < idle_cfg.get("idle_sec", 1800.0):
                        continue
                    label = getattr(s, "_custom_label", None) or sid
                    s._idle_reap_state = "summarizing"
                    s._idle_summary_requested_at = now
                    s._idle_close_after = now + idle_cfg.get("summary_grace_sec", 120.0)
                    _dlog("idle", f"summary request sid={sid} idle_sec={int(idle_for)}")
                    s.write(self._idle_summary_prompt(label, int(idle_for), idle_cfg) + "\r", user_activity=False)
                time.sleep(review_sec)

        threading.Thread(target=_loop, daemon=True).start()

    _CODEX_ROLLOUT_RE = re.compile(r"rollout-.*?-([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-"
                                   r"[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\.jsonl$")

    _CONFIG_DIR_ENV = {"codex": "CODEX_HOME", "claude": "CLAUDE_CONFIG_DIR"}

    @staticmethod
    def _provider_config_dir(provider: str, ref) -> str:
        """provider＋account ref → 那個帳號的 config 目錄（''＝沒 pin profile）。"""
        if not ref:
            return ""
        try:
            env = ACCOUNT_MANAGER.env_for(provider, ref) or {}
        except Exception:
            return ""
        return env.get("CODEX_HOME") or env.get("CLAUDE_CONFIG_DIR") or ""

    def _live_config_dir(self, s, provider: str) -> str:
        """這個分頁**實際正在用**的 provider config 目錄。

        `account_refs` 不夠可靠：reattach 時它是從 tmux 的 `SF_ACCOUNT_<P>`
        marker 還原的，而那個 marker 只在建立分頁時「有 ref 才寫」。實測有分頁
        的 tmux env 帶著 `CODEX_HOME=<profile>`、卻沒有 marker，於是還原後
        account_refs 是 None——ShellFrame 以為它沒 pin 帳號，解析就回頭去找全域
        路徑，而那個 process 的 rollout 根本不在全域樹裡。

        所以優先讀 provider 自己的環境變數：那是跑起來的 CLI 真正吃的值，也是
        rollout／transcript 實際寫進去的目錄。讀不到才退回 account_refs 的對應。
        每個分頁只問一次 tmux，之後掛在 session 物件上。status monitor 每輪都會
        呼叫這支，而這台機器上光是既有的 capture-pane 就已經會逾時——再加一個
        週期性的 subprocess 進那條路徑，等於拿終端的流暢度去換一個不會變的值。
        帳號切換走 _restart_session_for_account，那會建一個新的 Session 物件，
        快取跟著舊物件一起消失，所以不需要額外的失效機制。
        """
        env_key = self._CONFIG_DIR_ENV.get(provider)
        if not env_key:
            return ""
        cached = getattr(s, "_config_dir_cache", None)
        if cached and cached[0] == provider:
            return cached[1]
        value = ""
        tmux_name = getattr(s, "_tmux_name", None)
        if tmux_name and not IS_WIN:
            value = (_tmux_get_env(tmux_name, env_key) or "").strip()
            if value and not os.path.isdir(value):
                value = ""
        if not value and provider == "claude" and tmux_name and not IS_WIN:
            home = _claude_dir_for_live_pids(self._pane_pids(s),
                                             getattr(s, "session_id", "") or "")
            if home and not _same_dir(home, os.path.expanduser("~/.claude")):
                value = home
        if not value:
            value = self._provider_config_dir(
                provider, (getattr(s, "account_refs", {}) or {}).get(provider))
        try:
            s._config_dir_cache = (provider, value)
        except Exception:
            _swallow("_live_config_dir:cache")
        return value

    def _note_pi_tabs(self):
        """Tell agent_status which session id each live pi tab owns: two pi tabs in one cwd are told
        apart by it (pi_tabs), and a tab that closed must stop keeping its file away from the others.
        The whole live set is passed every time, so a stale entry cannot survive a closed tab. Each entry
        carries the tab's folder: two tabs in one folder follow no `/new` (pi_tabs)."""
        owned = {}
        for sid, s in list((getattr(self, "sessions", None) or {}).items()):
            cmd = getattr(s, "cmd", "")
            if _session_provider(cmd) == "pi":
                owned[getattr(s, "_tmux_name", None) or sid] = {
                    "id": getattr(s, "pi_session_id", "") or "",
                    "cwd": launch_cmd.launch_cwd(cmd, getattr(s, "cwd", "~")) or getattr(s, "cwd", "~")}
        pi_tabs.note_tabs(owned)

    def _worker_ctx(self, sid: str, s) -> dict:
        """這個分頁的解析 context——狀態、模型、transcript 全部吃同一份。

        以前每個呼叫點各自拼一份 dict，而且都少了帳號身分：多帳號是靠 provider
        的 config 目錄做的（codex→CODEX_HOME、claude→CLAUDE_CONFIG_DIR），
        transcript 與 config 都寫在那個目錄底下。少了它，解析會回頭去讀全域路徑
        ——切過帳號的分頁因此讀到別的帳號，甚至別的分頁的對話。

        `config_dir` 空字串＝這個分頁沒有 pin profile，用 provider 的預設位置。
        """
        provider = _session_provider(getattr(s, "cmd", ""))
        self._note_pi_tabs()
        config_dir = ""
        try:
            config_dir = self._live_config_dir(s, provider)
        except Exception:
            _swallow(f"_worker_ctx:{sid}")
        return {
            "cmd": getattr(s, "cmd", ""),
            "cwd": launch_cmd.launch_cwd(getattr(s, "cmd", ""), getattr(s, "cwd", "~")) or getattr(s, "cwd", "~"),
            "tmux_name": getattr(s, "_tmux_name", None),
            "sid": sid,
            "session_id": getattr(s, "session_id", None),
            "transcript_hint": getattr(s, "_hook_transcript_path", None),
            "codex_session_id": getattr(s, "_codex_sid", "") or "",
            "cursor_session_id": getattr(s, "cursor_session_id", "") or "",
            "config_dir": config_dir,
        }

    def _codex_session_id(self, sid: str, s) -> str:
        """這個 codex 分頁對應的 rollout session uuid（'' = 認不出來）。

        macOS／Linux 走 agent_status.resolve_transcript：codex 會一直持有
        rollout 的 fd，lsof 直接命中，最準。
        Windows 兩者都沒有（沒 lsof、沒 tmux pane），agent_status 的 fallback
        是「全域最新的一份 rollout」——多個 codex 分頁會全部指到同一份。這裡
        改用時序＋認領：取「這個分頁 spawn 之後才建立、且還沒被別的分頁認領」
        的最早一份。認領表就是各 session 已經記住的 id。
        """
        try:
            cached = getattr(s, "_codex_sid", "")
            if cached:
                return cached
            ctx = self._worker_ctx(sid, s)
            path = ""
            try:
                path = agent_status.resolve_transcript(ctx) or ""
            except Exception:
                path = ""
            if IS_WIN or not path:
                taken = {getattr(o, "_codex_sid", "") for k, o in list(self.sessions.items())
                         if k != sid}
                spawn = float(getattr(s, "_spawn_ts", 0.0) or 0.0)
                best = None
                for f in glob.glob(os.path.join(
                        agent_status.codex_sessions_root(ctx),
                        "*", "*", "*", "rollout-*.jsonl")):
                    m = self._CODEX_ROLLOUT_RE.search(f)
                    if not m or m.group(1) in taken:
                        continue
                    try:
                        born = os.path.getmtime(f)
                    except OSError:
                        continue
                    if born < spawn - 5:
                        continue
                    if best is None or born < best[0]:
                        best = (born, m.group(1))
                if best:
                    s._codex_sid = best[1]
                    return best[1]
                return ""
            m = self._CODEX_ROLLOUT_RE.search(path)
            if m:
                s._codex_sid = m.group(1)
                return m.group(1)
        except Exception:
            _swallow(f"_codex_session_id:{sid}")
        return ""

    @staticmethod
    def _codex_rollout_exists(csid: str, sessions_root: str = "") -> bool:
        """這個 codex session uuid 在磁碟上還找得到 rollout 嗎。

        sessions_root 空＝全域預設位置。帳號 profile 的 rollout 不在全域樹裡，
        少了這個參數，切過帳號的分頁重開機時一律判定「檔不在」→ 不 resume →
        對話看起來憑空消失。
        """
        if not csid:
            return False
        root = sessions_root or os.path.expanduser("~/.codex/sessions")
        try:
            return bool(glob.glob(os.path.join(
                root, "*", "*", "*", f"rollout-*-{csid}.jsonl")))
        except Exception:
            return False

    @staticmethod
    def _claude_transcript_exists(csid: str) -> bool:
        """這個 session uuid 在磁碟上還找得到 transcript 嗎。

        不看 manifest 存的 `transcript_path`——那是 hook 回報**當時**的路徑，
        `/clear` 之後就換檔了（重開機演練時，14 個分頁裡有 5 個是這種：uuid
        還在、舊路徑已消失）。uuid 才是 `--resume` 真正吃的東西，直接在
        ~/.claude/projects 底下找它，不必猜 cwd slug。"""
        if not csid:
            return False
        try:
            import glob as _glob
            roots = [
                os.path.expanduser("~/.claude/projects"),
                os.path.join(str(CONFIG_DIR), "account-profiles", "*", "*", "projects"),
            ]
            for root in roots:
                if _glob.glob(os.path.join(root, "*", f"{csid}.jsonl")):
                    return True
            return False
        except Exception:
            return False

    @staticmethod
    def _cmd_with_resume(cmd: str, csid: str) -> str:
        """把 claude 分頁的啟動指令換成 `--resume <當前 session uuid>`。

        機器重新開機後 tmux server 不在了，分頁得重新 spawn。manifest 存的 cmd
        是「當初怎麼開的」——沒有 --resume 就是開一個**全新對話**，所有分頁的
        上下文一次丟光。就算 cmd 裡本來就有 --resume，那個 uuid 也是**啟動當時**
        的：`/clear` 會輪替 uuid、resume 也常 fork 出新檔（實例：某分頁 cmd 裡是
        八月的 uuid，當前其實已經是另一個）。所以一律以 hook 回報、落地在
        manifest 的 uuid 為準，並把舊的 --resume / --session-id 拿掉。

        只處理 claude、grok 與 cursor；codex／agy／一般 shell 各有自己的續接方式，不碰。
        `cd … &&`、`env …`、`VAR=…` 這類前綴原樣保留，只改後面真正的 CLI（見
        launch_cmd：以前拿 `cd` 當執行檔，指令原封不動重開，分頁當場死掉）。
        """
        if not cmd or not csid:
            return cmd
        prefix, rest = launch_cmd.split_prefix(cmd)
        if prefix:
            new = Api._cmd_with_resume(rest, csid)
            return cmd if new == rest else f"{prefix} {new}"
        wrapped = launch_cmd.wrapped_resume(cmd, lambda inner: Api._cmd_with_resume(inner, csid))
        if wrapped is not None:
            return wrapped
        try:
            tokens = shlex.split(cmd.replace("\\", "/") if IS_WIN else cmd)
        except ValueError:
            return cmd
        if not tokens:
            return cmd
        if agent_cursor.is_cursor_cmd(cmd):
            return agent_cursor.cmd_with_resume(cmd, csid)
        exe = tokens[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
        exe = exe[:-4] if exe.endswith((".cmd", ".bat", ".exe")) else exe
        if exe.startswith("sf-"):
            for part in exe.split("-")[1:]:
                if part in ("claude", "codex", "grok"):
                    exe = part
                    break

        if exe == "claude":
            out = launch_cmd.claude_resume(tokens, csid)
            return shlex.join(out) if out else cmd

        if exe == "grok":
            return agent_grok.cmd_with_resume(cmd, csid)

        if exe == "codex":
            rest = tokens[1:]
            if rest and rest[0] == "resume":
                rest = rest[1:]
                if rest and not rest[0].startswith("-"):
                    rest = rest[1:]
                rest = [t for t in rest if t != "--last"]
            return shlex.join([tokens[0], "resume", csid, *rest])

        return cmd

    @staticmethod
    def _restore_transcript_hint(session, entry: dict):
        """把 manifest 存下來的 transcript hint 接回 Session。

        少了這一步，重啟後的分頁只剩 cmd 裡的 --resume uuid 可推——那是「啟動
        時那一份」，不是「現在在寫的那一份」（/clear 會輪替 uuid，resume 也常
        fork 出新檔），模型 badge 會停在舊檔最後一筆的模型。路徑不存在就不接，
        讓偵測照原本的優先序往下走。"""
        try:
            tp = str(entry.get("transcript_path") or "").strip()
            if tp and os.path.exists(tp):
                session._hook_transcript_path = tp
            csid = str(entry.get("claude_session_id") or "").strip()
            if csid and not getattr(session, "session_id", None):
                session.session_id = csid
            if entry.get("cursor_session_id"):
                session.cursor_session_id = str(entry["cursor_session_id"]).strip()
            if entry.get("pi_session_id"):
                session.pi_session_id = str(entry["pi_session_id"]).strip()
        except Exception:
            _swallow(f"restore_transcript_hint:{getattr(session, 'sid', '?')}")

    def _soft_restore_entry(self, entry: dict, cfg: dict, cols: int, rows: int,
                            default_account_refs: dict, saved_labels: dict,
                            bridge_disabled: set) -> dict | None:
        """Recreate one saved tab whose tmux session is gone: same sid, its conversation resumed
        when the transcript is there. Used by the restore after a reboot and by reconnect_session."""
        sid = entry.get("sid", "")
        cmd = _canonical_cmd(entry.get("cmd", ""))
        if not sid or not cmd or sid in self.sessions:
            return None
        if _worker_is_codex(cmd):
            csid = str(entry.get("codex_session_id") or "").strip()
            entry_refs = ACCOUNT_MANAGER.refs_with_global_fallback(
                cfg, dict(entry.get("account_refs") or {}))
            found = self._codex_rollout_exists(
                csid, agent_status.codex_sessions_root(
                    {"config_dir": self._provider_config_dir("codex",
                                                             entry_refs.get("codex"))}))
        elif _session_provider(cmd) == "grok":
            csid = (str(entry.get("grok_session_id") or "").strip()
                    or agent_grok.cmd_session_uuid(cmd) or "")
            found = agent_grok.session_exists(csid)
        elif _session_provider(cmd) == "cursor":
            csid = (str(entry.get("cursor_session_id") or "").strip()
                    or agent_cursor.cmd_session_uuid(cmd) or "")
            found = bool(csid) and agent_cursor.session_exists(csid)
        elif _session_provider(cmd) == "pi":
            # pi takes `--session-id <uuid>` back itself ("use the current directory's existing
            # session with the ID"), so there is no command to rewrite — only the id to keep.
            csid = (str(entry.get("pi_session_id") or "").strip()
                    or pi_tabs.pinned_id(cmd))
            found = bool(csid)
        else:
            csid = (str(entry.get("claude_session_id") or "").strip()
                    or _claude_session_hint([], cmd))
            found = self._claude_transcript_exists(csid)
        if csid:
            if found:
                resumed = self._cmd_with_resume(cmd, csid)
                if resumed != cmd:
                    _dlog("lifecycle", f"  {sid} 接回對話 resume {csid[:8]}")
                    cmd = resumed
            else:
                _dlog("lifecycle", f"  {sid} 有 uuid 但找不到記錄檔，開新對話")
        self._counter = max(self._counter, int(sid[1:]) if sid[1:].isdigit() else 0)
        tmux_name = entry.get("tmux_name") or None
        account_refs = dict(entry.get("account_refs") or default_account_refs)
        claude_home = ""
        if (csid and found and not _worker_is_codex(cmd)
                and _session_provider(cmd) not in ("grok", "cursor", "pi")):
            if _session_provider(cmd) != "cursor":
                home = _claude_home_of_transcript(_claude_newest_transcript(csid))
                claude_home = self._claude_home_to_keep(account_refs, home)
                if claude_home:
                    _dlog("lifecycle", f"  {sid} 對話在 {claude_home}，照原樣帶家目錄")
                elif home and not _same_dir(home, self._claude_config_dir_for(account_refs)):
                    _claude_ensure_transcript_in(
                        csid, self._claude_config_dir_for(account_refs))
        cmd = self._bots_tab_launch_cmd(sid, cmd)
        session = Session(sid, cmd, cols, rows,
                          on_data=self._output_event.set,
                          tmux_name=tmux_name,
                          account_refs=account_refs,
                          claude_home=claude_home)
        self._put_session(sid, session)
        session._bridge_enabled = bool(entry.get("bridge_enabled", sid not in bridge_disabled))
        session._slug_pending = False
        session._lifecycle_source = entry.get("lifecycle_source", "")
        self._restore_transcript_hint(session, entry)
        if _worker_is_codex(cmd) and csid:
            session._codex_sid = csid
        self._start_startup_trust_watcher(sid, session)
        label = entry.get("label") or saved_labels.get(sid)
        if label:
            session._custom_label = label
        return {"sid": sid, "cmd": cmd}

    @_ends_manifest_hold
    def restore_tmux_sessions(self, cols: int = 80, rows: int = 24) -> str:
        """Restore orphaned sessions on startup.

        Two paths:
          - tmux available: detect sf_* tmux sessions and reattach (Linux/macOS)
          - no tmux: read config.session_list and recreate as fresh PTYs.
            This is "soft persistence" — labels and command list are kept,
            but scrollback is gone. Used on Windows.
        """
        _dlog("lifecycle", f"restore_tmux_sessions called cols={cols} rows={rows}")
        if not hasattr(self, "_disconnected"):
            self._disconnected = {}
        with _CONFIG_LOCK:
            cfg = load_config()
            if ACCOUNT_MANAGER.ensure(cfg):
                save_config(cfg)
        default_account_refs = ACCOUNT_MANAGER.session_refs(cfg)
        saved_labels = cfg.get("session_labels", {})
        self._counter = max(self._counter, _highest_saved_sid(cfg))
        bridge_disabled = set(cfg.get("bridge_disabled_sessions", []))
        manifest = self._manifest_entries(cfg)
        manifest_by_sid = {str(e.get("sid")): e for e in manifest}
        manifest_by_tmux = {str(e.get("tmux_name")): e for e in manifest if e.get("tmux_name")}
        saved_order = cfg.get("session_order") or [str(e.get("sid")) for e in sorted(manifest, key=lambda x: x.get("order", 9999))]
        order_index = {sid: i for i, sid in enumerate(saved_order)}
        restored = []

        if not IS_WIN and _has_tmux():
            existing = _list_tmux_sessions()
            _dlog("lifecycle", f"  found tmux sessions: {[e['name'] for e in existing]}")
            self._counter = max(self._counter, tmux_sessions.highest_sid(e["name"] for e in existing))
            failed = []
            if existing:
                existing = sorted(
                    existing,
                    key=lambda info: order_index.get(self._resolve_tmux_sid(info, cfg), 9999),
                )
            for info in existing:
                tmux_name = info["name"]
                sid = self._resolve_tmux_sid(info, cfg)
                entry = manifest_by_sid.get(sid) or manifest_by_tmux.get(tmux_name) or {}
                cmd = _canonical_cmd(info["cmd"] or entry.get("cmd") or "bash")
                account_refs = dict(entry.get("account_refs") or {})
                for provider in account_manager.PROVIDERS:
                    found = _tmux_get_env(tmux_name, f"SF_ACCOUNT_{provider.upper()}") or default_account_refs.get(provider)
                    if provider in account_manager.FALLBACK_PROVIDERS:
                        account_refs[provider] = account_refs.get(provider) or found
                    else:
                        account_refs.setdefault(provider, found)
                if sid in self.sessions:
                    continue
                self._counter = max(self._counter, int(sid[1:]) if sid[1:].isdigit() else 0)
                try:
                    session = Session(sid, cmd, cols, rows,
                                      on_data=self._output_event.set,
                                      tmux_name=tmux_name,
                                      account_refs=account_refs)
                except Exception as e:
                    _dlog("lifecycle", f"  attach {tmux_name} failed: {e!r}")
                    failed.append(tmux_name)
                    continue
                self._put_session(sid, session)
                session._bridge_enabled = bool(entry.get("bridge_enabled", sid not in bridge_disabled))
                # 這裡**不要**關掉 _startup_trust_pending。開機／重開 app 時
                session._slug_pending = False
                session._lifecycle_source = entry.get("lifecycle_source", "")
                self._restore_transcript_hint(session, entry)
                self._start_startup_trust_watcher(sid, session)
                label = entry.get("label") or saved_labels.get(sid)
                if label:
                    session._custom_label = label
                restored.append({"sid": sid, "cmd": cmd})
            if existing:
                for entry in manifest:
                    sid = str(entry.get("sid") or "")
                    if not sid or sid in self.sessions:
                        continue
                    self._disconnected[sid] = dict(entry)
                    if sid[1:].isdigit():     # a new tab must not take a disconnected tab's sid
                        self._counter = max(self._counter, int(sid[1:]))
                if self._disconnected_entries():
                    _dlog("lifecycle", f"  disconnected (no tmux session): {sorted(self._disconnected_entries())}")
                self._persist_session_manifest(saved_order, restoring=True)
                self._retry_failed_attach(failed)
                self._sync_bridge_sessions()
                tab_delivery.resume(self)
                return json.dumps(restored)

        soft_list = manifest
        _dlog("lifecycle", f"  soft restore from config: {[s.get('sid') for s in soft_list]}")
        soft_list = sorted(soft_list, key=lambda e: order_index.get(str(e.get("sid")), e.get("order", 9999)))
        for entry in soft_list:
            sid = entry.get("sid", "")
            cmd = _canonical_cmd(entry.get("cmd", ""))
            if not sid or not cmd or sid in self.sessions:
                continue
            try:
                one = self._soft_restore_entry(entry, cfg, cols, rows, default_account_refs,
                                               saved_labels, bridge_disabled)
            except Exception as e:
                _dlog("lifecycle", f"  soft restore failed for {sid}: {e}")
                if sid:     # kept as disconnected: the next persist must not drop it
                    self._disconnected[str(sid)] = dict(entry)
                continue
            if one:
                restored.append(one)
                self._disconnected.pop(sid, None)
        if restored:
            self._persist_session_manifest(saved_order, restoring=True)
        self._sync_bridge_sessions()
        tab_delivery.resume(self)
        return json.dumps(restored)

    def _start_output_pusher(self):
        """Tab output to the page, the bridges and Frame Link, in loops that cannot stop one
        another, with a watchdog: output_pump.py."""
        if self._pusher_started:
            return
        self._pusher_started = True

        def repaint():
            s = self.sessions.get(self._active_sid or "")
            if s is not None and getattr(s, "_tmux_name", None):
                tmux_sessions.refresh_client(_tmux_bin(), s._tmux_name, s.child_pid)
            self._output_event.set()

        self._output_pump = output_pump.OutputPump(self, _dlog, _swallow, repaint=repaint,
                                                   fault_file=sf_trail.fault_file)
        self._output_pump.start()

    _HOOK_TTL = 1800.0
    _HOOK_EVENTS = ("UserPromptSubmit", "PreToolUse", "Stop", "Notification", "StopFailure", "SessionStart")
    _CLAUDE_SETTINGS_PATH = Path.home() / ".claude" / "settings.json"

    def get_config(self) -> str:
        return json.dumps(load_config())

    @staticmethod
    def _preset_variant(name: str, title: str) -> str:
        """同一支 CLI 底下這個 preset 的區別字（''＝這是預設的那個）。

        「Claude (家用地端)」在「Claude Code」這一組裡的區別字是「家用地端」：
        把組名的字拿掉、括號與標點剝掉，剩下的就是它跟同組其他成員的差異。
        """
        rest = (name or "").strip()
        for word in (title or "").split():
            rest = re.sub(re.escape(word), "", rest, flags=re.I)
        rest = rest.strip(" ()[]（）【】·-—_/、,，:：")
        return rest.strip()

    def preset_groups(self) -> str:
        """新增分頁對話框用的 preset 分組。

        同一支 CLI 的幾個啟動器（雲端／地端閘門／帶不同旗標）在平面清單裡只差
        一個括號，讀起來像同一個東西出現兩次。按 CLI 收成一組，區別字放在組裡，
        那才看得出是「同一支的兩種接法」。

        分組用的是 `_session_provider`——跟狀態、模型、帳號判斷同一支分類器，
        分頁與 preset 因此不會各有一套說法。認不出 CLI 的（bash 之類）各自
        獨立一組，前端會畫成單獨一列。順序沿用 config 裡的順序，組的位置就是它
        第一個成員的位置，所以既有的清單不會被重排。
        """
        try:
            labels = usage_probe.provider_labels()
        except Exception:
            labels = {}
        groups, index = [], {}
        for preset in (load_config().get("presets") or []):
            name = str(preset.get("name") or "")
            cmd = str(preset.get("cmd") or "")
            kind = _session_provider(cmd)
            key = kind if kind != "other" else f"solo:{name}"
            if key not in index:
                index[key] = len(groups)
                groups.append({
                    "provider": "" if kind == "other" else kind,
                    "title": labels.get(kind) or name,
                    "items": [],
                })
            group = groups[index[key]]
            group["items"].append({
                "name": name,
                "cmd": cmd,
                "icon": preset.get("icon") or "",
                "variant": self._preset_variant(name, group["title"]),
            })
        return json.dumps(groups, ensure_ascii=False)

    def get_saved_bridge(self) -> str:
        """Return saved bridge config (for restoring on startup)."""
        cfg = load_config()
        bridge = cfg.get("bridge")
        if bridge:
            # Mask token for display (show last 6 chars)
            masked = bridge.copy()
            t = masked.get("bot_token", "")
            masked["bot_token_masked"] = "..." + t[-6:] if len(t) > 6 else t
            return json.dumps(masked)
        return json.dumps(None)

    def get_saved_line_bridge(self) -> str:
        """Return saved LINE bridge config with secrets masked for display."""
        cfg = load_config()
        line_cfg = cfg.get("line_bridge")
        if not line_cfg:
            return json.dumps(None)
        masked = line_cfg.copy()
        token = masked.get("channel_access_token", "")
        secret = masked.get("channel_secret", "")
        forward_secret = masked.get("forward_secret", "")
        masked["channel_access_token_masked"] = "..." + token[-6:] if len(token) > 6 else token
        masked["channel_secret_masked"] = "..." + secret[-6:] if len(secret) > 6 else secret
        masked["forward_secret_masked"] = "..." + forward_secret[-6:] if len(forward_secret) > 6 else forward_secret
        return json.dumps(masked)

    def save_preset(self, name: str, cmd: str, icon: str) -> str:
        cmd = _normalize_dashes(cmd)
        with _CONFIG_LOCK:
            cfg = load_config()
            for p in cfg["presets"]:
                if p["name"] == name:
                    p["cmd"] = cmd
                    p["icon"] = icon
                    save_config(cfg)
                    return json.dumps(cfg)
            cfg["presets"].append({"name": name, "cmd": cmd, "icon": icon})
            save_config(cfg)
        return json.dumps(cfg)

    def save_settings(self, settings_json: str) -> str:
        with _CONFIG_LOCK:
            cfg = load_config()
            old_hotkey = (cfg.get("settings", {}) or {}).get("global_hotkey_enabled", True)
            cfg["settings"] = json.loads(settings_json)
            save_config(cfg)
        self._ops_sync()
        self._even_sync()
        self._voice_control_sync()
        self._voice_mode_sync()
        self._team_skills_sync()
        # don't need to restart for the setting to take effect.
        new_hotkey = cfg["settings"].get("global_hotkey_enabled", True)
        if old_hotkey != new_hotkey:
            try:
                _register_global_hotkey()
            except Exception:
                _swallow("Api.save_settings:2626")
        return json.dumps(cfg)

    def save_idle_reaper(self, idle_json: str) -> str:
        with _CONFIG_LOCK:
            cfg = load_config()
            _ensure_idle_reaper_defaults(cfg)
            current = cfg.get("idle_reaper", {}) or {}
            incoming = json.loads(idle_json) if idle_json else {}

            def _bool(key: str, default: bool) -> bool:
                value = incoming.get(key, default)
                return bool(value)

            def _seconds(key: str, default: float, minimum: float) -> int:
                try:
                    value = float(incoming.get(key, default))
                except (TypeError, ValueError):
                    value = default
                return int(max(minimum, value))

            current["enabled"] = _bool("enabled", current.get("enabled", False))
            current["idle_sec"] = _seconds("idle_sec", current.get("idle_sec", 1800), 30)
            current["summary_grace_sec"] = _seconds(
                "summary_grace_sec",
                current.get("summary_grace_sec", 120),
                10,
            )
            cfg["idle_reaper"] = current
            save_config(cfg)
        return json.dumps(cfg)

    def delete_preset(self, name: str) -> str:
        with _CONFIG_LOCK:
            cfg = load_config()
            cfg["presets"] = [p for p in cfg["presets"] if p["name"] != name]
            save_config(cfg)
        return json.dumps(cfg)

    def reorder_presets(self, order_json: str) -> str:
        """Reorder presets by name list. E.g. ["Bash","Claude Code","Codex"]."""
        with _CONFIG_LOCK:
            cfg = load_config()
            order = json.loads(order_json) if order_json else []
            by_name = {p["name"]: p for p in cfg.get("presets", [])}
            reordered = [by_name[n] for n in order if n in by_name]
            seen = set(order)
            for p in cfg.get("presets", []):
                if p["name"] not in seen:
                    reordered.append(p)
            cfg["presets"] = reordered
            save_config(cfg)
        return json.dumps(cfg)

    def list_sessions(self) -> str:
        """Active sessions (for reconnect after page reload), in the saved tab order: the page adopts
        this order a few seconds after a drag, so the dict's own order used to put a dragged tab back."""
        result = []
        gone = self._disconnected_entries()
        for sid in self._ordered_sids(include_disconnected=bool(gone)):
            s = self.sessions.get(sid)
            lost = s is not None and bool(getattr(s, "_tmux_gone", False))
            ended = s is not None and getattr(s, "_ended", False) and not s.alive
            if s is not None and (s.alive or lost) and not ended:
                result.append({"sid": sid, "cmd": s.cmd, "alive": bool(s.alive),
                               "bridge_enabled": getattr(s, '_bridge_enabled', True),
                               "provider": _session_provider(s.cmd),
                               "label": getattr(s, '_custom_label', None),
                               **({"disconnected": True} if lost else {})})
            elif s is None and sid in gone:
                e = gone[sid]
                result.append({"sid": sid, "cmd": e.get("cmd") or "", "alive": False, "disconnected": True,
                               "bridge_enabled": bool(e.get("bridge_enabled", True)),
                               "provider": _session_provider(e.get("cmd") or ""), "label": e.get("label")})
        return json.dumps(result)

    _SID_LOCK = threading.Lock()

    def _next_sid(self) -> str:
        """Hand out the next tab id. new_session is called from pywebview's per-call
        threads, the sfctl watcher and the bridges at once; an unlocked
        ``self._counter += 1`` can give two tabs the same sid."""
        with self._SID_LOCK:
            self._counter += 1
            return f"s{self._counter}"

    def new_session(self, cmd: str, cols: int, rows: int, source: str = "manual",
                    handoff: bool = False, inherit_accounts: bool = True) -> str:
        """`handoff` is accepted and ignored: notes to the main tab when a tab opens or closes
        were retired with the delegation settings, and callers and older sfctl scripts still pass it."""
        cmd = _canonical_cmd(cmd)
        with _CONFIG_LOCK:
            cfg = load_config()
            if ACCOUNT_MANAGER.ensure(cfg):
                save_config(cfg)
        account_refs = ACCOUNT_MANAGER.session_refs(cfg) if inherit_accounts else {
            provider: None for provider in account_manager.PROVIDERS
        }
        sid = self._next_sid()
        _dlog("lifecycle", f"new_session sid={sid} cmd={cmd!r} cols={cols} rows={rows} source={source!r}")
        def _drop_stale_binding(current):
            old = _drop_tab_binding(current, sid)
            if old is not None:
                _dlog("bots", f"new tab {sid}: dropped a stale bot binding to {old!r}")
        update_config(_drop_stale_binding)
        session = Session(sid, cmd, cols, rows, on_data=self._output_event.set,
                          account_refs=account_refs)
        session._lifecycle_source = source or ""
        self._put_session(sid, session)
        def _remember_account_refs(current):
            accounts = current.setdefault("accounts", account_manager._empty_accounts())
            accounts.setdefault("sessions", {})[sid] = dict(account_refs)
        update_config(_remember_account_refs)
        self._start_startup_trust_watcher(sid, session)
        session._bridge_enabled = True
        self._save_soft_session(sid, cmd)
        self._persist_session_manifest()
        if self.bridge:
            label = cmd.split()[0] if cmd else sid
            self.bridge.register_session(
                sid, label,
                lambda text, _s=session: _s.write(text),
                peek_fn=lambda _s=session: bytes(_s._recent).decode('utf-8', errors='replace'),
                prepare_fn=lambda _s=session: self._prepare_pane_for_input(_s),
                cmd=cmd,
                cols=session.cols, rows=session.rows,
            )
            self.bridge.refresh_commands()
        if self.line_bridge:
            label = cmd.split()[0] if cmd else sid
            self.line_bridge.register_session(
                sid, label,
                lambda text, _s=session: _s.write(text),
                peek_fn=lambda _s=session: bytes(_s._recent).decode('utf-8', errors='replace'),
            )

        # Nudge the UI to reconcile immediately (don't wait for 1.5s bridge poll).
        self._plugin_dispatch_session_open(sid, cmd.split()[0] if cmd else sid)
        self._notify_ui_sessions_changed()
        return sid

    def _notify_ui_sessions_changed(self):
        """Ping the web UI to re-sync session list. Safe no-op if window not ready."""
        try:
            if self._window:
                self._window.evaluate_js('window._syncSessionsFromBackend && window._syncSessionsFromBackend()')
        except Exception:
            _swallow("Api._notify_ui_sessions_changed:2751")

    def _should_inject_init(self, cmd: str) -> bool:
        """Whether a tab's command is an AI CLI (its turns arm completion notices; a shell,
        an editor or a REPL does not). The name is from the retired first-message init
        prompt; a preset's "inject_init" field still decides it.

        Logic:
        1. If the preset has an explicit "inject_init" field, honour it.
        2. Otherwise, check if the base command name (or any arg) matches AI_CLI_TOOLS.
           This handles direct invocations (claude, codex) and wrapper forms
           (npx claude, bunx codex, /usr/local/bin/claude --model opus).
        """
        cfg = load_config()
        for preset in cfg.get("presets", []):
            if preset.get("cmd", "").strip() == cmd.strip():
                override = preset.get("inject_init")
                if override is not None:
                    return bool(override)

        # Fall back to whitelist heuristic: scan all tokens in the command
        tokens = shlex.split(cmd) if cmd else []
        for token in tokens:
            base = Path(token).stem
            if base in AI_CLI_TOOLS:
                return True
        return False

    # A leaf lock, held only to compare the object under a tab id and pop it or put one there (and, with a put, drop
    # the id's last known state, a dict entry): never across any I/O (config writes, kill, tmux, bridges) and never
    # while taking another lock, so it cannot wait on _CONFIG_LOCK or _SID_LOCK and nothing can wait on it for long.
    # A thread holding either of those may take it.
    _SESSIONS_LOCK = threading.Lock()

    def _put_session(self, sid: str, session, expect=None) -> bool:
        """Put a Session under a tab id: every place that does (a new tab, a restore, a reconnect, a relaunch) goes
        through here. With `expect` (a relaunch) only while that very object is still the one under the id: a tab
        closed or removed meanwhile gets nothing back, and False is returned. The id's last known state goes with
        the old program, and when the new one vanishes in its first tmux_watch.FRESH_S seconds the watch takes no
        state as its own (the old program's last hook can still come in): it is judged as unknown (kept and marked
        disconnected), never by the state of the program it replaces."""
        with self._SESSIONS_LOCK:
            if expect is not None and self.sessions.get(sid) is not expect:
                return False
            session._put_at = time.monotonic()    # a program that vanishes in its first tmux_watch.FRESH_S: no known state
            self.sessions[sid] = session
            self._last_states().pop(sid, None)
            hooks = getattr(self, "_hook_events", None)
            if hooks is not None:
                hooks.pop(sid, None)
            cache = getattr(self, "_status_cache", None)
            if cache is not None:
                cache.pop(sid, None)
        return True

    def _mark_relaunching(self, sid: str):
        """A relaunch starts: the object under this id is marked under _SESSIONS_LOCK, so from here on the tmux
        watch neither judges it ended nor takes it out, until the relaunch has put its new Session there or
        given up (the relaunch clears the mark when it fails). Returns that object, or None (no such tab);
        raises ValueError when that object is already being relaunched."""
        already = False
        with self._SESSIONS_LOCK:
            s = self.sessions.get(sid)
            if s is not None:
                if getattr(s, "_relaunching", False):
                    already = True
                else:
                    s._relaunching = True
        if already:
            raise ValueError(sf_lang.ui("This tab is already being relaunched",
                                        "這個分頁正在重啟中"))
        return s

    def _forget_session(self, sid: str, expect=None):
        """Take a tab out of the app: its bridge slots, its Session object, what is kept per tab id, and (when
        it was open) its rows in the config. Returns the Session or None. It kills nothing and starts no bot
        flow: `close_session` kills after it, and the tmux watch calls it for a tab whose program already
        ended. Removing an id raises the high-water mark so the id is never handed out again.

        `expect` (the tmux watch): only when that very object is still the one under this id and no relaunch has
        started on it. A relaunch puts a new Session under the same id; the watch's verdict on the old one must not
        take the new one, nor its config rows."""
        s = self._take_session(sid, expect)
        if s:
            self._drop_session_rows(sid)
        return s

    def _take_session(self, sid: str, expect=None):
        """The in-memory half of _forget_session: pop the Session (compared with `expect` under _SESSIONS_LOCK),
        then drop its bridge slots and per-id status entries. None, touching nothing, when `expect` is no longer
        the object under this id or a relaunch has started on it. Once popped, the object always comes back: a
        bridge that fails to let go is logged, so the caller can still kill the program."""
        with self._SESSIONS_LOCK:
            s = self.sessions.get(sid)
            if expect is not None and (s is not expect or getattr(s, "_relaunching", False)):
                return None
            self.sessions.pop(sid, None)
        try:
            if self.bridge:
                self.bridge.unregister_session(sid)
                self.bridge.refresh_commands()
        except Exception:
            _swallow(f"take_session:bridge {sid}")
        try:
            if self.line_bridge:
                self.line_bridge.unregister_session(sid)
        except Exception:
            _swallow(f"take_session:line_bridge {sid}")
        tracker = getattr(self, "_status_tracker", None)
        for table in (getattr(tracker, "_path_cache", {}), getattr(tracker, "_last", {}), getattr(tracker, "_detail", {}),
                      getattr(tracker, "_spoke", {}), getattr(tracker, "_worked", {}), getattr(tracker, "_pmark", {}), getattr(tracker, "_last_result", {}),
                      getattr(self, "_hook_events", {}), getattr(self, "_status_cache", {}),
                      getattr(sys.modules.get("bridge_home"), "_red", {})):
            table.pop(sid, None)
        return s

    def _drop_session_rows(self, sid: str):
        """The config half of _forget_session, for a tab already taken out: its label, soft-restore entry, account
        row and bot binding go, and the id's high-water mark goes up."""
        self._plugin_dispatch_session_close(sid)
        with _CONFIG_LOCK:
            cfg = load_config()
            labels = cfg.get("session_labels", {})
            if sid in labels:
                del labels[sid]
                cfg["session_labels"] = labels
                save_config(cfg)
        self._drop_soft_session(sid)
        def _drop_account_ref(current):
            accounts = current.get("accounts") or {}
            sessions = accounts.get("sessions") or {}
            if sid in sessions:
                sessions.pop(sid, None)
                accounts["sessions"] = sessions
                current["accounts"] = accounts
            _drop_tab_binding(current, sid)   # a closed tab's binding dies with it
            _raise_sid_floor(current, sid)
        update_config(_drop_account_ref)

    def close_session(
        self,
        sid: str,
        reason: str = "manual",
        handoff: bool = False,
        summary_path: str = "",
        idle_seconds: int | None = None,
    ):
        """`handoff`, `summary_path` and `idle_seconds` are accepted and ignored: they made the
        note to the main tab, retired with the delegation settings; callers still pass them."""
        _dlog("lifecycle", f"close_session sid={sid} reason={reason!r}")
        if self._bots_divert_close(sid, reason):
            return
        gone = self._disconnected.pop(sid, None) if hasattr(self, "_disconnected") else None
        s = self._take_session(sid)
        if s:
            try:
                self._drop_session_rows(sid)
            except Exception:     # a config that cannot be written: the tab is out of the app, so its program must die too
                _swallow(f"close_session:rows {sid}")
            s.kill()
            self._persist_session_manifest()
        elif gone is not None:
            def _drop_label(current):
                labels = current.get("session_labels") or {}
                if sid in labels:
                    labels.pop(sid, None)
                    current["session_labels"] = labels
                _raise_sid_floor(current, sid)
            update_config(_drop_label)
            self._persist_session_manifest()
        self._notify_ui_sessions_changed()

    def reconnect_session(self, sid: str, cols: int = 120, rows: int = 30) -> str:
        """Bring a disconnected tab back: same sid, its conversation resumed.

        A tab restored without its tmux session is recreated from its saved manifest entry (the
        reboot path, one tab); a tab whose tmux session died while the app ran goes through
        relaunch_session (restart its CLI under the same sid, --resume)."""
        try:
            if sid in self.sessions:
                return self.relaunch_session(sid)
            entry = getattr(self, "_disconnected", {}).get(sid)
            if not entry:
                return json.dumps({"success": False, "message": sf_lang.ui(
                    "This tab does not exist or is closed", "此 tab 不存在或已關閉")}, ensure_ascii=False)
            with _CONFIG_LOCK:
                cfg = load_config()
            one = self._soft_restore_entry(
                entry, cfg, cols, rows, ACCOUNT_MANAGER.session_refs(cfg),
                cfg.get("session_labels", {}) or {}, set(cfg.get("bridge_disabled_sessions", []) or []))
            if not one:
                raise RuntimeError("could not recreate the tab")
            self._disconnected.pop(sid, None)
            self._persist_session_manifest()
            self._sync_bridge_sessions()
            self._notify_ui_sessions_changed()
            new = self.sessions.get(sid)
            m = re.search(r"(?:--resume[ =]|\bresume\s+)([0-9A-Za-z-]{8,})", getattr(new, "cmd", "") or "")
            label = getattr(new, "_custom_label", None) or sid
            return json.dumps({"success": True, "sid": sid, "resumed": m.group(1) if m else "",
                               "message": sf_lang.ui(f"Reconnected \"{label}\"", f"已重新連上「{label}」")},
                              ensure_ascii=False)
        except Exception as e:
            _dlog("lifecycle", f"reconnect {sid} failed: {e!r}")
            return json.dumps({"success": False, "message": str(e)}, ensure_ascii=False)

    import re as _re
    _ANSI_RE = _re.compile(r'\x1b\[[^A-Za-z]*[A-Za-z]|\x1b\][^\x07]*\x07|\x1b[()][A-Z0-9]|\x1b.|\x07')
    # bare-prompt alternative, so a freshly opened Claude tab never registered as
    _AI_READY_RE = _re.compile(
        r'[>›❯]\s*$'
        r'|^\s*[>›]\s+\S'
        r'|^\s*Tip:'
        r'|model:\s+\S'
        r'|claude\.ai'
        r'|What can I help'
        , _re.MULTILINE
    )
    _STARTUP_TRUST_RE = _re.compile(
        r'(Quick safety check|Is this a project you trust|Do you trust (?:the )?(?:files|project|folder))'
        r'[\s\S]{0,800}'
        r'(?:1[.)]\s*)?Yes,\s*I\s*trust\s*this\s*folder',
        _re.IGNORECASE,
    )

    def _start_startup_trust_watcher(self, sid: str, s: Session):
        if not getattr(s, '_startup_trust_pending', False):
            return

        def _watch():
            while getattr(s, 'alive', False) and getattr(s, '_startup_trust_pending', False):
                self._auto_accept_startup_trust_prompt(sid, s)
                if not getattr(s, '_startup_trust_pending', False):
                    break
                if time.monotonic() > getattr(s, '_startup_trust_deadline', 0):
                    s._startup_trust_pending = False
                    break
                time.sleep(0.15)

        threading.Thread(target=_watch, daemon=True).start()

    def _startup_trust_tail(self, s: Session) -> str:
        parts = []
        with s.lock:
            recent = bytes(s._recent).decode('utf-8', errors='replace')
        if recent:
            parts.append(recent)
        tmux_name = getattr(s, '_tmux_name', None)
        if tmux_name:
            try:
                r = subprocess.run(
                    ["tmux", "capture-pane", "-p", "-J", "-t", tmux_sessions.pane_target(tmux_name), "-S", "-80"],
                    capture_output=True, text=True, timeout=1,
                )
                if r.returncode == 0 and r.stdout:
                    parts.append(r.stdout)
            except Exception:
                _swallow("Api._startup_trust_tail:2894")
        return "\n".join(parts)[-4000:]

    def _startup_trust_screen(self, s: Session) -> str:
        """**當前畫面**（單一幀），拿來判斷游標在哪一行、以及對話框答掉了沒。

        跟 `_startup_trust_tail` 的差別是這裡不接 ring buffer：ring buffer 是
        TUI 逐幀重繪的原始位元組，同一個對話框會疊很多份殘影，用來算游標位置
        會跨幀配對出反方向（見 `_trust_dialog_nav`）。偵測要靈敏所以用 tail，
        **按鍵前的定位一律用這個**。沒有 tmux（Windows）時才退回 ring buffer。
        """
        tmux_name = getattr(s, '_tmux_name', None)
        if tmux_name:
            try:
                r = subprocess.run(
                    ["tmux", "capture-pane", "-p", "-J", "-t", tmux_sessions.pane_target(tmux_name)],
                    capture_output=True, text=True, timeout=1,
                )
                if r.returncode == 0 and r.stdout:
                    return r.stdout[-4000:]
            except Exception:
                _swallow("Api._startup_trust_screen")
        with s.lock:
            return bytes(s._recent).decode('utf-8', errors='replace')[-4000:]

    _TRUST_OPT_YES_RE = _re.compile(r'Yes,\s*I\s*trust\s*this\s*folder', _re.I)
    _TRUST_OPT_NO_RE = _re.compile(r'No,?\s*exit', _re.I)
    _TRUST_CURSOR_RE = _re.compile(r'^\s*[❯>›»▶]\s*\S')

    def _trust_dialog_nav(self, clean: str):
        """(方向, 步數) 讓游標走到「Yes, I trust this folder」；抓不到回 None。

        **只認最後一幀**：餵進來的文字可能是 ring buffer（TUI 逐幀重繪的原始
        輸出）接上 tmux 快照，同一個對話框會出現好幾次，而且早期那幾幀常常
        還沒畫上游標。舊版拿「第一個 Yes」配「第一個游標」，跨幀配對就會算出
        反方向——2026-09-04 正式環境 log 實錄 `keys=['Up','Enter']`：游標本來
        就在 No, exit，Up 到頂不會 wrap，等於原地不動再按 Enter＝選 No, exit
        把分頁關掉。取最後兩個選項行才是當前畫面的真實狀態。
        """
        rows = []
        for line in clean.splitlines():
            is_yes = bool(self._TRUST_OPT_YES_RE.search(line))
            is_no = bool(self._TRUST_OPT_NO_RE.search(line))
            if not (is_yes or is_no):
                continue
            rows.append((is_yes, bool(self._TRUST_CURSOR_RE.match(line))))
        if len(rows) < 2:
            return None
        rows = rows[-2:]
        if sum(1 for _, cur in rows if cur) != 1:
            return None
        if len({is_yes for is_yes, _ in rows}) != 2:
            return None
        try:
            yes_i = next(i for i, (is_yes, _) in enumerate(rows) if is_yes)
            cur_i = next(i for i, (_, cur) in enumerate(rows) if cur)
        except StopIteration:
            return None
        delta = yes_i - cur_i
        return ("Down" if delta > 0 else "Up", abs(delta))

    def answer_startup_trust(self, sid: str, trust: bool = True) -> bool:
        """把啟動信任對話框答掉（預設選 Yes）。回傳有沒有真的按下去。

        絕不盲按 Enter：這版游標預設在「No, exit」，盲按 = 關掉分頁。"""
        s = self.sessions.get(sid)
        if not s or not getattr(s, "alive", False):
            return False
        now = time.monotonic()
        if now - getattr(s, "_trust_answered_at", 0.0) < 5.0:
            return False
        clean = self._ANSI_RE.sub('', self._startup_trust_screen(s) or "")
        if not self._STARTUP_TRUST_RE.search(clean):
            return False
        nav = self._trust_dialog_nav(clean)
        if nav is None:
            _dlog("trust", f"trust dialog options unparsable sid={sid} — 不敢按")
            return False
        key, steps = nav
        if not trust:
            key, steps = ("Up" if key == "Down" else "Down"), steps
            if steps == 0:
                key, steps = "Down", 1
        keys = [key] * steps + ["Enter"]
        tmux_name = getattr(s, "_tmux_name", None)
        _dlog("trust", f"answering trust dialog sid={sid} trust={trust} keys={keys}")
        try:
            if tmux_name:
                subprocess.run(["tmux", "send-keys", "-t", tmux_sessions.pane_target(tmux_name)] + keys,
                               capture_output=True, timeout=2)
            else:
                seq = {"Down": "\x1b[B", "Up": "\x1b[A", "Enter": "\r"}
                for k in keys:
                    s.write(seq[k])
                    time.sleep(0.05)
        except Exception:
            _swallow("Api.answer_startup_trust")
            return False
        s._trust_answered_at = time.monotonic()
        for _ in range(3):
            time.sleep(0.25)
            after = self._ANSI_RE.sub('', self._startup_trust_screen(s) or "")
            if not self._STARTUP_TRUST_RE.search(after):
                return True
        _dlog("trust", f"trust dialog still up after keys sid={sid} — 保持 pending 待重試")
        return False

    def _auto_accept_startup_trust_prompt(self, sid: str, s: Session):
        """Answer only known startup trust prompts for trusted AI cwd launches."""
        if not getattr(s, '_startup_trust_pending', False):
            return
        if time.monotonic() > getattr(s, '_startup_trust_deadline', 0):
            s._startup_trust_pending = False
            return
        if not _should_auto_accept_startup_trust(s.cmd, getattr(s, 'cwd', '')):
            s._startup_trust_pending = False
            return
        tail = self._startup_trust_tail(s)
        clean = self._ANSI_RE.sub('', tail) if tail else ""
        clean = self._ANSI_STRIP_RE.sub('', clean) if clean else ""
        if not self._STARTUP_TRUST_RE.search(clean):
            return
        if not self.answer_startup_trust(sid, trust=True):
            s._startup_trust_pending = True
            return
        s._startup_trust_pending = False
        _dlog("trust", f"auto-accepted startup trust prompt sid={sid} cwd={getattr(s, 'cwd', '')!r}")

    def _prepare_pane_for_input(self, s: Session) -> bool:
        """Ready a session's pane to receive injected input (TG bridge
        prepare_fn). A pane left in tmux copy-mode — scrolled-back terminal,
        stray PageUp — consumes pasted bytes as copy-mode keystrokes, so a
        bridged message vanishes without a trace. Exit the mode first.
        Returns True when a recovery action was taken. The bridge calls it only
        before typing the person's own message, so the tab also starts a fresh
        A2A chain here (agent_link.clear_chain)."""
        agent_link.clear_chain(s.sid)
        tn = getattr(s, "_tmux_name", None)
        if not tn or IS_WIN or not shutil.which("tmux") or getattr(s, "_tmux_gone", False) or not getattr(s, "alive", True):
            return False
        try:
            r = subprocess.run(
                ["tmux", "display-message", "-p", "-t", tmux_sessions.pane_target(tn), "#{pane_in_mode}"],
                capture_output=True, text=True, timeout=2)
            if r.stdout.strip() == "1":
                subprocess.run(["tmux", "send-keys", "-t", tmux_sessions.pane_target(tn), "-X", "cancel"],
                               capture_output=True, timeout=2)
                _dlog("send", f"exited copy-mode before inject sid={s.sid}")
                return True
        except Exception:
            _swallow("Api._prepare_pane_for_input:2945")
        return False

    _SEND_IMAGE_RE = re.compile(r"\.(?:png|jpe?g|gif|webp|heic|bmp|tiff?)\b", re.I)
    _SEND_MENU_RE = re.compile(r"❯\s*\d+\.|Do you want to|\(y/n\)", re.I)

    def _submit_stuck(self, s, text, t_enter) -> bool:
        """After an Enter: did the paste stay in the composer? No when the tab's hook said a turn began after the
        Enter, when it is working (esc to interrupt), or when a menu is up (an Enter there would pick an option)."""
        ev = (getattr(self, "_hook_events", None) or {}).get(s.sid) or {}
        if ev.get("ts", 0) >= t_enter and ev.get("state") in ("working", "decision", "done", "idle"):
            return False
        try:
            tail = self._ANSI_RE.sub("", bytes(s._recent).decode("utf-8", errors="replace"))
        except Exception:
            return False
        if re.search(r"esc to interrupt", tail, re.I) or self._SEND_MENU_RE.search(tail[-1500:]):
            return False
        probe = re.sub(r"\s+", "", text)[-18:]
        flat = re.sub(r"\s+", "", tail[-3000:])
        return bool((probe and probe in flat) or re.search(r"\[(?:Pasted (?:Content|text)|Image #\d+)[^\]]*\]", tail[-1500:], re.I))

    def _check_submitted_later(self, s, text, t_enter, nudge, after=1.2):
        """One more Enter, once, for a paste that stayed in the composer; on a thread of its own (a broadcast is not
        held up). An Enter on an empty composer does nothing, so a wrong guess costs nothing. Only an AI CLI's tab:
        in a shell a program may be waiting for a line, and an Enter would answer it."""
        if agent_status.worker_kind(str(getattr(s, "cmd", "") or "")) == "other":
            return
        def run():
            time.sleep(after)
            try:
                if getattr(s, "alive", True) and self._submit_stuck(s, text, t_enter):
                    _dlog("send", f"nudge Enter sid={s.sid} (paste still in the composer {after}s after Enter)")
                    nudge()
            except Exception:
                _swallow("Api._check_submitted_later")
        threading.Thread(target=run, daemon=True, name=f"send-check-{s.sid}").start()

    def _send_text_to_session(self, s: Session, text: str, submit: bool = False) -> bool:
        """Send orchestrator text as a paste, then optionally press Enter.

        Direct PTY writes are fine for keystrokes, but large AI prompts can leave
        Claude/Codex in a paste/multiline state where the following CR is ignored
        or treated as another line. tmux paste-buffer with bracketed paste gives
        terminal apps one coherent paste event; Enter is sent only after that
        paste has completed.
        """
        # Words only: no ESC, C1 or other control (they could end the bracketed paste and arrive as typed keys), and
        # a carriage return inside them is a newline (where there is no bracketed paste it would be an Enter). The
        # Enter that submits is written below on its own; keys meant as keys never come through here (term_text).
        text = term_text.paste_safe(text)
        if text:
            now = time.time()
            s._startup_trust_pending = False
            s._last_activity_time = now
            s._last_user_activity_time = now

        tmux_name = getattr(s, "_tmux_name", None)
        if tmux_name and (getattr(s, "_tmux_gone", False) or not getattr(s, "alive", True)):
            _dlog("send", f"not sent sid={s.sid}: its tmux session is gone (a bare -t {tmux_name} could reach another tab)")
            return False
        if not IS_WIN and tmux_name and shutil.which("tmux"):
            buffer_name = f"shellframe-send-{s.sid}-{os.getpid()}-{int(time.time() * 1000)}"
            pasted = False
            try:
                if text:
                    loaded = subprocess.run(
                        ["tmux", "load-buffer", "-b", buffer_name, "-"],
                        input=text.encode("utf-8", errors="replace"),
                        capture_output=True,
                        timeout=5,
                    )
                    if loaded.returncode != 0:
                        raise RuntimeError(loaded.stderr.decode("utf-8", errors="replace").strip())
                    pasted_result = subprocess.run(
                        ["tmux", "paste-buffer", "-d", "-p", "-r", "-b", buffer_name, "-t", tmux_sessions.pane_target(tmux_name)],
                        capture_output=True,
                        timeout=5,
                    )
                    if pasted_result.returncode != 0:
                        raise RuntimeError(pasted_result.stderr.decode("utf-8", errors="replace").strip())
                    pasted = True
                if submit:
                    if text:
                        wait = min(0.5, max(0.08, len(text) / 50000.0))
                        if self._SEND_IMAGE_RE.search(text):
                            wait = max(wait, 0.9)
                        time.sleep(wait)
                    t_enter = time.time()
                    entered = subprocess.run(
                        ["tmux", "send-keys", "-t", tmux_sessions.pane_target(tmux_name), "Enter"],
                        capture_output=True,
                        timeout=3,
                    )
                    if entered.returncode != 0:
                        raise RuntimeError(entered.stderr.decode("utf-8", errors="replace").strip())
                    if text:
                        self._check_submitted_later(s, text, t_enter, lambda: subprocess.run(
                            ["tmux", "send-keys", "-t", tmux_sessions.pane_target(tmux_name), "Enter"], capture_output=True, timeout=3))
                _dlog("send", f"tmux paste sid={s.sid} len={len(text)} submit={submit}")
                return True
            except Exception as e:
                _dlog("send", f"tmux paste failed sid={s.sid} target={tmux_name!r}: {e}")
                try:
                    subprocess.run(["tmux", "delete-buffer", "-b", buffer_name], capture_output=True, timeout=1)
                except Exception:
                    _swallow("Api._send_text_to_session:3003")
                if pasted:
                    if submit:
                        s.write("\r")
                    return False

        if text:
            s.write(text)
        if submit:
            if IS_WIN and text:
                time.sleep(max(0.3, min(2.0, len(text) / 2500.0)))
                s.write("\r")
                time.sleep(0.8)
                try:
                    tail = self._ANSI_RE.sub('', bytes(s._recent).decode("utf-8", errors="replace"))
                except Exception:
                    tail = ""
                probe = re.sub(r"\s+", "", text)[-18:]
                flat = re.sub(r"\s+", "", tail)
                stuck = ((probe and probe in flat)
                         or re.search(r'\[Pasted (?:Content|text)[^\]]*\]', tail, re.I))
                if stuck and not re.search(r"esc to interrupt", tail, re.I):
                    _dlog("send", f"win nudge Enter sid={s.sid} (payload stuck in composer)")
                    s.write("\r")
            else:
                time.sleep(0.05)
                s.write("\r")
        return False

    def write_input(self, sid: str, data: str):
        s = self.sessions.get(sid)
        if not s:
            return
        if data:
            now = time.time()
            if not data.isascii() and data.strip():
                prev = getattr(s, "_ime_last_chunk", "")
                gap = now - getattr(s, "_ime_last_ts", 0.0)
                if data == prev and gap < (0.2 if len(data) > 1 else 0.15):
                    _dlog("ime", f"sid={sid} 擋掉 IME 重複 gap={int(gap * 1000)}ms "
                                 f"len={len(data)} preview={data[:20]!r}")
                    s._ime_last_ts = now
                    return
                if data == prev and len(data) == 1 and gap < 0.4:
                    _dlog("ime", f"sid={sid} 單字近似重複（未擋）gap={int(gap * 1000)}ms {data!r}")
                s._ime_last_chunk = data
                s._ime_last_ts = now
            else:
                s._ime_last_chunk = ""
                s._ime_last_ts = 0.0
            s._startup_trust_pending = False
            s._last_activity_time = now
            s._last_user_activity_time = now
            if "\r" in data:
                s._ui_submit_at = now        # the person sent something from this computer (desk_turns)
            if getattr(s, "_idle_reap_state", ""):
                s._idle_reap_state = ""
                s._idle_summary_requested_at = 0.0
                s._idle_close_after = 0.0
        if agent_link.answers(data):
            agent_link.clear_chain(sid)
        if '\r' in data:
            self._auto_name(sid, s, data.rstrip('\r\n'))
        s.write(data)
        self._arm_awaiting_response(sid, data)

    def get_session_model_info(self, sid: str):
        """Model + thinking effort for a session — TG bridge menu/list uses
        this to mirror the desktop sidebar badge (the user 2026-07-06). Returns
        {"name","effort","provider"} or None (non-AI tab / not detectable).
        Cheap: agent_status mtime-caches its transcript/settings parses. Uses
        the real session's cwd+session_id so it's per-tab accurate (the same
        path the sidebar badge takes), not the global settings fallback."""
        s = self.sessions.get(sid)
        if not s:
            return None
        worker = self._worker_ctx(sid, s)
        try:
            path = agent_status.resolve_transcript(worker)
            return agent_status.detect_model_info(
                worker, path if (path and os.path.exists(path)) else None)
        except Exception:
            _swallow(f"get_session_model_info:{sid}")
            return None

    def _agent_activity_for_list(self, sid: str) -> str:
        """One short line of what this tab is doing, for a remote list.

        Same zero-cost rule as the state beside it: read the monitor's snapshot,
        never parse a transcript to fill a list row. A remote viewer showing
        twenty tabs should be able to tell at a glance which one is waiting on
        it, and a bare state word does not carry that."""
        try:
            snap = self._agent_status_snapshot(sid)
            if not snap:
                return ""
            res = snap[0] if isinstance(snap, tuple) else snap
            if not isinstance(res, dict):
                return ""
            for key in ("task", "action", "narration", "summary"):
                v = str(res.get(key) or "").strip()
                if v:
                    return v[:120]
        except Exception:
            _swallow(f"_agent_activity_for_list:{sid}")
        return ""

    def _agent_blocked_for_list(self, sid: str) -> str:
        """Why this tab is waiting on a person, for a remote list.

        Same zero-cost rule again: this reads what the 0.6s monitor already
        worked out. A phone asking twenty tabs for their state must not make the
        computer fork twenty capture-panes."""
        try:
            snap = self._agent_status_snapshot(sid)
            if not snap:
                return ""
            res = snap[0] if isinstance(snap, tuple) else snap
            if isinstance(res, dict):
                return str(res.get("blocked") or "")[:120]
        except Exception:
            _swallow(f"_agent_blocked_for_list:{sid}")
        return ""

    _BLOCKED_TTL = 6.0

    def _blocked_reason_cached(self, sid: str, out_ts: float, now: float) -> str:
        """Why this tab is waiting on a person, '' when it is not.

        Two gates, because this forks capture-pane and the monitor runs at 0.6s
        across every tab. A dialog appearing is itself output, so a tab that has
        printed nothing since the last verdict cannot have acquired one — that
        alone removes the steady-state cost for a fleet of quiet tabs. The TTL is
        the fallback for anything that changes without printing."""
        cache = self._blocked_cache
        hit = cache.get(sid)
        if hit and hit[2] == out_ts and now - hit[0] < 60.0:
            return hit[1]
        if hit and now - hit[0] < self._BLOCKED_TTL:
            return hit[1]
        try:
            reason = self.startup_dialog_blocking(sid) or ""
        except Exception:
            reason = ""
        cache[sid] = (now, reason, out_ts)
        return reason

    STATE_STALE_DEFAULT_MIN = 15

    def _session_state_row(self, sid: str, s, now: float = None,
                           with_error: bool = True) -> dict:
        """一個分頁的狀態摘要——外部調度者要的最小集合。

        全部是結構化欄位，沒有畫面內容。狀態、活動、阻塞三項讀 status monitor
        已經算好的快照（零額外成本）；錯誤與最後輸出時間是這支自己補的，因為
        `list` 會被週期性拉取，不該為了這兩個欄位讓每一輪都變貴。
        """
        now = now or time.time()
        out_ts = float(getattr(s, "_last_output_activity_time", 0.0) or 0.0)
        state = self._agent_state_for_list(sid) or "idle"
        last_error = ""
        if with_error:
            try:
                last_error = agent_status.last_error(self._worker_ctx(sid, s))
            except Exception:
                last_error = ""
        runs_on = ""
        try:
            snap = self._agent_status_snapshot(sid)
            res = (snap[0] if isinstance(snap, tuple) else snap) or {}
            mi = res.get("model") if isinstance(res, dict) else None
            if isinstance(mi, dict) and mi.get("name"):
                runs_on = mi["name"] + (f" {mi['effort']}" if mi.get("effort") else "")
        except Exception:
            runs_on = ""
        if not runs_on:
            runs_on = agent_model.describe(getattr(s, "cmd", ""))
        last_at = self._last_activity_at(sid, s, out_ts)
        order = self._ordered_sids()
        return {
            "sid": sid,
            "label": (getattr(s, "_custom_label", None)
                      or (s.cmd.split()[0] if s.cmd else sid)),
            "position": order.index(sid) + 1 if sid in order else 0,
            "agent_state": state,
            "agent_activity": agent_status.redact(
                self._agent_activity_for_list(sid), 120),
            "agent_blocked": agent_status.redact(
                self._agent_blocked_for_list(sid), 120),
            "last_error": last_error,
            "composer": tab_delivery.composer_state(tab_delivery.capture(self, sid))[0] if with_error else "",
            "last_output_at": int(last_at) if last_at else 0,
            "idle_for_s": int(now - last_at) if last_at else -1,
            "runs_on": runs_on,
        }

    def _state_row(self, sid: str, s, now: float = None,
                   with_error: bool = True, stale_min: float = 0) -> dict:
        """一列狀態，並自己標上「需不需要人介入」。

        讓呼叫端不必重算一次同樣的判斷——單獨問一個分頁時，退出碼要能直接說
        「這個分頁有事」，而那個判斷只有這裡知道門檻。
        """
        row = self._session_state_row(sid, s, now, with_error)
        out_ts = float(getattr(s, "_last_output_activity_time", 0.0) or 0.0)
        quiet = (now or time.time()) - out_ts if out_ts else -1.0
        row["needs_attention"] = self._state_row_is_problem(row, stale_min, screen_quiet_s=quiet)
        return row

    def _state_row_is_problem(self, row: dict, stale_min: float = 0,
                              screen_quiet_s: float = -1) -> bool:
        """這一列需不需要人介入。

        在等人回答或決定、對話裡有錯誤、卡住（stuck）；說自己在跑、畫面卻停了
        超過門檻（跑到一半掛住）；狀態不明又安靜超過門檻。做完或閒著的分頁不管
        安靜多久都不算——那是在等人看結果，不是出事（量到：最後回應時間改準之後，
        20 個做完很久的分頁全被列成需要注意）。跑著的分頁看的是畫面：長推理時
        對話記錄不動，但 spinner 和計時一直在畫。門檻由呼叫端給，沒給用預設。
        """
        if row.get("agent_blocked") or row.get("last_error"):
            return True
        state = row.get("agent_state") or ""
        if state in ("stuck", "decision", "disconnected"):
            return True
        limit = float(stale_min or self.STATE_STALE_DEFAULT_MIN) * 60
        if state == "working":
            return screen_quiet_s >= 0 and screen_quiet_s > limit
        if state == "unknown":
            idle = row.get("idle_for_s", -1)
            return idle >= 0 and idle > limit
        return False

    def _agent_state_for_list(self, sid: str) -> str:
        """給 sfctl list／Frame Link 用的單字狀態（'working' / 'done' / ''）。

        只讀 status monitor 已經算好的快照——這支會被遠端 peer 週期性拉取，
        成本必須是零；為了一顆燈在列表時去解 transcript 不划算。取不到就回空
        字串，遠端寧可沒有燈，也不要拖慢列表。"""
        if self._tab_disconnected(sid):      # its tmux session is gone: never idle or stuck
            return "disconnected"
        try:
            snap = self._agent_status_snapshot(sid)
            if not snap:
                return ""
            res = snap[0] if isinstance(snap, tuple) else snap
            if isinstance(res, dict):
                return str(res.get("state") or "")
        except Exception:
            _swallow(f"_agent_state_for_list:{sid}")
        return ""

    def _agent_status_snapshot(self, sid: str):
        """TG 長回合心跳的狀態來源：**唯讀**最近一次 StatusTracker 結果。

        回 (result_dict, age_seconds) 或 None。刻意不呼叫 status_for()——那會
        觸發 transcript 解析（lsof / JSONL 尾讀），成本會被帶進 bridge 的
        flush loop。_start_status_monitor 那條 0.6s thread 已經在算了，這裡
        只是把算好的值遞出去，等於零額外成本。"""
        try:
            res, age = self._status_tracker.last_result(sid)
        except Exception:
            return None
        if not res:
            return None
        hk = self._hook_events.get(sid)
        if hk and time.time() - hk.get("ts", 0) <= self._HOOK_TTL:
            res = self._apply_hook_state(res, hk, time.time())
        return (dict(res, prompt_at=(hk or {}).get("prompt_at", 0.0)), age)

    def is_session_ready_for_bridge(self, sid: str) -> bool:
        """Return True when a bridged AI tab is ready to receive pasted input."""
        s = self.sessions.get(sid)
        if not s or not getattr(s, "alive", False):
            return False
        self._auto_accept_startup_trust_prompt(sid, s)
        parts = []
        with s.lock:
            recent = bytes(s._recent).decode('utf-8', errors='replace')
        if recent:
            parts.append(recent)
        tmux_name = getattr(s, '_tmux_name', None)
        if tmux_name:
            try:
                r = subprocess.run(
                    ["tmux", "capture-pane", "-p", "-J", "-t", tmux_sessions.pane_target(tmux_name), "-S", "-80"],
                    capture_output=True, text=True, timeout=1,
                )
                if r.returncode == 0 and r.stdout:
                    parts.append(r.stdout)
            except Exception:
                _swallow("Api.is_session_ready_for_bridge:3154")
        screen = tab_delivery.capture(self, sid)
        if tab_delivery.selector_open(screen):
            return False
        clean = self._ANSI_RE.sub('', "\n".join(parts)) if parts else ""
        if self._AI_READY_RE.search(clean):
            return True
        # input box (`❯ Try "how does <filepath> work?"`), never an empty `❯` line, so a
        return tab_delivery.composer_state(screen)[0] in ("empty", "suggestion")

    _STARTUP_EXIT_OPTION_RE = _re.compile(
        r'^\s*(?:[❯>›]\s*)?2[.)]\s*No,?\s*exit', _re.MULTILINE | _re.IGNORECASE)

    _MENU_RE = _re.compile(
        r'^[ \t]*❯[ \t]+(\S[^\n]*)\n(?:[ \t]*\n)*[ \t]{2,}(\S[^\n]*)$',
        _re.MULTILINE)

    _COMPOSER_RE = _re.compile(r'^[ \t\u00a0]*❯[ \t\u00a0]*$', _re.MULTILINE)

    # 所以只要求行首是一長串 ─，不要求整行都是。
    _COMPOSER_BORDER_RE = _re.compile(r'^[ \t]*─{10,}')
    _PROMPT_GLYPH_RE = _re.compile(r'^[ \t\u00a0]*❯')

    @classmethod
    def _blank_composer_line(cls, raw: str) -> str:
        """畫面（可帶 ANSI）→ 把輸入框裡 `❯` 那列換成空的 `❯`，其餘原封不動。

        換掉的是建議字或草稿，判斷「是不是停在選單」時兩者都等於空輸入列。"""
        lines = (raw or "").split("\n")
        plain = [cls._ANSI_RE.sub('', line) for line in lines]
        prev = -1
        for i, text in enumerate(plain):
            if (cls._PROMPT_GLYPH_RE.match(text) and prev >= 0
                    and cls._COMPOSER_BORDER_RE.match(plain[prev])
                    and any(cls._COMPOSER_BORDER_RE.match(t) for t in plain[i + 1:i + 13])):
                lines[i] = "❯"
            if text.strip():
                prev = i
        return "\n".join(lines)

    def startup_dialog_blocking(self, sid: str) -> str:
        """分頁是否正停在會吃掉貼上輸入的啟動對話框；回傳原因（空＝安全）。

        TG bridge 的注入是 Ctrl-U ＋整段文字 ＋ Enter——打進選單就是「幫使用者
        選一個選項」，而 Claude Code 信任對話框第 2 項是 No, exit，分頁會被
        自己收到的訊息關掉（2026-08-28 實例）。這裡刻意只偵測**危險狀態**，
        偵測不到就放行：`_AI_READY_RE` 那種「就緒偵測」對 Claude Code 2.x 的
        ❯ composer 配不到，拿來當閘門會把正常分頁全擋死。
        """
        s = self.sessions.get(sid)
        if not s or not getattr(s, "alive", False):
            return ""
        try:
            self._auto_accept_startup_trust_prompt(sid, s)
        except Exception:
            _swallow("Api.startup_dialog_blocking:trust")
        parts = []
        tmux_name = getattr(s, "_tmux_name", None)
        if tmux_name:
            try:
                # scrollback, and read from there the tab never counted as ready (measured)
                r = subprocess.run(
                    ["tmux", "capture-pane", "-p", "-J", "-t", tmux_sessions.pane_target(tmux_name)],
                    capture_output=True, text=True, timeout=1)
                if r.returncode == 0 and r.stdout:
                    parts.append(r.stdout)
            except Exception:
                _swallow("Api.startup_dialog_blocking:capture")
        if not parts:
            return ""
        clean = self._ANSI_RE.sub('', self._blank_composer_line("\n".join(parts)))
        if self._STARTUP_TRUST_RE.search(clean):
            # 受信任的 cwd 就直接（游標感知地）答掉，不要讓使用者卡在這。
            if (_should_auto_accept_startup_trust(getattr(s, "cmd", ""),
                                                 getattr(s, "cwd", ""))
                    and self.answer_startup_trust(sid, trust=True)):
                time.sleep(0.6)
                s._startup_trust_pending = False
                return ""
            return sf_lang.pick("startup trust dialog", "啟動信任對話框")
        if self._STARTUP_EXIT_OPTION_RE.search(clean):
            return sf_lang.pick("startup menu (with a No, exit option)",
                                "啟動選單（有 No, exit 選項）")
        m = None if self._COMPOSER_RE.search(clean) else self._MENU_RE.search(clean)
        if m:
            first = m.group(1).strip()[:70]
            second = m.group(2).strip()[:70]
            return sf_lang.pick(f"Waiting for your choice: {first} / {second}",
                                f"等你選：{first} ／ {second}")
        return ""

    def is_alive(self, sid: str) -> bool:
        s = self.sessions.get(sid)
        return s.alive if s else False

    def resize(self, sid: str, cols: int, rows: int):
        _dlog("resize", f"sid={sid} cols={cols} rows={rows}")
        s = self.sessions.get(sid)
        if s:
            s.resize(cols, rows)
            if self.bridge is not None:
                try:
                    self.bridge.resize_session(sid, cols, rows)
                except Exception:
                    _swallow("App.resize:bridge_resize")



















    def set_active_tab(self, sid: str) -> str:
        """Persist the user's active tab sid to config.json. localStorage in
        WKWebView can be cleared unpredictably across launches; this is the
        durable backup."""
        try:
            self._active_sid = sid
            try:
                self._output_event.set()
            except Exception:
                _swallow("Api.set_active_tab:4086")
            update_config(lambda cfg: cfg.__setitem__("last_active_tab", sid))
            self._plugin_dispatch_session_change(sid)
            return json.dumps({"success": True})
        except Exception as e:
            return json.dumps({"success": False, "reason": str(e)})

    def get_active_tab(self) -> str:
        """Return the last persisted active tab sid as JSON (or empty)."""
        try:
            cfg = load_config()
            return json.dumps({"sid": cfg.get("last_active_tab", "") or ""})
        except Exception:
            return json.dumps({"sid": ""})


    _MIC_MAX_SEC = 300

    def reorder_sessions(self, order_json: str) -> str:
        """Reorder sessions. Updates TG bridge /1 /2 commands to match."""
        order = json.loads(order_json)
        if self.bridge:
            self.bridge.reorder_slots(order)
            self.bridge.refresh_commands()
        if self.line_bridge:
            self.line_bridge.reorder_slots(order)
        self._persist_session_manifest(order)
        return json.dumps({"success": True})

    def hot_reload_bridge(self) -> str:
        """Hot-reload bridge_telegram module without restarting the app.
        Preserves PTY sessions — only restarts the TG bridge with new code.
        Never alongside a start or a stop (api_bridges.start_bridge)."""
        with self._bridge_lock:
            return self._hot_reload_bridge_locked()

    def _hot_reload_bridge_locked(self) -> str:
        global bridge_telegram, TelegramBridge, TelegramBridgeConfig
        try:
            old_config = None
            was_active = False
            saved_offset = 0
            saved_user_active = {}
            saved_user_chat = {}
            saved_default_active = None
            saved_slot_state = {}
            if self.bridge:
                # a bridge still asking getMe again (the network was down at its start) is running too
                was_active = bool(self.bridge.active or getattr(self.bridge, 'connecting', False))
                old_config = self.bridge.config
                saved_offset = self.bridge._offset
                saved_user_active = dict(getattr(self.bridge, '_user_active', {}) or {})
                saved_user_chat = dict(getattr(self.bridge, '_user_chat', {}) or {})
                saved_default_active = getattr(self.bridge, '_default_active_sid', None)
                for sid, slot in (getattr(self.bridge, 'slots', {}) or {}).items():
                    try:
                        saved_slot_state[sid] = {
                            'sent_texts': list(getattr(slot, 'sent_texts', []) or []),
                            'sent_responses': set(getattr(slot, 'sent_responses', set()) or []),
                            'pending_menu': bool(getattr(slot, 'pending_menu', False)),
                            'pending_menu_options': list(getattr(slot, 'pending_menu_options', []) or []),
                        }
                    except Exception:
                        _swallow("Api.hot_reload_bridge:5491")
                self.bridge.stop()

            bridge_telegram = importlib.reload(bridge_telegram)
            TelegramBridge = bridge_telegram.TelegramBridge
            TelegramBridgeConfig = bridge_telegram.TelegramBridgeConfig
            bridge_telegram.reload_filters()

            if was_active and old_config:
                self.bridge = TelegramBridge(
                    bridge_id="tg",
                    config=old_config,
                    on_reload=self.hot_reload_bridge,
                    on_close_session=self.close_session,
                    on_restart=self.restart_app,
                    on_check_update=self.check_update,
                    on_new_session=lambda c: self.new_session(c, 200, 50),
                    on_model_info=self.get_session_model_info,
                    on_agent_status=self._agent_status_snapshot,
                    on_input_blocked=self.startup_dialog_blocking,
                    on_answer_dialog=self.answer_startup_trust,
                )
                self.bridge.home_api = self
                self.bridge.announce_start = False
                self.bridge._offset = saved_offset
                for sid, s in list(self.sessions.items()):
                    if not getattr(s, 'alive', False):
                        continue
                    if not getattr(s, '_bridge_enabled', True):
                        continue
                    label = getattr(s, '_custom_label', None) or (s.cmd.split()[0] if s.cmd else sid)
                    self.bridge.register_session(
                        sid, label,
                        lambda text, _s=s: _s.write(text),
                        peek_fn=lambda _s=s: bytes(_s._recent).decode('utf-8', errors='replace'),
                        prepare_fn=lambda _s=s: self._prepare_pane_for_input(_s),
                        cmd=getattr(s, 'cmd', '') or '',
                        cols=getattr(s, 'cols', 0), rows=getattr(s, 'rows', 0),
                    )
                self.bridge._user_active = {
                    uid: sid for uid, sid in saved_user_active.items()
                    if sid in self.bridge.slots
                }
                self.bridge._user_chat = saved_user_chat
                if saved_default_active and saved_default_active in self.bridge.slots:
                    self.bridge._default_active_sid = saved_default_active
                # after /reload don't leak preamble + user-message echo back
                for sid, snap in saved_slot_state.items():
                    slot = self.bridge.slots.get(sid)
                    if not slot:
                        continue
                    slot.sent_texts = list(snap.get('sent_texts', []))
                    slot.sent_responses = set(snap.get('sent_responses', set()))
                    slot.pending_menu = bool(snap.get('pending_menu', False))
                    slot.pending_menu_options = list(snap.get('pending_menu_options', []))
                self.bridge.start()
                return json.dumps({"success": True, "message": "Bridge reloaded and restarted", **self.bridge.get_status()})
            else:
                self.bridge = None
                # Not running, but Telegram is set up (a start that failed for good, issue #23): start it from the
                # saved settings, as the app does at launch. Disconnect removes them, so a bridge turned off stays off.
                saved = (load_config() or {}).get("bridge") or {}
                if saved.get("bot_token"):
                    res = json.loads(self._start_bridge_locked(saved["bot_token"],
                                                               json.dumps(saved.get("allowed_users") or []),
                                                               saved.get("prefix_enabled") is not False, False))
                    return json.dumps({**res, "success": bool(res.get("success") or res.get("connecting")),
                                       "message": "Bridge was not running: started from the saved settings"})
                return json.dumps({"success": True, "message": "Bridge module reloaded (bridge was not running)"})
        except Exception as e:
            import traceback
            traceback.print_exc()
            return json.dumps({"success": False, "message": f"Reload failed: {e}"})

    def _auto_name(self, sid: str, s, text: str):
        """A tab's name from its first message (a temporary bot's name, plan A), once, on a
        thread: never on the keystroke path. The terminal's Enter and the chat view's send
        both come here. With tmux the session is renamed too (only a default sf_sNN one)."""
        if not getattr(s, "_slug_pending", False):
            return
        s._slug_pending = False
        text = str(text or "").strip()
        if not text:
            return
        named = getattr(s, "_custom_label", None)

        def _do_slug():
            slug = _haiku_slug(text)
            if not slug:
                return
            if getattr(s, "_custom_label", None) != named:
                _dlog("slug", f"{sid} was named meanwhile; its name stays")
                return
            old_name = getattr(s, "_tmux_name", None)
            if old_name and old_name.startswith(TMUX_PREFIX):
                new_name = _unique_tmux_name(f"{TMUX_PREFIX}{slug}")
                r = subprocess.run(["tmux", "rename-session", "-t", tmux_sessions.session_target(old_name), new_name], capture_output=True, timeout=3)
                if r.returncode != 0:
                    return
                s._tmux_name = new_name
                _dlog("slug", f"tmux rename {old_name!r} → {new_name!r}")
            self.rename_session(sid, slug.replace('-', ' '))
            self._persist_session_manifest()
        threading.Thread(target=_do_slug, daemon=True).start()

    def rename_session(self, sid: str, name: str, manual: bool = False) -> str:
        """Rename a session. Updates bridge label if connected. Persists to config.

        manual=True 代表「使用者自己取的名字」，只有這種才會取消 auto-slug。
        preset 開分頁時也會走這支（帶 preset 名稱），那是系統自動帶的
        ——把它也當成手動命名的話，preset 分頁會永遠停在 preset 名稱、
        再也不會被 auto-slug 依內容改名。
        """
        _dlog("lifecycle", f"rename_session sid={sid} name={name!r} manual={manual}")
        s = self.sessions.get(sid)
        if not s:
            return json.dumps({"success": False})
        renamed = self._bots_rename_via_tab(sid, name)
        if renamed is not None:
            return renamed
        s._custom_label = name
        if manual and getattr(s, "_slug_pending", False):
            s._slug_pending = False
            _dlog("lifecycle", f"  {sid} 已手動命名，取消 auto-slug")
        if self.bridge and sid in self.bridge.slots:
            self.bridge.slots[sid].label = name
            self.bridge.refresh_commands()
        if self.line_bridge and sid in self.line_bridge.slots:
            self.line_bridge.slots[sid].label = name
        if getattr(self, "_window", None):
            try:
                self._window.evaluate_js(
                    f'window.__sfApplyLabel && '
                    f'__sfApplyLabel({json.dumps(sid)}, {json.dumps(name)})')
            except Exception:
                _swallow("rename_session.push_label")
        with _CONFIG_LOCK:
            cfg = load_config()
            labels = cfg.get("session_labels", {})
            labels[sid] = name
            cfg["session_labels"] = labels
            save_config(cfg)
        self._persist_session_manifest()
        return json.dumps({"success": True})


    _CMD_FILE = str(TMP_DIR / "shellframe_cmd.json")
    _CMD_DIR = str(TMP_DIR / "shellframe_cmds")
    _RESULT_FILE = str(TMP_DIR / "shellframe_result.json")

    def cleanup_all(self):
        # bridge (→ 409 Conflict on the bot token).
        try:
            _unregister_global_hotkey()
        except Exception:
            _swallow("Api.cleanup_all:6035")
        self._ops_shutdown()
        self._even_shutdown()
        self._voice_mode_shutdown()
        self._voice_control_shutdown()
        self._grok_shutdown()
        if self.bridge:
            self.bridge.stop()
            self.bridge = None
        if self.line_bridge:
            self.line_bridge.stop()
            self.line_bridge = None
        if getattr(self, "frame_link", None):
            try:
                self.frame_link.stop()
            except Exception:
                _swallow("Api.cleanup_all:frame_link")
        for s in list(self.sessions.values()):
            s.kill(kill_tmux=False)
        self.sessions.clear()

    def cleanup_and_exit(self):
        """Clean up and force exit — pywebview on macOS can hang after window close."""
        self.cleanup_all()
        try:
            _release_pid_file()
        except Exception:
            pass
        threading.Timer(1.5, lambda: os._exit(0)).start()


def _venv_python(venv_dir: Path) -> str:
    """Return absolute path to venv's python, or sys.executable if venv missing."""
    if IS_WIN:
        candidates = [venv_dir / "Scripts" / "python.exe", venv_dir / "Scripts" / "python"]
    else:
        candidates = [venv_dir / "bin" / "python3", venv_dir / "bin" / "python"]
    for c in candidates:
        try:
            if c.exists():
                return str(c)
        except Exception:
            _swallow("_venv_python:6065")
    return sys.executable


def _venv_has_pip(venv_dir: Path) -> bool:
    """True if venv has a working python + pip module."""
    py = _venv_python(venv_dir)
    try:
        r = subprocess.run(
            [py, "-m", "pip", "--version"],
            capture_output=True, text=True, timeout=10
        )
        return r.returncode == 0
    except Exception:
        return False


def _pip_install_robust(venv_dir: Path, req_file: str):
    """Install requirements into venv. Returns (ok: bool, message: str).
    Falls back to recreating the venv from scratch if the first install fails."""
    def _run_pip(py: str):
        return subprocess.run(
            [py, "-m", "pip", "install", "-q", "-r", req_file],
            cwd=str(APP_DIR),
            capture_output=True, text=True, timeout=180
        )

    py = _venv_python(venv_dir)
    try:
        r = _run_pip(py)
        if r.returncode == 0:
            return True, "ok"
        first_err = r.stderr.strip()[-200:] or r.stdout.strip()[-200:]
    except Exception as e:
        first_err = str(e)

    try:
        if venv_dir.exists():
            shutil.rmtree(str(venv_dir), ignore_errors=True)
        r = subprocess.run(
            [sys.executable, "-m", "venv", str(venv_dir)],
            capture_output=True, text=True, timeout=60
        )
        if r.returncode != 0:
            return False, f"venv recreate failed: {r.stderr.strip()[-200:]} | first: {first_err}"
        py = _venv_python(venv_dir)
        r = _run_pip(py)
        if r.returncode == 0:
            return True, "ok (after venv recreate)"
        return False, f"retry failed: {r.stderr.strip()[-200:]} | first: {first_err}"
    except Exception as e:
        return False, f"recreate exception: {e} | first: {first_err}"


def _run_install_sh():
    """Run install.sh via curl|bash to re-initialize a broken install in place.
    Returns (ok: bool, message: str). Windows: return (False, reason) — install.ps1
    would need equivalent handling there."""
    if IS_WIN:
        return False, "install.sh fallback not supported on Windows — run install.ps1 manually"
    try:
        cmd = (
            "curl -fsSL "
            "https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.sh "
            "| bash"
        )
        r = subprocess.run(
            ["bash", "-c", cmd],
            capture_output=True, text=True, timeout=600,
            # No one is at a terminal here: ask nothing, and do not open a second app.
            env=dict(os.environ, SHELLFRAME_NONINTERACTIVE="1", SHELLFRAME_NO_LAUNCH="1"),
        )
        if r.returncode == 0:
            summary = r.stdout.strip().split('\n')[-1] if r.stdout.strip() else "ok"
            return True, summary[:200]
        return False, (r.stderr.strip()[-300:] or r.stdout.strip()[-300:] or f"exit {r.returncode}")
    except subprocess.TimeoutExpired:
        return False, "install.sh timed out (>10min)"
    except Exception as e:
        return False, str(e)


def _self_heal_venv():
    """Auto-detect and fix stale venv on startup.
    If key packages are missing, re-run pip install; if that fails, recreate venv."""
    missing = []
    for mod in ("pyte", "webview"):
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if not missing:
        return

    print(f"[shellframe] missing modules {missing} — running pip install...")
    venv_dir = APP_DIR / ".venv"
    req_file = str(APP_DIR / "requirements.txt")
    ok, msg = _pip_install_robust(venv_dir, req_file)
    if ok:
        print(f"[shellframe] pip install {msg} — please restart ShellFrame.")
    else:
        print(f"[shellframe] self-heal failed ({msg}).")
        print("[shellframe] Recover with:")
        print("  curl -fsSL https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.sh | bash")


_nap_activity = None  # module-global so NSProcessInfo doesn't GC the activity token


def _prevent_app_nap():
    """Opt out of macOS App Nap so the TG bridge and PTY readers keep running
    when the display sleeps or the app is backgrounded. Without this, macOS
    throttles us to ~1 tick/minute and Telegram messages stall.

    We DON'T use NSActivityIdleSystemSleepDisabled — lid-close should still
    put the Mac to sleep. Telegram holds messages for 24h so they re-deliver
    on wake. We only want to stop App Nap (display-off throttling).
    """
    global _nap_activity
    if platform.system() != "Darwin":
        return
    try:
        from Foundation import NSProcessInfo
        NSActivityUserInitiated = 0x00FFFFFF
        NSActivityLatencyCritical = 0xFF00000000
        _nap_activity = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
            NSActivityUserInitiated | NSActivityLatencyCritical,
            "shellframe: keep TG bridge + PTY readers alive when display sleeps",
        )
    except Exception as e:
        print(f"[shellframe] App Nap opt-out failed (non-fatal): {e}")


def _coords_on_attached_screen(x: int, y: int, w: int, h: int) -> bool:
    """Return True if the window rect's centre lands on an attached display.

    pywebview's cocoa backend crashes during startup when the initial
    position has no hosting screen (external monitor unplugged, saved
    coords stale, etc.) — windowDidMove_ calls window.screen() which
    returns None, then .frame() blows up. We pre-validate via NSScreen
    and drop the coords if they're off-screen.

    On Windows we validate via EnumDisplayMonitors so that stale coords
    from a disconnected monitor (e.g. docking-station removed) don't
    cause the window to open off-screen.
    """
    cx = int(x + w / 2)
    cy = int(y + h / 2)

    if sys.platform == "win32":
        try:
            import ctypes
            import ctypes.wintypes
            monitors = []

            MonitorEnumProc = ctypes.WINFUNCTYPE(
                ctypes.c_bool,
                ctypes.c_ulong, ctypes.c_ulong,
                ctypes.POINTER(ctypes.wintypes.RECT),
                ctypes.c_long,
            )

            def _enum(hmon, hdc, lprect, lparam):
                r = lprect.contents
                monitors.append((r.left, r.top, r.right, r.bottom))
                return 1

            ctypes.windll.user32.EnumDisplayMonitors(None, None, MonitorEnumProc(_enum), 0)
            if not monitors:
                return True  # can't enumerate — don't block
            for left, top, right, bottom in monitors:
                if left <= cx < right and top <= cy < bottom:
                    return True
            return False
        except Exception:
            return True

    if sys.platform == "darwin":
        try:
            from AppKit import NSScreen
        except Exception:
            return True
        screens = list(NSScreen.screens() or [])
        if not screens:
            return False
        primary_h = float(screens[0].frame().size.height)
        cy_cocoa = primary_h - (y + h / 2.0)
        for s in screens:
            f = s.frame()
            x_min = float(f.origin.x)
            x_max = x_min + float(f.size.width)
            y_min = float(f.origin.y)
            y_max = y_min + float(f.size.height)
            if x_min <= (x + w / 2.0) <= x_max and y_min <= cy_cocoa <= y_max:
                return True
        return False

    return True


def _patch_pywebview_cocoa_none_screen():
    """Neuter pywebview's cocoa `windowDidMove_` crash.

    On macOS, pywebview's BrowserView.windowDidMove_ does
    `i.window.screen().frame()` — if the window is transiently off every
    attached display (which happens during the initial move-to-saved-coords
    on multi-monitor setups, even when our pre-validator says the final
    centre is on-screen), screen() returns None and .frame() raises
    AttributeError, taking the whole app down before the UI ever paints.
    Wrap the callback to treat None as a no-op; the window still ends up
    at its final position, we just skip the spurious mid-move event.
    """
    if sys.platform != "darwin":
        return
    try:
        from webview.platforms import cocoa as _cocoa
        orig = getattr(_cocoa.BrowserView, "windowDidMove_", None)
        if orig is None or getattr(orig, "_sf_patched", False):
            return
        def safe_windowDidMove_(self, notification):
            try:
                w = getattr(self, "window", None)
                if w is None or w.screen() is None:
                    return
                return orig(self, notification)
            except AttributeError:
                return
        safe_windowDidMove_._sf_patched = True
        _cocoa.BrowserView.windowDidMove_ = safe_windowDidMove_
    except Exception as e:
        print(f"[shellframe] cocoa patch skipped: {e}", file=sys.stderr)


_global_hotkey_monitors = []
_carbon_hotkey_lib = None
_carbon_hotkey_ref = None
_carbon_hotkey_handler_ref = None
_carbon_hotkey_callback = None


def _unregister_global_hotkey():
    """Pull down any live NSEvent monitors. Safe to call repeatedly and
    during shutdown — if AppKit isn't importable we just clear the list."""
    global _global_hotkey_monitors
    global _carbon_hotkey_lib, _carbon_hotkey_ref, _carbon_hotkey_handler_ref
    global _carbon_hotkey_callback
    try:
        if _carbon_hotkey_lib is not None and _carbon_hotkey_ref is not None:
            _carbon_hotkey_lib.UnregisterEventHotKey(_carbon_hotkey_ref)
        if _carbon_hotkey_lib is not None and _carbon_hotkey_handler_ref is not None:
            _carbon_hotkey_lib.RemoveEventHandler(_carbon_hotkey_handler_ref)
    except Exception as e:
        _dlog("hotkey", f"carbon unregister failed: {e}")
    _carbon_hotkey_ref = None
    _carbon_hotkey_handler_ref = None
    _carbon_hotkey_callback = None
    try:
        from AppKit import NSEvent
        for _m in _global_hotkey_monitors:
            try:
                NSEvent.removeMonitor_(_m)
            except Exception:
                _swallow("_unregister_global_hotkey:6303")
    except Exception:
        _swallow("_unregister_global_hotkey:6305")
    _global_hotkey_monitors = []


class _CarbonEventHotKeyID(ctypes.Structure):
    _fields_ = [
        ("signature", ctypes.c_uint32),
        ("id", ctypes.c_uint32),
    ]


class _CarbonEventTypeSpec(ctypes.Structure):
    _fields_ = [
        ("eventClass", ctypes.c_uint32),
        ("eventKind", ctypes.c_uint32),
    ]


_CarbonEventHandler = ctypes.CFUNCTYPE(
    ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
)


def _fourcc(value: str) -> int:
    return int.from_bytes(value.encode("ascii"), "big")


def _register_carbon_hotkey(on_press) -> tuple[bool, str]:
    """Register Ctrl+Option+Space via Carbon so it does not require
    Accessibility permission. Falls back to NSEvent global monitor on failure."""
    global _carbon_hotkey_lib, _carbon_hotkey_ref, _carbon_hotkey_handler_ref
    global _carbon_hotkey_callback
    if sys.platform != "darwin":
        return False, "not macOS"
    try:
        carbon_path = (
            ctypes.util.find_library("Carbon")
            or "/System/Library/Frameworks/Carbon.framework/Carbon"
        )
        carbon = ctypes.CDLL(carbon_path)

        carbon.GetApplicationEventTarget.argtypes = []
        carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
        carbon.InstallEventHandler.argtypes = [
            ctypes.c_void_p,
            _CarbonEventHandler,
            ctypes.c_uint32,
            ctypes.POINTER(_CarbonEventTypeSpec),
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        carbon.InstallEventHandler.restype = ctypes.c_int32
        carbon.RemoveEventHandler.argtypes = [ctypes.c_void_p]
        carbon.RemoveEventHandler.restype = ctypes.c_int32
        carbon.RegisterEventHotKey.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            _CarbonEventHotKeyID,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        carbon.RegisterEventHotKey.restype = ctypes.c_int32
        carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
        carbon.UnregisterEventHotKey.restype = ctypes.c_int32

        target = carbon.GetApplicationEventTarget()
        if not target:
            return False, "GetApplicationEventTarget returned null"

        def _handler(_next_handler, _event, _user_data):
            try:
                import voice_hotkey      # Ctrl+Option+V has its own handler; its press is not ours
                if voice_hotkey.is_other_hotkey(carbon, _event, "ShFr", 1):
                    return voice_hotkey.K_EVENT_NOT_HANDLED
            except Exception:
                _swallow("_register_carbon_hotkey:other")
            try:
                from AppKit import NSOperationQueue
                NSOperationQueue.mainQueue().addOperationWithBlock_(on_press)
            except Exception:
                try:
                    on_press()
                except Exception as e:
                    _dlog("hotkey", f"carbon handler failed: {e}")
            return 0

        callback = _CarbonEventHandler(_handler)
        event_types = (_CarbonEventTypeSpec * 1)(
            _CarbonEventTypeSpec(_fourcc("keyb"), 5)
        )
        handler_ref = ctypes.c_void_p()
        status = carbon.InstallEventHandler(
            target, callback, 1, event_types, None, ctypes.byref(handler_ref)
        )
        if status != 0:
            return False, f"InstallEventHandler status={status}"

        hotkey_ref = ctypes.c_void_p()
        hotkey_id = _CarbonEventHotKeyID(_fourcc("ShFr"), 1)
        status = carbon.RegisterEventHotKey(
            49,
            (1 << 11) | (1 << 12),
            hotkey_id,
            target,
            0,
            ctypes.byref(hotkey_ref),
        )
        if status != 0:
            try:
                carbon.RemoveEventHandler(handler_ref)
            except Exception:
                _swallow("_register_carbon_hotkey:6412")
            return False, f"RegisterEventHotKey status={status}"

        _carbon_hotkey_lib = carbon
        _carbon_hotkey_callback = callback
        _carbon_hotkey_handler_ref = handler_ref
        _carbon_hotkey_ref = hotkey_ref
        return True, "Carbon RegisterEventHotKey active"
    except Exception as e:
        return False, str(e)


_PID_FILE = TMP_DIR / "shellframe.pid"


def _start_pid_file_keepalive():
    """定期碰一下 PID 檔，免得它被 /tmp 的清理掃掉。

    macOS 會刪除 /tmp 底下三天沒被存取過的檔案。這個檔寫一次就不再碰，所以
    開著超過三天的安裝會失去它——而 `sfctl restart` 的直接路徑靠它找行程，
    於是長時間運作的機器反而重啟不了（實測：行程跑了五天，restart 只回
    「PID file not found」）。一天碰一次就夠，成本是一次 utime。
    """
    def _loop():
        while True:
            time.sleep(21600)
            try:
                if _PID_FILE.exists():
                    os.utime(_PID_FILE, None)
                else:
                    _PID_FILE.write_text(str(os.getpid()))
            except Exception:
                pass
    threading.Thread(target=_loop, daemon=True,
                     name="sf-pidfile-keepalive").start()


def _move_windows_to_mouse_screen():
    """Move every shellframe NSWindow to the screen where the cursor
    currently sits, centred on that screen. Must be called on the main
    thread — caller wraps in NSOperationQueue.mainQueue() if invoked
    from a non-main context (signal handler etc.).

    the user's ask: "滑鼠到哪邊，調用快捷鍵就要啟動在那個視窗" — when
    the user fires the global hotkey, the window should appear on
    whichever monitor the cursor is on, not wherever the window
    happened to be sitting before. NSWindowCollectionBehaviorMoveToActiveSpace
    handles the Spaces axis; this fills in the multi-monitor axis.
    """
    if sys.platform != "darwin":
        return
    try:
        from AppKit import NSScreen, NSEvent, NSApp
    except Exception:
        return
    if NSApp is None:
        return
    try:
        mouse = NSEvent.mouseLocation()
    except Exception:
        return
    target = None
    try:
        for s in NSScreen.screens() or []:
            f = s.frame()
            if (f.origin.x <= mouse.x < f.origin.x + f.size.width and
                f.origin.y <= mouse.y < f.origin.y + f.size.height):
                target = s
                break
    except Exception:
        return
    if target is None:
        return
    try:
        tf = target.frame()
    except Exception:
        return
    for w in (NSApp.windows() or []):
        try:
            if not w.isVisible():
                continue
            if w.screen() is target:
                continue
            wf = w.frame()
            new_x = tf.origin.x + (tf.size.width - wf.size.width) / 2.0
            new_y = tf.origin.y + (tf.size.height - wf.size.height) / 2.0
            w.setFrameOrigin_((new_x, new_y))
        except Exception:
            continue


_last_summon_ts = 0.0
_SUMMON_MIN_INTERVAL = 2.0


def _summon_self_main_thread():
    """Bring this process's shellframe window to the front. Safe to call
    from a signal handler thread — dispatches the AppKit work onto the
    main queue.

    Rate-limited: if the last summon fired within the last
    `_SUMMON_MIN_INTERVAL` seconds, skip. macOS / LaunchServices can
    end up looping launch attempts in some background scenarios
    (Dock animation, paste-driven app activation, NSWorkspace events
    that fire `open -b` which re-enters _ensure_single_instance which
    re-sends SIGUSR1, …). Without throttling the user saw the window
    "keep popping to the front without me pressing the hotkey". A
    legitimate user click resolves to a single summon; a runaway loop
    only paints once.
    """
    global _last_summon_ts
    if sys.platform != "darwin":
        return
    now = time.time()
    if now - _last_summon_ts < _SUMMON_MIN_INTERVAL:
        return
    _last_summon_ts = now
    try:
        from AppKit import (
            NSOperationQueue, NSApp,
            NSRunningApplication, NSApplicationActivateIgnoringOtherApps,
        )
    except Exception:
        return
    def _do():
        # If we're already foreground + visible, do nothing. No need to
        try:
            if NSApp is not None and NSApp.isActive() and not NSApp.isHidden():
                return
        except Exception:
            _swallow("_summon_self_main_thread._do:6523")
        try:
            _move_windows_to_mouse_screen()
        except Exception as e:
            print(f"[shellframe] move-to-mouse-screen failed: {e}", file=sys.stderr)
        try:
            if NSApp is not None:
                try: NSApp.unhide_(None)
                except Exception: _swallow("_summon_self_main_thread._do:6531")
            NSRunningApplication.currentApplication().activateWithOptions_(
                NSApplicationActivateIgnoringOtherApps
            )
        except Exception as e:
            print(f"[shellframe] summon failed: {e}", file=sys.stderr)
    try:
        NSOperationQueue.mainQueue().addOperationWithBlock_(_do)
    except Exception:
        _swallow("_summon_self_main_thread:6540")


def _on_summon_signal(signum, frame):
    """SIGUSR1 from a duplicate-launch attempt — bring this instance to
    the foreground instead of letting the new copy boot."""
    try:
        print("[shellframe] received summon signal, bringing window forward",
              file=sys.stderr)
        _summon_self_main_thread()
    except Exception:
        _swallow("_on_summon_signal:6551")


def _release_pid_file():
    try:
        if _PID_FILE.exists():
            try:
                pid = int(_PID_FILE.read_text().strip())
            except Exception:
                pid = -1
            if pid == os.getpid():
                _PID_FILE.unlink(missing_ok=True)
    except Exception:
        _swallow("_release_pid_file:6564")


def _claim_pid_file():
    try:
        _PID_FILE.write_text(str(os.getpid()))
        _start_pid_file_keepalive()
    except Exception:
        return
    atexit.register(_release_pid_file)
    if sys.platform != "win32":
        try:
            signal.signal(signal.SIGUSR1, _on_summon_signal)
        except Exception:
            _swallow("_claim_pid_file:6577")


_WIN_MUTEX_HANDLE = None


def _ensure_single_instance_windows():
    """Windows duplicate guard — a named mutex, waited for on a restart (win_instance)."""
    global _WIN_MUTEX_HANDLE
    import win_instance
    _WIN_MUTEX_HANDLE = win_instance.ensure_single_instance(
        app_dir=APP_DIR, path_at_start=_PATH_AT_START, log=_dlog)


def _ensure_single_instance():
    """Before allocating anything, check whether another shellframe is
    already running. If so, signal it to come forward and exit this
    process. Otherwise claim the PID file so the *next* duplicate
    launch can find us.

    Why PID file (not NSRunningApplication.bundleIdentifier): on macOS
    the launcher execs `python main.py` so the kernel-reported bundle
    is `org.python.python` (or whatever Python's framework uses), NOT
    `com.h2ocloud.shellframe`. The previous bundle-id lookup never
    matched our own process, never blocked duplicate launches, and
    the user kept seeing two-instance TG 409 conflicts. PID file +
    SIGUSR1 sidesteps the bundle-id resolution entirely.
    """
    if sys.platform == "win32":
        _ensure_single_instance_windows()
        return
    restart_from = restart_wait.restart_from()
    old_pid = 0
    if _PID_FILE.exists():
        try:
            old_pid = int(_PID_FILE.read_text().strip())
        except Exception:
            old_pid = 0
    if old_pid <= 0 or old_pid == os.getpid():
        _claim_pid_file()
        return
    alive = False
    try:
        os.kill(old_pid, 0)
        alive = True
    except OSError as e:
        if e.errno != errno.ESRCH:
            alive = True
    if not alive:
        _claim_pid_file()
        return
    if restart_from == old_pid:
        gone, waited = restart_wait.wait_for_exit(old_pid)
        if gone:
            _dlog("instance", f"restart: old pid={old_pid} exited after {waited:.1f}s; taking over")
            _claim_pid_file()
            return
        _dlog("instance", f"restart: old pid={old_pid} still running after {waited:.1f}s; "
                          f"giving up (the relaunch helper tries again)")
        sf_trail.exiting(f"restart: old instance (pid={old_pid}) still running after {waited:.0f}s")
        try:
            _release_pid_file()
        except Exception:
            pass
        os._exit(1)
    print(f"[shellframe] another instance (pid={old_pid}) already running — "
          f"signalling it to come forward and exiting this one",
          file=sys.stderr)
    try:
        os.kill(old_pid, signal.SIGUSR1)
    except OSError:
        _swallow("_ensure_single_instance:6665")
    sf_trail.exiting(f"another instance (pid={old_pid}) is running")
    try:
        _release_pid_file()
    except Exception:
        pass
    os._exit(0)


def _register_global_hotkey():
    """Ctrl+Option+Space: show shellframe if hidden, hide it if active.

    macOS only for now (uses NSEvent.addGlobalMonitor / addLocalMonitor).
    Global monitor requires Accessibility permission — users who've run
    `sfctl permissions` have it. Without permission the hotkey silently
    no-ops (key still works inside shellframe itself via the local
    monitor, which doesn't need Accessibility).

    Settings.global_hotkey_enabled (default True) gates registration.
    """
    if sys.platform != "darwin":
        return
    _unregister_global_hotkey()

    settings = (load_config().get("settings", {}) or {})
    if not settings.get("global_hotkey_enabled", True):
        return

    try:
        from AppKit import (
            NSEvent,
            NSApp,
            NSRunningApplication,
            NSApplicationActivateIgnoringOtherApps,
        )
    except Exception as e:
        print(f"[shellframe] global hotkey skipped (AppKit): {e}", file=sys.stderr)
        return

    NSEventMaskKeyDown = 1 << 10
    MOD_SHIFT = 1 << 17
    MOD_CONTROL = 1 << 18
    MOD_OPTION = 1 << 19
    MOD_COMMAND = 1 << 20
    MOD_MASK = MOD_SHIFT | MOD_CONTROL | MOD_OPTION | MOD_COMMAND
    NEED = MOD_CONTROL | MOD_OPTION
    FORBIDDEN = MOD_COMMAND | MOD_SHIFT

    SPACE_KEYCODE = 49

    def _is_on_current_space() -> bool:
        """True iff a shellframe window is visible in the user's CURRENT
        macOS space. Uses Quartz's on-screen window list, which only
        enumerates windows on the active space — windows on other spaces
        are absent regardless of their app's activation state."""
        try:
            from Quartz import (
                CGWindowListCopyWindowInfo,
                kCGWindowListOptionOnScreenOnly,
                kCGNullWindowID,
            )
            wins = CGWindowListCopyWindowInfo(
                kCGWindowListOptionOnScreenOnly, kCGNullWindowID,
            ) or []
            pid = os.getpid()
            for w in wins:
                if w.get("kCGWindowOwnerPID") == pid:
                    return True
        except Exception:
            _swallow("_register_global_hotkey._is_on_current_space:6738")
        return False

    _last_hotkey_dispatch = 0.0

    def _toggle_visibility():
        try:
            is_active = bool(NSApp and NSApp.isActive())
            is_hidden = bool(NSApp and NSApp.isHidden())
            on_space = _is_on_current_space()
            print(f"[shellframe] hotkey toggle: active={is_active} "
                  f"hidden={is_hidden} on_current_space={on_space}",
                  file=sys.stderr)
            if on_space and is_active and not is_hidden:
                NSApp.hide_(None)
                return
            global _last_summon_ts
            _last_summon_ts = time.time()
            try:
                _move_windows_to_mouse_screen()
            except Exception as e:
                print(f"[shellframe] move-to-mouse-screen failed: {e}", file=sys.stderr)
            if NSApp is not None:
                try:
                    NSApp.unhide_(None)
                except Exception:
                    _swallow("_register_global_hotkey._toggle_visibility:6775")
            try:
                NSRunningApplication.currentApplication().activateWithOptions_(
                    NSApplicationActivateIgnoringOtherApps
                )
            except Exception:
                _swallow("_register_global_hotkey._toggle_visibility:6781")
        except Exception as e:
            print(f"[shellframe] hotkey toggle failed: {e}", file=sys.stderr)

    def _fire_hotkey(source: str):
        nonlocal _last_hotkey_dispatch
        now = time.time()
        if now - _last_hotkey_dispatch < 0.12:
            _dlog("hotkey", f"duplicate ignored source={source}")
            return
        _last_hotkey_dispatch = now
        _dlog("hotkey", f"pressed source={source}")
        _toggle_visibility()

    def _matches(event) -> bool:
        try:
            if event.isARepeat():
                return False
            if event.keyCode() != SPACE_KEYCODE:
                return False
            mods = int(event.modifierFlags()) & MOD_MASK
            if (mods & NEED) != NEED:
                return False
            if mods & FORBIDDEN:
                return False
            return True
        except Exception:
            return False

    def _global_handler(event):
        if _matches(event):
            _fire_hotkey("nsevent-global")

    def _local_handler(event):
        if _matches(event):
            _fire_hotkey("nsevent-local")
            return None
        return event

    try:
        carbon_ok, carbon_msg = _register_carbon_hotkey(
            lambda: _fire_hotkey("carbon")
        )
        _dlog("hotkey", f"carbon register ok={carbon_ok}: {carbon_msg}")
        print(f"[shellframe] hotkey carbon register ok={carbon_ok}: "
              f"{carbon_msg}", file=sys.stderr)
        m1 = None
        if not carbon_ok:
            m1 = NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
                NSEventMaskKeyDown, _global_handler,
            )
            if m1 is None:
                _dlog("hotkey", "NSEvent global monitor returned nil")
                print("[shellframe] hotkey fallback failed: NSEvent global "
                      "monitor returned nil", file=sys.stderr)
            else:
                _dlog("hotkey", "NSEvent global monitor fallback active")
        m2 = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            NSEventMaskKeyDown, _local_handler,
        )
        if m1 is not None:
            _global_hotkey_monitors.append(m1)
        if m2 is not None:
            _global_hotkey_monitors.append(m2)
    except Exception as e:
        print(f"[shellframe] hotkey register failed: {e}", file=sys.stderr)


def _ensure_mic_usage_plist():
    """macOS：確保 app bundle 有 NSMicrophoneUsageDescription。

    沒有這個 key，TCC 不會跳麥克風授權、錄音直接靜默失敗。既有安裝走
    git pull 更新不會重跑 install.sh，所以啟動時自癒：補 key + ad-hoc
    重簽（不 --deep，同 install.sh 的理由），下次 TCC 檢查即生效。"""
    if sys.platform != "darwin":
        return
    desc = sf_lang.pick(
        "ShellBot needs microphone access for voice input (STT speech-to-text).",
        "ShellFrame 需要使用麥克風進行語音輸入（STT 語音轉文字）。")
    for bundle in app_bundle.candidates() + [APP_DIR / app_bundle.TEMPLATE]:
        plist = bundle / "Contents" / "Info.plist"
        if not plist.exists():
            continue
        try:
            r = subprocess.run(
                ["/usr/libexec/PlistBuddy", "-c", "Print :NSMicrophoneUsageDescription", str(plist)],
                capture_output=True, timeout=5)
            if r.returncode == 0:
                continue
            subprocess.run(
                ["/usr/libexec/PlistBuddy", "-c",
                 f"Add :NSMicrophoneUsageDescription string {desc}", str(plist)],
                capture_output=True, timeout=5)
            subprocess.run(["codesign", "--force", "--sign", "-", str(bundle)],
                           capture_output=True, timeout=15)
            print(f"[shellframe] added NSMicrophoneUsageDescription → {bundle}", file=sys.stderr)
        except Exception as e:
            print(f"[shellframe] mic plist heal failed for {bundle}: {e}", file=sys.stderr)



def _win_app_identity() -> dict:
    """Windows: the app's own taskbar identity and window icon. Reported: on Windows the window and its taskbar
    button showed Python's icon. The app runs under pythonw.exe; pywebview takes the icon of the executable when it
    is given none, and the taskbar groups the window with every other Python program. An AppUserModelID of its own
    and icon.ico fix both. Elsewhere: nothing (the Mac app bundle has its icon)."""
    if not IS_WIN:
        return {}
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("h2ocloud.ShellBot")
    except Exception:
        _swallow("win-app-identity")
    ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.ico")
    try:
        takes_icon = "icon" in inspect.signature(webview.start).parameters
    except (TypeError, ValueError):
        takes_icon = False
    return {"icon": ico} if takes_icon and os.path.isfile(ico) else {}

def main():
    sf_trail.start(_dlog, TMP_DIR)
    os.environ.pop("SF_SID", None)      # inherited from the tab that started the app: the app is no tab
    sf_config.mark_app_process()
    _self_heal_venv()
    _ensure_mic_usage_plist()
    _ensure_single_instance()
    sf_trail.keep_faults()
    app_bundle.at_start(log=lambda m: _dlog("app", m))
    _prevent_app_nap()
    _apply_macos_app_identity()
    _patch_pywebview_cocoa_none_screen()
    api = Api()
    tab_delivery.STATE_FILE = CONFIG_DIR / "delivery_queue.json"
    import a2a_host
    a2a_host.start_followups(api)
    wake_watch.install(api._on_display_wake, api._on_display_sleep)
    html_path = Path(__file__).parent / "web" / "index.html"

    atexit.register(api.cleanup_all)
    def _exit_on_signal(signum, _frame):
        try:
            _dlog("lifecycle", f"signal {signum} → exiting pid={os.getpid()}")
        except Exception:
            pass
        api.cleanup_all()
        try:
            _release_pid_file()
        except Exception:
            pass
        os._exit(0)

    signal.signal(signal.SIGINT, _exit_on_signal)
    signal.signal(signal.SIGTERM, _exit_on_signal)

    win_cfg = load_config().get("window", {}) or {}
    create_kwargs = dict(
        title=APP_DISPLAY_NAME,
        url=str(html_path),
        js_api=api,
        width=int(win_cfg.get("width") or 1000),
        height=int(win_cfg.get("height") or 720),
        min_size=(640, 400),
        text_select=True,
        background_color="#1a1b26",
    )
    saved_x, saved_y = win_cfg.get("x"), win_cfg.get("y")
    pending_move = None
    if isinstance(saved_x, (int, float)) and isinstance(saved_y, (int, float)):
        if _coords_on_attached_screen(
            int(saved_x), int(saved_y),
            create_kwargs["width"], create_kwargs["height"],
        ):
            pending_move = (int(saved_x), int(saved_y))
        else:
            # Saved screen is gone — scrub so we don't stash stale coords
            try:
                with _CONFIG_LOCK:
                    cfg_now = load_config()
                    win = cfg_now.get("window", {}) or {}
                    win.pop("x", None)
                    win.pop("y", None)
                    cfg_now["window"] = win
                    save_config(cfg_now)
            except Exception:
                _swallow("main:6923")
            print(f"[shellframe] saved window position ({saved_x},{saved_y}) "
                  f"is off-screen — centering on primary.", file=sys.stderr)

    window = webview.create_window(**create_kwargs)
    sf_trail.watch_window(window)
    sf_trail.trail_js_api(window)
    js_guard.install(window, _dlog)
    api._window = window

    # Persist geometry on move/resize, debounced so rapid drag events don't
    _geom_state = {
        "x": pending_move[0] if pending_move else None,
        "y": pending_move[1] if pending_move else None,
        "width": create_kwargs["width"],
        "height": create_kwargs["height"],
        "timer": None,
    }
    _geom_lock = threading.Lock()

    def _flush_geom():
        try:
            def _mut(cfg):
                cfg["window"] = {
                    "x": _geom_state["x"],
                    "y": _geom_state["y"],
                    "width": _geom_state["width"],
                    "height": _geom_state["height"],
                }
            update_config(_mut)
        except Exception:
            _swallow("main._flush_geom:6952")

    def _schedule_flush():
        with _geom_lock:
            t = _geom_state.get("timer")
            if t:
                t.cancel()
            nt = threading.Timer(0.8, _flush_geom)
            nt.daemon = True
            _geom_state["timer"] = nt
            nt.start()

    def _on_moved(x, y):
        _geom_state["x"] = int(x)
        _geom_state["y"] = int(y)
        _schedule_flush()

    def _on_resized(w, h):
        _geom_state["width"] = int(w)
        _geom_state["height"] = int(h)
        _schedule_flush()

    try:
        window.events.moved += _on_moved
    except Exception:
        _swallow("main:6977")
    try:
        window.events.resized += _on_resized
    except Exception:
        _swallow("main:6981")

    def _on_closed_save_and_cleanup():
        try:
            _dlog("lifecycle", f"window closed → cleanup_and_exit pid={os.getpid()}")
        except Exception:
            pass
        with _geom_lock:
            t = _geom_state.get("timer")
            if t:
                t.cancel()
        _flush_geom()
        api.cleanup_and_exit()

    def _on_loaded():
        _apply_macos_app_identity()
        if pending_move is not None:
            try:
                window.move(pending_move[0], pending_move[1])
            except Exception as e:
                print(f"[shellframe] post-show move to {pending_move} "
                      f"failed: {e}", file=sys.stderr)
        try:
            if sys.platform == "darwin":
                from AppKit import NSApp
                from Foundation import NSOperationQueue
                MOVE_TO_ACTIVE_SPACE = 1 << 1
                def _apply_collection_behavior():
                    for w in NSApp.windows():
                        try:
                            w.setCollectionBehavior_(
                                w.collectionBehavior() | MOVE_TO_ACTIVE_SPACE
                            )
                        except Exception:
                            _swallow("_on_loaded._apply_collection_behavior:7028")
                NSOperationQueue.mainQueue().addOperationWithBlock_(
                    _apply_collection_behavior
                )
        except Exception as e:
            print(f"[shellframe] setCollectionBehavior failed: {e}",
                  file=sys.stderr)
        api._start_output_pusher()
        api._start_status_monitor()

    window.events.loaded += _on_loaded
    window.events.closed += _on_closed_save_and_cleanup

    _register_global_hotkey()
    api._start_command_watcher()
    api._start_api_server()
    api._start_frame_link()
    api._start_delay_scheduler()
    api._bot_memory_start()
    api._ops_start()
    api._even_sync()
    api._grok_sync()
    api._voice_control_sync()
    api._voice_mode_sync()
    api._stt_warm_start()
    api._computer_shots_start()
    # Telegram must not depend on the window rendering: a dialog or a stalled
    threading.Thread(target=api._autostart_bridge, daemon=True,
                     name="sf-bridge-autostart").start()
    webview.start(debug=("--debug" in sys.argv), **_win_app_identity())

    sf_trail.exiting("webview.start() returned: the window's loop ended")
    api.cleanup_all()
    try:
        _release_pid_file()
    except Exception:
        pass
    os._exit(0)


def _write_crash_log(exc: BaseException):
    """Dump traceback + recovery hint so users can diagnose startup failures.
    Windows under pythonw has no console, so printing isn't enough."""
    try:
        import traceback as _tb
        crash_file = Path.home() / ".shellframe-crash.log"
        with open(crash_file, "w", encoding="utf-8") as f:
            f.write(f"shellframe startup crash at {datetime.now().isoformat()}\n")
            f.write(f"python: {sys.executable}\n")
            f.write(f"cwd: {os.getcwd()}\n\n")
            _tb.print_exception(type(exc), exc, exc.__traceback__, file=f)
            f.write("\n\nRecover with:\n")
            f.write("  curl -fsSL https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.sh | bash\n")
        print(f"[shellframe] crash log written to {crash_file}", file=sys.stderr)
        if sys.platform == "darwin":
            try:
                subprocess.run([
                    "osascript", "-e",
                    'display dialog "ShellBot failed to start.\n\nRecover by running in Terminal:\n\ncurl -fsSL https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.sh | bash\n\nDetails: ~/.shellframe-crash.log" '
                    'with title "ShellBot" buttons {"OK"} default button 1'
                ], capture_output=True, timeout=30)
            except Exception:
                _swallow("_write_crash_log:7077")
    except Exception:
        _swallow("_write_crash_log:7079")


if __name__ == "__main__":
    sf_config.mark_app_process()
    try:
        main()
    except BaseException as e:
        _write_crash_log(e)
        raise
