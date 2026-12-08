#!/usr/bin/env python3
"""No test, script or helper can run tmux kill-server / kill-session / new-session without -L/-S.

Reported (2026-12-08): a probe ran `subprocess.run(["tmux", "kill-server"])` from inside a tab.
The tab's $TMUX named the server holding every tab, tmux prefers it to TMUX_TMPDIR when no -L/-S
is given, and every tab closed. A test or probe must name its own server: `tmux -L <unique name>`
(or -S in a temp folder). This scan finds the calls that do not:
  - Python (AST): a list, tuple or call that names tmux (the string "tmux", a variable or helper
    called *tmux*) and one of the three commands, with no "-L"/"-S" element; and a string
    such as "tmux kill-server" (docstrings and comments are prose, not commands)
  - shell, PowerShell, batch, JavaScript and anything in scripts/, bin/ or tools/: a line
    with tmux and one of the commands before any ; | & and no -L/-S between them
Every .py file in the repo is scanned, app code included: the app's own legitimate calls are in
ALLOWED below, each with its reason, and an entry that no longer matches anything fails too.
Static (no tmux, no imports of the app): runs in well under a second. Fails with file:line.

Run: .venv/bin/python tests_tmux_safety.py
"""
import ast
import re
import sys
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMMANDS = ("kill-server", "kill-session", "new-session")

# (file, command) -> why it may run without -L/-S. "*" = every command in COMMANDS.
ALLOWED = {
    ("main.py", "new-session"):
        "the app opens each tab as a session on the tabs' own server (that is the server's purpose); "
        "in test mode tmux_guard has already pointed the environment at a private server",
    ("main.py", "kill-session"):
        "closing a tab ends that tab's own sf_ session on the tabs' server",
    ("tcc_check.py", "new-session"):
        "`sfctl permissions --check` runs a short probe session on the tabs' server (how macOS judges "
        "the tabs); its tests pass socket=, which becomes -L",
    ("tcc_check.py", "kill-session"):
        "ends that probe session (same socket= as above)",
    ("sfctl.py", "kill-server"):
        "printed advice for the person (`tmux kill-server` closes every tab), never run",
    ("tests_tmux_guard.py", "*"):
        "deliberate calls that the runtime guard must refuse, aimed at a decoy server the test "
        "started itself (a failing guard could only stop the decoy)",
    ("tests_tmux_safety.py", "*"):
        "this scanner's own samples of what it must catch",
    ("tests_tmux_disconnected.py", "*"):
        "its `tmux()` helper runs a wrapper script that always adds -L with this test's own label "
        "(the wrapper is also first on PATH, so a bare tmux in the code under test reaches that server)",
}

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "web", "qa-shots", "ShellFrame.app"}
OTHER_SUFFIXES = {".sh", ".ps1", ".bat", ".cmd", ".js", ".mjs", ".c", ".command", ""}
ALWAYS_DIRS = ("scripts", "bin", "tools")

_TMUX_WORD = r"(?<![\w.-])tmux(?:\.exe)?(?![\w-])"
_CMD = "|".join(re.escape(c) for c in COMMANDS)
STRING_RE = re.compile(_TMUX_WORD + r"(?P<mid>[^;|&\n]*?)(?<![\w-])(?P<cmd>" + _CMD + r")(?![\w-])")
SOCKET_RE = re.compile(r"""(?:^|[\s"'`\[,(])-[LS]""")
# In a Python string, tmux counts as a command where one starts: at the start, after a shell
# separator, `$(`, a backtick, or a word like exec/env/sudo; optionally as a path (/usr/bin/tmux).
# "沒有攔到 tmux new-session" in an assert message is prose.
CMD_START_RE = re.compile(r"""(?:^|[;&|`(\n]|\$\(|\b(?:then|do|else|exec|env|sudo|nohup|xargs|command)\b)\s*['"]?[\w./~-]*$""")


def _is_socket_flag(s):
    return isinstance(s, str) and (s in ("-L", "-S") or (s[:2] in ("-L", "-S") and len(s) > 2 and " " not in s))


