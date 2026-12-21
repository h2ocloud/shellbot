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
The tab itself is NOT read-only here: if your bots' tabs run with permissions bypassed (common), the glasses can make
them act as freely as you can, so whoever holds the token can make an allowed bot act. `mode: readonly` keeps the headless read-only Claude (even_agent.HeadlessBackend).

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
QUEUE_GIVE_UP_S = 1800.0 + 60.0     # the app gives up a queued send after tab_delivery.QUEUE_MAX_WAIT (30 min)
MISSING_GRACE_S = 30.0              # a line sent to an idle tab is in the transcript within seconds
MISSING_GRACE_WORKING_S = 300.0     # a working tab takes a typed line when its turn reaches it
MISSING_KEEP_MAX_S = 7200.0         # a working tab whose transcript still lacks our line: kept this long, then given up
CONVO_LIMIT = 400                   # the app's maximum for `conversation`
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
MSG_TOO_LONG = "做完了，內容太長或太久，請在電腦上看。"
MSG_NO_TEXT = "做完了，沒有文字回覆，請在電腦上看。"
MSG_MERGED = "（和下一句一起回）"


def queued_reply(name, reason) -> str:
    """What to say when the app queued the line instead of typing it in, by the app's own reason."""
    return {"draft": f"{name} 的輸入框有你還沒送出的字，這句排在後面；清掉後才會送。",
            "decision": f"{name} 在等你在電腦上做決定，這句排在後面。",
            "telegram": f"{name} 正在處理 Telegram 的訊息，這句排在後面。"}.get(
        reason, f"{name} 現在不能接，這句排在後面。")


def queued_note(reason) -> str:
    return {"draft": "輸入框有未送出的字", "decision": "在等你做決定", "telegram": "在處理 Telegram 的訊息"}.get(reason, "現在不能接")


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
_CTRL = re.compile("[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029\U000e0000-\U000e007f\u202a-\u202e\u2066-\u2069]")   # = term_text._CONTROLS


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


