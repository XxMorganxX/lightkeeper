"""Finished work follows the branch it goes into (SPEC, Results and delivery).

Checked work is bound to the base it was verified on. When that branch moves, the work is not started over: a later
round puts the same change on the branch as it is now and checks it again. A press that asked for the merge holds for
the change, so an unchanged change goes on by itself. Where a session had to write code, the owner reads it first.
`jobs.refresh` says what the round is for, and counts only in that round. These functions take the JobService.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Mapping, Optional

from queue_service import execution_graph as graph, results, review_gate
from queue_service.errors import ServiceError
from queue_service.keys import SERVICE_CALLER
from queue_service.states import DELIVERING, IN_REVIEW, MERGE, MERGING, RESTING

CHANGES_REQUESTED = "changes_requested"
AT_WORK = (CHANGES_REQUESTED, "claimed", "running")
# What another base does to a verified result, and a round puts right.
CAUSES = frozenset(("conflicts", "behind", "base_moved"))
# Checks of the commit as it is say nothing about the next one.
_OF_THIS_COMMIT = frozenset(("checks_pending", "checks_failed", "checks_missing"))
STARTED = "job.refresh_started"
CARRIED_ON = "job.accepted_unchanged"


def of(job: Any) -> Optional[Dict[str, Any]]:
    """What the job's present round was started for, or None when it is no such round."""
    said = json.loads(job["refresh"]) if job["refresh"] else None
    return said if said and said["round"] == job["round"] else None


def under_way(job: Any) -> Optional[Dict[str, Any]]:
    return of(job) if job["status"] in AT_WORK else None


def _count(db: sqlite3.Connection, job: Any, more: str = "", *values: Any) -> int:
    return db.execute("SELECT COUNT(*) FROM events WHERE job_id = ? AND attempt = ? AND kind = ?" + more,
                      (job["id"], job["attempt"], STARTED, *values)).fetchone()[0]


def possible(config: Mapping[str, Any], db: sqlite3.Connection, job: Any) -> bool:
    """Whether this result can follow its branch. One of a plan is checked together with the others, and starts over."""
    return bool(config["refresh"]["automatic"] and (job["graph_version"] or 0) >= 3 and (job["kind"] or "code") == "code"
                and not job["parent_job"] and not job["fix_job"] and job["head_sha"] and job["status"] in RESTING
                and _count(db, job) < config["refresh"]["rounds_max"])


def fits(kinds: Any) -> bool:
    """Whether a round puts right everything that stops a merge."""
    return bool(set(kinds) & CAUSES) and set(kinds) <= CAUSES | _OF_THIS_COMMIT


def before_a_press(config: Mapping[str, Any], db: sqlite3.Connection, job: Any) -> bool:
    """A conflict is dealt with before the owner reads the work, once for each commit."""
    return possible(config, db, job) and not graph.changed(db, job) and not _count(
        db, job, " AND json_extract(detail, '$.accepted_head') = ?", job["head_sha"])


def ahead(service: Any, db: sqlite3.Connection, job: Any) -> Optional[str]:
    """Another job whose merge was asked for and is on its way into the same branch. One lands at a time: each merge
    moves the branch under the others. One that has not moved for a while holds nobody up."""
    base = service.expected_base_named(job)
    for other in db.execute("SELECT * FROM jobs WHERE repo = ? COLLATE NOCASE AND id != ? AND updated_at >= ?"
                            " AND status IN (?, ?, ?, 'claimed', 'running')",
                            (job["repo"], job["id"], service.clock() - service.config["refresh"]["line_seconds"],
                             DELIVERING, MERGING, CHANGES_REQUESTED)).fetchall():
        landing = other["status"] == MERGING or (other["status"] == DELIVERING and other["how"] == MERGE) \
            or (under_way(other) or {}).get("asked")
        if landing and service.expected_base_named(other) == base:
            return other["id"]
    return None


def start(service: Any, db: sqlite3.Connection, job: Any, now: float, cause: List[str], asked: bool) -> sqlite3.Row:
    """The round. The result stays what it is until the new one is there."""
    packet = review_gate.packet(db, job, now, service.config["graph"])
    said = {"round": job["round"] + 1, "cause": sorted(cause), "asked": asked, "accepted_head": job["head_sha"],
            "open_first": packet.get("open_first")}
    job = service._update(db, job["id"], now, status=CHANGES_REQUESTED, round=job["round"] + 1, lease_until=None, preflight=None,
                          note=None, feedback=service.config["refresh"]["feedback"], refresh=json.dumps(said))
    service._record(db, SERVICE_CALLER, STARTED, job, now, detail=dict(said, automatic=True),
                    summary_key=STARTED + (".asked" if asked else ""))
    return job


def base_moved(service: Any, job: Any) -> bool:
    """Whether the branch is known to have moved since the work was verified. Asked outside any transaction. What
    cannot be read counts as not moved: the merge asks again."""
    try:
        with service.store.reading() as db:
            verified = review_gate.packet(db, job, service.clock(), service.config["graph"])["verified_base"]
        return service.pull_request_host.branch_head(job["repo"], service.expected_base(job)) != verified
    except Exception:  # noqa: BLE001
        return False


