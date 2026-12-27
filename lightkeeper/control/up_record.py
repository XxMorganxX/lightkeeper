"""One `up` for each home folder, and what it started.

The lock says whether an `up` is running. The record says which processes are its own, so that the
next one, or `down`, can end what is left when an `up` was killed outright.
"""

from __future__ import annotations

import fcntl
import os
import secrets
import signal
import threading
import time
from typing import Any, Dict, List, Optional

from lightkeeper.common import private_files
from lightkeeper.common.paths import Home
from lightkeeper.control.remote import shared


class UpRecord:
    def __init__(self, home: Home):
        self._lock_file = home.up_lock
        self._file = home.up_file
        self._descriptor: Optional[int] = None
        self._processes: Dict[str, Dict[str, Any]] = {}
        self._writing = threading.Lock()

    def take(self) -> bool:
        """Whether this process is now the one `up`. The lock goes with the process, however it ends."""
        descriptor = os.open(self._lock_file, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(descriptor)
            return False
        self._descriptor = descriptor
        return True

    def let_go(self) -> None:
        if self._descriptor is not None:
            os.close(self._descriptor)
            self._descriptor = None

    def is_up(self) -> bool:
        return shared.is_locked(self._lock_file)

    def track(self, name: str, pid: Optional[int]) -> None:
        """Keeps or, with no pid, drops one process. Called from the links' threads too."""
        with self._writing:
            if pid is None:
                self._processes.pop(name, None)
            else:
                # `run` differs after a restart, which keeps the process number.
                self._processes[name] = {"pid": pid, "started": shared.start_mark(pid), "run": secrets.token_hex(8)}
            try:
                private_files.write_private_json(self._file, self._processes)
            except OSError:
                # A disk that is full for a moment must not end what runs. The next write holds all of it. Only `up`
                # itself has to be on record, or `down` and `restart` could not find it.
                if name == "up" and pid is not None:
                    raise

    def tracked(self) -> Dict[str, Dict[str, Any]]:
        return shared.read_object(self._file)

    def signal_up(self, number: int) -> Optional[str]:
        """Which run of `up` was sent the signal, or None when none runs."""
        up = self.tracked().get("up")
        if not self.is_up() or not up or not shared.is_running(up):
            return None
        os.kill(up["pid"], number)
        return up.get("run")

    def current_run(self) -> Optional[str]:
        return self.tracked().get("up", {}).get("run") if self.is_up() else None

    def stop_up(self, seconds: float) -> str:
        """Asks the running `up` to stop: `stopped`, `not_running` or `still_stopping`."""
        if not self.is_up():
            return "not_running"
        self.signal_up(signal.SIGTERM)
        ends = time.monotonic() + seconds
        while self.is_up():
            if time.monotonic() > ends:
                return "still_stopping"
            time.sleep(0.1)
        return "stopped"

    def stop_leftovers(self, seconds: float) -> List[str]:
        """Ends what an `up` that was killed left running. Only for the holder of the lock."""
        left = {name: record for name, record in self.tracked().items()
                if name != "up" and shared.is_running(record)}
        for number in (signal.SIGTERM, signal.SIGKILL):
            for record in left.values():
                if shared.is_running(record):
                    os.kill(record["pid"], number)
            ends = time.monotonic() + seconds
            while time.monotonic() < ends and any(shared.is_running(record) for record in left.values()):
                time.sleep(0.1)
        return sorted(left)
