#!/usr/bin/env python3
"""Public-repo 衛生守門：原始碼裡不留人名、客戶名、私人對話。

`tests_changelog_format.py` 只守 CHANGELOG，但外部讀者看得到的不只 CHANGELOG——
註解、docstring、測試 fixture 一樣是公開的。導入這支之前，repo 裡散著 80 多處
維護者的名字加日期、幾十句直接貼進來的原始 prompt（「太小了」「有點暴力」
「我很常錯頻」），還有客戶與同事的真名躺在測試資料裡。

規範同 docs/changelog-guide.md：要指涉回報來源就寫 reported in daily use／
日常使用中回報；症狀要翻成客觀描述，不要貼原話。

豁免按「長什麼樣子」判斷，不是整個檔案放行：LaunchAgent label／bundle id
（`com.<name>.*`）、姓名全稱的作者署名、inline code 與 URL。**不豁免程式字串**
——客戶名躺在 routing table 的字串裡也是外洩，那正是要抓的東西。

跑法：.venv/bin/python tests_repo_hygiene.py
"""
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
GUIDE = "docs/changelog-guide.md"

SCAN_SUFFIXES = {".py", ".js", ".html", ".md", ".sh", ".json", ".css"}
SKIP_DIRS = {".git", "node_modules", ".venv", "web/vendor", "dist", "build"}
# 這支自己與 CHANGELOG 守門都必須寫出被禁的字才能檢查，跳過它們自身。
SELF = {"tests_repo_hygiene.py", "tests_changelog_format.py"}

# 人名。維護者的名字只在「署名」處合法（README 作者欄、About 對話框、授權條款）
# ——那是姓名全稱，不是把回報者寫進註解。
PERSON_NAMES = ("Howard", "howard", "HOWARD", "Warren", "Vivian")
ATTRIBUTION_RE = re.compile(r"Howard Wu")

# 客戶／內部代號。外部讀者不該從這個 repo 讀到我們服務哪些客戶。
CLIENT_NAMES = ("台壽", "台灣人壽", "台新", "永豐", "兆豐", "凱基", "南山",
                "新光", "遠銀", "中華郵政", "精誠", "新逸", "康和")

# 口語抱怨：中文引號裡出現這些字，幾乎都是把 prompt 直接貼進來。
PROMPT_TELLS = ("好爛", "太小了", "太擠", "有點暴力", "很暴力", "壓迫",
                "我很常", "我希望", "你這樣", "沒辦法這樣", "幫我修",
                "超不正常", "修好來")

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}")
        for line in str(detail).splitlines()[:12]:
            print(f"         {line}")


def tracked_files():
    """git 追蹤的檔案＝會被推上去的檔案。沒有 git 就走檔案系統。"""
    try:
        out = subprocess.run(["git", "ls-files"], cwd=HERE, capture_output=True,
                             text=True, timeout=20)
        if out.returncode == 0 and out.stdout.strip():
            names = out.stdout.splitlines()
        else:
            raise RuntimeError("git ls-files empty")
    except Exception:
        names = [str(p.relative_to(HERE)) for p in HERE.rglob("*") if p.is_file()]
    for rel in names:
        if Path(rel).suffix not in SCAN_SUFFIXES:
            continue
        if any(rel == d or rel.startswith(d + "/") for d in SKIP_DIRS):
            continue
        if rel in SELF:
            continue
        p = HERE / rel
        if p.exists():
            yield rel, p


# LaunchAgent label / bundle id：`com.<name>.<something>`。這種識別字沒得改，
# 但只在這個形狀下豁免——同一個名字寫在句子裡照樣紅燈。
IDENTIFIER_RE = re.compile(r"com\.[a-z0-9_]+\.[a-z0-9_.-]*", re.I)


def prose(text):
    """剝掉識別字會合法出現的地方。程式字串**不剝**——那也是公開內容。"""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"`[^`\n]*`", " ", text)          # markdown / 註解裡的 inline code
    text = re.sub(r"https?://\S+", " ", text)
    text = IDENTIFIER_RE.sub(" ", text)
    return text


name_hits, client_hits, quote_hits = [], [], []
scanned = 0
for rel, path in tracked_files():
    try:
        raw = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        continue
    scanned += 1
    body = prose(raw)
    body = ATTRIBUTION_RE.sub(" ", body)     # 作者署名合法
    for lineno, line in enumerate(body.splitlines(), 1):
        for n in PERSON_NAMES:
            if n in line:
                name_hits.append(f"{rel}:{lineno}  {n}")
        for c in CLIENT_NAMES:
            if c in line:
                client_hits.append(f"{rel}:{lineno}  {c}")
    # 規範文件的「壞例子」必須長成壞例子的樣子，否則教不了東西。人名與客戶名
    # 在它身上照樣要守。
    if rel != GUIDE:
        for q in re.findall(r"[「『]([^」』\n]{2,40})[」』]", body):
            for t in PROMPT_TELLS:
                if t in q:
                    quote_hits.append(f"{rel}  「{q}」")

