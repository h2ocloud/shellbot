#!/usr/bin/env python3
"""A tab closing while its output reader is between two looks at the terminal ends the reader
quietly (main.Session._reader_unix).

Seen 2026-12-18 on a Linux machine: closing a tab logged an uncaught exception in its reader
thread, `TypeError: 'NoneType' object cannot be interpreted as an integer`. The loop read
`self.master_fd` once to check it and again to wait on it; close() set it to None in between.
  - before: the second read got None, select() raised TypeError, nothing caught it
  - after: one read per pass, and a None ends the loop

Run: .venv/bin/python tests_reader_close_race.py
"""
import os
import sys
import threading

if os.name == "nt":
    print("SKIP  no pty reader on Windows (its tabs run under ConPTY / winpty)")
    sys.exit(0)

os.environ["SHELLFRAME_TESTS"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import main  # noqa: E402

FAILED = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f"\n         {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


r, w = os.pipe()


class Closing(main.Session):
    """master_fd is a real descriptor on the first read, None after: close() ran in between."""
    reads = 0

    @property
    def master_fd(self):
        Closing.reads += 1
        return r if Closing.reads == 1 else None


s = Closing.__new__(Closing)
s.alive = True
s.lock = threading.Lock()
s.buffer = bytearray()
s._recent = bytearray()
s._on_data = None
errors = []


def run():
    try:
        s._reader_unix()
    except Exception as e:        # what used to reach the thread's uncaught-exception hook
        errors.append(e)


t = threading.Thread(target=run, daemon=True)
t.start()
t.join(5)
check("the reader ends when the tab is closed between its two looks", not t.is_alive())
check("…without an exception", not errors, errors)
os.close(r)
os.close(w)

print()
if FAILED:
    print(f"{len(FAILED)} failed")
    sys.exit(1)
print("PASS")
