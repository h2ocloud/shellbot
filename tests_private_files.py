#!/usr/bin/env python3
"""config.json and the debug / bridge / js_api logs are 0600 (modes only; no secret is read or printed).

config.json holds bot tokens, the local API token and Frame Link peer secrets; the logs hold what
the app saw. The default umask left them 0644. Checked: save_config / update_config write a 0600
file through a unique temp file (none left behind), an older 0644 config.json is tightened, the
Telegram bridge's own config writer keeps it 0600, the bridge log and the js_api trail are created
0600 and an older file is tightened, and tighten() skips a missing file. A file planted in /tmp is
not followed: a symlink at the path is refused and its target left as it is, a file we own with
0644 ends 0600, and a FIFO, a directory or another user's file is refused.

Run: .venv/bin/python tests_private_files.py
"""
import json
import os
import stat
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-private-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")
import sf_config  # noqa: E402
import bridge_telegram as bt  # noqa: E402
bt._LOG_FILE = str(TMP / "shellframe_bridge.log")
import main  # noqa: E402
import sf_trail  # noqa: E402

assert main.CONFIG_FILE.resolve() != (Path.home() / ".config" / "shellframe" / "config.json").resolve(), \
    "tests must never use the real config"
CFG = main.CONFIG_FILE.parent
passed = failed = 0
WIN = sys.platform == "win32"


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def check0600(name, ok, detail=""):
    """The 0600 checks: Windows chmod only toggles read-only, so the mode there is 0666."""
    if not WIN:
        check(name, ok, detail)


def mode(p):
    return os.stat(p).st_mode & 0o777


os.umask(0o022)       # the usual one: new files are 0644 unless the code says otherwise
if WIN:
    print("  [SKIP] 0600 checks: no POSIX file modes on Windows")

# config.json
main.save_config({"settings": {}, "bridge": {"bot_token": "fake-not-a-secret"}})
check0600("save_config writes a 0600 file", mode(main.CONFIG_FILE) == 0o600, oct(mode(main.CONFIG_FILE)))
check("…no temp file is left beside it", sorted(p.name for p in CFG.glob("config.json*")) == ["config.json"],
      [p.name for p in CFG.glob("config.json*")])
os.chmod(main.CONFIG_FILE, 0o644)
main.update_config(lambda c: c["settings"].update({"x": 1}))
check0600("update_config rewrites an older 0644 file as 0600", mode(main.CONFIG_FILE) == 0o600, oct(mode(main.CONFIG_FILE)))
check("…and the content is intact", json.loads(main.CONFIG_FILE.read_text())["settings"].get("x") == 1)

# an older 0644 file is tightened without a save (what app start does)
os.chmod(main.CONFIG_FILE, 0o644)
check0600("tighten() makes an existing 0644 file 0600", sf_config.tighten(main.CONFIG_FILE) and mode(main.CONFIG_FILE) == 0o600)
check("tighten() skips a missing file and does not raise", sf_config.tighten(TMP / "nope.json") is False and not (TMP / "nope.json").exists())

# ── a planted symlink, another user's file, a FIFO or a directory ────────────
# /tmp is shared: a log there must not follow a symlink into someone else's file, and a file that
# is not ours or not a regular file is refused instead of written into.
if sys.platform == "win32":
    print("  [SKIP] the symlink / owner / FIFO checks: Windows has no O_NOFOLLOW, no uid and no mkfifo")
else:
    tgt = TMP / "planted_target.log"
    tgt.write_text("someone else's\n")
    link = TMP / "planted.log"
    link.symlink_to(tgt)
    try:
        with sf_config.open_private(link, "a") as f:
            f.write("mine\n")
        followed = True
    except OSError:
        followed = False
    check("a symlink planted at the path is not followed", not followed)
    check("…and the target's content is unchanged", tgt.read_text() == "someone else's\n", repr(tgt.read_text()))
    check("…and the path is still a link", link.is_symlink())

    loose = TMP / "loose.log"
    loose.write_text("x\n")
    os.chmod(loose, 0o644)
    with sf_config.open_private(loose, "a") as f:
        f.write("y\n")
    check("a file we own with 0644 ends 0600 after open_private", mode(loose) == 0o600, oct(mode(loose)))
    check("…and it is appended to, not truncated", loose.read_text() == "x\ny\n", repr(loose.read_text()))

    fifo = TMP / "fifo.log"
    try:
        os.mkfifo(fifo)
    except (OSError, AttributeError, NotImplementedError):
        print("  [SKIP] no mkfifo here")
    else:
        try:
            with sf_config.open_private(fifo, "a") as f:      # O_NONBLOCK: refused, not waited on
                f.write("z\n")
            refused_fifo = False
        except OSError:
            refused_fifo = True
        check("a FIFO at the path is refused without hanging", refused_fifo)

    a_dir = TMP / "a_dir"
    a_dir.mkdir()
    try:
        with sf_config.open_private(a_dir, "a") as f:
            pass
        refused_dir = False
    except OSError:
        refused_dir = True
    check("a directory at the path is refused", refused_dir)

    # a file owned by another user cannot be created here: refuse it through a mocked fstat
    real_fstat = os.fstat

    def foreign(fd):
        vals = list(real_fstat(fd))
        vals[stat.ST_UID] = vals[stat.ST_UID] + 1
        return os.stat_result(vals)

    ours = TMP / "ours.log"
    ours.write_text("keep\n")
    with patch.object(os, "fstat", foreign):
        try:
            with sf_config.open_private(ours, "a") as f:
                f.write("theirs\n")
            refused_foreign = False
        except OSError:
            refused_foreign = True
    check("a file owned by another user is refused", refused_foreign)
    check("…and its content is untouched", ours.read_text() == "keep\n", repr(ours.read_text()))

