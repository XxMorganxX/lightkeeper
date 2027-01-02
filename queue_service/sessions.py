"""Every session at work and how it is going, for Flow and the map in Terminals (SPEC, The page).

Asked every few seconds while someone looks, and by nobody otherwise. So it reads one small row for each
session and only the transcript bytes added since the last answer, and it writes nothing. What it keeps is
in memory: after a restart the end of each transcript is read once more. The page judges what it means
(ui/web/lib/session_state.js); here are only facts and times.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any, Callable, Dict, List, Tuple

from queue_service import execution_graph, live_digest, preflight

AT_WORK = """
SELECT j.id, j.title, j.repo, j.machine, j.status, j.lease_until, j.started_at, j.attempt, j.round, j.block, j.parent_job,
       j.kind, j.graph_version, j.graph_started, j.refresh, p.title AS parent_title,
       (SELECT MAX(c.claimed_at) FROM claims c WHERE c.job_id = j.id AND c.attempt = j.attempt AND c.round = j.round) AS claimed_at
  FROM jobs j LEFT JOIN jobs p ON p.id = j.parent_job
 WHERE j.status IN ('claimed', 'running') ORDER BY j.created_at, j.rowid"""
SCOUTS = """
SELECT id, machine, definition, project, started_at, lease_until
  FROM scout_runs WHERE status = 'running' ORDER BY started_at, id"""

# A check of a task that is no job yet is offered in the same table, and is not among these.
CHECKS = """
SELECT o.job_id, o.machine, o.expires FROM preflight_offers o JOIN jobs j ON j.id = o.job_id
 WHERE o.expires > ? AND j.status IN ('held', 'queued', 'changes_requested') ORDER BY o.expires, o.job_id"""


class Sessions:
    def __init__(self, jobs: Any) -> None:
        self.jobs = jobs
        self.settings = jobs.config["sessions"]
        self._lock = threading.Lock()
        self._read: Dict[Tuple, Tuple[int, live_digest.Digest]] = {}  # session -> bytes read, digest

    def held(self) -> int:
        return len(self._read)

    def at_work(self) -> Dict[str, Any]:
        now = self.jobs.clock()
        with self._lock, self.jobs.store.reading() as connection:
            rows = connection.execute(AT_WORK).fetchall()
            seen: List[Tuple] = []
            found = [self._job(connection, row, now, seen) for row in rows]
            found += [self._scout(row, now) for row in connection.execute(SCOUTS)]
            self._read = {key: self._read[key] for key in seen}
            checks = [{"id": row["job_id"], "machine": row["machine"], "since": row["expires"] - preflight.OFFER_SECONDS}
                      for row in connection.execute(CHECKS, (now,))]
        return {"now": now, "sessions": found, "checks": checks, "graph": execution_graph.told()}

    @staticmethod
    def _state(row: sqlite3.Row, now: float, starting: bool = False) -> str:
        if row["lease_until"] is not None and row["lease_until"] < now:
            return "stalled"
        return "starting" if starting else "running"

    def _job(self, connection: sqlite3.Connection, row: sqlite3.Row, now: float, seen: List[Tuple]) -> Dict[str, Any]:
        starting = row["status"] == "claimed"
        one = {"kind": "job", "id": row["id"], "title": row["title"], "project": row["repo"], "machine": row["machine"],
               "state": self._state(row, now, starting), "claimed_at": row["claimed_at"], "started_at": row["started_at"],
               "lease_until": row["lease_until"], "attempt": row["attempt"], "round": row["round"], "block": row["block"],
               "parent_job": row["parent_job"], "parent_title": row["parent_title"], "job_kind": row["kind"], "node": None,
               "last_output_at": None, "step": None, "lines": []}
        if starting:
            return one
        if row["graph_version"]:
            one["node"], seq, since = execution_graph.position(connection, row)
            one["claimed_at"] = since or row["graph_started"] or one["claimed_at"]  # silence is counted from this step's start
            digest = self._graph_digest(connection, (row["id"], row["attempt"], row["round"], seq), seen)
        else:
            path, size = self._written(row["id"], row["attempt"], row["round"])
            digest = self._digest((row["id"], row["attempt"], row["round"], 0), seen, size,
                                  lambda start: live_digest.read_from(path, start))
        at = digest.last_output_at
        one.update(last_output_at=None if at is None else min(at, now), step=digest.step(), lines=digest.lines())
        return one

    def _written(self, *which: Any) -> Tuple[str, int]:
        """The file a round is written to, and its size. The live copy goes once the transcript is stored, which
        is before the machine reports the run: until then the transcript answers, or the session would look silent."""
        files = self.jobs.live_files
        path = files.path_for(*which)
        size = files.size(path)
        if not size:
            path = self.jobs.transcript_files.path_for(*which)
            size = files.size(path)
        return path, size

    def _graph_digest(self, connection: sqlite3.Connection, key: Tuple, seen: List[Tuple]) -> live_digest.Digest:
        where = " FROM graph_streams WHERE job_id = ? AND attempt = ? AND round = ? AND seq = ?"
        row = connection.execute("SELECT length(data)" + where, key).fetchone()

        def read(start: int) -> bytes:
            return bytes(connection.execute("SELECT substr(data, ?)" + where, (start + 1,) + key).fetchone()[0])
        return self._digest(key, seen, (row[0] or 0) if row else 0, read)

    def _digest(self, key: Tuple, seen: List[Tuple], size: int, read: Callable[[int], bytes]) -> live_digest.Digest:
        """Feeds the session's digest what was added. Of a lot only the end is read: `tail_bytes`, or more when the
        newest line alone is longer than that, because its time says when the session was last heard."""
        seen.append(key)
        done, digest = self._read.get(key, (0, None))
        if digest is None or size < done:
            done, digest = 0, live_digest.Digest(self.settings["lines"], self.settings["line_max"])
        if size > done:
            window = self.settings["tail_bytes"]
            while True:
                start = max(done, size - window)
                data = read(start)
                whole = data.rfind(b"\n") + 1  # a line still being written is left for the next time
                first = data.find(b"\n") + 1 if start > done else 0  # what it starts with may be half a line
                if first < whole or start == done:
                    break
                window *= 2
            if start > done:
                digest.skipped()
            digest.feed(data[first:whole])
            done = start + whole
        self._read[key] = (done, digest)
        return digest

    def _scout(self, row: sqlite3.Row, now: float) -> Dict[str, Any]:
        return {"kind": "scout", "id": row["id"], "title": json.loads(row["definition"]).get("name") or "Scout",
                "project": row["project"], "machine": row["machine"], "state": self._state(row, now),
                "claimed_at": row["started_at"], "started_at": row["started_at"], "lease_until": row["lease_until"],
                "last_output_at": None, "step": None, "lines": []}
