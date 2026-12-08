#!/usr/bin/env python3
"""一鍵判讀 in the real page: the 「可能是交付物」 group of the right-hand list. The Python side is the REAL backend (deliverables.py,
deliv_judge.py, office_deliverables.py, api_deliverables.py over a temp state.db and temp files, through playwright's
expose_function); the primary bot is a stand-in that records the ONE message it is sent and answers with `sfctl deliver judge`.

  - the group has the button 「一鍵判讀」; a file offered to two people is one row before anything is pressed
  - pressing it: the result line says what was done for the person (duplicates, files gone), the button waits and the group says
    「判讀中…（主要 bot）」, ONE message went to the primary bot
  - as the answers arrive (the rail's poll) each row gets a chip 「建議收下」 / 「建議忽略」 with its reason, and 「照建議處理（收下 N、忽略 M）」 shows;
    while the triage is still running that button waits and says why (its title), and it comes back once every answer is in
  - applying them: the keeps are accepted (the desk), the skips ignored, a row with no suggestion stays; the rows' own buttons stay
  - no primary bot: the clean-up only, and the line says why
  - English and Japanese words; nothing spills sideways; no console error; no demo secret reaches the page
Demo data only. Headless Chromium and WebKit when playwright has it.
Screenshots (Chromium): qa-shots/deliv-judge-*.png. Run: .venv/bin/python tests_deliverables_judge_ui.py
"""
import copy
import json
import os
import pathlib
import sys
import tempfile
import time
import types
from unittest.mock import MagicMock

HERE = pathlib.Path(__file__).resolve().parent
TMP = pathlib.Path(tempfile.mkdtemp(prefix="sf-deliv-judge-ui-"))
HOME = TMP / "home"
HOME.mkdir()
os.environ.setdefault("SHELLFRAME_TESTS", "1")
os.environ["SHELLFRAME_PROMPT_LANG"] = "zh"
os.environ["SHELLFRAME_STATE_DIR"] = str(TMP / "state")
sys.modules.setdefault("webview", MagicMock())
sys.path.insert(0, str(HERE))

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP  tests_deliverables_judge_ui.py（沒裝 playwright）")
    sys.exit(0)

_src = (HERE / "tests_office_board_ui.py").read_text(encoding="utf-8")
H = types.ModuleType("office_board_harness")
H.__file__ = str(HERE / "tests_office_board_ui.py")
exec(compile(_src[:_src.index("\ndef run(")], H.__file__, "exec"), H.__dict__)   # its stand-in Python side and helpers, not its run

import api_deliverables  # noqa: E402
import api_office_objects  # noqa: E402
import api_tasks  # noqa: E402
import deliverables as dv  # noqa: E402
import office_objects as oo  # noqa: E402
import state_store as ss  # noqa: E402

SHOTS = H.SHOTS
DB = TMP / "state.db"
ss.db_path = lambda: DB
NOW = time.time()
ROSTER = H.ROSTER
SECRETS = ["hunter22", "s3cretpw", "abc123xyz"]
SENT, LOG = [], []
ENG, RES, TAB = ("bot", "eng", ROSTER["eng"]["label"]), ("bot", "res", ROSTER["res"]["label"]), ("tab", "s702@1002", "示範臨時分頁")


class Main:
    IS_WIN = False
    _tmux_bin = staticmethod(lambda: None)
    load_config = staticmethod(lambda: {"agent_roster": ROSTER})


api_deliverables.main = Main


def make(rel, data="示範內容\n", age=60):
    p = HOME / "示範專案" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    os.utime(p, (NOW - age, NOW - age))
    return p


def cand(owner, path, source, at):
    return dv.add(owner[0], owner[1], owner[2], str(path), title=path.name, origin="auto", source=source, state="candidate", now=NOW - at, home=HOME)["id"]


R = {}


