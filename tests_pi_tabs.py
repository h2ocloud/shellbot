#!/usr/bin/env python3
"""Two pi tabs in one cwd must not read each other's conversation.

pi writes one JSONL per conversation into `<sessions>/<cwd-slug>/<ISO>_<id>.jsonl` and keeps no
record of which tab wrote it, so the old rule ("the newest file this process created") gave both
tabs the same file. ShellFrame now pins `--session-id <uuid>` on every pi tab it starts and matches
the tab to `<ISO>_<id>.jsonl`; the tests here cover the pinning, the id lookup, the `/new` takeover
and the fallback for a tab that was started before the pinning existed.

pi writes no record of which tab ran `/new`, so with two or more live pi tabs in one folder no tab
follows a new file: it keeps what it held (its "hold"). With one tab in the folder the v0.75.1 rule runs
every round, so nothing a one-tab folder shows differs from v0.75.1. Nothing is persisted.

Temp folders and fake Session objects only: no real pi, no real ~/.pi.

Run: .venv/bin/python tests_pi_tabs.py
"""
import os
import sys
import tempfile
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent_status as A
import launch_cmd
import pi_tabs

ID_A = "11111111-1111-4111-8111-111111111111"
ID_B = "22222222-2222-4222-8222-222222222222"
ID_C = "33333333-3333-4333-8333-333333333333"
START = 1_000_000.0            # the fake process start epoch (1970-01-12T13:46:40Z)


def _iso(epoch):
    """pi's own file-name stamp: `2026-08-28T14-24-15-712Z`."""
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H-%M-%S-") + \
        "%03dZ" % int(round((epoch % 1) * 1000))


class Tree:
    """A temp pi sessions tree with two tabs in one cwd. Nothing touches the real ~/.pi."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="sf_pi_tabs_")
        self.cwd = os.path.join(self.root, "work")
        os.makedirs(self.cwd, exist_ok=True)
        self.slug = os.path.join(self.root, "sessions", pi_tabs.cwd_slug(self.cwd))
        os.makedirs(self.slug, exist_ok=True)
        self.saved = (A.PI_SESSIONS, A._tmux_pane_pid, A._proc_start_epoch)
        A.PI_SESSIONS = os.path.join(self.root, "sessions")
        A._tmux_pane_pid = lambda name: 4242
        A._proc_start_epoch = lambda pid: START
        self.owned = {}                  # live pi tabs: {tmux_name: pinned id or ""}
        self.now = START                 # the registry's clock
        self.saved_clock = getattr(pi_tabs, "_now", None)
        pi_tabs._now = lambda: self.now
        pi_tabs.reset()

    def restore(self):
        A.PI_SESSIONS, A._tmux_pane_pid, A._proc_start_epoch = self.saved
        if self.saved_clock is not None:
            pi_tabs._now = self.saved_clock
        pi_tabs.reset()

    def write(self, fid, created, mtime, model="m"):
        """A pi session file for *fid*, named as pi names it, with the given creation and mtime."""
        path = os.path.join(self.slug, f"{_iso(created)}_{fid}.jsonl")
        with open(path, "w") as fh:
            fh.write('{"type": "model_change", "provider": "p", "modelId": "%s"}\n' % model)
        os.utime(path, (mtime, mtime))
        return path

    def tab(self, tmux_name, fid=None):
        """A fake worker (and the fake Session attribute main.py fills) for a pi tab."""
        cmd = f"pi --session-id {fid}" if fid else "pi"
        return {"cmd": cmd, "cwd": self.cwd, "tmux_name": tmux_name, "sid": tmux_name}

    def round(self):
        """What main._note_pi_tabs does each round: the whole live set, with each tab's folder."""
        pi_tabs.note_tabs({n: {"id": i, "cwd": self.cwd} for n, i in self.owned.items()})

    def resolve(self, worker):
        self.round()
        return A._pi_session_file(worker)

    def hold(self, name):
        return pi_tabs.live_tabs().get(name, {}).get("hold", "")

    def name(self, path):
        return os.path.basename(path) if path else ""


