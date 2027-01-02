"""Takes one accepted result out of this machine: as a branch in your own repo, or as a pull request (SPEC,
Results and delivery).

This is the only way out there is. It starts with a delivery the service hands over, which exists only once
somebody accepted that exact commit, and it takes the commit from the kept bundle, not from a folder an agent
could write. Nothing is ever forced. Doing a delivery again after its answer was lost finds what is already
there.

It runs beside the lanes, in a thread of its own and in no place: an accepted result must not wait for a long
run, nor for room or a sign-in it does not need. What agents wrote goes on GitHub as code blocks. An image in
them would load from any host when the page is viewed, carrying out whatever the agent had read.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any, Dict, List, Optional

from . import again, bundles, results
from .base_looks import BaseLooks
from .git_workspace import (JOB_BRANCH_PATTERN, SHA_PATTERN, GitError, PushRejected, is_safe_branch_name)
from .pull_requests import PullRequestError, as_code_block, as_code_span, is_pull_request_url
from .repos import github_slug_from_url, is_github, same_slug, ways_out
from .run_folder import RunFolder
from .service_client import ServiceError, ServiceUnreachable

log = logging.getLogger("lightkeeper.worker")
_JOB_ID = re.compile(r"^jb_[0-9a-f]{12}\Z")
BRANCH, WAYS = "branch", ("branch", "pull_request", "merge")


class NotDelivered(Exception):
    """With the key of the problem, which the service has words for, and what was seen."""

    def __init__(self, problem: str, reason: str):
        super().__init__(reason)
        self.problem = problem


class Withdrawn(Exception):
    """The service no longer has this delivery under way here: nothing more leaves, and nothing is reported."""


class Deliveries:
    def __init__(self, worker: Any):
        self.worker = worker
        self.config = worker.config
        self.at_work = False  # a worker that finishes waits for the delivery under way
        self.base_looks = BaseLooks(worker)
        self._unreachable = False
        self._gh_asked: Optional[float] = None
        self._gh_works = False

    def ways_out(self, held: List[str]) -> Dict[str, List[str]]:
        """What accepting a result can do here, for each repo this machine holds. gh is asked now and then, because
        somebody may sign in or out while the worker runs."""
        if any(is_github(slug) for slug in held) and (
                self._gh_asked is None or time.monotonic() - self._gh_asked > self.config["gh_check_seconds"]):
            self._gh_asked, self._gh_works = time.monotonic(), self.worker.pr_opener.available()
        return ways_out(held, self._gh_works)

    # --- the thread -----------------------------------------------------------------------

    def start(self, stopping: threading.Event) -> None:
        threading.Thread(target=self._run, args=(stopping,), daemon=True, name="deliveries").start()

    def _run(self, stopping: threading.Event) -> None:
        while not stopping.is_set():
            worked, self.at_work = False, True
            try:
                worked = self.run_one()
                if not worked:
                    self.base_looks.when_due()
            except Exception:  # noqa: BLE001 - one odd delivery must not end the thread
                log.exception("a delivery failed")
            finally:
                self.at_work = False
            if not worked:
                stopping.wait(self.config["delivery_poll_seconds"])

    def run_one(self) -> bool:
        """Ask for one accepted result and deliver it. True when there was one."""
        try:
            item = self.worker.client.claim_delivery().get("delivery")
        except (ServiceError, ServiceUnreachable) as error:
            if not self._unreachable:  # asked every few seconds: said once, not each time
                log.warning("could not ask for deliveries: %s", error)
            self._unreachable = True
            return False
        self._unreachable = False
        if not isinstance(item, dict) or not _JOB_ID.match(str(item.get("job_id"))):
            return False
        with self.worker.at_work.on(item["job_id"]):  # the housekeeping leaves its files alone
            self._deliver_and_report(item)
        self.worker.flush()
        return True

    def _deliver_and_report(self, item: Dict[str, Any]) -> None:
        job_id, head = item["job_id"], item.get("head_sha")
        lost, done = threading.Event(), threading.Event()
        renewing = threading.Thread(target=self._renew, args=(job_id, head, lost, done), daemon=True, name="delivery-lease")
        renewing.start()
        try:
            body = dict(deliver(self.worker, item, lost), outcome="delivered")
        except Withdrawn:
            self.worker.record("worker.error", job_id, step="delivery", reason=self.worker.reason("delivery_over"))
            return
        except NotDelivered as error:
            body = {"outcome": "failed", "problem": error.problem, "reason": self.worker._cut(str(error), "note_max_chars")}
        except Exception as error:  # noqa: BLE001 - it must be said, or the result waits for nothing
            log.exception("the delivery of %s failed inside the worker", job_id)
            body = {"outcome": "failed", "problem": "internal_error", "reason": "%s: %s" % (type(error).__name__, error)}
        finally:
            done.set()
            renewing.join()
        self.worker.flush()  # what was done lands before the service's record of it
        try:
            again.trying(lambda: self.worker.client.report_delivery(job_id, dict(body, head_sha=head)),
                         (ServiceUnreachable, ServiceError), self.config["network_retry_seconds"], self.worker._stopping.wait,
                         passing=lambda error: isinstance(error, ServiceUnreachable) or error.transient)
        except (ServiceUnreachable, ServiceError) as error:
            # Not kept: the lease runs out, the delivery is offered again, and doing it twice is harmless.
            self.worker.record("worker.error", job_id, step="delivery", reason=str(error))

    def _renew(self, job_id: str, head_sha: Any, lost: threading.Event, done: threading.Event) -> None:
        while not done.wait(self.config["lease_renew_seconds"]):
            try:
                self.worker.client.renew_delivery(job_id, head_sha)
            except ServiceError as error:
                if error.status in (401, 403, 404, 409):
                    lost.set()
                    return
            except ServiceUnreachable:
                pass  # the lease outlasts a few missed renewals


def deliver(worker: Any, item: Dict[str, Any], lost: threading.Event) -> Dict[str, Any]:
    """What the service is told: where it went, and the pull request."""
    refusals, git = worker.config["delivery_refusals"], worker.git

    def refuse(problem: str, **values: Any) -> NotDelivered:
        return NotDelivered(problem, refusals[problem].format(**values))
    head, base, branch = item.get("head_sha"), item.get("base_sha"), item.get("branch")
    if (not isinstance(item.get("attempt"), int) or branch != "lightkeeper/%s-%d" % (item["job_id"], item["attempt"])
            or not JOB_BRANCH_PATTERN.match(branch) or not SHA_PATTERN.match(str(head)) or not SHA_PATTERN.match(str(base))
            or item.get("how") not in WAYS or not is_safe_branch_name(item.get("base_branch"))):
        raise refuse("result_missing", reason=worker.reason("bad_delivery"))
    if not worker.repos.is_still_there(item.get("repo")):
        raise refuse("repo_gone", repo=item.get("repo"))
    person = worker.repos.folder(item["repo"])
    folder = RunFolder.for_job(worker.state_dir, item["job_id"], item["attempt"])
    kept = results.kept_result(folder.read_meta() if folder.exists() else {}, head)
    if kept is None or kept["base_sha"] != base or not bundles.path_of(folder.path, head).is_file():
        raise refuse("result_missing", reason=worker.reason("result_gone", head_sha=head))
    try:
        clone = worker.repos.clone(item["repo"])
        if not git.has_commit(clone, base):
            git.fetch(clone)
        if not git.has_commit(clone, base):
            raise refuse("base_missing", base_sha=base)
        with bundles.opened(git, clone, folder.path, head) as copy:
            touched = results.touched_ci_paths(worker, copy, head, base)
            if touched:
                raise refuse("result_missing", reason=worker.note("ci_config_changed", paths=", ".join(touched[:10])))
            if lost.is_set():
                raise Withdrawn()
            if item["how"] == BRANCH:
                return _as_branch(worker, item, person, copy, refuse)
            _push(worker, item, person, copy, refuse)
    except (GitError, OSError, ValueError) as error:
        raise refuse("result_missing", reason=error)
    if lost.is_set():
        raise Withdrawn()
    return {"where": item["repo"], "base_branch": item["base_branch"], "pr_url": _on_github(worker, item, folder, refuse)}


# --- as a branch in your own repo ---------------------------------------------------------------


def _as_branch(worker: Any, item: Dict[str, Any], person: str, copy: str, refuse: Any) -> Dict[str, Any]:
    """The one thing that is ever written into the person's own folder. The commits it stands on come along, when
    they have not fetched them yet."""
    git, ref, head = worker.git, "refs/heads/" + item["branch"], item["head_sha"]
    with git.changing(person):
        there = git.ref_sha(person, ref)
        if there is None:
            bundles.bring_as_branch(git, person, copy, item["branch"])
            there = git.ref_sha(person, ref)
            worker.record("worker.branch_made", item["job_id"], branch=item["branch"], head_sha=head, clone=person)
        if there != head:  # not an earlier delivery whose answer was lost
            raise refuse("branch_taken", where=person, branch=item["branch"])
    return {"where": person, "base_branch": item["base_branch"]}


# --- on GitHub ----------------------------------------------------------------------------------


def _push(worker: Any, item: Dict[str, Any], person: str, copy: str, refuse: Any) -> None:
    git, repo, fork = worker.git, item["repo"], item.get("head_repo")
    if not is_github(repo) or (fork is not None and (not is_github(fork) or same_slug(fork, repo))):
        raise refuse("not_github", repo=repo)
    elsewhere = [url for url in git.config_values(person, "remote.origin.pushurl")
                 if not same_slug(github_slug_from_url(url), repo)]
    if elsewhere and not fork:
        raise refuse("not_github", repo=repo)  # origin is written to somewhere else than the pull request would be
    if not worker.pr_opener.available():
        raise refuse("no_gh", machine=worker.machine_name)
    try:
        git.push(copy, item["head_sha"], item["branch"], worker.remote_for(person, fork), person)
    except PushRejected as error:
        raise refuse("push_rejected", branch=item["branch"], reason=error)
    except GitError as error:
        raise refuse("origin_silent" if again.is_passing(error) else "push_failed", reason=error)
    worker.record("worker.pushed", item["job_id"], branch=item["branch"], head_sha=item["head_sha"], round=item["round"],
                  remote=fork or "origin")


def _on_github(worker: Any, item: Dict[str, Any], folder: RunFolder, refuse: Any) -> str:
    try:
        return _update(worker, item, folder) if item.get("pr_url") else _open(worker, item)
    except (PullRequestError, ValueError) as error:
        raise refuse("pull_request_failed", branch=item["branch"], reason=error)


def _open(worker: Any, item: Dict[str, Any]) -> str:
    """Opened once. When GitHub gave no answer it is looked for before it is asked for again."""
    config, repo, base = worker.config, item["repo"], item["base_branch"]
    head_repo = item.get("head_repo") or repo

    def once() -> str:
        found = worker.pr_opener.find(repo, base, head_repo, item["branch"], item["head_sha"])
        return found or worker.pr_opener.create(
            repo, base, item["branch"], config["pr_title_template"].format(title=item["title"]),
            config["pr_body_template"].format(
                prompt=as_code_block(item["prompt"]), job_id=item["job_id"], attempt=item["attempt"], head_sha=item["head_sha"],
                task_ref=as_code_span(item.get("task_ref") or "none"), came_from=_came_from(config, item.get("origin")),
                summary=_words(worker, item["summary"])),
            head_owner=item["head_repo"].split("/")[0] if item.get("head_repo") else None)
    pr_url = again.trying(once, (PullRequestError,), config["network_retry_seconds"], worker._stopping.wait)
    if not is_pull_request_url(pr_url, repo):
        raise PullRequestError(worker.reason("gh_bad_url", url=pr_url, repo=repo))
    worker.record("worker.pr_created", item["job_id"], pr_url=pr_url, head_sha=item["head_sha"], base_branch=base,
                  branch=item["branch"])
    return pr_url


def _update(worker: Any, item: Dict[str, Any], folder: RunFolder) -> str:
    pr_url, config, opener = item["pr_url"], worker.config, worker.pr_opener
    if not is_pull_request_url(pr_url, item["repo"]):
        raise PullRequestError(worker.reason("no_pull_request", repo=item["repo"]))
    was = opener.base_of(pr_url)
    if was != item["base_branch"]:
        opener.set_base(pr_url, item["base_branch"])
        worker.record("worker.pr_base_changed", item["job_id"], pr_url=pr_url, base_branch=item["base_branch"], was=was)
    if folder.read_meta().get("commented_sha") == item["head_sha"]:
        return pr_url  # an earlier delivery whose answer was lost
    try:
        opener.comment(pr_url, config["pr_comment_template"].format(
            round=item["round"], head_sha=item["head_sha"], feedback=as_code_block(item.get("feedback") or "-"),
            summary=_words(worker, item["summary"])))
    except PullRequestError as error:  # the commit is there, and that is what was accepted
        worker.record("worker.error", item["job_id"], step="delivery", reason=str(error), pr_url=pr_url)
        return pr_url
    folder.update_meta(commented_sha=item["head_sha"])
    worker.record("worker.pr_commented", item["job_id"], pr_url=pr_url, head_sha=item["head_sha"], round=item["round"])
    return pr_url


def _words(worker: Any, summary: Optional[str]) -> str:
    return as_code_block(worker._cut(summary or worker.reason("no_summary"), "note_max_chars"))


def _came_from(config: Any, origin: Any) -> str:
    """A line of the pull request's table for a job from a brain dump, else nothing."""
    if not isinstance(origin, dict):
        return ""
    return config["pr_came_from"].get(origin.get("channel"), config["pr_came_from"]["other"]).format(
        where=as_code_span("%s, %s" % (origin.get("dump"), origin.get("idea"))))
