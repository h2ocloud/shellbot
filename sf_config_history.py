"""A local history of config.json in SQLite, so a wiped or broken config can be brought back.

Every save_config that wrote a real config.json offers its text to record(): the version is kept
when its sha256 differs from the newest kept version AND (at least 60 seconds passed since that
version OR its roster/peers count differs from the newest kept version's). record(..., force=True)
skips the 60-second rule: the text is kept whenever its sha differs from the newest kept version's.
After inserting, the
table is pruned: the newest 300 rows plus the newest row of each calendar day (local time) for
the last 30 days are kept, the rest deleted. The database lives in sf_config.state_dir()
(config_history.db, 0600); a broken or unwritable one never stops a save — record() catches
every exception and returns False.

Stdlib only: sqlite3, hashlib, json, time, os. One module lock around database work, a
short-lived connection per call.
"""
import hashlib
import json
import os
import sqlite3
import threading
import time
from pathlib import Path

import sf_config

MIN_GAP_SECONDS = 60.0
KEEP_ROWS = 300
KEEP_DAYS = 30

_LOCK = threading.Lock()


def db_path() -> Path:
    return sf_config.state_dir() / "config_history.db"


def _connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path, timeout=5)


def _ensure_db(path: Path) -> sqlite3.Connection:
    """Create the state folder and the 0600 database file if needed, then connect and create the
    table. Raises when the file is garbage: the caller turns that into a False."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    os.close(fd)
    sf_config.tighten(path)
    conn = _connect(path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS versions("
        "id INTEGER PRIMARY KEY, ts REAL, sha TEXT, roster INTEGER, "
        "peers INTEGER, tabs INTEGER, size INTEGER, text TEXT)")
    conn.commit()
    return conn


def _counts(text: str):
    """(roster, peers, tabs) from the JSON text; None when it does not parse."""
    try:
        cfg = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(cfg, dict):
        return None
    roster = len(cfg.get("agent_roster") or {})
    peers = len((cfg.get("frame_link") or {}).get("peers") or {})
    tabs = len(cfg.get("session_manifest") or [])
    return roster, peers, tabs


def _prune(conn: sqlite3.Connection, now: float) -> None:
    """Keep the newest KEEP_ROWS rows plus the newest row of each calendar day (local time) for
    the last KEEP_DAYS days; delete the rest."""
    rows = conn.execute("SELECT id, ts FROM versions ORDER BY id DESC").fetchall()
    keep = {rid for rid, _ in rows[:KEEP_ROWS]}
    cutoff = now - KEEP_DAYS * 86400
    seen_days = set()
    for rid, ts in rows:
        if ts < cutoff:
            break
        day = time.strftime("%Y-%m-%d", time.localtime(ts))
        if day not in seen_days:
            seen_days.add(day)
            keep.add(rid)
    conn.execute("DELETE FROM versions WHERE id NOT IN (%s)"
                 % ",".join("?" * len(keep)), sorted(keep))
    conn.commit()


def record(text: str, now=None, force=False) -> bool:
    """Keep `text` (the JSON just written) as a version when it differs from the newest kept
    version and is worth a version (60 s or a roster/peers change). With force=True the 60-second
    rule is skipped: the text is kept whenever its sha differs from the newest kept version's.
    True when kept. Never raises."""
    try:
        stamp = time.time() if now is None else float(now)
        counts = _counts(text)
        if counts is None:
            return False
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        with _LOCK:
            conn = _ensure_db(db_path())
            try:
                newest = conn.execute("SELECT sha, ts, roster, peers FROM versions "
                                      "ORDER BY id DESC LIMIT 1").fetchone()
                if newest is not None:
                    if newest[0] == sha:
                        return False
                    if (not force and stamp - newest[1] < MIN_GAP_SECONDS
                            and (newest[2], newest[3]) == counts[:2]):
                        return False
                conn.execute(
                    "INSERT INTO versions(ts, sha, roster, peers, tabs, size, text) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (stamp, sha, counts[0], counts[1], counts[2],
                     len(text.encode("utf-8")), text))
                conn.commit()
                _prune(conn, stamp)
            finally:
                conn.close()
        return True
    except Exception:
        return False


def versions(limit: int = 50) -> list:
    """The kept versions, newest first: id, ts, roster, peers, tabs, size (no text)."""
    with _LOCK:
        conn = _ensure_db(db_path())
        try:
            rows = conn.execute(
                "SELECT id, ts, roster, peers, tabs, size FROM versions "
                "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        finally:
            conn.close()
    return [{"id": r[0], "ts": r[1], "roster": r[2], "peers": r[3], "tabs": r[4], "size": r[5]}
            for r in rows]


def get(vid: int):
    """The text of one version, or None."""
    with _LOCK:
        conn = _ensure_db(db_path())
        try:
            row = conn.execute("SELECT text FROM versions WHERE id = ?", (vid,)).fetchone()
        finally:
            conn.close()
    return row[0] if row else None