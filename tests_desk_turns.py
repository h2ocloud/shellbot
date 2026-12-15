"""The desktop notice when a turn the person started on this computer ends (desk_turns, desktop_notify).

  1. Enter in the tab, the AI works, then is done: one banner (label, the turn's last line, ShellBot) and one
     Dock bounce; a second "done" without a new Enter says nothing
  2. a turn this computer's keyboard did not start (another bot, a schedule, Telegram): nothing
  3. the person is looking at that tab (app frontmost, the tab shown): nothing, and the turn counts as seen;
     looking at another tab: the banner goes out
  4. the setting completion_notifications off: nothing, and turning it on later does not replay the turn
  5. "waiting for you" (a permission prompt) after an Enter: one banner; its later "done" without a new
     Enter says nothing
  6. one banner per turn across paths: after the Telegram bridge's banner for the tab, the monitor stays
     quiet for desktop_notify.COOLDOWN_S, and after the monitor's, `recently` tells the bridge to stay quiet;
     our own banner for an earlier Enter never holds back the next turn's (waiting, Enter, done in seconds)
  7. a tab already done when the app starts is not announced
  8. the app: write_input stamps _ui_submit_at on Enter only; the status monitor's pass reaches the notices;
     the bridge's two banners check the shared cooldown
  9. desktop_notify.command: subtitle and sound in the osascript line, escaped; the old two-argument call
     is unchanged

Run: .venv/bin/python tests_desk_turns.py
"""
import ast
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
sys.modules["webview"] = MagicMock()
sys.modules["bridge_telegram"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(Path(tempfile.mkdtemp(prefix="sf-desk-")) / "debug.log")
import desk_turns  # noqa: E402
import desktop_notify  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


class Rig:
    """A TurnNotices with its sends recorded and run inline, and the app's answers set by the test."""

    def __init__(self):
        desktop_notify._LAST.clear()
        self.sent, self.bounced = [], 0
        self.enabled, self.watching = True, ""
        self.n = desk_turns.TurnNotices(send=self._send, bounce=self._bounce, spawn=lambda fn: fn())
        self.sessions = {}

    def _send(self, title, text, subtitle="", sound="", key=""):
        desktop_notify.note(key)
        self.sent.append({"title": title, "text": text, "subtitle": subtitle, "sound": sound, "key": key})

    def _bounce(self):
        self.bounced += 1

    def tab(self, sid):
        self.sessions[sid] = types.SimpleNamespace(_ui_submit_at=0.0)
        return self.sessions[sid]

    def enter(self, sid):
        self.sessions[sid]._ui_submit_at = time.time()
        time.sleep(0.002)

    def pass_(self, **states):
        out = {sid: (st if isinstance(st, dict) else {"state": st}) for sid, st in states.items()}
        return self.n.observe(out, self.sessions, enabled=lambda: self.enabled, watching=lambda: self.watching,
                              label_of=lambda sid: f"tab-{sid}", text_of=lambda sid, res: f"last line of {sid}")


print("1. Enter, working, done: one banner and one bounce; a second done without an Enter says nothing")
r = Rig()
r.tab("s1")
r.pass_(s1="idle")                       # baseline
r.enter("s1")
r.pass_(s1="working")
told = r.pass_(s1="done")
check("one banner", told == ["s1"] and len(r.sent) == 1, r.sent)
b = r.sent[0] if r.sent else {}
check("…titled with the tab's label, the turn's last line as text, ShellBot under it, a sound",
      "tab-s1" in b.get("title", "") and b.get("text") == "last line of s1" and b.get("subtitle") == "ShellBot"
      and b.get("sound") == desk_turns.SOUND and b.get("title", "").startswith("tab-s1"), b)
check("…and one Dock bounce", r.bounced == 1, r.bounced)
r.pass_(s1="working")
r.pass_(s1="done")
check("the next turn, started by no Enter here, says nothing", len(r.sent) == 1, r.sent)

print("2. a turn this keyboard did not start: nothing")
r = Rig()
r.tab("s2")
r.pass_(s2="idle")
r.pass_(s2="working")
r.pass_(s2="done")
check("no banner, no bounce", r.sent == [] and r.bounced == 0, (r.sent, r.bounced))

print("3. looking at that tab: nothing and it counts as seen; looking at another tab: the banner goes out")
r = Rig()
r.tab("s3"); r.tab("s4")
r.pass_(s3="idle", s4="idle")
r.enter("s3"); r.enter("s4")
r.watching = "s3"
r.pass_(s3="working", s4="working")
r.pass_(s3="done", s4="done")
check("only the tab not being looked at", [x["title"].split("：")[0] for x in r.sent] == ["tab-s4"], r.sent)
r.watching = ""
r.pass_(s3="working")
r.pass_(s3="done")
check("the seen turn is not announced later", [x["title"].split("：")[0] for x in r.sent] == ["tab-s4"], r.sent)

print("4. the setting off: nothing; on again later does not replay the turn")
r = Rig()
r.tab("s5")
r.pass_(s5="idle")
r.enabled = False
r.enter("s5")
r.pass_(s5="working")
r.pass_(s5="done")
check("off: nothing", r.sent == [] and r.bounced == 0, r.sent)
r.enabled = True
r.pass_(s5="working")
r.pass_(s5="done")
check("on again: that turn is not replayed", r.sent == [], r.sent)
r.enter("s5")
r.pass_(s5="working")
r.pass_(s5="done")
check("…a new Enter is announced", len(r.sent) == 1, r.sent)

print("5. waiting for you after an Enter: one banner; its later done without a new Enter says nothing")
r = Rig()
r.tab("s6")
r.pass_(s6="idle")
r.enter("s6")
r.pass_(s6="working")
r.pass_(s6={"state": "decision", "blocked": "Allow Bash: rm build/"})
check("one 'waiting for you' banner with the prompt", len(r.sent) == 1 and "Allow Bash" in r.sent[0]["text"]
      and "tab-s6" in r.sent[0]["title"], r.sent)
r.pass_(s6="working")
r.pass_(s6="done")
check("its later done, no new Enter: nothing more", len(r.sent) == 1, r.sent)

print("6. one banner per turn across the monitor and the Telegram bridge")
r = Rig()
r.tab("s7")
r.pass_(s7="idle")
r.enter("s7")
r.pass_(s7="working")
desktop_notify.note("s7")                # the bridge's own banner for this turn went out first
r.pass_(s7="done")
check("the monitor stays quiet after the bridge's banner", r.sent == [], r.sent)
r = Rig()
r.tab("s8")
r.pass_(s8="idle")
r.enter("s8")
r.pass_(s8="working")
r.pass_(s8="done")
check("after the monitor's banner, recently() tells the bridge to stay quiet",
      len(r.sent) == 1 and desktop_notify.recently("s8") and not desktop_notify.recently("s9"), r.sent)
desktop_notify._LAST["s8"] = (time.monotonic() - desktop_notify.COOLDOWN_S - 1, desktop_notify._LAST["s8"][1])
check("…for COOLDOWN_S only", not desktop_notify.recently("s8"))
r = Rig()
r.tab("s11")
r.pass_(s11="idle")
r.enter("s11")
r.pass_(s11="working")
r.pass_(s11={"state": "decision", "blocked": "Allow Bash: make"})
r.enter("s11")                           # the person answers the prompt with Enter, seconds later
r.pass_(s11="working")
r.pass_(s11="done")
check("waiting, Enter, done within the cooldown: two banners, the second 'done'",
      len(r.sent) == 2 and "tab-s11" in r.sent[1]["title"] and r.sent[1]["text"] == "last line of s11", r.sent)
r.enter("s11")
r.pass_(s11="working")
desktop_notify.note("s11")               # the bridge announces this next turn first
r.pass_(s11="done")
check("…but a turn the bridge announced stays one banner", len(r.sent) == 2, r.sent)

print("7. a tab already done when the app starts is not announced")
r = Rig()
r.tab("s10")
r.enter("s10")
r.pass_(s10="done")
r.pass_(s10="done")
check("nothing", r.sent == [], r.sent)

print("8. the app")
import main  # noqa: E402
from main import Api  # noqa: E402

api = Api()
written = []
s = types.SimpleNamespace(
    sid="s1", cmd="claude", cwd="~", lock=MagicMock(), write=lambda d: written.append(d),
    _recent=bytearray(), _startup_trust_pending=False, _last_activity_time=0.0, _last_user_activity_time=0.0,
    _idle_reap_state="", _slug_pending=False, _tmux_name=None, _init_pending=False, _master_turn=False)
api.sessions = {"s1": s}
api.bridge = None
api._arm_awaiting_response = lambda *a, **k: None
api.write_input("s1", "hello")
check("typing without Enter stamps nothing", not getattr(s, "_ui_submit_at", 0.0))
t0 = time.time()
api.write_input("s1", "\r")
check("Enter stamps _ui_submit_at", getattr(s, "_ui_submit_at", 0.0) >= t0, getattr(s, "_ui_submit_at", None))

seen = []
api._desk_observe = lambda out: seen.append(dict(out))
api._push_observe = None
api._deliv_observe = None
api._notify_transitions({"s1": {"state": "done"}})
check("the status monitor's pass reaches the desktop notices", seen == [{"s1": {"state": "done"}}], seen)

src = (HERE / "api_status.py").read_text(encoding="utf-8")
tree = ast.parse(src)
fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_desk_observe")
body = ast.get_source_segment(src, fn)
check("…gated on completion_notifications (on unless set false) and on the tab the person is looking at",
      '"completion_notifications", True) is not False' in body and "desktop_notify.frontmost()" in body
      and "_active_sid" in body, body[:300])

btg = (HERE / "bridge_telegram.py").read_text(encoding="utf-8")
for name in ("_maybe_notify_completion", "_signal_desktop_notify"):
    seg = btg[btg.index(f"def {name}("):]
    seg = seg[:seg.index("\n    def ", 10)]
    check(f"bridge {name} checks and records the shared cooldown",
          "desktop_notify.recently(slot.sid)" in seg and "desktop_notify.note(slot.sid)" in seg
          and seg.index("desktop_notify.recently") < seg.index('["osascript", "-e", script]'), seg[:200])

print("9. desktop_notify.command")
plat = sys.platform
try:
    sys.platform = "darwin"
    cmd = desktop_notify.command('a "b"', "line\nbreak", subtitle="ShellBot", sound="Glass")
    check("subtitle and sound in the osascript line, escaped",
          cmd[:2] == ["osascript", "-e"] and 'with title "a \\"b\\""' in cmd[2] and 'subtitle "ShellBot"' in cmd[2]
          and 'sound name "Glass"' in cmd[2] and "line break" in cmd[2], cmd)
    cmd = desktop_notify.command("t", "x")
    check("the two-argument call is unchanged", cmd == ["osascript", "-e", 'display notification "x" with title "t"'],
          cmd)
finally:
    sys.platform = plat
desktop_notify.SENT.clear()
desktop_notify.BOUNCED.clear()
check("in a test nothing reaches the screen: send records, bounce records",
      desktop_notify.send("t", "x", key="k") is False and desktop_notify.SENT == [("t", "x")]
      and desktop_notify.bounce() is False and len(desktop_notify.BOUNCED) == 1 and desktop_notify.recently("k"))

print("10. a coarse clock (Windows: time.monotonic moves in ~15.6 ms steps)")
_real_monotonic = time.monotonic
time.monotonic = lambda: int(_real_monotonic() / 0.015625) * 0.015625
try:
    a = desktop_notify.note("c1")
    b = desktop_notify.note("c1")                  # recorded in the same clock step
    check("two notices recorded in one clock step get different stamps", a != b and desktop_notify.last("c1") == b,
          (a, b))
    r = Rig()
    r.tab("s12")
    r.pass_(s12="idle")
    r.enter("s12")
    r.pass_(s12="working")
    r.pass_(s12="done")
    r.enter("s12")
    r.pass_(s12="working")
    desktop_notify.note("s12")                     # the bridge announces the next turn, in the same clock step
    r.pass_(s12="done")
    check("with a coarse clock a turn the bridge announced still stays one banner (one for the first turn only)",
          len(r.sent) == 1, r.sent)
finally:
    time.monotonic = _real_monotonic

print(f"\nResults: {passed} passed, {failed} failed")
if failed:
    print("FAILED")
    sys.exit(1)
