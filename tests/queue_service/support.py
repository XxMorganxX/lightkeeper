"""Shared fakes for the queue service tests: a clock that only moves when told, and a pull
request host that records every call instead of running `gh`."""
from __future__ import annotations

import dataclasses
import shutil
import tempfile
from typing import Dict, List, Optional, Tuple

from lightkeeper.settings import Settings
from queue_service import deliveries, results
from queue_service.config import load_config
from queue_service.jobs import JobService
from queue_service.owner_settings import OwnerSettings
from queue_service.pull_requests import PullRequestHost, PullRequestHostError, PullRequestState, PullRequestLook
from queue_service.store import Store
from queue_service.keys import Caller, KeyRegistry
from queue_service.task_sources import board
from queue_service.task_sources.routes import TaskSourceRoutes

START_TIME = 1_800_000_000.0
REPO = "octo/demo"
OTHER_REPO = "octo/tools"
SESSION_A = "123e4567-e89b-12d3-a456-426614174000"
SESSION_B = "223e4567-e89b-12d3-a456-426614174000"
SHA_1 = "1" * 40
SHA_2 = "2" * 40
BASE_SHA = "b" * 40


def result_of(job: dict, head_sha: str = SHA_1, **fields) -> dict:
    """What a worker hands in for a finished commit."""
    body = {"attempt": job["attempt"], "round": job["round"], "base_branch": job["base_branch"] or "main", "base_sha": BASE_SHA,
            "head_sha": head_sha, "title": job["title"], "message": job["title"], "summary": "Did the thing.", "remaining": [],
            "files": [{"path": "app.py", "added": 3, "removed": 1}], "sensitive_paths": [], "diff": "+new line\n",
            "diff_truncated": False}
    body.update(fields)
    return body


class FakeClock:
    def __init__(self, now: float = START_TIME) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakePullRequestHost(PullRequestHost):
    """Holds pull requests in memory, keyed by URL. Tests open them with `add`."""

    def __init__(self) -> None:
        self.pull_requests: Dict[str, PullRequestState] = {}
        self.calls: List[Tuple] = []
        self.fail_merge_with: Optional[str] = None
        self.fail_view_with: Optional[str] = None
        self.fail_close_with: Optional[str] = None
        # gh pr close --delete-branch can close the pull request and then fail on the branch.
        self.fail_branch_delete_after_close_with: Optional[str] = None
        self.fail_default_branch_with: Optional[str] = None
        self.fail_delete_branch_with: Optional[str] = None
        self.fail_branch_head_with: Optional[str] = None
        self.facts: Dict[str, dict] = {}  # what keeps a pull request from merging
        self.fail_facts_with: Optional[str] = None
        self.branch_heads: Dict[str, str] = {}  # branch -> its live head commit
        self.default_branches: Dict[str, str] = {}  # lowercased slug -> default branch; "main" if absent
        self.signed_in = True
        self.looks: Dict[str, dict] = {}  # url -> what a look says beside the state
        self.required: List[str] = []  # the checks every branch wants
        self.fail_look_with: Optional[str] = None
        self.not_green: Dict[str, str] = {}  # check name -> failed or pending, on every pull request
        self.fail_checks_with: Optional[str] = None

    def available(self) -> bool:
        return self.signed_in

    def add(self, url: str, head_branch: str, head_sha: str, state: str = "open", base_branch: str = "main",
            cross_repository: bool = False, head_repo: str = "") -> None:
        self.pull_requests[url] = PullRequestState(state=state, head_branch=head_branch, head_sha=head_sha,
                                                   base_branch=base_branch, cross_repository=cross_repository,
                                                   head_repo=head_repo)

    def view(self, pr_url: str) -> PullRequestState:
        self.calls.append(("view", pr_url))
        if self.fail_view_with:
            raise PullRequestHostError(self.fail_view_with)
        if pr_url not in self.pull_requests:
            raise PullRequestHostError("no such pull request")
        return self.pull_requests[pr_url]

    def merge(self, pr_url: str, head_sha: str, method: str, delete_branch: bool) -> None:
        self.calls.append(("merge", pr_url, head_sha, method, delete_branch))
        if self.fail_merge_with:
            raise PullRequestHostError(self.fail_merge_with)
        current = self.pull_requests[pr_url]
        self.pull_requests[pr_url] = dataclasses.replace(current, state="merged")

    def close(self, pr_url: str, comment: Optional[str], delete_branch: bool) -> None:
        self.calls.append(("close", pr_url, comment, delete_branch))
        if self.fail_close_with:
            raise PullRequestHostError(self.fail_close_with)
        current = self.pull_requests[pr_url]
        self.pull_requests[pr_url] = dataclasses.replace(current, state="closed")
        if delete_branch and self.fail_branch_delete_after_close_with:
            raise PullRequestHostError(self.fail_branch_delete_after_close_with)

    def default_branch(self, repo: str) -> str:
        self.calls.append(("default_branch", repo))
        if self.fail_default_branch_with:
            raise PullRequestHostError(self.fail_default_branch_with)
        return self.default_branches.get(repo.lower(), "main")

    def branch_head(self, repo: str, branch: str) -> str:
        self.calls.append(("branch_head", repo, branch))
        if self.fail_branch_head_with or branch not in self.branch_heads:
            raise PullRequestHostError(self.fail_branch_head_with or "no such branch")
        return self.branch_heads[branch]

    def merge_facts(self, pr_url: str) -> dict:
        self.calls.append(("merge_facts", pr_url))
        if self.fail_facts_with:
            raise PullRequestHostError(self.fail_facts_with)
        return self.facts.get(pr_url, {})

    def checks(self, pr_url: str) -> dict:
        self.calls.append(("checks", pr_url))
        if self.fail_checks_with:
            raise PullRequestHostError(self.fail_checks_with)
        current = self.pull_requests[pr_url]
        return {"state": current.state, "head_sha": current.head_sha,
                "checks": [{"name": name, "workflow": "ci", "state": state} for name, state in self.not_green.items()]}

    def look(self, pr_url: str) -> PullRequestLook:
        if self.fail_look_with:
            raise PullRequestHostError(self.fail_look_with)
        state = self.view(pr_url)
        found = dict({"checks": tuple((name, how) for name, how in self.not_green.items())}, **self.looks.get(pr_url, {}))
        return PullRequestLook(pull_request=state, **found)

    def required_checks(self, repo: str, branch: str) -> list:
        self.calls.append(("required_checks", repo, branch))
        return list(self.required)

    def delete_branch(self, repo: str, branch: str) -> None:
        self.calls.append(("delete_branch", repo, branch))
        if self.fail_delete_branch_with:
            raise PullRequestHostError(self.fail_delete_branch_with)

    def calls_named(self, name: str) -> List[Tuple]:
        return [call for call in self.calls if call[0] == name]


