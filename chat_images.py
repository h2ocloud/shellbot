"""The pictures a person sent, as the chat view shows them (web/chat_images.js).

A turn carries only where its pictures are, never their bytes: the turn list is polled every few seconds and also
goes to paired phones. `extras` is called by agent_status for a Claude `user` record and a `queued_command`
attachment (and for a Codex `user_message`, or its UserMessage item from CLI 0.147 on) and adds
{"images": [{"n", "path"}], "ref"}; `n` is the picture's
index among that record's image blocks, `ref` the record's uuid. The page asks `chat_image` (api_chat) for one
picture at a time; it comes from the file named in the record while that still exists, else from the transcript,
which keeps the picture itself (base64) when the file is gone: the clipboard copies ShellBot saved are deleted
after an hour (api_desktop.save_image).

A leaf: stdlib only, so agent_status can import it.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections import OrderedDict

PREVIEW_IMG = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
               ".webp": "image/webp", ".bmp": "image/bmp"}
PREVIEW_MAX = 12 * 1024 * 1024
SCAN_MAX = 512 * 1024 * 1024        # how far back into a transcript one lookup reads
_SOURCE = re.compile(r"\[Image: source: ([^\]\n]+)\]")
_REF = re.compile(r"^[0-9A-Za-z._:+\-]{1,80}$")


# ── what a record holds ────────────────────────────────────────────────────
def image_blocks(content) -> list:
    """[[path, block], …]: the image blocks of a Claude message's content, in order. Claude Code writes a
    "[Image: source: <path>]" text block after the picture it belongs to (a message with several: the next
    picture that has no path yet); a message taken in mid-turn has none, and its path stays ""."""
    out = []
    for c in content if isinstance(content, list) else []:
        if not isinstance(c, dict):
            continue
        if c.get("type") == "image":
            out.append(["", c])
        elif c.get("type") == "text" and isinstance(c.get("text"), str):
            marks = _SOURCE.findall(c["text"])
            if marks and not _SOURCE.sub("", c["text"]).strip():          # a block of nothing but those marks
                for p in marks:
                    slot = next((s for s in out if not s[0]), None)
                    if slot:
                        slot[0] = p.strip()
    return out


_ABS = re.compile(r"^(?:/|~/|[A-Za-z]:[\\/])")


def codex_images(payload) -> list:
    """[[path, data URL], …] of a Codex `user_message`: its local files first, then the pictures it carries inline.
    Not checked against a real rollout (the only sample in the repo is a stand-in), so it answers only for a shape it
    knows whole: every `local_images` entry an absolute picture path and every `images` entry a data: URL. Anything
    else is [] (no thumbnails, the message as it was) rather than a guess that draws a broken picture."""
    p = payload if isinstance(payload, dict) else {}
    local, inline = p.get("local_images") or [], p.get("images") or []
    if not isinstance(local, list) or not isinstance(inline, list):
        return []
    if not all(isinstance(x, str) and _ABS.match(x.strip()) and os.path.splitext(x.strip())[1].lower() in PREVIEW_IMG for x in local):
        return []
    if not all(isinstance(x, str) and x.startswith("data:image/") for x in inline):
        return []
    return [[x.strip(), ""] for x in local] + [["", x] for x in inline]


def codex_item_images(item) -> list:
    """[[path, ""], …] of a Codex UserMessage item (CLI 0.147+: event_msg item_completed): its local_image entries in
    order. Only for a shape known whole, as codex_images: every entry text or a local_image whose path is an absolute
    picture path; anything else is []."""
    content = item.get("content") if isinstance(item, dict) else None
    if not isinstance(content, list):
        return []
    out = []
    for c in content:
        t = c.get("type") if isinstance(c, dict) else None
        if t == "text":
            continue
        path = c.get("path") if t == "local_image" else None
        if not (isinstance(path, str) and _ABS.match(path.strip()) and os.path.splitext(path.strip())[1].lower() in PREVIEW_IMG):
            return []
        out.append([path.strip(), ""])
    return out


def _codex_pics(o: dict) -> list:
    """The pictures of a Codex record that is the person's message (either shape), or None for any other record."""
    p = o.get("payload") if isinstance(o.get("payload"), dict) else {}
    if o.get("type") != "event_msg":
        return None
    if p.get("type") == "user_message":
        return codex_images(p)
    if p.get("type") == "item_completed" and isinstance(p.get("item"), dict) and p["item"].get("type") == "UserMessage":
        return codex_item_images(p["item"])
    return None


def _ref_of(o: dict) -> str:
    return str(o.get("uuid") or ("ts:" + o["timestamp"] if isinstance(o.get("timestamp"), str) else ""))


