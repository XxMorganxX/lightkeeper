"""Accepting a result, and what the machine that has it then does with it (SPEC, Results and delivery).

This is the one gate between an agent's work and the world. `accept` names the exact commit and the way it is to go,
and only then is there anything for a worker to deliver. The machine that made the result asks for it, takes the
commit out, and says what came of it. A delivery is a state of the job and not a row of its own: its lease is the
job's, and its history is the trace. These functions take the JobService, as fixes.py's do.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from queue_service import (execution_graph as graph, fixes, merge_concerns, merge_repair, merge_watch, merge_when_green, modules, refresh, results,
                           review_gate, validation)
from queue_service.errors import ServiceError, missing_field, render_template
from queue_service.states import (BRANCH, DELIVERED, DELIVERING, IN_REVIEW, LANDED, MERGE, MERGED, MERGING, PR_OPEN,
                                  PULL_REQUEST, RESTING, WAYS, resting)
from queue_service.keys import SERVICE_CALLER
from queue_service.pull_requests import OPEN

FAILED, DONE = "failed", "delivered"


# --- what is possible ---------------------------------------------------------------------------


class HostReady:
    """Whether the host can merge, which takes a signed-in gh of its own. It is asked beside the calls: a read must
    never wait for gh."""

    def __init__(self, service: Any) -> None:
        self.service = service
        self.asked_at = service.clock()
        self.works = service.pull_request_host.available()

    def __bool__(self) -> bool:
        if self.service.clock() - self.asked_at > self.service.config["gh_check_seconds"]:
            self.asked_at = self.service.clock()
            self.service.beside(self.look)
        return self.works

    def look(self) -> None:
        self.works = self.service.pull_request_host.available()


def machine_ways(connection: sqlite3.Connection) -> Dict[str, Dict[str, List[str]]]:
    """What each machine last said it can do with a result, by repo."""
    return {row["machine"]: json.loads(row["deliveries"]) for row in connection.execute("SELECT machine, deliveries FROM workers")}


def check_ways(service: Any, given: Any, repos: List[str]) -> Dict[str, List[str]]:
    """The `deliveries` of a heartbeat. A machine that says nothing can deliver nothing."""
    if given is None:
        return {}
    if not isinstance(given, dict):
        raise service._bad("deliveries", "machine_ways")
    held = {repo.lower() for repo in repos}
    for repo, ways in given.items():
        if (not isinstance(repo, str) or not isinstance(ways, list)
                or not all(way in (BRANCH, PULL_REQUEST) for way in ways)):
            raise service._bad("deliveries", "machine_ways")
    return {repo.lower(): [way for way in (BRANCH, PULL_REQUEST) if way in ways] for repo, ways in given.items() if repo.lower() in held}


def is_local(repo: str) -> bool:
    """`local.<machine>/<folder>`: a repo that is not on GitHub. No GitHub owner has a dot in its name."""
    return repo.lower().startswith("local.")


def ways(service: Any, job: sqlite3.Row) -> List[Dict[str, Any]]:
    """Each way to accept this job's result, and why one of them is not to be had."""
    words, offered = service.config["delivery"]["reasons"], service.machine_ways.get(job["machine"], {}).get(job["repo"].lower(), [])
    fields = {"machine": job["machine"] or "-", "repo": job["repo"]}

    def way(how: str, problem: Optional[str]) -> Dict[str, Any]:
        return {"how": how, "ok": problem is None, "reason": None if problem is None else render_template(words[problem], fields)}
    over = "not_waiting" if job["status"] != IN_REVIEW else "being_fixed" if job["fix_job"] else None
    elsewhere = None if over else _built_elsewhere(service, job)
    if elsewhere:
        fields.update(base=elsewhere[0], expected=elsewhere[1])
    github = over or ("no_github" if is_local(job["repo"]) else "other_branch" if elsewhere else None if PULL_REQUEST in offered else "machine_cannot")
    return [way(BRANCH, over or ("has_pull_request" if job["pr_url"] else None if BRANCH in offered else "machine_silent")),
            way(PULL_REQUEST, github), way(MERGE, github or (None if service.host_ready else "host_cannot"))]


