"""Api mixin — the Even Realities endpoint's life (settings.experimental_even_agent, default off).

No js_api method: every name here starts with an underscore, so the page, Frame Link and the phones cannot
call it. The switch only decides whether the app keeps `even_agent.py serve` running as a supervised child
(even_supervisor.py); connections and tokens are handled by `sfctl even` in the person's own terminal
(even_cli.py). Docs: docs/even-agent.md.
"""
import even_supervisor
from api_host import main
from sf_log import _swallow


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
