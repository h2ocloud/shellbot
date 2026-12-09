"""Which pi session file belongs to which tab.

pi writes one JSONL per conversation into `<sessions>/<cwd-slug>/<ISO>_<id>.jsonl` and keeps no
record of which tab wrote it, so a tab is matched to its file through the session id ShellFrame
pins on the launch command (`--session-id <uuid>`, see launch_cmd.pin_pi_session_id). A tab
started before that pinning exists falls back to the old rule: the files this process created
after it started, newest write wins.

`/new` in a tab makes a file that carries no tab's id, and the files cannot say which tab ran it
(when tab A runs it, A's and B's own files both stop being written). So the rule is:

* a tab that is the **only live pi tab in its folder** is matched by the v0.75.1 rule every round
  (`_by_rule`: its own pinned-id file, or a file its process created after it started and that is being
  written now; for an unpinned tab the newest file its process created or wrote). What it shows is
  re-picked each round, so a file another pi wrote (outside ShellBot) is left again as soon as the tab's
  own file is written; the result is remembered as the tab's **hold**, in memory only;
* while **two or more live pi tabs share the folder**, a tab keeps its hold and follows no other file,
  except its own pinned-id file when that is written after the hold (`/resume` back to it, or a hold that
  was another pi's file); a pinned tab with nothing to hold shows nothing; an unpinned one gets the old
  rule on the files no other live tab has (a guess when more than one qualifies: shown, not held);
* a file another live tab has (its pinned id or its hold) is never another tab's; the files of a tab that
  closed, and the files created while the folder was shared, are nobody's until something writes them
  again (`pi -c` in a new tab, `/resume`).

Nothing here is persisted: after an app start the rules run from the files, so a tab that followed its
own `/new` while alone shows its pinned conversation again if the folder is shared at that moment.
`note_tabs` is how the registry learns the live tabs (the whole live set each round).

`session_file` takes the pane/start helpers from agent_status rather than importing it, so this
module stays importable from anywhere (agent_status imports it).
"""
import glob
import os
import re
import threading
import time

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

# The live-tab registry (note_tabs rewrites it each state-refresh round). One lock, never held across
# a subprocess: callers read the pane/start first.
_LOCK = threading.RLock()
_now = time.time                 # the clock; tests replace it
_TABS = {}                       # tmux_name (or sid) -> {"id": pinned id or "", "slug": folder, "hold": file or ""}
_SHARED = {}                     # slug -> [from, to or None]: the last stretch two or more live pi tabs shared it
_RETIRED = {}                    # file path or pinned id -> when the tab that had it closed


def reset() -> None:
    """Forget everything (tests, and what an app start is)."""
    with _LOCK:
        _TABS.clear()
        _SHARED.clear()
        _RETIRED.clear()


def live_tabs() -> dict:
    """A copy of the registry, {tmux_name: {"id", "slug", "hold"}}."""
    with _LOCK:
        return {n: dict(e) for n, e in _TABS.items()}


def note_tabs(owned: dict) -> None:
    """Replace the whole registry with the live pi tabs: a tab that closed must stop keeping its file away
    from the others, so callers pass the live set, never one tab at a time.

    `owned` is {tmux_name: {"id": pinned id or "", "cwd": folder}}; the old {tmux_name: id} form still
    registers the id (no folder, so it never counts as sharing one). A tab already known keeps its hold."""
    with _LOCK:
        now = _now()
        fresh = {}
        for name, v in (owned or {}).items():
            if not name:
                continue
            name = str(name)
            if isinstance(v, dict):
                pid = str(v.get("id") or "").lower()
                slug = v.get("slug") or (cwd_slug(v["cwd"]) if v.get("cwd") else "")
            elif v:
                pid, slug = str(v).lower(), ""
            else:
                continue
            prev = _TABS.get(name)
            fresh[name] = {"id": pid, "slug": slug,
                           "hold": prev["hold"] if prev and prev["slug"] == slug else ""}
        for name, e in _TABS.items():
            if name not in fresh:                          # closed: what it had is nobody's until written again
                if e["hold"]:
                    _RETIRED[e["hold"]] = now
                if e["id"]:
                    _RETIRED[e["id"]] = now
        _TABS.clear()
        _TABS.update(fresh)
        count = {}
        for e in _TABS.values():
            if e["slug"]:
                count[e["slug"]] = count.get(e["slug"], 0) + 1
        for slug, n in count.items():
            if n > 1 and (slug not in _SHARED or _SHARED[slug][1] is not None):
                _SHARED[slug] = [now, None]
        for slug, w in _SHARED.items():
            if w[1] is None and count.get(slug, 0) < 2:
                w[1] = now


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


def _safe_mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _created(path: str) -> float:
    return file_epoch(os.path.basename(path)) or 0.0


