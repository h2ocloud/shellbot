#!/usr/bin/env python3
"""The board's table view, backend half (api_tasks.py: task_table_data, task_answer_all, task_related_request; board_table.py).

Asked for: with many questions waiting, answer them one by one in a table and send them together; the questions
that depend on each other are shown, and the primary bot can be asked to find them.
  - task_table_data: the full text and next step, when it was asked, parent / children / depends_on, the latest plain
    notes (not the 「相關 #」 ones), and each 「相關 #N：原因」 / "Related #N: reason" note as a related link (newest
    wins, self and bad numbers dropped); a list that is not ids is refused
  - task_answer_all: each answer does what a single 回覆 does (the decision is done, the answer is a result note,
    `tell` names the asker); an empty answer is not sent and the question stays open; a task that cannot take it
    fails alone with its reason; a duplicate id is refused; ONE summary message goes to the first primary bot, listing
    only what went through (id, short question, answer), and none when nothing did
  - the summary's delivery: a tab it has gets one message through the tidy's send; a busy tab queues it; a resting
    primary is woken (delegate_task); no primary bot says so in the result and the answers still count; a failed send
    is reported and does not undo the answers
  - task_related_request: ONE message to the primary bot with every open question in full and the sfctl task note rule;
    fewer than two questions is refused (nothing); a second request inside 30 minutes is refused (recent) unless forced;
    no primary is refused; a failed send is not remembered; a resting primary is woken and a failed wake forgets it
Demo data only. Run: .venv/bin/python tests_board_table.py
"""
import json
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.modules.setdefault("webview", MagicMock())
import board_table  # noqa: E402
import state_store as ss  # noqa: E402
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
board_table._ = lambda en, zh: zh
TMP = tempfile.mkdtemp(prefix="sf-table-")
ss.db_path = lambda: Path(TMP) / "state.db"
NOW = time.time()


class App(api_tasks.TasksApiMixin):
    def __init__(self, primary=("chief", "s1", "示範秘書長")):
        self.primary = primary
        self.sessions = {"s1": types.SimpleNamespace(_custom_label="示範秘書長")} if primary[1] else {}
        self.sent, self.delegated = [], []
        self.deliver_result = {"success": True, "queued": False}
        self.delegate_result = {"success": True}

    def _bots_primary_tab(self, cfg=None):
        return self.primary

    def _bots_role_of(self, sid, cfg=None):
        return ""

    def _bots_tab_gone(self, sid):
        return False

    def close_session(self, sid, reason=""):
        pass

    def delegate_task(self, role, task, from_sid=""):
        self.delegated.append((role, task))
        return self.delegate_result

    def _tidy_send(self, sid, label, text, what="tidy"):
        self.sent.append((sid, label, text, what))
        return self.deliver_result

    def _tidy_spawn(self, fn):
        fn()


def decision(title, ago_min, requester="示範工程師", next_step="", **kw):
    return ss.add(title, actor=requester, owner=ss.USER, requester=requester, kind="decision", status="waiting",
                  waiting_on=ss.USER, next_step=next_step, now=NOW - ago_min * 60, **kw)["id"]


LONG = "示範：下週要上線的版本，要不要把資料庫升級一起帶上？" + "這是一段很長的說明，" * 40
D1 = decision("示範：上線時間選週四還是週五", 300, next_step=LONG)
D2 = decision("示範：資料庫升級要不要一起帶上", 200, "示範研究員")
D3 = decision("示範：公告要用哪一版文案", 100, "示範工程師")
W1 = ss.add("示範：整理上線清單", actor="示範秘書長", owner="示範工程師", requester="示範秘書長", status="doing", now=NOW - 900)["id"]
ss.update(D1, actor="x", parent_id=W1, now=NOW - 299 * 60)
ss.update(D3, actor="x", parent_id=D1, now=NOW - 99 * 60)
con_dep = ss.add("示範：先把備份做完", actor="x", owner="示範工程師", requester="示範秘書長", now=NOW - 5000)["id"]
d4 = ss.add("示範：備份完才能升級", actor="x", owner=ss.USER, requester="示範工程師", kind="decision", status="waiting",
            waiting_on=ss.USER, depends_on=[con_dep], now=NOW - 60 * 60)["id"]
