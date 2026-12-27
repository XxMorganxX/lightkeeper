"""Live output: a running round's transcript lines, kept while the round runs so the
page can show them before the transcript is uploaded.

Files live at <state dir>/live/<job id>/a<attempt>-r<round>.jsonl, built and checked the same
way as transcript paths. A file only ever grows, by whole lines, and is removed once the round's
transcript is stored: this is a copy for watching, never the record.
"""
from __future__ import annotations

import os
from typing import Tuple

from queue_service import validation
from queue_service.store import PRIVATE_FILE_MODE, make_private_dir

NEWLINE = b"\n"


class LiveFiles:
    def __init__(self, root_dir: str) -> None:
        self.root_dir = os.path.realpath(root_dir)
        make_private_dir(self.root_dir)

    def path_for(self, job_id: str, attempt: int, round_number: int) -> str:
        if not validation.is_job_id(job_id):
            raise ValueError("job id is not jb_ + 12 hex")
        if not (validation.is_non_negative_int(attempt) and validation.is_non_negative_int(round_number)):
            raise ValueError("attempt and round must be non-negative integers")
        path = os.path.join(self.root_dir, job_id, "a{}-r{}.jsonl".format(attempt, round_number))
        if os.path.commonpath([self.root_dir, os.path.realpath(path)]) != self.root_dir:
            raise ValueError("live output path escapes the live folder")
        return path

    @staticmethod
    def size(path: str) -> int:
        try:
            return os.path.getsize(path)
        except OSError:
            return 0

    def append(self, path: str, data: bytes) -> int:
        """Add `data` to the end and answer the new size. Callers hold the store's write lock."""
        make_private_dir(os.path.dirname(path))
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, PRIVATE_FILE_MODE)
        with os.fdopen(descriptor, "ab") as handle:
            handle.write(data)
            handle.flush()
            return handle.tell()

    @staticmethod
    def remove(path: str) -> None:
        try:
            os.unlink(path)
        except OSError:
            pass


def read_whole_lines(path: str, after: int, limit: int) -> Tuple[bytes, int]:
    """The whole lines that start at byte `after`, about `limit` bytes of them, and the file's
    size. A line is never cut: one that is longer than `limit` comes whole, and a last line
    still being written (no newline yet) is left for the next read."""
    try:
        with open(path, "rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            if after >= size:
                return b"", size
            handle.seek(after)
            data = handle.read(limit)
            if not data.endswith(NEWLINE):
                cut = data.rfind(NEWLINE)
                if cut >= 0:
                    data = data[: cut + 1]
                else:
                    data += handle.readline()
                    if not data.endswith(NEWLINE):
                        data = b""
            return data, size
    except OSError:
        return b"", 0
