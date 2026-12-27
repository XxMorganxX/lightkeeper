"""Keeps the worker's key. It arrives on stdin, never on a command line, where `ps` shows it."""

from __future__ import annotations

from typing import Any, Dict, Mapping

from lightkeeper.common import key_file
from lightkeeper.control import keys
from lightkeeper.control.remote import shared


def main(arguments: Mapping[str, Any], payload: Any) -> Dict[str, Any]:
    home = shared.home_for(arguments)
    shared.make_layout(home)
    key = payload.read(200).decode("ascii", "replace").strip()
    if not key_file.is_key(key):
        raise shared.Refused("key_arrived_wrong")
    keys.write(home, "worker", key)
    return {}
