#!/usr/bin/env python3
"""Voice control (Ctrl+Option+V): the hotkey exists only while the setting is on; speech is turned into text on this Mac only;
the recording is deleted after every outcome; the words are shown for review and go into the chosen tab as typed text after Enter.

No test registers a real hotkey, records real audio or runs the real engine: the registrar, the recorder and the engine are fakes.

After the second press nothing is typed: the page is asked to show a review box with the words and the tab; the person's Enter
(js_api voice_control_send) types them, once, with the same checks as before.

Run: SHELLFRAME_TESTS=1 .venv/bin/python tests_voice_control.py
"""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock

os.environ["SHELLFRAME_PROMPT_LANG"] = "en"      # the notices are checked in English
sys.modules["webview"] = MagicMock()
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import main as M  # noqa: E402
import desktop_notify  # noqa: E402
import voice_control as VC  # noqa: E402
import voice_hotkey as VH  # noqa: E402

import sf_lang  # noqa: E402
import stt_server  # noqa: E402

# These checks fake whisper-cli. The resident engine (a whisper-server) would run first on a machine that has one,
# so it is "not here" unless a case below puts it back; it has its own tests in tests_stt_server.py.
RESIDENT = {"text": None, "calls": []}
stt_server.resident = lambda path, final=False, **k: (RESIDENT["calls"].append((Path(path).suffix, final)), RESIDENT["text"])[1]
sf_lang.set_ui_language("en")

passed = failed = 0
TMP = Path(tempfile.mkdtemp(prefix="sfvoice-"))


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


# ── fakes ─────────────────────────────────────────────────────────────────────
class FakeHotkey:
    def __init__(self, ok=True):
        self.registered, self.unregistered, self.callbacks, self.ok = 0, 0, [], ok

    def register(self, cb):
        self.registered += 1
        self.callbacks.append(cb)
        return (True, "fake") if self.ok else (False, "RegisterEventHotKey status=-9878")

    def unregister(self):
        self.unregistered += 1


class FakeWindow:
    """The pywebview window: records what the page was asked to run."""

    def __init__(self):
        self.js = []

    def evaluate_js(self, js):
        self.js.append(js)

    def reviews(self):
        """[(text, sid, label)] the page was asked to open the review box with."""
        return [tuple(json.loads("[" + j.split("__sfVoiceReview(", 1)[1][:-1] + "]")) for j in self.js if "__sfVoiceReview(" in j]

    def live(self):
        return [j.endswith("(true)") for j in self.js if "__sfVoiceLive(" in j]


class FakeSession:
    def __init__(self, cmd="claude", alive=True):
        self.cmd, self.alive = cmd, alive


CFG = {"settings": {}, "bridge": {}}
M.load_config = lambda: CFG


def settings(vc=None, bridge=None):
    CFG["settings"] = {"voice_control": vc} if vc is not None else {}
    CFG["bridge"] = bridge or {}


def new_api(target="primary", enabled=True, sessions=None, primary=("bot", "s2", "Bot Two")):
    api = M.Api()
    api._VC_HOTKEY = FakeHotkey()
    api.sessions = {"s1": FakeSession(), "s2": FakeSession()} if sessions is None else sessions
    api._active_sid = "s1"
    api._bots_primary_tab = lambda cfg=None: primary
    api._agent_status_snapshot = lambda sid: None
    api._notice_label = lambda sid: f"label-{sid}"
    api.sent = []
    api._window = FakeWindow()
    api._send_text_to_session = lambda s, text, submit=False: api.sent.append((s, text, submit)) or True
    settings({"enabled": enabled, "target": target})
    return api


def fake_recorder(api, size=40000, ok=True, reason="", ext="wav"):
    """mic_record_start that makes a file instead of starting ffmpeg (ext "pcm": what the real recorder writes)."""
    made = []

    def start():
        if not ok:
            return json.dumps({"ok": False, "reason": reason})
        p = TMP / f"rec{len(made)}.{ext}"
        p.write_bytes(b"\0" * size)
        api._mic_path, api._mic_proc = str(p), None
        made.append(p)
        return json.dumps({"ok": True})
    api.mic_record_start = start
    return made


def reset_notices():
    desktop_notify.SENT.clear()
    VC.SOUNDS.clear()
    del VC.RAISED[:]


def notices():
    return [x[1] for x in desktop_notify.SENT]


class Engine:
    """Stands in for whisper-cli: engine_binary/model are set, subprocess.run answers."""

    def __init__(self, stdout="[00:00.000 --> 00:02.000]  hello there\n", rc=0, raises=None):
        self.calls, self.stdout, self.rc, self.raises = [], stdout, rc, raises

    def run(self, cmd, **kw):
        self.calls.append((cmd, kw))
        # the real engine would write a .txt beside the input when asked to; a stray one must not survive
        Path(cmd[cmd.index("-f") + 1] + ".txt").write_text("leftover words")
        if self.raises:
            raise self.raises
        return types.SimpleNamespace(returncode=self.rc, stdout=self.stdout, stderr="")


