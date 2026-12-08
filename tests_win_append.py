#!/usr/bin/env python3
"""Windows: two processes appending to the same log tear lines (brief win.md item 5).

_win_append_fd opens the file with FILE_APPEND_DATA and no FILE_WRITE_DATA through ctypes, so every
write is an atomic append at the end of the file; open_private uses it for mode "a" on win32 and
falls back to the normal open on any error. Simulated here on any system with a fake ctypes /
msvcrt and a patched sys.platform. Writes only inside its own temp folder.

Run: .venv/bin/python tests_win_append.py
"""
import contextlib
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-win-append-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
sys.path.insert(0, str(HERE))
import sf_config  # noqa: E402

passed = failed = 0
FILE_APPEND_DATA = 0x0004
FILE_WRITE_DATA = 0x0002
GENERIC_WRITE = 0x40000000
FILE_SHARE_DELETE = 0x00000004
INVALID = -1
_MISSING = object()


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


@contextlib.contextmanager
def fake_win(ct, ms):
    """sys.platform = "win32" with fake ctypes / msvcrt in sys.modules; every patched attribute is
    restored in finally."""
    old_platform = sys.platform
    old_ct = sys.modules.get("ctypes", _MISSING)
    old_ms = sys.modules.get("msvcrt", _MISSING)
    sys.platform = "win32"
    sys.modules["ctypes"] = ct
    sys.modules["msvcrt"] = ms
    try:
        yield
    finally:
        sys.platform = old_platform
        for name, old in (("ctypes", old_ct), ("msvcrt", old_ms)):
            if old is _MISSING:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old


def make_ct(handle=42):
    """A fake ctypes: WinDLL returns a kernel32 mock; c_void_p(-1).value is the INVALID sentinel."""
    ct = MagicMock()
    ct.WinDLL.return_value = MagicMock()
    ct.c_void_p.return_value.value = INVALID
    return ct


# (a) + (b): the access mask and the share flags.
k32 = MagicMock()
ct = make_ct()
ct.WinDLL.return_value = k32
ms = MagicMock()
ms.open_osfhandle.return_value = 42
with fake_win(ct, ms):
    fd = sf_config._win_append_fd(TMP / "a.log")
access = k32.CreateFileW.call_args.args[1]
share = k32.CreateFileW.call_args.args[2]
check("(a) the access mask has FILE_APPEND_DATA", bool(access & FILE_APPEND_DATA), hex(access))
check("…and not FILE_WRITE_DATA or GENERIC_WRITE", not (access & (FILE_WRITE_DATA | GENERIC_WRITE)), hex(access))
check("(b) the share flags include FILE_SHARE_DELETE", bool(share & FILE_SHARE_DELETE), hex(share))
check("…and the fd is returned", fd == 42, fd)
check("…the file is opened OPEN_ALWAYS with FILE_ATTRIBUTE_NORMAL",
      k32.CreateFileW.call_args.args[4] == 0x00000002 and k32.CreateFileW.call_args.args[5] == 0x00000080,
      k32.CreateFileW.call_args.args[4:6])

# the working path: the fd is used, the file is written through it, and open_osfhandle gets
# O_APPEND | O_WRONLY.
ok = TMP / "ok.log"
real_fd = os.open(str(ok), os.O_WRONLY | os.O_APPEND | os.O_CREAT)
ms2 = MagicMock()
ms2.open_osfhandle.return_value = real_fd
with fake_win(make_ct(), ms2):
    with sf_config.open_private(ok, "a") as f:
        f.write("appended\n")
check("the append fd is used when it works", ok.read_text(encoding="utf-8") == "appended\n")
check("…open_osfhandle gets O_APPEND | O_WRONLY",
      ms2.open_osfhandle.call_args.args[1] == (os.O_APPEND | os.O_WRONLY), ms2.open_osfhandle.call_args)

# (c): INVALID_HANDLE_VALUE → falls back to the normal open, the file is still written.
k32 = MagicMock()
k32.CreateFileW.return_value = INVALID
ct = make_ct()
ct.WinDLL.return_value = k32
with fake_win(ct, MagicMock()):
    p = TMP / "c.log"
    with sf_config.open_private(p, "a") as f:
        f.write("kept\n")
check("(c) INVALID_HANDLE_VALUE falls back and the file is still written", p.read_text(encoding="utf-8") == "kept\n")

# (d): open_osfhandle raising → the handle is closed and it falls back.
k32 = MagicMock()
k32.CreateFileW.return_value = 42
ct = make_ct()
ct.WinDLL.return_value = k32
ms = MagicMock()
ms.open_osfhandle.side_effect = OSError("boom")
with fake_win(ct, ms):
    p = TMP / "d.log"
    with sf_config.open_private(p, "a") as f:
        f.write("fallback\n")
check("(d) open_osfhandle raising closes the handle and falls back",
      k32.CloseHandle.call_args.args[0] == 42 and p.read_text(encoding="utf-8") == "fallback\n",
      (k32.CloseHandle.call_args, p.read_text(encoding="utf-8")))

# (e): ctypes import failing → falls back.
ms = MagicMock()
with fake_win(None, ms):                      # None in sys.modules makes `import ctypes` raise
    p = TMP / "e.log"
    with sf_config.open_private(p, "a") as f:
        f.write("no ctypes\n")
check("(e) ctypes import failing falls back", p.read_text(encoding="utf-8") == "no ctypes\n")

# (f): on darwin _win_append_fd is never called.
calls = []
real_fn = sf_config._win_append_fd
sf_config._win_append_fd = lambda p: calls.append(p)
old_platform = sys.platform
sys.platform = "darwin"
try:
    p = TMP / "f.log"
    with sf_config.open_private(p, "a") as f:
        f.write("mac\n")
finally:
    sys.platform = old_platform
    sf_config._win_append_fd = real_fn
check("(f) on darwin _win_append_fd is never called", not calls and p.read_text(encoding="utf-8") == "mac\n")

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)