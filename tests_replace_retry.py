#!/usr/bin/env python3
"""write_private_atomic's os.replace survives a Windows reader: on win32 it is retried (up to 10 times,
20 ms, 40 ms, … capped at 200 ms) while it raises PermissionError (WinError 5), and everywhere else it is
a plain os.replace. Nothing sleeps for real: a fake sleep records instead.

Run: .venv/bin/python tests_replace_retry.py
"""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sf_config  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="sf-replace-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
SRC, DST = TMP / "src.tmp", TMP / "dst.json"
SRC.write_text("new\n")

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def fake_replace(raises):
    """os.replace that raises the exceptions of `raises` in order (one exception, or a list of them) and
    records its calls."""
    raises = list(raises) if isinstance(raises, list) else [raises]
    calls = []

    def replace(src, dst):
        calls.append((src, dst))
        if len(calls) <= len(raises):
            raise raises[len(calls) - 1]
        return len(calls)

    return replace, calls


def run(platform, raises):
    """_replace_retrying with os.replace mocked and the sleep recorded. Returns (raised, calls, sleeps)."""
    replace, calls = fake_replace(raises)
    sleeps = []
    with patch.object(sf_config.sys, "platform", platform), patch.object(sf_config.os, "replace", replace):
        try:
            sf_config._replace_retrying(SRC, DST, sleep=sleeps.append)
            raised = None
        except BaseException as exc:
            raised = exc
    return raised, calls, sleeps


# Windows: two PermissionErrors, then it succeeds
raised, calls, sleeps = run("win32", [PermissionError(5, "denied"), PermissionError(5, "denied")])
check("win32: a PermissionError twice and then a success succeeds on the third call",
      raised is None and len(calls) == 3 and calls[0] == (SRC, DST), (raised, calls))
check("…and it slept twice in between", len(sleeps) == 2, sleeps)

# Windows: always PermissionError
raised, calls, sleeps = run("win32", [PermissionError(5, "denied")] * 10)
check("win32: always PermissionError raises after 10 calls", isinstance(raised, PermissionError) and len(calls) == 10, (raised, calls))
check("…with 9 sleeps, growing from 20 ms and capped at 200 ms",
      len(sleeps) == 9 and sleeps[0] == 0.02 and sleeps[1] == 0.04 and all(s <= 0.2 for s in sleeps)
      and sleeps == sorted(sleeps), sleeps)

# Windows: another exception is not retried
raised, calls, sleeps = run("win32", [OSError("boom")])
check("win32: any other exception is raised at once", isinstance(raised, OSError) and len(calls) == 1 and not sleeps, (raised, calls))

# macOS / Linux: exactly as today
for platform in ("darwin", "linux"):
    raised, calls, sleeps = run(platform, PermissionError(5, "denied"))
    check(f"{platform}: a PermissionError is raised at once, one call and no sleep",
          isinstance(raised, PermissionError) and len(calls) == 1 and not sleeps, (raised, calls, sleeps))

# the real thing on this platform: write_private_atomic still writes the file and leaves no temp
sf_config.write_private_atomic(DST, "written\n")
check("write_private_atomic writes the file and leaves no temp file",
      DST.read_text() == "written\n" and sorted(p.name for p in TMP.glob("dst.json*")) == ["dst.json"],
      sorted(p.name for p in TMP.glob("dst.json*")))

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)