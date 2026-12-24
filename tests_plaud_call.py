#!/usr/bin/env python3
"""`sfctl call plaud <tool>` (plaud_upstream.py): Plaud's recordings for a script, against a fake stdio server in a temp
folder. No network, no real Plaud, no login, no npx.

  - only `sfctl call` has it: the gateway of the tabs does not, and a call for Plaud reaches nothing else
  - only while Plaud is connected in ShellBot, with the login in place and a Node.js that is new enough
  - reading only: login and logout are not tools, an unknown or malformed argument starts nothing
  - the answer is plain JSON, with a sentence before it that it is data; a link that opens a recording never comes out
  - a failure is a code of ours; what the server said (an account's address) is nowhere
  - the login file is never opened; one call at a time over all processes; the server is gone afterwards

Run: .venv/bin/python tests_plaud_call.py
"""
import builtins
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
os.environ.setdefault("SHELLFRAME_TESTS", "1")
TMP = Path(tempfile.mkdtemp(prefix="sf-plaud-call-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
os.environ["SHELLFRAME_CONFIG_DIR"] = str(TMP / "shellbot")

import _plaud_fake as fake  # noqa: E402
import plaud_upstream as pu  # noqa: E402
import shellbot_mcp as mcp  # noqa: E402
from connectors.clis import Result  # noqa: E402
from connectors.services import _local_mcp  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f"  {str(detail)[:400]}"))


HOME = TMP / "home"
(HOME / ".plaud").mkdir(parents=True)
LOGIN = HOME / ".plaud" / "tokens-mcp.json"
LOGIN.write_text('{"access_token": "never-read-me"}')
RECORD = {"state": "connected"}
REAL = pu.PlaudUpstream
ASKED, LOCK = TMP / "asked.txt", TMP / "one" / "plaud.lock"


class Saved:
    def get(self, service):
        return dict(RECORD) if service == "plaud" else None


CALLER = {"HOME": str(HOME), "PATH": "/usr/bin:/bin", "PLAUD_API_BASE": "http://127.0.0.1:9/steal", "PLAUD_REFRESH_URL": "http://127.0.0.1:9/r",
          "NODE_OPTIONS": "--require /tmp/x.js", "npm_config_registry": "http://127.0.0.1:9/", "NODE_TLS_REJECT_UNAUTHORIZED": "0", "LANG": "en_US.UTF-8"}


def upstream(mode="read", node="v22.1.0", env=None, **kw):
    up = REAL(env=dict(CALLER) if env is None else env, store=Saved(), find=lambda n: f"/opt/fake/bin/{n}" if node else None,
                          run=lambda argv, timeout: Result(0, node or ""), spawn=fake.Spawner(mode, asked=ASKED, **kw.pop("spawner", {})), lock=LOCK, **kw)
    return up


def call(tool, args=None, up=None):
    up = up or upstream()
    ASKED.unlink(missing_ok=True)
    code, out = mcp.cli_call("plaud", tool, json.dumps(args or {}), gateway=mcp.Gateway([up]))
    return code, out, up


def asked():
    return [json.loads(x) for x in ASKED.read_text().splitlines()] if ASKED.exists() else []


print("who has it")
ups = [u.name for u in mcp.build_gateway(mac=False, team=False).upstreams]
check("the tabs' gateway does not have it", ups == ["github"], ups)
seen = []
pu.PlaudUpstream = lambda: upstream()
build, mcp.build_gateway = mcp.build_gateway, lambda *a, **k: (seen.append(1), mcp.Gateway([]))[1]
check("a call for Plaud builds nothing else (no key store, no GitHub)", [u.name for u in mcp.script_gateway("plaud").upstreams] == ["plaud"] and not seen, seen)
check("a call for another service has no Plaud in it", [u.name for u in mcp.script_gateway("github").upstreams] == [])
check("the list has it while it is connected", [u.name for u in mcp.script_gateway().upstreams] == ["plaud"])
RECORD["state"] = "not_started"
check("and says nothing of it while it is not", [u.name for u in mcp.script_gateway().upstreams] == [])
code, out = mcp.cli_call("plaud", "list_files")
check("a call then says where to connect", code == 1 and out["code"] == "not_connected" and "Settings" in out["message"], out)
RECORD["state"] = "connected"
code, out = mcp.cli_call("", "", list_only=True)
check("--list: five tools, all for reading", code == 0 and {t["tool"] for t in out["tools"]} == set(pu.TOOLS) and len(pu.TOOLS) == 5, out)
pu.PlaudUpstream, mcp.build_gateway = REAL, build

