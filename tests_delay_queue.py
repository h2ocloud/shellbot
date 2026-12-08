#!/usr/bin/env python3
"""The delayed-prompt queue (delay_queue.py, and the Api's delay_* methods on top of it).

The inline version read, changed and wrote the list without a lock from three places that shared one
temp name, and the firing thread saved the remaining list BEFORE sending, so a crash between the two
dropped the prompt. Checked: add / cancel racing with a fire lose nothing, a prompt stays in the file
until it was sent, a failed send stays (with a pause and an attempt cap, never a tight loop), a send
the tab-delivery queue took counts as sent (no duplicate), a tab that is gone is dropped and told, and
writes are unique-temp + replace, 0600.

Run: .venv/bin/python tests_delay_queue.py
"""
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-delay-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")
import delay_queue as dq  # noqa: E402

passed = failed = 0
WIN = sys.platform == "win32"


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def check0600(name, ok, detail=""):
    """The 0600 check: Windows chmod only toggles read-only, so the mode there is 0666."""
    if not WIN:
        check(name, ok, detail)


def entry(did, due=0, sid="s1", text="go"):
    return {"id": did, "sid": sid, "text": text, "due_ts": due, "created_ts": 0, "chat_id": 0, "label": sid}


def ids(path):
    return sorted(x["id"] for x in dq.load(path))


NOW = 1_000_000.0

# ── the file ──────────────────────────────────────────────────────────────
f = TMP / "q1.json"
check("add writes the entry", dq.add(f, entry("a", NOW + 10)) and ids(f) == ["a"])
if WIN:
    print("  [SKIP] 0600 checks: no POSIX file modes on Windows")
check0600("the file is 0600 and no temp is left", (os.stat(f).st_mode & 0o777) == 0o600 and [p.name for p in TMP.glob("q1.json*")] == ["q1.json"],
      [p.name for p in TMP.glob("q1.json*")])
dq.add(f, entry("b", NOW + 5))
check("listing is by due time", [x["id"] for x in dq.listing(f)] == ["b", "a"])
check("cancel removes one and says so", dq.cancel(f, "a") is True and ids(f) == ["b"])
check("cancel of an unknown id says False", dq.cancel(f, "zzz") is False)
check("an unwritable folder: add says False, the old file stays", (lambda: (
    dq.add(TMP / "q1.json" / "x.json", entry("c")) is False and ids(f) == ["b"]))())

# ── firing ────────────────────────────────────────────────────────────────
f = TMP / "q2.json"
dq.add(f, entry("due", NOW - 1))
dq.add(f, entry("later", NOW + 100))
sent = []
told = []
r = dq.tick(f, lambda e: (sent.append(e["id"]), "sent")[1], lambda e, o: told.append((e["id"], o)), now=NOW)
check("a due prompt is sent and removed, a later one stays", sent == ["due"] and ids(f) == ["later"], (sent, ids(f)))
check("…and the person is told once", told == [("due", "sent")], told)

# the prompt is still in the file while it is being sent (a crash in the middle loses nothing)
f = TMP / "q3.json"
dq.add(f, entry("x", NOW - 1))
seen = {}
dq.tick(f, lambda e: (seen.update(during=ids(f)), "sent")[1], now=NOW)
check("a prompt stays in the file until its send returns", seen["during"] == ["x"] and ids(f) == [], (seen, ids(f)))

# a send that dies with the process: the file still has it
f = TMP / "q3b.json"
dq.add(f, entry("x", NOW - 1))


class Crash(BaseException):
    pass


try:
    dq.tick(f, lambda e: (_ for _ in ()).throw(Crash()), now=NOW)
except Crash:
    pass
check("a crash in the middle of a send leaves the prompt queued", ids(f) == ["x"], ids(f))

# a failed send stays, pauses, and gives up after the cap
f = TMP / "q4.json"
dq.add(f, entry("bad", NOW - 1))
calls = []
told = []


