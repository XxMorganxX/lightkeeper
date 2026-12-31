"""The GitHub boundary. The rules talk to `PullRequestHost`; only `GhPullRequestHost` knows gh.

gh is always run with an argument list (never a shell), every value is bound to its flag with
`--flag=value`, and the URL comes after `--`, so no value can be read as an option. URLs,
commit ids and repo slugs are re-checked here too, as a second line behind the API's validation.

gh runs in the service's state dir with git discovery stopped there and no inherited GIT_*
variables. `gh pr merge|close --delete-branch` also deletes the branch locally (and can switch
away from it) when gh runs inside a checkout that has it; outside any checkout it only touches
GitHub.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from queue_service import validation

OPEN = "open"
CLOSED = "closed"
MERGED = "merged"

_GH_STATES = {"OPEN": OPEN, "CLOSED": CLOSED, "MERGED": MERGED}
_MERGE_METHOD_FLAGS = {"squash": "--squash", "merge": "--merge", "rebase": "--rebase"}
_CHECK_FIELDS = "state,headRefOid,statusCheckRollup,latestReviews"
_UNFINISHED = ("PENDING", "EXPECTED")  # a commit status; a check run says so by having no conclusion
_FACT_FIELDS = "latestReviews,statusCheckRollup,mergeable,mergeStateStatus,baseRefName"
# Whose review may reach a session: GitHub's word for the repo's own people.
_INSIDERS = ("OWNER", "MEMBER", "COLLABORATOR")
_ACTIONS_RUN = re.compile(r"/actions/runs/(\d+)")
_ACTIONS_JOB = re.compile(r"/actions/runs/\d+/job/(\d+)")
# GitHub's note on a job that it did not run at all, such as when the account's payment failed.
_NOT_STARTED = re.compile(r"^The job was not started")
_NOTES_READ_MAX = 5  # one call to GitHub for each failed check
_GREEN = ("SUCCESS", "NEUTRAL", "SKIPPED")
_VIEW_FIELDS = "state,headRefName,headRefOid,mergedAt,baseRefName,isCrossRepository,headRepository,headRepositoryOwner"
_LOOK_FIELDS = _VIEW_FIELDS + ",isDraft,mergeable,mergeStateStatus,reviewDecision,latestReviews,statusCheckRollup,mergedBy"
# The only branches the service ever deletes itself: a job's, as the branch template makes them.
_JOB_BRANCH = re.compile(r"^lightkeeper/jb_[0-9a-f]{12}-[1-9][0-9]*$")
_REPO_SLUG_MAX = 140
_BRANCH_MAX = 200

# GitHub credential shapes, scrubbed from anything gh prints before it can reach an error,
# a log or the trace.
_GITHUB_TOKEN_PATTERN = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")


@dataclass(frozen=True)
class PullRequestState:
    state: str  # open | closed | merged
    head_branch: str
    head_sha: str
    base_branch: str = ""
    cross_repository: bool = False  # the head branch lives in a fork, not in the pull request's repo
    head_repo: str = ""  # owner/name of the repo the head branch lives in; "" when GitHub no longer has it


@dataclass(frozen=True)
class PullRequestLook:
    """One read of all that decides whether a pull request can merge."""
    pull_request: PullRequestState
    conflicts: Optional[bool] = False  # None while GitHub is still working it out
    blocked: bool = False  # the branch's rules do not allow the merge now
    draft: bool = False
    behind: bool = False  # GitHub says the branch has to be brought up to date before it may merge
    changes_requested: bool = False  # by a review the branch's rules require
    review_required: bool = False
    reviewers: Tuple[str, ...] = ()  # the repo's own people who ask for changes
    checks: Tuple[Tuple[str, str], ...] = ()  # (name, "green", "failed" or "pending")
    merged_by: str = ""


class PullRequestHostError(Exception):
    pass


class PullRequestHost:
    """What the service needs from wherever pull requests live."""

    def available(self) -> bool:
        """Whether this machine can merge at all. Asked here only: GitHub hears nothing of it."""
        return False

    def view(self, pr_url: str) -> PullRequestState:
        raise NotImplementedError

    def look(self, pr_url: str) -> PullRequestLook:
        raise NotImplementedError

    def required_checks(self, repo: str, branch: str) -> List[str]:
        """The names of the checks the branch's rules want before a merge into it."""
        raise NotImplementedError

    def merge(self, pr_url: str, head_sha: str, method: str, delete_branch: bool) -> None:
        raise NotImplementedError

    def close(self, pr_url: str, comment: Optional[str], delete_branch: bool) -> None:
        raise NotImplementedError

    def default_branch(self, repo: str) -> str:
        raise NotImplementedError

    def branch_head(self, repo: str, branch: str) -> str:
        """The commit the branch is at now. A pull request's own base commit is no substitute:
        GitHub freezes it at the last push to the pull request."""
        raise NotImplementedError

    def merge_facts(self, pr_url: str) -> Dict:
        """What keeps a pull request from merging: `reviews` that ask for changes, each
        `{"by", "said", "comments": [{"path", "line", "said"}]}`, `checks` that are not green,
        `behind` its base, in `conflicts` with it, and the branch it `goes_into`."""
        raise NotImplementedError

    def checks(self, pr_url: str) -> Dict:
        """How the checks went: the pull request's `state` and `head_sha`, and in `checks` those that are not
        green, each `{"name", "workflow", "state": "failed" or "pending"}`, with `not_started` when GitHub never ran it. `reviewers` are the repo's own people who
        ask for changes."""
        raise NotImplementedError

    def delete_branch(self, repo: str, branch: str) -> None:
        """Delete a job's branch in `repo`, a fork that gh's own --delete-branch skips."""
        raise NotImplementedError


