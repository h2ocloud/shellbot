"""The office's skill machine (a built-in office object, see office_objects.py): an upright arcade machine in the lobby.

For now it stands there and says, in honest words, where the team's shared skills will show: once a team skill library is
connected (Settings → Connect → Team skill library, `settings.experimental_team_skills`), the AI in a tab can already look
skills up through the gateway (teamskills_upstream.py); a list of them here comes later. It reads nothing but that switch:
no network, no key store, no file.
"""

import office_objects as oo

DECLARATION = {
    "id": "arcade",
    "title": {"en": "Skill machine", "zh": "技能機"},
    "short": {"en": "Skills", "zh": "技能"},
    "subtitle": {"en": "Where your team's shared skills will show, once a team skill library is connected.",
                 "zh": "接上團隊 skill 庫之後，團隊共用的 skill 會出現在這裡。"},
    "furniture": "arcade",
    "place": "lobby:wall",
    "button": True,
    "badge_hint": {"en": "", "zh": ""},
    "search_hint": {"en": "", "zh": ""},
    "empty": {"en": "Nothing here yet.", "zh": "這裡還沒有東西。"},
    "readonly_note": {"en": "Read only. Connecting is done in Settings → Connect.", "zh": "只看不改：在「設定 → 連結」接上。"},
    "filters": [],
    "sorts": [],
    "actions": [],
}

_ITEM = "status"


class Arcade(oo.OfficeObject):
    declaration = DECLARATION

    def _on(self, ctx) -> bool:
        try:
            return bool(ctx.team_skills())
        except Exception:
            return False

    def list(self, ctx, query="", filters=None, sort="", offset=0, limit=oo.LIST_MAX) -> dict:
        on = self._on(ctx)
        title = ctx.t("Team skill library: switched on", "團隊 skill 庫：已打開") if on else \
            ctx.t("Team skill library: not connected yet", "團隊 skill 庫：還沒接上")
        sub = ctx.t("Once its address and your key are filled in, tabs can look skills up; a list here comes later.",
                    "填好網址和金鑰後，分頁裡的 AI 就能找 skill；這裡的清單之後才有。") if on else \
            ctx.t("Settings → Connect → Team skill library", "設定 → 連結 → 團隊 skill 庫")
        return {"groups": [], "items": [{"id": _ITEM, "group": "", "title": title, "subtitle": sub, "type": "md",
                                         "tags": [{"id": "state", "label": ctx.t("On", "已打開") if on else ctx.t("Not connected", "未接上"),
                                                   "tone": "ok" if on else "dim"}]}], "total": 1}

    def item(self, ctx, item_id) -> dict:
        if str(item_id) != _ITEM:
            return {}
        if self._on(ctx):
            md = ctx.t(
                "## The team skill library is switched on\n\n"
                "Once the library's address and your key are filled in (Settings → Connect → Team skill library), the AI in your "
                "tabs can look up the team's shared skills and read how to use one (ask it, for example: “find a skill for weekly "
                "reports in the team library”). Switched on alone, without them, it cannot.\n\n"
                "A list of the skills on this machine, to browse them yourself, comes in a later version.",
                "## 團隊 skill 庫已經打開\n\n"
                "在「設定 → 連結 → 團隊 skill 庫」填好網址和你的金鑰後，分頁裡的 AI 就能找團隊共用的 skill、讀用法（例如跟它說："
                "「到團隊 skill 庫找做週報的 skill」）。只打開、還沒填，就還不能用。\n\n"
                "在這台機器上自己瀏覽 skill 的清單，之後的版本才有。")
        else:
            md = ctx.t(
                "## Not connected to a team skill library yet\n\n"
                "This machine will show the skills your team shares. To connect one: **Settings → Connect → Team skill library**, "
                "switch it on and give the library's address and your key.\n\n"
                "Until then it is decoration.",
                "## 還沒接上團隊 skill 庫\n\n"
                "這台機器之後會列出團隊共用的 skill。要接上：**設定 → 連結 → 團隊 skill 庫**，打開後填 skill 庫的網址和你的金鑰。\n\n"
                "在那之前，它先當擺設。")
        return {"title": ctx.t(DECLARATION["title"]["en"], DECLARATION["title"]["zh"]), "markdown": md, "actions": []}
