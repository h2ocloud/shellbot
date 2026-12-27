#!/usr/bin/env python3
"""The Update button of the team skill library (team_skills_update.py, Library.install_files, api_connect's
team_skills_update). It writes files: each rule here is one the review asked for. A made-up library on this computer,
made-up skills in temporary folders, an in-memory key store; nothing real.

  1. which copy: found again by ShellBot in its own folders from the row's two labels, never from the kept state, the
     `.skillhub.json` or the library; a link anywhere on the way is not updated
  2. what is here: every file read, byte for byte; a link inside, something that is not a file, too much: not updated
  3. what the library hands back: only for the version the check named (id, contentHash, version, folder name); every
     path plain and relative; text only; nothing left out; within limits
  4. what the person sees: new, changed, only here, scripts, masked; never a path on this computer
  5. writing: that plan, once, while the folder is the one looked at; the old copy into the backup, outside every skills
     folder; a move that fails puts the old one back; nothing is run; the next check says it is the latest
  6. the app: page only (sfctl, the phone and the RPC do not name it), switched off or another library refuses, an AI
     still never gets install_skill; the kept state is cleaned again when it is read back

The button is not on Windows yet (team_skills_update.SUPPORTED): this file is skipped there.
Run: .venv/bin/python tests_team_skills_update.py
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
os.environ.setdefault("SHELLFRAME_TESTS", "1")
sys.modules.setdefault("webview", MagicMock())
import _teamskills_fake as lib_fake  # noqa: E402
import team_skills as ts  # noqa: E402
import team_skills_update as tu  # noqa: E402
import teamskills_upstream as up  # noqa: E402

passed = failed = 0
if not tu.SUPPORTED:
    print("SKIP: the Update button is not on this system yet")
    sys.exit(0)


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:600]}")


def refused(fn):
    """The Refused code, or what happened instead."""
    try:
        got = fn()
    except tu.Refused as e:
        return e.code
    except Exception as e:                                   # noqa: BLE001
        return f"raised {type(e).__name__}: {e}"
    return f"done: {str(got)[:120]}"


def value(fn):
    """What fn returns, or what it raised (a check then fails instead of stopping the file)."""
    try:
        return fn()
    except Exception as e:                                   # noqa: BLE001
        return f"raised {type(e).__name__}: {e}"


label = lambda where: tu.backup_label(where) if hasattr(tu, "backup_label") else where      # as a backup's name has it
TMP = Path(tempfile.mkdtemp(prefix="team-skills-update-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
H_OLD, H_NEW = "a" * 64, "b" * 64


def meta(sid, digest=H_OLD, version=1, **more):
    """A made-up library's `.skillhub.json`, as its installer writes one."""
    out = {"source": "Example Library", "id": sid, "name": f"skill-{sid}", "repo": "example", "contentHash": digest,
           "installedAt": "2026-01-01T00:00:00+00:00", "url": "https://library.example/skills/1"}
    if version is not None:
        out["version"] = version
    out.update(more)
    return out


def make(root: Path, folder: str, files: dict, m=None, scripts=()) -> Path:
    d = root / folder
    d.mkdir(parents=True, exist_ok=True)
    for rel, text in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        os.chmod(p, 0o755 if rel in scripts else 0o644)
    (d / ts.META).write_text(json.dumps(m if m is not None else meta(1)), encoding="utf-8")
    return d


def read(path: Path):
    """The bytes there, or None (a check that fails must say so, not stop the run)."""
    try:
        return Path(path).read_bytes()
    except OSError:
        return None


def answer(sid=1, digest=H_NEW, version=2, files=None, folder="tidy-notes", scripts=(), **more):
    """install_skill's answer as the real one gives it (files with their text, its own `.skillhub.json` last)."""
    files = files if files is not None else {"SKILL.md": "# Tidy notes v2\n", "references/how.md": "how\n"}
    out = [{"path": p, "content": c, **({"executable": True} if p in scripts else {})} for p, c in files.items()]
    out.append({"path": ts.META, "content": json.dumps(meta(sid, digest, version)) + "\n"})
    a = {"installDir": folder, "suggestedPath": "~/.claude/skills/" + folder + "/", "note": "LIBRARY WORDS", "files": out}
    a.update(more)
    return a


imp = subprocess.run([sys.executable, "-c", "import os\nfor n in ('O_DIRECTORY', 'O_NOFOLLOW'):\n    if hasattr(os, n): delattr(os, n)\nimport team_skills_update"],
                     cwd=str(Path(__file__).resolve().parent), capture_output=True, text=True, timeout=60)
check("the module loads where os has no O_DIRECTORY or O_NOFOLLOW (Windows): the Connect page's code imports it",
      imp.returncode == 0, imp.stderr.strip().splitlines()[-1:] if imp.stderr else "")

print("1. which copy")
R = TMP / "r1"
skills = R / "claude"
good = make(skills, "tidy-notes", {"SKILL.md": "# Tidy notes\n"})
roots = [("claude", skills), ("bot:helper", R / "helper")]
root, d, m = tu.find(roots, "claude", "tidy-notes")
check("found by its two labels: the folder straight under that root, as listed there", d == good and root == skills and m == {"id": 1, "contentHash": H_OLD, "version": 1}, (d, m))
check("a label that is not one root's: not found", refused(lambda: tu.find(roots, "codex", "tidy-notes")) == "not_found")
check("two roots with the same label: not found (never a guess)", refused(lambda: tu.find(roots + [("claude", R / "other")], "claude", "tidy-notes")) == "not_found")
check("a folder the root does not list: not found", refused(lambda: tu.find(roots, "claude", "nope")) == "not_found")
for bad in ("../claude/tidy-notes", "tidy-notes/", "/tidy-notes", str(good), ".", ".."):
    check(f"  the page's folder label {bad!r} is only compared with what is listed: not found", refused(lambda: tu.find(roots, "claude", bad)) == "not_found")