def _lines(diff: str) -> Dict[str, List[str]]:
    """What a diff adds and takes away, by file. Where in the file, and what stands around it, may differ."""
    found: Dict[str, List[str]] = {}
    mine: List[str] = []
    inside = False
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            mine, inside = found.setdefault(line, []), False
        elif line.startswith("@@"):
            inside = True
        elif inside:
            if line[:1] in ("+", "-", "\\"):
                mine.append(line)
        elif line.startswith("index "):
            blobs = line.split(" ")
            mine.append("index " + blobs[1].split("..")[-1])  # kept only for a file whose lines git does not show
        elif line.startswith(("Binary files", "GIT binary", "old mode", "new mode", "new file", "deleted file")):
            mine.append(line)
    return {name: [line for line in said if not line.startswith("index ") or any(one.startswith("Binary") for one in said)]
            for name, said in found.items()}


def same_change(before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    """Whether both results add and remove the same lines in the same files. One that was cut cannot be compared."""
    if before["diff_truncated"] or after["diff_truncated"] or before["base_branch"] != after["base_branch"]:
        return False
    was, now = _lines(before["diff"]), _lines(after["diff"])
    return bool(was) and was == now


def _why_not(service: Any, db: sqlite3.Connection, job: Any, said: Mapping[str, Any], packet: Mapping[str, Any]) -> Optional[str]:
    """The key of why the owner has to read it again, or None."""
    accepted = results.find(db, job["id"], said["accepted_head"])
    wrote = any(step["node"] == "implement" for step in graph.history(db, job))
    if wrote or accepted is None or not same_change(json.loads(accepted["body"]), results.require(db, job, job["head_sha"])):
        return "changed"
    if packet["merge_blockers"] or packet["changed_tasks"]:
        return "blocked"
    return "findings" if packet.get("open_first") not in (None, said["open_first"]) else None


def go_on(service: Any, db: sqlite3.Connection, job: Any, now: float) -> sqlite3.Row:
    """Called when a round has handed in its result, in the same transaction. The press that asked for the merge holds
    for an unchanged change. Anything else waits for the owner and says why."""
    said = of(job)
    if not said or not said["asked"]:
        return job
    packet = review_gate.packet(db, job, now, service.config["graph"])
    why = _why_not(service, db, job, said, packet)
    if why:
        return service._update(db, job["id"], now, note=service.config["refresh"]["to_read"][why])
    refs = [ref for ref in json.loads(job["finishes"] or "[]") if ref in packet["eligible_refs_after_merge"]]
    review_gate.record(db, job, now, SERVICE_CALLER.name, "accept", packet["packet_digest"],
                       dict(report_digest=packet["report_digest"], head_sha=job["head_sha"], verified_base=packet["verified_base"],
                            how=MERGE, changed_tasks_seen={}, refs=refs, accepted_as=said["accepted_head"]))
    job = service._update(db, job["id"], now, status=DELIVERING, how=MERGE, lease_until=None, note=None, finishes=json.dumps(refs),
                          head_repo=job["head_repo"] or service._fork_for(job["repo"]))
    service._record(db, SERVICE_CALLER, CARRIED_ON, job, now, detail={
        "head_sha": job["head_sha"], "accepted_as": said["accepted_head"], "how": MERGE, "refs": refs, "automatic": True})
    return job


def to_look_at(service: Any, caller: Any) -> Dict[str, Any]:
    """The results on this machine that wait to be read, for it to try on their branch as it is now. They are on no
    other machine and not on GitHub, so nobody else can."""
    with service.store.reading() as db:
        rows = db.execute("SELECT * FROM jobs WHERE status = ? AND machine = ? ORDER BY updated_at, rowid",
                          (IN_REVIEW, caller.machine)).fetchall()
        found = []
        for job in rows:
            if before_a_press(service.config, db, job):
                made = results.require(db, job, job["head_sha"])
                found.append({"job_id": job["id"], "attempt": job["attempt"], "repo": job["repo"], "head_sha": job["head_sha"],
                              "base_branch": made["base_branch"], "base_sha": made["base_sha"]})
        return {"results": found[:service.config["refresh"]["looks_max"]]}


def conflicts(service: Any, caller: Any, job_id: Any, body: Any) -> Dict[str, Any]:
    """A machine says that a result it holds conflicts with its branch now."""
    head, now = service._require_object(body).get("head_sha"), service.clock()
    with service.store.transaction() as db:
        job = service._load(db, job_id)
        service._require_owner(db, caller, job)
        if job["status"] != IN_REVIEW or job["head_sha"] != head:
            raise ServiceError(409, "stale_head_sha", {"expected": job["head_sha"], "given": head})
        if before_a_press(service.config, db, job):
            job = start(service, db, job, now, ["conflicts"], asked=False)
        return {"started": under_way(job) is not None}


def said_of(job: Any) -> Optional[Dict[str, Any]]:
    """`refresh` of a job as it is told: only while the round is at work."""
    said = under_way(job)
    return {"cause": said["cause"], "asked": said["asked"]} if said else None

