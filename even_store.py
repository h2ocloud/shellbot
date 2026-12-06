"""even_store — what the Even Realities endpoint (even_agent.py) keeps on disk, and the tokens behind it.

Leaf module, stdlib plus `sf_config`; no `import main`. `sfctl even` (even_cli.py) and the endpoint
process both use it, so a connection added in a terminal is seen by the running endpoint on its next
request, with no restart.

State folder (`state_dir()`: `--state-dir`, else `SHELLFRAME_EVEN_STATE_DIR`, else `even_agent/` in the
app's config folder):

    connections.json            [{id, name, target, token_sha256, session_id, created, last_used}], mode 0600
    conns/<id>/workspace/       the working directory of that connection's headless Claude
    tokens/<id>                 the token, only on the file backend (0600)
    even_agent.log / .pid / .addr

A token is `secrets.token_urlsafe(32)`. The state file keeps only its sha256. The plaintext is kept for
later retrieval in the macOS Keychain (service `ShellFrame Even Agent`, account = connection id, written
through `security -i` with the command on stdin, so it is never in `ps`), or in `tokens/<id>` elsewhere
(`SHELLFRAME_EVEN_TOKEN_BACKEND=file` forces that).
"""
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import sf_config

try:                                    # a cross-process lock on the state file (not on Windows)
    import fcntl
except ImportError:                     # pragma: no cover
    fcntl = None

STATE_ENV = "SHELLFRAME_EVEN_STATE_DIR"
BACKEND_ENV = "SHELLFRAME_EVEN_TOKEN_BACKEND"
KEYCHAIN_SERVICE = "ShellFrame Even Agent"
DEFAULT_PORT = 18790
NAME_MAX = 40
# Names the Even app refuses for an agent (compared case-insensitively).
RESERVED_NAMES = ("even agent", "even ai", "muse", "grok bot", "hark pro", "dot")

_THREAD_LOCK = threading.RLock()


# ── where things live ──────────────────────────────────────────────────────
def state_dir(override=None) -> Path:
    if override:
        return Path(override).expanduser()
    env = os.environ.get(STATE_ENV, "").strip()
    if env:
        return Path(env).expanduser()
    return sf_config.config_dir() / "even_agent"


def private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def conns_dir(sd: Path) -> Path:
    return sd / "conns"


def workspace_dir(sd: Path, conn_id: str) -> Path:
    return conns_dir(sd) / safe_id(conn_id) / "workspace"


def safe_id(conn_id) -> str:
    s = str(conn_id or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", s):
        raise ValueError("bad connection id")
    return s


# ── the connections file ───────────────────────────────────────────────────
class Store:
    """connections.json under one lock (thread + file): the endpoint rewrites a session id while
    `sfctl even` adds or removes a connection, and neither may lose the other's change."""

    def __init__(self, sd=None):
        self.dir = state_dir(sd)
        self.file = self.dir / "connections.json"
        self.lockfile = self.dir / "connections.lock"

    def _locked(self):
        store = self

        class _Lock:
            def __enter__(self_inner):
                _THREAD_LOCK.acquire()
                self_inner.fh = None
                try:
                    private_dir(store.dir)
                    if fcntl is not None:
                        self_inner.fh = open(store.lockfile, "a")
                        fcntl.flock(self_inner.fh, fcntl.LOCK_EX)
                except Exception:
                    pass
                return self_inner

            def __exit__(self_inner, *exc):
                try:
                    if self_inner.fh is not None:
                        fcntl.flock(self_inner.fh, fcntl.LOCK_UN)
                        self_inner.fh.close()
                finally:
                    _THREAD_LOCK.release()
                return False

        return _Lock()

    def load(self) -> list:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        rows = data.get("connections") if isinstance(data, dict) else data
        return [r for r in (rows or []) if isinstance(r, dict) and r.get("id") and r.get("token_sha256")]

    def _write(self, rows: list) -> None:
        private_dir(self.dir)
        fd, tmp = tempfile.mkstemp(prefix=".connections-", dir=str(self.dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"connections": rows}, fh, ensure_ascii=False, indent=2)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.file)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def mutate(self, fn):
        """Read, let `fn(rows)` change the list in place, write it back; returns fn's result."""
        with self._locked():
            rows = self.load()
            out = fn(rows)
            self._write(rows)
            return out

    def update(self, conn_id: str, **fields) -> bool:
        def _do(rows):
            for r in rows:
                if r.get("id") == conn_id:
                    r.update(fields)
                    return True
            return False
        return self.mutate(_do)

    def find(self, key: str):
        """A connection by id, else by name (case-insensitive); None when there is none or the name is ambiguous."""
        rows = self.load()
        key = str(key or "").strip()
        for r in rows:
            if r.get("id") == key:
                return r
        hits = [r for r in rows if str(r.get("name", "")).casefold() == key.casefold()]
        return hits[0] if len(hits) == 1 else None


