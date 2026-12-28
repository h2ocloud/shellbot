#!/usr/bin/env python3
"""The Telegram bridge comes back after a network stall instead of staying stopped (issue #23).

Before: TelegramBridge.start() asked getMe once and, when that failed for any reason, said "Invalid bot token" and
stayed off. A watchdog self-reload during a network stall therefore left Telegram down until the app was restarted,
and `sfctl reload` could not help: a bridge that was not active was dropped, not started.

1. getme_failure_is_lasting: only an answer from Telegram with a 4xx other than 429 is the token's fault.
2. The real TelegramBridge, its tg_api replaced: no network at start leaves it `connecting`; it asks again with a
   doubling wait up to the cap, and goes live once getMe gets through; a 401 at start is an error with no retry;
   stop() while it waits ends the retries for good; a 401 during the retries ends them as an error.
3. The app side (main.Api with a stand-in bridge): a reload keeps a bridge that is still connecting; a reload with no
   bridge running starts one from the saved settings, and leaves it off when there are none (after Disconnect); the
   autostart and the page's restore keep a connecting bridge rather than start a second one.

中文摘要：網路卡住後 Telegram bridge 會自己接回來（issue #23）。1) 只有 Telegram 回 4xx（429 除外）才算 token 壞。2) 真的
TelegramBridge（換掉 tg_api）：開始時沒網路就「重新連線中」、等待時間加倍到上限、接通就上線；401 直接錯誤不重試；等待中 stop()
就不再試；重試中遇到 401 就停並報錯。3) App 那邊：reload 保留重連中的 bridge；沒在跑時從存好的設定啟動，沒設定（按過中斷）就不動；
自動啟動和頁面還原不會再開第二個。
Run: .venv/bin/python tests_tg_getme_retry.py
"""
import importlib.util
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def wait_for(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


# ── the real bridge module, loaded by path and registered under its name (a dataclass looks itself up there) ──
_spec = importlib.util.spec_from_file_location("bridge_telegram", HERE / "bridge_telegram.py")
bt = importlib.util.module_from_spec(_spec)
sys.modules["bridge_telegram"] = bt
_spec.loader.exec_module(bt)
LOG = []
bt._blog = lambda msg, *a, **k: LOG.append(str(msg))
bt.bridge_home.announce_start = lambda bridge: None
lasting = getattr(bt, "getme_failure_is_lasting", None)

print("1. which getMe failures are the token's")
cases = [("HTTP 401: Unauthorized", True), ("HTTP 404: Not Found", True), ("HTTP 400: Bad Request", True),
         ("HTTP 429: Too Many Requests", False), ("HTTP 502: Bad Gateway", False),
         ("<urlopen error [Errno 8] nodename nor servname provided, or not known>", False), ("timed out", False),
         ("", False)]
for desc, want in cases:
    got = lasting({"ok": False, "description": desc}) if lasting else None
    check(f"{desc or '(nothing)'!r} lasting={want}", got is want, f"got {got}")


class Net:
    """tg_api stand-in: getMe answers from a script (the last answer repeats); other methods succeed."""

    def __init__(self, answers):
        self.answers, self.getme = list(answers), 0
        self.lock = threading.Lock()

    def __call__(self, token, method, data=None, timeout=35):
        if method != "getMe":
            return {"ok": True, "result": []}
        with self.lock:
            self.getme += 1
            a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return a() if callable(a) else a


DOWN = {"ok": False, "description": "<urlopen error [Errno 51] Network is unreachable>"}
UP = {"ok": True, "result": {"username": "demo_bot", "first_name": "Demo"}}
BAD = {"ok": False, "description": "HTTP 401: Unauthorized"}


class RecordingEvent(threading.Event):
    """A stop flag whose waits are recorded and cut short, so the backoff is checked without waiting it out."""

    def __init__(self):
        super().__init__()
        self.waits = []

    def wait(self, timeout=None):
        if timeout is not None:
            self.waits.append(timeout)
            return super().wait(min(timeout, 0.01))
        return super().wait(0.01)


def make_bridge(net):
    bt.tg_api = net
    statuses = []
    b = bt.TelegramBridge("tg", bt.TelegramBridgeConfig(bot_token="123456:demo-token-not-real", allowed_users=[1]),
                          on_status_change=lambda bid, st: statuses.append(dict(st)))
    b._stop_event = RecordingEvent()
    for name in ("_poll_loop", "_flush_loop", "_dispatch_loop", "_watchdog_loop", "_set_bot_commands",
                 "_load_rate_limit_seen", "_persist_pending_updates"):
        setattr(b, name, lambda *a, **k: None)
    return b, statuses


print("2. the bridge itself")
net = Net([DOWN, DOWN, DOWN, UP])
b, statuses = make_bridge(net)
b.start()
check("no network at start: not active, connecting", not b.active and getattr(b, "connecting", False) is True,
      f"active={b.active} connecting={getattr(b, 'connecting', None)}")
check("its status says connecting", b.get_status().get("state") == "connecting", b.get_status())
check("no 'Invalid bot token' for a network failure", not any("Invalid bot token" in str(s.get("message", "")) for s in statuses),
      statuses)
check("it goes live once getMe gets through", wait_for(lambda: b.active and b.connected), f"getMe calls {net.getme}")
check("connecting is over, the status says connected", not getattr(b, "connecting", True) and b.get_status().get("state") == "connected",
      b.get_status())
check("getMe was asked 4 times (1 + 3 retries)", net.getme == 4, net.getme)
first = getattr(bt, "GETME_RETRY_FIRST_S", None)
check("the waits double from the first (5 s, 10 s, 20 s)", b._stop_event.waits[:3] == [5.0, 10.0, 20.0], b._stop_event.waits[:4])
b.stop()

net = Net([DOWN] * 12 + [UP])
b, _ = make_bridge(net)
b.start()
wait_for(lambda: b.active)
cap = getattr(bt, "GETME_RETRY_MAX_S", None)
check("the wait stops growing at its cap (5 min)", cap == 300.0 and max(b._stop_event.waits or [0]) == 300.0
      and b._stop_event.waits[-1] == 300.0, b._stop_event.waits)
b.stop()

net = Net([BAD])
b, statuses = make_bridge(net)
b.start()
time.sleep(0.2)
check("a 401 at start: an error, not connecting, asked once", not b.active and not getattr(b, "connecting", False)
      and net.getme == 1 and any(s.get("state") == "error" for s in statuses), f"getMe {net.getme} {statuses}")

net = Net([DOWN])
b, _ = make_bridge(net)
b.start()
wait_for(lambda: net.getme >= 3)
b.stop()
n = net.getme
net.answers = [UP]
time.sleep(0.3)
check("stop() while it retries: no more getMe, never live", net.getme <= n + 1 and not b.active and not b.connected
      and not getattr(b, "connecting", False), f"getMe {n}->{net.getme} active={b.active}")
check("the retry thread has ended", wait_for(lambda: not (getattr(b, "_connect_thread", None) and b._connect_thread.is_alive())))

net = Net([DOWN, DOWN, BAD])
b, statuses = make_bridge(net)
b.start()
check("a 401 during the retries ends them as an error", wait_for(lambda: not getattr(b, "connecting", True))
      and not b.active and statuses and statuses[-1].get("state") == "error", statuses[-2:])
time.sleep(0.2)
check("and nothing asks getMe after it", net.getme == 3, net.getme)

gate = threading.Event()
net = Net([DOWN, lambda: (gate.wait(5), UP)[1]])
b, _ = make_bridge(net)
b.start()
wait_for(lambda: net.getme >= 2)        # the second getMe is under way, held open
b.stop()
gate.set()
time.sleep(0.2)
check("a getMe that gets through after stop() does not bring the bridge up", not b.active and not b.connected,
      f"active={b.active}")

# ── the app side: main.Api with a stand-in bridge ──
print("3. the app: reload, autostart, the page's restore")
sys.modules["webview"] = MagicMock()
import main as _main  # noqa: E402
_main._dlog = lambda *a, **k: None


class FakeBridge:
    made = []
    start_state = "connected"        # what start() leaves: connected | connecting

    def __init__(self, bridge_id, config, **callbacks):
        self.bridge_id, self.config, self.slots = bridge_id, config, {}
        self.active = self.connected = self.connecting = False
        self.paused, self._offset, self.starts, self.stopped = False, 0, 0, False
        FakeBridge.made.append(self)

    def register_session(self, sid, label, write_fn, **kw):
        self.slots[sid] = label

    def refresh_commands(self):
        pass

    def start(self):
        self.starts += 1
        if FakeBridge.start_state == "connected":
            self.active = self.connected = True
        else:
            self.connecting = True

    def stop(self):
        self.stopped = True
        self.active = self.connected = self.connecting = False

    def get_status(self):
        return {"bridge_id": self.bridge_id, "active": self.active, "connecting": self.connecting,
                "state": "connected" if self.connected else ("connecting" if self.connecting else "stopped")}


SAVED = {"bridge": {"bot_token": "123456:demo-token-not-real", "allowed_users": [1], "prefix_enabled": True}}
fake_mod = SimpleNamespace(TelegramBridge=FakeBridge, TelegramBridgeConfig=lambda **kw: SimpleNamespace(**kw),
                           reload_filters=lambda: None)
_main.importlib = SimpleNamespace(reload=lambda m: fake_mod)
_main.TelegramBridge = FakeBridge
_main.TelegramBridgeConfig = fake_mod.TelegramBridgeConfig
_main.save_config = lambda cfg: None
_main.bridge_telegram = fake_mod


def fresh_api(saved):
    FakeBridge.made = []
    _main.load_config = lambda: json.loads(json.dumps(saved))
    api = object.__new__(_main.Api)
    api.sessions, api.bridge, api.line_bridge = {}, None, None
    api._bridge_lock = threading.Lock()
    api._autoinstall_ai_skill = lambda: None
    api._persist_session_manifest = lambda *a: None
    api._prepare_pane_for_input = lambda s: None
    for name in ("close_session", "restart_app", "check_update", "new_session", "get_session_model_info",
                 "_agent_status_snapshot", "startup_dialog_blocking", "answer_startup_trust"):
        setattr(api, name, lambda *a, **k: None)
    return api


api = fresh_api(SAVED)
FakeBridge.start_state = "connecting"
old = FakeBridge("tg", SimpleNamespace(bot_token="123456:demo-token-not-real"))
old.connecting = True
api.bridge = old
res = json.loads(api.hot_reload_bridge())
check("a reload while the bridge is still connecting starts a new one, not none", api.bridge is not None
      and api.bridge is not old and api.bridge.starts == 1 and old.stopped, res)

api = fresh_api(SAVED)
FakeBridge.start_state = "connected"
old = FakeBridge("tg", SimpleNamespace(bot_token="123456:demo-token-not-real"))     # a start that failed: not active
api.bridge = old
res = json.loads(api.hot_reload_bridge())
check("a reload with the bridge not running starts it from the saved settings", api.bridge is not None
      and api.bridge.active and api.bridge.config.bot_token == SAVED["bridge"]["bot_token"], res)
check("…and says so", res.get("success") is True and "saved settings" in str(res.get("message", "")), res)

api = fresh_api(SAVED)
FakeBridge.start_state = "connecting"
res = json.loads(api.hot_reload_bridge())
check("a reload with no bridge and no network yet: a connecting bridge, reported as success", api.bridge is not None
      and api.bridge.connecting and res.get("success") is True, res)

api = fresh_api({})
res = json.loads(api.hot_reload_bridge())
check("a reload with no saved Telegram settings (after Disconnect) starts nothing", api.bridge is None and not FakeBridge.made,
      res)

api = fresh_api(SAVED)
FakeBridge.start_state = "connecting"
api.start_bridge(SAVED["bridge"]["bot_token"], "[1]", True, "", announce=False, if_idle=True)
first_bridge = api.bridge
res = json.loads(api.start_bridge(SAVED["bridge"]["bot_token"], "[1]", True, "", True, True))
check("the page's restore keeps a bridge that is connecting (no second bridge)", api.bridge is first_bridge
      and len(FakeBridge.made) == 1 and res.get("kept") is True, f"made {len(FakeBridge.made)} {res}")

api = fresh_api(SAVED)
FakeBridge.start_state = "connecting"
synced = []
api._sync_bridge_sessions = lambda: synced.append(1)
api._autostart_bridge()
check("the autostart with no network yet still adds the tabs to the bridge", api.bridge is not None
      and api.bridge.connecting and synced == [1], f"synced {synced}")

# Offline at the start, the person presses Disconnect, the network comes back: the bridge must stay
# off, and a reload (sfctl reload, the watchdog) must not bring it back from the saved settings.
store = json.loads(json.dumps(SAVED))
api = fresh_api(SAVED)
_main.load_config = lambda: json.loads(json.dumps(store))
_main.save_config = lambda cfg: (store.clear(), store.update(json.loads(json.dumps(cfg))))
FakeBridge.start_state = "connecting"
api._sync_bridge_sessions = lambda: None
api._autostart_bridge()
connecting = api.bridge
stopped = json.loads(api.stop_bridge())
check("Disconnect while still trying to reach Telegram stops that bridge and forgets its settings",
      connecting is not None and connecting.stopped and not connecting.connecting and api.bridge is None
      and stopped.get("success") is True and "bridge" not in store, f"{stopped} saved={sorted(store)}")
FakeBridge.start_state = "connected"            # the network is back
res = json.loads(api.hot_reload_bridge())
check("…and a reload afterwards brings nothing up", api.bridge is None and len(FakeBridge.made) == 1, res)
_main.save_config = lambda cfg: None

for label, junk in (("a space", "123456:demo not-real"), ("a line break", "123456:demo\nnot-real"),
                    ("a zero-width space", "123456:demo\u200bnot-real")):
    net = Net([{"ok": False, "description": f"URL can't contain control characters. '/bot{junk}/getMe'"}])
    b, statuses = make_bridge(net)
    b.config.bot_token = junk
    b.start()
    check(f"a token with {label}: refused at once, never asked, not retried",
          net.getme == 0 and not b.connecting and not b.active and statuses and statuses[-1].get("state") == "error",
          f"calls {net.getme}")
    check(f"a token with {label}: not repeated in the message", not any("not-real" in str(x) for x in statuses))
    b.stop()

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else "FAILED")
sys.exit(1 if failed else 0)
