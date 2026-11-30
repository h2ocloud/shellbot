"""Adding, removing and looking up an MCP server in each AI program, safely and repeatably.

What this module promises:

  * It only ever touches an entry named `shellbot-…` (ShellBot's own). A name that is not is refused
    before any program is started (`ForeignEntry`).
  * Adding is "remove ours, then add ours", every time, so running it twice, or after a settings change,
    gives the same result. It never relies on an "already exists" message.
  * It never starts a real program unless a caller hands it a real runner. The default runner refuses
    while a test runs; tests pass a stand-in that records the argument list.
  * A program's output is looked at for one thing (is the name there) and dropped. It is never logged or
    returned. A command shown to the person goes through `secrets.mask` first.
  * What a program cannot do is said, not hidden: `table()` lists, per AI program, whether ShellBot can
    set the connection up (`auto`), only describe it (`manual`) or not at all (`unsupported`).
  * A program that is too old is not asked: Pi needs 1.0 for `pi mcp add`, and an older one answers `outdated`
    (with the version read, digits only, and the minimum) without a command being run.

The commands below are from each program's own `mcp --help` (looked up 2026-11, run against no real
account). `claude` and `codex` keep the server in their user settings; `agy`, `grok` and Pi 1.x the same
through their `mcp add`. OpenCode's `mcp add` asks questions, so ShellBot writes its global `opencode.json`
itself (cli_files.py: plain JSON only, a file with comments is left alone). Cursor Agent has no add command:
for it ShellBot shows what to enter (`manual_entry`). A look-up in OpenCode and Pi reads the file: their `mcp list`
starts every server and waits on a dead one.
"""

import os
import re
import subprocess
import sys
import time
from collections import namedtuple
from pathlib import Path

from . import cli_files, secrets

OWN_PREFIX = "shellbot-"
TIMEOUT_S = 40.0
VERSION_TTL_S = 60.0                  # how long a program's version is remembered (an update is seen within a minute)
MIN_VERSION = {"pi": (1, 0)}          # the oldest version that has the commands ShellBot runs
FILE_CLIS = ("opencode", "pi")        # looked up by reading the program's settings file
CLI_IDS = ("claude", "codex", "pi", "opencode", "agy", "grok", "cursor")     # = usage_probe.PROVIDER_SPECS

# The CLI a command runs: its program past `cd … &&`, `env`, `exec`, `VAR=…` and an `sf-` launcher prefix (sf-codex, sf-pi-x).
_PROGRAM_CLI = {"claude": "claude", "codex": "codex", "pi": "pi", "opencode": "opencode", "agy": "agy", "grok": "grok",
                "cursor-agent": "cursor", "cursor": "cursor"}


def cli_of(cmd: str) -> str:
    """One of CLI_IDS for a launch command, or ''."""
    words = str(cmd or "").split("&&")[-1].split()
    words = [w for w in words if w not in ("env", "exec") and not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w)]
    base = re.sub(r"\.(exe|cmd)$", "", (words[0] if words else "").replace("\\", "/").split("/")[-1].lower())
    base = re.sub(r"^sf-", "", base)
    for prog, cli in _PROGRAM_CLI.items():
        if base == prog or base.startswith(prog + "-"):
            return cli
    return ""


def preferred_cli(cfg) -> str:
    """The CLI ShellBot connects a service for by default: the one the primary bot runs on (reported: most
    colleagues run Codex, and a connection made for Claude only did nothing for them); "claude" when there is
    no primary bot or ShellBot does not know its CLI. `cfg` is ShellBot's config (agent_roster)."""
    for e in ((cfg or {}).get("agent_roster") or {}).values():
        if isinstance(e, dict) and isinstance(e.get("bot"), dict) and e["bot"].get("primary") and not e["bot"].get("external"):
            return cli_of(e.get("cmd") or "") or "claude"
    return "claude"


Result = namedtuple("Result", "rc out")      # out: stdout+stderr, lowercase, for one phrase search, never shown


def _t(en, zh):
    return {"en": en, "zh": zh}


