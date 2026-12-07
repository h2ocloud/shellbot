"""The sfctl command watcher's polling rules (api_remote's `_start_command_watcher`).

A leaf module: stdlib only. Two things the watcher used to do wrongly while nobody was typing:

* it ran exists + mkdir + glob on the command folder every 0.5 s, all day. Now a tick is one
  stat of the folder and one exists of the legacy command file; the folder is listed only when it
  changed (a new command file changes its mtime) or SAFETY_S has passed since the last listing,
  which also covers a file system whose folder mtime is coarse;
* it logged every command, so the read-only `list` that the Telegram bridge and paired computers
  send every few seconds filled the debug log. READ_ONLY commands are no longer logged when they
  succeed. A failed one, a crash, a stale or unreadable file and every other command still are.

The tick stays 0.5 s on purpose. The command-file RPC has callers that wait only a little while
(the Telegram bridge's stale-slot `list` waits 1.2 s and checks every 0.2 s, `sfctl notify`'s
label lookup 2 s, the Stop hook's `a2a_stop_check` 3 s), so a command may not sit for the 2 s a
longer idle sleep would add. Backing off the listing, not the tick, keeps a command's wait at
one tick while the idle cost is a stat.
"""
import os
import time

TICK_S = 0.5
SAFETY_S = 2.0

# Pure queries: they change nothing, so a successful run is not worth a log line. Checked against
# api_remote's `_execute_sfctl`: none of them writes state, sends to a tab or starts anything.
# Left out on purpose: usage / usage_accounts (they can refresh from the network), anything that
# sends, writes or starts something.
READ_ONLY = frozenset({
    "list", "state", "status", "peek", "conversation", "roster", "version", "snapshot",
    "raw_screen", "history", "delay_list", "link_status", "orphans", "a2a_history",
    "bots_list", "presets_link",
})


def is_read_only(cmd) -> bool:
    return isinstance(cmd, str) and cmd in READ_ONLY


def is_quiet(cmd, result) -> bool:
    """True when `cmd` is a read-only query that succeeded: do not log it."""
    return is_read_only(cmd) and isinstance(result, dict) and result.get("success") is not False


class FolderWatch:
    """Decides, once per tick, whether the command folder needs listing."""

    def __init__(self, folder, legacy_file, safety_s: float = SAFETY_S, clock=time.monotonic):
        self.folder, self.legacy, self.safety_s, self.clock = str(folder), str(legacy_file), safety_s, clock
        self._sig = None
        self._listed_at = None

    def _signature(self):
        try:
            st = os.stat(self.folder)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_ino)

    def due(self) -> bool:
        """Cheap: one stat and one exists. True when a listing is worth doing now."""
        if self._listed_at is None or os.path.exists(self.legacy):
            return True
        sig = self._signature()
        return sig is None or sig != self._sig or self.clock() - self._listed_at >= self.safety_s

    def listing_started(self):
        """Call just before listing: a command that arrives during the listing changes the folder
        after this signature was taken, so the next tick lists again."""
        self._sig = self._signature()
        self._listed_at = self.clock()
