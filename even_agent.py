#!/usr/bin/env python3
"""even_agent — an OpenAI-compatible "Custom Agent" endpoint for Even Realities glasses (`experimental_even_agent`).

A standalone process (stdlib plus the leaf modules `even_store` / `sf_config`), started by the app as a
supervised child (api_even.py / even_supervisor.py) or by hand:

    python3 even_agent.py serve [--port N] [--state-dir DIR]     (foreground)

What it does: the phone's Even app posts one spoken sentence to `POST /v1/chat/completions` with a Bearer
token; the endpoint answers with text for the glasses. `GET /v1/models` answers the app's connection check.
Both routes need the token; a token belongs to one saved connection, a connection to one local bot and one
persistent Claude session (even_store.py).

Two modes per connection (`mode` in connections.json, even_live.py picks): `live` (the default) types the
glasses' words into an allow-listed bot's own running tab and brings its answer back, so work can be handed out
by voice; `readonly` answers from a headless Claude that cannot act:

    claude -p --restricted --strict-mcp-config --tools Read,Grep,Glob,WebSearch --disable-slash-commands
           --permission-mode default --model <sonnet by default> --output-format stream-json --verbose

(`--restricted` ignores every settings file, removes command-running tools and WebFetch and confines file tools to
the connection's own empty workspace; the stream's `system/init` event is checked, `check_init`, before the answer
is trusted.) A live tab is NOT read-only: if your bots' tabs run with permissions bypassed (common), the glasses can make them act as freely as you can, so what protects it is the token,
the bind (Tailscale, plus the LAN only when the person turned it on), the per-connection allow list and the 「（眼鏡）」 mark on every line. The endpoint reaches the
app only through sfctl's command-file RPC (even_live.py) and never calls A2A or Frame Link. It listens on this
computer's Tailscale address (100.64.0.0/10) and, only while the person has turned the LAN switch on
(`even_agent.lan` in config.json, off by default), also on each private LAN IPv4 address of this computer (10/8,
172.16/12, 192.168/16), each on its own address. Never on the all-interfaces address, loopback, link-local, CGNAT
other than Tailscale's own, or a public address (tests call `make_server` on loopback with a fake backend).

Logs hold time, connection id, route, status, latency and prompt length: never a header, a token or text.
"""
import argparse
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import even_store
import sf_config

MODEL_ID = "shellframe"
MAX_BODY = 64 * 1024
REPLY_CAP = 1500
ALLOWED_TOOLS = ("Read", "Grep", "Glob", "WebSearch")
DEFAULT_SETTINGS = {"port": even_store.DEFAULT_PORT, "model": "sonnet", "timeout_s": 90, "style_prompt": "",
                    "live_wait_s": 20, "live_prompt": "", "lan": False}
LOG_MAX = 1024 * 1024
RETRY_S = 10
RECHECK_S = 60
TICK_S = 5                  # serve looks at the settings (the LAN switch, the port) at least this often; addresses on RECHECK_S

MSG_EMPTY = "沒有收到文字。"
MSG_NEW = "已開始新對話。"
MSG_BUSY = "上一句還在處理，請稍等一下再問。"
MSG_TIMEOUT = "處理逾時，請再問一次或說短一點。"
MSG_FAIL = "暫時無法回答（錯誤已記錄）。"
MSG_GUARD = "安全檢查沒通過，這次不回答。"
MSG_LOST = "（先前的對話接不上，已開新對話）"
RESET_PHRASES = ("新對話", "/new")

STYLE_DEFAULT = ("這段文字是使用者戴 Even Realities 眼鏡用語音輸入的，可能有辨識錯誤，請依語意理解。"
                 "用繁體中文口語回答，約 200 字以內，除非使用者明確要求詳細。"
                 "不要用 Markdown 表格、程式碼區塊、標題或連結清單。")
READONLY = ("這個通道是唯讀的：不能寄信或傳訊息、付款、發佈、刪除或修改檔案、執行指令，也不能派工給其他 bot。"
            "被要求做這些事時，直接說眼鏡通道做不到，建議回到電腦前處理。")


