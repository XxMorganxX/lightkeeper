"""A merge the owner asked for waits for GitHub's checks, and then happens (SPEC, A merge waits for its checks).

The wait is in the trace and nowhere else: the last word on the commit is a `job.merge_failed` that says `waits`. So a
restart forgets nothing, and whatever else is recorded about the merge ends it. The looks at GitHub carry it on.
These functions take the JobService, as merge_repair.py's do.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from queue_service import merge_concerns, merge_repair, merge_watch
from queue_service.errors import render_template
from queue_service.keys import SERVICE_CALLER
from queue_service.pull_requests import OPEN
from queue_service.states import MERGING, PR_OPEN

CHECKS_RUNNING = "checks_running"  # the `problem` of a merge that only GitHub's running checks held up
UNREAD = "checks_unread"


def only_running(concerns: List[Dict[str, Any]]) -> bool:
    return bool(concerns) and all(one["state"] == merge_concerns.PENDING for one in concerns)


def waiting(config: Any, db: Any, job: Any) -> Optional[Dict[str, Any]]:
    """`merges_when_green` of a job: since when its merge waits for the checks of the commit it has, or None."""
    if not config["merge_when_green"]["automatic"] or job["status"] != PR_OPEN or job["fix_job"]:
        return None
    # The last word on the merge, of whatever commit: a wait for another one is over.
    row = db.execute("SELECT received_at, kind = 'job.merge_failed' AND json_extract(detail, '$.waits') IS 1"
                     " AND json_extract(detail, '$.head_sha') = ? AS waits FROM events WHERE job_id = ? AND attempt = ?"
                     " AND kind IN ('job.merge_failed', 'job.merge_called_off', 'job.approved', 'job.accepted', 'job.head_moved',"
                     " 'job.sent_back')"
                     " ORDER BY seq DESC LIMIT 1", (job["head_sha"], job["id"], job["attempt"])).fetchone()
    return {"since": row["received_at"]} if row and row["waits"] else None


def after_look(service: Any, job_id: str) -> None:
    """Called with each look at the job's pull request. What it does takes a while, so it is done beside the looks."""
    with service.store.reading() as db:
        if waiting(service.config, db, service._load(db, job_id)) is None:
            return
    if job_id in service.waits_under_way:
        return
    service.waits_under_way.add(job_id)
    service.beside(lambda: _go_on(service, job_id))


def _go_on(service: Any, job_id: str) -> None:
    try:
        _judge(service, job_id)
    except Exception:  # noqa: BLE001 - the next look asks again
        logging.getLogger("lightkeeper.service").warning("could not carry on the merge of %s yet", job_id, exc_info=True)
    finally:
        service.waits_under_way.discard(job_id)


def _judge(service: Any, job_id: str) -> None:
    with service.store.reading() as db:
        job = service._load(db, job_id)
        wait = waiting(service.config, db, job)
    if wait is None:
        return
    concerns = merge_concerns.of_checks(service, job, by_itself=True)
    if not concerns:
        # A check that starts when another ends is listed a little after it: once more, and only then is it green.
        service.sleep(service.config["merge_concerns"]["settle_seconds"])
        concerns = merge_concerns.of_checks(service, job, by_itself=True)
    if not concerns:
        return _merge(service, job)
    if only_running(concerns) or any(one["kind"] == UNREAD for one in concerns):
        if service.clock() - wait["since"] <= service.config["merge_when_green"]["wait_seconds_max"]:
            return
        said = render_template(service.config["merge_when_green"]["gave_up"], {"what": merge_concerns.summary(service, concerns)})
    else:
        said = merge_concerns.summary(service, concerns)
    with service.store.reading() as db:
        if waiting(service.config, db, service._load(db, job_id)) != wait:
            return  # you said something about it meanwhile
    problem = service.merge_problem(said, merge_concerns.NEEDS_REASON, state=OPEN)
    service._record_merge_result(SERVICE_CALLER, job, problem, raise_on_failure=False)
    merge_repair.after_refusal(service, job_id)


def _merge(service: Any, job: Any) -> None:
    """The merge that was asked for, of the very commit it was asked for."""
    stop = merge_watch.before_merge(service, job)
    with service.store.transaction() as db:
        now = service.clock()
        if not merge_watch.unchanged(service, db, job) or waiting(service.config, db, service._load(db, job["id"])) is None:
            return  # it was called off, or something else was done with it
        merging = service._update(db, job["id"], now, status=MERGING, note=None)
        service._record(db, SERVICE_CALLER, "job.checks_passed", merging, now,
                        detail={"pr_url": job["pr_url"], "head_sha": job["head_sha"]})
        service.merges_under_way.add(job["id"])
    try:
        service.carry_out_merge(SERVICE_CALLER, job["id"], stop=stop)
    finally:
        service.merges_under_way.discard(job["id"])
    merge_repair.after_refusal(service, job["id"])
