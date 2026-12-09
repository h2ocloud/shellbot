#!/usr/bin/env python3
"""A closed tab's bot binding does not pass to a new tab that gets the same id (board #198 F).

A bot tab (id s410, bound to bot "X" in config["bots_sessions"]) was closed. After an app
restart the tab-id counter restarted from the ids in the session manifest, so a new tab got s410
again and inherited the stale binding: renaming the new tab renamed bot X, and closing it asked
the new tab's model to rewrite X's memory.

Three guards, checked here on plain dicts and on the source that calls them:

  - a tab that really closes drops its own binding (``_drop_tab_binding`` in close_session,
    where the account reference is dropped, not earlier: the bot memory flow closes twice)
  - a new tab never inherits a binding: ``new_session`` drops one for its fresh sid and logs it
  - ids are not reused after a restart: ``_highest_saved_sid`` raises the counter above every
    id a saved config still names, so a new tab cannot take a closed tab's id

Run: .venv/bin/python tests_sid_binding_reuse.py
"""
import inspect
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-sid-reuse-"))
os.environ["SHELLFRAME_BOTS_DIR"] = str(TMP / "bots")
sys.modules["webview"] = MagicMock()
bt = MagicMock()
bt.load_user_instructions.return_value = ""
sys.modules["bridge_telegram"] = bt
sys.path.insert(0, str(HERE))
os.environ.pop("SHELLFRAME_CONFIG_DIR", None)   # run directly from a shell that has it: never that folder, a test folder of its own (sf_config)
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")   # fake tabs stay out of the real log

import main  # noqa: E402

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


# ── the counter: the highest id a saved config still names ──────────────────
cfg = {
    "bots_sessions": {"s410": {"bot": "X"}, "main": {}, "sX": {}},
    "session_labels": {"s7": "seven"},
    "accounts": {"sessions": {"s12": {}}},
    "session_order": ["s3", "junk", 12],
}
check("highest saved sid over every table is 410", main._highest_saved_sid(cfg) == 410,
      f"got {main._highest_saved_sid(cfg)}")
check("a config with no tab tables is 0", main._highest_saved_sid({}) == 0)
check("junk keys only is 0",
      main._highest_saved_sid({"bots_sessions": {"main": {}, "sX": {}, "s": {}}}) == 0)
check("a bare s0 counts", main._highest_saved_sid({"session_order": ["s0"]}) == 0)
check("a malformed table does not raise",
      main._highest_saved_sid({"bots_sessions": 7, "session_order": None}) == 0)

# ── the high-water mark: removing a tab takes its id out of every table above ──
check("the high-water mark counts", main._highest_saved_sid({"sid_high_water": 12, "session_labels": {"s7": "x"}}) == 12)
check("…and does not lower the tables", main._highest_saved_sid({"sid_high_water": 3, "session_labels": {"s7": "x"}}) == 7)
check("a junk mark is 0", main._highest_saved_sid({"sid_high_water": "abc"}) == 0
      and main._highest_saved_sid({"sid_high_water": None}) == 0 and main._highest_saved_sid({"sid_high_water": -4}) == 0)
mark = {"sid_high_water": 9}
main._raise_sid_floor(mark, "s4")
check("raising with a lower id keeps the mark", mark["sid_high_water"] == 9)
main._raise_sid_floor(mark, "s15")
check("raising with a higher id moves it", mark["sid_high_water"] == 15)
main._raise_sid_floor(mark, "main")
check("an id that is not s<digits> is ignored", mark["sid_high_water"] == 15)
empty = {}
main._raise_sid_floor(empty, "s2")
check("a config without the mark gets one", empty == {"sid_high_water": 2})
check("every place a tab is removed raises it (the shared helper and the disconnected branch)",
      "_raise_sid_floor(current, sid)" in inspect.getsource(main.Api._drop_session_rows)
      and "self._drop_session_rows(sid)" in inspect.getsource(main.Api._forget_session)
      and "_raise_sid_floor(current, sid)" in inspect.getsource(main.Api.close_session))

# ── the binding mutator ─────────────────────────────────────────────────────
live = {"bots_sessions": {"s410": {"bot": "X"}, "s7": {"bot": "Y"}}}
old = main._drop_tab_binding(live, "s410")
check("the closed tab's binding is removed", old == {"bot": "X"} and live["bots_sessions"] == {"s7": {"bot": "Y"}},
      f"old={old!r} table={live['bots_sessions']!r}")
check("other tabs' bindings are kept", live["bots_sessions"].get("s7") == {"bot": "Y"})
check("dropping a sid that was never bound is fine", main._drop_tab_binding(live, "s999") is None)
check("a config without bots_sessions is fine", main._drop_tab_binding({}, "s1") is None)
check("an empty bots_sessions table is fine", main._drop_tab_binding({"bots_sessions": {}}, "s1") is None)

# ── the three call sites ─────────────────────────────────────────────────────
close_src = inspect.getsource(main.Api.close_session)
check("close_session drops the binding, through the shared helper the tmux watch also uses",
      "self._take_session(sid)" in close_src and "self._drop_session_rows(sid)" in close_src
      and "self._drop_session_rows(sid)" in inspect.getsource(main.Api._forget_session)
      and "_drop_tab_binding(current, sid)" in inspect.getsource(main.Api._drop_session_rows))
new_src = inspect.getsource(main.Api.new_session)
check("new_session drops a stale binding for its own sid",
      "_drop_tab_binding(current, sid)" in new_src and "stale bot binding" in new_src)
restore_src = inspect.getsource(main.Api.restore_tmux_sessions)
check("the restore path raises the counter to the highest saved sid",
      "_highest_saved_sid(cfg)" in restore_src)

print(f"Results: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)