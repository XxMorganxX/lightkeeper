"""A merge the owner asked for that did not happen is put right without another press (SPEC, Results and delivery).

The owner's Merge, or Accept and merge, approved the work and asked for it to land. When what stands in the way is
something a session can put right, the service starts the same `fix` job that `POST /v1/fixes` would. Work checked in
steps whose result can no longer be merged starts over, as Run again does. Either way the outcome is new work that
waits to be accepted: nothing is merged here. What was tried is counted from the trace, so a restart forgets nothing.
These functions take the JobService, as fixes.py's do.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from queue_service import execution_graph as graph, fixes, merge_concerns, merge_watch, refresh
from queue_service.errors import ServiceError, render_template
from queue_service.keys import SERVICE_CALLER
from queue_service.states import MERGE, PR_OPEN

# A session is not given a pull request like this, whatever else is wrong: it is closed, or has somebody else's work.
_NEVER = frozenset(("closed", "new_commits"))
# Checks still running are waited for, and what they say is acted on by a later look.
_WAIT = frozenset(("checks_pending",))


def tried(db: Any, job_id: str) -> int:
    """How often the service itself has tried to get this job's work merged, over all its attempts."""
    return db.execute("SELECT COUNT(*) FROM events WHERE job_id = ? AND kind IN ('job.fix_started', 'job.requeued')"
                      " AND json_extract(detail, '$.automatic') AND json_extract(detail, '$.cause') IS NOT NULL",
                      (job_id,)).fetchone()[0]


def _asked(db: Any, job: Any) -> bool:
    """The owner asked for this very commit to be merged, and the last word on it is that it was not."""
    return fixes.failed_merge(db, job) is not None and db.execute(
        "SELECT 1 FROM events WHERE job_id = ? AND attempt = ? AND json_extract(detail, '$.head_sha') = ?"
        " AND (kind IN ('job.approved', 'job.accepted_unchanged') OR kind = 'job.accepted' AND json_extract(detail, '$.how') = ?)",
        (job["id"], job["attempt"], job["head_sha"], MERGE)).fetchone() is not None


def _still_asked(db: Any, job: Any) -> bool:
    """The same, and nothing came after it: it was not called off, and no round for it was stopped or came to nothing.
    A merge that waits for the owner's reason, or for a red check to be put right, is not one that another base helps."""
    last = db.execute("SELECT kind, json_extract(detail, '$.problem') AS problem FROM events WHERE job_id = ? AND attempt = ?"
                      " AND kind IN ('job.merge_failed', 'job.merge_called_off', 'job.approved', 'job.accepted',"
                      " 'job.accepted_unchanged', 'job.refresh_started', 'job.sent_back') ORDER BY seq DESC LIMIT 1",
                      (job["id"], job["attempt"])).fetchone()
    return (last is not None and last["kind"] == "job.merge_failed"
            and last["problem"] not in (merge_concerns.NEEDS_REASON, "checks_failed") and _asked(db, job))


def _had_a_session(db: Any, job: Any, reason: str) -> bool:
    """A session already had this commit for this reason, however it ended, or one for this commit was cancelled:
    that was the owner saying no."""
    return db.execute(
        "SELECT 1 FROM events e LEFT JOIN jobs f ON f.id = json_extract(e.detail, '$.fix_job')"
        " WHERE e.job_id = ? AND e.kind = 'job.fix_started' AND json_extract(e.detail, '$.head_sha') = ?"
        " AND (json_extract(e.detail, '$.reason') = ? OR f.status = 'cancelled')",
        (job["id"], job["head_sha"], reason)).fetchone() is not None


def _decide(service: Any, db: Any, job: Any) -> Optional[Dict[str, Any]]:
    """What is to be done, else None: `cause` and `reason`, and the `attempt` and `head_sha` it was decided on."""
    look = merge_watch.kept(db, job)
    if not look or job["fix_job"]:
        return None
    kinds = [one["kind"] for one in look["stops"]]
    if refresh.fits(kinds) and refresh.possible(service.config, db, job) \
            and not merge_concerns.moved_to(db, job, job["head_sha"]):
        return _follow(service, db, job, kinds)
    if not _asked(db, job):
        return None
    if set(kinds) & (_NEVER | _WAIT) or merge_concerns.moved_to(db, job, job["head_sha"]):
        return None
    if tried(db, job["id"]) >= service.config["fixes"]["automatic_tries_max"]:
        return None
    wanted = merge_watch.RUN_AGAIN if job["graph_version"] else merge_watch.FIXABLE
    stops = [one for one in look["stops"] if one["kind"] in wanted]
    if not stops:
        return None
    decided = {"cause": [one["kind"] for one in stops], "attempt": job["attempt"], "head_sha": job["head_sha"]}
    if job["graph_version"]:
        # What was approved is not what the task says now: a new start needs a new press.
        return None if graph.changed(db, job) else dict(decided, reason=" ".join(one["text"] for one in stops))
    problem, reason = fixes.not_fixable(db, job)
    if problem is not None or _had_a_session(db, job, reason):
        return None
    return dict(decided, reason=reason)


