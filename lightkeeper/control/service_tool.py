"""How the service is started and how its keys are made: the one place in the command that knows.

    python -m queue_service serve --home DIR          listens on DIR/state/service/queue.sock
    python -m queue_service keys create NAME --role ROLE --machine M --out -
    python -m queue_service keys rotate NAME --overlap 0 --out -
    python -m queue_service keys revoke NAME
    python -m queue_service keys list

The keys commands open the database themselves, so they work while the service is stopped. This file is
also sent to the host when another machine joins (`remote/mint_keys.py`).
"""

from __future__ import annotations

import os
import subprocess
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Sequence

from lightkeeper.common.paths import Home
from lightkeeper.common.unix_http import ServiceConnection, ServiceUnreachable
from lightkeeper.control.remote import shared

# What the service answers for a key that worked once: somebody ended it, on purpose.
ENDED_CODES = ("key_revoked", "key_expired", "key_replaced")
# Jobs whose only copy is on the machine that ran them, or that it is working on now.
HELD_THERE = ("claimed", "running", "in_review", "delivering")
# A result that was sent back waits in one of these, for the same machine.
SENT_BACK = ("changes_requested", "held")


class Key(NamedTuple):
    name: str
    role: str
    machine: Optional[str]
    live: bool


def serve_command(python: str, home: Home) -> List[str]:
    return [python, "-m", "queue_service", "serve", "--home", home.root]


def keys_command(python: str, home: Home, arguments: Sequence[str]) -> List[str]:
    return [python, "-m", "queue_service", "keys", *arguments]


class KeyCommands:
    """The service's own `keys` commands, run from the code that the service runs from."""

    def __init__(self, home: Home, python: str, environment: Mapping[str, str], seconds: float):
        self._home = home
        self._python = python
        self._environment = dict(environment)
        self._seconds = seconds

    def create(self, name: str, role: str, machine: str) -> str:
        return self._run("create", name, "--role", role, "--machine", machine, "--out", "-").strip()

    def rotate(self, name: str) -> str:
        """The same key with another secret. The old one ends now: its file is lost, so nobody uses it."""
        return self._run("rotate", name, "--overlap", "0", "--out", "-").strip()

    def revoke(self, name: str) -> None:
        self._run("revoke", name)

    def known(self) -> List[Key]:
        """Every key there ever was. FOR is a machine, or the software that a source key is for."""
        header, *rows = self._run("list").splitlines() or [""]
        columns = header.split("\t")
        if any(name not in columns for name in ("NAME", "ROLE", "FOR", "STATE")):
            raise shared.Refused("key_list_unreadable")
        found = [dict(zip(columns, row.split("\t"))) for row in rows]
        return [Key(row["NAME"], row["ROLE"], None if row["FOR"] == "-" or row["ROLE"] == "source" else row["FOR"],
                    row["STATE"] in ("active", "expiring")) for row in found]

    def _run(self, *arguments: str) -> str:
        """What it prints may be a key, so it is in no message."""
        try:
            done = subprocess.run(keys_command(self._python, self._home, arguments), stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self._home.root,
                                  env=self._environment, timeout=self._seconds)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise shared.Refused("key_command_failed", reason=type(error).__name__) from None
        if done.returncode != 0:
            complaint = done.stderr.decode("utf-8", "replace").strip().splitlines()
            raise shared.Refused("key_command_failed", reason=complaint[-1] if complaint else done.returncode)
        return done.stdout.decode("utf-8", "replace")


def has_data(home: Home) -> bool:
    """Whether a queue and its record are here, which makes this machine a host."""
    try:
        return any(name.endswith(".sqlite3") for name in os.listdir(home.service_state))
    except FileNotFoundError:
        return False


def connection(socket_path: str, key: str, seconds: float) -> ServiceConnection:
    return ServiceConnection("unix:" + socket_path, key, seconds)


def answers(home: Home, seconds: float) -> bool:
    """Whether the service listens. It is asked without a key."""
    try:
        return connection(home.service_socket, "none", seconds).json("GET", "/healthz").get("ok") is True
    except (ServiceUnreachable, OSError):
        return False


def held_by(service: ServiceConnection, machine: str) -> List[Dict[str, Any]]:
    """The jobs that would be lost with this machine."""
    return [job for job in service.json("GET", "/v1/jobs")["jobs"]
            if job.get("machine") == machine and (job.get("status") in HELD_THERE or job.get("status") in SENT_BACK
                                                  and job.get("head_sha") and job["head_sha"] != job.get("delivered_sha"))]