# ── tokens ─────────────────────────────────────────────────────────────────
def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def backend() -> str:
    if sys.platform == "darwin" and os.environ.get(BACKEND_ENV, "").strip().lower() != "file":
        return "keychain"
    return "file"


def _token_file(sd: Path, conn_id: str) -> Path:
    return sd / "tokens" / safe_id(conn_id)


def _lock_down_windows(path: Path) -> None:                       # best effort
    if os.name != "nt":
        return
    try:
        user = os.environ.get("USERNAME", "")
        if user:
            subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
                           capture_output=True, timeout=10)
    except Exception:
        pass


def save_token(sd: Path, conn_id: str, token: str) -> None:
    conn_id = safe_id(conn_id)
    if backend() == "keychain":
        # `security -i` reads its commands from stdin: the token never appears in an argument list.
        cmd = (f'add-generic-password -U -s "{KEYCHAIN_SERVICE}" -a "{conn_id}" -w "{token}"\n')
        r = subprocess.run(["security", "-i"], input=cmd, capture_output=True, text=True, timeout=20)
        if r.returncode != 0:
            raise RuntimeError("the Keychain refused to store the token")
        return
    path = _token_file(sd, conn_id)
    private_dir(path.parent)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token)
    os.chmod(path, 0o600)
    _lock_down_windows(path)


def read_token(sd: Path, conn_id: str):
    conn_id = safe_id(conn_id)
    if backend() == "keychain":
        r = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", conn_id, "-w"],
                           capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None
    try:
        return _token_file(sd, conn_id).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def delete_token(sd: Path, conn_id: str) -> None:
    conn_id = safe_id(conn_id)
    if backend() == "keychain":
        subprocess.run(["security", "delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", conn_id],
                       capture_output=True, timeout=20)
        return
    try:
        _token_file(sd, conn_id).unlink()
    except OSError:
        pass


# ── the clipboard (the token goes there, never to the page) ────────────────
def clipboard_argv():
    """The command that puts stdin on the clipboard here (pbcopy, clip, wl-copy or xclip), or None. Windows is untested."""
    if sys.platform == "darwin":
        return ["pbcopy"]
    if os.name == "nt":
        return ["clip"]
    return next((a for a in (["wl-copy"], ["xclip", "-selection", "clipboard"]) if shutil.which(a[0])), None)


def clipboard_available() -> bool:
    return clipboard_argv() is not None


def copy_to_clipboard(text: str) -> bool:
    argv = clipboard_argv()
    if not argv:
        return False
    try:
        return subprocess.run(argv, input=text, text=True, timeout=10).returncode == 0
    except Exception:
        return False


def regenerate_token(key: str, sd=None):
    """A new token for an existing connection: (row, token). The new token is saved first, then the hash is swapped,
    so a failed save leaves the old token working; after the swap the old one is rejected on the next request."""
    store = Store(sd)
    row = store.find(key)
    if row is None:
        raise ValueError("no such connection")
    token = new_token()
    save_token(store.dir, row["id"], token)
    if not store.update(row["id"], token_sha256=hash_token(token)):
        raise ValueError("no such connection")
    return store.find(row["id"]), token