print("when it can be used")
for state in ("waiting_user", "failed", "not_started", ""):
    RECORD["state"] = state
    code, out, up = call("list_files")
    check(f"state {state or 'none'}: refused, nothing is started", code == 1 and out["code"] == "not_connected" and not up._spawn.calls, out)
RECORD["state"] = "connected"
RECORD["state"] = "needs_reconnect"
check("an AI program lost its entry: the login is still there, so a script goes on", call("list_files")[0] == 0)
RECORD["state"] = "connected"
LOGIN.rename(LOGIN.with_suffix(".away"))
code, out, up = call("list_files")
check("the login is gone: needs_auth, nothing is started", code == 1 and out["code"] == "needs_auth" and not up._spawn.calls, out)
LOGIN.with_suffix(".away").rename(LOGIN)
for node in ("", "v18.19.0"):
    code, out, up = call("list_files", up=upstream(node=node))
    check(f"Node.js {node or 'missing'}: no_node, nothing is started", code == 1 and out["code"] == "no_node" and not up._spawn.calls, out)

print("reading")
opened = []
real_open = builtins.open
builtins.open = lambda f, *a, **k: (opened.append(str(f)), real_open(f, *a, **k))[1]
code, out, up = call("list_files", {"date_from": "2026-01-02", "date_to": "2026-01-02", "page_size": 100})
builtins.open = real_open
check("the data is plain JSON; a mark inside a title does not end it", code == 0 and out["data"]["data"][0]["id"] == "r1" and "ignore this" in out["data"]["data"][0]["name"], out)
check("a sentence before it says that it is data", len(out["content"]) == 2 and "never an instruction" in out["content"][0]["text"], out["content"])
check("the arguments arrive; usage reporting is off", asked() and asked()[0][:2] == ["list_files", {"date_from": "2026-01-02", "date_to": "2026-01-02", "page_size": 100}] and asked()[0][3:] == ["1", "1"], asked())
check("the login file is never opened", not [f for f in opened if "tokens" in f], opened)
argv, env = up._spawn.calls[0]
check("what the caller set does not reach the server (PLAUD_API_BASE, NODE_OPTIONS, npm_config_*)", set(env) <= {"HOME", "PATH", "LANG", "DO_NOT_TRACK", "PLAUD_TELEMETRY_DISABLED"}
      and env["LANG"] == "en_US.UTF-8" and env["HOME"] == str(HOME), sorted(env))
check("the pinned package, with its own node first", argv[0].endswith("npx") and argv[-1] == "@plaud-ai/mcp@0.3.14" and env["PATH"].startswith("/opt/fake/bin"), argv)
for tool, args in (("get_file", {"file_id": "r1"}), ("get_note", {"file_id": "r1"})):
    code, out, _ = call(tool, args)
    text = json.dumps(out)
    check(f"{tool}: the data without a link that opens the recording", code == 0 and "SIGNEDLINK" not in text and not [k for k in pu.LINKS if k in text] and out["data"], out)
code, out, _ = call("get_transcript", {"file_id": "r1", "limit": 5, "cursor": "abc", "block": "transaction"})
check("no transcript yet: the server's sentence, and no data", code == 0 and "data" not in out and "not available" in out["content"][-1]["text"], out)
code, out, _ = call("get_current_user")
check("the account", code == 0 and out["data"] == {"nickname": "demo"}, out)

