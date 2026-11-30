#!/usr/bin/env python3
"""OpenCode and Pi in connectors/clis.py: what ShellBot does for them itself, with stand-ins only.

  - OpenCode: no command at all; its global `opencode.json` is edited in a temporary folder (connectors/cli_files.py).
    Add into a missing file, into a file with other keys and entries (they stay), replace, remove (the others stay),
    look-up by reading, a foreign name refused, a file with comments / only a `.jsonc` / not an object left untouched.
  - Pi 1.x: `pi mcp remove`, then `pi mcp add <name> [--env K=V] -- <command>` through a stand-in runner; a look-up
    reads `mcp.json`. Pi older than 1.0 is `outdated` and no command is run.
  - the environment lands where each program takes it, and what is shown is masked.

No real program is started and no real settings file is touched (the default file hook refuses under test).

Run: .venv/bin/python tests_connectors_clis_files.py
"""
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SHELLFRAME_TESTS", "1")
import _connectors_fake as fake  # noqa: E402
from connectors import cli_files, clis, secrets  # noqa: E402
from connectors.clis import Result  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:600]}")


MCP = {"server": "shellbot-demo", "command": "{python}", "args": ["{gateway}"], "win_command": ["{python}", "{gateway}", "--win"], "env": {"A": "1"}}
PATHS = {"python": "/install/.venv/bin/python", "gateway": "/install/shellbot_mcp.py"}
SECRET = "demo-key-9f8e7d6c5b4a39281706"
ROOT = Path(tempfile.mkdtemp(prefix="sf-clis-files-"))


def rig(name, versions=None, **kw):
    """(Clis, runner, files hook) over a fresh temporary folder."""
    files = fake.files(ROOT / name)
    runner = fake.FakeRunner()
    runner.pi_file = files.paths["pi"]
    runner.versions.update(versions or {})
    return clis.Clis(runner=runner, finder=fake.finder(), files=files, paths=PATHS, **kw), runner, files


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# ── OpenCode: a missing file ───────────────────────────────────────────────
print("== OpenCode: add into a file that does not exist ==")
c, run, files = rig("oc-new")
oc = files.paths["opencode"]
r = c.add("opencode", dict(MCP, env={}))
check("added, and no command was run for it", r["state"] == "added" and run.calls == [], str(r))
check("the file is created with the schema and one local entry: absolute command, enabled, no `environment` when there is none",
      read(oc) == {"$schema": "https://opencode.ai/config.json", "mcp": {"shellbot-demo": {"type": "local", "command": ["/install/.venv/bin/python", "/install/shellbot_mcp.py"], "enabled": True}}}, read(oc))
check("2-space indent, the file ends with a newline", oc.read_text(encoding="utf-8").startswith('{\n  "$schema"') and oc.read_text(encoding="utf-8").endswith("}\n"))
if os.name != "nt":
    check("a new file is private (it may hold a key)", stat.S_IMODE(oc.stat().st_mode) == 0o600, oct(oc.stat().st_mode))
check("no temporary file is left in the folder", [p.name for p in oc.parent.iterdir()] == ["opencode.json"], [p.name for p in oc.parent.iterdir()])

# ── the environment: plain and from the key store ──────────────────────────
print("== environment ==")
c, run, files = rig("oc-env")
r = c.add("opencode", MCP, {"DEMO_API_KEY": SECRET})
env = read(files.paths["opencode"])["mcp"]["shellbot-demo"]["environment"]
check("the route's plain env and the key-store values both go to `environment`, as strings", env == {"A": "1", "DEMO_API_KEY": SECRET}, env)
check("what is shown has the key masked and still names the entry", SECRET not in r["shown"] and secrets.BULLETS in r["shown"] and "mcp.shellbot-demo" in r["shown"], r["shown"])
check("the answer carries nothing else of the file", set(r) <= {"state", "cli", "server", "shown", "homes", "code"}, set(r))
win, _, wfiles = rig("oc-win", win=True)
win.add("opencode", dict(MCP, env={}))
check("on Windows the entry uses the route's win_command", read(wfiles.paths["opencode"])["mcp"]["shellbot-demo"]["command"] == ["/install/.venv/bin/python", "/install/shellbot_mcp.py", "--win"])

