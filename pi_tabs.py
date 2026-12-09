"""Which pi session file belongs to which tab.

pi writes one JSONL per conversation into `<sessions>/<cwd-slug>/<ISO>_<id>.jsonl` and keeps no
record of which tab wrote it, so a tab is matched to its file through the session id ShellFrame
pins on the launch command (`--session-id <uuid>`, see launch_cmd.pin_pi_session_id). A tab
started before that pinning exists falls back to the old rule: the files this process created
after it started, newest write wins.

`/new` in a tab makes a file that carries no tab's id, and the files cannot say which tab ran it
(when tab A runs it, A's and B's own files both stop being written). So the rule is:

* every live pi tab keeps an **anchor**, the file it was last matched to (its own pinned-id file at
  first), and keeps showing it;
* a newer file is followed only when the tab is the **only live pi tab in its folder**, and only a
  file created after the folder was last shared by two tabs ("alone since"; the registry start counts
  as that moment for every folder after an app start);
* a file another live tab owns (its pinned id or its anchor) is never another tab's, and one a tab that
  closed or moved off had (a "retired claim") is never followed as a `/new`;
* with no anchor to keep, the old rule picks the file; when other live tabs share the folder and more
  than one file qualifies the pick is a guess: it is shown, marked ambiguous, and never persisted.

`note_tabs` is how the registry learns the live tabs (the whole live set each round); main.py keeps the
anchor in the manifest (`pi_anchor`, only an unambiguous one: `persistable_anchor`). A later source that
records which tab wrote a file can feed the anchor before the rules above run.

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
_TABS = {}                       # tmux_name -> {"id": pinned id or "", "slug": folder, "anchor": file or "",
                                 #               "ambiguous": the last result was a guess}
_ALONE = {}                      # slug -> the last moment a second live pi tab was seen in that folder
_STARTED = None                  # when the registry first heard of the live tabs (= app start)
_RETIRED_FILES = {}              # path -> tmux_name that had it as anchor and no longer does (closed, or moved on)
_RETIRED_IDS = {}                # pinned id -> tmux_name that closed


def reset() -> None:
    """Forget everything (tests, and what an app start is)."""
    with _LOCK:
        _TABS.clear()
        _ALONE.clear()
        _RETIRED_FILES.clear()
        _RETIRED_IDS.clear()
        global _STARTED
        _STARTED = None


def live_tabs() -> dict:
    """A copy of the registry, {tmux_name: {"id", "slug", "anchor", "ambiguous"}}."""
    with _LOCK:
        return {n: dict(e) for n, e in _TABS.items()}


def note_tabs(owned: dict) -> None:
    """Replace the whole registry with the live pi tabs: a tab that closed must stop keeping its file away
    from the others, so callers pass the live set, never one tab at a time.

    `owned` is {tmux_name: {"id": pinned id or "", "cwd": folder, "anchor": manifest anchor or ""}}; the old
    {tmux_name: id} form still registers the id (no folder, so it never counts as sharing one). A tab
    already in the registry keeps the anchor the registry holds; the one passed in only seeds a new tab."""
    global _STARTED
    with _LOCK:
        now = _now()
        if _STARTED is None:
            _STARTED = now
        fresh = {}
        for name, v in (owned or {}).items():
            if not name:
                continue
            name = str(name)
            if isinstance(v, dict):
                sid, anchor = str(v.get("id") or "").lower(), str(v.get("anchor") or "")
                slug = v.get("slug") or (cwd_slug(v["cwd"]) if v.get("cwd") else "")
            elif v:
                sid, anchor, slug = str(v).lower(), "", ""
            else:
                continue
            prev = _TABS.get(name)
            if prev and prev["slug"] == slug:
                anchor = prev["anchor"]
            elif prev:                                     # it moved to another folder
                _ALONE[prev["slug"]] = _ALONE[slug] = now
            fresh[name] = {"id": sid, "slug": slug, "anchor": anchor,
                           "ambiguous": bool(prev and prev["slug"] == slug and prev["ambiguous"])}
        for name, e in _TABS.items():
            if name not in fresh:                          # closed: what it had is nobody's
                if e["anchor"]:
                    _RETIRED_FILES[e["anchor"]] = name
                if e["id"]:
                    _RETIRED_IDS[e["id"]] = name
                if e["slug"]:
                    _ALONE[e["slug"]] = now
        _TABS.clear()
        _TABS.update(fresh)
        seen = {}
        for e in _TABS.values():
            if e["slug"]:
                seen[e["slug"]] = seen.get(e["slug"], 0) + 1
        for slug, n in seen.items():
            if n > 1:
                _ALONE[slug] = now


def persistable_anchor(tmux_name, default: str = "") -> str:
    """The anchor the manifest may keep for this tab: one that exists and was matched unambiguously, else "".
    A tab the registry has not seen yet keeps what the manifest restored (`default`)."""
    with _LOCK:
        e = _TABS.get(str(tmux_name)) if tmux_name else None
        anchor = default if e is None else ("" if e["ambiguous"] else e["anchor"])
    return anchor if anchor and os.path.exists(anchor) else ""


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

    規則（細節見模組說明）：分頁先認自己的錨點（上次對上的檔；沒有就是自己 pin 的 id 的檔，或啟動
    指令上的 `--session <檔>`），只有「這個資料夾裡只剩它一個活的 pi 分頁」時，才改跟「資料夾上次有
    兩個分頁之後才建立」的新檔（`/new`、`/fork`）。檔案分不出是哪個分頁下的 `/new`，所以兩個以上分頁
    共用資料夾時誰都不跟。沒有錨點可守時走老規則：這個 process 起來之後建立或寫過的檔，取最新寫入
    的，別個活分頁認領的檔一律不拿；資料夾裡還有別的分頁、又不只一個檔合格，就是猜的（回傳、不持久化）。
    process 起來之後沒有建立也沒有寫過任何檔＝還沒開始對話，回 None。
    """
    import launch_cmd
    cwd = worker.get("cwd")
    named = launch_cmd.pi_session_of(worker.get("cmd"), cwd)
    files = glob.glob(os.path.join(sessions_root, cwd_slug(cwd), "*.jsonl"))
    tmux_name = worker.get("tmux_name")
    key = tmux_name or worker.get("sid")          # the registry's key (main: _tmux_name or sid): a tab without tmux has only its sid
    if not files:
        with _LOCK:
            e = _TABS.get(key) if key else None
            if e and e["anchor"] and not os.path.exists(e["anchor"]):
                e["anchor"] = ""
        return named or None
    pane = pane_pid_fn(tmux_name) if tmux_name else None
    start = start_epoch_fn(pane) if pane else None
    with _LOCK:
        path, guess = _pick(worker, files, named, start, key, cwd_slug(cwd))
        e = _TABS.get(key) if key else None
        if e is not None:
            e["ambiguous"] = guess
            if path and not guess:
                if e["anchor"] and e["anchor"] != path:
                    _RETIRED_FILES[e["anchor"]] = key
                e["anchor"] = path
    return path


