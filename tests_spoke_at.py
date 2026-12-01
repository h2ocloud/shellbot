#!/usr/bin/env python3
"""When a bot last spoke, and the line a tab shows after a reply that is only a marker.

Two reports from a phone, measured on real Claude Code transcripts:

  - The bots list said "42 min ago" for a bot that had said nothing for days. `last_at` was the transcript's
    mtime (and the newest hook event, and the PTY output time): Claude Code appends records with no timestamp
    (`cost-state`, `last-prompt`, `mode`, `tools-used`, `session-owner`) when a session is opened or closed, and
    ShellBot's own memory-save round (a request, a `wc -m`, the reply `[[SF:MEMORY:SAVED]]`) is a turn nobody
    asked for. Now `last_at` / the desktop's ago are the time of the bot's last real words or tool call
    (`spoke_at`, read where the status monitor already reads the conversation), and a tab with no readable
    conversation keeps the last time it was seen working.
  - A tab whose last reply was only `[[SF:MEMORY:SAVED]]` showed "Running wc -m …" (the tool line before it)
    as its latest line, as if it still ran. Now it says the last real sentence, else "Memory saved".

Demo words only. Run: .venv/bin/python tests_spoke_at.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-spoke-at-"))
os.environ["SHELLFRAME_BOTS_DIR"] = str(TMP / "bots")
os.environ["SHELLFRAME_PROMPT_LANG"] = "zh"
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")
import bridge_telegram as bt  # noqa: E402
bt._LOG_FILE = str(TMP / "shellframe_bridge.log")
import agent_link  # noqa: E402
import agent_status as ag  # noqa: E402
import main  # noqa: E402
import tab_delivery  # noqa: E402
from main import Api  # noqa: E402

main.CONFIG_FILE = TMP / "config.json"
main.CONFIG_FILE.write_text(json.dumps({"settings": {"experimental_bots": True}, "agent_roster": {}}), encoding="utf-8")
tab_delivery.screen_text = lambda api, sid, lines=60: ""
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


NOW = time.time()
DAY = 86400


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def rec(role, content, t, **extra):
    return json.dumps({"type": role, "sessionId": "x", "timestamp": iso(t),
                       "message": {"role": role, "content": content, **extra}}, ensure_ascii=False)


def text(s):
    return [{"type": "text", "text": s}]


def call(cmd, i=1):
    return [{"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": cmd}}]


def result(i=1):
    return [{"type": "tool_result", "tool_use_id": f"t{i}", "content": "ok"}]


# the records Claude Code appends with no timestamp when a session is opened, resumed or closed (measured)
META = [json.dumps(x) for x in (
    {"type": "last-prompt", "lastPrompt": "demo", "sessionId": "x"},
    {"type": "cost-state", "sessionId": "x", "totalCostUSD": 1.5, "totalDuration": 123456},
    {"type": "tools-used", "tools": ["Bash"], "sessionId": "x"},
    {"type": "mode", "mode": "normal", "sessionId": "x"},
    {"type": "session-owner", "sessionId": "x"},
    {"type": "cost-state", "sessionId": "x", "totalCostUSD": 1.5, "totalDuration": 987654})]
ASK = agent_link.MEMORY_MARK + "\nSave what is worth keeping to MEMORY.md, then reply with only [[SF:MEMORY:SAVED]]."


def transcript(name, lines, mtime=None):
    p = TMP / f"{name}.jsonl"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if mtime:
        os.utime(p, (mtime, mtime))
    return str(p)


def status(path, now=None, screen="", sid="s1", tracker=None, cmd="claude"):
    ag.resolve_transcript = lambda worker: path
    tr = tracker or ag.StatusTracker()
    return tr, tr.status_for(sid, {"cmd": cmd, "cwd": "/tmp"}, screen_tail=screen, now=now or time.time())


class Tab:
    def __init__(self, sid, cmd="claude"):
        self.sid, self._custom_label, self.cmd, self.alive = sid, "示範分頁", cmd, True
        self._tmux_name, self._recent, self.lock = None, bytearray(), threading.Lock()
        self._last_output_activity_time = 0.0


def phone_tab(tr, tab, hook=None, now=None):
    """What GET /link/bots says of one tab: the real _link_tab over the tracker's own snapshot."""
    api = Api.__new__(Api)
    api.sessions = {tab.sid: tab}
    api.bridge = api.line_bridge = None
    api._window = None
    api._status_tracker = tr
    api._hook_events = {tab.sid: hook} if hook else {}
    api._agent_blocked_for_list = lambda sid: ""
    api._ordered_sids = lambda cfg=None, preferred_order=None: [tab.sid]
    return api._link_tab(tab.sid, tab, "", {}, {}, now or time.time())


print("1. the transcript's mtime is not when the bot spoke")
T0 = NOW - 3 * DAY
p = transcript("idle", [rec("user", "整理週報", T0 - 60), rec("assistant", text("週報整理好了"), T0, stop_reason="end_turn"), *META],
               mtime=NOW - 120)
