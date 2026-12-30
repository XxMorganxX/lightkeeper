"""Learnings (SPEC, Learnings): taking what a session proposed, counting what is proposed again, and the
owner's keep or dismiss.

A learning is a model's text. It is checked for shape and size and shown to the owner. Nothing here, or anywhere,
puts it into a session's prompt by itself: the one way on is a held job that the owner makes, whose text they have
read, and which writes it into its repository's own instruction file. The trace gets numbers, never the words.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from typing import Any, Dict, Optional, Tuple

from queue_service import modules, validation
from queue_service.body_checks import BodyChecks
from queue_service.errors import ServiceError, render_template
from queue_service.jobs import CANCELLED, FAILED, HELD, REJECTED, JobService
from queue_service.keys import Caller
from queue_service.learnings.schema import item_ref
from queue_service.research import KIND_CODE

NEW, KEPT, DISMISSED = "new", "kept", "dismissed"
STATES = (NEW, KEPT, DISMISSED)
EVENTS = {KEPT: "learnings.kept", DISMISSED: "learnings.dismissed", NEW: "learnings.reopened"}
THIS_PROJECT = "this_project"
SUBMISSION = re.compile(r"ls_[0-9a-f]{24}\Z")
BODY = ("id", "run_id", "session_id", "step", "repo", "learnings")
FIELDS = ("learning", "evidence", "applies_to", "belongs_in")


def words_of(learning: str) -> str:
    """Case, spacing and a last full stop do not count."""
    return " ".join(learning.lower().split()).rstrip(".")


def same_words(learning: str, applies_to: str, repo: Optional[str]) -> str:
    """What two sessions must share for theirs to be one learning."""
    words = words_of(learning)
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
            repos = self._repos(connection)
            return {"learnings": [self._shown(connection, item, repos) for item in shown], "counts": counts}

    @staticmethod
    def _repos(connection: sqlite3.Connection) -> Dict[str, set]:
        """For each rule's words, the repositories it was seen in, whichever of its items saw it."""
        found: Dict[str, set] = {}
        for row in connection.execute("SELECT DISTINCT i.learning, LOWER(s.repo) AS repo FROM learnings_sightings s"
                                      " JOIN learnings_items i ON i.n = s.item_n WHERE s.repo IS NOT NULL"):
            found.setdefault(words_of(row["learning"]), set()).add(row["repo"])
        return found

    def _scope(self, connection: sqlite3.Connection, item: sqlite3.Row) -> Dict[str, Any]:
        row = connection.execute("SELECT scope, kind, step FROM learnings_scopes WHERE item_n = ?", (item["n"],)).fetchone()
        held = dict(row) if row else {"scope": self.settings["suggested_scope"][item["applies_to"]], "kind": None, "step": None}
        return dict(held, confirmed=row is not None and item["state"] == KEPT)

    def _shown(self, connection: sqlite3.Connection, item: sqlite3.Row,
               repos: Optional[Dict[str, set]] = None) -> Dict[str, Any]:
        sightings = connection.execute(
            "SELECT evidence, subject, step, repo, machine, session_id, at FROM learnings_sightings WHERE item_n = ?"
            " ORDER BY at DESC, rowid DESC LIMIT ?", (item["n"], self.settings["sightings_shown"])).fetchall()
        shown = {name: item[name] for name in item.keys() if name != "sha256"}
        seen, proposed = self._counts(connection, item["n"])
        scope = self._scope(connection, item)
        in_repos = len((self._repos(connection) if repos is None else repos).get(words_of(item["learning"]), ()))
        return dict(shown, ref="LN-%d" % item["n"], seen=seen, proposed=proposed, scope=scope, repos=in_repos,
                    suggest_global=scope["scope"] != "global" and in_repos >= self.settings["global_after_repos"],
                    task=self._task(connection, item["n"]),
                    sightings=[dict(row) for row in sightings])

    def _item(self, connection: sqlite3.Connection, number: Any) -> sqlite3.Row:
        n = validation.parse_non_negative_int(str(number))
        item = None if n is None else connection.execute("SELECT * FROM learnings_items WHERE n = ?", (n,)).fetchone()
        if item is None:
            raise ServiceError(404, "learning_not_found")
        return item

    def decide(self, caller: Caller, number: Any, state: str, body: Any = None) -> Dict[str, Any]:
        """The owner's opinion of it, and with Keep, where it holds. Neither gives it to a session."""
        chosen = self._chosen_scope(body) if state == KEPT else None
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            item = self._item(connection, number)
            n = item["n"]
            said = {"was": item["state"]}
            if state == KEPT:
                before = connection.execute("SELECT scope, kind, step FROM learnings_scopes WHERE item_n = ?", (n,)).fetchone()
                scope = chosen or (dict(before) if before else
                                   {"scope": self.settings["suggested_scope"][item["applies_to"]], "kind": None, "step": None})
                if scope["scope"] == "project" and not item["repo"]:
                    raise ServiceError(409, "learning_no_project")
                changed = before is None or dict(before) != scope
                if changed:
                    connection.execute("INSERT OR REPLACE INTO learnings_scopes (item_n, scope, kind, step, decided_by, decided_at)"
                                       " VALUES (?, ?, ?, ?, ?, ?)", (n, scope["scope"], scope["kind"], scope["step"], caller.name, now))
                # Where it holds, never the kind's name: words are not for the trace.
                said.update(scope=scope["scope"], step=scope["step"])
                if changed and item["state"] == KEPT:
                    self._record(connection, caller, "learnings.scoped", n, now, {"scope": scope["scope"], "step": scope["step"]})
            if item["state"] != state:
                decided = (None, None) if state == NEW else (caller.name, now)
                connection.execute("UPDATE learnings_items SET state = ?, decided_by = ?, decided_at = ? WHERE n = ?",
                                   (state,) + decided + (n,))
                self._record(connection, caller, EVENTS[state], n, now, said)
            return {"learning": self._shown(connection, self._item(connection, n))}

    def _chosen_scope(self, body: Any) -> Optional[Dict[str, Any]]:
        """What the owner picked, or None when Keep was pressed with no word about it."""
        given = self._only(body or {}, ("scope", "kind", "step"), "body")
        if all(value is None for value in given.values()):
            return None
        scope = self._one_of(given["scope"], "scope", self.settings["scopes"])
        if (given["kind"] is not None) != (scope == "kind"):
            raise self.jobs._bad("kind", "single_line", min=1, max=self.limits["kind_max"])
        return {"scope": scope,
                "kind": self._line(given["kind"], "kind", self.limits["kind_max"], optional=True),
                "step": None if given["step"] is None else self._one_of(given["step"], "step", self.settings["steps"])}

    # ------------------------------------------------------------------ a task from one

    @staticmethod
    def _task(connection: sqlite3.Connection, n: int) -> Optional[Dict[str, str]]:
        """The latest job made from it, or None."""
        row = connection.execute("SELECT j.id AS job, j.status FROM learnings_tasks t JOIN jobs j ON j.id = t.job_id"
                                 " WHERE t.item_n = ? ORDER BY t.made_at DESC, t.rowid DESC LIMIT 1", (n,)).fetchone()
        return None if row is None else dict(row)

    def _for_task(self, connection: sqlite3.Connection, number: Any) -> sqlite3.Row:
        """The learning, when a job may be made from it: kept for its one project, and no such job open."""
        item = self._item(connection, number)
        scope = self._scope(connection, item)
        if not (scope["confirmed"] and scope["scope"] == "project" and item["repo"]):
            raise ServiceError(409, "learning_not_for_task")
        task = self._task(connection, item["n"])
        if task is not None and task["status"] not in (FAILED, REJECTED, CANCELLED):
            raise ServiceError(409, "learning_task_open")
        return item

    def task_draft(self, number: Any) -> Dict[str, str]:
        """What the owner reads and changes before there is any job. The evidence is left out: it can hold private
        detail, and they can add what they want of it."""
        with self.store.reading() as connection:
            item = self._for_task(connection, number)
        words = self.settings["task"]
        # One line, so that nothing in it can pass for a part of the order.
        rule = " ".join(item["learning"].split())
        return {"repo": item["repo"], "title": render_template(words["title"], {"ref": "LN-%d" % item["n"]}),
                "prompt": render_template(words["order"], {"rule": rule})}

    def make_task(self, caller: Caller, number: Any, body: Any) -> Dict[str, Any]:
        """An ordinary job, held until the owner starts it. Its result is read and accepted like any other."""
        given = self._only(body, ("prompt",), "body")
        prompt = self._text(given["prompt"], "prompt", self.config["limits"]["prompt_max"])
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            item = self._for_task(connection, number)
            n, ref = item["n"], item_ref(item["n"])
            title = render_template(self.settings["task"]["title"], {"ref": "LN-%d" % n})
            # Saved on hold for the owner's own press: triage never releases it.
            job = self.jobs._insert_job(connection, caller, now, status=HELD, kind=KIND_CODE, title=title, prompt=prompt,
                                        repo=item["repo"], base_branch=None, pin_machine=None, task_ref=ref,
                                        manual_release=1)
            self.jobs._record(connection, caller, "job.enqueued", job, now, detail={
                "status": job["status"], "hold_exempt": False, "repo": job["repo"], "base_branch": None,
                "pin_machine": None, "task_ref": ref, "kind": KIND_CODE, "manual_release": True})
            connection.execute("INSERT INTO learnings_tasks (job_id, item_n, made_by, made_at) VALUES (?, ?, ?, ?)",
                               (job["id"], n, caller.name, now))
            self._record(connection, caller, "learnings.task_made", n, now, {"job": job["id"]})
            return {"job": self.jobs._job_dict(job, now), "learning": self._shown(connection, self._item(connection, n))}

    def _record(self, connection: sqlite3.Connection, caller: Caller, kind: str, n: int, now: float,
                detail: Dict[str, Any]) -> None:
        self.jobs._record(connection, caller, kind, None, now, detail=dict(detail, ref=item_ref(n)),
                          fields={"ref": "LN-%d" % n}, subject=item_ref(n))
