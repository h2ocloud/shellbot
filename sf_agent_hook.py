#!/usr/bin/env python3
"""Claude Code hook → ShellFrame agent-state event.

Installed into ~/.claude/settings.json by ShellFrame (Settings → 精準狀態偵測).
Claude Code invokes this on UserPromptSubmit / PreToolUse / Stop / Notification /
StopFailure with the hook JSON on stdin. Sessions spawned by ShellFrame carry
SF_SID in their environment (hooks inherit the CLI's env); anything without it
is not ours — exit immediately so non-ShellFrame Claude sessions pay nothing.

Delivery is the same file IPC sfctl uses, but fire-and-forget: drop the cmd
file and exit without waiting for a result (result_file points at a shared
scratch path nobody reads). Never blocks or fails the agent — the hook is
registered async and any exception here is swallowed.

`--stop-check` is the one synchronous use, a separate Stop entry: when this tab
got a hand-off it has not answered, print Claude Code's block decision once, so
the agent reports (sfctl a2a-result) before it stops. It reads the hand-off file
first and asks ShellFrame only when there is one, so an ordinary stop costs a
file read; anything wrong means no output, i.e. the stop goes ahead.

`--mention-context` is the other one, a synchronous UserPromptSubmit entry: the person's message
may name another ShellBot tab or bot with `#name` (the # picker puts it in), and the agent does
not know what that is. When the prompt has a '#' this reads the names file the app keeps
(mention_names.py) and prints Claude Code's `additionalContext` for it: who that is and how to
reach it. No '#', no names file, no match, anything wrong: no output and the prompt goes on.
"""
import json
import os
import re
import sys
import tempfile
import time


# agent_link.handoff_path() with its default STATE_DIR (tests check they agree)
HANDOFF_FILE = os.path.join(os.path.expanduser("~"), ".local", "state", "shellframe", "a2a_handoff.json")


# mention_names.names_path() with its default state dir (tests check they agree)
NAMES_FILE = os.path.join(os.path.expanduser("~"), ".local", "state", "shellframe", "mention_names.json")
MENTION_MAX = 5            # mentions answered per prompt
CONTEXT_MAX = 800          # characters of context, all lines together
_MENTION_AFTER = re.compile(r"[A-Za-z0-9/&=?_.\-]")      # web/bots.js MENTION_AFTER: a '#' after one of these is no mention
_ALNUM = re.compile(r"[a-z0-9]")


def find_mentions(text: str, entries: list) -> list:
    """[(typed text, entry)] for each tab or bot the text names with '#', in order, each entry once.
    web/bots.js tabMentions' rule: the longest name wins ("#主控台" is not "#主控" + "台"); a name
    ending in a letter or digit must not run on into one ("#sf devtools" is not "#sf dev"), Chinese,
    which has no spaces, may ("#主控收到"); a '#' inside a URL or a word is none; '＃' is '#';
    Latin letters match in any case; "#<machine>/<bot>" names the paired machine's bot, not a local
    tab that has the machine's name."""
    norm = str(text or "").replace("＃", "#")
    low = norm.lower()
    names = []
    for e in entries:
        for n in e.get("names") or []:
            n = str(n)
            if n.strip():
                names.append((n.lower(), e))
    names.sort(key=lambda x: -len(x[0]))                      # stable: ties keep the file's order
    out, seen = [], set()
    i = low.find("#")
    while i != -1 and len(out) < MENTION_MAX:
        hit = None
        if not (i > 0 and _MENTION_AFTER.match(low[i - 1])):
            rest = low[i + 1:]
            for n, e in names:
                nxt = rest[len(n):len(n) + 1]
                if rest.startswith(n) and nxt != "/" and not (_ALNUM.match(nxt or " ") and _ALNUM.match(n[-1])):
                    hit = (n, e)
                    break
        if hit:
            n, e = hit
            if id(e) not in seen:
                seen.add(id(e))
                out.append((norm[i:i + 1 + len(n)], e))
            i = low.find("#", i + 1 + len(n))
        else:
            i = low.find("#", i + 1)
    return out


def _clean(v, cap=60) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(v or "")).strip()[:cap]


def _arg(v: str) -> str:
    """A name as a shell word: bare when it is one, else in double quotes."""
    return v if re.fullmatch(r"[^\s\"'$`\\]+", v) else '"' + re.sub(r'(["\\$`])', r"\\\1", v) + '"'


_WORDS = {
    "zh": {
        "bot": "這則訊息裡的 {m} 是這台 ShellBot 的 bot（分頁 {sid}，{cli}，醒著）：看它 sfctl state {sid}；"
               "交辦 sfctl a2a-send {t} \"…\"（要回報用 a2a-handoff）。",
        "asleep": "這則訊息裡的 {m} 是這台 ShellBot 的 bot（休息中）：sfctl a2a-send {t} \"…\" 會叫醒它並交辦"
                  "（要回報用 a2a-handoff）。",
        "external": "這則訊息裡的 {m} 是 ShellBot 名冊裡的外部 bot：交辦 sfctl a2a-send {t} \"…\"。",
        "tab": "這則訊息裡的 {m} 是這台 ShellBot 的另一個分頁（{sid}，{cli}）：看它 sfctl state {sid}；"
               "對它說話 sfctl send {sid} \"…\"。",
        "peer": "這則訊息裡的 {m} 是配對的另一台電腦（{machine}）上的 bot（{state}）：交辦 sfctl a2a-send {t} \"…\""
                "（要回報用 a2a-handoff）。",
        "awake": "醒著", "slept": "休息中", "terminal": "終端機",
    },
    "en": {
        "bot": "{m} in this message is a bot in this ShellBot (tab {sid}, {cli}, awake): look at it with sfctl state {sid}; "
               "hand it work with sfctl a2a-send {t} \"…\" (a2a-handoff to get a report back).",
        "asleep": "{m} in this message is a bot in this ShellBot (resting): sfctl a2a-send {t} \"…\" wakes it and "
                  "gives it the work (a2a-handoff to get a report back).",
        "external": "{m} in this message is an external bot in this ShellBot's roster: hand it work with "
                    "sfctl a2a-send {t} \"…\".",
        "tab": "{m} in this message is another tab in this ShellBot ({sid}, {cli}): look at it with sfctl state {sid}; "
               "talk to it with sfctl send {sid} \"…\".",
        "peer": "{m} in this message is a bot on the paired computer {machine} ({state}): hand it work with "
                "sfctl a2a-send {t} \"…\" (a2a-handoff to get a report back).",
        "awake": "awake", "slept": "resting", "terminal": "terminal",
    },
}


