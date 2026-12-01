#!/usr/bin/env python3
"""A picture the person sent, for a paired device: POST /link/chat {"action": "image", "args": {"ref", "n"}}.

The phone's conversation turns carry each picture as {"ref", "images": [{"n", "path"}]}; it asks for one by ref and
n, never by path. Checks (chat_images.shared, api_chat._chat_image_shared / _chat_remote):
  - the transcript's own copy is served and disk is not read for it, even when the record names a file (that name
    is text anyone typing into the tab can write: a ".png" link to a key must not leak)
  - a record with no copy (Codex keeps a pasted picture as a path) is read from disk only inside the allowed folders,
    links resolved first, only when its first bytes are a picture, at most the cap
  - a ref from another transcript, a negative or huge n, a ref that is not one: missing; the answer has no path
  - the "image" action never reaches chat_image (which also serves a file by its path); other tabs, kinds: refused
  - max_edge (v0.69.1): on a Mac a bigger picture comes back as a JPEG that size (resized, original_bytes), a
    smaller one as it is; it may be read past the cap only to be shrunk under it
Temp files only. Run: .venv/bin/python tests_link_chat_image.py
"""
import base64
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-link-image-"))
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")

import agent_status as A  # noqa: E402
import api_chat  # noqa: E402
import chat_images as CI  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
PNG_B64 = base64.b64encode(PNG).decode()
TS = "2026-12-01T03:10:00.000Z"
ROOT = TMP / "allowed"
ROOT.mkdir()
AWAY = TMP / "elsewhere"
AWAY.mkdir()


def img(data=PNG_B64, mime="image/png"):
    return {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}


def user(uuid, content):
    return {"type": "user", "uuid": uuid, "timestamp": TS, "message": {"role": "user", "content": content}}


def src(p):
    return {"type": "text", "text": f"[Image: source: {p}]"}


def transcript(name, *recs):
    p = TMP / name
    p.write_text("".join(json.dumps(r) + "\n" for r in recs))
    return str(p)


(AWAY / "secret.png").write_bytes(b"-----BEGIN DEMO KEY-----\nnot a picture\n")
(AWAY / "real.png").write_bytes(PNG)
tr = transcript("t1.jsonl",
                user("u-1", [img(), src(AWAY / "secret.png"), {"type": "text", "text": "看這張"}]),
                user("u-2", [img(base64.b64encode(b"<svg onload=x>").decode(), "image/svg+xml")]),
                user("u-3", [img(base64.b64encode(b"-----BEGIN DEMO KEY-----").decode())]))

print("1. the transcript's own copy")
r = CI.shared(tr, "claude", "u-1", 0, [str(ROOT)])
check("served from the transcript's copy (a PNG), never from the file the record names",
      r.get("success") and r.get("data") == "data:image/png;base64," + PNG_B64 and r.get("mime") == "image/png", r)
check("…the answer carries no path", "path" not in r and str(AWAY) not in json.dumps(r), r)
check("a copy that is not a picture (svg text) is refused", CI.shared(tr, "claude", "u-2", 0, [str(ROOT)]) == {"success": False, "code": "not_image"})
check("a copy whose bytes are not a picture, whatever its type says, is refused",
      CI.shared(tr, "claude", "u-3", 0, [str(ROOT)]) == {"success": False, "code": "not_image"})
check("bigger than the cap: too_large", CI.shared(tr, "claude", "u-1", 0, [str(ROOT)], limit=10)["code"] == "too_large")

print("2. what can be asked for")
other = transcript("t2.jsonl", user("u-9", [img()]))
check("a ref from another tab's transcript: missing", CI.shared(tr, "claude", "u-9", 0, [str(ROOT)])["code"] == "missing")
check("…and that one is there in its own", CI.shared(other, "claude", "u-9", 0, [str(ROOT)])["success"])
check("a negative n: missing (not counted from the end)", CI.shared(tr, "claude", "u-1", -1, [str(ROOT)])["code"] == "missing")
check("a huge n, an n that is no number, a ref that is not one: missing",
      all(CI.shared(tr, "claude", ref, n, [str(ROOT)])["code"] == "missing"
          for ref, n in (("u-1", 10 ** 9), ("u-1", "x"), ("../u-1", 0), ("", 0), ("u-1", None))))

