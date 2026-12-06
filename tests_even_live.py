#!/usr/bin/env python3
"""The Even endpoint's live-tab backend (even_live.py) against a fake app: no real tab, no real RPC.

A FakeApp plays the running ShellBot: `list`, `send`, `conversation`, `bots_wake` over a fake clock (`sleep`
advances it), so a turn that takes 40 s costs nothing. Demo bot names only. Run: .venv/bin/python tests_even_live.py
"""
import io
import contextlib
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SHELLFRAME_EVEN_TOKEN_BACKEND"] = "file"

import even_agent as EA  # noqa: E402
import even_cli  # noqa: E402
import even_live as L  # noqa: E402
import even_store as ES  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def bot(label, job=""):
    return {"label": label, "responsibility": job, "bot": {"avatar": {}}}


CFG = {"agent_roster": {"Alpha": bot("Alpha Bot"), "Beta": bot("Beta"), "Gamma": bot("Gamma"),
                        "M4Staff": bot("M4 Staff"), "Alps": bot("Alps Bot"), "Far": {"label": "Far", "bot": {"external": {"kind": "webhook"}}}},
       "bots_sessions": {"s1": {"bot": "Alpha"}, "s2": {"bot": "Alpha"}, "s3": {"bot": "Beta"}, "s9": {"bot": "M4Staff"}}}


class FakeApp:
    """The app as the RPC sees it, on a fake clock."""

    def __init__(self):
        self.t = 5000.0
        self.tabs = {}
        self.sent, self.cmds = [], []
        self.queue_next = self.send_fail = self.down = self.wake_unknown = False
        self.reply_delay = 3.0
        self.reply = lambda text: "Reply: " + text.split("\n")[0]
        self.next_sid = 20
        for sid, pos, label in (("s1", 1, "Alpha Bot"), ("s2", 2, "Alpha second"), ("s3", 3, "Beta"), ("s9", 4, "M4 Staff"),
                                ("s7", 5, "even-test")):
            self.tabs[sid] = dict(sid=sid, position=pos, label=label, alive=True, agent_state="done", turns=[], due=None)

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s
        for tab in self.tabs.values():
            if tab["due"] and self.t >= tab["due"][0]:
                tab["turns"].append({"kind": "assistant_text", "ts": self.t, "text": tab["due"][1]})
                tab["agent_state"], tab["due"] = "done", None

    def call(self, cmd, args=None, timeout=10):
        self.cmds.append((cmd, dict(args or {})))
        if self.down:
            return {"success": False, "message": "Timeout — ShellBot not responding"}
        if cmd == "list":
            rows = [{k: v for k, v in t.items() if k not in ("turns", "due")} for t in self.tabs.values() if t["alive"]]
            return {"success": True, "details": {"sessions": rows}}
        if cmd == "conversation":
            tab = self.tabs.get(args["sid"])
            return {"success": True, "details": {"turns": list(tab["turns"])}} if tab else {"success": False, "message": "No such session"}
        if cmd == "send":
            self.sent.append(dict(args))
            if self.send_fail:
                return {"success": False, "code": "draft", "message": "draft"}
            if self.queue_next:
                return {"success": True, "details": {"queued": True, "position": 1, "reason": "draft"}}
            tab = self.tabs[args["sid"]]
            tab["turns"].append({"kind": "user_msg", "ts": self.t, "text": args["text"]})
            tab["agent_state"] = "working"
            tab["due"] = (self.t + self.reply_delay, self.reply(args["text"]))
            return {"success": True, "message": "sent"}
        if cmd == "bots_wake":
            if self.wake_unknown:
                return {"success": False, "message": f"Unknown command: {cmd}"}
            sid = f"s{self.next_sid}"
            self.next_sid += 1
            self.tabs[sid] = dict(sid=sid, position=9, label=args["role"], alive=True, agent_state="done", turns=[], due=None)
            CFG["bots_sessions"][sid] = {"bot": args["role"]}
            return {"success": True, "details": {"sid": sid}}
        return {"success": False, "message": f"Unknown command: {cmd}"}

    def user_texts(self):
        return [a["text"] for a in self.sent]


TMP = Path(tempfile.mkdtemp(prefix="even-live-"))


def make(allow="Alpha,Beta,Gamma,tab:s7", name="Glasses", wait=20):
    sd = TMP / f"s{len(list(TMP.iterdir()))}"
    row, token = ES.create_connection(name, None, sd, CFG, allow=allow)
    app = FakeApp()
    log = EA.Log(sd / "even_agent.log")
    lb = L.LiveBackend(ES.Store(sd), rpc=app, log=log, settings=lambda: dict(EA.DEFAULT_SETTINGS, live_wait_s=wait),
                       now=app.now, sleep=app.sleep, config=lambda: CFG)
    return sd, row, token, app, lb


