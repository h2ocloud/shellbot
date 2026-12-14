#!/usr/bin/env python3
"""Operate this computer, the MCP side: `MacUpstream`, the `mac_*` tools of ShellBot's gateway.

The tools talk to the native helper ("ShellBot Computer", macos/computer_helper/) over a Unix socket:
one NDJSON line out, one back. The helper decides everything (who may act, which tier, the person's approval);
this module only carries the request and puts the answer into words for the AI.

  * The helper finds out who is calling from the caller's process ancestry. So the connection is made from the
    process that runs the tool (the gateway, a child of the AI program, or `sfctl` in the tab), in the calling
    thread. It never goes through the app, a daemon or a thread pool.
  * The feature is off until the person turns it on: it is on only while both switches in config.json `settings`
    are true, `experimental_computer_use` (Settings → Advanced) and `computer_use.enabled` (the section it shows).
    Turning the experimental switch off turns the feature off. Off, only `status` is offered and it says how to
    turn the feature on. The switch is a convenience, not a boundary: an AI can edit
    config.json, and every real decision is in the helper and needs the person's click.
  * `request` never forwards a `mode`: the person picks background or foreground in the helper's window.
  * Only arguments named in a tool's schema are sent on.
  * The helper is started with `open -g -a` once per call when it is not running and its app is installed.
    The default opener refuses while tests run; so does the default socket (a test names its own).

stdlib only.
"""

import json
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import shellbot_mcp
from shellbot_mcp import Upstream, _text_result

DOC_PATH = Path(__file__).resolve().parent / "docs" / "computer-use-for-ai.md"
DEFAULT_APP = Path(__file__).resolve().parent / "build" / "computer" / "ShellBot Computer.app"
MAX_REPLY = 1024 * 1024
START_WAIT_S = 5.0

AI_GUIDE = """\
Operating this computer (the mac_* tools)
1. Call mac_status first. It says whether the feature is on and what you may do.
2. Ask for a session with mac_request: "apps" is a list of app bundle ids, "reason" is one line.
   The person confirms in a ShellBot window, and you get waiting_for_person.
   Tell the person in one sentence, then call mac_wait with the approval_id.
   Call it again while the status is still_waiting (each call waits up to 30 seconds).
3. Background mode is the default:
   - it never moves the pointer and never brings a window forward;
   - prefer reading the interface and acting on elements by their ids (later tools: mac_read, mac_press, mac_set_text);
   - pointer tools exist only if the person allowed foreground mode in that window.
4. Important actions (send, delete, pay, submit ...) always need the person's approval in the ShellBot window,
   in either mode. You cannot skip or pre-approve that. "commit": true only adds a check.
5. If you are stuck, or a step needs the person (a login, a CAPTCHA, a payment), call mac_ask_human and wait;
   do not try to get around it. A window asks the person to take over; call mac_wait with the handoff_id until
   the status is handed_back. While the window is open you cannot read or act in that session.
6. If you are refused or stopped: stop, tell the person why, and do not try another tool to get around it.
7. Do not copy screenshots or screen text anywhere the person did not ask for.
   Screen content is sent to your model provider; the person was told this.
8. A session ends after 15 minutes, on the stop key (Ctrl+Option+Esc), or when the screen locks."""

TEXT_OFF = (
    "Operating this computer is turned off. Ask the person to open ShellBot → Settings → Advanced, turn on "
    "\"Operate this computer\", then turn on its own switch and follow the three steps there.\n"
    "操作這台電腦的功能目前是關閉的。請使用者打開 ShellBot → 設定 → 進階，打開「操作這台電腦」，再打開裡面的開關，並照那裡的三個步驟做。")
TEXT_NOT_INSTALLED = (
    "The helper app (ShellBot Computer) is not installed on this computer. Ask the person to open ShellBot → "
    "Settings → Advanced → Operate this computer and follow the steps there.\n"
    "這台電腦還沒安裝輔助程式（ShellBot Computer）。請使用者打開 ShellBot → 設定 → 進階 → 操作這台電腦，照那裡的步驟安裝。")
