"""A team's skill library on the connector core: the adapter. The steps and the words are in teamskills.json.

The person pastes two things, the library's address and their key; both go to the system key store (`secret_set`), the
address too, so that nothing which can edit ShellBot's settings can send the key somewhere else. ShellBot's own MCP gateway
(server `shellbot-gateway`, shared with GitHub) reads them there and gives the AIs three tools for looking things up
(`teamskills_upstream.AI_TOOLS`).

The test is ShellBot asking the library itself for one search result: no tab is opened and no AI is asked. It looks at
whether an answer came, not at what is in it. Never logs or shows the key or what came back.
"""

import teamskills_upstream as lib
from connectors import secrets
from connectors.adapter import Adapter

ID = lib.SERVICE
SERVER = "shellbot-gateway"
FAILED_STEP = {"needs_auth": "t1", "unreachable": "t0", "not_library": "t0"}


def _stored(ctx, name) -> str:
    return str(ctx.secrets.get(name) or "").strip()


def check_address(ctx, args: dict) -> dict:
    """ok (with the host, to be seen) | missing."""
    try:
        address = lib.clean_address(_stored(ctx, "address"))
        return {"state": "ok", "host": lib.host_of(address)} if address else {"state": "missing"}
    except secrets.Unsupported:
        return {"state": "unsupported"}


def check_token(ctx, args: dict) -> dict:
    try:
        return {"state": "ok" if ctx.secrets.has("token") else "missing"}
    except secrets.Unsupported:
        return {"state": "unsupported"}


class TeamSkillsAdapter(Adapter):
    id = ID
    checks = {"address": check_address, "token": check_token}
    accepts = {"address": lambda value: bool(lib.clean_address(value))}       # the key is sent there: anything else is not saved
    resets = {"address": ("token",)}                                          # a key is for one library: another address never gets it

    def __init__(self, opener=None):
        self.opener = opener

    def test(self, ctx, route, handle=None) -> dict:
        if ctx.cancel:
            return {"state": "done", "ok": False, "code": "test_cancelled", "failed_step": ""}
        try:
            address, token = _stored(ctx, "address"), _stored(ctx, "token")
        except secrets.Unsupported:
            address = token = ""
        code = "unreachable" if not lib.clean_address(address) else "needs_auth" if not token else lib.Library(address, token, opener=self.opener).probe()
        if code == "ok":
            return {"state": "done", "ok": True}
        return {"state": "done", "ok": False, "code": code, "failed_step": FAILED_STEP[code]}

    def health(self, ctx, route) -> dict:
        """Are both still in the key store (the library is not asked: a key that ran out is found by the test and by the
        gateway's status tool)."""
        try:
            return {"state": "ok" if ctx.secrets.has("token") and ctx.secrets.has("address") else "revoked"}
        except secrets.Unsupported:
            return {"state": "unknown"}


ADAPTER = TeamSkillsAdapter()
