#!/usr/bin/env python3
"""A tab started again (relaunch, restore after a reboot) runs on the model its bot's settings pin now, and a model
written as its display name (`--model 'Opus 5.5'`) is put back as the id it stands for.

Reported: a bot's model was changed in its settings, then its tab was relaunched (`sfctl relaunch`) or restored after
a restart; the tab came back on the model it had been woken with. On another computer a tab's saved command held
`--model 'Opus 5.5'` (the name the model chip shows, which `agent_model.apply` quotes that way), and after a restart
the CLI could not start that model.

  1. agent_model reads and replaces a quoted --model value whole (it read `Opus`, and replacing it left `5.5'`)
  2. a display name is mapped to the id by the mappings already in the code: the picker's labels (agent_model's
     table, Codex's own list, pi's models.json) and, for a Claude model with a version, the inverse of
     agent_status._pretty_model, accepted only when it maps back to the same name and the check knows the id
  3. relaunch (`relaunch_session`, the path `sfctl relaunch` takes): a bot's tab comes back on its roster's model,
     still resuming its conversation, with its persona; a roster model that is itself a display name becomes the id;
     any tab's display name becomes the id; the saved command (session_manifest) follows
  4. restore after a reboot (`_soft_restore_entry`): the same
  5. what is left alone: a roster on another CLI (switched for the next wake), a roster that pins no model, a model
     the check knows, a name nothing maps, a command wrapped in a shell or with `;` / `||` after the CLI (a flag at
     the end would land on the other program)
  6. pi: a relaunched conversation keeps the model it was switched to inside (agent_pi.keep_model) while the roster
     still pins the model that conversation started on (also a bare-id pin on a provider models.json does not
     define); once the roster names another one, the roster's wins
  7. with the bots feature off: the roster's model still, as a wake applies it (Api._agent_roster_config); no persona
  8. a wake (Api._agent_roster_config, the command bots_open starts): a roster model stored as its display name is
     pinned as the id it stands for, not as `--model 'Opus 5.5'`

No tmux and no CLI are started: Session is a stand-in. Demo data only.
Run: .venv/bin/python tests_relaunch_roster_model.py
"""
import json
import os
import shlex
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-relaunch-model-"))
os.environ["HOME"] = str(TMP / "home")
os.environ["SHELLFRAME_BOTS_DIR"] = str(TMP / "bots")
os.environ["PI_CODING_AGENT_DIR"] = str(TMP / "pi")
os.environ["CODEX_HOME"] = str(TMP / "codex")             # no models_cache.json: Codex lists agent_model's table
os.environ["SHELLFRAME_PROMPT_LANG"] = "en"
os.environ.pop("SHELLFRAME_CONFIG_DIR", None)            # a test folder of its own (sf_config), never a real one
os.environ.pop("CLAUDE_CONFIG_DIR", None)
(TMP / "home").mkdir(parents=True)
(TMP / "codex").mkdir()
(TMP / "pi").mkdir()
(TMP / "pi" / "models.json").write_text(json.dumps({"providers": {"local": {"models": [
    {"id": "model-a"}, {"id": "model-b"}, {"id": "model-c"}]}}}), encoding="utf-8")
sys.modules["webview"] = MagicMock()
sys.modules["bridge_telegram"] = MagicMock()
sys.path.insert(0, str(HERE))
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "debug.log")
import agent_model as M  # noqa: E402
import agent_status  # noqa: E402
import main  # noqa: E402
from main import Api  # noqa: E402

main.CONFIG_FILE = TMP / "config.json"
main.CONFIG_DIR = TMP / "cfg"
main.ACCOUNT_MANAGER.ensure = lambda cfg: False         # never look for or copy a real CLI login
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


def model_of(cmd):
    """The --model a command really passes, as the shell would split it ('' when none, None when it does not parse)."""
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        return None
    vals = [tokens[i + 1] for i, t in enumerate(tokens[:-1]) if t == "--model"]
    vals += [t.split("=", 1)[1] for t in tokens if t.startswith("--model=")]
    return vals[-1] if len(vals) == 1 else ("" if not vals else f"two: {vals}")


ROLE, PI_ROLE = "Demo Helper", "Demo Pi"
U = "11111111-2222-4333-8444-555555555555"


class Tab:
    """Stands in for Session: keeps what the relaunch and the restore read and write, starts nothing."""

    def __init__(self, sid, cmd="bash", cols=120, rows=30, on_data=None, tmux_name=None, account_refs=None, **kw):
        self.sid, self.cmd, self.cols, self.rows = sid, cmd, cols, rows
        self._tmux_name = tmux_name or f"sf_{sid}"
        self.account_refs = dict(account_refs or {})
        self._custom_label = None
        self.session_id = ""
        self._recent, self.lock = bytearray(), threading.Lock()
        self._startup_trust_pending, self._init_pending = True, True
        self.alive = True

    def kill(self, kill_tmux=True):
        self._killed = True
        self.alive = False

    def write(self, text):
        pass


