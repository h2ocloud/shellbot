"""Api mixin — the Even Realities endpoint's life (settings.experimental_even_agent, default off) and its settings panel.

`_even_sync` / `_even_shutdown` (underscore names: not callable from the page) make the supervised child
(even_supervisor.py) match the switch. The `even_panel_*` methods are the panel's js_api: the page of the app's own
window calls them, nothing else. They are NOT in `_execute_sfctl`, the command-file RPC, the local HTTP API, Frame
Link or any phone / office allow list (tests_even_panel.py checks that by name). Each is a one-line door into
even_panel.py; every answer is a JSON string with no token in it (a token goes from its store to the clipboard).
Docs: docs/even-agent.md.
"""
import json

import even_panel
import even_supervisor
from api_host import main
from sf_log import _swallow


def _json(fn, *args, **kwargs) -> str:
    try:
        return json.dumps(fn(*args, **kwargs), ensure_ascii=False)
    except Exception:
        _swallow("even:panel")
        return json.dumps({"ok": False, "code": "error", "error": "something went wrong"})


class EvenApiMixin:
    _even_sup = None

    def _even_flag(self) -> bool:
        try:
            return (main.load_config().get("settings", {}) or {}).get("experimental_even_agent", False) is True
        except Exception:
            return False

    def _even_sync(self) -> bool:
        """Make the child match the switch (app start, a saved setting); True when it is on."""
        on = self._even_flag()
        try:
            if self._even_sup is None and on:
                self._even_sup = even_supervisor.Supervisor()
            if self._even_sup is not None:
                self._even_sup.set_enabled(on)
        except Exception:
            _swallow("even:sync")
        return on

    def _even_shutdown(self) -> None:
        try:
            if self._even_sup is not None:
                self._even_sup.stop()
        except Exception:
            _swallow("even:shutdown")

    # ── the settings panel (js_api; see the module docstring) ──
    def even_panel_state(self, force=False) -> str:
        def _go():
            snap = even_panel.snapshot(cfg=main.load_config(), facts=even_panel.net_facts(force is True))
            return snap
        return _json(_go)

    def even_panel_set_lan(self, on) -> str:
        return _json(even_panel.set_lan, on is True, main.update_config)

    def even_panel_copy_url(self, url_id) -> str:
        return _json(even_panel.copy_url, str(url_id))

    def even_panel_copy_token(self, conn_id) -> str:
        return _json(even_panel.copy_token, str(conn_id))

    def even_panel_regenerate(self, conn_id) -> str:
        return _json(even_panel.regenerate, str(conn_id))

    def even_panel_create(self, name, mode, allow) -> str:
        return _json(even_panel.create, str(name), str(mode), allow)

    def even_panel_set_bots(self, conn_id, allow) -> str:
        return _json(even_panel.set_bots, str(conn_id), allow)

    def even_panel_remove(self, conn_id) -> str:
        return _json(even_panel.remove, str(conn_id))

    def even_panel_open(self, which) -> str:
        """The guide's buttons: `which` is a fixed id (download, ios, admin_dns, app); the URL or action is chosen in Python."""
        return _json(even_panel.open_target, which, self.open_url)
