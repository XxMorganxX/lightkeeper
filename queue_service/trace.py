"""The append-only trace (SPEC, The trace): writing and reading events.

Callers pass the connection of the transaction that holds the state change, so an event is
never written without its change, or a change without its event.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any, Dict, List, Optional

SERVICE_EVENT_ID_PREFIX = "sv_"


def new_service_event_id() -> str:
    return SERVICE_EVENT_ID_PREFIX + uuid.uuid4().hex


def append_event(connection: sqlite3.Connection, *, event_id: str, ts: float, received_at: float,
                 job_id: Optional[str], actor: str, actor_role: str, machine: Optional[str],
                 attempt: Optional[int], round_number: Optional[int], kind: str, summary: str,
                 detail: Dict[str, Any], subject: Optional[str] = None) -> int:
    # What it is about: the ref of anything, or the job when there is one.
    subject = subject or job_id
    cursor = connection.execute(
        "INSERT INTO events (id, ts, received_at, job_id, actor, actor_role, machine, attempt, round,"
        " kind, summary, detail, subject) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (event_id, ts, received_at, job_id, actor, actor_role, machine, attempt, round_number, kind,
         summary, json.dumps(detail, sort_keys=True, allow_nan=False), subject),
    )
    return int(cursor.lastrowid)


def encoded_size(value: Any) -> int:
    """Bytes the value takes in the events table (json.dumps escapes to ASCII)."""
    return len(json.dumps(value, sort_keys=True).encode("utf-8"))


def _cut_to_encoded_size(text: str, max_bytes: int) -> str:
    """The longest prefix of `text` whose JSON encoding fits in `max_bytes`."""
    length = len(text)
    while length > 0:
        size = encoded_size(text[:length])
        if size <= max_bytes:
            return text[:length]
        length = min(length - 1, length * max_bytes // size)
    return ""


def fit_detail(detail: Dict[str, Any], max_bytes: int) -> Dict[str, Any]:
    """An oversized worker detail is kept, not refused (the service refuses only for kind and
    claim). Each key stays; long values are cut to a share of the budget. The result always
    fits and says that it was cut and how large the original was."""
    size = encoded_size(detail)
    if size <= max_bytes:
        return detail
    marker = {"detail_truncated": True, "detail_bytes": size}
    budget = max_bytes - encoded_size(marker) - 2
    share = budget // max(len(detail), 1) - 8
    if share > 16:
        shrunk: Dict[str, Any] = {}
        for key in sorted(detail):
            value = detail[key]
            if encoded_size(key) + encoded_size(value) > share:
                text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
                value = _cut_to_encoded_size(text, max(share - encoded_size(key), 0))
            shrunk[key] = value
        shrunk.update(marker)
        if encoded_size(shrunk) <= max_bytes:
            return shrunk
    # Too many keys, or keys too long, to keep each one: keep the head of the encoded detail.
    head = _cut_to_encoded_size(json.dumps(detail, sort_keys=True), budget - encoded_size({"detail_head": ""}))
    return dict(marker, detail_head=head)


def event_id_exists(connection: sqlite3.Connection, event_id: str) -> bool:
    return connection.execute("SELECT 1 FROM events WHERE id = ?", (event_id,)).fetchone() is not None


def _constant_as_text(name: str) -> str:
    # A row written before NaN and Infinity were refused at the boundary: serve the value as the
    # text "NaN" / "Infinity", so one old row can never make a page of the trace invalid JSON.
    return name


def event_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "seq": row["seq"],
        "id": row["id"],
        "ts": row["ts"],
        "received_at": row["received_at"],
        "job_id": row["job_id"],
        "subject": row["subject"] or row["job_id"],
        "actor": row["actor"],
        "actor_role": row["actor_role"],
        "machine": row["machine"],
        "attempt": row["attempt"],
        "round": row["round"],
        "kind": row["kind"],
        "summary": row["summary"],
        "detail": json.loads(row["detail"], parse_constant=_constant_as_text),
    }


def read_events(connection: sqlite3.Connection, after: int, job_id: Optional[str], limit: int,
                subject: Optional[str] = None) -> List[Dict[str, Any]]:
    if subject is not None:
        rows = connection.execute("SELECT * FROM events WHERE seq > ? AND subject = ? ORDER BY seq LIMIT ?",
                                  (after, subject, limit))
    elif job_id is None:
        rows = connection.execute("SELECT * FROM events WHERE seq > ? ORDER BY seq LIMIT ?", (after, limit))
    else:
        rows = connection.execute("SELECT * FROM events WHERE seq > ? AND job_id = ? ORDER BY seq LIMIT ?",
                                  (after, job_id, limit))
    return [event_to_dict(row) for row in rows]