ss.note(D1, "相關 #%d：同一個上線窗口" % D2, actor="示範秘書長", now=NOW - 50 * 60)
ss.note(D1, "Related #%d: the same release window" % D2, actor="示範秘書長", now=NOW - 40 * 60)     # newer for the same target wins
ss.note(D1, "相關 #%d：不存在的" % 9999, actor="示範秘書長", now=NOW - 30 * 60)
ss.note(D1, "相關 #%d：自己" % D1, actor="示範秘書長", now=NOW - 29 * 60)
ss.note(D1, "我先看了第一版，數字沒問題", actor="示範工程師", now=NOW - 20 * 60)
ss.note(D1, "還要確認客戶的窗口", actor="示範工程師", now=NOW - 10 * 60)
ss.note(D1, "一", actor="示範工程師", now=NOW - 9 * 60)
ss.note(D1, "二", actor="示範工程師", now=NOW - 8 * 60)

print("the table's read")
app = App()
r = json.loads(app.task_table_data(json.dumps([D1, D2, D3, d4, 99999])))
t1 = r["tasks"][str(D1)]
check("answers {success, tasks} for the ids that are tasks (an unknown id is left out)", r["success"] and set(r["tasks"]) == {str(i) for i in (D1, D2, D3, d4)}, list(r.get("tasks", {})))
check("the full next step comes back (not clipped to 200)", t1["next_step"] == " ".join(LONG.split()) and len(t1["next_step"]) > 400, len(t1["next_step"]))
QLONG = "示範：要不要換部署方式？A 照現在的做法，不用登入就能按（建議）。" + "這是一段很長的背景說明，" * 30 + "B 改成每個人自己登入再按。"
DL = decision(QLONG, 50)
tl = json.loads(app.task_table_data(json.dumps([DL])))["tasks"][str(DL)]
check("a question longer than a title (200) is kept whole for the table: its last option is there",
      tl["title"] == " ".join(QLONG.split()) and tl["title"].endswith("B 改成每個人自己登入再按。") and len(tl["title"]) > 300, len(tl["title"]))
check("…while the task's title (lists, notes) is still cut at 200", len(ss.get(DL, events=False)["title"]) <= 200 and len(ss.get(DL, events=False)["title"]) < len(tl["title"]))
ss.update(DL, actor="示範工程師", title="示範：部署方式改成下週再決定")
tl2 = json.loads(app.task_table_data(json.dumps([DL])))["tasks"][str(DL)]
check("a title changed later wins over the text it was asked with (the table never shows an old question)",
      tl2["title"] == "示範：部署方式改成下週再決定", tl2["title"][:60])
check("when it was asked (created_at) comes back, so the table can say how long it waited", abs(t1["created_at"] - (NOW - 300 * 60)) < 2, t1["created_at"])
check("parent and children are the store's: D1's parent is the work task, D3 is D1's child",
      t1["parent_id"] == W1 and t1["children"] == [D3] and r["tasks"][str(D3)]["parent_id"] == D1, (t1["parent_id"], t1["children"]))
check("depends_on is the store's", r["tasks"][str(d4)]["depends_on"] == [con_dep], r["tasks"][str(d4)]["depends_on"])
rel = {x["id"]: x["why"] for x in t1["related"]}
check("a 「相關 #」 note and a 'Related #' note name the question; the newest for the same target wins",
      rel.get(D2) == "the same release window" and len([x for x in t1["related"] if x["id"] == D2]) == 1, t1["related"])
check("…a note naming the task itself is dropped (a number that is no task is left to the page, which only draws open ones)",
      D1 not in rel and 9999 in rel, rel)
check("the plain notes are the latest three, newest first, and not the related ones",
      [n["text"] for n in t1["notes"]] == ["二", "一", "還要確認客戶的窗口"] and not any("相關" in n["text"] or "Related" in n["text"] for n in t1["notes"]), t1["notes"])
check("a question with no notes has none", r["tasks"][str(D2)]["notes"] == [] and r["tasks"][str(D2)]["related"] == [])
check("related_last is null before any request", r["related_last"] is None)
for bad in ("not json", '{"a":1}', '["x"]'):
    check(f"a list that is not ids is refused ({bad})", not json.loads(app.task_table_data(bad))["success"])
check("parse_related takes both spellings, with ：: or none, and refuses other notes",
      board_table.parse_related("相關 #12：同一個窗口") == (12, "同一個窗口") and board_table.parse_related("Related #3: same") == (3, "same")
      and board_table.parse_related("相關#7 同一個") == (7, "同一個") and board_table.parse_related("我看了相關 #12") is None
      and board_table.parse_related("相關的事 #12") is None)

