"""Opening and commenting on pull requests: the worker's GitHub boundary. Only worker/delivery.py
speaks through it for a result that was accepted. The one other thing asked is read-only: what is open or
lately merged in a repo, for a check before a run.

It depends on `PullRequestOpener`; `GhPullRequestOpener` is the real one, behind
which `gh` uses the worker's own credentials (runs never have any). Values from the
job are passed as `--flag=value` (so none can be read as an option), bodies go on stdin,
and gh runs in the worker's state dir, never inside a worktree a run could have prepared.
"""

from __future__ import annotations

import json
import re
import subprocess
from typing import Any, Dict, List, Optional

from .git_workspace import JOB_BRANCH_PATTERN, SHA_PATTERN, is_safe_branch_name
from .slugs import is_github


class PullRequestError(Exception):
    pass


_GITHUB_OWNER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")
_PULL_REQUEST_URL = re.compile(r"^https://github\.com/([^/]+/[^/]+)/pull/[1-9][0-9]*$")


def _longest_run(text: str, character: str) -> int:
    longest = current = 0
    for found in text:
        current = current + 1 if found == character else 0
        longest = max(longest, current)
    return longest


def as_code_block(text: str) -> str:
    """`text` as a fenced code block GitHub shows verbatim: no image loads, no link, no HTML.
    The fence is longer than any run of backticks in the text, so no line can close it."""
    fence = "`" * max(3, _longest_run(text, "`") + 1)
    return "%s\n%s\n%s" % (fence, text.rstrip("\r\n"), fence)


def as_code_span(text: str) -> str:
    """`text` on one line as a code span that is safe inside a table cell."""
    flat = " ".join(text.split()).replace("|", "\\|")
    ticks = "`" * (_longest_run(flat, "`") + 1)
    padding = " " if flat.startswith("`") or flat.endswith("`") else ""
    return "%s%s%s%s%s" % (ticks, padding, flat, padding, ticks)


def is_pull_request_url(url: object, repo: str) -> bool:
    """A pull request in `repo`. Owner and name compare case-blind, as GitHub and the
    service do: gh prints the canonical case, which a job need not use."""
    match = _PULL_REQUEST_URL.match(url) if isinstance(url, str) else None
    return match is not None and isinstance(repo, str) and match.group(1).lower() == repo.lower()


class PullRequestOpener:
    def available(self) -> bool:
        """Can this machine open a pull request? Asked on this machine only: GitHub hears nothing of it."""
        return False

    def base_of(self, pr_url: str) -> str:
        """The branch an open pull request goes into."""
        raise NotImplementedError

    def find(self, repo: str, base: str, head_repo: str, branch: str, sha: str) -> Optional[str]:
        """Recover a successful create whose response the worker never recorded."""
        return None

    def lately(self, repo: str, open_max: int, merged_max: int, title_max: int) -> List[Dict[str, Any]]:
        """The repo's open and lately merged pull requests, each `{"number", "title", "state", "base", "url"}`.
        Titles are other people's words: data, cut and on one line."""
        return []

    def create(self, repo: str, base: str, head: str, title: str, body: str,
               head_owner: Optional[str] = None) -> str:
        """Open a pull request; returns its URL. `head_owner` names the fork the head branch
        was pushed to; None means `repo` itself."""
        raise NotImplementedError

    def comment(self, pr_url: str, body: str) -> None:
        raise NotImplementedError

    def set_base(self, pr_url: str, base: str) -> None:
        """Point an open pull request at another base branch."""
        raise NotImplementedError