def _verdict(check: Dict) -> Optional[str]:
    """None when it is green."""
    verdict = check.get("conclusion") or check.get("state")
    return None if verdict in _GREEN else ("pending" if not verdict or verdict in _UNFINISHED else "failed")


def _not_green(rollup: List[Dict]) -> List[Dict]:
    """One entry for each name that has a check that is not green. A check replaces an earlier one only when both are
    of one run and it began after the other ended, as an attempt made again does: two runs, or two jobs beside each
    other, may share a name, and a red one of them must not be hidden. What cannot be told apart all counts."""
    runs: Dict[tuple, List[Dict]] = {}
    for number, check in enumerate(rollup):
        url = check.get("detailsUrl") or check.get("targetUrl") or ""
        run = _ACTIONS_RUN.search(url)
        name = (check.get("workflowName") or "", check.get("name") or check.get("context") or "-")
        runs.setdefault(name + (run.group(1) if run else url or number,), []).append(check)
    found: Dict[tuple, str] = {}
    for (workflow, name, _run), attempts in runs.items():
        for state in [_verdict(check) for check in attempts if not _made_again(check, attempts)]:
            if state and found.get((workflow, name)) != "failed":
                found[(workflow, name)] = state
    return [{"name": name, "workflow": workflow, "state": state} for (workflow, name), state in found.items()]


def _asking_for_changes(reviews: Optional[List[Dict]]) -> List[str]:
    return [(review.get("author") or {}).get("login") or "-" for review in reviews or []
            if review["state"] == "CHANGES_REQUESTED" and review["authorAssociation"] in _INSIDERS]


def _every_check(rollup: List[Dict]) -> Tuple[Tuple[str, str], ...]:
    """(name, how it went) for every check, green ones too. A name with one that is not green is not green."""
    not_green = [(check["name"], check["state"]) for check in _not_green(rollup)]
    said = {name for name, _state in not_green}
    names = dict.fromkeys(check.get("name") or check.get("context") or "-" for check in rollup)
    return tuple(not_green + [(name, "green") for name in names if name not in said])


def _made_again(check: Dict, attempts: List[Dict]) -> bool:
    # One that has not finished counts: it may carry no real times. ISO times sort as text.
    ended = check.get("completedAt")
    return bool(ended) and _verdict(check) != "pending" and any(
        other is not check and (other.get("startedAt") or "") >= ended for other in attempts)


