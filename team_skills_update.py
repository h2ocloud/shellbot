"""team_skills_update — the "Update" button on one row of the team skill library's list (docs/connectors.md,
"Team skill library"). It writes files, so each step says what decides it; nothing here runs what it writes.

  1. `find(roots, where, folder)` — which copy. The page sends only the row's two labels. ShellBot looks again, itself, in
     its own skills folders (`roots`, built in code): the copy is a folder straight under the one root with that label,
     picked from the listing by its label, never a path made from what the page, the kept state, the `.skillhub.json` or
     the library said. A skills folder, a skill folder or a `.skillhub.json` that is a link is not updated (it would write
     somewhere else), and neither is a folder with a link inside.
  2. `prepare(lib, …)` — what the library hands back, asked through ShellBot's own door (`Library.check_updates`, then
     `Library.install_files` for the version the check named). Used only when the check says there is a newer one
     (`team_skills.judge` → "update"), the answer's `.skillhub.json` has this id and the contentHash and version the check
     named, and the library's folder name for it is this folder's name.
  3. `clean(answer, …)` — the files: each path relative and plain (no `..`, `\\`, `:`, `.git`, no control or invisible
     character: a name that reads as another), not
     twice (case and Unicode form aside), not both a file and a folder; within FILES_MAX, FILE_MAX and TOTAL_MAX; text
     only (no U+FFFD, no NUL). Not when the library left files out (`missing`, `_skillhub/` notes: binary files it keeps
     no copy of, or a newer version waiting for approval): the update would lose them. The library's own
     `.skillhub.json` is not written; ShellBot writes its own from the values it checked (`meta_text`). That the id,
     contentHash and version match is the library agreeing with itself: it does not prove the bytes.
  4. `diff(files, local)` — what the person sees before anything is written: the files that are new, that change (bytes
     or whether it is a script), and that are only here (they go with the old copy into the backup), which are scripts
     (written 0755, never run), which the library masked. The library's contentHash covers more than the files it hands
     back, so it cannot be worked out here: ShellBot cannot tell a change made on this computer from one made in the
     library, and lists every file that will differ.
  5. `apply(plan, backup_dir)` — only that plan (no second download), once, and only while the folder is the one it
     looked at (same folder, same files, `.skillhub.json` included). The new copy is written beside it in a hidden
     folder, the old one is moved into `backup_dir` (outside every skills folder: one there would be a second skill),
     the new one is moved in; if that last move fails the old one goes back. BACKUP_KEEP backups are kept. The backup
     folder is in a folder an AI can write: it is not used when it is a link, not a folder, or in or around a skills
     folder, and only folders named as ShellBot names them are ever removed there.

Not on Windows yet (SUPPORTED): a folder with a file open in it cannot be moved there, and that has not been tried.
stdlib only; leaf module apart from team_skills.
"""

import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import time
import unicodedata
from pathlib import Path

import team_skills

SUPPORTED = os.name != "nt"
FILES_MAX = 200                      # files in one skill, as handed back
FILE_MAX = 512 * 1024                # the library keeps text files up to 256 KB
TOTAL_MAX = 6 * 1024 * 1024          # the answer itself is cut at 8 MB
DEPTH_MAX = 8
PATH_MAX = 240
LOCAL_FILES_MAX = 2000               # what is looked at in the folder here
LOCAL_MAX = 64 * 1024 * 1024
PLAN_TTL_S = 600.0
BACKUP_KEEP = 10
SHOWN_MAX = 60                       # file names listed per kind on the page
MASKS = ("***REDACTED***", "${IP_REDACTED}")        # what the library writes in place of a key or an inside address
NOTE_MAX = 300
TEMP = ".shellbot-update-"
_SEG = re.compile(r"^[^\x00-\x1f\x7f/\\:]{1,120}$")
_BACKUP = re.compile(r"^\d{8}-\d{6}-[A-Za-z0-9_.-]{1,40}-.{1,120}-[0-9a-f]{6}$")
_HIDDEN = ("Cc", "Cf", "Zl", "Zp", "Co", "Cs")       # control, format (zero-width, direction), separators, private, halves
_NOTE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")


