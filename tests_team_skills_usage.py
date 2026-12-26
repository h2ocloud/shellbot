#!/usr/bin/env python3
"""The team skill library's usage report (team_skills_usage.py, Library.report_usage, api_connect's team_skills_usage):
off by default, and what it sends is a fixed list. A made-up library on this computer, made-up Claude Code homes and
conversation records in temporary folders, an in-memory key store.

  1. the switch: off until the Connect page's button; kept in the key store (config.json cannot turn it on); a code that
     is random, never a host name; off, another library or none takes everything away
  2. counting: only the Skill tool, a SKILL.md read and a /command, only skills from the library, once a conversation a
     day, the person's own date, only what was written after it was turned on, a broken or too long line skipped
  3. what is sent: schema, machine and rows of exactly these keys; no content, path, key, address, host, user,
     conversation or bot, nothing about other skills; one row per install and day
  4. the library's answers: accepted, quiet, rejected, its daily limit, an error answer, down, a key it refuses, an
     answer it cannot read, 200 rows a time
  5. one pass: off reads nothing and sends nothing; turned off or pointed elsewhere while it runs keeps nothing; a new
     code starts again and does not send the old counts twice
  6. the app: the page's buttons, the pass after the update check, switched off or disconnected turns it off

Run: .venv/bin/python tests_team_skills_usage.py
"""
import getpass
import hashlib
import json
import os
import socket
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
os.environ.setdefault("SHELLFRAME_TESTS", "1")
os.environ["TZ"] = "Asia/Taipei"
time.tzset()
sys.modules.setdefault("webview", MagicMock())
import _teamskills_fake as lib_fake  # noqa: E402
import team_skills as ts  # noqa: E402
import team_skills_usage as tu  # noqa: E402
import teamskills_upstream as up  # noqa: E402
from connectors import secrets  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:600]}")


def tried(what, fn):
    try:
        return fn()
    except Exception as e:                                   # a test that would stop here fails instead
        return f"{what} raised {type(e).__name__}: {e}"