def install_engine(eng, ready=True):
    VC.engine_binary = lambda: "/usr/local/bin/whisper-cli" if ready else ""
    VC.engine_model = lambda: "/models/ggml-base.bin" if ready else ""
    subprocess.run = eng.run


REAL_RUN = subprocess.run
REAL_URLOPEN = urllib.request.urlopen


def no_network(*a, **k):
    raise AssertionError("voice control must not touch the network")


urllib.request.urlopen = no_network
VC.supported = lambda: True

# ── settings ──────────────────────────────────────────────────────────────────
print("settings")
check("no settings: off, target primary", VC.read({}) == {"enabled": False, "target": "primary"})
check("enabled must be exactly True", VC.read({"voice_control": {"enabled": "true"}})["enabled"] is False
      and VC.read({"voice_control": {"enabled": 1}})["enabled"] is False
      and VC.read({"voice_control": {"enabled": True}})["enabled"] is True)
check("target: primary | active, anything else is primary",
      [VC.read({"voice_control": {"target": t}})["target"] for t in ("active", "primary", "x", None, 3)]
      == ["active", "primary", "primary", "primary", "primary"])
check("a broken block is off", VC.read({"voice_control": "yes"})["enabled"] is False and VC.read(None)["enabled"] is False)

# ── the hotkey exists only while the switch is on ─────────────────────────────
print("hotkey")
api = new_api(enabled=False)
check("flag off: sync registers nothing", api._voice_control_sync() is False and api._VC_HOTKEY.registered == 0)
settings()
check("no setting at all: nothing registered", api._voice_control_sync() is False and api._VC_HOTKEY.registered == 0)
settings({"enabled": "true"})
check("enabled as a string is off: nothing registered", api._voice_control_sync() is False and api._VC_HOTKEY.registered == 0)
api._voice_control_shutdown()
check("flag off: shutdown unregisters nothing", api._VC_HOTKEY.unregistered == 0)
check("flag off: a press does nothing (no recording, no notice)",
      (api._voice_control_run(), api._vc()["phase"], notices()) == (None, "idle", []))

api = new_api(enabled=True)
check("flag on: sync registers once, with the press handler", api._voice_control_sync() is True
      and api._VC_HOTKEY.registered == 1 and api._VC_HOTKEY.callbacks == [api._voice_control_press])
api._voice_control_sync()
check("syncing again does not register twice", api._VC_HOTKEY.registered == 1)
settings({"enabled": False})
api._voice_control_sync()
check("switched off: unregistered", api._VC_HOTKEY.unregistered == 1 and api._vc()["registered"] is False)
api._voice_control_sync()
check("switched off: syncing again does not unregister twice", api._VC_HOTKEY.unregistered == 1)
settings({"enabled": True})
api._voice_control_sync()
check("switched on again: registered again", api._VC_HOTKEY.registered == 2)
api._voice_control_shutdown()
check("app closing: unregistered", api._VC_HOTKEY.unregistered == 2)

# quitting while it records: the recording goes, and nothing waits on the closing window (no evaluate_js).
# The engine is a fake here too: without this line the press depends on the engine installed on the computer that runs the tests.
install_engine(Engine())
api = new_api()
made = fake_recorder(api)
api._voice_control_run()
api._window.js.clear()
api._voice_control_shutdown()
check("app closing mid-recording: recording deleted, no page call", not made[0].exists() and api._window.js == [], str(api._window.js))

# the same press on a computer without the engine: nothing is recorded, the person is told, and quitting has nothing to clean up
install_engine(Engine(), ready=False)
api = new_api()
made = fake_recorder(api)
reset_notices()
api._voice_control_run()
said = notices()
api._voice_control_shutdown()
check("no engine installed: a press records nothing and says so; quitting after it is quiet",
      made == [] and len(said) == 1 and "not installed" in said[0] and api._vc()["phase"] == "idle" and api._window.js == [], str((made, said, api._window.js)))
install_engine(Engine())

api = new_api()
api._VC_HOTKEY = FakeHotkey(ok=False)
api._voice_control_sync()
st = json.loads(api.voice_control_status())
check("a registration that fails is reported, not hidden", st["registered"] is False and "status=-9878" in st["error"], str(st))
VC.supported = lambda: False
api = new_api()
check("not macOS: nothing registered even when on", api._voice_control_sync() is False and api._VC_HOTKEY.registered == 0)
VC.supported = lambda: True

check("the key is Ctrl+Option+V, not Space and not Escape", (VH.KEYCODE_V, VH.MOD_CONTROL | VH.MOD_OPTION) == (9, 4096 | 2048)
      and VH.KEYCODE_V not in (49, 53) and VC.HOTKEY_LABEL == "Ctrl+Option+V")
