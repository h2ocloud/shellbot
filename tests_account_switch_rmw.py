#!/usr/bin/env python3
"""Account switching must not lose a concurrent config write.

account_switch_global / account_switch_session / account_capture_login each did
load_config() → change → save_config() without holding the config lock across
the whole update: a writer that saved through update_config in between had its
change silently dropped. The three now do the read-modify-write inside
main.update_config; account_capture_login runs the slow ACCOUNT_MANAGER.discover()
outside the lock first and applies the result inside update_config.

Run: .venv/bin/python tests_account_switch_rmw.py
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).parent
sys.modules['webview'] = MagicMock()
sys.modules['bridge_telegram'] = MagicMock()
sys.path.insert(0, str(HERE))

import main  # noqa: E402
from account_manager import AccountManager  # noqa: E402

FAILED = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


def _api():
    api = object.__new__(main.Api)
    api.sessions, api.bridge, api.line_bridge = {}, None, None
    return api


def _manager(td):
    """A manager with a real-looking claude login on disk (no keychain)."""
    home = os.path.join(td, "home")
    os.makedirs(os.path.join(home, ".claude"))
    json.dump({"oauthAccount": {"emailAddress": "me@example.test",
                                "organizationName": "Example"}},
              open(os.path.join(home, ".claude.json"), "w"))
    json.dump({"claudeAiOauth": {"accessToken": "tok", "subscriptionType": "pro"}},
              open(os.path.join(home, ".claude", ".credentials.json"), "w"))
    return AccountManager(root=os.path.join(td, "profiles"), home=home,
                          keychain_getter=lambda: {},
                          profile_keychain_reader=lambda d: {})


SANDBOXES = []                 # every temp folder this run made: each test removes its own (fake credential files inside)


def _sandbox():
    """main pointed at a temp config.json and a temp account manager. Undo with _unsandbox."""
    td = tempfile.mkdtemp(prefix="sf-acct-rmw-")
    SANDBOXES.append(td)
    saved = (main.CONFIG_FILE, main.ACCOUNT_MANAGER, td)
    main.CONFIG_FILE = Path(td) / "config.json"
    main.CONFIG_FILE.write_text(json.dumps(dict(main.DEFAULT_CONFIG)), encoding="utf-8")
    main.ACCOUNT_MANAGER = _manager(td)
    return saved


def _unsandbox(saved):
    """main back as it was, and the temp folder (its fake .credentials.json files included) removed."""
    main.CONFIG_FILE, main.ACCOUNT_MANAGER, td = saved
    shutil.rmtree(td, ignore_errors=True)


def _read():
    return json.loads(main.CONFIG_FILE.read_text(encoding="utf-8"))


def _second_profile(manager, cfg):
    """Register a second claude profile (claude-b) so there is something to switch to."""
    manager.write_profile("claude", "claude-b", {"claudeAiOauth": {"accessToken": "b"}})
    cfg["accounts"]["profiles"]["claude"].append({"id": "claude-b", "email": "b@example.test"})
    return "claude-b"


def test_capture_login_keeps_a_concurrent_write():
    """The regression: a concurrent update_config write made while discover
    runs must survive the account change."""
    saved = _sandbox()
    try:
        api = _api()
        manager = main.ACCOUNT_MANAGER
        real_discover = manager.discover

        def slow_discover(provider):
            time.sleep(0.5)
            return real_discover(provider)

        manager.discover = slow_discover
        out = {}
        t = threading.Thread(target=lambda: out.setdefault(
            "res", json.loads(api.account_capture_login("claude"))))
        t.start()
        time.sleep(0.15)          # capture is inside discover now
        main.update_config(lambda c: c.setdefault("settings", {}).update({"probe": 1}))
        t.join(timeout=30)
        manager.discover = real_discover

        cfg = _read()
        check("the concurrent update_config write survives",
              (cfg.get("settings") or {}).get("probe") == 1, str(cfg.get("settings")))
        check("the captured account is saved",
              out.get("res", {}).get("success") is True, str(out))
        check("the captured profile is in the saved config",
              (cfg.get("accounts", {}).get("profiles") or {}).get("claude"),
              str(cfg.get("accounts")))
    finally:
        _unsandbox(saved)


def test_switch_global_still_switches():
    saved = _sandbox()
    try:
        api = _api()
        manager = main.ACCOUNT_MANAGER
        cfg = main.load_config()
        manager.ensure(cfg)
        check("a first account is registered", bool(cfg["accounts"]["global"]["claude"]),
              str(cfg["accounts"]["global"]))
        ref_b = _second_profile(manager, cfg)
        main.save_config(cfg)

        out = json.loads(api.account_switch_global("claude", ref_b))
        check("account_switch_global succeeds", out.get("success") is True, str(out))
        check("the global claude ref switched",
              _read()["accounts"]["global"]["claude"] == ref_b,
              str(_read()["accounts"]["global"]))
    finally:
        _unsandbox(saved)


def test_switch_session_still_switches():
    saved = _sandbox()
    try:
        api = _api()
        manager = main.ACCOUNT_MANAGER
        cfg = main.load_config()
        manager.ensure(cfg)
        ref_a = cfg["accounts"]["global"]["claude"]
        ref_b = _second_profile(manager, cfg)
        main.save_config(cfg)

        old = types.SimpleNamespace(cmd="claude", account_refs={"claude": ref_a},
                                    session_id="", cols=80, rows=24,
                                    _tmux_name=None, kill=lambda: None)
        api.sessions["s1"] = old

        created = {}
        real_session = main.Session

        class _FakeSession:
            def __init__(self, sid, cmd, cols, rows, **kw):
                self.cmd, self.cols, self.rows = cmd, cols, rows
                self.account_refs = kw.get("account_refs") or {}
                created["s"] = self

        main.Session = _FakeSession
        api._persist_session_manifest = lambda *a, **k: None
        api._notify_ui_sessions_changed = lambda: None
        api._output_event = types.SimpleNamespace(set=lambda *a: None)
        try:
            out = json.loads(api.account_switch_session("s1", "claude", ref_b))
        finally:
            main.Session = real_session

        check("account_switch_session succeeds", out.get("success") is True, str(out))
        check("the session ref switched",
              _read()["accounts"]["sessions"]["s1"]["claude"] == ref_b,
              str(_read()["accounts"].get("sessions")))
        check("the relaunched tab got the new refs",
              created.get("s") and created["s"].account_refs.get("claude") == ref_b,
              str(created))
    finally:
        _unsandbox(saved)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            print(name)
            fn()
    check("test_sandboxes_are_removed: no temp folder (and no fake credential file) is left behind",
          bool(SANDBOXES) and not any(os.path.exists(td) for td in SANDBOXES), str(SANDBOXES))
    print()
    if FAILED:
        print(f"{len(FAILED)} failed")
        sys.exit(1)
    print("ALL PASS")