"""What stands in the way of a merge, found before Merge is pressed (SPEC, Results and delivery).

A *look* is one read of a pull request on GitHub. A *stop* is something it found that a merge cannot get past.
The latest look at the commit a job has is kept, so that every reader has it. It is a copy of what GitHub said,
never the record of what happened: that is the trace. These functions take the JobService, as fixes.py's do, ask
GitHub outside any transaction, and only ever read there.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Mapping, Optional, Sequence

from queue_service import results, review_gate
from queue_service.errors import render_template
from queue_service.pull_requests import MERGED, OPEN, PullRequestLook
from queue_service.states import PR_OPEN

SCHEMA = """
CREATE TABLE IF NOT EXISTS pull_request_looks (
    job_id TEXT PRIMARY KEY,
    attempt INTEGER NOT NULL,
    head_sha TEXT NOT NULL,
    looked_at REAL,
    stops TEXT NOT NULL DEFAULT '[]',
    since REAL,
    silent_since REAL,
    problem TEXT
);
"""

Stop = Dict[str, Any]

# In the order they are dealt with: the first one a job has is the one its row speaks of.
KINDS = ("closed", "new_commits", "conflicts", "other_base", "behind", "base_moved", "changes_requested", "checks_failed",
         "checks_missing", "review_required", "draft", "refused", "checks_pending")
# A session can put these right on the job's own branch.
FIXABLE = frozenset(("conflicts", "other_base", "behind", "changes_requested", "checks_failed"))
# A checked run starts over for these: its result is bound to the commit it was verified on.
RUN_AGAIN = frozenset(("new_commits", "conflicts", "behind", "base_moved"))
# What GitHub itself would refuse for, which Merge says before it calls. `checks_pending` is left to the merge, which
# has its own words for checks that are still running.
_OF_GITHUB = frozenset(("conflicts", "behind", "changes_requested", "checks_failed", "checks_missing", "review_required", "draft",
                        "refused"))
# After these a pull request may look different, so the next look is soon.
NEWS = frozenset(("job.delivered", "job.merged", "job.fix_ended"))


def base_for(config: Mapping[str, Any], repo: str, asked: Optional[str]) -> Optional[str]:
    """The branch work goes into: what was asked, unless the settings say otherwise for this repository."""
    rule = next((rule for listed, rule in config["base_branches"].items() if listed.lower() == repo.lower()), None)
    return rule["branch"] if rule and (asked is None or asked in rule.get("never", [])) else asked


class Asked:
    """What one pass has already asked GitHub about a branch or a repo."""

    def __init__(self, host: Any) -> None:
        self.host, self.known = host, {}

    def __call__(self, name: str, *arguments: str) -> Any:
        key = (name,) + arguments
        if key not in self.known:
            self.known[key] = getattr(self.host, name)(*arguments)
        return self.known[key]


def _stop(service: Any, kind: str, **fields: Any) -> Stop:
    return {"kind": kind, "text": render_template(service.config["pull_request_look"]["stops"][kind], fields)}


def _named(service: Any, names: Sequence[str]) -> str:
    most = service.config["merge_concerns"]["names_shown"]
    return ", ".join(names[:most]) + (", …" if len(names) > most else "")


def _of_github(service: Any, job: Any, look: PullRequestLook, ask: Asked) -> List[Stop]:
    """Why GitHub would refuse this open pull request, in our words and not in those of its API."""
    base = look.pull_request.base_branch
    found = []
    if look.conflicts:
        found.append(_stop(service, "conflicts", base=base))
    if look.behind:
        found.append(_stop(service, "behind", base=base))
    if look.changes_requested:
        found.append(_stop(service, "changes_requested", names=_named(service, look.reviewers) or "A reviewer"))
    if look.review_required:
        found.append(_stop(service, "review_required"))
    if look.draft:
        found.append(_stop(service, "draft"))
    if look.blocked:
        try:
            required = ask("required_checks", job["repo"], base)
        except Exception:  # noqa: BLE001 - a branch whose rules cannot be read still says that it is blocked
            required = []
        went: Dict[str, str] = {}
        for name, state in look.checks:  # two workflows can share a check's name: the worse one counts
            went[name] = max(state, went.get(name, state), key=("green", "pending", "failed").index)
        for kind, state in (("checks_failed", "failed"), ("checks_missing", None), ("checks_pending", "pending")):
            names = [name for name in required if went.get(name) == state]
            if names:
                found.append(_stop(service, kind, names=_named(service, names)))
        if not found:
            found.append(_stop(service, "refused", base=base))
    return found


def verified_base(service: Any, job: Any) -> Optional[str]:
    """The commit of the base branch that a checked run's accepted result was verified on."""
    with service.store.reading() as db:
        receipt = review_gate.latest(db, job, "merge", "accept")
    return json.loads(receipt["body"])["verified_base"] if receipt else None


