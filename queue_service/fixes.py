"""One session for a batch's failed merges (SPEC, Results and delivery).

A fix is a job whose `targets` are pull requests that did not merge, in as many repos as they are
in. What it is given comes from the service's own trace and from GitHub, never from the page that
asked. These functions take the JobService, as preflight.py's do.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from queue_service import merge_watch, results, validation
from queue_service.errors import ServiceError, missing_field, render_template
from queue_service.research import KIND_CODE, KIND_FIX
from queue_service.states import IN_REVIEW, PR_OPEN

LIVE = ("held", "queued", "claimed", "running")
HANDLED = "handled"
UPDATED, UNCHANGED = "updated", "unchanged"
RESULTS = (UPDATED, UNCHANGED)


def require_free(job) -> None:
    """Two hands on one branch would lose work."""
    if job["fix_job"]:
        raise ServiceError(409, "being_fixed", {"fix_job": job["fix_job"]})


def _cut(text: Any, limit: int) -> str:
    text = text if isinstance(text, str) else ""
    return text if len(text) <= limit else text[:limit] + "…"


def _asked_for(service, body: Any) -> List[str]:
    ids = service._require_object(body).get("job_ids")
    if ids is None:
        raise missing_field("job_ids")
    maximum = service.config["fixes"]["targets_max"]
    if not isinstance(ids, list) or not 1 <= len(ids) <= maximum:
        raise service._bad("job_ids", "list", min=1, max=maximum)
    if len(set(map(str, ids))) != len(ids):
        raise service._bad("job_ids", "no_repeats")
    return ids


def _last_refusal(db, job) -> Dict[str, Any]:
    """The last failed merge of the job, if it was of the commit it has now."""
    row = db.execute("SELECT detail FROM events WHERE job_id = ? AND attempt = ? AND kind = 'job.merge_failed'"
                     " ORDER BY seq DESC LIMIT 1", (job["id"], job["attempt"])).fetchone()
    detail = json.loads(row["detail"]) if row else {}
    return detail if detail.get("head_sha") == job["head_sha"] else {}


def failed_merge(db, job) -> Optional[str]:
    """Why the job's last merge failed, if it is the last thing that happened to its commit."""
    refusal = _last_refusal(db, job)
    return (refusal.get("reason") or "-") if refusal else None


def checks_running(db, job) -> bool:
    """GitHub had not finished its checks. Nothing is wrong that a session could put right."""
    return _last_refusal(db, job).get("problem") == "checks_running"


def waits_for_reason(db, job) -> bool:
    """Its checks are not green. Merging it anyway is your word, which no session can give."""
    return _last_refusal(db, job).get("problem") == "needs_reason"


def _tried_before(db, job, reason: str) -> bool:
    """A finished fix already had this commit, refused for this reason."""
    for row in db.execute("SELECT id, targets FROM jobs WHERE kind = ? AND status = ?", (KIND_FIX, HANDLED)):
        if any(t["job"] == job["id"] and t["head_sha"] == job["head_sha"] and t["reason"] == reason
               for t in json.loads(row["targets"])) and not db.execute(
                   "SELECT 1 FROM events WHERE job_id = ? AND kind = 'job.fix_ended' AND json_extract(detail, '$.fix_job') = ?"
                   " AND json_extract(detail, '$.untried')", (job["id"], row["id"])).fetchone():
            return True
    return False


def not_fixable(db, job) -> Tuple[Optional[str], Optional[str]]:
    """(why this job is not handed over, the reason its merge failed)."""
    if job["fix_job"]:
        return "being_fixed", None
    if (job["kind"] or KIND_CODE) != KIND_CODE or job["status"] != PR_OPEN or not job["head_sha"]:
        return "not_in_review", None
    if job["graph_version"]:
        return "graph", None
    known = merge_watch.fixable_reason(db, job)  # seen on GitHub, so no failed merge is needed first
    if known:
        return ("tried_before" if _tried_before(db, job, known) else None), known
    reason = failed_merge(db, job)
    if reason is None:
        return "no_failed_merge", None
    if checks_running(db, job):
        return "checks_running", None
    if waits_for_reason(db, job):
        return "needs_reason", None
    return ("tried_before" if _tried_before(db, job, reason) else None), reason


def _clean_facts(facts: Dict[str, Any], limits: Dict[str, int]) -> Dict[str, Any]:
    reviews = []
    for review in (facts.get("reviews") or [])[: limits["reviews_max"]]:
        comments = [{"path": _cut(c.get("path"), 300), "line": c.get("line"), "said": _cut(c.get("said"), limits["comment_max"])}
                    for c in (review.get("comments") or [])[: limits["comments_max"]]]
        reviews.append({"by": _cut(review.get("by"), 100), "said": _cut(review.get("said"), limits["review_max"]),
                        "comments": comments})
    checks = [{"name": _cut(c.get("name"), 200), "state": _cut(c.get("state"), 40)}
              for c in (facts.get("checks") or [])[: limits["checks_max"]]]
    return {"reviews": reviews, "checks": checks, "behind": bool(facts.get("behind")),
            "conflicts": bool(facts.get("conflicts")), "unread": facts.get("unread"),
            "goes_into": _cut(facts.get("goes_into"), 200) or None}