# ── an existing file: everything else stays ────────────────────────────────
print("== OpenCode: a file with other keys and other entries ==")
c, run, files = rig("oc-keep")
oc = files.paths["opencode"]
original = {"$schema": "https://opencode.ai/config.json", "theme": "tokyonight", "model": "x/y", "keybinds": {"leader": "ctrl+x"},
            "mcp": {"mine": {"type": "remote", "url": "https://example.com/mcp", "enabled": False}, "other": {"type": "local", "command": ["x", "é中"], "enabled": True}},
            "provider": {"a": {"options": {"k": [1, 2, {"z": None}]}}}}
put(oc, json.dumps(original, ensure_ascii=False, indent=4) + "\n")
if os.name != "nt":
    oc.chmod(0o644)
r = c.add("opencode", dict(MCP, env={}))
got = read(oc)
check("added", r["state"] == "added", str(r))
check("every other key and every other mcp entry is kept as it was (semantically, non-ASCII too)",
      {k: v for k, v in got.items() if k != "mcp"} == {k: v for k, v in original.items() if k != "mcp"} and got["mcp"]["mine"] == original["mcp"]["mine"]
      and got["mcp"]["other"] == original["mcp"]["other"] and set(got["mcp"]) == {"mine", "other", "shellbot-demo"}, got)
check("key order is kept and non-ASCII is written as it is", list(got)[:4] == ["$schema", "theme", "model", "keybinds"] and "é中" in oc.read_text(encoding="utf-8"))
if os.name != "nt":
    check("the file's permissions are kept", stat.S_IMODE(oc.stat().st_mode) == 0o644, oct(oc.stat().st_mode))
r = c.add("opencode", dict(MCP, env={"B": "2"}))
got2 = read(oc)
check("adding again replaces ours (one entry, the new content), and says so", r["state"] == "replaced" and list(got2["mcp"]).count("shellbot-demo") == 1
      and got2["mcp"]["shellbot-demo"]["environment"] == {"B": "2"} and got2["mcp"]["mine"] == original["mcp"]["mine"], got2)
nomcp = files.root / "nomcp.json"
put(nomcp, '{"theme": "x"}')
cli_files.opencode_put(nomcp, "shellbot-demo", ["a"])
check("a file with no `mcp` key gets one", read(nomcp) == {"theme": "x", "mcp": {"shellbot-demo": {"type": "local", "command": ["a"], "enabled": True}}}, read(nomcp))

# ── look-up ────────────────────────────────────────────────────────────────
print("== OpenCode: look-up reads the file ==")
check("present when our key is there as a local server", c.check("opencode", "shellbot-demo")["state"] == "present")
check("absent for another shellbot-… name", c.check("opencode", "shellbot-nothing")["state"] == "absent")
put(oc, json.dumps({"mcp": {"shellbot-demo": {"type": "remote", "url": "https://example.com"}}}))
check("a key that is not a local server is not ours: absent", c.check("opencode", "shellbot-demo")["state"] == "absent")
c3, run3, files3 = rig("oc-nofile")
check("no file at all: absent, and none is created", c3.check("opencode", "shellbot-demo")["state"] == "absent" and not files3.paths["opencode"].exists())
check("`opencode mcp list` is never run for a check (it starts every server)", run.calls == [] and run3.calls == [])

