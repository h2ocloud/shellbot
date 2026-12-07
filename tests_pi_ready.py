#!/usr/bin/env python3
"""pi tab: when is it ready for the bot's opening brief (and when it is not).

Reported: a bot whose CLI is pi was woken. The brief never arrived while pi sat idle, the
person opened pi's model picker (`/model`), and then the brief was pasted into the picker's
search field ("No matching models"). Measured against the real CLI (pi 1.8.0, an isolated
tmux server, nothing submitted):

  1. pi's idle screen after start-up was NOT read as ready. Its editor is one row between two
     rules, holding only pi's own cursor, an inverse cell drawn as `\\x1b[0;7m \\x1b[0m`.
     composer_state only knew `\\x1b[7m`, so the box was "unknown" and no brief went in. The
     "extended-keys is off" warning above the editor changes nothing about this (same result
     with the warning, with tmux's other extended-keys warning, and with no warning at all).
  2. The picker WAS read as ready: its empty search line `> ` is what _AI_READY_RE's bare-prompt
     alternative matches, and the text typed into it matches its "Codex placeholder" one.

The fixtures keep the shape of the real captures (rules, glyphs, footer, indentation, ANSI
colours) with demo text. Claude Code and Codex screens must read as before.

Run: .venv/bin/python tests_pi_ready.py
"""

import os
import re
import tempfile
import threading
import time
import types

import bridge_telegram as _bt_log  # noqa: E402
_bt_log._LOG_FILE = os.path.join(tempfile.mkdtemp(prefix="sf-blog-"), "shellframe_bridge.log")
import main
import tab_delivery as td

A = main.Api
FAILED = []


def check(name, cond, detail=None):
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond or detail is None else f"  {detail}"))
    if not cond:
        FAILED.append(name)


W = 100
DIM_RULE = "\x1b[2m" + "─" * W + "\x1b[0m"          # pi's editor: a dim rule above and below
SEL_RULE = "\x1b[38;5;4m" + "─" * W + "\x1b[39m"      # a selector: a blue rule, in the editor's place
CURSOR = "\x1b[0;7m \x1b[0m"                          # pi 1.8.0's cursor cell
CWD = "\x1b[2m/demo/work\x1b[0m"
STATS = "\x1b[2m0.0%/200k (auto)" + " " * 60 + "demo-fast\x1b[0m"
BANNER = [
    " \x1b[38;2;228;138;122m\x1b[48;2;79;142;179m▀▀\x1b[49m▀▀█\x1b[39m  \x1b[2mv0.0.0\x1b[0m",
    " \x1b[38;2;79;142;179m█▀\x1b[39m \x1b[38;2;234;182;93m█\x1b[39m \x1b[2mescape interrupt · ctrl+c/ctrl+d clear/exit · / commands\x1b[0m",
    "\x1b[2m Model scope: demo-fast, demo-deep (Ctrl+P to cycle)\x1b[0m",
    "\x1b[38;5;3m[Context]\x1b[39m",
    "\x1b[2m  ~/.pi/agent/AGENTS.md\x1b[0m",
    "\x1b[38;5;3m[Skills]\x1b[39m",
    "\x1b[2m  demo-skill-a, demo-skill-b, demo-skill-c\x1b[0m",
]
WARN = ("\x1b[38;5;3m Warning: tmux extended-keys is off. Modified Enter keys may not work. "
        "Add `set -g extended-keys on` to ~/.tmux.conf and restart tmux.\x1b[39m")
BRIEF = "You are the demo bot. Read your notes first, then wait for the owner. " * 3


def screen(*rows):
    return "\n".join(["", *BANNER, "", *rows, ""])


def pi_editor(row=CURSOR, warn=True):
    return screen(*([WARN] if warn else []), DIM_RULE, row, DIM_RULE, CWD, STATS)


