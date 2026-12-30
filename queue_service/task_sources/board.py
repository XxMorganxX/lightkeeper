"""Where each task stands: whether it may be started, which job holds it, and what follows when it changes.

Every function works inside the caller's transaction. The rest of the service reaches these through `modules.Tasks`.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, Iterable, List, Optional

from queue_service import execution_graph
from queue_service.errors import ServiceError, render_template
from queue_service.task_sources.order import order
from queue_service.task_sources.schema import (DECLINED, EVERY_REPO, FINISHED, MAY_START, OPEN, full_ref)
from queue_service.keys import SERVICE_CALLER, Caller

ENDED = ("failed", "rejected", "cancelled")
# Work that is over. It holds its task only as long as the task is still what the work was given.
SETTLED = ("merged", "delivered", "archived")
PLAN_DONE = ("planned", "declined")
NOT_STARTED = ("held", "queued")
CODE, RESEARCH = "code", "research"
DAY = 86400


# ------------------------------------------------------------------ reading

def source_row(connection: sqlite3.Connection, source: str) -> Optional[sqlite3.Row]:
    return connection.execute("SELECT * FROM task_sources_list WHERE id = ?", (source,)).fetchone()


def task_row(connection: sqlite3.Connection, ref: str) -> Optional[sqlite3.Row]:
    source, _, own = ref.partition(":")
    return connection.execute("SELECT * FROM task_sources_tasks WHERE source = ? AND ref = ?", (source, own)).fetchone()


def state(row: sqlite3.Row) -> str:
    if row["finished_at"] is not None:
        return FINISHED
    return DECLINED if row["declined_at"] is not None else row["offer"]


def owns(connection: sqlite3.Connection, ref: str) -> bool:
    return source_row(connection, ref.partition(":")[0]) is not None


def revision(connection: sqlite3.Connection, ref: str) -> Optional[Dict[str, Any]]:
    row = task_row(connection, ref)
    return None if row is None else {
        "revision": row["revision"], "open": row["offer"] == OPEN and row["declined_at"] is None, "changed_at": row["changed_at"]}


def _refs(job: sqlite3.Row) -> List[str]:
    return [job["task_ref"]] if job["task_ref"] else json.loads(job["ticket_refs"] or "[]")


def given_revision(job: sqlite3.Row, ref: str) -> Optional[str]:
    """The text of this task the job was given, or None when the job only carries a ref that looks like it."""
    return json.loads(job["source_keys"] or "{}").get(ref)


def jobs_by_ref(connection: sqlite3.Connection, first: str, after: str) -> Dict[str, List[sqlite3.Row]]:
    """The jobs made from each task whose ref is in this span, newest first."""
    found: Dict[str, List[sqlite3.Row]] = {}
    for job in connection.execute(
            "SELECT l.from_ref, j.* FROM trace_links l JOIN jobs j ON j.id = l.to_ref WHERE l.from_ref >= ? AND l.from_ref < ?"
            " ORDER BY j.created_at DESC, j.rowid DESC", (first, after)):
        if given_revision(job, job["from_ref"]):
            found.setdefault(job["from_ref"], []).append(job)
    return found


def jobs_of(connection: sqlite3.Connection, ref: str) -> List[sqlite3.Row]:
    return jobs_by_ref(connection, ref, ref + "\0").get(ref, [])


def holder(row: sqlite3.Row, jobs: Iterable[sqlite3.Row], besides: Optional[str] = None) -> Optional[sqlite3.Row]:
    """The newest job that has this task in hand. `besides` is a job that does not count."""
    ref = full_ref(row["source"], row["ref"])
    for job in jobs:
        if job["id"] == besides or job["status"] in ENDED:
            continue
        if job["kind"] == RESEARCH and job["status"] in PLAN_DONE:
            continue  # its tasks are carried by the jobs of its plan, or by none
        if job["status"] in SETTLED and (given_revision(job, ref) != row["revision"] or job["created_at"] < row["offered_at"]):
            continue
        return job
    return None


def machines_repos(connection: sqlite3.Connection) -> set:
    return {repo.lower() for worker in connection.execute("SELECT repos FROM workers") for repo in json.loads(worker["repos"])}


def why_not(row: sqlite3.Row, task: Dict[str, Any], source: sqlite3.Row, job: Optional[sqlite3.Row], held_repos: set,
            words: Dict[str, str]) -> Optional[str]:
    """The first reason why this task cannot be started now, in a sentence, or None when it can."""
    settings = json.loads(source["settings"])
    repo = task["repo"]
    if state(row) != OPEN:
        key = state(row)
    elif job is not None:
        key = "held"
    elif settings["paused"]:
        key = "paused"
    elif task["actor"] != "agent":
        key = "actor_" + task["actor"]
    elif task["work"] != CODE:
        key = "work_" + task["work"]
    elif repo is None:
        key = "no_repo"
    elif settings["repos"] != EVERY_REPO and repo.lower() not in {one.lower() for one in settings["repos"]}:
        key = "repo_not_allowed"
    elif repo.lower() not in held_repos:
        key = "no_machine"
    elif task["blocked"]:
        return task["blocked"]
    else:
        return None
    return render_template(words[key], {"source": source["name"], "repo": repo, "job_id": job["id"] if job is not None else "-"})


def reason_against(connection: sqlite3.Connection, config: Dict[str, Any], row: sqlite3.Row,
                   besides: Optional[str] = None) -> Optional[str]:
    job = holder(row, jobs_of(connection, full_ref(row["source"], row["ref"])), besides)
    return why_not(row, json.loads(row["body"]), source_row(connection, row["source"]), job, machines_repos(connection),
                   config["task_sources"]["why_not"])


# ------------------------------------------------------------------ what the platform asks (modules.Tasks)

def check_take_up(connection: sqlite3.Connection, jobs: Any, research: sqlite3.Row, refs: Iterable[str]) -> None:
    """A plan was read with its tasks as they were then. One that changed since, or is in other hands, stops it."""
    for ref in refs:
        row = task_row(connection, ref)
        if row is None or row["revision"] != given_revision(research, ref):
            raise ServiceError(409, "plan_task_changed", {"ref": ref})
        reason = reason_against(connection, jobs.config, row, besides=research["id"])
        if reason:
            raise ServiceError(409, "plan_task_cannot_start", {"ref": ref, "why": reason})


def mark_approved(connection: sqlite3.Connection, jobs: Any, caller: Caller, ref: str, job: sqlite3.Row, now: float) -> None:
    row = task_row(connection, ref)
    connection.execute("UPDATE task_sources_tasks SET approved_revision = ?, approved_by = ?, approved_at = ?, lapsed_at = NULL"
                       " WHERE source = ? AND ref = ?", (row["revision"], caller.role, now, row["source"], row["ref"]))
    detail = {"revision": row["revision"], "status": job["status"], "task_ref": ref}
    if job["parent_job"]:
        detail["plan"] = job["parent_job"]
    jobs._record(connection, caller, "task_sources.approved", job, now, detail=detail, fields={"task_ref": ref}, subject=ref)


def mark_finished(connection: sqlite3.Connection, jobs: Any, caller: Caller, refs: Iterable[str], job: Optional[sqlite3.Row],
                  now: float, note: Optional[str] = None) -> None:
    """The word that a task is done: what a source closes it on. Said once."""
    # A task the job was not made for is finished only when its last step named it and the owner ticked it.
    also = {task["ref"]: task["revision"] for task in execution_graph.related_of(connection, job)} if job else {}
    for ref in refs:
        row = task_row(connection, ref)
        if row is None or row["finished_at"] is not None or (job is not None and not (given_revision(job, ref) or ref in also)):
            continue
        connection.execute("UPDATE task_sources_tasks SET finished_at = ? WHERE source = ? AND ref = ?",
                           (now, row["source"], row["ref"]))
        jobs._record(connection, caller, "task_sources.finished", job, now, subject=ref, fields={"task_ref": ref}, detail={
            "revision": (given_revision(job, ref) or also[ref]) if job is not None else row["revision"], "task_ref": ref,
            "pr_url": job["pr_url"] if job is not None else None, "by_hand": job is None, "note": note})


def order_of(connection: sqlite3.Connection, config: Dict[str, Any], ref: str) -> Optional[Dict[str, Any]]:
    row = task_row(connection, ref)
    if row is None:
        return None
    task = json.loads(row["body"])
    return {"task_ref": ref, "repo": task["repo"], "title": task["title"], "revision": row["revision"],
            "prompt": order(task, source_row(connection, row["source"])["name"], config["task_sources"]["work_order"])}


def sent_by(connection: sqlite3.Connection, source: str, since: float) -> int:
    """New tasks. One that is changed, or offered again, is not new."""
    return connection.execute("SELECT COUNT(*) FROM task_sources_tasks WHERE source = ? AND first_seen_at > ?",
                              (source, since)).fetchone()[0]


def known(connection: sqlite3.Connection) -> List[Dict[str, Any]]:
    tasks = [(json.loads(row["body"]), row) for row in connection.execute(
        "SELECT * FROM task_sources_tasks WHERE offer = ? ORDER BY source, first_seen_at, ref", (OPEN,))]
    return [{"repo": task["repo"], "title": task["title"], "state": state(row)} for task, row in tasks if task["repo"]]


def open_in(connection: sqlite3.Connection, repo: str, limit: int) -> List[Dict[str, Any]]:
    found = []
    for row in connection.execute("SELECT * FROM task_sources_tasks WHERE offer = ? AND declined_at IS NULL AND finished_at"
                                  " IS NULL ORDER BY first_seen_at DESC, source, ref", (OPEN,)):
        task = json.loads(row["body"])
        if task["repo"] and task["repo"].lower() == repo.lower():
            found.append({"ref": full_ref(row["source"], row["ref"]), "title": task["title"], "outcome": task["outcome"],
                          "done_when": task["done_when"], "revision": row["revision"]})
            if len(found) == limit:
                break
    return found


def waiting(connection: sqlite3.Connection, config: Dict[str, Any], now: float) -> List[Dict[str, Any]]:
    """What is done here and still open there, and what sources say is wrong: with one task, or with themselves."""
    settings = config["attention"]
    found = []
    for row in connection.execute(
            "SELECT t.*, s.name FROM task_sources_tasks t JOIN task_sources_list s ON s.id = t.source"
            " WHERE t.offer = ? AND t.finished_at < ? AND t.finished_at > ? AND s.removed_at IS NULL AND t.problem IS NULL",
            (OPEN, now - settings["task_open_after_seconds"], now - settings["task_open_days"] * DAY)):
        task = json.loads(row["body"])
        found.append({"words": "task_open", "ref": full_ref(row["source"], row["ref"]), "at": row["finished_at"],
                      "title": task["title"], "repo": task["repo"], "why": "", "source": row["name"]})
    for row in connection.execute("SELECT t.*, s.name FROM task_sources_tasks t JOIN task_sources_list s ON s.id = t.source"
                                  " WHERE t.offer = ? AND t.problem IS NOT NULL AND s.removed_at IS NULL", (OPEN,)):
        task = json.loads(row["body"])
        found.append({"words": "task_trouble", "ref": full_ref(row["source"], row["ref"]), "at": row["problem_at"],
                      "title": task["title"], "repo": task["repo"], "why": row["problem"], "source": row["name"]})
    for row in connection.execute("SELECT * FROM task_sources_list WHERE problem IS NOT NULL AND removed_at IS NULL"):
        if not json.loads(row["settings"])["paused"]:
            found.append({"words": "source_trouble", "ref": row["id"], "at": row["problem_since"], "title": row["name"],
                          "why": row["problem"], "source": row["name"]})
    return found


def waits_for_you(connection: sqlite3.Connection, job: sqlite3.Row) -> Optional[str]:
    """Triage starts work for a source only where the owner said it may, whatever it has judged."""
    for ref in _refs(job):
        source = source_row(connection, ref.partition(":")[0])
        if source is not None and json.loads(source["settings"])["triage"] != MAY_START:
            return "triage_not_for_this_source"
    return None


def describe(connection: sqlite3.Connection, ref: str) -> Optional[Dict[str, Any]]:
    row = task_row(connection, ref)
    if row is None:
        return None
    task = json.loads(row["body"])
    return {"kind": "source_task", "title": task["title"], "state": state(row), "at": row["first_seen_at"],
            "repo": task["repo"], "url": task["url"], "source": source_row(connection, row["source"])["name"]}


def decided_text(connection: sqlite3.Connection, ref: str) -> Optional[Dict[str, Any]]:
    row = task_row(connection, ref)
    return row and json.loads(row["body"])


def restore(connection: sqlite3.Connection, ref: str, was: Optional[str], now: float) -> bool:
    row = task_row(connection, ref)
    if row is None or row["declined_at"] is None:
        return False
    if row["offer"] != OPEN:
        raise ServiceError(409, "task_withdrawn", {"ref": ref})
    connection.execute("UPDATE task_sources_tasks SET declined_at = NULL, declined_by = NULL, reason = NULL"
                       " WHERE source = ? AND ref = ?", (row["source"], row["ref"]))
    return True


# ------------------------------------------------------------------ when a task changes

def lapse(connection: sqlite3.Connection, jobs: Any, row: sqlite3.Row, reason: str, now: float) -> None:
    """A job that nobody has begun must not run on a text that is gone. Work under way goes on: a source can
    neither stop it nor throw it away."""
    ref = full_ref(row["source"], row["ref"])
    words = jobs.config["task_sources"]["lapsed"]
    said = {"source": source_row(connection, row["source"])["name"]}
    for job in jobs_of(connection, ref):
        if job["kind"] not in (None, CODE) or job["status"] not in NOT_STARTED or job["round"]:
            continue
        note = render_template(words[reason], said)
        job = jobs._update(connection, job["id"], now, status="cancelled", note=note, lease_until=None)
        jobs._record(connection, SERVICE_CALLER, "job.cancelled", job, now, detail={"note": note, "lapsed": True})
        for carried in _refs(job):
            theirs = task_row(connection, carried)
            if theirs is None:
                continue
            connection.execute("UPDATE task_sources_tasks SET lapsed_at = ? WHERE source = ? AND ref = ?",
                               (now, theirs["source"], theirs["ref"]))
            why = note if carried == ref else render_template(words["together"], said)
            jobs._record(connection, SERVICE_CALLER, "task_sources.lapsed", job, now, subject=carried, fields={"task_ref": carried},
                         detail={"task_ref": carried, "revision": given_revision(job, carried), "reason": why})
        jobs._queue_plan_check(connection, job, now)


def lapse_changed(connection: sqlite3.Connection, jobs: Any, ref: str, now: float) -> None:
    """The same for a job that comes back to the queue after its task changed: a machine had it then, and never began."""
    row = task_row(connection, ref)
    lapse(connection, jobs, row, "changed" if row["offer"] == OPEN else row["offer"], now)
