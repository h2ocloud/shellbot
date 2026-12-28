#!/usr/bin/env python3
"""computer_upstream.py: the `mac_*` tools of the gateway, against a fake helper (a Unix socket server in a temp folder).

Proven: the feature is off by default and then only `mac_status` is offered, in two languages; with it on the
stage-1 tools are exactly status, request, wait, ask_human, stop, apps; `request` is sent as `session_request`, a `mode` from
the AI is never forwarded, nor anything off the schema; waiting_for_person tells the AI to call mac_wait; every
status the helper returns has a sentence and the right isError; a helper that is not running is started once (not
when its app is missing); a helper that never answers ends in an error within the timeout; not macOS is
"unsupported"; the gateway's `initialize` carries the guide only when the upstream is usable and `shellbot_status`
does not call an off feature broken; `sfctl computer help` prints the guide; the default opener and the default
socket refuse while tests run. Nothing real is started, opened or connected to.

Run: .venv/bin/python tests_computer_upstream.py
"""
import contextlib
import io
import json
import os
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SHELLFRAME_TESTS", "1")
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
import _mcp_fake_upstream as fake  # noqa: E402
import computer_upstream as cu  # noqa: E402
import shellbot_mcp as mcp  # noqa: E402
from connectors import secrets  # noqa: E402

passed = failed = 0
HAVE_UNIX = hasattr(socket, "AF_UNIX")
TMP = tempfile.mkdtemp(prefix="cu-")


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:400]}")


ON = {"enabled": True}
OFF = {"enabled": False}
STAGE1 = ["status", "request", "wait", "ask_human", "stop", "apps"]


def text_of(res):
    return "\n".join(c["text"] for c in res["content"])


def json_of(res):
    return json.loads(res["content"][1]["text"])