def extras(o: dict, content) -> dict:
    """{"images", "ref"} for a Claude record whose message holds pictures, else {} (a text-only turn stays as it was)."""
    blocks = image_blocks(content)
    if not blocks:
        return {}
    out = {"images": [{"n": k, "path": b[0]} for k, b in enumerate(blocks)]}
    if _ref_of(o):
        out["ref"] = _ref_of(o)
    return out


def codex_extras(o: dict, payload) -> dict:
    """The same for a Codex `user_message` record or UserMessage item. It has no uuid: its timestamp names it
    ("ts:<timestamp>")."""
    pics = _codex_pics({"type": "event_msg", "payload": payload}) or []
    if not pics:
        return {}
    out = {"images": [{"n": k, "path": b[0]} for k, b in enumerate(pics)]}
    if isinstance(o.get("timestamp"), str):
        out["ref"] = "ts:" + o["timestamp"]
    return out


# ── finding one in the transcript ─────────────────────────────────────────
def _lines_backwards(path: str, chunk: int = 4 << 20):
    """The file's lines, last first, reading `chunk` bytes at a time and no more than SCAN_MAX in all."""
    with open(path, "rb") as f:
        pos = f.seek(0, 2)
        tail, scanned = b"", 0
        while pos > 0 and scanned < SCAN_MAX:
            step = min(chunk, pos)
            pos -= step
            scanned += step
            f.seek(pos)
            parts = (f.read(step) + tail).split(b"\n")
            tail, lines = (parts[0], parts[1:]) if pos > 0 else (b"", parts)
            for ln in reversed(lines):
                if ln.strip():
                    yield ln


def _decode(rec: dict) -> dict:
    """{"mime", "b64"} out of an image block (base64 source) or a data: URL; {} for a picture kept by address only."""
    src = rec.get("source") if isinstance(rec.get("source"), dict) else {}
    if src.get("type") == "base64" and isinstance(src.get("data"), str):
        return {"mime": str(src.get("media_type") or "image/png"), "b64": src["data"]}
    url = rec.get("url")
    m = re.match(r"^data:(image/[\w.+\-]+);base64,(.*)$", url, re.S) if isinstance(url, str) else None
    return {"mime": m.group(1), "b64": m.group(2)} if m else {}


COPY_LOOKBACK = 400                 # lines read back from a UserMessage for the picture Codex sent the model
_IMG_PATH = re.compile(r'path="([^"]+)"')


def _codex_copy(lines, path: str, turn_id) -> str:
    """The data: URL Codex sent the model for the picture at `path`: in the same turn's user message (response_item,
    role user, written just before the UserMessage) as an input_image after the text `<image … path="<path>">`.
    Matched by that path, not by place: the turn's AGENTS.md message shares its turn id, a turn can hold two messages,
    and a picture the model opened itself is not one the person sent. '' when not found within COPY_LOOKBACK lines
    or before the turn's start."""
    for k, ln in enumerate(lines):
        if k >= COPY_LOOKBACK or b'"task_started"' in ln:
            return ""
        if b'"input_image"' not in ln:
            continue
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        p = o.get("payload") if isinstance(o, dict) and isinstance(o.get("payload"), dict) else {}
        if o.get("type") != "response_item" or p.get("type") != "message" or p.get("role") != "user":
            continue
        tid = (p.get("internal_chat_message_metadata_passthrough") or {}).get("turn_id") \
            if isinstance(p.get("internal_chat_message_metadata_passthrough"), dict) else None
        if tid and turn_id and tid != turn_id:
            continue
        content = p.get("content") if isinstance(p.get("content"), list) else []
        for i, c in enumerate(content):
            if not (isinstance(c, dict) and c.get("type") == "input_image" and i > 0 and isinstance(content[i - 1], dict)):
                continue
            m = _IMG_PATH.search(str(content[i - 1].get("text") or ""))
            url = c.get("image_url")
            if m and m.group(1) == path and isinstance(url, str) and url.startswith("data:image/"):
                return url
    return ""