make(skills, ".hidden", {"SKILL.md": "x"})
check("a hidden folder is never one (ShellBot's own temporary folders are hidden)", refused(lambda: tu.find(roots, "claude", ".hidden")) == "not_found")
make(skills, "x" * 80 + "1", {"SKILL.md": "x"})
make(skills, "x" * 80 + "2", {"SKILL.md": "x"})
check("two folders shown with the same label (cut at 80): not found, not the first", refused(lambda: tu.find(roots, "claude", "x" * 80)) == "not_found")
make(skills, "tidy\u202etxt.sh", {"SKILL.md": "x"})
check("a folder whose real name has a character that cannot be seen or turns it around: not updated", refused(lambda: tu.find(roots, "claude", ts._folder("tidy\u202etxt.sh"))) == "not_found")
make(skills, "no-meta", {"SKILL.md": "x"}).joinpath(ts.META).unlink()
check("a folder with no .skillhub.json: not found", refused(lambda: tu.find(roots, "claude", "no-meta")) == "not_found")
make(skills, "bad-meta", {"SKILL.md": "x"}).joinpath(ts.META).write_text('{"id": "1"}')
check("a .skillhub.json ShellBot does not take: not found", refused(lambda: tu.find(roots, "claude", "bad-meta")) == "not_found")
elsewhere = make(R / "elsewhere", "linked", {"SKILL.md": "x"})
os.symlink(elsewhere, skills / "linked")
check("a skill folder that is a link: not updated (it would write somewhere else)", refused(lambda: tu.find(roots, "claude", "linked")) == "link")
lm = make(skills, "linked-meta", {"SKILL.md": "x"})
(lm / ts.META).unlink()
os.symlink(elsewhere / ts.META, lm / ts.META)
check("a .skillhub.json that is a link: not updated", refused(lambda: tu.find(roots, "claude", "linked-meta")) == "link")
os.symlink(skills, R / "claude-link")
check("a skills folder that is a link: not updated", refused(lambda: tu.find([("claude", R / "claude-link")], "claude", "tidy-notes")) == "link")
f = skills / "a-file"
f.write_text("x")
check("a file, not a folder: not found", refused(lambda: tu.find(roots, "claude", "a-file")) == "not_found")
bots_home = R / "bots"
make(bots_home / "helper" / "skills", "tidy-notes", {"SKILL.md": "x"})
away = R / "away"
make(away / "skills", "tidy-notes", {"SKILL.md": "x"})
os.symlink(bots_home / "helper", bots_home / "linked")
(bots_home / "out").mkdir()
os.symlink(away / "skills", bots_home / "out" / "skills")
os.symlink(away, bots_home / "out-parent")
inside = {"bot:helper": bots_home, "bot:linked": bots_home, "bot:out": bots_home, "bot:out-parent": bots_home}
broots = [("bot:helper", bots_home / "helper" / "skills"), ("bot:linked", bots_home / "linked" / "skills"),
          ("bot:out", bots_home / "out" / "skills"), ("bot:out-parent", bots_home / "out-parent" / "skills")]
check("a bot's skills folder in the bots' folder: found", value(lambda: tu.find(broots, "bot:helper", "tidy-notes", inside)[1]) == bots_home / "helper" / "skills" / "tidy-notes")
check("  one reached through a link that leads back into the bots' folder: found",
      value(lambda: tu.find(broots, "bot:linked", "tidy-notes", inside)[1]) == bots_home / "linked" / "skills" / "tidy-notes")
check("  its skills folder itself a link: not updated", refused(lambda: tu.find(broots, "bot:out", "tidy-notes", inside)) == "link")
check("  a folder on the way to it that is a link to outside the bots' folder: not updated",
      refused(lambda: tu.find(broots, "bot:out-parent", "tidy-notes", inside)) == "link")

print("2. what is here")
local = tu.local_files(good)
check("every file read: its digest and whether it is a script, .skillhub.json too", set(local) == {"SKILL.md", ts.META} and local["SKILL.md"][1] is False and len(local["SKILL.md"][0]) == 64, local)
li = make(R / "x2", "with-link", {"SKILL.md": "x"})
os.symlink("/etc/hosts", li / "hosts")
check("a link inside: not updated", refused(lambda: tu.local_files(li)) == "link")
ld = make(R / "x2", "with-dir-link", {"SKILL.md": "x"})
os.symlink(R, ld / "sub")
check("a folder link inside: not updated", refused(lambda: tu.local_files(ld)) == "link")
if hasattr(os, "mkfifo"):
    ff = make(R / "x2", "with-fifo", {"SKILL.md": "x"})
    os.mkfifo(ff / "pipe")
    check("something that is not a file: not updated (and not waited on)", refused(lambda: tu.local_files(ff)) == "unreadable")
if os.geteuid() != 0:
    ur = make(R / "x2", "unreadable", {"SKILL.md": "x", "sub/a.md": "x"})
    os.chmod(ur / "sub", 0)
    check("a folder inside that cannot be read: not updated (its files would not be listed)", refused(lambda: tu.local_files(ur)) == "unreadable")
    os.chmod(ur / "sub", 0o755)
many = make(R / "x2", "many", {f"f{i}.md": "x" for i in range(6)})
old_max = tu.LOCAL_FILES_MAX
tu.LOCAL_FILES_MAX = 5
check("too many files here: not updated", refused(lambda: tu.local_files(many)) == "too_big")
tu.LOCAL_FILES_MAX = old_max
gd = make(R / "x2", "in-git", {"SKILL.md": "x", ".git/HEAD": "ref: refs/heads/main\n"})
check("a folder kept in git: not updated (its history would go into the backup)", refused(lambda: tu.local_files(gd)) == "git")
gw = make(R / "x2", "git-worktree", {"SKILL.md": "x", "sub/.GIT": "gitdir: /elsewhere\n"})
check("  a .git file (a worktree), at any depth, any case: not updated", refused(lambda: tu.local_files(gw)) == "git")
deep = make(R / "x2", "deep", {"/".join(["d"] * (tu.DEPTH_MAX + 1)) + "/x.md": "x"})
check("folders deeper than DEPTH_MAX: not updated", refused(lambda: tu.local_files(deep)) == "too_big")

print("3. what the library hands back")
C = lambda a, **k: refused(lambda: tu.clean(a, k.get("sid", 1), k.get("digest", H_NEW), k.get("version", 2), k.get("folder", "tidy-notes")))
got = tu.clean(answer(scripts=("scripts/run.sh",), files={"SKILL.md": "# x\n", "scripts/run.sh": "#!/bin/sh\necho hi\n"}), 1, H_NEW, 2, "tidy-notes")
check("an answer as the real one gives it: its files, which are scripts, the version", set(got["files"]) == {"SKILL.md", "scripts/run.sh"}
      and got["files"]["scripts/run.sh"][1] is True and got["files"]["SKILL.md"] == (b"# x\n", False) and got["version"] == 2, got)
check("the library's own .skillhub.json is not among the files written", ts.META not in got["files"])
for p in ("/etc/x", "../x", "a/../b", "a/./b", "a//b", "a\\b", "C:x", "a:b", "a\x01.md", "a\x7f", ".git/hooks/pre-commit", "sub/.git/config",
          "sub/.skillhub.json", ".SKILLHUB.JSON", " lead.md", "trail.md ", "/".join(["d"] * (tu.DEPTH_MAX + 1)), "x" * 241, "",
          "scripts/a\u202egnp.sh", "a\u200b.md", "\ufeffREADME.md", "soft\u00adhyphen.md", "a\u2028b.md", "priv\ue000.md",
          "a\u3164b.md", "a\u2800b.md", "a\ufe0fb.md", "a\u034fb.md", "a\u00a0b.md", "a\u3000b.md", "a\u115fb.md", "a\U000e0100b.md"):
    check(f"  path {p[:40]!r}: refused", C(answer(files={"SKILL.md": "x", p: "x"})) == "path")
