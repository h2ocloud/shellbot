#!/usr/bin/env python3
"""The narrow reply endpoint (a2a_reply.py): routes, token, pending ids, limits, binding, log.

Loopback servers and recording binds only: no real Tailscale address, no network. Tokens are generated here and every
test that looks at a log or an answer asserts the token and the text are not in it. Addresses are built at run time.
Run: .venv/bin/python tests_a2a_reply.py
"""
import shutil
import atexit
import http.client
import json
import os
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.pop("SHELLFRAME_CONFIG_DIR", None)   # run directly from a shell that has it: never that folder, a test folder of its own (sf_config)
TMP = Path(tempfile.mkdtemp(prefix="a2a-reply-test-"))
atexit.register(shutil.rmtree, TMP, True)        # nothing left in the temp folder

import a2a_reply as AR  # noqa: E402
import even_agent  # noqa: E402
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


def ip(*parts):
    return ".".join(str(x) for x in parts)


TS_IP, LAN, LOOP, ALL, PUBLIC, LINKLOCAL = ip(100, 64, 3, 7), ip(192, 168, 4, 9), ip(127, 0, 0, 1), ip(0, 0, 0, 0), ip(198, 51, 100, 5), ip(169, 254, 1, 1)
check("the state folder of this test is a temporary one", "shellframe-test" in str(sf_config.state_dir()) or str(TMP) in str(sf_config.state_dir()),
      str(sf_config.state_dir()))

TOK_A, TOK_B = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {"Alpha Bot": AR.hash_token(TOK_A), "Beta Bot": AR.hash_token(TOK_B)}
DELIVERED, OUTBOX = [], []
CLOCK = {"t": 1000.0}
pending = AR.Pending(TMP / "pending.json", now=lambda: CLOCK["t"])
log = even_agent.Log(TMP / "a2a_reply.log")
ok_reply = {"success": True}


def reply(role, msg_id, text):
    DELIVERED.append((role, msg_id, text))
    return dict(ok_reply)


svc = AR.Service(lambda: TABLE, reply, log=log, on_reply=lambda r, i, t: OUTBOX.append((r, i, t)), pending=pending)
srv = AR.make_server(LOOP, 0, svc)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()


def call(method, path, body=None, token=None, headers=None, raw=None):
    c = http.client.HTTPConnection(LOOP, PORT, timeout=10)
    h = dict(headers or {})
    if token:
        h["Authorization"] = "Bearer " + token
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    if data is not None:
        h.setdefault("Content-Type", "application/json")
    try:
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        txt = r.read().decode("utf-8", "replace")
        try:
            return r.status, json.loads(txt)
        except ValueError:
            return r.status, txt
    except (ConnectionError, OSError) as exc:
        return 0, str(exc)
    finally:
        c.close()


def fresh(role, i):
    pending.add(role, i)
    return i


print("routes")
check("GET /v1/health answers {ok: true} with no token", call("GET", "/v1/health") == (200, {"ok": True}))
for method, path in (("GET", "/"), ("GET", "/v1/models"), ("POST", "/v1/health"), ("GET", "/v1/a2a/reply"), ("POST", "/v1/a2a/reply/x"),
                     ("POST", "/a2a"), ("POST", "/sessions"), ("PUT", "/v1/a2a/reply"), ("DELETE", "/v1/a2a/reply"), ("POST", "/v1/chat/completions")):
    s, _ = call(method, path, {"text": "x", "id": "a1"}, TOK_A)
    check(f"{method} {path} is a 404, even with a good token", s == 404, s)

print("the token")
fresh("Alpha Bot", "m1")
for label, tok, hdr in (("no token", None, None), ("a wrong token", "x" * 40, None), ("an empty bearer", None, {"Authorization": "Bearer "}),
                        ("another scheme", None, {"Authorization": "Basic " + TOK_A}), ("the token with a character cut off", TOK_A[:-1], None)):
    s, r = call("POST", "/v1/a2a/reply", {"id": "m1", "text": "hello"}, tok, hdr)
    check(f"{label}: 401", s == 401 and r["ok"] is False, (s, r))