def find(transcript: str, kind: str, ref: str, n: int):
    """{"path", "mime", "b64"} for picture `n` of the record `ref` in the transcript (`kind`: "claude" or
    "codex"); None when there is no such record or picture. Searched from the end: what the person just sent is there."""
    if not _REF.match(str(ref or "")) or not isinstance(n, int) or n < 0:
        return None
    want = (ref[3:] if ref.startswith("ts:") else ref).encode()       # a timestamp ref is the timestamp itself in the line
    lines = _lines_backwards(transcript)
    for ln in lines:
        if want not in ln:                   # parentUuid / source_uuid mention it too: a line is checked, not trusted
            continue
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        if kind == "codex":
            pics = _codex_pics(o)
            if pics is None or "ts:" + str(o.get("timestamp")) != ref:
                continue
            if n >= len(pics):
                return None
            url = pics[n][1]
            if not url and pics[n][0] and o["payload"].get("type") == "item_completed":     # the copy the model got
                url = _codex_copy(lines, pics[n][0], o["payload"].get("turn_id"))
            return {"path": pics[n][0], **_decode({"url": url})}
        t = o.get("type")
        if _ref_of(o) != ref or t not in ("user", "attachment"):
            continue
        if t == "user":
            content = (o.get("message") or {}).get("content") if isinstance(o.get("message"), dict) else None
        else:
            content = (o.get("attachment") or {}).get("prompt") if isinstance(o.get("attachment"), dict) else None
        blocks = image_blocks(content)
        if n >= len(blocks):
            return None
        return {"path": blocks[n][0], **_decode(blocks[n][1])}
    return None


class Lru:
    """The pictures read out of transcripts, newest use last: at most `items` of them and `size` characters of
    base64 in all (a screenshot is megabytes). Keyed by transcript, ref and n: a record never changes."""

    def __init__(self, items: int = 40, size: int = 96 * 1024 * 1024):
        self.items, self.size = items, size
        self._d, self._n, self._lock = OrderedDict(), 0, threading.Lock()

    def get(self, key):
        with self._lock:
            if key in self._d:
                self._d.move_to_end(key)
                return self._d[key]
        return None

    def put(self, key, rec: dict):
        with self._lock:
            old = self._d.pop(key, None)
            if old:
                self._n -= len(old.get("b64", ""))
            self._d[key] = rec
            self._n += len(rec.get("b64", ""))
            while self._d and (len(self._d) > self.items or self._n > self.size):
                _, gone = self._d.popitem(last=False)
                self._n -= len(gone.get("b64", ""))


CACHE = Lru()


def record(transcript: str, kind: str, ref: str, n: int):
    """`find`, kept: the second look at a picture does not read the transcript again."""
    key = (transcript, kind, ref, n)
    hit = CACHE.get(key)
    if hit is None:
        hit = find(transcript, kind, ref, n)
        if hit is not None:
            CACHE.put(key, hit)
    return hit


def picture(transcript: str, kind: str, ref: str, n: int, limit: int = PREVIEW_MAX) -> dict:
    """{"success": True, "data": data: URL, "path": the file if it is still there, else ""}, or
    {"success": False, "code": "missing" | "too_large"}. The file named in the record is preferred (it is what
    the person sees in Finder); the transcript's own copy answers when it is gone."""
    rec = record(transcript, kind, ref, n)
    if not rec:
        return {"success": False, "code": "missing"}
    src = os.path.expanduser(rec.get("path") or "")
    mime = PREVIEW_IMG.get(os.path.splitext(src)[1].lower())
    try:
        if src and mime and os.path.isfile(src):
            if os.path.getsize(src) > limit:
                return {"success": False, "code": "too_large", "path": src}
            with open(src, "rb") as f:
                return {"success": True, "path": src, "data": f"data:{mime};base64," + base64.b64encode(f.read()).decode("ascii")}
    except OSError:
        pass                                  # unreadable now: the transcript's copy still answers
    b64 = rec.get("b64") or ""
    if not b64:
        return {"success": False, "code": "missing"}
    if len(b64) * 3 // 4 > limit:
        return {"success": False, "code": "too_large"}
    return {"success": True, "path": "", "data": f"data:{rec.get('mime') or 'image/png'};base64,{b64}"}


# ── a picture for another device (POST /link/chat, action "image") ────────
# Stricter than `picture`: the phone names a picture only by record and index (never a path), the transcript's own
# copy is preferred and disk is read only for a record that has none (Codex keeps a pasted picture as a file path),
# and then only a real picture file (its first bytes, not its name) whose real path, links resolved, is in `roots`.
# The answer never carries a path.
LINK_MAX = 8 * 1024 * 1024
_MAGIC = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF87a", "image/gif"),
          (b"GIF89a", "image/gif"), (b"BM", "image/bmp"))


def sniff(head: bytes):
    """The picture type its first bytes say, or None."""
    for sig, mime in _MAGIC:
        if head.startswith(sig):
            return mime
    return "image/webp" if head[:4] == b"RIFF" and head[8:12] == b"WEBP" else None


def inside(real: str, roots) -> bool:
    """Is `real` (a resolved path) one of `roots` or under one (each resolved too)?"""
    for r in roots:
        r = os.path.realpath(r)
        if real == r or real.startswith(r.rstrip(os.sep) + os.sep):
            return True
    return False


