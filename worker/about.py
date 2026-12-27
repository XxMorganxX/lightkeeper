"""Tells the service what this machine is, on a timer of its own.

It runs beside the claim loop, so the health of the machine's logins stays live while a long run
is under way, and nothing it meets can stop or slow a run.
"""

from __future__ import annotations

import logging
import platform
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from .claude_logins import ClaudeLogins, one_line
from .codex import Codex
from .service_client import ServiceClient, ServiceError, ServiceUnreachable
from .stamp import code_version

log = logging.getLogger("lightkeeper.worker")


class MachineReporter:
    def __init__(self, client: ServiceClient, logins: ClaudeLogins, checkout: Dict[str, Any],
                 refresh_seconds: float, retry_seconds: float, codex: Optional[Codex] = None):
        self._client = client
        self._logins = logins
        self._codex = codex
        self._checkout = checkout
        self._refresh = refresh_seconds
        self._retry = retry_seconds
        self._started_at = time.time()
        # (state, when it was read) of the login runs use. None until the first reading.
        self.runs_login: Tuple[Optional[str], float] = (None, 0.0)
        # The worker says whether this machine may take work, and when a session was last refused by Claude.
        self.may_take_work: Callable[[], bool] = lambda: True
        self.doubted_at: Callable[[], float] = lambda: 0.0
        # What the worker says of the repos here.
        self.repos: Callable[[], List[Dict[str, Any]]] = lambda: []

    def facts(self) -> Dict[str, Any]:
        macos = platform.mac_ver()[0]
        logins = self._logins.read(self.may_take_work(), self.doubted_at())
        self.runs_login = next(((one["state"], one["checked_at"]) for one in logins if one["runs"]), (None, 0.0))
        return {
            "logins": logins,
            "claude_version": self._logins.version(),
            "os_version": one_line("macOS " + macos if macos else platform.platform()),
            "commit": self._checkout["commit"],
            "dirty": self._checkout["dirty"],
            "code": code_version(),
            "started_at": self._started_at,
            "codex": self._codex.read() if self._codex else None,
            "repo_facts": self.repos(),
        }

    def report(self) -> bool:
        """True when the service took it."""
        try:
            self._client.describe_machine(self.facts())
            return True
        except (ServiceUnreachable, ServiceError) as error:
            # An older service answers 404. Work goes on; the page says not reported.
            log.warning("the machine's details were not taken: %s", error)
        except Exception:  # noqa: BLE001 - this thread must outlive any one bad answer
            log.exception("could not report this machine's details")
        return False

    def run_until(self, stopping: threading.Event) -> None:
        while not stopping.is_set():
            stopping.wait(self._refresh if self.report() else self._retry)

    def start(self, stopping: threading.Event) -> None:
        threading.Thread(target=self.run_until, args=(stopping,), daemon=True, name="machine-reporter").start()