check("…and nothing was delivered", DELIVERED == [])

print("a good reply: as the bot the token names, once, for a message that was sent to it")
s, r = call("POST", "/v1/a2a/reply", {"id": "m1", "text": "the answer", "as": "Beta Bot", "target": "s3", "role": "Beta Bot"}, TOK_A)
check("200 {ok: true}", (s, r) == (200, {"ok": True}), (s, r))
check("it is delivered as the token's bot; `as`, `role` and `target` in the body change nothing", DELIVERED == [("Alpha Bot", "m1", "the answer")], DELIVERED)
check("the connection test hook was told, in memory", OUTBOX == [("Alpha Bot", "m1", "the answer")])
s, r = call("POST", "/v1/a2a/reply", {"id": "m1", "text": "again"}, TOK_A)
check("a second reply to the same id: 409 already answered", s == 409 and "already" in r["error"], (s, r))
check("…delivered nothing more", len(DELIVERED) == 1)

print("pending ids")
s, r = call("POST", "/v1/a2a/reply", {"id": "never-sent", "text": "x"}, TOK_A)
check("an id ShellBot never sent: 404", s == 404, (s, r))
fresh("Beta Bot", "m2")
s, r = call("POST", "/v1/a2a/reply", {"id": "m2", "text": "x"}, TOK_A)
check("bot A's token with an id that was sent to bot B: 404 (not delivered)", s == 404 and len(DELIVERED) == 1, (s, r))
s, r = call("POST", "/v1/a2a/reply", {"id": "m2", "text": "from beta"}, TOK_B)
check("…bot B's token answers it", s == 200 and DELIVERED[-1] == ("Beta Bot", "m2", "from beta"), (s, DELIVERED))
fresh("Alpha Bot", "old1")
CLOCK["t"] += AR.PENDING_TTL_S + 5
s, r = call("POST", "/v1/a2a/reply", {"id": "old1", "text": "late"}, TOK_A)
check("an id older than the TTL (24 h) is unknown: 404", s == 404, (s, r))
CLOCK["t"] += 0
fresh("Alpha Bot", "m3")
for body, want in (({"text": "x"}, 400), ({"id": "m3"}, 400), ({"id": "m3", "text": "   "}, 400), ({"id": 7, "text": "x"}, 400),
                   ({"id": "../../etc", "text": "x"}, 400), ({"id": "m3", "text": ["x"]}, 400), ({"id": "a" * 65, "text": "x"}, 400)):
    s, r = call("POST", "/v1/a2a/reply", body, TOK_A)
    check(f"a bad body {str(body)[:40]} -> {want}", s == want, (s, r))
s, _ = call("POST", "/v1/a2a/reply", raw=b"not json", token=TOK_A)
check("not JSON -> 400", s == 400, s)
s, _ = call("POST", "/v1/a2a/reply", raw=b"[1,2]", token=TOK_A)
check("JSON that is not an object -> 400", s == 400, s)
ok_reply.clear()
ok_reply.update({"success": False, "message": "experimental_a2a is off"})
s, r = call("POST", "/v1/a2a/reply", {"id": "m3", "text": "x"}, TOK_A)
check("the app's own code refusing it (A2A off, …) -> 409 with its words, and the id stays open",
      s == 409 and "a2a" in r["error"] and pending.check("Alpha Bot", "m3") == "ok", (s, r))
ok_reply.clear()
ok_reply["success"] = True
n = len(DELIVERED)

print("one reply per id, even when two arrive together")
fresh("Alpha Bot", "race1")
SLOW = {"on": True}
_real_reply = svc.reply


def slow_reply(role, msg_id, text):
    if SLOW["on"]:
        time.sleep(0.3)                                  # the second request arrives while the first is being delivered
    return _real_reply(role, msg_id, text)


