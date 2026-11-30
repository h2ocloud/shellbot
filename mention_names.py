"""The names a person can type after '#', kept in a file for the agent's hook.

In the terminal or the chat view the # picker puts `#name` into a message: another tab, a bot on
this computer, or `#<machine>/<bot>` on a paired one. The message goes straight into the agent's CLI,
which has no idea what `#示範系統` is and searches notes and files for it (reported). ShellBot does not
see the final message in the terminal, so the hint travels another way: the app keeps this file, and
Claude Code's UserPromptSubmit hook (`sf_agent_hook.py --mention-context`) reads it, finds the names in
the prompt and adds who they are and how to reach them (sfctl) as context.

`mention_names.json` in the state folder (sf_config.state_dir()):

    {"v": 1, "lang": "zh", "entries": [
        {"kind": "bot"|"tab"|"peer", "name": "...", "names": ["...", ...], "sid": "s12" or "",
         "state": "awake"|"asleep"|"external"|"tab", "cli": "Claude Code", "target": "..."}]}

Names only: no paths, no secrets, no task text. `build` is pure; `write` replaces the file atomically
and only when the content changed, so the status monitor can call it every few seconds for free
(api_mentions: no tmux, no transcript, no network; the paired machines' bots come from what
link_bots.PeerBots already kept).
"""

import json
import os
from pathlib import Path

import sf_config

FILE_NAME = "mention_names.json"
MAX_ENTRIES = 300
MAX_NAMES = 12
NAME_MAX = 80


def names_path() -> Path:
    return sf_config.state_dir() / FILE_NAME


def _names(*groups) -> list:
    """The names, trimmed, each once (any case), in order; none empty, none containing a line break."""
    out, seen = [], set()
    for g in groups:
        for n in (g if isinstance(g, (list, tuple)) else [g]):
            n = " ".join(str(n or "").split())[:NAME_MAX]
            if n and n.lower() not in seen:
                seen.add(n.lower())
                out.append(n)
    return out[:MAX_NAMES]


def build(tabs: list, bots: list, peers: list, lang: str = "en") -> dict:
    """The file's content.

    tabs   [{"sid", "label", "cli", "role"}] the live tabs with a name, in the tab bar's order; `role` is the
           bot the tab belongs to ("" for a plain tab), `cli` how a person calls the CLI it runs ("" a terminal)
    bots   [{"role", "label", "former_names", "state"}] the roster's bots: awake / asleep / external
    peers  [{"addr", "role", "label", "former_names", "state"}] paired machines' bots; `addr` is how a message
           names the machine (link_bots.addresses)
    """
    entries, held = [], set()
    by_role = {str(b.get("role")): b for b in bots or [] if b.get("role")}
    for t in tabs or []:
        label, role, sid = str(t.get("label") or "").strip(), str(t.get("role") or ""), str(t.get("sid") or "")
        if not label or not sid:
            continue
        b = by_role.get(role)
        if b and role not in held:
            held.add(role)
            entries.append({"kind": "bot", "name": str(b.get("label") or role), "sid": sid, "state": "awake",
                            "cli": str(t.get("cli") or ""), "target": role,
                            "names": _names(b.get("label"), role, label, b.get("former_names") or [])})
        elif not b:
            entries.append({"kind": "tab", "name": label, "sid": sid, "state": "tab",
                            "cli": str(t.get("cli") or ""), "target": label, "names": _names(label)})
    for role, b in by_role.items():
        if role in held:
            continue
        entries.append({"kind": "bot", "name": str(b.get("label") or role), "sid": "",
                        "state": "external" if b.get("state") == "external" else "asleep", "cli": "", "target": role,
                        "names": _names(b.get("label"), role, b.get("former_names") or [])})
    for p in peers or []:
        addr, role = str(p.get("addr") or ""), str(p.get("role") or "")
        if not addr or not role:
            continue
        label = str(p.get("label") or role)
        entries.append({"kind": "peer", "name": f"{addr}/{label}", "sid": "",
                        "state": "awake" if p.get("state") == "awake" else "asleep", "cli": "",
                        "target": f"{addr}/{role}",
                        "names": _names([f"{addr}/{n}" for n in _names(role, label, p.get("former_names") or [])])})
    return {"v": 1, "lang": "zh" if lang == "zh" else "en", "entries": entries[:MAX_ENTRIES]}


def write(doc: dict, path=None) -> bool:
    """Replace the file with `doc` when its content differs; True when written. Atomic (a hook reading it
    never sees half a file). Never raises."""
    try:
        p = Path(path) if path else names_path()
        text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        try:
            if p.read_text(encoding="utf-8") == text:
                return False
        except OSError:
            pass
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, p)
        return True
    except Exception:
        return False
