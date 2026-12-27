"""The long copy of the decision record, in a folder the owner names, such as one on another drive.

Two sets of files, `decisions/YYYY-MM.jsonl` and `trace/YYYY-MM.jsonl`, one JSON line for each row. The
files say themselves how far they are, so a drive that was away, or swapped, is caught up on the next copy.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sqlite3
import threading
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from queue_service import decisions, trace

MONTH_FILE = re.compile(r"[0-9]{4}-[0-9]{2}\.jsonl\Z")  # not the "._" files macOS leaves on exFAT
TAIL_BYTES = 1 << 16
FILE_MODE, FOLDER_MODE = 0o600, 0o700

# folder, table, its order, the column that names a row, the time that picks its month, row -> what is written
Stream = Tuple[str, str, str, str, str, Callable[[sqlite3.Row], Dict[str, Any]]]
STREAMS: Tuple[Stream, ...] = (
    ("decisions", "decisions", "n", "event_id", "recorded_at", decisions.to_dict),
    ("trace", "events", "seq", "id", "received_at", trace.event_to_dict),
)


class ArchiveProblem(Exception):
    """Why nothing was copied. Its text is a key of the config's `archive_problems`."""


def archive_path(settings: Mapping[str, Any]) -> Optional[str]:
    given = settings["path"]
    return os.path.normpath(os.path.expanduser(given)) if given else None


def on_a_mounted_drive(path: str) -> bool:
    """False when the nearest mount above `path` is the system disk: an unplugged drive leaves an
    ordinary path behind, and writing there would fill the host's own disk."""
    here = os.path.abspath(path)
    while here != "/":
        if os.path.ismount(here):
            return True
        here = os.path.dirname(here)
    return False


def _last_whole_line(path: str) -> Tuple[Optional[Dict[str, Any]], int]:
    """The last complete line and where it ends. What follows was cut off mid-write."""
    with open(path, "rb") as handle:
        size = handle.seek(0, os.SEEK_END)
        span = TAIL_BYTES
        while True:
            start = max(0, size - span)
            handle.seek(start)
            tail = handle.read(size - start)
            end = tail.rfind(b"\n")
            begin = tail.rfind(b"\n", 0, end) if end > 0 else -1
            if end >= 0 and (begin >= 0 or start == 0):
                try:
                    return json.loads(tail[begin + 1:end]), start + end + 1
                except ValueError:
                    raise ArchiveProblem("unreadable")
            if start == 0:
                return None, 0
            span *= 2


class DecisionArchive:
    def __init__(self, store: Any, path: str, settings: Mapping[str, Any], clock: Callable[[], float],
                 tell: Callable[[str, Dict[str, Any]], None], mounted: Callable[[str], bool] = on_a_mounted_drive) -> None:
        self.store = store
        self.path = path
        self.settings = settings
        self.clock = clock
        self.tell = tell  # (event kind, detail), for the trace
        self.mounted = mounted
        self._failed = 0
        self._status: Dict[str, Any] = {"ok": None, "problem": None, "copied_at": None, "decisions": 0, "trace": 0}

    def status(self) -> Dict[str, Any]:
        return dict(self._status)

    def copy(self) -> bool:
        """Everything new, once. Never raises."""
        try:
            if not self.mounted(self.path):
                raise ArchiveProblem("not_mounted")
            reached = {stream[0]: self._copy_stream(stream) for stream in STREAMS}
        except ArchiveProblem as problem:
            return self._missed(str(problem), "")
        except Exception as error:  # noqa: BLE001 - whatever a drive does, the next copy tries again
            return self._missed("failed", "%s: %s" % (type(error).__name__, error))
        self._failed = 0
        self._status = dict(ok=True, problem=None, copied_at=self.clock(), **reached)
        self._tell_once("archive.resumed", {}, unless_first=True)
        return True

    def _missed(self, key: str, reason: str) -> bool:
        problem = self.settings["problems"][key].format(path=self.path, reason=reason)
        self._failed += 1
        self._status = dict(self._status, ok=False, problem=problem)
        if self._failed >= self.settings["failures_before_told"]:
            self._tell_once("archive.stopped", {"problem": problem})
        return False

    def _tell_once(self, kind: str, detail: Dict[str, Any], unless_first: bool = False) -> None:
        """Only when it is news: the trace itself says what was told last, across restarts too."""
        try:
            with self.store.reading() as connection:
                last = connection.execute("SELECT kind FROM events WHERE kind IN ('archive.stopped', 'archive.resumed')"
                                          " ORDER BY seq DESC LIMIT 1").fetchone()
            if (last["kind"] if last else ("archive.resumed" if unless_first else None)) != kind:
                self.tell(kind, detail)
        except Exception:  # noqa: BLE001 - the status still says it
            pass

    def _copy_stream(self, stream: Stream) -> int:
        folder, table, order, name, at, shape = stream
        directory = os.path.join(self.path, folder)
        os.makedirs(directory, mode=FOLDER_MODE, exist_ok=True)
        newest, reached = self._where_it_stopped(directory, stream)
        while True:
            with self.store.reading() as connection:
                # The names come from STREAMS, never from a caller.
                rows = connection.execute("SELECT * FROM {} WHERE {} > ? ORDER BY {} LIMIT ?".format(table, order, order),
                                          (reached, self.settings["batch_rows"])).fetchall()
            if not rows:
                return reached
            months: List[Tuple[str, List[str]]] = []
            for row in rows:
                month = datetime.datetime.utcfromtimestamp(row[at]).strftime("%Y-%m.jsonl")
                newest = max(newest, month)  # a clock set back never sends a row to an older file
                if not months or months[-1][0] != newest:
                    months.append((newest, []))
                months[-1][1].append(json.dumps(shape(row), sort_keys=True, ensure_ascii=False) + "\n")
            for month, lines in months:
                self._append(os.path.join(directory, month), "".join(lines).encode("utf-8", "replace"))
            reached = rows[-1][order]

    def _where_it_stopped(self, directory: str, stream: Stream) -> Tuple[str, int]:
        _, table, order, name, _, _ = stream
        for month in sorted((entry for entry in os.listdir(directory) if MONTH_FILE.match(entry)), reverse=True):
            path = os.path.join(directory, month)
            last, end = _last_whole_line(path)
            if end < os.path.getsize(path):
                with open(path, "r+b") as handle:
                    handle.truncate(end)
            if last is None:
                continue
            with self.store.reading() as connection:
                row = connection.execute("SELECT {} FROM {} WHERE {} = ?".format(name, table, order),
                                         (last.get(order),)).fetchone()
            if row is None or row[0] != last.get(name):
                raise ArchiveProblem("another_history")
            return month, last[order]
        return "", 0

    @staticmethod
    def _append(path: str, data: bytes) -> None:
        descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, FILE_MODE)
        with os.fdopen(descriptor, "ab") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())

    def run_until(self, stopping: threading.Event) -> None:
        while not stopping.is_set():
            self.copy()
            stopping.wait(self.settings["every_seconds"])

    def start(self, stopping: threading.Event) -> None:
        threading.Thread(target=self.run_until, args=(stopping,), daemon=True, name="decision-archive").start()
