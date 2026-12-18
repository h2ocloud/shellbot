"""A resident local speech engine for the microphone: whisper-server kept running while the person records.

whisper-cli loads its model on every call: about 0.6 s on an M4 before it hears anything, so the live words came
every two seconds. A whisper-server that keeps the model loaded answers 20 s of audio in about 0.3 s (base) or
0.6 s (small-q5_1), measured 12/17. Where there is no whisper-server (Windows, an install with only whisper-cli) or
it fails, the callers go back to whisper-cli: transcribe() returns None for "not here", never raises.

Safety:
- it listens on 127.0.0.1 only, on a random port, and every route sits under a random path (--request-path), so a
  web page that POSTs to 127.0.0.1 gets 404 on /, /inference and /load (the route that swaps the model), checked
  12/17; its folder of public files is an empty one of its own;
- it stops after IDLE_SECONDS without a request, when ShellBot quits (stop_all), and, when ShellBot dies without
  quitting, a small shell watchdog around it ends it within 5 seconds;
- one left over from an earlier run is ended only when its command line holds whisper-server and the token written
  in its pidfile, never by name.
Models: MODELS pins each file's size and sha256 (the Hugging Face LFS ids, checked against the files 12/17).
download() checks both and keeps nothing that does not match. Nothing downloads on its own.

中文摘要：麥克風用的常駐本機語音引擎。whisper-cli 每次都重載模型（M4 上約 0.6 秒），常駐的 whisper-server 轉 20 秒
錄音只要 0.3～0.6 秒。只聽 127.0.0.1、隨機埠、所有路徑藏在隨機 token 底下（網頁打 /、/inference、/load 都是 404）；
閒置 5 分鐘、ShellBot 結束或當掉時都會收掉；殘留的只有在 command line 核對到 whisper-server 和自己的 token 才殺。
模型的大小和 sha256 寫死在這裡，下載不符就刪，不會自己下載。沒有 whisper-server 時回 None，呼叫端退回 whisper-cli。
"""
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave
from pathlib import Path

import app_names
import whisper_tokens

MODEL_DIR = Path.home() / ".local" / "share" / "shellframe" / "whisper-models"
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/"
MODELS = {
    "base": {"file": "ggml-base.bin", "size": 147951465,
             "sha256": "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe"},
    "small-q5_1": {"file": "ggml-small-q5_1.bin", "size": 190085487,
                   "sha256": "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb"},
    "medium-q5_0": {"file": "ggml-medium-q5_0.bin", "size": 539212467, "short_ctx": True,
                    "sha256": "19fea4b380c3a618ec4723c3eef2eb785ffba0d0538cf43f8f235e7b3b34220f"},
    "large-v3-turbo-q5_0": {"file": "ggml-large-v3-turbo-q5_0.bin", "size": 574041195,
                            "sha256": "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"},
}
BASE_FALLBACKS = (Path.home() / ".cache" / "whisper-models" / "ggml-base.bin",
                  Path("/opt/homebrew/share/whisper-cpp/ggml-base.bin"))
