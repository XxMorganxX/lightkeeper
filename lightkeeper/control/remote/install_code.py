"""Puts one version of Lightkeeper in its own folder, `code/<hash>/`, and never touches it again.

The hook that guards a run is read from disk on every tool call, so an update in place would change
the rules in the middle of a run. That holds for the host's own code too: nothing runs from a checkout.
"""

from __future__ import annotations

import os
import shutil
import tarfile
import tempfile
import time
from typing import Any, Dict, Mapping

from lightkeeper.common import private_files
from lightkeeper.common.paths import Home
from lightkeeper.common.version import SHIPPED, tree_hash
from lightkeeper.control.remote import shared

UNFINISHED = ".new-"


def main(arguments: Mapping[str, Any], payload: Any) -> Dict[str, Any]:
    home = shared.home_for(arguments)
    shared.make_layout(home)
    return {"installed": put(home, arguments["code"], payload, arguments["unfinished_seconds"])}


def put(home: Home, code: str, payload: Any, unfinished_seconds: float) -> bool:
    """The archive in the file `payload`, unpacked under its name. False when it was there already."""
    if holds_exactly(home, code):
        return False
    private_files.make_private_dir(home.code)
    _drop_unfinished(home, unfinished_seconds)
    folder = tempfile.mkdtemp(prefix=UNFINISHED, dir=home.code)
    try:
        _unpack(payload, folder)
        if _hash(folder) != code:
            raise shared.Refused("code_arrived_wrong")
        os.rename(folder, home.code_version(code))
    except (OSError, tarfile.TarError) as error:
        if not holds_exactly(home, code):  # another command may have put it there in the meantime
            raise shared.Refused("code_not_written", reason=str(error))
        return False
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return True


def drop_old(home: Home, code: str, seconds: float) -> None:
    """Every version but `code`, which is what runs here now. One that was put there lately stays: another
    command may be about to use it."""
    for name in os.listdir(home.code):
        path = os.path.join(home.code, name)
        if name.startswith(UNFINISHED) or name == code or time.time() - os.lstat(path).st_mtime <= seconds:
            continue
        # Out of the way first: half of a version under its name would be taken for one that somebody changed.
        aside = tempfile.mkdtemp(prefix=UNFINISHED, dir=home.code)
        try:
            os.rename(path, os.path.join(aside, name))
        except OSError:
            pass  # it can go the next time
        shutil.rmtree(aside, ignore_errors=True)


def holds_exactly(home: Home, code: str) -> bool:
    """Whether this version is there. A folder that no longer matches its name is refused: what
    guards the runs would not be what you think it is."""
    folder = home.code_version(code)
    if not os.path.lexists(folder):
        return False
    if os.path.islink(folder) or _hash(folder) != code:
        raise shared.Refused("code_changed", path=folder)
    return True


def _hash(folder: str) -> str:
    try:
        return tree_hash(folder)
    except (OSError, ValueError):
        return ""  # a part of it is missing, or is a link


def _unpack(payload: Any, folder: str) -> None:
    """Regular files inside the parts only, whatever else the archive says."""
    with tarfile.open(fileobj=payload, mode="r|") as archive:
        for member in archive:
            parts = member.name.split("/")
            if not member.isreg() or parts[0] not in SHIPPED or ".." in parts or "" in parts:
                raise shared.Refused("code_arrived_wrong")
            path = os.path.join(folder, *parts)
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            source = archive.extractfile(member)
            with open(path, "xb") as handle:
                shutil.copyfileobj(source, handle)


def _drop_unfinished(home: Home, seconds: float) -> None:
    """What a dropped link left half written."""
    for name in os.listdir(home.code):
        path = os.path.join(home.code, name)
        if name.startswith(UNFINISHED) and time.time() - os.lstat(path).st_mtime > seconds:
            shutil.rmtree(path, ignore_errors=True)