def seed():
    """Twelve guessed files: one offered to two people (a copy), two whose file has gone, and nine real ones."""
    for f in TMP.glob("state.db*"):
        f.unlink()
    ss._ready.clear()
    SENT.clear(); LOG.clear(); R.clear()
    HOST._deliv_judge_last = None
    weekly = make("報告/示範週報.md", "# 週報\n")
    R["weekly_eng"] = cand(ENG, weekly, f"週報整理好了，存在 {weekly}，請看第 3 點。", 900)
    R["weekly_res"] = cand(RES, weekly, f"也把週報放在 {weekly}。", 300)
    for n, nm in enumerate(("暫存輸出.json.bak.txt", "中途紀錄.txt")):
        p = make("tmp/" + nm)
        R[f"gone{n}"] = cand(ENG, p, f"跑完的暫存在 {p}。", 800 - n)
        p.unlink()
    rows = [("keep1", ENG, "報告/示範測試報告.pdf", b"%PDF-1.4\n%%EOF\n", "測試報告在"), ("keep2", ENG, "簡報/示範提案簡報.pptx", b"PK\x03\x04", "提案簡報做好了，在"),
            ("keep3", RES, "資料/示範市場數字.xlsx", b"PK\x03\x04", "市場數字整理在"), ("skip1", ENG, "tmp/中間轉檔.csv", "a,b\n", "轉檔的中間結果放在"),
            ("skip2", RES, "log/執行紀錄.txt", "log\n", "完整紀錄在"), ("skip3", TAB, "tmp/暫存截圖.png", b"\x89PNG\r\n", "截圖暫存在"),
            ("none1", ENG, "資料/示範競品整理.html", "<p>x</p>", "競品整理在"), ("none2", RES, "匯出/示範匯出包.zip", b"PK", "打包好了，在"),
            ("none3", TAB, "草稿/示範備忘.md", "x", "備忘寫在")]
    for i, (k, owner, rel, data, say) in enumerate(rows):
        p = make(rel, data)
        R[k] = cand(owner, p, f"{say} {p}。", 700 - i * 40)


class Host(api_deliverables.DeliverablesApiMixin, api_office_objects.OfficeObjectsApiMixin, api_tasks.TasksApiMixin):
    def __init__(self):
        self.sessions = {"s700": types.SimpleNamespace(_custom_label="示範秘書長", _spawn_ts=1000.0, alive=True, _tmux_name=None)}
        self.primary = ("chief", "s700", "示範秘書長")

    def _bots_role_of(self, sid, cfg=None):
        return "eng" if sid == "s701" else ""

    def _bots_enabled(self):
        return True

    def _bots_primary_tab(self, cfg=None):
        return self.primary

    def _bots_primary_tabs(self, cfg=None):
        return [self.primary] if self.primary[0] else []

    def _bots_tab_gone(self, sid):
        return False

    def delegate_task(self, role, task, from_sid=""):
        SENT.append(("woken", task))
        return {"success": True}

    def _tidy_send(self, sid, label, text, what="tidy"):
        SENT.append((sid, text))
        return {"success": True, "queued": False}

    def _tidy_spawn(self, fn):
        fn()

    def _deliv_live_tabs(self):
        return {"s700": "1000", "s701": "1001", "s702": "1002", "s703": "1003"}

    def _deliv_tab_labels(self):
        return {"s700": "示範秘書長", "s701": "示範工程師", "s702": "示範臨時分頁", "s703": "示範終端機"}

    def _oo_ctx(self, lang):
        return oo.Ctx(lang, live_tabs=self._deliv_live_tabs, tab_labels=self._deliv_tab_labels, roster=lambda: ROSTER,
                      judge=self._deliv_judge, deliv=lambda: {"home": HOME})

    _deliv_ctx = _oo_ctx

    def open_local_file(self, path):
        return json.dumps({"success": True})

    def bot_answers(self, keep, skip, why="示範理由"):
        """The primary bot's answers, one `sfctl deliver judge` each."""
        for k in keep:
            self._deliv_sfctl({"action": "judge", "from_sid": "s700", "id": str(R[k]), "verdict": "keep", "reason": f"{why}：使用者要的成果"})
        for k in skip:
            self._deliv_sfctl({"action": "judge", "from_sid": "s700", "id": str(R[k]), "verdict": "skip", "reason": f"{why}：中間產物"})


HOST = Host()
TASKS_BASE = copy.deepcopy(H.TASKS)


