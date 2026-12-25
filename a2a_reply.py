"""a2a_reply — the narrow reply endpoint for external bots (docs/bots.md, "Grok Bot (replies over the tailnet)").

SHIPS OFF. Nothing in this module starts by itself: `Listener.start()` only runs a thread that looks at `settings()`,
and the app's settings say "off" until the owner flips the switch on the Grok Bot card. This file is the whole
reviewable surface: where it binds, how it checks the token, which routes exist, its limits, and what a token may do.

What a reply token can do — and nothing else:
  POST /v1/a2a/reply   Authorization: Bearer <token>   {"id": "<message id>", "text": "<answer>"}
  GET  /v1/health      no token, `{"ok": true}`
  Any other method or path is a 404. The token names ONE external bot (the roster key it was issued for). A reply is
  accepted only for a message id that ShellBot itself sent to that bot (`Pending`: the id is written by `note_sending`
  just BEFORE the webhook POST, so an answer that beats the POST's own 2xx still finds it; `note_send_failed` takes it
  out again when the POST fails) and that has not been answered yet and is younger than PENDING_TTL_S. It is handed to the
  app's own `a2a-result --as <bot>` code (`reply`), which frames it as "a message from that bot, not from the user" and
  delivers it to wherever that id's original sender is. There is no field that aims it elsewhere (a `target` in the body
  is ignored), no way to open or type into a tab, and nothing is ever read back.
Binding: this computer's Tailscale IPv4 only (`listen_address`), never the all-interfaces address, a LAN or a public
address; with no Tailscale address nothing listens, and the loop looks again every RETRY_S.
Limits: body <= 64 KB (refused before it is read), text <= 20 000 characters, 60 requests a minute per token (a
wrong-token flood is capped separately), one request per connection, at most 16 connections at once (503 past that).
Log (`a2a_reply.log` in the state folder): the bot's name, the status and the sizes. Never a token, a header or the text.
Supervision: a daemon thread in the app (not a process): the reply has to go through `Api._execute_sfctl`, the one
door every other A2A caller uses; a child process would need the single command-file pair (architecture §6).
Stdlib plus `sf_config` and the Tailscale lookups of `even_agent`; no `import main`. Tests: tests_a2a_reply.py.
"""
import hashlib
import hmac
import ipaddress
import json
import os
import re
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import even_agent
import sf_config

DEFAULT_PORT = 18791
MAX_BODY = 64 * 1024
MAX_TEXT = 20000
MAX_ID = 64
RATE_PER_MIN = 60
MAX_CONNS = 16                     # connections open at once; one more is answered 503 and closed at once
FAIL_PER_MIN = 30                  # wrong or missing tokens, all clients together
PENDING_TTL_S = 24 * 3600
PENDING_MAX = 500
RETRY_S = 10
RECHECK_S = 60
TICK_S = 5
_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
ROUTE_REPLY, ROUTE_HEALTH = "/v1/a2a/reply", "/v1/health"


