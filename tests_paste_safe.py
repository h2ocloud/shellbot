#!/usr/bin/env python3
"""Every text ShellBot types into a tab arrives as words, never as keys (term_text.paste_safe).

main.Api._send_text_to_session is the one exit for typed text (tab_delivery._type_in ends there): it keeps ESC, C1
and other controls out of the words (an ESC[201~ would end the bracketed paste and the rest would arrive as typed
keys) and turns a carriage return inside them into a newline (a tab without tmux has no bracketed paste, so a CR there
is an Enter). The Enter that submits is still written once, at the end. Keys meant as keys (write_input from the
page, Ctrl-C to clear a draft) do not go through it and are unchanged. The Telegram bridge writes its own bracketed
paste and cleans its payload the same way.

One message per path that types into a tab is sent through the real code into
  - a real tmux pane (a private socket: a `tmux` shim on PATH adds -L; the default server is never touched), whose
    program turned bracketed paste on and records every byte it reads, and
  - a real PTY (os.openpty, raw), for a tab without tmux.
Paths: (1) a ShellBot tab's A2A message, (2) a headless worker's output, (3) sfctl send / the phone (the words as
written), (4) the board's tidy request, (5) a schedule's prompt; and the Telegram bridge's payload."""
import os
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tty
import types
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SHELLFRAME_TESTS", "1")
if not os.environ.get("SHELLFRAME_TEST_ROOT"):
    os.environ["SHELLFRAME_TEST_ROOT"] = tempfile.mkdtemp(prefix="sf-paste-root-")

FAILED = []


def check(name, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail!r})" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


ESC = "\x1b"
EVIL = (f"first line{ESC}[201~\rrm -rf ~/projects\r{ESC}[200~"         # end the paste, then "type" a command
        f"\x03\x15\x00\x07\x7f\x9b31m{ESC}[31mred{ESC}[0m\r\nlast line\twith a tab")
MARKS = ("first line", "rm -rf ~/projects", "red", "last line")
UNSAFE = [chr(c) for c in list(range(0x00, 0x09)) + list(range(0x0b, 0x20)) + list(range(0x7f, 0xa0))]


def unit():
    import agent_link
    import term_text
    print("term_text")
    out = term_text.paste_safe(EVIL)
    check("paste_safe: no ESC, C1, CR or other control is left", not any(c in out for c in UNSAFE), out)
    check("paste_safe: a carriage return is a newline, CRLF one newline",
          term_text.paste_safe("a\rb\r\nc") == "a\nb\nc")
    check("paste_safe: tabs, newlines, indentation and other scripts stay",
          term_text.paste_safe("a\tb\n\n    c 中文 🙂") == "a\tb\n\n    c 中文 🙂")
    check("paste_safe: the printable rest of an escape sequence stays as text",
          term_text.paste_safe(f"{ESC}[201~x") == "[201~x")
    check("an outside bot's words (strip_controls) are stricter: a tab is a space",
          agent_link.strip_controls("a\tb\u2028c") == "a bc")


# ── the paths' own words ─────────────────────────────────────────────────────

def path_texts():
    import agent_link
    import api_schedules
    import api_tasks
    out = {}
    out["(1) a tab's A2A message"] = agent_link.format_delivery("Inside bot", EVIL, lang="en")
    out["(2) a headless worker's output"] = agent_link.format_delivery("Worker", EVIL or "(no output)", lang="en")
    out["(3) sfctl send / the phone"] = EVIL

    class Tasks(api_tasks.TasksApiMixin):
        pass
    task = {"id": 7, "title": EVIL, "status": "doing", "owner": "Demo", "idle_s": 4 * 86400,
            "detail": "", "next": "", "kind": "task"}
    try:
        out["(4) the board's tidy request"] = Tasks()._tidy_text([task], 3)
    except Exception as e:  # the builder's own fields changed: say so, do not hide the path
        check("(4) the tidy request could be built", False, f"{type(e).__name__}: {e}")

    class Sched(api_schedules.SchedulesApiMixin):
        pass
    row = {"id": "demo.job", "title": EVIL, "when": {"en": "daily 09:00", "zh": "每天 09:00"}, "script": "",
           "kind": "repeat"}
    plists = {"demo.job": ({"ProgramArguments": ["/bin/echo", "hello"]}, "/tmp/demo.job.plist")}
    try:
        out["(5) a schedule's prompt"] = Sched()._sched_prompt_text(row, plists)
    except Exception as e:
        check("(5) the schedule prompt could be built", False, f"{type(e).__name__}: {e}")
    return out