# The default live model is the first one installed. medium-q5_0 heard 12 synthetic zh-TW sentences with English names
# at about a quarter of small's error rate (12/18); with SHORT_CTX it answers a short sentence in 0.3 to 1.4 s on an Apple silicon Mac
# (small: 0.3 to 0.8 s), inside TEXT_BUDGET_S. It is never downloaded unless the person asks for it in Settings.
LIVE_CHOICES = ("medium-q5_0", "small-q5_1", "base")
FINAL_CHOICES = ("large-v3-turbo-q5_0",)       # optional second pass after the recording stops; off unless chosen
LANGUAGES = ("", "auto", "zh", "en", "ja")     # "" follows the interface language
# Without the first clause the small models often answer in simplified characters; the second keeps an English name
# inside a Chinese sentence in English letters (measured with synthetic speech: fewer misheard names than without it).
ZH_PROMPT = "以下是繁體中文的句子，會夾雜英文名稱。"
HINT_NAMES = 24            # app names in whisper's prompt: its limit is 224 tokens, and every word of it can leak into the text
HINT_CHARS = 150           # …and the names together stay this short
TAB_NAMES = 6              # the open tabs' names ("switch to the … tab"), before the app names
TAB_CHARS = 48             # …together this short, each name at most TAB_NAME_CHARS
TAB_NAME_CHARS = 16
PROMPT_TOKENS = 200        # whisper.cpp keeps a prompt's last 224 tokens and drops its start (ZH_PROMPT): stay under
TEXT_BUDGET_S = 2.0        # whisper writes the text sent unless it takes longer: then Apple's words go
# A model marked short_ctx encodes only as much audio as a short sentence needs (whisper.cpp's audio_ctx; 50 frames a
# second, full = 1500 = 30 s): at least twice the sentence plus 2 s, in a few fixed sizes. Measured 12/18 with medium:
# 3x faster and the same words; tighter windows (the sentence plus 1 s) made it repeat a sentence and mishear names.
SHORT_CTX = (512, 768, 1024)
IDLE_SECONDS = 1800        # 30 minutes: about 350 MB for small-q5_1, 850 MB for medium-q5_0 while it waits (12/17, 12/18)
READY_SECONDS = 30
FAIL_BACKOFF = 60
RUN_DIR = Path(tempfile.gettempdir()) / "shellframe-stt"   # pidfiles: per user on macOS

_WATCHDOG = r'''srv="$1"; owner="$2"; shift 2
"$srv" "$@" </dev/null >/dev/null 2>&1 &
s=$!
trap 'kill "$s" 2>/dev/null; wait "$s" 2>/dev/null; exit 0' TERM INT HUP
while kill -0 "$owner" 2>/dev/null && kill -0 "$s" 2>/dev/null; do sleep 5 & wait $!; done
kill "$s" 2>/dev/null; wait "$s" 2>/dev/null'''
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def server_binary() -> str:
    """whisper-server's path, or '' (then the callers use whisper-cli). Not on Windows: the watchdog is a sh script."""
    if sys.platform == "win32":
        return ""
    return shutil.which("whisper-server") or ""


def model_path(name: str, model_dir=None) -> str:
    """The file of model `name` when it is there and has its full size, else ''. The size is the cheap check here;
    the sha256 was checked when download() wrote it."""
    m = MODELS.get(name)
    if not m:
        return ""
    places = [Path(model_dir or MODEL_DIR) / m["file"]] + (list(BASE_FALLBACKS) if name == "base" else [])
    for p in places:
        try:
            if p.stat().st_size == m["size"]:
                return str(p)
        except OSError:
            continue
    return ""


def live_model(choice: str = "", model_dir=None):
    """(name, path) for the live words: the chosen model when it is installed, else the best installed one."""
    for name in ((choice,) if choice in LIVE_CHOICES else ()) + LIVE_CHOICES:
        p = model_path(name, model_dir)
        if p:
            return name, p
    return "", ""


def final_model(choice: str = "", model_dir=None):
    """(name, path) for the pass after the recording stops, or ('', '') for "the live model's text is the text"."""
    if choice in FINAL_CHOICES:
        p = model_path(choice, model_dir)
        if p:
            return choice, p
    return "", ""


def app_hint(lang: str, names=None) -> str:
    """A short plain list of app names for whisper's prompt ("常用 App：Chrome、Safari、…"), so that an English name
    inside a Chinese sentence is written as the name. Common words first, at most HINT_NAMES names and HINT_CHARS
    characters; '' for a language that has no hint. Kept plain on purpose: a long or odd prompt leaks into the text."""
    return _apps_text(lang, _hint_names(lang, names))


def _hint_names(lang: str, names=None) -> list:
    """The app names the hint holds: the first ones, at most HINT_NAMES and HINT_CHARS characters."""
    if lang not in ("zh", "en"):
        return []
    sep = "、" if lang == "zh" else ", "
    chosen = []
    for n in (app_names.names(limit=HINT_NAMES) if names is None else names):
        if len(chosen) >= HINT_NAMES or len(sep.join(chosen + [n])) > HINT_CHARS:
            break
        chosen.append(n)
    return chosen


def _apps_text(lang: str, chosen) -> str:
    if not chosen or lang not in ("zh", "en"):
        return ""
    sep = "、" if lang == "zh" else ", "
    return ("常用 App：" if lang == "zh" else "Apps: ") + sep.join(chosen) + ("。" if lang == "zh" else ".")


