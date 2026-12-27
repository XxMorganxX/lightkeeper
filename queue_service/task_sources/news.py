"""What became of a source's tasks, read out of the trace. Nothing is stored for it: the cursor is the number of the
last event that was looked at.

Which event is told, and in which word, is config `task_sources.news`. An event that nobody writes yet does no harm there.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Mapping

from queue_service.task_sources.schema import span

WHO = {"approver": "owner", "triager": "triage"}
WITH_REASON = ("declined", "lapsed")


def _told(event: sqlite3.Row, detail: Mapping[str, Any]) -> bool:
    kind = event["kind"]
    if kind == "task_sources.approved":
        return detail.get("status") == "queued"   # one that is held is told when it is released
    if kind == "job.released":
        return not event["round"]
    if kind == "run.failed":
        return not (detail.get("retry_scheduled") or detail.get("kept_in_review"))
    if kind == "job.cancelled":
        return not detail.get("lapsed")           # told as `lapsed`, with the reason
    return True


def read(connection: sqlite3.Connection, source: str, words: Mapping[str, str], after: int, limit: int) -> Dict[str, Any]:
    """A page of news. Events with one number are never split between two pages, so `next` can be sent back as it is."""
    # Read first: what is written meanwhile belongs to the next call.
    newest = connection.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
    first, last = span(source)
    here = "e.seq > ? AND e.seq <= ? AND e.kind IN (%s)" % ", ".join("?" for _ in words)
    # What happened to the jobs made from its tasks, and what was said about the tasks themselves.
    rows = connection.execute(
        "SELECT e.*, l.from_ref AS ref, j.source_keys AS given FROM events e"
        " JOIN trace_links l ON l.to_ref = e.job_id AND l.relation != 'studied_by' JOIN jobs j ON j.id = e.job_id"
        " WHERE " + here + " AND e.subject = e.job_id AND l.from_ref >= ? AND l.from_ref < ?"
        " UNION ALL SELECT e.*, e.subject, NULL FROM events e WHERE " + here + " AND e.subject >= ? AND e.subject < ?"
        " ORDER BY seq, ref", 2 * ([after, newest] + list(words) + [first, last]))
    found: List[Dict[str, Any]] = []
    for row in rows:
        if len(found) >= limit and row["seq"] != found[-1]["n"]:
            return {"news": found, "next": found[-1]["n"], "more": True}
        detail = json.loads(row["detail"])
        about_a_job = row["subject"] == row["job_id"]
        revision = json.loads(row["given"] or "{}").get(row["ref"]) if about_a_job else detail.get("revision")
        # A job can carry a ref that only looks like one of these: then it was not made from the task.
        if (about_a_job and revision is None) or not _told(row, detail):
            continue
        what = words[row["kind"]]
        found.append({"n": row["seq"], "at": row["received_at"], "ref": row["ref"][len(first):], "what": what,
                      "revision": revision, "by": WHO.get(row["actor_role"]), "job": row["job_id"],
                      "pr_url": detail.get("pr_url"), "reason": detail.get("reason") if what in WITH_REASON else None,
                      "note": detail.get("note") if row["kind"] == "task_sources.finished" else None})
    return {"news": found, "next": max(after, newest), "more": False}
