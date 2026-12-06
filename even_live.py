"""even_live — the Even Realities endpoint's live-tab backend (connection mode `live`, the default).

What the glasses say is typed into a bot's own running tab, so work can be handed out by voice. The endpoint
is still a separate process; it reaches the running app only through the same command-file RPC `sfctl` uses
(`SfctlRpc`), with a handful of commands built in code, never from glasses text:

    list            the open tabs (sid, position, title, agent_state)
    send            to ONE sid that passed the connection's allow-list, `person: true`, the sanitised text as its body
    conversation    one sid's turns, to see whether the turn is done and what it said
    bots_wake       wake one local bot by its role (the phone's 喚醒 route; the app already has it); an app without
                    it would say "Unknown command"

Guardrails the owner chose: every line is marked 「（眼鏡）」 (so it can never start with a slash and run a CLI
command), only bots on the connection's `allow` list (or `tab:<sid>` entries) are reachable, replies are short.
The tab itself is NOT read-only here (tabs run with permissions bypassed): whoever holds the token can make an
allowed bot act. `mode: readonly` keeps the headless read-only Claude (even_agent.HeadlessBackend).

Voice commands (switching bot or tab, lists, "any news") are answered here and never typed into a tab. A turn
that is not finished within `even_agent.live_wait_s` is answered 「已交給 X」 and kept in the connection's
`pending` list; 「有什麼新消息」 fetches the results. The log holds ids, sids, states, lengths and latencies only.
"""
import hashlib
import re
import threading
import time

import bot_names
import even_agent as EA
import even_store as ES

MARK = "（眼鏡）"
TEXT_CAP = 2000
PENDING_MAX = 20
WAKE_WAIT_S = 25.0
SHAPE_LIMIT, SHAPE_AT = 300, 280
MORE_ON_COMPUTER = "…（完整內容在電腦上）"
NEWS_CAP = 1500
POLL_S = 1.0
RPC_TIMEOUT = 10.0
DEFAULT_PROMPT = ("（這句話來自使用者的 Even 眼鏡，是語音辨識的結果，可能有錯字；請照平常的方式處理。回覆會顯示在眼鏡上，"
                  "所以結尾請用約 200 字的純文字結論，不要用表格或程式碼區塊。）")

MSG_DOWN = "ShellBot 沒有回應，請確認電腦上的 ShellBot 開著。"
MSG_RESET = "眼鏡不會清掉 bot 的對話；要換對話請說『有哪些分頁』再切。"
MSG_NO_NEWS = "沒有新消息。"
MSG_NONE_ALLOWED = "這個連線沒有開放任何 bot。"


class AppDown(Exception):
    """The running app did not answer the RPC."""


# ── the app, over the command files ────────────────────────────────────────
class SfctlRpc:
    """`sfctl._rpc`: a command file the running app takes within half a second. One call at a time (its
    request id is the pid and a millisecond)."""
    _lock = threading.Lock()

    def call(self, cmd: str, args=None, timeout: float = RPC_TIMEOUT) -> dict:
        import sfctl                      # next to this file; importing it only defines functions
        with self._lock:
            return sfctl._rpc(cmd, dict(args or {}), timeout)


# ── text ───────────────────────────────────────────────────────────────────
_CTRL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f  ]")


def sanitize(text: str) -> str:
    """No ESC and no C0/C1 control character (a pasted ESC[201~ must not end bracketed paste) except newline;
    whitespace collapsed; capped."""
    t = str(text or "").replace("\t", " ").replace("\r", "\n")
    t = _CTRL.sub("", t)
    t = re.sub(r"[ 　]+", " ", t)
    t = re.sub(r" *\n *", "\n", t)
    t = re.sub(r"\n{2,}", "\n", t).strip()
    return t[:TEXT_CAP]


def fold(text) -> str:
    """For fuzzy names: case, spaces and punctuation do not count."""
    return re.sub(r"[\W_]+", "", str(text or "").casefold())