check("its id differs from the Space hotkey's (ShFr, 1)", (VH.SIGNATURE, VH.HOTKEY_ID) != ("ShFr", 1))
_main_src = (HERE / "main.py").read_text(encoding="utf-8")
_reg = re.search(r'_CarbonEventHotKeyID\(_fourcc\("(\w{4})"\),\s*(\d+)\)', _main_src)
_aside = re.search(r'voice_hotkey\.is_other_hotkey\(carbon, _event, "(\w{4})", (\d+)\)', _main_src)
check("main.py's Space handler steps aside with the same (signature, id) it registers: a mismatch would silence Ctrl+Option+Space",
      bool(_reg and _aside) and _reg.groups() == _aside.groups() == ("ShFr", "1"), (_reg and _reg.groups(), _aside and _aside.groups()))

# Carbon gives every hotkey press to every handler: each must ignore the other's
class FakeCarbon:
    pass


saved_pressed = VH.pressed_id
VH.pressed_id = lambda carbon, ev: (VH.fourcc("ShFr"), 1)
check("a Space press is another hotkey to the voice handler", VH.is_other_hotkey(FakeCarbon(), None, VH.SIGNATURE, VH.HOTKEY_ID) is True)
check("…and is not another hotkey to the Space handler", VH.is_other_hotkey(FakeCarbon(), None, "ShFr", 1) is False)
VH.pressed_id = lambda carbon, ev: (VH.fourcc(VH.SIGNATURE), VH.HOTKEY_ID)
check("a V press is another hotkey to the Space handler", VH.is_other_hotkey(FakeCarbon(), None, "ShFr", 1) is True)
check("…and is ours for the voice handler", VH.is_other_hotkey(FakeCarbon(), None, VH.SIGNATURE, VH.HOTKEY_ID) is False)
VH.pressed_id = lambda carbon, ev: None
check("an unreadable event is not 'another hotkey' (the Space handler keeps working as before)",
      VH.is_other_hotkey(FakeCarbon(), None, "ShFr", 1) is False)
VH.pressed_id = saved_pressed
check("pressed_id never raises on a bad handle", VH.pressed_id(object(), None) is None)
main_src = (HERE / "main.py").read_text(encoding="utf-8")
check("main.py's Space handler asks voice_hotkey whether the press is another hotkey's",
      'voice_hotkey.is_other_hotkey(carbon, _event, "ShFr", 1)' in main_src and "K_EVENT_NOT_HANDLED" in main_src)
check("the page's save_settings, app start and app close all call the sync/shutdown",
      main_src.count("self._voice_control_sync()") == 1 and main_src.count("api._voice_control_sync()") == 1
      and main_src.count("self._voice_control_shutdown()") == 1)

if sys.platform == "darwin":
    # a synthetic Carbon event (made and released, nothing registered): the hotkey id really is read back
    import ctypes
    try:
        c = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        c.CreateEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_double, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        c.SetEventParameter.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_ulong, ctypes.c_void_p]
        c.ReleaseEvent.argtypes = [ctypes.c_void_p]
        ev, ev2 = ctypes.c_void_p(), ctypes.c_void_p()
        ok1 = c.CreateEvent(None, VH.fourcc("keyb"), 5, 0.0, 0, ctypes.byref(ev)) == 0
        ok2 = c.CreateEvent(None, VH.fourcc("keyb"), 5, 0.0, 0, ctypes.byref(ev2)) == 0
        hk = VH._HotKeyID(VH.fourcc("ShVC"), 2)
        c.SetEventParameter(ev, VH.fourcc("----"), VH.fourcc("hkid"), ctypes.sizeof(hk), ctypes.byref(hk))
        check("a real Carbon event: pressed_id reads (ShVC, 2) back", ok1 and VH.pressed_id(c, ev) == (VH.fourcc("ShVC"), 2), str(VH.pressed_id(c, ev)))
        check("…is another hotkey for the Space handler, ours for the voice one",
              VH.is_other_hotkey(c, ev, "ShFr", 1) is True and VH.is_other_hotkey(c, ev, "ShVC", 2) is False)
        check("an event with no hotkey id reads as None (the voice handler then declines it)", ok2 and VH.pressed_id(c, ev2) is None)
        c.ReleaseEvent(ev)
        c.ReleaseEvent(ev2)
    except (OSError, AttributeError) as e:
        print(f"  [skip] Carbon event test: {e}")
hsrc = (HERE / "voice_hotkey.py").read_text(encoding="utf-8")
check("the voice handler acts only on a positive read of its own (signature, id)", "if pressed_id(carbon, event) != mine:" in hsrc
      and "mine = (fourcc(self.signature), self.hotkey_id)" in hsrc and VH.VOICE.signature == "ShVC" and VH.VOICE.hotkey_id == 2)
check("voice mode's hotkey: Ctrl+Option+M, its own id, not Space, V or Escape", (VH.MODE.keycode, VH.MODE.signature, VH.MODE.hotkey_id) == (46, "ShVM", 3)
      and VH.MODE.keycode not in (49, 53, 9))