def failing(e):
    calls.append(e["id"])
    raise RuntimeError("tab write failed")


logs = []
dq.tick(f, failing, lambda e, o: told.append(o), log=logs.append, now=NOW)
item = dq.load(f)[0]
check("a failed send keeps the prompt, counts the try, and logs it",
      ids(f) == ["bad"] and item["attempts"] == 1 and item["retry_ts"] > NOW and any("kept" in m for m in logs), (item, logs))
dq.tick(f, failing, now=NOW + 1)
dq.tick(f, failing, now=NOW + 2)
check("…it is not tried again before its pause ends (no tight loop)", calls == ["bad"], calls)
pauses = [item["retry_ts"] - NOW]
for n in range(2, dq.MAX_ATTEMPTS):
    t = dq.load(f)[0]["retry_ts"] + 0.1
    dq.tick(f, failing, lambda e, o: told.append(o), now=t)
    pauses.append(dq.load(f)[0]["retry_ts"] - t)
check("…the pause grows with each try", pauses == sorted(pauses) and pauses[-1] > pauses[0], pauses)
check("…tried again after each pause", len(calls) == dq.MAX_ATTEMPTS - 1, calls)
t = dq.load(f)[0]["retry_ts"] + 0.1
dq.tick(f, failing, lambda e, o: told.append(o), log=logs.append, now=t)
check("…and given up after the cap: removed, told once, logged", ids(f) == [] and told == ["gave_up"] and len(calls) == dq.MAX_ATTEMPTS and any("giving up" in m for m in logs), (told, calls))

# "queued" by the tab's delivery queue counts as sent: the prompt must not fire again
f = TMP / "q5.json"
dq.add(f, entry("q", NOW - 1))
calls = []
told = []
for k in range(3):
    dq.tick(f, lambda e: (calls.append(1), "queued")[1], lambda e, o: told.append(o), now=NOW + k * 10)
check("a send the delivery queue accepted is removed and is not sent again", ids(f) == [] and len(calls) == 1 and told == ["queued"], (calls, told))

# a tab that is gone: dropped at once and told, not retried
f = TMP / "q6.json"
dq.add(f, entry("g", NOW - 1))
told = []
dq.tick(f, lambda e: "gone", lambda e, o: told.append(o), now=NOW)
check("a tab that no longer exists drops the prompt and tells once", ids(f) == [] and told == ["gone"], told)

# a notify that raises does not undo the removal
f = TMP / "q6b.json"
dq.add(f, entry("n", NOW - 1))
dq.tick(f, lambda e: "sent", lambda e, o: 1 / 0, now=NOW)
check("a notify that raises does not bring the prompt back", ids(f) == [])

# ── add / cancel racing with a fire ───────────────────────────────────────
f = TMP / "q7.json"
dq.add(f, entry("fire", NOW - 1))
dq.add(f, entry("victim", NOW + 500))


def send_with_interleaving(e):
    dq.add(f, entry("added-during", NOW + 600))      # a /delay typed while the send runs
    dq.cancel(f, "victim")                           # and a cancel
    return "sent"


dq.tick(f, send_with_interleaving, now=NOW)
check("an add and a cancel during a send both survive the removal of the sent one", ids(f) == ["added-during"], ids(f))

f = TMP / "q7b.json"
dq.add(f, entry("self", NOW - 1))
dq.tick(f, lambda e: (dq.cancel(f, "self"), "failed")[1], now=NOW)
check("cancelled while its send was failing: it stays cancelled", ids(f) == [], ids(f))

# many threads: adders, cancellers and the firing thread together lose nothing
f = TMP / "q8.json"
ADDERS, EACH = 6, 40
fired, cancelled = [], []
lock = threading.Lock()
stop = threading.Event()


def adder(n):
    for i in range(EACH):
        dq.add(f, entry(f"a{n}-{i}", NOW - 1))


