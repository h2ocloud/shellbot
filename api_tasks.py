"""Tasks: `sfctl task` and the daily upkeep of the task store (state_store.py).

A bot keeps what it is doing, what it waits for and what the person must decide as tasks, so
the next session, another bot or the person can see it without reading a conversation.

  sfctl task add "title" [--owner NAME|user] [--decision] [--due WHEN] [--next TEXT] [--parent N] [--after N,M]
  sfctl task list [--owner NAME|user] [--all|--closed] [--decisions]
  sfctl task mine              this tab's bot: its open tasks, and the ones waiting on it
  sfctl task show N            a task and what happened to it
  sfctl task update N [--status S] [--owner NAME] [--waiting-on NAME] [--next TEXT] [--due WHEN] [--title TEXT]
  sfctl task note N "text"     something happened, nothing changed
  sfctl task done N ["result"] / drop N ["why"]
  sfctl task stuck             open tasks nothing has happened to for too long
  sfctl task tidy [--days N] [--dry-run] [--force]   (N may be fractional: 0.5 = 12 hours) ask the primary bot to check the idle ones and close what is resolved

Who acts is the calling tab (SF_SID), never an argument: its bot's roster name, else the tab's
title, else the sid (the rule A2A uses). An owner given by name is matched to a bot by any of
its names (bot_names); `user` is the person. The status monitor calls `_tasks_tick` on every
pass; once a day a thread backs the store up and drops tasks closed a year ago.

Tidy (the board's 「整理」 button, `sfctl task tidy`): open tasks nothing happened to for TIDY_IDLE_S (3 days by default; the board's range
choice and `--days` may pick another, fractions allowed) are handed in one
message to the primary bot, which checks each and closes what is already resolved. Asking writes nothing on the tasks
(a note would reset their idle time and hide them); the last request is kept in memory (`_tidy_last`) so a second one
within TIDY_COOLDOWN_S is refused unless forced, and `tasks_overview` carries it for the board's header.

The board's table view (web/board_table.js, texts in board_table.py): `task_table_data` (what a row does not carry: full text,
links, notes), `task_answer_all` (a round of answers, each as a single 回覆, then ONE summary to the first primary bot through
the tidy's send and wake) and `task_related_request` (ONE message asking the primary bot to note related questions, with its
own cooldown `_related_last`).

Cards the person opens on the board (web/board_new.js, board_card.py): `task_card_form`, `task_card_usage` and `task_user_create` are js_api
for the app's own window only (no sfctl action, no HTTP or Frame Link route, not on the phone). A card is a task with `origin` board and
`requester` user; an awake owner is handed one line (`_card_announce`, through `_tidy_send`), a resting one reads it in its next brief. A card
with a budget has the account's weekly % read when work starts and when it ends (`_budget_observe`), and past the budget it is marked and the
person told once (`_budget_check`, `_budget_scan` from the status monitor's tick). Nothing is ever stopped.
"""

import hashlib
import json
import math
import threading
import time
from datetime import datetime

import api_bots
import board_card
import board_table
import bots
import sf_lang
import state_store as ss
import tab_delivery
import usage_probe
from sf_log import _dlog, _swallow

_ = sf_lang.pick
FIRST_TICK_S = 300
STATUS_WORDS = {"todo": ("to do", "待辦"), "doing": ("doing", "進行中"), "waiting": ("waiting", "等別人"),
                "done": ("done", "完成"), "dropped": ("dropped", "放棄")}
USER_WORDS = ("the user", "使用者")
USER_NAMES = {"user", "me-user", "使用者", "主人", "老闆"}
TIDY_IDLE_S = 3 * 86400
TIDY_COOLDOWN_S = 30 * 60
BOARD_MAX = 300           # cards per list the board gets (the page, a paired machine, the phone); `totals` has the real counts
TIDY_MAX = 40


def _when(ts) -> str:
    return datetime.fromtimestamp(float(ts)).strftime("%m/%d %H:%M") if ts else ""


def _status(s: str) -> str:
    en, zh = STATUS_WORDS.get(s, (s, s))
    return _(en, zh)


def _who(name: str) -> str:
    return _(*USER_WORDS) if name == ss.USER else (name or "—")


def line(t: dict) -> str:
    """One task on one line, the way every answer lists them."""
    bits = [f"#{t['id']}", f"[{_status(t['status'])}]"]
    if t.get("kind") == "decision":
        bits.append(_("decision:", "決定："))
    bits.append(t["title"])
    meta = [_(f"owner {_who(t['owner'])}", f"負責 {_who(t['owner'])}")] if t.get("owner") else []
    if t.get("waiting_on"):
        meta.append(_(f"waiting on {_who(t['waiting_on'])}", f"等 {_who(t['waiting_on'])}"))
    if t.get("due_at"):
        late = t["status"] in ss.OPEN and t["due_at"] < time.time()
        meta.append(_(f"due {_when(t['due_at'])}", f"期限 {_when(t['due_at'])}") + (_(" (late)", "（已過）") if late else ""))
    if t.get("idle_s"):
        meta.append(_(f"quiet {t['idle_s'] // 3600} h", f"{t['idle_s'] // 3600} 小時沒動靜"))
    if t.get("kind") == "decision" and t.get("urgency") == "urgent" and not board_card.is_own(t):
        meta.append(_("urgent: not skipped in bulk", "緊急：一次填「不用管」不會填它"))
    if board_card.is_own(t):
        meta.append(_("opened by the user", "使用者開的"))
        if t.get("budget_pct") is not None:
            meta.append(board_card.budget_words(t))
    out = " ".join(bits) + ("  · " + " · ".join(meta) if meta else "")
    if t.get("next_step") and t["status"] in ss.OPEN:
        out += "\n      " + _("next: ", "下一步：") + t["next_step"]
    return out


def _lines(tasks: list, empty: tuple) -> str:
    return "\n".join(line(t) for t in tasks) if tasks else _(*empty)


