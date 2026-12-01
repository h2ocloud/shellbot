"""What a card says of a conversation, and when its agent last spoke (leaf: agent_link only, no `import main`).

`detail` is the one line each of a tab's three facts reads as (agent_status._detail, on the events its transcript
reader made); `spoke_of` / `note_worked` make `spoke_at`, the time the phone's bots list and the sidebar show as
"last answered". They run in the status monitor, where the conversation is already read: the tab list that every
phone polls only reads the snapshot (docs/mobile-link.md).
"""
import agent_link

# Events of the agent's own doing: what it said or ran, as opposed to what it was asked or what came back.
_SPOKE_KINDS = ("assistant_text", "tool_call", "decision_req")


def detail(evs, verbs):
    """Rich display detail, scanning the WHOLE tail (not just the current turn)
    so a working agent almost always shows a concrete action + task:
      action    most recent tool call  ("Editing main.py"; `verbs` maps a tool to its verb)
      task      most recent real user instruction (what it's on)
      narration most recent assistant text line (what it just said)
    task and narration are one plain line each (agent_link.preview_of): another agent's header, a
    paste wrapper and Telegram's markers are not what a card, the phone's list or a heartbeat says.
    A reply that is only a marker ([[SF:MEMORY:SAVED]]) is no narration: the last real sentence before it is,
    and when the tail has none, the reply's own short line (agent_link.quiet_reply_line), not the tool line
    before it ("Running wc -m …" looked like a tab still at work).
    """
    action = task = narration = ""
    quiet = None
    for e in reversed(evs):
        k = e.get("kind")
        if not action and k == "tool_call":
            verb = verbs.get(e.get("tool"), e.get("tool") or "")
            action = f"{verb} {e.get('target', '')}".strip()
        elif not narration and k == "assistant_text" and e.get("text"):
            narration = agent_link.preview_of(e["text"], 90, agent=True)
            if quiet is None:                       # the latest reply only
                quiet = "" if narration else agent_link.quiet_reply_line(e["text"])
        elif not task and k == "user_msg" and e.get("text"):
            task = agent_link.preview_of(e["text"], 90)
        if action and task and narration:
            break
    return action, task, narration or quiet or ""


def summary_of(state, action, narration):
    """The one line a status carries for a card that has no better (the sidebar says it when there is no `task`). A tab at
    work says what it runs; one that is done says what it last said, not the tool it last ran: "Running wc -m …" under
    a tab that has finished looks like one still at work."""
    return (narration or action or state) if state == "done" else (action or narration or state)


def last_spoke_at(evs):
    """Epoch seconds of the agent's last words or tool call in these events, 0 when they show none: when the bot
    last spoke, not when its transcript file was last written (Claude Code appends records with no timestamp when
    a session is opened or closed) and not when the screen last painted. Left out: a reply that is only a
    marker, and a round ShellBot started to have the bot save its memory (the request up to the next message):
    nobody said those, and they happen while the tab is otherwise idle. A time that is the file's mtime
    (agent_status._read_tail_events) is no time the conversation gives."""
    # Read from the end and stop at the first round that counts: the status monitor runs this every 0.6 s on a tab at
    # work, and a full pass over a 300-record tail was measured at 2-3x the rest of the status (long replies).
    best = 0.0
    for e in reversed(evs):
        k = e.get("kind")
        if k == "user_msg":
            if best and not agent_link.is_memory_ask(e.get("text")):
                return best
            best = 0.0                    # that round was ShellBot's memory request: look at the one before
            continue
        if best or k not in _SPOKE_KINDS or not e.get("ts") or e.get("ts_guess"):
            continue
        if k == "assistant_text" and not agent_link.preview_of(e.get("text"), 20, agent=True):
            continue
        best = float(e["ts"])
    return best


def spoke_of(kept, sid, path, evs):
    """last_spoke_at(evs), or the one `kept` for this tab's transcript when the tail (the last 300 records) shows none."""
    prev_path, prev_at = kept.get(sid) or (None, 0.0)
    at = last_spoke_at(evs) or (prev_at if prev_path == path else 0.0)
    kept[sid] = (path, at)
    return at


def note_worked(worked, sid, ret, now, agent=True):
    """A status result with no `spoke_at` (pi, agy, a new tab: no conversation was read) gets the last time the tab
    was seen working, not its output time, which a redraw or a resize moves. A plain terminal (`agent` False) has no
    bot that speaks: its result carries no `spoke_at` at all, and the pages keep using its output time for it."""
    if not isinstance(ret, dict):
        return
    if ret.get("state") == "working":
        worked[sid] = now
    if agent and "spoke_at" not in ret:
        ret["spoke_at"] = worked.get(sid, 0.0)
