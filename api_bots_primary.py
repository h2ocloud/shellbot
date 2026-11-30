"""Api mixin — the primary bots (up to two: first, second). Storage rules live in bots_primary.py.

js_api: bots_set_primary.
Hooks others call: _bots_primary_tab (the FIRST primary: Telegram's default, the board's tidy, a computer's
`primary` name), _bots_primary_tabs (both, for what every primary may do: tg-send, the ⭐), _bots_link_primary
(POST /link/bots/primary).
"""

import json

import bots
import bots_primary
import sf_lang
from api_host import main

_ = sf_lang.pick


def full_message() -> str:
    return _("There are already two primary bots; take one off its card first",
             "已經有兩個主要 Bot 了，要先拿掉其中一個")


class BotsPrimaryApiMixin:
    def _bots_primary_tabs(self, cfg: dict = None) -> list:
        """[(role, sid, label)] of the primary bots that live in ShellBot, first then second, sid '' while one
        sleeps; [] when bots are off or there is none."""
        if not self._bots_enabled():
            return []
        cfg = cfg or main.load_config()
        raw = cfg.get("agent_roster") or {}
        live = self._live_sids()
        out = []
        for role in bots.primary_roles(raw):
            if bots.is_external(raw.get(role)):
                continue
            sid = next((s for s in live if self._bots_role_of(s, cfg) == role), "")
            out.append((role, sid, bots.label_of(role, raw[role])))
        return out

    def _bots_primary_tab(self, cfg: dict = None):
        """(role, sid, label) of the FIRST primary bot, sid '' while it sleeps; ('', '', '') when bots are
        off, there is none, or it lives outside ShellBot."""
        if not self._bots_enabled():
            return "", "", ""
        cfg = cfg or main.load_config()
        raw = cfg.get("agent_roster") or {}
        role = bots.primary_role(raw)
        if not role or bots.is_external(raw.get(role)):
            return "", "", ""
        return next((t for t in self._bots_primary_tabs(cfg) if t[0] == role), ("", "", ""))

    def _bots_link_primary(self, args: dict) -> dict:
        """POST /link/bots/primary {"role", "slot"?}: put a bot on a card. An app that sends no slot means the
        first (the only one it knows); slot 2 is the second. An empty role takes that card's bot off."""
        role = str(args.get("role") or "").strip()
        try:
            slot = 2 if int(args.get("slot") or 1) == 2 else 1
        except (TypeError, ValueError):
            slot = 1
        return self._link_editable(role)[1] or json.loads(self.bots_set_primary(role, slot))

    def bots_set_primary(self, role: str, slot: int = 0) -> str:
        """Put a bot on a top card, or take one off (role ''). slot 1 / 2: that card (a bot already on the other
        one swaps with it, the bot that was there leaves). slot 0: the next free card, refused when both are
        taken; with role '' every card is emptied."""
        role = (role or "").strip()
        try:
            slot = int(slot or 0)
        except (TypeError, ValueError):
            slot = 0
        slot = slot if slot in (1, 2) else 0
        out = {}

        def _mut(cfg):
            roster = cfg.get("agent_roster") or {}
            if not role:
                bots_primary.remove(roster, "", slot)
                return
            err = bots_primary.place(roster, role, slot)
            if err == "not_bot":
                out["err"] = _(f'"{role}" is not a bot', f"「{role}」不是 bot")
            elif err == "full":
                out["err"] = full_message()
        main.update_config(_mut)
        if out.get("err"):
            return json.dumps({"success": False, "message": out["err"]}, ensure_ascii=False)
        self._bots_notify_ui()
        roster = main.load_config().get("agent_roster") or {}
        names = [bots.label_of(r, roster.get(r)) for r in bots.primary_roles(roster)]
        if not names:
            msg = _("No primary bot now", "已取消主要 Bot")
        elif len(names) == 1:
            msg = _(f"Primary bot: {names[0]}", f"主要 Bot：{names[0]}")
        else:
            msg = _("Primary bots: ", "主要 Bot：") + " / ".join(names)
        return json.dumps({"success": True, "message": msg, "primaries": bots.primary_roles(roster)},
                          ensure_ascii=False)
