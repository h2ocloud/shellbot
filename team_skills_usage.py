"""team_skills_usage — how often the skills installed from the team's skill library were used, told to that library.

Off by default, and its own switch under Settings → Connect → Team skill library. Until the person turns it on nothing here
runs: no code is made, no conversation record is opened, nothing is kept or sent.

The switch is not in config.json, which an AI can edit: being on is an entry `usage` in the key store, next to the library's
address and key (service "teamskills"), holding {"machine", "since", "library"}. Only the Connect page's buttons write it.
  * machine: "m_" and 16 random hex digits, made when it is turned on. Never from the host name, a serial or a network card.
  * since: when it was turned on. Uses before that are never counted.
  * library: the fingerprint of the library it was turned on for. Another library (or none) turns it off.

Counting reads only what is new in Claude Code's conversation records (<home>/projects/**/*.jsonl) since the last pass, and
in it only the AI's own lines, picked by fixed words before any JSON is parsed: the AI calling the `Skill` tool (the
skill's name) and the AI reading a `SKILL.md` with its Read tool (a bot's own skills are used that way). The person's lines
are never read. A name or a path is only compared with the skills that came from the library (those with a
`.skillhub.json`) and then dropped. One conversation counts once a day for a skill, whatever the model.

What is sent (payload(), nothing else): schema, machine, and per skill and day the library's own id, contentHash and version,
the person's local date, the bot whose conversation it was (its name, when it is one of this computer's bots now), the AI
program, the model and how many conversations used it. No content, path, key, address, host or user name, conversation id,
and nothing about skills that did not come from the library.

Which bot a conversation is: while it is on, ShellBot notes it as a tab tells it its Claude conversation (note_bot): a hash
of the conversation id and the bot's name, in <settings folder>/team_skills_usage_bots.json. A conversation outside a bot's
tab has no bot. Off, nothing is noted.

What is kept (<settings folder>/team_skills_usage.json): where each record was read to (by a hash of its path), the counts
(by a hash of each conversation id), what was last sent, and the day a pause runs to. Turning it off removes it, the bot
list and the key store entry. What reached the library stays there.

Leaf module: stdlib and team_skills only.
"""

import hashlib
import json
import os
import re
import secrets as _random
import tempfile
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

import team_skills

KEY = "usage"
SCHEMA = 1
CLIENT = "claude-code"
DAYS = 13                              # the library takes 14 days back from its own today; one less for another time zone
CHUNK = 200
MAX_USES = 1000                        # conversations a day for one skill and model: more is not believed
MODELS_MAX = 4                         # models a skill a day; uses with more go in a row without a model
KEYS_MAX = 2000                        # rows kept at most (the library takes this many new rows a day)
READ_MAX = 512 * 1024 * 1024           # bytes of records read in one pass; the rest waits for the next
LINE_MAX = 16 * 1024 * 1024            # a longer line is skipped
FILES_MAX = 20000
PATH_MAX = 4096
BOT_MAX = 64                           # the library's limit, in characters
BOTS_KEPT = 5000                       # conversations whose bot is kept (the newest)
BOTS_FILE_MAX = 2 * 1024 * 1024
ROW_KEYS = ("skill", "contentHash", "version", "date", "bot", "client", "model", "uses")
_NOTE = threading.Lock()               # the bot list: noted from the tabs, read by the pass; held for file work only
_UNSEEN = {"Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp", "Zs"}
ERRORS = ("", "refused", "auth", "network", "protocol")
READ_TOOLS = ("Read",)

MACHINE_RE = re.compile(r"^m_[0-9a-f]{16}$")
LIBRARY_RE = re.compile(r"^[0-9a-f]{16}$")
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
MODEL_RE = re.compile(r"^[a-z0-9][a-z0-9._:/-]{0,59}$")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SKILL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")


# --- the switch --------------------------------------------------------------------------------------------------------

