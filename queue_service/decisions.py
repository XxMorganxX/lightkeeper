"""The decision record (SPEC, The trace): what the owner decided, on what, and what the machine had advised.

The trace says a button was pressed. A row here also holds what the press was about, as it was then, so
that a threshold can later be compared with what they chose. Rows are written where the service writes its
events (JobService._record), in the same transaction, and never changed.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from queue_service import links, trace, trash, validation

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    seq INTEGER NOT NULL,
    decided_at REAL NOT NULL,
    recorded_at REAL NOT NULL,
    actor TEXT NOT NULL,
    kind TEXT NOT NULL,
    gate TEXT NOT NULL,
    choice TEXT NOT NULL,
    subject TEXT,
    job_id TEXT,
    attempt INTEGER,
    round INTEGER,
    part_of TEXT,
    note TEXT,
    about TEXT NOT NULL,
    advice TEXT,
    backfilled INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS decisions_by_job ON decisions (job_id, n);
CREATE INDEX IF NOT EXISTS events_triage_decided ON events (seq) WHERE kind = 'triage.decided';
CREATE TRIGGER IF NOT EXISTS decisions_refuse_update BEFORE UPDATE ON decisions
BEGIN
    SELECT RAISE(ABORT, 'decisions are append-only');
END;
CREATE TRIGGER IF NOT EXISTS decisions_refuse_delete BEFORE DELETE ON decisions
BEGIN
    SELECT RAISE(ABORT, 'decisions are append-only');
END;
"""

APPROVER = "approver"
KIND_RESEARCH = "research"
YES, NO, CHANGE, AGAIN, SET, BACK = "yes", "no", "change", "again", "set", "back"
OTHER = ("other", "unknown")

# Event kind -> (gate, choice). Three kinds need their detail or their job: see `classify`.
KINDS: Dict[str, Tuple[str, str]] = {
    "job.released": ("start", YES),
    "scout_task.approved": ("start", YES),
    "scout_task.dismissed": ("start", NO),
    "task_lake.approved": ("start", YES),
    "task_lake.rejected": ("start", NO),
    "task_lake.redirected": ("start", CHANGE),
    "task_lake.retried": ("start", AGAIN),
    "task_lake.deleted": ("start", NO),
    "task_lake.restored": ("start", BACK),
    "task_sources.approved": ("start", YES),
    "task_sources.declined": ("start", NO),
    "task_sources.finished": ("result", YES),
    "task_sources.added": ("rule", YES),
    "task_sources.settings_changed": ("rule", CHANGE),
    "task_sources.removed": ("rule", NO),
    "trash.restored": ("start", BACK),
    "scout_run.queued": ("start", YES),
    "job.plan_approved": ("plan", YES),
    "job.accepted": ("land", YES),
    "job.delivery_withdrawn": ("land", CHANGE),
    "job.merge_called_off": ("land", CHANGE),
    "job.approved": ("land", YES),
    "job.sent_back": ("land", CHANGE),
    "job.rejected": ("land", NO),
    "job.cancelled": ("run", NO),
    "job.round_stopped": ("run", NO),
    "job.requeued": ("run", AGAIN),
    "scout_run.cancelled": ("run", NO),
    "discussions.detail_kept": ("detail", YES),
    "discussions.detail_dropped": ("detail", NO),
    "learnings.kept": ("learning", YES),
    "learnings.dismissed": ("learning", NO),
    "learnings.reopened": ("learning", BACK),
    "learnings.scoped": ("learning", CHANGE),
    "learnings.task_made": ("learning", YES),
    "learnings.group_confirmed": ("learning", YES),
    "learnings.group_declined": ("learning", NO),
    "triage.mode_set": ("rule", SET),
    "machine.preferred": ("rule", SET),
    "research.watch_added": ("rule", YES),
    "research.watch_removed": ("rule", NO),
    "scout.added": ("rule", YES),
    "scout.changed": ("rule", CHANGE),
    "scout.paused": ("rule", NO),
    "scout.resumed": ("rule", YES),
    "scout.removed": ("rule", NO),
    "scout_project.placed": ("rule", SET),
    "scout_project.changed": ("rule", CHANGE),
}

