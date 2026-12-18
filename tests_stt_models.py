#!/usr/bin/env python3
"""Settings for the microphone's speech models: api_stt_models.py (Python side) and its rows in Settings -> Telegram -> STT.

Python side (no network, no audio: stt_server.download and model_path are stand-ins; the config is the test's own folder):
  - stt_models_save: each of live / final / language is checked against stt_server.LIVE_CHOICES / FINAL_CHOICES / LANGUAGES
    ("" allowed for all three); a bad value saves nothing; a good one writes bridge.stt_live_model, stt_final_model and
    stt_language and keeps the other bridge keys; _stt_configure is called after a save when the Api has it, not otherwise
  - stt_model_download: refuses an unknown name and an installed one; a second download while one runs is refused; the
    progress goes idle -> downloading (done/total) -> done, or -> failed with a short error with no home folder in it
  - stt_models: every pinned model with its size and whether it is installed, the saved choices, the engine flag
  - the four js_api names are on the Api class
Page side (web/index.html in Chromium and, when there, WebKit; demo data, `window.pywebview.api` stubbed):
  - the three rows render (live model, second pass, language) with the hint on whisper-server
  - small-q5_1 not installed: its download button shows and the option says so; the second-pass switch is disabled
  - changing a row calls stt_models_save with the three values, and only the changed one differs
  - a download shows its progress, then the rows refresh (button gone, switch usable)
  - a failed download says why; no whisper-server says whisper-cli is used; words in zh-TW, English and Japanese
Screenshot (Chromium): qa-shots/stt-models-settings.png.
Run: .venv/bin/python tests_stt_models.py
"""
import json
import pathlib
import sys
import threading
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.modules.setdefault("webview", MagicMock())
sys.modules["bridge_telegram"] = MagicMock()
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:300]}")


import main  # noqa: E402
import api_stt_models  # noqa: E402
import stt_server  # noqa: E402
from api_stt_models import SttModelsApiMixin  # noqa: E402

print("── Python side")
import sf_config  # noqa: E402
check("the config is the test's own folder, never the real one",
      sf_config.config_dir() != Path.home() / ".config" / "shellframe", sf_config.config_dir())


class Plain(SttModelsApiMixin):
    pass


class Configured(SttModelsApiMixin):
    def __init__(self):
        self.configured = 0

    def _stt_configure(self):
        self.configured += 1


def bridge():
    return main.load_config().get("bridge") or {}


def reset():
    with api_stt_models._DL_LOCK:
        api_stt_models._DL.update(name="", done=0, total=0, state="idle", error="")


check("the four js_api names are on the Api class",
      all(callable(getattr(main.Api, n, None)) for n in ("stt_models", "stt_model_download", "stt_model_progress", "stt_models_save")))

print("── save: validation")
api = Configured()
main.update_config(lambda cfg: cfg.setdefault("bridge", {}).update(keep="me"))
for label, args in (("live", ("large-v3-turbo-q5_0", "", "")), ("live", ("tiny", "", "")), ("final", ("", "small-q5_1", "")),
                    ("final", ("", "x", "")), ("language", ("", "", "fr")), ("language", ("", "", "ZH"))):
    out = json.loads(api.stt_models_save(*args))
    check(f"{label} {args}: refused, nothing written", out["ok"] is False and "reason" in out and bridge().get("stt_live_model") is None
          and bridge().get("stt_language") is None, out)
check("a refused save does not call _stt_configure", api.configured == 0)

print("── save: writes the three keys")
out = json.loads(api.stt_models_save("base", "large-v3-turbo-q5_0", "ja"))
b = bridge()
check("ok, and bridge.stt_live_model / stt_final_model / stt_language written",
      out == {"ok": True} and (b.get("stt_live_model"), b.get("stt_final_model"), b.get("stt_language")) == ("base", "large-v3-turbo-q5_0", "ja"), (out, b))
check("the other bridge keys are kept", b.get("keep") == "me", b)
check("_stt_configure was called once", api.configured == 1)
for live in ("", "apple", "small-q5_1", "base"):
    for final in ("", "large-v3-turbo-q5_0"):
        for lang in stt_server.LANGUAGES:
            ok = json.loads(api.stt_models_save(live, final, lang))["ok"]
            if not ok:
                check(f"accepted: {live!r} {final!r} {lang!r}", False)
