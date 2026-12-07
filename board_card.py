"""The cards the person opens on the board themselves (web/board_new.js, js_api `task_user_create`).

Until now only bots created tasks (`sfctl task add`). The board's 「＋ 開卡」 form lets the person write one: a title (the
only required part), a longer detail, who gets it, a token budget as a share of the weekly quota, a due time, how urgent it
is and what counts as done. This module is the part with no I/O (api_tasks.py reads and writes, state_store.py keeps):

  - `parse_form`: the form's JSON checked server-side and turned into what `state_store.add` takes (title required and at
    most 200 characters, detail at most 8000, budget 0 to 100, a due time that parses, an owner that is exactly a local
    bot's name); anything wrong is a `Refused` with a code and a sentence in both languages
  - `is_own`, `decorate`: a card the person opened is marked `origin == 'board'` in the store; `decorate` is what the page
    and the phone read (no `detail` in a list row, `own`, `budget_used`, `budget_over`)
  - `used_since_start`, `used_pct`: the weekly-quota difference between two readings of the same account in the same
    weekly window, rounded, and None whenever the two cannot be compared (so the page says so instead of guessing)
  - `card_lines`, `announce_text`: the words a bot reads (`sfctl task show`, its wake-up brief, the one line an awake bot
    is handed when the card is made)

The budget is only stored, shown and handed over: nothing here stops a bot.
"""
from datetime import datetime

import sf_lang
import state_store as ss

_ = sf_lang.pick
ORIGIN = "board"
TITLE_MAX = ss.TITLE_MAX            # 200
DETAIL_MAX = ss.DETAIL_MAX          # 8000
DONE_WHEN_MAX = ss.DONE_WHEN_MAX    # 200
BRIEF_DETAIL = 400                  # how much of the detail a wake-up brief carries (the rest: `sfctl task show N`)
WINDOW_SLOP_S = 3600                # two readings of one weekly window may differ by this much in their reset instant
URGENCY_WORDS = {"urgent": ("urgent", "緊急"), "important": ("important", "重要"), "low": ("not urgent", "不急")}


class Refused(ValueError):
    """A form the person sent that cannot be made into a card: `code` for the page, `en` / `zh` for the person."""

    def __init__(self, code: str, en: str, zh: str):
        super().__init__(en)
        self.code, self.en, self.zh = code, en, zh


def _text(raw, key: str, limit: int, en: str, zh: str, *, required: bool = False) -> str:
    v = raw.get(key)
    if v is not None and not isinstance(v, str):
        raise Refused("invalid", f"{en} must be text.", f"{zh}要是文字。")
    v = (v or "").strip()
    if required and not v:
        raise Refused("title_required", f"Write what needs doing first.", "要先寫下要做什麼。")
    if len(v) > limit:
        raise Refused(f"{key}_long", f"{en} is too long ({len(v)} of {limit} characters).", f"{zh}太長了（{len(v)}／{limit} 字）。")
    return v