def ask(lb, row, text):
    return lb.handle({"id": row["id"]}, text)


print("parsing")
P = L.parse_command
cases = {"切到 Beta": ("switch", ("Beta", True)), "切換到Beta。": ("switch", ("Beta", True)), "找 Beta": ("switch", ("Beta", False)),
         "叫 Beta": ("switch", ("Beta", False)), "有哪些 bot": ("bots", None), "有哪些Bot？": ("bots", None),
         "bot 列表": ("bots", None), "現在是誰": ("who", None), "有哪些分頁": ("tabs", None),
         "切到第 2 個分頁": ("pin", 2), "切到分頁3": ("pin", 3), "切到第三個分頁": ("pin", 3), "切到第十二個分頁": ("pin", 12),
         "回到 Alpha 的主分頁": ("home", "Alpha"), "有什麼新消息": ("news", ""), "進度": ("news", ""),
         "Alpha 好了嗎": ("news", "Alpha"), "新對話": ("reset", None), "/new": ("reset", None)}
for text, want in cases.items():
    check(f"command {text!r}", P(text) == want, P(text))
check("ordinary sentences are not commands", all(P(t) is None for t in ("今天天氣如何", "幫我寄信", "切菜怎麼切", "")))
check("fuzzy: exact beats prefix beats substring",
      [n for n, _ in L.match_names("alpha", [("Alpha", 1), ("Alpha Bot", 2), ("Alps", 3)])] == ["Alpha"]
      and [n for n, _ in L.match_names("m4", [("M4 Staff", 1), ("Beta", 2)])] == ["M4 Staff"]
      and [n for n, _ in L.match_names("staff", [("M4 Staff", 1), ("Beta", 2)])] == ["M4 Staff"]
      and len(L.match_names("al", [("Alpha", 1), ("Alps", 2)])) == 2 and L.match_names("zzz", [("Alpha", 1)]) == [])
dirty = "hi\x1b[201~ there\x00\x07\x85  /clear\t\tx\r\n\r\n\ny"
clean = L.sanitize(dirty)
check("sanitize: ESC, C0, C1 gone, newline kept, whitespace collapsed", not any(ord(c) < 32 and c != "\n" or 0x7f <= ord(c) <= 0x9f for c in clean)
      and "\x1b" not in clean and "hi[201~ there /clear x\ny" == clean, repr(clean))
check("sanitize caps at 2000", len(L.sanitize("a" * 5000)) == 2000)
shaped = L.shape_live("# Title\n```\ncode\n```\n|a|b|\n|--|--|\n**bold** and [a link](http://x.example) with `code`.")
check("shape: no fences, table rows, heading marks, emphasis, link targets",
      "```" not in shaped and "|" not in shaped and "#" not in shaped and "**" not in shaped and "http" not in shaped
      and "bold and a link with code." in shaped, shaped)
long = "這是一句話。" * 80
sh = L.shape_live(long)
check("shape: over 300 characters is cut at a sentence end and says the rest is on the computer",
      sh.endswith(L.MORE_ON_COMPUTER) and sh[:-len(L.MORE_ON_COMPUTER)].endswith("。") and len(sh) <= 320, len(sh))
check("shape: short text is untouched", L.shape_live("好。") == "好。")

print("voice commands")
sd, row, token, app, lb = make()
r = ask(lb, row, "有哪些 bot")
check("bot list: only the allowed entries, numbered, with state", r == "1. Alpha Bot（醒著）\n2. Beta（醒著）\n3. Gamma（休息中）\n4. even-test（醒著）", r)
check("…nothing was typed anywhere", not app.sent)
check("who: the first allowed bot to start", ask(lb, row, "現在是誰") == "現在是 Alpha Bot。")
r = ask(lb, row, "切到 Beta")
check("switch to an allowed bot", r == "已切到 Beta。醒著。" and ES.Store(sd).find(row["id"])["current"] == {"target": "Beta", "pin": ""}, r)
check("a name that is allowed matches by prefix and ignores case", ask(lb, row, "切到 gamma") == "已切到 Gamma。休息中。")
r = ask(lb, row, "切到 M4")
check("a known bot that is not allowed: refused, nothing typed", r == "眼鏡不能叫 M4。" and not app.sent, r)
check("an unknown name with 切到: not found", ask(lb, row, "切到 zzz") == "找不到 zzz。" and not app.sent)
sd2, row2, _t, app2, lb2_ = make(allow="Alpha,Alps")
r = ask(lb2_, row2, "切到 al")
check("an ambiguous name asks which, and switches nothing", r == "你是說 Alpha Bot 還是 Alps Bot？"
      and ES.Store(sd2).find(row2["id"])["current"]["target"] == "Alpha", r)
