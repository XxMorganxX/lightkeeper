"""The task sources: what a connector may do with its own tasks, and what the owner decides about them.

A source offers, changes and takes back. It never starts, approves or accepts anything, and what it says about work
under way changes nothing there. Every rule is here; the calls are in routes.py.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from queue_service import preflight, task_checks
from queue_service import keys, task_dispositions, validation
from queue_service.body_checks import BodyChecks
from queue_service.errors import ServiceError, missing_field
from queue_service.keys import TRIAGER, Caller, KeyRegistry
from queue_service.task_sources import board, news, schema
from queue_service.task_sources.order import order, revision
from queue_service.task_sources.schema import CLOSED, EVERY_REPO, FOLLOW_UPS, MAY_START, NEVER, OPEN, TRIAGE, WITHDRAWN, full_ref, span
from queue_service.task_sources.shape import TaskShape

DAY = 86400
CHANGES = ("task_sources.offered", "task_sources.changed", "task_sources.withdrawn", "task_sources.closed",
           "task_sources.task_trouble")
NO_PRIORITY = 5
START_SETTINGS = {"paused": False, "triage": NEVER, "repos": EVERY_REPO}


NOTE_MAX = 400


def _line(evidence: Any) -> str:
    return " ".join(str(evidence or "").split())[:NOTE_MAX]


def _asked_for(prompt: str) -> str:
    """The part of an order that says what to do, without the background under it."""
    return prompt.split("\n## Background\n")[0].strip()


class TaskSources(BodyChecks):
    def __init__(self, jobs: Any) -> None:
        self.jobs = jobs
        self.store = jobs.store
        self.config = jobs.config
        self.settings = jobs.config["task_sources"]
        self.shape = TaskShape(jobs)
        self.keys = KeyRegistry(jobs.store, jobs.config, jobs.clock)

    # ------------------------------------------------------------------ helpers

    def _record(self, connection: sqlite3.Connection, caller: Caller, what: str, now: float, detail: Dict[str, Any],
                subject: str, job: Optional[sqlite3.Row] = None, **fields: Any) -> None:
        self.jobs._record(connection, caller, "task_sources." + what, job, now, detail=detail, fields=fields, subject=subject)

    def _source(self, connection: sqlite3.Connection, source: str) -> sqlite3.Row:
        row = board.source_row(connection, source)
        if row is None:
            raise ServiceError(404, "source_not_found", {"source": source})
        return row

    def _task(self, connection: sqlite3.Connection, source: str, ref: str) -> sqlite3.Row:
        self._source(connection, source)
        row = board.task_row(connection, full_ref(source, ref))
        if row is None:
            raise ServiceError(404, "task_not_found", {"ref": ref})
        return row

    def _set_task(self, connection: sqlite3.Connection, row: sqlite3.Row, **changes: Any) -> sqlite3.Row:
        connection.execute("UPDATE task_sources_tasks SET %s WHERE source = ? AND ref = ?" % ", ".join(
            "%s = ?" % column for column in changes), list(changes.values()) + [row["source"], row["ref"]])
        return board.task_row(connection, full_ref(row["source"], row["ref"]))

    def _set_source(self, connection: sqlite3.Connection, source: str, **changes: Any) -> sqlite3.Row:
        connection.execute("UPDATE task_sources_list SET %s WHERE id = ?" % ", ".join("%s = ?" % column for column in changes),
                           list(changes.values()) + [source])
        return board.source_row(connection, source)

    # ------------------------------------------------------------------ the source's own calls

    def _own(self, connection: sqlite3.Connection, caller: Caller, source: str, now: float) -> sqlite3.Row:
        """The source this key speaks for. A key is made by the owner, so its first call puts its source on the list,
        with settings that let nothing start by itself."""
        if caller.source != source:
            raise ServiceError(403, "not_this_source")
        row = board.source_row(connection, source)
        if row is None:
            row = self._add(connection, caller, source, source, now)
        if row["removed_at"] is not None:
            raise ServiceError(409, "source_removed", {"source": source})
        if row["last_seen_at"] is None or now - row["last_seen_at"] >= self.settings["seen_every_seconds"]:
            row = self._set_source(connection, source, last_seen_at=now)
        return row

    def sync(self, caller: Caller, source: str, body: Any) -> Dict[str, Any]:
        """Every task in the list is offered, changed or closed on its own: one that is refused stops no other."""
        given = self._only(body, ("tasks", "complete", "allow_empty"), "body")
        if given["tasks"] is None:
            raise missing_field("tasks")
        listed = self._list(given["tasks"], "tasks", 0, self.settings["sync_tasks_max"])
        complete = given["complete"] is not None and self._boolean(given["complete"], "complete")
        allow_empty = given["allow_empty"] is not None and self._boolean(given["allow_empty"], "allow_empty")
        if complete and not listed and not allow_empty:
            raise ServiceError(400, "empty_sync")
        tasks, refused = self._read_tasks(caller, listed)
        answer: Dict[str, Any] = {"accepted": [], "changed": [], "unchanged": 0, "withdrawn": [], "refused": refused}
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            row = self._own(connection, caller, source, now)
            if json.loads(row["settings"])["paused"]:
                raise ServiceError(409, "source_paused", {"source": row["name"]})
            for task in tasks:
                outcome = self._offer(connection, caller, source, task, now)
                if outcome == "unchanged":
                    answer["unchanged"] += 1
                else:
                    answer[outcome].append(task["ref"])
            if complete:
                kept = {task["ref"] for task in tasks} | {item["ref"] for item in refused}
                for old in connection.execute("SELECT * FROM task_sources_tasks WHERE source = ? AND offer = ? ORDER BY ref",
                                              (source, OPEN)).fetchall():
                    if old["ref"] not in kept:
                        self._take_back(connection, caller, old, WITHDRAWN, "withdrawn", now)
                        answer["withdrawn"].append(old["ref"])
            self._require_room(connection, source, now)
            if answer["accepted"]:
                keys.require_day_room(connection, caller, now)
            self._set_source(connection, source, last_sync_at=now, last_seen_at=now, refused=json.dumps(
                [dict(item, at=now) for item in refused[: self.settings["refused_kept"]]]))
        return answer

    def _read_tasks(self, caller: Caller, listed: List[Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        tasks: List[Dict[str, Any]] = []
        refused: List[Dict[str, Any]] = []
        seen = set()
        for given in listed:
            ref = given.get("ref") if isinstance(given, dict) else None
            try:
                if not isinstance(given, dict):
                    raise self.jobs._bad("task", "not_an_object")
                task = self.shape.task(given)
                if ref in seen:
                    raise self.jobs._bad("ref", "same_ref_twice")
                if task["repo"] and not task["closed"] and not caller.may_use(task["repo"]):
                    raise self.jobs._bad("repo", "repo_not_for_key")
                tasks.append(task)
            except ServiceError as error:
                shown = ref[:80].encode("utf-8", "replace").decode("utf-8") if isinstance(ref, str) else None
                refused.append({"ref": shown, "field": error.details["field"], "reason": error.details["reason"]})
            if isinstance(ref, str):
                seen.add(ref)
        return tasks, refused

    def _offer(self, connection: sqlite3.Connection, caller: Caller, source: str, task: Dict[str, Any], now: float) -> str:
        ref = full_ref(source, task["ref"])
        old = board.task_row(connection, ref)
        if task["closed"]:
            if old is None or old["offer"] == CLOSED:
                return "unchanged"  # finished before it was ever offered: nothing to decide on
            self._take_back(connection, caller, old, CLOSED, "closed", now)
            return "changed"
        digest, text = revision(task), json.dumps(task, sort_keys=True)
        said = {"task_ref": ref, "revision": digest, "title": task["title"], "repo": task["repo"]}
        if old is None:
            connection.execute(
                "INSERT INTO task_sources_tasks (source, ref, revision, body, offer, first_seen_at, offered_at, changed_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (source, task["ref"], digest, text, OPEN, now, now, now))
            outcome, what = "accepted", "offered"
        elif old["offer"] != OPEN:
            # Offered anew: what was finished or approved before was another time round. What you declined stays declined.
            self._set_task(connection, old, revision=digest, body=text, offer=OPEN, offered_at=now, changed_at=now,
                           finished_at=None)
            outcome, what, said["again"] = "accepted", "offered", True
        else:
            before = json.loads(old["body"])
            fields = sorted(field for field in task if field != "updated_at" and task[field] != before.get(field))
            if not fields:
                if task["updated_at"] != before["updated_at"]:
                    self._set_task(connection, old, body=text)  # it only sorts the list, so it is no event
                return "unchanged"
            changes: Dict[str, Any] = {"revision": digest, "body": text, "changed_at": now}
            if digest != old["revision"]:
                changes["finished_at"] = None  # it asks for something else now
            row = self._set_task(connection, old, **changes)
            outcome, what, said["fields"] = "changed", "changed", fields
            if digest != old["revision"]:
                said["previous_revision"] = old["revision"]
        connection.execute("INSERT OR IGNORE INTO task_sources_versions (source, ref, revision, body, seen_at)"
                           " VALUES (?, ?, ?, ?, ?)", (source, task["ref"], digest, text, now))
        self._record(connection, caller, what, now, said, ref, task_ref=ref, title=task["title"])
        if "previous_revision" in said:
            board.lapse(connection, self.jobs, row, "changed", now)
        return outcome

    def _take_back(self, connection: sqlite3.Connection, caller: Caller, row: sqlite3.Row, offer: str, reason: str,
                   now: float) -> sqlite3.Row:
        ref = full_ref(row["source"], row["ref"])
        row = self._set_task(connection, row, offer=offer, changed_at=now, problem=None, problem_at=None)
        self._record(connection, caller, offer, now, {"task_ref": ref, "revision": row["revision"]}, ref, task_ref=ref)
        board.lapse(connection, self.jobs, row, reason, now)
        return row

    def _require_room(self, connection: sqlite3.Connection, source: str, now: float) -> None:
        """Checked last, on what the call would leave: a refusal undoes the whole call."""
        count = connection.execute("SELECT COUNT(*) FROM task_sources_tasks WHERE source = ? AND offer = ?",
                                   (source, OPEN)).fetchone()[0]
        if count > self.settings["open_max"]:
            raise ServiceError(409, "too_many_open_tasks", {"limit": self.settings["open_max"]})
        self._require_calm(connection, source, now)

    def _require_calm(self, connection: sqlite3.Connection, source: str, now: float) -> None:
        changes = connection.execute(
            "SELECT COUNT(*) FROM events WHERE subject >= ? AND subject < ? AND received_at > ? AND kind IN (%s)"
            % ", ".join("?" for _ in CHANGES), span(source) + (now - DAY,) + CHANGES).fetchone()[0]
        if changes > self.settings["changes_daily_max"]:
            raise ServiceError(409, "source_too_busy", {"limit": self.settings["changes_daily_max"]})

    def withdraw(self, caller: Caller, source: str, ref: str) -> Dict[str, Any]:
        """Taking a task back only takes away, so a paused source may do it too."""
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            self._own(connection, caller, source, now)
            row = self._task(connection, source, ref)
            if row["offer"] == OPEN:
                self._take_back(connection, caller, row, WITHDRAWN, "withdrawn", now)
            return {"task": self._own_view(self._view_one(connection, source, ref))}

    def own_tasks(self, caller: Caller, source: str) -> Dict[str, Any]:
        with self.store.transaction() as connection:
            self._own(connection, caller, source, self.jobs.clock())
            return {"tasks": [self._own_view(task) for task in self._views(connection, source, closed=True) if task["still_listed"]]}

    @staticmethod
    def _own_view(task: Dict[str, Any]) -> Dict[str, Any]:
        """What a source is told of its own task: nothing about machines, other sources or what an agent said."""
        return {name: task[name] for name in ("ref", "title", "state", "revision", "job", "can_start", "why_not", "lapsed",
                                              "finished_at", "changed_at", "problem")}

    def news(self, caller: Caller, source: str, after: int, limit: Optional[int]) -> Dict[str, Any]:
        limit = self.settings["news_page_default"] if limit is None else limit
        if limit < 1:
            raise ServiceError(400, "invalid_query", {"param": "limit"})
        with self.store.transaction() as connection:
            self._own(connection, caller, source, self.jobs.clock())
            return news.read(connection, source, self.settings["news"], after, min(limit, self.settings["news_page_max"]))

    def status(self, caller: Caller, source: str, body: Any) -> Dict[str, Any]:
        """The connector lives, or says why its list is not up to date, or with `ref` what is wrong with one task over
        there. Only a change is an event."""
        given = self._only(body, ("every_seconds", "problem", "ref", "name"), "body")
        every = given["every_seconds"]
        if every is not None:
            self._whole(every, "every_seconds", 1, self.settings["every_seconds_max"])
        problem = self._line(given["problem"], "problem", self.settings["problem_max"], optional=True)
        name = self._line(given["name"], "name", self.settings["name_max"], optional=True)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            row = self._own(connection, caller, source, now)
            if name:
                row = self._name_itself(connection, caller, row, name, now)
            if given["ref"] is not None:
                self._set_source(connection, source, last_seen_at=now, every_seconds=row["every_seconds"] if every is None else every)
                self._task_problem(connection, caller, self._task(connection, source, self.shape.ref(given["ref"])), problem, now)
                return {"now": now}
            if problem and not row["problem"]:
                self._record(connection, caller, "trouble", now, {"source": source, "problem": problem}, source,
                             source=source, problem=problem)
            elif row["problem"] and not problem:
                self._record(connection, caller, "recovered", now, {"source": source}, source, source=source)
            self._set_source(connection, source, problem=problem, last_seen_at=now,
                             every_seconds=row["every_seconds"] if every is None else every,
                             problem_since=(row["problem_since"] or now) if problem else None)
        return {"now": now}

    def _task_problem(self, connection: sqlite3.Connection, caller: Caller, row: sqlite3.Row, problem: Optional[str],
                      now: float) -> None:
        if problem == row["problem"]:
            return
        ref = full_ref(row["source"], row["ref"])
        self._set_task(connection, row, problem=problem, problem_at=now if problem else None)
        if problem:
            self._record(connection, caller, "task_trouble", now, {"task_ref": ref, "problem": problem}, ref, task_ref=ref)
            self._require_calm(connection, row["source"], now)
        else:
            self._record(connection, caller, "task_recovered", now, {"task_ref": ref}, ref, task_ref=ref)

    def _name_itself(self, connection: sqlite3.Connection, caller: Caller, row: sqlite3.Row, name: str, now: float) -> sqlite3.Row:
        """Only while nobody named it, and never like another source. A connector may say its name with every call."""
        if row["named_by"] is not None or any(name.casefold() in (other["name"].casefold(), other["id"]) for other in connection.execute(
                "SELECT id, name FROM task_sources_list WHERE id != ? AND removed_at IS NULL", (row["id"],))):
            return row
        self._record(connection, caller, "named", now, {"source": row["id"], "name": name}, row["id"], source=row["id"])
        return self._set_source(connection, row["id"], name=name, named_by=schema.BY_SOURCE)

    # ------------------------------------------------------------------ the owner's side: sources

    def _add(self, connection: sqlite3.Connection, caller: Caller, source: Any, name: str, now: float) -> sqlite3.Row:
        if not keys.is_source_name(source):
            raise self.jobs._bad("id", "source_id")
        limit = self.settings["sources_max"]
        if connection.execute("SELECT COUNT(*) FROM task_sources_list WHERE removed_at IS NULL").fetchone()[0] >= limit:
            raise ServiceError(409, "too_many_sources", {"limit": limit})
        connection.execute("INSERT INTO task_sources_list (id, name, settings, added_by, added_at) VALUES (?, ?, ?, ?, ?)",
                           (source, name, json.dumps(START_SETTINGS), caller.name, now))
        self._record(connection, caller, "added", now, {"source": source, "name": name, "settings": START_SETTINGS}, source,
                     source=source)
        return board.source_row(connection, source)

    def add(self, caller: Caller, body: Any) -> Dict[str, Any]:
        given = self._only(body, ("id", "name"), "body")
        name = self._line(given["name"], "name", self.settings["name_max"], optional=True)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            if isinstance(given["id"], str) and board.source_row(connection, given["id"]) is not None:
                raise ServiceError(409, "source_exists", {"source": given["id"]})
            self._add(connection, caller, given["id"], name or str(given["id"]), now)
            if name:
                self._set_source(connection, given["id"], named_by=schema.BY_OWNER)
            return {"source": self._source_view(connection, given["id"], now)}

    def change_settings(self, caller: Caller, source: str, body: Any) -> Dict[str, Any]:
        given = self._only(body, ("name", "paused", "triage", "repos"), "body")
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            row = self._live_source(connection, source)
            settings = json.loads(row["settings"])
            before = dict(settings, name=row["name"])
            if given["paused"] is not None:
                settings["paused"] = self._boolean(given["paused"], "paused")
            if given["triage"] is not None:
                settings["triage"] = self._one_of(given["triage"], "triage", TRIAGE)
            if given["repos"] is not None:
                settings["repos"] = self._repos(given["repos"])
            name = self._line(given["name"], "name", self.settings["name_max"], optional=True) or row["name"]
            after = dict(settings, name=name)
            if source == FOLLOW_UPS and settings["triage"] != NEVER:
                raise ServiceError(409, "follow_ups_wait_for_you")
            if after != before:
                self._set_source(connection, source, name=name, settings=json.dumps(settings),
                                 named_by=row["named_by"] if name == row["name"] else schema.BY_OWNER)
                self._record(connection, caller, "settings_changed", now, {"source": source, "before": before, "after": after},
                             source, source=source)
            return {"source": self._source_view(connection, source, now)}

    def _repos(self, value: Any) -> List[str]:
        most = self.settings["repos_max"]
        if value == EVERY_REPO:
            return value
        if not isinstance(value, list) or len(value) > most or not all(
                validation.is_repo_slug(repo, self.config["limits"]["repo_max"]) for repo in value):
            raise self.jobs._bad("repos", "repos_or_all", max=most)
        return value

    def _live_source(self, connection: sqlite3.Connection, source: str) -> sqlite3.Row:
        row = self._source(connection, source)
        if row["removed_at"] is not None:
            raise ServiceError(409, "source_removed", {"source": source})
        return row

    def remove(self, caller: Caller, source: str) -> Dict[str, Any]:
        """Its open tasks are taken back and its keys stop working. What it sent and what came of it stay to be read."""
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            self._live_source(connection, source)
            keys.revoke_of_source(self.keys, connection, source, caller, now)
            for row in connection.execute("SELECT * FROM task_sources_tasks WHERE source = ? AND offer = ? ORDER BY ref",
                                          (source, OPEN)).fetchall():
                self._take_back(connection, caller, row, WITHDRAWN, "removed", now)
            self._set_source(connection, source, removed_at=now, problem=None, problem_since=None)
            self._record(connection, caller, "removed", now, {"source": source}, source, source=source)
            return {"source": self._source_view(connection, source, now)}

    def sources(self) -> Dict[str, Any]:
        now = self.jobs.clock()
        with self.store.reading() as connection:
            return {"sources": [self._source_view(connection, row["id"], now) for row in connection.execute(
                "SELECT id FROM task_sources_list ORDER BY added_at, id").fetchall()]}

    def _source_view(self, connection: sqlite3.Connection, source: str, now: float) -> Dict[str, Any]:
        row = board.source_row(connection, source)
        state = self._source_state(row, now)
        tasks = self._views(connection, source, closed=True)
        waiting = [task for task in tasks if task["state"] == OPEN and task["job"] is None]
        return {"id": source, "name": row["name"], "state": state, "settings": json.loads(row["settings"]),
                "detail": row["problem"] if state == "trouble" else self.settings["details"][state],
                "keys": keys.live_names_of_source(connection, source, now),
                "open": sum(task["state"] == OPEN for task in tasks), "can_start": sum(task["can_start"] for task in tasks),
                "counts": {"waiting": len(waiting), "working": sum(task["working"] for task in tasks),
                           "done": sum(task["state"] == schema.FINISHED for task in tasks)},
                "refused": json.loads(row["refused"]), "added_at": row["added_at"], "last_sync_at": row["last_sync_at"],
                "last_seen_at": row["last_seen_at"], "every_seconds": row["every_seconds"]}

    def _source_state(self, row: sqlite3.Row, now: float) -> str:
        if row["removed_at"] is not None:
            return "removed"
        if json.loads(row["settings"])["paused"]:
            return "paused"
        if row["problem"]:
            return "trouble"
        if row["id"] == FOLLOW_UPS:
            return "connected"  # the service writes to it itself, when a run has something to propose
        if row["last_seen_at"] is None:
            return "never"
        patience = self.settings["silent_seconds_unknown"]
        if row["every_seconds"]:
            patience = max(row["every_seconds"] * self.settings["silent_after_intervals"], self.settings["silent_seconds_min"])
        if now - row["last_seen_at"] > patience:
            return "silent"
        return "never" if row["last_sync_at"] is None else "connected"

    # ------------------------------------------------------------------ the owner's side: tasks

    def tasks(self, closed: bool, orders: bool) -> Dict[str, Any]:
        with self.store.reading() as connection:
            tasks = self._views(connection, None, closed=False)
            if closed:
                over = [task for task in self._views(connection, None, closed=True) if task["state"] != OPEN]
                tasks += sorted(over, key=lambda task: -task["changed_at"])[: self.settings["closed_shown"]]
            if orders:
                for task in tasks:
                    task["order"] = board.order_of(connection, self.config, task["task_ref"]) if task["can_start"] else None
            self._with_history(connection, [task for task in tasks if task["state"] == OPEN and task["repo"]])
        return {"tasks": tasks}

    def _with_history(self, connection: sqlite3.Connection, tasks: List[Dict[str, Any]]) -> None:
        """What is known of a waiting task before your press: what a check against the code found, and how it went
        when it was sent before."""
        checks = task_checks.latest(connection, self.jobs.config["task_checks"]["listed_max"])
        for task in tasks:
            prompt = board.order_of(connection, self.config, task["task_ref"])["prompt"]
            found = checks.get(task["task_ref"])
            task["check"] = found and dict(found, current=found["order_sha"] == task_checks.order_sha(prompt))
            last = connection.execute(
                "SELECT * FROM jobs WHERE task_ref = ? AND kind = ? AND status IN (%s) ORDER BY created_at DESC, rowid DESC"
                " LIMIT 1" % ", ".join("?" for _ in board.ENDED), (task["task_ref"], board.CODE, *board.ENDED)).fetchone()
            task["sent_before"] = last and {
                "job_id": last["id"], "status": last["status"], "at": last["updated_at"], "said": last["note"] or "",
                "unchanged": _asked_for(last["prompt"]) == _asked_for(prompt)}

    def task(self, source: str, ref: str) -> Dict[str, Any]:
        """One task with every text it has had, newest first, so an approval that lapsed can be compared."""
        with self.store.reading() as connection:
            task = self._view_one(connection, source, ref)
            task["versions"] = [{"revision": row["revision"], "seen_at": row["seen_at"], "task": json.loads(row["body"])}
                                for row in connection.execute(
                "SELECT * FROM task_sources_versions WHERE source = ? AND ref = ? ORDER BY seen_at DESC, rowid DESC LIMIT ?",
                (source, ref, self.settings["versions_shown"]))]
        return {"task": task}

    def _view_one(self, connection: sqlite3.Connection, source: str, ref: str) -> Dict[str, Any]:
        row = self._task(connection, source, ref)
        full = full_ref(source, ref)
        return self._view(row, board.source_row(connection, source), board.jobs_of(connection, full),
                          board.machines_repos(connection))

    def _views(self, connection: sqlite3.Connection, source: Optional[str], closed: bool) -> List[Dict[str, Any]]:
        repos = board.machines_repos(connection)
        found = []
        for one in connection.execute("SELECT * FROM task_sources_list WHERE ? IS NULL OR id = ? ORDER BY added_at, id",
                                      (source, source)).fetchall():
            jobs = board.jobs_by_ref(connection, *span(one["id"]))
            for row in connection.execute("SELECT * FROM task_sources_tasks WHERE source = ? ORDER BY first_seen_at, ref",
                                          (one["id"],)):
                if closed or board.state(row) == OPEN:
                    found.append(self._view(row, one, jobs.get(full_ref(one["id"], row["ref"]), []), repos))
        return sorted(found, key=lambda task: (task["priority"] or NO_PRIORITY, -(task["updated_at"] or 0)))

    def _view(self, row: sqlite3.Row, source: sqlite3.Row, jobs: List[sqlite3.Row], repos: set) -> Dict[str, Any]:
        task = json.loads(row["body"])
        job = board.holder(row, jobs)
        reason = board.why_not(row, task, source, job, repos, self.settings["why_not"])
        ref = full_ref(row["source"], row["ref"])
        brief = [{"id": one["id"], "status": one["status"], "kind": one["kind"] or board.CODE} for one in jobs]
        return dict(task, source=row["source"], source_name=source["name"], task_ref=ref, revision=row["revision"],
                    state=board.state(row), job=next((one for one in brief if job is not None and one["id"] == job["id"]), None),
                    last_job=brief[0] if brief else None, working=job is not None and job["status"] not in board.SETTLED,
                    can_start=reason is None, why_not=reason, lapsed=row["lapsed_at"] is not None,
                    changed_after_approval=job is not None and board.given_revision(job, ref) != row["revision"],
                    approved_by=news.WHO.get(row["approved_by"]), approved_at=row["approved_at"],
                    approved_revision=row["approved_revision"], declined_at=row["declined_at"], reason=row["reason"],
                    finished_at=row["finished_at"], still_listed=row["offer"] == OPEN,
                    first_seen_at=row["first_seen_at"], changed_at=row["changed_at"], problem=row["problem"])

    def results(self, source: str) -> Dict[str, Any]:
        """What each finished run of its tasks came to. It holds an agent's own summary, so no source may read it."""
        now = self.jobs.clock()
        with self.store.reading() as connection:
            self._source(connection, source)
            found = task_dispositions.projection(connection, now, self.config)
        return dict(found, tasks=[task for task in found["tasks"] if task["ref"].startswith(source + ":")])

    def order(self, source: str, ref: str) -> Dict[str, Any]:
        with self.store.reading() as connection:
            self._task(connection, source, ref)
            return board.order_of(connection, self.config, full_ref(source, ref))

    def _read_as_shown(self, connection: sqlite3.Connection, source: str, ref: str, given: Any) -> sqlite3.Row:
        """A decision counts only for the text that was read."""
        if given is None:
            raise missing_field("revision")
        row = self._task(connection, source, ref)
        if given != row["revision"]:
            raise ServiceError(409, "task_changed", {"ref": ref})
        return row

    def approve(self, caller: Caller, source: str, ref: str, body: Any) -> Dict[str, Any]:
        """One press: the job is made, given exactly the text that was read, in the transaction that says it may start.
        From triage the job waits, held, for the same gate as every job triage releases."""
        given = self._only(body, ("revision", "details"), "body")
        by_triage = caller.role == TRIAGER
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            row = self._read_as_shown(connection, source, ref, given["revision"])
            task, full = json.loads(row["body"]), full_ref(source, ref)
            if by_triage:
                self._require_triage_may_start(connection, row, task)
            reason = board.reason_against(connection, self.config, row)
            if reason:
                raise ServiceError(409, "task_cannot_start", {"ref": ref, "why": reason})
            text = order(task, board.source_row(connection, source)["name"], self.settings["work_order"])
            prompt, taken = self.jobs._with_order_parts(
                connection, {} if by_triage else {"details": given["details"]}, board.CODE,
                {"id": None, "repo": task["repo"], "task_ref": full, "prompt": text})
            job = self.jobs._insert_job(
                connection, caller, now, status="held" if by_triage else "queued", kind=board.CODE, title=task["title"],
                prompt=prompt, repo=task["repo"], base_branch=task["base_branch"], pin_machine=None, task_ref=full,
                required_checks=task["done_when"], premise=task["premise"])
            self.jobs._record(connection, caller, "job.enqueued", job, now, detail={
                "status": job["status"], "hold_exempt": False, "repo": job["repo"], "base_branch": job["base_branch"],
                "pin_machine": None, "task_ref": full, "kind": board.CODE, **({"premise": "source"} if task["premise"] else {}),
                **taken(job["id"], now)})
            board.mark_approved(connection, self.jobs, caller, full, job, now)
            return {"job": self.jobs._job_dict(job, now), "task": self._view_one(connection, source, ref)}

    def _require_triage_may_start(self, connection: sqlite3.Connection, row: sqlite3.Row, task: Dict[str, Any]) -> None:
        """Triage's own rules are checked again when it releases the job. These keep it from making one it could not."""
        if json.loads(board.source_row(connection, row["source"])["settings"])["triage"] != MAY_START:
            raise ServiceError(409, "triage_not_for_this_source")
        if task["purpose"] not in self.settings["triage_purposes"] and not task["approved_there"]:
            raise ServiceError(409, "triage_not_for_this_task", {"ref": row["ref"]})
        self.jobs.require_triage_acts(connection)

    def decline(self, caller: Caller, source: str, ref: str, body: Any) -> Dict[str, Any]:
        """To the Trash. It stays declined whatever the source sends, until the owner restores it."""
        given = self._only(body, ("revision", "reason"), "body")
        reason = self._line(given["reason"], "reason", self.settings["reason_max"], optional=True)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            row = self._read_as_shown(connection, source, ref, given["revision"])
            full = full_ref(source, ref)
            if row["declined_at"] is None:
                if board.state(row) != OPEN:
                    raise ServiceError(409, "task_cannot_start", {"ref": ref, "why": board.reason_against(connection, self.config, row)})
                self._require_unheld(connection, row)
                self._set_task(connection, row, declined_at=now, declined_by=caller.name, reason=reason, lapsed_at=None)
                self._record(connection, caller, "declined", now, {"task_ref": full, "revision": row["revision"], "reason": reason},
                             full, task_ref=full)
            return {"task": self._view_one(connection, source, ref)}

    def finish(self, caller: Caller, source: str, ref: str, body: Any) -> Dict[str, Any]:
        """The owner's word, by hand, that it is done: work that ended without a merge, or was done elsewhere."""
        self._only(body, (), "body")
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            row = self._task(connection, source, ref)
            if row["finished_at"] is None:
                self._require_unheld(connection, row)
                board.mark_finished(connection, self.jobs, caller, [full_ref(source, ref)], None, now)
            return {"task": self._view_one(connection, source, ref)}

    def close_done(self, caller: Caller, source: str, ref: str, body: Any) -> Dict[str, Any]:
        """Your word that nothing is left to do, on the evidence a check gave. A job that the check of its own
        dispatch holds goes with it. Nothing closes a task this way by itself."""
        given = self._only(body, ("revision",), "body")
        now = self.jobs.clock()
        full = full_ref(source, ref)
        with self.store.transaction() as connection:
            row = self._read_as_shown(connection, source, ref, given["revision"])
            if board.state(row) != OPEN:
                raise ServiceError(409, "task_cannot_start", {"ref": ref, "why": board.reason_against(connection, self.config, row)})
            job = board.holder(row, board.jobs_of(connection, full))
            if job is not None and job["status"] not in board.SETTLED:
                job = self.jobs._load(connection, job["id"])
                found = preflight.state(job)
                if job["status"] != "held" or job["head_sha"] or found.get("decision") != "already_done":
                    raise ServiceError(409, "task_held", {"ref": ref, "job_id": job["id"]})
                evidence = found.get("reason")
                self.jobs.cancel_whole(connection, caller, job, now, _line(evidence))
            else:
                prompt = board.order_of(connection, self.config, full)["prompt"]
                check = connection.execute(
                    "SELECT reason FROM task_checks WHERE task_ref = ? AND order_sha = ? AND decision = 'already_done'",
                    (full, task_checks.order_sha(prompt))).fetchone()
                if check is None:
                    raise ServiceError(409, "task_not_shown_done", {"ref": ref})
                evidence = check["reason"]
            note = _line(evidence)
            board.mark_finished(connection, self.jobs, caller, [full], None, now, note=note)
            self.jobs._record(connection, caller, "task.closed_already_done", None, now, subject=full,
                              detail={"task_ref": full, "note": note})
            return {"task": self._view_one(connection, source, ref)}

    def _require_unheld(self, connection: sqlite3.Connection, row: sqlite3.Row) -> None:
        job = board.holder(row, board.jobs_of(connection, full_ref(row["source"], row["ref"])))
        if job is not None and job["status"] not in board.SETTLED:
            raise ServiceError(409, "task_held", {"ref": row["ref"], "job_id": job["id"]})
