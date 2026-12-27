"""`status` and `machine list`: what runs here, and what the service says of the machines and jobs."""

from __future__ import annotations

import datetime
from typing import Any, Dict, List, Mapping, Optional

from lightkeeper.common.paths import Home
from lightkeeper.common.unix_http import ServiceConnection, ServiceError, ServiceUnreachable
from lightkeeper.control import keys, service_tool
from lightkeeper.control.identity import JOINED, Identity
from lightkeeper.control.remote import shared
from lightkeeper.control.up_record import UpRecord
from lightkeeper.control.words import refuse, words


def command_line_service(home: Home, me: Identity, config: Mapping[str, Any]) -> ServiceConnection:
    """The service, with the command line's own key: it may add and read, and never approve."""
    try:
        key = keys.read(home, keys.CLI.file)
    except FileNotFoundError:
        raise refuse("no_key_for_the_command_line") from None
    socket = home.forwarded_socket if me.role == JOINED else home.service_socket
    return service_tool.connection(socket, key, config["service_timeout_seconds"])


def what_runs_here(home: Home, me: Identity) -> List[str]:
    code = shared.read_object(home.code_file)
    record = UpRecord(home)
    if not record.is_up():
        return [words("status_not_up", name=me.name)]
    running = sorted(name for name, one in record.tracked().items() if name != "up" and shared.is_running(one))
    role = words("status_role_joined", host=me.host.ssh) if me.host else words("status_role_host")
    said = [words("status_up", name=me.name, role=role, version=code.get("version") or "-",
                  code=str(code.get("hash") or "-")[:12], parts=", ".join(running) or "-")]
    return said if "worker" in running else said + [words("status_no_worker")]


def repos_without_work(service: ServiceConnection) -> List[str]:
    """The repos your machines found and cannot work in, and why."""
    return [words("status_repo_problem", name=one["machine"], path=repo["path"], problem=repo["problem"])
            for one in service.json("GET", "/v1/workers")["workers"]
            for repo in (one.get("about") or {}).get("repo_facts") or [] if repo["problem"]]


def _first_and_last(reason: str) -> str:
    """One line of a reason that has many, as a program that crashed leaves: where it began and how it ended."""
    lines = [line.strip() for line in reason.replace("Traceback (most recent call last):", "").splitlines() if line.strip()]
    return " ".join(lines[:1] + lines[1:][-1:])


def machines(service: ServiceConnection, config: Mapping[str, Any]) -> Dict[str, str]:
    """A few words on every machine the service has heard from."""
    found = {}
    for one in service.json("GET", "/v1/workers")["workers"]:
        said = words("online") if one.get("online") else words("offline", since=_time(one.get("last_seen"), config))
        # Which of the two says why it takes nothing depends on the version of the service.
        why = one.get("reason") or one.get("waiting_for")
        if one.get("online") and why:
            said += words("blocked", reason=_first_and_last(str(why)))
        found[str(one["machine"])] = said + _repos(one.get("repos") or [], config["status_repos_shown"])
    return found


def _repos(names: List[str], shown: int) -> str:
    """By name, because a job is added by it, and one that is not on GitHub has a name of its own."""
    listed = ", ".join(names[:shown])
    if len(names) > shown:
        listed = words("status_more_repos", names=listed, count=len(names) - shown)
    return words("status_repos" if len(names) > 1 else "status_one_repo" if names else "status_no_repos", count=len(names), names=listed)


def jobs(service: ServiceConnection) -> str:
    counts: Dict[str, int] = {}
    for job in service.json("GET", "/v1/jobs")["jobs"]:
        counts[str(job["status"])] = counts.get(str(job["status"]), 0) + 1
    listed = ", ".join("%d %s" % (count, status) for status, count in sorted(counts.items()))
    return words("status_jobs", counts=listed) if counts else words("status_no_jobs")


def machines_or_none(service: Optional[ServiceConnection], config: Mapping[str, Any]) -> Dict[str, str]:
    """For `machine list`, which works while the service is off too."""
    try:
        return machines(service, config) if service else {}
    except (ServiceError, ServiceUnreachable):
        return {}


def _time(value: Any, config: Mapping[str, Any]) -> str:
    try:
        return datetime.datetime.fromtimestamp(value).strftime(config["time_format"])
    except (OverflowError, OSError, ValueError, TypeError):
        return "-"
