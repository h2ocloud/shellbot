#!/usr/bin/env python3
"""Live words from Apple's on-device recognition (apple_speech.py, macos/speech/sf-speech.swift).

  - apple_speech: the build's name follows the source; a test never uses or makes the account's build; a Mac older
    than 26 or without developer tools gets no build (and no "install the tools" dialog); Stream reads the JSON lines
    (volatile, final, sentences), tidies Apple's spaces, notices a missing language model, a program that never gets
    ready and one that hangs at the end
  - the microphone (api_voice): while Apple's words come, mic_partial returns them without asking whisper; when the
    recording stops Apple's whole text is the text, unless the person chose the second whisper pass or another speech
    backend, or Apple had no text: then whisper as before; a cancel stops sf-speech; the log has counts, never words
  - the voice hotkey uses Apple's whole text the same way
  - the real sf-speech (macOS 26+, developer tools, ffmpeg and the Meijia voice; skipped otherwise): built with the
    build script, it reads a recording as it is written, the first words within 1.5 s of speech, the whole text right
    after the end; with --gap two sentences come out one by one; a language without a model is an error at once

中文摘要：測 Apple 裝置端即時字：建置檔名跟原始碼走、測試不碰帳號裡的建置、沒有開發工具不建（不跳安裝視窗）；
即時字直接用 Apple 的、停止後用 Apple 的定稿，除非使用者選了 whisper 第二次轉或其他後端，或 Apple 沒有結果；
取消會收掉 sf-speech；log 只記次數不記字。真的 sf-speech 用合成語音測：1.5 秒內出第一批字、停頓切句。

Run: .venv/bin/python tests_apple_speech.py
"""
import json
import re
import os
import shutil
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
import apple_speech  # noqa: E402
import api_voice  # noqa: E402
import stt_server  # noqa: E402
import voice_control  # noqa: E402
from main import Api  # noqa: E402

passed = failed = skipped = 0


def check(name, ok, detail=""):
    global passed, failed
    passed += 1 if ok else 0
    failed += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if not ok and detail:
        print(f"         {str(detail)[:400]}")


def skip(name):
    global skipped
    skipped += 1
    print(f"  [SKIP] {name}")


def until(cond, timeout=20.0):   # only a failure waits this long; a busy computer can need seconds to start Python
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


TMP = Path(tempfile.mkdtemp(prefix="sf-apple-"))
ARGS = TMP / "args.json"
FAKE = TMP / "fake-sf-speech"
FAKE.write_text(f"""#!{sys.executable}
import json, os, sys, time
mode = os.environ.get("FAKE_SF_SPEECH", "ok")
open({str(ARGS)!r}, "w").write(json.dumps(sys.argv[1:]))
def out(o):
    print(json.dumps(o, ensure_ascii=False), flush=True)
if mode == "no_model":
    out({{"error": "no_model", "detail": "en-US"}})
    sys.exit(3)
if mode == "never_ready":
    time.sleep(30)
    sys.exit(0)
out({{"ready": True}})
out({{"v": "幫"}}); out({{"v": "幫我"}}); out({{"f": "幫我打開記事本 ，"}}); out({{"v": "然後"}})
if mode == "gap":
    out({{"u": "幫我打開記事本 ，然後寫信。", "lb": 0.4, "lp": 0.52}})
if mode == "hang":
    time.sleep(30)
for line in sys.stdin:
    if line.strip() == "stop":
        break
out({{"f": "然後寫信。"}})
out({{"done": True}})
""", encoding="utf-8")
FAKE.chmod(0o755)


def fake_stream(mode="ok", path="/tmp/x.pcm", **kw):
    os.environ["FAKE_SF_SPEECH"] = mode
    s = apple_speech.Stream(["--file", path, "--locale", "zh-TW"], str(FAKE), **kw)
    s.start()
    return s


