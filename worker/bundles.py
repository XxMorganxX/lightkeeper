"""Where a result is kept until somebody accepts it: one file in the run's folder.

An agent can write its own clone's object store, so there a commit's name proves nothing, and the clone can be
wrecked or lost. So as soon as a result is made it is written as a git bundle into the run's folder, which every
session is denied. Whatever is shown, checked or delivered comes out of that bundle, into a new repo that takes
the older commits from the machine's own clone. Git works out the names of all the rest again on the way in, so
names and contents belong together.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, List

from .git_workspace import GITLINK_MODE, SHA_PATTERN, Git, GitError, GitTampered, WorktreeRecord

RESULT_REF = "refs/lightkeeper/result"
# The name inside a bundle. Refs under refs/worktree/ belong to one worktree, so several can be written at once in
# a clone they share, and none of them shows up in the person's own repo.
_KEPT_REF = "refs/worktree/lightkeeper/result"
PREFIX = "result-"


def path_of(folder: Any, head_sha: str) -> Path:
    if not SHA_PATTERN.match(str(head_sha)):
        raise ValueError("not a commit")
    return Path(folder) / ("%s%s.bundle" % (PREFIX, head_sha))


def write(git: Git, git_dir: str, folder: Any, head_sha: str, base_sha: str) -> Path:
    """Everything of the result that the machine's clone does not have: what is reachable from the base stays out."""
    target = path_of(folder, head_sha)
    unfinished = str(target) + ".tmp"
    git.run(git_dir, git_dir, ["update-ref", _KEPT_REF, head_sha], isolated=True)
    git.run(git_dir, git_dir, ["bundle", "create", "--quiet", unfinished, _KEPT_REF, "^" + base_sha], isolated=True)
    descriptor = os.open(unfinished, os.O_RDONLY)
    try:
        os.fchmod(descriptor, 0o600)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    os.replace(unfinished, str(target))
    return target


@contextmanager
def opened(git: Git, clone: str, folder: Any, head_sha: str) -> Iterator[str]:
    """The git folder of a new repo with the result in it, gone again afterwards. `clone` is the machine's own."""
    bundle = path_of(folder, head_sha)
    if not bundle.is_file():
        raise GitError("the result %s is not on this machine any more" % head_sha)
    objects = os.path.join(git.main_git_dir(clone), "objects")
    if "\n" in objects:
        raise GitError("the repo's path has a line break in it")
    parent = tempfile.mkdtemp(prefix="checked-", dir=str(folder))
    try:
        copy = os.path.join(parent, "repo.git")
        # Made by hand: `git init` would copy the person's template, with its hooks.
        os.makedirs(os.path.join(copy, "objects", "info"), mode=0o700)
        os.mkdir(os.path.join(copy, "refs"))
        for name, text in (("HEAD", "ref: refs/heads/main\n"), ("config", "[core]\n\trepositoryformatversion = 0\n")):
            Path(copy, name).write_text(text)
        with open(os.path.join(copy, "objects", "info", "alternates"), "w", encoding="utf-8",
                  errors="surrogateescape") as handle:
            handle.write(objects + "\n")
        _fetch(git, copy, str(bundle), RESULT_REF)
        if git.run(copy, copy, ["rev-parse", RESULT_REF], isolated=True).stdout.strip() != head_sha:
            raise GitTampered("the kept result is another commit than %s" % head_sha)
        _check_tree(git, copy, head_sha)
        yield copy
    finally:
        shutil.rmtree(parent, ignore_errors=True)


def bring_into(git: Git, git_dir: str, folder: Any, head_sha: str) -> None:
    """A kept result into a run's own clone, for the round that goes on from it."""
    _fetch(git, git_dir, str(path_of(folder, head_sha)), RESULT_REF)


def bring_as_branch(git: Git, clone: str, copy: str, branch: str) -> None:
    """The result as a new branch of the person's own repo. None of its hooks run, and git does not tidy up there."""
    git.run(git.main_git_dir(clone), clone, ["fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--no-auto-gc", "--",
                                             copy, "%s:refs/heads/%s" % (RESULT_REF, branch)], isolated=True)


def _fetch(git: Git, git_dir: str, source: str, into: str) -> None:
    git.run(git_dir, git_dir, ["fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--no-auto-gc", "--",
                               source, "+%s:%s" % (_KEPT_REF, into)], isolated=True)


def _check_tree(git: Git, copy: str, sha: str) -> None:
    for entry in git.run(copy, copy, ["ls-tree", "-r", "-z", "--full-tree", sha], isolated=True).stdout.split("\0"):
        facts, tab, path = entry.partition("\t")
        if not tab:
            continue
        if facts.startswith(GITLINK_MODE + " "):
            raise GitTampered("the commit holds a submodule at %s" % path)
        if any(part.lower() == ".git" for part in path.split("/")):
            raise GitTampered("the commit holds a file inside a git folder: %s" % path)


def as_record(copy: str) -> WorktreeRecord:
    """The copy, for the calls that ask for a worktree and only read its commits."""
    return WorktreeRecord(copy, copy, copy, copy, "", "", "")


def parents(git: Git, git_dir: str, sha: str) -> List[str]:
    return git.run(git_dir, git_dir, ["rev-list", "--parents", "--max-count=1", sha], isolated=True).stdout.split()[1:]


def remove_all(folder: Any) -> None:
    """The kept results of a run that is over."""
    for path in Path(folder).glob(PREFIX + "*"):
        path.unlink()
