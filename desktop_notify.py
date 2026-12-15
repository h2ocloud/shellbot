"""A system notification from the app: one title, one line of text, sent and forgotten.

macOS: osascript `display notification`; Linux: `notify-send` when the program is installed; Windows: nothing
yet. Leaf module (no `import main`): the ops TV, the lost-tmux notice and the turn notices (desk_turns) use it.

A notice can carry a key (a tab's sid): `recently(key)` is true for COOLDOWN_S after one went out for it, so two
paths that see the same turn end (the status monitor and the Telegram bridge) give one banner, not two.
`bounce()` asks the Dock to bounce the app's icon once, when the app is not the frontmost one (macOS).

A test never sends one (`sf_config._running_tests()`): the call is recorded in `SENT` and returns False, so a
test can check that a notification was asked for without a banner on the person's screen. `send` never raises
and never waits for the program: it runs it on a thread with a time limit and the call returns at once.
"""
import itertools
import shutil
import subprocess
import sys
import threading
import time

import sf_config

LIMIT_S = 5.0
COOLDOWN_S = 20.0
SENT = []
BOUNCED = []
_LAST = {}                       # key -> (time.monotonic(), stamp) of the last notice sent for it
# A stamp tells one recorded notice from another. Not the time: Windows' clock moves in ~15.6 ms steps, so two notices
# recorded in the same step had equal times and the later one passed for the earlier (desk_turns read a notice from the
# Telegram bridge as its own).
_STAMPS = itertools.count(1)
_LAST_LOCK = threading.Lock()


def escape(text, n=240) -> str:
    """A string safe inside an AppleScript double-quoted literal: backslash and quote escaped, line breaks and
    other control characters turned into spaces, length capped."""
    out = []
    for ch in str(text if text is not None else "")[:n]:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ord(ch) < 32 or ch == "\x7f":
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out).strip()


def command(title, text, subtitle="", sound=""):
    """The program and its arguments for this system, or None when there is nothing to send with."""
    title, text, subtitle, sound = escape(title, 80), escape(text), escape(subtitle, 80), escape(sound, 40)
    if sys.platform == "darwin":
        script = f'display notification "{text}" with title "{title}"'
        if subtitle:
            script += f' subtitle "{subtitle}"'
        if sound:
            script += f' sound name "{sound}"'
        return ["osascript", "-e", script]
    if sys.platform.startswith("linux") and shutil.which("notify-send"):
        return ["notify-send", "--", title, text]
    return None


def _run(cmd):
    try:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=LIMIT_S)
    except (subprocess.SubprocessError, OSError):
        pass


def recently(key, within_s=None) -> bool:
    """Whether a notice keyed *key* went out in the last *within_s* seconds (COOLDOWN_S by default)."""
    if not key:
        return False
    with _LAST_LOCK:
        rec = _LAST.get(key)
    return rec is not None and time.monotonic() - rec[0] < (COOLDOWN_S if within_s is None else within_s)


def note(key):
    """Record that a notice keyed *key* went out now, by whatever path sent it; returns the stamp (None without a
    key), which `last` gives back until another notice for the key is recorded. Each call gets its own stamp."""
    if not key:
        return None
    now = time.monotonic()
    with _LAST_LOCK:
        stamp = next(_STAMPS)
        _LAST[key] = (now, stamp)
    return stamp


def last(key):
    """The stamp of the last notice recorded for *key*, or None."""
    with _LAST_LOCK:
        rec = _LAST.get(key)
    return rec[1] if rec else None


def send(title, text, subtitle="", sound="", key="") -> bool:
    """Ask the system to show a notification. True when it was handed to the system (not that it was shown:
    Focus modes and notification settings decide that); False when this system has no way, or in a test.
    With *key*, the notice is recorded for `recently`, in a test as well."""
    note(key)
    if sf_config._running_tests():
        SENT.append((str(title), str(text)) + ((str(subtitle),) if subtitle else ()))
        return False
    cmd = command(title, text, subtitle, sound)
    if not cmd:
        return False
    threading.Thread(target=_run, args=(cmd,), daemon=True, name="desktop-notify").start()
    return True


def frontmost() -> bool:
    """Whether this app is the frontmost one and not hidden (macOS); False elsewhere or when it cannot tell."""
    if sys.platform != "darwin" or sf_config._running_tests():
        return False
    try:
        from AppKit import NSApp
        return bool(NSApp is not None and NSApp.isActive() and not NSApp.isHidden())
    except Exception:
        return False


def bounce() -> bool:
    """Bounce the app's Dock icon once (an informational request: one bounce, not until clicked), unless the app
    is frontmost. Runs on the main thread. macOS only; in a test it is recorded in BOUNCED."""
    if sf_config._running_tests():
        BOUNCED.append(time.monotonic())
        return False
    if sys.platform != "darwin":
        return False
    try:
        from AppKit import NSApp, NSOperationQueue
    except Exception:
        return False

    def _do():
        try:
            if NSApp is not None and not NSApp.isActive():
                NSApp.requestUserAttention_(10)          # NSInformationalRequest
        except Exception:
            pass
    try:
        NSOperationQueue.mainQueue().addOperationWithBlock_(_do)
        return True
    except Exception:
        return False
