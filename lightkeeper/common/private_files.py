"""Files and folders only their owner can read, written so a crash never leaves half of one."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from typing import Any


class NotPrivate(Exception):
    """A file that holds a secret can be read by someone else."""


def make_private_dir(path: str) -> str:
    """The folder, `0700`, made if it is not there. A link is refused."""
    os.makedirs(path, mode=0o700, exist_ok=True)
    mode = os.lstat(path).st_mode
    if not stat.S_ISDIR(mode):
        raise NotPrivate("%s is not a folder" % path)
    if stat.S_IMODE(mode) != 0o700:
        os.chmod(path, 0o700)
    return path


def write_private(path: str, content: Any) -> None:
    """Text or bytes to a `0600` file, in one step: a reader sees the old file or the new one."""
    data = content if isinstance(content, bytes) else content.encode("utf-8")
    descriptor, temporary = tempfile.mkstemp(prefix=".", suffix=".new", dir=os.path.dirname(path))
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise


def write_private_json(path: str, value: Any) -> None:
    write_private(path, json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def read_json(path: str) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def read_secret(path: str) -> str:
    """One line from a file nobody else may read. The error never holds the secret."""
    with open(path, encoding="utf-8") as handle:
        mode = os.fstat(handle.fileno()).st_mode
        if not stat.S_ISREG(mode) or stat.S_IMODE(mode) & 0o077:
            raise NotPrivate("%s can be read by others; run: chmod 600 %s" % (path, path))
        return handle.read().strip()
