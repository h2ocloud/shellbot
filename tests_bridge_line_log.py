#!/usr/bin/env python3
"""bridge_line._llog writes the LINE bridge log through sf_config.open_private: 0600 on POSIX, appended to.

The plain open() left the log 0644 like the debug log before it was tightened. Checked: the line
lands in the file, a fresh log is created 0600 on POSIX, and a second call appends.

Run: .venv/bin/python tests_bridge_line_log.py
"""
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bridge_line  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="sf-line-log-"))
bridge_line._LOG_FILE = str(TMP / "shellframe_line_bridge.log")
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
    return os.stat(p).st_mode & 0o777


os.umask(0o022)       # the usual one: new files are 0644 unless the code says otherwise

bridge_line._llog("hello")
check("the line is in the log file", "hello" in Path(bridge_line._LOG_FILE).read_text(encoding="utf-8"))
if os.name != "nt":
    check("the log is created 0600", mode(bridge_line._LOG_FILE) == 0o600, oct(mode(bridge_line._LOG_FILE)))
bridge_line._llog("second")
text = Path(bridge_line._LOG_FILE).read_text(encoding="utf-8")
check("a second call appends", "hello" in text and "second" in text)

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)