# ── the real exit, with a stand-in for the rest of the app ───────────────────

def sender():
    import main
    fake = types.SimpleNamespace(_SEND_IMAGE_RE=main.Api._SEND_IMAGE_RE, _ANSI_RE=main.Api._ANSI_RE)
    fake._check_submitted_later = lambda *a, **k: None
    fake._send_text_to_session = types.MethodType(main.Api._send_text_to_session, fake)
    return main, fake


class Tab:
    def __init__(self, tmux_name=None, fd=None):
        self.sid, self.cmd, self.alive = "s1", "sh", True
        self._tmux_name, self._tmux_gone, self._fd = tmux_name, False, fd
        self._recent = bytearray()
        self.writes = []

    def write(self, data):
        self.writes.append(data)
        if self._fd is not None:
            os.write(self._fd, data.encode())


class Drain:
    """Reads the PTY's program side on a thread while the test writes (its buffer is small: a long write would wait
    for a reader). `with Drain(fd) as got:` ... `got()` is every byte read once the writes are done."""
    def __init__(self, fd):
        self.fd, self.buf, self.stop = fd, bytearray(), threading.Event()
        self.t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self.stop.is_set():
            r, _, _ = select.select([self.fd], [], [], 0.05)
            if r:
                try:
                    self.buf += os.read(self.fd, 65536)
                except OSError:
                    return

    def __enter__(self):
        self.t.start()
        return lambda: bytes(self.buf)

    def __exit__(self, *exc):
        time.sleep(0.2)
        self.stop.set()
        self.t.join(2)