# ── 1. two pi tabs in one cwd, alternating writes: each keeps its own file ──
def test_two_tabs_keep_their_own_files():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        b = t.write(ID_B, START + 20, START + 20)
        t.owned = {"sf_a": ID_A, "sf_b": ID_B}
        # alternating writes: B is the one written last, so "newest mtime" would give B both tabs
        os.utime(a, (START + 30, START + 30))
        os.utime(b, (START + 40, START + 40))
        os.utime(a, (START + 50, START + 50))
        wa, wb = t.tab("sf_a", ID_A), t.tab("sf_b", ID_B)
        assert t.resolve(wa) == a, t.resolve(wa)
        assert t.resolve(wb) == b, t.resolve(wb)
        os.utime(b, (START + 60, START + 60))
        assert t.resolve(wa) == a and t.resolve(wb) == b
    finally:
        t.restore()


# ── 2. a pinned tab finds its file by id even when another file is newer; one with no file shows none ──
def test_pinned_tab_uses_its_id_not_the_newest_file():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        # an older conversation, resumed by another tab: written after this process started, newer
        # than the pinned tab's own file, and its id belongs to nobody here
        other = t.write("99999999-9999-4999-8999-999999999999", START - 500, START + 50)
        t.owned = {"sf_a": ID_A}
        assert t.resolve(t.tab("sf_a", ID_A)) == a, t.resolve(t.tab("sf_a", ID_A))
        # a pinned tab that has not written its file yet, with another tab in the folder: nothing (never a
        # conversation of someone else's); an unpinned tab takes the old rule
        assert t.resolve(t.tab("sf_b", ID_B)) is None, t.resolve(t.tab("sf_b", ID_B))
        assert t.resolve(t.tab("sf_old")) == other, t.resolve(t.tab("sf_old"))
    finally:
        t.restore()


# ── 3. /new inside the tab: followed when the tab is alone in its folder ──
#      (it used to be followed with two tabs live too, which handed A's /new to B; see tests 11-)
def test_new_conversation_in_the_tab_takes_over():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        t.owned = {"sf_a": ID_A}
        wa = t.tab("sf_a", ID_A)
        assert t.resolve(wa) == a
        # /new in tab A: pi starts a new conversation in a new file, and the old one stays
        c = t.write(ID_C, START + 20, START + 20)
        assert t.resolve(wa) == c, t.resolve(wa)
    finally:
        t.restore()


# ── 4. an unpinned tab (started before the pinning) never takes a file another live tab owns ──
def test_unpinned_tab_avoids_a_file_another_tab_owns():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        # a conversation of its own, resumed after this process started, and owned by nobody here
        u = t.write("88888888-8888-4888-8888-888888888888", START - 500, START + 50)
        t.owned = {"sf_a": ID_A}
        old = t.tab("sf_old")
        assert t.resolve(old) == u, t.resolve(old)          # not the file sf_a owns
        assert t.resolve(t.tab("sf_a", ID_A)) == a, t.resolve(t.tab("sf_a", ID_A))
        t.owned = {}
        assert t.resolve(old) == u, t.resolve(old)
    finally:
        t.restore()


# ── 5. a tab that closed stops keeping its file away from the others ──
def test_a_closed_tab_frees_its_file():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        t.owned = {"sf_a": ID_A}
        assert t.resolve(t.tab("sf_old")) is None
        t.owned = {}                                        # sf_a closed
        assert t.resolve(t.tab("sf_old")) == a, t.resolve(t.tab("sf_old"))
    finally:
        t.restore()


