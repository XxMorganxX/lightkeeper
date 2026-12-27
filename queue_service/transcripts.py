"""Run transcripts: one file per job, attempt and round, never overwritten.

Files live at <state dir>/transcripts/<job id>/a<attempt>-r<round>.jsonl. The job id is checked
against `jb_` + 12 hex before any path is built, and the final path is checked to sit inside
the transcripts folder, so a request can never name a file elsewhere.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
from typing import Any, Dict, List, Optional

from queue_service import validation
from queue_service.store import PRIVATE_FILE_MODE, make_private_dir


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TranscriptFiles:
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
            raise ValueError("transcript path escapes the transcripts folder")
        return path

    def write(self, path: str, data: bytes) -> None:
        """Write through a private temp file and rename, so a reader never sees half a file."""
        make_private_dir(os.path.dirname(path))
        temporary = path + ".partial"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, PRIVATE_FILE_MODE)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            if os.path.exists(temporary):
                os.unlink(temporary)
            raise
        os.chmod(temporary, PRIVATE_FILE_MODE)
        os.replace(temporary, path)

    def read(self, path: str) -> bytes:
        with open(path, "rb") as handle:
            return handle.read()


def find(connection: sqlite3.Connection, job_id: str, attempt: int, round_number: int) -> Optional[sqlite3.Row]:
    return connection.execute("SELECT * FROM transcripts WHERE job_id = ? AND attempt = ? AND round = ?",
                              (job_id, attempt, round_number)).fetchone()


def insert(connection: sqlite3.Connection, job_id: str, attempt: int, round_number: int, session_id: str,
           size: int, digest: str, stored_at: float) -> None:
    connection.execute(
        "INSERT INTO transcripts (job_id, attempt, round, session_id, bytes, sha256, stored_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (job_id, attempt, round_number, session_id, size, digest, stored_at),
    )


def list_for_job(connection: sqlite3.Connection, job_id: str) -> List[Dict[str, Any]]:
    rows = connection.execute(
        "SELECT attempt, round, session_id, bytes, sha256, stored_at FROM transcripts WHERE job_id = ?"
        " ORDER BY attempt, round", (job_id,)
    )
    return [dict(row) for row in rows]


def latest(connection: sqlite3.Connection, job_id: str, attempt: Optional[int],
           round_number: Optional[int]) -> Optional[sqlite3.Row]:
    clauses = ["job_id = ?"]
    parameters: List[Any] = [job_id]
    if attempt is not None:
        clauses.append("attempt = ?")
        parameters.append(attempt)
    if round_number is not None:
        clauses.append("round = ?")
        parameters.append(round_number)
    query = "SELECT * FROM transcripts WHERE {} ORDER BY attempt DESC, round DESC LIMIT 1".format(" AND ".join(clauses))
    return connection.execute(query, parameters).fetchone()