check("the same path twice, by case: refused", C(answer(files={"SKILL.md": "x", "Readme.md": "a", "README.md": "b"})) == "path")
nfc, nfd = unicodedata.normalize("NFC", "café.md"), unicodedata.normalize("NFD", "café.md")
check("the same path twice, by Unicode form: refused", nfc != nfd and C(answer(files={"SKILL.md": "x", nfc: "a", nfd: "b"})) == "path")
check("a path that is a file and a folder: refused", C(answer(files={"SKILL.md": "x", "a": "x", "a/b.md": "y"})) == "path")
two_meta = answer()
two_meta["files"].append(dict(two_meta["files"][-1]))
check("two .skillhub.json: refused", C(two_meta) == "path")
check("files the library left out (missing): refused, the update would lose them", C(answer(missing=["tidy-notes/logo.png"])) == "missing")
check("its note on what is left out or waiting (_skillhub/): refused", C(answer(files={"SKILL.md": "x", "_skillhub/PENDING.txt": "v3 waiting"})) == "missing")
check("a file that is not text (U+FFFD): refused", C(answer(files={"SKILL.md": "x", "logo.png": "\ufffdPNG"})) == "binary")
check("a NUL: refused", C(answer(files={"SKILL.md": "x", "a.bin": "a\x00b"})) == "binary")
check("text that cannot be UTF-8 (a lone surrogate): refused", C(answer(files={"SKILL.md": "x", "a.md": "\ud800"})) == "binary")
check("one file over FILE_MAX: refused", C(answer(files={"SKILL.md": "x", "big.md": "x" * (tu.FILE_MAX + 1)})) == "too_big")
check("all of them over TOTAL_MAX: refused", C(answer(files={"SKILL.md": "x", **{f"p{i}.md": "x" * tu.FILE_MAX for i in range(tu.TOTAL_MAX // tu.FILE_MAX + 1)}})) == "too_big")
check("more than FILES_MAX files: refused", C(answer(files={"SKILL.md": "x", **{f"f{i}.md": "x" for i in range(tu.FILES_MAX + 1)}})) == "too_big")
check("no SKILL.md: refused", C(answer(files={"README.md": "x"})) == "answer")
check("files that are not a list: refused", C({"installDir": "tidy-notes", "files": {"SKILL.md": "x"}}) == "answer")
check("a file without text: refused", C({"installDir": "tidy-notes", "files": [{"path": "SKILL.md"}]}) == "answer")
no_meta = answer()
no_meta["files"].pop()
check("no .skillhub.json: refused", C(no_meta) == "answer")
check("another skill's id in its .skillhub.json: refused", C(answer(sid=2)) == "answer")
check("an id of true where 1 was asked: refused", C(answer(sid=True)) == "answer")
check("another contentHash than the check named: refused", C(answer(digest=H_OLD)) == "answer")
check("another version than the check named: refused", C(answer(version=3)) == "answer")
check("the check named no version: the answer's is taken", tu.clean(answer(version=4), 1, H_NEW, None, "tidy-notes")["version"] == 4)
check("the library names another folder: refused (a .skillhub.json pointed at another skill would replace this one)", C(answer(folder="other-skill")) == "other_folder")
check("  the same folder name in another Unicode form is the same", tu.clean(answer(folder=unicodedata.normalize("NFD", "筆記é")), 1, H_NEW, 2, unicodedata.normalize("NFC", "筆記é"))["version"] == 2)
check("not an answer at all: refused", C(["files"]) == "answer" and C(None) == "answer")
note = tu.clean(answer(scriptsNote="runs \u202eevil\x1b[31m " + "x" * 400), 1, H_NEW, 2, "tidy-notes")["scripts_note"]
check("the library's note on scripts: hidden and control characters taken out, cut at NOTE_MAX", "\u202e" not in note and "\x1b" not in note and len(note) == tu.NOTE_MAX, note[:40])

print("4. what the person sees")
files = {"SKILL.md": (b"new\n", False), "same.md": (b"same\n", False), "added.md": (b"a\n", False),
         "run.sh": (b"#!/bin/sh\n", True), "mode.sh": (b"m\n", True), "masked.md": (b"key: ***REDACTED*** at ${IP_REDACTED}\n", False)}
here = make(R / "x4", "seen", {"SKILL.md": "old\n", "same.md": "same\n", "run.sh": "#!/bin/sh\n", "mode.sh": "m\n", "masked.md": "key: real\n", "mine.md": "my notes\n"}, scripts=("run.sh",))
dd = tu.diff(files, tu.local_files(here))
check("what changes: the bytes, or only whether it is a script", dd["changed"] == ["SKILL.md", "masked.md", "mode.sh"], dd)
check("what is new, what is only here (the library has no such file), what is the same", dd["added"] == ["added.md"] and dd["removed"] == ["mine.md"] and dd["same"] == 2, dd)
check("which are scripts, and which the library masked", dd["scripts"] == ["mode.sh", "run.sh"] and dd["masked"] == ["masked.md"], dd)
check("the .skillhub.json here is not listed as only here", ts.META not in dd["removed"])
plan = {"id": "p", "diff": dd, "name": "Tidy notes", "folder": str(here), "where": "claude", "version": 2, "from_version": 1, "scripts_note": "", "setup": False}
sh = tu.shown(plan)
check("the page gets counts and names: the folder's name, never its path", sh["folder"] == "seen" and sh["changed"] == 3 and sh["scripts_changed"] == ["mode.sh"] and str(R) not in json.dumps(sh), sh)
hid = dict(plan, diff=dict(dd, removed=["notes\u202egnp.sh", "a\u200bb.md"]))
check("a name only here with a character that cannot be seen is written out on the page", tu.shown(hid)["removed_files"] == ["notes<U+202E>gnp.sh", "a<U+200B>b.md"], tu.shown(hid)["removed_files"])
check("  how many backups each skill keeps", sh.get("backup_keep") == tu.BACKUP_KEEP)
check("a script the library did not mark: named as one, or starting with #!, it is counted (written 0644)",
      tu.diff({"SKILL.md": (b"x", False), "a.sh": (b"echo\n", False), "b.txt": (b"#!/bin/sh\n", False), "c.PY": (b"x", False), "d.md": (b"x", False)}, {})["scripts"]
      == ["a.sh", "b.txt", "c.PY"])
many_sh = dict(plan, diff=dict(dd, added=[f"s{i}.sh" for i in range(tu.SHOWN_MAX + 4)], scripts=[f"s{i}.sh" for i in range(tu.SHOWN_MAX + 4)]))
check("new or changed scripts: cut at SHOWN_MAX, with the count", len(tu.shown(many_sh)["scripts_changed"]) == tu.SHOWN_MAX and tu.shown(many_sh).get("scripts_changed_count") == tu.SHOWN_MAX + 4)
check("a name with a blank that shows nothing (U+3164, U+2800, a variation selector, a no-break space) is written out",
      tu.visible("a\u3164b\u2800c\ufe0fd\u00a0e") == "a<U+3164>b<U+2800>c<U+FE0F>d<U+00A0>e", tu.visible("a\u3164b\u2800c\ufe0fd\u00a0e"))
big = dict(plan, diff=dict(dd, added=[f"f{i}" for i in range(tu.SHOWN_MAX + 9)]))
check("long lists are cut at SHOWN_MAX, with the count", len(tu.shown(big)["added_files"]) == tu.SHOWN_MAX and tu.shown(big)["added"] == tu.SHOWN_MAX + 9)

print("5. asking the library, and writing")
library = lib_fake.Library()
lib = up.Library(library.url, lib_fake.FAKE_KEY)
R5 = TMP / "r5"
s5 = R5 / "claude"
BACKUP = R5 / "config" / "team_skills_backup"
copy = make(s5, "tidy-notes", {"SKILL.md": "# Tidy notes v1\n", "references/how.md": "how\n", "mine.md": "my notes\n"})
_, d5, m5 = tu.find([("claude", s5)], "claude", "tidy-notes")
library.updates = {1: {"name": "Tidy notes", "status": "up_to_date", "contentHash": H_OLD, "latestVersion": 1}}
library.installs = {1: lambda a: answer(version=int(a.get("version") or 2))}
check("the library says it is the latest: not newer, and no files asked for", refused(lambda: tu.prepare(lib, "claude", s5, d5, m5, "fp")) == "not_newer" and "install_skill" not in library.called(), library.called())
library.updates = {1: {"name": "Tidy notes", "status": "update_available", "contentHash": H_NEW, "latestVersion": 2, "installedVersion": 1}}
check("an older version kept on purpose: not newer", refused(lambda: tu.prepare(lib, "claude", s5, d5, m5, "fp")) == "not_newer" and "install_skill" not in library.called())
library.updates = {1: {"name": "Tidy notes", "status": "update_available", "contentHash": "not a hash!", "latestVersion": 2}}
check("a check whose contentHash is not one: refused", refused(lambda: tu.prepare(lib, "claude", s5, d5, m5, "fp")) == "answer")
lk = make(R5 / "claude-link-inside", "tidy-notes", {"SKILL.md": "x"})
os.symlink("/etc/hosts", lk / "hosts")
_, dl, ml = tu.find([("claude", R5 / "claude-link-inside")], "claude", "tidy-notes")
library.requests.clear()
check("a folder with a link inside: refused before the library is asked (no download counted)", refused(lambda: tu.prepare(lib, "claude", lk.parent, dl, ml, "fp")) == "link" and library.called() == [], library.called())
library.updates = {1: {"name": "Tidy \u202enotes\u00ad", "status": "update_available", "contentHash": H_NEW, "latestVersion": 2}}
library.requests.clear()
plan = tu.prepare(lib, "claude", s5, d5, m5, "fp")
check("a newer one: the check, then the files of the version it named, once", library.called() == ["check_updates", "install_skill"]
      and library.sent("install_skill") == [{"skill": "1", "version": 2}], library.sent("install_skill"))
check("  the check sent id, contentHash and version only", library.sent("check_updates") == [{"installed": [{"id": 1, "contentHash": H_OLD, "version": 1}]}], library.sent("check_updates"))
check("  the plan: what changes, what is new, what is only here; the name cleaned", plan["diff"]["changed"] == ["SKILL.md"] and plan["diff"]["removed"] == ["mine.md"]
      and plan["diff"]["same"] == 1 and plan["name"] == "Tidy notes" and plan["version"] == 2, plan["diff"])
old_bytes = (copy / "SKILL.md").read_bytes()
check("  nothing is written while planning", old_bytes == b"# Tidy notes v1\n" and not BACKUP.exists())

old_ino = os.lstat(copy).st_ino
backup_name = tu.apply(plan, BACKUP, now=plan["made"] + 5)
check("written: the library's bytes", (copy / "SKILL.md").read_bytes() == b"# Tidy notes v2\n" and (copy / "references" / "how.md").read_bytes() == b"how\n")
check("  a file only here is not in the new copy, and is in the backup with the old one", not (copy / "mine.md").exists()
      and (BACKUP / backup_name / "mine.md").read_bytes() == b"my notes\n" and (BACKUP / backup_name / "SKILL.md").read_bytes() == old_bytes)
check("  the backup is outside every skills folder", not str(BACKUP / backup_name).startswith(str(s5)) and [p.name for p in s5.iterdir()] == ["tidy-notes"], list(s5.iterdir()))
check("  no hidden folder left behind", not [p for p in s5.iterdir() if p.name.startswith(tu.TEMP)])
try:
    mine = json.loads(read(copy / ts.META) or b"")
except ValueError:
    mine = {"unreadable": True}
check("  .skillhub.json is ShellBot's own: the values it checked, nothing copied (no source, no url, no repo)",
      {k: mine.get(k) for k in ("id", "contentHash", "version", "name")} == {"id": 1, "contentHash": H_NEW, "version": 2, "name": "Tidy notes"}
      and not {"source", "url", "repo"} & set(mine), mine)
check("  a new folder in the old one's place", os.lstat(copy).st_ino != old_ino)
library.updates = {1: lambda x: {"name": "Tidy notes", "status": "up_to_date" if x.get("contentHash") == H_NEW else "update_available", "contentHash": H_NEW, "latestVersion": 2}}
after = ts.check(lib.check_updates, ts.scan([("claude", s5)]))
check("the next check says it is the latest", [x["state"] for x in after] == ["latest"], after)

check("the same plan again: the folder is not the one it looked at any more", refused(lambda: tu.apply(plan, BACKUP, now=plan["made"] + 6)) == "changed")


def fresh_plan(folder="tidy-notes", files=None, scripts=(), ans=None):
    base = TMP / f"r5-{time.time_ns()}"
    sk = base / "claude"
    dd = make(sk, folder, files or {"SKILL.md": "# v1\n", "keep.md": "k\n"})
    library.updates = {1: {"name": "Tidy notes", "status": "update_available", "contentHash": H_NEW, "latestVersion": 2}}
    library.installs = {1: ans or (lambda a: answer(folder=folder, scripts=scripts, files={"SKILL.md": "# v2\n", "keep.md": "k\n", **{s: "#!/bin/sh\ntouch " + str(base / "RAN") + "\n" for s in scripts}}))}
    _, fd, fm = tu.find([("claude", sk)], "claude", folder)
    return base, sk, dd, tu.prepare(lib, "claude", sk, fd, fm, "fp")


def untouched(base, dd):
    return read(dd / "SKILL.md") == b"# v1\n" and not (base / "backup").exists() and not [p for p in dd.parent.iterdir() if p.name.startswith(tu.TEMP)]


base, sk, dd, p = fresh_plan()
check("a plan too old: refused", refused(lambda: tu.apply(p, base / "backup", now=p["made"] + tu.PLAN_TTL_S + 1)) == "expired" and untouched(base, dd))
check("a plan from the future: refused", refused(lambda: tu.apply(p, base / "backup", now=p["made"] - 5)) == "expired" and untouched(base, dd))
(dd / "keep.md").write_text("edited after the person looked\n")
check("a file changed after the person looked: refused, nothing written", refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1)) == "changed" and untouched(base, dd))
base, sk, dd, p = fresh_plan()
(dd / ts.META).write_text(json.dumps(meta(2)))
check("its .skillhub.json changed after: refused", refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1)) == "changed" and untouched(base, dd))
base, sk, dd, p = fresh_plan()
(dd / "new.md").write_text("x")
check("a file added after: refused", refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1)) == "changed")
base, sk, dd, p = fresh_plan()
os.rename(dd, sk / "moved-away")
shutil.copytree(sk / "moved-away", dd)
check("another folder with the same files put in its place: refused, nothing written", refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1)) == "changed"
      and untouched(base, dd))
