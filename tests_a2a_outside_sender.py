"""A message sent from outside any tab is never taken for a tab.

The app is started (or restarted) from a tab, so its own environment can carry that tab's SF_SID.
A sender that gave none used to be read as that tab: a message to it was refused as "to itself",
and a message to any other tab carried its name.
"""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ["SHELLFRAME_TESTS"] = "1"
os.environ["SHELLFRAME_PROMPT_LANG"] = "zh"
os.environ.setdefault("SHELLFRAME_TEST_ROOT", tempfile.mkdtemp(prefix="sf-a2a-outside-"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import a2a_host  # noqa: E402
import agent_link  # noqa: E402
import main  # noqa: E402

FAILED = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f"\n         {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


TMP = Path(tempfile.mkdtemp(prefix="sf-a2a-outside-state-"))
agent_link.STATE_DIR = TMP
agent_link.LOG_FILE = TMP / "agent_link.json"


class Session:
    def __init__(self, label):
        self._custom_label = label


class Api:
    roster = {"Helper": {"label": "Helper"}, "Writer": {"label": "Writer"}}

    def __init__(self):
        self.sessions = {"s1": Session("Writer"), "s3": Session("Helper")}
        self.sent = []

    def _resolve_agent_role(self, role, roster):
        return (role, roster[role]) if role in roster else ("", None)

    def _find_session_by_label(self, label):
        for sid, s in self.sessions.items():
            if s._custom_label == label:
                return sid, s
        return None, None

    def _bots_external_target(self, role):
        return None


def send(env_sid, from_sid, target):
    """One a2a-send through the app's handler, with the app's own environment carrying `env_sid`."""
    agent_link._recent.clear()
    agent_link._inbound_depth.clear()
    agent_link._fingerprints.clear()
    api = Api()

    def typed(ctx, sid, text):
        api.sent.append((sid, text))
        return {"success": True}

    with patch.dict(os.environ, {"SF_SID": env_sid}), \
            patch.object(a2a_host, "_enabled", lambda _api: True), \
            patch.object(a2a_host._Ctx, "roster", lambda ctx: api.roster), \
            patch.object(a2a_host._Ctx, "send", typed):
        res = a2a_host.handle(api, "a2a_send", {"target": target, "text": "the nightly run failed",
                                               "from_sid": from_sid})
    return res, api.sent, (agent_link.history(1) or [{}])[-1]


def test_outside_sender():
    unnamed = agent_link.terminal_label()
    check("the name of a sender with no tab says it is unnamed", "未具名" in unnamed, unnamed)

    res, sent, log = send("s1", "", "Writer")        # the tab the app was started from
    check("outside a tab, to the tab the app was started from: delivered, not refused as itself",
          res["success"] and [s for s, _ in sent] == ["s1"], res)
    check("…named as out of a tab, not as that tab",
          bool(sent) and f"「{unnamed}」" in sent[-1][1] and "「Writer」" not in sent[-1][1], sent)

    res, sent, log = send("s1", "", "Helper")
    check("outside a tab, to another tab: delivered under the out-of-tab name",
          res["success"] and bool(sent) and f"「{unnamed}」" in sent[-1][1] and "「Writer」" not in sent[-1][1], sent)
    check("…and the audit record names no tab", log.get("from_sid") == "" and log.get("from_label") == unnamed, log)


def test_unchanged():
    res, sent, log = send("s3", "s1", "Helper")
    check("a send from a tab is still from that tab, whatever the app's environment holds",
          res["success"] and "「Writer」" in sent[-1][1] and log.get("from_sid") == "s1", (res, log))
    res, sent, _ = send("", "s1", "Writer")
    check("…and a tab still cannot message itself", not res["success"] and not sent, res)
    res, sent, log = send("s1", "nightly-job", "Helper")
    check("a sender id that is not a tab (a scheduled job naming itself) is still accepted, under that name",
          res["success"] and "「nightly-job」" in sent[-1][1] and log.get("from_sid") == "nightly-job", (res, log))


class Stop(Exception):
    pass


def test_app_start_drops_its_sid():
    seen = {}

    def first_step(*_args):
        seen.update(os.environ)
        raise Stop

    with patch.dict(os.environ, {"SF_SID": "s1", "SF_OTHER": "kept"}), \
            patch.object(main.sf_trail, "start", lambda *_a: None), \
            patch.object(main.sf_config, "mark_app_process", first_step):
        try:
            main.main()
        except Stop:
            pass
    check("the app drops SF_SID from its own environment as it starts", bool(seen) and "SF_SID" not in seen,
          seen.get("SF_SID"))
    check("…and only that", seen.get("SF_OTHER") == "kept" and seen.get("SHELLFRAME_TESTS") == "1")


if __name__ == "__main__":
    test_outside_sender()
    test_unchanged()
    test_app_start_drops_its_sid()
    print()
    if FAILED:
        print(f"{len(FAILED)} failed")
        sys.exit(1)
    print("PASS")