# ── settings ───────────────────────────────────────────────────────────────
def load_settings(cfg=None) -> dict:
    """config.json's `even_agent` block over the defaults, each value checked. Never Opus."""
    raw = ((cfg if cfg is not None else even_store.read_config()).get("even_agent") or {})
    out = dict(DEFAULT_SETTINGS)
    try:
        port = int(raw.get("port", out["port"]))
        if 1 <= port <= 65535:
            out["port"] = port
    except (TypeError, ValueError):
        pass
    model = str(raw.get("model") or "").strip()
    if model and re.fullmatch(r"[A-Za-z0-9._\[\]-]{1,60}", model) and "opus" not in model.casefold():
        out["model"] = model
    try:
        t = float(raw.get("timeout_s", out["timeout_s"]))
        if 5 <= t <= 600:
            out["timeout_s"] = t
    except (TypeError, ValueError):
        pass
    try:
        w = float(raw.get("live_wait_s", out["live_wait_s"]))
        if 3 <= w <= 60:
            out["live_wait_s"] = w
    except (TypeError, ValueError):
        pass
    out["lan"] = raw.get("lan") is True              # also listen on the private LAN addresses; only a real true counts
    lp = raw.get("live_prompt")
    if isinstance(lp, str) and lp.strip():
        out["live_prompt"] = lp.strip()[:1000]
    style = raw.get("style_prompt")
    if isinstance(style, str) and style.strip():
        out["style_prompt"] = style.strip()[:2000]
    return out


# ── log ────────────────────────────────────────────────────────────────────
class Log:
    """even_agent.log, rotated at 1 MB (one old copy kept). Callers pass fixed fields only."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()

    def write(self, line: str) -> None:
        if self.path is None:
            return
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
        with self._lock:
            try:
                if self.path.exists() and self.path.stat().st_size > LOG_MAX:
                    os.replace(self.path, str(self.path) + ".1")
                with sf_config.open_private(self.path, "a") as fh:      # 0600, like the debug log (the folder is 0700 as well)
                    fh.write(f"{stamp} {line}\n")
            except OSError:
                pass


# ── the Tailscale address ──────────────────────────────────────────────────
_TS_NET = ipaddress.ip_network("100.64.0.0/10")
_IFACE_RE = re.compile(r"(?:\binet\s+|IPv4[^:\n]*:\s*)(\d{1,3}(?:\.\d{1,3}){3})")
TAILSCALE_CLIS = ("/usr/local/bin/tailscale", "/opt/homebrew/bin/tailscale",
                  "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
                  r"C:\Program Files\Tailscale\tailscale.exe")


def is_tailscale_ip(text) -> bool:
    try:
        addr = ipaddress.ip_address(str(text).strip())
    except ValueError:
        return False
    return addr.version == 4 and addr in _TS_NET


def parse_interface_text(text: str):
    """The first 100.64.0.0/10 address in `ifconfig -a`, `ip addr` or `ipconfig` output, else None."""
    for m in _IFACE_RE.finditer(text or ""):
        if is_tailscale_ip(m.group(1)):
            return m.group(1)
    return None


def _tailscale_clis(which=shutil.which, exists=os.path.exists) -> list:
    """The Tailscale command line tools that exist here, the one on PATH first, each once."""
    out = []
    for cli in [which("tailscale")] + [p for p in TAILSCALE_CLIS if exists(p)]:
        if cli and cli not in out:
            out.append(cli)
    return out


def resolve_tailscale_ip(run=subprocess.run, which=shutil.which):
    """This computer's Tailscale IPv4, or None: the CLI first, then the interface list."""
    for cli in _tailscale_clis(which):
        try:
            r = run([cli, "ip", "-4"], capture_output=True, text=True, timeout=8)
        except Exception:
            continue
        for line in (getattr(r, "stdout", "") or "").splitlines():
            if is_tailscale_ip(line):
                return line.strip()
    for argv in ((["ipconfig"],) if os.name == "nt" else (["ifconfig", "-a"], ["ip", "-4", "-o", "addr"])):
        try:
            r = run(argv, capture_output=True, text=True, timeout=8)
        except Exception:
            continue
        hit = parse_interface_text(getattr(r, "stdout", "") or "")
        if hit:
            return hit
    return None


_DNS_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def _host_name_ok(name: str) -> bool:
    return 0 < len(name) <= 253 and all(_DNS_LABEL.fullmatch(part) for part in name.split("."))