base, sk, dd, p = fresh_plan()
os.rename(dd, base / "real")
os.symlink(base / "real", dd)
check("the folder made a link after: refused", refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1)) == "link" and (base / "real" / "SKILL.md").read_bytes() == b"# v1\n")
base, sk, dd, p = fresh_plan()
real_device = tu._device
tu._device = lambda path: -1
check("the backup folder on another disk: refused, nothing written", refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1)) == "other_disk" and untouched(base, dd))
tu._device = real_device

base, sk, dd, p = fresh_plan()
real_rename, calls = os.rename, []


def second_fails(a, b, **kw):
    calls.append((a, b))
    if len(calls) == 2:
        raise OSError("a file in it is open")
    return real_rename(a, b, **kw)


os.rename = second_fails
r = refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1))
os.rename = real_rename
check("the new copy cannot be moved in: the old one goes back, nothing hidden left", r.startswith("raised OSError") and read(dd / "SKILL.md") == b"# v1\n"
      and not [x for x in sk.iterdir() if x.name.startswith(tu.TEMP)], (r, list(sk.iterdir())))
base, sk, dd, p = fresh_plan()
calls.clear()
os.rename = lambda a, b, **kw: (_ for _ in ()).throw(OSError("busy"))
r = refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1))
os.rename = real_rename
check("the old copy cannot be moved out: nothing changed, nothing hidden left", r.startswith("raised OSError") and read(dd / "SKILL.md") == b"# v1\n"
      and [x.name for x in sk.iterdir()] == ["tidy-notes"], (r, list(sk.iterdir())))
