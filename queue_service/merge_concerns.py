"""What is not right about work that is about to be merged (SPEC, Results and delivery).

A concern does not forbid the merge: it asks for a reason, which goes in the trace. The checks are asked of GitHub
outside any transaction. These functions take the JobService, as fixes.py's do.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from queue_service import final_reports, merge_watch
from queue_service.errors import ServiceError, missing_field, render_template
from queue_service.pull_requests import OPEN, no_answer
from queue_service.states import IN_REVIEW, PR_OPEN

FAILED, PENDING = "failed", "pending"
BLOCKS_MERGE = "blocks_merge"
NEEDS_REASON = "needs_reason"  # the `problem` of a merge that did not follow a delivery by itself


def _cut(text: Any, limit: int) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _unread(words: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [{"key": "checks_unread", "kind": "checks_unread", "name": None, "state": None, "text": words["unread"]}]


def of_checks(service: Any, job: Any, by_itself: bool = False) -> List[Dict[str, Any]]:
    """The checks of the job's pull request that are not green. `by_itself`: nobody has pressed for this very pull
    request, so checks of another commit than the job's count as not read. A press leaves that to the merge, which
    says what it found instead."""
    words = service.config["merge_concerns"]
    for wait in [*service.config["merge_retry_seconds"], None]:
        try:
            found = service.pull_request_host.checks(job["pr_url"])
            break
        except Exception as error:  # noqa: BLE001 - whatever stopped it, you are told that they were not read
            if wait is None or not no_answer(str(error)):
                return _unread(words)
            service.sleep(wait)
    if found["state"] != OPEN:
        return []  # it has landed or been closed: the merge itself says so
    if found["head_sha"] != job["head_sha"]:
        return _unread(words) if by_itself else []
    concerns = [{"key": "review:" + name, "kind": "review", "name": name, "state": None,
                 "text": render_template(words["review"], {"name": name})} for name in found.get("reviewers", [])]
    for check in found["checks"]:
        name = _cut(check["name"], words["text_max"])
        if check.get("not_started"):  # no state: it says nothing about the work, and needs its reason read
            concerns.append({"key": "check:%s/%s:not_started" % (check["workflow"], check["name"]), "kind": "check", "name": name,
                             "state": None, "text": render_template(words["not_started"], {
                                 "name": name, "why": _cut(check["not_started"], words["text_max"])})})
            continue
        concerns.append({"key": "check:%s/%s:%s" % (check["workflow"], check["name"], check["state"]), "kind": "check",
                         "name": name, "state": check["state"], "text": render_template(words[check["state"]], {"name": name})})
    return concerns


def moved_to(db: Any, job: Any, head_sha: str) -> bool:
    """Whether the job took this commit from GitHub, after a look or a refused press: no result of it made it."""
    return db.execute("SELECT 1 FROM events WHERE job_id = ? AND attempt = ? AND kind = 'job.head_moved'"
                      " AND json_extract(detail, '$.head_sha') = ?", (job["id"], job["attempt"], head_sha)).fetchone() is not None


def unaccepted_commits(db: Any, job: Any) -> bool:
    """The job has a commit from GitHub and no press gave a reason over it: nobody accepted it."""
    return moved_to(db, job, job["head_sha"]) and db.execute(
        "SELECT 1 FROM events WHERE job_id = ? AND attempt = ? AND kind = 'job.approved' AND json_extract(detail, '$.head_sha') = ?"
        " AND json_extract(detail, '$.merge_anyway') IS NOT NULL", (job["id"], job["attempt"], job["head_sha"])).fetchone() is None


def of_commits(service: Any, job: Any) -> List[Dict[str, Any]]:
    """The job has commits from GitHub that none of its results made: a merge of them is your word that you read
    them there, also on the press after one that was refused for them."""
    with service.store.reading() as db:
        if not moved_to(db, job, job["head_sha"]):
            return []
    text = render_template(service.config["merge_concerns"]["commits"], {"sha": job["head_sha"][:8]})
    return [{"key": "commits:" + job["head_sha"], "kind": "commits", "name": None, "state": None, "text": text}]


def of_run(service: Any, job: Any) -> List[Dict[str, Any]]:
    """What the run itself said, the last time it answered. A checked run's review packet holds its blockers already."""
    if job["graph_version"]:
        return []
    words = service.config["merge_concerns"]
    said = []
    with service.store.reading() as db:
        row = db.execute("SELECT self_report FROM run_outcomes WHERE job_id = ? AND attempt = ? AND self_report IS NOT NULL"
                         " ORDER BY round DESC LIMIT 1", (job["id"], job["attempt"])).fetchone()
        sealed = db.execute("SELECT round FROM final_reports WHERE job_id = ? AND attempt = ? ORDER BY round DESC LIMIT 1",
                            (job["id"], job["attempt"])).fetchone()
        answers = final_reports.read(db, job["id"], job["attempt"], sealed["round"])["report"]["answers"] if sealed else []
    report = json.loads(row["self_report"]) if row else {}
    if report.get("status") in ("partial", "blocked"):
        why = " ".join(report.get("blockers") or []) or report.get("summary")
        said.append(render_template(words[report["status"]], {"why": _cut(why, words["text_max"])}))
    actions = ((answers[-1].get("structured_output") or {}) if answers else {}).get("actions")
    for action in actions if isinstance(actions, list) else []:
        if isinstance(action, dict) and action.get("effect") == BLOCKS_MERGE:
            said.append(render_template(words["first"], {"what": _cut(action.get("instruction"), words["text_max"])}))
    return [{"key": "run:" + text, "kind": "run", "name": None, "state": None, "text": text} for text in said]