_TABS = []                 # the open tabs' names, as voice mode last saw them (set_tabs)


def set_tabs(labels) -> None:
    """The open tabs' names, for whisper's prompt: a person says 「切到研究那個分頁」, and a name it has seen written
    is far more often written right. Kept to TAB_NAMES short names; set when voice mode starts."""
    out = []
    for raw in labels or ():
        n = " ".join(str(raw or "").split())[:TAB_NAME_CHARS]
        if not n or not n.isprintable() or n in out:
            continue
        if len(out) >= TAB_NAMES or len("、".join(out + [n])) > TAB_CHARS:
            break
        out.append(n)
    _TABS[:] = out


def tab_hint(lang: str, tabs=None) -> str:
    """「分頁：研究、文件。」 ("Tabs: …" in English), or '' without tabs or for another language."""
    names = list(_TABS if tabs is None else tabs)
    if lang not in ("zh", "en") or not names:
        return ""
    return ("分頁：" + "、".join(names) + "。") if lang == "zh" else ("Tabs: " + ", ".join(names) + ". ")


def language_for(setting: str, ui_lang: str, names=None, tabs=None, path: str = ""):
    """(language, prompt) for whisper: the setting, or the interface language when the setting is ''. The prompt of
    Chinese is ZH_PROMPT, then the open tabs' names, then the app names; English gets the names alone. `names` and
    `tabs` (tests) replace the Mac's. With the model's `path`, app names and then tab names are dropped from the end
    until whisper.cpp makes at most PROMPT_TOKENS tokens of the prompt: past its limit (224) it drops the beginning,
    which is ZH_PROMPT. Unchanged when the model's vocabulary cannot be read."""
    lang = setting if setting in LANGUAGES and setting else (ui_lang if ui_lang in ("zh", "en", "ja") else "auto")
    apps, tab_list = _hint_names(lang, names), list(_TABS if tabs is None else tabs)

    def build():
        return (ZH_PROMPT if lang == "zh" else "") + tab_hint(lang, tab_list) + _apps_text(lang, apps)
    prompt = build()
    while path and (apps or tab_list):
        n = whisper_tokens.count(prompt, path)
        if n is None or n <= PROMPT_TOKENS:
            break
        if apps:
            apps.pop()
        else:
            tab_list.pop()
        prompt = build()
    return lang, prompt


