"""Live words from Apple's on-device speech recognition, through the small sf-speech program (macos/speech/).

The microphone's recorder writes raw PCM as it goes; sf-speech reads it (--file) or gets it on stdin (--stdin, the
hands-free voice mode), and prints one JSON line per result. A Stream keeps the words so far, the final pieces and,
with a pause length (--gap), whole sentences. Nothing here asks for a permission or downloads a model: when
sf-speech is missing, the macOS is older than 26, the language's model is not installed, or it fails, healthy() is
False and the callers use whisper as before.

中文摘要：用 Apple 裝置端辨識做即時字，透過小程式 sf-speech。它讀錄音器正在寫的 PCM（或 stdin），每有結果印一行
JSON；Stream 收著目前的字、定稿和（聲控模式的）一句一句。沒有 sf-speech、macOS 低於 26、沒有該語言模型或失敗時，
healthy() 是 False，呼叫端照舊用 whisper。不要授權、不下載模型。
"""
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import app_names

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "macos" / "speech" / "sf-speech.swift"
BUILD = HERE / "scripts" / "build_speech_helper.sh"
BIN_DIR = Path.home() / ".local" / "share" / "shellframe" / "speech"
LOCALES = {"zh": "zh-TW", "en": "en-US", "ja": "ja-JP"}
READY_SECONDS = 2.0
CONTEXT_NAMES = 100        # app names handed to the analyzer as contextual strings (sf-speech reads at most 200)
CONTEXT_DIR = Path(tempfile.gettempdir()) / "shellframe-speech"   # per user on macOS; 0700, files 0600

_CJK = "　-〿㐀-鿿豈-﫿＀-￯"
_SPACE_CJK = re.compile(rf"(?<=[{_CJK}])\s+|\s+(?=[{_CJK}])")


def tidy(text: str) -> str:
    """Apple puts spaces around Chinese punctuation ("記事本 ，然後"): none next to a CJK character or mark."""
    return _SPACE_CJK.sub("", (text or "").strip())


def macos_major() -> int:
    if sys.platform != "darwin":
        return 0
    try:
        return int(platform.mac_ver()[0].split(".")[0] or 0)
    except ValueError:
        return 0


def built_path(bin_dir=None, source=None) -> Path:
    """Where this version of sf-speech lives: its name carries a hash of the source, so an update rebuilds it."""
    src = Path(source or SOURCE)
    try:
        tag = hashlib.sha256(src.read_bytes()).hexdigest()[:12]
    except OSError:
        tag = "missing"
    return Path(bin_dir or BIN_DIR) / f"sf-speech-{tag}"


def _running_tests() -> bool:
    try:
        import sf_config
        return bool(sf_config._running_tests())
    except Exception:
        return os.environ.get("SHELLFRAME_TESTS") == "1"


def binary(bin_dir=None, source=None) -> str:
    """sf-speech when it is built for this source and this macOS has SpeechAnalyzer (26+), else ''. A test gets ''
    unless it names its own folder: the account's build is never used or made by a test."""
    if bin_dir is None and _running_tests():
        return ""
    p = built_path(bin_dir, source)
    return str(p) if macos_major() >= 26 and p.is_file() and os.access(p, os.X_OK) else ""


def dev_tools() -> bool:
    """The developer tools are installed (xcode-select -p names a folder that exists). Checked before any build, so a
    Mac without them never gets Apple's "install the tools" dialog."""
    try:
        r = subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, text=True, timeout=5,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    path = (r.stdout or "").strip()
    return r.returncode == 0 and bool(path) and os.path.isdir(path)


def wanted(live_choice: str) -> bool:
    """The live words model the person chose (bridge.stt_live_model): '' (the best there is) and 'apple' mean Apple when
    it can run; a whisper model ('base', 'small-q5_1') means whisper, for the live words and the text."""
    return (live_choice or "") in ("", "apple")


def locale_for(language: str, ui_lang: str) -> str:
    """Apple's locale for the person's language setting ('' / 'auto' follow the interface; Chinese by default)."""
    return LOCALES.get(language if language in LOCALES else ui_lang, "zh-TW")


def context_args(names=None, run_dir=None, extra=()) -> list:
    """["--context-file", path] for sf-speech: the app names it should expect ("Chrome", "Notes"), one per line in a
    file of its own (0600 in a 0700 folder, named after its content so two streams share it); [] when this Mac has no
    SpeechAnalyzer (macOS before 26), there are no names, or the file cannot be written. Names only, nothing else.
    `extra` (voice mode: the open tabs' names and 「分頁」) comes first. In a test nothing is written unless the test
    names its own `run_dir`."""
    if macos_major() < 26 or (run_dir is None and _running_tests()):
        return []
    pool = list(extra or ()) + list(app_names.names(limit=CONTEXT_NAMES) if names is None else names)
    words = list(dict.fromkeys(w for w in pool if w and "\n" not in w))
    if not words:
        return []
    body = "\n".join(words) + "\n"
    folder = Path(run_dir or CONTEXT_DIR)
    path = folder / f"context-{hashlib.sha256(body.encode()).hexdigest()[:12]}.txt"
    try:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(folder, 0o700)
        if not path.is_file():
            tmp = folder / f".context-{os.getpid()}-{threading.get_ident()}.tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(body)
            os.replace(tmp, path)
            for old in folder.glob("context-*.txt"):       # one list at a time
                if old != path:
                    old.unlink(missing_ok=True)
    except OSError:
        return []
    return ["--context-file", str(path)]