SUPPORT = {
    "claude": {"label": "Claude Code", "mcp": "auto", "connector": True, "where": "~/.claude.json",
               "note": _t("Also takes Claude's own connectors (set up on claude.ai).", "也可以用 Claude 帳號的連接器（在 claude.ai 設定）。")},
    "codex": {"label": "Codex", "mcp": "auto", "connector": False, "where": "~/.codex/config.toml",
              "note": _t("", "")},
    "agy": {"label": "Antigravity", "mcp": "auto", "connector": False, "where": "~/.gemini/config/mcp_config.json",
            "note": _t("Flags go before the server's name.", "旗標要放在名稱前面。")},
    "grok": {"label": "Grok Build", "mcp": "auto", "connector": False, "where": "~/.grok/config.toml",
             "note": _t("Also reads Claude's settings file, so a server added there may show up in it.", "也會讀 Claude 的設定檔，加在那裡的伺服器它可能也看得到。")},
    "opencode": {"label": "OpenCode", "mcp": "auto", "connector": False, "where": "~/.config/opencode/opencode.json",
                 "note": _t("ShellBot writes its entry into opencode.json itself. A file with comments (or only opencode.jsonc) is left alone: then add it by hand.",
                            "ShellBot 會自己把項目寫進 opencode.json。檔案有註解（或只有 opencode.jsonc）就不動它，請自己加。")},
    "cursor": {"label": "Cursor Agent", "mcp": "manual", "connector": False, "where": "~/.cursor/mcp.json",
               "note": _t("No add command: write the server into the file, then run `cursor-agent mcp enable <name>`.",
                          "沒有 add 指令：自己把伺服器寫進設定檔，再跑 `cursor-agent mcp enable <名稱>`。")},
    # Pi: `pi mcp add/remove` came with 1.x; Pi 0.x has no `pi mcp` command, so an older Pi is `outdated`, not manual.
    "pi": {"label": "Pi", "mcp": "auto", "connector": False, "where": "~/.pi/agent/mcp.json", "update": "pi update self",
           "note": _t("Needs Pi 1.0 or newer (`pi --version`); an older Pi has no MCP commands. Update it with `pi update self`.",
                      "要 Pi 1.0 以上（用 `pi --version` 看）；更舊的版本沒有 MCP 指令。用 `pi update self` 更新。")},
}


# The programs a remote MCP server can be put into (remote_mcp.py): Claude Code and Codex through their `mcp` commands, Cursor
# through ~/.cursor/mcp.json (looked up 2026-11 on the service's own install page; `cursor-agent mcp list` could not be run).
REMOTE_MODES = {"claude": "auto", "codex": "auto", "cursor": "auto"}


class ForeignEntry(ValueError):
    """A server name that is not ShellBot's own. Nothing was run."""
    code = "cli_foreign_entry"


def own(name: str) -> str:
    """`name` when it is ShellBot's own entry, else ForeignEntry."""
    n = str(name or "")
    if not re.fullmatch(re.escape(OWN_PREFIX) + r"[a-z0-9][a-z0-9_-]{0,40}", n):
        raise ForeignEntry(n)
    return n


def default_runner(argv, timeout=TIMEOUT_S, env=None) -> Result:
    """Start a program, wait, give back its exit code and output. Refuses under test: a test that reaches
    here would change a real AI program's settings."""
    import sf_config
    if sf_config._running_tests():
        raise RuntimeError("a test must pass its own runner")
    try:
        r = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout, env=env)
        return Result(r.returncode, ((r.stdout or "") + (r.stderr or "")).lower())
    except subprocess.TimeoutExpired:
        return Result(-2, "")
    except OSError:
        return Result(-1, "")


def default_finder(cli: str):
    import usage_probe
    return usage_probe.provider_binary_path(cli)


def _env_args(cli: str, env: dict) -> list:
    flag = "--env" if cli in ("codex", "pi") else "-e"
    out = []
    for k, v in env.items():
        out += [flag, f"{k}={v}"]
    return out


def _argv(cli: str, op: str, binary: str, name: str, command=None, env=None) -> list:
    """The argument list for `op` (add | remove | get | list) on one program. `command` is the server's
    program and arguments; `env` its environment (values may be secrets: never log this list unmasked)."""
    env = env or {}
    if cli == "claude":
        return {"add": [binary, "mcp", "add", *_env_args(cli, env), "--transport", "stdio", "--scope", "user", name, "--", *(command or [])],
                "remove": [binary, "mcp", "remove", name, "--scope", "user"],
                "get": [binary, "mcp", "get", name]}[op]
    if cli == "codex":
        return {"add": [binary, "mcp", "add", name, *_env_args(cli, env), "--", *(command or [])],
                "remove": [binary, "mcp", "remove", name],
                "get": [binary, "mcp", "get", name]}[op]
    if cli == "agy":
        return {"add": [binary, "mcp", "add", *_env_args(cli, env), name, "--", *(command or [])],
                "remove": [binary, "mcp", "remove", name],
                "list": [binary, "mcp", "list"]}[op]
    if cli == "grok":
        return {"add": [binary, "mcp", "add", *_env_args(cli, env), "--scope", "user", name, "--", *(command or [])],
                "remove": [binary, "mcp", "remove", name, "--scope", "user"],
                "list": [binary, "mcp", "list"]}[op]
    if cli == "pi":          # 1.x only; a look-up reads mcp.json (`pi mcp list` starts every server)
        return {"add": [binary, "mcp", "add", name, *_env_args(cli, env), "--", *(command or [])],
                "remove": [binary, "mcp", "remove", name]}[op]
    raise KeyError(cli)