# ── 6. the id is read out of the file name and out of the launch command ──
def test_id_helpers():
    assert pi_tabs.file_id("2026-08-28T14-24-15-712Z_01a048c1-2222-4333-8444-abcdef123456.jsonl") == \
        "01a048c1-2222-4333-8444-abcdef123456"
    assert pi_tabs.file_id("not-a-session.jsonl") == ""
    assert pi_tabs.pinned_id(f"pi --model x --session-id {ID_A}") == ID_A
    assert pi_tabs.pinned_id(f"pi --session-id={ID_A.upper()}") == ID_A
    assert pi_tabs.pinned_id("pi --continue") == ""
    assert pi_tabs.pinned_id("pip install x") == ""


# ── 7. the spawn-time pinning ──
def test_slug_is_pis_own_rule():
    # pi: drop one leading / or \, every /, \ and : becomes -, wrapped in -- (checked against pi's
    # own folders: a Windows home C:\Users\name is --C--Users-name--)
    assert pi_tabs.slug_of("/Users/alice/proj") == "--Users-alice-proj--"
    assert pi_tabs.slug_of("C:\\Users\\alice\\proj") == "--C--Users-alice-proj--", pi_tabs.slug_of("C:\\Users\\alice\\proj")
    assert ":" not in pi_tabs.cwd_slug(os.getcwd()) and "\\" not in pi_tabs.cwd_slug(os.getcwd())


def test_pin_at_spawn():
    cmd, sid = launch_cmd.pin_pi_session_id("pi")
    assert cmd == f"pi --session-id {sid}" and sid, cmd
    cmd, sid = launch_cmd.pin_pi_session_id("sf-pi-spark --model x --append-system-prompt /p.md")
    assert cmd.endswith(f"--session-id {sid}") and sid, cmd
    assert launch_cmd.pin_pi_session_id(f"pi --session-id {ID_A}") == (f"pi --session-id {ID_A}", ID_A)
    for keep in ("pi --continue", "pi --resume x", "pi --no-session", "pi --session f.jsonl",
                 "pi --fork g.jsonl", "claude --model haiku", "pip install x", "codex"):
        assert launch_cmd.pin_pi_session_id(keep) == (keep, ""), keep
    # a cd / env prefix stays in front
    cmd, sid = launch_cmd.pin_pi_session_id("cd ~/w && pi")
    assert cmd == f"cd ~/w && pi --session-id {sid}" and sid, cmd


def test_pin_inside_a_shell_wrapper():
    cmd, sid = launch_cmd.pin_pi_session_id("zsh -lc 'pi'")
    assert cmd == f"zsh -lc 'pi --session-id {sid}'" and sid, cmd
    # the id goes inside the quotes: after them it would be the shell's own $0/$1
    cmd, sid = launch_cmd.pin_pi_session_id("zsh -lc 'sf-pi-spark --model x'")
    assert cmd == f"zsh -lc 'sf-pi-spark --model x --session-id {sid}'" and sid, cmd
    for keep in ("zsh -lc 'pi --continue'", "zsh -lc 'pi | tee log'", "zsh -lc 'claude'",
                 "zsh -lc 'pi --session-id %s'" % ID_A):
        assert launch_cmd.pin_pi_session_id(keep) == (keep, ""), keep


# ── 8. a relaunch on `--session <file>` must not keep the pin: pi refuses both at once ──
def test_relaunch_on_a_file_drops_the_pin():
    out = launch_cmd.pi_with_session(f"pi --session-id {ID_A}", "/x/s.jsonl")
    assert "--session-id" not in out, out
    assert out == "pi --session /x/s.jsonl", out


# ── 9. the wiring: main.py pins at spawn, stores the id and puts it in the manifest ──
def test_main_is_wired():
    here = os.path.dirname(os.path.abspath(__file__))
    src = open(os.path.join(here, "main.py"), encoding="utf-8").read()
    assert "launch_cmd.pin_pi_session_id(self.cmd)" in src
    assert 'entry["pi_session_id"] = s.pi_session_id' in src
    assert "pi_tabs.note_tabs(owned)" in src
    assert "pi_tabs.pinned_id(cmd)" in src