# ── which tab ─────────────────────────────────────────────────────────────────
print("target")
live = ["s1", "s2"]
check("primary: the first primary bot's tab", VC.resolve_target("primary", ("bot", "s2", "B"), "s1", live) == ("s2", ""))
check("primary: not the active tab", VC.resolve_target("primary", ("bot", "s2", "B"), "s1", live)[0] != "s1")
check("primary asleep: nothing, and it says why", VC.resolve_target("primary", ("bot", "", "B"), "s1", live) == ("", "primary_asleep"))
check("primary whose tab is gone: nothing", VC.resolve_target("primary", ("bot", "s9", "B"), "s1", live) == ("", "primary_asleep"))
check("no primary bot: nothing, and it says why", VC.resolve_target("primary", ("", "", ""), "s1", live) == ("", "no_primary")
      and VC.resolve_target("primary", None, "s1", live) == ("", "no_primary"))
check("active: the tab on screen", VC.resolve_target("active", ("bot", "s2", "B"), "s1", live) == ("s1", ""))
check("active, none on screen or gone: nothing", VC.resolve_target("active", None, "", live) == ("", "no_active")
      and VC.resolve_target("active", None, "s7", live) == ("", "no_active"))

# ── the engine: on this Mac only, recording deleted ───────────────────────────
print("transcription")


def rec(name="r.wav", size=40000):
    p = TMP / name
    p.write_bytes(b"\0" * size)
    return str(p)


eng = Engine()
install_engine(eng)
p = rec()
text, why = VC.transcribe_local(p)
check("the engine's words come back, timestamps stripped", (text, why) == ("hello there", ""), str((text, why)))
check("success: the recording is deleted, and so is anything the engine wrote beside it",
      not os.path.exists(p) and not os.path.exists(p + ".txt"))
cmd, kw = eng.calls[0]
check("the command is the local binary and the local model on that file, nothing else",
      cmd[0].endswith("whisper-cli") and cmd[cmd.index("-m") + 1] == "/models/ggml-base.bin" and cmd[cmd.index("-f") + 1] == p
      and not any(re.match(r"https?:", str(c)) for c in cmd), str(cmd))
check("the engine is not asked to write a text file (--output-txt)", "--output-txt" not in cmd and "-otxt" not in cmd)

for label, e in (("the engine fails (exit 1)", Engine(rc=1)),
                 ("the engine times out", Engine(raises=subprocess.TimeoutExpired("x", 1))),
                 ("the engine cannot start", Engine(raises=OSError("boom"))),
                 ("the engine hears nothing", Engine(stdout="\n"))):
    install_engine(e)
    p = rec()
    text, why = VC.transcribe_local(p)
    check(f"{label}: no text, a reason, and the recording is still deleted",
          text == "" and why in ("failed", "empty") and not os.path.exists(p) and not os.path.exists(p + ".txt"), str((text, why)))
install_engine(Engine(), ready=False)
p = rec()
check("no engine installed: reason no_engine, recording deleted, the engine is not run",
      VC.transcribe_local(p) == ("", "no_engine") and not os.path.exists(p))
check("transcribing a missing file does not raise", VC.transcribe_local(str(TMP / "gone.wav"))[1] in ("no_engine", "failed", "empty"))

# ── a whole round: press, speak, press ────────────────────────────────────────
print("a round")
eng = Engine()
install_engine(eng)
bt = sys.modules.get("bridge_telegram")


def boom(*a, **k):
    raise AssertionError("voice control used the chat microphone's speech-to-text chain")


for name in ("_transcribe_voice", "_transcribe_remote", "_transcribe_plugin", "_refine_transcript"):
    if bt and hasattr(bt.TelegramBridge, name):
        setattr(bt.TelegramBridge, name, boom)
settings({"enabled": True, "target": "primary"}, bridge={"stt_backend": "remote", "stt_providers": [{"name": "x", "url": "http://stt.example/stt"}]})
api = new_api()
made = fake_recorder(api)
reset_notices()
api._voice_control_run()
check("press 1: recording, a start sound, a notice that names the key", api._vc()["phase"] == "recording" and VC.SOUNDS == ["Tink"]
      and any("Listening" in n and "Ctrl+Option+V again to send" in n for n in notices()), str((VC.SOUNDS, notices())))
check("press 1: the recording is the chat mic's own file", len(made) == 1 and made[0].exists())
check("press 1: the page is asked to show the words so far", api._window.live() == [True], str(api._window.js))
check("press 1: the auto-stop timer is running (a forgotten recording is dropped)", api._vc()["timer"] is not None)
reset_notices()
api._voice_control_run()
check("press 2: back to idle, a stop sound", api._vc()["phase"] == "idle" and VC.SOUNDS == ["Pop"], str(VC.SOUNDS))
check("press 2: the recording is deleted", not made[0].exists() and not Path(str(made[0]) + ".txt").exists())
check("press 2: the timer is gone", api._vc()["timer"] is None)
check("press 2: the live words are put away", api._window.live() == [True, False], str(api._window.js))
check("press 2: nothing is typed yet", api.sent == [], str(api.sent))
check("press 2: ShellBot comes to the front, once", len(VC.RAISED) == 1, str(VC.RAISED))
check("press 2: the page is asked to review the words for the PRIMARY bot's tab (s2), not the active tab (s1), with its label",
      api._window.reviews() == [("hello there", "s2", "label-s2")], str(api._window.js))
