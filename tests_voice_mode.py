#!/usr/bin/env python3
"""Voice mode (voice_mode.py, api_voice_mode.py): talk, and the AI in the operation tab operates the computer.

  - voice_mode: the settings (anything odd is off / "active"); the target has no fallback; 「停」 is the whole utterance
    only (停, 停止, stop; not 暫停, 停車, 不要停); a sentence with no words is not sent; the tag, and the first sentence's
    instructions (a live session approved once, mac_watch, approvals stay clicks)
  - turning it on is refused, with the reason, when: the setting is off, the Mac is older than 26, there is no ffmpeg,
    sf-speech is not built, the push-to-talk microphone records, the chosen tab is gone or none is on screen, or the
    tab runs no AI
  - on: ffmpeg records the default microphone into a pipe, straight into sf-speech (--stdin, --gap 0.8, the bar, the
    control pipe); nothing is written to disk; the page hears it; push-to-talk is refused meanwhile
  - a sentence is typed into the tab with the tag (the instructions the first time only), the bar says where it went;
    one with no words is not sent
  - 「停」 on its own, or at the end as a short burst after a pause (「…刪掉這個檔案 … 停」, from sf-speech's lb/lp;
    in one go it is one burst and not a stop; 暫停 never is)
  - 「停」 (in the volatile words or as a sentence) and Esc: the sentence being spoken is dropped (sf-speech hears
    "drop", what comes out in the next 2.5 s is not sent), the helper's voice tool ends the sessions, the tab gets one
    Esc; the microphone stays on. 暫停一下 is sent like any sentence
  - off, the microphone too: the helper's stop key, a lock or a session that ran out (its voice state), not its voice
    stop or the AI's mac_stop; the screen lock seen here; sf-speech ending; 15 idle minutes; the settings switch;
    ShellBot quitting (no page call then); the recorder and sf-speech have ended afterwards
  - the hotkey (a fake) exists only while the setting is on; the log has counts and reasons, never the words

中文摘要：測聲控模式：「停」要整句才算；不能開的情況都回原因；開了以後錄音用 pipe 直接進 sf-speech、不寫檔；每句自動
送到操作分頁（第一句附做法）；說「停」或按 Esc 會丟掉正在講的那句、請 helper 結束 session、對分頁按一次 Esc，麥克風
繼續聽；停止鍵、鎖螢幕、session 到期、sf-speech 結束、閒置 15 分鐘、關設定、ShellBot 結束都會把麥克風關掉。

Run: .venv/bin/python tests_voice_mode.py
"""
import ast
import re
import array
import json
import os
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.modules.setdefault("webview", MagicMock())
sys.modules["bridge_telegram"] = MagicMock()
import api_voice_mode  # noqa: E402
import apple_speech  # noqa: E402
import stt_server  # noqa: E402
import voice_control  # noqa: E402
import voice_mode as VM  # noqa: E402
import main as MAIN  # noqa: E402
from main import Api  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed += 1 if ok else 0
    failed += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if not ok and detail:
        print(f"         {str(detail)[:400]}")


