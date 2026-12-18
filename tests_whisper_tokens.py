#!/usr/bin/env python3
"""whisper_tokens: whisper.cpp's token count from a ggml model's vocabulary (a made-up model file; the real model
too when one is installed here)."""
import os
import struct
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SHELLFRAME_TESTS", "1")
import whisper_tokens  # noqa: E402

passed = failed = skipped = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name} {detail}")


def skip(name, why):
    global skipped
    skipped += 1
    print(f"  [SKIP] {name}: {why}")


def model(path: Path, words, n_text_ctx=448, magic=0x67676D6C):
    """A ggml whisper file with this vocabulary and no weights (only the header and vocabulary are read)."""
    with open(path, "wb") as f:
        f.write(struct.pack("<I", magic))
        f.write(struct.pack("<11i", len(words), 1500, 384, 6, 4, n_text_ctx, 384, 6, 4, 80, 1))
        f.write(struct.pack("<2i", 2, 3))
        f.write(b"\0" * (2 * 3 * 4))
        f.write(struct.pack("<i", len(words)))
        for w in words:
            f.write(struct.pack("<I", len(w)) + w)


tmp = Path(tempfile.mkdtemp(prefix="sf-wtok-"))
print("── a made-up model")
fake = tmp / "ggml-fake.bin"
model(fake, [bytes([b]) for b in range(256)] + [b"ab", b"abc", b" Chrome", "中文".encode()])
v = whisper_tokens.vocabulary(str(fake))
check("the vocabulary, its longest entry and the text context are read", v is not None and b"abc" in v[0]
      and v[1] == len(b" Chrome") and v[2] == 448, v and (len(v[0]), v[1], v[2]))
check("the prompt limit is half the text context", whisper_tokens.prompt_limit(str(fake)) == 224)
check("the longest entry wins at each place: abc + ab = 2", whisper_tokens.count("abcab", str(fake)) == 2)
check("a word starts after the pattern's split: ' Chrome' is one token", whisper_tokens.count(" Chrome", str(fake)) == 1)
check("Chinese: a known pair is one token, other characters their bytes",
      whisper_tokens.count("中文字", str(fake)) == 1 + len("字".encode()))
check("empty text: 0", whisper_tokens.count("", str(fake)) == 0 and whisper_tokens.count(None, str(fake)) == 0)
check("the same path is read once (kept)", whisper_tokens.vocabulary(str(fake)) is v)
bad = tmp / "not-a-model.bin"
bad.write_bytes(b"GGUF" + b"\0" * 100)
check("not a ggml whisper file: None, no error", whisper_tokens.count("x", str(bad)) is None
      and whisper_tokens.prompt_limit(str(bad)) is None)
check("a missing file: None", whisper_tokens.count("x", str(tmp / "nope.bin")) is None)
short = tmp / "short.bin"
model(short, [b"ab", b"cd"])
short.write_bytes(short.read_bytes()[:-1])
whisper_tokens.forget()
check("a cut-off vocabulary: None", whisper_tokens.count("x", str(short)) is None)
huge = tmp / "huge.bin"
with open(huge, "wb") as f:
    f.write(struct.pack("<I", 0x67676D6C) + struct.pack("<11i", *([1] * 11)) + struct.pack("<2i", 0, 0) + struct.pack("<i", 10 ** 9))
check("a vocabulary size no whisper model has: None", whisper_tokens.count("x", str(huge)) is None)

print("── the real model (if installed)")
real = Path.home() / ".local" / "share" / "shellframe" / "whisper-models" / "ggml-small-q5_1.bin"
if not real.is_file():
    skip("real model counts", "no small-q5_1 model here")
else:
    check("real: about 50,000 entries and a limit of 224", len(whisper_tokens.vocabulary(str(real))[0]) > 50000
          and whisper_tokens.prompt_limit(str(real)) == 224)
    n = whisper_tokens.count("以下是繁體中文的句子，會夾雜英文名稱。", str(real))
    check("real: the prompt's first sentence is a short run of tokens", n is not None and 10 <= n <= 30, n)
    check("real: English words are few tokens each", whisper_tokens.count("Chrome, Safari, Finder", str(real)) <= 8)

print(f"Results: {passed} passed, {failed} failed, {skipped} skipped")
sys.exit(1 if failed else 0)
