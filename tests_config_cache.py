#!/usr/bin/env python3
"""load_config() keeps a parsed, migrated copy while config.json is the same file.

About forty places call it, some in loops (the idle reaper, the status monitor), and each call
re-read, re-parsed and re-checked every migration. The copy is keyed by (path, mtime_ns, size,
inode), is only kept for a file not written in the last 2 s (a rewrite inside one timestamp tick with
the same size would look unchanged), is handed out as a deep copy, and is dropped by every save.

Run: .venv/bin/python tests_config_cache.py
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="sf-cfgcache-", dir=os.environ.get("SHELLFRAME_TEST_ROOT") or None))
sys.modules["webview"] = MagicMock()
sys.path.insert(0, str(HERE))
os.environ.pop("SHELLFRAME_CONFIG_DIR", None)   # run directly from a shell that has it: never that folder, a test folder of its own (sf_config)
import sf_log  # noqa: E402
sf_log.DEBUG_LOG = str(TMP / "shellframe_debug.log")
import sf_config  # noqa: E402
import sf_lang  # noqa: E402
import main  # noqa: E402

main.CONFIG_FILE = TMP / "config.json"
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


reads = []
_orig_read = main._read_config_json
main._read_config_json = lambda: (reads.append(1), _orig_read())[1]
saves = []
_orig_save = main._save_config_locked
main._save_config_locked = lambda cfg: (saves.append(1), _orig_save(cfg))[1]


def settle(path=None, age=60):
    """Make config.json look written `age` seconds ago, as one that was not touched lately."""
    p = path or main.CONFIG_FILE
    t = time.time_ns() - age * 10 ** 9
    os.utime(p, ns=(t, t))


def n_reads():
    return len(reads)


# A first load migrates and saves; after that the file is already current.
main.save_config({"settings": {"marker": "v1"}})
main.load_config()
saves.clear()
settle()
reads.clear()
a = main.load_config()
check("the first read of a settled file parses it once", n_reads() == 1, n_reads())
for _ in range(5):
    main.load_config()
check("repeated reads do not parse again", n_reads() == 1, n_reads())
check("…and run no migration write", not saves, len(saves))
check("…and return the same content", a["settings"]["marker"] == "v1" and main.load_config() == a)

# deep copy isolation
b = main.load_config()
b["settings"]["marker"] = "mutated"
b["presets"].append({"name": "intruder", "cmd": "x"})
b.setdefault("new_top", {})["k"] = 1
c = main.load_config()
check("mutating a result does not dirty the cache", c["settings"]["marker"] == "v1" and "new_top" not in c
      and all(p.get("name") != "intruder" for p in c["presets"]))
check("…and two results are independent objects", main.load_config()["settings"] is not main.load_config()["settings"])

# the UI language is still applied on a cache hit
cfg = main.load_config()
cfg["settings"]["language"] = "zh-TW"
main.save_config(cfg)
settle()
main.load_config()
sf_lang.set_ui_language("en")
main.load_config()
check("a cache hit still sets the UI language", sf_lang._UI_LANG.startswith("zh"), sf_lang._UI_LANG)
sf_lang.set_ui_language("")

# an external edit is seen: different size, then same size with another mtime, then another inode
reads.clear()
main.load_config()
data = json.loads(main.CONFIG_FILE.read_text())
data["settings"]["marker"] = "externally-longer-value"
main.CONFIG_FILE.write_text(json.dumps(data), encoding="utf-8")
settle()
check("an edit that changes the size is seen", main.load_config()["settings"]["marker"] == "externally-longer-value")
n = n_reads()
main.load_config()
check("…and cached again after that", n_reads() == n, (n, n_reads()))

same = main.CONFIG_FILE.read_text().replace("externally-longer-value", "externally-longer-VALUE")
assert len(same) == len(main.CONFIG_FILE.read_text())
st0 = os.stat(main.CONFIG_FILE)
main.CONFIG_FILE.write_text(same, encoding="utf-8")
t = st0.st_mtime_ns - 7 * 10 ** 9                       # a different mtime_ns, same size
os.utime(main.CONFIG_FILE, ns=(t, t))
check("an edit of the same size with another mtime_ns is seen",
      main.load_config()["settings"]["marker"] == "externally-longer-VALUE")

swap = TMP / "swap.json"
swap.write_text(main.CONFIG_FILE.read_text().replace("VALUE", "value"), encoding="utf-8")
st1 = os.stat(main.CONFIG_FILE)
os.utime(swap, ns=(st1.st_mtime_ns, st1.st_mtime_ns))   # same size, same mtime_ns: only the inode differs
os.replace(swap, main.CONFIG_FILE)                       # what the Telegram bridge's writer does
check("a replaced file (same size, same mtime_ns, new inode) is seen",
      main.load_config()["settings"]["marker"] == "externally-longer-value")

# a file written moments ago is not trusted
fresh = json.loads(main.CONFIG_FILE.read_text())
fresh["settings"]["marker"] = "fresh"
main.CONFIG_FILE.write_text(json.dumps(fresh), encoding="utf-8")      # mtime = now
main.load_config()
reads.clear()
main.load_config()
main.load_config()
check("a file written in the last 2 s is re-read every time (same-tick rewrites cannot hide)", n_reads() == 2, n_reads())

# every save drops the copy
settle()
main.load_config()
reads.clear()
main.load_config()
check("(settled again: one parse for a fresh copy, none after)", n_reads() == 0, n_reads())
main.save_config({"settings": {"marker": "saved"}})
settle()
check("save_config drops the copy: the next read sees the save", main.load_config()["settings"]["marker"] == "saved")
main.update_config(lambda c: c["settings"].update({"marker": "updated"}))
settle()
check("update_config drops the copy too", main.load_config()["settings"]["marker"] == "updated")

# a save with the file settled and the copy warm, same size, inside one tick
settle()
main.load_config()
cfg = main.load_config()
cfg["settings"]["marker"] = "UPDATED"                    # same length
main.save_config(cfg)                                    # new inode and mtime; the entry is dropped regardless
check("a same-size save is seen at once", main.load_config()["settings"]["marker"] == "UPDATED")

# the last good copy is a fallback, never cached
settle()
main.load_config()
main.CONFIG_FILE.write_text("{ not json", encoding="utf-8")
settle()
reads.clear()
main._LAST_GOOD_CONFIG_TEXT = json.dumps({"settings": {"marker": "last-good"}})
r1 = main.load_config()
r2 = main.load_config()
check("an unreadable file falls back to the last good copy", r1["settings"]["marker"] == "last-good")
check("…and the fallback is read again each time, not cached", n_reads() >= 2, n_reads())
main.CONFIG_FILE.write_text(json.dumps({"settings": {"marker": "repaired"}}), encoding="utf-8")
settle()
check("…and a repaired file is picked up", main.load_config()["settings"]["marker"] == "repaired")

# a missing file: defaults, nothing cached
main.CONFIG_FILE.unlink()
check("a missing config gives the defaults", isinstance(main.load_config().get("presets"), list))
main.save_config({"settings": {"marker": "again"}})
settle()
check("…and a file that appears afterwards is read", main.load_config()["settings"]["marker"] == "again")

# the migration still writes when it has something to write, and only then
main.CONFIG_FILE.write_text(json.dumps({"settings": {}, "presets": []}), encoding="utf-8")
settle()
saves.clear()
main.load_config()
check("a config that needs a migration is still migrated and written", len(saves) >= 1, len(saves))
settle()
saves.clear()
for _ in range(4):
    main.load_config()
check("…and once current, reads write nothing", not saves, len(saves))

# read-after-write from another thread, with a reader hammering load_config the whole time: a write
# that returns is seen by the next read in any thread (the wake-once slot, the Grok token table and
# the Even switch all write, then read straight back). The file is back-dated after each write so a
# stale copy, if the cache could keep one, would be served (a recent file is never cached anyway).
import threading  # noqa: E402

main.save_config({"settings": {"counter": "0000"}})
settle()
stop = threading.Event()
errors = []


def _hammer():
    while not stop.is_set():
        try:
            main.load_config()
        except Exception as e:      # pragma: no cover
            errors.append(repr(e))


hammers = [threading.Thread(target=_hammer, daemon=True) for _ in range(3)]
for t in hammers:
    t.start()
stale = []
for i in range(1, 151):
    main.update_config(lambda c, i=i: c["settings"].update({"counter": f"{i:04d}"}))
    settle()
    seen = []
    th = threading.Thread(target=lambda: seen.append(main.load_config()["settings"]["counter"]))
    th.start()
    th.join()
    if seen != [f"{i:04d}"]:
        stale.append((i, seen))
    main.load_config()          # warm the entry for the next round
stop.set()
for t in hammers:
    t.join(2)
check("a read in another thread right after an update_config sees it (150 rounds, readers running)", not stale, stale[:3])
check("…and no reader raised", not errors, errors[:2])

# load_config_readonly(): for background readers. Migrations applied in memory, never saved, never cached.
main.save_config({"settings": {"marker": "ro"}, "presets": []})          # no migration flags: a migration is pending
settle()
before = (main.CONFIG_FILE.read_bytes(), os.stat(main.CONFIG_FILE).st_mtime_ns)
saves.clear()
ro = main.load_config_readonly()
check("read-only load: the migration is applied in the copy it returns", ro["settings"]["marker"] == "ro" and bool(ro.get("_default_ai_presets_offered"))
      and any(p.get("name") == "Claude" for p in ro["presets"]), sorted(k for k in ro if k.startswith("_")))
check("…but nothing is saved and the file is untouched", not saves and (main.CONFIG_FILE.read_bytes(), os.stat(main.CONFIG_FILE).st_mtime_ns) == before, len(saves))
check("…and its result is never stored in the cache", main._CFG_CACHE is None)
main.load_config_readonly()
check("…also not by a second read-only load", main._CFG_CACHE is None and not saves)
ro["settings"]["marker"] = "mutated"
check("…and each result is its own copy", main.load_config_readonly()["settings"]["marker"] == "ro")
n_saves_before = len(saves)
main.load_config()
check("after a read-only load, a normal load_config still saves the migration (the cache did not swallow it)",
      len(saves) > n_saves_before and bool(json.loads(main.CONFIG_FILE.read_text()).get("_default_ai_presets_offered")), (n_saves_before, len(saves)))
settle()
saves.clear()
main.load_config()
main.load_config_readonly()
check("…once, as for any reader: the next normal and read-only loads write nothing", not saves, len(saves))
settle()
main.load_config()                          # the cache is warm now: a read-only load may use it, still without writing
check("a read-only load on a current, cached config returns the same content and writes nothing", main.load_config_readonly() == main.load_config() and not saves)
main.CONFIG_FILE.unlink()
check("with no config.json it returns the defaults and creates no file", main.load_config_readonly()["presets"] and not main.CONFIG_FILE.exists())

print(f"\nResults: {passed} passed, {failed} failed")
print("ALL PASS" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