def _strip_md(line: str) -> str:
    line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
    line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)
    line = re.sub(r"(\*\*|__)(.+?)\1", r"\2", line)
    line = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"\1", line)
    line = re.sub(r"`([^`]*)`", r"\1", line)
    return re.sub(r"^\s*(#+\s*|>\s*)", "", line)


def shape_live(text: str) -> str:
    """Plain text for the glasses: no fence lines, table rows, heading marks, emphasis or link targets; over
    300 characters it is cut at a sentence end near 280 and says the rest is on the computer."""
    out = []
    for line in str(text or "").splitlines():
        s = line.strip()
        if s.startswith("```") or (s.startswith("|") and s.count("|") >= 2) or EA._SEPARATOR_ROW.match(line):
            continue
        out.append(_strip_md(line).rstrip())
    shaped = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
    if len(shaped) <= SHAPE_LIMIT:
        return shaped
    head = shaped[:SHAPE_LIMIT]
    ends = [m.end() for m in re.finditer(r"[。！？!?\n]|\.(?=\s)", head)]
    near = [e for e in ends if e >= SHAPE_AT - 120]
    cut = max(near) if near else SHAPE_AT
    return shaped[:cut].rstrip() + MORE_ON_COMPUTER


# ── voice commands ─────────────────────────────────────────────────────────
_EDGE = re.compile(r"^[\s，。！？、；：,.!?;:\"'「」『』（）()]+|[\s，。！？、；：,.!?;:\"'「」『』（）()]+$")
_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _num(s: str):
    s = str(s or "")
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if len(s) == 2 and s[0] == "十" and s[1] in _CN:
        return 10 + _CN[s[1]]
    if len(s) == 2 and s[0] in _CN and s[1] == "十":
        return _CN[s[0]] * 10
    if len(s) == 3 and s[0] in _CN and s[1] == "十" and s[2] in _CN:
        return _CN[s[0]] * 10 + _CN[s[2]]
    return _CN.get(s)


def parse_command(text: str):
    """(kind, arg) for a voice command, else None (the text is a message for the current bot). `arg` for
    switch is (name, strict): 找 / 叫 / `X好了嗎` only count when the name turns out to be a known one."""
    t = re.sub(r"\s+", "", _EDGE.sub("", str(text or "")))
    if not t:
        return None
    if t.casefold() in ("新對話", "/new"):
        return ("reset", None)
    m = re.fullmatch(r"切(?:換)?到(?:第([0-9零〇一二兩三四五六七八九十]+)個?分頁|分頁([0-9零〇一二兩三四五六七八九十]+)個?)", t)
    if m:
        n = _num(m.group(1) or m.group(2))
        return ("pin", n) if n else None
    m = re.fullmatch(r"回到(.+?)的?主分頁", t)
    if m:
        return ("home", m.group(1))
    if re.fullmatch(r"(?:有哪些|有什麼|列出)[bB][oO][tT]|[bB][oO][tT](?:列表|清單)", t):
        return ("bots", None)
    if re.fullmatch(r"(?:現在|目前)是誰", t):
        return ("who", None)
    if t == "有哪些分頁":
        return ("tabs", None)
    if re.fullmatch(r"有什麼新(?:消息|訊息)|有新(?:消息|訊息)嗎|進度", t):
        return ("news", "")
    m = re.fullmatch(r"(.+?)(?:好了嗎|好了沒|完成了嗎)", t)
    if m:
        return ("news", m.group(1))
    m = re.fullmatch(r"(切到|切換到|找|叫)(.+)", t)
    if m:
        return ("switch", (m.group(2), m.group(1) in ("切到", "切換到")))
    return None


