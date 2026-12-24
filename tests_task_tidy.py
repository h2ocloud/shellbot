#!/usr/bin/env python3
"""Task tidy (api_tasks.py): the board's 「整理」 and `sfctl task tidy`.

Asked for: many tasks sit idle for days; one click hands them to the primary bot, which checks each and
closes the ones already resolved.
  - eligible = open tasks nothing happened to for 3 days (state_store.stuck with one limit for all
    three open statuses); closed ones and younger ones are not; --days changes the limit (fractions allowed:
    1/24 = an hour, 0.5 = 12 hours), negative / NaN / over 365 is refused; the text says hours under a day
  - the message names every eligible task, how many days each did not move, and carries the rules
    (done / drop / note / update --next, a decision that waits for the user is not closed without the
    user's own words, a resting bot is not woken for it); at most 40 tasks, longest idle first, and it
    says how many more there are
  - asking writes nothing on the tasks (a note would reset the idle time and hide them)
  - no primary bot: refused with "no_primary"; nothing eligible: "nothing"
  - a primary bot with a tab: one message through the normal send (tab_delivery.deliver: not `now`, not
    the person's); a busy tab queues it; a failed send is refused and not remembered
  - a resting primary bot: woken the way A2A wakes one (delegate_task, from a thread so the call
    does not wait for a CLI to start); a dead tab bound to it is closed first; a wake that fails
    forgets the request so the button comes back
  - a second request within 30 minutes: "recent", unless forced; a dry run sends nothing and
    records nothing
  - tasks_overview carries {at, to, count} (null before any request); the peer's lists do not
  - sfctl: `task tidy --days --dry-run --force` reach the app; the page method task_tidy answers JSON
Demo data only. Run: .venv/bin/python tests_task_tidy.py
"""
import io
import json
import sys
import tempfile
import time
import types
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.modules.setdefault("webview", MagicMock())
import state_store as ss  # noqa: E402
import tab_delivery  # noqa: E402
import api_tasks  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


api_tasks._ = lambda en, zh: zh
TMP = tempfile.mkdtemp(prefix="sf-tidy-")
ss.db_path = lambda: Path(TMP) / "state.db"
DAY = 86400
NOW = time.time()


class App(api_tasks.TasksApiMixin):
    def __init__(self, primary=("chief", "s1", "示範秘書長")):
        self.primary = primary
        self.sessions = {"s1": types.SimpleNamespace(_custom_label="示範秘書長")} if primary[1] else {}
        self.sent, self.delegated, self.closed, self.dead = [], [], [], set()
        self.deliver_result = {"success": True, "queued": False}
        self.delegate_result = {"success": True}
        self.spawned = []
        self.bound = {}

    def _bots_primary_tab(self, cfg=None):
        return self.primary

    def _bots_role_of(self, sid, cfg=None):
        return self.bound.get(sid, "")

    def _bots_tab_gone(self, sid):
        return sid in self.dead

    def close_session(self, sid, reason=""):
        self.closed.append((sid, reason))
        self.sessions.pop(sid, None)

    def delegate_task(self, role, task, from_sid=""):
        self.delegated.append((role, task))
        return self.delegate_result

    def _tidy_send(self, sid, label, text):
        self.sent.append((sid, label, text))
        return self.deliver_result

    def _tidy_spawn(self, fn):              # the wake runs in a thread in the app; here, at once
        self.spawned.append(fn)
        fn()


def mk(title, ago_d, status="doing", owner="示範工程師", **kw):
    return ss.add(title, actor="示範秘書長", owner=owner, requester="示範秘書長", status=status, now=NOW - ago_d * DAY, **kw)["id"]


