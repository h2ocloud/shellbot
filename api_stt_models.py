"""js_api for the microphone's speech models (stt_server.py): what is installed, a download that runs in the
background, and the three choices the person makes in Settings.

stt_models           the pinned models and which are installed, the choices saved, the models in use, whether the
                     resident engine (whisper-server) is there, and the download's progress
stt_model_download   start downloading one pinned model (one at a time; nothing downloads on its own)
stt_model_progress   {name, done, total, state: idle|downloading|done|failed, error}
stt_models_save      save the live model, the second-pass model and the language (config bridge.stt_*)

A download is a daemon thread calling stt_server.download(); the page polls stt_model_progress. The config is
written through main.update_config (the config lock held, nothing slow inside it).
"""

import json
import threading
from pathlib import Path

import apple_speech
import stt_server
from api_host import main

KEYS = {"live": "stt_live_model", "final": "stt_final_model", "language": "stt_language"}

_DL_LOCK = threading.Lock()
_DL = {"name": "", "done": 0, "total": 0, "state": "idle", "error": ""}


def _short_error(e) -> str:
    """One short line for the page; a home folder never shows."""
    text = " ".join(str(e).split())
    home = str(Path.home())
    if home and home != "/":
        text = text.replace(home, "~")
    return text[:120] or e.__class__.__name__


def _progress_snapshot() -> dict:
    with _DL_LOCK:
        return dict(_DL)


def _download_run(name: str) -> None:
    def progress(done, total):
        with _DL_LOCK:
            _DL["done"], _DL["total"] = int(done), int(total)
    try:
        stt_server.download(name, progress=progress)
    except Exception as e:  # ValueError/OSError from download(); anything else is also a failed download, not a dead thread
        with _DL_LOCK:
            _DL.update(state="failed", error=_short_error(e))
        return
    with _DL_LOCK:
        _DL.update(state="done", error="")
        _DL["done"] = _DL["total"] or _DL["done"]


class SttModelsApiMixin:
    def stt_models(self) -> str:
        bridge = main.load_config().get("bridge") or {}
        live_choice = bridge.get(KEYS["live"]) or ""
        final_choice = bridge.get(KEYS["final"]) or ""
        models = [{"name": name, "file": m["file"], "size": m["size"], "installed": bool(stt_server.model_path(name))}
                  for name, m in stt_server.MODELS.items()]
        # Apple's on-device recognition (macOS 26+): offered when it is built or can be (the developer tools are there)
        ready = bool(apple_speech.binary())
        offered = apple_speech.macos_major() >= 26 and (ready or apple_speech.dev_tools())
        apple_live = offered and live_choice in ("", "apple")
        return json.dumps({
            "models": models,
            "live": {"choice": live_choice, "active": "apple" if apple_live else stt_server.live_name(),
                     # who writes the text that is sent: whisper unless all Apple was chosen (Apple when whisper is late)
                     "text": "whisper" if stt_server.text_by_whisper() else "apple"},
            "apple": {"offered": bool(offered), "ready": ready},
            "final": {"choice": final_choice, "active": stt_server.final_model(final_choice)[0]},
            "language": bridge.get(KEYS["language"]) or "",
            "server": bool(stt_server.server_binary()),
            "download": _progress_snapshot(),
        }, ensure_ascii=False)

    def stt_model_download(self, name: str = "") -> str:
        if name not in stt_server.MODELS:
            return json.dumps({"ok": False, "reason": "unknown model"})
        if stt_server.model_path(name):
            return json.dumps({"ok": False, "reason": "already installed"})
        with _DL_LOCK:
            if _DL["state"] == "downloading":
                return json.dumps({"ok": False, "reason": "a download is already running"})
            _DL.update(name=name, done=0, total=stt_server.MODELS[name]["size"], state="downloading", error="")
        threading.Thread(target=_download_run, args=(name,), daemon=True, name="stt-model-download").start()
        return json.dumps({"ok": True})

    def stt_model_progress(self) -> str:
        return json.dumps(_progress_snapshot())

    def stt_models_save(self, live: str = "", final: str = "", language: str = "") -> str:
        live, final, language = live or "", final or "", language or ""
        for what, value, allowed in (("live", live, ("", "apple") + stt_server.LIVE_CHOICES),
                                     ("final", final, ("",) + stt_server.FINAL_CHOICES),
                                     ("language", language, stt_server.LANGUAGES)):
            if not isinstance(value, str) or value not in allowed:
                return json.dumps({"ok": False, "reason": f"unknown {what} value"})

        def mutate(cfg):
            bridge = cfg.get("bridge")
            if not isinstance(bridge, dict):
                bridge = cfg["bridge"] = {}
            bridge[KEYS["live"]], bridge[KEYS["final"]], bridge[KEYS["language"]] = live, final, language
        main.update_config(mutate)
        configure = getattr(self, "_stt_configure", None)
        if configure:
            try:
                configure()
            except Exception as e:  # the choices are saved; the engine picks them up at the next recording
                return json.dumps({"ok": True, "warning": _short_error(e)})
        return json.dumps({"ok": True})
