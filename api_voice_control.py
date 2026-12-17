"""Api mixin — voice control (experimental, off by default): a global hotkey, Ctrl+Option+V, to talk to a tab.

Press once: the microphone starts (`mic_record_start`, the chat mic's own recorder), a short sound plays, a desktop notice
says it is listening and the page shows the words so far (`window.__sfVoiceLive`, fed by `mic_partial`). Press again: the
recording stops and the on-device engine turns it into text (voice_control.transcribe_local, the only speech-to-text this
feature uses). The words are NOT typed: ShellBot comes to the front and shows a review box (`window.__sfVoiceReview`) with the
words and the tab they would go to. Enter there calls `voice_control_send`, which types them by the chat mic's own path
(`_mic_inject_text`); Esc sends nothing. The recording is deleted right after the transcription, whatever its outcome.

Speech is only ever typed text from the person, after they looked at it: never a key press, never an answer to a ShellBot
Computer panel, and not into a tab that is waiting on a decision (that one is answered by hand).

The hotkey exists only while `settings.voice_control.enabled` is true: `_voice_control_sync()` (app start, and every time the
settings are saved) registers it or takes it down. js_api: `voice_control_status`, `voice_control_send`. Underscore names are not callable from the page.
"""
import json
import os
import threading

import desktop_notify
import sf_lang
import sf_notify
import stt_server
import voice_control
import voice_hotkey
from api_host import main
from sf_log import _dlog, _swallow


def _say(en: str, zh: str) -> None:
    desktop_notify.send("ShellBot", sf_lang.ui(en, zh), key="voice-control")


