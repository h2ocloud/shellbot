#!/usr/bin/env python3
"""The pictures a person sends, on the server's side (chat_images.py, agent_status, api_chat.chat_image).

Asked for: the chat view shows a pasted picture as a thumbnail and opens it full size. The turn says where the
pictures are, never their bytes; the page asks for one at a time.
  - a Claude `user` record with a picture and its "[Image: source: …]" block, and a `queued_command` (no path at all):
    `images: [{n, path}]` and `ref` (the record's uuid); several pictures pair their paths in order; text only is as before
  - no base64 anywhere in a turn
  - chat_image: the file while it is there (with its path), else the transcript's own copy (the clipboard copies are
    deleted after an hour), "missing", the size cap, a tab found through _worker_ctx, only Claude and Codex
  - the transcript is read from its end; a ref that is only mentioned (parentUuid) is not the record; a small cache
  - Codex's user_message: its local files and inline pictures, named by its timestamp
Temp files only; no real transcript. Run: .venv/bin/python tests_chat_images.py
"""
import base64
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-chat-images-"))
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")

import agent_status as A  # noqa: E402
import api_chat  # noqa: E402
import api_remote  # noqa: E402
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
OTHER_B64 = base64.b64encode(PNG + b"\0\0").decode()
TS = "2026-11-30T03:10:00.000Z"


def img(data=PNG_B64):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}


def user(uuid, content, ts=TS):
    return {"type": "user", "uuid": uuid, "timestamp": ts, "message": {"role": "user", "content": content}}


def queued(uuid, blocks, ts=TS):
    return {"type": "attachment", "uuid": uuid, "timestamp": ts,
            "attachment": {"type": "queued_command", "prompt": blocks, "source_uuid": "x", "origin": {"kind": "human"}}}


def src(p):
    return {"type": "text", "text": f"[Image: source: {p}]"}


print("1. what a turn says about its pictures")
one = A._norm_claude(user("u-1", [{"type": "text", "text": "[Image #206]看一下這個"}, img(), src("/demo/clip_a.png")]))
check("a pasted picture: images with its path, and the record's uuid as ref",
      one["images"] == [{"n": 0, "path": "/demo/clip_a.png"}] and one["ref"] == "u-1", one)
check("…its text is as it was (Telegram, the phone and the queue match on it)",
      one["text"] == "[Image #206]看一下這個 [Image: source: /demo/clip_a.png]", one["text"])
mid = A._norm_claude(queued("u-2", [{"type": "text", "text": "[Image #207]中途送進去的"}, img()]))
check("a message taken in mid-turn has no path: images with '' and its ref",
      mid["images"] == [{"n": 0, "path": ""}] and mid["ref"] == "u-2" and mid["text"] == "[Image #207]中途送進去的", mid)
two = A._norm_claude(user("u-3", [{"type": "text", "text": "[Image #1][Image #2]兩張"}, img(), src("/demo/a.png"), img(OTHER_B64), src("/demo/b.png")]))
check("several pictures: each takes the path that follows it", two["images"] == [{"n": 0, "path": "/demo/a.png"}, {"n": 1, "path": "/demo/b.png"}], two)
two = A._norm_claude(user("u-4", [{"type": "text", "text": "[Image #1][Image #2]"}, img(), img(OTHER_B64), src("/demo/a.png"), src("/demo/b.png")]))
check("…paths that come after all the pictures pair in order too", [x["path"] for x in two["images"]] == ["/demo/a.png", "/demo/b.png"], two)
two = A._norm_claude(user("u-5", [img(), img(OTHER_B64), {"type": "text", "text": "[Image: source: /demo/a.png]\n[Image: source: /demo/b.png]"}]))
check("…and two marks in one block", [x["path"] for x in two["images"]] == ["/demo/a.png", "/demo/b.png"], two)
only = A._norm_claude(user("u-6", [img(), src("/demo/a.png")]))
check("a picture alone is still a turn (no words)", only and only["text"] == "[Image: source: /demo/a.png]" and len(only["images"]) == 1, only)
plain = A._norm_claude(user("u-7", "示範：一般的訊息"))
check("text only: exactly as before (no images, no ref)", plain == {"kind": "user_msg", "ts": A._parse_iso(TS), "text": "示範：一般的訊息"}, plain)
plain = A._norm_claude(user("u-8", [{"type": "text", "text": "只有字"}]))
check("…a block list of text too", "images" not in plain and "ref" not in plain, plain)
check("…and a queued one", A._norm_claude(queued("u-9", "只有字")) == {"kind": "user_msg", "ts": A._parse_iso(TS), "text": "只有字"})
nouuid = A._norm_claude({"type": "user", "timestamp": TS, "message": {"content": [{"type": "text", "text": "[Image #1]x"}, img()]}})
check("a record without a uuid is named by its timestamp", nouuid["ref"] == "ts:" + TS, nouuid)
check("a picture's text alone, as its own record, is untouched", A._norm_claude(user("u-10", "[Image: source: /demo/a.png]"))["text"] == "[Image: source: /demo/a.png]")
check("the turn list carries no picture bytes",
      all(PNG_B64 not in json.dumps(x) and "base64" not in json.dumps(x) for x in (one, mid, two, only)))