def _names_tmux(node):
    """A node that is tmux itself: "tmux", "/opt/homebrew/bin/tmux", a name or call like
    `tmux`, `_tmux_bin()`, `self._tmux`."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.rsplit("/", 1)[-1] in ("tmux", "tmux.exe")
    if isinstance(node, ast.Call):
        if any(_names_tmux(a) for a in node.args if isinstance(a, ast.Constant)):
            return True                              # shutil.which("tmux")
        node = node.func
    if isinstance(node, ast.Name):
        return "tmux" in node.id.lower()
    if isinstance(node, ast.Attribute):
        return "tmux" in node.attr.lower()
    if isinstance(node, ast.BoolOp):                 # shutil.which("tmux") or "tmux"
        return any(_names_tmux(v) for v in node.values)
    return False


def _strs(nodes):
    """String constants among the nodes, looking inside *starred and conditional parts."""
    out = []
    for n in nodes:
        for sub in ast.walk(n):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                out.append(sub.value)
    return out


def _docstring_ids(tree):
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                ids.add(id(body[0].value))
    return ids


def scan_python(src, name="<src>"):
    """[(line, command, text)] for tmux calls without -L/-S in Python source."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")              # other files' invalid escapes
            tree = ast.parse(src)
    except SyntaxError:
        return []
    hits, docs = [], _docstring_ids(tree)
    for node in ast.walk(tree):
        elems = None
        if isinstance(node, (ast.List, ast.Tuple)):
            elems = list(node.elts)
            is_tmux = any(_names_tmux(e) for e in elems if not isinstance(e, ast.Starred))
        elif isinstance(node, ast.Call):
            elems = list(node.args)
            is_tmux = _names_tmux(node.func) and not isinstance(node.func, ast.Constant)
        if elems is not None and is_tmux:
            direct = [e.value for e in elems if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            cmds = [c for c in COMMANDS if c in direct]
            if cmds and not any(_is_socket_flag(s) for s in _strs(elems)):
                for c in cmds:
                    hits.append((node.lineno, c, ast.get_source_segment(src, node) or ""))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            for m in STRING_RE.finditer(node.value):
                if not SOCKET_RE.search(m.group("mid")) and CMD_START_RE.search(node.value[:m.start()]):
                    hits.append((node.lineno, m.group("cmd"), m.group(0)))
    return hits


def scan_text(src):
    """[(line, command, text)] for other files: one line at a time, comments skipped."""
    hits = []
    for i, line in enumerate(src.splitlines(), 1):
        s = line.strip()
        if s.startswith(("#", "//", "REM ", "rem ", "::", "*", "/*")):
            continue
        for m in STRING_RE.finditer(line):
            if not SOCKET_RE.search(m.group("mid")):
                hits.append((i, m.group("cmd"), s))
    return hits


def files():
    for p in sorted(HERE.rglob("*")):
        rel = p.relative_to(HERE)
        if not p.is_file() or any(part in SKIP_DIRS for part in rel.parts[:-1]):
            continue
        in_always = rel.parts[0] in ALWAYS_DIRS and len(rel.parts) > 1
        if p.suffix == ".py" or in_always or (p.suffix in OTHER_SUFFIXES and p.suffix):
            yield p, rel.as_posix()


def scan_repo():
    found = []
    for p, rel in files():
        try:
            src = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for line, cmd, text in (scan_python(src, rel) if p.suffix == ".py" else scan_text(src)):
            found.append((rel, line, cmd, text))
    return found


passed = failed = 0


SESSION_TARGET_CMDS = {"has-session", "kill-session", "attach-session", "show-environment", "set-environment",
                       "rename-session", "switch-client"}


def bare_session_targets(src, name="<src>"):
    """`-t <name>` of a session-target tmux command that is not `=<name>`. A bare name also matches the first
    session whose name STARTS with it (tmux's target-session rules), so `has-session -t sf_s2` finds sf_s25
    when sf_s2 is gone, and `kill-session -t sf_s2` closes it. Returns [(line, command, target source)]."""
    out = []
    for n in ast.walk(ast.parse(src, name)):
        seqs = ([n.elts] if isinstance(n, (ast.List, ast.Tuple)) else []) + ([n.args] if isinstance(n, ast.Call) else [])
        for el in seqs:
            for i, e in enumerate(el):
                if not (isinstance(e, ast.Constant) and e.value in SESSION_TARGET_CMDS):
                    continue
                for j in range(i + 1, len(el) - 1):
                    if isinstance(el[j], ast.Constant) and el[j].value == "-t":
                        t = el[j + 1]
                        exact = ((isinstance(t, ast.Constant) and str(t.value).startswith("="))
                                 or (isinstance(t, ast.JoinedStr) and t.values and isinstance(t.values[0], ast.Constant)
                                     and str(t.values[0].value).startswith("=")))
                        if not exact:
                            out.append((e.lineno, e.value, ast.unparse(t)))
                        break
    return out


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  ok   {name}")
    else:
        failed += 1
        print(f"  FAIL {name}" + (f"\n       {detail}" if detail else ""))


if __name__ == "__main__":
    print("the scanner catches")
    bad_py = {
        "the incident's list": 'subprocess.run(["tmux", "kill-server"])',
        "a path to tmux": 'subprocess.run(["/opt/homebrew/bin/tmux", "kill-session", "-t", "x"])',
        "a tmux variable": 'subprocess.run([tmux, "new-session", "-d"])',
        "a helper's result": 'subprocess.run([_tmux_bin(), "kill-server"], env=env)',
        "a list over lines": 'subprocess.run([\n    "tmux",\n    "kill-server",\n])',
        "a string": 'os.system("tmux kill-server")',
        "a shell string": 'subprocess.run("cd /tmp && tmux -u new-session -d", shell=True)',
        "an f-string": 'subprocess.run(f"tmux kill-session -t {name}", shell=True)',
        "sh -c": 'subprocess.run(["sh", "-c", "sleep 1; /usr/bin/tmux kill-server"])',
        "advice in backticks": 'print("run `tmux kill-server` to restart")',
        "a tmux helper call": '_tmux("kill-session", "-t", name)',
    }
    for name, src in bad_py.items():
        check(f"Python: {name}", bool(scan_python(src)), src)
    bad_text = {
        "shell": "tmux kill-server",
        "shell with flags": "  tmux -u kill-session -t sf_s1 || true",
        "JavaScript list": "spawnSync('tmux', ['kill-server'])",
        "PowerShell": "& tmux new-session -d -s x",
    }
    for name, src in bad_text.items():
        check(f"text: {name}", bool(scan_text(src)), src)

    print("the scanner lets through")
    ok_py = {
        "-L": 'subprocess.run(["tmux", "-L", sock, "kill-server"])',
        "-S": 'subprocess.run([tmux, "-S", path, "new-session", "-d"])',
        "-Lname": 'subprocess.run(["tmux", "-Lmine", "kill-server"])',
        "a conditional -L": 'subprocess.run(["tmux", *(["-L", s] if s else []), "kill-session"])',
        "a string with -L": 'os.system("tmux -L t kill-server")',
        "read-only": 'subprocess.run(["tmux", "list-sessions"])',
        "not tmux": 'subprocess.run(["cursor-agent", "--new-session-id", sid])',
        "a docstring": 'def f():\n    """`tmux new-session` spawns the pane."""\n',
        "a comment": '# tmux kill-server closes every tab\nx = 1\n',
        "prose in a message": 'assert seen, "沒有攔到 tmux new-session"',
        "another command after a separator": 'os.system("tmux ls; echo kill-server")',
    }
    for name, src in ok_py.items():
        check(f"Python: {name}", not scan_python(src), str(scan_python(src)))
    ok_text = {
        "shell -L": "tmux -L tmuxtests kill-server",
        "shell -S": 'tmux -S "$sock" new-session -d',
        "a comment": "# never run tmux kill-server without -L",
        "a word that is not tmux": "tmux_sessions kill-server",
    }
    for name, src in ok_text.items():
        check(f"text: {name}", not scan_text(src), str(scan_text(src)))

    print("the repository")
    found = scan_repo()
    scanned = {rel for _, rel in files()}
    check("tests, scripts and helpers are in the scan",
          {"tests_tcc_check.py", "run_tests.sh", "scripts/release.sh", "main.py"} <= scanned
          and any(r.startswith("bin/") for r in scanned))
    bad = [(f, ln, c, t) for f, ln, c, t in found
           if (f, c) not in ALLOWED and (f, "*") not in ALLOWED]
    check("no tmux kill-server / kill-session / new-session without -L/-S outside the allow-list",
          not bad, "\n       ".join(f"{f}:{ln}: {c}: {t.strip()[:120]}" for f, ln, c, t in bad)
          + "\n       use `tmux -L <unique name> ...` (or -S in a temp folder); see DEVELOPMENT.md")
    stale = [k for k in ALLOWED
             if not any(f == k[0] and (k[1] == "*" or c == k[1]) for f, _, c, _ in found)]
    check("every allow-list entry still matches a call (remove the ones that do not)", not stale, str(stale))

    print("session targets are exact (-t =name)")
    check("a bare -t name is caught", bare_session_targets('subprocess.run(["tmux", "has-session", "-t", name])')
          == [(1, "has-session", "name")])
    check("-t f\"={name}\" passes", not bare_session_targets('subprocess.run(["tmux", "kill-session", "-t", f"={name}"])'))
    check("a call's arguments are scanned too", bare_session_targets('_tmux_quiet("set-environment", "-t", n, "K", "v")')
          == [(1, "set-environment", "n")])
    bare = []
    for path, rel in files():
        if path.suffix == ".py" and not path.name.startswith("tests_"):
            try:
                src = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            bare += [f"{rel}:{ln}: {c} -t {t}" for ln, c, t in bare_session_targets(src, rel)]
    check("every session-target tmux call in the app uses -t =name (a bare name also matches a longer one)",
          not bare, "\n       ".join(bare))

    print(f"\n{passed} passed, {failed} failed")
    if failed:
        sys.exit(1)
    print("ALL PASS")