DS = decision("示範：要不要寄給舊名單", 60)
check("no bot suggested 「不用管」: skip_hint is null", json.loads(app.task_table_data(json.dumps([DS])))["tasks"][str(DS)]["skip_hint"] is None)
ss.note(DS, "整理：建議不用管：客戶已改用新名單", actor="示範秘書長", now=NOW - 120)
ss.note(DS, "相關 #1：同一份名單", actor="示範秘書長", now=NOW - 90)
h = json.loads(app.task_table_data(json.dumps([DS])))["tasks"][str(DS)]["skip_hint"]
check("a bot's 「整理：建議不用管：…」 note comes back as skip_hint {why, actor, ts} (a related note after it does not hide it)",
      h and h["why"] == "客戶已改用新名單" and h["actor"] == "示範秘書長" and abs(h["ts"] - (NOW - 120)) < 2, h)
ss.note(DS, "還需要，客戶下週會再確認", actor="user", now=NOW - 60)
check("…a newer note (someone says it is still needed) hides it", json.loads(app.task_table_data(json.dumps([DS])))["tasks"][str(DS)]["skip_hint"] is None)

ss.note(DS, "Tidy: suggest not needed: replaced by another card", actor="示範秘書長", now=NOW - 30)
check("…a newer suggestion shows again, the English form too", json.loads(app.task_table_data(json.dumps([DS])))["tasks"][str(DS)]["skip_hint"]["why"] == "replaced by another card")
check("a related note or a plain one is no suggestion", board_table.skip_hint("相關 #3：同一件") is None and board_table.skip_hint("整理：仍在等") is None)
ss.update(DS, actor="示範秘書長", status="dropped")
many = json.loads(app.task_table_data(json.dumps(list(range(1, 400)))))
check("the table may ask about a whole board list (300 ids) in one call", many["success"], many.get("message"))

print("send all")
EV_BEFORE = {i: len(ss.get(i)["events"]) for i in (D1, D2, D3)}
app = App()
res = json.loads(app.task_answer_all(json.dumps({"answers": [
    {"id": D1, "text": "週四，資料庫先不要帶"}, {"id": D2, "text": "  "}, {"id": D3, "text": "用第二版文案"}, {"id": 424242, "text": "x"}]})))
check("two went through, the empty one was skipped, the unknown one failed with its reason",
      res["success"] and res["sent"] == 2 and res["skipped"] == 1 and res["failed"] == 1, res)
by = {x["id"]: x for x in res["results"]}
check("…the results say which (id → success / code)", by[D1]["success"] and by[D3]["success"] and by[D2]["code"] == "empty" and by[424242]["code"] == "not_found"
      and "424242" in by[424242]["message"], by)
check("each answer is what a single 回覆 does: the decision is done with the answer as a result note, and `tell` is the asker",
      ss.get(D1)["status"] == "done" and ss.get(D3)["status"] == "done" and by[D1]["tell"] == "示範工程師"
      and any(e["kind"] == "result" and e["text"] == "週四，資料庫先不要帶" and e["actor"] == "user" for e in ss.get(D1)["events"]), ss.get(D1)["events"][-2:])
check("the empty one stays open, untouched", ss.get(D2)["status"] == "waiting" and len(ss.get(D2)["events"]) == EV_BEFORE[D2])
check("ONE summary message, to the primary bot's tab", len(app.sent) == 1 and app.sent[0][0] == "s1" and app.sent[0][1] == "示範秘書長" and not app.delegated, app.sent)
text = app.sent[0][2]
check("it opens as the batch reply and counts what was sent (2), not what was in the table",
      text.startswith("（看板批次回覆）使用者一次回了 2 題：") and "3 題" not in text, text)
check("it lists each sent question: id, short question, the answer",
      f"#{D1} 示範：上線時間選週四還是週五 → 週四，資料庫先不要帶" in text and f"#{D3} 示範：公告要用哪一版文案 → 用第二版文案" in text, text)
check("…and not the skipped or failed ones, and asks whether the decisions affect each other",
      f"#{D2}" not in text and "424242" not in text and "互相影響" in text and "重新派工" in text, text)
check("the result carries the summary's outcome", res["summary"]["success"] and res["summary"]["code"] == "sent" and res["summary"]["to"] == "示範秘書長", res["summary"])

