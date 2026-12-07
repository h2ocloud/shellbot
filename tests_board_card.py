#!/usr/bin/env python3
"""Cards the person opens on the board (board_card.py, api_tasks.py's `task_user_create`, state_store.py schema 3), with a stand-in app.

Asked for: until now only bots opened cards (`sfctl task add`); the person can open one themselves, quickly, and the bot that gets it
reads what they wrote.
  - a card with only a title works; one with all six fields keeps every one of them; the person's card says so (`origin board`)
  - schema 2 → 3: an older file is copied first, its tasks are intact and the new columns are NULL; an old card shows and works as before
  - `sfctl task show` prints the detail, the budget and the done-when; a bot's wake-up brief carries them (the detail cut, with where to read it all)
  - the form is checked on this side: a title (at most 200), a detail (at most 8000), a budget from 0 to 100, a due time that parses, an owner that is
    exactly a bot of this computer (an external bot, a made-up name: refused)
  - 「主要 bot 分派」: the first primary bot owns it until it hands it out; an awake owner is handed ONE line through the tidy's delivery, a resting one nothing
  - the budget: the weekly % is read when work starts and when it ends, the difference is kept as an approximation; two readings of different accounts or
    weeks are not compared; past the budget the card is marked once and the person gets ONE notice; nothing is stopped
  - the list rows have no detail text (`has_detail`), the card's own read has it; texts are masked line by line
  - nothing of it is reachable from sfctl, the command-file RPC, Frame Link's office table or the phone
Demo data only. Run: .venv/bin/python tests_board_card.py
"""
import atexit
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.modules.setdefault("webview", MagicMock())
import api_bots  # noqa: E402
import api_tasks  # noqa: E402
import board_card as bc  # noqa: E402
import desktop_notify  # noqa: E402
import link_office  # noqa: E402
import state_store as ss  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:500]}")


ZH = lambda en, zh: zh      # noqa: E731
api_tasks._ = ZH
bc._ = ZH
ROSTER = {
    "示範甲": {"label": "示範甲", "cmd": "claude", "bot": {"primary": True}},
    "示範乙": {"label": "示範乙", "cmd": "codex", "bot": {}},
    "遠方": {"label": "遠方", "cmd": "", "bot": {"external": {"url": "https://example.invalid/hook"}}},
    "不是bot": {"label": "不是bot", "cmd": "claude"},
}
api_bots._cfg = lambda: {"agent_roster": ROSTER}


class App(api_tasks.TasksApiMixin):
    def __init__(self):
        self.sessions = {"s1": types.SimpleNamespace(_custom_label="示範甲")}
        self.awake = {"s1": "示範甲"}
        self.on = True
        self.sent, self.pushed = [], []
        self.reads = {}                                     # role -> the reading `_board_usage` answers (a list: one per call)

    def _bots_enabled(self):
        return self.on

    def _live_sids(self):
        return list(self.awake)

    def _bots_role_of(self, sid, cfg=None):
        return self.awake.get(sid, "")

    def _bots_primary_tab(self, cfg=None):
        return ("示範甲", next((s for s, r in self.awake.items() if r == "示範甲"), ""), "示範甲")

    def _resolve_name(self, name, prefix=True):
        return {"ok": name in ROSTER, "role": name if name in ROSTER else "", "sid": ""}

    def _tidy_send(self, sid, label, text, what="tidy"):
        self.sent.append((sid, label, text, what))
        return {"success": True}

    def _push_notify(self, args):
        self.pushed.append(args)
        return {"success": True}

    @staticmethod
    def _budget_spawn(fn):                                  # the threads run in line, so a test sees the result
        fn()

    def _board_usage(self, role):
        q = self.reads.get(role)
        if isinstance(q, list):
            return dict(q.pop(0) if len(q) > 1 else q[0], role=role)
        return dict(q, role=role) if q else {"ok": False, "error": "no_data", "role": role}


