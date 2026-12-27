"""What is counted about keys while the service runs: refusals, last use, and how often a source calls.

The counts are in memory. What matters of them is written to the trace, never more often than the
settings say, so a program that keeps knocking can be seen and cannot fill the trace. No count, event or
answer here holds a key or any part of one.

A limit on failed keys is only ever on the failures. Every caller is this machine, so a limit on the
address would let any program lock the owner out; and a key is 256 random bits, so nobody guesses one.
"""
from __future__ import annotations

import sqlite3
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from queue_service import trace
from queue_service.errors import render_template
from queue_service.store import Store

MINUTE = 60


class KeyWatch:
    def __init__(self, store: Store, config: Dict[str, Any], clock: Callable[[], float]) -> None:
        self.store, self.config, self.clock = store, config, clock
        self.settings = config["keys"]
        self.lock = threading.Lock()
        self.minute: Tuple[float, int] = (0.0, 0)          # when it began, unknown keys in it
        self.old: Dict[Tuple[str, str], List[Any]] = {}    # (name, why) -> [role, written at, times since]
        self.last_used: Dict[str, float] = {}
        self.calls: Dict[str, Tuple[float, int]] = {}      # source -> when its minute began, calls in it

    # ------------------------------------------------------------------ refusals

    def unknown(self, now: float) -> bool:
        """Counts a key nobody holds. True when there were too many of them this minute."""
        with self.lock:
            over = self._minute_over(now)
            began, times = self.minute
            self.minute = (now, 1) if times == 0 else (began, times + 1)
            too_many = self.minute[1] > self.settings["failed_per_minute"]
        self._tell_unknown(over, now)
        return too_many

    def _minute_over(self, now: float, everything: bool = False) -> int:
        began, times = self.minute
        if times and (everything or not began <= now < began + MINUTE):
            self.minute = (0.0, 0)
            return times
        return 0

    def refused(self, key: sqlite3.Row, why: str, now: float) -> None:
        with self.lock:
            found = self.old.setdefault((key["name"], why), [key["role"], None, 0])
            found[2] += 1
        self.write_down(now)

    def write_down(self, now: Optional[float] = None, everything: bool = False) -> None:
        """Writes what is due. The service calls it every half second and, with `everything`, when it stops."""
        now = self.clock() if now is None else now
        due = []
        with self.lock:
            over = self._minute_over(now, everything)
            for (name, why), found in self.old.items():
                role, written, times = found
                if times and (everything or written is None or now >= written + self.settings["refused_traced_every_seconds"]):
                    due.append((name, role, why, times))
                    found[1:] = [now, 0]
        self._tell_unknown(over, now)
        for name, role, why, times in due:
            if not self._traced("key.refused", name, role, now, {"key": name, "why": why, "times": times}):
                with self.lock:
                    found = self.old[(name, why)]
                    found[1:] = [None, found[2] + times]

    def _tell_unknown(self, times: int, now: float) -> None:
        if times and not self._traced("keys.unknown", "service", "service", now, {"times": times}):
            with self.lock:
                self.minute = (self.minute[0] or now, self.minute[1] + times)

    def _traced(self, kind: str, actor: str, role: str, now: float, detail: Dict[str, Any]) -> bool:
        """False when the database was busy: the count is kept then, and written with the next."""
        summary = render_template(self.config["event_summaries"][kind], detail)
        try:
            with self.store.transaction() as connection:
                trace.append_event(connection, event_id=trace.new_service_event_id(), ts=now, received_at=now, job_id=None,
                                   actor=actor, actor_role=role, machine=None, attempt=None, round_number=None,
                                   kind=kind, summary=summary, detail=detail)
        except sqlite3.OperationalError:
            return False
        return True

    # ------------------------------------------------------------------ use

    def used(self, name: str) -> None:
        """After an answer, and seldom: a call must never wait on this or fail for it."""
        now = self.clock()
        with self.lock:
            if now - self.last_used.get(name, float("-inf")) < self.settings["last_used_every_seconds"]:
                return
            self.last_used[name] = now
        try:
            with self.store.transaction() as connection:
                connection.execute("UPDATE api_keys SET last_used_at = ? WHERE name = ?", (now, name))
        except sqlite3.OperationalError:
            pass

    def wait_before_next(self, source: str) -> Optional[int]:
        """Counts a call of this source. The seconds to wait, when it called too often this minute."""
        now = self.clock()
        with self.lock:
            began, times = self.calls.get(source, (now, 0))
            if not began <= now < began + MINUTE:
                began, times = now, 0
            self.calls[source] = (began, times + 1)
            if times < self.settings["source_requests_per_minute"]:
                return None
            return max(1, int(began + MINUTE - now + 0.999))
