"""How much a machine is doing, and which machine comes first for a repo (SPEC, The worker).

Every claim asks here and nowhere else, so no kind of work can forget another. A place holds one
job, pre-dispatch check, scout run or run of a module.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Callable, Dict, FrozenSet, NamedTuple, Optional

from . import modules, scout_schema

SCHEMA = """
CREATE TABLE IF NOT EXISTS preferred_machines (
    repo TEXT PRIMARY KEY COLLATE NOCASE,
    machine TEXT NOT NULL,
    set_by TEXT NOT NULL,
    set_at REAL NOT NULL
);
"""


class Places(NamedTuple):
    room: int                        # how many the machine said it has
    taken: int
    checking: FrozenSet[str]         # jobs whose pre-dispatch check is under way, on any machine
    has_room: bool                   # what the machine says of its memory, disk and login
    blocked: bool                    # it has not proved that it holds an agent in, so none may run there

    @property
    def full(self) -> bool:
        return self.taken >= self.room

    @property
    def may_claim(self) -> bool:
        """What every claim asks. A machine short of room does not ask for work, so that is not looked at."""
        return not self.full and not self.blocked

    @property
    def takes_work(self) -> bool:
        return self.has_room and self.may_claim


READY, BLOCKED = "ready", "blocked"


def is_blocked(connection: sqlite3.Connection, machine: str) -> bool:
    """Also a machine that never said how it is: no work goes where it is not known that agents are held in."""
    row = connection.execute("SELECT state FROM workers WHERE machine = ?", (machine,)).fetchone()
    return row is None or row["state"] != READY


def of(connection: sqlite3.Connection, machine: str, now: float, answered_check: Optional[str] = None) -> Places:
    """`answered_check` is the job whose check this machine is handing in with the same call: its place
    is free for the job itself."""
    row = connection.execute("SELECT sessions_at_once, has_room FROM workers WHERE machine = ?", (machine,)).fetchone()
    taken = connection.execute("SELECT COUNT(*) FROM jobs WHERE machine = ? AND status IN ('claimed', 'running')",
                               (machine,)).fetchone()[0]
    checks = {check["job_id"]: check["machine"] for check in connection.execute(
        "SELECT job_id, machine FROM preflight_offers WHERE expires > ?", (now,)) if check["job_id"] != answered_check}
    taken += sum(holder == machine for holder in checks.values())
    taken += (machine in scout_schema.busy_machines(connection, now))
    taken += modules.runs_on(connection, machine, now)
    return Places(row["sessions_at_once"] if row else 1, taken, frozenset(checks), bool(row["has_room"]) if row else True,
                  is_blocked(connection, machine))


def preferred(connection: sqlite3.Connection) -> Dict[str, str]:
    """Each repo the owner chose a machine for."""
    return {row["repo"]: row["machine"] for row in connection.execute("SELECT * FROM preferred_machines ORDER BY repo")}


def order_for(connection: sqlite3.Connection, config: Dict[str, Any], repo: Optional[str]) -> Callable[[str], int]:
    """How far down the line a machine is for `repo`: the owner's choice, the config's order, the rest."""
    row = connection.execute("SELECT machine FROM preferred_machines WHERE repo = ?", (repo,)).fetchone()
    line = config["machine_preference"]

    def rank(machine: str) -> int:
        if row is not None and row["machine"] == machine:
            return -1
        return line.index(machine) if machine in line else len(line)
    return rank
