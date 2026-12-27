"""What a scout session may see (SPEC, Scouts): which folder a scout may point
at, which projects in it are picked, and the copy of one that the session reads.

A session never gets the live folder. It gets a copy made here: the tracked files of one commit,
read out of git's object store, or the plain files of a folder that is not a repo. Names that look
like secrets, links and oversized files are left out by code, so nothing rests on the agent
choosing not to look.
"""

from __future__ import annotations

import fnmatch
import os
import stat
import time
from typing import Any, Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

from .config import WorkerConfig
from .git_workspace import Git, GitError
from .held_repos import HeldRepos
from .repos import github_slug_from_url


class SnapshotError(Exception):
    """The folder cannot be looked at, with the reason in plain words."""


class Project:
    """One candidate: where it is, what was measured, and whether it was chosen."""

    def __init__(self, name: str, folder: Optional[str], is_repo: bool = False, repo: Optional[str] = None):
        self.name = name
        self.folder = folder
        self.is_repo = is_repo
        self.repo = repo
        self.sha: Optional[str] = None
        # The repo the commit is read from: the folder itself, or the worker's own clone.
        self.read_from = folder
        self.active_days = 0
        self.commits = 0
        self.last_commit: Optional[int] = None
        self.chosen = False
        self.reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {key: getattr(self, key) for key in ("name", "repo", "sha", "active_days", "commits", "last_commit",
                                                    "chosen", "reason")}


def _inside(directory: str, path: str) -> bool:
    return path == directory or path.startswith(directory.rstrip(os.sep) + os.sep)


def resolve_folder(path: str, roots: Sequence[str], config: WorkerConfig) -> str:
    """The real folder behind a scout's path. It must lie inside a folder this machine allows,
    links followed, and must neither hold nor sit in one that every run is denied."""
    real = os.path.realpath(os.path.expanduser(path))
    if not os.path.isdir(real):
        raise SnapshotError(config["scout_problems"]["no_folder"].format(path=path))
    allowed = [root for root in (os.path.realpath(os.path.expanduser(root)) for root in roots) if _inside(root, real)]
    if not allowed:
        raise SnapshotError(config["scout_problems"]["outside_roots"].format(path=path, roots=", ".join(roots)))
    for denied in list(config["denied_read_paths"]) + list(config["own_folders"]):
        denied = os.path.realpath(os.path.expanduser(denied))
        # The folders themselves are denied to every session, and stay so: only this code reads them,
        # because the machine names them. A denied folder further in than the root is refused all the same.
        if any(_inside(denied, root) for root in allowed):
            continue
        if _inside(denied, real) or _inside(real, denied):
            raise SnapshotError(config["scout_problems"]["denied"].format(path=path))
    return real


# --- picking projects --------------------------------------------------------------------


def _find_repos(folder: str, config: WorkerConfig, exclude: Sequence[str]) -> List[Tuple[str, str]]:
    """(name, path) of each repo up to `scout_survey_depth` folders down. A repo is not searched
    for more repos, and a `.git` file (an extra worktree, a submodule) is not a project."""
    skip = {name.lower() for name in list(exclude) + list(config["scout_skip_folders"])}
    found: List[Tuple[str, str]] = []

    def look(directory: str, depth: int) -> None:
        try:
            entries = sorted(os.scandir(directory), key=lambda entry: entry.name)
        except OSError:
            return
        for entry in entries:
            if entry.name.startswith(".") or entry.name.lower() in skip or not entry.is_dir(follow_symlinks=False):
                continue
            git_path = os.path.join(entry.path, ".git")
            if os.path.lexists(git_path):
                if os.path.isdir(git_path) and not os.path.islink(git_path):
                    found.append((os.path.relpath(entry.path, folder), entry.path))
            elif depth > 1:
                look(entry.path, depth - 1)

    look(folder, config["scout_survey_depth"])
    return found


def _measure(project: Project, git: Git, active_days: int) -> None:
    """The days and commits of whoever this repo's git config says the owner is. Others' commits do
    not count, so a busy project they only cloned is not one of theirs."""
    names, emails = git.config_values(project.folder, "user.name"), git.config_values(project.folder, "user.email")
    days = set()
    for stamp, name, email in git.commits_since(project.folder, time.time() - active_days * 86400):
        if name in names or email in emails:
            project.commits += 1
            days.add(time.strftime("%Y-%m-%d", time.localtime(stamp)))
            project.last_commit = max(project.last_commit or 0, stamp)
    project.active_days = len(days)


