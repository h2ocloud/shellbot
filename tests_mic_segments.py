#!/usr/bin/env python3
"""The live words a segment at a time (mic_segments.py).

  - quiet_cut finds the quiet place between two loud stretches, on an even byte offset
  - a segment longer than 25 s is cut between 18 and 25 s at its quietest 200 ms, transcribed once and kept;
    later updates read only what came after
  - an engine failure gives None (the caller goes to whisper-cli), and nothing is kept from that call
  - pieces join without a space between Chinese characters, with one between words

中文摘要：分段即時字的測試：在最安靜處切、超過 25 秒才切、前段只轉一次、引擎失敗回 None、中文不插空格。

Run: .venv/bin/python tests_mic_segments.py
"""
import sys
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import mic_segments as M  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed += 1 if ok else 0
    failed += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if not ok and detail:
        print(f"         {str(detail)[:300]}")


def audio(*parts):
    """(seconds, loudness) pieces → 16 kHz 16-bit PCM; loud pieces alternate sign so they carry energy."""
    a = array("h")
    for sec, amp in parts:
        n = int(sec * 16000)
        a.extend((amp if i % 2 else -amp) for i in range(n))
    return a.tobytes()


print("── quiet_cut")
pcm = audio((21, 8000), (0.4, 0), (8, 8000))
at = M.quiet_cut(pcm, 18 * M.RATE, 25 * M.RATE)
check("it finds the quiet 0.4 s at 21 s", 21 * M.RATE - M.FRAME <= at <= 21.4 * M.RATE, at / M.RATE)
check("on an even byte offset", at % 2 == 0)
check("a range past the end is clipped", M.quiet_cut(audio((2, 100)), 0, 10 * M.RATE) <= 2 * M.RATE)

print("── Segmenter")
calls = []
said = iter("一二三四五六七八九")


def engine(chunk):
    calls.append(len(chunk))
    return "段" + next(said)


s = M.Segmenter()
check("under half a second: nothing yet, the engine is not asked", s.step(audio((0.4, 8000)), engine) == "" and not calls)
pcm = audio((10, 8000))
check("10 s: one call on all of it", s.step(pcm, engine) == "段一" and calls == [len(pcm)], calls)
calls.clear()
pcm = audio((21, 8000), (0.4, 0), (8, 8000))   # 29.4 s
text = s.step(pcm, engine)
cut = s.offset
check("past 25 s: cut at the quiet place, that part transcribed once and kept", 20.5 * M.RATE <= cut <= 21.4 * M.RATE
      and calls[0] == cut and text == "段二段三", (cut / M.RATE, calls, text))
calls.clear()
more = pcm + audio((3, 8000))
text = s.step(more, engine)
check("the next update reads only what came after the cut", calls == [len(more) - cut] and text == "段二段四", (calls, text))

s2 = M.Segmenter()
check("an engine failure gives None", s2.step(audio((30, 8000)), lambda c: None) is None)
check("…and nothing is kept from that call", s2.offset == 0 and s2.done == "")

print("── join")
check("Chinese pieces: no space", M.join("今天下午", "三點開會") == "今天下午三點開會")
check("words: one space", M.join("open the", "notes") == "open the notes")
check("Chinese then a word: a space", M.join("打開", "Notes") == "打開 Notes")
check("an empty side: the other", M.join("", "好") == "好" and M.join("好", " ") == "好")

print(f"Results: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
