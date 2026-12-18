"""Voice mode: 「切到研究分頁」 said aloud switches the screen to one of ShellBot's own tabs, without the AI.

ShellBot hears it itself (the AI is never asked to operate ShellBot, which stays on the helper's blocked list), brings
its window to the front and selects that tab; what is said next still goes to the same voice target. This module is
the pure part: does a sentence ask for a tab, which one, or is it unsure (then one question, never a guess).

* A sentence asks for a tab when it starts with a switching verb (切到 / 切換到 / 換到 / 跳到 / 打開 / 看一下 …, after
  fillers such as 「然後你幫我」) and ends, optionally, with 「分頁」 / tab / bot / 那邊 (and the particles 「好不好」, 「吧」 …).
* The name is compared with each tab's name and its parts (「X9總編輯」 → 「總編輯」) by sound: speech engines write a name
  wrong in a way that sounds the same (「宗編集那個分葉」), so both go through Mandarin pinyin (macOS's own transform,
  no tones) before they are compared. Elsewhere, or if the transform fails, the characters are compared as they are.
* One clear match: switch. Two close, or a match not good enough: ask 「要切到哪個分頁？A 還是 B」 and read the next
  sentence as the answer. A name that is an app's (「切到 Chrome」) or nothing like a tab: not ours, the AI gets it as
  any other sentence. Positions and directions (「第二個分頁」, 「下一頁」) are left to the AI too: in a browser they mean
  the browser's tabs.

中文摘要：聲控時說「切到 X 分頁」由 ShellBot 自己切畫面，不經過 AI。名字用拼音比對（辨識常寫成同音字），只有一個明確
對上才切；接近或不夠準就問一句「A 還是 B」，不猜；App 名、對不上、第幾個分頁都照舊交給 AI。
"""
import os
import re
import sys
import time
from difflib import SequenceMatcher
from functools import lru_cache

HIGH = 0.85            # a switch needs this score…
MARGIN = 0.10          # …and this lead over the next tab
ASK_EXPLICIT = 0.45    # 「…分頁」 said: ask when the best tab is at least this close
ASK_STRONG = 0.60      # 切到 / 換到 without 「分頁」: ask only when this close (else it may be an app or a place)
APP_PASS = 0.75        # an app's name this close (and closer than any tab): the AI's, not ours
ANSWER_MIN = 0.60      # the reply to the question names one of the choices this well
ASK_TTL_S = 30.0       # the next sentence answers the question only within this long

_PUNCT = re.compile(r"[\s，。、！？；：,.!?;:\"'“”‘’「」『』（）()《》〈〉…~～\-—_/\\]+")
_LEAD = re.compile(r"^(?:然後|然后|那麼|那么|那就|那|好的|好|請你|请你|請|请|麻煩你|麻烦你|麻煩|麻烦|可以|你|妳|幫我|帮我|"
                   r"幫忙|帮忙|給我|给我|再|就|先|現在|现在)+")
_TAIL = re.compile(r"(?:好不好|好嗎|好吗|可以嗎|可以吗|行嗎|行吗|謝謝|谢谢|一下|吧|嗎|吗|嘛|呢|啦|喔|哦|啊|了)+$")
_STRONG = ("切換到", "切换到", "切換去", "切换去", "切到", "切去", "換到", "换到", "跳到", "跳去", "轉到", "转到")
_WEAK = ("打開", "打开", "看一下", "看看", "點開", "点开", "點", "点", "開", "开", "去")
_SUFFIX = re.compile(r"(?:的|那個|那个|這個|这个)?(?:分頁|分页|分葉|分叶|分業|分业|分夜|頁籤|页签|標籤|标签|tab|bot|那邊|那边)$",
                     re.IGNORECASE)
_HEAD = re.compile(r"^(?:那個|那个|這個|这个)")
_PLACE = re.compile(r"^(?:第?[一二三四五六七八九十兩两0-9]+個?|[上下前後后]一?[個个頁页]|最[後后左右]一?[個个]?|"
                    r"左邊|左边|右邊|右边|上面|下面|這裡|这里|那裡|那里|這|这|那)$")
_FIRST = re.compile(r"(?:第一|一個|前面|前者|上面|^a$|左邊|左边)", re.IGNORECASE)
_SECOND = re.compile(r"(?:第二|兩個|两个|後面|后面|後者|后者|^b$|右邊|右边)", re.IGNORECASE)
_THIRD = re.compile(r"(?:第三|^c$)", re.IGNORECASE)
_YES = re.compile(r"^(?:對|对|是|是的|好|好的|沒錯|没错|要|嗯|對對|对对|ok|yes)$", re.IGNORECASE)
_NO = re.compile(r"^(?:不要|不用|不是|不是啦|算了|取消|都不是|都不要|沒有|没有|no)$", re.IGNORECASE)


