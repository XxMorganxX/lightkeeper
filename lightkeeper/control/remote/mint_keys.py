"""Makes the keys of a machine that joins this host. It runs only because you typed `lightkeeper join`
there: a machine whose key was revoked never comes back by itself.

Whoever can run this over ssh is your own account on the host, which can make any key anyway."""

from __future__ import annotations

import sys
from typing import Any, Dict, Mapping

from lightkeeper.common.paths import Home
from lightkeeper.control import keys, service_tool
from lightkeeper.control.remote import shared


def main(arguments: Mapping[str, Any], payload: Any) -> Dict[str, Any]:
    home, code = shared.host_at(arguments["lightkeeper_dir"])
    machine = arguments["machine"]
    ring = ring_of(home, code, arguments["seconds"])
    # `again` is said by a machine that has already joined under this name, and has lost its key.
    taken = machine == shared.read_object(home.identity_file).get("name") or \
        not arguments["again"] and ring.is_live(machine, keys.WORKER)
    if taken:
        raise shared.Refused("name_taken", name=machine)
    # Joined again without a page: what could approve from there ends, before anything new is made.
    ring.end_holders(machine, [holder for holder in keys.FOR_A_PERSON if holder.file not in arguments["files"]])
    holders = [holder for holder in (keys.WORKER,) + keys.FOR_A_PERSON if holder.file in arguments["files"]]
    return {"keys": {holder.file: ring.make(machine, holder) for holder in holders}}


def ring_of(home: Home, code: str, seconds: float) -> keys.KeyRing:
    environment = shared.part_environment(home, home.code_version(code), ["/usr/bin", "/bin"])
    return keys.KeyRing(home, service_tool.KeyCommands(home, sys.executable, environment, seconds))