# A phone asks for a picture smaller (args.max_edge, v0.69.1): through the relay the answer is base64 twice over
# and its body stops at 8 MB, so a picture of about 4.4 MB came back 413. The Mac shrinks it with sips (built in)
# to a JPEG whose longest side is max_edge; a picture already that small, another system, or a sips that fails
# answer the picture as it is. A picture to be shrunk may be read up to SHRINK_SRC_MAX.
SHRINK_SRC_MAX = 24 * 1024 * 1024
EDGE_MIN, EDGE_MAX = 64, 8192
_DIM = re.compile(r"pixel(Width|Height): (\d+)")


def edge_of(v) -> int:
    """The longest side asked for, held to EDGE_MIN..EDGE_MAX; 0 for none or one that is no number."""
    if isinstance(v, bool) or v is None or v == "":
        return 0
    try:
        v = int(v)
    except (TypeError, ValueError):
        return 0
    return min(max(v, EDGE_MIN), EDGE_MAX) if v > 0 else 0


def can_shrink() -> bool:
    return sys.platform == "darwin" and bool(shutil.which("sips"))


def shrink(raw: bytes, edge: int):
    """`raw` as a JPEG whose longest side is `edge`, or None: it already fits (sips -Z would enlarge it), this is
    not a Mac, or sips could not read or write it. Works in a private temp folder it removes."""
    if not edge or not can_shrink():
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="sf-shrink-") as d:
            src, out = os.path.join(d, "in"), os.path.join(d, "out.jpg")
            with open(src, "wb") as f:
                f.write(raw)
            r = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", src],
                               capture_output=True, text=True, timeout=15)
            dims = dict(_DIM.findall(r.stdout or ""))
            if len(dims) != 2 or max(int(dims["Width"]), int(dims["Height"])) <= edge:
                return None
            r = subprocess.run(["sips", "-Z", str(edge), "-s", "format", "jpeg", "-s", "formatOptions", "80", src,
                                "--out", out], capture_output=True, timeout=30)
            if r.returncode != 0 or not os.path.isfile(out):
                return None
            with open(out, "rb") as f:
                small = f.read()
            return small if sniff(small[:16]) == "image/jpeg" else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _served(raw: bytes, mime: str, edge: int, limit: int) -> dict:
    """The answer for a picture's bytes: shrunk when `edge` asks for it and it is bigger, then held to `limit`."""
    out = {"success": True, "mime": mime}
    if edge:
        small = shrink(raw, edge)
        out.update(resized=small is not None, original_bytes=len(raw))
        if small is not None:
            raw, out["mime"] = small, "image/jpeg"
    if len(raw) > limit:
        return {"success": False, "code": "too_large"}
    out["data"] = f"data:{out['mime']};base64," + base64.b64encode(raw).decode("ascii")
    return out


def shared(transcript: str, kind: str, ref: str, n, roots=(), limit: int = LINK_MAX, max_edge=None) -> dict:
    """{"success": True, "mime", "data": data: URL[, "resized", "original_bytes" when max_edge is given]} or
    {"success": False, "code": "missing" | "too_large" | "not_image" | "outside"}."""
    edge = edge_of(max_edge)
    cap = max(limit, SHRINK_SRC_MAX) if edge and can_shrink() else limit      # what may be read: it is shrunk after
    if isinstance(n, bool) or not isinstance(n, int):
        try:
            n = int(n)
        except (TypeError, ValueError):
            return {"success": False, "code": "missing"}
    rec = record(transcript, kind, str(ref or ""), n)
    if not rec:
        return {"success": False, "code": "missing"}
    b64 = rec.get("b64") or ""
    if b64:
        if len(b64) * 3 // 4 > cap:
            return {"success": False, "code": "too_large"}
        try:
            raw = base64.b64decode(b64, validate=False)
        except (ValueError, TypeError):
            return {"success": False, "code": "not_image"}
        mime = sniff(raw[:16])
        if not mime or (rec.get("mime") or mime) not in PREVIEW_IMG.values():
            return {"success": False, "code": "not_image"}
        return _served(raw, mime, edge, limit)
    src = os.path.expanduser(rec.get("path") or "")
    if not src:
        return {"success": False, "code": "missing"}
    try:
        real = os.path.realpath(src)
        if not inside(real, roots):
            return {"success": False, "code": "outside"}
        if os.path.splitext(real)[1].lower() not in PREVIEW_IMG or not os.path.isfile(real):
            return {"success": False, "code": "missing" if not os.path.exists(real) else "not_image"}
        if os.path.getsize(real) > cap:
            return {"success": False, "code": "too_large"}
        with open(real, "rb") as f:
            raw = f.read(cap + 1)
    except OSError:
        return {"success": False, "code": "missing"}
    mime = sniff(raw[:16])
    if not mime or len(raw) > cap:
        return {"success": False, "code": "not_image" if not mime else "too_large"}
    return _served(raw, mime, edge, limit)