check("every allowed combination is accepted (\"\" for all three, auto, zh, en, ja)", True)
check("empty values are stored as empty strings",
      json.loads(api.stt_models_save("", "", ""))["ok"] and (bridge().get("stt_live_model"), bridge().get("stt_final_model"), bridge().get("stt_language")) == ("", "", ""))
plain = Plain()
check("without _stt_configure on the Api the save still works", json.loads(plain.stt_models_save("base", "", "en")) == {"ok": True} and bridge()["stt_language"] == "en")


class Boom(SttModelsApiMixin):
    def _stt_configure(self):
        raise RuntimeError("engine down")


out = json.loads(Boom().stt_models_save("base", "", "zh"))
check("a failing _stt_configure does not undo the save", out["ok"] is True and bridge()["stt_language"] == "zh", out)

print("── stt_models")
with patch.object(stt_server, "model_path", side_effect=lambda n, d=None: "/x/" + n if n == "base" else ""), \
        patch.object(stt_server, "server_binary", return_value="/usr/bin/whisper-server"):
    api.stt_models_save("small-q5_1", "", "zh")
    st = json.loads(api.stt_models())
    names = {m["name"]: m for m in st["models"]}
    check("all pinned models, with file, size and installed", set(names) == set(stt_server.MODELS)
          and names["base"]["installed"] is True and names["small-q5_1"]["installed"] is False
          and names["base"]["size"] == stt_server.MODELS["base"]["size"] and names["base"]["file"] == "ggml-base.bin", names)
    check("the saved choices, the model in use and the engine flag", st["live"]["choice"] == "small-q5_1" and st["live"]["active"] in ("", "base")
          and st["final"]["choice"] == "" and st["language"] == "zh" and st["server"] is True, st)
    check("download state is part of it", st["download"]["state"] == "idle")
with patch.object(stt_server, "server_binary", return_value=""):
    check("no whisper-server: server false", json.loads(api.stt_models())["server"] is False)
import apple_speech  # noqa: E402
with patch.object(apple_speech, "macos_major", lambda: 26), patch.object(apple_speech, "dev_tools", lambda: True), \
        patch.object(stt_server, "live_name", lambda *a: "base"):
    api.stt_models_save("", "", "")
    st = json.loads(api.stt_models())
    check("macOS 26 with the developer tools: Apple offered, and in use when nothing is chosen",
          st["apple"] == {"offered": True, "ready": False} and st["live"]["active"] == "apple", st["apple"])
    api.stt_models_save("base", "", "")
    check("…a whisper model chosen: whisper in use", json.loads(api.stt_models())["live"]["active"] == "base")
    with patch.object(apple_speech, "dev_tools", lambda: False):
        api.stt_models_save("", "", "")
        check("…no developer tools and no build: not offered", json.loads(api.stt_models())["apple"]["offered"] is False)
with patch.object(apple_speech, "macos_major", lambda: 15):
    check("macOS 15: not offered", json.loads(api.stt_models())["apple"]["offered"] is False)