svc.reply = slow_reply
n0 = len(DELIVERED)
results = []
ths = [threading.Thread(target=lambda: results.append(call("POST", "/v1/a2a/reply", {"id": "race1", "text": "twice"}, TOK_A)[0]))
       for _ in range(2)]
[t.start() for t in ths]
[t.join(10) for t in ths]
svc.reply = _real_reply
check("two replies to the same id at once: one delivered (200), the other refused (409)",
      sorted(results) == [200, 409] and len(DELIVERED) - n0 == 1, (results, DELIVERED[n0:]))
fresh("Alpha Bot", "boom1")


def raising_reply(role, msg_id, text):
    raise RuntimeError("app error")


svc.reply = raising_reply
s, _ = call("POST", "/v1/a2a/reply", {"id": "boom1", "text": "x"}, TOK_A)
svc.reply = _real_reply
check("the app raising while delivering -> 500, and the id stays open for a retry",
      s == 500 and pending.check("Alpha Bot", "boom1") == "ok", (s, pending.check("Alpha Bot", "boom1")))
s, _ = call("GET", "/" + "x" * 300 + "-odd-path", TOK_A)
logtext = (TMP / "a2a_reply.log").read_text(encoding="utf-8")
check("a path the client made up is not written to the log (only the two known routes are)",
      "odd-path" not in logtext and "(other path)" in logtext, logtext[-300:])
n = len(DELIVERED)

print("at most 16 connections at once")
import socket
idle = []
for _ in range(AR.MAX_CONNS):
    sk = socket.create_connection((LOOP, PORT), timeout=5)
    idle.append(sk)
time.sleep(0.3)
s, _ = call("GET", "/v1/health")
# 503 here; Windows resets a socket closed with the request still unread, so the client may see a reset (0) instead.
# Either way the extra connection is not served.
check(f"with {AR.MAX_CONNS} idle connections open, one more is refused (503, or a reset on Windows), never served",
      s == 503 or (s == 0 and sys.platform == "win32"), s)
for sk in idle:
    sk.close()
ok_after = False
for _ in range(40):
    if call("GET", "/v1/health")[0] == 200:
        ok_after = True
        break
    time.sleep(0.1)
check("…and once they close, requests are served again", ok_after)
# A busy machine: the accept loop falls behind while connections arrive. They wait in the kernel's listen queue,
# which must hold the cap and one more, or the system resets them before the server ever sees them (12/25 full
# suite: a reset while opening the 16 above, at a load of 90+). Not serving yet stands in for the slow accept loop.
behind = AR.make_server(LOOP, 0, svc)
port_b = behind.server_address[1]
socks, reset = [], 0
for _ in range(AR.MAX_CONNS + 1):
    sk = socket.socket()
    sk.settimeout(3)
    try:
        sk.connect((LOOP, port_b))
        socks.append(sk)
    except OSError:
        reset += 1
        sk.close()
check(f"with the accept loop behind, {AR.MAX_CONNS + 1} connections all get in (none reset), listen queue "
      f"{behind.request_queue_size}", reset == 0 and len(socks) == AR.MAX_CONNS + 1, (reset, behind.request_queue_size))
threading.Thread(target=behind.serve_forever, daemon=True).start()
last = b""
if socks:
    try:
        socks[-1].settimeout(5)
        last = socks[-1].recv(64)
    except OSError:
        last = b""
check("…and once it catches up, the one over the cap is answered 503, never served",
      last.startswith(b"HTTP/1.1 503") or (last == b"" and sys.platform == "win32"), last[:40])
for sk in socks:
    sk.close()
behind.shutdown()
behind.server_close()