@lru_cache(maxsize=1)
def _transform():
    """macOS's Han-to-Latin transliteration, or None (another system, or Foundation missing)."""
    if sys.platform != "darwin":
        return None
    try:
        from Foundation import NSString
    except Exception:
        return None

    def run(text):
        out = NSString.stringWithString_(text).stringByApplyingTransform_reverse_("Han-Latin; Latin-ASCII", False)
        return str(out) if out is not None else text
    return run


@lru_cache(maxsize=512)
def sounds(text: str) -> tuple:
    """`text` as a tuple of sounds: each Chinese character's pinyin without tones, each run of Latin letters or
    digits as one lowercased word. Without the transform, each character stands for itself."""
    text = _PUNCT.sub(" ", text or "").strip()
    out = []
    for run in re.findall(r"[A-Za-z0-9]+|[^\sA-Za-z0-9]+", text):
        if re.fullmatch(r"[A-Za-z0-9]+", run):
            out.append(run.lower())
            continue
        tr = _transform()
        latin = ""
        if tr is not None:
            try:
                latin = tr(run)
            except Exception:
                latin = ""
        out.extend(latin.lower().split() if latin and latin != run else list(run))
    return tuple(out)


def aliases(label: str) -> list:
    """The ways a tab may be called: its name, and its name without a leading or trailing Latin part
    (「X9總編輯」 → 「總編輯」, 「QA檢查員」 → 「檢查員」); a part shorter than two characters is not a name."""
    label = (label or "").strip()
    out = [label] if label else []
    for part in (re.sub(r"^[A-Za-z0-9 _-]+", "", label), re.sub(r"[A-Za-z0-9 _-]+$", "", label)):
        part = part.strip()
        if len(part) >= 2 and part not in out:
            out.append(part)
    return out


PART = 0.90            # the name is a whole part of a tab's name (「日程」 of 「日程管家」): good, short of exact


def _within(q: tuple, s: tuple) -> bool:
    """`q` is a run of `s`'s sounds: two or more of them, or one word of Latin letters (「lint」 of 「lint bot」)."""
    if len(q) >= len(s) or not (len(q) >= 2 or q[0].isascii() and len(q[0]) >= 2 and len(s[0]) > 1):
        return False
    return any(s[i:i + len(q)] == q for i in range(len(s) - len(q) + 1))


def similarity(name: str, label: str) -> float:
    """0…1: how close a spoken name sounds to a tab's name, the best over its aliases. Letters of the sounds are
    compared (「de」 and 「di」 differ by one), as are whole sounds; a whole part of the name scores PART."""
    q = sounds(name)
    if not q:
        return 0.0
    best = 0.0
    for a in aliases(label):
        s = sounds(a)
        if not s:
            continue
        if s == q:
            return 1.0
        best = max(best, SequenceMatcher(None, "".join(q), "".join(s)).ratio(), SequenceMatcher(None, q, s).ratio(),
                   PART if _within(q, s) else 0.0)
    return best


def _clean(text: str) -> str:
    t = _PUNCT.sub("", text or "")
    for _ in range(3):
        t2 = _TAIL.sub("", _LEAD.sub("", t))
        if t2 == t:
            break
        t = t2
    return t


def parse(text: str):
    """(verb kind "strong" | "weak", the name, whether 「分頁」 or the like was said), or None when the sentence
    does not start with a switching verb."""
    t = _clean(text)
    verb = next((v for v in _STRONG if t.startswith(v)), None)
    kind = "strong"
    if verb is None:
        verb = next((v for v in _WEAK if t.startswith(v)), None)
        kind = "weak"
    if verb is None:
        return None
    rest, explicit = t[len(verb):], False
    for _ in range(2):
        m = _SUFFIX.search(rest)
        if not m or m.start() == 0 and not explicit:
            break
        rest, explicit = rest[:m.start()], True
    rest = _TAIL.sub("", _HEAD.sub("", rest))
    return kind, rest, explicit