class FakeHelper:
    """Answers one NDJSON line with a canned reply (`replies[tool]`, else ok). `silent`: never answers."""

    def __init__(self, replies=None, silent=False):
        self.replies = replies or {}
        self.silent = silent
        self.requests = []
        self.connections = 0
        self.dir = tempfile.mkdtemp(prefix="h-", dir=TMP)
        self.path = os.path.join(self.dir, "h.sock")
        outer = self

        class H(socketserver.StreamRequestHandler):
            def handle(self):
                line = self.rfile.readline()
                try:
                    req = json.loads(line)
                except ValueError:
                    return
                outer.requests.append(req)
                if outer.silent:
                    time.sleep(3)
                    return
                body = outer.replies.get(req.get("tool"), {"ok": True, "status": "ok", "result": {}})
                body = body(req) if callable(body) else body
                self.wfile.write((json.dumps({"id": req.get("id"), **body}) + "\n").encode())

        class S(socketserver.ThreadingUnixStreamServer):
            daemon_threads = True

            def get_request(self):
                got = super().get_request()
                outer.connections += 1
                return got

        self.server = S(self.path, H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def up(helper=None, settings=ON, **kw):
    kw.setdefault("socket_path", helper.path if helper else os.path.join(TMP, "none.sock"))
    kw.setdefault("app_path", os.path.join(TMP, "no-such.app"))
    kw.setdefault("opener", lambda p: (_ for _ in ()).throw(AssertionError("the opener must not run")))
    kw.setdefault("platform", "darwin")
    kw.setdefault("timeout", 5.0)
    kw.setdefault("start_wait", 0.3)
    return cu.MacUpstream(settings=settings, **kw)


print("── pure parts")
g = cu.AI_GUIDE
check("the guide is at most 25 lines, plain text", len(g.splitlines()) <= 25 and g.isascii(), len(g.splitlines()))
check("the guide names the first call, the wait loop, background mode, approvals, the stop key and the 15 minutes",
      all(w in g for w in ("mac_status first", "mac_wait", "still_waiting", "Background mode", "commit", "Ctrl+Option+Esc", "15 minutes")))
check("the guide says what to do when stuck, in the words of the spec, and to wait for handed_back",
      "If you are stuck, or a step needs the person (a login, a CAPTCHA, a payment), call mac_ask_human and wait;\n   do not try to get around it." in g
      and "handed_back" in g and "handoff_id" in g)
check("the guide keeps an AI from taking its own pictures: macOS then asks the person for a permission (it looked like the helper had lost its own)",
      "Never run screencapture" in g and "mac_look gives the picture" in g)
doc = (HERE / "docs" / "computer-use-for-ai.md").read_text(encoding="utf-8")
check("the doc says which macOS prompts are not about the helper, and when it must be granted again",
      all(w in doc for w in ("When macOS asks about the screen again", "`screencapture`", "a new certificate", "Since macOS 15")))
check("docs/computer-use-for-ai.md holds the guide word for word", g in doc)
check("the doc says plainly that pi and opencode are only a label",
      "For pi and opencode it is only a label: any program could claim to be them." in doc)
check("docs/architecture.md lists computer_upstream.py and links the doc",
      "`computer_upstream.py`" in (HERE / "docs" / "architecture.md").read_text(encoding="utf-8")
      and "computer-use-for-ai.md" in (HERE / "docs" / "architecture.md").read_text(encoding="utf-8"))
tools = [t["name"] for t in cu.TOOLS]
check("one table: the stage-1 tools, each with a tier, a title and an object schema",
      tools == STAGE1 and all(t["tier"] and t["annotations"]["title"] and t["inputSchema"]["type"] == "object"
                              and t["inputSchema"]["additionalProperties"] is False for t in cu.TOOLS))
check("readOnlyHint only on status, wait and apps",
      [t["name"] for t in cu.TOOLS if t["annotations"].get("readOnlyHint")] == ["status", "wait", "apps"])
req = next(t for t in cu.TOOLS if t["name"] == "request")
check("request has no mode in its schema", "mode" not in req["inputSchema"]["properties"] and req["inputSchema"]["required"] == ["apps"])
check("not macOS: available() is unsupported and says so",
      up(platform="linux").available() == "unsupported" and "only available on macOS" in up(platform="linux").why("unsupported")
      and up(platform="win32").available() == "unsupported" and up().available() == "")
check("every status the helper returns has a sentence",
      all(c in cu.SENTENCES for c in ("ai_mismatch bad_args bad_request busy cooldown denied expired foreground_not_allowed frozen line_too_long "
                                      "needs_approval no_peer no_session not_implemented not_in_tab not_shellbot_tab not_shellbot_tmux not_your_approval "
                                      "rate_limited session_expired stop_key_unavailable tab_check_failed unknown_ai unknown_approval "
                                      "handoff_open not_your_handoff unknown_handoff").split()))
def helper_statuses():
    """Every status string the Swift sources can return, found by pattern in the sources."""
    src = "\n".join(re.sub(r"//.*", "", f.read_text(encoding="utf-8")) for f in sorted((HERE / "macos" / "computer_helper").glob("*.swift"))
                    if f.name != "SelfTest.swift")
    found = set(re.findall(r'(?:refuse\(|Reply\.fail\(\w+, |code: |status: |\.refuse\(|\.refused\(code: )"([a-z_]+)"', src))
    found |= set(re.findall(r'return \("([a-z_]+)", "', src))     # the limit table in the policy engine
    found |= set(re.findall(r'(?<!log)Note = "([a-z_]+)"', src))    # logNote is only the audit log's wording, never a status
    return found - {"ok", "approved", "stopped", "still_waiting", "waiting_for_person", "handed_back", "done", "unchanged"}


statuses = helper_statuses()
check("the status scan finds the known codes", {"tmux_changed", "locked_out", "cooldown", "rate_limited", "busy", "not_shellbot_tab"} <= statuses, sorted(statuses))
check("every status in the Swift sources has a sentence", statuses <= set(cu.SENTENCES), sorted(statuses - set(cu.SENTENCES)))
check("tmux_changed says to restart ShellBot, in the gateway and in the helper's own message",
      "restart ShellBot" in cu.SENTENCES["tmux_changed"]
      and "restart ShellBot" in (HERE / "macos" / "computer_helper" / "Broker.swift").read_text(encoding="utf-8"))
check("locked_out has its own sentence", "locked" in cu.SENTENCES["locked_out"])
check("the tab-only sentence says not to start your own tmux", all("own tmux" in cu.SENTENCES[c] for c in ("not_in_tab", "not_shellbot_tmux", "not_shellbot_tab")))

print("── the keyboard was left on the plain layout")
facts = {"done": True, "step": "type", "via": "switched", "typed": "in_field"}
left = {**facts, "input_source": "not_put_back"}
for label, tool, reply, then in (
        ("a step that was done", "type", {"ok": True, "status": "done", "result": left}, ""),
        ("an allowed step that failed", "wait", {"ok": False, "status": "not_typed", "result": {"approval_id": "s1", "action": left}}, cu.SENTENCES["not_typed"]),
        ("an allowed step that was done", "wait", {"ok": True, "status": "approved", "result": {"approval_id": "s1", "action": left}}, "")):
    said = up()._sentence(tool, reply)
    plain = up()._sentence(tool, {**reply, "result": {**reply["result"], "action": facts} if "action" in reply["result"] else facts})
    check(f"{label}: the AI is told to say it first, then the usual sentence", said == cu.SOURCE_LEFT + plain and then in said and cu.SOURCE_LEFT not in plain, said)

print("── a session the person's standing grant started")
# The shape Broker.swift's grantInfo and summary send (keys checked against it: kinds, sites as a count, seconds_left).
handed = {"ok": True, "status": "approved", "result": {"approval_id": None,
          "session": {"id": "s9", "live": True, "free_run": True, "mode": "foreground", "seconds_left": 3600},
          "grant": {"id": "g1", "apps": ["com.google.Chrome"], "kinds": ["delete", "send"], "sites": 2, "seconds_left": 7100}}}
said = up()._sentence("request", handed)
check("a grant session: the AI is told which kinds run without a panel and the times",
      "standing grant" in said and "delete, send" in said and "3600" in said and "7100" in said, said)
check("…that in a browser only the listed internal sites count, and paying, terminal and its own marks still wait",
      "internal sites" in said and "Paying" in said and "terminal" in said and "mark important" in said, said)
check("…never for another bot's request or text on the screen, and a restart asks again",
      "another bot" in said and "text on the screen" in said and "restart" in said, said)
no_sites = {**handed, "result": {**handed["result"], "grant": {**handed["result"]["grant"], "sites": 0}}}
check("a grant without internal sites says that in a browser they still wait",
      "in a browser they still wait" in up()._sentence("request", no_sites))
plain = {**handed, "result": {k: v for k, v in handed["result"].items() if k != "grant"}}
check("an approval without a grant keeps the usual sentence", "standing grant" not in up()._sentence("request", plain))
bg_grant = {**handed, "result": {**handed["result"], "session": {**handed["result"]["session"], "background": True}}}
said = up()._sentence("request", bg_grant)
check("a grant session in the background says so: its app's own window by id, no pointer, background_only",
      "standing grant" in said and "background session" in said and "background_only" in said and "no pointer" in said, said)
check("…and an ordinary grant session does not", "background_only" not in up()._sentence("request", handed))
bg_grant2 = {**bg_grant, "result": {**bg_grant["result"], "grant": {**bg_grant["result"]["grant"], "background": True}}}
check("a background grant tells the AI to ask again with background: true, an ordinary one without",
      'Ask again with "background": true' in up()._sentence("request", bg_grant2)
      and 'Ask again without "background"' in up()._sentence("request", handed), up()._sentence("request", bg_grant2))
check("grant_other_program says a script it runs gets no grant", "no grant" in cu.SENTENCES["grant_other_program"])

print("── background mode: a listing without a picture")
bg = {"ok": True, "status": "ok", "result": {"background": True, "frame": {"seq": 1000001, "changed": True}, "window_title": "Inbox",
      "app": {"bundle_id": "com.apple.mail", "pid": 700},
      "elements": [{"id": 1, "role": "AXButton", "title": "Flag", "value": ""}, {"id": 2, "role": "AXTextField", "title": "Subject", "value": "Hi"}]}}
out = up()._result("look", bg)
texts = [c.get("text", "") for c in out["content"]]
check("a background look: no image part, the app's window, its seq and the elements without boxes",
      all(c["type"] == "text" for c in out["content"]) and "Background" in texts[0] and "com.apple.mail" in texts[0]
      and "1000001" in texts[0] and "#1 AXButton \"Flag\"" in texts[0] and "value \"Hi\"" in texts[0] and "(None" not in texts[0], texts)
done_bg = {"ok": True, "status": "done", "result": {"done": True, "step": "press", **bg["result"]}}
out = up()._result("press", done_bg)
texts = [c.get("text", "") for c in out["content"]]
check("a background step's reply: no image, the listing after it, and JSON without the element list",
      all(c["type"] == "text" for c in out["content"]) and "Background" in texts[0] and "#2 AXTextField" in texts[0]
      and '"elements"' not in texts[-1], texts)
check("…and it does not speak of a picture it does not carry", "is attached" not in texts[0] and "no picture" in texts[0]
      and "is attached" in up()._sentence("press", {"ok": True, "status": "done", "result": {"done": True, "frame": {"seq": 2, "jpeg_b64": "x"}}}), texts[0])
t = up()._result("wait", {"ok": False, "status": "denied", "result": {"stopped": True}, "error": "x"})
check("a request or a step the person's stop ended: says that they stopped it, never that nobody said no",
      t["isError"] is True and t["content"][0]["text"] == cu.STOPPED and "The person stopped this" in cu.STOPPED and "obody" not in cu.STOPPED, t["content"][0]["text"])
t = up()._result("wait", {"ok": False, "status": "denied", "error": "x"})["content"][0]["text"]
check("an answer of Deny keeps its own sentence", t == cu.SENTENCES["denied"], t)
t = up()._result("wait", {"ok": False, "status": "expired", "result": {"stopped": True}, "error": "x"})["content"][0]["text"]
check("only a denial can be a stop", t == cu.SENTENCES["expired"], t)
t = up()._result("wait", {"ok": False, "status": "expired", "result": {"cancelled": True}, "error": "x"})
check("what the AI's own mac_stop ended: says that the AI did it and nobody said no, never that the person refused",
      t["isError"] is True and t["content"][0]["text"] == cu.CANCELLED and "You ended this yourself with mac_stop" in cu.CANCELLED
      and "Nobody said no" in cu.CANCELLED and "The person said no" not in cu.CANCELLED, t["content"][0]["text"])
t = up()._result("wait", {"ok": False, "status": "denied", "result": {"cancelled": True}, "error": "x"})["content"][0]["text"]
check("a denial stays one whatever else it carries", t == cu.SENTENCES["denied"], t)
for editable, says in ((True, "Focus in that app: AXWebArea, an editable web area."), (False, "Focus in that app: AXWebArea, not an editable web area.")):
    t = cu._look_text({**bg["result"], "focus": {"role": "AXWebArea", "editable": editable}}, bg["result"]["frame"], "ok")
    check(f"a background look in a mail app says where the focus is, by its kind (editable: {editable})", says in t, t)
for focus, says in (({"role": "AXWebArea", "editable": True}, "AXWebArea, an editable web area."), ({"role": "AXWebArea", "editable": False}, "AXWebArea, not an editable web area."),
                    ({"role": "AXTextField"}, "AXTextField. "), (None, "could not be read")):
    out = up()._result("look", {"ok": True, "status": "ok", "result": {"background": True, "focus_only": True, "app": {"bundle_id": "com.apple.mail"}, **({"focus": focus} if focus else {})}})
    t = out["content"][0]["text"]
    check(f"focus_only: says the focus and that nothing else was read ({focus})", out["isError"] is False and says in t and "Nothing else of the app was read" in t
          and "seq" not in t and "Done" not in t, t)
_look = next(t for t in cu.LIVE_TOOLS if t["name"] == "look")["inputSchema"]["properties"]
check("only mac_look offers focus_only", _look["focus_only"]["type"] == "boolean" and not any("focus_only" in t["inputSchema"]["properties"] for t in cu.LIVE_TOOLS + cu.TOOLS if t["name"] != "look"))
check("no focus reported: nothing said about it", "Focus in that app" not in cu._look_text(bg["result"], bg["result"]["frame"], "ok"))
appr = {"ok": True, "status": "approved", "result": {"approval_id": "ap-1", "session": {"mode": "foreground", "seconds_left": 900, "live": True, "background": True}}}
said = up()._sentence("wait", appr)
check("an approved background session: look with app, press and set text, no picture, ends when the app comes forward",
      "in the background" in said and "\"app\"" in said and "mac_set_text" in said and "comes to the front" in said, said)
check("…and it is not told that foreground mode or the mouse and keyboard are allowed",
      "Foreground mode is" not in said and "mouse and keyboard" not in said, said)
check("the new refusals have sentences", all(k in cu.SENTENCES for k in ("background_only", "background_target_front")))

print("── where the switch is read from")
_orig_config = mcp._config
for label, cfg, want in (
        ("both switches on (what the settings page saves)", {"settings": {"experimental_computer_use": True, "computer_use": {"enabled": True}}}, True),
        ("the experimental switch turned off again", {"settings": {"experimental_computer_use": False, "computer_use": {"enabled": True}}}, False),
        ("no experimental switch at all", {"settings": {"computer_use": {"enabled": True}}}, False),
        ("the section's switch off", {"settings": {"experimental_computer_use": True, "computer_use": {"enabled": False}}}, False),
        ("a top-level computer_use block is not read", {"settings": {"experimental_computer_use": True}, "computer_use": {"enabled": True}}, False),
        ("an experimental switch that is only truthy", {"settings": {"experimental_computer_use": "yes", "computer_use": {"enabled": True}}}, False),
        ("a block that is not a dict is off", {"settings": {"experimental_computer_use": True, "computer_use": "yes"}}, False),
        ("settings that is not a dict is off", {"settings": [], "computer_use": {"enabled": True}}, False),
        ("nothing is off", {}, False)):
    mcp._config = lambda c=cfg: c
    check(f"test_switch_is_read_from_settings: {label}: {'on' if want else 'off'}", up(settings=None).enabled() is want)
mcp._config = _orig_config

print("── feature off")
u = up(settings=OFF)
check("off: list_tools is only status", [t["name"] for t in u.list_tools()] == ["status"])
check("the default (no computer_use in config.json) is off", [t["name"] for t in up(settings=None).list_tools()] == ["status"])
check("a truthy string is not on", [t["name"] for t in up(settings={"enabled": "true"}).list_tools()] == ["status"])
r = u.call("status", {})
check("off: mac_status is not an error and tells the person how to turn it on, in English and Chinese",
      r["isError"] is False and "turned off" in text_of(r) and "Operate this computer" in text_of(r) and re.search(r"[一-鿿]", text_of(r)), text_of(r))
r2 = u.call("request", {"apps": ["com.apple.Notes"]})
check("off: another tool is an error with the same text", r2["isError"] is True and text_of(r2) == text_of(r))
check("off: even with the app present the opener (which would raise) is not called",
      up(settings=OFF, app_path=TMP).call("apps", {})["isError"] is True)

print("── a default opener and socket refuse while tests run")
launched = []
orig_run = cu.subprocess.run
cu.subprocess.run = lambda *a, **k: launched.append(a)
try:
    try:
        cu.default_opener(TMP)
        refused = False
    except RuntimeError:
        refused = True
    check("the default opener refuses in test mode and runs nothing", refused and not launched)
    r = cu.MacUpstream(settings=ON, socket_path=os.path.join(TMP, "none.sock"), app_path=TMP, start_wait=0.2).call("status", {})
    check("a test that forgets to inject an opener launches nothing: the call fails cleanly", r["isError"] is True and not launched, text_of(r))
finally:
    cu.subprocess.run = orig_run
r = cu.MacUpstream(settings=ON).call("status", {})
check("the default socket is not used in test mode", r["isError"] is True and "not used while tests run" in text_of(r), text_of(r))
check("the default socket is under the account's home, from the password database, in .config/shellframe/computer-use/helper.sock",
      cu.default_socket().as_posix().endswith("/.config/shellframe/computer-use/helper.sock"))

print("── helper not running")
r = up(app_path=os.path.join(TMP, "missing.app")).call("status", {})
check("app_path missing: the not-installed text, in two languages, and the opener never runs (it would raise)",
      r["isError"] is True and "not installed" in text_of(r) and re.search(r"[一-鿿]", text_of(r)), text_of(r))
if HAVE_UNIX:
    app = os.path.join(TMP, "present.app")
    os.makedirs(app, exist_ok=True)
    opened = []
    t0 = time.monotonic()
    r = up(app_path=app, opener=lambda p: opened.append(str(p))).call("status", {})
    check("app present, nothing listening: the opener runs exactly once with the app path, then the call fails after the retry window",
          opened == [app] and r["isError"] is True and "did not start" in text_of(r) and time.monotonic() - t0 < 3, f"{opened} {text_of(r)}")
    started = []
    late_dir = tempfile.mkdtemp(prefix="l-", dir=TMP)
    late_path = os.path.join(late_dir, "h.sock")
    holder = []

    def opener(p):
        started.append(str(p))

        class H(socketserver.StreamRequestHandler):
            def handle(self):
                req = json.loads(self.rfile.readline())
                self.wfile.write((json.dumps({"id": req["id"], "ok": True, "status": "ok", "result": {}}) + "\n").encode())

        class S(socketserver.ThreadingUnixStreamServer):
            daemon_threads = True
        srv = S(late_path, H)
        holder.append(srv)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    r = up(socket_path=late_path, app_path=app, opener=opener, start_wait=2.0).call("status", {})
    check("the opener starts the helper: the call connects on the retry and succeeds", started == [app] and r["isError"] is False, text_of(r))
    for s in holder:
        s.shutdown()
        s.server_close()

print("── feature on, fake helper up")
if not HAVE_UNIX:
    print("  (no AF_UNIX here: the socket cases are skipped)")
else:
    H = FakeHelper({
        "status": {"ok": True, "status": "ok", "result": {"caller": {"kind": "in_tab", "ai": "claude", "verified": True}, "session": None}},
        "session_request": {"ok": True, "status": "waiting_for_person", "result": {"approval_id": "ap-1"}},
        "wait": lambda req: ({"ok": True, "status": "still_waiting", "result": {"approval_id": "ap-1"}} if req["args"].get("approval_id") == "ap-1"
                             else {"ok": False, "status": "unknown_approval", "error": "No such approval."}),
        "apps": {"ok": True, "status": "ok", "result": {"apps": [{"name": "Notes", "bundle_id": "com.apple.Notes", "pid": 1, "active": False}]}},
        "stop": {"ok": True, "status": "stopped", "result": {"had_session": False}},
    })
    u = up(H)
    check("on: the tool list is exactly the stage-1 set, each with a title", [t["name"] for t in u.list_tools()] == STAGE1
          and all(t["annotations"]["title"] for t in u.list_tools()) and all("tier" not in t for t in u.list_tools()))
    cu._guide_sent = False
    r = u.call("status", {})
    j = json_of(r)
    check("status: sentence, then the helper's JSON, with the guide the first time", r["isError"] is False and "seen as claude" in text_of(r)
          and j["status"] == "ok" and j["guide"] == cu.AI_GUIDE and j["id"] == H.requests[-1]["id"], text_of(r))
    r = u.call("status", {})
    check("status: no guide the second time", "guide" not in json_of(r))
    check("the request line is {id, tool, args, fx}, with a uuid id", set(H.requests[-1]) == {"id", "tool", "args", "fx"} and uuid.UUID(H.requests[-1]["id"]))
    # the two visual-effect switches (settings.computer_use.fx_cursor / fx_screen) ride along outside `args`; absent is on
    check("fx: absent switches are both on, and the request carries them", H.requests[-1]["fx"] == {"cursor": True, "screen": True} and "fx" not in H.requests[-1]["args"], H.requests[-1])
    for label, block, want in (("cursor off", {"fx_cursor": False}, {"cursor": False, "screen": True}),
                               ("screen off", {"fx_screen": False}, {"cursor": True, "screen": False}),
                               ("both off", {"fx_cursor": False, "fx_screen": False}, {"cursor": False, "screen": False}),
                               ("both true", {"fx_cursor": True, "fx_screen": True}, {"cursor": True, "screen": True}),
                               ("odd values are on", {"fx_cursor": "no", "fx_screen": 0}, {"cursor": True, "screen": True})):
        uu = up(H, settings=dict(ON, **block))
        uu.call("status", {})
        check(f"fx: {label}: fx_flags() and the request line say {want}", uu.fx_flags() == want and H.requests[-1]["fx"] == want, H.requests[-1])
    uu = up(H, settings=dict(ON, fx_cursor=False))
    uu.call("apps", {"fx": {"cursor": True, "screen": True}})
    check("fx: a tool call cannot pass its own: `fx` in the tool arguments is dropped, the person's switch is sent",
          H.requests[-1]["args"] == {} and H.requests[-1]["fx"] == {"cursor": False, "screen": True}, H.requests[-1])
    r = u.call("request", {"apps": ["com.apple.Notes"], "reason": "take a note", "mode": "foreground", "commit": True, "junk": 1})
    sent = H.requests[-1]
    check("request is sent as session_request", sent["tool"] == "session_request", sent)
    check("mode_not_forwarded: a mode (and anything off the schema) from the AI is dropped",
          sent["args"] == {"apps": ["com.apple.Notes"], "reason": "take a note"} and "mode" not in json.dumps(sent), sent)
    check("waiting_for_person is not an error and tells the AI to call mac_wait with the approval_id",
          r["isError"] is False and "mac_wait" in text_of(r).split("\n")[0] and "ap-1" in text_of(r).split("\n")[0]
          and json_of(r)["status"] == "waiting_for_person", text_of(r))
    r = u.call("wait", {"approval_id": "ap-1"})
    check("still_waiting is not an error and says to call mac_wait again",
          r["isError"] is False and "mac_wait again" in text_of(r) and H.requests[-1]["args"] == {"approval_id": "ap-1"}, text_of(r))
    r = u.call("wait", {"approval_id": "nope"})
    check("wait with an unknown id is an error with its sentence", r["isError"] is True and cu.SENTENCES["unknown_approval"] in text_of(r))
    r = u.call("apps", {})
    check("apps passes the list through", r["isError"] is False and json_of(r)["result"]["apps"][0]["bundle_id"] == "com.apple.Notes")
    r = u.call("stop", {})
    check("stop is stopped, not an error", r["isError"] is False and "Stopped" in text_of(r))
    print("── ask_human, and wait on a hand-over")
    ah = next(t for t in cu.TOOLS if t["name"] == "ask_human")
    check("test_ask_human_gateway_mapping: ask_human is L0, takes only a reason of at most 300 characters, and needs it",
          ah["tier"] == "L0" and list(ah["inputSchema"]["properties"]) == ["reason"] and ah["inputSchema"]["required"] == ["reason"]
          and ah["inputSchema"]["properties"]["reason"]["maxLength"] == 300 and ah["inputSchema"]["properties"]["reason"]["type"] == "string"
          and not ah["annotations"].get("readOnlyHint"))
    wt = next(t for t in cu.TOOLS if t["name"] == "wait")
    check("test_ask_human_gateway_mapping: wait takes an approval_id or a handoff_id (neither is required by the schema; the helper wants exactly one)",
          list(wt["inputSchema"]["properties"]) == ["approval_id", "handoff_id"] and "required" not in wt["inputSchema"])
    H.replies["ask_human"] = {"ok": True, "status": "waiting_for_person", "result": {"handoff_id": "h-1"}}
    r = u.call("ask_human", {"reason": "log in to the demo page", "mode": "foreground", "apps": ["x"], "junk": 1})
    sent = H.requests[-1]
    check("test_ask_human_gateway_mapping: it is sent as ask_human with the reason and nothing else",
          sent["tool"] == "ask_human" and sent["args"] == {"reason": "log in to the demo page"}, sent)
    first = text_of(r).split("\n")[0]
    check("test_ask_human_gateway_mapping: waiting_for_person with a handoff_id is not an error; it says to call mac_wait with the handoff_id "
          "and that the AI cannot read or act meanwhile",
          r["isError"] is False and "mac_wait" in first and "handoff_id h-1" in first and "cannot read or act" in first
          and "approval_id" not in first and json_of(r)["result"]["handoff_id"] == "h-1", text_of(r))
    H.replies["wait"] = lambda req: ({"ok": True, "status": "still_waiting", "result": {"handoff_id": "h-1"}} if req["args"].get("handoff_id") == "h-1"
                                     else {"ok": False, "status": "unknown_handoff", "error": "No such hand-over."})
    r = u.call("wait", {"handoff_id": "h-1"})
    check("test_ask_human_gateway_mapping: wait with a handoff_id reaches the helper as {handoff_id}, and still_waiting says to call again",
          H.requests[-1]["tool"] == "wait" and H.requests[-1]["args"] == {"handoff_id": "h-1"} and r["isError"] is False
          and "mac_wait again" in text_of(r), text_of(r))
    r = u.call("wait", {"handoff_id": "h-9"})
    check("test_ask_human_gateway_mapping: an unknown handoff_id is an error with its sentence", r["isError"] is True and cu.SENTENCES["unknown_handoff"] in text_of(r))
    H.replies["wait"] = {"ok": True, "status": "handed_back", "result": {"handoff_id": "h-1"}}
    r = u.call("wait", {"handoff_id": "h-1"})
    check("test_ask_human_gateway_mapping: handed_back is not an error; it says to read the screen again before acting",
          r["isError"] is False and "handed this tab back" in text_of(r) and "read it again" in text_of(r) and json_of(r)["status"] == "handed_back", text_of(r))
    # an older helper ignores focus_only and answers with the window: its titles and field contents must not reach the AI
    mail = {"bundle_id": "com.apple.mail"}
    for name, res in (("the old shape", {"background": True, "app": mail, "frame": {"seq": 3, "elements": [{"id": 1, "role": "AXRow", "title": "ROW-TITLE", "value": "FIELD-TEXT"}]}}),
                      ("marked, yet with a list", {"background": True, "focus_only": True, "app": mail, "elements": [{"title": "ROW-TITLE"}]}),
                      ("marked, a focus with a title", {"focus_only": True, "focus": {"role": "AXTextField", "title": "ROW-TITLE"}}),
                      ("marked, an app with a title", {"focus_only": True, "app": {**mail, "window": "ROW-TITLE"}}),
                      ("marked with a word", {"focus_only": "true", "app": mail, "note": "FIELD-TEXT"}), ("no result", None)):
        live_u = up(H, settings={"enabled": True, "live": True})
        H.replies["look"] = {"ok": True, "status": "ok", **({"result": res} if res is not None else {})}
        r = live_u.call("look", {"app": "com.apple.mail", "focus_only": True})
        said = json.dumps(r)
        check(f"focus_only, answered by an older helper ({name}): thrown away, an error that says why",
              r["isError"] is True and "ROW-TITLE" not in said and "FIELD-TEXT" not in said and "older version" in said and len(r["content"]) == 1, said)
    H.replies["look"] = {"ok": True, "status": "ok", "result": {"background": True, "app": mail, "elements": [{"title": "ROW-TITLE"}]}}
    for value in ("true", 1, 1.0, "", None, [True], {"on": True}):
        n = len(H.requests)
        r = live_u.call("look", {"app": "com.apple.mail", "focus_only": value})
        check(f"focus_only {value!r}: an error, not sent to the helper, nothing of the window",
              r["isError"] is True and len(H.requests) == n and "ROW-TITLE" not in json.dumps(r) and "focus_only" in text_of(r), text_of(r))
    n = len(H.requests)
    live_u.call("look", {"app": "com.apple.mail", "focus_only": False})
    check("focus_only false: a plain look, sent on", len(H.requests) == n + 1 and H.requests[-1]["args"]["focus_only"] is False, H.requests[-1:])
    H.replies["look"] = {"ok": True, "status": "ok", "result": {"background": True, "focus_only": True, "app": mail, "focus": {"role": "AXWebArea", "editable": True}}}
    r = live_u.call("look", {"app": "com.apple.mail", "focus_only": True})
    check("focus_only, answered by this version's helper: the focus is said", r["isError"] is False and "an editable web area" in text_of(r), text_of(r))
    H.replies["look"] = {"ok": False, "status": "bad_args", "error": "x"}
    r = live_u.call("look", {"app": "com.apple.mail", "focus_only": True})
    check("focus_only refused by the helper: its own reason, not the older-version one", r["isError"] is True and cu.SENTENCES["bad_args"] in text_of(r), text_of(r))
    for stopped, status, says in ((True, "denied", "stopped this session"), (False, "expired", "The session ended while")):
        H.replies["wait"] = {"ok": False, "status": status, "error": "x", "result": {"handoff_over": True, **({"stopped": True} if stopped else {})}}
        r = u.call("wait", {"handoff_id": "h-1"})
        check(f"a hand-over the person did not hand back ({status}): the AI is not told that they finished",
              says in text_of(r) and "did not hand it back" in text_of(r) and "The person finished" not in text_of(r), text_of(r))
    H.replies["status"] = {"ok": True, "status": "ok", "result": {"caller": {"ai": "claude", "verified": True}, "session": {"id": "s-1"}, "pending_handoff": "h-1"}}
    r = u.call("status", {})
    check("test_ask_human_gateway_mapping: mac_status names an open hand-over and says to do nothing until handed_back",
          "taken over" in text_of(r).split("\n")[0] and "handed_back" in text_of(r).split("\n")[0] and "live session" not in text_of(r).split("\n")[0], text_of(r))
    for code in ("handoff_open", "not_your_handoff", "unknown_handoff", "frozen"):
        H.replies["ask_human"] = {"ok": False, "status": code, "error": "helper words"}
        r = u.call("ask_human", {"reason": "x"})
        check(f"test_ask_human_gateway_mapping: {code} is an error with its sentence", r["isError"] is True and text_of(r).startswith(cu.SENTENCES[code]), text_of(r))
    check("test_ask_human_gateway_mapping: the frozen sentence covers a hand-over, and handoff_open tells the AI to wait",
          "hand-over" in cu.SENTENCES["frozen"] and "mac_wait" in cu.SENTENCES["handoff_open"])
    H.replies["status"] = {"ok": True, "status": "ok", "result": {"caller": {"kind": "in_tab", "ai": "claude", "verified": True}, "session": None}}
    H.replies.pop("ask_human", None)
    H.replies["wait"] = lambda req: ({"ok": True, "status": "still_waiting", "result": {"approval_id": "ap-1"}} if req["args"].get("approval_id") == "ap-1"
                                     else {"ok": False, "status": "unknown_approval", "error": "No such approval."})

    r = u.call("nope", {})
    check("a tool that is not in the table is an error", r["isError"] is True and "unknown tool" in text_of(r))
    r = u.call("click", {"x": 1, "y": 1, "seq": 1})
    check("a live tool while the live switch is off is an error that says how to turn it on, and nothing reaches the helper",
          r["isError"] is True and "Live view" in text_of(r) and H.requests[-1]["tool"] != "click", text_of(r))
    H.replies["status"] = {"ok": True, "status": "ok", "result": {"caller": {"ai": "pi", "verified": False}, "session": None}}
    r = u.call("status", {})
    check("an unverified caller (pi, opencode) is said so in the AI's sentence",
          "not verified" in text_of(r).split("\n")[0] and "only a label" in text_of(r).split("\n")[0], text_of(r))
    print("── what the AI is offered is what reaches the helper")
    ul = up(H, settings={**ON, "live": True})
    sample = {"string": "x", "boolean": True, "integer": 1, "number": 1, "array": ["com.apple.Notes"], "object": {}}
    lost, tried = [], 0
    for t in ul.list_tools():
        name = t["name"].removeprefix("mac_")
        want = {k: sample[v["type"]] for k, v in t["inputSchema"].get("properties", {}).items()}
        n = len(H.requests)
        ul.call(name, dict(want))
        got = H.requests[-1]["args"] if len(H.requests) > n else {}
        tried += len(want)
        lost += [f"{name}.{k}" for k, v in want.items() if got.get(k) != v]
    check("every argument of every offered tool arrives at the helper as given", not lost and tried > 20, (lost, tried))
    ul.call("request", {"apps": ["com.apple.Notes"], "live": True, "background": True})
    check("a request for the background arrives as one", H.requests[-1]["args"] == {"apps": ["com.apple.Notes"], "live": True, "background": True}, H.requests[-1]["args"])
    ul.call("request", {"apps": ["com.apple.Notes"], "live": True, "mode": "foreground", "free": True})
    check("…and nothing that is not offered", H.requests[-1]["args"] == {"apps": ["com.apple.Notes"], "live": True}, H.requests[-1]["args"])
    u.call("request", {"apps": ["com.apple.Notes"], "live": True, "background": True})
    check("with the live switch off neither live nor background is sent", H.requests[-1]["args"] == {"apps": ["com.apple.Notes"]}, H.requests[-1]["args"])

    H.replies["wait"] = {"ok": True, "status": "approved", "result": {"approval_id": "ap-1", "session": {"mode": "background", "seconds_left": 900, "foreground_allowed": False}}}
    r = u.call("wait", {"approval_id": "ap-1"})
    check("approved says the mode and the time", r["isError"] is False and "background mode" in text_of(r) and "900" in text_of(r) and "not allowed" in text_of(r), text_of(r))

    print("── full trust (hand it all over)")
    rang = []
    uf = up(H, notifier=rang.append)
    H.replies["wait"] = {"ok": False, "status": "skipped_no_answer", "error": "helper words", "result": {"approval_id": "st-1", "money": True}}
    r = uf.call("wait", {"approval_id": "st-1"})
    check("a payment nobody answered: the AI reads it was not done and to go on, the phone is told once",
          text_of(r).startswith(cu.SKIPPED_NO_ANSWER) and rang == [cu.PHONE_SKIPPED], (text_of(r), rang))
    H.replies["wait"] = {"ok": True, "status": "still_waiting", "result": {"approval_id": "st-1"}}
    uf.call("wait", {"approval_id": "st-1"})
    H.replies["wait"] = {"ok": False, "status": "denied", "error": "x"}
    uf.call("wait", {"approval_id": "st-1"})
    check("other waits ring no phone", rang == [cu.PHONE_SKIPPED], rang)
    H.replies["wait"] = {"ok": True, "status": "approved", "result": {"approval_id": "st-2", "auto": "no_answer", "action": {"done": True}}}
    r = uf.call("wait", {"approval_id": "st-2"})
    check("a step that went on by itself says so", "Nobody answered in 10 seconds" in text_of(r) and "Do not send it again" in text_of(r), text_of(r))
    H.replies["wait"] = {"ok": True, "status": "approved", "result": {"approval_id": "ap-9", "session": {
        "mode": "foreground", "seconds_left": 1800, "foreground_allowed": True, "live": True, "free_run": True, "full_trust": True}}}
    r = uf.call("wait", {"approval_id": "ap-9"})
    check("a session with full trust: what still shows a window, what waits, commit and pays",
          "full_trust" in r["content"][0]["text"] and "\"pays\": true" in r["content"][0]["text"] and "free_run" not in r["content"][0]["text"],
          r["content"][0]["text"])
    check("the actions take \"pays\" next to \"commit\"", all("pays" in t["inputSchema"]["properties"] for t in cu.LIVE_TOOLS
                                                              if "commit" in t["inputSchema"]["properties"]))
    check("the guide tells the AI about full trust", "Full trust (\"full_trust\" in mac_status" in cu.LIVE_GUIDE)

    started = []
    real_popen = cu.subprocess.Popen
    cu.subprocess.Popen = lambda argv, **kw: started.append((argv, kw))
    try:
        cu._phone(cu.PHONE_SKIPPED)
    finally:
        cu.subprocess.Popen = real_popen
    argv, kw = started[0] if started else ([], {})
    check("the phone: sfctl notify --status QUESTION with the message, started apart and not waited for",
          len(started) == 1 and argv[0] == sys.executable and Path(argv[1]).name == "sfctl.py" and Path(argv[1]).is_file()
          and argv[2:] == ["notify", "--status", "QUESTION", "--message", cu.PHONE_SKIPPED] and kw.get("start_new_session") is True
          and kw.get("stdin") == subprocess.DEVNULL, (argv, kw))
    rc = subprocess.run([sys.executable, str(Path(argv[1])), "notify", "--status", "QUESTION", "--message", "x", "--dry-run"],
                        capture_output=True, text=True, timeout=60).returncode if argv else -1
    check("sfctl takes that command line (dry run: nothing sent)", rc == 0, rc)
    cu.subprocess.Popen = lambda *a, **k: (_ for _ in ()).throw(OSError("no"))
    try:
        cu._phone("x")
        quiet = True
    except Exception:
        quiet = False
    finally:
        cu.subprocess.Popen = real_popen
    check("a phone that cannot be told never breaks the reply", quiet)

    print("── every refusal code")
    bad = []
    for code in sorted(cu.SENTENCES):
        H.replies["apps"] = {"ok": False, "status": code, "error": "helper words"}
        r = u.call("apps", {})
        first, rest = r["content"][0]["text"], r["content"][1]["text"]
        if not (r["isError"] is True and first == cu.SENTENCES[code] and json.loads(rest)["status"] == code and json.loads(rest)["error"] == "helper words"):
            bad.append(code)
    check(f"{len(cu.SENTENCES)} codes: isError true, its sentence, then the helper's JSON", not bad, bad)
    H.replies["apps"] = {"ok": False, "status": "brand_new_code", "error": "x"}
    r = u.call("apps", {})
    check("an unknown code is passed through", r["isError"] is True and "brand_new_code" in text_of(r) and json_of(r)["status"] == "brand_new_code")
    H.replies["apps"] = {"ok": False, "status": "denied", "error": "x"}
    r = u.call("apps", {})
    check("denied says stop and do not try another way", "do not try another way" in text_of(r))
    H.replies["apps"] = {"ok": True, "status": "ok", "result": {"unicode": "給人看"}}
    check("the JSON part keeps non-ASCII text as it is (ensure_ascii false)", "給人看" in text_of(u.call("apps", {})))

    print("── an answer that is not an answer")
    H.replies["apps"] = lambda req: {"id": "other", "ok": True, "status": "ok"}
    r = u.call("apps", {})
    check("a reply with another id is refused cleanly", r["isError"] is True and "could not be read" in text_of(r), text_of(r))
    H.stop()

    print("── timeout")
    S = FakeHelper(silent=True)
    t0 = time.monotonic()
    r = up(S, timeout=0.6).call("status", {})
    took = time.monotonic() - t0
    check("a helper that never answers: isError within the timeout, with a plain sentence",
          r["isError"] is True and "did not answer in time" in text_of(r) and took < 2.5, f"{took:.2f}s {text_of(r)}")
    S.stop()

    print("── the gateway, with the helper")
    H2 = FakeHelper({"session_request": {"ok": True, "status": "waiting_for_person", "result": {"approval_id": "ap-9"}}})
    g2 = mcp.Gateway([up(H2)])
    names = [t["name"] for t in g2.tools()]
    check("mac_ tools come out prefixed, and no shellbot_status while all is well", names == ["mac_" + n for n in STAGE1], names)
    r = g2.call_tool("mac_request", {"apps": ["com.apple.Notes"], "mode": "foreground"})
    check("a call through the gateway reaches the helper without a mode",
          r["isError"] is False and H2.requests[-1]["args"] == {"apps": ["com.apple.Notes"]} and g2.call_tool("mac_nope", {}).get("error"), str(r))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cu.cli("request", '{"apps": ["com.apple.Notes"], "mode": "foreground"}', gateway=mcp.Gateway([up(H2)]))
    out = json.loads(buf.getvalue())
    check("sfctl computer <tool> is call mac <tool>: exit 0, the answer as JSON, no mode sent",
          code == 0 and out["ok"] and out["data"]["status"] == "waiting_for_person" and H2.requests[-1]["args"] == {"apps": ["com.apple.Notes"]}, buf.getvalue())
    H2.stop()

print("── the tool list follows the switch")
cfg = {"enabled": False}
mu = up(settings=cfg, app_path=os.path.join(TMP, "missing.app"))
gl = mcp.Gateway([mu])
notices = []
gl.notify = notices.append
check("listing_changed is False before anything was listed", mu.listing_changed() is False)
check("off: the list is only mac_status", [t["name"] for t in gl.tools()] == ["mac_status"] and mu.listing_changed() is False)
cfg["enabled"] = True
check("flipped on: the upstream says its listing changed", mu.listing_changed() is True)
r = gl.call_tool("mac_status", {})
check("calling mac_status after the flip sends one list_changed notice", notices == [{"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}], notices)
check("and the list now has mac_request (the call itself ran with the feature on)",
      sorted(gl._exposed) == sorted("mac_" + n for n in STAGE1) and "turned off" not in text_of(r), (sorted(gl._exposed), text_of(r)))
gl.call_tool("mac_status", {})
check("another call with no change sends no notice", len(notices) == 1)
cfg["enabled"] = False
r = gl.call_tool("mac_status", {})
check("flipped back off: one more notice, the list is only mac_status again, and the answer is the off text",
      len(notices) == 2 and sorted(gl._exposed) == ["mac_status"] and "turned off" in text_of(r), (notices, sorted(gl._exposed)))


class Stub(mcp.Upstream):
    name = "stub"

    def __init__(self):
        self.listed = 0

    def available(self):
        return ""

    def list_tools(self):
        self.listed += 1
        return [{"name": "x", "description": "", "inputSchema": {"type": "object"}}]

    def call(self, tool, arguments):
        return mcp._text_result("ok")


stub = Stub()
cfg2 = {"enabled": False}
g3 = mcp.Gateway([stub, up(settings=cfg2)])
g3.tools()
n = stub.listed
g3.call_tool("stub_x", {})
check("a call to an upstream that did not change does not list anything again", stub.listed == n, (stub.listed, n))
cfg2["enabled"] = True
g3.call_tool("mac_status", {})
check("a change in one upstream lists all again (the rare path)", stub.listed == n + 1)

print("── guide once per process, and not used up while off")
cu._guide_sent = False
cfg3 = {"enabled": False}
u3 = up(settings=cfg3)
u3.call("status", {})
check("a mac_status made while off does not use up the once-per-process flag", cu._guide_sent is False)
if HAVE_UNIX:
    H3 = FakeHelper({"status": {"ok": True, "status": "ok", "result": {"caller": {"ai": "claude", "verified": True}, "session": None}}})
    u3 = up(H3, settings=cfg3)
    cfg3["enabled"] = True
    r = u3.call("status", {})
    check("the first mac_status after it was turned on carries the whole guide", json_of(r)["guide"] == cu.AI_GUIDE and cu._guide_sent is True)
    check("the next one does not", "guide" not in json_of(u3.call("status", {})))
    check("a helper answer has two content parts: the sentence, then the JSON alone",
          len(r["content"]) == 2 and json.loads(r["content"][1]["text"])["status"] == "ok" and "\n{" not in r["content"][0]["text"])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cu.cli("status", "", gateway=mcp.Gateway([up(H3, settings=ON)]))
    out = json.loads(buf.getvalue())
    check("cli_call fills data from the JSON part", code == 0 and out["data"]["status"] == "ok" and len(out["content"]) == 2, buf.getvalue())
    H3.stop()

print("── shellbot_mcp")
g_off = mcp.Gateway([up(settings=OFF)])
names = [t["name"] for t in g_off.tools()]
check("off is not broken: mac_status alone, no shellbot_status, reason empty", names == ["mac_status"] and g_off.reasons["mac"] == "", f"{names} {g_off.reasons}")
check("shellbot_status says mac is off, not connected, and not broken",
      "mac: off (the person can turn it on in ShellBot settings)" in g_off.status_text() and "connected" not in g_off.status_text(), g_off.status_text())
check("state_text is None when the feature is on and starts with off when it is off",
      up(settings=ON).state_text() is None and up(settings=OFF).state_text().startswith("off"))
check("an upstream without state_text still reads connected", mcp.Upstream().state_text() is None and mcp.Upstream().listing_changed() is False)
init = g_off.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]
check("initialize while off carries one short line, not the guide, and that line points at mac_status",
      cu.AI_GUIDE not in init and cu.GUIDE_OFF in init and "mac_status" in cu.GUIDE_OFF and len(cu.GUIDE_OFF.splitlines()) == 1
      and init.startswith("ShellBot's connected services.") and len(init) < 500, init)
g_on = mcp.Gateway([up(settings=ON)])
init = g_on.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]
check("initialize while on carries the whole guide and not the off line", cu.AI_GUIDE in init and cu.GUIDE_OFF not in init)
g_un = mcp.Gateway([up(platform="linux")])
init = g_un.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]
check("initialize does not carry the guide when the upstream is unsupported", cu.AI_GUIDE not in init and "ShellBot's connected services." in init)
check("unsupported is not broken: nothing is listed, no shellbot_status, no mac line",
      g_un.tools() == [] and "mac" not in g_un.status_text() and g_un.reasons["mac"] == "unsupported", (g_un.tools(), g_un.status_text()))
fup = fake.Upstream()
b = secrets.MemoryBackend()
b.set("github", "token", fake.FAKE_TOKEN)
gw_both = mcp.build_gateway(backend=b, github_url=fup.url, mac=up(settings=OFF))
names = [t["name"] for t in gw_both.tools()]
check("build_gateway(mac=…) adds the upstream after GitHub; no shellbot_status when only the feature is off",
      names == ["github_list_issues", "github_get_me", "mac_status"], names)
gw_both.close()
check("build_gateway adds no mac upstream while tests run (so the other gateway tests are not changed)",
      [x.name for x in mcp.build_gateway(backend=b, github_url=fup.url).upstreams] == ["github"]
      and [x.name for x in mcp.build_gateway(backend=b, github_url=fup.url, mac=False).upstreams] == ["github"])
fup.stop()

print("── test_off_status_reveals_nothing")
cfg_off = {"enabled": False, "extra": "x"}
if HAVE_UNIX:
    HO = FakeHelper({"status": {"ok": True, "status": "ok", "result": {"caller": {"ai": "claude"}, "session": {"id": "s"}, "apps": ["a"]}}})
    uo = up(HO, settings=cfg_off)
else:
    HO = None
    uo = up(settings=cfg_off)
go = mcp.Gateway([uo])
results = [uo.call("status", {}), uo.call("status", {"anything": 1}), go.call_tool("mac_status", {})]
results += [uo.call(t, {"apps": ["com.apple.Notes"], "approval_id": "x"}) for t in STAGE1[1:]]
WORDS = ("caller", "session", "verified", "accessibility", "screen_recording", "pending_approval", "claude", "codex", "bundle", "pane", "tab ")
check("test_off_status_reveals_nothing: the answer is one text part that equals the off text exactly",
      all(len(r["content"]) == 1 and r["content"][0]["text"] == cu.TEXT_OFF for r in results[:3]), results[0])
check("test_off_status_reveals_nothing: no helper state, app list, tab, session, caller or AI kind in it",
      not any(w in text_of(r).lower() for r in results for w in WORDS) and all("{" not in text_of(r) for r in results), text_of(results[0]))
check("test_off_status_reveals_nothing: every other tool says the same thing, as an error",
      all(r["isError"] is True and text_of(r) == cu.TEXT_OFF for r in results[3:]) and results[0]["isError"] is False)
if HO:
    time.sleep(0.2)
    check("test_off_status_reveals_nothing: the helper is never contacted (zero connections, zero requests)",
          HO.connections == 0 and HO.requests == [], (HO.connections, HO.requests))
    HO.stop()
init = go.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]
check("test_off_status_reveals_nothing: the off initialize line is only the fixed one-line text",
      init == mcp.Gateway([]).instructions() + "\n\n" + cu.GUIDE_OFF and not any(w in cu.GUIDE_OFF.lower() for w in WORDS), init)
