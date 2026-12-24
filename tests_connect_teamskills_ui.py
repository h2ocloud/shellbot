#!/usr/bin/env python3
"""The team skill library on the Connect page: web/connect.js in a headless browser talking to the real Python side
(api_connect's js_api, the engine, teamskills.json and the adapter as shipped), a made-up library on this computer, stand-ins
for every AI program and an in-memory key store. Made-up key, nothing real.

  1. the switch is on the page and off; the library is not listed; turning it on saves the setting and lists it
  2. the address can be seen as it is typed, the key cannot; a bad address says why and stays; the card names the host
  3. add, test, connected; turning the switch off takes the row away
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

    def get_config(self):
        return json.dumps(CFG)

    def save_settings(self, text):
        CFG["settings"] = json.loads(text)
        return "{}"


STUB = r"""
window.pywebview = { api: new Proxy({}, { get: (t, prop) => {
  if (prop === 'then') return undefined;
  return (...args) => {
    if (String(prop).startsWith('connect_') || prop === 'get_config' || prop === 'save_settings') return window.__py(String(prop), JSON.stringify(args));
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
    page.locator(SWITCH).evaluate("b => b.click()")
    page.wait_for_function("s => !document.querySelector(s)", arg=ROW, timeout=5000)
    check("switch off: the row is gone, the setting is off", CFG["settings"].get("experimental_team_skills") is False)

    print("4. the switch is off and the key is still here")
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