def _pin(project: Project, git: Git, held: HeldRepos) -> None:
    """The commit to read: where a job would start, if this machine holds the repo; else what the
    folder already has. The owner's checkout is never fetched into."""
    if held.spelled(project.repo) is not None:
        try:
            clone = held.clone(project.repo)
            git.fetch(clone)
            project.sha = git.remote_branch_sha(clone, git.default_branch(clone))
            project.read_from = clone
            return
        except (GitError, ValueError):
            pass  # offline, or the clone is broken: the folder's own copy still answers
    project.sha = git.local_default_sha(project.folder)


def _name_there(folder: str, git: Git, held: HeldRepos) -> Optional[str]:
    """What a repo is called: as this machine holds it, else on GitHub."""
    return held.slug_at(folder) or github_slug_from_url(git.origin_url(folder))


def held_project(repo: str, git: Git, held: HeldRepos, config: WorkerConfig) -> Project:
    """The one project of a run that names its repo: this machine's own clone, freshly
    fetched. An old copy would be better than none, so a failed fetch reads what is there."""
    if held.spelled(repo) is None:
        raise SnapshotError(config["scout_problems"]["not_held"].format(repo=repo))
    try:
        project = Project(repo.split("/")[-1], held.clone(repo), True, repo)
        _pin(project, git, held)
    except GitError as error:
        raise SnapshotError(" ".join(str(error).split())[:300])
    project.chosen = True
    return project


def survey(folder: Optional[str], definition: Dict[str, Any], git: Git, held: HeldRepos,
           config: WorkerConfig, only: Optional[str] = None) -> List[Project]:
    """Every project considered, best first, the chosen ones marked and pinned to a commit. `only`
    is the repo an event was in: it alone is chosen, however active."""
    reasons = config["scout_problems"]
    if folder is None:
        project = Project(config["scout_no_project"], None)
        project.chosen = True
        return [project]
    git_path = os.path.join(folder, ".git")
    if os.path.lexists(git_path):
        try:
            project = Project(os.path.basename(folder), folder, True, _name_there(folder, git, held))
            _measure(project, git, definition["active_days"])
            _pin(project, git, held)
        except GitError as error:
            raise SnapshotError(str(error))
        project.chosen = True
        return [project]
    repos = _find_repos(folder, config, definition["exclude"])
    if not repos:
        project = Project(os.path.basename(folder), folder)
        project.chosen = True
        return [project]
    projects = []
    for name, path in repos:
        project = Project(name, path, True)
        projects.append(project)
        try:
            project.repo = _name_there(path, git, held)
            if project.repo is None:
                project.reason = reasons["no_job_there"]
            _measure(project, git, definition["active_days"])
            if only is not None:
                if (project.repo or "").lower() != only.lower():
                    project.reason = project.reason or reasons["not_the_event"]
            elif project.reason is None and not project.commits:
                project.reason = reasons["not_active"].format(days=definition["active_days"])
        except GitError as error:
            project.reason = " ".join(str(error).split())[:300]
    projects.sort(key=lambda p: (p.active_days, p.commits, p.last_commit or 0), reverse=True)
    left = 1 if only is not None else definition["projects_max"]
    seen = set()
    for project in projects:
        if project.reason is not None:
            continue
        if (project.repo or "").lower() in seen:
            project.reason = reasons["same_repo"]
        elif not left:
            project.reason = reasons["not_among_top"].format(count=definition["projects_max"])
        else:
            try:
                _pin(project, git, held)
            except GitError as error:
                project.reason = " ".join(str(error).split())[:300]
                continue
            project.chosen = True
            seen.add((project.repo or "").lower())
            left -= 1
    # Bounded, and a chosen project is never the one cut.
    return sorted(projects, key=lambda p: not p.chosen)[: config["scout_survey_max"]]


# --- the copy ------------------------------------------------------------------------------


class CopyResult(NamedTuple):
    files: int
    bytes: int
    secrets: int
    too_large: int
    over_limit: int


def looks_secret(path: str, config: WorkerConfig) -> bool:
    """By the name of the file or of any folder above it."""
    parts = [part.lower() for part in path.split("/")]
    if any(fnmatch.fnmatchcase(parts[-1], pattern) for pattern in config["source_not_secret_names"]):
        parts = parts[:-1]
    return any(fnmatch.fnmatchcase(part, pattern) for part in parts for pattern in config["source_secret_names"])