class Refused(Exception):
    """Not done, and why (`code`, for the page): not_found, link, not_newer, answer, other_folder, missing, path, binary,
    too_big, changed, expired, other_disk, backup, unreadable."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- 1. which copy ------------------------------------------------------------------------------------------------------

def _hidden(text: str) -> bool:
    return any(unicodedata.category(ch) in _HIDDEN for ch in text)


def visible(text) -> str:
    """A name as the page shows it: a character that cannot be seen, or turns the text around, is written out."""
    return "".join(f"<U+{ord(ch):04X}>" if unicodedata.category(ch) in _HIDDEN else ch for ch in str(text))


def _plain(name: str) -> bool:
    return bool(_SEG.match(name)) and not name.startswith(".") and name.strip() == name and not _hidden(name)


def find(roots, where: str, folder: str):
    """(root, folder path, meta) for the copy the page named by its labels, or Refused."""
    hits = [Path(r) for label, r in roots if str(label) == str(where)]
    if len(hits) != 1:
        raise Refused("not_found")
    root = hits[0]
    if os.path.islink(root):
        raise Refused("link")
    try:
        found = [d for d in root.iterdir() if not d.name.startswith(".") and team_skills._folder(d.name) == folder]
    except OSError:
        raise Refused("not_found")
    if len(found) != 1 or not _plain(found[0].name):
        raise Refused("not_found")
    d = found[0]
    if os.path.islink(d) or os.path.islink(d / team_skills.META):
        raise Refused("link")
    if not d.is_dir():
        raise Refused("not_found")
    meta = team_skills.read_meta(d / team_skills.META)
    if not meta:
        raise Refused("not_found")
    return root, d, meta


def local_files(folder: Path) -> dict:
    """{relative path: (sha256, is a script)} of every file in the folder, `.skillhub.json` included; Refused when there
    is a link, something that is not a file or a folder, something that cannot be read, or too much."""
    out, total = {}, 0
    folder = Path(folder)

    def fail(_err):
        raise Refused("unreadable")
    for top, dirs, names in os.walk(folder, followlinks=False, onerror=fail):
        rel_top = os.path.relpath(top, folder)
        if rel_top != "." and rel_top.count(os.sep) + 1 > DEPTH_MAX:
            raise Refused("too_big")
        for n in dirs:
            if os.path.islink(os.path.join(top, n)):
                raise Refused("link")
        for n in names:
            p = os.path.join(top, n)
            try:
                st = os.lstat(p)
                if stat.S_ISLNK(st.st_mode):
                    raise Refused("link")
                if not stat.S_ISREG(st.st_mode):
                    raise Refused("unreadable")
                total += st.st_size
                if len(out) >= LOCAL_FILES_MAX or total > LOCAL_MAX:
                    raise Refused("too_big")
                with open(p, "rb") as f:
                    digest = hashlib.sha256(f.read()).hexdigest()
            except OSError:
                raise Refused("unreadable")
            rel = os.path.relpath(p, folder).replace(os.sep, "/")
            out[rel] = (digest, bool(st.st_mode & 0o111))
    return out


def fingerprint(local: dict) -> str:
    return hashlib.sha256(json.dumps(sorted(local.items()), ensure_ascii=False).encode("utf-8")).hexdigest()


# --- 2, 3. what the library hands back ------------------------------------------------------------------------------------

def safe_path(p) -> bool:
    if not isinstance(p, str) or not p or len(p) > PATH_MAX or p.startswith("/"):
        return False
    segs = p.split("/")
    if len(segs) > DEPTH_MAX:
        return False
    for s in segs:
        if s in (".", "..") or not _SEG.match(s) or s.strip() != s or _hidden(s):
            return False
        if s.casefold() in (".git", team_skills.META.casefold()):
            return False
    return True


def _nfc(s) -> str:
    return unicodedata.normalize("NFC", s) if isinstance(s, str) else ""


def clean(answer, sid: int, want_hash: str, want_version, folder_name: str) -> dict:
    """{"files": {path: (bytes, is a script)}, "version", "scripts_note", "setup"} from install_skill's answer, or Refused."""
    if not isinstance(answer, dict):
        raise Refused("answer")
    if answer.get("missing"):
        raise Refused("missing")
    raw = answer.get("files")
    if not isinstance(raw, list) or not raw:
        raise Refused("answer")
    if len(raw) > FILES_MAX + 1:
        raise Refused("too_big")
    files, keys, total, meta = {}, set(), 0, None
    for f in raw:
        if not isinstance(f, dict) or not isinstance(f.get("path"), str) or not isinstance(f.get("content"), str):
            raise Refused("answer")
        p, c = f["path"], f["content"]
        if p == team_skills.META:
            if meta is not None:
                raise Refused("path")
            meta = c
            continue
        if p.split("/")[0] == "_skillhub":
            raise Refused("missing")
        if not safe_path(p):
            raise Refused("path")
        key = _nfc(p).casefold()
        if key in keys:
            raise Refused("path")
        keys.add(key)
        if "\ufffd" in c or "\x00" in c:
            raise Refused("binary")
        try:
            data = c.encode("utf-8")
        except UnicodeEncodeError:
            raise Refused("binary")
        total += len(data)
        if len(data) > FILE_MAX or total > TOTAL_MAX:
            raise Refused("too_big")
        files[p] = (data, f.get("executable") is True)
    for k in keys:                                          # "a" and "a/b": one cannot be both a file and a folder
        parts = k.split("/")
        if any("/".join(parts[:i]) in keys for i in range(1, len(parts))):
            raise Refused("path")
    if "SKILL.md" not in files:
        raise Refused("answer")
    try:
        m = json.loads(meta or "")
    except ValueError:
        m = None
    if not isinstance(m, dict):
        raise Refused("answer")
    got_id, got_version = m.get("id"), team_skills._version(m.get("version"))
    if isinstance(got_id, bool) or got_id != sid or m.get("contentHash") != want_hash:
        raise Refused("answer")
    if want_version is not None and got_version != want_version:
        raise Refused("answer")
    if _nfc(answer.get("installDir")) != _nfc(folder_name):
        raise Refused("other_folder")
    note = answer.get("scriptsNote")
    return {"files": files, "version": got_version,
            "scripts_note": _NOTE.sub("", note)[:NOTE_MAX] if isinstance(note, str) else "",
            "setup": isinstance(answer.get("setup"), dict)}


