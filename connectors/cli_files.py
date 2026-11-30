"""The two settings files ShellBot reads or edits itself, for the AI programs that have no safe command for it.

  * OpenCode: `opencode mcp add` asks questions for a local server, so ShellBot writes the entry into OpenCode's
    own global file (`$XDG_CONFIG_HOME/opencode/opencode.json`, else `~/.config/opencode/opencode.json`). Only
    ShellBot's own key under "mcp" is added, replaced or removed; every other key and entry stays as it was.
  * Pi: `pi mcp add` / `remove` write `mcp.json` (`$PI_CODING_AGENT_DIR` or `~/.pi/agent`), but `pi mcp list` starts
    every server (a dead one blocks it for a minute), so a look-up reads that file instead.

What this module promises, like clis.py:

  * A file that is not plain JSON (it has comments, or it is only an `opencode.jsonc`) is never rewritten: the
    caller gets `NotPlainJson` and says so. Nothing is written for a name that is not ShellBot's own (the caller
    has already checked it with `clis.own`).
  * A write goes to a temporary file in the same folder and is moved over the real one, so a program reading the
    file never sees half of it. A symbolic link is written through, not replaced; a file's permissions are kept.
  * It never touches a real file under test: `default_path` refuses while a test runs, a test passes its own.
  * What a file holds is looked at for one thing (is our key there) and dropped: never logged or returned.
"""

import json
import os
import shutil
import tempfile
import threading
from pathlib import Path

OPENCODE_SCHEMA = "https://opencode.ai/config.json"
_LOCK = threading.Lock()                       # this process's own writers; another program can still write at the same time


class NotPlainJson(ValueError):
    """The settings file has comments, is not JSON, or is not shaped as expected: it was left as it is."""
    code = "cli_file_not_plain_json"


def default_path(cli: str, env: dict = None) -> Path:
    """Where the real file is for `cli` (opencode | pi). Refuses under test: a test that reaches here would
    change a real AI program's settings."""
    import sf_config
    if sf_config._running_tests():
        raise RuntimeError("a test must pass its own files")
    env = os.environ if env is None else env
    if cli == "opencode":
        base = env.get("XDG_CONFIG_HOME") or ""
        root = Path(base) if base and os.path.isabs(base) else Path.home() / ".config"
        return root / "opencode" / "opencode.json"
    if cli == "pi":
        base = os.path.expanduser(env.get("PI_CODING_AGENT_DIR") or "")
        return (Path(base) if base else Path.home() / ".pi" / "agent") / "mcp.json"
    raise KeyError(cli)


def _load(path) -> tuple:
    """(the file's object, whether the file exists). A missing file is ({}, False); one that is not plain JSON, or
    whose top level is not an object, is NotPlainJson; a missing `.json` beside an existing `.jsonc` too."""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        if path.suffix == ".json" and path.with_suffix(".jsonc").exists():
            raise NotPlainJson("only a .jsonc file")
        return {}, False
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        raise NotPlainJson("not plain JSON")
    if not isinstance(data, dict):
        raise NotPlainJson("not an object")
    return data, True


def _table(data: dict, key: str, make: bool = False):
    """The object under `key` (an absent one is {} and, with `make`, put in), or NotPlainJson when it is something else."""
    cur = data.get(key)
    if cur is None:
        cur = {}
        if make:
            data[key] = cur
    elif not isinstance(cur, dict):
        raise NotPlainJson(f"{key} is not an object")
    return cur


def _write(path, data: dict, existed: bool) -> None:
    real = os.path.realpath(path)
    folder = os.path.dirname(real)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".shellbot-", suffix=".tmp", dir=folder)       # same folder: os.replace stays on one disk
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        if existed:
            shutil.copymode(real, tmp)                                               # a new file stays private (0600): it may hold a key
        os.replace(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def opencode_entry(command, env=None) -> dict:
    """The entry OpenCode takes for a local server (`opencode mcp list` accepts it; a wrong shape is refused with
    "Missing key mcp.<name>.command / .enabled"). `environment` is left out when there is none."""
    entry = {"type": "local", "command": [str(w) for w in command]}
    if env:
        entry["environment"] = {str(k): str(v) for k, v in env.items()}
    entry["enabled"] = True
    return entry


def opencode_put(path, server: str, command, env=None) -> str:
    """Put ShellBot's entry into the file: "added", or "replaced" when ours was there. Creates the file when missing."""
    with _LOCK:
        data, existed = _load(path)
        mcp = _table(data, "mcp", make=True)
        state = "replaced" if server in mcp else "added"
        mcp[server] = opencode_entry(command, env)
        if not existed:
            data = {"$schema": OPENCODE_SCHEMA, **data}
        _write(path, data, existed)
    return state


def opencode_drop(path, server: str) -> str:
    """Take only our key out ("removed"); "absent" when it was not there (the file is then not written, or created)."""
    with _LOCK:
        data, existed = _load(path)
        mcp = _table(data, "mcp")
        if not existed or server not in mcp:
            return "absent"
        del mcp[server]
        _write(path, data, existed)
    return "removed"


def opencode_has(path, server: str) -> str:
    """"present" when our key is there as a local server, else "absent"."""
    data, _ = _load(path)
    entry = _table(data, "mcp").get(server)
    return "present" if isinstance(entry, dict) and entry.get("type") == "local" else "absent"


def pi_has(path, server: str) -> str:
    """"present" when Pi's `mcp.json` has our server, else "absent"."""
    data, _ = _load(path)
    return "present" if server in _table(data, "mcpServers") else "absent"
