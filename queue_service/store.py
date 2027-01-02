"""SQLite storage: the schema, file permissions and transactions.

Every state change and the trace event that describes it are written in one transaction,
started with BEGIN IMMEDIATE so two writers never interleave. The events table is append-only
at the SQLite level: triggers raise on UPDATE and DELETE, so not even a bug in this service can
rewrite the trace.
"""
from __future__ import annotations

import contextlib
import os
import secrets
import sqlite3
import time
from typing import Any, Dict, Iterator

from . import decisions, links, modules, places, trash, preflight, final_reports, execution_graph, review_gate, plan_outcomes, background, results
from queue_service import merge_watch, task_checks
from queue_service.scout_schema import FILM_SCHEMA, SCHEMA as SCOUT_SCHEMA

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    prompt TEXT NOT NULL,
    repo TEXT NOT NULL,
    base_branch TEXT,
    pin_machine TEXT,
    task_ref TEXT,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    machine TEXT,
    lease_until REAL,
    attempt INTEGER NOT NULL,
    round INTEGER NOT NULL,
    branch TEXT,
    session_id TEXT,
    pr_url TEXT,
    head_sha TEXT,
    base_sha TEXT,
    delivered_sha TEXT,
    how TEXT,
    change TEXT,
    finishes TEXT,
    head_repo TEXT,
    feedback TEXT,
    note TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    released_at REAL,
    started_at REAL,
    kind TEXT,
    ticket_refs TEXT,
    context_refs TEXT,
    prerequisite_refs TEXT,
    note_paths TEXT,
    watch_id INTEGER,
    input_key TEXT,
    parent_job TEXT,
    block INTEGER,
    targets TEXT,
    fix_job TEXT,
    graph_version INTEGER,
    source_keys TEXT,
    graph_started REAL,
    required_checks TEXT,
    preflight TEXT,
    premise TEXT,
    recovery TEXT,
    origin TEXT,
    manual_release INTEGER,
    refresh TEXT
);
CREATE INDEX IF NOT EXISTS jobs_by_status ON jobs (status, created_at);

CREATE TABLE IF NOT EXISTS claims (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    machine TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    round INTEGER NOT NULL,
    claimed_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS claims_by_job_machine ON claims (job_id, machine);

-- Which machine ran which session in each attempt, written when the attempt starts. A requeue
-- clears the job's machine and session; this keeps who may upload the abandoned attempt's
-- transcript, and under which attempt it is stored (SPEC, The API).
CREATE TABLE IF NOT EXISTS sessions (
    job_id TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    machine TEXT NOT NULL,
    session_id TEXT NOT NULL,
    started_at REAL,
    PRIMARY KEY (job_id, attempt)
);
CREATE INDEX IF NOT EXISTS sessions_by_job_session ON sessions (job_id, session_id);

CREATE TABLE IF NOT EXISTS workers (
    machine TEXT PRIMARY KEY,
    last_seen REAL NOT NULL,
    repos TEXT NOT NULL,
    about TEXT,
    about_at REAL,
    sessions_at_once INTEGER NOT NULL DEFAULT 1,
    has_room INTEGER NOT NULL DEFAULT 1,
    state TEXT NOT NULL DEFAULT 'blocked',
    reason TEXT,
    waiting_for TEXT,
    settings_digest TEXT,
    deliveries TEXT NOT NULL DEFAULT '{}'
);

-- API keys (SPEC, API keys). Never the key itself: its SHA-256, in the second table.
CREATE TABLE IF NOT EXISTS api_keys (
    name TEXT PRIMARY KEY,
    role TEXT NOT NULL,
    machine TEXT,
    source TEXT,
    can TEXT NOT NULL DEFAULT '[]',
    repos TEXT,
    tasks_per_day INTEGER,
    note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    created_by TEXT NOT NULL,
    expires_at REAL,
    last_used_at REAL,
    revoked_at REAL,
    revoked_by TEXT,
    CHECK (role != 'worker' OR machine IS NOT NULL),
    CHECK ((role = 'source') = (source IS NOT NULL))
);

-- Apart from the keys, so that a key that was replaced is still known when somebody uses it.
CREATE TABLE IF NOT EXISTS api_key_secrets (
    sha256 TEXT PRIMARY KEY,
    name TEXT NOT NULL REFERENCES api_keys (name),
    made_at REAL NOT NULL,
    ends_at REAL
);
CREATE INDEX IF NOT EXISTS api_key_secrets_by_name ON api_key_secrets (name);

CREATE TRIGGER IF NOT EXISTS api_keys_refuse_delete BEFORE DELETE ON api_keys
BEGIN
    SELECT RAISE(ABORT, 'a key is revoked, never deleted');
END;
CREATE TRIGGER IF NOT EXISTS api_keys_refuse_update
BEFORE UPDATE OF name, role, machine, source, can, repos, tasks_per_day, expires_at, note, created_at, created_by ON api_keys
BEGIN
    SELECT RAISE(ABORT, 'what a key may do never changes');
END;
CREATE TRIGGER IF NOT EXISTS api_keys_refuse_return BEFORE UPDATE OF revoked_at ON api_keys WHEN OLD.revoked_at IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'a revoked key stays revoked');
END;