print("── apple_speech: the build")
src1, src2 = TMP / "a.swift", TMP / "b.swift"
src1.write_text("print(1)\n")
src2.write_text("print(2)\n")
bins = TMP / "bins"
check("the build's name carries a hash of the source", apple_speech.built_path(bins, src1).name.startswith("sf-speech-")
      and apple_speech.built_path(bins, src1) != apple_speech.built_path(bins, src2))
check("a test never uses the account's build", apple_speech.binary() == "")
bins.mkdir()
b1 = apple_speech.built_path(bins, src1)
b1.write_text("#!/bin/sh\n")
b1.chmod(0o755)
with patch.object(apple_speech, "macos_major", lambda: 26):
    check("macOS 26 with the build there: its path", apple_speech.binary(bins, src1) == str(b1))
    check("…not when the source changed (an update): built again", apple_speech.binary(bins, src2) == "")
with patch.object(apple_speech, "macos_major", lambda: 15):
    check("macOS 15: no Apple live words", apple_speech.binary(bins, src1) == "")

runs, logs = [], []


def fake_run(cmd, **kw):
    runs.append(cmd)
    out = Path(cmd[1])
    out.write_text("#!/bin/sh\n")
    out.chmod(0o755)
    return types.SimpleNamespace(returncode=0, stdout="", stderr="")


bdir = TMP / "build"
bdir.mkdir()
(bdir / "sf-speech-oldversion").write_text("old")
with patch.object(apple_speech, "macos_major", lambda: 26):
    check("no developer tools: no build is started (no dialog)",
          apple_speech.build_in_background(logs.append, bdir, run=fake_run, tools=lambda: False) is False and not runs)
    started = apple_speech.build_in_background(logs.append, bdir, run=fake_run, tools=lambda: True)
    until(lambda: apple_speech._BUILDING.acquire(blocking=False) and (apple_speech._BUILDING.release() or True))
    check("with them: the build script, to this version's name", started and runs
          and runs[0] == [str(apple_speech.BUILD), str(apple_speech.built_path(bdir))], runs)
    check("…and the older build is removed", not (bdir / "sf-speech-oldversion").exists()
          and apple_speech.built_path(bdir).exists(), sorted(p.name for p in bdir.iterdir()))
    check("…logged", logs == ["sf-speech built"], logs)
    runs.clear()
    check("built already: nothing to do", apple_speech.build_in_background(None, bdir, run=fake_run, tools=lambda: True) is False
          and not runs)
with patch.object(apple_speech, "macos_major", lambda: 15):
    check("macOS 15: no build", apple_speech.build_in_background(None, TMP / "b15", run=fake_run, tools=lambda: True) is False)
check("a test never builds into the account", apple_speech.build_in_background(None, run=fake_run, tools=lambda: True) is False)

print("── apple_speech: words")
check("Apple's spaces around Chinese go", apple_speech.tidy("幫我打開記事本 ，然後 寫信 。") == "幫我打開記事本，然後寫信。")
check("…spaces between English words stay", apple_speech.tidy("打開 Google Chrome 瀏覽器") == "打開Google Chrome瀏覽器")
check("language: the interface's by default", apple_speech.locale_for("", "ja") == "ja-JP" and apple_speech.locale_for("auto", "en") == "en-US")
check("live words model: '' and 'apple' mean Apple, a whisper model means whisper",
      apple_speech.wanted("") and apple_speech.wanted("apple") and not apple_speech.wanted("small-q5_1")
      and not apple_speech.wanted("base"))
check("…the person's choice first; Chinese otherwise", apple_speech.locale_for("zh", "en") == "zh-TW"
      and apple_speech.locale_for("", "fr") == "zh-TW")

print("── Stream")
s = fake_stream(path="/tmp/rec.pcm")
check("the words so far, tidied", until(lambda: s.text() == "幫我打開記事本，然後"), s.text())
check("…the program got the recording and the language", json.loads(ARGS.read_text()) == ["--file", "/tmp/rec.pcm", "--locale", "zh-TW"])
check("…healthy, 4 updates, the first words timed", s.healthy() and s.updates == 4 and s.first_words > 0, (s.updates, s.first_words))
check("finish: the whole text", s.finish() == "幫我打開記事本，然後寫信。")
check("…and the program has ended", s.proc.poll() is not None)

