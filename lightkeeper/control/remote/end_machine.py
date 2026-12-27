"""A joined machine leaves this host: its keys end here. Refused while it holds work that is nowhere else."""

from __future__ import annotations

from typing import Any, Dict, Mapping

from lightkeeper.common.paths import Home
from lightkeeper.common.unix_http import ServiceError, ServiceUnreachable
from lightkeeper.control import keys, service_tool
from lightkeeper.control.remote import shared
from lightkeeper.control.remote.mint_keys import ring_of


def main(arguments: Mapping[str, Any], payload: Any) -> Dict[str, Any]:
    home, code = shared.host_at(arguments["lightkeeper_dir"])
    if not arguments["anyway"]:
        refuse_to_lose_work(home, arguments["machine"], arguments["socket_timeout_seconds"])
    return {"ended": ring_of(home, code, arguments["seconds"]).end(arguments["machine"])}


def refuse_to_lose_work(home: Home, machine: str, seconds: float) -> None:
    """Until you accept a result, it is only on the machine that made it."""
    try:
        service = service_tool.connection(home.service_socket, keys.read(home, keys.CLI.file), seconds)
        held = service_tool.held_by(service, machine)
    except (ServiceError, ServiceUnreachable, FileNotFoundError):
        raise shared.Refused("cannot_tell_what_it_holds", machine=machine)
    if held:
        raise shared.Refused("holds_work", machine=machine, jobs=", ".join(
            "%s (%s)" % (job.get("id"), job.get("status")) for job in held))