# What an approver key causes that decides nothing: the result of a press, or talk.
RESULTS = frozenset((
    "access.refused", "job.enqueued", "job.order_extended", "job.merged", "job.merge_failed", "job.pr_closed",
    "job.pr_close_failed", "job.delivery_started", "job.delivered", "job.delivery_failed", "job.fix_started", "job.fix_ended",
    "scout_signal.received", "discussions.opened", "discussions.about_changed", "discussions.asked",
    "trash.emptied", "discussions.turn_stopped", "discussions.closed", "discussions.detail_added",
    "action.failed", "notifications.seen", "key.created", "key.rotated", "key.revoked", "key.refused", "task_sources.withdrawn",
))

# A release right after one of these is the same press going on.
STARTED_BY = ("preflight.recorded",)

JOB_FIELDS = ("kind", "repo", "title", "prompt", "task_ref", "parent_job", "machine", "pr_url", "head_sha", "how",
              "graph_version")
JOB_JSON_FIELDS = ("ticket_refs", "required_checks", "origin")
RUN_FIELDS = ("attempt", "round", "status", "failure_mode", "cost_usd", "duration_ms")
PREFLIGHT_FIELDS = ("decision", "reason", "category", "held", "model")
ADVICE_FIELDS = ("decision", "recommendation", "confidence", "size", "outside_effects", "reason", "model",
                 "work_category", "note")


def classify(kind: str, detail: Dict[str, Any], job: Optional[sqlite3.Row]) -> Optional[Tuple[str, str]]:
    """(gate, choice), or None for an event that decides nothing."""
    if kind in RESULTS:
        return None
    if kind == "task_sources.finished" and not detail.get("by_hand"):
        return None  # it follows from accepting the work, which has a row of its own
    if kind == "job.requeued" and detail.get("from_trash"):
        return None  # the press was the restore, which has a row of its own
    if kind == "preflight.recorded":  # an approver's press also screens the text, which decides nothing
        return ("hold", YES) if detail.get("decision") == "acknowledged" else None
    if kind == "graph.decision":
        if detail.get("decision") == "disposition":
            return "finding", YES if detail.get("state") == "accept" else NO
        return ("action", str(detail.get("state"))) if detail.get("decision") == "actions" else None
    if kind == "job.rejected" and job is not None and job["kind"] == KIND_RESEARCH:
        return "plan", NO
    if kind == "job.cancelled" and job is not None and job["started_at"] is None:
        return "start", NO
    return KINDS.get(kind, OTHER)


def _about(connection: sqlite3.Connection, modules: Any, subject: Optional[str], job: Optional[sqlite3.Row],
           detail: Dict[str, Any], before: float) -> Dict[str, Any]:
    about: Dict[str, Any] = {"detail": detail}
    if job is not None:
        about["job"] = {name: job[name] for name in JOB_FIELDS}
        about["job"].update({name: json.loads(job[name]) if job[name] else None for name in JOB_JSON_FIELDS})
        if job["preflight"]:
            check = json.loads(job["preflight"])
            about["check"] = {name: check[name] for name in PREFLIGHT_FIELDS if name in check}
        run = connection.execute("SELECT * FROM run_outcomes WHERE job_id = ? AND recorded_at <= ?"
                                 " ORDER BY recorded_at DESC, rowid DESC LIMIT 1", (job["id"], before)).fetchone()
        if run is not None:
            about["run"] = {name: run[name] for name in RUN_FIELDS}
            about["run"]["self_report"] = json.loads(run["self_report"]) if run["self_report"] else None
    if links.is_ref(subject) and not validation.is_job_id(subject):
        thing = links.decided_on(connection, subject, modules)
        if thing:
            about["thing"] = thing
    return about


def _advice(connection: sqlite3.Connection, seq: int, at: float, job_id: Optional[str], refs: List[str]) -> Optional[Dict[str, Any]]:
    """Triage's last verdict before the press, on the job or on the task it came from."""
    marks = ",".join("?" for _ in refs) or "NULL"
    row = connection.execute(
        "SELECT * FROM events WHERE kind = 'triage.decided' AND seq < ? AND ts <= ? AND (job_id = ?"
        " OR json_extract(detail, '$.task_ref') IN ({})) ORDER BY seq DESC LIMIT 1".format(marks),
        [seq, at, job_id] + refs).fetchone()
    if row is None:
        return None
    said = json.loads(row["detail"])
    advice = {name: said[name] for name in ADVICE_FIELDS if said.get(name) is not None}
    advice.update(by=row["actor"], at=row["ts"], seq=row["seq"])
    return advice