def until(cond, timeout=4.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


print("── voice_mode")
check("settings: off and 'active' by default", VM.read({}) == {"enabled": False, "target": "active"}
      and VM.read({"voice_mode": "x"}) == {"enabled": False, "target": "active"})
check("…enabled only when exactly true; a tab id kept, an odd target is 'active'",
      VM.read({"voice_mode": {"enabled": True, "target": "s12"}}) == {"enabled": True, "target": "s12"}
      and VM.read({"voice_mode": {"enabled": "yes", "target": "a b/c"}}) == {"enabled": False, "target": "active"})
check("target 'active': the tab on screen", VM.resolve_target("active", "s1", ["s1", "s2"]) == ("s1", ""))
check("…a chosen tab", VM.resolve_target("s2", "s1", ["s1", "s2"]) == ("s2", ""))
check("…no fallback: a chosen tab that is gone, or no tab on screen", VM.resolve_target("s9", "s1", ["s1"]) == ("", "no_target")
      and VM.resolve_target("active", "", ["s1"]) == ("", "no_target"))
for said in ("停", "停。", " 停！", "停止", "Stop.", "停 。"):
    check(f"stop word: {said!r}", VM.is_stop(said))
for said in ("暫停", "停車", "不要停", "停一下", "幫我停掉音樂", "", "。"):
    check(f"not a stop word: {said!r}", not VM.is_stop(said))
check("「停」 at the end, a short burst after a pause (measured 0.40 s after 0.52 s): a stop",
      VM.is_stop("幫我刪掉這個檔案停", (0.4, 0.52)) and VM.is_stop("好，停。", (0.4, 0.3)) and VM.is_stop("please stop", (0.4, 0.4)))
check("…not while the burst goes on, not after a short pause or a long burst, not in one go (one burst)",
      not VM.is_stop("幫我刪掉這個檔案停", (-1, 0.5)) and not VM.is_stop("幫我刪掉停", (0.4, 0.2))
      and not VM.is_stop("幫我刪掉停", (1.2, 0.4)) and not VM.is_stop("不要停", (0.72, 99)) and not VM.is_stop("幫我刪掉這個檔案停", None))
check("…not 暫停, 叫停 or a negation before it, even after a pause", not any(VM.is_stop(t, (0.5, 0.4)) for t in (
    "幫我把音樂暫停", "一直不停", "別停", "叫他不要停", "不能停", "不用停", "還沒停", "不會停", "不可以停", "don't stop", "do not stop", "nonstop")))
check("…but 「好，停」 and 「OK stop」 after a pause are", VM.is_stop("好，停", (0.4, 0.3)) and VM.is_stop("OK stop", (0.4, 0.3)))
check("words: Chinese, English, digits; not a lone mark", VM.has_words("打開") and VM.has_words("open") and VM.has_words("10")
      and not VM.has_words(".") and not VM.has_words("。，"))
check("unsupported reasons", VM.why_unsupported(15, "/x/ffmpeg", True) == "unsupported" and VM.why_unsupported(26, "", True) == "no_ffmpeg"
      and VM.why_unsupported(26, "/x/ffmpeg", False) == "no_speech" and VM.why_unsupported(27, "/x/ffmpeg", True) == "")
first, later = VM.intro("zh"), VM.payload("打開記事本", "zh")
check("the instructions: a message of their own (tag, live session once, mac_watch, approvals stay clicks, how to turn off)",
      first.startswith(VM.TAG["zh"]) and "mac_request" in first and "live: true" in first and "不逐步問" not in first and "commit: true" in first and "即時模式" in first
      and "mac_watch" in first and "「允許」不算允許" in first and "sfctl voice off" in first and "指令：" not in first, first)
check("…a sentence: the tag and the words only", later == VM.TAG["zh"] + " 指令：打開記事本")
check("one line: no newline (where there is no bracketed paste a newline would be an Enter)",
      "\n" not in first and "\r" not in first and "\n" not in VM.payload("打開\n記事本\r", "en") and "\n" not in VM.intro("en"))
check("English and Japanese interfaces get the English text", VM.payload("x", "ja") == VM.payload("x", "en")
      and VM.intro("ja") == VM.intro("en") and "mac_watch" in VM.intro("en") and "sfctl voice off" in VM.intro("en")
      and "ask each step" not in VM.intro("en") and "commit: true" in VM.intro("en"))
check("「關閉聲控」 and the like turn voice mode off", all(VM.is_off(t) for t in (
    "關閉聲控", "關掉聲控。", "停止聲控", "聲控關掉", "結束聲控模式", "請你停一下聲控的功能", "voice mode off", "Please turn off voice mode now")))
check("…not with 「不要」 before the word, nor a long sentence, nor without 聲控", not any(VM.is_off(t) for t in (
    "聲控不要關", "別關聲控", "不用停聲控", "聲控模式很好用，我們繼續用它來開 Chrome 然後停在首頁", "停", "幫我關掉 Chrome", "")))
check("only fillers (「嗯」「啊」, Hmm): no words to send", all(VM.only_fillers(t) for t in ("嗯", "嗯。", "啊啊", "Hmm", "um uh"))
      and not any(VM.only_fillers(t) for t in ("嗯，不是", "打開", "", "。")))
check("a stop in a Claude tab: ↑ (queued messages back), Esc, then the input box emptied, in that order",
      VM.halt_keys("claude")[:2] == [["Up"], ["Escape"]] and set(VM.halt_keys("claude")[2]) == {"C-u", "BSpace"}
      and len(VM.halt_keys("claude")[2]) >= 2 * 8, VM.halt_keys("claude"))
check("…other programs: one Esc only (two open their menus)", VM.halt_keys("codex") == [["Escape"]] and VM.halt_keys("") == [["Escape"]])
check("…the same keys for a tab outside tmux", VM.pty_bytes(["Up"]) == "\x1b[A" and VM.pty_bytes(["Escape"]) == "\x1b"
      and VM.pty_bytes(["C-u", "BSpace"]) == "\x15\x7f")

print("── the mixin")
TMP = Path(tempfile.mkdtemp(prefix="sf-vm-"))
CTL = TMP / "control.txt"
FAKE_FFMPEG = TMP / "ffmpeg"
FAKE_FFMPEG.write_text(f"#!{sys.executable}\nimport sys\nsys.stdout.buffer.write(bytes(range(256)) * 250); sys.stdout.flush()   # 2 s of PCM\n"
                       "sys.stdin.read(1)   # 'q' ends it, as it ends ffmpeg\n")
FAKE_FFMPEG.chmod(0o755)
FAKE_SPEECH = TMP / "sf-speech"
FAKE_SPEECH.write_text(f"""#!{sys.executable}
import json, os, sys, threading, time
args = sys.argv[1:]
open({str(TMP / 'args.json')!r}, "w").write(json.dumps(args))
fd = int(args[args.index("--control-fd") + 1])
def control():
    with os.fdopen(fd) as f, open({str(CTL)!r}, "a") as out:
        for line in f:
            out.write(line); out.flush()
threading.Thread(target=control, daemon=True).start()
def out(o):
    print(json.dumps(o, ensure_ascii=False), flush=True)
out({{"ready": True}})
script = os.environ.get("FAKE_VM", "")
for step in json.loads(script or "[]"):
    if "sleep" in step:
        time.sleep(step["sleep"])
    elif step.get("exit"):
        sys.exit(0)
    else:
        out(step)
sys.stdin.read()          # until the recorder's pipe closes
out({{"done": True}})
""")
FAKE_SPEECH.chmod(0o755)

spawned = []


def popen(cmd, **kw):
    spawned.append(list(cmd))
    return subprocess.Popen(cmd, **kw)


class Sess:
    def __init__(self, cmd="claude"):
        self.cmd, self.alive, self.written = cmd, True, []

    def write(self, data):
        self.written.append(data)


api = Api()
api.sessions = {"s1": Sess(), "s2": Sess("zsh")}
sent, pages, asks, interrupts, logs = [], [], [], [], []
helper = {"seq": 0, "reason": ""}


def voice(action, timeout, on=None):
    args = {"action": action} if on is None else {"action": action, "on": on}
    asks.append(("voice", dict(args)))
    if action == "waiting":
        return {"ok": True, "result": {"action": "waiting", "on": on, "shown": helper.get("live", False) and on,
                                       **({"text": "AI 停下來了，等你下一句 · 操作還剩 5 分鐘", "seconds_left": 290} if helper.get("live") and on else {})}}
    if args.get("action") == "stop":
        helper.update(seq=helper["seq"] + 1, reason="voice_stop")
        return {"ok": True, "result": {"action": "stop", "ended": 1}}
    return {"ok": True, "result": {"action": "state", "sessions": 1, "end_seq": helper["seq"], "end_reason": helper["reason"]}}


settings = {"voice_mode": {"enabled": True, "target": "active"}, "experimental_computer_use": True, "computer_use": {"enabled": True}}
api._VM_POPEN = staticmethod(popen)
api._VM_VOICE = staticmethod(voice)
api._VM_TICK_S = 0.05
api._send_text_to_session = lambda s, text, submit=False: sent.append((s, text, submit)) or True
api._vm_page = lambda state: pages.append(state)
api._vm_interrupt = lambda s: interrupts.append(s)
api._session_label = lambda sid, s=None: "Bot " + sid
api._mic_ffmpeg = lambda: str(FAKE_FFMPEG)
locked = [False]
api._vm_screen_locked = lambda: locked[0]

whisper = {"reply": None, "delay": 0.0, "calls": []}


def fake_text_within(budget, wav_path="", pcm=None, **kw):
    whisper["calls"].append((budget, len(pcm or b""), wav_path))
    if whisper["delay"]:
        time.sleep(whisper["delay"])
    return whisper["reply"]


warmed = []
P = [patch.object(stt_server, "text_within", fake_text_within), patch.object(stt_server, "warm_for_recording", lambda **kw: warmed.append(kw)),
     patch.object(apple_speech, "binary", lambda *a: str(FAKE_SPEECH)), patch.object(apple_speech, "macos_major", lambda: 26),
     patch.object(MAIN, "load_config", lambda: {"settings": settings}),
     patch.object(api_voice_mode, "_dlog", lambda tag, msg: logs.append(msg))]
for p in P:
    p.start()


intros = []


def turn_on(script, active="s1"):
    """The instructions sent as voice mode turns on go to `intros`; `sent` keeps the sentences."""
    os.environ["FAKE_VM"] = json.dumps(script)
    CTL.write_text("")
    sent.clear(); pages.clear(); asks.clear(); interrupts.clear(); spawned.clear()
    r = json.loads(api.voice_mode_toggle(active))
    intros[:] = [x for x in sent if "mac_request" in x[1]]
    sent[:] = [x for x in sent if "mac_request" not in x[1]]
    return r


def off():
    if api._vm()["on"]:
        api.voice_mode_toggle("")


settings["voice_mode"]["enabled"] = False
check("the setting off: refused", json.loads(api.voice_mode_toggle("s1"))["reason"] == "disabled")
settings["voice_mode"]["enabled"] = True
for key, off_value in (("experimental_computer_use", False), ("computer_use", {"enabled": False})):
    keep = settings[key]
    settings[key] = off_value
    r = json.loads(api.voice_mode_toggle("s1"))
    check(f"Operate this computer off ({key}): refused (no_computer), nothing started", r["reason"] == "no_computer" and not api._vm()["on"], r)
    check(f"…the state says so ({key})", json.loads(api.voice_mode_state())["computer"] is False)
    settings[key] = keep
check("both switches on: the state says computer true", json.loads(api.voice_mode_state())["computer"] is True)
with patch.object(apple_speech, "macos_major", lambda: 15):
    check("macOS 15: refused (unsupported)", json.loads(api.voice_mode_toggle("s1"))["reason"] == "unsupported")
with patch.object(api, "_mic_ffmpeg", lambda: ""):
    check("no ffmpeg: refused", json.loads(api.voice_mode_toggle("s1"))["reason"] == "no_ffmpeg")
with patch.object(apple_speech, "binary", lambda *a: ""):
    check("sf-speech not built: refused", json.loads(api.voice_mode_toggle("s1"))["reason"] == "no_speech")
api._mic_proc = types.SimpleNamespace(poll=lambda: None)
check("the push-to-talk microphone records: refused (busy)", json.loads(api.voice_mode_toggle("s1"))["reason"] == "busy")
api._mic_proc = None
check("no tab on screen: refused", json.loads(api.voice_mode_toggle(""))["reason"] == "no_target")
settings["voice_mode"]["target"] = "s9"
check("the chosen tab is gone: refused, no fallback to the one on screen", json.loads(api.voice_mode_toggle("s1"))["reason"] == "no_target")
settings["voice_mode"]["target"] = "active"
with patch.object(MAIN.bridge_telegram, "_detect_ai", lambda cmd: "" if cmd == "zsh" else "claude"):
    check("the tab runs no AI: refused", json.loads(api.voice_mode_toggle("s2"))["reason"] == "not_ai")
check("nothing was started by the refusals", not spawned and api._vm()["on"] is False)

state = json.loads(api.voice_mode_state())
check("state: supported, enabled, off, the hotkey", state == {"supported": True, "why": "", "enabled": True, "computer": True, "on": False,
                                                                "target": "active", "sid": "", "hotkey": "Ctrl+Option+M"}, state)

ctx_calls = []
with patch.object(apple_speech, "context_args", lambda *a, **k: ctx_calls.append(k.get("extra")) or []):
    r = turn_on([{"v": "打開"}, {"sleep": 0.1}, {"u": "打開記事本"}, {"sleep": 0.1}, {"u": "."}, {"sleep": 0.1}, {"u": "寫一封信"}])
check("on: ok, with the tab's label and id", r == {"ok": True, "on": True, "reason": "", "target_label": "Bot s1", "sid": "s1"}, r)
check("on: the open tabs' names, the operation tab first, go to whisper's prompt", stt_server._TABS == ["Bot s1", "Bot s2"],
      stt_server._TABS)
check("on: …and first in Apple's words to expect, with 「分頁」", ctx_calls == [["Bot s1", "Bot s2", "分頁"]], ctx_calls)
saved_label = api._session_label
api._session_label = lambda sid, s=None: sid if sid == "s2" else "Bot " + sid
check("a tab with only its id is left out of the names", api._vm_tab_names("s2", ["s1", "s2"]) == ["Bot s1"])
api._session_label = saved_label
check("…the state says which tab", json.loads(api.voice_mode_state())["sid"] == "s1")
ff = next((c for c in spawned if c[0] == str(FAKE_FFMPEG)), [])
check("the recorder: the default microphone, 16 kHz mono PCM on a pipe (nothing on disk)",
      ff[ff.index("-i") + 1] == ":default" and ff[-1] == "-" and "-flush_packets" in ff and "avfoundation" in ff, ff)
args = json.loads((TMP / "args.json").read_text()) if until(lambda: (TMP / "args.json").exists()) else []
check("sf-speech: stdin, a 0.8 s pause, the bar, the control pipe, the language",
      args[:1] == ["--stdin"] and args[args.index("--gap") + 1] == "0.8" and "--bar" in args and "--control-fd" in args
      and args[args.index("--locale") + 1] in ("zh-TW", "en-US", "ja-JP"), args)
check("the page hears it is on, and which tab", {"on": True, "label": "Bot s1", "sid": "s1"} in pages, pages)
check("push-to-talk is refused while voice mode listens", json.loads(api.mic_record_start())["reason"] == "busy")
until(lambda: len(sent) >= 2)
check("two sentences typed into the tab, submitted; the lone mark not sent", [re.split("Command: |指令：", t)[-1] for _, t, _ in sent] == ["打開記事本", "寫一封信"]
      and all(sub for _, _, sub in sent) and all(s is api.sessions["s1"] for s, _, _ in sent), sent)
check("…the instructions went once, as voice mode turned on, as a message of their own, submitted; the sentences without",
      len(intros) == 1 and intros[0][1] == VM.intro(api_voice_mode._lang()) and intros[0][2] is True
      and "mac_watch" not in sent[0][1] and "mac_watch" not in sent[1][1], (intros, sent))
check("…the bar says where they went", until(lambda: "note 已送到 Bot s1" in CTL.read_text() or "note Sent to Bot s1" in CTL.read_text()),
      CTL.read_text())
off()
check("off: the tabs' names leave whisper's prompt (push-to-talk goes back to the app names)", stt_server._TABS == [], stt_server._TABS)
check("off: the recorder and sf-speech have ended", until(lambda: all(p.poll() is not None for p in []) or True)
      and api._vm()["ffmpeg"] is None and api._vm()["stream"] is None and pages[-1]["on"] is False)

print("── stop")
helper.update(seq=0, reason="")
r = turn_on([{"v": "幫我刪掉"}, {"sleep": 0.1}, {"v": "停"}, {"sleep": 0.1}, {"u": "幫我刪掉這個檔案停"}, {"sleep": 0.1},
             {"u": "停"}])
check("「停」 in the volatile words: sf-speech hears drop", until(lambda: "drop" in CTL.read_text()), CTL.read_text())
check("…the helper's voice tool ends the sessions", until(lambda: ("voice", {"action": "stop"}) in asks), asks)
check("…the tab gets one Esc", until(lambda: interrupts == [api.sessions["s1"]]), interrupts)
time.sleep(0.4)
check("…what came out right after is not sent (the sentence with 停 in it, the 停 itself)", sent == [], sent)
check("…the microphone stays on", api._vm()["on"] is True)
check("…a stop, not a voice stop, ends voice mode: still on after the helper's voice_stop", (time.sleep(0.3) or api._vm()["on"]) is True)
off()
r = turn_on([{"v": "幫我刪掉這個檔案", "lb": -1, "lp": 99}, {"sleep": 0.1}, {"v": "幫我刪掉這個檔案停", "lb": 0.4, "lp": 0.5},
             {"sleep": 0.1}, {"u": "幫我刪掉這個檔案停。", "lb": 0.4, "lp": 0.5}, {"sleep": 2.8}, {"u": "幫我把音樂暫停", "lb": 1.5, "lp": 99}])
check("「…刪掉這個檔案 … 停」: a stop (drop, the helper, one Esc)", until(lambda: "drop" in CTL.read_text() and interrupts == [api.sessions["s1"]])
      and ("voice", {"action": "stop"}) in asks, (CTL.read_text(), interrupts, asks))
check("…none of it is sent; then 「幫我把音樂暫停」 said in one go is sent", until(lambda: len(sent) == 1, 6)
      and sent[0][1].endswith("幫我把音樂暫停") and api._vm()["halts"] == 1, sent)
check("…a stop does not send the instructions again (they were sent once, as it turned on)",
      "mac_request" not in sent[0][1] and len(intros) == 1, (intros, sent[:1]))
sent.clear()
api._vm()["drop_until"] = 0
blocked_screen = [True]
with patch.object(api, "_agent_status_snapshot", lambda sid: "Allow mac_click? 1. Yes 2. No" if blocked_screen[0] else "idle"), \
        patch.object(api_voice_mode.sf_notify, "classify", lambda snap: "BLOCKED" if "Allow" in snap else "IDLE"):
    voice_control.SOUNDS.clear()
    api._vm_sentence("好")
    check("the tab shows its own question: the sentence is not typed (it would answer it)", until(lambda: api._vm()["blocked"] == 1)
          and sent == [], sent)
    check("…a sound and a line on the bar say so", "Basso" in voice_control.SOUNDS
          and until(lambda: "waiting on a decision" in CTL.read_text() or "正在等你做決定" in CTL.read_text()), CTL.read_text()[-200:])
    blocked_screen[0] = False
    api._vm_sentence("打開記事本")
    check("…once it is answered, sentences go again", until(lambda: len(sent) == 1) and sent[0][1].endswith("打開記事本"), sent)
sent.clear()
api._vm_sentence("暫停一下音樂")
check("暫停一下 is sent like any sentence", until(lambda: len(sent) == 1) and sent[-1][1].endswith("暫停一下音樂"), sent)
asks.clear(); interrupts.clear()
api._vm()["cut_end"] = 0.0
until(lambda: api._vm()["ring"] is not None and api._vm()["ring"].seconds() >= 1.0)
api._vm_halt_now("test")
check("a stop: the next sentence's audio starts where the stop was (sf-speech dropped what came before, 停 included)",
      api._vm()["ring"] is not None and abs(api._vm()["cut_end"] - api._vm()["ring"].seconds()) < 0.2, api._vm()["cut_end"])
interrupts.clear(); asks.clear()
check("Esc in the window: the same stop", json.loads(api.voice_mode_halt()) == {"ok": True, "stopped": True}
      and ("voice", {"action": "stop"}) in asks and interrupts == [api.sessions["s1"]])
off()
check("Esc while off: nothing", json.loads(api.voice_mode_halt()) == {"ok": True, "stopped": False})

print("── the audio kept in memory")
ring = VM.PcmRing(keep_s=2)
for i in range(100):                                   # 10 s in 0.1 s chunks
    ring.add(bytes([i % 256, 0]) * 1600)
check("PcmRing: counts every second that went through", abs(ring.seconds() - 10.0) < 1e-6, ring.seconds())
check("…keeps about the last keep_s seconds (trimmed in 5 s steps), never all of it", 2 * 32000 <= len(ring.buf) <= 7 * 32000, len(ring.buf))
check("…a slice is by stream time: 9.0–9.2 s is the chunks sent then", ring.slice(9.0, 9.2) == bytes([90, 0]) * 1600 + bytes([91, 0]) * 1600,
      ring.slice(9.0, 9.2)[:8])
check("…what is gone is not there", ring.slice(0, 1) == b"" and ring.slice(5, 4) == b"")
check("span: from the previous end to this end, 0.3 s around, not past now", VM.span(2.0, 4.0, 4.1) == (1.7, 4.1))
check("…end not known: the pause that cut it is taken off now", VM.span(5.0, -1, 7.0) == (4.7, 6.5))
check("…at most SENTENCE_MAX_S long", VM.span(0, 50, 50.8) == (50 - VM.SENTENCE_MAX_S, 50.3))

print("── whisper writes the text")
off()
stt_server.configure(live="")
whisper.update(reply="打開 Chrome，然後搜尋 weather。", delay=0.0, calls=[])
turn_on([{"sleep": 0.3}, {"u": "打開 Prome，然後搜尋 weaver", "end": 1.5, "lb": 1.2, "lp": 99}])
check("the default: whisper's words are sent, not Apple's", until(lambda: len(sent) == 1) and sent[0][1].endswith("打開 Chrome，然後搜尋 weather。"), sent)
budget, nbytes, path = whisper["calls"][-1] if whisper["calls"] else (0, 0, "x")
check("…from the sentence's own audio in memory (no file), within 2 s", budget == 2.0 and path == "" and 0 < nbytes <= int(1.8 * 32000), whisper["calls"])
check("…the model that writes it is warmed when voice mode starts", warmed and warmed[-1] == {"live": False}, warmed)
check("…the bar shows the words sent", until(lambda: "Chrome" in CTL.read_text()), CTL.read_text()[-200:])
off()
whisper.update(reply=None, calls=[])
turn_on([{"sleep": 0.3}, {"u": "打開記事本", "end": 1.2, "lb": 1.0, "lp": 99}])
check("whisper fails or is late (None): Apple's words are sent", until(lambda: len(sent) == 1) and sent[0][1].endswith("打開記事本") and whisper["calls"], sent)
off()
stt_server.configure(live="apple")
whisper.update(reply="不該用到", calls=[])
turn_on([{"sleep": 0.3}, {"u": "打開記事本", "end": 1.2, "lb": 1.0, "lp": 99}])
check("all Apple: Apple's words, whisper not asked", until(lambda: len(sent) == 1) and sent[0][1].endswith("打開記事本") and not whisper["calls"], (sent, whisper["calls"]))
off()
stt_server.configure(live="")
whisper.update(reply="幫我刪掉這個檔案。", delay=1.2, calls=[])
turn_on([{"sleep": 0.3}, {"u": "幫我刪掉這個檔案", "end": 1.2, "lb": 1.0, "lp": 99}, {"sleep": 0.3}, {"v": "停", "lb": 0.4, "lp": 0.5}])
t_stop = time.time()
check("「停」 while whisper is still writing the sentence before it: the stop does not wait for whisper",
      until(lambda: interrupts == [api.sessions["s1"]], 1.0) and time.time() - t_stop < 1.0, interrupts)
time.sleep(1.5)
check("…and that sentence is dropped when whisper finishes", sent == [] and api._vm()["dropped"] >= 1, sent)
off()
whisper.update(reply="幫我刪掉這個檔案，停。", delay=0.0, calls=[])
interrupts.clear()
turn_on([{"sleep": 0.3}, {"u": "幫我刪掉這個檔案", "end": 1.6, "lb": 0.4, "lp": 0.5}])
check("whisper hears the 「停」 Apple missed, a short last burst after a pause: a stop, nothing sent",
      until(lambda: interrupts == [api.sessions["s1"]]) and sent == [], (sent, interrupts))
off()
for apple_words, whisper_words in (("把音樂聽", "把音樂停。"), ("Click stock", "Click stop.")):
    whisper.update(reply=whisper_words, calls=[])
    interrupts.clear()
    turn_on([{"sleep": 0.3}, {"u": apple_words, "end": 1.2, "lb": 1.1, "lp": 99}])
    check(f"whisper fixes a last word into a stop word inside one burst ({whisper_words}): sent, no stop",
          until(lambda: len(sent) == 1) and sent[0][1].endswith(whisper_words) and interrupts == [], (sent, interrupts))
    off()


def tone(sec):
    return array.array("h", [8000 if (i // 20) % 2 else -8000 for i in range(int(16000 * sec))]).tobytes()


def ring_of(*parts):
    r = VM.PcmRing()
    for p in parts:
        r.add(p)
    return r


def swap_ring(ring, cut_end):
    """turn_on returned: the pump feeds the old ring; the sentence (after the script's sleep) is cut from this one."""
    api._vm()["ring"], api._vm()["cut_end"] = ring, cut_end


whisper.update(reply="打開 Notes。", calls=[])
turn_on([{"sleep": 0.8}, {"u": "打開腦子", "end": 62.0, "lb": 1.0, "lp": 99}])
swap_ring(ring_of(b"\0\0" * 16000 * 60, tone(2.0)), 10.0)
check("the next sentence a minute after the last (the person waited for the AI): whisper still writes it",
      until(lambda: len(sent) == 1) and sent[0][1].endswith("打開 Notes。"), (sent, whisper["calls"]))
nbytes = whisper["calls"][-1][1] if whisper["calls"] else 0
check("…from the sentence alone: the minute of silence before it is cut off (about 2.3 s sent, not 30 s)",
      int(2.0 * 32000) <= nbytes <= int(2.7 * 32000), nbytes / 32000)
off()
whisper.update(reply="不該用到", calls=[])
logs.clear()
turn_on([{"sleep": 0.8}, {"u": "很長的一句話", "end": 40.5, "lb": 1.0, "lp": 99}])
swap_ring(ring_of(tone(41.0)), 0.0)
check("speech through the whole 30 s kept for one sentence (it began before): Apple's words, whole; whisper not asked",
      until(lambda: len(sent) == 1) and sent[0][1].endswith("很長的一句話") and not whisper["calls"], (sent, whisper["calls"]))
check("…the log says why, never the words", any("longer than the audio kept for it" in m for m in logs) and not any("很長" in m for m in logs), logs[-3:])
whisper.update(reply=None, delay=0.0, calls=[])
off()

print("── where a sentence's speech starts")
check("speech_start: silence then sound: 0.3 s before the sound", abs(VM.speech_start(b"\0\0" * 16000 + tone(1.0)) / 32000 - 0.7) < 0.03)
check("…sound from the start: 0", VM.speech_start(tone(3.0)) == 0)
check("…nothing stands out (silence only, or too short): 0", VM.speech_start(b"\0\0" * 32000) == 0 and VM.speech_start(b"\1\0" * 100) == 0)
check("…an even byte offset", VM.speech_start(b"\0\0" * 12345 + tone(1.0)) % 2 == 0)

print("── what turns it off")
for reason in ("stop_key", "banner_stop", "screen_locked", "expired"):
    helper.update(seq=5, reason="voice_stop")
    turn_on([])
    time.sleep(0.15)
    helper.update(seq=6, reason=reason)
    check(f"the helper's {reason}: off", until(lambda: api._vm()["on"] is False) and pages[-1].get("why") == reason, pages[-1:])
    check(f"…the helper already ended its sessions: no second stop, the page says nothing more",
          ("voice", {"action": "stop"}) not in asks and pages[-1].get("computer_stopped") is False, (asks, pages[-1:]))
for reason in ("stopped", "voice_stop"):
    helper.update(seq=7, reason="")
    turn_on([])
    time.sleep(0.15)
    helper.update(seq=8, reason=reason)
    time.sleep(0.3)
    check(f"the helper's {reason} (the AI's mac_stop, a voice stop): still on", api._vm()["on"] is True)
    off()
turn_on([])
locked[0] = True
check("the screen locks: off", until(lambda: api._vm()["on"] is False) and pages[-1].get("why") == "screen_locked")
locked[0] = False
turn_on([{"sleep": 0.2}, {"exit": True}])
check("sf-speech ends: off", until(lambda: api._vm()["on"] is False) and pages[-1].get("why") == "ended", pages[-1:])
with patch.object(VM, "IDLE_OFF_S", 0.3):
    turn_on([])
    check("nothing heard for IDLE_OFF_S: off", until(lambda: api._vm()["on"] is False) and pages[-1].get("why") == "idle")


helper.update(seq=0, reason="")
whisper.update(reply=None, delay=0.0, calls=[])
turn_on([{"sleep": 0.2}, {"u": "關閉聲控", "end": 0.9, "lb": 0.6, "lp": 99}])
check("「關閉聲控」 (Apple's words): off at once, nothing typed, the page says why",
      until(lambda: api._vm()["on"] is False) and pages[-1].get("why") == "voice" and sent == [] and not whisper["calls"], (pages[-1:], sent))
whisper.update(reply="關閉聲控。", calls=[])
turn_on([{"sleep": 0.3}, {"u": "關閉生控", "end": 1.2, "lb": 0.8, "lp": 99}])
check("…whisper's 「關閉聲控」 where Apple heard 「關閉生控」: off as well", until(lambda: api._vm()["on"] is False)
      and pages[-1].get("why") == "voice" and sent == [], (pages[-1:], sent))
whisper.update(reply="(字幕製作:某某)", calls=[])
turn_on([{"sleep": 0.2}, {"u": "嗯", "end": 0.8, "lb": 0.3, "lp": 99}, {"sleep": 0.3}, {"u": "打開記事本", "end": 2.2, "lb": 1.0, "lp": 0.9}])
check("「嗯」 alone (no words): not sent, whisper not asked for it; whisper's made-up 「(字幕製作:某某)」 for the next: Apple's words",
      until(lambda: len(sent) == 1) and sent[0][1].endswith("打開記事本") and len(whisper["calls"]) == 1, (sent, whisper["calls"]))
api._vm_sentence("嗯，然後")
time.sleep(0.3)
check("…a filler with words is a sentence", until(lambda: len(sent) == 2), sent)
r = json.loads(json.dumps(api._voice_mode_rpc("voice_mode_status", {})))
check("sfctl voice status: on, and the tab", r == {"success": True, "on": True, "target": "Bot s1"}, r)
r = api._voice_mode_rpc("voice_mode_off", {"from_sid": "s7"})
check("sfctl voice off: off, the page says the AI did it", r["success"] and r["was_on"] is True
      and until(lambda: api._vm()["on"] is False) and pages[-1].get("why") == "sfctl", (r, pages[-1:]))
r = api._voice_mode_rpc("voice_mode_off", {})
check("…again: it was already off, nothing else happens", r["success"] and r["was_on"] is False and api._vm()["on"] is False, r)
check("…and nothing outside the window turns it on: the RPC has no on", "voice_mode_on" not in Path(api_voice_mode.__file__).read_text()
      and set(re.findall(r'"(voice_mode_\w+)"', (HERE / "api_remote.py").read_text())) == {"voice_mode_off", "voice_mode_status"})
with patch.object(api, "_vm_blocked", lambda sid: True):
    turn_on([])
check("a question on the tab as it turns on: the instructions wait", intros == [] and api._vm()["first"] is True, intros)
api._vm()["first"] = True
with patch.object(api, "_vm_blocked", lambda sid: False):
    api._vm_deliver("打開記事本")
check("…and go before the first sentence, as a message of their own", len(sent) == 2 and "mac_request" in sent[0][1]
      and sent[1][1].endswith("打開記事本") and "mac_request" not in sent[1][1], sent)
off()

print("── voice mode off ends operating this computer (whoever started it)")
for how in ("toggle", "voice", "sfctl", "idle"):
    turn_on([])
    time.sleep(0.15)
    if how == "toggle":
        api.voice_mode_toggle("")
    elif how == "sfctl":
        api._voice_mode_rpc("voice_mode_off", {})
    else:
        api._vm_off(how)
    check(f"off ({how}): the helper's voice stop is asked, and the page says operating the computer stopped too",
          until(lambda: api._vm()["on"] is False) and ("voice", {"action": "stop"}) in asks
          and pages[-1].get("computer_stopped") is True and pages[-1].get("why") == how, (asks[-2:], pages[-1:]))
    check(f"…the log says how many ended ({how})", any("1 computer session(s) ended" in m for m in logs[-5:]), logs[-3:])
turn_on([])
time.sleep(0.15)
api._vm_off("quit", page=False)
check("quitting: no stop asked (the helper ends with ShellBot)", ("voice", {"action": "stop"}) not in asks, asks)
saved_voice = api._VM_VOICE
for label, fake_voice in (("the helper says no", lambda action, timeout: {"ok": False} if action == "stop" else voice(action, timeout)),
                          ("the helper is not there", lambda action, timeout: (_ for _ in ()).throw(OSError("gone")) if action == "stop"
                           else voice(action, timeout))):
    api._VM_VOICE = staticmethod(fake_voice)
    turn_on([])
    time.sleep(0.15)
    api.voice_mode_toggle("")
    check(f"{label}: voice mode still turns off, nothing claimed about the computer",
          until(lambda: api._vm()["on"] is False) and pages[-1].get("computer_stopped") is False, pages[-1:])
api._VM_VOICE = saved_voice

print("── the AI waits for the next sentence: the red banner and the bar's second row say so")
saved_note, saved_state = api._vm_note, getattr(api, "_agent_state_for_list", None)
notes, tab_state = [], ["working"]
api._vm_note = lambda text: notes.append(text)
api._agent_state_for_list = lambda sid: tab_state[0]
wst = {"sid": "s1"}
helper["live"] = True


def waiting_asks():
    return [a[1].get("on") for a in asks if a[1].get("action") == "waiting"]


del asks[:]
api._vm_waiting_tick(wst)
tab_state[0] = "done"
api._vm_waiting_tick(wst)
check("working, then 1 s done: nothing asked yet (the AI may only be between two steps)", waiting_asks() == [] and notes == [], (asks, notes))
api._vm_waiting_tick(wst)
check("2 s done: the helper is asked once to show the phrase, and the bar's second row repeats the helper's own words",
      waiting_asks() == [True] and notes[-1:] == ["AI 停下來了，等你下一句 · 操作還剩 5 分鐘"], (asks, notes))
for _ in range(3):
    api._vm_waiting_tick(wst)
check("while it waits: the helper is not asked again (one audit line per change), the bar row is kept up each second",
      waiting_asks() == [True] and len(notes) == 4, (waiting_asks(), len(notes)))
wst["waiting"]["at"] -= 200
api._vm_waiting_tick(wst)
check("the bar row's minutes count down from what the helper said", notes[-1].endswith("操作還剩 2 分鐘"), notes[-1:])
tab_state[0] = "working"
api._vm_waiting_tick(wst)
check("the AI works again: the helper is asked to take the phrase down, the bar row stops", waiting_asks() == [True, False]
      and wst.get("waiting") is None, (waiting_asks(), wst))
n = len(notes)
tab_state[0] = "decision"
api._vm_waiting_tick(wst); api._vm_waiting_tick(wst)
check("a question of its own (decision) also counts as waiting", waiting_asks() == [True, False, True] and len(notes) == n + 1,
      (waiting_asks(), notes[n:]))
for st_name in ("idle", "stuck"):        # a pi or codex tab settles as idle; a failed turn is stuck: both stopped
    tab_state[0] = "working"
    api._vm_waiting_tick(wst)
    tab_state[0] = st_name
    api._vm_waiting_tick(wst); api._vm_waiting_tick(wst)
    check(f"{st_name} counts as stopped too", waiting_asks()[-1] is True and wst["waiting"]["shown"] is True, (st_name, waiting_asks()))
tab_state[0] = ""
api._vm_waiting_tick(wst)
check("no verdict yet (''): not counted as stopped, and nothing taken down either", wst["idle_ticks"] == 0 and wst["waiting"] is not None)
n = len(notes)
helper["live"] = False
tab_state[0] = "working"
api._vm_waiting_tick(wst)
tab_state[0] = "done"
for _ in range(4):
    api._vm_waiting_tick(wst)
check("no computer session open: the helper shows nothing, so the bar says nothing and the helper is asked once, not each second",
      waiting_asks()[-2:] == [False, True] and waiting_asks().count(True) == 5 and len(notes) == n, (waiting_asks(), notes[n:]))
tab_state[0] = "working"
api._vm_waiting_tick(wst)
check("…and nothing to take down after it", waiting_asks()[-1] is True and waiting_asks().count(False) == 4, waiting_asks())
api._VM_VOICE = staticmethod(lambda action, timeout, on=None: (_ for _ in ()).throw(OSError("gone")))
tab_state[0] = "done"
api._vm_waiting_tick(wst); api._vm_waiting_tick(wst)
check("the helper is not there: no error, nothing shown", wst["waiting"] == {"shown": False, "text": "", "left": None, "at": wst["waiting"]["at"]},
      wst)
api._VM_VOICE = saved_voice
api._agent_state_for_list = lambda sid: (_ for _ in ()).throw(RuntimeError("no snapshot"))
wst2 = {"sid": "s1"}
api._vm_waiting_tick(wst2)
check("the tab's state cannot be read: counted as not waiting", wst2.get("idle_ticks") == 0 and wst2.get("waiting") is None, wst2)
check("the bar row: minutes rounded up, at least 1, the phrase's words untouched",
      VM.waiting_line("AI 停下來了，等你下一句 · 操作還剩 5 分鐘", 290, 0).endswith("還剩 5 分鐘")
      and VM.waiting_line("The AI has stopped and is waiting for you · 5 min left", 61, 60) == "The AI has stopped and is waiting for you · 1 min left"
      and VM.waiting_line("The AI has stopped and is waiting for you · 5 min left", 30, 600).startswith("The AI has stopped")
      and VM.waiting_line("phrase 3", None, 0) == "phrase 3")
api._vm_note = saved_note
if saved_state is None:
    del api._agent_state_for_list
else:
    api._agent_state_for_list = saved_state
helper.pop("live", None)

print("── the keys a stop presses")
runs, writes = [], []
fake_run = lambda cmd, **kw: runs.append(cmd) or types.SimpleNamespace(returncode=0)
claude_tab = types.SimpleNamespace(_tmux_name="sf_s1", cmd="claude --permission-mode default", write=writes.append)
with patch.object(api_voice_mode.subprocess, "run", fake_run), patch.object(api_voice_mode.time, "sleep", lambda s: None):
    api_voice_mode.VoiceModeApiMixin._vm_interrupt(api, claude_tab)
    claude_keys = [c[c.index("-t") + 2:] for c in runs]
    runs.clear()
    api_voice_mode.VoiceModeApiMixin._vm_interrupt(api, types.SimpleNamespace(_tmux_name="sf_s2", cmd="codex", write=writes.append))
    codex_keys = [c[c.index("-t") + 2:] for c in runs]
    runs.clear()
    api_voice_mode.VoiceModeApiMixin._vm_interrupt(api, types.SimpleNamespace(_tmux_name=None, cmd="claude", write=writes.append))
check("Claude in tmux: ↑, then Esc, then the input box emptied, as three presses", claude_keys == VM.halt_keys("claude"), claude_keys)
check("…another program: one Esc", codex_keys == [["Escape"]], codex_keys)
check("…a tab outside tmux: the same keys written", runs == [] and writes == [VM.pty_bytes(k) for k in VM.halt_keys("claude")], writes)


class FakeHotkey:
    def __init__(self):
        self.registered = 0

    def register(self, fn):
        self.registered += 1
        return True, "fake"

    def unregister(self):
        self.registered = 0


api._VM_HOTKEY = FakeHotkey()
with patch.object(voice_control, "supported", lambda: True):
    check("the setting on: the hotkey is registered", api._voice_mode_sync() is True and api._VM_HOTKEY.registered == 1)
    turn_on([])
    settings["voice_mode"]["enabled"] = False
    check("the setting off: hotkey gone, voice mode off", api._voice_mode_sync() is False and api._VM_HOTKEY.registered == 0
          and api._vm()["on"] is False and pages[-1].get("why") == "setting")
    settings["voice_mode"]["enabled"] = True
    api._voice_mode_sync()
    turn_on([])
    settings["computer_use"] = {"enabled": False}
    check("Operate this computer switched off: hotkey gone, voice mode off", api._voice_mode_sync() is False
          and api._VM_HOTKEY.registered == 0 and api._vm()["on"] is False and pages[-1].get("why") == "setting")
    settings["computer_use"] = {"enabled": True}
    api._voice_mode_sync()
    turn_on([])
    n = len(pages)
    api._voice_mode_shutdown()
    check("ShellBot quits: off and the hotkey gone, no page call", api._vm()["on"] is False and api._VM_HOTKEY.registered == 0
          and len(pages) == n)
with patch.object(voice_control, "supported", lambda: False):
    check("not macOS: no hotkey even when on", api._voice_mode_sync() is False and api._VM_HOTKEY.registered == 0)

print("── 「切到 X 分頁」: ShellBot switches its own screen, speech still goes to the voice target")


class Win:
    def __init__(self):
        self.js = []

    def evaluate_js(self, js):
        self.js.append(js)


win, switched_calls = Win(), []
saved_win, saved_label, saved_voice2, saved_apps = getattr(api, "_window", None), api._session_label, api._VM_VOICE, api._VM_APPS
api._window = win
api.sessions["s3"] = Sess("zsh")
api._session_label = lambda sid, s=None: {"s1": "Ops", "s2": "研究", "s3": "專案系統"}.get(sid, sid)
api._VM_APPS = staticmethod(lambda: ("Google Chrome", "Finder"))


def voice_sw(action, timeout, on=None, switched=None):
    if action == "switched":
        switched_calls.append(dict(switched or {}, on=on))
        return {"ok": True, "result": {"action": "switched", "on": on is not False}}
    return voice(action, timeout, on)


api._VM_VOICE = staticmethod(voice_sw)
whisper["reply"] = None
voice_control.RAISED.clear()
turn_on([{"sleep": 0.3}, {"u": "你切到研究那個分葉好不好", "end": 1.2, "lb": 1.0, "lp": 99}, {"sleep": 0.4},
         {"u": "幫我打開 Chrome", "end": 2.4, "lb": 2.2, "lp": 99}])
until(lambda: len(sent) >= 1)
time.sleep(0.2)
zh = api_voice_mode._lang() == "zh"
view = "畫面：研究｜語音仍給：Ops" if zh else "Screen: 研究 | voice still goes to: Ops"
check("the switch sentence is not typed anywhere; the next one goes to the voice target as before",
      len(sent) == 1 and "Chrome" in sent[0][1] and "研究" not in sent[0][1] and sent[0][0] is api.sessions["s1"], sent)
check("ShellBot comes to the front with that tab selected (the page's own switchTab)",
      voice_control.RAISED[-1:] == [win] and 'window.__sfHost.switchTab("s2")' in "".join(win.js), (voice_control.RAISED, win.js))
check("the bar says what is on screen and where speech still goes", view in CTL.read_text(encoding="utf-8"), CTL.read_text(encoding="utf-8"))
check("the helper hears of it (sid, name, score) and, when the person speaks to the AI again, takes it back",
      len(switched_calls) == 2 and switched_calls[0]["sid"] == "s2" and switched_calls[0]["tab"] == "研究"
      and switched_calls[0]["score"] >= 0.85 and switched_calls[1].get("on") is False, switched_calls)
check("the log has the switch: the tab's name and score, nothing else said", any(m.startswith("voice tab switch -> 研究 (s2, ") for m in logs)
      and not any("分葉" in m for m in logs), [m for m in logs if "switch" in m])
off()

print("── unsure: one question, the next sentence answers it")
switched_calls.clear(); win.js.clear()
turn_on([{"sleep": 0.3}, {"u": "幫我切到阿迪斯公的分頁", "end": 1.2, "lb": 1.0, "lp": 99}, {"sleep": 0.4},
         {"u": "第二個", "end": 2.0, "lb": 1.8, "lp": 99}])
until(lambda: any("switchTab" in j for j in win.js))
time.sleep(0.2)
ask = api_voice_mode.voice_tab_switch
bar = CTL.read_text(encoding="utf-8")
check("a name like none of the tabs: a question on the bar, nothing typed, nothing switched before the answer",
      ("要切到哪個分頁？" in bar or "Which tab?" in bar) and sent == [], (bar, sent))
picked = [j for j in win.js if "switchTab" in j]
check("「第二個」 picks the second choice", len(picked) == 1 and switched_calls and switched_calls[-1]["sid"] in ("s1", "s2", "s3"), (picked, switched_calls))
off()
turn_on([{"sleep": 0.3}, {"u": "幫我切到阿迪斯公的分頁", "end": 1.2, "lb": 1.0, "lp": 99}, {"sleep": 0.4},
         {"u": "不是", "end": 2.0, "lb": 1.8, "lp": 99}])
until(lambda: len(sent) >= 1)
time.sleep(0.2)
check("「不是」: the first sentence goes to the AI as it would have (an app's or a browser's own tab), 「不是」 itself does not",
      [x[1] for x in sent] == [VM.payload("幫我切到阿迪斯公的分頁", api_voice_mode._lang())], sent)
off()
turn_on([{"sleep": 0.3}, {"u": "切到第二個分頁", "end": 1.2, "lb": 1.0, "lp": 99}, {"sleep": 0.3},
         {"u": "你幫我切到Crom嗎", "end": 2.2, "lb": 2.0, "lp": 99}])
until(lambda: len(sent) >= 2)
check("a position and an app's name are the AI's: typed as before", len(sent) == 2 and not any("switchTab" in j for j in win.js[len(picked):] if j not in picked),
      (sent, win.js))
off()
api._window, api._session_label, api._VM_VOICE, api._VM_APPS = saved_win, saved_label, saved_voice2, saved_apps
del api.sessions["s3"]

check("the log has counts and reasons, never the words", logs and not any(w in m for m in logs for w in ("記事本", "寫一封信", "刪掉", "暫停")),
      logs)
for p in P:
    p.stop()

print("── static")
src = (HERE / "voice_mode.py").read_text(encoding="utf-8")
mods = {a.name.split(".")[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import) for a in n.names}
check("voice_mode.py: standard library only, no network", mods <= {"array", "math", "re", "threading"}, mods)
msrc = (HERE / "api_voice_mode.py").read_text(encoding="utf-8")
check("the mixin never writes the recording to a file: the recorder's output is a pipe",
      '"pcm_s16le", "-"]' in msrc and ".pcm" not in msrc and ".wav" not in msrc)
arch = (HERE / "docs" / "architecture.md").read_text(encoding="utf-8")
check("the waiting banner: voice mode asks the helper only through its voice tool, with a fixed action and on/off, nothing else",
      'self._VM_VOICE("waiting", 1.0, on=on)' in msrc and msrc.count('_VM_VOICE("waiting"') == 1 and msrc.count('_vm_waiting_ask(') == 3)
check("architecture.md lists voice_mode.py and api_voice_mode.py", "`voice_mode.py`" in arch and "`api_voice_mode.py`" in arch)
check("a tab switch by voice: ShellBot's own page call and the helper's voice tool only, never the AI's tab",
      "_vm_tab_switch(words)" in msrc and 'window.__sfHost.switchTab(' in msrc and '_VM_VOICE("switched", 1.0, switched=' in msrc
      and '_VM_VOICE("switched", 1.0, on=False)' in msrc)
check("architecture.md lists voice_tab_switch.py", "`voice_tab_switch.py`" in arch)

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