def _lookup_op(cli: str) -> str:
    return "get" if cli in ("claude", "codex") else "list"


def _has_name(out: str, name: str) -> bool:
    return bool(re.search(r"(?<![\w-])" + re.escape(name.lower()) + r"(?![\w-])", out or ""))


def gateway_paths() -> dict:
    """The absolute paths a description's `{python}` and `{gateway}` stand for: this install's own interpreter (the
    venv's, as the app runs under it; `python.exe` beside a `pythonw.exe`) and its `shellbot_mcp.py`. An AI program
    is started from anywhere, so the server entry must not depend on the PATH or the working folder."""
    py = os.path.abspath(sys.executable or "python3")
    if os.path.basename(py).lower() == "pythonw.exe":
        py = os.path.join(os.path.dirname(py), "python.exe")
    elif not os.path.basename(py).lower().startswith("python"):
        # The macOS app runs its venv's interpreter under the name ShellFrame (the name the system shows for its
        # permissions); every AI starting the gateway under that name would look like another app.
        for name in ("python3", "python"):
            cand = os.path.join(os.path.dirname(py), name)
            if os.path.exists(cand):
                py = cand
                break
    return {"python": py, "gateway": str(Path(__file__).resolve().parent.parent / "shellbot_mcp.py")}


def server_command(mcp: dict, win: bool = False, paths: dict = None) -> list:
    """The program and arguments an AI program starts for the server. `{python}` and `{gateway}` in it are the
    install's absolute paths (`gateway_paths`, or the `paths` handed in)."""
    cmd = list(mcp["win_command"]) if win and mcp.get("win_command") else [mcp["command"], *mcp.get("args", [])]
    if any("{python}" in w or "{gateway}" in w for w in cmd):
        p = paths or gateway_paths()
        cmd = [w.replace("{python}", p["python"]).replace("{gateway}", p["gateway"]) for w in cmd]
    return cmd


def profile_dirs(cli: str) -> list:
    """The account folders ShellBot keeps for a CLI (`account-profiles/<cli>/*` in its config folder), sorted."""
    if cli not in ("claude", "codex"):
        return []
    try:
        import sf_config
        base = sf_config.config_dir() / "account-profiles" / cli
        return sorted(str(p) for p in base.iterdir() if p.is_dir())
    except OSError:
        return []


_HOME_ENV = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}


def mode_for(cli: str, kind: str) -> str:
    """How a route of this kind reaches this AI program: connector | auto | manual | unsupported."""
    spec = SUPPORT.get(cli)
    if not spec:
        return "unsupported"
    if kind == "remote_mcp":
        return REMOTE_MODES.get(cli, "unsupported")
    if kind == "claude_connector":
        return "connector" if spec["connector"] else "unsupported"
    return spec["mcp"]


