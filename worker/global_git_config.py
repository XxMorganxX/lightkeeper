"""Which files hold the person's global git config. No session may read any of them."""

from __future__ import annotations

import os
import subprocess
from typing import List

from .git_workspace import GitError

_INCLUDES_DEEP = 10
_CONFIG_SECONDS = 30


def global_config_files(git_bin: str, home: str) -> List[str]:
    """The person's global git config and every file it takes in, whether or not it applies here. A session is
    denied them: a token can stand in any of them, as a header or in an address. Claude Code would open them
    to the shell by itself. Raises GitError when git cannot read one."""
    folders = [os.path.join(home, ".config"), os.environ.get("XDG_CONFIG_HOME") or ""]
    waiting = [(os.path.join(home, ".gitconfig"), 0)]
    waiting += [(os.path.join(folder, "git", "config"), 0) for folder in folders if os.path.isabs(folder)]
    found: List[str] = []
    while waiting:
        path, depth = waiting.pop(0)
        if path in found or not os.path.isfile(path):
            continue
        found.append(path)
        if depth == _INCLUDES_DEEP:  # git itself goes no further
            continue
        try:
            done = subprocess.run([git_bin, "config", "--file", path, "--path", "--null", "--get-regexp",
                                   r"^(include|includeif\..*)\.path$"], cwd="/", stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=_CONFIG_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise GitError("could not run git: %s" % error)
        if done.returncode not in (0, 1):  # 1: it takes in no other
            raise GitError("git could not read %s: %s" % (path, done.stderr.decode("utf-8", "replace").strip()))
        for entry in done.stdout.decode("utf-8", "surrogateescape").split("\0"):
            named = entry.partition("\n")[2]
            if named:
                waiting.append((os.path.normpath(os.path.join(os.path.dirname(path), named)), depth + 1))
    return found
