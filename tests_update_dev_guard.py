#!/usr/bin/env python3
"""The in-app update never silently replaces a development build.

Reported: a computer ran a build with commits main did not have (a branch being tried out).
main moved, the app offered an update, one click ran `git pull --ff-only`, that failed, and the
update force-synced with `git reset --hard origin/main`: the build being tried was gone, nobody
asked. Now the update fetches main first and, when commits here would be dropped, stops before it
touches anything (no reset, no auto-stash) and answers `needs_confirm`; only the app window,
after a yes, passes `replace_dev`. A plain fast-forward, a build only ahead of main, and a
force-sync that drops nothing still work as before.

Real git repos in a temp folder. pip and the .app refresh are stubbed: with APP_DIR pointed at
the temp repo they would otherwise touch the real app bundle.
Run: .venv/bin/python tests_update_dev_guard.py
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SHELLFRAME_TESTS", "1")
import main  # noqa: E402
import api_update  # noqa: E402
import app_bundle  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


TMP = pathlib.Path(tempfile.mkdtemp(prefix="sf-update-dev-"))
ORIGIN, WORK, APP = TMP / "origin.git", TMP / "work", TMP / "app"
ID = ["-c", "user.name=t", "-c", "user.email=t@example.test"]


def git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()


def commit(repo, files, msg, push=False):
    for name, text in files.items():
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    git(repo, "add", *files.keys())
    git(repo, *ID, "commit", "-q", "-m", msg)
    if push:
        git(repo, "push", "-q", "origin", "HEAD:main")
    return git(repo, "rev-parse", "HEAD")


def stashes():
    return git(APP, "stash", "list")


class U(api_update.UpdateApiMixin):
    sessions = {}


def update(*args):
    return json.loads(U().do_update(*args))


# Stubs: nothing outside the temp folder is touched.
main._venv_has_pip = lambda venv_dir: True
main._pip_install_robust = lambda venv_dir, req: (True, "stub")
main._refresh_macos_app_launcher = lambda dest: (True, "stub")
app_bundle.refresh = lambda *a, **k: []

try:
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(ORIGIN)], check=True)
    subprocess.run(["git", "clone", "-q", str(ORIGIN), str(WORK)], check=True, capture_output=True)
    git(WORK, "checkout", "-q", "-b", "main")
    (WORK / "version.json").write_text(json.dumps({"version": "0.9.1"}), encoding="utf-8")
    commit(WORK, {"version.json": json.dumps({"version": "0.9.1"}), "app.py": "print(1)\n"}, "v1", push=True)
    subprocess.run(["git", "clone", "-q", "-b", "main", str(ORIGIN), str(APP)], check=True, capture_output=True)
    main.APP_DIR = APP
    main.VERSION_FILE = APP / "version.json"

    # 1. A plain fast-forward still updates.
    new_main = commit(WORK, {"app.py": "print(2)\n"}, "main moves", push=True)
    r = update()
    check("plain fast-forward: updated", r.get("success") is True and git(APP, "rev-parse", "HEAD") == new_main, r)

    # 2. A development build: a commit here main does not have, and main moved on.
    dev = commit(APP, {"dev.py": "print('trying')\n"}, "dev build")
    new_main = commit(WORK, {"app.py": "print(3)\n"}, "main moves again", push=True)
    before = stashes()
    r = update()
    check("dev build: the update stops (success false, needs_confirm)",
          r.get("success") is False and r.get("needs_confirm") is True, r)
    check("…and says how many commits would be dropped", r.get("local_commits") == 1, r)
    check("…HEAD is still the dev build (no reset)", git(APP, "rev-parse", "HEAD") == dev)
    check("…its file is still there", (APP / "dev.py").exists())
    check("…nothing was stashed", stashes() == before, stashes())
    check("…the words say nothing changed and where to confirm",
          "main" in r.get("message", "") and r.get("dev_build") is True, r.get("message"))

    # 3. The same with local edits: they stay where they are, never stranded in a stash.
    (APP / "notes.txt").write_text("mine\n", encoding="utf-8")
    (APP / "app.py").write_text("print('edited')\n", encoding="utf-8")
    r = update()
    check("dev build with local edits: stops too", r.get("needs_confirm") is True, r)
    check("…the untracked file is untouched", (APP / "notes.txt").read_text() == "mine\n")
    check("…the edited file keeps the edit", (APP / "app.py").read_text() == "print('edited')\n")
    check("…nothing was stashed", stashes() == before, stashes())
    (APP / "notes.txt").unlink()
    git(APP, "checkout", "-q", "--", "app.py")

    # 4. Confirmed in the app window: the build is replaced with main.
    r = update(True)
    check("confirmed (replace_dev): replaced with main",
          r.get("success") is True and git(APP, "rev-parse", "HEAD") == new_main, r)
    check("…the dev build's file is gone from the tree", not (APP / "dev.py").exists())

    # 5. A build only ahead of main: nothing to update, nothing lost, no question.
    ahead = commit(APP, {"ahead.py": "print('ahead')\n"}, "ahead only")
    r = update()
    check("only ahead of main: no question, not reset",
          not r.get("needs_confirm") and git(APP, "rev-parse", "HEAD") == ahead, r)
    git(APP, "reset", "-q", "--hard", new_main)

    # 6. ff-only fails but nothing would be lost (detached HEAD on an older commit): force-sync as before.
    newest = commit(WORK, {"app.py": "print(4)\n"}, "main moves a third time", push=True)
    git(APP, "checkout", "-q", "--detach", "HEAD~1")
    r = update()
    check("detached on an ancestor: still force-synced to main",
          r.get("success") is True and git(APP, "rev-parse", "HEAD") == newest, r)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

# 7. Only the app window can confirm.
html = (HERE / "web" / "index.html").read_text(encoding="utf-8")
calls = re.findall(r"pywebview\.api\.do_update\(([^)]*)\)", html)
check("every update click goes through one helper (two calls, both in it)", len(calls) == 2, calls)
m = re.search(r"async function runUpdate\(\) \{(.*?)\n  \}\n", html, re.S)
body = m.group(1) if m else ""
check("…which asks SFDialog.confirm before it sends replace_dev",
      "needs_confirm" in body and body.find("SFDialog.confirm") < body.find("do_update(true)") and "SFDialog.confirm" in body,
      body[:300])
check("…and no other update call site remains", html.count("runUpdate()") >= 4, html.count("runUpdate()"))
i18n = (HERE / "web" / "i18n.js").read_text(encoding="utf-8")
for key in ("updateDevTitle", "updateDevReplace", "updateDevKept"):
    check(f"i18n has {key} in both languages", i18n.count(f"{key}:") == 2, i18n.count(f"{key}:"))
for rel in ("api_remote.py", "bridge_telegram.py"):
    src = (HERE / rel).read_text(encoding="utf-8")
    remote = re.findall(r"do_update\(([^)]*)\)", src)
    check(f"{rel} never passes replace_dev (a bot cannot confirm for the person)",
          all(a.strip() in ("", ) for a in remote) and "replace_dev" not in src, remote)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
