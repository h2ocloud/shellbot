"""Notice, while the app runs, that tabs lost their tmux session (the tmux server died, or a session ended).

Seen on v0.74.0: the tmux server died while the app kept running. Every tab still showed as idle or
stuck, and nothing told the person for three hours. The status monitor now asks tmux once per check
(one `list-sessions`, never one call per tab) which sessions exist; a tab whose session is missing on
two checks in a row is classified (the table below) and the person is told once per incident: not once
per tab, and not again for tabs already marked.

State table — what happens to a tab whose tmux session is missing on CONFIRM checks in a row
(the status monitor's last status per tab decides; the attached client prints `[exited]` for a normal
exit, a kill-session and a killed program alike, so the client output cannot tell them apart):

  server answers (OK) + last status `working`  -> KILLED WHILE WORKING: disconnected (banner +
      Reconnect, kept in the manifest, `sfctl list/state` say disconnected), one push per incident
  server answers (OK) + anything else          -> ENDED NORMALLY: no banner, no push, the Session is
      marked ended and the next manifest write drops it — it never comes back as a ghost. Two tabs
      ending in the same check are two normal exits (the old "2+ in one pass = incident" rule is gone)
  server GONE, 2+ tabs                     -> every tab disconnected, one push (today's behaviour)
  server GONE, exactly one tab             -> the last tab exited (tmux stops with its last session):
      classify that one tab by its status like above
  server UNKNOWN / tmux slow or failing    -> nothing changes; a live tab is never shown as lost

A slow or failing tmux (a timeout, an error that is not "no server") changes nothing: a live tab must
never be shown as lost because tmux was slow to answer.

中文摘要：App 開著時 tmux server 掛掉或某個分頁的 session 不見，狀態監控每輪只問 tmux 一次
（`list-sessions`），連兩輪不在的分頁依「最後一個已知狀態」分類：working＝被殺掉（標 disconnected，
整起事件只通知一次）；其他＝正常結束（安靜消失、不推播、不留在 manifest，不會變幽靈）；
server 整個不見（2 個以上分頁）＝全部 disconnected、通知一次；只剩一個分頁＝照它的狀態分類。tmux 慢或回錯（不是「沒有 server」）就什麼都不改。
"""
from __future__ import annotations

import subprocess

OK, GONE, UNKNOWN = "ok", "gone", "unknown"
CHECK_EVERY_S = 3.0
CONFIRM = 2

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
    """Per-tab miss counts across checks. Single-threaded (the status monitor's thread).

    `observe` returns (newly lost, back again, ended): a tab is newly lost when the server is GONE
    with 2+ tabs, or when the server answers and its last known status was `working` (killed while
    working); anything else that vanishes is an ended tab (no banner, no push, dropped from the
    manifest). GONE with exactly one tab is classified by that tab's status (the last tab exited)."""

    def __init__(self, confirm: int = CONFIRM):
        self.confirm = confirm
        self._miss: dict[str, int] = {}
        self.flagged: set[str] = set()
        self.ended: set[str] = set()                  # ended normally: never flagged, never pushed

    def observe(self, status: str, names: set, tabs: dict, statuses: dict | None = None) -> tuple[list, list, list]:
        """`tabs`: sid -> tmux session name of each tmux-backed tab; `statuses`: sid -> the last status
        the status monitor saw for that tab (None = no classification, the old single-exit rule).
        Returns (newly lost, back again, ended)."""
        for sid in [s for s in self._miss if s not in tabs]:
            self._miss.pop(sid, None)
        self.flagged &= set(tabs)
        self.ended &= set(tabs)
        if status not in (OK, GONE):
            return [], [], []
        missing = {sid for sid, name in tabs.items() if not (status == OK and name in names)}
        # GONE with exactly one tab: the last tab exited (tmux stops with its last session), so that
        # one tab is classified by its status like any other; GONE with 2+ tabs keeps today's rule.
        single = status == GONE and len(tabs) == 1
        if statuses is None:                           # no per-tab status: the old "2+ in one pass" rule
            started = [sid for sid in missing if sid not in self._miss and sid not in self.flagged and sid not in self.ended]
            if len(started) == 1 and not [s for s in self._miss if s not in self.flagged]:
                self.ended.add(started[0])
        newly, back, ended = [], [], []
        for sid in tabs:
            if sid not in missing:
                self._miss.pop(sid, None)
                self.ended.discard(sid)
                if sid in self.flagged:
                    self.flagged.discard(sid)
                    back.append(sid)
                continue
            if sid in self.ended:
                continue
            if statuses is not None and (status == OK or single):
                # the server answers (or this is the last tab): classify on the last status seen
                if sid not in self._miss and (statuses.get(sid) or {}).get("state") != "working":
                    self.ended.add(sid)
                    ended.append(sid)
                    continue
            self._miss[sid] = self._miss.get(sid, 0) + 1
            if self._miss[sid] >= self.confirm and sid not in self.flagged:
                self.flagged.add(sid)
                newly.append(sid)
        return newly, back, ended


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