s = fake_stream("no_model")
check("no model for the language: not healthy, the error kept", until(lambda: not s.healthy()) and s.error == "no_model", s.error)
check("…finish gives None (whisper instead)", s.finish() is None)

with patch.object(apple_speech, "READY_SECONDS", 0.3):
    s = fake_stream("never_ready")
    check("healthy while it starts", s.healthy())
    check("never ready: not healthy after READY_SECONDS", until(lambda: not s.healthy(), 2))
    s.stop()
    check("…stop ends it", until(lambda: s.proc.poll() is not None, 3))

s = fake_stream("hang")
t0 = time.time()
r = s.finish(timeout=0.5)
check("hangs at the end: finish gives None after its timeout, the program is ended", r is None and s.proc.poll() is not None
      and time.time() - t0 < 4, (r, time.time() - t0))

got = []
s = fake_stream("gap", on_sentence=got.append)
check("a sentence (--gap) reaches the callback, tidied", until(lambda: got == ["幫我打開記事本，然後寫信。"]), got)
check("…with the last burst of speech and the pause before it", s.burst == (0.4, 0.52), s.burst)
s.stop()
s = fake_stream("ok")
until(lambda: s.ready)
check("no burst yet: (-1, 99)", s.burst == (-1.0, 99.0), s.burst)
s.stop()

print("── the microphone")
api = Api()
logged = []


class Rec:
    def __init__(self):
        self.stdin = MagicMock()

    def poll(self):
        return None

    def wait(self, timeout=None):
        return 0


def recording(mode="ok"):
    pcm = TMP / f"sf_mic_{int(time.time() * 1000)}.pcm"
    pcm.write_bytes(b"\1\0" * 32000)           # 2 s
    api._mic_proc, api._mic_path = Rec(), str(pcm)
    api._mic_live_stats = {"n": 0, "ms": 0.0, "max": 0.0, "engine": "", "t0": time.time(), "first": 0.0, "empty": 0}
    api._mic_apple = fake_stream(mode, str(pcm))
    until(lambda: api._mic_apple.updates >= 4 or api._mic_apple.error)
    return pcm


