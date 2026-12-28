#!/usr/bin/env python3
"""bin/sf-codex runs the newest Codex it finds, not the first one, and tells it that it came from npm.

A Mac can hold several Codex installs (one per nvm Node, npm's global root, Homebrew). Codex's
"Update now" writes to one of them; a launcher that ran the first one found started the old copy
again, so the update prompt came back on every start. And started without the variables npm's own
codex command sets (CODEX_MANAGED_BY_NPM, CODEX_MANAGED_PACKAGE_ROOT), a copy under /opt/homebrew
took itself for a Homebrew install: "Update now" ran brew and the npm copy never changed. Each case builds fake installs in a temp
folder (fake HOME, a fake npm on PATH, SF_CODEX_SYSTEM_ROOTS for the Homebrew and /usr/local
roots) and runs a copy of the launcher, so no real install is read.

Run: .venv/bin/python tests_sf_codex_launcher.py
"""
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAUNCHER = HERE / "bin" / "sf-codex"
VENDOR = "@openai/codex/node_modules/@openai/codex-darwin-arm64/vendor/aarch64-apple-darwin/bin/codex"

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}")
        for line in str(detail).splitlines()[:12]:
            print(f"         {line}")


def fake_codex(path: Path, version, label, first_line="#!/bin/sh"):
    """An executable that answers --version (or fails it when version is None) and otherwise
    prints which copy ran and the arguments it got, one per line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    answer = f'echo "codex-cli {version}"; exit 0' if version else "exit 1"
    path.write_text(f"""{first_line}
if [ "$1" = "--version" ]; then {answer}; fi
echo "RAN {label}"
for a in "$@"; do echo "ARG $a"; done
echo "ENV npm=${{CODEX_MANAGED_BY_NPM:-}} root=${{CODEX_MANAGED_PACKAGE_ROOT:-}} bun=${{CODEX_MANAGED_BY_BUN:-}} launched=${{SF_CODEX_LAUNCHED:-}}"
""")
    path.chmod(0o755)


NATIVE_SRC = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(int argc, char **argv) {
  if (argc > 1 && strcmp(argv[1], "--version") == 0) { puts("codex-cli " VERSION); return 0; }
  puts("RAN " LABEL);
  for (int i = 1; i < argc; i++) printf("ARG %s\n", argv[i]);
  const char *n = getenv("CODEX_MANAGED_BY_NPM"), *r = getenv("CODEX_MANAGED_PACKAGE_ROOT"),
             *b = getenv("CODEX_MANAGED_BY_BUN");
  printf("ENV npm=%s root=%s bun=%s\n", n ? n : "", r ? r : "", b ? b : "");
  return 0;
}
"""


def native_codex(path: Path, version, label) -> bool:
    """A real Mach-O executable that behaves like fake_codex (a script would now be left out
    on PATH). False when there is no C compiler here."""
    cc = shutil.which("cc")
    if not cc:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    src = path.parent / "native_codex.c"
    src.write_text(NATIVE_SRC)
    p = subprocess.run([cc, "-O0", f'-DVERSION="{version}"', f'-DLABEL="{label}"', "-o", str(path), str(src)],
                       capture_output=True, text=True, timeout=120)
    src.unlink(missing_ok=True)
    return p.returncode == 0 and path.exists()


