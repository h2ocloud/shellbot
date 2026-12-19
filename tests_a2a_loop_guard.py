"""A bot must not be left running a command that can never succeed.

A hand-off sent with sfctl over ssh has no tab behind it. Its result used to fail with
`missing origin` forever, and a bot on a small local model ran that a2a-result every three
seconds for six hours. Now:
- a hand-off with no tab behind it comes from the terminal: the receiver sees that name, and
  its a2a-result succeeds, kept in the log, with a reply that says there is nothing more to report;
- a result that can never go through (unknown, already reported, the other side's to report)
  says that retrying will not help;
- a hand-off is not typed into a tab that is writing its memory to close;
- the sfctl watcher stops running the same failing command from one tab after a few tries
  (sfctl_repeat; its wiring is checked in tests_cmd_poll.py).
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["SHELLFRAME_TESTS"] = "1"
os.environ["SHELLFRAME_PROMPT_LANG"] = "zh"
os.environ.pop("SF_SID", None)          # run from inside a tab: sfctl's own fallback must not name that tab
os.environ.setdefault("SHELLFRAME_TEST_ROOT", tempfile.mkdtemp(prefix="sf-a2a-loop-"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import agent_link  # noqa: E402
import sfctl_repeat  # noqa: E402

FAILED = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f"\n         {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


TMP = Path(tempfile.mkdtemp(prefix="sf-a2a-loop-state-"))
agent_link.STATE_DIR = TMP
agent_link.LOG_FILE = TMP / "agent_link.json"


def reset():
    for p in (agent_link.handoff_path(), agent_link.LOG_FILE):
        try:
            p.unlink()
        except FileNotFoundError:
            pass
    agent_link._recent.clear()
    agent_link._inbound_depth.clear()
    agent_link._seen_ids.clear()
    agent_link._fingerprints.clear()


class Fake:
    def __init__(self):
        self.roster_map = {"Helper": {"label": "Helper"}, "Writer": {"label": "Writer"}}
        self.sessions = {"s3": "Helper", "s7": "Writer"}
        self.sent = []
        self.closing_sids = set()

    def enabled(self):
        return True

    def roster(self):
        return self.roster_map

    def peers(self):
        return {}

    def frame_name(self):
        return "here"

    def frame_id(self):
        return "me"

    def resolve(self, role, sid):
        if sid:
            return (sid, self.sessions[sid]) if sid in self.sessions else ("", "")
        label = (self.roster_map.get(role) or {}).get("label") or ""
        for key, value in self.sessions.items():
            if value == label:
                return key, label
        return "", label

    def closing(self, sid):
        return sid in self.closing_sids

    def send(self, sid, text):
        self.sent.append((sid, text))
        return {"success": True, "message": "sent"}

    def delegate(self, role, task):
        self.sent.append(("new", task))
        return {"success": True, "message": "woke", "details": {"sid": "s9"}}

    def remote(self, peer_id, payload):
        return {"success": True}

    def workers(self):
        return {}


def main():
    # ── a hand-off sent with no tab behind it (sfctl over ssh: no SF_SID) ──
    reset()
    fake = Fake()
    label = agent_link.terminal_label()
    sent = agent_link.dispatch(fake, target="Helper", text="rename and check the machine",
                               from_sid="", from_label=label, kind="handoff")
    hid = (sent.get("details") or {}).get("id") or ""
    rec = agent_link._get_handoff(hid) or {}
    check("a hand-off from no tab is delivered and recorded as from the terminal",
          sent["success"] and rec.get("origin_sid") == agent_link.TERMINAL, (sent, rec))
    check("…the receiver sees the terminal's name, never an empty one",
          fake.sent and label in fake.sent[-1][1] and '""' not in fake.sent[-1][1] and "「」" not in fake.sent[-1][1],
          fake.sent[-1:] if fake.sent else None)

    before = len(fake.sent)
    res = agent_link.report_result(fake, hid, "renamed; the machine is fine", from_sid="s3", from_label="Helper")
    check("its a2a-result succeeds instead of failing with missing origin",
          res["success"] is True and "missing origin" not in res["message"], res)
    check("…the reply says the sender has no tab, the result is only in the log, nothing more to report",
          (res.get("details") or {}).get("recorded_only") is True
          and res["message"] == agent_link.no_tab_notice(), res)
    check("…nothing is typed into any tab", len(fake.sent) == before, fake.sent[before:])
    check("…the hand-off is marked answered and the result is in the log",
          (agent_link._get_handoff(hid) or {}).get("answered") is True
          and agent_link.history(1)[0]["kind"] == "result")

    again = agent_link.report_result(fake, hid, "renamed; the machine is fine", from_sid="s3")
    check("running it again: refused as already reported, and told retrying will not help",
          again["success"] is False and again["details"]["reason"] == "result already delivered"
          and again["details"].get("final") is True
          and again["message"] == agent_link.final_refusal("result already delivered"), again)

    # ── a record written before this change has an empty origin: same treatment ──
    reset()
    agent_link._put_handoff("old0123456ab", {"direction": "local", "origin_sid": "", "reply_peer": "",
                                             "depth": 1, "answered": False, "target": "Helper",
                                             "from_label": "", "to_sid": "s3"})
    old = agent_link.report_result(Fake(), "old0123456ab", "done", from_sid="s3")
    check("a record from before (origin empty) is answered the same way: kept in the log, success",
          old["success"] is True and (old.get("details") or {}).get("recorded_only") is True, old)

    # ── results that can never go through say so ──
    reset()
    gone = agent_link.report_result(Fake(), "nosuch000000", "done", from_sid="s3")
    check("an unknown hand-off: refused, reason kept, and the message says not to retry",
          gone["success"] is False and gone["details"]["reason"] == "unknown handoff"
          and gone["details"].get("final") is True and gone["message"].startswith("unknown handoff")
          and len(gone["message"]) > len("unknown handoff"), gone)
    agent_link._put_handoff("out000000001", {"direction": "out", "origin_sid": "s7", "reply_peer": "abc",
                                             "depth": 1, "answered": False, "target": "box/Helper",
                                             "from_label": "Writer"})
    mine = agent_link.report_result(Fake(), "out000000001", "done", from_sid="s7")
    check("a hand-off this machine sent out: the other side reports, and retrying will not help",
          mine["success"] is False and mine["details"].get("final") is True
          and mine["details"]["reason"] == "結果要由對方回報", mine)

    # ── a2a-next on a terminal hand-off still works from the terminal ──
    reset()
    fake = Fake()
    first = agent_link.dispatch(fake, target="Helper", text="step one", from_sid="", from_label=label, kind="handoff")
    fid = first["details"]["id"]
    agent_link.report_result(fake, fid, "step one done", from_sid="s3")
    nxt = agent_link.continue_handoff(fake, fid, "step two", from_sid="", from_label=label)
    check("the terminal can send the next step of its own hand-off (as before)",
          nxt["success"] is True and (nxt.get("details") or {}).get("continues") == fid, nxt)

    # ── a tab writing its memory to close does not get a hand-off typed into it ──
    reset()
    fake = Fake()
    fake.closing_sids = {"s3"}
    busy = agent_link.dispatch(fake, target="Helper", text="check again", from_sid="s7", from_label="Writer",
                               kind="handoff", msg_id="busy00000001")
    check("a hand-off to a tab that is closing is refused, not typed in and not woken in a new tab",
          busy["success"] is False and fake.sent == [] and agent_link._get_handoff("busy00000001") is None, busy)
    check("…the sender is told to send it again once it has closed",
          "關掉之後再送" in busy["message"] or "when it has closed" in busy["message"], busy)
    check("…and its id is released, so the same hand-off can be sent again later",
          "busy00000001" not in agent_link._seen_ids)
    fake.closing_sids = set()
    later = agent_link.dispatch(fake, target="Helper", text="check again", from_sid="s7", from_label="Writer",
                                kind="handoff", msg_id="busy00000001")
    check("…once it has closed (or is open again) the same send goes through",
          later["success"] is True and fake.sent and fake.sent[-1][0] == "s3", later)

    # ── a2a_host names the terminal when no tab sent it ──
    import a2a_host

    class Api:
        sessions = {}

    sid, who = a2a_host._from(Api(), {"from_sid": ""})
    check("sfctl from outside any tab speaks as the terminal", sid == "" and who == agent_link.terminal_label(), (sid, who))

    # ── sfctl_repeat: the counting itself ──
    sfctl_repeat.reset()
    args = {"id": "abc", "text": "done", "from_sid": "s3"}
    t = 1000.0
    runs = []
    for i in range(6):
        refuse, first, _wait = sfctl_repeat.check("a2a_result", args, now=t + i * 3)
        runs.append((refuse, first))
        if not refuse:
            sfctl_repeat.note("a2a_result", args, False, now=t + i * 3)
    check(f"{sfctl_repeat.LIMIT} failures run, every later identical call is refused",
          [r for r, _ in runs] == [False] * sfctl_repeat.LIMIT + [True] * (6 - sfctl_repeat.LIMIT), runs)
    check("…only the first refusal asks to tell the person", [f for _, f in runs].count(True) == 1, runs)
    last_ran = t + (sfctl_repeat.LIMIT - 1) * 3
    refuse, _, wait = sfctl_repeat.check("a2a_result", args, now=last_ran + 60)
    check("…the refusal says how long until the same call runs again",
          refuse and abs(wait - (sfctl_repeat.WINDOW - 60)) < 0.01, wait)
    refuse, _, _ = sfctl_repeat.check("a2a_result", args, now=last_ran + sfctl_repeat.WINDOW - 1)
    check("refused tries do not extend the stop: still refused just before the window ends", refuse)
    refuse, _, _ = sfctl_repeat.check("a2a_result", args, now=last_ran + sfctl_repeat.WINDOW + 1)
    check("…and a window after the last real failure it runs again, though the bot kept trying meanwhile",
          not refuse)
    sfctl_repeat.reset()
    for i in range(2):
        sfctl_repeat.note("send", args, False, now=t + i)
    sfctl_repeat.note("send", args, True, now=t + 2)
    sfctl_repeat.note("send", args, False, now=t + 3)
    check("a success clears the count", sfctl_repeat.check("send", args, now=t + 4)[0] is False)
    check("results are read as dicts or their JSON text",
          sfctl_repeat.succeeded({"success": False}) is False and sfctl_repeat.succeeded('{"success": false}') is False
          and sfctl_repeat.succeeded({"success": True}) and sfctl_repeat.succeeded("not json"))
    sfctl_repeat.reset()
    bare = {"sid": "s9", "text": "hello"}
    for i in range(5):
        sfctl_repeat.note("send", bare, False, now=t + i)
    check("a call with no tab behind it (the Telegram bridge, a person in a terminal) is never counted",
          sfctl_repeat.check("send", bare, now=t + 6)[0] is False
          and sfctl_repeat.check("send", "not a dict", now=t + 6)[0] is False)
    msg = sfctl_repeat.refusal("a2a_result", 125)
    check("the refusal says it was not run, for about how long, and not to keep retrying", msg["success"] is False
          and msg["details"]["reason"] == "repeated failure" and "a2a_result" in msg["message"]
          and msg["details"]["retry_after_s"] == 125 and "2" in msg["message"], msg)

    # ── the one reminder for an old record (no sender name) names the terminal, not "" ──
    reset()
    agent_link._put_handoff("old0000000ab", {"direction": "local", "origin_sid": "", "reply_peer": "",
                                             "depth": 1, "answered": False, "target": "Helper",
                                             "from_label": "", "to_sid": "s3", "delivered_at": 100.0})
    hid2, why = agent_link.stop_check("s3", prompt_at=200.0, now=300.0)
    check("the reminder for a record with no sender name names the terminal",
          hid2 == "old0000000ab" and agent_link.terminal_label() in why and '""' not in why and "「」" not in why, why)
    sfctl_repeat.reset()

    print()
    if FAILED:
        print(f"{len(FAILED)} failed")
        sys.exit(1)
    print("PASS")


if __name__ == "__main__":
    main()
