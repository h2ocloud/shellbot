#!/usr/bin/env python3
"""Old config backups leak tokens: a new backup is 0600 from the start, old ones are tightened.

_bots_migrate(apply=True) copies config.json to config.json.bak-<time>; copy2 created the file
0644 and copied the source mode afterwards, so the backup held the bot tokens while readable.
Checked: the migration's backup is written through sf_config.write_private_atomic (0600, same
bytes as config.json), and the startup tightening (_tighten_config_backups) makes an older 0644
backup 0600 without raising on a missing folder.

Run: .venv/bin/python tests_config_backup_private.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-cfgbak-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")
import sf_config  # noqa: E402
import main  # noqa: E402
from main import Api  # noqa: E402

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

# ── startup tightening of old backups ───────────────────────────────────────
folder = TMP / "cfg"
folder.mkdir()
cfg = folder / "config.json"
cfg.write_text('{"token": "old"}', encoding="utf-8")
os.chmod(cfg, 0o600)
bak = folder / "config.json.bak-20260101-000000"
bak.write_text('{"token": "old"}', encoding="utf-8")
os.chmod(bak, 0o644)
bak_mode = mode(bak)                  # 0o666 on Windows: chmod there only sets or clears read-only
main._tighten_config_backups(folder)
if sys.platform == "win32":
    check("startup tightening is a no-op on Windows", mode(bak) == bak_mode, oct(mode(bak)))
else:
    check("startup tightening makes an old 0644 backup 0600", mode(bak) == 0o600, oct(mode(bak)))
    check("…and leaves config.json 0600", mode(cfg) == 0o600, oct(mode(cfg)))
main._tighten_config_backups(TMP / "no-such-folder")   # must not raise
check("a missing folder does not raise", True)

# ── the migration's backup writer ───────────────────────────────────────────
main.CONFIG_FILE = cfg
cfg.write_text(json.dumps(
    {"agent_roster": {"Coding": {"label": "Coding", "cmd": "claude",
                                "bot": {"avatar": {"shape": "pill", "color": "red"}}}}},
    ensure_ascii=False), encoding="utf-8")
os.chmod(cfg, 0o600)
api = Api.__new__(Api)
api._name_tabs = lambda: [{"sid": "s1", "title": "Coding"}]
api._bots_notify_ui = lambda: None
main.load_config()          # migrations may rewrite the file; the backup copies what it holds then
before = cfg.read_bytes()
out = api._bots_migrate(apply=True)
new_bak = Path(out["backup"])
check("the migration made a backup", new_bak.exists() and new_bak.parent == folder, out["backup"])
if new_bak.exists():
    if sys.platform != "win32":
        check("the new backup is 0600", mode(new_bak) == 0o600, oct(mode(new_bak)))
    check("…with the same bytes as config.json before the change", new_bak.read_bytes() == before)
    check("…and no temp file is left beside it",
          sorted(p.name for p in folder.glob("config.json.*")) ==
          ["config.json.bak-20260101-000000", new_bak.name],
          [p.name for p in folder.glob("config.json.*")])

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)