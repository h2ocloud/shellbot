"""Api mixin — connections: the page, sfctl, the phone and a bot's [[SF:RED:connect:<service>]] all
reach the connector core (connectors/, rules in docs/connectors.md) through here.

js_api: connect_list, connect_describe, connect_status, connect_start, connect_step, connect_test,
        connect_disconnect, connect_signal, connect_detect, team_skills_updates, team_skills_usage.
Also: _connect_refresh_now (the status monitor calls `_connect_tick` once a pass; it starts a
one-shot thread at most once an hour), `_connect_sfctl` (sfctl connect list|status|start|test|disconnect),
`_connect_compact` (the phone's /link/bots `connections`), `_connect_line` (one sentence for a RED tag).

What already works (connectors/detect.py: each AI program's own `mcp list`, 10–20 s) is looked for on a one-shot
thread started here: on the first connect_list, then at most every DETECT_EVERY_S while the Connect page asks
(`connect_list` with {"detect": true}), and on demand (`connect_detect`, not more often than DETECT_FLOOR_S). Not with
the hourly check: a look makes Claude start every MCP server it has, which is not worth doing unasked every hour.
No call waits for it; `connect_list` says whether a look is running and when the last one was.

The team skill library's update check (team_skills.py) runs on a one-shot thread too: `_team_skills_tick` (from
`_connect_tick`) every TEAM_SKILLS_TICK_S starts it when the last try is 6 hours old, and `team_skills_updates` with
{"look": true} (the Connect page) when it is 10 minutes old. It asks the library through ShellBot's own door
(teamskills_upstream.Library), never an AI's. Switched off or not set up: nothing is asked and nothing is kept.
The same pass counts and sends the usage report (team_skills_usage.py) when the person turned that on with the Connect
page's own button (`team_skills_usage`); switched off or disconnected, that is turned off too.

Every method answers a JSON string with `success`; a failure has a `code` and `message` {text, next}
(both languages: the page has its own language setting). Nothing secret is ever in an answer, a log
line or the state file: a pasted key goes straight to the system's key store.
"""

import hmac
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import agent_status
import bots
import sf_lang
import team_skills
import team_skills_update
import team_skills_usage
import teamskills_upstream
from api_host import main
from connect_tabs import TabKit
from connectors import clis as clis_mod, engine as eng_mod, health, registry as reg_mod, secrets
from connectors.adapter import Ctx
from sf_log import _dlog, _swallow

HOURLY_S = 3600.0
FIRST_TICK_S = 120.0
DETECT_EVERY_S = 300.0
DETECT_FLOOR_S = 15.0
TEAM_SKILLS_TICK_S = 600.0
NOTE_AGAIN_S = 600.0                    # the usage report looks up a conversation's bot again after this
_LOCK = threading.Lock()


def _answer(**kw) -> str:
    return json.dumps(kw, ensure_ascii=False, default=str)