check("a tool result with a picture is no message", A._norm_claude(user("u-11", [{"type": "tool_result", "content": [img()]}]))["kind"] == "tool_result")

print("2. a transcript's turns (the view's own reader)")
tr = TMP / "claude.jsonl"
lines = [json.dumps({"type": "summary", "uuid": "s0"}),
         json.dumps(user("u-100", [{"type": "text", "text": "[Image #1]第一張"}, img(), src(str(TMP / "clip_100.png"))])),
         json.dumps({"type": "assistant", "uuid": "a-1", "parentUuid": "u-100", "timestamp": TS,
                     "message": {"content": [{"type": "text", "text": "看到了"}], "stop_reason": "end_turn"}}),
         json.dumps(queued("u-101", [{"type": "text", "text": "[Image #2]再一張"}, img(OTHER_B64)])),
         json.dumps({"type": "assistant", "uuid": "a-2", "parentUuid": "u-101", "timestamp": TS, "message": {"content": [{"type": "text", "text": "ok"}]}})]
tr.write_text("\n".join(lines) + "\n")
fmt, turns, err = api_remote.conversation_turns(str(tr), 50)
users = [t for t in turns if t["kind"] == "user_msg"]
check("conversation_turns: both pictures' turns carry images and ref",
      fmt == "claude" and [u.get("ref") for u in users] == ["u-100", "u-101"] and users[1]["images"] == [{"n": 0, "path": ""}], users)
check("…and a turn list is the same twice (the view's rev stays stable)", json.dumps(turns, sort_keys=True) == json.dumps(api_remote.conversation_turns(str(tr), 50)[1], sort_keys=True))

print("3. chat_image")
(TMP / "clip_100.png").write_bytes(PNG)


class Sess:
    cmd = "claude"


class Host(api_chat.ChatApiMixin):
    sessions = {"s1": Sess(), "s2": type("S", (), {"cmd": "opencode"})()}
    path = str(tr)
    asked = []

    def _worker_ctx(self, sid, s):
        self.asked.append(sid)
        return {"cmd": s.cmd, "config_dir": "/demo/profile"}


A.resolve_transcript = lambda worker: Host.path if worker.get("config_dir") == "/demo/profile" else None
h = Host()


def ask(sid, ref, n):
    return json.loads(h.chat_image(sid, ref, n))


r = ask("s1", "u-100", 0)
check("the file named in the record, while it is there: its bytes and its path",
      r["success"] and r["data"] == "data:image/png;base64," + PNG_B64 and r["path"] == str(TMP / "clip_100.png"), r)
check("…found through _worker_ctx (a tab bound to a profile)", h.asked == ["s1"], h.asked)
(TMP / "clip_100.png").unlink()
CI.CACHE = CI.Lru()
r = ask("s1", "u-100", 0)
check("the file deleted: the transcript's own copy answers, with no path (nothing to show in Finder)",
      r["success"] and r["data"] == "data:image/png;base64," + PNG_B64 and r["path"] == "", r)
r = ask("s1", "u-101", 0)
check("a mid-turn message's picture (no path at all) comes from the transcript", r["success"] and r["data"].endswith(OTHER_B64), r)
check("a ref that is not there is 'missing'", ask("s1", "u-999", 0) == {"success": False, "code": "missing"})
check("…a picture number that is not there", ask("s1", "u-100", 3) == {"success": False, "code": "missing"})
check("…a ref that is only mentioned (parentUuid of the answer) is not the record", ask("s1", "a-1", 0)["code"] == "missing")
check("…a ref with odd characters is refused, not searched for", ask("s1", "../x\"", 0)["code"] == "missing")
check("…no such tab", ask("nope", "u-100", 0)["code"] == "no_tab")
check("…a CLI whose picture this does not read", ask("s2", "u-100", 0)["code"] == "unsupported")
check("…a tab with no transcript", (setattr(Host, "path", ""), ask("s1", "u-100", 0)["code"])[1] == "missing")
Host.path = str(tr)

