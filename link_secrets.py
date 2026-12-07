"""link_secrets — where an external bot's webhook key and its reply token live (the system key store).

Leaf module (stdlib and `connectors.secrets`). Two secrets per external bot that is linked through the Grok Bot card:
  webhook:<role>   the `Authorization` value of the routine's webhook (`Bearer <key>`); config.json keeps only
                   `auth_store: "secret"` for it, `sf_notify.send` is handed the value at send time
  reply:<role>     the plaintext of the reply token (a2a_reply.py); config.json keeps only its sha256
Neither is ever returned to the page, put in a log or in a status. `BACKEND` is None (the system key store: Keychain on a
Mac) except in tests, which assign a `MemoryBackend`; under test the default refuses (connectors.secrets).
"""
import hashlib
import secrets as _secrets

from connectors import secrets as store_mod

SERVICE = "link"
BACKEND = None


def store() -> "store_mod.SecretStore":
    return store_mod.SecretStore(SERVICE, BACKEND)


def webhook_auth(role: str, ext=None) -> str:
    """The `Authorization` value for a bot: the stored secret when its config says so, else what config.json holds."""
    ext = ext if isinstance(ext, dict) else {}
    if ext.get("auth_store") == "secret":
        try:
            return store().get("webhook:" + role) or ""
        except Exception:
            return ""
    return str(ext.get("auth") or "")


def set_webhook_auth(role: str, value: str) -> None:
    store().set("webhook:" + role, value)


def new_reply_token() -> str:
    return _secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def reply_token(role: str):
    try:
        return store().get("reply:" + role)
    except Exception:
        return None


def set_reply_token(role: str, token: str) -> None:
    store().set("reply:" + role, token)


def forget(role: str) -> None:
    for name in ("webhook:" + role, "reply:" + role):
        try:
            store().delete(name)
        except Exception:
            pass