check("press 2: the notice says to check the words (not what was said, not 'Sent')",
      any("Check the words" in n and "Enter sends" in n for n in notices()) and not any("hello" in n or "Sent to" in n for n in notices()), str(notices()))
check("the settings said remote STT; voice control ran the local engine anyway", len(eng.calls) == 1)
reset_notices()
r = json.loads(api.voice_control_send("s2", " hello there "))
check("Enter in the review box: typed into s2 once, trimmed", r == {"ok": True, "injected": True} and len(api.sent) == 1
      and api.sent[0][0] is api.sessions["s2"], str((r, api.sent)))
check("…as the chat mic types them: voice tag, a newline, the words, then Enter",
      api.sent[0][1] == M.MIC_STT_TAG + "\n" + "hello there" and api.sent[0][2] is True, str(api.sent))
check("a notice says where it went (the label, not the words)", notices() == ["Sent to label-s2"], str(notices()))

# the real recorder writes raw PCM (12/17, so the words can show while it records): the engine must get a .wav
heard = []
eng_pcm = Engine()
_run0 = eng_pcm.run


def run_pcm(cmd, **kw):
    f = Path(cmd[cmd.index("-f") + 1])
    heard.append((f.suffix, f.read_bytes()[:4] if f.exists() else b""))
    return _run0(cmd, **kw)


eng_pcm.run = run_pcm
install_engine(eng_pcm)
api = new_api()
made = fake_recorder(api, ext="pcm")
api._voice_control_run()
api._voice_control_run()
check("raw PCM from the recorder: the engine reads a .wav with its header", heard == [(".wav", b"RIFF")], str(heard))
check("…and neither the .pcm nor the .wav is left", not made[0].exists() and not made[0].with_suffix(".wav").exists())
check("…and the words still reach the review box", api._window.reviews() == [("hello there", "s2", "label-s2")] and api.sent == [], str(api._window.js))
install_engine(eng)

# the resident engine, when it runs here: its words go to the review box; whisper-cli is not run
eng_res = Engine()
install_engine(eng_res)
RESIDENT.update(text="from the resident engine", calls=[])
api = new_api()
made = fake_recorder(api, ext="pcm")
api._voice_control_run()
api._voice_control_run()
check("resident engine: it gets the .wav, as the final pass", RESIDENT["calls"] == [(".wav", True)], str(RESIDENT["calls"]))
check("…its words reach the review box; whisper-cli is not run", api._window.reviews() == [("from the resident engine", "s2", "label-s2")]
      and not eng_res.calls and api.sent == [], str((api._window.js, eng_res.calls)))
check("…and neither the .pcm nor the .wav is left", not made[0].exists() and not made[0].with_suffix(".wav").exists())
RESIDENT.update(text="", calls=[])
api = new_api()
fake_recorder(api, ext="pcm")
reset_notices()
api._voice_control_run()
api._voice_control_run()
check("resident engine heard nothing: says so, nothing to review or send",
      api._window.reviews() == [] and api.sent == [] and any("could not make out any words" in n for n in notices()), str(notices()))
RESIDENT.update(text=None, calls=[])
install_engine(eng)

# Apple's live words ran: whisper writes the text within 2 s; Apple's words when whisper gives none, or with all Apple
TW = {"reply": None, "calls": []}
real_tw = stt_server.text_within
stt_server.text_within = lambda budget, wav_path="", pcm=None, **k: (TW["calls"].append((budget, Path(wav_path).suffix)), TW["reply"])[1]
for live, reply, want, asked in (("", "打開 Chrome。", "打開 Chrome。", True), ("", None, "打開 Prome", True),
                                 ("apple", "不該用到", "打開 Prome", False)):
    stt_server.configure(live=live)
    TW.update(reply=reply, calls=[])
    RESIDENT.update(text="不該用到", calls=[])
    api = new_api()
    fake_recorder(api, ext="pcm")

    def apple_halt(apple=False, _h=api._mic_halt, _api=api):
        path = _h(apple=apple)
        _api._mic_apple_text = "打開 Prome"
        return path
    api._mic_halt = apple_halt
    api._voice_control_run()
    api._voice_control_run()
    check(f"voice control, Apple's live words, live={live!r}, whisper {'answers' if reply else 'gives none'}: {want}",
          api._window.reviews() == [(want, "s2", "label-s2")] and TW["calls"] == ([(2.0, ".wav")] if asked else [])
          and RESIDENT["calls"] == [], str((api._window.reviews(), TW["calls"], RESIDENT["calls"])))
stt_server.text_within = real_tw
stt_server.configure()
RESIDENT.update(text=None, calls=[])

