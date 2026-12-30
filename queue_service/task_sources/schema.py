"""The tables of the task sources, and how their things are named."""
from __future__ import annotations

import re

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_sources_list (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    named_by TEXT,
    settings TEXT NOT NULL,
    added_by TEXT NOT NULL,
    added_at REAL NOT NULL,
    removed_at REAL,
    last_sync_at REAL,
    last_seen_at REAL,
    every_seconds INTEGER,
    problem TEXT,
    problem_since REAL,
    refused TEXT NOT NULL DEFAULT '[]'
);
CREATE TRIGGER IF NOT EXISTS task_sources_list_refuse_delete BEFORE DELETE ON task_sources_list
BEGIN
    SELECT RAISE(ABORT, 'a source is marked removed, so its id never means another one');
END;
-- `offer` is the source's word (open, withdrawn, closed). What the owner said and what was done are apart from it.
CREATE TABLE IF NOT EXISTS task_sources_tasks (
    source TEXT NOT NULL REFERENCES task_sources_list(id),
    ref TEXT NOT NULL,
    revision TEXT NOT NULL,
    body TEXT NOT NULL,
    offer TEXT NOT NULL,
    first_seen_at REAL NOT NULL,
    offered_at REAL NOT NULL,
    changed_at REAL NOT NULL,
    declined_by TEXT,
    declined_at REAL,
    reason TEXT,
    approved_revision TEXT,
    approved_by TEXT,
    approved_at REAL,
    lapsed_at REAL,
    finished_at REAL,
    problem TEXT,
    problem_at REAL,
    PRIMARY KEY (source, ref)
);
CREATE INDEX IF NOT EXISTS task_sources_tasks_by_offer ON task_sources_tasks (offer, source);
-- Every text that was offered, word for word, so an approval can always be read next to what it was about.
CREATE TABLE IF NOT EXISTS task_sources_versions (
    source TEXT NOT NULL,
    ref TEXT NOT NULL,
    revision TEXT NOT NULL,
    body TEXT NOT NULL,
    seen_at REAL NOT NULL,
    PRIMARY KEY (source, ref, revision)
);
CREATE TRIGGER IF NOT EXISTS task_sources_versions_refuse_update BEFORE UPDATE ON task_sources_versions
BEGIN
    SELECT RAISE(ABORT, 'what a source offered is append-only');
END;
CREATE TRIGGER IF NOT EXISTS task_sources_versions_refuse_delete BEFORE DELETE ON task_sources_versions
BEGIN
    SELECT RAISE(ABORT, 'what a source offered is append-only');
END;
"""

# Who gave a source the name you see. None: nobody yet, so it goes by its id.
BY_OWNER, BY_SOURCE = "owner", "source"
OPEN, WITHDRAWN, CLOSED = "open", "withdrawn", "closed"
DECLINED, FINISHED = "declined", "finished"
NEVER, JUDGE, MAY_START = "never", "judge", "may_start"
TRIAGE = (NEVER, JUDGE, MAY_START)
EVERY_REPO = ["*"]

# The source the service itself keeps: what runs propose once their work is verified. No key may bear its name.
FOLLOW_UPS = "followups"

TASK_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


def full_ref(source, ref):
    return "%s:%s" % (source, ref)


def span(source):
    """(first, after last): every ref of this source sorts between the two. ';' comes right after ':'."""
    return source + ":", source + ";"