_BUILDING = threading.Lock()


def build_in_background(log=None, bin_dir=None, run=subprocess.run, tools=dev_tools) -> bool:
    """Build sf-speech once in the background when this version is missing and the Mac can (macOS 26+, developer
    tools): the next recording uses it. Older builds are removed. Returns whether a build was started."""
    if (bin_dir is None and _running_tests()) or macos_major() < 26 or binary(bin_dir) or not BUILD.is_file() or not tools():
        return False
    if not _BUILDING.acquire(blocking=False):
        return False
    out = built_path(bin_dir)

    def go():
        try:
            r = run([str(BUILD), str(out)], cwd=str(HERE), capture_output=True, text=True, timeout=300,
                    stdin=subprocess.DEVNULL)
            ok = r.returncode == 0 and bool(binary(bin_dir))
            if ok:
                for old in out.parent.glob("sf-speech-*"):
                    if old != out:
                        try:
                            old.unlink()
                        except OSError:
                            pass
            if log:
                log("sf-speech built" if ok else f"sf-speech build failed: {((r.stderr or '') + (r.stdout or ''))[-200:]}")
        except Exception as e:
            if log:
                log(f"sf-speech build failed: {e}")
        finally:
            _BUILDING.release()

    threading.Thread(target=go, daemon=True, name="sf-speech-build").start()
    return True


class Stream:
    """One run of sf-speech. `args`: ["--file", pcm] or ["--stdin"], then the locale (and --gap for sentences)."""

    def __init__(self, args, exe: str, on_sentence=None, stdin=None, popen=subprocess.Popen, on_volatile=None,
                 pass_fds=()):
        self.args, self.exe, self.on_sentence, self.on_volatile = list(args), exe, on_sentence, on_volatile
        self.stdin_src, self.popen, self.pass_fds = stdin, popen, tuple(pass_fds)
        self.proc = None
        self.started = 0.0
        self.ready = False
        self.error = ""
        self.done = threading.Event()
        self.finals = []
        self.volatile = ""
        self.burst = (-1.0, 99.0)    # the last burst of speech and the pause before it, from the latest v or u line
        self.last_end = -1.0         # where the latest sentence (u line) ends in the audio, in seconds
        self.updates = 0
        self.first_words = 0.0      # seconds from the start to the first words
        self._lock = threading.Lock()

    def start(self) -> bool:
        try:
            self.proc = self.popen([self.exe] + self.args,
                                   stdin=self.stdin_src if self.stdin_src is not None else subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, close_fds=True,
                                   pass_fds=self.pass_fds)
        except OSError as e:
            self.error = f"start: {e}"
            return False
        self.started = time.time()
        threading.Thread(target=self._read, daemon=True, name="sf-speech-read").start()
        return True

    def _read(self) -> None:
        try:
            for raw in self.proc.stdout:
                try:
                    msg = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                with self._lock:
                    if msg.get("ready"):
                        self.ready = True
                    elif "error" in msg:
                        self.error = str(msg.get("error"))
                    elif "v" in msg:
                        self.volatile = str(msg["v"])
                        self._words()
                    elif "f" in msg:
                        self.finals.append(str(msg["f"]))
                        self.volatile = ""
                        self._words()
                    elif msg.get("done"):
                        self.done.set()
                    if "u" in msg:
                        try:
                            self.last_end = float(msg.get("end", -1.0))
                        except (TypeError, ValueError):
                            self.last_end = -1.0
                    if "lb" in msg:
                        try:
                            self.burst = (float(msg["lb"]), float(msg.get("lp", 99.0)))
                        except (TypeError, ValueError):
                            self.burst = (-1.0, 99.0)
                if "u" in msg and self.on_sentence:
                    try:
                        self.on_sentence(tidy(str(msg["u"])))
                    except Exception:
                        pass
                elif "v" in msg and self.on_volatile:
                    try:
                        self.on_volatile(tidy(str(msg["v"])))
                    except Exception:
                        pass
        finally:
            if not self.done.is_set() and not self.error:
                self.error = "ended"
            self.done.set()

    def _words(self) -> None:
        self.updates += 1
        if not self.first_words:
            self.first_words = time.time() - self.started

    def healthy(self) -> bool:
        """Still the source of the live words: no error, and ready within READY_SECONDS of the start."""
        if self.error or self.proc is None:
            return False
        return self.ready or time.time() - self.started < READY_SECONDS

    def text(self) -> str:
        with self._lock:
            return tidy("".join(self.finals) + self.volatile)

    def finish(self, timeout: float = 3.0):
        """--file: the recording stopped; read it to its end. -> Apple's whole text, or None (then use whisper)."""
        if self.proc is None:
            return None
        try:
            self.proc.stdin.write(b"stop\n")
            self.proc.stdin.close()
        except (OSError, ValueError, AttributeError):
            pass
        self.done.wait(timeout)
        self.stop()
        if self.error or not self.done.is_set():
            return None
        with self._lock:
            return tidy("".join(self.finals) + self.volatile)

    def stop(self) -> None:
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=2)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
