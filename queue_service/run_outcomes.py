"""Run outcomes (SPEC, The trace): what each run came to.

One row per job, attempt and round, written in the report's transaction and never changed.
The worker sends facts (what the run said last, the key of a failure, the run's own structured
answer); the status is read from them here, so a run's account of itself can never make a
failed run look finished.

Nothing a worker sends in `run` can refuse a report: a field that cannot be taken is dropped and
named in `problems`. A refused report would leave the job `running` with nothing to move
it, which is worse than a missing field.

The window is also written to a file for other software: the same body a read answers,
whole each time, so a write that was missed is healed by the next.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from lightkeeper.common import key_file

COMPLETED = "completed"
FAILED = "failed"
PAUSED = "paused"
BLOCKED = "blocked"
STATUSES = (COMPLETED, FAILED, PAUSED, BLOCKED)

REPORTED_FAILED = "failed"
RESPONSE_SOURCES = ("answer", "result", "transcript")
# What a coding run may say of itself. Only `blocked` changes a status.
SELF_REPORT_STATUSES = ("done", "partial", "blocked")
SELF_REPORT_BLOCKED = "blocked"
SELF_REPORT_LISTS = ("blockers", "follow_ups")
FAILURE_MODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]*\Z")

SECONDS_PER_DAY = 24 * 3600
TEMPORARY_PREFIX = "."
TEMPORARY_SUFFIX = ".tmp"

_COLUMNS = ("job_id", "attempt", "round", "recorded_at", "machine", "session_id", "status", "outcome",
            "job_status", "failure_mode", "note", "final_response", "final_response_source",
            "final_response_cut", "self_report", "head_sha", "cost_usd", "duration_ms", "problems")
_JOB_COLUMNS = ("kind", "repo", "title", "task_ref", "ticket_refs")


def status_of(outcome: str, failure_mode: Optional[str], self_report: Optional[Mapping[str, Any]],
              lists: Mapping[str, Any]) -> str:
    """`lists` holds `paused_failure_modes` and `blocked_failure_modes`."""
    if outcome == REPORTED_FAILED:
        if failure_mode in lists["paused_failure_modes"]:
            return PAUSED
        if failure_mode in lists["blocked_failure_modes"]:
            return BLOCKED
        return FAILED
    if self_report is not None and self_report.get("status") == SELF_REPORT_BLOCKED:
        return BLOCKED
    return COMPLETED


def _clean_self_report(value: Any, limits: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The four fields, cut to size, or None when it does not say how the run stands."""
    if not isinstance(value, dict) or value.get("status") not in SELF_REPORT_STATUSES:
        return None
    summary = value.get("summary")
    cleaned: Dict[str, Any] = {
        "status": value["status"],
        "summary": summary[: limits["self_report_summary_max"]] if isinstance(summary, str) else "",
    }
    for name in SELF_REPORT_LISTS:
        items = value.get(name)
        texts = [item for item in items if isinstance(item, str)] if isinstance(items, list) else []
        cleaned[name] = [item[: limits["self_report_item_max"]] for item in texts[: limits["self_report_items_max"]]]
    return cleaned


def clean_run(run: Any, limits: Mapping[str, Any]) -> Dict[str, Any]:
    """What the service keeps of a report's `run` object, and the names of what it dropped."""
    cleaned: Dict[str, Any] = {"failure_mode": None, "final_response": None, "final_response_source": None,
                               "final_response_cut": False, "self_report": None, "problems": []}
    if run is None:
        return cleaned
    if not isinstance(run, dict):
        cleaned["problems"].append("run")
        return cleaned
    problems: List[str] = cleaned["problems"]

    failure_mode = run.get("failure_mode")
    if failure_mode is not None:
        if (isinstance(failure_mode, str) and len(failure_mode) <= limits["failure_mode_max"]
                and FAILURE_MODE_PATTERN.match(failure_mode)):
            cleaned["failure_mode"] = failure_mode
        else:
            problems.append("failure_mode")

    response = run.get("final_response")
    if response is not None:
        if isinstance(response, str):
            maximum = limits["final_response_max"]
            cleaned["final_response"] = response[:maximum] or None
            cleaned["final_response_cut"] = len(response) > maximum
        else:
            problems.append("final_response")

    source = run.get("final_response_source")
    if source is not None:
        if source in RESPONSE_SOURCES:
            cleaned["final_response_source"] = source
        else:
            problems.append("final_response_source")

    self_report = run.get("self_report")
    if self_report is not None:
        cleaned["self_report"] = _clean_self_report(self_report, limits)
        if cleaned["self_report"] is None:
            problems.append("self_report")
    return cleaned


def insert(connection: sqlite3.Connection, job: sqlite3.Row, *, recorded_at: float, machine: Optional[str],
           status: str, outcome: str, note: Optional[str], cleaned: Mapping[str, Any], head_sha: Optional[str],
           cost_usd: Any, duration_ms: Any) -> None:
    """`job` is the row after the report changed it: its status is what the run left behind."""
    values = {
        "job_id": job["id"], "attempt": job["attempt"], "round": job["round"], "recorded_at": recorded_at,
        "machine": machine, "session_id": job["session_id"], "status": status, "outcome": outcome,
        "job_status": job["status"], "failure_mode": cleaned["failure_mode"], "note": note,
        "final_response": cleaned["final_response"], "final_response_source": cleaned["final_response_source"],
        "final_response_cut": 1 if cleaned["final_response_cut"] else 0,
        "self_report": json.dumps(cleaned["self_report"]) if cleaned["self_report"] is not None else None,
        "head_sha": head_sha, "cost_usd": cost_usd, "duration_ms": duration_ms,
        "problems": json.dumps(list(cleaned["problems"])),
    }
    connection.execute(
        "INSERT INTO run_outcomes ({}) VALUES ({})".format(", ".join(_COLUMNS), ", ".join("?" for _ in _COLUMNS)),
        [values[column] for column in _COLUMNS])