def reading(pct, acct="claude:a@example.com", reset=1_900_000_000, cli="Claude Code"):
    return {"ok": True, "pct": pct, "acct": acct, "reset_epoch": reset, "cli": cli, "ai": "claude", "account": acct.split(":")[1], "reset": "12/12 10:00"}


def create(app, **kw):
    return json.loads(app.task_user_create(json.dumps(kw, ensure_ascii=False)))


app = App()
desktop_notify.SENT.clear()

print("a card with only a title")
r = create(app, title="示範：把報價單補寄出去")
t = r["task"]
check("it is made: the person's, owned by the first primary bot to hand out, nothing else filled in",
      r["success"] and t["origin"] == "board" and t["requester"] == ss.USER and t["owner"] == "示範甲" and t["kind"] == "work"
      and t["status"] == "todo" and t["due_at"] is None and t["budget_pct"] is None and not t["done_when"] and not t["urgency"]
      and r["assign"] is True and r["awake"] is True and t["own"] is True, r)
check("…its first event says the person made it", ss.get(t["id"])["events"][0]["actor"] == ss.USER and ss.get(t["id"])["events"][0]["kind"] == "created")
check("…and its next step says to hand it out", "--owner" in ss.get(t["id"])["next_step"])

print("a card with all six")
r = create(app, title="示範：改版首頁", detail="第一行\n\n\n第二行 sk-abcdefghijklmnopqrstuvwxyz123456\n  縮排行", owner="示範乙", budget_pct="5",
           due="2026-12-24 18:00", urgency="urgent", done_when="要截圖")
t = r["task"]
full = ss.get(t["id"])
check("every field is kept: owner, budget, due, urgency, done-when", r["success"] and full["owner"] == "示範乙" and full["budget_pct"] == 5.0
      and full["done_when"] == "要截圖" and full["urgency"] == "urgent" and full["due_at"] == ss.parse_due("2026-12-24 18:00")
      and r["assign"] is False and r["awake"] is False, r)
check("the detail keeps its lines (blank runs collapsed) and is masked line by line",
      full["detail"].split("\n")[:3] == ["第一行", "", "第二行 <redacted>"] and "sk-abc" not in full["detail"] and full["detail"].endswith("縮排行"), full["detail"])
row = next(x for x in json.loads(app.tasks_overview())["open"] if x["id"] == t["id"])
check("a list row has no detail text, only `has_detail`; the card's own read has it",
      "detail" not in row and row["has_detail"] is True and "第二行" in json.loads(app.task_detail(t["id"]))["task"]["detail"], row)
check("an owner that is not awake gets nothing sent", all(x[1] != "示範乙" for x in app.sent))

print("old files")
OLD_DIR = Path(tempfile.mkdtemp(prefix="sf-board-card-"))   # removed at exit: nothing is left in the temp folder
atexit.register(shutil.rmtree, OLD_DIR, True)
old = OLD_DIR / "old.db"
real = ss.SCHEMA
ss.SCHEMA = 2
ss._ready.discard(str(old))
c = ss._open(old)
c.execute("INSERT INTO tasks(title, owner, requester, next_step, due_at, created_at, updated_at) VALUES('舊任務', '示範乙', '示範甲', '往下做', 2000000000, 1, 1)")
c.execute("INSERT INTO events(task_id, ts, actor, kind, text) VALUES(1, 1, '示範甲', 'created', '舊任務')")
c.close()
ss.SCHEMA = real
ss._ready.discard(str(old))
t0 = ss.get(1, path=old)
bak = old.with_name("old.db.bak-v2")
check("schema 3: the older file is copied first (still at 2), then brought up",
      real == 3 and bak.exists() and sqlite3.connect(bak).execute("PRAGMA user_version").fetchone()[0] == 2
      and sqlite3.connect(old).execute("PRAGMA user_version").fetchone()[0] == 3)
