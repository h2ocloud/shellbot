"""team_skills — which installed skills came from the team skill library, and whether the library has something newer.

Read only: nothing here installs, changes or reports anything. The update button is team_skills_update.py, the use
counts team_skills_usage.py (docs/connectors.md, "Team skill library").

  * `scan(roots)`: the skill folders that hold a `.skillhub.json` (the library writes one when a skill is installed).
    That file can be written by any AI on this computer, so it is read as untrusted: a small regular file that is not
    itself a link (a skill folder that is a link is fine: folders shared by link are common), with a positive whole `id`
    and a short `contentHash`; `version` is kept when it is a whole number or "v<number>" and left out otherwise. Nothing else in it is used: not `source`, not
    `url`, not `name` (the library's answer names the skill).
  * `check(ask, installed)`: asks the library (`ask` is `teamskills_upstream.Library.check_updates`, ShellBot's own door,
    never an AI's) about each installed copy, at most CHUNK at a time. Only id, contentHash and version are sent: no
    path, no folder name, no bot name. The library answers one row per item, in order; a row is used only when its id is
    the one sent at that place.
  * `judge(sent, row)`: what the person sees for one copy. `status` alone does not decide whether to offer an update:
      up_to_date                                         → latest
      update_available, installedVersion = latestVersion → update   (a fix to the same version)
      update_available, no installedVersion              → update
      update_available, installedVersion < latestVersion → older    (an older version, kept on purpose: never offered)
      older_version                                      → older
      gone                                               → gone     (taken down or not visible: never deleted here)
      anything else, a missing row, another id           → unknown
    A version pulled for safety comes back as update_available without installedVersion, so it is offered.
    `fresh` (broken / retire) is about the library's newest version: it marks this copy only when the library says this
    copy is that version (up_to_date, or installedVersion = latestVersion); on any other copy it says the newest one has
    trouble.
  * `due(state, now, page)`: every CHECK_EVERY_S; with the Connect page open, again when the last try is PAGE_STALE_S old.
    A try that failed waits like one that worked, so a library that is down is not asked over and over.

State is one JSON file (no key, no address, no path, no hash): what is shown of each copy (SHOWN; cleaned again when it
is read back, `shown`), when it was asked,
and which library answered (`library`: a fingerprint of its address, never the address). When the library cannot be
reached, the last answer stays and says when it was. Another library's answer is never shown or kept. Switched off or
not set up: `forget` removes the file, and nothing is asked.

stdlib only; leaf module.
"""

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path

META = ".skillhub.json"
META_MAX = 16 * 1024
SCAN_MAX = 500                        # skills looked at in one root
INSTALLED_MAX = 1000                  # copies looked at in all
CHUNK = 200                           # the library takes at most 200 in one check
CHECK_EVERY_S = 6 * 3600.0
PAGE_STALE_S = 600.0
HASH_RE = re.compile(r"^[A-Za-z0-9:_\-]{1,128}$")
VERSION_MAX = 1_000_000
ID_MAX = 2 ** 53
NAME_MAX = 80
STATES = ("latest", "update", "older", "gone", "unknown")
SHOWN = ("id", "folder", "where", "state", "name", "latest_version", "installed_version", "fresh", "fresh_on", "archived")
FRESH = ("broken", "retire")


# --- what is installed -------------------------------------------------------------------------------------------------

