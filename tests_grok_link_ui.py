#!/usr/bin/env python3
"""The Grok Bot card and the Dot / Muse cards (web/grok_link.js) in a browser, with a stand-in Python side.

  - nothing is asked of Python until Settings → Connect is open; then the state, and again every 5 s only while the card is visible
  - the card: exactly three numbered steps, a status line, the shared pool line, and 「進階」 (closed) with the name, the Tailscale
    rule, the new reply token and Disconnect; Dot and Muse say 「尚未開放」 with one line why and have no button and no input
  - the reply box is UNCHECKED by default and survives a refresh; saving the webhook with it unticked never turns replies on
    (the recorded calls have no set_return(true)); ticking it and saving does, and only then 「複製 routine 指令」 appears;
    unticking it and saving turns replies off
  - step 2 is done (a check icon, not a character) when a grokbot device is online; every step shows that icon when done
  - Test connection is disabled, with a one-line reason, until step 1 is saved with replies on
  - Save: a bad address is refused with its words; a good one is saved (the page keeps no key); the name is fixed afterwards
  - Copy routine instructions and the ACL rule go to Python (the clipboard is Python's), and no token is ever in the page;
    New reply token and Disconnect ask first (SFDialog)
  - the connection test: sending, waiting with the clock, green; and each failing leg shows which leg and why
  - every link goes by a fixed id (never a URL)
  - screenshots (demo data, neutral names and addresses): qa-shots/grok-link-<empty|saved-no-reply|ready|green|advanced-open>-zh.png
    and grok-link-ready-en.png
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


def gone(page, sel):
    return page.locator(sel).count() == 0 or not page.locator(sel).is_visible()


def refresh(page):
    page.evaluate("SFGrokLink.refresh()")
    page.wait_for_timeout(350)


def set_dev(page, dev):
    page.evaluate(f"window.__G.dev = '{dev}'")
    refresh(page)


def step_done(page, n):
    return page.evaluate(f"(() => {{ const n = document.querySelector('#gl-grok .gl-n[data-n=\"{n}\"]'); return n.classList.contains('done') && n.querySelectorAll('svg.sfi').length === 1 && n.textContent.trim() === ''; }})()")


def open_adv(page, want=True):
    if page.evaluate("document.getElementById('gl-adv').open") != want:
        page.click("#gl-adv summary")
        page.wait_for_timeout(200)


def run(browser, engine, lang, shots):
    zh = lang == "zh-TW"
    tag = "zh" if zh else "en"
    W = (lambda zh_, en_: zh_ if zh else en_)
    print(f"[{engine}/{tag}] nothing is asked until Connect is open")
    page, errors = open_page(browser, lang)
    check("no grok_link call before the Connect tab is opened", calls(page) == [], calls(page))
    open_connect(page)
    check("the section is under the catalog, marked for the guide", page.evaluate("document.querySelector('#settings-panel-connect #gl-section[data-guide=\"grok-link\"]') !== null"))
    check("exactly three numbered steps, visible, numbered 1 2 3 (a done step shows its check icon in place of the number), and a status line of four chips",
          page.locator("#gl-grok .gl-step").count() == 3 and page.locator("#gl-grok .gl-step:visible").count() == 3
          and page.evaluate("[...document.querySelectorAll('#gl-grok .gl-n')].map(n => n.dataset.n)") == ["1", "2", "3"]
          and page.locator("#gl-status .gl-chip").count() == 4)
    check("the step titles are the three sentences",
          [W("在 Grok Bot 建一個 Webhook 觸發的 routine，把位址和 key 貼過來", "In Grok Bot, make a routine with a Webhook trigger, then paste its address and key here"),
           W("在 Grok Bot 設定把它的裝置加進你的 Tailscale", "In Grok Bot settings, add its device to your Tailscale"), W("測試連線", "Test the connection")]
          == page.evaluate("[...document.querySelectorAll('#gl-grok .gl-st span:last-child')].map(n => n.textContent)"))

    print(f"[{engine}/{tag}] 進階 is closed and holds four things")
    check("the fold is closed by default, titled 進階, and its content is hidden",
          page.evaluate("document.getElementById('gl-adv').open") is False and page.inner_text("#gl-adv summary") == W("進階", "Advanced")
          and not page.locator("#gl-name").is_visible() and not page.locator("#gl-acl").is_visible())
    check("…and holds, in order: the name, the access rule (with its copy button), the new reply token, Disconnect",
          page.evaluate("""(() => { const d = document.getElementById('gl-adv'), q = s => d.querySelector(s);
            const pos = [q('#gl-name'), q('#gl-acl'), q('[data-act="copy-acl"]'), q('[data-act="regenerate"]'), q('[data-act="disconnect"]')];
            return pos.every(Boolean) && pos.every((e, i) => i === 0 || (pos[i - 1].compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING)); })()"""))
    check("…and nothing of that sits among the steps", page.evaluate("document.querySelectorAll('#gl-grok .gl-steps #gl-name, #gl-grok .gl-steps #gl-acl, #gl-grok .gl-steps [data-act=\"regenerate\"], #gl-grok .gl-steps [data-act=\"disconnect\"]').length") == 0)

    print(f"[{engine}/{tag}] the empty card")
    chips = page.inner_text("#gl-status")
    check("status: webhook not set, reply address off, device seen (name only), no round trip yet",
          W("Webhook 還沒設", "Webhook not set") in chips and W("回覆位址關閉", "Reply address off") in chips and W("Grok 裝置在線", "Grok device online") in chips
          and W("還沒有", "never") in chips, chips)
    check("the pool line: percent and reset", (W("本週已用 14%", "14% used this week") in page.inner_text("#gl-pool")) and "12-10 08:35" in page.inner_text("#gl-pool"), page.inner_text("#gl-pool"))
    check("the reply box is UNCHECKED by default, with its words",
          page.locator("#gl-reply").is_visible() and not page.is_checked("#gl-reply")
          and W("同時讓 Grok Bot 經 Tailscale 回覆（只在這台的 Tailscale 位址、一個埠，接收它的回覆）", "Also let Grok Bot reply over Tailscale") in page.inner_text(".gl-check"))
    check("unticked: one line says Grok Bot can receive but cannot answer back; no Copy button yet",
          W("收得到訊息，但沒辦法回覆你", "can receive your messages but cannot answer back") in page.inner_text("#gl-noreply") and page.locator("#gl-noreply").is_visible()
          and gone(page, "#gl-copy"))
    check("Test is disabled, with a one-line reason", page.locator('[data-act="test"]').is_disabled()
          and page.inner_text("#gl-testwhy") == W("先在步驟 1 存好 webhook。", "Save the webhook in step 1 first."), page.inner_text("#gl-testwhy"))
    check("regenerate and Disconnect are not usable yet", page.locator('[data-act="regenerate"]').is_disabled() and page.locator('[data-act="disconnect"]').is_disabled())
    check("the name defaults to Grok Bot; the key field is a password field",
          page.input_value("#gl-name") == "Grok Bot" and page.get_attribute("#gl-key", "type") == "password")
    check("the device is online, so step 2 shows the check icon; steps 1 and 3 do not", step_done(page, 2) and not step_done(page, 1) and not step_done(page, 3))
    set_dev(page, "absent")
    check("no device: step 2 is not done", not step_done(page, 2) and page.evaluate("document.querySelector('#gl-grok .gl-n[data-n=\"2\"]').textContent.trim()") == "2")
    set_dev(page, "online")
    check("device back online: step 2 is done again", step_done(page, 2))
    soon = page.evaluate("[...document.querySelectorAll('.gl-soon')].map(c => [c.dataset.soon, c.innerText, c.querySelectorAll('button,input,a,select,textarea').length])")
    check("Dot and Muse: 「尚未開放」, one line each, nothing to press or type",
          [s[0] for s in soon] == ["dot", "muse"] and all(W("尚未開放", "Not available yet") in s[1] and s[2] == 0 for s in soon), soon)
    check("…and the reason is on each card", W("沒有官方", "no official") in soon[0][1].lower() or "official" in soon[0][1].lower() or "官方" in soon[0][1])
    if shots:
        shoot(page, "empty", tag)

    print(f"[{engine}/{tag}] links go by fixed ids")
    page.click('[data-open="routine_doc"]')
    page.click('[data-open="tailscale_machines"]')
    page.wait_for_timeout(200)
    check("the guide link and the Tailscale link send fixed ids, nothing else",
          page.evaluate("window.__opened") == ["routine_doc", "tailscale_machines"])
    check("step 2 has the three links", page.evaluate("[...document.querySelectorAll('[data-step=\"2\"] [data-open]')].map(b => b.dataset.open)") == ["grok_integrations", "tailnet_doc", "tailscale_machines"])
    src = (HERE / "web" / "grok_link.js").read_text(encoding="utf-8")
    import re
    check("the page never passes an address to grok_link_open", "grok_link_open', o.dataset.open" in src and not re.search(r"grok_link_open['\"],\s*['\"]http", src))

    print(f"[{engine}/{tag}] save, reply box unticked: replies stay off")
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
    check("a refused save asks nothing about replies", count(page, "grok_link_set_return") == 0)
    page.fill("#gl-key", KEY)
    page.click('[data-act="save"]')
    page.wait_for_timeout(500)
    sv = [c[1] for c in calls(page) if c[0] == "grok_link_save"][-1]
    check("save sends name, address and key to Python", sv == ["Grok Bot", "https://api.example.com/routines/demo/trigger", KEY], sv)
    check("saving with the box unticked leaves replies OFF: no set_return call at all, the stand-in's switch is off, the box is still unticked",
          count(page, "grok_link_set_return") == 0 and page.evaluate("window.__G.on") is False and not page.is_checked("#gl-reply"), calls(page))
    check("after saving the page keeps no key and no full address: the fields are empty, the masked address is the hint",
          page.input_value("#gl-key") == "" and page.input_value("#gl-url") == "" and KEY not in page.content() and "routines/demo" not in page.inner_text("#gl-section")
          and "api.example.com/***" in page.get_attribute("#gl-url", "placeholder"))
    check("the key field says it is saved; the status says the webhook is set and the reply address is off",
          page.get_attribute("#gl-key", "placeholder") == W("已存好（留空就沿用）", "saved (leave empty to keep it)")
          and W("Webhook 已設", "Webhook set") in page.inner_text("#gl-status") and W("回覆位址關閉", "Reply address off") in page.inner_text("#gl-status"))
    check("the name is fixed now", page.locator("#gl-name").is_disabled())
    check("still no Copy button; the line about not answering back stays; step 1 is not done; Test says why it waits",
          gone(page, "#gl-copy") and page.locator("#gl-noreply").is_visible() and not step_done(page, 1) and page.locator('[data-act="test"]').is_disabled()
          and page.inner_text("#gl-testwhy") == W("先在步驟 1 勾選回覆並儲存，才能測試。", "Tick the reply box in step 1 and save, then you can test."), page.inner_text("#gl-testwhy"))
    check("the state chip says set up, not tested", W("已設定，還沒測過", "Set up, not tested") in page.inner_text("#gl-state"))
    if shots:
        shoot(page, "saved-no-reply", tag)

    print(f"[{engine}/{tag}] tick the box and save: replies on")
    page.check("#gl-reply")
    page.evaluate("window.__G.dev = 'online'")
    refresh(page)
    page.wait_for_timeout(300)
    check("a refresh does not undo a tick that is not saved yet", page.is_checked("#gl-reply") and page.evaluate("window.__G.on") is False and count(page, "grok_link_set_return") == 0)
    check("ticking alone changes nothing until Save: the unticked line is gone, but no Copy button yet", page.locator("#gl-noreply").is_hidden() and gone(page, "#gl-copy"))
    n_save = count(page, "grok_link_save")
    page.click('[data-act="save"]')
    page.wait_for_timeout(500)
    check("saving with the fields empty only sets the switch: set_return(true), no second save of the webhook",
          [c[1] for c in calls(page) if c[0] == "grok_link_set_return"] == [[True]] and count(page, "grok_link_save") == n_save, calls(page))
    check("replies are on: the box stays ticked, the status says listening, step 1 is done",
          page.is_checked("#gl-reply") and page.evaluate("window.__G.on") is True and W("回覆位址在聽", "Reply address listening") in page.inner_text("#gl-status") and step_done(page, 1))
    check("no confirmation dialog stood in the way (the tick is the consent)", page.locator(".sf-dialog").count() == 0 or not page.locator(".sf-dialog").is_visible())
    check("「複製 routine 指令」 appears in step 1 with the warning and one line saying where it goes",
          page.locator('[data-step="1"] [data-act="copy-routine"]').is_visible() and page.locator('[data-act="copy-routine"]').is_enabled()
          and W("每個 Bot 都讀得到", "Every Bot on that Grok account can read") in page.inner_text('[data-step="1"] .gl-warn')
          and W("貼進 routine 的指令欄", "into the routine's instructions") in page.inner_text('[data-step="1"] .gl-copy'), page.inner_text('[data-step="1"] .gl-copy'))
    check("the unticked line is gone; Test is usable with no reason shown; the other advanced buttons wake up",
          page.locator("#gl-noreply").is_hidden() and page.locator('[data-act="test"]').is_enabled() and page.inner_text("#gl-testwhy") == ""
          and page.locator('[data-act="regenerate"]').is_enabled() and page.locator('[data-act="disconnect"]').is_enabled())
    if shots:
        shoot(page, "ready", tag)

    print(f"[{engine}/{tag}] copy the routine instructions: the token stays out of the page")
    page.click('[data-act="copy-routine"]')
    page.wait_for_timeout(300)
    cr = [c[1] for c in calls(page) if c[0] == "grok_link_copy_routine"]
    check("asks Python (with the page language); a toast says it is copied", len(cr) == 1 and cr[0] == [("zh" if zh else "en")] and toast(page) != "", (cr, toast(page)))
    check("the clipboard (Python's) has the token; the page does not", TOKEN in page.evaluate("window.__clipboard") and TOKEN not in page.content() and TOKEN not in page.inner_text("body"))

    print(f"[{engine}/{tag}] 進階: the rule, a new token, all asked first")
    open_adv(page)
    check("the ACL rule is shown: one rule, this computer's address and port, a placeholder source",
          TS_IP + ":18791" in page.inner_text("#gl-acl") and W("換成", "REPLACE") in page.inner_text("#gl-acl"))
    page.click('[data-act="copy-acl"]')
    page.wait_for_timeout(250)
    check("Copy the rule goes to Python and a toast says so", count(page, "grok_link_copy_acl") == 1 and toast(page) != "")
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
        shoot(page, "advanced-open", tag)
    open_adv(page, False)
    check("the fold closes again", page.evaluate("document.getElementById('gl-adv').open") is False)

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
    check("the status line shows the last round trip, the state chip says connected, and all three steps show done",
          W("剛剛", "just now") in page.inner_text("#gl-status") and W("已連結", "Connected") in page.inner_text("#gl-state") and step_done(page, 1) and step_done(page, 2) and step_done(page, 3), page.inner_text("#gl-status"))
    if shots:
        shoot(page, "green", tag)

    print(f"[{engine}/{tag}] each failing leg names itself")
    cases = [
        ("webhook/not_2xx", "webhook", W("webhook 沒有回成功碼", "did not answer with a success code")),
        ("endpoint/no_ip", "endpoint", W("沒有 Tailscale 位址", "no Tailscale address")),
        ("device/no_device", "device", W("裡沒有 Grok Bot 的裝置", "No Grok Bot device is in your Tailscale")),
        ("reply/timeout", "reply", W("五分鐘內沒有回覆", "No reply in five minutes")),
    ]
    for mode, leg, words in cases:
        page.evaluate(f"window.__mode = '{mode}'")
        page.click('[data-act="test"]')
        page.wait_for_selector(".gl-legs li.bad", timeout=8000)
        page.wait_for_timeout(300)
        bad = page.evaluate("[...document.querySelectorAll('.gl-legs li.bad')].map(x => x.dataset.leg)")
        check(f"{mode}: the failing leg is {leg}, with its words", bad == [leg] and words in page.inner_text("#gl-test") and page.locator(".gl-testmsg.bad").count() == 1, (bad, page.inner_text("#gl-test")))
    page.evaluate("window.__mode = 'hold'")
    page.click('[data-act="test"]')
    page.wait_for_timeout(700)
    page.click('[data-act="cancel-test"]')
    page.wait_for_timeout(700)
    check("Stop ends a waiting test", count(page, "grok_link_test_cancel") == 1 and page.locator('[data-act="test"]').count() == 1)

    print(f"[{engine}/{tag}] untick and save: replies off again")
    page.uncheck("#gl-reply")
    page.click('[data-act="save"]')
    page.wait_for_timeout(500)
    check("set_return(false); the status says off; Copy is gone; Test waits again with its reason",
          [c[1] for c in calls(page) if c[0] == "grok_link_set_return"] == [[True], [False]] and page.evaluate("window.__G.on") is False
          and W("回覆位址關閉", "Reply address off") in page.inner_text("#gl-status") and gone(page, "#gl-copy") and page.locator('[data-act="test"]').is_disabled()
          and not page.is_checked("#gl-reply") and page.locator("#gl-noreply").is_visible() and not step_done(page, 1))

    print(f"[{engine}/{tag}] disconnect asks first")
    open_adv(page)
    page.click('[data-act="disconnect"]')
    check("it says what is deleted and what is not", W("Grok 那邊的 routine 不會動", "The routine on the Grok side is not touched") in dialog_text(page))
    dialog_click(page, False)
    check("Cancel: nothing is called", count(page, "grok_link_disconnect") == 0)
    page.click('[data-act="disconnect"]')
    dialog_text(page)
    dialog_click(page, True)
    page.wait_for_timeout(500)
    check("OK: disconnected, back to the empty card", count(page, "grok_link_disconnect") == 1 and page.locator("#gl-name").is_enabled()
          and W("Webhook 還沒設", "Webhook not set") in page.inner_text("#gl-status") and not page.is_checked("#gl-reply"))

    print(f"[{engine}/{tag}] a first save with the box ticked saves, then turns replies on")
    n_ret = count(page, "grok_link_set_return")
    page.fill("#gl-url", "https://api.example.com/routines/demo/trigger")
    page.fill("#gl-key", KEY)
    page.check("#gl-reply")
    page.click('[data-act="save"]')
    page.wait_for_timeout(600)
    order = [c[0] for c in calls(page) if c[0] in ("grok_link_save", "grok_link_set_return")][-2:]
    check("save first, then set_return(true); the Copy button is there and step 1 is done",
          order == ["grok_link_save", "grok_link_set_return"] and [c[1] for c in calls(page) if c[0] == "grok_link_set_return"][n_ret:] == [[True]]
          and page.locator('[data-act="copy-routine"]').is_visible() and step_done(page, 1), calls(page)[-3:])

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


def saved_and_on(browser, engine, lang, shots):
    """The card opens on a bot that is already saved with replies on: the state, not an empty form. Plus one English screenshot."""
    zh = lang == "zh-TW"
    tag = "zh" if zh else "en"
    W = (lambda zh_, en_: zh_ if zh else en_)
    print(f"[{engine}/{tag}] a bot already saved, replies already on")
    page, errors = open_page(browser, lang)
    page.evaluate("Object.assign(window.__G, {role: 'Grok Bot', url: true, key: true, on: true, token: true})")
    open_connect(page)
    check("the fields say saved, the box is ticked because it is on, the Copy button is there, Test is usable",
          page.get_attribute("#gl-key", "placeholder") == W("已存好（留空就沿用）", "saved (leave empty to keep it)") and "api.example.com/***" in page.get_attribute("#gl-url", "placeholder")
          and page.is_checked("#gl-reply") and page.locator("#gl-noreply").is_hidden() and page.locator('[data-act="copy-routine"]').is_visible()
          and page.locator('[data-act="test"]').is_enabled() and step_done(page, 1) and step_done(page, 2))
    check("opening it changed nothing: no save, no switch call", count(page, "grok_link_save") == 0 and count(page, "grok_link_set_return") == 0)
    if shots:
        shoot(page, "ready", tag)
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
                    last = engine == engines[-1]
                    run(browser, engine, lang, shots=(last and lang == "zh-TW"))
                    saved_and_on(browser, engine, lang, shots=(last and lang == "en"))
            finally:
                browser.close()
    print(f"\n{passed} passed, {failed} failed")
    if failed:
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