check("…its task is intact and every new column is NULL",
      t0["title"] == "舊任務" and t0["owner"] == "示範乙" and t0["next_step"] == "往下做" and len(t0["events"]) == 1
      and all(t0[k] is None for k in ("detail", "budget_pct", "done_when", "urgency", "bud_acct", "bud_owner", "bud_start", "bud_end", "bud_over_at")), t0)
check("…and it reads and works as before (no tag, no extra lines, a note still goes on)",
      bc.is_own(t0) is False and bc.card_lines(t0) == [] and bc.decorate(t0)["own"] is False and "budget_used" not in bc.decorate(t0)
      and "使用者開的" not in api_tasks.line(t0) and ss.note(1, "照舊", actor="示範乙", path=old)["events"][-1]["text"] == "照舊"
      and ss.update(1, status="doing", path=old)["status"] == "doing")
a = ss.add("舊式新增", owner="示範乙", path=old)
check("a task a bot adds leaves the new columns NULL", a["detail"] is None and a["budget_pct"] is None and a["origin"] == "")

print("what a bot reads")
app2 = App()
r = create(app2, title="示範：寫週報", detail="資料在共用資料夾\n要附圖表", owner="示範乙", budget_pct=3, due="2026-12-30 09:00", urgency="important", done_when="先給我看")
tid = r["task"]["id"]
res = app2._tasks_sfctl({"action": "show", "id": str(tid), "from_sid": ""})
msg = res["message"]
check("sfctl task show: the person's card is marked, with urgency, budget, done-when and the detail",
      "使用者開的" in msg and "預算 3%" in msg and "怎樣算做完：先給我看" in msg and "急不急：重要" in msg and "    資料在共用資料夾" in msg and "    要附圖表" in msg, msg)
brief = app2._tasks_brief("示範乙")
check("the owner's wake-up brief carries them", "預算 3%" in brief and "怎樣算做完：先給我看" in brief and "資料在共用資料夾" in brief, brief)
long = create(app2, title="示範：長細節", detail="字" * 900, owner="示範乙")["task"]["id"]
b = app2._tasks_brief("示範乙")
check("a long detail is cut in the brief, with where to read all of it", "…（全文：`sfctl task show %d`）" % long in b and "字" * 401 not in b)
check("a task of a bot's own shows as before", "使用者開的" not in api_tasks.line(ss.add("機器人自己的", owner="示範乙", requester="示範甲")))

print("what is refused")
bad = {
    "no title": dict(title="  "),
    "a title of 201": dict(title="字" * 201),
    "a detail of 8001": dict(title="x", detail="y" * 8001),
    "a budget of 101": dict(title="x", budget_pct=101),
    "a budget below 0": dict(title="x", budget_pct=-1),
    "a budget that is text": dict(title="x", budget_pct="很多"),
    "a budget that is a flag": dict(title="x", budget_pct=True),
    "a due time it cannot read": dict(title="x", due="下個月某天"),
    "an owner that is made up": dict(title="x", owner="不存在的人"),
    "an external bot": dict(title="x", owner="遠方"),
    "a roster entry that is no bot": dict(title="x", owner="不是bot"),
    "an urgency that is not one": dict(title="x", urgency="超急"),
    "a done-when over 200": dict(title="x", done_when="z" * 201),
    "a title that is not text": dict(title=5),
}
before = len(ss.listing(status="all", limit=500))
for name, kw in bad.items():
    r = create(app, **kw)
    check(f"refused: {name}", r["success"] is False and r["code"] and r["message"], r)
check("not valid JSON, and not an object", app.task_user_create("{") and json.loads(app.task_user_create("{"))["success"] is False
      and json.loads(app.task_user_create("[1]"))["success"] is False)
check("the limits themselves are fine (a 200-character title, 8000 of detail, budget 0 and 100)",
      all(create(app, **kw)["success"] for kw in (dict(title="字" * 200), dict(title="x", detail="y" * 8000), dict(title="x", budget_pct=0), dict(title="x", budget_pct=100))))
