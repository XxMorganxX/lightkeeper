"""Which Lightkeeper code a round runs under.

The worker's own code is what its process started with; the hook is read from the checkout on
every tool call. So the checkout is read when the worker starts and again before each turn, and
both are put in the round's stamp. `lightkeeper up` runs every part from a copy that never changes and is
named by the hash of what is in it: there that hash says it, and there is no commit. Only tracked changes under `worker/` count as dirty: that is
where the hook, the policy and the run settings live.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, Optional

from .git_workspace import Git, GitError

COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}\Z")
CODE_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
WORKER_PATHS = ("worker",)


def code_version() -> Optional[str]:
    """The hash of the copy this runs from, or None from a checkout."""
    code = os.environ.get("LIGHTKEEPER_CODE", "")
    return code if CODE_PATTERN.match(code) else None


def checkout_state(git: Git, repo_root: str) -> Dict[str, Optional[Any]]:
    """{"commit", "dirty"} of the checkout at `repo_root`, or both None when it is not one."""
    git_dir = os.path.join(repo_root, ".git")
    if not os.path.exists(git_dir):
        return {"commit": None, "dirty": None}
    try:
        head = git.run(git_dir, repo_root, ["rev-parse", "--verify", "HEAD"], check=False)
        commit = head.stdout.strip() if head.returncode == 0 else ""
        if not COMMIT_PATTERN.match(commit):
            return {"commit": None, "dirty": None}
        status = git.run(git_dir, repo_root, ["status", "--porcelain", "--untracked-files=no", "--"]
                         + list(WORKER_PATHS), check=False)
    except GitError:
        return {"commit": None, "dirty": None}
    dirty = bool(status.stdout.strip()) if status.returncode == 0 else None
    return {"commit": commit, "dirty": dirty}
