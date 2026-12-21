#!/usr/bin/env python3
"""ext_turns.py: the private conversation file of one external bot (docs/bots.md).

Guarded here, against a temp config folder and no app:
  - the folder is 0700 and every file 0600, one file per role named by a hash (a role name never reaches a path)
  - a turn is cut at 20 000 characters, the last 500 rows are kept; a write drops the oldest rows until the file
    fits in MAX_FILE_BYTES; reading uses at most the last 500 rows, each cut at 20 000 characters; a file over
    MAX_FILE_BYTES (left by an older version) is read whole and written back within it at once, so it is never
    stuck, and a file larger than any older version could write (OLD_FILE_BYTES) is refused (not cut and written back)
  - `view` hands back turns, a sha1 rev and the waiting line's start; the same rev answers `unchanged`
  - a message waits (`waiting`), is `answered` by the reply with its id, is `expired` after 24 hours (shown that
    way, and the rev moves with the clock), a late reply still finds it; a reply that beat its own question's
    row is put right after it
  - a failed send keeps its reason; sending it again replaces the failed row
  - a symlink, a file other users can read, a file that is not a conversation, a symlinked or open folder are
    refused: nothing is read, nothing is overwritten

Run: SHELLFRAME_TEST_ROOT=$(mktemp -d) .venv/bin/python tests_ext_turns.py
"""
import hashlib
import json
import os
import stat
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
CONF = Path(tempfile.mkdtemp(prefix="sf-ext-turns-"))
os.environ["SHELLFRAME_CONFIG_DIR"] = str(CONF)

import ext_turns as ET  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def mode(p):
    return stat.S_IMODE(os.lstat(p).st_mode)


def path_of(role):
    return CONF / "ext-chat" / (hashlib.sha256(role.encode()).hexdigest()[:16] + ".json")


def rows(role):
    return ET.view(role)["turns"]


print("files")
rid = ET.append_you("Grok Bot", "你好", "id-1")
check("a first message is stored and returns its row id", bool(rid) and len(rows("Grok Bot")) == 1)
check("the folder is 0700 and the file 0600", mode(CONF / "ext-chat") == 0o700 and mode(path_of("Grok Bot")) == 0o600,
      (oct(mode(CONF / "ext-chat")), oct(mode(path_of("Grok Bot")))))
ET.append_you("../../etc/passwd", "x", "i")
check("a role name never reaches a path: one hashed file per role, all inside the folder",
      path_of("../../etc/passwd").parent == CONF / "ext-chat" and path_of("../../etc/passwd").exists()
      and len(list((CONF / "ext-chat").iterdir())) == 2)
r0 = rows("Grok Bot")[0]
check("a row is {id, who, text, at, status, a2a_id}", {"id", "who", "text", "at", "status", "a2a_id"} <= set(r0)
      and (r0["who"], r0["text"], r0["status"], r0["a2a_id"]) == ("you", "你好", "waiting", "id-1"))
check("one role's rows are not another's", rows("../../etc/passwd")[0]["text"] == "x" and len(rows("Grok Bot")) == 1)

print("limits")
ET.append_bot("Big", "字" * 30000, "")
check("a turn is cut at 20000 characters", len(rows("Big")[0]["text"]) == ET.MAX_TEXT == 20000)
for i in range(520):
    ET.append_you("Many", f"m{i}", "")
many = rows("Many")
check("only the last 500 rows are kept, oldest first", len(many) == 500 and many[0]["text"] == "m20" and many[-1]["text"] == "m519")
check("a message with no id to answer is `sent` and is never waited for",
      many[-1]["status"] == "sent" and ET.view("Many")["waiting"] is None)

print("view and rev")
v = ET.view("Grok Bot")
check("view: turns, a sha1-length rev, the start of the wait", set(v) == {"turns", "rev", "waiting"}
      and len(v["rev"]) == 16 and v["waiting"] == {"since": v["turns"][0]["at"]})
check("the same rev answers {unchanged: true}", ET.view("Grok Bot", v["rev"]) == {"unchanged": True})
check("a stale or empty rev gets the turns", ET.view("Grok Bot", "old").get("turns") and ET.view("Grok Bot", "").get("turns"))
ET.append_bot("Grok Bot", "收到，這是完整的回覆", "id-1")
v2 = ET.view("Grok Bot", v["rev"])
check("a new turn changes the rev", v2.get("rev") not in (None, v["rev"]) and "unchanged" not in v2)
check("the reply marks its question answered, and nothing is waited for",
      [(t["who"], t["status"]) for t in v2["turns"]] == [("you", "answered"), ("bot", "answered")] and v2["waiting"] is None)
check("view does not write: the same rev again is unchanged", ET.view("Grok Bot", v2["rev"]) == {"unchanged": True})

print("expiry")
ET.append_you("Old", "沒人回的問題", "id-old")
t0 = rows("Old")[0]["at"]
with patch("ext_turns.time.time", return_value=t0 + 23 * 3600):
    before = ET.view("Old")
with patch("ext_turns.time.time", return_value=t0 + 25 * 3600):
    after = ET.view("Old", before["rev"])
check("inside 24 hours it still waits", before["turns"][0]["status"] == "waiting" and before["waiting"])
check("after 24 hours it reads `expired`, the rev moves with the clock, and nothing is waited for",
      after.get("turns") and after["turns"][0]["status"] == "expired" and after["waiting"] is None and after["rev"] != before["rev"])
check("expiry is not written to the file", json.loads(path_of("Old").read_text())["rows"][0]["status"] == "waiting")
with patch("ext_turns.time.time", return_value=t0 + 30 * 3600):
    ET.append_bot("Old", "遲到的回覆", "id-old")
check("a late reply still finds its question: answered, not expired",
      [(t["who"], t["status"]) for t in rows("Old")] == [("you", "answered"), ("bot", "answered")])

print("order and failures")
ET.append_bot("Race", "搶先回來", "id-race")
ET.append_you("Race", "問題", "id-race")
race = rows("Race")
check("a reply that came before its own question's row is put after it, and the question is answered",
      [(t["who"], t["status"]) for t in race] == [("you", "answered"), ("bot", "answered")] and ET.view("Race")["waiting"] is None, race)
ET.append_you("Fail", "送不出去", "id-f", ok=False, reason="Could not reach it: timeout " + "x" * 800)
f = rows("Fail")[0]
check("a failed send keeps its reason (cut at 500), is `failed` and is not waited for",
      f["status"] == "failed" and f["reason"].startswith("Could not reach it") and len(f["reason"]) == 500
      and ET.view("Fail")["waiting"] is None)
ET.append_you("Fail", "送不出去", "id-g", ok=True, retry_of=f["id"])
check("sending it again replaces the failed row; a retry_of that is not a failed row removes nothing",
      [(t["text"], t["status"]) for t in rows("Fail")] == [("送不出去", "waiting")])
only = rows("Fail")[0]["id"]
ET.append_you("Fail", "另一則", "id-h", retry_of=only)
check("…a retry_of naming a row that is not failed removes nothing", len(rows("Fail")) == 2)
check("the A2A id of an answer that never matches a question is stored as the bot's turn alone",
      ET.append_bot("Lone", "沒人問", "nope") and [t["who"] for t in rows("Lone")] == ["bot"])

print("refusals")


def refused(role, build, label):
    p = path_of(role)
    (CONF / "ext-chat").mkdir(mode=0o700, exist_ok=True)
    if p.is_symlink() or p.exists():
        p.unlink()
    build(p)
    snap = p.read_bytes() if p.is_file() and not p.is_symlink() else None
    v = ET.view(role)
    a = ET.append_you(role, "x", "i")
    b = ET.append_bot(role, "y", "i")
    same = snap is None or (p.is_file() and not p.is_symlink() and p.read_bytes() == snap)
    check(f"{label}: not read, not written", v.get("error") == "refused" and v["turns"] == [] and a == "" and b == "" and same, (v, a, b))


target = CONF / "elsewhere.json"
target.write_text(json.dumps({"rows": []}))
os.chmod(target, 0o600)
refused("Link", lambda p: p.symlink_to(target), "a symlink in the file's place")
check("…and what it pointed at was not touched", json.loads(target.read_text()) == {"rows": []})
refused("Open", lambda p: (p.write_text(json.dumps({"rows": []})), os.chmod(p, 0o644)), "a file other users can read")
refused("Junk", lambda p: (p.write_text("{not json"), os.chmod(p, 0o600)), "a file that is not JSON")
refused("Shape", lambda p: (p.write_text(json.dumps({"rows": [{"who": "root"}]})), os.chmod(p, 0o600)), "rows of the wrong shape")
refused("List", lambda p: (p.write_text("[]"), os.chmod(p, 0o600)), "a JSON file that is not a conversation")
refused("Fifo", lambda p: os.mkfifo(p, 0o600), "a pipe in the file's place")
with patch.object(ET, "MAX_FILE_BYTES", 2000), patch.object(ET, "OLD_FILE_BYTES", 5000):
    refused("Huge", lambda p: (p.write_text(json.dumps({"rows": [{"id": "a", "who": "bot", "text": "字" * 3000, "at": 1.0,
            "status": "answered", "a2a_id": ""}]}), encoding="utf-8"), os.chmod(p, 0o600)),
            "a file larger than OLD_FILE_BYTES")

print("size limits")