main.Session = Tab


def write_config(model="claude-opus-5-6", cmd="claude --model claude-opus-5-5", pi_model="local/model-a", bots=True):
    roster = {ROLE: {"label": ROLE, "cmd": cmd, "model": model, "bot": {}},
              PI_ROLE: {"label": PI_ROLE, "cmd": "sf-pi-local", "model": pi_model, "bot": {}}}
    main.CONFIG_FILE.write_text(json.dumps({
        "settings": {"experimental_bots": bots}, "agent_roster": roster,
        "bots_sessions": {"s5": {"bot": ROLE}, "s7": {"bot": PI_ROLE}},
        "session_labels": {"s1": "plain tab", "s5": ROLE, "s7": PI_ROLE}, "session_order": ["s1", "s5", "s7"]}),
        encoding="utf-8")


def make_api(tabs=()):
    api = Api.__new__(Api)
    api.sessions = {t.sid: t for t in tabs}
    api._disconnected = {}
    api._counter = 9
    api.bridge = api.line_bridge = None
    api._window = None
    api._output_event = threading.Event()
    api._hook_events, api._status_cache = {}, {}
    api._manifest_hold_until = 0.0
    api._notify_ui_sessions_changed = lambda: None
    api._start_startup_trust_watcher = lambda sid, s: None
    api._sync_bridge_sessions = lambda: None
    api._pane_pids = lambda s: []
    api._actual_claude_home = lambda s, csid: ""
    api._carry_claude_transcript = lambda *a, **k: None
    api._claude_transcript_exists = lambda csid: True
    return api


def manifest_cmd(sid):
    cfg = json.loads(main.CONFIG_FILE.read_text(encoding="utf-8"))
    return next((e.get("cmd", "") for e in cfg.get("session_manifest") or [] if e.get("sid") == sid), "")


def relaunch(sid, cmd, label):
    old = Tab(sid, cmd)
    old._custom_label = label
    old.session_id = U
    api = make_api([old])
    res = json.loads(api.relaunch_session(sid))
    new = api.sessions.get(sid)
    return res, (new.cmd if new is not None and new is not old else "")


# ── 1 ─────────────────────────────────────────────────────────────────────────
print("1. a quoted --model value is read and replaced whole")
SAVED = f"claude --model 'Opus 5.5' --resume {U}"
check("current_model reads the whole quoted value", M.current_model(SAVED) == "Opus 5.5", M.current_model(SAVED))
out = M.apply(SAVED, "opus")
check("apply replaces it, nothing of the old value left, one --model", model_of(out) == "opus" and "5.5" not in out, out)
check("…and a plain value as before", M.apply("claude --model haiku --resume x", "opus") == "claude --resume x --model opus",
      M.apply("claude --model haiku --resume x", "opus"))
check("…and a value after =", M.apply("claude --model=haiku", "opus") == "claude --model opus", M.apply("claude --model=haiku", "opus"))
check("a display name pinned on a command is quoted by apply: the shape the report found",
      M.apply("claude", "Opus 5.5") == "claude --model 'Opus 5.5'", M.apply("claude", "Opus 5.5"))

# ── 2 ─────────────────────────────────────────────────────────────────────────
print("2. a display name back to the id, through the mappings already in the code")
name_to = getattr(M, "model_for_name", None)
check("agent_model.model_for_name exists", callable(name_to))
if callable(name_to):
    for cmd, name, want in (("claude", "Opus 5.5", "claude-opus-5-5"), ("claude", "Sonnet 5.6", "claude-sonnet-5-6"),
                            ("claude", "Haiku 4.5", "claude-haiku-4-5"), ("claude", "Fable 5", "claude-fable-5"),
                            ("claude", "opus 5.5", "claude-opus-5-5"), ("claude", "Opus", "opus"),
                            ("claude --model x", " Opus  5.5 ", "claude-opus-5-5"),
                            ("codex", "GPT-5.5", "gpt-5.5"), ("codex", "GPT-5.4 mini", "gpt-5.4-mini"),
                            ("grok", "Grok 4.7", "grok-4.7"), ("sf-pi-local", "model-b · local", "local/model-b"),
                            ("claude", "Banana 2", ""), ("claude", "Opus 5.5 beta", ""), ("claude", "Opus 5.5.1", ""),
                            ("claude", "GPT-5.5", ""), ("bash", "Opus 5.5", ""), ("claude", "", "")):
        got = name_to(cmd, name)
        check(f"{cmd!r}: {name!r} → {want or 'nothing'!r}", got == want, got)
    ids = ("claude-opus-5-5", "claude-opus-4-8", "claude-sonnet-5-6", "claude-haiku-4-5", "claude-fable-5")
    check("every Claude id the badge names comes back from its name (agent_status._pretty_model)",
          all(name_to("claude", agent_status._pretty_model(i)) == i for i in ids),
          [(i, agent_status._pretty_model(i), name_to("claude", agent_status._pretty_model(i))) for i in ids])