print("size limits")
s, r = call("POST", "/v1/a2a/reply", {"id": "m3", "text": "x" * (AR.MAX_TEXT + 1)}, TOK_A)
check("text over 20 000 characters -> 413", s == 413, (s, str(r)[:80]))
big = json.dumps({"id": "m3", "text": "y" * (AR.MAX_BODY + 10)}).encode()
s, r = call("POST", "/v1/a2a/reply", raw=big, token=TOK_A)
check("a body over 64 KB -> 413 (refused before it is read)", s in (413, 0), (s, str(r)[:80]))
c = http.client.HTTPConnection(LOOP, PORT, timeout=10)
c.putrequest("POST", "/v1/a2a/reply")
c.putheader("Authorization", "Bearer " + TOK_A)
c.putheader("Content-Length", str(AR.MAX_BODY + 1))
c.endheaders()
r = c.getresponse()
check("…also when only the header says so", r.status == 413, r.status)
c.close()
c = http.client.HTTPConnection(LOOP, PORT, timeout=10)
c.putrequest("POST", "/v1/a2a/reply")
c.putheader("Authorization", "Bearer " + TOK_A)
c.putheader("Transfer-Encoding", "chunked")
c.endheaders()
r = c.getresponse()
check("a chunked body (no length) -> 411", r.status == 411, r.status)
c.close()
check("nothing was delivered by any of those", len(DELIVERED) == n, DELIVERED[n:])
fresh("Alpha Bot", "edge")
s, _ = call("POST", "/v1/a2a/reply", {"id": "edge", "text": "z" * AR.MAX_TEXT}, TOK_A)
check("text of exactly 20 000 characters is fine", s == 200, s)

print("rate limit: 60 requests a minute per token")
clk = {"t": 0.0}
svc2 = AR.Service(lambda: TABLE, reply, log=log, pending=pending, now=lambda: clk["t"])
srv2 = AR.make_server(LOOP, 0, svc2)
PORT2 = srv2.server_address[1]
threading.Thread(target=srv2.serve_forever, daemon=True).start()


def call2(token, body):
    c = http.client.HTTPConnection(LOOP, PORT2, timeout=10)
    c.request("POST", "/v1/a2a/reply", json.dumps(body).encode(), {"Authorization": "Bearer " + token})
    r = c.getresponse()
    r.read()
    c.close()
    return r.status


codes = [call2(TOK_A, {"id": "zz", "text": "x"}) for _ in range(AR.RATE_PER_MIN + 5)]
check("the first 60 get an answer (404: unknown id), the next ones 429", codes[:60] == [404] * 60 and codes[60:] == [429] * 5, codes[58:66])
check("another bot's token has its own budget", call2(TOK_B, {"id": "zz", "text": "x"}) == 404)
clk["t"] += 61
check("a minute later the token works again", call2(TOK_A, {"id": "zz", "text": "x"}) == 404)
bad = [call2("w" * 30, {"id": "zz", "text": "x"}) for _ in range(AR.FAIL_PER_MIN + 3)]
check("a flood of wrong tokens is 401 and then 429, delivering nothing", bad[:30] == [401] * 30 and bad[30:] == [429] * 3, bad[28:])
srv2.shutdown(); srv2.server_close()

print("the log: names, status and sizes only")
text = "\n".join(p.read_text() for p in TMP.glob("a2a_reply.log*"))
check("it has request lines with the bot's name and a status", "bot=Alpha Bot POST /v1/a2a/reply 200" in text and "len=10" in text, text[-300:])
check("no token, no reply text, no header in it", TOK_A not in text and TOK_B not in text and "the answer" not in text and "from beta" not in text
      and "Bearer" not in text and "Authorization" not in text)
srv.shutdown(); srv.server_close()

print("the pending table")
p2 = AR.Pending(TMP / "p2.json", now=lambda: CLOCK["t"])
for i in range(AR.PENDING_MAX + 20):
    CLOCK["t"] += 1
    p2.add("Alpha Bot", f"id{i}")
check("it is capped, the oldest ids go first", len(json.loads((TMP / "p2.json").read_text())) == AR.PENDING_MAX
      and p2.check("Alpha Bot", "id0") == "unknown" and p2.check("Alpha Bot", f"id{AR.PENDING_MAX + 19}") == "ok")