check("a refusal writes nothing", len(ss.listing(status="all", limit=500)) == before + 4)
app3 = App()
app3.on = False
check("with bots off: refused in words", create(app3, title="x")["code"] == "bots_off")
app3.on = True
ROSTER["示範甲"]["bot"].pop("primary")
check("「主要 bot 分派」 with no primary bot: refused; a named bot still works",
      create(app3, title="x")["code"] == "no_primary" and create(app3, title="x", owner="示範乙")["success"])
ROSTER["示範甲"]["bot"]["primary"] = True

print("handing it to an awake bot")
app4 = App()
r = create(app4, title="示範：整理素材", budget_pct=5, due="2026-12-24 18:00", done_when="要部署")
check("an awake primary bot (no owner chosen) is handed ONE line, by the tidy's delivery, in its own tab",
      len(app4.sent) == 1 and app4.sent[0][0] == "s1" and app4.sent[0][3] == "board card", app4.sent)
line = app4.sent[0][2]
n = r["task"]["id"]
check("…the line says it is the person's card, with the number, title, budget, due and done-when, and where to read the detail",
      "使用者自己開了卡" in line and f"#{n}" in line and "示範：整理素材" in line and "預算 5%" in line and "12/24 18:00" in line and "要部署" in line
      and f"sfctl task show {n}" in line and f"sfctl task update {n} --owner" in line and "\n" not in line, line)
app4.sent.clear()
app4.awake["s1"] = "示範甲"
r = create(app4, title="示範：給甲的", owner="示範甲")
check("a named awake owner: the line is the plain one (no 'hand it out')", "--owner" not in app4.sent[0][2] and "給你" in app4.sent[0][2], app4.sent)
app5 = App()
app5.awake = {}
r = create(app5, title="示範：它在休息")
check("a resting owner: nothing is sent; its next brief has the card", app5.sent == [] and r["awake"] is False
      and "示範：它在休息" in app5._tasks_brief("示範甲") and "使用者開的" in app5._tasks_brief("示範甲"))

print("the budget")
desktop_notify.SENT.clear()
app6 = App()
app6.reads = {"示範乙": [reading(41.0), reading(43.5)]}
app6.awake = {"s1": "示範甲", "s2": "示範乙"}
app6.sessions["s2"] = types.SimpleNamespace(_custom_label="示範乙")
r = create(app6, title="示範：用預算做事", owner="示範乙", budget_pct=5)
k = r["task"]["id"]
s = ss.get(k)
check("an awake owner: the weekly % is read at creation, with its account and window", s["bud_start"] == 41.0 and s["bud_owner"] == "示範乙"
      and s["bud_acct"] == "claude:a@example.com" and s["bud_start_reset"] == 1_900_000_000 and s["bud_end"] is None, s)
app6._tasks_sfctl({"action": "update", "id": str(k), "status": "doing", "from_sid": ""})
check("…and 'doing' afterwards does not read it again", ss.get(k)["bud_start"] == 41.0 and len([e for e in ss.get(k)["events"] if e["kind"] == "budget"]) == 1)
app6._tasks_sfctl({"action": "done", "id": str(k), "text": "好了", "from_sid": ""})
s = ss.get(k)
d = bc.decorate(s)
check("done: read again; the difference is kept as an approximation and not over", s["bud_end"] == 43.5 and d["budget_used"] == 2.5 and d["budget_over"] is False
      and s["bud_over_at"] is None and any("約用了 2.5%" in e["text"] and "概略" in e["text"] for e in s["events"]), [e["text"] for e in s["events"]])
check("…no notice, nothing stopped", app6.pushed == [] and desktop_notify.SENT == [])