T_OLD = mk("示範：登入頁改版", 10)
T_EDGE = mk("示範：剛好三天多", 3.01, "waiting", waiting_on="示範研究員", next_step="等資料")
T_TODO = mk("示範：待辦很久", 5, "todo")
T_DEC = mk("示範：選方案 A 或 B", 4, "waiting", owner=ss.USER, kind="decision")
T_NEW = mk("示範：昨天的事", 1)
T_DONE = mk("示範：已經做完", 20)
ss.update(T_DONE, actor="示範工程師", status="done", now=NOW - 19 * DAY)
EVENTS_BEFORE = {t: len(ss.get(t)["events"]) for t in (T_OLD, T_EDGE, T_TODO, T_DEC, T_NEW)}


def tidy(app, days=None, dry=False, force=False):
    return app._task_tidy(days, dry, force, now=NOW)


print("who is eligible")
app = App()
r = tidy(app, dry=True)
check("open tasks quiet for 3+ days: the long-idle, the just-over, the todo, the decision (not 1 day, not closed)",
      r["success"] and r["count"] == 4 and set(r["ids"]) == {T_OLD, T_EDGE, T_TODO, T_DEC}, r.get("ids"))
check("…longest idle first", r["ids"] == [T_OLD, T_TODO, T_DEC, T_EDGE], r["ids"])
check("--days 7: only the ones quiet for a week", set(tidy(app, 7, dry=True)["ids"]) == {T_OLD}, tidy(app, 7, dry=True)["ids"])
check("--days 30: nothing, said with a code", (lambda x: not x["success"] and x["code"] == "nothing" and "30" in x["message"])(tidy(app, 30, dry=True)))
for bad in (-1, -2, 400, "abc"):
    try:
        tidy(app, bad)
        check(f"--days {bad} is refused", False)
    except ValueError:
        check(f"--days {bad} is refused", True)

r0 = tidy(app, 0, dry=True)
check("--days 0: every open task (the board offers it when none is 3 days quiet), the closed one not",
      r0["success"] and set(r0["ids"]) == {T_OLD, T_EDGE, T_TODO, T_DEC, T_NEW}, r0.get("ids"))
check("…its message says these are all the open tasks (not 'quiet for N days')",
      "以下是開著的 5 件任務" in r0["text"] and "1 天沒動" in r0["text"] and "天以上沒有動靜" not in r0["text"], r0["text"][:300])
r_h = app._tidy_text([dict(ss.get(T_NEW, events=False), idle_s=5 * 3600)], 0)
check("…a task quiet for under a day says hours", "5 小時沒動" in r_h and "0 天沒動" not in r_h, r_h[:200])

print("the message")
text = r["text"]
check("it says how many and since when, and lists every eligible task with #id and title",
      "以下 4 件任務 3 天以上沒有動靜" in text and all(f"#{t}" in text for t in (T_OLD, T_EDGE, T_TODO, T_DEC))
      and "示範：登入頁改版" in text and "示範：剛好三天多" in text, text)
check("…and not the young or the closed ones", f"#{T_NEW} " not in text and f"#{T_DONE} " not in text, text)
check("each line says how many days it did not move (days, not the hours line() would say)",
      "10 天沒動" in text and "5 天沒動" in text and "3 天沒動" in text and "小時沒動靜" not in text, text)
check("…and keeps what line() shows: owner, who it waits on, the next step",
      "負責 示範研究員" not in text and "等 示範研究員" in text and "下一步：等資料" in text, text)
for part in ("sfctl task show N", "sfctl bots", "git log", "sfctl a2a-send <負責人> --for-task N", "不要為這件事叫醒",
             "sfctl task done N", "sfctl task drop N", "sfctl task note N", "sfctl task update N --next",
             "等使用者決定", "使用者已經回答的原話", "不要關", "全部看完回報一則"):
    check(f"the rules: {part}", part in text, text[-900:])
check("a decision is listed as a decision", "決定： 示範：選方案 A 或 B" in text, text)