def tailscale_dns_name(run=subprocess.run, which=shutil.which):
    """This computer's MagicDNS name (`Self.DNSName` of `tailscale status --json`, no trailing dot), or None."""
    for cli in _tailscale_clis(which):
        try:
            r = run([cli, "status", "--json"], capture_output=True, text=True, timeout=8)
            data = json.loads(getattr(r, "stdout", "") or "")
            name = str(((data or {}).get("Self") or {}).get("DNSName") or "").strip().rstrip(".")
        except Exception:
            continue
        if name and _host_name_ok(name):
            return name
    return None


# ── this computer's private LAN addresses ──────────────────────────────────
_LAN_NETS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))   # RFC 1918, nothing else
_IF_HEAD = re.compile(r"^(\S+?):\s+flags=\w+<([^>]*)>")
_IF_INET = re.compile(r"^\s+inet\s+(\d{1,3}(?:\.\d{1,3}){3})\b")
_IP_O_LINE = re.compile(r"^\d+:\s+\S+\s+inet\s+(\d{1,3}(?:\.\d{1,3}){3})/")
_IPCONFIG = re.compile(r"IPv4[^:\n]*:\s*(\d{1,3}(?:\.\d{1,3}){3})")


def is_private_lan_ip(text) -> bool:
    """True for an RFC 1918 IPv4 address only: not CGNAT, loopback, link-local, a documentation range or a public one."""
    try:
        addr = ipaddress.ip_address(str(text).strip())
    except ValueError:
        return False
    return addr.version == 4 and any(addr in net for net in _LAN_NETS)


def parse_up_ipv4(text: str) -> list:
    """Every IPv4 address on an interface that is up, from `ifconfig -a` (an interface without UP in its flags, or
    with `status: inactive`, is skipped), `ip -4 -o addr show up` or `ipconfig` output."""
    found, block_up, block = [], False, []

    def flush():
        if block_up:
            found.extend(block)
        block.clear()

    for line in (text or "").splitlines():
        head = _IF_HEAD.match(line)
        if head:
            flush()
            block_up = "UP" in head.group(2).split(",")
            continue
        if block_up and re.match(r"^\s+status:\s*inactive", line):
            block_up = False
            continue
        m = _IF_INET.match(line)
        if m:
            block.append(m.group(1))
            continue
        m = _IP_O_LINE.match(line) or _IPCONFIG.search(line)
        if m:
            found.append(m.group(1))
    flush()
    return found


def private_lan_ips(run=subprocess.run) -> list:
    """This computer's private LAN IPv4 addresses on interfaces that are up (see is_private_lan_ip), each once."""
    for argv in ((["ipconfig"],) if os.name == "nt" else (["ifconfig", "-a"], ["ip", "-4", "-o", "addr", "show", "up"])):
        try:
            r = run(argv, capture_output=True, text=True, timeout=8)
        except Exception:
            continue
        ips = parse_up_ipv4(getattr(r, "stdout", "") or "")
        if ips:
            out = []
            for ip in ips:
                if is_private_lan_ip(ip) and ip not in out:
                    out.append(ip)
            return out
    return []


def local_host_name(run=subprocess.run, platform=None):
    """The name other computers on the same network reach this one by (`<name>.local`), where that is the platform's
    convention: macOS's LocalHostName. None elsewhere (Windows has no mDNS name by default; Linux depends on Avahi)."""
    if (platform or sys.platform) != "darwin":
        return None
    try:
        r = run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=5)
        name = (getattr(r, "stdout", "") or "").strip()
    except Exception:
        return None
    return name + ".local" if name and re.fullmatch(r"[A-Za-z0-9-]{1,63}", name) else None


# ── the runner: one read-only headless Claude per request ─────────────────
@dataclass
class RunRequest:
    prompt: str
    session_id: str
    resume: bool
    cwd: str
    system_prompt: str
    model: str
    timeout_s: float


@dataclass
class RunResult:
    ok: bool
    text: str = ""
    session_id: str = ""
    error: str = ""            # timeout | guard | resume | error


def find_claude() -> str:
    found = shutil.which("claude")
    if found:
        return found
    for p in (Path.home() / ".local" / "bin" / "claude", Path("/opt/homebrew/bin/claude"),
              Path("/usr/local/bin/claude")):
        if p.exists():
            return str(p)
    return "claude"


def build_argv(req: RunRequest, claude_bin: str = "claude") -> list:
    """The whole command line. This list is the read-only guarantee; tests pin it."""
    argv = [claude_bin, "-p", "--restricted", "--strict-mcp-config",
            "--tools", ",".join(ALLOWED_TOOLS), "--disable-slash-commands",
            "--permission-mode", "default", "--model", req.model,
            "--output-format", "stream-json", "--verbose",
            "--append-system-prompt", req.system_prompt]
    argv += ["--resume", req.session_id] if req.resume else ["--session-id", req.session_id]
    return argv


