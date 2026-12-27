"""Model calls (SPEC, The trace): every call triage's classifier and the proposer
make, kept whole and never changed.

The purpose is the caller's role, never the body's, so one holder cannot file calls as another.
A text over the limit is cut and named in `cut`, as a run outcome's text is. A field of
the wrong type is refused: unlike a report, a refused record leaves nothing stuck, and the
caller then treats the call as failed.
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple

from queue_service import validation
from queue_service.errors import ServiceError, bad_field, missing_field
from queue_service.keys import RESEARCHER, TRIAGER

PURPOSE_OF_ROLE = {TRIAGER: "triage", RESEARCHER: "propose"}
PURPOSES = tuple(PURPOSE_OF_ROLE.values())
TEXTS = ("system_prompt", "input", "output", "stderr")
REQUIRED_TEXTS = ("system_prompt", "input", "output")
COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}\Z")
CUT_MARKER = "\n[cut by the service]"
SECONDS_PER_DAY = 24 * 3600

# Listed without the texts; read one whole by its number.
_LIST_COLUMNS = ("n", "recorded_at", "actor", "purpose", "model", "effort", "ok", "reason", "exit_code",
                 "cost_usd", "started_at", "duration_ms", "client_commit", "client_dirty", "cut")
_ALL_COLUMNS = _LIST_COLUMNS + ("system_prompt", "input", "schema", "output", "stderr")


def _cut(text: str, limit: int) -> Tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[: max(0, limit - len(CUT_MARKER))] + CUT_MARKER, True


def check(body: Any, role: str, settings: Dict[str, Any], one_line_max: int) -> Dict[str, Any]:
    """The row to keep, or a 400 naming the field."""
    if not isinstance(body, dict):
        raise ServiceError(400, "bad_json")
    row: Dict[str, Any] = {"purpose": PURPOSE_OF_ROLE[role], "cut": []}
    model = body.get("model")
    if model is None:
        raise missing_field("model")
    if not validation.is_single_line_text(model, 1, one_line_max):
        raise bad_field("model", "must be one line of 1 to {} characters".format(one_line_max))
    row["model"] = model
    for name in ("effort", "reason"):
        value = body.get(name)
        if value is not None and not validation.is_single_line_text(value, 1, settings["reason_max_chars"]):
            raise bad_field(name, "must be one line of 1 to {} characters".format(settings["reason_max_chars"]))
        row[name] = value
    ok = body.get("ok")
    if not isinstance(ok, bool):
        raise bad_field("ok", "must be true or false")
    if not ok and row["reason"] is None:
        raise bad_field("reason", "is required when ok is false")
    row["ok"] = ok
    for name in TEXTS:
        value = body.get(name)
        if value is None and name not in REQUIRED_TEXTS:
            row[name] = None
            continue
        if not isinstance(value, str):
            raise bad_field(name, "must be text")
        row[name], was_cut = _cut(value, settings["text_max_chars"])
        if was_cut:
            row["cut"].append(name)
    schema = body.get("schema")
    if schema is not None and not isinstance(schema, dict):
        raise bad_field("schema", "must be an object or null")
    row["schema"] = schema
    exit_code = body.get("exit_code")
    if exit_code is not None and (isinstance(exit_code, bool) or not isinstance(exit_code, int)):
        raise bad_field("exit_code", "must be an integer or null")
    row["exit_code"] = exit_code
    for name, check_value in (("cost_usd", validation.is_non_negative_number),
                              ("started_at", validation.is_non_negative_number),
                              ("duration_ms", validation.is_non_negative_int)):
        value = body.get(name)
        if value is not None and not check_value(value):
            raise bad_field(name, "must be a non-negative number or null")
        row[name] = value
    commit = body.get("client_commit")
    if commit is not None and not (isinstance(commit, str) and COMMIT_PATTERN.match(commit)):
        raise bad_field("client_commit", "must be 40 hex or null")
    row["client_commit"] = commit
    dirty = body.get("client_dirty")
    if dirty is not None and not isinstance(dirty, bool):
        raise bad_field("client_dirty", "must be true, false or null")
    row["client_dirty"] = dirty
    return row


def insert(connection: sqlite3.Connection, row: Dict[str, Any], actor: str, recorded_at: float) -> int:
    values = dict(row, actor=actor, recorded_at=recorded_at, ok=int(row["ok"]),
                  client_dirty=None if row["client_dirty"] is None else int(row["client_dirty"]),
                  schema=None if row["schema"] is None else json.dumps(row["schema"], sort_keys=True),
                  cut=json.dumps(row["cut"]))
    columns = [c for c in _ALL_COLUMNS if c != "n"]
    cursor = connection.execute(
        "INSERT INTO model_calls ({}) VALUES ({})".format(", ".join(columns), ", ".join("?" for _ in columns)),
        [values[c] for c in columns])
    return int(cursor.lastrowid)


def _as_dict(row: sqlite3.Row, columns: Sequence[str]) -> Dict[str, Any]:
    call = {c: row[c] for c in columns}
    call["ok"] = bool(call["ok"])
    call["client_dirty"] = None if call["client_dirty"] is None else bool(call["client_dirty"])
    call["cut"] = json.loads(call["cut"])
    if "schema" in call and call["schema"] is not None:
        call["schema"] = json.loads(call["schema"])
    return call


def read_list(connection: sqlite3.Connection, since: float, purposes: Optional[List[str]],
              limit: int) -> List[Dict[str, Any]]:
    query = "SELECT {} FROM model_calls WHERE recorded_at >= ?".format(", ".join(_LIST_COLUMNS))
    params: List[Any] = [since]
    if purposes:
        query += " AND purpose IN ({})".format(", ".join("?" for _ in purposes))
        params += purposes
    query += " ORDER BY n DESC LIMIT ?"
    params.append(limit)
    return [_as_dict(row, _LIST_COLUMNS) for row in connection.execute(query, params)]


def read_one(connection: sqlite3.Connection, number: int) -> Optional[Dict[str, Any]]:
    row = connection.execute("SELECT {} FROM model_calls WHERE n = ?".format(", ".join(_ALL_COLUMNS)),
                             (number,)).fetchone()
    return None if row is None else _as_dict(row, _ALL_COLUMNS)