print("── download")
reset()
with patch.object(stt_server, "model_path", return_value=""):
    check("an unknown name is refused", json.loads(api.stt_model_download("nope"))["ok"] is False)
    check("an empty name is refused", json.loads(api.stt_model_download(""))["ok"] is False)
    check("nothing started", json.loads(api.stt_model_progress())["state"] == "idle")
    gate, started = threading.Event(), threading.Event()

    def slow_download(name, progress=None, **kw):
        progress(50, 200)
        started.set()
        gate.wait(5)
        progress(200, 200)
        return "/x/" + name

    with patch.object(stt_server, "download", side_effect=slow_download) as dl:
        first = json.loads(api.stt_model_download("small-q5_1"))
        started.wait(5)
        prog = json.loads(api.stt_model_progress())
        check("the first starts, ok", first == {"ok": True}, first)
        check("progress says downloading with done/total", prog["state"] == "downloading" and prog["name"] == "small-q5_1"
              and (prog["done"], prog["total"]) == (50, 200), prog)
        second = json.loads(api.stt_model_download("base"))
        again = json.loads(api.stt_model_download("small-q5_1"))
        check("a second download while one runs is refused (another model or the same)", not second["ok"] and not again["ok"] and "reason" in second, (second, again))
        check("download() was called once", dl.call_count == 1, dl.call_count)
        check("stt_models carries the same progress", json.loads(api.stt_models())["download"]["state"] == "downloading")
        gate.set()
        for _ in range(100):
            if json.loads(api.stt_model_progress())["state"] != "downloading":
                break
            threading.Event().wait(0.05)
        prog = json.loads(api.stt_model_progress())
        check("it ends as done, full, no error", prog["state"] == "done" and prog["done"] == prog["total"] == 200 and prog["error"] == "", prog)

    reset()
    home = str(Path.home())
    with patch.object(stt_server, "download", side_effect=OSError(f"disk full writing {home}/x/ggml.part")):
        check("a failing download starts ok", json.loads(api.stt_model_download("base")) == {"ok": True})
        for _ in range(100):
            if json.loads(api.stt_model_progress())["state"] != "downloading":
                break
            threading.Event().wait(0.05)
        prog = json.loads(api.stt_model_progress())
        check("... then state failed with a short error with no home folder", prog["state"] == "failed" and "disk full" in prog["error"]
              and home not in prog["error"] and len(prog["error"]) <= 120, prog)
    with patch.object(stt_server, "download", side_effect=ValueError("sha256 mismatch")):
        again = json.loads(api.stt_model_download("base"))
        check("after a failure a new download may start", again == {"ok": True}, again)
        for _ in range(100):
            if json.loads(api.stt_model_progress())["state"] != "downloading":
                break
            threading.Event().wait(0.05)
        check("ValueError is a failed download too", json.loads(api.stt_model_progress())["error"] == "sha256 mismatch")
reset()
with patch.object(stt_server, "model_path", return_value="/x/m"), patch.object(stt_server, "download") as dl:
    out = json.loads(api.stt_model_download("base"))
    check("an installed model is not downloaded again", out["ok"] is False and dl.call_count == 0, out)