def _built_elsewhere(service: Any, job: sqlite3.Row) -> Optional[Tuple[str, str]]:
    """(the branch this result was built from, the one work for this repo goes into), when the settings say it must
    not be opened into the first: work made before they did."""
    if not service.config["base_branches"]:
        return None
    with service.store.reading() as connection:
        row = results.find(connection, job["id"], job["head_sha"])
    built = json.loads(row["body"])["base_branch"] if row else None
    if built is None:
        return None
    wanted = merge_watch.base_for(service.config, job["repo"], job["base_branch"])
    if wanted != job["base_branch"] and built != wanted:  # the rule moved the job after this was built
        return built, wanted
    allowed = merge_watch.base_for(service.config, job["repo"], built)
    return (built, allowed) if allowed != built else None


def can_deliver(service: Any, job: sqlite3.Row) -> List[str]:
    return [way["how"] for way in ways(service, job) if way["ok"]]


def read_result(service: Any, job_id: Any, head_sha: Optional[str]) -> Dict[str, Any]:
    """A result as it is shown before it is accepted, with what accepting it can do."""
    if head_sha is not None and not validation.is_head_sha(head_sha):
        raise ServiceError(400, "invalid_query", {"param": "head_sha"})
    with service.store.reading() as connection:
        job = service._load(connection, job_id)
        row = results.find(connection, job["id"], head_sha or job["head_sha"])
    if row is None:
        raise ServiceError(404, "no_result")
    settings = service.config["delivery"]
    default = next((how for repo, how in settings["repos"].items() if validation.same_repo(repo, job["repo"])), settings["default_how"])
    current = row["head_sha"] == job["head_sha"]
    return {"result": dict(json.loads(row["body"]), made_by_job=row["made_by_job"], sha256=row["sha256"], stored_at=row["stored_at"]),
            "branch": job["branch"], "current": current,
            "ways": ways(service, job) if current else [], "default_how": default}


# --- the owner: accept, take it back, merge ------------------------------------------------------------


def given_commit(service: Any, body: Dict[str, Any], job: sqlite3.Row) -> str:
    """Every press on a result names the commit it is about: what was read is what is accepted."""
    head = body.get("head_sha")
    if head is None:
        raise missing_field("head_sha")
    if not validation.is_head_sha(head):
        raise service._bad("head_sha", "head_sha")
    if head != job["head_sha"]:
        raise ServiceError(409, "stale_head_sha", {"expected": job["head_sha"], "given": head})
    return head


def refs_of(job: sqlite3.Row) -> List[str]:
    return [job["task_ref"]] if job["task_ref"] else json.loads(job["ticket_refs"] or "[]")


def given_refs(service: Any, connection: sqlite3.Connection, body: Dict[str, Any], job: sqlite3.Row, packet: Optional[Dict[str, Any]]) -> Optional[List[str]]:
    """The tasks the owner says are done with this work, or None when they did not say."""
    if body.get("refs") is None:
        return None
    if packet is not None:
        return review_gate.selected_refs(body, packet)
    refs = service._text_list(body, "refs", 0, service.config["research"]["limits"]["ticket_refs_max"], service.limits["task_ref_max"])
    if len(set(refs)) != len(refs) or not set(refs) <= set(refs_of(job)):
        raise service._bad("refs", "one_of_tickets")
    seen = body.get("changed_tasks_seen")
    seen = seen if isinstance(seen, dict) else {}
    unseen = sorted(ref for ref, now in graph.changed(connection, job, refs).items() if seen.get(ref) != now)
    if unseen:
        # Finishing it closes what it asks for now, so that has to be what you read.
        raise ServiceError(409, "changed_tasks_not_seen", {"refs": ", ".join(unseen)})
    return refs


def finished_refs(job: sqlite3.Row) -> List[str]:
    """The tasks this work finished, once it is where it was to go. Merged work finishes what it was made for, unless
    the owner said otherwise. A branch in your repo or an open pull request finishes only what you said: nobody knows
    what you do with it. A checked run finishes only what the owner ticked."""
    if job["status"] not in LANDED + (PR_OPEN,):
        return []
    if job["finishes"] is not None:
        return json.loads(job["finishes"])
    return refs_of(job) if job["status"] == MERGED and not job["graph_version"] else []