ENV_ALLOW = ("HOME", "USER", "LOGNAME", "PATH", "LANG", "LC_ALL", "TMPDIR", "SHELL")


def build_env(base=None) -> dict:
    """Only what Claude needs to find its login. No ShellFrame, bridge or API variables go along.
    (A bot bound to an account profile is not followed: ShellFrame binds profiles to tabs, not to bots.)"""
    src = os.environ if base is None else base
    env = {k: src[k] for k in ENV_ALLOW if k in src}
    extra = [str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]
    parts = (env.get("PATH") or "").split(os.pathsep) if env.get("PATH") else []
    env["PATH"] = os.pathsep.join(parts + [p for p in extra if p not in parts])
    return env


def check_init(event: dict):
    """None when a `system/init` event shows the read-only set and nothing else, else the reason."""
    tools = event.get("tools")
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
        return "no tool list"
    extra = sorted(set(tools) - set(ALLOWED_TOOLS))
    if extra:
        return "tools outside the allowed set: " + ",".join(extra)
    servers = event.get("mcp_servers")
    if not isinstance(servers, list) or servers:
        return "an MCP server is attached"
    if event.get("permissionMode") != "default":
        return "permission mode is not default"
    return None


_ACTIVE = set()
_ACTIVE_LOCK = threading.Lock()


def kill_group(proc, grace: float = 3.0) -> None:
    """SIGTERM the process group, SIGKILL after `grace` seconds if it is still there."""
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            proc.terminate()
        else:
            os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        proc.wait(timeout=grace)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        if os.name == "nt":
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def kill_all_active() -> None:
    with _ACTIVE_LOCK:
        procs = list(_ACTIVE)
    for p in procs:
        kill_group(p, grace=1.0)


