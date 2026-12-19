"""Api mixin — 版本與更新域（God-class 分批拆解 第二批）.

版本/CHANGELOG、檢查更新、git pull + 依賴安裝的自我更新、App 自我重啟。

行為與搬家前相同（僅搬家）；main.py 的全域經 api_host 的 late-bound `main` 取得。
"""

import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from api_host import main
import app_bundle
import restart_wait
import update_guard
import win_instance
from sf_log import _dlog, TMP_DIR


_DOCS_ONLY: dict = {}


def _doc_path(name: str) -> bool:
    """A file the running app never reads: the docs site, QA screenshots, Markdown, the repo's GitHub files."""
    n = name.strip()
    return n.startswith(("docs/", "qa-shots/", ".github/")) or n.lower().endswith(".md")

_PID_FILE = TMP_DIR / "shellframe.pid"

# What this process loaded, captured once at import. After an update + restart
# nobody can tell from the on-disk version whether the running process is the
# new code, so check_update reports these three alongside it.
_IMPORT_TS = time.time()


def _running_snapshot():
    """(version, sha, started_at) as of this process' start. Never raises.

    version and sha are what version.json and git HEAD said when this process
    started; started_at is when it started. Every field falls back to "" — an
    import-time failure here would take the whole app down, and main.py binds
    api_host before importing this module, so a missing path is the only
    expected error.
    """
    try:
        started = datetime.fromtimestamp(_IMPORT_TS).astimezone().isoformat(timespec="seconds")
    except Exception:
        started = ""
    try:
        version = json.loads(main.VERSION_FILE.read_text(encoding="utf-8"))["version"]
    except Exception:
        version = ""
    try:
        r = subprocess.run(["git", "-C", str(main.APP_DIR), "rev-parse", "HEAD"],
                           capture_output=True, text=True, timeout=3)
        sha = r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        sha = ""
    return version, sha, started


RUNNING_VERSION, RUNNING_SHA, RUNNING_STARTED_AT = _running_snapshot()

# Two restarts racing each other: the second one must not start a second relaunch helper
# while the first is still arranging its own. `_RESTARTING` is the flag, `_RESTART_LOCK`
# the only thing that reads and clears it.
_RESTARTING = 0.0                 # monotonic time a restart began; 0.0 = none in progress
_RESTART_LOCK = threading.Lock()
_RESTART_HOLD_S = 30.0            # a restart that reported success but never exited frees it after this


def _running_fields() -> dict:
    """The three import-time fields, for check_update's reply."""
    return {"running_version": RUNNING_VERSION,
            "running_sha": RUNNING_SHA,
            "started_at": RUNNING_STARTED_AT}