def finishing(connection: sqlite3.Connection, job: sqlite3.Row) -> List[str]:
    """`finished_refs`, as this work lands. A task that says something else now than the work was made for stays open,
    unless you named it after it changed."""
    refs = finished_refs(job)
    changed = graph.changed(connection, job, refs)
    if changed and job["finishes"] is not None:
        pressed = connection.execute("SELECT MAX(ts) FROM events WHERE job_id = ? AND attempt = ? AND kind IN ('job.accepted', 'job.approved')",
                                     (job["id"], job["attempt"])).fetchone()[0] or 0
        changed = {ref for ref in changed if modules.tasks_of(connection, ref).revision(connection, ref)["changed_at"] > pressed}
    return [ref for ref in refs if ref not in changed]


def _changes_seen(connection: sqlite3.Connection, body: Dict[str, Any], job: sqlite3.Row, packet: Optional[Dict[str, Any]],
                  refs: Optional[List[str]]) -> Dict[str, Any]:
    """The tasks that changed under this work, in the version the owner says they have read."""
    changed = packet["changed_tasks"] if packet else graph.changed(connection, job, refs or [])
    return {"changed_tasks_seen": changed} if changed and body.get("changed_tasks_seen") else {}


def accept(service: Any, caller: Any, job_id: Any, body: Any) -> Dict[str, Any]:
    body, now = service._require_object(body), service.clock()
    how = body.get("how")
    if how is None:
        raise missing_field("how")
    if how not in WAYS:
        raise service._bad("how", "one_of", values=", ".join(WAYS))
    # Accepting it to be merged asks for a reason over what the run itself said. There is no pull request yet whose
    # checks could be read: they are read when it is open, before the merge.
    looked_at, merge_anyway, moved = None, None, False
    if how == MERGE:
        with service.store.reading() as connection:
            job = service._load(connection, job_id)
            if job["status"] == IN_REVIEW and not job["fix_job"] and body.get("head_sha") == job["head_sha"] \
                    and next(way for way in ways(service, job) if way["how"] == how)["ok"]:
                looked_at = job
        if looked_at is not None:
            merge_anyway = merge_concerns.require_reason(service, looked_at, body.get("merge_anyway"))
            moved = looked_at["graph_version"] and refresh.base_moved(service, looked_at)
    with service.store.transaction() as connection:
        job = service._load(connection, job_id)
        service._require_status(job, [IN_REVIEW])
        fixes.require_free(job)
        head = given_commit(service, body, job)
        way = next(way for way in ways(service, job) if way["how"] == how)
        if not way["ok"]:
            raise ServiceError(409, "cannot_deliver", {"reason": way["reason"]})
        if how == MERGE and not _as_looked_at(looked_at, job):
            raise ServiceError(409, "merge_not_checked")
        packet = review_gate.authorize(connection, job, now, service.config["graph"], caller, "accept", body, how) \
            if job["graph_version"] else None
        refs = given_refs(service, connection, body, job, packet)
        fork = job["head_repo"] or (service._fork_for(job["repo"]) if how != BRANCH else None)
        job = service._update(connection, job["id"], now, status=DELIVERING, how=how, lease_until=None, head_repo=fork, note=None,
                              finishes=json.dumps(refs) if refs is not None else None)
        online = connection.execute("SELECT 1 FROM workers WHERE machine = ? AND last_seen >= ?", (
            job["machine"], now - service.config["worker_offline_after_seconds"])).fetchone() is not None
        service._record(connection, caller, "job.accepted", job, now, summary_key="job.accepted" if online else "job.accepted.waits",
                        detail={"head_sha": head, "how": how, "machine": job["machine"], "machine_online": online, "refs": refs,
                                **({"merge_anyway": merge_anyway} if merge_anyway else {}),
                                **_changes_seen(connection, body, job, packet, refs)},
                        fields={"how_words": service.config["delivery"]["how_words"][how]})
        if moved and not (refs and _changes_seen(connection, body, job, packet, refs)):
            # Put on the branch first: GitHub's checks would run twice otherwise, once for a commit that cannot land.
            waiting = service._update(connection, job["id"], now, status=resting(job))
            if refresh.possible(service.config, connection, waiting) and not graph.changed(connection, waiting) \
                    and not refresh.ahead(service, connection, waiting):
                job = refresh.start(service, connection, waiting, now, ["base_moved"], asked=True)
            else:
                job = service._update(connection, job["id"], now, status=DELIVERING)
        return service._job_dict(job, now)