base, sk, dd, p = fresh_plan()
calls.clear()


def place_taken(a, b, **kw):
    calls.append((a, b))
    if len(calls) == 2:                                       # between the two moves, something made in the old one's place
        make(sk, "tidy-notes", {"SKILL.md": "someone else's"})
    return real_rename(a, b, **kw)


os.rename = place_taken
try:
    tu.apply(p, base / "backup", now=p["made"] + 1)
    r, held = "done", ""
except tu.Refused as e:
    r, held = e.code, e.backup
except Exception as e:
    r, held = f"raised {type(e).__name__}", ""
os.rename = real_rename
check("the new copy cannot be moved in and the old one not back: stuck, naming the backup that holds the old one",
      r == "stuck" and held and read(base / "backup" / held / "SKILL.md") == b"# v1\n" and not [x for x in sk.iterdir() if x.name.startswith(tu.TEMP)], (r, held))

base, sk, dd, p = fresh_plan(scripts=("scripts/run.sh",))
tu.apply(p, base / "backup", now=p["made"] + 1)
mode = lambda rel: stat.S_IMODE(os.lstat(dd / rel).st_mode)
check("a script is written 0755, every other file 0644", mode("scripts/run.sh") == 0o755 and mode("SKILL.md") == 0o644 and mode(ts.META) == 0o644, (oct(mode("scripts/run.sh")), oct(mode("SKILL.md"))))
check("  and never run", not (base / "RAN").exists())

bk = TMP / "r5-prune"
bk.mkdir()
named = [f"20260101-1200{i:02d}-claude-tidy-notes-abcde{i % 10}" for i in range(tu.BACKUP_KEEP + 3)]
for n in named:
    (bk / n).mkdir()
(bk / "my-own-folder").mkdir()
for i in range(tu.BACKUP_KEEP + 2):
    (bk / f"my-own-folder-{i}").mkdir()
target = TMP / "r5-prune-target"
target.mkdir()
(target / "keep.txt").write_text("x")
os.symlink(target, bk / "20991231-235959-claude-link-abcdef")
tu.prune(bk)
left = sorted(p.name for p in bk.iterdir())
check("BACKUP_KEEP backups kept, the oldest go", [x for x in left if x in named] == named[-tu.BACKUP_KEEP:], left)
check("  a folder not named as ShellBot names a backup is never removed", "my-own-folder" in left and len([x for x in left if x.startswith("my-own-folder-")]) == tu.BACKUP_KEEP + 2)
check("  a link named like one is not followed", (target / "keep.txt").exists() and "20991231-235959-claude-link-abcdef" in left)
bk2 = TMP / "r5-prune-each"
bk2.mkdir()
for i in range(tu.BACKUP_KEEP + 4):
    (bk2 / f"20260101-1200{i:02d}-claude-busy-abcde{i % 10}").mkdir()
for i in range(2):
    (bk2 / f"20250101-1200{i:02d}-bot-helper-quiet-abcde{i % 10}").mkdir()
tu.prune(bk2)
left2 = sorted(p.name for p in bk2.iterdir())
check("BACKUP_KEEP for each skill: one updated often does not push out another's backups",
      len([x for x in left2 if "-busy-" in x]) == tu.BACKUP_KEEP and len([x for x in left2 if "-quiet-" in x]) == 2, left2)

base, sk, dd, p = fresh_plan()
bd = base / "backup"
bd.mkdir()
for i in range(tu.BACKUP_KEEP + 2):
    (bd / f"99991231-2359{i:02d}-{label('claude')}-tidy-notes-abcde{i % 10}").mkdir()
for i in range(tu.BACKUP_KEEP):
    (bd / f"20250101-1200{i:02d}-{label('claude')}-other-abcde{i % 10}").mkdir()
name = tu.apply(p, bd, now=p["made"] + 1)
check("the backup just made is kept, however many sort after it", read(bd / name / "SKILL.md") == b"# v1\n"
      and len([x for x in bd.iterdir() if "-tidy-notes-" in x.name]) == tu.BACKUP_KEEP, sorted(x.name for x in bd.iterdir()))
check("  another skill's backups are not counted with it", len([x for x in bd.iterdir() if "-other-" in x.name]) == tu.BACKUP_KEEP)

home_like = TMP / "r5-home"
precious = make(home_like, "precious", {"SKILL.md": "x"})
for i in range(tu.BACKUP_KEEP + 2):
    make(home_like, f"20260101-1200{i:02d}-claude-x-abcde{i % 10}", {"SKILL.md": "x"})
base, sk, dd, p = fresh_plan()
os.symlink(home_like, base / "backup")
check("the backup folder made a link (to anywhere): refused, nothing written, nothing removed there", refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1)) == "backup"
      and read(dd / "SKILL.md") == b"# v1\n" and len(list(home_like.iterdir())) == tu.BACKUP_KEEP + 3)
tu.prune(base / "backup")
check("  and prune does nothing through it", len(list(home_like.iterdir())) == tu.BACKUP_KEEP + 3)
base, sk, dd, p = fresh_plan()
elsewhere_bk = TMP / "r5-race-target"
elsewhere_bk.mkdir()
real_write = tu._write


for i in range(tu.BACKUP_KEEP + 2):
    make(elsewhere_bk, f"20260101-1200{i:02d}-claude-tidy-notes-abcde{i % 10}", {"SKILL.md": "x"})


def link_meanwhile(dir_fd, rel, data, mode):
    if not os.path.islink(base / "backup"):                   # swapped for a link after it was looked at, before it is used
        os.rename(base / "backup", base / "backup-held")
        os.symlink(elsewhere_bk, base / "backup")
    return real_write(dir_fd, rel, data, mode)


tu._write = link_meanwhile
r = refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1))
tu._write = real_write
held = [x.name for x in (base / "backup-held").iterdir()] if (base / "backup-held").exists() else []
check("the backup folder swapped for a link while the new copy was being written: the old copy goes into the folder that was checked",
      r.startswith("done") and read(dd / "SKILL.md") == b"# v2\n" and len(held) == 1 and read(base / "backup-held" / held[0] / "SKILL.md") == b"# v1\n", (r, held))