def canceller():
    for n in range(ADDERS):
        for i in range(0, EACH, 4):
            if dq.cancel(f, f"a{n}-{i}") is True:
                with lock:
                    cancelled.append(f"a{n}-{i}")


def fire_loop():
    while not stop.is_set():
        dq.tick(f, lambda e: (lock.acquire(), fired.append(e["id"]), lock.release(), "sent")[3], now=NOW)


ts = [threading.Thread(target=adder, args=(n,)) for n in range(ADDERS)] + [threading.Thread(target=canceller)]
fl = threading.Thread(target=fire_loop)
fl.start()
[t.start() for t in ts]
[t.join() for t in ts]
stop.set()
fl.join()
dq.tick(f, lambda e: (fired.append(e["id"]), "sent")[1], now=NOW)
total = ADDERS * EACH
accounted = set(fired) | set(cancelled)
check("threads adding, cancelling and firing: nothing is lost", len(accounted) == total and ids(f) == [], (len(accounted), total, ids(f)[:3]))
check("…and nothing is sent twice", len(fired) == len(set(fired)), len(fired) - len(set(fired)))
check("…and the file is still valid JSON and no temp is left", isinstance(json.loads(f.read_text()), list) and [p.name for p in TMP.glob("q8.json*")] == ["q8.json"],
      [p.name for p in TMP.glob("q8.json*")])

# ── the Api's methods, with the file in the test's own folder ─────────────
import main  # noqa: E402
main.DELAYS_FILE = TMP / "api_delays.json"


class Tab:
    def __init__(self, sid, alive=True):
        self.sid, self.alive, self._startup_trust_pending = sid, alive, True


api = main.Api.__new__(main.Api)
api.sessions = {"s1": Tab("s1"), "s2": Tab("s2", alive=False)}
api.bridge = None
typed = []
api._send_text_to_session = lambda s, text, submit=False: typed.append((s.sid, text, submit)) and None


r = api.delay_add("s1", "hello", 1)
check("delay_add stores it", r["success"] and [x["id"] for x in api.delay_list()] == [r["id"]], r)
check("delay_add refuses an empty text", api.delay_add("s1", "  ", 5)["success"] is False)
check("delay_cancel of an unknown id says so", api.delay_cancel("nope")["success"] is False)
check("delay_cancel removes it", api.delay_cancel(r["id"])["success"] is True and api.delay_list() == [])

r = api.delay_add("s1", "later prompt", 1)
data = json.loads(main.DELAYS_FILE.read_text())
data[0]["due_ts"] = 0
main.DELAYS_FILE.write_text(json.dumps(data))
res = api._delay_tick()
check("a due prompt is typed into its tab with Enter and removed", typed == [("s1", "later prompt", True)] and api.delay_list() == [] and res == {"sent": 1}, (typed, res))

api.delay_add("s1", "will fail", 1)
data = json.loads(main.DELAYS_FILE.read_text())
data[0]["due_ts"] = 0
main.DELAYS_FILE.write_text(json.dumps(data))
api._send_text_to_session = lambda s, text, submit=False: (_ for _ in ()).throw(OSError("pty closed"))
res = api._delay_tick()
check("the Api keeps a prompt whose send raised", res == {"failed": 1} and len(api.delay_list()) == 1, res)
res = api._delay_tick()
check("…and does not retry it on the next tick", res == {} and len(api.delay_list()) == 1, res)

for sid in ("s2", "s-missing"):
    api.delay_add(sid, "to a gone tab", 1)
data = json.loads(main.DELAYS_FILE.read_text())
for x in data:
    x["due_ts"] = 0
    x["retry_ts"] = 0
main.DELAYS_FILE.write_text(json.dumps(data))
api._send_text_to_session = lambda s, text, submit=False: typed.append((s.sid, text, submit)) and None
before = len(typed)
res = api._delay_tick()
check("a dead tab and a missing tab are dropped, not typed into", res.get("gone") == 2 and len(typed) == before + 1, (res, typed[before:]))

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
