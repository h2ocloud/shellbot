"""Api mixin — 語音域（God-class 分批拆解 第二批）.

STT 設定與本機安裝、介面麥克風錄音 → 轉錄 → 注入分頁。

行為與搬家前相同（僅搬家）；main.py 的全域經 api_host 的 late-bound `main` 取得。
"""

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import types
import urllib.request

from sf_config import CONFIG_LOCK
from sf_log import _dlog
from api_host import main
import apple_speech
import mic_segments
import sf_lang
import stt_server


def _lang(en, zh):
    legacy_picker = "sf_lang.pick"
    return sf_lang.ui(en, zh) if sf_lang._UI_LANG else sf_lang.ui(en, zh)



def _text_numbers(words: str, apple_text: str, pcm: bytes = None) -> str:
    """For the log, never the words: how many letters whisper and Apple wrote, the share of whisper's letters that Apple
    also has, and the audio's length (16 kHz 16-bit mono)."""
    w, a = (re.sub(r"[\W_]+", "", str(x or "")).lower() for x in (words, apple_text))
    pool = {}
    for c in a:
        pool[c] = pool.get(c, 0) + 1
    shared = 0
    for c in w:
        if pool.get(c):
            pool[c] -= 1
            shared += 1
    secs = f", {len(pcm) / 32000:.1f} s" if pcm else ""
    return f"whisper {len(w)} letters, Apple {len(a)}, shared {shared / len(w) if w else 0:.2f}{secs}"