def _part_of(connection: sqlite3.Connection, event: sqlite3.Row, detail: Dict[str, Any]) -> Optional[str]:
    if detail.get("plan"):
        return detail["plan"]
    if event["kind"] != "job.released":
        return None
    first = connection.execute(
        "SELECT n FROM decisions WHERE job_id = ? AND attempt IS ? AND round IS ? AND kind IN ({})"
        " ORDER BY n DESC LIMIT 1".format(",".join("?" for _ in STARTED_BY)),
        (event["job_id"], event["attempt"], event["round"]) + STARTED_BY).fetchone()
    return "decision:%d" % first["n"] if first else None


def record(connection: sqlite3.Connection, modules: Any, seq: int, now: float, backfilled: bool = False) -> None:
    """The decision in the event just written, if it is one."""
    event = connection.execute("SELECT * FROM events WHERE seq = ?", (seq,)).fetchone()
    if event["actor_role"] != APPROVER:
        return
    detail = trace.event_to_dict(event)["detail"]
    job = connection.execute("SELECT * FROM jobs WHERE id = ?", (event["job_id"],)).fetchone() if event["job_id"] else None
    kind = classify(event["kind"], detail, job)
    if kind is None:
        return
    refs = [ref for ref in {detail.get("task_ref"), event["subject"], job["task_ref"] if job is not None else None}
            if isinstance(ref, str) and ref != event["job_id"]]
    note = detail.get("note")
    note = note if isinstance(note, str) else None
    try:
        about = _about(connection, modules, event["subject"], job, detail, event["received_at"])
        advice = _advice(connection, seq, event["ts"], event["job_id"], refs)
    except Exception as error:  # noqa: BLE001 - what surrounds a press must never stop the press
        about, advice = {"detail": detail, "problem": "%s: %s" % (type(error).__name__, error)}, None
    written = connection.execute(
        "INSERT OR IGNORE INTO decisions (event_id, seq, decided_at, recorded_at, actor, kind, gate, choice, subject,"
        " job_id, attempt, round, part_of, note, about, advice, backfilled)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (event["id"], seq, event["ts"], now, event["actor"], event["kind"], kind[0], kind[1],
         event["subject"] or event["job_id"] or detail.get("task_ref"), event["job_id"], event["attempt"], event["round"],
         _part_of(connection, event, detail), note,
         json.dumps(about, sort_keys=True),
         json.dumps(advice, sort_keys=True) if advice else None, int(backfilled or "imported_from" in detail)))
    if written.rowcount:
        trash.follow(connection, connection.execute("SELECT * FROM decisions WHERE n = ?", (written.lastrowid,)).fetchone())


def add_missing(connection: sqlite3.Connection, modules: Any, now: float) -> None:
    """Once, for a database from before the record: what its trace holds."""
    if connection.execute("SELECT 1 FROM decisions LIMIT 1").fetchone():
        return
    for row in connection.execute("SELECT seq FROM events WHERE actor_role = ? ORDER BY seq", (APPROVER,)).fetchall():
        record(connection, modules, row["seq"], now, backfilled=True)


def to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    shown = dict(row)
    shown.update(about=json.loads(row["about"]), advice=json.loads(row["advice"]) if row["advice"] else None,
                 backfilled=bool(row["backfilled"]))
    return shown


def read(connection: sqlite3.Connection, after: int, since: float, limit: int) -> Tuple[List[Dict[str, Any]], int]:
    rows = connection.execute("SELECT * FROM decisions WHERE n > ? AND decided_at >= ? ORDER BY n LIMIT ?",
                              (after, since, limit)).fetchall()
    last = connection.execute("SELECT COALESCE(MAX(n), 0) FROM decisions").fetchone()[0]
    return [to_dict(row) for row in rows], last