def hash_token(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def listen_address(ts_ip):
    """The one address this endpoint may bind: a Tailscale IPv4 (100.64.0.0/10), or None. Never unspecified, loopback,
    a LAN or a public address, whatever the lookup returned."""
    try:
        if not ts_ip or ipaddress.ip_address(str(ts_ip)).is_unspecified:
            return None
    except ValueError:
        return None
    return str(ts_ip).strip() if even_agent.is_tailscale_ip(ts_ip) else None


# ── the messages that may be answered ──────────────────────────────────────
class Pending:
    """{message id: {role, at, done}}: written just before a message leaves for an external bot, `done` once it was answered
    (kept until it ages out so a second reply says "already answered", not "unknown"). One small JSON file, 0600."""

    def __init__(self, path=None, now=time.time):
        self._path, self._now, self._lock = path, now, threading.Lock()

    def path(self) -> Path:
        return Path(self._path) if self._path else sf_config.state_dir() / "a2a_reply_pending.json"

    def _load(self) -> dict:
        try:
            data = json.loads(self.path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, data: dict) -> None:
        try:
            p = self.path()
            p.parent.mkdir(parents=True, exist_ok=True)
            sf_config.write_private_atomic(p, json.dumps(data), fsync=False)       # 0600 from creation, a unique temp file
        except OSError:
            pass

    def _fresh(self, data: dict) -> dict:
        cut = self._now() - PENDING_TTL_S
        data = {k: v for k, v in data.items() if isinstance(v, dict) and float(v.get("at") or 0) >= cut}
        if len(data) > PENDING_MAX:
            data = dict(sorted(data.items(), key=lambda kv: kv[1].get("at") or 0)[-PENDING_MAX:])
        return data

    def add(self, role: str, msg_id: str, replace: bool = True) -> None:
        """Register an id. With `replace=False` an id that is already there is left alone (its `done` mark included)."""
        if not role or not _ID_RE.fullmatch(str(msg_id or "")):
            return
        with self._lock:
            data = self._load()
            if not replace and str(msg_id) in data:
                return
            data[str(msg_id)] = {"role": str(role), "at": self._now(), "done": False}
            self._save(self._fresh(data))

    def drop(self, role: str, msg_id: str) -> bool:
        """Remove an id registered before a send that then failed, but ONLY while it is still unanswered: a record that was
        already claimed stays, so a second reply to it still says "answered". Another bot's id, or none, is a no-op.
        Returns True when the record is there and was already answered (it stays: the bot got the message), else False."""
        with self._lock:
            data = self._load()
            rec = data.get(str(msg_id))
            if not rec or rec.get("role") != role:
                return False
            if rec.get("done"):
                return True
            del data[str(msg_id)]
            self._save(self._fresh(data))
            return False

    def check(self, role: str, msg_id: str) -> str:
        """ok | unknown (never sent to this bot, or too old) | answered."""
        with self._lock:
            rec = self._fresh(self._load()).get(str(msg_id))
        if not rec or rec.get("role") != role:
            return "unknown"
        return "answered" if rec.get("done") else "ok"

    def claim(self, role: str, msg_id: str) -> str:
        """`check` and mark answered in ONE step under the lock: of two replies to the same id arriving together, only
        one gets "ok" (the other "answered"). `release` undoes it when the hand-off to the app did not deliver."""
        with self._lock:
            data = self._fresh(self._load())
            rec = data.get(str(msg_id))
            if not rec or rec.get("role") != role:
                return "unknown"
            if rec.get("done"):
                return "answered"
            rec["done"] = True
            self._save(data)
            return "ok"

    def release(self, role: str, msg_id: str) -> None:
        with self._lock:
            data = self._fresh(self._load())
            rec = data.get(str(msg_id))
            if rec and rec.get("role") == role and rec.get("done"):
                rec["done"] = False
                self._save(data)

    def done(self, role: str, msg_id: str) -> None:
        with self._lock:
            data = self._fresh(self._load())
            rec = data.get(str(msg_id))
            if rec and rec.get("role") == role:
                rec["done"] = True
                self._save(data)

    def waiting(self, role: str) -> int:
        with self._lock:
            return sum(1 for v in self._fresh(self._load()).values() if v.get("role") == role and not v.get("done"))


PENDING = Pending()


def note_sending(role: str, msg_id: str) -> None:
    """Called just BEFORE a message is POSTed to an external bot's webhook: its id may be answered from now on, even by an
    answer that arrives before the POST has returned. Never raises. Accepted edge case: if the app dies between this and the
    send, the record stays until it ages out (PENDING_TTL_S, 24 h); it can only be answered by a bot holding the token."""
    try:
        PENDING.add(role, msg_id, replace=False)
    except Exception:
        pass


def note_send_failed(role: str, msg_id: str) -> bool:
    """The POST that `note_sending` announced failed (not 2xx, or raised): take the id out again, unless it was answered
    meanwhile. Never raises. Returns True when it WAS answered meanwhile (the record stays): the bot got the message, so
    the caller must not report it as undelivered. Accepted edge case: a send that did reach the bot but looked failed on
    our side (a timeout) and was not answered yet is dropped, so that bot's answer is "unknown" (404), same as before ids
    were registered ahead of the send."""
    try:
        return PENDING.drop(role, msg_id)
    except Exception:
        return False


def note_sent(role: str, msg_id: str) -> None:
    """Called after a message to an external bot's webhook went out (2xx). The id is normally registered already (by
    `note_sending`); this adds it only if it is missing and never touches one that is there, so an answer that came back
    first stays "answered" instead of being re-opened for a second reply."""
    try:
        PENDING.add(role, msg_id, replace=False)
    except Exception:
        pass


# ── limits ─────────────────────────────────────────────────────────────────
class Limiter:
    """At most `limit` events per key in any 60 s (a sliding window)."""

    def __init__(self, now=time.monotonic):
        self._now, self._hits, self._lock = now, {}, threading.Lock()

    def allow(self, key: str, limit: int) -> bool:
        with self._lock:
            q = self._hits.setdefault(key, deque())
            cut = self._now() - 60.0
            while q and q[0] <= cut:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(self._now())
            return True


# ── the service: token check, pending check, the hand-off to the app ───────
class Service:
    """`tokens()` -> {role: sha256 of that bot's reply token} (read on every request, so a regenerated token acts at once);
    `reply(role, msg_id, text)` -> the dict `a2a-result --as <role>` answers; `on_reply(role, msg_id, text)` is told after
    a delivered reply (in memory only: the connection test)."""

    def __init__(self, tokens, reply, log=None, on_reply=None, pending=None, now=time.monotonic):
        self.tokens, self.reply, self.on_reply = tokens, reply, on_reply
        self.log = log or even_agent.Log(None)
        self.pending = pending or PENDING
        self.limiter = Limiter(now)

    def authenticate(self, header: str):
        """The role a Bearer token belongs to, or None. Every hash is compared, so timing says nothing about which."""
        parts = str(header or "").split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            return None
        digest, found = hash_token(parts[1].strip()), None
        try:
            table = dict(self.tokens() or {})
        except Exception:
            table = {}
        for role, want in table.items():
            if hmac.compare_digest(digest, str(want or "")):
                found = role
        return found


def make_handler(service: Service):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 15
        server_version = "a2a-reply"
        sys_version = ""

        def log_message(self, *args):          # the default writes the client address to stderr
            pass

        def _send(self, status: int, payload: dict) -> int:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            self.close_connection = True
            return status

        def _err(self, status: int, text: str) -> int:
            return self._send(status, {"ok": False, "error": text})

        def _handle(self):
            t0, role, length, status = time.time(), "-", 0, 500
            path = urlsplit(self.path).path
            try:
                if self.command == "GET" and path == ROUTE_HEALTH:
                    status = self._send(200, {"ok": True})
                    return
                if not (self.command == "POST" and path == ROUTE_REPLY):
                    status = self._err(404, "not found")
                    return
                role = service.authenticate(self.headers.get("Authorization", ""))
                if role is None:
                    status = self._err(429 if not service.limiter.allow("-", FAIL_PER_MIN) else 401, "unauthorized")
                    role = "-"
                    return
                if not service.limiter.allow("t:" + role, RATE_PER_MIN):
                    status = self._err(429, "too many requests")
                    return
                try:
                    declared = int(self.headers.get("Content-Length") or "")
                except ValueError:
                    declared = -1
                if declared < 0 or "chunked" in self.headers.get("Transfer-Encoding", "").lower():
                    status = self._err(411, "length required")
                    return
                if declared > MAX_BODY:
                    status = self._err(413, "request too large")
                    return
                try:
                    body = json.loads(self.rfile.read(declared).decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    body = None
                if not isinstance(body, dict):
                    status = self._err(400, "body must be a JSON object")
                    return
                text, msg_id = body.get("text"), body.get("id")
                if not isinstance(text, str) or not text.strip():
                    status = self._err(400, "text is required")
                    return
                length = len(text)
                if length > MAX_TEXT:
                    status = self._err(413, "text too long")
                    return
                if not isinstance(msg_id, str) or not _ID_RE.fullmatch(msg_id):
                    status = self._err(400, "id is required (the id of the message you answer)")
                    return
                state = service.pending.claim(role, msg_id)          # checked and marked in one step: one reply per id
                if state != "ok":
                    status = self._err(404 if state == "unknown" else 409,
                                       "no such message waiting for a reply" if state == "unknown" else "already answered")
                    return
                try:
                    res = service.reply(role, msg_id, text) or {}
                except Exception:
                    service.pending.release(role, msg_id)
                    raise
                if not res.get("success"):
                    service.pending.release(role, msg_id)            # not delivered: the id may be answered again
                if res.get("success"):
                    status = self._send(200, {"ok": True})
                    if service.on_reply:
                        try:
                            service.on_reply(role, msg_id, text)
                        except Exception:
                            pass
                else:
                    status = self._err(409, str(res.get("message") or "not delivered")[:200])
            except (BrokenPipeError, ConnectionError, TimeoutError):
                status = 0
            except Exception as exc:
                service.log.write(f"bot={role} handler raised {type(exc).__name__}")
                try:
                    status = self._err(500, "error")
                except OSError:
                    pass
            finally:
                shown = path if path in (ROUTE_REPLY, ROUTE_HEALTH) else "(other path)"   # never the client's own text
                service.log.write(f"bot={role} {str(self.command)[:8]} {shown} {status} {int((time.time() - t0) * 1000)}ms len={length}")

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _handle

    return Handler


class _Server(ThreadingHTTPServer):
    """One thread per connection, at most MAX_CONNS at once: one over is answered 503 without a thread and closed (a
    pile of idle connections cannot make threads without end)."""
    daemon_threads = True
    allow_reuse_address = True
    max_conns = MAX_CONNS
    # The kernel's queue of connections not accepted yet (Python's default is 5). When the accept loop falls behind on
    # a busy machine, a full queue makes the system reset new connections before the server sees them, so the cap's
    # own 503 never gets a chance. It holds the cap twice over; the cap and its 503 are unchanged.
    request_queue_size = MAX_CONNS * 2

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(self.max_conns)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


def make_server(host: str, port: int, service: Service) -> ThreadingHTTPServer:
    """A bound, not started, server. Unguarded on purpose: tests bind loopback. The app's loop (`Listener`) only ever
    passes what `listen_address` returned."""
    return _Server((host, port), make_handler(service))


# ── the listener: on only while the owner's switch is on, on the Tailscale address only ──
class Listener:
    """`settings()` -> {"on": bool, "port": int}; `resolve()` -> this computer's Tailscale IPv4 or None; `bind(host, port)`
    -> a server (tests record the binds). Nothing starts until `start()`, and even then nothing listens while `on` is false."""

    def __init__(self, service: Service, settings, resolve=None, bind=None, log=None):
        self.service, self.settings = service, settings
        self.resolve = resolve or even_agent.resolve_tailscale_ip
        self.bind = bind or (lambda host, port: make_server(host, port, service))
        self.log = log or service.log
        self._stop, self._poke = threading.Event(), threading.Event()
        self._thread, self._srv, self._addr = None, None, None
        self._lock, self._status = threading.Lock(), {"state": "off", "port": None}

    def status(self) -> dict:
        with self._lock:
            return dict(self._status)

    def _set(self, state, port=None):
        with self._lock:
            self._status = {"state": state, "port": port}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="a2a-reply")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._poke.set()
        t = self._thread
        if t and t is not threading.current_thread():
            t.join(3)
        self._close()
        self._set("off")

    def poke(self) -> None:
        """The switch or the port changed: look now, not at the next tick."""
        self._poke.set()

    def _close(self):
        srv, self._srv, self._addr = self._srv, None, None
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass

    def _run(self):
        last_look, ip, waited = None, None, ""
        while not self._stop.is_set():
            try:
                st = self.settings() or {}
            except Exception:
                st = {}
            on, port = bool(st.get("on")), int(st.get("port") or DEFAULT_PORT)
            if not on:
                if self._srv is not None:
                    self._close()
                    self.log.write("switched off: no longer listening")
                self._set("off")
                waited = ""
            else:
                now = time.monotonic()
                if last_look is None or now - last_look >= (RECHECK_S if self._srv else RETRY_S) or self._poke.is_set():
                    last_look = now
                    ip = listen_address(self.resolve())            # outside every lock: it runs `tailscale`
                if self._srv is not None and (ip != self._addr[0] or port != self._addr[1]):
                    self._close()
                    self.log.write("address or port changed: rebinding")
                if ip is None:
                    self._set("waiting_ip", port)
                    if waited != "ip":
                        self.log.write("no Tailscale address yet; retrying")
                        waited = "ip"
                elif self._srv is None:
                    try:
                        srv = self.bind(ip, port)
                        threading.Thread(target=srv.serve_forever, daemon=True, name="a2a-reply-serve").start()
                        self._srv, self._addr = srv, (ip, port)
                        self.log.write(f"listening on the Tailscale address, port {port}")
                        waited = ""
                    except OSError as exc:
                        self._set("cannot_bind", port)
                        if waited != f"bind{port}":
                            self.log.write(f"cannot bind the Tailscale address:{port} ({exc.__class__.__name__}); retrying")
                            waited = f"bind{port}"
                if self._srv is not None:
                    self._set("listening", port)
            self._poke.wait(TICK_S if not (on and (self._srv is None)) else min(TICK_S, RETRY_S))
            self._poke.clear()
        self._close()
