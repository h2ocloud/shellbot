"""Api mixin — voice mode (experimental, `settings.voice_mode.enabled`, default off, macOS 26+): talk, and an AI in the
operation tab operates the computer.

On (Ctrl+Option+M, or the button; `voice_mode_toggle`): ffmpeg records the default microphone into a pipe, straight into
sf-speech (`--stdin --gap 0.8 --bar`): Apple's on-device recognition, a floating bar with a red dot and the words, and a
sentence after each pause. The audio passes through here on its way (a pump thread) and its last minute stays in
memory (voice_mode.PcmRing); unless the person chose all Apple, whisper writes each sentence's text from its own audio
(stt_server.text_within, at most 2 s, in a worker thread so that 「停」 is never kept waiting), and Apple's words go
when whisper fails or is late. A sentence is typed into the operation tab with voice_mode's tag (the first one of a run
also says how to work), with no review box: the push-to-talk microphone keeps its review box. Nothing is written to
disk.

Stop what is being done (the microphone stays on): saying 「停」 on its own, or at the end after a pause (heard in the
volatile words, about a second; then the words before it are not sent either), Esc in
ShellBot's window (`voice_mode_halt`). Then the sentence being spoken is dropped, the helper ends every session (its
`voice` tool: like the stop key, it can only end), and the tab gets one Esc, which interrupts the AI's turn.
Off (the microphone too): the switch or the hotkey again, the settings switch, the helper's stop key, the screen locking,
a session that ran out (the helper's `voice` state), IDLE_OFF_S with nothing heard, sf-speech or ffmpeg ending, and
ShellBot quitting.

A sentence is not typed while the tab shows its own question (a permission prompt, a choice): words and an Enter would
answer it, so the bar says so and the person answers by hand. Sounds from the speakers are heard as well and sent; the
settings say so. The page words every reason (web/voice_mode.js);
here only the bar's words, which sf-speech draws. A spoken "allow" is only words to the AI:
approvals are clicks in the helper's window. The log has counts and reasons, never the words.
"""
import json
import os
import queue
import subprocess
import threading
import time

import agent_status
import apple_speech
import computer_panel
import sf_lang
import sf_notify
import stt_server
import tmux_sessions
import voice_control
import voice_hotkey
import voice_mode
import voice_tab_switch
from api_host import main
from sf_log import _dlog, _swallow

_HELPER_OFF = {"stop_key", "banner_stop", "screen_locked", "expired"}   # the helper ended: voice mode goes too


def _lang() -> str:
    return "zh" if sf_lang._UI_LANG == "zh" else "en"


def _words(pair) -> str:
    return pair[1] if _lang() == "zh" else pair[0]