def _version(v):
    """A whole number from 1 up, or "v<number>" / "<number>"; anything else is None (then the field is not sent)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v if 0 < v <= VERSION_MAX else None
    if isinstance(v, str):
        m = re.fullmatch(r"[vV]?(\d{1,7})", v.strip())
        if m:
            n = int(m.group(1))
            return n if 0 < n <= VERSION_MAX else None
    return None


def read_meta(path: Path):
    """{"id", "contentHash"[, "version"]} from one `.skillhub.json`, or None when it is not one ShellBot will use."""
    try:
        if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > META_MAX:
            return None
        with open(path, encoding="utf-8") as f:
            data = json.loads(f.read(META_MAX + 1))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):      # nested too deep: one bad file must not stop the rest
        return None
    if not isinstance(data, dict):
        return None
    sid, digest = data.get("id"), data.get("contentHash")
    if isinstance(sid, bool) or not isinstance(sid, int) or not 0 < sid < ID_MAX:
        return None
    if not isinstance(digest, str) or not HASH_RE.match(digest):
        return None
    out = {"id": sid, "contentHash": digest}
    ver = _version(data.get("version"))
    if ver is not None:
        out["version"] = ver
    return out


def _folder(name) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", "", str(name))[:NAME_MAX]


def scan(roots) -> list:
    """[{"id", "contentHash"[, "version"], "folder", "where"}] for `roots` = [(label, path)], in that order. `where` is the
    root's label (an AI program, or a bot), never a path."""
    out = []
    for where, root in roots:
        root = Path(root)
        try:
            dirs = sorted(p for p in root.iterdir() if not p.name.startswith("."))
        except OSError:
            continue
        for d in dirs[:SCAN_MAX]:
            if len(out) >= INSTALLED_MAX:
                return out
            meta = read_meta(d / META)
            if meta:
                out.append({**meta, "folder": _folder(d.name), "where": str(where)})
    return out


def _sent(copy: dict) -> dict:
    """What goes to the library for one copy: these three and nothing else."""
    out = {"id": copy["id"], "contentHash": copy["contentHash"]}
    if "version" in copy:
        out["version"] = copy["version"]
    return out


# --- asking the library ------------------------------------------------------------------------------------------------

def check(ask, installed: list) -> list:
    """One judged row per installed copy, in the same order. Copies that are the same install (id, hash, version) are
    asked about once. `ask(items) -> list` raises when the library cannot be asked; nothing is judged then."""
    keys, order = {}, []
    for c in installed:
        k = json.dumps(_sent(c), sort_keys=True)
        if k not in keys:
            keys[k] = None
            order.append(k)
    for i in range(0, len(order), CHUNK):
        part = order[i:i + CHUNK]
        rows = ask([json.loads(k) for k in part])
        rows = rows if isinstance(rows, list) else []
        for j, k in enumerate(part):
            keys[k] = rows[j] if j < len(rows) and isinstance(rows[j], dict) else None
    return [{**c, **judge(_sent(c), keys[json.dumps(_sent(c), sort_keys=True)])} for c in installed]


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


def _name(v) -> str:
    return re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", "", v)[:NAME_MAX] if isinstance(v, str) else ""


def judge(sent: dict, row) -> dict:
    """{"state", "name", "latest_version", "installed_version", "fresh", "fresh_on", "archived"} for one copy; see the
    module's table. `fresh_on`: "this" (this copy is the newest version and has the trouble), "newest" (an older copy:
    the newest version has it), or ""."""
    out = {"state": "unknown", "name": "", "latest_version": None, "installed_version": sent.get("version"),
           "fresh": "", "fresh_on": "", "archived": False}
    if not isinstance(row, dict) or row.get("id") != sent["id"] or isinstance(row.get("id"), bool):
        return out
    status, latest, mine = row.get("status"), _int(row.get("latestVersion")), _int(row.get("installedVersion"))
    out.update(name=_name(row.get("name")), latest_version=latest, archived=row.get("archived") is True)
    if mine is not None:
        out["installed_version"] = mine
    if status == "up_to_date":
        out["state"] = "latest"
    elif status == "update_available":
        out["state"] = "older" if mine is not None and latest is not None and mine < latest else "update"
    elif status == "older_version":
        out["state"] = "older"
    elif status == "gone":
        out["state"] = "gone"
        return out
    else:
        return out
    fresh = row.get("fresh")
    fs = fresh.get("status") if isinstance(fresh, dict) else None
    if fs in FRESH:
        on_newest = out["state"] == "latest" or (out["state"] == "update" and mine is not None and mine == latest)
        out.update(fresh=fs, fresh_on="this" if on_newest else "newest")
    return out


