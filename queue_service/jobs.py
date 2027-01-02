"""The rules of the queue (SPEC, A job and its states; Machines; The trace), with no HTTP in them.

Every method that changes a job writes the change and its trace event in one transaction.
The only calls made outside a transaction are to the pull request host (merge, view, close),
so a slow `gh` never holds the database lock; their results are recorded in a transaction of
their own afterwards.

Identity comes only from the `Caller` the key resolved to. Nothing in a request body can
name a machine, an actor or a role.
"""
from __future__ import annotations

import dataclasses
import itertools
import functools
import json
import os
import secrets
import sqlite3
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Set

from queue_service import attention, background, decisions, deliveries, fixes, links, merge_concerns, merge_repair, merge_watch, merge_when_green, modules, premise as premises, preflight, refresh, trash, execution_graph as graph, final_reports, results, review_gate, plan_outcomes, task_dispositions, live_output, model_calls, notifications, research, run_outcomes, trace, transcripts, validation
from queue_service.decision_archive import DecisionArchive
from queue_service.errors import ServiceError, missing_field, render_template
from queue_service.owner_settings import OwnerSettings
from queue_service.pull_requests import OPEN, MERGED, PullRequestHost, PullRequestState, no_answer
from queue_service.store import Store
from queue_service import recovery, worker_about
from queue_service.research import KIND_CHECK, KIND_CODE, KIND_FIX, KIND_RESEARCH
from queue_service import places
from queue_service.states import DELIVERED, DELIVERING, IN_REVIEW, LANDED, MERGING, PR_OPEN, RESTING, resting
from queue_service.states import MERGED as MERGED_STATUS
from queue_service.scout_schema import RUN_ID
from queue_service.keys import APPROVER, RESEARCHER, SERVICE_CALLER, TRIAGER, WORKER, Caller, require_repo

HELD = "held"
QUEUED = "queued"
CLAIMED = "claimed"
RUNNING = "running"
CHANGES_REQUESTED = "changes_requested"
REJECTED = "rejected"
FAILED = "failed"
CANCELLED = "cancelled"
# A research job's two ends: its report waits on the owner, then its plan is queued.
REPORTED = "reported"
PLANNED = "planned"
# Research that found the tasks better kept apart. Final: nothing waits on the owner, and like
# merged and planned it cannot be requeued, cancelled or rejected.
DECLINED = "declined"
# A plan check that gave its answer. Final; the verdict is in its stored report.
CHECKED = "checked"
# A fix that answered for each of its pull requests. Final.
HANDLED = fixes.HANDLED

GRAPH_STOPS = ("parked", "partial", "disposition_pending")
JOB_STATUSES = GRAPH_STOPS + ("archived", HELD, QUEUED, CLAIMED, RUNNING, IN_REVIEW, DELIVERING, DELIVERED, PR_OPEN,
                MERGING, MERGED_STATUS, CHANGES_REQUESTED,
                REJECTED, FAILED, CANCELLED, REPORTED, PLANNED, DECLINED, CHECKED, HANDLED)
LEASED_STATUSES = (CLAIMED, RUNNING)
CANCELLABLE_STATUSES = GRAPH_STOPS + (HELD, QUEUED, CLAIMED, RUNNING, FAILED, CHANGES_REQUESTED)
REQUEUEABLE_STATUSES = GRAPH_STOPS + (FAILED, REJECTED, CANCELLED)
# A run of a plan that is not being worked on and will not move by itself.
# One that is being delivered or merged is neither: the plan waits for that to end.
SETTLED_STATUSES = GRAPH_STOPS + ("archived", REJECTED, FAILED, CANCELLED) + RESTING + LANDED
LIVE_CHECK_STATUSES = (HELD, QUEUED, CLAIMED, RUNNING)

JOB_COLUMNS = ("id", "title", "prompt", "repo", "base_branch", "pin_machine", "task_ref", "source", "status",
               "machine", "lease_until", "attempt", "round", "branch", "session_id", "pr_url", "head_sha",
               "base_sha", "delivered_sha", "how", "change", "finishes", "head_repo", "feedback", "note", "created_at", "updated_at", "released_at", "started_at",
               "kind", "ticket_refs", "context_refs", "note_paths", "watch_id", "input_key", "parent_job", "block",
               "targets", "prerequisite_refs", "premise", "fix_job", "origin")
# Lists, stored as JSON text.
JSON_COLUMNS = ("ticket_refs", "context_refs", "note_paths", "targets", "prerequisite_refs", "premise", "origin", "change",
                "finishes")
# What a job is and was given never changes after it is added.
FIXED_COLUMNS = {"id", "created_at", "source", "kind", "ticket_refs", "context_refs", "note_paths", "watch_id",
                 "input_key", "parent_job", "block", "targets", "prerequisite_refs", "premise", "origin"}
# `graph_version` and `source_keys` are given once: by a new attempt of a job that had no steps (`_new_attempt`).
UPDATABLE_COLUMNS = frozenset(JOB_COLUMNS + ("graph_started", "preflight", "recovery", "graph_version", "source_keys", "refresh")) - FIXED_COLUMNS
RESEARCH_ONLY_FIELDS = ("ticket_refs", "context_refs", "prerequisite_refs", "note_paths", "watch_id", "input_key")
RESEARCH_CAP_WINDOW_SECONDS = 24 * 3600

# What triage may record. Only `run` lets the triager that recorded it release the job.
TRIAGE_DECISIONS = ("run", "would_run", "capped", "ask")
TRIAGE_SIZES = ("small", "medium", "large")
TRIAGE_RUN = "run"
# What triage may do: off makes no model call at all, shadow only says what it would run, act
# may start work. Set by an approver, read back from the trace.
TRIAGE_MODES = ("off", "shadow", "act")
TRIAGE_OFF, _, TRIAGE_ACT = TRIAGE_MODES
TRIAGE_CAP_WINDOW_SECONDS = 24 * 3600
# What a worker may say about its machine, with no job.
MACHINE_EVENT_KINDS = ("worker.waiting", "worker.has_room", "worker.error", "worker.isolation_passed",
                       "worker.isolation_failed", "worker.notes_unavailable", "worker.settings_applied",
                       "worker.clone_made", "worker.clone_removed",
                       # A call refused in the check before a run, when the job is nobody's yet.
                       "tool.denied")
# How a run triage started can end. Only the first was worth starting.
TRIAGE_WORTH_IT = "job.accepted"  # taking its branch says as much as merging it
TRIAGE_SETTLED = (TRIAGE_WORTH_IT, "job.rejected", "job.cancelled", "run.failed", "graph.decision")


def _settles(kind: str, detail: str) -> bool:
    """Whether an event of a TRIAGE_SETTLED kind ended its run, or left it waiting on the owner."""
    detail = json.loads(detail)
    if kind == "run.failed":
        # The result before it is still the owner's to accept. The run goes on in a new attempt.
        return not (detail.get("kept_in_review") or detail.get("retry_scheduled"))
    if kind == "graph.decision":
        # The owner accepted a finding of nothing to change, which archives the job unmerged.
        return detail.get("decision") == "disposition" and detail.get("state") == "accept"
    return True


JOB_ID_PREFIX = "jb_"
JOB_ID_RANDOM_BYTES = 6  # 12 hex characters


# How GitHub says that a check has not come to an end.
CHECKS_RUNNING = ("PENDING", "QUEUED", "IN_PROGRESS", "EXPECTED", "WAITING", "REQUESTED")


TODAY = "today"  # the view of the job list that brings what a press is about
DECIDED_ON = (IN_REVIEW, PR_OPEN, DELIVERING, MERGING, MERGED_STATUS, DELIVERED)

class MergeProblem(str):
    """Why a pull request was not merged, with which check said so and what it saw, so that what to do
    next does not have to be read out of a sentence (SPEC, When something fails)."""

    def __new__(cls, text: str, key: str, **seen: str) -> "MergeProblem":
        problem = super().__new__(cls, text)
        problem.seen = dict(seen, problem=key)
        return problem