tr, st = status(p, NOW)
check("the file was touched two minutes ago (the old signal)", abs(st.get("activity_at", 0) - (NOW - 120)) < 2, st.get("activity_at"))
check("…the status says the bot spoke three days ago", abs(float(st.get("spoke_at") or 0) - T0) < 2, st.get("spoke_at"))
tab = Tab("s1")
tab._last_output_activity_time = NOW - 5          # the phone opened the tab: the screen redrew
hook = {"state": "done", "ts": NOW - 60, "since": NOW - 60, "event": "Notification", "tool": ""}
row = phone_tab(tr, tab, hook=hook, now=NOW)
check("the phone's last_at is three days ago, not the touch, not the redraw, not the idle notification",
      abs(row["last_at"] - T0) < 2 and row["activity"] in ("idle", "done"), (row["last_at"] - NOW, row["activity"]))

print("2. ShellBot's own memory round is no one speaking")
T1, T2 = NOW - 45 * 60, NOW - 42 * 60
p = transcript("memory", [rec("user", "整理週報", T0 - 60), rec("assistant", text("週報整理好了"), T0, stop_reason="end_turn"),
                          rec("user", ASK, T1), rec("assistant", call("wc -m MEMORY.md"), T1 + 20), rec("user", result(), T1 + 21),
                          rec("assistant", text("[[SF:MEMORY:SAVED]]"), T2, stop_reason="end_turn"), *META], mtime=T2 + 1)
tr, st = status(p, NOW)
check("the reply [[SF:MEMORY:SAVED]] and the tool call before it do not move it", abs(float(st.get("spoke_at") or 0) - T0) < 2,
      (st.get("spoke_at") or 0) - T0)
p = transcript("memory2", [rec("user", ASK, T1), rec("assistant", call("wc -m MEMORY.md"), T1 + 20), rec("user", result(), T1 + 21),
                           rec("assistant", text("[[SF:MEMORY:SAVED]]"), T2, stop_reason="end_turn")], mtime=T2 + 1)
tr, st = status(p, NOW)
check("a conversation that is only a memory round: nobody has spoken (0 = unknown)", not st.get("spoke_at"), st.get("spoke_at"))
T3 = NOW - 10 * 60
p = transcript("memory3", [rec("assistant", text("週報整理好了"), T0, stop_reason="end_turn"), rec("user", ASK, T1),
                           rec("assistant", text("[[SF:MEMORY:SAVED]]"), T2, stop_reason="end_turn"), rec("user", "再改一版", T3 - 30),
                           rec("assistant", text("改好了"), T3, stop_reason="end_turn")])
tr, st = status(p, NOW)
check("words after the round count again", abs(float(st.get("spoke_at") or 0) - T3) < 2, (st.get("spoke_at") or 0) - T3)
wrapped = '<pasted_content id="1">\n' + ASK + '\n</pasted_content id="1">'
p = transcript("memory4", [rec("assistant", text("週報整理好了"), T0, stop_reason="end_turn"), rec("user", wrapped, T1),
                           rec("assistant", text("[[SF:MEMORY:SAVED]]"), T2, stop_reason="end_turn")])
tr, st = status(p, NOW)
check("…also when the request went in as a paste", abs(float(st.get("spoke_at") or 0) - T0) < 2, (st.get("spoke_at") or 0) - T0)
CLOSE = "【ShellBot：這個 bot 對話要關閉了，請先寫記憶】\n請做兩件事，做完只回一行 [[SF:MEMORY:SAVED]]："
p = transcript("memory5", [rec("assistant", text("週報整理好了"), T0, stop_reason="end_turn"), rec("user", CLOSE, T1),
                           rec("assistant", call("wc -m MEMORY.md"), T1 + 20), rec("user", result(), T1 + 21),
                           rec("assistant", text("[[SF:MEMORY:SAVED]]"), T2, stop_reason="end_turn")])
tr, st = status(p, NOW)
check("the request a bot gets before its tab closes is the same kind of round (its tool call does not count)",
      abs(float(st.get("spoke_at") or 0) - T0) < 2, (st.get("spoke_at") or 0) - T0)

print("3. a tab with no readable conversation: the last time it was seen working, not its output")
tr = ag.StatusTracker()
tab = Tab("s1")
t = NOW - 3600
_, a = status(str(TMP / "none.jsonl"), t, screen="✻ Working… (3s · esc to interrupt)", tracker=tr)
for dt in (10, 20, 30):
    _, a = status(str(TMP / "none.jsonl"), t + dt, screen="╭────╮\n❯ \n╰────╯", tracker=tr)
check("no transcript file: state read off the screen", a.get("state") in ("working", "idle", "done"), a.get("state"))
tab._last_output_activity_time = NOW                  # the screen was redrawn just now
row = phone_tab(tr, tab, now=NOW)
check("last_at is when it was last working (an hour ago), not the redraw",
      t - 5 <= row["last_at"] <= t + 31 and row["activity"] != "working", (row["last_at"] - NOW, row["activity"]))
