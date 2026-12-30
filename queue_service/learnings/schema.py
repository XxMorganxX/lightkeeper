"""The tables of the learnings, and the few reads the platform makes of them (SPEC, The trace; Learnings)."""
from __future__ import annotations

import re

REF_PREFIX = "learnings"
REF = re.compile(REF_PREFIX + r":LN-([1-9][0-9]{0,8})\Z")

SCHEMA = """
CREATE TABLE IF NOT EXISTS learnings_items (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    -- The same words for the same place are one learning, however many sessions propose it.
    sha256 TEXT NOT NULL UNIQUE,
    learning TEXT NOT NULL,
    applies_to TEXT NOT NULL,
    belongs_in TEXT NOT NULL,
    repo TEXT,
    state TEXT NOT NULL,
    first_at REAL NOT NULL,
    last_at REAL NOT NULL,
    decided_by TEXT,
    decided_at REAL
);
CREATE INDEX IF NOT EXISTS learnings_items_by_state ON learnings_items (state, last_at);
CREATE TRIGGER IF NOT EXISTS learnings_items_refuse_rewrite
BEFORE UPDATE OF n, sha256, learning, applies_to, belongs_in, repo, first_at ON learnings_items
BEGIN
    SELECT RAISE(ABORT, 'a learning is kept as it was proposed');
END;
CREATE TRIGGER IF NOT EXISTS learnings_items_refuse_delete BEFORE DELETE ON learnings_items
BEGIN
    SELECT RAISE(ABORT, 'a learning is kept as it was proposed');
END;
-- Where the owner said it holds. Until then it holds where `applies_to` suggests. The trace keeps each change.
CREATE TABLE IF NOT EXISTS learnings_scopes (
    item_n INTEGER PRIMARY KEY REFERENCES learnings_items(n),
    scope TEXT NOT NULL,
    kind TEXT,
    step TEXT,
    decided_by TEXT NOT NULL,
    decided_at REAL NOT NULL
);
-- The jobs the owner made from one, to write it into its repository's instructions. A job names it back in task_ref.
CREATE TABLE IF NOT EXISTS learnings_tasks (
    job_id TEXT PRIMARY KEY,
    item_n INTEGER NOT NULL REFERENCES learnings_items(n),
    made_by TEXT NOT NULL,
    made_at REAL NOT NULL
);
-- A pass that looked for learnings that go together. `upto` is the newest number it was given.
CREATE TABLE IF NOT EXISTS learnings_passes (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    at REAL NOT NULL,
    by TEXT NOT NULL,
    ok INTEGER NOT NULL,
    reason TEXT,
    model TEXT NOT NULL,
    cost_usd REAL,
    duration_ms REAL,
    upto INTEGER NOT NULL,
    given TEXT NOT NULL,
    answer TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS learnings_passes_refuse_update BEFORE UPDATE ON learnings_passes
BEGIN
    SELECT RAISE(ABORT, 'a pass is kept as it was');
END;
CREATE TRIGGER IF NOT EXISTS learnings_passes_refuse_delete BEFORE DELETE ON learnings_passes
BEGIN
    SELECT RAISE(ABORT, 'a pass is kept as it was');
END;
-- A suggestion that some go together: `same`, `contradicts` or `replaces` (the first member replaces the rest).
-- Only its state changes, by the owner. The learnings themselves are never touched.
CREATE TABLE IF NOT EXISTS learnings_groups (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    pass_n INTEGER NOT NULL REFERENCES learnings_passes(n),
    relation TEXT NOT NULL,
    state TEXT NOT NULL,
    decided_by TEXT,
    decided_at REAL
);
CREATE TABLE IF NOT EXISTS learnings_links (
    group_n INTEGER NOT NULL REFERENCES learnings_groups(n),
    item_n INTEGER NOT NULL REFERENCES learnings_items(n),
    position INTEGER NOT NULL,
    PRIMARY KEY (group_n, item_n)
);
CREATE TRIGGER IF NOT EXISTS learnings_links_refuse_update BEFORE UPDATE ON learnings_links
BEGIN
    SELECT RAISE(ABORT, 'a suggestion is kept as it was');
END;
CREATE TRIGGER IF NOT EXISTS learnings_links_refuse_delete BEFORE DELETE ON learnings_links
BEGIN
    SELECT RAISE(ABORT, 'a suggestion is kept as it was');
END;
-- Each time a session proposed it: which one, and on what grounds.
CREATE TABLE IF NOT EXISTS learnings_sightings (
    submission TEXT NOT NULL,
    item_n INTEGER NOT NULL REFERENCES learnings_items(n),
    evidence TEXT NOT NULL,
    subject TEXT NOT NULL,
    step TEXT NOT NULL,
    repo TEXT,
    machine TEXT NOT NULL,
    session_id TEXT NOT NULL,
    at REAL NOT NULL,
    PRIMARY KEY (submission, item_n)
);
CREATE INDEX IF NOT EXISTS learnings_sightings_by_item ON learnings_sightings (item_n, at);
CREATE TRIGGER IF NOT EXISTS learnings_sightings_refuse_update BEFORE UPDATE ON learnings_sightings
BEGIN
    SELECT RAISE(ABORT, 'a learning is kept as it was proposed');
END;
CREATE TRIGGER IF NOT EXISTS learnings_sightings_refuse_delete BEFORE DELETE ON learnings_sightings
BEGIN
    SELECT RAISE(ABORT, 'a learning is kept as it was proposed');
END;
"""


def item_ref(n: int) -> str:
    return "%s:LN-%d" % (REF_PREFIX, n)


def _item(connection, ref):
    match = REF.match(ref)
    return connection.execute("SELECT * FROM learnings_items WHERE n = ?", (int(match.group(1)),)).fetchone() if match else None


def describe(connection, ref):
    item = _item(connection, ref)
    # No title: the trace is read by more programs than the learnings are.
    return item and {"kind": "learning", "title": "LN-%d" % item["n"], "state": item["state"], "at": item["first_at"],
                     "repo": item["repo"]}


def decided_text(connection, ref):
    """The proposal as the owner had it before them."""
    item = _item(connection, ref)
    return item and {name: item[name] for name in ("learning", "applies_to", "belongs_in", "repo")}
