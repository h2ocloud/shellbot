"""Api mixin — Settings -> Advanced -> "Operate this computer" (settings.experimental_computer_use, default off).

Two js_api methods, both one-line doors into computer_panel.py. They are for the app's own settings window only: they are
NOT in `_execute_sfctl`, the local HTTP API, Frame Link or any phone / office allow list (tests_computer_panel.py checks
that by name). Neither starts the helper, and the page never hands Python a path or a URL.
The settings switch is a convenience, not a boundary: see computer_panel.py.
"""
import json

import computer_panel
from sf_log import _swallow


def _json(fn, *args, **kwargs) -> str:
    try:
        return json.dumps(fn(*args, **kwargs), ensure_ascii=False)
    except Exception:
        _swallow("computer:panel")
        return json.dumps({"ok": False, "code": "error", "error": "something went wrong"})


class ComputerApiMixin:
    def computer_panel_state(self, force=False) -> str:
        """The three steps' state. Reads the helper's `status` once (2 s limit); never starts the helper. `force` is accepted for symmetry and ignored."""
        return _json(computer_panel.snapshot)

    def computer_panel_open(self, which) -> str:
        """`which` is `accessibility` or `screen_recording`: the System Settings pane for it."""
        return _json(computer_panel.open_pane, which)