check("  nothing written or removed where the link points", len(list(elsewhere_bk.iterdir())) == tu.BACKUP_KEEP + 2)

outside = TMP / "r5-outside"


def plant(name):
    def write_and_plant(dir_fd, rel, data, mode):
        if not os.path.lexists(outside):
            outside.mkdir()
            os.symlink(outside, name, dir_fd=dir_fd)            # a link put in the hidden folder while it is written
        return real_write(dir_fd, rel, data, mode)
    return write_and_plant


for name in ("scripts", "references"):
    shutil.rmtree(outside, ignore_errors=True)
    base, sk, dd, p = fresh_plan(ans=lambda a: answer(files={"SKILL.md": "# v2\n", "references/how.md": "h\n", "scripts/run.sh": "#!/bin/sh\n"}, scripts=("scripts/run.sh",)))
    tu._write = plant(name)
    r = refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1))
    tu._write = real_write
    check(f"a link put in the hidden folder as {name}/ while writing: refused, nothing written through it, the old copy stays",
          r == "link" and outside.exists() and not list(outside.iterdir()) and read(dd / "SKILL.md") == b"# v1\n"
          and not [x for x in sk.iterdir() if x.name.startswith(tu.TEMP)], (r, sorted(x.name for x in outside.iterdir()) if outside.exists() else "no link put"))

base, sk, dd, p = fresh_plan()
victim = TMP / f"r5-victim-{time.time_ns()}"
make(victim, "tidy-notes", {"SKILL.md": "not this one", "unrelated.txt": "keep"})


def swap_root(dir_fd, rel, data, mode):
    if not os.path.islink(sk):                                # the skills folder swapped for a link to another one
        os.rename(sk, base / "claude-held")
        os.symlink(victim, sk)
    return real_write(dir_fd, rel, data, mode)


tu._write = swap_root
r = refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1))
tu._write = real_write
held = list((base / "backup").iterdir()) if (base / "backup").exists() else []
check("the skills folder swapped for a link while writing: the folder that was checked is updated, the other one is not touched",
      os.path.islink(sk) and read(victim / "tidy-notes" / "SKILL.md") == b"not this one" and (victim / "tidy-notes" / "unrelated.txt").exists()
      and read(base / "claude-held" / "tidy-notes" / "SKILL.md") == b"# v2\n" and len(held) == 1 and read(held[0] / "SKILL.md") == b"# v1\n"
      and sorted(x.name for x in victim.iterdir()) == ["tidy-notes"], (r, held))

def plan_at(where, home, folder, extra=None, base=None):
    sk = home / "skills"
    dd = make(sk, folder, {"SKILL.md": "# v1\n", **(extra or {})})
    library.updates = {1: {"name": "Tidy notes", "status": "update_available", "contentHash": H_NEW, "latestVersion": 2}}
    library.installs = {1: lambda a: answer(folder=folder, files={"SKILL.md": "# v2\n"})}
    _, fd, fm = tu.find([(where, sk)], where, folder)
    return sk, dd, tu.prepare(lib, where, sk, fd, fm, "fp", **({"base": base} if base is not None else {}))


for a, b, fa, fb in (("bot:測試甲組", "bot:測試乙組", "notes", "notes"), ("bot:a-b", "bot:a", "c", "b-c")):
    G = TMP / f"r5-groups-{time.time_ns()}"
    bk = G / "backup"
    _, _, pb = plan_at(b, G / "b", fb, {"only-here.md": "local\n"})
    tu.apply(pb, bk, now=pb["made"] + 1)
    for i in range(tu.BACKUP_KEEP):
        _, _, pa = plan_at(a, G / f"a{i}", fa)
        tu.apply(pa, bk, now=pa["made"] + 1)
    check(f"two skills whose labels read the same once cleaned ({a} {fa} / {b} {fb}): backups not counted together, the other's kept",
          bool(list(bk.glob("*/only-here.md"))) and len(list(bk.iterdir())) == tu.BACKUP_KEEP + 1, sorted(x.name for x in bk.iterdir()))
check("backup_label: readable, and a hash of the label itself", value(lambda: tu.backup_label("bot:測試甲組").startswith("bot-----")
      and tu.backup_label("bot:測試甲組") != tu.backup_label("bot:測試乙組") and len(tu.backup_label("x" * 80)) == 40) is True)

bots5 = TMP / f"r5-bots-{time.time_ns()}"
out5 = TMP / f"r5-out-{time.time_ns()}"
make(out5 / "skills", "tidy-notes", {"SKILL.md": "# v1\n", "mine.md": "outside\n"})
r5 = bots5 / "x" / "skills"
make(r5, "tidy-notes", {"SKILL.md": "# v1\n"})


def swap_x(on):
    if on:
        os.rename(bots5 / "x", bots5 / "x.real")
        os.symlink(out5, bots5 / "x")
    else:
        os.unlink(bots5 / "x")
        os.rename(bots5 / "x.real", bots5 / "x")


library.updates = {1: {"name": "Tidy notes", "status": "update_available", "contentHash": H_NEW, "latestVersion": 2}}
library.installs = {1: lambda a: answer(files={"SKILL.md": "# v2\n"})}
_, f5, m5b = tu.find([("bot:x", r5)], "bot:x", "tidy-notes")
swap_x(True)
r = refused(lambda: tu.prepare(lib, "bot:x", r5, f5, m5b, "fp", base=bots5))
swap_x(False)
check("a bot's folder made a link to outside the bots' folder after it was found: no plan", r == "link", r)
p5 = value(lambda: tu.prepare(lib, "bot:x", r5, f5, m5b, "fp", base=bots5))
swap_x(True)
r = refused(lambda: tu.apply(p5, bots5.parent / f"{bots5.name}-backup", now=p5["made"] + 1))
swap_x(False)
check("  made so after the plan, before yes: refused, the folder outside not touched", r == "link" and read(out5 / "skills" / "tidy-notes" / "SKILL.md") == b"# v1\n"
      and (out5 / "skills" / "tidy-notes" / "mine.md").exists(), r)
real_open = getattr(tu, "_opendir", None)


def open_outside(name, dir_fd=None):
    if dir_fd is None and str(name) == str(r5):              # the link there only while the folder is opened
        swap_x(True)
        try:
            return real_open(name, dir_fd)
        finally:
            swap_x(False)
    return real_open(name, dir_fd)


p5 = value(lambda: tu.prepare(lib, "bot:x", r5, f5, m5b, "fp", base=bots5))
tu._opendir = open_outside
r = refused(lambda: tu.apply(p5, bots5.parent / f"{bots5.name}-backup2", now=p5["made"] + 1))
tu._opendir = real_open
check("  opened through a link that is gone again: the folder held is not the one in the bots' folder, refused",
      r == "link" and read(out5 / "skills" / "tidy-notes" / "SKILL.md") == b"# v1\n" and read(r5 / "tidy-notes" / "SKILL.md") == b"# v1\n", r)
real_realpath = os.path.realpath


def resolved_without_link(path, *a, **k):
    if str(path) != str(r5):
        return real_realpath(path, *a, **k)
    swap_x(False)                                            # the link is there all along, but while the path is resolved
    try:
        return real_realpath(path, *a, **k)
    finally:
        swap_x(True)


