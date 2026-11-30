"""Api mixin — the names file the mention hook reads (mention_names.py).

Hooks the status monitor calls: _mention_names_tick (every few seconds: collect who `#name` can mean and
rewrite the file only when that changed).
"""

import time

import bots
import mention_names
import sf_lang
import usage_probe
from api_host import main
from sf_log import _swallow

MENTION_NAMES_EVERY = 5.0       # seconds between looks; a look reads the config and the tab list, nothing else


class MentionsApiMixin:
    _mention_names_at = 0.0

    def _mention_names_tick(self, now: float = None):
        now = time.time() if now is None else now
        if now - self._mention_names_at < MENTION_NAMES_EVERY:
            return
        self._mention_names_at = now
        try:
            mention_names.write(mention_names.build(*self._mention_sources(), lang=sf_lang.prompt_lang()))
        except Exception:
            _swallow("mentions:names_tick")

    def _mention_sources(self) -> tuple:
        """(tabs, bots, peers) as mention_names.build takes them, from what the app already holds."""
        cfg = main.load_config()
        on = (cfg.get("settings", {}) or {}).get("experimental_bots", False) is True
        raw = (cfg.get("agent_roster") or {}) if on else {}
        tabs = []
        for sid in self._live_sids():                       # the tabs whose process runs, as the sidebar lists them
            s = self.sessions.get(sid)
            label = str(getattr(s, "_custom_label", None) or "").strip()
            if not label:
                continue
            cli = self._tab_cli(s)                          # the provider key, "" for a terminal
            tabs.append({"sid": sid, "label": label, "cli": str(usage_probe.PROVIDER_SPECS.get(cli, {}).get("label") or cli),
                         "role": self._bots_role_of(sid, cfg) if on else ""})
        awake = {t["role"] for t in tabs if t["role"]}
        roster = []
        for role, e in raw.items():
            if bots.is_bot(e):
                roster.append({"role": role, "label": bots.label_of(role, e), "former_names": bots.former_names(e),
                               "state": "external" if bots.is_external(e) else ("awake" if role in awake else "asleep")})
        peers = []
        pb = getattr(self, "_peer_bots", None)
        if on and pb is not None:
            peers = pb.names()
        return tabs, roster, peers
