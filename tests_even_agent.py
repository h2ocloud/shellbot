#!/usr/bin/env python3
"""The Even Realities endpoint (even_agent.py, even_store.py, even_cli.py, even_supervisor.py, api_even.py).

Everything runs on loopback with a fake runner, or with a fake `claude` script that speaks the stream-json
protocol (so the real runner code, process group kill and the init guard are exercised without a model).
Tokens are made in process; no real address, name or login is used. Run: .venv/bin/python tests_even_agent.py
"""
import ast
import http.client
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SHELLFRAME_EVEN_TOKEN_BACKEND"] = "file"          # never the Keychain from a test

import api_host  # noqa: E402
import even_agent as EA  # noqa: E402
import even_cli  # noqa: E402
import even_store as ES  # noqa: E402
import even_supervisor  # noqa: E402
import sf_config  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def ts(a, b, c):                      # an address in the Tailscale range, built here so no literal address is in the file
    return ".".join(str(x) for x in (100, a, b, c))


def lan(a, b):
    return ".".join(str(x) for x in (192, 168, a, b))


TMP = Path(tempfile.mkdtemp(prefix="even-test-"))
CFG = {"agent_roster": {
    "demo": {"label": "Demo Bot", "responsibility": "Helps with demo questions", "bot": {"avatar": {}}},
    "far": {"label": "Far Bot", "bot": {"external": {"kind": "webhook"}}},
    "plain": {"label": "Plain Role"},
}}
sf_config.config_file().parent.mkdir(parents=True, exist_ok=True)
sf_config.config_file().write_text(json.dumps(CFG), encoding="utf-8")