asked = []
whisper = []
with patch.object(api_voice, "_dlog", lambda tag, msg: logged.append(msg)), \
        patch.object(stt_server, "resident", lambda *a, **k: asked.append(a) or "whisper 的字"), \
        patch.object(api, "_mic_transcribe_inject", lambda path, sid: whisper.append(path) or json.dumps({"ok": True, "via": "whisper"})):
    stt_server.configure()
    pcm = recording()
    r = json.loads(api.mic_partial())
    check("mic_partial: Apple's words, whisper not asked", r == {"ok": True, "text": "幫我打開記事本，然後", "model": "apple", "next": 150}
          and not asked, (r, asked))
    tw = []
    with patch.object(stt_server, "text_within", lambda budget, wav_path="", pcm=None, **k: tw.append((budget, wav_path)) or None):
        r = json.loads(api.mic_record_stop(""))
    check("stop, whisper gives nothing in 2 s: Apple's whole text is the text", r.get("text") == "幫我打開記事本，然後寫信。"
          and tw and tw[0][0] == 2.0 and tw[0][1].endswith(".wav") and not whisper, (r, tw, whisper))
    check("…the recording is gone", not pcm.exists() and not pcm.with_suffix(".wav").exists())
    check("…the log: Apple's update count, final length and that Apple's words went, never the words",
          any("updates via apple" in m for m in logged) and any(m.startswith("apple final: 13 chars") for m in logged)
          and any(m.startswith("text: Apple's words (whisper gave none") for m in logged)
          and not any("記事本" in m for m in logged), logged)
    recording()
    with patch.object(stt_server, "text_within", lambda budget, wav_path="", pcm=None, **k: "幫我打開 Chrome，然後寫信。"):
        r = json.loads(api.mic_record_stop(""))
    check("stop, the default: whisper writes the text (Apple only showed the live words)", r.get("text") == "幫我打開 Chrome，然後寫信。"
          and not whisper and any(m.startswith("text: whisper in") for m in logged), r)
    wl = [m for m in logged if m.startswith("text: whisper in")][-1:]
    check("…the log line counts letters (whisper's, Apple's, the share Apple also heard), never the words",
          wl and re.search(r"\(whisper 14 letters, Apple 11, shared 0\.57\)$", wl[0]) and "Chrome" not in wl[0] and "寫信" not in wl[0], wl)
    recording()
    with patch.object(stt_server, "text_within", lambda *a, **k: "幫我打開記事本，然後寫信。" + "接著把這份文件存到桌面，再寄給所有部門的同事們看看。"):
        r = json.loads(api.mic_record_stop(""))
    check("whisper gives far more than Apple heard (a made-up ending): Apple's words", r.get("text") == "幫我打開記事本，然後寫信。"
          and any("letters for 11" in m for m in logged), r)
    recording()
    with patch.object(stt_server, "text_within", lambda *a, **k: "幫我打開記事本，然後寫信。" + "然後再寫一封信給大家。" * 3):
        r = json.loads(api.mic_record_stop(""))
    check("whisper repeats a line (a loop): Apple's words, logged as made up", r.get("text") == "幫我打開記事本，然後寫信。"
          and any("whisper made up a sentence" in m for m in logged), r)
    recording()
    with patch.object(stt_server, "text_within", lambda *a, **k: "以下是繁體中文的句子。"):
        r = json.loads(api.mic_record_stop(""))
    check("whisper writes its prompt back: Apple's words, logged", r.get("text") == "幫我打開記事本，然後寫信。"
          and any("whisper wrote its prompt back" in m for m in logged), r)
    for made in ("(字幕製作:某某)", "幫我打開記事本，然後寫信。請不吝點讚訂閱轉發打賞支持明鏡與點點欄目", "Thank you for watching."):
        recording()
        logged.clear()
        with patch.object(stt_server, "text_within", lambda *a, made=made, **k: made):
            r = json.loads(api.mic_record_stop(""))
        check(f"whisper's made-up words ({made[:12]}…): Apple's words, the log says so", r.get("text") == "幫我打開記事本，然後寫信。"
              and any(m.startswith("text: Apple's words (whisper made up a sentence") for m in logged), (r, logged[-3:]))
    recording()
    with patch.object(stt_server, "text_within", lambda *a, **k: "幫我打開記事本 Notes，然後寫 meeting notes 的信。"):
        r = json.loads(api.mic_record_stop(""))
    check("…but some more than Apple (words Apple dropped): whisper's", r.get("text") == "幫我打開記事本 Notes，然後寫 meeting notes 的信。", r)
    recording()
    with patch.object(stt_server, "text_within", lambda *a, **k: "寫信。"):
        r = json.loads(api.mic_record_stop(""))
    check("whisper gives far fewer than Apple heard (part missing): Apple's words", r.get("text") == "幫我打開記事本，然後寫信。"
          and any("letters for 11" in m for m in logged[-3:]), r)
    stt_server.configure(live="apple")
    tw.clear()
    recording()
    with patch.object(stt_server, "text_within", lambda *a, **k: tw.append(a) or "不該用到"):
        r = json.loads(api.mic_record_stop(""))
    check("all Apple chosen: Apple's text, whisper not asked", r.get("text") == "幫我打開記事本，然後寫信。" and not tw, (r, tw))
    stt_server.configure()

    with patch.object(stt_server, "final_chosen", lambda *a: True):
        recording()
        r = json.loads(api.mic_record_stop(""))
    check("the person chose the second whisper pass: whisper's text", r.get("via") == "whisper" and len(whisper) == 1, (r, whisper))

    stt_server.configure(backend="remote")
    recording()
    r = json.loads(api.mic_record_stop(""))
    check("a remote speech backend chosen: that backend, not Apple", r.get("via") == "whisper" and len(whisper) == 2, r)
    stt_server.configure()

    pcm = recording("no_model")
    r = json.loads(api.mic_partial())
    check("no Apple model: the live words come from whisper", r.get("model") != "apple" and asked, r)
    r = json.loads(api.mic_record_stop(""))
    check("…and the text too", r.get("via") == "whisper" and len(whisper) == 3, r)

    stt_server.configure(live="small-q5_1")
    check("the person chose a whisper model: Apple is not started", api._mic_apple_start(str(TMP / "w.pcm")) is False
          and api._mic_apple is None)
    stt_server.configure(live="apple")
    with patch.object(apple_speech, "binary", lambda *a: str(FAKE)):
        os.environ["FAKE_SF_SPEECH"] = "ok"
        check("…'apple' (or nothing chosen) starts it", api._mic_apple_start(str(TMP / "w.pcm")) is True)
        api._mic_apple.stop()
    stt_server.configure()

    recording()
    proc = api._mic_apple.proc
    r = json.loads(api.mic_record_stop("", cancel=True))
    check("cancel: sf-speech is stopped, nothing transcribed", r.get("cancelled") and until(lambda: proc.poll() is not None)
          and len(whisper) == 3, r)

    recording()
    proc = api._mic_apple.proc
    api._mic_halt()
    check("any other stop (the hotkey's Esc, a timeout): sf-speech stopped too", until(lambda: proc.poll() is not None)
          and api._mic_apple is None)