check(f"掃過 {scanned} 個 git 追蹤檔案", scanned > 20, f"只掃到 {scanned} 個")
check("原始碼不含人名", not name_hits,
      "\n".join(sorted(set(name_hits))) +
      "\n要指涉回報來源請寫 reported in daily use／日常使用中回報（見 " + GUIDE + "）")
check("原始碼不含客戶／內部代號", not client_hits,
      "\n".join(sorted(set(client_hits))) + "\n測試資料請用中性名稱")
check("引號裡沒有原始 prompt 的口語", not quote_hits,
      "\n".join(sorted(set(quote_hits))) + "\n請翻譯成客觀症狀描述")
# 排程面板（api_schedules.py、sched_view.py、web/schedules.*）與它的測試不准寫死 LaunchAgent
# label。上面的 IDENTIFIER_RE 把 `com.<name>.*` 整串豁免（bundle id 與 label 本來就沒得改），
# 結果一整份某人的排程清單——前綴、標題、哪幾個一組——就這樣躺在公開程式碼裡沒被擋。
# 對這幾個檔案把豁免收回：要列哪些 label、叫什麼、哪幾個一組，是使用者的 schedules.json
# （見 sched_view.py）；測試用 demo.* 這種示範名稱。
SCHEDULE_FILE_RE = re.compile(r"^(api_schedules\.py|sched_view\.py|web/schedules\.(js|css)|tests_sched_[a-z_]+\.(py|js))$")
LABEL_LITERAL_RE = re.compile(r"\bcom\.[A-Za-z0-9_-]+\.[A-Za-z0-9_.-]+")
label_hits, sched_files = [], 0
for rel, path in tracked_files():
    if not SCHEDULE_FILE_RE.match(rel):
        continue
    sched_files += 1
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        m = LABEL_LITERAL_RE.search(line)
        if m:
            label_hits.append(f"{rel}:{lineno}  {m.group(0)}")
check(f"排程面板的程式與測試（{sched_files} 個檔案）不寫死 LaunchAgent label", sched_files >= 5 and not label_hits,
      "\n".join(label_hits) + "\n前綴、標題、分組是使用者的 schedules.json（見 sched_view.py）；測試請用 demo.* 示範名稱"
      if label_hits else f"只掃到 {sched_files} 個排程檔案（檔名規則對不上？）")
check("…這條規則認得 label，放過示範名稱",
      bool(LABEL_LITERAL_RE.search("x = 'com.example.job'")) and not LABEL_LITERAL_RE.search("demo.backup demo.punch-in"))
# 私有／CGNAT 位址。這是公開 repo：文件或程式裡一個看起來像某台真實主機的內網位址
# （RFC 1918：10/8、172.16/12、192.168/16；CGNAT：100.64/10，Tailscale 用的就是這段），
# 等於把那個人的網路拓樸貼出來。要舉例就用保留給文件的範圍（RFC 5737：192.0.2/24、
# 198.51.100/24、203.0.113/24；RFC 3849 的 IPv6 2001:db8::/32）。
# 放行的長相：後面接 `/前綴長度`、主機位元全為 0 的網段常數（例如描述 Tailscale 網段本身的那個；
# 帶前綴的主機位址，例如介面位址寫成 …5/24，照樣算）、0.0.0.0、
# 迴路位址、文件範圍——它們本來就不屬於上面四段。輸出只印「檔:行」，不印位址。
_OCT = r"(\d{1,3})"
IPV4_RE = re.compile(r"(?<![\w.])" + r"\.".join([_OCT] * 4) + r"(?![\w])(?!\.\d)(/\d{1,2})?")


def is_private_or_cgnat(a, b):
    return a == 10 or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168) or (a == 100 and 64 <= b <= 127)


def _is_network(octets, prefix):
    """True for a range written with its prefix (host bits all zero); a host in CIDR form (an interface
    address such as …5/24) is still a host and still counts."""
    if prefix > 32:
        return False
    value = (octets[0] << 24) | (octets[1] << 16) | (octets[2] << 8) | octets[3]
    return value & ((1 << (32 - prefix)) - 1) == 0


def private_hits(text):
    """[(lineno, n)]:the lines of `text` that hold n private / CGNAT addresses written as one host."""
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        n = 0
        for m in IPV4_RE.finditer(line):
            octets = [int(m.group(i)) for i in (1, 2, 3, 4)]
            if max(octets) > 255:                         # not an address (a version string)
                continue
            if m.group(5) and _is_network(octets, int(m.group(5)[1:])):     # a range such as 100.64.0.0/10, not a host
                continue
            if is_private_or_cgnat(octets[0], octets[1]):
                n += 1
        if n:
            out.append((lineno, n))
    return out


# 刻意要有私有／CGNAT 位址的測試資料：解析 `ifconfig` 輸出找 Tailscale 位址的那一段，值必須落在
# 100.64/10 才測得到。檔名 -> 允許的位址個數（超過就是新的位址混進來，要看過）。
PRIVATE_IP_ALLOWED = {
    "tests_frame_link.py": 3,
}