# ── remove ─────────────────────────────────────────────────────────────────
print("== OpenCode: remove ==")
c, run, files = rig("oc-rm")
oc = files.paths["opencode"]
put(oc, json.dumps(original))
c.add("opencode", dict(MCP, env={}))
r = c.remove("opencode", "shellbot-demo")
got = read(oc)
check("removed; the others stay exactly", r["state"] == "removed" and got["mcp"] == original["mcp"] and {k: v for k, v in got.items() if k != "mcp"} == {k: v for k, v in original.items() if k != "mcp"}, str(r))
before = oc.read_bytes()
r = c.remove("opencode", "shellbot-demo")
check("removing what is not there is 'absent' and does not write the file", r["state"] == "absent" and oc.read_bytes() == before)
c.remove("opencode", "shellbot-demo")
put(oc, json.dumps({"mcp": {}}))
c.add("opencode", dict(MCP, env={}))
c.remove("opencode", "shellbot-demo")
check("when ours was the only entry `mcp` is left as {}", read(oc) == {"mcp": {}}, read(oc))
c4, run4, files4 = rig("oc-rm-none")
check("remove with no file: absent, no file created", c4.remove("opencode", "shellbot-demo")["state"] == "absent" and not files4.paths["opencode"].exists())
check("remove runs no command either", run.calls == [] and run4.calls == [])

# ── only ShellBot's own ────────────────────────────────────────────────────
print("== a name that is not ShellBot's own ==")
c, run, files = rig("oc-foreign")
oc = files.paths["opencode"]
put(oc, json.dumps(original))
before = oc.read_bytes()
for op in ("add", "remove", "check"):
    try:
        (c.add("opencode", dict(MCP, server="other")) if op == "add" else getattr(c, op)("opencode", "other"))
        ok = False
    except clis.ForeignEntry:
        ok = True
    check(f"{op} refuses a foreign name; the file is untouched, nothing run", ok and oc.read_bytes() == before and run.calls == [])

# ── a file ShellBot must not rewrite ───────────────────────────────────────
print("== OpenCode: comments, only .jsonc, not an object ==")
for label, text in (("a file with comments", '{\n  // my notes\n  "theme": "x"\n}\n'), ("a file with a trailing comma", '{"theme": "x",}'),
                    ("not JSON at all", "theme = x"), ("a JSON list", "[1, 2]"), ("an empty file", ""), ("`mcp` that is not an object", '{"mcp": []}')):
    c, run, files = rig("oc-bad-" + label.split()[1] if len(label.split()) > 1 else "oc-bad")
    oc = files.paths["opencode"]
    put(oc, text)
    before = oc.read_bytes()
    r = c.add("opencode", dict(MCP, env={}))
    check(f"{label}: add is 'failed' with the code that says why, and the file is byte-for-byte untouched",
          r["state"] == "failed" and r["code"] == "cli_file_not_plain_json" and oc.read_bytes() == before and [p.name for p in oc.parent.iterdir()] == ["opencode.json"], str(r))
    check(f"{label}: remove is 'failed' too, a look-up says 'unknown' (not 'absent': that would call for a reconnect)",
          c.remove("opencode", "shellbot-demo")["state"] == "failed" and c.check("opencode", "shellbot-demo")["state"] == "unknown" and oc.read_bytes() == before)
check("the manual entry is still there for it", clis.Clis(runner=run, finder=fake.finder(), files=files, paths=PATHS).manual_entry("opencode", dict(MCP, env={}))["command"] == ["/install/.venv/bin/python", "/install/shellbot_mcp.py"])
c, run, files = rig("oc-jsonc-only")
jc = files.paths["opencode"].with_suffix(".jsonc")
put(jc, '{ // comments\n "theme": "x" }\n')
r = c.add("opencode", dict(MCP, env={}))
check("only an opencode.jsonc: add is 'failed', nothing is created, the .jsonc is untouched",
      r["state"] == "failed" and r["code"] == "cli_file_not_plain_json" and not files.paths["opencode"].exists() and jc.read_text(encoding="utf-8").startswith("{ // comments"), str(r))