print("── page side")
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP page side (no playwright)")
    print(f"\nResults: {passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)

import copy  # noqa: E402
_src = (HERE / "tests_office_board_ui.py").read_text(encoding="utf-8")
H = types.ModuleType("office_board_harness")
H.__file__ = str(HERE / "tests_office_board_ui.py")
exec(compile(_src[:_src.index("\ndef run(")], H.__file__, "exec"), H.__dict__)   # its stand-in Python side and helpers, not its run

M = {"base": 147951465, "small-q5_1": 190085487, "medium-q5_0": 539212467, "large-v3-turbo-q5_0": 574041195}
# stt_models / stt_model_download / stt_model_progress / stt_models_save of the stand-in: a small model of the Python side
PATCH = """
if (window.top === window) {
  const M = %s;
  window.__stt = {installed: {base: true}, choice: {live: '', final: '', language: ''}, server: %s, apple: %s, dl: {name: '', done: 0, total: 0, state: 'idle', error: ''}, fail: false, polls: 0};
  const base = window.pywebview.api;
  const R = v => Promise.resolve(JSON.stringify(v));
  const rec = (prop, args) => { window.__calls.push(prop); window.__args.push([prop, args]); };
  window.pywebview.api = new Proxy({}, { get: (t, prop) => {
    if (prop === 'then') return undefined;
    const s = window.__stt;
    if (prop === 'stt_models') return (...a) => { rec(prop, a); return R({
      models: Object.keys(M).map(n => ({name: n, file: 'ggml-' + n + '.bin', size: M[n], installed: !!s.installed[n]})),
      live: {choice: s.choice.live, active: s.apple.offered && ['', 'apple'].includes(s.choice.live) ? 'apple' : (s.installed['medium-q5_0'] ? 'medium-q5_0' : s.installed['small-q5_1'] ? 'small-q5_1' : 'base')},
      apple: s.apple, final: {choice: s.choice.final, active: ''},
      language: s.choice.language, server: s.server, download: s.dl}); };
    if (prop === 'stt_model_download') return (...a) => { rec(prop, a);
      if (s.dl.state === 'downloading') return R({ok: false, reason: 'busy'});
      s.dl = {name: a[0], done: 0, total: M[a[0]], state: 'downloading', error: ''}; s.polls = 0; return R({ok: true}); };
    if (prop === 'stt_model_progress') return (...a) => { rec(prop, a);
      if (s.dl.state === 'downloading') {
        s.polls += 1;
        if (s.polls >= 3) {
          if (s.fail) s.dl = Object.assign({}, s.dl, {state: 'failed', error: 'sha256 mismatch'});
          else { s.installed[s.dl.name] = true; s.dl = Object.assign({}, s.dl, {state: 'done', done: s.dl.total}); }
        } else s.dl = Object.assign({}, s.dl, {done: Math.floor(s.dl.total * s.polls / 3)});
      }
      return R(s.dl); };
    if (prop === 'stt_models_save') return (...a) => { rec(prop, a); s.choice = {live: a[0], final: a[1], language: a[2]}; return R({ok: true}); };
    return base[prop];
  } });
}
"""


def new_page(browser, errors, lang="zh-TW", server=True, apple=False):
    cfg = copy.deepcopy(H.CFG)
    cfg["settings"].update({"language": lang, "ui_style": "cli"})
    H.CFG = cfg
    page = browser.new_context(viewport={"width": 1280, "height": 1000}).new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
    page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
    page.add_init_script(H.stub())
    page.add_init_script(PATCH % (json.dumps(M), "true" if server else "false",
                                  json.dumps({"offered": apple, "ready": apple})))
    return page


def open_stt(page, base):
    page.goto(base + "/index.html")
    page.wait_for_selector("#sb-footer-row", timeout=20000)
    page.wait_for_timeout(500)
    page.click("#btn-settings")
    page.click('#settings-tabs-bar [data-tab="bridge"]')
    page.wait_for_function("document.getElementById('stt-live-model').options.length > 0 && document.getElementById('stt-engine-hint').textContent !== ''", timeout=5000)
    page.wait_for_timeout(300)


def saves(page):
    return page.evaluate("window.__args.filter(a => a[0] === 'stt_models_save').map(a => a[1])")


def run(browser, base, engine):
    errors = []
    tag = f"[{engine}]"
    print(f"{tag} rows, defaults, download button, switch disabled")
    page = new_page(browser, errors)
    open_stt(page, base)
    info = page.evaluate("""() => { const vis = id => { const e = document.getElementById(id); return !!e && e.getBoundingClientRect().height > 0 && !e.hidden; };
        const o = Array.from(document.getElementById('stt-live-model').options).map(x => [x.value, x.textContent]);
        return {live: vis('stt-live-model'), lang: vis('stt-language'), fin: vis('setting-stt-final'), dlLive: vis('btn-stt-dl-live'), dlFinal: vis('btn-stt-dl-final'),
                opts: o, sel: document.getElementById('stt-live-model').value, finDisabled: document.getElementById('setting-stt-final').disabled,
                finOn: document.getElementById('setting-stt-final').classList.contains('on'), langVal: document.getElementById('stt-language').value,
                hint: document.getElementById('stt-engine-hint').textContent, guide: !!document.querySelector('[data-guide="stt-models"]'),
                label: document.getElementById('stt-final-label').textContent,
                langOpts: Array.from(document.getElementById('stt-language').options).map(x => [x.value, x.textContent])}; }""")
    check("the three rows are visible", info["live"] and info["lang"] and info["fin"], info)
    check("live model: base, small-q5_1 and medium-q5_0 with size and state; base chosen while the others are missing",
          [v for v, _ in info["opts"]] == ["base", "small-q5_1", "medium-q5_0"] and "148 MB" in info["opts"][0][1] and "已安裝" in info["opts"][0][1]
          and "190 MB" in info["opts"][1][1] and "未安裝" in info["opts"][1][1] and "539 MB" in info["opts"][2][1] and "未安裝" in info["opts"][2][1]
          and info["sel"] == "base", info["opts"])
    check("medium-q5_0 not installed: the live row's button offers it; the second pass has its own and the switch is off and disabled",
          info["dlLive"] and info["dlFinal"] and info["finDisabled"] and not info["finOn"]
          and page.inner_text("#btn-stt-dl-live").strip().endswith("medium-q5_0"), info)
    check("the language row: follow the interface (default), auto, 中文, English, 日本語",
          info["langVal"] == "" and [v for v, _ in info["langOpts"]] == ["", "auto", "zh", "en", "ja"]
          and info["langOpts"][0][1] == "跟著介面語言" and info["langOpts"][2][1] == "中文" and info["langOpts"][4][1] == "日本語", info["langOpts"])
    check("the second-pass label is the agreed sentence (zh)", info["label"] == "停止後再用最準的模型轉一次（large-v3-turbo，574 MB，多等約 1 秒）", info["label"])
    check("the hint: whisper-server found, live words are fast", info["hint"] == "找到 whisper-server：即時字很快", info["hint"])
    check("the rows carry data-guide=stt-models", info["guide"])
    check("nothing is downloaded or saved by opening the panel",
          page.evaluate("!window.__calls.includes('stt_model_download') && !window.__calls.includes('stt_models_save')"))
    if engine == "chromium":
        page.evaluate("document.getElementById('stt-live-model').scrollIntoView({block: 'center'})")
        page.wait_for_timeout(200)
        page.screenshot(path=str(H.SHOTS / "stt-models-settings.png"))

    print(f"{tag} changing a row saves all three values")
    page.select_option("#stt-language", "ja")
    page.wait_for_timeout(200)
    check("language -> ('', '', 'ja')", saves(page)[-1] == ["", "", "ja"], saves(page))
    page.select_option("#stt-live-model", "base")
    page.wait_for_timeout(200)
    check("live model -> ('base', '', 'ja')", saves(page)[-1] == ["base", "", "ja"], saves(page))

    print(f"{tag} download: progress, then the rows refresh")
    page.click("#btn-stt-dl-live")
    page.wait_for_function("document.getElementById('stt-dl-live-status').textContent.includes('下載中')", timeout=5000)
    check("progress text with a percentage, the button put away while it runs",
          "%" in page.inner_text("#stt-dl-live-status") and page.evaluate("document.getElementById('btn-stt-dl-live').hidden"))
    check("the other download button is disabled while one runs", page.evaluate("document.getElementById('btn-stt-dl-final').disabled"))
    page.wait_for_function("!document.getElementById('stt-live-model').options[2].textContent.includes('未安裝')", timeout=8000)
    check("done: medium-q5_0 reads installed, its button is gone (small is not pushed on top of it)",
          page.evaluate("document.getElementById('btn-stt-dl-live').hidden")
          and "已安裝" in page.evaluate("document.getElementById('stt-live-model').options[2].textContent"))
    check("the finished download's button takes no room (computed display none)",
          page.evaluate("getComputedStyle(document.getElementById('btn-stt-dl-live')).display") == "none")
    check("the person's pinned choice (base) is kept after the download", page.input_value("#stt-live-model") == "base")
    page.click("#btn-stt-dl-final")
    page.wait_for_function("!document.getElementById('setting-stt-final').disabled", timeout=8000)
    check("second pass downloaded: the switch is usable, its button gone",
          page.evaluate("document.getElementById('btn-stt-dl-final').hidden")
          and page.evaluate("getComputedStyle(document.getElementById('btn-stt-dl-final')).display") == "none")
    page.click("#setting-stt-final")
    page.wait_for_timeout(200)
    check("the switch saves ('base', 'large-v3-turbo-q5_0', 'ja')", saves(page)[-1] == ["base", "large-v3-turbo-q5_0", "ja"]
          and page.evaluate("document.getElementById('setting-stt-final').classList.contains('on')"), saves(page))
    page.click("#setting-stt-final")
    page.wait_for_timeout(200)
    check("and off again saves ('base', '', 'ja')", saves(page)[-1] == ["base", "", "ja"], saves(page))
    check("a download was asked for by name, nothing else",
          page.evaluate("window.__args.filter(a => a[0] === 'stt_model_download').map(a => a[1][0])") == ["medium-q5_0", "large-v3-turbo-q5_0"])
    page.select_option("#stt-live-model", "small-q5_1")
    page.wait_for_timeout(200)
    check("small-q5_1 chosen while missing: the live row's button now offers small-q5_1",
          not page.evaluate("document.getElementById('btn-stt-dl-live').hidden")
          and page.inner_text("#btn-stt-dl-live").strip().endswith("small-q5_1"), page.inner_text("#btn-stt-dl-live"))
    page.close()

    print(f"{tag} a failed download says why")
    page = new_page(browser, errors)
    open_stt(page, base)
    page.evaluate("window.__stt.fail = true")
    page.click("#btn-stt-dl-live")
    page.wait_for_function("document.getElementById('stt-dl-live-status').textContent.includes('下載失敗')", timeout=8000)
    check("failure text names the reason, the button is back to retry", "sha256 mismatch" in page.inner_text("#stt-dl-live-status")
          and not page.evaluate("document.getElementById('btn-stt-dl-live').hidden"), page.inner_text("#stt-dl-live-status"))
    page.close()

    print(f"{tag} Apple's on-device recognition offered (macOS 26+)")
    page = new_page(browser, errors, apple=True)
    open_stt(page, base)
    a = page.evaluate("""() => ({opts: Array.from(document.getElementById('stt-live-model').options).map(x => [x.value, x.textContent]),
        sel: document.getElementById('stt-live-model').value, hint: document.getElementById('stt-engine-hint').textContent})""")
    check("the default, first: Apple's live words, whisper writes the text (''); then all Apple ('apple')",
          a["opts"][0] == ["", "Apple 即時字＋whisper 定稿（建議）"] and a["opts"][1] == ["apple", "全用 Apple（最快，不等 whisper）"]
          and a["sel"] == "", a)
    check("…its hint: whisper writes what is sent, 2 s at most, then Apple's words", "whisper 用同一段聲音重寫" in a["hint"]
          and "超過 2 秒就送 Apple 的字" in a["hint"], a["hint"])
    page.select_option("#stt-live-model", "base")
    page.wait_for_timeout(200)
    check("choosing base goes back to whisper: saved, the whisper hint shows", saves(page)[-1][0] == "base"
          and page.inner_text("#stt-engine-hint") == "找到 whisper-server：即時字很快", (saves(page), page.inner_text("#stt-engine-hint")))
    page.select_option("#stt-live-model", "apple")
    page.wait_for_timeout(200)
    check("…all Apple: saved as 'apple', its hint says English names are misheard more often", saves(page)[-1][0] == "apple"
          and "英文 App 名稱比較容易聽錯" in page.inner_text("#stt-engine-hint"), (saves(page), page.inner_text("#stt-engine-hint")))
    page.select_option("#stt-live-model", "")
    page.wait_for_timeout(200)
    check("…and the default again: saved as ''", saves(page)[-1][0] == "", saves(page))
    page.close()
    page = new_page(browser, errors)
    open_stt(page, base)
    check("not offered (older macOS, Windows): no Apple choice", "apple" not in page.evaluate(
        "Array.from(document.getElementById('stt-live-model').options).map(x => x.value)"))
    page.close()

    print(f"{tag} no whisper-server; English and Japanese")
    page = new_page(browser, errors, lang="en", server=False)
    open_stt(page, base)
    check("en: whisper-cli hint", page.inner_text("#stt-engine-hint") == "whisper-server not found: using whisper-cli, slower", page.inner_text("#stt-engine-hint"))
    check("en: labels", page.inner_text("#settings-panel-bridge").count("Live words model") == 1
          and "Recognition language" in page.inner_text("#settings-panel-bridge") and "574 MB; about 1 s more" in page.inner_text("#stt-final-label")
          and page.inner_text("#btn-stt-dl-live") == "Download medium-q5_0" and "not installed" in page.evaluate("document.getElementById('stt-live-model').options[1].textContent"))
    page.close()
    page = new_page(browser, errors, lang="ja")
    open_stt(page, base)
    ja = page.inner_text("#settings-panel-bridge")
    parts = ["リアルタイム文字のモデル", "認識する言語", "ダウンロード", "whisper-server が見つかりました"]
    opt = page.evaluate("document.getElementById('stt-live-model').options[0].textContent")   # a select's options are not in innerText
    check("ja: the new rows are Japanese", all(x in ja for x in parts) and "Live words model" not in ja and opt.endswith("インストール済み"),
          ([x for x in parts if x not in ja], opt))
    page.close()
    check(f"{tag} no page error or console error", not errors, errors[:5])


srv = H.serve()
base = f"http://127.0.0.1:{srv.server_port}"
H.SHOTS.mkdir(exist_ok=True)
with sync_playwright() as pw:
    try:
        for engine in ("chromium", "webkit"):
            try:
                browser = getattr(pw, engine).launch()
            except Exception as e:
                if engine == "chromium":
                    raise
                print(f"[{engine}] not installed, skipped: {str(e).splitlines()[0][:80]}")
                continue
            try:
                run(browser, base, engine)
            finally:
                browser.close()
    finally:
        srv.shutdown()

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