def prepare(lib, where: str, root: Path, folder: Path, meta: dict, library: str, now: float = None) -> dict:
    """The plan for one copy: asks the library (check, then the files of the version it named), compares with the folder.
    `lib` is ShellBot's own `Library`; it raises when the library cannot be asked."""
    now = time.time() if now is None else now
    local = local_files(folder)                             # first: a folder that is not updated costs the library nothing
    st = os.lstat(folder)
    sent = team_skills._sent(meta)
    rows = lib.check_updates([sent])
    row = rows[0] if isinstance(rows, list) and rows else None
    judged = team_skills.judge(sent, row)
    if judged["state"] != "update":
        raise Refused("not_newer")
    want_hash, want_version = row.get("contentHash"), judged["latest_version"]
    if not isinstance(want_hash, str) or not team_skills.HASH_RE.match(want_hash):
        raise Refused("answer")
    got = clean(lib.install_files(meta["id"], want_version), meta["id"], want_hash, want_version, folder.name)
    return {"id": secrets.token_urlsafe(16), "made": now, "library": library, "where": str(where),
            "root": str(root), "folder": str(folder), "ident": [st.st_dev, st.st_ino], "local": fingerprint(local),
            "sid": meta["id"], "hash": want_hash, "version": got["version"],
            "name": "".join(c for c in judged["name"] if unicodedata.category(c) not in _HIDDEN),
            "from_version": judged["installed_version"], "files": got["files"], "scripts_note": got["scripts_note"],
            "setup": got["setup"], "diff": diff(got["files"], local)}


def diff(files: dict, local: dict) -> dict:
    local = {k: v for k, v in local.items() if k != team_skills.META}

    def differs(p):
        data, script = files[p]
        return local[p][0] != hashlib.sha256(data).hexdigest() or local[p][1] != script
    added = sorted(p for p in files if p not in local)
    changed = sorted(p for p in files if p in local and differs(p))
    return {"added": added, "changed": changed, "removed": sorted(p for p in local if p not in files),
            "same": len(files) - len(added) - len(changed),
            "scripts": sorted(p for p in files if files[p][1]),
            "masked": sorted(p for p in files if any(m.encode() in files[p][0] for m in MASKS))}


def shown(plan: dict) -> dict:
    """What the page gets of a plan: names and counts, never a path on this computer."""
    d = plan["diff"]
    out = {k: len(d[k]) for k in ("added", "changed", "removed", "scripts", "masked")}
    out.update({f"{k}_files": [visible(p) for p in d[k][:SHOWN_MAX]] for k in ("added", "changed", "removed", "scripts", "masked")})
    out["scripts_changed"] = [visible(p) for p in d["scripts"] if p in d["added"] or p in d["changed"]][:SHOWN_MAX]
    out.update(plan=plan["id"], same=d["same"], name=plan["name"], folder=visible(team_skills._folder(Path(plan["folder"]).name)),
               where=plan["where"], version=plan["version"], from_version=plan["from_version"],
               scripts_note=plan["scripts_note"], setup=plan["setup"])
    return out


