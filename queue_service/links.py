"""Links and trajectories (SPEC, The trace): what led to what, across every module.

A ref names one thing: a job by its id, anything else as `<module or source>:<its own ref>`. A link
says one led to another and is never changed or removed. A trajectory is what a ref came from and
what came of it, with what is known about each thing on the way.
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Tuple

from queue_service import modules as platform, trace, validation

SCHEMA = """
CREATE TABLE IF NOT EXISTS trace_links (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    at REAL NOT NULL,
    from_ref TEXT NOT NULL,
    to_ref TEXT NOT NULL,
    relation TEXT NOT NULL,
    UNIQUE (from_ref, to_ref, relation)
);
CREATE INDEX IF NOT EXISTS trace_links_by_to ON trace_links (to_ref);
CREATE TRIGGER IF NOT EXISTS trace_links_refuse_update BEFORE UPDATE ON trace_links
BEGIN
    SELECT RAISE(ABORT, 'links are append-only');
END;
CREATE TRIGGER IF NOT EXISTS trace_links_refuse_delete BEFORE DELETE ON trace_links
BEGIN
    SELECT RAISE(ABORT, 'links are append-only');
END;
"""

REF = re.compile(r"(jb_[0-9a-f]{12}|[a-z][a-z0-9-]{1,40}:[A-Za-z0-9][A-Za-z0-9._-]{0,80})\Z")
SCOUT_TASK = re.compile(r"scouts:SC-([1-9][0-9]{0,8})\Z")
# A ref that names a ticket somewhere else, as `tracker:DEMO-12`. Nothing here holds such a task, so only the jobs
# that carry it say whether it has been sent. Any other text may be used as often as you like.
TICKET = re.compile(r"[a-z][a-z0-9-]{1,40}:[A-Z][A-Z0-9]{1,9}-[0-9]{1,6}\Z")

BECAME, PLANNED, CHECKED_BY, FIXED_BY = "became", "planned", "checked_by", "fixed_by"
STUDIED_BY, CARRIED_BY = "studied_by", "carried_by"
KIND_RESEARCH, KIND_CHECK = "research", "check"


def is_ref(value: Any) -> bool:
    return isinstance(value, str) and REF.match(value) is not None


def add(connection: sqlite3.Connection, now: float, from_ref: str, to_ref: str, relation: str) -> None:
    connection.execute("INSERT OR IGNORE INTO trace_links (at, from_ref, to_ref, relation) VALUES (?, ?, ?, ?)",
                       (now, from_ref, to_ref, relation))


def add_for_job(connection: sqlite3.Connection, job: sqlite3.Row) -> None:
    """The links a job implies, from its own fields. A `task_ref` that is free text is no ref."""
    pairs: List[Tuple[str, str]] = []
    if is_ref(job["task_ref"]):
        pairs.append((job["task_ref"], BECAME))
    if job["parent_job"]:
        pairs.append((job["parent_job"], CHECKED_BY if job["kind"] == KIND_CHECK else PLANNED))
    for ref in json.loads(job["ticket_refs"] or "[]"):
        if is_ref(ref):
            pairs.append((ref, STUDIED_BY if job["kind"] == KIND_RESEARCH else CARRIED_BY))
    if not job["parent_job"]:  # a check's targets are its plan's own blocks
        pairs += [(target["job"], FIXED_BY) for target in json.loads(job["targets"] or "[]")]
    for ref, relation in pairs:
        add(connection, job["created_at"], ref, job["id"], relation)


def add_missing(connection: sqlite3.Connection) -> None:
    """Once, for a database from before links: what its jobs imply."""
    if connection.execute("SELECT 1 FROM trace_links LIMIT 1").fetchone():
        return
    for job in connection.execute("SELECT * FROM jobs ORDER BY created_at, rowid").fetchall():
        add_for_job(connection, job)


def _walk(connection: sqlite3.Connection, start: str, here: str, there: str, limit: int) -> Tuple[List[str], bool]:
    """Every ref reached from `start` in one direction, nearest first, and whether `limit` cut it."""
    seen, wave = [start], [start]
    while wave:
        reached = []
        for ref in wave:
            # `here` and `there` are this file's own column names, never a caller's text.
            for row in connection.execute("SELECT {} AS ref FROM trace_links WHERE {} = ? ORDER BY n".format(there, here),
                                          (ref,)):
                if row["ref"] not in seen:
                    if len(seen) >= limit:
                        return seen, True
                    seen.append(row["ref"])
                    reached.append(row["ref"])
        wave = reached
    return seen, False


def _describe(connection: sqlite3.Connection, ref: str, modules: Iterable[Any]) -> Dict[str, Any]:
    node: Dict[str, Any] = {"ref": ref, "kind": None, "title": None, "state": None, "at": None, "origin": None,
                            "repo": None, "cost_usd": None}
    if validation.is_job_id(ref):
        job = connection.execute("SELECT * FROM jobs WHERE id = ?", (ref,)).fetchone()
        if job is not None:
            cost = connection.execute("SELECT SUM(cost_usd) FROM run_outcomes WHERE job_id = ?", (ref,)).fetchone()[0]
            node.update(kind=job["kind"] or "code", title=job["title"], state=job["status"], at=job["created_at"],
                        origin=json.loads(job["origin"]) if job["origin"] else None, repo=job["repo"], cost_usd=cost)
        return node
    scout_task = SCOUT_TASK.match(ref)
    if scout_task:
        row = connection.execute("SELECT * FROM scout_tasks WHERE n = ?", (int(scout_task.group(1)),)).fetchone()
        if row is not None:
            node.update(kind="scout_task", title=json.loads(row["body"])["title"], state=row["state"],
                        at=row["created_at"], repo=row["repo"])
        return node
    module = platform.owner_of(connection, ref, modules)
    if module:
        node.update(module.describe(connection, ref) or {})
    return node


def decided_on(connection: sqlite3.Connection, ref: str, modules: Iterable[Any]) -> Dict[str, Any]:
    """What a decision about `ref` was about: what it is, and the text that was judged. Its
    state is left out, being already the one the decision gave it."""
    node = {key: value for key, value in _describe(connection, ref, modules).items() if value is not None and key != "state"}
    scout_task = SCOUT_TASK.match(ref)
    if scout_task:
        row = connection.execute("SELECT body FROM scout_tasks WHERE n = ?", (int(scout_task.group(1)),)).fetchone()
        if row is not None:
            node["text"] = json.loads(row["body"])
    module = platform.owner_of(connection, ref, modules)
    if module and module.decided_text is not None:
        node["text"] = module.decided_text(connection, ref)
    return node


def trajectory(connection: sqlite3.Connection, ref: str, modules: Iterable[Any], nodes_max: int,
               events_max: int) -> Optional[Dict[str, Any]]:
    """None when nothing in the platform knows this ref."""
    above, cut_above = _walk(connection, ref, "to_ref", "from_ref", nodes_max)
    below, cut_below = _walk(connection, ref, "from_ref", "to_ref", nodes_max)
    refs = list(reversed(above)) + below[1:]
    marks = ",".join("?" for _ in refs)
    nodes = [_describe(connection, one, modules) for one in refs]
    links = connection.execute("SELECT * FROM trace_links WHERE from_ref IN ({0}) AND to_ref IN ({0}) ORDER BY n"
                               .format(marks), refs + refs).fetchall()
    events = connection.execute("SELECT * FROM events WHERE job_id IN ({0}) OR subject IN ({0}) ORDER BY seq DESC LIMIT ?"
                                .format(marks), refs + refs + [events_max]).fetchall()
    if len(refs) == 1 and nodes[0]["kind"] is None and not events:
        return None
    return {"ref": ref, "nodes": nodes, "cut": cut_above or cut_below,
            "links": [{"from": row["from_ref"], "to": row["to_ref"], "relation": row["relation"], "at": row["at"]}
                      for row in links],
            "events": [trace.event_to_dict(row) for row in reversed(events)]}