def parse_budget(v):
    """None for no budget; else a number from 0 to 100 (a number or numeric text). Anything else: Refused."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        raise Refused("budget", "The budget must be a number from 0 to 100.", "預算要是 0 到 100 的數字。")
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise Refused("budget", "The budget must be a number from 0 to 100.", "預算要是 0 到 100 的數字。") from None
    if not 0 <= n <= 100:                       # also false for nan
        raise Refused("budget", "The budget must be from 0 to 100 percent.", "預算要在 0 到 100 % 之間。")
    return round(n, 1)


def parse_form(raw, *, roles: dict, primary: str = "", now: float = None) -> dict:
    """The form (a dict) → {title, detail, owner, assign, budget_pct, due_at, done_when, urgency}.
    `roles`: {role: label} of the bots that live on this computer (an external bot is not in it); `primary`: the first
    primary bot's role, '' when there is none. owner '' means 「主要 bot 分派」: the primary bot gets the card to hand out."""
    if not isinstance(raw, dict):
        raise Refused("invalid", "Not accepted: the form must be an object.", "不接受：表單格式不對。")
    title = _text(raw, "title", TITLE_MAX, "The title", "標題", required=True)
    detail = _text(raw, "detail", DETAIL_MAX, "The detail", "細節")
    done_when = _text(raw, "done_when", DONE_WHEN_MAX, "The done-when line", "「怎樣算做完」")
    owner = raw.get("owner")
    if owner is not None and not isinstance(owner, str):
        raise Refused("owner", "The owner must be a bot's name.", "交給誰要是 bot 的名字。")
    owner = (owner or "").strip()
    assign = not owner
    if assign:
        if not primary:
            raise Refused("no_primary", "There is no primary bot to hand it to. Pick a bot, or make one primary first.",
                          "還沒有主要 bot 可以分派。請指定一位 bot，或先在 bot 清單裡指定主要 bot。")
        owner = primary
    elif owner not in roles:
        raise Refused("owner", f"'{owner[:40]}' is not a bot on this computer.", f"「{owner[:40]}」不是這台電腦上的 bot。")
    due_raw = raw.get("due")
    if due_raw is not None and not isinstance(due_raw, str):
        raise Refused("due", "The due time must be text such as 2026-11-20 18:00.", "預期交件要是像 2026-11-20 18:00 的文字。")
    try:
        due_at = ss.parse_due(due_raw or "", now)
    except ValueError:
        raise Refused("due", f"I could not read the due time '{str(due_raw)[:40]}' (use 2026-11-20 or 2026-11-20 18:00).",
                      f"看不懂預期交件「{str(due_raw)[:40]}」（可用 2026-11-20 或 2026-11-20 18:00）。") from None
    urgency = raw.get("urgency")
    if urgency in (None, ""):
        urgency = None
    elif urgency not in ss.URGENCIES:
        raise Refused("urgency", "Urgency is urgent, important or not urgent.", "急不急要是緊急、重要或不急。")
    return {"title": title, "detail": detail, "owner": owner, "assign": assign, "budget_pct": parse_budget(raw.get("budget_pct")),
            "due_at": due_at, "done_when": done_when, "urgency": urgency}


# ── reading a card ─────────────────────────────────────────────────────────────────────────────
def is_own(t: dict) -> bool:
    """The person opened this card on the board (a bot's task, even one that names the person as its requester, is not)."""
    return (t or {}).get("origin") == ORIGIN


def _same_window(a, b) -> bool:
    return a is None or b is None or abs(float(a) - float(b)) <= WINDOW_SLOP_S


def used_pct(t: dict):
    """About how much of the weekly quota the work took: the card's last reading minus its first, or None when there is
    only one of them or the end is below the start (the week reset in between)."""
    s, e = t.get("bud_start"), t.get("bud_end")
    if s is None or e is None:
        return None
    d = float(e) - float(s)
    return round(d, 1) if d >= 0 else None


def used_since_start(t: dict, reading):
    """The same, between the card's first reading and a new `reading` {ok, acct, pct, reset_epoch}: None unless it is of
    the same account and the same weekly window."""
    if not reading or not reading.get("ok") or reading.get("pct") is None or t.get("bud_start") is None:
        return None
    if t.get("bud_acct") and reading.get("acct") != t["bud_acct"]:
        return None
    if not _same_window(t.get("bud_start_reset"), reading.get("reset_epoch")):
        return None
    d = float(reading["pct"]) - float(t["bud_start"])
    return round(d, 1) if d >= 0 else None


def decorate(t: dict, *, detail: bool = False) -> dict:
    """A task as the page and the phone read it: `own`, and for a card with a budget `budget_used` (None when not known)
    and `budget_over`. A list row carries `has_detail` and not the detail itself (it rides every poll); the card's
    own read (`task_detail`, `detail=True`) has the text."""
    out = dict(t)
    d = out.get("detail")
    out["has_detail"] = bool(d)
    if not detail:
        out.pop("detail", None)
    out["own"] = is_own(t)
    if t.get("budget_pct") is not None:
        out["budget_used"] = used_pct(t)
        out["budget_over"] = t.get("bud_over_at") is not None
    return out


# ── words a bot reads ───────────────────────────────────────────────────────────────────────────
def _pct(n) -> str:
    n = float(n)
    return f"{int(n)}%" if n == int(n) else f"{n:g}%"