class Box:
    """A fake machine: HOME with nvm Nodes, npm's global root, two system roots, a PATH folder."""

    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="sfcodex-"))
        self.home = self.root / "home"
        self.npm_root = self.root / "npm-global" / "lib" / "node_modules"
        self.sys_a = self.root / "homebrew" / "lib" / "node_modules"
        self.sys_b = self.root / "usr-local" / "lib" / "node_modules"
        self.path_dir = self.root / "pathbin"
        self.app = self.root / "app"
        for d in (self.home, self.npm_root, self.sys_a, self.sys_b, self.path_dir, self.app / "bin"):
            d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(LAUNCHER, self.app / "bin" / "sf-codex")
        npm = self.path_dir / "npm"
        npm.write_text(f'#!/bin/sh\n[ "$1 $2" = "root -g" ] && echo "{self.npm_root}"\n')
        npm.chmod(0o755)

    def nvm(self, node, version, label=None):
        fake_codex(self.home / ".nvm" / "versions" / "node" / node / "lib" / "node_modules" / VENDOR,
                   version, label or f"nvm-{node}")

    def npm(self, version, label="npm-root"):
        fake_codex(self.npm_root / VENDOR, version, label)

    def system(self, which, version, label=None):
        fake_codex((self.sys_a if which == "a" else self.sys_b) / VENDOR, version, label or f"sys-{which}")

    def on_path(self, version, label, first_line="#!/bin/sh"):
        fake_codex(self.path_dir / "codex", version, label, first_line)

    def native_on_path(self, version, label) -> bool:
        return native_codex(self.path_dir / "codex", version, label)

    def wrapper_on_path(self):
        """A shell `codex` on PATH that calls this launcher, as someone might write one; every call
        is counted in a file, and it gives up after 10 so a loop ends instead of hanging."""
        counter = self.root / "wrapper-calls"
        w = self.path_dir / "codex"
        w.write_text(f"""#!/bin/bash
n=$(cat "{counter}" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "{counter}"
[ "$n" -gt 10 ] && exit 9
exec "{self.app / 'bin' / 'sf-codex'}" "$@"
""")
        w.chmod(0o755)
        return counter

    def run(self, *args, extra_env=None, tty=False):
        env = {
            "HOME": str(self.home),
            "PATH": f"{self.path_dir}:/usr/bin:/bin",
            "SF_CODEX_SYSTEM_ROOTS": f"{self.sys_a} {self.sys_b}",
            "SPARK_API_KEY": "unused-in-tests",
            "SF_CODEX_LOG": str(self.root / "debug.log"),
            "SF_CODEX_STALE_AGE": "0",          # the stand-in leftovers are made a moment ago
            **(extra_env or {}),
        }
        argv = [str(self.app / "bin" / "sf-codex"), *args]
        if tty:                                  # as in a tab: stdin, stdout and stderr a terminal
            argv = ["/usr/bin/script", "-q", "/dev/null", *argv]
        p = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=30)
        return p.returncode, p.stdout, p.stderr

    def ran(self, *args, extra_env=None):
        code, out, err = self.run(*args, extra_env=extra_env)
        lines = out.splitlines()
        label = next((l[4:] for l in lines if l.startswith("RAN ")), None)
        return label, [l[4:] for l in lines if l.startswith("ARG ")], code, out + err

    def env_seen(self, extra_env=None):
        """What the copy that ran saw: {'npm': ..., 'root': ..., 'bun': ...}."""
        _, out, _ = self.run("--search", extra_env=extra_env)
        line = next((l[4:] for l in out.splitlines() if l.startswith("ENV ")), "")
        return dict(part.split("=", 1) for part in line.split(" ") if "=" in part), out

    def log(self):
        f = self.root / "debug.log"
        return f.read_text() if f.exists() else ""

    def close(self):
        for d, _, _ in os.walk(self.root):     # folders a case made read-only, so they can go
            try:
                os.chmod(d, 0o755)
            except OSError:
                pass
        shutil.rmtree(self.root, ignore_errors=True)


def case(name, build, expect_label, args=("--search",), expect_args=None):
    box = Box()
    try:
        build(box)
        label, got_args, code, out = box.ran(*args)
        check(name, label == expect_label and code == 0
              and got_args == list(expect_args if expect_args is not None else args),
              f"ran={label!r} args={got_args!r} exit={code}\n{out}")
    finally:
        box.close()