print("a long list is cut at 40, longest idle first, and says how many more")
ids = [mk(f"示範：積壓 {i}", 6 + i / 100) for i in range(45)]
r2 = tidy(App(), dry=True)
check("45 + 4 = 49 eligible: the count is the whole, 40 are listed", r2["count"] == 49 and len(r2["ids"]) == 40, (r2["count"], len(r2["ids"])))
check("…the message says 9 more are not listed", "另外還有 9 件沒有列進來" in r2["text"] and r2["text"].count("天沒動") == 40, r2["text"].count("天沒動"))
check("…the oldest (10 days) is first", r2["ids"][0] == T_OLD)
for i in ids:
    ss.update(i, actor="x", status="dropped", now=NOW)

print("nothing is written on the tasks by asking")
app = App()
r = tidy(app)
check("sent: one message, to the primary bot's tab, from its label", r["success"] and r["code"] == "sent" and len(app.sent) == 1
      and app.sent[0][0] == "s1" and app.sent[0][1] == "示範秘書長", (r, app.sent))
check("…the answer says who and how many", r["to"] == "示範秘書長" and r["count"] == 4 and "已請 示範秘書長 整理 4 件" in r["message"], r)
after = {t: len(ss.get(t)["events"]) for t in EVENTS_BEFORE}
check("no event was written on any task (their idle time is untouched)", after == EVENTS_BEFORE, after)
check("…so they are still eligible", len(tidy(App(), dry=True)["ids"]) == 4)

print("the guard")
r = tidy(app)
check("a second request right after is refused: recent, nothing more sent", not r["success"] and r["code"] == "recent"
      and len(app.sent) == 1 and "--force" in r["message"], r)
r = tidy(app, force=True)
check("--force asks again", r["success"] and len(app.sent) == 2)
r = app._task_tidy(None, False, False, now=NOW + 31 * 60)
check("31 minutes later it goes again without --force", r["success"] and len(app.sent) == 3, r)
app2 = App()
tidy(app2, dry=True)
tidy(app2, dry=True)
check("a dry run sends nothing and records nothing", app2.sent == [] and app2.delegated == [] and getattr(app2, "_tidy_last", None) is None)
r = tidy(app2, dry=True)
check("…it says who would be asked and shows the message", r["code"] == "dry_run" and r["to"] == "示範秘書長"
      and "排進它的分頁" in r["message"] and r["text"] in r["message"])
app3 = App()
app3.deliver_result = {"success": False, "message": "tab gone"}
r = tidy(app3)
check("a send that fails is refused in words and not remembered (the button stays usable)",
      not r["success"] and r["code"] == "send_failed" and "tab gone" in r["message"] and getattr(app3, "_tidy_last", None) is None, r)
check("…and the second try is not 'recent'", tidy(app3)["code"] == "send_failed")
app4 = App()
app4.deliver_result = {"success": True, "queued": True}
r = tidy(app4)
check("a busy tab: queued, and the answer says it goes in when the turn ends", r["success"] and r["code"] == "queued" and "忙" in r["message"], r)

print("no primary, a resting primary")
r = tidy(App(primary=("", "", "")))
check("no primary bot: refused with no_primary, in words", not r["success"] and r["code"] == "no_primary" and "主要 bot" in r["message"], r)
app = App(primary=("chief", "", "示範秘書長"))
r = tidy(app)
check("a resting primary: woken (delegate_task) with the request, success code waking",
      r["success"] and r["code"] == "waking" and len(app.delegated) == 1 and app.delegated[0][0] == "chief"
      and app.delegated[0][1].startswith("（看板整理）") and app.sent == [], (r, app.delegated))