def py_call(name, args_json):
    args = json.loads(args_json)
    if name == "tasks_overview":
        out = json.dumps(dict(TASKS_BASE, deliverables=HOST._deliv_overview()), ensure_ascii=False)
    else:
        out = getattr(HOST, name)(*args)
    LOG.append(out)
    return out


PATCH = """
if (window.top === window) {
  const base = window.pywebview.api;
  window.pywebview.api = new Proxy({}, { get: (t, prop) => {
    if (prop === 'then') return undefined;
    if (String(prop).startsWith('office_object') || prop === 'deliverables_act' || prop === 'tasks_overview') return (...a) => window.py_call(String(prop), JSON.stringify(a));
    return base[prop];
  }});
}
"""
base_url = [""]


def new_page(browser, errors, lang="zh-TW", width=1500, height=900):
    cfg = copy.deepcopy(H.CFG)
    cfg["settings"].update({"experimental_office": False, "ui_style": "chat", "language": lang})
    cfg["settings"].pop("pending_rail", None)
    H.CFG = cfg
    page = browser.new_page(viewport={"width": width, "height": height})
    page.on("pageerror", lambda e: errors.append(f"pageerror {e}"))
    page.on("console", lambda m: errors.append(f"console {m.text}") if m.type == "error" else None)
    page.expose_function("py_call", py_call)
    page.add_init_script(H.stub())
    page.add_init_script(PATCH)
    page.goto(base_url[0] + "/index.html")
    page.wait_for_selector("#sb-footer-row", timeout=20000)
    page.wait_for_function("window.SFBoard && window.SFDeliv && window.__sfHost", timeout=20000)
    page.wait_for_function("document.body.classList.contains('sf-chat-shown')", timeout=10000)
    page.wait_for_timeout(600)
    if not page.evaluate("SFPending.state().drawer || SFPending.state().docked"):
        page.click("#pend-cap")                                 # a narrow window: the list is a drawer
        page.wait_for_timeout(400)
    page.wait_for_function("document.querySelectorAll('#pend-deliv .sfd-row.cand').length > 0", timeout=15000)
    return page


def cands(page):
    return page.evaluate("""() => [...document.querySelectorAll('#pend-deliv .sfd-row.cand')].map(r => ({
      title: r.querySelector('.sfd-t b').textContent, chip: (r.querySelector('.sfd-st.sug') || {}).textContent || '', why: (r.querySelector('.sfd-why') || {}).textContent || '',
      by: (r.querySelector('.sfd-by') || {}).textContent || '', tip: (r.querySelector('.sfd-st.sug') || {}).title || ''}))""")


def head_n(page):
    return page.evaluate("document.querySelector('#pend-deliv .sfd-grp.cand .sfd-gh b.plain').textContent")


def text_of(page, sel):
    return page.evaluate("(s) => { const e = document.querySelector(s); return e ? e.textContent.trim() : null; }", sel)


def repoll(page):
    page.evaluate("SFBoard.poll()")
    page.wait_for_timeout(700)


def spill(page):
    return page.evaluate("""() => { const p = document.getElementById('pend-deliv').getBoundingClientRect();
      return document.documentElement.scrollWidth > document.documentElement.clientWidth + 1
        || [...document.querySelectorAll('#pend-deliv .sfd-grp.cand *')].some(e => { const b = e.getBoundingClientRect(); return b.width > 0 && (b.right > p.right + 1 || b.left < p.left - 1); }); }""")


def shot(page, name):
    el = page.query_selector("#pend-deliv .sfd-grp.cand") or page.query_selector("#pend-deliv")
    el.scroll_into_view_if_needed()
    page.wait_for_timeout(200)
    page.screenshot(path=str(SHOTS / name), clip=None)