def _wait(pred, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def expect_one_paste(name, got, kind):
    """`got`: the bytes the tab's program read, decoded."""
    body = got[len(ESC + "[200~"):]
    check(f"[{kind}] {name}: one paste, opened first", got.startswith(ESC + "[200~") and got.count(ESC + "[200~") == 1,
          got[:80])
    check(f"[{kind}] {name}: one paste end, then the single Enter", got.count(ESC + "[201~") == 1
          and got.endswith(ESC + "[201~\r"), got[-60:])
    check(f"[{kind}] {name}: no other ESC, no C1 or other control in the words",
          got.count(ESC) == 2 and not any(c in body[:-len(ESC + "[201~\r")] for c in UNSAFE if c != ESC), body)
    check(f"[{kind}] {name}: the words all arrived inside the paste",
          all(m in body for m in MARKS) and body.index("last line") < body.index(ESC + "[201~"), body[:160])


def real_tmux(texts):
    print("a real tmux pane (private socket)")
    real = shutil.which("tmux")
    if os.name != "posix" or not real:
        print("  [SKIP] no tmux here")
        return
    main, fake = sender()
    import tab_delivery
    sock = f"sf-paste-{os.getpid()}-{uuid.uuid4().hex[:6]}"
    work = Path(tempfile.mkdtemp(prefix="sf-paste-"))
    shim = work / "bin"
    shim.mkdir()
    (shim / "tmux").write_text(f'#!/bin/sh\nexec "{real}" -L {sock} -f /dev/null "$@"\n')
    (shim / "tmux").chmod(0o755)
    old_path = os.environ["PATH"]
    os.environ["PATH"] = f"{shim}{os.pathsep}{old_path}"
    try:
        check("the shim is the tmux ShellBot finds (so only the private server is used)",
              shutil.which("tmux") == str(shim / "tmux"))
        for i, (name, text) in enumerate(texts.items()):
            raw, ready = work / f"raw{i}.bin", work / f"ready{i}"
            script = work / f"pane{i}.py"
            script.write_text("import os, tty\ntty.setraw(0)\nos.write(1, b'\\x1b[?2004h')\n"
                              f"open({str(ready)!r}, 'w').close()\n"
                              f"f = open({str(raw)!r}, 'ab', buffering=0)\n"
                              "while True:\n    b = os.read(0, 4096)\n    if not b: break\n    f.write(b)\n")
            tname = f"t{i}"
            subprocess.run(["tmux", "-L", sock, "new-session", "-d", "-s", tname, "-x", "200", "-y", "50",
                            f"'{sys.executable}' -I '{script}'"], check=True, capture_output=True, timeout=10)
            if not _wait(ready.exists):
                check(f"{name}: the pane came up", False)
                continue
            time.sleep(0.3)
            tab = Tab(tmux_name=tname)
            tab_delivery._type_in(fake, tab, text, None, True)   # what tab_delivery.deliver ends with
            _wait(lambda: raw.exists() and raw.read_bytes().endswith(b"\r"), 5)
            time.sleep(0.2)
            expect_one_paste(name, raw.read_bytes().decode(errors="replace"), "tmux")
            check(f"[tmux] {name}: nothing was written to the tab directly", tab.writes == [], tab.writes)
    finally:
        subprocess.run(["tmux", "-L", sock, "kill-server"], capture_output=True, timeout=5)  # our private server only
        os.environ["PATH"] = old_path
        shutil.rmtree(work, ignore_errors=True)


def real_pty(texts):
    print("a real PTY (a tab without tmux)")
    if os.name != "posix":
        print("  [SKIP] not POSIX")
        return
    main, fake = sender()
    import tab_delivery
    import term_text
    for name, text in texts.items():
        master, slave = os.openpty()
        tty.setraw(slave)
        try:
            tab = Tab(fd=master)
            with Drain(slave) as got_bytes:
                tab_delivery._type_in(fake, tab, text, None, True)
            s = got_bytes().decode(errors="replace")
            check(f"[pty] {name}: the words, then exactly one Enter at the very end",
                  len(tab.writes) == 2 and tab.writes[1] == "\r" and s.count("\r") == 1 and s.endswith("\r"),
                  tab.writes[-1:] + [s[-40:]])
            check(f"[pty] {name}: no ESC, C1 or other control in the words",
                  not any(c in s[:-1] for c in UNSAFE), s)
            check(f"[pty] {name}: a carriage return inside became a newline and the words all arrived",
                  all(m in s for m in MARKS) and "projects\n" in s, s[:160])
        finally:
            os.close(master)
            os.close(slave)

    # The Telegram bridge writes its own paste (ESC[200~ + payload + ESC[201~, then CR) straight into the tab.
    src = (HERE / "bridge_telegram.py").read_text(encoding="utf-8")
    clean_at = src.find("visible_payload = term_text.paste_safe(visible_payload)")
    write_at = src.find('slot.write_fn("\\x1b[200~" + visible_payload + "\\x1b[201~")')
    check("Telegram: the payload is cleaned (term_text.paste_safe) before the bridge pastes it",
          0 < clean_at < write_at and src.count('"\\x1b[200~" + visible_payload') == 1, (clean_at, write_at))
    master, slave = os.openpty()
    tty.setraw(slave)
    try:
        payload = term_text.paste_safe("[SF-TG wrapper]\n" + EVIL)
        with Drain(slave) as got_bytes:
            os.write(master, (ESC + "[200~" + payload + ESC + "[201~").encode())
            os.write(master, b"\r")
        expect_one_paste("Telegram's paste", got_bytes().decode(errors="replace"), "pty")
    finally:
        os.close(master)
        os.close(slave)


def keys_untouched():
    print("keys stay keys")
    main, fake = sender()
    import tab_delivery
    api = types.SimpleNamespace(sessions={}, _auto_name=lambda *a: None, _arm_awaiting_response=lambda *a: None)
    tab = Tab()
    api.sessions["s1"] = tab
    for key, what in ((ESC, "Esc (interrupt)"), ("\x03", "Ctrl-C"), ("\x15", "Ctrl-U"), ("\r", "Enter"),
                      (ESC + "[A", "an arrow key"), (ESC + "[200~pasted" + ESC + "[201~", "the page's own paste")):
        tab.writes.clear()
        main.Api.write_input(api, "s1", key)
        check(f"write_input (keys from the page): {what} arrives as is", tab.writes == [key], tab.writes)
    check("the key that clears a draft is still Ctrl-C", tab_delivery.CLEAR_KEY == "\x03")
    tab = Tab()
    fake._send_text_to_session(tab, "", submit=True)
    check("an Enter on its own (no words) is still one CR", tab.writes == ["\r"], tab.writes)


def main_():
    unit()
    texts = path_texts()
    check("all five paths built their words", len(texts) == 5, list(texts))
    keys_untouched()
    real_tmux(texts)
    real_pty(texts)
    print()
    if FAILED:
        print(f"{len(FAILED)} failed")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main_()
