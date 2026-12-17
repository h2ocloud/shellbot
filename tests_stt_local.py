#!/usr/bin/env python3
"""The local speech engine (whisper-cli) on the desktop microphone's .wav recordings, and the recordings' cleanup.

12/17: the microphone records sf_mic_<t>.wav, and the local engine converted it onto the same path, so ffmpeg failed
("Error opening output files"), the engine never ran and the person got nothing back. Checked with fake ffmpeg and
whisper-cli calls (no audio, no binaries):
  - the converted file is a path of its own, never the input, and it is removed afterwards, also when whisper fails
  - whisper-cli is not given "--output-txt false" (that left a .txt beside the audio), nor -nt (drops the first sentence)
  - the text whisper prints comes back, timestamps and its log lines left out
  - a new recording drops the one kept for a retry and any older than an hour, nothing else in the folder

Run: .venv/bin/python tests_stt_local.py
"""
import os
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent))
sys.modules.setdefault("webview", MagicMock())

import bridge_telegram  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed += 1 if ok else 0
    failed += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if not ok and detail:
        print(f"         {str(detail)[:400]}")


tmp = Path(tempfile.mkdtemp(prefix="sf-stt-"))
audio = tmp / "sf_mic_1700000000.wav"
audio.write_bytes(b"RIFF" + b"\0" * 20000)
fake = types.SimpleNamespace(_stt_local_binary=lambda: "/fake/whisper-cli", _stt_local_model_path=lambda: "/fake/model.bin")
calls = []


def fake_run(cmd, **kw):
    calls.append(list(cmd))
    if cmd[0].endswith("ffmpeg"):
        out = Path(cmd[-1])
        if out == Path(cmd[cmd.index("-i") + 1]):
            return types.SimpleNamespace(returncode=1, stdout=b"", stderr=b"Error opening output files")
        out.write_bytes(b"converted")
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
    return types.SimpleNamespace(returncode=0, stderr="",
                                 stdout="whisper_init: loading\nsystem_info: n_threads\n[00:00.000 --> 00:02.000]  今天天氣很好\n")


print("── conversion and engine call")
with patch.object(bridge_telegram.shutil, "which", return_value="/fake/ffmpeg"), \
        patch.object(bridge_telegram.subprocess, "run", side_effect=fake_run):
    text = bridge_telegram.TelegramBridge._transcribe_local(fake, str(audio))
ff = next((c for c in calls if c[0].endswith("ffmpeg")), [])
wh = next((c for c in calls if c[0].endswith("whisper-cli")), [])
check("ffmpeg writes a file of its own, not the .wav it reads", ff and ff[-1] != str(audio) and ff[ff.index("-i") + 1] == str(audio), ff)
check("the text comes back without timestamps or log lines", text == "今天天氣很好", text)
check("whisper-cli gets no --output-txt", wh and "--output-txt" not in wh and "-otxt" not in wh and "false" not in wh, wh)
check("whisper-cli gets no -nt (decoding without timestamps drops the first sentence)", wh and "-nt" not in wh, wh)

print("── reading whisper's printout")
W = bridge_telegram._whisper_text
out = ("whisper_init_from_file: loading\n"
       "[00:00:00.000 --> 00:00:04.200]   我打開記事本，\n"
       "[00:00:04.200 --> 00:00:09.000]   然後寫一封信給大家。\n"
       "[00:00:09.000 --> 00:00:10.000]   [BLANK_AUDIO]\n")
check("timestamps and markers go; Chinese segments join without a space", W(out) == "我打開記事本，然後寫一封信給大家。", W(out))
check("English segments join with a space", W("[00:00:00.000 --> 00:00:02.000]  Open the notes\n[00:00:02.000 --> 00:00:03.000]  please.\n")
      == "Open the notes please.", W("[00:00:00.000 --> 00:00:02.000]  Open the notes\n[00:00:02.000 --> 00:00:03.000]  please.\n"))
check("words in brackets that are not a timestamp or marker stay", W("[00:00:00.000 --> 00:00:01.000]  [笑] 好\n") == "[笑] 好",
      W("[00:00:00.000 --> 00:00:01.000]  [笑] 好\n"))
check("only a marker gives no text", W("[00:00:00.000 --> 00:00:30.000]   [BLANK_AUDIO]\n") == "")
check("the converted file is removed; the recording is left to its owner",
      not Path(ff[-1]).exists() and audio.exists(), [p.name for p in tmp.iterdir()])

print("── whisper fails")
calls.clear()


def failing_run(cmd, **kw):
    if cmd[0].endswith("whisper-cli"):
        raise bridge_telegram.subprocess.TimeoutExpired(cmd, 180)
    return fake_run(cmd, **kw)


with patch.object(bridge_telegram.shutil, "which", return_value="/fake/ffmpeg"), \
        patch.object(bridge_telegram.subprocess, "run", side_effect=failing_run):
    text = bridge_telegram.TelegramBridge._transcribe_local(fake, str(audio))
check("no text, and the converted file is still removed", text == "" and not any(p.name.endswith(".sf16k.wav") for p in tmp.iterdir()),
      [p.name for p in tmp.iterdir()])

print("── a new recording sweeps old ones")
sys.modules["bridge_telegram"] = MagicMock()
from main import Api  # noqa: E402

api = Api()
old = tmp / "sf_mic_1600000000.wav"
old.write_bytes(b"x")
os.utime(old, (time.time() - 7200, time.time() - 7200))
kept = tmp / "sf_mic_1700000500.wav"
kept.write_bytes(b"x")
fresh = tmp / "sf_mic_1700000900.wav"
fresh.write_bytes(b"x")
other = tmp / "notes.wav"
other.write_bytes(b"x")
api._mic_last_wav = str(kept)
api._mic_sweep(str(tmp))
names = sorted(p.name for p in tmp.iterdir())
check("the retry copy and the hour-old one go; a fresh one and other files stay",
      not old.exists() and not kept.exists() and fresh.exists() and other.exists() and api._mic_last_wav == "", names)

for p in tmp.iterdir():
    p.unlink()
tmp.rmdir()
print(f"Results: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
