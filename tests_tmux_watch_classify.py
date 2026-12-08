#!/usr/bin/env python3
"""The classifier in tmux_watch.Watch: a vanished tab is judged by the last status the status monitor
saw for it, and it ends normally only when it went alone, with the server answering throughout.

  - one tab, last status working  -> killed while working: disconnected + one push
  - one tab, last status idle     -> ended normally: no banner, no push
  - one tab, last status decision -> waiting for a choice (or a tool running after Allow), not an end:
    disconnected + one push
  - two idle tabs in one pass     -> kept, both disconnected, one push (the v0.75.0 rule: a kill takes many)
  - one working + one idle        -> both disconnected, one push
  - server GONE, 3 tabs           -> all disconnected, one push
  - server GONE, one idle tab      -> the last tab exited or the server was killed: kept, flagged quietly
    (a decision tab: flagged with a push)
  - no known state / unknown / stuck -> kept and flagged (never dropped on a guess)
  - a late SessionEnd (working, then done before the flag) -> ended, not a ghost
  - no statuses (old callers)      -> the old rule: a single exit is quiet, 2+ in one pass is an incident
  - 14: the review's scenarios A-F and C1 (server answering or GONE then a new server, idle tabs in a
    row), and G (a tab that went missing beside another is never ended later)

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

print("3. two idle tabs in the same pass: kept, one incident (a kill can take many idle tabs at once)")
tabs = {"a": "sf_a", "b": "sf_b"}
w, (newly, _back, ended) = run(tabs, {"a": st("idle"), "b": st("idle")}, missing=("a", "b"))
check("both are flagged together (one push), none ends",
      sorted(newly) == ["a", "b"] and not ended and w.flagged == {"a", "b"} and not w.quiet, (newly, ended, w.flagged))

print("4. one working + one idle in one pass: one incident, both kept")
tabs = {"a": "sf_a", "b": "sf_b"}
w, (newly, _back, ended) = run(tabs, {"a": st("working"), "b": st("idle")}, missing=("a", "b"))
check("both are flagged, the idle one does not end", sorted(newly) == ["a", "b"] and not ended, (newly, ended))
check("one incident (flagged on the same check)", w.flagged == {"a", "b"}, w.flagged)

print("5. server GONE with 3 tabs: all disconnected, one push")
tabs = {"a": "sf_a", "b": "sf_b", "c": "sf_c"}
w = tmux_watch.Watch()
out = [w.observe(GONE, set(), tabs, {x: st("idle") for x in tabs}) for _ in range(3)]
check("every tab is flagged on the second check", out[1] == (["a", "b", "c"], [], []) and out[2] == ([], [], []),
      out)
check("none is treated as an ended tab", not w.ended, w.ended)

print("6. server GONE with one idle tab: kept, flagged without a notice")
tabs = {"a": "sf_a"}
w, (newly, _back, ended) = run(tabs, {"a": st("idle")}, missing=("a",), status=GONE)
check("it is flagged (banner, kept in the manifest), never ended", newly == ["a"] and not ended and not w.ended,
      (newly, ended, w.ended))
check("and it is quiet (no push)", w.quiet == {"a"}, w.quiet)
print("   server GONE with one working tab: killed while working")
w, (newly, _back, ended) = run(tabs, {"a": st("working")}, missing=("a",), status=GONE)
check("it is flagged", newly == ["a"] and not ended, (newly, ended))
print("   server GONE with one tab waiting at a choice (decision): flagged with a notice")
w, (newly, _back, ended) = run(tabs, {"a": st("decision")}, missing=("a",), status=GONE)
check("it is flagged and not quiet", newly == ["a"] and not ended and not w.quiet, (newly, ended, w.quiet))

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

print("9. no known state: kept and flagged, never ended")
tabs = {"a": "sf_a"}
for label, sts in (("no entry", {}), ("state None", {"a": {"state": None}}), ("state unknown", {"a": st("unknown")}),
                   ("state stuck", {"a": st("stuck")})):
    w, (newly, _back, ended) = run(tabs, sts, missing=("a",))
    check(f"{label}: flagged with a notice, not ended", newly == ["a"] and not ended and not w.ended and not w.quiet,
          (newly, ended, w.ended, w.quiet))
print("10. done ends normally; decision (waiting for a choice) is not an end")
w, (newly, _back, ended) = run(tabs, {"a": st("done")}, missing=("a",))
check("done: ended, never flagged", ended == ["a"] and not newly, (newly, ended))
w, (newly, _back, ended) = run(tabs, {"a": st("decision")}, missing=("a",))
check("decision, alone, server answering: kept, flagged with a notice, never ended",
      newly == ["a"] and not ended and not w.ended and not w.quiet, (newly, ended, w.ended, w.quiet))
print("11. a late SessionEnd: working on the first miss, done before the flag")
w = tmux_watch.Watch()
w.observe(OK, {"sf_a"}, tabs, {"a": st("done")})
first = w.observe(OK, set(), tabs, {"a": st("working")})        # /exit sent UserPromptSubmit
second = w.observe(OK, set(), tabs, {"a": st("done")})          # then SessionEnd arrived
third = w.observe(OK, set(), tabs, {"a": st("done")})
check("first check: nothing yet", first == ([], [], []), first)
check("second check: ended, not flagged (no ghost, no push)", second == ([], [], ["a"]) and not w.flagged, (second, w.flagged))
check("third check: nothing more", third == ([], [], []), third)
print("12. forget_ended: a tab the caller could not mark yet is judged again")
w = tmux_watch.Watch()
out1 = w.observe(OK, set(), tabs, {"a": st("idle")})
w.forget_ended("a")
out2 = w.observe(OK, set(), tabs, {"a": st("idle")})
check("it is reported as ended again on the next check", out1[2] == ["a"] and out2[2] == ["a"], (out1, out2))
print("13. once flagged, a later idle state does not end it (only before the flag)")
w = tmux_watch.Watch()
for _ in range(3):
    w.observe(OK, set(), tabs, {"a": st("working")})
out = w.observe(OK, set(), tabs, {"a": st("idle")})
check("stays flagged", w.flagged == {"a"} and out == ([], [], []), (w.flagged, out))

print("14. the review's scenarios: what v0.75.0 kept must not be dropped")


def steps(tabs, states, rounds):
    """Each round: (status, session names present). Returns [(newly, ended, quiet)] per round."""
    w, out = tmux_watch.Watch(), []
    for status, names in rounds:
        newly, _back, ended = w.observe(status, set(names), tabs, {x: st(states.get(x)) for x in tabs})
        out.append((sorted(newly), sorted(ended), sorted(w.quiet)))
    return w, out


T3 = {"s1": "sf_s1", "s2": "sf_s2", "s3": "sf_s3"}
T5 = {f"s{i}": f"sf_s{i}" for i in range(1, 6)}
mixed = {"s1": "idle", "s2": "done", "s3": "working"}
w, out = steps(T3, mixed, [(OK, ["other"])] * 3)
check("A. idle, done, working vanish in one pass (server answers): all kept, one notice, none ends",
      out == [([], [], []), (["s1", "s2", "s3"], [], []), ([], [], [])] and not w.ended, out)
w, out = steps(T5, {f"s{i}": ("idle" if i % 2 else "done") for i in range(1, 6)}, [(OK, ["other"])] * 3)
check("B. five idle tabs vanish in one pass: all five kept, one notice",
      out[1] == ([f"s{i}" for i in range(1, 6)], [], []) and not any(o[1] for o in out) and not w.ended, out)
w, out = steps(T3, mixed, [(GONE, []), (OK, ["newsess"]), (OK, ["newsess"])])
check("C. server GONE, then a new server answers: all kept, one notice, none ends",
      out == [([], [], []), (["s1", "s2", "s3"], [], []), ([], [], [])] and not w.ended, out)
w, out = steps(T3, {"s1": "idle", "s2": "done", "s3": "idle"}, [(GONE, []), (OK, ["newsess"]), (OK, ["newsess"])])
check("D. the same with idle tabs only: all kept, one notice",
      out == [([], [], []), (["s1", "s2", "s3"], [], []), ([], [], [])] and not w.ended, out)
w, out = steps({"s1": "sf_s1"}, {"s1": "idle"}, [(GONE, []), (OK, ["newsess"]), (OK, ["newsess"])])
check("C1. the only tab, idle, server GONE then a new server: kept and flagged quietly (1-B), never ended",
      out == [([], [], []), (["s1"], [], ["s1"]), ([], [], ["s1"])] and not w.ended and w.flagged == {"s1"}, out)
w, out = steps(T3, mixed, [(OK, ["sf_s2", "sf_s3"])] * 3)
check("E. one idle tab exits alone, the others stay: it ends (no banner, no push)",
      out == [([], ["s1"], []), ([], [], []), ([], [], [])] and not w.flagged, out)
w, out = steps(T3, mixed, [(OK, ["sf_s2", "sf_s3"]), (OK, ["sf_s3"]), (OK, ["sf_s3"])])
check("F. two idle tabs exit one check apart: each ends",
      out == [([], ["s1"], []), ([], ["s2"], []), ([], [], [])] and not w.flagged, out)
w, out = steps(T3, {"s1": "decision", "s2": "idle", "s3": "working"}, [(OK, ["sf_s2", "sf_s3"])] * 3)
check("N. a tab waiting at a choice (decision) vanishes alone, the server answering: kept, one notice",
      out == [([], [], []), (["s1"], [], []), ([], [], [])] and not w.ended, out)
w, out = steps(T3, {"s1": "working", "s2": "idle", "s3": "working"},
               [(OK, ["sf_s2", "sf_s3"]), (OK, ["sf_s3"]), (OK, ["sf_s3"]), (OK, ["sf_s3"])])
check("G. an idle tab that went missing beside an unflagged one is never ended later (kept, flagged)",
      out == [([], [], []), (["s1"], [], []), (["s2"], [], []), ([], [], [])] and not w.ended, out)
w = tmux_watch.Watch()
w.observe(OK, {"sf_s1", "sf_s2", "sf_s3"}, T3, {x: st("working") for x in T3})
o1 = w.observe(OK, {"sf_s3"}, T3, {"s1": st("working"), "s2": st("working"), "s3": st("working")})
o2 = w.observe(OK, {"sf_s3"}, T3, {"s1": st("done"), "s2": st("working"), "s3": st("working")})
check("a late normal state does not end a tab that went missing with another",
      o1 == ([], [], []) and sorted(o2[0]) == ["s1", "s2"] and not o2[2] and not w.ended, (o1, o2))
one = {"s1": "sf_s1"}
w = tmux_watch.Watch()
w.observe(GONE, set(), one, {"s1": st("working")})
o2 = w.observe(OK, {"newsess"}, one, {"s1": st("done")})       # a new server, and a late normal state
check("a late normal state after a GONE check does not end the tab (kept, flagged)",
      o2 == (["s1"], [], []) and not w.ended, o2)
w = tmux_watch.Watch()
everyone = {x: st("idle") for x in T3}
w.observe(OK, {"sf_s3"}, T3, everyone)                          # s1 and s2 go missing together
w.observe(OK, {"sf_s1", "sf_s2", "sf_s3"}, T3, everyone)        # both come back before the flag
o3 = w.observe(OK, {"sf_s2", "sf_s3"}, T3, everyone)            # later s1 exits alone
check("a tab that came back is judged afresh: going missing beside another earlier does not count",
      o3 == ([], [], ["s1"]) and not w.flagged, (o3, w.flagged))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)