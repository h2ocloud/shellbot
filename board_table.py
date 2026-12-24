"""The task board's table view: what the page asks the backend for and what the backend says to the primary bot.

The table (web/board_table.js) lists the questions waiting for the person and lets them answer all of them and
send once; its other sheets list the board's other tasks, where a row takes a note or 「我做好了」 instead. This module is the part with no I/O (api_tasks.py does the sending, state_store.py the reading):

  - `table_rows`: for each question, the full text and next step, the latest plain notes, the notes that name a
    related question (a note that starts 「相關 #N」 or "Related #N", written by a bot with `sfctl task note`), and
    the links the store keeps (parent, children, depends_on)
  - `answers_text`: the one message to the primary bot after the person sent a round (answers, notes, dones)
  - `action_of`: the action of one row of a round (reply | note | done; reply when it is missing)
  - `related_text`: the one message that asks the primary bot to look for questions that depend on each other

Texts are words in the page's language (`sf_lang.pick`), as every message ShellBot sends to a bot.
"""
import re

import board_card
import sf_lang

_ = sf_lang.pick
RELATED_RE = re.compile(r"^\s*(?:相關|Related)\s*[#＃]\s*(\d{1,9})\s*[:：，,\-—]?\s*(.*)$", re.I | re.S)
RELATED_KEEP = 8
PLAIN_KEEP = 3
NOTE_CLIP = 400
ANSWER_CLIP = 300
QUESTION_CLIP = 40
RELATED_MAX = 40


def clip(text, n: int) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[:max(1, n - 1)] + "…"


def parse_related(text):
    """「相關 #12：同一個上線時間」 → (12, "同一個上線時間"); None when the note is not one."""
    m = RELATED_RE.match(str(text or ""))
    return (int(m.group(1)), clip(m.group(2), 200)) if m else None


def card_fields(t: dict) -> dict:
    """What a card the person opened adds to its row (the sticky note's card and the table read the same words): `own`, the whole
    `detail`, `budget_pct` with `budget_used` / `budget_over`, `done_when`, `urgency`, `due_at`. A task a bot made has them empty."""
    d = board_card.decorate(t, detail=True)
    return {"own": d["own"], "detail": d.get("detail") or "", "budget_pct": d.get("budget_pct"), "budget_used": d.get("budget_used"),
            "budget_over": bool(d.get("budget_over")), "done_when": d.get("done_when") or "", "urgency": d.get("urgency") or "",
            "due_at": t.get("due_at")}


# The table's 「不用管」 pick, in each language it writes (web/board_table.js SKIP_WORDS), and what it means to a bot.
SKIP_WORDS = ("不用管", "Not needed", "対応不要")
SKIP_MEANS = ("“Not needed” means: do not do it, leave things as they are. It is not a yes and authorizes nothing.",
              "「不用管」＝這件不做、維持現狀；不是同意，不授權任何動作。")
_SKIP_HINT = re.compile(r"^\s*(?:整理\s*[：:]\s*)?建議不用管\s*[：:]\s*(.*)$|^\s*(?:tidy\s*:\s*)?suggest(?:ed)?\s+not\s+needed\s*:\s*(.*)$", re.I | re.S)


def skip_hint(text):
    """The reason of a bot's 「整理：建議不用管：…」 / "Tidy: suggest not needed: …" note, or None (not such a note)."""
    m = _SKIP_HINT.match(str(text or ""))
    return None if not m else clip((m.group(1) if m.group(1) is not None else m.group(2)) or "", NOTE_CLIP).strip()


def table_rows(context: dict) -> dict:
    """state_store.question_context's answer in the shape the page reads: {"<id>": {...}}."""
    out = {}
    for tid, t in context.items():
        related, seen, plain, hint, later = [], set(), [], None, False
        for e in t.get("note_events") or []:                       # newest first
            why = skip_hint(e.get("text")) if e.get("kind") == "note" and hint is None and not later else None
            if why is not None:
                hint = {"why": why, "ts": e.get("ts"), "actor": e.get("actor") or ""}
            elif hint is None and not parse_related(e.get("text")):
                later = True            # a newer note (e.g. "still needed") than any suggestion: the suggestion no longer shows
            hit = parse_related(e.get("text")) if e.get("kind") == "note" else None
            if hit:
                if hit[0] != tid and hit[0] not in seen and len(related) < RELATED_KEEP:
                    seen.add(hit[0])
                    related.append({"id": hit[0], "why": hit[1], "ts": e.get("ts"), "actor": e.get("actor") or ""})
            elif len(plain) < PLAIN_KEEP:
                plain.append({"ts": e.get("ts"), "actor": e.get("actor") or "", "kind": e.get("kind"), "text": clip(e.get("text"), NOTE_CLIP)})
        out[str(tid)] = {"id": tid, "title": t.get("full_title") or t.get("title") or "", "next_step": t.get("next_step") or "", "status": t.get("status"),
                         "created_at": t.get("created_at"), "updated_at": t.get("updated_at"), "parent_id": t.get("parent_id"),
                         "depends_on": list(t.get("depends_on") or []), "children": list(t.get("children") or []),
                         "notes": plain, "related": related, "skip_hint": hint, **card_fields(t)}
    return out