class ServiceFixture:
    """A JobService on a fresh temp state dir, with a fake clock and fake pull request host."""

    def __init__(self, config_overrides: Optional[dict] = None, settings: Optional[Settings] = None) -> None:
        self.state_dir = tempfile.mkdtemp(prefix="lk-service-test-")
        # The original API fixtures exercise pre-graph clients. Graph tests pass
        # a graph section explicitly.
        self.config = load_config({"graph": {"repos": []}, "preflight_mode": "off",
                                   "machine_preference": ["buildbox", "desk"], **(config_overrides or {})}, settings=settings)
        self.clock = FakeClock()
        self.host = FakePullRequestHost()
        self.store = Store(self.state_dir, self.config)
        self.keys = KeyRegistry(self.store, self.config, clock=self.clock)
        self.jobs = JobService(self.store, self.config, self.host, clock=self.clock, settings=OwnerSettings(settings))
        self.jobs.beside = lambda call: call()  # what a thread would do is done when the call returns
        self.jobs.sleep = lambda seconds: None  # and no test waits for GitHub
        self.sender = Caller("cli-sender", "sender", None)
        self.approver = Caller("ui-approver", "approver", None)
        self.reader = Caller("dash-reader", "reader", None)
        self.buildbox = Caller("worker-buildbox", "worker", "buildbox")
        self.desk = Caller("worker-desk", "worker", "desk")

    # ------------------------------------------------------------------ task sources

    @property
    def sources(self) -> TaskSourceRoutes:
        return TaskSourceRoutes(self.jobs)

    def source_key(self, source: str = "tracker") -> Caller:
        return Caller(source + "-key", "source", None, source, ("tasks", "results"), None, 1000)

    def offer(self, *refs: str, source: str = "tracker", **fields) -> Dict[str, str]:
        """Offers a task for each ref, as its source would, and answers {full ref: its revision}."""
        said = {"title": "Fix the thing", "repo": REPO, "outcome": "It works."}
        answer = self.sources.sync(self.source_key(source), source, {
            "tasks": [dict(said, ref=ref, **fields) for ref in refs]})
        assert not answer["refused"], answer
        with self.store.reading() as connection:
            return {"%s:%s" % (source, ref): board.revision(connection, "%s:%s" % (source, ref))["revision"] for ref in refs}

    def heartbeat(self, *repos: str) -> None:
        self.jobs.heartbeat(self.buildbox, {"state": "ready", "repos": list(repos) or [REPO]})

    def cleanup(self) -> None:
        shutil.rmtree(self.state_dir, ignore_errors=True)

    def add_job(self, **fields) -> dict:
        body = {"title": "Fix the thing", "prompt": "Please fix the thing.", "repo": REPO}
        body.update(fields)
        return self.jobs.add_job(self.sender, body)

    def add_released_job(self, **fields) -> dict:
        job = self.add_job(**fields)
        return self.jobs.release(self.approver, job["id"])

    def events(self, job_id: Optional[str] = None) -> List[dict]:
        return self.jobs.read_events(after=0, job_id=job_id, limit=1000)

    def event_kinds(self, job_id: Optional[str] = None) -> List[str]:
        return [event["kind"] for event in self.events(job_id)]

    def hand_in(self, worker: Caller, job_id: str, head_sha: str = SHA_1, run: Optional[dict] = None, **fields) -> dict:
        """The running job ends with this result."""
        job = self.jobs.get_job(job_id)
        results.put(self.jobs, worker, job_id, result_of(job, head_sha, **fields))
        body = {"outcome": "ready", "head_sha": head_sha}
        return self.jobs.report(worker, job_id, dict(body, run=run) if run else body)

    def run_to_review(self, worker: Caller, job_id: str, session_id: str = SESSION_A, head_sha: str = SHA_1, **fields) -> dict:
        """Claim (expected to return job_id), start and hand in a result."""
        claimed = self.jobs.claim(worker)
        assert claimed["job"] is not None and claimed["job"]["id"] == job_id, claimed
        self.jobs.start(worker, job_id, {"session_id": session_id, "branch": claimed["job"]["branch"]})
        return self.hand_in(worker, job_id, head_sha, **fields)

    def accept(self, job_id: str, how: str = "pull_request", **fields) -> dict:
        """The owner's yes, on a machine that can do both."""
        job = self.jobs.get_job(job_id)
        self.jobs.machine_ways.setdefault(job["machine"], {})[job["repo"].lower()] = ["branch", "pull_request"]
        return deliveries.accept(self.jobs, self.approver, job_id, dict({"head_sha": job["head_sha"], "how": how}, **fields))

    def deliver(self, worker: Caller, job_id: str, pr_number: int = 7) -> dict:
        """The worker takes the accepted result out."""
        item = deliveries.claim(self.jobs, worker)["delivery"]
        assert item is not None and item["job_id"] == job_id, item
        body = {"head_sha": item["head_sha"], "outcome": "delivered", "where": item["repo"], "base_branch": item["base_branch"]}
        if item["how"] != "branch":
            body["pr_url"] = item["pr_url"] or "https://github.com/{}/pull/{}".format(item["repo"], pr_number)
            self.host.add(body["pr_url"], item["branch"], item["head_sha"], base_branch=item["base_branch"],
                          cross_repository=bool(item["head_repo"]), head_repo=item["head_repo"] or "")
        return deliveries.report(self.jobs, worker, job_id, body)

    def accept_and_deliver(self, worker: Caller, job_id: str, how: str = "pull_request", pr_number: int = 7, **fields) -> dict:
        self.accept(job_id, how, **fields)
        return self.deliver(worker, job_id, pr_number)

    def press_merge(self, caller: Caller, job_id: str, body: Optional[dict] = None) -> dict:
        """Merge, at the commit the job has now unless the body names one."""
        return deliveries.merge(self.jobs, caller, job_id, dict({"head_sha": self.jobs.get_job(job_id)["head_sha"]}, **(body or {})))

    def run_to_pull_request(self, worker: Caller, job_id: str, session_id: str = SESSION_A, head_sha: str = SHA_1,
                            pr_number: int = 7) -> dict:
        """From the queue to an open pull request that was accepted."""
        self.run_to_review(worker, job_id, session_id, head_sha)
        return self.accept_and_deliver(worker, job_id, pr_number=pr_number)