def withdraw(service: Any, caller: Any, job_id: Any, body: Any) -> Dict[str, Any]:
    """Taken back while no machine has begun with it. After that nobody can say what has already left. A merge that
    waits for GitHub's checks is called off the same way."""
    service._require_object(body if body is not None else {})
    now = service.clock()
    with service.store.transaction() as connection:
        job = service._load(connection, job_id)
        if merge_when_green.waiting(service.config, connection, job) is not None or (
                job["status"] == PR_OPEN and merge_repair.in_line(service, connection, job) is not None):
            # It is on GitHub and stays there. Only the merge that waits for the checks is taken back.
            service._record(connection, caller, "job.merge_called_off", job, now,
                            detail={"head_sha": job["head_sha"], "pr_url": job["pr_url"]})
            return service._with_changed_tasks(connection, job, service._job_dict(job, now))
        service._require_status(job, [DELIVERING])
        if job["lease_until"] is not None:
            raise ServiceError(409, "delivery_under_way", {"machine": job["machine"]})
        job = service._update(connection, job["id"], now, status=resting(job), finishes=None)
        service._record(connection, caller, "job.delivery_withdrawn", job, now, detail={"head_sha": job["head_sha"], "how": job["how"]})
        return service._job_dict(job, now)


def merge(service: Any, caller: Any, job_id: Any, body: Any) -> Dict[str, Any]:
    """Merges the open pull request of a result that was accepted, at exactly the commit the press names."""
    body = service._require_object(body if body is not None else {})
    # The owner says that the branch the pull request goes into, or went into, is the right one.
    accepted_base = body.get("base_branch")
    if accepted_base is not None and not validation.is_branch_name(accepted_base, service.limits["base_branch_max"]):
        raise service._bad("base_branch", "branch")
    # What is wrong with it, asked of GitHub outside any transaction. A press that is refused for another reason is
    # refused below, as it always was.
    with service.store.reading() as connection:
        looked_at = service._load(connection, job_id)
    merge_anyway = stop = None
    checked = looked_at["status"] == PR_OPEN and not looked_at["fix_job"] and body.get("head_sha") == looked_at["head_sha"]
    if checked:
        # What GitHub would refuse is refused below, in words. It needs no reason, as it will not merge.
        stop = merge_watch.before_merge(service, dict(looked_at, base_branch=accepted_base or looked_at["base_branch"]))
    if checked and stop is None:
        merge_anyway = merge_concerns.require_reason(service, looked_at, body.get("merge_anyway"))
    now = service.clock()
    # Step 1 of 3: the press itself, recorded before anything is changed on GitHub.
    with service.store.transaction() as connection:
        job = service._load(connection, job_id)
        service._require_status(job, [PR_OPEN])
        fixes.require_free(job)
        detail = {"pr_url": job["pr_url"], "head_sha": given_commit(service, body, job)}
        if not checked or not _as_looked_at(looked_at, job):  # what was read is about another state of it
            raise ServiceError(409, "merge_not_checked")
        if merge_anyway:
            detail["merge_anyway"] = merge_anyway
        packet = None
        if job["graph_version"]:
            packet = review_gate.authorize(connection, job, now, service.config["graph"], caller, "merge", body, MERGE)
            if accepted_base is not None:
                raise ServiceError(409, "graph_base_fixed")
        elif accepted_base is not None:
            detail.update(accepted_base=accepted_base, previous_base=job["base_branch"])
            job = service._update(connection, job["id"], now, base_branch=accepted_base)
        else:
            base = merge_watch.base_for(service.config, job["repo"], job["base_branch"])
            if base != job["base_branch"]:
                detail.update(base_branch=base, previous_base=job["base_branch"])
                job = service._update(connection, job["id"], now, base_branch=base)
        refs = given_refs(service, connection, body, job, packet)
        detail.update(_changes_seen(connection, body, job, packet, refs))
        job = service._update(connection, job["id"], now, status=MERGING, note=None,
                              finishes=job["finishes"] if refs is None else json.dumps(refs))
        service._record(connection, caller, "job.approved", job, now, detail=dict(detail, refs=refs))
    service.merges_under_way.add(job["id"])
    try:
        return service.carry_out_merge(caller, job["id"], raise_on_failure=True, stop=stop)
    except ServiceError as error:
        done = merge_repair.after_refusal(service, job["id"]) if error.code == "merge_failed" else None
        now_is = service.get_job(job["id"])
        if now_is.get("refresh") or now_is.get("lands_in_turn"):
            return now_is  # the press holds: it lands once it is on the branch as it is now
        if done is None:
            raise
        raise ServiceError(error.status, error.code, {"reason": "%s %s" % (error.details["reason"], done)},
                           job=service.get_job(job["id"]))
    finally:
        service.merges_under_way.discard(job["id"])