def consent(store):
    """{"machine", "since", "library"} when it is on, {} when it is off, None when the key store could not be read (then
    nothing changes: a locked key store is not the person turning it off)."""
    try:
        raw = store.get(KEY)
    except Exception:
        return None
    try:
        c = json.loads(raw) if isinstance(raw, str) and raw else None
    except (ValueError, RecursionError):
        c = None
    if not isinstance(c, dict):
        return {}
    machine, since, library = c.get("machine"), c.get("since"), c.get("library")
    if not (isinstance(machine, str) and MACHINE_RE.match(machine) and isinstance(library, str) and LIBRARY_RE.match(library)
            and isinstance(since, (int, float)) and not isinstance(since, bool) and 0 < since < 1e11):
        return {}
    return {"machine": machine, "since": float(since), "library": library}


def turn_on(store, path, homes, library: str, now: float = None) -> dict:
    """On for this library, from now: a new code, and every record's present end as where reading starts."""
    if not isinstance(library, str) or not LIBRARY_RE.match(library):
        raise ValueError("no library")
    now = time.time() if now is None else now
    c = {"machine": "m_" + _random.token_hex(8), "since": now, "library": library}
    with _NOTE:
        _unlink(bots_path(path))                             # bots noted for an earlier code are not this one's
    save(path, {**_empty(c["machine"]), "files": baseline(homes, now)})
    try:
        store.set(KEY, json.dumps(c, separators=(",", ":")))
    except BaseException:
        forget(path)
        raise
    return c


def turn_off(store, path) -> bool:
    """Off: the key store entry and everything kept here go. False when the key store would not let it go."""
    forget(path)
    try:
        store.delete(KEY)
        return True
    except Exception:
        return False


# --- the records -------------------------------------------------------------------------------------------------------

def transcripts(homes):
    """(home, record path) for each Claude Code home's conversation records, subagents' too. Links are not followed."""
    n = 0
    for home in homes:
        top = os.path.join(str(home), "projects")
        for here, dirs, files in os.walk(top):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not os.path.islink(os.path.join(here, d)))
            for name in sorted(files):
                if name.endswith(".jsonl") and not name.startswith("."):
                    p = os.path.join(here, name)
                    if os.path.islink(p):
                        continue
                    n += 1
                    if n > FILES_MAX:
                        return
                    yield str(home), p


