"""What the lanes of one worker share (SPEC, The worker): whose turn it is to ask for work, and what
is at work. A lane is a thread that does one thing at a time.
"""

from __future__ import annotations

import os
import shutil
import threading
from contextlib import contextmanager
from typing import Any, Iterator, Set


class Asking:
    """One lane at a time asks the service for work and does the housekeeping before it. The
    lane that is given something gives the turn up, and the next free lane takes it."""

    def __init__(self) -> None:
        self._turn = threading.Lock()
        self._lane = threading.local()

    @property
    def is_mine(self) -> bool:
        return getattr(self._lane, "asking", False)

    def give_up(self) -> None:
        """Nothing for a lane that is not asking, so whoever is given work may always say so."""
        if self.is_mine:
            self._lane.asking = False
            self._turn.release()

    def __enter__(self) -> "Asking":
        self._turn.acquire()
        self._lane.asking = True
        return self

    def __exit__(self, *_: Any) -> None:
        self.give_up()


class AtWork:
    """The jobs and runs some lane has in hand. The housekeeping leaves their files, reports and
    worktrees alone: the lane that has them does that itself."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ids: Set[str] = set()

    @contextmanager
    def on(self, work_id: str) -> Iterator[None]:
        with self._lock:
            self._ids.add(work_id)
        try:
            yield
        finally:
            with self._lock:
                self._ids.discard(work_id)

    def __contains__(self, work_id: Any) -> bool:
        with self._lock:
            return work_id in self._ids

    def remove_leftover_copies(self, folder: str, prefix: str) -> None:
        """Every `<prefix><id>…` in `folder` whose run is over. A copy is made only after its run is
        at work, so one that is being made is never taken for a leftover."""
        try:
            names = [name for name in os.listdir(folder) if name.startswith(prefix)]
        except OSError:
            return
        for name in names:
            with self._lock:
                in_hand = any(name.startswith(prefix + work_id) for work_id in self._ids)
            if not in_hand:
                shutil.rmtree(os.path.join(folder, name), ignore_errors=True)
