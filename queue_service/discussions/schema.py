"""The tables of the discussions, and the few reads the platform makes of them (SPEC, The trace; Discussions)."""
from __future__ import annotations

import re

REF_PREFIX = "discussions"
TURN_ID = re.compile(r"dt_[0-9a-f]{12}\Z")
REF = re.compile(REF_PREFIX + r":DS-([1-9][0-9]{0,8})\Z")

SCHEMA = """
CREATE TABLE IF NOT EXISTS discussions_talks (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    about_ref TEXT,
    repo TEXT,
    title TEXT NOT NULL,
    about TEXT NOT NULL,
    about_sha256 TEXT NOT NULL,
    state TEXT NOT NULL,
    opened_by TEXT NOT NULL,
    opened_at REAL NOT NULL,
    changed_at REAL NOT NULL,
    machine TEXT,
    session_id TEXT,
    session_about_sha256 TEXT,
    read_sha TEXT
);
CREATE INDEX IF NOT EXISTS discussions_talks_by_ref ON discussions_talks (about_ref, state);
CREATE TRIGGER IF NOT EXISTS discussions_talks_refuse_delete BEFORE DELETE ON discussions_talks
BEGIN
    SELECT RAISE(ABORT, 'a discussion is kept');
END;
CREATE TABLE IF NOT EXISTS discussions_turns (
    id TEXT PRIMARY KEY,
    talk_n INTEGER NOT NULL REFERENCES discussions_talks(n),
    seq INTEGER NOT NULL,
    question TEXT NOT NULL,
    asked_by TEXT NOT NULL,
    asked_at REAL NOT NULL,
    about_sha256 TEXT NOT NULL,
    state TEXT NOT NULL,
    doing TEXT,
    answer TEXT,
    note TEXT,
    machine TEXT,
    started_at REAL,
    lease_until REAL,
    ended_at REAL,
    session_id TEXT,
    resumed INTEGER,
    read_sha TEXT,
    generator TEXT,
    cost_usd REAL,
    duration_ms REAL,
    transcript_bytes INTEGER,
    transcript_sha256 TEXT,
    UNIQUE (talk_n, seq)
);
CREATE INDEX IF NOT EXISTS discussions_turns_by_state ON discussions_turns (state, asked_at);
CREATE TRIGGER IF NOT EXISTS discussions_turns_refuse_rewrite BEFORE UPDATE ON discussions_turns
WHEN NEW.question <> OLD.question OR (OLD.state NOT IN ('waiting', 'running')
     AND (NEW.state <> OLD.state OR NEW.answer IS NOT OLD.answer OR NEW.note IS NOT OLD.note))
BEGIN
    SELECT RAISE(ABORT, 'what was said is kept as it was');
END;
CREATE TRIGGER IF NOT EXISTS discussions_turns_refuse_delete BEFORE DELETE ON discussions_turns
BEGIN
    SELECT RAISE(ABORT, 'what was said is kept as it was');
END;
CREATE TABLE IF NOT EXISTS discussions_details (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    talk_n INTEGER NOT NULL REFERENCES discussions_talks(n),
    turn_id TEXT,
    author TEXT NOT NULL,
    text TEXT NOT NULL,
    replaces INTEGER,
    state TEXT NOT NULL,
    added_at REAL NOT NULL,
    changed_at REAL NOT NULL,
    job_id TEXT
);
CREATE INDEX IF NOT EXISTS discussions_details_by_talk ON discussions_details (talk_n, n);
-- What the owner read and ticked is what the agent gets, and what was sent stays sent.
CREATE TRIGGER IF NOT EXISTS discussions_details_refuse_rewrite BEFORE UPDATE ON discussions_details
WHEN NEW.text <> OLD.text OR NEW.author <> OLD.author OR NEW.talk_n <> OLD.talk_n OR OLD.state = 'sent'
BEGIN
    SELECT RAISE(ABORT, 'a detail is kept as it was written');
END;
CREATE TRIGGER IF NOT EXISTS discussions_details_refuse_delete BEFORE DELETE ON discussions_details
BEGIN
    SELECT RAISE(ABORT, 'a detail is kept as it was written');
END;
"""


def talk_ref(n: int) -> str:
    return "%s:DS-%d" % (REF_PREFIX, n)


def run_subject(connection, run_id, machine):
    if not TURN_ID.match(run_id):
        return None
    turn = connection.execute("SELECT talk_n FROM discussions_turns WHERE id = ? AND machine = ?",
                              (run_id, machine)).fetchone()
    return None if turn is None else talk_ref(turn["talk_n"])


def describe(connection, ref):
    match = REF.match(ref)
    talk = connection.execute("SELECT * FROM discussions_talks WHERE n = ?", (int(match.group(1)),)).fetchone() \
        if match else None
    if talk is None:
        return None
    cost = connection.execute("SELECT SUM(cost_usd) FROM discussions_turns WHERE talk_n = ?", (talk["n"],)).fetchone()[0]
    return {"kind": "discussion", "title": talk["title"], "state": talk["state"], "at": talk["opened_at"],
            "repo": talk["repo"], "cost_usd": cost}