print("── the voice hotkey")
reviewed = []
with patch.object(api_voice, "_dlog", lambda tag, msg: None), \
        patch.object(stt_server, "resident", lambda *a, **k: asked.append("hotkey") or "whisper 的字"), \
        patch.object(voice_control, "play_sound", lambda *a: None), \
        patch.object(api, "_vc_review", lambda cfg, text: reviewed.append(text)), \
        patch.object(api, "_vc_live", lambda on: None):
    asked.clear()
    recording()
    api._vc_stop({"target": "current"})
check("the hotkey's text is Apple's, whisper not asked", reviewed == ["幫我打開記事本，然後寫信。"] and not asked, (reviewed, asked))

print("── the app names for Apple (sf-speech --context-file)")
ctx_dir = TMP / "ctx"
with patch.object(apple_speech, "macos_major", lambda: 26):
    a = apple_speech.context_args(["Chrome", "Notes"], run_dir=ctx_dir)
    check("context_args: --context-file and a path", len(a) == 2 and a[0] == "--context-file" and Path(a[1]).is_file(), a)
    check("…one name per line, names only", Path(a[1]).read_text(encoding="utf-8") == "Chrome\nNotes\n")
    check("…the file is 0600 in a 0700 folder", oct(Path(a[1]).stat().st_mode & 0o777) == "0o600"
          and oct(ctx_dir.stat().st_mode & 0o777) == "0o700", (oct(Path(a[1]).stat().st_mode), oct(ctx_dir.stat().st_mode)))
    check("…the same names, the same file (two streams share it)", apple_speech.context_args(["Chrome", "Notes"], run_dir=ctx_dir) == a)
    b = apple_speech.context_args(["Safari"], run_dir=ctx_dir)
    check("other names: a new file, and only one list stays", b != a and not Path(a[1]).exists() and Path(b[1]).is_file()
          and len(list(ctx_dir.glob("context-*.txt"))) == 1)
    check("no names: no arguments", apple_speech.context_args([], run_dir=ctx_dir) == [])
    e = apple_speech.context_args(["Chrome", "Notes"], run_dir=ctx_dir, extra=["Docs", "分頁", "Chrome"])
    check("extra words (the open tabs, 「分頁」) come first, each word once",
          Path(e[1]).read_text(encoding="utf-8") == "Docs\n分頁\nChrome\nNotes\n", Path(e[1]).read_text(encoding="utf-8"))
    check("extra words alone are enough", len(apple_speech.context_args([], run_dir=ctx_dir, extra=["Docs"])) == 2)
    check("the Mac's own names by default: Chrome among them", "Chrome" in Path(apple_speech.context_args(run_dir=ctx_dir)[1]).read_text())
    check("in a test nothing is written unless the test names its folder", apple_speech.context_args() == [])
    with patch.object(apple_speech, "macos_major", lambda: 15):
        check("a Mac older than 26: no arguments", apple_speech.context_args(["Chrome"], run_dir=ctx_dir) == [])
    blocked = TMP / "afile"
    blocked.write_text("x")
    check("a folder that cannot be made: no arguments, no error", apple_speech.context_args(["Chrome"], run_dir=blocked / "sub") == [])