print("3. a record with no copy (Codex: a path only)")
(ROOT / "cx.png").write_bytes(PNG)
(ROOT / "fake.png").write_bytes(b"hello, this is text")
(ROOT / "big.png").write_bytes(PNG + b"\0" * 4096)


def codex(*paths):
    return transcript("cx.jsonl", {"type": "session_meta", "payload": {}},
                      {"type": "event_msg", "timestamp": TS,
                       "payload": {"type": "user_message", "message": "[Image #1]示範", "local_images": [str(p) for p in paths]}})


cx = codex(ROOT / "cx.png", AWAY / "real.png", ROOT / "fake.png", ROOT / "big.png", ROOT / "gone.png")
CI.CACHE = CI.Lru()
r = CI.shared(cx, "codex", "ts:" + TS, 0, [str(ROOT)])
check("a picture file inside the allowed folders is served, without its path",
      r.get("success") and r["data"].endswith(PNG_B64) and "path" not in r, r)
check("a picture file outside them is refused (outside), though it is a real picture",
      CI.shared(cx, "codex", "ts:" + TS, 1, [str(ROOT)]) == {"success": False, "code": "outside"})
check("a .png that is text is refused (not_image)", CI.shared(cx, "codex", "ts:" + TS, 2, [str(ROOT)])["code"] == "not_image")
check("a file over the cap is refused (too_large)", CI.shared(cx, "codex", "ts:" + TS, 3, [str(ROOT)], limit=1000)["code"] == "too_large")
check("a file that is gone: missing", CI.shared(cx, "codex", "ts:" + TS, 4, [str(ROOT)])["code"] == "missing")
try:
    os.symlink(AWAY / "secret.png", ROOT / "link.png")
    linked = True
except (OSError, NotImplementedError):          # Windows without the privilege to make links
    linked = False
if linked:
    CI.CACHE = CI.Lru()
    lk = codex(ROOT / "link.png")
    check("a link inside the allowed folder to a file outside it: refused (resolved first)",
          CI.shared(lk, "codex", "ts:" + TS, 0, [str(ROOT)]) == {"success": False, "code": "outside"})
    os.symlink(AWAY, ROOT / "away")
    CI.CACHE = CI.Lru()
    ld = codex(ROOT / "away" / "real.png")
    check("…and a picture reached through a linked folder: refused too",
          CI.shared(ld, "codex", "ts:" + TS, 0, [str(ROOT)])["code"] == "outside")
else:
    print("  (links cannot be made here: skipped)")
check("a folder whose name only starts like an allowed one is not inside it",
      not CI.inside(os.path.realpath(TMP / "allowed-not"), [str(ROOT)])
      and CI.inside(os.path.join(os.path.realpath(ROOT), "a.png"), [str(ROOT)]))

print("4. the chat action")


class Sess:
    cmd = "claude"


class Host(api_chat.ChatApiMixin):
    sessions = {"s1": Sess(), "s2": type("S", (), {"cmd": "opencode"})()}
    served = []

    def _worker_ctx(self, sid, s):
        return {"cmd": s.cmd, "config_dir": "/demo/profile"}

    def chat_image(self, *a):                       # the desktop's own (serves a file by its path): never for a peer
        self.served.append(a)
        return json.dumps({"success": True, "path": "/demo/should-not"})


A.resolve_transcript = lambda worker: tr if worker.get("config_dir") == "/demo/profile" else None
h = Host()
r = h._chat_remote({"sid": "s1", "action": "image", "args": {"ref": "u-1", "n": 0}})
check("POST /link/chat action image answers the transcript's copy", r.get("success") and r["data"].endswith(PNG_B64), r)
check("…through the shared lookup, never chat_image", h.served == [], h.served)
check("another tab: no_tab; a kind without a transcript: unsupported",
      h._chat_remote({"sid": "nope", "action": "image", "args": {"ref": "u-1", "n": 0}})["code"] == "no_tab"
      and h._chat_remote({"sid": "s2", "action": "image", "args": {"ref": "u-1", "n": 0}})["code"] == "unsupported")
