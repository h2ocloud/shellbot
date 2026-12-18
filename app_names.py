"""The names of the apps on this Mac, and the words people say when they operate it, as hints for speech recognition.

Speech engines mishear English app names inside a Chinese sentence ("Chrome" becomes 「狂」, "Notes" 「腦子」). Both
engines take a short list of words to expect: Apple's SpeechAnalyzer as contextual strings (sf-speech --context-file),
whisper as part of its initial prompt (stt_server.language_for). This module only builds that list.

Only names: the `.app` bundle names found in /Applications, /System/Applications, its Utilities folder and
~/Applications (one level, plus one level of subfolders), and a fixed list of common words. Nothing is read from
inside a bundle or a file, nothing leaves the Mac (standard library only, no network), and the result is kept for the
process: calling names() twice costs nothing the second time. A leaf module: it imports nothing of ShellBot.

中文摘要：給語音辨識用的「App 名稱」詞表：Chrome 被聽成「狂」、Notes 被聽成「腦子」時，Apple 辨識拿它當
contextual strings、whisper 放進 prompt。只收 /Applications 等資料夾裡 .app 的名字（不讀任何檔案內容）加一份固定的
常用字；只用標準函式庫、不連網，結果在程式存活期間快取。
"""
import os
import threading
from pathlib import Path

# Said when operating a Mac, most useful first: whisper's hint keeps only the first few of these. This app's own names
# lead ("switch back to ShellBot").
COMMON = (
    "ShellBot", "ShellFrame", "Chrome", "Safari", "Finder", "Notes", "Downloads", "Desktop", "Documents", "GitHub", "Terminal",
    "System Settings", "Mail", "Calendar", "Messages", "Music", "Photos", "Preview", "Slack", "Notion", "Zoom",
    "YouTube", "Google", "Gmail", "Firefox", "Spotlight", "Dock", "Xcode", "Word", "Excel", "PowerPoint",
    "Telegram", "LINE", "Obsidian", "Figma",
)
FOLDERS = (
    Path("/Applications"),
    Path("/System/Applications"),
    Path("/System/Applications/Utilities"),
    Path.home() / "Applications",
)
MAX_NAME = 40          # longer names are not something a person says
_cache = {}
_lock = threading.Lock()


def _bundles(folder: Path):
    """The `.app` names in `folder` and in each subfolder one level down (a vendor's folder such as Utilities)."""
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name)
    except OSError:
        return
    subfolders = []
    for e in entries:
        if e.name.startswith("."):
            continue
        if e.name.endswith(".app"):
            yield e.name[:-4]
        elif e.is_dir(follow_symlinks=False):
            subfolders.append(e.path)
    for sub in subfolders:
        try:
            for e in sorted(os.scandir(sub), key=lambda e: e.name):
                if e.name.endswith(".app") and not e.name.startswith("."):
                    yield e.name[:-4]
        except OSError:
            continue


def _usable(name: str) -> bool:
    """Not a name people say: empty, long, with a control character, or an installer's own helper."""
    return (bool(name.strip()) and len(name) <= MAX_NAME and name.isprintable()
            and not any(w in name.lower() for w in ("uninstall", "helper")))


def _build(folders) -> list:
    seen, out = set(), []
    pools = [COMMON]
    for folder in folders:
        pools.append(tuple(_bundles(Path(folder))))
    for pool in pools:
        for name in pool:
            name = name.strip()
            key = name.casefold()
            if key in seen or not _usable(name):
                continue
            seen.add(key)
            out.append(name)
    return out


def names(limit: int = None, folders=None) -> list:
    """De-duplicated app names, the common words first, then the installed apps in folder order. `limit` keeps only
    the first ones. `folders` (tests) replaces the standard folders and is not cached."""
    if folders is not None:
        found = _build(folders)
    else:
        with _lock:
            if "names" not in _cache:
                _cache["names"] = _build(FOLDERS)
            found = _cache["names"]
    return list(found[:limit] if limit is not None and limit >= 0 else found)


def forget() -> None:
    """Drop the kept list (an app was installed; tests)."""
    with _lock:
        _cache.clear()