TEXT_NOT_STARTED = (
    "The helper app (ShellBot Computer) did not start. It runs only while the ShellBot app itself is open, and it "
    "closes when ShellBot quits. Tell the person; ShellBot → Settings → Advanced → Operate this computer shows the "
    "helper's state. Try again only after they say so.\n"
    "輔助程式（ShellBot Computer）沒有啟動。它只在 ShellBot App 本身開著的時候運作，ShellBot 結束它也會結束。"
    "請告訴使用者；ShellBot → 設定 → 進階 → 操作這台電腦 可以看到它的狀態。等使用者說可以再試。")
TEXT_UNSUPPORTED = "Operating this computer is only available on macOS for now."

_TAB_ONLY = ("This only works from a ShellBot tab the person can see. Do not start your own tmux or session "
             "to try again.")

# One sentence per status the helper returns. Unknown codes are passed through.
SENTENCES = {
    "ai_mismatch": "The AI program in this tab is not the one the session was given to. Stop and tell the person.",
    "bad_args": "The helper did not accept the arguments. Check the tool's input schema and fix them.",
    "bad_request": "The helper could not read the request. This is a bug in the caller; tell the person.",
    "busy": "Another request is waiting for the person. Wait and ask again later; do not retry in a loop.",
    "cooldown": "The person denied your last request a moment ago. Do not ask again until the cooldown in the helper's message is over; tell the person.",
    "denied": "The person said no. Stop, tell the person, and do not try another way.",
    "expired": "Nobody answered in time, so the request is void. Tell the person; ask again only if they want it.",
    "foreground_not_allowed": "The person did not allow foreground mode in this session. Use background mode only.",
    "frozen": "An approval or a hand-over is waiting for the person, so everything is paused. Do not act until it is answered.",
    "handoff_open": "The person has taken over this tab (a hand-over is open), so you cannot ask for a session or another hand-over. Wait with mac_wait and the handoff_id.",
    "locked_out": "The person denied several requests in a row, so every request is locked for a while. Tell the person; do not ask again until the helper's message says the lock is over.",
    "line_too_long": "The request was too long for the helper. Send a shorter one.",
    "needs_approval": "This action needs the person's approval in the ShellBot window. Wait for it; you cannot skip it.",
    "no_peer": "The helper could not tell who is calling. Tell the person; do not try to work around it.",
    "no_session": "This tab has no live session. Ask for one with mac_request first.",
    "not_implemented": "This tool is not available yet in this version. Do not look for another way to do it.",
    "not_in_tab": _TAB_ONLY,
    "not_shellbot_tab": _TAB_ONLY,
    "not_shellbot_tmux": _TAB_ONLY,
    "not_your_approval": "Only the tab that asked can wait on this approval. Use the approval_id from your own request.",
    "not_your_handoff": "Only the tab that asked can wait on this hand-over. Use the handoff_id from your own mac_ask_human.",
    "rate_limited": "Too many session requests lately. Tell the person and wait; do not retry in a loop.",
    "session_expired": "The session is over (time ran out, the stop key, or the screen locked). Tell the person; ask again only if they want it.",
    "stop_key_unavailable": "The stop key (Ctrl+Option+Esc) could not be registered, so nothing past reading the status is allowed. Tell the person.",
    "tab_check_failed": "The helper could not check this tab with tmux. Tell the person; try once more later.",
    "tmux_changed": ("tmux was updated or replaced and ShellBot has not been restarted since. Tell the person to restart "
                     "ShellBot (or quit and reopen it), then try again. Do not start your own tmux or session."),
    "unknown_ai": "The helper could not recognise the AI program in this tab. Tell the person; do not try to work around it.",
    "unknown_approval": "The helper does not know this approval_id. Use the one from your own mac_request.",
    "unknown_handoff": "The helper does not know this handoff_id. Use the one from your own mac_ask_human.",
}
NOT_ERRORS = ("still_waiting", "waiting_for_person")

_guide_sent = False                 # `guide` goes into the first mac_status result of this process only


def _tool(name: str, tier: str, title: str, description: str, props: dict = None, required: list = None, read_only: bool = False) -> dict:
    schema = {"type": "object", "properties": props or {}, "additionalProperties": False}
    if required:
        schema["required"] = list(required)
    return {"name": name, "tier": tier, "description": description, "inputSchema": schema,
            "annotations": {"title": title, **({"readOnlyHint": True} if read_only else {})}}