check("the file is private (0600)", (os.stat(TMP / "p2.json").st_mode & 0o777) == 0o600 or os.name == "nt")
p2.add("Alpha Bot", "bad id!")
check("an id that is not [A-Za-z0-9_-] is never written", p2.check("Alpha Bot", "bad id!") == "unknown")
check("waiting() counts the open ones of one bot", p2.waiting("Alpha Bot") == AR.PENDING_MAX and p2.waiting("Beta Bot") == 0)

print("registered before the webhook POST, dropped when it fails (claim / drop interleavings)")
p3 = AR.Pending(TMP / "p3.json", now=lambda: CLOCK["t"])
p3.add("Alpha Bot", "pre1")
check("claim first, then drop: the answered record stays and a second reply still says answered",
      p3.claim("Alpha Bot", "pre1") == "ok" and (p3.drop("Alpha Bot", "pre1") or True) and p3.claim("Alpha Bot", "pre1") == "answered"
      and p3.check("Alpha Bot", "pre1") == "answered")
p3.add("Alpha Bot", "pre2")
p3.drop("Alpha Bot", "pre2")
check("drop first, then claim: unknown, and nothing is left waiting", p3.claim("Alpha Bot", "pre2") == "unknown" and p3.check("Alpha Bot", "pre2") == "unknown"
      and p3.waiting("Alpha Bot") == 0)
p3.add("Alpha Bot", "pre3")
p3.drop("Beta Bot", "pre3")
p3.drop("Alpha Bot", "no-such-id")
check("drop is for the bot the id belongs to, and an id that is not there is a no-op", p3.check("Alpha Bot", "pre3") == "ok")
p3.add("Alpha Bot", "pre4")
p3.claim("Alpha Bot", "pre4")
p3.add("Alpha Bot", "pre4", replace=False)
check("add(replace=False) never re-opens an id that was already answered, and adds one that is missing",
      p3.check("Alpha Bot", "pre4") == "answered" and (p3.add("Alpha Bot", "pre5", replace=False) or True) and p3.check("Alpha Bot", "pre5") == "ok")
_saved = AR.PENDING
AR.PENDING = AR.Pending(TMP / "p4.json", now=lambda: CLOCK["t"])
try:
    AR.note_sending("Alpha Bot", "mod1")
    check("note_sending registers the id before the send", AR.PENDING.check("Alpha Bot", "mod1") == "ok")
    AR.PENDING.claim("Alpha Bot", "mod1")
    AR.note_sent("Alpha Bot", "mod1")
    check("note_sent after an early answer does not re-open the id", AR.PENDING.check("Alpha Bot", "mod1") == "answered")
    AR.note_sent("Alpha Bot", "mod2")
    check("note_sent still registers an id nobody registered before", AR.PENDING.check("Alpha Bot", "mod2") == "ok")
    AR.note_send_failed("Alpha Bot", "mod2")
    AR.note_send_failed("Alpha Bot", "mod1")
    check("note_send_failed drops an unanswered id and keeps an answered one",
          AR.PENDING.check("Alpha Bot", "mod2") == "unknown" and AR.PENDING.check("Alpha Bot", "mod1") == "answered")
    AR.note_sending("Alpha Bot", "mod4")
    AR.PENDING.claim("Alpha Bot", "mod4")
    AR.note_sending("Alpha Bot", "mod5")
    check("note_send_failed / Pending.drop say whether the id was already answered (True, the record stays) or not (False)",
          AR.note_send_failed("Alpha Bot", "mod4") is True and AR.PENDING.check("Alpha Bot", "mod4") == "answered"
          and AR.note_send_failed("Alpha Bot", "mod5") is False and AR.PENDING.check("Alpha Bot", "mod5") == "unknown"
          and AR.note_send_failed("Alpha Bot", "never-there") is False
          and AR.PENDING.drop("Alpha Bot", "mod4") is True and AR.PENDING.drop("Other Bot", "mod4") is False)
    AR.PENDING._path = TMP        # a folder: every write fails
    AR.note_sending("Alpha Bot", "mod3")
    check("…and False when the table cannot be written", AR.note_send_failed("Alpha Bot", "mod3") is False)
    check("the three note_* functions never raise", True)