def stops_of(service: Any, job: Any, look: PullRequestLook, ask: Asked) -> List[Stop]:
    """Everything that stops this job's merge, the first to deal with first. A merged one has no stops: what became
    of it is recorded, not kept here."""
    state = look.pull_request
    if state.state == MERGED:
        return []
    if state.state != OPEN:
        return [_stop(service, "closed")]
    base = service.expected_base(job, ask)
    found = _of_github(service, job, look, ask)
    if state.head_sha != job["head_sha"]:
        with service.store.reading() as db:
            ours = results.find(db, job["id"], state.head_sha)
        if ours is None:  # an earlier result of this job means only that GitHub is behind
            found.append(_stop(service, "new_commits"))
    if state.base_branch != base:
        found.append(dict(_stop(service, "other_base", base=state.base_branch, expected=base), base=state.base_branch, expected=base))
    elif job["graph_version"]:
        verified = verified_base(service, job)
        if verified and ask("branch_head", job["repo"], base) != verified:
            found.append(_stop(service, "base_moved", base=base))
    from queue_service import refresh  # here, as the store reads this file before there are callers
    if refresh.fits([one["kind"] for one in found]):
        with service.store.reading() as db:
            if refresh.possible(service.config, db, job):  # a merge gets past these without anything from the owner
                found = [dict(one, by_itself=True) if one["kind"] in refresh.CAUSES else one for one in found]
    return sorted(found, key=lambda one: KINDS.index(one["kind"]))


def look_at(service: Any, job: Any, retry: bool = False) -> PullRequestLook:
    """One read. GitHub works out conflicts when asked and says so on a later read, which a press waits for."""
    found = service.pull_request_host.look(job["pr_url"])
    for seconds in service.config["merge_retry_seconds"] if retry else []:
        if found.conflicts is not None or found.pull_request.state != OPEN:
            break
        service.sleep(seconds)
        found = service.pull_request_host.look(job["pr_url"])
    return found


def unchanged(service: Any, db: sqlite3.Connection, job: Any) -> bool:
    """Whether nothing happened to the job since it was read."""
    now = service._load(db, job["id"])
    return all(now[name] == job[name] for name in ("status", "attempt", "round", "head_sha", "pr_url", "fix_job", "base_branch"))


def keep(service: Any, job: Any, look: PullRequestLook, ask: Asked) -> bool:
    """Keeps what a look found. True the first time GitHub has not yet said whether it conflicts: worth one more look."""
    if look.pull_request.state == MERGED:
        forget(service, job)
        return False
    stops = stops_of(service, job, look, ask)
    working = look.pull_request.state == OPEN and look.conflicts is None
    with service.store.transaction() as db:
        if not unchanged(service, db, job):
            return False
        now, before = service.clock(), kept(db, job)
        if working and before:  # a conflict that was known stays known until GitHub says otherwise
            stops = sorted(stops + [one for one in before["stops"] if one["kind"] == "conflicts"],
                           key=lambda one: KINDS.index(one["kind"]))
        first = [one["kind"] for one in stops[:1]]
        # `since` is when its first stop was first seen, so that a stop does not look new at every look.
        since = before["since"] if before and first == [one["kind"] for one in before["stops"][:1]] else now
        db.execute("INSERT OR REPLACE INTO pull_request_looks (job_id, attempt, head_sha, looked_at, stops, since)"
                   " VALUES (?, ?, ?, ?, ?, ?)", (job["id"], job["attempt"], job["head_sha"], now, json.dumps(stops), since))
    return working and before is None


