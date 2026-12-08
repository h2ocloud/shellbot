#!/usr/bin/env python3
"""Two pi tabs in one cwd must not read each other's conversation.

pi writes one JSONL per conversation into `<sessions>/<cwd-slug>/<ISO>_<id>.jsonl` and keeps no
record of which tab wrote it, so the old rule ("the newest file this process created") gave both
tabs the same file. ShellFrame now pins `--session-id <uuid>` on every pi tab it starts and matches
the tab to `<ISO>_<id>.jsonl`; the tests here cover the pinning, the id lookup, the `/new` takeover
and the fallback for a tab that was started before the pinning existed.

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
        self.owned = {}

    def restore(self):
        A.PI_SESSIONS, A._tmux_pane_pid, A._proc_start_epoch = self.saved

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

    def resolve(self, worker):
        pi_tabs.note_tabs(self.owned)
        return A._pi_session_file(worker)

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


# ── 2. a pinned tab finds its file by id even when another file is newer ──
def test_pinned_tab_uses_its_id_not_the_newest_file():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        # an older conversation, resumed by another tab: written after this process started, newer
        # than the pinned tab's own file, and its id belongs to nobody here
        other = t.write("99999999-9999-4999-8999-999999999999", START - 500, START + 50)
        t.owned = {"sf_a": ID_A}
        assert t.resolve(t.tab("sf_a", ID_A)) == a, t.resolve(t.tab("sf_a", ID_A))
        assert t.resolve(t.tab("sf_b", ID_B)) == other, t.resolve(t.tab("sf_b", ID_B))
    finally:
        t.restore()


# ── 3. /new inside the tab: a file created after the process started takes over ──
def test_new_conversation_in_the_tab_takes_over():
    t = Tree()
    try:
        a = t.write(ID_A, START + 10, START + 10)
        b = t.write(ID_B, START + 30, START + 30)
        t.owned = {"sf_a": ID_A, "sf_b": ID_B}
        wa, wb = t.tab("sf_a", ID_A), t.tab("sf_b", ID_B)
        assert t.resolve(wa) == a and t.resolve(wb) == b
        # /new in tab A: pi starts a new conversation in a new file, and the old one stays
        c = t.write(ID_C, START + 20, START + 20)
        assert t.resolve(wa) == c, t.resolve(wa)
        # tab B never left its conversation: it does not follow A's /new
        assert t.resolve(wb) == b, t.resolve(wb)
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


# ── 10. every live pi tab is registered, and a tab that closed drops out ──
def test_live_tabs_are_registered():
    import main
    api = main.Api.__new__(main.Api)

    class Tab:
        def __init__(self, cmd, tmux, pid):
            self.cmd, self._tmux_name, self.pi_session_id = cmd, tmux, pid

    api.sessions = {"s1": Tab(f"pi --session-id {ID_A}", "sf_a", ID_A),
                    "s2": Tab(f"pi --session-id {ID_B}", "sf_b", ID_B),
                    "s3": Tab("claude --model haiku", "sf_c", "")}
    try:
        api._note_pi_tabs()
        assert pi_tabs._PI_TAB_IDS == {"sf_a": ID_A, "sf_b": ID_B}, pi_tabs._PI_TAB_IDS
        api.sessions.pop("s2")
        api._note_pi_tabs()
        assert pi_tabs._PI_TAB_IDS == {"sf_a": ID_A}, pi_tabs._PI_TAB_IDS
    finally:
        pi_tabs.note_tabs({})


if __name__ == "__main__":
    fails = []
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as e:
                print(f"FAIL {name}: {e}")
                fails.append(name)
    print(f"\n=== {'ALL PASS' if not fails else f'{len(fails)} FAILED'} ===")
    raise SystemExit(1 if fails else 0)