#!/usr/bin/env python3
"""Codex top-bar usage: read the tab's real CODEX_HOME, and never show a snapshot
whose window has already reset as if it were current.

Two defects behind a pill that said only "wk 38%" while Codex itself warned the
5-hour quota was nearly gone:

  1. A tab whose process runs with CODEX_HOME=<account profile> but whose
     account_refs came back empty after a reattach (the tmux marker is only
     written when a ref existed at creation) was probed with env={}, so the pill
     read the default ~/.codex, whose newest rollout can be months old.
  2. That old rollout was rendered as the current reading, although its reset
     instants were long past.

All fixtures are built in a temp HOME; nothing under a real home is read.

Run: SHELLFRAME_TESTS=1 .venv/bin/python tests_codex_usage_home.py
"""
import json
import os
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest.mock import MagicMock

os.environ.setdefault("SHELLFRAME_TESTS", "1")
TD = tempfile.mkdtemp(prefix="sf-codex-usage-")
# Constants such as CODEX_ROLLOUT_GLOB are expanded at import time: point them
# at the sandbox so even the old code path could not touch a real home.
os.environ["HOME"] = TD

HERE = Path(__file__).parent
sys.modules["webview"] = MagicMock()
sys.modules["bridge_telegram"] = MagicMock()
sys.path.insert(0, str(HERE))

import usage_probe as U  # noqa: E402
import main as _main  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


NOW = time.time()
HOUR = 3600


def write_rollout(home, five=None, week=None, plan="pro", name="rollout-x.jsonl"):
    """five / week = (used_percent, resets_at_epoch). Same shape codex writes."""
    rl = {"plan_type": plan}
    if five:
        rl["primary"] = {"used_percent": five[0], "window_minutes": 300, "resets_at": five[1]}
    if week:
        rl["secondary"] = {"used_percent": week[0], "window_minutes": 10080, "resets_at": week[1]}
    path = Path(home) / "sessions" / "2026" / "01" / "01" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"timestamp": "2026-01-01T00:00:00Z",
           "payload": {"type": "token_count", "rate_limits": rl}}
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    return str(path)


# The default home: an old plan, both reset instants long gone (the 38% decoy).
default_home = os.path.join(TD, ".codex")
write_rollout(default_home, week=(38, NOW - 90 * 86400), plan="plus")
# The tab's real profile: fresh numbers, windows still open.
profile = os.path.join(TD, "account-profiles", "codex", "acct-a")
write_rollout(profile, five=(99, NOW + 2 * HOUR), week=(16, NOW + 3 * 86400))
# A profile whose snapshot is from before both resets.
old_profile = os.path.join(TD, "account-profiles", "codex", "acct-old")
write_rollout(old_profile, five=(97, NOW - 2 * HOUR), week=(60, NOW + 86400))

U.CODEX_ROLLOUT_GLOB = os.path.join(default_home, "sessions", "*", "*", "*", "rollout-*.jsonl")
U.CODEX_LOG_GLOB = os.path.join(default_home, "logs_*.sqlite")
U._USAGE_CACHE_FILE = os.path.join(TD, "usage_cache.json")
# No codex binary / legacy module may be spawned by a missing-data fallback.
U._fetch_codex_app_server = lambda home=None: None
U._fetch_codex_openclaw = lambda: None
U._codex_account = lambda result_plan=None, home=None: ""


class _Session:
    def __init__(self, tmux_name, refs=None):
        self.cmd = "codex"
        self._tmux_name = tmux_name
        self.account_refs = refs or {"codex": None, "claude": None}


api = object.__new__(_main.Api)
api._account_config = lambda: {}
orig_get_env = _main._tmux_get_env


def tmux_env(value):
    _main._tmux_get_env = lambda name, key: value if key == "CODEX_HOME" else ""


