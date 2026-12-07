"""The delayed-prompt queue behind Telegram's /delay (`sfctl delay_*`).

A leaf module: stdlib and sf_config only. The queue is one JSON list on disk; the Api in main.py
adds, cancels and lists, and a thread fires what is due. Three rules, each from a way the old
inline version lost a prompt:

* every read-modify-write holds LOCK from the read through the write. Add, cancel and the firing
  thread used to read the same list and write it back, so one of them silently undid the other;
* every write goes to a unique temp file and is os.replace'd (the three writers shared one temp name);
* a prompt leaves the list only after it was sent. The firing thread used to save the remaining
  list first and then send, so a crash in between dropped the prompt. Sending happens outside LOCK
  (it runs tmux), and what is removed afterwards is removed by id from a fresh read, never from the
  snapshot taken before the send.

`send(entry)` returns one of:
  "sent"    it went in;
  "queued"  the tab's delivery queue took it (it is handed off: it counts as sent, or the prompt
            would fire again every tick and the bot would get it twice);
  "gone"    the tab no longer exists: nothing to retry, dropped and told;
  "failed"  it could not be sent now: it stays, is logged, and is tried again after a pause, at
            most MAX_ATTEMPTS times in all.
"""
import json
import threading
import time

import sf_config

LOCK = threading.RLock()
MAX_ATTEMPTS = 5
RETRY_BASE_S = 30.0            # pause before try n+1 is RETRY_BASE_S * n, capped at RETRY_MAX_S
RETRY_MAX_S = 300.0


def load(path) -> list:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save(path, items: list) -> bool:
    """Write the list (call with LOCK held). False when it could not be written; the old file stays."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        sf_config.write_private_atomic(path, json.dumps(items, ensure_ascii=False), fsync=False)
        return True
    except Exception:
        return False


def add(path, entry: dict) -> bool:
    with LOCK:
        items = load(path)
        items.append(entry)
        return _save(path, items)


def cancel(path, did: str):
    """True when removed, False when there was no such id, None when the list could not be written."""
    with LOCK:
        items = load(path)
        kept = [x for x in items if x.get("id") != did]
        if len(kept) == len(items):
            return False
        return True if _save(path, kept) else None


def listing(path) -> list:
    with LOCK:
        return sorted(load(path), key=lambda x: x.get("due_ts", 0))


def due(path, now: float) -> list:
    """The entries to try now (a copy; nothing is removed): due, and not waiting out a retry pause."""
    with LOCK:
        return [dict(x) for x in load(path)
                if x.get("due_ts", 0) <= now and x.get("retry_ts", 0) <= now]


def _remove(path, did: str) -> bool:
    with LOCK:
        items = load(path)
        kept = [x for x in items if x.get("id") != did]
        return len(kept) == len(items) or _save(path, kept)


def _retry_later(path, did: str, attempts: int, now: float) -> bool:
    with LOCK:
        items = load(path)
        for x in items:
            if x.get("id") == did:
                x["attempts"] = attempts
                x["retry_ts"] = now + min(RETRY_MAX_S, RETRY_BASE_S * attempts)
                return _save(path, items)
        return True            # cancelled while it was being sent


def tick(path, send, notify=None, log=None, now: float = None) -> dict:
    """Try every due entry once. `notify(entry, outcome)` is told "sent", "queued", "gone" or
    "gave_up" (never per retry). Returns {outcome: count}. Never raises."""
    now = time.time() if now is None else now
    log = log or (lambda msg: None)
    counts = {}

    def tell(entry, outcome):
        counts[outcome] = counts.get(outcome, 0) + 1
        if notify:
            try:
                notify(entry, outcome)
            except Exception as e:
                log(f"notify failed id={entry.get('id')}: {type(e).__name__}")

    for entry in due(path, now):
        did = entry.get("id")
        try:
            outcome = send(entry)
        except Exception as e:
            log(f"send raised id={did} sid={entry.get('sid')}: {type(e).__name__}: {e}")
            outcome = "failed"
        if outcome in ("sent", "queued", "gone"):
            if not _remove(path, did):
                log(f"could not remove id={did} after {outcome}; it may be sent again")
            tell(entry, outcome)
            continue
        attempts = int(entry.get("attempts", 0)) + 1
        if attempts >= MAX_ATTEMPTS:
            log(f"giving up id={did} sid={entry.get('sid')} after {attempts} tries")
            _remove(path, did)
            tell(entry, "gave_up")
        else:
            log(f"send failed id={did} sid={entry.get('sid')}: try {attempts}/{MAX_ATTEMPTS}, kept")
            _retry_later(path, did, attempts, now)
            counts["failed"] = counts.get("failed", 0) + 1
    return counts