def run_claude(req: RunRequest, log=None, conn_id="-", claude_bin=None) -> RunResult:
    argv = build_argv(req, claude_bin or find_claude())
    popen_kw = {"start_new_session": True} if os.name != "nt" else {
        "creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                cwd=req.cwd, env=build_env(), **popen_kw)
    except OSError:
        if log:
            log.write(f"conn={conn_id} runner could not start")
        return RunResult(False, error="error")
    with _ACTIVE_LOCK:
        _ACTIVE.add(proc)
    state = {"init": False, "guard": "", "result": None, "err": b""}

    def _feed():
        try:
            proc.stdin.write(req.prompt.encode("utf-8"))
            proc.stdin.close()
        except (OSError, ValueError):
            pass

    def _read_err():
        try:
            state["err"] = proc.stderr.read(8192) or b""
            proc.stderr.read()
        except (OSError, ValueError):
            pass

    def _read_out():
        try:
            for raw in proc.stdout:
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                if ev.get("type") == "system" and ev.get("subtype") == "init":
                    why = check_init(ev)
                    if why:
                        state["guard"] = why
                        kill_group(proc)
                        return
                    state["init"] = True
                    if log:
                        log.write(f"conn={conn_id} init-guard ok tools={','.join(sorted(ev['tools']))} "
                                  f"mcp={len(ev['mcp_servers'])} mode={ev['permissionMode']}")
                elif ev.get("type") == "result":
                    state["result"] = ev
        except (OSError, ValueError):
            pass

    threads = [threading.Thread(target=f, daemon=True) for f in (_feed, _read_err, _read_out)]
    for t in threads:
        t.start()
    reader = threads[2]
    reader.join(req.timeout_s)
    timed_out = reader.is_alive()
    try:
        if timed_out:
            kill_group(proc)
            reader.join(5)
        else:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                kill_group(proc)
        threads[1].join(2)
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE.discard(proc)
        for pipe in (proc.stdout, proc.stderr, proc.stdin):
            try:
                pipe.close()
            except (OSError, ValueError):
                pass

    if state["guard"]:
        if log:
            log.write(f"conn={conn_id} init-guard REFUSED: {state['guard']}")
        return RunResult(False, error="guard")
    if timed_out:
        if log:
            log.write(f"conn={conn_id} runner timeout after {req.timeout_s:.0f}s")
        return RunResult(False, error="timeout")
    res = state["result"]
    failed = res is None or bool(res.get("is_error"))
    if not failed and not state["init"]:          # a good answer with no checked init event: never trusted
        if log:
            log.write(f"conn={conn_id} init-guard REFUSED: result before init")
        return RunResult(False, error="guard")
    if failed:
        gone = b"no conversation found" in state["err"].lower() or (isinstance(res, dict) and (
            res.get("startup_failure_reason") == "resume_target_not_found"
            or "no conversation found" in json.dumps(res.get("errors") or "").lower()))
        if req.resume and gone:
            if log:
                log.write(f"conn={conn_id} runner: the session could not be resumed")
            return RunResult(False, error="resume")
        if log:
            log.write(f"conn={conn_id} runner failed exit={proc.returncode} is_error={bool(res and res.get('is_error'))}")
        return RunResult(False, error="error")
    text = res.get("result")
    if not isinstance(text, str) or not text.strip():
        if log:
            log.write(f"conn={conn_id} runner returned no text")
        return RunResult(False, error="error")
    return RunResult(True, text=text, session_id=str(res.get("session_id") or req.session_id))


# ── reply shaping ──────────────────────────────────────────────────────────
_SEPARATOR_ROW = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def shape_reply(text: str) -> str:
    """Plain text for the glasses: no code-fence lines, no table separator rows, no leading #; capped."""
    out = []
    for line in str(text or "").splitlines():
        if line.strip().startswith("```") or _SEPARATOR_ROW.match(line):
            continue
        out.append(re.sub(r"^\s*#+\s*", "", line))
    shaped = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
    return shaped[:REPLY_CAP]


def user_text(body) -> str:
    """The last user message's text; a list of parts contributes its text parts."""
    msgs = body.get("messages") if isinstance(body, dict) else None
    if not isinstance(msgs, list):
        return ""
    for m in reversed(msgs):
        if isinstance(m, dict) and m.get("role") == "user":
            c = m.get("content")
            if isinstance(c, str):
                return c.strip()
            if isinstance(c, list):
                parts = [p.get("text", "") if isinstance(p, dict) and p.get("type") == "text" else
                         (p if isinstance(p, str) else "") for p in c]
                return "\n".join(x for x in parts if isinstance(x, str) and x).strip()
            return ""
    return ""


# ── what answers: a pluggable backend ──────────────────────────────────────
class Backend:
    """What turns one spoken sentence of a connection into the text for the glasses. The server keeps everything
    about the transport (auth, empty text, the reset phrases, one lock per connection, errors answered as a
    short Chinese line); a backend only produces the reply. `HeadlessBackend` below is the read-only headless
    Claude; another one (a bot's live tab) plugs in the same way. Tests use a fake."""

    def handle(self, conn: dict, text: str) -> str:
        raise NotImplementedError

    def reset(self, conn: dict) -> None:
        """The person said 「新對話」: forget this connection's conversation."""

    def on_reset(self, conn: dict) -> str:
        """What the glasses are told when the person says 「新對話」 (after `reset`)."""
        self.reset(conn)
        return MSG_NEW


class HeadlessBackend(Backend):
    """One read-only headless Claude per request (see the module docstring), a persistent session per connection."""

    def __init__(self, store, runner=None, log=None, settings=None):
        self.store = store
        self.log = log or Log()
        self.runner = runner or (lambda req, conn_id: run_claude(req, self.log, conn_id))
        self._settings = settings or (lambda: load_settings())

    def settings(self) -> dict:
        try:
            return self._settings()
        except Exception:
            return dict(DEFAULT_SETTINGS)

    def system_prompt(self, conn: dict, settings: dict) -> str:
        persona = even_store.persona_line(conn.get("target", ""))
        head = f"你是 {persona}。" if persona else "你是使用者的 ShellBot 助理。"
        return "\n".join([head, settings.get("style_prompt") or STYLE_DEFAULT, READONLY])

    def reset(self, conn: dict) -> None:
        self.store.update(conn["id"], session_id="")

    def handle(self, conn: dict, text: str) -> str:
        st = self.settings()
        cwd = even_store.private_dir(even_store.workspace_dir(self.store.dir, conn["id"]))
        row = self.store.find(conn["id"]) or conn
        sid = row.get("session_id") or ""
        prompt = self.system_prompt(conn, st)
        prefix = ""

        def go(session_id, resume):
            return self.runner(RunRequest(text, session_id, resume, str(cwd), prompt, st["model"],
                                          float(st["timeout_s"])), conn["id"])

        res = go(sid or str(uuid.uuid4()), bool(sid))
        if not res.ok and res.error == "resume" and sid:
            self.store.update(conn["id"], session_id="")
            prefix = MSG_LOST
            res = go(str(uuid.uuid4()), False)
        if res.ok:
            self.store.update(conn["id"], session_id=res.session_id, last_used=int(time.time()))
            return (prefix + shape_reply(res.text))[:REPLY_CAP] or MSG_FAIL
        return {"timeout": MSG_TIMEOUT, "guard": MSG_GUARD}.get(res.error, MSG_FAIL)


# ── one request's work ─────────────────────────────────────────────────────
class Agent:
    def __init__(self, store, runner=None, log=None, settings=None, backend=None):
        self.store = store
        self.log = log or Log()
        self._settings = settings or (lambda: load_settings())
        if backend is None:
            import even_live            # per connection: live tabs, or the read-only headless Claude
            backend = even_live.default_backend(store, runner=runner, log=self.log, settings=settings)
        self.backend = backend
        self._locks = {}
        self._locks_lock = threading.Lock()

    def settings(self) -> dict:
        try:
            return self._settings()
        except Exception:
            return dict(DEFAULT_SETTINGS)

    def authenticate(self, header: str):
        """The connection a `Bearer <token>` header belongs to, else None. Every stored hash is compared."""
        m = re.fullmatch(r"\s*[Bb]earer\s+(\S+)\s*", header or "")
        digest = even_store.hash_token(m.group(1)) if m else even_store.hash_token("")
        found = None
        for row in self.store.load():
            if hmac.compare_digest(str(row.get("token_sha256", "")), digest) and m:
                found = row
        return found

    def _lock_for(self, conn_id: str):
        with self._locks_lock:
            return self._locks.setdefault(conn_id, threading.Lock())

    def chat(self, conn: dict, text: str) -> str:
        if not text:
            return MSG_EMPTY
        if re.sub(r"[\s。！？!?.,，]+$", "", text.strip()) in RESET_PHRASES:
            try:
                return self.backend.on_reset(conn)
            except Exception as exc:
                self.log.write(f"conn={conn['id']} reset raised {type(exc).__name__}")
                return MSG_FAIL
        st = self.settings()
        lock = self._lock_for(conn["id"])
        if not lock.acquire(timeout=float(st.get("lock_wait_s", st["timeout_s"]))):
            self.log.write(f"conn={conn['id']} busy")
            return MSG_BUSY
        try:
            return self.backend.handle(conn, text) or MSG_FAIL
        except Exception as exc:
            self.log.write(f"conn={conn['id']} backend raised {type(exc).__name__}")
            return MSG_FAIL
        finally:
            lock.release()


# ── HTTP ───────────────────────────────────────────────────────────────────
def make_handler(agent: Agent):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 30
        server_version = "even-agent"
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
            if self.command != "HEAD":
                self.wfile.write(data)
            self.close_connection = True
            return status

        def _route(self):
            return urlsplit(self.path).path

        def _handle(self):
            t0 = time.time()
            conn_id, length, status = "-", 0, 500
            path = self._route()
            try:
                known = (self.command == "GET" and path == "/v1/models") or \
                        (self.command == "POST" and path == "/v1/chat/completions")
                if not known:
                    status = self._send(404, {"error": {"message": "not found", "type": "not_found"}})
                    return
                conn = agent.authenticate(self.headers.get("Authorization", ""))
                if conn is None:
                    status = self._send(401, {"error": {"message": "unauthorized", "type": "unauthorized"}})
                    return
                conn_id = conn["id"]
                if self.command == "GET":
                    status = self._send(200, {"object": "list", "data": [{"id": MODEL_ID}]})
                    return
                try:
                    declared = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    declared = -1
                if declared < 0 or "chunked" in self.headers.get("Transfer-Encoding", "").lower():
                    status = self._send(411, {"error": {"message": "length required", "type": "length_required"}})
                    return
                if declared > MAX_BODY:
                    status = self._send(413, {"error": {"message": "request too large", "type": "too_large"}})
                    return
                raw = self.rfile.read(declared) if declared else b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else {}
                except (ValueError, UnicodeDecodeError):
                    body = {}
                text = user_text(body)
                length = len(text)
                reply = agent.chat(conn, text)
                status = self._send(200, {
                    "id": "chatcmpl-" + secrets.token_hex(12), "object": "chat.completion",
                    "created": int(time.time()), "model": MODEL_ID,
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": reply},
                                 "finish_reason": "stop"}]})
            except (BrokenPipeError, ConnectionError, TimeoutError):
                status = 0
            except Exception as exc:
                agent.log.write(f"conn={conn_id} handler raised {type(exc).__name__}")
                try:
                    status = self._send(200 if path == "/v1/chat/completions" else 500, {
                        "id": "chatcmpl-" + secrets.token_hex(12), "object": "chat.completion",
                        "created": int(time.time()), "model": MODEL_ID,
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": MSG_FAIL},
                                     "finish_reason": "stop"}]} if path == "/v1/chat/completions"
                                       else {"error": {"message": "error"}})
                except OSError:
                    pass
            finally:
                ms = int((time.time() - t0) * 1000)
                agent.log.write(f"conn={conn_id} {self.command} {path} {status} {ms}ms len={length}")

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _handle

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(host: str, port: int, store, runner=None, log=None, settings=None, backend=None, agent=None) -> ThreadingHTTPServer:
    """A bound, not started, server. The `serve` command passes only the addresses it may listen on (one shared
    `agent`, so a connection's lock holds across listeners); tests pass loopback and a fake runner or a fake backend."""
    agent = agent or Agent(store, runner=runner, log=log, settings=settings, backend=backend)
    srv = _Server((host, port), make_handler(agent))
    srv.agent = agent
    return srv


