"""The results that runs made, as they are shown before anyone accepts them (SPEC, Results and delivery).

One row for each commit, written by the worker that made it and never changed: what the owner reads is what they
accept, by its commit. The commit itself is not here. It stays on the machine that made it, and the diff is all
the service has of it.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional

from queue_service import validation
from queue_service.errors import ServiceError, missing_field
from queue_service.research import KIND_CODE, KIND_FIX, canonical_json, sha256_of

SCHEMA = """
CREATE TABLE IF NOT EXISTS results (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    round INTEGER NOT NULL,
    made_by_job TEXT,
    head_sha TEXT NOT NULL,
    body TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    stored_at REAL NOT NULL,
    UNIQUE (job_id, head_sha)
);
CREATE TRIGGER IF NOT EXISTS results_refuse_update BEFORE UPDATE ON results
BEGIN
    SELECT RAISE(ABORT, 'results are append-only');
END;
CREATE TRIGGER IF NOT EXISTS results_refuse_delete BEFORE DELETE ON results
BEGIN
    SELECT RAISE(ABORT, 'results are append-only');
END;
"""

FIELDS = ("attempt", "round", "base_branch", "base_sha", "head_sha", "title", "message", "summary", "remaining", "files",
          "sensitive_paths", "diff", "diff_truncated")


def _checked(service: Any, body: Any) -> Dict[str, Any]:
    """Exactly the fields of a result, each in its shape and size. All of it is text from an agent's work: it is
    kept as it is, and whoever shows it shows it as text."""
    body, limits, bad = service._require_object(body), service.config["result_limits"], service._bad
    for name in FIELDS:
        if name not in body:
            raise missing_field(name)
    for name in body:
        if name not in FIELDS:
            raise bad(name, "one_of", values=", ".join(FIELDS))
    for name in ("attempt", "round"):
        if not validation.is_non_negative_int(body[name]):
            raise bad(name, "non_negative_int")
    for name in ("base_sha", "head_sha"):
        if not validation.is_head_sha(body[name]):
            raise bad(name, "head_sha")
    if not validation.is_branch_name(body["base_branch"], service.limits["base_branch_max"]):
        raise bad("base_branch", "branch")
    if not validation.is_single_line_text(body["title"], 1, service.limits["title_max"]):
        raise bad("title", "single_line", min=1, max=service.limits["title_max"])
    for name, most in (("message", limits["message_max"]), ("summary", limits["summary_max"]),
                       ("diff", service.config["result_max_body_bytes"])):
        if not validation.is_text(body[name], 0, most):
            raise bad(name, "text_length", min=0, max=most)
    if not isinstance(body["diff_truncated"], bool):
        raise bad("diff_truncated", "boolean")
    for name, most, item_max in (("remaining", limits["remaining_max"], limits["remaining_item_max"]),
                                 ("sensitive_paths", limits["sensitive_max"], limits["path_max"])):
        if not isinstance(body[name], list) or len(body[name]) > most:
            raise bad(name, "list", min=0, max=most)
        if not all(validation.is_text(one, 1, item_max) for one in body[name]):
            raise bad(name, "text_length", min=1, max=item_max)
    files = body["files"]
    if not isinstance(files, list) or len(files) > limits["files_max"]:
        raise bad("files", "list", min=0, max=limits["files_max"])
    for file in files:
        if (not isinstance(file, dict) or set(file) != {"path", "added", "removed"}
                or not validation.is_text(file["path"], 1, limits["path_max"])
                or not all(count is None or validation.is_non_negative_int(count) for count in (file["added"], file["removed"]))):
            raise bad("files", "result_files")
    return body


def _made_for(service: Any, connection: sqlite3.Connection, caller: Any, job: sqlite3.Row) -> Optional[str]:
    """The fix that made it, or None for the job's own run. Nobody else's machine may say what a job came to."""
    if job["fix_job"]:
        fix = service._load(connection, job["fix_job"])
        service._require_owner(connection, caller, fix)
        service._require_status(fix, ["running"])
        return fix["id"]
    service._require_owner(connection, caller, job)
    service._require_kind(job, KIND_CODE)
    service._require_status(job, ["running"])
    return None


def put(service: Any, caller: Any, job_id: Any, body: Any) -> Dict[str, Any]:
    body = _checked(service, body)
    digest, now = sha256_of(body), service.clock()
    stored = {"head_sha": body["head_sha"], "sha256": digest}
    with service.store.transaction() as connection:
        job = service._load(connection, job_id)
        made_by = _made_for(service, connection, caller, job)
        for name in ("attempt", "round"):
            if body[name] != job[name]:
                raise ServiceError(409, "stale_run")
        before = find(connection, job["id"], body["head_sha"])
        if before is not None:
            if before["sha256"] == digest:
                return stored
            raise ServiceError(409, "result_conflict", {"head_sha": body["head_sha"][:12]})
        connection.execute("INSERT INTO results (job_id, attempt, round, made_by_job, head_sha, body, sha256, stored_at)"
                           " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (job["id"], job["attempt"], job["round"], made_by,
                                                               body["head_sha"], canonical_json(body), digest, now))
        # The job does not carry this commit yet, so the summary takes it from the result itself.
        service._record(connection, caller, "run.result_stored", job, now, detail=dict(
            stored, base_sha=body["base_sha"], made_by_job=made_by, **change_of(body)),
            fields={"short_sha": body["head_sha"][:12]})
    return stored


def find(connection: sqlite3.Connection, job_id: str, head_sha: Any) -> Optional[sqlite3.Row]:
    return connection.execute("SELECT * FROM results WHERE job_id = ? AND head_sha = ?", (job_id, head_sha)).fetchone()


def require(connection: sqlite3.Connection, job: sqlite3.Row, head_sha: Any) -> Dict[str, Any]:
    """The stored result of this attempt for that commit. A commit nobody can read is no result."""
    row = find(connection, job["id"], head_sha)
    if row is None or row["attempt"] != job["attempt"]:
        raise ServiceError(409, "no_result")
    return json.loads(row["body"])


def change_of(body: Dict[str, Any]) -> Dict[str, Any]:
    """How large the change is, for lists."""
    return {"files": len(body["files"]), "added": sum(file["added"] or 0 for file in body["files"]),
            "removed": sum(file["removed"] or 0 for file in body["files"]), "sensitive": len(body["sensitive_paths"]),
            "truncated": body["diff_truncated"]}


def on_job(body: Dict[str, Any]) -> Dict[str, Any]:
    """The columns of a job whose current commit this is."""
    return {"head_sha": body["head_sha"], "base_sha": body["base_sha"], "change": json.dumps(change_of(body))}


def feedback_of(connection: sqlite3.Connection, job: sqlite3.Row, row: sqlite3.Row) -> Optional[str]:
    """What the result answers to: what the owner sent back, or why the merge was refused."""
    if row["made_by_job"] is None:
        return job["feedback"] if row["round"] else None
    fix = connection.execute("SELECT targets FROM jobs WHERE id = ? AND kind = ?", (row["made_by_job"], KIND_FIX)).fetchone()
    reasons: List[str] = [target["reason"] for target in json.loads(fix["targets"]) if target["job"] == job["id"]] if fix else []
    return reasons[0] if reasons else None
