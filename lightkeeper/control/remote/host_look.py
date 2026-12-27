"""What the host is, as seen by a machine that joins it or has joined it. It changes nothing."""

from __future__ import annotations

import sys
from typing import Any, Dict, Mapping

from lightkeeper.common.paths import Home
from lightkeeper.control.remote import shared


def main(arguments: Mapping[str, Any], payload: Any) -> Dict[str, Any]:
    home = Home(arguments["lightkeeper_dir"])
    identity = shared.read_object(home.identity_file)
    if identity.get("role") != "host":
        raise shared.Refused("not_a_host" if identity else "no_lightkeeper_there", path=home.root)
    try:
        with open(home.installation_file, encoding="ascii", errors="replace") as handle:
            installation = handle.read().strip()
    except OSError:
        raise shared.Refused("no_lightkeeper_there", path=home.root)
    return {"root": home.root, "installation": installation, "name": identity.get("name"),
            "up": shared.is_locked(home.up_lock), "code": shared.code_in_use(home),
            "version": shared.read_object(home.code_file).get("version"), "socket": home.service_socket,
            "platform": sys.platform}
