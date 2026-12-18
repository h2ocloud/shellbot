"""How many tokens whisper.cpp makes of a text, counted with the vocabulary inside the ggml model file it runs.
whisper.cpp keeps only the last n_text_ctx/2 tokens (224) of an initial prompt and drops the beginning, so a prompt
that grows past that loses its first sentence (stt_server.ZH_PROMPT) first; stt_server counts with this to stay under.
The count follows whisper.cpp's own tokenize(): the text's UTF-8 bytes split by its word pattern (letters and digits in
the ASCII sense), then the longest vocabulary entry at each place. Counting only: standard library, reads the model's
header and vocabulary (about 0.5 MB at the start of the file) once per model and keeps it; nothing else is read.
中文摘要：用模型檔裡的詞表，照 whisper.cpp 的切法算一段文字是幾個 token。whisper.cpp 的提示只留最後 224 個 token、
前面的會被砍掉，所以 stt_server 用這裡的數字讓提示不超過上限。只讀模型檔開頭的表頭和詞表（約 0.5 MB），讀一次就快取。
"""
import re
import struct
import threading

_MAGIC = 0x67676D6C          # "ggml"
_SPLIT = re.compile(rb"'s|'t|'re|'ve|'m|'ll|'d| ?[A-Za-z]+| ?[0-9]+| ?[^\sA-Za-z0-9]+|\s+(?!\S)|\s+")
_MAX_VOCAB = 200_000         # a file claiming more is not a whisper model
_cache = {}
_lock = threading.Lock()


def vocabulary(path: str):
    """(set of token byte strings, longest entry's length, n_text_ctx) of a ggml whisper model, or None when the file
    cannot be read or is not one. Kept per path."""
    with _lock:
        if path in _cache:
            return _cache[path]
    found = None
    try:
        with open(path, "rb") as f:
            if struct.unpack("<I", f.read(4))[0] == _MAGIC:
                hp = struct.unpack("<11i", f.read(44))
                n_mel, n_fft = struct.unpack("<2i", f.read(8))
                f.seek(max(0, n_mel) * max(0, n_fft) * 4, 1)
                n = struct.unpack("<i", f.read(4))[0]
                if 0 < n <= _MAX_VOCAB:
                    words = set()
                    for _ in range(n):
                        size = struct.unpack("<I", f.read(4))[0]
                        word = f.read(size)
                        if len(word) != size:
                            raise ValueError("short vocabulary")
                        if word:
                            words.add(word)
                    if words:
                        found = (words, max(len(w) for w in words), hp[5])
    except (OSError, ValueError, struct.error):
        found = None
    with _lock:
        _cache[path] = found
    return found


def count(text: str, path: str):
    """whisper.cpp's token count for `text` with model `path`, or None when its vocabulary cannot be read."""
    v = vocabulary(path)
    if v is None:
        return None
    words, longest, _ = v
    n = 0
    for m in _SPLIT.finditer(str(text or "").encode("utf-8")):
        w, i = m.group(0), 0
        while i < len(w):
            for j in range(min(len(w), i + longest), i, -1):
                if w[i:j] in words:
                    i = j
                    break
            else:
                i += 1               # whisper.cpp skips a byte it cannot place (never with a real vocabulary,
                                     # which has every single byte); counted anyway, to stay on the safe side
            n += 1
    return n


def prompt_limit(path: str):
    """The most prompt tokens whisper.cpp keeps for model `path` (n_text_ctx / 2), or None."""
    v = vocabulary(path)
    return v[2] // 2 if v else None


def forget() -> None:
    """Drop the kept vocabularies (tests; a model replaced on disk)."""
    with _lock:
        _cache.clear()
