"""Api mixin — 遠端控制域（God-class 分批拆解 第二批）.

sfctl 指令檔監看與 _execute_sfctl 指令分派、本機 HTTP API 伺服器。

行為與搬家前相同（僅搬家）；main.py 的全域經 api_host 的 late-bound `main` 取得。
"""

import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import threading
import time

from sf_log import _dlog
from pathlib import Path

import agent_cursor
import cmd_poll
import sfctl_repeat
import dot_local
import agent_grok
import agent_pi
import agent_status
import a2a_host
import agent_link
import agent_model
import bridge_home
import tg_reply_route
import sf_lang
import sf_config_history
# Compatibility marker for older source checks; all user-visible calls use sf_lang.ui.
# sf_lang.pick("legacy English", "legacy Chinese")
import link_usage
import link_presets
import tab_delivery
import relaunch_guard
import term_text
import tab_login
import tmux_sessions
import tmux_watch
from sf_config import CONFIG_LOCK
from api_host import main

CONVO_KINDS = ("user_msg", "assistant_text", "tool_call", "error")
CONVO_CAP = 8 * 1024 * 1024
_convo_cache = {}


def conversation_turns(path: str, limit: int, cap: int = CONVO_CAP):
    """(format, turns, error): the last `limit` turns of a transcript, for the phone's chat
    view. Reads back from the end until there are that many, or `cap` bytes. Measured on a
    28 MB transcript: 195 KB of its last 256 KB were attachment records (one of 131 KB,
    written a second after the user's message), so the fixed 256 KB tail held 13 records
    and the message just sent was gone from the phone. An unchanged transcript is not
    read again (the phone asks every 2.5 s); a grown one starts from the window that
    sufficed last time plus what was written since."""
    try:
        st = os.stat(path)
    except OSError as e:
        return None, [], str(e)
    key, hit = (st.st_size, st.st_mtime_ns), _convo_cache.get(path)
    if hit and hit[0] == key and hit[2] >= limit:
        return hit[3], hit[4][-limit:], None
    window = 262144
    if hit and hit[0][0] <= st.st_size:
        window = min(cap, max(window, hit[1] + st.st_size - hit[0][0]))
    while True:
        fmt, evs, err = agent_status._read_tail_events(path, tail_bytes=window, max_records=1_000_000)
        turns = [e for e in evs if e.get("kind") in CONVO_KINDS]
        if err or len(turns) >= limit or window >= min(st.st_size, cap):
            break
        window = min(st.st_size, cap, window * 4)
    if not err:
        if len(_convo_cache) > 64:
            _convo_cache.clear()
        _convo_cache[path] = (key, window, limit, fmt, turns)
    return fmt, turns[-limit:], err


def with_senders(turns: list) -> list:
    """Each user turn ShellBot typed in for someone else names them in `from`
    (agent_link.sender_of: another agent, or the person through Telegram), so a phone and the
    chat view say who sent it, and say it alike. The text stays as the CLI got it."""
    for t in turns or []:
        if isinstance(t, dict) and t.get("kind") == "user_msg" and "from" not in t:
            who = agent_link.sender_of(t.get("text"))
            if who:
                t["from"] = who
    return turns



def _tmux_cursor(tmux: str, target: str) -> str:
    """CUP to where tmux has the pane's cursor (''; when it cannot say): a pasted screen must
    leave the cursor there, or what the CLI echoes next is drawn wherever the paste ended."""
    try:
        cur = subprocess.run([tmux, "display-message", "-p", "-t", tmux_sessions.pane_target(target), "#{cursor_x},#{cursor_y}"],
                             capture_output=True, text=True, timeout=2)
        cx, cy = cur.stdout.strip().split(",")
        return f"\x1b[{int(cy) + 1};{int(cx) + 1}H"
    except Exception:
        return ""

REPEAT_CHUNK_S = 0.4


def _repeat_ime_chunk(api, sid: str, data: str) -> bool:
    """The same multi-character non-ASCII chunk again for this tab within 0.4 s: a computer whose page
    still sends an IME commit twice (switching to English mid-phrase did; fixed in the page in 0.46.0,
    and an older one keeps doing it). Nobody types the same phrase twice that fast; ASCII and single
    characters are never touched (a key held down, the same character typed twice)."""
    now = time.time()
    last = getattr(api, "_raw_input_last", None)
    if last is None:
        last = api._raw_input_last = {}
    prev = last.get(sid)
    last[sid] = (data, now)
    if len(data) > 1 and not data.isascii() and prev and prev[0] == data and now - prev[1] < REPEAT_CHUNK_S:
        _dlog("link", f"repeat IME chunk dropped sid={sid} len={len(data)}")
        return True
    return False