with patch.object(apple_speech, "binary", lambda *a: str(FAKE)), \
        patch.object(apple_speech, "context_args", lambda *a, **k: ["--context-file", "/x/names.txt"]):
    stt_server.configure(live="apple")
    os.environ["FAKE_SF_SPEECH"] = "ok"
    ARGS.unlink(missing_ok=True)
    started = api._mic_apple_start(str(TMP / "w.pcm"))
    until(ARGS.exists, 3)
    time.sleep(0.2)
    check("the microphone starts sf-speech with the names", started is True
          and json.loads(ARGS.read_text())[-2:] == ["--context-file", "/x/names.txt"], ARGS.read_text())
    api._mic_apple.stop()
    stt_server.configure()

print("── the real sf-speech")
ffmpeg = shutil.which("ffmpeg")
voice_ok = False
if ffmpeg and apple_speech.macos_major() >= 26 and apple_speech.dev_tools():
    p1, p2 = TMP / "p1.aiff", TMP / "p2.aiff"
    try:
        subprocess.run(["say", "-v", "Meijia", "-o", str(p1), "幫我打開記事本，然後寫一封信給大家"], check=True, timeout=30)
        subprocess.run(["say", "-v", "Meijia", "-o", str(p2), "明天早上十點在三樓會議室開會"], check=True, timeout=30)
        p3 = TMP / "p3.aiff"
        subprocess.run(["say", "-v", "Meijia", "-o", str(p3), "請準備第三季的報告。會後一起吃午餐。如果有人不能來，請在今天下班前告訴我。"],
                       check=True, timeout=30)
        voice_ok = p1.stat().st_size > 20000 and p2.stat().st_size > 20000
    except Exception:
        voice_ok = False
if not voice_ok:
    skip("the real sf-speech: needs macOS 26+, developer tools, ffmpeg and the Meijia voice")
