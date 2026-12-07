"""Api mixin — the Grok Bot card (Settings → Connect) and the reply endpoint's switch.

The `grok_link_*` methods are js_api for the app's own window only: they are NOT in `_execute_sfctl`, the command-file RPC,
the local HTTP API, Frame Link or any phone / office allow list (tests_grok_link.py checks that by name), and no answer
carries a token (a token goes from the key store to the clipboard). Each is a one-line door into grok_link.py.
`_grok_sync` / `_grok_shutdown` (underscore names: not callable from the page) make a2a_reply.Listener match the card's
switch: no thread, no listener, until the owner turns the switch on; off again, and the thread is stopped and joined.
Docs: docs/bots.md ("Grok Bot (replies over the tailnet)").
"""
import json
import threading

import a2a_reply
import agent_grok
import agent_link
import even_agent
import even_store
import grok_link
import sf_config
from api_host import main
from sf_log import _swallow


def _json(fn, *args, **kwargs) -> str:
    try:
        return json.dumps(fn(*args, **kwargs), ensure_ascii=False)
    except Exception:
        _swallow("grok_link")
        return json.dumps({"ok": False, "code": "error", "error": "something went wrong"})


class GrokLinkApiMixin:
    _grok_card_obj = None
    _grok_listener = None
    _grok_lock = threading.Lock()

    def _grok_card(self) -> "grok_link.Card":
        if self._grok_card_obj is None:
            def _as_bot(res):
                return json.loads(res)
            self._grok_card_obj = grok_link.Card(
                cfg=main.load_config, update=main.update_config,
                save_bot=lambda role, data: _as_bot(self.bots_save(role, json.dumps(data))),
                delete_bot=lambda role: _as_bot(self.bots_delete(role)),
                deliver=self._bots_external_deliver, agent_link=agent_link, quota=agent_grok.quota,
                clipboard=even_store.copy_to_clipboard, clipboard_ok=even_store.clipboard_available,
                listener_status=lambda: self._grok_listener.status() if self._grok_listener else {"state": "off", "port": None},
                poke=self._grok_sync, open_url=self.open_url)
        return self._grok_card_obj

    def _grok_sync(self) -> bool:
        """Make the listener match the card's switch (app start, each card action); True when it is on."""
        try:
            card = self._grok_card()
            on = card.listener_settings()["on"]
            with self._grok_lock:
                if on:
                    if self._grok_listener is None:
                        svc = a2a_reply.Service(
                            card.tokens,
                            lambda role, mid, text: self._execute_sfctl("a2a_result", {"as": role, "id": mid, "text": text, "from_sid": ""}),
                            log=even_agent.Log(sf_config.state_dir() / "a2a_reply.log"), on_reply=card.on_reply)
                        self._grok_listener = a2a_reply.Listener(svc, card.listener_settings)
                    self._grok_listener.start()
                    self._grok_listener.poke()
                elif self._grok_listener is not None:
                    self._grok_listener.stop()
                    self._grok_listener = None
            return on
        except Exception:
            _swallow("grok_link:sync")
            return False

    def _grok_shutdown(self) -> None:
        try:
            with self._grok_lock:
                if self._grok_listener is not None:
                    self._grok_listener.stop()
                    self._grok_listener = None
        except Exception:
            _swallow("grok_link:shutdown")

    # ── the card (js_api; see the module docstring) ──
    def grok_link_state(self, force=False, lang="") -> str:
        return _json(lambda: self._grok_card().snapshot(force is True, str(lang or "")))

    def grok_link_pool(self) -> str:
        return _json(lambda: self._grok_card().pool())

    def grok_link_save(self, name, url, key) -> str:
        return _json(lambda: self._grok_card().save(str(name or ""), str(url or ""), str(key or "")))

    def grok_link_set_return(self, on) -> str:
        return _json(lambda: self._grok_card().set_return(on is True))

    def grok_link_copy_routine(self, lang="") -> str:
        return _json(lambda: self._grok_card().copy_routine(str(lang or "")))

    def grok_link_copy_acl(self, lang="") -> str:
        return _json(lambda: self._grok_card().copy_acl(str(lang or "")))

    def grok_link_regenerate(self, lang="") -> str:
        return _json(lambda: self._grok_card().regenerate(str(lang or "")))

    def grok_link_test(self) -> str:
        return _json(lambda: self._grok_card().start_test())

    def grok_link_test_cancel(self) -> str:
        return _json(lambda: self._grok_card().cancel_test())

    def grok_link_disconnect(self) -> str:
        return _json(lambda: self._grok_card().disconnect())

    def grok_link_open(self, which) -> str:
        """The card's links: `which` is a fixed id (routine_doc, tailnet_doc, …); the URL is chosen in Python."""
        return _json(lambda: self._grok_card().open(which))