check("test_off_status_reveals_nothing: the shellbot_status line is only the fixed off text",
      go.status_text() == "mac: " + uo.state_text() and not any(w in uo.state_text().lower() for w in WORDS), go.status_text())

print("── test_mac_not_listed_off_macos")
import sf_config  # noqa: E402
fup2 = fake.Upstream()
b2 = secrets.MemoryBackend()
b2.set("github", "token", fake.FAKE_TOKEN)
real_platform, real_guard = sys.platform, sf_config._running_tests
GITHUB_ONLY = ["github_list_issues", "github_get_me"]
try:
    try:
        sys.platform = "win32"
        sf_config._running_tests = lambda: False
        gw = mcp.build_gateway(backend=b2, github_url=fup2.url)
    finally:
        sys.platform, sf_config._running_tests = real_platform, real_guard
    names = [t["name"] for t in gw.tools()]
    init = gw.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]
    check("test_mac_not_listed_off_macos: win32: the Windows tools stand there instead (tests_computer_upstream_win.py), nothing of the Mac's",
          [x.name for x in gw.upstreams] == ["github", "win"] and "win_status" in names and not any(n.startswith("mac") for n in names)
          and "mac_" not in init and "win_status" in init, (names, init))
    gw.close()
    for plat in ("linux",):
        try:
            sys.platform = plat
            sf_config._running_tests = lambda: False
            gp = mcp.build_gateway(backend=b2, github_url=fup2.url)
        finally:
            sys.platform, sf_config._running_tests = real_platform, real_guard
        names = [t["name"] for t in gp.tools()]
        init = gp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]
        check(f"test_mac_not_listed_off_macos: {plat}: only GitHub, no mac_* tool, no shellbot_status, no mac line, no mac text in initialize",
              [x.name for x in gp.upstreams] == ["github"] and names == GITHUB_ONLY and "mac" not in gp.status_text().lower()
              and "mac" not in init.lower().replace("macos", "") and cu.GUIDE_OFF not in init and cu.AI_GUIDE not in init, (names, init))
        gp.close()
        try:
            sys.platform = plat
            sf_config._running_tests = lambda: False
            gx = mcp.build_gateway(backend=b2, github_url=fup2.url, mac=cu.MacUpstream(settings=ON, platform=plat))
        finally:
            sys.platform, sf_config._running_tests = real_platform, real_guard
        init = gx.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]
        check(f"test_mac_not_listed_off_macos: {plat}: a MacUpstream passed in explicitly stays silent too (hidden_when_unsupported)",
              [t["name"] for t in gx.tools()] == GITHUB_ONLY and "mac" not in gx.status_text().lower() and "mac" not in init.lower().replace("macos", ""),
              ([t["name"] for t in gx.tools()], gx.status_text()))
        gx.close()
    try:
        sys.platform = "darwin"
        sf_config._running_tests = lambda: False
        gd = mcp.build_gateway(backend=b2, github_url=fup2.url)
    finally:
        sys.platform, sf_config._running_tests = real_platform, real_guard
    check("test_mac_not_listed_off_macos: darwin with the test guard off does add a MacUpstream (only its type is checked; config.json is not read)",
          [x.name for x in gd.upstreams] == ["github", "mac"] and isinstance(gd.upstreams[1], cu.MacUpstream))
    gd.close()