def match_names(query: str, candidates):
    """The candidates (name, value) a spoken name points at: exact, else prefix, else substring (case, spaces
    and punctuation ignored); the first step that finds anything decides."""
    q = fold(query)
    if not q:
        return []
    cand = [(fold(n), n, v) for n, v in candidates if fold(n)]
    for test in (lambda f: f == q, lambda f: f.startswith(q), lambda f: q in f):
        hit = [(n, v) for f, n, v in cand if test(f)]
        if hit:
            uniq = []
            for n, v in hit:
                if all(v is not u[1] and v != u[1] for u in uniq):
                    uniq.append((n, v))
            return uniq
    return []


def _or(names):
    names = list(names)
    return "、".join(names[:-1]) + " 還是 " + names[-1] if len(names) > 1 else names[0]


# ── what the app has open ──────────────────────────────────────────────────
class World:
    """The open tabs and this computer's bots at one moment."""

    def __init__(self, tabs, cfg):
        self.tabs = [t for t in tabs if t.get("alive", True)]
        self.roster = ES.local_bots(cfg)
        self.bindings = cfg.get("bots_sessions") or {}
        titles = [{"sid": t["sid"], "title": t.get("label") or ""} for t in self.tabs]
        self._roles = {t["sid"]: bot_names.role_of_tab(t["sid"], self.roster, titles, self.bindings) for t in self.tabs}

    def tab(self, sid):
        return next((t for t in self.tabs if t["sid"] == sid), None)

    def role_of(self, sid) -> str:
        return self._roles.get(sid, "")

    def tabs_of(self, role):
        return [t for t in self.tabs if self._roles.get(t["sid"]) == role]

    def label(self, role) -> str:
        return str((self.roster.get(role) or {}).get("label") or role)


def state_word(world, sids) -> str:
    live = [world.tab(s) for s in sids if world.tab(s)]
    if not live:
        return "休息中"
    return "在忙" if any(t.get("agent_state") == "working" for t in live) else "醒著"


class Target:
    def __init__(self, key, name, kind, role, sids):
        self.key, self.name, self.kind, self.role, self.sids = key, name, kind, role, sids


def targets_of(row, world):
    """The connection's allow list as live targets, in its order."""
    out = []
    for entry in row.get("allow") or []:
        if str(entry).startswith("tab:"):
            sid = str(entry)[4:]
            tab = world.tab(sid)
            out.append(Target(entry, (tab or {}).get("label") or sid, "tab", world.role_of(sid), [sid] if tab else []))
        else:
            role = ES.resolve_bot(entry, {"agent_roster": {r: e for r, e in world.roster.items()}}) or entry
            out.append(Target(role, world.label(role), "bot", role, [t["sid"] for t in world.tabs_of(role)]))
    return out


def sid_allowed(row, world, sid) -> bool:
    if f"tab:{sid}" in (row.get("allow") or []):
        return True
    role = world.role_of(sid)
    return bool(role) and any(t.kind == "bot" and t.role == role for t in targets_of(row, world))


