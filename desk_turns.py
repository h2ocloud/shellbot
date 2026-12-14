"""The desktop notice for a turn the person started on this computer: when the AI in a tab finishes it, or stops
to wait for the person, one banner and one bounce of the app's Dock icon.

Which turns: only one started from this computer's keyboard (Enter in the tab or its chat box, which
`Api.write_input` stamps as `_ui_submit_at`). A turn another bot, a schedule, Telegram or the phone started is
not announced here: a tab of bots can end dozens of turns an hour, and the phone and Telegram have their own
notices. One notice per Enter: the first "done" or "waiting for you" after it; a later turn needs a new Enter.

When not: the setting `completion_notifications` is off; the person is looking at that tab (the app frontmost and
the tab shown), so the turn counts as seen; or the Telegram bridge announced the tab in the last
desktop_notify.COOLDOWN_S (its banner was for this turn). A notice of our own for an earlier Enter does not hold a new
one back: "waiting for you", the person answers with Enter, then "done" a few seconds later is two notices.

Leaf module: the status monitor (`Api._desk_observe`, once per pass) gives it the pass's results and what it needs
of the app; nothing here reads the app or the screen. The setting and the frontmost check are asked only when a
notice is due, and the notice's words (the turn's last line, read from the transcript) are worked out and sent on a
thread of their own, so a pass stays as cheap as it was.
"""
import threading

import desktop_notify
import sf_lang
import sf_log
import sf_notify

SOUND = "Glass"


class TurnNotices:
    """One per app. Single-threaded: only the status monitor's thread calls observe()."""

    def __init__(self, send=None, bounce=None, spawn=None):
        self._tracker = sf_notify.TransitionTracker()
        self._answered = {}          # sid -> the _ui_submit_at a notice (or the person's own look) already used
        self._ours = {}              # sid -> the desktop_notify stamp of our last notice for it
        self._send = send or desktop_notify.send
        self._bounce = bounce or desktop_notify.bounce
        self._spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True, name="desk-turn").start())

    def observe(self, out: dict, sessions: dict, *, enabled, watching, label_of, text_of) -> list:
        """One status-monitor pass. *out*: sid -> that pass's status result. Asked only when a notice is due:
        enabled() (the setting), watching() (the sid the person is looking at now, "" when the app is not
        frontmost). label_of(sid) and text_of(sid, result) give the notice its words; text_of runs on the
        notice's thread. Returns the sids a notice was sent for (for tests and the log)."""
        self._tracker.prune(out.keys())
        for sid in [k for k in self._answered if k not in out]:
            del self._answered[sid]
        for sid in [k for k in self._ours if k not in out]:
            del self._ours[sid]
        told = []
        for sid, res in list(out.items()):
            res = res if isinstance(res, dict) else {}
            event = self._tracker.observe(sid, res)
            if event not in ("DONE", "BLOCKED"):
                continue
            asked = getattr(sessions.get(sid), "_ui_submit_at", 0.0) or 0.0
            if not asked or asked <= self._answered.get(sid, 0.0):
                continue                     # not a turn the person started here, or already told about it
            self._answered[sid] = asked
            if not enabled() or sid == watching():
                continue
            last = desktop_notify.last(sid)
            if desktop_notify.recently(sid) and last != self._ours.get(sid):
                continue                     # the Telegram bridge announced this turn already
            self._ours[sid] = desktop_notify.note(sid)   # spoken for, before the thread gets to it
            self._spawn(lambda sid=sid, event=event, res=res: self._deliver(sid, event, res, label_of, text_of))
            told.append(sid)
        return told

    def _deliver(self, sid, event, res, label_of, text_of):
        try:
            label = str(label_of(sid) or sid)
            if event == "DONE":
                title = sf_lang.ui(f"{label}: done", f"{label}：完成", screen=True)
                text = text_of(sid, res) or sf_lang.ui("The reply is ready", "回覆好了", screen=True)
            else:
                title = sf_lang.ui(f"{label}: waiting for you", f"{label}：等你回應", screen=True)
                text = str(res.get("blocked") or "") or sf_lang.ui("It needs your answer", "需要你回答", screen=True)
            self._send(title, text, subtitle="ShellBot", sound=SOUND)
            self._bounce()
            sf_log._dlog("notify", f"desktop turn notice {event} sid={sid}")
        except Exception:
            sf_log._swallow(f"desk_turns:deliver:{sid}")
