#!/usr/bin/env python3
"""Issue #20: a tab's command is often wrapped in a shell, so the pinned id ShellBot
adds is followed by a closing quote, not by the end of the string. `without_session()`
must take the id out in that case too, and leave everything else — the quotes, the
spacing, a command without an id — exactly as written.

Run: .venv/bin/python tests_launch_cmd_pinned.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import launch_cmd  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


UUID = "11111111-2222-3333-4444-555555555555"

print("1. a wrapped command: the id is followed by a closing quote")
check("…the id last inside single quotes",
      launch_cmd.without_session(f"zsh -lc 'cd ~/x && claude --model m --session-id {UUID}'")
      == "zsh -lc 'cd ~/x && claude --model m'",
      launch_cmd.without_session(f"zsh -lc 'cd ~/x && claude --model m --session-id {UUID}'"))
check("…inside double quotes",
      launch_cmd.without_session(f'zsh -lc "cd ~/x && claude --model m --session-id {UUID}"')
      == 'zsh -lc "cd ~/x && claude --model m"',
      launch_cmd.without_session(f'zsh -lc "cd ~/x && claude --model m --session-id {UUID}"'))
check("…the id not last: the rest of the command stays",
      launch_cmd.without_session(f"zsh -lc 'claude --session-id {UUID} --model m'")
      == "zsh -lc 'claude --model m'",
      launch_cmd.without_session(f"zsh -lc 'claude --session-id {UUID} --model m'"))
check("…the `--session-id=<uuid>` form (an equals, not a space)",
      launch_cmd.without_session(f"zsh -lc 'claude --model m --session-id={UUID}'")
      == "zsh -lc 'claude --model m'",
      launch_cmd.without_session(f"zsh -lc 'claude --model m --session-id={UUID}'"))
check("…--resume <uuid> wrapped",
      launch_cmd.without_session(f"zsh -lc 'cd ~/x && claude --resume {UUID}'")
      == "zsh -lc 'cd ~/x && claude'",
      launch_cmd.without_session(f"zsh -lc 'cd ~/x && claude --resume {UUID}'"))

print("2. as before")
check("an unwrapped `claude --session-id <uuid>`",
      launch_cmd.without_session(f"claude --session-id {UUID}") == "claude",
      launch_cmd.without_session(f"claude --session-id {UUID}"))
check("a command without any id stays unchanged",
      launch_cmd.without_session("zsh -lc 'cd ~/x && claude --model m'")
      == "zsh -lc 'cd ~/x && claude --model m'",
      launch_cmd.without_session("zsh -lc 'cd ~/x && claude --model m'"))

print(f"\nResults: {passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")