else:
    real_dir = TMP / "real"
    exe = apple_speech.built_path(real_dir)
    b = subprocess.run([str(apple_speech.BUILD), str(exe)], capture_output=True, text=True, timeout=300)
    check("the build script builds it, signed ad-hoc", b.returncode == 0 and apple_speech.binary(real_dir) == str(exe)
          and "adhoc" in subprocess.run(["codesign", "-dv", str(exe)], capture_output=True, text=True).stderr, b.stderr[-300:])
    one = TMP / "one.wav"
    subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-i", str(p1), "-ar", "16000", "-ac", "1", str(one)], check=True)
    rec = TMP / "rec.pcm"
    rec.write_bytes(b"")
    ff = subprocess.Popen([ffmpeg, "-loglevel", "error", "-re", "-i", str(one), "-ac", "1", "-ar", "16000",
                           "-flush_packets", "1", "-f", "s16le", "-acodec", "pcm_s16le", "-y", str(rec)],
                          stdin=subprocess.DEVNULL)
    t0 = time.time()
    s = apple_speech.Stream(["--file", str(rec), "--locale", "zh-TW"], str(exe))
    s.start()
    until(lambda: s.text() != "" or s.error, 6)
    first = time.time() - t0
    check("it reads the recording as it is written: the first words within 1.5 s", s.text() != "" and first <= 1.5,
          (round(first, 2), s.error))
    ff.wait(timeout=30)
    t1 = time.time()
    whole = s.finish()
    check("the whole text right after the end (under 1 s), the words right", whole and "記事本" in whole
          and time.time() - t1 < 1.0, (whole, round(time.time() - t1, 2)))
    names = TMP / "names.txt"
    names.write_text("Chrome\nNotes\nGitHub\n", encoding="utf-8")
    pcm1 = subprocess.run([ffmpeg, "-loglevel", "error", "-i", str(p1), "-ar", "16000", "-ac", "1", "-f", "s16le", "-"],
                          capture_output=True, check=True).stdout
    for label, extra in (("with a names file", ["--context-file", str(names)]),
                         ("a names file that is missing is no names", ["--context-file", str(TMP / "none.txt")])):
        s = apple_speech.Stream(["--stdin", "--locale", "zh-TW"] + extra, str(exe), stdin=subprocess.PIPE)
        s.start()
        s.proc.stdin.write(pcm1)
        s.proc.stdin.close()
        s.done.wait(20)
        check(f"--context-file, {label}: still ready, the words right, done", s.ready and not s.error and "記事本" in s.text(),
              (s.error, s.text()))
    two = TMP / "two.pcm"
    subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-f", "lavfi", "-t", "1", "-i", "anullsrc=r=16000:cl=mono",
                    "-i", str(p1), "-f", "lavfi", "-t", "1.5", "-i", "anullsrc=r=16000:cl=mono", "-i", str(p2),
                    "-f", "lavfi", "-t", "1.2", "-i", "anullsrc=r=16000:cl=mono",
                    "-filter_complex", "[1]aresample=16000,aformat=channel_layouts=mono[a];[3]aresample=16000,aformat=channel_layouts=mono[b];[0][a][2][b][4]concat=n=5:v=0:a=1",
                    "-ar", "16000", "-ac", "1", "-f", "s16le", str(two)], check=True)
    feeder = subprocess.Popen([ffmpeg, "-loglevel", "error", "-re", "-f", "s16le", "-ar", "16000", "-ac", "1", "-i", str(two),
                               "-f", "s16le", "-"], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
    said = []
    s = apple_speech.Stream(["--stdin", "--locale", "zh-TW", "--gap", "0.8"], str(exe), on_sentence=said.append,
                            stdin=feeder.stdout)
    s.start()
    feeder.stdout.close()
    until(lambda: len(said) >= 1, 15)
    one_at = len(said)
    feeder.wait(timeout=30)
    s.done.wait(10)
    check("--gap: the first sentence comes out on its own, after its pause", one_at == 1 and "記事本" in said[0], said)
    check("…then the second", len(said) == 2 and "會議室" in said[1], said)
    lb, lp = s.burst
    check("…each with its last burst of speech (seconds) and the pause before it", 0 < lb < 5 and 0 < lp <= 99, s.burst)
    pcm3 = subprocess.run([ffmpeg, "-loglevel", "error", "-i", str(p3), "-ar", "16000", "-ac", "1", "-f", "s16le", "-"],
                          capture_output=True, check=True).stdout
    s = apple_speech.Stream(["--stdin", "--locale", "zh-TW"], str(exe), stdin=subprocess.PIPE)
    s.start()
    s.proc.stdin.write(pcm3)
    s.proc.stdin.close()
    s.done.wait(20)
    whole = s.text()
    check("several sentences: the closing mark comes once, not twice (Apple gave 。。, 12/17)", whole and not whole.endswith("。。")
          and "下班前告訴我" in whole, whole)
    r = subprocess.run([str(exe), "--stdin", "--locale", "xx-XX"], input=b"", capture_output=True, timeout=20)
    check("a language without a model: an error at once, nothing downloaded",
          json.loads(r.stdout.decode().splitlines()[0]).get("error") == "no_model", r.stdout[:200])

shutil.rmtree(TMP, ignore_errors=True)
print(f"Results: {passed} passed, {failed} failed, {skipped} skipped")
sys.exit(1 if failed else 0)