class TasksApiMixin:
    def _tasks_actor(self, sid: str) -> str:
        sid = (sid or "").strip()
        if not sid:
            return "sfctl"
        try:
            role = self._bots_role_of(sid)
        except Exception:
            _swallow("tasks:actor")
            role = ""
        if role:
            return role
        session = self.sessions.get(sid)
        return (getattr(session, "_custom_label", None) or sid) if session else sid

    def _tasks_name(self, name: str, actor: str) -> str:
        """An owner or waiting-on given on the command line: `user` (and its synonyms) is the person,
        `me`/`self` the caller, a bot by any of its names its roster name; anything else as written."""
        raw = str(name or "").strip()
        if not raw:
            return ""
        if raw.lower() in USER_NAMES:
            return ss.USER
        if raw.lower() in ("me", "self", "我"):
            return actor
        try:
            res = self._resolve_name(raw, prefix=False)
            if res.get("ok") and res.get("role"):
                return res["role"]
        except Exception:
            _swallow("tasks:name")
        return raw

    def _tasks_sfctl(self, args: dict) -> dict:
        args = args or {}
        action = str(args.get("action") or "")
        actor = self._tasks_actor(str(args.get("from_sid") or ""))
        try:
            return self._tasks_do(action, args, actor)
        except ss.Unavailable as e:
            return {"success": False, "message": _(e.en, e.zh), "details": {"code": e.code}}
        except ss.NotFound as e:
            return {"success": False, "message": _(f"No task #{e.args[0]}.", f"沒有 #{e.args[0]} 這件任務。"),
                    "details": {"code": "not_found"}}
        except ValueError as e:
            return {"success": False, "message": _(f"Not accepted: {e}", f"不接受：{e}"), "details": {"code": "invalid"}}

    def _tasks_do(self, action: str, a: dict, actor: str) -> dict:
        def ok(message, **details):
            return {"success": True, "message": message, "details": details}

        def tid():
            try:
                return int(str(a.get("id") or "").lstrip("#"))
            except ValueError:
                raise ValueError(_("a task number, e.g. 12", "要給任務編號，例如 12")) from None

        due = None
        if a.get("due") not in (None, ""):
            try:
                due = ss.parse_due(a["due"])
            except ValueError:
                raise ValueError(_(f"due: {a['due']} (use 2026-11-20, '2026-11-20 18:00', +3h, +2d or none)",
                                   f"期限：{a['due']}（可用 2026-11-20、「2026-11-20 18:00」、+3h、+2d 或 none）")) from None

        if action == "add":
            decision = bool(a.get("decision"))
            if a.get("urgent") and not decision:   # a work card marked urgent would read 「你標緊急」 on the board: the person's mark
                raise ValueError(_("--urgent goes with --decision (a question for the person that must not be skipped in bulk)",
                                   "--urgent 只能跟 --decision 一起用（一題不能被一次填「不用管」略過的決定）"))
            owner = self._tasks_name(a.get("owner") or ("user" if decision else "me"), actor)
            after = [int(x) for x in str(a.get("after") or "").replace("#", "").split(",") if x.strip()]
            t = ss.add(str(a.get("title") or ""), actor=actor, owner=owner, requester=actor,
                       kind="decision" if decision else "work", next_step=str(a.get("next") or ""),
                       due_at=due, parent_id=a.get("parent") or None, depends_on=after,
                       origin="sfctl", sid=str(a.get("from_sid") or ""), urgency="urgent" if a.get("urgent") else None)
            return ok(_("Added ", "已新增 ") + line(t), task=t)

        if action in ("list", "mine", "stuck"):
            if action == "stuck":
                tasks = ss.stuck()
                return ok(_lines(tasks, ("Nothing is stuck.", "沒有卡住的任務。")), tasks=tasks)
            if action == "mine":
                mine = ss.listing(owner=actor)
                waiting = [t for t in ss.listing(status="open", limit=200) if t["waiting_on"] == actor and t["owner"] != actor]
                text = _(f"{_who(actor)}: {len(mine)} open", f"{_who(actor)}：{len(mine)} 件未完成") + \
                    ("\n" + _lines(mine, ("", "")) if mine else "")
                if waiting:
                    text += "\n" + _("Waiting on you:", "在等你的：") + "\n" + _lines(waiting, ("", ""))
                return ok(text, tasks=mine, waiting_on_me=waiting)
            status = "all" if a.get("all") else "closed" if a.get("closed") else "open"
            owner = self._tasks_name(a.get("owner"), actor) if a.get("owner") else None
            kind = "decision" if a.get("decisions") else None
            if kind and owner is None:
                owner = ss.USER
            tasks = ss.listing(owner=owner, status=status, kind=kind, limit=int(a.get("limit") or 50))
            return ok(_lines(tasks, ("No tasks.", "沒有任務。")), tasks=tasks)

        if action == "show":
            t = ss.get(tid())
            rows = [line(t)]
            if t.get("parent_id"):
                rows.append(_(f"  part of #{t['parent_id']}", f"  屬於 #{t['parent_id']}"))
            if t.get("depends_on"):
                rows.append(_("  after ", "  要等 ") + ", ".join(f"#{d}" for d in t["depends_on"]))
            if t.get("children"):
                rows.append(_("  parts: ", "  底下：") + ", ".join(f"#{c}" for c in t["children"]))
            rows.extend(board_card.card_lines(t))
            for e in t.get("events") or []:
                rows.append(f"  {_when(e['ts'])}  {_who(e['actor'])}  {e['kind']}  {e['text']}".rstrip())
            return ok("\n".join(rows), task=t)

        if action == "update":
            changes = {}
            for key, col in (("title", "title"), ("next", "next_step"), ("status", "status")):
                if a.get(key) not in (None, ""):
                    changes[col] = a[key]
            for key, col in (("owner", "owner"), ("waiting_on", "waiting_on")):
                if a.get(key) is not None and a.get(key) != "":
                    changes[col] = "" if str(a[key]).lower() in ("none", "-") else self._tasks_name(a[key], actor)
            if a.get("due") not in (None, ""):
                changes["due_at"] = due
            if changes.get("waiting_on") and "status" not in changes:
                changes["status"] = "waiting"
            if not changes:
                raise ValueError(_("nothing to change", "沒有要改的欄位"))
            t = ss.update(tid(), actor=actor, **changes)
            self._budget_observe(t)
            return ok(_("Updated ", "已更新 ") + line(t), task=t)

        if action == "tidy":
            r = self._task_tidy(a.get("days"), bool(a.get("dry_run")), bool(a.get("force")))
            return {"success": r["success"], "message": r["message"],
                    "details": {k: v for k, v in r.items() if k not in ("success", "message")}}

        if action == "note":
            t = ss.note(tid(), str(a.get("text") or ""), actor=actor)
            return ok(_("Noted on ", "已記在 ") + line(t), task=t)

        if action in ("done", "drop"):
            n = tid()
            if str(a.get("text") or "").strip():
                ss.note(n, a["text"], actor=actor, kind="result" if action == "done" else "why")
            t = ss.update(n, actor=actor, status="done" if action == "done" else "dropped", waiting_on="")
            self._budget_observe(t)
            return ok(line(t), task=t)

        raise ValueError(_(f"unknown action: {action}", f"不認得的動作：{action}"))

    def task_user_act(self, task_id, action, text="") -> str:
        """The person acts on a task from the office's board (their own hand, never a bot's): "done" or
        "note", with an optional text. JSON: {success, message, task, tell} where `tell` is the name of
        whoever should hear about it ("" when that is the person). Done on the person's own task closes
        it; done on a task waiting on the person is their part done: a result note, and the owner carries
        on (the task stays open). Anything else is refused in words."""
        try:
            return json.dumps(self._task_user_act(task_id, str(action or ""), str(text or "").strip()), ensure_ascii=False)
        except ss.Unavailable as e:
            return json.dumps({"success": False, "code": e.code, "message": _(e.en, e.zh)}, ensure_ascii=False)
        except ss.NotFound:
            return json.dumps({"success": False, "code": "not_found",
                               "message": _(f"No task #{task_id}.", f"沒有 #{task_id} 這件任務。")}, ensure_ascii=False)
        except (ValueError, TypeError) as e:
            return json.dumps({"success": False, "code": "invalid", "message": _(f"Not accepted: {e}", f"不接受：{e}")}, ensure_ascii=False)

    def _task_user_act(self, task_id, action: str, text: str) -> dict:
        def other(*names):
            return next((n for n in names if n and n != ss.USER), "")

        def refuse(code, en, zh):
            return {"success": False, "code": code, "message": _(en, zh)}

        try:
            n = int(str(task_id).lstrip("#"))
        except ValueError:
            raise ValueError(_("a task number, e.g. 12", "要給任務編號，例如 12")) from None
        if action not in ("done", "note"):
            raise ValueError(_(f"unknown action: {action}", f"不認得的動作：{action}"))
        t = ss.get(n, events=False)
        if action == "note":
            if not text:
                return refuse("empty", "Write something first.", "要先寫點什麼。")
            t = ss.note(n, text, actor=ss.USER)
            return {"success": True, "message": _("Noted.", "已留言。"), "task": t,
                    "tell": other(t["owner"]) or other(t["requester"])}
        if t["status"] in ss.CLOSED:
            return refuse("closed", f"#{n} is already closed.", f"#{n} 已經結束了。")
        if t["owner"] == ss.USER:
            res = self._tasks_do("done", {"id": n, "text": text}, ss.USER)
            return {"success": True, "message": _("Marked done.", "已標成做好了。"), "task": res["details"]["task"],
                    "tell": other(t["requester"])}
        if t["waiting_on"] == ss.USER:
            ss.note(n, text or _("Done on my side.", "做好了"), actor=ss.USER, kind="result")
            t = ss.update(n, actor=ss.USER, waiting_on="", status="doing")
            self._budget_observe(t)
            return {"success": True, "message": _("Marked done on your side; the owner carries on.", "已標成做好了，交回負責人繼續。"),
                    "task": t, "tell": other(t["owner"])}
        return refuse("not_waiting", "This task is not waiting on you.", "這件不是在等你")

    def task_tidy(self, days=3) -> str:
        """The board's 「整理」: ask the primary bot to check every open task nothing happened to for `days` days
        (a number, fractions allowed: 1/24 = an hour; 0 = every open task) and close the ones already resolved. JSON {success, code, message, count, to}; code is "sent" / "queued"
        / "waking" on success, else why not: no_primary, nothing, recent, send_failed, invalid."""
        try:
            r = self._task_tidy(days, False, False)
        except (ValueError, TypeError) as e:
            r = {"success": False, "code": "invalid", "message": _(f"Not accepted: {e}", f"不接受：{e}")}
        except ss.Unavailable as e:
            r = {"success": False, "code": e.code, "message": _(e.en, e.zh)}
        return json.dumps({k: r.get(k) for k in ("success", "code", "message", "count", "to")}, ensure_ascii=False)

    @staticmethod
    def _tidy_span(days) -> tuple:
        """(English, 中文) for an idle range: 'N+ days' from one day up, hours under a day, minutes under an hour."""
        if days >= 1:
            n = f"{round(days, 2):g}"
            return f"{n}+ days", f"{n} 天以上"
        if days * 24 >= 1:
            n = f"{round(days * 24, 2):g}"
            return f"{n}+ hours", f"{n} 小時以上"
        n = max(1, round(days * 1440))
        return f"{n}+ minutes", f"{n} 分鐘以上"

    def _tidy_text(self, tasks: list, days) -> str:
        shown = tasks[:TIDY_MAX]
        rows = []
        for t in shown:
            first, sep, rest = line(dict(t, idle_s=0)).partition("\n")
            q = t["idle_s"]
            quiet = _(f" · quiet {q // 86400} d", f" · {q // 86400} 天沒動") if q >= 86400 else \
                _(f" · quiet {max(1, round(q / 3600))} h", f" · {max(1, round(q / 3600))} 小時沒動")
            rows.append(first + quiet + sep + rest)
        more = len(tasks) - len(shown)
        tail = (_(f"\n{more} more tasks are not listed; they come with the next request.\n",
                  f"\n另外還有 {more} 件沒有列進來，下一輪再處理。\n") if more else "")
        en_span, zh_span = self._tidy_span(days) if days else ("", "")
        head = (_(f"(Board tidy) These are all {len(tasks)} open tasks. Please check where each one stands:\n",
                  f"（看板整理）以下是開著的 {len(tasks)} 件任務，請逐件確認現況：\n") if not days else
                _(f"(Board tidy) These {len(tasks)} tasks have had no activity for {en_span}. Please check where each one stands:\n",
                  f"（看板整理）以下 {len(tasks)} 件任務 {zh_span}沒有動靜，請逐件確認現況：\n"))
        return (head +
                "\n".join(rows) + "\n" + tail + _(
            "\nHow:\n"
            "1. `sfctl task show N` for the history first, then check cheaply: the owner bot's recent activity (sfctl bots, sfctl state), "
            "git log, files, deliverables. Only if you truly cannot tell, ask the owner with `sfctl a2a-send <owner> --for-task N`; "
            "do not wake a resting bot for this, note it as \"to confirm\" instead.\n"
            "2. Already done: `sfctl task done N \"Tidy: <evidence>\"`.\n"
            "3. No longer needed (replaced, direction changed): `sfctl task drop N \"Tidy: <reason>\"`.\n"
            "4. Still in progress or waiting: `sfctl task note N \"Tidy: <where it stands>\"`; if the next step changed, "
            "`sfctl task update N --next \"…\"`.\n"
            "5. Waiting for the user to decide, or owned by the user: do not close it unless you find the user's own answer "
            "(quote it in your result); leave it open and put it in your report. Do not write a note on it only to say it still "
            "waits (a note counts as activity and hides how old the question is). If it no longer seems needed, write once "
            "`sfctl task note N \"Tidy: suggest not needed: <reason>\"`: the table shows it on the question and can fill Not needed into every one suggested.\n"
            "6. When all are checked, report once: which you closed (one sentence of reason each), which you updated, and what still needs the user.\n",
            "\n做法：\n"
            "1. 先 `sfctl task show N` 看歷程，再用便宜的方式查證：負責 bot 的近況（sfctl bots、sfctl state）、git log、檔案、交付物。"
            "真的判斷不出來，才用 `sfctl a2a-send <負責人> --for-task N` 問負責的 bot；在休息的 bot 不要為這件事叫醒，記成「待確認」。\n"
            "2. 已經做完：`sfctl task done N \"整理：<證據>\"`。\n"
            "3. 已經不需要（被別件取代、方向改了）：`sfctl task drop N \"整理：<原因>\"`。\n"
            "4. 還在做或還在等：`sfctl task note N \"整理：<現況>\"`；下一步變了就 `sfctl task update N --next \"…\"`。\n"
            "5. 等使用者決定的、或負責人是使用者的：除非找到使用者已經回答的原話（引用在結果裡），否則不要關，留著寫進回報。"
            "不要只為了說「還在等」就留言（留言算動靜，會蓋掉這題問了多久）。看起來已經不需要的，留一次 "
            "`sfctl task note N \"整理：建議不用管：<原因>\"`，表格會把原因顯示在題目上，使用者可以把建議的一次填「不用管」。\n"
            "6. 全部看完回報一則：關了哪些（各一句理由）、更新了哪些、還需要使用者處理的。\n"))

    def _task_tidy(self, days, dry_run: bool, force: bool, now: float = None) -> dict:
        def refuse(code, en, zh):
            return {"success": False, "code": code, "message": _(en, zh)}

        days = TIDY_IDLE_S // 86400 if days in (None, "") else days
        try:
            if isinstance(days, bool):
                raise ValueError
            days = float(days)
        except (TypeError, ValueError):
            days = math.nan
        if not 0 <= days <= 365:               # also false for NaN
            raise ValueError(_("--days: 0 (every open task) to 365, fractions allowed (0.5 = 12 hours)",
                               "--days：0（全部開著的）到 365，可以用小數（0.5 = 12 小時）"))
        days = int(days) if days == int(days) else days
        now = time.time() if now is None else now
        role, sid, label = self._bots_primary_tab()
        if not role:
            return refuse("no_primary", "There is no primary bot to hand them to. Make one in the bots list first.",
                          "還沒有主要 bot，沒有人可以接手整理。先在 bot 清單裡指定一位。")
        lim = round(days * 86400)
        tasks = ss.stuck(now, limits={"todo": lim, "doing": lim, "waiting": lim})
        if not tasks:
            en_span, zh_span = self._tidy_span(days) if days else ("", "")
            return (refuse("nothing", "There are no open tasks.", "沒有開著的任務。") if not days else
                    refuse("nothing", f"No task has been quiet for {en_span}.", f"沒有 {zh_span}沒動的任務。"))
        text = self._tidy_text(tasks, days)
        base = {"count": len(tasks), "to": label}
        if dry_run:
            return dict(base, success=True, code="dry_run", text=text, asleep=not sid, ids=[t["id"] for t in tasks[:TIDY_MAX]],
                        message=_(f"Would ask {label} to check {len(tasks)} tasks ({'it is resting: it would be woken' if not sid else 'queued in its tab'}):\n\n",
                                  f"會請 {label} 檢查 {len(tasks)} 件（{'它在休息，會先叫醒' if not sid else '排進它的分頁'}）：\n\n") + text)
        last = getattr(self, "_tidy_last", None)
        if last and not force and now - last["at"] < TIDY_COOLDOWN_S:
            return dict(base, **refuse("recent", f"Already asked {last['label']} at {_when(last['at'])[-5:]}; wait {int((TIDY_COOLDOWN_S - (now - last['at'])) // 60) + 1} min, or use --force.",
                                       f"{_when(last['at'])[-5:]} 已經請 {last['label']} 整理過了，再等 {int((TIDY_COOLDOWN_S - (now - last['at'])) // 60) + 1} 分鐘，或加 --force。"))
        mark = {"at": now, "role": role, "label": label, "ids": [t["id"] for t in tasks]}
        if not sid:
            self._tidy_last = mark
            self._tidy_spawn(lambda: self._tidy_wake_send(role, label, text, mark))
            return dict(base, success=True, code="waking", message=_(
                f"Asked {label} to check {len(tasks)} tasks. It was resting; waking it now, it will see the request when it is up.",
                f"已請 {label} 整理 {len(tasks)} 件。它在休息，正在叫醒，醒來就會看到。"))
        res = self._tidy_send(sid, label, text)
        if not res.get("success"):
            return dict(base, **refuse("send_failed", f"Could not reach {label}: {res.get('message') or 'unknown'}",
                                       f"送不進 {label} 的分頁：{res.get('message') or '原因不明'}"))
        self._tidy_last = mark
        queued = bool(res.get("queued"))
        return dict(base, success=True, code="queued" if queued else "sent", message=_(
            f"Asked {label} to check {len(tasks)} tasks" + (" (it is busy: the request goes in when its turn ends)." if queued else "."),
            f"已請 {label} 整理 {len(tasks)} 件" + ("（它正在忙，做完手上的就會看到）。" if queued else "。")))

    def _tidy_send(self, sid: str, label: str, text: str, what: str = "tidy") -> dict:
        """Into the primary bot's tab the way an agent's message goes: waits (up to the queue's limit) while the tab is
        busy, never typed into a turn (no `now`). `what` names the request in a note about a message that never went in."""
        return tab_delivery.deliver(self, sid, text, label=label, what=what)

    @staticmethod
    def _tidy_spawn(fn) -> None:
        threading.Thread(target=fn, daemon=True, name="tasks-tidy-wake").start()

    def _tidy_wake_send(self, role: str, label: str, text: str, mark: dict, last: str = "_tidy_last", what: str = "tidy") -> None:
        """A resting primary bot: delegate_task (what an A2A message to a sleeping bot uses) opens its tab, waits until the CLI
        is ready and sends its brief and the request as one message. Failing, the request is forgotten (`last` is the
        attribute that remembers it), so the board offers the button again."""
        err = ""
        try:
            for sid in list(self.sessions):
                if self._bots_role_of(sid) == role and self._bots_tab_gone(sid):
                    self.close_session(sid, reason="bot-dead")
            res = self.delegate_task(role, text)
            if not (res or {}).get("success"):
                err = str((res or {}).get("message") or "")
        except Exception as e:
            err = str(e)
        if err:
            _dlog("tasks", f"{what}: could not wake {label}: {err}")
            if getattr(self, last, None) is mark:
                setattr(self, last, None)

    def task_table_data(self, ids_json) -> str:
        """For the board's table view (web/board_table.js): what a list row does not carry, for each of these tasks (a JSON
        list of ids): the full text and next step, when it was asked, its parent / children / depends_on, the latest plain
        notes and the notes that name a related question. {success, tasks: {"<id>": …}, related_last: {at, to, count} | null}."""
        try:
            ids = [int(str(i).lstrip("#")) for i in json.loads(ids_json or "[]")][:BOARD_MAX]
            out = {"success": True, "tasks": board_table.table_rows(ss.question_context(ids))}
            last = getattr(self, "_related_last", None)
            out["related_last"] = {"at": last["at"], "to": last["label"], "count": len(last["ids"])} if last else None
            return json.dumps(out, ensure_ascii=False)
        except ss.Unavailable as e:
            return json.dumps({"success": False, "code": e.code, "message": _(e.en, e.zh)}, ensure_ascii=False)
        except (ValueError, TypeError):
            return json.dumps({"success": False, "code": "invalid", "message": _("a list of task numbers", "要給任務編號的清單")}, ensure_ascii=False)

    BOARD_IMAGE_MAX = 20 * 1024 * 1024

    def task_save_image(self, data_url: str) -> str:
        """{success, path} or {success: false, code: invalid | not_image | too_large | error}."""
        import base64
        import chat_images
        import sf_config
        try:
            head, _, enc = str(data_url or "").partition(",")
            if not head.startswith("data:") or not enc or len(enc) * 3 // 4 > self.BOARD_IMAGE_MAX:
                return json.dumps({"success": False, "code": "too_large" if enc and head.startswith("data:") else "invalid"})
            raw = base64.b64decode(enc)
            mime = chat_images.sniff(raw[:16])
            if not mime:
                return json.dumps({"success": False, "code": "not_image"})
            folder = sf_config.state_dir() / "board-images"
            folder.mkdir(parents=True, exist_ok=True)
            cutoff = time.time() - 183 * 86400
            for f in folder.glob("board_*"):
                try:
                    if f.stat().st_mtime < cutoff:
                        f.unlink()
                except OSError:
                    pass
            ext = {"image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp", "image/bmp": "bmp"}.get(mime, "png")
            path = folder / f"board_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.{ext}"
            path.write_bytes(raw)
            return json.dumps({"success": True, "path": str(path)}, ensure_ascii=False)
        except Exception as e:
            _swallow("Api.task_save_image")
            return json.dumps({"success": False, "code": "error", "message": str(e)[:120]}, ensure_ascii=False)

    def _answer_tell(self, sid: str, line: str) -> bool:
        """Tell the asker of one answer, in its tab on this computer, the line a single reply would type there."""
        if not sid or sid not in getattr(self, "sessions", {}) or not line.strip() or len(line) > 4000:
            return False
        try:
            return bool(json.loads(self.chat_send(sid, line, False)).get("success"))
        except Exception:
            return False

    def task_answer_all(self, payload_json) -> str:
        """Send a round from the board's table: {"answers": [{"id": N, "text": "…", "action": "reply" | "note" | "done"}]}. Each row does
        what the single action does: reply (the default, for callers from before the sheets) is a 回覆 (`task_user_act(id, 'done',
        text)`: the decision is marked done with the answer; text required), note is `task_user_act(id, 'note', text)` (text required,
        the task stays open), done is `task_user_act(id, 'done', text)` (text may be empty). `tell` names who should hear it; a row's own
        `tell: {sid, line}` is typed into that tab here in this same call. An empty reply / note is not sent, an unknown action is
        refused. When at least one went through, ONE message summarises the round for the first primary bot (the tidy's delivery
        and wake path). JSON {success (any sent), sent, failed, skipped, results: [{id, action, success, code, message, tell}],
        summary: {success, code, message, to}}."""
        try:
            got = json.loads(payload_json or "{}")
            rows = got.get("answers") if isinstance(got, dict) else got
            if not isinstance(rows, list):
                raise ValueError("answers")
        except (ValueError, TypeError):
            return json.dumps({"success": False, "code": "invalid", "message": _("Not accepted: answers must be a list.", "不接受：要給一份回答清單。")}, ensure_ascii=False)
        results, sent, seen = [], [], set()
        for row in rows[:BOARD_MAX]:              # a whole list in one round (the table's 「不用管」 can fill every question)
            row = row if isinstance(row, dict) else {}
            raw, text = row.get("id"), str(row.get("text") or "").strip()
            try:
                tid = int(str(raw).lstrip("#"))
            except ValueError:
                results.append({"id": raw, "success": False, "code": "invalid", "message": _("a task number, e.g. 12", "要給任務編號，例如 12")})
                continue
            try:
                action = board_table.action_of(row.get("action"))
            except ValueError:
                results.append({"id": tid, "success": False, "code": "invalid", "message": _(
                    f"Not accepted: unknown action {str(row.get('action'))[:20]!r} (reply, note or done).", f"不接受：不認得的動作 {str(row.get('action'))[:20]}（要是 reply、note 或 done）。")})
                continue
            if tid in seen:
                results.append({"id": tid, "success": False, "code": "duplicate", "message": _(f"#{tid} is listed twice.", f"#{tid} 重複了。")})
                continue
            seen.add(tid)
            if not text and action != "done":
                results.append({"id": tid, "action": action, "success": False, "code": "empty", "message": _(
                    "Write something first.", "要先寫點什麼。") if action == "note" else _("Write your answer first.", "要先寫下你的決定或回答。")})
                continue
            try:
                question = ss.get(tid, events=False)["title"]
            except Exception:
                question = ""
            r = json.loads(self.task_user_act(tid, "note" if action == "note" else "done", text))
            results.append({"id": tid, "action": action, "success": bool(r.get("success")), "code": r.get("code") or ("sent" if r.get("success") else "error"),
                            "message": r.get("message") or "", "tell": r.get("tell") or ""})
            tell = row.get("tell") if isinstance(row.get("tell"), dict) else None
            if r.get("success") and tell:
                results[-1]["told"] = self._answer_tell(str(tell.get("sid") or ""), str(tell.get("line") or ""))
            if r.get("success"):
                sent.append((tid, question, text, action))
        n_skip = sum(1 for r in results if r["code"] in ("empty", "duplicate"))
        out = {"success": bool(sent), "sent": len(sent), "failed": len(results) - len(sent) - n_skip, "skipped": n_skip, "results": results,
               "summary": self._answers_summary(sent) if sent else {"success": False, "code": "none", "message": "", "to": ""}}
        return json.dumps(out, ensure_ascii=False)

    def _answers_summary(self, sent: list) -> dict:
        """The one message about a round of answers, to the first primary bot: a tab it has gets it as an agent's message
        would (queued while busy), a resting one is woken the way the tidy wakes it. Nothing here can fail an answer."""
        role, sid, label = self._bots_primary_tab()
        if not role:
            return {"success": False, "code": "no_primary", "to": "", "message": _(
                "There is no primary bot, so no summary was sent.", "還沒有主要 bot，所以沒有送摘要。")}
        text = board_table.answers_text(sent)
        if not sid:
            self._tidy_spawn(lambda: self._tidy_wake_send(role, label, text, {"at": time.time()}, last="_batch_last", what="batch answer"))
            return {"success": True, "code": "waking", "to": label, "message": _(
                f"{label} was resting; waking it to hear the summary.", f"{label} 在休息，正在叫醒它聽這一輪的摘要。")}
        res = self._tidy_send(sid, label, text, what="batch answer")
        if not res.get("success"):
            return {"success": False, "code": "send_failed", "to": label, "message": _(
                f"Could not reach {label}: {res.get('message') or 'unknown'}", f"送不進 {label} 的分頁：{res.get('message') or '原因不明'}")}
        queued = bool(res.get("queued"))
        return {"success": True, "code": "queued" if queued else "sent", "to": label, "message": _(
            f"Gave {label} the summary" + (" (it is busy: it goes in when its turn ends)." if queued else "."),
            f"已把這一輪的摘要交給 {label}" + ("（它正在忙，做完手上的就會看到）。" if queued else "。"))}

    def task_related_request(self, force=False) -> str:
        """The table's 「請主要 bot 標出相關題目」: ONE message to the first primary bot listing every open question with its
        full text, asking it to write `sfctl task note N "相關 #M：…"` where questions depend on each other. Cooldown
        TIDY_COOLDOWN_S unless `force`. JSON {success, code, message, count, to}; code is sent / queued / waking, or
        why not: no_primary, nothing (fewer than two questions), recent, send_failed."""
        try:
            r = self._task_related(bool(force))
        except ss.Unavailable as e:
            r = {"success": False, "code": e.code, "message": _(e.en, e.zh)}
        return json.dumps({k: r.get(k) for k in ("success", "code", "message", "count", "to")}, ensure_ascii=False)

    def _task_related(self, force: bool, now: float = None) -> dict:
        def refuse(code, en, zh, **more):
            return dict(more, success=False, code=code, message=_(en, zh))

        now = time.time() if now is None else now
        role, sid, label = self._bots_primary_tab()
        if not role:
            return refuse("no_primary", "There is no primary bot to ask. Make one in the bots list first.", "還沒有主要 bot，沒有人可以幫忙標。先在 bot 清單裡指定一位。")
        tasks = sorted(ss.listing(owner=ss.USER, kind="decision", limit=200), key=lambda t: t.get("created_at") or 0)
        if len(tasks) < 2:
            return refuse("nothing", "Fewer than two questions are waiting; there is nothing to compare.", "等你決定的題目不到兩題，沒有可以比對的。")
        base = {"count": len(tasks), "to": label}
        last = getattr(self, "_related_last", None)
        if last and not force and now - last["at"] < TIDY_COOLDOWN_S:
            wait = int((TIDY_COOLDOWN_S - (now - last["at"])) // 60) + 1
            return refuse("recent", f"Already asked {last['label']} at {_when(last['at'])[-5:]}; wait {wait} min.",
                          f"{_when(last['at'])[-5:]} 已經請 {last['label']} 標過了，再等 {wait} 分鐘。", **base)
        text = board_table.related_text(tasks)
        mark = {"at": now, "role": role, "label": label, "ids": [t["id"] for t in tasks]}
        if not sid:
            self._related_last = mark
            self._tidy_spawn(lambda: self._tidy_wake_send(role, label, text, mark, last="_related_last", what="related questions"))
            return dict(base, success=True, code="waking", message=_(
                f"Asked {label} to mark the related questions. It was resting; waking it now.", f"已請 {label} 標出相關題目。它在休息，正在叫醒。"))
        res = self._tidy_send(sid, label, text, what="related questions")
        if not res.get("success"):
            return dict(base, **refuse("send_failed", f"Could not reach {label}: {res.get('message') or 'unknown'}",
                                       f"送不進 {label} 的分頁：{res.get('message') or '原因不明'}"))
        self._related_last = mark
        queued = bool(res.get("queued"))
        return dict(base, success=True, code="queued" if queued else "sent", message=_(
            f"Asked {label} to mark the related questions" + (" (it is busy: the request goes in when its turn ends)." if queued else "."),
            f"已請 {label} 標出相關題目" + ("（它正在忙，做完手上的就會看到）。" if queued else "。")))

    def _tasks_link_check(self, task_id):
        """Before an A2A message `--for-task N` goes: (int id, "") or (None, why not)."""
        try:
            n = int(str(task_id).lstrip("#"))
            t = ss.get(n, events=False)
        except (ValueError, TypeError):
            return None, _(f"--for-task: {task_id} is not a task number", f"--for-task：{task_id} 不是任務編號")
        except ss.NotFound:
            return None, _(f"--for-task: no task #{task_id}", f"--for-task：沒有 #{task_id} 這件任務")
        except ss.Unavailable as e:
            return None, _(e.en, e.zh)
        if t["status"] in ss.CLOSED:
            return None, _(f"--for-task: #{n} is closed ({t['status']})", f"--for-task：#{n} 已經結束（{_status(t['status'])}）")
        return n, ""

    def _tasks_link_line(self, task_id: int, remote: bool) -> str:
        """The line the message carries, so the other side can write on the same task."""
        if remote:
            return _(f"\n\n(Part of task #{task_id} on the sender's computer; report back with a2a-result.)",
                     f"\n\n（這是對方電腦上任務 #{task_id} 的一部分；用 a2a-result 回報即可。）")
        return _(f"\n\n(Part of task #{task_id}: `sfctl task show {task_id}` to see it, "
                 f"`sfctl task note {task_id} \"…\"` to write progress on it.)",
                 f"\n\n（這是任務 #{task_id} 的一部分：`sfctl task show {task_id}` 看全貌，"
                 f"`sfctl task note {task_id} \"…\"` 把進度記上去。）")

    def _tasks_link_sent(self, task_id: int, kind: str, target: str, res: dict, from_sid: str) -> None:
        """A message went out for a task: one event (its id as ref, so the result finds the task),
        and a hand-off makes the task wait on whoever got it."""
        try:
            d = (res or {}).get("details") or {}
            if not ((res or {}).get("success") or d.get("delivered")):
                return
            actor = self._tasks_actor(from_sid)
            who = self._tasks_name(target, actor) if "/" not in target else target
            ss.note(task_id, _(f"{kind} to {who}", f"{'交辦給' if kind == 'handoff' else '傳訊給'} {who}"),
                    actor=actor, kind=kind, ref=str(d.get("id") or ""))
            if kind == "handoff":
                ss.update(task_id, actor=actor, waiting_on=who, status="waiting")
        except Exception:
            _swallow("tasks:link-sent")

    def _tasks_link_result(self, handoff_id: str, from_sid: str, from_label: str, text: str, res: dict) -> None:
        """A hand-off's result came back: written on its task, which goes back to its owner (doing)."""
        try:
            if not (res or {}).get("success"):
                return
            n = ss.find_by_ref("handoff", handoff_id)
            if not n:
                return
            actor = self._tasks_actor(from_sid) if from_sid else (from_label or "a2a")
            ss.note(n, str(text or "")[:ss.TEXT_MAX] or _("(empty result)", "（空的結果）"), actor=actor,
                    kind="result", ref=handoff_id)
            t = ss.get(n, events=False)
            if t["status"] == "waiting":
                self._budget_observe(ss.update(n, actor=actor, waiting_on="", status="doing"))
        except Exception:
            _swallow("tasks:link-result")

    def _tasks_brief(self, role: str, limit: int = 12) -> str:
        """For a waking bot's brief: its open tasks and what other bots wait on it; "" when none or the
        store is unavailable."""
        try:
            mine = ss.listing(owner=role, limit=limit)
            waiting = [t for t in ss.listing(status="open", limit=200) if t["waiting_on"] == role and t["owner"] != role]
        except Exception:
            return ""
        rows = []
        for t in mine:
            rows.append(line(t))
            rows.extend(board_card.card_lines(t, detail_max=board_card.BRIEF_DETAIL))
        if waiting:
            rows.append(_("Waiting on you:", "在等你的："))
            rows.extend(line(t) for t in waiting[:limit])
        return "\n".join(rows)

    BUDGET_TICK_S = 300

    def _card_roles(self, cfg: dict = None) -> dict:
        """{role: label} of the bots that live on this computer (an external bot is not one)."""
        raw = (cfg or api_bots._cfg()).get("agent_roster") or {}
        return {r: bots.label_of(r, e) for r, e in raw.items() if bots.is_bot(e) and not bots.is_external(e)}

    def task_card_form(self) -> str:
        """What the board's form needs: {success, bots: [{role, label, primary, awake}], primary} (the local bots only; `primary`
        is the first primary bot's role, '' when there is none). The usage line is asked for separately (`task_card_usage`)."""
        try:
            cfg = api_bots._cfg()
            on = self._bots_enabled()
            roles = self._card_roles(cfg) if on else {}
            primary = bots.primary_role(cfg.get("agent_roster") or {}) if on else ""
            awake = {self._bots_role_of(s, cfg) for s in self._live_sids()} if on else set()
            rows = [{"role": r, "label": lb, "primary": r in bots.primary_roles(cfg.get("agent_roster") or {}), "awake": r in awake}
                    for r, lb in roles.items()]
            return json.dumps({"success": True, "bots": rows, "primary": primary if primary in roles else ""}, ensure_ascii=False)
        except Exception as e:
            _swallow("Api.task_card_form")
            return json.dumps({"success": False, "code": "error", "message": str(e)[:120]}, ensure_ascii=False)

    def task_card_usage(self, role="") -> str:
        """The weekly quota of the account a bot runs on (`role` '' = the first primary bot's): {success, role, label, cli, account,
        pct, reset, reset_epoch} or {success: false, ..., error}. It reads what the usage pill and the accounts panel read (cached
        readings), and can take a few seconds, so the form asks after it is open."""
        try:
            role = str(role or "").strip() or self._bots_primary_tab()[0]
            if not role or role not in self._card_roles():
                return json.dumps({"success": False, "role": role, "error": "no_bot"}, ensure_ascii=False)
            r = self._board_usage(role)
            return json.dumps(dict(r, success=bool(r.get("ok"))), ensure_ascii=False)
        except Exception as e:
            _swallow("Api.task_card_usage")
            return json.dumps({"success": False, "error": "error", "message": str(e)[:120]}, ensure_ascii=False)

    def _board_usage(self, role: str) -> dict:
        """The weekly reading for the account `role` runs on: its tab's own account while it is awake (the pill's path for that tab), else
        the account the computer is signed in as (the pill's path with no tab). {ok, role, label, ai, cli, account, acct, pct, reset,
        reset_epoch, error}; never raises."""
        out = {"ok": False, "role": role, "label": "", "ai": "", "cli": "", "account": "", "acct": "", "pct": None, "reset": "",
               "reset_epoch": None, "error": ""}
        try:
            cfg = api_bots._cfg()
            e = (cfg.get("agent_roster") or {}).get(role) or {}
            out["label"] = bots.label_of(role, e)
            cmd = str(e.get("cmd") or "")
            ai = usage_probe.detect_ai(cmd)
            if not ai:
                out["error"] = "not_ai"
                return out
            out["ai"], out["cli"] = ai, (usage_probe.PROVIDER_SPECS.get(ai) or {}).get("label") or ai
            sid = next((x for x in self._live_sids() if self._bots_role_of(x, cfg) == role), "")
            sess = self.sessions.get(sid) if sid else None
            data = self._probe_session_data(sess) if sess else usage_probe.probe_data(cmd)
            if data.get("error") and not data.get("week"):
                out["error"] = str(data["error"])
                return out
            w = data.get("week") or {}
            if w.get("pct") is None:
                out["error"] = "no_week"
                return out
            out.update(account=str(data.get("account") or ""), pct=float(w["pct"]), reset=str(w.get("reset") or ""),
                       reset_epoch=w.get("reset_epoch"), ok=True)
            out["acct"] = f"{ai}:{out['account']}"
        except Exception as ex:
            _swallow("tasks:board-usage")
            out["error"] = type(ex).__name__
        return out

    def task_user_create(self, payload_json) -> str:
        """The board's 「＋ 開卡」: the person opens a card themselves. `payload_json`: {title (required, at most 200), detail (at most 8000), owner
        (a local bot's name; '' = the first primary bot gets it to hand out), budget_pct (0 to 100 or null), due ('2026-11-20 18:00', a date,
        +3h… or ''), urgency (urgent | important | low | ''), done_when (at most 200)}. The card is the person's (`origin` board, requester user);
        an awake owner is handed one line now, a resting one reads it in its next brief. JSON {success, task, to, awake} or {success: false,
        code, message}."""
        try:
            raw = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
        except ValueError:
            raw = None
        try:
            if not self._bots_enabled():
                raise board_card.Refused("bots_off", "Bots are off, so there is nobody to give the card to. Turn them on in Settings first.",
                                         "Bots 沒有打開，沒有人可以接這張卡。先在設定裡打開。")
            cfg = api_bots._cfg()
            f = board_card.parse_form(raw, roles=self._card_roles(cfg), primary=bots.primary_role(cfg.get("agent_roster") or {}))
            assign = f.pop("assign")
            t = ss.add(f["title"], actor=ss.USER, owner=f["owner"], requester=ss.USER, kind="work",
                       next_step=_("Hand it to the right bot: sfctl task update <number> --owner <bot>", "分派給合適的 bot：sfctl task update <編號> --owner <bot>") if assign else "",
                       due_at=f["due_at"], origin=board_card.ORIGIN, detail=f["detail"], budget_pct=f["budget_pct"],
                       done_when=f["done_when"], urgency=f["urgency"])
            role = t["owner"]
            sid = next((x for x in self._live_sids() if self._bots_role_of(x, cfg) == role), "")
            label = self._card_roles(cfg).get(role, role)
            if sid:
                self._budget_spawn(lambda: self._card_announce(sid, label, t, assign))
                self._budget_observe(t, started=True)
            return json.dumps({"success": True, "task": board_card.decorate(t), "to": label, "awake": bool(sid), "assign": assign,
                               "message": _(f"Opened #{t['id']}.", f"已開卡 #{t['id']}。")}, ensure_ascii=False)
        except board_card.Refused as e:
            return json.dumps({"success": False, "code": e.code, "message": _(e.en, e.zh)}, ensure_ascii=False)
        except ss.Unavailable as e:
            return json.dumps({"success": False, "code": e.code, "message": _(e.en, e.zh)}, ensure_ascii=False)
        except (ValueError, TypeError) as e:
            return json.dumps({"success": False, "code": "invalid", "message": _(f"Not accepted: {e}", f"不接受：{e}")}, ensure_ascii=False)

    def _card_announce(self, sid: str, label: str, t: dict, assign: bool) -> None:
        """The line to an awake owner, through the delivery the tidy and a round's summary use (queued while its turn runs).
        Nothing here can fail the card."""
        try:
            res = self._tidy_send(sid, label, board_card.announce_text(t, assign), what="board card")
            if not (res or {}).get("success"):
                _dlog("tasks", f"board card #{t['id']}: could not tell {label}: {(res or {}).get('message') or 'unknown'}")
        except Exception:
            _swallow("tasks:card-announce")

    @staticmethod
    def _budget_spawn(fn) -> None:
        threading.Thread(target=fn, daemon=True, name="tasks-budget").start()

    def _budget_observe(self, t: dict, started: bool = False) -> None:
        """A card's state changed (or was made for an awake bot): read the account's weekly % when work starts (the owner
        sets it doing, or `started`), and again when it ends. Runs on a thread of its own and never raises; a card with no
        budget costs one dict lookup."""
        try:
            if t.get("budget_pct") is None or not board_card.is_own(t):
                return
            st = t.get("status")
            begin = (started or st == "doing") and st in ss.OPEN and t.get("bud_owner") != t.get("owner")
            end = st in ss.CLOSED and t.get("bud_start") is not None and (t.get("bud_end_at") or 0) < (t.get("closed_at") or 0)
            if not (begin or end):
                return
            self._budget_spawn(lambda: self._budget_read(t["id"], "start" if begin else "end"))
        except Exception:
            _swallow("tasks:budget-observe")

    def _budget_read(self, tid: int, which: str) -> None:
        try:
            t = ss.get(tid, events=False)
            r = self._board_usage(t["owner"])
            now = time.time()
            if not r.get("ok"):
                ss.set_budget(tid, _("Budget: the quota could not be read (%s), so this card's use is not measured." % (r.get("error") or "?"),
                                     "預算：讀不到額度（%s），這張卡的用量沒有量到。" % (r.get("error") or "?")), actor="budget",
                              **({"bud_owner": t["owner"], "bud_start": None} if which == "start" else {}))
                return
            if which == "start":
                ss.set_budget(tid, _(f"Budget: work started; {r['cli']} week at {r['pct']:g}% (about, from the usage readout)",
                                     f"預算：開工，{r['cli']} 本週用了 {r['pct']:g}%（約，來自用量讀數）"), actor="budget", bud_acct=r["acct"], bud_owner=t["owner"],
                              bud_start=r["pct"], bud_start_reset=r.get("reset_epoch"), bud_end=None, bud_end_at=None)
                return
            used = board_card.used_since_start(t, r)
            if used is None:
                ss.set_budget(tid, _("Budget: finished, but the two readings are not of one account and week, so the use is unknown.",
                                     "預算：做完了，但前後兩次不是同一個帳號或同一週，用量不明。"), actor="budget", bud_end=None, bud_end_at=now)
                return
            ss.set_budget(tid, _(f"Budget: finished; {r['cli']} week at {r['pct']:g}%, about {used:g}% used (approximate)",
                                 f"預算：做完了，{r['cli']} 本週 {r['pct']:g}%，約用了 {used:g}%（概略）"), actor="budget", bud_end=r["pct"], bud_end_at=now)
            self._budget_check(ss.get(tid, events=False), used)
        except Exception:
            _swallow("tasks:budget-read")

    def _budget_check(self, t: dict, used) -> None:
        """Past its budget: the card is marked (`bud_over_at`, so it stays marked and the person is told once, also after a restart) and
        the person gets one notice. Nothing is stopped."""
        if used is None or t.get("budget_pct") is None or t.get("bud_over_at") is not None or used <= float(t["budget_pct"]):
            return
        now = time.time()
        ss.set_budget(t["id"], _(f"Budget: over the {board_card._pct(t['budget_pct'])} budget (about {used:g}% used).",
                                 f"預算：超過 {board_card._pct(t['budget_pct'])} 的預算（約用了 {used:g}%）。"), actor="budget", bud_over_at=now)
        self._budget_notice(board_card.over_text(t, used))

    def _budget_notice(self, text: str) -> None:
        """One notice to the person through the paths the app already has: the phones' push (what `sfctl notify` and a decision use)
        and the desktop's system notification (what the ops TV uses)."""
        try:
            self._push_notify({"sid": "", "status": "INFO", "message": text, "label": "ShellBot"})
        except Exception:
            _swallow("tasks:budget-push")
        try:
            import desktop_notify
            desktop_notify.send("ShellBot", text)
        except Exception:
            _swallow("tasks:budget-desktop")

    def _budget_tick(self, now: float) -> None:
        """The status monitor's pass: every BUDGET_TICK_S, on a thread, the open doing cards with a budget are read against their first
        reading (cached readings: the same numbers the usage pill shows). Cheap when none has a budget."""
        try:
            if now - getattr(self, "_budget_next", 0.0) < self.BUDGET_TICK_S or getattr(self, "_budget_busy", False):
                return
            self._budget_next, self._budget_busy = now, True
            self._budget_spawn(self._budget_scan)
        except Exception:
            _swallow("tasks:budget-tick")

    def _budget_scan(self) -> None:
        try:
            for t in ss.budgeted():
                r = self._board_usage(t["owner"])
                used = board_card.used_since_start(t, r)
                if used is not None and used > float(t["budget_pct"]):
                    ss.set_budget(t["id"], bud_end=r["pct"], bud_end_at=time.time())
                    self._budget_check(ss.get(t["id"], events=False), used)
        except ss.Unavailable:
            pass
        except Exception:
            _swallow("tasks:budget-scan")
        finally:
            self._budget_busy = False

    def _tasks_tick(self, now: float) -> None:
        """Called by the status monitor on every pass: cheap, never raises. The first upkeep runs a few
        minutes after the app starts, then once a day (state_store.maintain keeps its own day)."""
        try:
            nxt = getattr(self, "_tasks_next", 0.0)
            if not nxt:
                self._tasks_next = now + FIRST_TICK_S
                return
            self._budget_tick(now)
            if now < nxt or getattr(self, "_tasks_busy", False):
                return
            self._tasks_next, self._tasks_busy = now + 3600, True
            threading.Thread(target=self._tasks_upkeep, daemon=True, name="tasks-upkeep").start()
        except Exception:
            _swallow("tasks:tick")

    def _tasks_upkeep(self):
        try:
            ss.maintain()
        except ss.Unavailable:
            pass
        except Exception:
            _swallow("tasks:upkeep")
        finally:
            self._tasks_busy = False

    def _tasks_lists(self) -> dict:
        """The three lists, from the store (raises ss.Unavailable): what the page, a paired machine's office
        board and the phone read. Each list holds at most BOARD_MAX; `totals` says how many there really are
        (decisions: waiting for the person; open: every open task), so a board never shows a cut list as all."""
        out = {"decisions": ss.listing(owner=ss.USER, kind="decision", limit=BOARD_MAX),
               "stuck": ss.stuck(),
               "open": ss.listing(limit=BOARD_MAX)}
        out = {k: [board_card.decorate(t) for t in v] for k, v in out.items()}
        out["totals"] = {"decisions": ss.count(owner=ss.USER, kind="decision"), "open": ss.count(), "max": BOARD_MAX}
        return out

    def tasks_overview(self) -> str:
        """The person's three lists: waiting for their decision, stuck, open. JSON."""
        try:
            out = {"success": True, **self._tasks_lists()}
            last = getattr(self, "_tidy_last", None)
            out["tidy"] = {"at": last["at"], "to": last["label"], "count": len(last["ids"])} if last else None
            deliv = self._deliv_overview() if hasattr(self, "_deliv_overview") else None
            if deliv is not None:
                out["deliverables"] = deliv
            return json.dumps(out, ensure_ascii=False)
        except ss.Unavailable as e:
            return json.dumps({"success": False, "code": e.code, "message": _(e.en, e.zh)}, ensure_ascii=False)

    def _tasks_for_peer(self, args: dict) -> dict:
        """GET /link/tasks?rev=: the same three lists for a paired machine that may control this one (its
        office draws them as a read-only board). `rev` hashes the lists but not `idle_s`, which grows with the
        clock; a caller that sends its last rev gets {"unchanged": true} back. The texts were masked when
        the store wrote them."""
        try:
            lists = self._tasks_lists()
        except ss.Unavailable as e:
            return {"ok": False, "success": False, "code": e.code, "message": _(e.en, e.zh)}
        calm = dict(lists, stuck=[{k: v for k, v in t.items() if k != "idle_s"} for t in lists["stuck"]])
        rev = hashlib.sha1(json.dumps(calm, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:12]
        if str(args.get("rev") or "") == rev:
            return {"ok": True, "success": True, "rev": rev, "unchanged": True}
        return {"ok": True, "success": True, "rev": rev, **lists}

    def task_detail(self, task_id) -> str:
        """One task with what happened to it, newest first (at most 20 events), as JSON: the
        office's task board opens a row with it. Read only; the store masked the texts when it
        wrote them."""
        try:
            t = board_card.decorate(ss.get(int(str(task_id).lstrip("#")), limit=20), detail=True)
            t["events"] = list(reversed(t.get("events") or []))
            return json.dumps({"success": True, "task": t}, ensure_ascii=False)
        except ss.Unavailable as e:
            return json.dumps({"success": False, "code": e.code, "message": _(e.en, e.zh)}, ensure_ascii=False)
        except ss.NotFound:
            return json.dumps({"success": False, "code": "not_found",
                               "message": _(f"No task #{task_id}.", f"沒有 #{task_id} 這件任務。")}, ensure_ascii=False)
        except (ValueError, TypeError):
            return json.dumps({"success": False, "code": "invalid",
                               "message": _("a task number, e.g. 12", "要給任務編號，例如 12")}, ensure_ascii=False)