# ── the process: pidfile, address, serve loop, stop ───────────────────────
def pid_file(sd: Path) -> Path:
    return sd / "even_agent.pid"


def addr_file(sd: Path) -> Path:
    return sd / "even_agent.addr"


def command_line(pid: int) -> str:
    """The command line of a running pid, "" when there is none (or it cannot be read)."""
    try:
        if os.name == "nt":
            r = subprocess.run(["wmic", "process", "where", f"processid={int(pid)}", "get", "commandline"],
                               capture_output=True, text=True, timeout=10)
        else:
            r = subprocess.run(["ps", "-p", str(int(pid)), "-o", "command="], capture_output=True, text=True, timeout=10)
        return (r.stdout or "").strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def running_instance(sd: Path):
    """(pid, command line) of the endpoint this state folder's pidfile names, only when that pid really
    is `even_agent.py serve` (and, for a non-default folder, its command line names the folder)."""
    try:
        pid = int(pid_file(sd).read_text().strip().splitlines()[0])
    except (OSError, ValueError, IndexError):
        return None
    cmd = command_line(pid)
    if "even_agent.py" not in cmd or " serve" not in cmd:
        return None
    default = os.path.realpath(even_store.state_dir()) == os.path.realpath(sd)
    if not default and str(sd) not in cmd and os.path.realpath(sd) not in cmd:
        return None
    return pid, cmd


