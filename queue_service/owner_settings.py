"""The owner's settings, as the service sees them: what it read when it started, what of it a worker may
have, and whether the file is still right.

The trace gets the names of the keys that are set, never a value: `setup_commands`, a direction or a
folder's name can be private, and the trace is read by more keys than the owner's.
"""
from __future__ import annotations

import json
from typing import Any, Callable, Dict, Optional

from lightkeeper.settings import Settings, SettingsError, for_worker
from queue_service.keys import HOST

LOADED, REFUSED, RIGHT_AGAIN = "settings.loaded", "settings.refused", "settings.right_again"
SUBJECT = "settings"


class OwnerSettings:
    def __init__(self, settings: Optional[Settings] = None, read: Optional[Callable[[], Settings]] = None) -> None:
        """`read` reads the file again. Without it nothing is watched, as in a test."""
        self.settings = settings or Settings()
        self._read = read
        self._refused = False
        # {"digest", "version", "settings"}: what GET /v1/settings/worker answers.
        self.for_worker: Dict[str, Any] = for_worker(self.settings)

    @property
    def worker_digest(self) -> str:
        return self.for_worker["digest"]

    def note_start(self, jobs: Any) -> None:
        """Written down when it is other settings than the last start had. Somebody who has none, and never
        had any, reads nothing about them."""
        names = self.settings.names()
        with jobs.store.transaction() as connection:
            before = connection.execute("SELECT detail FROM events WHERE kind = ? ORDER BY seq DESC LIMIT 1", (LOADED,)).fetchone()
            previous = json.loads(before["detail"])["digest"] if before else None
            if previous != self.settings.digest and (previous or names):
                self._record(jobs, connection, LOADED, {"digest": self.settings.digest, "previous": previous, "keys": names},
                             {"names": ", ".join(names) or "-"})
            self._refused = is_refused(connection)
            self._now_right(jobs, connection)

    def look(self, jobs: Any) -> None:
        """Asked now and then. The service goes on with what it read when it started, whatever the file says
        now: `up` starts it again when the file changed and is right."""
        if self._read is None:
            return
        try:
            self._read()
            problems = 0
        except SettingsError as error:
            problems = len(error.problems)
        if problems and not self._refused:
            self._refused = True
            with jobs.store.transaction() as connection:
                self._record(jobs, connection, REFUSED, {"problems": problems}, {})
        elif not problems and self._refused:
            with jobs.store.transaction() as connection:
                self._now_right(jobs, connection)

    def _now_right(self, jobs: Any, connection: Any) -> None:
        if self._refused:
            self._refused = False
            self._record(jobs, connection, RIGHT_AGAIN, {}, {})

    @staticmethod
    def _record(jobs: Any, connection: Any, kind: str, detail: Dict[str, Any], fields: Dict[str, Any]) -> None:
        jobs._record(connection, HOST, kind, None, jobs.clock(), detail=detail, fields=fields, subject=SUBJECT)


def refused_since(connection: Any) -> Optional[float]:
    """Since when the settings file cannot be used, None while it can."""
    row = connection.execute("SELECT kind, received_at FROM events WHERE kind IN (?, ?) ORDER BY seq DESC LIMIT 1",
                             (REFUSED, RIGHT_AGAIN)).fetchone()
    return row["received_at"] if row and row["kind"] == REFUSED else None


def is_refused(connection: Any) -> bool:
    return refused_since(connection) is not None