class VoiceModeApiMixin:
    _VM_HOTKEY = voice_hotkey.MODE           # tests put a fake here: no test registers a real hotkey
    _VM_POPEN = subprocess.Popen             # tests put a fake here: no test opens the microphone
    _VM_VOICE = staticmethod(computer_panel.voice)   # tests put a fake here: no test reaches the helper
    _VM_APPS = staticmethod(voice_tab_switch.installed_apps)   # and here: a test's own app names
    _VM_TICK_S = 1.0

    def _vm(self) -> dict:
        return self.__dict__.setdefault("_vm_state", {
            "on": False, "mu": threading.Lock(), "registered": False, "ffmpeg": None, "stream": None, "ctl": None,
            "sid": "", "label": "", "first": True, "sent": 0, "dropped": 0, "drop_until": 0.0, "heard_at": 0.0,
            "end_seq": None, "run": 0, "halts": 0, "starting": False, "blocked": 0, "gen": 0, "cut_end": 0.0,
            "ring": None, "q": None, "whisper": 0})

    def _vm_settings(self) -> dict:
        """voice_mode.read, plus "computer": both "Operate this computer" switches are on."""
        try:
            s = main.load_config().get("settings") or {}
        except Exception:
            s = {}
        return dict(voice_mode.read(s), computer=voice_mode.computer_on(s))

    def _vm_why(self) -> str:
        return voice_mode.why_unsupported(apple_speech.macos_major(), self._mic_ffmpeg(), bool(apple_speech.binary()))

    def _vm_page(self, state: dict) -> None:
        win = getattr(self, "_window", None)
        if not win:
            return
        try:
            win.evaluate_js(f"window.__sfVoiceMode && window.__sfVoiceMode({json.dumps(state, ensure_ascii=False)})")
        except Exception:
            _swallow("voice_mode:page")

    def _vm_note(self, text: str) -> None:
        """A line on the bar's second row."""
        ctl = self._vm().get("ctl")
        if ctl is None or not text:
            return
        try:
            ctl.write("note " + " ".join(str(text).split())[:200] + "\n")
            ctl.flush()
        except (OSError, ValueError):
            pass

    # ── js_api ──────────────────────────────────────────────────────────────
    def voice_mode_state(self) -> str:
        cfg, why = self._vm_settings(), self._vm_why()
        st = self._vm()
        return json.dumps({"supported": not why, "why": why, "enabled": cfg["enabled"], "computer": cfg["computer"], "on": st["on"],
                           "target": cfg["target"], "sid": st["sid"] if st["on"] else "", "hotkey": voice_mode.HOTKEY_LABEL})

    def voice_mode_toggle(self, active_sid: str = "") -> str:
        if self._vm()["on"]:
            self._vm_off("toggle")
            return json.dumps({"ok": True, "on": False, "reason": "", "target_label": "", "sid": ""})
        return json.dumps(self._vm_start(str(active_sid or "")))

    def voice_mode_halt(self) -> str:
        """Esc in ShellBot's window: stop what the AI is doing; the microphone stays on."""
        if not self._vm()["on"]:
            return json.dumps({"ok": True, "stopped": False})
        self._vm_halt_now("esc")
        return json.dumps({"ok": True, "stopped": True})

    # ── hotkey life ─────────────────────────────────────────────────────────
    def _voice_mode_sync(self) -> bool:
        """The hotkey exists while the setting is on and "Operate this computer" too (macOS); turning either off also
        turns voice mode off."""
        try:
            st, cfg = self._vm(), self._vm_settings()
            want = cfg["enabled"] and cfg["computer"] and voice_control.supported()
            if want and not st["registered"]:
                ok, msg = self._VM_HOTKEY.register(self._voice_mode_press)
                st["registered"] = bool(ok)
                _dlog("voice", f"voice mode hotkey register ok={ok}: {msg}")
            elif not want and st["registered"]:
                self._VM_HOTKEY.unregister()
                st["registered"] = False
            if not (cfg["enabled"] and cfg["computer"]) and st["on"]:
                self._vm_off("setting")
            return st["registered"]
        except Exception:
            _swallow("voice_mode:sync")
            return False

    def _voice_mode_shutdown(self) -> None:
        try:
            st = self._vm()
            if st["registered"]:
                self._VM_HOTKEY.unregister()
                st["registered"] = False
            self._vm_off("quit", page=False)
        except Exception:
            _swallow("voice_mode:shutdown")

    def _voice_mode_press(self) -> None:
        threading.Thread(target=self._vm_press_run, daemon=True, name="voice-mode-press").start()

    def _vm_press_run(self) -> None:
        if self._vm()["on"]:
            self._vm_off("hotkey")
            return
        active = getattr(self, "_active_sid", "") or main.load_config().get("last_active_tab", "") or ""
        r = self._vm_start(active)
        if not r["ok"]:
            voice_control.play_sound("Basso")
            self._vm_page({"on": False, "why": r["reason"]})

    # ── on / off ────────────────────────────────────────────────────────────
    def _vm_start(self, active_sid: str) -> dict:
        def no(reason):
            return {"ok": False, "on": False, "reason": reason, "target_label": "", "sid": ""}
        st, cfg = self._vm(), self._vm_settings()
        if not cfg["enabled"]:
            return no("disabled")
        if not cfg["computer"]:
            return no("no_computer")                       # nothing on this Mac for the AI to operate with
        why = self._vm_why()
        if why:
            return no(why)
        proc = getattr(self, "_mic_proc", None)
        if proc is not None and proc.poll() is None:
            return no("busy")                                  # the push-to-talk microphone is recording
        live = [s for s, x in list(self.sessions.items()) if getattr(x, "alive", True)]
        sid, reason = voice_mode.resolve_target(cfg["target"], active_sid, live)
        if not sid:
            return no(reason)
        s = self.sessions.get(sid)
        if not main.bridge_telegram._detect_ai(getattr(s, "cmd", "") or ""):
            return no("not_ai")
        label = self._session_label(sid, s)
        tabs = self._vm_tab_names(sid, live)
        with st["mu"]:
            if st["on"]:
                return {"ok": True, "on": True, "reason": "", "target_label": st["label"], "sid": st["sid"]}
            if st["starting"]:
                return no("busy")
            st["starting"] = True
        try:                                                   # no lock held while the processes start
            stt_server.set_tabs(tabs)                      # 「切到研究那個分頁」: names whisper has seen written
            ok = self._vm_spawn(st, tabs)
            seq = self._vm_helper_seq() if ok else None
        except Exception:
            _swallow("voice_mode:start")
            ok, seq = False, None
        with st["mu"]:
            st["starting"] = False
            if not ok:
                return no("ended")
            st.update(on=True, sid=sid, label=label, first=True, sent=0, dropped=0, drop_until=0.0, blocked=0, whisper=0,
                      cut_end=0.0, ask=None, switched=False,
                      heard_at=time.time(), end_seq=seq, run=st["run"] + 1, halts=0)
            run = st["run"]
        threading.Thread(target=self._vm_watch, args=(run,), daemon=True, name="voice-mode-watch").start()
        threading.Thread(target=self._vm_worker, args=(run, st["q"]), daemon=True, name="voice-mode-text").start()
        stt_server.warm_for_recording(live=False)              # the model that writes the text, unless all Apple
        voice_control.play_sound("Tink")
        _dlog("voice", f"voice mode on -> {sid}")
        self._vm_page({"on": True, "label": label, "sid": sid})     # the button turns red before the typing
        target = self.sessions.get(sid)
        if target is not None and not self._vm_blocked(sid):
            self._vm_intro(target)
        return {"ok": True, "on": True, "reason": "", "target_label": label, "sid": sid}

    def _vm_tab_names(self, sid: str, live) -> list:
        """The open tabs' names as the tab bar shows them, the operation tab first; a tab without a name of its own
        (only its id) is left out. For the speech engines' word lists, so that a tab's name said aloud comes out right."""
        out = []
        for x in [sid] + [y for y in live if y != sid]:
            try:
                name = self._session_label(x, self.sessions.get(x))
            except Exception:
                continue
            if name and name != x and name not in out:
                out.append(name)
        return out

    def _vm_spawn(self, st: dict, tabs=()) -> bool:
        """ffmpeg (the default microphone, 16 kHz mono PCM on a pipe) into sf-speech, with a control pipe for the bar.
        `tabs`, the open tabs' names, and the word 「分頁」 go first in Apple's list of words to expect."""
        exe, ffmpeg = apple_speech.binary(), self._mic_ffmpeg()
        c = stt_server.choices()
        locale = apple_speech.locale_for(c["language"], c["ui"])
        idle = _words(("Listening… say “stop” to stop", "聆聽中…說「停」就停"))
        try:
            rec = self._VM_POPEN([ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "avfoundation", "-i", ":default",
                                  "-ac", "1", "-ar", "16000", "-flush_packets", "1", "-f", "s16le", "-acodec", "pcm_s16le", "-"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as e:
            _dlog("voice", f"voice mode: the recorder did not start: {e}")
            return False
        r, w = os.pipe()
        stream = apple_speech.Stream(["--stdin", "--locale", locale, "--gap", str(voice_mode.GAP_S), "--bar", idle,
                                      "--control-fd", str(r)] + apple_speech.context_args(extra=list(tabs) + ["分頁"]),
                                     exe, on_sentence=self._vm_sentence,
                                     on_volatile=self._vm_volatile, stdin=subprocess.PIPE, popen=self._VM_POPEN,
                                     pass_fds=(r,))
        started = stream.start()
        os.close(r)
        if not started:
            os.close(w)
            self._vm_kill(rec)
            return False
        ring = voice_mode.PcmRing()
        st.update(ffmpeg=rec, stream=stream, ctl=os.fdopen(w, "w", buffering=1), ring=ring, q=queue.Queue())
        threading.Thread(target=self._vm_pump, args=(rec.stdout, stream.proc.stdin, ring), daemon=True,
                         name="voice-mode-pump").start()
        return True

    @staticmethod
    def _vm_pump(src, dst, ring) -> None:
        """ffmpeg's PCM into sf-speech, the last minute kept in memory on the way. ffmpeg's end reaches sf-speech as EOF."""
        try:
            while True:
                data = src.read1(3200) if hasattr(src, "read1") else src.read(3200)
                if not data:
                    break
                ring.add(data)
                dst.write(data)
                dst.flush()
        except (OSError, ValueError):
            pass
        finally:
            for f in (dst, src):
                try:
                    f.close()
                except Exception:
                    pass

    @staticmethod
    def _vm_kill(proc) -> None:
        if proc is None:
            return
        try:
            if proc.poll() is None:
                try:
                    proc.stdin.write(b"q")
                    proc.stdin.flush()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=2)
                except Exception:
                    proc.terminate()
                    proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _vm_off_soon(self, reason: str) -> None:
        """_vm_off from sf-speech's reader or the text worker: it stops their own processes, so not on their thread."""
        threading.Thread(target=self._vm_off, args=(reason,), daemon=True, name="voice-mode-off").start()

    def _voice_mode_rpc(self, cmd: str, args: dict) -> dict:
        """`sfctl voice off` and `sfctl voice status`. Off only: nothing outside this window turns voice mode on."""
        st = self._vm()
        if cmd == "voice_mode_off":
            was = bool(st["on"])
            if was:
                _dlog("voice", f"voice mode off asked by sfctl (from {str(args.get('from_sid') or '-')[:12]})")
                self._vm_off_soon("sfctl")
            return {"success": True, "was_on": was,
                    "message": "Voice mode is turning off: the microphone stops." if was else "Voice mode was already off."}
        return {"success": True, "on": bool(st["on"]), "target": st.get("label", "") if st["on"] else ""}

    def _vm_off(self, reason: str, page: bool = True) -> None:
        st = self._vm()
        with st["mu"]:
            if not st["on"]:
                return
            rec, stream, ctl, q = st["ffmpeg"], st["stream"], st["ctl"], st["q"]
            st.update(on=False, ffmpeg=None, stream=None, ctl=None, ring=None, q=None, waiting=None, idle_ticks=0, ask=None,
                      switched=False)
            sent, dropped, halts, blocked, whisper = st["sent"], st["dropped"], st["halts"], st["blocked"], st["whisper"]
        stt_server.set_tabs([])     # the tabs' names were for voice mode: push-to-talk dictation goes back to the app names
        if q is not None:
            q.put(None)
        stopped = 0 if reason in _HELPER_OFF or reason == "quit" else self._vm_end_computer()
        if page:   # first: the button turns grey at once, the processes take a moment to end
            self._vm_page({"on": False, "why": reason, "computer_stopped": stopped > 0})
        if reason != "quit":
            voice_control.play_sound("Pop")
        self._vm_kill(rec)
        if stream is not None:
            stream.stop()
        try:
            if ctl is not None:
                ctl.close()
        except Exception:
            pass
        _dlog("voice", f"voice mode off ({reason}): {sent} sent ({whisper} changed by whisper), {dropped} dropped, {halts} stops, "
                       f"{blocked} not typed (a question on screen), {stopped} computer session(s) ended")

    def _vm_end_computer(self) -> int:
        """Voice mode off ends operating this computer too, every session, whoever started it (typing or voice): the
        person turned the microphone off and should not have to find a second switch; stopping more is the safe side,
        and the red banner's Stop and the session request are there to start again. Through the helper's `voice` tool,
        which can only end (no cooldown: nothing was refused). -> how many ended (0 when the helper is not there)."""
        try:
            reply = self._VM_VOICE("stop", 1.0)
        except Exception:
            _swallow("voice_mode:end_computer")
            return 0
        res = reply.get("result") if isinstance(reply, dict) and reply.get("ok") else None
        try:
            return int(res.get("ended") or 0) if isinstance(res, dict) else 0
        except (TypeError, ValueError):
            return 0

    # ── what was said ───────────────────────────────────────────────────────
    def _vm_volatile(self, text: str) -> None:
        st = self._vm()
        if not st["on"]:
            return
        st["heard_at"] = time.time()
        if voice_mode.is_stop(text, self._vm_burst()) and time.time() >= st["drop_until"]:
            self._vm_halt_now("voice")

    def _vm_sentence(self, text: str) -> None:
        """sf-speech's reader: the stop decision is made here, on Apple's words, at once; a sentence to send goes to the
        worker with where its audio is."""
        st = self._vm()
        if not st["on"]:
            return
        st["heard_at"] = time.time()
        stream, ring = st.get("stream"), st.get("ring")
        end, burst = getattr(stream, "last_end", -1.0), self._vm_burst()
        a, b = voice_mode.span(st["cut_end"], end, ring.seconds() if ring else 0.0)
        capped = end >= 0 and end - st["cut_end"] > voice_mode.SENTENCE_MAX_S   # the window starts after the last end
        st["cut_end"] = end if end >= 0 else b
        if voice_mode.is_off(text):                          # 「關閉聲控」: the microphone goes off, nothing is sent
            self._vm_off_soon("voice")
            return
        if voice_mode.is_stop(text, self._vm_burst()):        # also 「…刪掉這個檔案 … 停」: none of it is sent
            if time.time() >= st["drop_until"]:
                self._vm_halt_now("voice")
            return
        if time.time() < st["drop_until"]:                  # part of what was just stopped
            st["dropped"] += 1
            return
        if not voice_mode.has_words(text) or voice_mode.only_fillers(text):   # whisper's text for 「嗯」 is often made up
            return
        q = st.get("q")
        if q is not None:
            q.put((st["gen"], text, a, b, burst, capped))

    def _vm_worker(self, run: int, q) -> None:
        """One sentence at a time, in order: whisper's text (or Apple's), then typed in. A stop in the meantime (gen
        moved on) drops what is waiting and what whisper is still writing."""
        st = self._vm()
        while st["on"] and st["run"] == run:
            try:
                item = q.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                return
            gen, text, a, b, burst, capped = item
            if gen != st["gen"]:
                st["dropped"] += 1
                continue
            ring = st.get("ring")
            pcm = ring.slice(a, b) if ring is not None else b""
            cut = voice_mode.speech_start(pcm)             # the pause before the sentence is not whisper's to hear
            if capped and pcm and cut < int(0.5 * voice_mode.RATE) * 2:
                _dlog("voice", "text: Apple's words (one sentence of speech longer than the audio kept for it)")
                pcm = b""                                # speech from the window's first moment: it began before it
            pcm = pcm[cut:]
            words = self._mic_whisper_or_apple(text, pcm=pcm) if pcm else text
            if words != text:
                st["whisper"] += 1                       # whisper's words differ from Apple's
            if not st["on"] or st["run"] != run or gen != st["gen"]:
                st["dropped"] += 1                       # stopped while whisper was writing it
                continue
            if voice_mode.is_off(words):
                self._vm_off_soon("voice")
                return
            if voice_mode.is_stop(words, burst):          # whisper heard the 「停」 Apple missed, with the same timing
                self._vm_halt_now("voice")                # rule: on its own, or a short last burst after a pause
                continue
            if voice_mode.has_words(words) and not voice_mode.only_fillers(words) and not self._vm_tab_switch(words):
                self._vm_deliver(words)

    def _vm_deliver(self, text: str) -> None:
        st = self._vm()
        s = self.sessions.get(st["sid"])
        if not s or not getattr(s, "alive", True):
            self._vm_off("no_target")
            return
        if st.get("switched"):          # the person speaks to the AI again: its steps at ShellBot get the usual reason
            st["switched"] = False
            try:
                self._VM_VOICE("switched", 1.0, on=False)
            except Exception:
                _swallow("voice_mode:switched_off")
        if self._vm_blocked(st["sid"]):          # its own question on screen: words and Enter would answer it
            st["blocked"] += 1
            voice_control.play_sound("Basso")
            self._vm_note(_words(("That tab is waiting on a decision: not sent. Answer it by hand",
                                  "那個分頁正在等你做決定，沒有送出，請自己回答")))
            return
        self._vm_intro(s)
        self._send_text_to_session(s, voice_mode.payload(text, _lang()), submit=True)
        st["sent"] += 1
        self._vm_note(_words(("Sent to ", "已送到 ")) + st["label"] + ": " + " ".join(text.split())[:60])

    # ── 「切到研究分頁」: ShellBot's own screen, never the AI's ───────────────────
    def _vm_tab_switch(self, text: str) -> bool:
        """A sentence asking for one of ShellBot's tabs (voice_tab_switch): ShellBot switches its own screen, which the
        AI never operates (ShellBot stays on the helper's blocked list), and speech still goes to the voice target.
        Unsure: one question on the bar, and the next sentence is its answer (「不是」 hands the first sentence to the
        AI). True when the sentence was this, so that it is not typed into the AI's tab."""
        st = self._vm()
        pend, st["ask"] = st.get("ask"), None
        if pend and time.time() - pend["at"] <= voice_tab_switch.ASK_TTL_S:
            got = voice_tab_switch.answer(text, pend["choices"])
            if got == "cancel":
                self._vm_deliver(pend["text"])     # not one of ours: the AI's, as it would have been
                return True
            if got:
                score = dict(zip([c[0] for c in pend["choices"]], pend["scores"])).get(got[0], 0.0)
                self._vm_switch_view(got[0], got[1], score)
                return True
        try:
            d = voice_tab_switch.decide(text, self._vm_tab_list(), self._VM_APPS())
        except Exception:
            _swallow("voice_mode:tab_switch")
            return False
        if d is None:
            return False
        if d["kind"] == "switch":
            self._vm_switch_view(d["sid"], d["label"], d["score"])
            return True
        st["ask"] = {"choices": d["choices"], "scores": d["scores"], "text": text, "at": time.time()}
        voice_control.play_sound("Tink")
        self._vm_note(voice_tab_switch.ask_line(d["choices"], _lang() == "zh"))
        _dlog("voice", f"tab switch: asked which of {len(d['choices'])} tabs")
        return True

    def _vm_tab_list(self) -> list:
        """[(sid, name)] of the open tabs with a name of their own, as the tab bar shows them."""
        out = []
        for sid, s in list(self.sessions.items()):
            if not getattr(s, "alive", True):
                continue
            try:
                name = self._session_label(sid, s)
            except Exception:
                continue
            if name and name != sid:
                out.append((sid, name))
        return out

    def _vm_switch_view(self, sid: str, label: str, score: float) -> None:
        """ShellBot to the front with that tab selected; nothing is typed anywhere, and the voice target stays."""
        st = self._vm()
        win = getattr(self, "_window", None)
        voice_control.bring_to_front(win)
        if win is not None:
            try:
                win.evaluate_js(f"window.__sfHost && window.__sfHost.switchTab({json.dumps(sid)})")
            except Exception:
                _swallow("voice_mode:switch_tab")
        self._vm_note(voice_tab_switch.view_line(label, st["label"], _lang() == "zh"))
        _dlog("voice", f"voice tab switch -> {label} ({sid}, {score:.2f})")
        st["switched"] = True
        try:   # the helper's audit line (sid and score), and the reason an AI step at ShellBot gets while it stands
            self._VM_VOICE("switched", 1.0, switched={"sid": sid, "tab": label, "score": score})
        except Exception:
            _swallow("voice_mode:switched")

    def _vm_intro(self, s) -> None:
        """How voice mode works, once each time it turns on, as a message of its own: when it turns on, or before the
        first sentence when the tab had a question on screen then."""
        st = self._vm()
        if not st["first"]:
            return
        st["first"] = False
        self._send_text_to_session(s, voice_mode.intro(_lang()), submit=True)

    def _vm_blocked(self, sid: str) -> bool:
        """The AI in the tab is asking something (its own permission prompt, a choice): the same test voice control uses."""
        try:
            snap = self._agent_status_snapshot(sid)
            return bool(snap) and sf_notify.classify(snap[0] if isinstance(snap, tuple) else snap) == "BLOCKED"
        except Exception:
            _swallow("voice_mode:snapshot")
            return False

    def _vm_burst(self):
        stream = self._vm().get("stream")
        return getattr(stream, "burst", None)

    def _vm_halt_now(self, source: str) -> None:
        """「停」 or Esc: the sentence being spoken goes, the helper ends every session, the AI's turn is interrupted."""
        st = self._vm()
        st["drop_until"] = time.time() + voice_mode.DROP_AFTER_STOP_S
        st["gen"] += 1              # what waits for whisper, or is being written, is dropped
        ring = st.get("ring")
        if ring is not None:        # sf-speech drops all it heard so far: the next sentence's audio starts after it
            st["cut_end"] = ring.seconds()
        st["halts"] += 1
        ctl = st.get("ctl")
        if ctl is not None:
            try:
                ctl.write("drop\n")
                ctl.flush()
            except (OSError, ValueError):
                pass
        reply = self._VM_VOICE("stop", 2.0)
        ended = (reply or {}).get("result", {}).get("ended", 0) if isinstance(reply, dict) else 0
        s = self.sessions.get(st["sid"])
        if s is not None:
            self._vm_interrupt(s)
        _dlog("voice", f"voice mode stop ({source}): {ended} session(s) ended")
        self._vm_note(_words(("Stopped. Still listening", "已停止，還在聽")))

    def _vm_interrupt(self, s) -> None:
        """The AI's turn stops and nothing it was given is sent again (voice_mode.halt_keys says why and how)."""
        try:
            name = getattr(s, "_tmux_name", None)
            cli = agent_status.worker_kind(str(getattr(s, "cmd", "") or ""))
            for i, keys in enumerate(voice_mode.halt_keys(cli)):
                if i:
                    time.sleep(0.15)             # Esc right after ↑ would read as one escape sequence
                if name:
                    subprocess.run(["tmux", "send-keys", "-t", tmux_sessions.pane_target(name)] + keys,
                                   capture_output=True, timeout=2)
                else:
                    s.write(voice_mode.pty_bytes(keys))
        except Exception:
            _swallow("voice_mode:interrupt")

    # ── what turns it off ───────────────────────────────────────────────────
    def _vm_waiting_tick(self, st: dict) -> None:
        """Once a second: when the target tab's AI has not been working for WAIT_TICKS seconds while a computer session
        is open, the red banner (the helper's fixed phrase and its own minutes) and the bar's second row say the AI is
        waiting for the next sentence; when it works again they stop. The helper is asked only when this changes, and it
        also clears the banner itself at the next step or the end of the session."""
        try:
            state = self._agent_state_for_list(st["sid"]) if st.get("sid") else ""
        except Exception:
            state = ""
        st["idle_ticks"] = st.get("idle_ticks", 0) + 1 if state in voice_mode.WAITING_STATES else 0
        w = st.get("waiting")
        if state == "working" and w is not None:
            st["waiting"] = None
            if w.get("shown"):
                self._vm_waiting_ask(False)
            return
        if w is None and st["idle_ticks"] >= voice_mode.WAIT_TICKS:
            reply = self._vm_waiting_ask(True)
            res = reply.get("result") if isinstance(reply, dict) and reply.get("ok") else None
            shown = isinstance(res, dict) and res.get("shown") is True and isinstance(res.get("text"), str)
            w = st["waiting"] = {"shown": shown, "text": res["text"] if shown else "", "left": res.get("seconds_left") if shown else None,
                                 "at": time.time()}
        if w and w.get("shown"):
            self._vm_note(voice_mode.waiting_line(w["text"], w["left"], time.time() - w["at"]))

    def _vm_waiting_ask(self, on: bool):
        try:
            return self._VM_VOICE("waiting", 1.0, on=on)
        except Exception:                      # no helper, or it did not answer: nothing on screen to keep in step
            return None

    def _vm_helper_seq(self):
        reply = self._VM_VOICE("state", 1.0)
        res = reply.get("result") if isinstance(reply, dict) and reply.get("ok") else None
        return (res.get("end_seq"), res.get("end_reason")) if isinstance(res, dict) else None

    @staticmethod
    def _vm_screen_locked() -> bool:
        try:
            import Quartz
            d = Quartz.CGSessionCopyCurrentDictionary() or {}
            return bool(d.get("CGSSessionScreenIsLocked"))
        except Exception:
            return False

    def _vm_watch(self, run: int) -> None:
        """Once a second while on: the helper's ends (stop key, lock, time out), the screen lock, sf-speech or ffmpeg
        ending, and IDLE_OFF_S with nothing heard."""
        st = self._vm()
        while True:
            time.sleep(self._VM_TICK_S)
            if not st["on"] or st["run"] != run:
                return
            reason = ""
            seq = self._vm_helper_seq()
            if seq is not None and st["end_seq"] is not None and seq[0] != st["end_seq"][0]:
                st["end_seq"] = seq
                if seq[1] in _HELPER_OFF:
                    reason = seq[1]
            elif seq is not None and st["end_seq"] is None:
                st["end_seq"] = seq          # the helper started after voice mode did: its ends count from here on
            if not reason and self._vm_screen_locked():
                reason = "screen_locked"
            stream, rec = st.get("stream"), st.get("ffmpeg")
            if not reason and (stream is None or stream.done.is_set() or (rec is not None and rec.poll() is not None)):
                reason = "ended"
            if not reason and time.time() - st["heard_at"] >= voice_mode.IDLE_OFF_S:
                reason = "idle"
            if reason:
                self._vm_off(reason)
                return
            self._vm_waiting_tick(st)