def _as_looked_at(looked_at: Optional[sqlite3.Row], job: sqlite3.Row) -> bool:
    """Whether what was read for a merge is still about this very job."""
    return looked_at is not None and all(looked_at[name] == job[name] for name in ("status", "attempt", "round", "head_sha", "pr_url"))


def merge_after_delivery(service: Any, job_id: str) -> None:
    service.merges_under_way.add(job_id)
    try:
        _merge_delivered(service, job_id)
    finally:
        service.merges_under_way.discard(job_id)
    merge_repair.after_refusal(service, job_id)


def _merge_delivered(service: Any, job_id: str) -> None:
    """The merge that follows a delivery. No press was about this pull request's checks, so one that failed, or that
    cannot be read, leaves it open: merging it then takes your press on Merge, with a reason. While they only have to
    finish, the merge waits for them (merge_when_green.py). GitHub lists
    the checks of a new commit a little after it gets it, so they are read only after that while."""
    service.sleep(service.config["merge_concerns"]["settle_seconds"])
    with service.store.reading() as connection:
        job = service._load(connection, job_id)
    if job["status"] != MERGING:
        return
    concerns = merge_concerns.of_checks(service, job, by_itself=True)
    if not concerns:
        service.carry_out_merge(SERVICE_CALLER, job_id)
        return
    waits = merge_when_green.only_running(concerns) and service.config["merge_when_green"]["automatic"]
    problem = service.merge_problem(merge_concerns.summary(service, concerns),
                                    merge_when_green.CHECKS_RUNNING if waits else merge_concerns.NEEDS_REASON, state=OPEN)
    service._record_merge_result(SERVICE_CALLER, job, problem, raise_on_failure=False)


# --- the worker: take it, and say what came of it -----------------------------------------------


def claim(service: Any, caller: Any) -> Dict[str, Any]:
    """The oldest accepted result of this machine that nobody is delivering. It takes no place and needs no room, no
    sign-in and no proof: no agent runs for it. One whose lease ran out is given again, and doing it twice is harmless."""
    now = service.clock()
    with service.store.transaction() as connection:
        job = connection.execute("SELECT * FROM jobs WHERE status = ? AND machine = ? AND (lease_until IS NULL OR lease_until < ?)"
                                 " ORDER BY updated_at, rowid LIMIT 1", (DELIVERING, caller.machine, now)).fetchone()
        if job is None:
            return {"delivery": None}
        row = results.find(connection, job["id"], job["head_sha"])
        result, again = json.loads(row["body"]), job["lease_until"] is not None
        job = service._update(connection, job["id"], now, lease_until=now + service.config["lease_seconds"])
        service._record(connection, caller, "job.delivery_started", job, now,
                        detail={"head_sha": job["head_sha"], "how": job["how"], "again": again})
        # What is published is what was on the page: it comes from the stored result, not from the job.
        return {"delivery": {
            "job_id": job["id"], "attempt": job["attempt"], "round": row["round"], "repo": job["repo"], "head_repo": job["head_repo"],
            "branch": job["branch"], "how": job["how"], "base_branch": result["base_branch"], "base_sha": result["base_sha"],
            "head_sha": job["head_sha"], "delivered_sha": job["delivered_sha"], "pr_url": job["pr_url"], "title": result["title"],
            "summary": result["summary"], "feedback": results.feedback_of(connection, job, row), "prompt": job["prompt"],
            "task_ref": job["task_ref"], "origin": json.loads(job["origin"]) if job["origin"] else None,
            "lease_until": job["lease_until"]}}


def _under_way(service: Any, connection: sqlite3.Connection, caller: Any, job_id: Any, body: Dict[str, Any]) -> Tuple[sqlite3.Row, bool]:
    """(the job, whether this machine is delivering this very commit now)."""
    job = service._load(connection, job_id)
    service._require_owner(connection, caller, job)
    head = body.get("head_sha")
    if not validation.is_head_sha(head):
        raise service._bad("head_sha", "head_sha")
    if head != job["head_sha"]:
        raise ServiceError(409, "stale_head_sha", {"expected": job["head_sha"], "given": head})
    return job, job["status"] == DELIVERING and job["lease_until"] is not None