TMP = Path(tempfile.mkdtemp(prefix="team-skills-usage-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
H1, H2, H3 = "a" * 64, "b" * 64, "c" * 64
SECRET_WORDS = "PRIVATE-CONVERSATION-WORDS-7731"
# this computer's own names, when they are long enough not to turn up by chance in hex or in a model id
REAL_NAMES = [n for n in (socket.gethostname().split(".")[0], getpass.getuser())
              if len(n) >= 6 and not set(n.lower()) <= set("0123456789abcdef-_") and n.lower() not in "claude-code claude-opus-5-5"]


def install(root: Path, folder: str, sid, digest, version=1, raw=None) -> Path:
    d = root / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text("---\nname: x\n---\n", encoding="utf-8")
    if sid is not None or raw is not None:
        meta = {"source": "team", "id": sid, "name": folder, "contentHash": digest, "url": "https://lib.example/s/1"}
        if version is not None:
            meta["version"] = version
        (d / ts.META).write_text(raw if raw is not None else json.dumps(meta), encoding="utf-8")
    return d


def at(d: date, h, mi=0) -> float:
    return datetime(d.year, d.month, d.day, h, mi).timestamp()      # Taipei time (TZ above)


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def skill_line(t, sid, name, model="claude-opus-5-5", kind="assistant") -> str:
    return json.dumps({"parentUuid": None, "type": kind, "timestamp": iso(t), "sessionId": sid, "cwd": str(TMP / "work"),
                       "message": {"role": "assistant", "model": model, "content": [
                           {"type": "text", "text": f"I will use it. {SECRET_WORDS}"},
                           {"type": "tool_use", "id": "toolu_1", "name": "Skill", "input": {"skill": name, "args": SECRET_WORDS}}]}},
                      separators=(",", ":"))


def read_line(t, sid, path, model="claude-sonnet-5-6") -> str:
    return json.dumps({"type": "assistant", "timestamp": iso(t), "sessionId": sid, "message": {"model": model, "content": [
        {"type": "tool_use", "id": "toolu_2", "name": "Read", "input": {"file_path": str(path)}}]}}, separators=(",", ":"))


def command_line(t, sid, name) -> str:
    return json.dumps({"type": "user", "timestamp": iso(t), "sessionId": sid, "message": {"role": "user",
                       "content": f"<command-name>/{name}</command-name>\n<command-message>{name}</command-message>\n<command-args>{SECRET_WORDS}</command-args>"}},
                      separators=(",", ":"))


def write(path: Path, *lines, end="\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + end)


def counts(ledger) -> dict:
    """{(skill id, day, model): uses}"""
    out = {}
    for k, v in ledger["counts"].items():
        x = json.loads(k)
        out[(x[0], x[3], x[5])] = out.get((x[0], x[3], x[5]), 0) + len(v)
    return out


# --- a made-up computer ------------------------------------------------------------------------------------------------
HOME = TMP / "home" / ".claude"                              # ~/.claude
PROFILE = TMP / "profiles" / "claude-b"                      # an account folder: no skills folder of its own
SKILLS = HOME / "skills"
AGENTS = TMP / "home" / ".agents" / "skills"
BOT = TMP / "bots" / "helper" / "skills"
install(SKILLS, "tidy-notes", 1, H1, 2)
install(AGENTS, "tidy-notes", 1, H1, 2)                      # the same install in a second place
install(BOT, "bot-only", 5, H2, None)
install(SKILLS, "plain-skill", None, None)                   # not from the library
install(SKILLS, "short-hash", 9, "abc", 1)                   # a hash the library would turn away
install(SKILLS, "deep", None, None, raw="[" * 100000 + "]" * 100000)
ROOTS = [("claude", SKILLS), ("agents", AGENTS), ("bot:helper", BOT)]
HOMES = [HOME, PROFILE]
REC = HOME / "projects" / "-work-proj" / "s1.jsonl"
D0 = date.today() - timedelta(days=6)                      # in the past: the records' own times are now
D1 = D0 + timedelta(days=1)
NOW = at(D0, 12)

print("1. the switch")
mem = secrets.MemoryBackend()
store = secrets.SecretStore(up.SERVICE, mem)
LEDGER = TMP / "state" / "team_skills_usage.json"
check("off by default: nothing in the key store means off", tu.consent(store) == {})
check("the module never reads config.json: there is no setting to flip", "config" not in Path(tu.__file__).read_text().split('"""', 2)[2].lower()
      and "load_config" not in Path(tu.__file__).read_text())
for bad, why in [({"machine": "Office-MacBook-Pro", "since": NOW, "library": "0" * 16}, "a host name as the code"),
                 ({"machine": "m_" + "0" * 16, "since": True, "library": "0" * 16}, "a since that is not a time"),
                 ({"machine": "m_" + "0" * 16, "since": NOW, "library": ""}, "no library"),
                 ({"machine": "m_" + "0" * 15 + "G", "since": NOW, "library": "0" * 16}, "a code of the wrong shape")]:
    mem.set(up.SERVICE, tu.KEY, json.dumps(bad))
    check(f"a key store entry with {why} is off", tu.consent(store) == {})
mem.set(up.SERVICE, tu.KEY, "[" * 100000 + "]" * 100000)
check("a key store entry nested too deep is off, without stopping", tried("consent", lambda: tu.consent(store)) == {})
mem.items.clear()


class Locked:
    def get(self, name):
        raise OSError("the key store is locked")

    def delete(self, name):
        raise OSError("the key store is locked")


check("a key store that cannot be read is not 'off': nothing changes", tu.consent(Locked()) is None)
try:
    tu.turn_on(store, LEDGER, HOMES, "")
    check("it is not turned on without a library", False)
except ValueError:
    check("it is not turned on without a library", tu.consent(store) == {} and not LEDGER.exists())
write(REC, skill_line(NOW - 3600, "sess-before", "tidy-notes"))   # written before it is turned on
c = tu.turn_on(store, LEDGER, HOMES, "f" * 16, now=NOW)
check("on: a random code m_ and 16 hex digits, the time, the library", tu.MACHINE_RE.match(c["machine"]) and c["since"] == NOW and c["library"] == "f" * 16, c)
check("  kept in the key store under 'usage'", json.loads(mem.get(up.SERVICE, "usage")) == c)
check("  the code has nothing of this computer's names in it", not [n for n in REAL_NAMES if n.lower() in c["machine"]], REAL_NAMES)
c2 = tu.turn_on(secrets.SecretStore(up.SERVICE, secrets.MemoryBackend()), TMP / "other.json", HOMES, "f" * 16, now=NOW)
check("  each time a different code", c2["machine"] != c["machine"])
led = tu.load(LEDGER, c["machine"])
check("  reading starts at each record's present end", led["files"].get(tu._fkey(str(REC)), [0, -1])[1] == REC.stat().st_size, led["files"])
tu.count(led, HOMES, ROOTS, c["since"], NOW + 60)
check("  so what was written before it was turned on is never counted", counts(led) == {}, counts(led))
check("off: the key store entry and the kept file go", tu.turn_off(store, LEDGER) and tu.consent(store) == {} and not LEDGER.exists())
check("off when the key store will not let go says so", tu.turn_off(Locked(), LEDGER) is False)

print("2. counting")
REC.unlink()
c = tu.turn_on(store, LEDGER, HOMES, "f" * 16, now=NOW)
led = tu.load(LEDGER, c["machine"])
t1 = NOW + 600
write(REC, skill_line(t1, "sess-1", "tidy-notes"),
      skill_line(t1 + 10, "sess-1", "tidy-notes"),
      skill_line(t1 + 20, "sess-2", "tidy-notes"),
      json.dumps({"type": "api-request-blob", "timestamp": iso(t1), "sessionId": "sess-3", "message": {"role": "assistant", "content": [
          {"type": "tool_use", "name": "Skill", "input": {"skill": "tidy-notes"}}]}}, separators=(",", ":")),
      skill_line(t1, "sess-4", "plain-skill"),
      skill_line(t1, "sess-4", "short-hash"),
      skill_line(t1, "sess-4", "../../.agents/skills/tidy-notes"),     # leads to a real copy: still not looked up
      skill_line(t1, "sess-4", "plugin:tidy-notes"),
      read_line(t1, "sess-5", BOT / "bot-only" / "SKILL.md"),
      json.dumps({"type": "assistant", "timestamp": iso(t1), "sessionId": "sess-5b", "message": {"model": "claude-sonnet-5-6", "content": [
          {"type": "tool_use", "id": "a", "name": "Read", "input": {"file_path": str(SKILLS / "plain-skill" / "SKILL.md")}},
          {"type": "tool_use", "id": "b", "name": "Read", "input": {"file_path": str(BOT / "bot-only" / "notes.md")}}]}}, separators=(",", ":")),
      read_line(t1, "sess-6", AGENTS / "tidy-notes" / "SKILL.md"),
      command_line(t1, "sess-7", "tidy-notes"),
      skill_line(t1, "sess-8", "tidy-notes", model="<synthetic>"),
      skill_line(t1, "sess-9", "tidy-notes", model="Claude-Opus-5-5"),
      skill_line(t1, "sess-x", "tidy-notes")[:-5],
      '{"type":"assistant","name":"Skill","x":' + "[" * 100000 + "]" * 100000 + "}",
      skill_line(t1, "sess-10", "tidy-notes"))
write(PROFILE / "projects" / "-p" / "p1.jsonl", skill_line(t1, "sess-p", "tidy-notes"))   # its own home has no such skill
write(REC.parent / "s1" / "subagents" / "agent-1.jsonl", skill_line(t1, "sess-1", "tidy-notes"))
write(REC.parent / "late.jsonl", skill_line(NOW - 3600, "sess-early", "tidy-notes"))   # a new record, with a use from before it was on
got = tried("count", lambda: tu.count(led, HOMES, ROOTS, c["since"], t1 + 60))
day = D0.isoformat()
seen = counts(led)
check("a line too deeply nested or cut short is skipped, the rest is counted", got is None, got)
check("the Skill tool: once a conversation a day (sess-1 twice, a subagent of sess-1, sess-2, sess-10, sess-6's read)",
      seen.get((1, day, "claude-opus-5-5")) == 4, seen)
check("a copy of the call in an api-request-blob line is not a use",
      not any(hashlib.sha256(b"sess-3").hexdigest()[:12] in v for v in led["counts"].values()))
check("a use from before it was turned on, in a record that is new since, is not counted",
      not any(hashlib.sha256(b"sess-early").hexdigest()[:12] in v for v in led["counts"].values()))
check("a skill not from the library, or with a hash it would turn away, is not counted", all(k[0] == 1 or k[0] == 5 for k in seen), seen)
check("a name that is not a plain folder name (../, plugin:) is not looked up", seen.get((1, day, "claude-opus-5-5")) == 4, seen)
check("a bot's own skill read as SKILL.md counts; another file in it does not", seen.get((5, day, "claude-sonnet-5-6")) == 1, seen)
check("a /command the person typed is not counted: the person's own lines are never read",
      seen.get((1, day, "")) == 1 and not any(hashlib.sha256(b"sess-7").hexdigest()[:12] in v for v in led["counts"].values()), seen)
check("a model that is not an id (<synthetic>) is left out; one in capitals is taken in small letters",
      (1, day, "<synthetic>") not in seen and seen.get((1, day, "claude-opus-5-5")) == 4, seen)
check("a name from an account folder is that folder's skill: it has none, so nothing", not any(k[0] == 1 and k[2] == "x" for k in seen))
tu.count(led, HOMES, ROOTS, c["since"], t1 + 120)
check("read again: nothing counted twice", counts(led) == seen, counts(led))
write(REC.parent / "models.jsonl", skill_line(t1 + 5, "sess-m", "tidy-notes", model="claude-haiku-5-5"),
      read_line(t1 + 6, "sess-m", AGENTS / "tidy-notes" / "SKILL.md"), skill_line(t1 + 7, "sess-2", "tidy-notes", model="claude-haiku-5-5"))
tu.count(led, HOMES, ROOTS, c["since"], t1 + 130)
after = counts(led)
check("once a conversation a day whatever the model: a conversation on two models is one, with the first model",
      after.get((1, day, "claude-haiku-5-5")) == 1 and after.get((1, day, "claude-sonnet-5-6")) == seen.get((1, day, "claude-sonnet-5-6"))
      and after.get((1, day, "claude-opus-5-5")) == seen.get((1, day, "claude-opus-5-5")), after)
seen = after
write(REC, skill_line(t1 + 30, "sess-11", "tidy-notes"), end="")      # still being written: no newline yet
tu.count(led, HOMES, ROOTS, c["since"], t1 + 180)
check("a line still being written waits", counts(led).get((1, day, "claude-opus-5-5")) == 4, counts(led))
write(REC, "", end="")
with open(REC, "a", encoding="utf-8") as f:
    f.write("\n")
tu.count(led, HOMES, ROOTS, c["since"], t1 + 240)
check("  and is counted once it is whole", counts(led).get((1, day, "claude-opus-5-5")) == 5, counts(led))
old_max = tu.LINE_MAX
tu.LINE_MAX = 4096
write(REC, "A" * 4096 + skill_line(t1 + 40, "sess-12", "tidy-notes"), skill_line(t1 + 50, "sess-13", "tidy-notes"))   # its end looks like a record
tu.count(led, HOMES, ROOTS, c["since"], t1 + 300)
tu.LINE_MAX = old_max
check("a line longer than the limit is skipped to its end; the next is counted", counts(led).get((1, day, "claude-opus-5-5")) == 6, counts(led))
moved = REC.with_name("s1.moved")
REC.rename(moved)
REC.write_bytes(moved.read_bytes().replace(b'"sess-13"', b'"sess-14"'))   # another record, the same size
moved.unlink()
tu.count(led, HOMES, ROOTS, c["since"], t1 + 360)
check("another record under the same name (same size) is read from its start; nothing counts twice (only sess-14 is new)",
      counts(led).get((1, day, "claude-opus-5-5")) == 7, counts(led))
night = TMP / "home" / ".claude" / "projects" / "-night" / "n.jsonl"
write(night, skill_line(at(D0, 23, 59), "sess-n1", "tidy-notes"), skill_line(at(D1, 0, 1), "sess-n2", "tidy-notes"))
tu.count(led, HOMES, ROOTS, c["since"], at(D1, 0, 5))
seen = counts(led)
check("the person's own date: 23:59 is that day, 00:01 the next (not the UTC date)",
      seen.get((1, D0.isoformat(), "claude-opus-5-5")) == 8 and seen.get((1, D1.isoformat(), "claude-opus-5-5")) == 1, seen)
odd = TMP / "home" / ".claude" / "projects" / "-odd" / "odd.jsonl"
far = json.loads(skill_line(t1, "sess-far", "tidy-notes"))
lines = []
for i, when in enumerate(("9999-12-31T23:59:59Z", "0001-01-01T00:00:00Z", "9999-12-31T23:59:59-23:59", "2030-01-01T00:00:00Z")):
    lines.append(json.dumps({**far, "timestamp": when, "sessionId": f"sess-far{i}"}))
write(odd, *lines, skill_line(at(D1, 0, 2), "sess-after-odd", "tidy-notes"))
before_odd = counts(led)
try:
    tu.count(led, HOMES, ROOTS, c["since"], at(D1, 0, 6))
    odd_err = None
except Exception as e:
    odd_err = repr(e)
after_odd = counts(led)
check("record times out of range (year 9999, year 1, a day still to come) are skipped; the pass goes on to the next line",
      odd_err is None and after_odd.get((1, D1.isoformat(), "claude-opus-5-5")) == 2
      and not [k for k in after_odd if k[1] > D1.isoformat()] and {k: v for k, v in after_odd.items() if k[1] != D1.isoformat()} == {k: v for k, v in before_odd.items() if k[1] != D1.isoformat()},
      odd_err or after_odd)
badpath = TMP / "home" / ".claude" / "projects" / "-badpath" / "b.jsonl"
write(badpath, read_line(at(D1, 0, 3), "sess-nul", "~\x00/x/SKILL.md"), read_line(at(D1, 0, 3), "sess-sur", "~\ud800/x/SKILL.md"),
      skill_line(at(D1, 0, 4), "sess-after-bad", "tidy-notes"))
bad_err = tried("count", lambda: tu.count(led, HOMES, ROOTS, c["since"], at(D1, 0, 7)))
check("a Read of a path no system can hold (~ with a NUL, ~ with a lone surrogate) is passed over: the pass goes on to the next line",
      bad_err is None and counts(led).get((1, D1.isoformat(), "claude-opus-5-5")) == 3, bad_err or counts(led))
check("  and reading starts after it next time (it does not stop every pass from then on)",
      led["files"].get(tu._fkey(str(badpath)), [0, -1])[1] == badpath.stat().st_size and tried("count again", lambda: tu.count(led, HOMES, ROOTS, c["since"], at(D1, 0, 8))) is None,
      led["files"].get(tu._fkey(str(badpath))))
spaced = json.dumps(json.loads(skill_line(t1, "sess-s", "tidy-notes"))).encode()
cap = tu._empty("m_" + "3" * 16)
tally = tu._Tally(cap["counts"])
copy = {"id": 42, "contentHash": H3}
for i in range(7):
    tally.add(copy, day, f"model-{i}", f"who{i:09d}")
tally.add(copy, day, "model-0", "who000000000")
models = sorted(json.loads(k)[5] for k in cap["counts"])
check("at most 4 models a skill a day: the rest go in a row without a model, and still count once each",
      models == ["", "model-0", "model-1", "model-2", "model-3"] and sum(len(v) for v in cap["counts"].values()) == 7, cap["counts"])
old_keys = tu.KEYS_MAX
tu.KEYS_MAX = len(cap["counts"]) + 1
for i in range(5):
    tally.add({"id": 43 + i, "contentHash": H3}, day, "", f"new{i:09d}")
tu.KEYS_MAX = old_keys
check("at most KEYS_MAX rows are kept", len(cap["counts"]) == 6, len(cap["counts"]))
check("a record written with spaces after the colons is read the same", (tu.uses_in(spaced) or [None])[0] == [("name", "tidy-notes")])
check("a line without the words is not parsed at all", tu.uses_in(b'{"type":"assistant","message":' + b"[" * 100000) is None)
tu.save(LEDGER, led)
kept = LEDGER.read_text()
check("what is kept has no path, conversation id, skill name or conversation words",
      not any(w in kept for w in (str(TMP), "sess-1", "tidy-notes", "bot-only", SECRET_WORDS, "s1.jsonl")), kept[:300])
led2 = tu.load(LEDGER, c["machine"])
check("what is kept reads back the same", counts(led2) == counts(led) and led2["files"] == led["files"])
check("kept for another code: a fresh start", tu.load(LEDGER, "m_" + "1" * 16)["counts"] == {})
LEDGER.write_text(json.dumps({"machine": c["machine"], "files": {"x": "y"}, "counts": {"not a key": ["z"], json.dumps([1, H1, None, day, "claude-code", "", ""], separators=(",", ":")): "abc"},
                              "sent": [], "rejected": {"k": True}, "paused": 5, "error": "LIBRARY WORDS", "sent_at": "now"}))
bad = tried("load", lambda: tu.load(LEDGER, c["machine"]))
check("a kept file with the wrong types is taken as none, without stopping",
      isinstance(bad, dict) and bad["files"] == {} and bad["counts"] == {} and bad["sent"] == {} and bad["error"] == "" and bad["paused"] == "" and bad["sent_at"] == 0.0, bad)
LEDGER.write_text(json.dumps({"machine": c["machine"], "files": {"0123456789abcdef": [1, 2, 10 ** 400], "fedcba9876543210": [1, 2, 3]},
                              "sent_at": 10 ** 400, "counted_at": float("inf")}))
bad = tried("load", lambda: tu.load(LEDGER, c["machine"]))
check("a kept file with times out of range (a 400-digit number, not finite) is taken as none, without stopping",
      isinstance(bad, dict) and bad["sent_at"] == 0.0 and bad["counted_at"] == 0.0 and list(bad["files"]) == ["fedcba9876543210"], bad)
LEDGER.write_text("[" * 100000 + "]" * 100000)
check("a kept file nested too deep is taken as none", tried("load", lambda: tu.load(LEDGER, c["machine"]))["counts"] == {})
tu.save(LEDGER, led)
old = {k: v for k, v in led["counts"].items()}
led["counts"][json.dumps([1, H1, 2, (D0 - timedelta(days=20)).isoformat(), "claude-code", "", ""], separators=(",", ":"))] = {"aaaaaaaaaaaa"}
tu.prune(led, at(D1, 1))
check("days the library would no longer take are dropped", led["counts"] == old, sorted(led["counts"]))
none = tu.load(TMP / "no.json", "m_" + "2" * 16)
tu.count(none, HOMES, [("claude", TMP / "empty")], NOW, t1 + 400)
long_ago = TMP / "home" / ".claude" / "projects" / "-old" / "old.jsonl"
write(long_ago, skill_line(time.time() - 20 * 86400, "sess-old", "tidy-notes"))
os.utime(long_ago, (time.time() - 20 * 86400, time.time() - 20 * 86400))
on_long = tu._empty("m_" + "4" * 16)
opened = []
real_open = open


def spy_open(p, *a, **k):
    opened.append(str(p))
    return real_open(p, *a, **k)


tu.open = spy_open
for _ in range(2):
    tu.count(on_long, HOMES, ROOTS, time.time() - 30 * 86400, time.time())
del tu.open
check("on for a month: a record last written 20 days ago is not read again pass after pass", str(long_ago) not in opened
      and tu._fkey(str(long_ago)) not in on_long["files"], [o for o in opened if "old" in o])
check("nothing from the library installed: records are not read, only where they end is noted",
      none["counts"] == {} and none["files"].get(tu._fkey(str(REC)), [0, 0])[1] == REC.stat().st_size)

print("3. what is sent")
library = lib_fake.Library()
lib = up.Library(library.url, lib_fake.FAKE_KEY)
LEDGER.unlink()
REC.unlink()
mem.items.clear()
c = tu.turn_on(store, LEDGER, HOMES, "f" * 16, now=NOW)
write(REC, skill_line(t1, "sess-1", "tidy-notes"), read_line(t1, "sess-2", AGENTS / "tidy-notes" / "SKILL.md"),
      read_line(t1, "sess-3", BOT / "bot-only" / "SKILL.md"), command_line(t1, "sess-4", "tidy-notes"),
      skill_line(t1, "sess-5", "plain-skill"))
r = tu.run(LEDGER, store, lib.report_usage, ROOTS, HOMES, "f" * 16, now=t1 + 60)
sent = library.sent("report_usage")
check("one report", len(sent) == 1 and r["on"] is True, (sent, r))
body = sent[0] if sent else {}
check("it carries schema, machine and rows, nothing else", set(body) == {"schema", "machine", "rows"} and body.get("schema") == 1
      and body.get("machine") == c["machine"], body)
rows = body.get("rows") or []
check("each row only skill, contentHash, version, date, client, model, uses", rows and all(set(x) <= set(tu.ROW_KEYS) for x in rows), rows)
check("one row per install, day and model: the same install found in two places is one row",
      sorted((x["skill"], x.get("model", ""), x["uses"]) for x in rows) == [(1, "claude-opus-5-5", 1), (1, "claude-sonnet-5-6", 1), (5, "claude-sonnet-5-6", 1)], rows)
check("the library's own id and hash, the version only when there is one, client claude-code, the person's date",
      all(x["contentHash"] in (H1, H2) and x["client"] == "claude-code" and x["date"] == day for x in rows)
      and all(x.get("version") == 2 for x in rows if x["skill"] == 1) and all("version" not in x for x in rows if x["skill"] == 5), rows)
wire = json.dumps([r["body"] for r in library.requests], ensure_ascii=False)
bad_words = [w for w in (str(TMP), str(Path.home()), "tidy-notes", "bot-only", "plain-skill", "helper", SECRET_WORDS, "sess-1",
                         lib_fake.FAKE_KEY, library.url, "127.0.0.1", "SKILL.md", ".jsonl", *REAL_NAMES) if w and w in wire]
check("nothing else on the wire: no path, home, skill or bot name, conversation, key, address, host or user", not bad_words, bad_words)
check("only report_usage is asked from here (never get_skill or install_skill)", library.called() == ["report_usage"], library.called())
r = tu.run(LEDGER, store, lib.report_usage, ROOTS, HOMES, "f" * 16, now=t1 + 120)
check("nothing new: nothing sent again", len(library.sent("report_usage")) == 1 and r["waiting"] == 0, r)
write(REC, skill_line(t1 + 30, "sess-6", "tidy-notes"))
tu.run(LEDGER, store, lib.report_usage, ROOTS, HOMES, "f" * 16, now=t1 + 180)
again = library.sent("report_usage")
check("a new use: only that row, with the day's total (not the increase)",
      len(again) == 2 and again[1]["rows"] == [{"skill": 1, "contentHash": H1, "version": 2, "date": day, "client": "claude-code", "model": "claude-opus-5-5", "uses": 2}], again[-1:])
check("payload() refuses a code of the wrong shape", str(tried("payload", lambda: tu.payload("Office-MacBook", []))).startswith("payload raised ValueError"))
check("payload() drops a key a row should not have", tu.payload(c["machine"], [{"skill": 1, "contentHash": H1, "date": day, "client": "claude-code", "uses": 1,
                                                                                 "bot": "helper", "path": "/x", "name": "tidy-notes"}])["rows"]
      == [{"skill": 1, "contentHash": H1, "date": day, "client": "claude-code", "uses": 1, "bot": "helper"}])

print("4. the library's answers")


def ledger_with(n, machine=c["machine"]):
    led = tu._empty(machine)
    for i in range(n):
        led["counts"][json.dumps([100 + i, H3, None, day, "claude-code", "", ""], separators=(",", ":"))] = {"aaaaaaaaaaa" + str(i % 10)}
    return led


asked = []


def ask_with(answer):
    def ask(p):
        asked.append(p)
        if isinstance(answer, Exception):
            raise answer
        return answer(p) if callable(answer) else answer
    return ask


led = ledger_with(3)
tu.send(ask_with({"accepted": 2, "rejected": [], "quiet": [0]}), led, c["machine"], t1)
check("accepted and quiet are both told", len(led["sent"]) == 3 and not tu.due(led) and led["sent_at"] == t1 and led["error"] == "")
led = ledger_with(3)
tu.send(ask_with({"accepted": 2, "rejected": [{"index": 1, "reason": "LIBRARY WORDS"}]}), led, c["machine"], t1)
check("a turned away row is not sent again while its count stays", len(led["sent"]) == 2 and len(led["rejected"]) == 1 and not tu.due(led))
check("  and the library's words are not kept", "LIBRARY WORDS" not in json.dumps(led, default=list))
k1 = sorted(led["counts"])[1]
led["counts"][k1].add("bbbbbbbbbbbb")
check("  it goes again when its count changes", [k for k, _r in tu.due(led)] == [k1])
led = ledger_with(3)
asked.clear()
tu.send(ask_with({"accepted": 1, "rejected": [], "status": 429, "limited": [1, 2]}), led, c["machine"], t1)
check("the daily limit: those rows wait, and nothing more goes today", len(led["sent"]) == 1 and len(tu.due(led)) == 2 and led["paused"] == day)
tu.send(ask_with({"accepted": 2, "rejected": []}), led, c["machine"], t1 + 60)
check("  not even a minute later", len(asked) == 1)
tu.prune(led, at(D1, 9))
tu.send(ask_with({"accepted": 2, "rejected": []}), led, c["machine"], at(D1, 9))
check("  the next day they go", len(asked) == 2 and not tu.due(led) and led["paused"] == "")
led = ledger_with(2)
tu.send(ask_with({"accepted": 0, "rejected": [], "status": 429}), led, c["machine"], t1)
check("the limit with no rows named: none counts as told", led["sent"] == {} and led["paused"] == day)
led = ledger_with(2)
asked.clear()
tu.send(ask_with(up.UpstreamError("rpc", "not on")), led, c["machine"], t1)
check("an error answer (e.g. not taken there yet): shown as refused, counts kept, tried again tomorrow",
      led["error"] == "refused" and led["paused"] == day and len(tu.due(led)) == 2)
tu.send(ask_with({"accepted": 2, "rejected": []}), led, c["machine"], t1 + 600)
check("  not again today", len(asked) == 1)
led = ledger_with(2)
tu.send(ask_with(up.UpstreamError("network", "down")), led, c["machine"], t1)
check("down: counts kept, no pause (the next pass tries)", led["error"] == "network" and led["paused"] == "" and len(tu.due(led)) == 2)
led = ledger_with(2)
tu.send(ask_with(up.UpstreamError("auth", "bad key")), led, c["machine"], t1)
check("a key it refuses: shown, counts kept", led["error"] == "auth" and len(tu.due(led)) == 2)
for weird in ({"rejected": []}, {"accepted": True, "rejected": []}, {"accepted": 1, "rejected": "all"}, ["accepted"]):
    led = ledger_with(2)
    tu.send(ask_with(weird), led, c["machine"], t1)
    check(f"an answer it cannot read ({json.dumps(weird)}): nothing counts as told", led["sent"] == {} and led["error"] == "protocol" and len(tu.due(led)) == 2)
led = ledger_with(250)
asked.clear()
tu.send(ask_with(lambda p: {"accepted": len(p["rows"]), "rejected": []}), led, c["machine"], t1)
check("200 rows a time", [len(p["rows"]) for p in asked] == [200, 50] and not tu.due(led), [len(p["rows"]) for p in asked])
led = ledger_with(2)
asked.clear()
tu.send(ask_with({"accepted": 2, "rejected": []}), led, c["machine"], t1, still_on=lambda: False)
check("turned off before it asks: nothing is sent", not asked and led["sent"] == {})
library.usage = lambda a: None
led = ledger_with(1)
tu.send(lib.report_usage, led, c["machine"], t1)
check("the real door: an error answer from the library is 'refused'", led["error"] == "refused")
library.usage = lambda a: {"accepted": 0, "rejected": [], "status": 429, "limited": [0], "message": "LIBRARY WORDS"}
led = ledger_with(1)
tu.send(lib.report_usage, led, c["machine"], t1)
check("the real door: the limit comes in the answer, not as an HTTP status", led["paused"] == day and led["error"] == "" and led["sent"] == {})
library.usage = None

print("5. one pass")
LEDGER.unlink()
mem.items.clear()
opened.clear()
tu.open = spy_open
library.requests.clear()
LEDGER.write_text("{}")                                      # something left from before
r = tu.run(LEDGER, store, lib.report_usage, ROOTS, HOMES, "f" * 16, now=t1 + 900)
check("off: nothing read, nothing sent, nothing kept, no code made",
      r == {"on": False} and not [p for p in opened if p.endswith(".jsonl")] and not library.requests and not LEDGER.exists() and tu.consent(store) == {}, (r, opened))
del tu.open
LEDGER.write_text("{}")
r = tu.run(LEDGER, Locked(), lib.report_usage, ROOTS, HOMES, "f" * 16, now=t1 + 900)
check("a key store that cannot be read: nothing changes", r == {"on": None} and LEDGER.exists() and not library.requests)
LEDGER.unlink()
c = tu.turn_on(store, LEDGER, HOMES, "f" * 16, now=NOW)
write(REC, skill_line(t1 + 1000, "sess-20", "tidy-notes"))
r = tu.run(LEDGER, store, lib.report_usage, ROOTS, HOMES, "e" * 16, now=t1 + 1100)
check("another library than the one it was turned on for: turned off, nothing sent, nothing kept",
      r == {"on": False} and tu.consent(store) == {} and not LEDGER.exists() and not library.requests)
c = tu.turn_on(store, LEDGER, HOMES, "f" * 16, now=NOW)
r = tu.run(LEDGER, store, lib.report_usage, ROOTS, HOMES, "", now=t1 + 1100)
check("no library any more: the same", r == {"on": False} and tu.consent(store) == {} and not LEDGER.exists())
c = tu.turn_on(store, LEDGER, HOMES, "f" * 16, now=t1 + 1050)
write(REC, skill_line(t1 + 1200, "sess-21", "tidy-notes"))
r = tu.run(LEDGER, store, lib.report_usage, ROOTS, HOMES, "f" * 16, now=t1 + 1300, still_on=lambda: False)
check("switched off while it ran: nothing sent, nothing kept", r == {"on": False} and not LEDGER.exists() and not library.requests)
c = tu.turn_on(store, LEDGER, HOMES, "f" * 16, now=t1 + 1050)
LEDGER.unlink()
check("on, but what it counts with was removed: the page shows it off", tu.consent(store) and tu.look(LEDGER, store, "f" * 16)["on"] is False)
r = tu.run(LEDGER, store, lib.report_usage, ROOTS, HOMES, "f" * 16, now=t1 + 1300)
check("  and the next pass turns it off (turning on writes it first), nothing sent",
      r == {"on": False} and tu.consent(store) == {} and not library.requests)
c = tu.turn_on(store, LEDGER, HOMES, "f" * 16, now=t1 + 1050)
write(REC, skill_line(t1 + 1400, "sess-22", "tidy-notes"))
r = tu.run(LEDGER, store, None, ROOTS, HOMES, "f" * 16, now=t1 + 1500)
check("counting without asking (the update check did not get through): counts wait", r["on"] and r["waiting"] == 1 and not library.requests, r)
first_code = c["machine"]
tu.turn_off(store, LEDGER)
c = tu.turn_on(store, LEDGER, HOMES, "f" * 16, now=t1 + 1600)
r = tu.run(LEDGER, store, lib.report_usage, ROOTS, HOMES, "f" * 16, now=t1 + 1700)
check("a new code starts again: the counts from before it are not sent under it",
      c["machine"] != first_code and r["waiting"] == 0 and not library.sent("report_usage"), (r, library.sent("report_usage")))
check("look() reads no record and shows what would go next", tu.look(LEDGER, store, "f" * 16)["on"] is True
      and tu.look(LEDGER, store, "e" * 16) == {"on": False} and tu.look(LEDGER, Locked(), "f" * 16) == {"on": None})

print("6. the app")
import api_host  # noqa: E402

CFG = {"settings": {}, "agent_roster": {"helper": {"bot": {}}}}
CONF = TMP / "config"
api_host.bind({"load_config": lambda: CFG, "CONFIG_DIR": CONF})
import api_connect  # noqa: E402
import api_status  # noqa: E402
import bots  # noqa: E402

class Recording(secrets.MemoryBackend):
    def __init__(self):
        super().__init__()
        self.calls = []

    def get(self, account, name):
        self.calls.append(("get", name))
        return super().get(account, name)

    def set(self, account, name, value):
        self.calls.append(("set", name))
        return super().set(account, name, value)

    def delete(self, account, name):
        self.calls.append(("delete", name))
        return super().delete(account, name)


app_mem = Recording()


class Tab:
    def __init__(self, csid=""):
        self.session_id, self.alive = csid, True


TAB_BOT = {"s1": "helper"}                                   # what the bot binding says (api_bots._bots_role_of)


class Api(api_status.StatusApiMixin, api_connect.ConnectApiMixin):
    def __init__(self):
        self._connect_engine = type("E", (), {"backend": app_mem})()
        self.sessions, self._hook_events = {}, {}

    def _team_skills_homes(self):
        return HOMES

    def _bots_role_of(self, sid, cfg=None):
        return TAB_BOT.get(sid, "")

    def _persist_session_manifest(self):
        pass


api = Api()
bots.SKILL_ROOTS = (str(SKILLS), str(AGENTS))
os.environ[bots.ROOT_ENV] = str(TMP / "bots")
ustore = secrets.SecretStore(up.SERVICE, app_mem)
upath = api._team_skills_usage_path()
check("kept next to the update check's file", upath == CONF / "team_skills_usage.json")


def settle():
    t0 = time.time()
    while (getattr(api, "_team_skills_busy", False) or getattr(api, "_team_skills_usage_busy", False)) and time.time() - t0 < 10:
        time.sleep(0.05)


def ui(do=None):
    return json.loads(api.team_skills_usage(json.dumps({"do": do} if do else {})))


api._team_skills_kick()
api._team_skills_kick()
check("a computer that never turned it on (library switched off, never connected): the key store is not touched",
      app_mem.calls == [] and not upath.exists(), app_mem.calls)
r = ui()
check("the page: off, not connected", r["on"] is False and r["connected"] is False, r)
check("  and showing the page did not ask the key store", app_mem.calls == [], app_mem.calls)
r = ui("on")
check("its button with the library switched off: refused, nothing kept", not r["success"] and r["code"] == "not_connected" and tu.consent(ustore) == {} and not upath.exists(), r)
CFG["settings"][up.FLAG] = True
app_mem.set(up.SERVICE, "address", library.url)
app_mem.set(up.SERVICE, "token", lib_fake.FAKE_KEY)
before = json.dumps(CFG, sort_keys=True)
library.requests.clear()
r = ui()
check("connected: off until pressed", r["on"] is False and r["connected"] is True and tu.consent(ustore) == {}, r)
r = ui("on")
cc = tu.consent(ustore)
check("pressed: on, in the key store, for this library", r["success"] and r["on"] is True and cc and cc["library"] == ts.fingerprint(library.url), r)
check("  config.json is not touched", json.dumps(CFG, sort_keys=True) == before)
check("  the code is shown, nothing is waiting yet", r.get("machine") == cc["machine"] and r.get("waiting") == 0, r)
write(REC, skill_line(time.time() + 1, "sess-app", "tidy-notes"))
api._team_skills_run()
settle()
calls = library.called()
check("the pass: the update check, then the usage report", calls[:1] == ["check_updates"] and "report_usage" in calls, calls)
sent = library.sent("report_usage")
check("  sent through ShellBot's own door: the fixed shape", sent and set(sent[-1]) == {"schema", "machine", "rows"} and sent[-1]["machine"] == cc["machine"], sent)
r = ui()
check("the page then: nothing waiting, when it was sent", r["on"] and r["waiting"] == 0 and r["sent_at"] > 0 and r["error"] == "", r)
write(REC, skill_line(time.time() + 2, "sess-app2", "tidy-notes"))
api._team_skills_usage_run(up.Library(library.url, lib_fake.FAKE_KEY), ts.fingerprint(library.url), api._team_skills_roots(), sending=False)
r = ui()
check("'what would be sent': the rows as sent, and each skill's name here for the person",
      r.get("waiting") == 1 and r["as_sent"]["machine"] == cc["machine"] and r["as_sent"]["rows"][0]["uses"] == 2
      and set(r["as_sent"]["rows"][0]) <= set(tu.ROW_KEYS) and r["rows"][0]["name"] in ("tidy-notes", "Tidy notes"), r)
old_code = cc["machine"]
r = ui("new_code")
check("a new code: another code, nothing waiting", r["success"] and r["machine"] != old_code and r["waiting"] == 0, r)
code_before = tu.consent(ustore)["machine"]
upath.unlink()
r = ui()
check("its kept file removed: the page shows off", r["on"] is False and tu.consent(ustore), r)
r = ui("on")
check("  and its button turns it on again, with a new code (not a dead button)",
      r["success"] and r["on"] is True and upath.exists() and r.get("machine") not in (None, code_before) and r["machine"] == tu.consent(ustore)["machine"], r)
r = ui("off")
check("off: out of the key store, nothing kept", r["success"] and r["on"] is False and tu.consent(ustore) == {} and not upath.exists(), r)
ui("on")
library.requests.clear()
api._team_skills_usage_busy = True
r = ui("new_code")
check("a new code while a pass runs: wait (so the pass does not drop the new start)", not r["success"] and r["code"] == "busy")
r = ui("off")
check("off while a pass runs: always", r["success"] and tu.consent(ustore) == {})
api._team_skills_usage_busy = False
ui("on")
check("  (the kick that found it never on is not what decides now)", getattr(api, "_team_skills_usage_gone", None) is False)
CFG["settings"][up.FLAG] = False
api._team_skills_kick()
check("the library switched off: the usage report is turned off too", tu.consent(ustore) == {} and not upath.exists())
CFG["settings"][up.FLAG] = True
api._team_skills_usage_gone = False
ui("on")
app_mem.delete(up.SERVICE, "token")
app_mem.delete(up.SERVICE, "address")
api._team_skills_kick()
check("disconnected: turned off too", tu.consent(ustore) == {} and not upath.exists())
app_mem.set(up.SERVICE, "address", library.url)
app_mem.set(up.SERVICE, "token", lib_fake.FAKE_KEY)
api._team_skills_usage_gone = False
ui("on")
real_get = app_mem.get
app_mem.get = lambda a, n: (_ for _ in ()).throw(OSError("locked"))
api._team_skills_kick()
app_mem.get = real_get
check("a key store that cannot be read is not 'disconnected': it stays on", tu.consent(ustore) != {})
library.requests.clear()
CFG["settings"][up.FLAG] = False
getattr(api, "_team_skills_sync", lambda: None)()           # what main.Api.save_settings does once the settings are saved
check("the library switched off on the page: the usage report is off at once, not at the next background pass",
      tu.consent(ustore) == {} and not upath.exists() and not library.requests, library.requests)
CFG["settings"][up.FLAG] = True
getattr(api, "_team_skills_sync", lambda: None)()
r = ui()
check("  switched on again before any pass: the usage report stays off (no old code, nothing counted in between goes)",
      r["on"] is False and tu.consent(ustore) == {}, r)
ui("on")
on_code = tu.consent(ustore).get("machine")
getattr(api, "_team_skills_sync", lambda: None)()
check("  saving other settings while it is on changes nothing", tu.consent(ustore).get("machine") == on_code and upath.exists())
CFG["settings"][up.FLAG] = False                             # as if config.json said off while ShellBot was closed
api._team_skills_next = 0.0
api._team_skills_tick(time.time())
check("ShellBot started with the library switched off: the usage report is off at the first background tick, not 2 minutes later",
      tu.consent(ustore) == {} and not upath.exists() and api._team_skills_next > time.time() + 60)
CFG["settings"][up.FLAG] = True
import ast  # noqa: E402
save = next((f for n in ast.parse((HERE / "main.py").read_text(encoding="utf-8")).body if isinstance(n, ast.ClassDef) and n.name == "Api"
             for f in n.body if isinstance(f, ast.FunctionDef) and f.name == "save_settings"), None)
synced = [s for s in (save.body if save else []) if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call)
          and isinstance(s.value.func, ast.Attribute) and s.value.func.attr == "_team_skills_sync"]
check("main.Api.save_settings calls it after the settings are saved, outside the config lock (the key store is not asked under it)",
      len(synced) == 1 and save.body.index(synced[0]) > next(i for i, s in enumerate(save.body) if isinstance(s, ast.With)))
from connectors.services import teamskills as svc  # noqa: E402
check("a new address takes the usage report out with the old key", "usage" in svc.TeamSkillsAdapter.resets["address"])
check("an AI never gets report_usage, whatever is switched on", "report_usage" in up.NEVER_AI and "report_usage" not in up.AI_TOOLS)
named = [f.name for f in sorted(HERE.glob("*.py")) if not f.name.startswith(("tests_", "_"))
         and any(q in f.read_text(encoding="utf-8") for q in ('"team_skills_usage"', "'team_skills_usage'"))]
check("sfctl, the phone and the RPC do not name the page's buttons (only pywebview reaches them)", not named, named)

print("7. which bot")
check("bot names as the library takes them (seen characters and plain spaces, 64 at most)",
      [tu.bot_name(x) for x in ("note taker", "總務幫手", " padded ", "a\nb", "a\tb", "a\u200bb", "a\u3000b", "x" * 65, "x" * 64, "", None, 5)]
      == ["note taker", "總務幫手", "padded", "", "", "", "", "", "x" * 64, "", "", ""])
BL = TMP / "bots-run" / "team_skills_usage.json"
BP = tu.bots_path(BL)
bstore = secrets.SecretStore(up.SERVICE, secrets.MemoryBackend())
check("off (no kept file): nothing is noted", tu.note_bot(BL, "sess-b1", "helper") is False and not BP.exists())
bnow = time.time()
bc = tu.turn_on(bstore, BL, HOMES, "f" * 16, now=bnow - 5)
check("on: a conversation's bot is noted", tu.note_bot(BL, "sess-b1", "helper") is True)
raw = BP.read_text(encoding="utf-8")
check("  as a hash of the conversation id and the bot's name, never the id", "sess-b1" not in raw and "helper" in raw and tu._who("sess-b1") in raw, raw)
check("  noted again the same day: not written again", tu.note_bot(BL, "sess-b1", "helper") is False)
check("no bot, or a name the library would not take: nothing noted",
      tu.note_bot(BL, "sess-b2", "") is False and tu.note_bot(BL, "sess-b3", "a\nb") is False and tu._who("sess-b3") not in BP.read_text())
tu.note_bot(BL, "sess-b4", "gone-bot")
write(HOME / "projects" / "-bots" / "b.jsonl", skill_line(bnow - 3, "sess-b1", "tidy-notes"), skill_line(bnow - 2, "sess-b5", "tidy-notes"),
      skill_line(bnow - 1, "sess-b4", "tidy-notes"))
bl = tu.load(BL, bc["machine"])
tu.count(bl, HOMES, ROOTS, bc["since"], bnow + 5, bots=tu.bots(BL, ["helper", "other"]))
brows = sorted((tu.row(k, len(v)) for k, v in bl["counts"].items()), key=lambda r: r.get("bot", ""))
check("a bot's conversation goes with its name; one without a bot, or with a name not among this computer's bots now, without",
      [(r.get("bot"), r["uses"]) for r in brows] == [(None, 2), ("helper", 1)], brows)
bwire = json.dumps(tu.payload(bc["machine"], brows), ensure_ascii=False)
check("  as sent: the bot's name and nothing about the conversation", '"bot": "helper"' in bwire and "sess-b" not in bwire and "gone-bot" not in bwire, bwire)
check("no names of this computer's bots: no bot at all", tu.bots(BL, []) == {} and tu.bots(BL, ["a\nb"]) == {})
made_up = json.dumps([1, H1, 2, date.fromtimestamp(bnow).isoformat(), "claude-code", "claude-opus-5-5", "made-up name"], ensure_ascii=False)
bl["counts"][made_up] = {"aaaaaaaaaaaa"}                    # as if the kept file had been edited
bot_keys = sorted(k for k in bl["counts"] if json.loads(k)[6])
check("sending checks the name again: a counted row whose bot is not among this computer's bots now waits",
      sorted(json.loads(k)[6] for k, _r in tu.due(bl, ["helper"]) if json.loads(k)[6]) == ["helper"]
      and not [k for k, _r in tu.due(bl, []) if json.loads(k)[6]] and not [k for k, _r in tu.due(bl, ["other"]) if json.loads(k)[6]])
check("  and stays kept as it is (not moved to a row without a bot, not deleted)", sorted(k for k in bl["counts"] if json.loads(k)[6]) == bot_keys
      and len(bot_keys) == 2)
bsent = []
tu.send(lambda pl: bsent.append(pl) or {"accepted": len(pl["rows"]), "rejected": []}, bl, bc["machine"], bnow + 6, names=["helper"])
check("  what goes: the bot that is here; the made-up name does not", any(r.get("bot") == "helper" for pl in bsent for r in pl["rows"])
      and "made-up" not in json.dumps(bsent, ensure_ascii=False), bsent)
good = BP.read_text(encoding="utf-8")
BP.write_text(json.dumps({"zz": ["helper", 1], tu._who("x"): ["a\nb", 1], tu._who("y"): ["helper", 10 ** 400], tu._who("z"): "helper",
                          tu._who("w"): ["helper", 5]}))
check("a bot list with the wrong shapes: only what fits is used, without stopping",
      tried("bots", lambda: tu.bots(BL, ["helper"])) == {tu._who("w"): "helper"})
BP.write_text("[" * 100000)
check("  nested too deep: none, without stopping", tried("bots", lambda: tu.bots(BL, ["helper"])) == {})
BP.write_text(good, encoding="utf-8")
old_max = tu.BOTS_FILE_MAX
tu.BOTS_FILE_MAX = 10
too_big = tu.bots(BL, ["helper"])
tu.BOTS_FILE_MAX = old_max
check("  bigger than its limit: not read", too_big == {} and tu.bots(BL, ["helper"]) != {})
old_kept = tu.BOTS_KEPT
tu.BOTS_KEPT = 3
for i in range(5):
    tu.note_bot(BL, f"cap-{i}", "helper", now=bnow + 10 + i)
capped = tu._load_bots(BP)
tu.BOTS_KEPT = old_kept
check("at most BOTS_KEPT conversations are kept, the newest", set(capped) == {tu._who(f"cap-{i}") for i in (2, 3, 4)}, capped)
BK = TMP / "bots-run" / "keys.json"
tu.save(BK, {**tu._empty(bc["machine"]), "counts": {
    json.dumps([1, H1, None, day, "claude-code", "", "a\nb"]): {"aaaaaaaaaaaa"},
    json.dumps([1, H1, None, day, "claude-code", "", "x" * 65]): {"aaaaaaaaaaaa"},
    json.dumps([1, H1, None, day, "claude-code", "", "helper"], ensure_ascii=False): {"aaaaaaaaaaaa"}}})
check("kept rows with a bot the library would not take are dropped on reading", [json.loads(k)[6] for k in tu.load(BK, bc["machine"])["counts"]] == ["helper"])
tu.turn_off(bstore, BL)
check("off: the bot list goes too", not BP.exists() and not BL.exists())
BP.write_text(good, encoding="utf-8")                        # left from an earlier code
tu.turn_on(bstore, BL, HOMES, "f" * 16)
check("turned on: a bot list from before is not this code's", not BP.exists())
tu.turn_off(bstore, BL)

ubp = tu.bots_path(upath)
api.sessions = {"s1": Tab("sess-h1"), "s2": Tab("sess-h2")}
ui("off")
api._on_agent_event({"sid": "s1", "event": "SessionStart", "session_id": "sess-h0"})
check("app, off: a tab's hook event notes nothing", not ubp.exists() and not upath.exists())
r = ui("on")
check("app, turned on: each open tab's present conversation is noted (a bot's only; s1 is on sess-h0 since that event)",
      r["on"] and set(tu._load_bots(ubp)) == {tu._who("sess-h0")}, tu._load_bots(ubp) if ubp.exists() else None)
api._on_agent_event({"sid": "s1", "event": "SessionStart", "session_id": "sess-h3"})
api._on_agent_event({"sid": "s2", "event": "SessionStart", "session_id": "sess-h4"})
check("app: a tab's hook event with a new conversation notes its bot; a tab that is no bot is not noted",
      set(tu._load_bots(ubp)) == {tu._who("sess-h0"), tu._who("sess-h3")})
write(REC, skill_line(time.time() + 3, "sess-h3", "tidy-notes"), skill_line(time.time() + 4, "sess-h4", "tidy-notes"))
TAB_BOT_ROSTER = CFG["agent_roster"]
library.requests.clear()
api._team_skills_run()
settle()
sent = library.sent("report_usage")
got = sorted((x.get("bot", ""), x["uses"]) for x in (sent[-1]["rows"] if sent else []))
check("app, the pass: the bot's conversation goes with its name, the other without", got == [("", 1), ("helper", 1)], sent)
tu.note_bot(upath, "sess-h5", "helper")
write(REC, skill_line(time.time() + 6, "sess-h5", "tidy-notes", model="claude-haiku-5-5"), skill_line(time.time() + 7, "sess-h6", "tidy-notes"))
api._team_skills_usage_run(up.Library(library.url, lib_fake.FAKE_KEY), ts.fingerprint(library.url), api._team_skills_roots(), sending=False)
r = ui()
check("app: counted, not sent yet: the page shows the bot's row", any(x.get("bot") == "helper" for x in r.get("rows") or []), r.get("rows"))
CFG["agent_roster"] = {}
r = ui()
check("app: the bot taken off this computer before sending: its row is not shown as going", not any(x.get("bot") for x in r.get("rows") or []), r.get("rows"))
library.requests.clear()
api._team_skills_run()
settle()
sent = library.sent("report_usage")
check("app: and the pass does not send its name (the row without a bot goes)",
      sent and all("bot" not in x for x in sent[-1]["rows"]) and "helper" not in json.dumps(sent, ensure_ascii=False), sent)
CFG["agent_roster"] = TAB_BOT_ROSTER
library.requests.clear()
api._team_skills_run()
settle()
sent = library.sent("report_usage")
check("app: the bot back: its row goes then", sent and [x.get("bot") for x in sent[-1]["rows"]] == ["helper"], sent)
api._on_agent_event({"sid": "s2", "event": "SessionStart", "session_id": "sess-h7"})
TAB_BOT["s2"] = "helper"
api._on_agent_event({"sid": "s2", "event": "SessionStart", "session_id": "sess-h7"})
check("app: a tab made a bot while it runs: not looked up again at once", tu._who("sess-h7") not in tu._load_bots(ubp))
api._team_skills_usage_noted["sess-h7"] -= api_connect.NOTE_AGAIN_S + 1
api._on_agent_event({"sid": "s2", "event": "SessionStart", "session_id": "sess-h7"})
check("  but after a while it is", tu._load_bots(ubp).get(tu._who("sess-h7"), [""])[0] == "helper")
del TAB_BOT["s2"]
ui("off")
check("app, off: the bot list goes", not ubp.exists())
CFG["agent_roster"] = {"helper": {"bot": {}}, "plain-role": {"cmd": "claude"}, "far-bot": {"bot": {"external": {"url": "x"}}}}
check("this computer's bots: a bot here, not a plain role or a bot on another computer", api._team_skills_usage_bots() == ["helper"],
      api._team_skills_usage_bots())
CFG["agent_roster"] = TAB_BOT_ROSTER
check("the hook path notes only through the usage report (api_status calls it, the report decides)",
      "self._team_skills_usage_note(sid, csid)" in (HERE / "api_status.py").read_text(encoding="utf-8"))

library.stop()
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