def _head_repo(data: Dict) -> str:
    owner, repo = data.get("headRepositoryOwner"), data.get("headRepository")
    login = owner.get("login") if isinstance(owner, dict) else None
    name = repo.get("name") if isinstance(repo, dict) else None
    return "%s/%s" % (login, name) if isinstance(login, str) and isinstance(name, str) else ""


# How gh and the network say that GitHub did not answer, as opposed to refusing.
NO_ANSWER = re.compile(
    r"timed out|timeout|time-out|could not resolve host|no such host|connection (?:reset|refused|closed)|error connecting"
    r"|failed to connect|unexpected EOF|TLS handshake|network is (?:unreachable|down)|temporar(?:y|ily)"
    r"|HTTP 5\d\d|HTTP 429|rate limit|something went wrong|try the merge again", re.I)


def no_answer(reason: str) -> bool:
    return NO_ANSWER.search(reason) is not None


def scrub_secrets(text: str) -> str:
    return _GITHUB_TOKEN_PATTERN.sub("[redacted]", text)


def _require_pull_request_url(pr_url: str) -> None:
    if validation.pull_request_repo(pr_url) is None:
        raise ValueError("not a GitHub pull request URL")


class GhPullRequestHost(PullRequestHost):
    def __init__(self, gh_bin: str, timeout_seconds: float, error_max_chars: int, messages: Dict[str, str],
                 working_dir: str, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> None:
        self.gh_bin = gh_bin
        self.working_dir = os.path.abspath(working_dir)
        self.messages = messages
        self.timeout_seconds = timeout_seconds
        self.error_max_chars = error_max_chars
        self.runner = runner

    def _run(self, arguments: List[str]) -> str:
        argv = [self.gh_bin] + arguments
        environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        environment["GH_PROMPT_DISABLED"] = "1"
        environment["GH_NO_UPDATE_NOTIFIER"] = "1"
        environment["GIT_CEILING_DIRECTORIES"] = os.path.dirname(self.working_dir)
        try:
            completed = self.runner(argv, capture_output=True, text=True, timeout=self.timeout_seconds,
                                    env=environment, stdin=subprocess.DEVNULL, check=False,
                                    cwd=self.working_dir)
        except subprocess.TimeoutExpired:
            raise PullRequestHostError(self.messages["timeout"].format(seconds=self.timeout_seconds))
        except OSError as error:
            raise PullRequestHostError(self.messages["not_runnable"].format(
                reason=error.strerror or type(error).__name__))
        if completed.returncode != 0:
            message = scrub_secrets((completed.stderr or completed.stdout or "").strip())
            raise PullRequestHostError(self.messages["exited"].format(
                code=completed.returncode, output=message[: self.error_max_chars]))
        return completed.stdout or ""

    def available(self) -> bool:
        try:
            # What it prints is a secret, so nobody reads it.
            return self.runner([self.gh_bin, "auth", "token", "--hostname=github.com"], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=self.timeout_seconds,
                               check=False, cwd=self.working_dir).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def view(self, pr_url: str) -> PullRequestState:
        _require_pull_request_url(pr_url)
        return self._state_of(self._run(["pr", "view", "--json=" + _VIEW_FIELDS, "--", pr_url]))

    def _state_of(self, output: str) -> PullRequestState:
        try:
            data = json.loads(output)
            state = _GH_STATES[data["state"]]
            head_branch = data["headRefName"]
            head_sha = data["headRefOid"]
            base_branch = data["baseRefName"]
            cross_repository = data["isCrossRepository"]
            head_repo = _head_repo(data)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise PullRequestHostError(self.messages["bad_output"])
        if not all(isinstance(value, str) for value in (head_branch, head_sha, base_branch)):
            raise PullRequestHostError(self.messages["bad_output"])
        if not isinstance(cross_repository, bool):
            raise PullRequestHostError(self.messages["bad_output"])
        return PullRequestState(state=state, head_branch=head_branch, head_sha=head_sha, base_branch=base_branch,
                                cross_repository=cross_repository, head_repo=head_repo)

    def look(self, pr_url: str) -> PullRequestLook:
        _require_pull_request_url(pr_url)
        output = self._run(["pr", "view", "--json=" + _LOOK_FIELDS, "--", pr_url])
        state = self._state_of(output)
        try:
            data = json.loads(output)
            return PullRequestLook(
                pull_request=state,
                conflicts={"CONFLICTING": True, "MERGEABLE": False}.get(data["mergeable"]),
                blocked=data["mergeStateStatus"] == "BLOCKED", draft=data["isDraft"] is True,
                behind=data["mergeStateStatus"] == "BEHIND",
                changes_requested=data["reviewDecision"] == "CHANGES_REQUESTED",
                review_required=data["reviewDecision"] == "REVIEW_REQUIRED",
                reviewers=tuple(_asking_for_changes(data["latestReviews"])),
                checks=_every_check(data["statusCheckRollup"] or []),
                merged_by=(data.get("mergedBy") or {}).get("login") or "")
        except (ValueError, KeyError, TypeError, AttributeError):
            raise PullRequestHostError(self.messages["bad_output"])

    def required_checks(self, repo: str, branch: str) -> List[str]:
        if not validation.is_repo_slug(repo, _REPO_SLUG_MAX) or not validation.is_branch_name(branch, _BRANCH_MAX):
            raise ValueError("refusing a repo that is not a slug or a branch name that is not one")
        output = self._run(["api", "repos/%s/rules/branches/%s?per_page=100" % (repo, branch)])
        try:
            names = [check["context"] for rule in json.loads(output) if rule["type"] == "required_status_checks"
                     for check in rule["parameters"]["required_status_checks"]]
        except (ValueError, KeyError, TypeError):
            raise PullRequestHostError(self.messages["bad_output"])
        if not all(isinstance(name, str) for name in names):
            raise PullRequestHostError(self.messages["bad_output"])
        return list(dict.fromkeys(names))

    def merge(self, pr_url: str, head_sha: str, method: str, delete_branch: bool) -> None:
        _require_pull_request_url(pr_url)
        if not validation.is_head_sha(head_sha):
            raise ValueError("head_sha must be 40 lowercase hex characters")
        if method not in _MERGE_METHOD_FLAGS:
            raise ValueError("unknown merge method")
        arguments = ["pr", "merge", _MERGE_METHOD_FLAGS[method], "--match-head-commit=" + head_sha]
        if delete_branch:
            arguments.append("--delete-branch")
        self._run(arguments + ["--", pr_url])

    def close(self, pr_url: str, comment: Optional[str], delete_branch: bool) -> None:
        _require_pull_request_url(pr_url)
        arguments = ["pr", "close"]
        if comment:
            arguments.append("--comment=" + comment)
        if delete_branch:
            arguments.append("--delete-branch")  # a bare flag: it takes no value
        self._run(arguments + ["--", pr_url])

    def default_branch(self, repo: str) -> str:
        if not validation.is_repo_slug(repo, _REPO_SLUG_MAX):
            raise ValueError("not a GitHub repo slug")
        output = self._run(["repo", "view", "--json=defaultBranchRef", "--", repo])
        try:
            name = json.loads(output)["defaultBranchRef"]["name"]
        except (ValueError, KeyError, TypeError):
            raise PullRequestHostError(self.messages["bad_repo_output"])
        if not isinstance(name, str) or not name:
            raise PullRequestHostError(self.messages["bad_repo_output"])
        return name

    def branch_head(self, repo: str, branch: str) -> str:
        if (not validation.is_repo_slug(repo, _REPO_SLUG_MAX) or not validation.is_branch_name(branch, _BRANCH_MAX)):
            raise ValueError("refusing a repo that is not a slug or a branch name that is not one")
        output = self._run(["api", "repos/%s/git/ref/heads/%s" % (repo, branch)])
        try:
            data = json.loads(output)
            name, sha = data["ref"], data["object"]["sha"]
        except (ValueError, KeyError, TypeError):
            raise PullRequestHostError(self.messages["bad_branch_output"])
        if name != "refs/heads/" + branch or not validation.is_head_sha(sha):
            raise PullRequestHostError(self.messages["bad_branch_output"])
        return sha

    def merge_facts(self, pr_url: str) -> Dict:
        _require_pull_request_url(pr_url)
        try:
            data = json.loads(self._run(["pr", "view", "--json=" + _FACT_FIELDS, "--", pr_url]))
            reviews = [{"by": review["author"]["login"], "said": review["body"], "comments": []}
                       for review in data["latestReviews"] if review["state"] == "CHANGES_REQUESTED"
                       and review["authorAssociation"] in _INSIDERS]
            checks = [{"name": check.get("name") or check.get("context") or "-", "state": state}
                      for check in data["statusCheckRollup"] or []
                      for state in [check.get("conclusion") or check.get("state") or check.get("status") or "-"]
                      if state not in _GREEN]
            facts = {"reviews": reviews, "checks": checks, "behind": data["mergeStateStatus"] == "BEHIND",
                     "conflicts": data["mergeable"] == "CONFLICTING", "goes_into": data.get("baseRefName")}
            by_reviewer = {review["by"]: review for review in reviews}
            if by_reviewer:
                number = pr_url.rsplit("/", 1)[1]
                path = "repos/%s/pulls/%s/comments?per_page=100" % (validation.pull_request_repo(pr_url), number)
                for comment in json.loads(self._run(["api", path])):
                    review = by_reviewer.get((comment.get("user") or {}).get("login"))
                    if review is not None:
                        review["comments"].append({"path": comment["path"], "line": comment.get("line"),
                                                   "said": comment["body"]})
        except (ValueError, KeyError, TypeError, AttributeError):
            raise PullRequestHostError(self.messages["bad_output"])
        return facts

    def checks(self, pr_url: str) -> Dict:
        _require_pull_request_url(pr_url)
        try:
            data = json.loads(self._run(["pr", "view", "--json=" + _CHECK_FIELDS, "--", pr_url]))
            rollup = data["statusCheckRollup"] or []
            checks = _not_green(rollup)
            for check in [one for one in checks if one["state"] == "failed"][:_NOTES_READ_MAX]:
                why = self._not_started(pr_url, check, rollup)
                if why:
                    check["not_started"] = why
            return {"state": _GH_STATES[data["state"]], "head_sha": data["headRefOid"], "checks": checks,
                    "reviewers": _asking_for_changes(data.get("latestReviews"))}
        except (ValueError, KeyError, TypeError, AttributeError):
            raise PullRequestHostError(self.messages["bad_output"])

    def _not_started(self, pr_url: str, check: Dict, rollup: List[Dict]) -> Optional[str]:
        """GitHub's word on why a red check never ran, or None. What cannot be read leaves it a failed check."""
        jobs = [_ACTIONS_JOB.search(one.get("detailsUrl") or "") for one in rollup
                if one.get("name") == check["name"] and _verdict(one) == "failed"]
        if not jobs or not jobs[-1]:
            return None
        path = "repos/%s/check-runs/%s/annotations" % (validation.pull_request_repo(pr_url), jobs[-1].group(1))
        try:
            return next((note["message"] for note in json.loads(self._run(["api", path]))
                         if _NOT_STARTED.match(note["message"])), None)
        except (PullRequestHostError, ValueError, KeyError, TypeError):
            return None

    def delete_branch(self, repo: str, branch: str) -> None:
        if not validation.is_repo_slug(repo, _REPO_SLUG_MAX) or not _JOB_BRANCH.match(branch or ""):
            raise ValueError("refusing a repo that is not a slug or a branch that is not a job's")
        self._run(["api", "--method=DELETE", "repos/%s/git/refs/heads/%s" % (repo, branch)])
