#!/usr/bin/env python3
"""check_update also reports what the *running* process loaded.

After an update + restart the on-disk version says nothing about the code the
process is running, so check_update carries three import-time fields:
running_version, running_sha and started_at. They are captured once when
api_update is imported (never raising), so a later edit of version.json on disk
must not change them. Real git repos in a temp folder; the remote version.json
read is stubbed so the test makes no network call.
Run: .venv/bin/python tests_check_update_running.py
"""
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SHELLFRAME_TESTS", "1")
import main  # noqa: E402
import api_update  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


# The real version.json, read before anything patches main.VERSION_FILE: this is
# what the import-time snapshot had to see.
REAL_VERSION = json.loads((HERE / "version.json").read_text(encoding="utf-8"))["version"]

TMP = pathlib.Path(tempfile.mkdtemp(prefix="sf-running-"))
REPO, NOT_GIT = TMP / "repo", TMP / "not-git"


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


REMOTE = {"version": "9.9.9"}


def fake_urlopen(req, timeout=5):
    return _Resp(json.dumps({"version": REMOTE["version"]}).encode())


def broken_urlopen(req, timeout=5):
    raise OSError("no network")


class U(api_update.UpdateApiMixin):
    pass


try:
    # A real git repo for the sha check, and a plain folder for the "" fallback.
    subprocess.run(["git", "init", "-q", "-b", "main", str(REPO)], check=True, capture_output=True)
    (REPO / "main.py").write_text("print(1)\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(REPO), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(REPO), "-c", "user.name=t", "-c", "user.email=t@example.test",
                    "commit", "-q", "-m", "v1"], check=True, capture_output=True)
    NOT_GIT.mkdir()
    head = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()

    # A temp copy of version.json — the real one is never edited.
    vfile = TMP / "version.json"
    vfile.write_text(json.dumps({"version": "0.0.1"}), encoding="utf-8")

    real_app_dir, real_version_file = main.APP_DIR, main.VERSION_FILE
    main.APP_DIR = REPO
    main.VERSION_FILE = vfile
    urllib.request.urlopen = fake_urlopen
    u = U()

    # --- the three fields exist, on every reply path -----------------------
    r = json.loads(u.check_update())
    check("check_update returns running_version", "running_version" in r, r)
    check("check_update returns running_sha", "running_sha" in r, r)
    check("check_update returns started_at", "started_at" in r, r)
    check("…and the existing fields are unchanged",
          r.get("local") == "0.0.1" and r.get("remote") == REMOTE["version"]
          and r.get("update_available") is True, r)

    urllib.request.urlopen = broken_urlopen
    r2 = json.loads(u.check_update())
    check("the unreachable-GitHub reply carries the three fields too",
          all(k in r2 for k in ("running_version", "running_sha", "started_at"))
          and r2.get("error") == "Could not reach GitHub", r2)

    # --- running_version is the version.json of the import ----------------
    check("running_version equals version.json's version at import",
          api_update.RUNNING_VERSION == REAL_VERSION,
          f"import saw {api_update.RUNNING_VERSION!r}, disk says {REAL_VERSION!r}")
    check("…and it is the same value check_update reports",
          json.loads(u.check_update())["running_version"] == api_update.RUNNING_VERSION)

    # --- started_at parses and carries a UTC offset ------------------------
    started = api_update.RUNNING_STARTED_AT
    dt = datetime.fromisoformat(started)
    check("started_at parses with datetime.fromisoformat", dt is not None, started)
    check("…and has a UTC offset", dt.tzinfo is not None and dt.utcoffset() is not None, started)

    # --- the snapshot is frozen at import ----------------------------------
    vfile.write_text(json.dumps({"version": "7.7.7"}), encoding="utf-8")
    check("editing version.json on disk does not change running_version",
          api_update.RUNNING_VERSION == REAL_VERSION, api_update.RUNNING_VERSION)
    check("…while `local` follows the file on disk",
          json.loads(u.check_update())["local"] == "7.7.7")
    check("…and running_version still does not",
          json.loads(u.check_update())["running_version"] == REAL_VERSION)

    # --- the helper itself: sha from a repo, "" without one ----------------
    ver, sha, at = api_update._running_snapshot()
    check("_running_snapshot reads the version of the patched version.json", ver == "7.7.7", ver)
    check("_running_snapshot reads git HEAD of the patched APP_DIR", sha == head, sha)
    check("_running_snapshot still reports the process' start time", at == started, at)

    main.APP_DIR = NOT_GIT
    check("running_sha is \"\" when git is unavailable",
          api_update._running_snapshot()[1] == "", api_update._running_snapshot())

    main.VERSION_FILE = TMP / "missing.json"
    check("a missing version.json falls back to \"\" instead of raising",
          api_update._running_snapshot()[0] == "", api_update._running_snapshot())
finally:
    main.APP_DIR, main.VERSION_FILE = real_app_dir, real_version_file
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)