def _plain_files(folder: str, config: WorkerConfig, exclude: Sequence[str]) -> Iterator[Tuple[str, int, str]]:
    skip = {name.lower() for name in list(exclude) + list(config["scout_skip_folders"])}
    for directory, folders, files in os.walk(folder, followlinks=False):
        folders[:] = sorted(name for name in folders if name.lower() not in skip and not name.startswith("."))
        for name in sorted(files):
            path = os.path.join(directory, name)
            status = os.lstat(path)
            if stat.S_ISREG(status.st_mode):
                yield os.path.relpath(path, folder), status.st_size, path


def _write(root: str, relative: str, data: bytes) -> None:
    target = os.path.normpath(os.path.join(root, relative))
    if not _inside(root, target) or target == root:
        raise SnapshotError("a file's path leaves the copy")
    os.makedirs(os.path.dirname(target), mode=0o700, exist_ok=True)
    # O_EXCL and O_NOFOLLOW: only a new plain file, never through something already there.
    descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)


def copy_project(project: Project, target: str, git: Git, config: WorkerConfig,
                 exclude: Sequence[str] = ()) -> CopyResult:
    """Copy the project into the new folder `target`. A scout with no path gets it empty."""
    os.makedirs(target, mode=0o700)
    target = os.path.realpath(target)
    if project.folder is None:
        return CopyResult(0, 0, 0, 0, 0)
    limits = config["copy_limits"]
    if project.is_repo:
        listed = [(path, size, blob) for path, size, blob in git.tree_files(project.read_from, project.sha)]
    else:
        listed = list(_plain_files(project.folder, config, exclude))
    wanted, secrets, too_large, over_limit, total = [], 0, 0, 0, 0
    for path, size, where in listed:
        if looks_secret(path, config):
            secrets += 1
        elif size > limits["file_max_bytes"]:
            too_large += 1
        elif len(wanted) >= limits["files_max"] or total + size > limits["total_max_bytes"]:
            over_limit += 1
        else:
            wanted.append((path, where))
            total += size
    if project.is_repo:
        contents = git.blobs(project.read_from, [blob for _, blob in wanted])
        for (path, _), data in zip(wanted, contents):
            _write(target, path, data)
    else:
        for path, where in wanted:
            try:
                descriptor = os.open(where, os.O_RDONLY | os.O_NOFOLLOW)
                with os.fdopen(descriptor, "rb") as handle:
                    data = handle.read(limits["file_max_bytes"] + 1)
            except OSError:
                continue
            if len(data) <= limits["file_max_bytes"]:
                _write(target, path, data)
    return CopyResult(len(wanted), total, secrets, too_large, over_limit)


# --- checking quotes -----------------------------------------------------------------------


def locate_quote(root: str, path: str, quote: str, min_chars: int, max_bytes: int) -> Optional[Tuple[str, int]]:
    """(path in the project, line) when the quote is really in that file of the copy, else None.
    Indentation may differ, words may not. Too short a quote proves nothing."""
    root = os.path.realpath(root)
    real = os.path.realpath(os.path.join(root, path))
    if not _inside(root, real) or not os.path.isfile(real):
        return None
    with open(real, "rb") as handle:
        text = handle.read(max_bytes).decode("utf-8", errors="replace")
    line = find_quote(text, quote, min_chars)
    return None if line is None else (os.path.relpath(real, root), line)


def find_quote(text: str, quote: str, min_chars: int) -> Optional[int]:
    """The line the quote starts on, or None. The same rule for a file's text from anywhere."""
    wanted = [line.strip() for line in quote.strip().splitlines()]
    if len("".join(wanted)) < min_chars:
        return None
    lines = [line.strip() for line in text.splitlines()]
    if len(wanted) == 1:
        # A quote of one line may be part of it.
        return next((number for number, line in enumerate(lines, start=1) if wanted[0] in line), None)
    first, middle, last = wanted[0], wanted[1:-1], wanted[-1]
    for number in range(len(lines) - len(wanted) + 1):
        # A quote may start and stop inside a line; the lines between are whole.
        if (lines[number].endswith(first) and lines[number + 1:number + 1 + len(middle)] == middle
                and lines[number + len(wanted) - 1].startswith(last)):
            return number + 1
    return None
