"""voice_tab_switch: 「切到 X 分頁」 heard by ShellBot itself in voice mode. Which sentences ask for one of ShellBot's
tabs, which tab, when it asks instead of guessing, and what it leaves to the AI (apps, positions, everything else).

中文摘要：聲控切分頁比對器的測試：同音字對得上、接近就問不猜、App 名和一般操作句交給 AI、回答「第二個」「都不是」。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import voice_tab_switch as V  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


TABS = [("s1", "X9總編輯"), ("s2", "研究"), ("s3", "專案系統"), ("s4", "專案助理"), ("s5", "日程管家"),
        ("s6", "QA檢查員"), ("s7", "lint bot"), ("s8", "地端主機"), ("s9", "dev box"), ("s10", "電腦維護")]
APPS = ["Google Chrome", "Safari", "Finder", "Notes", "備忘錄", "System Settings", "Terminal"]
HAS_PINYIN = V.sounds("總") == ("zong",)


def kind(text):
    d = V.decide(text, TABS, APPS)
    return None if d is None else d["kind"], d


print("== pinyin")
check("macOS gives pinyin without tones (the sound comparison depends on it)", HAS_PINYIN or sys.platform != "darwin",
      V.sounds("總編輯"))
check("Latin letters stay one word, lowercased", V.sounds("QA測") [:1] == ("qa",), V.sounds("QA測"))

print("== switch: one tab, clearly")
k, d = kind("你切到宗編集那個分葉好不好")
if HAS_PINYIN:
    check("same sound, other characters, the leading Latin part left out, 「那個分葉」 for 分頁: switch to it",
          k == "switch" and d["sid"] == "s1" and d["score"] >= V.HIGH, d)
check("its own name: switch", kind("切到研究分頁")[1] == {"kind": "switch", "sid": "s2", "label": "研究", "score": 1.0},
      kind("切到研究分頁"))
k, d = kind("跳到地端主機")
check("no 「分頁」 needed after 跳到", k == "switch" and d["sid"] == "s8", d)
if HAS_PINYIN:
    k, d = kind("切到第端主機")
    check("「第」 for 「地」 (di for de: one letter off) still switches", k == "switch" and d["sid"] == "s8", d)
k, d = kind("切到日程")
check("切到 and a whole part of a tab's name: switch", k == "switch" and d["sid"] == "s5" and d["score"] == V.PART, d)
k, d = kind("打開日程管家")
check("打開 and the whole name: switch", k == "switch" and d["sid"] == "s5" and d["score"] == 1.0, d)
k, d = kind("打開日程分頁")
check("打開 … 分頁 and a part of the name: switch (「分頁」 says it is a tab)", k == "switch" and d["sid"] == "s5", d)
k, d = kind("切到QA分頁")
check("a Latin part of the name with 「分頁」", k == "switch" and d["sid"] == "s6", d)
k, d = kind("切到lint")
check("the first word of a Latin name", k == "switch" and d["sid"] == "s7", d)
k, d = kind("看一下研究那邊")
check("看一下 … 那邊", k == "switch" and d["sid"] == "s2", d)
k, d = kind("麻煩你幫我換到研究的分頁吧")
check("fillers before and particles after", k == "switch" and d["sid"] == "s2", d)

print("== ask: unsure, never guess")
k, d = kind("你切到阿迪斯公的分頁")
check("切到, a Chinese name like no tab, and 「分頁」: asks which, with two choices (a real question, not a yes on one guess)",
      k == "ask" and len(d["choices"]) >= 2, d)
k, d = kind("然後你幫我點阿迪斯公的分頁。")
check("點 … 分頁 with a name like no tab: asked or the AI's, never a switch", k in ("ask", None), d)
k, d = kind("切到專案分頁")
check("two tabs share the part said: asks between them",
      k == "ask" and [c[0] for c in d["choices"]][:2] == ["s3", "s4"], d)
check("the question names them, and how to say neither",
      V.ask_line(d["choices"], True) == "要切到哪個分頁？「專案系統」還是「專案助理」（都不是就說「不是」）", V.ask_line(d["choices"], True))
check("…and in English", V.ask_line(d["choices"], False) == "Which tab? “專案系統” or “專案助理” (say “no” if neither)",
      V.ask_line(d["choices"], False))
k, d = kind("幫我點一般分頁")
check("點 an app's own tab (「一般」 in a settings window): asked or the AI's, never a switch (「不是」 hands it to the AI)",
      k in ("ask", None), d)

print("== not ours: the AI gets it as before")
for text, why in [("請切換到我的句面，。", "a name like no tab, without 「分頁」"),
                  ("主貿。", "no switching verb"),
                  ("你幫我切到Crom嗎", "an app's name, written wrong"),
                  ("切到 Chrome", "an app's name"),
                  ("切到備忘錄", "an app's Chinese name"),
                  ("切到 YouTube 那個分頁", "a browser tab's name, nothing like ours"),
                  ("切到第二個分頁", "a position: in a browser it is the browser's tab"),
                  ("切到下一頁", "a direction"),
                  ("把視窗切到左邊", "切到 in the middle of a sentence"),
                  ("幫我打開 Chrome 搜尋天氣", "an operation"),
                  ("點一下送出按鈕", "a click"),
                  ("打開記事本", "an app nobody listed"),
                  ("打開日程表", "打開 something near a tab's name, without 「分頁」"),
                  ("開新分頁", "the browser's new tab: one character is no name"),
                  ("打開新的分頁", "the same, said longer"),
                  ("幫我開一個新分頁", "the same"),
                  ("打開設定分頁", "打開 … 分頁, a name like no tab: the app's own tab"),
                  ("看一下電腦", "看一下 and a part of a tab's name: not enough"),
                  ("打開日程", "打開 and a part of a tab's name: not enough"),
                  ("幫我把研究報告存起來", "a tab's name inside an ordinary sentence"),
                  ("看一下 Finder", "Finder"),
                  ("", "nothing")]:
    check(f"{text!r}: {why}", kind(text)[0] is None, kind(text))

print("== the answer to the question")
ch = [("s3", "專案系統"), ("s4", "專案助理")]
check("「第二個」", V.answer("第二個", ch) == ch[1], V.answer("第二個", ch))
check("「前面那個」", V.answer("前面那個", ch) == ch[0], V.answer("前面那個", ch))
check("a part of one name", V.answer("系統", ch) == ch[0], V.answer("系統", ch))
check("a part of one name, with 「那個」", V.answer("助理那個", ch) == ch[1], V.answer("助理那個", ch))
check("「切到專案助理」 as the answer", V.answer("切到專案助理", ch) == ch[1], V.answer("切到專案助理", ch))
check("「都不是」 and 「不是。」 say neither", V.answer("都不是", ch) == "cancel" and V.answer("不是。", ch) == "cancel")
check("「好」 does not pick one of two", V.answer("好", ch) is None)
check("「好」 confirms the only one", V.answer("好", ch[:1]) == ch[0])
check("an ordinary sentence is no answer", V.answer("幫我打開 Chrome", ch) is None, V.answer("幫我打開 Chrome", ch))

print("== the bar")
check("screen and voice are two things", V.view_line("研究", "操作分頁", True) == "畫面：研究｜語音仍給：操作分頁")
check("…in English", V.view_line("Research", "Ops", False) == "Screen: Research | voice still goes to: Ops")

print(f"\nResults: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
