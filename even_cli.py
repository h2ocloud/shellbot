"""even_cli — `sfctl even …`: the Even Realities endpoint's connections, in the caller's own terminal.

Handled inside the sfctl process (files and the Keychain), never through the app's command dispatch
(`_execute_sfctl`), so Telegram, A2A, the local HTTP API and Frame Link cannot reach it, and a token never
passes through any of them.

    sfctl even list                          id, name, target, session, last used (no tokens)
    sfctl even add --name N --target BOT     a new connection for one of this computer's bots
    sfctl even remove <id|name>              the connection, its Keychain item and its working folder
    sfctl even reset <id|name>               forget its conversation
    sfctl even token <id|name> [--show]      copy the token; refuses unless stdin and stdout are terminals
    sfctl even status                        setting, pid, listening URL, connection count
    sfctl even serve                         the endpoint in the foreground
    sfctl even stop                          stop the running endpoint (after printing what it will stop)
"""
import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import even_agent
import even_store


def _tty() -> bool:
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def copy_to_clipboard(text: str) -> bool:
    if sys.platform == "darwin":
        argv = ["pbcopy"]
    elif os.name == "nt":
        argv = ["clip"]
    else:
        argv = next((a for a in (["wl-copy"], ["xclip", "-selection", "clipboard"]) if shutil.which(a[0])), None)
    if not argv:
        return False
    try:
        return subprocess.run(argv, input=text, text=True, timeout=10).returncode == 0
    except Exception:
        return False


def _ago(ts) -> str:
    if not ts:
        return "never"
    secs = max(0, int(time.time() - float(ts)))
    for limit, unit, div in ((60, "s", 1), (3600, "m", 60), (86400, "h", 3600)):
        if secs < limit:
            return f"{secs // div}{unit} ago"
    return f"{secs // 86400}d ago"


def _setting_on() -> bool:
    return (even_store.read_config().get("settings") or {}).get("experimental_even_agent") is True


def _pick(store, key):
    row = store.find(key)
    if row is None:
        print(f"ERR no connection (or an ambiguous name): {key}")
    return row


def main(argv, sd=None) -> int:
    ap = argparse.ArgumentParser(prog="sfctl even", description="Even Realities custom agent connections")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("add")
    p.add_argument("--name", required=True)
    p.add_argument("--target", required=True, help="one of this computer's bots (its name)")
    for name in ("remove", "reset"):
        sub.add_parser(name).add_argument("key", metavar="id|name")
    p = sub.add_parser("token")
    p.add_argument("key", metavar="id|name")
    p.add_argument("--show", action="store_true", help="print the token (terminal only)")
    sub.add_parser("status")
    sub.add_parser("serve")
    sub.add_parser("stop")
    a = ap.parse_args(argv)
    store = even_store.Store(sd)

    if a.cmd == "list":
        rows = store.load()
        if not rows:
            print("(no connections)")
        for r in rows:
            print(f"{r['id']}  {r.get('name', '')}  -> {r.get('target', '')}  "
                  f"session={'yes' if r.get('session_id') else 'no'}  last used {_ago(r.get('last_used'))}")
        return 0
    if a.cmd == "add":
        try:
            row, _token = even_store.create_connection(a.name, a.target, sd)       # the token stays in the store
        except (ValueError, RuntimeError) as exc:
            print(f"ERR {exc}")
            return 1
        print(f"OK added {row['id']} ({row['name']} -> {row['target']})")
        print(f"run `sfctl even token {row['id']}` in a terminal to copy the token")
        return 0
    if a.cmd == "remove":
        row = _pick(store, a.key)
        if row is None:
            return 1
        even_store.remove_connection(row["id"], sd)
        print(f"OK removed {row['id']} ({row.get('name', '')})")
        return 0
    if a.cmd == "reset":
        row = _pick(store, a.key)
        if row is None:
            return 1
        even_store.reset_session(row["id"], sd)
        print(f"OK {row['id']}: conversation forgotten")
        return 0
    if a.cmd == "token":
        if not _tty():
            print("ERR the token is shown only in a terminal (stdin and stdout must both be a TTY)")
            return 1
        row = _pick(store, a.key)
        if row is None:
            return 1
        token = even_store.read_token(store.dir, row["id"])
        if not token:
            print("ERR no token is stored for that connection; remove it and add it again")
            return 1
        if a.show:
            print(token)
        elif copy_to_clipboard(token):
            print("copied")
        else:
            print("ERR no clipboard tool found; use --show in a terminal")
            return 1
        return 0
    if a.cmd == "status":
        inst = even_agent.running_instance(store.dir)
        addr = None
        try:
            addr = even_agent.addr_file(store.dir).read_text().strip() if inst else None
        except OSError:
            pass
        print(f"setting experimental_even_agent: {'on' if _setting_on() else 'off'}")
        print(f"endpoint: {'running pid ' + str(inst[0]) if inst else 'not running'}")
        print(f"listening: {'http://' + addr + '/v1/chat/completions' if addr else '-'}")
        print(f"connections: {len(store.load())}")
        return 0
    if a.cmd == "serve":              # the same command line the app's supervisor starts, so `stop` knows it
        os.execv(sys.executable, [sys.executable, str(Path(even_agent.__file__).resolve()), "serve",
                                  "--state-dir", str(store.dir)])
    if a.cmd == "stop":
        if not even_agent.stop_running(store.dir):
            print("not running")
        return 0
    return 2
