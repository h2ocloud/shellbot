"""
pi_sync — keep the model lists in pi's models.json in step with the providers' own gateways.

pi (docs/models.md of its package) takes its custom models from `<agent dir>/models.json`:
`providers.<name>.models[]`. For a gateway that serves many models, that list is hand-written and
goes stale. `sfctl pi-sync` rebuilds only that list, from the gateway's OpenAI-compatible
`GET {baseUrl}/models`, and leaves everything else in the file as it was.

It is a primitive other setup scripts can call, not a second owner of the file:
  * it touches `providers.<p>.models` and nothing else (baseUrl, apiKey, headers, compat… stay);
  * the file is rewritten atomically (a unique tmp file in the same folder, 0600, `os.replace`) after a
    `.bak` copy, and not at all when nothing changed or anything failed;
  * the file is read again just before the write, and the write is abandoned when it changed meanwhile;
  * exit codes and `--json` are stable (see `main`).

A key is resolved the way pi resolves `apiKey` and header values: `$NAME` / `${NAME}` is an environment
variable (`$$` and `$!` are a literal `$` and `!`), anything else is literal. A value that begins with `!`
is a shell command in pi; it is **never run here**: that provider fails with `key_command`. A key lives
in local variables only: it is never printed, logged or put in an error; neither is a URL or a header.

The optional overlay `<agent dir>/models.overlay.json` is the local say on how models are shown:

    {"models": {"<id or provider/id>": {"name": "…", "reasoning": true, "input": ["text", "image"], "hidden": true}}}

A `provider/id` entry beats a bare-id entry, field by field. `name`, `reasoning` and `input` win over what
the gateway (and the local entry) say; `hidden` keeps an id out of pi-sync's additions and out of ShellBot's
model picker, and `--prune` removes it from models.json. Anything else in an entry (a note) is ignored.
Ids are looked up as whole strings, never split at a `/`: an id may contain one.

`refresh_async` is the opt-in background refresh the model picker may start (`settings.pi_sync_auto`).
"""

import argparse
import http.client
import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

TIMEOUT = 3.0                                   # seconds, for one gateway
READ_MAX = 4 * 1024 * 1024                      # bytes of a gateway answer we are willing to read
OVERLAY_NAME = "models.overlay.json"
ID_MAX = 80                                     # the longest id the picker lists (agent_model.MODEL_MAX)
ID_SHAPE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+=,\[\]\-]*")
_OPENAI_APIS = (None, "", "openai-completions", "openai-responses")
_INPUTS = ("text", "image")

# exit codes
EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2


