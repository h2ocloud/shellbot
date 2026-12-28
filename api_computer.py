"""Api mixin — Settings -> Advanced -> "Operate this computer" (settings.experimental_computer_use, default off).

Four js_api methods, each a one-line door. They are for the app's own settings window only: they are
NOT in `_execute_sfctl`, the local HTTP API, Frame Link or any phone / office allow list (tests_computer_panel.py checks
that by name). The page never hands Python a path or a URL.
  * `computer_panel_state`, `computer_panel_open` (computer_panel.py): read the state, open a System Settings pane. Neither starts the helper.
  * `computer_permissions_grant`, `computer_permissions_relaunch` (computer_permissions.py): the buttons "Grant permissions" and
    "Recheck", each one click of the person's. They start the helper and reset only this helper's two permissions (see that module).
The settings switch is a convenience, not a boundary: see computer_panel.py.
"""
import json

import computer_panel
import computer_permissions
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

    def computer_permissions_grant(self) -> str:
        """The "Grant permissions" button: reset the helper's two permissions (its bundle id, always), start the helper, ask it to show the macOS prompts."""
        return _json(computer_permissions.grant)

    def _computer_shots_start(self) -> None:
        """App start: the screen pictures `sfctl computer look` wrote are cleaned up without anyone calling
        (computer_shots), and browsers a crashed helper left open for reading are closed (computer_upstream.close_left_pages)."""
        try:
            import computer_shots
            import computer_upstream
            computer_shots.start_sweeper(lambda: computer_upstream.this_computer().enabled(), also=computer_upstream.close_left_pages)
        except Exception:
            _swallow("computer:shots_sweeper")

    def computer_permissions_relaunch(self) -> str:
        """The "Recheck" button: restart the helper so macOS applies what the person switched on, start it again, read its status."""
        return _json(computer_permissions.relaunch)