check("and a look-up or a remove says so too", c.check("opencode", "shellbot-demo")["state"] == "unknown" and c.remove("opencode", "shellbot-demo")["state"] == "failed")
put(files.paths["opencode"], "{}")
check("a plain opencode.json beside a .jsonc is fine: it is the one ShellBot writes", c.add("opencode", dict(MCP, env={}))["state"] == "added" and jc.read_text(encoding="utf-8").startswith("{ // comments"))
c, run, files = rig("oc-readonly")
put(files.paths["opencode"].parent, "")                      # the folder's place is a file: the write cannot happen
files.paths["opencode"] = files.paths["opencode"].parent / "sub" / "opencode.json"
r = c.add("opencode", dict(MCP, env={}))
check("a file that cannot be written is 'failed' with its own code (not a crash)", r["state"] == "failed" and r["code"] == "cli_file_write_failed", str(r))

# ── a symbolic link is written through ─────────────────────────────────────
if os.name != "nt":
    c, run, files = rig("oc-link")
    real = ROOT / "oc-link" / "dotfiles" / "opencode.json"
    put(real, '{"theme": "x"}')
    files.paths["opencode"].parent.mkdir(parents=True)
    files.paths["opencode"].symlink_to(real)
    c.add("opencode", dict(MCP, env={}))
    check("a linked opencode.json stays a link and the file it points to is the one changed", files.paths["opencode"].is_symlink() and "shellbot-demo" in read(real)["mcp"] and read(real)["theme"] == "x")

# ── Pi 1.x ─────────────────────────────────────────────────────────────────
print("== Pi 1.x: `pi mcp add` / `remove`, a look-up reads mcp.json ==")
c, run, files = rig("pi-ok", versions={"pi": "1.7.0"})
r = c.add("pi", MCP)
ops = [x[1:] for x in run.calls]
check("add answers 'added'", r["state"] == "added", str(r))
check("it runs remove ours, then add ours (never relying on 'already exists')", [x[1:3] for x in run.calls] == [["mcp", "remove"], ["mcp", "add"]], str(run.calls))
check("remove: `pi mcp remove <name>`", ops[0] == ["mcp", "remove", "shellbot-demo"], str(ops[0]))
check("add: the name, then --env KEY=VALUE for each variable, then `--`, then the absolute command and its arguments",
      ops[1] == ["mcp", "add", "shellbot-demo", "--env", "A=1", "--", "/install/.venv/bin/python", "/install/shellbot_mcp.py"], str(ops[1]))
