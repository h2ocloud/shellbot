#!/usr/bin/env python3
"""`sfctl relaunch <tab> [--if-idle]`: a tab's CLI restarted on its updated version, the same
conversation resumed, and with --if-idle only while the tab is free.

Asked for a rolling update of every tab to a new Claude Code without cutting any conversation.
The restart itself (relaunch_session, the sidebar's ⟳) already resumed the conversation; what was
missing was a way to run it from sfctl that refuses a tab that is not free at that very moment.
  - --if-idle: a turn, a question, a draft, a Telegram turn or a model switch → refused with the
    reason, nothing restarted; a free tab → restarted
  - without it: restarted as before (the person asked for it)
  - the answer carries the id it resumed, so a script can check it is the same conversation
  - a bot's or tab's name works as for close and send
  - sfctl has the command, and a face's right-click offers "Restart (keep conversation)"

Run: .venv/bin/python tests_relaunch_if_idle.py
"""
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-relaunch-"))
os.environ["SHELLFRAME_BOTS_DIR"] = str(TMP / "bots")
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")

import api_remote  # noqa: E402
import relaunch_guard  # noqa: E402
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


CSID = "0b1c2d3e-0000-4000-8000-000000000001"
remote = api_remote.RemoteApiMixin.__new__(api_remote.RemoteApiMixin)
remote.sessions = {"s7": object()}
relaunched = []
remote.relaunch_session = lambda sid: (relaunched.append(sid), json.dumps(
    {"success": True, "sid": sid, "provider": "claude", "resumed": CSID, "message": "已重啟"}))[1]
remote._sid_for = lambda name: ("s7", "") if name == "研究" else ("", f"no tab {name}")
busy = {"s7": "working"}
real_reason = tab_delivery.busy_reason
tab_delivery.busy_reason = lambda api, sid: busy.get(sid, "")
run = lambda args: api_remote.RemoteApiMixin._execute_sfctl(remote, "relaunch", args)

print("--if-idle")
for why in ("working", "decision", "draft", "telegram", "model"):
    busy["s7"] = why
    out = run({"sid": "s7", "if_idle": True})
    check(f"not free ({why}): refused with the reason, nothing restarted",
          out.get("success") is False and out.get("code") == "busy" and out.get("reason") == why and not relaunched,
          (out, relaunched))
busy["s7"] = ""
out = run({"sid": "s7", "if_idle": True})
check("free: restarted", out.get("success") and relaunched == ["s7"], (out, relaunched))
check("…and the answer carries the id it resumed", (out.get("details") or {}).get("resumed") == CSID, out)

print("without --if-idle")
busy["s7"] = "working"
relaunched.clear()
out = run({"sid": "s7"})
check("restarted as before, busy or not (the person asked)", out.get("success") and relaunched == ["s7"], out)

print("names")
relaunched.clear()
busy["s7"] = ""
out = run({"sid": "研究", "if_idle": True})
check("a bot's or tab's name works", out.get("success") and relaunched == ["s7"], (out, relaunched))
tab_delivery.busy_reason = real_reason

print("--if-idle and work still running in the background (#557)")
# A tab that finished its turn but still runs a background shell or a subagent is not free: the relaunch ends the
# CLI and that work with it (12/24: two background test runs cut). Footers as Claude Code 2.1.358 draws them, idle.
RULE = "─" * 60
FOOT = "\n".join(["⏺ done.", "", "✻ Churned for 1m 8s · done 4:50 PM · 1 shell still running", "", RULE, "❯ ", RULE,
                  "  ⏵⏵ bypass permissions on · {} · ← 2 agents · ↓ to manage"])
FREE = "\n".join(["⏺ done.", "", RULE, "❯ ", RULE, "  ⏵⏵ bypass permissions on (shift+tab to cycle) · ← 2 agents"])


class Tab:
    def __init__(self, cmd):
        self.cmd, self.alive = cmd, True


class Tracker:
    def __init__(self, paths):
        self.paths = paths

    def transcript_path(self, sid):
        return self.paths.get(sid)


screens = {}
real_visible = tab_delivery.visible_text
tab_delivery.visible_text = lambda api, sid: screens.get(sid, "")
remote.sessions = {"s7": Tab("claude --model opus"), "s8": Tab("codex")}
remote._sid_for = lambda name: (name, "") if name in remote.sessions else ("", f"no tab {name}")
proj = TMP / "proj"
(proj / "conv" / "subagents").mkdir(parents=True)
transcript = proj / "conv.jsonl"
transcript.write_text("{}\n", encoding="utf-8")
remote._status_tracker = Tracker({"s7": str(transcript)})


def subagent(aid, finished=False):
    (proj / "conv" / "subagents" / f"agent-{aid}.meta.json").write_text(
        json.dumps({"agentType": "general-purpose", "description": "run the suite", **({"finished": True} if finished else {})}),
        encoding="utf-8")
    (proj / "conv" / "subagents" / f"agent-{aid}.jsonl").write_text("{}\n", encoding="utf-8")


# A Monitor is a background task too (the reviewer's own tab, 2.1.358: "· 1 monitor · esc to interrupt"); with a
# shell they are listed together, in either order.
for footer, n in (("1 shell", 1), ("2 shells", 2), ("5 background tasks", 5), ("1 monitor", 1), ("2 monitors", 2),
                  ("1 shell, 1 monitor", 2), ("1 monitor, 2 shells", 3)):
    relaunched.clear()
    screens["s7"] = FOOT.format(footer)
    out = run({"sid": "s7", "if_idle": True})
    check(f"'{footer}' in the footer: refused as busy (background, {n}), nothing restarted",
          out.get("success") is False and out.get("code") == "busy" and out.get("reason") == "background"
          and (out.get("background") or {}).get("tasks") == n and not relaunched, (out, relaunched))