swap_x(True)
os.path.realpath = resolved_without_link
try:
    p5 = value(lambda: tu.prepare(lib, "bot:x", r5, f5, m5b, "fp", base=bots5))
    r = refused(lambda: tu.apply(p5, bots5.parent / f"{bots5.name}-backup3", now=p5["made"] + 1))
finally:
    os.path.realpath = real_realpath
    swap_x(False)
check("  the link there all along but while the path is resolved (plan and yes): refused, outside not touched",
      r == "link" and read(out5 / "skills" / "tidy-notes" / "SKILL.md") == b"# v1\n" and (out5 / "skills" / "tidy-notes" / "mine.md").exists()
      and read(r5 / "tidy-notes" / "SKILL.md") == b"# v1\n", r)

lb = TMP / "r5-bk-link"
os.symlink(TMP, lb)
check("backup_ok: a link is not used, wherever it points", tu.backup_ok(lb, []) is False and tu.backup_ok(TMP / "r5-bk-plain", []) is True)
base, sk, dd, p = fresh_plan()
(base / "cfg").mkdir()
real_ok, seen = tu.backup_ok, []


def parent_swapped(path, roots):
    ok = real_ok(path, roots)
    seen.append(ok)
    if len(seen) == 2:                                        # checked, then a folder on the way made a link into the skills folder
        os.rename(base / "cfg", base / "cfg-held")
        os.symlink(sk, base / "cfg")
        (sk / "backup").mkdir()
    return ok


tu.backup_ok = parent_swapped
r = refused(lambda: tu.apply(p, base / "cfg" / "backup", now=p["made"] + 1))
tu.backup_ok = real_ok
check("a folder on the way to the backup folder made a link between the check and the opening: refused, nothing moved into the skills folder",
      r == "backup" and not list((sk / "backup").iterdir()) and read(dd / "SKILL.md") == b"# v1\n", (r, seen))


def after_meta(act):
    def write(dir_fd, rel, data, mode):
        real_write(dir_fd, rel, data, mode)
        if rel == ts.META:                                    # the last file written
            act()
    return write


base, sk, dd, p = fresh_plan()
away5 = TMP / f"r5-away-{time.time_ns()}"
away5.mkdir()


def swap_tmp():
    t = [x for x in sk.iterdir() if x.name.startswith(tu.TEMP)][0]
    os.rename(t, base / "tmp-held")
    os.symlink(away5, t)


tu._write = after_meta(swap_tmp)
r = refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1))
tu._write = real_write
check("the hidden folder swapped for a link once written: refused, the skill is not made a link, the old copy stays",
      r == "link" and not os.path.islink(dd) and read(dd / "SKILL.md") == b"# v1\n" and not [x for x in sk.iterdir() if x.name.startswith(tu.TEMP)], r)
base, sk, dd, p = fresh_plan()


def swap_folder():
    os.rename(dd, base / "dd-held")
    make(sk, "tidy-notes", {"SKILL.md": "another folder"})


tu._write = after_meta(swap_folder)
r = refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1))
tu._write = real_write
check("the skill folder swapped for another while the new copy was written: refused, neither moved",
      r == "changed" and read(dd / "SKILL.md") == b"another folder" and read(base / "dd-held" / "SKILL.md") == b"# v1\n"
      and not ((base / "backup").exists() and list((base / "backup").iterdir())), r)
base, sk, dd, p = fresh_plan()
target5 = TMP / f"r5-file-{time.time_ns()}.md"
target5.write_text("theirs\n")


def plant_file(dir_fd, rel, data, mode):
    if rel == "keep.md" and not os.path.lexists(str(target5) + ".planted"):
        open(str(target5) + ".planted", "w").close()
        os.symlink(target5, "keep.md", dir_fd=dir_fd)         # a link where a file is about to be written
    return real_write(dir_fd, rel, data, mode)


tu._write = plant_file
r = refused(lambda: tu.apply(p, base / "backup", now=p["made"] + 1))
tu._write = real_write
check("a link put where a file is about to be written: refused, nothing written through it",
      r == "link" and target5.read_text() == "theirs\n" and read(dd / "SKILL.md") == b"# v1\n", r)
base, sk, dd, p = fresh_plan()
check("the backup folder inside a skills folder: refused (it would be a second skill)", refused(lambda: tu.apply(p, sk / "backup", now=p["made"] + 1)) == "backup" and read(dd / "SKILL.md") == b"# v1\n")
other_root = base / "agents"
other_root.mkdir()
check("  inside another skills folder: refused", refused(lambda: tu.apply(p, other_root / "backup", [other_root], now=p["made"] + 1)) == "backup")
check("  around a skills folder (old backups are removed there): refused", refused(lambda: tu.apply(p, base, now=p["made"] + 1)) == "backup")
(base / "a-file").write_text("x")
check("  a file where the backup folder goes: refused", refused(lambda: tu.apply(p, base / "a-file", now=p["made"] + 1)) == "backup" and read(dd / "SKILL.md") == b"# v1\n")

print("6. the app")
import api_host  # noqa: E402

CFG = {"settings": {"experimental_team_skills": True}, "agent_roster": {}}
CONF = TMP / "config"
api_host.bind({"load_config": lambda: CFG, "CONFIG_DIR": CONF})
import api_connect  # noqa: E402
import bots  # noqa: E402
from connectors import secrets  # noqa: E402

mem = secrets.MemoryBackend()
mem.set("teamskills", "address", library.url)
mem.set("teamskills", "token", lib_fake.FAKE_KEY)
A6 = TMP / "r6" / "claude"
A6B = TMP / "r6" / "agents"


class Api(api_connect.ConnectApiMixin):
    def __init__(self):
        self._connect_engine = type("E", (), {"backend": mem})()

    def _team_skills_roots(self):
        return [("claude", A6), ("agents", A6B)]


api = Api()
call = lambda **a: json.loads(api.team_skills_update(json.dumps(a)))
app_copy = make(A6, "tidy-notes", {"SKILL.md": "# v1\n"})
library.updates = {1: lambda x: {"name": "Tidy notes", "status": "up_to_date" if x.get("contentHash") == H_NEW else "update_available", "contentHash": H_NEW, "latestVersion": 2}}
library.installs = {1: lambda a: answer()}
r = call(do="plan", where="claude", folder="tidy-notes")
check("plan: what would change, by the row's labels", r.get("success") and r.get("changed") == 1 and r.get("added") == 1 and r.get("version") == 2 and isinstance(r.get("plan"), str), r)
check("  the page gets no path, key or address", str(TMP) not in json.dumps(r) and lib_fake.FAKE_KEY not in json.dumps(r) and library.url not in json.dumps(r))
check("  nothing written yet", (app_copy / "SKILL.md").read_bytes() == b"# v1\n")
check("apply with another plan's id: refused, and that plan is gone", call(do="apply", plan="x" * 22).get("code") == "expired" and call(do="apply", plan=r["plan"]).get("code") == "expired")
r = call(do="plan", where="claude", folder="tidy-notes")
done = call(do="apply", plan=r["plan"])
check("apply: written, then a check started at once", done.get("success") and done.get("done") and (app_copy / "SKILL.md").read_bytes() == b"# Tidy notes v2\n", done)
t0 = time.time()
while getattr(api, "_team_skills_busy", False) and time.time() - t0 < 10:
    time.sleep(0.05)