# ── the backend ────────────────────────────────────────────────────────────
class LiveBackend(EA.Backend):
    def __init__(self, store, rpc=None, log=None, settings=None, now=time.time, sleep=time.sleep, config=None):
        self.store = store
        self.rpc = rpc or SfctlRpc()
        self.log = log or EA.Log()
        self._settings = settings or (lambda: EA.load_settings())
        self.now, self.sleep = now, sleep
        self._config = config or ES.read_config

    # -- plumbing
    def settings(self) -> dict:
        try:
            return self._settings()
        except Exception:
            return dict(EA.DEFAULT_SETTINGS)

    def _call(self, cmd, args=None, timeout=RPC_TIMEOUT) -> dict:
        res = self.rpc.call(cmd, args or {}, timeout)
        if not isinstance(res, dict):
            raise AppDown()
        if not res.get("success") and "ShellBot not responding" in str(res.get("message", "")):
            raise AppDown()
        return res

    def _world(self) -> World:
        res = self._call("list")
        if not res.get("success"):
            raise AppDown()
        return World((res.get("details") or {}).get("sessions") or [], self._config())

    def _save(self, conn_id, **fields):
        self.store.update(conn_id, **fields)

    def on_reset(self, conn: dict) -> str:
        return MSG_RESET

    def reset(self, conn: dict) -> None:
        pass

    # -- entry
    def handle(self, conn: dict, text: str) -> str:
        t0 = self.now()
        row = self.store.find(conn["id"]) or conn
        try:
            cmd = parse_command(text)
            if cmd and cmd[0] == "reset":
                return MSG_RESET
            world = self._world()
            reply = self._command(row, world, cmd, text) if cmd else None
            if reply is None:
                reply = self._send(row, world, text)
        except AppDown:
            self.log.write(f"conn={conn['id']} live app not answering")
            return MSG_DOWN
        self.log.write(f"conn={conn['id']} live in={len(text)} out={len(reply)} {int((self.now() - t0) * 1000)}ms")
        return reply

    # -- voice commands
    def _command(self, row, world, cmd, spoken):
        kind, arg = cmd
        targets = targets_of(row, world)
        if kind == "bots":
            if not targets:
                return MSG_NONE_ALLOWED
            return "\n".join(f"{i}. {t.name}（{state_word(world, t.sids)}）" for i, t in enumerate(targets, 1))
        if kind == "who":
            t = self._current(row, world, targets)
            if t is None:
                return "還沒有選定的 bot，請說『有哪些 bot』再『切到 X』。"
            pin = world.tab(self._pin(row, world))
            return f"現在是 {t.name}" + (f"，第 {pin['position']} 個分頁「{pin.get('label') or pin['sid']}」。" if pin else "。")
        if kind == "tabs":
            return self._tabs(row, world, targets)
        if kind == "pin":
            return self._pin_tab(row, world, targets, arg)
        if kind in ("switch", "home"):
            name, strict = (arg if kind == "switch" else (arg, True))
            return self._switch(row, world, targets, name, strict, home=(kind == "home"))
        if kind == "news":
            return self._news(row, world, targets, arg)
        return None

    def _current(self, row, world, targets):
        want = (row.get("current") or {}).get("target")
        return next((t for t in targets if t.key == want), None) or (targets[0] if targets else None)

    def _pin(self, row, world) -> str:
        sid = (row.get("current") or {}).get("pin") or ""
        return sid if sid and world.tab(sid) and sid_allowed(row, world, sid) else ""

    def _switch(self, row, world, targets, name, strict, home=False):
        hits = match_names(name, [(t.name, t) for t in targets] + [(t.key, t) for t in targets if t.kind == "bot"])
        if len(hits) > 1:
            return f"你是說 {_or([h[0] for h in hits[:3]])}？"
        if hits:
            t = hits[0][1]
            self._save(row["id"], current={"target": t.key, "pin": ""})
            if home:
                return f"已回到 {t.name} 的主分頁。"
            return f"已切到 {t.name}。{state_word(world, t.sids)}。"
        known = [(world.label(r), r) for r in world.roster] + [(r, r) for r in world.roster] + \
                [(tb.get("label") or tb["sid"], tb["sid"]) for tb in world.tabs]
        if match_names(name, known):
            return f"眼鏡不能叫 {name}。"
        return f"找不到 {name}。" if strict else None

    def _tabs(self, row, world, targets):
        t = self._current(row, world, targets)
        if t is None:
            return MSG_NONE_ALLOWED
        tabs = [world.tab(s) for s in t.sids if world.tab(s)]
        if not tabs:
            return f"{t.name} 目前沒有開著的分頁。"
        pin = self._pin(row, world)
        lines = [f"{i}. 第 {tb['position']} 個分頁「{tb.get('label') or tb['sid']}」"
                 f"（{'在忙' if tb.get('agent_state') == 'working' else '醒著'}）{' ◀' if tb['sid'] == pin else ''}"
                 for i, tb in enumerate(tabs, 1)]
        return f"{t.name} 的分頁：\n" + "\n".join(lines)

    def _pin_tab(self, row, world, targets, n):
        tab = next((tb for tb in world.tabs if tb.get("position") == n), None)
        if tab is None:
            return f"沒有第 {n} 個分頁。"
        if not sid_allowed(row, world, tab["sid"]):
            return f"眼鏡不能用第 {n} 個分頁。"
        role = world.role_of(tab["sid"])
        key = next((t.key for t in targets if t.kind == "bot" and t.role == role), None) or f"tab:{tab['sid']}"
        self._save(row["id"], current={"target": key, "pin": tab["sid"]})
        return f"已切到第 {n} 個分頁「{tab.get('label') or tab['sid']}」。"

    # -- sending
    def _target_sid(self, row, world, t):
        pin = self._pin(row, world)
        if pin and (t.kind == "tab" and f"tab:{pin}" == t.key or world.role_of(pin) == t.role):
            return pin
        return t.sids[0] if t.sids else ""

    def _wake(self, world, t):
        """The tab of a sleeping bot, or a sentence to say instead."""
        res = self._call("bots_wake", {"role": t.role}, 30.0)
        if "Unknown command" in str(res.get("message", "")):
            return "", f"{t.name} 在休息中，請先在電腦上叫醒。"
        sid = (res.get("details") or {}).get("sid") or ""
        if not res.get("success") or not sid:
            return "", f"{t.name} 現在叫不醒。"
        deadline = self.now() + WAKE_WAIT_S
        seen = None
        while self.now() < deadline:
            tab = next((x for x in (self._call("list").get("details") or {}).get("sessions", []) if x["sid"] == sid and x.get("alive", True)), None)
            if tab and tab.get("agent_state") != "working":
                seen = seen or self.now()
                if self.now() - seen >= 3.0:
                    return sid, ""
            self.sleep(POLL_S)
        return "", f"{t.name} 還在開機，請稍後再說一次。"

    def _send(self, row, world, text):
        targets = targets_of(row, world)
        t = self._current(row, world, targets)
        if t is None:
            return MSG_NONE_ALLOWED
        sid = self._target_sid(row, world, t)
        if not sid:
            if t.kind == "tab":
                return f"{t.name} 的分頁已經關了。"
            sid, why = self._wake(world, t)
            if not sid:
                return why
        clean = sanitize(text)
        if not clean:
            return EA.MSG_EMPTY
        sent_at = self.now()
        tag = hashlib.sha256(f"{sent_at}|{clean}".encode("utf-8")).hexdigest()[:8]
        st = self.settings()
        prompt = st.get("live_prompt") or DEFAULT_PROMPT
        payload = f"{MARK}{clean}\n\n{prompt}（眼鏡編號 {tag}）"
        res = self._call("send", {"sid": sid, "text": payload, "submit": True, "person": True, "what": "glasses"}, 20.0)
        if not res.get("success"):
            self.log.write(f"conn={row['id']} live send refused sid={sid} code={res.get('code', '')}")
            return f"送給 {t.name} 沒成功，請稍後再試。"
        item = {"sid": sid, "role": t.key, "name": t.name, "sent_at": sent_at, "text_hash": tag, "state": "sent"}
        if (res.get("details") or {}).get("queued"):
            item["state"] = "queued"
            self._remember(row["id"], item)
            return f"{t.name} 正在忙，已排進去，空下來就會做。之後問『有什麼新消息』。"
        deadline = sent_at + float(st.get("live_wait_s", 20))
        last = None
        while True:
            state, reply = self._read(sid, tag)
            if state == "done" and reply == last:
                self.log.write(f"conn={row['id']} live done sid={sid}")
                return shape_live(reply) or f"{t.name} 做完了，沒有文字回覆。"
            if state == "gone":
                return f"{t.name} 的分頁不見了。"
            last = reply if state == "done" else None
            if self.now() >= deadline:
                break
            self.sleep(POLL_S)
        self._remember(row["id"], item)
        return f"已交給 {t.name}，正在做。之後問『有什麼新消息』或『{t.name} 好了嗎』。"

    def _read(self, sid, tag):
        """("queued" | "working" | "done", the last assistant text after our line)."""
        conv = self._call("conversation", {"sid": sid, "limit": 60})
        turns = (conv.get("details") or {}).get("turns") or [] if conv.get("success") else []
        idx = next((i for i in range(len(turns) - 1, -1, -1)
                    if turns[i].get("kind") == "user_msg" and tag in str(turns[i].get("text") or "")), None)
        if idx is None:
            return "queued", ""
        said = [str(x.get("text") or "") for x in turns[idx + 1:] if x.get("kind") == "assistant_text" and str(x.get("text") or "").strip()]
        tab = next((x for x in (self._call("list").get("details") or {}).get("sessions", []) if x["sid"] == sid), None)
        if tab is None:
            return "gone", ""
        if tab.get("agent_state") == "working" or not said:
            return "working", ""
        return "done", said[-1]

    # -- pending results
    def _remember(self, conn_id, item):
        row = self.store.find(conn_id) or {}
        self._save(conn_id, pending=((row.get("pending") or []) + [item])[-PENDING_MAX:])

    def _news(self, row, world, targets, name):
        pending = list(row.get("pending") or [])
        if name:
            hits = match_names(name, [(p.get("name") or p.get("role"), p) for p in pending])
            if not hits:
                if match_names(name, [(t.name, t) for t in targets]):
                    return f"{name}：沒有等著的事。"
                return None                              # "X 好了嗎" about something that is no bot: an ordinary message
            want = {id(h[1]) for h in hits}
            pending = [p for p in pending if id(p) in want]
        if not pending:
            return MSG_NO_NEWS
        lines, keep = [], []
        shown = {id(p) for p in pending}
        for p in sorted(pending, key=lambda p: p.get("sent_at", 0)):
            who = p.get("name") or p.get("role")
            state, reply = self._read(p["sid"], p["text_hash"])
            if state == "done":
                lines.append(f"{who}：{shape_live(reply) or '做完了。'}")
            elif state == "gone":
                lines.append(f"{who}：分頁已關閉。")
            elif state == "queued":
                lines.append(f"{who}：還在排隊")
                keep.append(p)
            else:
                mins = max(1, int((self.now() - float(p.get("sent_at", 0))) // 60))
                lines.append(f"{who}：還在做（{mins} 分鐘）")
                keep.append(p)
        rest = [p for p in (row.get("pending") or []) if id(p) not in shown]
        self._save(row["id"], pending=(rest + keep)[-PENDING_MAX:])
        return "\n".join(lines)[:NEWS_CAP]


# ── choosing a backend per connection ──────────────────────────────────────
def mode_of(conn: dict) -> str:
    m = str(conn.get("mode") or "")
    return m if m in ("live", "readonly") else ("readonly" if conn.get("target") else "live")


class RoutingBackend(EA.Backend):
    """live for a connection in live mode, the headless read-only Claude for `readonly`."""

    def __init__(self, live, readonly):
        self.live, self.readonly = live, readonly

    def _for(self, conn):
        return self.live if mode_of(conn) == "live" else self.readonly

    def handle(self, conn, text):
        return self._for(conn).handle(conn, text)

    def reset(self, conn):
        self._for(conn).reset(conn)

    def on_reset(self, conn):
        return self._for(conn).on_reset(conn)


def default_backend(store, runner=None, log=None, settings=None, rpc=None):
    log = log or EA.Log()
    return RoutingBackend(LiveBackend(store, rpc=rpc, log=log, settings=settings),
                          EA.HeadlessBackend(store, runner=runner, log=log, settings=settings))
