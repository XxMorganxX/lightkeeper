"""The tables of Task Lake, and the few reads the platform makes of it (SPEC, The trace; Task Lake)."""
from __future__ import annotations

import json
import re

from queue_service.errors import ServiceError

REF_PREFIX = "task-lake"
# For a query on a table with `dump_n`, or on the dumps by their `n`.
NOT_DELETED = "NOT IN (SELECT dump_n FROM task_lake_deleted)"
RUN_ID = re.compile(r"br_[0-9a-f]{12}\Z")
REF = re.compile(REF_PREFIX + r":(BD|VI)-([1-9][0-9]{0,8})\Z")

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_lake_dumps (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    channel TEXT NOT NULL,
    saved_by TEXT NOT NULL,
    saved_at REAL NOT NULL,
    state TEXT NOT NULL,
    tries INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    summary TEXT,
    -- The only repos its ideas may be placed in, when the key that sent it is limited to some; NULL for any.
    repos TEXT
);
CREATE INDEX IF NOT EXISTS task_lake_dumps_by_sha ON task_lake_dumps (saved_by, sha256);
-- The words are the evidence for everything made from them.
CREATE TRIGGER IF NOT EXISTS task_lake_words_refuse_update
BEFORE UPDATE OF n, title, text, sha256, channel, saved_by, saved_at, repos ON task_lake_dumps
BEGIN
    SELECT RAISE(ABORT, 'a brain dump is kept as it came');
END;
CREATE TRIGGER IF NOT EXISTS task_lake_dumps_refuse_delete BEFORE DELETE ON task_lake_dumps
BEGIN
    SELECT RAISE(ABORT, 'a brain dump is kept as it came');