app7 = App()
app7.awake = {"s1": "示範甲"}
app7.reads = {"示範乙": [reading(10.0), reading(10.0), reading(10.0)]}
k = create(app7, title="示範：先在休息", owner="示範乙", budget_pct=2)["task"]["id"]
check("a resting owner: no reading at creation", ss.get(k)["bud_start"] is None and ss.get(k)["bud_owner"] is None)
app7._tasks_sfctl({"action": "update", "id": str(k), "status": "doing", "from_sid": ""})
check("the owner's first 'doing' reads the start", ss.get(k)["bud_start"] == 10.0)
app7._budget_scan()
check("the check while it runs: under budget, nothing happens", ss.get(k)["bud_over_at"] is None and app7.pushed == [])
app7.reads["示範乙"] = [reading(13.0)]
app7._budget_scan()
s = ss.get(k)
check("past the budget: the card is marked red (over), with what was read", s["bud_over_at"] and bc.decorate(s)["budget_over"] is True
      and bc.decorate(s)["budget_used"] == 3.0 and any("超過 2% 的預算" in e["text"] for e in s["events"]))
check("…and the person gets ONE notice, through the phones' push and the desktop's notification",
      len(app7.pushed) == 1 and "超過預算 2%" in app7.pushed[0]["message"] and "沒有中斷任何事" in app7.pushed[0]["message"]
      and len(desktop_notify.SENT) == 1, (app7.pushed, desktop_notify.SENT))
app7._budget_scan()
app7.reads["示範乙"] = [reading(20.0)]
app7._budget_scan()
app7._tasks_sfctl({"action": "done", "id": str(k), "from_sid": ""})
check("it is not noticed again (the scan, a later read, finishing), and the card is still there to finish",
      len(app7.pushed) == 1 and len(desktop_notify.SENT) == 1 and ss.get(k)["status"] == "done" and bc.decorate(ss.get(k))["budget_used"] == 10.0)

app8 = App()
app8.reads = {"示範乙": [reading(50.0), reading(2.0, reset=1_900_700_000)]}
k = create(app8, title="示範：跨週", owner="示範乙", budget_pct=5)["task"]["id"]
app8.awake["s2"] = "示範乙"
app8._tasks_sfctl({"action": "update", "id": str(k), "status": "doing", "from_sid": ""})
app8._tasks_sfctl({"action": "done", "id": str(k), "from_sid": ""})
s = ss.get(k)
check("the weekly reset fell in between: the use is unknown, not guessed (no number, no over mark)",
      bc.decorate(s)["budget_used"] is None and s["bud_over_at"] is None and any("用量不明" in e["text"] for e in s["events"]))
app9 = App()
app9.reads = {"示範乙": [reading(30.0, acct="claude:a@example.com"), reading(90.0, acct="claude:b@example.com")]}
k = create(app9, title="示範：換帳號", owner="示範乙", budget_pct=5)["task"]["id"]
app9.awake["s2"] = "示範乙"
app9._tasks_sfctl({"action": "update", "id": str(k), "status": "doing", "from_sid": ""})
app9._tasks_sfctl({"action": "done", "id": str(k), "from_sid": ""})
check("another account at the end: not compared", bc.decorate(ss.get(k))["budget_used"] is None and ss.get(k)["bud_over_at"] is None)
app10 = App()
app10.reads = {}
k = create(app10, title="示範：讀不到", owner="示範乙", budget_pct=5)["task"]["id"]
app10._tasks_sfctl({"action": "update", "id": str(k), "status": "doing", "from_sid": ""})
app10._tasks_sfctl({"action": "update", "id": str(k), "status": "doing", "next": "再試", "from_sid": ""})
check("a quota that cannot be read: said once in the history, the card works, no number", [e["kind"] for e in ss.get(k)["events"]].count("budget") == 1
      and bc.decorate(ss.get(k))["budget_used"] is None)
