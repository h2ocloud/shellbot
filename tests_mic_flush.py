#!/usr/bin/env python3
"""The microphone's recorder writes its raw PCM as it goes, so the live words can start within a second.

12/17: ffmpeg held the raw PCM back (about 8 s of 16 kHz audio) before its first write, so mic_partial read an empty
file and the first words came after 8 s. The recorder now passes -flush_packets 1. Checked two ways:
  - the command mic_record_start runs has -flush_packets 1 before the output
  - that same command, with a realtime test tone in place of the microphone (no microphone is opened), has written
    more than 32000 bytes (one second of audio) within 2 seconds (skipped without ffmpeg)

中文摘要：錄音器要邊錄邊寫。原本 ffmpeg 會先囤約 8 秒的 PCM 才寫第一筆，所以前 8 秒沒有字。現在加 -flush_packets 1；
測試用即時測試音代替麥克風跑同一個指令，2 秒內 .pcm 要超過 32000 bytes。

Run: .venv/bin/python tests_mic_flush.py
"""
import json
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent))
sys.modules.setdefault("webview", MagicMock())
sys.modules["bridge_telegram"] = MagicMock()
import stt_server  # noqa: E402
from main import Api  # noqa: E402

passed = failed = skipped = 0


def check(name, ok, detail=""):
    global passed, failed
    passed += 1 if ok else 0
    failed += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if not ok and detail:
        print(f"         {str(detail)[:400]}")


api = Api()
seen = []


class FakeProc:
    def __init__(self, cmd, **kw):
        seen.append(list(cmd))
        self.stdin, self.stderr = MagicMock(), MagicMock()

    def poll(self):
        return None


with patch.object(Api, "_mic_ffmpeg", lambda self: "/fake/ffmpeg"), patch("subprocess.Popen", FakeProc), \
        patch("time.sleep", lambda s: None), patch.object(stt_server, "warm_for_recording", lambda *a, **k: None), \
        patch.object(Api, "_stt_configure", lambda self: None):
    r = json.loads(api.mic_record_start())
cmd = seen[-1] if seen else []
check("mic_record_start starts the recorder", r.get("ok") is True and cmd, r)
out = cmd[-1] if cmd else ""
check("…with -flush_packets 1 before the output", "-flush_packets" in cmd and cmd[cmd.index("-flush_packets") + 1] == "1"
      and cmd.index("-flush_packets") < len(cmd) - 1, cmd)
Path(out).unlink(missing_ok=True)
api._mic_proc = None

ffmpeg = shutil.which("ffmpeg")
if not (ffmpeg and cmd):
    skipped += 1
    print("  [SKIP] the real recorder command: no ffmpeg here")
else:
    # the same arguments, the microphone input swapped for a realtime test tone
    i = cmd.index("-i")
    start = cmd.index("-loglevel") + 2
    real = [ffmpeg] + cmd[1:start] + ["-re", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000"] + cmd[i + 2:]
    tmp = Path(tempfile.mkdtemp(prefix="sf-micflush-"))
    real[-1] = str(tmp / "rec.pcm")
    p = subprocess.Popen(real, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    size, t0 = 0, time.time()
    while time.time() - t0 < 2.0:
        time.sleep(0.1)
        try:
            size = (tmp / "rec.pcm").stat().st_size
        except OSError:
            size = 0
        if size > 32000:
            break
    took = time.time() - t0
    p.terminate()
    p.wait(timeout=5)
    check("the recorder's own command writes more than 32000 bytes (1 s of audio) within 2 s", size > 32000,
          f"{size} bytes after {took:.1f} s")
    shutil.rmtree(tmp, ignore_errors=True)

print(f"Results: {passed} passed, {failed} failed, {skipped} skipped")
sys.exit(1 if failed else 0)
