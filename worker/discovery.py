"""Finds the git repos in this machine's code folders, and says of each what it is and why agents cannot work in it,
if they cannot (SPEC, The worker).

It only reads. Nothing is fetched, no file in the person's folders changes, and no code of a repo runs.
"""

from __future__ import annotations

import os
import stat
from typing import Any, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from .git_workspace import Git, GitError
from .slugs import github_slug_from_url

_REASON_CHARS = 300
# When none of these changed, neither did anything that is asked here. A branch is a file that is replaced, which
# changes the folder it is in.
_TELLING = ("config", "HEAD", "packed-refs", "shallow", "refs/heads", "refs/remotes/origin", "refs/remotes/origin/HEAD")


class Found(NamedTuple):
    path: str
    github: Optional[str]   # its name there, None for any other origin and for none
    problem: Optional[str]  # why no job can run in it, in words
    whole: bool             # false when part of its history is missing here


def repo_folders(roots: Sequence[str], skip: Iterable[str], limits: Mapping[str, Any]) -> List[str]:
    """The folders of the repos, those nearest to the top first. A code folder that is a repo itself is that one."""
    never = {name.lower() for name in limits["skip_folders"]} | {name.lower() for name in skip}
    found: List[str] = []
    level: List[str] = []
    for root in dict.fromkeys(os.path.realpath(os.path.expanduser(root)) for root in roots):
        (found if is_repo(root) else level).append(root)
    looked_in = 0
    # Level by level, so that in a folder with too much in it the nearest repos are the ones found.
    for _ in range(limits["depth"]):
        deeper = []
        for folder in level:
            if looked_in >= limits["folders_max"]:
                break
            looked_in += 1
            for entry in _folders(folder):
                # A name with a line break in it, or that is not text, cannot be told to the service.
                if entry.name.startswith(".") or not entry.name.isprintable() or entry.name.lower() in never:
                    continue
                if os.path.lexists(os.path.join(entry.path, ".git")):
                    # A `.git` file is an extra worktree or a submodule: it belongs to another repo.
                    if is_repo(entry.path):
                        found.append(entry.path)
                else:
                    deeper.append(entry.path)
        level = deeper
    return list(dict.fromkeys(found))


def is_repo(path: str) -> bool:
    git_path = os.path.join(path, ".git")
    return os.path.isdir(git_path) and not os.path.islink(git_path)


def _folders(folder: str) -> List["os.DirEntry[str]"]:
    try:
        with os.scandir(folder) as entries:
            return sorted((entry for entry in entries if entry.is_dir(follow_symlinks=False)), key=lambda entry: entry.name)
    except OSError:
        return []  # a folder you may not read holds no repo that agents could work on


def stamp(path: str) -> Tuple[Any, ...]:
    """The same as long as `describe` would say the same. A few file facts and no git, because it is asked of every
    repo each time."""
    seen: List[Any] = []
    for name in _TELLING:
        try:
            facts = os.stat(os.path.join(path, ".git", name))
        except OSError:
            seen.append(None)
        else:
            # A folder's size says nothing, and its number of entries differs from one disk to another.
            seen.append((facts.st_mtime_ns, facts.st_ino, None if stat.S_ISDIR(facts.st_mode) else facts.st_size))
    return tuple(seen)


def describe(path: str, git: Git, words: Mapping[str, str]) -> Found:
    github, whole = None, True
    try:
        if os.lstat(os.path.join(path, ".git")).st_uid != os.geteuid():
            # git refuses such a repo, because its settings could run commands as you.
            return Found(path, None, words["other_owner"], whole)
        github = github_slug_from_url(git.origin_url(path))
        config = {key.lower(): value for key, value in git.own_config(path)}
        shallow = os.path.lexists(os.path.join(path, ".git", "shallow"))
        partial = "extensions.partialclone" in config or any(
            key.startswith("remote.") and key.endswith(".promisor") for key in config)
        whole = not shallow and not partial
        problem = _problem(path, github, config, shallow, partial, git)
    except (GitError, OSError, ValueError) as error:
        return Found(path, github, words["unreadable"].format(reason=" ".join(str(error).split())[:_REASON_CHARS]), whole)
    return Found(path, github, words[problem] if problem else None, whole)


def _problem(path: str, github: Optional[str], config: Mapping[str, str], shallow: bool, partial: bool,
             git: Git) -> Optional[str]:
    if config.get("extensions.objectformat", "sha1").lower() != "sha1":
        return "sha256"
    if git.holds_private_copy(path):
        return "private_copy"  # all of one person's things would go into the clone that an agent reads
    if any(key.startswith("filter.") for key in config):
        return "filter"  # it would run outside the sandbox, on files that an agent wrote
    if github:
        # What is missing or odd here does not matter: the work is built on what GitHub has.
        try:
            sha: Optional[str] = git.local_default_sha(path)
        except GitError:
            sha = None
    else:
        if shallow or partial:
            return "shallow" if shallow else "partial"
        try:
            sha = git.ref_sha(path, "refs/heads/" + git.local_default_branch(path))
        except GitError:
            return "unsafe_branch" if git.ref_sha(path, "HEAD") else "no_commits"
    return "submodules" if sha and git.has_submodules(path, sha) else None
