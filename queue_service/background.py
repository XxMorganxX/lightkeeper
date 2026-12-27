"""How the processes that work by themselves are doing: triage and the research proposer.

Each says after every pass how it went. A pass that fails is only a log line on the host, so without this
a triage that has been broken for a week still reads "on".
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, Iterator, Mapping, Optional, Set

SCHEMA = """
CREATE TABLE IF NOT EXISTS background_passes (
    role TEXT PRIMARY KEY,
    actor TEXT NOT NULL,
    last_at REAL NOT NULL,
    every_seconds INTEGER NOT NULL,
    failed_since REAL,
    failed_times INTEGER NOT NULL DEFAULT 0,
    problem TEXT
);
"""


def record(db: sqlite3.Connection, role: str, actor: str, now: float, every_seconds: int, problem: Optional[str]) -> None:
    before = db.execute("SELECT failed_since, failed_times FROM background_passes WHERE role = ?", (role,)).fetchone()
    since = times = None
    if problem:
        since = before["failed_since"] if before and before["failed_since"] else now
        times = (before["failed_times"] if before else 0) + 1
    db.execute("INSERT OR REPLACE INTO background_passes VALUES (?, ?, ?, ?, ?, ?, ?)",
               (role, actor, now, every_seconds, since, times or 0, problem))


def switched_off(db: sqlite3.Connection, triage_default_mode: str) -> Set[str]:
    """The roles whose program does not run now, because there is nothing for it to do."""
    mode = db.execute("SELECT detail FROM events WHERE kind = 'triage.mode_set' ORDER BY seq DESC LIMIT 1").fetchone()
    off = {"triager"} if (json.loads(mode["detail"])["mode"] if mode else triage_default_mode) == "off" else set()
    watched = db.execute("SELECT 1 FROM research_watches WHERE removed_at IS NULL LIMIT 1").fetchone()
    return off if watched else off | {"researcher"}


def troubles(db: sqlite3.Connection, now: float, settings: Mapping[str, Any], off: Set[str]) -> Iterator[Dict[str, Any]]:
    """What is worth saying: several failed passes in a row, or none at all for several times its interval.
    One that has been silent for days is on a machine that is gone, and is not in trouble."""
    for row in db.execute("SELECT * FROM background_passes ORDER BY role"):
        if row["role"] in off:
            continue
        silent = now - row["last_at"]
        if row["failed_times"] >= settings["passes_failed"]:
            yield {"role": row["role"], "words": "background_failed", "at": row["failed_since"], "why": row["problem"]}
        elif max(settings["silent_seconds_min"], settings["passes_missed"] * row["every_seconds"]) < silent < settings["forgotten_after_seconds"]:
            yield {"role": row["role"], "words": "background_silent", "at": row["last_at"], "why": ""}
