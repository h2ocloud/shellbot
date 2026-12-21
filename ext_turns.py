"""The conversation between the owner and one external bot, as the panel shows it (docs/bots.md).

One private file per external role under `<config_dir>/ext-chat/`: the folder 0700, each file 0600, written
atomically (`sf_config.write_private_atomic`), read with O_NOFOLLOW and refused unless it is a regular file of
this user with no group/other bits. Only what the owner types in the panel (`api_bots_external.bots_external_send`) and the
reply to exactly that message (`agent_link._inject_result`, origin "ui") land here; the A2A traffic between a tab
and an external bot goes to the tab, never into this store.

A row is `{id, who: "you"|"bot", text, at, status, a2a_id}` (a failed one also has `reason`):
  waiting   delivered, with an id the bot can answer; becomes `expired` after 24 hours (the same lifetime as a pending A2A reply)
  sent      delivered with no id to answer, so nothing is waited for
  answered  a message the bot replied to, and the bot's reply itself
  failed    not delivered (`reason`); the person sends it again by hand, nothing is resent on its own
Texts are cut at 20 000 characters, the last 500 rows are kept, and a write drops the oldest rows until the file
fits in 4 MB (MAX_FILE_BYTES), so the panel never has to read or draw more than that. Reading uses at most the last
500 rows, each cut at 20 000 characters. A file over 4 MB can only come from a version before that limit: it is read
whole once and written straight back within the limit, so a long conversation is never stuck. A file larger than
any older version could write (OLD_FILE_BYTES) is refused before anything is read. Stdlib and sf_config only; never
imports main.
A store that cannot be read safely is refused, not repaired or overwritten (`view` says so; writes return False)."""
import hashlib
import json
import os
import stat
import threading
import time
import uuid

import sf_config

MAX_TEXT = 20000
MAX_ROWS = 500
MAX_FILE_BYTES = 4_000_000
# Older versions kept 500 rows of up to 20 500 characters (text and reason) with no size limit: at most 6 bytes a
# character as JSON, about 62 MB. Such a file is read once and written back within MAX_FILE_BYTES.
OLD_FILE_BYTES = 64_000_000
EXPIRE_S = 24 * 3600
MAX_REASON = 500
STATUSES = ("sent", "waiting", "answered", "failed", "expired")
_LOCK = threading.RLock()


def _dir():
    return sf_config.config_dir() / "ext-chat"


def _path(role):
    return _dir() / (hashlib.sha256(str(role).encode("utf-8")).hexdigest()[:16] + ".json")


def _private(st):
    if os.name != "posix":
        return True
    return st.st_uid == os.geteuid() and not st.st_mode & 0o077


def _ensure_dir():
    d = _dir()
    d.parent.mkdir(parents=True, exist_ok=True)
    try:
        d.mkdir(mode=0o700)
    except FileExistsError:
        pass
    st = d.lstat()                                    # lstat: a symlink in its place is not followed
    if not stat.S_ISDIR(st.st_mode) or not _private(st):
        raise PermissionError("ext-chat is not a private folder")
    return d