def _outcome_dict(row: sqlite3.Row) -> Dict[str, Any]:
    outcome = {column: row[column] for column in _COLUMNS + _JOB_COLUMNS}
    # What became of exactly this commit. Both stay null until it was accepted and has left its machine.
    delivered = json.loads(row["delivered"]) if row["delivered"] else {}
    outcome.update(how=delivered.get("how"), pr_url=delivered.get("pr_url"))
    outcome["kind"] = outcome["kind"] or "code"  # a job from before research
    outcome["final_response_cut"] = bool(outcome["final_response_cut"])
    for column in ("self_report", "ticket_refs"):
        outcome[column] = json.loads(outcome[column]) if outcome[column] is not None else None
    outcome["problems"] = json.loads(outcome["problems"])
    return outcome


def read_window(connection: sqlite3.Connection, *, since: float, statuses: Optional[Sequence[str]],
                job_id: Optional[str], read_max: int, unnamed_mode: str
                ) -> Tuple[List[Dict[str, Any]], Dict[str, int], List[Dict[str, Any]], bool]:
    """(outcomes newest first, counts by status, failure modes most frequent first, truncated).
    The counts and the failure modes cover everything asked for, not only what `read_max` let through."""
    where, values = ["o.recorded_at >= ?"], [since]  # type: Tuple[List[str], List[Any]]
    if statuses:
        where.append("o.status IN ({})".format(", ".join("?" for _ in statuses)))
        values.extend(statuses)
    if job_id is not None:
        where.append("o.job_id = ?")
        values.append(job_id)
    condition = " AND ".join(where)

    rows = connection.execute(
        "SELECT o.*, j.kind, j.repo, j.title, j.task_ref, j.ticket_refs,"
        " (SELECT e.detail FROM events e WHERE e.job_id = o.job_id AND e.kind = 'job.delivered'"
        "  AND json_extract(e.detail, '$.head_sha') = o.head_sha ORDER BY e.seq DESC LIMIT 1) AS delivered FROM run_outcomes o"
        " JOIN jobs j ON j.id = o.job_id WHERE " + condition +
        " ORDER BY o.recorded_at DESC, o.rowid DESC LIMIT ?", values + [read_max + 1]).fetchall()
    truncated = len(rows) > read_max

    counts = {status: 0 for status in STATUSES}
    for row in connection.execute(
            "SELECT o.status, COUNT(*) AS count FROM run_outcomes o WHERE " + condition + " GROUP BY o.status", values):
        counts[row["status"]] = row["count"]

    modes = connection.execute(
        "SELECT COALESCE(o.failure_mode, ?) AS mode, o.status, COUNT(*) AS count, MAX(o.recorded_at) AS last_at"
        " FROM run_outcomes o WHERE " + condition + " AND o.status != ?"
        " GROUP BY mode, o.status ORDER BY count DESC, mode ASC, o.status ASC",
        [unnamed_mode] + values + [COMPLETED]).fetchall()
    failure_modes = [{"mode": row["mode"], "status": row["status"], "count": row["count"], "last_at": row["last_at"]}
                     for row in modes]
    return [_outcome_dict(row) for row in rows[:read_max]], counts, failure_modes, truncated


# --- the file for other software -------------------------------------------------------


def export_path(config: Mapping[str, Any], environ: Mapping[str, str]) -> Optional[str]:
    """Where the window is written, from the environment. None (unset or empty) means no file."""
    given = environ.get(config["run_outcomes"]["export_path_env"]) or ""
    if not given:
        return None
    expanded = os.path.expanduser(given)
    if not os.path.isabs(expanded):
        raise ValueError("{} must be an absolute path, not {!r}".format(config["run_outcomes"]["export_path_env"], given))
    return os.path.normpath(expanded)


def _redacted(value: Any, replacement: str) -> Any:
    if isinstance(value, str):
        return key_file.hide_keys(value, replacement)
    if isinstance(value, list):
        return [_redacted(item, replacement) for item in value]
    if isinstance(value, dict):
        return {key: _redacted(item, replacement) for key, item in value.items()}
    return value


def export_body(body: Mapping[str, Any], config: Mapping[str, Any]) -> Dict[str, Any]:
    """The read's body as the file carries it: under its contract, with no Lightkeeper key in any
    text (a run cannot read one; this is the backstop the UI's server gives a page) and each final
    response at the file's own, shorter limit."""
    settings = config["run_outcomes"]
    exported = _redacted(dict(body), settings["redacted"])
    maximum = settings["export_final_response_max"]
    for outcome in exported["outcomes"]:
        response = outcome["final_response"]
        if response is not None and len(response) > maximum:
            outcome["final_response"] = response[:maximum]
            outcome["final_response_cut"] = True
    return dict({"contract": settings["export_contract"]}, **exported)


def write_export(path: str, body: Mapping[str, Any]) -> None:
    """Temp file then rename, so a reader never sees half a file. The folder is made private when
    this makes it; a folder that is already there keeps its mode."""
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    temporary = os.path.join(folder, TEMPORARY_PREFIX + os.path.basename(path) + TEMPORARY_SUFFIX)
    descriptor = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(body, handle)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise
