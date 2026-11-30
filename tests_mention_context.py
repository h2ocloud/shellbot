#!/usr/bin/env python3
"""A `#name` in the person's message is explained to the agent.

Reported: in a Claude Code tab the person typed "…你找#示範系統 規劃 整理進去"; "#示範系統" is another bot in
ShellBot (the # picker put it in), the agent did not know that and searched notes and files. What the person
types goes straight into the CLI, so the hint arrives another way: the app keeps a names file
(mention_names.py) and Claude Code's UserPromptSubmit hook (`sf_agent_hook.py --mention-context`) adds one line
of context for each name in the message.

  - the matcher is web/bots.js tabMentions' rule: longest name first, "C#" and a URL's #a are none, a name that
    ends in a letter or digit does not run on into one, Chinese may, '＃' counts, Latin in any case,
    `#<machine>/<bot>` is the paired machine's bot
  - the hook prints nothing (exit 0) when it is no ShellBot tab, the prompt has no '#' (and the names file is not
    even read), the file is missing or broken, or nothing matches
  - the output is Claude Code's `hookSpecificOutput` / `additionalContext`, in the app's language, at most 5
    mentions and about 800 characters
  - the names file: entries for tabs, bots (awake, asleep) and paired machines' bots; names only; written
    atomically and only when something changed; the status monitor's tick keeps it current

Run: .venv/bin/python tests_mention_context.py
"""
import builtins
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-mention-"))
os.environ["SHELLFRAME_PROMPT_LANG"] = "zh"
sys.modules["webview"] = MagicMock()
sys.modules["bridge_telegram"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(Path(tempfile.mkdtemp(prefix="sf-log-")) / "shellframe_debug.log")

import link_bots  # noqa: E402
import main  # noqa: E402
import mention_names  # noqa: E402
import sf_agent_hook as hook  # noqa: E402
from main import Api  # noqa: E402

main.CONFIG_FILE = TMP / "cfg" / "config.json"
main.CONFIG_FILE.parent.mkdir()

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def bot(name, sid="s258", state="awake", also=(), cli="Claude Code", target=None):
    return {"kind": "bot", "name": name, "names": [name, *also], "sid": sid if state == "awake" else "",
            "state": state, "cli": cli if state == "awake" else "", "target": target or name}


def tab(name, sid, cli="Codex"):
    return {"kind": "tab", "name": name, "names": [name], "sid": sid, "state": "tab", "cli": cli, "target": name}


def peer(machine, role, label=None, state="awake"):
    label = label or role
    return {"kind": "peer", "name": f"{machine}/{label}", "names": [f"{machine}/{role}", f"{machine}/{label}"], "sid": "",
            "state": state, "cli": "", "target": f"{machine}/{role}"}


def found(text, entries):
    return [(t, e["name"]) for t, e in hook.find_mentions(text, entries)]


print("1. the matcher (web/bots.js tabMentions' rule)")
E = [bot("主控"), bot("主控台", sid="s2"), tab("C", "s3"), tab("a", "s4"), tab("sf dev", "s5"), tab("sf devtools", "s6"),
     bot("示範系統", sid="s7"), tab("Notes", "s8"), peer("desk", "研究", "研究助理")]
check("a bot named in a Chinese sentence", found("…你找#示範系統 規劃 整理進去", E) == [("#示範系統", "示範系統")])
check("the longest name wins: #主控台 is not #主控 + 台", found("交給 #主控台 吧", E) == [("#主控台", "主控台")])
check("…and #主控 alone is #主控", found("交給 #主控 吧", E) == [("#主控", "主控")])
check("Chinese may run on: #主控收到", found("#主控收到，謝謝", E) == [("#主控", "主控")])
check("C# is no mention", found("we write C# daily", E) == [])
check("a URL's fragment is none", found("see https://x.test/#a and http://y.test/p?q=1#a", E) == [])
check("a '#' after a word, digit or slash is none", found("abc#a x1#a /#a", E) == [])
check("a name ending in a letter does not run on: #sf devtools is not #sf dev",
      found("ask #sf devtools now", E) == [("#sf devtools", "sf devtools")])
check("…while #sf dev followed by a space is #sf dev", found("ask #sf dev now", E) == [("#sf dev", "sf dev")])
check("…and #sf devx is neither", found("ask #sf devx", E) == [])
check("＃ (full width) counts", found("找＃示範系統", E) == [("#示範系統", "示範系統")])
check("Latin in any case, shown as typed", found("see #NOTES please", E) == [("#NOTES", "Notes")])
check("#machine/bot is the paired machine's bot", found("問 #desk/研究 吧", E) == [("#desk/研究", "desk/研究助理")])
check("…by its other name too", found("問 #desk/研究助理 吧", E) == [("#desk/研究助理", "desk/研究助理")])
check("a local tab with the machine's name is not read for #machine/bot",
      found("問 #desk/研究", E + [tab("desk", "s9")]) == [("#desk/研究", "desk/研究助理")])
check("two names in one message, in order, each entry once",
      found("#示範系統 和 #Notes，再 #示範系統", E) == [("#示範系統", "示範系統"), ("#Notes", "Notes")])
check("a number sign with nothing after it is none", found("# 標題\n## 二", E) == [])
check("a bot's other names reach it", found("找 #舊名", [bot("新名", also=["舊名"])]) == [("#舊名", "新名")])
check("at most 5 mentions", len(hook.find_mentions(" ".join(f"#n{i}x" for i in range(9)),
                                                   [tab(f"n{i}x", f"s{i}") for i in range(9)])) == 5)

print("2. the hook, in process")
names_file = TMP / "names.json"
doc = {"v": 1, "lang": "zh", "entries": [bot("示範系統", sid="s258"), bot("示範秘書長", state="asleep"), tab("sf dev", "s5"),
                                         peer("desk", "研究", "研究助理"), bot("外部", state="external")]}
names_file.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
hook.NAMES_FILE = str(names_file)


def run(prompt, sid="s1", raw=None):
    """What the hook prints for this prompt, in process."""
    if sid is None:
        os.environ.pop("SF_SID", None)
    else:
        os.environ["SF_SID"] = sid
    old = sys.stdin
    sys.stdin = io.StringIO(raw if raw is not None else json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": prompt}))
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            hook.mention_context()
    except Exception:
        out.write("<raised>")
    finally:
        sys.stdin = old
        os.environ.pop("SF_SID", None)
    return out.getvalue()


ctx = lambda out: json.loads(out)["hookSpecificOutput"]["additionalContext"]   # noqa: E731
out = run("…你找#示範系統 規劃 整理進去")
check("Claude Code's shape: hookSpecificOutput.hookEventName UserPromptSubmit + additionalContext",
      json.loads(out) == {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": ctx(out)}}, out)
check("a bot awake: where it is, what it runs, how to look and how to hand off", ctx(out) == (
    '這則訊息裡的 #示範系統 是這台 ShellBot 的 bot（分頁 s258，Claude Code，醒著）：看它 sfctl state s258；'
    '交辦 sfctl a2a-send 示範系統 "…"（要回報用 a2a-handoff）。'), ctx(out))
c = ctx(run("叫 #示範秘書長 來"))
check("a bot asleep: resting, a2a-send wakes it", "休息中" in c and 'sfctl a2a-send 示範秘書長 "…"' in c and "叫醒" in c
      and "sfctl state" not in c, c)
c = ctx(run("看一下 #sf dev"))
check("a plain tab: its sid, sfctl state and sfctl send",
      "#sf dev" in c and "另一個分頁（s5，Codex）" in c and "sfctl state s5" in c and 'sfctl send s5 "…"' in c, c)
c = ctx(run("問 #desk/研究 吧"))
check("a paired machine's bot: a2a-send machine/name", "#desk/研究" in c and "（desk）" in c and "醒著" in c
      and 'sfctl a2a-send desk/研究 "…"' in c, c)
check("an external bot is said to be external", "外部 bot" in ctx(run("#外部 你好")))
c = ctx(run("#示範系統 #示範秘書長 #sf dev"))
check("one line per mention", len(c.splitlines()) == 3, c)
doc_en = dict(doc, lang="en")
names_file.write_text(json.dumps(doc_en, ensure_ascii=False), encoding="utf-8")
c = ctx(run("ask #示範系統 and #示範秘書長 and #desk/研究"))
check("English when the app's language is English", c.splitlines()[0].startswith("#示範系統 in this message is a bot in this ShellBot (tab s258, Claude Code, awake)")
      and "resting" in c.splitlines()[1] and "paired computer desk" in c.splitlines()[2], c)
names_file.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

many = {"v": 1, "lang": "zh", "entries": [tab(f"分頁{i}", f"s{i + 10}") for i in range(9)]}
names_file.write_text(json.dumps(many, ensure_ascii=False), encoding="utf-8")
c = ctx(run(" ".join(f"#分頁{i}" for i in range(9))))
check("at most 5 mentions answered", len(c.splitlines()) == 5, c)
long_names = {"v": 1, "lang": "zh", "entries": [bot("甲" * 60, sid="s1" + str(i), also=[], target="乙" * 60) for i in range(5)]}
for i, e in enumerate(long_names["entries"]):
    e["names"] = [f"長{i}" + "名" * 3]
    e["name"] = f"長{i}" + "名" * 3
names_file.write_text(json.dumps(long_names, ensure_ascii=False), encoding="utf-8")
c = ctx(run(" ".join(f"#長{i}名名名" for i in range(5))))
check("the whole context stays within about 800 characters", 0 < len(c) <= hook.CONTEXT_MAX, len(c))
check("…cutting whole lines, not mid-line", all(l.endswith("。") for l in c.splitlines()), c[-60:])
names_file.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
check("a tab's own name is not explained to itself",
      run("#示範系統", sid="s258") == "" and run("#示範系統", sid="s1") != "")
check("not a ShellBot tab (no SF_SID): nothing", run("#示範系統", sid=None) == "")
check("nothing matches: nothing", run("#沒有這個") == "")
check("a name with a space is quoted as a shell word", hook._arg("a b") == '"a b"' and hook._arg("示範系統") == "示範系統")
reads = []
real_open = builtins.open


def spy(file, *a, **k):
    reads.append(str(file))
    return real_open(file, *a, **k)


with patch.object(builtins, "open", spy):
    nothing = run("沒有井字號的訊息")
    names_reads = [r for r in reads if r == str(names_file)]
    full = run("全形＃示範系統")
check("no '#' in the prompt: no output and the names file is not read", nothing == "" and names_reads == [], reads)
check("…while a full-width '＃' does read it", full != "" and str(names_file) in reads, full)
check("a prompt that is not text, or no JSON at all: nothing", run("", raw='{"prompt": 5}') == "" and run("", raw="not json") == "")
hook.NAMES_FILE = str(TMP / "missing.json")
check("the names file is missing: nothing (the main wrapper swallows the error)", run("#示範系統") in ("", "<raised>"))

print("3. the hook as Claude Code runs it (a subprocess, stdin JSON)")
home = TMP / "home"
state = home / ".local" / "state" / "shellframe"
state.mkdir(parents=True)


class Ran:
    def __init__(self, p):
        self.returncode, self.stdout, self.stderr = p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def sub(prompt, sid="s1", raw=None, args=("--mention-context",)):
    """As Claude Code runs it: UTF-8 bytes in, no PYTHONUTF8 (on Windows Python would read the console's code page),
    the home folder by HOME and by USERPROFILE (what Python's ~ means on Windows)."""
    env = {k: v for k, v in os.environ.items() if k not in ("SF_SID", "PYTHONUTF8", "PYTHONIOENCODING")}
    env.update(HOME=str(home), USERPROFILE=str(home))
    if sid:
        env["SF_SID"] = sid
    data = raw if raw is not None else json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": prompt,
                                                    "session_id": "x", "cwd": "/tmp"}, ensure_ascii=False)
    return Ran(subprocess.run([sys.executable, str(HERE / "sf_agent_hook.py"), *args], input=data.encode("utf-8"),
                              capture_output=True, timeout=15, env=env))


p = sub("找 #示範系統")
check("no names file yet: exit 0, no output, no error", p.returncode == 0 and p.stdout == "" and p.stderr == "", (p.returncode, p.stderr[-200:]))
(state / "mention_names.json").write_text("{ not json", encoding="utf-8")
p = sub("找 #示範系統")
check("a broken names file: exit 0, no output", p.returncode == 0 and p.stdout == "", (p.returncode, p.stdout, p.stderr[-200:]))
(state / "mention_names.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
p = sub("…你找#示範系統 規劃 整理進去")
check("exit 0 and Claude Code's JSON on stdout", p.returncode == 0 and "分頁 s258" in ctx(p.stdout), (p.stdout, p.stderr[-200:]))
check("…the JSON is plain ASCII (any code page reads it right)", p.stdout.isascii(), p.stdout[:80])
check("no SF_SID: exit 0, no output", (lambda q: q.returncode == 0 and q.stdout == "")(sub("找 #示範系統", sid=None)))
check("no '#': exit 0, no output", (lambda q: q.returncode == 0 and q.stdout == "")(sub("沒有")))
check("stdin that is not JSON: exit 0, no output", (lambda q: q.returncode == 0 and q.stdout == "")(sub("", raw="oops")))
check("the status entry (no flag) still just records the event and prints nothing",
      (lambda q: q.returncode == 0 and q.stdout == "")(sub("找 #示範系統", args=())))
importlib_hook = subprocess.run([sys.executable, "-c", "import sf_agent_hook as h; print(h.NAMES_FILE)"], cwd=str(HERE),
                                capture_output=True, text=True, env=dict(os.environ, HOME=str(home), USERPROFILE=str(home))).stdout.strip()
check("the hook's default path is the app's default state folder (HOME/.local/state/shellframe/mention_names.json)",
      importlib_hook == str(state / mention_names.FILE_NAME), importlib_hook)

print("4. the names file")
tabs = [{"sid": "s1", "label": "示範系統", "cli": "Claude Code", "role": "示範系統"},
        {"sid": "s2", "label": "sf dev", "cli": "Codex", "role": ""},
        {"sid": "s3", "label": "zsh 1", "cli": "", "role": ""}]
roster = [{"role": "示範系統", "label": "示範系統", "former_names": ["舊系統"], "state": "awake"},
          {"role": "示範秘書長", "label": "秘書", "former_names": [], "state": "asleep"},
          {"role": "外部", "label": "外部", "former_names": [], "state": "external"}]
peers = [{"addr": "desk", "role": "研究", "label": "研究助理", "former_names": [], "state": "asleep"}]
d = mention_names.build(tabs, roster, peers, lang="zh")
E4 = d["entries"]
by = lambda n: next(e for e in E4 if e["name"] == n)   # noqa: E731
check("an awake bot: its sid, its CLI, every name it answers to", by("示範系統")["state"] == "awake" and by("示範系統")["sid"] == "s1"
      and by("示範系統")["cli"] == "Claude Code" and set(by("示範系統")["names"]) == {"示範系統", "舊系統"}, by("示範系統"))
check("an asleep bot: no sid, its label and its roster name", by("秘書")["state"] == "asleep" and by("秘書")["sid"] == ""
      and by("秘書")["names"] == ["秘書", "示範秘書長"] and by("秘書")["target"] == "示範秘書長", by("秘書"))
check("an external bot", by("外部")["state"] == "external")
check("a plain tab and a terminal", by("sf dev")["kind"] == "tab" and by("zsh 1")["cli"] == "" and by("zsh 1")["sid"] == "s3")
check("a bot's tab is listed once (as the bot)", sum("s1" == e["sid"] for e in E4) == 1)
check("a paired machine's bot is named machine/name", by("desk/研究助理")["kind"] == "peer" and by("desk/研究助理")["names"] == [
    "desk/研究", "desk/研究助理"] and by("desk/研究助理")["target"] == "desk/研究" and by("desk/研究助理")["state"] == "asleep")
check("the language is kept (the hook has no way to ask)", d["lang"] == "zh" and mention_names.build([], [], [], lang="fr")["lang"] == "en")
blob = json.dumps(d, ensure_ascii=False)
check("names only: nothing like a path, token or task text", "/Users" not in blob and "token" not in blob.lower()
      and set(k for e in E4 for k in e) <= {"kind", "name", "names", "sid", "state", "cli", "target"})
check("a tab without a label or a sid is left out", mention_names.build([{"sid": "s9", "label": "", "role": ""},
                                                                        {"sid": "", "label": "x", "role": ""}], [], [])["entries"] == [])
target = TMP / "out" / "mention_names.json"
check("first write creates the folder and the file", mention_names.write(d, target) is True and target.exists())
check("…as JSON the hook reads", json.loads(target.read_text(encoding="utf-8")) == d)
check("no temp file is left", [p_.name for p_ in target.parent.iterdir()] == ["mention_names.json"])
ino, mt = target.stat().st_ino, target.stat().st_mtime_ns
time.sleep(0.02)
check("the same content is not written again (same file, same time)", mention_names.write(json.loads(json.dumps(d)), target) is False
      and target.stat().st_ino == ino and target.stat().st_mtime_ns == mt)
d2 = mention_names.build(tabs + [{"sid": "s4", "label": "新分頁", "cli": "", "role": ""}], roster, peers, lang="zh")
check("a change is written, atomically (a new file replaces it)", mention_names.write(d2, target) is True
      and json.loads(target.read_text(encoding="utf-8")) == d2 and target.stat().st_ino != ino)
blocker = TMP / "a-file"                     # a folder that cannot be made on any system: its parent is a file
blocker.write_text("x", encoding="utf-8")       # ("/proc/nope" is writable on Windows: it became C:\\proc\\nope there)
check("a write that cannot happen does not raise", mention_names.write(d, blocker / "nope" / "x.json") is False
      and blocker.read_text(encoding="utf-8") == "x")
check("under a test the file goes to the test's own state folder, never the real one",
      str(mention_names.names_path()).startswith(str(main.sf_config.config_dir())) and "/.local/state/" not in str(mention_names.names_path()))

print("5. the status monitor's tick")


class Tab:
    def __init__(self, label, cmd, alive=True):
        self._custom_label, self.cmd, self.alive = label, cmd, alive


class FakeLink:
    def peers(self):
        return {"p1": {"name": "desk", "mode": "duplex", "host": "h", "port": 1}}

    def frame_name(self):
        return "mine"


cfg = {"settings": {"experimental_bots": True},
       "agent_roster": {"示範系統": {"label": "示範系統", "cmd": "claude", "responsibility": "x", "bot": {"memory": True}},
                        "示範秘書長": {"label": "示範秘書長", "cmd": "claude", "responsibility": "y", "bot": {"memory": True},
                                  "former_names": ["秘書"]},
                        "老研究員": {"label": "老研究員", "cmd": "codex", "responsibility": "z"}},
       "bots_sessions": {"s1": {"bot": "示範系統"}}}
main.CONFIG_FILE.write_text(json.dumps(cfg), encoding="utf-8")
api = Api.__new__(Api)
api.sessions = {"s1": Tab("示範系統", "claude"), "s2": Tab("sf dev", "codex --yolo"), "s3": Tab("", "claude"),
                "s4": Tab("沒活著", "claude", alive=False), "s5": Tab("終端", "zsh")}
pb = link_bots.PeerBots(lambda: FakeLink())
pb._kept["p1"] = {"rev": "", "ok_at": 0.0, "asked_at": 0.0, "next_at": 0.0, "busy": False,
                  "data": link_bots.compact({"enabled": True, "bots": [
                      {"role": "研究", "label": "研究助理", "state": "awake"}, {"role": "外面", "state": "external"}]})}
api._peer_bots = pb
check("PeerBots.names: the kept bots, awake and asleep only, with the machine's address and no network",
      pb.names() == [{"addr": "desk", "role": "研究", "label": "研究助理", "former_names": [], "state": "awake"}], pb.names())
tabs_, roster_, peers_ = api._mention_sources()
check("the live tabs with a label (not a dead one, not an unnamed one), their CLI as a person says it",
      [(t["sid"], t["cli"], t["role"]) for t in tabs_] == [("s1", "Claude Code", "示範系統"), ("s2", "Codex", ""), ("s5", "", "")], tabs_)
check("the roster's bots (not a role that is no bot), awake or asleep", {(r["role"], r["state"]) for r in roster_} == {
    ("示範系統", "awake"), ("示範秘書長", "asleep")} and peers_ and peers_[0]["addr"] == "desk", roster_)
api._mention_names_at = 0.0
api._mention_names_tick(1000.0)
f = mention_names.names_path()
check("the tick writes the file", f.exists() and json.loads(f.read_text(encoding="utf-8"))["lang"] == "zh")
names = {n for e in json.loads(f.read_text(encoding="utf-8"))["entries"] for n in e["names"]}
check("…with the tab, the bots, their former names and the peer", {"sf dev", "示範系統", "示範秘書長", "秘書", "desk/研究助理"} <= names, names)
mt = f.stat().st_mtime_ns
time.sleep(0.02)
api._mention_names_tick(1003.0)
check("a tick within 5 seconds of the last does nothing", f.stat().st_mtime_ns == mt)
api._mention_names_tick(1006.0)
check("a tick with nothing changed does not rewrite the file", f.stat().st_mtime_ns == mt)
api.sessions["s6"] = Tab("新來的", "claude")
api._mention_names_tick(1012.0)
check("a new tab is in the file at the next tick", "新來的" in f.read_text(encoding="utf-8"))
cfg["settings"]["experimental_bots"] = False
main.CONFIG_FILE.write_text(json.dumps(cfg), encoding="utf-8")
api._mention_names_tick(1020.0)
txt = f.read_text(encoding="utf-8")
check("with bots off only tabs are named (no roster, no paired machine's bots)", "示範秘書長" not in txt and "desk/" not in txt and "sf dev" in txt)
bad = Api.__new__(Api)
bad.sessions = None
try:
    bad._mention_names_tick(2000.0)
    check("a tick that fails never raises", True)
except Exception as e:
    check("a tick that fails never raises", False, e)

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