api = new_api(target="active")
fake_recorder(api)
api._voice_control_run()
api._voice_control_run()
rv = api._window.reviews()
check("target active: the review is for the tab on screen (s1)", rv == [("hello there", "s1", "label-s1")] and api.sent == [], str(rv))
api.voice_control_send("s1", "hello there")
check("…and Enter types into it", len(api.sent) == 1 and api.sent[0][0] is api.sessions["s1"], str(api.sent))

api = new_api(target="active", sessions={"s1": FakeSession(cmd="/bin/zsh -l")})
fake_recorder(api)
api._voice_control_run()
api._voice_control_run()
api.voice_control_send("s1", "hello there")
check("a plain shell gets the words only, no tag, and no Enter", api.sent == [(api.sessions["s1"], "hello there", False)], str(api.sent))

# nothing is sent where the person did not choose
for label, kw, needle in (("no primary bot", dict(primary=("", "", "")), "no primary bot"),
                          ("primary bot asleep", dict(primary=("bot", "", "Bot")), "no tab open")):
    api = new_api(**kw)
    made = fake_recorder(api)
    reset_notices()
    api._voice_control_run()
    api._voice_control_run()
    check(f"{label}: nothing is sent to any tab, no review opens, the recording is deleted, the notice says what was not sent",
          api.sent == [] and api._window.reviews() == [] and VC.RAISED == [] and not made[0].exists()
          and any(needle in n and "hello there" in n for n in notices()), str(notices()))
api = new_api(target="active", sessions={})
made = fake_recorder(api)
api._voice_control_run()
api._voice_control_run()
check("active with no tab on screen: nothing sent, no review", api.sent == [] and api._window.reviews() == [] and not made[0].exists())

api = new_api()
api._agent_status_snapshot = lambda sid: ({"state": "decision", "blocked": "Allow this command?"}, 0.5)
made = fake_recorder(api)
reset_notices()
api._voice_control_run()
api._voice_control_run()
check("the review opens even for it (the tab may be released by Enter)", api._window.reviews() == [("hello there", "s2", "label-s2")])
reset_notices()
r = json.loads(api.voice_control_send("s2", "hello there"))
check("a tab waiting on a decision is not typed into; the person answers it by hand",
      r == {"ok": False, "reason": "blocked"} and api.sent == [] and not made[0].exists()
      and any("waiting on a decision" in n for n in notices()) and VC.SOUNDS[-1] == "Basso", str((r, notices())))
api = new_api()
api._agent_status_snapshot = lambda sid: ({"state": "working", "blocked": ""}, 0.5)
fake_recorder(api)
api._voice_control_run()
api._voice_control_run()
api.voice_control_send("s2", "hello there")
check("a tab that is just busy gets the words", len(api.sent) == 1)

# what Enter in the review box is allowed to do
api = new_api()
for label, setup, args, reason in (
        ("the switch went off since", lambda: settings({"enabled": False}), ("s2", "hi"), "off"),
        ("empty text", lambda: None, ("s2", "   "), "empty"),
        ("no text at all", lambda: None, ("s2", None), "empty"),
        ("a tab that no longer exists", lambda: None, ("s9", "hi"), "no_session"),
        ("a tab whose process died", lambda: setattr(api.sessions["s2"], "alive", False), ("s2", "hi"), "no_session")):
    setup()
    reset_notices()
    r = json.loads(api.voice_control_send(*args))
    settings({"enabled": True})
    check(f"voice_control_send, {label}: nothing typed ({reason})", r == {"ok": False, "reason": reason} and api.sent == [], str((r, api.sent)))
settings({"enabled": True})
api.sessions["s2"].alive = True
api._agent_status_snapshot = lambda sid: (_ for _ in ()).throw(RuntimeError("snapshot broke"))
api.voice_control_send("s2", "hi")
check("a status snapshot that raises does not stop a send (same as before)", len(api.sent) == 1)
api.sent.clear()
api._mic_inject_text = lambda sid, text: json.dumps({"ok": True, "injected": False})
reset_notices()
r = json.loads(api.voice_control_send("s2", "hi"))
check("a tab that cannot take the text: a failure notice and an error sound", r["ok"] is False and any("could not send" in n for n in notices())
      and VC.SOUNDS[-1] == "Basso", str((r, notices())))
api = new_api()
api.voice_control_send("s2", "x" * 9000)
check("very long text is cut at 8000 characters", len(api.sent) == 1 and len(api.sent[0][1]) == len(M.MIC_STT_TAG) + 1 + 8000)
api = new_api()
api._window = None
fake_recorder(api)
reset_notices()
api._voice_control_run()
api._voice_control_run()
check("no page to show the words in: nothing is typed, the notice shows the words", api.sent == []
      and any("could not show" in n and "hello there" in n for n in notices()), str(notices()))