def stop_running(sd: Path, say=print) -> bool:
    """Stop the endpoint of this state folder by its exact pid. False when none is running."""
    inst = running_instance(sd)
    if not inst:
        return False
    pid, cmd = inst
    say(f"stopping pid {pid}: {cmd}")
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return True
    for _ in range(50):
        if not command_line(pid):
            break
        time.sleep(0.1)
    else:
        if running_instance(sd):                 # still the same process after 5 s
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    return True


def listen_set(ts_ip, lan_ips, lan_on: bool) -> list:
    """The addresses `serve` may listen on: the Tailscale one, then (only with the LAN switch on) each private LAN
    address, once each. No Tailscale address (or an unspecified one) means nothing is listened on."""
    try:
        if not ts_ip or ipaddress.ip_address(ts_ip).is_unspecified:
            return []
    except ValueError:
        return []
    out = [ts_ip]
    for ip in (lan_ips if lan_on else []):
        if is_private_lan_ip(ip) and ip not in out:
            out.append(ip)
    return out


def serve(sd: Path, port_override=None, say=print, stop=None, resolve=None, lan_resolve=None, settings=None, bind=None) -> int:
    """Run until SIGTERM/SIGINT (or until `stop`, an Event, is set: tests). `resolve` and `lan_resolve` replace the
    address lookups, `settings` the settings read, `bind(host, port)` the server factory (tests)."""
    sd = even_store.private_dir(Path(sd))
    store = even_store.Store(sd)
    log = Log(sd / "even_agent.log")
    other = running_instance(sd)
    if other and other[0] != os.getpid():
        say(f"already running (pid {other[0]})")
        return 3
    pid_file(sd).write_text(f"{os.getpid()}\n", encoding="utf-8")
    stop = stop or threading.Event()
    resolve = resolve or resolve_tailscale_ip
    lan_resolve = lan_resolve or private_lan_ips
    read_settings = settings or load_settings
    agent = None

    def _bind(host, port):
        nonlocal agent
        if bind is not None:
            return bind(host, port)
        agent = agent or Agent(store, log=log)
        return make_server(host, port, store, log=log, agent=agent)

    def _bye(*_):
        stop.set()

    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                signal.signal(sig, _bye)
            except (ValueError, OSError):
                pass
    log.write(f"even_agent started pid={os.getpid()}")
    servers = {}                         # address -> its server
    bound_port, last_lan, last_port, last_look, waited_for, want = None, None, None, None, "", []

    def _close(host):
        srv = servers.pop(host)
        try:
            srv.shutdown(); srv.server_close()
        except Exception:
            pass

    def _write_addr():
        if servers:
            port = bound_port
            order = [h for h in want if h in servers]         # `want` is the Tailscale address first, then the LAN ones
            addr_file(sd).write_text("".join(f"{h}:{port}\n" for h in order), encoding="utf-8")
        else:
            addr_file(sd).unlink(missing_ok=True)

    try:
        while not stop.is_set():
            try:
                st = read_settings()
            except Exception:
                st = dict(DEFAULT_SETTINGS)
            port = int(port_override or st["port"])
            lan_on = bool(st.get("lan"))
            now = time.monotonic()
            retry = len(servers) < len(want)                  # something wanted is not bound yet
            if (lan_on != last_lan or port != last_port or last_look is None
                    or now - last_look >= (RETRY_S if retry or not servers else RECHECK_S)):
                last_look = now
                ts_ip = resolve()
                want = listen_set(ts_ip, lan_resolve() if lan_on and ts_ip else [], lan_on)
                changed = False
                if servers and port != bound_port:
                    log.write("port changed: rebinding")
                    for host in list(servers):
                        _close(host)
                    changed = True
                for host in list(servers):
                    if host not in want:
                        _close(host)
                        changed = True
                        log.write("an address went away or the LAN switch is off: no longer listening on it")
                if not want:
                    if waited_for != "ip":
                        log.write("no Tailscale address yet; retrying")
                        waited_for = "ip"
                for i, host in enumerate(want):
                    if host in servers:
                        continue
                    if i > 0 and want[0] not in servers:
                        break                                 # a LAN address is listened on only while the Tailscale one is
                    try:
                        srv = _bind(host, port)
                        thread = threading.Thread(target=srv.serve_forever, daemon=True)
                        thread.start()
                        servers[host] = srv
                        bound_port = port
                        changed = True
                        log.write(f"listening on {host}:{port}" if i == 0 else f"listening on a LAN address, port {port}")
                        waited_for = ""
                    except OSError as exc:
                        key = f"bind{host}{port}"
                        if waited_for != key:
                            log.write(f"cannot bind {'the Tailscale address' if i == 0 else 'a LAN address'}:{port} "
                                      f"({exc.__class__.__name__}); retrying")
                            waited_for = key
                        if i == 0 and servers:
                            for h in list(servers):           # no Tailscale listener: the LAN ones close too
                                _close(h)
                            changed = True
                bound_port = port if servers else None
                last_lan, last_port = lan_on, port
                if changed or not servers:
                    _write_addr()
            retry = len(servers) < len(want)
            stop.wait(min(TICK_S, RETRY_S if retry or not servers else RECHECK_S))
    finally:
        for host in list(servers):
            _close(host)
        kill_all_active()
        for f in (addr_file(sd),):
            f.unlink(missing_ok=True)
        try:
            if int(pid_file(sd).read_text().split()[0]) == os.getpid():
                pid_file(sd).unlink()
        except (OSError, ValueError, IndexError):
            pass
        log.write("even_agent stopped")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="even_agent.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the endpoint in the foreground")
    s.add_argument("--port", type=int, default=None)
    s.add_argument("--state-dir", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "serve":
        return serve(even_store.state_dir(a.state_dir), a.port)
    return 2


if __name__ == "__main__":
    sys.exit(main())