check("the same name with one more letter is clear", ask(lb2_, row2, "切到 alps") == "已切到 Alps Bot。休息中。")
ask(lb, row, "切到 even-test")
check("a tab entry is switchable by its title", ES.Store(sd).find(row["id"])["current"]["target"] == "tab:s7")
check("an external bot is not a glasses target at all", ask(lb, row, "切到 Far") == "找不到 Far。")

print("tabs and pinning")
ask(lb, row, "切到 Alpha")
r = ask(lb, row, "有哪些分頁")
check("a bot's tabs, numbered with their position and title", r == "Alpha Bot 的分頁：\n1. 第 1 個分頁「Alpha Bot」（醒著）\n2. 第 2 個分頁「Alpha second」（醒著）", r)
check("pin a tab of the current bot", ask(lb, row, "切到第 2 個分頁") == "已切到第 2 個分頁「Alpha second」。"
      and ES.Store(sd).find(row["id"])["current"]["pin"] == "s2")
check("who says the pinned tab", "第 2 個分頁" in ask(lb, row, "現在是誰"))
ask(lb, row, "你好 alpha")
check("a message goes to the pinned tab only", [a["sid"] for a in app.sent] == ["s2"])
check("pinning a tab of a bot that is not allowed is refused", ask(lb, row, "切到分頁4") == "眼鏡不能用第 4 個分頁。"
      and ES.Store(sd).find(row["id"])["current"]["pin"] == "s2")
check("a tab number that does not exist", ask(lb, row, "切到分頁8") == "沒有第 8 個分頁。")
check("pinning another allowed bot's tab switches to that bot",
      ask(lb, row, "切到第三個分頁") == "已切到第 3 個分頁「Beta」。" and ES.Store(sd).find(row["id"])["current"] == {"target": "Beta", "pin": "s3"})
check("back to a bot's main tab clears the pin", ask(lb, row, "回到 Alpha 的主分頁") == "已回到 Alpha Bot 的主分頁。"
      and ES.Store(sd).find(row["id"])["current"] == {"target": "Alpha", "pin": ""})
app.tabs["s2"]["alive"] = False
ES.Store(sd).update(row["id"], current={"target": "Alpha", "pin": "s2"})
n = len(app.sent)
ask(lb, row, "tab gone")
check("a pin on a tab that closed falls back to the bot's own tab", app.sent[n]["sid"] == "s1")

print("sending")
sd, row, token, app, lb = make()
reply = ask(lb, row, "My test phrase is blue lantern.")
sent = app.sent[0]
check("a message is typed into the bot's tab as the person's text", sent["sid"] == "s1" and sent["person"] is True and sent["submit"] is True)
check("…marked （眼鏡） first, with the instruction and a tag", sent["text"].startswith("（眼鏡）My test phrase is blue lantern.\n\n")
      and "眼鏡編號" in sent["text"] and "約 200 字" in sent["text"], sent["text"])
check("a short turn is answered with the tab's own reply, shaped", reply == "Reply: （眼鏡）My test phrase is blue lantern.", reply)
check("nothing is pending after an answered turn", not ES.Store(sd).find(row["id"])["pending"])
ask(lb, row, "/clear")
check("a glasses /clear is typed as text after the mark, never as a slash command", app.sent[1]["text"].startswith("（眼鏡）/clear\n"))
ask(lb, row, "x\x1b[201~y\x1b[200~z\x03")
check("an ESC in glasses text never reaches the tab", all("\x1b" not in a["text"] and "\x03" not in a["text"] for a in app.sent)
      and "x[201~y[200~z" in app.sent[2]["text"])
check("only commands the code builds were sent to the app", {c for c, _ in app.cmds} <= {"list", "send", "conversation", "bots_wake"})
check("every send went to a tab of an allowed bot", all(a["sid"] in ("s1", "s2", "s3", "s7") for a in app.sent))
ask(lb, row, "切到 even-test")
ask(lb, row, "hello tab")
check("a tab entry gets the message too", app.sent[-1]["sid"] == "s7")