def download(name: str, model_dir=None, progress=None, url_base: str = MODEL_URL, opener=None) -> str:
    """Fetch model `name` into the model folder. Checks its size and sha256 against MODELS, writes a .part file
    and renames it only when both match; anything else is deleted. Returns the path; raises ValueError or OSError."""
    m = MODELS.get(name)
    if not m:
        raise ValueError(f"unknown model: {name}")
    folder = Path(model_dir or MODEL_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / m["file"]
    part = folder / (m["file"] + ".part")
    digest, done = hashlib.sha256(), 0
    try:
        with (opener or urllib.request.urlopen)(url_base + m["file"], timeout=60) as resp, open(part, "wb") as out:
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if done > m["size"]:
                    raise ValueError("bigger than expected")
                if progress:
                    progress(done, m["size"])
        if done != m["size"] or digest.hexdigest() != m["sha256"]:
            raise ValueError("the download does not match its checksum")
        os.replace(part, dest)
        return str(dest)
    finally:
        part.unlink(missing_ok=True)


def _free_port() -> int:
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def _command_line(pid: int) -> str:
    try:
        return subprocess.run(["ps", "-o", "command=", "-p", str(int(pid))], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except Exception:
        return ""


def _end_group(pid: int, wait=None) -> None:
    """SIGTERM the process group led by `pid` (the watchdog and its whisper-server), then SIGKILL after 2 s."""
    try:
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        return
    deadline = time.time() + 2
    while time.time() < deadline:
        if wait is not None and wait() is not None:
            return
        try:
            os.killpg(pid, 0)
        except (ProcessLookupError, PermissionError, OSError):
            return
        time.sleep(0.1)
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def clean_stale(pidfile: Path) -> bool:
    """End the engine a pidfile names when it outlived its ShellBot. Only when its command line holds whisper-server
    and that file's token: a reused pid belongs to someone else. Removes the file. True when one was ended."""
    try:
        info = json.loads(Path(pidfile).read_text(encoding="utf-8"))
        pid, token = int(info["pid"]), str(info["token"])
    except (OSError, ValueError, KeyError, TypeError):
        Path(pidfile).unlink(missing_ok=True)
        return False
    ended = False
    if pid > 1 and len(token) >= 16:
        cmd = _command_line(pid)
        if "whisper-server" in cmd and token in cmd:
            _end_group(pid)
            ended = True
    Path(pidfile).unlink(missing_ok=True)
    return ended


def _join(text: str) -> str:
    """whisper-server's text answer as one line: markers such as [BLANK_AUDIO] out, no space between CJK lines."""
    out = ""
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or (line[0] in "[(" and line[-1] in "])" and line[1:-1].replace("_", " ").replace(" ", "").isupper()):
            continue
        if out and not (_cjk(out[-1]) and _cjk(line[0])):
            out += " "
        out += line
    return out.strip()


def _cjk(ch: str) -> bool:
    o = ord(ch)
    return 0x3000 <= o <= 0x30FF or 0x3400 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF


class Engine:
    """One whisper-server for one model file."""

    def __init__(self, model: str, run_dir, binary: str = "", idle: float = IDLE_SECONDS, owner_pid: int = 0,
                 popen=subprocess.Popen, ready_seconds: float = READY_SECONDS):
        self.model = model
        self.run_dir = Path(run_dir)
        self.binary = binary
        self.idle = idle
        self.owner_pid = owner_pid or os.getpid()
        self.popen = popen
        self.ready_seconds = ready_seconds
        self.proc = None
        self.port = 0
        self.token = ""
        self.last_used = 0.0
        self.busy = 0
        self.failed_at = 0.0
        self.public = ""
        self._lock = threading.Lock()
        self.pidfile = self.run_dir / f"stt-server-{Path(model).stem}.json"

    def url(self, route: str = "") -> str:
        return f"http://127.0.0.1:{self.port}/{self.token}{route}"

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self) -> bool:
        """Start the server and wait until it answers. Idempotent. False when it cannot run here."""
        with self._lock:
            if self.alive():
                return True
            if not (self.binary and Path(self.model).is_file()):
                return False
            if time.time() - self.failed_at < FAIL_BACKOFF:   # it just failed: whisper-cli meanwhile, no stalls
                return False
            self.run_dir.mkdir(parents=True, exist_ok=True)
            clean_stale(self.pidfile)
            public = Path(tempfile.mkdtemp(prefix="sf-stt-public-"))   # empty: the server's folder of public files
            self.public = str(public)
            for _ in range(3):
                self.port, self.token = _free_port(), secrets.token_urlsafe(24)
                try:
                    self.proc = self.popen(
                        ["/bin/sh", "-c", _WATCHDOG, "sf-stt-watchdog", self.binary, str(self.owner_pid),
                         "-m", self.model, "--host", "127.0.0.1", "--port", str(self.port),
                         "--request-path", "/" + self.token, "--public", str(public), "-l", "auto"],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        close_fds=True, start_new_session=True, cwd=str(public))
                except OSError:
                    self.proc = None
                    break
                self.pidfile.write_text(json.dumps({"pid": self.proc.pid, "token": self.token,
                                                    "model": Path(self.model).name}), encoding="utf-8")
                t0 = time.time()
                if self._wait_ready():
                    self.last_used = time.time()
                    _note(f"engine ready: {Path(self.model).name} in {(self.last_used - t0) * 1000:.0f} ms")
                    threading.Thread(target=self._idle_watch, args=(self.proc,), daemon=True,
                                     name="stt-idle").start()
                    return True
                self._stop_locked(keep_public=True)   # the port was taken in between, or the model would not load
            self.failed_at = time.time()
            _note(f"engine failed to start: {Path(self.model).name}")
            shutil.rmtree(public, ignore_errors=True)
            self.public = ""
            return False

    def _wait_ready(self) -> bool:
        deadline = time.time() + self.ready_seconds
        while time.time() < deadline:
            if self.proc.poll() is not None:
                return False
            try:
                with _NO_PROXY.open(self.url("/"), timeout=0.5) as r:
                    if r.status < 500:
                        return True
            except urllib.error.HTTPError as e:
                if e.code < 500:
                    return True
            except Exception:
                pass
            time.sleep(0.15)
        return False

    def transcribe(self, wav_path: str, language: str = "auto", prompt: str = "", timeout: float = 120, data: bytes = None):
        """The words in a 16 kHz mono .wav (a file, or `data`: the .wav's bytes, for audio that is never written to
        disk), or None when the server is not available (the caller uses whisper-cli)."""
        if not self.start():
            return None
        if data is None:
            try:
                data = Path(wav_path).read_bytes()
            except OSError:
                return None
        b = uuid.uuid4().hex
        fields = {"response_format": "text", "language": language or "auto", "temperature": "0"}
        if prompt:
            fields["prompt"] = prompt
        ctx = audio_ctx(self.model, data)
        if ctx:
            fields["audio_ctx"] = str(ctx)
        body = b"".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                        for k, v in fields.items())
        body += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="audio.wav"\r\n'
                 f'Content-Type: audio/wav\r\n\r\n').encode() + data + f"\r\n--{b}--\r\n".encode()
        req = urllib.request.Request(self.url("/inference"), data=body, method="POST",
                                     headers={"Content-Type": f"multipart/form-data; boundary={b}"})
        self.busy += 1
        try:
            with _NO_PROXY.open(req, timeout=timeout) as r:
                return _join(r.read().decode("utf-8", "replace"))
        except Exception:
            return None
        finally:
            self.busy -= 1
            self.last_used = time.time()

    def _idle_watch(self, proc) -> None:
        while self.proc is proc and proc.poll() is None:
            time.sleep(min(30.0, max(0.05, self.idle / 4)))
            if self.proc is proc and not self.busy and time.time() - self.last_used >= self.idle:
                self.stop()
                return

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def _stop_locked(self, keep_public: bool = False) -> None:
        proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            _end_group(proc.pid, wait=proc.poll)
            try:
                proc.wait(timeout=3)
            except Exception:
                pass
        self.pidfile.unlink(missing_ok=True)
        if self.public and not keep_public:
            shutil.rmtree(self.public, ignore_errors=True)
            self.public = ""