# ── bots (this machine's own definitions) ──────────────────────────────────
def read_config() -> dict:
    """The app's config.json, read only. {} when it is missing or unreadable."""
    try:
        data = json.loads(sf_config.config_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def local_bots(cfg=None) -> dict:
    """{role: entry} of this computer's bots: roster entries with a `bot` block that does not live outside."""
    roster = (cfg if cfg is not None else read_config()).get("agent_roster") or {}
    out = {}
    for role, entry in roster.items():
        bot = (entry or {}).get("bot")
        if isinstance(bot, dict) and not bot.get("external"):
            out[str(role)] = entry
    return out


def resolve_bot(key: str, cfg=None):
    """The role of the local bot a name points at (its role, else its label, case-insensitive), or None."""
    bots = local_bots(cfg)
    key = str(key or "").strip()
    if key in bots:
        return key
    hits = [r for r, e in bots.items()
            if key.casefold() in (r.casefold(), str(e.get("label") or "").casefold())]
    return hits[0] if len(hits) == 1 else None


def persona_line(role: str, cfg=None) -> str:
    """"<name>：<job>" for the system prompt; the generic assistant when the bot is gone."""
    entry = local_bots(cfg).get(role)
    if entry is None:
        return ""
    label = str(entry.get("label") or role).strip()
    job = " ".join(str(entry.get("responsibility") or "").split())[:200]
    return f"{label}：{job}" if job else label


# ── making and dropping a connection ───────────────────────────────────────
def check_name(name: str, rows: list):
    """None when the name is usable, else why not."""
    n = " ".join(str(name or "").split())
    if not n:
        return "name must not be empty"
    if len(n) > NAME_MAX:
        return f"name is longer than {NAME_MAX} characters"
    if n.casefold() in RESERVED_NAMES:
        return "the Even app does not accept that name for an agent"
    if any(str(r.get("name", "")).casefold() == n.casefold() for r in rows):
        return "a connection with that name already exists"
    return None


def parse_allow(allow, cfg=None) -> list:
    """The connection's allow list from "A,B" or a list: bot names resolved to local bots (their role), `tab:<sid>`
    kept as it is. ValueError names the first entry that is neither."""
    items = allow.split(",") if isinstance(allow, str) else list(allow or [])
    out = []
    for raw in items:
        item = " ".join(str(raw or "").split())
        if not item:
            continue
        if item.startswith("tab:"):
            if not re.fullmatch(r"tab:[A-Za-z0-9_-]{1,20}", item):
                raise ValueError(f"not a tab entry: {item}")
            entry = item
        else:
            entry = resolve_bot(item, cfg)
            if entry is None:
                raise ValueError(f"not one of this computer's bots: {item}")
        if entry not in out:
            out.append(entry)
    if not out:
        raise ValueError("the allow list is empty")
    return out


def create_connection(name: str, target=None, sd=None, cfg=None, mode=None, allow=None):
    """A new connection: (row, token). `live` (default when `allow` is given) types into the allowed bots' tabs;
    `readonly` (the default with only a `target`) is the headless read-only Claude for one bot. The row holds only
    the token's sha256; the token is saved by `save_token` and returned once, for the caller to hold in memory."""
    store = Store(sd)
    mode = mode or ("live" if allow else "readonly")
    if mode not in ("live", "readonly"):
        raise ValueError("mode must be live or readonly")
    role, allowed = "", []
    if mode == "readonly":
        role = resolve_bot(target, cfg)
        if role is None:
            raise ValueError("the target must be one of this computer's bots")
    else:
        allowed = parse_allow(allow, cfg)
    token = new_token()
    clean = " ".join(str(name or "").split())

    def _add(rows):
        why = check_name(clean, rows)
        if why:
            raise ValueError(why)
        used = {r.get("id") for r in rows}
        conn_id = secrets.token_hex(4)
        while conn_id in used:
            conn_id = secrets.token_hex(4)
        row = {"id": conn_id, "name": clean, "target": role, "token_sha256": hash_token(token),
               "session_id": "", "created": int(time.time()), "last_used": 0, "mode": mode}
        if mode == "live":
            row.update(allow=allowed, current={"target": allowed[0], "pin": ""}, pending=[])
        rows.append(row)
        return row

    row = store.mutate(_add)
    try:
        save_token(store.dir, row["id"], token)
    except Exception:
        store.mutate(lambda rows: rows.remove(next(r for r in rows if r["id"] == row["id"])))
        raise
    private_dir(workspace_dir(store.dir, row["id"]))
    return row, token


def set_allow(key: str, allow, sd=None, cfg=None):
    """Replace a live connection's allow list; the current bot moves to the first one if it is no longer allowed."""
    store = Store(sd)
    row = store.find(key)
    if row is None:
        raise ValueError("no such connection")
    if (row.get("mode") or ("readonly" if row.get("target") else "live")) != "live":
        raise ValueError("only a live connection has an allow list")
    entries = parse_allow(allow, cfg)
    cur = dict(row.get("current") or {})
    if cur.get("target") not in entries:
        cur = {"target": entries[0], "pin": ""}
    store.update(row["id"], allow=entries, current=cur)
    return entries


def remove_connection(key: str, sd=None) -> bool:
    store = Store(sd)
    row = store.find(key)
    if row is None:
        return False
    store.mutate(lambda rows: rows.__setitem__(slice(None), [r for r in rows if r.get("id") != row["id"]]))
    delete_token(store.dir, row["id"])
    base = os.path.realpath(conns_dir(store.dir))
    target = os.path.realpath(conns_dir(store.dir) / safe_id(row["id"]))
    if target.startswith(base + os.sep):          # never delete anything but a folder inside conns/
        shutil.rmtree(target, ignore_errors=True)
    return True


def reset_session(key: str, sd=None) -> bool:
    store = Store(sd)
    row = store.find(key)
    return bool(row) and store.update(row["id"], session_id="")
