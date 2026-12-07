#!/usr/bin/env python3
"""The Grok Bot card and the Dot / Muse cards (web/grok_link.js) in a browser, with a stand-in Python side.

  - nothing is asked of Python until Settings → Connect is open; then the state, and again every 5 s only while the card is visible
  - the empty card: five steps, a status line, the shared pool line, the switch off and disabled, Test / Copy / Disconnect not
    usable; Dot and Muse say 「尚未開放」 with one line why and have no button and no input
  - Save: a bad address is refused with its words; a good one is saved (the page keeps no key); the name is fixed afterwards
  - the switch asks first (Cancel changes nothing), is OFF until turned on; Copy routine instructions and the ACL rule go to Python
    (the clipboard is Python's), and no token is ever in the page; New reply token and Disconnect ask first (SFDialog)
  - the connection test: sending, waiting with the clock, green; and each failing leg shows which leg and why
  - every link goes by a fixed id (never a URL)
  - screenshots (demo data, neutral names and addresses): qa-shots/grok-link-<name>-<zh|en>.png
Run in Chromium and, when playwright has it, WebKit (the last engine's screenshots stay). SKIP without playwright.
Run: .venv/bin/python tests_grok_link_ui.py
"""
import json
import pathlib
import secrets
import sys

HERE = pathlib.Path(__file__).resolve().parent
SHOTS = HERE / "qa-shots"
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def ip(*parts):
    return ".".join(str(x) for x in parts)


TS_IP = ip(100, 64, 2, 8)
TOKEN = secrets.token_urlsafe(32)           # what the stand-in's clipboard gets; it must never reach the page
KEY = "demo-key-" + secrets.token_hex(6)
CLAUDE = "claude --dangerously-skip-permissions"

