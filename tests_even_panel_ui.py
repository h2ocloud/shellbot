#!/usr/bin/env python3
"""The Even endpoint's settings panel (web/even_panel.js) in a browser, with a stand-in Python side.

  - switch off: no panel, and not one even_panel_* call, not even after the poll interval
  - switch on: status line, one row per address (Tailscale IP and name, two LAN IPs, the .local name), the LAN rows dimmed with
    「區網接收未開」 while the LAN switch is off, a hint line, the connections list and the add form
  - copy URL goes to Python first; the LAN switch asks first (plain HTTP warning), cancel changes nothing, OK turns it on and the
    rows become 可用
  - a connection row: copy token, regenerate (asks 「舊 token 會失效，眼鏡要重新貼新的」), bots it may call (at least one),
    delete (asks), and the add form (name, mode, bots) whose success toast says the token is copied
  - no clipboard tool: the error says so; no token is ever in the page (the stand-in's clipboard holds a generated one)
  - polling: every 5 s while the panel is visible, none after the settings window is closed
  - the helper 「眼鏡 App 怎麼填」 is collapsed
  - the Tailscale guide (run_guide): missing / needs sign-in / stopped / running (collapsed, expandable) / running without MagicDNS with its
    hint, Check again forcing a fresh read, the buttons sending fixed ids, the QR when the page's QR library is there
  - screenshots (neutral fake names and addresses): qa-shots/even-panel-<name>-<zh|en>.png
Run in Chromium and, when playwright has it, WebKit (the Mac app's engine; the screenshots are the last engine's).
Needs playwright; SKIP without it. Run: .venv/bin/python tests_even_panel_ui.py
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


TS_IP, LAN1, LAN2 = ip(100, 64, 2, 2), ip(192, 168, 50, 10), ip(10, 20, 30, 40)
TOKEN = secrets.token_urlsafe(32)                       # what the stand-in's clipboard gets; it must never reach the page
CLAUDE = "claude --dangerously-skip-permissions"
BOTS = [{"role": "alpha", "label": "Alpha Bot"}, {"role": "beta", "label": "Beta Bot"}, {"role": "gamma", "label": "Gamma Bot"}]
ROSTER = {"助理": {"label": "助理", "responsibility": "日常任務的第一站", "cmd": CLAUDE, "model": "", "coordinator": False,
                   "former_names": [], "bot": {"avatar": {"shape": "star", "color": "purple"}, "memory": True, "primary": True, "skills": []},
                   "pin": None, "cli": {"key": "claude", "label": "Claude Code"}}}
BOTS_STATE = {"enabled": True, "roster": ROSTER, "primary": "助理", "memory_root": "~/.config/shellframe/bots", "sessions": {}, "kinds": {"s1": "temp"}}
SESSIONS = [{"sid": "s1", "cmd": CLAUDE, "alive": True, "label": "寫程式", "bridge_enabled": True},
            {"sid": "s2", "cmd": "codex", "alive": True, "label": "研究", "bridge_enabled": True}]

STUB = """
window.__calls = [];
window.__cfg = %(cfg)s; window.__sessions = %(sessions)s; window.__bots = %(bots)s;
window.__clipboard = null; window.__noclip = false;
window.__conns = [{id: 'c0ffee01', name: 'Office Mac', mode: 'live', allow: [{role: 'alpha', label: 'Alpha Bot'}, {role: 'beta', label: 'Beta Bot'}], last_used: Math.floor(Date.now() / 1000) - 600}];
window.__lan = false;
window.__ts = %(tsstate)s; window.__opened = [];
const R = v => Promise.resolve(typeof v === 'string' ? v : JSON.stringify(v));
const TS = %(ts)s, LANS = %(lans)s, BOTLIST = %(botlist)s, TOKEN = %(token)s;
function panelState() {
  const on = window.__cfg.settings.experimental_even_agent === true, lan = window.__lan;
  const run = on;
  const rows = [{id: 'ts_ip', kind: 'ts_ip', host: TS, url: 'http://' + TS + ':18790/v1/chat/completions', state: run ? 'usable' : 'down'},
                {id: 'ts_name', kind: 'ts_name', host: 'demo-mac.tailnet-example.ts.net', url: 'http://demo-mac.tailnet-example.ts.net:18790/v1/chat/completions', state: run ? 'usable' : 'down'}];
  LANS.forEach(l => rows.push({id: 'lan_ip:' + l, kind: 'lan_ip', host: l, url: 'http://' + l + ':18790/v1/chat/completions', state: !lan ? 'lan_off' : (run ? 'usable' : 'down')}));
  rows.push({id: 'lan_name', kind: 'lan_name', host: 'Demo-Mac.local', url: 'http://Demo-Mac.local:18790/v1/chat/completions', state: !lan ? 'lan_off' : (run ? 'usable' : 'down')});
  return {on, lan, status: {state: run ? 'running' : 'stopped', reason: run ? '' : 'off', port: 18790, tailscale: run, lan: run && lan},
          tailscale: window.__ts, urls: rows, connections: window.__conns, bots: BOTLIST, reserved: ['Even Agent', 'Even AI', 'Muse', 'Grok Bot', 'Hark Pro', 'Dot'], clipboard: !window.__noclip};
}
window.pywebview = { api: new Proxy({}, { get: (t, prop) => {
  if (prop === 'then') return undefined;
  return (...args) => {
    window.__calls.push([prop, args]);
    switch (prop) {
      case 'get_config': return R(window.__cfg);
      case 'save_settings': window.__cfg.settings = JSON.parse(args[0]); return R(window.__cfg);
      case 'list_sessions': return R(window.__sessions);
      case 'get_active_tab': return R({sid: 's1'});
      case 'read_output': case 'plugin_sidebar_badges': return R('');
      case 'list_plugin_panels': return R([]);
      case 'bots_state': return R(window.__bots);
      case 'get_saved_bridge': case 'get_saved_line_bridge': return R('null');
      case 'get_bridge_status': return R({exists: false});
      case 'get_line_bridge_status': return R({exists: false});
      case 'stt_status': return R({backend: 'auto', local: {ready: false}, plugin: {ready: false, path: ''}, remote: {ready: false, endpoints: []}});
      case 'stt_get_providers': return R([]);
      case 'get_api_server_info': return R({enabled: false, running: false, host: '127.0.0.1', port: 8765, token: '', docs_url: ''});
      case 'get_status_hooks_info': return R({installed: false, installed_count: 0, total: 2});
      case 'connect_list': return R({success: true, services: [], clis: []});
      case 'marketplace_list': return R({plugins: []});
      case 'even_panel_state': return R(panelState());
      case 'even_panel_open': window.__opened.push(args[0]); return R(['download', 'ios', 'admin_dns', 'app'].includes(args[0]) ? {ok: true} : {ok: false, code: 'bad_target', error: ''});
      case 'even_panel_set_lan': window.__lan = args[0] === true; return R({ok: true, lan: window.__lan});
      case 'even_panel_copy_url': { const r = panelState().urls.find(u => u.id === args[0]); if (!r) return R({ok: false, code: 'gone', error: ''});
        window.__clipboard = r.url; return R({ok: true}); }
      case 'even_panel_copy_token': if (window.__noclip) return R({ok: false, code: 'no_clipboard', error: 'no clipboard tool'});
        window.__clipboard = TOKEN; return R({ok: true});
      case 'even_panel_regenerate': if (window.__noclip) return R({ok: false, code: 'no_clipboard', error: 'no clipboard tool'});
        window.__clipboard = TOKEN; return R({ok: true});
      case 'even_panel_create': {
        if (window.__noclip) return R({ok: false, code: 'no_clipboard', error: 'no clipboard tool'});
        const name = String(args[0] || '').trim();
        if (!name) return R({ok: false, code: 'name_empty', error: ''});
        if (window.__conns.some(c => c.name.toLowerCase() === name.toLowerCase())) return R({ok: false, code: 'name_taken', error: ''});
        if (!args[2].length) return R({ok: false, code: 'no_bots', error: ''});
        window.__conns = window.__conns.concat([{id: 'n' + window.__conns.length + 'abc', name, mode: args[1], last_used: 0,
          allow: args[2].map(r => ({role: r, label: BOTLIST.find(b => b.role === r).label}))}]);
        window.__clipboard = TOKEN; return R({ok: true, id: 'x'}); }
      case 'even_panel_set_bots': { if (!args[1].length) return R({ok: false, code: 'no_bots', error: ''});
        window.__conns = window.__conns.map(c => c.id === args[0] ? Object.assign({}, c, {allow: args[1].map(r => ({role: r, label: BOTLIST.find(b => b.role === r).label}))}) : c);
        return R({ok: true}); }
      case 'even_panel_remove': window.__conns = window.__conns.filter(c => c.id !== args[0]); return R({ok: true});
      default: return R('{}');
    }
  };
}})};
"""


def build_stub(lang, on=False, ts=None):
    cfg = {"settings": {"language": lang, "sidebar_open": True, "ui_style": "cli", "experimental_bots": True, "experimental_even_agent": on},
           "presets": [{"name": "Claude", "cmd": CLAUDE, "icon": "C"}], "agent_roster": {},
           "idle_reaper": {"enabled": False, "idle_sec": 1800, "summary_grace_sec": 120}}
    return STUB % {"cfg": json.dumps(cfg), "sessions": json.dumps(SESSIONS), "bots": json.dumps(BOTS_STATE), "ts": json.dumps(TS_IP),
                   "lans": json.dumps([LAN1, LAN2]), "botlist": json.dumps(BOTS), "token": json.dumps(TOKEN),
                   "tsstate": json.dumps(ts or {"state": "running", "magicdns": True})}


def open_page(browser, lang, on=False, ts=None):
    page = browser.new_page(viewport={"width": 1180, "height": 1500}, device_scale_factor=2)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(build_stub(lang, on, ts))
    page.goto((HERE / "web" / "index.html").as_uri())
    page.wait_for_function("document.querySelectorAll('#sidebar-sessions .sb-item[data-sid]').length >= 2", timeout=20000)
    page.wait_for_timeout(500)
    return page, errors


def open_advanced(page):
    if not page.evaluate("document.getElementById('modal-settings').classList.contains('open')"):
        page.click("#btn-settings")
        page.wait_for_selector("#modal-settings.open")
    page.click('#settings-tabs-bar [data-tab="advanced"]')
    page.wait_for_timeout(300)


def panel_calls(page):
    return [c for c in page.evaluate("window.__calls") if c[0].startswith("even_panel_")]


def count(page, name):
    return len([c for c in page.evaluate("window.__calls") if c[0] == name])


def shoot(page, name, lang, enabled):
    """The Even row and its panel (the settings window's own scroll lifted so the whole panel is in one picture)."""
    if not enabled:
        return
    SHOTS.mkdir(exist_ok=True)
    page.add_style_tag(content="#modal-settings .modal { height: auto !important; max-height: none !important; overflow: visible !important; }"
                               " #modal-settings .settings-tab-panel { overflow: visible !important; }"
                               " #modal-settings { align-items: flex-start !important; padding-top: 24px; overflow: auto; }")
    page.set_viewport_size({"width": 1180, "height": 2300})
    page.wait_for_timeout(400)
    row = page.locator("#setting-even-agent").locator("xpath=ancestor::div[contains(@class,'sx-row')][1]").bounding_box()
    pan = page.locator("#even-panel")
    box = pan.bounding_box() if pan.is_visible() else None
    bottom = (box["y"] + box["height"]) if box else (row["y"] + row["height"])
    clip = {"x": row["x"] - 14, "y": row["y"] - 6, "width": row["width"] + 28, "height": bottom - row["y"] + 16}
    page.screenshot(path=str(SHOTS / f"even-panel-{name}-{lang}.png"), clip=clip)


def dialog_text(page):
    page.wait_for_selector(".sf-dialog .sf-dialog-msg")
    return page.inner_text(".sf-dialog .sf-dialog-msg")


def dialog_click(page, ok):
    page.click(".sf-dialog .btn-primary" if ok else ".sf-dialog .btn-ghost")
    page.wait_for_timeout(250)


def toast(page):
    return page.inner_text(".ev-toast") if page.locator(".ev-toast").count() and page.locator(".ev-toast").is_visible() else ""


def run(browser, engine, lang, shots):
    zh = lang == "zh-TW"
    tag = "zh" if zh else "en"
    W = (lambda zh_, en_: zh_ if zh else en_)
    print(f"[{engine}/{tag}] switch off: no panel, no even_panel_* call")
    page, errors = open_page(browser, lang)
    open_advanced(page)
    check("the panel is not shown", not page.locator("#even-panel").is_visible())
    if engine == "chromium" and zh:
        page.wait_for_timeout(5800)
        check("…and nothing is asked of Python, not even after the poll interval", panel_calls(page) == [], panel_calls(page))
    shoot(page, "off", tag, shots)
    row_hint = page.inner_text("#settings-panel-advanced [data-i18n='evenAgentHint']")
    check("the row's hint says connections can be added and copied here (no longer terminal only)",
          ("下面" in row_hint) if zh else ("below" in row_hint), row_hint)

    print(f"[{engine}/{tag}] switch on: status, URL rows, the LAN rows dimmed")
    page.click("#setting-even-agent")
    page.wait_for_selector("#even-panel .ev-url")
    page.wait_for_timeout(400)
    check("the panel is shown", page.locator("#even-panel").is_visible())
    check("the status line: running, on Tailscale, with the port",
          W("在 Tailscale 上接收", "listening on Tailscale") in page.inner_text("#ev-status") and "18790" in page.inner_text("#ev-status")
          and "LAN" not in page.inner_text("#ev-status") and "區網" not in page.inner_text("#ev-status"), page.inner_text("#ev-status"))
    rows = page.evaluate("[...document.querySelectorAll('#ev-urls .ev-url')].map(r => [r.dataset.evUrl, r.dataset.state, r.classList.contains('dim')])")
    check("five rows: Tailscale IP and name, two LAN IPs, the .local name", [r[0] for r in rows] == ["ts_ip", "ts_name", "lan_ip:" + LAN1, "lan_ip:" + LAN2, "lan_name"], rows)
    check("Tailscale rows are usable; the three LAN rows are dimmed",
          [r[2] for r in rows] == [False, False, True, True, True] and rows[0][1] == rows[1][1] == "usable", rows)
    chips = page.evaluate("[...document.querySelectorAll('#ev-urls .ev-url')].map(r => r.querySelector('.ev-chip').textContent)")
    check("chips: 可用 on Tailscale, 區網接收未開 on LAN", chips == [W("可用", "Ready")] * 2 + [W("區網接收未開", "Local network receiving is off")] * 3, chips)
    check("the full URL is selectable text on each row",
          page.inner_text(f'[data-ev-url="ts_ip"] .ev-uval') == f"http://{TS_IP}:18790/v1/chat/completions"
          and page.evaluate("getComputedStyle(document.querySelector('.ev-uval')).userSelect") in ("text", "auto"))
    check("a dimmed row's copy button still works", page.locator('[data-ev-url="lan_name"] [data-act="copy-url"]').is_enabled())
    check("the hint line under the rows names the iPhone's Tailscale app, the same Wi-Fi and sleep",
          all(w in page.inner_text("#even-panel [data-w=urlsHint]") for w in ((("Tailscale App", "Wi-Fi", "睡眠")) if zh else (("Tailscale app", "Wi-Fi", "asleep")))))
    check("the helper is collapsed", page.evaluate("document.getElementById('ev-help').open") is False)
    page.click('[data-ev-url="lan_name"] [data-act="copy-url"]')
    page.wait_for_timeout(300)
    copied = [c for c in page.evaluate("window.__calls") if c[0] == "even_panel_copy_url"]
    check("copy URL asks Python with the row id, and a toast says so", copied and copied[-1][1] == ["lan_name"] and toast(page) != "", (copied, toast(page)))
    shoot(page, "on", tag, shots)

    print(f"[{engine}/{tag}] the LAN switch asks first")
    page.click("#ev-lan")
    msg = dialog_text(page)
    check("the confirm warns that the local network is plain HTTP",
          (("區網是不加密的 HTTP：同一個 Wi-Fi 上的人看得到你說的話和 token。只在信任的網路上打開。" == msg) if zh else
           ("plain HTTP" in msg and "Wi-Fi" in msg)), msg)
    if shots:
        SHOTS.mkdir(exist_ok=True)
        page.locator(".sf-dialog-box").screenshot(path=str(SHOTS / f"even-panel-lan-confirm-{tag}.png"))
    dialog_click(page, False)
    check("Cancel: nothing is changed", count(page, "even_panel_set_lan") == 0 and not page.evaluate("document.getElementById('ev-lan').classList.contains('on')"))
    page.click("#ev-lan")
    dialog_text(page)
    dialog_click(page, True)
    page.wait_for_timeout(500)
    check("OK: even_panel_set_lan(true), the switch is on, the LAN rows are no longer dimmed and say usable",
          [c[1] for c in page.evaluate("window.__calls") if c[0] == "even_panel_set_lan"] == [[True]]
          and page.evaluate("document.getElementById('ev-lan').classList.contains('on')")
          and page.evaluate("[...document.querySelectorAll('#ev-urls .ev-url')].every(r => !r.classList.contains('dim') && r.dataset.state === 'usable')")
          and W("在 Tailscale 和區網上接收", "Tailscale and the local network") in page.inner_text("#ev-status"))
    page.click("#ev-lan")
    page.wait_for_timeout(500)
    check("turning it off asks nothing and calls set_lan(false)",
          not page.locator(".sf-dialog").count() and [c[1] for c in page.evaluate("window.__calls") if c[0] == "even_panel_set_lan"][-1] == [False])

    print(f"[{engine}/{tag}] connections")
    check("a row: name, mode, bots, last used",
          "Office Mac" in page.inner_text(".ev-conn") and W("即時", "Live") in page.inner_text(".ev-conn")
          and "Alpha Bot, Beta Bot" in page.inner_text(".ev-conn") and W("分鐘前", "min ago") in page.inner_text(".ev-conn"), page.inner_text(".ev-conn"))
    shoot(page, "connection", tag, shots)
    page.click('[data-act="copy-token"]')
    page.wait_for_timeout(300)
    check("copy token: asks Python, a toast says it is copied, the page never gets the token",
          count(page, "even_panel_copy_token") == 1 and toast(page) == W("token 已複製", "Token copied") and TOKEN not in page.content()
          and TOKEN not in page.inner_text("body"), toast(page))
    page.click('[data-act="regen"]')
    check("regenerate asks first with the exact words",
          dialog_text(page) == W("舊 token 會失效，眼鏡要重新貼新的", "The old token stops working; the glasses need the new one pasted."))
    dialog_click(page, False)
    check("…Cancel calls nothing", count(page, "even_panel_regenerate") == 0)
    page.click('[data-act="regen"]')
    dialog_text(page)
    dialog_click(page, True)
    page.wait_for_timeout(300)
    check("…OK regenerates; the toast says the new token is copied; still no token in the page",
          count(page, "even_panel_regenerate") == 1 and TOKEN not in page.content() and toast(page) != "")
    page.click('[data-act="bots"]')
    page.wait_for_timeout(200)
    boxes = page.evaluate("[...document.querySelectorAll('.ev-editor input')].map(i => [i.value, i.checked])")
    check("bots it may call: a checkbox per local bot, the current ones ticked", boxes == [["alpha", True], ["beta", True], ["gamma", False]], boxes)
    page.uncheck('.ev-editor input[value="alpha"]')
    page.uncheck('.ev-editor input[value="beta"]')
    page.click('[data-act="bots-save"]')
    page.wait_for_timeout(300)
    check("none ticked: refused (at least one), the editor stays", toast(page) == W("至少要選一個 bot。", "Pick at least one bot.") and page.locator(".ev-editor").count() == 1, toast(page))
    page.check('.ev-editor input[value="gamma"]')
    page.click('[data-act="bots-save"]')
    page.wait_for_timeout(400)
    check("one ticked: saved, the row now lists it", "Gamma Bot" in page.inner_text(".ev-conn") and page.locator(".ev-editor").count() == 0, page.inner_text(".ev-conn"))

    print(f"[{engine}/{tag}] the add form")
    check("the name placeholder is neutral", page.get_attribute("#ev-new-name", "placeholder") == "Office Mac")
    page.fill("#ev-new-name", "Travel Phone")
    page.check('#ev-new-bots input[value="alpha"]')
    page.check('#ev-new-bots input[value="beta"]')
    shoot(page, "create-form", tag, shots)
    page.click('[data-act="create"]')
    page.wait_for_timeout(400)
    made = [c[1] for c in page.evaluate("window.__calls") if c[0] == "even_panel_create"]
    check("create sends the name, the mode (live by default) and the bots", made == [["Travel Phone", "live", ["alpha", "beta"]]], made)
    check("the toast: token copied, paste it into the Even app's Token field",
          toast(page) == W("token 已複製，貼到 Even App 的 Token 欄", "Token copied. Paste it into the Even app's Token field."), toast(page))
    check("the new connection is listed, the form is cleared, no token in the page",
          page.locator(".ev-conn").count() == 2 and page.input_value("#ev-new-name") == "" and TOKEN not in page.content())
    page.fill("#ev-new-name", "travel phone")
    page.check('#ev-new-bots input[value="alpha"]')
    page.click('[data-act="create"]')
    page.wait_for_timeout(300)
    check("a taken name: refused with its words, nothing added", toast(page) == W("已經有同名的連線了。", "A connection with that name already exists.") and page.locator(".ev-conn").count() == 2, toast(page))
    page.select_option("#ev-new-mode", "readonly")
    page.wait_for_timeout(200)
    check("read-only mode: the bots become a one-of choice", page.evaluate("[...document.querySelectorAll('#ev-new-bots input')].every(i => i.type === 'radio')"))
    page.select_option("#ev-new-mode", "live")

    print(f"[{engine}/{tag}] no clipboard tool")
    page.evaluate("window.__noclip = true")
    page.fill("#ev-new-name", "No Clip")
    page.check('#ev-new-bots input[value="beta"]')
    page.click('[data-act="create"]')
    page.wait_for_timeout(300)
    check("the error says there is no clipboard tool, nothing is shown instead",
          toast(page) == W("這台電腦找不到剪貼簿工具，沒辦法複製 token。", "No clipboard tool was found on this computer, so the token cannot be copied.")
          and page.locator(".ev-conn").count() == 2 and TOKEN not in page.content(), toast(page))
    page.click('[data-act="copy-token"]')
    page.wait_for_timeout(300)
    check("copy token: the same error", "token" in toast(page).lower() and TOKEN not in page.content())
    page.evaluate("window.__noclip = false")

    print(f"[{engine}/{tag}] delete")
    page.click('.ev-conn:nth-of-type(2) [data-act="remove"]')
    check("delete asks first", "Travel Phone" in dialog_text(page))
    dialog_click(page, False)
    check("…Cancel keeps it", page.locator(".ev-conn").count() == 2 and count(page, "even_panel_remove") == 0)
    page.click('.ev-conn:nth-of-type(2) [data-act="remove"]')
    dialog_text(page)
    dialog_click(page, True)
    page.wait_for_timeout(400)
    check("…OK removes it", page.locator(".ev-conn").count() == 1 and count(page, "even_panel_remove") == 1)

    print(f"[{engine}/{tag}] the helper")
    page.click("#ev-help > summary")
    page.wait_for_timeout(200)
    body = page.inner_text("#ev-helpbody")
    check("three lines: name (with the reserved names), URL, token", len(page.locator("#ev-helpbody li").all()) == 3 and "Even Agent" in body and "Muse" in body and "Dot" in body, body)
    shoot(page, "helper", tag, shots)

    print(f"[{engine}/{tag}] polling: every 5 s while visible, none once the settings window is closed")
    n0 = count(page, "even_panel_state")
    page.wait_for_timeout(5800)
    n1 = count(page, "even_panel_state")
    check("while the panel is visible the state is asked again after about 5 s", n1 > n0, (n0, n1))
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    if page.evaluate("document.getElementById('modal-settings').classList.contains('open')"):
        page.evaluate("document.getElementById('modal-settings').classList.remove('open')")
    page.wait_for_timeout(400)
    n2 = count(page, "even_panel_state")
    page.wait_for_timeout(5800)
    check("closed: nothing is asked any more", count(page, "even_panel_state") == n2, (n2, count(page, "even_panel_state")))
    check("no page errors", not errors, errors)
    page.close()

    print(f"[{engine}/{tag}] the switch was on at start; turning it off hides the panel")
    page, errors = open_page(browser, lang, on=True)
    open_advanced(page)
    page.wait_for_selector("#even-panel .ev-url")
    check("on at start: the panel is there", page.locator("#even-panel").is_visible())
    page.click("#setting-even-agent")
    page.wait_for_timeout(300)
    check("switch off: the panel is gone", not page.locator("#even-panel").is_visible())
    n = count(page, "even_panel_state")
    page.wait_for_timeout(5800) if engine == "chromium" and zh else None
    check("…and the state is no longer asked", count(page, "even_panel_state") == n)
    check("no page errors", not errors, errors)
    page.close()


def run_guide(browser, engine, lang, shots):
    """The Tailscale install / connect guide at the top of the panel, one state at a time (the stand-in's `tailscale` block)."""
    zh = lang == "zh-TW"
    tag = "zh" if zh else "en"
    W = (lambda zh_, en_: zh_ if zh else en_)
    print(f"[{engine}/{tag}] Tailscale guide: missing")
    page, errors = open_page(browser, lang, on=True, ts={"state": "missing", "magicdns": False})
    open_advanced(page)
    page.wait_for_selector("#ev-ts .ev-step")
    steps = page.evaluate("[...document.querySelectorAll('#ev-ts .ev-step')].map(s => [s.dataset.step, s.classList.contains('done'), s.classList.contains('cur')])")
    check("three steps; step 1 is the current one, nothing is done", steps == [["1", False, True], ["2", False, False], ["3", False, False]], steps)
    txt = page.inner_text("#ev-ts")
    check("the step titles and buttons (install / sign in and connect / iPhone, download page, open Tailscale, App Store page, check again)",
          all(w in txt for w in (("這台電腦安裝 Tailscale", "登入並連上", "iPhone 也裝 Tailscale", "打開下載頁", "打開 Tailscale", "打開 App Store 頁", "重新偵測") if zh else
                                 ("Install Tailscale on this computer", "Sign in and connect", "Install Tailscale on the iPhone too", "Open the download page",
                                  "Open Tailscale", "Open the App Store page", "Check again"))), txt)
    check("the sign-in hint: the account you will also use on the iPhone",
          W("你也會在 iPhone 上用的那個帳號", "the account you will also use on the iPhone") in txt, txt)
    check("the iPhone step says: App Store, same account, VPN on",
          all(w in txt for w in (("App Store", "同一個帳號", "VPN") if zh else ("App Store", "same account", "VPN"))), txt)
    check("the guide is above the URL rows", page.evaluate("document.getElementById('ev-ts').compareDocumentPosition(document.getElementById('ev-urls')) & Node.DOCUMENT_POSITION_FOLLOWING") > 0)
    have_qr = page.evaluate("typeof qrcode === 'function'")
    check("the QR of the App Store link is drawn when the page's QR library is there, and is simply left out when it is not (no error)",
          (page.locator('#ev-ts [data-step="3"] .ev-qr svg').count() == 1) if have_qr else (page.locator("#ev-ts .ev-qr").count() == 0), have_qr)
    for oid, label in (("download", W("打開下載頁", "Open the download page")), ("app", W("打開 Tailscale", "Open Tailscale")), ("ios", W("打開 App Store 頁", "Open the App Store page"))):
        page.click(f'#ev-ts [data-open="{oid}"]')
        page.wait_for_timeout(120)
    check("the buttons send fixed ids to even_panel_open, nothing else", page.evaluate("window.__opened") == ["download", "app", "ios"], page.evaluate("window.__opened"))
    check("no URL is in any even_panel_open call", all(c[1] in (["download"], ["app"], ["ios"], ["admin_dns"]) for c in page.evaluate("window.__calls") if c[0] == "even_panel_open"))
    check("no MagicDNS hint while Tailscale is missing", not page.locator("#ev-magic").is_visible())
    shoot(page, "ts-missing", tag, shots)

    print(f"[{engine}/{tag}] Tailscale guide: needs sign-in, then Check again")
    page.evaluate("window.__ts = {state: 'needs_login', magicdns: false}")
    n = count(page, "even_panel_state")
    page.click('#ev-ts [data-act="redetect"]')
    page.wait_for_timeout(500)
    forced = [c[1] for c in page.evaluate("window.__calls") if c[0] == "even_panel_state"]
    check("Check again asks the state again with force=true", count(page, "even_panel_state") > n and forced[-1] == [True], forced[-3:])
    steps = page.evaluate("[...document.querySelectorAll('#ev-ts .ev-step')].map(s => [s.dataset.step, s.classList.contains('done'), s.classList.contains('cur')])")
    check("step 1 is now done (✓), step 2 is the current one",
          steps == [["1", True, False], ["2", False, True], ["3", False, False]] and page.inner_text('#ev-ts [data-step="1"] .ev-num') == "✓", steps)
    check("the step 2 text says Tailscale is installed but not signed in",
          W("還沒登入", "not signed in") in page.inner_text('#ev-ts [data-step="2"]'), page.inner_text('#ev-ts [data-step="2"]'))
    shoot(page, "ts-needs-login", tag, shots)
    page.evaluate("window.__ts = {state: 'stopped', magicdns: false}")
    page.click('#ev-ts [data-act="redetect"]')
    page.wait_for_timeout(400)
    check("stopped: step 2 says it is not connected",
          W("還沒連上", "not connected") in page.inner_text('#ev-ts [data-step="2"]') and page.locator('#ev-ts [data-step="1"].done').count() == 1)

    print(f"[{engine}/{tag}] Tailscale guide: running collapses to one line")
    page.evaluate("window.__ts = {state: 'running', magicdns: true}")
    page.click('#ev-ts [data-act="redetect"]')
    page.wait_for_timeout(400)
    check("one line: Tailscale is connected ✓, with the iPhone reminder",
          W("Tailscale 已連上 ✓", "Tailscale is connected ✓") in page.inner_text("#ev-ts summary") and "iPhone" in page.inner_text("#ev-ts summary"), page.inner_text("#ev-ts summary"))
    check("collapsed by default: the steps are not visible, and there is no MagicDNS hint",
          page.evaluate("document.getElementById('ev-tsrun').open") is False and not page.locator("#ev-ts .ev-step").first.is_visible()
          and not page.locator("#ev-magic").is_visible())
    shoot(page, "ts-running", tag, shots)
    page.click("#ev-tsrun > summary")
    page.wait_for_timeout(200)
    check("it expands again: steps 1 and 2 are ✓, the iPhone step is current, with its App Store button",
          page.evaluate("[...document.querySelectorAll('#ev-ts .ev-step')].map(s => s.classList.contains('done'))") == [True, True, False]
          and page.locator('#ev-ts [data-step="3"] [data-open="ios"]').is_visible())
    shoot(page, "ts-running-open", tag, shots)
    page.evaluate("window.__ts = {state: 'running', magicdns: true}")
    page.click('#ev-ts [data-act="redetect"]')
    page.wait_for_timeout(300)
    check("a redraw keeps it expanded", page.evaluate("document.getElementById('ev-tsrun').open") is True)

    print(f"[{engine}/{tag}] Tailscale guide: running without MagicDNS")
    page.click("#ev-tsrun > summary")                      # collapse it again so the picture shows the usual one line
    page.evaluate("window.__ts = {state: 'running', magicdns: false}")
    page.click('#ev-ts [data-act="redetect"]') if page.locator('#ev-ts [data-act="redetect"]').is_visible() else page.evaluate("SFEven.refresh()")
    page.wait_for_timeout(400)
    check("the hint with its button shows",
          page.locator("#ev-magic").is_visible() and W("到 Tailscale 管理頁打開 MagicDNS", "MagicDNS on the Tailscale admin page") in page.inner_text("#ev-magic")
          and page.locator('#ev-magic [data-open="admin_dns"]').is_visible(), page.inner_text("#ev-magic"))
    page.click('#ev-magic [data-open="admin_dns"]')
    page.wait_for_timeout(150)
    check("the button opens the admin DNS page by id", page.evaluate("window.__opened")[-1] == "admin_dns")
    shoot(page, "ts-no-magicdns", tag, shots)
    check("no page errors", not errors, errors)
    page.close()

    print(f"[{engine}/{tag}] a state without a Tailscale block shows no guide")
    page, errors = open_page(browser, lang, on=True)
    page.evaluate("window.__ts = null")
    open_advanced(page)
    page.evaluate("SFEven.refresh()")
    page.wait_for_timeout(400)
    check("no guide and no hint", not page.locator("#ev-ts").is_visible() and not page.locator("#ev-magic").is_visible())
    check("no page errors", not errors, errors)
    page.close()


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP  tests_even_panel_ui.py（沒裝 playwright）")
        return 0
    with sync_playwright() as pw:
        engines = []
        for engine in ("chromium", "webkit"):
            try:
                getattr(pw, engine).launch().close()
                engines.append(engine)
            except Exception as e:                       # webkit is optional: `playwright install webkit`
                print(f"SKIP  {engine}: {str(e).splitlines()[0][:80]}")
        for engine in engines:
            browser = getattr(pw, engine).launch()
            try:
                for lang in ("zh-TW", "en"):
                    run(browser, engine, lang, shots=(engine == engines[-1]))
                    run_guide(browser, engine, lang, shots=(engine == engines[-1]))
            finally:
                browser.close()
    print(f"\n{passed} passed, {failed} failed")
    if failed:
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