# ── 3 ─────────────────────────────────────────────────────────────────────────
print("3. relaunch (the path sfctl relaunch takes)")
write_config()
res, cmd = relaunch("s5", f"claude --model claude-opus-5-5 --session-id {U}", ROLE)
check("the relaunch reports success", res.get("success") is True, res)
check("a bot's tab comes back on the model its settings pin now", model_of(cmd) == "claude-opus-5-6", cmd)
check("…still resuming its conversation", f"--resume {U}" in cmd and "--session-id" not in cmd, cmd)
check("…with its persona", "--append-system-prompt-file" in cmd, cmd)
check("…and its saved command (session_manifest) is that command", manifest_cmd("s5") == main._canonical_cmd(cmd),
      manifest_cmd("s5"))

write_config(model="Opus 5.6")
res, cmd = relaunch("s5", f"claude --model claude-opus-5-5 --session-id {U}", ROLE)
check("a roster model written as its display name: the id it stands for", model_of(cmd) == "claude-opus-5-6", cmd)

write_config(model="", cmd="claude --model claude-sonnet-5-6")
res, cmd = relaunch("s5", f"claude --model claude-opus-5-5 --session-id {U}", ROLE)
check("a roster that pins its model in its command only: that model", model_of(cmd) == "claude-sonnet-5-6", cmd)

write_config()
res, cmd = relaunch("s1", f"claude --model 'Opus 5.5' --session-id {U}", "plain tab")
check("a tab that is no bot, saved with a display name: the id, and the command parses",
      model_of(cmd) == "claude-opus-5-5" and f"--resume {U}" in cmd, cmd)
check("…and its saved command", model_of(manifest_cmd("s1")) == "claude-opus-5-5", manifest_cmd("s1"))

# ── 4 ─────────────────────────────────────────────────────────────────────────
print("4. restore after a reboot (_soft_restore_entry; the tmux sessions are gone)")
write_config()
api = make_api()
cfg = main.load_config()
for sid, saved, want in (("s5", "claude --model claude-opus-5-5", "claude-opus-5-6"),
                         ("s1", "claude --model 'Opus 5.5'", "claude-opus-5-5")):
    entry = {"sid": sid, "cmd": saved, "claude_session_id": U, "tmux_name": f"sf_{sid}"}
    one = api._soft_restore_entry(entry, cfg, 120, 30, {}, {}, set())
    got = (one or {}).get("cmd", "")
    check(f"{sid} ({'a bot' if sid == 's5' else 'no bot'}): back on {want}, resuming",
          model_of(got) == want and f"--resume {U}" in got, got)

# ── 5 ─────────────────────────────────────────────────────────────────────────
print("5. left alone")
api = make_api()
api.sessions = {"s5": Tab("s5"), "s1": Tab("s1")}
api.sessions["s5"]._custom_label = ROLE
TAB = f"claude --model claude-opus-5-5 --resume {U}"
write_config(model="gpt-5.5", cmd="codex")
check("a roster switched to another CLI for its next wake: the tab keeps its CLI's model",
      model_of(api._bots_tab_launch_cmd("s5", TAB)) == "claude-opus-5-5", api._bots_tab_launch_cmd("s5", TAB))
write_config(model="", cmd="claude")
check("a roster that pins no model: the tab's own stays", model_of(api._bots_tab_launch_cmd("s5", TAB)) == "claude-opus-5-5",
      api._bots_tab_launch_cmd("s5", TAB))
write_config(model="Banana 2")
check("a roster model nothing maps: the tab's own stays", model_of(api._bots_tab_launch_cmd("s5", TAB)) == "claude-opus-5-5",
      api._bots_tab_launch_cmd("s5", TAB))
write_config()
check("a tab with no --model: the roster's is added", model_of(api._bots_tab_launch_cmd("s5", f"claude --resume {U}"))
      == "claude-opus-5-6", api._bots_tab_launch_cmd("s5", f"claude --resume {U}"))
