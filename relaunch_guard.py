"""What a tab still runs in the background, for `sfctl relaunch --if-idle`.

A relaunch ends the tab's CLI, and with it the shells it started in the background and its subagents: a tab that
finished its turn but still runs them is not free. Two signals, both read without running anything new:
  - background tasks: Claude Code's footer, the lines below the input box's last rule, as 2.1.358 draws it:
    "· 1 shell", "· 2 shells", "· 1 monitor", "· 5 background tasks", or several in any order ("1 shell, 1 monitor").
    "← 2 agents" there is a view switch, not running work, and is not counted; text above the input box (the
    conversation) is never read.
  - subagents: office_helpers.scan on the transcript the status monitor resolved (unfinished, written to in the
    last 6 hours). Quiet ones count too: a subagent waiting on a long test is quiet that long.
Only Claude Code tabs are read. Anything it cannot read (no tmux, another CLI, a footer it does not know) counts as
nothing, and the other --if-idle checks still apply. `--force` skips this check only, and is for when the tab's owner
or the person says that work may be cut (a refusal alone is no reason). This check runs before the turn / draft one,
so that one stays the last look before the restart.
Leaf module: no `import main`.
"""
import re

import agent_status
import office_helpers
import sf_lang
import tab_delivery

_CSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_RULE = re.compile(r"^\s*─{8,}\s*$")
_BG = re.compile(r"(?:^|[·,])\s*(\d{1,4})\s+(?:shells?|monitors?|background tasks?)\b")


def footer_tasks(screen: str) -> int:
    """How many background tasks (shells, monitors) the footer below the input box shows (0 when there is none)."""
    lines = _CSI.sub("", screen or "").rstrip().splitlines()
    rules = [i for i, line in enumerate(lines) if _RULE.match(line)]
    if not rules:
        return 0
    return sum(int(m.group(1)) for line in lines[rules[-1] + 1:] for m in _BG.finditer(line))


def background(api, sid: str, now: float = None) -> dict:
    """{"tasks": n, "subagents": n} for a Claude Code tab; zeros for anything else or anything unreadable."""
    out = {"tasks": 0, "subagents": 0}
    s = (getattr(api, "sessions", None) or {}).get(sid)
    if s is None or agent_status.worker_kind(str(getattr(s, "cmd", "") or "")) != "claude":
        return out
    try:
        out["tasks"] = footer_tasks(tab_delivery.visible_text(api, sid))
    except Exception:
        pass
    tracker = getattr(api, "_status_tracker", None)
    try:
        path = tracker.transcript_path(sid) if tracker is not None else None
        out["subagents"] = len(office_helpers.scan(office_helpers.folder_of(path or ""), now))
    except Exception:
        pass
    return out


def describe(bg: dict, lang: str = None) -> str:
    parts_en, parts_zh = [], []
    if bg.get("tasks"):
        n = bg["tasks"]
        parts_en.append(f"{n} background task{'s' if n != 1 else ''} (shells, monitors)")
        parts_zh.append(f"{n} 項背景工作（shell、monitor）")
    if bg.get("subagents"):
        n = bg["subagents"]
        parts_en.append(f"{n} subagent{'s' if n != 1 else ''}")
        parts_zh.append(f"{n} 個子代理")
    return sf_lang.pick(f"{' and '.join(parts_en)} still running; --force relaunches anyway and ends them: use it only "
                        f"when the tab's owner or the person says that work may be cut",
                        f"還有 {'、'.join(parts_zh)} 在跑；--force 會照樣重開、把它們中斷，要分頁主人或使用者說可以中斷才加", lang)