def model_picker(search="> " + CURSOR, result="\x1b[38;5;5m→ ✓ demo-fast\x1b[2m\x1b[39m (Demo Model A)\x1b[0m \x1b[2m[demo] · default\x1b[0m",
                 warn=True):
    return screen(*([WARN] if warn else []), SEL_RULE, "",
                  "\x1b[2m\x1b[39mScope: all | \x1b[0m\x1b[38;5;5mscoped\x1b[39m", "\x1b[2mtab scope (all/scoped)\x1b[0m", "",
                  search, "", result, "    demo-deep\x1b[2m (Demo Model B)\x1b[0m \x1b[2m[demo]\x1b[0m", "",
                  "\x1b[2m  Model Name: Demo Model A\x1b[0m", "", "\x1b[38;5;2m  Model catalogs refreshed.\x1b[39m", "",
                  "\x1b[2m  Enter to select · Ctrl+S to set as default · Escape/Ctrl+C to cancel\x1b[0m",
                  SEL_RULE, CWD, STATS)


IDLE_WARN, IDLE_NOWARN = pi_editor(), pi_editor(warn=False)
PICKER_EMPTY = model_picker()
PICKER_TEXT = model_picker(search="> demo-x" + CURSOR, result="  No matching models")
PICKER_BRIEF = model_picker(search="> " + BRIEF + CURSOR, result="  No matching models")
DRAFT = pi_editor("a half-written note" + CURSOR)
SLASH = pi_editor("/model" + CURSOR)
# The other selectors, same structure: /settings (its search row is the first one), /resume, /scoped-models, /thinking.
SETTINGS = screen(WARN, SEL_RULE, "> " + CURSOR, "", "\x1b[38;5;5m→ Auto-compact                      true\x1b[39m",
                  "  Auto-resize images                true", "  Skill commands                    true", "  (1/32)", "",
                  "  Automatically compact context when it gets too large", "",
                  "\x1b[2m  Type to search · enter/space to change · escape/ctrl+c to cancel\x1b[0m", SEL_RULE, CWD, STATS)
RESUME = screen(WARN, SEL_RULE, "", "\x1b[1mResume Session (Current Folder)\x1b[0m", "\x1b[2mtab scope · re:<pattern> regex\x1b[0m",
                "\x1b[2mctrl+s sort · ctrl+n named · ctrl+d delete\x1b[0m", "", "> " + CURSOR, "",
                "  No sessions in current folder. Press tab to view all.", "", SEL_RULE, CWD, STATS)
SCOPED = screen(WARN, SEL_RULE, "", "Model Configuration", "\x1b[2mSession-only. Ctrl+S to save to settings.\x1b[0m", "",
                "> " + CURSOR, "", "→ ✓ demo-fast (Demo Model A) [demo]", "  ✓ demo-deep (Demo Model B) [demo]", "",
                "\x1b[2m  Enter toggle · Ctrl+A all · Ctrl+X clear · Ctrl+S save · 2/2 enabled\x1b[0m", SEL_RULE, CWD, STATS)
THINKING = screen(WARN, SEL_RULE, "", "Thinking Level", "", "\x1b[2mShift+Tab cycles thinking levels in-session\x1b[0m", "",
                  "> " + CURSOR, "", "→ ✓ off       No reasoning", "",
                  "\x1b[2m  Enter to select · Ctrl+S to set as default · Escape/Ctrl+C to cancel\x1b[0m", SEL_RULE, CWD, STATS)
# /tree: three rules, the search row is above the last pair
TREE = screen(WARN, SEL_RULE, "\x1b[1m  Session Tree\x1b[0m", "\x1b[2m  ↑/↓ move · ←/→ page · filters ctrl+d/t/u/l/a\x1b[0m",
              "  \x1b[2mType to search:\x1b[0m " + CURSOR, SEL_RULE, "", "\x1b[2m  No entries found\x1b[0m", "\x1b[2m  (0/0)\x1b[0m", "",
              SEL_RULE, CWD, STATS)
SELECTORS = {"model": PICKER_EMPTY, "model + search text": PICKER_TEXT, "model + the brief in its search": PICKER_BRIEF,
             "settings": SETTINGS, "resume": RESUME, "scoped-models": SCOPED, "thinking": THINKING, "tree": TREE}

