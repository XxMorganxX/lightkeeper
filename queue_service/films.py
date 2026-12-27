"""Films (SPEC, Films): the storyboard and the mp4 made for a subject, or why there is none.

Kept by subject, so a scout task and later a research plan share one store and one player. Both
halves are written once. A worker may write only for a subject it is working on now.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from typing import Any, Dict, Optional

from queue_service import validation
from queue_service.errors import ServiceError
from queue_service.keys import Caller

SCOUT_TASK, RESEARCH_PLAN = "scout_task", "research_plan"
# A plan's film is kept by its job and attempt, since each attempt has its own report.
PLAN_ID = re.compile(r"(jb_[0-9a-f]{12})-([1-9][0-9]{0,5})\Z")
MADE, SKIPPED = "made", "skipped"
SUBJECT_ID = re.compile(r"[A-Za-z0-9_-]{1,60}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
RECORD_FIELDS = ("outcome", "note", "subject_sha256", "storyboard", "seconds", "model")


class Video(bytes):
    """An answer the server sends as a video and not as a transcript."""
    content_type = "video/mp4"


class Films:
    def __init__(self, jobs: Any, scouts: Any) -> None:
        self.jobs = jobs
        self.settings = jobs.config["films"]
        # Who may write a film of each kind of subject: raises when this caller may not, now.
        self.owners = {SCOUT_TASK: scouts.require_film_owner, RESEARCH_PLAN: self._require_plan_owner}

    def _subject(self, kind: Any, subject_id: Any) -> None:
        if kind not in self.owners or not isinstance(subject_id, str) or not SUBJECT_ID.match(subject_id):
            raise ServiceError(404, "film_not_found")

    def _require_plan_owner(self, connection: sqlite3.Connection, caller: Caller, subject_id: str) -> None:
        """A plan's film is written by the machine that researched it, while the owner may still look
        at the plan: it is made after the report, so there is no lease to hold."""
        match = PLAN_ID.match(subject_id)
        if match is None:
            raise ServiceError(404, "film_not_found")
        job = self.jobs._load(connection, match.group(1))
        self.jobs._require_owner(connection, caller, job)
        if job["attempt"] != int(match.group(2)) or self.jobs._stored_report(connection, job["id"], job["attempt"]) is None:
            raise ServiceError(404, "film_not_found")
        self.jobs._require_status(job, ("reported", "planned", "rejected"))

    def of_plan(self, job_id: str, attempt: int) -> Optional[Dict[str, Any]]:
        with self.jobs.store.reading() as connection:
            return self.shown(connection, RESEARCH_PLAN, "%s-%d" % (job_id, attempt))

    def _row(self, connection: sqlite3.Connection, table: str, kind: str, subject_id: str) -> Optional[sqlite3.Row]:
        return connection.execute("SELECT * FROM {} WHERE subject_kind = ? AND subject_id = ?".format(table),
                                  (kind, subject_id)).fetchone()

    def _path(self, kind: str, subject_id: str) -> str:
        # Both parts matched a pattern with no dot and no slash, so neither can leave the folder.
        return os.path.join(self.jobs.transcript_files.root_dir, "films", kind, subject_id + ".mp4")

    def store_video(self, caller: Caller, kind: Any, subject_id: Any, data: bytes) -> Dict[str, Any]:
        self._subject(kind, subject_id)
        if data[4:8] != b"ftyp":
            raise ServiceError(400, "film_not_mp4")
        digest = hashlib.sha256(data).hexdigest()
        with self.jobs.store.transaction() as connection:
            self.owners[kind](connection, caller, subject_id)
            row = self._row(connection, "film_videos", kind, subject_id)
            if row is not None and row["sha256"] != digest:
                raise ServiceError(409, "record_conflict")
            if row is None:
                self.jobs.transcript_files.write(self._path(kind, subject_id), data)
                connection.execute("INSERT INTO film_videos VALUES (?, ?, ?, ?, ?, ?)",
                                   (kind, subject_id, len(data), digest, caller.machine, self.jobs.clock()))
        return {"stored": {"bytes": len(data), "sha256": digest}}

    def store_record(self, caller: Caller, kind: Any, subject_id: Any, body: Any) -> Dict[str, Any]:
        self._subject(kind, subject_id)
        if not isinstance(body, dict) or set(body) - set(RECORD_FIELDS):
            raise self.jobs._bad("body", "one_of", values=", ".join(RECORD_FIELDS))
        given = {field: body.get(field) for field in RECORD_FIELDS}
        if given["outcome"] not in (MADE, SKIPPED):
            raise self.jobs._bad("outcome", "one_of", values=", ".join((MADE, SKIPPED)))
        for field in ("note", "model"):
            if given[field] is not None and not validation.is_single_line_text(given[field], 1, self.settings["note_max"]):
                raise self.jobs._bad(field, "single_line", min=1, max=self.settings["note_max"])
        if given["outcome"] == SKIPPED and given["note"] is None:
            raise self.jobs._bad("note", "single_line", min=1, max=self.settings["note_max"])
        if not isinstance(given["subject_sha256"], str) or not SHA256.match(given["subject_sha256"]):
            raise self.jobs._bad("subject_sha256", "head_sha")
        if given["seconds"] is not None and not validation.is_non_negative_number(given["seconds"]):
            raise self.jobs._bad("seconds", "non_negative_number")
        board = given["storyboard"]
        if board is not None and not isinstance(board, dict) or (board is None and given["outcome"] == MADE):
            raise self.jobs._bad("storyboard", "one_of", values="{...}")
        text = json.dumps(given, sort_keys=True, allow_nan=False)
        now = self.jobs.clock()
        with self.jobs.store.transaction() as connection:
            self.owners[kind](connection, caller, subject_id)
            row = self._row(connection, "films", kind, subject_id)
            if row is not None and row["body"] != text:
                raise ServiceError(409, "record_conflict")
            if given["outcome"] == MADE and self._row(connection, "film_videos", kind, subject_id) is None:
                raise ServiceError(409, "film_has_no_video")
            if row is None:
                connection.execute("INSERT INTO films VALUES (?, ?, ?, ?, ?, ?)",
                                   (kind, subject_id, given["subject_sha256"], given["outcome"], text, now))
                self.jobs._record(connection, caller, "film." + given["outcome"], None, now,
                                  detail=dict(given, subject_kind=kind, subject_id=subject_id),
                                  fields={"subject": subject_id, "note": given["note"] or "-",
                                          "seconds": round(given["seconds"] or 0)})
            return {"film": self.shown(connection, kind, subject_id)}

    def shown(self, connection: sqlite3.Connection, kind: str, subject_id: str) -> Optional[Dict[str, Any]]:
        """What a list says about a film: enough to show a player or the reason there is none."""
        row = self._row(connection, "films", kind, subject_id)
        if row is None:
            return None
        body = json.loads(row["body"])
        return {"outcome": row["outcome"], "note": body["note"], "seconds": body["seconds"], "model": body["model"],
                "subject_sha256": row["subject_sha256"], "stored_at": row["stored_at"]}

    def read(self, kind: Any, subject_id: Any) -> Dict[str, Any]:
        self._subject(kind, subject_id)
        with self.jobs.store.reading() as connection:
            row = self._row(connection, "films", kind, subject_id)
            if row is None:
                raise ServiceError(404, "film_not_found")
            return {"film": dict(json.loads(row["body"]), subject_kind=kind, subject_id=subject_id,
                                 stored_at=row["stored_at"])}

    def read_video(self, kind: Any, subject_id: Any) -> Video:
        self._subject(kind, subject_id)
        with self.jobs.store.reading() as connection:
            if self._row(connection, "film_videos", kind, subject_id) is None:
                raise ServiceError(404, "film_not_found")
        return Video(self.jobs.transcript_files.read(self._path(kind, subject_id)))
