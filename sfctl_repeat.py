"""The same sfctl command failing again and again from one tab: stop running it.

A bot on a small local model ran one `sfctl a2a-result` that could never succeed every three
seconds for six hours, each try sending its whole conversation to the model again. After LIMIT
failures in a row of the same command with the same arguments from the same tab, the next
identical call is refused without running, until WINDOW seconds after the last failure that
really ran (a refused call does not extend it, so a failure that was only for a while, a rate
limit or a tab still closing, is tried again; a bot that keeps going gets LIMIT real tries per
WINDOW instead of one every few seconds). A change in the call runs at once; a success clears it.

Only calls made from a tab are counted (they carry its `from_sid`): the Telegram bridge, the
local API and a person typing sfctl in a terminal act once per request and are left alone.
Read-only commands (list, status, polls) are not counted: answering "not yet" is not a loop.
"""
import hashlib
import json
import threading
import time

LIMIT = 3
WINDOW = 600.0
_KEEP = 200

_lock = threading.Lock()
_fails = {}         # key -> [count, last_at, warned]


def _key(cmd: str, args: dict):
    if not isinstance(args, dict):
        return None
    sid = str(args.get("from_sid") or "").strip()
    if not sid:
        return None
    try:
        blob = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        blob = repr(sorted(args.items(), key=lambda kv: str(kv[0])))
    return sid, cmd, hashlib.sha1(blob.encode("utf-8", "replace")).hexdigest()


def refusal(cmd: str, wait_s: float = WINDOW, lang: str = None) -> dict:
    import sf_lang
    mins = max(1, int(round(wait_s / 60.0)))
    return {"success": False, "message": sf_lang.pick(
        f"Stopped: this exact {cmd} has failed {LIMIT} times in a row, so it was not run, and the same call "
        f"will not run for about {mins} min. Do not keep retrying: tell the person in one line and wait for them.",
        f"已停下：同一個 {cmd}（參數也相同）已連續失敗 {LIMIT} 次，這次沒有執行，約 {mins} 分鐘內同樣的呼叫都不會執行。"
        f"不要一直重試：用一句話告訴人，然後等他。", lang),
        "details": {"reason": "repeated failure", "repeat_limit": LIMIT, "retry_after_s": int(wait_s)}}


def check(cmd: str, args: dict, now: float = None):
    """Before running: (refuse, first_refusal, seconds until it runs again). first_refusal is True
    only the first time a run of failures gets refused (tell the person once)."""
    now = time.time() if now is None else now
    k = _key(cmd, args)
    if k is None:
        return False, False, 0.0
    with _lock:
        row = _fails.get(k)
        if not row:
            return False, False, 0.0
        if now - row[1] >= WINDOW:
            _fails.pop(k, None)
            return False, False, 0.0
        if row[0] < LIMIT:
            return False, False, 0.0
        first = not row[2]
        row[2] = True
        return True, first, WINDOW - (now - row[1])


def note(cmd: str, args: dict, ok: bool, now: float = None):
    """After running: a success clears the count, a failure adds one."""
    now = time.time() if now is None else now
    k = _key(cmd, args)
    if k is None:
        return
    with _lock:
        if ok:
            _fails.pop(k, None)
            return
        row = _fails.get(k)
        if row and now - row[1] < WINDOW:
            row[0] += 1
            row[1] = now
        else:
            _fails[k] = [1, now, False]
        if len(_fails) > _KEEP:
            for old in sorted(_fails, key=lambda x: _fails[x][1])[:len(_fails) - _KEEP]:
                _fails.pop(old, None)


def reset():
    with _lock:
        _fails.clear()


def succeeded(result) -> bool:
    """sfctl results are dicts; a few handlers hand back their JSON text."""
    if isinstance(result, dict):
        return bool(result.get("success", True))
    if isinstance(result, str):
        try:
            data = json.loads(result)
        except Exception:
            return True
        return bool(data.get("success", True)) if isinstance(data, dict) else True
    return True
