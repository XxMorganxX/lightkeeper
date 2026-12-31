"""What the bell shows (SPEC, Trash, bell and what needs you): the past, read out of the trace.

Nothing is stored for it. An event kind named here is an entry; config `notifications.words` holds how
it reads. `why` can quote a worker, an agent or GitHub, and whoever shows it shows it as text.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Tuple

from queue_service.attention import one_line
from queue_service.errors import render_template

SEEN = "notifications.seen"
ACTION_FAILED = "action.failed"
SCAN_ROWS = 200

Detail = Mapping[str, Any]


def _tries(words: str) -> Callable[[Detail], str]:
    return lambda detail: words + (".retry" if (detail.get("tries") or 1) > 1 else "")


def _run_failed(detail: Detail) -> str:
    if detail.get("retry_scheduled"):
        return "run_failed.retry"
    return "round_failed" if detail.get("kept_in_review") else "run_failed"


# Event kind -> the words it reads with, or None when this one is not worth telling.
KINDS: Dict[str, Callable[[Detail], Optional[str]]] = {
    "run.failed": _run_failed,
    "graph.settled": lambda d: "graph_settled",
    "job.merged": _tries("merged"),
    "job.head_moved": lambda d: "head_moved" if d.get("found_by") else None,
    "job.merge_failed": lambda d: ("merge_waits.by_itself" if d.get("waits") else "merge_waits") if d.get("problem") == "checks_running"
    else _tries("merge_failed")(d),
    # A merge that follows tells it itself.
    "job.delivered": lambda d: {"branch": "branch_made", "pull_request": "pr_opened"}.get(d.get("how")),
    "job.delivery_failed": lambda d: "delivery_failed",
    "job.fix_started": lambda d: "fix_started",
    "job.fix_ended": lambda d: "fix_updated" if d.get("result") == "updated" else "fix_unchanged",
    # A session's own result is told by job.fix_ended.
    "run.ready": lambda d: None if d.get("fix_job") else "ready",
    "run.reported": lambda d: "plan_reported",
    "job.enqueued": lambda d: "needs_release" if d.get("status") == "held" else None,
    "job.requeued": lambda d: "needs_release" if d.get("to_status") == "held" else None,
    "job.pr_close_failed": lambda d: "pr_not_closed",
    "scout_run.failed": lambda d: "scout_failed",
    "task_lake.run_failed": lambda d: "idea_failed",
    "worker.waiting": lambda d: "machine_waiting",
    "worker.has_room": lambda d: "machine_ready",
    "worker.isolation_failed": lambda d: "machine_blocked",
    # A pass after an update of Claude Code is no news. One that lets a stopped machine work again is.
    "worker.isolation_passed": lambda d: "machine_ready" if d.get("after_failure") else None,
    "archive.stopped": lambda d: "archive_stopped",
    "archive.resumed": lambda d: "archive_resumed",
    ACTION_FAILED: lambda d: "action_failed",
    # One made on the host was made by whoever sits there. One made from the page may be news to them.
    "key.created": lambda d: "key_made" if d.get("via") == "page" else None,
    "key.refused": lambda d: "key_refused",
}
_MARKS = ", ".join("?" for _ in KINDS)


def _told(db: sqlite3.Connection, after: int, before: Optional[int]) -> Iterator[Tuple[sqlite3.Row, Dict[str, Any], str]]:
    """Entries newer than `after` and older than `before`, newest first, a page of rows at a time."""
    top = before
    while True:
        rows = db.execute(
            "SELECT seq, received_at, job_id, machine, attempt, round, kind, detail FROM events WHERE kind IN (%s)"
            " AND seq > ? AND (? IS NULL OR seq < ?) ORDER BY seq DESC LIMIT ?" % _MARKS,
            tuple(KINDS) + (after, top, top, SCAN_ROWS)).fetchall()
        for row in rows:
            detail = json.loads(row["detail"])
            words = KINDS[row["kind"]](detail)
            if words:
                yield row, detail, words
        if len(rows) < SCAN_ROWS:
            return
        top = rows[-1]["seq"]


def _item(db: sqlite3.Connection, config: Mapping[str, Any], row: sqlite3.Row, detail: Detail, words: str) -> Dict[str, Any]:
    settings = config["notifications"]
    said = settings["words"][words]
    job = db.execute("SELECT id, title, repo, machine FROM jobs WHERE id = ?", (row["job_id"],)).fetchone() if row["job_id"] else None
    title, repo, machine = (job["title"], job["repo"], row["machine"] or job["machine"]) if job else (None, None, row["machine"])
    what = render_template(said["what"], {"machine": machine or "-", "tries": detail.get("tries") or 1,
                                         "key": detail.get("key") or "-", "ended": detail.get("why") or "-"})
    why = next((detail[name] for name in ("explanation", "note", "reason", "problem") if detail.get(name)), "")
    if row["kind"] == "run.failed":
        # The list under Needs attention already has words for each way a run fails.
        outcome = db.execute("SELECT failure_mode FROM run_outcomes WHERE job_id = ? AND attempt = ? AND round = ?",
                             (row["job_id"], row["attempt"], row["round"])).fetchone()
        known = config["attention"]["words"].get("run_failed.%s" % (outcome["failure_mode"] if outcome else None))
        if known and words != "round_failed":
            what = " ".join(filter(None, [render_template(known["what"], {"machine": machine or "-", "repo": repo or "-"}),
                                          settings["trying_again"] if detail.get("retry_scheduled") else ""]))
    elif row["kind"] == ACTION_FAILED:
        what = one_line(detail["message"], settings["message_max"])
    elif row["kind"] == "scout_run.failed":
        run = db.execute("SELECT definition, project FROM scout_runs WHERE id = ?", (detail.get("run_id"),)).fetchone()
        if run:
            title, repo = json.loads(run["definition"]).get("name"), run["project"]
    return {"seq": row["seq"], "at": row["received_at"], "kind": words.split(".")[0], "tone": said["tone"], "title": title,
            "repo": repo, "machine": machine, "job": job["id"] if job else None, "session": detail.get("fix_job"),
            "what": what, "why": one_line(why, settings["why_max"]), "next": detail.get("next") if row["kind"] == ACTION_FAILED else None}


def seen(db: sqlite3.Connection) -> int:
    """How far it has been read. The last mark is in the trace."""
    row = db.execute("SELECT detail FROM events WHERE kind = ? ORDER BY seq DESC LIMIT 1", (SEEN,)).fetchone()
    return json.loads(row["detail"])["seq"] if row else 0


def unread(db: sqlite3.Connection, after: int, most: int) -> int:
    count = 0
    for _ in _told(db, after, None):
        count += 1
        if count >= most:
            break
    return count


def read(db: sqlite3.Connection, config: Mapping[str, Any], before: Optional[int], limit: int) -> Dict[str, Any]:
    found: List[Dict[str, Any]] = []
    more = False
    for row, detail, words in _told(db, 0, before):
        if len(found) == limit:
            more = True
            break
        found.append(_item(db, config, row, detail, words))
    mark = seen(db)
    return {"items": found, "next": found[-1]["seq"] if more else None, "seen": mark,
            "unread": unread(db, mark, config["notifications"]["unread_max"])}
