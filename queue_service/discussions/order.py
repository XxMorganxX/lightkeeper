"""The one way out of a discussion: the details the owner kept, written into a job's order.

The core calls `take` while it adds or releases a job, inside that job's own transaction. It is given
numbers and answers text from this module's tables, so no caller supplies words.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from queue_service import links, validation
from queue_service.errors import ServiceError, render_template
from queue_service.discussions.schema import talk_ref

OPEN, CLOSED = "open", "closed"
SUGGESTED, KEPT, DROPPED, SENT = "suggested", "kept", "dropped", "sent"
TASK, JOB, PLAN, PROJECT = "task", "job", "plan", "project"
INFORMED = "informed"


def _is_about(talk: sqlite3.Row, job: Mapping[str, Any]) -> bool:
    if (talk["repo"] or "").lower() != job["repo"].lower():
        return False
    return talk["kind"] == PROJECT or talk["about_ref"] in (job["id"], job["task_ref"])


def take(connection: sqlite3.Connection, config: Dict[str, Any], numbers: Any, job: Mapping[str, Any]
         ) -> Tuple[str, Callable[[str, float], Dict[str, Any]]]:
    """(the text for the end of the job's order, what to call once the job has it). `job` has `id`
    (None before it is added), `repo` and `task_ref`. The second marks the details as sent, links the
    discussion to the job, closes it unless it is a project's, and answers what the trace should say."""
    settings = config["discussions"]
    limit = settings["limits"]["details_per_job_max"]
    if (not isinstance(numbers, list) or not 1 <= len(numbers) <= limit or len(set(map(str, numbers))) != len(numbers)
            or not all(validation.is_non_negative_int(n) for n in numbers)):
        raise ServiceError(400, "details_malformed", {"limit": limit})
    rows: List[sqlite3.Row] = []
    for n in numbers:
        detail = connection.execute("SELECT * FROM discussions_details WHERE n = ?", (n,)).fetchone()
        if detail is None:
            raise ServiceError(404, "detail_not_found")
        if detail["state"] != KEPT:
            raise ServiceError(409, "detail_not_kept", {"state": detail["state"]})
        rows.append(detail)
    talks = {row["talk_n"] for row in rows}
    talk = connection.execute("SELECT * FROM discussions_talks WHERE n = ?", (rows[0]["talk_n"],)).fetchone()
    if len(talks) != 1 or not _is_about(talk, job):
        raise ServiceError(409, "detail_not_about_this")
    # One line each, so none can pass for a heading of the order.
    text = render_template(settings["order_part"], {
        "details": "\n".join("- " + " ".join(row["text"].split()) for row in sorted(rows, key=lambda row: row["n"]))})

    def sent(job_id: str, now: float) -> Dict[str, Any]:
        for row in rows:
            connection.execute("UPDATE discussions_details SET state = ?, job_id = ?, changed_at = ? WHERE n = ?",
                               (SENT, job_id, now, row["n"]))
        connection.execute("UPDATE discussions_talks SET state = ?, changed_at = ? WHERE n = ?",
                           (OPEN if talk["kind"] == PROJECT else CLOSED, now, talk["n"]))
        links.add(connection, now, talk_ref(talk["n"]), job_id, INFORMED)
        return {"discussion": talk_ref(talk["n"]), "details": sorted(row["n"] for row in rows)}

    return text, sent


def being_discussed(connection: sqlite3.Connection, job: sqlite3.Row) -> Optional[str]:
    """The owner has asked something about this job or its task and has not settled it."""
    asked = connection.execute(
        "SELECT 1 FROM discussions_talks t WHERE t.state = ? AND t.about_ref IN (?, ?) AND EXISTS"
        " (SELECT 1 FROM discussions_turns u WHERE u.talk_n = t.n) LIMIT 1",
        (OPEN, job["id"], job["task_ref"] or job["id"])).fetchone()
    return "being_discussed" if asked else None