class SyncError(Exception):
    """One provider failed; `code` is auth / timeout / http_<n> / bad_json / key_command / … and nothing else."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class ConfigError(Exception):
    """The run cannot start (exit 2, nothing written): no_models_json, bad_models_json, bad_overlay, unknown_provider."""

    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code, self.detail = code, detail


def pi_dir() -> str:
    return os.environ.get("PI_CODING_AGENT_DIR") or os.path.expanduser("~/.pi/agent")


def models_path() -> str:
    return os.path.join(pi_dir(), "models.json")


def overlay_path() -> str:
    return os.path.join(pi_dir(), OVERLAY_NAME)


# ── the overlay ───────────────────────────────────────────────────────────
def parse_overlay(data) -> dict:
    """{key: {"name"?, "reasoning"?, "input"?, "hidden"?}} from a parsed overlay; ConfigError("bad_overlay") when
    its shape is wrong. Only the four fields are read; other fields (notes) are ignored."""
    if not isinstance(data, dict) or not isinstance(data.get("models", {}), dict):
        raise ConfigError("bad_overlay", "top level must be an object with a `models` object")
    out = {}
    for key, ent in (data.get("models") or {}).items():
        if not isinstance(ent, dict):
            raise ConfigError("bad_overlay", f"entry #{len(out) + 1} is not an object")
        row = {}
        if "name" in ent:
            if not isinstance(ent["name"], str) or not ent["name"].strip() or len(ent["name"]) > 120:
                raise ConfigError("bad_overlay", f"entry #{len(out) + 1}: name must be a short string")
            row["name"] = ent["name"].strip()
        for flag in ("reasoning", "hidden"):
            if flag in ent:
                if not isinstance(ent[flag], bool):
                    raise ConfigError("bad_overlay", f"entry #{len(out) + 1}: {flag} must be true or false")
                row[flag] = ent[flag]
        if "input" in ent:
            if not isinstance(ent["input"], list) or not ent["input"] or any(x not in _INPUTS for x in ent["input"]):
                raise ConfigError("bad_overlay", f'entry #{len(out) + 1}: input must be a list of "text" / "image"')
            row["input"] = list(ent["input"])
        out[str(key)] = row
    return out


def load_overlay(path=None) -> dict:
    """The overlay as parse_overlay gives it; {} when the file does not exist. Raises ConfigError("bad_overlay")
    for a file that is not valid JSON or has the wrong shape (the message never holds file content)."""
    path = path or overlay_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise ConfigError("bad_overlay", "not readable JSON") from None
    return parse_overlay(data)


def overlay_for(overlay: dict, provider: str, model_id: str) -> dict:
    """The overlay's say on (provider, id): the bare-id entry, then the `provider/id` entry on top of it,
    field by field. Whole-string lookups only."""
    row = dict(overlay.get(model_id) or {})
    row.update(overlay.get(f"{provider}/{model_id}") or {})
    return row


# ── resolving a key the way pi does ───────────────────────────────────────
_INTERP = re.compile(r"\$\$|\$!|\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def resolve_value(raw) -> str:
    """pi's rule for `apiKey` and header values: a leading `!` is a command (refused: SyncError("key_command")),
    `$NAME` / `${NAME}` an environment variable (unset: SyncError("key_missing")), `$$` and `$!` a literal `$`
    and `!`, anything else literal."""
    if not isinstance(raw, str):
        raise SyncError("key_missing")
    if raw.startswith("!"):
        raise SyncError("key_command")

    def sub(m):
        if m.group(0) == "$$":
            return "$"
        if m.group(0) == "$!":
            return "!"
        val = os.environ.get(m.group(1) or m.group(2))
        if val is None or val == "":
            raise SyncError("key_missing")
        return val
    return _INTERP.sub(sub, raw)


def _models_url(base_url) -> str:
    if not isinstance(base_url, str) or not base_url.strip():
        raise SyncError("no_base_url")
    base = base_url.strip().rstrip("/")
    if urlsplit(base).scheme not in ("http", "https") or not urlsplit(base).netloc:
        raise SyncError("bad_url")
    return base if base.endswith("/models") else base + "/models"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A gateway that answers with a redirect is an error: the Authorization header must not follow it elsewhere."""

    def redirect_request(self, *a, **kw):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def fetch_models(spec: dict, timeout: float = TIMEOUT) -> list:
    """The gateway's models for one provider entry of models.json: [{"id", "name"?, "reasoning"?, "input"?}].
    Raises SyncError. The key and the headers are resolved here and live only in this frame."""
    if spec.get("api") not in _OPENAI_APIS:
        raise SyncError("unsupported_api")
    url = _models_url(spec.get("baseUrl"))
    headers = {"Accept": "application/json", "User-Agent": "shellbot-pi-sync"}
    if "apiKey" in spec:
        headers["Authorization"] = "Bearer " + resolve_value(spec["apiKey"])
    for name, val in (spec.get("headers") or {}).items() if isinstance(spec.get("headers"), dict) else ():
        if isinstance(name, str) and name and isinstance(val, str):
            headers[name] = resolve_value(val)
    deadline = time.monotonic() + timeout
    try:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with _OPENER.open(req, timeout=timeout) as resp:
            chunks, size = [], 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                size += len(chunk)
                if size > READ_MAX:
                    raise SyncError("bad_json")
                if time.monotonic() > deadline:
                    raise SyncError("timeout")
                chunks.append(chunk)
        data = json.loads(b"".join(chunks).decode("utf-8"))
    except SyncError:
        raise
    except urllib.error.HTTPError as e:
        raise SyncError("auth" if e.code in (401, 403) else f"http_{e.code}") from None
    except TimeoutError:
        raise SyncError("timeout") from None
    except urllib.error.URLError as e:
        raise SyncError("timeout" if isinstance(getattr(e, "reason", None), TimeoutError) else "unreachable") from None
    except ValueError:                                 # not JSON, or not UTF-8
        raise SyncError("bad_json") from None
    except (OSError, http.client.HTTPException):       # refused, reset, TLS, a half answer
        raise SyncError("unreachable") from None
    rows = data.get("data") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise SyncError("bad_json")
    out, seen = [], set()
    for r in rows:
        mid = r.get("id") if isinstance(r, dict) else None
        if not isinstance(mid, str) or len(mid) > ID_MAX or not ID_SHAPE.fullmatch(mid) or mid in seen:
            continue
        seen.add(mid)
        row = {"id": mid}
        if isinstance(r.get("name"), str) and r["name"].strip():
            row["name"] = r["name"].strip()[:120]
        if isinstance(r.get("reasoning"), bool):
            row["reasoning"] = r["reasoning"]
        if isinstance(r.get("input"), list) and r["input"] and all(x in _INPUTS for x in r["input"]):
            row["input"] = list(r["input"])
        out.append(row)
    if not out:
        raise SyncError("empty")
    return out