# ── 10. every live pi tab is registered with its folder, and a tab that closed drops out ──
def test_live_tabs_are_registered():
    import main
    api = main.Api.__new__(main.Api)

    class Tab:
        def __init__(self, cmd, tmux, pid, cwd="/work/x"):
            self.cmd, self._tmux_name, self.pi_session_id, self.cwd = cmd, tmux, pid, cwd

    api.sessions = {"s1": Tab(f"pi --session-id {ID_A}", "sf_a", ID_A),
                    "s2": Tab(f"pi --session-id {ID_B}", "sf_b", ID_B),
                    "s3": Tab("claude --model haiku", "sf_c", ""),
                    "s4": Tab("pi", "sf_d", "")}
    try:
        api._note_pi_tabs()
        reg = pi_tabs.live_tabs()
        assert set(reg) == {"sf_a", "sf_b", "sf_d"}, reg
        assert reg["sf_a"]["id"] == ID_A and reg["sf_d"]["id"] == "", reg
        assert reg["sf_a"]["slug"] == pi_tabs.cwd_slug("/work/x"), reg
        assert all(e["hold"] == "" for e in reg.values()), reg             # nothing held before a match
        api.sessions.pop("s2")
        api._note_pi_tabs()
        assert set(pi_tabs.live_tabs()) == {"sf_a", "sf_d"}, pi_tabs.live_tabs()
    finally:
        pi_tabs.reset()


def _three_tabs(t):
    """A and B pinned, C an unpinned tab started before pinning existed (it resumed an older conversation,
    so its file was created long before the process); each has written its file and been resolved once,
    so every tab has its anchor."""
    a = t.write(ID_A, START + 10, START + 10)
    b = t.write(ID_B, START + 20, START + 20)
    c = t.write(ID_C, START - 500, START + 25)
    t.owned = {"sf_a": ID_A, "sf_b": ID_B, "sf_c": ""}
    ws = {"a": t.tab("sf_a", ID_A), "b": t.tab("sf_b", ID_B), "c": t.tab("sf_c")}
    got = [t.resolve(ws[k]) for k in "abc"]
    assert got == [a, b, c], got
    return a, b, c, ws


# ── 11. three tabs in one folder, A runs /new: nobody follows it ──
def test_three_tabs_nobody_follows_a_new():
    t = Tree()
    try:
        a, b, c, ws = _three_tabs(t)
        t.now = START + 30
        n = t.write("44444444-4444-4444-8444-444444444444", START + 40, START + 40)   # A's /new, written last
        wrong = {k: t.name(t.resolve(ws[k])) for k, want in (("a", a), ("b", b), ("c", c))
                 if t.resolve(ws[k]) != want}
        assert not wrong, "tabs that moved to another file: " + repr(wrong)
        # the relaunch after an account switch and the conversation view ask the same function
        import agent_pi
        assert agent_pi.turns(ws["b"]) == [] and A._pi_session_file(ws["b"]) == b
        assert n not in (t.hold("sf_a"), t.hold("sf_b"), t.hold("sf_c"))
    finally:
        t.restore()


# ── 12. one tab alone in its folder: /new is followed ──
def test_alone_tab_follows_its_new():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        t.owned = {"sf_a": ID_A}
        wa = t.tab("sf_a", ID_A)
        assert t.resolve(wa) == a
        t.now = START + 30
        n = t.write(ID_C, START + 40, START + 40)
        assert t.resolve(wa) == n, t.name(t.resolve(wa))
        assert t.hold("sf_a") == n
    finally:
        t.restore()