check("an action it does not know is still refused", h._chat_remote({"sid": "s1", "action": "reveal", "args": {}})["code"] == "unknown_action")
A.resolve_transcript = lambda worker: str(TMP / "rotated-away" / "gone.jsonl")
gone = h._chat_remote({"sid": "s1", "action": "image", "args": {"ref": "u-1", "n": 0}})
check("a transcript that vanished: a plain error, with no path of this computer in it", gone == {"success": False, "code": "error"}
      and str(TMP) not in json.dumps(gone), gone)
A.resolve_transcript = lambda worker: tr if worker.get("config_dir") == "/demo/profile" else None
check("ref and n are the only arguments read (a path given is ignored)",
      h._chat_remote({"sid": "s1", "action": "image", "args": {"ref": "u-1", "n": 0, "path": str(AWAY / "real.png")}})["data"].endswith(PNG_B64))

print("4b. Codex CLI 0.147+ (a UserMessage item; the picture's copy is in the turn's user message before it)")
T2 = "2026-12-01T03:20:00.000Z"
DEMO = "/demo/codex-paste/one.png"                 # a file that is not there: only the copy can answer


def cx_turn(path=DEMO, copy_path=DEMO, turn="demo-turn", copy_turn="demo-turn", extra_before=(), mid=()):
    tag = {"type": "input_text", "text": f'<image name=[Image #1] path="{copy_path}">'}
    rmsg = {"type": "response_item", "timestamp": T2, "payload": {
        "type": "message", "role": "user", "content": [tag, {"type": "input_image", "image_url": "data:image/png;base64," + PNG_B64},
                                                      {"type": "input_text", "text": "</image>"}, {"type": "input_text", "text": "[Image #1] 示範"}],
        "internal_chat_message_metadata_passthrough": {"turn_id": copy_turn}}}
    um = {"type": "event_msg", "timestamp": T2, "payload": {"type": "item_completed", "turn_id": turn, "item": {
        "type": "UserMessage", "id": "demo-item", "content": [{"type": "local_image", "path": path}, {"type": "text", "text": "[Image #1] 示範"}]}}}
    start = {"type": "event_msg", "timestamp": T2, "payload": {"type": "task_started", "turn_id": turn}}
    return transcript("cx2.jsonl", {"type": "session_meta", "payload": {}}, *extra_before, start, rmsg, *mid, um)


CI.CACHE = CI.Lru()
r = CI.shared(cx_turn(), "codex", "ts:" + T2, 0, [str(ROOT)])
check("the picture comes from the copy Codex sent the model, though its file is gone (no disk read)",
      r.get("success") and r.get("data") == "data:image/png;base64," + PNG_B64 and "path" not in r, r)
CI.CACHE = CI.Lru()
check("…the desktop's own view gets it too, with the file's name kept",
      CI.picture(cx_turn(), "codex", "ts:" + T2, 0)["data"].endswith(PNG_B64))
CI.CACHE = CI.Lru()
check("a copy for another path is not this picture: the file rule decides (here: outside)",
      CI.shared(cx_turn(copy_path="/demo/codex-paste/other.png"), "codex", "ts:" + T2, 0, [str(ROOT)]) == {"success": False, "code": "outside"})
CI.CACHE = CI.Lru()
check("a copy from another turn is not used",
      CI.shared(cx_turn(copy_turn="demo-other-turn"), "codex", "ts:" + T2, 0, [str(ROOT)])["code"] == "outside")
CI.CACHE = CI.Lru()
far = [{"type": "event_msg", "timestamp": T2, "payload": {"type": "token_count"}}] * (CI.COPY_LOOKBACK + 5)
check("the copy is looked for only so far back (bounded read)",
      CI.shared(cx_turn(mid=far), "codex", "ts:" + T2, 0, [str(ROOT)])["code"] == "outside")
CI.CACHE = CI.Lru()
(ROOT / "cx-new.png").write_bytes(PNG)
check("no copy at all: a file inside the allowed folders is still served",
      CI.shared(cx_turn(path=str(ROOT / "cx-new.png"), copy_path="/demo/none.png"), "codex", "ts:" + T2, 0, [str(ROOT)]).get("success"))
CI.CACHE = CI.Lru()

print("5. a smaller copy (max_edge)")
import struct  # noqa: E402
import zlib  # noqa: E402


