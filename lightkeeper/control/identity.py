"""Who this machine is: `state/identity.json`, written by `init` or `join`.

Not a setting. One settings folder may be cloned on every machine, and a name in it would be wrong on all
but one. A machine that the host added has no such file: the host's mark in `state/owner` says whose it is.
"""

from __future__ import annotations

import re
import socket
from dataclasses import dataclass
from typing import Any, Dict, Optional

from lightkeeper.common import private_files
from lightkeeper.common.paths import DEFAULT_HOME, Home
from lightkeeper.control.words import refuse

NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
HOST, JOINED = "host", "joined"


@dataclass(frozen=True)
class HostAddress:
    """The host, from a machine that joined it."""
    ssh: str
    lightkeeper_dir: str = DEFAULT_HOME
    installation: str = ""


@dataclass(frozen=True)
class Identity:
    name: str
    role: str
    host: Optional[HostAddress] = None
    # Whether this machine has a page of its own. The host always does.
    page: bool = True


def find(home: Home) -> Optional[Identity]:
    """None on a machine that is not set up."""
    try:
        value = private_files.read_json(home.identity_file)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise refuse("identity_unreadable", path=home.identity_file, reason=error) from None
    try:
        return _from(value)
    except (KeyError, TypeError, ValueError):
        raise refuse("identity_unreadable", path=home.identity_file, reason="-") from None


def load(home: Home) -> Identity:
    found = find(home)
    if found is None:
        raise refuse("not_set_up")
    return found


def _from(value: Dict[str, Any]) -> Identity:
    if not NAME.fullmatch(value["name"]) or value["role"] not in (HOST, JOINED):
        raise ValueError
    host = HostAddress(**value["host"]) if value["role"] == JOINED else None
    return Identity(value["name"], value["role"], host, bool(value.get("page", True)))


def save(home: Home, identity: Identity) -> None:
    value: Dict[str, Any] = {"name": identity.name, "role": identity.role}
    if identity.host:
        value.update(host=dict(vars(identity.host)), page=identity.page)
    private_files.write_private_json(home.identity_file, value)


def default_name() -> str:
    """This computer's short name, in the letters a machine's name may have."""
    short = socket.gethostname().split(".")[0].lower()
    return re.sub(r"[^a-z0-9_-]+", "-", short).strip("-_")[:40] or "machine"


def checked_name(name: Optional[str]) -> str:
    name = default_name() if name is None else name
    if not NAME.fullmatch(name):
        raise refuse("bad_machine_name", value=name)
    return name
