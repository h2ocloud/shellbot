"""The task board's table view: what the page asks the backend for and what the backend says to the primary bot.

The table (web/board_table.js) lists the questions waiting for the person and lets them answer all of them and
send once. This module is the part with no I/O (api_tasks.py does the sending, state_store.py the reading):

  - `table_rows`: for each question, the full text and next step, the latest plain notes, the notes that name a
    related question (a note that starts 「相關 #N」 or "Related #N", written by a bot with `sfctl task note`), and
    the links the store keeps (parent, children, depends_on)
  - `answers_text`: the one message to the primary bot after the person sent a round of answers
  - `related_text`: the one message that asks the primary bot to look for questions that depend on each other

Texts are words in the page's language (`sf_lang.pick`), as every message ShellBot sends to a bot.
"""
import re

import sf_lang

_ = sf_lang.pick
RELATED_RE = re.compile(r"^\s*(?:相關|Related)\s*[#＃]\s*(\d{1,9})\s*[:：，,\-—]?\s*(.*)$", re.I | re.S)
RELATED_KEEP = 8                    # related notes kept per question (newest first)
PLAIN_KEEP = 3                      # plain notes shown under 背景
NOTE_CLIP = 400
ANSWER_CLIP = 300
QUESTION_CLIP = 40
RELATED_MAX = 40                    # questions in one request to the primary bot


def clip(text, n: int) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[:max(1, n - 1)] + "…"


def parse_related(text):
    """「相關 #12：同一個上線時間」 → (12, "同一個上線時間"); None when the note is not one."""
    m = RELATED_RE.match(str(text or ""))
    return (int(m.group(1)), clip(m.group(2), 200)) if m else None


def table_rows(context: dict) -> dict:
    """state_store.question_context's answer in the shape the page reads: {"<id>": {...}}."""
    out = {}
    for tid, t in context.items():
        related, seen, plain = [], set(), []
        for e in t.get("note_events") or []:                    # newest first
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
                         "notes": plain, "related": related}
    return out


def answers_text(sent: list) -> str:
    """The summary of one round of answers. `sent`: [(id, question, answer)] of the ones that went through, in order."""
    rows = "；".join(f"#{i} {clip(q, QUESTION_CLIP)} → {clip(a, ANSWER_CLIP)}" for i, q, a in sent)
    return _(f"(Board batch reply) The user answered {len(sent)} {'question' if len(sent) == 1 else 'questions'} in one go: {rows}. "
             "Please check whether these decisions affect each other, and whether anything needs adjusting or handing out again.",
             f"（看板批次回覆）使用者一次回了 {len(sent)} 題：{rows}。請看這些決定之間有沒有互相影響、要不要調整或重新派工。")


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
