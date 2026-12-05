"""even_supervisor — keeps the Even Realities endpoint (even_agent.py serve) running while its switch is on.

Leaf module (stdlib, `even_agent`, `even_store`). The app owns one `Supervisor`: `set_enabled(True)` starts a
child process and respawns it with a growing pause when it dies; `set_enabled(False)` and `stop()` end it. The
child is only ever the exact process this object started, ended by its pid. A leftover endpoint from an app
that was killed (found through the pidfile, command line checked) is stopped first, so there is never a
second one fighting for the port. Exit code 3 from `serve` ("already running") is waited out, not retried.
"""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import even_agent
import even_store

BACKOFF = (2, 5, 10, 30, 60)
STABLE_S = 120               # a child that ran this long starts the pauses over


class Supervisor:
    def __init__(self, state_dir=None, argv=None, log=None):
        self.sd = even_store.state_dir(state_dir)
        self.argv = argv or [sys.executable, str(Path(even_agent.__file__).resolve()), "serve"]
        self.log = log
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread = None
        self._proc = None
        self._on = False
        self._gen = 0

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and self._on)

    def set_enabled(self, on: bool) -> None:
        with self._lock:
            if on and not self._on:
                self._on = True
                self._gen += 1
                self._wake.clear()
                self._thread = threading.Thread(target=self._loop, args=(self._gen,), daemon=True, name="sf-even-agent")
                self._thread.start()
            elif not on and self._on:
                self._on = False
                self._wake.set()
                self._end_child()

    def stop(self) -> None:
        self.set_enabled(False)

    def _say(self, text: str) -> None:
        if self.log:
            try:
                self.log(text)
            except Exception:
                pass

    def _end_child(self) -> None:
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=8)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self._proc = None

    def _loop(self, gen: int) -> None:
        even_agent.stop_running(self.sd, say=lambda m: self._say("even: leftover " + m))
        step = 0
        while self._on and self._gen == gen:
            try:
                self._proc = subprocess.Popen(self.argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                              stderr=subprocess.DEVNULL, cwd=str(Path(even_agent.__file__).resolve().parent),
                                              start_new_session=(os.name != "nt"))
            except OSError as exc:
                self._say(f"even: cannot start the endpoint ({exc.__class__.__name__})")
                self._proc = None
            started = time.time()
            proc = self._proc
            while self._on and self._gen == gen and proc is not None and proc.poll() is None:
                self._wake.wait(1.0)
            if not self._on or self._gen != gen:
                if proc is not None and proc.poll() is None:          # switched off between the check and the start
                    proc.terminate()
                return
            code = proc.returncode if proc is not None else None
            if code == 3:
                pause = 60
            else:
                step = 0 if time.time() - started >= STABLE_S else min(step + 1, len(BACKOFF))
                pause = BACKOFF[max(step, 1) - 1]
            self._say(f"even: the endpoint ended (exit {code}); next start in {pause}s")
            self._wake.wait(pause)