# ── the merge ─────────────────────────────────────────────────────────────
def merge_models(provider: str, local: list, gateway: list, overlay: dict, prune: bool):
    """(new models[], added, removed, kept) for one provider.
    Local entries keep their order and every field they have; an id the gateway lists gets its missing
    name / reasoning / input from the gateway; the overlay wins over both. New ids follow in the gateway's
    order. An id the overlay hides is never added; one that is only local stays unless *prune*, which also
    drops hidden ids and ids the gateway no longer lists."""
    gw = {g["id"]: g for g in gateway}
    out, kept, removed = [], 0, 0
    seen = set()
    for m in local:
        mid = m.get("id") if isinstance(m, dict) else None
        if not isinstance(mid, str) or mid in seen:
            out.append(m)                              # not ours to judge (no id): carried as is
            continue
        seen.add(mid)
        ov = overlay_for(overlay, provider, mid)
        if prune and (ov.get("hidden") is True or mid not in gw):
            removed += 1
            continue
        ent = dict(m)
        for k in ("name", "reasoning", "input"):
            if k not in ent and k in (gw.get(mid) or {}):
                ent[k] = gw[mid][k]
        ent.update({k: ov[k] for k in ("name", "reasoning", "input") if k in ov})
        out.append(ent)
        kept += 1
    added = 0
    for g in gateway:
        mid = g["id"]
        if mid in seen:
            continue
        ov = overlay_for(overlay, provider, mid)
        if ov.get("hidden") is True:
            continue
        ent = dict(g)
        ent.update({k: ov[k] for k in ("name", "reasoning", "input") if k in ov})
        out.append(ent)
        added += 1
    return out, added, removed, kept


def _eligible(spec) -> str:
    """"" when a provider entry may be synced without being named; else why not."""
    if not isinstance(spec, dict):
        return "not_a_provider"
    if not spec.get("baseUrl"):
        return "no_base_url"
    if not isinstance(spec.get("models"), list):
        return "no_models_list"                         # a built-in provider routed through a proxy: its models are pi's own
    if spec.get("api") not in _OPENAI_APIS:
        return "unsupported_api"
    return ""


# ── files ─────────────────────────────────────────────────────────────────
def _read_doc(path):
    """(parsed dict, raw text, (mtime_ns, size)); ConfigError when the file is missing or is not a providers object."""
    try:
        st = os.stat(path)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        doc = json.loads(text)
    except FileNotFoundError:
        raise ConfigError("no_models_json") from None
    except (OSError, ValueError):
        raise ConfigError("bad_models_json") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("providers"), dict):
        raise ConfigError("bad_models_json")
    return doc, text, (st.st_mtime_ns, st.st_size)


def _indent_of(text: str):
    m = re.search(r"\n([ \t]+)\"", text)
    return m.group(1) if m else 2