def _for_target(facts: Dict[str, Any]) -> Dict[str, Any]:
    """Who asked for changes, not what they said: that is only in the prompt, which is screened."""
    return dict({k: v for k, v in facts.items() if k != "reviews"}, reviewers=[r["by"] for r in facts["reviews"]])


def _prompt(service, targets, facts) -> str:
    """The failures and the reviewers' words: what is new in this order, so what is screened.
    What each job was asked for was screened when it was added, and goes in its target."""
    words = service.config["fixes"]
    parts = [render_template(words["prompt_intro"], {"count": len(targets)})]
    for target in targets:
        part = [render_template(words["prompt_target"], target)]
        for review in facts[target["job"]]["reviews"]:
            part.append(render_template(words["prompt_review"], review))
            part += [render_template(words["prompt_comment"], dict(c, line=c["line"] or "-")) for c in review["comments"]]
        parts.append("\n\n".join(part))
    return _cut("\n\n".join(parts), service.limits["prompt_max"] - 1)


def start(service, caller, body: Any, repair: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """`POST /v1/fixes`. GitHub is asked outside any transaction; everything is checked again after. With a `repair`
    the service starts it by itself (merge_repair.py), and the trace says so and why."""
    from queue_service import merge_repair  # it starts fixes through here
    ids = _asked_for(service, body)
    words, reasons = service.config["fixes"], service.config["fixes"]["left_out"]
    facts: Dict[str, Dict[str, Any]] = {}
    with service.store.reading() as db:
        looked_at = [service._load(db, job_id) for job_id in ids]
        ready = [job for job in looked_at if not_fixable(db, job)[0] is None]
    seen = {job["id"]: job for job in ready}
    for_him = {job["id"] for job in ready if service.note_unfixable_merge(caller, job)}
    ready = [job for job in ready if job["id"] not in for_him]
    for job in ready:
        try:
            found = service.pull_request_host.merge_facts(job["pr_url"])
        except Exception as error:  # noqa: BLE001 - the session is told, and works from the refusal
            found = {"unread": str(error) or type(error).__name__}
        facts[job["id"]] = _clean_facts(found, words["limits"])

    now = service.clock()
    left_out: List[Dict[str, str]] = []

    def leave(job, key, **fields):
        left_out.append({"job": job["id"], "reason": render_template(reasons[key], dict(fields, repo=job["repo"]))})

    with service.store.transaction() as db:
        chosen = []
        for job_id in ids:
            job = service._load(db, job_id)
            problem, reason = not_fixable(db, job)
            if job_id in for_him:
                problem = "only_owner"
            elif problem is None and (job_id not in facts or any(job[name] != seen[job_id][name] for name in ("attempt", "round", "head_sha"))
                                      or repair and not merge_repair.still_holds(service, db, job, repair)):
                problem = "changed"
            if problem:
                leave(job, problem)
            else:
                chosen.append((job, reason))
        # The new commit has to come to life on the machine that will deliver it: one session for each of them.
        made = []
        for machine in dict.fromkeys(job["machine"] for job, _ in chosen):
            made.append(_one_fix(service, db, caller, machine, [one for one in chosen if one[0]["machine"] == machine], facts,
                                 left_out, now, repair))
        return {"jobs": [service._job_dict(fix, now) for fix in made],
                "handed": [job["id"] for job, _ in chosen], "left_out": left_out}


def _one_fix(service, db, caller, machine: str, chosen, facts, left_out, now: float, repair=None):
    words = service.config["fixes"]
    by_itself = {"automatic": True, "cause": repair["cause"]} if repair else {}
    targets = []
    for job, reason in chosen:
        targets.append({"n": len(targets) + 1, "job": job["id"], "title": job["title"], "repo": job["repo"],
                        "attempt": job["attempt"], "round": job["round"], "branch": job["branch"], "head_repo": job["head_repo"], "head_sha": job["head_sha"],
                        "base_branch": merge_watch.base_for(service.config, job["repo"], job["base_branch"]), "pr_url": job["pr_url"], "reason": reason,
                        "facts": _for_target(facts[job["id"]]), "order": _cut(job["prompt"], words["limits"]["order_max"])})
    title = words["title_one"] if len(targets) == 1 else words["title_many"]
    fix = service._insert_job(
        db, caller, now, status="queued", kind=KIND_FIX,
        title=render_template(title, {"count": len(targets), "title": targets[0]["title"]})[: service.limits["title_max"]],
        prompt=_prompt(service, targets, facts), repo=targets[0]["repo"], pin_machine=machine, targets=targets)
    service._record(db, caller, "job.enqueued", fix, now, summary_key="job.enqueued.fix" + (".automatic" if repair else ""),
                    detail={"status": fix["status"], "hold_exempt": True, "repo": fix["repo"], "base_branch": None,
                            "pin_machine": machine, "task_ref": None, "kind": KIND_FIX, "targets": [
                                {k: t[k] for k in ("n", "job", "head_sha", "pr_url", "reason")} for t in targets],
                            "left_out": left_out, **by_itself}, fields={"count": len(targets)})
    for target in targets:
        job = service._update(db, target["job"], now, fix_job=fix["id"])
        service._record(db, caller, "job.fix_started", job, now, summary_key="job.fix_started.automatic" if repair else None,
                        detail={"fix_job": fix["id"], "head_sha": target["head_sha"], "reason": target["reason"], **by_itself})
    return fix


def free(service, db, caller, fix, now: float, note: str) -> None:
    """The fix is over without an answer (failed or cancelled): its jobs are the owner's again."""
    for target in json.loads(fix["targets"] or "[]"):
        job = service._load(db, target["job"])
        if job["fix_job"] == fix["id"]:
            job = service._update(db, job["id"], now, fix_job=None, note=_cut(note, service.limits["note_max"] - 1))
            service._record(db, caller, "job.fix_ended", job, now,
                            detail={"fix_job": fix["id"], "result": UNCHANGED, "note": note})


def check_answers(service, fix, answers: Any) -> Dict[str, Dict[str, Any]]:
    """One entry per target, no more and no fewer. A worker cannot name another job through it."""
    wanted = [target["job"] for target in json.loads(fix["targets"] or "[]")]
    bad = service._bad("fixes", "fix_answers")
    if not isinstance(answers, list) or not all(isinstance(a, dict) for a in answers):
        raise bad
    if sorted(str(a.get("job")) for a in answers) != sorted(wanted):
        raise bad
    for answer in answers:
        base, sha = answer.get("base_branch"), answer.get("head_sha")
        if answer.get("result") not in RESULTS:
            raise bad
        if (answer["result"] == UPDATED) != validation.is_head_sha(sha):
            raise bad
        if base is not None and (answer["result"] != UPDATED
                                 or not validation.is_branch_name(base, service.limits["base_branch_max"])):
            raise bad
        service._text(answer, "note", service.limits["note_max"], required=False, single_line=False)
    return {answer["job"]: answer for answer in answers}


def settle(service, db, caller, fix, answers: Dict[str, Dict[str, Any]], detail: Dict[str, Any], now: float):
    """The session ended with an answer. A job that has a new result waits for the owner like after any run; its pull
    request stays on the old commit until they accept."""
    updated = 0
    words, targets = service.config["fixes"], json.loads(fix["targets"])
    claim = db.execute("SELECT detail FROM events WHERE job_id = ? AND kind = 'job.claimed' ORDER BY seq DESC LIMIT 1",
                       (fix["id"],)).fetchone()
    moves_base = bool(claim) and json.loads(claim["detail"]).get("fix_moves_base") is True
    for job_id, answer in answers.items():
        job = service._load(db, job_id)
        if job["fix_job"] != fix["id"] or job["status"] != PR_OPEN:
            continue
        named = answer.get("base_branch")
        if named and merge_watch.base_for(service.config, job["repo"], named) != named:
            answer = dict(answer, result=UNCHANGED, base_branch=None,
                          note=render_template(words["note_never_base"], {"base": named}))
        untried = False
        for target in targets:
            goes = target["facts"].get("goes_into")
            if target["job"] == job_id and answer["result"] == UNCHANGED and not moves_base \
                    and goes and goes != target["base_branch"]:
                untried = True  # it could not have moved it, so this was no try
                answer = dict(answer, note=words["note_older_worker"])
        changes: Dict[str, Any] = {"fix_job": None, "note": answer.get("note")}
        if answer["result"] == UPDATED:
            updated += 1
            made = results.require(db, job, answer["head_sha"])
            changes.update(results.on_job(made), status=IN_REVIEW)
            wanted = answer.get("base_branch") or merge_watch.base_for(service.config, job["repo"], job["base_branch"])
            if wanted != job["base_branch"]:
                changes["base_branch"] = wanted
        job = service._update(db, job_id, now, **changes)
        told = {"fix_job": fix["id"], "result": answer["result"], "note": answer.get("note"),
                "base_branch": job["base_branch"], "head_sha": job["head_sha"]}
        if untried:
            told["untried"] = True
        service._record(db, caller, "job.fix_ended", job, now, detail=told)
        if answer["result"] == UPDATED:
            service._record(db, caller, "run.ready", job, now, detail=dict(told, base_sha=made["base_sha"], change=results.change_of(made)))
            service._queue_plan_check(db, job, now)
    fix = service._update(db, fix["id"], now, status=HANDLED, lease_until=None)
    service._record(db, caller, "run.fixed", fix, now, detail=dict(detail, updated=updated, count=len(answers)))
    return fix