def own_file(role, data):
    p = path_of(role)
    (CONF / "ext-chat").mkdir(mode=0o700, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.chmod(p, 0o600)


def row(i, text="x", status="answered"):
    return {"id": f"r{i}", "who": "bot", "text": text, "at": float(i), "status": status, "a2a_id": ""}


own_file("Many", {"rows": [row(i) for i in range(700)]})
turns = rows("Many")
check("reading a file with more than 500 rows uses only the last 500",
      len(turns) == ET.MAX_ROWS == 500 and turns[0]["id"] == "r200" and turns[-1]["id"] == "r699", (len(turns), turns[:1]))
own_file("Long", {"rows": [row(0, "長" * 30000)]})
check("reading a row longer than 20 000 characters cuts it", len(rows("Long")[0]["text"]) == ET.MAX_TEXT)
with patch.object(ET, "MAX_FILE_BYTES", 40000):
    for i in range(30):
        ET.append_bot("Fill", f"{i:02d}" + "滿" * 1500, "")
    size = path_of("Fill").stat().st_size
    kept = rows("Fill")
    check("a write drops the oldest rows until the file fits in MAX_FILE_BYTES",
          size <= 40000 and 0 < len(kept) < 30 and kept[-1]["text"].startswith("29"), (size, len(kept)))
    check("…and the file stays readable afterwards", "error" not in ET.view("Fill") and bool(ET.append_you("Fill", "ok", "")))
print("a file left by an older version")
old_rows = [row(i, f"{i:02d}" + "舊" * 1500) for i in range(12)]          # about 54 000 bytes, 18 000 characters
with patch.object(ET, "MAX_FILE_BYTES", 40000):
    own_file("Old", {"rows": old_rows})
    before = path_of("Old").stat().st_size
    v = ET.view("Old")
    after = path_of("Old").stat().st_size
    check("a file over MAX_FILE_BYTES is read, not refused (bytes, not characters: CJK text is 3 bytes a character)",
          before > 40000 and "error" not in v and v["turns"][-1]["id"] == "r11", (before, v.get("error")))
    check("…and written back within MAX_FILE_BYTES at once, keeping the newest rows",
          after <= 40000 and [t["id"] for t in rows("Old")] == [t["id"] for t in v["turns"]]
          and 0 < len(v["turns"]) < 12, (after, len(v["turns"])))
    check("…so the conversation goes on: a message and a reply are stored",
          bool(ET.append_you("Old", "還在", "q1")) and bool(ET.append_bot("Old", "在", "q1"))
          and [t["text"] for t in rows("Old")][-2:] == ["還在", "在"] and path_of("Old").stat().st_size <= 40000)
    own_file("OldRO", {"rows": old_rows})
    with patch.object(ET.sf_config, "write_private_atomic", side_effect=OSError("disk full")):
        v = ET.view("OldRO")
    check("if writing it back fails, the rows are still shown and the next write tries again",
          "error" not in v and v["turns"][-1]["id"] == "r11" and path_of("OldRO").stat().st_size > 40000, v.get("error"))
    check("…and the next write does", bool(ET.append_bot("OldRO", "後來", "")) and path_of("OldRO").stat().st_size <= 40000)
worst = 500 * (ET.MAX_TEXT + ET.MAX_REASON) * 6
check("OLD_FILE_BYTES is above the largest file an older version could write (500 rows, 6 bytes a character as JSON)",
      worst < ET.OLD_FILE_BYTES and ET.OLD_FILE_BYTES < worst * 1.1, worst)

biggest = json.dumps({"rows": [row(0, "\U0001F600" * ET.MAX_TEXT)]}, ensure_ascii=False).encode("utf-8")
check("the largest possible row (20 000 four-byte characters) fits in MAX_FILE_BYTES with room to spare",
      len(biggest) * 2 < ET.MAX_FILE_BYTES, len(biggest))

print("folder")
other = Path(tempfile.mkdtemp(prefix="sf-ext-turns-b-"))
os.environ["SHELLFRAME_CONFIG_DIR"] = str(other)
(other / "real").mkdir(mode=0o700)
(other / "ext-chat").symlink_to(other / "real")
check("a symlink in the folder's place is refused", ET.append_you("A", "x", "i") == "" and ET.view("A").get("error") == "refused"
      and not list((other / "real").iterdir()))
(other / "ext-chat").unlink()
(other / "ext-chat").mkdir(mode=0o755)
os.chmod(other / "ext-chat", 0o755)
check("a folder others can open is refused, not tightened behind the owner's back",
      ET.append_you("A", "x", "i") == "" and ET.view("A").get("error") == "refused" and mode(other / "ext-chat") == 0o755)
os.chmod(other / "ext-chat", 0o700)
check("once it is private again it works", bool(ET.append_you("A", "x", "i")))

print("no tie to the app")
src = (HERE / "ext_turns.py").read_text(encoding="utf-8")
check("stdlib and sf_config only; main is never imported",
      "import main" not in src and "from main" not in src
      and {l.split()[1] for l in src.splitlines() if l.startswith("import ")} <=
      {"hashlib", "json", "os", "stat", "threading", "time", "uuid", "sf_config"})

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