def summary(items: list) -> dict:
    """{"installed", "update", "older", "gone", "unknown", "trouble"}: counts for the line on the Connect page."""
    out = {"installed": len(items), **{s: sum(1 for x in items if x.get("state") == s) for s in STATES if s != "latest"}}
    out["trouble"] = sum(1 for x in items if x.get("fresh_on") == "this")
    return out


# --- state -------------------------------------------------------------------------------------------------------------

def _when(v) -> float:
    """A time as kept, or 0 when it is not one: a number from 0 up to the year 5138 (a huge whole number would stop float(),
    and one that is not finite would reach the page as Infinity)."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e11 else 0.0


def load(path: Path) -> dict:
    """The kept state, with what does not have the right type taken as none: a file broken by hand or by an AI must not
    stop the next check, which writes it right again."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return {}
    if not isinstance(data, dict):
        return {}
    out = {"tried_at": _when(data.get("tried_at")), "checked_at": _when(data.get("checked_at")),
           "items": [shown(x) for x in data.get("items")[:INSTALLED_MAX] if isinstance(x, dict)] if isinstance(data.get("items"), list) else []}
    for k in ("error", "library"):
        if isinstance(data.get(k), str):
            out[k] = data[k]
    return out


def shown(x: dict) -> dict:
    """One kept row as it may reach the page, cleaned again: the file is in a folder an AI can write, so what was cleaned
    before it was written is not taken on trust when it is read back (a name, a folder, a state that is not one)."""
    fresh = x.get("fresh") if x.get("fresh") in FRESH else ""
    return {"id": _int(x.get("id")), "folder": _folder(x.get("folder")) if isinstance(x.get("folder"), str) else "",
            "where": _folder(x.get("where")) if isinstance(x.get("where"), str) else "",
            "state": x.get("state") if x.get("state") in STATES else "unknown", "name": _name(x.get("name")),
            "latest_version": _int(x.get("latest_version")), "installed_version": _int(x.get("installed_version")),
            "fresh": fresh, "fresh_on": x.get("fresh_on") if fresh and x.get("fresh_on") in ("this", "newest") else "",
            "archived": x.get("archived") is True}


def save(path: Path, state: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".team_skills.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def forget(path: Path) -> None:
    """Switched off or not set up: nothing about the library stays on this computer."""
    try:
        Path(path).unlink()
    except FileNotFoundError:
        pass


def fingerprint(address: str) -> str:
    """Which library an answer came from, without keeping its address."""
    return hashlib.sha256(str(address).encode("utf-8")).hexdigest()[:16] if address else ""


def due(state: dict, now: float, page: bool = False) -> bool:
    tried = _when(state.get("tried_at"))
    return now - tried >= (PAGE_STALE_S if page else CHECK_EVERY_S) or now < tried


def run(path: Path, roots, ask, now: float = None, library: str = "") -> dict:
    """One pass: look at what is installed, ask the library, keep the answer. `ask` is None when the library cannot be
    asked (switched off or not set up): then nothing is kept. An answer that could not be had (the library, or looking at
    the skills here, failed: `error` says which) keeps the last one, if it came from the same `library` (fingerprint)."""
    now = time.time() if now is None else now
    if ask is None:
        forget(path)
        return {}
    old = load(path)
    old = old if old.get("library") == library else {}
    state = {"library": library, "tried_at": now, "checked_at": old.get("checked_at") or 0, "items": old.get("items") or [], "error": ""}
    try:
        installed = scan(roots)
    except Exception:                                          # kept like a library that is down: tried, the last answer stays
        installed, state["error"] = None, "scan"
    if installed is not None:
        try:
            state["items"] = [{k: x.get(k) for k in SHOWN} for x in check(ask, installed)] if installed else []
            state["checked_at"] = now
        except Exception as e:                                 # the library's errors carry a kind; others are "network"
            state["error"] = str(getattr(e, "kind", "") or "network")
    state["summary"] = summary(state["items"])
    save(path, state)
    return state