def decide(text: str, tabs, apps=()):
    """What a sentence of voice mode asks of ShellBot's tabs. `tabs`: [(sid, name)], `apps`: app names.

    {"kind": "switch", "sid", "label", "score"} — one tab, clearly;
    {"kind": "ask", "choices": [(sid, label), …]} — unsure: ask which, never guess;
    None — not about ShellBot's tabs: the sentence goes to the AI as before."""
    p = parse(text)
    if p is None:
        return None
    kind, name, explicit = p
    # one character is no name (「開新分頁」, 「打開新的分頁」: the browser's new tab); a position or a direction is the AI's
    if len(name) < 2 or _PLACE.fullmatch(name):
        return None
    scored = sorted(((similarity(name, label), sid, label) for sid, label in tabs if label), key=lambda x: -x[0])
    if not scored:
        return None
    top = scored[0][0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    app = max((similarity(name, a) for a in apps if a), default=0.0)
    if app >= APP_PASS and app >= top:
        return None                                   # 「切到 Chrome」: an app, which the AI opens
    # 打開 / 看一下 / 點 without 「分頁」 is mostly about apps and pages: only a tab's whole name (or one that sounds the
    # same) switches, a part of it does not (「打開排程」, 「看一下電腦」 stay the AI's); 切到 and the like may use a part
    whole = kind == "strong" or explicit or top >= 1.0
    if whole and top >= HIGH and top - second >= MARGIN:
        return {"kind": "switch", "sid": scored[0][1], "label": scored[0][2], "score": round(top, 2)}
    floor = ASK_EXPLICIT if explicit else ASK_STRONG if kind == "strong" else None
    # 「切到阿迪斯公的分頁」: a strong verb, a Chinese name like none of ours and 「分頁」 is asked about, not guessed; the
    # answer 「不是」 hands the sentence to the AI. A Latin name like none of ours (「YouTube 那個分頁」) is the AI's at once,
    # and so is 打開 / 點 … 分頁 below ASK_EXPLICIT (「打開設定分頁」: the app's or the browser's own tab).
    if explicit and kind == "strong" and re.search(r"[\u4e00-\u9fff]", name):
        floor = 0.0
    if floor is None or top < floor:
        return None
    # a real question, never a yes/no on one weak guess: the close ones, and at least the two best
    near = [(s, sid, label) for s, sid, label in scored if s >= max(floor, top - 0.25)][:3]
    if len(near) < 2:
        near = scored[:2]
    return {"kind": "ask", "choices": [(sid, label) for _, sid, label in near], "scores": [round(s, 2) for s, _, _ in near]}


def answer(text: str, choices):
    """The reply to 「要切到哪個分頁？」: (sid, label) of the choice it names, "cancel", or None (not an answer: the
    sentence is then read as any other)."""
    bare = _PUNCT.sub("", text or "")
    if _NO.fullmatch(bare):
        return "cancel"
    if len(choices) == 1 and _YES.fullmatch(bare):
        return choices[0]
    t = _clean(text)
    if not t or not choices:
        return None
    for rx, i in ((_THIRD, 2), (_SECOND, 1), (_FIRST, 0)):
        if len(t) <= 6 and rx.search(t) and i < len(choices):
            return choices[i]
    p = parse(t)
    name = p[1] if p else t
    name = re.sub(r"(?:那個|那个|這個|这个|的)+$", "", _SUFFIX.sub("", name)) or name
    scored = sorted(((similarity(name, label), (sid, label)) for sid, label in choices), key=lambda x: -x[0])
    if scored and scored[0][0] >= ANSWER_MIN and (len(scored) == 1 or scored[0][0] - scored[1][0] >= MARGIN):
        return scored[0][1]
    return None


def ask_line(choices, zh: bool) -> str:
    """The question on the bar; 「不是」 hands the sentence to the AI."""
    names = [label for _, label in choices]
    if zh:
        return "要切到哪個分頁？" + "還是".join(f"「{n}」" for n in names) + "（都不是就說「不是」）"
    return "Which tab? " + " or ".join(f"“{n}”" for n in names) + " (say “no” if neither)"


def view_line(view: str, voice: str, zh: bool) -> str:
    """The bar's line after a switch: what is on screen and where speech still goes are two things."""
    return f"畫面：{view}｜語音仍給：{voice}" if zh else f"Screen: {view} | voice still goes to: {voice}"


_APPS = {"at": 0.0, "names": ()}


def installed_apps() -> tuple:
    """The names of the apps in the usual folders (「Google Chrome」), read at most every ten minutes: a name that is an
    app's is the AI's to open, not a tab of ours."""
    if time.time() - _APPS["at"] < 600:
        return _APPS["names"]
    names = []
    for d in ("/Applications", "/System/Applications", "/System/Applications/Utilities", os.path.expanduser("~/Applications")):
        try:
            names += [n[:-4] for n in os.listdir(d) if n.endswith(".app")]
        except OSError:
            pass
    _APPS.update(at=time.time(), names=tuple(sorted(set(names))))
    return _APPS["names"]