def mention_line(typed: str, e: dict, lang: str) -> str:
    w = _WORDS.get(lang) or _WORDS["en"]
    kind, state = e.get("kind"), e.get("state")
    sid, t = _clean(e.get("sid"), 20), _clean(e.get("target") or e.get("name"))
    m = _clean(typed, 70)
    cli = _clean(e.get("cli")) or w["terminal"]
    if kind == "peer":
        return w["peer"].format(m=m, machine=_clean(t.split("/")[0]), t=_arg(t),
                                state=w["awake"] if state == "awake" else w["slept"])
    if kind == "tab":
        return w["tab"].format(m=m, sid=sid, cli=cli)
    key = "external" if state == "external" else ("bot" if state == "awake" and sid else "asleep")
    return w[key].format(m=m, sid=sid, cli=cli, t=_arg(t))


def mention_context():
    sid = (os.environ.get("SF_SID") or "").strip()
    if not sid:
        return
    try:
        # Claude Code writes UTF-8; Python on Windows would read stdin in the console's code page (cp950 for
        # Traditional Chinese), and a #name in it would never match. Bytes, decoded here.
        raw = sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else sys.stdin.read()
        data = json.loads(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw)
    except Exception:
        return
    prompt = data.get("prompt") if isinstance(data, dict) else None
    if not isinstance(prompt, str) or ("#" not in prompt and "＃" not in prompt):
        return                       # the common case: no file read
    with open(NAMES_FILE, encoding="utf-8") as f:
        doc = json.load(f)
    entries = [e for e in (doc.get("entries") or []) if isinstance(e, dict) and e.get("sid") != sid]   # not itself
    lang = doc.get("lang") if doc.get("lang") in _WORDS else "en"
    lines, size = [], 0
    for typed, e in find_mentions(prompt, entries):
        line = mention_line(typed, e, lang)
        if size + len(line) + 1 > CONTEXT_MAX:
            if not lines:
                lines.append(line[:CONTEXT_MAX])
            break
        lines.append(line)
        size += len(line) + 1
    if lines:
        sys.stdout.write(json.dumps({"hookSpecificOutput": {      # ASCII (\\u escapes): right in any code page
            "hookEventName": "UserPromptSubmit", "additionalContext": "\n".join(lines)}}, ensure_ascii=True))


def _open_handoff_for(sid: str) -> bool:
    try:
        with open(HANDOFF_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return False
    return any(isinstance(r, dict) and r.get("to_sid") == sid and r.get("delivered_at")
               and not r.get("answered") and not r.get("nudged") for r in data.values())


def stop_check():
    sid = (os.environ.get("SF_SID") or "").strip()
    if not sid:
        return
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}
    if data.get("stop_hook_active") or not _open_handoff_for(sid):
        return                       # already continuing because of a stop hook, or nothing open
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import sfctl
    res = sfctl._rpc("a2a_stop_check", {"sid": sid}, timeout=3) or {}
    d = res.get("details") or {}
    if d.get("block") and d.get("reason"):
        sys.stdout.write(json.dumps({"decision": "block", "reason": d["reason"]}, ensure_ascii=False))


def main():
    sid = (os.environ.get("SF_SID") or "").strip()
    if not sid:
        return
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}
    tmp_root = tempfile.gettempdir() if sys.platform == "win32" else "/tmp"
    request_id = f"hook-{os.getpid()}-{int(time.time() * 1000)}"
    payload = {
        "cmd": "agent_event",
        "args": {
            "sid": sid,
            "event": str(data.get("hook_event_name") or ""),
            "notification_type": str(data.get("notification_type") or ""),
            "message": str(data.get("message") or "")[:200],
            "tool_name": str(data.get("tool_name") or ""),
            "session_id": str(data.get("session_id") or ""),
            "transcript_path": str(data.get("transcript_path") or ""),
        },
        "ts": time.time(),
        "request_id": request_id,
        "result_file": os.path.join(tmp_root, "shellframe_result_hook.json"),
    }
    cmd_dir = os.path.join(tmp_root, "shellframe_cmds")
    os.makedirs(cmd_dir, exist_ok=True)
    path = os.path.join(cmd_dir, f"shellframe_cmd_{request_id}.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    os.replace(tmp, path)


if __name__ == "__main__":
    try:
        if "--stop-check" in sys.argv[1:]:
            stop_check()
        elif "--mention-context" in sys.argv[1:]:
            mention_context()
        else:
            main()
    except Exception:
        pass