STUB = """
window.__calls = [];
window.__cfg = %(cfg)s;
window.__clipboard = null; window.__opened = [];
window.__G = {role: '', name: 'Grok Bot', url: false, key: false, on: false, token: false, test: null, dev: 'online', lastReply: 0, lastTest: null, a2a: true};
window.__mode = 'ok';
const R = v => Promise.resolve(typeof v === 'string' ? v : JSON.stringify(v));
const TS = %(ts)s, TOKEN = %(token)s;
function snap(lang) {
  const G = window.__G, zh = lang === 'zh';
  return {ok: true, bots_on: true, a2a_on: G.a2a, role: G.role, name: G.name,
    webhook: {set: G.url, key_set: G.key, mask: G.url ? 'https://api.example.com/***' : ''},
    reply: {on: G.on, has_token: G.token, port: 18791, state: G.on ? 'listening' : 'off', dns: true, ip: true, waiting: 0},
    device: G.dev === 'online' ? {state: 'online', host: 'grokbot-demo-1'} : G.dev === 'absent' ? {state: 'absent', host: ''} : {state: G.dev, host: 'grokbot-demo-1'},
    last_reply_at: G.lastReply, last_test: G.lastTest,
    acl: (zh ? '// 貼到 Tailscale 政策檔（管理頁 → Access controls）的 "acls" 裡。\\n// 只讓 Grok Bot 的裝置連到這台電腦、而且只開這一個埠。\\n{"action": "accept",\\n "src": ["tag:換成-GROK-裝置的-TAG-或主機名稱"],\\n "dst": ["' : '// Paste into "acls" in the Tailscale policy file (admin console → Access controls).\\n// Lets only the Grok Bot device reach this computer, on this one port.\\n{"action": "accept",\\n "src": ["tag:REPLACE-WITH-THE-GROK-DEVICE-TAG-OR-HOSTNAME"],\\n "dst": ["') + TS + ':18791"]}',
    clipboard: true, test: G.test, soon: [{id: 'dot', name: 'Dot', maker: 'OpenAI'}, {id: 'muse', name: 'Muse', maker: 'Meta'}]};
}
function runTest() {
  const G = window.__G, t0 = Date.now();
  G.test = {state: 'running', phase: 'sending', leg: '', detail: '', elapsed: 0, timeout: 300};
  setTimeout(() => { G.test = Object.assign({}, G.test, {phase: 'waiting', elapsed: 83}); }, 500);
  setTimeout(() => {
    if (window.__mode === 'hold') return;
    if (window.__mode === 'ok') { G.test = {state: 'ok', phase: 'waiting', leg: '', detail: '', elapsed: 12, timeout: 300}; G.lastReply = Math.floor(Date.now() / 1000) - 5; G.lastTest = {ok: true, at: G.lastReply, leg: ''}; }
    else { const [leg, detail] = window.__mode.split('/'); G.test = {state: 'failed', phase: 'waiting', leg, detail, elapsed: leg === 'reply' ? 300 : 1, timeout: 300}; }
  }, 3500);
}
window.pywebview = { api: new Proxy({}, { get: (t, prop) => {
  if (prop === 'then') return undefined;
  return (...args) => {
    window.__calls.push([prop, args]);
    const G = window.__G;
    switch (prop) {
      case 'get_config': return R(window.__cfg);
      case 'save_settings': window.__cfg.settings = JSON.parse(args[0]); return R(window.__cfg);
      case 'list_sessions': return R([{sid: 's1', cmd: %(claude)s, alive: true, label: 'work', bridge_enabled: true}, {sid: 's2', cmd: 'codex', alive: true, label: 'research', bridge_enabled: true}]);
      case 'get_active_tab': return R({sid: 's1'});
      case 'read_output': case 'plugin_sidebar_badges': return R('');
      case 'list_plugin_panels': return R([]);
      case 'bots_state': return R({enabled: true, roster: {}, primary: '', memory_root: '', sessions: {}, kinds: {}});
      case 'get_saved_bridge': case 'get_saved_line_bridge': return R('null');
      case 'get_bridge_status': case 'get_line_bridge_status': return R({exists: false});
      case 'stt_status': return R({backend: 'auto', local: {ready: false}, plugin: {ready: false, path: ''}, remote: {ready: false, endpoints: []}});
      case 'stt_get_providers': return R([]);
      case 'get_api_server_info': return R({enabled: false, running: false, host: '127.0.0.1', port: 8765, token: '', docs_url: ''});
      case 'get_status_hooks_info': return R({installed: false, installed_count: 0, total: 2});
      case 'connect_list': return R({success: true, services: [], clis: []});
      case 'marketplace_list': return R({plugins: []});
      case 'even_panel_state': return R({on: false});
      case 'grok_link_state': return R(snap(args[1]));
      case 'grok_link_pool': return R(window.__pool || {ok: true, pct: 14, reset: '12-10 08:35', stale: false});
      case 'grok_link_save': {
        const [name, url, key] = args;
        if (!/^https:\\/\\//.test(url)) return R({ok: false, code: 'bad_url', error: ''});
        if (!key && !G.key) return R({ok: false, code: 'key_required', error: ''});
        G.role = name || 'Grok Bot'; G.name = G.role; G.url = true; G.key = true; return R({ok: true, role: G.role}); }
      case 'grok_link_set_return': G.on = args[0] === true; if (G.on) G.token = true; return R({ok: true, on: G.on});
      case 'grok_link_copy_routine': case 'grok_link_regenerate': window.__clipboard = 'routine text with ' + TOKEN; return R({ok: true});
      case 'grok_link_copy_acl': window.__clipboard = snap().acl; return R({ok: true});
      case 'grok_link_test': if (G.test && G.test.state === 'running') return R({ok: false, code: 'busy', error: ''}); runTest(); return R({ok: true});
      case 'grok_link_test_cancel': if (G.test) G.test = Object.assign({}, G.test, {state: 'failed', leg: 'cancelled', detail: ''}); return R({ok: true});
      case 'grok_link_disconnect': Object.assign(G, {role: '', name: 'Grok Bot', url: false, key: false, on: false, token: false, test: null, lastReply: 0, lastTest: null}); return R({ok: true});
      case 'grok_link_open': window.__opened.push(args[0]); return R(['routine_doc', 'tailnet_doc', 'grok_integrations', 'grok_usage', 'tailscale_machines', 'tailscale_acls'].includes(args[0]) ? {ok: true} : {ok: false, code: 'bad_target', error: ''});
      default: return R('{}');
    }
  };
}})};
"""


