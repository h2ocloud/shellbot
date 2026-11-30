#!/usr/bin/env python3
"""Two primary bots (first, second): the data, who gets what, and who is only the first.

  - a config with `primary: true` (written before there were two) loads unchanged: that bot is the first
  - two primaries load from config in order; `primary_role` stays the first; at most two
  - a third is refused (auto slot, the editor's switch), a drag onto a card replaces that card's bot
  - swapping, and removing the first promotes the second
  - BOTH get the primary playbook in their brief and may `sfctl tg-send`; the decision header has the star for both
  - ONLY the first is Telegram's default, the board's tidy target and the `primary` a phone / older peer reads;
    `primaries` lists both for new peers
  - POST /link/bots/primary keeps setting the first and accepts slot 2

Run: .venv/bin/python tests_two_primary.py
"""
import json
import os
import sys
import tempfile
import threading
import time
import types
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-two-primary-"))
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
os.environ["SHELLFRAME_BOTS_DIR"] = str(TMP / "bots")
sys.modules["webview"] = MagicMock()
bt = MagicMock()
bt.load_user_instructions.return_value = ""
sys.modules["bridge_telegram"] = bt
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")

import bots  # noqa: E402
import bots_primary  # noqa: E402
import bridge_home as bh  # noqa: E402
import link_bots  # noqa: E402
import state_store  # noqa: E402
import main  # noqa: E402
from main import Api  # noqa: E402

main.CONFIG_FILE = TMP / "config.json"
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def bot(label, primary=None, **extra):
    b = {"avatar": {"shape": "pill", "color": "red"}, "memory": True}
    if primary is not None:
        b["primary"] = primary
    return {"label": label, "cmd": "claude", "responsibility": "demo", "bot": dict(b, **extra)}


def roster(**flags):
    """demo-a, demo-b, demo-c, demo-d with the given `primary` flags."""
    return {name: bot(name, flags.get(name.replace("-", "_"))) for name in ("demo-a", "demo-b", "demo-c", "demo-d")}


def write_config(r, **settings):
    cfg = {"settings": dict({"experimental_bots": True}, **settings), "agent_roster": r, "presets": []}
    main.CONFIG_FILE.write_text(json.dumps(cfg), encoding="utf-8")


class Sess:
    def __init__(self, sid, label):
        self.sid, self._custom_label, self.cmd, self.alive = sid, label, "claude", True
        self.lock = threading.Lock()
        self._recent = bytearray()
        self._tmux_name = None


def make_api(r, tabs=()):
    write_config(r)
    api = Api.__new__(Api)
    api.sessions = {sid: Sess(sid, label) for sid, label in tabs}
    api.bridge = api.line_bridge = None
    api._window = None
    return api


def saved():
    return json.loads(main.CONFIG_FILE.read_text())["agent_roster"]


def flags():
    return {k: v["bot"].get("primary") for k, v in saved().items()}


# ── data ───────────────────────────────────────────────────────────────────
print("data")
old = roster(demo_b=True)
check("an old config (primary: true) has that bot first, alone",
      bots.primary_roles(old) == ["demo-b"] and bots.primary_role(old) == "demo-b")
check("…and normalising it writes the same value back", bots.normalize_bot(old["demo-b"]["bot"])["primary"] is True)
check("no primary: nothing", bots.primary_roles(roster()) == [] and bots.primary_role(roster()) == "")
two = roster(demo_c=True, demo_a=2)
check("two primaries load in order: True is the first, 2 the second, whatever the roster order",
      bots.primary_roles(two) == ["demo-c", "demo-a"] and bots.primary_role(two) == "demo-c")
check("a lone 2 is the first primary", bots.primary_roles(roster(demo_d=2)) == ["demo-d"])
check("never more than two", len(bots.primary_roles(roster(demo_a=True, demo_b=True, demo_c=True, demo_d=2))) == 2)
check("the page's roster says 1 / 2 (and nothing for the rest)",
      bots.public_roster(two)["demo-a"]["bot"]["primary"] == 2 and bots.public_roster(two)["demo-c"]["bot"]["primary"] == 1
      and not bots.public_roster(two)["demo-b"]["bot"].get("primary"))
check("an external bot is only a primary when flagged", bots.primary_roles({"x": {"label": "x"}}) == [])
check("rank_of: False / True / 1 / 2 / 3 / a string", [bots_primary.rank_of(v) for v in (False, None, True, 1, 2, 3, "yes")] == [0, 0, 1, 1, 2, 2, 1])

# ── set_primary ────────────────────────────────────────────────────────────
print("bots_set_primary")
api = make_api(roster(demo_a=True))
r = json.loads(api.bots_set_primary("demo-b"))
check("a bot with one primary already becomes the second (next free slot)",
      r["success"] and bots.primary_roles(saved()) == ["demo-a", "demo-b"] and flags()["demo-a"] is True and flags()["demo-b"] == 2, flags())
r = json.loads(api.bots_set_primary("demo-c"))
check("a third is refused with a message in both languages, nothing changes",
      not r["success"] and "two primary bots" in r["message"] and bots.primary_roles(saved()) == ["demo-a", "demo-b"], r)