# --- 5. writing ---------------------------------------------------------------------------------------------------------

def meta_text(plan: dict, now: float) -> bytes:
    """ShellBot's own `.skillhub.json` for the new copy: the values it checked, nothing copied from the answer's."""
    m = {"id": plan["sid"], "name": plan["name"], "contentHash": plan["hash"]}
    if plan.get("version") is not None:
        m["version"] = plan["version"]
    m["installedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    m["installedBy"] = "ShellBot"
    return (json.dumps(m, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _write(path: Path, data: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(path, mode)


def _device(path: Path) -> int:
    path = Path(path)
    while not path.exists() and path.parent != path:
        path = path.parent
    return os.stat(path).st_dev


def _inside(a: str, b: str) -> bool:
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def backup_ok(backup_dir: Path, roots) -> bool:
    """The backup folder may be used: not a link, a folder (or not there yet), and neither in a skills folder nor around
    one (old backups are removed there)."""
    backup_dir = Path(backup_dir)
    if os.path.islink(backup_dir) or (os.path.lexists(backup_dir) and not os.path.isdir(backup_dir)):
        return False
    mine = os.path.realpath(backup_dir)
    for r in roots:
        theirs = os.path.realpath(r)
        if _inside(mine, theirs) or _inside(theirs, mine):
            return False
    return True


def apply(plan: dict, backup_dir: Path, roots=(), now: float = None) -> str:
    """Write the plan; returns the backup's folder name. Refused when the folder is no longer the one planned for, or
    the backup folder cannot be trusted (`roots`: every skills folder; the plan's own is added)."""
    now = time.time() if now is None else now
    roots = [plan["root"], *roots]
    if not (0 <= now - plan["made"] <= PLAN_TTL_S):
        raise Refused("expired")
    root, folder, backup_dir = Path(plan["root"]), Path(plan["folder"]), Path(backup_dir)
    if os.path.islink(root) or os.path.islink(folder) or os.path.islink(folder / team_skills.META):
        raise Refused("link")
    try:
        st = os.lstat(folder)
    except OSError:
        raise Refused("changed")
    if [st.st_dev, st.st_ino] != plan["ident"] or fingerprint(local_files(folder)) != plan["local"]:
        raise Refused("changed")
    if not backup_ok(backup_dir, roots):
        raise Refused("backup")
    if _device(backup_dir) != st.st_dev:
        raise Refused("other_disk")
    tmp = root / (TEMP + secrets.token_hex(6))
    os.mkdir(tmp, 0o700)
    try:
        for rel, (data, script) in plan["files"].items():
            _write(tmp.joinpath(*rel.split("/")), data, 0o755 if script else 0o644)
        _write(tmp / team_skills.META, meta_text(plan, now), 0o644)
        os.chmod(tmp, 0o755)
        backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not backup_ok(backup_dir, roots):                  # made a link while this was writing
            raise Refused("backup")
        where = re.sub(r"[^A-Za-z0-9_.-]", "-", plan["where"])[:40]
        backup = backup_dir / f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}-{where}-{folder.name}-{secrets.token_hex(3)}"
        os.rename(folder, backup)                            # fails: nothing has changed
        try:
            os.rename(tmp, folder)
        except BaseException:
            os.rename(backup, folder)
            raise
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    prune(backup_dir, roots, spare=backup.name)
    return backup.name


def prune(backup_dir: Path, roots=(), keep: int = BACKUP_KEEP, spare: str = "") -> None:
    """Remove the oldest backups beyond `keep` (`spare`, the one just made, counted and never removed): only folders
    named as ShellBot names them, never a link, and nothing at all when the backup folder cannot be trusted."""
    if not backup_ok(backup_dir, roots):
        return
    try:
        olds = sorted(p for p in Path(backup_dir).iterdir() if _BACKUP.match(p.name) and p.name != spare
                      and stat.S_ISDIR(os.lstat(p).st_mode))
    except OSError:
        return
    for p in olds[:max(0, len(olds) - (keep - 1 if spare else keep))]:
        shutil.rmtree(p, ignore_errors=True)