check("…the message to the page says it was resting", "在休息" in r["message"] and "已請 示範秘書長 整理 4 件" in r["message"], r)
check("…and it is remembered, so a second click is 'recent'", tidy(app)["code"] == "recent")
r = tidy(app, dry=True)
check("a dry run on a resting bot says it would be woken", r["asleep"] is True and "會先叫醒" in r["message"], r["message"][:80])
app = App(primary=("chief", "", "示範秘書長"))
app.delegate_result = {"success": False, "message": "never ready"}
tidy(app)
check("a wake that fails forgets the request (the board offers the button again)", app._tidy_last is None, app._tidy_last)
check("…and the next click tries again", tidy(app)["code"] == "waking" and len(app.delegated) == 2)
app = App(primary=("chief", "", "示範秘書長"))
app.sessions["s7"] = types.SimpleNamespace(_custom_label="示範秘書長")
app.bound["s7"] = "chief"
app.dead.add("s7")
tidy(app)
check("a dead tab still bound to the bot is closed before waking it", app.closed == [("s7", "bot-dead")], app.closed)
check("the wake does not run on the caller's thread in the app (a thread is spawned for it)",
      "threading.Thread(target=fn" in Path(HERE / "api_tasks.py").read_text(encoding="utf-8"))

print("the normal send: not now, not the person's")
got = {}
orig = tab_delivery.deliver
tab_delivery.deliver = lambda api, sid, text, **kw: got.update(sid=sid, text=text, kw=kw) or {"success": True, "queued": True}
try:
    api_tasks.TasksApiMixin._tidy_send(App(), "s1", "示範秘書長", "hello")
finally:
    tab_delivery.deliver = orig
check("tab_delivery.deliver(sid, text, label, what=tidy): no `now`, no `person`, no `queue=False`",
      got["sid"] == "s1" and got["text"] == "hello" and not got["kw"].get("now") and not got["kw"].get("person")
      and got["kw"].get("queue", True) and got["kw"].get("what") == "tidy" and got["kw"].get("label") == "示範秘書長", got)

print("the overview and the page method")
app = App()
ov = json.loads(app.tasks_overview())
check("tasks_overview: tidy is null before any request", ov["success"] and ov["tidy"] is None, ov.get("tidy"))
n_open = len(ss.listing(limit=10000))
check("tasks_overview carries the real totals (decisions waiting for the person, every open task) and the most a list holds",
      ov["totals"] == {"decisions": 1, "open": n_open, "max": api_tasks.BOARD_MAX} and len(ov["decisions"]) == 1 and len(ov["open"]) == n_open, ov.get("totals"))
for i in range(55):
    ss.add(f"示範：等你決定 {i}", actor="示範秘書長", owner=ss.USER, requester="示範秘書長", status="waiting", kind="decision", now=NOW - 2 * 3600)
ov2 = json.loads(app.tasks_overview())
check("…more than 50 questions waiting: all of them come (the list used to stop at 50 and the board said 50)",
      len(ov2["decisions"]) == 56 and ov2["totals"]["decisions"] == 56, (len(ov2["decisions"]), ov2["totals"]))
ss_ids = [t["id"] for t in ov2["decisions"] if t["title"].startswith("示範：等你決定 ")]
for i in ss_ids:
    ss.update(i, actor="示範秘書長", status="dropped")
check("the tidy's how-to: no note on a question only to say it still waits; suggest 「不用管」 once instead",
      all(w in App()._tidy_text([dict(ss.get(T_DEC, events=False), idle_s=4 * DAY)], 3) for w in ("不要只為了說「還在等」就留言", "整理：建議不用管")))
r = json.loads(app.task_tidy())
check("task_tidy() answers JSON {success, code, message, count, to}", r["success"] and r["code"] == "sent" and r["count"] == 4
      and r["to"] == "示範秘書長" and set(r) == {"success", "code", "message", "count", "to"}, r)
ov = json.loads(app.tasks_overview())
check("tasks_overview then carries tidy {at, to, count}", set(ov["tidy"]) == {"at", "to", "count"} and ov["tidy"]["to"] == "示範秘書長"
      and ov["tidy"]["count"] == 4 and abs(ov["tidy"]["at"] - time.time()) < 60, ov["tidy"])
