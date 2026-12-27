"""Scouts (SPEC, Scouts): the registry of read-only agents that propose work, when each
one runs, the record every run leaves, and the coding job an approved proposal becomes.

The registry is the owner's alone to change (the routes allow only an approver). A worker is given a
run's definition and writes back what it found; everything it writes came from a model or from a
machine's folders, so all of it is checked here and stored once. As everywhere in the service, a
change and its trace event share one transaction.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
from typing import Any, Dict, List, Optional

from queue_service import places, validation
from queue_service.body_checks import BodyChecks
from queue_service.errors import ServiceError, missing_field, render_template
from queue_service.premise import from_evidence
from queue_service.films import SCOUT_TASK, Films
from queue_service.jobs import QUEUED as JOB_QUEUED, JobService
from queue_service.research import KIND_CODE
from queue_service.projects import OF_A_FOLDER, UNPLACED, Projects
from queue_service.scout_events import ScoutEvents
from queue_service.scout_schema import MODULE_ID, RUN_ID
from queue_service.keys import SERVICE_CALLER, Caller

QUEUED, RUNNING, DONE, FAILED, CANCELLED = "queued", "running", "done", "failed", "cancelled"
LIVE = (QUEUED, RUNNING)
WAITING, APPROVED, DISMISSED = "waiting", "approved", "dismissed"
REF_PREFIX = "SC-"
SECONDS_PER_HOUR = 3600
SECONDS_PER_DAY = 24 * 3600

DEFINITION_FIELDS = ("name", "machine", "path", "exclude", "system_prompt", "request", "model", "every_hours",
                     "projects_max", "active_days", "tasks_max", "enabled", "intentions", "scouts_max", "events",
                     "film", "by_project")
# What a definition that does not say gets: the agent of before intentions.
DEFINITION_DEFAULTS = {"exclude": [], "intentions": [], "scouts_max": 3, "events": [], "film": False,
                       "by_project": False}
# What the project scout leaves to the places of its projects.
LEFT_TO_PLACES = {"machine": "", "path": None, "exclude": [], "every_hours": None, "intentions": [], "events": []}
EVERY_MACHINE = "every machine"
PROJECT_FIELDS = ("name", "repo", "sha", "active_days", "commits", "last_commit", "chosen", "reason")
SESSION_FIELDS = ("project", "session_id", "outcome", "note", "summary", "cost_usd", "duration_ms", "tasks", "refused",
                  "role", "intention", "findings")
SCOUT, CHOOSER = "scout", "chooser"
FINDING_FIELDS = ("finding", "who_when", "consequence", "evidence")
TASK_FIELDS = ("title", "outcome", "why", "done_when", "size", "repo", "evidence", "intention", "importance",
               "critical_why")
IMPORTANCES = ("critical", "high", "normal")
EVIDENCE_FIELDS = ("path", "line", "quote", "shows")
REFUSED_FIELDS = ("title", "reason")
SIZES = ("small", "medium", "large")

# An absolute path or one under the home folder, with no step that climbs back up.
FOLDER_PATH = re.compile(r"(?!.*/\.\.(/|\Z))(/|~/|~\Z)[^\x00-\x1f\x7f]*\Z")

def title_key(title: str) -> str:
    """Two titles that differ only in case, spacing or punctuation are one proposal."""
    return " ".join(re.findall(r"\w+", title.lower()))


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, allow_nan=False)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _one_line(text: str) -> str:
    return " ".join(text.split())


class Scouts(BodyChecks):
    """Built on the JobService: it shares its store, clock and trace, and adds jobs through it."""

    def __init__(self, jobs: JobService) -> None:
        self.jobs = jobs
        self.store = jobs.store
        self.config = jobs.config
        self.settings = jobs.config["scouts"]
        self.intentions = {entry["key"]: entry for entry in self.settings["intentions"]}
        self.events = ScoutEvents(self)
        self.projects = Projects(self)
        self.films = Films(jobs, self)

    # ------------------------------------------------------------------ checks

    def _folder(self, value: Any) -> str:
        if not (validation.is_single_line_text(value, 1, self.settings["limits"]["path_max"]) and FOLDER_PATH.match(value)):
            raise self.jobs._bad("path", "folder_path")
        return value

    def _definition(self, body: Any) -> Dict[str, Any]:
        limits = self.settings["limits"]
        given = self._only(body, DEFINITION_FIELDS, "body")
        if given["by_project"] is True:
            given.update(LEFT_TO_PLACES)
        for field in DEFINITION_FIELDS:
            if given[field] is None and field in DEFINITION_DEFAULTS:
                given[field] = DEFINITION_DEFAULTS[field]
            elif given[field] is None and field not in ("path", "every_hours"):
                raise missing_field(field)
        self._line(given["name"], "name", limits["name_max"])
        given["name"] = given["name"].strip()
        self._boolean(given["by_project"], "by_project")
        if not given["by_project"] and not validation.is_machine_name(given["machine"], self.config["limits"]["machine_max"]):
            raise self.jobs._bad("machine", "machine")
        if given["path"] is not None:
            self._folder(given["path"])
        self._list(given["exclude"], "exclude", 0, limits["exclude_max"])
        for name in given["exclude"]:
            self._line(name, "exclude", limits["exclude_item_max"])
            if "/" in name:
                raise self.jobs._bad("exclude", "folder_name")
        self._text(given["system_prompt"], "system_prompt", limits["system_prompt_max"])
        self._text(given["request"], "request", limits["request_max"])
        self._one_of(given["model"], "model", self.settings["models"])
        if given["every_hours"] is not None:
            self._whole(given["every_hours"], "every_hours", 1, limits["every_hours_max"])
        for field in ("projects_max", "active_days", "tasks_max", "scouts_max"):
            self._whole(given[field], field, 1, limits[field + "_limit"])
        for field in ("enabled", "film"):
            self._boolean(given[field], field)
        for field, allowed in (("intentions", tuple(self.intentions)), ("events", tuple(self.settings["events"]))):
            for value in self._list(given[field], field, 0, len(allowed)):
                self._one_of(value, field, allowed)
            given[field] = [value for value in allowed if value in given[field]]
        return given

    # ------------------------------------------------------------------ the registry

    def _agent(self, connection: sqlite3.Connection, number: Any) -> sqlite3.Row:
        found = validation.parse_non_negative_int(number)
        row = None if found is None else connection.execute(
            "SELECT * FROM scouts WHERE id = ? AND removed_at IS NULL", (found,)).fetchone()
        if row is None:
            raise ServiceError(404, "scout_not_found")
        return row

    def _require_free_name(self, connection: sqlite3.Connection, name: str, but: int = 0) -> None:
        for row in connection.execute("SELECT id, name FROM scouts WHERE removed_at IS NULL"):
            if row["id"] != but and row["name"].lower() == name.lower():
                raise ServiceError(409, "scout_exists", {"name": name})

    def _require_one_scout(self, connection: sqlite3.Connection, definition: Dict[str, Any], but: int = 0) -> None:
        scout_ = self.projects.scout(connection) if definition["by_project"] else None
        if scout_ is not None and scout_["id"] != but:
            raise ServiceError(409, "project_scout_exists", {"name": scout_["name"]})

    def _record(self, connection: sqlite3.Connection, caller: Caller, kind: str, now: float,
                detail: Dict[str, Any], **fields: Any) -> None:
        ref = detail.get("ref") or detail.get("run_id")
        self.jobs._record(connection, caller, kind, None, now, detail=detail, fields=fields,
                          subject="%s:%s" % (MODULE_ID, ref) if ref else None)

    def add(self, caller: Caller, body: Any) -> Dict[str, Any]:
        definition = self._definition(body)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            count = connection.execute("SELECT COUNT(*) FROM scouts WHERE removed_at IS NULL").fetchone()[0]
            if count >= self.settings["agents_max"]:
                raise ServiceError(409, "too_many_scouts", {"limit": self.settings["agents_max"]})
            self._require_free_name(connection, definition["name"])
            self._require_one_scout(connection, definition)
            number = connection.execute(
                "INSERT INTO scouts (name, machine, enabled, definition, added_by, added_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (definition["name"], definition["machine"], int(definition["enabled"]), _canonical(definition),
                 caller.name, now, now)).lastrowid
            self._record(connection, caller, "scout.added", now,
                         {"agent_id": number, "definition": definition}, name=definition["name"],
                         on_machine=definition["machine"] or EVERY_MACHINE)
            return {"agent": self._agent_dict(connection, self._agent(connection, str(number)), now)}

    def _store_definition(self, connection: sqlite3.Connection, number: int, definition: Dict[str, Any],
                          now: float) -> None:
        connection.execute(
            "UPDATE scouts SET name = ?, machine = ?, enabled = ?, definition = ?, updated_at = ? WHERE id = ?",
            (definition["name"], definition["machine"], int(definition["enabled"]), _canonical(definition), now, number))

    def update(self, caller: Caller, number: Any, body: Any) -> Dict[str, Any]:
        definition = self._definition(body)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            agent = self._agent(connection, number)
            self._require_free_name(connection, definition["name"], but=agent["id"])
            self._require_one_scout(connection, definition, but=agent["id"])
            self._store_definition(connection, agent["id"], definition, now)
            self._record(connection, caller, "scout.changed", now,
                         {"agent_id": agent["id"], "definition": definition, "was": json.loads(agent["definition"])},
                         name=definition["name"])
            if not definition["enabled"]:
                self._cancel_live(connection, caller, agent["id"], now)
            return {"agent": self._agent_dict(connection, self._agent(connection, number), now)}

    def set_enabled(self, caller: Caller, number: Any, enabled: bool) -> Dict[str, Any]:
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            agent = self._agent(connection, number)
            if bool(agent["enabled"]) != enabled:
                self._store_definition(connection, agent["id"],
                                       dict(json.loads(agent["definition"]), enabled=enabled), now)
                self._record(connection, caller, "scout.resumed" if enabled else "scout.paused", now,
                             {"agent_id": agent["id"]}, name=agent["name"])
            if not enabled:
                self._cancel_live(connection, caller, agent["id"], now)
            return {"agent": self._agent_dict(connection, self._agent(connection, number), now)}

    def remove(self, caller: Caller, number: Any) -> Dict[str, Any]:
        """The row stays, so its runs and tasks still say whose they are."""
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            agent = self._agent(connection, number)
            self._cancel_live(connection, caller, agent["id"], now)
            connection.execute("UPDATE scouts SET removed_at = ?, updated_at = ? WHERE id = ?",
                               (now, now, agent["id"]))
            self._record(connection, caller, "scout.removed", now,
                         {"agent_id": agent["id"], "definition": json.loads(agent["definition"])}, name=agent["name"])
        return {"removed": agent["id"]}

    def _waiting(self, connection: sqlite3.Connection, agent_id: int, repo: Optional[str] = None) -> int:
        return connection.execute("SELECT COUNT(*) FROM scout_tasks WHERE agent_id = ? AND state = ?"
                                  " AND (? IS NULL OR repo = ? COLLATE NOCASE)",
                                  (agent_id, WAITING, repo, repo)).fetchone()[0]

    def _last_run(self, connection: sqlite3.Connection, agent_id: int,
                  repo: Optional[str] = None) -> Optional[sqlite3.Row]:
        """The agent's last run, or its last in one project."""
        return connection.execute("SELECT * FROM scout_runs WHERE agent_id = ?"
                                  " AND (? IS NULL OR project = ? COLLATE NOCASE)"
                                  " ORDER BY requested_at DESC, rowid DESC LIMIT 1", (agent_id, repo, repo)).fetchone()

    def _last_outcome(self, connection: sqlite3.Connection, agent_id: int,
                      repo: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """How the last run that finished by itself went. A queued, live or cancelled one says nothing."""
        row = connection.execute("SELECT status, ended_at, note FROM scout_runs WHERE agent_id = ?"
                                 " AND status IN (?, ?) AND (? IS NULL OR project = ? COLLATE NOCASE)"
                                 " ORDER BY requested_at DESC, rowid DESC LIMIT 1",
                                 (agent_id, DONE, FAILED, repo, repo)).fetchone()
        return None if row is None else dict(row)

    def _next_run_at(self, agent: sqlite3.Row, last: Optional[sqlite3.Row]) -> Optional[float]:
        """When it is due by its own settings, or None when only a press starts it."""
        every_hours = json.loads(agent["definition"])["every_hours"]
        if not agent["enabled"] or every_hours is None:
            return None
        return agent["added_at"] if last is None else last["requested_at"] + every_hours * SECONDS_PER_HOUR

    def _agent_dict(self, connection: sqlite3.Connection, agent: sqlite3.Row, now: float) -> Dict[str, Any]:
        last = self._last_run(connection, agent["id"])
        waiting = self._waiting(connection, agent["id"])
        return dict(DEFINITION_DEFAULTS, **json.loads(agent["definition"]), id=agent["id"], added_by=agent["added_by"],
                    added_at=agent["added_at"], updated_at=agent["updated_at"], waiting=waiting,
                    held_back=waiting >= self.settings["open_tasks_max"],
                    next_run_at=self._next_run_at(agent, last),
                    last_outcome=self._last_outcome(connection, agent["id"]),
                    last_run=None if last is None else self._run_dict(connection, last))

    def list_agents(self) -> Dict[str, Any]:
        now = self.jobs.clock()
        self._settle(now)
        with self.store.reading() as connection:
            rows = connection.execute("SELECT * FROM scouts WHERE removed_at IS NULL ORDER BY id").fetchall()
            agents = [self._agent_dict(connection, row, now) for row in rows]
        return {"agents": agents, "limits": dict(self.settings["limits"], models=self.settings["models"],
                                                 open_tasks_max=self.settings["open_tasks_max"],
                                                 intentions=self.settings["intentions"],
                                                 events=self.settings["events"])}

    # ------------------------------------------------------------------ runs

    def _run(self, connection: sqlite3.Connection, run_id: Any) -> sqlite3.Row:
        row = connection.execute("SELECT * FROM scout_runs WHERE id = ?", (run_id,)).fetchone() \
            if isinstance(run_id, str) and RUN_ID.match(run_id) else None
        if row is None:
            raise ServiceError(404, "scout_run_not_found")
        return row

    def _own_run(self, connection: sqlite3.Connection, caller: Caller, run_id: Any, live: bool = True) -> sqlite3.Row:
        run = self._run(connection, run_id)
        if run["machine"] != caller.machine:
            raise ServiceError(403, "not_scout_run_owner")
        if live and run["status"] != RUNNING:
            raise ServiceError(409, "scout_run_over", {"status": run["status"]})
        return run

    def _run_dict(self, connection: sqlite3.Connection, run: sqlite3.Row) -> Dict[str, Any]:
        sessions = connection.execute(
            "SELECT s.n, s.body, s.result, t.bytes FROM scout_sessions s LEFT JOIN scout_transcripts t"
            " ON t.run_id = s.run_id AND t.n = s.n WHERE s.run_id = ? ORDER BY s.n", (run["id"],)).fetchall()
        shown = []
        for row in sessions:
            body, result = json.loads(row["body"]), json.loads(row["result"])
            shown.append({"n": row["n"], "project": body["project"], "session_id": body["session_id"],
                          "outcome": body["outcome"], "note": body["note"], "summary": body["summary"],
                          "cost_usd": body["cost_usd"], "duration_ms": body["duration_ms"],
                          "accepted": result["accepted"], "refused": body["refused"] + result["refused"],
                          "transcript_bytes": row["bytes"], "role": body.get("role"),
                          "intention": body.get("intention"), "findings": body.get("findings") or []})
        run_dict = {key: run[key] for key in ("id", "agent_id", "machine", "started_by", "status", "requested_at",
                                              "started_at", "ended_at", "note", "project")}
        run_dict.update(agent_name=json.loads(run["definition"])["name"], sessions=shown,
                        survey=json.loads(run["survey"]) if run["survey"] else None,
                        trigger=json.loads(run["cause"]) if run["cause"] else None,
                        intentions=json.loads(run["intentions"]) if run["intentions"] else [])
        return run_dict

    def list_runs(self, agent: Optional[int] = None, place: Optional[str] = None,
                  project: Optional[str] = None) -> Dict[str, Any]:
        """The newest runs: all, one agent's, one project's, or those of one page of the app."""
        if project is not None and not validation.is_repo_slug(project, self.jobs.limits["repo_max"]):
            raise ServiceError(400, "invalid_query", {"param": "project"})
        if place is not None and place not in (UNPLACED, OF_A_FOLDER) and place not in self.projects.levels:
            raise ServiceError(400, "invalid_query", {"param": "place"})
        self._settle(self.jobs.clock())
        with self.store.reading() as connection:
            tests, values = ["1"], []  # type: List[str], List[Any]
            if agent is not None:
                tests.append("agent_id = ?")
                values.append(agent)
            if project is not None:
                tests.append("project = ? COLLATE NOCASE")
                values.append(project)
            if place == OF_A_FOLDER:
                tests.append("project IS NULL")
            elif place is not None:
                repos = self.projects.repos_at(connection, place)
                tests.append("project COLLATE NOCASE IN (%s)" % ", ".join("?" * len(repos)))
                values += repos
            rows = connection.execute("SELECT * FROM scout_runs WHERE {} ORDER BY requested_at DESC, rowid DESC LIMIT ?"
                                      .format(" AND ".join(tests)), values + [self.settings["runs_shown"]]).fetchall()
            return {"runs": [self._run_dict(connection, row) for row in rows]}

    def read_run(self, run_id: Any) -> Dict[str, Any]:
        self._settle(self.jobs.clock())
        with self.store.reading() as connection:
            run = self._run(connection, run_id)
            return {"run": dict(self._run_dict(connection, run), definition=json.loads(run["definition"]))}

    def _end(self, connection: sqlite3.Connection, caller: Caller, run: sqlite3.Row, status: str,
             note: Optional[str], now: float) -> None:
        connection.execute("UPDATE scout_runs SET status = ?, note = ?, ended_at = ?, lease_until = NULL WHERE id = ?",
                           (status, note, now, run["id"]))
        proposed = connection.execute("SELECT COUNT(*) FROM scout_tasks WHERE run_id = ?", (run["id"],)).fetchone()[0]
        self._record(connection, caller, "scout_run." + {DONE: "finished"}.get(status, status), now,
                     {"run_id": run["id"], "agent_id": run["agent_id"], "note": note, "proposed": proposed},
                     name=json.loads(run["definition"])["name"], note=note or "-", on_machine=run["machine"])

    def _cancel_live(self, connection: sqlite3.Connection, caller: Caller, agent_id: int, now: float) -> None:
        for run in connection.execute("SELECT * FROM scout_runs WHERE agent_id = ? AND status IN (?, ?)",
                                      (agent_id,) + LIVE).fetchall():
            self._end(connection, caller, run, CANCELLED, None, now)

    def cancel_run(self, caller: Caller, run_id: Any) -> Dict[str, Any]:
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            run = self._run(connection, run_id)
            if run["status"] not in LIVE:
                raise ServiceError(409, "scout_run_over", {"status": run["status"]})
            self._end(connection, caller, run, CANCELLED, None, now)
            return {"run": self._run_dict(connection, self._run(connection, run_id))}

    def _settle_in(self, connection: sqlite3.Connection, now: float) -> None:
        for run in connection.execute("SELECT * FROM scout_runs WHERE status = ? AND lease_until < ?",
                                      (RUNNING, now)).fetchall():
            self._end(connection, SERVICE_CALLER, run, FAILED, self.settings["lease_note"], now)

    def _settle(self, now: float) -> None:
        with self.store.reading() as connection:
            pending = connection.execute("SELECT 1 FROM scout_runs WHERE status = ? AND lease_until < ? LIMIT 1",
                                         (RUNNING, now)).fetchone()
        if pending:
            with self.store.transaction() as connection:
                self._settle_in(connection, now)

    def _next_intentions(self, connection: sqlite3.Connection, agent: sqlite3.Row,
                         place: Optional[Dict[str, Any]] = None) -> List[str]:
        """The intentions used longest ago, in the config's order: the agent's own, or those of
        a project's place, whose turns are counted in that project alone."""
        definition = json.loads(agent["definition"])
        used: Dict[str, int] = {}
        repo = place["repo"] if place else None
        for run in connection.execute("SELECT rowid, intentions FROM scout_runs WHERE agent_id = ?"
                                      " AND intentions IS NOT NULL AND (? IS NULL OR project = ? COLLATE NOCASE)",
                                      (agent["id"], repo, repo)):
            for key in json.loads(run["intentions"]):
                used[key] = max(used.get(key, 0), run["rowid"])
        wanted = place["intentions"] if place else definition.get("intentions") or []
        held = [key for key in self.intentions if key in wanted]
        count = definition.get("scouts_max", DEFINITION_DEFAULTS["scouts_max"])
        return sorted(held, key=lambda key: used.get(key, 0))[:count]

    def _new_run(self, connection: sqlite3.Connection, agent: sqlite3.Row, started_by: str, now: float,
                 cause: Optional[Dict[str, Any]] = None, place: Optional[Dict[str, Any]] = None,
                 machine: Optional[str] = None) -> sqlite3.Row:
        run_id = "sr_" + secrets.token_hex(6)
        connection.execute(
            "INSERT INTO scout_runs (id, agent_id, machine, definition, started_by, status, requested_at, cause,"
            " intentions, project) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, agent["id"], machine or agent["machine"], agent["definition"], started_by, QUEUED, now,
             None if cause is None else _canonical(cause),
             json.dumps(self._next_intentions(connection, agent, place)), place["repo"] if place else None))
        return self._run(connection, run_id)

    def _live_run(self, connection: sqlite3.Connection, agent_id: int,
                  repo: Optional[str] = None) -> Optional[sqlite3.Row]:
        return connection.execute("SELECT * FROM scout_runs WHERE agent_id = ? AND status IN (?, ?)"
                                  " AND (? IS NULL OR project = ? COLLATE NOCASE) LIMIT 1",
                                  (agent_id,) + LIVE + (repo, repo)).fetchone()

    def run_now(self, caller: Caller, number: Any, body: Any = None) -> Dict[str, Any]:
        """The owner's press: due or not, held back or not, paused or not. The project scout is told
        which project."""
        given = self._only(body or {}, ("project",), "body")
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            self._settle_in(connection, now)
            agent = self._agent(connection, number)
            place, machine = None, None
            if json.loads(agent["definition"]).get("by_project"):
                place, machine = self.projects.to_look_at(connection, given["project"])
            elif given["project"] is not None:
                raise self.jobs._bad("project", "one_of", values="null")
            if self._live_run(connection, agent["id"], place["repo"] if place else None):
                raise ServiceError(409, "scout_run_live", {"name": place["name"] if place else agent["name"]})
            run = self._new_run(connection, agent, caller.name, now, place=place, machine=machine)
            self._record(connection, caller, "scout_run.queued", now,
                         {"run_id": run["id"], "agent_id": agent["id"], "project": run["project"]},
                         name=agent["name"], on_machine=run["machine"])
            return {"run": self._run_dict(connection, run)}

    def _due_run(self, connection: sqlite3.Connection, machine: str, now: float) -> Optional[sqlite3.Row]:
        """The oldest pressed run for this machine, else one for the agent longest due, else
        one for the oldest event a scout watches for."""
        pressed = connection.execute("SELECT * FROM scout_runs WHERE machine = ? AND status = ?"
                                     " ORDER BY requested_at, rowid LIMIT 1", (machine, QUEUED)).fetchone()
        if pressed:
            return pressed
        due, woken = [], []
        for agent in connection.execute("SELECT * FROM scouts WHERE machine IN (?, '') AND enabled = 1"
                                        " AND removed_at IS NULL", (machine,)).fetchall():
            if self._waiting(connection, agent["id"]) >= self.settings["open_tasks_max"]:
                continue
            if json.loads(agent["definition"]).get("by_project"):
                self._due_projects(connection, agent, machine, now, due, woken)
                continue
            if self._live_run(connection, agent["id"]):
                continue
            last = self._last_run(connection, agent["id"])
            at = self._next_run_at(agent, last)
            if at is not None and at <= now:
                due.append((at, agent["id"], agent, None, None))
                continue
            event = self.events.due(connection, agent, last, now)
            if event is not None:
                woken.append((event["at"], agent["id"], agent, None, event))
        if not due and not woken:
            return None
        _, _, agent, place, event = min(due or woken, key=lambda entry: entry[:2])
        return self._new_run(connection, agent, SERVICE_CALLER.name, now, event, place, machine)

    def _due_projects(self, connection: sqlite3.Connection, agent: sqlite3.Row, machine: str, now: float,
                      due: List[Any], woken: List[Any]) -> None:
        """The same two questions as for an agent, asked of each placed project this machine holds."""
        for place in self.projects.places(connection, machine):
            if (self._live_run(connection, agent["id"], place["repo"])
                    or self._waiting(connection, agent["id"], place["repo"]) >= self.settings["open_tasks_project_max"]):
                continue
            last = self._last_run(connection, agent["id"], place["repo"])
            at = self.projects.next_look_at(place, last)
            if at <= now:
                due.append((at, agent["id"], agent, place, None))
                continue
            event = self.events.due(connection, agent, last, now, place)
            if event is not None:
                woken.append((event["at"], agent["id"], agent, place, event))

    def _held_repos(self, connection: sqlite3.Connection) -> Dict[str, List[str]]:
        """Each repo a machine has said it holds, by its lowercased slug, with those machines."""
        held: Dict[str, List[str]] = {}
        for worker in connection.execute("SELECT machine, repos FROM workers ORDER BY machine"):
            for repo in json.loads(worker["repos"]):
                held.setdefault(repo.lower(), [repo]).append(worker["machine"])
        return held

    def _known(self, connection: sqlite3.Connection, now: float) -> List[Dict[str, Any]]:
        """What was proposed or worked on lately, so a session does not propose it again."""
        since = now - self.settings["known_days"] * SECONDS_PER_DAY
        proposed = connection.execute(
            "SELECT t.*, j.status AS job_status FROM scout_tasks t LEFT JOIN jobs j ON j.id = t.job_id"
            " WHERE t.created_at >= ? AND t.repo IS NOT NULL ORDER BY t.n DESC LIMIT ?",
            (since, self.settings["known_max"])).fetchall()
        known = [{"repo": row["repo"], "title": json.loads(row["body"])["title"],
                  "state": row["job_status"] or row["state"]} for row in proposed]
        jobs = connection.execute(
            "SELECT repo, title, status FROM jobs WHERE created_at >= ? AND COALESCE(kind, ?) = ?"
            " AND id NOT IN (SELECT job_id FROM scout_tasks WHERE job_id IS NOT NULL)"
            " ORDER BY created_at DESC LIMIT ?",
            (since, KIND_CODE, KIND_CODE, self.settings["known_max"])).fetchall()
        return (known + [{"repo": row["repo"], "title": row["title"], "state": row["status"]} for row in jobs]
                + self.events.known(connection)[: self.settings["known_max"]])

    def claim(self, caller: Caller, body: Any = None) -> Dict[str, Any]:
        given = self._only(body or {}, ("heads", "found"), "body")
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            self.events.store_heads(connection, caller, given["heads"], now)
            self.projects.store_found(connection, caller, given["found"], now)
            self._settle_in(connection, now)
            # A place that nothing else wanted, and one scout run at a time per machine.
            busy = not places.of(connection, caller.machine, now).may_claim \
                or connection.execute("SELECT 1 FROM scout_runs WHERE machine = ? AND status = ? LIMIT 1",
                                      (caller.machine, RUNNING)).fetchone()
            run = None if busy else self._due_run(connection, caller.machine, now)
            heads_for = self.events.heads_for(connection, caller.machine)
            if run is None:
                return {"run": None, "heads_for": heads_for}
            connection.execute("UPDATE scout_runs SET status = ?, started_at = ?, lease_until = ? WHERE id = ?",
                               (RUNNING, now, now + self.settings["lease_seconds"], run["id"]))
            definition = dict(DEFINITION_DEFAULTS, **json.loads(run["definition"]))
            cause = json.loads(run["cause"]) if run["cause"] else None
            intentions = [key for key in json.loads(run["intentions"] or "[]") if key in self.intentions]
            self._record(connection, caller, "scout_run.started", now,
                         {"run_id": run["id"], "agent_id": run["agent_id"], "started_by": run["started_by"],
                          "trigger": cause, "intentions": intentions, "project": run["project"],
                          "definition": definition},
                         name=definition["name"])
            return {"heads_for": heads_for, "run": {"id": run["id"], "agent_id": run["agent_id"], "definition": definition, "trigger": cause,
                            "repo": run["project"],
                            "intentions": [self.intentions[key] for key in intentions],
                            "known": self._known(connection, now),
                            "repos": sorted(entry[0] for entry in self._held_repos(connection).values())}}

    def renew(self, caller: Caller, run_id: Any) -> Dict[str, Any]:
        now = self.jobs.clock()
        self._settle(now)
        with self.store.transaction() as connection:
            run = self._own_run(connection, caller, run_id)
            until = now + self.settings["lease_seconds"]
            connection.execute("UPDATE scout_runs SET lease_until = ? WHERE id = ?", (until, run["id"]))
            return {"lease_until": until}

    def finish(self, caller: Caller, run_id: Any, body: Any) -> Dict[str, Any]:
        given = self._only(body, ("outcome", "note"), "body")
        self._one_of(given["outcome"], "outcome", (DONE, FAILED))
        self._line(given["note"], "note", self.settings["limits"]["note_max"], optional=True)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            run = self._own_run(connection, caller, run_id)
            self._end(connection, caller, run, given["outcome"], given["note"], now)
            return {"run": self._run_dict(connection, self._run(connection, run_id))}

    # ------------------------------------------------------------------ what a run leaves

    def store_survey(self, caller: Caller, run_id: Any, body: Any) -> Dict[str, Any]:
        limits = self.settings["limits"]
        given = self._only(body, ("projects",), "body")
        projects = []
        for index, value in enumerate(self._list(given["projects"], "projects", 0, limits["survey_max"])):
            where = "projects[%d]" % index
            project = self._only(value, PROJECT_FIELDS, where)
            self._line(project["name"], where + ".name", limits["project_max"])
            self._repo(project["repo"], where + ".repo")
            if project["sha"] is not None and not validation.is_head_sha(project["sha"]):
                raise self.jobs._bad(where + ".sha", "head_sha")
            for field in ("active_days", "commits", "last_commit"):
                self._number(project[field], where + "." + field)
            self._boolean(project["chosen"], where + ".chosen")
            self._line(project["reason"], where + ".reason", limits["note_max"], optional=True)
            projects.append(project)
        chosen = [project["name"] for project in projects if project["chosen"]]
        if len(set(chosen)) != len(chosen):
            raise self.jobs._bad("projects", "unique_names")
        text = _canonical(projects)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            run = self._own_run(connection, caller, run_id)
            if run["survey"] is not None and run["survey"] != text:
                raise ServiceError(409, "record_conflict")
            if run["survey"] is None:
                if len(chosen) > json.loads(run["definition"])["projects_max"]:
                    raise self.jobs._bad("projects", "too_many_chosen")
                connection.execute("UPDATE scout_runs SET survey = ? WHERE id = ?", (text, run["id"]))
                self._record(connection, caller, "scout_run.surveyed", now,
                             {"run_id": run["id"], "agent_id": run["agent_id"], "chosen": chosen,
                              "considered": len(projects)}, names=", ".join(chosen) or "none",
                             name=json.loads(run["definition"])["name"])
        return {"stored": {"chosen": chosen}}

    def _task(self, value: Any, where: str) -> Dict[str, Any]:
        limits = self.settings["limits"]
        task = self._only(value, TASK_FIELDS, where)
        self._line(task["title"], where + ".title", limits["title_max"])
        self._text(task["outcome"], where + ".outcome", limits["prose_max"])
        self._text(task["why"], where + ".why", limits["prose_max"])
        self._one_of(task["size"], where + ".size", SIZES)
        self._repo(task["repo"], where + ".repo")
        for item in self._list(task["done_when"], where + ".done_when", 1, limits["done_when_max"]):
            self._text(item, where + ".done_when", limits["done_when_item_max"])
        task["evidence"] = self._evidence(task["evidence"], where)
        if task["intention"] is not None:
            self._one_of(task["intention"], where + ".intention", tuple(self.intentions))
        task["importance"] = self._one_of(task["importance"] or "normal", where + ".importance", IMPORTANCES)
        if task["importance"] == "critical" or task["critical_why"] is not None:
            self._text(task["critical_why"], where + ".critical_why", limits["prose_max"])
        return task

    def _evidence(self, value: Any, where: str) -> List[Dict[str, Any]]:
        limits = self.settings["limits"]
        evidence = []
        for value_ in self._list(value, where + ".evidence", 0, limits["evidence_max"]):
            entry = self._only(value_, EVIDENCE_FIELDS, where + ".evidence")
            self._line(entry["path"], where + ".evidence.path", limits["path_max"])
            self._whole(entry["line"], where + ".evidence.line", 1, 10 ** 9)
            self._text(entry["quote"], where + ".evidence.quote", limits["quote_max"])
            self._text(entry["shows"], where + ".evidence.shows", limits["shows_max"])
            evidence.append(entry)
        return evidence

    def _finding(self, value: Any, where: str) -> Dict[str, Any]:
        finding = self._only(value, FINDING_FIELDS, where)
        for field in ("finding", "who_when", "consequence"):
            self._text(finding[field], where + "." + field, self.settings["limits"]["prose_max"])
        finding["evidence"] = self._evidence(finding["evidence"], where)
        return finding

    def _session(self, body: Any) -> Dict[str, Any]:
        limits = self.settings["limits"]
        given = self._only(body, SESSION_FIELDS, "body")
        self._line(given["project"], "project", limits["project_max"])
        if given["session_id"] is not None and not validation.is_session_id(given["session_id"]):
            raise self.jobs._bad("session_id", "session_id")
        self._one_of(given["outcome"], "outcome", (DONE, FAILED))
        self._line(given["note"], "note", limits["note_max"], optional=True)
        if given["summary"] is not None:
            self._text(given["summary"], "summary", limits["prose_max"])
        self._number(given["cost_usd"], "cost_usd")
        self._number(given["duration_ms"], "duration_ms")
        given["tasks"] = [self._task(value, "tasks[%d]" % index) for index, value in
                          enumerate(self._list(given["tasks"], "tasks", 0, limits["tasks_max_limit"]))]
        given["refused"] = [self._only(value, REFUSED_FIELDS, "refused") for value in
                            self._list(given["refused"], "refused", 0, limits["refused_max"])]
        for entry in given["refused"]:
            self._line(entry["title"], "refused.title", limits["title_max"])
            self._line(entry["reason"], "refused.reason", limits["note_max"])
        if given["role"] is not None:
            self._one_of(given["role"], "role", (SCOUT, CHOOSER))
        given["findings"] = [self._finding(value, "findings[%d]" % index) for index, value in enumerate(
            self._list(given["findings"] or [], "findings", 0, limits["findings_max"]))]
        # A scout only adds to the pool; turning findings into tasks is the chooser's.
        if given["role"] == SCOUT:
            self._one_of(given["intention"], "intention", tuple(self.intentions))
            self._list(given["tasks"], "tasks", 0, 0)
        elif given["findings"]:
            raise self.jobs._bad("findings", "list", min=0, max=0)
        return given

    @staticmethod
    def _session_number(value: Any) -> int:
        number = validation.parse_non_negative_int(value)
        if not number or number > 1000:
            raise ServiceError(404, "scout_run_not_found")
        return number

    def store_session(self, caller: Caller, run_id: Any, number: Any, body: Any) -> Dict[str, Any]:
        """One session's answer. Its tasks become scout tasks here, or are refused with why."""
        n = self._session_number(number)
        given = self._session(body)
        text = _canonical(given)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            run = self._own_run(connection, caller, run_id)
            definition = json.loads(run["definition"])
            existing = connection.execute("SELECT * FROM scout_sessions WHERE run_id = ? AND n = ?",
                                          (run["id"], n)).fetchone()
            if existing is not None:
                if existing["sha256"] != _sha256(text):
                    raise ServiceError(409, "record_conflict")
                return json.loads(existing["result"])
            project = next((entry for entry in json.loads(run["survey"] or "[]")
                            if entry["chosen"] and entry["name"] == given["project"]), None)
            if project is None:
                raise self.jobs._bad("project", "not_chosen")
            if len(given["tasks"]) > definition["tasks_max"]:
                raise self.jobs._bad("tasks", "list", min=0, max=definition["tasks_max"])
            if given["role"] == SCOUT and given["intention"] not in json.loads(run["intentions"] or "[]"):
                raise self.jobs._bad("intention", "one_of", values=", ".join(json.loads(run["intentions"] or "[]")) or "-")
            result: Dict[str, Any] = {"accepted": [], "refused": []}
            held = self._held_repos(connection)
            listed = {(entry["repo"].lower(), title_key(entry["title"])) for entry in self.events.known(connection)}
            for task in given["tasks"]:
                # The survey says which repo this is; a session names one only when it says none.
                repo = project["repo"] or task["repo"]
                reason = None
                if project["repo"] is None and repo is not None and repo.lower() not in held:
                    reason = "repo_not_held"
                elif connection.execute(
                        "SELECT 1 FROM scout_tasks WHERE title_key = ? AND COALESCE(repo, project) = ? COLLATE NOCASE",
                        (title_key(task["title"]), repo or given["project"])).fetchone():
                    reason = "already_proposed"
                elif repo is not None and (repo.lower(), title_key(task["title"])) in listed:
                    reason = "already_listed"
                if reason:
                    result["refused"].append({"title": task["title"], "reason": self.settings["refusals"][reason]})
                    continue
                kept = dict(task, repo=repo)
                task_n = connection.execute(
                    "INSERT INTO scout_tasks (agent_id, run_id, project, repo, sha, title_key, body, state, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (run["agent_id"], run["id"], given["project"], repo, project["sha"], title_key(task["title"]),
                     _canonical(kept), WAITING, now)).lastrowid
                ref = REF_PREFIX + str(task_n)
                result["accepted"].append(ref)
                self._record(connection, caller, "scout_task.proposed", now,
                             {"ref": ref, "run_id": run["id"], "agent_id": run["agent_id"], "repo": repo,
                              "sha": project["sha"], "title": task["title"]},
                             name=definition["name"], where=repo or given["project"])
            connection.execute("INSERT INTO scout_sessions (run_id, n, body, sha256, result, stored_at)"
                               " VALUES (?, ?, ?, ?, ?, ?)",
                               (run["id"], n, text, _sha256(text), _canonical(result), now))
            scouted = given["role"] == SCOUT and given["outcome"] == DONE
            self._record(connection, caller, "scout_run.scout_done" if scouted
                         else "scout_run.session_" + given["outcome"], now,
                         {"run_id": run["id"], "agent_id": run["agent_id"], "session": n, "project": given["project"],
                          "session_id": given["session_id"], "cost_usd": given["cost_usd"], "note": given["note"],
                          "role": given["role"], "intention": given["intention"],
                          "findings": [finding["finding"] for finding in given["findings"]],
                          "accepted": result["accepted"], "refused": given["refused"] + result["refused"]},
                         name=definition["name"], note=given["note"] or "-", project=given["project"],
                         intention=self.intentions.get(given["intention"], {}).get("name", "-"),
                         count=len(given["findings"] if scouted else result["accepted"]))
            return result

    def _transcript_path(self, run_id: str, n: int) -> str:
        # run_id matched RUN_ID and n is a number, so neither can step out of the folder.
        return os.path.join(self.jobs.transcript_files.root_dir, "scouts", run_id, "s%d.jsonl" % n)

    def store_transcript(self, caller: Caller, run_id: Any, number: Any, data: bytes) -> Dict[str, Any]:
        """Taken whatever the run's state: a cancelled session still leaves its record."""
        n = self._session_number(number)
        digest = hashlib.sha256(data).hexdigest()
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            run = self._own_run(connection, caller, run_id, live=False)
            existing = connection.execute("SELECT * FROM scout_transcripts WHERE run_id = ? AND n = ?",
                                          (run["id"], n)).fetchone()
            if existing is not None and existing["sha256"] != digest:
                raise ServiceError(409, "record_conflict")
            if existing is None:
                self.jobs.transcript_files.write(self._transcript_path(run["id"], n), data)
                connection.execute("INSERT INTO scout_transcripts VALUES (?, ?, ?, ?, ?)",
                                   (run["id"], n, len(data), digest, now))
                self._record(connection, caller, "scout_run.transcript_stored", now,
                             {"run_id": run["id"], "session": n, "bytes": len(data), "sha256": digest},
                             name=json.loads(run["definition"])["name"])
        return {"stored": {"bytes": len(data), "sha256": digest}}

    def read_transcript(self, run_id: Any, number: Any) -> bytes:
        n = self._session_number(number)
        with self.store.reading() as connection:
            run = self._run(connection, run_id)
            if connection.execute("SELECT 1 FROM scout_transcripts WHERE run_id = ? AND n = ?",
                                  (run["id"], n)).fetchone() is None:
                raise ServiceError(404, "transcript_not_found")
        return self.jobs.transcript_files.read(self._transcript_path(run["id"], n))

    # ------------------------------------------------------------------ scout tasks

    def _task_row(self, connection: sqlite3.Connection, number: Any) -> sqlite3.Row:
        found = validation.parse_non_negative_int(number)
        row = None if found is None else connection.execute("SELECT * FROM scout_tasks WHERE n = ?",
                                                            (found,)).fetchone()
        if row is None:
            raise ServiceError(404, "scout_task_not_found")
        return row

    def _task_dict(self, connection: sqlite3.Connection, row: sqlite3.Row,
                   held: Dict[str, List[str]]) -> Dict[str, Any]:
        agent = connection.execute("SELECT name FROM scouts WHERE id = ?", (row["agent_id"],)).fetchone()
        job = connection.execute("SELECT status FROM jobs WHERE id = ?", (row["job_id"],)).fetchone() \
            if row["job_id"] else None
        task = dict(json.loads(row["body"]), n=row["n"], ref=REF_PREFIX + str(row["n"]), agent_name=agent["name"],
                    machines=held.get((row["repo"] or "").lower(), [None])[1:],
                    job_status=job["status"] if job else None)
        for column in ("agent_id", "run_id", "project", "repo", "sha", "state", "created_at", "decided_by",
                       "decided_at", "job_id"):
            task[column] = row[column]
        task["importance"] = task.get("importance") or "normal"
        task["film"] = self.films.shown(connection, SCOUT_TASK, task["ref"])
        return task

    def require_film_owner(self, connection: sqlite3.Connection, caller: Caller, ref: str) -> None:
        """A film of a scout task is written by the worker whose live run proposed it."""
        row = self._task_row(connection, ref[len(REF_PREFIX):] if ref.startswith(REF_PREFIX) else None)
        self._own_run(connection, caller, row["run_id"])

    def list_tasks(self) -> Dict[str, Any]:
        """Everything waiting, then the latest decided ones up to the page's limit."""
        with self.store.reading() as connection:
            held = self._held_repos(connection)
            rows = connection.execute("SELECT * FROM scout_tasks WHERE state = ? ORDER BY n DESC", (WAITING,)).fetchall()
            rows += connection.execute("SELECT * FROM scout_tasks WHERE state != ? ORDER BY decided_at DESC, n DESC LIMIT ?",
                                       (WAITING, self.settings["tasks_shown"])).fetchall()
            return {"tasks": [self._task_dict(connection, row, held) for row in rows]}

    def _decide(self, connection: sqlite3.Connection, caller: Caller, row: sqlite3.Row, state: str, now: float,
                job_id: Optional[str] = None) -> None:
        connection.execute("UPDATE scout_tasks SET state = ?, decided_by = ?, decided_at = ?, job_id = ? WHERE n = ?",
                           (state, caller.name, now, job_id, row["n"]))
        ref = REF_PREFIX + str(row["n"])
        title = json.loads(row["body"])["title"]
        self.jobs._record(connection, caller, "scout_task." + state, None, now, job_id=job_id,
                          subject="%s:%s" % (MODULE_ID, ref),
                          detail={"ref": ref, "agent_id": row["agent_id"], "run_id": row["run_id"], "job_id": job_id},
                          fields={"title": title, "job_id": job_id or "-"})

    def _waiting_task(self, connection: sqlite3.Connection, number: Any) -> sqlite3.Row:
        row = self._task_row(connection, number)
        if row["state"] != WAITING:
            raise ServiceError(409, "scout_task_decided", {"state": row["state"]})
        return row

    def dismiss_task(self, caller: Caller, number: Any) -> Dict[str, Any]:
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            row = self._waiting_task(connection, number)
            self._decide(connection, caller, row, DISMISSED, now)
            return {"task": self._task_dict(connection, self._task_row(connection, number), {})}

    def approve_task(self, caller: Caller, number: Any, body: Any = None) -> Dict[str, Any]:
        """The owner's one press: the job is made in the same transaction, the way an approved plan
        block's is. Its text is screened on the way in, so it may come back held. `details` are
        what was settled in a discussion about it."""
        given = self._only(body or {}, ("details",), "body")
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            row = self._waiting_task(connection, number)
            if row["repo"] is None:
                raise ServiceError(409, "scout_task_no_repo")
            held = self._held_repos(connection)
            if row["repo"].lower() not in held:
                raise ServiceError(409, "scout_repo_not_held", {"repo": row["repo"]})
            task = self._task_dict(connection, row, held)
            task_ref = "%s:%s" % (MODULE_ID, task["ref"])
            prompt, taken = self.jobs._with_order_parts(connection, given, KIND_CODE, {
                "id": None, "repo": row["repo"], "task_ref": task_ref, "prompt": self._work_order(task)})
            premise = from_evidence(task["sha"], task["evidence"], self.jobs.config["premise_limits"])
            job = self.jobs._insert_job(connection, caller, now, status=JOB_QUEUED, kind=KIND_CODE,
                                        title=task["title"], prompt=prompt, repo=row["repo"],
                                        base_branch=None, pin_machine=None, task_ref=task_ref,
                                        required_checks=task["done_when"], premise=premise)
            self.jobs._record(connection, caller, "job.enqueued", job, now,
                              detail={"status": job["status"], "hold_exempt": False, "repo": row["repo"],
                                      "base_branch": None, "pin_machine": None, "task_ref": task_ref,
                                      "kind": KIND_CODE, **({"premise": "scout"} if premise else {}),
                                      **taken(job["id"], now)})
            self._decide(connection, caller, row, APPROVED, now, job_id=job["id"])
            return {"task": self._task_dict(connection, self._task_row(connection, number), held),
                    "job": self.jobs._job_dict(job, now)}

    def task_order(self, number: Any) -> Dict[str, Any]:
        """What the coding agent would be given if this waiting task were approved now."""
        with self.store.reading() as connection:
            task = self._task_dict(connection, self._waiting_task(connection, number), {})
            return {"task_ref": "%s:%s" % (MODULE_ID, task["ref"]), "repo": task["repo"], "title": task["title"],
                    "prompt": self._work_order(task)}

    def _work_order(self, task: Dict[str, Any]) -> str:
        """The coding run's prompt. Every line a model wrote is kept to one line or set in a quote,
        so none of it can pass for one of the headings."""
        words = self.settings["work_order"]
        seen = [render_template(words["evidence_line"], {
            "path": _one_line(entry["path"]), "line": entry["line"], "shows": _one_line(entry["shows"]),
            "quote": "\n".join("  > " + line for line in entry["quote"].splitlines())}) for entry in task["evidence"]]
        return render_template(words["template"], {
            "title": task["title"], "agent": task["agent_name"], "project": _one_line(task["project"]),
            "short_sha": (task["sha"] or words["no_commit"])[:12], "outcome": _one_line(task["outcome"]),
            "why": _one_line(task["why"]),
            "done_when": "\n".join("- [ ] " + _one_line(item) for item in task["done_when"]),
            "evidence": "\n".join(seen) or words["no_evidence"]})