def build_stub(lang):
    cfg = {"settings": {"language": lang, "sidebar_open": True, "ui_style": "cli", "experimental_bots": True},
           "presets": [{"name": "Claude", "cmd": CLAUDE, "icon": "C"}], "agent_roster": {},
           "idle_reaper": {"enabled": False, "idle_sec": 1800, "summary_grace_sec": 120}}
    return STUB % {"cfg": json.dumps(cfg), "ts": json.dumps(TS_IP), "token": json.dumps(TOKEN), "claude": json.dumps(CLAUDE)}


def open_page(browser, lang):
    page = browser.new_page(viewport={"width": 1180, "height": 1500}, device_scale_factor=2)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(build_stub(lang))
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function("document.querySelectorAll('#sidebar-sessions .sb-item[data-sid]').length >= 2", timeout=20000)
    page.wait_for_timeout(400)
    return page, errors


def open_connect(page):
    if not page.evaluate("document.getElementById('modal-settings').classList.contains('open')"):
        page.click("#btn-settings")
        page.wait_for_selector("#modal-settings.open")
    page.click('#settings-tabs-bar [data-tab="connect"]')
    page.wait_for_selector("#gl-section #gl-grok")
    page.wait_for_timeout(500)


def calls(page, prefix="grok_link_"):
    return [c for c in page.evaluate("window.__calls") if c[0].startswith(prefix)]


def count(page, name):
    return len([c for c in page.evaluate("window.__calls") if c[0] == name])


def shoot(page, name, lang, what="#gl-section"):
    SHOTS.mkdir(exist_ok=True)
    page.add_style_tag(content="#modal-settings .modal { height: auto !important; max-height: none !important; overflow: visible !important; }"
                               " #modal-settings .settings-tab-panel { overflow: visible !important; }"
                               " #modal-settings { align-items: flex-start !important; padding-top: 24px; overflow: auto; }")
    page.set_viewport_size({"width": 1180, "height": 2600})
    page.wait_for_timeout(400)
    box = page.locator(what).bounding_box()
    page.screenshot(path=str(SHOTS / f"grok-link-{name}-{lang}.png"), clip={"x": box["x"] - 12, "y": box["y"] - 6, "width": box["width"] + 24, "height": box["height"] + 14})


def dialog_text(page):
    page.wait_for_selector(".sf-dialog .sf-dialog-msg")
    return page.inner_text(".sf-dialog .sf-dialog-msg")


def dialog_click(page, ok):
    page.click(".sf-dialog .btn-primary" if ok else ".sf-dialog .btn-ghost")
    page.wait_for_timeout(250)


def toast(page):
    return page.inner_text(".gl-toast") if page.locator(".gl-toast").count() and page.locator(".gl-toast").is_visible() else ""