check("the binary is the one the finder gave", all(x[0] == "/fake/bin/pi" for x in run.calls))
check("Pi's own file has the server (the shape the stand-in writes as Pi 1.7.0 did)", read(files.paths["pi"])["mcpServers"]["shellbot-demo"] == {"command": "/install/.venv/bin/python", "args": ["/install/shellbot_mcp.py"], "env": {"A": "1"}})
r = c.add("pi", MCP)
check("adding again replaces ours", r["state"] == "replaced" and list(read(files.paths["pi"])["mcpServers"]) == ["shellbot-demo"], str(r))
r = c.add("pi", dict(MCP, env={}), {"DEMO_API_KEY": SECRET})
add_argv = [x for x in run.calls if x[2] == "add"][-1]
check("a value from the key store goes as `--env`, in Pi's own settings (the allowed place)", add_argv[3:6] == ["shellbot-demo", "--env", f"DEMO_API_KEY={SECRET}"], str(add_argv))
check("what is shown has it masked", SECRET not in r["shown"] and secrets.BULLETS in r["shown"], r["shown"])
check("no `-e` (that is not Pi's flag)", "-e" not in add_argv)
n = len(run.calls)
check("look-up: present by reading mcp.json, and no command run (`pi mcp list` would start every server)", c.check("pi", "shellbot-demo")["state"] == "present" and len(run.calls) == n)
check("absent for another name", c.check("pi", "shellbot-nothing")["state"] == "absent")
r = c.remove("pi", "shellbot-demo")
check("remove: `pi mcp remove <name>` once, answers removed", r["state"] == "removed" and run.calls[-1][1:] == ["mcp", "remove", "shellbot-demo"] and len(run.calls) == n + 1, str(r))
r = c.remove("pi", "shellbot-demo")
check("remove of what is not there (Pi answers exit code 1) is 'absent'", r["state"] == "absent" and c.check("pi", "shellbot-demo")["state"] == "absent")
check("a mcp.json that does not exist: absent", rig("pi-nofile", versions={"pi": "1.7.0"})[0].check("pi", "shellbot-demo")["state"] == "absent")
c2, _, f2 = rig("pi-badjson", versions={"pi": "1.7.0"})
put(f2.paths["pi"], "{ not json")
check("a mcp.json that cannot be read: 'unknown', not 'absent'", c2.check("pi", "shellbot-demo")["state"] == "unknown")
c2, run2, _ = rig("pi-fail", versions={"pi": "1.7.0"})
run2.fail_add.add("pi")
check("Pi refusing the add is 'failed'", c2.add("pi", MCP)["state"] == "failed")
check("an `all_homes` call runs once for Pi (it has one settings place)", rig("pi-homes", versions={"pi": "1.7.0"})[0].add("pi", MCP, all_homes=True)["homes"] == 1)
for foreign in ("add", "remove", "check"):
    c5, run5, _ = rig("pi-foreign-" + foreign, versions={"pi": "1.7.0"})
    try:
        (c5.add("pi", dict(MCP, server="other")) if foreign == "add" else getattr(c5, foreign)("pi", "other"))
        ok = False
    except clis.ForeignEntry:
        ok = True
    check(f"Pi: {foreign} refuses a foreign name before anything runs", ok and run5.calls == [])

# ── Pi older than 1.0 ──────────────────────────────────────────────────────
print("== Pi older than 1.0: outdated, nothing run ==")
c, run, files = rig("pi-old", versions={"pi": "0.74.2"})
for label, got in (("add", c.add("pi", MCP)), ("remove", c.remove("pi", "shellbot-demo")), ("check", c.check("pi", "shellbot-demo"))):
    check(f"{label}: 'outdated' with the version read and the minimum", got["state"] == "outdated" and got["version"] == "0.74.2" and got["minimum"] == "1.0" and got["cli"] == "pi", str(got))
check("no `pi mcp …` command was run and no file written", run.calls == [] and not files.paths["pi"].exists())
c, run, _ = rig("pi-099", versions={"pi": "0.99.3"})
check("0.99 is still too old (its `pi mcp` commands came with 1.0)", c.add("pi", MCP)["state"] == "outdated" and run.calls == [])
c, run, _ = rig("pi-nover", versions={"pi": "dev build"})
r = c.add("pi", MCP)
check("a version that cannot be read is outdated with an empty version (and 'unknown' in words), nothing run", r["state"] == "outdated" and r["version"] == "" and run.calls == [], str(r))
c, run, _ = rig("pi-junk", versions={"pi": "pi 0.74.2 (token sk-secret-123456789)"})
r = c.add("pi", MCP)
check("only the digits are returned, never what the program printed", r["version"] == "0.74.2" and "sk-secret" not in json.dumps(r), str(r))
for v in ("1.0.0", "1.7.0", "2.1"):
    check(f"Pi {v} is fine", rig("pi-v" + v, versions={"pi": v})[0].too_old("pi") is None)

# ── the version is remembered for a minute; an add reads it again ──────────
print("== version memory ==")
seen = []
now = [0.0]
ver = ["0.74.2"]


def runner(argv, timeout=40, env=None):
    if argv[1:] == ["--version"]:
        seen.append(1)
        return Result(0, ver[0])
    return Result(0, "")


