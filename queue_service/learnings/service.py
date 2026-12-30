"""Learnings (SPEC, Learnings): taking what a session proposed, counting what is proposed again, and the
owner's keep or dismiss.

A learning is a model's text. It is checked for shape and size, shown to the owner, and goes no further: nothing
here, or anywhere, reads it back into a prompt. The trace gets numbers, never the words.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from typing import Any, Dict, Optional, Tuple

from queue_service import modules, validation
from queue_service.body_checks import BodyChecks
from queue_service.errors import ServiceError
from queue_service.jobs import JobService
from queue_service.keys import Caller
from queue_service.learnings.schema import item_ref

NEW, KEPT, DISMISSED = "new", "kept", "dismissed"
STATES = (NEW, KEPT, DISMISSED)
EVENTS = {KEPT: "learnings.kept", DISMISSED: "learnings.dismissed", NEW: "learnings.reopened"}
THIS_PROJECT = "this_project"
SUBMISSION = re.compile(r"ls_[0-9a-f]{24}\Z")
BODY = ("id", "run_id", "session_id", "step", "repo", "learnings")
FIELDS = ("learning", "evidence", "applies_to", "belongs_in")


def same_words(learning: str, applies_to: str, repo: Optional[str]) -> str:
    """What two sessions must share for theirs to be one learning. Case, spacing and a last full stop do not count."""
    words = " ".join(learning.lower().split()).rstrip(".")
    where = (repo or "").lower() if applies_to == THIS_PROJECT else ""
    return hashlib.sha256(json.dumps([words, applies_to, where]).encode("utf-8")).hexdigest()


class Learnings(BodyChecks):
    def __init__(self, jobs: JobService) -> None:
        self.jobs = jobs
        self.store = jobs.store
        self.config = jobs.config
        self.settings = jobs.config["learnings"]
        self.limits = self.settings["limits"]

    # ------------------------------------------------------------------ from a machine

    def propose(self, caller: Caller, body: Any) -> Dict[str, Any]:
        given = self._only(body, BODY, "body")
        if not isinstance(given["id"], str) or not SUBMISSION.match(given["id"]):
            raise self.jobs._bad("id", "single_line", min=27, max=27)
        session_id = self._line(given["session_id"], "session_id", self.limits["session_id_max"])
        step = self._line(given["step"], "step", self.limits["step_max"])
        repo = self._repo(given["repo"], "repo")
        proposed = []
        for entry in self._list(given["learnings"], "learnings", 1, self.limits["per_session_max"]):
            entry = self._only(entry, FIELDS, "learnings")
            proposed.append({"learning": self._text(entry["learning"], "learning", self.limits["learning_max"]),
                             "evidence": self._text(entry["evidence"], "evidence", self.limits["evidence_max"]),
                             "applies_to": self._one_of(entry["applies_to"], "applies_to", self.settings["applies_to"]),
                             "belongs_in": self._one_of(entry["belongs_in"], "belongs_in", self.settings["belongs_in"])})
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            subject, repo = self._came_from(connection, caller, given["run_id"], repo)
            numbers = []
            for entry in proposed:
                n = self._add(connection, entry, repo, now)
                # The same submission again, after an answer was lost, adds nothing.
                added = connection.execute(
                    "INSERT OR IGNORE INTO learnings_sightings (submission, item_n, evidence, subject, step, repo, machine,"
                    " session_id, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (given["id"], n, entry["evidence"], subject, step, repo, caller.machine, session_id, now)).rowcount
                if added:
                    connection.execute("UPDATE learnings_items SET last_at = ? WHERE n = ?", (now, n))
                    seen = self._counts(connection, n)[0]
                    self._record(connection, caller, "learnings.proposed", n, now,
                                 {"from": subject, "step": step, "seen": seen, "applies_to": entry["applies_to"],
                                  "belongs_in": entry["belongs_in"]})
                numbers.append(n)
        return {"learnings": numbers}

    @staticmethod
    def _came_from(connection: sqlite3.Connection, caller: Caller, run_id: Any, repo: Optional[str]):
        """(the ref of the work the session did, its repo). Only work this machine had: it may be over by now."""
        if isinstance(run_id, str):
            job = connection.execute("SELECT j.id, j.repo FROM jobs j WHERE j.id = ? AND EXISTS (SELECT 1 FROM claims c"
                                     " WHERE c.job_id = j.id AND c.machine = ?)", (run_id, caller.machine)).fetchone()
            if job is not None:
                return job["id"], job["repo"]
            if connection.execute("SELECT 1 FROM scout_runs WHERE id = ? AND machine = ?", (run_id, caller.machine)).fetchone():
                return "scouts:" + run_id, repo
            subject = modules.run_subject(connection, run_id, caller.machine)
            if subject is not None:
                return subject, repo
        raise ServiceError(404, "learning_run_unknown")

    @staticmethod
    def _add(connection: sqlite3.Connection, entry: Dict[str, Any], repo: Optional[str], now: float) -> int:
        digest = same_words(entry["learning"], entry["applies_to"], repo)
        connection.execute(
            "INSERT OR IGNORE INTO learnings_items (sha256, learning, applies_to, belongs_in, repo, state, first_at, last_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (digest, entry["learning"], entry["applies_to"], entry["belongs_in"], repo, NEW, now, now))
        return connection.execute("SELECT n FROM learnings_items WHERE sha256 = ?", (digest,)).fetchone()["n"]

    @staticmethod
    def _counts(connection: sqlite3.Connection, n: int) -> Tuple[int, int]:
        """(how many pieces of work met it, how often it was proposed). One run with repair steps is one run."""
        return tuple(connection.execute(
            "SELECT COUNT(DISTINCT subject), COUNT(*) FROM learnings_sightings WHERE item_n = ?", (n,)).fetchone())

    # ------------------------------------------------------------------ the owner

    def read(self) -> Dict[str, Any]:
        with self.store.reading() as connection:
            counts = dict.fromkeys(STATES, 0)
            counts.update({row["state"]: row["c"] for row in
                           connection.execute("SELECT state, COUNT(*) AS c FROM learnings_items GROUP BY state")})
            shown = []
            for state in STATES:
                shown += connection.execute("SELECT * FROM learnings_items WHERE state = ? ORDER BY last_at DESC, n DESC LIMIT ?",
                                            (state, self.settings["shown"])).fetchall()
            return {"learnings": [self._shown(connection, item) for item in shown], "counts": counts}

    def _shown(self, connection: sqlite3.Connection, item: sqlite3.Row) -> Dict[str, Any]:
        sightings = connection.execute(
            "SELECT evidence, subject, step, repo, machine, session_id, at FROM learnings_sightings WHERE item_n = ?"
            " ORDER BY at DESC, rowid DESC LIMIT ?", (item["n"], self.settings["sightings_shown"])).fetchall()
        shown = {name: item[name] for name in item.keys() if name != "sha256"}
        seen, proposed = self._counts(connection, item["n"])
        return dict(shown, ref="LN-%d" % item["n"], seen=seen, proposed=proposed,
                    sightings=[dict(row) for row in sightings])

    def decide(self, caller: Caller, number: Any, state: str) -> Dict[str, Any]:
        """The owner's opinion of it. It changes where the learning is listed, and nothing else."""
        n = validation.parse_non_negative_int(str(number))
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            item = None if n is None else connection.execute("SELECT * FROM learnings_items WHERE n = ?", (n,)).fetchone()
            if item is None:
                raise ServiceError(404, "learning_not_found")
            if item["state"] != state:
                decided = (None, None) if state == NEW else (caller.name, now)
                connection.execute("UPDATE learnings_items SET state = ?, decided_by = ?, decided_at = ? WHERE n = ?",
                                   (state,) + decided + (n,))
                self._record(connection, caller, EVENTS[state], n, now, {"was": item["state"]})
            return {"learning": self._shown(connection, connection.execute(
                "SELECT * FROM learnings_items WHERE n = ?", (n,)).fetchone())}

    def _record(self, connection: sqlite3.Connection, caller: Caller, kind: str, n: int, now: float,
                detail: Dict[str, Any]) -> None:
        self.jobs._record(connection, caller, kind, None, now, detail=dict(detail, ref=item_ref(n)),
                          fields={"ref": "LN-%d" % n}, subject=item_ref(n))