class UpdateApiMixin:
    def get_version(self) -> str:
        """Return current local version info."""
        try:
            return main.VERSION_FILE.read_text(encoding='utf-8')
        except:
            return json.dumps({"version": "unknown", "channel": "main"})

    def get_changelog(self) -> str:
        """Return changelog content."""
        changelog = main.APP_DIR / "CHANGELOG.md"
        try:
            return changelog.read_text(encoding='utf-8')
        except:
            return ""

    def check_update(self) -> str:
        """Check GitHub for latest version. Returns JSON with local, remote, update_available."""
        try:
            local = json.loads(main.VERSION_FILE.read_text(encoding='utf-8')) if main.VERSION_FILE.exists() else {"version": "0.0.0"}
        except:
            local = {"version": "0.0.0"}

        remote_ver = None
        try:
            bust = int(time.time())
            req = urllib.request.Request(
                f"{main.REPO_URL}?t={bust}",
                headers={"User-Agent": "shellframe",
                         "Cache-Control": "no-cache", "Pragma": "no-cache"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                remote_ver = json.loads(resp.read().decode()).get("version")
        except Exception:
            pass

        def _git(*args, timeout=8):
            try:
                r = subprocess.run(["git", "-C", str(main.APP_DIR), *args],
                                   capture_output=True, text=True, timeout=timeout)
                return r.stdout.strip() if r.returncode == 0 else ""
            except Exception:
                return ""
        local_sha = _git("rev-parse", "HEAD")
        ls = _git("ls-remote", "origin", "-h", "refs/heads/main")
        remote_sha = ls.split()[0] if ls else ""
        if local_sha and remote_sha:
            has_update = remote_sha != local_sha
            if has_update:
                anc = subprocess.run(
                    ["git", "-C", str(main.APP_DIR), "merge-base",
                     "--is-ancestor", remote_sha, "HEAD"],
                    capture_output=True, timeout=8)
                if anc.returncode == 0:
                    has_update = False
            if has_update and remote_ver and remote_ver == local.get("version"):
                docs = _DOCS_ONLY.get(remote_sha)
                if docs is None:
                    _git("fetch", "-q", "origin", "main", timeout=20)
                    names = [n for n in _git("diff", "--name-only", "HEAD", remote_sha).splitlines() if n.strip()]
                    docs = _DOCS_ONLY[remote_sha] = bool(names) and all(_doc_path(n) for n in names)
                if docs:
                    has_update = False
            return json.dumps({
                "local": local["version"],
                "remote": remote_ver or local["version"],
                "update_available": has_update,
                "remote_sha": remote_sha[:7],
                **_running_fields(),
            })

        if remote_ver is None:
            return json.dumps({"local": local["version"], "remote": None,
                               "update_available": False,
                               "error": "Could not reach GitHub",
                               **_running_fields()})
        def _vtuple(s):
            out = []
            for x in str(s).split("."):
                m = re.match(r"\d+", x)
                out.append(int(m.group()) if m else 0)
            return tuple(out)
        has_update = _vtuple(remote_ver) > _vtuple(local.get("version", "0"))
        return json.dumps({
            "local": local["version"],
            "remote": remote_ver,
            "update_available": has_update,
            **_running_fields(),
        })

    def do_update(self, replace_dev: bool = False) -> str:
        """Full upgrade with defensive fallbacks so a half-bad state doesn't brick the install.

        A development build (commits here that main does not have, main not contained in HEAD)
        is never replaced silently: the update stops before touching anything and answers
        `needs_confirm` (update_guard). Only the app window passes `replace_dev` after the person
        confirms; sfctl, Telegram and Frame Link call this without it and get the refusal.

        Steps (each with its own recovery):
          1. Auto-stash dirty working tree (so local edits never block pull).
          2. `git pull --ff-only` → on failure, `git fetch && git reset --hard origin/main`
             (force-sync to remote; the stash in step 1 preserves user work).
          3. `python -m pip install -r requirements.txt` → on failure, recreate
             `.venv` from scratch and retry once.
          4. Refresh `.app` bundle (macOS). Never touches the source .app in
             APP_DIR, so if copy fails the user can still launch via CLI.

        Recovery hint (always returned on total failure):
          curl -fsSL https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.sh | bash
        """
        post_steps = []
        RECOVERY_CMD = ("curl -fsSL "
                        "https://raw.githubusercontent.com/h2ocloud/shellbot/main/install.sh "
                        "| bash")
        try:
            if not (main.APP_DIR / ".git").exists():
                post_steps.append(".git missing — running install.sh to re-initialize")
                ok, msg = main._run_install_sh()
                if ok:
                    try:
                        new_ver = json.loads(main.VERSION_FILE.read_text(encoding='utf-8'))["version"]
                    except Exception:
                        new_ver = "unknown"
                    post_steps.append(f"install.sh: {msg}")
                    return json.dumps({
                        "success": True,
                        "message": "Reinitialized via install.sh",
                        "version": new_ver,
                        "can_hot_reload": False,
                        "needs_restart": True,
                        "changed_files": [],
                        "post_steps": post_steps,
                    })
                else:
                    return json.dumps({
                        "success": False,
                        "message": f"install.sh failed: {msg}",
                        "post_steps": post_steps,
                        "recovery": RECOVERY_CMD,
                    })

            old_head = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=str(main.APP_DIR),
                capture_output=True, text=True, timeout=10
            ).stdout.strip()

            if not replace_dev:
                dropped = update_guard.held(main.APP_DIR)
                if dropped:
                    return json.dumps(update_guard.refusal(dropped, post_steps))

            try:
                status = subprocess.run(
                    ["git", "status", "--porcelain"],
                    cwd=str(main.APP_DIR),
                    capture_output=True, text=True, timeout=10
                )
                if status.stdout.strip():
                    stash_tag = f"shellframe-auto-{int(time.time())}"
                    stash = subprocess.run(
                        ["git", "stash", "push", "-u", "-m", stash_tag],
                        cwd=str(main.APP_DIR),
                        capture_output=True, text=True, timeout=15
                    )
                    if stash.returncode == 0:
                        post_steps.append(f"stashed local changes ({stash_tag})")
                    else:
                        post_steps.append(f"stash skipped: {stash.stderr.strip()[:80]}")
            except Exception as e:
                post_steps.append(f"stash check failed: {e}")

            pull_out = ""
            pull = subprocess.run(
                ["git", "pull", "--ff-only"],
                cwd=str(main.APP_DIR),
                capture_output=True, text=True, timeout=45
            )
            if pull.returncode == 0:
                pull_out = pull.stdout.strip()
            else:
                post_steps.append(f"ff-only pull failed: {pull.stderr.strip()[:100]} — falling back to force-sync")
                fetch = subprocess.run(
                    ["git", "fetch", "origin", "main"],
                    cwd=str(main.APP_DIR),
                    capture_output=True, text=True, timeout=45
                )
                if fetch.returncode != 0:
                    return json.dumps({
                        "success": False,
                        "message": f"git fetch failed: {fetch.stderr.strip()[-200:]}",
                        "post_steps": post_steps,
                        "recovery": RECOVERY_CMD,
                    })
                # The check above could not fetch, this fetch could: ask again before the reset.
                dropped = 0 if replace_dev else update_guard.held(main.APP_DIR)
                if dropped:
                    return json.dumps(update_guard.refusal(dropped, post_steps))
                reset = subprocess.run(
                    ["git", "reset", "--hard", "origin/main"],
                    cwd=str(main.APP_DIR),
                    capture_output=True, text=True, timeout=15
                )
                if reset.returncode != 0:
                    return json.dumps({
                        "success": False,
                        "message": f"git reset failed: {reset.stderr.strip()[-200:]}",
                        "post_steps": post_steps,
                        "recovery": RECOVERY_CMD,
                    })
                post_steps.append("force-synced to origin/main")
                pull_out = reset.stdout.strip()

            try:
                new_ver = json.loads(main.VERSION_FILE.read_text(encoding='utf-8'))["version"]
            except Exception:
                new_ver = "unknown"

            changed_files = []
            needs_restart = False
            if old_head:
                diff = subprocess.run(
                    ["git", "diff", "--name-only", old_head, "HEAD"],
                    cwd=str(main.APP_DIR),
                    capture_output=True, text=True, timeout=10
                )
                changed_files = [f for f in diff.stdout.strip().split('\n') if f]
                needs_restart = any(
                    f.endswith('.py') or f == 'requirements.txt' or f == 'filters.json'
                    for f in changed_files
                )

            req_changed = 'requirements.txt' in changed_files
            venv_dir = main.APP_DIR / ".venv"
            req_file = str(main.APP_DIR / "requirements.txt")
            if req_changed or not main._venv_has_pip(venv_dir):
                pip_ok, pip_msg = main._pip_install_robust(venv_dir, req_file)
                post_steps.append(f"pip install: {pip_msg}")
                if not pip_ok:
                    post_steps.append("venv may be broken — try recovery command")
                    return json.dumps({
                        "success": False,
                        "message": f"pip install failed: {pip_msg}",
                        "version": new_ver,
                        "post_steps": post_steps,
                        "recovery": RECOVERY_CMD,
                    })

            if not main.IS_WIN:
                try:
                    post_steps += app_bundle.refresh(main.APP_DIR / app_bundle.TEMPLATE,
                                                     prepare=main._refresh_macos_app_launcher)
                except Exception as e:
                    post_steps.append(f".app refresh failed: {e}")

            has_sessions = len(self.sessions) > 0
            return json.dumps({
                "success": True,
                "message": pull_out,
                "version": new_ver,
                "can_hot_reload": has_sessions and not needs_restart,
                "needs_restart": needs_restart,
                "changed_files": changed_files,
                "post_steps": post_steps,
                "platform": platform.system(),
            })
        except Exception as e:
            return json.dumps({
                "success": False,
                "message": str(e),
                "post_steps": post_steps,
                "recovery": RECOVERY_CMD,
            })

    def restart_app(self, confirm: bool = False) -> str:
        """Restart the app — spawns a new instance and exits the current one.

        A second call while the first is still running returns "already restarting"
        and starts nothing: two restarts in a row would otherwise spawn two helpers.
        """
        global _RESTARTING
        with _RESTART_LOCK:
            if _RESTARTING and time.monotonic() - _RESTARTING < _RESTART_HOLD_S:
                return json.dumps({"success": False, "error": "already restarting",
                                   "message": "already restarting"})
            _RESTARTING = time.monotonic()
        started = False
        try:
            out = self._restart_app(confirm)
            try:
                started = json.loads(out).get("success") is True
            except (ValueError, AttributeError):
                started = False
            return out
        finally:
            # Success returns before the app exits (it exits ~0.8 s later on a thread), so the
            # flag stays set then; a failure, or a request that still needs confirming, frees it.
            if not started:
                with _RESTART_LOCK:
                    _RESTARTING = 0.0

    def _restart_app(self, confirm: bool = False) -> str:
        """The restart itself; `restart_app` guards re-entry around it.

        tmux-backed sessions persist; the new instance reattaches on startup.

        Strategies (tried in order):
          macOS:   `open -n` the installed ShellBot.app → launcher → python relaunch
          Windows: pythonw.exe main.py (no console window; win_instance.relaunch)
          Linux:   launcher script → python relaunch
        """
        try:
            spawned = False
            err_msgs = []
            in_place_restart = False

            def _find_macos_app_path():
                return app_bundle.find(template_dir=main.APP_DIR)

            def _schedule_macos_app_relaunch(app_path: Path):
                """Launch via the .app bundle after this PID exits.

                Opening the bundle before the old process has quit can be a
                no-op on some LaunchServices states. Replacing the process via
                execv is reliable but loses the .app identity and shows up as
                Python in Dock, so keep the handoff outside this process and
                retry `open -n` after the old PID is gone.
                """
                restart_wait.spawn_relaunch(os.getpid(), app_path, main.DEBUG_LOG, _PID_FILE)

            if main.IS_WIN:
                # This used to refuse outright whenever any session existed,
                # never applied, and the dialog's only button said "blocked".
                if self.sessions and not confirm:
                    n = len(self.sessions)
                    return json.dumps({
                        "success": False,
                        "needs_confirm": True,
                        "session_count": n,
                        "message": (
                            f"Windows has no tmux, so restarting recreates your {n} "
                            "tab(s) from their saved commands and labels — scrollback "
                            "and any in-progress AI conversation are lost. Anything "
                            "running in a tab is stopped."
                        ),
                        "preserves_sessions": False,
                    })
                # never runs on a console window: closing one ended the app without a word.
                restart_env = dict(os.environ, **{win_instance.RESTART_ENV: str(os.getpid())})
                argv, flags, what = win_instance.relaunch(main.APP_DIR, sys.executable)
                try:
                    subprocess.Popen(
                        argv,
                        cwd=str(main.APP_DIR),
                        creationflags=flags,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        close_fds=True,
                        env=restart_env,
                    )
                    spawned = True
                    _dlog("restart", f"started the new instance via {what}")
                except Exception as e:
                    err_msgs.append(f"relaunch via {what} failed: {e}")
            else:
                if platform.system() == "Darwin":
                    app_path = _find_macos_app_path()
                    if app_path:
                        try:
                            _schedule_macos_app_relaunch(app_path)
                            spawned = True
                        except Exception as e:
                            err_msgs.append(f".app relaunch schedule failed: {e}")
                    else:
                        err_msgs.append("ShellBot.app not found")
                else:
                    try:
                        def _exec_soon():
                            time.sleep(0.8)
                            try:
                                self.cleanup_all()
                            except Exception as e:
                                main._dlog("restart", f"cleanup before exec failed: {e}")
                            try:
                                os.chdir(str(main.APP_DIR))
                            except Exception:
                                main._swallow("restart_app._exec_soon:4976")
                            main._dlog("restart", f"exec in-place python={sys.executable!r}")
                            os.execv(sys.executable, [sys.executable, str(main.APP_DIR / "main.py")])

                        threading.Thread(target=_exec_soon, daemon=True).start()
                        spawned = True
                        in_place_restart = True
                    except Exception as e:
                        err_msgs.append(f"in-place exec schedule failed: {e}")

                app_path = _find_macos_app_path()
                if not spawned and app_path:
                    try:
                        _schedule_macos_app_relaunch(app_path)
                        spawned = True
                    except Exception as e:
                        err_msgs.append(f"open -n <path> failed: {e}")

                if not spawned and app_path and platform.system() == "Darwin":
                    marked = False
                    try:
                        marked = restart_wait.write_marker(_PID_FILE, os.getpid())
                        subprocess.Popen(
                            ["/usr/bin/open", "-n", "-a", str(app_path)],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        spawned = True
                    except Exception as e:
                        if marked:
                            restart_wait.drop_marker(_PID_FILE)   # nothing will read it
                        err_msgs.append(f"open -n -a failed: {e}")

                if not spawned and platform.system() != "Darwin":
                    marked = False
                    try:
                        marked = restart_wait.write_marker(_PID_FILE, os.getpid())
                        subprocess.Popen(
                            [sys.executable, str(main.APP_DIR / "main.py")],
                            cwd=str(main.APP_DIR),
                            start_new_session=True,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        spawned = True
                    except Exception as e:
                        if marked:
                            restart_wait.drop_marker(_PID_FILE)   # nothing will read it
                        err_msgs.append(f"python relaunch failed: {e}")

            if not spawned:
                return json.dumps({"success": False, "message": "; ".join(err_msgs) or "no spawn method worked"})

            if not in_place_restart:
                def _exit_soon():
                    time.sleep(0.8)
                    t0, n = time.monotonic(), len(self.sessions)
                    try:
                        self.cleanup_all()
                    except Exception:
                        main._swallow("restart_app._exit_soon:5043")
                    _dlog("restart", f"closed {n} tab(s) in {time.monotonic() - t0:.1f}s; this instance exits")
                    try:
                        main._release_pid_file()
                    except Exception:
                        pass
                    os._exit(0)
                threading.Thread(target=_exit_soon, daemon=True).start()
            return json.dumps({"success": True})
        except Exception as e:
            import traceback
            traceback.print_exc()
            return json.dumps({"success": False, "message": str(e)})