BULK = [decision(f"示範：舊題目 {i}", 60 * 24 * 10) for i in range(130)]
app = App()
res = json.loads(app.task_answer_all(json.dumps({"answers": [{"id": i, "text": "不用管"} for i in BULK]})))
check("「不用管」 on 130 questions in one round: all of them go through (a round used to stop at 100), one summary",
      res["sent"] == 130 and all(ss.get(i, events=False)["status"] == "done" for i in BULK) and len(app.sent) == 1, (res["sent"], len(app.sent)))

txt = board_table.answers_text([(1, "示範：換金鑰", "不用管"), (2, "示範：上線時間", "週四")])
check("the round's summary says what 「不用管」 means when there is one: not a yes, nothing to do", "不是同意，不授權任何動作" in txt or "authorizes nothing" in txt, txt)
DOC = (Path(__file__).resolve().parent / "docs" / "ai-skill.md").read_text(encoding="utf-8")
check("the AI guide says what 「不用管」 means: not a yes, authorizes nothing, never leave to go ahead",
      "「不用管」 / \"Not needed\"" in DOC and "It is not a yes and authorizes nothing" in DOC and "never take it as leave" in DOC)
check("…and says nothing of it when there is none", "不授權" not in board_table.answers_text([(2, "示範：上線時間", "週四")]))

print("the asker is told in the same call (closing the board mid-round loses nobody)")
D9 = decision("示範：要不要加夜間備份", 30)
D10 = decision("示範：週報寄給誰", 20)
told = []
app9 = App()
app9.sessions["s7"] = types.SimpleNamespace(_custom_label="示範工程師")
app9.chat_send = lambda sid, text, clear=False: (told.append((sid, text)), json.dumps({"success": True, "queued": False}))[1]
res9 = json.loads(app9.task_answer_all(json.dumps({"answers": [
    {"id": D9, "text": "要", "tell": {"sid": "s7", "line": "（看板）#9 示範：要不要加夜間備份 我的回覆：要"}},
    {"id": D10, "text": "寄給組長", "tell": {"sid": "s404", "line": "x"}}]})))
b9 = {x["id"]: x for x in res9["results"]}
check("the asker's tab here gets the page's line from the backend, in the same call", told == [("s7", "（看板）#9 示範：要不要加夜間備份 我的回覆：要")]
      and b9[D9]["told"] is True, (told, b9.get(D9)))
check("a tab that is not here is not typed into (told false), and the answer still went through",
      b9[D10]["success"] and b9[D10]["told"] is False and len(told) == 1, b9.get(D10))
told.clear()
D11 = decision("示範：要不要換字型", 10)
json.loads(app9.task_answer_all(json.dumps({"answers": [{"id": D11, "text": "  ", "tell": {"sid": "s7", "line": "x"}},
                                                          {"id": 424243, "text": "好", "tell": {"sid": "s7", "line": "y"}}]})))
check("nobody is told for an answer that did not go through (empty, unknown)", told == [], told)
res2 = json.loads(app.task_answer_all(json.dumps({"answers": [{"id": D1, "text": "再回一次"}]})))
check("a closed decision answered again fails alone with its reason, and no summary goes", not res2["success"] and res2["failed"] == 1
      and res2["results"][0]["code"] == "closed" and len(app.sent) == 1 and res2["summary"]["code"] == "none", res2)
check("the same id twice: the second is refused", (lambda x: x["results"][1]["code"] == "duplicate" and x["sent"] == 1 and x["skipped"] == 1)(
    json.loads(App().task_answer_all(json.dumps({"answers": [{"id": D2, "text": "資料庫晚一週"}, {"id": D2, "text": "又一次"}]})))))
d5 = decision("示範：沒人在線時的題目", 10)
res3 = json.loads(App().task_answer_all(json.dumps({"answers": []})))
check("an empty round is not a success and sends nothing", not res3["success"] and res3["sent"] == 0 and res3["summary"]["code"] == "none")
check("a payload that is not a list is refused in words", not json.loads(App().task_answer_all("nope"))["success"])