def _follow(service: Any, db: Any, job: Any, kinds: Any) -> Optional[Dict[str, Any]]:
    """Checked work whose branch moved goes on from what it is. Asked for, it lands when it is its turn. Without a
    press only a conflict is dealt with, as the owner would read the work in vain."""
    asked = _still_asked(db, job)
    if graph.changed(db, job):
        return None
    if asked and refresh.ahead(service, db, job) or not asked and not (
            "conflicts" in kinds and refresh.before_a_press(service.config, db, job)):
        return None
    return {"cause": sorted(set(kinds) & refresh.CAUSES), "attempt": job["attempt"], "head_sha": job["head_sha"], "refresh": True,
            "asked": asked}


def in_line(service: Any, db: Any, job: Any) -> Optional[Dict[str, Any]]:
    """`lands_in_turn` of a job: its merge was asked for, its branch moved, and another's goes first. Or its turn has
    come, and the next look starts it."""
    look = merge_watch.kept(db, job)
    if (not look or job["fix_job"] or not refresh.fits([one["kind"] for one in look["stops"]])
            or not refresh.possible(service.config, db, job) or not _still_asked(db, job) or graph.changed(db, job)
            or merge_concerns.moved_to(db, job, job["head_sha"])):
        return None
    return {"since": look["since"]}


def still_holds(service: Any, db: Any, job: Any, decided: Dict[str, Any]) -> bool:
    """Asked again in the transaction that acts: the owner may have done something since the decision."""
    return (job["status"] == PR_OPEN and (job["attempt"], job["head_sha"]) == (decided["attempt"], decided["head_sha"])
            and _decide(service, db, job) is not None)


def after_look(service: Any, job_id: str) -> Optional[str]:
    """Acts on what the latest look at the job's pull request found. Answers what was done, in words."""
    said = service.config["fixes"]["automatic_said"]
    # One at a time. What the owner does meanwhile is seen by `still_holds`, where it is acted on.
    with service.repairing:
        with service.store.reading() as db:
            job = service._load(db, job_id)
            found = _decide(service, db, job) if job["status"] == PR_OPEN else None
        if found is None or not (found.get("refresh") or service.config["fixes"]["automatic"]):
            return None
        if found.get("refresh"):
            with service.store.transaction() as db:
                job = service._load(db, job_id)
                if not still_holds(service, db, job, found):
                    return None
                refresh.start(service, db, job, service.clock(), found["cause"], found["asked"])
            return said["refresh"]
        try:
            if job["graph_version"]:
                service.requeue(SERVICE_CALLER, job_id, repair=found)
                return said["run_again"]
            made = fixes.start(service, SERVICE_CALLER, {"job_ids": [job_id]}, repair=found)["jobs"]
        except ServiceError:
            return None  # something was done with it meanwhile: the list says what, and the next look reads it again
    return said["held" if made[0]["status"] == "held" else "fix"] if made else None


def after_refusal(service: Any, job_id: str) -> Optional[str]:
    """Right after a merge did not happen: looks at why, then acts. Never raises: the refusal is what is answered,
    and what could not be done here is tried again by the next look."""
    if not (service.config["fixes"]["automatic"] or service.config["refresh"]["automatic"]):
        return None
    try:
        with service.store.reading() as db:
            job = service._load(db, job_id)
        if job["status"] != PR_OPEN or job["fix_job"]:
            return None
        service.pull_request_news.set()
        merge_watch.read(service, job)
        return after_look(service, job_id)
    except Exception:  # noqa: BLE001
        logging.getLogger("lightkeeper.service").warning("could not repair %s yet", job_id, exc_info=True)
        return None


def tried_words(config: Any, db: Any, job: Any) -> str:
    """For an item under Needs attention: what the service tried before it came to the owner, or ''."""
    times = tried(db, job["id"])
    most = config["fixes"]["automatic_tries_max"]
    return render_template(config["attention"]["repaired"], {"times": times, "limit": most}) if times else ""