check("…and the peer's lists do not (their rev hash must not move with it)", "tidy" not in app._tasks_for_peer({}) and "tidy" not in app._tasks_lists())
r = json.loads(app.task_tidy())
check("a second click through the page method: recent", not r["success"] and r["code"] == "recent", r)
r = json.loads(App(primary=("", "", "")).task_tidy())
check("…no primary through the page method: no_primary", r["code"] == "no_primary" and r["success"] is False)
r = json.loads(App().task_tidy(-1))
check("…a bad number of days: invalid", r["code"] == "invalid" and r["success"] is False, r)

print("sfctl")
app = App()
res = app._tasks_sfctl({"action": "tidy", "from_sid": "", "dry_run": True})
check("sfctl task tidy --dry-run: nothing sent, the message in the answer", res["success"] and app.sent == [] and "（看板整理）" in res["message"]
      and res["details"]["code"] == "dry_run", res)
res = app._tasks_sfctl({"action": "tidy", "from_sid": "", "days": 7})
check("--days 7 reaches the app: one task", res["success"] and res["details"]["count"] == 1 and len(app.sent) == 1, res)
res = app._tasks_sfctl({"action": "tidy", "from_sid": ""})
check("again: refused with the code", not res["success"] and res["details"]["code"] == "recent", res)
res = app._tasks_sfctl({"action": "tidy", "from_sid": "", "force": True})
check("--force goes", res["success"] and len(app.sent) == 2, res)
res = app._tasks_sfctl({"action": "tidy", "from_sid": "", "days": -1, "dry_run": True})
check("--days -1 is refused as a bad argument", not res["success"] and res["details"]["code"] == "invalid", res)
res = app._tasks_sfctl({"action": "tidy", "from_sid": "", "days": 0, "dry_run": True})
check("--days 0 reaches the app: every open task", res["success"] and res["details"]["count"] == 5, res.get("details"))

print("a range in hours or fractions of a day")
app = App()
H2, H13 = mk("示範：兩小時前", 2 / 24), mk("示範：十三小時前", 13 / 24)
FIVE = {T_OLD, T_EDGE, T_TODO, T_DEC, T_NEW}
ids_of = lambda d: set(tidy(app, d, dry=True)["ids"])
check("1/24 (an hour): all seven open tasks", ids_of(1 / 24) == FIVE | {H2, H13}, ids_of(1 / 24))
check("0.5 (12 hours): not the one from 2 h ago", ids_of(0.5) == FIVE | {H13}, ids_of(0.5))
check("1 day: not the ones from hours ago", ids_of(1) == FIVE, ids_of(1))
check("2 days: the day-old one drops out", ids_of(2) == FIVE - {T_NEW}, ids_of(2))
check("3 days (a number, a float, the string the command line sends): the same four", ids_of(3) == ids_of(3.0) == ids_of("3") == FIVE - {T_NEW}, ids_of("3"))
check("0: every open task, the hours-old ones too; the closed one never", ids_of(0) == FIVE | {H2, H13}, ids_of(0))
check("'0.5' as a string works like 0.5", ids_of("0.5") == ids_of(0.5))
check("365 and a tiny range are accepted", tidy(app, 365, dry=True)["code"] == "nothing" and tidy(app, 0.0001, dry=True)["success"])
first = lambda d: tidy(app, d, dry=True)["text"].splitlines()[0]
check("the message says hours under a day: 「1 小時以上」「12 小時以上」", "1 小時以上沒有動靜" in first(1 / 24) and "12 小時以上沒有動靜" in first(0.5), (first(1 / 24), first(0.5)))
check("…days from one day up, a whole number without '.0', a fraction kept",
      "1 天以上沒有動靜" in first(1) and "3 天以上沒有動靜" in first(3.0) and "1.5 天以上沒有動靜" in first(1.5), (first(1), first(3.0), first(1.5)))
