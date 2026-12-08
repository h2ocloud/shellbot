#!/usr/bin/env python3
"""`sfctl pi-sync` (pi_sync.py) and the pi model picker keyed by (provider, id) (agent_model.py, tab_model.py).

pi_sync rebuilds `providers.<p>.models` of pi's models.json from a provider's OpenAI-compatible
`GET {baseUrl}/models` and touches nothing else; the overlay (models.overlay.json) renames and hides; the file
is written atomically (0600, .bak) or not at all; a key is never printed. The picker lists one row per
(provider, id) with key `provider/id`, so the same id on two providers is two rows, and a pin never lands on the
wrong provider. Demo data only: neutral names, fake keys, a stub gateway on the loopback. No real
~/.pi/agent, no network beyond 127.0.0.1, no model call.

Run: .venv/bin/python tests_pi_sync.py
"""
import http.server
import io
import json
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-pi-sync-"))
AGENT = TMP / "agent"
AGENT.mkdir()
os.environ["PI_CODING_AGENT_DIR"] = str(AGENT)
os.environ["SHELLFRAME_CONFIG_DIR"] = str(TMP / "config")
os.environ["CODEX_HOME"] = tempfile.mkdtemp()
os.environ["HOME"] = str(TMP / "home")
sys.path.insert(0, str(HERE))
sys.modules.setdefault("webview", MagicMock())
import agent_model as M  # noqa: E402
import pi_sync  # noqa: E402
import tab_model  # noqa: E402

passed = failed = 0
WIN = sys.platform == "win32"


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  ok   {name}")
    else:
        failed += 1
        print(f"  FAIL {name}  {detail}")


def check0600(name, ok, detail=""):
    """The 0600 checks: Windows chmod only toggles read-only, so the mode there is 0666."""
    if not WIN:
        check(name, ok, detail)


def check_launcher(name, ok, detail=""):
    """The launcher checks: the test's #!/bin/sh script is not found by shutil.which on Windows."""
    if not WIN:
        check(name, ok, detail)


KEY_A, KEY_B = "fake-key-a-0000", "fake-key-b-0000"
TENANT = "tenant-0000"
SECRETS = (KEY_A, KEY_B, TENANT)
MODELS = AGENT / "models.json"
OVERLAY = AGENT / "models.overlay.json"
STOP_FILE = TMP / "would-be-run"            # what a `!command` key would create, if it were run

# ── a stub gateway ─────────────────────────────────────────────────────────
SEEN = []                                    # (path, has_authorization) of every request the stub got
BEHAVIOUR = {}                               # path -> ("ok", [ids]) | ("status", n) | ("slow", s) | ("raw", bytes) | ("redirect", path)
NEEDS = {"/a/v1/models": f"Bearer {KEY_A}", "/b/v1/models": f"Bearer {KEY_B}"}


