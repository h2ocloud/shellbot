#!/usr/bin/env python3
"""The classifier in tmux_watch.Watch: a vanished tab is judged by the last status the status monitor
saw for it, not by how many tabs vanish in the same pass.

  - one tab, last status working  -> killed while working: disconnected + one push
  - one tab, last status idle     -> ended normally: no banner, no push
  - two idle tabs in one pass     -> two normal exits: no push, no ghost
  - one working + one idle        -> one disconnected + one ended, one push
  - server GONE, 3 tabs           -> all disconnected, one push
  - server GONE, one idle tab      -> the last tab exited (tmux stops with its last session): ended
  - no statuses (old callers)      -> the old rule: a single exit is quiet, 2+ in one pass is an incident

Run: .venv/bin/python tests_tmux_watch_classify.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tmux_watch  # noqa: E402

OK, GONE = tmux_watch.OK, tmux_watch.GONE
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def st(state):
    return {"state": state}


def run(tabs, statuses, missing=(), passes=4, status=OK):
    """Feed `tabs` through the watch; the sessions of `missing` are absent from the first check on."""
    w = tmux_watch.Watch()
    newly, ended = [], []
    for _ in range(passes):
        names = {n for sid, n in tabs.items() if sid not in missing}
        n2, _back, e2 = w.observe(status, names, tabs, statuses)
        newly += n2
        ended += e2
    return w, (newly, [], ended)


def vanished(w, sid):
    return sid in w.flagged or sid in w.ended


print("1. one tab, last status working: killed while working")
tabs = {"a": "sf_a"}
w, (newly, _back, ended) = run(tabs, {"a": st("working")}, missing=("a",))
check("it is flagged (disconnected: banner + Reconnect)", newly == ["a"] and not ended, (newly, ended))
check("and the watch keeps it flagged", w.flagged == {"a"}, w.flagged)

print("2. one tab, last status idle: ended normally")
tabs = {"a": "sf_a"}
w, (newly, _back, ended) = run(tabs, {"a": st("idle")}, missing=("a",))
check("it ends, is never flagged and no notice is sent", ended == ["a"] and not newly and not w.flagged,
      (newly, ended, w.flagged))

print("3. two idle tabs in the same pass: two normal exits")
tabs = {"a": "sf_a", "b": "sf_b"}
w, (newly, _back, ended) = run(tabs, {"a": st("idle"), "b": st("idle")}, missing=("a", "b"))
check("both end quietly (the old '2+ in one pass = incident' rule is gone)",
      sorted(ended) == ["a", "b"] and not newly and not w.flagged, (newly, ended, w.flagged))

print("4. one working + one idle in one pass: one incident, one normal exit")
tabs = {"a": "sf_a", "b": "sf_b"}
w, (newly, _back, ended) = run(tabs, {"a": st("working"), "b": st("idle")}, missing=("a", "b"))
check("the working one is flagged, the idle one ends", newly == ["a"] and ended == ["b"], (newly, ended))
check("the incident is the flagged tab only (one push per incident)", w.flagged == {"a"}, w.flagged)

print("5. server GONE with 3 tabs: all disconnected, one push")
tabs = {"a": "sf_a", "b": "sf_b", "c": "sf_c"}
w = tmux_watch.Watch()
out = [w.observe(GONE, set(), tabs, {x: st("idle") for x in tabs}) for _ in range(3)]
check("every tab is flagged on the second check", out[1] == (["a", "b", "c"], [], []) and out[2] == ([], [], []),
      out)
check("none is treated as an ended tab", not w.ended, w.ended)

print("6. server GONE with one idle tab: the last tab exited, ended")
tabs = {"a": "sf_a"}
w, (newly, _back, ended) = run(tabs, {"a": st("idle")}, missing=("a",), status=GONE)
check("it ends, nothing is flagged", ended == ["a"] and not newly and not w.flagged, (newly, ended, w.flagged))
print("   server GONE with one working tab: killed while working")
w, (newly, _back, ended) = run(tabs, {"a": st("working")}, missing=("a",), status=GONE)
check("it is flagged", newly == ["a"] and not ended, (newly, ended))

print("7. no statuses: the old rule still holds")
tabs = {"a": "sf_a", "b": "sf_b", "c": "sf_c"}
w = tmux_watch.Watch()
w.observe(OK, {"sf_a", "sf_b", "sf_c"}, tabs)
first, second = w.observe(OK, {"sf_a"}, tabs), w.observe(OK, {"sf_a"}, tabs)
check("two sessions going in one pass are an incident (flagged on the second check)",
      first == ([], [], []) and second == (["b", "c"], [], []), (first, second))
w = tmux_watch.Watch()
w.observe(OK, {"sf_a", "sf_b", "sf_c"}, tabs)
out = [w.observe(OK, {"sf_a", "sf_b"}, tabs) for _ in range(4)]
check("a single exit is quiet (ended, never flagged)",
      all(o == ([], [], []) for o in out) and w.ended == {"c"}, (out, w.ended))

print("8. a tab whose session comes back is watched again")
tabs = {"a": "sf_a"}
w, _ = run(tabs, {"a": st("idle")}, missing=("a",))
check("it ended", w.ended == {"a"}, w.ended)
w.observe(OK, {"sf_a"}, tabs, {"a": st("idle")})
check("with a session again it is not ended any more", not w.ended, w.ended)
w, (newly, _back, ended) = run(tabs, {"a": st("working")}, missing=("a",))
check("and a working tab that then vanishes is an incident", newly == ["a"] and not ended, (newly, ended))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)