(TMP / "clip_100.png").write_bytes(PNG)
CI.CACHE = CI.Lru()
old = api_chat.ChatApiMixin._PREVIEW_MAX
api_chat.ChatApiMixin._PREVIEW_MAX = len(PNG) - 1
r = ask("s1", "u-100", 0)
check("the file over the size cap: too_large (with its path, so it can still be shown in Finder)", r["code"] == "too_large" and r["path"].endswith("clip_100.png"), r)
(TMP / "clip_100.png").unlink()
r = ask("s1", "u-100", 0)
check("the transcript's copy over the cap: too_large", r["code"] == "too_large", r)
api_chat.ChatApiMixin._PREVIEW_MAX = old
check("…the cap is chat_file_preview's", old == 12 * 1024 * 1024 and old == api_chat.ChatApiMixin._PREVIEW_MAX)
check("another computer's 'image' goes to the shared lookup, never chat_image (which serves a file by its path; tests_link_chat_image.py)",
      api_chat.ChatApiMixin._REMOTE_CALL.get("image") == "_chat_image_shared")

print("4. reading a transcript from its end")
big = TMP / "big.jsonl"
filler = json.dumps({"type": "assistant", "uuid": "f", "message": {"content": [{"type": "text", "text": "x" * 5000}]}})
with open(big, "w") as f:
    f.write(json.dumps(user("u-old", [{"type": "text", "text": "[Image #1]old"}, img(OTHER_B64)])) + "\n")
    for i in range(600):
        f.write(filler + "\n")
    f.write(json.dumps(user("u-new", [{"type": "text", "text": "[Image #2]new"}, img()])) + "\n")
    f.write(json.dumps({"type": "assistant", "uuid": "a-z", "parentUuid": "u-new", "message": {"content": []}}) + "\n")
check("the newest record is found, a parentUuid line after it skipped", CI.find(str(big), "claude", "u-new", 0)["b64"] == PNG_B64)
lines_seen = list(CI._lines_backwards(str(big), chunk=4096))
check("lines come last first, none cut at a chunk's edge", len(lines_seen) == 603 and all(json.loads(x) for x in lines_seen[:5]) and
      json.loads(lines_seen[-1])["uuid"] == "u-old", len(lines_seen))
check("an old record, 3 MB back, is found too", CI.find(str(big), "claude", "u-old", 0)["b64"] == OTHER_B64)
c = CI.Lru(items=2)
for k in "abc":
    c.put(k, {"b64": k * 10})
check("the cache keeps the newest two", c.get("a") is None and c.get("b") and c.get("c"))
c = CI.Lru(items=10, size=25)
for k in "abc":
    c.put(k, {"b64": k * 10})
check("…and no more than its size in base64", c.get("a") is None and c.get("c"), list(c._d))
CI.CACHE = CI.Lru()
CI.picture(str(big), "claude", "u-new", 0)
big.unlink()
check("a picture read once is not read from the file again", CI.picture(str(big), "claude", "u-new", 0)["success"])

nu = TMP / "nouuid.jsonl"
nu.write_text(json.dumps({"type": "user", "timestamp": TS, "message": {"content": [{"type": "text", "text": "[Image #1]x"}, img()]}}) + "\n")
check("a record without a uuid is found by its timestamp", (CI.find(str(nu), "claude", "ts:" + TS, 0) or {}).get("b64") == PNG_B64)

print("5. Codex")
cx = {"type": "event_msg", "timestamp": TS, "payload": {"type": "user_message", "message": "[Image #1]示範",
                                                         "local_images": [str(TMP / "cx.png")], "images": ["data:image/png;base64," + OTHER_B64]}}
ev = A._norm_codex(cx)
check("a user_message's local files and inline pictures", ev["images"] == [{"n": 0, "path": str(TMP / "cx.png")}, {"n": 1, "path": ""}] and ev["ref"] == "ts:" + TS, ev)
check("…its words as before", ev["text"] == "[Image #1]示範" and "data:image" not in json.dumps(ev))
check("…a message without pictures as before", "images" not in A._norm_codex({"type": "event_msg", "timestamp": TS, "payload": {"type": "user_message", "message": "字"}}))
def cxev(**payload):
    return A._norm_codex({"type": "event_msg", "timestamp": TS, "payload": {"type": "user_message", "message": "[Image #1]字", **payload}})