def run(browser, base, engine):
    tag = f"[{engine}]"
    shoot = engine == "chromium"
    base_url[0] = base
    errors = []

    print(f"{tag} the group before anything is pressed")
    seed()
    HOST.primary = ("chief", "s700", "示範秘書長")
    page = new_page(browser, errors)
    btn = page.query_selector('#pend-deliv button[data-dact="judge"]')
    check("the group has a 「一鍵判讀」 button", btn is not None and btn.inner_text().strip() == "一鍵判讀", btn and btn.inner_text())
    check("a file offered to two people is one row (13 guessed rows, 12 distinct files)", head_n(page) == "12", head_n(page))
    titles = [c["title"] for c in cands(page)]
    check("…it appears once in the shown rows", titles.count("示範週報.md") == 1, titles)
    check("no suggestion chips and no 照建議處理 yet", not any(c["chip"] for c in cands(page)) and page.query_selector('#pend-deliv button[data-dact="apply"]') is None)
    check("the 「一鍵判讀」 button is not disabled and nothing says 判讀中", not btn.is_disabled() and page.query_selector("#pend-deliv .sfd-judging") is None)
    if shoot:
        shot(page, "deliv-judge-1-button-zh.png")

    print(f"{tag} pressing it: clean-up at once, ONE message, 判讀中")
    page.click('#pend-deliv button[data-dact="judge"]')
    page.wait_for_selector("#pend-deliv .sfd-grp.cand .sfd-msg", timeout=8000)
    page.wait_for_timeout(600)
    line = text_of(page, "#pend-deliv .sfd-grp.cand .sfd-msg")
    check("the result line says what was done for the person", "已忽略 1 件重複、2 件檔案已不在" in line and "已請 示範秘書長 判讀 10 件" in line, line)
    check("ONE message went to the primary bot, listing the ten that remain and none of the ignored", len(SENT) == 1 and SENT[0][0] == "s700"
          and SENT[0][1].count("\n#") == 10 and "暫存輸出" not in SENT[0][1] and "示範週報.md" in SENT[0][1], SENT)
    check("…with no path outside the home folder and no secret", str(TMP) not in SENT[0][1] and "/Users/" not in SENT[0][1] and "judge <編號> keep" in SENT[0][1])
    j = text_of(page, "#pend-deliv .sfd-judging")
    check("the group says 「判讀中…（主要 bot）」 and the button waits", j and j.startswith("判讀中…（主要 bot）") and page.query_selector('#pend-deliv button[data-dact="judge"]').is_disabled(), j)
    check("the count is the deduplicated one after the clean-up (ten)", head_n(page) == "10", head_n(page))
    check("the rows are still there to decide by hand (收下 / 忽略 on each)", page.evaluate("[...document.querySelectorAll('#pend-deliv .sfd-row.cand')].every(r => r.querySelector('[data-dact=accept]') && r.querySelector('[data-dact=dismiss]'))"))
    check("nothing spills sideways", not spill(page))
    if shoot:
        shot(page, "deliv-judge-2-judging-zh.png")

    print(f"{tag} the answers arrive: chips and 照建議處理")
    HOST.bot_answers(["keep1", "keep2", "keep3"], ["skip1", "skip2", "skip3"])
    repoll(page)
    rows = {c["title"]: c for c in cands(page)}
    check("a kept one shows 建議收下 with its reason (title and short line)", rows["示範測試報告.pdf"]["chip"] == "建議收下" and "使用者要的成果" in rows["示範測試報告.pdf"]["why"] and "使用者要的成果" in rows["示範測試報告.pdf"]["tip"], rows.get("示範測試報告.pdf"))
    check("a skipped one shows 建議忽略", rows["中間轉檔.csv"]["chip"] == "建議忽略" and "中間產物" in rows["中間轉檔.csv"]["why"], rows.get("中間轉檔.csv"))
    check("the row shows who suggested it (small muted line)", "建議者：示範秘書長" in rows["示範測試報告.pdf"]["by"] and "建議者：" in rows["中間轉檔.csv"]["by"],
          (rows.get("示範測試報告.pdf"), rows.get("中間轉檔.csv")))
    check("a row with no answer has no chip", rows["示範競品整理.html"]["chip"] == "")
    apply = page.query_selector('#pend-deliv button[data-dact="apply"]')
    check("the group shows 「照建議處理（收下 3、忽略 3）」", apply is not None and apply.inner_text().strip() == "照建議處理（收下 3、忽略 3）", apply and apply.inner_text())
    check("while the triage is still running the button waits, and its title says a triage is running",
          apply.is_disabled() and "判讀" in (apply.get_attribute("title") or ""), apply.get_attribute("title"))
    if shoot:
        shot(page, "deliv-judge-3-suggestions-zh.png")

    print(f"{tag} the last answers arrive: 照建議處理 comes back")
    HOST.bot_answers(["weekly_res"], ["none1", "none2", "none3"])
    repoll(page)
    apply = page.query_selector('#pend-deliv button[data-dact="apply"]')
    check("nothing is awaited any more, so the button works and has no waiting title",
          apply is not None and not apply.is_disabled() and not apply.get_attribute("title") and page.query_selector("#pend-deliv .sfd-judging") is None,
          apply and apply.get_attribute("title"))

    print(f"{tag} 照建議處理")
    page.click('#pend-deliv button[data-dact="apply"]')
    page.wait_for_function("document.querySelectorAll('#pend-deliv .sfd-row.cand').length === 0", timeout=8000)
    page.wait_for_timeout(500)
    line = text_of(page, "#pend-deliv .sfd-msg")
    check("the line says what was taken and ignored", line == "已收下 4 件、忽略 6 件。", line)
    check("every row that had a suggestion was applied: the group is empty", page.query_selector("#pend-deliv .sfd-grp.cand") is None)
    desk = page.evaluate("[...document.querySelectorAll('#pend-deliv .sfd-row:not(.cand) .sfd-t b')].map(b => b.textContent)")
    check("the accepted ones are on the desk (the new papers in the rail), the ignored ones nowhere", all(n in desk for n in ("示範測試報告.pdf", "示範提案簡報.pptx", "示範市場數字.xlsx", "示範週報.md")) and "中間轉檔.csv" not in desk, desk)
    check("the button 照建議處理 is gone with the suggestions", page.query_selector('#pend-deliv button[data-dact="apply"]') is None)
    check("no suggestion is left in the store for what was decided", not dv.suggestions())
    if shoot:
        shot(page, "deliv-judge-4-applied-zh.png")
    check("no console error", not errors, errors[:5])
    check("no secret reached the page", not any(s in a for a in LOG for s in SECRETS))
    page.close()

    print(f"{tag} the rows' own buttons still work, and a hand decision clears a suggestion")
    seed()
    page = new_page(browser, errors)
    page.click('#pend-deliv button[data-dact="judge"]')
    page.wait_for_selector("#pend-deliv .sfd-judging", timeout=8000)
    HOST.bot_answers(["keep1"], ["skip1"])
    repoll(page)
    row = page.query_selector('#pend-deliv .sfd-row.cand:has-text("中間轉檔.csv")')
    row.query_selector("[data-dact=accept]").click()                            # the person overrules the suggestion
    page.wait_for_timeout(800)
    check("accepting by hand overrules the suggestion and clears it", dv.get(R["skip1"])["state"] == "new" and R["skip1"] not in dv.suggestions())
    apply = page.query_selector('#pend-deliv button[data-dact="apply"]')
    check("the group's count follows (收下 1、忽略 0)", apply is not None and apply.inner_text().strip() == "照建議處理（收下 1、忽略 0）", apply and apply.inner_text())
    page.close()

    print(f"{tag} no primary bot: the clean-up only, and why")
    seed()
    HOST.primary = ("", "", "")
    page = new_page(browser, errors)
    page.click('#pend-deliv button[data-dact="judge"]')
    page.wait_for_selector("#pend-deliv .sfd-grp.cand .sfd-msg", timeout=8000)
    line = text_of(page, "#pend-deliv .sfd-grp.cand .sfd-msg")
    check("the line says what was cleaned and that there is no AI judgment because there is no primary bot", "已忽略 1 件重複、2 件檔案已不在" in line and "沒有 AI 判讀" in line and "主要 bot" in line and not SENT, line)
    check("no 判讀中, and the button is still usable", page.query_selector("#pend-deliv .sfd-judging") is None and not page.query_selector('#pend-deliv button[data-dact="judge"]').is_disabled())
    if shoot:
        shot(page, "deliv-judge-5-no-primary-zh.png")
    page.close()
    HOST.primary = ("chief", "s700", "示範秘書長")

    print(f"{tag} English")
    seed()
    page = new_page(browser, errors, lang="en")
    b = page.query_selector('#pend-deliv button[data-dact="judge"]')
    check("the button says Judge all", b and b.inner_text().strip() == "Judge all", b and b.inner_text())
    page.click('#pend-deliv button[data-dact="judge"]')
    page.wait_for_selector("#pend-deliv .sfd-judging", timeout=8000)
    line = text_of(page, "#pend-deliv .sfd-grp.cand .sfd-msg")
    check("the result line is in English", line.startswith("Ignored 1 duplicate(s), 2 whose file is gone.") and "Asked" in line and "to judge 10" in line, line)
    check("the group says Judging… (primary bot)", text_of(page, "#pend-deliv .sfd-judging").startswith("Judging… (primary bot)"))
    HOST.bot_answers(["keep1", "keep2"], ["skip1"])
    repoll(page)
    chips = sorted({c["chip"] for c in cands(page) if c["chip"]})
    check("chips and the apply button in English", chips == ["Suggest: ignore", "Suggest: take"]
          and page.query_selector('#pend-deliv button[data-dact="apply"]').inner_text().strip() == "Follow the suggestions (take 2, ignore 1)", chips)
    check("the row shows who suggested it in English", all("Suggested by 示範秘書長" == c["by"] for c in cands(page) if c["by"]) and any(c["by"] for c in cands(page)),
          [c["by"] for c in cands(page)])
    if shoot:
        shot(page, "deliv-judge-6-suggestions-en.png")
    check("no console error", not errors, errors[:5])
    page.close()

    print(f"{tag} Japanese")
    seed()
    page = new_page(browser, errors, lang="ja")
    b = page.query_selector('#pend-deliv button[data-dact="judge"]')
    check("the button is Japanese", b and b.inner_text().strip() == "まとめて判定", b and b.inner_text())
    page.click('#pend-deliv button[data-dact="judge"]')
    page.wait_for_selector("#pend-deliv .sfd-judging", timeout=8000)
    check("the judging line and the result line are Japanese", text_of(page, "#pend-deliv .sfd-judging").startswith("判定中…（メインボット）")
          and "重複1件" in text_of(page, "#pend-deliv .sfd-grp.cand .sfd-msg") and "を見送りました。" in text_of(page, "#pend-deliv .sfd-grp.cand .sfd-msg"), text_of(page, "#pend-deliv .sfd-grp.cand .sfd-msg"))
    HOST.bot_answers(["keep1"], ["skip1"])
    repoll(page)
    check("the apply button is Japanese", page.query_selector('#pend-deliv button[data-dact="apply"]').inner_text().strip() == "提案どおりに処理（受け取る1件・見送る1件）")
    check("the row shows who suggested it in Japanese", any("が提案しました" in c["by"] for c in cands(page) if c["by"]), [c["by"] for c in cands(page)])
    check("no console error", not errors, errors[:5])
    page.close()

    print(f"{tag} a narrow window (900): nothing spills")
    seed()
    page = new_page(browser, errors, width=900, height=800)
    page.click('#pend-deliv button[data-dact="judge"]')
    page.wait_for_selector("#pend-deliv .sfd-judging", timeout=8000)
    HOST.bot_answers(["keep1", "keep2"], ["skip1"])
    repoll(page)
    check("at 900 the group (button, line, chips, 照建議處理) stays inside the drawer and nothing scrolls sideways", not spill(page)
          and page.query_selector('#pend-deliv button[data-dact="apply"]') is not None)
    if shoot:
        shot(page, "deliv-judge-7-drawer-900-zh.png")
    page.close()
    check("no console error at the end", not errors, errors[:5])


SHOTS.mkdir(exist_ok=True)
srv = H.serve()
base = f"http://127.0.0.1:{srv.server_port}"
with sync_playwright() as pw:
    try:
        for engine in ("chromium", "webkit"):
            try:
                browser = getattr(pw, engine).launch()
            except Exception as e:                       # webkit is optional: `playwright install webkit`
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
