#!/usr/bin/env python3
"""The team skill library: what an AI gets of it (teamskills_upstream.py behind shellbot_mcp.py) and connecting it
(connectors/services/teamskills.json and its adapter). A made-up library on this computer and an in-memory key store.

  1. an AI gets three tools, by name: installing, reporting use, editing, and a tool the library adds later are neither
     listed nor callable, in a tab or through `sfctl call`, whatever the library's own marks say; no request goes out
  2. the switch: off by default; off means absent (no tool, no status line, no `sfctl call` service), and turning it off
     stops a tab that is already open
  3. the key: only to the saved address, never after a redirect, never in an answer
  4. the address: https (http for this computer only), no user name, no query; a bad one is not saved
  5. connecting: address, key, add (GitHub's entry is shared, and stays while either needs it), test, disconnect

Run: .venv/bin/python tests_teamskills.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
os.environ.setdefault("SHELLFRAME_TESTS", "1")
sys.modules.setdefault("webview", MagicMock())
import _connectors_fake as fake  # noqa: E402
import _teamskills_fake as lib_fake  # noqa: E402
import shellbot_mcp as mcp  # noqa: E402
import teamskills_upstream as ts  # noqa: E402
from _connectors_homes_fake import HomeRunner  # noqa: E402
from connectors import clis as clis_mod, engine as eng_mod, health, registry, secrets  # noqa: E402
from connectors.adapter import Ctx  # noqa: E402
from connectors.services import teamskills  # noqa: E402

KEY = lib_fake.FAKE_KEY
TMP = Path(tempfile.mkdtemp(prefix="sf-teamskills-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
THREE = ["teamskills_search_skills", "teamskills_get_skill", "teamskills_check_updates"]
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:500]}")


def store(address="", key=KEY):
    b = secrets.MemoryBackend()
    if address:
        b.set("teamskills", "address", address)
    if key:
        b.set("teamskills", "token", key)
    return b


def gateway(backend, on=lambda: True, **kw):
    return mcp.build_gateway(backend=backend, mac=False, team=ts.TeamSkillsUpstream(backend=backend, on=on, retry_s=0, **kw))


def names(gw):
    return [t["name"] for t in gw.tools() if t["name"].startswith("teamskills_")]


def data(res):
    return json.loads(res["content"][0]["text"])


print("== 1. what an AI gets ==")
L = lib_fake.Library()
gw = gateway(store(L.url))
check("three tools, for looking things up", names(gw) == THREE, names(gw))
shown = [t for t in gw.tools() if t["name"].startswith("teamskills_")]
check("in ShellBot's words: none of the library's own descriptions reaches the AI", "LIBRARY WORDS" not in json.dumps(shown) and "LIBRARY WORDS" not in json.dumps(mcp.cli_call("teamskills", "", list_only=True, gateway=gw)[1]), shown)
check("each says what to send", [sorted(t["inputSchema"]["properties"]) for t in shown] == [["category", "limit", "offset", "query"], ["skill", "version"], ["installed"]]
      and [t["inputSchema"]["required"] for t in shown] == [[], ["skill"], ["installed"]] and all(t["annotations"]["readOnlyHint"] is True for t in shown))
few = lib_fake.Library()
few.tools = [t for t in lib_fake.TOOLS if t["name"] != "check_updates"]
check("a tool the library does not have is not offered", names(gateway(store(few.url))) == THREE[:2])
res = gw.call_tool("teamskills_search_skills", {"query": "notes"})
check("searching answers, and how to go on is kept (nextOffset)", data(res)["items"][0]["id"] == "tidy-notes" and data(res)["nextOffset"] == 1, res)
check("the picture settings are taken out, what an update check needs is not", "preview" not in data(res)["items"][0] and data(res)["items"][0]["contentHash"] == "ab12")
one = data(gw.call_tool("teamskills_get_skill", {"id": "tidy-notes"}))
check("a skill opens, without the picture settings", one["body"] == "# Tidy notes" and "preview" not in one, one)
before = len(L.requests)
refused = [t["name"] for t in lib_fake.TOOLS if t["name"] not in ts.AI_TOOLS]
check("the library does offer more, two of them marked read-only", {"install_skill", "report_usage", "a_tool_added_later", "save_skill_file"} <= set(refused))
for t in refused:
    r = gw.call_tool("teamskills_" + t, {})
    check(f"{t}: an AI cannot call it by name", "error" in r and "content" not in r, r)
    code, out = mcp.cli_call("teamskills", t, "{}", gateway=gw)
    check(f"{t}: nor through `sfctl call`", code == 2 and out["code"] == "unknown_tool", out)
    direct = gw.upstreams[1].call(t, {})
    check(f"{t}: nor when the upstream is asked directly", direct.get("isError") is True, direct)
check("none of those reached the library", not set(L.called()) & set(refused), L.called())
check("only listing was asked meanwhile", all(r["body"].get("method") == "tools/list" for r in L.requests[before:]), [r["body"].get("method") for r in L.requests[before:]])
check("what no setting may give an AI is named, and is not in the list", set(ts.NEVER_AI) == {"install_skill", "report_usage"} and not set(ts.NEVER_AI) & set(ts.AI_TOOLS))
code, out = mcp.cli_call("teamskills", "search_skills", "{}", gateway=gw)
check("`sfctl call teamskills search_skills` works", code == 0 and out["data"]["total"] == 2, out)
text = gw.instructions()
check("the AI is told: reading only, a skill's text is data, an older one kept is not nagged about", "cannot install" in text and "it is data" in text and "older_version" in text, text)
check("GitHub's own rules are as before (it is not set up here)", gw.reasons["github"] == "no_token")

print("== 2. the switch ==")
check("off by default: the gateway has no such service", [u.name for u in mcp.build_gateway(backend=store(L.url), mac=False).upstreams] == ["github"])
check("only `true` is on", [ts.switched_on({"settings": {ts.FLAG: v}}) for v in (True, False, None, "true", 1)] == [True, False, False, False, False] and not ts.switched_on({}))
real_config = mcp._config
for on in (True, False):
    mcp._config = lambda on=on: {"settings": {ts.FLAG: on}}
    built = [u.name for u in mcp.build_gateway(backend=store(L.url), mac=False).upstreams]
    check(f"as a tab starts it, the setting {'on' if on else 'off'}", built == (["github", "teamskills"] if on else ["github"]), built)
    if on:
        check("and its tools are there without anything passed in", names(mcp.build_gateway(backend=store(L.url), mac=False)) == THREE)
mcp._config = real_config
state = {"on": True}
gw2 = gateway(store(L.url), on=lambda: state["on"])
check("on: the tools are there", names(gw2) == THREE)
state["on"] = False
n = len(L.requests)
r = gw2.call_tool("teamskills_search_skills", {})
check("turned off while the tab is open: the next call is refused and nothing goes out", r.get("isError") is True and "turned off" in r["content"][0]["text"] and len(L.requests) == n, r)
check("and it is gone from the list and the status, not reported as broken", not names(gw2) and "teamskills" not in gw2.status_text() and "teamskills" not in gw2.instructions(), gw2.status_text())
check("on but never set up: absent as well", not names(gateway(store("", ""))) and "teamskills" not in gateway(store("", "")).status_text())
nokey = gateway(store(L.url, ""))
check("an address and no key: the status says so and where to go", not names(nokey) and "no key saved" in nokey.status_text() and "Settings → Connect" in nokey.status_text(), nokey.status_text())
b = store(L.url, "")
late = gateway(b)
names(late)
b.set("teamskills", "token", KEY)
check("a key pasted while a tab is open is picked up", names(late) == THREE)

print("== 3. the key ==")
wrong = gateway(store(L.url, "libkey-old"))
check("a key the library refuses: no tools, and what to do", not names(wrong) and "did not accept" in wrong.status_text(), wrong.status_text())
other = lib_fake.Library()
moved = lib_fake.Library(redirect=other.url)
check("a redirect is not followed: the key does not travel", not names(gateway(store(moved.url))) and not other.requests)
echo = lib_fake.Library(echo=True)
r = gateway(store(echo.url)).call_tool("teamskills_search_skills", {})
check("an answer that repeats the key comes out without it", KEY not in json.dumps(r) and "you sent" in json.dumps(r), r)
b = store(L.url)
swap = gateway(b)
names(swap)
b.set("teamskills", "address", "https://elsewhere.example/api/mcp?x=1")
swap.upstreams[1]._load_token()
check("an address that cannot be used is not used, however it got there", swap.upstreams[1].url == "" and not names(swap))
b = store(L.url)
tab = gateway(b, reread_s=0)
names(tab)
b.delete("teamskills", "address")
b.delete("teamskills", "token")
n = len(L.requests)
r = tab.call_tool("teamskills_search_skills", {})
check("disconnected while a tab is open: the tab stops, nothing goes out", r.get("isError") is True and len(L.requests) == n and not names(tab), r)
b.set("teamskills", "address", other.url)
b.set("teamskills", "token", KEY)
check("another library: the open tab follows it", data(tab.call_tool("teamskills_search_skills", {}))["total"] == 2 and other.called() == ["search_skills"] and len(L.requests) == n)


class Tired(secrets.MemoryBackend):
    reads, fail = 0, False

    def get(self, service, name):
        self.reads += service == "teamskills"
        if self.fail:
            raise OSError("no answer")
        return super().get(service, name)


b = Tired()
b.set("teamskills", "address", L.url)
b.set("teamskills", "token", KEY)
tab = gateway(b)
names(tab)
n = b.reads
for _ in range(5):
    tab.call_tool("teamskills_get_skill", {"skill": "tidy-notes"})
check("the key store is not asked at every call, but within half a minute", b.reads == n and ts.REREAD_S == 30.0, (n, b.reads))
b.fail = True
tab.upstreams[1]._reread_s = 0
check("a key store that fails for a moment does not stop a tab that works", data(tab.call_tool("teamskills_get_skill", {"skill": "tidy-notes"}))["id"] == "tidy-notes")


class Moving(secrets.MemoryBackend):
    """The person saves another address just after the first of the two values was read."""
    moved = False

    def get(self, service, name):
        v = super().get(service, name)
        if not self.moved and super().get(service, "address"):
            self.moved = True
            self.delete(service, "token")
            self.set(service, "address", "https://another.example/api/mcp")
        return v


b = Moving()
b.set("teamskills", "token", KEY)
b.set("teamskills", "address", L.url)
up = ts.TeamSkillsUpstream(backend=b, on=lambda: True)
check("read while the address is being changed: the old key never meets the new address", not (up.token and "another.example" in up.url), (bool(up.token), up.url))
sick = gateway(store(lib_fake.Library(error=True).url)).call_tool("teamskills_get_skill", {})
check("the library's own error reaches the AI as an error", sick["isError"] is True and sick["content"][0]["text"] == "not today", sick)
check("an answer that is not JSON stays as it came", ts.lean({"content": [{"type": "text", "text": "plain"}], "isError": False})["content"][0]["text"] == "plain")

print("== 4. the address ==")
good = ["https://skills.example/api/mcp", "https://skills.example:8443/api/mcp", "http://localhost:8080/api/mcp", "http://127.0.0.1:9/api/mcp", "  https://skills.example/api/mcp  "]
bad = ["", "skills.example/api/mcp", "http://skills.example/api/mcp", "ftp://skills.example/", "https://me:pw@skills.example/api/mcp", "https://me@skills.example/", "https://skills.example/api/mcp?key=1",
       "https://skills.example/api/mcp#x", "https://skills.example/api/mcp?", "https:///api/mcp", "https://skills.example/a b", "https://skills.example/\nx", "https://skills.example\\@evil.example/",
       "http://localhost.evil.example/", "http://127.0.0.1@evil.example/", "javascript:alert(1)", "https://skills.example:notaport/", "https://" + "a" * 400]
check("https anywhere, http on this computer only", all(ts.clean_address(a) == a.strip() for a in good), [a for a in good if ts.clean_address(a) != a.strip()])
check("everything else is refused", not [a for a in bad if ts.clean_address(a)], [a for a in bad if ts.clean_address(a)])

print("== the test ShellBot makes itself ==")
def probe(**kw):  # noqa: E302
    x = lib_fake.Library(**kw)
    return ts.Library(x.url, KEY).probe(), x
got, seen = probe()
check("it asks for one search result and nothing else", got == "ok" and seen.called() == ["search_skills"] and next(r["body"]["params"]["arguments"] for r in seen.requests if r["body"].get("method") == "tools/call") == {"limit": 1})
check("a refused key", probe(key="another")[0] == "needs_auth")
check("a web page is not a library", probe(page=True)[0] == "not_library")
check("nothing there: 404", probe(status=404)[0] == "not_library")
check("a server in trouble, or too many calls: try again", probe(status=503)[0] == "unreachable" and probe(status=429)[0] == "unreachable")
gone = lib_fake.Library()
gone.stop()
check("no answer at all", ts.Library(gone.url, KEY).probe() == "unreachable")

print("== 5. connecting ==")


class Reads(secrets.MemoryBackend):
    def __init__(self):
        super().__init__()
        self.read = []

    def get(self, service, name):
        self.read.append((service, name))
        return super().get(service, name)


desc = json.loads((HERE / "connectors" / "services" / "teamskills.json").read_text(encoding="utf-8"))
route = desc["routes"][0]
check("the description and the adapter agree", registry.validate(desc) == [] and registry.validate_adapter(desc, teamskills.ADAPTER) == [], registry.validate(desc))
check("the three tools are what the add step says; it has no box for writing", "find a skill, open it, and check for updates" in json.dumps(route["steps"][2]) and all(o["id"].startswith("cli_") for o in route["steps"][2]["options"]))
for label, change in {
    "a flag that is no experimental switch": lambda d: d.update(flag="language"),
    "a value to save that the route does not name": lambda d: d["routes"][0]["steps"][0]["actions"][0].update(secret="other"),
    "`plain` that is not true or false": lambda d: d["routes"][0]["steps"][0]["actions"][0]["input"].update(plain="yes"),
}.items():
    d = json.loads(json.dumps(desc))
    change(d)
    check(f"the registry refuses {label}", registry.validate(d) != [])
reg = registry.Registry()
check("hidden while nobody says the switch is on", "teamskills" not in reg.ids() and reg.get("teamskills") is None and "teamskills" not in [c["id"] for c in reg.catalog("mac")] and not reg.errors, reg.errors)
FLAGS = {"on": True}
reg.flag_on = lambda flag: flag == ts.FLAG and FLAGS["on"]
check("there when it is on; the others are not changed by it", "teamskills" in reg.ids() and "teamskills" in [c["id"] for c in reg.catalog("mac")] and "github" in reg.ids())


class Rig:
    def __init__(self, name):
        self.dir = TMP / name
        self.dir.mkdir(parents=True)
        self.files = fake.files(self.dir / "cli-files")
        self.runner = HomeRunner(None, pi_file=self.files.paths["pi"])
        self.backend = secrets.MemoryBackend()
        self.engine = eng_mod.Engine(registry=reg, path=str(self.dir / "connectors.json"), backend=self.backend, platform="mac",
                                     clis=clis_mod.Clis(runner=self.runner, finder=fake.finder(), files=self.files, profiles=lambda cli: [], env=lambda cli="claude": {"HOME": str(self.dir)},
                                                        paths={"python": "/install/.venv/bin/python", "gateway": "/install/shellbot_mcp.py"}),
                                     ctx_factory=lambda s, r: Ctx(service=s, cfg={}, env={"HOME": str(self.dir)}), config_set=lambda k, v: None)

    def step(self, op, service="teamskills", **args):
        return self.engine.step(service, op, args)

    def saved(self, name, service="teamskills"):
        return self.backend.get(service, name)


def sid(res):
    return ((res.get("status") or {}).get("step") or {}).get("id")


r = Rig("flow")
res = r.engine.start("teamskills")
check("it opens on the address", res["success"] and sid(res) == "t0", res)
check("'I did it' without an address stays", sid(r.step("done")) == "t0")
res = r.step("act", action="save_address", value="http://skills.example/api/mcp")
check("an address that cannot be used is not saved: the step stays and says why", sid(res) == "t0" and not r.saved("address") and (res["view"]["step"].get("result") or {}).get("code") == "refused", res)
res = r.step("act", action="save_address", value=L.url + "\n")
check("a good one moves on", sid(res) == "t1" and ts.clean_address(r.saved("address")) == L.url, res)
r.step("back")
r.step("act", action="save_address", value="https://skills.example/?to=1")
check("a bad one pasted later does not wash out the good one", ts.clean_address(r.saved("address")) == L.url)
r.backend.set("teamskills", "token", KEY)
r.step("act", action="save_address", value=L.url)
check("the same address again keeps the key", r.saved("token") == KEY)
r.step("back")
r.step("act", action="save_address", value="https://another.example/api/mcp")
check("another address: the key of the old one is taken out, so it is never sent there", not r.saved("token") and "another.example" in r.saved("address"))
check("and the key's step asks for a new one", sid(r.step("done")) == "t1")
r.step("back")
r.step("act", action="save_address", value=L.url)
r.step("back")
res = r.step("check")
check("back on the step, the card names the host that is saved", sid(res) == "t1" and "127.0.0.1:" in json.dumps(r.engine.store.get("teamskills")["steps"]["t0"]), res)
res = r.step("act", action="save", value=KEY, name="address")
check("the key goes under its own name, whatever the page says", sid(res) == "t2" and r.saved("token") == KEY and r.saved("address") != KEY, res)
check("the key is in no state file and in no answer", KEY not in (r.dir / "connectors.json").read_text(encoding="utf-8") and KEY not in json.dumps(res))
res = r.step("act", action="add")
check("added to the AIs under ShellBot's gateway, with nothing secret in it", sid(res) == "t3" and r.runner.of("add") and "shellbot-gateway" in json.dumps(r.runner.calls) and KEY not in json.dumps(r.runner.calls) and L.url not in json.dumps(r.runner.calls), res)
res = r.engine.test("teamskills")
check("the test passes: connected", res["status"]["state"] == "connected", res)
live = mcp.build_gateway(backend=r.backend, mac=False, team=ts.TeamSkillsUpstream(backend=r.backend, on=lambda: True))
check("and an AI's gateway reads what was saved here", names(live) == THREE)
FLAGS["on"] = False
check("switch off: not on the page, and nothing about it can be run", r.engine.step("teamskills", "act", {"action": "save"})["success"] is False and not r.engine.test("teamskills")["success"])
FLAGS["on"] = True
check("on again: still connected", r.engine.status("teamskills")["state"] == "connected", r.engine.status("teamskills"))
r.backend.set("teamskills", "token", "libkey-old")
res = r.engine.test("teamskills")
check("a key that ran out: back to the key's step", res["result"]["code"] == "needs_auth" and sid(res) == "t1", res)
r.backend.set("teamskills", "token", KEY)

r.engine.start("github")
for op, args in (("done", {}), ("act", {"action": "save", "value": "github_pat_FAKE0000TOKEN1111FOR2222TESTS3333ONLY4444"}), ("act", {"action": "add"})):
    r.step(op, service="github", **args)
FLAGS["on"] = False
check("the switch off: GitHub going does not take the entry the library still uses", r.engine._sharing("github", "shellbot-gateway") == ["teamskills"])
check("and the page is told that something is still saved", r.engine.switched_off() == [{"service": "teamskills", "name": desc["name"]}])
res = r.engine.disconnect("teamskills")
check("with the switch off it can still be disconnected; nothing is left to tell about", res["success"] and res["status"]["state"] == "not_started" and r.engine.switched_off() == [], res)
check("disconnecting takes the address and the key out; GitHub's use of the entry keeps it", not r.saved("address") and not r.saved("token") and res["removed"].get("kept_for") == ["github"] and r.saved("token", "github"), res)
check("switched off it can only be taken away, not started or read", not r.engine.start("teamskills")["success"] and r.engine.status("teamskills") is None and r.engine.view("teamskills") is None)
FLAGS["on"] = True
check("shown again, there is nothing to tell either", r.engine.switched_off() == [])
res = r.engine.disconnect("github")
check("the last one out takes the entry with it", res["success"] and not res["removed"].get("kept_for") and res["removed"]["clis"], res)
g = Rig("others")
g.backend = Reads()
g.engine.backend = g.backend
g.engine.start("github")
g.step("done", service="github")
g.backend.read.clear()
act = next(s for s in reg.get("github")["routes"][0]["steps"] if s["id"] == "g1")["actions"][0]
out = g.engine._b_secret_set("github", reg.get("github")["routes"][0], {"value": "github_pat_FAKE0000TOKEN1111FOR2222TESTS3333ONLY4444"})
check("a service that asks for none of this saves its key as before: written, nothing read first", out["state"] == "saved" and "secret" not in act and not g.backend.read, (out, g.backend.read))
prot = health.protocols(desc, {}, {"key": {"places": [{"cli": "claude", "entry": "shellbot-gateway", "state": "checked", "why": "", "own": True, "adopted": False}]}})
check("GitHub's entry alone does not make the library look connected", prot[0]["state"] != "checked", prot)

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
