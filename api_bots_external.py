"""Api mixin — the bots that live outside ShellBot (settings.experimental_bots; split from api_bots.py).

js_api: bots_external_info, bots_external_send, bots_external_chat.
Hooks a2a_host, tab_delivery and grok_link call: _bots_external_target / _bots_external_deliver /
_bots_external_label (A2A to and from a bot that lives outside ShellFrame: its webhook, or the local Dot
mailbox, dot_local.py).
"""

import json
import socket

import bots
import dot_local
import ext_turns
import grok_link
import sf_lang
import sf_notify
import term_text
from api_host import main
from sf_log import _swallow

_ = sf_lang.pick


def _cfg() -> dict:
    return main.load_config()


class BotsExternalApiMixin:
    def _bots_external_target(self, role: str):
        e = (_cfg().get("agent_roster") or {}).get(role)
        return e["bot"]["external"] if bots.is_external(e) else None

    def _bots_external_label(self, role: str) -> str:
        e = (_cfg().get("agent_roster") or {}).get(role)
        return bots.label_of(role, e) if bots.is_external(e) else ""

    def _bots_external_deliver(self, role: str, payload: dict) -> dict:
        """POST one A2A message to an external bot's webhook. Never raises."""
        ext = self._bots_external_target(role)
        label = self._bots_external_label(role) or role
        if not ext:
            return {"success": False, "message": _(f'"{label}" is not an external bot', f"「{label}」不是外部 bot")}
        if ext.get("url") == dot_local.URI:     # the local Dot mailbox: parked on this Mac, nothing is POSTed
            return dot_local.enqueue(role, payload)
        if bots.unsupported_address(ext):        # kept as stored, never sent to (no network, no record)
            return {"success": False,
                    "message": _(f'"{label}" has an address this version cannot send to (not an http:// or https:// '
                                 "webhook). Edit it and paste a webhook, or delete this bot; its settings are kept as they are",
                                 f"「{label}」的位址這版送不了（不是 http:// 或 https:// 開頭的 webhook）。"
                                 "請到「編輯」改貼 webhook，或刪掉這個 bot；它的設定原樣保留")}
        if not ext.get("url"):
            return {"success": False,
                    "message": _(f'"{label}" lives outside ShellBot and has no webhook yet '
                                 "(click it in the sidebar → Edit, paste the webhook)",
                                 f"「{label}」住在 ShellBot 外面，但還沒設定 webhook（在側欄點它 → 編輯，貼上 webhook）")}
        body = bots.external_payload(
            kind=payload.get("kind") or "send", msg_id=payload.get("id") or "",
            text=payload.get("text") or "", from_label=payload.get("from_label") or "",
            from_sid=payload.get("from_sid") or "", to_role=role, machine=socket.gethostname())
        body, cfg = grok_link.deliver_prep(role, ext, body, _cfg())
        grok_link.sending(role, body)           # the id is answerable before the POST returns
        try:
            ok, info = sf_notify.send(body, cfg, timeout=8.0)
        except Exception:
            grok_link.sent(role, body, {"success": False})
            raise
        answered = grok_link.sent(role, body, {"success": ok})
        if ok:
            return {"success": True, "message": _(f"Sent to {label}'s webhook", f"已送到「{label}」的 webhook")}
        why = sf_notify.scrub(info, cfg)
        if answered:        # it answered before its webhook reported failure: it has the message, so a resend would double it
            return {"success": True, "message": _(f"{label} already answered (its webhook reported: {why})",
                                                  f"「{label}」已經回覆了（它的 webhook 回報：{why}）")}
        return {"success": False, "message": _(f"Could not reach {label}: {why}", f"送不到「{label}」：{why}")}

    def bots_external_info(self, role: str) -> str:
        cfg = _cfg()
        e = (cfg.get("agent_roster") or {}).get(role)
        if not bots.is_external(e):
            return json.dumps({"success": False, "message": _(f'"{role}" is not an external bot', f"「{role}」不是外部 bot")})
        label = bots.label_of(role, e)
        log = []
        try:
            import agent_link
            for x in agent_link.history(200):
                if role in (x.get("target"), x.get("to_role")) or x.get("from_sid") == f"ext:{role}" \
                        or x.get("from_label") == label:
                    row = {k: x.get(k) for k in ("kind", "from_label", "from_sid", "target", "text", "reason")}
                    if isinstance(row.get("text"), str):      # the record keeps the words as they came; shown, they lose
                        row["text"] = term_text.strip_hidden(row["text"])   # what hides or reorders text
                    log.append(row)
        except Exception:
            _swallow("bots:external_log")
        if (self._bots_external_target(role) or {}).get("url") == dot_local.URI:
            routine = _("Ask Dot in ChatGPT to read the local ShellBot mailbox; no webhook or key is needed.",
                        "請在 ChatGPT 對話中叫 Dot 來讀本機 ShellBot 收件匣，不用 webhook 或金鑰。")
        else:
            routine = grok_link.editor_routine(role, label, _cfg()) or bots.routine_instruction(role, label)
        return json.dumps({"success": True, "routine": routine,
                           "log": log[-20:][::-1]}, ensure_ascii=False)

    def bots_external_chat(self, role: str, rev: str = "") -> str:
        """The panel's conversation with an external bot (ext_turns.view); this window only, no HTTP or phone route."""
        if not bots.is_external((_cfg().get("agent_roster") or {}).get(role)):
            return json.dumps({"success": False, "message": _(f'"{role}" is not an external bot', f"「{role}」不是外部 bot")})
        return json.dumps(dict(ext_turns.view(role, rev or ""), success=True), ensure_ascii=False)

    def bots_external_send(self, role: str, text: str, retry_of: str = "") -> str:
        """The user writes to an external bot from the panel: straight to its webhook,
        recorded in the A2A log so both directions read as one thread, and kept as a turn of its conversation
        (a failed one too; `retry_of` is the failed turn this sends again)."""
        text = (text or "").strip()
        if not text:
            return json.dumps({"success": False, "message": _("Nothing to send", "內容是空的")})
        import uuid
        import agent_link
        msg_id = uuid.uuid4().hex[:12]
        agent_link.remember_outbound(msg_id, origin_sid="ui", target=role,
                                     from_label=_("the user (ShellBot)", "使用者（ShellBot）"))
        res = self._bots_external_deliver(role, {"kind": "send", "id": msg_id, "text": text,
                                                 "from_label": _("the user (ShellBot)", "使用者（ShellBot）"), "from_sid": "ui"})
        ext_turns.append_you(role, text, msg_id, res.get("success"), res.get("message"), retry_of or "")
        try:
            agent_link.record({"kind": "message" if res.get("success") else "failed",
                               "reason": "" if res.get("success") else res.get("message"),
                               "text": text[:200], "target": role, "msg_id": msg_id,
                               "from_sid": "ui", "from_label": _("the user (ShellBot)", "使用者（ShellBot）")})
        except Exception:
            _swallow("bots:external_send_log")
        return json.dumps(res, ensure_ascii=False)
