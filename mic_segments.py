"""Live words while the microphone records, a segment at a time.

Re-reading the whole recording on every update got slower the longer the person talked (56 s took 2-3 s and 112 s
4-6 s per update on an M4, 12/17). Instead the recording is read in segments: once the current one is longer than
SEG_MAX, it is cut at its quietest 200 ms between SEG_MIN and SEG_MAX, that part is transcribed once and kept, and
updates read only what came after. Each update then costs about the same (~0.6 s with small-q5_1).

中文摘要：錄音時的即時字分段轉。整段重轉會越講越慢（56 秒每次 2～3 秒、112 秒 4～6 秒）。現在目前這段超過 25 秒，
就在 18～25 秒之間最安靜的 200 毫秒切開，前段轉一次定稿，之後只轉後面新的部分，每次約 0.6 秒。
"""
from array import array

RATE = 32000                 # bytes per second: 16 kHz, 16-bit, mono
SEG_MAX = 25 * RATE
SEG_MIN = 18 * RATE
FRAME = RATE // 5            # 200 ms
MIN_AUDIO = RATE // 2        # under half a second: nothing to show yet (the first words come sooner, 12/17)


def _cjk(ch: str) -> bool:
    o = ord(ch)
    return 0x3000 <= o <= 0x30FF or 0x3400 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF


def join(a: str, b: str) -> str:
    """Two pieces of text: a space between them, except between Chinese or Japanese characters."""
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return a or b
    return a + ("" if _cjk(a[-1]) and _cjk(b[0]) else " ") + b


def quiet_cut(pcm: bytes, lo: int, hi: int) -> int:
    """The start of the quietest 200 ms in pcm[lo:hi] (an even byte offset): where to end a segment."""
    lo, hi = lo // 2 * 2, min(hi, len(pcm)) // 2 * 2
    best, at = None, hi
    step = FRAME // 2
    for off in range(lo, max(lo, hi - FRAME) + 1, step):
        frame = array("h")
        frame.frombytes(pcm[off:off + FRAME])
        if not frame:
            break
        energy = sum(s * s for s in frame[::4])   # every 4th sample is enough to compare loudness
        if best is None or energy < best:
            best, at = energy, off
    return at


class Segmenter:
    """The words so far for one recording. step() takes the whole PCM recorded so far and a function that turns PCM
    into text (None when the engine failed); it returns the text, or None when the engine failed."""

    def __init__(self):
        self.offset = 0
        self.done = ""

    def step(self, pcm: bytes, transcribe):
        while len(pcm) - self.offset > SEG_MAX:   # more than one when updates fell behind
            cut = quiet_cut(pcm, self.offset + SEG_MIN, self.offset + SEG_MAX)
            head = transcribe(pcm[self.offset:cut])
            if head is None:
                return None
            self.done, self.offset = join(self.done, head), cut
        rest = pcm[self.offset:]
        if len(rest) < MIN_AUDIO:
            return self.done
        live = transcribe(rest)
        if live is None:
            return None
        return join(self.done, live)
