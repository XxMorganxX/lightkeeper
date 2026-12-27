"""A run's own package caches. The home folder is closed to a session, and there npm, pip and the others
keep theirs, so without a folder of its own no install works. It belongs to one run: a cache that runs shared
would let one of them leave something for the next.

It lies beside the worktree, so nothing in it can end up in a commit, and it goes when the run does.
"""

from __future__ import annotations

import glob
import os
import shutil
import stat
from typing import Any, Dict, Mapping

SUFFIX = ".caches"


def folder_of(worktree: str) -> str:
    return worktree.rstrip(os.sep) + SUFFIX


def environment(worktree: str, variables: Mapping[str, str]) -> Dict[str, str]:
    """`variables` are those that tell each tool where its cache is, with the name of its folder in there."""
    return {name: os.path.join(folder_of(worktree), folder) for name, folder in variables.items()}


def make(worktree: str) -> None:
    os.makedirs(folder_of(worktree), mode=0o700, exist_ok=True)


def remove(worktree: str) -> None:
    shutil.rmtree(folder_of(worktree), onerror=_open_and_try_again)


def remove_of_run(worktree: str) -> None:
    """The run's own, and those a step of it left when the worker was stopped in the middle."""
    remove(worktree)
    for left in glob.glob(glob.escape(worktree.rstrip(os.sep)) + "-*" + SUFFIX):
        remove(left[:-len(SUFFIX)])


def _open_and_try_again(remove_one: Any, path: str, _: Any) -> None:
    """Go keeps its modules in folders that cannot be written in, which also stops their removal."""
    try:
        os.chmod(os.path.dirname(path), stat.S_IRWXU)
        if os.path.isdir(path) and not os.path.islink(path):
            os.chmod(path, stat.S_IRWXU)
            shutil.rmtree(path, ignore_errors=True)
        else:
            remove_one(path)
    except OSError:
        pass  # it is not there any more, or stays: it is only a cache