def main():
    if platform.system() != "Darwin":
        print("SKIP  tests_sf_codex_launcher.py: the launcher only looks for installs on macOS")
        return 0
    if not LAUNCHER.exists():
        check("bin/sf-codex exists", False, LAUNCHER)
        return 1

    print("the newest install runs, not the first one found")
    case("an update in npm's root beats an older nvm copy found first",
         lambda b: (b.nvm("v22.22.2", "0.171.0"), b.npm("0.175.0")), "npm-root")
    case("versions compare as numbers: 0.171.0 is newer than 0.9.0",
         lambda b: (b.nvm("v20.0.0", "0.9.0"), b.nvm("v22.0.0", "0.171.0")), "nvm-v22.0.0")
    case("a system root (Homebrew, /usr/local) with the newest copy wins",
         lambda b: (b.nvm("v22.0.0", "0.171.0"), b.npm("0.175.0"), b.system("b", "0.179.0")), "sys-b")
    case("a longer version beats its prefix: 0.175.0.1 over 0.175.0",
         lambda b: (b.nvm("v22.0.0", "0.175.0"), b.npm("0.175.0.1")), "npm-root")

    print("ties and copies that do not answer")
    case("on a tie the first one found runs (nvm before npm's root)",
         lambda b: (b.nvm("v22.0.0", "0.175.0"), b.npm("0.175.0")), "nvm-v22.0.0")
    case("a copy that fails --version loses to one that answers",
         lambda b: (b.nvm("v22.0.0", None, "broken"), b.npm("0.142.1")), "npm-root")
    case("when no copy answers --version, the first one found still runs",
         lambda b: (b.nvm("v22.0.0", None, "broken-a"), b.npm(None, "broken-b")), "broken-a")

    print("codex on PATH")
    have_cc = bool(shutil.which("cc"))
    if have_cc:
        case("a native codex on PATH (a real executable) counts, and wins when newest",
             lambda b: (b.npm("0.171.0"), b.native_on_path("0.179.0", "path-native")), "path-native")
    else:
        print("  SKIP  a native codex on PATH counts (no C compiler to build one)")
    case("a shell script on PATH is left out even when it reports a newer version",
         lambda b: (b.npm("0.171.0"), b.on_path("0.179.0", "shell-script")), "npm-root")
    box = Box()
    try:
        box.npm("0.171.0")
        counter = box.wrapper_on_path()
        label, _, code, out = box.ran("--search")
        check("a shell `codex` on PATH that calls sf-codex is never run, so it cannot call the launcher back",
              label == "npm-root" and code == 0 and not counter.exists(),
              f"ran={label!r} exit={code} wrapper calls={counter.read_text().strip() if counter.exists() else 0}\n{out}")
    finally:
        box.close()
    case("the Node wrapper on PATH is left out even when it reports a newer version",
         lambda b: (b.npm("0.171.0"), b.on_path("0.179.0", "node-wrapper", "#!/usr/bin/env node")),
         "npm-root")
    case("with no packaged copy at all, codex on PATH runs as before",
         lambda b: b.on_path("0.179.0", "fallback", "#!/bin/sh\n# the node wrapper stand-in"),
         "fallback")

    print("npm's package variables, as npm's own codex command sets them")
    box = Box()
    try:
        box.system("a", "0.177.3")
        seen, out = box.env_seen(extra_env={"CODEX_MANAGED_BY_BUN": "1"})
        root = os.path.realpath(box.sys_a / "@openai" / "codex")
        check("a copy under /opt/homebrew/lib/node_modules is told it came from npm, with its package root",
              seen.get("npm") == "1" and seen.get("root") == root, f"{seen}\nwant root {root}\n{out}")
        check("…and a stale package-manager variable from the parent (bun) is dropped",
              seen.get("bun") == "", seen)
    finally:
        box.close()
    box = Box()
    try:
        box.nvm("v22.0.0", "0.171.0")
        box.npm("0.175.0")
        seen, out = box.env_seen()
        root = os.path.realpath(box.npm_root / "@openai" / "codex")
        check("the root is the copy that runs (npm's root here, not the older nvm one)",
              seen.get("npm") == "1" and seen.get("root") == root, f"{seen}\nwant root {root}\n{out}")
    finally:
        box.close()
    if have_cc:
        box = Box()
        try:
            box.npm("0.171.0")
            box.native_on_path("0.179.0", "path-native")
            seen, out = box.env_seen()
            check("a native codex on PATH (not from npm) gets no npm variables",
                  seen.get("npm") == "" and seen.get("root") == "" and "RAN path-native" in out,
                  f"{seen}\n{out}")
        finally:
            box.close()
    else:
        print("  SKIP  a native codex on PATH gets no npm variables (no C compiler)")

    print("started again by the codex it runs")
    box = Box()
    try:
        counter = box.wrapper_on_path()
        code, out, err = box.run("--search")
        calls = int(counter.read_text().strip()) if counter.exists() else 0
        check("the last resort (codex on PATH) calling sf-codex back stops on the third round with exit 1 and says why",
              code == 1 and calls == 3 and "sf-codex" in err and "RAN" not in out,
              f"exit={code} wrapper calls={calls}\nstdout: {out}\nstderr: {err}")
    finally:
        box.close()
    box = Box()
    try:
        box.npm("0.175.0")
        for inherited in ("3", "08", "99999"):
            code, out, err = box.run("--search", extra_env={"SF_CODEX_LAUNCHED": inherited})
            check(f"an inherited count of three or more ({inherited!r}) stops it before any copy runs",
                  code == 1 and "RAN" not in out and "sf-codex" in err, f"exit={code}\n{out}\n{err}")
        for inherited in ("1", "2", "yes"):
            label, _, code, out = box.ran("--search", extra_env={"SF_CODEX_LAUNCHED": inherited})
            check(f"an inherited count below three ({inherited!r}) still runs Codex",
                  label == "npm-root" and code == 0, f"ran={label!r} exit={code}\n{out}")
    finally:
        box.close()
    box = Box()
    try:
        box.npm("0.175.0")
        seen, out = box.env_seen()
        check("the Codex that runs does not get SF_CODEX_LAUNCHED",
              seen.get("launched") == "" and "RAN npm-root" in out, f"{seen}\n{out}")
        copy = box.npm_root / VENDOR
        copy.write_text(f"""#!/bin/sh
if [ "$1" = "--version" ]; then echo "codex-cli 0.175.0"; exit 0; fi
if [ "$1" = "nested" ]; then out=$("{box.app / 'bin' / 'sf-codex'}" --version 2>&1); echo "NESTED rc=$? $out"; exit 0; fi
echo "RAN npm-root"
""")
        copy.chmod(0o755)
        _, out, err = box.run("nested")
        check("so a sf-codex started from inside a Codex session still runs",
              "NESTED rc=0 codex-cli 0.175.0" in out, f"{out}\n{err}")
    finally:
        box.close()

    box = Box()
    try:
        # No packaged copy, so the last resort runs: a script standing in for npm's Node wrapper,
        # which starts Codex without taking SF_CODEX_LAUNCHED out of its environment.
        stand_in = box.path_dir / "codex"
        stand_in.write_text(f"""#!/bin/sh
if [ "$1" = "--version" ]; then echo "codex-cli 0.179.0"; exit 0; fi
if [ "$1" = "nested" ]; then out=$("{box.app / 'bin' / 'sf-codex'}" --version 2>&1); echo "NESTED rc=$? launched=${{SF_CODEX_LAUNCHED:-}} $out"; exit 0; fi
echo "RAN fallback"
""")
        stand_in.chmod(0o755)
        _, out, err = box.run("nested")
        check("a sf-codex started inside a Codex that the last resort ran (Node wrapper) still runs",
              "NESTED rc=0 launched=1 codex-cli 0.179.0" in out, f"{out}\n{err}")
    finally:
        box.close()

    print("a leftover that makes npm's update fail is moved aside (Codex still starts)")
    # A real leftover is owned by root (an earlier `sudo npm install`); a test cannot make one,
    # so a folder this user cannot write stands in: npm cannot remove either.
    def leftover(folder, name=".codex-Ab12Cd34"):
        d = folder / "@openai" / name
        (d / "bin").mkdir(parents=True)
        (d / "package.json").write_text('{"stand-in": true}')
        d.chmod(0o555)
        return d

    box = Box()
    try:
        box.npm("0.175.0")
        stale = leftover(box.npm_root)
        scope = stale.parent
        label, got, code, out = box.ran("--search", "two words")
        moved = scope / ".stale-.codex-Ab12Cd34"
        check("a leftover .codex-* in npm's root this user cannot remove is moved to .stale-.codex-* in the same folder",
              not stale.exists() and moved.is_dir(), sorted(x.name for x in scope.iterdir()))
        check("…with its contents, nothing deleted",
              (moved / "package.json").is_file() and (moved / "package.json").read_text() == '{"stand-in": true}'
              and (moved / "bin").is_dir())
        check("…the installed copy is untouched", (scope / "codex").is_dir() and (box.npm_root / VENDOR).exists())
        check("…one line in ShellBot's log says what moved, from where to where",
              box.log().count("[sf-codex] moved npm's leftover") == 1 and str(stale) in box.log()
              and ".stale-.codex-Ab12Cd34" in box.log(), box.log())
        check("…Codex still runs, with its arguments, and stdout is Codex's alone",
              label == "npm-root" and code == 0 and got == ["--search", "two words"] and "sf-codex" not in out.split("ENV")[0],
              f"ran={label!r} args={got!r} exit={code}\n{out}")
        _, _, err = box.run("--search")
        check("…and the next start has nothing left to do (no second line)",
              box.log().count("[sf-codex]") == 1 and err.strip() == "", box.log() + err)
    finally:
        box.close()
    box = Box()
    try:
        box.npm("0.175.0")
        older = box.npm_root / "@openai" / ".stale-.codex-Ab12Cd34"
        older.mkdir(parents=True)
        stale = leftover(box.npm_root)
        box.run("--search")
        others = sorted(x.name for x in (box.npm_root / "@openai").iterdir())
        check("an earlier .stale-* of the same name is kept; this one gets its own name",
              not stale.exists() and older.is_dir() and len([n for n in others if n.startswith(".stale-.codex-Ab12Cd34-")]) == 1,
              others)
    finally:
        box.close()
    box = Box()
    try:
        box.npm("0.175.0")
        own = box.npm_root / "@openai" / ".codex-AbC123"
        own.mkdir()                                  # this user's own: npm clears it itself
        box.run("--search")
        check("a leftover this user can remove is left for npm, and nothing is logged",
              own.is_dir() and box.log() == "", box.log())
    finally:
        box.close()
    box = Box()
    try:
        box.npm("0.175.0")
        target = box.root / "elsewhere"
        target.mkdir()
        target.chmod(0o555)
        link = box.npm_root / "@openai" / ".codex-Link01"
        link.symlink_to(target)
        other = box.npm_root / "@openai" / ".old-codex-Xyz"   # not npm's name
        other.mkdir()
        other.chmod(0o555)
        box.run("--search")
        check("a link named .codex-*, and any other name, are never moved",
              link.is_symlink() and other.is_dir() and box.log() == "", box.log())
    finally:
        box.close()
    box = Box()
    try:
        box.nvm("v22.0.0", "0.179.0")
        box.npm("0.171.0")
        stale = leftover(box.npm_root)
        label, _, code, _ = box.ran("--search")
        check("npm's root is cleared even when another (newer) copy runs: npm's update works there",
              not stale.exists() and label == "nvm-v22.0.0" and code == 0, box.log())
    finally:
        box.close()
    box = Box()
    try:
        box.nvm("v22.0.0", "0.179.0")
        box.npm("0.171.0")
        stale = leftover(box.home / ".nvm" / "versions" / "node" / "v22.0.0" / "lib" / "node_modules", ".codex-old")
        box.run("--search")
        check("a leftover outside npm's root is never moved (npm's update never goes there)",
              stale.is_dir() and box.log() == "", box.log())
    finally:
        box.close()
    if have_cc:
        box = Box()
        try:
            box.npm("0.171.0")
            box.native_on_path("0.179.0", "path-native")
            stale = leftover(box.npm_root)
            box.run("--search")
            check("when the copy that runs is not npm's (its update does not use npm), nothing is moved",
                  stale.is_dir() and box.log() == "", box.log())
        finally:
            box.close()
    box = Box()
    try:
        box.npm("0.175.0")
        stale = leftover(box.npm_root)
        for age in ("", "abc", "9999999"):
            box.run("--search", extra_env={"SF_CODEX_STALE_AGE": age})
        check("a leftover renamed in the last ten minutes is left (a `sudo npm install` may be using it right now)",
              stale.is_dir() and box.log() == "", box.log())
    finally:
        box.close()
    box = Box()
    try:
        box.npm("0.175.0")
        stale = leftover(box.npm_root)
        (box.npm_root / "@openai").chmod(0o555)
        label, _, code, out = box.ran("--search")
        check("an @openai folder this user cannot write is left as it is; a background start logs nothing",
              stale.is_dir() and box.log() == "" and label == "npm-root" and code == 0,
              f"ran={label!r} exit={code}\n{box.log()}\n{out}")
        code, out, _ = box.run("--search", tty=True)
        check("…a start in a terminal logs the chown that fixes it, and Codex still runs",
              stale.is_dir() and "will fail" in box.log() and "sudo chown -R" in box.log()
              and "RAN npm-root" in out and code == 0, f"exit={code}\n{box.log()}\n{out}")
    finally:
        box.close()
    box = Box()
    try:
        box.npm("0.175.0")
        stale = leftover(box.npm_root)
        box.run("--search", extra_env={"SF_CODEX_LOG": "", "SHELLFRAME_TESTS": "1"})
        app_log = Path("/tmp/shellframe_debug.log")
        in_app_log = app_log.exists() and str(box.root) in app_log.read_text(errors="replace")
        check("a test run with no log chosen writes no log (never the app's)",
              not stale.exists() and box.log() == "" and not in_app_log)
    finally:
        box.close()

    print("arguments")
    case("arguments reach Codex unchanged, spaces included",
         lambda b: (b.nvm("v22.0.0", "0.171.0"), b.npm("0.175.0")), "npm-root",
         args=("resume", "abc", "--search", "two words", ""), expect_args=("resume", "abc", "--search", "two words", ""))

    print("the launcher itself")
    text = LAUNCHER.read_text()
    check("still sources ~/.codex/spark.env and never prints the key",
          'source "${HOME}/.codex/spark.env"' in text and "echo \"$SPARK" not in text and "printf '%s' \"$SPARK" not in text)
    check("runs under macOS's bash 3.2 (bash -n)",
          subprocess.run(["/bin/bash", "-n", str(LAUNCHER)], capture_output=True).returncode == 0)

    print(f"\nResults: {passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
