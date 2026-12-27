#!/usr/bin/env python3
"""The team skill library's update check (team_skills.py, Library.check_updates, api_connect's team_skills_updates):
read only. A made-up library on this computer, made-up skills in temporary folders, an in-memory key store.

  1. what is installed: a `.skillhub.json` is read as untrusted (size, a link out of its root, id, hash, version)
  2. what is sent: id, contentHash and version, nothing else; the same install once; at most 200 at a time
  3. what is shown: the table (newer, older kept on purpose, a fix to the same version, pulled, gone, unknown), and
     `fresh` marks a copy only when it is the newest version
  4. when: every 6 hours, 10 minutes with the page open; a library that is down keeps the last answer and is not asked
     over and over
  5. the app: off or not set up asks nothing and keeps nothing; on, it asks through ShellBot's own door
     (check_updates only: never get_skill or install_skill) and the page gets labels, never paths
  6. a broken file does not stop it: a .skillhub.json nested too deep is skipped, the rest is still checked; a state
     file with the wrong types is taken as none, and the next check puts it right

Run: .venv/bin/python tests_team_skills_updates.py
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
os.environ.setdefault("SHELLFRAME_TESTS", "1")
sys.modules.setdefault("webview", MagicMock())
import _teamskills_fake as lib_fake  # noqa: E402
import team_skills as ts  # noqa: E402
import teamskills_upstream as up  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:600]}")


TMP = Path(tempfile.mkdtemp(prefix="team-skills-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))


def install(root: Path, folder: str, meta, raw: str = None) -> Path:
    d = root / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text("---\nname: x\n---\n", encoding="utf-8")
    (d / ts.META).write_text(raw if raw is not None else json.dumps(meta), encoding="utf-8")
    return d


# a made-up library's file, as its installer writes one
def meta(sid, digest="h" + "0" * 15, version=1, **more):
    out = {"source": "Example Library", "id": sid, "name": f"skill-{sid}", "repo": "example", "contentHash": digest,
           "installedAt": "2026-01-01T00:00:00+00:00", "url": "https://library.example/skills/1"}
    if version is not None:
        out["version"] = version
    out.update(more)
    return out


print("1. what is installed")
root = TMP / "claude-skills"
outside = TMP / "elsewhere"
read = lambda m, raw=None: ts.read_meta(install(root, "one", m, raw) / ts.META)
check("a file as the library writes it: id, hash and version only", read(meta(7, "abc123", 2)) == {"id": 7, "contentHash": "abc123", "version": 2}, read(meta(7, "abc123", 2)))
check("\"v3\" and \"3\" are version 3", read(meta(7, version="v3")).get("version") == 3 and read(meta(7, version="3")).get("version") == 3)
for bad in ("1.2.0", 0, -1, True, None, 1.5, "three", [1], 10 ** 9):
    got = read(meta(7, version=bad))
    check(f"version {bad!r} is left out, not sent as it is", got is not None and "version" not in got, got)
for bad in (0, -3, "7", 7.0, True, None, 2 ** 60):
    check(f"id {bad!r}: not a skill from the library", read(meta(bad)) is None)
for bad in ("", "a b", "a/b", "x" * 129, 12, None, "<script>"):
    check(f"contentHash {bad!r}: not used", read(meta(7, bad)) is None)
check("not JSON, or not an object: not used", read(None, "{nope") is None and read(None, "[1, 2]") is None)
check("too big: not read", read(None, json.dumps(meta(7, pad="x" * (ts.META_MAX + 10)))) is None)
outside.mkdir(parents=True, exist_ok=True)
(outside / ts.META).write_text(json.dumps(meta(99)), encoding="utf-8")
(root / "linked-file").mkdir(parents=True, exist_ok=True)
os.symlink(outside / ts.META, root / "linked-file" / ts.META)
check("a .skillhub.json that is a link is not read", ts.read_meta(root / "linked-file" / ts.META) is None)
os.symlink(outside, root / "linked-dir")
check("a skill folder that is a link is (folders shared by link are common)", ts.read_meta(root / "linked-dir" / ts.META) == {"id": 99, "contentHash": meta(99)["contentHash"], "version": 1})
(root / "one" / ts.META).unlink()
(root / "one" / ts.META).mkdir()
check("a folder named like the file is not read", ts.read_meta(root / "one" / ts.META) is None)

roots_dir = TMP / "scan"
a, b = roots_dir / "claude", roots_dir / "bot-helper"
install(a, "tidy-notes", meta(1, "h1", 2))
install(a, ".hidden", meta(2))
install(a, "no-file", None, raw="")
(a / "no-file" / ts.META).unlink()
install(a, "bad\x07name", meta(3, "h3", None))
install(b, "tidy-notes", meta(1, "h1", 2))
install(b, "plain", None, raw="not json")
found = ts.scan([("claude", a), ("bot:helper", b), ("missing", roots_dir / "nope")])
check("scan: each copy with its label, hidden folders and files without one left out, a missing root is fine",
      [(x["where"], x["folder"], x["id"]) for x in found] == [("claude", "badname", 3), ("claude", "tidy-notes", 1), ("bot:helper", "tidy-notes", 1)], found)
check("no path in what scan gives", all(str(TMP) not in json.dumps(x) for x in found), found)
old_max = ts.INSTALLED_MAX
ts.INSTALLED_MAX = 2
check("and it stops at INSTALLED_MAX", len(ts.scan([("claude", a), ("bot:helper", b)])) == 2)
ts.INSTALLED_MAX = old_max

print("2. what is sent")
asked = []


def ask_with(rows_for):
    def ask(items):
        asked.append(json.loads(json.dumps(items)))
        return [rows_for(x) for x in items]
    return ask


copies = [{"id": 1, "contentHash": "h1", "version": 2, "folder": "tidy-notes", "where": "claude"},
          {"id": 1, "contentHash": "h1", "version": 2, "folder": "tidy-notes", "where": "bot:helper"},
          {"id": 1, "contentHash": "h0", "version": 1, "folder": "tidy-old", "where": "bot:helper"},
          {"id": 4, "contentHash": "h4", "folder": "no-version", "where": "codex"}]
out = ts.check(ask_with(lambda x: {"id": x["id"], "status": "up_to_date"}), copies)
check("the same install is asked about once; another version of it is its own", asked == [[{"id": 1, "contentHash": "h1", "version": 2},
      {"id": 1, "contentHash": "h0", "version": 1}, {"id": 4, "contentHash": "h4"}]], asked)
check("only id, contentHash and version: no folder, no label, and no version field when there is none",
      all(set(x) <= {"id", "contentHash", "version"} for x in asked[0]) and "version" not in asked[0][2], asked)
check("and every copy gets its answer, in its place", [x["where"] for x in out] == ["claude", "bot:helper", "bot:helper", "codex"] and all(x["state"] == "latest" for x in out), out)
asked.clear()
many = [{"id": i, "contentHash": f"h{i}", "folder": f"s{i}", "where": "claude"} for i in range(1, 202)]
out = ts.check(ask_with(lambda x: {"id": x["id"], "status": "up_to_date"}), many)
check("201 installs: two asks, 200 and 1 (the library refuses more than 200 at once)", [len(x) for x in asked] == [200, 1], [len(x) for x in asked])
check("and all 201 are answered", len(out) == 201 and all(x["state"] == "latest" for x in out))
out = ts.check(lambda items: [{"id": x["id"], "status": "up_to_date"} for x in items][:1], copies[2:])
check("a row that is missing: that copy is not known", [x["state"] for x in out] == ["latest", "unknown"], out)
out = ts.check(lambda items: [{"id": x["id"], "status": "up_to_date"} for x in reversed(items)], copies[2:])
check("rows in another order: an id that is not the one sent there is not used", [x["state"] for x in out] == ["unknown", "unknown"], out)
out = ts.check(lambda items: {"items": "no"}, copies[:1])
check("an answer that is not a list: not known", out[0]["state"] == "unknown")

print("3. what is shown")
J = lambda row, sent=None: ts.judge(sent or {"id": 5, "contentHash": "h", "version": 2}, row if row is None else {"id": 5, **row})
check("up_to_date: latest", J({"status": "up_to_date", "latestVersion": 2})["state"] == "latest")
check("update_available: offered, with the newest version", J({"status": "update_available", "latestVersion": 3})["state"] == "update"
      and J({"status": "update_available", "latestVersion": 3})["latest_version"] == 3)
check("update_available on the same version (a fix to it): offered", J({"status": "update_available", "latestVersion": 2, "installedVersion": 2})["state"] == "update")
r = J({"status": "update_available", "latestVersion": 3, "installedVersion": 1}, {"id": 5, "contentHash": "h"})
check("update_available with an older installedVersion (an install without a version): older, not offered", r["state"] == "older" and r["installed_version"] == 1, r)
r = J({"status": "older_version", "latestVersion": 3, "installedVersion": 1})
check("older_version: kept on purpose, not offered, says both versions", r["state"] == "older" and (r["installed_version"], r["latest_version"]) == (1, 3), r)
r = J({"status": "update_available", "latestVersion": 3}, {"id": 5, "contentHash": "h", "version": 2})
check("a pulled version (update_available, no installedVersion): offered", r["state"] == "update", r)
r = J({"status": "gone", "fresh": {"status": "broken"}})
check("gone: not offered, never anything about fresh", r["state"] == "gone" and not r["fresh"], r)
for bad in ({"status": "update"}, {"status": None}, {}, {"status": ["up_to_date"]}):
    check(f"status {bad.get('status')!r}: not known, not offered", J(bad)["state"] == "unknown")
check("no row: not known", J(None)["state"] == "unknown")
check("a row whose id is true (not the number sent): not known", ts.judge({"id": 1, "contentHash": "h"}, {"id": True, "status": "up_to_date"})["state"] == "unknown")
r = J({"status": "up_to_date", "latestVersion": 2, "fresh": {"status": "broken"}})
check("fresh on the newest version, which is this copy: this copy is reported", (r["fresh"], r["fresh_on"]) == ("broken", "this"), r)
r = J({"status": "update_available", "latestVersion": 2, "installedVersion": 2, "fresh": {"status": "retire"}})
check("a fix to the same version: still this copy", (r["fresh"], r["fresh_on"]) == ("retire", "this"), r)
r = J({"status": "older_version", "latestVersion": 3, "installedVersion": 1, "fresh": {"status": "broken"}})
check("an older copy: it is the newest version that is reported, not this one", (r["fresh"], r["fresh_on"]) == ("broken", "newest"), r)
r = J({"status": "update_available", "latestVersion": 3, "fresh": {"status": "broken"}})
check("a copy of no known version: the newest is reported, not this one", r["fresh_on"] == "newest", r)
r = J({"status": "up_to_date", "fresh": {"status": "ok"}, "archived": True, "name": "Tidy\u202e notes\x07"})
check("fresh ok marks nothing; archived is said; the library's name loses hidden and control marks",
      not r["fresh"] and r["archived"] is True and r["name"] == "Tidy notes", r)
S = ts.summary([{"state": "latest", "fresh_on": "this"}, {"state": "update"}, {"state": "older", "fresh_on": "newest"}, {"state": "gone"}, {"state": "unknown"}])
check("the line's counts", S == {"installed": 5, "update": 1, "older": 1, "gone": 1, "unknown": 1, "trouble": 1}, S)

print("4. when")
now = 1_800_000_000.0
check("never tried: due", ts.due({}, now))
check("tried 5 hours ago: not due; 6 hours: due", not ts.due({"tried_at": now - 5 * 3600}, now) and ts.due({"tried_at": now - 6 * 3600}, now))
check("with the page open: 9 minutes, not yet; 10 minutes, again", not ts.due({"tried_at": now - 540}, now, page=True) and ts.due({"tried_at": now - 600}, now, page=True))
check("a clock set back: due", ts.due({"tried_at": now + 3600}, now))
state_file = TMP / "state" / "team_skills_updates.json"
roots = [("claude", a)]
first = ts.run(state_file, roots, ask_with(lambda x: {"id": x["id"], "status": "update_available", "latestVersion": 3, "name": "Tidy notes"}), now=now, library="lib-a")
check("a pass keeps what was found and when", first["checked_at"] == now and first["tried_at"] == now and first["summary"]["update"] == 2
      and ts.load(state_file)["items"] == first["items"], first)
check("the file holds no path and no hash, only what is shown", str(TMP) not in state_file.read_text(encoding="utf-8") and "contentHash" not in state_file.read_text(encoding="utf-8")
      and "h1" not in state_file.read_text(encoding="utf-8") and all(set(x) == set(ts.SHOWN) for x in first["items"]), first["items"])


def down(items):
    raise up.UpstreamError("network", "down")


second = ts.run(state_file, roots, down, now=now + 7 * 3600, library="lib-a")
check("cannot reach it: the last answer stays, with its time, and says why", second["items"] == first["items"] and second["checked_at"] == now
      and second["tried_at"] == now + 7 * 3600 and second["error"] == "network", second)
check("and a failed try waits like one that worked", not ts.due(ts.load(state_file), now + 8 * 3600))
third = ts.run(state_file, roots, lambda items: (_ for _ in ()).throw(up.UpstreamError("auth", "no")), now=now + 14 * 3600, library="lib-a")
check("a key it does not take: said so", third["error"] == "auth")
other = ts.run(state_file, roots, down, now=now + 14 * 3600, library="lib-b")
check("another library that cannot be reached: the first one's answer is not shown as its own", other["items"] == [] and other["checked_at"] == 0, other)
check("a fingerprint, not the address", ts.fingerprint("https://library.example/mcp") and "library.example" not in ts.fingerprint("https://library.example/mcp") and ts.fingerprint("") == "")
gone = ts.run(state_file, roots, None, now=now + 15 * 3600)
check("off or not set up: nothing asked, and nothing about the library stays", gone == {} and not state_file.exists())
empty = ts.run(state_file, [("claude", TMP / "nothing-here")], down, now=now)
check("nothing installed: the library is not asked", empty["error"] == "" and empty["items"] == [] and empty["checked_at"] == now)

print("6. a broken file does not stop it")


def tried(label, fn):
    try:
        return fn()
    except Exception as e:                     # before the fix these raised: say so as a failure, do not stop the run
        return f"{label} raised {type(e).__name__}"


deep_root = TMP / "deep"
install(deep_root, "a-deep", None, raw="[" * 16000)
install(deep_root, "b-good", meta(21, "h21", 1))
check("the deep file is under the size cap (so only its nesting can stop it)", (deep_root / "a-deep" / ts.META).stat().st_size <= ts.META_MAX)
got = tried("read_meta", lambda: ts.read_meta(deep_root / "a-deep" / ts.META))
check("a .skillhub.json nested too deep: not used, nothing raised", got is None, got)
got = tried("scan", lambda: [x["folder"] for x in ts.scan([("claude", deep_root)])])
check("and the other skills next to it are still found", got == ["b-good"], got)
deep_state = TMP / "state" / "deep.json"
got = tried("run", lambda: ts.run(deep_state, [("claude", deep_root)], lambda items: [{"id": x["id"], "status": "up_to_date"} for x in items], now=now, library="lib-a"))
check("the pass finishes and is kept", isinstance(got, dict) and got.get("checked_at") == now and [x["folder"] for x in got["items"]] == ["b-good"] and deep_state.exists(), got)
deep_state.write_text("[" * 16000, encoding="utf-8")
got = tried("load", lambda: ts.load(deep_state))
check("a state file nested too deep: taken as none", got == {}, got)
for label, bad in (("tried_at a string", {"tried_at": "soon", "checked_at": 5, "items": []}),
                   ("checked_at a list", {"tried_at": 1, "checked_at": [1], "items": []}),
                   ("tried_at true", {"tried_at": True, "items": []}),
                   ("items not a list", {"tried_at": 1, "items": "nope"}),
                   ("items holding things that are not rows", {"tried_at": 1, "items": [1, "x", None, {"folder": "kept", "state": "latest"}]}),
                   ("error and library not text", {"tried_at": 1, "items": [], "error": 5, "library": ["lib-a"]}),
                   ("tried_at a 400-digit number", {"tried_at": 10 ** 400, "items": []}),
                   ("checked_at not finite", {"tried_at": 1, "checked_at": float("inf"), "items": []})):
    deep_state.write_text(json.dumps(bad), encoding="utf-8")
    st = tried("load", lambda: ts.load(deep_state))
    ok = isinstance(st, dict) and all(isinstance(st.get(k, 0), (int, float)) and not isinstance(st.get(k, 0), bool) and 0 <= st.get(k, 0) < 1e11
                                      for k in ("tried_at", "checked_at")) \
        and isinstance(st.get("items", []), list) and all(isinstance(x, dict) for x in st.get("items", [])) \
        and isinstance(st.get("error", ""), str) and isinstance(st.get("library", ""), str)
    check(f"state with {label}: what does not fit is taken as none", ok, st)
    d = tried("due", lambda: ts.due(st if isinstance(st, dict) else {}, now))
    check(f"  and due() answers", d in (True, False), d)
    got = tried("run", lambda: ts.run(deep_state, [("claude", deep_root)], lambda items: [{"id": x["id"], "status": "up_to_date"} for x in items], now=now, library="lib-a"))
    check(f"  and the next check puts the file right", isinstance(got, dict) and got.get("checked_at") == now and ts.load(deep_state).get("items") == got["items"], got)
deep_state.write_text(json.dumps({"tried_at": "soon", "items": [1, {"folder": "kept", "state": "latest"}], "library": "lib-a"}), encoding="utf-8")
st = tried("load", lambda: ts.load(deep_state))
check("a row that fits is kept while the rest is dropped", isinstance(st, dict) and [(x["folder"], x["state"]) for x in st.get("items") or []] == [("kept", "latest")], st)

prev = ts.run(deep_state, [("claude", deep_root)], lambda items: [{"id": x["id"], "status": "up_to_date"} for x in items], now=now, library="lib-a")
real_scan = ts.scan
ts.scan = lambda roots: (_ for _ in ()).throw(RuntimeError("a folder that cannot be read in some new way"))
got = tried("run", lambda: ts.run(deep_state, [("claude", deep_root)], lambda items: [], now=now + 60, library="lib-a"))
ts.scan = real_scan
check("looking at the skills fails in a way not foreseen: the try is kept with its error, like a library that is down",
      isinstance(got, dict) and got.get("error") == "scan" and got.get("tried_at") == now + 60 and ts.load(deep_state).get("tried_at") == now + 60, got)
check("  and the last answer stays with its time", isinstance(got, dict) and got.get("items") == prev["items"] and got.get("checked_at") == now, got)
check("  so it is not tried again at once", not ts.due(ts.load(deep_state), now + 120))

print("5. the app")
import api_host  # noqa: E402

CFG = {"settings": {}, "agent_roster": {"helper": {"bot": {}}, "outside": {"bot": {"external": {"kind": "x"}}}, "plain-tab": {"cmd": "claude"}}}
CONF = TMP / "config"
api_host.bind({"load_config": lambda: CFG, "CONFIG_DIR": CONF})
import api_connect  # noqa: E402
import bots  # noqa: E402
from connectors import secrets  # noqa: E402

library = lib_fake.Library()
library.updates = {1: {"name": "Tidy notes", "status": "update_available", "contentHash": "h2", "latestVersion": 3},
                   3: lambda x: {"name": "Old one", "status": "older_version", "latestVersion": 2, "installedVersion": 1, "fresh": {"status": "broken"}}}
mem = secrets.MemoryBackend()


class Api(api_connect.ConnectApiMixin):
    def __init__(self):
        self._connect_engine = type("E", (), {"backend": mem})()


api = Api()
skills_root, bots_root = TMP / "home-skills", TMP / "bots"
install(skills_root / ".claude" / "skills", "tidy-notes", meta(1, "h1", 2))
install(skills_root / ".agents" / "skills", "old-one", meta(3, "h3", 1))
install(bots_root / "helper" / "skills", "tidy-notes", meta(1, "h1", 2))
install(bots_root / "outside" / "skills", "secret-plan", meta(8, "h8", 1))
old_roots, old_env = bots.SKILL_ROOTS, os.environ.get(bots.ROOT_ENV)
bots.SKILL_ROOTS = (str(skills_root / ".claude" / "skills"), str(skills_root / ".agents" / "skills"))
os.environ[bots.ROOT_ENV] = str(bots_root)
labels = [w for w, _ in api._team_skills_roots()]
check("roots: each AI program's folder by its name, then each bot that keeps memory (not an outside bot, not a plain tab)",
      labels == ["claude", "agents", "bot:helper"], labels)
path = api._team_skills_path()


def settle():
    t0 = time.time()
    while getattr(api, "_team_skills_busy", False) and time.time() - t0 < 10:
        time.sleep(0.05)


path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps({"items": [{"folder": "x", "state": "latest"}], "tried_at": 1}), encoding="utf-8")
r = json.loads(api.team_skills_updates(json.dumps({"look": True})))
settle()
check("switched off: nothing asked, nothing shown, and what was kept is removed", r["on"] is False and r["items"] == [] and not library.requests and not path.exists(), r)
CFG["settings"][up.FLAG] = True
r = json.loads(api.team_skills_updates(json.dumps({"look": True})))
settle()
check("on but not set up: nothing asked, nothing kept", not library.requests and not path.exists() and r["on"] is True)
mem.set("teamskills", "address", library.url)
mem.set("teamskills", "token", lib_fake.FAKE_KEY)
r = json.loads(api.team_skills_updates(json.dumps({"look": True})))
settle()
r = json.loads(api.team_skills_updates("{}"))
check("set up: it asks, and only check_updates (never get_skill or install_skill)", library.called() == ["check_updates"], library.called())
check("with the saved key, to the saved address", all(q["key"] == f"Bearer {lib_fake.FAKE_KEY}" for q in library.requests))
sent = library.sent("check_updates")
check("what it sent: the two installs, once each, three fields at most", sent == [{"installed": [{"id": 1, "contentHash": "h1", "version": 2}, {"id": 3, "contentHash": "h3", "version": 1}]}], sent)
body = json.dumps([q["body"] for q in library.requests])
check("no folder, label, bot, path or user name in anything sent", all(w not in body for w in ("tidy-notes", "old-one", "helper", "secret-plan", str(TMP), os.environ.get("USER") or "\x00")), body)
check("the page gets the copies with labels and the counts", [(x["where"], x["folder"], x["state"]) for x in r["items"]] ==
      [("claude", "tidy-notes", "update"), ("agents", "old-one", "older"), ("bot:helper", "tidy-notes", "update")]
      and r["summary"]["update"] == 2 and r["summary"]["older"] == 1 and r["checked_at"] > 0, r)
check("and no path, hash or key", str(TMP) not in json.dumps(r) and "h1" not in json.dumps(r) and lib_fake.FAKE_KEY not in json.dumps(r) and lib_fake.FAKE_KEY not in path.read_text())
n = len(library.requests)
json.loads(api.team_skills_updates(json.dumps({"look": True})))
settle()
check("the page opened again within 10 minutes: not asked again", len(library.requests) == n)
api._team_skills_next = 0.0
api._team_skills_tick(1000.0)
check("the monitor's first pass only sets the time", api._team_skills_next == 1000.0 + api_connect.FIRST_TICK_S and not getattr(api, "_team_skills_busy", False))
api._team_skills_tick(1000.0 + api_connect.FIRST_TICK_S)
settle()
check("then it looks every 10 minutes, and asks only when 6 hours have passed", api._team_skills_next == 1000.0 + api_connect.FIRST_TICK_S + api_connect.TEAM_SKILLS_TICK_S
      and len(library.requests) == n)
CFG["settings"][up.FLAG] = False
api._team_skills_tick(api._team_skills_next)
check("turned off: the monitor's next look removes what was kept", not path.exists())

CFG["settings"][up.FLAG] = True
install(skills_root / ".claude" / "skills", "a-deep", None, raw="[" * 16000)
n = len(library.requests)
json.loads(api.team_skills_updates(json.dumps({"look": True})))
settle()
r = json.loads(api.team_skills_updates("{}"))
check("app: a .skillhub.json nested too deep does not stop the check; the others are asked about and shown",
      len(library.requests) > n and path.exists() and r["summary"]["installed"] == 3, r)
path.write_text(json.dumps({"library": api._team_skills_library(), "tried_at": "soon", "checked_at": "then", "items": "nope"}), encoding="utf-8")
r = tried("page", lambda: json.loads(api.team_skills_updates(json.dumps({"look": True}))))
settle()
check("app: a state file with the wrong types answers the page, and is checked again", isinstance(r, dict) and r.get("success") is True and r["items"] == [], r)
r = json.loads(api.team_skills_updates("{}"))
check("  and then it is right again", isinstance(ts.load(path).get("tried_at"), float) and r["summary"]["installed"] == 3, r)
(skills_root / ".claude" / "skills" / "a-deep" / ts.META).unlink()
ts.forget(path)                                      # the next part starts with nothing kept, as before this part

CFG["settings"][up.FLAG] = True
real_rows = dict(library.updates)
library.updates[1] = lambda x: (CFG["settings"].__setitem__(up.FLAG, False), {"name": "Tidy notes", "status": "up_to_date"})[1]
json.loads(api.team_skills_updates(json.dumps({"look": True})))
settle()
check("turned off while it was asking: what came back is not kept", not path.exists() and library.called()[-1] == "check_updates")
library.updates = real_rows
CFG["settings"][up.FLAG] = True
json.loads(api.team_skills_updates(json.dumps({"look": True})))
settle()
check("on again: asked and kept", path.exists())
other_lib = lib_fake.Library()
other_lib.updates = {1: {"name": "Tidy notes", "status": "up_to_date"}}
mem.set("teamskills", "address", other_lib.url)
r = json.loads(api.team_skills_updates("{}"))
check("another address: the first library's answer is gone from the page and the disk", r["items"] == [] and r["checked_at"] == 0 and not path.exists(), r)
json.loads(api.team_skills_updates(json.dumps({"look": True})))
settle()
r = json.loads(api.team_skills_updates("{}"))
check("and the next look asks the new one", other_lib.called() == ["check_updates"] and r["summary"]["installed"] == 3 and r["items"][0]["state"] == "latest", r)
mem.delete("teamskills", "token")
r = json.loads(api.team_skills_updates("{}"))
check("disconnected (no key): nothing shown, nothing kept", r["items"] == [] and not path.exists(), r)
other_lib.stop()
bots.SKILL_ROOTS = old_roots
if old_env is None:
    os.environ.pop(bots.ROOT_ENV, None)
else:
    os.environ[bots.ROOT_ENV] = old_env
library.stop()

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
