"""Keep the in-app update from silently replacing a development build.

Why: the update does `git pull --ff-only` and, when that fails, force-syncs with
`git reset --hard origin/main`. On a computer that runs a build with commits main does not
have (a branch being tried out before it is merged), the update check still offers an update
as soon as main moves, and one click replaced that build with main: its commits gone from the
working tree, the features being tried with them, and nobody asked.

`held()` is asked before the update touches anything (before the auto-stash, so local edits are
never left stranded in a stash by an update that then stops): it fetches main and answers how
many commits here main does not have, but only when the update would really drop them, i.e.
when main is not already contained in HEAD (a build that is only ahead of main has nothing to
update and loses nothing). 0 means go ahead: nothing local would be lost, or the fetch failed
and the update's own fetch will report that. The person replaces the build only from the app
window, after a confirm; sfctl, Telegram and Frame Link get the refusal and its words.

中文：開發版（有 main 沒有的 commit）按「更新」時，原本 ff-only 失敗就 reset --hard origin/main，
開發線被靜默蓋掉。現在先抓 main 來比：本機有 main 沒有的 commit、而且 main 不在 HEAD 裡，
就停下、什麼都不動，要在 App 畫面確認才換；遠端（sfctl、Telegram、Frame Link）只拿到拒絕。
"""
import subprocess

import sf_lang


def _git(app_dir, *args, timeout=15):
    try:
        r = subprocess.run(["git", "-C", str(app_dir), *args],
                           capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r


def held(app_dir, fetch_timeout=45) -> int:
    """How many commits on HEAD the update would drop (0 = nothing would be lost)."""
    fetch = _git(app_dir, "fetch", "-q", "origin", "main", timeout=fetch_timeout)
    if fetch is None or fetch.returncode != 0:
        return 0
    contained = _git(app_dir, "merge-base", "--is-ancestor", "FETCH_HEAD", "HEAD")
    if contained is not None and contained.returncode == 0:
        return 0
    count = _git(app_dir, "rev-list", "--count", "FETCH_HEAD..HEAD")
    if count is None or count.returncode != 0:
        return 0
    try:
        return int((count.stdout or "0").strip() or 0)
    except ValueError:
        return 0


def refusal(n: int, post_steps=None) -> dict:
    """The answer when the update stops: nothing was changed; only the app window can confirm."""
    return {
        "success": False,
        "needs_confirm": True,
        "dev_build": True,
        "local_commits": n,
        "message": sf_lang.ui(
            f"This computer runs a development build: {n} commit(s) here are not on main. "
            "Updating would replace it with main and those commits would be gone from it. "
            "Nothing was changed. To replace it anyway, confirm in the ShellBot window.",
            f"這台跑的是開發版：有 {n} 個 commit 不在 main 上。更新會把它換成 main，"
            "這些 commit 就不在這台了。什麼都沒動。真的要換，請在 ShellBot 視窗上確認。"),
        "post_steps": list(post_steps or []),
    }