class GhPullRequestOpener(PullRequestOpener):
    def __init__(self, gh_bin: str, environment: Dict[str, str], cwd: str, timeout_seconds: float):
        self._gh_bin = gh_bin
        self._environment = environment
        self._cwd = cwd
        self._timeout = timeout_seconds

    def available(self) -> bool:
        try:
            # What it prints is a secret, so nobody reads it.
            return subprocess.run([self._gh_bin, "auth", "token", "--hostname=github.com"], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=self._cwd,
                                  env=self._environment, timeout=self._timeout).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def base_of(self, pr_url: str) -> str:
        if not _PULL_REQUEST_URL.match(pr_url or ""):
            raise ValueError("not a pull request URL")
        try:
            return str(json.loads(self._run(["pr", "view", "--json=baseRefName", "--", pr_url], ""))["baseRefName"])
        except (ValueError, KeyError, TypeError):
            raise PullRequestError("gh did not say which branch %s goes into" % pr_url)

    def _run(self, args, body: str) -> str:
        try:
            completed = subprocess.run([self._gh_bin] + args, input=body, capture_output=True, text=True,
                                       cwd=self._cwd, env=self._environment, timeout=self._timeout)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise PullRequestError("could not run gh: %s" % error)
        if completed.returncode != 0:
            raise PullRequestError("gh %s failed (%d): %s" % (" ".join(args[:2]), completed.returncode,
                                                              (completed.stderr or completed.stdout).strip()[-500:]))
        return completed.stdout

    def find(self, repo: str, base: str, head_repo: str, branch: str, sha: str) -> Optional[str]:
        if not (is_github(repo) and is_github(head_repo) and is_safe_branch_name(base)
                and JOB_BRANCH_PATTERN.fullmatch(branch) and SHA_PATTERN.fullmatch(sha)):
            raise ValueError("invalid pull request recovery identity")
        raw = self._run(["pr", "list", "--repo=" + repo, "--state=open", "--base=" + base,
                         "--head=" + branch, "--json=url,baseRefName,headRefName,headRefOid,"
                         "headRepository,headRepositoryOwner"], "")
        matches = []
        for item in json.loads(raw):
            owner = (item.get("headRepositoryOwner") or {}).get("login")
            name = (item.get("headRepository") or {}).get("name")
            if (item.get("headRefOid") == sha and item.get("baseRefName") == base
                    and item.get("headRefName") == branch and ("%s/%s" % (owner, name)).lower() == head_repo.lower()
                    and is_pull_request_url(item.get("url"), repo)):
                matches.append(item["url"])
        return matches[0] if len(matches) == 1 else None

    def lately(self, repo: str, open_max: int, merged_max: int, title_max: int) -> List[Dict[str, Any]]:
        if not is_github(repo):
            raise ValueError("refusing a repo that is not plain")
        found = []
        for state, most in (("open", open_max), ("merged", merged_max)):
            raw = self._run(["pr", "list", "--repo=" + repo, "--state=" + state, "--limit=%d" % most,
                             "--json=number,title,baseRefName,url"], "")
            try:
                found += [{"number": int(one["number"]), "title": " ".join(str(one["title"]).split())[:title_max],
                           "state": state, "base": str(one["baseRefName"])[:title_max], "url": str(one["url"])}
                          for one in json.loads(raw)]
            except (ValueError, KeyError, TypeError) as error:
                raise PullRequestError("gh pr list printed something else for %s" % repo) from error
        return found

    def create(self, repo: str, base: str, head: str, title: str, body: str,
               head_owner: Optional[str] = None) -> str:
        if not is_github(repo) or not is_safe_branch_name(base) or not JOB_BRANCH_PATTERN.match(head):
            raise ValueError("refusing a repo, base or head that is not plain")
        if head_owner is not None and not _GITHUB_OWNER.match(head_owner):
            raise ValueError("refusing a fork owner that is not a plain GitHub name")
        flat_title = " ".join(title.split())
        qualified_head = head if head_owner is None else "%s:%s" % (head_owner, head)
        output = self._run(["pr", "create", "--repo=" + repo, "--base=" + base, "--head=" + qualified_head,
                            "--title=" + flat_title, "--body-file=-"], body)
        for line in reversed(output.strip().splitlines()):
            if is_pull_request_url(line.strip(), repo):
                return line.strip()
        raise PullRequestError("gh pr create printed no pull request URL for %s" % repo)

    def comment(self, pr_url: str, body: str) -> None:
        if not re.match(r"^https://github\.com/[^/]+/[^/]+/pull/[1-9][0-9]*$", pr_url or ""):
            raise ValueError("not a pull request URL")
        self._run(["pr", "comment", "--body-file=-", "--", pr_url], body)

    def set_base(self, pr_url: str, base: str) -> None:
        if not _PULL_REQUEST_URL.match(pr_url or "") or not is_safe_branch_name(base):
            raise ValueError("refusing a pull request URL or a base branch that is not plain")
        # Not `gh pr edit`: it also reads the pull request's projects, which needs a scope it may lack.
        owner_repo, number = _PULL_REQUEST_URL.match(pr_url).group(1), pr_url.rsplit("/", 1)[1]
        self._run(["api", "--method=PATCH", "repos/%s/pulls/%s" % (owner_repo, number), "--raw-field=base=" + base], "")
