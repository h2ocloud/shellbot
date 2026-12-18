#!/usr/bin/env python3
"""The resident speech engine (stt_server.py): its safety and its lifecycle.

With a fake whisper-server (a small Python HTTP server that answers only under the token path):
  - start: 127.0.0.1, a random port, the token path; a pidfile with the watchdog's pid and the token
  - transcribe: the text comes back on one line (markers out, no space between Chinese lines); None without a binary;
    a proxy in the environment is not used for 127.0.0.1
  - idle: it stops by itself and removes its pidfile
  - ShellBot dies without quitting: the watchdog ends the server within a few seconds
  - stale cleanup: a pidfile naming someone else's process (no whisper-server, or another token) ends nothing
  - stop_all ends every engine
  - download: kept only when the size and sha256 match; no .part left either way
  - which model and language: the best installed live model, the final pass only when chosen, zh gets the prompt
With the real whisper-server and base model (skipped when absent): no route answers without the token, /load included.

中文摘要：常駐語音引擎的安全和生命週期測試。用假的 whisper-server 測：只聽本機＋token 路徑、閒置自關、ShellBot 死掉
看門狗收掉、殘留只殺核對過的、下載只留 sha256 相符的。有真的 whisper-server 時加測：沒 token 打 /load 等都是 404。

Run: .venv/bin/python tests_stt_server.py
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import stt_server  # noqa: E402

passed = failed = skipped = 0


def check(name, ok, detail=""):
    global passed, failed
    passed += 1 if ok else 0
    failed += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if not ok and detail:
        print(f"         {str(detail)[:400]}")


def skip(name, why):
    global skipped
    skipped += 1
    print(f"  [SKIP] {name}: {why}")


def wait_for(cond, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return cond()


def gone(pid):
    try:
        os.kill(pid, 0)
        return False
    except ProcessLookupError:
        return True
    except PermissionError:
        return False


def get(url, method="GET"):
    req = urllib.request.Request(url, method=method, data=b"" if method == "POST" else None)
    try:
        with stt_server._NO_PROXY.open(req, timeout=3) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:
        return str(e)


tmp = Path(tempfile.mkdtemp(prefix="sf-stt-srv-"))
FAKE = tmp / "bin" / "fake-whisper-server"
FAKE.parent.mkdir()
FAKE.write_text(f"""#!{sys.executable}
import sys, http.server
a = sys.argv[1:]
port, path = int(a[a.index("--port") + 1]), a[a.index("--request-path") + 1]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def answer(self, code, body=b""):
        self.send_response(code); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        self.answer(200 if self.path == path + "/" else 404)
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); self.rfile.read(n)
        if self.path == path + "/inference":
            self.answer(200, "我打開記事本，\\n然後寫一封信。\\n[BLANK_AUDIO]\\n".encode())
        else:
            self.answer(404)
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
""", encoding="utf-8")
FAKE.chmod(0o755)
wav = tmp / "a.wav"
wav.write_bytes(b"RIFF" + b"\0" * 2000)
model = tmp / "models" / "ggml-fake.bin"
model.parent.mkdir()
model.write_bytes(b"model")
run = tmp / "run"

if sys.platform == "win32":
    print("whisper-server is not used on Windows: only the pure parts")
else:
    print("── start, routes, transcribe")
    e = stt_server.Engine(str(model), run, binary=str(FAKE), idle=60)
    check("it starts", e.start())
    info = json.loads(e.pidfile.read_text())
    check("a pidfile with the watchdog's pid and the token", info["pid"] == e.proc.pid and info["token"] == e.token
          and len(e.token) >= 24, info)
    cmd = stt_server._command_line(e.proc.pid)
    check("bound to 127.0.0.1 with the token path", "--host 127.0.0.1" in cmd and f"--request-path /{e.token}" in cmd, cmd)
    check("nothing answers without the token", all(get(f"http://127.0.0.1:{e.port}{r}", m) == 404
                                                   for r in ("/", "/inference", "/load") for m in ("GET", "POST")))
    with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9"}):
        text = e.transcribe(str(wav), language="zh", prompt=stt_server.ZH_PROMPT)
    check("the text comes back on one line, markers out (a proxy in the environment is not used)",
          text == "我打開記事本，然後寫一封信。", text)
    check("start again is the same server", e.start() and stt_server._command_line(e.proc.pid) == cmd)
    pid = e.proc.pid
    pub = e.public
    e.stop()
    check("stop ends the watchdog and the server, and removes the pidfile and its empty public folder",
          wait_for(lambda: gone(pid), 3) and not e.pidfile.exists() and not e.alive() and pub and not Path(pub).exists())

    print("── a server that will not start")
    bad = tmp / "bin" / "broken-whisper-server"
    bad.write_text("#!/bin/sh\nexit 1\n")
    bad.chmod(0o755)
    e = stt_server.Engine(str(model), run, binary=str(bad), ready_seconds=2)
    t0 = time.time()
    first = e.start()
    t1 = time.time()
    second = e.start()
    check("a failed start gives up, and the next try within a minute returns at once (whisper-cli meanwhile)",
          not first and not second and time.time() - t1 < 0.2 and not e.pidfile.exists(), (first, second, t1 - t0))

    print("── no binary")
    check("transcribe gives None without whisper-server (the caller uses whisper-cli)",
          stt_server.Engine(str(model), run, binary="").transcribe(str(wav)) is None)

    print("── idle")
    e = stt_server.Engine(str(model), run, binary=str(FAKE), idle=0.4)
    e.start()
    pid = e.proc.pid
    check("it stops by itself when idle and removes its pidfile",
          wait_for(lambda: gone(pid) and not e.pidfile.exists(), 4))
    check("and starts again on the next request", e.transcribe(str(wav)) == "我打開記事本，然後寫一封信。")
    e.stop()

    print("── ShellBot dies without quitting")
    owner = subprocess.Popen(["sleep", "60"])
    e = stt_server.Engine(str(model), run, binary=str(FAKE), idle=600, owner_pid=owner.pid)
    e.start()
    port = e.port
    owner.kill()
    owner.wait()
    check("the watchdog ends the server within a few seconds",
          wait_for(lambda: not isinstance(get(f"http://127.0.0.1:{port}/{e.token}/"), int), 8)
          and wait_for(lambda: e.proc.poll() is not None, 3))
    e.stop()

    print("── stale cleanup")
    other = subprocess.Popen(["sleep", "60"], start_new_session=True)
    pf = run / "stt-server-x.json"
    pf.write_text(json.dumps({"pid": other.pid, "token": "t" * 32}))
    check("a pidfile naming a process that is not whisper-server ends nothing", not stt_server.clean_stale(pf)
          and other.poll() is None and not pf.exists())
    other.kill()
    other.wait()
    a = stt_server.Engine(str(model), run, binary=str(FAKE), idle=600)
    a.start()
    pf.write_text(json.dumps({"pid": a.proc.pid, "token": "another-token-of-24-chars"}))
    check("a whisper-server with another token is left alone", not stt_server.clean_stale(pf) and a.alive())
    pf.write_text(json.dumps({"pid": a.proc.pid, "token": a.token}))
    check("the one its pidfile names (command line and token match) is ended",
          stt_server.clean_stale(pf) and wait_for(lambda: a.proc.poll() is not None, 3))
    a.stop()
    pf.write_text("not json")
    check("a broken pidfile is removed", not stt_server.clean_stale(pf) and not pf.exists())

    print("── stop_all")
    with patch.object(stt_server, "server_binary", return_value=str(FAKE)):
        m2 = tmp / "models" / "ggml-fake2.bin"
        m2.write_bytes(b"m")
        e1, e2 = stt_server.engine(str(model), run), stt_server.engine(str(m2), run)
        e1.start()
        e2.start()
        check("one engine per model file", stt_server.engine(str(model), run) is e1 and e1 is not e2)
        stt_server.stop_all()
        check("stop_all ends them all", not e1.alive() and not e2.alive() and not list(run.glob("stt-server-*.json")))

print("── download")


class Resp:
    def __init__(self, data):
        self.data, self.at = data, 0

    def read(self, n):
        out = self.data[self.at:self.at + n]
        self.at += n
        return out

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


good = b"x" * 3000
mdir = tmp / "dl"
with patch.dict(stt_server.MODELS, {"t": {"file": "ggml-t.bin", "size": len(good),
                                          "sha256": hashlib.sha256(good).hexdigest()}}):
    seen = []
    path = stt_server.download("t", mdir, progress=lambda d, t: seen.append(d), opener=lambda u, timeout: Resp(good))
    check("a matching download is kept, with progress", Path(path).read_bytes() == good and seen[-1] == len(good))
    Path(path).unlink()
    for name, data in (("a checksum mismatch", b"y" * 3000), ("a short file", b"x" * 10), ("a longer file", good + b"z")):
        try:
            stt_server.download("t", mdir, opener=lambda u, timeout, d=data: Resp(d))
            ok = False
        except ValueError:
            ok = True
        check(f"{name} raises and keeps nothing (no .part either)", ok and not any(mdir.iterdir()),
              [p.name for p in mdir.iterdir()])
try:
    stt_server.download("nope", mdir)
    check("an unknown model raises", False)
except ValueError:
    check("an unknown model raises", True)
check("every pinned model has a 64-hex sha256 and a size", all(len(m["sha256"]) == 64 and m["size"] > 10 ** 8
                                                              for m in stt_server.MODELS.values()))

print("── which model, which language")
md = tmp / "pick"
md.mkdir()
with patch.object(stt_server, "BASE_FALLBACKS", ()):
    check("nothing installed: no live model", stt_server.live_model("", md) == ("", ""))
    with patch.dict(stt_server.MODELS, {"base": {**stt_server.MODELS["base"], "size": 4},
                                        "small-q5_1": {**stt_server.MODELS["small-q5_1"], "size": 5},
                                        "large-v3-turbo-q5_0": {**stt_server.MODELS["large-v3-turbo-q5_0"], "size": 6}}):
        (md / "ggml-base.bin").write_bytes(b"bbbb")
        check("only base: base", stt_server.live_model("", md)[0] == "base")
        (md / "ggml-small-q5_1.bin").write_bytes(b"sss")
        check("a partial small-q5_1 (wrong size) is not used", stt_server.live_model("", md)[0] == "base")
        (md / "ggml-small-q5_1.bin").write_bytes(b"sssss")
        check("small-q5_1 installed: it is the default", stt_server.live_model("", md)[0] == "small-q5_1")
        check("base when the person chose base", stt_server.live_model("base", md)[0] == "base")
        check("no final pass unless chosen", stt_server.final_model("", md) == ("", ""))
        check("the chosen final model only when installed", stt_server.final_model("large-v3-turbo-q5_0", md) == ("", ""))
        (md / "ggml-large-v3-turbo-q5_0.bin").write_bytes(b"tttttt")
        check("chosen and installed: the final pass", stt_server.final_model("large-v3-turbo-q5_0", md)[0]
              == "large-v3-turbo-q5_0")
    with patch.dict(stt_server.MODELS, {"base": {**stt_server.MODELS["base"], "size": 4},
                                        "small-q5_1": {**stt_server.MODELS["small-q5_1"], "size": 5},
                                        "medium-q5_0": {**stt_server.MODELS["medium-q5_0"], "size": 7}}):
        (md / "ggml-medium-q5_0.bin").write_bytes(b"mmmmmmm")
        check("medium-q5_0 installed: it is the default (the person downloaded it in Settings)",
              stt_server.live_model("", md)[0] == "medium-q5_0")
        check("…small-q5_1 when the person chose it", stt_server.live_model("small-q5_1", md)[0] == "small-q5_1")
        (md / "ggml-medium-q5_0.bin").unlink()
NAMES = ["Chrome", "Safari", "Finder", "Notes"]
zh = stt_server.language_for("", "zh", NAMES)
check("Chinese interface: zh, the traditional prompt first, then the app names",
      zh[0] == "zh" and zh[1] == stt_server.ZH_PROMPT + "常用 App：Chrome、Safari、Finder、Notes。", zh)
check("English interface: en, the names alone", stt_server.language_for("", "en", NAMES) == ("en", "Apps: Chrome, Safari, Finder, Notes."))
check("Japanese: its language, no prompt", stt_server.language_for("", "ja", NAMES) == ("ja", ""))
check("the setting wins; auto has no prompt", stt_server.language_for("auto", "zh", NAMES) == ("auto", "")
      and stt_server.language_for("en", "zh", NAMES)[0] == "en"
      and stt_server.language_for("zh", "en", NAMES)[1].startswith(stt_server.ZH_PROMPT))
check("an unknown setting or interface: auto", stt_server.language_for("xx", "", NAMES) == ("auto", ""))
check("no names: Chinese keeps exactly the old prompt", stt_server.language_for("", "zh", []) == ("zh", stt_server.ZH_PROMPT)
      and stt_server.language_for("", "en", []) == ("en", ""))
many = [f"Application number {i}" for i in range(100)]
hint = stt_server.app_hint("zh", many)
check("the hint is bounded: names and characters", hint.count("、") + 1 <= stt_server.HINT_NAMES
      and len(hint) <= stt_server.HINT_CHARS + 20, (len(hint), hint))
check("…and the prompt stays far under whisper's 224 tokens (<= 1 token per character, 300 chars max)",
      len(stt_server.language_for("", "zh", many)[1]) <= 200)
real_hint = stt_server.language_for("", "zh")[1]
check("the Mac's own names: this app's own names, then the common ones",
      real_hint.startswith(stt_server.ZH_PROMPT + "常用 App：ShellBot、ShellFrame、Chrome、Safari"), real_hint)
check("Chinese keeps English names in letters (the prompt says they are mixed in)", "英文名稱" in stt_server.ZH_PROMPT
      and stt_server.ZH_PROMPT.startswith("以下是繁體中文"))
TABS = ["Research", "Docs", "Codex"]
check("the open tabs' names come between the prompt and the app names",
      stt_server.language_for("", "zh", NAMES, TABS)[1] == stt_server.ZH_PROMPT + "分頁：Research、Docs、Codex。常用 App：Chrome、Safari、Finder、Notes。")
check("English: tabs, then apps", stt_server.language_for("", "en", NAMES, TABS)[1] == "Tabs: Research, Docs, Codex. Apps: Chrome, Safari, Finder, Notes.")
check("Japanese and auto: still no prompt", stt_server.language_for("", "ja", NAMES, TABS) == ("ja", "")
      and stt_server.language_for("auto", "zh", NAMES, TABS) == ("auto", ""))
try:
    stt_server.set_tabs(["Docs", "  Docs  ", "", "a\x07b", "Codex", "x" * 40] + [f"T{i}" for i in range(20)])
    kept = stt_server.tab_hint("zh")
    check("set_tabs: spaces folded, duplicates and unprintable names dropped, each name cut, few names, short",
          kept.startswith("分頁：Docs、Codex、" + "x" * stt_server.TAB_NAME_CHARS)
          and len(stt_server._TABS) <= stt_server.TAB_NAMES and len("、".join(stt_server._TABS)) <= stt_server.TAB_CHARS, kept)
    check("set_tabs feeds language_for", "分頁：Docs" in stt_server.language_for("", "zh", NAMES)[1])
    check("with many tabs and many names the prompt stays short (<= 260 characters)",
          len(stt_server.language_for("", "zh", many)[1]) <= 260)
    stt_server.set_tabs([])
    check("no tabs: no tab clause", stt_server.language_for("", "zh", NAMES)[1] == stt_server.ZH_PROMPT + "常用 App：Chrome、Safari、Finder、Notes。")
finally:
    stt_server.set_tabs([])

print("── the real whisper-server (if installed)")
real, base = stt_server.server_binary(), stt_server.model_path("base")
if not (real and base):
    skip("routes of the real server", "no whisper-server or base model here")
else:
    e = stt_server.Engine(base, run, binary=real, idle=60)
    if not e.start():
        check("the real whisper-server starts", False)
    else:
        u = f"http://127.0.0.1:{e.port}"
        res = {(r, m): get(u + r, m) for r in ("/", "/inference", "/load", "/index.html") for m in ("GET", "POST")}
        check("real server: every route without the token is 404, /load included", set(res.values()) == {404}, res)
        check("real server: /load exists only under the token", get(f"{u}/{e.token}/load", "POST") != 404)
        out = subprocess.run(["ps", "-o", "command=", "-p", str(e.proc.pid)], capture_output=True, text=True).stdout
        check("real server: bound to 127.0.0.1", "--host 127.0.0.1" in out)
        if shutil.which("say") and shutil.which("ffmpeg"):
            a = tmp / "say.aiff"
            subprocess.run(["say", "-o", str(a), "Open the notes app."], timeout=30)
            w = tmp / "say.wav"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(a), "-ac", "1", "-ar", "16000", str(w)],
                           timeout=30)
            text = e.transcribe(str(w), language="en") or ""
            check("real server: it transcribes", "note" in text.lower(), text)
        e.stop()

shutil.rmtree(tmp, ignore_errors=True)
print("── the text: whisper's, within 2 s")
import io as _io  # noqa: E402
import wave as _wave  # noqa: E402
w = _wave.open(_io.BytesIO(stt_server.wav_bytes(b"\1\0" * 16000)))
check("wav_bytes: 16 kHz mono 16-bit, in memory", (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()) == (16000, 1, 2, 16000))
stt_server.configure()
check("the default: whisper writes the text", stt_server.text_by_whisper() is True)
stt_server.configure(live="apple")
check("all Apple: it does not", stt_server.text_by_whisper() is False)
stt_server.configure(live="small-q5_1")
check("a whisper model chosen: whisper", stt_server.text_by_whisper() is True)
stt_server.configure()
mdir = Path(tempfile.mkdtemp(prefix="sf-tw-"))
with open(mdir / stt_server.MODELS["small-q5_1"]["file"], "wb") as f:   # sparse: the full size, no disk
    f.seek(stt_server.MODELS["small-q5_1"]["size"] - 1)
    f.write(b"\0")
check("text_model: the best installed live model when nothing else is chosen", stt_server.text_model(mdir).endswith("ggml-small-q5_1.bin"))
check("…none installed: ''", stt_server.text_model(Path(tempfile.mkdtemp())) == "")


class SlowEngine:
    def __init__(self, delay, reply):
        self.delay, self.reply, self.got = delay, reply, []

    def transcribe(self, wav_path, lang, prompt, timeout=120, data=None):
        self.got.append((wav_path, data))
        time.sleep(self.delay)
        return self.reply


real_engine, real_bin = stt_server.engine, stt_server.server_binary
try:
    stt_server.server_binary = lambda: "/x/whisper-server"
    fast = SlowEngine(0.05, "打開 Chrome。")
    stt_server.engine = lambda path, run_dir, **kw: fast
    r = stt_server.text_within(2.0, pcm=b"\1\0" * 8000, model_dir=mdir, run_dir=str(mdir))
    check("in time: whisper's words; the audio goes as .wav bytes, no file", r == "打開 Chrome。" and fast.got[0][0] == ""
          and fast.got[0][1][:4] == b"RIFF", (r, fast.got[:1]))
    slow = SlowEngine(1.5, "太晚了")
    stt_server.engine = lambda path, run_dir, **kw: slow
    t0 = time.time()
    r = stt_server.text_within(0.4, pcm=b"\1\0" * 8000, model_dir=mdir, run_dir=str(mdir))
    check("late: None after the budget, nothing waits for it", r is None and time.time() - t0 < 0.8, (r, time.time() - t0))
    stt_server.engine = lambda path, run_dir, **kw: SlowEngine(0, "")
    check("an empty answer is None", stt_server.text_within(1.0, pcm=b"\1\0" * 800, model_dir=mdir, run_dir=str(mdir)) is None)
    stt_server.engine = lambda path, run_dir, **kw: fast
    check("in a test, nothing starts unless the test names its run_dir", os.environ.get("SHELLFRAME_TESTS") != "1"
          or stt_server.text_within(1.0, pcm=b"\1\0" * 800, model_dir=mdir) is None)
    check("no whisper-server: None", (setattr(stt_server, "server_binary", lambda: "") or
                                      stt_server.text_within(1.0, pcm=b"\1\0" * 800, model_dir=mdir, run_dir=str(mdir))) is None)
finally:
    stt_server.engine, stt_server.server_binary = real_engine, real_bin

print("── a short audio window for medium (whisper.cpp audio_ctx)")
med = str(tmp / "elsewhere" / "ggml-medium-q5_0.bin")
secs = lambda x: stt_server.wav_bytes(b"\0\0" * int(16000 * x))
check("medium, a 2 s sentence: 512 (10.24 s, twice the sentence plus 2 s fits)", stt_server.audio_ctx(med, secs(2.0)) == 512)
check("…4.2 s: 768; 6.5 s: 768; 7 s: 1024", [stt_server.audio_ctx(med, secs(x)) for x in (4.2, 6.5, 7.0)] == [768, 768, 1024])
check("…9.3 s and longer: 0 (the full 30 s)", stt_server.audio_ctx(med, secs(9.3)) == 0 and stt_server.audio_ctx(med, secs(40)) == 0)
check("other models: 0 (small, base, turbo: not measured with it)",
      all(stt_server.audio_ctx(str(tmp / stt_server.MODELS[n]["file"]), secs(2.0)) == 0 for n in ("small-q5_1", "base", "large-v3-turbo-q5_0")))
check("bytes that are not a .wav, or none: 0", stt_server.audio_ctx(med, b"RIFF" + b"\0" * 40) == 0 and stt_server.audio_ctx(med, b"") == 0
      and stt_server.audio_ctx("", secs(2.0)) == 0)
src_stt = (Path(__file__).resolve().parent / "stt_server.py").read_text(encoding="utf-8")
check("transcribe sends audio_ctx only when there is one", 'ctx = audio_ctx(self.model, data)' in src_stt
      and 'fields["audio_ctx"] = str(ctx)' in src_stt.split("def transcribe(")[1].split("def _idle_watch(")[0])
check("the live choices: medium first, then small, then base; only medium has the short window",
      stt_server.LIVE_CHOICES == ("medium-q5_0", "small-q5_1", "base")
      and [n for n, m in stt_server.MODELS.items() if m.get("short_ctx")] == ["medium-q5_0"])

print("── made-up words")
for t in ("(字幕製作:某某)", "字幕:某某", "(字幕:Zoom)", "字幕由 Amara.org 社群提供", "請不吝點贊訂閱轉發打賞支持明鏡與點點欄目",
          "Thank you for watching!", "thanks for watching", "Please subscribe", "謝謝大家的觀看", "谢谢观看", "(音樂)", "【掌聲】", "[Music]",
          "(在)下方,請看下方的影片。", "請看下面的影片", "下方的视频",
          "(在)下方,請看下方的影片。(在)下方,請看下方的影片。(在)下方,請看下方的影片。",
          "我們下次見。我們下次見。我們下次見。", "Bye bye, bye bye, bye bye",
          "請在下方留言中按個讚：。", "請在下面留言給我解釋一下。", "記得訂閱我的頻道", "歡迎留言分享", "多謝您的觀看", "感謝各位的觀賞",
          "記得按讚和開啟小鈴鐺", "點個讚再走"):
    check(f"made up: {t}", stt_server.made_up(t))
for t in ("幫我打開字幕", "打開 YouTube 訂閱這個頻道", "幫我打開 Chrome，然後搜尋 weather", "把(這個)檔案存起來", "謝謝", "", "  ",
          "字幕檔放到 Downloads", "好的，好的，好的", "往下捲，往下捲", "停停停", "幫我開 Chrome。幫我開 Chrome。",
          "切到研究那個分頁", "打開影片資料夾", "幫我分享這個連結給設計", "把下面那個檔案刪掉", "點一下確定", "按一下送出",
          "留言給設計說我晚點回", "打開通知中心"):
    check(f"said: {t!r}", not stt_server.made_up(t))

print("── the prompt stays under whisper.cpp's limit (it drops the beginning past 224 tokens)")
import struct, whisper_tokens
byte_model = Path(tempfile.mkdtemp(prefix="sf-bytes-")) / "ggml-bytes.bin"
with open(byte_model, "wb") as f:      # every token is one byte: the count is the prompt's UTF-8 length
    f.write(struct.pack("<I", 0x67676D6C) + struct.pack("<11i", 256, 1500, 384, 6, 4, 448, 384, 6, 4, 80, 1)
            + struct.pack("<2i", 1, 1) + b"\0" * 4 + struct.pack("<i", 256))
    for b in range(256):
        f.write(struct.pack("<I", 1) + bytes([b]))
CJK = ["網路銀行轉帳", "螢幕錄影工具", "影像編輯軟體", "雲端硬碟同步", "視訊會議系統", "電子郵件管理", "行事曆提醒", "筆記本整理"]
short = stt_server.language_for("", "zh", NAMES, ["研究", "文件"], path=str(byte_model))[1]
check("a prompt under the limit is unchanged", short == stt_server.language_for("", "zh", NAMES, ["研究", "文件"])[1], short)
long_ = stt_server.language_for("", "zh", CJK, ["研究", "文件"], path=str(byte_model))[1]
full = stt_server.language_for("", "zh", CJK, ["研究", "文件"])[1]
check("over the limit: app names go from the end, the first sentence and the tabs stay",
      len(full.encode()) > stt_server.PROMPT_TOKENS and len(long_.encode()) <= stt_server.PROMPT_TOKENS
      and long_.startswith(stt_server.ZH_PROMPT + "分頁：研究、文件。常用 App：網路銀行轉帳") and long_.count("、") < full.count("、"),
      (len(full.encode()), len(long_.encode()), long_))
saved_limit = stt_server.PROMPT_TOKENS
try:
    stt_server.PROMPT_TOKENS = len((stt_server.ZH_PROMPT + "分頁：研究。").encode())
    tight = stt_server.language_for("", "zh", CJK, ["研究", "文件"], path=str(byte_model))[1]
    check("then tab names from the end", tight == stt_server.ZH_PROMPT + "分頁：研究。", tight)
    stt_server.PROMPT_TOKENS = 5
    check("the first sentence is never dropped", stt_server.language_for("", "zh", CJK, ["研究"], path=str(byte_model))[1]
          == stt_server.ZH_PROMPT)
finally:
    stt_server.PROMPT_TOKENS = saved_limit
check("a model whose vocabulary cannot be read: the prompt as before",
      stt_server.language_for("", "zh", CJK, ["研究"], path="/nonexistent/model.bin")[1]
      == stt_server.language_for("", "zh", CJK, ["研究"])[1])
check("Japanese and auto stay without a prompt", stt_server.language_for("", "ja", CJK, ["研究"], path=str(byte_model)) == ("ja", ""))
real_model = stt_server.model_path("small-q5_1")
if real_model:
    real_prompt = stt_server.language_for("", "zh", None, ["研究", "文件", "設計", "財務", "系統", "會議"], path=real_model)[1]
    n_real = whisper_tokens.count(real_prompt, real_model)
    check("the real model and this Mac's app names: the prompt is at most PROMPT_TOKENS tokens", n_real <= stt_server.PROMPT_TOKENS, n_real)
    cjk_prompt = stt_server.language_for("", "zh", CJK * 3, ["研究", "文件"], path=real_model)[1]
    check("…and Chinese app names that would pass 224 tokens are cut to fit, the first sentence kept",
          whisper_tokens.count(cjk_prompt, real_model) <= stt_server.PROMPT_TOKENS and cjk_prompt.startswith(stt_server.ZH_PROMPT))
else:
    skip("real model prompt size", "no small-q5_1 here")

print("── whisper writing its prompt back")
try:
    stt_server.set_tabs(["Research", "Docs", "Admin", "Insight", "Systems"])
    for w, a in (("以下是繁體中文的句子。", "好"), ("名稱有Research、Docs、Admin、Insight。", ""),
                 ("文字字幕Research,Docs、Admin、Systems。", "嗯"), ("Apps: Chrome, Safari.", "")):
        check(f"echo: {w}", stt_server.echoes_prompt(w, a))
    for w, a in (("你切到 Research 那個分頁。", "你切到 Research 那個分葉"), ("把 Chrome、Safari、Finder 都關掉", "把 Chrome Safari Finder 都關掉"),
                 ("幫我開 Chrome", "幫我開 Crom"), ("切到 Docs 的分頁", "切到 dogs 的分頁"), ("", ""),
                 ("Docs 跟 Admin 兩個分頁", "")):
        check(f"said: {w!r}", not stt_server.echoes_prompt(w, a))
    stt_server.set_tabs([])
    check("without tabs the app names still count (three of them Apple did not hear)",
          stt_server.echoes_prompt("Zoom、Notion、Slack", "嗯") and not stt_server.echoes_prompt("Zoom 跟 Slack", ""))
finally:
    stt_server.set_tabs([])

print(f"Results: {passed} passed, {failed} failed, {skipped} skipped")
sys.exit(1 if failed else 0)