def session_file(worker: dict, sessions_root: str, pane_pid_fn, start_epoch_fn):
    """tab → pi 的 session JSONL，或 None。

    pi 不像 codex 一直握著檔案（append 完就關），所以 lsof 那條路沒有；macOS 也讀不到別的
    process 的 PI_SESSION_FILE（SIP 擋住 `ps -E`）。可用的錨點有兩個：分頁啟動指令上 pin 的
    `--session-id <uuid>`（檔名就是 `<ISO>_<id>.jsonl`），以及檔名裡的建立時刻——pi 開 session
    就用當下時間命名，對得上該 process 的啟動時間。

    資料夾裡只有它一個活的 pi 分頁：每輪照 v0.75.1 的規則重選（_by_rule）。和別的 pi 分頁共用資料夾：
    守住單獨時最後選到的檔（hold），只有自己 pin 的檔寫得比它新才回自己的檔；別的檔一律不跟。
    細節見模組說明。
    """
    import launch_cmd
    cwd = worker.get("cwd")
    named = launch_cmd.pi_session_of(worker.get("cmd"), cwd)
    files = glob.glob(os.path.join(sessions_root, cwd_slug(cwd), "*.jsonl"))
    tmux_name = worker.get("tmux_name")
    key = tmux_name or worker.get("sid")          # the registry's key (main: _tmux_name or sid): a tab without tmux has only its sid
    if not files:
        return named or None
    pane = pane_pid_fn(tmux_name) if tmux_name else None
    start = start_epoch_fn(pane) if pane else None
    slug = cwd_slug(cwd)
    with _LOCK:
        me = _TABS.get(key) if key else None
        shared = any(n != key and e["slug"] == slug for n, e in _TABS.items())
        if not shared:
            path, _n = _by_rule(worker, files, named, start, key, slug, me)
            if me is not None:
                me["hold"] = path or ""
            return path
        path = _held(worker, files, named, key, me)
        if path or pinned_id(worker.get("cmd")):
            return path
        path, n = _by_rule(worker, files, named, start, key, slug, me)
        if me is not None and n == 1:              # one file qualifies: it is this tab's; more is a guess, not held
            me["hold"] = path
        return path


def _owned(f, key) -> bool:
    """Another live tab's file: its pinned id, or what it holds. The caller holds _LOCK."""
    fid = file_id(os.path.basename(f))
    return any(n != key and ((fid and e["id"] == fid) or e["hold"] == f) for n, e in _TABS.items())


def _quiet(f, slug, me) -> bool:
    """Nobody's yet: a file a closed tab had, or one created while the folder was shared, not written since
    (a tab's own hold never is). The caller holds _LOCK."""
    if me is not None and me["hold"] == f:
        return False
    m = _safe_mtime(f)
    t = _RETIRED.get(f) or _RETIRED.get(file_id(os.path.basename(f)))
    if t and m <= t:
        return True
    w = _SHARED.get(slug)
    return bool(w and w[1] is not None and w[0] - _START_GRACE_S <= _created(f) <= w[1] and m <= w[1])


def _held(worker, files, named, key, me):
    """The shared-folder rule: the hold, or this tab's own pinned-id file once it is written after it. The
    caller holds _LOCK."""
    mine_id = pinned_id(worker.get("cmd"))
    own = [f for f in files if mine_id and file_id(os.path.basename(f)) == mine_id]
    own_f = max(own, key=_safe_mtime) if own else ""
    hold = me["hold"] if me else ""
    if hold and (not os.path.exists(hold) or _owned(hold, key)):
        hold = ""
    if own_f and (not hold or _safe_mtime(own_f) > _safe_mtime(hold)):
        hold = own_f
    if not hold and named and os.path.exists(named) and not _owned(named, key):
        hold = named
    if me is not None:
        me["hold"] = hold
    return hold or None


def _by_rule(worker, files, named, start, key, slug, me):
    """The v0.75.1 rule, on the files no other live tab has and that are not quiet (_quiet).
    Returns (file or None, how many files it chose from). The caller holds _LOCK."""
    mine_id = pinned_id(worker.get("cmd"))
    own = {f for f in files if mine_id and file_id(os.path.basename(f)) == mine_id}
    if not start:
        if named:
            return named, 1
        pool = [f for f in files if f in own or not (_owned(f, key) or _quiet(f, slug, me))]
        return (max(pool, key=_safe_mtime), len(pool)) if pool else (None, 0)

    # 算這個 process 的：它起來之後才建立的檔，或它起來之後才寫過的檔（--resume 接著寫舊檔）。
    def mine(f):
        try:
            written = os.path.getmtime(f)
        except OSError:
            return False
        return ((file_epoch(os.path.basename(f)) or 0) >= start - _START_GRACE_S
                or written >= start - _START_GRACE_S)
    pool = [f for f in files if mine(f) and (f in own or not (_owned(f, key) or _quiet(f, slug, me)))]
    if mine_id:
        # /new or /fork inside the tab: pi starts a new conversation in a new file. A file this process created
        # after it started, that is not this tab's own and not another tab's, takes over, but only while it is
        # the one being written now (written after this tab's own file).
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
        return None, 0
    try:
        return max(pool, key=os.path.getmtime), len(pool)
    except (OSError, ValueError):
        return None, 0
