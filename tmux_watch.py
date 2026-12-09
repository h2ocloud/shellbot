"""Notice, while the app runs, that tabs lost their tmux session (the tmux server died, or a session ended).

Seen on v0.74.0: the tmux server died while the app kept running. Every tab still showed as idle or
stuck, and nothing told the person for three hours. The status monitor now asks tmux once per check
(one `list-sessions`, never one call per tab) which sessions exist; a tab whose session is missing on
two checks in a row is classified (the table below) and the person is told once per incident: not once
per tab, and not again for tabs already marked.

State table — what happens to a tab whose tmux session is missing (the last state the app knew for
the tab decides: the status monitor's verdict and every hook event, kept apart from the display cache,
which hooks and refreshes clear; the attached client prints `[exited]` for a normal exit, a
kill-session and a killed program alike, so the client output cannot tell them apart):

  server answers (OK) + last state idle / done + it is the only tab missing and not yet
      flagged, and was so on every check since it went missing + no check was GONE while it was
      missing -> ENDED NORMALLY: no banner, no push, the Session is marked ended, dropped from the
      manifest and removed from the app (`Api._forget_session`, the helper close_session uses; it kills
      nothing, and its id is never handed out again) — it never comes back as a ghost
  server answers (OK) + 2+ tabs missing and not yet flagged (whatever their last state) -> as before
      this classification (v0.75.0): every one disconnected, one push. A killed server or a stray kill
      takes many tabs at once, idle ones too, and those must stay; the cost is that two tabs exiting
      normally within the same check (3 s) are kept as two disconnected rows with one push
  server answered (OK) but was GONE on an earlier check while the tab was missing (the server was
      killed and a new one started) -> disconnected, one push; never ended
  server answers (OK) + last state working / stuck / decision -> KILLED WHILE WORKING: disconnected
      (banner + Reconnect, kept in the manifest, `sfctl list/state` say disconnected), one push per
      incident. Decision is waiting for a person's choice, not an end, and after Allow the state stays
      decision while the tool runs (there is no PostToolUse hook); the cost is that a CLI closed while its
      screen shows a menu stays as a disconnected row with one push
  server answers (OK) + no known state (just restored, status detection off and no hooks, unknown)
      -> disconnected and one push, like a killed tab: a tab is never dropped on a guess
  server GONE, 2+ tabs                     -> every tab disconnected, one push
  server GONE, exactly one tab             -> the last tab exited, or the server was killed: the two
      cannot be told apart, so it is never dropped. Idle / done: disconnected quietly (banner, kept in
      the manifest, no push); working, stuck, decision or unknown: disconnected and one push. The same
      when a check saw the server GONE while the tab was missing and a new server answers on a later
      check before the tab is flagged (without a GONE check the server-answers rows above apply)
  server UNKNOWN / tmux slow or failing    -> nothing changes; a live tab is never shown as lost

A missing tab is judged on every check until it is flagged (CONFIRM checks): a CLI that exits normally
can send its last hook (SessionEnd -> done) just after its session is gone; it still ends only under the
same conditions (alone, server answering, no GONE while missing). A tab classified as ended whose attached
client has not noticed the exit yet is not marked; the next check classifies it again.

A slow or failing tmux (a timeout, an error that is not "no server") changes nothing: a live tab must
never be shown as lost because tmux was slow to answer.

中文摘要：App 開著時 tmux server 掛掉或某個分頁的 session 不見，狀態監控每輪只問 tmux 一次
（`list-sessions`），不在的分頁依「App 最後知道的狀態」分類（狀態監控的判斷＋每個 hook 事件，另外存一份，
不用會被 hook 清掉的顯示快取）：閒置／完成，而且是唯一一個不見、還沒標斷線的分頁，server 有回應，
不見的期間也沒有一輪 server 整個不見＝正常結束（安靜消失、不推播、不留在 manifest）；同一輪兩個以上分頁不見
＝照 v0.75.0，全部 disconnected、通知一次（兩個分頁 3 秒內各自正常結束也會留兩列）；working／stuck／等選擇＝被殺掉
（標 disconnected，整起事件只通知一次；等選擇是在等人選，按了允許之後工具跑多久狀態就停在等選擇多久）；不知道狀態＝也當被殺掉處理，絕不憑猜測移除；server 整個不見（2 個
以上分頁）＝全部 disconnected、通知一次；只剩一個分頁＝分不出是最後一個正常結束還是 server 被殺，一律留著：
閒置／完成的安靜標 disconnected，其他的標 disconnected 並通知（不見期間有一輪看到 server 不見、之後新 server
有回應也一樣）。tmux 慢或回錯就什麼都不改。
"""
from __future__ import annotations

import subprocess

