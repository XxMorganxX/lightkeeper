"""The tables of scouts (SPEC, Scouts) and films (SPEC, Films). Apart from scouts.py so the store can make
them with the rest, and the trace can tell whose a scout run is."""
from __future__ import annotations

import re

RUN_ID = re.compile(r"sr_[0-9a-f]{12}\Z")
MODULE_ID = "scouts"  # the part of a job's task_ref before the colon


def busy_machines(connection, now):
    """The machines with a scout run under way. One whose lease ran out is over: it fails at
    the next scout claim, and must not keep its machine from jobs until then."""
    return {row["machine"] for row in connection.execute(
        "SELECT machine FROM scout_runs WHERE status = 'running' AND lease_until >= ?", (now,))}

SCHEMA = """
CREATE TABLE IF NOT EXISTS scouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    machine TEXT NOT NULL,
    enabled INTEGER NOT NULL,
    definition TEXT NOT NULL,
    added_by TEXT NOT NULL,
    added_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    removed_at REAL
);
CREATE TABLE IF NOT EXISTS scout_runs (
    id TEXT PRIMARY KEY,
    agent_id INTEGER NOT NULL REFERENCES scouts(id),
    machine TEXT NOT NULL,
    definition TEXT NOT NULL,
    started_by TEXT NOT NULL,
    status TEXT NOT NULL,
    requested_at REAL NOT NULL,
    started_at REAL,
    ended_at REAL,
    lease_until REAL,
    survey TEXT,
    note TEXT,
    cause TEXT,
    intentions TEXT,
    project TEXT
);
CREATE TABLE IF NOT EXISTS scout_projects (
    key TEXT PRIMARY KEY,
    seen TEXT NOT NULL,
    listed INTEGER,
    kind TEXT,
    level TEXT,
    intentions TEXT,
    placed_at REAL,
    updated_by TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS scout_found (
    machine TEXT PRIMARY KEY,
    body TEXT NOT NULL,
    seen_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS scout_heads (
    repo TEXT NOT NULL,
    machine TEXT NOT NULL,
    sha TEXT NOT NULL,
    changed_at REAL,
    PRIMARY KEY (repo, machine)
);
CREATE TABLE IF NOT EXISTS scout_signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo TEXT NOT NULL,
    kind TEXT NOT NULL,
    note TEXT NOT NULL,
    sender TEXT NOT NULL,
    at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS scout_runs_by_agent ON scout_runs (agent_id, requested_at);
CREATE TABLE IF NOT EXISTS scout_sessions (
    run_id TEXT NOT NULL REFERENCES scout_runs(id),
    n INTEGER NOT NULL,
    body TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    result TEXT NOT NULL,
    stored_at REAL NOT NULL,
    PRIMARY KEY (run_id, n)
);
CREATE TABLE IF NOT EXISTS scout_transcripts (
    run_id TEXT NOT NULL REFERENCES scout_runs(id),
    n INTEGER NOT NULL,
    bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    stored_at REAL NOT NULL,
    PRIMARY KEY (run_id, n)
);
CREATE TABLE IF NOT EXISTS scout_tasks (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id INTEGER NOT NULL REFERENCES scouts(id),
    run_id TEXT NOT NULL REFERENCES scout_runs(id),
    project TEXT NOT NULL,
    repo TEXT,
    sha TEXT,
    title_key TEXT NOT NULL,
    body TEXT NOT NULL,
    state TEXT NOT NULL,
    created_at REAL NOT NULL,
    decided_by TEXT,
    decided_at REAL,
    job_id TEXT
);
""" + "".join("""
CREATE TRIGGER IF NOT EXISTS {table}_refuse_{verb} BEFORE {verb} ON {table}
BEGIN
    SELECT RAISE(ABORT, 'scout run records are append-only');
END;
""".format(table=table, verb=verb) for table in ("scout_sessions", "scout_transcripts")
    for verb in ("UPDATE", "DELETE"))

FILM_SCHEMA = """
CREATE TABLE IF NOT EXISTS film_videos (
    subject_kind TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    machine TEXT NOT NULL,
    stored_at REAL NOT NULL,
    PRIMARY KEY (subject_kind, subject_id)
);
CREATE TABLE IF NOT EXISTS films (
    subject_kind TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    subject_sha256 TEXT NOT NULL,
    outcome TEXT NOT NULL,
    body TEXT NOT NULL,
    stored_at REAL NOT NULL,
    PRIMARY KEY (subject_kind, subject_id)
);
""" + "".join("""
CREATE TRIGGER IF NOT EXISTS {table}_refuse_{verb} BEFORE {verb} ON {table}
BEGIN
    SELECT RAISE(ABORT, 'films are append-only');
END;
""".format(table=table, verb=verb) for table in ("film_videos", "films") for verb in ("UPDATE", "DELETE"))