app11 = App()
app11.reads = {"示範乙": [reading(5.0)], "示範甲": [reading(70.0, acct="claude:z@example.com")]}
k = create(app11, title="示範：分派後換人", budget_pct=5)["task"]["id"]
check("assigned to an awake primary bot: its account is read at creation", ss.get(k)["bud_owner"] == "示範甲" and ss.get(k)["bud_start"] == 70.0)
app11.awake["s2"] = "示範乙"
app11._tasks_sfctl({"action": "update", "id": str(k), "owner": "示範乙", "status": "doing", "from_sid": "s1"})
check("it hands the card to another bot and starts: the start is read again, for the new owner's account",
      ss.get(k)["bud_owner"] == "示範乙" and ss.get(k)["bud_start"] == 5.0 and ss.get(k)["bud_acct"] == "claude:a@example.com")
nb = ss.add("沒有預算", owner="示範乙", status="doing", origin="board", requester=ss.USER)
app11._budget_observe(nb)
check("a card with no budget is never read", nb["bud_start"] is None and ss.get(nb["id"])["bud_start"] is None)

print("the form's two reads")
app12 = App()
f = json.loads(app12.task_card_form())
check("the form lists the local bots only (an external bot, a roster entry that is no bot: not there), the first primary and who is awake",
      f["success"] and [b["role"] for b in f["bots"]] == ["示範甲", "示範乙"] and f["primary"] == "示範甲"
      and {b["role"]: b["awake"] for b in f["bots"]} == {"示範甲": True, "示範乙": False}, f)
app12.reads = {"示範甲": reading(38.0)}
u = json.loads(app12.task_card_usage(""))
check("the usage line of 「主要 bot 分派」 is the first primary bot's account", u["success"] and u["role"] == "示範甲" and u["pct"] == 38.0 and u["cli"] == "Claude Code"
      and u["reset_epoch"] == 1_900_000_000, u)
u = json.loads(app12.task_card_usage("示範乙"))
check("a bot whose quota cannot be read says so, in a field the page turns into 「讀不到額度」", u["success"] is False and u["error"], u)
check("a bot that is not local: no usage", json.loads(app12.task_card_usage("遠方"))["error"] == "no_bot")
calls = []
tk = App()
tk._budget_spawn = lambda fn: calls.append(fn)
tk._budget_tick(1000.0)
tk._budget_tick(1100.0)
tk._budget_busy = False
tk._budget_tick(1400.0)
check("…once, then not again inside 5 minutes, then again after", len(calls) == 2)

print("the real usage reader (the usage pill's readings, no new probe)")
import usage_probe  # noqa: E402


class Real(api_tasks.TasksApiMixin):
    def __init__(self):
        self.sessions = {"s1": types.SimpleNamespace(cmd="claude")}
        self.awake = {"s1": "示範甲"}
        self.session_reads = []

    def _live_sids(self):
        return list(self.awake)

    def _bots_role_of(self, sid, cfg=None):
        return self.awake.get(sid, "")

    def _probe_session_data(self, s):
        self.session_reads.append(s.cmd)
        return {"ai": "claude", "account": "tab@example.com", "week": {"pct": 30, "reset": "12/12 10:00", "reset_epoch": 1_900_000_000}, "five_hr": {"pct": 5, "reset": "x"}}


real_probe = usage_probe.probe_data
seen = []
usage_probe.probe_data = lambda cmd, env=None: (seen.append(cmd), {"ai": "codex", "account": "cx@example.com", "week": {"pct": 12.0, "reset": "12/09 08:00", "reset_epoch": 1_899_000_000}})[1]
rd = Real()
u = rd._board_usage("示範甲")
check("an awake bot: its tab's own reading (the pill's path for that tab); the account key joins the CLI and the account",
      u["ok"] and u["pct"] == 30 and u["cli"] == "Claude Code" and u["acct"] == "claude:tab@example.com" and u["reset_epoch"] == 1_900_000_000 and rd.session_reads == ["claude"] and seen == [], u)
rd.awake = {}
u = rd._board_usage("示範乙")
check("a resting bot: the reading for its CLI as the pill shows it with no tab; the week only, not the 5 hours",
      u["ok"] and u["pct"] == 12.0 and u["cli"] == "Codex" and u["acct"] == "codex:cx@example.com" and seen == ["codex"], (u, seen))
