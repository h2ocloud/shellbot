"""Notice, while the app runs, that tabs lost their tmux session (the tmux server died, or a session ended).

Seen on v0.74.0: the tmux server died while the app kept running. Every tab still showed as idle or
stuck, and nothing told the person for three hours. The status monitor now asks tmux once per check
(one `list-sessions`, never one call per tab) which sessions exist; a tab whose session is missing on
two checks in a row is marked disconnected (the relaunch of a tab replaces its session for a moment),
and the person is told once per incident: when the first tabs go, not again while any stay gone.

A session that ends alone is a program that exited (`/exit`, a shell's `exit`; tmux also stops when its
last session ends): the tab drops out as before, with no notice. Only two or more sessions going in the
same check are an incident.


A slow or failing tmux (a timeout, an error that is not "no server") changes nothing: a live tab must
never be shown as lost because tmux was slow to answer.

中文摘要：App 開著時 tmux server 掛掉或某個分頁的 session 不見，狀態監控每輪只問 tmux 一次
（`list-sessions`），同一輪有兩個以上 session 不見才算事件，連兩輪不在的分頁標成 disconnected，整起事件只通知一次；
只有一個 session 自己結束（CLI 正常退出）照舊安靜消失。tmux 慢或回錯
（不是「沒有 server」）就什麼都不改。
"""
from __future__ import annotations

import subprocess

OK, GONE, UNKNOWN = "ok", "gone", "unknown"
CHECK_EVERY_S = 3.0          # one list-sessions per check; the monitor's pass is 0.6 s
CONFIRM = 2                  # missing on this many checks in a row before a tab is marked

# What tmux says when there is no server to answer (it exits when its last session ends, or was killed).
_NO_SERVER = ("no server running", "error connecting to", "connection refused",
              "no such file or directory", "server exited")


def probe(tmux: str | None, timeout: float = 3.0) -> tuple[str, set]:
    """One `list-sessions`: (OK, names) | (GONE, set()) when no server answers | (UNKNOWN, set())."""
    if not tmux:
        return UNKNOWN, set()
    try:
        r = subprocess.run([tmux, "list-sessions", "-F", "#{session_name}"],
                           capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError):
        return UNKNOWN, set()
    if r.returncode == 0:
        return OK, {ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()}
    err = (r.stderr or "").lower()
    if any(k in err for k in _NO_SERVER):
        return GONE, set()
    return UNKNOWN, set()


class Watch:
    """Per-tab miss counts across checks. Single-threaded (the status monitor's thread)."""

    def __init__(self, confirm: int = CONFIRM):
        self.confirm = confirm
        self._miss: dict[str, int] = {}
        self.flagged: set[str] = set()
        self.quiet: set[str] = set()                 # sessions that ended alone (the program exited): never flagged

    def observe(self, status: str, names: set, tabs: dict) -> tuple[list, list]:
        """`tabs`: sid -> tmux session name of each tmux-backed tab. Returns (newly lost, back again)."""
        for sid in [s for s in self._miss if s not in tabs]:
            self._miss.pop(sid, None)
        self.flagged &= set(tabs)                    # a closed tab leaves the incident
        self.quiet &= set(tabs)
        if status not in (OK, GONE):
            return [], []
        missing = {sid for sid, name in tabs.items() if not (status == OK and name in names)}
        started = [sid for sid in missing if sid not in self._miss and sid not in self.flagged and sid not in self.quiet]
        if len(started) == 1 and not [s for s in self._miss if s not in self.flagged]:
            self.quiet.add(started[0])               # one session ended alone: its program exited
        newly, back = [], []
        for sid in tabs:
            if sid not in missing:
                self._miss.pop(sid, None)
                self.quiet.discard(sid)
                if sid in self.flagged:
                    self.flagged.discard(sid)
                    back.append(sid)
                continue
            if sid in self.quiet:
                continue
            self._miss[sid] = self._miss.get(sid, 0) + 1
            if self._miss[sid] >= self.confirm and sid not in self.flagged:
                self.flagged.add(sid)
                newly.append(sid)
        return newly, back


def disconnected_row(sid: str, entry: dict, describe) -> dict:
    """The fields `sfctl list` and `sfctl state` share for a tab restored without its tmux session."""
    cmd = entry.get("cmd") or ""
    return {"sid": sid, "label": entry.get("label") or (cmd.split()[0] if cmd else sid),
            "agent_state": "disconnected", "agent_activity": "", "agent_blocked": "", "runs_on": describe(cmd)}


def state_row(sid: str, entry: dict, describe) -> dict:
    """`sfctl state` for a tab restored without its tmux session: disconnected, and needing attention."""
    return dict(disconnected_row(sid, entry, describe), last_error="", last_output_at=0, idle_for_s=-1,
                needs_attention=True)


def list_row(sid: str, entry: dict, describe, position: int, provider: str) -> dict:
    """`sfctl list` for a tab restored without its tmux session: never idle; `sfctl relaunch` brings it back."""
    return dict(disconnected_row(sid, entry, describe), position=position, cmd=entry.get("cmd") or "", alive=False,
                disconnected=True, bridge_enabled=bool(entry.get("bridge_enabled", True)), cols=0, rows=0,
                provider=provider, tmux_name=entry.get("tmux_name") or "")


def notice_text(labels: list[str], server_gone: bool, ui) -> str:
    """The one message of an incident. `ui(en, zh)` picks the person's language."""
    n = len(labels)
    shown = ", ".join(labels[:8]) + (f" (+{n - 8})" if n > 8 else "")
    shown_zh = "、".join(labels[:8]) + (f"（另 {n - 8} 個）" if n > 8 else "")
    if server_gone:
        return ui(f"The tmux server stopped: {n} tab(s) are disconnected ({shown}). They are kept; "
                  f"reconnect each from its tab, or with `sfctl relaunch <tab>`, to resume its conversation.",
                  f"tmux server 停了：{n} 個分頁斷線（{shown_zh}）。分頁都還留著；在分頁上按重新連線，"
                  f"或用 `sfctl relaunch <分頁>`，就會接回原本的對話。")
    return ui(f"{n} tab(s) lost their tmux session and are disconnected ({shown}). They are kept; "
              f"reconnect from the tab, or with `sfctl relaunch <tab>`, to resume the conversation.",
              f"{n} 個分頁的 tmux session 不見了，已標為斷線（{shown_zh}）。分頁都還留著；在分頁上按重新連線，"
              f"或用 `sfctl relaunch <分頁>`，就會接回原本的對話。")