class JobService:
    def __init__(self, store: Store, config: Dict[str, Any], pull_request_host: PullRequestHost,
                 clock: Callable[[], float] = time.time, settings: Optional[OwnerSettings] = None) -> None:
        self.store = store
        self.owner_settings = settings or OwnerSettings()
        self.config = config
        self.limits = config["limits"]
        self.pull_request_host = pull_request_host
        self.clock = clock
        self.sleep: Callable[[float], None] = time.sleep  # between two tries at GitHub
        # What nobody waits for: a merge that follows a delivery, and asking whether gh works here.
        self.beside: Callable[[Callable[[], Any]], None] = lambda call: threading.Thread(target=call, daemon=True).start()
        with store.reading() as connection:
            self.machine_ways = deliveries.machine_ways(connection)
        self.host_ready = deliveries.HostReady(self)
        self.transcript_files = transcripts.TranscriptFiles(os.path.join(store.state_dir, config["transcripts_dir"]))
        self.live_files = live_output.LiveFiles(os.path.join(store.state_dir, config["live_dir"]))
        self.report_checker = research.ReportChecker(config)
        self.check_report_checker = research.CheckReportChecker(config)
        # Where the run outcomes window is written for other software. None: no file.
        self.run_outcomes_export_path: Optional[str] = None
        self.claude_logins_export_path: Optional[str] = None
        # The long copy of the decision record. None: no copy.
        self.decision_archive: Optional[DecisionArchive] = None
        self._export_lock = threading.Lock()
        self._noticing = threading.Lock()
        self.repairing = threading.Lock()  # one automatic repair at a time (merge_repair.py)
        self.merges_under_way: Set[str] = set()  # jobs a thread of this process is merging now
        self.waits_under_way: Set[str] = set()  # jobs whose waiting merge a thread is judging now (merge_when_green.py)
        self._asked_about: Dict[str, int] = {}  # job -> which look at GitHub last asked whether its pull request was merged
        self._looks = itertools.count(1)
        self.pull_request_news = threading.Event()  # a pull request may look different now: the next look is soon

    # ------------------------------------------------------------------ helpers

    def _reason(self, key: str, **fields: Any) -> str:
        return render_template(self.config["field_reasons"][key], fields)

    def _bad(self, field: str, reason_key: str, **fields: Any) -> ServiceError:
        return ServiceError(400, "invalid_field", {"field": field, "reason": self._reason(reason_key, **fields)})

    def _require_object(self, body: Any) -> Dict[str, Any]:
        if not isinstance(body, dict):
            raise ServiceError(400, "bad_json")
        return body

    def _text(self, body: Dict[str, Any], field: str, max_length: int, required: bool,
              single_line: bool) -> Optional[str]:
        value = body.get(field)
        if value is None:
            if required:
                raise missing_field(field)
            return None
        check = validation.is_single_line_text if single_line else validation.is_text
        if not check(value, 1, max_length):
            raise self._bad(field, "single_line" if single_line else "text_length", min=1, max=max_length)
        return value

    def _job_dict(self, row: sqlite3.Row, now: float) -> Dict[str, Any]:
        job = {column: row[column] for column in JOB_COLUMNS}
        job["kind"] = job["kind"] or KIND_CODE  # a row from before research
        for column in JSON_COLUMNS:
            job[column] = json.loads(job[column]) if job[column] is not None else None
        job["stalled"] = bool(row["status"] in LEASED_STATUSES and row["lease_until"] is not None
                              and row["lease_until"] < now)
        job["can_deliver"] = deliveries.can_deliver(self, row)
        if row["preflight"]:
            job["preflight"] = preflight.state(row)
        if row["manual_release"]:
            job["manual_release"] = True
        following = refresh.said_of(row)
        if following:
            job["refresh"] = following
        if row["recovery"] and not row["round"]:
            job["recovery"] = json.loads(row["recovery"])
        if row["required_checks"] or row["graph_version"]:
            job["required_checks"] = json.loads(row["required_checks"] or "[]")
        if row["graph_version"]:
            job["graph_version"] = row["graph_version"]
        if row["source_keys"] or row["graph_version"]:
            job["source_keys"] = json.loads(row["source_keys"] or "{}")
        return job

    def _load(self, connection: sqlite3.Connection, job_id: Any) -> sqlite3.Row:
        if not validation.is_job_id(job_id):
            raise ServiceError(404, "job_not_found")
        row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise ServiceError(404, "job_not_found")
        return row

    def _update(self, connection: sqlite3.Connection, job_id: str, now: float, **changes: Any) -> sqlite3.Row:
        unknown = set(changes) - UPDATABLE_COLUMNS
        if unknown:
            raise ValueError("not updatable: " + ", ".join(sorted(unknown)))
        changes["updated_at"] = now
        assignments = ", ".join("{} = ?".format(column) for column in changes)
        connection.execute("UPDATE jobs SET {} WHERE id = ?".format(assignments), list(changes.values()) + [job_id])
        return connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()

    def _require_status(self, job: sqlite3.Row, allowed: Iterable[str]) -> None:
        allowed = tuple(allowed)
        if job["status"] not in allowed:
            raise ServiceError(409, "wrong_state", {"status": job["status"], "expected": " or ".join(allowed)})

    def _require_owner(self, connection: sqlite3.Connection, caller: Caller, job: sqlite3.Row) -> None:
        if job["machine"] == caller.machine:
            return
        claimed_before = connection.execute("SELECT 1 FROM claims WHERE job_id = ? AND machine = ? LIMIT 1",
                                            (job["id"], caller.machine)).fetchone()
        if claimed_before:
            # This machine held the job once and lost it (lease out, requeue): it must stop.
            raise ServiceError(409, "not_this_machines_job")
        raise ServiceError(403, "not_job_owner")

    def _record(self, connection: sqlite3.Connection, caller: Caller, kind: str, job: Optional[sqlite3.Row],
                now: float, detail: Optional[Dict[str, Any]] = None, fields: Optional[Dict[str, Any]] = None,
                attempt: Optional[int] = None, round_number: Optional[int] = None,
                job_id: Optional[str] = None, summary_key: Optional[str] = None,
                subject: Optional[str] = None, ts: Optional[float] = None) -> None:
        """Append a service-written event. Actor, role and machine always come from `caller`.
        `summary_key` picks another summary for the same kind (an approval with no job)."""
        detail = dict(detail or {})
        if kind == "job.enqueued" and job is not None and job["base_branch"] != detail.get("base_branch"):
            detail.update(base_asked=detail.get("base_branch"), base_branch=job["base_branch"])
        if kind in merge_watch.NEWS:
            self.pull_request_news.set()
        summary_fields: Dict[str, Any] = {"actor": caller.name, "role": caller.role,
                                          "machine": caller.machine or "-"}
        if job is not None:
            job_id = job["id"]
            attempt = job["attempt"] if attempt is None else attempt
            round_number = job["round"] if round_number is None else round_number
            summary_fields.update({
                "job_id": job["id"], "repo": job["repo"], "title": job["title"], "status": job["status"],
                "branch": job["branch"] or "-", "pr_url": job["pr_url"] or "-",
                "short_sha": (job["head_sha"] or "-")[:12],
            })
        summary_fields.update({"attempt": attempt, "round": round_number})
        summary_fields.update(detail)
        summary_fields.update(fields or {})
        summary = render_template(self.config["event_summaries"][summary_key or kind], summary_fields)
        seq = trace.append_event(
            connection, event_id=trace.new_service_event_id(), ts=now if ts is None else ts, received_at=now, job_id=job_id,
            actor=caller.name, actor_role=caller.role,
            machine=caller.machine if caller.role == WORKER else None,
            attempt=attempt, round_number=round_number, kind=kind,
            summary=summary[: self.limits["event_summary_max"]], detail=detail, subject=subject,
        )
        # What the owner decided is kept with what it was about.
        decisions.record(connection, modules.installed(), seq, now)

    # ------------------------------------------------------------------ leases (SPEC, Machines)

    def _settle_expired_leases_in(self, connection: sqlite3.Connection, now: float) -> None:
        expired = connection.execute(
            "SELECT * FROM jobs WHERE status = ? AND lease_until IS NOT NULL AND lease_until < ?", (CLAIMED, now)
        ).fetchall()
        for job in expired:
            # A claim that never started goes back to where it waited. In a feedback round the
            # job stays with its machine, because the worktree and session are there.
            if job["round"] == 0:
                updated = self._update(connection, job["id"], now, status=QUEUED, machine=None, lease_until=None)
            else:
                updated = self._update(connection, job["id"], now, status=CHANGES_REQUESTED, lease_until=None)
            self._record(connection, SERVICE_CALLER, "job.lease_expired", updated, now,
                         detail={"from_status": CLAIMED, "to_status": updated["status"],
                                 "lease_until": job["lease_until"], "lost_by": job["machine"]},
                         fields={"machine": job["machine"]})
            if job["round"] == 0:
                for ref in graph.changed(connection, updated):
                    # Its source could not take back a job that a machine held. Now it waits again, on a text that is gone.
                    modules.tasks_of(connection, ref).lapse(connection, self, ref, now)
        for job in self._lost_runs(connection, now):
            # A run whose work is verified keeps its attempt for as long as a run may take at all: a machine that
            # was only cut off then hands in what it has, and does not find it done again from the start.
            if (job["graph_version"] and now - (job["graph_started"] or now) < self.config["graph"]["max_seconds"]
                    and graph.awaits_hand_in(connection, job)):
                continue
            self._fail_lost_run(connection, job, now)

    def _lost_runs(self, connection: sqlite3.Connection, now: float) -> List[sqlite3.Row]:
        """Runs whose machine reports but has long stopped renewing them."""
        return connection.execute(
            "SELECT j.* FROM jobs j JOIN workers w ON w.machine = j.machine WHERE j.status = ? AND j.lease_until < ?"
            " AND w.last_seen >= ?", (RUNNING, now - self.config["lost_run_after_seconds"],
                                      now - self.config["worker_offline_after_seconds"])).fetchall()

    def _fail_lost_run(self, connection: sqlite3.Connection, job: sqlite3.Row, now: float) -> None:
        cleaned = run_outcomes.clean_run({"failure_mode": "run_lost"}, self.config["run_outcomes"])
        note = render_template(self.config["recovery"]["lost_note"], {"machine": job["machine"]})
        detail = {"outcome": "failed", "note": note, "cost_usd": None, "duration_ms": None,
                  "run_status": run_outcomes.FAILED, "failure_mode": "run_lost"}

        def leave_outcome(db: sqlite3.Connection, failed: sqlite3.Row) -> None:
            final_reports.seal(db, failed, now, "failed", note, cleaned)
            run_outcomes.insert(db, failed, recorded_at=now, machine=job["machine"], status=run_outcomes.FAILED,
                                outcome="failed", note=note, cleaned=cleaned, head_sha=None, cost_usd=None, duration_ms=None)
        self._run_failed(connection, SERVICE_CALLER, job, now, note, detail, cleaned, {}, None, leave_outcome)

    def _run_failed(self, connection: sqlite3.Connection, caller: Caller, job: sqlite3.Row, now: float,
                    note: Optional[str], detail: Dict[str, Any], cleaned: Dict[str, Any], body: Dict[str, Any],
                    steps: Any, leave_outcome: Callable[[sqlite3.Connection, sqlite3.Row], None]) -> sqlite3.Row:
        """A run is over without a result. It is tried again where `recovery.modes` says so, else it waits on the owner."""
        # A failed later round leaves the result before it as it was.
        kept_in_review = job["round"] > 0
        machine = job["machine"]
        job = self._update(connection, job["id"], now, status=resting(job) if kept_in_review else FAILED,
                           note=note, lease_until=None)
        detail["kept_in_review"] = kept_in_review
        if job["kind"] == KIND_FIX:
            fixes.free(self, connection, caller, job, now, render_template(
                self.config["fixes"]["note_failed"], {"note": note or "-"}))
        retry, stopped = recovery.decide(connection, job, now, self.config, cleaned["failure_mode"],
                                         cleaned["self_report"], steps, body)
        if retry:
            detail["retry_scheduled"] = True
        if stopped:
            detail["retry_stopped"] = stopped
        self._record(connection, caller, "run.failed", job, now, detail=detail,
                     fields={"note": note or "-", "machine": machine or "-"})
        leave_outcome(connection, job)
        if retry:
            return self._new_attempt(connection, SERVICE_CALLER, job, now, retry=retry)
        # A run of a plan just stopped moving: it may have been the last one.
        self._queue_plan_check(connection, job, now)
        return job

    def _settle_expired_leases(self, now: float) -> None:
        with self.store.reading() as connection:
            pending = connection.execute(
                "SELECT 1 FROM jobs WHERE status = ? AND lease_until IS NOT NULL AND lease_until < ? LIMIT 1",
                (CLAIMED, now)).fetchone() or self._lost_runs(connection, now)
        if pending:
            with self.store.transaction() as connection:
                self._settle_expired_leases_in(connection, now)

    # ------------------------------------------------------------------ reads

    def get_job(self, job_id: Any) -> Dict[str, Any]:
        now = self.clock()
        self._settle_expired_leases(now)
        with self.store.reading() as connection:
            row = self._load(connection, job_id)
            return self._with_changed_tasks(connection, row, self._job_dict(row, now))

    def _with_changed_tasks(self, connection: sqlite3.Connection, row: sqlite3.Row, job: Dict[str, Any]) -> Dict[str, Any]:
        """Which tasks of a waiting result, or of work that can be started over on its old text, say something else
        now, and what: {ref: revision}. A checked run says it of its result in the review packet."""
        if job["kind"] == KIND_CODE and (row["status"] in REQUEUEABLE_STATUSES or not row["graph_version"] and row["status"] in RESTING):
            job["changed_tasks"] = graph.changed(connection, row)
        if row["status"] == PR_OPEN and row["pr_url"]:
            job["merge_look"] = merge_watch.kept(connection, row)
            job["merges_when_green"] = merge_when_green.waiting(self.config, connection, row)
            job["lands_in_turn"] = merge_repair.in_line(self, connection, row)
        return job

    def require_seen_by(self, job_id: Any, machine: str) -> None:
        """404 for a job this machine never held, as if there were none."""
        with self.store.reading() as connection:
            job = self._load(connection, job_id)
            if job["machine"] != machine and not connection.execute(
                    "SELECT 1 FROM claims WHERE job_id = ? AND machine = ? LIMIT 1", (job["id"], machine)).fetchone():
                raise ServiceError(404, "job_not_found")

    def list_jobs(self, statuses: Optional[List[str]] = None, machine: Optional[str] = None,
                  view: Optional[str] = None) -> List[Dict[str, Any]]:
        if statuses is not None:
            if len(statuses) > self.limits["query_statuses_max"] or any(s not in JOB_STATUSES for s in statuses):
                raise ServiceError(400, "invalid_query", {"param": "status"})
        if machine is not None and not validation.is_machine_name(machine, self.limits["machine_max"]):
            raise ServiceError(400, "invalid_query", {"param": "machine"})
        if view not in (None, TODAY):
            raise ServiceError(400, "invalid_query", {"param": "view"})
        now = self.clock()
        self._settle_expired_leases(now)
        clauses: List[str] = []
        parameters: List[Any] = []
        if statuses:
            clauses.append("status IN ({})".format(", ".join("?" for _ in statuses)))
            parameters.extend(statuses)
        if machine is not None:
            clauses.append("machine = ?")
            parameters.append(machine)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.store.reading() as connection:
            connection.execute("BEGIN")  # one state of the database for every job in the answer
            rows = connection.execute(
                "SELECT * FROM jobs {} ORDER BY created_at DESC, rowid DESC".format(where), parameters).fetchall()
            jobs = [self._job_dict(row, now) for row in rows]
            for row, job in zip(rows, jobs):
                self._with_changed_tasks(connection, row, job)
                if job.get("graph_version") and job["status"] == "archived":
                    job["changed_refs"] = sorted(graph.changed(connection, row))
                if job.get("graph_version") and job["status"] == RUNNING:
                    steps = graph.history(connection, row)
                    a = graph.assignment(connection, row, steps)
                    job["execution"] = dict(node=a["node"], seq=a["seq"], started_at=row["graph_started"],
                                            last_result_at=steps[-1]["at"] if steps else None,
                                            cost_usd=sum(s["cost_usd"] for s in steps),
                                            repairs=max(0, sum(s["node"] == "implement" for s in steps)-1))
            if view == TODAY:
                self._with_what_waits(connection, rows, jobs, now)
        return jobs

    def _with_what_waits(self, connection: sqlite3.Connection, rows: List[sqlite3.Row],
                         jobs: List[Dict[str, Any]], now: float) -> None:
        """What your press is about: a checked job's review packet, and the check of a plan's finished runs."""
        assessed = functools.lru_cache(maxsize=None)(lambda plan: plan_outcomes.current(connection, plan))
        for row, job in zip(rows, jobs):
            if row["graph_version"] and row["status"] in DECIDED_ON:
                found = review_gate.summary(connection, row, now, self.config["graph"], assessed)
                if found is not None:
                    job["review_summary"] = found
            elif row["kind"] == KIND_RESEARCH and row["status"] == PLANNED:
                job["assessment"] = assessed(row["id"]) or {"state": "pending"}

    def background_pass(self, caller: Caller, body: Any) -> Dict[str, Any]:
        """Triage or the proposer says how a pass went."""
        body = self._require_object(body)
        problem = self._text(body, "problem", self.limits["note_max"], required=False, single_line=False)
        every, most = body.get("every_seconds"), self.config["attention"]["background"]["every_seconds_max"]
        if type(every) is not int or not 1 <= every <= most:
            raise self._bad("every_seconds", "whole_number", min=1, max=most)
        now = self.clock()
        with self.store.transaction() as connection:
            background.record(connection, caller.role, caller.name, now, every, problem)
        return {"now": now}

    def attention(self) -> Dict[str, Any]:
        """Everything that failed and is not being dealt with (SPEC, When something fails)."""
        now = self.clock()
        self._settle_expired_leases(now)
        with self.store.reading() as connection:
            return attention.read(connection, self.config, now)

    # ------------------------------------------------------------------ the bell (SPEC, Trash, bell and what needs you)

    def notifications(self, before: Optional[int], limit: int) -> Dict[str, Any]:
        with self.store.reading() as connection:
            return notifications.read(connection, self.config, before, limit)

    def report_failed_action(self, caller: Caller, body: Any) -> Dict[str, Any]:
        """A press in the app that did not go through. It changes nothing; it is written down."""
        body = self._require_object(body)
        if not validation.is_session_id(body.get("press")):
            raise self._bad("press", "press")
        most = self.config["notifications"]["message_max"]
        detail = {"press": body["press"], "message": self._text(body, "message", most, required=True, single_line=False)}
        for field in ("explanation", "next"):
            detail[field] = self._text(body, field, most, required=False, single_line=False)
        now = self.clock()
        with self.store.transaction() as connection:
            job = self._load(connection, body["job_id"]) if body.get("job_id") is not None else None
            if not self._told_before(connection, notifications.ACTION_FAILED, detail):
                self._record(connection, caller, notifications.ACTION_FAILED, job, now, detail=detail)
        return {"recorded": True}

    def mark_notifications_seen(self, caller: Caller, body: Any) -> Dict[str, Any]:
        """Read up to here. It only moves forward, and never past what has happened."""
        given = self._require_object(body).get("seq")
        if type(given) is not int or given < 1:
            raise self._bad("seq", "positive_int")
        now = self.clock()
        with self.store.transaction() as connection:
            newest = connection.execute("SELECT MAX(seq) FROM events").fetchone()[0] or 0
            mark = notifications.seen(connection)
            if min(given, newest) > mark:
                mark = min(given, newest)
                self._record(connection, caller, notifications.SEEN, None, now, detail={"seq": mark})
            return {"seen": mark, "unread": notifications.unread(connection, mark, self.config["notifications"]["unread_max"])}

    def list_workers(self) -> List[Dict[str, Any]]:
        now = self.clock()
        offline_after = self.config["worker_offline_after_seconds"]
        about_stale_after = self.config["worker_about"]["stale_after_seconds"]
        with self.store.reading() as connection:
            rows = connection.execute("SELECT * FROM workers ORDER BY machine").fetchall()
        return [{"machine": row["machine"], "last_seen": row["last_seen"], "repos": json.loads(row["repos"]),
                 "sessions_at_once": row["sessions_at_once"], "has_room": bool(row["has_room"]),
                 "waiting_for": row["waiting_for"], "state": row["state"], "reason": row["reason"],
                 # None until its worker has asked for them. False: it starts again with the new ones when it is done.
                 "settings_current": None if row["settings_digest"] is None
                 else row["settings_digest"] == self.owner_settings.worker_digest,
                 "online": row["last_seen"] >= now - offline_after,
                 "about": json.loads(row["about"]) if row["about"] else None, "about_at": row["about_at"],
                 "about_stale": row["about_at"] is not None and row["about_at"] < now - about_stale_after}
                for row in rows]

    def read_events(self, after: int, job_id: Optional[str], limit: int,
                    subject: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.store.reading() as connection:
            return trace.read_events(connection, after, job_id, limit, subject)

    def read_decisions(self, after: int, since: float, limit: int) -> Dict[str, Any]:
        """What the owner decided, oldest first (SPEC, The trace), and how far its long copy is."""
        with self.store.reading() as connection:
            rows, last = decisions.read(connection, after, since, limit)
        return {"decisions": rows, "last": last,
                "archive": self.decision_archive.status() if self.decision_archive else None}

    def tell_archive(self, kind: str, detail: Dict[str, Any]) -> None:
        with self.store.transaction() as connection:
            self._record(connection, SERVICE_CALLER, kind, None, self.clock(), detail=detail)

    def trajectory(self, ref: Any) -> Dict[str, Any]:
        """What a ref came from and what came of it (SPEC, The trace)."""
        limits = self.config["trajectory"]
        with self.store.reading() as connection:
            found = links.trajectory(connection, ref, modules.installed(), limits["nodes_max"],
                                     limits["events_max"]) if links.is_ref(ref) else None
        if found is None:
            raise ServiceError(404, "ref_not_found")
        return found

    # ------------------------------------------------------------------ sender

    def add_job(self, caller: Caller, body: Any) -> Dict[str, Any]:
        body = self._require_object(body)
        kind = body.get("kind", KIND_CODE)
        # A check job is the service's to make: no key adds one.
        if kind not in research.ADDABLE_KINDS:
            raise self._bad("kind", "one_of", values=", ".join(research.ADDABLE_KINDS))
        if caller.role == RESEARCHER and kind != KIND_RESEARCH:
            # The watcher's key starts read-only runs and nothing else. Traced as a refusal.
            raise ServiceError(403, "researcher_only_research")
        title = self._text(body, "title", self.limits["title_max"], required=True, single_line=True)
        prompt = self._text(body, "prompt", self.limits["prompt_max"], required=True, single_line=False)
        repo = body.get("repo")
        if repo is None:
            raise missing_field("repo")
        if not validation.is_repo_slug(repo, self.limits["repo_max"]):
            raise self._bad("repo", "repo")
        require_repo(caller, repo)
        base_branch = body.get("base_branch")
        if base_branch is not None and not validation.is_branch_name(base_branch, self.limits["base_branch_max"]):
            raise self._bad("base_branch", "branch")
        pin_machine = body.get("pin_machine")
        if pin_machine is not None and not validation.is_machine_name(pin_machine, self.limits["machine_max"]):
            raise self._bad("pin_machine", "machine")
        task_ref = self._text(body, "task_ref", self.limits["task_ref_max"], required=False, single_line=True)
        if task_ref and kind == KIND_RESEARCH:
            # One task_ref would stand in for the tickets that research has to cover.
            raise self._bad("task_ref", "only_for_code")
        manual = body.get("manual_release", False)
        if not isinstance(manual, bool):
            raise self._bad("manual_release", "boolean")
        if manual and kind != KIND_CODE:
            raise self._bad("manual_release", "only_for_code")
        given = self._research_fields(body, kind)
        self._check_premise_fields(body, kind)

        now = self.clock()
        with self.store.transaction() as connection:
            if modules.owns_ref(connection, task_ref):
                raise self._bad("task_ref", "module_ref")
            prompt, taken = self._with_order_parts(connection, body, kind, {
                "id": None, "repo": repo, "task_ref": task_ref, "prompt": prompt})
            premise = body.get("premise")
            if caller.role == RESEARCHER:
                self._require_researcher_may_add(connection, repo, given, now)
            exempt = caller.role == RESEARCHER
            job = self._insert_job(connection, caller, now, title=title, prompt=prompt, repo=repo,
                                   base_branch=base_branch, pin_machine=pin_machine, task_ref=task_ref,
                                   status=QUEUED if exempt else HELD, kind=kind,
                                   source_keys=body.get("source_keys"), required_checks=body.get("required_checks"),
                                   premise=premise, **({"manual_release": 1} if manual else {}), **given)
            self._record(connection, caller, "job.enqueued", job, now,
                         detail=dict({"status": job["status"], "hold_exempt": exempt, "repo": repo,
                                      "base_branch": base_branch, "pin_machine": pin_machine, "task_ref": task_ref,
                                      "kind": kind}, **(given if kind == KIND_RESEARCH else {}),
                                     **({"manual_release": True} if manual else {}),
                                     **({"premise": "sender"} if premise else {}), **taken(job["id"], now)))
            return self._job_dict(job, now)

    def _with_order_parts(self, connection: sqlite3.Connection, body: Dict[str, Any], kind: str, job: Dict[str, Any]):
        """The order with what this body asks modules to add to it, and what to call once the job has it."""
        text, taken = modules.order_parts(connection, self.config, body, job)
        if text and kind != KIND_CODE:
            raise self._bad("details", "only_for_code")
        if len(job["prompt"] + text) > self.limits["prompt_max"]:
            raise ServiceError(400, "details_too_long")
        return job["prompt"] + text, taken

    def _check_premise_fields(self, body: Dict[str, Any], kind: str) -> None:
        if body.get("premise") is not None and kind != KIND_CODE:
            raise self._bad("premise", "only_for_code")
        wrong = premises.problem(body["premise"], self.config["premise_limits"]) if body.get("premise") is not None else None
        if wrong:
            raise self._bad(wrong, "premise")

    def _goes_in_steps(self, repo: str) -> bool:
        repos = self.config["graph"]["repos"]
        return repos == ["*"] or any(repo.lower() == one.lower() for one in repos)

    def _insert_job(self, connection: sqlite3.Connection, caller: Caller, now: float, status: str,
                    **values: Any) -> sqlite3.Row:
        """One new job row. A job that does not start held was released by whoever added it."""
        if values["kind"] != KIND_FIX:
            values["base_branch"] = merge_watch.base_for(self.config, values["repo"], values.get("base_branch"))
        keys = values.pop("source_keys", None)
        checks = values.pop("required_checks", None) or []
        enabled = self._goes_in_steps(values["repo"])
        if values["kind"] == KIND_FIX:
            enabled = False  # one session over several pull requests is not a graph (SPEC, Results and delivery)
        if values.get("parent_job"):
            parent = self._load(connection, values["parent_job"])
            enabled = parent["graph_version"] in graph.VERSIONS
            keys = {r: v for r, v in json.loads(parent["source_keys"] or "{}").items()
                    if r in (values.get("ticket_refs") or [])}
        else:
            keys = self._source_keys(connection, values, keys)
        if not isinstance(checks, list) or not all(graph.words(c) for c in checks):
            raise ServiceError(400, "invalid_criteria")
        if checks:
            values["required_checks"] = json.dumps(checks)
        if enabled:
            values["graph_version"] = parent["graph_version"] if values.get("parent_job") else graph.LATEST
        if enabled or keys:
            values["source_keys"] = json.dumps(keys)
        # A ticket that nothing here holds has one job at a time. Checked in the transaction that makes the job.
        self._require_unsent(connection, [ref for ref in self._carried(values) if links.TICKET.match(ref)
                                          and modules.tasks_of(connection, ref) is None], family=values.get("parent_job"))
        values = dict(values, id=self._new_job_id(connection), source=caller.name, status=status, attempt=1,
                      round=0, created_at=now, updated_at=now, released_at=now if status == QUEUED else None)
        for column in JSON_COLUMNS:
            if values.get(column) is not None:
                values[column] = json.dumps(values[column])
        columns = sorted(values)
        connection.execute("INSERT INTO jobs ({}) VALUES ({})".format(", ".join(columns),
                                                                      ", ".join("?" for _ in columns)),
                           [values[column] for column in columns])
        job = self._load(connection, values["id"])
        links.add_for_job(connection, job)
        return preflight.screen(self, connection, job, caller, now)

    @staticmethod
    def _carried(values: Dict[str, Any]) -> List[str]:
        """The refs of the job that is about to be made."""
        return [values["task_ref"]] if values.get("task_ref") else list(values.get("ticket_refs") or [])

    @staticmethod
    def _require_unsent(connection: sqlite3.Connection, refs: Iterable[str], family: Optional[str] = None,
                        besides: Optional[str] = None) -> None:
        """409 when another job has one of these in hand. `family` is a plan: the plan and its runs do not count
        against each other. A job that is over holds a source's task only as long as the task still reads as that
        job was given it."""
        for ref in refs:
            for other in connection.execute(
                    "SELECT j.* FROM trace_links l JOIN jobs j ON j.id = l.to_ref WHERE l.from_ref = ?"
                    " AND l.relation IN (?, ?, ?)", (ref, links.BECAME, links.STUDIED_BY, links.CARRIED_BY)):
                if (other["id"] == besides or other["status"] in (FAILED, REJECTED, CANCELLED, PLANNED, DECLINED)
                        or family and family in (other["id"], other["parent_job"])):
                    continue
                tasks = modules.tasks_of(connection, ref)
                now = tasks and tasks.revision(connection, ref)
                if (now and other["status"] in (MERGED_STATUS, DELIVERED, "archived")
                        and json.loads(other["source_keys"] or "{}").get(ref) != now["revision"]):
                    continue
                raise ServiceError(409, "task_already_sent", {"ref": ref})

    def _require_revivable(self, connection: sqlite3.Connection, job: sqlite3.Row) -> None:
        """An old job is not brought back beside a newer one that has one of its tasks, whoever holds the task."""
        self._require_unsent(connection, [ref for ref in graph.refs(job) if links.is_ref(ref)],
                             family=job["parent_job"], besides=job["id"])

    def _source_keys(self, connection: sqlite3.Connection, values: Dict[str, Any], given: Any) -> Dict[str, str]:
        """Which text of each task the job is made from. For a task a source holds that is filled in here, and what
        the caller believes must agree with it. For any other ref the caller's word is kept as it is: nothing can check it."""
        given = {} if given is None else given
        if not isinstance(given, dict) or not all(validation.is_sha256_hex(key) for key in given.values()):
            raise ServiceError(400, "invalid_source_keys")
        keys = dict(given)
        for ref in [values["task_ref"]] if values.get("task_ref") else values.get("ticket_refs") or []:
            tasks = modules.tasks_of(connection, ref)
            if tasks is None:
                continue
            now = tasks.revision(connection, ref)
            if now is None:
                raise ServiceError(404, "task_not_found", {"ref": ref})
            if not now["open"] or given.get(ref, now["revision"]) != now["revision"]:
                raise ServiceError(409, "task_changed", {"ref": ref})
            keys[ref] = now["revision"]
        return keys

    def _finish_tasks(self, connection: sqlite3.Connection, caller: Caller, job: sqlite3.Row, refs: Iterable[str],
                      now: float) -> None:
        """The work was accepted, and with it these tasks are done. Their sources are told, and close them."""
        for ref in refs:
            tasks = modules.tasks_of(connection, ref)
            if tasks:
                tasks.finished(connection, self, caller, [ref], job, now)

    def _research_fields(self, body: Dict[str, Any], kind: str) -> Dict[str, Any]:
        """What a research job is given (SPEC, Research, plans and checks). A coding job takes none of it."""
        if kind != KIND_RESEARCH:
            for field in RESEARCH_ONLY_FIELDS:
                if body.get(field) is not None:
                    raise self._bad(field, "not_for_this_kind")
            return {}
        limits = self.config["research"]["limits"]
        if body.get("ticket_refs") is None:
            raise missing_field("ticket_refs")
        ticket_refs = self._text_list(body, "ticket_refs", 1, limits["ticket_refs_max"], limits["ref_max"])
        context_refs = self._text_list(body, "context_refs", 0, limits["context_refs_max"], limits["ref_max"])
        # Tasks of the owner's own that belong with the set. No ref is in two of the lists, so
        # a prerequisite can never also be a task a block may cite.
        prerequisite_refs = self._text_list(body, "prerequisite_refs", 0, limits["prerequisite_refs_max"],
                                            limits["ref_max"])
        seen: set = set()
        for field, refs in (("ticket_refs", ticket_refs), ("context_refs", context_refs),
                            ("prerequisite_refs", prerequisite_refs)):
            if len(set(refs)) != len(refs) or seen & set(refs):
                raise self._bad(field, "no_repeats")
            seen |= set(refs)
        note_paths = self._text_list(body, "note_paths", 0, limits["note_paths_max"], limits["note_path_max"])
        watch_id = body.get("watch_id")
        if watch_id is not None and (not validation.is_non_negative_int(watch_id) or watch_id < 1):
            raise self._bad("watch_id", "positive_int")
        input_key = body.get("input_key")
        if input_key is not None and not (isinstance(input_key, str) and validation.is_sha256_hex(input_key)):
            raise self._bad("input_key", "sha256")
        return {"ticket_refs": ticket_refs, "context_refs": context_refs, "prerequisite_refs": prerequisite_refs,
                "note_paths": note_paths, "watch_id": watch_id, "input_key": input_key}

    def _text_list(self, body: Dict[str, Any], field: str, minimum: int, maximum: int, item_max: int) -> List[str]:
        value = body.get(field)
        if value is None and minimum == 0:
            return []
        if not isinstance(value, list) or not minimum <= len(value) <= maximum:
            raise self._bad(field, "list", min=minimum, max=maximum)
        for item in value:
            if not validation.is_single_line_text(item, 1, item_max):
                raise self._bad(field, "single_line", min=1, max=item_max)
        return list(value)

    def _require_researcher_may_add(self, connection: sqlite3.Connection, repo: str, given: Dict[str, Any],
                                    now: float) -> None:
        """The watcher starts runs without the owner's press, so its limits are checked here: only for a repo on
        the owner's watch list, only for a candidate of two or
        more tasks counting its prerequisites, named by its key, each candidate once, and only so many
        in 24 hours. One task a block may cite is always needed: `ticket_refs` is never empty."""
        watch_id = given["watch_id"]
        watch = None
        if watch_id is not None:
            watch = connection.execute("SELECT repo FROM research_watches WHERE id = ? AND removed_at IS NULL",
                                       (watch_id,)).fetchone()
        if watch is None or not validation.same_repo(watch["repo"], repo):
            raise ServiceError(409, "no_such_watch", {})
        if given["input_key"] is None:
            raise missing_field("input_key")
        minimum = self.config["research"]["limits"]["researcher_set_min"]
        if len(given["ticket_refs"]) + len(given["prerequisite_refs"]) < minimum:
            raise self._bad("ticket_refs", "set_size", min=minimum)
        if connection.execute("SELECT 1 FROM jobs WHERE kind = ? AND input_key = ?",
                              (KIND_RESEARCH, given["input_key"])).fetchone() is not None:
            raise ServiceError(409, "candidate_already_researched", {})
        added = connection.execute(
            "SELECT COUNT(*) FROM events WHERE kind = 'job.enqueued' AND actor_role = ? AND received_at > ?",
            (RESEARCHER, now - RESEARCH_CAP_WINDOW_SECONDS)).fetchone()[0]
        if added >= self.config["research_auto_daily_max"]:
            raise ServiceError(409, "research_cap_reached", {"limit": self.config["research_auto_daily_max"]})

    # ------------------------------------------------------------------ research (SPEC, Research, plans and checks)

    def _require_kind(self, job: sqlite3.Row, expected: str) -> None:
        kind = job["kind"] or KIND_CODE
        if kind != expected:
            raise ServiceError(409, "wrong_kind", {"expected": expected, "kind": kind})

    def _stored_report(self, connection: sqlite3.Connection, job_id: str,
                       attempt: Optional[int]) -> Optional[sqlite3.Row]:
        if attempt is None:
            return connection.execute("SELECT * FROM research_reports WHERE job_id = ? ORDER BY attempt DESC LIMIT 1",
                                      (job_id,)).fetchone()
        return connection.execute("SELECT * FROM research_reports WHERE job_id = ? AND attempt = ?",
                                  (job_id, attempt)).fetchone()

    def store_research_report(self, caller: Caller, job_id: Any, body: Any) -> Dict[str, Any]:
        """The worker hands over what the run answered. Nothing in it is trusted: the shape,
        the limits and every citation are checked before it is stored, and it is stored once."""
        now = self.clock()
        with self.store.transaction() as connection:
            job = self._load(connection, job_id)
            self._require_owner(connection, caller, job)
            self._require_kind(job, KIND_RESEARCH)
            self._require_status(job, [RUNNING])
            if job["graph_version"]:
                graph.require(job["lease_until"] >= now, "expired_lease")
                counts = plan_outcomes.validate_proposal(connection, job, body, self.report_checker)
            else:
                # A prerequisite may be named as left out, like a context task, and never cited.
                counts = self.report_checker.check(body, json.loads(job["ticket_refs"] or "[]"),
                                                   json.loads(job["context_refs"] or "[]")
                                                   + json.loads(job["prerequisite_refs"] or "[]"))
            digest = (plan_outcomes.approval_digest(job, graph.history(connection, job))
                      if job["graph_version"] else research.sha256_of(body))
            stored = dict(counts, attempt=job["attempt"], sha256=digest)
            existing = self._stored_report(connection, job["id"], job["attempt"])
            if existing is not None:
                if existing["sha256"] == digest:
                    return stored
                raise ServiceError(409, "report_conflict", {"attempt": job["attempt"]})
            connection.execute("INSERT INTO research_reports (job_id, attempt, body, sha256, stored_at)"
                               " VALUES (?, ?, ?, ?, ?)",
                               (job["id"], job["attempt"], research.canonical_json(body), digest, now))
            self._record(connection, caller, "research.report_stored", job, now, detail=dict(counts, sha256=digest))
            return stored

    def read_research_report(self, job_id: Any, attempt: Optional[int]) -> Dict[str, Any]:
        with self.store.reading() as connection:
            job = self._load(connection, job_id)
            row = self._stored_report(connection, job["id"], attempt)
        if row is None:
            raise ServiceError(404, "report_not_found")
        return {"report": json.loads(row["body"]), "attempt": row["attempt"], "sha256": row["sha256"],
                "stored_at": row["stored_at"]}

    def approve_plan(self, caller: Caller, job_id: Any, body: Any) -> Dict[str, Any]:
        """The owner's one press on a plan: every block becomes a coding job, queued in the
        plan's order, in the same transaction as the approval. The press is the release."""
        body = self._require_object(body if body is not None else {})
        # The hash is required: what the owner read is what is queued.
        given_sha = body.get("sha256")
        if not (isinstance(given_sha, str) and validation.is_sha256_hex(given_sha)):
            raise self._bad("sha256", "sha256")
        now = self.clock()
        with self.store.transaction() as connection:
            job = self._load(connection, job_id)
            self._require_kind(job, KIND_RESEARCH)
            self._require_status(job, [REPORTED])
            stored = self._stored_report(connection, job["id"], job["attempt"])
            if stored is None:
                raise ServiceError(409, "no_research_report")
            if given_sha != stored["sha256"]:
                raise ServiceError(409, "stale_report", {"expected": stored["sha256"], "given": given_sha})
            if job["graph_version"]:
                steps = graph.history(connection, job)
                receipt = final_reports.read(connection, job["id"], job["attempt"], job["round"])["report"]
                graph.require(steps and steps[-1]["next"] == "research_report"
                              and receipt["health"] == "finished" and receipt["capture"] == "complete"
                              and receipt["steps"] == steps and receipt["outcome"] == "research"
                              and plan_outcomes.approval_digest(job, steps) == given_sha, "unchallenged_plan")
            blocks = json.loads(stored["body"])["blocks"]
            # The press on the plan is the press on every task it carries, as each was when the plan was made.
            from_sources = {ticket: modules.tasks_of(connection, ticket) for block in blocks for ticket in block["tickets"]}
            for ticket, tasks in from_sources.items():
                if tasks:
                    tasks.check(connection, self, job, [ticket])
            # Each run's order takes the same details, so each is checked with its own length.
            orders = [self._with_order_parts(connection, body, KIND_CODE, dict(job, prompt=prompt))
                      for prompt in self._plan_prompts(blocks)]
            if body.get("check_only") is True:
                return {"job": self._job_dict(job, now), "jobs": []}
            added = orders[0][1](job["id"], now) if orders else {}
            made = []
            for number, block in enumerate(blocks, start=1):
                block_job = self._insert_job(
                    connection, caller, now, status=QUEUED, kind=KIND_CODE, title=block["title"],
                    prompt=orders[number - 1][0], repo=job["repo"],
                    base_branch=job["base_branch"], pin_machine=job["pin_machine"], ticket_refs=block["tickets"],
                    parent_job=job["id"], block=number, required_checks=block["done_when"])
                self._record(connection, caller, "job.enqueued", block_job, now, summary_key="job.enqueued.block",
                             detail={"status": block_job["status"], "hold_exempt": False, "repo": job["repo"],
                                     "base_branch": job["base_branch"], "pin_machine": job["pin_machine"],
                                     "task_ref": None, "kind": KIND_CODE, "ticket_refs": block["tickets"],
                                     "parent_job": job["id"], "block": number, **added})
                for ticket in block["tickets"]:
                    if from_sources[ticket]:
                        from_sources[ticket].approved(connection, self, caller, ticket, block_job, now)
                made.append(block_job)
            job = self._update(connection, job["id"], now, status=PLANNED)
            self._record(connection, caller, "job.plan_approved", job, now,
                         detail={"sha256": stored["sha256"], "jobs": [made_job["id"] for made_job in made], **added},
                         fields={"count": len(made)})
            return {"job": self._job_dict(job, now), "jobs": [self._job_dict(made_job, now) for made_job in made]}

    def _plan_prompts(self, blocks: List[Dict[str, Any]]) -> List[str]:
        return [research.block_prompt(self.config, block) for block in blocks]

    def plan_orders(self, connection: sqlite3.Connection, job: sqlite3.Row) -> List[str]:
        """The order of each run a plan waiting for approval would queue, in the plan's order."""
        stored = self._stored_report(connection, job["id"], job["attempt"])
        return self._plan_prompts(json.loads(stored["body"])["blocks"]) if stored is not None else []

    # ------------------------------------------------------------------ the plan check (SPEC, Research, plans and checks)

    def _plan_blocks(self, connection: sqlite3.Connection, parent_id: str) -> Optional[List[Dict[str, Any]]]:
        """The blocks of the plan a research job's report holds, or None when it has no report."""
        parent = connection.execute("SELECT * FROM jobs WHERE id = ?", (parent_id,)).fetchone()
        stored = self._stored_report(connection, parent_id, parent["attempt"]) if parent is not None else None
        return None if stored is None else json.loads(stored["body"])["blocks"]

    def plan_assessment(self, parent_id):
        with self.store.reading() as db:
            parent = self._load(db, parent_id)
            self._require_kind(parent, KIND_RESEARCH)
            return plan_outcomes.current(db, parent_id) or {"state": "pending"}

    def _queue_plan_check(self, connection: sqlite3.Connection, job: sqlite3.Row, now: float) -> None:
        """Called when a run stops moving. Queues the plan's check when every run of the plan is
        settled, one has a result that is not merged, and these commits were not checked before."""
        parent_id = job["parent_job"]
        if parent_id and job["kind"] == KIND_CHECK and job["graph_version"]:
            if job["status"] != CHECKED:
                plan_outcomes.snapshot(connection, parent_id, now, "check_failed", job)
            job = connection.execute("SELECT * FROM jobs WHERE parent_job=? AND kind='code' LIMIT 1",
                                     (parent_id,)).fetchone()
            if job is None:
                return
        if not parent_id or (job["kind"] or KIND_CODE) != KIND_CODE:
            return
        family = connection.execute("SELECT * FROM jobs WHERE parent_job = ? ORDER BY block, rowid",
                                    (parent_id,)).fetchall()
        runs = [row for row in family if (row["kind"] or KIND_CODE) == KIND_CODE]
        checks = [row for row in family if row["kind"] == KIND_CHECK]
        if any(run["status"] not in SETTLED_STATUSES for run in runs):
            return
        targets = plan_outcomes.check_targets(runs)
        if job["graph_version"]:
            blocks, plan, key = plan_outcomes.inputs(connection, parent_id)
            verified = {b["job"] for b in blocks if b["result"] == "verified"}
            targets = [target for target in targets if target["job"] in verified]
            if not targets:
                state = "merged" if all(b["status"] in LANDED for b in blocks) else "incomplete"
                plan_outcomes.snapshot(connection, parent_id, now, state)
                return
            # A new base after a merge merits its own check budget.
            active = {t["job"] for t in targets}
            checks = [c for c in checks if {t["job"] for t in json.loads(c["targets"])} == active
                      or c["status"] in LIVE_CHECK_STATUSES or c["input_key"] == key]
            if len(checks) >= self.config["plan_check_max"] and not any(c["input_key"] == key for c in checks):
                plan_outcomes.snapshot(connection, parent_id, now, "budget_exhausted")
        else:
            key = research.plan_check_key(targets)
            commits = {(target["block"], target["head_sha"]) for target in targets}
            if any(commits <= {(t["block"], t["head_sha"]) for t in json.loads(check["targets"])} for check in checks):
                return  # one of them was merged or delivered meanwhile; these were looked at
        if not targets or len(checks) >= self.config["plan_check_max"]:
            return
        if any(check["status"] in LIVE_CHECK_STATUSES or check["input_key"] == key for check in checks):
            return
        parent = connection.execute("SELECT * FROM jobs WHERE id = ?", (parent_id,)).fetchone()
        if parent is None or self._plan_blocks(connection, parent_id) is None:
            return
        # A result nobody accepted is only on its own machine, so that is where it can be checked.
        machines = sorted({target["machine"] for target in targets if target["local"]})
        if len(machines) > 1:
            if job["graph_version"]:
                plan_outcomes.snapshot(connection, parent_id, now, "on_two_machines")
            if connection.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = 'plan.check_skipped'"
                                  " AND json_extract(detail, '$.input_key') = ?", (parent_id, key)).fetchone() is None:
                self._record(connection, SERVICE_CALLER, "plan.check_skipped", parent, now, detail={
                    "machines": machines, "input_key": key, "targets": targets}, fields={"where": " and ".join(machines)})
            return
        pin_machine = machines[0] if machines else parent["pin_machine"]
        templates = self.config["research"]
        title = render_template(templates["check_title_template"], {"title": parent["title"]})
        check = self._insert_job(
            connection, SERVICE_CALLER, now, status=QUEUED, kind=KIND_CHECK,
            title=title[: self.limits["title_max"]],
            prompt=render_template(templates["check_prompt_template"], {"parent_job": parent_id, "count": len(targets)}),
            repo=parent["repo"], base_branch=parent["base_branch"], pin_machine=pin_machine,
            parent_job=parent_id, input_key=key, targets=targets)
        detail = {"check_job": check["id"], "targets": targets, "number": len(checks) + 1, "input_key": key}
        self._record(connection, SERVICE_CALLER, "job.enqueued", check, now, summary_key="job.enqueued.check",
                     detail={"status": QUEUED, "hold_exempt": True, "repo": parent["repo"],
                             "base_branch": parent["base_branch"], "pin_machine": pin_machine,
                             "task_ref": None, "kind": KIND_CHECK, "parent_job": parent_id, "targets": targets},
                     fields={"count": len(targets)})
        self._record(connection, SERVICE_CALLER, "plan.check_queued", parent, now, detail=detail,
                     fields={"count": len(targets)})

    def _check_order(self, connection: sqlite3.Connection, job: sqlite3.Row) -> Dict[str, Any]:
        """What a check job checks: the commits fixed when it was made, each with its block's
        success criteria read from the plan's stored report."""
        self._require_kind(job, KIND_CHECK)
        parent = connection.execute("SELECT * FROM jobs WHERE id = ?", (job["parent_job"],)).fetchone()
        stored = self._stored_report(connection, parent["id"], parent["attempt"]) if parent is not None else None
        if stored is None:
            raise ServiceError(409, "no_research_report")
        blocks = json.loads(stored["body"])["blocks"]
        targets = []
        for target in json.loads(job["targets"] or "[]"):
            block = blocks[target["block"] - 1]
            targets.append(dict(target, **{name: block.get(name) for name in (
                "title", "done_when", "leaves_alone", "touches", "risk", "blast_radius")}))
        order = {"report_sha256": stored["sha256"], "base_branch": job["base_branch"], "targets": targets}
        if job["graph_version"]:
            order["shared_checks"] = json.loads(stored["body"])["shared_checks"]
        return order

    def read_check_order(self, job_id: Any) -> Dict[str, Any]:
        with self.store.reading() as connection:
            return self._check_order(connection, self._load(connection, job_id))

    def _stored_check_report(self, connection: sqlite3.Connection, job_id: str,
                             attempt: Optional[int]) -> Optional[sqlite3.Row]:
        if attempt is None:
            return connection.execute("SELECT * FROM check_reports WHERE job_id = ? ORDER BY attempt DESC LIMIT 1",
                                      (job_id,)).fetchone()
        return connection.execute("SELECT * FROM check_reports WHERE job_id = ? AND attempt = ?",
                                  (job_id, attempt)).fetchone()

    def store_check_report(self, caller: Caller, job_id: Any, body: Any) -> Dict[str, Any]:
        """The worker hands over what the check run answered. It is held to the plan's own
        criteria, the verdict is worked out here, and it is stored once."""
        now = self.clock()
        with self.store.transaction() as connection:
            job = self._load(connection, job_id)
            self._require_owner(connection, caller, job)
            self._require_kind(job, KIND_CHECK)
            self._require_status(job, [RUNNING])
            order = self._check_order(connection, job)
            if job["graph_version"]:
                graph.require(job["lease_until"] >= now, "expired_lease")
                counts = plan_outcomes.validate_check(connection, job, body, order, self.check_report_checker)
            else:
                counts = self.check_report_checker.check(body, order["targets"])
            digest = research.sha256_of(body)
            stored = dict(counts, attempt=job["attempt"], sha256=digest)
            existing = self._stored_check_report(connection, job["id"], job["attempt"])
            if existing is not None:
                if existing["sha256"] == digest:
                    return stored
                raise ServiceError(409, "report_conflict", {"attempt": job["attempt"]})
            connection.execute("INSERT INTO check_reports (job_id, attempt, body, sha256, verdict, stored_at)"
                               " VALUES (?, ?, ?, ?, ?, ?)",
                               (job["id"], job["attempt"], research.canonical_json(body), digest, counts["verdict"], now))
            self._record(connection, caller, "check.report_stored", job, now, detail=dict(counts, sha256=digest))
            return stored

    def read_check_report(self, job_id: Any, attempt: Optional[int]) -> Dict[str, Any]:
        with self.store.reading() as connection:
            job = self._load(connection, job_id)
            row = self._stored_check_report(connection, job["id"], attempt)
        if row is None:
            raise ServiceError(404, "report_not_found")
        return {"report": json.loads(row["body"]), "verdict": row["verdict"], "attempt": row["attempt"],
                "sha256": row["sha256"], "stored_at": row["stored_at"]}

    def _report_checked(self, connection: sqlite3.Connection, caller: Caller, job: sqlite3.Row,
                        detail: Dict[str, Any], now: float,
                        leave_outcome: Callable[[sqlite3.Connection, sqlite3.Row], None]) -> Dict[str, Any]:
        """A check job gave its answer. On the plan's first failed check the service sends the
        failing runs back itself, once; every later check only flags."""
        stored = self._stored_check_report(connection, job["id"], job["attempt"])
        if stored is None:
            raise ServiceError(409, "no_check_report")
        job = self._update(connection, job["id"], now, status=CHECKED, lease_until=None)
        leave_outcome(connection, job)
        used = connection.execute("SELECT 1 FROM events WHERE kind = 'plan.check_sent_back' AND job_id = ? LIMIT 1",
                                  (job["parent_job"],)).fetchone() is not None
        failed = stored["verdict"] == research.FAIL
        sent: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []
        fresh = True
        if job["graph_version"]:
            fresh = job["input_key"] == plan_outcomes.inputs(connection, job["parent_job"])[2]
            plan_outcomes.snapshot(connection, job["parent_job"], now, stored["verdict"], job, stored["verdict"])
        if failed and not used and fresh:
            report = json.loads(stored["body"])
            for target in self._check_order(connection, job)["targets"]:
                note = research.check_feedback(self.config, job["id"], report, target)
                if not note:
                    continue
                run = connection.execute("SELECT * FROM jobs WHERE id = ?", (target["job"],)).fetchone()
                entry = {"job": target["job"], "block": target["block"]}
                # Only the commit that was checked, and never over an act of the owner's.
                if run is None or run["status"] != IN_REVIEW:
                    skipped.append(dict(entry, reason="not_in_review"))
                elif run["head_sha"] != target["head_sha"]:
                    skipped.append(dict(entry, reason="commit_changed"))
                else:
                    note = note[: self.limits["feedback_max"]]
                    run = self._update(connection, run["id"], now, status=CHANGES_REQUESTED, feedback=note, preflight=None,
                                       round=run["round"] + 1, lease_until=None)
                    preflight.screen(self, connection, run, SERVICE_CALLER, now)
                    sent.append(dict(entry, head_sha=target["head_sha"], note=note))
        detail.update(verdict=stored["verdict"], sha256=stored["sha256"], sent_back=[entry["job"] for entry in sent],
                      skipped=skipped, flag_only=bool(failed and used))
        self._record(connection, caller, "run.checked", job, now, detail=detail,
                     fields={"verdict": stored["verdict"]})
        for entry in sent:
            run = connection.execute("SELECT * FROM jobs WHERE id = ?", (entry["job"],)).fetchone()
            self._record(connection, SERVICE_CALLER, "job.sent_back", run, now,
                         detail={"note": entry["note"], "check_job": job["id"], "automatic": True})
        if sent:
            parent = connection.execute("SELECT * FROM jobs WHERE id = ?", (job["parent_job"],)).fetchone()
            self._record(connection, SERVICE_CALLER, "plan.check_sent_back", parent, now,
                         detail={"check_job": job["id"], "skipped": skipped,
                                 "sent": [{key: entry[key] for key in ("job", "block", "head_sha")} for entry in sent]},
                         fields={"count": len(sent)})
        if job["graph_version"] and not fresh:
            self._queue_plan_check(connection, job, now)
        return self._job_dict(job, now)

    # ------------------------------------------------------------------ the watch list

    @staticmethod
    def _watch_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return {"id": row["id"], "repo": row["repo"], "topic": row["topic"], "added_by": row["added_by"],
                "added_at": row["added_at"]}

    def list_watches(self) -> Dict[str, Any]:
        with self.store.reading() as connection:
            rows = connection.execute("SELECT * FROM research_watches WHERE removed_at IS NULL ORDER BY id").fetchall()
        return {"watches": [self._watch_dict(row) for row in rows],
                "auto_daily_max": self.config["research_auto_daily_max"]}

    def add_watch(self, caller: Caller, body: Any) -> Dict[str, Any]:
        body = self._require_object(body)
        repo = body.get("repo")
        if repo is None:
            raise missing_field("repo")
        if not validation.is_repo_slug(repo, self.limits["repo_max"]):
            raise self._bad("repo", "repo")
        # A watch is a repo the proposer may work on; its topic only steers it.
        topic = body.get("topic")
        if topic is None:
            topic = ""
        elif topic != "":
            topic = self._text(body, "topic", self.config["research"]["limits"]["topic_max"], required=True,
                               single_line=True)
        now = self.clock()
        with self.store.transaction() as connection:
            kept = connection.execute("SELECT COUNT(*) FROM research_watches WHERE removed_at IS NULL").fetchone()[0]
            if kept >= self.config["research_watches_max"]:
                raise ServiceError(409, "too_many_watches", {"limit": self.config["research_watches_max"]})
            cursor = connection.execute("INSERT INTO research_watches (repo, topic, added_by, added_at)"
                                        " VALUES (?, ?, ?, ?)", (repo, topic, caller.name, now))
            row = connection.execute("SELECT * FROM research_watches WHERE id = ?", (cursor.lastrowid,)).fetchone()
            self._record(connection, caller, "research.watch_added", None, now,
                         detail={"watch_id": row["id"], "repo": repo, "topic": topic},
                         fields={"topic_words": self._topic_words(topic)})
            return self._watch_dict(row)

    def remove_watch(self, caller: Caller, watch_id: Any) -> Dict[str, Any]:
        number = validation.parse_non_negative_int(watch_id)
        now = self.clock()
        with self.store.transaction() as connection:
            row = None
            if number is not None:
                row = connection.execute("SELECT * FROM research_watches WHERE id = ? AND removed_at IS NULL",
                                         (number,)).fetchone()
            if row is None:
                raise ServiceError(404, "watch_not_found")
            connection.execute("UPDATE research_watches SET removed_by = ?, removed_at = ? WHERE id = ?",
                               (caller.name, now, number))
            self._record(connection, caller, "research.watch_removed", None, now,
                         detail={"watch_id": row["id"], "repo": row["repo"], "topic": row["topic"]},
                         fields={"topic_words": self._topic_words(row["topic"])})
            return self._watch_dict(row)

    def _topic_words(self, topic: str) -> str:
        return topic or self.config["research"]["no_topic_words"]

    # ------------------------------------------------------------------ proposals

    def record_proposal(self, caller: Caller, body: Any) -> Dict[str, Any]:
        """The proposer says which set of tasks it looked at and what came of it. Every candidate,
        added or skipped, is written to the trace, so the cheap model's part can be audited."""
        body = self._require_object(body)
        research_config = self.config["research"]
        limits = research_config["limits"]
        allowed = ("watch_id", "repo", "ticket_refs", "prerequisite_refs", "key", "reason", "outcome", "job_id",
                   "skip_reason")
        unknown = sorted(set(body) - set(allowed))
        if unknown:
            raise ServiceError(400, "invalid_field", {
                "field": unknown[0],
                "reason": render_template(research_config["report_problems"]["unknown_field"], {"name": unknown[0]})})
        watch_id = body.get("watch_id")
        if watch_id is None:
            raise missing_field("watch_id")
        if not validation.is_non_negative_int(watch_id) or watch_id < 1:
            raise self._bad("watch_id", "positive_int")
        repo = body.get("repo")
        if repo is None:
            raise missing_field("repo")
        if not validation.is_repo_slug(repo, self.limits["repo_max"]):
            raise self._bad("repo", "repo")
        if body.get("ticket_refs") is None:
            raise missing_field("ticket_refs")
        ticket_refs = self._text_list(body, "ticket_refs", 1, limits["ticket_refs_max"], limits["ref_max"])
        if len(set(ticket_refs)) != len(ticket_refs):
            raise self._bad("ticket_refs", "no_repeats")
        prerequisite_refs = self._text_list(body, "prerequisite_refs", 0, limits["prerequisite_refs_max"],
                                            limits["ref_max"])
        if len(set(prerequisite_refs)) != len(prerequisite_refs) or set(prerequisite_refs) & set(ticket_refs):
            raise self._bad("prerequisite_refs", "no_repeats")
        if len(ticket_refs) + len(prerequisite_refs) < limits["researcher_set_min"]:
            raise self._bad("ticket_refs", "set_size", min=limits["researcher_set_min"])
        key = body.get("key")
        if key is None:
            raise missing_field("key")
        if not (isinstance(key, str) and validation.is_sha256_hex(key)):
            raise self._bad("key", "sha256")
        reason = self._text(body, "reason", limits["proposal_reason_max"], required=True, single_line=True)
        outcome = body.get("outcome")
        if outcome not in research_config["proposal_outcomes"]:
            raise self._bad("outcome", "one_of", values=", ".join(research_config["proposal_outcomes"]))
        job_id, skip_reason = body.get("job_id"), body.get("skip_reason")
        if outcome == "added":
            if job_id is None:
                raise missing_field("job_id")
            if skip_reason is not None:
                raise self._bad("skip_reason", "not_for_this_kind")
        else:
            if job_id is not None:
                raise self._bad("job_id", "not_for_this_kind")
            if skip_reason is None:
                raise missing_field("skip_reason")
            if skip_reason not in research_config["proposal_skip_reasons"]:
                raise self._bad("skip_reason", "one_of", values=", ".join(research_config["proposal_skip_reasons"]))
        now = self.clock()
        with self.store.transaction() as connection:
            watch = connection.execute("SELECT repo FROM research_watches WHERE id = ? AND removed_at IS NULL",
                                       (watch_id,)).fetchone()
            if watch is None or not validation.same_repo(watch["repo"], repo):
                raise ServiceError(409, "no_such_watch", {})
            job = None
            if outcome == "added":
                job = self._load(connection, job_id)
                # "Added" must name the job that was added for this very candidate.
                # It must also hold the very tasks and watch recorded, so the trace never names a set
                # of tasks the job was not given.
                if ((job["kind"] or KIND_CODE) != KIND_RESEARCH or job["input_key"] != key
                        or not validation.same_repo(job["repo"], repo) or job["watch_id"] != watch_id
                        or sorted(json.loads(job["ticket_refs"] or "[]")) != sorted(ticket_refs)
                        or sorted(json.loads(job["prerequisite_refs"] or "[]")) != sorted(prerequisite_refs)):
                    raise ServiceError(409, "proposal_job_mismatch", {})
            detail = {"watch_id": watch_id, "repo": repo, "ticket_refs": ticket_refs,
                      "prerequisite_refs": prerequisite_refs, "key": key, "reason": reason,
                      "outcome": outcome, "job_id": job_id, "skip_reason": skip_reason}
            self._record(connection, caller, "research.proposed", job, now, detail=detail,
                         summary_key="research.proposed." + outcome,
                         fields={"count": len(ticket_refs) + len(prerequisite_refs), "repo": repo, "skip_reason_words":
                                 research_config["proposal_skip_words"].get(skip_reason or "", "-")})
            return {"proposal": detail}

    def _new_job_id(self, connection: sqlite3.Connection) -> str:
        while True:
            job_id = JOB_ID_PREFIX + secrets.token_hex(JOB_ID_RANDOM_BYTES)
            if connection.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone() is None:
                return job_id

    # ------------------------------------------------------------------ approver: the release gate

    def release(self, caller: Caller, job_id: Any, body=None) -> Dict[str, Any]:
        now = self.clock()
        with self.store.transaction() as connection:
            job = self._load(connection, job_id)
            self._require_status(job, [HELD])
            body = self._require_object(body or {})
            job = preflight.acknowledge(self, connection, job, caller, now, body)
            if caller.role == TRIAGER:
                # Triage judges coding jobs only. A research run starts on the owner's press or
                # the owner's watch list, never on a model's verdict.
                self._require_kind(job, KIND_CODE)
                if job["manual_release"]:
                    raise ServiceError(409, "manual_release_required")
                if job["origin"]:
                    # What came from a brain dump starts on the owner's press, never on a verdict.
                    raise ServiceError(409, "origin_needs_owner")
                waits = modules.holds_job(connection, job)
                if waits:
                    raise ServiceError(409, waits)
                if trash.was_restored(connection, [job["id"], job["task_ref"]] + json.loads(job["ticket_refs"] or "[]")):
                    raise ServiceError(409, "restored_needs_owner")
                self._require_triage_may_release(connection, caller, job, now)
                body = {}  # its key adds nothing to an order
            prompt, taken = self._with_order_parts(connection, body, job["kind"] or KIND_CODE, dict(job))
            changes = {} if prompt == job["prompt"] else {"prompt": prompt}
            if changes and preflight.state(job):
                # A hold was answered for the text it was about, which this would change.
                raise ServiceError(409, "details_on_hold")
            rebased = self._base_now(job)
            job = self._update(connection, job["id"], now, released_at=now,
                               status=CHANGES_REQUESTED if job["round"] else QUEUED, **changes, **rebased)
            added = taken(job["id"], now)
            job = preflight.screen(self, connection, job, caller, now)
            if job["status"] == HELD:
                if added:  # held for the text it now has; the trace says what that is
                    self._record(connection, caller, "job.order_extended", job, now, detail=added)
                return self._job_dict(job, now)
            self._record(connection, caller, "job.released", job, now, detail=dict(added or {}, **rebased) if rebased else added)
            return self._job_dict(job, now)

    def _require_triage_may_release(self, connection: sqlite3.Connection, caller: Caller, job: sqlite3.Row,
                                    now: float) -> None:
        """A model's verdict is an agent's behaviour, so its limits are checked here: a triager releases only
        once the owner has set triage to act, only while what
        triagers started has been worth it, only a job on whose current attempt it recorded `run`,
        and only while triagers have released fewer than the daily cap in the last 24 hours."""
        self.require_triage_acts(connection)
        decided = connection.execute(
            "SELECT detail FROM events WHERE job_id = ? AND kind = 'triage.decided' AND actor = ? AND attempt = ?",
            (job["id"], caller.name, job["attempt"]),
        ).fetchall()
        if not any(json.loads(row["detail"]).get("decision") == TRIAGE_RUN for row in decided):
            raise ServiceError(409, "no_triage_decision", {"job_id": job["id"]})
        released = connection.execute(
            "SELECT COUNT(*) FROM events WHERE kind = 'job.released' AND actor_role = ? AND received_at > ?",
            (TRIAGER, now - TRIAGE_CAP_WINDOW_SECONDS),
        ).fetchone()[0]
        limit = self.config["triage_release_daily_max"]  # None: you set no limit
        if limit is not None and released >= limit:
            raise ServiceError(409, "triage_cap_reached", {"limit": limit})

    def require_triage_acts(self, connection: sqlite3.Connection) -> None:
        mode = self._triage_mode_in(connection)
        if mode["mode"] != TRIAGE_ACT:
            raise ServiceError(409, "triage_off" if mode["mode"] == TRIAGE_OFF else "triage_in_shadow", {})
        if mode["misses"]["paused"]:
            raise ServiceError(409, "triage_paused", {key: mode["misses"][key] for key in ("not_worth", "settled")})

    # ------------------------------------------------------------------ triage mode

    def _triage_mode_in(self, connection: sqlite3.Connection) -> Dict[str, Any]:
        """The latest mode an approver set, from the trace; the configured default before any."""
        row = connection.execute(
            "SELECT actor, received_at, detail FROM events WHERE kind = 'triage.mode_set' ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        mode = {"mode": self.config["triage_default_mode"], "set_by": None, "set_at": None,
                "release_daily_max": self.config["triage_release_daily_max"]}
        if row is not None:
            mode.update({"mode": json.loads(row["detail"])["mode"], "set_by": row["actor"], "set_at": row["received_at"]})
        mode["misses"] = self._triage_misses_in(connection)
        return mode

    def _triage_misses_in(self, connection: sqlite3.Connection) -> Dict[str, Any]:
        """How the last runs triagers started turned out, from the trace, since an
        approver last set `act`. A manual rerun starts a new run. Automatic retries remain
        under the original release and count only when the run first settles."""
        limits = self.config["triage_miss"]
        since = 0
        for row in connection.execute("SELECT seq, detail FROM events WHERE kind = 'triage.mode_set' ORDER BY seq DESC"):
            if json.loads(row["detail"])["mode"] == TRIAGE_ACT:
                since = row["seq"]
                break
        kinds = ", ".join("?" for _ in TRIAGE_SETTLED)
        settled = not_worth = 0
        for end in connection.execute(
                "SELECT seq, job_id, attempt, kind, detail FROM events WHERE kind IN ({}) AND seq > ? "
                "ORDER BY seq DESC".format(kinds), TRIAGE_SETTLED + (since,)):
            if settled == limits["window"]:
                break
            if not _settles(end["kind"], end["detail"]):
                continue
            earlier = connection.execute(
                "SELECT kind, actor_role, round, detail FROM events WHERE job_id = ? AND seq < ? "
                "AND kind IN ('job.released', 'job.requeued', {}) ORDER BY seq DESC".format(kinds),
                (end["job_id"], end["seq"]) + TRIAGE_SETTLED)
            for prior in earlier:
                if prior["kind"] == "job.released" and not prior["round"]:
                    if prior["actor_role"] == TRIAGER:
                        settled += 1
                        not_worth += end["kind"] != TRIAGE_WORTH_IT
                    break
                if prior["kind"] == "job.requeued" and not json.loads(prior["detail"]).get("automatic"):
                    break
                if prior["kind"] in TRIAGE_SETTLED and _settles(prior["kind"], prior["detail"]):
                    break  # settled before, such as a failed job then cancelled
        return {"window": limits["window"], "allowed": limits["allowed"], "settled": settled,
                "not_worth": not_worth, "paused": not_worth > limits["allowed"]}

    def triage_mode(self) -> Dict[str, Any]:
        with self.store.reading() as connection:
            return self._triage_mode_in(connection)

    def set_triage_mode(self, caller: Caller, body: Any) -> Dict[str, Any]:
        """The owner's press. The mode lives in the trace, so who changed it and when is
        part of what happened, and the service that enforces it is the one that holds it."""
        body = self._require_object(body)
        mode = body.get("mode")
        if mode is None:
            raise missing_field("mode")
        if mode not in TRIAGE_MODES:
            raise self._bad("mode", "one_of", values=", ".join(TRIAGE_MODES))
        now = self.clock()
        with self.store.transaction() as connection:
            previous = self._triage_mode_in(connection)["mode"]
            # `act` again is how the owner resumes a paused triage, so it is always recorded.
            if previous == mode != TRIAGE_ACT:
                raise ServiceError(409, "triage_mode_unchanged", {"mode": mode})
            self._record(connection, caller, "triage.mode_set", None, now, detail={"mode": mode, "previous": previous})
            return self._triage_mode_in(connection)

    # ------------------------------------------------------------------ triager: decisions

    def triage_report(self, caller: Caller, body: Any) -> Dict[str, Any]:
        """Records one triage decision: on its job when there is one, else with the task
        ref. The service judges nothing; it writes down the verdict and checks its shape."""
        body = self._require_object(body)
        limits = self.limits
        decision = body.get("decision")
        if decision not in TRIAGE_DECISIONS:
            raise self._bad("decision", "one_of", values=", ".join(TRIAGE_DECISIONS))
        key = body.get("key")
        if not isinstance(key, str) or not validation.is_sha256_hex(key):
            raise self._bad("key", "sha256")
        reason = self._text(body, "reason", limits["task_note_max"], required=True, single_line=True)
        # Preserve what the model scored even if policy deferred the run.
        recommendation = body.get("recommendation")
        if recommendation is not None and recommendation not in ("run", "ask", "unavailable"):
            raise self._bad("recommendation", "one_of", values="run, ask, unavailable")
        confidence = body.get("confidence")
        if not validation.is_number(confidence) or not 0 <= confidence <= 1:
            raise self._bad("confidence", "fraction")
        size = body.get("size")
        if size not in TRIAGE_SIZES:
            raise self._bad("size", "one_of", values=", ".join(TRIAGE_SIZES))
        outside_effects = body.get("outside_effects")
        if not isinstance(outside_effects, bool):
            raise self._bad("outside_effects", "boolean")
        model = self._text(body, "model", limits["triage_model_max"], required=True, single_line=True)
        note = self._text(body, "note", limits["task_note_max"], required=False, single_line=True)
        work_category = self._text(body, "work_category", 40, required=False, single_line=True)
        task_ref = self._text(body, "task_ref", limits["task_ref_max"], required=False, single_line=True)
        job_id = body.get("job_id")
        if job_id is None and task_ref is None:
            raise missing_field("job_id")
        now = self.clock()
        with self.store.transaction() as connection:
            job = self._load(connection, job_id) if job_id is not None else None
            if job is not None:
                task_ref = job["task_ref"]
            detail = {"decision": decision, "key": key, "reason": reason, "confidence": confidence, "size": size,
                      "outside_effects": outside_effects, "model": model, "note": note, "task_ref": task_ref}
            if recommendation is not None:
                detail["recommendation"] = recommendation
            if work_category is not None:
                detail["work_category"] = work_category
            self._record(connection, caller, "triage.decided", job, now, detail=detail,
                         fields={"subject": job["id"] if job is not None else task_ref},
                         summary_key="triage.decided." + decision)
        return {"recorded": True}

    # ------------------------------------------------------------------ worker

    def heartbeat(self, caller: Caller, body: Any) -> Dict[str, Any]:
        body = self._require_object(body)
        repos = body.get("repos")
        maximum = self.limits["repos_per_heartbeat_max"]
        if not isinstance(repos, list) or len(repos) > maximum:
            raise self._bad("repos", "list", min=0, max=maximum)
        for repo in repos:
            if not validation.is_repo_slug(repo, self.limits["repo_max"]):
                raise self._bad("repos", "repo")
        # A key limited to some repos makes this a machine that holds no others, so it is given no work in them.
        unique_repos = sorted(repo for repo in set(repos) if caller.may_use(repo))
        # A worker from before places does one thing at a time, and does not say so.
        room, most = body.get("sessions_at_once", 1), self.config["sessions_at_once_max"]
        if type(room) is not int or not 1 <= room <= most:
            raise self._bad("sessions_at_once", "whole_number", min=1, max=most)
        has_room = body.get("has_room", True)
        if type(has_room) is not bool:
            raise self._bad("has_room", "boolean")
        waiting_for = self._text(body, "waiting_for", self.limits["note_max"], required=False, single_line=False)
        # Whether it has proved that it holds an agent in. It must be said: nothing is given out on a guess.
        state = body.get("state")
        if state not in (places.READY, places.BLOCKED):
            raise self._bad("state", "one_of", values="%s, %s" % (places.READY, places.BLOCKED))
        reason = self._text(body, "reason", self.limits["note_max"], required=False, single_line=False)
        digest = body.get("settings_digest")
        if digest is not None and not validation.is_sha256_hex(digest):
            raise self._bad("settings_digest", "sha256")
        # A repo that is not on GitHub is one machine's own.
        unique_repos = [repo for repo in unique_repos if not deliveries.is_local(repo)
                        or repo.lower().startswith("local.%s/" % caller.machine)]
        ways = deliveries.check_ways(self, body.get("deliveries"), unique_repos)
        now = self.clock()
        with self.store.transaction() as connection:
            before = connection.execute("SELECT state FROM workers WHERE machine = ? AND last_seen > 0",
                                        (caller.machine,)).fetchone()
            before = before["state"] if before else places.READY  # a new machine that is ready is no news
            if state != before:
                self._record(connection, caller, "machine.state_changed", None, now,
                             detail={"machine": caller.machine, "from": before, "to": state,
                                     "reason": reason if state == places.BLOCKED else None},
                             fields={"from_state": before, "to_state": state}, subject="machine:" + caller.machine)
            connection.execute(
                "INSERT INTO workers (machine, last_seen, repos, sessions_at_once, has_room, waiting_for, state, reason,"
                " settings_digest) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(machine) DO UPDATE SET last_seen = excluded.last_seen,"
                " repos = excluded.repos, sessions_at_once = excluded.sessions_at_once, has_room = excluded.has_room,"
                " waiting_for = excluded.waiting_for, state = excluded.state, reason = excluded.reason,"
                " settings_digest = excluded.settings_digest",
                (caller.machine, now, json.dumps(unique_repos), room, int(has_room), None if has_room else waiting_for,
                 state, reason if state == places.BLOCKED else None, digest),
            )
            connection.execute("UPDATE workers SET deliveries = ? WHERE machine = ?", (json.dumps(ways), caller.machine))
        self.machine_ways[caller.machine] = ways
        # A worker that runs under other settings than these takes nothing new, and starts again when it is done.
        return {"machine": caller.machine, "now": now, "settings_digest": self.owner_settings.worker_digest}

    def prefer_machine(self, caller: Caller, body: Any) -> Dict[str, str]:
        """Which machine should work on a repo that several hold, or none again."""
        body = self._require_object(body)
        repo, machine = body.get("repo"), body.get("machine")
        if not validation.is_repo_slug(repo, self.limits["repo_max"]):
            raise self._bad("repo", "repo")
        now = self.clock()
        with self.store.transaction() as connection:
            if machine is not None:
                row = connection.execute("SELECT repos FROM workers WHERE machine = ?", (machine,)).fetchone() \
                    if isinstance(machine, str) else None
                if row is None or repo.lower() not in {held.lower() for held in json.loads(row["repos"])}:
                    raise self._bad("machine", "machine_without_repo")
            before = connection.execute("SELECT machine FROM preferred_machines WHERE repo = ?", (repo,)).fetchone()
            before = before["machine"] if before else None
            if before != machine:
                if machine is None:
                    connection.execute("DELETE FROM preferred_machines WHERE repo = ?", (repo,))
                else:
                    connection.execute("INSERT INTO preferred_machines (repo, machine, set_by, set_at) VALUES (?, ?, ?, ?)"
                                       " ON CONFLICT(repo) DO UPDATE SET machine = excluded.machine,"
                                       " set_by = excluded.set_by, set_at = excluded.set_at", (repo, machine, caller.name, now))
                self._record(connection, caller, "machine.preferred", None, now,
                             detail={"repo": repo, "machine": machine, "previous": before},
                             fields={"where": machine or self.config["messages"]["no_preferred_machine"]})
            return places.preferred(connection)

    def preferred_machines(self) -> Dict[str, str]:
        with self.store.reading() as connection:
            return places.preferred(connection)

    def describe_machine(self, caller: Caller, body: Any) -> Dict[str, Any]:
        """What the machine is and the health of its Claude logins. Not a heartbeat: it
        leaves `last_seen` and the repos alone, so routing never depends on it."""
        about = worker_about.check(self._require_object(body), self.config["worker_about"], self._bad)
        now = self.clock()
        with self.store.transaction() as connection:
            connection.execute(
                "INSERT INTO workers (machine, last_seen, repos, about, about_at) VALUES (?, 0, '[]', ?, ?)"
                " ON CONFLICT(machine) DO UPDATE SET about = excluded.about, about_at = excluded.about_at",
                (caller.machine, json.dumps(about), now))
        return {"machine": caller.machine, "now": now}

    def claim(self, caller: Caller, body: Any = None) -> Dict[str, Any]:
        # A worker says which kinds of job it can run. One that says nothing was built before
        # research runs and would run one as a coding job, with write tools, so it gets none.
        kinds = self._require_object(body if body is not None else {}).get("kinds", [KIND_CODE])
        versions = (body or {}).get("graph_versions")
        capable = {version for version in versions if type(version) is int} if isinstance(versions, list) else set()
        if not isinstance(kinds, list) or not kinds or not all(kind in research.JOB_KINDS for kind in kinds):
            raise self._bad("kinds", "one_of", values=", ".join(research.JOB_KINDS))
        now = self.clock()
        machine = caller.machine
        with self.store.transaction() as connection:
            self._settle_expired_leases_in(connection, now)
            # With several places the job just checked need not be the first in line any more: the check
            # that is handed in decides which job this call is about.
            handed_in = (body or {}).get("preflight_result")
            checked_id = handed_in.get("job_id") if isinstance(handed_in, dict) else None
            here = places.of(connection, machine, now, answered_check=checked_id)
            if here.full or (here.blocked and handed_in is None):
                return {"job": None}

            def open_here(job: sqlite3.Row) -> bool:
                """The job this call is about, or any that is not being checked."""
                return job["id"] == checked_id if checked_id is not None else job["id"] not in here.checking

            job = next((job for job in connection.execute(
                "SELECT * FROM jobs WHERE status = ? AND machine = ? ORDER BY created_at, rowid",
                (CHANGES_REQUESTED, machine)) if KIND_CODE in kinds and open_here(job)
                and preflight.state(job).get("not_before", 0) <= now
                and (not job["graph_version"] or job["graph_version"] in capable)
                and (not refresh.of(job) or (body or {}).get("refreshes") is True)), None)
            resume = job is not None
            if job is None:
                job = self._first_claimable_queued_job(connection, machine, now, kinds, capable, open_here)
            mode = self.config["preflight_mode"]
            p1 = type((body or {}).get("preflight_version")) is int and body["preflight_version"] == 1
            if "preflight_result" in (body or {}):
                if not p1 or mode == "off" or KIND_CODE not in kinds:
                    raise ServiceError(409, "stale_preflight")
                checked = preflight.finish(self, connection, caller, now, body["preflight_result"])
                if here.blocked:  # since the check began: its answer counts, and the job waits
                    return {"job": None}
                if (job is None or checked["id"] != job["id"] or checked["status"] == HELD
                        or preflight.state(checked).get("retry_pending")):
                    return {"job": None}
                job = checked
            elif job is None and p1 and mode != "off" and KIND_CODE in kinds:
                # Compile held orders on an idle worker, independently of release.
                job = self._first_claimable_queued_job(connection, machine, now, [KIND_CODE], capable, open_here,
                                                       compile_only=True)
            if job is None:
                return {"job": None}
            if (job["kind"] or KIND_CODE) == KIND_CODE:
                job = preflight.screen(self, connection, job, caller, now)
                if preflight.state(job).get("held"):
                    return {"job": None}
                # Whether the work is needed was settled before it was made.
                if mode != "off" and not refresh.of(job) and "preflight_result" not in (body or {}):
                    return preflight.offer(self, connection, job, caller, now) if p1 else {"job": None}
            # The branch is fixed once per attempt. The fork it may go to is chosen when it is accepted.
            branch = job["branch"] or self.config["branch_template"].format(job_id=job["id"], attempt=job["attempt"])
            lease_until = now + self.config["lease_seconds"]
            job = self._update(connection, job["id"], now, status=CLAIMED, machine=machine,
                               lease_until=lease_until, branch=branch)
            plan_outcomes.keep_on_one_machine(connection, job)
            connection.execute("INSERT INTO claims (job_id, machine, attempt, round, claimed_at) VALUES (?, ?, ?, ?, ?)",
                               (job["id"], machine, job["attempt"], job["round"], now))
            claimed = {"resume": resume, "branch": branch, "lease_until": lease_until}
            if job["kind"] == KIND_FIX:  # an older worker cannot move a pull request: see fixes.settle
                claimed["fix_moves_base"] = (body or {}).get("fix_moves_base") is True
            self._record(connection, caller, "job.claimed", job, now, detail=claimed)
            return {"job": self._job_dict(job, now), "resume": resume,
                    "feedback": job["feedback"] if resume else None}

    def _fork_for(self, repo: str) -> Optional[str]:
        """The fork `repo`'s agents push to, or None for the repo itself. Slugs are case-blind."""
        return next((fork for listed, fork in self.config["forks"].items() if listed.lower() == repo.lower()), None)

    def _head_repo_problem(self, state: PullRequestState, job: sqlite3.Row, problems: Dict[str, str]) -> Optional[str]:
        """The pull request must come from where the job pushed: its fork, else its own repo."""
        fork = job["head_repo"]
        if not fork:
            return render_template(problems["cross_repository"], {"repo": job["repo"]}) if state.cross_repository else None
        if not state.cross_repository:
            return render_template(problems["wrong_fork"], {"actual": job["repo"], "fork": fork})
        if state.head_repo.lower() != fork.lower():
            return render_template(problems["wrong_fork"], {"actual": state.head_repo or "-", "fork": fork})
        return None

    def _delete_fork_branch(self, job: sqlite3.Row, branch: str) -> Dict[str, Any]:
        """gh deletes a same-repo branch with the merge or close but skips a fork's: delete it there. Best
        effort; the result goes in the event."""
        try:
            self.pull_request_host.delete_branch(job["head_repo"], branch)
            return {"branch_deleted": True}
        except Exception as error:
            return {"branch_deleted": False, "branch_delete_error": str(error) or type(error).__name__}

    def _first_claimable_queued_job(self, connection: sqlite3.Connection, machine: str,
                                    now: float, kinds: List[str], capable: Set[int],
                                    open_here: Callable[[sqlite3.Row], bool], compile_only=False) -> Optional[sqlite3.Row]:
        workers = {row["machine"]: (row["last_seen"], {repo.lower() for repo in json.loads(row["repos"])})
                   for row in connection.execute("SELECT * FROM workers")}
        if machine not in workers:
            return None
        my_repos = workers[machine][1]
        elsewhere = {name: places.of(connection, name, now) for name in workers if name != machine}
        queued = connection.execute(
            "SELECT * FROM jobs WHERE status = ? AND (? = 0 OR preflight IS NULL) ORDER BY created_at, rowid",
            (HELD if compile_only else QUEUED, int(compile_only)))
        for job in queued:
            if (job["graph_version"] and job["graph_version"] not in capable) or recovery.waits(job, now) \
                    or preflight.state(job).get("not_before", 0) > now:
                continue
            repo = job["repo"].lower()
            if repo not in my_repos or (job["kind"] or KIND_CODE) not in kinds or not open_here(job):
                continue
            if job["pin_machine"] is not None:
                if job["pin_machine"] != machine:
                    continue
                return job
            if self._better_placed_machine_takes_it(connection, machine, repo, workers, elsewhere, now):
                continue
            return job
        return None

    def _better_placed_machine_takes_it(self, connection: sqlite3.Connection, machine: str, repo: str,
                                        workers: Dict[str, Any], elsewhere: Dict[str, places.Places], now: float) -> bool:
        """SPEC, Machines, best placed: a machine that comes before this one for the repo, holds it, has
        reported lately and is taking work keeps the job."""
        rank = places.order_for(connection, self.config, repo)
        online_since = now - self.config["worker_offline_after_seconds"]
        return any(other != machine and rank(other) < rank(machine) and repo in repos and last_seen >= online_since
                   and elsewhere[other].takes_work for other, (last_seen, repos) in workers.items())

    def renew(self, caller: Caller, job_id: Any) -> Dict[str, Any]:
        now = self.clock()
        with self.store.transaction() as connection:
            self._settle_expired_leases_in(connection, now)
            job = self._load(connection, job_id)
            self._require_owner(connection, caller, job)
            self._require_status(job, LEASED_STATUSES)
            lease_until = now + self.config["lease_seconds"]
            self._update(connection, job["id"], now, lease_until=lease_until)
            return {"lease_until": lease_until}

    def start(self, caller: Caller, job_id: Any, body: Any) -> Dict[str, Any]:
        body = self._require_object(body)
        session_id = body.get("session_id")
        if session_id is None:
            raise missing_field("session_id")
        if not validation.is_session_id(session_id):
            raise self._bad("session_id", "session_id")
        branch = body.get("branch")
        if branch is None:
            raise missing_field("branch")
        if not isinstance(branch, str):
            raise self._bad("branch", "branch")
        now = self.clock()
        with self.store.transaction() as connection:
            self._settle_expired_leases_in(connection, now)
            job = self._load(connection, job_id)
            self._require_owner(connection, caller, job)
            self._require_status(job, [CLAIMED])
            if branch != job["branch"]:
                raise ServiceError(409, "branch_mismatch", {"expected": job["branch"]})
            changes: Dict[str, Any] = {"status": RUNNING, "lease_until": now + self.config["lease_seconds"]}
            if job["graph_version"]:
                changes["graph_started"] = now
            if job["round"] == 0 and job["session_id"] is None:
                changes.update(session_id=session_id, started_at=now)
                kind = "run.started"
            else:
                # A feedback round resumes the session of this attempt and nothing else.
                if session_id != job["session_id"]:
                    raise ServiceError(409, "session_mismatch")
                kind = "run.resumed"
            job = self._update(connection, job["id"], now, **changes)
            if kind == "run.started":
                connection.execute("INSERT OR REPLACE INTO sessions (job_id, attempt, machine, session_id, started_at)"
                                   " VALUES (?, ?, ?, ?, ?)", (job["id"], job["attempt"], caller.machine, session_id, now))
            self._record(connection, caller, kind, job, now, detail={"session_id": session_id, "branch": branch})
            return self._job_dict(job, now)

    def _owned_graph(self, db, caller, job_id):
        job = self._load(db, job_id)
        self._require_owner(db, caller, job)
        self._require_status(job, [RUNNING])
        graph.require(job["lease_until"] >= self.clock() and job["graph_version"] in graph.VERSIONS, "inactive_graph")
        return job

    def graph_stream(self, request, offset):
        with self.store.transaction() as db:
            if offset is None and request.query_int("seq") == graph.AFTER_SEQ:
                job = self._load(db, request.params["job_id"])
                return graph.store_after(db, job, request.caller.machine, request.query_int("attempt"),
                                         request.query_int("round"), request.query_value("session_id"),
                                         request.body, self.config["transcript_max_bytes"])
            job = self._owned_graph(db, request.caller, request.params["job_id"])
            return graph.store_stream(db, job, request.query_int("seq"), request.query_int("attempt"),
                                      request.query_int("round"), request.query_value("session_id"),
                                      request.body, offset, self.config["transcript_max_bytes"])

    def read_graph_stream(self, request, transcript):
        if request.caller.role != APPROVER:
            raise ServiceError(403, "role_refused")
        key = (request.params["job_id"], request.query_int("attempt"), request.query_int("round"),
               request.query_int("seq"))
        with self.store.reading() as db:
            row = db.execute("SELECT * FROM graph_streams WHERE " + final_reports.KEY + " AND seq=?", key).fetchone()
            job = self._load(db, key[0])
            running = (job["status"] == RUNNING and job["graph_version"] and
                       final_reports.identity(job) == key[:3] and graph.assignment(db, job)["seq"] == key[3])
        if transcript:
            if not row or not row["sealed"]:
                raise ServiceError(404, "transcript_not_found")
            return bytes(row["data"])
        data = bytes(row["data"]) if row else b""
        after = request.query_int("after") or 0
        end = after + self.config["live_read_max_bytes"]
        if end < len(data):
            newline = data.find(b"\n", end)
            end = len(data) if newline < 0 else newline + 1
        chunk = data[after:end]
        return dict(attempt=key[1], round=key[2], seq=key[3], after=after, next=after+len(chunk),
                    size=len(data), text=chunk.decode("utf-8", "replace"),
                    source="transcript" if row and row["sealed"] else "live", running=bool(running and (not row or not row["sealed"])))

    def assignment(self, caller, job_id):
        with self.store.reading() as db:
            return graph.assignment(db, self._owned_graph(db, caller, job_id), config=self.config["graph"])

    def node_result(self, caller, job_id, body):
        with self.store.transaction() as db:
            job = self._owned_graph(db, caller, job_id)
            now = self.clock()
            assignment, new = graph.advance(db, job, body, now, self.config["graph"])
            if new:
                step = assignment["history"][-1]
                self._record(db, caller, "graph.advanced", job, now,
                             detail={k: step[k] for k in ("seq", "node", "next", "duration_ms", "cost_usd", "digest")})
            return assignment

    def put_answer(self, caller, job_id, seq, body):
        body = self._require_object(body)
        with self.store.transaction() as db:
            job = self._load(db, job_id)
            if body.get("recovery") is True:
                return final_reports.recover(db, caller, job_id, seq, body,
                                             self.config["transcript_max_bytes"], self.clock())
            self._require_owner(db, caller, job)
            self._require_status(job, [RUNNING])
            if job["lease_until"] < self.clock():
                raise ServiceError(409, "expired_lease")
            if job["graph_version"]:
                a = graph.assignment(db, job)
                graph.require((seq == a["seq"] or a["node"] == "finalize" and seq == a["seq"] + graph.BASE_SEQ)
                              and a["node"] not in graph.TERMINALS
                              and validation.is_session_id(body.get("session_id")), "stale_assignment")
            elif seq != 0 or body.get("session_id") != job["session_id"]:
                raise ServiceError(409, "session_mismatch")
            return final_reports.upload(db, job, seq, body, self.config["transcript_max_bytes"])

    def preflight_history(self, job_id):
        with self.store.reading() as db:
            self._load(db, job_id)
            rows = db.execute("SELECT * FROM preflight_records WHERE job_id=? ORDER BY n", (job_id,))
            return {"records": [dict(attempt=r["attempt"], round=r["round"], actor=r["actor"],
                                     recorded_at=r["recorded_at"], **json.loads(r["body"])) for r in rows]}

    def final_reports(self, job_id, attempt=None, round_number=None):
        with self.store.reading() as db:
            self._load(db, job_id)
            return final_reports.read(db, job_id, attempt, round_number)

    def report(self, caller: Caller, job_id: Any, body: Any) -> Dict[str, Any]:
        body = self._require_object(body)
        outcome = body.get("outcome")
        if outcome not in ("ready", "research", "check", "fix", "failed", "partial", "parked", "no_change"):
            raise self._bad("outcome", "outcome")
        note = self._text(body, "note", self.limits["note_max"], required=False, single_line=False)
        cost_usd = body.get("cost_usd")
        if cost_usd is not None and not validation.is_non_negative_number(cost_usd):
            raise self._bad("cost_usd", "non_negative_number")
        duration_ms = body.get("duration_ms")
        if duration_ms is not None and not validation.is_non_negative_int(duration_ms):
            raise self._bad("duration_ms", "non_negative_int")
        head_sha = body.get("head_sha")
        if outcome == "ready":
            if head_sha is None:
                raise missing_field("head_sha")
            if not validation.is_head_sha(head_sha):
                raise self._bad("head_sha", "head_sha")
        # What the run said and how it ended (SPEC, The trace). Nothing in `run` refuses the report.
        cleaned = run_outcomes.clean_run(body.get("run"), self.config["run_outcomes"])
        if outcome != "failed":
            cleaned["failure_mode"] = None
        run_status = run_outcomes.status_of(outcome, cleaned["failure_mode"], cleaned["self_report"],
                                            self.config["run_outcomes"])
        if outcome in ("parked", "partial"):
            run_status = run_outcomes.BLOCKED
        detail = {"outcome": outcome, "note": note, "cost_usd": cost_usd, "duration_ms": duration_ms,
                  "run_status": run_status, "failure_mode": cleaned["failure_mode"]}
        now = self.clock()

        def leave_outcome(connection: sqlite3.Connection, reported: sqlite3.Row) -> None:
            final_reports.seal(connection, reported, now, outcome, note, cleaned, body,
                               cost_usd=cost_usd, duration_ms=duration_ms, **assessment)
            if keyed and cleaned.get("final_response_source") != "answer":
                cleaned["final_response"] = None
            run_outcomes.insert(connection, reported, recorded_at=now, machine=caller.machine, status=run_status,
                                outcome=outcome, note=note if outcome == "failed" else None, cleaned=cleaned,
                                head_sha=head_sha if outcome == "ready" else None, cost_usd=cost_usd, duration_ms=duration_ms)

        with self.store.transaction() as connection:
            job = self._load(connection, job_id)
            keyed = job["graph_version"] or "attempt" in body or "round" in body
            # A retry clears the old owner in this same transaction. A lost reply
            # may be replayed by that machine until the new attempt is claimed.
            if (job["recovery"] and job["status"] in (HELD, QUEUED) and outcome == "failed"
                    and body.get("attempt") == job["attempt"] - 1):
                prior = connection.execute(
                    "SELECT request_digest FROM final_reports JOIN sessions USING (job_id, attempt) "
                    "WHERE job_id=? AND attempt=? AND round=0 AND machine=?",
                    (job_id, job["attempt"] - 1, caller.machine)).fetchone()
                if prior and prior["request_digest"] == research.sha256_of(body):
                    return self._job_dict(job, now)
            self._require_owner(connection, caller, job)
            if keyed:
                final_reports.require_round(job, body)
                graph.require(body.get("session_id") == job["session_id"], "session_mismatch")
                old = connection.execute("SELECT request_digest FROM final_reports WHERE " + final_reports.KEY,
                                         final_reports.identity(job)).fetchone()
                if old:
                    graph.require(old[0] == research.sha256_of(body), "conflicting_replay")
                    return self._job_dict(job, now)
            self._require_status(job, [RUNNING])
            if job["graph_version"]:
                graph.require(job["lease_until"] >= now, "expired_lease")
            assessment = graph.settlement(connection, job, body) if job["graph_version"] else {}
            if assessment.get("task_result") in ("fail", "incomplete"):
                run_status = detail["run_status"] = run_outcomes.BLOCKED
            if outcome in ("parked", "partial", "no_change"):
                graph.require(job["graph_version"] in graph.VERSIONS, "no_graph")
                status = resting(job) if job["head_sha"] else ("disposition_pending" if outcome == "no_change" else outcome)
                job = self._update(connection, job_id, now, status=status, note=note, lease_until=None)
                self._record(connection, caller, "graph.settled", job, now, detail=detail)
                leave_outcome(connection, job)
                self._queue_plan_check(connection, job, now)
                return self._job_dict(job, now)
            if outcome != "failed":
                # A research or check job ends as a report and never as a result to accept.
                self._require_kind(job, {"research": KIND_RESEARCH, "check": KIND_CHECK, "fix": KIND_FIX}.get(outcome, KIND_CODE))
            if outcome == "fix":
                answers = fixes.check_answers(self, job, body.get("fixes"))
                job = fixes.settle(self, connection, caller, job, answers, detail, now)
                leave_outcome(connection, job)
                return self._job_dict(job, now)
            if outcome == "check":
                return self._report_checked(connection, caller, job, detail, now, leave_outcome)
            if outcome == "research":
                stored = self._stored_report(connection, job["id"], job["attempt"])
                if stored is None:
                    raise ServiceError(409, "no_research_report")
                # The service, not the worker, reads the verdict from the stored report.
                stored_report = json.loads(stored["body"])
                if research.verdict_of(stored_report) == research.DECLINE:
                    job = self._update(connection, job["id"], now, status=DECLINED, lease_until=None)
                    kind = "run.declined"
                    detail["reason"] = stored_report["reason"]
                else:
                    job = self._update(connection, job["id"], now, status=REPORTED, lease_until=None)
                    kind = "run.reported"
            elif outcome == "ready":
                kind, made = "run.ready", results.require(connection, job, head_sha)
                job = self._update(connection, job["id"], now, lease_until=None, note=None, **results.on_job(made))
                # A round may find that nothing had to change: then it is the commit that is delivered already.
                job = self._update(connection, job["id"], now, status=resting(job))
                detail.update(head_sha=head_sha, base_sha=made["base_sha"], change=results.change_of(made))
                # What the last step proposes waits for the owner's yes, like any task a source offers.
                modules.propose(connection, self, job, graph.proposals(assessment.get("steps")), now)
                follows = refresh.of(job)
            else:
                return self._job_dict(self._run_failed(connection, caller, job, now, note, detail, cleaned, body,
                                                       assessment.get("steps"), leave_outcome), now)
            self._record(connection, caller, kind, job, now, detail=detail, fields={"note": note or "-"})
            leave_outcome(connection, job)
            if kind == "run.ready" and follows:
                job = refresh.go_on(self, connection, job, now)
            # A run of a plan just stopped moving: it may have been the last one.
            self._queue_plan_check(connection, job, now)
            return self._job_dict(job, now)

    # ------------------------------------------------------------------ run outcomes (SPEC, The trace)

    def read_run_outcomes(self, since: Optional[float] = None, statuses: Optional[List[str]] = None,
                          job_id: Optional[str] = None) -> Dict[str, Any]:
        """The outcomes recorded since `since`, by default the last `window_days`."""
        settings = self.config["run_outcomes"]
        if statuses and not set(statuses) <= set(run_outcomes.STATUSES):
            raise ServiceError(400, "invalid_query", {"param": "status"})
        if job_id is not None and not validation.is_job_id(job_id):
            raise ServiceError(400, "invalid_query", {"param": "job"})
        now = self.clock()
        if since is None:
            since = now - settings["window_days"] * run_outcomes.SECONDS_PER_DAY
        with self.store.reading() as connection:
            outcomes, counts, failure_modes, truncated = run_outcomes.read_window(
                connection, since=since, statuses=statuses, job_id=job_id, read_max=settings["read_max"],
                unnamed_mode=settings["self_reported_mode"])
        return {"window_days": settings["window_days"], "since": since, "generated_at": now, "counts": counts,
                "failure_modes": failure_modes, "outcomes": outcomes, "truncated": truncated}

    def export_claude_logins(self) -> Optional[str]:
        """Write every machine's logins to the file other software reads. Answers what
        went wrong, or None. Never raises: the report it follows has already landed."""
        path = self.claude_logins_export_path
        if not path:
            return None
        with self._export_lock:
            try:
                run_outcomes.write_export(path, worker_about.export_body(
                    self.list_workers(), self.config["worker_about"], self.clock()))
            except Exception as error:  # noqa: BLE001
                return render_template(self.config["messages"]["claude_logins_export_failed"],
                                       {"path": path, "reason": str(error)})
        return None

    def export_run_outcomes(self) -> Optional[str]:
        """Write the window to the file other software reads. Answers what went wrong, or
        None; never raises for a file it could not write, because a report must not fail for it."""
        path = self.run_outcomes_export_path
        if path is None:
            return None
        with self._export_lock:
            try:
                run_outcomes.write_export(path, run_outcomes.export_body(self.read_run_outcomes(), self.config))
                with self.store.reading() as db:
                    if db.execute("SELECT 1 FROM jobs WHERE graph_version IS NOT NULL LIMIT 1").fetchone():
                        result = task_dispositions.projection(db, self.clock(), self.config)
                        sidecar = os.path.join(os.path.dirname(path), "task-results.json")
                        if os.path.abspath(path) != os.path.abspath(sidecar):
                            run_outcomes.write_export(sidecar, result)
            except (OSError, sqlite3.Error) as error:
                return render_template(self.config["messages"]["run_outcomes_export_failed"],
                                       {"path": path, "reason": str(error)})
        return None

    # ------------------------------------------------------------------ model calls (SPEC, The trace)

    def record_model_call(self, caller: Caller, body: Any) -> Dict[str, Any]:
        """Keeps one call of triage's classifier or the proposer, with the purpose its role gives, and writes
        `model_call.recorded` in the same transaction."""
        row = model_calls.check(body, caller.role, self.config["model_calls"], self.limits["triage_model_max"])
        now = self.clock()
        with self.store.transaction() as connection:
            number = model_calls.insert(connection, row, caller.name, now)
            how = "answered in {} ms".format(row["duration_ms"]) if row["ok"] else row["reason"]
            self._record(connection, caller, "model_call.recorded", None, now,
                         detail={"n": number, "purpose": row["purpose"], "model": row["model"], "ok": row["ok"],
                                 "reason": row["reason"], "cost_usd": row["cost_usd"],
                                 "duration_ms": row["duration_ms"], "client_commit": row["client_commit"],
                                 "cut": row["cut"]},
                         fields={"how": how})
        return {"call": {"n": number, "purpose": row["purpose"], "recorded_at": now}}

    def list_model_calls(self, since: Optional[float], purposes: Optional[List[str]],
                         limit: Optional[int]) -> Dict[str, Any]:
        """Newest first, without the texts, over the last `window_days` by default."""
        settings = self.config["model_calls"]
        if purposes and not set(purposes) <= set(model_calls.PURPOSES):
            raise ServiceError(400, "invalid_query", {"param": "purpose"})
        if limit is not None and limit < 1:
            raise ServiceError(400, "invalid_query", {"param": "limit"})
        if since is None:
            since = self.clock() - settings["window_days"] * model_calls.SECONDS_PER_DAY
        limit = min(limit or settings["page_default"], settings["page_max"])
        with self.store.reading() as connection:
            calls = model_calls.read_list(connection, since, purposes, limit)
        return {"calls": calls, "since": since}

    def read_model_call(self, number: Any) -> Dict[str, Any]:
        parsed = validation.parse_non_negative_int(number)
        if parsed is None:
            raise ServiceError(404, "model_call_not_found")
        with self.store.reading() as connection:
            call = model_calls.read_one(connection, parsed)
        if call is None:
            raise ServiceError(404, "model_call_not_found")
        return {"call": call}

    def store_transcript(self, caller: Caller, job_id: Any, session_id: Any, round_number: Any,
                         data: bytes) -> Dict[str, Any]:
        if not validation.is_job_id(job_id):
            raise ServiceError(404, "job_not_found")
        if not validation.is_session_id(session_id):
            raise self._bad("session_id", "session_id")
        if not validation.is_non_negative_int(round_number):
            raise self._bad("round", "non_negative_int")
        digest = transcripts.sha256_hex(data)
        now = self.clock()
        with self.store.transaction() as connection:
            job = self._load(connection, job_id)
            # SPEC, The API: the machine that ran a session may upload its transcript in any status,
            # including after a requeue moved the job to a new attempt. The session's own attempt
            # (recorded at start) decides who may upload and where it is stored.
            ran = connection.execute(
                "SELECT attempt FROM sessions WHERE job_id = ? AND session_id = ? AND machine = ?"
                " ORDER BY attempt DESC LIMIT 1", (job["id"], session_id, caller.machine)).fetchone()
            if ran is None:
                self._require_owner(connection, caller, job)
                if job["session_id"] is None:
                    raise ServiceError(409, "no_session")
                raise ServiceError(409, "session_mismatch")
            attempt = ran["attempt"]
            reached = connection.execute(
                "SELECT MAX(round) FROM claims WHERE job_id = ? AND attempt = ? AND machine = ?",
                (job["id"], attempt, caller.machine)).fetchone()[0]
            if reached is None or round_number > reached:
                raise ServiceError(409, "round_not_reached", {"round": round_number})
            stored = {"attempt": attempt, "round": round_number, "bytes": len(data), "sha256": digest}
            existing = transcripts.find(connection, job["id"], attempt, round_number)
            if existing is not None:
                if existing["sha256"] == digest:
                    return stored
                raise ServiceError(409, "transcript_conflict", {"attempt": attempt, "round": round_number})
            self.transcript_files.write(self.transcript_files.path_for(job["id"], attempt, round_number), data)
            transcripts.insert(connection, job["id"], attempt, round_number, session_id, len(data), digest, now)
            # The round now has its record; the copy kept for watching it goes.
            self.live_files.remove(self.live_files.path_for(job["id"], attempt, round_number))
            self._record(connection, caller, "transcript.stored", job, now,
                         detail={"bytes": len(data), "sha256": digest, "session_id": session_id},
                         attempt=attempt, round_number=round_number)
            return stored

    def list_transcripts(self, job_id: Any) -> List[Dict[str, Any]]:
        with self.store.reading() as connection:
            job = self._load(connection, job_id)
            return transcripts.list_for_job(connection, job["id"])

    def read_transcript(self, job_id: Any, attempt: Optional[int], round_number: Optional[int]) -> bytes:
        with self.store.reading() as connection:
            job = self._load(connection, job_id)
            row = transcripts.latest(connection, job["id"], attempt, round_number)
        if row is None:
            raise ServiceError(404, "transcript_not_found")
        path = self.transcript_files.path_for(job["id"], row["attempt"], row["round"])
        if not os.path.exists(path):
            raise ServiceError(404, "transcript_not_found")
        return self.transcript_files.read(path)

    # ------------------------------------------------------------------ live output

    def store_live_output(self, caller: Caller, job_id: Any, round_number: Any, offset: Any,
                          data: bytes) -> Dict[str, Any]:
        """Append a running round's new transcript lines to its provisional copy. Same rules as
        the transcript: the job's own machine, its current round. No event: a chunk is a copy of
        the record in progress, not an act."""
        if not validation.is_non_negative_int(round_number):
            raise self._bad("round", "non_negative_int")
        if not validation.is_non_negative_int(offset):
            raise self._bad("offset", "non_negative_int")
        with self.store.transaction() as connection:
            job = self._load(connection, job_id)
            self._require_owner(connection, caller, job)
            self._require_status(job, ("running",))
            if round_number != job["round"]:
                raise ServiceError(409, "round_not_current", {"round": job["round"]})
            path = self.live_files.path_for(job["id"], job["attempt"], round_number)
            size = self.live_files.size(path)
            if offset != size or not data:
                return {"size": size}  # sent twice, or a gap: the worker sends from `size` next
            if size + len(data) > int(self.config["transcript_max_bytes"]):
                raise ServiceError(413, "live_full", {"limit": self.config["transcript_max_bytes"]})
            return {"size": self.live_files.append(path, data)}

    def read_live_output(self, job_id: Any, attempt: Optional[int], round_number: Optional[int],
                         after: int) -> Dict[str, Any]:
        """Whole lines from byte `after`: from the stored transcript once the round has one,
        from the provisional copy before."""
        with self.store.reading() as connection:
            job = self._load(connection, job_id)
            attempt = job["attempt"] if attempt is None else attempt
            round_number = job["round"] if round_number is None else round_number
            stored = transcripts.find(connection, job["id"], attempt, round_number)
            running = job["status"] == "running" and job["attempt"] == attempt and job["round"] == round_number
        if stored is not None:
            source, path = "transcript", self.transcript_files.path_for(job["id"], attempt, round_number)
        else:
            source, path = "live", self.live_files.path_for(job["id"], attempt, round_number)
        data, size = live_output.read_whole_lines(path, after, int(self.config["live_read_max_bytes"]))
        if stored is None and size == 0:
            source = "none"
        return {"attempt": attempt, "round": round_number, "after": after, "next": after + len(data), "size": size,
                "text": data.decode("utf-8", errors="replace"), "source": source, "running": running}

    def append_worker_events(self, caller: Caller, body: Any) -> List[Dict[str, Any]]:
        body = self._require_object(body)
        events = body.get("events")
        maximum = self.limits["events_per_request_max"]
        if not isinstance(events, list) or not 1 <= len(events) <= maximum:
            raise self._bad("events", "list", min=1, max=maximum)
        now = self.clock()
        with self.store.transaction() as connection:
            return [self._append_worker_event(connection, caller, item, now) for item in events]

    def _append_worker_event(self, connection: sqlite3.Connection, caller: Caller, item: Any,
                             now: float) -> Dict[str, Any]:
        rejections = self.config["event_rejections"]

        def rejected(event_id: Optional[str], key: str, **fields: Any) -> Dict[str, Any]:
            return {"id": event_id, "status": "rejected", "reason": render_template(rejections[key], fields)}

        if not isinstance(item, dict):
            return rejected(None, "not_object")
        broken = [name for name in ("id", "job_id", "kind", "summary") if not validation.is_unicode(item.get(name))]
        if broken:
            # Checked before anything is stored or looked up with it. The answer has to be sendable too.
            item = dict(item, **{name: item[name].encode("utf-8", "replace").decode("utf-8") if isinstance(item[name], str) else None
                                 for name in broken})
        event_id = item.get("id")
        valid_id = event_id if validation.is_event_id(event_id, self.limits["event_id_max"]) else None
        shown_id = event_id if isinstance(event_id, str) else None
        kind = item.get("kind")
        job_id = item.get("job_id")
        traced_job_id = job_id if validation.is_job_id(job_id) else None
        # The two boundary checks come first, so a crossing attempt is traced whatever else is
        # wrong with the item.
        if not validation.is_worker_event_kind(kind, self.limits["event_kind_max"]):
            # job.* and run.* are the service's. A worker trying to write one is an attempt
            # to cross a boundary, so it is itself traced.
            shown_kind = kind[: self.limits["event_kind_max"]] if isinstance(kind, str) else repr(type(kind).__name__)
            self._record_refusal(connection, caller, now, "POST", "/v1/events", traced_job_id,
                                 "forbidden_event_kind", kind=shown_kind,
                                 extra={"rejected_event_id": valid_id, "rejected_kind": shown_kind})
            return rejected(shown_id, "forbidden_kind", kind=shown_kind)
        if broken:
            return rejected(shown_id, "broken_character", field=broken[0])
        # A scout session is no job (SPEC, Scouts): its events name the run in job_id's place,
        # and are kept with the run's id in their detail.
        scout_run = connection.execute("SELECT id FROM scout_runs WHERE id = ? AND machine = ?",
                                       (job_id, caller.machine)).fetchone() \
            if isinstance(job_id, str) and RUN_ID.match(job_id) else None
        # The same for a module's run. What it is about is what the run is about.
        subject = modules.run_subject(connection, job_id, caller.machine)
        if scout_run is not None:
            subject = "scouts:" + scout_run["id"]
        if job_id is None and kind in MACHINE_EVENT_KINDS:
            subject = "machine:" + caller.machine  # about the machine itself
        if traced_job_id is None and subject is None:
            return rejected(shown_id, "bad_job_id")
        # The latest claim this machine made: late events from an outbox belong to the attempt
        # and round this machine was working on, not to wherever the job has moved since.
        claimed = connection.execute(
            "SELECT attempt, round FROM claims WHERE job_id = ? AND machine = ? ORDER BY seq DESC LIMIT 1",
            (job_id, caller.machine)).fetchone()
        if claimed is None and subject is None:
            self._record_refusal(connection, caller, now, "POST", "/v1/events", job_id, "job_never_claimed",
                                 claimed_job_id=job_id, extra={"rejected_event_id": valid_id, "rejected_kind": kind})
            return rejected(shown_id, "never_claimed", job_id=job_id)
        if valid_id is None:
            return rejected(shown_id, "bad_id")
        ts = item.get("ts")
        if not validation.is_number(ts):
            return rejected(event_id, "bad_ts")
        summary = item.get("summary")
        if summary is None:
            summary = ""
        if not isinstance(summary, str):
            return rejected(event_id, "bad_summary")
        detail = item.get("detail", {})
        if detail is None:
            detail = {}
        if not isinstance(detail, dict):
            return rejected(event_id, "bad_detail")
        try:
            # allow_nan=False: NaN and Infinity are not JSON, and one such value would make every
            # page of the trace that holds it unreadable to the UI.
            json.dumps(detail, sort_keys=True, allow_nan=False)
        except (TypeError, ValueError):
            return rejected(event_id, "bad_detail")
        if trace.event_id_exists(connection, event_id):
            return {"id": event_id, "status": "duplicate", "reason": None}
        # Values that are too long or out of range are cut or replaced, never refused: the event
        # still reaches the trace, and its detail says what was changed (SPEC, The trace).
        detail = dict(detail)
        if not 0 <= ts <= now + self.limits["event_ts_max_ahead_seconds"]:
            detail["ts_given"] = ts
            ts = now
        summary_max = self.limits["event_summary_max"]
        if len(summary) > summary_max:
            detail.update(summary_truncated=True, summary_full=summary)
            summary = summary[:summary_max]
        detail = trace.fit_detail(detail, self.limits["event_detail_max_bytes"])
        if scout_run is not None:
            detail["scout_run"] = scout_run["id"]
        elif subject is not None and job_id is not None:
            detail["module_run"] = job_id
        # A machine can clean up the old worktree, take the retry, then flush
        # both attempts' events together. Only use a historical claim this
        # machine actually held. Never relabel delivery or policy decisions.
        previous = detail.get("attempt")
        if (claimed and (kind == "worker.cleaned_up" or kind.startswith("session."))
                and type(previous) is int and 0 < previous < claimed["attempt"]):
            claimed = connection.execute(
                "SELECT attempt, round FROM claims WHERE job_id=? AND machine=? AND attempt=? "
                "ORDER BY seq DESC LIMIT 1", (job_id, caller.machine, previous)).fetchone() or claimed
        trace.append_event(connection, event_id=event_id, ts=float(ts), received_at=now, job_id=traced_job_id,
                           actor=caller.name, actor_role=caller.role, machine=caller.machine,
                           attempt=claimed["attempt"] if claimed else None,
                           round_number=claimed["round"] if claimed else None, kind=kind, summary=summary,
                           detail=detail, subject=subject)
        return {"id": event_id, "status": "accepted", "reason": None}

    # ------------------------------------------------------------------ approver: what becomes of a result

    def start_fix(self, caller: Caller, body: Any) -> Dict[str, Any]:
        """One session for the merges a batch could not make (SPEC, Results and delivery)."""
        return fixes.start(self, caller, body)

    def send_back(self, caller: Caller, job_id: Any, body: Any) -> Dict[str, Any]:
        body = self._require_object(body)
        note = self._text(body, "note", self.limits["feedback_max"], required=True, single_line=False)
        now = self.clock()
        with self.store.transaction() as connection:
            job = self._load(connection, job_id)
            self._require_status(job, RESTING)
            fixes.require_free(job)
            job = self._update(connection, job["id"], now, status=CHANGES_REQUESTED, feedback=note, preflight=None,
                               round=job["round"] + 1, lease_until=None)
            job = preflight.screen(self, connection, job, caller, now)
            self._record(connection, caller, "job.sent_back", job, now, detail={"note": note})
            return self._job_dict(job, now)

    def review_packet(self, job_id):
        with self.store.reading() as db:
            return review_gate.packet(db, self._load(db, job_id), self.clock(), self.config["graph"])

    def graph_decision(self, caller, job_id, kind, body):
        now = self.clock()
        with self.store.transaction() as db:
            job = self._load(db, job_id)
            graph.require(job["status"] not in (DELIVERING, MERGING), "merge_in_progress")
            p = review_gate.packet(db, job, now, self.config["graph"])
            review_gate.check_digest(body, p)
            if kind == "actions":
                items = [a for a in p["actions"] if a["id"] == body.get("id")
                         and body.get("key", a["key"]) == a["key"]]
                graph.require(len(items) == 1 and body.get("state") in ("acknowledged", "resolved", "superseded")
                              and graph.words(body.get("reason")), "invalid_action")
                values = dict(key=items[0]["key"], state=body["state"], reason=body["reason"])
            elif kind == "disposition":
                self._require_status(job, ["disposition_pending"])
                graph.require(body.get("state") in ("accept", "keep_open"))
                values = dict(state=body["state"], external_closure=False)
                if body["state"] == "accept":
                    job = self._update(db, job_id, now, status="archived")
                    self._queue_plan_check(db, job, now)
            elif kind == "closure_intents":
                self._require_status(job, LANDED)
                values = dict(refs=review_gate.selected_refs(body, p))
            else:
                raise ServiceError(400, "unknown_decision")
            review_gate.record(db, job, now, caller.name, kind, p["packet_digest"], values)
            detail = dict(decision=kind, digest=p["packet_digest"])
            if "state" in values:
                detail["state"] = values["state"]
            self._record(db, caller, "graph.decision", job, now, detail=detail)
            if kind == "closure_intents":
                self._finish_tasks(db, caller, job, values["refs"], now)
            return {"job": self._job_dict(job, now)}

    def merge_concerns(self, job_id: Any) -> Dict[str, Any]:
        return merge_concerns.read(self, job_id)

    @staticmethod
    def merge_problem(text: str, key: str, **seen: str) -> MergeProblem:
        return MergeProblem(text, key, **seen)

    def carry_out_merge(self, caller: Caller, job_id: str, raise_on_failure: bool = False,
                        stop: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Step 2: the merge call, outside any transaction. Step 3: the result. With a `stop`, GitHub was seen to
        refuse it just now: that is recorded as the failure, and the merge is not called."""
        with self.store.reading() as connection:
            job = self._load(connection, job_id)
        extra: Dict[str, Any] = {}
        problem = MergeProblem(stop["text"], stop["kind"], state=OPEN) if stop else self._merge_pull_request(job, extra)
        if job["head_repo"]:
            extra["head_repo"] = job["head_repo"]
            if problem is None and self.config["delete_branch_on_merge"]:
                extra.update(self._delete_fork_branch(job, job["branch"]))
        if problem is not None and not isinstance(problem, MergeProblem):
            problem = self._still_checking(job, problem)
        return self._record_merge_result(caller, job, problem, raise_on_failure=raise_on_failure, extra=extra) \
            or self.get_job(job_id)

    def _still_checking(self, job: sqlite3.Row, problem: str) -> str:
        """GitHub refuses a merge while required checks run, as they do right after it was opened. That is no failure."""
        try:
            facts = self.pull_request_host.merge_facts(job["pr_url"])
        except Exception:  # noqa: BLE001 - the refusal itself has been said
            return problem
        waiting = [check for check in facts.get("checks") or [] if check["state"] in CHECKS_RUNNING]
        if not waiting or len(waiting) < len(facts["checks"]) or facts.get("reviews") or facts.get("conflicts"):
            return problem
        words = "checks_running_waits" if self.config["merge_when_green"]["automatic"] else "checks_running"
        return MergeProblem(render_template(self.config["merge_problems"][words], {"count": len(waiting)}),
                            merge_when_green.CHECKS_RUNNING, state=OPEN)

    @staticmethod
    def _told_before(connection: sqlite3.Connection, kind: str, detail: Dict[str, Any]) -> bool:
        """The page tells it again when no answer came. One press is one event."""
        return connection.execute(
            "SELECT 1 FROM events WHERE kind = ? AND json_extract(detail, '$.press') = ?",
            (kind, detail["press"])).fetchone() is not None

    def expected_base(self, job, ask: Optional[Callable[..., Any]] = None) -> str:
        """The branch this job's pull request goes into. With none named, the worker branched from the repo's
        default. `ask` remembers what it was told within one look at several pull requests."""
        named = merge_watch.base_for(self.config, job["repo"], job["base_branch"])
        return named or (ask("default_branch", job["repo"]) if ask else self.pull_request_host.default_branch(job["repo"]))

    def expected_base_named(self, job: sqlite3.Row) -> str:
        """The same without asking GitHub: '' stands for the repo's default branch."""
        return merge_watch.base_for(self.config, job["repo"], job["base_branch"]) or ""

    def _base_now(self, job: sqlite3.Row) -> Dict[str, Any]:
        """For a job added before its repo had a work branch: what changes when it starts from nothing."""
        base = merge_watch.base_for(self.config, job["repo"], job["base_branch"])
        return {} if job["branch"] or job["kind"] == KIND_FIX or base == job["base_branch"] else {"base_branch": base}

    def _confirmed_merge(self, job, state):
        if state.state != MERGED or state.head_sha != job["head_sha"]:
            return False
        if not job["graph_version"]:
            return True
        return state.base_branch == self.expected_base(job) and state.head_branch == job["branch"]

    def _merge_pull_request(self, job: sqlite3.Row, extra: Dict[str, Any]) -> Optional[str]:
        """A merge that got no answer is tried again. It names the exact commit, and each try first
        asks whether the one before landed, so nothing else can be merged and nothing twice."""
        problem = self._try_merge(job, extra)
        for seconds in self.config["merge_retry_seconds"]:
            if problem is None or not no_answer(problem):
                break
            self.sleep(seconds)
            extra["tries"] = extra.get("tries", 1) + 1
            problem = self._try_merge(job, extra)
        return problem

    def _try_merge(self, job: sqlite3.Row, extra: Dict[str, Any]) -> Optional[str]:
        """Merge only an open pull request whose head is exactly the reported commit on the
        job's branch. Returns None when merged, or why it was not."""
        try:
            state = self.pull_request_host.view(job["pr_url"])
            if extra.get("tries") and self._confirmed_merge(job, state):
                return None  # the try that got no answer had landed
            already = state.state == MERGED and not job["graph_version"]
            problem = self._pull_request_problem(dataclasses.replace(state, state=OPEN) if already else state, job)
            if problem:
                if already and isinstance(problem, MergeProblem):
                    problem.seen["state"] = MERGED
                return problem
            if already:
                # Someone merged this very commit into this very base on GitHub: done as asked.
                extra["already_merged"] = True
                return None
            if job["graph_version"]:
                with self.store.reading() as db:
                    receipt = review_gate.latest(db, job, "merge", "accept")
                verified = json.loads(receipt["body"])["verified_base"] if receipt else None
                actual = self.pull_request_host.branch_head(job["repo"], state.base_branch)
                if actual != verified:
                    return MergeProblem(render_template(self.config["merge_problems"]["base_moved"], {
                        "branch": state.base_branch, "actual": actual[:8], "verified": str(verified)[:8]}),
                        "base_moved", state=OPEN)
            # gh deletes only a same-repo branch; a fork's is deleted after.
            self.pull_request_host.merge(job["pr_url"], job["head_sha"], self.config["merge_method"],
                                         bool(self.config["delete_branch_on_merge"]) and not job["head_repo"] and not job["graph_version"])
            if job["graph_version"] and not self._confirmed_merge(job, self.pull_request_host.view(job["pr_url"])):
                return "The host has not confirmed the reviewed merge. Reconcile before closing tickets."
            return None
        except Exception as error:  # any failure must leave the job with its open pull request, not stuck in merging
            failure = str(error) or type(error).__name__
        # gh can exit non-zero after the merge landed (for example when the branch delete fails).
        try:
            after = self.pull_request_host.view(job["pr_url"])
            if self._confirmed_merge(job, after):
                return None
        except Exception:
            pass
        return failure

    def _pull_request_problem(self, state: PullRequestState, job: sqlite3.Row) -> Optional[str]:
        problems = self.config["merge_problems"]

        def problem_of(key: str, **values: str) -> MergeProblem:
            return MergeProblem(render_template(problems[key], values), key, state=state.state, **values)
        if state.state != OPEN:
            return problem_of("not_open")
        if state.head_branch != job["branch"]:
            return problem_of("branch_mismatch", actual=state.head_branch, expected=job["branch"])
        if state.head_sha != job["head_sha"]:
            return problem_of("head_mismatch", actual=state.head_sha, expected=job["head_sha"])
        problem = self._head_repo_problem(state, job, problems)
        if problem:
            return problem
        try:
            expected_base = self.expected_base(job)
        except Exception as error:
            return render_template(problems["default_branch_unknown"],
                                   {"repo": job["repo"], "reason": str(error) or type(error).__name__})
        if state.base_branch != expected_base:
            return problem_of("base_mismatch", actual=state.base_branch, expected=expected_base)
        return None

    def note_unfixable_merge(self, caller: Caller, job: sqlite3.Row) -> bool:
        """Whether only the owner can settle this pull request, asked of GitHub before a session is given it. What
        was found is recorded as the merge's failure, so the list offers what can be done. When you did something with
        the job while GitHub was asked, that stands and nothing is recorded."""
        try:
            state = self.pull_request_host.view(job["pr_url"])
        except Exception:  # noqa: BLE001 - the session is told what is known
            return False
        if state.state == OPEN and state.head_sha == job["head_sha"]:
            return False
        extra: Dict[str, Any] = {}
        merged_here = state.state == MERGED and self._pull_request_problem(dataclasses.replace(state, state=OPEN), job)
        problem = merged_here or self._pull_request_problem(state, job)
        if isinstance(merged_here, MergeProblem):
            merged_here.seen["state"] = MERGED
        return self._record_merge_result(caller, job, problem, raise_on_failure=False, extra=extra) is not None

    def notice_merges(self) -> int:
        """Looks at open pull requests on GitHub: records the ones that were merged there, and keeps what would stop
        the merge of the others. A few are asked about at a time, the one asked longest ago first, and only while gh is
        signed in here. It only reads there. Answers how many had been merged."""
        merge_watch.forget_old(self)
        self.settle_cut_off_merges()
        if not self.host_ready or not self._noticing.acquire(blocking=False):
            return 0
        try:
            with self.store.reading() as connection:
                jobs = connection.execute("SELECT * FROM jobs WHERE status = ? AND fix_job IS NULL AND pr_url IS NOT NULL"
                                          " AND head_sha IS NOT NULL ORDER BY updated_at, rowid",
                                          (PR_OPEN,)).fetchall()
            self._asked_about = {job["id"]: self._asked_about.get(job["id"], 0) for job in jobs}
            found, ask = 0, merge_watch.Asked(self.pull_request_host)
            for job in sorted(jobs, key=lambda job: self._asked_about[job["id"]])[:self.config["pull_request_look"]["most"]]:
                self._asked_about[job["id"]] = next(self._looks)
                try:
                    look = merge_watch.look_at(self, job)
                    state = look.pull_request
                    if state.state != MERGED:
                        if not self._move_unseen_head(job, state):
                            if merge_watch.keep(self, job, look, ask):
                                self.pull_request_news.set()
                            merge_when_green.after_look(self, job["id"])
                            merge_repair.after_look(self, job["id"])
                        continue
                    problem = self._pull_request_problem(dataclasses.replace(state, state=OPEN), job)
                    merge_watch.forget(self, job)
                    with self.store.reading() as connection:
                        if problem is None and merge_concerns.unaccepted_commits(connection, job):
                            problem = self.merge_problem(render_template(self.config["merge_problems"]["merged_unaccepted"], {
                                "sha": job["head_sha"][:8]}), "unaccepted_commits")
                except Exception as error:  # noqa: BLE001 - nobody waits for this. It is asked again
                    merge_watch.keep_silence(self, job, str(error) or type(error).__name__)
                    if no_answer(str(error)):
                        break
                    continue
                found += self._note_merged_on_github(job, problem)
            if found:
                self.export_run_outcomes()
            return found
        finally:
            self._noticing.release()

    def _move_unseen_head(self, job: sqlite3.Row, state: PullRequestState) -> bool:
        """The open pull request has commits that no result of this job made: they are written on the job, as after a
        refused merge, so that no press is about the commit before them. Merging them then takes a reason (see
        merge_concerns). A checked run's result is bound to its commit, so there it is only a stop."""
        now = self.clock()
        if (job["graph_version"] or state.state != OPEN or state.head_sha == job["head_sha"] or state.head_branch != job["branch"]
                # Just after a push GitHub can still answer with the commit before it.
                or job["updated_at"] > now - self.config["pull_request_look"]["settle_seconds"]
                or not validation.is_head_sha(state.head_sha)
                or self._head_repo_problem(state, job, self.config["merge_problems"])):
            return False
        with self.store.transaction() as connection:
            if not merge_watch.unchanged(self, connection, job):
                return True
            if results.find(connection, job["id"], state.head_sha) is not None:
                return False
            moved = self._move_head(connection, job, now, state.head_sha, found_by="merge_watch")
            self._queue_plan_check(connection, moved, now)
        return True

    def _move_head(self, connection: sqlite3.Connection, job: sqlite3.Row, now: float, head_sha: str,
                   **found: Any) -> sqlite3.Row:
        note = render_template(self.config["merge_problems"]["new_commits"], {
            "actual": head_sha[:8], "expected": job["head_sha"][:8]})
        moved = self._update(connection, job["id"], now, head_sha=head_sha, delivered_sha=head_sha, change=None, note=note)
        self._record(connection, SERVICE_CALLER, "job.head_moved", moved, now,
                     detail=dict(found, head_sha=head_sha, previous_head_sha=job["head_sha"]))
        return moved

    def _note_merged_on_github(self, job: sqlite3.Row, problem: Optional[str]) -> bool:
        if isinstance(problem, MergeProblem):
            problem.seen["state"] = MERGED
        elif problem:
            return False  # the default branch could not be asked for, so nothing is known yet
        with self.store.reading() as connection:
            told = connection.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = 'job.merge_failed'"
                                      " AND json_extract(detail, '$.state') = ? AND json_extract(detail, '$.head_sha') = ?",
                                      (job["id"], MERGED, job["head_sha"])).fetchone()
        if problem and told:
            return False  # it went elsewhere, or with other commits: on the list already, for you to settle
        return self._record_merge_result(SERVICE_CALLER, job, problem, raise_on_failure=False,
                                         extra={"merged_on_github": True}, on_github=True) is not None

    def _record_merge_result(self, caller: Caller, asked: sqlite3.Row, problem: Optional[str], raise_on_failure: bool,
                             extra: Optional[Dict[str, Any]] = None, on_github: bool = False) -> Optional[Dict[str, Any]]:
        """`asked`: the job as it was when GitHub was asked. When something was done with it since, the answer is about
        a state that is gone: nothing is written, and this returns None."""
        now, job_id = self.clock(), asked["id"]
        with self.store.transaction() as connection:
            job = self._load(connection, job_id)
            if any(job[name] != asked[name] for name in ("status", "attempt", "round", "head_sha", "pr_url", "fix_job")):
                return None
            seen = getattr(problem, "seen", {})
            foreign = seen.get("problem") == "head_mismatch" and seen["state"] == OPEN
            if foreign and results.find(connection, job_id, seen["actual"]) is not None:
                # An earlier result of this very job: GitHub is behind, and nobody added anything.
                foreign = False
                problem = render_template(self.config["merge_problems"]["not_caught_up"], {
                    "actual": seen["actual"][:8], "expected": seen["expected"][:8]})
            detail = {"pr_url": job["pr_url"], "head_sha": job["head_sha"]}
            detail.update(extra or {})
            if problem is None:
                job = self._update(connection, job_id, now, status=MERGED_STATUS)
                if on_github and job["graph_version"] and job["finishes"] is None:
                    refs = review_gate.merged_elsewhere(connection, job, now, self.config["graph"])
                    job = self._update(connection, job_id, now, finishes=json.dumps(refs))
                else:
                    refs = deliveries.finishing(connection, job)
                    if refs != deliveries.finished_refs(job):
                        job = self._update(connection, job_id, now, finishes=json.dumps(refs))
                detail["refs"] = refs
                self._record(connection, caller, "job.merged", job, now, detail=detail,
                             summary_key="job.merged.on_github" if on_github else None)
                self._finish_tasks(connection, caller, job, detail["refs"], now)
                if job["graph_version"]:
                    self._queue_plan_check(connection, job, now)
            else:
                changes: Dict[str, Any] = {"status": PR_OPEN}
                if seen.get("problem") == merge_concerns.NEEDS_REASON:
                    changes["note"] = str(problem)  # it rests here because of this, and nothing else says so on the job
                job = self._update(connection, job_id, now, **changes)
                detail.update(seen, reason=problem)
                waits = seen.get("problem") == merge_when_green.CHECKS_RUNNING and self.config["merge_when_green"]["automatic"]
                if waits:
                    detail["waits"] = True  # the looks at GitHub carry it on from here
                self._record(connection, caller, "job.merge_failed", job, now, detail=detail,
                             summary_key="job.merge_failed.waits" if waits else None)
                if foreign and not job["graph_version"]:
                    # It has commits the owner has not seen. They are on GitHub, to be read there; none is merged.
                    job = self._move_head(connection, job, now, seen["actual"])
                self._queue_plan_check(connection, job, now)
            result = self._job_dict(job, now)
        if problem is not None and raise_on_failure:
            raise ServiceError(502, "merge_failed", {"reason": problem}, job=result)
        return result

    def settle_merging_jobs(self) -> int:
        """On start: a job left in `merging` means the service stopped between the approval and
        the result. Ask the host what happened and record it."""
        with self.store.reading() as connection:
            stuck = connection.execute("SELECT * FROM jobs WHERE status = ?", (MERGING,)).fetchall()
        return self._settle_merges(stuck, "restarted", "settled_on_start")

    def settle_cut_off_merges(self) -> int:
        """A merge that something broke off after the press and before its result would stay in `merging` until the
        next start. The ones nothing here is at work on are asked about in the same way."""
        with self.store.reading() as connection:
            stuck = [job for job in connection.execute(
                "SELECT * FROM jobs WHERE status = ? AND updated_at < ?",
                (MERGING, self.clock() - self.config["pull_request_look"]["settle_seconds"])).fetchall()
                if job["id"] not in self.merges_under_way]
        return self._settle_merges(stuck, "cut_off", "settled_late")

    def _settle_merges(self, stuck: List[sqlite3.Row], words: str, mark: str) -> int:
        said = self.config["merge_problems"][words]
        for job in stuck:
            try:
                state = self.pull_request_host.view(job["pr_url"])
                if self._confirmed_merge(job, state):
                    problem = None
                else:
                    problem = render_template(said, {"detail": self._pull_request_problem(state, job) or state.state})
            except Exception as error:
                problem = render_template(said, {"detail": str(error) or type(error).__name__})
            self._record_merge_result(SERVICE_CALLER, job, problem, raise_on_failure=False, extra={mark: True})
        return len(stuck)

    def settle_closing_pull_requests(self) -> int:
        """On start: a job that was given up while its pull request was open, with no word on what became of that, means
        the service stopped in between. It is closed now. Only recent ones are looked at, so a first start with an old
        record does not ask GitHub about all of it."""
        since = self.clock() - self.config["pull_request_look"]["close_again_days"] * 24 * 3600
        with self.store.reading() as connection:
            given_up = connection.execute(
                "SELECT j.*, e.seq, e.kind AS gave_up, e.attempt AS its_attempt, e.round AS its_round, e.detail FROM events e"
                " JOIN jobs j ON j.id = e.job_id WHERE e.kind IN ('job.rejected', 'job.requeued') AND e.ts > ? ORDER BY e.seq",
                (since,)).fetchall()
            left = []
            for row in given_up:
                job, detail = dict(row), json.loads(row["detail"])
                if row["gave_up"] == "job.requeued":
                    if "abandoned_branch" not in detail:
                        continue  # recorded before this said which branch was the pull request's
                    job.update({name: detail["abandoned_" + name] for name in ("pr_url", "branch", "head_repo", "round")},
                               attempt=detail["from_attempt"])
                elif row["its_attempt"] != row["attempt"]:
                    continue  # it was requeued since, and that says what it gave up
                if job["pr_url"] and connection.execute(
                        "SELECT 1 FROM events WHERE job_id = ? AND json_extract(detail, '$.pr_url') = ? AND (kind = 'job.pr_closed'"
                        " OR kind = 'job.pr_close_failed' AND seq > ?)", (job["id"], job["pr_url"], row["seq"])).fetchone() is None:
                    left.append((job, detail, row["gave_up"] == "job.requeued"))
        for job, detail, requeued in left:
            self._close_pull_request(SERVICE_CALLER, job, "requeued" if requeued else "rejected",
                                     None if requeued else detail.get("note"),
                                     new_attempt=job["attempt"] + 1 if requeued else None)
        return len(left)

    def reject(self, caller: Caller, job_id: Any, body: Any) -> Dict[str, Any]:
        body = self._require_object(body if body is not None else {})
        note = self._text(body, "note", self.limits["note_max"], required=False, single_line=False)
        now = self.clock()
        with self.store.transaction() as connection:
            job = self._load(connection, job_id)
            # A research job's plan is dismissed the same way; it has no pull request to close.
            self._require_status(job, [REPORTED] if job["kind"] == KIND_RESEARCH else RESTING)
            fixes.require_free(job)
            job = self._update(connection, job["id"], now, status=REJECTED, note=note, lease_until=None)
            self._record(connection, caller, "job.rejected", job, now, detail={"note": note},
                         fields={"note": note or "-"})
            if job["graph_version"]:
                self._queue_plan_check(connection, job, now)
        self._close_pull_request(caller, job, "rejected", note)
        return self.get_job(job["id"])

    def requeue(self, caller: Caller, job_id: Any, repair: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Run again. With a `repair` the service does it by itself (merge_repair.py)."""
        now = self.clock()
        with self.store.transaction() as connection:
            abandoned = self._load(connection, job_id)
            if abandoned["kind"] == KIND_FIX:
                # Its jobs were freed when it ended; a new failed merge starts a new fix.
                raise ServiceError(409, "wrong_kind", {"expected": KIND_CODE, "kind": KIND_FIX})
            stalled = (abandoned["status"] in LEASED_STATUSES and abandoned["lease_until"] is not None
                       and abandoned["lease_until"] < now)
            # An accepted result whose machine is gone for good: only a new run gets anywhere, and that gives it up.
            stalled = stalled or (abandoned["status"] == DELIVERING and (abandoned["lease_until"] or 0) < now)
            # A checked run whose result can no longer be merged starts over; its pull request is closed below.
            stalled_or_stopped = stalled or (abandoned["status"] == PR_OPEN and merge_watch.may_run_again(connection, abandoned))
            if abandoned["status"] not in REQUEUEABLE_STATUSES and not stalled_or_stopped:
                raise ServiceError(409, "wrong_state", {"status": abandoned["status"],
                                                        "expected": " or ".join(REQUEUEABLE_STATUSES + ("stalled",))})
            if repair and not merge_repair.still_holds(self, connection, abandoned, repair):
                raise ServiceError(409, "wrong_state", {"status": abandoned["status"], "expected": PR_OPEN})
            if abandoned["status"] == RUNNING:
                final_reports.seal(connection, abandoned, now, "interrupted", "Requeued after loss of worker")
            self._require_revivable(connection, abandoned)
            said = {"automatic": True, "cause": repair["cause"], "reason": repair["reason"]} if repair else {}
            job = self._new_attempt(connection, caller, abandoned, now, stalled=stalled,
                                    summary_key="job.requeued.merge" if repair else None, **said)
        self._close_pull_request(caller, abandoned, "requeued", None, new_attempt=job["attempt"])
        return self.get_job(job["id"])

    def _new_attempt(self, connection: sqlite3.Connection, caller: Caller, abandoned: sqlite3.Row, now: float, *,
                     stalled: bool = False, retry: Optional[Dict[str, Any]] = None, status: Optional[str] = None,
                     summary_key: Optional[str] = None, **said: Any) -> sqlite3.Row:
        """A new attempt with a new branch, session and pull request, and nothing left of the one before.
        The same holds for a manual rerun, a service retry and a restore (which says `status`) alike: a job
        that was never released goes back to held, so none is a way around the release gate."""
        job_id = abandoned["id"]
        status = status or (QUEUED if abandoned["released_at"] is not None else HELD)
        rebased = self._base_now(dict(abandoned, branch=None))
        # A job from before its repository was checked in steps is not finished in the old way when it starts over.
        steps = {}
        if (not retry and not abandoned["graph_version"] and abandoned["kind"] == KIND_CODE and not abandoned["parent_job"]
                and self._goes_in_steps(abandoned["repo"])):
            steps = dict(graph_version=graph.LATEST, source_keys=abandoned["source_keys"] or "{}")
        job = self._update(connection, job_id, now, **rebased, **steps, status=status, attempt=abandoned["attempt"] + 1,
                           round=0, machine=None, lease_until=None, branch=None, head_repo=None,
                           session_id=None, pr_url=None, head_sha=None, base_sha=None, delivered_sha=None, how=None, change=None,
                           finishes=None, feedback=None, pin_machine=plan_outcomes.pin_of_new_attempt(
                               connection, abandoned, now - self.config["worker_offline_after_seconds"]), started_at=None, graph_started=None, preflight=None, note=None,
                           recovery=json.dumps(retry) if retry else None)
        connection.execute("DELETE FROM preflight_offers WHERE job_id=?", (job_id,))
        job = preflight.screen(self, connection, job, caller, now)
        detail = {"from_status": abandoned["status"], "to_status": job["status"],
                  "from_attempt": abandoned["attempt"], "abandoned_machine": abandoned["machine"],
                  "abandoned_pr_url": abandoned["pr_url"], "abandoned_note": abandoned["note"],
                  "abandoned_branch": abandoned["branch"], "abandoned_head_repo": abandoned["head_repo"],
                  "abandoned_round": abandoned["round"],
                  "was_stalled": stalled, **rebased, **said}
        if retry:
            detail.update(automatic=True, **retry)
        self._record(connection, caller, "job.requeued", job, now, detail=detail,
                     summary_key="job.requeued.automatic" if retry else summary_key)
        return job

    # ------------------------------------------------------------------ approver: the Trash (SPEC, Trash, bell
    # and what needs you)

    def read_trash(self) -> Dict[str, Any]:
        with self.store.reading() as connection:
            return trash.read(connection, self.config["trash"]["items_max"], self.config["trash"]["text_max"])

    def restore_from_trash(self, caller: Caller, number: Any) -> Dict[str, Any]:
        """Puts one thing back, to be decided on again. It starts nothing."""
        now = self.clock()
        with self.store.transaction() as connection:
            row = connection.execute("SELECT * FROM trash WHERE n = ?", (int(number),)).fetchone()
            if row is None:
                raise ServiceError(404, "not_found")
            if row["state"] == trash.EMPTIED:
                raise ServiceError(409, "trash_emptied")
            answer = {"restored": {key: row[key] for key in ("n", "kind", "ref", "title")}}
            if row["state"] in (trash.RESTORED, trash.BACK):
                return answer  # asked twice, or back already
            if not self._put_back(connection, caller, row, now):
                raise ServiceError(409, "trash_changed")
            trash.settle(connection, row["ref"], now, caller.name, trash.RESTORED)
            self._record(connection, caller, "trash.restored", None, now, subject=row["ref"],
                         detail={"n": row["n"], "kind": row["kind"], "title": row["title"], "ref": row["ref"]})
            return answer

    def _put_back(self, connection: sqlite3.Connection, caller: Caller, row: sqlite3.Row, now: float) -> bool:
        kind, ref = row["kind"], row["ref"]
        if kind == trash.TASK:
            module = modules.owner_of(connection, ref)
            return module.restore(connection, ref, row["was"], now) if module else True
        if kind == trash.PROPOSAL:
            return connection.execute(
                "UPDATE scout_tasks SET state = 'waiting', decided_by = NULL, decided_at = NULL"
                " WHERE n = ? AND state = 'dismissed'", (int(ref.rsplit("-", 1)[1]),)).rowcount == 1
        if kind == trash.IDEA:
            module = modules.owner_of(connection, ref)
            return module.restore(connection, ref, row["was"], now)
        job = self._load(connection, ref)
        if kind == trash.PLAN and job["status"] == REJECTED:
            self._update(connection, ref, now, status=REPORTED, note=None)
            return True
        if kind == trash.JOB and job["status"] == CANCELLED:
            self._require_revivable(connection, job)
            # Always held, also when it had been released: having it back is not a go-ahead.
            self._update(connection, ref, now, released_at=None)
            self._new_attempt(connection, caller, job, now, status=HELD, from_trash=row["n"])
            return True
        return False

    def empty_trash(self, caller: Caller, body: Any) -> Dict[str, Any]:
        """Only what the page showed, by number. The trace and the decisions stay."""
        items = self._require_object(body).get("items")
        if (not isinstance(items, list) or not 0 < len(items) <= self.config["trash"]["items_max"]
                or not all(type(n) is int and n > 0 for n in items)):
            raise self._bad("items", "trash_items")
        now = self.clock()
        emptied = []
        with self.store.transaction() as connection:
            for n in sorted(set(items)):
                row = connection.execute("SELECT * FROM trash WHERE n = ? AND state = ?", (n, trash.IN_TRASH)).fetchone()
                if row is None:
                    continue
                trash.settle(connection, row["ref"], now, caller.name, trash.EMPTIED)
                self._record(connection, caller, "trash.emptied", None, now, subject=row["ref"],
                             detail={"n": n, "kind": row["kind"], "title": row["title"], "ref": row["ref"]})
                emptied.append(n)
        return {"emptied": emptied}

    def cancel(self, caller: Caller, job_id: Any, body: Any) -> Dict[str, Any]:
        body = self._require_object(body if body is not None else {})
        note = self._text(body, "note", self.limits["note_max"], required=False, single_line=False)
        now = self.clock()
        with self.store.transaction() as connection:
            job = self._load(connection, job_id)
            self._require_status(job, CANCELLABLE_STATUSES)
            if job["status"] == RUNNING:
                final_reports.seal(connection, job, now, "cancelled", note)
            if job["head_sha"]:
                # Only this round is stopped: the result before it is as good as it was. A new round number, so that
                # what still runs on the machine cannot report into it.
                job = self._update(connection, job["id"], now, status=resting(job), round=job["round"] + 1, note=note,
                                   lease_until=None, preflight=None)
                self._record(connection, caller, "job.round_stopped", job, now, detail={"note": note, "stopped_round": job["round"] - 1},
                             fields={"note": note or "-"})
                self._queue_plan_check(connection, job, now)
                return self._job_dict(job, now)
            job = self.cancel_whole(connection, caller, job, now, note)
        self._close_pull_request(caller, job, "cancelled", note)
        return self.get_job(job["id"])

    def cancel_whole(self, connection: sqlite3.Connection, caller: Caller, job: sqlite3.Row, now: float,
                     note: Optional[str]) -> sqlite3.Row:
        """Cancels a job that has no result to fall back on, inside the caller's transaction."""
        job = self._update(connection, job["id"], now, status=CANCELLED, note=note, lease_until=None)
        self._record(connection, caller, "job.cancelled", job, now, detail={"note": note}, fields={"note": note or "-"})
        if job["kind"] == KIND_FIX:
            fixes.free(self, connection, caller, job, now, self.config["fixes"]["note_cancelled"])
        self._queue_plan_check(connection, job, now)
        return job

    def _close_pull_request(self, caller: Caller, job: sqlite3.Row, comment_key: str, note: Optional[str],
                            new_attempt: Optional[int] = None) -> None:
        """Best effort, outside the lock: close the pull request of an abandoned attempt if it is
        still open, and record either way. The events carry the abandoned attempt and round."""
        pr_url = job["pr_url"]
        if not pr_url:
            return
        branch_results = self.config["pr_close_branch_results"]
        fields: Dict[str, Any] = {"branch_result": ""}
        try:
            state = self.pull_request_host.view(pr_url)
            if state.state != OPEN:
                self._note_not_open(caller, job, state)
                return
            # Only ever close the job's own pull request: a worker could have reported someone
            # else's pull request in the same repo, and closing with --delete-branch would delete
            # that person's branch (closing deletes the job's branch, nothing else).
            problem = self._close_problem(state, job)
            if problem is not None:
                raise ValueError(problem)
            # A branch with commits this job did not make is someone's work: it is left where it is.
            with self.store.reading() as connection:
                its_own = results.find(connection, job["id"], state.head_sha) is not None or (
                    state.head_sha == job["head_sha"] and not merge_concerns.moved_to(connection, job, state.head_sha))
            delete_branch = its_own and bool(self.config["delete_branch_on_close"])
            fork = job["head_repo"]
            comment = render_template(self.config["pr_close_comments"][comment_key],
                                      {"job_id": job["id"], "note": note or "", "attempt": new_attempt}).strip()
            detail: Dict[str, Any] = {"pr_url": pr_url, "branch": state.head_branch, "branch_deleted": delete_branch}
            if fork:
                detail["head_repo"] = fork
            try:
                # gh deletes only a same-repo branch; a fork's is deleted after.
                self.pull_request_host.close(pr_url, comment, delete_branch and not fork)
            except Exception as error:
                # gh closes first and deletes the branch second; it can fail after the close landed.
                reason = str(error) or type(error).__name__
                try:
                    still_open = self.pull_request_host.view(pr_url).state == OPEN
                except Exception:
                    still_open = True  # unknown: record the close as failed, with the close's own error
                if not delete_branch or still_open:
                    raise error
                detail.update(branch_deleted=False, branch_delete_error=reason)
                fields["branch_result"] = render_template(branch_results["delete_failed"],
                                                          {"branch": state.head_branch, "reason": reason})
            else:
                if delete_branch and fork:
                    detail.update(self._delete_fork_branch(job, state.head_branch))
                if detail["branch_deleted"] or not delete_branch:
                    fields["branch_result"] = render_template(branch_results["deleted" if delete_branch else "kept"],
                                                              {"branch": state.head_branch})
                else:
                    fields["branch_result"] = render_template(branch_results["delete_failed"], {
                        "branch": state.head_branch, "reason": detail["branch_delete_error"]})
            kind = "job.pr_closed"
        except Exception as error:
            kind, detail = "job.pr_close_failed", {"pr_url": pr_url, "reason": str(error) or type(error).__name__}
        now = self.clock()
        with self.store.transaction() as connection:
            self._record(connection, caller, kind, job, now, detail=detail, fields=fields,
                         attempt=job["attempt"], round_number=job["round"])

    def _note_not_open(self, caller: Caller, job: sqlite3.Row, state: PullRequestState) -> None:
        """Closed or merged on GitHub, or by a close whose record was cut off. Said once: what is not said would look
        like a pull request that was forgotten."""
        now, detail = self.clock(), {"pr_url": job["pr_url"], "branch": state.head_branch, "found": state.state}
        with self.store.transaction() as connection:
            if connection.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = 'job.pr_closed'"
                                  " AND json_extract(detail, '$.pr_url') = ?", (job["id"], job["pr_url"])).fetchone() is None:
                self._record(connection, caller, "job.pr_closed", job, now, detail=detail, summary_key="job.pr_closed.found",
                             attempt=job["attempt"], round_number=job["round"])

    def _close_problem(self, state: PullRequestState, job: sqlite3.Row) -> Optional[str]:
        problems = self.config["pr_close_problems"]
        problem = self._head_repo_problem(state, job, problems)
        if problem:
            return problem
        if state.head_branch != job["branch"]:
            return render_template(problems["branch_mismatch"], {"actual": state.head_branch,
                                                                 "expected": job["branch"]})
        return None

    # ------------------------------------------------------------------ access refusals

    def record_access_refused(self, caller: Caller, method: str, path: str, job_id: Optional[str],
                              reason_key: str, **fields: Any) -> None:
        now = self.clock()
        with self.store.transaction() as connection:
            self._record_refusal(connection, caller, now, method, path,
                                 job_id if validation.is_job_id(job_id) else None, reason_key, **fields)

    def _record_refusal(self, connection: sqlite3.Connection, caller: Caller, now: float, method: str, path: str,
                        job_id: Optional[str], reason_key: str, extra: Optional[Dict[str, Any]] = None,
                        **fields: Any) -> None:
        reason = render_template(self.config["refusal_reasons"][reason_key], fields)
        detail = {"method": method, "path": path, "reason": reason, "reason_code": reason_key}
        detail.update(extra or {})
        job = None
        if job_id is not None:
            job = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        self._record(connection, caller, "access.refused", job, now, detail=detail, job_id=job_id)