class Client:
    def __init__(self, port):
        self.port = port

    def call(self, method, path, token=None, body=None, raw=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = dict(headers or {})
        if token:
            h["Authorization"] = f"Bearer {token}"
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        if data is not None:
            h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        payload = r.read()
        out = (r.status, dict(r.getheaders()), payload)
        c.close()
        return out

    def chat(self, token, text):
        st, hd, pl = self.call("POST", "/v1/chat/completions", token,
                               {"model": "openclaw", "messages": [{"role": "user", "content": text}]})
        return st, hd, json.loads(pl) if pl else {}


def serve(store, runner=None, settings=None, log=None):
    srv = EA.make_server("127.0.0.1", 0, store, runner=runner, log=log, settings=settings)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, Client(srv.server_address[1])


def fresh_state(name):
    sd = TMP / name
    return sd, ES.Store(sd)


# a fake runner: answers, remembers every request, mints a new session id per call
class FakeRunner:
    def __init__(self):
        self.reqs, self.n = [], 0

    def __call__(self, req, conn_id):
        self.reqs.append((req, conn_id))
        self.n += 1
        return EA.RunResult(True, text=f"reply {self.n}: {req.prompt}", session_id=f"sess-{conn_id}-{self.n}")


# ── the HTTP surface ───────────────────────────────────────────────────────
print("routes and auth")
sd, store = fresh_state("http")
row, token = ES.create_connection("Office Mac", "demo", sd, CFG)
row2, token2 = ES.create_connection("Second", "Demo Bot", sd, CFG)
fake = FakeRunner()
logf = sd / "even_agent.log"
srv, cl = serve(store, fake, log=EA.Log(logf))

st, hd, pl = cl.call("GET", "/v1/models", token)
body = json.loads(pl)
check("GET /v1/models 200 with the model list", st == 200 and body["object"] == "list"
      and body["data"] == [{"id": "shellframe"}] and all(isinstance(m["id"], str) and m["id"] for m in body["data"]))
check("…as JSON with a charset", hd.get("Content-Type") == "application/json; charset=utf-8")
check("models: a query string is ignored", cl.call("GET", "/v1/models?x=1", token)[0] == 200)
for tok, label in ((None, "missing"), ("wrong-" + token, "wrong")):
    check(f"models with a {label} token: 401", cl.call("GET", "/v1/models", tok)[0] == 401)
    check(f"chat with a {label} token: 401, runner not called",
          cl.call("POST", "/v1/chat/completions", tok, {"messages": [{"role": "user", "content": "hi"}]})[0] == 401
          and not fake.reqs)
check("a Basic header is no token", cl.call("GET", "/v1/models", headers={"Authorization": "Basic " + token})[0] == 401)

st, hd, js = cl.chat(token, "hello there")
msg = js["choices"][0]["message"]
check("chat: 200, JSON, non-empty content", st == 200 and hd["Content-Type"].startswith("application/json")
      and msg["role"] == "assistant" and msg["content"].strip())
check("chat: the OpenAI shape", js["object"] == "chat.completion" and js["model"] == "shellframe"
      and js["choices"][0]["finish_reason"] == "stop" and js["id"].startswith("chatcmpl-") and isinstance(js["created"], int))

cl.call("POST", "/v1/chat/completions", token, {"messages": [
    {"role": "system", "content": "ignored"}, {"role": "user", "content": "first"},
    {"role": "assistant", "content": "x"},
    {"role": "user", "content": [{"type": "text", "text": "part one"}, {"type": "image_url", "image_url": {}},
                                 {"type": "text", "text": "part two"}]}]})
check("parts content: only the last user message, its text parts joined",
      fake.reqs[-1][0].prompt == "part one\npart two", fake.reqs[-1][0].prompt)
cl.chat(token, "plain string")
check("string content reaches the runner", fake.reqs[-1][0].prompt == "plain string")
before = len(fake.reqs)
st, _, js = cl.chat(token, "   ")
check("empty text: 200 with a short line, no runner call",
      st == 200 and js["choices"][0]["message"]["content"] == EA.MSG_EMPTY and len(fake.reqs) == before)
st, _, pl = cl.call("POST", "/v1/chat/completions", token, raw=b"not json")
check("a body that is not JSON: 200 with a short line", st == 200 and EA.MSG_EMPTY in pl.decode())

for path, method in (("/v1/models/", "GET"), ("/v1/chat/completions/", "POST"), ("/nope", "GET"), ("/", "GET"),
                     ("/v1/chat/completions", "GET"), ("/v1/models", "POST"), ("/v1/models", "DELETE")):
    st, hd, pl = cl.call(method, path, token, body={} if method == "POST" else None)
    check(f"{method} {path}: 404 JSON, no redirect", st == 404 and "Location" not in hd
          and json.loads(pl)["error"], (st, hd))
big = b'{"messages":[{"role":"user","content":"' + b"a" * (EA.MAX_BODY + 10) + b'"}]}'
check("a body over 64 KB: 413", cl.call("POST", "/v1/chat/completions", token, raw=big)[0] == 413)
check("…checked after the token (no token: 401)", cl.call("POST", "/v1/chat/completions", None, raw=big)[0] == 401)

print("a new conversation, and the session")
store.update(row["id"], session_id="")
store.update(row2["id"], session_id="")
fake2 = FakeRunner()
srv2, cl2 = serve(store, fake2)
cl2.chat(token, "one")
s1 = store.find(row["id"])["session_id"]
cl2.chat(token, "two")
s2 = store.find(row["id"])["session_id"]
cl2.chat(token, "three")
s3 = store.find(row["id"])["session_id"]
check("a first call makes a session (--session-id), the next ones resume the stored id",
      not fake2.reqs[0][0].resume and fake2.reqs[1][0].resume and fake2.reqs[1][0].session_id == s1
      and fake2.reqs[2][0].session_id == s2, [(r.resume, r.session_id) for r, _ in fake2.reqs])
check("the session id is stored after every successful call", len({s1, s2, s3}) == 3 and s3 == "sess-" + row["id"] + "-3")
cl2.chat(token2, "other connection")
check("two connections stay independent", store.find(row2["id"])["session_id"].startswith("sess-" + row2["id"])
      and store.find(row["id"])["session_id"] == s3 and not fake2.reqs[-1][0].resume)
n = len(fake2.reqs)
for phrase in ("新對話", " /new "):
    st, _, js = cl2.chat(token, phrase)
    check(f"reset phrase {phrase.strip()!r}: session dropped, 「已開始新對話。」, no runner call",
          js["choices"][0]["message"]["content"] == EA.MSG_NEW and store.find(row["id"])["session_id"] == ""
          and len(fake2.reqs) == n)
    cl2.chat(token, "again")
    n = len(fake2.reqs)
check("after a reset the next call starts a new session", not fake2.reqs[-1][0].resume)
check("the other connection's session was not touched by that reset", store.find(row2["id"])["session_id"] != "")
check("the persona and the read-only rules are in the system prompt, the style can be replaced",
      "Demo Bot" in fake2.reqs[0][0].system_prompt and "Helps with demo questions" in fake2.reqs[0][0].system_prompt
      and "唯讀" in fake2.reqs[0][0].system_prompt and "200" in fake2.reqs[0][0].system_prompt)
srv3, cl3 = serve(store, fake2, settings=lambda: dict(EA.DEFAULT_SETTINGS, style_prompt="STYLE-X"))
cl3.chat(token, "x")
check("style_prompt replaces the style, not the read-only rules", "STYLE-X" in fake2.reqs[-1][0].system_prompt
      and "200" not in fake2.reqs[-1][0].system_prompt and "唯讀" in fake2.reqs[-1][0].system_prompt)
check("the working folder is the connection's own, inside the state folder",
      os.path.realpath(fake2.reqs[0][0].cwd).startswith(os.path.realpath(sd) + os.sep)
      and fake2.reqs[0][0].cwd.endswith(os.path.join(row["id"], "workspace")))
check("the request carries the default model and timeout", fake2.reqs[0][0].model == "sonnet"
      and fake2.reqs[0][0].timeout_s == 90)

print("a busy connection, a failing runner")
gate = threading.Event()


def slow(req, conn_id):
    gate.wait(5)
    return EA.RunResult(True, text="late", session_id="s")


srv4, cl4 = serve(store, slow, settings=lambda: dict(EA.DEFAULT_SETTINGS, lock_wait_s=0.3))
first = threading.Thread(target=lambda: cl4.chat(token, "slow one"))
first.start()
time.sleep(0.2)
st, _, js = cl4.chat(token, "second while busy")
check("a second call while one runs: 200 and 「上一句還在處理」", st == 200
      and js["choices"][0]["message"]["content"] == EA.MSG_BUSY)
gate.set()
first.join()
for err, want in (("timeout", EA.MSG_TIMEOUT), ("guard", EA.MSG_GUARD), ("error", EA.MSG_FAIL)):
    s5, c5 = serve(store, lambda req, cid, e=err: EA.RunResult(False, error=e))
    st, _, js = c5.chat(token, "q")
    check(f"runner error {err}: HTTP 200 with a short Chinese line", st == 200
          and js["choices"][0]["message"]["content"] == want)


def boom(req, conn_id):
    raise RuntimeError("secret text should not be logged")


lg = sd / "boom.log"
s6, c6 = serve(store, boom, log=EA.Log(lg))
st, _, js = c6.chat(token, "q")
check("a runner that raises: 200 with a short line, and the log has the class only",
      st == 200 and js["choices"][0]["message"]["content"] == EA.MSG_FAIL
      and "RuntimeError" in lg.read_text() and "secret text" not in lg.read_text())
calls = {"n": 0}


def lost(req, conn_id):
    calls["n"] += 1
    if req.resume:
        return EA.RunResult(False, error="resume")
    return EA.RunResult(True, text="fresh start", session_id="brand-new")


store.update(row["id"], session_id="old-gone-session")
s7, c7 = serve(store, lost)
st, _, js = c7.chat(token, "q")
check("a session that is gone: one new session, reply prefixed with 「先前的對話接不上」, new id stored",
      js["choices"][0]["message"]["content"].startswith(EA.MSG_LOST) and "fresh start" in js["choices"][0]["message"]["content"]
      and store.find(row["id"])["session_id"] == "brand-new" and calls["n"] == 2)

print("a pluggable backend")


class FakeBackend(EA.Backend):
    def __init__(self):
        self.seen, self.resets = [], []

    def handle(self, conn, text):
        self.seen.append((conn["id"], text))
        if text == "explode":
            raise RuntimeError("private words")
        return "" if text == "silent" else f"backend says {text}"

    def reset(self, conn):
        self.resets.append(conn["id"])


fb = FakeBackend()
lgb = sd / "backend.log"
srvb = EA.make_server("127.0.0.1", 0, store, backend=fb, log=EA.Log(lgb))
threading.Thread(target=srvb.serve_forever, daemon=True).start()
cb = Client(srvb.server_address[1])
st, hd, js = cb.chat(token, "hello glasses")
check("a fake backend answers through the same routes and auth",
      st == 200 and js["choices"][0]["message"]["content"] == "backend says hello glasses"
      and fb.seen == [(row["id"], "hello glasses")])
check("the backend is not asked for empty text; the reset phrase goes to its reset(), not handle()",
      cb.chat(token, "  ")[2]["choices"][0]["message"]["content"] == EA.MSG_EMPTY
      and cb.chat(token, "新對話")[2]["choices"][0]["message"]["content"] == EA.MSG_NEW
      and fb.resets == [row["id"]] and len(fb.seen) == 1)
check("a backend that raises or answers nothing: 200 with the short failure line, the log has the class only",
      cb.chat(token, "explode")[2]["choices"][0]["message"]["content"] == EA.MSG_FAIL
      and cb.chat(token, "silent")[2]["choices"][0]["message"]["content"] == EA.MSG_FAIL
      and "RuntimeError" in lgb.read_text() and "private words" not in lgb.read_text())
check("401 still comes before the backend", cb.call("POST", "/v1/chat/completions", None,
                                                    {"messages": [{"role": "user", "content": "x"}]})[0] == 401
      and len(fb.seen) == 3)
check("the default backend picks per connection: this readonly row gets the headless one",
      EA.Agent(store).backend._for(row).__class__ is EA.HeadlessBackend)

print("secrets and the log")
logtext = logf.read_text(encoding="utf-8")
statetext = (sd / "connections.json").read_text(encoding="utf-8")
check("the token is in neither the log nor the state file", token not in logtext and token not in statetext
      and token2 not in statetext)
check("only the sha256 is stored", ES.hash_token(token) in statetext and ES.hash_token(token2) in statetext)
check("the message text is not in the log", "hello there" not in logtext and "plain string" not in logtext)
check("the log has time, connection id, route, status, latency and prompt length",
      re.search(r"^\d{4}-\d\d-\d\dT[\d:]+ conn=" + row["id"] + r" POST /v1/chat/completions 200 \d+ms len=11$", logtext, re.M)
      and re.search(r"conn=- GET /v1/models 401 \d+ms len=0", logtext))
check("no header value is in the log", "Bearer" not in logtext and "Authorization" not in logtext)
check("connections.json is 0600", stat.S_IMODE(os.stat(sd / "connections.json").st_mode) == 0o600)
check("the token is readable back from the file backend (0600), and nothing else holds it",
      ES.read_token(sd, row["id"]) == token
      and stat.S_IMODE(os.stat(sd / "tokens" / row["id"]).st_mode) == 0o600)
many = EA.Log(TMP / "rot.log")
for i in range(2):
    many.write("x" * 600000)
many.write("after")
check("the log rotates at 1 MB and keeps one old copy", (TMP / "rot.log.1").exists()
      and "after" in (TMP / "rot.log").read_text())

# ── the real runner against a fake claude ──────────────────────────────────
print("the runner: argv, environment, init guard, timeout")
req = EA.RunRequest("p", "sid-1", False, str(TMP), "SYS", "sonnet", 90)
want = ["claude", "-p", "--restricted", "--strict-mcp-config", "--tools", "Read,Grep,Glob,WebSearch",
        "--disable-slash-commands", "--permission-mode", "default", "--model", "sonnet",
        "--output-format", "stream-json", "--verbose", "--append-system-prompt", "SYS", "--session-id", "sid-1"]
check("argv is exactly the read-only flag set", EA.build_argv(req) == want, EA.build_argv(req))
check("a resume uses --resume and no --session-id",
      EA.build_argv(EA.RunRequest("p", "sid-1", True, "x", "SYS", "sonnet", 9))[-2:] == ["--resume", "sid-1"]
      and "--session-id" not in EA.build_argv(EA.RunRequest("p", "sid-1", True, "x", "SYS", "sonnet", 9)))
flat = " ".join(EA.build_argv(req)).lower()
check("argv never names opus, bypass, WebFetch, Bash, Edit, Write, Task, Agent, --add-dir or --mcp-config",
      not any(w in flat for w in ("opus", "bypass", "dangerously", "webfetch", "bash", "edit", "write",
                                  "task", "agent", "--add-dir", "--mcp-config", "allowedtools")), flat)
check("the default model is sonnet", EA.load_settings({})["model"] == "sonnet"
      and EA.DEFAULT_SETTINGS["model"] == "sonnet")
check("a model with opus in it is ignored", EA.load_settings({"even_agent": {"model": "claude-opus-5"}})["model"] == "sonnet"
      and EA.load_settings({"even_agent": {"model": "haiku"}})["model"] == "haiku")
check("port and timeout are checked", EA.load_settings({"even_agent": {"port": 99999, "timeout_s": 1}})["port"] == 18790
      and EA.load_settings({"even_agent": {"port": "1234"}})["port"] == 1234
      and EA.load_settings({"even_agent": {"port": 1234, "timeout_s": 30}})["timeout_s"] == 30)
os.environ["SHELLFRAME_DEMO_SECRET"] = "must-not-pass"
os.environ["ANTHROPIC_API_KEY"] = "must-not-pass"
env = EA.build_env()
check("the child's environment is the allowlist only", set(env) <= set(EA.ENV_ALLOW) and "ANTHROPIC_API_KEY" not in env
      and "SHELLFRAME_DEMO_SECRET" not in env and "CLAUDE_CONFIG_DIR" not in env)

FAKE_DIR = TMP / "fake"
FAKE_DIR.mkdir()
CTL, CALLS, CHILD, MARK = FAKE_DIR / "ctl.json", FAKE_DIR / "calls.jsonl", FAKE_DIR / "child.pid", FAKE_DIR / "after-init"
FAKE = FAKE_DIR / "claude"
FAKE.write_text(f"""#!{sys.executable}
import json, os, subprocess, sys, time
ctl = json.load(open({str(CTL)!r}))
mode = ctl["mode"]
argv = sys.argv[1:]
prompt = sys.stdin.read()
open({str(CALLS)!r}, "a").write(json.dumps({{"argv": argv, "cwd": os.getcwd(), "env": sorted(os.environ), "prompt": prompt}}) + "\\n")
sid = argv[argv.index("--resume") + 1] if "--resume" in argv else argv[argv.index("--session-id") + 1]
def emit(o): print(json.dumps(o), flush=True)
if mode == "resume_gone" and "--resume" in argv:
    emit({{"type": "result", "subtype": "error_during_execution", "is_error": True, "session_id": sid,
          "errors": ["No conversation found with session ID: " + sid], "startup_failure_reason": "resume_target_not_found"}})
    sys.exit(0)
tools, mcp, pm = ["Read", "Grep", "Glob", "WebSearch"], [], "default"
if mode == "bash": tools = ["Bash", "Read"]
if mode == "mcp": mcp = [{{"name": "x", "status": "connected"}}]
if mode == "bypass": pm = "bypassPermissions"
if mode != "noinit":
    emit({{"type": "system", "subtype": "init", "tools": tools, "mcp_servers": mcp, "permissionMode": pm, "session_id": sid}})
if mode in ("bash", "mcp", "bypass"):
    time.sleep(1.5)
    open({str(MARK)!r}, "w").write("ran")
if mode == "hang":
    child = subprocess.Popen(["sleep", "60"])
    open({str(CHILD)!r}, "w").write(str(child.pid))
    time.sleep(60)
if mode == "fail": sys.exit(1)
emit({{"type": "result", "subtype": "success", "is_error": False, "result": ctl.get("reply", "fake answer"),
      "session_id": ctl.get("new_sid") or sid}})
""", encoding="utf-8")
FAKE.chmod(0o755)


def run(mode, **kw):
    CTL.write_text(json.dumps(dict(mode=mode, **kw)))
    return EA.run_claude(EA.RunRequest("hello", "sid-9", mode == "resume_gone", str(FAKE_DIR), "SYS", "sonnet", 20),
                         claude_bin=str(FAKE))


r = run("ok")
check("the runner returns the result text and the session id", r.ok and r.text == "fake answer" and r.session_id == "sid-9", r)
rec = json.loads(CALLS.read_text().splitlines()[-1])
check("the prompt arrives on stdin, never in argv", rec["prompt"] == "hello" and "hello" not in rec["argv"])
check("the child ran with the allowlisted environment", set(rec["env"]) <= set(EA.ENV_ALLOW) | {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"}
      and "SHELLFRAME_DEMO_SECRET" not in rec["env"], rec["env"])
logrun = TMP / "run.log"
CTL.write_text(json.dumps({"mode": "ok"}))
EA.run_claude(EA.RunRequest("q", "sid-10", False, str(FAKE_DIR), "SYS", "sonnet", 20), log=EA.Log(logrun), conn_id="cid", claude_bin=str(FAKE))
check("the log records what the init guard saw (4 tools, 0 MCP servers)",
      "init-guard ok tools=Glob,Grep,Read,WebSearch mcp=0 mode=default" in logrun.read_text())
for mode in ("bash", "mcp", "bypass"):
    if MARK.exists():
        MARK.unlink()
    t0 = time.time()
    r = run(mode)
    check(f"init guard: an init event with {mode} is refused and the process is killed", not r.ok and r.error == "guard", r)
    time.sleep(1.8)
    check(f"…it never got past the init event ({mode})", not MARK.exists())
r = run("noinit")
check("a result with no init event is never trusted", not r.ok and r.error == "guard", r)
check("check_init: the four tools pass", EA.check_init({"tools": ["Read", "Grep", "Glob", "WebSearch"], "mcp_servers": [],
                                                          "permissionMode": "default"}) is None)
check("check_init: a subset passes", EA.check_init({"tools": ["Read"], "mcp_servers": [], "permissionMode": "default"}) is None)
check("check_init: Bash, WebFetch, an MCP server, another mode, missing keys are all refused",
      all(EA.check_init(e) for e in (
          {"tools": ["Read", "Bash"], "mcp_servers": [], "permissionMode": "default"},
          {"tools": ["WebFetch"], "mcp_servers": [], "permissionMode": "default"},
          {"tools": ["Read"], "mcp_servers": [{"name": "m"}], "permissionMode": "default"},
          {"tools": ["Read"], "mcp_servers": [], "permissionMode": "acceptEdits"},
          {"tools": ["Read"], "mcp_servers": []}, {"mcp_servers": [], "permissionMode": "default"},
          {"tools": ["Read"], "permissionMode": "default"})))
r = run("resume_gone")
check("a resume of a session that is gone is told apart from other errors", not r.ok and r.error == "resume", r)
r = run("fail")
check("a runner that exits without an answer: error", not r.ok and r.error == "error", r)
CTL.write_text(json.dumps({"mode": "fail"}))
r = EA.run_claude(EA.RunRequest("x", "sid-12", True, str(FAKE_DIR), "SYS", "sonnet", 20), claude_bin=str(FAKE))
check("a resumed call that fails for another reason is not taken for a lost session", not r.ok and r.error == "error", r)
CTL.write_text(json.dumps({"mode": "hang"}))
t0 = time.time()
r = EA.run_claude(EA.RunRequest("x", "sid-11", False, str(FAKE_DIR), "SYS", "sonnet", 1.5), claude_bin=str(FAKE))
took = time.time() - t0
check("a runner past its timeout is killed and reported", not r.ok and r.error == "timeout" and took < 12, (r, took))
time.sleep(0.5)
child = int(CHILD.read_text())
try:
    os.kill(child, 0)
    alive = True
except OSError:
    alive = False
check("…the whole process group goes, a child it started included", not alive)
srvh, clh = serve(store, lambda req, cid: EA.run_claude(req, None, cid, claude_bin=str(FAKE)),
                  settings=lambda: dict(EA.DEFAULT_SETTINGS, timeout_s=1.5))
CTL.write_text(json.dumps({"mode": "hang"}))
st, _, js = clh.chat(token, "hang please")
check("through HTTP a timeout is 200 with 「處理逾時」", st == 200 and js["choices"][0]["message"]["content"] == EA.MSG_TIMEOUT)
CTL.write_text(json.dumps({"mode": "ok", "reply": "# Title\n```\ncode\n```\n|a|b|\n|---|---|\nhello"}))
store.update(row["id"], session_id="")
st, _, js = clh.chat(token, "shape it")
shaped = js["choices"][0]["message"]["content"]
check("the reply is shaped for the glasses: no fence lines, no table separator, no leading #",
      "```" not in shaped and "---" not in shaped and not shaped.startswith("#") and "hello" in shaped, shaped)
check("the reply is capped at 1500 characters", len(EA.shape_reply("x" * 5000)) == 1500)
CTL.write_text(json.dumps({"mode": "resume_gone"}))
store.update(row["id"], session_id="gone-id")
CTL.write_text(json.dumps({"mode": "resume_gone", "reply": "recovered"}))
st, _, js = clh.chat(token, "talk")
check("end to end: a gone session starts a new one once",
      js["choices"][0]["message"]["content"].startswith(EA.MSG_LOST) and "recovered" in js["choices"][0]["message"]["content"]
      and store.find(row["id"])["session_id"] not in ("", "gone-id"))
cwd_seen = json.loads(CALLS.read_text().splitlines()[-1])["cwd"]
check("the real runner's cwd is the connection's workspace",
      os.path.realpath(cwd_seen) == os.path.realpath(ES.workspace_dir(sd, row["id"])))

# ── the Tailscale address ──────────────────────────────────────────────────
print("the Tailscale address")
check("100.64.0.0/10 is accepted at both ends", EA.is_tailscale_ip(ts(64, 0, 0)) and EA.is_tailscale_ip(ts(127, 255, 254)))
check("…and nothing around it", not any(EA.is_tailscale_ip(x) for x in (
    ts(63, 255, 255), ts(128, 0, 1), lan(1, 5), "127.0.0.1", "0.0.0.0", "::1", "", "x")))
mine, other = ts(101, 102, 103), lan(1, 20)
ifconfig = f"""lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet {other} netmask 0xffffff00 broadcast {lan(1, 255)}
utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1280
\tinet {mine} --> {mine} netmask 0xffffffff
"""
ipconfig = f"""Ethernet adapter Tailscale:
   Connection-specific DNS Suffix  . :
   IPv4 Address. . . . . . . . . . . : {mine}
   Subnet Mask . . . . . . . . . . . : 255.255.255.255
Ethernet adapter LAN:
   IPv4 Address. . . . . . . . . . . : {other}
"""
check("ifconfig text: the Tailscale address, not the LAN one", EA.parse_interface_text(ifconfig) == mine)
check("ipconfig text: the Tailscale address", EA.parse_interface_text(ipconfig) == mine)
check("text with no such address: None", EA.parse_interface_text(f"inet {other}\ninet 127.0.0.1") is None)


class R:
    def __init__(self, out):
        self.stdout, self.returncode = out, 0


def fake_run(table):
    def _run(argv, **kw):
        for key, out in table.items():
            if argv[0].endswith(key):
                if isinstance(out, Exception):
                    raise out
                return R(out)
        raise FileNotFoundError(argv[0])
    return _run


check("the CLI's answer is used when it is a Tailscale address",
      EA.resolve_tailscale_ip(fake_run({"tailscale": mine + "\n"}), lambda n: "/x/tailscale") == mine)
check("a CLI answer outside the range is not trusted; the interface list is the fallback",
      EA.resolve_tailscale_ip(fake_run({"tailscale": other + "\n", "ifconfig": ifconfig}), lambda n: "/x/tailscale") == mine)
check("no CLI and no interface: None",
      EA.resolve_tailscale_ip(fake_run({"tailscale": FileNotFoundError(), "ifconfig": "inet 127.0.0.1"}), lambda n: None) is None)

print("serve: waits for the address, binds, rebinds")
ssd = TMP / "serve"
addrs = [None, None, "127.0.0.1"]
state = {"i": 0}


def resolver():
    v = addrs[min(state["i"], len(addrs) - 1)]
    state["i"] += 1
    return v


old = (EA.RETRY_S, EA.RECHECK_S)
EA.RETRY_S, EA.RECHECK_S = 0.2, 0.2
stop = threading.Event()
# port 0 would fall back to the configured port; pick a free one instead
import socket  # noqa: E402
sock = socket.socket()
sock.bind(("127.0.0.1", 0))
free = sock.getsockname()[1]
sock.close()
th = threading.Thread(target=lambda: EA.serve(ssd, port_override=free, stop=stop, resolve=resolver, say=lambda m: None))
th.start()
deadline = time.time() + 6
while time.time() < deadline and not (ssd / "even_agent.addr").exists():
    time.sleep(0.1)
check("no address yet: it keeps retrying, then binds when one appears",
      (ssd / "even_agent.addr").exists() and (ssd / "even_agent.addr").read_text().strip() == f"127.0.0.1:{free}")
st, _, _ = Client(free).call("GET", "/v1/models")
check("the bound endpoint answers (401 without a token)", st == 401)
check("the pidfile names this process", (ssd / "even_agent.pid").read_text().split()[0] == str(os.getpid()))
state["i"] = 99
addrs.append(None)
stop.set()
th.join(10)
EA.RETRY_S, EA.RECHECK_S = old
check("stopping removes the pidfile and the address file",
      not (ssd / "even_agent.pid").exists() and not (ssd / "even_agent.addr").exists())
try:
    Client(free).call("GET", "/v1/models")
    closed = False
except OSError:
    closed = True
check("…and the port is closed", closed)
check("no running instance is found for a pid that is not the endpoint",
      EA.running_instance(TMP / "serve") is None)
(TMP / "serve" / "even_agent.pid").write_text(f"{os.getpid()}\n")
check("a pidfile naming some other process is not treated as the endpoint", EA.running_instance(TMP / "serve") is None)
check("stop_running does nothing to a process that is not the endpoint", EA.stop_running(TMP / "serve", say=lambda m: None) is False)

# ── connections and sfctl even ─────────────────────────────────────────────
print("connections and `sfctl even`")
sd2 = TMP / "cli"
for bad in ("", "  ", "Even Agent", "even ai", "MUSE", "Grok Bot", "hark pro", "Dot", "x" * 41):
    try:
        ES.create_connection(bad, "demo", sd2, CFG)
        ok = False
    except ValueError:
        ok = True
    check(f"name {bad!r} is refused", ok)
a_row, a_tok = ES.create_connection("Phone A", "demo", sd2, CFG)
for dup in ("Phone A", "phone a", " PHONE   A "):
    try:
        ES.create_connection(dup, "demo", sd2, CFG)
        ok = False
    except ValueError:
        ok = True
    check(f"a duplicate name {dup!r} is refused", ok)
for tgt in ("far", "plain", "nobody", ""):
    try:
        ES.create_connection("T" + tgt, tgt, sd2, CFG)
        ok = False
    except ValueError:
        ok = True
    check(f"target {tgt!r} (external, not a bot, unknown, empty) is refused", ok)
check("a bot is found by its label too", a_row["target"] == "demo" and ES.resolve_bot("demo bot", CFG) == "demo")
check("the state file lists the connection with no token", "token" not in a_row and a_row["token_sha256"] == ES.hash_token(a_tok)
      and len(a_tok) >= 43)
check("a token is unique each time", ES.new_token() != ES.new_token())

import io  # noqa: E402
import contextlib  # noqa: E402


def cli(*argv, sd=sd2, tty=False):
    old_tty = even_cli._tty
    even_cli._tty = lambda: tty
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            code = even_cli.main(list(argv), sd=sd)
    finally:
        even_cli._tty = old_tty
    return code, out.getvalue()


code, out = cli("list")
check("list shows id, name, target and no token", code == 0 and a_row["id"] in out and "Phone A" in out and "demo" in out
      and a_tok not in out and ES.hash_token(a_tok) not in out, out)
# `add` through the CLI needs the app's config for the bot list: the isolated test config has it
code, out = cli("add", "--name", "Phone B", "--target", "demo")
check("add prints the id and how to get the token, never the token", code == 0 and "sfctl even token" in out
      and "Phone B" in out, out)
b_row = ES.Store(sd2).find("Phone B")
b_tok = ES.read_token(sd2, b_row["id"])
check("…the token is in the store, not in the output", b_tok and b_tok not in out)
code, out = cli("add", "--name", "Muse", "--target", "demo")
check("add refuses a reserved name", code == 1 and out.startswith("ERR"), out)
code, out = cli("add", "--name", "Third", "--target", "nobody")
check("add refuses an unknown bot", code == 1, out)
code, out = cli("token", a_row["id"])
check("token refuses without a terminal and prints nothing secret", code == 1 and "terminal" in out and a_tok not in out, out)
code, out = cli("token", "Phone A", "--show")
check("token --show refuses without a terminal too", code == 1 and a_tok not in out)
proc = subprocess.run([sys.executable, str(HERE / "sfctl.py"), "even", "token", a_row["id"], "--show"],
                      capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30,
                      env=dict(os.environ, SHELLFRAME_EVEN_STATE_DIR=str(sd2)))
check("the real sfctl process refuses when its streams are not terminals",
      proc.returncode == 1 and a_tok not in proc.stdout + proc.stderr, proc.stdout + proc.stderr)
copied = {}
old_copy = even_cli.copy_to_clipboard
even_cli.copy_to_clipboard = lambda t: copied.setdefault("t", t) and True
code, out = cli("token", "Phone A", tty=True)
check("on a terminal the default copies to the clipboard and prints only 「copied」",
      code == 0 and out.strip() == "copied" and copied["t"] == a_tok and a_tok not in out)
code, out = cli("token", "Phone A", "--show", tty=True)
check("--show prints it on a terminal", code == 0 and out.strip() == a_tok)
even_cli.copy_to_clipboard = old_copy
ES.Store(sd2).update(a_row["id"], session_id="live")
code, out = cli("reset", "Phone A")
check("reset clears the session", code == 0 and ES.Store(sd2).find(a_row["id"])["session_id"] == "")
code, out = cli("status")
check("status says on/off, running, listening, count", "experimental_even_agent: off" in out and "not running" in out
      and "connections: 2" in out, out)
check("status never prints a token", a_tok not in out and b_tok not in out)
(wd := ES.workspace_dir(sd2, a_row["id"])).mkdir(parents=True, exist_ok=True)
(wd / "note.txt").write_text("x")
outside = TMP / "outside.txt"
outside.write_text("keep me")
code, out = cli("remove", "Phone A")
check("remove deletes the entry, the token and the working folder, and only those",
      code == 0 and ES.Store(sd2).find(a_row["id"]) is None and ES.read_token(sd2, a_row["id"]) is None
      and not (sd2 / "conns" / a_row["id"]).exists() and outside.exists() and ES.Store(sd2).find("Phone B"))
code, out = cli("remove", "nobody")
check("remove of an unknown connection says so", code == 1)
try:
    ES.safe_id("../../etc")
    ok = False
except ValueError:
    ok = True
check("an id is never a path", ok)
code, out = cli("stop")
check("stop with nothing running says so", code == 0 and "not running" in out)

# ── the app side ───────────────────────────────────────────────────────────
print("the app side: the switch, the child, no way in from outside")
src = (HERE / "main.py").read_text(encoding="utf-8")
tree = ast.parse(src)
default = next(n for n in tree.body if isinstance(n, ast.Assign) and any(
    isinstance(t, ast.Name) and t.id == "DEFAULT_CONFIG" for t in n.targets))
block = ast.get_source_segment(src, default)
check("DEFAULT_CONFIG: the switch is off", re.search(r'"experimental_even_agent":\s*False', block) is not None)
check("DEFAULT_CONFIG: the endpoint's own settings",
      '"even_agent": {"port": 18790, "model": "sonnet", "timeout_s": 90}' in block)
html = (HERE / "web" / "index.html").read_text(encoding="utf-8")
guide = json.loads((HERE / "guide.json").read_text(encoding="utf-8"))
entry = next((f for f in guide["features"] if f["id"] == "even-agent"), {})
check("the toggle is in Settings → Advanced with its data-guide mark",
      'id="setting-even-agent" data-guide="even-agent"' in html
      and html.index('id="setting-even-agent"') > html.index('id="settings-panel-advanced"')
      and "experimental_even_agent" in html)
check("guide.json has its entry, tied to the switch, in both languages",
      entry.get("flag") == "experimental_even_agent" and entry["title"]["en"] and entry["title"]["zh"]
      and entry["body"]["en"] and entry["body"]["zh"] and entry.get("open") == "settings:advanced")
ja = (HERE / "web" / "i18n_ja.js").read_text(encoding="utf-8")
check("en, zh and ja strings exist for the switch",
      len(re.findall(r"evenAgentLabel:", html)) == 2 and len(re.findall(r"evenAgentHint:", html)) == 2
      and "Even Realities glasses endpoint (experimental)" in ja)
check("main.py wires the mixin, the setting and the app's start and end",
      "EvenApiMixin" in src and "self._even_sync()" in src and "self._even_shutdown()" in src and "api._even_sync()" in src)
tree_even = ast.parse((HERE / "api_even.py").read_text(encoding="utf-8"))
methods = [m.name for c in tree_even.body if isinstance(c, ast.ClassDef) for m in c.body if isinstance(m, ast.FunctionDef)]
check("the mixin's public methods are exactly the panel's js_api names (tests_even_panel.py checks nothing else can reach them)",
      sorted(m for m in methods if not m.startswith("_")) == sorted(
          f"even_panel_{n}" for n in ("state", "set_lan", "copy_url", "copy_token", "regenerate", "create", "set_bots", "remove", "open")), methods)
sidecars = {n: (HERE / n).read_text(encoding="utf-8") for n in ("frame_link.py", "api_link.py", "api_server.py",
                                                                "api_remote.py", "link_ops.py", "bridge_telegram.py", "a2a_host.py")}
check("Frame Link, the HTTP API, A2A, Telegram and the sfctl dispatcher never mention the endpoint or its CLI",
      not any(re.search(r"even_(agent|cli|store|supervisor|panel)|_even_|\"even\"|'even'", t) for t in sidecars.values()),
      [n for n, t in sidecars.items() if re.search(r"even_(agent|cli|store)|_even_|\"even\"", t)])
sf = (HERE / "sfctl.py").read_text(encoding="utf-8")
check("sfctl handles `even` itself, before the command parser, and never sends it to the app",
      sf.index('sys.argv[1] == "even"') < sf.index("args = parser.parse_args()")
      and '_rpc("even' not in sf and "_rpc('even" not in sf)
agent_src = (HERE / "even_agent.py").read_text(encoding="utf-8")
check("the endpoint imports nothing of sfctl, A2A or the link code",
      not re.search(r"^\s*(import|from)\s+(sfctl|a2a_|frame_link|link_|api_|main)", agent_src, re.M))
check("the endpoint has no host option and never binds all interfaces",
      "--host" not in agent_src and '"0.0.0.0"' not in agent_src)

print("the supervisor")
sup_dir = TMP / "sup"
sup_dir.mkdir()
runs = sup_dir / "runs"
script = sup_dir / "child.py"
script.write_text(f"import time\nopen({str(runs)!r}, 'a').write('x')\ntime.sleep(0.3)\n")
old_b = even_supervisor.BACKOFF
even_supervisor.BACKOFF = (0.1,)
sup = even_supervisor.Supervisor(state_dir=sup_dir / "state", argv=[sys.executable, str(script)])
check("nothing starts until the switch is on", not runs.exists() and not sup.running)
sup.set_enabled(True)
end = time.time() + 20   # a busy computer can need seconds to start Python; an idle one is done in under one
while (count := len(runs.read_text()) if runs.exists() else 0) < 2 and time.time() < end:
    time.sleep(0.05)
check("a child that ends is started again", count >= 2, count)
sup.set_enabled(False)
time.sleep(0.4)
n1 = len(runs.read_text())
time.sleep(0.8)
check("switching off ends it and nothing starts again", len(runs.read_text()) == n1 and not sup.running)
sup.set_enabled(True)
sup.set_enabled(True)
time.sleep(0.5)
sup.stop()
even_supervisor.BACKOFF = old_b
check("switching on twice does not run two", sup._gen == 2)


class FakeSup:
    def __init__(self):
        self.calls = []

    def set_enabled(self, on):
        self.calls.append(on)

    def stop(self):
        self.calls.append("stop")


import api_even  # noqa: E402
cfg_now = {"settings": {"experimental_even_agent": False}}
api_host.bind({"load_config": lambda: cfg_now})


class T(api_even.EvenApiMixin):
    pass


real_sup = even_supervisor.Supervisor
even_supervisor.Supervisor = FakeSup
t = T()
check("switch off: no supervisor is even made", t._even_sync() is False and t._even_sup is None)
cfg_now["settings"]["experimental_even_agent"] = True
check("switch on: the child is wanted", t._even_sync() is True and t._even_sup.calls == [True])
cfg_now["settings"]["experimental_even_agent"] = False
t._even_sync()
check("switch off again: the child is not wanted", t._even_sup.calls == [True, False])
t._even_shutdown()
check("quitting the app ends it", t._even_sup.calls[-1] == "stop")
even_supervisor.Supervisor = real_sup

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