c = clis.Clis(runner=runner, finder=fake.finder(), files=fake.files(ROOT / "mem"), paths=PATHS, clock=lambda: now[0])
c.check("pi", "shellbot-demo"); c.too_old("pi"); c.remove("pi", "shellbot-demo")
check("a page view's look-ups read `pi --version` once", len(seen) == 1, seen)
ver[0] = "1.7.0"
check("still the remembered answer inside the minute", c.too_old("pi") is not None and len(seen) == 1)
r = c.add("pi", MCP)
check("an add reads it again at once: update Pi, press the button, and it goes through", r["state"] in ("added", "replaced") and len(seen) == 2, str(r))
check("and the page sees it too from then on", c.too_old("pi") is None and len(seen) == 2)
ver[0] = "0.74.2"
now[0] = 61.0
check("after a minute it is read again", c.too_old("pi") is not None and len(seen) == 3)
check("a program that is not installed is 'missing', and no version is read", (lambda cc: cc.add("pi", MCP)["state"])(clis.Clis(runner=runner, finder=fake.finder(("claude",)), files=fake.files(ROOT / "mem2"), paths=PATHS)) == "missing" and len(seen) == 3)

# ── the table and the words ────────────────────────────────────────────────
print("== the support table ==")
t = {x["cli"]: x for x in c.table("local_mcp")}
check("OpenCode and Pi are auto for a local server; Cursor Agent is the one left manual", t["opencode"]["mode"] == "auto" and t["pi"]["mode"] == "auto" and t["cursor"]["mode"] == "manual")
check("a remote server still reaches only Claude Code, Codex and Cursor Agent (OpenCode and Pi unchanged)", clis.mode_for("opencode", "remote_mcp") == "unsupported" and clis.mode_for("pi", "remote_mcp") == "unsupported")
check("OpenCode says where its file is; Pi says how to update", t["opencode"]["where"].endswith("opencode/opencode.json") and clis.SUPPORT["pi"]["update"] == "pi update self")
check("the notes say what ShellBot does now, in both languages", all(t[k]["note"]["en"] and t[k]["note"]["zh"] for k in ("opencode", "pi")) and "by hand" not in t["pi"]["note"]["en"])

# ── real files are never reached under test ────────────────────────────────
print("== no real file under test ==")
try:
    cli_files.default_path("opencode")
    ok = False
except RuntimeError:
    ok = True
check("the default file hook refuses while a test runs", ok)
try:
    clis.Clis(runner=fake.FakeRunner(), finder=fake.finder()).add("opencode", dict(MCP, env={}))
    ok = False
except RuntimeError:
    ok = True
check("so a Clis without a `files` hook cannot write OpenCode's real file from a test", ok)
import sf_config  # noqa: E402
real = sf_config._running_tests
sf_config._running_tests = lambda: False
try:
    home = Path.home()
    check("OpenCode: $XDG_CONFIG_HOME/opencode/opencode.json when it is set (absolute), else ~/.config/opencode/opencode.json",
          cli_files.default_path("opencode", {"XDG_CONFIG_HOME": "/xdg"}) == Path("/xdg/opencode/opencode.json")
          and cli_files.default_path("opencode", {}) == home / ".config" / "opencode" / "opencode.json"
          and cli_files.default_path("opencode", {"XDG_CONFIG_HOME": "relative"}) == home / ".config" / "opencode" / "opencode.json")
    check("Pi: $PI_CODING_AGENT_DIR/mcp.json (with ~ expanded), else ~/.pi/agent/mcp.json",
          cli_files.default_path("pi", {"PI_CODING_AGENT_DIR": "/agent"}) == Path("/agent/mcp.json") and cli_files.default_path("pi", {}) == home / ".pi" / "agent" / "mcp.json"
          and cli_files.default_path("pi", {"PI_CODING_AGENT_DIR": "~/x"}) == home / "x" / "mcp.json")
finally:
    sf_config._running_tests = real

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
