"""Makes the folders on an added machine, clears the way for the forwarded socket, and marks whose folder it is. Safe to repeat."""

from __future__ import annotations

import os
import stat
from typing import Any, Dict, Mapping

from lightkeeper.common import private_files
from lightkeeper.common.unix_http import ServiceConnection, ServiceError, ServiceUnreachable
from lightkeeper.control import keys
from lightkeeper.control.remote import shared
from lightkeeper.control.remote.install_code import holds_exactly


def main(arguments: Mapping[str, Any], payload: Any) -> Dict[str, Any]:
    home = shared.home_for(arguments)
    shared.make_layout(home)
    with shared.one_at_a_time(home):
        shared.home_for(arguments)  # again, now that no other installation can be marking it
        # Before the mark: a folder without one may be in use by an installation from before there were marks.
        _clear_socket(home.forwarded_socket, arguments["socket_timeout_seconds"])
        private_files.write_private(home.owner_file, arguments["owner"] + "\n")
    return {"has_code": holds_exactly(home, arguments["code"]),
            "has_key": keys.has(home, "worker")}


def _clear_socket(path: str, seconds: float) -> None:
    """sshd leaves its socket behind when a link drops, and then cannot make it again. One that still
    answers belongs to a live link: taking it over would cut another machine off."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(mode):
        raise shared.Refused("not_a_socket", path=path)
    try:
        # The key is no key: nobody is to be told a real one before it is known who answers.
        ServiceConnection("unix:" + path, "none", seconds).raw("GET", "/healthz")
    except (ServiceError, ServiceUnreachable):
        os.unlink(path)
        return
    raise shared.Refused("socket_in_use")