# the live words stop on a timeout and on an abort as well
api = new_api()
fake_recorder(api)
api._voice_control_run()
api._vc_timeout()
check("timeout: the live words are put away", api._window.live() == [True, False])
api = new_api()
fake_recorder(api)
api._voice_control_run()
settings({"enabled": False})
api._voice_control_sync()
settings({"enabled": True})
check("switch off while recording: the live words are put away", api._window.live() == [True, False])
api = new_api()
fake_recorder(api, ok=False, reason="busy")
api._voice_control_run()
check("a recording that did not start never shows live words", api._window.live() == [])

# failures still delete the recording
for label, e, needle in (("engine fails", Engine(rc=1), "failed"), ("nothing intelligible", Engine(stdout="\n"), "could not make out")):
    install_engine(e)
    api = new_api()
    made = fake_recorder(api)
    reset_notices()
    api._voice_control_run()
    api._voice_control_run()
    check(f"{label}: nothing sent, recording deleted, the notice says so, error sound",
          api.sent == [] and not made[0].exists() and any(needle in n for n in notices()) and VC.SOUNDS[-1] == "Basso", str(notices()))
    check(f"{label}: ready for the next press", api._vc()["phase"] == "idle")
install_engine(Engine())

api = new_api()
made = fake_recorder(api, size=3000)
eng2 = Engine()
install_engine(eng2)
reset_notices()
api._voice_control_run()
api._voice_control_run()
check("a click's worth of audio: deleted unheard, the engine is not run, nothing sent",
      not made[0].exists() and eng2.calls == [] and api.sent == [] and any("heard nothing" in n for n in notices()), str(notices()))
install_engine(Engine())

api = new_api()
made = fake_recorder(api)
api._voice_control_run()
api._vc_timeout()
check("nobody pressed again: dropped after the limit, deleted unheard, nothing sent, idle again",
      not made[0].exists() and api.sent == [] and api._vc()["phase"] == "idle" and VC.RECORD_LIMIT_S == 120)
api._vc_timeout()
check("a timeout with nothing recording does nothing", api._vc()["phase"] == "idle")

api = new_api()
made = fake_recorder(api)
api._voice_control_run()
settings({"enabled": False})
api._voice_control_sync()
check("switching the setting off while recording: the recording is deleted unheard", not made[0].exists() and api._vc()["phase"] == "idle")
settings({"enabled": True})
api = new_api()
made = fake_recorder(api)
api._voice_control_run()
api._voice_control_shutdown()
check("closing the app while recording: deleted unheard", not made[0].exists())

# starting: what it checks first
print("starting")
install_engine(Engine(), ready=False)
api = new_api()
calls = []
api.mic_record_start = lambda: calls.append(1) or json.dumps({"ok": True})
reset_notices()
api._voice_control_run()
check("no local engine: it does not even start the microphone, and says where the install button is",
      calls == [] and api._vc()["phase"] == "idle" and any("not installed" in n and "Install local STT" in n for n in notices()), str(notices()))
install_engine(Engine())
settings({"enabled": True}, bridge={"stt_backend": "off"})
api = new_api()
settings({"enabled": True}, bridge={"stt_backend": "off"})
api.mic_record_start = lambda: calls.append(1) or json.dumps({"ok": True})
reset_notices()
api._voice_control_run()
check("speech-to-text switched off in Settings: not recording, says so", calls == [] and any("switched off" in n for n in notices()), str(notices()))
settings({"enabled": True})
for reason, needle in (("no_ffmpeg", "ffmpeg"), ("busy", "already in use"), ("no_mic_device", "No microphone"), ("record_failed", "did not start")):
    api = new_api()
    fake_recorder(api, ok=False, reason=reason)
    reset_notices()
    api._voice_control_run()
    check(f"recorder says {reason}: idle again and the notice says so", api._vc()["phase"] == "idle" and any(needle in n for n in notices()), str(notices()))
api = new_api()
fake_recorder(api)
api._vc()["phase"] = "working"
reset_notices()
api._voice_control_run()
check("a press while it is still working is told so, and starts nothing", any("still working" in n for n in notices()) and api._vc()["phase"] == "working")

# status for the page
api = new_api()
install_engine(Engine())
st = json.loads(api.voice_control_status())
check("status: hotkey label, switches, engine and ffmpeg flags, and no file path anywhere",
      st["hotkey"] == "Ctrl+Option+V" and st["enabled"] is True and st["target"] == "primary" and st["engine"] is True
      and isinstance(st["ffmpeg"], bool) and "/" not in json.dumps({k: v for k, v in st.items() if k != "error"}), str(st))

# quitting in the middle of a transcription deletes the wav
api = new_api()
w = TMP / "mid.wav"
w.write_bytes(b"\0" * 40000)
api._vc()["wav"] = str(w)
api._voice_control_shutdown()
check("quit during the transcription: the recording is deleted", not w.exists())