print("the other sheets: a note and 我做好了 in the same round")
S_REPLY = decision("示範：頁面要不要加搜尋框", 40)
S_NOTE = ss.add("示範：整理上線清單", actor="示範秘書長", owner="示範工程師", requester="示範秘書長", status="doing", now=NOW - 3000)["id"]
S_MINE = ss.add("示範：回覆客戶的信", actor="示範秘書長", owner=ss.USER, requester="示範秘書長", status="doing", now=NOW - 3000)["id"]
S_WAIT = ss.add("示範：等你確認版型", actor="示範工程師", owner="示範工程師", requester="示範秘書長", status="waiting", waiting_on=ss.USER, now=NOW - 3000)["id"]
S_OTHER = ss.add("示範：別人的事、沒在等你", actor="示範工程師", owner="示範工程師", requester="示範秘書長", status="doing", now=NOW - 3000)["id"]
S_EMPTY = ss.add("示範：不寫結果也可以收", actor="示範秘書長", owner=ss.USER, requester="示範工程師", status="doing", now=NOW - 3000)["id"]
told = []
sa = App()
sa.sessions["s7"] = types.SimpleNamespace(_custom_label="示範工程師")
sa.sessions["s8"] = types.SimpleNamespace(_custom_label="示範秘書長")
sa.chat_send = lambda sid, text, clear=False: (told.append((sid, text)), json.dumps({"success": True, "queued": False}))[1]
rs = json.loads(sa.task_answer_all(json.dumps({"answers": [
    {"id": S_REPLY, "text": "不加", "action": "reply", "tell": {"sid": "s7", "line": "L-reply"}},
    {"id": S_NOTE, "text": "我看過了，先照原計畫", "action": "note", "tell": {"sid": "s7", "line": "L-note"}},
    {"id": S_MINE, "text": "信已經寄出", "action": "done", "tell": {"sid": "s8", "line": "L-done"}},
    {"id": S_WAIT, "text": "版型沒問題", "action": "done", "tell": {"sid": "s7", "line": "L-wait"}},
    {"id": S_EMPTY, "text": "", "action": "done"}]})))
bs = {x["id"]: x for x in rs["results"]}
check("a round of reply, note and done: all five went through", rs["success"] and rs["sent"] == 5 and rs["failed"] == 0 and rs["skipped"] == 0, rs)
check("each result says its action", [bs[i]["action"] for i in (S_REPLY, S_NOTE, S_MINE, S_WAIT, S_EMPTY)] == ["reply", "note", "done", "done", "done"], bs)
check("a note is a plain note by the person: the task stays open and nothing is marked done",
      ss.get(S_NOTE)["status"] == "doing" and any(e["kind"] == "note" and e["text"] == "我看過了，先照原計畫" and e["actor"] == "user" for e in ss.get(S_NOTE)["events"])
      and not any(e["kind"] == "result" for e in ss.get(S_NOTE)["events"]), ss.get(S_NOTE)["events"][-2:])
check("done on the person's own task closes it with the text as a result note", ss.get(S_MINE)["status"] == "done"
      and any(e["kind"] == "result" and e["text"] == "信已經寄出" for e in ss.get(S_MINE)["events"]))
check("done on a task waiting on the person is their part: the owner carries on (still open, no longer waiting on them)",
      ss.get(S_WAIT)["status"] == "doing" and ss.get(S_WAIT)["waiting_on"] == "" and any(e["kind"] == "result" and e["text"] == "版型沒問題" for e in ss.get(S_WAIT)["events"]), ss.get(S_WAIT))
check("done with no text goes through: the task closes and no result note is made up",
      bs[S_EMPTY]["success"] and ss.get(S_EMPTY)["status"] == "done" and not any(e["kind"] == "result" and e["actor"] == "user" for e in ss.get(S_EMPTY)["events"]), ss.get(S_EMPTY)["events"][-2:])
check("`tell` is who should hear each one (the owner for a note, the requester for the person's own done)",
      bs[S_NOTE]["tell"] == "示範工程師" and bs[S_MINE]["tell"] == "示範秘書長" and bs[S_WAIT]["tell"] == "示範工程師" and bs[S_REPLY]["tell"] == "示範工程師", bs)
check("each row's own line was typed into its tab in the same call (a note and a done too), the empty done had none to tell",
      sorted(told) == sorted([("s7", "L-reply"), ("s7", "L-note"), ("s8", "L-done"), ("s7", "L-wait")]) and all(bs[i]["told"] is True for i in (S_REPLY, S_NOTE, S_MINE, S_WAIT))
      and "told" not in bs[S_EMPTY], (told, bs))