CREATE TABLE IF NOT EXISTS transcripts (
    job_id TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    round INTEGER NOT NULL,
    session_id TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    stored_at REAL NOT NULL,
    PRIMARY KEY (job_id, attempt, round)
);

-- Research reports (SPEC, Research, plans and checks): one per job and attempt, never changed.
CREATE TABLE IF NOT EXISTS research_reports (
    job_id TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    body TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    stored_at REAL NOT NULL,
    PRIMARY KEY (job_id, attempt)
);

CREATE TRIGGER IF NOT EXISTS research_reports_refuse_update BEFORE UPDATE ON research_reports
BEGIN
    SELECT RAISE(ABORT, 'research reports are append-only');
END;

CREATE TRIGGER IF NOT EXISTS research_reports_refuse_delete BEFORE DELETE ON research_reports
BEGIN
    SELECT RAISE(ABORT, 'research reports are append-only');
END;

-- Plan check reports (SPEC, Research, plans and checks): one per check job and attempt, never changed. The
-- verdict is the service's reading of the body, stored beside it.
CREATE TABLE IF NOT EXISTS check_reports (
    job_id TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    body TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    verdict TEXT NOT NULL,
    stored_at REAL NOT NULL,
    PRIMARY KEY (job_id, attempt)
);

CREATE TRIGGER IF NOT EXISTS check_reports_refuse_update BEFORE UPDATE ON check_reports
BEGIN
    SELECT RAISE(ABORT, 'check reports are append-only');
END;

CREATE TRIGGER IF NOT EXISTS check_reports_refuse_delete BEFORE DELETE ON check_reports
BEGIN
    SELECT RAISE(ABORT, 'check reports are append-only');
END;

-- The repos and topics the owner asked to keep researched. A removed watch keeps its row.
CREATE TABLE IF NOT EXISTS research_watches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo TEXT NOT NULL,
    topic TEXT NOT NULL,
    added_by TEXT NOT NULL,
    added_at REAL NOT NULL,
    removed_by TEXT,
    removed_at REAL
);

-- Run outcomes (SPEC, The trace): what each run came to, one per job, attempt and round,
-- written with the report and never changed.
CREATE TABLE IF NOT EXISTS run_outcomes (
    job_id TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    round INTEGER NOT NULL,
    recorded_at REAL NOT NULL,
    machine TEXT,
    session_id TEXT,
    status TEXT NOT NULL,
    outcome TEXT NOT NULL,
    job_status TEXT NOT NULL,
    failure_mode TEXT,
    note TEXT,
    final_response TEXT,
    final_response_source TEXT,
    final_response_cut INTEGER NOT NULL,
    self_report TEXT,
    head_sha TEXT,
    cost_usd REAL,
    duration_ms INTEGER,
    problems TEXT NOT NULL,
    PRIMARY KEY (job_id, attempt, round)
);
CREATE INDEX IF NOT EXISTS run_outcomes_by_time ON run_outcomes (recorded_at);

CREATE TRIGGER IF NOT EXISTS run_outcomes_refuse_update BEFORE UPDATE ON run_outcomes
BEGIN
    SELECT RAISE(ABORT, 'run outcomes are append-only');
END;

CREATE TRIGGER IF NOT EXISTS run_outcomes_refuse_delete BEFORE DELETE ON run_outcomes
BEGIN
    SELECT RAISE(ABORT, 'run outcomes are append-only');
END;

-- Model calls: every call triage and the proposer make, whole, never changed.
CREATE TABLE IF NOT EXISTS model_calls (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at REAL NOT NULL,
    actor TEXT NOT NULL,
    purpose TEXT NOT NULL,
    model TEXT NOT NULL,
    effort TEXT,
    ok INTEGER NOT NULL,
    reason TEXT,
    exit_code INTEGER,
    cost_usd REAL,
    started_at REAL,
    duration_ms INTEGER,
    client_commit TEXT,
    client_dirty INTEGER,
    cut TEXT NOT NULL,
    system_prompt TEXT NOT NULL,
    input TEXT NOT NULL,
    schema TEXT,
    output TEXT NOT NULL,
    stderr TEXT
);
CREATE INDEX IF NOT EXISTS model_calls_by_time ON model_calls (recorded_at);

CREATE TRIGGER IF NOT EXISTS model_calls_refuse_update BEFORE UPDATE ON model_calls
BEGIN
    SELECT RAISE(ABORT, 'model calls are append-only');
END;

CREATE TRIGGER IF NOT EXISTS model_calls_refuse_delete BEFORE DELETE ON model_calls
BEGIN
    SELECT RAISE(ABORT, 'model calls are append-only');
END;

