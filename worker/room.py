"""Whether this machine can take on more work now. There is no working limit on how many
things it does at once, so this is what stops it: memory, processor time, disk, and the Claude login.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any, Callable, Mapping, Optional, Tuple

# Login states no session can work with (claude_logins.py). `error` and `unknown` may be a passing fault.
NO_USE = ("limited", "expired", "signed_out")


def memory_free_percent() -> Optional[float]:
    """How much memory macOS counts as available, or None where it cannot be asked."""
    try:
        done = subprocess.run(["/usr/sbin/sysctl", "-n", "kern.memorystatus_level"], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=5)
        return float(done.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def load_per_core() -> Optional[float]:
    try:
        return os.getloadavg()[0] / (os.cpu_count() or 1)
    except OSError:
        return None


def disk_free_gb(folder: str) -> Optional[float]:
    while not os.path.isdir(folder) and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
    try:
        return shutil.disk_usage(folder).free / 1e9
    except OSError:
        return None


class Room:
    def __init__(self, settings: Mapping[str, Any], folder: str, login_state: Callable[[], Optional[str]]):
        self._settings = settings
        self._folder = folder
        self._login_state = login_state
        self._short_of: Optional[str] = None

    def problem(self) -> Optional[Tuple[str, str]]:
        """(what it is short of, in words), or None. To start again it needs `margin` more than it needs
        to go on, so a machine near a limit does not switch back and forth."""
        found = self._find()
        self._short_of = found[0] if found else None
        return found

    def _find(self) -> Optional[Tuple[str, str]]:
        settings, words = self._settings, self._settings["words"]

        def more(what: str) -> float:
            return settings["margin"] if self._short_of == what else 1.0
        state = self._login_state()
        if state in NO_USE:
            return "login", words[state]
        memory, load, disk = memory_free_percent(), load_per_core(), disk_free_gb(self._folder)
        if memory is not None and memory < settings["memory_free_percent_min"] * more("memory"):
            return "memory", words["memory"].format(free=round(memory))
        if disk is not None and disk < settings["disk_free_gb_min"] * more("disk"):
            return "disk", words["disk"].format(free=round(disk), wanted=round(settings["disk_free_gb_min"] * more("disk")))
        if load is not None and load > settings["load_per_core_max"] / more("load"):
            return "load", words["load"].format(load=round(load, 1))
        return None
