"""Which folders Claude Code itself closes to an agent's shell.

It closes them, and then opens the session's own folders in them again. That is the only thing between a session
and what it was not told about, so what must stay closed lies under one of these, or is denied by name. The worker
refuses all work when its folder of agents' copies does not, and `lightkeeper check` says so before.
"""

from __future__ import annotations

import os

FOLDERS = ("/Users", "/home", "/root", "/Volumes", "/mnt", "/media", "/run/media", "/srv")


def closed_by_claude_code(path: str, home: str) -> bool:
    """Whether a session that was not given `path` finds it closed without being denied it by name. `home` is
    the home folder of the person the agents run as."""
    real = os.path.realpath(os.path.expanduser(path))
    roots = [os.path.realpath(home)] + list(FOLDERS)
    return any(real.startswith(root.rstrip(os.sep) + os.sep) for root in roots if root != os.sep)