# the failed write leaves the old file and no temp
real_replace = os.replace
os.replace = lambda *a, **k: (_ for _ in ()).throw(OSError("boom"))
try:
    main.save_config({"settings": {"x": 2}})
    raised = False
except OSError:
    raised = True
finally:
    os.replace = real_replace
check("a failed save raises and leaves the old file", raised and json.loads(main.CONFIG_FILE.read_text())["settings"].get("x") == 1)
check("…and no temp file", sorted(p.name for p in CFG.glob("config.json*")) == ["config.json"], [p.name for p in CFG.glob("config.json*")])

# the Telegram bridge's own writer
os.chmod(main.CONFIG_FILE, 0o644)
check("the bridge's settings writer succeeds", bt._update_settings({"y": 2}) is True)
check0600("…and leaves config.json 0600", mode(main.CONFIG_FILE) == 0o600, oct(mode(main.CONFIG_FILE)))
check("…without a temp file", sorted(p.name for p in CFG.glob("config.json*")) == ["config.json"], [p.name for p in CFG.glob("config.json*")])

# bridge log
blog = Path(bt._LOG_FILE)
bt._blog("first line")
check0600("the bridge log is created 0600", mode(blog) == 0o600, oct(mode(blog)))
old = TMP / "older_bridge.log"
old.write_text("kept\n")
os.chmod(old, 0o644)
bt._LOG_FILE = str(old)
bt._blog("more")
check0600("an older 0644 bridge log is tightened and appended to", mode(old) == 0o600 and old.read_text().startswith("kept\n"))

# js_api trail (rotated by sf_trail itself: a rotated file keeps its mode)
trail = TMP / "shellframe_jsapi.log"
sf_trail._trail(str(trail), "> demo #1")
check0600("the js_api trail is created 0600", mode(trail) == 0o600, oct(mode(trail)))
old_t = TMP / "older_jsapi.log"
old_t.write_text("a\n")
os.chmod(old_t, 0o644)
sf_trail._trail(str(old_t), "> demo #2")
check0600("an older 0644 trail is tightened", mode(old_t) == 0o600)
big = TMP / "rot_jsapi.log"
sf_trail._trail(str(big), "> x")
with open(big, "a") as f:
    f.write("z" * (sf_trail.TRAIL_MAX + 10))
sf_trail._trail(str(big), "> y")
check0600("the rotated trail (.1) is 0600", Path(str(big) + ".1").exists() and mode(str(big) + ".1") == 0o600)

# debug log: covered in tests_sf_log.py; one check here that the default path is a 0600 file
sf_log._dlog("private", "line")
check0600("the debug log is 0600", mode(sf_log.DEBUG_LOG) == 0o600, oct(mode(sf_log.DEBUG_LOG)))

# files the newer modules write: the Even endpoint's log, the Grok Bot reply table and card state (modes only)
import a2a_reply  # noqa: E402
import even_agent  # noqa: E402
import grok_link  # noqa: E402

elog = TMP / "even_agent.log"
even_agent.Log(elog).write("line")
check0600("the Even endpoint's log is 0600", mode(elog) == 0o600, oct(mode(elog)))
pend = TMP / "a2a_reply_pending.json"
a2a_reply.Pending(path=str(pend)).add("role-x", "m1")
check0600("the Grok reply table (a2a_reply_pending.json) is 0600", mode(pend) == 0o600, oct(mode(pend)))
check("…and no temp file is left beside it", sorted(q.name for q in TMP.glob("a2a_reply_pending*")) == ["a2a_reply_pending.json"])
gstate = TMP / "grok_link.json"
card = grok_link.Card(lambda: {}, None, None, None, None, None, None, None, state_path=str(gstate))
card._save_state(last_reply_at=1)
check0600("the Grok card's state file is 0600", mode(gstate) == 0o600, oct(mode(gstate)))

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