tab2 = Tab("s9", cmd="zsh")
tab2._last_output_activity_time = NOW - 300
tr2, st2 = status(str(TMP / "none.jsonl"), NOW, screen="user@host ~ % ", sid="s9", cmd="zsh")
check("a plain terminal (its real status: idle) has no bot that speaks: its status carries no spoke_at, so the desktop's ago keeps using its output",
      st2.get("state") == "idle" and "spoke_at" not in st2, (st2.get("state"), st2.get("spoke_at")))
row = phone_tab(tr2, tab2, now=NOW)
check("…and the phone says its last output: all there is (the one time a redraw can still move; docs/mobile-link.md says so)",
      abs(row["last_at"] - (NOW - 300)) < 1, row["last_at"])
row = phone_tab(ag.StatusTracker(), Tab("s8"), now=NOW)
check("an AI tab that was never seen working or speaking: 0, unknown", row["last_at"] == 0, row["last_at"])

print("4. a reply that is only a marker says something human, not the tool line before it")
call_at = NOW - 3000


def latest_of(lines, state="done"):
    p = transcript("latest", lines)
    tr, st = status(p, NOW)
    tab = Tab("s1")
    row = phone_tab(tr, tab, now=NOW)
    return st, row


st, row = latest_of([rec("user", ASK, call_at), rec("assistant", call("wc -m MEMORY.md"), call_at + 5), rec("user", result(), call_at + 6),
                     rec("assistant", text("[[SF:MEMORY:SAVED]]"), call_at + 9, stop_reason="end_turn")])
check("the status's summary (all the desktop's sidebar has when the tab has no task) is the line, not the tool before it",
      st.get("summary") == "已存好記憶" and st.get("narration") == "已存好記憶" and st.get("action", "").startswith("Running wc"), (st.get("summary"), st.get("narration")))
check("memory saved: the phone's latest line is 已存好記憶", row["latest"] == "已存好記憶", (row["latest"], row["activity"]))
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
check("…and in English", agent_link.quiet_reply_line("[[SF:MEMORY:SAVED]]") == "Memory saved", agent_link.quiet_reply_line("[[SF:MEMORY:SAVED]]"))
os.environ["SHELLFRAME_PROMPT_LANG"] = "zh"
st, row = latest_of([rec("assistant", text("週報整理好了"), call_at - 99, stop_reason="end_turn"), rec("user", ASK, call_at),
                     rec("assistant", call("wc -m MEMORY.md"), call_at + 5), rec("user", result(), call_at + 6),
                     rec("assistant", text("[[SF:MEMORY:SAVED]]"), call_at + 9, stop_reason="end_turn")])
check("an earlier real sentence in the conversation is what it last said: that shows", row["latest"] == "週報整理好了", row["latest"])
st, row = latest_of([rec("user", "整理週報", call_at), rec("assistant", call("ls"), call_at + 5), rec("user", result(), call_at + 6),
                     rec("assistant", text("[[SF:GREEN]]"), call_at + 9, stop_reason="end_turn")])
check("[[SF:GREEN]] alone, nothing said before: 完成了, not the tool", row["latest"] == "完成了", row["latest"])
st, row = latest_of([rec("user", "整理週報", call_at), rec("assistant", call("ls"), call_at + 5), rec("user", result(), call_at + 6),
                     rec("assistant", text("[[SF:WORKING]]"), call_at + 9, stop_reason="end_turn")])
check("[[SF:WORKING]] alone is no line for a settled tab (as before)", "完成" not in row["latest"] and "記憶" not in row["latest"], row["latest"])
check("a reply with words keeps its words", agent_link.quiet_reply_line("存好了\n[[SF:MEMORY:SAVED]]") == ""
      and agent_link.quiet_reply_line("") == "" and agent_link.quiet_reply_line("好了") == "")

node = shutil.which("node")
if node:
    js = ("const fs=require('fs'),vm=require('vm');const ctx={window:{},document:{readyState:'loading',addEventListener(){},"
          "documentElement:{lang:'zh'}},console,navigator:{platform:'MacIntel'}};ctx.window.document=ctx.document;vm.createContext(ctx);"
          "vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);const R=ctx.window.SFChatRules;"
          "console.log(JSON.stringify([R.preview('已存好記憶',140,{agent:true,lang:'zh'}),R.preview('完成了',140,{agent:true,lang:'zh'})]));")
    r = subprocess.run([node, "-e", js, str(HERE / "web" / "chat_rules.js")], capture_output=True, text=True, timeout=30)
    check("the desktop's own preview rule leaves those lines as they are (the sidebar and the phone agree)",
          json.loads(r.stdout or "[]") == ["已存好記憶", "完成了"], (r.stdout, r.stderr[-200:]))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
