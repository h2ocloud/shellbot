"""Api mixin — Agent 狀態域（God-class 分批拆解 第二批）.

hook 事件驅動的精確狀態、狀態 hook 安裝開關、定期狀態監看。

行為與搬家前相同（僅搬家）；main.py 的全域經 api_host 的 late-bound `main` 取得。
"""

from __future__ import annotations
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import agent_status
import bridge_home
import desk_turns
import desktop_notify
import sf_config
import sf_log
import sf_notify
import sf_lang
import tab_delivery
import tmux_sessions
import tmux_watch
from api_host import main

_IS_WIN = sys.platform == "win32"


_AUTO_STATUS = [0.0, True]
_PANE_END = "@@SF_PANE_END@@"


def capture_panes_tail(names, lines=20, timeout=3) -> dict:
    """{tmux session name: the last `lines` lines of its pane} for several tabs with ONE tmux
    fork (`capture-pane A ; display-message A END ; capture-pane B …`). The monitor forked one
    `tmux capture-pane` per tab that printed, every 0.6 s pass (five working tabs: ~8 forks/s).
    Measured on a private tmux server (docs/perf-2026-12-08.md): 5 panes 27.6 → 5.9 ms a pass,
    26 panes 244 → 12 ms; 100 passes of 5 panes cost 2.3 s of child CPU one-by-one, 0.5 s batched.
    tmux stops at the first command that fails (a pane that is gone): what ran before it is kept,
    that pane is left out, and the rest are asked again. A name missing from the result is the
    caller's to read on its own, as before."""
    out = {}
    todo = [n for n in dict.fromkeys(names) if n]
    while len(todo) > 1:
        args = ["tmux"]
        for i, n in enumerate(todo):
            if i:
                args.append(";")
            args += ["capture-pane", "-t", tmux_sessions.pane_target(n), "-p", ";", "display-message", "-p", "-t", tmux_sessions.pane_target(n), _PANE_END]
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        except Exception:
            return out
        parts = r.stdout.split(_PANE_END + "\n")
        done = parts[:-1]
        for n, text in zip(todo, done):
            out[n] = "\n".join(text.rstrip().splitlines()[-lines:])
        if r.returncode == 0 and len(done) == len(todo):
            break
        todo = todo[len(done) + 1:]
    return out


