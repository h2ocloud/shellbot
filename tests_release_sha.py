#!/usr/bin/env python3
"""`scripts/release.sh --sha <40-hex>`: tagging a commit that is not HEAD.

The script used to insist the HEAD message starts with `v<ver>`, so a release
whose commit was overtaken by a later one could not be tagged at all. `--sha`
tags an exact commit instead, after checking that it exists, that its
version.json carries this version, and that it is an ancestor of (or equal to)
HEAD.

No network and nothing in this repo is touched: every case runs the script
copied into a temporary git repo it builds itself, with
SHELLFRAME_RELEASE_DRY_RUN=1, so no push, no tag and no GitHub release happens.

The repo is built with a git that can write: the `git` on PATH may be a
read-only shim (a worker's is), so the test looks for one that can `git init`
and puts it first on PATH for the script too.

Run: .venv/bin/python tests_release_sha.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "scripts" / "release.sh"
BASH = "/bin/bash"
if sys.platform == "win32":          # release.sh is the maintainers' macOS script: there is no /bin/bash here
    print("SKIP tests_release_sha.py: scripts/release.sh runs on macOS only")
    sys.exit(0)
passed = failed = 0


def find_git() -> str:
    """A git that can write: the first candidate that can `git init` in a temp folder."""
    for cand in (shutil.which("git"), "/opt/homebrew/bin/git", "/usr/bin/git", "/usr/local/bin/git"):
        if not cand:
            continue
        with tempfile.TemporaryDirectory(prefix="sf-git-") as d:
            if subprocess.run([cand, "init", "-q", d], capture_output=True).returncode == 0:
                return cand
    sys.exit("no git that can init found")


GIT = find_git()


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}")
        for line in str(detail).splitlines()[-20:]:
            print(f"         {line}")


def git(repo: Path, *args):
    r = subprocess.run([GIT, "-C", str(repo), *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {args}: {r.stderr}")
    return r.stdout.strip()


def commit(repo: Path, message: str, version: str = "0.75.0") -> str:
    """Write version.json + CHANGELOG.md (if missing) and commit everything."""
    (repo / "version.json").write_text('{"version": "%s"}\n' % version)
    changelog = repo / "CHANGELOG.md"
    if not changelog.exists():
        changelog.write_text(f"# Changelog\n\n## v{version}\n\n- something\n")
    with (repo / "notes.txt").open("a") as fh:          # every commit has a change
        fh.write(message + "\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def make_repo(tmp: Path) -> Path:
    """A temporary repo with the script in scripts/, on a clean branch."""
    repo = tmp / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "bin").mkdir()
    (repo / "bin" / "git").symlink_to(GIT)
    shutil.copy(SCRIPT, repo / "scripts" / "release.sh")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "tester@example.invalid")
    git(repo, "config", "user.name", "Tester")
    return repo


def run(repo: Path, *args):
    """Run the script's copy in this repo; the dry run stops before any push or tag."""
    env = dict(os.environ, SHELLFRAME_RELEASE_DRY_RUN="1",
               PATH=f"{repo / 'bin'}{os.pathsep}{os.environ['PATH']}")
    r = subprocess.run([BASH, str(repo / "scripts" / "release.sh"), *args],
                      cwd=str(repo), env=env, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def tags(repo: Path):
    return git(repo, "tag", "--list")


check("scripts/release.sh parses with the system bash",
      subprocess.run([BASH, "-n", str(SCRIPT)], capture_output=True, text=True).returncode == 0)

with tempfile.TemporaryDirectory(prefix="sf-rel-") as d:
    tmp = Path(d)
    repo = make_repo(tmp)

    # A first commit that carries the version, then a later commit that does not
    # mention the version — the case --sha exists for.
    release_sha = commit(repo, "v0.75.0: release", "0.75.0")
    other_sha = commit(repo, "docs: a note after the release", "0.75.0")
    check("the temp repo has a release commit and a later one",
          release_sha != other_sha and git(repo, "log", "-1", "--pretty=%s") == "docs: a note after the release")

    # --- a good sha: not HEAD, HEAD message not starting with v<ver> ---
    rc, out = run(repo, "--sha", release_sha)
    check("--sha with a good commit: it prints the full 40-character sha it would tag",
          rc == 0 and re.search(rf"\[dry-run\] would tag v0\.75\.0 at [0-9a-f]{{40}}", out)
          and release_sha in out, f"rc={rc}\n{out}")
    check("…and the sha it names is the one asked for",
          re.search(rf"would tag v0\.75\.0 at ({re.escape(release_sha)})", out) is not None, out)
    check("…it would push the branch and the tag, and release on GitHub",
          "git push origin main" in out and "git push origin v0.75.0" in out
          and "gh release create v0.75.0" in out, out)
    check("…the dry run creates no tag and pushes nothing", tags(repo) == "", tags(repo))

    # --- an unknown sha ---
    unknown = "0" * 40
    rc, out = run(repo, "--sha", unknown)
    check("--sha with a sha that is not a commit: refuses", rc != 0 and "not a commit" in out, f"rc={rc}\n{out}")

    # --- a sha whose version.json says another version ---
    old = make_repo(tmp / "old")
    old_sha = commit(old, "v0.74.0: release", "0.74.0")
    commit(old, "v0.75.0: the bump after it", "0.75.0")
    rc, out = run(old, "--sha", old_sha)
    check("…a sha whose version.json has another version: refuses",
          rc != 0 and "says 0.74.0" in out and "0.75.0" in out, f"rc={rc}\n{out}")

    # --- a sha that is not an ancestor of HEAD ---
    side = make_repo(tmp / "side")
    side_sha = commit(side, "v0.75.0: release", "0.75.0")
    git(side, "checkout", "-q", "-b", "side")
    side_tip = commit(side, "side: a commit main never saw", "0.75.0")
    git(side, "checkout", "-q", "main")
    rc, out = run(side, "--sha", side_tip)
    check("…a sha that is not an ancestor of HEAD: refuses",
          rc != 0 and "not an ancestor of HEAD" in out, f"rc={rc}\n{out}")

    # --- a sha that is HEAD ---
    rc, out = run(repo, "--sha", other_sha)
    check("…a sha equal to HEAD is allowed (HEAD is an ancestor of itself)",
          rc == 0 and other_sha in out, f"rc={rc}\n{out}")

    # --- bad --sha arguments ---
    rc, out = run(repo, "--sha", "abc")
    check("--sha that is not 40 hex characters: refuses", rc != 0 and "40 hex" in out, f"rc={rc}\n{out}")
    rc, out = run(repo, "--sha")
    check("--sha with no value: refuses", rc != 0 and "needs a 40-hex" in out, f"rc={rc}\n{out}")
    rc, out = run(repo, "--branch", "main")
    check("an unknown argument: refuses", rc != 0 and "unknown argument" in out, f"rc={rc}\n{out}")

    # --- without --sha, the old HEAD-message rule still applies ---
    rc, out = run(repo)
    check("without --sha: the HEAD-message rule still applies (HEAD is not a v<ver> commit)",
          rc != 0 and "HEAD commit message doesn't start with v0.75.0" in out, f"rc={rc}\n{out}")
    rc, out = run(repo, "--sha", release_sha)
    check("…and --sha is what skips it", rc == 0, f"rc={rc}\n{out}")

    # --- a dirty tree still stops the run ---
    (repo / "notes.txt").write_text("half-finished\n")
    rc, out = run(repo, "--sha", release_sha)
    check("a dirty working tree still stops the run, with --sha or without",
          rc != 0 and "working tree dirty" in out, f"rc={rc}\n{out}")
    git(repo, "clean", "-fd")

    # --- the real run: a local origin and a stub gh, so nothing reaches the network ---
    real = make_repo(tmp / "real")
    release_sha = commit(real, "v0.75.0: release", "0.75.0")
    commit(real, "docs: a note after the release", "0.75.0")
    origin = tmp / "origin.git"
    git(real, "clone", "-q", "--bare", str(real), str(origin))
    git(real, "remote", "add", "origin", str(origin))
    stubs = tmp / "stubs"                     # outside the repo: a file here would make it dirty
    stubs.mkdir()
    (stubs / "gh").write_text("#!/bin/sh\nexit 0\n")
    (stubs / "gh").chmod(0o755)
    env = dict(os.environ, PATH=f"{stubs}{os.pathsep}{real / 'bin'}{os.pathsep}{os.environ['PATH']}")
    r = subprocess.run([BASH, str(real / "scripts" / "release.sh"), "--sha", release_sha],
                       cwd=str(real), env=env, capture_output=True, text=True)
    tagged = git(real, "rev-list", "-n", "1", "v0.75.0") if r.returncode == 0 else ""
    check("for real (a local origin and a stub gh): the tag lands on the --sha commit, not HEAD",
          r.returncode == 0 and tagged == release_sha and release_sha in r.stdout,
          f"rc={r.returncode}\ntagged={tagged}\n{r.stdout}{r.stderr}")
    check("…and it pushes the branch and the tag to that origin",
          git(origin, "rev-list", "-n", "1", "main") == git(real, "rev-parse", "HEAD")
          and git(origin, "rev-list", "-n", "1", "v0.75.0") == release_sha, r.stdout + r.stderr)

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)