def _read(path):
    """(rows, over): the rows to use, and whether the file is over MAX_FILE_BYTES (to be written back smaller)."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or not _private(st):
            raise PermissionError("Not a private file")
        if st.st_size > OLD_FILE_BYTES:   # refused, not cut: a cut file would be written back without its start
            raise ValueError("Conversation file too large")
        raw = f.read(OLD_FILE_BYTES + 1)
    if len(raw) > OLD_FILE_BYTES:
        raise ValueError("Conversation file too large")
    data = json.loads(raw.decode("utf-8"))
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not all(_row_ok(r) for r in rows):
        raise ValueError("Not a conversation file")
    rows = [dict(r, text=r["text"][:MAX_TEXT]) if len(r["text"]) > MAX_TEXT else r for r in rows[-MAX_ROWS:]]
    return rows, len(raw) > MAX_FILE_BYTES


def _row_ok(r):
    return (isinstance(r, dict) and r.get("who") in ("you", "bot") and isinstance(r.get("text"), str)
            and isinstance(r.get("id"), str) and isinstance(r.get("at"), (int, float))
            and r.get("status") in STATUSES and isinstance(r.get("a2a_id", ""), str))


def _load(role):
    """The rows of `role`. A file from before the size limit is written back within it here, once (every caller
    holds _LOCK); if that write fails the rows are still used and the next write tries again."""
    _ensure_dir()
    try:
        rows, over = _read(_path(role))
    except FileNotFoundError:
        return []
    if over:
        try:
            rows = _save(role, rows)
        except OSError:
            pass
    return rows


def _encode(rows):
    """(text, kept): the file's text and the rows in it: the last MAX_ROWS, then the oldest dropped until it fits
    in MAX_FILE_BYTES. One row always fits (20 000 characters of 4-byte UTF-8 plus its fields is well under the limit)."""
    rows = rows[-MAX_ROWS:]
    text = json.dumps({"rows": rows}, ensure_ascii=False)
    size = len(text.encode("utf-8"))
    if size <= MAX_FILE_BYTES:
        return text, rows
    sizes = [len(json.dumps(r, ensure_ascii=False).encode("utf-8")) + 2 for r in rows]   # + ", "
    drop = 0
    while size > MAX_FILE_BYTES and drop < len(rows) - 1:
        size -= sizes[drop]
        drop += 1
    text = json.dumps({"rows": rows[drop:]}, ensure_ascii=False)
    while len(text.encode("utf-8")) > MAX_FILE_BYTES and drop < len(rows) - 1:   # the estimate was short
        drop += 1
        text = json.dumps({"rows": rows[drop:]}, ensure_ascii=False)
    return text, rows[drop:]


def _save(role, rows):
    """Writes `rows` (as `_encode` fits them) and returns the rows written."""
    text, kept = _encode(rows)
    sf_config.write_private_atomic(_path(role), text)
    return kept


def _expired(rows, now):
    """The rows as they read now: a request nobody answered for 24 hours is `expired`. Not written back, so
    it follows the clock and the rev follows it."""
    return [dict(r, status="expired") if r["who"] == "you" and r["status"] == "waiting" and now - r["at"] > EXPIRE_S
            else r for r in rows]


def _row(who, text, status, a2a_id, **extra):
    return dict({"id": uuid.uuid4().hex[:12], "who": who, "text": str(text or "")[:MAX_TEXT], "at": time.time(),
                 "status": status, "a2a_id": str(a2a_id or "")}, **extra)


def append_you(role, text, a2a_id="", ok=True, reason="", retry_of=""):
    """The owner's message. `ok` False records it as failed with `reason`. `retry_of` is the id of a failed row
    this message sends again: that row goes (the new one carries the words). Returns the row id, "" if refused."""
    try:
        with _LOCK:
            rows = _load(role)
            if retry_of:
                rows = [r for r in rows if not (r["id"] == retry_of and r["who"] == "you" and r["status"] == "failed")]
            if not ok:
                row = _row("you", text, "failed", a2a_id, reason=str(reason or "")[:MAX_REASON])
                rows.append(row)
            else:
                # The id is answerable before the POST returns: the reply may already be here, ahead of this row.
                at = next((i for i, r in enumerate(rows) if a2a_id and r["who"] == "bot" and r["a2a_id"] == a2a_id), None)
                row = _row("you", text, "answered" if at is not None else ("waiting" if a2a_id else "sent"), a2a_id)
                if at is not None:
                    row["at"] = min(row["at"], rows[at]["at"])
                    rows.insert(at, row)
                else:
                    rows.append(row)
            _save(role, rows)
            return row["id"]
    except (OSError, ValueError, TypeError, KeyError):
        return ""


def append_bot(role, text, a2a_id=""):
    """The bot's reply to a message the owner sent from the panel. Marks that message answered."""
    try:
        with _LOCK:
            rows = _load(role)
            for r in rows:            # expiry is not stored, so a late reply still finds its row waiting
                if a2a_id and r["who"] == "you" and r["a2a_id"] == a2a_id and r["status"] in ("waiting", "sent"):
                    r["status"] = "answered"
            row = _row("bot", text, "answered", a2a_id)
            rows.append(row)
            _save(role, rows)
            return row["id"]
    except (OSError, ValueError, TypeError, KeyError):
        return ""


def view(role, rev=""):
    """{turns, rev, waiting: {since} | None}, or {unchanged: True} when `rev` is still current.
    `error` is set (and turns empty) when the store is refused."""
    try:
        with _LOCK:
            rows = _expired(_load(role), time.time())
    except (OSError, ValueError, TypeError, KeyError):
        return {"turns": [], "rev": "", "waiting": None, "error": "refused"}
    waiting = next((r for r in rows if r["who"] == "you" and r["status"] == "waiting"), None)
    out = {"turns": rows, "waiting": {"since": waiting["at"]} if waiting else None}
    out["rev"] = hashlib.sha1(json.dumps(out, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    if rev and rev == out["rev"]:
        return {"unchanged": True}
    return out
