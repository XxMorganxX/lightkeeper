"""The Trash (SPEC, Trash, bell and what needs you): what the owner said no to, until they restore it or empty it.

A row is made from the decision that threw the thing away (decisions.record), in the same transaction.
What it was about is read from that decision, so nothing is kept twice.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, Iterable, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS trash (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_n INTEGER NOT NULL UNIQUE REFERENCES decisions(n),
    kind TEXT NOT NULL,
    ref TEXT NOT NULL,
    title TEXT,
    repo TEXT,
    was TEXT,
    put_at REAL NOT NULL,
    state TEXT NOT NULL,
    settled_at REAL,
    settled_by TEXT
);
CREATE INDEX IF NOT EXISTS trash_by_ref ON trash (ref, state);
CREATE TRIGGER IF NOT EXISTS trash_refuse_rewrite BEFORE UPDATE ON trash WHEN OLD.state <> 'in_trash'
BEGIN
    SELECT RAISE(ABORT, 'what was restored or emptied stays so');
END;
CREATE TRIGGER IF NOT EXISTS trash_refuse_delete BEFORE DELETE ON trash
BEGIN
    SELECT RAISE(ABORT, 'the trash is emptied by marking, never by deleting');
END;
"""

# `back` came back another way: the owner ran it again, or approved it again.
IN_TRASH, RESTORED, BACK, EMPTIED = "in_trash", "restored", "back", "emptied"
TASK, PROPOSAL, IDEA, PLAN, JOB = "task", "proposal", "idea", "plan", "job"

# (the decision's event, its gate) -> what was thrown away. A rejected pull request has the gate `land`
# and a stopped run the gate `run`: neither is here.
THROWN_AWAY = {("task_sources.declined", "start"): TASK,
               ("scout_task.dismissed", "start"): PROPOSAL,
               ("task_lake.rejected", "start"): IDEA, ("job.rejected", "plan"): PLAN, ("job.cancelled", "start"): JOB}
JOB_KINDS = ("code", "research")  # a check and a fix are made by the service, never chosen by the owner


def put(connection: sqlite3.Connection, decision: sqlite3.Row) -> None:
    """The thing a decision threw away, if it threw one away."""
    kind = THROWN_AWAY.get((decision["kind"], decision["gate"]))
    if kind is None or not decision["subject"]:
        return
    about = json.loads(decision["about"])
    detail, job, thing = about["detail"], about.get("job") or {}, about.get("thing") or {}
    if kind == JOB and (job.get("kind") or "code") not in JOB_KINDS:
        return
    shown = thing or job
    was = {TASK: (thing.get("text") or {}).get("stage"), IDEA: detail.get("was")}.get(kind)
    settle(connection, decision["subject"], decision["decided_at"], decision["actor"], BACK)
    connection.execute("INSERT INTO trash (decision_n, kind, ref, title, repo, was, put_at, state)"
                       " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (decision["n"], kind, decision["subject"], shown.get("title"), shown.get("repo"), was,
                        decision["decided_at"], IN_TRASH))


def settle(connection: sqlite3.Connection, ref: Optional[str], now: float, actor: str, state: str) -> None:
    connection.execute("UPDATE trash SET state = ?, settled_at = ?, settled_by = ? WHERE ref = ? AND state = ?",
                       (state, now, actor, ref, IN_TRASH))


def was_restored(connection: sqlite3.Connection, refs: Iterable[Optional[str]]) -> bool:
    """True when the owner took one of these back out of the Trash."""
    return any(connection.execute("SELECT 1 FROM trash WHERE ref = ? AND state = ?", (ref, RESTORED)).fetchone()
               for ref in refs if ref)


def add_missing(connection: sqlite3.Connection) -> None:
    """Once, for a database from before the Trash: what is still refused goes in it."""
    if connection.execute("SELECT 1 FROM trash LIMIT 1").fetchone():
        return
    for decision in connection.execute("SELECT * FROM decisions ORDER BY n").fetchall():
        follow(connection, decision)


def follow(connection: sqlite3.Connection, decision: sqlite3.Row) -> None:
    """What one decision means for the Trash: something goes in, or what is back comes out."""
    put(connection, decision)
    if decision["choice"] in ("yes", "again") and decision["gate"] in ("start", "run", "plan"):
        settle(connection, decision["subject"], decision["decided_at"], decision["actor"], BACK)


def _text(kind: str, about: Dict[str, Any], most: int) -> Optional[str]:
    thing = (about.get("thing") or {}).get("text") or {}
    if kind == TASK:
        task = about["detail"].get("task") or thing
        parts = [task.get("outcome"), task.get("why")]
    elif kind == PROPOSAL:
        parts = [thing.get("outcome"), thing.get("why")]
    elif kind == IDEA:
        result = thing.get("result") or {}
        parts = list(thing.get("said") or []) + [result.get("summary") or result.get("why")]
    else:
        parts = [(about.get("job") or {}).get("prompt")]
    return "\n\n".join(part for part in parts if isinstance(part, str) and part)[:most] or None


def read(connection: sqlite3.Connection, most: int, text_most: int) -> Dict[str, Any]:
    rows = connection.execute("SELECT t.*, d.about, d.note FROM trash t JOIN decisions d ON d.n = t.decision_n"
                              " WHERE t.state = ? ORDER BY t.put_at DESC, t.n DESC LIMIT ?", (IN_TRASH, most)).fetchall()
    count = connection.execute("SELECT COUNT(*) FROM trash WHERE state = ?", (IN_TRASH,)).fetchone()[0]
    items: List[Dict[str, Any]] = []
    for row in rows:
        about = json.loads(row["about"])
        items.append(dict({key: row[key] for key in ("n", "kind", "ref", "title", "repo", "was", "put_at", "note")},
                          reason=about["detail"].get("reason"), text=_text(row["kind"], about, text_most)))
    return {"items": items, "count": count}