# ── 13. M4 case 1: A and B live, A wrote last, A closes: B does not move to A's file ──
def test_closing_tab_leaves_its_file_to_nobody():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        b = t.write(ID_B, START + 20, START + 20)
        t.owned = {"sf_a": ID_A, "sf_b": ID_B}
        wa, wb = t.tab("sf_a", ID_A), t.tab("sf_b", ID_B)
        assert t.resolve(wa) == a and t.resolve(wb) == b
        os.utime(a, (START + 50, START + 50))              # A wrote last
        t.now = START + 55
        n = t.write(ID_C, START + 58, START + 58)          # A's /new a moment before it closed
        t.now = START + 60
        t.owned = {"sf_b": ID_B}                           # A closed
        assert t.resolve(wb) == b, t.name(t.resolve(wb))
        # a /new in B from now on is followed: B is alone
        t.now = START + 70
        m = t.write("55555555-5555-4555-8555-555555555555", START + 80, START + 80)
        assert t.resolve(wb) == m, t.name(t.resolve(wb))
        assert n != m
    finally:
        t.restore()


# ── 14. M4 case 2: two tabs already in the folder at the first match: a guess is shown, never held ──
def test_ambiguous_match_is_shown_but_not_held():
    t = Tree()
    try:
        u1 = t.write(ID_A, START + 10, START + 30)
        u2 = t.write(ID_B, START + 20, START + 20)
        t.owned = {"sf_u1": "", "sf_u2": ""}
        w1, w2 = t.tab("sf_u1"), t.tab("sf_u2")
        assert t.resolve(w1) == u1                          # newest of two: a guess
        assert t.resolve(w2) == u1
        assert t.hold("sf_u1") == "" and t.hold("sf_u2") == ""
        t.now = START + 40
        t.owned = {"sf_u1": ""}                             # u2's tab closed: u1 is alone, the v0.75.1 rule runs on
        # the files nobody has: both were made while the folder was shared, so neither is u1's until it writes again
        assert t.resolve(w1) is None, t.name(t.resolve(w1))
        os.utime(u1, (START + 50, START + 50))
        t.now = START + 51
        assert t.resolve(w1) == u1 and t.hold("sf_u1") == u1
    finally:
        t.restore()


# ── 15. M4 case 3: a held file that is gone falls back to the tab's own, alone and shared ──
def test_a_held_file_that_is_gone_falls_back():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        t.owned = {"sf_a": ID_A}
        wa = t.tab("sf_a", ID_A)
        n = t.write(ID_C, START + 30, START + 30)
        assert t.resolve(wa) == n
        os.remove(n)
        assert t.resolve(wa) == a, t.name(t.resolve(wa))
        m = t.write("66666666-6666-4666-8666-666666666666", START + 40, START + 40)
        assert t.resolve(wa) == m
        t.now = START + 45
        t.owned = {"sf_a": ID_A, "sf_b": ID_B}              # shared now: A holds m
        assert t.resolve(wa) == m
        os.remove(m)
        assert t.resolve(wa) == a and t.hold("sf_a") == a, t.name(t.resolve(wa))
    finally:
        t.restore()


# ── 16. M4 case 4: A alone follows its /new, then B opens in the folder: A stays on it ──
def test_a_second_tab_does_not_pull_an_alone_tab_off_its_new():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        t.owned = {"sf_a": ID_A}
        wa = t.tab("sf_a", ID_A)
        assert t.resolve(wa) == a
        n = t.write(ID_C, START + 30, START + 30)
        assert t.resolve(wa) == n and t.hold("sf_a") == n
        t.now = START + 40
        b = t.write(ID_B, START + 45, START + 45)           # B opens in the same folder and starts writing
        t.owned = {"sf_a": ID_A, "sf_b": ID_B}
        wb = t.tab("sf_b", ID_B)
        assert t.resolve(wa) == n, t.name(t.resolve(wa))
        assert t.resolve(wb) == b, t.name(t.resolve(wb))
        os.utime(n, (START + 60, START + 60))
        assert t.resolve(wa) == n and t.resolve(wb) == b
    finally:
        t.restore()