def _pick(worker, files, named, start, name, slug):
    """(file or None, guess) for one tab; the caller holds _LOCK."""
    me = _TABS.get(name) if name else None
    others = [e for n, e in _TABS.items() if n != name]
    taken_ids = {e["id"] for e in others if e["id"]}
    taken_files = {e["anchor"] for e in others if e["anchor"]}
    shared = any(e["slug"] == slug for e in others)

    def owned(f):              # another live tab's file
        fid = file_id(os.path.basename(f))
        return f in taken_files or bool(fid and fid in taken_ids)

    def retired(f):            # a file a tab that is gone (or moved on) had: never followed, but a tab
        fid = file_id(os.path.basename(f))   # the user opens on it again (`pi -c`) still finds it by rule 4
        return (_RETIRED_FILES.get(f, name) != name
                or bool(fid and _RETIRED_IDS.get(fid, name) != name))

    # 1. the anchor: where the tab was last matched, else its own pinned-id file, else the file it was started on
    anchor = me["anchor"] if me else ""
    if anchor and not os.path.exists(anchor):              # moved or deleted: dropped, never written back
        if me:
            me["anchor"] = ""
        anchor = ""
    if anchor and owned(anchor):
        anchor = ""
    mine_id = pinned_id(worker.get("cmd"))
    own = next((f for f in files if mine_id and file_id(os.path.basename(f)) == mine_id), "")
    base = anchor or own or (named if named and os.path.exists(named) else "")
    if base:
        # 2./3. a newer file: only when the tab is alone in the folder, and only one made since it last was not
        # (a tab with no known process start, e.g. without tmux, drops only the "after it started" clause)
        if not shared:
            since = _ALONE.get(slug, _STARTED or 0.0)
            base_m = _safe_mtime(base)
            newer = [f for f in files if f != base and not owned(f) and not retired(f)
                     and (not start or _created(f) >= start - _START_GRACE_S) and _created(f) >= since
                     and _safe_mtime(f) > base_m]
            if newer:
                return max(newer, key=_safe_mtime), False
        return base, False
    # 4. nothing to keep: the old rule, on the files nobody else has
    pool = [f for f in files if not owned(f)]
    if start:
        # the ones this process made after it started, or wrote after it started (--resume writes an old file)
        pool = [f for f in pool if _created(f) >= start - _START_GRACE_S
                or _safe_mtime(f) >= start - _START_GRACE_S]
    if not pool or (shared and mine_id):
        # a pinned tab that has not written its own file yet has no conversation to show: with other tabs
        # in the folder, the files left are theirs (a /new of theirs has no id), so show nothing
        return None, False
    return max(pool, key=_safe_mtime), shared and len(pool) > 1