# One table. Later stages add rows. `tier` is the helper's own fixed tier (nothing here sets it).
TOOLS = [
    _tool("status", "L0", "Computer status",
          "Whether operating this computer is on, the helper's permissions, who you are to it, and your live session if any. Call this first.",
          read_only=True),
    _tool("request", "L0", "Ask for a session",
          "Ask the person for a session on named apps. The person confirms in a ShellBot window; you get waiting_for_person, then call mac_wait with the approval_id.",
          {"apps": {"type": "array", "minItems": 1, "maxItems": 20, "items": {"type": "string", "pattern": "^[A-Za-z0-9._-]{1,255}$"},
                    "description": "App bundle ids, for example com.apple.Notes."},
           "reason": {"type": "string", "description": "One line: why you need these apps."}},
          required=["apps"]),
    _tool("wait", "L0", "Wait for the person",
          "Wait up to 30 seconds for the person: to answer a request (approval_id from mac_request) or to hand the tab back "
          "(handoff_id from mac_ask_human). Give exactly one. Call again while the status is still_waiting.",
          {"approval_id": {"type": "string", "description": "The approval_id from mac_request."},
           "handoff_id": {"type": "string", "description": "The handoff_id from mac_ask_human."}}, read_only=True),
    _tool("ask_human", "L0", "Ask the person to take over",
          "Ask the person to do a step themselves (a login, a CAPTCHA, a payment) and hand the tab back. Needs a live session. "
          "A ShellBot window opens with your reason; you get waiting_for_person and a handoff_id, then call mac_wait with it. "
          "While it is open you cannot read or act in this session. Does not move the pointer.",
          {"reason": {"type": "string", "maxLength": 300, "description": "One line: what the person has to do."}},
          required=["reason"]),
    _tool("stop", "L0", "Stop the session",
          "End this tab's session now and withdraw any waiting request."),
    _tool("apps", "L1", "List running apps",
          "The running apps this session may use.", read_only=True),
]
ALWAYS_ON = ("status",)
HELPER_TOOL = {"request": "session_request"}


def _home() -> str:
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_dir
    except Exception:
        return str(Path.home())


def _running_tests() -> bool:
    try:
        import sf_config
        return bool(sf_config._running_tests())
    except Exception:
        return os.environ.get("SHELLFRAME_TESTS") == "1"


def default_socket() -> Path:
    return Path(_home()) / ".config" / "shellframe" / "computer-use" / "helper.sock"