check("…under an hour: minutes", "30 分鐘以上沒有動靜" in first(30 / 1440), first(30 / 1440))
check("…a task from 2 hours ago is listed with its hours", "2 小時沒動" in tidy(app, 1 / 24, dry=True)["text"])
check("nothing in range: refused in the range's words (days)", (lambda r: r["code"] == "nothing" and "沒有 30 天以上沒動的任務" in r["message"])(tidy(app, 30, dry=True)))
api_tasks._ = lambda en, zh: en
tt = lambda d: api_tasks.TasksApiMixin._tidy_text(app, [dict(ss.get(T_NEW, events=False), idle_s=7200)], d).splitlines()[0]
check("English: 1+ hours, 12+ hours, 3+ days, 1.5+ days, all", all(x in y for x, y in (
    ("no activity for 1+ hours.", tt(1 / 24)), ("no activity for 12+ hours.", tt(0.5)), ("no activity for 3+ days.", tt(3)),
    ("no activity for 1.5+ days.", tt(1.5)), ("These are all 1 open tasks", tt(0)))), [tt(1 / 24), tt(0.5), tt(3), tt(1.5), tt(0)])
api_tasks._ = lambda en, zh: zh
for bad in (float("nan"), "nan", float("inf"), "inf", -0.5, 365.5, "1/2", [1], True):
    try:
        tidy(app, bad)
        check(f"days {bad!r} is refused", False)
    except (ValueError, TypeError):
        check(f"days {bad!r} is refused", True)
r = json.loads(App().task_tidy(float("nan")))
check("…through the page method, NaN: invalid, no crash", r["code"] == "invalid" and r["success"] is False, r)
r = json.loads(App().task_tidy(0.5))
check("…0.5 through the page method: sent to the bot, seven tasks minus the 2-hour one", r["success"] and r["count"] == 6, r)
res = App()._tasks_sfctl({"action": "tidy", "from_sid": "", "days": 0.5, "dry_run": True})
check("sfctl days 0.5 reaches the app", res["success"] and res["details"]["count"] == 6 and "12 小時以上" in res["message"], res)

# the empty-range refusal with an hours range, in both languages: close everything first
ss.update(H2, actor="示範工程師", status="done"), ss.update(H13, actor="示範工程師", status="done")
for t in FIVE:
    ss.update(t, actor="示範工程師", status="done")
api_tasks._ = lambda en, zh: en
check("English: nothing for an hours range", "No task has been quiet for 12+ hours." in tidy(app, 0.5, dry=True)["message"], tidy(app, 0.5, dry=True))
api_tasks._ = lambda en, zh: zh
check("…and in 中文", "沒有 12 小時以上沒動的任務" in tidy(app, 0.5, dry=True)["message"])

import sfctl  # noqa: E402
sent = {}
sfctl._rpc = lambda cmd, args=None, timeout=15.0: sent.update(cmd=cmd, args=args) or {"success": True, "message": "ok"}
sys.argv = ["sfctl", "task", "tidy", "--days", "0.5"]
with redirect_stdout(io.StringIO()):
    rc = sfctl.main()
check("sfctl task tidy --days 0.5: the parser sends a float", rc == 0 and sent["args"]["days"] == 0.5, sent)
sys.argv = ["sfctl", "task", "tidy", "--days", "0"]
with redirect_stdout(io.StringIO()):
    sfctl.main()
check("…--days 0 stays 0 (all)", sent["args"]["days"] == 0, sent)
sys.argv = ["sfctl", "task", "tidy", "--days", "5", "--dry-run", "--force"]
with redirect_stdout(io.StringIO()):
    rc = sfctl.main()
check("sfctl task tidy --days 5 --dry-run --force: the parser sends them", rc == 0 and sent["cmd"] == "task"
      and sent["args"]["action"] == "tidy" and sent["args"]["days"] == 5 and sent["args"]["dry_run"] is True and sent["args"]["force"] is True, sent)
sys.argv = ["sfctl", "task", "tidy"]
with redirect_stdout(io.StringIO()):
    sfctl.main()
check("…and without them: days unset, no dry run, no force", sent["args"]["days"] is None and not sent["args"]["dry_run"] and not sent["args"]["force"], sent["args"])
check("the phone's office may not call it (a write)", "task_tidy" in __import__("link_office").WRITE_METHODS)

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