try:
    print("1. ref is None, tmux env carries CODEX_HOME -> the tab's own folder")
    tmux_env(profile)
    d = api._probe_session_data(_Session("sf_a"))
    check("5h comes from the profile (99%)", (d.get("five_hr") or {}).get("pct") == 99, d)
    check("wk comes from the profile (16%, not the decoy's 38%)",
          (d.get("week") or {}).get("pct") == 16, d)
    check("not flagged stale", d.get("stale") is False and not d.get("error"), d)
    check("pace inputs present on both windows (reset instant + window length)",
          all((d.get(k) or {}).get("reset_epoch") and (d.get(k) or {}).get("window_minutes")
              for k in ("five_hr", "week")), d)

    print("2. no CODEX_HOME anywhere -> unchanged default folder")
    tmux_env("")
    d = api._probe_session_data(_Session("sf_b"))
    check("falls back to the default home (the decoy)", (d.get("week") or {}).get("pct") == 38, d)

    print("3. CODEX_HOME points at a missing folder -> treated as unset")
    tmux_env(os.path.join(TD, "gone"))
    d = api._probe_session_data(_Session("sf_c"))
    check("default home again", (d.get("week") or {}).get("pct") == 38, d)

    print("4. an explicit ref still wins (existing behaviour)")
    tmux_env(profile)
    real_env_for = _main.ACCOUNT_MANAGER.env_for
    _main.ACCOUNT_MANAGER.env_for = lambda prov, ref: (
        {"CODEX_HOME": old_profile} if (prov, ref) == ("codex", "acct-old") else {})
    try:
        d = api._probe_session_data(_Session("sf_d", {"codex": "acct-old"}))
    finally:
        _main.ACCOUNT_MANAGER.env_for = real_env_for
    check("explicit ref reads its own profile, not the tmux one",
          (d.get("week") or {}).get("pct") == 60, d)

    print("5. a lookup failure must not break the probe")
    api_boom = object.__new__(_main.Api)
    api_boom._account_config = lambda: {}
    api_boom._live_config_dir = lambda s, p: (_ for _ in ()).throw(RuntimeError("tmux down"))
    d = api_boom._probe_session_data(_Session("sf_e"))
    check("still answers from the default home", (d.get("week") or {}).get("pct") == 38, d)

    print("6. stale snapshot: reset instant already passed")
    d = U.probe_data("codex", env={"CODEX_HOME": default_home})
    check("flagged stale", d["stale"] is True, d)
    check("reason says the window reset", d.get("stale_reason") == "window_reset", d)
    check("carries a human message", bool(d.get("error_message")), d)
    check("the old percent is still reported (dimmed by the UI), not invented",
          d["week"]["pct"] == 38, d)
    d = U.probe_data("codex", env={"CODEX_HOME": old_profile})
    check("5h expired but week still open -> still flagged (5h 97% is not current)",
          d["stale"] is True and d["five_hr"]["pct"] == 97, d)
    d = U.probe_data("codex", env={"CODEX_HOME": profile})
    check("both windows open -> not stale", d["stale"] is False
          and not d.get("stale_reason") and not d.get("error_message"), d)

    print("7. the text form (/usage) warns too")
    txt = U.probe_text(U.probe_data("codex", env={"CODEX_HOME": default_home}))
    check("stale warning line present", "⚠" in txt, txt)
    check("it is not the 'update failed' wording",
          "update failed" not in txt and "更新失敗" not in txt, txt)

    print("8. _shape: only Codex snapshots are judged by their reset instant")
    raw = {"5hr": (10, "x"), "_reset_epoch": {"5hr": int(NOW - 60)}, "_window_minutes": {"5hr": 300}}
    check("codex past reset -> stale", U._shape("codex", dict(raw))["stale"] is True)
    check("claude (live API) untouched", U._shape("claude", dict(raw))["stale"] is False)
    fresh = {"5hr": (10, "x"), "_reset_epoch": {"5hr": int(NOW + 600)}}
    check("codex before reset -> not stale", U._shape("codex", dict(fresh))["stale"] is False)
    check("no reset instant known -> not judged", U._shape("codex", {"5hr": (10, "x")})["stale"] is False)
    both = U._shape("codex", {**raw, "_stale": True, "_error_message": "fetch failed"})
    check("an existing fetch error message is kept", both["error_message"] == "fetch failed"
          and both["stale"] is True, both)

    print("9. the panel never swaps in ~/.codex when the profile has numbers")
    out = U.account_usage("codex", env={"CODEX_HOME": profile}, ref="acct-a",
                          account="a", force=True, is_current=True)
    check("is_current row reads its own profile", out["five_hr"]["pct"] == 99
          and out["week"]["pct"] == 16 and out["stale"] is False, out)
    out = U.account_usage("codex", env={"CODEX_HOME": os.path.join(TD, "empty")}, ref="acct-e",
                          account="e", force=True, is_current=True)
    check("existing behaviour kept: empty profile + current login -> canonical snapshot"
          " (now honestly flagged stale)", out["week"]["pct"] == 38 and out["stale"] is True, out)

    print("10. a cached reading ages into stale once its window resets")
    real_time = U.time
    clock = types.SimpleNamespace(now=NOW)
    U.time = types.SimpleNamespace(time=lambda: clock.now, strftime=real_time.strftime,
                                   localtime=real_time.localtime)
    try:
        out = U.account_usage("codex", env={"CODEX_HOME": profile}, ref="acct-c",
                              account="c", force=True)
        check("fresh at first", out["stale"] is False, out)
        clock.now = NOW + 2 * HOUR + 60          # 5h window has reset; cache TTL passed too
        out = U.account_usage("codex", env={"CODEX_HOME": profile}, ref="acct-c", account="c")
        check("same snapshot, after the reset -> stale",
              out["stale"] is True and out.get("stale_reason") == "window_reset", out)
    finally:
        U.time = real_time

    print("11. the pill renders the stale message")
    html = (HERE / "web" / "index.html").read_text(encoding="utf-8")
    check("pill tooltip uses the window-reset message",
          "d.stale_reason === 'window_reset' && d.error_message" in html)
finally:
    _main._tmux_get_env = orig_get_env
    import shutil
    shutil.rmtree(TD, ignore_errors=True)

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