print("a long turn, the queue, pending results")
sd, row, token, app, lb = make(wait=20)
app.reply_delay = 40
r = ask(lb, row, "先執行 sleep 40 再回答 done")
check("a long turn: 「已交給」 within the wait, pending recorded", r.startswith("已交給 Alpha Bot，正在做。") and "有什麼新消息" in r, r)
pend = ES.Store(sd).find(row["id"])["pending"]
check("…pending has sid, role, time, tag and state, and no text", len(pend) == 1 and pend[0]["sid"] == "s1"
      and pend[0]["state"] == "sent" and len(pend[0]["text_hash"]) == 8 and "sleep" not in json.dumps(pend))
check("…it took about the wait, not more", 19 <= app.t - 5000 <= 24, app.t - 5000)
app.sleep(5)
r = ask(lb, row, "有什麼新消息")
check("news while it works: 還在做", r.startswith("Alpha Bot：還在做（") and ES.Store(sd).find(row["id"])["pending"], r)
app.sleep(45)
lb2 = L.LiveBackend(ES.Store(sd), rpc=app, log=EA.Log(sd / "even_agent.log"), settings=lambda: dict(EA.DEFAULT_SETTINGS),
                    now=app.now, sleep=app.sleep, config=lambda: CFG)
r = ask(lb2, row, "有什麼新消息")
check("after an endpoint restart (a new backend) the pending result is delivered", r.startswith("Alpha Bot：Reply: （眼鏡）先執行 sleep 40") and
      not ES.Store(sd).find(row["id"])["pending"], r)
check("…and asking again: nothing new", ask(lb2, row, "有什麼新消息") == L.MSG_NO_NEWS)
app.reply_delay = 40
ask(lb, row, "task one")
check("「X 好了嗎」 asks for that bot's result", ask(lb, row, "Alpha 好了嗎").startswith("Alpha Bot：還在做"))
check("「X 好了嗎」 for something that is no bot is an ordinary message", (lambda n: (ask(lb, row, "那個報告好了嗎"), len(app.sent) == n + 1)[1])(len(app.sent)))
sd, row, token, app, lb = make()
app.queue_next = True
r = ask(lb, row, "while busy")
check("a send the app queues: 「正在忙，已排進去」 at once, pending 'queued'", r == "Alpha Bot 正在忙，已排進去，空下來就會做。之後問『有什麼新消息』。"
      and ES.Store(sd).find(row["id"])["pending"][0]["state"] == "queued" and app.t == 5000.0, r)
check("news for a queued item: 還在排隊", ask(lb, row, "進度") == "Alpha Bot：還在排隊")
app.send_fail = True
check("a send the app refuses (a draft, say): a short sentence, no crash", ask(lb, row, "x").startswith("送給 Alpha Bot 沒成功"))
app.send_fail = False
app.queue_next = False
app.reply_delay = 1
check("…and the next one works", ask(lb, row, "again").startswith("Reply:"))
app.down = True
check("the app not answering: one sentence", ask(lb, row, "hello") == L.MSG_DOWN)
app.down = False

print("waking a bot")
sd, row, token, app, lb = make(allow="Gamma,Alpha")
app.reply_delay = 1
r = ask(lb, row, "wake me")
check("a sleeping bot is woken with bots_wake and then gets the message", ("bots_wake", {"role": "Gamma"}) in app.cmds
      and app.sent and app.sent[0]["sid"].startswith("s2") and r.startswith("Reply:"), (r, app.cmds))
sd, row, token, app, lb = make(allow="Gamma,Alpha")
app.wake_unknown = True
r = ask(lb, row, "wake me")
check("an app without bots_wake: 「在休息中，請先在電腦上叫醒」, nothing sent", r == "Gamma 在休息中，請先在電腦上叫醒。" and not app.sent, r)

print("connections, modes, log")
sd, row, token, app, lb = make()
try:
    ES.create_connection("Bad", None, sd, CFG, allow="Alpha,Nobody")
    ok = False
except ValueError:
    ok = True
check("add refuses a name that is no local bot", ok)
for bad in ("Far", "", "tab:", "tab:../x"):
    try:
        ES.parse_allow(bad, CFG)
        good = False
    except ValueError:
        good = True
    check(f"allow entry {bad!r} refused", good)
check("allow resolves labels to roles and keeps tab entries", ES.parse_allow("alpha bot, tab:s7 ,Beta,beta", CFG) == ["Alpha", "tab:s7", "Beta"])
check("the row: live mode, allow, current = the first, no pending, no token", row["mode"] == "live" and row["allow"] == ["Alpha", "Beta", "Gamma", "tab:s7"]
      and row["current"] == {"target": "Alpha", "pin": ""} and row["pending"] == [] and token not in json.dumps(row))