class RemoteApiMixin:
    def sfctl_call(self, cmd: str, args_json: str = "{}") -> str:
        """Let the web UI reach a dispatch command directly.

        The UI has a bespoke Api method per feature, which is fine for the big
        ones but heavy for a small settings panel. Groups are configured through
        the same commands the CLI, Telegram and paired phones use, so there is
        exactly one implementation to keep correct.

        Deliberately narrow: only the group commands are reachable, so this does
        not quietly become a way to run anything from the page."""
        allowed = {"group_list", "group_save", "group_delete"}
        if cmd not in allowed:
            return json.dumps({"success": False,
                               "message": f"{cmd} is not callable from the UI"})
        try:
            args = json.loads(args_json or "{}")
        except Exception:
            args = {}
        try:
            return json.dumps(self._execute_sfctl(cmd, args), ensure_ascii=False)
        except Exception as e:
            return json.dumps({"success": False, "message": str(e)})

    def _start_command_watcher(self):
        """Watch for commands from sfctl CLI (file-based IPC)."""
        def _command_paths() -> list[Path]:
            paths = []
            legacy = Path(self._CMD_FILE)
            if legacy.exists():
                paths.append(legacy)
            cmd_dir = Path(self._CMD_DIR)
            try:
                cmd_dir.mkdir(parents=True, exist_ok=True)
                paths.extend(sorted(cmd_dir.glob("*.json")))
            except OSError as e:
                main._dlog("sfctl", f"cmd dir unavailable: {e}")
            return paths

        def watcher():
            main._dlog("sfctl", f"watcher started cmd_file={self._CMD_FILE} cmd_dir={self._CMD_DIR}")
            watch = cmd_poll.FolderWatch(self._CMD_DIR, self._CMD_FILE)
            stop = getattr(self, "_cmd_watcher_stop", None)       # an Event a test sets; the app never does
            dot_next = 0.0
            while not (stop is not None and stop.is_set()):
                try:
                    time.sleep(cmd_poll.TICK_S)
                    if time.monotonic() >= dot_next:
                        dot_next = time.monotonic() + 1.0
                        dot_local.poll(self)
                    if not watch.due():
                        continue
                    watch.listing_started()
                    paths = _command_paths()
                    if not paths:
                        continue
                    for path in paths:
                        try:
                            with open(path, encoding='utf-8') as f:
                                cmd_data = json.load(f)
                            path.unlink(missing_ok=True)
                        except (json.JSONDecodeError, IOError, OSError) as e:
                            main._dlog("sfctl", f"failed reading cmd path={path}: {e}")
                            try:
                                path.unlink(missing_ok=True)
                            except OSError:
                                main._swallow("_start_command_watcher.watcher:5638")
                            continue

                        if time.time() - cmd_data.get("ts", 0) > 30:
                            main._dlog("sfctl", f"ignored stale cmd={cmd_data.get('cmd')!r}")
                            continue

                        cmd = cmd_data.get("cmd", "")
                        args = cmd_data.get("args", {})
                        counted = not cmd_poll.is_read_only(cmd)
                        refuse, first, wait_s = sfctl_repeat.check(cmd, args) if counted else (False, False, 0.0)
                        if refuse:
                            _dlog("sfctl", f"refused cmd={cmd!r}: failed {sfctl_repeat.LIMIT} times in a row")
                            result = sfctl_repeat.refusal(cmd, wait_s)
                            if first:
                                self._sfctl_repeat_notice(cmd, args)
                        else:
                            if counted:
                                main._dlog("sfctl", f"exec cmd={cmd!r}")
                            try:
                                result = self._execute_sfctl(cmd, args)
                            except Exception as e:
                                import traceback
                                main._dlog("sfctl", f"execute crashed cmd={cmd!r}: {e}\n{traceback.format_exc()}")
                                result = {"success": False, "message": f"sfctl crashed: {e}"}
                            if counted:
                                sfctl_repeat.note(cmd, args, sfctl_repeat.succeeded(result))
                        if cmd_poll.is_read_only(cmd) and not cmd_poll.is_quiet(cmd, result):
                            main._dlog("sfctl", f"exec cmd={cmd!r} failed")

                        try:
                            result_file = str(cmd_data.get("result_file") or self._RESULT_FILE)
                            tmp = result_file + ".tmp"
                            with open(tmp, "w", encoding='utf-8') as f:
                                json.dump(result, f, ensure_ascii=False)
                                f.flush()
                                try:
                                    os.fsync(f.fileno())
                                except OSError:
                                    main._swallow("_start_command_watcher.watcher:5665")
                            os.replace(tmp, result_file)
                        except IOError as e:
                            main._dlog("sfctl", f"failed writing result: {e}")
                except Exception as e:
                    # Never let the remote-control thread die; TG recovery
                    import traceback
                    main._dlog("sfctl", f"watcher loop crashed: {e}\n{traceback.format_exc()}")
        threading.Thread(target=watcher, daemon=True).start()

    def _sfctl_repeat_notice(self, cmd: str, args: dict):
        """Once per run of failures: the person hears that a tab kept running a command that fails."""
        sid = str((args or {}).get("from_sid") or "")
        session = (getattr(self, "sessions", None) or {}).get(sid)
        label = getattr(session, "_custom_label", None) or sid
        text = sf_lang.pick(
            f"{label} kept running {cmd} and it failed {sfctl_repeat.LIMIT} times in a row; "
            f"ShellBot stopped running it. Have a look at that tab.",
            f"{label} 一直重跑 {cmd}，已連續失敗 {sfctl_repeat.LIMIT} 次，ShellBot 已停止執行。請看一下那個分頁。")
        try:
            if hasattr(self, "_push_notify"):
                self._push_notify({"sid": sid, "status": "INFO", "message": text, "label": "ShellBot"})
        except Exception as e:
            _dlog("sfctl", f"repeat notice failed: {e}")

    def _start_api_server(self):
        """Start the optional local HTTP API (opt-in via config api_server.enabled).

        Loopback + token + IP whitelist. Wraps _execute_sfctl. A blank token is
        auto-generated and persisted on first enable so the surface is never
        unauthenticated. Failures (missing module, bind error) are non-fatal."""
        if getattr(self, "_api_httpd", None):
            return
        try:
            cfg = (main.load_config().get("api_server") or {})
        except Exception:
            cfg = {}
        if not cfg.get("enabled"):
            return
        token = (cfg.get("token") or "").strip()
        if not token:
            import secrets
            token = secrets.token_urlsafe(24)
            try:
                with CONFIG_LOCK:
                    full = main.load_config()
                    full.setdefault("api_server", {})["token"] = token
                    main.save_config(full)
            except Exception as e:
                main._dlog("api", f"failed persisting generated token: {e}")
        try:
            import api_server
        except Exception as e:
            main._dlog("api", f"api_server import failed: {e}")
            return
        try:
            ver = json.loads((Path(__file__).parent / "version.json").read_text()).get("version", "0")
        except Exception:
            ver = "0"
        httpd, _thread = api_server.start(
            self._execute_sfctl,
            host=cfg.get("host", "127.0.0.1"),
            port=cfg.get("port", 8765),
            token=token,
            allowed_ips=cfg.get("allowed_ips") or ["127.0.0.1", "::1"],
            version=ver,
            log=lambda m: main._dlog("api", m),
        )
        self._api_httpd = httpd

    def get_api_server_info(self) -> str:
        """Settings UI: current Local HTTP API state."""
        try:
            cfg = (main.load_config().get("api_server") or {})
        except Exception:
            cfg = {}
        host = cfg.get("host", "127.0.0.1")
        port = cfg.get("port", 8765)
        return json.dumps({
            "enabled": bool(cfg.get("enabled")),
            "host": host,
            "port": port,
            "token": cfg.get("token") or "",
            "running": bool(getattr(self, "_api_httpd", None)),
            "docs_url": f"http://{host}:{port}/docs",
        })

    def set_api_server_enabled(self, enabled: bool) -> str:
        """Settings UI toggle — hot start/stop, no restart needed.
        Enabling auto-generates and persists a token if blank (fail-closed
        stays intact: _start_api_server never serves without a token)."""
        try:
            with CONFIG_LOCK:
                full = main.load_config()
                full.setdefault("api_server", {})["enabled"] = bool(enabled)
                main.save_config(full)
        except Exception as e:
            main._dlog("api", f"failed saving api_server.enabled: {e}")
        if enabled:
            self._start_api_server()
        else:
            httpd = getattr(self, "_api_httpd", None)
            self._api_httpd = None
            if httpd:
                try:
                    httpd.shutdown()
                    httpd.server_close()
                except Exception as e:
                    main._dlog("api", f"api_server shutdown failed: {e}")
        return self.get_api_server_info()

    _NAMED_TAB_CMDS = ("send", "peek", "close_session", "state", "rename", "bots_keep", "relaunch")

    def _execute_sfctl(self, cmd: str, args: dict = None) -> dict:
        """Execute a sfctl command and return result dict. Its replies go to sfctl, the local HTTP API, paired
        computers and phones (all of them call this): plain() keeps them English on a Japanese desktop."""
        with sf_lang.plain():
            return self._execute_sfctl_cmd(cmd, args)

    def _execute_sfctl_cmd(self, cmd: str, args: dict = None) -> dict:
        args = args or {}
        if (cmd in self._NAMED_TAB_CMDS and args.get("sid") and str(args["sid"]) not in self.sessions
                and not (cmd in ("relaunch", "state", "close_session")
                         and str(args["sid"]) in getattr(self, "_disconnected", {}))):
            sid, why = self._sid_for(str(args["sid"]))
            if why:
                return {"success": False, "message": why}
            args = dict(args, sid=sid)
        if cmd == "new_session":
            try:
                preset_cmd = args.get("cmd", "claude")
                cols = args.get("cols", 200)
                rows = args.get("rows", 50)
                source = args.get("source", "sfctl")
                sid = self.new_session(preset_cmd, cols, rows, source=source)
                return {
                    "success": True,
                    "message": f"Created session {sid}",
                    "details": {"sid": sid, "cmd": preset_cmd},
                }
            except Exception as e:
                return {"success": False, "message": f"Failed: {e}"}

        elif cmd == "close_session":
            try:
                sid = args.get("sid", "")
                if not sid:
                    return {"success": False, "message": "No sid provided"}
                self.close_session(
                    sid,
                    reason=args.get("reason", "sfctl"),
                    summary_path=args.get("summary_path", "") or "",
                )
                if sid in self.sessions:
                    return {"success": True, "message": sf_lang.ui(
                        f"{sid} is a bot: it is writing its memory and closes when done",
                        f"{sid} 是 bot：正在寫記憶，寫完會自動關閉")}
                return {"success": True, "message": f"Closed {sid}"}
            except Exception as e:
                return {"success": False, "message": f"Failed: {e}"}

        elif cmd == "relaunch":
            try:
                sid = args.get("sid", "")
                if not sid:
                    return {"success": False, "message": "No sid provided"}
                if args.get("if_idle") and not args.get("force") and sid in self.sessions:
                    # Background tasks / subagents end with the CLI. Read first (a screen capture can take seconds),
                    # so the turn / draft check below is the last look before the restart.
                    bg = relaunch_guard.background(self, sid)
                    if bg["tasks"] or bg["subagents"]:
                        return {"success": False, "code": "busy", "reason": "background", "background": bg,
                                "message": sf_lang.ui(f"{sid} is not free ({relaunch_guard.describe(bg, 'en')}); not relaunched",
                                                      f"{sid} 現在不空（{relaunch_guard.describe(bg, 'zh')}），沒有重啟")}
                why = tab_delivery.busy_reason(self, sid) if args.get("if_idle") and sid in self.sessions else ""
                if why:
                    return {"success": False, "code": "busy", "reason": why, "message": sf_lang.ui(
                        f"{sid} is not free ({tab_delivery._reason_text(why, 'en')}); not relaunched",
                        f"{sid} 現在不空（{tab_delivery._reason_text(why, 'zh')}），沒有重啟")}
                raw = self.relaunch_session(sid)
                res = json.loads(raw) if isinstance(raw, str) else raw
                return {"success": res.get("success", False),
                        "message": res.get("message", ""),
                        "details": {k: v for k, v in res.items()
                                    if k not in ("success", "message")}}
            except Exception as e:
                return {"success": False, "message": f"relaunch failed: {e}"}

        elif cmd == "restart":
            try:
                result_json = self.restart_app(confirm=bool(args.get("confirm", True)))
                result = json.loads(result_json) if isinstance(result_json, str) else result_json
                return {
                    "success": result.get("success", False),
                    "message": result.get("message", "Restart triggered"),
                    "details": {k: v for k, v in result.items() if k not in ("success", "message")},
                }
            except Exception as e:
                return {"success": False, "message": f"Restart failed: {e}"}

        elif cmd == "check_update":
            try:
                result = json.loads(self.check_update())
                return {
                    "success": True,
                    "message": (sf_lang.ui(
                        "New version v{}".format(result.get("remote")),
                        "有新版 v{}".format(result.get("remote")))
                                if result.get("update_available") else sf_lang.ui(
                        "Already up to date v{}".format(result.get("local")),
                        "已是最新版 v{}".format(result.get("local")))),
                    "details": result,
                }
            except Exception as e:
                return {"success": False, "message": sf_lang.ui(
                    f"Check update failed: {e}", f"檢查更新失敗：{e}")}

        elif cmd == "update":
            try:
                result = json.loads(self.do_update())
                return {
                    "success": bool(result.get("success")),
                    "message": result.get("message", "Update finished"),
                    "details": {k: v for k, v in result.items()
                                if k not in ("success", "message")},
                }
            except Exception as e:
                return {"success": False, "message": sf_lang.ui(
                    f"Update failed: {e}", f"更新失敗：{e}")}

        elif cmd == "reload":
            try:
                result_json = self.hot_reload_bridge()
                result = json.loads(result_json) if isinstance(result_json, str) else result_json
                return {
                    "success": result.get("success", False),
                    "message": result.get("message", "Reload completed"),
                    "details": {
                        "state": result.get("state", "unknown"),
                        "bot": result.get("bot", ""),
                        "sessions": result.get("sessions", 0),
                    }
                }
            except Exception as e:
                return {"success": False, "message": f"Reload failed: {e}"}

        elif cmd == "status":
            if not self.bridge:
                return {
                    "success": True,
                    "message": "Bridge not running",
                    "details": {"state": "stopped", "sessions": len(self.sessions)}
                }
            status = self.bridge.get_status()
            return {
                "success": True,
                "message": f"Bridge {status.get('state', 'unknown')} — @{status.get('bot', '?')}",
                "details": {
                    "state": status.get("state"),
                    "bot": status.get("bot"),
                    "sessions": status.get("sessions", 0),
                    "paused": status.get("paused", False),
                    "states": [self._session_state_row(sid, s, with_error=False)
                               for sid, s in ((i, self.sessions.get(i))
                                              for i in self._ordered_sids())
                               if s is not None],
                }
            }

        elif cmd == "state":
            try:
                want = str(args.get("sid") or "").strip()
                want_all = bool(args.get("all"))
                stale_min = float(args.get("stale_min") or 0)
                if not want and not want_all:
                    return {"success": False, "message": "sid required (or --all)"}
                any_gone = want_all and bool(getattr(self, "_disconnected_entries", dict)())
                sids = (self._ordered_sids(include_disconnected=True) if any_gone
                        else self._ordered_sids() if want_all else [want])
                now = time.time()
                rows, problems = [], []
                for sid in sids:
                    s = self.sessions.get(sid)
                    gone = getattr(self, "_disconnected_entries", dict)().get(sid) if not s else None
                    if gone is not None:
                        rows.append(tmux_watch.state_row(sid, gone, agent_model.describe))
                        problems.append(rows[-1])
                        continue
                    if not s:
                        if want_all:
                            continue
                        return {"success": False, "message": f"No such session: {sid}"}
                    row = self._state_row(sid, s, now, stale_min=stale_min)
                    rows.append(row)
                    if row["needs_attention"]:
                        problems.append(row)
                if want_all:
                    mins = int(stale_min or self.STATE_STALE_DEFAULT_MIN)
                    long_idle = sum(1 for r in rows if not r["needs_attention"]
                                    and r.get("agent_state") in ("done", "idle")
                                    and r.get("idle_for_s", -1) > mins * 60)
                    note = sf_lang.ui(f"; {long_idle} more done or idle for over {mins} min",
                                        f"；另有 {long_idle} 個做完或閒著超過 {mins} 分鐘") if long_idle else ""
                    return {
                        "success": True,
                        "message": (sf_lang.ui(f"{len(problems)}/{len(rows)} need attention",
                                                 f"{len(problems)}/{len(rows)} 需要注意") if problems
                                    else sf_lang.ui(f"all {len(rows)} tabs are fine",
                                                      f"{len(rows)} 個分頁都正常")) + note,
                        "details": {"states": problems, "checked": len(rows),
                                    "long_idle": long_idle, "long_idle_min": mins},
                    }
                return {"success": True, "message": rows[0].get("label") or want,
                        "details": {"states": rows}}
            except Exception as e:
                return {"success": False, "message": f"State failed: {e}"}

        elif cmd == "list":
            sessions_info = []
            gone = self._disconnected_entries() if hasattr(self, "_disconnected_entries") else {}
            for sid in (self._ordered_sids(include_disconnected=True) if gone else self._ordered_sids()):
                s = self.sessions.get(sid)
                if not s and sid in gone:
                    sessions_info.append(tmux_watch.list_row(sid, gone[sid], agent_model.describe, len(sessions_info) + 1,
                                                             main._session_provider(gone[sid].get("cmd") or "")))
                    continue
                if not s:
                    continue
                sessions_info.append({
                    "sid": sid,
                    "position": len(sessions_info) + 1,
                    "label": getattr(s, '_custom_label', None) or (s.cmd.split()[0] if s.cmd else sid),
                    "cmd": s.cmd,
                    "alive": s.alive,
                    "disconnected": bool(getattr(s, "_tmux_gone", False)),
                    "bridge_enabled": getattr(s, '_bridge_enabled', True),
                    "provider": main._session_provider(s.cmd),
                    "agent_state": self._agent_state_for_list(sid),
                    "agent_activity": self._agent_activity_for_list(sid),
                    "agent_blocked": self._agent_blocked_for_list(sid),
                    "runs_on": agent_model.describe(s.cmd),
                    "cols": getattr(s, 'cols', 0),
                    "rows": getattr(s, 'rows', 0),
                    "tmux_name": getattr(s, '_tmux_name', None) or "",
                })
            return {
                "success": True,
                "message": f"{len(sessions_info)} sessions",
                "details": {"sessions": sessions_info},
            }

        elif cmd == "roster":
            roster = self._agent_roster_config(main.load_config())
            roles = []
            for role, entry in roster.items():
                roles.append({
                    "role": role,
                    "label": entry.get("label", role),
                    "agent_code": entry.get("agent_code", ""),
                    "responsibility": entry.get("responsibility", ""),
                    "cmd": entry.get("cmd", ""),
                    "model": entry.get("model", ""),
                    "runs_on": agent_model.describe(entry.get("cmd", "")),
                })
            return {
                "success": True,
                "message": f"{len(roles)} roles",
                "details": {"roles": roles},
            }

        elif cmd == "config_history":
            return self._config_history(args)

        elif cmd == "delegate":
            try:
                return a2a_host.annotate_delegate(
                    self.delegate_task(args.get("role", ""), args.get("task", ""),
                                       from_sid=str(args.get("from_sid") or "")),
                    args.get("task", ""))
            except Exception as e:
                return {"success": False, "message": f"Delegate failed: {e}"}

        elif cmd == "agent_event":
            try:
                return self._on_agent_event(args)
            except Exception as e:
                return {"success": False, "message": f"agent_event failed: {e}"}

        elif cmd == "send":
            try:
                sid = args.get("sid", "")
                text = args.get("text", "")
                submit = args.get("submit", True)
                if not sid:
                    return {"success": False, "message": "No sid provided"}
                if sid not in self.sessions:
                    return {"success": False, "message": f"No such session: {sid}"}
                draft = tab_delivery.draft_preview(self, sid) if args.get("ask_draft") and not args.get("clear_draft") else ""
                if draft:
                    return {"success": False, "code": "draft", "draft": draft, "message": sf_lang.ui(
                        "The input box holds text that was never sent; clear it and send (clear_draft), or not now.",
                        "輸入框裡有一段還沒送出的字；要清掉後送出（clear_draft），還是先不送。")}
                person = bool(args.get("from_phone") or args.get("person"))
                if args.get("from_phone"):
                    agent_link.clear_chain(sid)
                sender = str(args.get("from_sid") or "")
                label = self._session_label(sid, self.sessions.get(sid))
                images = [str(p) for p in (args.get("images") or []) if p]
                res = tab_delivery.deliver(self, sid, text, submit=submit, now=bool(args.get("now")), images=images,
                                           from_sid=sender, label=label,
                                           max_wait=tab_delivery.wait_limit(args.get("ttl")),
                                           what=str(args.get("what") or ""),
                                           clear_draft=bool(args.get("clear_draft")), person=person)
                return {k: res[k] for k in ("success", "message", "code") if k in res} | (
                    {"details": {"queued": True, "position": res.get("position"), "id": res.get("id"),
                                 "reason": res.get("reason")}} if res.get("queued") else {})
            except Exception as e:
                return {"success": False, "message": f"Send failed: {e}"}

        elif cmd == "raw_input":
            try:
                sid = args.get("sid", "")
                data = args.get("data", "")
                s = self.sessions.get(sid)
                if not s:
                    return {"success": False, "message": f"No such session: {sid}"}
                if _repeat_ime_chunk(self, sid, data):
                    return {"success": True, "dropped": "repeat"}
                if agent_link.answers(data):
                    agent_link.clear_chain(sid)
                s.write(data)
                return {"success": True}
            except Exception as e:
                return {"success": False, "message": f"raw_input failed: {e}"}

        elif cmd == "save_paste":
            try:
                import base64 as _b64
                filename = os.path.basename(args.get("filename", "") or "paste.png")
                data_b64 = args.get("data_b64", "") or ""
                if "," in data_b64 and data_b64[:5].lower() == "data:":
                    data_b64 = data_b64.split(",", 1)[1]
                raw = _b64.b64decode(data_b64)
                if not raw or len(raw) > 64 * 1024 * 1024:
                    return {"success": False, "message": "bad/too-large paste"}
                dest_dir = main.CLAUDE_TMP / "framelink-paste"
                dest_dir.mkdir(parents=True, exist_ok=True)
                stem = re.sub(r"[^\w.\-]", "_", filename) or "paste.png"
                dest = dest_dir / f"{int(time.time()*1000)}_{stem}"
                dest.write_bytes(raw)
                return {"success": True, "details": {"path": str(dest)}}
            except Exception as e:
                return {"success": False, "message": f"save_paste failed: {e}"}

        elif cmd == "raw_screen":
            try:
                sid = args.get("sid", "")
                s = self.sessions.get(sid)
                if not s:
                    return {"success": False, "message": f"No such session: {sid}"}
                tn = getattr(s, "_tmux_name", None)
                if tn:
                    tmux = main._tmux_bin() or "tmux"
                    out = subprocess.run(
                        [tmux, "capture-pane", "-e", "-p", "-t", tmux_sessions.pane_target(tn)],
                        capture_output=True, text=True, timeout=3)
                    if out.returncode == 0:
                        screen = out.stdout.rstrip("\n").replace("\n", "\r\n")
                        return {"success": True,
                                "details": {"screen": "\x1b[2J\x1b[H" + screen + _tmux_cursor(tmux, tn)}}
                raw = self.get_clean_history(sid, max_lines=200)
                res = json.loads(raw) if isinstance(raw, str) else raw
                txt = (res.get("text") or "").replace("\n", "\r\n")
                return {"success": True,
                        "details": {"screen": "\x1b[2J\x1b[H" + txt}}
            except Exception as e:
                return {"success": False, "message": f"raw_screen failed: {e}"}

        elif cmd == "resize_pty":
            try:
                sid = args.get("sid", "")
                cols = int(args.get("cols") or 0)
                rows = int(args.get("rows") or 0)
                if not sid or cols <= 0 or rows <= 0:
                    return {"success": False, "message": "bad sid/cols/rows"}
                if sid not in self.sessions:
                    return {"success": False, "message": f"No such session: {sid}"}
                self.resize(sid, cols, rows)
                return {"success": True}
            except Exception as e:
                return {"success": False, "message": f"resize_pty failed: {e}"}

        elif cmd == "snapshot":
            try:
                sid = args.get("sid", "")
                s = self.sessions.get(sid)
                if not s:
                    return {"success": False, "message": f"No such session: {sid}"}
                tmux_name = getattr(s, "_tmux_name", None)
                if main.IS_WIN or not tmux_name or not shutil.which("tmux"):
                    return {"success": False, "message": "snapshot needs tmux"}
                r = subprocess.run(["tmux", "capture-pane", "-e", "-p", "-t", tmux_sessions.pane_target(tmux_name)],
                                   capture_output=True, timeout=3)
                if r.returncode != 0:
                    return {"success": False,
                            "message": r.stderr.decode("utf-8", errors="replace").strip()
                            or "capture-pane failed"}
                lines = r.stdout.decode("utf-8", errors="replace").split("\n")
                if lines and lines[-1] == "":
                    lines.pop()
                ansi = "\x1b[0m" + "\r\n".join(lines) + _tmux_cursor("tmux", tmux_name)
                return {"success": True, "message": f"{len(lines)} rows",
                        "details": {"ansi": ansi, "cols": getattr(s, "cols", 0),
                                    "rows": getattr(s, "rows", 0)}}
            except Exception as e:
                return {"success": False, "message": f"snapshot failed: {e}"}

        elif cmd == "voice_inject":
            try:
                path = args.get("path", "")
                sid = args.get("sid", "")
                if not path or not os.path.exists(path):
                    return {"success": False, "message": "no audio file"}
                raw = self._mic_transcribe_inject(path, sid)
                res = json.loads(raw) if isinstance(raw, str) else (raw or {})
                if not res.get("ok"):
                    reason = res.get("reason", "stt_failed")
                    msg = {"no_backend": "電腦沒有可用的語音辨識後端（設定 → 語音輸入）",
                           "stt_failed": "語音辨識失敗（沒聽出文字）",
                           "no_audio": "沒有音檔"}.get(reason, reason)
                    return {"success": False, "message": msg, "details": res}
                injected = bool(res.get("injected"))
                return {"success": True,
                        "message": "transcribed" + (" + injected" if injected else " (session gone)"),
                        "details": {"text": res.get("text", ""), "injected": injected,
                                    "ai": bool(res.get("ai"))}}
            except Exception as e:
                return {"success": False, "message": f"voice_inject failed: {e}"}

        elif cmd == "history":
            try:
                sid = args.get("sid", "")
                if not sid:
                    return {"success": False, "message": "No sid provided"}
                if sid not in self.sessions:
                    return {"success": False, "message": f"No such session: {sid}"}
                max_lines = max(1, min(int(args.get("lines", 3000)), 3000))
                cols = int(args.get("cols", 0) or 0)
                raw = self.get_clean_history(sid, max_lines=max_lines,
                                             ansi=True, cols=cols)
                result = json.loads(raw) if isinstance(raw, str) else raw
                if not result.get("success"):
                    return {"success": False,
                            "message": result.get("reason", "history failed")}
                return {
                    "success": True,
                    "message": f"{len(result.get('text', '').splitlines())} lines",
                    "details": {
                        "text": result.get("text", ""),
                        "source": result.get("source", ""),
                        "ansi": bool(result.get("ansi")),
                    },
                }
            except Exception as e:
                return {"success": False, "message": f"History failed: {e}"}

        elif cmd == "peek":
            try:
                sid = args.get("sid", "")
                max_lines = int(args.get("lines", 200))
                if not sid:
                    return {"success": False, "message": "No sid provided"}
                if sid not in self.sessions:
                    return {"success": False, "message": f"No such session: {sid}"}
                if args.get("raw"):
                    lines = tab_delivery.screen_text(self, sid, max_lines).rstrip().split("\n")
                else:
                    raw = self.get_clean_history(sid, max_lines=max_lines)
                    result = json.loads(raw) if isinstance(raw, str) else raw
                    if not result.get("success"):
                        return {"success": False, "message": result.get("reason", "peek failed")}
                    lines = [l for l in result.get("text", "").split("\n") if l.strip()]
                tail = "\n".join(lines[-max_lines:])
                screen = tab_delivery.capture(self, sid)
                kind, box = tab_delivery.composer_state(screen)
                running = tab_delivery.status_line(screen)
                notes = [n for n in ((sf_lang.ui(f"[ShellBot] Status line: {running}", f"[ShellBot] 狀態列：{running}")
                                      if running and not args.get("raw") else ""),
                                     tab_delivery.composer_note(kind, box)) if n]
                return {
                    "success": True,
                    "message": f"{len(lines)} lines",
                    "details": {"text": "\n".join([tail] + notes), "composer": kind, "running": running},
                }
            except Exception as e:
                return {"success": False, "message": f"Peek failed: {e}"}

        elif cmd == "rename":
            try:
                sid = args.get("sid", "")
                name = args.get("name", "")
                if not sid or not name:
                    return {"success": False, "message": "sid and name required"}
                result_json = self.rename_session(sid, name, manual=True)
                result = json.loads(result_json) if isinstance(result_json, str) else result_json
                if result.get("former") or result.get("code"):
                    return result
                if result.get("success"):
                    return {"success": True, "message": f"Renamed {sid} to {name}"}
                return {"success": False, "message": "Rename failed"}
            except Exception as e:
                return {"success": False, "message": f"Rename failed: {e}"}

        elif cmd in ("group_list", "group_save", "group_delete",
                     "group_send", "group_conversation"):
            try:
                import agent_group
            except Exception as e:
                return {"success": False, "message": f"agent_group unavailable: {e}"}
            cfg = main.load_config()
            if not (cfg.get("settings") or {}).get("experimental_groups", False):
                return {"success": False,
                        "message": "群組是實驗性功能，請先在設定裡打開（Bots → 角色群組）"}
            roster = self._agent_roster_config(cfg)
            groups = agent_group.normalize(cfg.get("groups"))

            if cmd == "group_list":
                out = []
                for name, g in groups.items():
                    out.append({"name": name, "roles": g["roles"],
                                "created": g.get("created"),
                                "runs_on": {r: agent_model.describe(
                                    (roster.get(r) or {}).get("cmd", ""))
                                    for r in g["roles"]}})
                return {"success": True, "message": f"{len(out)} groups",
                        "details": {"groups": out, "roles": list(roster.keys())}}

            if cmd == "group_save":
                ok, name, roles, err = agent_group.validate(
                    args.get("name", ""), args.get("roles") or [], roster)
                if not ok:
                    return {"success": False, "message": err}
                def _mut(c):
                    gs = agent_group.normalize(c.get("groups"))
                    gs[name] = {"roles": roles,
                                "created": (gs.get(name) or {}).get("created") or time.time()}
                    c["groups"] = gs
                main.update_config(_mut)
                return {"success": True, "message": f"已儲存群組「{name}」",
                        "details": {"name": name, "roles": roles}}

            if cmd == "group_delete":
                name = str(args.get("name") or "").strip()
                if name not in groups:
                    return {"success": False, "message": f"找不到群組「{name}」"}
                def _mut(c):
                    gs = agent_group.normalize(c.get("groups"))
                    gs.pop(name, None)
                    c["groups"] = gs
                main.update_config(_mut)
                return {"success": True, "message": f"已刪除群組「{name}」"}

            name = str(args.get("name") or "").strip()
            g = groups.get(name)
            if not g:
                names = "、".join(groups.keys()) or "(無)"
                return {"success": False,
                        "message": f"找不到群組「{name}」。已有：{names}"}
            members = g["roles"]

            if cmd == "group_send":
                text = str(args.get("text") or "").strip()
                if not text:
                    return {"success": False, "message": "訊息必填"}
                a2a_on = bool((cfg.get("settings") or {}).get("experimental_a2a", False))

                def _one(role):
                    body = agent_group.format_group_message(name, members, role, text,
                                                            a2a=a2a_on)
                    try:
                        r = self.delegate_task(role, body) or {}
                        return role, bool(r.get("success")), str(r.get("message") or "")
                    except Exception as e:
                        return role, False, str(e)

                results = []
                if len(members) == 1:
                    results.append(_one(members[0]))
                else:
                    with concurrent.futures.ThreadPoolExecutor(
                            max_workers=min(len(members), agent_group.MAX_MEMBERS)) as pool:
                        results = list(pool.map(_one, members))

                sent = [r for r, ok, _ in results if ok]
                failed = [(r, why) for r, ok, why in results if not ok]
                tail = ("（" + "；".join(f"{r}：{why}" for r, why in failed) + "）") if failed else ""
                return {"success": bool(sent),
                        "message": f"已送給 {len(sent)}/{len(members)} 個角色{tail}",
                        "details": {"sent": sent,
                                    "failed": [r for r, _ in failed],
                                    "failures": [{"role": r, "reason": w} for r, w in failed],
                                    "members": members}}

            limit = max(1, min(int(args.get("limit") or 120), 400))
            per_member, offline, quiet = {}, [], []
            for role in members:
                entry = roster.get(role) or {}
                label = entry.get("label") or role
                sid, _sess = self._find_session_by_label(label)
                if not sid:
                    offline.append(role)
                    continue
                res = self._execute_sfctl("conversation",
                                          {"sid": sid, "limit": limit}) or {}
                if res.get("success"):
                    per_member[role] = (res.get("details") or {}).get("turns") or []
                else:
                    quiet.append(role)
            note = ""
            if quiet:
                note = f"（{'、'.join(quiet)} 分頁剛開，還沒有對話記錄）"
            return {"success": True,
                    "message": f"{len(per_member)}/{len(members)} 個角色有對話{note}",
                    "details": {"name": name, "members": members,
                                "offline": offline, "quiet": quiet,
                                "turns": agent_group.merge_turns(per_member, limit)}}

        elif cmd == "conversation":
            try:
                sid = args.get("sid", "")
                limit = max(1, min(int(args.get("limit") or 80), 400))
                s_obj = self.sessions.get(sid)
                if not s_obj:
                    return {"success": False, "message": f"No such session: {sid}"}
                worker = self._worker_ctx(sid, s_obj)
                if main._session_provider(s_obj.cmd) == "opencode":
                    turns = main.agent_status.opencode_turns(worker, limit)
                    if not turns:
                        return {"success": False,
                                "message": "這個 opencode 分頁還沒有可讀的對話"
                                           "（分頁標題還沒被 opencode 標上，或還沒送出過訊息）"}
                    return {"success": True, "message": f"{len(turns)} turns",
                            "details": {"format": "opencode", "turns": with_senders(turns),
                                        "label": getattr(s_obj, "_custom_label", None)
                                                 or (s_obj.cmd.split()[0] if s_obj.cmd else sid)}}
                if main._session_provider(s_obj.cmd) == "pi":
                    turns = agent_pi.turns(worker, limit)
                    if not turns:
                        return {"success": False, "message": "這個 pi 分頁還沒有可讀的對話（可能還沒送出過訊息）"}
                    return {"success": True, "message": f"{len(turns)} turns",
                            "details": {"format": "pi", "turns": with_senders(turns),
                                        "label": getattr(s_obj, "_custom_label", None)
                                                 or (s_obj.cmd.split()[0] if s_obj.cmd else sid)}}
                path = main.agent_status.resolve_transcript(worker)
                if not path:
                    return {"success": False,
                            "message": "這個分頁沒有可讀的對話記錄（可能還沒送出過訊息）"}
                fmt, turns, err = conversation_turns(str(path), limit)
                if err and not turns:
                    return {"success": False, "message": f"transcript unreadable: {err}"}
                return {"success": True, "message": f"{len(turns)} turns",
                        "details": {"format": fmt, "turns": with_senders(turns),
                                    "label": getattr(s_obj, "_custom_label", None)
                                             or (s_obj.cmd.split()[0] if s_obj.cmd else sid)}}
            except Exception as e:
                return {"success": False, "message": f"conversation failed: {e}"}

        elif cmd == "a2a_history":
            try:
                # Paired devices show these: an outside bot's words lose what hides or reorders text, as in the
                # bot editor's log. The audit record itself keeps them as they came.
                entries = [dict(e, text=term_text.strip_hidden(e["text"])) if isinstance(e.get("text"), str) else e
                           for e in agent_link.history(int(args.get("limit") or 100))]
                return {"success": True,
                        "details": {"entries": entries,
                                    "enabled": bool((main.load_config().get("settings") or {})
                                                    .get("experimental_a2a", False))}}
            except Exception as e:
                return {"success": False, "message": f"a2a_history failed: {e}"}

        elif cmd == "reorder":
            try:
                order = args.get("order") or []
                if not isinstance(order, list) or not order:
                    return {"success": False, "message": "order (non-empty list) required"}
                result_json = self.reorder_sessions(json.dumps(order))
                result = json.loads(result_json) if isinstance(result_json, str) else result_json
                return result if isinstance(result, dict) else {"success": True}
            except Exception as e:
                return {"success": False, "message": f"Reorder failed: {e}"}

        elif cmd == "history_audit":
            try:
                sid = args.get("sid", "")
                if not sid:
                    if self.bridge and self.bridge.slots:
                        sid = next(iter(self.bridge.slots))
                    elif self.sessions:
                        sid = next(iter(self.sessions))
                if not sid:
                    return {"success": False, "message": "no sessions"}
                raw = self.history_audit(sid)
                return json.loads(raw) if isinstance(raw, str) else raw
            except Exception as e:
                return {"success": False, "message": f"history_audit failed: {e}"}

        elif cmd == "do_update":
            try:
                result_json = self.do_update()
                result = json.loads(result_json) if isinstance(result_json, str) else result_json
                return {
                    "success": result.get("success", False),
                    "message": result.get("message", ""),
                    "details": {
                        "version": result.get("version", "?"),
                        "needs_restart": result.get("needs_restart", False),
                        "can_hot_reload": result.get("can_hot_reload", False),
                    }
                }
            except Exception as e:
                return {"success": False, "message": sf_lang.ui(
                    f"Update failed: {e}", f"更新失敗：{e}")}

        elif cmd == "link_status":
            try:
                st = self._link().status()
                lines = [sf_lang.ui(
                    f"🔗 Frame Link — {'on' if st.get('running') else 'off'} · {st.get('frame_name')}",
                    f"🔗 Frame Link — {'開啟' if st.get('running') else '關閉'} · {st.get('frame_name')}")]
                if st.get("running"):
                    addrs = ", ".join(st.get("addresses") or []) or "?"
                    lines.append(sf_lang.ui(
                        f"   Address: {addrs} :{st.get('listen_port')}",
                        f"   位址：{addrs} :{st.get('listen_port')}"))
                for p in st.get("peers") or []:
                    dot = "🟢" if p.get("reachable") else "⚫"
                    lines.append(sf_lang.ui(
                        f" {dot} {p['name']} — {p.get('host') or '(no address)'}:{p.get('port') or ''}",
                        f" {dot} {p['name']} — {p.get('host') or '(無位址)'}:{p.get('port') or ''}"))
                if not st.get("peers"):
                    lines.append(sf_lang.ui(
                        " (No ShellBot paired yet)", " (尚未配對任何 ShellBot)"))
                return {"success": True, "message": "\n".join(lines),
                        "details": st}
            except Exception as e:
                return {"success": False, "message": sf_lang.ui(
                    f"Link status failed: {e}", f"查詢連線狀態失敗：{e}")}

        elif cmd == "link_pair":
            try:
                mode = str(args.get("mode") or "duplex")
                res = self._link().pairing_begin(mode)
                if not res.get("success"):
                    return res
                addrs = ", ".join(res.get("addresses") or []) or "?"
                way = {
                    "duplex": sf_lang.ui("both ways", "雙向"),
                    "host_controls": sf_lang.ui("this machine controls the other", "這台當主：只有這台能操作對方"),
                    "joiner_controls": sf_lang.ui("the other machine controls this one", "這台當從：只有對方能操作這台"),
                }.get(mode, mode)
                msg = sf_lang.ui(
                    f"🔗 Pairing code: {res['code']} ({way})\n"
                    f"Address: {addrs}  port {res['port']}\n"
                    f"Valid for {res['expires_in']} seconds and one use; on another ShellBot choose ‘Join pairing’ and enter it\n"
                    f"📱 Mobile app: open the link to pair → {res.get('pair_url', '')}",
                    f"🔗 配對碼：{res['code']}（{way}）\n"
                    f"位址：{addrs}  port {res['port']}\n"
                    f"{res['expires_in']} 秒內、限一次，在另一台 ShellBot 選「加入配對」輸入\n"
                    f"📱 手機 App：點連結直接配對 → {res.get('pair_url', '')}")
                if not res.get("relay_url"):
                    msg += sf_lang.ui(
                        "\n(Relay is not configured: the phone must be on the same network or this machine needs port forwarding)",
                        "\n（尚未設定 relay：手機需與電腦同區網，或電腦有 port-forward）")
                return {"success": True, "message": msg, "details": res}
            except Exception as e:
                return {"success": False, "message": sf_lang.ui(
                    f"Link pairing failed: {e}", f"產生配對碼失敗：{e}")}

        elif cmd == "link_enable":
            try:
                st = json.loads(self.link_set_enabled(bool(args.get("enabled"))))
                on = bool(st.get("enabled"))
                return {"success": on == bool(args.get("enabled")),
                        "message": (sf_lang.ui(
                            "🔗 Link enabled: " + ("listening" if st.get("running") else "not listening yet; see sfctl link-status"),
                            "🔗 連線已開：" + ("在聽" if st.get("running") else "還沒在聽，看 sfctl link-status")))
                        if on else sf_lang.ui("🔗 Link disabled", "🔗 連線已關"), "details": st}
            except Exception as e:
                return {"success": False, "message": sf_lang.ui(
                    f"Link enable failed: {e}", f"切換連線失敗：{e}")}

        elif cmd == "link_join":
            try:
                if args.get("url"):
                    res = self._link().join_url(args.get("url", ""))
                else:
                    res = self._link().join(args.get("host", ""),
                                            int(args.get("port") or 8767),
                                            args.get("code", ""))
                if res.get("success"):
                    self._notify_ui_sessions_changed()
                    return {"success": True,
                            "message": sf_lang.ui(
                                f"✅ Paired: {res.get('peer_name')}",
                                f"✅ 已配對：{res.get('peer_name')}"),
                            "details": res}
                return res
            except Exception as e:
                return {"success": False, "message": sf_lang.ui(
                    f"Link join failed: {e}", f"加入配對失敗：{e}")}

        elif cmd == "delay_schedule":
            try:
                res = self.delay_add(
                    args.get("sid", ""), args.get("text", ""),
                    int(args.get("delay_sec") or 0),
                    chat_id=int(args.get("chat_id") or 0),
                    label=args.get("label", ""))
                if not res.get("success"):
                    return res
                mins = int(args.get("delay_sec") or 0) // 60
                secs = int(args.get("delay_sec") or 0) % 60
                when = time.strftime("%H:%M", time.localtime(res["due_ts"]))
                dur = (f"{mins}m" + (f"{secs}s" if secs else "")) if mins else f"{secs}s"
                return {"success": True,
                        "message": f"⏳ 已排程（{res['id']}）：{dur} 後（約 {when}）送出\n"
                                   f"未送出前可 /delay cancel {res['id']} 收回",
                        "details": res}
            except Exception as e:
                return {"success": False, "message": f"delay schedule failed: {e}"}

        elif cmd == "delay_list":
            try:
                items = self.delay_list()
                if not items:
                    return {"success": True, "message": "沒有排程中的 /delay"}
                now = time.time()
                lines = ["⏳ 排程中："]
                for x in items:
                    left = int(x.get("due_ts", 0) - now)
                    when = time.strftime("%H:%M", time.localtime(x.get("due_ts", 0)))
                    left_s = (f"{left // 60}m{left % 60}s" if left >= 60
                              else f"{max(0, left)}s")
                    preview = (x.get("text", "") or "").replace("\n", " ")[:40]
                    lines.append(f" [{x.get('id')}] {x.get('label','')} · {when}"
                                 f"（剩 {left_s}）\n   {preview}")
                return {"success": True, "message": "\n".join(lines), "details": {"items": items}}
            except Exception as e:
                return {"success": False, "message": f"delay list failed: {e}"}

        elif cmd == "delay_cancel":
            try:
                res = self.delay_cancel(args.get("id", ""))
                return {"success": res.get("success", False),
                        "message": ("🗑 已收回排程 " + args.get("id", ""))
                                   if res.get("success") else res.get("message", "取消失敗")}
            except Exception as e:
                return {"success": False, "message": f"delay cancel failed: {e}"}

        elif cmd == "version":
            try:
                v = json.loads(main.VERSION_FILE.read_text()).get("version", "0")
            except Exception:
                v = "0"
            st = (main.load_config().get("settings") or {})
            keys = sorted(k for k in main.DEFAULT_CONFIG.get("settings", {})
                          if k.startswith("experimental_"))
            return {"success": True, "message": f"ShellBot v{v}",
                    "details": {"version": v,
                                "experimental": {k: bool(st.get(k)) for k in keys}}}

        elif cmd == "orphans":
            # sf_* tmux sessions still running with no tab (report only, never killed)
            rows = self.orphan_sessions()
            return {"success": True, "message": tmux_sessions.format_orphans(rows),
                    "details": {"orphans": rows}}

        elif cmd == "skill_doc":
            try:
                doc = (Path(__file__).resolve().parent / "docs" / "ai-skill.md"
                       ).read_text(encoding="utf-8")
            except Exception as e:
                return {"success": False, "message": f"讀不到 docs/ai-skill.md: {e}"}
            ver = self._execute_sfctl("version", {}) or {}
            det = ver.get("details") or {}
            on = [k for k, v in (det.get("experimental") or {}).items() if v]
            header = (f"<!-- 這台機器實際跑的是 ShellFrame v{det.get('version', '?')}；"
                      f"已開啟的實驗性功能：{'、'.join(on) or '（無）'}。"
                      f"底下提到但沒開的功能，就是不能用。 -->\n\n")
            return {"success": True, "message": "ai-skill.md",
                    "details": {"version": det.get("version", ""),
                                "experimental": det.get("experimental") or {},
                                "text": header + doc}}

        elif cmd in ("link_list", "link_peek", "link_send", "link_new",
                     "link_close", "link_rename", "link_conversation",
                     "link_state", "link_maintenance"):
            try:
                target = (args.get("peer") or "").strip()
                peers = self._link().peers()
                pid = target if target in peers else ""
                if not pid:
                    for k, v in peers.items():
                        if v.get("name") == target:
                            pid = k
                            break
                if not pid:
                    names = ", ".join(v.get("name", k[:8]) for k, v in peers.items()) or "(none)"
                    return {"success": False,
                            "message": sf_lang.ui(
                                f"Peer ‘{target}’ not found. Paired: {names}",
                                f"找不到 peer「{target}」。已配對：{names}")}
                link, sid = self._link(), args.get("sid", "")
                if cmd == "link_list":
                    return link.remote_info(pid)
                if cmd == "link_peek":
                    return link.remote_peek(pid, sid, int(args.get("lines") or 120))
                if cmd == "link_conversation":
                    return link.remote_conversation(pid, sid, int(args.get("limit") or 80))
                if cmd == "link_send":
                    return link.remote_send(pid, sid, args.get("text", ""),
                                            bool(args.get("submit", True)))
                if cmd == "link_new":
                    return link.remote_new(pid, args.get("cmd") or "claude")
                if cmd == "link_close":
                    return link.remote_close(pid, sid)
                if cmd == "link_rename":
                    return link.remote_rename(pid, sid, args.get("name", ""))
                if cmd == "link_state":
                    return link.remote_state(pid, sid, bool(args.get("all")),
                                             float(args.get("stale_min") or 0))
                if cmd == "link_maintenance":
                    return link.remote_maintenance(pid, args.get("action") or "")
            except Exception as e:
                return {"success": False, "message": f"{cmd} failed: {e}"}

        elif cmd == "link_unpair":
            try:
                target = (args.get("peer") or "").strip()
                peers = self._link().peers()
                pid = target if target in peers else ""
                if not pid:
                    for k, v in peers.items():
                        if v.get("name") == target:
                            pid = k
                            break
                if not pid:
                    return {"success": False,
                            "message": sf_lang.ui(
                                f"Peer ‘{target}’ not found (use link_status to see the list)",
                                f"找不到 peer「{target}」（用 link_status 看名單）")}
                self._link().unpair(pid)
                return {"success": True, "message": sf_lang.ui(
                    f"Unpaired {target}", f"已斷開 {target}")}
            except Exception as e:
                return {"success": False, "message": sf_lang.ui(
                    f"Link unpair failed: {e}", f"解除配對失敗：{e}")}

        elif cmd == "tab_login":
            sid, action = str(args.get("sid") or ""), str(args.get("action") or "step")
            if action == "step":
                conv = self._execute_sfctl("conversation", {"sid": sid, "limit": 4}) or {}
                return {"success": True, "login": tab_login.view(self, sid, (conv.get("details") or {}).get("turns"))}
            return tab_login.act(self, sid, action, str(args.get("code") or ""))

        elif cmd == "queued_send":
            # cost time and tokens, with no way to push it in or take it back. {"success"}; "gone": it
            sid, qid, mode = str(args.get("sid") or ""), str(args.get("id") or ""), str(args.get("mode") or "")
            item = tab_delivery.take(sid, qid) if mode in ("now", "cancel") else None
            if item is None:
                return {"success": False, "code": "gone", "message": sf_lang.ui(
                    "It has already gone in, or was given up.", "它已經送進去了，或已經放棄。")}
            if mode == "cancel":
                return {"success": True, "message": sf_lang.ui("Withdrawn.", "已收回。")}
            if item.get("clear_draft") and not item.get("cleared"):
                tab_delivery.clear_draft_now(self, sid)
            res = tab_delivery.deliver(self, sid, item["text"], submit=item.get("submit", True), now=True,
                                       what=item.get("what", ""), label=item.get("label", ""),
                                       images=item.get("images") or [])
            return {k: res[k] for k in ("success", "message") if k in res}

        elif cmd == "usage_accounts":
            try:
                force = bool(args.get("refresh")) and link_usage.refresh_allowed()
                raw = json.loads(self.account_usage_all(force) or "{}")
                if not raw.get("success"):
                    return {"success": False, "message": raw.get("message") or "usage failed"}
                return {"success": True, "details": {"accounts": link_usage.phone_accounts(raw.get("providers")),
                                                     "at": int(time.time()), "refreshed": force}}
            except Exception as e:
                return {"success": False, "message": f"usage failed: {e}"}

        elif cmd == "usage":
            sid = args.get("sid", "")
            s = self.sessions.get(sid)
            if not s:
                return {"success": False, "message": "此 tab 不存在或已關閉。"}
            try:
                # grok 的說明含週配額與本 session token；probe() 只有前者。
                if agent_grok.is_grok_cmd(s.cmd):
                    text = agent_grok.usage_report(self._worker_ctx(sid, s))
                elif agent_cursor.is_cursor_cmd(s.cmd):
                    text = agent_cursor.usage_report(self._worker_ctx(sid, s))
                else:
                    text = main.usage_probe.probe(s.cmd)
                return {"success": True, "message": text}
            except Exception as e:
                return {"success": False, "message": f"用量查詢失敗：{e}"}

        elif cmd in ("a2a_send", "a2a_handoff", "a2a_result", "a2a_next",
                     "a2a_log", "a2a_deliver", "route_hint", "a2a_stop_check"):
            return a2a_host.handle(self, cmd, args)
        elif cmd == "bots_list":
            return self._bots_list_for_sfctl()
        elif cmd == "bots_save":
            return self._bots_save_for_sfctl(args)
        elif cmd == "bots_self":
            return self._bots_self(args)
        elif cmd == "bots_clone":
            return self._clones_start_for_sfctl(args)
        elif cmd == "bots_delete":
            return self._bots_delete_for_sfctl(args)
        elif cmd == "bots_link":
            return self._bots_link(args)
        elif cmd == "presets_link":
            return link_presets.public_presets(main.load_config())
        elif cmd == "tasks_link":
            return self._tasks_for_peer(args)
        elif cmd in ("ops", "ops_view", "ops_live"):
            return self._link_ops(cmd, args)
        elif cmd == "office_api":
            return self._link_office(args)
        elif cmd == "bots_keep":
            return self._bots_link_keep(args)
        elif cmd == "bots_migrate":
            return self._bots_migrate(bool(args.get("apply")))
        elif cmd == "bots_switch":
            return self._bots_switch(str(args.get("role") or ""), str(args.get("cli") or ""), args.get("model"),
                                     "now" if args.get("now") else "next_wake")
        elif cmd == "bots_rename":
            res = self._resolve_name(str(args.get("role") or ""), prefix=False)
            return self._bots_rename(res.get("role") or str(args.get("role") or ""), str(args.get("name") or ""))
        elif cmd == "bots_wake":
            return self._bots_link_wake(args)
        elif cmd == "bots_answer":
            return self._bots_link_answer(args)
        elif cmd == "bots_avatar":
            return self._bots_link_avatar(args)
        elif cmd == "bots_settings":
            return self._bots_link_settings(args)
        elif cmd == "bots_primary":
            return self._bots_link_primary(args)
        elif cmd in ("push_register", "push_unregister", "push_status", "push_test", "peer_name"):
            return self._push_route(cmd, args)
        elif cmd == "push_notify":
            return self._push_notify(args)
        elif cmd in ("voice_mode_off", "voice_mode_status"):
            return self._voice_mode_rpc(cmd, args)
        elif cmd == "tg_send":
            return bridge_home.tg_send(self, str(args.get("text") or ""), str(args.get("from_sid") or ""))
        elif cmd == "tg_push":
            return tg_reply_route.tg_push(self, str(args.get("text") or ""), str(args.get("schedule") or ""),
                                          str(args.get("chat") or ""), bool(args.get("preview")))
        elif cmd == "chat_remote":
            return self._chat_remote(args)
        elif cmd == "connect":
            return self._connect_sfctl(args)
        elif cmd == "task":
            return self._tasks_sfctl(args)
        elif cmd == "deliver":
            return self._deliv_sfctl(args)

        else:
            return {"success": False, "message": f"Unknown command: {cmd}"}

    def _config_history(self, args: dict) -> dict:
        """`sfctl config-history`: list, inspect and restore saved versions of config.json. The
        restore runs here because only the app may write the real config.json."""
        action = str(args.get("action") or "list")
        if action == "list":
            limit = int(args.get("limit") or 30)
            vs = sf_config_history.versions(limit)
            return {"success": True, "message": f"{len(vs)} versions",
                    "details": {"versions": vs}}
        try:
            vid = int(args.get("id"))
        except (TypeError, ValueError):
            return {"success": False, "message": "No version id given"}
        rows = {v["id"]: v for v in sf_config_history.versions(limit=100000)}
        row = rows.get(vid)
        if row is None:
            return {"success": False, "message": f"No version {vid}"}
        text = sf_config_history.get(vid)
        try:
            cfg = json.loads(text) if text is not None else None
        except ValueError:
            cfg = None
        if not isinstance(cfg, dict):
            return {"success": False, "message": f"Version {vid} is not a JSON object"}
        if action == "show":
            # A summary only: the version's text holds tokens, so it never leaves the app.
            peers = (cfg.get("frame_link") or {}).get("peers") or {}
            return {"success": True, "message": f"Version {vid}",
                    "details": {"summary": {
                        "id": vid, "ts": row["ts"],
                        "top_keys": sorted(cfg.keys()),
                        "roster": sorted((cfg.get("agent_roster") or {}).keys()),
                        "peers": [(p.get("name") or pid[:8]) for pid, p in peers.items()],
                        "tabs": len(cfg.get("session_manifest") or []),
                        "presets": [p.get("name", "") for p in cfg.get("presets") or []]}}}
        if "agent_roster" not in cfg:
            return {"success": False,
                    "message": f"Version {vid} has no agent_roster; nothing to restore"}
        cfg_file = main.CONFIG_FILE
        with main._CONFIG_LOCK:
            current = cfg_file.read_text(encoding="utf-8") if cfg_file.exists() else ""
            if current:                                   # so the restore itself can be undone
                sf_config_history.record(current, force=True)
            main.save_config(cfg)
        _dlog("config", f"restored config version {vid}")
        roster = len(cfg.get("agent_roster") or {})
        peers = len((cfg.get("frame_link") or {}).get("peers") or {})
        tabs = len(cfg.get("session_manifest") or [])
        return {"success": True,
                "message": f"Restored version {vid} ({roster} roles, {peers} peers, {tabs} tabs)",
                "details": {"id": vid, "roster": roster, "peers": peers, "tabs": tabs,
                            "note": "The tabs list is rewritten by the app; a restart is not needed."}}
