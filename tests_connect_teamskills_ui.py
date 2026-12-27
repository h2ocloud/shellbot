#!/usr/bin/env python3
"""The team skill library on the Connect page: web/connect.js in a headless browser talking to the real Python side
(api_connect's js_api, the engine, teamskills.json and the adapter as shipped), a made-up library on this computer, stand-ins
for every AI program and an in-memory key store. Made-up key, nothing real.

  1. the switch is on the page and off; the library is not listed; turning it on saves the setting and lists it
  2. the address can be seen as it is typed, the key cannot; a bad address says why and stays; the card names the host
  3. add, test, connected; turning the switch off takes the row away
  4. connected, the switch row says which installed skills have something newer, and opens to a list
     4c. the Update button: only on a copy with a newer one; it says what would change first; yes writes, cancel does not
     4b. the usage report: off, says what it would send before it can be turned on, shows what goes, turns off
  5. the switch is off and the key is still here
WebKit, headless, zh-TW. Screenshots: qa-shots/connect-teamskills-*-zh.png. SKIP without playwright.
Run: .venv/bin/python tests_connect_teamskills_ui.py
"""
import json
import os
import pathlib
import sys
import tempfile
from unittest.mock import MagicMock

HERE = pathlib.Path(__file__).resolve().parent
SHOTS = HERE / "qa-shots"
sys.path.insert(0, str(HERE))
os.environ.setdefault("SHELLFRAME_TESTS", "1")
os.environ["SHELLFRAME_PROMPT_LANG"] = "zh"
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {str(detail)[:500]}")


try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP  tests_connect_teamskills_ui.py（沒裝 playwright）")
    sys.exit(0)

sys.modules.setdefault("webview", MagicMock())
import api_host  # noqa: E402

CFG = {"settings": {"language": "zh-TW", "sidebar_open": True}, "presets": [{"name": "Claude", "cmd": "claude", "icon": "C"}], "agent_roster": {}}
api_host.bind({"load_config": lambda: CFG, "update_config": lambda fn: None,
               "ACCOUNT_MANAGER": type("AM", (), {"session_refs": lambda s, cfg: {}, "env_for": lambda s, p, r: {}})()})
import _connectors_fake as fake  # noqa: E402
import _teamskills_fake as lib_fake  # noqa: E402
import api_connect  # noqa: E402
from connectors import clis, engine as eng_mod, registry, secrets  # noqa: E402
from connectors.adapter import Ctx  # noqa: E402
from _connectors_homes_fake import HomeRunner  # noqa: E402

KEY = lib_fake.FAKE_KEY