def _args(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        out = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def _open_path(path: str) -> None:
    """Show a folder in Finder / Explorer / the file manager."""
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["/usr/bin/open" if sys.platform == "darwin" else "xdg-open", path],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class ConnectApiMixin:
    def _connect(self):
        eng = getattr(self, "_connect_engine", None)
        if eng is None:
            with _LOCK:
                eng = getattr(self, "_connect_engine", None)
                if eng is None:
                    eng = eng_mod.Engine(clis=clis_mod.Clis(env=self._connect_cli_env, win=sys.platform == "win32"),
                                         ctx_factory=self._connect_ctx, config_set=self._connect_config_set)
                    eng.registry.flag_on = lambda flag: (main.load_config().get("settings") or {}).get(flag) is True
                    self._connect_engine = eng
        return eng

    def _connect_config_set(self, path: str, value) -> None:
        """A setting a route's `config` names ("connect.<service>.<name>"), in config.json under the config lock;
        `None` takes it out (back to its default). Only `connect.<service>.<name>` is ever written here."""
        parts = str(path).split(".")
        if len(parts) != 3 or parts[0] != "connect":
            raise ValueError("not a connect setting")

        def mutate(cfg):
            block = cfg.setdefault("connect", {})
            if not isinstance(block, dict):
                block = cfg["connect"] = {}
            sub = block.setdefault(parts[1], {})
            if not isinstance(sub, dict):
                sub = block[parts[1]] = {}
            if value is None:
                sub.pop(parts[2], None)
                if not sub:
                    block.pop(parts[1], None)
                if not block:
                    cfg.pop("connect", None)
            else:
                sub[parts[2]] = value
        main.update_config(mutate)

    def _connect_cli_env(self, cli: str = "claude") -> dict:
        """The environment an AI program is run with: the app's own, with the account folder a new tab of
        that program would get (so what is set up is what the tabs read), and without any key or token."""
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_AUTH_TOKEN")}
        if cli in ("claude", "codex"):
            try:
                ref = main.ACCOUNT_MANAGER.session_refs(main.load_config()).get(cli)
                env.update(main.ACCOUNT_MANAGER.env_for(cli, ref) if ref else {})
            except Exception:
                _swallow("connect:env")
        return env

    def _connect_tabs(self) -> TabKit:
        """One TabKit for the app: a test asks in one call and is asked how it is going in the next, and the
        kit remembers where each temporary tab is (a new one per call would forget)."""
        kit = getattr(self, "_connect_tabkit", None)
        if kit is None:
            with _LOCK:
                kit = self.__dict__.setdefault("_connect_tabkit", TabKit(self))
        return kit

    def _connect_ctx(self, service: str, route: str) -> Ctx:
        return Ctx(service=service, route=route, cfg=main.load_config(), env=self._connect_cli_env("claude"),
                   win=sys.platform == "win32", open_tab=self._connect_open_tab, open_path=_open_path, tabs=self._connect_tabs())

    def _connect_open_tab(self, cmd: str, title: str) -> str:
        return self._connect_tabs().open(cmd, title)

    def connect_list(self, args: str = "") -> str:
        """{"success", "services": [status…], "clis": [the support table], "store": {supported, store},
        "catalog": [registry.catalog_entry…] (one line, bubble, section, can it be connected here), "platform",
        "off": [what is hidden by its switch and still has something saved], "detect": {"running", "at"}}. The first call starts a look for what already works; `args.detect` (the
        Connect page while it shows) starts another when the last is older than DETECT_EVERY_S. Never waits for it."""
        eng = self._connect()
        if eng.detected is None or _args(args).get("detect"):
            self._connect_detect_kick()
        plat = eng.platform or reg_mod.this_platform()
        detect = self._connect_detect_state()
        return _answer(success=True, services=eng.list(), clis=eng.clis.table("local_mcp"),
                       store=secrets.platform_support(eng.backend), broken=sorted(eng.registry.errors), off=eng.switched_off(),
                       catalog=eng.registry.catalog(plat), platform=plat, detect=detect)

    def connect_detect(self, args: str = "") -> str:
        """Look again now, in the background, for connections already set up in the AI programs ("Look again").
        {"success", "detect": {"running", "at"}}: ask connect_list until `running` is false."""
        self._connect_detect_kick(force=True)
        return _answer(success=True, detect=self._connect_detect_state())

    def connect_describe(self, service: str) -> str:
        """{"success", "descriptor"}: the service's whole description (every text in both languages), which the
        page draws its cards from. Nothing in it is secret."""
        d = self._connect().registry.get(str(service))
        return _answer(success=True, descriptor=d) if d else _answer(**self._connect().snapshot(str(service)))

    def connect_status(self, service: str, args: str = "") -> str:
        """{"success", "status", "view"}. `args.refresh` asks for the health check first (it keeps its own
        ttl; `args.force` skips that)."""
        a, eng = _args(args), self._connect()
        res = eng.refresh(str(service), force=bool(a.get("force"))) if a.get("refresh") or a.get("force") else eng.snapshot(str(service))
        return _answer(**res)

    def connect_start(self, service: str, args: str = "") -> str:
        """Begin, or go on where it was left. `args.route` picks a way, `args.reconnect` starts again after
        a service needs connecting again. {"success", "status", "view"}."""
        a = _args(args)
        return _answer(**self._connect().start(str(service), route=str(a.get("route") or "") or None, reconnect=bool(a.get("reconnect"))))

    def connect_step(self, service: str, op: str, args: str = "") -> str:
        """op: check | act (args.action, args.options, a key's args.value) | done | back | route (args.route) |
        stuck (args.problem, args.from_sid: the line goes to a bot; {"sid","opened"} comes back)."""
        a, eng = _args(args), self._connect()
        res = eng.step(str(service), str(op), a)
        if op == "stuck" and res.get("success"):
            sent = self._connect_ask_bot(str(service), res.pop("message"), str(a.get("from_sid") or ""))
            res.update(sent)
        return _answer(**res)

    def connect_test(self, service: str, args: str = "") -> str:
        """Start the connection test, or (with `args.handle`) ask how it is going; `args.cancel` stops it.
        {"success", "result": {state, …}, "status", "view"}: only "it works" or which step did not."""
        a = _args(args)
        return _answer(**self._connect().test(str(service), handle=str(a.get("handle") or "") or None, cancel=bool(a.get("cancel"))))

    def connect_disconnect(self, service: str, args: str = "") -> str:
        """Take away what ShellBot added: its own `shellbot-*` entries in the AI programs and the keys it stored."""
        return _answer(**self._connect().disconnect(str(service)))

    def connect_signal(self, reason: str) -> str:
        """A bot's [[SF:RED:connect:<service>]]: the same as connect_start for that service."""
        eng = self._connect()
        sid = reg_mod.parse_connect_tag(reason, known=eng.registry.ids())
        if not sid:
            return _answer(success=False, code="unknown_service")
        return _answer(service=sid, **eng.start(sid))

    # ── asking a bot (the line comes from the engine: route, step, ticked problem; no secret) ─
    def _connect_ask_bot(self, service: str, text: str, from_sid: str) -> dict:
        """To the tab the question came from, else the primary bot if it is awake, else a new Claude tab."""
        sid, opened = self._connect_pick_bot_tab(from_sid)
        if sid and not opened:
            res = self._execute_sfctl("send", {"sid": sid, "text": text, "submit": True}) or {}
            _dlog("connect", f"ask_bot {service}: sent to {sid} ok={bool(res.get('success'))}")
            return {"sid": sid, "opened": False, "sent": bool(res.get("success"))}
        sid = self.new_session("claude", 200, 50, source="connect", handoff=False)
        name = reg_mod.pick((self._connect().registry.get(service) or {}).get("name") or service)
        self.rename_session(sid, sf_lang.ui(f"{name} help", f"{name} 求助"), manual=True)
        threading.Thread(target=self._connect_send_when_ready, args=(sid, text), daemon=True, name=f"connect-ask-{sid}").start()
        _dlog("connect", f"ask_bot {service}: opened {sid}")
        return {"sid": sid, "opened": True, "sent": True}

    def _connect_pick_bot_tab(self, from_sid: str):
        def alive_ai(sid):
            s = self.sessions.get(sid) if sid else None
            return bool(s and getattr(s, "alive", True) and agent_status.worker_kind(getattr(s, "cmd", "") or "") != "other")
        if alive_ai(from_sid):
            return from_sid, False
        try:
            _role, sid, _label = self._bots_primary_tab()
        except Exception:
            _swallow("connect:primary")
            sid = ""
        return (sid, False) if alive_ai(sid) else ("", True)

    def _connect_send_when_ready(self, sid: str, text: str):
        if not self._wait_until_ready(sid, timeout=90):
            _dlog("connect", f"{sid}: never became ready; message not sent")
            return
        s = self.sessions.get(sid)
        if s:
            s._startup_trust_pending = False
            self._send_text_to_session(s, text, submit=True)

    def _connect_compact(self) -> list:
        """What /link/bots carries as `connections`: the short status of every service that can be connected here
        (a new field; the old ones are untouched). One the catalog only lists (not yet, another kind of computer)
        is left out: a phone can do nothing with it."""
        try:
            return [health.compact(s) for s in self._connect().list() if s.get("available", True)]
        except Exception:
            _swallow("connect:compact")
            return []

    def _connect_line(self, reason: str, lang: str = None) -> str:
        """The one sentence for a RED question that carries a connect tag, else ''."""
        eng = self._connect()
        sid = reg_mod.parse_connect_tag(reason, known=eng.registry.ids())
        if not sid:
            return ""
        return eng_mod.connect_words(reg_mod.pick(eng.registry.get(sid)["name"], lang), lang)

    def _connect_decision(self, reason: str):
        """{"service", "name", "state"} for the phone's `decision.connect`, or None when the tag is not one."""
        eng = self._connect()
        sid = reg_mod.parse_connect_tag(reason, known=eng.registry.ids())
        if not sid:
            return None
        st = eng.status(sid)
        return {"service": sid, "name": st["name"], "state": st["state"]}

    def _connect_detect_claim(self, force: bool = False) -> bool:
        """Take the one look's turn: False while a look runs, or when the last ended less than DETECT_EVERY_S ago
        (DETECT_FLOOR_S when `force`)."""
        with _LOCK:
            if getattr(self, "_connect_detecting", False):
                return False
            last = getattr(self, "_connect_detect_last", 0.0)
            if last and time.time() - last < (DETECT_FLOOR_S if force else DETECT_EVERY_S):
                return False
            self._connect_detecting = True
            return True

    def _connect_detect_kick(self, force: bool = False) -> bool:
        if not self._connect_detect_claim(force):
            return False
        threading.Thread(target=self._connect_detect_run, daemon=True, name="connect-detect").start()
        return True

    def _connect_detect_run(self) -> None:
        """One look (the caller holds the turn: _connect_detect_claim)."""
        try:
            self._connect().detect()
        except Exception:
            _swallow("connect:detect")
        finally:
            self._connect_detect_last = time.time()
            self._connect_detecting = False

    def _connect_detect_state(self) -> dict:
        snap = self._connect().detected or {}
        return {"running": bool(getattr(self, "_connect_detecting", False)), "at": int(snap.get("at") or 0)}

    def _connect_tick(self, now: float) -> None:
        """Called by the status monitor on every pass: cheap. Once an hour (first one a couple of minutes
        after the app starts) a one-shot thread refreshes every connected service, so the monitor never waits."""
        self._team_skills_tick(now)
        nxt = getattr(self, "_connect_next", 0.0)
        if not nxt:
            self._connect_next = now + FIRST_TICK_S
            return
        if now < nxt or getattr(self, "_connect_busy", False):
            return
        self._connect_next, self._connect_busy = now + HOURLY_S, True
        threading.Thread(target=self._connect_hourly_run, daemon=True, name="connect-hourly").start()

    def _connect_hourly_run(self):
        try:
            self._connect_tell(self._connect().refresh_all())
        except Exception:
            _swallow("connect:hourly")
        finally:
            self._connect_busy = False

    def _connect_tell(self, out: dict) -> None:
        """Telegram hears once about each service that needs attention (and again only if it comes back to
        needing it after being fine). Quiet hours and an off bridge leave it for the next hour."""
        import bridge_home
        eng, told = self._connect(), self.__dict__.setdefault("_connect_told", set())
        now = {(a["id"], a["state"]) for a in out["attention"]}
        told.intersection_update(now)
        for sid, state in sorted(now - told):
            st = eng.status(sid)
            text = "🔌 " + health.words(st) + "\n" + sf_lang.ui("Open ShellBot: Settings → Connect.", "請到 ShellBot 的「設定 → 連結」。")
            if bridge_home.tell_all(self, text):
                told.add((sid, state))
        if now:
            _dlog("connect", "needs attention: " + ", ".join(sorted({i for i, _ in now})))

    def team_skills_updates(self, args: str = "") -> str:
        """The Connect page's line about the team skill library: which installed skills came from it and what it says
        about each, and when that was asked. {"look": true}: ask again when the last try is 10 minutes old (not waited
        for: `running` says a check is on its way)."""
        a = _args(args)
        on = self._team_skills_on()
        if a.get("look"):
            self._team_skills_kick(page=True)
        st = self._team_skills_state() if on else {}
        items = [{k: x.get(k) for k in team_skills.SHOWN if k != "id"} for x in st.get("items") or [] if isinstance(x, dict)]
        return _answer(success=True, on=on, running=bool(getattr(self, "_team_skills_busy", False)),
                       checked_at=st.get("checked_at") or 0, tried_at=st.get("tried_at") or 0,
                       error=str(st.get("error") or ""), summary=team_skills.summary(items), items=items,
                       can_update=team_skills_update.SUPPORTED)

    def team_skills_update(self, args: str = "") -> str:
        """The Update button on one row of that list. {"do": "plan", "where", "folder"} (the row's two labels): ShellBot
        finds that copy itself, asks the library and says what would change; nothing is written. {"do": "apply", "plan"}:
        writes that plan, once. {"do": "cancel"}. Only the page reaches this: sfctl, the phone and the RPC do not name it
        (team_skills_update.py says what decides each step)."""
        a = _args(args)
        do = str(a.get("do") or "")
        if do == "cancel":
            self._team_skills_plan = None
            return _answer(success=True)
        if do not in ("plan", "apply"):
            return _answer(success=False, code="unknown")
        if not team_skills_update.SUPPORTED:
            return _answer(success=False, code="not_here")
        lib_fp = self._team_skills_library() if self._team_skills_on() else ""      # reads the key store: not under the lock
        if not lib_fp:
            return _answer(success=False, code="not_connected")
        with _LOCK:
            if getattr(self, "_team_skills_update_busy", False):
                return _answer(success=False, code="busy")
            self._team_skills_update_busy = True
        lib = None
        try:
            if do == "plan":
                self._team_skills_plan = None
                where = str(a.get("where") or "")
                root, folder, meta = team_skills_update.find(self._team_skills_roots(), where, str(a.get("folder") or ""),
                                                             self._team_skills_inside())
                address, token = teamskills_upstream.stored(self._connect().backend)
                if not address or not token or team_skills.fingerprint(address) != lib_fp:
                    return _answer(success=False, code="not_connected")
                lib = teamskills_upstream.Library(address, token)
                plan = team_skills_update.prepare(lib, where, root, folder, meta, lib_fp)
                self._team_skills_plan = plan
                return _answer(success=True, **team_skills_update.shown(plan))
            plan, self._team_skills_plan = getattr(self, "_team_skills_plan", None), None       # once, whatever happens
            if not plan or not isinstance(a.get("plan"), str) or not hmac.compare_digest(plan["id"], a["plan"]):
                return _answer(success=False, code="expired")
            if plan["library"] != lib_fp:
                return _answer(success=False, code="changed")
            backup = team_skills_update.apply(plan, self._team_skills_backup_dir(), [r for _w, r in self._team_skills_roots()])
            _dlog("connect", f"team skill updated: {plan['sid']} v{plan['version']} ({backup})")
            self._team_skills_kick(page=True, force=True)
            return _answer(success=True, done=True, name=plan["name"], version=plan["version"])
        except team_skills_update.Refused as e:
            return _answer(success=False, code=e.code, **({"backup": e.backup} if e.backup else {}))
        except teamskills_upstream.UpstreamError as e:
            return _answer(success=False, code={"auth": "auth", "rpc": "library_no"}.get(e.kind, "network"))
        except Exception:
            _swallow("team-skills:update")
            return _answer(success=False, code="failed")
        finally:
            if lib is not None:
                lib.close()
            self._team_skills_update_busy = False

    def team_skills_usage(self, args: str = "") -> str:
        """The Connect page's usage report. {"do": "on" | "off" | "new_code"} are its buttons (an AI has no way here: sfctl
        and the phone do not reach this, and being on is kept in the key store, not in config.json); without one it only
        says how it stands and what the next report would carry, as sent (`as_sent`) and with each skill's name here."""
        a = _args(args)
        do, ok = str(a.get("do") or ""), True
        store, path = self._team_skills_store(), self._team_skills_usage_path()
        lib = self._team_skills_library() if self._team_skills_on() else ""
        if do in ("on", "new_code") and getattr(self, "_team_skills_usage_busy", False):      # off always goes
            return _answer(success=False, code="busy", connected=bool(lib), on=None)
        if do in ("on", "new_code"):
            if not lib:
                return _answer(success=False, code="not_connected", connected=False, on=False)
            try:
                if do == "new_code" or not team_skills_usage.look(path, store, lib).get("on"):
                    team_skills_usage.turn_off(store, path)  # what the page showed as off is cleared first, then on afresh
                    team_skills_usage.turn_on(store, path, self._team_skills_homes(), lib)
                    self._team_skills_usage_noted = {}
                    self._team_skills_usage_note_tabs()
                self._team_skills_usage_gone = False         # on now: switching the library off must turn it off again
            except Exception:
                _swallow("team-skills:usage-on")
                ok = False
        elif do == "off":
            ok = team_skills_usage.turn_off(store, path)
            self._team_skills_usage_noted = {}
        st = team_skills_usage.look(path, store, lib, self._team_skills_usage_bots())
        names = {x.get("id"): x.get("name") or x.get("folder") for x in self._team_skills_state(lib).get("items") or [] if isinstance(x, dict)}
        rows = st.pop("rows", [])
        if rows:
            st["as_sent"] = team_skills_usage.payload(st["machine"], rows)
            st["rows"] = [{**r, "name": str(names.get(r["skill"]) or "")} for r in rows]
        return _answer(success=ok, connected=bool(lib), **st)

    def _team_skills_path(self):
        return main.CONFIG_DIR / "team_skills_updates.json"

    def _team_skills_usage_path(self):
        return self._team_skills_path().parent / "team_skills_usage.json"

    def _team_skills_backup_dir(self):
        """Where the Update button puts the old copy: ShellBot's own folder, outside every skills folder."""
        return self._team_skills_path().parent / "team_skills_backup"

    def _team_skills_store(self):
        return secrets.SecretStore(teamskills_upstream.SERVICE, self._connect().backend)

    def _team_skills_homes(self) -> list:
        """Claude Code's homes, whose conversation records the usage report counts: ~/.claude and each account folder."""
        homes = [Path.home() / ".claude"]
        try:
            more = sorted(p for p in (self._team_skills_path().parent / "account-profiles" / "claude").iterdir() if p.is_dir())
        except OSError:
            more = []
        return homes + more

    def _team_skills_usage_drop(self, on: bool) -> None:
        """Switched off or disconnected: the usage report is turned off too, once. Never turned on here (no kept file), a
        key store that cannot be read, or one that still has the address and the key: nothing is done."""
        if getattr(self, "_team_skills_usage_gone", False):
            return
        if not self._team_skills_usage_path().exists():
            self._team_skills_usage_gone = True          # turning it on writes this first: never on here, the key store is not asked
            return
        store = self._team_skills_store()
        if on:
            try:
                if store.get("address") and store.get("token"):
                    return
            except Exception:
                return
        if team_skills_usage.turn_off(store, self._team_skills_usage_path()):
            self._team_skills_usage_gone = True
            self._team_skills_usage_noted = {}

    def _team_skills_usage_bots(self) -> list:
        """The names of this computer's own bots now (not ones on another computer): only these go with a report."""
        roster = self._team_skills_config().get("agent_roster") or {}
        return sorted(r for r, e in roster.items() if bots.is_bot(e) and not bots.is_external(e))

    def _team_skills_usage_note(self, sid: str, csid: str) -> None:
        """A tab told us its Claude conversation (a hook event): while the usage report is on, note which bot it is.
        Off (no kept file): nothing is noted or remembered, so turning on notes it then. A conversation is looked up again
        after NOTE_AGAIN_S (a tab made a bot, or a bot renamed, while it runs)."""
        noted = getattr(self, "_team_skills_usage_noted", None)
        if noted is None:
            noted = self._team_skills_usage_noted = {}
        now = time.time()
        if not csid or now - noted.get(csid, -1e18) < NOTE_AGAIN_S:
            return
        path = self._team_skills_usage_path()
        if not path.exists():
            return
        team_skills_usage.note_bot(path, csid, self._bots_role_of(sid), now)
        if len(noted) > team_skills_usage.BOTS_KEPT:
            noted.clear()
        noted[csid] = now

    def _team_skills_usage_note_tabs(self) -> None:
        """Just turned on: each open tab's present conversation, so a bot that is only waiting is known too. Never fails
        the button: a tab that cannot be looked up is noted at its next hook event."""
        try:
            tabs = list(self.sessions.items())
        except Exception:
            tabs = []
        for sid, s in tabs:
            csid = getattr(s, "session_id", "") or ""
            if csid and getattr(s, "alive", True):
                try:
                    self._team_skills_usage_note(sid, str(csid))
                except Exception:
                    _swallow("team-skills:usage-note")

    def _team_skills_config(self) -> dict:
        return main.load_config()

    def _team_skills_on(self) -> bool:
        return teamskills_upstream.switched_on(self._team_skills_config())

    def _team_skills_library(self) -> str:
        """The fingerprint of the library saved on the Connect page, or "" when there is no address and key."""
        address, token = teamskills_upstream.stored(self._connect().backend)      # the key store the Connect page saved to
        return team_skills.fingerprint(address) if address and token else ""

    def _team_skills_state(self, lib: str = None) -> dict:
        """What was kept, when it is the saved library's answer; otherwise it is removed (disconnected, another address)."""
        path = self._team_skills_path()
        lib = self._team_skills_library() if lib is None else lib
        st = team_skills.load(path)
        if not lib or st.get("library") != lib:
            team_skills.forget(path)
            return {}
        return st

    def _team_skills_inside(self) -> dict:
        """{label: folder} a skills folder must really be in to be updated: a bot's, in the bots' folder."""
        return {label: bots.memory_root() for label, _r in self._team_skills_roots() if label.startswith("bot:")}

    def _team_skills_roots(self) -> list:
        """[(label, folder)]: each AI program's skills folder, then each bot's own. Labels, never paths, reach the page."""
        roots = [(p.parent.name.lstrip(".") or "skills", p) for p in bots.skill_roots()]
        roster = self._team_skills_config().get("agent_roster") or {}
        roots += [(f"bot:{role}", bots.skills_dir(role)) for role, entry in sorted(roster.items()) if bots.is_memory_bot(entry)]
        return roots

    def _team_skills_tick(self, now: float) -> None:
        nxt = getattr(self, "_team_skills_next", 0.0)
        if not nxt:
            self._team_skills_next = now + FIRST_TICK_S
            self._team_skills_sync()                         # switched off while ShellBot was closed: off now, not 2 minutes later
            return
        if now < nxt:
            return
        self._team_skills_next = now + TEAM_SKILLS_TICK_S
        try:
            self._team_skills_kick()
        except Exception:
            _swallow("team-skills:tick")

    def _team_skills_sync(self) -> None:
        """The settings were saved (main.Api.save_settings), or ShellBot has just started: the library switched off turns
        the usage report off now, as the page says, not at the next background pass. Never fails the save."""
        try:
            if not self._team_skills_on():
                self._team_skills_kick()
        except Exception:
            _swallow("team-skills:sync")

    def _team_skills_kick(self, page: bool = False, force: bool = False) -> bool:
        """Start a check when one is due (`force`: now, after an update); switched off, forget what was kept. True when a
        check was started."""
        path, on = self._team_skills_path(), self._team_skills_on()
        if not on:
            team_skills.forget(path)
            self._team_skills_usage_drop(on)
            return False
        if getattr(self, "_team_skills_busy", False):
            return False
        lib = self._team_skills_library()                    # reads the key store: not under the lock
        st = self._team_skills_state(lib)
        if not lib:
            self._team_skills_usage_drop(on)
            return False
        self._team_skills_usage_gone = False
        with _LOCK:
            if getattr(self, "_team_skills_busy", False) or not (force or team_skills.due(st, time.time(), page)):
                return False
            self._team_skills_busy = True
        threading.Thread(target=self._team_skills_run, daemon=True, name="team-skills").start()
        return True

    def _team_skills_run(self) -> None:
        lib, path = None, self._team_skills_path()
        try:
            address, token = teamskills_upstream.stored(self._connect().backend)      # the key store the Connect page saved to
            lib = teamskills_upstream.Library(address, token) if address and token else None
            fp = team_skills.fingerprint(address) if lib else ""
            roots = self._team_skills_roots()
            st = team_skills.run(path, roots, lib.check_updates if lib else None, library=fp)
            # switched off, disconnected or pointed elsewhere while it was asking: what came back is not kept
            if not self._team_skills_on() or self._team_skills_library() != fp:
                team_skills.forget(path)
            elif lib:
                self._team_skills_usage_run(lib, fp, roots, sending=not st.get("error"))
        except Exception:
            _swallow("team-skills")
        finally:
            if lib is not None:
                lib.close()
            self._team_skills_busy = False

    def _team_skills_usage_run(self, lib, fp: str, roots: list, sending: bool) -> None:
        """The usage report's pass (off: it only makes sure nothing is kept). Sent only when the update check got through."""
        self._team_skills_usage_busy = True
        try:
            team_skills_usage.run(self._team_skills_usage_path(), self._team_skills_store(), lib.report_usage if sending else None,
                                  roots, self._team_skills_homes(), fp,
                                  still_on=lambda: self._team_skills_on() and self._team_skills_library() == fp,
                                  bots_now=self._team_skills_usage_bots())
        except Exception:
            _swallow("team-skills:usage")
        finally:
            self._team_skills_usage_busy = False

    def _connect_refresh_now(self) -> str:
        """The same check on demand (what the monitor does once an hour): {"success", "checked", "attention"}."""
        return _answer(success=True, **self._connect().refresh_all(force=True))

    def _connect_sfctl(self, args: dict) -> dict:
        action, service = str(args.get("action") or ""), str(args.get("service") or "")
        as_json, eng = bool(args.get("json")), self._connect()
        lang = sf_lang.prompt_lang()

        def line(st):
            return health.words(st, lang)

        def done(ok, text, payload):
            return {"success": ok, "message": json.dumps(payload, ensure_ascii=False) if as_json else text}

        if eng.detected is None:
            self._connect_detect_kick()
        if action == "list":
            rows = eng.list()
            return done(True, "\n".join(line(s) for s in rows) or sf_lang.ui("(no services)", "（沒有服務）"),
                        {"services": rows})
        if not eng.registry.get(service) and not (action == "disconnect" and eng.registry.known(service)):
            ids = ", ".join(eng.registry.ids()) or sf_lang.ui("none", "無")
            return {"success": False, "message": sf_lang.ui(f"Unknown service '{service}'. Known: {ids}", f"不認得「{service}」。可用：{ids}")}
        if action == "status":
            res = eng.refresh(service, force=bool(args.get("refresh"))) if args.get("refresh") else eng.snapshot(service)
            text = line(res["status"])
            if res["success"] and eng.store.get(service).get("state") not in ("connected", "not_started", None, ""):
                more = health.step_words(service, eng.view(service), lang)
                text += ("\n" + more) if more else ""
            return done(res["success"], text, res)
        if action == "step":
            return self._connect_sfctl_step(service, str(args.get("op") or ""), str(args.get("act") or ""), as_json, lang)
        if action == "start":
            res = eng.start(service, route=str(args.get("route") or "") or None, reconnect=bool(args.get("reconnect")))
            if not res["success"]:
                return done(False, reg_mod.pick(res["message"]["text"], lang) + " " + reg_mod.pick(res["message"]["next"], lang), res)
            step = (res["view"] or {}).get("step")
            text = line(res["status"])
            if step and eng.store.get(service).get("state") != "connected":
                text += "\n" + sf_lang.ui("Now: ", "現在：") + reg_mod.pick(step["title"], lang)
                text += "\n" + sf_lang.ui("Continue in ShellBot: Settings → Connect.", "請到 ShellBot 的「設定 → 連結」繼續。")
                text += "\n" + health.step_words(service, res["view"], lang)
            return done(True, text, res)
        if action == "test":
            res = eng.test(service)
            if res["success"] and (res.get("result") or {}).get("state") in ("running", "needs_user"):
                threading.Thread(target=self._connect_poll_test, args=(service,), daemon=True, name=f"connect-test-{service}").start()
                text = line(res["status"]) + "\n" + sf_lang.ui(f"Testing; see the result with: sfctl connect status {service}",
                                                                f"測試進行中；結果請看：sfctl connect status {service}")
                return done(True, text, res)
            text = line(res["status"]) if res["success"] else reg_mod.pick(res["message"]["text"], lang) + " " + reg_mod.pick(res["message"]["next"], lang)
            return done(res["success"], text, res)
        if action == "disconnect":
            res = eng.disconnect(service)
            return done(res["success"], line(res["status"]) if res["success"] else reg_mod.pick(res["message"]["text"], lang), res)
        return {"success": False, "message": "usage: sfctl connect list|status|start|step|test|disconnect [service]"}

    def _connect_sfctl_step(self, service: str, op: str, act: str, as_json: bool, lang: str) -> dict:
        """sfctl connect step <service> check|act|done|back [--action ID]: one move on the step in front of the person,
        for a bot that finishes a connection in a conversation. The answer is the service's line and the step it is on
        now (step_words). `done` is the person's word that they did it: a bot presses it only for a step ShellBot can
        verify, or after the person says so (docs/ai-skill.md §4.8)."""
        eng = self._connect()
        if op not in ("check", "act", "done", "back"):
            return {"success": False, "message": sf_lang.ui("usage: sfctl connect step <service> check|act|done|back [--action ID]",
                                                              "用法：sfctl connect step <service> check|act|done|back [--action ID]")}
        view = eng.view(service) or {}
        if (view.get("step") or {}).get("kind") == "test" and op != "back":
            return {"success": False, "message": sf_lang.ui(f"This step is the test: run sfctl connect test {service}",
                                                              f"這一步是測試：跑 sfctl connect test {service}")}
        before = (view.get("step") or {}).get("id")
        res = eng.step(service, op, {"action": act} if op == "act" else {})
        if not res["success"]:
            hint = sf_lang.ui(f" Start it with: sfctl connect start {service}", f" 先跑：sfctl connect start {service}") if res.get("code") == "not_started" else ""
            text = reg_mod.pick(res["message"]["text"], lang) + " " + reg_mod.pick(res["message"]["next"], lang) + hint
            return {"success": False, "message": json.dumps(res, ensure_ascii=False) if as_json else text}
        text = health.words(res["status"], lang)
        did = eng.last_result(service, before) if op == "act" and before else None
        if did and did.get("text"):
            text += "\n" + sf_lang.ui("Did: ", "做了：") + f"{did['action']} → " + reg_mod.pick(did["text"], lang)
        more = health.step_words(service, res.get("view"), lang, with_result=not did) if res["status"]["state"] != "connected" else ""
        return {"success": True, "message": json.dumps(res, ensure_ascii=False) if as_json else text + (("\n" + more) if more else "")}

    def _connect_poll_test(self, service: str, limit: float = 240.0):
        """Poll a test that sfctl started until it is done, so the result lands in the saved state without
        the sfctl thread (which runs every command) waiting for it."""
        eng, end = self._connect(), time.time() + limit
        while time.time() < end:
            time.sleep(2.0)
            rec = eng.store.get(service)
            res = eng.test(service, handle=rec.get("test_handle") or None)
            if not res["success"] or (res.get("result") or {}).get("state") == "done":
                return
