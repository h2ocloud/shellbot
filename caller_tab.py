"""Which tab a local command was typed in, read from the processes and not from what the caller says.

`sfctl` talks to the app through files, so there is no connection to ask, and `$SF_SID` is only a word the caller may
change or leave out. But sfctl waits for its answer: while it waits its process is there, and its parents lead to the
pane of the tab it runs in. The process has to be `sfctl <needle>` itself, so naming another tab's
process does not help. No answer (Windows, no tmux, a process of its own outside every tab) is "": the caller refuses.
"""
import re
import subprocess

import tmux_sessions
from sf_log import _dlog

_PYTHON = re.compile(r"[Pp]ython[\d.]*")
_PLAIN_FLAG = re.compile(r"-[uIsEBOSPbdqv]+")       # not -c or -m: what follows them is not a file


def processes() -> dict:
    """{pid: (parent, command line)} of this computer, or {} when it cannot be read."""
    try:
        out = subprocess.run(["ps", "-axww", "-o", "pid=,ppid=,command="], capture_output=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError) as e:
        _dlog("sfctl", f"caller: ps failed: {e!r}")
        return {}
    table = {}
    for line in out.decode("utf-8", "replace").splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            table[int(parts[0])] = (int(parts[1]), parts[2])
    return table


def runs(line: str, needle: str) -> bool:
    """Is this command line `sfctl <needle> …` itself (behind its Python), not one that only has the words in it?"""
    words = line.split()
    if words and _PYTHON.fullmatch(words[0].rsplit("/", 1)[-1]):
        words.pop(0)
        while words and _PLAIN_FLAG.fullmatch(words[0]):
            words.pop(0)
    return len(words) > 1 and words[0].rsplit("/", 1)[-1] in ("sfctl", "sfctl.py") and words[1] == needle


def tab_above(pid, table: dict, panes: dict, needle: str) -> str:
    """The sid whose pane is `pid` or above it, when `pid` really runs `needle`. panes: {pane pid: sid}."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return ""
    if not runs(table.get(pid, (0, ""))[1], needle):
        return ""
    for _step in range(64):
        if pid in panes:
            return panes[pid]
        pid = table.get(pid, (0, ""))[0]
        if pid <= 1:
            break
    return ""


def sid_of(pid, sessions: dict, tmux, needle: str) -> str:
    """The open tab (a key of `sessions`) that process `pid`, a waiting `sfctl <needle>`, runs in, or ""."""
    names = {getattr(s, "_tmux_name", None): sid for sid, s in list(sessions.items())}
    panes = {row["pane_pid"]: names[row["name"]] for row in tmux_sessions.session_details(tmux) if row["name"] in names and row["pane_pid"] > 1}
    return tab_above(pid, processes(), panes, needle) if panes else ""