text = sa.sent[0][2]
check("ONE summary for the whole round: the reply as it always read, then the note and the dones as their own lines",
      len(sa.sent) == 1 and text.startswith("（看板批次回覆）使用者一次回了 1 題：") and f"#{S_REPLY} 示範：頁面要不要加搜尋框 → 不加" in text
      and f"另外留言 1 則：#{S_NOTE} 示範：整理上線清單 → 我看過了，先照原計畫" in text and "另外標成做好了 3 件：" in text
      and f"#{S_MINE} 示範：回覆客戶的信 → 信已經寄出" in text and f"#{S_WAIT} 示範：等你確認版型 → 版型沒問題" in text, text)
check("…a done with no text is listed with its title and no arrow", f"#{S_EMPTY} 示範：不寫結果也可以收" in text and f"#{S_EMPTY} 示範：不寫結果也可以收 →" not in text, text)
check("the old wording for a round of replies is untouched (3-part rows still work)",
      board_table.answers_text([(1, "Q", "A")]) == "（看板批次回覆）使用者一次回了 1 題：#1 Q → A。請看這些決定之間有沒有互相影響、要不要調整或重新派工。")
check("a round with no reply never says 回了 0 題", "回了 0" not in board_table.answers_text([(1, "T", "x", "note")]) and board_table.answers_text([(1, "T", "x", "note")]).startswith("（看板批次回覆）使用者留言 1 則：#1 T → x。"),
      board_table.answers_text([(1, "T", "x", "note")]))
S_N2 = ss.add("示範：只留言的一輪", actor="x", owner="示範工程師", requester="示範秘書長", status="doing", now=NOW - 100)["id"]
sb = App()
json.loads(sb.task_answer_all(json.dumps({"answers": [{"id": S_N2, "text": "好", "action": "note"}]})))
check("a round of one note goes to the primary bot too", len(sb.sent) == 1 and "使用者留言 1 則：" in sb.sent[0][2] and "使用者一次回了" not in sb.sent[0][2], sb.sent)
S_BAD = ss.add("示範：不合法動作", actor="x", owner=ss.USER, requester="示範工程師", status="doing", now=NOW - 100)["id"]
sc = App()
rc = json.loads(sc.task_answer_all(json.dumps({"answers": [{"id": S_BAD, "text": "好", "action": "drop"}, {"id": S_BAD, "text": "好", "action": "Done "}]})))
check("an unknown action is refused (invalid) and nothing is touched for that row; the same task right after can still be done",
      rc["results"][0]["code"] == "invalid" and not rc["results"][0]["success"] and "drop" in rc["results"][0]["message"] and rc["results"][1]["success"] and rc["sent"] == 1, rc)
S_BAD2 = ss.add("示範：不合法動作二", actor="x", owner=ss.USER, requester="示範工程師", status="doing", now=NOW - 100)["id"]
sd = App()
rd = json.loads(sd.task_answer_all(json.dumps({"answers": [{"id": S_BAD2, "text": "好", "action": "close"}]})))
check("a round of only an invalid action: nothing sent, the task untouched, no summary", not rd["success"] and rd["failed"] == 1 and ss.get(S_BAD2)["status"] == "doing" and sd.sent == [], rd)
S_E1 = ss.add("示範：空留言", actor="x", owner="示範工程師", requester="示範秘書長", status="doing", now=NOW - 100)["id"]
se = App()
re_ = json.loads(se.task_answer_all(json.dumps({"answers": [{"id": S_E1, "text": "   ", "action": "note"}]})))
check("an empty note is refused (empty), counted as skipped, no note is made and nothing goes to the primary bot",
      not re_["success"] and re_["skipped"] == 1 and re_["results"][0]["code"] == "empty" and not any(e["kind"] == "note" for e in ss.get(S_E1)["events"]) and se.sent == [], re_)
rf = json.loads(App().task_answer_all(json.dumps({"answers": [{"id": S_OTHER, "text": "好", "action": "done"}]})))
check("done on a task that is neither the person's nor waiting on them is refused by the store (not_waiting), as on the card",
      not rf["success"] and rf["results"][0]["code"] == "not_waiting" and ss.get(S_OTHER)["status"] == "doing", rf)
rg = json.loads(App().task_answer_all(json.dumps({"answers": [{"id": S_OTHER, "text": ""}]})))
check("no action = reply: an empty text is still refused (old callers)", rg["results"][0]["code"] == "empty" and rg["results"][0]["action"] == "reply", rg)
en_n = None
board_table._ = lambda en, zh: en
en_n = board_table.answers_text([(1, "T", "x", "note"), (2, "U", "", "done")])
board_table._ = lambda en, zh: zh
check("in English the lines read the same way", en_n.startswith("(Board batch reply) The user left 1 note: #1 T → x. Also marked 1 task done: #2 U.") and "affect each other" in en_n, en_n)