# Claude Code and Codex, as the other tests carry them (neutral text)
CL_RULE = "─" * 60
CLAUDE_IDLE = f"some conversation\n{CL_RULE}\n\x1b[39m❯\xa0\n{CL_RULE}\n  ⏵⏵ bypass permissions on (shift+tab to cycle)\n"
CLAUDE_SUGGEST = f"some conversation\n{CL_RULE}\n\x1b[39m❯\xa0\x1b[2mcontinue with the next item\x1b[0m\n{CL_RULE}\n"
CLAUDE_DRAFT = f"some conversation\n{CL_RULE}\n\x1b[39m❯\xa0half a message\n{CL_RULE}\n"
CODEX = "\n".join([
    "    \x1b[2m  sid: s1\x1b[0m", "", "\x1b[2m" + "─" * 110, "", "• \x1b[0mDemo answer:", "",
    "  - first point", "  - second point", "", "\x1b[2m" + "─" * 110, "", "",
    "\x1b[0;1m›\x1b[0m \x1b[2mRun /review on my current changes\x1b[0m", "",
    "  \x1b[38;2;246;226;183mdemo-model medium\x1b[2m\x1b[39m · \x1b[0m~", ""])


def plain_of(raw):
    return A._ANSI_RE.sub("", raw)


# ── fake tab: tmux answers with whatever `box["screen"]` is now ─────────────
def fake_tab(first, recent=b""):
    box = {"screen": first, "asked": 0}

    def fake_run(args, **kwargs):
        box["asked"] += 1
        raw = box["screen"]
        return types.SimpleNamespace(returncode=0, stdout=raw if "-e" in args else plain_of(raw))

    api = A.__new__(A)
    api.sessions = {"s1": types.SimpleNamespace(alive=True, _tmux_name="sf_s1", cmd="pi", cwd="/demo/work", lock=threading.Lock(),
                                                _recent=bytearray(recent), _startup_trust_pending=False)}
    api._auto_accept_startup_trust_prompt = lambda sid, s: None
    return api, box, fake_run


def ready(raw, recent=b""):
    api, box, fake_run = fake_tab(raw, recent)
    saved = main.subprocess.run
    main.subprocess.run = fake_run
    try:
        return api.is_session_ready_for_bridge("s1"), api.startup_dialog_blocking("s1")
    finally:
        main.subprocess.run = saved


def waited(raw, timeout=1.0, then=None):
    """_wait_until_ready on a screen that may change (`then`: [(seconds, new screen)])."""
    api, box, fake_run = fake_tab(raw)
    saved = main.subprocess.run
    main.subprocess.run = fake_run
    timers = [threading.Timer(t, lambda r=r: box.update(screen=r)) for t, r in (then or [])]
    for t in timers:
        t.start()
    t0 = time.monotonic()
    try:
        return api._wait_until_ready("s1", timeout=timeout), time.monotonic() - t0
    finally:
        for t in timers:
            t.cancel()
        main.subprocess.run = saved