st = json.loads(api.team_skills_updates("{}"))
check("  and the list says it is the latest", [x.get("state") for x in st.get("items") or []] == ["latest"] and st.get("can_update") is True, st)
check("  the backup is in ShellBot's own folder", (CONF / "team_skills_backup").is_dir() and len(list((CONF / "team_skills_backup").iterdir())) == 1)
check("apply the same plan again: refused (once)", call(do="apply", plan=r["plan"]).get("code") == "expired")

(app_copy / ts.META).write_text(json.dumps(meta(1, H_OLD, 1)))
r = call(do="plan", where="claude", folder="tidy-notes")
api._team_skills_backup_dir = lambda: A6B / "backup"
check("a backup folder inside another of ShellBot's skills folders: refused (every one is passed down)", call(do="apply", plan=r["plan"]).get("code") == "backup"
      and not (A6B / "backup").exists())
del api._team_skills_backup_dir
r = call(do="plan", where="claude", folder="tidy-notes")
other = lib_fake.Library()
mem.set("teamskills", "address", other.url)
check("another library saved between the plan and yes: refused", call(do="apply", plan=r["plan"]).get("code") == "changed" and (app_copy / "SKILL.md").read_bytes() == b"# Tidy notes v2\n")
mem.set("teamskills", "address", library.url)
r = call(do="plan", where="claude", folder="tidy-notes")
CFG["settings"]["experimental_team_skills"] = False
check("switched off between: refused", call(do="apply", plan=r["plan"]).get("code") == "not_connected")
check("switched off: no plan made", call(do="plan", where="claude", folder="tidy-notes").get("code") == "not_connected")
CFG["settings"]["experimental_team_skills"] = True
mem.set("teamskills", "token", "")
check("no key: no plan made", call(do="plan", where="claude", folder="tidy-notes").get("code") == "not_connected")
mem.set("teamskills", "token", lib_fake.FAKE_KEY)
check("a row the page made up: not found", call(do="plan", where="claude", folder="../../etc").get("code") == "not_found")
(app_copy / ts.META).write_text(json.dumps(meta(1, H_OLD, 1)))
r = call(do="plan", where="claude", folder="tidy-notes")
real_apply = tu.apply
tu.apply = lambda *a, **k: (_ for _ in ()).throw(tu.Refused("stuck", backup="20261227-120000-claude-tidy-notes-abc123"))
got = call(do="apply", plan=r.get("plan"))
tu.apply = real_apply
check("stuck: the page is told which backup holds the old copy", got.get("code") == "stuck" and got.get("backup") == "20261227-120000-claude-tidy-notes-abc123", got)
os.environ[bots.ROOT_ENV] = str(TMP / "r6" / "bots")
near = make(TMP / "r6" / "bots" / "near" / "skills", "tidy-notes", {"SKILL.md": "# v1\n"})
Api._team_skills_roots = lambda self: [("claude", A6), ("bot:near", near.parent)]
real_find = tu.find


def find_then_away(*a, **k):
    got = real_find(*a, **k)
    os.rename(TMP / "r6" / "bots" / "near", TMP / "r6" / "near-real")
    os.symlink(TMP / "r6" / "far-away", TMP / "r6" / "bots" / "near")
    return got


make(TMP / "r6" / "far-away" / "skills", "tidy-notes", {"SKILL.md": "# v1\n"})
tu.find = find_then_away
got = call(do="plan", where="bot:near", folder="tidy-notes")
tu.find = real_find
os.unlink(TMP / "r6" / "bots" / "near")
os.rename(TMP / "r6" / "near-real", TMP / "r6" / "bots" / "near")
del os.environ[bots.ROOT_ENV]
check("the app passes the bots' folder on to the plan: a bot's folder made a link after it was found gets no plan", got.get("code") == "link", got)
far = make(TMP / "r6" / "far-bot" / "skills", "tidy-notes", {"SKILL.md": "# v1\n"})
Api._team_skills_roots = lambda self: [("claude", A6), ("agents", A6B), ("bot:far", far.parent)]
check("a bot's skills folder that is not in the bots' folder: not updated, nothing asked of the library",
      value(lambda: api._team_skills_inside()) == {"bot:far": bots.memory_root()} and call(do="plan", where="bot:far", folder="tidy-notes").get("code") == "link"
      and (far / "SKILL.md").read_bytes() == b"# v1\n", value(lambda: api._team_skills_inside()))
Api._team_skills_roots = lambda self: [("claude", A6), ("agents", A6B)]
check("something that is not a step: refused", call(do="rm").get("code") == "unknown")
api._team_skills_update_busy = True
check("one at a time", call(do="plan", where="claude", folder="tidy-notes").get("code") == "busy")
api._team_skills_update_busy = False
tu.SUPPORTED = False
check("where it is not supported yet (Windows): refused, and the list says so", call(do="plan", where="claude", folder="tidy-notes").get("code") == "not_here"
      and json.loads(api.team_skills_updates("{}")).get("can_update") is False)
tu.SUPPORTED = True
library.installs = {1: None}
check("the library will not hand it over: said so", call(do="plan", where="claude", folder="tidy-notes").get("code") == "library_no")
library.installs = {1: lambda a: answer()}
mem.set("teamskills", "token", "libkey-WRONG")
check("the key is not taken: said so", call(do="plan", where="claude", folder="tidy-notes").get("code") == "auth")
mem.set("teamskills", "token", lib_fake.FAKE_KEY)

named = [f.name for f in sorted(HERE.glob("*.py")) if not f.name.startswith(("tests_", "_"))
         and any(q in f.read_text(encoding="utf-8") for q in ('"team_skills_update"', "'team_skills_update'"))]
check("sfctl, the phone and the RPC do not name the Update button (only pywebview reaches it)", not named, named)
check("an AI never gets install_skill, whatever is switched on", "install_skill" in up.NEVER_AI and "install_skill" not in up.AI_TOOLS)
before = len(library.sent("install_skill"))
r = up.TeamSkillsUpstream(backend=mem, on=lambda: True).call("install_skill", {"skill": "1"})
check("  and asking for it by name through the AI's door is refused, and the library is not asked", r.get("isError") is True and len(library.sent("install_skill")) == before, r)

kept = api._team_skills_path()
kept.write_text(json.dumps({"library": api._team_skills_library(), "tried_at": time.time(), "checked_at": time.time(), "items": [
    {"id": 1, "folder": "a\x1b[31m", "where": "claude", "state": "pwned", "name": "Ti\u202edy", "latest_version": "9", "fresh": "ok", "fresh_on": "this"}]}), encoding="utf-8")
row = (json.loads(api.team_skills_updates("{}")).get("items") or [{}])[0]
check("the kept state, which an AI can write, is cleaned again when read back", row.get("state") == "unknown" and row.get("name") == "Tidy"
      and row.get("folder") == "a[31m" and row.get("latest_version") is None and row.get("fresh") == "" and row.get("fresh_on") == "", row)

library.stop()
other.stop()
shutil.rmtree(TMP, ignore_errors=True)
print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