print("the summary's delivery")
a = App(primary=("", "", ""))
r = json.loads(a.task_answer_all(json.dumps({"answers": [{"id": d5, "text": "好"}]})))
check("no primary bot: the answer still counts, the result says no summary was sent", r["success"] and r["sent"] == 1
      and r["summary"]["code"] == "no_primary" and "沒有送摘要" in r["summary"]["message"] and a.sent == [] and a.delegated == [], r["summary"])
d6 = decision("示範：忙碌的主要 bot", 10)
a = App()
a.deliver_result = {"success": True, "queued": True}
r = json.loads(a.task_answer_all(json.dumps({"answers": [{"id": d6, "text": "好"}]})))
check("a busy primary: queued, and the result says it goes in when the turn ends", r["summary"]["code"] == "queued" and "忙" in r["summary"]["message"], r["summary"])
d7 = decision("示範：送不進去的主要 bot", 10)
a = App()
a.deliver_result = {"success": False, "message": "tab gone"}
r = json.loads(a.task_answer_all(json.dumps({"answers": [{"id": d7, "text": "好"}]})))
check("a send that fails is reported and does not undo the answer", r["success"] and ss.get(d7)["status"] == "done"
      and r["summary"]["code"] == "send_failed" and "tab gone" in r["summary"]["message"], r)
d8 = decision("示範：休息中的主要 bot", 10)
a = App(primary=("chief", "", "示範秘書長"))
r = json.loads(a.task_answer_all(json.dumps({"answers": [{"id": d8, "text": "好"}]})))
check("a resting primary is woken with the summary (delegate_task), not typed into a tab", r["summary"]["code"] == "waking" and len(a.delegated) == 1
      and a.delegated[0][1].startswith("（看板批次回覆）") and a.sent == [], (r["summary"], a.delegated))

print("ask the primary bot for the related questions")
R1 = decision("示範：第一題等著", 90, next_step="第一題的說明，" * 60)
R2 = decision("示範：第二題也在等", 80, "示範研究員")
OPEN_Q = ss.listing(owner=ss.USER, kind="decision", limit=200)
app = App()
r = app._task_related(False, now=NOW)
check("one message goes to the primary bot's tab, from its label (what: related questions)", r["success"] and r["code"] == "sent"
      and len(app.sent) == 1 and app.sent[0][0] == "s1" and app.sent[0][3] == "related questions", (r, app.sent))
check("…the answer says who and how many questions", r["to"] == "示範秘書長" and r["count"] == len(OPEN_Q) and "標出相關題目" in r["message"], r)
text = app.sent[0][2]
check("it lists every open question with its id and full text and nothing closed",
      len(OPEN_Q) >= 3 and all(f"#{q['id']}" in text and q["title"] in text for q in OPEN_Q) and f"#{D1} " not in text and f"#{D3} " not in text, text)
check("…the next step is in full too (nothing cut)", all(q["next_step"] in text for q in OPEN_Q if q["next_step"]))
check("…and it tells the bot to write `sfctl task note <N> \"相關 #<M>：…\"`, one line each, and not to answer, close or change anything",
      "sfctl task note <N>" in text and "相關 #<M>：" in text and "不要回答、不要關閉、不要改動" in text and "用一句話說一聲" in text, text[-500:])
r = app._task_related(False, now=NOW + 60)
check("a second request a minute later is refused: recent, with the minutes to wait, nothing more sent",
      not r["success"] and r["code"] == "recent" and "分鐘" in r["message"] and len(app.sent) == 1, r)
r = app._task_related(True, now=NOW + 60)
check("forced, it asks again", r["success"] and len(app.sent) == 2)
r = app._task_related(False, now=NOW + 31 * 60 + 60)
check("31 minutes later it goes again without force", r["success"] and len(app.sent) == 3, r)
check("the tidy's own cooldown is separate (asking for related ones does not block a tidy)", getattr(app, "_tidy_last", None) is None)
r = json.loads(app.task_related_request(True))
check("the js_api answers JSON {success, code, message, count, to}", set(r) == {"success", "code", "message", "count", "to"} and r["success"], r)
last = json.loads(app.task_table_data("[]"))["related_last"]
check("task_table_data tells the page when the last request was, to whom and how many (its button's cooldown)", last and last["to"] == "示範秘書長" and last["count"] == len(OPEN_Q), last)
r = App(primary=("", "", ""))._task_related(False)
check("no primary bot: refused with no_primary, in words", not r["success"] and r["code"] == "no_primary" and "主要 bot" in r["message"], r)
a = App()
a.deliver_result = {"success": False, "message": "tab gone"}
r = a._task_related(False)
check("a send that fails is refused in words and not remembered", not r["success"] and r["code"] == "send_failed" and "tab gone" in r["message"]
      and getattr(a, "_related_last", None) is None, r)
a = App(primary=("chief", "", "示範秘書長"))
r = a._task_related(False)
check("a resting primary: woken (delegate_task) with the request, code waking, remembered", r["success"] and r["code"] == "waking"
      and len(a.delegated) == 1 and a.delegated[0][1].startswith("（看板：相關題目）") and a._related_last is not None, (r, a.delegated))
a = App(primary=("chief", "", "示範秘書長"))
a.delegate_result = {"success": False, "message": "never ready"}
a._task_related(False)
check("a wake that fails forgets the request (the button comes back)", a._related_last is None, a._related_last)
for i in [q["id"] for q in ss.listing(owner=ss.USER, kind="decision", limit=200)][1:]:
    ss.update(i, actor="x", status="dropped")
r = App()._task_related(False)
check("fewer than two questions: refused as nothing, with the reason", not r["success"] and r["code"] == "nothing" and "兩題" in r["message"], r)
src = (HERE / "api_tasks.py").read_text(encoding="utf-8")
check("the tidy's helpers are reused, not copied (one _tidy_send, one _tidy_wake_send)", src.count("def _tidy_send") == 1 and src.count("def _tidy_wake_send") == 1)
check("the tidy still wakes with its own memory by default", "last: str = \"_tidy_last\"" in src)

board_table._ = lambda en, zh: en
en_sum = board_table.answers_text([(7, "Release on Thursday or Friday?", "Thursday")])
en_req = board_table.related_text([{"id": 7, "title": "Release on Thursday or Friday?", "next_step": "", "requester": "demo-eng"}, {"id": 8, "title": "Upgrade the database too?", "next_step": "waits", "requester": "user"}])
check("in English (the app's language rule: one language, the page's) the summary and the request are in English",
      en_sum.startswith("(Board batch reply) The user answered 1 question in one go: #7 Release on Thursday or Friday? → ") and "affect each other" in en_sum
      and en_req.startswith("(Board: related questions) These are all 2 questions") and "(asked by demo-eng)" in en_req and "Related #<M>" in en_req and "Do not answer, close or change" in en_req, (en_sum, en_req[:120]))
board_table._ = lambda en, zh: zh

print("a picture pasted into a board box")
import base64  # noqa: E402
import os  # noqa: E402
import sf_config  # noqa: E402
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
box = sf_config.state_dir() / "board-images"
check("the folder is the test's own state folder, never the real one", ".local/state/shellframe" not in str(box), str(box))
box.mkdir(parents=True, exist_ok=True)
old = box / "board_20250101_000000_000000.png"
old.write_bytes(PNG)
os.utime(old, (time.time() - 200 * 86400, time.time() - 200 * 86400))
keep = box / "board_20261101_000000_000000.png"
keep.write_bytes(PNG)
r = json.loads(App().task_save_image("data:image/png;base64," + base64.b64encode(PNG).decode()))
check("a picture is kept as a file in the state folder's board-images, and its path comes back",
      r["success"] and Path(r["path"]).parent == box and Path(r["path"]).read_bytes() == PNG and r["path"].endswith(".png"), r)
check("…not the terminal's clipboard copies (those go after an hour): a file from half a year ago is cleared, a newer one kept",
      not old.exists() and keep.exists())
bad = json.loads(App().task_save_image("data:image/png;base64," + base64.b64encode(b"just some text, not a picture").decode()))
check("bytes that are not a picture are refused (not_image), nothing written", bad == {"success": False, "code": "not_image"} and len(list(box.glob("board_*"))) == 2, bad)
check("not a data URL: invalid", json.loads(App().task_save_image("hello"))["code"] == "invalid")
big = "data:image/png;base64," + "A" * (App.BOARD_IMAGE_MAX * 4 // 3 + 100)
check("over the cap: too_large", json.loads(App().task_save_image(big))["code"] == "too_large")

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