usage_probe.probe_data = lambda cmd, env=None: {"ai": "codex", "error": "auth_required"}
u = rd._board_usage("示範乙")
check("a reading that failed says why and never guesses", u["ok"] is False and u["error"] == "auth_required" and u["pct"] is None, u)
usage_probe.probe_data = lambda cmd, env=None: {"ai": "codex", "account": "x", "five_hr": {"pct": 3, "reset": ""}}
check("a provider with no weekly window: unreadable", rd._board_usage("示範乙")["error"] == "no_week")
def boom(cmd, env=None):
    raise RuntimeError("x")
usage_probe.probe_data = boom
check("a probe that raises is swallowed", rd._board_usage("示範乙")["ok"] is False)
check("a roster entry that is no AI CLI (a plain command): unreadable", (lambda: (ROSTER["示範乙"].update(cmd="zsh"), rd._board_usage("示範乙"))[1])()["error"] == "not_ai")
ROSTER["示範乙"]["cmd"] = "codex"
usage_probe.probe_data = real_probe

print("not reachable from anywhere but the app's own window")
NAMES = ("task_user_create", "task_card_form", "task_card_usage")
srcs = {n: (HERE / n).read_text(encoding="utf-8") for n in ("api_remote.py", "api_server.py", "frame_link.py", "api_link.py", "link_office.py", "link_bots.py",
                                                            "shellbot_mcp.py", "sfctl.py", "bridge_telegram.py", "a2a_host.py", "api_push.py")}
srcs["web/office_app_host.js"] = (HERE / "web" / "office_app_host.js").read_text(encoding="utf-8")
check("sfctl, the command-file RPC, the HTTP API, Frame Link, the phone's table and the MCP bridge never name them",
      not [(f, n) for f, t in srcs.items() for n in NAMES if n in t] and not any(w in srcs["link_office.py"] for w in ("board_new.js", "board_card")),
      [(f, n) for f, t in srcs.items() for n in NAMES if n in t])
check("link_office's table does not hold them, and a phone's call is refused as no such call",
      not any(n in link_office.METHODS or n in link_office.WRITE_METHODS for n in NAMES)
      and all(link_office.serve(app, True, {"method": n, "args": ["{}"]}).get("code") == "no_method" for n in NAMES))
check("no asset of the office page the phone fetches is the form's", not any("board_new" in k for k in link_office.ASSETS), list(link_office.ASSETS))
import api_remote  # noqa: E402


class Fake(api_remote.RemoteApiMixin, App):
    pass


fk = Fake()
outs = [fk._execute_sfctl_cmd(n, {"title": "x"}) for n in NAMES]
check("`_execute_sfctl` does not know them", all(o.get("success") is False and "Unknown command" in o.get("message", "") for o in outs), outs)
before = len(ss.listing(status="all", limit=500))
outs = [fk._tasks_sfctl({"action": n, "title": "x", "from_sid": ""}) for n in NAMES + ("add-card", "create")]
check("…nor does `sfctl task`: no action of it makes a card of the person's", all(o["success"] is False for o in outs) and len(ss.listing(status="all", limit=500)) == before, outs)
check("a bot's `sfctl task add` never makes a card the person opened", all(not bc.is_own(ss.get(x["id"])) for x in ss.listing(status="all", limit=500) if x["requester"] != ss.USER)
      and fk._tasks_sfctl({"action": "add", "title": "機器人加的", "from_sid": "s1", "origin": "board"})["details"]["task"]["origin"] == "sfctl")

print("one more thing: the person's own done on their card")
app13 = App()
k = create(app13, title="示範：自己的卡")["task"]["id"]
check("`task_user_act` still works on a task as before (a note)", json.loads(app13.task_user_act(k, "note", "加一句"))["success"])

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