# ── 17. app restart: nothing was persisted; an alone tab gets the v0.75.1 rule again ──
def test_restart_reruns_the_rule():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        t.owned = {"sf_a": ID_A}
        wa = t.tab("sf_a", ID_A)
        n = t.write(ID_C, START + 30, START + 30)
        assert t.resolve(wa) == n
        t.now = START + 500                                 # the app restarts; the pi process lives on
        pi_tabs.reset()
        assert t.resolve(wa) == n, t.name(t.resolve(wa))
        os.utime(a, (START + 510, START + 510))             # /resume back to its first conversation
        assert t.resolve(wa) == a
    finally:
        t.restore()


# ── 18. the old {tmux_name: id} form still registers ids (no folder: it never counts as sharing one) ──
def test_old_note_tabs_form_still_works():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        u = t.write("88888888-8888-4888-8888-888888888888", START - 500, START + 50)
        pi_tabs.note_tabs({"sf_a": ID_A})
        assert A._pi_session_file(t.tab("sf_old")) == u
        assert A._pi_session_file(t.tab("sf_a", ID_A)) == a
    finally:
        t.restore()


# ── 20. a pinned tab that has not written yet does not take A's /new, and keeps its own file once it exists ──
def test_idle_pinned_tab_does_not_adopt_a_new_file():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        t.owned = {"sf_a": ID_A, "sf_b": ID_B}
        wa, wb = t.tab("sf_a", ID_A), t.tab("sf_b", ID_B)
        assert t.resolve(wa) == a and t.resolve(wb) is None
        t.now = START + 20
        n = t.write(ID_C, START + 30, START + 30)           # A's /new while B is still idle
        assert t.resolve(wb) is None, t.name(t.resolve(wb))
        assert t.hold("sf_b") == ""
        assert t.resolve(wa) == a
        b = t.write(ID_B, START + 40, START + 40)           # B's first message
        assert t.resolve(wb) == b, t.name(t.resolve(wb))
        assert t.hold("sf_b") == b and n != b
    finally:
        t.restore()


# ── 21. a tab with no tmux (no process start to read): alone it follows /new, with another it does not ──
def test_tab_without_tmux_is_keyed_by_its_sid():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        t.owned = {"sf_w": ID_A}
        ww = dict(t.tab("sf_w", ID_A), tmux_name=None)
        assert t.resolve(ww) == a
        t.now = START + 20
        n = t.write(ID_C, START + 30, START + 30)
        assert t.resolve(ww) == n and t.hold("sf_w") == n
        t.owned = {"sf_w": ID_A, "sf_x": ID_B}                # a second tab opens
        t.now = START + 40
        m = t.write("77777777-7777-4777-8777-777777777777", START + 50, START + 50)
        assert t.resolve(ww) == n, t.name(t.resolve(ww))
    finally:
        t.restore()


# ── 19. nothing about the match is persisted: the manifest keeps the pinned id only ──
def test_nothing_is_persisted():
    here = os.path.dirname(os.path.abspath(__file__))
    src = open(os.path.join(here, "main.py"), encoding="utf-8").read()
    assert "pi_anchor" not in src and "persistable_anchor" not in src
    assert not hasattr(pi_tabs, "persistable_anchor")
    acc = open(os.path.join(here, "api_accounts.py"), encoding="utf-8").read()
    assert "agent_status._pi_session_file(self._worker_ctx(sid, old))" in acc


# ── 23. M4 12/9: alone, an outside pi writes X; the tab's own file written again brings it back (as v0.75.1) ──
def test_an_outside_pi_file_is_left_when_the_tab_writes_again():
    for pinned in (True, False):
        t = Tree()
        try:
            a = t.write(ID_A, START + 1, START + 10)
            t.owned = {"sf_a": ID_A if pinned else ""}
            wa = t.tab("sf_a", ID_A if pinned else None)
            t.now = START + 15                               # the app's registry starts after the tab's file
            assert t.resolve(wa) == a
            t.now = START + 25
            x = t.write("99999999-9999-4999-8999-999999999999", START + 20, START + 30)
            t.now = START + 31
            assert t.resolve(wa) == x                        # v0.75.1 shows it too: written last, made after start
            os.utime(a, (START + 40, START + 40))
            t.now = START + 41
            assert t.resolve(wa) == a, (pinned, t.name(t.resolve(wa)))
            os.utime(a, (START + 50, START + 50))
            t.now = START + 51
            assert t.resolve(wa) == a, (pinned, t.name(t.resolve(wa)))
        finally:
            t.restore()


