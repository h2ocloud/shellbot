#!/usr/bin/env python3
"""Only the app process writes the real config.json.

A script ran a test file through `python -c "exec(open('tests_private_files.py').read())"`; test mode
was not detected, so main.CONFIG_FILE was the user's real ~/.config/shellframe/config.json and the
test's save_config overwrote it. Now main._save_config_locked refuses the real file unless this
process is the app (sf_config.mark_app_process()) or SHELLFRAME_CONFIG_DIR says where to write.

Each case runs a child process (`python -c`) with a fresh HOME and no SHELLFRAME_TESTS /
SHELLFRAME_CONFIG_DIR / SHELLFRAME_TEST_ROOT, so the child sees the "real" config path inside that
temp folder and is not in test mode.

Run: .venv/bin/python tests_config_write_guard.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def child_env(home):
    """os.environ without the test-mode variables, with HOME / USERPROFILE pointed at `home`."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("SHELLFRAME_TESTS", "SHELLFRAME_CONFIG_DIR", "SHELLFRAME_TEST_ROOT")}
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    return env


def run_child(code, home):
    return subprocess.run([sys.executable, "-c", code], env=child_env(home), cwd=str(HERE),
                          capture_output=True, text=True, timeout=60)


def fresh_home():
    """A temp folder holding a config.json that says {"settings": {"keep": 1}}."""
    home = Path(tempfile.mkdtemp(prefix="sf-cfgguard-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
    folder = home / ".config" / "shellframe"
    folder.mkdir(parents=True)
    (folder / "config.json").write_text(json.dumps({"settings": {"keep": 1}}) + "\n")
    return home


PRE = 'import sys; from unittest.mock import MagicMock; sys.modules["webview"] = MagicMock(); import main; '

# a. a script that is not the app and chose no folder: the write is refused, the file survives
home = fresh_home()
r = run_child(PRE + 'main.save_config({"settings": {"x": 1}})', home)
kept = "keep" in (home / ".config" / "shellframe" / "config.json").read_text()
check("a script's save_config on the real config.json fails", r.returncode != 0,
      r.returncode or (r.stdout + r.stderr)[-400:])
check("…and the file still holds its old content", kept,
      (home / ".config" / "shellframe" / "config.json").read_text()[:200])

# b. SHELLFRAME_CONFIG_DIR set: the caller chose the folder, so the write happens
home = fresh_home()
env = child_env(home)
env["SHELLFRAME_CONFIG_DIR"] = str(home / ".config" / "shellframe")
r = subprocess.run([sys.executable, "-c", PRE + 'main.save_config({"settings": {"x": 1}})'],
                   env=env, cwd=str(HERE), capture_output=True, text=True, timeout=60)
data = json.loads((home / ".config" / "shellframe" / "config.json").read_text())
check("SHELLFRAME_CONFIG_DIR lets a script write the config.json", r.returncode == 0,
      r.returncode or (r.stdout + r.stderr)[-400:])
check("…and the file now holds what the script wrote", data.get("settings", {}).get("x") == 1, data)

# c. the app process marks itself: the real config.json is writable
home = fresh_home()
r = run_child(PRE + 'import sf_config; sf_config.mark_app_process(); main.save_config({"settings": {"x": 1}})', home)
data = json.loads((home / ".config" / "shellframe" / "config.json").read_text())
check("mark_app_process() lets a script write the real config.json", r.returncode == 0,
      r.returncode or (r.stdout + r.stderr)[-400:])
check("…and the file now holds what the app wrote", data.get("settings", {}).get("x") == 1, data)

# d. this process: test mode uses a folder of its own, so the guard is open
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_config  # noqa: E402
import main  # noqa: E402
check("this (test) process may write main.CONFIG_FILE", sf_config.may_write_config(main.CONFIG_FILE),
      main.CONFIG_FILE)

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