finally:
    sys.platform, sf_config._running_tests = real_platform, real_guard
fup2.stop()
check("test_mac_not_listed_off_macos: the patches are put back", sys.platform == real_platform and sf_config._running_tests is real_guard)

print("── sfctl computer")
GUIDE_HERE = cu.this_computer().words(cu.AI_GUIDE)              # in this system's words
code = None
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = cu.cli("help")
check("computer help prints the guide and the doc path", code == 0 and GUIDE_HERE in buf.getvalue() and "computer-use-for-ai.md" in buf.getvalue())
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = cu.cli("request", "", gateway=mcp.Gateway([up(settings=OFF)]))
out = json.loads(buf.getvalue())
check("computer <tool> while off: exit 2 and a hint to turn it on", code == 2 and out["code"] == "unknown_tool" and "turned on" in out["message"], buf.getvalue())
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = cu.cli("status", "", gateway=mcp.Gateway([up(settings=OFF)]))
out = json.loads(buf.getvalue())
check("computer status while off: exit 0, the off text", code == 0 and out["ok"] and "turned off" in out["content"][0]["text"], buf.getvalue())
env = {**os.environ, "SHELLFRAME_TESTS": "1", "SHELLFRAME_CONFIG_DIR": tempfile.mkdtemp(prefix="c-", dir=TMP), "PYTHONDONTWRITEBYTECODE": "1"}
p = subprocess.run([sys.executable, str(HERE / "sfctl.py"), "computer", "help"], capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
check("the real sfctl: computer help prints the guide, exit 0", p.returncode == 0 and GUIDE_HERE in p.stdout, p.stdout[:200] + p.stderr[:300])
p = subprocess.run([sys.executable, str(HERE / "sfctl.py"), "computer", "status"], capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
check("the real sfctl: computer status (feature off by default, no socket touched) answers with the off text",
      p.returncode == 0 and "turned off" in p.stdout, p.stdout[:300] + p.stderr[:300])

shutil.rmtree(TMP, ignore_errors=True)
print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
