#!/usr/bin/env python3
"""The pid file is released when the app exits — and only when it is ours.

The single-instance check lives in a pid file (`main._PID_FILE`). `os._exit()` skips
atexit, so every exit path that ends the process has to drop the file itself; without
that, a crashed or window-closed instance leaves a stale pid behind and the next launch
either waits on a dead process or refuses to start.

The rule for `_release_pid_file()` is deliberately narrow: remove the file only when it
still holds *this* process's pid. A restart hands the file to the new instance before the
old one exits, so an unconditional unlink would delete the new owner's file and let a
third instance start beside it. Another pid, a missing file and unreadable content all
leave it alone.

Run: .venv/bin/python tests_pid_file_release.py
"""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
sys.modules["webview"] = MagicMock()
sys.modules["bridge_telegram"] = MagicMock()
sys.path.insert(0, str(HERE))

import main  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="sf-pidfile-"))
main._PID_FILE = TMP / "shellframe.pid"

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def reset(content=None):
    """Point the pid file at a fresh temp file, optionally pre-filled with `content`."""
    if main._PID_FILE.exists():
        main._PID_FILE.unlink()
    if content is not None:
        main._PID_FILE.write_text(content)
    return main._PID_FILE


# 1. the file holds our pid -> it is ours to remove
p = reset(str(os.getpid()))
main._release_pid_file()
check("our own pid in the file -> removed", not p.exists())

# 2. the file holds another pid -> a newer instance owns it, leave it be
p = reset("4242")
main._release_pid_file()
check("another pid in the file -> kept unchanged", p.exists() and p.read_text() == "4242")

# 3. the file is missing -> nothing to do, no error
p = reset()
try:
    main._release_pid_file()
    ok = not p.exists()
except Exception as e:  # noqa: BLE001
    ok, detail = False, repr(e)
else:
    detail = ""
check("missing file -> no error", ok, detail)

# 4. garbage content -> unreadable as a pid, so leave it alone
p = reset("not-a-pid\n")
try:
    main._release_pid_file()
    ok = p.exists() and p.read_text() == "not-a-pid\n"
except Exception as e:  # noqa: BLE001
    ok, detail = False, repr(e)
else:
    detail = ""
check("garbage content -> kept, no error", ok, detail)

# 5. source check: every `os._exit(` in main.py is preceded (within 3 lines) by a
#    release call. os._exit skips atexit, so the release has to be on the exit path.
src = (HERE / "main.py").read_text(encoding="utf-8").splitlines()
missing = []
for i, line in enumerate(src):
    if "os._exit(" not in line:
        continue
    window = "\n".join(src[max(0, i - 3):i + 1])
    if "_release_pid_file()" not in window:
        missing.append(f"{i + 1}: {line.strip()}")
check("every os._exit( in main.py releases the pid file first",
      not missing, "; ".join(missing))

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)