class Api(api_connect.ConnectApiMixin):
    def __init__(self):
        self.sessions = {}
        self.home = pathlib.Path(tempfile.mkdtemp(prefix="teamskills-ui-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
        files = fake.files(self.home / "cli-files")
        self.backend = secrets.MemoryBackend()
        reg = registry.Registry()
        reg.flag_on = lambda flag: CFG["settings"].get(flag) is True
        self._connect_engine = eng_mod.Engine(
            registry=reg, path=str(self.home / "connectors.json"), backend=self.backend, platform="mac",
            ctx_factory=lambda s, r: Ctx(service=s, route=r, cfg={}, env={"HOME": str(self.home)}),
            clis=clis.Clis(runner=HomeRunner(None, pi_file=files.paths["pi"]), finder=fake.finder(), files=files, profiles=lambda cli: [],
                           paths={"python": "/install/.venv/bin/python", "gateway": "/install/shellbot_mcp.py"}), config_set=lambda k, v: None)

    def _team_skills_path(self):
        return self.home / "team_skills_updates.json"

    def _team_skills_roots(self):
        return [("claude", self.home / "skills" / "claude"), ("bot:helper", self.home / "skills" / "helper")]

    def _team_skills_inside(self):
        return {"bot:helper": self.home / "skills"}         # this test's bots' folder

    def _team_skills_homes(self):
        return [self.home / "claude-home"]

    def get_config(self):
        return json.dumps(CFG)

    def save_settings(self, text):
        CFG["settings"] = json.loads(text)
        getattr(self, "_team_skills_sync", lambda: None)()   # as main.Api.save_settings does
        return "{}"


STUB = r"""
window.pywebview = { api: new Proxy({}, { get: (t, prop) => {
  if (prop === 'then') return undefined;
  return (...args) => {
    if (String(prop).startsWith('connect_') || String(prop).startsWith('team_skills_') || prop === 'get_config' || prop === 'save_settings') return window.__py(String(prop), JSON.stringify(args));
    const R = v => Promise.resolve(typeof v === 'string' ? v : JSON.stringify(v));
    switch (prop) {
      case 'list_sessions': return R([{sid: 's501', cmd: 'claude', alive: true, label: '示範分頁'}]);
      case 'get_active_tab': return R({sid: 's501'});
      case 'read_output': case 'plugin_sidebar_badges': return R('');
      default: return R('{}');
    }
  };
}})};
"""
ROW = '#settings-panel-connect .cg-row[data-service="teamskills"]'
SWITCH = "#setting-experimental-team-skills"


def titled(page, words):
    page.wait_for_function("w => { const t = document.querySelector('#cn-card .cn-title'); return t && t.textContent.includes(w); }", arg=words, timeout=8000)


def run(browser):
    api, library = Api(), lib_fake.Library()
    page = browser.new_page(viewport={"width": 1100, "height": 860}, device_scale_factor=2)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.expose_function("__py", lambda name, args: getattr(api, name)(*json.loads(args)))
    page.add_init_script(STUB)
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function("window.SFConnect && SFConnect.list().loaded", timeout=15000)
    page.click("#btn-settings")
    page.click('#settings-tabs-bar [data-tab="connect"]')
    page.wait_for_selector('#settings-panel-connect .cg-row[data-service="github"]', timeout=5000)

    print("1. the switch")
    sw = page.locator(SWITCH)
    check("the switch is on the page, off, with words", sw.count() == 1 and "on" not in sw.get_attribute("class").split() and sw.get_attribute("aria-checked") == "false"
          and "團隊 skill 庫（實驗）" in page.inner_text(".cg-flag") and "預設關閉" in page.inner_text(".cg-flag"), page.inner_text(".cg-flag"))
    check("off: the library is not listed", page.locator(ROW).count() == 0)
    sw.scroll_into_view_if_needed()
    page.screenshot(path=str(SHOTS / "connect-teamskills-off-zh.png"))
    sw.click()
    page.fill("#settings-panel-connect .cg-search input", "skill")
    page.wait_for_selector(ROW, timeout=5000)
    check("on: the setting is saved with the others kept, and the library is listed", CFG["settings"].get("experimental_team_skills") is True and CFG["settings"].get("language") == "zh-TW"
          and "團隊 skill 庫" in page.inner_text(ROW), CFG["settings"])
    page.wait_for_timeout(400)
    check("and the switch shows it is on", "on" in sw.get_attribute("class").split() and sw.get_attribute("aria-checked") == "true")
    page.screenshot(path=str(SHOTS / "connect-teamskills-on-zh.png"))

    print("2. the address and the key")
    page.click(ROW + " button")
    titled(page, "skill 庫在哪裡")
    field = page.locator('#cn-card input[data-secret="save_address"]')
    check("the address can be seen as it is typed", field.get_attribute("type") == "text")
    field.fill("http://skills.example/api/mcp")
    page.click('#cn-card [data-act="do"]')
    page.wait_for_function("document.querySelector('#cn-card').textContent.includes('這個網址不能用')", timeout=5000)
    check("one that cannot be used says why, and the step stays", "https://" in page.inner_text("#cn-card") and "skill 庫在哪裡" in page.inner_text("#cn-card .cn-title"), page.inner_text("#cn-card"))
    page.screenshot(path=str(SHOTS / "connect-teamskills-address-zh.png"), clip=page.locator("#cn-card").bounding_box())
    page.locator('#cn-card input[data-secret="save_address"]').fill(library.url)
    page.click('#cn-card [data-act="do"]')
    titled(page, "貼上你的金鑰")
    key = page.locator('#cn-card input[data-secret="save"]')
    check("the key cannot be seen", key.get_attribute("type") == "password")
    page.screenshot(path=str(SHOTS / "connect-teamskills-key-zh.png"), clip=page.locator("#cn-card").bounding_box())
    key.fill(KEY)
    key.press("Enter")
    titled(page, "加進你的 AI")
    check("both are in the key store, and the key is nowhere on the page or in the state file", api.backend.get("teamskills", "address") == library.url and api.backend.get("teamskills", "token") == KEY
          and KEY not in page.content() and KEY not in (api.home / "connectors.json").read_text(encoding="utf-8"))

    print("3. add and test")
    text = page.inner_text("#cn-card")
    check("the step says three tools and no installing; there is no box for writing", "三個工具" in text and "不能安裝或修改" in text and "也允許修改" not in text, text)
    page.screenshot(path=str(SHOTS / "connect-teamskills-add-zh.png"), clip=page.locator("#cn-card").bounding_box())
    page.click('#cn-card [data-act="do"]')
    titled(page, "測試接通")
    page.locator("#cn-card .cn-btn.primary").first.click()
    page.wait_for_function("SFConnect.list().by.teamskills.state === 'connected'", timeout=10000)
    page.wait_for_timeout(300)
    page.screenshot(path=str(SHOTS / "connect-teamskills-done-zh.png"), clip=page.locator("#cn-card").bounding_box())
    check("connected, after one search and nothing else", library.called() == ["search_skills"], library.called())
    page.keyboard.press("Escape")
    page.evaluate("document.querySelector('#cn-card') && document.querySelector('#cn-card').remove()")
    if not page.locator(SWITCH).is_visible():
        page.click("#btn-settings")
        page.click('#settings-tabs-bar [data-tab="connect"]')

    print("4. which installed skills have something newer")
    for where, folder, meta in (("claude", "tidy-notes", {"id": 1, "contentHash": "h1", "version": 2}), ("helper", "tidy-notes", {"id": 1, "contentHash": "h1", "version": 2}),
                                ("claude", "old-one", {"id": 3, "contentHash": "h3", "version": 1}), ("claude", "fine", {"id": 5, "contentHash": "h5", "version": 4})):
        d = api.home / "skills" / where / folder
        d.mkdir(parents=True, exist_ok=True)
        (d / ".skillhub.json").write_text(json.dumps({"source": "Example Library", **meta}), encoding="utf-8")
    library.updates = {1: {"name": "Tidy notes", "status": "update_available", "contentHash": "c" * 64, "latestVersion": 3},
                       3: {"name": "Old one", "status": "older_version", "latestVersion": 2, "installedVersion": 1, "fresh": {"status": "broken"}},
                       5: {"name": "Fine", "status": "up_to_date", "latestVersion": 4}}
    page.click('#settings-tabs-bar [data-tab="connect"]')
    line = page.locator("#settings-panel-connect .cg-ts-line")
    page.wait_for_function("document.querySelector('#settings-panel-connect .cg-ts-line').textContent.includes('已裝 4')", timeout=10000)
    check("the line under the switch: 4 installed, 2 with a newer one, 1 older, and when", "有新版 2" in line.inner_text() and "舊版 1" in line.inner_text() and "查過" in line.inner_text(), line.inner_text())
    check("asked with check_updates only, once for the two copies of one install", library.called()[1:] == ["check_updates"] and len(library.sent("check_updates")[0]["installed"]) == 3, library.called())
    check("the list is closed until asked", not page.locator("#settings-panel-connect .cg-ts-list").is_visible() and line.get_attribute("aria-expanded") == "false")
    line.click()
    lst = page.locator("#settings-panel-connect .cg-ts-list")
    lst.wait_for(state="visible", timeout=3000)
    text = lst.inner_text()
    check("open: each copy, where it is, and what the library says", "Tidy notes" in text and "有新版：v3" in text and "bot helper" in text and "Claude Code" in text, text)
    check("an older one kept: both versions, never pushed; the newest one's trouble is said as the newest's", "裝的是 v1，最新是 v2" in text and "最新版 v2 被回報有問題" in text, text)
    check("it says updating is up to the person; only a copy with a newer one has a button", "要不要更新由你決定" in text and "刻意留著的舊版不會被催" in text
          and lst.locator('button[data-ts="plan"]').count() == 2 and lst.locator('li[data-state="older"] button, li[data-state="latest"] button').count() == 0, text)
    page.locator("#settings-panel-connect .cg-ts").scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    page.screenshot(path=str(SHOTS / "connect-teamskills-updates-zh.png"), clip=page.locator("#settings-panel-connect .cg-flag").bounding_box())
    check("no key, address or path on the page", KEY not in page.content() and str(api.home) not in page.content())

    print("4c. the Update button")
    library.updates[1] = lambda x: {"name": "Tidy notes", "status": "up_to_date" if x.get("contentHash") == "c" * 64 else "update_available", "contentHash": "c" * 64, "latestVersion": 3}
    library.installs = {1: {"installDir": "tidy-notes", "files": [
        {"path": "SKILL.md", "content": "---\nname: tidy-notes\n---\n# Tidy notes v3\n"},
        {"path": "scripts/tidy.sh", "content": "#!/bin/sh\necho tidy\n", "executable": True},
        {"path": ".skillhub.json", "content": json.dumps({"source": "Example Library", "id": 1, "contentHash": "c" * 64, "version": 3})}],
        "scriptsNote": "1 script; it reads files only"}}
    mine = api.home / "skills" / "claude" / "tidy-notes"
    theirs = api.home / "skills" / "helper" / "tidy-notes"
    before = (theirs / ".skillhub.json").read_bytes()
    lst.locator('li', has_text="Claude Code").filter(has_text="Tidy notes").locator('button[data-ts="plan"]').click()
    plan = lst.locator(".cg-ts-plan")
    plan.wait_for(state="visible", timeout=8000)
    ptext = plan.inner_text()
    check("pressed: it says what would change before anything is written", "更新到 v3" in ptext and "新增 2" in ptext and "SKILL.md" in ptext and "scripts/tidy.sh" in ptext
          and not (mine / "SKILL.md").exists(), ptext)
    check("  the scripts, that they are never run, and the library's own words on them", "含腳本 1 個" in ptext and "ShellBot 不會執行" in ptext and "1 script; it reads files only" in ptext, ptext)
    check("  and that the old copy goes into a backup first, and how many each skill keeps", "舊的整個資料夾會先放進 ShellBot 的備份" in ptext and "每個 skill 留最近 5 份" in ptext, ptext)
    check("  asked by labels: the library got the check, then the files once", library.called()[-2:] == ["check_updates", "install_skill"], library.called()[-3:])
    check("  no key, address or path on the page", KEY not in page.content() and str(api.home) not in page.content() and library.url not in page.content())
    plan.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    page.screenshot(path=str(SHOTS / "connect-teamskills-update-plan-zh.png"), clip=page.locator("#settings-panel-connect .cg-flag").bounding_box())
    plan.locator('button[data-ts="apply"]').click()
    page.wait_for_function("(document.querySelector('#settings-panel-connect .cg-ts-msg') || {}).textContent?.includes('已更新到 v3')", timeout=8000)
    check("yes: written, the other copy left alone", (mine / "SKILL.md").read_text(encoding="utf-8").endswith("# Tidy notes v3\n") and (theirs / ".skillhub.json").read_bytes() == before
          and os.access(mine / "scripts" / "tidy.sh", os.X_OK))
    page.wait_for_function("document.querySelector('#settings-panel-connect .cg-ts-line').textContent.includes('有新版 1')", timeout=10000)
    check("  and the list, checked again at once, says it is the latest", "有新版 1" in line.inner_text(), line.inner_text())
    page.screenshot(path=str(SHOTS / "connect-teamskills-update-done-zh.png"), clip=page.locator("#settings-panel-connect .cg-flag").bounding_box())
    n = len(library.sent("install_skill"))
    lst.locator('li', has_text="bot helper").filter(has_text="Tidy notes").locator('button[data-ts="plan"]').click()
    plan.wait_for(state="visible", timeout=8000)
    plan.locator('button[data-ts="cancel"]').click()
    page.wait_for_function("!document.querySelector('#settings-panel-connect .cg-ts-plan')", timeout=5000)
    check("cancel: the box goes, nothing written", (theirs / ".skillhub.json").read_bytes() == before and not (theirs / "SKILL.md").exists() and len(library.sent("install_skill")) == n + 1)
    (theirs / ".git").mkdir()
    lst.locator('li', has_text="bot helper").filter(has_text="Tidy notes").locator('button[data-ts="plan"]').click()
    page.wait_for_function("(document.querySelector('#settings-panel-connect .cg-ts-msg') || {}).textContent?.includes('git')", timeout=8000)
    msg = page.locator("#settings-panel-connect .cg-ts-msg").inner_text()
    check("a copy kept in git: said so, nothing asked of the library, nothing written", "用 git 管理" in msg and len(library.sent("install_skill")) == n + 1
          and (theirs / ".skillhub.json").read_bytes() == before, msg)
    (theirs / ".git").rmdir()

    print("4b. the usage report")
    import time as _time
    import team_skills as _ts
    d = api.home / "skills" / "claude" / "report-me"
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text("---\nname: report-me\n---\n", encoding="utf-8")
    (d / ".skillhub.json").write_text(json.dumps({"source": "Example Library", "id": 7, "contentHash": "d" * 64, "version": 1}), encoding="utf-8")
    library.updates[7] = {"name": "Report me", "status": "up_to_date", "latestVersion": 1}
    api._team_skills_run()
    page.click('#settings-tabs-bar [data-tab="connect"]')
    tu = page.locator("#settings-panel-connect .cg-tu")
    tu.wait_for(state="visible", timeout=5000)
    check("connected: the usage report is there and off", "使用回報：關" in tu.inner_text() and not api.backend.get("teamskills", "usage"), tu.inner_text())
    check("its box is closed, and nothing to turn it on is shown before what it sends", not tu.locator(".cg-tu-box").is_visible() and not tu.locator('[data-tu="on"]').count())
    tu.locator(".cg-tu-what").click()
    tu.locator(".cg-tu-box").wait_for(state="visible", timeout=3000)
    box = tu.locator(".cg-tu-box").inner_text()
    check("open: what is sent, what is not, who sees it, when", all(w in box for w in ("送出：", "哪個 bot 用的（bot 的名字", "不送：對話內容、檔案路徑、金鑰、主機名稱、帳號。", "誰看得到：", "管理者", "已經送到 skill 庫的會留在那裡")), box)
    tu.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    page.screenshot(path=str(SHOTS / "connect-teamskills-usage-off-zh.png"), clip=page.locator("#settings-panel-connect .cg-flag").bounding_box())
    sent_before = len(library.sent("report_usage"))
    tu.locator('[data-tu="on"]').click()
    page.wait_for_function("document.querySelector('#settings-panel-connect .cg-tu-line').textContent.includes('使用回報：開')", timeout=5000)
    kept = json.loads(api.backend.get("teamskills", "usage") or "{}")
    check("turned on with its button: in the key store with a random code, not in the settings",
          str(kept.get("machine", "")).startswith("m_") and "usage" not in json.dumps(CFG["settings"]) and kept["machine"] in tu.inner_text(), (kept, CFG["settings"]))
    rec = api.home / "claude-home" / "projects" / "-p" / "s.jsonl"
    rec.parent.mkdir(parents=True, exist_ok=True)
    stamp = _time.strftime("%Y-%m-%dT%H:%M:%S.000Z", _time.gmtime(_time.time() + 1))
    rec.write_text(json.dumps({"type": "assistant", "timestamp": stamp, "sessionId": "ui-1", "message": {"model": "claude-opus-5-5", "content": [
        {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": str(d / "SKILL.md")}}]}}) + "\n", encoding="utf-8")
    import teamskills_upstream as _up
    import team_skills_usage as _tsu
    roster_before = CFG["agent_roster"]
    CFG["agent_roster"] = {"整理員": {"bot": {}}}
    _tsu.note_bot(api._team_skills_usage_path(), "ui-1", "整理員")       # as a bot tab's hook event would
    api._team_skills_usage_run(_up.Library(library.url, KEY), _ts.fingerprint(library.url), api._team_skills_roots(), sending=False)
    page.click('#settings-tabs-bar [data-tab="connect"]')
    page.wait_for_function("document.querySelector('#settings-panel-connect .cg-tu-line').textContent.includes('1 筆等著送')", timeout=5000)
    if not tu.locator(".cg-tu-box").is_visible():
        tu.locator(".cg-tu-what").click()
    tu.locator(".cg-tu-rows").wait_for(state="visible", timeout=3000)
    rows = tu.locator(".cg-tu-rows").inner_text()
    check("what goes next: the skill by its name here, the date, the bot, the model, how many conversations",
          "Report me" in rows and "整理員" in rows and "claude-opus-5-5" in rows, rows)
    raw = tu.locator(".cg-tu-raw pre").evaluate("e => e.textContent")
    check("and exactly as it is sent: the code, the library's id and the bot, no skill name or path",
          kept["machine"] in raw and '"skill": 7' in raw and '"bot": "整理員"' in raw and "Report me" not in raw and str(api.home) not in raw and "ui-1" not in raw, raw)
    check("nothing was sent while it only counted", len(library.sent("report_usage")) == sent_before)
    tu.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    page.screenshot(path=str(SHOTS / "connect-teamskills-usage-on-zh.png"), clip=page.locator("#settings-panel-connect .cg-flag").bounding_box())
    tu.locator('[data-tu="off"]').click()
    page.wait_for_function("document.querySelector('#settings-panel-connect .cg-tu-line').textContent.includes('使用回報：關')", timeout=5000)
    check("turned off: out of the key store, nothing kept", not api.backend.get("teamskills", "usage") and not (api.home / "team_skills_usage.json").exists())
    CFG["agent_roster"] = roster_before
    check("still no key, address or path on the page", KEY not in page.content() and str(api.home) not in page.content())
    tu.locator('[data-tu="on"]').click()
    page.wait_for_function("document.querySelector('#settings-panel-connect .cg-tu-line').textContent.includes('使用回報：開')", timeout=5000)
    on_again = bool(api.backend.get("teamskills", "usage")) and (api.home / "team_skills_usage.json").exists()
    page.locator(SWITCH).evaluate("b => b.click()")
    page.wait_for_function("s => !document.querySelector(s)", arg=ROW, timeout=5000)
    page.wait_for_function("document.querySelector('#settings-panel-connect .cg-ts').hidden", timeout=5000)
    check("switch off: the line is gone", not page.locator("#settings-panel-connect .cg-ts").is_visible() and not page.locator("#settings-panel-connect .cg-tu").is_visible())
    check("switch off: the row is gone, the setting is off", CFG["settings"].get("experimental_team_skills") is False)
    check("switch off with the usage report on: it is off at once (out of the key store, nothing kept), not at the next pass",
          on_again and not api.backend.get("teamskills", "usage") and not (api.home / "team_skills_usage.json").exists(), on_again)

    print("5. the switch is off and the key is still here")
    left = page.locator("#settings-panel-connect .cg-left")
    page.wait_for_function("!document.querySelector('#settings-panel-connect .cg-left').hidden", timeout=5000)
    check("the page says so and offers to remove them", "還存在這台電腦的鑰匙圈" in left.inner_text() and left.locator("button").inner_text() == "移除" and api.backend.get("teamskills", "token") == KEY, left.inner_text())
    left.scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    page.screenshot(path=str(SHOTS / "connect-teamskills-left-zh.png"))
    left.locator("button").click()
    page.wait_for_selector(".sf-dialog", timeout=5000)
    check("it asks first", "要把 skill 庫的網址和你的金鑰從這台電腦移除嗎" in page.inner_text(".sf-dialog"))
    page.locator(".sf-dialog button", has_text="保留").click()
    page.wait_for_timeout(300)
    check("「保留」 keeps them", api.backend.get("teamskills", "token") == KEY)
    left.locator("button").click()
    page.locator(".sf-dialog button", has_text="移除").click()
    page.wait_for_function("document.querySelector('#settings-panel-connect .cg-left').textContent.includes('已移除')", timeout=5000)
    check("「移除」 takes both out and says what open tabs do", not api.backend.get("teamskills", "token") and not api.backend.get("teamskills", "address")
          and "30 秒內" in left.inner_text() and not left.locator("button").is_visible(), left.inner_text())
    out = api._connect_sfctl({"action": "status", "service": "teamskills"})
    check("a command does not know it while it is off", out["success"] is False and "teamskills" in out["message"], out)
    out = api._connect_sfctl({"action": "disconnect", "service": "teamskills"})
    check("but may take it away", out["success"] is True, out)
    check("no page errors", not errors, errors)
    page.close()
    library.stop()


with sync_playwright() as p:
    b = p.webkit.launch(headless=True)
    try:
        run(b)
    finally:
        b.close()
print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
