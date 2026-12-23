"""computer_shots: where `sfctl computer look` puts the screen pictures a program without MCP image support reads from.

The frame comes from the helper as base64 JPEG. A program that is not an MCP client (a local model in a pi tab) cannot take an image
part, so `sfctl computer look` writes the JPEG to a file and prints its path; the program opens the file with its own file-reading tool.

  * Folder: `<config_dir>/computer-shots/` (the folder `sf_config` uses, so SHELLFRAME_CONFIG_DIR is respected), mode 0700, never a link.
  * Files: `look-<seq>-<time>.jpg`, mode 0600, created new (O_EXCL, no link followed). The seq in the name is forced to an integer.
  * Pruning, on every `sfctl computer` call: regular `look-*.jpg` files older than 10 minutes go, at most 20 stay (newest first),
    and all go when the status says there is no live session, or the feature is off. Nothing else in the folder is touched.
  * And in the app, without any call (`start_sweeper`): all of them when ShellBot starts (a new helper has no session), then once
    a minute the same age and count rule, and all of them while the feature is off. So a picture lives at most about 11 minutes.

stdlib only. Leaf.
"""
import base64
import binascii
import os
import re
import stat
import threading
import time
from pathlib import Path

DIR_NAME = "computer-shots"
MAX_AGE_S = 600
MAX_FILES = 20
MAX_JPEG = 2 * 1024 * 1024
NAME_RE = re.compile(r"^look-\d{1,12}-\d{1,12}(?:-\d{1,3})?\.jpg$")


def shots_dir(create: bool = False) -> Path:
    import sf_config
    d = Path(sf_config.config_dir()) / DIR_NAME
    if create:
        try:
            st = os.lstat(d)
        except FileNotFoundError:
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
            st = os.lstat(d)
        if not stat.S_ISDIR(st.st_mode):
            raise OSError("computer-shots is not a folder")
        if stat.S_IMODE(st.st_mode) != 0o700:
            os.chmod(d, 0o700)
    return d


def _files(d: Path) -> list:
    """(mtime, path) of the regular files that are ours (the name pattern), newest first. A link or anything else is left alone."""
    out = []
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        if not NAME_RE.match(n):
            continue
        p = d / n
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode):
            out.append((st.st_mtime, p))
    return sorted(out, key=lambda x: x[0], reverse=True)


def prune(everything: bool = False, now: float = None, max_age: float = MAX_AGE_S, keep: int = MAX_FILES) -> int:
    """Delete old shots (and all of them with `everything`). Returns how many went. Never raises."""
    now = time.time() if now is None else now
    removed = 0
    try:
        d = shots_dir()
        if not d.is_dir() or d.is_symlink():
            return 0
        for i, (mtime, p) in enumerate(_files(d)):
            if everything or i >= keep or now - mtime > max_age:
                try:
                    os.unlink(p)
                    removed += 1
                except OSError:
                    pass
    except Exception:
        pass
    return removed


def write_shot(seq, b64: str, now: float = None) -> Path:
    """Write the JPEG and return its path. ValueError for bytes that are not a JPEG or are too large."""
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise ValueError("the picture is not valid base64")
    if not raw.startswith(b"\xff\xd8") or len(raw) > MAX_JPEG:
        raise ValueError("the picture is not a JPEG of a sane size")
    try:
        n = int(seq)
    except (TypeError, ValueError):
        n = 0
    stamp = int(time.time() if now is None else now)
    d = shots_dir(create=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    for i in range(100):
        p = d / (f"look-{abs(n)}-{stamp}.jpg" if i == 0 else f"look-{abs(n)}-{stamp}-{i}.jpg")
        try:
            fd = os.open(p, flags, 0o600)
        except FileExistsError:
            continue
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        return p
    raise OSError("could not create a new picture file")


SWEEP_S = 60
_sweeper = None


def start_sweeper(enabled, interval: float = SWEEP_S, force: bool = False, also=None):
    """The app's own clean-up (main.py, at start): every picture now, then every `interval` seconds the old ones, and all of
    them while `enabled()` is false; `also()` is called each time too. A daemon thread; one per process. Not started in a test unless `force`. Returns the thread."""
    global _sweeper
    try:
        import sf_config
        if sf_config._running_tests() and not force:
            return None
    except Exception:
        pass
    if _sweeper is not None and _sweeper.is_alive() and not force:
        return _sweeper
    prune(everything=True)

    def loop():
        while True:
            time.sleep(interval)
            try:
                on = bool(enabled())
            except Exception:
                on = False
            prune(everything=not on)
            if also:
                try:
                    also()
                except Exception:
                    pass

    _sweeper = threading.Thread(target=loop, daemon=True, name="sf-computer-shots")
    _sweeper.start()
    return _sweeper
