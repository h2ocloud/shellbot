"""voice_control — the parts of voice control (experimental, `settings.voice_control.enabled`) that need no Api object.

Press Ctrl+Option+V, speak, press it again: the words show in a review box, and Enter types them into a tab. api_voice_control.py runs that; this
module holds what it decides with:

  * `read` / `resolve_target`: the settings, and which tab the text goes to (`target`: "primary" = the first primary bot's tab,
    "active" = the tab on screen). No fallback from one to the other: text never lands in a tab the person did not choose.
  * `transcribe_local`: speech to text with the on-device engine only (whisper.cpp's `whisper-cli` and its ggml model, both
    on this Mac), never the plugin, never a remote provider, never a cloud API. The recording is deleted in a `finally`:
    after a success, a failure, an empty result or a crash of the engine, and so is anything the engine wrote beside it.
  * `play_sound`: a short system sound. Recorded, not played, in a test.
  * `bring_to_front`: show ShellBot's window so the person sees the review box. Recorded, not done, in a test.

Where the audio goes: the ffmpeg recording in this Mac's temp folder -> `whisper-cli` run as a child process on this Mac
-> deleted. Nothing is uploaded and there is no network call here at all.

Leaf module: standard library plus sf_config (to know it runs in a test); no `import main`.
"""
import os
import shutil
import subprocess
import sys

import sf_config

HOTKEY_LABEL = "Ctrl+Option+V"
TARGETS = ("primary", "active")
RECORD_LIMIT_S = 120            # a recording nobody sent is dropped (deleted unheard) after this long
MIN_AUDIO_BYTES = 12000         # about 0.4 s of 16 kHz mono; less is a key press, not speech
ENGINE_TIMEOUT_S = 120
SOUND_DIR = "/System/Library/Sounds"
SOUNDS = []                     # what a test would have heard
RAISED = []                     # the windows a test would have seen come to the front

_BIN_NAMES = ("whisper-cli", "whisper-cpp")
_BIN_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")     # an app started from the Dock has a short PATH


def supported() -> bool:
    return sys.platform == "darwin"


def read(settings) -> dict:
    """{"enabled": bool, "target": "primary" | "active"} from `settings`; anything odd means off / primary."""
    block = (settings or {}).get("voice_control") if isinstance(settings, dict) else None
    block = block if isinstance(block, dict) else {}
    target = block.get("target")
    return {"enabled": block.get("enabled") is True, "target": target if target in TARGETS else "primary"}


def resolve_target(target, primary_tab, active_sid, live_sids):
    """-> (sid, reason). reason is "" when sid is usable, else "no_primary" (no primary bot in ShellBot), "primary_asleep"
    (it has no tab open) or "no_active" (no tab is on screen). `primary_tab` is (role, sid, label) as api_bots_primary gives it."""
    live = set(live_sids or ())
    if target == "active":
        sid = str(active_sid or "")
        return (sid, "") if sid and sid in live else ("", "no_active")
    role, sid, _label = (tuple(primary_tab or ()) + ("", "", ""))[:3]
    if not role:
        return "", "no_primary"
    return (sid, "") if sid and sid in live else ("", "primary_asleep")


# ── the on-device engine ────────────────────────────────────────────────────
def engine_binary() -> str:
    for name in _BIN_NAMES:
        found = shutil.which(name)
        if found:
            return found
    for d in _BIN_DIRS:
        for name in _BIN_NAMES:
            p = os.path.join(d, name)
            if os.path.isfile(p) and os.access(p, os.X_OK):
                return p
    return ""


def engine_model() -> str:
    """The ggml model the Settings install button downloads (or one already on this Mac); '' when there is none."""
    try:
        from bridge_telegram import TelegramBridge
        return TelegramBridge._stt_local_model_path() or ""
    except Exception:
        return ""


def engine_ready() -> bool:
    return bool(engine_binary() and engine_model())


def _parse(stdout: str) -> str:
    lines = []
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line or line.startswith(("whisper_", "system_info")):
            continue
        if line.startswith("["):
            parts = line.split("]", 1)
            if len(parts) == 2:
                lines.append(parts[1].strip())
        else:
            lines.append(line)
    return " ".join(lines).strip()


def _remove(*paths) -> None:
    for p in paths:
        try:
            os.unlink(p)
        except OSError:
            pass


def transcribe_local(path: str, run=None):
    """-> (text, reason): the words in the recording at `path`, made on this Mac; reason is "" with text, else "no_engine",
    "failed" (the engine ran and broke or timed out) or "empty" (it heard nothing). The file is deleted whatever happens."""
    try:
        binary, model = engine_binary(), engine_model()
        if not binary or not model:
            return "", "no_engine"
        try:
            # No --output-txt: the engine would write the words to a file beside the recording and leave them there.
            # No -nt either: with the small base model, no-timestamps decoding drops the first part of a short sentence
            # (measured: "幫我打開記事本，然後…" came back as "然後…"); `_parse` takes the text after each "[from --> to]".
            r = (run or subprocess.run)([binary, "-m", model, "-f", path, "-l", "auto", "-np"],
                    capture_output=True, text=True, timeout=ENGINE_TIMEOUT_S, stdin=subprocess.DEVNULL)
        except Exception:
            return "", "failed"
        if getattr(r, "returncode", 1) != 0:
            return "", "failed"
        text = _parse(getattr(r, "stdout", "") or "")
        return (text, "") if text else ("", "empty")
    finally:
        _remove(path, path + ".txt", path + ".srt", path + ".vtt", path + ".csv", path + ".json")


def play_sound(name: str) -> None:
    """A short system sound ("Tink", "Pop", "Basso"); in a test it is only recorded in SOUNDS."""
    if sf_config._running_tests():
        SOUNDS.append(name)
        return
    f = os.path.join(SOUND_DIR, f"{name}.aiff")
    if sys.platform != "darwin" or not os.path.isfile(f):
        return
    try:
        subprocess.Popen(["afplay", f], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def bring_to_front(window) -> None:
    """Show ShellBot's window and make it the front app, so the person sees the words and can press Enter. macOS: the
    app-level part runs on the main thread. Never raises; in a test it is only recorded in RAISED."""
    if sf_config._running_tests():
        RAISED.append(window)
        return
    for name in ("restore", "show"):
        try:
            getattr(window, name)()
        except Exception:
            pass
    if sys.platform != "darwin":
        return
    try:
        import AppKit
        from PyObjCTools import AppHelper

        def _front():
            try:
                app = AppKit.NSApplication.sharedApplication()
                app.unhide_(None)
                for w in app.windows() or []:
                    if w.isMiniaturized():
                        w.deminiaturize_(None)
                app.activateIgnoringOtherApps_(True)
            except Exception:
                pass
        AppHelper.callAfter(_front)
    except Exception:
        pass