def make_png(w, h, noise=False):
    """A w×h RGB PNG: flat grey, or noise (does not compress: a big file)."""
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    row = lambda: b"\0" + (os.urandom(w * 3) if noise else b"\x80" * (w * 3))
    body = zlib.compress(b"".join(row() for _ in range(h)), 1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", body) + chunk(b"IEND", b"")


def jpeg_size(b):
    """(width, height) from a JPEG's SOF marker."""
    i = 2
    while i < len(b) - 9:
        if b[i] != 0xFF:
            i += 1
            continue
        m = b[i + 1]
        if m in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return w, h
        i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    return None


WIDE = make_png(2400, 600)
CI.CACHE = CI.Lru()
tw = transcript("t5.jsonl", user("u-5", [img(base64.b64encode(WIDE).decode())]), user("u-6", [img()]))
r = CI.shared(tw, "claude", "u-5", 0, [str(ROOT)], max_edge=800)
if CI.can_shrink():
    got = base64.b64decode(r.get("data", ",").split(",", 1)[1]) if r.get("success") else b""
    check("a picture bigger than max_edge comes back as a JPEG whose longest side is max_edge",
          r.get("resized") is True and r.get("mime") == "image/jpeg" and r["data"].startswith("data:image/jpeg;base64,")
          and jpeg_size(got) == (800, 200), {k: v for k, v in r.items() if k != "data"})
    check("…and says how big the original was", r.get("original_bytes") == len(WIDE), r.get("original_bytes"))
else:
    check("not a Mac: the picture as it is, resized false", r.get("resized") is False and r.get("mime") == "image/png", r)
r = CI.shared(tw, "claude", "u-6", 0, [str(ROOT)], max_edge=800)
check("a picture already that small is not enlarged: as it is, resized false",
      r.get("resized") is False and r.get("data") == "data:image/png;base64," + PNG_B64 and r.get("original_bytes") == len(PNG), r)
check("no max_edge: the answer is as before (no resized, no original_bytes)",
      set(CI.shared(tw, "claude", "u-6", 0, [str(ROOT)])) == {"success", "mime", "data"})
check("a max_edge that is no number or not above 0 is ignored; a tiny one is held to the minimum",
      all(CI.edge_of(v) == 0 for v in ("x", None, "", 0, -5, True, [1])) and CI.edge_of(1) == CI.EDGE_MIN
      and CI.edge_of(10 ** 9) == CI.EDGE_MAX and CI.edge_of("640") == 640)
if CI.can_shrink():
    BIG = make_png(1800, 1800, noise=True)                 # over the 8 MB cap: served only because it is shrunk
    (ROOT / "huge.png").write_bytes(BIG)
    CI.CACHE = CI.Lru()
    hx = codex(ROOT / "huge.png")
    check("a picture over the cap: still too_large without max_edge", CI.shared(hx, "codex", "ts:" + TS, 0, [str(ROOT)])["code"] == "too_large")
    r = CI.shared(hx, "codex", "ts:" + TS, 0, [str(ROOT)], max_edge=1024)
    check("…but served shrunk under the cap when max_edge asks", r.get("success") and r.get("resized") is True
          and r.get("original_bytes") == len(BIG) and len(r["data"]) * 3 // 4 < CI.LINK_MAX, {k: v for k, v in r.items() if k != "data"})
    real_shrink = CI.shrink
    CI.shrink = lambda raw, edge: None                     # sips could not do it
    check("…and when sips fails, the cap still holds (too_large, not a huge answer)",
          CI.shared(hx, "codex", "ts:" + TS, 0, [str(ROOT)], max_edge=1024) == {"success": False, "code": "too_large"})
    r = CI.shared(tw, "claude", "u-5", 0, [str(ROOT)], max_edge=800)
    check("…a picture under the cap is then served as it is (resized false)", r.get("resized") is False and r.get("mime") == "image/png", r.get("mime"))
    CI.shrink = real_shrink
    check("bytes that are not a picture: no JPEG (None), nothing left behind",
          CI.shrink(b"-----BEGIN DEMO KEY-----", 100) is None)
r = h._chat_remote({"sid": "s1", "action": "image", "args": {"ref": "u-1", "n": 0, "max_edge": 64}})
check("the chat action passes max_edge on (a 1×1 picture: as it is)", r.get("success") and r.get("resized") is False, r)

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