# ── 24. alone, /new then /resume back to the first conversation: back to it (as v0.75.1) ──
def test_resume_back_to_the_first_conversation():
    t = Tree()
    try:
        a = t.write(ID_A, START + 1, START + 10)
        t.owned = {"sf_a": ID_A}
        wa = t.tab("sf_a", ID_A)
        t.now = START + 15
        assert t.resolve(wa) == a
        n = t.write(ID_C, START + 20, START + 30)
        t.now = START + 31
        assert t.resolve(wa) == n
        os.utime(a, (START + 40, START + 40))
        t.now = START + 41
        assert t.resolve(wa) == a, t.name(t.resolve(wa))
    finally:
        t.restore()


# ── 25. shared: a hold that was another pi's file is left once the tab's own file is written ──
def test_shared_tab_returns_to_its_own_file():
    t = Tree()
    try:
        a = t.write(ID_A, START + 1, START + 10)
        t.owned = {"sf_a": ID_A}
        wa = t.tab("sf_a", ID_A)
        x = t.write("99999999-9999-4999-8999-999999999999", START + 20, START + 30)
        t.now = START + 31
        assert t.resolve(wa) == x
        b = t.write(ID_B, START + 41, START + 45)
        t.now = START + 46
        t.owned = {"sf_a": ID_A, "sf_b": ID_B}
        wb = t.tab("sf_b", ID_B)
        assert t.resolve(wa) == x and t.resolve(wb) == b
        os.utime(a, (START + 60, START + 60))
        assert t.resolve(wa) == a and t.resolve(wb) == b, t.name(t.resolve(wa))
    finally:
        t.restore()


# ── 26. a /new made while the folder was shared is nobody's after its tab closes, until written again ──
def test_a_file_made_while_shared_is_nobodys():
    t = Tree()
    try:
        a = t.write(ID_A, START + 1, START + 10)
        b = t.write(ID_B, START + 2, START + 12)
        t.owned = {"sf_a": ID_A, "sf_b": ID_B}
        wa, wb = t.tab("sf_a", ID_A), t.tab("sf_b", ID_B)
        t.now = START + 13
        assert t.resolve(wa) == a and t.resolve(wb) == b
        n = t.write(ID_C, START + 20, START + 30)            # B's /new
        t.now = START + 31
        assert t.resolve(wa) == a and t.resolve(wb) == b
        t.now = START + 35
        t.owned = {"sf_a": ID_A}                             # B closes
        assert t.resolve(wa) == a, t.name(t.resolve(wa))
        os.utime(n, (START + 50, START + 50))                # someone resumes it (pi -c, /resume): it is live again
        t.now = START + 51
        assert t.resolve(wa) == n
    finally:
        t.restore()