class StatusApiMixin:
    @staticmethod
    def _status_settings() -> dict:
        try:
            return main.load_config().get("settings", {}) or {}
        except Exception:
            return {}

    @staticmethod
    def _auto_status_enabled() -> bool:
        now = time.time()
        if now - _AUTO_STATUS[0] < 5.0:
            return _AUTO_STATUS[1]
        val = StatusApiMixin._status_settings().get("auto_status_detect", True) is not False
        _AUTO_STATUS[:] = [now, val]
        return val

    STATUS_FORCE_REFRESH = 15.0
    STATUS_SETTLED_REFRESH = 25.0
    _SETTLED_STATES = ("idle", "done", "", None)

    @classmethod
    def _status_reusable(cls, c, out_ts: float, now: float) -> bool:
        """The cached verdict `c` still stands: nothing printed since, and not due yet."""
        if not c or c["out_ts"] != out_ts:
            return False
        settled = (c.get("result") or {}).get("state") in cls._SETTLED_STATES
        return now - c["computed_at"] < (cls.STATUS_SETTLED_REFRESH if settled else cls.STATUS_FORCE_REFRESH)

    @staticmethod
    def _hook_state_for(event: str, notification_type: str = "", message: str = "") -> str | None:
        """Map a Claude Code hook event to a feed state; None = no transition."""
        if event in ("UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure"):
            return "working"
        if event == "Stop":
            return "done"
        if event == "StopFailure":
            return "stuck"
        if event == "SessionEnd":
            return "done"
        if event == "Notification":
            blob = f"{notification_type} {message}".lower()
            if "permission" in blob:
                return "decision"
            if "idle" in blob or "waiting for your input" in blob:
                return "done"
        return None

    def _on_agent_event(self, args: dict) -> dict:
        """sfctl cmd `agent_event` — fired by sf_agent_hook.py (fire-and-forget)."""
        sid = str(args.get("sid") or "").strip()
        if not sid:
            return {"success": False, "message": "sid required"}
        event = str(args.get("event") or "")
        s = self.sessions.get(sid)
        if s is not None:
            tp = str(args.get("transcript_path") or "").strip()
            csid = str(args.get("session_id") or "").strip()
            changed = False
            if tp and getattr(s, "_hook_transcript_path", None) != tp:
                s._hook_transcript_path = tp
                changed = True
            if csid and getattr(s, "session_id", None) != csid:
                s.session_id = csid
                changed = True
            if changed:
                self._persist_session_manifest()
            if csid:
                try:
                    self._team_skills_usage_note(sid, csid)     # the usage report, while on: which bot this conversation is
                except Exception:
                    sf_log._swallow("agent_event:usage-note")
        if event == "Stop":
            threading.Thread(target=bridge_home.on_turn_end, args=(self, sid), daemon=True).start()
        state = self._hook_state_for(
            event,
            str(args.get("notification_type") or ""),
            str(args.get("message") or ""))
        if not state:
            return {"success": True, "message": f"ignored {event}"}
        now = time.time()
        prev = self._hook_events.get(sid)
        since = prev["since"] if (prev and prev["state"] == state) else now
        tool = str(args.get("tool_name") or "")
        self._hook_events[sid] = {
            "state": state, "ts": now, "since": since,
            "tool": tool if state == "working" else "",
            "event": event,
            "prompt_at": now if event == "UserPromptSubmit" else (prev or {}).get("prompt_at", 0.0),
        }
        self._status_cache.pop(sid, None)
        self._last_states()[sid] = state     # what the tmux watch judges a vanished tab by
        main._dlog("hookstat", f"sid={sid} {event} -> {state}")
        return {"success": True, "message": f"{sid} -> {state}"}

    @staticmethod
    def _apply_hook_state(result: dict, hk: dict, now: float) -> dict:
        """Overlay the hook-derived state on a heuristic result. Detail fields
        (task/narration from the transcript) are kept — only the state verdict
        and its dependents are replaced when they disagree."""
        state = hk["state"]
        if result.get("state") == state:
            return result
        out = dict(result)
        out["state"] = state
        out["dot"] = main.agent_status.DOT.get(state, "")
        out["elapsed"] = int(now - hk.get("since", now))
        if state == "working":
            if hk.get("tool"):
                out["summary"] = f"Running {hk['tool']}"
        elif state == "decision":
            out["summary"] = "等待權限決策"
        elif state == "stuck":
            out["summary"] = "回合異常結束"
        return out

    def _sf_hook_command(self) -> str:
        hook = str(main.APP_DIR / "sf_agent_hook.py")
        if _IS_WIN:
            # is `python.exe`; the Store's `python3` is a stub): hooks never ran, so no tab ever reported its
            exe = sys.executable
            if exe.lower().endswith("pythonw.exe"):
                exe = exe[:-len("pythonw.exe")] + "python.exe"
            return f'"{exe.replace(chr(92), "/")}" "{hook.replace(chr(92), "/")}"'
        return f'python3 "{hook}"'

    _STOP_CHECK = "--stop-check"
    _MENTION_CONTEXT = "--mention-context"
    _SYNC_FLAGS = (_STOP_CHECK, _MENTION_CONTEXT)

    # hooks go into every profile too, or tabs elsewhere never report their state.
    _CLAUDE_PROFILES_ROOT = None

    def _status_hook_targets(self) -> list:
        """[(label, settings.json path)] every Claude tab may take its hooks from."""
        targets = [("~/.claude", self._CLAUDE_SETTINGS_PATH)]
        root = self._CLAUDE_PROFILES_ROOT or (sf_config.config_dir() / "account-profiles" / "claude")
        try:
            for d in sorted(x for x in Path(root).iterdir() if x.is_dir()):
                targets.append((f"profile {d.name}", d / "settings.json"))
        except OSError:
            pass
        return targets

    @staticmethod
    def _stale_sf_hook(h) -> bool:
        """Our hook as an older Windows install wrote it: `python3 "…sf_agent_hook.py"` (see _sf_hook_command)."""
        c = str((h or {}).get("command", ""))
        return "sf_agent_hook.py" in c and c.lstrip().startswith("python3 ")

    @staticmethod
    def _real_user_file(p: Path) -> bool:
        """Under the account's real home folder's .claude or .config/shellframe. The real home comes from the
        password database, not $HOME, which tests point elsewhere. Windows has no such lookup: False there."""
        try:
            import pwd
            real = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
        except Exception:
            return False
        try:
            q = Path(p).resolve()
        except Exception:
            return False
        return any(q == b or b in q.parents for b in (real / ".claude", real / ".config" / "shellframe"))

    def _hook_command_for(self, old: str) -> str:
        """What one of our hook entries should run now: this program's hook, with its flag (stop check, mention context) kept."""
        flag = next((f for f in self._SYNC_FLAGS if f in old), "")
        return f"{self._sf_hook_command()} {flag}" if flag else self._sf_hook_command()

    def _has_flag_group(self, groups, flag: str) -> bool:
        return any(flag in json.dumps(g) for g in (groups or []))

    def _hooks_installed_in(self, p: Path) -> bool:
        try:
            hooks = (json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}).get("hooks") or {}
        except Exception:
            return False
        for gs in hooks.values():
            for g in (gs or []):
                for h in (g.get("hooks") or []):
                    c = str((h or {}).get("command", ""))
                    if "sf_agent_hook.py" in c and c != self._hook_command_for(c):
                        return False
        if _IS_WIN and any(self._stale_sf_hook(h) for gs in hooks.values() for g in (gs or []) for h in (g.get("hooks") or [])):
            return False
        return (all(any("sf_agent_hook.py" in json.dumps(g) for g in (hooks.get(ev) or []))
                    for ev in self._HOOK_EVENTS)
                and self._has_flag_group(hooks.get("Stop"), self._STOP_CHECK)
                and self._has_flag_group(hooks.get("UserPromptSubmit"), self._MENTION_CONTEXT))

    def _write_status_hooks(self, p: Path, enabled: bool) -> str:
        """Install/remove the status hook entries in one settings.json. Merge is
        surgical: only groups whose command references sf_agent_hook.py are
        touched; every other key and hook survives. Returns an error or ''.
        A test never writes the real home's settings (11-19: a test started the status monitor and the
        start-up sync wrote its own folder's hook path into them)."""
        if sf_config._running_tests() and self._real_user_file(p):
            return f"{p}: a test does not write the real settings"
        try:
            cfg = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        except Exception as e:
            return f"{p}: unreadable ({e})"
        hooks = cfg.setdefault("hooks", {})
        if enabled and _IS_WIN:
            for ev in list(hooks):
                kept = []
                for g in hooks.get(ev) or []:
                    inner = [h for h in (g.get("hooks") or []) if not self._stale_sf_hook(h)]
                    if inner or len(inner) == len(g.get("hooks") or []):
                        kept.append(dict(g, hooks=inner) if g.get("hooks") else g)
                hooks[ev] = kept
        if enabled:
            for gs in hooks.values():
                for g in (gs or []):
                    for h in (g.get("hooks") or []):
                        c = str((h or {}).get("command", "")) if isinstance(h, dict) else ""
                        if "sf_agent_hook.py" in c:
                            h["command"] = self._hook_command_for(c)
            for ev in self._HOOK_EVENTS:
                groups = hooks.setdefault(ev, [])
                if any("sf_agent_hook.py" in json.dumps(g) and not any(f in json.dumps(g) for f in self._SYNC_FLAGS)
                       for g in groups):
                    continue
                groups.append({"matcher": "", "hooks": [{
                    "type": "command", "command": self._sf_hook_command(),
                    "async": True, "timeout": 10}]})
            for ev, flag in (("Stop", self._STOP_CHECK), ("UserPromptSubmit", self._MENTION_CONTEXT)):
                groups = hooks.setdefault(ev, [])
                if not self._has_flag_group(groups, flag):
                    groups.append({"matcher": "", "hooks": [{
                        "type": "command", "command": f"{self._sf_hook_command()} {flag}", "timeout": 5}]})
        else:
            for ev in list(hooks.keys()):
                kept = []
                for g in hooks.get(ev) or []:
                    inner = [h for h in (g.get("hooks") or [])
                             if "sf_agent_hook.py" not in str(h.get("command", ""))]
                    if inner or not g.get("hooks"):
                        if g.get("hooks"):
                            g = dict(g)
                            g["hooks"] = inner
                        kept.append(g)
                if kept:
                    hooks[ev] = kept
                else:
                    hooks.pop(ev, None)
            if not hooks:
                cfg.pop("hooks", None)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = str(p) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            os.replace(tmp, p)
        except Exception as e:
            return f"{p}: write failed ({e})"
        return ""

    def get_status_hooks_info(self) -> str:
        """Settings UI: are the status hooks in every settings.json a Claude tab reads?"""
        rows = []
        try:
            for label, p in self._status_hook_targets():
                rows.append({"label": label, "path": str(p), "installed": self._hooks_installed_in(p)})
        except Exception:
            main._swallow("Api.get_status_hooks_info:2188")
        done = sum(1 for r in rows if r["installed"])
        return json.dumps({"installed": bool(rows) and done == len(rows),
                           "installed_count": done, "total": len(rows), "targets": rows,
                           "settings_path": str(self._CLAUDE_SETTINGS_PATH)})

    def set_status_hooks_enabled(self, enabled: bool) -> str:
        """Install/remove the status hooks in ~/.claude and in every account profile."""
        errors = [e for e in (self._write_status_hooks(p, bool(enabled))
                              for _label, p in self._status_hook_targets()) if e]
        if not enabled:
            self._hook_events.clear()
        info = json.loads(self.get_status_hooks_info())
        if errors:
            info["error"] = "; ".join(errors)[:300]
        return json.dumps(info)

    def _last_activity_at(self, sid: str, s, out_ts: float = 0.0) -> float:
        """When this tab's agent last did something real: the newest of its
        transcript's last write and its last hook event. Both survive a ShellFrame
        restart, unlike the PTY output time, which every reattach repaint resets
        (after a restart every tab looked about 45 s idle). Falls back to the PTY
        output time for a CLI with no transcript file."""
        best = 0.0
        try:
            res, _age = self._status_tracker.last_result(sid)
            best = float((res or {}).get("activity_at") or 0)
        except Exception:
            best = 0.0
        hk = (getattr(self, "_hook_events", None) or {}).get(sid) or {}
        best = max(best, float(hk.get("ts") or 0))
        return best or float(out_ts or 0)

    def _sync_status_hooks_to_profiles(self) -> int:
        """Hooks were switched on (they are in ~/.claude): make sure every account
        profile has them too, including one created since. Returns how many files
        were changed. Never removes anything."""
        try:
            main_hooks = json.loads(self._CLAUDE_SETTINGS_PATH.read_text(encoding="utf-8")).get("hooks") or {}
        except Exception:
            return 0
        if not any("sf_agent_hook.py" in json.dumps(g) for g in (main_hooks.get("Stop") or [])):
            return 0
        changed = 0
        for _label, p in self._status_hook_targets():
            if not self._hooks_installed_in(p) and not self._write_status_hooks(p, True):
                changed += 1
        return changed

    HOOK_QUIET_S = 90.0

    def _quiet_hook_sids(self, now: float) -> list:
        """Tabs whose hooks still say working but which have shown no sign of life —
        no hook event and no screen output — for HOOK_QUIET_S. A working agent keeps
        painting (Claude Code's spinner and elapsed timer tick while it thinks and
        while a tool runs), so silence this long means the turn ended without a Stop
        (an interrupt). Only those verdicts are dropped; the screen decides again."""
        out = []
        for sid, hk in list(self._hook_events.items()):
            if hk.get("state") != "working":
                continue
            s = self.sessions.get(sid)
            if s is None:
                continue
            last = max(float(hk.get("ts") or 0), float(getattr(s, "_last_output_activity_time", 0) or 0))
            if now - last >= self.HOOK_QUIET_S:
                out.append(sid)
        return out

    def refresh_agent_status(self, sid: str = "") -> str:
        """把狀態快取與 hook 狀態清掉，強制下一輪從畫面／transcript 重算。

        中斷對話（Ctrl+C／Esc）時 Claude Code 不一定會發 Stop hook，
        `_hook_events` 就卡在 working；而 status monitor 的 idle gating 又因為
        PTY 不再輸出而跳過重算——燈號於是一直停在「執行中」（日常使用中回報
        回報）。清掉之後 heuristic 會重新判斷：真的還在跑就會再標回 working，
        所以清掉是安全的。

        sid 空字串＝全部分頁。"""
        try:
            targets = [sid] if sid else list(self.sessions.keys())
            for t in targets:
                self._status_cache.pop(t, None)
                self._hook_events.pop(t, None)
            main._dlog("status", f"強制重算狀態 targets={len(targets)}"
                            f"{' sid=' + sid if sid else ' (全部)'}")
            return json.dumps({"refreshed": len(targets)})
        except Exception as e:
            main._swallow(f"refresh_agent_status:{sid}")
            return json.dumps({"refreshed": 0, "error": str(e)})

    def _notify_transitions(self, out: dict):
        """Feed one monitor pass to the optional webhook notifier (sf_notify).
        A no-op unless the user configured a URL and `auto`; never raises."""
        try:
            notifier = getattr(self, "_auto_notifier", None)
            if notifier is None:
                notifier = self._auto_notifier = sf_notify.AutoNotifier(
                    log=sf_log._dlog, redact=lambda t: agent_status.redact(t, 200))

            notifier.process(out, self._notice_label)
        except Exception:
            sf_log._swallow("_notify_transitions")
        push = getattr(self, "_push_observe", None)
        if push:
            push(out)
        deliv = getattr(self, "_deliv_observe", None)
        if deliv:
            deliv(out)
        self._desk_observe(out)

    def _notice_label(self, sid):
        s = self.sessions.get(sid)
        return getattr(s, "_custom_label", None) or (s.cmd.split()[0] if s is not None and s.cmd else sid)

    def _desk_observe(self, out: dict):
        """The desktop notice for a turn the person started here (desk_turns). Never raises."""
        try:
            notices = self.__dict__.get("_desk_notices")
            if notices is None:
                notices = self._desk_notices = desk_turns.TurnNotices()
            notices.observe(
                out, self.sessions,
                enabled=lambda: self._status_settings().get("completion_notifications", True) is not False,
                watching=lambda: (getattr(self, "_active_sid", "") or "") if desktop_notify.frontmost() else "",
                label_of=self._notice_label, text_of=self._desk_last_line)
        except Exception:
            sf_log._swallow("_desk_observe")

    def _desk_last_line(self, sid, res):
        """The turn's last line the person would read, one redacted line; the status task when there is none."""
        try:
            import api_push
            s = self.sessions.get(sid)
            path = agent_status.resolve_transcript(self._worker_ctx(sid, s)) if s is not None else None
            words = api_push.last_words(agent_status._read_tail_events(path)[1] if path else [])
        except Exception:
            words = ""
        return agent_status.redact(words or str((res or {}).get("task") or ""), 160)

    def _tab_disconnected(self, sid: str) -> bool:
        """The tab has no tmux session: lost while the app ran (tmux_watch) or restored without one."""
        s = self.sessions.get(sid)
        if s is not None:
            return bool(getattr(s, "_tmux_gone", False))
        return sid in (getattr(self, "_disconnected", None) or {})

    def _last_states(self) -> dict:
        """sid -> the last state the app knew for that tab: the status monitor's verdict (hook overlay
        included) and every hook event. Kept apart from `_status_cache`, which every hook event and
        `refresh_agent_status` clear: the tmux watch judges a vanished tab by this, and an empty display
        cache must never read as "it was idle"."""
        return self.__dict__.setdefault("_last_state", {})

    def _tmux_watch_tick(self, now: float):
        """The status monitor's pass: every tmux_watch.CHECK_EVERY_S, one `list-sessions` for all tabs; a tab whose
        session is gone is marked disconnected (never killed, never closed), and the person is told once for each set of
        tabs it marks: a tab still disconnected from an earlier incident does not silence a new one."""
        if _IS_WIN or now - self.__dict__.get("_tmux_watch_at", 0.0) < tmux_watch.CHECK_EVERY_S:
            return
        self._tmux_watch_at = now
        try:
            tabs = {sid: s._tmux_name for sid, s in list(self.sessions.items()) if getattr(s, "_tmux_name", None)}
            # the last state the app knew for each tab (status monitor + hooks, never cleared by a
            # hook): no entry = unknown, and an unknown tab that vanishes is kept, never dropped.
            last = self._last_states()
            for stale in [k for k in list(last) if k not in self.sessions]:
                last.pop(stale, None)
            w = self.__dict__.setdefault("_tmux_watch", tmux_watch.Watch())
            status, names = tmux_watch.probe(self._tmux_watch_bin()) if tabs else (tmux_watch.UNKNOWN, set())
            # A program that vanishes in its first tmux_watch.FRESH_S in the table has no known state for this whole
            # disappearance: the hook or screen behind `last` may still be the program it replaced, or a prompt seen
            # just before a failed start. It is held from the first check that finds it gone (up to one check after
            # it went, FRESH_SEEN_S) until it is back or closed, so the checks before it is marked judge it the same.
            held = self.__dict__.setdefault("_tmux_fresh_gone", set())
            if status in (tmux_watch.OK, tmux_watch.GONE):
                mono = time.monotonic()
                gone_now = {sid for sid, name in tabs.items() if not (status == tmux_watch.OK and name in names)}
                held.intersection_update(gone_now)
                held.update(sid for sid in gone_now
                            if mono - getattr(self.sessions.get(sid), "_put_at", float("-inf")) < tmux_watch.FRESH_SEEN_S)
            statuses = {sid: {"state": None if sid in held else last.get(sid)} for sid in tabs}
            newly, back, ended = w.observe(status, names, tabs, statuses)
            for sid, gone in [(x, True) for x in newly] + [(x, False) for x in back]:
                s = self.sessions.get(sid)
                if s is not None:
                    s._tmux_gone = gone
            marked = []
            for sid in ended:
                s = self.sessions.get(sid)
                # a Session the app killed itself, or one a relaunch has started on (from reading it to putting the
                # new Session there), has not ended
                if s is not None and not s.alive and not getattr(s, "_killed", False) \
                        and not getattr(s, "_relaunching", False):
                    s._ended = True          # ended normally: dropped from the manifest and removed below, never a ghost
                    marked.append((sid, s))
                else:
                    w.forget_ended(sid)      # its client has not noticed yet, or the app is relaunching it: judge it again next check
            if newly or back:
                sf_log._dlog("lifecycle", f"tmux sessions: lost {newly} back {back} ({status})"
                                          f"{' quiet ' + str(sorted(w.quiet & set(newly))) if w.quiet & set(newly) else ''}")
                getattr(self, "_notify_ui_sessions_changed", lambda: None)()
            if marked:
                sf_log._dlog("lifecycle", f"tmux sessions: ended {[x for x, _s in marked]} "
                                          f"(last state {[statuses[x]['state'] for x, _s in marked]})")
                self._persist_session_manifest()
                for sid, s in marked:        # the program is gone: no kill, no bot flow; the id is not reused
                    try:
                        # only that object, and not once a relaunch has started on it: that relaunch decides
                        if self._forget_session(sid, expect=s) is None:
                            w.forget_ended(sid)              # judge what is under this id again next check
                    except Exception:        # one tab's failure (a config that cannot be written) keeps the round going
                        sf_log._swallow(f"status:tmux_watch:forget {sid}")
                getattr(self, "_notify_ui_sessions_changed", lambda: None)()
            loud = [x for x in newly if x not in w.quiet]
            if loud:
                threading.Thread(target=self._tmux_lost_notice, args=(loud, status == tmux_watch.GONE),
                                 daemon=True, name="tmux-lost-notice").start()
        except Exception:
            sf_log._swallow("status:tmux_watch")

    def _tmux_lost_notice(self, sids: list, server_gone: bool):
        """Tell the person, through the paths the app already has: the phones' push, the desktop notification, Telegram."""
        labels = []
        for sid in sids:
            s = self.sessions.get(sid)
            labels.append(getattr(s, "_custom_label", None) or sid)
        text = tmux_watch.notice_text(labels, server_gone, sf_lang.ui)
        sf_log._dlog("lifecycle", f"tmux lost notice: {text}")
        try:
            self._push_notify({"sid": "", "status": "INFO", "message": text, "label": "ShellBot"})
        except Exception:
            sf_log._swallow("tmux_lost:push")
        try:
            import desktop_notify
            desktop_notify.send("ShellBot", text)
        except Exception:
            sf_log._swallow("tmux_lost:desktop")
        try:
            b = getattr(self, "bridge", None)
            token = getattr(getattr(b, "config", None), "bot_token", "") if b else ""
            chats = set((getattr(b, "_user_chat", None) or {}).values()) if b else set()
            if b and not chats:
                chats = set(getattr(getattr(b, "config", None), "allowed_users", None) or [])
            if token and chats:
                from bridge_telegram import tg_api
                for chat_id in chats:
                    tg_api(token, "sendMessage", {"chat_id": chat_id, "text": text}, timeout=10)
        except Exception:
            sf_log._swallow("tmux_lost:telegram")

    def _start_status_monitor(self):
        """Background thread: every ~600ms compute each tab's agent status from
        its transcript/rollout log (+ screen wording) and push to the webview.
        Fully isolated from the PTY/output path — any failure just yields
        'unknown' and the browser heuristic keeps working."""
        if self._status_started:
            return
        self._status_started = True
        try:
            n = self._sync_status_hooks_to_profiles()
            if n:
                sf_log._dlog("hookstat", f"status hooks added or completed in {n} Claude settings file(s)")
        except Exception:
            sf_log._swallow("status:sync_profile_hooks")

        def monitor():
            PUSH_HEARTBEAT = 5.0
            cache = self._status_cache
            last_push = {"key": None, "at": 0.0}
            while True:
                try:
                    self._tmux_watch_tick(time.time())
                    if not self._auto_status_enabled() or not self._window:
                        time.sleep(1.0)
                        continue
                    now = time.time()
                    getattr(self, "_connect_tick", lambda _n: None)(now)
                    getattr(self, "_tasks_tick", lambda _n: None)(now)
                    getattr(self, "_mention_names_tick", lambda _n: None)(now)
                    for stale in [k for k in list(cache) if k not in self.sessions]:
                        cache.pop(stale, None)
                    for stale in [k for k in list(self._hook_events) if k not in self.sessions]:
                        self._hook_events.pop(stale, None)
                    for stale in [k for k in list(self._blocked_cache) if k not in self.sessions]:
                        self._blocked_cache.pop(stale, None)
                    self._status_tracker.retain(self.sessions)
                    quiet = self._quiet_hook_sids(now)
                    for qsid in quiet:
                        self._hook_events.pop(qsid, None)
                        cache.pop(qsid, None)
                    if quiet:
                        main._dlog("status", f"hook 停在 working 但已安靜：{','.join(quiet)} 交回畫面判斷")
                    out = {}
                    need = []
                    for sid, s in list(self.sessions.items()):
                        tn = getattr(s, "_tmux_name", None)
                        c = cache.get(sid)
                        out_ts = getattr(s, "_last_output_activity_time", 0.0)
                        if tn and not (c and (sid in tab_delivery.HOLD or self._status_reusable(c, out_ts, now))) \
                                and not (c and c["out_ts"] == out_ts and c.get("screen")):
                            need.append(tn)
                    fresh = capture_panes_tail(need) if len(need) > 1 else {}
                    for sid, s in list(self.sessions.items()):
                        if getattr(s, "_tmux_gone", False):     # no tmux session: nothing to read, never idle or stuck
                            out[sid] = {"state": "disconnected", "dot": "", "summary": "", "activity": {},
                                        "elapsed": 0, "blocked": ""}
                            continue
                        try:
                            out_ts = getattr(s, "_last_output_activity_time", 0.0)
                            c = cache.get(sid)
                            seen_live = True     # the verdict comes from a pane that was there to read
                            if c and (sid in tab_delivery.HOLD or self._status_reusable(c, out_ts, now)):
                                result = dict(c["result"])
                                result["elapsed"] = int(now - c["since_ts"])
                            else:
                                worker = self._worker_ctx(sid, s)
                                screen_tail = ""
                                tn = getattr(s, "_tmux_name", None)
                                if c and c["out_ts"] == out_ts and c.get("screen"):
                                    screen_tail = c["screen"]
                                elif tn in fresh:
                                    screen_tail = fresh[tn]
                                elif tn:
                                    try:
                                        r = subprocess.run(
                                            ["tmux", "capture-pane", "-t", tmux_sessions.pane_target(tn), "-p"],
                                            capture_output=True, text=True, timeout=2)
                                        if r.returncode == 0:
                                            screen_tail = "\n".join(
                                                r.stdout.rstrip().splitlines()[-20:])
                                    except Exception:
                                        main._swallow("_start_status_monitor.monitor:2308")
                                if not screen_tail:
                                    seen_live = False   # pane unreadable: maybe its session just ended
                                    screen_tail = bytes(getattr(s, "_recent", b"")).decode(
                                        "utf-8", errors="replace")[-4000:]
                                st = self._status_tracker.status_for(
                                    sid, worker, screen_tail=screen_tail)
                                result = {"state": st.get("state"),
                                          "dot": st.get("dot"),
                                          "summary": st.get("summary"),
                                          "task": st.get("task", ""),
                                          "elapsed": st.get("elapsed", 0),
                                          "activity": st.get("activity") or {},
                                          "loop": st.get("loop"),
                                          "model": st.get("model"),
                                          "activity_at": st.get("activity_at") or 0,
                                          **({"spoke_at": st["spoke_at"] or 0} if "spoke_at" in st else {})}
                                cache[sid] = {
                                    "out_ts": out_ts,
                                    "computed_at": now,
                                    "since_ts": now - result["elapsed"],
                                    "result": result,
                                    "screen": screen_tail,
                                }
                            hk = self._hook_events.get(sid)
                            if hk and now - hk["ts"] <= self._HOOK_TTL:
                                result = self._apply_hook_state(result, hk, now)
                            # what the tmux watch judges a vanished tab by: only a verdict read from a live
                            # pane. A tab whose session already went (client ended, pane unreadable, or the
                            # watch counts it missing) keeps the state from before; a hook may still update it.
                            if seen_live and getattr(s, "alive", True) \
                                    and sid not in getattr(self.__dict__.get("_tmux_watch"), "_miss", {}) \
                                    and result.get("state") not in (None, "", "unknown", "disconnected"):
                                self._last_states()[sid] = result.get("state")
                            result["lifecycle_source"] = getattr(s, "_lifecycle_source", "")
                            if result.get("state") in ("", "idle", "done", "unknown"):
                                result["blocked"] = self._blocked_reason_cached(
                                    sid, out_ts, now)
                            else:
                                self._blocked_cache.pop(sid, None)
                                result["blocked"] = ""
                            out[sid] = result
                        except Exception:
                            out[sid] = {"state": "unknown", "dot": "",
                                        "summary": "", "activity": {}}
                            cache.pop(sid, None)
                    self._notify_transitions(out)
                    if out and self._window:
                        key = json.dumps(
                            {k: {kk: vv for kk, vv in v.items() if kk != "elapsed"}
                             for k, v in out.items()}, sort_keys=True)
                        if key != last_push["key"] or now - last_push["at"] >= PUSH_HEARTBEAT:
                            payload = json.dumps(out)
                            try:
                                self._window.evaluate_js(
                                    f'window.__sfAgentStatus && window.__sfAgentStatus({payload})')
                                last_push["key"] = key
                                last_push["at"] = now
                            except Exception:
                                main._swallow("_start_status_monitor.monitor:2357")
                except Exception:
                    main._swallow("_start_status_monitor.monitor:2359")
                time.sleep(0.6)

        threading.Thread(target=monitor, daemon=True).start()