END;
-- What was said later in the same conversation, in order. The text of a dump is its own and then these.
CREATE TABLE IF NOT EXISTS task_lake_additions (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    dump_n INTEGER NOT NULL REFERENCES task_lake_dumps(n),
    text TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    channel TEXT NOT NULL,
    saved_by TEXT NOT NULL,
    saved_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS task_lake_additions_by_dump ON task_lake_additions (dump_n, n);
CREATE TRIGGER IF NOT EXISTS task_lake_additions_refuse_update BEFORE UPDATE ON task_lake_additions
BEGIN
    SELECT RAISE(ABORT, 'a brain dump is kept as it came');
END;
CREATE TRIGGER IF NOT EXISTS task_lake_additions_refuse_delete BEFORE DELETE ON task_lake_additions
BEGIN
    SELECT RAISE(ABORT, 'a brain dump is kept as it came');
END;
-- The dumps that are deleted now. A row is all that deleting is: the words stay, and restoring takes the row away.
CREATE TABLE IF NOT EXISTS task_lake_deleted (
    dump_n INTEGER PRIMARY KEY REFERENCES task_lake_dumps(n),
    deleted_at REAL NOT NULL,
    deleted_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS task_lake_ideas (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    dump_n INTEGER NOT NULL REFERENCES task_lake_dumps(n),
    parent_n INTEGER,
    title TEXT NOT NULL,
    ask TEXT NOT NULL,
    said TEXT NOT NULL,
    related TEXT NOT NULL,
    kind TEXT NOT NULL,
    repo TEXT,
    first_kind TEXT NOT NULL,
    first_repo TEXT,
    moves TEXT NOT NULL DEFAULT '[]',
    state TEXT NOT NULL,
    tries INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    result TEXT,
    result_run TEXT,
    created_at REAL NOT NULL,
    changed_at REAL NOT NULL,
    decided_by TEXT,
    decided_at REAL,
    reason TEXT,
    decision_note TEXT,
    job_id TEXT
);
CREATE INDEX IF NOT EXISTS task_lake_ideas_by_state ON task_lake_ideas (state, n);
CREATE TABLE IF NOT EXISTS task_lake_runs (
    id TEXT PRIMARY KEY,
    stage TEXT NOT NULL,
    dump_n INTEGER NOT NULL,
    idea_n INTEGER,
    machine TEXT NOT NULL,
    state TEXT NOT NULL,
    started_at REAL NOT NULL,
    lease_until REAL,
    ended_at REAL,
    note TEXT,
    result TEXT,
    refused TEXT,
    generator TEXT,
    session_id TEXT,
    cost_usd REAL,
    duration_ms REAL,
    transcript_bytes INTEGER,
    transcript_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS task_lake_runs_by_time ON task_lake_runs (started_at);
-- What a session answered, once it has, stays.
CREATE TRIGGER IF NOT EXISTS task_lake_runs_refuse_rewrite BEFORE UPDATE ON task_lake_runs
WHEN OLD.state <> 'running' AND (NEW.result IS NOT OLD.result OR NEW.state <> OLD.state
     OR NEW.generator IS NOT OLD.generator OR NEW.note IS NOT OLD.note)
BEGIN
    SELECT RAISE(ABORT, 'a finished run is kept as it ended');
END;
CREATE TRIGGER IF NOT EXISTS task_lake_runs_refuse_delete BEFORE DELETE ON task_lake_runs
BEGIN
    SELECT RAISE(ABORT, 'a run is kept');
END;
"""


def dump_ref(n: int) -> str:
    return "%s:BD-%d" % (REF_PREFIX, n)


def idea_ref(n: int) -> str:
    return "%s:VI-%d" % (REF_PREFIX, n)


def full_text(connection, dump):
    """Everything that was said in it: the words it was saved with, then those that were added."""
    added = connection.execute("SELECT text FROM task_lake_additions WHERE dump_n = ? ORDER BY n", (dump["n"],))
    return "\n\n".join([dump["text"]] + [row["text"] for row in added])


def last_saved_at(connection, dump):
    added = connection.execute("SELECT MAX(saved_at) FROM task_lake_additions WHERE dump_n = ?", (dump["n"],)).fetchone()[0]
    return added or dump["saved_at"]


def saves_since(connection, since, saved_by=None):
    """How often something was saved, as a dump or as more of one."""
    return sum(connection.execute("SELECT COUNT(*) FROM " + table + " WHERE saved_at > ? AND (? IS NULL OR saved_by = ?)",
                                  (since, saved_by, saved_by)).fetchone()[0]
               for table in ("task_lake_dumps", "task_lake_additions"))


def is_deleted(connection, dump_n):
    return connection.execute("SELECT 1 FROM task_lake_deleted WHERE dump_n = ?", (dump_n,)).fetchone() is not None


def run_machines(connection, now):
    """One whose lease ran out is over: it is settled at the next claim, and must not hold its machine."""
    return [row["machine"] for row in connection.execute(
        "SELECT machine FROM task_lake_runs WHERE state = 'running' AND lease_until >= ?", (now,))]


def run_subject(connection, run_id, machine):
    if not RUN_ID.match(run_id):
        return None
    run = connection.execute("SELECT dump_n, idea_n FROM task_lake_runs WHERE id = ? AND machine = ?",
                             (run_id, machine)).fetchone()
    return None if run is None else idea_ref(run["idea_n"]) if run["idea_n"] else dump_ref(run["dump_n"])


def describe(connection, ref):
    match = REF.match(ref)
    if match is None:
        return None
    is_dump, n = match.group(1) == "BD", int(match.group(2))
    cost = connection.execute(
        "SELECT SUM(cost_usd) FROM task_lake_runs WHERE " + ("dump_n = ? AND idea_n IS NULL" if is_dump else "idea_n = ?"),
        (n,)).fetchone()[0]
    if is_dump:
        dump = connection.execute("SELECT * FROM task_lake_dumps WHERE n = ?", (n,)).fetchone()
        return dump and {"kind": "brain_dump", "title": dump["title"], "state": "deleted" if is_deleted(connection, n) else dump["state"],
                         "at": dump["saved_at"],
                         "origin": {"channel": dump["channel"]}, "cost_usd": cost}
    idea = connection.execute("SELECT i.*, d.channel FROM task_lake_ideas i JOIN task_lake_dumps d ON d.n = i.dump_n"
                              " WHERE i.n = ?", (n,)).fetchone()
    return idea and {"kind": idea["kind"], "title": idea["title"], "state": idea["state"], "at": idea["created_at"],
                     "origin": origin(idea), "repo": idea["repo"], "cost_usd": cost}


def decided_text(connection, ref):
    """An idea as the owner had it before them: their own words it came from, and what the look at it answered."""
    match = REF.match(ref)
    if match is None or match.group(1) == "BD":
        return None
    idea = connection.execute("SELECT said, result FROM task_lake_ideas WHERE n = ?", (int(match.group(2)),)).fetchone()
    return idea and {"said": json.loads(idea["said"]), "result": json.loads(idea["result"]) if idea["result"] else None}


def restore(connection, ref, was, now):
    """An idea the owner rejected, back as it was. What was found out about it never left."""
    match = REF.match(ref)
    if match is None:
        return False
    idea = connection.execute("SELECT dump_n FROM task_lake_ideas WHERE n = ?", (int(match.group(2)),)).fetchone()
    if idea and is_deleted(connection, idea["dump_n"]):
        raise ServiceError(409, "dump_deleted", {"dump": "BD-%d" % idea["dump_n"]})
    return connection.execute(
        "UPDATE task_lake_ideas SET state = ?, decided_by = NULL, decided_at = NULL, reason = NULL, decision_note = NULL,"
        " changed_at = ? WHERE n = ? AND state = 'rejected'", (was or "waiting", now, int(match.group(2)))).rowcount == 1


def sent_by(connection, source, since):
    return saves_since(connection, since, "source:" + source)


def failures(connection):
    """What was tried as often as it is and still failed."""
    ideas = connection.execute("SELECT n, title, note, repo, changed_at FROM task_lake_ideas WHERE state = 'failed'"
                               " AND dump_n " + NOT_DELETED)
    found = [{"words": "idea_failed", "ref": idea_ref(idea["n"]), "at": idea["changed_at"],
              "title": idea["title"], "why": idea["note"], "repo": idea["repo"]} for idea in ideas]
    dumps = connection.execute("SELECT d.n, d.title, d.note, COALESCE((SELECT MAX(r.ended_at) FROM task_lake_runs r"
                               " WHERE r.dump_n = d.n), d.saved_at) AS at FROM task_lake_dumps d WHERE d.state = 'failed'"
                               " AND d.n " + NOT_DELETED)
    return found + [{"words": "dump_failed", "ref": dump_ref(dump["n"]), "at": dump["at"], "title": dump["title"],
                     "why": dump["note"]} for dump in dumps]


def origin(idea):
    """What a job made from this idea carries for good. `idea` is joined to its dump's channel."""
    return {"channel": idea["channel"], "dump": "BD-%d" % idea["dump_n"], "idea": "VI-%d" % idea["n"]}