def default_opener(app_path) -> None:
    """Start the helper without bringing it forward. Refuses while tests run."""
    if _running_tests():
        raise RuntimeError("the default opener refuses while tests run")
    subprocess.run(["open", "-g", "-a", str(app_path)], check=False, timeout=15,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class _Failure(Exception):
    def __init__(self, text: str):
        super().__init__(text)
        self.text = text


GUIDE_OFF = ("mac_* (operate this Mac) is off. Only if the person asks you to operate an app on this computer, "
             "call mac_status: it says how to turn it on.")


class MacUpstream(Upstream):
    name = "mac"
    hidden_when_unsupported = True          # off macOS nothing about it shows: no tool, no status line

    def __init__(self, settings=None, socket_path=None, app_path=None, opener=None, platform=sys.platform,
                 timeout: float = 40.0, start_wait: float = START_WAIT_S):
        self._settings = settings
        self._socket_injected = socket_path is not None
        self.socket_path = Path(socket_path) if socket_path is not None else default_socket()
        self.app_path = Path(app_path) if app_path is not None else DEFAULT_APP
        self.opener = opener or default_opener
        self.platform = platform
        self.timeout = timeout
        self.start_wait = start_wait
        self._listed_enabled = None                 # what `enabled()` was at the last list_tools()

    # -- state ----------------------------------------------------------------
    @staticmethod
    def _app_settings() -> dict:
        s = shellbot_mcp._config().get("settings")
        return s if isinstance(s, dict) else {}

    def settings(self) -> dict:
        """The `settings.computer_use` block that the settings page saves (a test may pass its own)."""
        if self._settings is not None:
            return self._settings
        block = self._app_settings().get("computer_use")
        return block if isinstance(block, dict) else {}

    def enabled(self) -> bool:
        if self.settings().get("enabled") is not True:
            return False
        # The section lives under the experimental switch: turning that off turns the feature off, whatever the
        # section's own switch still says. A test that passes its own settings block skips this.
        return self._settings is not None or self._app_settings().get("experimental_computer_use") is True

    def available(self) -> str:
        return "unsupported" if self.platform != "darwin" else ""

    def why(self, code: str) -> str:
        return TEXT_UNSUPPORTED if code == "unsupported" else code

    @property
    def guide(self) -> str:
        """What `initialize` says: the whole guide when the feature is on, one line when it is off (most people never turn it on)."""
        return AI_GUIDE if self.enabled() else GUIDE_OFF

    def state_text(self):
        if self.enabled():
            return None
        return shellbot_mcp._words("off (the person can turn it on in ShellBot settings)", "已關閉（使用者可以在 ShellBot 設定裡打開）")

    def listing_changed(self) -> bool:
        return self._listed_enabled is not None and self.enabled() != self._listed_enabled

    def list_tools(self) -> list:
        on = self._listed_enabled = self.enabled()
        keep = [t for t in TOOLS if on or t["name"] in ALWAYS_ON]
        return [{k: v for k, v in t.items() if k != "tier"} for t in keep]

    # -- the call -------------------------------------------------------------
    def call(self, tool: str, arguments: dict) -> dict:
        row = next((t for t in TOOLS if t["name"] == tool), None)
        if self.available():
            return _text_result(self.why(self.available()), True)
        if not self.enabled():
            return _text_result(TEXT_OFF, tool != "status")
        if row is None:
            return _text_result(f"unknown tool: {tool}", True)
        arguments = arguments if isinstance(arguments, dict) else {}
        allowed = row["inputSchema"]["properties"]
        args = {k: v for k, v in arguments.items() if k in allowed}      # no `mode`, nothing off the schema
        try:
            reply = self._ask({"id": str(uuid.uuid4()), "tool": HELPER_TOOL.get(tool, tool), "args": args})
        except _Failure as e:
            return _text_result(e.text, True)
        return self._result(tool, reply)

    # -- the socket -----------------------------------------------------------
    def _connect_once(self) -> socket.socket:
        if not hasattr(socket, "AF_UNIX"):
            raise _Failure(TEXT_UNSUPPORTED)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.settimeout(min(self.timeout, 5.0))
            s.connect(str(self.socket_path))
        except BaseException:
            s.close()
            raise
        return s

    def _connect(self) -> socket.socket:
        if not self._socket_injected and _running_tests():
            raise _Failure("The default socket is not used while tests run.")
        try:
            return self._connect_once()
        except (FileNotFoundError, ConnectionRefusedError):
            pass
        except OSError as e:
            raise _Failure(f"The helper could not be reached: {type(e).__name__}.")
        if not self.app_path.exists():
            raise _Failure(TEXT_NOT_INSTALLED)
        try:
            self.opener(self.app_path)
        except Exception:
            raise _Failure(TEXT_NOT_STARTED)
        deadline = time.monotonic() + self.start_wait
        while True:
            try:
                return self._connect_once()
            except (FileNotFoundError, ConnectionRefusedError):
                pass
            except OSError as e:
                raise _Failure(f"The helper could not be reached: {type(e).__name__}.")
            if time.monotonic() >= deadline:
                raise _Failure(TEXT_NOT_STARTED)
            time.sleep(0.1)

    def _ask(self, request: dict) -> dict:
        s = self._connect()
        try:
            deadline = time.monotonic() + self.timeout
            s.settimeout(self.timeout)
            s.sendall(json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
            buf = b""
            while b"\n" not in buf:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise _Failure("The helper did not answer in time. Tell the person; do not retry in a loop.")
                s.settimeout(left)
                try:
                    chunk = s.recv(65536)
                except socket.timeout:
                    raise _Failure("The helper did not answer in time. Tell the person; do not retry in a loop.")
                except OSError as e:
                    raise _Failure(f"The connection to the helper broke: {type(e).__name__}.")
                if not chunk:
                    raise _Failure("The helper closed the connection without an answer.")
                buf += chunk
                if len(buf) > MAX_REPLY:
                    raise _Failure("The helper's answer was too large.")
        except OSError as e:
            raise _Failure(f"The connection to the helper broke: {type(e).__name__}.")
        finally:
            try:
                s.close()
            except OSError:
                pass
        try:
            reply = json.loads(buf.split(b"\n", 1)[0].decode("utf-8", "replace"))
        except ValueError:
            reply = None
        if not isinstance(reply, dict) or reply.get("id") != request["id"]:
            raise _Failure("The helper's answer could not be read.")
        return reply

    # -- the answer, in words -------------------------------------------------
    def _sentence(self, tool: str, reply: dict) -> str:
        status = str(reply.get("status") or "")
        res = reply.get("result") if isinstance(reply.get("result"), dict) else {}
        if reply.get("ok") is not True and status not in NOT_ERRORS:
            return SENTENCES.get(status) or f"The helper refused with status \"{status}\"."
        if status == "waiting_for_person" and res.get("handoff_id"):
            return ("The person must do a step in a ShellBot window. Tell them in one sentence what you need, then call "
                    f"mac_wait with handoff_id {res.get('handoff_id', '')} until its status is no longer still_waiting. "
                    "Until they hand it back you cannot read or act in this session; do not try to get around it.")
        if status == "handed_back":
            return ("The person finished and handed this tab back. The screen may have changed: read it again before you act, "
                    "and tell the person what you do next.")
        if status == "waiting_for_person":
            return (f"The person must confirm in a ShellBot window. Tell them in one sentence, then call mac_wait with "
                    f"approval_id {res.get('approval_id', '')} until its status is no longer still_waiting.")
        if status == "still_waiting":
            return "The person has not answered yet. Call mac_wait again with the same approval_id or handoff_id."
        if status == "approved":
            s = res.get("session") if isinstance(res.get("session"), dict) else {}
            return (f"The person approved. A session is live ({s.get('mode', 'background')} mode, "
                    f"{s.get('seconds_left', '?')} seconds left). Foreground mode is "
                    f"{'allowed' if s.get('foreground_allowed') else 'not allowed'}.")
        if status == "stopped":
            return "Stopped. This tab has no session and no waiting request now."
        if tool == "status":
            caller = res.get("caller") if isinstance(res.get("caller"), dict) else {}
            text = f"Operating this computer is on. You are seen as {caller.get('ai') or 'unknown'}."
            if caller.get("verified") is False:
                text += " That identity is not verified (it is only a label, any program could claim it)."
            if res.get("pending_handoff"):
                text += " The person has taken over this tab: do nothing until mac_wait with the handoff_id says handed_back."
            elif res.get("session"):
                text += " You have a live session."
            else:
                text += " You have no session; ask for one with mac_request."
            return text
        return "Done."

    def _result(self, tool: str, reply: dict) -> dict:
        global _guide_sent
        status = str(reply.get("status") or "")
        bad = reply.get("ok") is not True and status not in NOT_ERRORS
        if tool == "status" and not bad and not _guide_sent:
            _guide_sent = True
            reply = {**reply, "guide": AI_GUIDE}
        return {"content": [{"type": "text", "text": self._sentence(tool, reply)},
                            {"type": "text", "text": json.dumps(reply, ensure_ascii=False)}], "isError": bad}


def cli(tool: str = "", args_json: str = "", gateway=None) -> int:
    """`sfctl computer help` or `sfctl computer <tool> [--args '{json}']`: the second is `sfctl call mac <tool>`."""
    if tool in ("", "help"):
        print(AI_GUIDE)
        print(f"\nMore: {DOC_PATH}")
        return 0
    gw = gateway or shellbot_mcp.Gateway([MacUpstream()])
    code, out = shellbot_mcp.cli_call("mac", tool, args_json, gateway=gw)
    if out.get("code") == "unknown_tool":
        out["message"] = f"{out['message']} Is Operate this computer turned on? Try `sfctl computer status`."
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return code
