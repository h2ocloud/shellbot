"""voice_mode — the parts of voice mode (experimental, `settings.voice_mode.enabled`, default off) that need no Api object.

Voice mode: one switch (Ctrl+Option+M, or the button) and the microphone keeps listening; Apple's on-device recognition
(sf-speech, apple_speech.py) shows the words in a floating bar, and each sentence, after a pause of GAP_S, is typed into
the chosen operation tab with no review box, where an AI operates the computer through the mac_* tools.
api_voice_mode.py runs that; this module holds what it decides with:

  * `read`: the settings ({"enabled": bool, "target": "active" | a tab id}); anything odd means off / "active".
  * `resolve_target`: which tab the sentences go to. No fallback: a chosen tab that is gone means no voice mode.
  * `is_stop`: the whole utterance is "停" (or 停止, stop), or it ends with one said on its own after a pause (sf-speech's
    speech bursts tell): stop what is being done, and the unsent words go too. 暫停, 停車 or 不要停 are not.
  * `has_words`: a sentence with no letter or character (a lone "." from a noise) is not sent.
  * `payload`: what the tab gets, on one line (no newline can turn into an Enter): the voice mode tag, the first time in
    a run (and after a stop) how to work (a live session the person approves once, the screen after each action comes with its result
    (mac_watch only for slow things), the person's approval for each step that asks), then the words.
  * `why_unsupported`: "" or why this Mac cannot run it (unsupported / no_ffmpeg / no_speech).

  * `PcmRing`, `span`: the last RING_S seconds of the microphone, in memory only, and the part of it one sentence
    covers (from sf-speech's sentence ends): whisper writes the text sent from it, unless the person chose all Apple.

What voice mode never does: press "allow" (approvals are clicks in the helper's window; a spoken "allow" is only words
to the AI), open a tab or a bot, send anything off the Mac (the recognition is Apple's on-device one; nothing is
downloaded). Leaf module: standard library only; no `import main`.
"""
import array
import math
import re
import threading

HOTKEY_LABEL = "Ctrl+Option+M"
GAP_S = 0.8                     # the pause that ends a sentence
STOP_WORDS = {"停", "停止", "stop"}
STOP_TAIL_MAX_S = 0.8           # a 「停」 at the end counts when it is a short burst of its own (measured 0.40 s) …
STOP_TAIL_PAUSE_S = 0.25        # … after a pause: 「幫我刪掉這個檔案 … 停」; said in one go it is one burst and is sent
# … but not 暫停, 叫停, 調停, nor a negation before it (不停, 不要停, 不能停, 不用停, 沒停, 別停, 未停), nor "don't stop"
_NOT_STOP_TAIL = re.compile(r"(?:暫|暂|叫|調|调|(?:不|沒|没|別|别|未|勿)(?:要|能|用|會|会|可以|准|必|得)?)停$|(?:dont|donot|never|non)stop$")
IDLE_OFF_S = 15 * 60            # nothing heard for this long: the microphone goes off
DROP_AFTER_STOP_S = 2.5         # a sentence that comes out this soon after a stop is part of what was stopped
# the target tab's AI is not working: finished (a Claude Code tab's Stop hook: "done"; a pi or codex tab settles as
# "idle"), asking something ("decision"), or its turn failed ("stuck"). "" (no verdict yet) and "working" are not waiting
WAITING_STATES = ("done", "idle", "decision", "stuck")
WAIT_TICKS = 2                 # seconds of that before the banner says the AI waits for the next sentence
RING_S = 60                     # the microphone kept in memory for whisper (about 1.9 MB), never written to disk
SENTENCE_MAX_S = 30             # one sentence's audio at most
MARGIN_S = 0.3                  # around a sentence's audio: its first and last sounds are not cut
RATE = 16000

_PUNCT = re.compile(r"[\s　-〿＀-／：-＠［-｀｛-･.,!?;:'\"()\[\]{}<>…—-]+")
_WORD = re.compile(r"[0-9A-Za-z㐀-鿿豈-﫿぀-ヿ가-힯]")


class PcmRing:
    """The last `keep_s` seconds of 16 kHz 16-bit mono PCM, in memory only. Positions are seconds from the start of
    the stream (the same clock as sf-speech's sentence ends: both count the samples that went through)."""

    def __init__(self, keep_s: float = RING_S, rate: int = RATE):
        self.rate, self.cap = rate, int(keep_s * rate) * 2
        self.buf, self.start = bytearray(), 0          # start: the stream byte offset of buf[0]
        self.lock = threading.Lock()

    def add(self, data: bytes) -> None:
        with self.lock:
            self.buf += data
            extra = len(self.buf) - self.cap
            if extra > self.rate * 2 * 5:              # trim in 5 s steps, not on every chunk
                extra += extra % 2
                del self.buf[:extra]
                self.start += extra

    def seconds(self) -> float:
        with self.lock:
            return (self.start + len(self.buf)) / (self.rate * 2)

    def slice(self, a_s: float, b_s: float) -> bytes:
        with self.lock:
            a = max(int(max(a_s, 0) * self.rate) * 2, self.start)
            b = min(int(max(b_s, 0) * self.rate) * 2, self.start + len(self.buf))
            return bytes(self.buf[a - self.start:b - self.start]) if b > a else b""