def main_():
    # 1. what the box reads as
    check("pi idle after start-up, with the extended-keys warning: its box is empty", td.composer_state(IDLE_WARN) == ("empty", ""))
    check("pi idle after start-up, without the warning: its box is empty", td.composer_state(IDLE_NOWARN) == ("empty", ""))
    check("pi with a draft: the draft", td.composer_state(DRAFT) == ("draft", "a half-written note"))
    check("pi with /model typed and not sent: a draft", td.composer_state(SLASH)[0] == "draft")
    check("the older cursor SGR (7 alone) still reads as pi's cursor",
          td.composer_state(pi_editor("\x1b[7m \x1b[0m")) == ("empty", ""))
    check("a blank row under the rule with no cursor is still no box (Codex's answer)", td.composer_state(CODEX) == ("unknown", ""))

    # 2. selectors, by shape
    for name, raw in SELECTORS.items():
        check(f"selector read: {name}", td.selector_open(raw))
    for name, raw in {"pi idle (warning)": IDLE_WARN, "pi idle (no warning)": IDLE_NOWARN, "pi draft": DRAFT, "pi /model typed": SLASH,
                      "Claude idle": CLAUDE_IDLE, "Claude suggestion": CLAUDE_SUGGEST, "Claude draft": CLAUDE_DRAFT,
                      "Codex answer between its rules": CODEX, "no rules at all": "› Ask Codex\n  ready"}.items():
        check(f"not a selector: {name}", not td.selector_open(raw))

    # 3. the readiness gate (is_session_ready_for_bridge + startup_dialog_blocking), on the live code
    for name, raw in {"idle, with the warning": IDLE_WARN, "idle, without the warning": IDLE_NOWARN}.items():
        r, block = ready(raw)
        check(f"pi {name}: ready, nothing blocking", r is True and block == "", (r, block))
    for name, raw in SELECTORS.items():
        r, _ = ready(raw)
        check(f"pi {name} open: not ready", r is False)
    # the regex over the output stream may still hold the picker's `> ` line after it closed (and the search
    # line of a picker that is open): the screen decides
    check("a stale `> ` line in the output stream does not hold an idle pi back", ready(IDLE_WARN, recent=b"\n> \n")[0] is True)
    check("…and does not make an open picker ready", ready(PICKER_EMPTY, recent=b"\n> \n")[0] is False)
    check("pi with a draft is not ready to be typed over", ready(DRAFT)[0] is False)
    check("Claude Code idle box: ready as before", ready(CLAUDE_IDLE)[0] is True)
    check("Claude Code dim suggestion: ready as before", ready(CLAUDE_SUGGEST)[0] is True)
    check("Codex's prompt line: ready as before (the regex alternatives that read it are untouched)",
          ready(CODEX)[0] is True)
    # the regex alternatives themselves are what they were
    check("_AI_READY_RE still reads Claude's bare ❯ and Codex's › line",
          A._AI_READY_RE.search("──\n❯ \n──") and A._AI_READY_RE.search("› Run /review on my current changes"))

    # 4. _wait_until_ready: the brief waits for an empty, idle editor
    ok, took = waited(IDLE_WARN)
    check("idle pi: ready at once", ok and took < 0.5, (ok, took))
    ok, took = waited(PICKER_EMPTY, timeout=1.2)
    check("a picker the person opened: the brief does not go in (waits to the end of the timeout)", not ok and took >= 1.1, (ok, took))
    ok, took = waited(PICKER_EMPTY, timeout=5, then=[(0.5, DRAFT)])
    check("picker, then a draft left behind: still waiting", not ok, (ok, took))
    ok, took = waited(PICKER_EMPTY, timeout=5, then=[(0.5, DRAFT), (1.5, IDLE_WARN)])
    check("picker, then a draft, then an empty editor: goes in only then", ok and took >= 1.4, (ok, took))
    ok, took = waited(DRAFT, timeout=1.2)
    check("pi with a draft in the editor: not sent, and it gives up at the timeout", not ok and took >= 1.1, (ok, took))
    # a Claude Code box whose draft sits beside text _AI_READY_RE reads as ready: the draft still holds it back
    greeting = "Welcome to claude.ai\n" + CLAUDE_DRAFT
    ok, took = waited(greeting, timeout=1.2)
    check("Claude Code with a draft (and a screen the regex calls ready): waits too", not ok and took >= 1.1, (ok, took))
    ok, took = waited(greeting, timeout=5, then=[(0.5, "Welcome to claude.ai\n" + CLAUDE_IDLE)])
    check("…and goes in once the draft is gone", ok and took >= 0.4, (ok, took))
    ok, took = waited(CLAUDE_IDLE)
    check("Claude Code idle: ready at once as before", ok and took < 0.5, (ok, took))
    ok, took = waited(CLAUDE_SUGGEST)
    check("Claude Code with its dim suggestion: ready at once as before", ok and took < 0.5, (ok, took))

    print()
    if FAILED:
        print(f"{len(FAILED)} failed")
        raise SystemExit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main_()