-- One row, made with the database. Other software keeps the number of the last event it read, which means nothing in
-- another database; by this it can tell that it talks to another one.
CREATE TABLE IF NOT EXISTS installation (id TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    ts REAL NOT NULL,
    received_at REAL NOT NULL,
    job_id TEXT,
    actor TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    machine TEXT,
    attempt INTEGER,
    round INTEGER,
    kind TEXT NOT NULL,
    summary TEXT NOT NULL,
    detail TEXT NOT NULL,
    subject TEXT
);
CREATE INDEX IF NOT EXISTS events_by_job ON events (job_id, seq);

CREATE TRIGGER IF NOT EXISTS events_refuse_update BEFORE UPDATE ON events
BEGIN
    SELECT RAISE(ABORT, 'events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS events_refuse_delete BEFORE DELETE ON events
BEGIN
    SELECT RAISE(ABORT, 'events are append-only');
END;
"""

PRIVATE_DIR_MODE = 0o700
PRIVATE_FILE_MODE = 0o600


def make_private_dir(path: str) -> None:
    os.makedirs(path, mode=PRIVATE_DIR_MODE, exist_ok=True)
    # makedirs honours the umask; set the mode explicitly so it is exactly 0700.
    os.chmod(path, PRIVATE_DIR_MODE)


# Columns that came after a database may have been made. Tables and indexes are made when missing; a column is not.
ADDED_COLUMNS = (("jobs", "manual_release", "INTEGER"), ("jobs", "refresh", "TEXT"))


def _add_missing_columns(connection: sqlite3.Connection) -> None:
    for table, column, kind in ADDED_COLUMNS:
        if column not in [row["name"] for row in connection.execute("PRAGMA table_info(%s)" % table)]:
            connection.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, kind))


class Store:
    def __init__(self, state_dir: str, config: Dict[str, Any]) -> None:
        self.state_dir = state_dir
        self.config = config
        self.database_path = os.path.join(state_dir, config["database_file"])
        make_private_dir(state_dir)
        self._create_database_file()
        connection = self.connect()
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(SCHEMA + preflight.SCHEMA + final_reports.SCHEMA + execution_graph.SCHEMA + review_gate.SCHEMA + plan_outcomes.SCHEMA + task_checks.SCHEMA + merge_watch.SCHEMA)
            connection.executescript(SCOUT_SCHEMA + FILM_SCHEMA + links.SCHEMA + places.SCHEMA + decisions.SCHEMA + trash.SCHEMA + background.SCHEMA + results.SCHEMA)
            for module in modules.installed():
                connection.executescript(module.schema)
            _add_missing_columns(connection)
            # The runs of a plan are looked for by their plan.
            connection.execute("CREATE INDEX IF NOT EXISTS jobs_by_plan ON jobs (parent_job, kind, block)"
                               " WHERE parent_job IS NOT NULL")
            connection.execute("CREATE INDEX IF NOT EXISTS events_by_subject ON events (subject, seq)")
            # The bell reads a few kinds out of the whole trace.
            connection.execute("CREATE INDEX IF NOT EXISTS events_by_kind ON events (kind, seq)")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("INSERT INTO installation (id) SELECT ? WHERE NOT EXISTS (SELECT 1 FROM installation)",
                               ("in_" + secrets.token_hex(8),))
            self.installation: str = connection.execute("SELECT id FROM installation").fetchone()["id"]
            links.add_missing(connection)
            decisions.add_missing(connection, modules.installed(), time.time())
            trash.add_missing(connection)
            connection.execute("COMMIT")
            # A database made before the sessions table: record the attempts still on the job row.
            connection.execute(
                "INSERT OR IGNORE INTO sessions (job_id, attempt, machine, session_id, started_at)"
                " SELECT id, attempt, machine, session_id, started_at FROM jobs"
                " WHERE session_id IS NOT NULL AND machine IS NOT NULL")
        finally:
            connection.close()

    def _create_database_file(self) -> None:
        # Create the file 0600 before SQLite opens it; SQLite gives the -wal and -shm files
        # the same mode as the database.
        descriptor = os.open(self.database_path, os.O_RDWR | os.O_CREAT, PRIVATE_FILE_MODE)
        os.close(descriptor)
        os.chmod(self.database_path, PRIVATE_FILE_MODE)

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.database_path,
            timeout=self.config["sqlite_busy_timeout_ms"] / 1000.0,
            isolation_level=None,  # autocommit; transactions are explicit BEGIN IMMEDIATE
            check_same_thread=False,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = {}".format(int(self.config["sqlite_busy_timeout_ms"])))
        connection.execute("PRAGMA synchronous = {}".format(self.config["sqlite_synchronous"]))
        return connection

    @contextlib.contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
            except BaseException:
                connection.execute("ROLLBACK")
                raise
            connection.execute("COMMIT")
        finally:
            connection.close()

    @contextlib.contextmanager
    def reading(self) -> Iterator[sqlite3.Connection]:
        """A short-lived connection for reads. Holds no write lock."""
        connection = self.connect()
        try:
            yield connection
        finally:
            connection.close()
