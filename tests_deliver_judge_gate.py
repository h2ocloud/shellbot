#!/usr/bin/env python3
"""H1 gate for `sfctl deliver judge`: only a primary bot's tab may answer, and only with an id of the batch the triage
question was actually sent for.

  - a non-primary caller (another bot's tab, a plain tab, no tab) → "not accepted"
  - an id outside the batch → not accepted, the store unchanged
  - an id in the batch → accepted
  - the batch (ids + sent time + a batch id) lives in the store's meta table: a new store object on the same db file (an
    app restart) still accepts it; a batch older than QUEUE_MAX_WAIT + JUDGE_WAIT_S is refused
  - a newer triage replaces the batch: the old batch's ids are no longer accepted
  - the button's question persists the batch it sent; the row shows who suggested it (`by`)
Temp folders only. Demo data. Run: .venv/bin/python tests_deliver_judge_gate.py
"""
import os
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest.mock import MagicMock

os.environ.setdefault("SHELLFRAME_TESTS", "1")
os.environ["SHELLFRAME_PROMPT_LANG"] = "zh"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.modules.setdefault("webview", MagicMock())
import api_deliverables  # noqa: E402
import api_remote  # noqa: E402
import deliverables as dv  # noqa: E402
import state_store as ss  # noqa: E402
import tab_delivery  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


TMP = Path(tempfile.mkdtemp(prefix="sf-deliv-gate-"))
HOME = TMP / "home"
HOME.mkdir()
os.environ["SHELLFRAME_STATE_DIR"] = str(TMP / "state")
DB = TMP / "state.db"
ss.db_path = lambda: DB
api_deliverables._ = lambda en, zh: zh
NOW = time.time()
ENG = ("bot", "demo-eng", "示範工程師")
PRI = ("demo-pri", "s5", "示範秘書長")


def make(rel, text="示範內容\n"):
    p = HOME / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    os.utime(p, (NOW - 60, NOW - 60))
    return p


def cand(owner, path):
    return dv.add(owner[0], owner[1], owner[2], str(path), title=path.name, origin="auto", source="", state="candidate",
                  now=NOW, home=HOME, path=DB)["id"]


def reset():
    for f in TMP.glob("state.db*"):
        f.unlink()
    ss._ready.clear()


class Main:
    IS_WIN = False
    _tmux_bin = staticmethod(lambda: None)
    load_config = staticmethod(lambda: {"agent_roster": {"demo-eng": {"label": "示範工程師", "bot": {"memory": True}}}})


api_deliverables.main = Main


class App(api_remote.RemoteApiMixin, api_deliverables.DeliverablesApiMixin):
    def __init__(self):
        self.sessions = {"s1": types.SimpleNamespace(_custom_label="示範工程師", _spawn_ts=1000.0, alive=True, _tmux_name=None),
                         "s5": types.SimpleNamespace(_custom_label="示範秘書長", _spawn_ts=3000.0, alive=True, _tmux_name=None),
                         "s9": types.SimpleNamespace(_custom_label="示範分頁", _spawn_ts=2000.0, alive=True, _tmux_name=None)}
        self.sent = []
        self.deliver_result = {"success": True, "queued": False}

    def _bots_role_of(self, sid, cfg=None):
        return "demo-eng" if sid == "s1" else ""

    def _bots_enabled(self):
        return True

    def _bots_primary_tab(self, cfg=None):
        return PRI

    def _bots_primary_tabs(self, cfg=None):
        return [PRI]

    def _tidy_send(self, sid, label, text, what="tidy"):
        self.sent.append((sid, label, text))
        return self.deliver_result

    def _tidy_spawn(self, fn):
        fn()

    def _resolve_name(self, name, prefix=True):
        return {"ok": False}


app = App()
app._deliv_live_tabs = lambda: {"s1": "1000", "s5": "3000", "s9": "2000"}


def judge_cmd(sid, n, verdict, reason="x"):
    return app._execute_sfctl("deliver", {"action": "judge", "from_sid": sid, "id": str(n), "verdict": verdict, "reason": reason})


print("the gate: who may answer")
reset()
k1, k2 = cand(ENG, make("報告/甲.md")), cand(ENG, make("報告/乙.md"))
dv.judge_batch_set([k1, k2], NOW, DB)
r = judge_cmd("s1", k1, "keep")
check("another bot's tab is not accepted", not r["success"] and "不接受" in r["message"] and "主要" in r["message"], r)
r = judge_cmd("s9", k1, "keep")
check("a plain tab is not accepted", not r["success"] and "不接受" in r["message"], r)
r = judge_cmd("", k1, "keep")
check("a call from no tab is not accepted", not r["success"] and "不接受" in r["message"], r)
check("…and nothing was recorded", not dv.suggestions(DB))

print("the gate: which ids")
r = judge_cmd("s5", k2, "keep")
check("an id in the batch is accepted", r["success"] and dv.suggestions(DB)[k2]["suggest"] == "keep", r)
check("…with who suggested it", dv.suggestions(DB)[k2]["by"] == "示範秘書長")
r = judge_cmd("s5", 99999, "keep")
check("an id outside the batch is not accepted", not r["success"] and "不接受" in r["message"], r)
check("…the store is unchanged", set(dv.suggestions(DB)) == {k2} and dv.suggestions(DB)[k2]["reason"] == "x")

print("the batch lives in the store's meta table")
batch = dv.judge_batch_get(DB)
check("ids, sent time and a batch id are kept", batch["ids"] == [k1, k2] and batch["at"] == NOW and batch["batch"], batch)
ss._ready.clear()                                       # a new store object on the same db file (an app restart)
check("…a new store object on the same db file still has it", dv.judge_batch_get(DB)["ids"] == [k1, k2])
check("…and a late answer after a restart still counts", judge_cmd("s5", k1, "keep")["success"])
check("the window is the queue's max wait plus the answer wait",
      api_deliverables.JUDGE_BATCH_TTL_S == tab_delivery.QUEUE_MAX_WAIT + api_deliverables.JUDGE_WAIT_S,
      api_deliverables.JUDGE_BATCH_TTL_S)
dv.judge_batch_set([k1], NOW - api_deliverables.JUDGE_BATCH_TTL_S + 60, DB)
check("a batch within the window is still accepted", judge_cmd("s5", k1, "keep")["success"])
dv.judge_batch_set([k1], NOW - api_deliverables.JUDGE_BATCH_TTL_S - 60, DB)
r = judge_cmd("s5", k1, "keep")
check("a batch older than the window is refused", not r["success"] and "不接受" in r["message"], r)

print("a newer triage replaces the batch")
dv.judge_batch_set([k2], NOW, DB)
r = judge_cmd("s5", k1, "keep")
check("the old batch's ids are no longer accepted", not r["success"] and "不接受" in r["message"], r)
check("…the new batch's id is", judge_cmd("s5", k2, "skip", "再看一次")["success"] and dv.suggestions(DB)[k2]["suggest"] == "skip")

print("the button's question persists the batch it sent")
reset()
b1, b2 = cand(ENG, make("報告/丙.md")), cand(ENG, make("報告/丁.md"))
app._deliv_judge_last = None
res = app._deliv_judge([dv.get(b1, DB), dv.get(b2, DB)], now=NOW)
check("the question is sent", res["code"] == "sent", res)
check("…and the batch it sent is in the store", dv.judge_batch_get(DB)["ids"] == [b1, b2] and judge_cmd("s5", b1, "keep")["success"])
check("…an id it did not send is not", not judge_cmd("s5", 99999, "keep")["success"])

print("the row shows who suggested it")
js = (HERE / "web" / "deliverables.js").read_text(encoding="utf-8")
check("web/deliverables.js renders the suggestion's `by`", "sfd-by" in js and "r.by" in js)
check("…with a Japanese string", "Suggested by {}" in (HERE / "web" / "i18n_ja.js").read_text(encoding="utf-8"))
ov = dv.overview({}, path=DB)
check("…and the overview carries it on the row", any(c.get("by") == "示範秘書長" for c in ov["candidates"]), ov["candidates"])

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)