def _atomic_write(path: str, text: str, expect_sig):
    """.bak copy, then a unique 0600 tmp in the same folder, then os.replace. SyncError("conflict") when the
    file changed since *expect_sig* was taken; an OSError leaves the old file in place."""
    target = os.path.realpath(path)
    folder = os.path.dirname(target)
    st = os.stat(target)
    if (st.st_mtime_ns, st.st_size) != expect_sig:
        raise SyncError("conflict")
    with open(target, "rb") as f:
        old = f.read()
    for dest, data in ((target + ".bak", old), (target, text.encode("utf-8"))):
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".models.json.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                try:
                    os.fchmod(f.fileno(), 0o600)
                except (AttributeError, OSError):
                    pass
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            if dest == target:
                st = os.stat(target)
                if (st.st_mtime_ns, st.st_size) != expect_sig:
                    raise SyncError("conflict")
            os.replace(tmp, dest)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


_RUN_LOCK = threading.Lock()


def run(providers=None, prune=False, dry_run=False, timeout=TIMEOUT, log=None) -> dict:
    """Sync. {"ok", "dry_run", "prune", "providers": [{"provider", "status", "added", "removed", "kept", "error"}]}.
    status: updated | unchanged | would_update | failed | skipped. Raises ConfigError (nothing written).
    `log(msg)`, when given, gets short secret-free lines."""
    path = models_path()
    doc, _, _ = _read_doc(path)
    overlay = load_overlay()
    all_provs = doc["providers"]
    names = list(providers) if providers else [p for p, s in all_provs.items() if not _eligible(s)]
    seen = set()
    names = [n for n in names if not (n in seen or seen.add(n))]
    for n in names:
        if n not in all_provs or not isinstance(all_provs[n], dict):
            raise ConfigError("unknown_provider", n)
    rows, fetched = [], {}
    for n in ([] if providers else [p for p in all_provs if p not in names]):
        rows.append({"provider": n, "status": "skipped", "added": 0, "removed": 0, "kept": 0, "error": _eligible(all_provs[n])})
    for n in names:                                    # the network part: no lock, no file touched
        try:
            fetched[n] = fetch_models(all_provs[n], timeout)
        except SyncError as e:
            rows.append({"provider": n, "status": "failed", "added": 0, "removed": 0, "kept": 0, "error": e.code})
            if log:
                log(f"{n}: {e.code}")
    with _RUN_LOCK:
        doc, text, sig = _read_doc(path)               # fresh: another writer may have changed it meanwhile
        changed = False
        for n in names:
            if n not in fetched:
                continue
            spec = doc["providers"].get(n)
            if not isinstance(spec, dict):
                rows.append({"provider": n, "status": "failed", "added": 0, "removed": 0, "kept": 0, "error": "conflict"})
                continue
            local = spec.get("models") if isinstance(spec.get("models"), list) else []
            new, added, removed, kept = merge_models(n, local, fetched[n], overlay, prune)
            same = new == local and "models" in spec
            if not same:
                changed = True
                if not dry_run:
                    spec["models"] = new
            rows.append({"provider": n, "status": "unchanged" if same else ("would_update" if dry_run else "updated"),
                         "added": added, "removed": removed, "kept": kept, "error": ""})
        if changed and not dry_run:
            out = json.dumps(doc, indent=_indent_of(text), ensure_ascii=False) + ("\n" if text.endswith("\n") else "")
            try:
                _atomic_write(path, out, sig)
            except (SyncError, OSError) as e:
                code = e.code if isinstance(e, SyncError) else "write_failed"
                for r in rows:
                    if r["status"] == "updated":
                        r.update(status="failed", error=code)
                if log:
                    log(f"models.json not written: {code}")
    order = {p: i for i, p in enumerate(all_provs)}
    rows.sort(key=lambda r: order.get(r["provider"], 0))
    return {"ok": not any(r["status"] == "failed" for r in rows), "dry_run": bool(dry_run), "prune": bool(prune),
            "providers": rows}