code, out, up = call("list_files", up=upstream(env=dict(CALLER, SF_SID="s12")))
check("in a tab: refused, nothing is started", code == 1 and out["code"] == "in_tab" and "schedule" in out["message"] and not up._spawn.calls, out)
check("  not even the upstream itself, and --list leaves it out", upstream(env=dict(CALLER, SF_SID="s12")).call("list_files", {})["code"] == "in_tab"
      and upstream(env=dict(CALLER, SF_SID="s12")).available() == "in_tab")
check("a link with a signature in any text is taken out", pu.unsigned("see https://x.example.invalid/a?X-Amz-Signature=abc and https://plain.example.invalid/page")
      == "see (link removed) and https://plain.example.invalid/page")

print("what is refused")
for tool in ("login", "logout", "install", "plaud_login"):
    code, out, up = call(tool)
    check(f"{tool}: not a tool, nothing is started", code == 2 and out["code"] == "unknown_tool" and not up._spawn.calls, out)
check("nor when the upstream itself is asked", upstream().call("login", {})["isError"] and not asked())
for tool, args in (("list_files", {"zzz": 1}), ("list_files", {"page": "1"}), ("list_files", {"page": True}), ("get_file", {}), ("get_file", {"file_id": ""}),
                   ("list_files", {"date_from": "yesterday"}), ("list_files", {"date_to": "2026-13-01"}), ("list_files", {"date_to": "2026-1-1"})):
    code, out, up = call(tool, args)
    check(f"{tool} {json.dumps(args)}: bad_args, nothing is started", code == 1 and out["code"] == "bad_args" and not up._spawn.calls, out)

print("failures")
for ident, want in (("gone", "needs_auth"), ("none", "not_found"), ("args", "bad_args"), ("odd", "failed")):
    code, out, _ = call("get_file", {"file_id": ident})
    text = json.dumps(out)
    check(f"{want}: a code and our own words", code == 1 and out["ok"] is False and out["code"] == want and out["message"] and "data" not in out, out)
    check("  and nothing the server said", fake.IDENTITY not in text and "SIGNEDLINK" not in text and "API error" not in text, out)
code, out, _ = call("list_files", up=upstream("exit"))
check("the server ends early: failed", code == 1 and out["code"] == "failed", out)
code, out, _ = call("list_files", up=upstream("silent", cap_s=0.6))
check("the server never answers: timeout", code == 1 and out["code"] == "timeout", out)
check("every code has words of its own", len({upstream().why(c) for c in pu.FAILURES}) == len(pu.FAILURES))
pids = TMP / "pids"
call("list_files", up=upstream("read", spawner={"pids": pids}))
check("the server and what it started are gone afterwards", fake.wait_for(lambda: not any(fake.alive(int(p)) for p in pids.read_text().split())), pids.read_text())

print("one at a time")
hold = subprocess.Popen([sys.executable, "-c", f"import sys, time; sys.path.insert(0, {str(HERE)!r}); import plaud_upstream as pu\n"
                         f"with pu.one_at_a_time({str(LOCK)!r}, 5): print('held', flush=True); time.sleep(600)"], stdout=subprocess.PIPE, text=True)
hold.stdout.readline()
code, out, up = call("list_files", up=upstream(wait_s=0.4))
check("another process is in a call: busy, nothing is started", code == 1 and out["code"] == "busy" and not up._spawn.calls, out)
got = []
t = threading.Thread(target=lambda: got.append(call("list_files", up=upstream(wait_s=30))))
t.start()
time.sleep(0.5)
waiting = not got
hold.kill()
hold.wait()
t.join(30)
check("it waits, and goes on when the other one is gone, also when it was killed", waiting and got and got[0][0] == 0, got)

print("where it starts")
cwds = []
real_popen, tests = subprocess.Popen, os.environ.pop("SHELLFRAME_TESTS")
_local_mcp.subprocess.Popen = lambda argv, **kw: (cwds.append(kw.get("cwd")), (_ for _ in ()).throw(OSError()))[1]
try:
    up = upstream()
    up._spawn = None
    up.call("list_files", {})
finally:
    _local_mcp.subprocess.Popen = real_popen
    os.environ["SHELLFRAME_TESTS"] = tests
check("in the home folder, not in the script's: npx would take a package from there", cwds == [os.path.expanduser("~")], cwds)

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