def tracked_text_files():
    """Every git-tracked file that reads as UTF-8, whatever its suffix (a .yml, an .sh, a plist)."""
    try:
        out = subprocess.run(["git", "ls-files"], cwd=HERE, capture_output=True, text=True, timeout=20)
        names = out.stdout.splitlines() if out.returncode == 0 and out.stdout.strip() else []
    except Exception:
        names = []
    for rel in names:
        if any(rel == d or rel.startswith(d + "/") for d in SKIP_DIRS):
            continue
        try:
            yield rel, (HERE / rel).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue


ip_hits, ip_per_file = [], {}
for rel, text in tracked_text_files():
    found = private_hits(text)
    count = sum(n for _, n in found)
    if count and count <= PRIVATE_IP_ALLOWED.get(rel, 0):
        continue
    for lineno, n in found:
        ip_hits.append(f"{rel}:{lineno}")
        ip_per_file[rel] = ip_per_file.get(rel, 0) + n
check("沒有私有／CGNAT 位址（RFC 1918、100.64/10）寫在公開 repo 裡", not ip_hits,
      "\n".join(ip_hits) + "\n改成文件保留範圍（例如 192.0.2.10）或拿掉；刻意的測試資料請加進 PRIVATE_IP_ALLOWED")


def _ip(*parts):
    return ".".join(str(p) for p in parts)


check("…這條規則認得私有與 CGNAT 位址（含寫成 CIDR 的主機位址）",
      bool(private_hits("host " + _ip(10, 1, 2, 3))) and bool(private_hits("x=" + _ip(172, 16, 0, 1)))
      and bool(private_hits(_ip(172, 31, 255, 254))) and bool(private_hits("(" + _ip(192, 168, 0, 9) + ":8000)"))
      and bool(private_hits(_ip(100, 64, 0, 1))) and bool(private_hits(_ip(100, 127, 255, 254)))
      and bool(private_hits(_ip(192, 168, 1, 5) + "/24")) and bool(private_hits(_ip(100, 101, 2, 3) + "/10")))
check("…放行網段常數、文件範圍、0.0.0.0、迴路、公開位址與版本字串",
      not any(private_hits(t) for t in (
          _ip(100, 64, 0, 0) + "/10", _ip(10, 0, 0, 0) + "/8", _ip(172, 16, 0, 0) + "/12", _ip(192, 168, 0, 0) + "/16",
          _ip(192, 168, 1, 0) + "/24",
          _ip(192, 0, 2, 10), _ip(198, 51, 100, 7), _ip(203, 0, 113, 9), _ip(0, 0, 0, 0), _ip(127, 0, 0, 1),
          _ip(8, 8, 8, 8), _ip(100, 63, 0, 1), _ip(100, 128, 0, 1), _ip(172, 15, 0, 1), _ip(172, 32, 0, 1),
          _ip(192, 169, 0, 1), _ip(10, 0, 19041, 1), "v" + _ip(10, 4, 5) + " build", "1." + _ip(10, 1, 2, 3) + ".9")))
check("…而且輸出只有「檔:行」（不含位址）", all(re.fullmatch(r"[^\s:]+:\d+", h) for h in ip_hits) or not ip_hits)
check("…允許清單裡的檔案真的在 repo 裡，也真的需要它（沒用到就刪掉）",
      all(any(rel == f and sum(n for _, n in private_hits(t)) > 0 for rel, t in tracked_text_files()) for f in PRIVATE_IP_ALLOWED))

check(f"規範文件存在（{GUIDE}）", (HERE / GUIDE).exists())
# AI 代理人（例如 superpowers 這類工作流程）會把自己的工作計畫、規格寫在 docs/superpowers/ 底下：
# 任務清單、本機路徑、怎麼回報給誰。那是寫它的那台電腦上的筆記，不是文件；.gitignore 擋一般的
# add，這裡擋 `add -f` 和任何副檔名。
AGENT_WORK_DIRS = ("docs/superpowers/", ".superpowers/")


def agent_work_files(names):
    return [n for n in names if n.startswith(AGENT_WORK_DIRS)]


try:
    _all = subprocess.run(["git", "ls-files"], cwd=HERE, capture_output=True, text=True,
                          timeout=20).stdout.splitlines()
except Exception:
    _all = []
work_hits = agent_work_files(_all)
check("沒有追蹤 AI 代理人的工作計畫（docs/superpowers/、.superpowers/）", not work_hits,
      "\n".join(work_hits[:12]) + "\n用 git rm --cached 拿掉；推過的話要連歷史一起改寫")
check("…這條規則認得計畫檔，放過一般文件",
      agent_work_files(["docs/superpowers/plans/x.md", ".superpowers/a.json", "docs/index.html",
                        "docs/superpowers-guide.md"]) == ["docs/superpowers/plans/x.md", ".superpowers/a.json"])

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