check("a shape it does not know whole is no pictures at all (the repo's only sample, local_images [\"image\"], is a stand-in)",
      "images" not in cxev(local_images=["image"], text_elements=[{}]))
check("…a relative path, a file that is not a picture, a non-string entry, an inline entry that is not a data URL",
      all("images" not in cxev(local_images=x) for x in (["pics/a.png"], ["/demo/notes.txt"], [{"path": "/demo/a.png"}], "/demo/a.png"))
      and "images" not in cxev(images=["https://example.invalid/a.png"]) and "images" not in cxev(local_images=["/demo/a.png"], images=[7]))
check("…one entry it does not know spoils the whole message, not just that picture", "images" not in cxev(local_images=["/demo/a.png", "b"]))
check("…and its words are as before", cxev(local_images=["image"])["text"] == "[Image #1]字")
check("a Windows path is a path", cxev(local_images=["C:\\demo\\a.png"])["images"] == [{"n": 0, "path": "C:\\demo\\a.png"}])
cxf = TMP / "codex.jsonl"
cxf.write_text(json.dumps({"type": "session_meta", "payload": {}}) + "\n" + json.dumps(cx) + "\n")
r = CI.picture(str(cxf), "codex", "ts:" + TS, 1)
check("the inline one comes from the rollout", r["success"] and r["data"].endswith(OTHER_B64) and r["path"] == "", r)
(TMP / "cx.png").write_bytes(PNG)
r = CI.picture(str(cxf), "codex", "ts:" + TS, 0)
check("the local one from its file", r["success"] and r["path"].endswith("cx.png") and r["data"].endswith(PNG_B64), r)

print("6. Codex CLI 0.147+: the person's message is an item_completed UserMessage, no user_message")
TURN = "demo-turn-1"


def um(content, ts=TS, turn=TURN):
    return {"type": "event_msg", "timestamp": ts, "payload": {"type": "item_completed", "thread_id": "demo-thread", "turn_id": turn,
            "item": {"type": "UserMessage", "id": "demo-item-" + ts, "content": content}}}


def rmsg(role, content, turn=TURN):
    return {"type": "response_item", "timestamp": TS, "payload": {"type": "message", "role": role, "content": content,
            "internal_chat_message_metadata_passthrough": {"turn_id": turn}}}


ev = A._norm_codex(um([{"type": "local_image", "path": "/demo/pics/one.png"},
                       {"type": "text", "text": "[Image #1]  示範：看這張", "text_elements": [{"placeholder": "[Image #1]"}]}]))
check("the UserMessage is the person's turn, with its words", ev["kind"] == "user_msg" and ev["text"] == "[Image #1]  示範：看這張", ev)
check("…and its picture, named by the record's timestamp", ev.get("images") == [{"n": 0, "path": "/demo/pics/one.png"}] and ev.get("ref") == "ts:" + TS, ev)
check("…words only: no images", "images" not in A._norm_codex(um([{"type": "text", "text": "字"}])))
check("…an entry it does not know: no images (the words still come)",
      all("images" not in A._norm_codex(um(c)) and A._norm_codex(um(c))["text"] == "字" for c in (
          [{"type": "local_image", "path": "pics/a.png"}, {"type": "text", "text": "字"}],
          [{"type": "local_image", "path": "/demo/notes.txt"}, {"type": "text", "text": "字"}],
          [{"type": "mention", "path": "/demo/a.png"}, {"type": "text", "text": "字"}])))
agent_item = {"type": "event_msg", "timestamp": TS, "payload": {"type": "item_completed", "item": {"type": "AgentMessage", "content": [{"type": "text", "text": "答"}]}}}
check("its AgentMessage twin is not read (the response_item answer is: no reply twice)", A._norm_codex(agent_item) is None)
check("Codex's own instructions (a developer message) are not the AI's reply",
      A._norm_codex(rmsg("developer", [{"type": "input_text", "text": "You are a demo agent."}])) is None)
check("…nor is a user message (the person's words come from their own event)",
      A._norm_codex(rmsg("user", [{"type": "input_text", "text": "字"}])) is None)
check("…the answer still is", A._norm_codex(rmsg("assistant", [{"type": "output_text", "text": "答"}])) == {"kind": "assistant_text", "ts": A._parse_iso(TS), "text": "答"})

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