def renew(service: Any, caller: Any, job_id: Any, body: Any) -> Dict[str, Any]:
    body, now = service._require_object(body), service.clock()
    with service.store.transaction() as connection:
        job, under_way = _under_way(service, connection, caller, job_id, body)
        if not under_way:
            raise ServiceError(409, "wrong_state", {"status": job["status"], "expected": DELIVERING})
        job = service._update(connection, job["id"], now, lease_until=now + service.config["lease_seconds"])
        return {"lease_until": job["lease_until"]}


def report(service: Any, caller: Any, job_id: Any, body: Any) -> Dict[str, Any]:
    body, now = service._require_object(body), service.clock()
    outcome = body.get("outcome")
    if outcome not in (DONE, FAILED):
        raise service._bad("outcome", "one_of", values=", ".join((DONE, FAILED)))
    with service.store.transaction() as connection:
        job, under_way = _under_way(service, connection, caller, job_id, body)
        if not under_way:
            # The answer was lost and it says so again: this very commit was taken in, one way or the other.
            if outcome == DONE and job["delivered_sha"] == job["head_sha"] or outcome == FAILED and job["status"] in RESTING:
                return service._job_dict(job, now)
            raise ServiceError(409, "wrong_state", {"status": job["status"], "expected": DELIVERING})
        if outcome == FAILED:
            job = _not_delivered(service, connection, caller, job, body, now)
        else:
            job = _delivered(service, connection, caller, job, body, now)
        answer = service._job_dict(job, now)
    if answer["status"] == MERGING:
        # On its own: GitHub can take longer than the worker waits for an answer. When this process ends in the
        # middle, settle_merging_jobs asks what happened at the next start.
        service.beside(lambda: merge_after_delivery(service, answer["id"]))
    return answer


def _delivered(service: Any, connection: sqlite3.Connection, caller: Any, job: sqlite3.Row, body: Dict[str, Any], now: float) -> sqlite3.Row:
    where = service._text(body, "where", service.limits["note_max"], required=True, single_line=True)
    pr_url, how = body.get("pr_url"), job["how"]
    if how == BRANCH:
        if pr_url is not None:
            raise service._bad("pr_url", "pr_url")
    elif not validation.pr_url_belongs_to_repo(pr_url, job["repo"]):
        # The pull request must be inside the job's repo, and stay the same one.
        raise service._bad("pr_url", "pr_url_repo", repo=job["repo"])
    elif job["pr_url"] is not None and pr_url != job["pr_url"]:
        raise ServiceError(409, "pr_url_mismatch", {"expected": job["pr_url"]})
    job = service._update(connection, job["id"], now, delivered_sha=job["head_sha"], lease_until=None, pr_url=pr_url or job["pr_url"],
                          status={BRANCH: DELIVERED, PULL_REQUEST: PR_OPEN, MERGE: MERGING}[how])
    refs = finishing(connection, job)
    if refs != finished_refs(job):
        job = service._update(connection, job["id"], now, finishes=json.dumps(refs))
    service._record(connection, caller, "job.delivered", job, now, summary_key="job.delivered." + how, detail={
        "how": how, "where": where, "pr_url": job["pr_url"], "head_sha": job["head_sha"], "branch": job["branch"],
        "refs": refs})
    service._finish_tasks(connection, caller, job, refs, now)
    if how == PULL_REQUEST:
        # That word is used up. What the merge finishes is said with the merge, or is everything it was made for.
        job = service._update(connection, job["id"], now, finishes=None)
    if how != MERGE:
        service._queue_plan_check(connection, job, now)  # it may have waited for this to end
    return job


def _not_delivered(service: Any, connection: sqlite3.Connection, caller: Any, job: sqlite3.Row, body: Dict[str, Any], now: float) -> sqlite3.Row:
    problem = body.get("problem")
    if not validation.is_single_line_text(problem, 1, 60):
        raise service._bad("problem", "single_line", min=1, max=60)
    reason = service._text(body, "reason", service.limits["note_max"], required=True, single_line=False)
    job = service._update(connection, job["id"], now, status=resting(job), lease_until=None, note=reason, finishes=None)
    service._record(connection, caller, "job.delivery_failed", job, now, detail={
        "problem": problem, "reason": reason, "how": job["how"], "head_sha": job["head_sha"]})
    service._queue_plan_check(connection, job, now)
    return job