OK, GONE, UNKNOWN = "ok", "gone", "unknown"
CHECK_EVERY_S = 3.0
CONFIRM = 2
# the last state a vanished tab had: these mean it ended normally; anything else (working, stuck,
# decision, no known state) is treated as killed — a tab is never dropped from the list on a guess.
# Decision is not an end: it waits for a choice, and after Allow it stays while the tool runs.
ENDED_STATES = ("idle", "done")
# A program put in the tab table less than this long ago has no known state for this watch: when it vanishes it is
# kept, marked disconnected and reported, never taken for a normal end. What the app knows of it then is not its own
# word: the program it replaced may still send a hook (Claude's SessionEnd comes when the old process exits, after the
# new one is put there), and a screen read in its first seconds can show a prompt just before a `--resume` that
# finds nothing or a broken update makes it exit. 30 s covers a CLI start that fails (a few seconds), a late hook
# (sfctl's command files are noticed within about 2 s) and the two checks (6 s) before a tab is marked, with room to
# spare; it is also what `Session._note_exit` calls a command that did not stay up. The first check that finds a tab
# gone comes up to one check after it went, so a tab found gone within FRESH_SEEN_S is held as unknown until it is
# back or closed (Api._tmux_watch_tick), including the checks before it is marked, which come after FRESH_S.
FRESH_S = 30.0
FRESH_SEEN_S = FRESH_S + CHECK_EVERY_S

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

    `observe` returns (newly lost, back again, ended): see the state table above. A tab flagged
    without a notice (the last tab, idle, server gone) is in `quiet` as well as in `flagged`."""

    def __init__(self, confirm: int = CONFIRM):
        self.confirm = confirm
        self._miss: dict[str, int] = {}
        self.flagged: set[str] = set()
        self.quiet: set[str] = set()                  # flagged, but no notice for it
        self.ended: set[str] = set()                  # ended normally: never flagged, never pushed
        self._gone_seen: set[str] = set()             # missing on a GONE check during this disappearance
        self._crowd: set[str] = set()                 # missing with another unjudged tab during this disappearance

    def forget_ended(self, sid: str) -> None:
        """The caller could not mark `sid` ended yet (its attached client still runs): judge it again."""
        self.ended.discard(sid)

    def observe(self, status: str, names: set, tabs: dict, statuses: dict | None = None) -> tuple[list, list, list]:
        """`tabs`: sid -> tmux session name of each tmux-backed tab; `statuses`: sid -> {"state": the
        last state the app knew for that tab} (None = no classification, the old single-exit rule).
        Returns (newly lost, back again, ended)."""
        for sid in [s for s in self._miss if s not in tabs]:
            self._miss.pop(sid, None)
        self.flagged &= set(tabs)
        self.quiet &= self.flagged
        self.ended &= set(tabs)
        self._gone_seen &= set(tabs)
        self._crowd &= set(tabs)
        if status not in (OK, GONE):
            return [], [], []
        missing = {sid for sid, name in tabs.items() if not (status == OK and name in names)}
        if status == GONE:
            self._gone_seen |= missing
        # tabs missing and not yet judged (not flagged, not ended): a tab ends normally only when it is
        # the only one, so a kill that takes several tabs at once keeps them all (the v0.75.0 rule).
        pending = [sid for sid in missing if sid not in self.flagged and sid not in self.ended]
        if len(pending) > 1:                           # sticky: once missing with another, never ended
            self._crowd |= set(pending)
        if statuses is None:                           # no per-tab status: the old "2+ in one pass" rule
            started = [sid for sid in missing if sid not in self._miss and sid not in self.flagged and sid not in self.ended]
            if len(started) == 1 and not [s for s in self._miss if s not in self.flagged]:
                self.ended.add(started[0])
        newly, back, ended = [], [], []
        for sid in tabs:
            if sid not in missing:
                self._miss.pop(sid, None)
                self.ended.discard(sid)
                self._gone_seen.discard(sid)
                self._crowd.discard(sid)
                if sid in self.flagged:
                    self.flagged.discard(sid)
                    self.quiet.discard(sid)
                    back.append(sid)
                continue
            if sid in self.ended:
                continue
            calm = statuses is not None and (statuses.get(sid) or {}).get("state") in ENDED_STATES
            if calm and status == OK and sid not in self.flagged and pending == [sid] \
                    and sid not in self._gone_seen and sid not in self._crowd:
                # the server answers, the tab was idle, it is the only tab missing (and was alone all
                # the while) and the server never went away meanwhile: it ended normally. Also on a
                # later check before it is flagged: a CLI that exits normally can send its last hook
                # (SessionEnd) just after its session is gone, and must not then come back as a ghost.
                self._miss.pop(sid, None)
                self.ended.add(sid)
                ended.append(sid)
                continue
            self._miss[sid] = self._miss.get(sid, 0) + 1
            if self._miss[sid] >= self.confirm and sid not in self.flagged:
                self.flagged.add(sid)
                # the last tab with the server gone (even if a new one answers by now): the last tab
                # exited, or the server was killed — kept, and quiet when it was idle.
                if calm and len(tabs) == 1 and sid in self._gone_seen:
                    self.quiet.add(sid)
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