for cmd in (TAB, "claude --model sonnet", f"claude --model 'Banana 2' --resume {U}", "bash", "codex -m gpt-5.4",
            "zsh -lc 'claude --model claude-opus-5-5'", "cd ~/w && claude --model claude-haiku-4-5",
            "claude --model 'Opus 5.5'; echo done", "claude --model 'Opus 5.5' # note"):
    check(f"no bot: {cmd!r} as it was", api._bots_tab_launch_cmd("s1", cmd) == cmd, api._bots_tab_launch_cmd("s1", cmd))
check("a bot's tab with `|| …` after the CLI: its model as it was (the flag would land on the other program)",
      model_of(api._bots_tab_launch_cmd("s5", "claude --model claude-opus-5-5 || true")) == "claude-opus-5-5",
      api._bots_tab_launch_cmd("s5", "claude --model claude-opus-5-5 || true"))
check("…a `cd … &&` before it is no such thing", model_of(api._bots_tab_launch_cmd("s5", "cd ~/w && claude --model claude-opus-5-5"))
      == "claude-opus-5-6", api._bots_tab_launch_cmd("s5", "cd ~/w && claude --model claude-opus-5-5"))
check("a bot's tab wrapped in a shell: as it was (words after the script never reach the CLI)",
      api._bots_tab_launch_cmd("s5", "zsh -lc 'claude --model claude-opus-5-5'") == "zsh -lc 'claude --model claude-opus-5-5'",
      api._bots_tab_launch_cmd("s5", "zsh -lc 'claude --model claude-opus-5-5'"))

# ── 6 ─────────────────────────────────────────────────────────────────────────
print("6. pi: the conversation's own switch, and the roster")


def pi_session(*models, name):
    p = TMP / name
    p.write_text("\n".join(json.dumps(x) for x in [{"type": "session"}] + [
        {"type": "model_change", "provider": pr, "modelId": m} for pr, m in models]) + "\n", encoding="utf-8")
    return str(p)


api.sessions["s7"] = Tab("s7")
f = pi_session(("local", "model-a"), ("local", "model-b"), name="switched.jsonl")
kept = f"sf-pi-local --session {f} --model local/model-b"           # what agent_pi.keep_model made of the relaunch
write_config(pi_model="local/model-a")
check("the roster still pins what the conversation started on: the model it was switched to stays",
      model_of(api._bots_tab_launch_cmd("s7", kept)) == "local/model-b", api._bots_tab_launch_cmd("s7", kept))
write_config(pi_model="local/model-c")
check("the roster names another model: the roster's", model_of(api._bots_tab_launch_cmd("s7", kept)) == "local/model-c",
      api._bots_tab_launch_cmd("s7", kept))
check("…a restore (no session file named, only its id): the roster's too",
      model_of(api._bots_tab_launch_cmd("s7", "sf-pi-local --model local/model-a --session-id x")) == "local/model-c",
      api._bots_tab_launch_cmd("s7", "sf-pi-local --model local/model-a --session-id x"))

import agent_pi  # noqa: E402
import launch_cmd  # noqa: E402
f = pi_session(("elsewhere", "model-z"), ("elsewhere", "model-y"), name="bare.jsonl")
kept, _ = agent_pi.keep_model(launch_cmd.pi_with_session("pi --provider elsewhere --model model-z", f), f)
write_config(pi_model="model-z")
check("a bare-id pin on a provider models.json does not define, unchanged since the conversation began: its switch stays",
      model_of(kept) == "model-y" and model_of(api._bots_tab_launch_cmd("s7", kept)) == "model-y",
      (kept, api._bots_tab_launch_cmd("s7", kept)))

# ── 7 ─────────────────────────────────────────────────────────────────────────
print("7. the bots feature off")
write_config(bots=False)
res, cmd = relaunch("s5", f"claude --model claude-opus-5-5 --session-id {U}", ROLE)
check("a bot's tab still comes back on the roster's model, as a wake would start it, and without a persona",
      model_of(cmd) == "claude-opus-5-6" and "--append-system-prompt-file" not in cmd and f"--resume {U}" in cmd, cmd)

# ── 8 ─────────────────────────────────────────────────────────────────────────
print("8. a wake")
for model, want in (("Opus 5.5", "claude-opus-5-5"), ("claude-opus-5-6", "claude-opus-5-6"), ("Banana 2", "Banana 2")):
    woke = (Api._agent_roster_config({"agent_roster": {ROLE: {"cmd": "claude --model claude-opus-5-5", "model": model,
                                                              "bot": {}}}}).get(ROLE) or {}).get("cmd", "")
    check(f"roster model {model!r}: the tab starts on {want!r}", model_of(woke) == want, woke)

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