class Clis:
    """The AI programs on this computer, reached through `runner(argv, timeout, env) -> Result` and
    `finder(cli) -> path | None` (both replaceable), with `env` as the child environment (a dict, or a
    function `env(cli) -> dict` so each program runs with its own account folder). `files(cli) -> Path` (replaceable)
    says where OpenCode's `opencode.json` and Pi's `mcp.json` are; `clock` times the version memory."""

    def __init__(self, runner=None, finder=None, env=None, win: bool = False, timeout: float = TIMEOUT_S,
                 profiles=None, paths: dict = None, files=None, clock=time.monotonic):
        self.runner = runner or default_runner
        self.finder = finder or default_finder
        self.env = env
        self.win = win
        self.timeout = timeout
        self.profiles = profiles or profile_dirs        # profiles(cli) -> the account folders of that CLI (replaceable)
        self.paths = paths                              # what `{python}` / `{gateway}` stand for; None: this install's
        self.files = files or cli_files.default_path
        self.clock = clock
        self._versions = {}                             # cli -> (when, version | None): `pi --version` is not run on every page view

    def installed(self, cli: str) -> bool:
        return bool(self.finder(cli))

    def table(self, kind: str = "local_mcp") -> list:
        """One row per AI program: {"cli", "label", "installed", "mode", "where", "note"}; `mode` is how a
        route of `kind` reaches it. What ShellBot cannot do is listed as it is."""
        return [{"cli": c, "label": SUPPORT[c]["label"], "installed": self.installed(c), "mode": mode_for(c, kind),
                 "where": SUPPORT[c]["where"], "note": SUPPORT[c]["note"]} for c in CLI_IDS]

    def _gate(self, cli: str, server: str, kind: str = "local_mcp", fresh: bool = False):
        """None when ShellBot can act on this program, else the result that says why. `fresh`: read the version again
        (an add is the person's own action, usually right after updating the program)."""
        own(server)
        mode = mode_for(cli, kind)
        if mode in ("manual", "unsupported"):
            return {"state": mode, "cli": cli, "server": server}
        if not self.finder(cli):
            return {"state": "missing", "cli": cli, "server": server}
        old = self.too_old(cli, fresh)
        if old:
            return {**old, "server": server}
        return None

    def too_old(self, cli: str, fresh: bool = False):
        """{"state": "outdated", "cli", "version": "0.74.2" | "" (not readable), "minimum": "1.0"} when this installed
        program is older than the commands ShellBot runs need, else None. Digits only: nothing the program printed."""
        need = MIN_VERSION.get(cli)
        if not need or not self.finder(cli):
            return None
        hit = self._versions.get(cli)
        now = self.clock()
        if fresh or not hit or now - hit[0] >= VERSION_TTL_S:
            hit = (now, self.version(cli))
            self._versions[cli] = hit
        v = hit[1]
        if v is not None and tuple(v[:2]) >= need:
            return None
        return {"state": "outdated", "cli": cli, "version": ".".join(str(x) for x in v) if v else "", "minimum": ".".join(str(x) for x in need)}

    def _run(self, argv, cli=None, home=None):
        """Run a program. `home` (None: the account folder a new tab would use) is "" for the CLI's default folder
        (`~/.claude`, `~/.codex`) or the path of one account folder."""
        env = self.env(cli) if callable(self.env) else self.env       # a program's own account folder: env(cli) -> dict
        if home is not None and cli in _HOME_ENV:
            env = dict(env if env is not None else os.environ)
            env.pop(_HOME_ENV[cli], None)
            if home:
                env[_HOME_ENV[cli]] = home
        return self.runner(argv, self.timeout, env)

    def _file_op(self, cli: str, server: str, fn, unreadable: str = "failed") -> dict:
        """Run `fn(path)` on the program's settings file. A file that is not plain JSON is `unreadable` (a look-up cannot
        tell, so it says "unknown"; a change is "failed", with the code that says why) and is left as it was; a file that
        cannot be written is "failed" too. What the file holds is never returned."""
        out = {"cli": cli, "server": server, "homes": 1}
        try:
            return {"state": fn(self.files(cli)), **out}
        except cli_files.NotPlainJson as e:
            return {"state": unreadable, "code": e.code, **out}
        except OSError:
            return {"state": unreadable, "code": "cli_file_write_failed", **out}

    def homes(self, cli: str) -> list:
        """Every account folder an entry should be in for a CLI: its default one ("") and each account folder ShellBot
        keeps. A CLI with one settings place has just [""]; there `_run` leaves the environment as it is."""
        if cli not in _HOME_ENV:
            return [None]
        return ["", *[h for h in self.profiles(cli) if h]]

    def version(self, cli: str):
        """(major, minor, patch) from `<cli> --version`, or None when it does not say."""
        binary = self.finder(cli)
        if not binary:
            return None
        r = self._run([binary, "--version"], cli)
        m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", r.out or "") if r.rc == 0 else None
        return tuple(int(x or 0) for x in m.groups()) if m else None

    def remove(self, cli: str, server: str, all_homes: bool = False) -> dict:
        """{"state": "removed" | "absent" | "missing" | "manual" | "unsupported" | "outdated" | "failed"}. With `all_homes`, from
        every account folder of the CLI (default one and each profile)."""
        why = self._gate(cli, server)
        if why:
            return why
        if cli == "opencode":
            return self._file_op(cli, server, lambda path: cli_files.opencode_drop(path, server))
        states = []
        for home in (self.homes(cli) if all_homes else [None]):
            r = self._run(_argv(cli, "remove", self.finder(cli), server), cli, home)
            states.append("removed" if r.rc == 0 else "absent" if r.rc > 0 else "failed")
        state = "failed" if "failed" in states else "removed" if "removed" in states else "absent"
        return {"state": state, "cli": cli, "server": server, "homes": len(states)}

    def add(self, cli: str, mcp: dict, extra_env: dict = None, all_homes: bool = False) -> dict:
        """Put ShellBot's server into one program: remove ours, add ours. `extra_env` holds the values that
        come from the key store (a secret lands in that program's own settings: its allowed place).
        {"state": "added" | "replaced" | "missing" | "manual" | "unsupported" | "outdated" | "failed", "shown": <masked command>}
        (`outdated`: the program is older than its add command needs, nothing was run; `failed` may carry a `code`)
        With `all_homes`, into every account folder of the CLI (its default one and each profile); one that fails
        makes the whole answer `failed` (running it again is safe), `homes` says how many were done."""
        server = mcp["server"]
        why = self._gate(cli, server, fresh=True)
        if why:
            return why
        binary = self.finder(cli)
        env = {**(mcp.get("env") or {}), **(extra_env or {})}
        if cli == "opencode":
            command = server_command(mcp, self.win, self.paths)
            shown = secrets.mask(f"opencode.json mcp.{server}: " + " ".join([*command, *(f"{k}={v}" for k, v in env.items())]), known=(extra_env or {}).values())
            return {**self._file_op(cli, server, lambda path: cli_files.opencode_put(path, server, command, env)), "shown": shown}
        argv = _argv(cli, "add", binary, server, server_command(mcp, self.win, self.paths), env)
        shown = secrets.mask(" ".join(argv), known=(extra_env or {}).values())
        states = []
        for home in (self.homes(cli) if all_homes else [None]):
            gone = self._run(_argv(cli, "remove", binary, server), cli, home)
            r = self._run(argv, cli, home)
            states.append("failed" if r.rc != 0 else "replaced" if gone.rc == 0 else "added")
        state = "failed" if "failed" in states else "replaced" if all(x == "replaced" for x in states) else "added"
        return {"state": state, "cli": cli, "server": server, "shown": shown, "homes": len(states)}

    def check(self, cli: str, server: str, all_homes: bool = False) -> dict:
        """{"state": "present" | "absent" | "unknown" | "missing" | "manual" | "unsupported" | "outdated"}. `unknown`
        when the program did not answer in time (some start the server to answer), or its settings file cannot be read
        (OpenCode, Pi: looked up by reading it): not the same as absent.
        With `all_homes`: present only when it is in every account folder; absent when it is missing from any."""
        why = self._gate(cli, server)
        if why:
            return why
        if cli in FILE_CLIS:
            has = cli_files.opencode_has if cli == "opencode" else cli_files.pi_has
            return self._file_op(cli, server, lambda path: has(path, server), unreadable="unknown")
        op = _lookup_op(cli)
        states = []
        for home in (self.homes(cli) if all_homes else [None]):
            r = self._run(_argv(cli, op, self.finder(cli), server), cli, home)
            if r.rc == -2:
                states.append("unknown")
                continue
            present = (r.rc == 0) if op == "get" else (r.rc == 0 and _has_name(r.out, server))
            states.append("present" if present else "absent")
        state = "absent" if "absent" in states else "unknown" if "unknown" in states else "present"
        return {"state": state, "cli": cli, "server": server}

    def manual_entry(self, cli: str, mcp: dict) -> dict:
        """What a person enters by hand for a program ShellBot cannot set up: the program, its arguments
        and the environment names. Values that come from the key store are never shown, only their names."""
        secret_names = sorted((mcp.get("env_from_secret") or {}))
        return {"cli": cli, "where": SUPPORT[cli]["where"], "note": SUPPORT[cli]["note"], "server": mcp["server"],
                "command": server_command(mcp, self.win, self.paths),
                "env": {k: v for k, v in (mcp.get("env") or {}).items()}, "env_secret_names": secret_names}


def find_binary(name: str, env: dict = None):
    """The path of a program as a tab would find it: on PATH, else in the usual install folders (the app is
    started from the desktop and may have been handed a short PATH). None when not found."""
    import shutil
    import usage_probe
    found = shutil.which(name, path=(env or {}).get("PATH") or None)
    if found:
        return found
    for d in usage_probe.COMMON_BIN_DIRS:
        found = shutil.which(name, path=d)
        if found:
            return found
    return None