class VoiceApiMixin:
    def stt_status(self) -> str:
        """Return diagnostic info: which STT backends are available."""
        cfg = main.load_config().get("bridge", {})
        remote_url = cfg.get("stt_remote_url", "")
        backend = cfg.get("stt_backend", "auto")
        try:
            status = main.TelegramBridge.stt_status(remote_url)
        except Exception as e:
            return json.dumps({"error": str(e)})
        status["backend"] = backend
        return json.dumps(status)

    def stt_save_settings(self, backend: str, providers_json: str) -> str:
        """Update STT backend + provider chain in config + live bridge."""
        with CONFIG_LOCK:
            cfg = main.load_config()
            bridge_cfg = cfg.get("bridge", {})
            if backend in ("auto", "plugin", "local", "remote", "off"):
                bridge_cfg["stt_backend"] = backend
            if providers_json is not None:
                try:
                    providers = json.loads(providers_json) if providers_json else []
                    if not isinstance(providers, list):
                        return json.dumps({"success": False, "message": "providers must be a list"})
                    bridge_cfg["stt_providers"] = providers
                except json.JSONDecodeError as e:
                    return json.dumps({"success": False, "message": f"invalid JSON: {e}"})
            cfg["bridge"] = bridge_cfg
            main.save_config(cfg)
        if self.bridge:
            self.bridge.config.stt_backend = bridge_cfg.get("stt_backend", "auto")
        return json.dumps({"success": True})

    def _stt_configure(self) -> None:
        """Hand the person's local speech choices (bridge.stt_live_model / stt_final_model / stt_language) and the
        interface language to the resident engine. Never raises."""
        try:
            b = main.load_config().get("bridge", {}) or {}
            stt_server.configure(b.get("stt_live_model", ""), b.get("stt_final_model", ""), b.get("stt_language", ""),
                                 sf_lang._UI_LANG, b.get("stt_backend", "auto"))
            stt_server.set_log(lambda m: _dlog("stt", m))
        except Exception as e:
            _dlog("mic", f"stt configure failed: {e}")

    def _stt_warm_start(self) -> None:
        """ShellBot started: the first words of the first recording should not wait for a model to load. When Apple's
        recognition gives the live words (sf-speech built, macOS 26+) only the model that writes the text is warmed
        (none with "all Apple"); otherwise the whisper live model too (it stops after 30 idle minutes). sf-speech is
        built when missing.
        Nothing happens without whisper-server and a model; never raises, never blocks."""
        try:
            self._stt_configure()
            wanted = apple_speech.wanted(stt_server.choices()["live"])
            apple = wanted and bool(apple_speech.binary())
            if wanted and not apple:
                apple_speech.build_in_background(lambda m: _dlog("stt", m))
            stt_server.warm_for_recording(live=not apple)
        except Exception as e:
            _dlog("stt", f"warm at start failed: {e}")

    def stt_get_providers(self) -> str:
        """Return the configured provider chain (for the settings UI)."""
        cfg = main.load_config()
        return json.dumps((cfg.get("bridge", {}) or {}).get("stt_providers") or [])

    def stt_install_local(self) -> str:
        """Install whisper.cpp + download base model.

        Picks the right package manager per platform:
          macOS:   brew install whisper-cpp
          Windows: winget install ggerganov.whisper-cpp (or choco)
          Linux:   apt / dnf hint (no auto-install — too varied)

        Always downloads the GGML base model to LOCAL_MODEL_DIR regardless
        of platform."""
        try:
            steps = []

            if main.IS_WIN:
                winget = shutil.which("winget")
                choco = shutil.which("choco")
                installed = False
                if winget:
                    r = subprocess.run(
                        [winget, "install", "--id", "ggerganov.whisper.cpp",
                         "--accept-source-agreements", "--accept-package-agreements",
                         "--silent"],
                        capture_output=True, text=True, timeout=600,
                    )
                    steps.append({"step": "winget install whisper.cpp", "rc": r.returncode,
                                  "out": r.stdout[-500:], "err": r.stderr[-500:]})
                    if r.returncode == 0 or "already installed" in (r.stdout + r.stderr).lower():
                        installed = True
                if not installed and choco:
                    r = subprocess.run(
                        [choco, "install", "whisper-cpp", "-y"],
                        capture_output=True, text=True, timeout=600,
                    )
                    steps.append({"step": "choco install whisper-cpp", "rc": r.returncode,
                                  "out": r.stdout[-500:], "err": r.stderr[-500:]})
                    if r.returncode == 0 or "already installed" in (r.stdout + r.stderr).lower():
                        installed = True
                if not installed:
                    return json.dumps({
                        "success": False,
                        "message": "No winget or chocolatey found. Install whisper.cpp manually from https://github.com/ggml-org/whisper.cpp/releases and add it to PATH.",
                        "steps": steps,
                    })
            else:
                brew = shutil.which("brew")
                if not brew:
                    hint = ""
                    if shutil.which("apt"):
                        hint = " (or try `sudo apt install whisper-cpp` if your distro packages it)"
                    return json.dumps({
                        "success": False,
                        "message": f"Homebrew not found. Install from https://brew.sh first.{hint}",
                    })
                r = subprocess.run([brew, "install", "whisper-cpp"], capture_output=True, text=True, timeout=600)
                steps.append({"step": "brew install whisper-cpp", "rc": r.returncode,
                              "out": r.stdout[-500:], "err": r.stderr[-500:]})
                if r.returncode != 0 and "already installed" not in (r.stderr + r.stdout).lower():
                    return json.dumps({
                        "success": False,
                        "message": f"brew install failed: {r.stderr[-300:]}",
                        "steps": steps,
                    })

            model_dir = main.TelegramBridge.LOCAL_MODEL_DIR
            model_dir.mkdir(parents=True, exist_ok=True)
            model_path = model_dir / main.TelegramBridge.LOCAL_MODEL_NAME
            if not model_path.exists():
                steps.append({"step": "download model", "url": main.TelegramBridge.LOCAL_MODEL_URL})
                req = urllib.request.Request(main.TelegramBridge.LOCAL_MODEL_URL, headers={"User-Agent": "shellframe"})
                with urllib.request.urlopen(req, timeout=600) as resp, open(model_path, "wb") as out:
                    while True:
                        chunk = resp.read(64 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
            steps.append({"step": "model_path", "path": str(model_path), "exists": model_path.exists()})

            return json.dumps({
                "success": True,
                "message": "Local STT installed",
                "model": str(model_path),
                "steps": steps,
            })
        except Exception as e:
            import traceback
            traceback.print_exc()
            return json.dumps({"success": False, "message": str(e)})

    @staticmethod
    def _mic_ffmpeg() -> str:
        return shutil.which("ffmpeg") or (
            "/opt/homebrew/bin/ffmpeg" if os.path.exists("/opt/homebrew/bin/ffmpeg") else "")

    @staticmethod
    def _parse_dshow_audio_devices(listing: str) -> list:
        """從 `ffmpeg -list_devices` 的 stderr 撈 dshow 音訊裝置名。"""
        return re.findall(r'"([^"]+)"\s*\(audio\)', listing or "")

    def mic_record_start(self) -> str:
        proc = getattr(self, "_mic_proc", None)
        if proc is not None and proc.poll() is None:
            return json.dumps({"ok": False, "reason": "busy"})
        if (getattr(self, "_vm_state", None) or {}).get("on"):   # voice mode has the microphone
            return json.dumps({"ok": False, "reason": "busy"})
        ffmpeg = self._mic_ffmpeg()
        if not ffmpeg:
            return json.dumps({"ok": False, "reason": "no_ffmpeg"})
        import tempfile
        tmp = tempfile.gettempdir()
        # raw 16 kHz mono PCM, so the words so far can be read while it records (mic_partial); a .wav at the end
        out = os.path.join(tmp, f"sf_mic_{int(time.time())}.pcm")
        self._mic_sweep(tmp)
        self._mic_partial_text = ""

        # -flush_packets 1: without it ffmpeg holds the raw PCM back (about 8 s of it) before the first write, so
        # mic_partial read an empty file and the first words came after 8 s (12/17)
        def _spawn(in_args):
            return subprocess.Popen(
                [ffmpeg, "-hide_banner", "-loglevel", "error", *in_args,
                 "-ac", "1", "-ar", "16000", "-t", str(self._MIC_MAX_SEC),
                 "-flush_packets", "1", "-f", "s16le", "-acodec", "pcm_s16le", "-y", out],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

        if sys.platform == "darwin":
            proc = _spawn(["-f", "avfoundation", "-i", ":default"])
            time.sleep(0.8)
            if proc.poll() is not None:
                proc = _spawn(["-f", "avfoundation", "-i", ":0"])
                time.sleep(0.8)
        elif main.IS_WIN:
            try:
                r = subprocess.run(
                    [ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                    capture_output=True, text=True, timeout=10)
                devices = self._parse_dshow_audio_devices((r.stderr or "") + (r.stdout or ""))
            except Exception:
                devices = []
            if not devices:
                return json.dumps({"ok": False, "reason": "no_mic_device"})
            proc = _spawn(["-f", "dshow", "-i", f"audio={devices[0]}"])
            time.sleep(0.8)
        else:
            proc = _spawn(["-f", "alsa", "-i", "default"])
            time.sleep(0.8)

        if proc.poll() is not None:
            detail = ""
            try:
                detail = (proc.stderr.read() or b"").decode("utf-8", "replace")[-400:]
            except Exception:
                pass
            _dlog("mic", f"record start failed: {detail!r}")
            return json.dumps({"ok": False, "reason": "record_failed", "detail": detail})
        self._mic_proc = proc
        self._mic_path = out
        self._mic_seg = mic_segments.Segmenter()
        self._mic_live_stats = {"n": 0, "ms": 0.0, "max": 0.0, "engine": "", "t0": time.time(), "first": 0.0,
                                "empty": 0}
        self._stt_configure()
        apple = self._mic_apple_start(out)
        stt_server.warm_for_recording(live=not apple)   # whisper loads while the person starts talking
        _dlog("mic", f"recording → {out}" + (" (live words: Apple, on this Mac)" if apple else ""))
        return json.dumps({"ok": True})

    def _mic_sweep(self, tmp: str) -> None:
        """Recordings are kept only for one retry: a new recording drops the previous one and any older than an hour."""
        keep = time.time() - 3600
        last = getattr(self, "_mic_last_wav", "") or ""
        try:
            names = [n for n in os.listdir(tmp) if re.fullmatch(r"sf_mic_\d+(\.sf16k|\.part|\.part\.sf16k)?\.(wav|txt|pcm)", n)]
        except OSError:
            return
        for n in names:
            p = os.path.join(tmp, n)
            try:
                if p == last or os.path.getmtime(p) < keep:
                    os.unlink(p)
            except OSError:
                pass
        self._mic_last_wav = ""

    def _mic_apple_start(self, out: str) -> bool:
        """Apple's on-device recognition gives this recording's live words when it can (macOS 26+, sf-speech built,
        the language's model installed): sf-speech reads the PCM as the recorder writes it. No permission, nothing
        downloaded. Otherwise whisper gives them, as before, and sf-speech is built in the background for next time."""
        self._mic_apple = None
        if not apple_speech.wanted(stt_server.choices()["live"]):   # the person chose a whisper model
            return False
        exe = apple_speech.binary()
        if not exe:
            apple_speech.build_in_background(lambda m: _dlog("mic", m))
            return False
        c = stt_server.choices()
        s = apple_speech.Stream(["--file", out, "--locale", apple_speech.locale_for(c["language"], c["ui"])]
                                + apple_speech.context_args(), exe)
        if not s.start():
            return False
        self._mic_apple = s
        return True

    def _mic_apple_final_wanted(self) -> bool:
        """Apple's whole text is kept when the recording stops (the text itself with "all Apple", else what is sent when
        whisper fails or is late), unless the person chose the second pass with a more accurate whisper model, or a
        speech backend other than auto/local (a plugin or a remote provider): those go their own way."""
        c = stt_server.choices()
        return c.get("backend", "auto") in ("auto", "local") and not stt_server.final_chosen()

    def _mic_whisper_or_apple(self, apple_text: str, wav_path: str = "", pcm: bytes = None) -> str:
        """Apple's words are in hand (its live words ran). Unless the person chose all Apple, whisper writes the text
        from the same audio (a file, or `pcm` kept in memory), within stt_server.TEXT_BUDGET_S; when it fails or is
        late, Apple's words are the text. The log says which, with the time, never the words."""
        if not stt_server.text_by_whisper():
            return apple_text
        t0 = time.time()
        words = stt_server.text_within(stt_server.TEXT_BUDGET_S, wav_path=wav_path, pcm=pcm)
        ms = (time.time() - t0) * 1000
        words = (words or "").strip()
        n = _text_numbers(words, apple_text, pcm)     # numbers only, to set thresholds from real use later
        if words and stt_server.made_up(words):         # 「(字幕製作:某某)」 on silence or noise: nobody said it
            _dlog("mic", f"text: Apple's words (whisper made up a sentence, {ms:.0f} ms; {n})")
            return apple_text
        if words and stt_server.echoes_prompt(words, apple_text):   # its prompt written back: the tabs' names, a hint
            _dlog("mic", f"text: Apple's words (whisper wrote its prompt back, {ms:.0f} ms; {n})")
            return apple_text
        n_w, n_a = (len(re.sub(r"[\W_]+", "", x)) for x in (words, apple_text))
        if words and (n_w > 2 * n_a + 12 or 2 * n_w + 4 < n_a):
            # far more than Apple heard (letters, punctuation aside): whisper's made-up endings or a repeated line;
            # far fewer: part of the sentence is missing. Loose on purpose: whisper often gets words Apple dropped
            _dlog("mic", f"text: Apple's words (whisper gave {n_w} letters for {n_a}, {ms:.0f} ms; {n})")
            return apple_text
        if words:
            _dlog("mic", f"text: whisper in {ms:.0f} ms ({n})")
            return words
        _dlog("mic", f"text: Apple's words (whisper {'late' if ms >= stt_server.TEXT_BUDGET_S * 1000 - 50 else 'gave none'}, {ms:.0f} ms; {n})")
        return apple_text

    def _mic_halt(self, apple: bool = False) -> str:
        """Stop the ffmpeg that is recording and return the recording's path ('' when none was started). Apple's
        live words stop with it; with `apple`, its whole text for the recording is kept in _mic_apple_text first
        ('' when there is none)."""
        proc = getattr(self, "_mic_proc", None)
        path = getattr(self, "_mic_path", "") or ""
        self._mic_proc = None
        st = getattr(self, "_mic_live_stats", None) or {}
        stream = getattr(self, "_mic_apple", None)
        if stream is not None and stream.updates:   # how the live words went: counts and times only, never the words
            first = stream.started + stream.first_words - st.get("t0", stream.started)   # from the recording's start
            _dlog("mic", f"live words: {stream.updates} updates via apple, first words {first:.1f} s after the recording started")
        elif st.get("n"):
            first = f"first words after {st['first']:.1f} s" if st.get("first") else "no words"
            _dlog("mic", f"live words: {st['n']} updates via {st['engine']}, avg {st['ms'] / st['n']:.0f} ms, "
                         f"max {st['max']:.0f} ms, {first}, {st.get('empty', 0)} empty")
        self._mic_live_stats = None
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.write(b"q")
                proc.stdin.flush()
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
            try:
                proc.wait(timeout=8)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self._mic_apple, self._mic_apple_text = None, ""
        if stream is not None:
            if apple and self._mic_apple_final_wanted():
                t0 = time.time()
                self._mic_apple_text = stream.finish() or ""
                _dlog("mic", f"apple final: {len(self._mic_apple_text)} chars in {(time.time() - t0) * 1000:.0f} ms"
                      if self._mic_apple_text else f"apple final: none ({stream.error or 'empty'}), whisper instead")
            else:
                stream.stop()
        return path

    @staticmethod
    def _pcm_to_wav(pcm: bytes, dest: str) -> None:
        """16 kHz mono 16-bit PCM → a .wav file (44-byte header)."""
        pcm = pcm[:len(pcm) // 2 * 2]
        head = (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE"
                + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16)
                + b"data" + struct.pack("<I", len(pcm)))
        with open(dest, "wb") as f:
            f.write(head + pcm)

    def _mic_wav(self, path: str) -> str:
        """A stopped recording as a .wav the engines read: the recorder writes raw PCM (so mic_partial can read it while
        it runs); this adds the header and removes the .pcm. Any other path comes back as it is."""
        if not path.endswith(".pcm"):
            return path
        wav = path[:-4] + ".wav"
        try:
            with open(path, "rb") as f:
                self._pcm_to_wav(f.read(), wav)
        except OSError:
            return path
        try:
            os.unlink(path)
        except OSError:
            pass
        return wav

    def mic_partial(self) -> str:
        """The words so far while the microphone records, from the local engine only (never a remote provider): the
        resident engine when it runs here, else whisper-cli; a segment at a time (mic_segments). One at a time: a call
        while one runs gets the last text back at once. `model` is the live model, so the page can suggest a better one."""
        proc = getattr(self, "_mic_proc", None)
        path = getattr(self, "_mic_path", "") or ""
        if proc is None or proc.poll() is not None or not path.endswith(".pcm"):
            return json.dumps({"ok": False, "reason": "not_recording"})
        apple = getattr(self, "_mic_apple", None)
        if apple is not None and apple.healthy():   # Apple's words are already here: no engine to ask
            return json.dumps({"ok": True, "text": apple.text(), "model": "apple", "next": 150})
        lock = self.__dict__.setdefault("_mic_partial_lock", threading.Lock())
        if not lock.acquire(blocking=False):
            return json.dumps({"ok": True, "text": getattr(self, "_mic_partial_text", ""), "busy": True})
        part = path[:-4] + ".part.wav"
        try:
            try:
                with open(path, "rb") as f:
                    pcm = f.read()
            except OSError:
                return json.dumps({"ok": False, "reason": "not_recording"})
            if len(pcm) < mic_segments.MIN_AUDIO:   # under half a second: nothing to show yet
                return json.dumps({"ok": True, "text": "", "next": 100})
            seg = getattr(self, "_mic_seg", None)
            if seg is None:
                seg = self._mic_seg = mic_segments.Segmenter()
            t0 = time.time()

            def resident(chunk):
                self._pcm_to_wav(chunk, part)
                return stt_server.resident(part)

            engine, model = "server", stt_server.live_name()
            text = seg.step(pcm, resident)
            if text is None:   # no resident engine here (or it failed): whisper-cli on the same segments
                tb = main.TelegramBridge
                if not (tb._stt_local_binary() and tb._stt_local_model_path()):
                    return json.dumps({"ok": False, "reason": "no_local"})
                shim = types.SimpleNamespace(_stt_local_binary=tb._stt_local_binary,
                                             _stt_local_model_path=tb._stt_local_model_path)

                def cli(chunk):
                    self._pcm_to_wav(chunk, part)
                    return (tb._transcribe_local(shim, part, resident=False) or "").strip()

                engine, model = "cli", "base"
                text = seg.step(pcm, cli) or ""
            ms = (time.time() - t0) * 1000
            st = getattr(self, "_mic_live_stats", None)
            if st is not None:
                st["n"] += 1
                st["ms"] += ms
                st["max"] = max(st["max"], ms)
                st["engine"] = f"{engine}/{model}"
                if not text.strip():
                    st["empty"] = st.get("empty", 0) + 1
                elif not st.get("first"):
                    st["first"] = time.time() - st.get("t0", t0)
            self._mic_partial_text = text
            return json.dumps({"ok": True, "text": text, "model": model})
        finally:
            try:
                os.unlink(part)
            except OSError:
                pass
            lock.release()

    def mic_send_text(self, sid: str = "", text: str = "") -> str:
        """The words the person looked over (and may have edited) after recording, into tab `sid`."""
        text = str(text or "").strip()[:8000]
        if not text:
            return json.dumps({"ok": False, "reason": "empty"})
        if not self.sessions.get(sid):
            return json.dumps({"ok": False, "reason": "no_session"})
        return self._mic_inject_text(sid, text)

    def mic_record_stop(self, sid: str = "", cancel: bool = False) -> str:
        path = self._mic_halt(apple=not cancel)
        if cancel:
            try:
                os.unlink(path)
            except OSError:
                pass
            return json.dumps({"ok": True, "cancelled": True})
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        if size < 12000:
            try:
                os.unlink(path)
            except OSError:
                pass
            _dlog("mic", f"stopped: {size} bytes, too short")
            return json.dumps({"ok": False, "reason": "empty_audio"})
        path = self._mic_wav(path)
        text = getattr(self, "_mic_apple_text", "")
        self._mic_apple_text = ""
        if text:   # Apple's whole text: the text with "all Apple", else whisper's within 2 s with this as the fallback
            _dlog("mic", f"stopped: {size} bytes, Apple's words in hand")
            return self._mic_finish_text(path, self._mic_whisper_or_apple(text, wav_path=path), sid)
        _dlog("mic", f"stopped: {size} bytes, transcribing")
        return self._mic_transcribe_inject(path, sid)

    def mic_retry_transcribe(self, sid: str = "") -> str:
        """裝完 STT 後重轉上一段錄音（音檔在失敗時被保留）。"""
        path = getattr(self, "_mic_last_wav", "") or ""
        if not path or not os.path.exists(path):
            return json.dumps({"ok": False, "reason": "no_audio"})
        return self._mic_transcribe_inject(path, sid)

    def _mic_transcribe_inject(self, path: str, sid: str) -> str:
        br = self.bridge
        text = ""
        try:
            if br is not None:
                text = br._transcribe_voice(path)
            else:
                import types as _t
                backend = (main.load_config().get("bridge", {}) or {}).get("stt_backend", "auto")
                shim = _t.SimpleNamespace(config=_t.SimpleNamespace(
                    stt_backend=backend, stt_remote_url=""))
                text = main.TelegramBridge._transcribe_voice(shim, path)
        except Exception as e:
            _dlog("mic", f"transcribe error: {e}")
        if not (text or "").strip():
            ready = False
            try:
                cfg = main.load_config().get("bridge", {}) or {}
                st = main.TelegramBridge.stt_status(cfg.get("stt_remote_url", ""))
                ready = bool(st["local"]["ready"] or st["plugin"]["ready"] or st["remote"]["ready"])
            except Exception:
                pass
            self._mic_last_wav = path
            _dlog("mic", f"transcribe gave no text ({'stt_failed' if ready else 'no_backend'}); kept for one retry")
            return json.dumps({"ok": False, "reason": "stt_failed" if ready else "no_backend"})
        return self._mic_finish_text(path, text, sid)

    def _mic_finish_text(self, path: str, text: str, sid: str) -> str:
        """The recording's words are known: tidy them (the bridge's glossary), drop the recording, hand them on."""
        br = self.bridge
        try:
            if br is not None:
                text = br._refine_transcript(text) or text
        except Exception:
            pass
        try:
            os.unlink(path)
        except OSError:
            pass
        self._mic_last_wav = ""
        _dlog("mic", f"transcribed: {len(text)} chars")   # the length only, never the words
        return self._mic_inject_text(sid, text)

    def _mic_inject_text(self, sid: str, text: str) -> str:
        """The words a person spoke, into tab `sid` as typed text: an AI tab gets the voice tag first and Enter, a shell
        gets the words only. The chat microphone and voice control both end here."""
        s = self.sessions.get(sid)
        if not s:
            return json.dumps({"ok": True, "text": text, "injected": False})
        is_ai = bool(main.bridge_telegram._detect_ai(getattr(s, "cmd", "") or ""))
        if is_ai:
            payload = main.MIC_STT_TAG + "\n" + text
            self._send_text_to_session(s, payload, submit=True)
        else:
            self._send_text_to_session(s, text, submit=False)
        return json.dumps({"ok": True, "text": text, "injected": True, "ai": is_ai})

    def mic_install_ffmpeg(self) -> str:
        """引導安裝 ffmpeg（錄音依賴）——一次到位，不只給指令。"""
        try:
            if main.IS_WIN:
                winget = shutil.which("winget")
                if not winget:
                    return json.dumps({"success": False,
                                       "message": _lang(
                                           "winget was not found; install ffmpeg manually and try again",
                                           "找不到 winget，請手動安裝 ffmpeg 後重試")})
                r = subprocess.run(
                    [winget, "install", "--id", "Gyan.FFmpeg",
                     "--accept-source-agreements", "--accept-package-agreements", "--silent"],
                    capture_output=True, text=True, timeout=900)
            elif sys.platform == "darwin":
                brew = shutil.which("brew") or (
                    "/opt/homebrew/bin/brew" if os.path.exists("/opt/homebrew/bin/brew") else "")
                if not brew:
                    return json.dumps({"success": False,
                                       "message": _lang(
                                           "Homebrew was not found; install brew or ffmpeg manually first",
                                           "找不到 Homebrew，請先裝 brew 或手動安裝 ffmpeg")})
                r = subprocess.run([brew, "install", "ffmpeg"],
                                   capture_output=True, text=True, timeout=1800)
            else:
                return json.dumps({"success": False,
                                   "message": _lang(
                                       "Use your system package manager to install ffmpeg (apt/dnf)",
                                       "請用系統套件管理器安裝 ffmpeg（apt/dnf）")})
            ok = bool(self._mic_ffmpeg())
            return json.dumps({
                "success": ok,
                "message": _lang("ffmpeg is ready", "ffmpeg 已就緒") if ok
                           else ((r.stderr or r.stdout) or "")[-300:],
            })
        except Exception as e:
            return json.dumps({"success": False, "message": str(e)})