# ── reading our answer out of a transcript ────────────────────────────────
def read_segment(turns, tag):
    """What the tab's transcript says about the line tagged `tag`. None when the line is not in `turns`.
    Else {"finished", "reply", "merged"}: our segment runs from the tagged user turn to the NEXT user turn
    (exclusive). It is finished when it ends with assistant text or a later user turn exists; the reply is its
    last assistant text, and only when no tool call follows that text (text before a tool call is a progress
    note, not the answer). A segment with no text because the next glasses line joined the same turn mid-turn
    takes the following segment's final text (merged). A line typed at the computer or sent from Telegram after
    ours is never taken for our answer."""
    idx = next((i for i in range(len(turns) - 1, -1, -1)
                if turns[i].get("kind") == "user_msg" and tag in str(turns[i].get("text") or "")), None)
    if idx is None:
        return None
    segs, cur = [], []
    for t in turns[idx + 1:]:
        if t.get("kind") == "user_msg":
            segs.append((cur, t))
            cur = []
        else:
            cur.append(t)
    segs.append((cur, None))

    def one(i):
        body, nxt = segs[i]
        texts = [x for x in body if x.get("kind") == "assistant_text" and str(x.get("text") or "").strip()]
        finished = bool(nxt) or bool(body and body[-1].get("kind") == "assistant_text")
        if not texts:
            return finished, "", nxt
        last = max(j for j, x in enumerate(body) if x.get("kind") == "assistant_text" and str(x.get("text") or "").strip())
        interim = any(x.get("kind") == "tool_call" for x in body[last + 1:])
        return finished, ("" if interim else str(body[last].get("text") or "")), nxt

    finished, reply, nxt = one(0)
    if not reply and finished and nxt is not None and str(nxt.get("text") or "").startswith(MARK) \
            and not any(x.get("kind") == "assistant_text" for x in segs[0][0]):
        f2, r2, _ = one(1)
        return {"finished": f2, "reply": (MSG_MERGED + r2) if r2 else "", "merged": True}
    return {"finished": finished, "reply": reply, "merged": False}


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

    def bot_tab(self, role) -> str:
        """The tab the app itself calls the bot's own (bot_names.bot_tab: its binding first, else a tab titled with its
        name), or ""."""
        titles = [{"sid": t["sid"], "title": t.get("label") or ""} for t in self.tabs]
        return bot_names.bot_tab(role, self.roster, titles, self.bindings)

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
        known = [(world.label(r), r) for r in world.roster] + [(r, r) for r in world.roster]
        if strict:                        # 切到 also knows the open tabs' titles; 找 / 叫 only bots, so a plain sentence stays one
            known += [(tb.get("label") or tb["sid"], tb["sid"]) for tb in world.tabs]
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
        main = world.bot_tab(t.role) if t.kind == "bot" else ""
        return main if main in t.sids else (t.sids[0] if t.sids else "")

    def _wake(self, world, t):
        """(sid, "") when the bot's tab can take the line now, else ("", what to say). A tab `bots_wake` has just
        opened is never typed into: readiness is not exposed over RPC, and a booting CLI would take the paste and
        Enter as the answer to its startup dialog (the app's own brief races it too)."""
        res = self._call("bots_wake", {"role": t.role}, 30.0)
        if "Unknown command" in str(res.get("message", "")):
            return "", f"{t.name} 在休息中，請先在電腦上叫醒。"
        details = res.get("details") or {}
        sid = details.get("sid") or ""
        if not res.get("success") or not sid:
            return "", f"{t.name} 現在叫不醒。"
        if details.get("existed"):
            return sid, ""
        return "", f"已叫醒 {t.name}，等它開好（大約半分鐘）再說一次。"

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
        # the tag stays at the end: `conversation` hands a user line over whole (agent_status._content_text has no cap)
        payload = f"{MARK}{clean}\n\n{prompt}（眼鏡編號 {tag}）"
        res = self._call("send", {"sid": sid, "text": payload, "submit": True, "person": True, "what": "glasses"}, 20.0)
        if not res.get("success"):
            self.log.write(f"conn={row['id']} live send refused sid={sid} code={res.get('code', '')}")
            return f"送給 {t.name} 沒成功，請稍後再試。"
        item = {"sid": sid, "role": t.key, "name": t.name, "sent_at": sent_at, "text_hash": tag, "state": "sent"}
        details = res.get("details") or {}
        if details.get("queued"):
            item.update(state="queued", reason=str(details.get("reason") or ""))
            self._remember(row["id"], item)
            self.log.write(f"conn={row['id']} live queued sid={sid} reason={item['reason']}")
            return queued_reply(t.name, item["reason"])
        deadline = sent_at + float(st.get("live_wait_s", 20))
        last, seen = None, False
        while True:
            state, reply, seen, _ = self._poll(sid, tag, seen)
            if state == "done" and reply == last:
                self.log.write(f"conn={row['id']} live done sid={sid}")
                return shape_live(reply) or MSG_NO_TEXT
            if state == "gone":
                return f"{t.name} 的分頁不見了。"
            last = reply if state == "done" else None
            if self.now() >= deadline:
                break
            self.sleep(POLL_S)
        self._remember(row["id"], item)
        return f"已交給 {t.name}，正在做。之後問『有什麼新消息』或『{t.name} 好了嗎』。"

    def _poll(self, sid, tag, seen):
        """One look at the tab: (state, reply, seen, working). `list` first (cheap); the transcript is read only while the
        tab is not working or our line has not been seen yet. States: "gone", "missing" (our line is not in the
        newest turns), "working", "done"."""
        tab = next((x for x in (self._call("list").get("details") or {}).get("sessions", []) if x["sid"] == sid), None)
        if tab is None or not tab.get("alive", True):
            return "gone", "", seen, False
        working = tab.get("agent_state") == "working"
        if working and seen:
            return "working", "", True, True
        conv = self._call("conversation", {"sid": sid, "limit": CONVO_LIMIT})
        turns = (conv.get("details") or {}).get("turns") or [] if conv.get("success") else []
        seg = read_segment(turns, tag)
        if seg is None:
            return "missing", "", seen, working
        if working or not seg["finished"]:
            return "working", "", True, working
        return "done", seg["reply"], True, False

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
            queued = p.get("state") == "queued"
            state, reply, _, working = self._poll(p["sid"], p["text_hash"], False)
            age = self.now() - float(p.get("sent_at", 0))
            mins = max(1, int(age // 60))
            if state == "done":
                lines.append(f"{who}：{shape_live(reply) or MSG_NO_TEXT}")
            elif state == "gone":
                lines.append(f"{who}：分頁已關閉。")
            elif state == "missing" and queued:
                if self.now() - float(p.get("sent_at", 0)) > QUEUE_GIVE_UP_S:
                    lines.append(f"{who}：等太久沒送進去，請再說一次。")
                else:
                    lines.append(f"{who}：還在排隊（{queued_note(p.get('reason'))}）")
                    keep.append(p)
            elif state == "missing" and age < (MISSING_GRACE_WORKING_S if working else MISSING_GRACE_S):
                lines.append(f"{who}：還在做（{mins} 分鐘）")          # a working tab writes our line when its turn takes it
                keep.append(p)
            elif state == "missing" and working and age < MISSING_KEEP_MAX_S:
                lines.append(f"{who}：還在做（{mins} 分鐘）")          # past the grace, still working: kept, so a later ask follows it
                keep.append(p)
            elif state == "missing":                    # sent, but our line is not in the newest turns: never 排隊
                lines.append(f"{who}：{MSG_TOO_LONG}")
            else:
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