def run(browser, engine, lang, shots):
    zh = lang == "zh-TW"
    tag = "zh" if zh else "en"
    W = (lambda zh_, en_: zh_ if zh else en_)
    print(f"[{engine}/{tag}] nothing is asked until Connect is open")
    page, errors = open_page(browser, lang)
    check("no grok_link call before the Connect tab is opened", calls(page) == [], calls(page))
    open_connect(page)
    check("the section is under the catalog, marked for the guide", page.evaluate("document.querySelector('#settings-panel-connect #gl-section[data-guide=\"grok-link\"]') !== null"))
    check("five steps and a status line", page.locator("#gl-grok .gl-step").count() == 5 and page.locator("#gl-status .gl-chip").count() == 4)

    print(f"[{engine}/{tag}] the empty card")
    chips = page.inner_text("#gl-status")
    check("status: webhook not set, reply address off, device seen (name only), no round trip yet",
          W("Webhook 還沒設", "Webhook not set") in chips and W("回覆位址關閉", "Reply address off") in chips and W("Grok 裝置在線", "Grok device online") in chips
          and W("還沒有", "never") in chips, chips)
    check("the pool line: percent and reset", (W("本週已用 14%", "14% used this week") in page.inner_text("#gl-pool")) and "12-10 08:35" in page.inner_text("#gl-pool"), page.inner_text("#gl-pool"))
    check("the switch is off and disabled, Test and Copy are disabled", page.evaluate("document.getElementById('gl-switch').disabled && !document.getElementById('gl-switch').classList.contains('on')")
          and page.locator('[data-act="test"]').is_disabled() and page.locator('[data-act="copy-routine"]').is_disabled())
    check("the name defaults to Grok Bot; the key field is a password field",
          page.input_value("#gl-name") == "Grok Bot" and page.get_attribute("#gl-key", "type") == "password")
    soon = page.evaluate("[...document.querySelectorAll('.gl-soon')].map(c => [c.dataset.soon, c.innerText, c.querySelectorAll('button,input,a,select,textarea').length])")
    check("Dot and Muse: 「尚未開放」, one line each, nothing to press or type",
          [s[0] for s in soon] == ["dot", "muse"] and all(W("尚未開放", "Not available yet") in s[1] and s[2] == 0 for s in soon), soon)
    check("…and the reason is on each card", W("沒有官方", "no official") in soon[0][1].lower() or "official" in soon[0][1].lower() or "官方" in soon[0][1])
    check("the warning about the routine being readable by every Bot on the account shows",
          W("每個 Bot 都讀得到", "Every Bot on that Grok account can read") in page.inner_text(".gl-warn"), page.inner_text(".gl-warn"))
    if shots:
        shoot(page, "empty", tag)
        shoot(page, "soon", tag, "#gl-soon")

    print(f"[{engine}/{tag}] links go by fixed ids")
    page.click('[data-open="routine_doc"]')
    page.click('[data-open="tailscale_machines"]')
    page.wait_for_timeout(200)
    check("the guide link and the Tailscale link send fixed ids, nothing else",
          page.evaluate("window.__opened") == ["routine_doc", "tailscale_machines"])
    src = (HERE / "web" / "grok_link.js").read_text(encoding="utf-8")
    import re
    check("the page never passes an address to grok_link_open", "grok_link_open', o.dataset.open" in src and not re.search(r"grok_link_open['\"],\s*['\"]http", src))

    print(f"[{engine}/{tag}] save")
    page.fill("#gl-url", "http://insecure.example.com/x")
    page.fill("#gl-key", KEY)
    page.click('[data-act="save"]')
    page.wait_for_timeout(300)
    check("an address that is not https is refused with its words", toast(page) == W("webhook 位址要以 https:// 開頭。", "The webhook address must start with https://"), toast(page))
    page.fill("#gl-url", "https://api.example.com/routines/demo/trigger")
    page.fill("#gl-key", "")
    page.click('[data-act="save"]')
    page.wait_for_timeout(300)
    check("no key: refused", toast(page) == W("請一併貼上 routine 的 key。", "Paste the routine key too."), toast(page))
    page.fill("#gl-key", KEY)
    page.click('[data-act="save"]')
    page.wait_for_timeout(500)
    sv = [c[1] for c in calls(page) if c[0] == "grok_link_save"][-1]
    check("save sends name, address and key to Python", sv == ["Grok Bot", "https://api.example.com/routines/demo/trigger", KEY], sv)
    check("after saving the page keeps no key and no full address: the fields are empty, the masked address is the hint",
          page.input_value("#gl-key") == "" and page.input_value("#gl-url") == "" and KEY not in page.content() and "routines/demo" not in page.inner_text("#gl-section")
          and "api.example.com/***" in page.get_attribute("#gl-url", "placeholder"))
    check("the name is fixed now and the status says the webhook is set", page.locator("#gl-name").is_disabled() and W("Webhook 已設", "Webhook set") in page.inner_text("#gl-status"))

    print(f"[{engine}/{tag}] the switch")
    check("the switch is usable but still off", page.locator("#gl-switch").is_enabled() and not page.evaluate("document.getElementById('gl-switch').classList.contains('on')"))
    page.click("#gl-switch")
    msg = dialog_text(page)
    check("turning on asks first and says what it does", W("只收帶有這個 bot 的 token 的回覆", "accept replies only with the token for this bot") in msg, msg)
    dialog_click(page, False)
    check("Cancel: nothing is called, still off", count(page, "grok_link_set_return") == 0 and not page.evaluate("document.getElementById('gl-switch').classList.contains('on')"))
    page.click("#gl-switch")
    dialog_text(page)
    dialog_click(page, True)
    page.wait_for_timeout(500)
    check("OK: set_return(true), the switch is on, the status says the reply address is listening",
          [c[1] for c in calls(page) if c[0] == "grok_link_set_return"] == [[True]] and page.evaluate("document.getElementById('gl-switch').classList.contains('on')")
          and W("回覆位址在聽", "Reply address listening") in page.inner_text("#gl-status"))
    check("the ACL rule is shown: one rule, this computer's address and port, a placeholder source",
          TS_IP + ":18791" in page.inner_text("#gl-acl") and W("換成", "REPLACE") in page.inner_text("#gl-acl"))
    page.click('[data-act="copy-acl"]')
    page.wait_for_timeout(250)
    check("Copy the rule goes to Python and a toast says so", count(page, "grok_link_copy_acl") == 1 and toast(page) != "")

    print(f"[{engine}/{tag}] copy the routine instructions: the token stays out of the page")
    page.click('[data-act="copy-routine"]')
    page.wait_for_timeout(300)
    cr = [c[1] for c in calls(page) if c[0] == "grok_link_copy_routine"]
    check("asks Python (with the page language); a toast says it is copied", len(cr) == 1 and cr[0] == [("zh" if zh else "en")] and toast(page) != "", (cr, toast(page)))
    check("the clipboard (Python's) has the token; the page does not", TOKEN in page.evaluate("window.__clipboard") and TOKEN not in page.content() and TOKEN not in page.inner_text("body"))
    page.click('[data-act="regenerate"]')
    check("a new token asks first", W("舊的會馬上失效", "The old one stops working at once") in dialog_text(page))
    dialog_click(page, False)
    check("…Cancel calls nothing", count(page, "grok_link_regenerate") == 0)
    page.click('[data-act="regenerate"]')
    dialog_text(page)
    dialog_click(page, True)
    page.wait_for_timeout(300)
    check("…OK regenerates and copies; still no token in the page", count(page, "grok_link_regenerate") == 1 and TOKEN not in page.content())
    if shots:
        shoot(page, "filled", tag)

    print(f"[{engine}/{tag}] the connection test: green")
    page.evaluate("window.__mode = 'ok'")
    page.click('[data-act="test"]')
    page.wait_for_timeout(200)
    check("it runs, the button turns into Stop, the four legs show", page.locator('[data-act="cancel-test"]').count() == 1 and page.locator(".gl-legs li").count() == 4)
    page.wait_for_function("document.querySelector('#gl-test') && /1:23/.test(document.querySelector('#gl-test').innerText)", timeout=6000)
    txt = page.inner_text("#gl-test")
    check("progress while it waits: the clock against five minutes", ("1:23" in txt and "5:00" in txt), txt)
    page.wait_for_selector(".gl-testmsg.ok", timeout=9000)
    page.wait_for_timeout(300)
    check("it turns green: all four legs ticked and the message says it works",
          page.locator(".gl-legs li.ok").count() == 4 and W("通了", "It works") in page.inner_text("#gl-test") and page.locator(".gl-testmsg.ok").count() == 1, page.inner_text("#gl-test"))
    check("the status line shows the last round trip and the state chip says connected",
          W("剛剛", "just now") in page.inner_text("#gl-status") and W("已連結", "Connected") in page.inner_text("#gl-state"), page.inner_text("#gl-status"))
    if shots:
        shoot(page, "green", tag)

    print(f"[{engine}/{tag}] each failing leg names itself")
    cases = [
        ("webhook/not_2xx", "webhook", W("webhook 沒有回成功碼", "did not answer with a success code")),
        ("endpoint/no_ip", "endpoint", W("沒有 Tailscale 位址", "no Tailscale address")),
        ("device/no_device", "device", W("裡沒有 Grok Bot 的裝置", "No Grok Bot device is in your Tailscale")),
        ("reply/timeout", "reply", W("五分鐘內沒有回覆", "No reply in five minutes")),
    ]
    for i, (mode, leg, words) in enumerate(cases):
        page.evaluate(f"window.__mode = '{mode}'")
        page.click('[data-act="test"]')
        page.wait_for_selector(".gl-legs li.bad", timeout=8000)
        page.wait_for_timeout(300)
        bad = page.evaluate("[...document.querySelectorAll('.gl-legs li.bad')].map(x => x.dataset.leg)")
        check(f"{mode}: the failing leg is {leg}, with its words", bad == [leg] and words in page.inner_text("#gl-test") and page.locator(".gl-testmsg.bad").count() == 1, (bad, page.inner_text("#gl-test")))
        if shots and mode == "device/no_device":
            shoot(page, "failing", tag)
    page.evaluate("window.__mode = 'hold'")
    page.click('[data-act="test"]')
    page.wait_for_timeout(700)
    page.click('[data-act="cancel-test"]')
    page.wait_for_timeout(700)
    check("Stop ends a waiting test", count(page, "grok_link_test_cancel") == 1 and page.locator('[data-act="test"]').count() == 1)

    print(f"[{engine}/{tag}] disconnect asks first")
    page.click('[data-act="disconnect"]')
    check("it says what is deleted and what is not", W("Grok 那邊的 routine 不會動", "The routine on the Grok side is not touched") in dialog_text(page))
    dialog_click(page, False)
    check("Cancel: nothing is called", count(page, "grok_link_disconnect") == 0)
    page.click('[data-act="disconnect"]')
    dialog_text(page)
    dialog_click(page, True)
    page.wait_for_timeout(500)
    check("OK: disconnected, back to the empty card", count(page, "grok_link_disconnect") == 1 and page.locator("#gl-name").is_enabled()
          and W("Webhook 還沒設", "Webhook not set") in page.inner_text("#gl-status") and not page.evaluate("document.getElementById('gl-switch').classList.contains('on')"))

    print(f"[{engine}/{tag}] polling only while the card is visible")
    page.wait_for_timeout(300)
    n0 = count(page, "grok_link_state")
    page.wait_for_timeout(5600)
    n1 = count(page, "grok_link_state")
    check("it asks again every few seconds while visible", n1 > n0, (n0, n1))
    page.click("#modal-settings .modal-close, #modal-settings [data-close], #btn-settings-close") if page.locator("#modal-settings .modal-close, #modal-settings [data-close], #btn-settings-close").count() else page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    n2 = count(page, "grok_link_state")
    page.wait_for_timeout(5600)
    check("…and stops when the settings window is closed", count(page, "grok_link_state") == n2, (n2, count(page, "grok_link_state")))
    check("no page errors", not errors, errors)
    page.close()


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP  tests_grok_link_ui.py（沒裝 playwright）")
        return 0
    with sync_playwright() as pw:
        engines = []
        for engine in ("chromium", "webkit"):
            try:
                getattr(pw, engine).launch().close()
                engines.append(engine)
            except Exception as e:
                print(f"SKIP  {engine}: {str(e).splitlines()[0][:80]}")
        for engine in engines:
            browser = getattr(pw, engine).launch()
            try:
                for lang in ("zh-TW", "en"):
                    run(browser, engine, lang, shots=(engine == engines[-1]))
            finally:
                browser.close()
    print(f"\n{passed} passed, {failed} failed")
    if failed:
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