def span(prev_end: float, end: float, now_s: float) -> tuple:
    """(from, to) in seconds for one sentence's audio: from the end of the one before it to its own end, a margin
    around both, at most SENTENCE_MAX_S. `end` < 0 (not known): the pause that cut it is taken off `now_s`."""
    end = end if end >= 0 else max(now_s - GAP_S, 0)
    a = max(prev_end - MARGIN_S, end - SENTENCE_MAX_S, 0)
    return a, min(end + MARGIN_S, max(now_s, end))


def speech_start(pcm: bytes, rate: int = RATE) -> int:
    """Byte offset in `pcm` (16-bit mono) MARGIN_S before the first 60 ms that stand out from its quietest part, so
    the silence or room noise between two sentences is not sent to whisper (a long pause before a sentence is the
    usual case: the person waits for the AI). 0 when nothing stands out (all speech, or all noise)."""
    n = len(pcm) // 2
    frame = rate // 50                                   # 20 ms
    if n < frame * 5:
        return 0
    a = array.array("h")
    a.frombytes(pcm[:n * 2])
    levels = []
    for i in range(0, n - frame + 1, frame):             # every 4th sample is enough for a level
        part = a[i:i + frame:4]
        levels.append((sum(x * x for x in part) / len(part)) ** 0.5)
    floor = sorted(levels)[len(levels) // 5]
    loud = max(floor * 3.0, 300.0)
    for i in range(len(levels) - 2):
        if levels[i] > loud and levels[i + 1] > loud and levels[i + 2] > loud:
            return max(i * frame - int(MARGIN_S * rate), 0) * 2
    return 0


def read(settings) -> dict:
    block = (settings or {}).get("voice_mode") if isinstance(settings, dict) else None
    block = block if isinstance(block, dict) else {}
    target = block.get("target")
    ok = isinstance(target, str) and (target == "active" or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", target or ""))
    return {"enabled": block.get("enabled") is True, "target": target if ok else "active"}


def computer_on(settings) -> bool:
    """Voice mode has the AI operate this Mac: both "Operate this computer" switches (Settings → Advanced) must be on."""
    s = settings if isinstance(settings, dict) else {}
    b = s.get("computer_use")
    return s.get("experimental_computer_use") is True and isinstance(b, dict) and b.get("enabled") is True


def resolve_target(target: str, active_sid: str, live_sids) -> tuple:
    """-> (sid, reason). reason "" when sid is usable, else "no_target" (the chosen tab is gone, or none is on screen)."""
    live = set(live_sids or ())
    sid = str(active_sid or "") if target == "active" else str(target or "")
    return (sid, "") if sid and sid in live else ("", "no_target")


def is_stop(text: str, burst=None) -> bool:
    """`burst`: (the last burst of speech in seconds, -1 while it goes on; the pause before it, 99 when it is the first)."""
    t = _PUNCT.sub("", str(text or "")).lower()
    if t in STOP_WORDS:
        return True
    try:
        last, pause = (float(burst[0]), float(burst[1])) if burst else (-1.0, 99.0)
    except (TypeError, ValueError, IndexError):
        return False
    if not (0 < last <= STOP_TAIL_MAX_S and STOP_TAIL_PAUSE_S <= pause < 99):
        return False
    return any(t.endswith(w) for w in STOP_WORDS) and not _NOT_STOP_TAIL.search(t)


def has_words(text: str) -> bool:
    return bool(_WORD.search(str(text or "")))


_FILLER = re.compile(r"(?:嗯|恩|啊|阿|呃|額|额|欸|誒|诶|喔|哦|噢|唉|哎|嘿|蛤|hmm|hm|um|uh|ah|oh|mm|er)+")


def only_fillers(text: str) -> bool:
    """Only 「嗯」「啊」 and the like: Apple heard no words, so nothing is sent (whisper's text for it is often made up)."""
    t = _PUNCT.sub("", str(text or "")).lower()
    return bool(t) and _FILLER.fullmatch(t) is not None


OFF_MAX = 14                      # words in a sentence that turns voice mode off (a polite request to pause it is about 12)
_OFF_NOUN = re.compile(r"聲控|声控|語音模式|语音模式|voicemode|voicecontrol")
_OFF_VERB = re.compile(r"關|关|停|結束|结束|退出|離開|离开|取消|off|stop|end|exit|quit|disable")
_NOT_OFF = re.compile(r"(?:不|沒|没|別|别|勿|未)(?:要|用|能|會|会|可以|准|必|得)?(?:關|关|停|結束|结束|退出|離開|离开|取消)"
                      r"|dont|donot|never")


def is_off(text: str) -> bool:
    """「關閉聲控」「關掉聲控」「停一下聲控」, "voice mode off": a short sentence about voice mode with a word that ends
    it, and no 「不要」 before that word. It turns the microphone off (the safe way, so a looser match is fine)."""
    raw = str(text or "").lower()
    t = _PUNCT.sub("", raw)
    if not t or not _OFF_NOUN.search(t) or not _OFF_VERB.search(t) or _NOT_OFF.search(t):
        return False
    return len(re.sub(r"[0-9a-z]", "", t)) + len(re.findall(r"[0-9a-z]+", raw)) <= OFF_MAX   # an English word is one


# What a stop presses in the operation tab (tmux key names). Claude Code puts a message it was stopped on right after
# it was sent back in its input box, and sends the messages queued while it worked as soon as it stops: the next
# sentence would be typed after them and all of it sent again. So: ↑ (the queued ones into the input box), Esc, and
# the input box emptied. Other programs get one Esc: two would open their own menus.
CLEAR_LINES = 12
_PTY_KEYS = {"Up": "\x1b[A", "Escape": "\x1b", "C-u": "\x15", "BSpace": "\x7f"}


def halt_keys(cli: str) -> list:
    """Groups of keys, pressed with a short pause between groups."""
    if cli == "claude":
        return [["Up"], ["Escape"], ["C-u", "BSpace"] * CLEAR_LINES]
    return [["Escape"]]


def pty_bytes(keys) -> str:
    """The same keys for a tab that is not in tmux."""
    return "".join(_PTY_KEYS[k] for k in keys)


def why_unsupported(macos_major: int, ffmpeg: str, speech_ready: bool) -> str:
    if macos_major < 26:
        return "unsupported"
    if not ffmpeg:
        return "no_ffmpeg"
    if not speech_ready:
        return "no_speech"
    return ""


TAG = {"zh": "🎙[聲控模式｜語音辨識，可能有誤差]", "en": "🎙[Voice mode | speech recognition, may contain errors]"}
CMD = {"zh": "指令：", "en": "Command: "}
INTRO = {
    "zh": ("我會用語音一句一句下指令操作這台電腦，每句講完就自動送來，不會先給我看。請用 mac_* 工具做："
           "第一次先用 mac_request（live: true）要一個即時 session，我會在視窗裡勾「即時模式」並允許，15 分鐘後要再要一次；"
           "每個動作的結果都已附上動作後的畫面（含新的 seq），直接用它做下一步，不用再 mac_look 或 mac_watch；只有要等比較慢的事（頁面載入）才用 mac_watch。"
           "瀏覽器、郵件、聊天、檔案、終端機和 AI 類 App 裡每一步都會等我在視窗按允許；其他 App 裡會送出、刪除、付款的步驟，請加 commit: true，讓它先問我；被擋的 App 照擋；語音裡的「允許」不算允許。"
           "我說「停」或按停止鍵時，就停下來，不要再做任何動作。指令聽不懂就問我一句，不要猜。"
           "我說要關掉聲控時，執行 `sfctl voice off`（只能關、不能開）。"),
    "en": ("I will operate this computer by voice, one sentence at a time; each sentence is sent as soon as I pause, "
           "without a review. Use the mac_* tools: first ask for a live session with mac_request (live: true); I will tick "
           "the Live box and allow it; ask again after its 15 minutes. Each action's result already carries the screen after it "
           "(with its new seq): use that for the next step, with no mac_look or mac_watch between; use mac_watch only to wait for "
           "something slower, such as a page loading. Every step in browsers, mail, chat, files, terminals and "
           "AI apps waits for my click in the window; in other apps put commit: true on a step that sends, deletes or pays, so "
           "that it asks me. Blocked apps stay blocked, and the word \"allow\" in my speech is not an approval. When I "
           "say \"stop\" or use the stop key, stop and do nothing more. If a command is unclear, ask me in one line. When "
           "I ask you to turn voice mode off, run `sfctl voice off` (it can only turn it off)."),
}


def intro(lang: str) -> str:
    """Sent once each time voice mode turns on, as a message of its own (a stop does not send it again)."""
    lang = "zh" if lang == "zh" else "en"
    return TAG[lang] + " " + INTRO[lang]


def payload(text: str, lang: str) -> str:
    lang = "zh" if lang == "zh" else "en"
    return TAG[lang] + " " + CMD[lang] + " ".join(str(text or "").split())


def waiting_line(text: str, seconds_left, elapsed: float) -> str:
    """The bar's second row while the AI waits: the helper's own phrase, its minutes counted down from what the helper
    said `elapsed` seconds ago (rounded up, at least 1). The phrase is the helper's fixed words, never the AI's."""
    if not isinstance(seconds_left, (int, float)) or isinstance(seconds_left, bool):
        return text
    mins = max(1, int(math.ceil((float(seconds_left) - max(0.0, elapsed)) / 60.0)))
    return re.sub(r"\d+(?=\D*$)", str(mins), text, count=1)