_ENGINES = {}
_ENGINES_LOCK = threading.Lock()


def engine(model: str, run_dir, **kw) -> Engine:
    """The one Engine for this model file (made on first use; it starts on its first transcribe or warm)."""
    with _ENGINES_LOCK:
        e = _ENGINES.get(model)
        if e is None:
            e = _ENGINES[model] = Engine(model, run_dir, binary=kw.pop("binary", None) or server_binary(), **kw)
        return e


def warm(model: str, run_dir) -> None:
    """Start the engine in the background (the person is talking meanwhile), so the first live words come sooner."""
    e = engine(model, run_dir)
    if e.binary and not e.alive():
        threading.Thread(target=e.start, daemon=True, name="stt-warm").start()


def stop_all() -> None:
    """ShellBot is quitting: end every engine."""
    with _ENGINES_LOCK:
        engines = list(_ENGINES.values())
    for e in engines:
        e.stop()


_CHOICES = {"live": "", "final": "", "language": "", "ui": "", "backend": "auto"}
_LOG = [None]


def _note(msg: str) -> None:
    """A line for ShellBot's log (times and model names only, never words)."""
    fn = _LOG[0]
    if fn:
        try:
            fn(msg)
        except Exception:
            pass


def set_log(fn) -> None:
    _LOG[0] = fn


def configure(live: str = "", final: str = "", language: str = "", ui_lang: str = "", backend: str = "auto") -> None:
    """The person's choices (config bridge.stt_live_model / stt_final_model / stt_language / stt_backend) and the
    interface language."""
    _CHOICES.update(live=live or "", final=final or "", language=language or "", ui=ui_lang or "",
                    backend=backend or "auto")


def choices() -> dict:
    return dict(_CHOICES)


def final_chosen(model_dir=None) -> bool:
    """The person turned on the second pass with a more accurate whisper model, and it is installed."""
    return bool(final_model(_CHOICES["final"], model_dir)[1])