# ── sfctl pi-sync ─────────────────────────────────────────────────────────
HELP_EPILOG = """\
Rebuilds `providers.<p>.models` of pi's models.json from each provider's OpenAI-compatible
GET {baseUrl}/models, using the baseUrl, apiKey and headers already in that file. Nothing else in the
file changes. Written atomically (0600, .bak first); not written when nothing changed.

apiKey / header values follow pi: "$NAME" or "${NAME}" is an environment variable, anything else is
literal. A value that starts with "!" is a shell command in pi; it is NOT run here (that provider fails
with key_command). Keys are never printed.

Overlay (optional): <agent dir>/models.overlay.json  (agent dir: $PI_CODING_AGENT_DIR, else ~/.pi/agent)
  {"models": {"<id or provider/id>": {"name": "...", "reasoning": true, "input": ["text", "image"], "hidden": true}}}
  name / reasoning / input override the gateway's; "hidden" ids are not added, are left out of the model
  picker, and are removed by --prune. A provider/id entry beats a bare-id entry.

Without --provider every provider that has a baseUrl, a models list and an OpenAI-compatible api is synced.
Exit codes: 0 all ok; 1 at least one provider failed (the others are still written); 2 usage or
configuration error (nothing written). Errors name the provider and a code: auth, timeout, http_<n>,
bad_json, empty, unreachable, key_command, key_missing, no_base_url, bad_url, unsupported_api, conflict.
"""


def _words(row) -> str:
    if row["status"] == "failed" or row["status"] == "skipped":
        return f"{row['provider']}: {row['status']} {row['error']}"
    return f"{row['provider']}: {row['status']} +{row['added']} -{row['removed']} ~{row['kept']}"


def main(argv, out=None, err=None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    ap = argparse.ArgumentParser(prog="sfctl pi-sync", description="Sync pi's model lists from the provider gateways",
                                 epilog=HELP_EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", action="append", default=[], metavar="NAME", help="only this provider (repeatable)")
    ap.add_argument("--prune", action="store_true", help="also drop ids the gateway no longer lists, and hidden ones")
    ap.add_argument("--dry-run", action="store_true", help="print +added -removed ~kept per provider; write nothing")
    ap.add_argument("--json", action="store_true", help="machine-readable result on stdout")
    a = ap.parse_args(argv)                            # a usage error exits 2 by itself
    try:
        res = run(a.provider or None, prune=a.prune, dry_run=a.dry_run)
    except ConfigError as e:
        if a.json:
            print(json.dumps({"ok": False, "error": e.code, "detail": e.detail, "providers": []}), file=out)
        else:
            print(f"ERR {e.code}" + (f": {e.detail}" if e.detail else ""), file=err)
        return EXIT_USAGE
    if a.json:
        print(json.dumps(res, ensure_ascii=False), file=out)
    else:
        for row in res["providers"]:
            print(_words(row), file=err if row["status"] == "failed" else out)
        if not res["providers"]:
            print("nothing to sync", file=out)
    return EXIT_OK if res["ok"] else EXIT_FAILED


# ── the picker's opt-in background refresh ────────────────────────────────
_BG = {"thread": None, "last": 0.0, "ok": 0.0}
_BG_LOCK = threading.Lock()
RETRY_GAP = 600.0                                      # seconds between two tries, a failed one included


def refresh_async(max_age_hours: float = 6.0, runner=None, log=None, now=time.time) -> bool:
    """Start one background sync when models.json is older than *max_age_hours* (and no sync of ours succeeded
    within that time: a sync that finds nothing to change leaves the file's mtime alone) and none is running or
    was tried in the last RETRY_GAP seconds. Returns whether it started. Never blocks (a daemon thread, 3 s per
    gateway), never raises, and a failure leaves the file as it was: the picker keeps the last good list.
    Only for a caller that checked `settings.pi_sync_auto`."""
    try:
        age = now() - max(os.stat(models_path()).st_mtime, _BG["ok"])
    except OSError:
        return False
    if age < max_age_hours * 3600:
        return False
    with _BG_LOCK:
        t = _BG["thread"]
        if (t is not None and t.is_alive()) or now() - _BG["last"] < RETRY_GAP:
            return False
        _BG["last"] = now()

        def work():
            try:
                res = (runner or (lambda: run(log=log)))()
                if not isinstance(res, dict) or res.get("ok"):
                    _BG["ok"] = now()
            except Exception as e:                    # best effort: a log line with the kind of failure, no detail
                if log:
                    log(f"background sync failed: {type(e).__name__}")
        _BG["thread"] = threading.Thread(target=work, daemon=True, name="pi-sync-refresh")
        _BG["thread"].start()
    return True