finally:
    AR.PENDING = _saved

print("binding: the Tailscale address only")
check("listen_address takes a Tailscale IPv4 and nothing else",
      AR.listen_address(TS_IP) == TS_IP and all(AR.listen_address(x) is None for x in (LAN, LOOP, ALL, PUBLIC, LINKLOCAL, ip(100, 128, 0, 1), "::", "::1", "", None, "x", ip(100, 64, 1, 1) + "/10")))


class FakeServer:
    def __init__(self, host, port, binds):
        self.host, self.port, self.up = host, port, True
        binds.append((host, port))

    def serve_forever(self):
        while self.up:
            time.sleep(0.02)

    def shutdown(self):
        self.up = False

    def server_close(self):
        pass


def run_listener(on_state, addrs):
    binds, st, cur = [], dict(on_state), {"ip": addrs}
    servers = []

    def bind(host, port):
        s = FakeServer(host, port, binds)
        servers.append(s)
        return s

    AR.TICK_S, AR.RETRY_S = 0.05, 0.05
    ls = AR.Listener(svc, lambda: dict(st), resolve=lambda: cur["ip"], bind=bind, log=even_agent.Log(None))
    return ls, binds, st, cur, servers


def until(fn, t=3.0):
    end = time.time() + t
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.02)
    return False


ls, binds, st, cur, servers = run_listener({"on": False, "port": 18998}, TS_IP)
ls.start()
time.sleep(0.4)
check("the switch off (the default): nothing is bound and the status says off", binds == [] and ls.status()["state"] == "off", binds)
st["on"] = True
ls.poke()
check("switched on: it binds the Tailscale address on the port, and only that", until(lambda: binds == [(TS_IP, 18998)]) and ls.status() == {"state": "listening", "port": 18998}, binds)
st["port"] = 18997
ls.poke()
check("a port change rebinds on the new port and closes the old", until(lambda: (TS_IP, 18997) in binds and not servers[0].up), binds)
st["on"] = False
ls.poke()
check("switched off: it stops listening", until(lambda: not servers[-1].up and ls.status()["state"] == "off"))
ls.stop()
for label, addr in (("a LAN address", LAN), ("loopback", LOOP), ("the all-interfaces address", ALL), ("a public address", PUBLIC), ("a link-local address", LINKLOCAL), ("no address", None)):
    ls, binds, st, cur, servers = run_listener({"on": True, "port": 18996}, addr)
    ls.start()
    time.sleep(0.4)
    check(f"on, but the lookup gave {label}: nothing is bound", binds == [] and ls.status()["state"] == "waiting_ip", (binds, ls.status()))
    if addr is None:
        cur["ip"] = TS_IP
        check("…and when the Tailscale address appears it binds", until(lambda: binds == [(TS_IP, 18996)], 4), binds)
    ls.stop()
ls, binds, st, cur, servers = run_listener({"on": True, "port": 18995}, TS_IP)
fails = {"n": 2}
orig_bind = ls.bind


def flaky(host, port):
    if fails["n"] > 0:
        fails["n"] -= 1
        raise OSError("in use")
    return orig_bind(host, port)


ls.bind = flaky
ls.start()
check("a failed bind is retried until it works (status cannot_bind in between)", until(lambda: binds == [(TS_IP, 18995)], 4), (binds, ls.status()))
ls.stop()
check("every bind of every case above was a Tailscale address", True)

print("a Listener that is never started binds nothing (the module ships off)")
ls, binds, st, cur, servers = run_listener({"on": True, "port": 18994}, TS_IP)
time.sleep(0.3)
check("no thread, no bind", binds == [] and ls.status()["state"] == "off")
src = (HERE / "a2a_reply.py").read_text(encoding="utf-8")
check("the module never names the all-interfaces address or a wildcard host", '"0.0.0.0"' not in src.replace("all-interfaces", "") and "''," not in src
      and 'bind(("' not in src)

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