os.environ["SHELLFRAME_PROMPT_LANG"] = "zh"
check("…the Chinese message too", "兩個主要" in json.loads(api.bots_set_primary("demo-c"))["message"])
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
r = json.loads(api.bots_set_primary("demo-c", 2))
check("onto the second card replaces the second", r["success"] and bots.primary_roles(saved()) == ["demo-a", "demo-c"] and flags()["demo-b"] is False, flags())
r = json.loads(api.bots_set_primary("demo-d", 1))
check("onto the first card replaces the first", r["success"] and bots.primary_roles(saved()) == ["demo-d", "demo-c"] and flags()["demo-a"] is False)
r = json.loads(api.bots_set_primary("demo-c", 1))
check("a primary dropped onto the other card swaps the order", r["success"] and bots.primary_roles(saved()) == ["demo-c", "demo-d"], bots.primary_roles(saved()))
check("…first stays True, second is 2", flags()["demo-c"] is True and flags()["demo-d"] == 2)
r = json.loads(api.bots_set_primary("demo-c"))
check("setting one that already is primary changes nothing", r["success"] and bots.primary_roles(saved()) == ["demo-c", "demo-d"])
r = json.loads(api.bots_set_primary("", 1))
check("taking the first off promotes the second to first", r["success"] and bots.primary_roles(saved()) == ["demo-d"] and flags()["demo-d"] is True, flags())
r = json.loads(api.bots_set_primary("demo-a", 2))
check("with one primary, slot 2 adds a second", bots.primary_roles(saved()) == ["demo-d", "demo-a"])
r = json.loads(api.bots_set_primary("", 2))
check("taking the second off leaves the first", bots.primary_roles(saved()) == ["demo-d"])
r = json.loads(api.bots_set_primary(""))
check("an empty role with no slot empties every card", r["success"] and bots.primary_roles(saved()) == [])
check("only a bot can be primary", not json.loads(api.bots_set_primary("nobody"))["success"])
api = make_api(roster())
json.loads(api.bots_set_primary("demo-b", 2))
check("slot 2 with nobody on the first card makes it the first", bots.primary_roles(saved()) == ["demo-b"] and flags()["demo-b"] is True)

# ── the editor's switch ────────────────────────────────────────────────────
print("bots_save (the editor's Primary switch)")
api = make_api(roster(demo_a=True, demo_b=2))
r = json.loads(api.bots_save("demo-c", json.dumps({"primary": True}), ""))
check("a third through the editor is refused, saying why; nothing is saved",
      not r["success"] and "two primary bots" in r["message"] and bots.primary_roles(saved()) == ["demo-a", "demo-b"]
      and not saved()["demo-c"]["bot"].get("primary"), r)
r = json.loads(api.bots_save("demo-b", json.dumps({"primary": True, "responsibility": "x"}), ""))
check("saving the second with its switch on keeps it second", r["success"] and bots.primary_roles(saved()) == ["demo-a", "demo-b"] and flags()["demo-b"] == 2)
r = json.loads(api.bots_save("demo-a", json.dumps({"primary": False}), ""))
check("switching the first off promotes the second", r["success"] and bots.primary_roles(saved()) == ["demo-b"] and flags()["demo-b"] is True, flags())
r = json.loads(api.bots_save("demo-c", json.dumps({"primary": True}), ""))
check("with one primary, the switch makes the next one the second", r["success"] and bots.primary_roles(saved()) == ["demo-b", "demo-c"])
r = json.loads(api.bots_save("demo-d", json.dumps({"primary": False}), ""))
check("an unrelated save leaves both primaries as they were", bots.primary_roles(saved()) == ["demo-b", "demo-c"])
r = api._bots_save_for_sfctl({"role": "demo-c", "data": json.dumps({"responsibility": "more"})})
check("sfctl bots-save naming other fields keeps the second primary", bots.primary_roles(saved()) == ["demo-b", "demo-c"], r)

# ── what both get ──────────────────────────────────────────────────────────
# The second primary (demo-a, flagged 2) comes BEFORE the first (demo-c, flagged True) in the roster: a build that
# only knew "whichever is flagged, first in the roster" would pick the wrong one.
print("both primaries")
api = make_api(roster(demo_a=2, demo_c=True), tabs=[("s1", "demo-c"), ("s2", "demo-a"), ("s3", "demo-b")])
r_ = saved()
briefs = {role: api._bots_brief(role, r_[role], r_, with_ack=False) for role in ("demo-a", "demo-b", "demo-c")}
check("both primaries' briefs carry the primary playbook, a plain bot's does not",
      all(bots.PRIMARY_PLAYBOOK["en"][0] in briefs[k] for k in ("demo-a", "demo-c")) and bots.PRIMARY_PLAYBOOK["en"][0] not in briefs["demo-b"])
other = {k: [l for l in briefs[k].split("\n") if l.startswith("There is another primary bot")] for k in briefs}
check("each primary is told who the other one is (so they split the stock-taking), a plain bot is not",
      len(other["demo-a"]) == 1 and "demo-c" in other["demo-a"][0] and len(other["demo-c"]) == 1 and "demo-a" in other["demo-c"][0]
      and not other["demo-b"], other)
