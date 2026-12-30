"""Tasks that a run proposes once its work is verified (SPEC, Checks before and during a run). They are listed as
tasks of a source the service keeps itself, so they wait for the owner like any other, and triage may not start them."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any, Dict, List

from queue_service.errors import render_template
from queue_service.keys import SERVICE_CALLER
from queue_service.task_sources import board
from queue_service.task_sources.schema import FOLLOW_UPS


def propose(connection: sqlite3.Connection, jobs: Any, job: sqlite3.Row, items: List[Dict[str, Any]], now: float) -> None:
    """In the transaction of the report that made the result. What was proposed once is not offered again."""
    from queue_service.task_sources.service import START_SETTINGS, TaskSources
    service = TaskSources(jobs)
    words = service.settings["follow_ups"]
    row = board.source_row(connection, FOLLOW_UPS)
    if row is None:
        connection.execute("INSERT INTO task_sources_list (id, name, named_by, settings, added_by, added_at)"
                           " VALUES (?, ?, 'owner', ?, ?, ?)",
                           (FOLLOW_UPS, words["name"], json.dumps(START_SETTINGS), SERVICE_CALLER.name, now))
    elif row["removed_at"] is not None or row["added_by"] != SERVICE_CALLER.name:
        return  # the owner took the list away, or has a source of their own by this name
    limits = service.settings["limits"]
    for item in items:
        said = {"job": job["id"], "title": job["title"], "reason": item["reason"], "kind": item["kind"]}
        task = service.shape.task({
            "ref": "%s-%s" % (job["id"], hashlib.sha256(item["title"].encode()).hexdigest()[:8]),
            "title": item["title"][: limits["title_max"]], "repo": job["repo"], "base_branch": job["base_branch"],
            "outcome": item["reason"][: limits["outcome_max"]],
            "why": render_template(words["why"], said)[: limits["why_max"]],
            "evidence": [{"trust": "derived", "text": " ".join(item["evidence"].split())[: limits["line_max"]]}]
            if item["evidence"].strip() else [],
            "kind": item["kind"], "actor": words["actors"].get(item["kind"], "agent"), "links": [job["id"]]})
        service._offer(connection, SERVICE_CALLER, FOLLOW_UPS, task, now)