rrow, _ = ES.create_connection("Ro", "alpha bot", sd, CFG)
check("--target alone is a readonly connection", rrow["mode"] == "readonly" and rrow["target"] == "Alpha" and "allow" not in rrow)
check("mode_of: a row from before modes (target, no mode) is readonly", L.mode_of({"target": "x"}) == "readonly" and L.mode_of({}) == "live")


def cli(*argv, sd=sd):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = even_cli.main(list(argv), sd=sd)
    return code, out.getvalue()


old_cfg = ES.read_config
ES.read_config = lambda: CFG
code, out = cli("add", "--name", "Via CLI", "--allow", "Beta, Alpha")
check("sfctl even add --allow makes a live connection", code == 0 and "live" in out and "Beta, Alpha" in out, out)
cid = ES.Store(sd).find("Via CLI")["id"]
code, out = cli("allow", "Via CLI", "Gamma,tab:s7")
check("sfctl even allow replaces the list; current moves to the first when it is gone",
      code == 0 and ES.Store(sd).find(cid)["allow"] == ["Gamma", "tab:s7"] and ES.Store(sd).find(cid)["current"]["target"] == "Gamma", out)
code, out = cli("allow", "Via CLI", "Nobody")
check("…and refuses an unknown bot", code == 1 and ES.Store(sd).find(cid)["allow"] == ["Gamma", "tab:s7"])
code, out = cli("allow", "Ro", "Alpha")
check("a readonly connection has no allow list", code == 1)
code, out = cli("add", "--name", "None")
check("add needs --allow or --target", code == 1)
code, out = cli("list")
check("list shows mode, allow, current and pending count, never a token", "live" in out and "allow=[Gamma, tab:s7]" in out and "current=Gamma" in out
      and "pending=0" in out and "readonly" in out and token not in out, out)
ES.read_config = old_cfg

print("through the server")
import http.client  # noqa: E402
import threading  # noqa: E402
sd, row, token, app, lb = make()
app.reply_delay = 1
logf = sd / "even_agent.log"
srv = EA.make_server("127.0.0.1", 0, ES.Store(sd), log=EA.Log(logf), backend=L.RoutingBackend(lb, None))
threading.Thread(target=srv.serve_forever, daemon=True).start()


def chat(text, tok=token):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=30)
    c.request("POST", "/v1/chat/completions", json.dumps({"messages": [{"role": "user", "content": text}]}),
              {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    r = c.getresponse()
    body = json.loads(r.read())
    return r.status, body["choices"][0]["message"]["content"] if r.status == 200 else ""


st, txt = chat("blue lantern secret phrase")
check("a glasses sentence goes to the tab and the tab's answer comes back, HTTP 200", st == 200 and txt.startswith("Reply:") and app.sent)
st, txt = chat("新對話")
check("「新對話」 in live mode explains instead of clearing", txt == L.MSG_RESET and len(app.sent) == 1)
st, txt = chat("/new。")
check("…also with a trailing full stop", txt == L.MSG_RESET)
check("wrong token: 401, nothing sent", chat("x", "nope")[0] == 401 and len(app.sent) == 1)
logtext = logf.read_text(encoding="utf-8")
check("the log has no message text, no reply text and no token", "blue lantern" not in logtext and "Reply" not in logtext
      and token not in logtext and "live in=" in logtext, logtext)
check("the state file has no token and no text", token not in (sd / "connections.json").read_text() and "blue lantern" not in (sd / "connections.json").read_text())
fake_runner_calls = []
rd = ES.create_connection("ReadOnly One", "Alpha", sd, CFG)[0]
srv2 = EA.make_server("127.0.0.1", 0, ES.Store(sd), runner=lambda req, cid: (fake_runner_calls.append(req) or EA.RunResult(True, text="ro answer", session_id="sx")))
threading.Thread(target=srv2.serve_forever, daemon=True).start()
tok2 = ES.read_token(sd, rd["id"])
c = http.client.HTTPConnection("127.0.0.1", srv2.server_address[1], timeout=30)
c.request("POST", "/v1/chat/completions", json.dumps({"messages": [{"role": "user", "content": "q"}]}), {"Authorization": f"Bearer {tok2}"})
body = json.loads(c.getresponse().read())
check("a readonly connection still goes to the headless backend", body["choices"][0]["message"]["content"] == "ro answer" and fake_runner_calls
      and "--restricted" in EA.build_argv(fake_runner_calls[0]))

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