def _fkey(path: str) -> str:
    return hashlib.sha256(path.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _day_start(now: float) -> float:
    d = datetime.fromtimestamp(now)
    return datetime(d.year, d.month, d.day).timestamp()


def baseline(homes, now: float) -> dict:
    """{path hash: [inode, size, mtime]} for the records written in the last DAYS days: reading starts at their end."""
    out, oldest = {}, _day_start(now) - (DAYS + 1) * 86400
    for _home, p in transcripts(homes):
        try:
            st = os.stat(p)
        except OSError:
            continue
        if st.st_mtime >= oldest:
            out[_fkey(p)] = [st.st_ino, st.st_size, st.st_mtime]
    return out


def installed(roots) -> dict:
    """{real folder: {"id", "contentHash"[, "version"]}} for the skills here that came from the library, in `roots` =
    [(label, folder)]. Only copies the library could take: a 64-digit hash, a version it accepts."""
    out, n = {}, 0
    for _where, root in roots:
        try:
            dirs = sorted(p for p in Path(root).iterdir() if not p.name.startswith("."))
        except OSError:
            continue
        for d in dirs[:team_skills.SCAN_MAX]:
            if n >= team_skills.INSTALLED_MAX:
                return out
            meta = team_skills.read_meta(d / team_skills.META)
            if not meta:
                continue
            h = str(meta.get("contentHash") or "").lower()
            if not HASH_RE.match(h):
                continue
            copy = {"id": meta["id"], "contentHash": h}
            v = meta.get("version")
            if isinstance(v, int) and not isinstance(v, bool) and 0 < v <= 999_999:
                copy["version"] = v
            try:
                out.setdefault(os.path.realpath(d), copy)
            except (OSError, ValueError):
                continue
            n += 1
    return out


def _stamp(v) -> float:
    if not isinstance(v, str) or len(v) > 40:
        return 0.0
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
        ts = t.timestamp() if t.tzinfo else 0.0
    except (ValueError, OverflowError):
        return 0.0
    return ts if 0 < ts < 1e11 else 0.0                     # year 9999 or 0001 would stop the local date


def _model(v) -> str:
    m = v.strip().lower() if isinstance(v, str) else ""
    return m if MODEL_RE.match(m) else ""


def uses_in(raw: bytes):
    """([(kind, value)], model, time, conversation) for one of the AI's record lines that uses a skill, else None. kind
    "name": the Skill tool; kind "path": a SKILL.md read. A line without the fixed words ("assistant", and "Skill" or
    SKILL.md) is not parsed at all; one with them is parsed, then checked field by field. The person's own lines are never
    read."""
    if b'"assistant"' not in raw or (b'"Skill"' not in raw and b"SKILL.md" not in raw):
        return None
    try:
        d = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(d, dict) or d.get("type") != "assistant" or not isinstance(d.get("message"), dict):
        return None
    ts, sid = _stamp(d.get("timestamp")), d.get("sessionId")
    if not ts or not isinstance(sid, str) or not sid or len(sid) > 200:
        return None
    msg, hits = d["message"], []
    content = msg.get("content")
    for c in content if isinstance(content, list) else []:
        if not isinstance(c, dict) or c.get("type") != "tool_use" or not isinstance(c.get("input"), dict):
            continue
        arg = c["input"]
        if c.get("name") == "Skill" and isinstance(arg.get("skill"), str):
            hits.append(("name", arg["skill"]))
        elif c.get("name") in READ_TOOLS and isinstance(arg.get("file_path"), str):
            hits.append(("path", arg["file_path"]))
    return (hits, _model(msg.get("model")), ts, sid) if hits else None


def _resolve(hit, home: str, by_real: dict, cache: dict):
    """The installed copy a use points at, or None. A name is the skill folder of this record's own Claude home."""
    kind, v = hit
    if kind == "name":
        if not SKILL_NAME_RE.match(v):
            return None
        folder = os.path.join(home, "skills", v)
    else:
        v = os.path.expanduser(v) if len(v) <= PATH_MAX else ""
        if os.path.basename(v) != "SKILL.md" or not os.path.isabs(v):
            return None
        folder = os.path.dirname(v)
    if folder not in cache:
        try:
            cache[folder] = by_real.get(os.path.realpath(folder))
        except (OSError, ValueError):
            cache[folder] = None
    return cache[folder]


def _key(copy: dict, day: str, model: str, bot: str = "") -> str:
    return json.dumps([copy["id"], copy["contentHash"], copy.get("version"), day, CLIENT, model, bot], separators=(",", ":"),
                      ensure_ascii=False)


class _Tally:
    """The counts as uses are added: a conversation counts once a day for an installed copy whatever the model (it stays
    with the first model it was seen with), at most MODELS_MAX models a copy a day (more go in a row without a model),
    MAX_USES a row and KEYS_MAX rows. The records are only as true as what wrote them: these bound what a made-up record
    can add, they do not tell a made-up one apart."""

    def __init__(self, counts: dict):
        self.counts, self.who, self.models = counts, {}, {}
        for k, sessions in counts.items():
            x = json.loads(k)
            base = tuple(x[:4])
            self.models.setdefault(base, set()).add(x[5])
            self.who.setdefault(base, set()).update(sessions)

    def add(self, copy: dict, day: str, model: str, who: str, bot: str = "") -> None:
        base = (copy["id"], copy["contentHash"], copy.get("version"), day)
        seen, models = self.who.setdefault(base, set()), self.models.setdefault(base, set())
        if who in seen:
            return
        if model not in models and len(models) >= MODELS_MAX:
            model = ""
        k = _key(copy, day, model, bot)
        if k not in self.counts:
            if len(self.counts) >= KEYS_MAX:
                return
            self.counts[k] = set()
        if len(self.counts[k]) >= MAX_USES:
            return
        self.counts[k].add(who)
        seen.add(who)
        models.add(model)


def _take(raw: bytes, home, by_real, cache, tally, since, oldest, until, bots) -> None:
    """One complete record line: add its uses."""
    got = uses_in(raw)
    if not got:
        return
    hits, model, ts, sid = got
    if ts < since or ts > until:
        return                                       # before it was on, or a day not here yet
    day = datetime.fromtimestamp(ts).date().isoformat()
    if day < oldest:
        return
    who = _who(sid)
    for hit in hits:
        copy = _resolve(hit, home, by_real, cache)
        if copy:
            tally.add(copy, day, model, who, bots.get(who, ""))


def _read(path, off, budget, home, by_real, cache, tally, since, oldest, until, bots):
    """Read complete lines from `off`; (where it stopped, bytes read). A line still being written is left for next time.
    A line that cannot be taken (a path no system can hold, …) is passed over: it never stops the pass or comes back."""
    used, skipping = 0, False
    with open(path, "rb") as f:
        f.seek(off)
        while used < budget:
            raw = f.readline(LINE_MAX)
            if not raw:
                break
            if not raw.endswith(b"\n"):
                if len(raw) < LINE_MAX:
                    break
                skipping = True                              # too long: not looked at, to its end
                off, used = off + len(raw), used + len(raw)
                continue
            off, used = off + len(raw), used + len(raw)
            if skipping:
                skipping = False
                continue
            try:
                _take(raw, home, by_real, cache, tally, since, oldest, until, bots)
            except Exception:
                continue                                     # this line only; where reading starts has moved past it
    return off, used


def count(ledger: dict, homes, roots, since: float, now: float = None, budget: int = READ_MAX, bots: dict = None) -> None:
    """Add what is new in the records since the last pass to ledger["counts"], and move where reading starts. `bots`:
    {conversation hash: bot name}, from bots()."""
    now, bots = time.time() if now is None else now, bots or {}
    oldest = _oldest(now)
    by_real, cache, seen, files, tally = installed(roots), {}, {}, ledger["files"], _Tally(ledger["counts"])
    keep_from = _day_start(now) - (DAYS + 1) * 86400                 # older than this, nothing in it can still be sent
    for home, p in transcripts(homes):
        fk = _fkey(p)
        try:
            st = os.stat(p)
        except OSError:
            continue
        old = files.get(fk)
        if old is None and st.st_mtime < max(since, keep_from):
            continue                                         # nothing written in it since it was turned on, or too long ago
        ino, off = (old[0], old[1]) if old else (st.st_ino, 0)
        if ino != st.st_ino or off > st.st_size:
            off = 0                                          # another file under that name, or cut short: from its start
        if not by_real:
            off = st.st_size                                 # nothing here came from the library: nothing to look for
        elif off < st.st_size and budget > 0:
            try:
                off, used = _read(p, off, budget, home, by_real, cache, tally, since, oldest, now + 86400, bots)
            except OSError:
                pass
            else:
                budget -= used
        if st.st_mtime >= keep_from or off < st.st_size:
            seen[fk] = [st.st_ino, off, st.st_mtime]
    ledger["files"] = seen
    ledger["counted_at"] = now


# --- what is kept ------------------------------------------------------------------------------------------------------

def _empty(machine: str) -> dict:
    return {"machine": machine, "files": {}, "counts": {}, "sent": {}, "rejected": {}, "paused": "", "error": "",
            "sent_at": 0.0, "counted_at": 0.0}


def _num(v, top: float = 2 ** 63) -> bool:
    """A number from 0 up to `top` (a huge whole number would stop float(); one that is not finite is not a number here)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < top


def _row_key(k) -> bool:
    if not isinstance(k, str) or len(k) > 400:
        return False
    try:
        x = json.loads(k)
    except (ValueError, RecursionError):
        return False
    return (isinstance(x, list) and len(x) == 7 and isinstance(x[0], int) and not isinstance(x[0], bool) and x[0] > 0
            and isinstance(x[1], str) and HASH_RE.match(x[1]) and (x[2] is None or (isinstance(x[2], int) and 0 < x[2] <= 999_999))
            and isinstance(x[3], str) and DAY_RE.match(x[3]) and x[4] == CLIENT and isinstance(x[5], str) and (x[5] == "" or MODEL_RE.match(x[5]))
            and isinstance(x[6], str) and (x[6] == "" or bot_name(x[6]) == x[6]))


def load(path, machine: str) -> dict:
    """What was kept for this code, with anything of the wrong shape taken as none. Another code: a fresh start."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        data = None
    out = _empty(machine)
    if not isinstance(data, dict) or data.get("machine") != machine:
        return out
    files = data.get("files")
    if isinstance(files, dict):
        out["files"] = {k: [int(v[0]), int(v[1]), float(v[2])] for k, v in files.items()
                        if isinstance(k, str) and len(k) == 16 and isinstance(v, list) and len(v) == 3 and _num(v[0]) and _num(v[1]) and _num(v[2], 1e11)}
    counts = data.get("counts")
    if isinstance(counts, dict):
        out["counts"] = {k: {s for s in v if isinstance(s, str) and len(s) == 12}
                         for k, v in counts.items() if _row_key(k) and isinstance(v, list)}
    for name in ("sent", "rejected"):
        got = data.get(name)
        if isinstance(got, dict):
            out[name] = {k: v for k, v in got.items() if _row_key(k) and isinstance(v, int) and not isinstance(v, bool) and v > 0}
    if isinstance(data.get("paused"), str) and DAY_RE.match(data["paused"]):
        out["paused"] = data["paused"]
    if data.get("error") in ERRORS:
        out["error"] = data["error"]
    for name in ("sent_at", "counted_at"):
        out[name] = float(data[name]) if _num(data.get(name), 1e11) else 0.0
    return out


def save(path, ledger: dict) -> None:
    _write(path, {**ledger, "counts": {k: sorted(v) for k, v in ledger.get("counts", {}).items()}})


def _write(path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".team_skills_usage.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _unlink(path) -> None:
    try:
        Path(path).unlink()
    except OSError:
        pass


def forget(path) -> None:
    """What is kept here goes: the counts first (so no bot is noted after), then the bot list."""
    _unlink(path)
    with _NOTE:
        _unlink(bots_path(path))


# --- which bot -----------------------------------------------------------------------------------------------------------

def bot_name(v) -> str:
    """A bot's name as the library takes it (characters that are seen, and plain spaces; at most 64), else ""."""
    if not isinstance(v, str):
        return ""
    v = v.strip()
    if not v or len(v) > BOT_MAX or any(ch != " " and (ch.isspace() or unicodedata.category(ch) in _UNSEEN) for ch in v):
        return ""
    return v


def bots_path(path) -> Path:
    p = Path(path)
    return p.with_name(p.stem + "_bots" + p.suffix)


def _who(sid: str) -> str:
    return hashlib.sha256(sid.encode("utf-8", "surrogatepass")).hexdigest()[:12]


def _load_bots(bp) -> dict:
    """{conversation hash: [bot name, when noted]}, anything of the wrong shape left out."""
    try:
        if Path(bp).stat().st_size > BOTS_FILE_MAX:
            return {}
        data = json.loads(Path(bp).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: [v[0], float(v[1])] for k, v in data.items()
            if isinstance(k, str) and re.fullmatch(r"[0-9a-f]{12}", k) and isinstance(v, list) and len(v) == 2
            and bot_name(v[0]) == v[0] and v[0] and _num(v[1], 1e11)}


def note_bot(path, session_id, role, now: float = None) -> bool:
    """While it is on (its kept file is there), note which bot a Claude conversation belongs to: a hash of the
    conversation id and the bot's name. Off, no bot, or a name the library would not take: nothing is written."""
    name = bot_name(role)
    if not name or not isinstance(session_id, str) or not session_id or len(session_id) > 200:
        return False
    now = time.time() if now is None else now
    bp, who = bots_path(path), _who(session_id)
    with _NOTE:
        if not Path(path).exists():
            return False
        kept = _load_bots(bp)
        old = kept.get(who)
        if old and old[0] == name and now - old[1] < 86400:
            return False
        kept[who] = [name, now]
        if len(kept) > BOTS_KEPT:
            kept = dict(sorted(kept.items(), key=lambda kv: kv[1][1])[-BOTS_KEPT:])
        _write(bp, kept)
    return True


def bots(path, names) -> dict:
    """{conversation hash: bot name} for the pass: only names that are this computer's bots now (`names`)."""
    names = {n for n in (names or ()) if bot_name(n) == n and n}
    if not names:
        return {}
    with _NOTE:
        kept = _load_bots(bots_path(path))
    return {who: v[0] for who, v in kept.items() if v[0] in names}


def _oldest(now: float) -> str:
    return (date.fromtimestamp(now) - timedelta(days=DAYS)).isoformat()


def prune(ledger: dict, now: float) -> None:
    """Days the library would no longer take are dropped; a pause ends with its day."""
    oldest = _oldest(now)
    for name in ("counts", "sent", "rejected"):
        ledger[name] = {k: v for k, v in ledger[name].items() if json.loads(k)[3] >= oldest}
    if ledger.get("paused") and ledger["paused"] != date.fromtimestamp(now).isoformat():
        ledger["paused"] = ""
        if ledger.get("error") == "refused":
            ledger["error"] = ""


# --- sending -----------------------------------------------------------------------------------------------------------

def row(key: str, uses: int) -> dict:
    skill, h, version, day, client, model, bot = json.loads(key)
    out = {"skill": skill, "contentHash": h}
    if version is not None:
        out["version"] = version
    out["date"] = day
    if bot:
        out["bot"] = bot
    out["client"] = client
    if model:
        out["model"] = model
    out["uses"] = min(int(uses), MAX_USES)
    return out


def due(ledger: dict, names=()) -> list:
    """[(key, row)] whose count is not what the library was last told (or turned away). A row with a bot goes only while
    that name is one of this computer's bots (`names`); otherwise it waits, kept (not moved to a row without a bot, which
    would count it twice where it was sent already; not deleted, so one roster that could not be read loses nothing)."""
    names, out = set(names or ()), []
    for k in sorted(ledger["counts"]):
        uses = min(len(ledger["counts"][k]), MAX_USES)
        if uses < 1 or ledger["sent"].get(k) == uses or ledger["rejected"].get(k) == uses:
            continue
        bot = json.loads(k)[6]
        if bot and bot not in names:
            continue
        out.append((k, row(k, uses)))
    return out


def payload(machine: str, rows: list) -> dict:
    """Everything one report carries: these three, and in each row only ROW_KEYS."""
    if not MACHINE_RE.match(str(machine)):
        raise ValueError("no code")
    return {"schema": SCHEMA, "machine": machine, "rows": [{k: r[k] for k in ROW_KEYS if k in r} for r in rows]}


def _int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _answer(ans, n: int):
    """(turned away, held back) row positions from the library's answer to n rows, or None when it cannot be read (then
    nothing counts as told, and the same counts go again next time: the library overwrites, it does not add)."""
    if not isinstance(ans, dict) or not _int(ans.get("accepted")) or not isinstance(ans.get("rejected", []), list):
        return None
    rejected = {x.get("index") for x in ans.get("rejected", []) if isinstance(x, dict) and _int(x.get("index")) and 0 <= x["index"] < n}
    held = set()
    if ans.get("status") == 429:
        got = ans.get("limited")
        held = {i for i in got if _int(i) and 0 <= i < n} if isinstance(got, list) and got else set(range(n))
    return rejected, held


def send(ask, ledger: dict, machine: str, now: float, still_on=None, names=()) -> None:
    """Tell the library the counts that changed, CHUNK rows a time. `ask(payload) -> answer` raises when it cannot be
    asked. The library's own words are never kept: only which rows it turned away."""
    today = date.fromtimestamp(now).isoformat()
    if ledger.get("paused") == today:
        return
    rows = due(ledger, names)
    for i in range(0, len(rows), CHUNK):
        part = rows[i:i + CHUNK]
        if still_on is not None and not still_on():
            return
        try:
            ans = ask(payload(machine, [r for _k, r in part]))
        except Exception as e:
            kind = str(getattr(e, "kind", "") or "")
            ledger["error"] = {"rpc": "refused", "auth": "auth", "protocol": "protocol"}.get(kind, "network")
            if kind == "rpc":
                ledger["paused"] = today                     # e.g. not taken there yet: once a day is enough
            return
        got = _answer(ans, len(part))
        if got is None:
            ledger["error"] = "protocol"
            return
        rejected, held = got
        for j, (k, r) in enumerate(part):
            if j in held:
                continue
            (ledger["rejected"] if j in rejected else ledger["sent"])[k] = r["uses"]
        ledger["sent_at"] = now
        if held:
            ledger["paused"] = today                         # the library's daily limit: the rest goes tomorrow
            break
    ledger["error"] = ""


# --- one pass ----------------------------------------------------------------------------------------------------------

def run(path, store, ask, roots, homes, library: str, now: float = None, still_on=None, bots_now=()) -> dict:
    """One pass: count what is new and, when `ask` is given, tell the library. Off, or turned on for another library (or
    none): nothing is read, and what is kept here goes. `bots_now`: the names of this computer's bots now (a noted name
    not among them is not sent). {"on": bool[, …summary()]}; {"on": None} when the key store could not be read."""
    now = time.time() if now is None else now
    c = consent(store)
    if c is None:
        return {"on": None}
    if not c:
        forget(path)
        return {"on": False}
    if not library or c["library"] != library:
        turn_off(store, path)                                # another library does not get what was meant for this one
        return {"on": False}
    def still():
        return (still_on is None or bool(still_on())) and consent(store) == c
    if not Path(path).exists():
        turn_off(store, path)                                # turning on writes it first: gone means removed, so it is off
        return {"on": False}
    ledger = load(path, c["machine"])
    prune(ledger, now)
    count(ledger, homes, roots, c["since"], now, bots=bots(path, bots_now))
    if ask is not None:
        send(ask, ledger, c["machine"], now, still, bots_now)
    if not still():
        forget(path)
        return {"on": False}
    save(path, ledger)
    return {"on": True, **summary(ledger, c, bots_now)}


def summary(ledger: dict, c: dict, names=()) -> dict:
    return {"since": c["since"], "machine": c["machine"], "waiting": len(due(ledger, names)), "sent_at": ledger.get("sent_at") or 0.0,
            "counted_at": ledger.get("counted_at") or 0.0, "error": ledger.get("error") or "", "paused": bool(ledger.get("paused"))}


def look(path, store, library: str, names=()) -> dict:
    """What the page shows, without reading any record: {"on", …summary(), "rows": what would be sent next}. Without
    the kept file it is off, and the key store is not asked (turning on writes the file first)."""
    if not Path(path).exists():
        return {"on": False}
    c = consent(store)
    if not c or not library or c["library"] != library:
        return {"on": False if c is not None else None}
    ledger = load(path, c["machine"])
    return {"on": True, **summary(ledger, c, names), "rows": [r for _k, r in due(ledger, names)][:CHUNK]}