# the notices in Japanese
sf_lang.set_ui_language("ja")
ja_notices = []
for stage in range(1):
    install_engine(Engine(), ready=False)
    a = new_api(); reset_notices(); a.mic_record_start = lambda: "{}"; a._voice_control_run(); ja_notices += notices()
    install_engine(Engine())
    a = new_api(primary=("", "", "")); fake_recorder(a); reset_notices(); a._voice_control_run(); a._voice_control_run(); ja_notices += notices()
    a = new_api(); fake_recorder(a); reset_notices(); a._voice_control_run(); a._voice_control_run(); a.voice_control_send("s2", "x"); ja_notices += notices()
    a = new_api(); a._agent_status_snapshot = lambda sid: ({"state": "decision", "blocked": "Allow?"}, 0.5)
    reset_notices(); a.voice_control_send("s2", "x"); ja_notices += notices()
    a = new_api(); reset_notices(); a.voice_control_send("s9", "x"); ja_notices += notices()
    a = new_api(); a._window = None; fake_recorder(a); reset_notices(); a._voice_control_run(); a._voice_control_run(); ja_notices += notices()
    a = new_api(primary=("bot", "", "Bot")); fake_recorder(a); reset_notices(); a._voice_control_run(); a._voice_control_run(); ja_notices += notices()
    a = new_api(target="active", sessions={}); fake_recorder(a); reset_notices(); a._voice_control_run(); a._voice_control_run(); ja_notices += notices()
sf_lang.set_ui_language("en")
check("every notice is Japanese under the Japanese setting, the pattern ones too (Not sent: {} / Sent to {})",
      len(ja_notices) >= 11 and all(re.search(r"[\u3040-\u30ff]", n) for n in ja_notices) and not any(re.search(r"Sent to|Not sent|Listening|Check the words", n) for n in ja_notices),
      str(ja_notices))

# ── the chat microphone still works the way it did ────────────────────────────
print("chat mic unchanged")
api = new_api()
f = TMP / "chat.wav"
f.write_bytes(b"\0" * 20000)
api._mic_path, api._mic_proc = str(f), None
check("mic_record_stop(cancel) still deletes the file", json.loads(api.mic_record_stop("s1", True)) == {"ok": True, "cancelled": True}
      and not f.exists())
f.write_bytes(b"\0" * 100)
api._mic_path, api._mic_proc = str(f), None
check("mic_record_stop of a tiny file is still empty_audio and deletes it",
      json.loads(api.mic_record_stop("s1")) == {"ok": False, "reason": "empty_audio"} and not f.exists())
r = json.loads(api._mic_inject_text("s1", "hi"))
check("_mic_inject_text: the tag and Enter for an AI tab", r == {"ok": True, "text": "hi", "injected": True, "ai": True}
      and api.sent[-1][1] == M.MIC_STT_TAG + "\n" + "hi" and api.sent[-1][2] is True, str((r, api.sent)))
check("_mic_inject_text: a tab that is gone is not injected", json.loads(api._mic_inject_text("s9", "hi"))["injected"] is False)

# ── static: this feature has no way out of the Mac ────────────────────────────
print("static")
for fname in ("voice_control.py", "api_voice_control.py", "voice_hotkey.py"):
    src = (HERE / fname).read_text(encoding="utf-8")
    tree = ast.parse(src)
    mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    check(f"{fname}: no network library imported", not (mods & {"urllib", "http", "socket", "requests", "ssl", "httpx", "aiohttp"}), str(mods))
    check(f"{fname}: does not use the chat mic's speech-to-text chain (plugin, remote, refine)",
          not re.search(r"_transcribe_(voice|remote|plugin)|_refine_transcript|stt_providers|stt_remote_url|stt_plugin", src))
check("voice_control.py never builds a URL", not re.search(r"https?://", (HERE / "voice_control.py").read_text(encoding="utf-8").split('"""', 2)[2]))
check("voice_control.py: a window is brought to the front on the main thread, in a try", "AppHelper.callAfter" in (HERE / "voice_control.py").read_text(encoding="utf-8"))
check("the recording is deleted in a finally", "finally:" in (HERE / "voice_control.py").read_text(encoding="utf-8").split("def transcribe_local")[1].split("def play_sound")[0])

# the page
idx = (HERE / "web" / "index.html").read_text(encoding="utf-8")
check("index.html loads voice_control.js", '<script src="voice_control.js"></script>' in idx)
js = (HERE / "web" / "voice_control.js").read_text(encoding="utf-8")
check("the page's switch carries the guide mark", 'data-guide="voice-control"' in js)
guide = json.loads((HERE / "guide.json").read_text(encoding="utf-8"))
entry = next((e for e in guide["features"] if e["id"] == "voice-control"), None)
check("guide.json has the entry, opening the Telegram Bridge tab, desktop only", entry and entry["open"] == "settings:bridge" and entry["surfaces"] == ["desktop"], str(entry))
check("architecture.md lists the three modules", all(f"`{m}`" in (HERE / "docs" / "architecture.md").read_text(encoding="utf-8")
                                                      for m in ("api_voice_control.py", "voice_control.py", "voice_hotkey.py")))

urllib.request.urlopen = REAL_URLOPEN
subprocess.run = REAL_RUN
print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