def _at_most(service: Any, concerns: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    most = service.config["merge_concerns"]["most"]
    if len(concerns) <= most:
        return concerns
    count = len(concerns) - most + 1
    text = render_template(service.config["merge_concerns"]["more"], {"count": count})
    return concerns[: most - 1] + [{"key": "more:%d" % count, "kind": "check", "name": None, "state": None, "text": text}]


def of(service: Any, job: Any) -> List[Dict[str, Any]]:
    """Every concern about the work at the commit it has now. Work that waits in review has no pull request whose
    checks could be read."""
    checks = of_commits(service, job) + of_checks(service, job) if job["status"] == PR_OPEN else []
    return _at_most(service, checks + of_run(service, job))


def summary(service: Any, concerns: List[Dict[str, Any]]) -> str:
    """All of them in one short text, for a row or a refusal."""
    words = service.config["merge_concerns"]
    parts = []
    for state in (FAILED, PENDING):
        names = [one["name"] for one in concerns if one["state"] == state]
        if names:
            shown = ", ".join(names[: words["names_shown"]]) + (", …" if len(names) > words["names_shown"] else "")
            key = "%s_%s" % (state, "one" if len(names) == 1 else "many")
            parts.append(render_template(words[key], {"count": len(names), "names": shown}))
    parts += [one["text"] for one in concerns if one["state"] is None]
    return " ".join(parts)


def read(service: Any, job_id: Any) -> Dict[str, Any]:
    """`GET /v1/jobs/{id}/merge_concerns`: what needs a reason, and what no reason gets past."""
    with service.store.reading() as db:
        job = service._load(db, job_id)
    service._require_status(job, [IN_REVIEW, PR_OPEN])
    stops: List[Dict[str, Any]] = []
    if job["status"] == PR_OPEN:
        try:
            stops = merge_watch.read(service, job)
        except Exception:  # noqa: BLE001 - the concerns say that GitHub did not answer
            pass
    return {"head_sha": job["head_sha"], "concerns": of(service, job), "stops": stops}


def require_reason(service: Any, job: Any, asked: Any) -> Optional[Dict[str, Any]]:
    """None when nothing is wrong, else what the trace keeps. Refuses a press that gives no reason, or that was
    made without seeing one of the concerns."""
    given, reason, seen = None, None, []
    if asked is not None:
        given = service._require_object(asked)
        reason = service._text(given, "reason", service.config["merge_concerns"]["reason_max"], required=True, single_line=True)
        seen = given.get("seen")
        if seen is None:
            raise missing_field("seen")
        if not isinstance(seen, list) or not all(isinstance(key, str) for key in seen):
            raise service._bad("seen", "list", min=0, max=service.config["merge_concerns"]["most"])
    concerns = of(service, job)
    if not concerns:
        return None
    if given is None or not {one["key"] for one in concerns} <= set(seen):
        raise ServiceError(409, "merge_needs_reason", {"what": summary(service, concerns)})
    return {"reason": reason, "concerns": [one["text"] for one in concerns]}