class VoiceControlApiMixin:
    _VC_HOTKEY = voice_hotkey             # tests put a fake here: no test registers a real hotkey

    def _vc(self) -> dict:
        return self.__dict__.setdefault("_vc_state", {"phase": "idle", "registered": False, "error": "", "timer": None,
                                                      "mu": threading.Lock()})

    def _vc_settings(self) -> dict:
        try:
            return voice_control.read((main.load_config().get("settings") or {}))
        except Exception:
            return voice_control.read({})

    def voice_control_status(self) -> str:
        """For the settings page: whether the hotkey is on, and whether this Mac can do the rest. Booleans and words only."""
        st = self._vc()
        cfg = self._vc_settings()
        return json.dumps({
            "supported": voice_control.supported(), "enabled": cfg["enabled"], "target": cfg["target"],
            "hotkey": voice_control.HOTKEY_LABEL, "registered": bool(st["registered"]), "error": st["error"],
            "engine": voice_control.engine_ready(), "ffmpeg": bool(self._mic_ffmpeg()),
            "stt_off": self._vc_stt_off(),
        })

    @staticmethod
    def _vc_stt_off() -> bool:
        try:
            return (main.load_config().get("bridge", {}) or {}).get("stt_backend", "auto") == "off"
        except Exception:
            return False

    def _vc_page(self, js: str) -> bool:
        """Run `js` in the page (no lock held). -> whether there was a page to run it in."""
        win = getattr(self, "_window", None)
        if not win:
            return False
        try:
            win.evaluate_js(js)
            return True
        except Exception:
            _swallow("voice_control:page")
            return False

    def _vc_live(self, on: bool) -> None:
        self._vc_page(f"window.__sfVoiceLive && window.__sfVoiceLive({'true' if on else 'false'})")

    # ── hotkey life ──────────────────────────────────────────────────────────
    def _voice_control_sync(self) -> bool:
        """Register the hotkey when the setting is on, take it down when it is off. -> whether it is registered. Never raises."""
        if hasattr(self, "_stt_configure"):
            self._stt_configure()                          # at start and on every settings save: the speech choices
        try:
            st, cfg = self._vc(), self._vc_settings()
            want = cfg["enabled"] and voice_control.supported()
            if want and not st["registered"]:
                ok, msg = self._VC_HOTKEY.register(self._voice_control_press)
                st["registered"], st["error"] = bool(ok), "" if ok else str(msg)
                _dlog("voice", f"hotkey register ok={ok}: {msg}")
            elif not want:
                if st["registered"]:
                    self._VC_HOTKEY.unregister()
                    st["registered"], st["error"] = False, ""
                    _dlog("voice", "hotkey unregistered")
                self._voice_control_abort()
            return bool(st["registered"])
        except Exception:
            _swallow("voice_control:sync")
            return False

    def _voice_control_shutdown(self) -> None:
        try:
            st = self._vc()
            if st["registered"]:
                self._VC_HOTKEY.unregister()
                st["registered"] = False
            self._voice_control_abort(page=False)          # the window is closing: no evaluate_js now
            if st.get("wav"):
                voice_control._remove(st["wav"])
        except Exception:
            _swallow("voice_control:shutdown")
        try:
            stt_server.stop_all()                          # the resident speech engines go with ShellBot
        except Exception:
            _swallow("voice_control:stt_stop")

    def _voice_control_abort(self, page: bool = True) -> None:
        """Stop a recording that is under way and delete it unheard (the switch went off, or the app is closing; then
        `page` is False, so nothing waits on a window that is going away)."""
        st = self._vc()
        with st["mu"]:
            was = st["phase"] == "recording"
            if was:
                st["phase"] = "idle"
        self._vc_cancel_timer()
        if was:
            if page:
                self._vc_live(False)
            voice_control._remove(self._mic_halt())

    def _vc_cancel_timer(self) -> None:
        t = self._vc()["timer"]
        self._vc()["timer"] = None
        if t is not None:
            t.cancel()

    # ── one press ────────────────────────────────────────────────────────────
    def _voice_control_press(self) -> None:
        """The hotkey's callback (the main queue): hand the work to a thread, a recording start and a transcription take seconds."""
        threading.Thread(target=self._voice_control_run, daemon=True, name="voice-control").start()

    def _voice_control_run(self) -> None:
        try:
            cfg = self._vc_settings()
            if not cfg["enabled"]:
                return
            st = self._vc()
            with st["mu"]:
                phase = st["phase"]
                busy = phase == "working"
                if not busy:
                    st["phase"] = "working"
            if busy:
                _say("Voice control is still working on the last one", "語音控制還在處理上一段")
                return
            if phase == "idle":
                self._vc_start()
            else:
                self._vc_stop(cfg)
        except Exception:
            _swallow("voice_control:run")
            self._vc()["phase"] = "idle"

    def _vc_start(self) -> None:
        st = self._vc()
        try:
            if self._vc_stt_off():
                _say("Speech-to-text is switched off (Settings → Telegram Bridge → Backend), so voice control cannot listen",
                     "語音轉文字被關掉了（設定 → Telegram Bridge → Backend），語音控制沒辦法聽")
                return
            if not voice_control.engine_ready():
                _say("Voice control needs the on-device speech engine and it is not installed. Open Settings → Telegram Bridge and press Install local STT",
                     "語音控制要用這台電腦上的語音辨識，但還沒安裝。到設定 → Telegram Bridge 按「安裝本地 STT」")
                return
            try:
                r = json.loads(self.mic_record_start())
            except Exception:
                r = {"ok": False, "reason": "record_failed"}
            if not r.get("ok"):
                reason = r.get("reason")
                if reason == "no_ffmpeg":
                    _say("Voice control cannot record: ffmpeg is missing (the microphone button in a terminal offers to install it)",
                         "語音控制沒辦法錄音：缺少 ffmpeg（終端機裡的麥克風按鈕可以幫你安裝）")
                elif reason == "busy":
                    _say("The microphone is already in use (the microphone button in a terminal?)",
                         "麥克風正在使用中（終端機裡的麥克風按鈕？）")
                elif reason == "no_mic_device":
                    _say("No microphone was found", "找不到麥克風")
                else:
                    _say("The microphone did not start. Check Settings → Privacy & Security → Microphone",
                         "麥克風沒有啟動。請檢查系統設定 → 隱私權與安全性 → 麥克風")
                voice_control.play_sound("Basso")
                return
            st["phase"] = "recording"
            timer = threading.Timer(voice_control.RECORD_LIMIT_S, self._vc_timeout)
            timer.daemon = True
            st["timer"] = timer
            timer.start()
            voice_control.play_sound("Tink")
            self._vc_live(True)
            _say(f"Listening… press {voice_control.HOTKEY_LABEL} again to send",
                 f"聆聽中…再按一次 {voice_control.HOTKEY_LABEL} 送出")
        finally:
            if st["phase"] == "working":
                st["phase"] = "idle"

    def _vc_timeout(self) -> None:
        """Nobody pressed it again: the recording is deleted unheard and nothing is sent."""
        st = self._vc()
        with st["mu"]:
            if st["phase"] != "recording":
                return
            st["phase"] = "working"
        try:
            st["timer"] = None
            self._vc_live(False)
            voice_control._remove(self._mic_halt())
            voice_control.play_sound("Basso")
            _say("Voice control stopped listening after 2 minutes. Nothing was sent",
                 "語音控制聽了 2 分鐘沒等到送出，已停止。沒有送出任何東西")
        finally:
            st["phase"] = "idle"

    def _vc_stop(self, cfg: dict) -> None:
        st = self._vc()
        path = ""
        try:
            self._vc_cancel_timer()
            self._vc_live(False)
            path = self._mic_halt(apple=True)
            apple_text, self._mic_apple_text = getattr(self, "_mic_apple_text", ""), ""
            voice_control.play_sound("Pop")
            try:
                size = os.path.getsize(path) if path else 0
            except OSError:
                size = 0
            st["wav"] = path                                      # a quit in the middle of the transcription deletes it
            if size < voice_control.MIN_AUDIO_BYTES:
                voice_control._remove(path)
                _say("Voice control heard nothing. Nothing was sent", "語音控制沒有聽到聲音，沒有送出任何東西")
                return
            path = st["wav"] = self._mic_wav(path)                 # the recorder writes raw PCM; the engine reads a .wav
            # with Apple's live words: whisper's text within 2 s, Apple's when whisper fails or is late (or "all Apple");
            # without them: the resident whisper
            text = (self._mic_whisper_or_apple(apple_text, wav_path=path) if apple_text else None) or stt_server.resident(path, final=True)
            if text is not None:
                voice_control._remove(path)
                why = "" if text else "empty"
            else:
                text, why = voice_control.transcribe_local(path)   # deletes the recording, whatever happens
            path = st["wav"] = ""
            if not text:
                if why == "no_engine":
                    _say("Voice control needs the on-device speech engine and it is not installed. Open Settings → Telegram Bridge and press Install local STT",
                         "語音控制要用這台電腦上的語音辨識，但還沒安裝。到設定 → Telegram Bridge 按「安裝本地 STT」")
                elif why == "empty":
                    _say("Voice control could not make out any words. Nothing was sent", "語音控制聽不出任何字詞，沒有送出任何東西")
                else:
                    _say("The on-device speech engine failed. Nothing was sent", "這台電腦上的語音辨識失敗了，沒有送出任何東西")
                voice_control.play_sound("Basso")
                return
            self._vc_review(cfg, text)
        finally:
            if path:
                voice_control._remove(path)
            st["wav"] = ""
            st["phase"] = "idle"

    def _vc_review(self, cfg: dict, text: str) -> None:
        """Nothing is typed yet: the page shows the words and the tab they would go to; the person sends them (or not)."""
        primary = self._bots_primary_tab() if cfg["target"] == "primary" else ("", "", "")
        active = getattr(self, "_active_sid", "") or main.load_config().get("last_active_tab", "") or ""
        sid, why = voice_control.resolve_target(cfg["target"], primary, active,
                                                [s for s, x in list(self.sessions.items()) if getattr(x, "alive", True)])
        shown = " ".join(text.split())[:80]
        if not sid:
            _say({"no_primary": "Voice control has no primary bot to send to (Settings lets you pick the active tab instead). Not sent: ",
                  "primary_asleep": "The primary bot has no tab open, so voice control sent nothing. Not sent: ",
                  "no_active": "No tab is on screen, so voice control sent nothing. Not sent: "}[why] + shown,
                 {"no_primary": "語音控制沒有主要 Bot 可以送（也可以在設定改成送到目前分頁）。沒送出：",
                  "primary_asleep": "主要 Bot 沒有開著的分頁，語音控制沒有送出。沒送出：",
                  "no_active": "目前沒有分頁在畫面上，語音控制沒有送出。沒送出："}[why] + shown)
            voice_control.play_sound("Basso")
            return
        label = self._vc_label(sid)
        voice_control.bring_to_front(getattr(self, "_window", None))
        if not self._vc_page("window.__sfVoiceReview && window.__sfVoiceReview(%s, %s, %s)" % (
                json.dumps(text), json.dumps(sid), json.dumps(label))):
            _say("Voice control could not show the words, so it sent nothing. Not sent: " + shown,
                 "語音控制沒辦法顯示這段文字，沒有送出。沒送出：" + shown)
            voice_control.play_sound("Basso")
            return
        _say("Check the words in ShellBot, Enter sends", "到 ShellBot 看一下文字，按 Enter 送出")

    def _vc_label(self, sid: str) -> str:
        try:
            return str(self._notice_label(sid) or "")
        except Exception:
            return ""

    def voice_control_send(self, sid: str = "", text: str = "") -> str:
        """The words the person looked over in the review box, typed into tab `sid`. Same rules as the hotkey always had:
        the switch must still be on, the tab alive, and a tab waiting on a decision is not typed into."""
        def out(ok: bool, reason: str = "", **more) -> str:
            return json.dumps({"ok": ok, **({"reason": reason} if reason else {}), **more})
        if not self._vc_settings()["enabled"]:
            return out(False, "off")
        text = str(text or "").strip()[:8000]
        if not text:
            return out(False, "empty")
        s = self.sessions.get(sid)
        if not s or not getattr(s, "alive", True):
            _say("That tab is gone, so voice control sent nothing", "那個分頁已經不在了，語音控制沒有送出")
            voice_control.play_sound("Basso")
            return out(False, "no_session")
        try:
            snap = self._agent_status_snapshot(sid)
            if snap and sf_notify.classify(snap[0] if isinstance(snap, tuple) else snap) == "BLOCKED":
                _say("That tab is waiting on a decision, so voice control did not type into it. Answer it by hand",
                     "那個分頁正在等你做決定，語音控制沒有打字進去。請自己回答它")
                voice_control.play_sound("Basso")
                return out(False, "blocked")
        except Exception:
            _swallow("voice_control:snapshot")
        try:
            r = json.loads(self._mic_inject_text(sid, text))
        except Exception:
            r = {}
        label = self._vc_label(sid)
        if r.get("injected"):
            _say(f"Sent to {label or sid}", f"已送到「{label or sid}」")
            return out(True, injected=True)
        _say("Voice control could not send to that tab", "語音控制送不進那個分頁")
        voice_control.play_sound("Basso")
        return out(False, "failed")