def live_name(model_dir=None) -> str:
    """The model the live words use now ('' when none is installed)."""
    return live_model(_CHOICES["live"], model_dir)[0]


def text_by_whisper() -> bool:
    """The text that is sent (and the text a recording ends with) comes from whisper unless the person chose
    "all Apple" (bridge.stt_live_model = 'apple'). The default ('') has Apple show the live words, where it can, and
    whisper write the text: English app names come out right far more often, at about 0.5 s more."""
    return _CHOICES["live"] != "apple"


def text_model(model_dir=None) -> str:
    """The model that writes the text: the second-pass one when chosen, else the live one (the best installed when
    the live words are Apple's). '' when none is installed."""
    return final_model(_CHOICES["final"], model_dir)[1] or live_model(_CHOICES["live"], model_dir)[1]


def audio_ctx(model: str, data: bytes) -> int:
    """whisper.cpp's audio_ctx for a short_ctx model and this .wav (its bytes): the smallest of SHORT_CTX that holds
    twice the audio plus 2 s, or 0 (the full 30 s) for another model, a longer recording or a .wav it cannot read."""
    if not any(m.get("short_ctx") and Path(model or "").name == m["file"] for m in MODELS.values()):
        return 0
    try:
        with wave.open(io.BytesIO(data)) as w:
            seconds = w.getnframes() / float(w.getframerate() or 16000)
    except Exception:
        return 0
    need = (2 * seconds + 2) * 50
    return next((c for c in SHORT_CTX if c >= need), 0)


def wav_bytes(pcm: bytes, rate: int = 16000) -> bytes:
    """16-bit mono PCM as the bytes of a .wav, in memory."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def _running_tests() -> bool:
    try:
        import sf_config
        return bool(sf_config._running_tests())
    except Exception:
        return os.environ.get("SHELLFRAME_TESTS") == "1"


# whisper writes these on silence or noise, from the subtitled videos it learned from: credits and sign-offs nobody said
_MADE_UP = re.compile(
    r"字幕\s*(?:製作|制作|由|提供|組|组|志願|志愿|翻譯|翻译|校對|校对|:|：|by)|請不吝|请不吝|點贊|点赞|明鏡|明镜|點點欄目|点点栏目"
    r"|(?:多謝|多谢|謝謝|谢谢|感謝|感谢)(?:您|你|大家|各位)?(?:的)?(?:觀看|观看|觀賞|观赏|收看|收聽|收听)"
    # a video's sign-off (「請在下方留言中按個讚」, 「記得訂閱我的頻道」): Apple's words go instead, so a real 「在下面留言」
    # costs only whisper's spelling of it
    r"|下方留言|下面留言|(?:按|點|点)(?:個|个)?(?:讚|赞)|小鈴鐺|小铃铛|開啟通知|开启通知"
    r"|(?:請|请|歡迎|欢迎|記得|记得)[^，。,.！!？?]{0,6}(?:留言|訂閱|订阅)|(?:訂閱|订阅)(?:我的|我們的|我们的)?(?:頻道|频道)"
    r"|(?:請|请)(?:看|觀看|观看)(?:下方|下面)(?:的)?(?:影片|視頻|视频)|下方(?:的)?(?:影片|視頻|视频)"
    r"|thanks? (?:you )?for watching|please (?:like and )?subscribe|like and subscribe|subtitles? by|amara\.org",
    re.IGNORECASE)
_BRACKETED = re.compile(r"\s*[(（\[【［〔《<].*[)）\]】］〕》>]\s*", re.DOTALL)
_CLAUSE = re.compile(r"[，,。.！!？?；;、\n]+")
LOOP_TIMES = 3             # the same clause this many times: whisper went round in a loop (「下方,請看下方的影片。」×3)
LOOP_CHARS = 3             # …a clause at least this long (「好的，好的，好的」 is said)


def _looped(t: str) -> bool:
    clauses = [re.sub(r"[\W_]+", "", c).lower() for c in _CLAUSE.split(t)]
    clauses = [c for c in clauses if len(c) >= LOOP_CHARS]
    return any(clauses.count(c) >= LOOP_TIMES for c in set(clauses))


_PROMPT_BITS = ("繁體中文的句子", "夾雜英文名稱", "常用 App", "Apps:", "Tabs:")
ECHO_NAMES = 3             # this many of the prompt's names that Apple did not hear: whisper wrote its prompt back


def echoes_prompt(words: str, apple_text: str = "") -> bool:
    """whisper wrote its own prompt back, as it does on noise or silence (「以下是繁體中文的句子。」, a list of the tabs'
    names): a piece of the prompt's sentences, or ECHO_NAMES or more of the names it lists (tabs, apps) that are not
    in Apple's words of the same audio. The caller uses Apple's words instead."""
    w = str(words or "")
    if any(bit in w for bit in _PROMPT_BITS):
        return True
    heard, wl = str(apple_text or "").lower(), w.lower()
    names = list(_TABS) + list(app_names.names(limit=HINT_NAMES))
    return len({n.lower() for n in names if n and n.lower() in wl and n.lower() not in heard}) >= ECHO_NAMES


def made_up(text: str) -> bool:
    """whisper's words that nobody said: a subtitle credit (「(字幕製作:某某)」), a video sign-off ("Thank you for
    watching", 「請看下方的影片」), nothing but a note in brackets (「(音樂)」), or one clause over and over (a loop).
    The caller uses Apple's words instead."""
    t = str(text or "")
    return bool(t.strip()) and (bool(_MADE_UP.search(t)) or _BRACKETED.fullmatch(t) is not None or _looped(t))