def _when(ts) -> str:
    return datetime.fromtimestamp(float(ts)).strftime("%m/%d %H:%M")


def budget_words(t: dict) -> str:
    """「budget 5% of the weekly quota」, with what was used once that is known; '' without a budget."""
    if t.get("budget_pct") is None:
        return ""
    out = _(f"budget {_pct(t['budget_pct'])} of the weekly quota", f"預算 {_pct(t['budget_pct'])}（週額度的百分比）")
    used = used_pct(t)
    if used is not None:
        out += _(f", about {_pct(used)} used", f"，約用了 {_pct(used)}")
    if t.get("bud_over_at") is not None:
        out += _(" (over budget)", "（已超過預算）")
    return out


def card_lines(t: dict, *, detail_max: int = 0) -> list:
    """What `sfctl task show N` and a wake-up brief add under the task's line for a card the person opened: who made it,
    the budget, how urgent, what counts as done and the detail (cut to `detail_max` when that is given: the brief)."""
    if not is_own(t):
        return []
    rows = [_("  opened by the user on the board: read the detail, keep to the budget and the done-when",
              "  使用者自己在看板上開的卡：照細節做，守預算，做到「怎樣算做完」才算完")]
    if t.get("urgency") in URGENCY_WORDS:
        rows.append(_("  urgency: ", "  急不急：") + _(*URGENCY_WORDS[t["urgency"]]))
    if t.get("budget_pct") is not None:
        rows.append("  " + budget_words(t))
    if t.get("done_when"):
        rows.append(_("  done when: ", "  怎樣算做完：") + str(t["done_when"]))
    d = str(t.get("detail") or "")
    if d:
        if detail_max and len(d) > detail_max:
            d = d[:detail_max].rstrip() + "…" + _(f" (the rest: `sfctl task show {t['id']}`)", f"（全文：`sfctl task show {t['id']}`）")
        rows.append(_("  detail:", "  細節："))
        rows.extend("    " + x for x in d.split("\n"))
    return rows


def announce_text(t: dict, assign: bool) -> str:
    """The one short line a bot that is awake when the card is made is handed: from the person, the number, the title,
    the budget, the due time and the done-when, and where to read the rest. For 「主要 bot 分派」 it also says to hand it out."""
    n = t["id"]
    bits = []
    if t.get("budget_pct") is not None:
        bits.append(_(f"budget {_pct(t['budget_pct'])} of this week's quota", f"預算 {_pct(t['budget_pct'])}（本週額度）"))
    if t.get("due_at"):
        bits.append(_(f"due {_when(t['due_at'])}", f"預期交件 {_when(t['due_at'])}"))
    if t.get("done_when"):
        bits.append(_(f"done when: {t['done_when']}", f"怎樣算做完：{t['done_when']}"))
    tail = (" · " + " · ".join(bits)) if bits else ""
    if assign:
        return _(f"(Board) The user opened card #{n}: \"{t['title']}\"{tail}. It is yours to hand out: `sfctl task show {n}` for the detail, "
                 f"then `sfctl task update {n} --owner <bot>`.",
                 f"（看板）使用者自己開了卡 #{n}：「{t['title']}」{tail}。交給你分派：先 `sfctl task show {n}` 看細節，"
                 f"再 `sfctl task update {n} --owner <bot>`。")
    return _(f"(Board) The user opened card #{n} for you: \"{t['title']}\"{tail}. `sfctl task show {n}` for the detail; keep to the budget and the done-when.",
             f"（看板）使用者自己開了卡 #{n} 給你：「{t['title']}」{tail}。細節用 `sfctl task show {n}` 看；守預算，做到「怎樣算做完」。")


def over_text(t: dict, used) -> str:
    """The one notice to the person when work went past its budget."""
    got = _(f", about {_pct(used)} used", f"，約用了 {_pct(used)}") if used is not None else ""
    return _(f"Card #{t['id']} \"{t['title']}\" is over its budget of {_pct(t['budget_pct'])}{got}. Nothing was stopped.",
             f"卡 #{t['id']}「{t['title']}」超過預算 {_pct(t['budget_pct'])}{got}。沒有中斷任何事。")