class Gateway(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        SEEN.append((self.path, bool(self.headers.get("Authorization"))))
        want = NEEDS.get(self.path)
        if want and self.headers.get("Authorization") != want:
            return self._send(401, b"{}")
        if self.path == "/a/v1/models" and self.headers.get("X-Tenant") not in (None, TENANT):
            return self._send(403, b"{}")
        kind, arg = BEHAVIOUR.get(self.path, ("ok", ["model-x", "model-y"]))
        if kind == "ok":
            rows = [x if isinstance(x, dict) else {"id": x, "object": "model"} for x in arg]
            return self._send(200, json.dumps({"object": "list", "data": rows}).encode())
        if kind == "status":
            return self._send(arg, b"{}")
        if kind == "slow":
            time.sleep(arg)
            return self._send(200, b'{"data": []}')
        if kind == "raw":
            return self._send(200, arg)
        if kind == "redirect":
            self.send_response(302)
            self.send_header("Location", arg)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def _send(self, code, body):
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass


httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{httpd.server_address[1]}"
os.environ["PI_SYNC_TEST_KEY_B"] = KEY_B
os.environ["PI_SYNC_TEST_TENANT"] = TENANT


def doc(**extra):
    d = {
        "$schema": "https://pi.dev/schemas/models.schema.json",
        "providers": {
            "prov-a": {"baseUrl": BASE + "/a/v1", "api": "openai-completions", "apiKey": KEY_A,
                       "headers": {"X-Tenant": "$PI_SYNC_TEST_TENANT"}, "compat": {"supportsStore": False},
                       "models": [{"id": "model-x", "contextWindow": 32000, "cost": {"input": 1, "output": 2}},
                                  {"id": "model-old"}]},
            "prov-b": {"baseUrl": BASE + "/b/v1", "api": "openai-completions", "apiKey": "${PI_SYNC_TEST_KEY_B}",
                       "models": []},
            "prov-builtin": {"baseUrl": "https://gateway.example.test/v1"},       # a built-in provider through a proxy
        },
        "settings_note": {"keep": [1, 2.5, None, "ü"]},
    }
    d.update(extra)
    return d


def write(d, mode=0o644):
    MODELS.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(MODELS, mode)


def read():
    return json.loads(MODELS.read_text(encoding="utf-8"))


def sync(*argv, **kw):
    """main() with its output captured: (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    code = pi_sync.main(list(argv), out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def no_secret(*texts):
    return not any(s in t for s in SECRETS for t in texts)


def mode_of(p):
    return stat.S_IMODE(os.stat(p).st_mode)


def leftovers():
    return sorted(p.name for p in AGENT.iterdir() if p.name not in ("models.json", "models.json.bak", "models.overlay.json"))


# ── keys: the way pi resolves them ─────────────────────────────────────────
print("keys and headers, as pi resolves them")
os.environ["PI_SYNC_TEST_VAR"] = "env-value"
R = pi_sync.resolve_value
check("a literal is itself", R("plain-value") == "plain-value")
check("$NAME and ${NAME} are the environment's", R("$PI_SYNC_TEST_VAR") == "env-value" and R("${PI_SYNC_TEST_VAR}") == "env-value"
      and R("Bearer-${PI_SYNC_TEST_VAR}-x") == "Bearer-env-value-x")
check("$$ and $! are a literal $ and !", R("a$$b") == "a$b" and R("$!echo") == "!echo")
try:
    R("$PI_SYNC_TEST_UNSET_VAR")
    code = ""
except pi_sync.SyncError as e:
    code = e.code
check("an unset variable is key_missing", code == "key_missing", code)
try:
    R(f"!touch {STOP_FILE}")
    code = ""
except pi_sync.SyncError as e:
    code = e.code
check("a leading ! is a command: refused as key_command, and not run", code == "key_command" and not STOP_FILE.exists(), code)

print("one provider, against the stub gateway")
write(doc())
SEEN.clear()
rows = pi_sync.fetch_models(read()["providers"]["prov-a"])
check("the models come from {baseUrl}/models, the baseUrl's /v1 not doubled",
      [r["id"] for r in rows] == ["model-x", "model-y"] and SEEN == [("/a/v1/models", True)], SEEN)
SEEN.clear()
pi_sync.fetch_models({"baseUrl": BASE + "/plain/", "apiKey": "k"})
pi_sync.fetch_models({"baseUrl": BASE + "/m/models"})
check("a baseUrl without /v1 is not given one; one that ends in /models is not given another",
      [p for p, _ in SEEN] == ["/plain/models", "/m/models"] and SEEN[1][1] is False, SEEN)
BEHAVIOUR["/a/v1/models"] = ("ok", [{"id": "model-x", "name": "Gateway Name", "reasoning": True, "input": ["text", "image"], "extra": 1},
                                    {"id": "bad id; x"}, {"id": ""}, {"nope": 1}, "model-x"])
rows = pi_sync.fetch_models(read()["providers"]["prov-a"])
check("name, reasoning and input pass through; ids that are not one word, duplicates and junk are dropped",
      rows == [{"id": "model-x", "name": "Gateway Name", "reasoning": True, "input": ["text", "image"]}], rows)
BEHAVIOUR.clear()


def code_of(spec, **kw):
    try:
        pi_sync.fetch_models(spec, **kw)
        return ""
    except pi_sync.SyncError as e:
        return e.code


prov_a = read()["providers"]["prov-a"]
check("a wrong key is `auth`", code_of(dict(prov_a, apiKey="fake-wrong-key")) == "auth")
check("a wrong header is `auth` too (403)", code_of(dict(prov_a, headers={"X-Tenant": "fake-other"})) == "auth")
BEHAVIOUR["/a/v1/models"] = ("status", 503)
check("a server error is http_503", code_of(prov_a) == "http_503")
BEHAVIOUR["/a/v1/models"] = ("raw", b"<html>")
check("not JSON is bad_json", code_of(prov_a) == "bad_json")
BEHAVIOUR["/a/v1/models"] = ("raw", b'{"data": "x"}')
check("a body without a list is bad_json", code_of(prov_a) == "bad_json")
BEHAVIOUR["/a/v1/models"] = ("ok", [])
check("an empty list is `empty` (never wipes a provider)", code_of(prov_a) == "empty")
BEHAVIOUR["/a/v1/models"] = ("slow", 1.5)
t0 = time.monotonic()
check("a slow gateway is `timeout`, and the timeout is 3 s by default", code_of(prov_a, timeout=0.3) == "timeout"
      and time.monotonic() - t0 < 1.4 and pi_sync.TIMEOUT == 3.0)
BEHAVIOUR["/a/v1/models"] = ("redirect", "/elsewhere/v1/models")
SEEN.clear()
check("a redirect is an error, and the Authorization header does not follow it",
      code_of(prov_a) == "http_302" and all(p != "/elsewhere/v1/models" for p, _ in SEEN), SEEN)
BEHAVIOUR.clear()
# a refused connection or a timeout: the app treats both as a failed provider (SyncError), so the test does too
check("nothing listening: unreachable (or a timeout, which is the same to the app)",
      code_of({"baseUrl": "http://127.0.0.1:9/v1", "apiKey": "k"}, timeout=1) in ("unreachable", "timeout"))
check("a command key: key_command, before any request", code_of(dict(prov_a, apiKey="!echo hi")) == "key_command")
check("a command in a header: key_command", code_of(dict(prov_a, headers={"X-Tenant": "!echo hi"})) == "key_command")
check("no baseUrl / a file: URL / another API are refused",
      code_of({"apiKey": "k"}) == "no_base_url" and code_of({"baseUrl": "file:///etc/passwd"}) == "bad_url"
      and code_of(dict(prov_a, api="anthropic-messages")) == "unsupported_api")

# ── the rewrite ────────────────────────────────────────────────────────────
print("the rewrite: models[] only")
before = doc()
write(before, mode=0o644)
raw_before = MODELS.read_bytes()
BEHAVIOUR["/a/v1/models"] = ("ok", ["model-x", "model-y", "model-z"])
BEHAVIOUR["/b/v1/models"] = ("ok", ["model-b1", {"id": "model-b2", "reasoning": True}])
SEEN.clear()
code, out, err = sync("--provider", "prov-a", "--provider", "prov-b")
after = read()
check("exit 0, one line per provider with +added -removed ~kept", code == 0 and "prov-a: updated +2 -0 ~2" in out and "prov-b: updated +2 -0 ~0" in out,
      (code, out, err))
expect = json.loads(json.dumps(before))
expect["providers"]["prov-a"]["models"] = [{"id": "model-x", "contextWindow": 32000, "cost": {"input": 1, "output": 2}}, {"id": "model-old"},
                                          {"id": "model-y"}, {"id": "model-z"}]
expect["providers"]["prov-b"]["models"] = [{"id": "model-b1"}, {"id": "model-b2", "reasoning": True}]
check("only the two models[] changed: every other key of the file and of both providers is as it was", after == expect,
      [k for k in after if after[k] != expect.get(k)])
check("…the local entry kept its other fields; without --prune a local-only id stays",
      after["providers"]["prov-a"]["models"][0]["contextWindow"] == 32000 and {"id": "model-old"} in after["providers"]["prov-a"]["models"])
check("a provider that was not asked for is untouched", after["providers"]["prov-builtin"] == before["providers"]["prov-builtin"])
if WIN:
    print("  [SKIP] 0600 checks: no POSIX file modes on Windows")
check0600("the file is 0600, the .bak is the old bytes at 0600, no tmp file is left",
      mode_of(MODELS) == 0o600 and (AGENT / "models.json.bak").read_bytes() == raw_before and mode_of(AGENT / "models.json.bak") == 0o600
      and leftovers() == [], (oct(mode_of(MODELS)), leftovers()))
check("no key, no header value in what was printed", no_secret(out, err))
code, out, err = sync("--provider", "prov-a", "--provider", "prov-b")
check("run again: nothing changes, nothing is written (unchanged, same mtime)", code == 0 and "unchanged" in out and "updated" not in out
      and read() == after, (out, err))
m1 = os.stat(MODELS).st_mtime_ns
sync("--provider", "prov-a")
check("…the file is not even touched", os.stat(MODELS).st_mtime_ns == m1)

print("--prune, --dry-run, --json")
BEHAVIOUR["/a/v1/models"] = ("ok", ["model-x", "model-z"])
raw = MODELS.read_bytes()
m1 = os.stat(MODELS).st_mtime_ns
code, out, err = sync("--provider", "prov-a", "--prune", "--dry-run")
check("--dry-run: would_update with the counts, and nothing written", code == 0 and "prov-a: would_update +0 -2 ~2" in out
      and MODELS.read_bytes() == raw and os.stat(MODELS).st_mtime_ns == m1, (out, err))
code, out, err = sync("--provider", "prov-a", "--json")
j = json.loads(out)
check("without --prune the ids the gateway dropped stay", read()["providers"]["prov-a"]["models"][1] == {"id": "model-old"} and
      j["ok"] is True and j["providers"][0]["status"] == "unchanged", (out,))
code, out, err = sync("--provider", "prov-a", "--prune", "--json")
j = json.loads(out)
check("--prune: ids the gateway no longer lists go; --json is machine output (provider, status, counts, error)",
      [m["id"] for m in read()["providers"]["prov-a"]["models"]] == ["model-x", "model-z"]
      and j == {"ok": True, "dry_run": False, "prune": True, "providers": [
          {"provider": "prov-a", "status": "updated", "added": 0, "removed": 2, "kept": 2, "error": ""}]}, out)
check("…and prints no secret", no_secret(out, err))

print("failure: the old file stays, the others are still written, exit 1")
write(doc(), mode=0o644)
raw = MODELS.read_bytes()
BEHAVIOUR.clear()
BEHAVIOUR["/a/v1/models"] = ("status", 500)
BEHAVIOUR["/b/v1/models"] = ("ok", ["model-b1"])
code, out, err = sync()
d = read()
check("exit 1; the failing provider is named with a code; the other was written; prov-builtin was skipped, not failed",
      code == 1 and "prov-a: failed http_500" in err and "prov-b: updated +1 -0 ~0" in out and d["providers"]["prov-b"]["models"] == [{"id": "model-b1"}]
      and d["providers"]["prov-a"] == doc()["providers"]["prov-a"] and "prov-builtin: skipped no_models_list" in out, (code, out, err))
check("…no secret in either stream", no_secret(out, err))
write(doc())
raw = MODELS.read_bytes()
BEHAVIOUR["/b/v1/models"] = ("status", 500)
code, out, err = sync()
check("every provider failing: the file is byte-for-byte the old one, exit 1, nothing else written",
      code == 1 and MODELS.read_bytes() == raw and leftovers() == [], (code, leftovers()))
BEHAVIOUR.clear()

print("a broken write leaves the old file")
write(doc())
raw = MODELS.read_bytes()
real_replace = os.replace


def failing_replace(src, dst, *a, **kw):
    if str(dst).endswith("models.json"):
        raise OSError("disk says no")
    return real_replace(src, dst, *a, **kw)


pi_sync.os.replace = failing_replace
code, out, err = sync("--provider", "prov-a")
pi_sync.os.replace = real_replace
check("os.replace failing: exit 1 (write_failed), the old file intact, no tmp file left",
      code == 1 and "write_failed" in err and MODELS.read_bytes() == raw and not [n for n in leftovers() if n.endswith(".tmp")], (err, leftovers()))
st = os.stat(MODELS)
try:
    pi_sync._atomic_write(str(MODELS), "{}", (st.st_mtime_ns + 1, st.st_size))
    c = ""
except pi_sync.SyncError as e:
    c = e.code
check("…_atomic_write refuses a file that changed under it", c == "conflict" and MODELS.read_bytes() == raw, c)
orig_fetch = pi_sync.fetch_models


def fetch_and_edit(spec, timeout=3.0):
    rows = orig_fetch(spec, timeout)
    d = read()
    d["somebody_else"] = {"wrote": "this meanwhile"}                  # another writer, between our fetch and our write
    write(d)
    return rows


pi_sync.fetch_models = fetch_and_edit
sync("--provider", "prov-a")
pi_sync.fetch_models = orig_fetch
check("another writer's change between the fetch and the write is kept (the file is read again before the merge)",
      read().get("somebody_else") == {"wrote": "this meanwhile"} and read()["providers"]["prov-a"]["models"][-1]["id"] == "model-y", read().keys())

print("the overlay")
write(doc())
BEHAVIOUR["/a/v1/models"] = ("ok", [{"id": "model-x", "name": "Gateway X"}, {"id": "model-y", "name": "Gateway Y"}, "model-h", "model-k"])
BEHAVIOUR["/b/v1/models"] = ("ok", ["model-x", "model-h"])
OVERLAY.write_text(json.dumps({"models": {
    "model-x": {"name": "Shown X", "reasoning": True, "input": ["text", "image"], "note": "local words"},
    "prov-b/model-x": {"name": "Shown X on B"},
    "model-h": {"hidden": True},
    "prov-b/model-h": {"hidden": False}}}))
code, out, err = sync()
d = read()
ma = {m["id"]: m for m in d["providers"]["prov-a"]["models"]}
mb = {m["id"]: m for m in d["providers"]["prov-b"]["models"]}
check("the overlay's name, reasoning and input win over the gateway's and the local entry's",
      ma["model-x"]["name"] == "Shown X" and ma["model-x"]["reasoning"] is True and ma["model-x"]["input"] == ["text", "image"]
      and ma["model-x"]["contextWindow"] == 32000, ma["model-x"])
check("the gateway's name fills in where nothing else says one", ma["model-y"]["name"] == "Gateway Y")
check("a hidden id is not added", "model-h" not in ma and "model-k" in ma, list(ma))
check("provider/id beats the bare id (name on B, flags from the bare entry, and hidden:false un-hides it there)",
      mb["model-x"]["name"] == "Shown X on B" and mb["model-x"]["reasoning"] is True and "model-h" in mb, (mb,))
check("the overlay file is never changed by a sync and holds no key", json.loads(OVERLAY.read_text())["models"]["model-x"]["note"] == "local words")
d["providers"]["prov-a"]["models"].append({"id": "model-h"})
write(d)
code, out, err = sync("--provider", "prov-a")
check("without --prune a hidden local id stays", any(m["id"] == "model-h" for m in read()["providers"]["prov-a"]["models"]), out)
code, out, err = sync("--provider", "prov-a", "--prune")
check("--prune removes the hidden id", not any(m["id"] == "model-h" for m in read()["providers"]["prov-a"]["models"]), out)

print("a broken overlay is a configuration error: exit 2, nothing written")
write(doc())
raw = MODELS.read_bytes()
bad = [("not json", "{ SECRET-IN-OVERLAY"), ("not an object", '["models"]'), ("models not an object", '{"models": []}'),
       ("entry not an object", '{"models": {"a": 1}}'), ("name not a string", '{"models": {"a": {"name": 3}}}'),
       ("hidden not a bool", '{"models": {"a": {"hidden": "yes"}}}'), ("input not text/image", '{"models": {"a": {"input": ["audio"]}}}')]
for label, text in bad:
    OVERLAY.write_text(text)
    code, out, err = sync()
    check(f"overlay {label}: exit 2, file untouched, nothing of the overlay echoed",
          code == 2 and "bad_overlay" in err and MODELS.read_bytes() == raw and "SECRET-IN-OVERLAY" not in err + out, (code, err))
OVERLAY.unlink()

print("exit codes and usage")
MODELS.unlink()
check("no models.json: exit 2", sync()[0] == 2)
MODELS.write_text("{ not json")
check("a models.json that is not JSON: exit 2", sync()[0] == 2)
MODELS.write_text('{"providers": []}')
check("a models.json whose providers is not an object: exit 2", sync()[0] == 2)
write(doc())
code, out, err = sync("--provider", "prov-nope")
check("an unknown provider name: exit 2, named", code == 2 and "prov-nope" in err, err)
code, out, err = sync("--provider", "prov-nope", "--json")
check("…and in --json", code == 2 and json.loads(out)["ok"] is False and json.loads(out)["error"] == "unknown_provider")
try:
    sync("--no-such-flag")
    c = 0
except SystemExit as e:
    c = e.code
check("a usage error: exit 2", c == 2)
write(doc(), mode=0o600)
BEHAVIOUR.clear()
check("all ok: exit 0", sync("--provider", "prov-a")[0] == 0)
d = doc()
d["providers"]["prov-c"] = {"baseUrl": BASE + "/c/v1", "api": "anthropic-messages", "apiKey": "k", "models": []}
write(d)
code, out, err = sync()
check("without --provider, a provider on another API is skipped, not failed", code == 0 and "prov-c: skipped unsupported_api" in out, (code, out, err))
code, out, err = sync("--provider", "prov-c")
check("…named, it fails as unsupported_api", code == 1 and "unsupported_api" in err)
d["providers"]["prov-a"]["apiKey"] = "!echo hi"
write(d)
code, out, err = sync("--provider", "prov-a")
check("a command key: exit 1, `key_command`, 'not run' is the whole story", code == 1 and "prov-a: failed key_command" in err and not STOP_FILE.exists(), err)

print("sfctl pi-sync: in the sfctl process, with no app")
write(doc())
env = dict(os.environ)
src = (HERE / "pi_sync.py").read_text(encoding="utf-8")
check("pi_sync never goes through the app's command files", "_rpc" not in src and "shellframe_cmds" not in src and "import sfctl" not in src)
p = subprocess.run([sys.executable, str(HERE / "sfctl.py"), "pi-sync", "--provider", "prov-b", "--json"], capture_output=True, text=True,
                   env=env, timeout=60)
j = json.loads(p.stdout)
check("sfctl.py pi-sync works with no ShellBot running (a file operation in the sfctl process): exit 0, JSON out",
      p.returncode == 0 and j["ok"] and j["providers"][0]["provider"] == "prov-b" and no_secret(p.stdout, p.stderr), (p.returncode, p.stdout, p.stderr))
p = subprocess.run([sys.executable, str(HERE / "sfctl.py"), "pi-sync", "--provider", "prov-nope"], capture_output=True, text=True, env=env, timeout=60)
check("…its exit code is the contract's (2 for a configuration error)", p.returncode == 2, p.returncode)
p = subprocess.run([sys.executable, str(HERE / "sfctl.py"), "pi-sync", "--help"], capture_output=True, text=True, env=env, timeout=60)
check("--help documents the overlay shape, the key rule, the exit codes",
      all(w in p.stdout for w in ("models.overlay.json", '"hidden"', "key_command", "Exit codes", "$NAME")), p.stdout[-300:])

# ── the opt-in background refresh ──────────────────────────────────────────
print("the background refresh")
write(doc())
os.utime(MODELS, (time.time() - 7200, time.time() - 7200))
pi_sync._BG.update(thread=None, last=0.0, ok=0.0)
calls, gate = [], threading.Event()


def slow_runner():
    calls.append(1)
    gate.wait(5)


t0 = time.monotonic()
started = pi_sync.refresh_async(1.0, runner=slow_runner)
took = time.monotonic() - t0
check("an old file starts one background sync, and the caller is not held", started is True and took < 0.5, took)
check("…never two at once", pi_sync.refresh_async(1.0, runner=slow_runner) is False)
gate.set()
pi_sync._BG["thread"].join(5)
check("…and a finished (or failed) try is not repeated within the retry gap", pi_sync.refresh_async(1.0, runner=slow_runner) is False and calls == [1])
pi_sync._BG["last"] = 0.0                      # the retry gap is over, the file is still old (a sync that changes nothing leaves its mtime alone)
check("a sync that succeeded counts as fresh: an unchanged, still-old file does not start another one every ten minutes",
      pi_sync.refresh_async(1.0, runner=slow_runner) is False and calls == [1])
pi_sync._BG.update(thread=None, last=0.0, ok=0.0)
check("a file newer than the age does nothing", pi_sync.refresh_async(3.0, runner=slow_runner) is False)
os.utime(MODELS)
lines = []


def boom():
    raise RuntimeError(f"gateway says {KEY_A}")


pi_sync._BG.update(thread=None, last=0.0, ok=0.0)
os.utime(MODELS, (time.time() - 7200, time.time() - 7200))
raw = MODELS.read_bytes()
pi_sync.refresh_async(1.0, runner=boom, log=lines.append)
pi_sync._BG["thread"].join(5)
check("a failing refresh keeps the file as it was and logs the kind of failure only (no message, no key)",
      MODELS.read_bytes() == raw and lines == ["background sync failed: RuntimeError"], lines)
MODELS.unlink()
pi_sync._BG.update(thread=None, last=0.0, ok=0.0)
check("no models.json: nothing to refresh", pi_sync.refresh_async(0.0, runner=slow_runner) is False)

# ── the picker, keyed by (provider, id) ────────────────────────────────────
print("the picker: one row per (provider, id)")
(TMP / "config").mkdir(exist_ok=True)
logged = []
M._dlog = lambda cat, msg: logged.append((cat, msg))


def write_pi(providers, bump=0):
    MODELS.write_text(json.dumps({"providers": providers}))
    t = time.time() + bump + len(M._PI_CACHE.get("models") or []) + 1
    os.utime(MODELS, (t, t))


write_pi({
    "prov-a": {"baseUrl": "https://gateway.example.test/v1", "apiKey": KEY_A, "models": [{"id": "model-x"}, {"id": "vendor/model-y"}]},
    "prov-b": {"baseUrl": "https://gateway.example.test/v1", "apiKey": KEY_B, "models": [{"id": "model-x"}, {"id": "vendor/model-y"}, {"id": "model-z"}]},
    "host/prov-d": {"baseUrl": "https://gateway.example.test/v1", "apiKey": KEY_B, "models": [{"id": "model-w"}]},
})
bindir = TMP / "bin"
bindir.mkdir()
os.environ["PATH"] = f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}"
for name, body in (("sf-pi-a", '#!/bin/sh\nexec pi --provider prov-a "$@"\n'), ("sf-pi-plain", '#!/bin/sh\nexec pi "$@"\n')):
    (bindir / name).write_text(body)
    (bindir / name).chmod(0o755)
ch = M.choices("pi")
keys = [c["key"] for c in ch]
check("the same id under two providers is two rows; the key is provider/id; Other (custom) is last",
      keys == ["", "prov-a/model-x", "prov-a/vendor/model-y", "prov-b/model-x", "prov-b/vendor/model-y", "prov-b/model-z",
               "host/prov-d/model-w", M.CUSTOM], keys)
check("the label is 'id · provider'", [c["label"] for c in ch[1:3]] == ["model-x · prov-a", "vendor/model-y · prov-a"], ch[1:3])
check("no key value anywhere in the picker data or the cache", no_secret(json.dumps(ch), json.dumps(M._PI_CACHE), json.dumps(M._PI_OVERLAY)))
check("the file's cache key is (path, mtime_ns, size)", isinstance(M._PI_CACHE["key"], tuple) and len(M._PI_CACHE["key"]) == 3
      and all(isinstance(x, int) for x in M._PI_CACHE["key"][1:]), M._PI_CACHE["key"])
st = os.stat(MODELS)
same_ns = st.st_mtime_ns
old_models = M.pi_models()
MODELS.write_text(json.dumps({"providers": {"prov-a": {"models": [{"id": "model-q"}]}}}))
os.utime(MODELS, ns=(same_ns, same_ns))
check("same mtime, another size: read again", M.pi_models() == [("prov-a", "model-q")] and M.pi_models() != old_models)
write_pi({
    "prov-a": {"baseUrl": "https://gateway.example.test/v1", "apiKey": KEY_A, "models": [{"id": "model-x"}, {"id": "vendor/model-y"}]},
    "prov-b": {"baseUrl": "https://gateway.example.test/v1", "apiKey": KEY_B, "models": [{"id": "model-x"}, {"id": "vendor/model-y"}, {"id": "model-z"}]},
    "host/prov-d": {"baseUrl": "https://gateway.example.test/v1", "apiKey": KEY_B, "models": [{"id": "model-w"}]},
}, bump=5)

print("the overlay in the picker")
OVERLAY.write_text(json.dumps({"models": {"model-x": {"name": "Shown X"}, "prov-b/model-x": {"name": "Shown X on B"},
                                         "model-z": {"hidden": True}}}))
ch = M.choices("pi")
lab = {c["key"]: c["label"] for c in ch}
check("an overlay name replaces the id in the label; provider/id beats the bare id",
      lab["prov-a/model-x"] == "Shown X · prov-a" and lab["prov-b/model-x"] == "Shown X on B · prov-b", lab)
check("a hidden id is not in the picker", "prov-b/model-z" not in lab)
check("…but a pin already on it is still accepted (hidden is about the picker only)", M.check("pi", "prov-b/model-z")["ok"] and M.check("pi", "model-z")["ok"])
OVERLAY.write_text("{ SECRET-IN-OVERLAY")
logged.clear()
ch = M.choices("pi")
M.choices("pi")
check("a broken overlay: the picker lists as if there were none, and the reason (a code) is logged once, without content",
      [c["label"] for c in ch[1:2]] == ["model-x · prov-a"] and len(logged) == 1 and "bad_overlay" in logged[0][1]
      and "SECRET-IN-OVERLAY" not in logged[0][1], logged)
OVERLAY.unlink()
check("no overlay: no error, plain labels", M.choices("pi")[1]["label"] == "model-x · prov-a" and M.pi_overlay() == {})
check("the id shape the picker and pi-sync accept is one definition", M._SHAPE.pattern == pi_sync.ID_SHAPE.pattern and M.MODEL_MAX == pi_sync.ID_MAX)

print("check: provider/id, bare ids, an id with a /")
ok = lambda cmd, m: M.check(cmd, m)  # noqa: E731
check("provider/id that exists: listed", ok("pi", "prov-b/model-x")["kind"] == "listed" and ok("pi", "prov-b/model-x").get("ambiguous") is None)
check("an id that itself holds a /: both spellings", ok("pi", "prov-a/vendor/model-y")["ok"] and ok("pi --provider prov-a", "vendor/model-y")["ok"])
check("a provider name that holds a /: not split at the first one", ok("pi", "host/prov-d/model-w")["ok"]
      and M.pi_resolve("host/prov-d/model-w") == [("host/prov-d", "model-w", True)], M.pi_resolve("host/prov-d/model-w"))
check("a pair that does not exist is refused, with provider/id keys and the near one offered",
      ok("pi", "prov-a/model-z")["ok"] is False and ok("pi", "prov-b/model-zz")["suggestion"] == "prov-b/model-z"
      and "prov-b/model-z" in ok("pi", "prov-a/model-z")["keys"], ok("pi", "prov-a/model-z"))
r = ok("pi", "model-x")
check("an old bare-id pin still passes; two providers have it, so the answer says so", r["ok"] and r["kind"] == "listed" and r.get("ambiguous") == ["prov-a", "prov-b"], r)
r = ok("pi", "model-z")
check("a bare id one provider has: ok, not ambiguous", r["ok"] and "ambiguous" not in r, r)
if WIN:
    print("  [SKIP] launcher checks: the #!/bin/sh launcher is not found on Windows")
check_launcher("a command on prov-a takes prov-a's rows, bare or provider/id, and not prov-b's",
      ok("sf-pi-a", "prov-a/model-x")["ok"] and ok("sf-pi-a", "model-x")["ok"] and ok("pi --provider prov-a", "model-x").get("ambiguous") is None
      and ok("sf-pi-a", "prov-b/model-x")["ok"] is False and ok("sf-pi-a", "model-z")["ok"] is False
      and ok("pi --provider=prov-b", "prov-a/model-x")["ok"] is False)
check_launcher("a provider/id whose provider differs from what the launcher forces is refused (a bot that would die at every wake)",
      ok("sf-pi-a", "prov-b/vendor/model-y")["code"] == "unknown_model")
check("a provider models.json does not define: any id shape (pi's built-in), as before", ok("pi --provider builtin-p", "big-model-1")["kind"] == "known")

print("apply: one rule for --provider")
cmd = "pi --provider prov-a --append-system-prompt /p.md"
a = M.apply(cmd, "prov-a/vendor/model-y")
t = shlex.split(a)
check("provider/id: the command's own --provider is dropped (the key says it), one --model", "--provider" not in t and t[-2:] == ["--model", "prov-a/vendor/model-y"]
      and t.count("--model") == 1 and "--append-system-prompt" in t, a)
a2 = M.apply(M.apply("pi --provider=prov-a --x", "prov-a/model-x"), "prov-a/vendor/model-y")
check("…also --provider=<p>, and pinned again it is still one --model", "--provider" not in a2 and shlex.split(a2).count("--model") == 1
      and a2.endswith("--model prov-a/vendor/model-y"), a2)
a = M.apply(cmd, "vendor/model-y")
t = shlex.split(a)
check("a bare id (an id holding a /): the command as before, its --provider kept, `--model vendor/model-y`",
      t[:3] == ["pi", "--provider", "prov-a"] and t[-2:] == ["--model", "vendor/model-y"], a)
a = M.apply("sf-pi-a --x", "prov-a/model-x")
check("a launcher that forces the provider: --model provider/id, same provider", shlex.split(a)[-2:] == ["--model", "prov-a/model-x"] and "--provider" not in a, a)
check("cleared: no --model, --provider as it was", "--model" not in M.apply(a2, "") and "--provider" not in M.apply(a2, ""))
check("current_model reads a provider/id back", M.current_model(a) == "prov-a/model-x" and M.current_model(M.apply(cmd, "vendor/model-y")) == "vendor/model-y")
check("the other CLIs' apply is unchanged", M.apply("claude --x", "opus") == "claude --x --model opus" and M.apply("codex --x", "gpt-5.5") == "codex --x -m gpt-5.5")

print("the stored pin is the selected row")
p1 = M.pinned("pi --provider prov-b", "model-z")
p2 = M.pinned("pi --provider prov-a", "vendor/model-y")
p3 = M.pinned("pi", "model-x")
p4 = M.pinned("pi", "prov-b/model-x")
rows = {c["key"] for c in M.choices("pi")}
check("a bare id one provider (or the command's provider) has: its row key, so it is the selected row, with the row's label",
      p1["model"] == "prov-b/model-z" and p2["model"] == "prov-a/vendor/model-y" and p2["model"] in rows and p2["label"] == "vendor/model-y · prov-a"
      and p1["ok"] and p2["ok"], (p1, p2))
check("a bare id two providers have, on a command naming none: stays as typed (nothing says which row), ok and flagged",
      p3["model"] == "model-x" and p3["ok"] and p3.get("ambiguous") == ["prov-a", "prov-b"], p3)
check("a provider/id is its own row", p4["model"] == "prov-b/model-x" and p4["model"] in rows and p4["label"] == "model-x · prov-b")
check("picker_key: for a role's stored model, and every other CLI is unchanged",
      M.picker_key("pi --provider prov-b", "model-z") == "prov-b/model-z" and M.picker_key("claude", "opus") == "opus" and M.picker_key("pi", "") == "")
check("label_of for a key and for a bare id", M.label_of("pi", "prov-b/model-x") == "model-x · prov-b" and M.label_of("pi", "model-z") == "model-z · prov-b"
      and M.label_of("pi", "model-x") == "model-x" and M.label_of("pi", "host/prov-d/model-w") == "model-w · host/prov-d")
import api_bots  # noqa: E402
words = api_bots.BotsApiMixin._model_words("sf-pi-a", "prov-b/model-x", M.check("sf-pi-a", "prov-b/model-x"))
check_launcher("the editor's refusal lists provider/id keys", "prov-a/model-x" in words, words)

print("settings.pi_sync_auto: the picker asks for a background refresh only when it is on")
asked = []
real_refresh = pi_sync.refresh_async
pi_sync.refresh_async = lambda *a, **kw: asked.append(a) or True
cfg = TMP / "config" / "config.json"
cfg.write_text(json.dumps({"settings": {}}))
M.choices("pi")
check("off by default (the key is absent)", asked == [])
cfg.write_text(json.dumps({"settings": {"pi_sync_auto": True}}))
M.choices("pi")
M.choices("codex")
check("on: the pi picker asks (six hours), the other pickers do not", asked == [(M.PI_REFRESH_HOURS,)] and M.PI_REFRESH_HOURS == 6, asked)
cfg.write_text("{ broken")
asked.clear()
M.choices("pi")
check("an unreadable config counts as off", asked == [])
pi_sync.refresh_async = real_refresh

print("a pin through a relaunch (agent_pi.keep_model) and a name that is also an id")
import agent_pi  # noqa: E402


def session(*models, name):
    f = TMP / name
    f.write_text("\n".join(json.dumps(x) for x in [{"type": "session"}] + [{"type": "model_change", "provider": pr, "modelId": m} for pr, m in models]) + "\n")
    return str(f)


pin = M.apply("pi --provider prov-b --x", "prov-b/model-x")                    # `--provider` is gone: the key names it
f = session(("prov-b", "model-x"), name="same.jsonl")
out, note = agent_pi.keep_model(f"{pin} --session {f}", f)
t = shlex.split(out)
check("never switched: the relaunch keeps the pin as provider/id (a bare model-x would be left to pi, which has it on two providers)",
      t[t.index("--model") + 1] == "prov-b/model-x" and t.count("--model") == 1 and "--provider" not in t, out)
f = session(("prov-b", "model-x"), ("prov-b", "model-z"), name="switched.jsonl")
out, note = agent_pi.keep_model(f"{pin} --session {f}", f)
t = shlex.split(out)
check("switched with /model since, same provider: stays on it, still provider/id", t[t.index("--model") + 1] == "prov-b/model-z" and t.count("--model") == 1, out)
f = session(("prov-b", "model-x"), ("prov-a", "model-x"), name="other.jsonl")
out, note = agent_pi.keep_model(f"{pin} --session {f}", f)
t = shlex.split(out)
check("switched to another provider: that provider is named, not left to chance",
      t[t.index("--provider") + 1] == "prov-a" and t[t.index("--model") + 1] == "model-x", out)
bare = M.apply("pi --provider prov-b", "model-z")
f = session(("prov-b", "model-z"), ("prov-b", "model-z"), name="bare.jsonl")
out, note = agent_pi.keep_model(f"{bare} --session {f}", f)
check("a bare-id pin is relaunched as before (--provider kept, bare --model)", "--provider prov-b" in out and "--model model-z" in out and "prov-b/model-z" not in out, out)
write_pi({
    "vendor": {"models": [{"id": "model-y"}]},
    "prov-a": {"models": [{"id": "vendor/model-y"}, {"id": "model-x"}]},
}, bump=7)
a = M.apply("pi --provider prov-a", "vendor/model-y")
check("`vendor/model-y` is the id of prov-a's model on a command that starts on prov-a, though a provider `vendor` has a `model-y`: "
      "its --provider is kept (dropping it would let pi take the named provider)", shlex.split(a)[:3] == ["pi", "--provider", "prov-a"]
      and a.endswith("--model vendor/model-y"), a)
check("…and the row it is, on that command", M.picker_key("pi --provider prov-a", "vendor/model-y") == "prov-a/vendor/model-y")
a = M.apply("pi --provider prov-a", "prov-a/vendor/model-y")
check("the same pair as provider/id: --provider dropped", "--provider" not in a and a.endswith("--model prov-a/vendor/model-y"), a)
a = M.apply("pi", "vendor/model-y")
check("on a command naming no provider the string means what pi takes it for: the named provider's model (qualified)",
      "--provider" not in a and M.pi_resolve("vendor/model-y")[0] == ("vendor", "model-y", True), a)
s1 = M._SETTINGS["settings"]
M._setting("pi_sync_auto")
M._setting("anything")
check("settings.<x> is parsed once while config.json does not change (the picker's list is asked every second for a shown tab)",
      M._SETTINGS["settings"] is s1)

# ── driving pi's in-tab picker ─────────────────────────────────────────────
print("pi's /model selector: the right row")


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


class PiSim(Clock):
    """pi's selector as its source draws it: `→ ✓ id (name) [provider] · default`, a search box that matches
    "<provider> <provider>/<id> <provider> <id> <name>" (model-search.js), Enter takes the cursor row."""
    ALL = [("prov-a", "model-x", ""), ("prov-a", "vendor/model-y", "Y on A"), ("prov-b", "model-x", ""), ("prov-b", "vendor/model-y", "Y on B"),
           ("prov-b", "model-z", ""), ("prov", "model-x", "")]

    def __init__(self, current=("prov-a", "model-x"), footer_provider=None):
        super().__init__()
        self.open, self.typed, self.cur, self.cursor, self.pressed = True, "", current, 0, []
        self.footer_provider = footer_provider                 # None: pi shows `(provider) ` in its footer, as it does with several providers

    @staticmethod
    def _subseq(q, text):
        """pi-tui's fuzzyMatch, the part that matters here: every character of the query, in order."""
        i = -1
        for ch in q:
            i = text.find(ch, i + 1)
            if i < 0:
                return False
        return True

    def hits(self):
        q = self.typed.lower()
        return [m for m in self.ALL if not q or self._subseq(q, f"{m[0]} {m[0]}/{m[1]} {m[0]} {m[1]} {m[2]}".lower())]

    def footer(self):
        who = self.cur[0] if self.footer_provider is None else self.footer_provider
        return f"0.0%/131k (auto)          ({who}) {self.cur[1]}" if who else f"0.0%/131k (auto)          {self.cur[1]}"

    def lines(self):
        if not self.open:
            return [f" Model: {self.cur[1]}", "──", "/work", self.footer()]
        out = ["──", "Scope: all | scoped", "tab scope (all/scoped)", f"> {self.typed}"]
        for i, (p, mid, name) in enumerate(self.hits()):
            out.append(f"{'→ ' if i == self.cursor else '  '}{'✓ ' if (p, mid) == self.cur else '  '}{mid}{f' ({name})' if name else ''} [{p}]"
                       f"{' · default' if (p, mid) == ('prov-a', 'model-x') else ''}")
        return out + ["──", "/work", self.footer()]

    def send(self, *keys):
        for k in keys:
            self.pressed.append(k)
            if isinstance(k, dict):
                self.typed += k["text"]
                self.cursor = 0
            elif k == "Down":
                self.cursor = min(self.cursor + 1, len(self.hits()) - 1)
            elif k == "Up":
                self.cursor = max(self.cursor - 1, 0)
            elif k == "Enter" and self.open and self.hits():
                self.cur, self.open = self.hits()[self.cursor][:2], False
            elif k == "Esc":
                self.open = False

    def probe(self):
        return None


write_pi({
    "prov-a": {"models": [{"id": "model-x"}, {"id": "vendor/model-y"}]},
    "prov-b": {"models": [{"id": "model-x"}, {"id": "vendor/model-y"}, {"id": "model-z"}]},
    "host/prov-d": {"models": [{"id": "model-w"}]},
    "prov": {"models": [{"id": "model-x"}]},                  # a name that is part of another's: the search lists three rows for it
}, bump=9)
rows = tab_model.pi_selector(PiSim().lines())["rows"]
check("the selector's rows read: id, provider, the ✓ before the id, the (name), the · default badge, the → cursor",
      rows[0] == {"id": "model-x", "provider": "prov-a", "now": True, "cursor": True}
      and rows[2] == {"id": "model-x", "provider": "prov-b", "now": False, "cursor": False}
      and rows[1]["id"] == "vendor/model-y" and rows[1]["provider"] == "prov-a", rows)
old_row = tab_model.pi_selector(["Scope: all | scoped", "→ model-fast [demo]", "  model-b [demo] ✓"])["rows"]
check("the older shape (✓ after the provider) still reads", old_row == [{"id": "model-fast", "provider": "demo", "now": False, "cursor": True},
                                                                      {"id": "model-b", "provider": "demo", "now": True, "cursor": False}], old_row)
sim = PiSim()
r = tab_model.drive("pi", sim, "prov-b/model-x", None)
check("provider/id: the row of that provider is taken (not the first model-x)", r["ok"] and sim.cur == ("prov-b", "model-x") and {"text": "prov-b/model-x"} in sim.pressed, (r, sim.cur))
sim = PiSim()
r = tab_model.drive("pi", sim, "prov-b/vendor/model-y", None)
check("an id that holds a /: the row of that provider and that id", r["ok"] and sim.cur == ("prov-b", "vendor/model-y"), (r, sim.cur))
sim = PiSim()
r = tab_model.drive("pi", sim, "prov/model-x", None)
check("a provider name that is part of another's (the search lists three rows): the exact row is taken, whichever comes first",
      r["ok"] and sim.cur == ("prov", "model-x"), (r, sim.cur))
check("pi's footer with several providers, `(provider) model • level`, reads: model, level and provider",
      tab_model.pi_footer(["0.0%/131k (auto)      (prov-b) model-x • high"]) == {"model": "model-x", "level": "high", "provider": "prov-b"}
      and tab_model.pi_footer(["0.0%/131k (auto)      (prov-b) model-x"]) == {"model": "model-x", "level": None, "provider": "prov-b"}, 
      tab_model.pi_footer(["0.0%/131k (auto)      (prov-b) model-x • high"]))
sim = PiSim(footer_provider="prov-b")
sim.footer = lambda: "0.0%/131k (auto)          (prov-b) " + sim.cur[1]            # the footer claims another provider than the one chosen
r = tab_model.drive("pi", sim, "prov-a/vendor/model-y", None)
check("the footer names another provider than the row taken: not confirmed (never reported as done)", r["ok"] is False and r["code"] == "no_confirm", r)
sim = PiSim()
r = tab_model.drive("pi", sim, "host/prov-d/model-w", None)
check("a pair pi's list does not show: no_match, the selector is closed, nothing chosen", r["ok"] is False and r["code"] == "no_match" and sim.open is False
      and sim.cur == ("prov-a", "model-x"), r)
sim = PiSim()
r = tab_model.drive("pi", sim, "model-x", None)
check("a bare id two providers have: not guessed (ambiguous, both named, selector closed)", r["ok"] is False and r["code"] == "ambiguous"
      and "prov-a/model-x" in r["message"] and "prov-b/model-x" in r["message"] and sim.open is False and sim.cur == ("prov-a", "model-x"), r)
sim = PiSim()
r = tab_model.drive("pi", sim, "model-z", None)
check("a bare id one provider has: as before", r["ok"] and sim.cur == ("prov-b", "model-z"), r)
p = tab_model.plan("pi", "prov-b/model-x", None)
check("plan() takes a picker key", p["ok"] and p["model"] == "prov-b/model-x", p)
check("the in-tab list is the same provider/id rows", [c["key"] for c in tab_model.models_for("pi")][:3] == ["prov-a/model-x", "prov-a/vendor/model-y", "prov-b/model-x"])
import api_tab_model  # noqa: E402
models = tab_model.models_for("pi")
check("the chip's current model: a tab reporting `model-z` is that row; `model-x` (two providers) is not guessed",
      api_tab_model.TabModelApiMixin._tm_key_of(models, "model-z") == "prov-b/model-z"
      and api_tab_model.TabModelApiMixin._tm_key_of(models, "model-x") == "", )

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