tabs = api._bots_primary_tabs()
check("_bots_primary_tabs lists both, first (True) then second (2), with their tabs", [(t[0], t[1]) for t in tabs] == [("demo-c", "s1"), ("demo-a", "s2")], tabs)
check("_bots_primary_tab is the first only", api._bots_primary_tab()[:2] == ("demo-c", "s1"))

sent = []
bridge = MagicMock()
bridge.active = True
bridge._user_chat = {1: 100}
bridge.config.allowed_users = [100]
bridge.home_api = api
api.bridge = bridge
bh.SEND = lambda method, payload: sent.append((method, payload)) or {"ok": True}
bh.settings = lambda a: {"default_primary": True, "quiet": {"on": False, "from": "23:00", "to": "08:00"}}
bh._sent.clear()
bh.CACHE_S = 0
r1 = bh.tg_send(api, "first speaking", "s1")
r2 = bh.tg_send(api, "second speaking", "s2")
r3 = bh.tg_send(api, "plain bot speaking", "s3")
check("tg-send works from the first's tab and the second's, not from another bot's",
      r1["success"] and r2["success"] and not r3["success"], (r1, r2, r3))
texts = [p["text"] for m, p in sent if m == "sendMessage"]
check("…each message carries its own bot's name", any("demo-c" in t and "first speaking" in t for t in texts)
      and any("demo-a" in t and "second speaking" in t for t in texts), texts)
check("a tab that is nobody's is refused", not bh.tg_send(api, "x", "")["success"] and not bh.tg_send(api, "x", "s9")["success"])

# ── what only the first gets ───────────────────────────────────────────────
print("the first only")
check("Telegram's default / home is the first primary", bh._primary(bridge)[:2] == ("demo-c", "s1"), bh._primary(bridge))
check("…and a message from a user who picked no tab lands in the first's tab",
      bh.primary_slot(types.SimpleNamespace(home_api=api, slots={"s1": 1, "s2": 2})) == "s1")
state_store.db_path = lambda: TMP / "state.db"
state_store.add("demo task", actor="demo-c", owner="demo-b", requester="demo-c", status="doing", now=time.time() - 10 * 86400)
tidy = api._task_tidy(3, True, False)
check("the board's tidy asks the first primary (and nobody else)", tidy.get("success") and tidy.get("to") == "demo-c" and tidy.get("asleep") is False, tidy)
body = api._bots_link({})
check("a phone's `primary` is the first; `primaries` lists both for new peers",
      body["primary"] == "demo-c" and body["primaries"] == ["demo-c", "demo-a"], (body["primary"], body.get("primaries")))
rows = {b["role"]: b for b in body["bots"]}
check("…a row's `primary` stays the first only (older apps mark one)", rows["demo-c"]["primary"] and not rows["demo-a"]["primary"])
lines = api._bots_list_for_sfctl()["message"].splitlines()
check("sfctl bots stars both", sum(1 for ln in lines if ln.startswith("★ ")) == 2, lines)
st = json.loads(api.bots_state())
check("the page's state has primary (first) and primaries (both)", st["primary"] == "demo-c" and st["primaries"] == ["demo-c", "demo-a"])

# ── a paired computer's view ───────────────────────────────────────────────
print("a paired computer")
res = link_bots.compact({"enabled": True, "primary": "demo-a", "primaries": ["demo-a", "demo-b"], "bots": [], "tabs": {}})
check("compact keeps both", res["primary"] == "demo-a" and res["primaries"] == ["demo-a", "demo-b"])
res = link_bots.compact({"enabled": True, "primary": "demo-a", "bots": [], "tabs": {}})
check("an older machine names one: that is the list", res["primaries"] == ["demo-a"])
check("nothing: empty", link_bots.compact({"enabled": True, "bots": []})["primaries"] == [])

# ── the phone's POST /link/bots/primary ────────────────────────────────────
print("POST /link/bots/primary")
api = make_api(roster(demo_a=True, demo_b=2))
r = api._bots_link_primary({"role": "demo-c"})
check("an old phone app (no slot) sets the first", r["success"] and bots.primary_roles(saved()) == ["demo-c", "demo-b"], r)
r = api._bots_link_primary({"role": "demo-d", "slot": 2})
check("slot 2 sets the second", r["success"] and bots.primary_roles(saved()) == ["demo-c", "demo-d"])
r = api._bots_link_primary({"role": "demo-b", "slot": 1})
check("an app's own bot dropped on the first card swaps, as on the desktop", r["success"] and bots.primary_roles(saved()) == ["demo-b", "demo-d"])
r = api._execute_sfctl("bots_primary", {"role": "demo-a", "slot": 2, "peer_id": "demo-phone"})
check("…the route the phone's POST takes (api_remote) passes `slot` through", r["success"] and bots.primary_roles(saved()) == ["demo-b", "demo-a"], r)
check("an unknown role is refused as before", not api._bots_link_primary({"role": "nobody"})["success"])

print(f"\nResults: {passed} passed, {failed} failed")
if failed:
    print("FAILED")
    sys.exit(1)
print("ALL PASS")
