"""Live output: posts a session transcript's new whole lines while its turn runs,
so the page can show the run as it happens.

It reads the file the transcript upload reads and nothing else. It is for watching only: an
error here is never the round's. An unreachable service is tried again on the next tick; a
refusal (the job is no longer running, or no longer ours) ends the posting for the round.
The record stays the transcript uploaded when the round ends.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Optional

from .service_client import ServiceError, ServiceUnreachable

log = logging.getLogger(__name__)

NEWLINE = b"\n"
# One tick sends at most this many chunks, so a long backlog (a resumed session) cannot hold
# the thread past the end of a turn.
CHUNKS_PER_TICK = 64


class LiveOutputTail(threading.Thread):
    def __init__(self, client: Any, job_id: str, round_number: int, find_path: Callable[[], Optional[str]],
                 interval_seconds: float, chunk_bytes: int, post_max_bytes: int, **execution):
        super().__init__(daemon=True, name="live-output")
        self._client = client
        self._execution = execution
        self._job_id = job_id
        self._round = round_number
        self._find_path = find_path
        self._interval = interval_seconds
        self._chunk_bytes = max(1, int(chunk_bytes))
        self._post_max_bytes = max(self._chunk_bytes, int(post_max_bytes))
        self._halt = threading.Event()
        self._path: Optional[str] = None
        self._offset = 0
        self._ended = False

    def run(self) -> None:
        while not self._halt.wait(self._interval):
            self.send_new()

    def halt(self) -> None:
        """Stop the timer and send what the turn wrote last."""
        self._halt.set()
        if self.is_alive():
            self.join()
        self.send_new()

    def send_new(self) -> None:
        try:
            self._send_new()
        except Exception:  # noqa: BLE001 - watching must never cost a run anything
            log.exception("live output failed")

    def _send_new(self) -> None:
        if self._ended:
            return
        if self._path is None:
            self._path = self._find_path()  # known once the session's first hook has fired
        path = self._path
        if path is None:
            return
        for _ in range(CHUNKS_PER_TICK):
            data = self._next_lines(path)
            if not data:
                return
            try:
                answer = self._client.post_live(self._job_id, self._round, self._offset, data, **self._execution)
            except ServiceUnreachable:
                return
            except ServiceError:
                self._ended = True
                return
            size = answer.get("size") if isinstance(answer, dict) else None
            if not isinstance(size, int) or isinstance(size, bool) or size < 0:
                self._ended = True
                return
            self._offset = size  # the service says where its copy ends; send from there

    def _next_lines(self, path: str) -> bytes:
        """Whole lines from the offset, about one chunk of them. A line longer than a chunk
        comes whole; one longer than a post may be ends the posting."""
        try:
            with open(path, "rb") as handle:
                handle.seek(self._offset)
                data = handle.read(self._chunk_bytes)
                if not data or data.endswith(NEWLINE):
                    return data
                cut = data.rfind(NEWLINE)
                if cut >= 0:
                    return data[: cut + 1]
                data += handle.readline(self._post_max_bytes - len(data) + 1)
        except OSError:
            return b""
        if data.endswith(NEWLINE) and len(data) <= self._post_max_bytes:
            return data
        if len(data) > self._post_max_bytes:
            self._ended = True
        return b""  # else: the line is still being written