# ── 28. KNOWN LIMIT (pinned as it is, not wanted): an unpinned tab that joins a shared folder before writing anything ──
# C opens with `pi --resume` or `pi -c` (no pinned id) while pinned A works in the folder, and has not sent anything. A
# runs /new and writes N, the only file written since C started, so C shows N and holds it; nothing lets C off N while
# the folder stays shared, also after C writes the conversation it resumed (v0.75.1 went back to it then). Switching C's
# account restarts it on N, A's file. Holding that one candidate is what keeps an unpinned tab that has a file of its own
# on it when another tab runs /new (test 11); telling the two apart needs a record of which tab wrote which file
# (v0.75.3, with the pi extension). When that is done, this test is changed to expect C back on its own file.
def test_known_limit_unpinned_newcomer_held_to_another_tabs_new():
    t = Tree()
    try:
        a = t.write(ID_A, START + 1, START + 10)
        t.owned = {"sf_a": ID_A}
        wa = t.tab("sf_a", ID_A)
        t.now = START + 11
        assert t.resolve(wa) == a
        old = t.write(ID_C, START - 500, START - 400)        # the conversation C resumes, untouched since long ago
        A._proc_start_epoch = lambda pid: START + 50         # C's process starts now
        t.owned = {"sf_a": ID_A, "sf_c": ""}
        wc = t.tab("sf_c")
        t.now = START + 51
        assert t.resolve(wc) is None
        n = t.write("44444444-4444-4444-8444-444444444444", START + 60, START + 70)   # A's /new
        t.now = START + 71
        assert t.resolve(wa) == a
        assert t.resolve(wc) == n                            # the only file written since C started: shown and held
        os.utime(old, (START + 80, START + 80))              # C sends its first message: its resumed file is written
        t.now = START + 81
        assert t.resolve(wc) == n, t.name(t.resolve(wc))     # the known limit: C stays on A's N
        assert t.resolve(wa) == a
        t.owned = {"sf_c": ""}                               # A closes: the folder is C's alone, the v0.75.1 rule again
        t.now = START + 90
        assert t.resolve(wc) == old, t.name(t.resolve(wc))
    finally:
        t.restore()


# ── 27. KNOWN LIMIT (pinned as it is, not wanted): an old unpinned tab C, an app restart while the folder is shared ──
# C was alone, pinned A and B opened, A ran /new (N). Without a restart nobody shows N. After a restart nothing tells
# C which file is its own (it has no pinned id and nothing is saved), so the v0.75.1 rule guesses: C shows N, A's
# conversation, whenever N was written last. Same as v0.75.1. A record of which tab wrote which file is what turns
# this around; when it does, this test is changed to expect C on its own file.
def test_known_limit_unpinned_tab_after_a_restart_in_a_shared_folder():
    t = Tree()
    try:
        c0 = t.write("c0c0c0c0-0000-4000-8000-000000000000", START - 998, START - 950)
        c = t.write("cccccccc-cccc-4ccc-8ccc-cccccccccccc", START - 940, START - 910)
        t.owned = {"sf_c": ""}
        wc, wa, wb = t.tab("sf_c"), t.tab("sf_a", ID_A), t.tab("sf_b", ID_B)
        A._proc_start_epoch = lambda pid: START - 1000          # C's process is older than the folder's other tabs
        t.now = START - 900
        assert t.resolve(wc) == c
        a = t.write(ID_A, START + 1, START + 2)
        b = t.write(ID_B, START + 1.5, START + 3)
        t.now = START + 4
        t.owned = {"sf_c": "", "sf_a": ID_A, "sf_b": ID_B}
        assert [t.resolve(w) for w in (wc, wa, wb)] == [c, a, b]
        n = t.write("99999999-9999-4999-8999-999999999999", START + 100, START + 200)   # A's /new
        t.now = START + 201
        assert [t.resolve(w) for w in (wc, wa, wb)] == [c, a, b]          # without a restart: nobody shows N
        pi_tabs.reset()                                                    # the app restarts, the folder still shared
        t.now = START + 300
        assert t.resolve(wc) == n, t.name(t.resolve(wc))                   # the known limit: C shows A's N
        assert t.resolve(wa) == a and t.resolve(wb) == b
        os.utime(c, (START + 400, START + 400))
        t.now = START + 401
        assert t.resolve(wc) == c                                          # C's own file written: back on it
        os.utime(n, (START + 500, START + 500))
        t.now = START + 501
        assert t.resolve(wc) == n                                          # N written last again: C guesses N again
        assert c0 != n
    finally:
        t.restore()


if __name__ == "__main__":
    fails = []
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:
                print(f"FAIL {name}: {type(e).__name__}: {e}")
                fails.append(name)
    print(f"\n=== {'ALL PASS' if not fails else f'{len(fails)} FAILED'} ===")
    raise SystemExit(1 if fails else 0)