ACTIONS = ("reply", "note", "done")


def action_of(raw) -> str:
    """The row's action; "reply" when it is missing (a caller from before the sheets). Anything else: ValueError."""
    a = "reply" if raw is None or raw == "" else str(raw).strip().lower()
    if a not in ACTIONS:
        raise ValueError(a)
    return a


def answers_text(sent: list) -> str:
    """The summary of one round. `sent`: [(id, title, text)] or [(id, title, text, action)] of the ones that went through, in
    order (a three-part row is a reply). A round of replies reads as it always did; notes and dones are added as lines of their own."""
    by = {a: [] for a in ACTIONS}
    for row in sent:
        by[row[3] if len(row) > 3 else "reply"].append(row[:3])

    def rows(items):
        return "；".join(f"#{i} {clip(q, QUESTION_CLIP)}" + (f" → {clip(a, ANSWER_CLIP)}" if a else "") for i, q, a in items)
    r, n, d = by["reply"], by["note"], by["done"]
    skip = any(str(a or "").strip() in SKIP_WORDS for _i, _q, a in r)
    many = lambda k, one, more: one if k == 1 else more      # noqa: E731
    en = [f"The user answered {len(r)} {many(len(r), 'question', 'questions')} in one go: {rows(r)}" if r else "",
          f"{'Also left' if r else 'The user left'} {len(n)} {many(len(n), 'note', 'notes')}: {rows(n)}" if n else "",
          f"{'Also marked' if r or n else 'The user marked'} {len(d)} {many(len(d), 'task', 'tasks')} done: {rows(d)}" if d else ""]
    zh = [f"使用者一次回了 {len(r)} 題：{rows(r)}" if r else "",
          f"{'另外留言' if r else '使用者留言'} {len(n)} 則：{rows(n)}" if n else "",
          f"{'另外標成做好了' if r or n else '使用者標成做好了'} {len(d)} 件：{rows(d)}" if d else ""]
    tail = _(" " + SKIP_MEANS[0], SKIP_MEANS[1]) if skip else ""
    if not (n or d):
        return _(f"(Board batch reply) {en[0]}. Please check whether these decisions affect each other, and whether anything needs adjusting or handing out again.",
                 f"（看板批次回覆）{zh[0]}。請看這些決定之間有沒有互相影響、要不要調整或重新派工。") + tail
    return _("(Board batch reply) " + ". ".join(x for x in en if x) + ". Please check whether these affect each other, and whether anything needs adjusting or handing out again.",
             "（看板批次回覆）" + "。".join(x for x in zh if x) + "。請看這些之間有沒有互相影響、要不要調整或重新派工。") + tail


def related_text(tasks: list) -> str:
    """The request to look for coupled questions. `tasks`: open questions (task rows), longest waiting first."""
    shown = tasks[:RELATED_MAX]
    rows = []
    for t in shown:
        who = t.get("requester") or ""
        nxt = (_(" Next step: ", " 下一步：") + t["next_step"]) if t.get("next_step") else ""
        rows.append(f"#{t['id']}" + (_(f" (asked by {who})", f"（{who} 問的）") if who and who != "user" else "") + f" {t.get('title') or ''}{nxt}")
    more = len(tasks) - len(shown)
    tail = (_(f"\n{more} more questions are not listed.\n", f"\n另外還有 {more} 題沒有列進來。\n") if more else "")
    return (_(f"(Board: related questions) These are all {len(tasks)} questions waiting for the user to decide:\n",
              f"（看板：相關題目）以下是等使用者決定的 {len(tasks)} 題：\n") + "\n".join(rows) + "\n" + tail + _(
        "\nPlease look for questions that depend on each other: the answer to one changes what the other should be "
        "(same system, same deadline, one needs the other first, a choice that excludes another). For each pair you find, "
        "write one line on the question with `sfctl task note <N> \"Related #<M>: <the reason in one sentence>\"` "
        "(on both questions if it helps; the board shows these as chips).\n"
        "Do not answer, close or change any of them, and do not ask the user anything. When you are done, say so in one line.\n",
        "\n請找出互相牽動的題目：一題怎麼答會影響另一題（同一個系統、同一個期限、一題要先於另一題、選了這個就排除那個）。"
        "每找到一組，在題目上用 `sfctl task note <N> \"相關 #<M>：<原因一句話>\"` 記一行（兩邊都記也可以；看板會把它畫成標籤）。\n"
        "不要回答、不要關閉、不要改動任何一題，也不要去問使用者。做完用一句話說一聲。\n"))