check("…and the answer says what runs (background tasks) and that --force restarts anyway",
      "--force" in out.get("message", "") and "3" in out.get("message", "") and "背景工作" in out.get("message", ""),
      out.get("message"))
check("…and that --force cuts that work, only when the tab's owner or the person says so (a bot refused should not just add it)",
      "中斷" in out.get("message", "") and "分頁主人或使用者" in out.get("message", ""), out.get("message"))
order = []
real_bg = relaunch_guard.background
relaunch_guard.background = lambda api, sid, now=None: (order.append("background"), real_bg(api, sid, now))[1]
tab_delivery.busy_reason = lambda api, sid: (order.append("turn/draft"), "")[1]
screens["s7"] = FREE
relaunched.clear()
out = run({"sid": "s7", "if_idle": True})
check("the background read (a screen capture, up to seconds) comes first: the turn / draft check is the last look",
      order == ["background", "turn/draft"] and relaunched == ["s7"], (order, out))
relaunch_guard.background = real_bg
tab_delivery.busy_reason = lambda api, sid: busy.get(sid, "")
relaunched.clear()
out = run({"sid": "s7", "if_idle": True, "force": True})
check("--force: restarted though a shell still runs", out.get("success") and relaunched == ["s7"], (out, relaunched))
busy["s7"] = "working"
tab_delivery.busy_reason = lambda api, sid: busy.get(sid, "")
relaunched.clear()
out = run({"sid": "s7", "if_idle": True, "force": True})
check("--force skips only the background check: a running turn still refuses",
      out.get("success") is False and out.get("reason") == "working" and not relaunched, (out, relaunched))
tab_delivery.busy_reason = real_reason
busy["s7"] = ""
tab_delivery.busy_reason = lambda api, sid: busy.get(sid, "")

screens["s7"] = FREE
relaunched.clear()
out = run({"sid": "s7", "if_idle": True})
check("'← 2 agents' is a view switch, not work: a free tab is restarted", out.get("success") and relaunched == ["s7"], (out, relaunched))
screens["s7"] = "\n".join(["⏺ I ran it · 3 shells in the old setup", "", RULE, "❯ ", RULE, "  ⏵⏵ bypass permissions on"])
relaunched.clear()
out = run({"sid": "s7", "if_idle": True})
check("words in the conversation above the input box do not count", out.get("success") and relaunched == ["s7"], (out, relaunched))

screens["s7"] = FREE
subagent("a1")
relaunched.clear()
out = run({"sid": "s7", "if_idle": True})
check("a subagent still running (unfinished, written lately): refused as busy (background)",
      out.get("success") is False and out.get("reason") == "background"
      and (out.get("background") or {}).get("subagents") == 1 and not relaunched, (out, relaunched))
old = time.time() - 1800
for f in (proj / "conv" / "subagents").iterdir():
    os.utime(f, (old, old))
relaunched.clear()
out = run({"sid": "s7", "if_idle": True})
check("…a quiet one too (30 minutes: a subagent waiting on a long test is quiet that long)",
      out.get("reason") == "background" and not relaunched, (out, relaunched))
subagent("a1", finished=True)
relaunched.clear()
out = run({"sid": "s7", "if_idle": True})
check("a finished subagent does not count: restarted", out.get("success") and relaunched == ["s7"], (out, relaunched))
very_old = time.time() - 7 * 3600
subagent("a2")
for f in (proj / "conv" / "subagents").glob("agent-a2*"):
    os.utime(f, (very_old, very_old))
relaunched.clear()
out = run({"sid": "s7", "if_idle": True})
check("an unfinished one silent for 7 hours (a leftover of an ended conversation) does not count",
      out.get("success") and relaunched == ["s7"], (out, relaunched))

screens["s8"] = FOOT.format("1 shell")
relaunched.clear()
out = run({"sid": "s8", "if_idle": True})
check("a tab that is not Claude Code: its footer is not read (the other checks still apply)",
      out.get("success") and relaunched == ["s8"], (out, relaunched))
screens["s7"] = FOOT.format("1 shell")
relaunched.clear()
out = run({"sid": "s7"})
check("without --if-idle: restarted as before (the person asked)", out.get("success") and relaunched == ["s7"], (out, relaunched))
tab_delivery.busy_reason = real_reason
tab_delivery.visible_text = real_visible

print("the ways in")
sfctl = (HERE / "sfctl.py").read_text(encoding="utf-8")
check("sfctl relaunch <tab> --if-idle [--force]", 'add_parser("relaunch"' in sfctl and '"--if-idle"' in sfctl
      and '"--force"' in sfctl
      and '_rpc("relaunch", {"sid": args.sid, "if_idle": bool(args.if_idle), "force": bool(args.force)}' in sfctl)
bots_js = (HERE / "web" / "bots.js").read_text(encoding="utf-8")
check("a face's right-click offers 'Restart (keep conversation)', through the sidebar's confirm",
      'data-act="relaunch"' in bots_js and "host().confirmRelaunchTab(sid)" in bots_js
      and re.search(r"window\.__sfHost = \{[^;]{0,400}?\bconfirmRelaunchTab[,\s}]",
                    (HERE / "web" / "index.html").read_text(encoding="utf-8")) is not None)
accounts = (HERE / "api_accounts.py").read_text(encoding="utf-8")
check("relaunch_session reports the id it resumed", '"resumed": m.group(1) if m else ""' in accounts)

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