def text_within(budget: float, wav_path: str = "", pcm: bytes = None, model_dir=None, run_dir=None):
    """The resident engine's words for a recording (a .wav file, or `pcm` kept in memory only), or None when they are
    not there within `budget` seconds: no whisper-server or model, the engine still loading or busy, or a failure.
    The caller then sends Apple's words: nothing waits longer than `budget`. A late answer is thrown away. In a test
    nothing starts unless the test names its own run_dir."""
    if not server_binary() or (_running_tests() and run_dir is None):
        return None
    path = text_model(model_dir)
    if not path or (not wav_path and not pcm):
        return None
    lang, prompt = language_for(_CHOICES["language"], _CHOICES["ui"], path=path)
    _note(f"text: language {lang}, prompt {len(prompt)} chars, {whisper_tokens.count(prompt, path)} tokens, "
          f"{len(_TABS)} tab names")                                                      # never the words
    eng = engine(path, run_dir or RUN_DIR)
    data = wav_bytes(pcm) if pcm else None
    box = []

    def run():
        try:
            box.append(eng.transcribe(wav_path, lang, prompt, timeout=max(budget, 1.0) + 30, data=data))
        except Exception:
            box.append(None)
    t = threading.Thread(target=run, daemon=True, name="stt-text")
    t.start()
    t.join(budget)
    return (box[0] or None) if box else None


def resident(wav_path: str, final: bool = False, model_dir=None, run_dir=None):
    """The words in a 16 kHz mono .wav from the resident engine, or None when it cannot run here (no whisper-server,
    no model, the server failed): then the caller uses whisper-cli. `final`: the pass after the recording stopped,
    which uses the chosen final model when there is one."""
    if not server_binary():
        return None
    path = final_model(_CHOICES["final"], model_dir)[1] if final else ""
    path = path or live_model(_CHOICES["live"], model_dir)[1]
    if not path:
        return None
    lang, prompt = language_for(_CHOICES["language"], _CHOICES["ui"], path=path)
    return engine(path, run_dir or RUN_DIR).transcribe(wav_path, lang, prompt)


def warm_for_recording(model_dir=None, run_dir=None, live: bool = True) -> None:
    """A recording starts, voice mode does, or ShellBot did: start the live engine (unless `live` is False: Apple's
    on-device recognition gives the live words) and the one that writes the text (unless the person chose all Apple),
    while the person talks."""
    if not server_binary():
        return
    paths = [live_model(_CHOICES["live"], model_dir)[1] if live else "", final_model(_CHOICES["final"], model_dir)[1]]
    if text_by_whisper():
        paths.append(text_model(model_dir))
    for path in dict.fromkeys(p for p in paths if p):
        warm(path, run_dir or RUN_DIR)
