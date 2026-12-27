"""Finding and killing processes a run left behind.

Killing a turn's process group is not enough: any command the agent runs can call
setsid() and leave the group, and a worker that dies by SIGKILL or a crash leaves the whole
group running with no timeout and no lease. Two checks close most of that:

- `sweep`: after every turn, any process that holds the worktree as its cwd or has a file
  open inside it, and that started after the turn did, is killed. Processes started before
  the turn (your own shell looking at a worktree) are left alone.
- `kill_left_running`: the runner records each turn's process group, its leader's start and which
  start of the machine it was; a worker that starts again kills any recorded group that is still there. Those
  guard against a number that now belongs to someone else's group. When the leader has
  ended, the group is the turn's only if nothing in it is older than the turn.

Limit: a process that leaves the group, changes directory out of the worktree and holds no
file open in it at the moment of the sweep is not seen. It is still inside the sandbox.
"""

from __future__ import annotations

import json
import os
import signal
import time
from typing import Any, Dict, List, Optional

from . import platforms
from .platforms import ProcessToolError

# Two processes that started in the same second can compare either way.
_START_SLACK_SECONDS = 1
_AFTER_KILL_SECONDS = 0.1


def kill_recorded_group(group: Any, leader_start: Optional[str], since: Any) -> List[int]:
    """SIGKILL the recorded group if it is still there and still the one recorded. Returns who was in it."""
    if type(group) is not int or group <= 1 or group == os.getpgrp():
        return []
    members = platforms.group_members(group)
    if not members:
        return []
    starts = platforms.process_starts(members)
    if group in members:
        start = starts.get(group)
        if start is None or not platforms.same_start(leader_start, start.identity):
            return []  # the number was used again: this is another group
    elif not starts or not isinstance(since, (int, float)) \
            or any(start.at < since - _START_SLACK_SECONDS for start in starts.values()):
        return []
    try:
        os.killpg(group, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        return []
    return members


def sweep(directory: str, since: float, rounds: int) -> List[Dict[str, Any]]:
    """Kill every process inside `directory` that started at or after `since`, a time on
    `platforms.clock_now()`'s clock. Repeated, as a killed process's children can appear meanwhile. Raises
    ProcessToolError when the system cannot say, or when something is still there at the end."""
    killed: Dict[int, str] = {}
    for _ in range(rounds):
        started = _started_inside(directory, since)
        if not started:
            return [{"pid": pid, "started": identity} for pid, identity in killed.items()]
        for pid, start in started.items():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                continue
            except PermissionError:
                raise ProcessToolError("process %d in the worktree could not be stopped" % pid)
            killed[pid] = start.identity
        time.sleep(_AFTER_KILL_SECONDS)
    raise ProcessToolError("processes in the worktree would not end: %s" % ", ".join(map(str, killed)))


def _started_inside(directory: str, since: float) -> Dict[int, platforms.ProcessStart]:
    earliest = since - _START_SLACK_SECONDS
    starts = platforms.process_starts(platforms.processes_inside(directory, earliest))
    return {pid: start for pid, start in starts.items() if start.at >= earliest}


# --- the record of a running turn: `turn-N.process` -----------------------------------------------


def record_turn(path: str, pid: int, cwd: str, since: float) -> None:
    """The turn's group, for a worker that has to clean up after this one."""
    start, boot = None, None
    try:
        start = platforms.process_starts([pid]).get(pid)
        boot = platforms.boot_id()
    except ProcessToolError:
        pass  # without them less is killed later, never more
    _write_record(path, {"pid": pid, "pgid": pid, "leader_start": start.identity if start else None, "boot": boot,
                         "since": since, "started_at": round(time.time(), 3), "cwd": cwd, "ended_at": None})


def mark_ended(path: str, **more: Any) -> None:
    record = _read_record(path)
    if record is not None:
        _write_record(path, dict(record, ended_at=round(time.time(), 3), **more))


def _write_record(path: str, record: Dict[str, Any]) -> None:
    with os.fdopen(os.open(path + ".tmp", os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w") as handle:
        handle.write(json.dumps(record) + "\n")
    os.replace(path + ".tmp", path)


def _read_record(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def kill_left_running(path: str, sweep_rounds: int) -> List[int]:
    """What a worker that starts does for each record it finds. It has no turn of its own yet, so a recorded
    turn that did not end is an orphan: kill its group and what it left in its worktree. Returns the killed.
    Raises ProcessToolError when it cannot tell; the record then stays, to be tried again."""
    record = _read_record(path)
    if record is None or record.get("ended_at"):
        return []
    killed: List[int] = []
    # After another start of the machine nothing of the turn is left. Its numbers can be anybody's by now,
    # and on Linux `since` counts from a start that is over.
    if record.get("boot") == platforms.boot_id():
        cwd, since = record.get("cwd"), record.get("since")
        killed += kill_recorded_group(record.get("pgid"), record.get("leader_start"), since)
        if isinstance(cwd, str) and os.path.isdir(cwd) and isinstance(since, (int, float)):
            killed += [entry["pid"] for entry in sweep(cwd, since, sweep_rounds)]
    mark_ended(path, ended_by="worker restart")
    return sorted(set(killed))
