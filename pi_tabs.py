"""Which pi session file belongs to which tab.

pi writes one JSONL per conversation into `<sessions>/<cwd-slug>/<ISO>_<id>.jsonl` and keeps no
record of which tab wrote it, so a tab is matched to its file through the session id ShellFrame
pins on the launch command (`--session-id <uuid>`, see launch_cmd.pin_pi_session_id). A tab
started before that pinning exists falls back to the old rule: the files this process created
after it started, newest write wins.

Two pi tabs in one cwd used to show each other's conversation, because both fell back to the
newest file in the folder. `note_tabs` is what tells them apart: it records the id each live tab
owns, and a file another live tab owns is never this tab's.

`session_file` takes the pane/start helpers from agent_status rather than importing it, so this
module stays importable from anywhere (agent_status imports it).
"""
import glob
import os
import re

# pi 的 session 檔：~/.pi/agent/sessions/<cwd-slug>/<ISO>_<uuid>.jsonl
# slug＝cwd 的 / 換成 - 再前後各包一層 -（/Users/alice → --Users-alice--）。
PI_SESSIONS = os.path.expanduser("~/.pi/agent/sessions")
_PI_FILE_TS_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})T(\d{2})-(\d{2})-(\d{2})-(\d{3})Z_")
_PI_FILE_ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}-\d{3}Z_(.+)\.jsonl$")
_PI_PINNED_RE = re.compile(
    r"--session-id[= ]([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})")
# 5 秒寬限：檔名時刻由 pi 自己蓋，與 process 起始差幾百 ms 是常態。
_START_GRACE_S = 5

# tmux_name → 這個活分頁認領的 session id（note_tabs 每輪狀態刷新重寫一份）。
_PI_TAB_IDS = {}


def note_tabs(owned: dict) -> None:
    """Replace the whole registry with {tmux_name: session id}: a tab that closed must stop keeping
    its file away from the others, so callers pass the live set, never one tab at a time."""
    _PI_TAB_IDS.clear()
    for name, sid in (owned or {}).items():
        if name and sid:
            _PI_TAB_IDS[str(name)] = str(sid).lower()


def slug_of(path: str) -> str:
    """pi's own rule for a session folder name: drop one leading / or \\, turn every /, \\ and : into -,
    wrap in --. /Users/alice -> --Users-alice--; C:\\Users\\alice -> --C--Users-alice-- (Windows)."""
    return "--" + re.sub(r"[/\\:]", "-", re.sub(r"^[/\\]", "", path)) + "--"


def cwd_slug(cwd: str) -> str:
    """pi 的 session 目錄名（slug_of），cwd 先展開 ~ 並取實際路徑。"""
    return slug_of(os.path.realpath(os.path.expanduser(cwd or "~")))


def file_epoch(name: str):
    """pi session 檔名裡的建立時刻 → epoch，認不得回 None。"""
    m = _PI_FILE_TS_RE.match(name or "")
    if not m:
        return None
    try:
        from datetime import datetime
        return datetime.fromisoformat("%sT%s:%s:%s.%sZ" % m.groups()).timestamp()
    except Exception:
        return None


def file_id(name: str) -> str:
    """The session id in a pi session file name (`<ISO>_<id>.jsonl`), lower-cased; "" when it has none."""
    m = _PI_FILE_ID_RE.match(name or "")
    return m.group(1).lower() if m else ""


def pinned_id(cmd: str) -> str:
    """The session id a launch command pins (`--session-id <uuid>`), lower-cased; "" when it pins none."""
    m = _PI_PINNED_RE.search(cmd or "")
    return m.group(1).lower() if m else ""


def _owned_elsewhere(path: str, tmux_name) -> bool:
    """Is this file the conversation another live pi tab owns?"""
    fid = file_id(os.path.basename(path))
    return bool(fid) and any(name != tmux_name and sid == fid
                             for name, sid in _PI_TAB_IDS.items())


def _safe_mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def session_file(worker: dict, sessions_root: str, pane_pid_fn, start_epoch_fn):
    """tab → pi 的 session JSONL，或 None。

    pi 不像 codex 一直握著檔案（append 完就關），所以 lsof 那條路沒有；macOS 也讀不到別的
    process 的 PI_SESSION_FILE（SIP 擋住 `ps -E`）。可用的錨點有兩個：分頁啟動指令上 pin 的
    `--session-id <uuid>`（檔名就是 `<ISO>_<id>.jsonl`），以及檔名裡的建立時刻——pi 開 session
    就用當下時間命名，對得上該 process 的啟動時間。

    pin 過的分頁（新開的分頁都是）：先認自己 id 的檔。分頁裡 `/new`、`/fork` 會換一個 id，所以
    「這個 process 起來之後才建立、又不屬於別的活分頁」的檔會接手；自己那份還在就讀自己那份。

    沒 pin 的（舊分頁）走老規則：只留「這個 process 起來之後才建立或寫過」的檔，取其中最新寫入
    的；但別的分頁認領的檔一律不拿。process 起來之後沒有建立也沒有寫過任何檔＝還沒開始對話，回
    None，不拿別的對話的檔。
    """
    import launch_cmd
    named = launch_cmd.pi_session_of(worker.get("cmd"), worker.get("cwd"))
    files = glob.glob(os.path.join(
        sessions_root, cwd_slug(worker.get("cwd")), "*.jsonl"))
    if not files:
        return named or None
    mine_id = pinned_id(worker.get("cmd"))
    own = {f for f in files if mine_id and file_id(os.path.basename(f)) == mine_id}
    tmux_name = worker.get("tmux_name")
    pane = pane_pid_fn(tmux_name) if tmux_name else None
    start = start_epoch_fn(pane) if pane else None
    pool = files
    if start:
        # 算這個 process 的：它起來之後才建立的檔，或它起來之後才寫過的檔（--resume 接著寫舊檔）。
        def mine(f):
            try:
                written = os.path.getmtime(f)
            except OSError:
                return False
            return ((file_epoch(os.path.basename(f)) or 0) >= start - _START_GRACE_S
                    or written >= start - _START_GRACE_S)
        pool = [f for f in files if mine(f) and not _owned_elsewhere(f, tmux_name)]
        if mine_id:
            # /new or /fork inside the tab: pi starts a new conversation in a new file. A file this
            # process created after it started, that is not this tab's own and not another tab's, takes
            # over — but only when it is the one being written now (written after this tab's own file),
            # or a tab that never left its conversation would follow another tab's /new.
            own_mtime = max((_safe_mtime(f) for f in own), default=None)
            newer = [f for f in pool if f not in own
                     and (file_epoch(os.path.basename(f)) or 0) >= start - _START_GRACE_S
                     and (own_mtime is None or _safe_mtime(f) > own_mtime)]
            if newer:
                pool = newer
            elif named and named in pool:
                pool = [named]
            elif own:
                pool = sorted(own)
        elif named:   # a file it created after starting (/new, /fork in the tab) wins; else the one it was started on
            pool = [f for f in pool if f != named
                    and (file_epoch(os.path.basename(f)) or 0) >= start - _START_GRACE_S] or [named]
        if not pool:
            return None
    elif named:
        return named
    try:
        return max(pool, key=os.path.getmtime)
    except (OSError, ValueError):
        return None