def read(service: Any, job: Any) -> List[Stop]:
    """Looks now, keeps it, and answers the stops. Raises when GitHub does not answer."""
    look, ask = look_at(service, job, retry=True), Asked(service.pull_request_host)
    keep(service, job, look, ask)
    return stops_of(service, job, look, ask)


def before_merge(service: Any, job: Any) -> Optional[Stop]:
    """The stop that GitHub would refuse this merge for, or None. What cannot be read stops nothing here: GitHub
    still judges the merge itself. Anything Lightkeeper checks for itself is left to the merge."""
    try:
        stops = read(service, job)
    except Exception:  # noqa: BLE001
        return None
    if any(one["kind"] not in _OF_GITHUB | {"checks_pending"} for one in stops):
        return None
    return next((one for one in stops if one["kind"] in _OF_GITHUB), None)


def kept(db: sqlite3.Connection, job: Any) -> Optional[Dict[str, Any]]:
    """`merge_look` of a job with an open pull request: the latest look at the commit it has."""
    if job["status"] != PR_OPEN or not job["pr_url"]:
        return None
    row = db.execute("SELECT * FROM pull_request_looks WHERE job_id = ? AND attempt = ? AND head_sha = ? AND looked_at IS NOT NULL",
                     (job["id"], job["attempt"], job["head_sha"])).fetchone()
    return {"looked_at": row["looked_at"], "since": row["since"], "stops": json.loads(row["stops"])} if row else None


def _stops_kept(db: sqlite3.Connection, job: Any) -> List[Stop]:
    look = kept(db, job)
    return look["stops"] if look else []


def fixable_reason(db: sqlite3.Connection, job: Any) -> Optional[str]:
    """What a session is to put right, when that is known without a failed merge."""
    return " ".join(one["text"] for one in _stops_kept(db, job) if one["kind"] in FIXABLE) or None


def may_run_again(db: sqlite3.Connection, job: Any) -> bool:
    """A checked run whose result can no longer be merged starts over."""
    return bool(job["graph_version"]) and any(one["kind"] in RUN_AGAIN for one in _stops_kept(db, job))


def forget(service: Any, job: Any) -> None:
    """A merged pull request has no stops. One kept from before would hide what became of it."""
    with service.store.transaction() as db:
        db.execute("DELETE FROM pull_request_looks WHERE job_id = ?", (job["id"],))


def forget_old(service: Any) -> None:
    """An old look must not stand for how things are now, as when gh has been signed out since."""
    with service.store.transaction() as db:
        db.execute("UPDATE pull_request_looks SET looked_at = NULL, stops = '[]', since = NULL WHERE looked_at < ?",
                   (service.clock() - service.config["pull_request_look"]["stale_after_seconds"],))


def keep_silence(service: Any, job: Any, problem: str) -> None:
    with service.store.transaction() as db:
        if not unchanged(service, db, job):
            return
        db.execute("INSERT OR IGNORE INTO pull_request_looks (job_id, attempt, head_sha) VALUES (?, ?, ?)",
                   (job["id"], job["attempt"], job["head_sha"]))
        db.execute("UPDATE pull_request_looks SET silent_since = COALESCE(silent_since, ?), problem = ? WHERE job_id = ?",
                   (service.clock(), problem, job["id"]))


def silence(db: sqlite3.Connection, settings: Mapping[str, Any], now: float) -> Optional[Dict[str, Any]]:
    """The pull requests GitHub has not answered about for a while, as one trouble."""
    rows = db.execute("SELECT l.silent_since, l.problem FROM pull_request_looks l JOIN jobs j ON j.id = l.job_id"
                      " WHERE j.status = ? AND j.attempt = l.attempt AND l.silent_since < ? ORDER BY l.silent_since",
                      (PR_OPEN, now - settings["silent_after_seconds"])).fetchall()
    return {"at": rows[0]["silent_since"], "why": rows[0]["problem"], "count": len(rows)} if rows else None
