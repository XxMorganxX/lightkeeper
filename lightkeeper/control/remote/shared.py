"""What more than one of the programs needs."""

from __future__ import annotations

import fcntl
import glob
import os
import pwd
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

from lightkeeper.common import private_files
from lightkeeper.common.paths import Home


class Refused(Exception):
    """A reason not to go on. Control has the words for each code."""

    def __init__(self, code: str, **values: Any):
        super().__init__(code)
        self.code = code
        self.values = values


# ---------------------------------------------------------------- the environment of what we start


def account() -> Tuple[str, str]:
    """(name, shell). Claude Code finds its login by the account's name, so `USER` must always be
    set, and it runs commands with bash or zsh only."""
    entry = pwd.getpwuid(os.getuid())
    shell = entry.pw_shell if os.path.basename(entry.pw_shell) in ("bash", "zsh") else "/bin/bash"
    return entry.pw_name, shell


def clean_environment(path: Sequence[str], passed: Iterable[str] = ()) -> Dict[str, str]:
    """A short known environment, so nothing a process does depends on what its starter had set.
    `passed` names the few variables that are carried over when they are there."""
    name, shell = account()
    environment = {
        "HOME": os.environ.get("HOME") or os.path.expanduser("~"), "USER": name, "LOGNAME": name,
        "SHELL": shell, "LANG": "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8",
        "TMPDIR": os.environ.get("TMPDIR") or "/tmp", "PATH": os.pathsep.join(path)}
    environment.update((key, os.environ[key]) for key in passed if os.environ.get(key))
    return environment


def part_environment(home: Home, code_folder: str, path: Sequence[str], passed: Iterable[str] = ()) -> Dict[str, str]:
    """For one part, run from its code folder. No bytecode is written, because a code folder is never
    changed once it is there."""
    environment = clean_environment(path, passed)
    environment.update(LIGHTKEEPER_HOME=home.root, PYTHONPATH=code_folder,
                       LIGHTKEEPER_CODE=os.path.basename(code_folder),
                       PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1")
    return environment


# ---------------------------------------------------------------- finding tools


def _by_number(path: str) -> List[Any]:
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", path)]


def search_path(folders: Sequence[str]) -> List[str]:
    """The folders that exist. A `*` takes every match, the highest version first. An ssh command gets
    no login shell, so its own PATH lacks most of the places tools are installed in."""
    found: List[str] = []
    for folder in folders:
        matches = glob.glob(os.path.expanduser(folder))
        for match in sorted(matches, key=_by_number, reverse=True):
            if os.path.isabs(match) and os.path.isdir(match) and match not in found:
                found.append(match)
    return found


def find_tool(name: str, path: Sequence[str]) -> Optional[str]:
    return shutil.which(name, path=os.pathsep.join(path)) if path else None


def child_path(path: Sequence[str], tools: Mapping[str, Optional[str]]) -> List[str]:
    """`path` and the folder of every tool found: a claude installed by npm needs the node beside it."""
    folders = list(path)
    for tool in tools.values():
        if tool and os.path.dirname(tool) not in folders:
            folders.append(os.path.dirname(tool))
    return folders


def ask(argv: Sequence[str], environment: Mapping[str, str], timeout: float) -> Tuple[Optional[int], str]:
    """(exit code, stdout). The code is None when it could not be run or did not end in time."""
    try:
        done = subprocess.run(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=dict(environment), timeout=timeout,
                              cwd=environment.get("HOME", "/"))
    except (OSError, subprocess.TimeoutExpired):
        return None, ""
    return done.returncode, done.stdout.decode("utf-8", "replace")


# ---------------------------------------------------------------- which process is which


def start_mark(pid: int) -> Optional[str]:
    """Something that differs between two processes that had the same pid, or None when there is none
    with it. Pids are reused, so a pid alone is never enough to signal a process."""
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as handle:
                fields = handle.read().rpartition(")")[2].split()
            with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as handle:
                boot = handle.read().strip()
        except OSError:
            return None
        return None if fields[0] in ("Z", "X") else "%s %s" % (boot, fields[19])
    # UTC, or the same process would seem another one after the clocks change.
    code, said = ask(["/bin/ps", "-o", "stat=,lstart=", "-p", str(pid)],
                     {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "TZ": "UTC", "HOME": "/"}, 10)
    words = said.split()
    return None if code != 0 or not words or words[0].startswith("Z") else " ".join(words[1:])


def is_running(record: Any) -> bool:
    """Whether the process a record names, `{"pid", "started"}`, is still that process."""
    if not isinstance(record, dict) or not isinstance(record.get("pid"), int) or record["pid"] <= 1:
        return False
    return bool(record.get("started")) and start_mark(record["pid"]) == record["started"]


# ---------------------------------------------------------------- Lightkeeper's folders on a machine


OURS = {"settings", "state", "work", "code"}


def home_at(folder: str) -> Home:
    """Its mode is about to be set to 0700, so a folder that is somebody's already is refused."""
    home = Home(folder)
    if home.root in ("/", os.path.realpath(os.path.expanduser("~"))):
        raise Refused("lightkeeper_dir_too_wide", path=home.root)
    try:
        held = set(os.listdir(home.root))
    except FileNotFoundError:
        return home
    except OSError as error:
        raise Refused("folders", reason=str(error))
    if held - {".DS_Store"} and not held & OURS:
        raise Refused("lightkeeper_dir_in_use", path=home.root)
    return home


def owner_of(home: Home) -> Optional[str]:
    """The installation that uses this folder for a machine it added, or None."""
    try:
        with open(home.owner_file, encoding="ascii", errors="replace") as handle:
            return handle.read().strip()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise Refused("folders", reason=str(error))


def taken(home: Home, owner: str) -> Optional[str]:
    """Why the installation `owner` may not use this folder, as a code, or None when it may. Two in one
    folder would replace each other's worker, and lose the results and reports that wait there."""
    marked = owner_of(home)
    if marked is not None:
        return None if marked == owner else "lightkeeper_dir_of_another"
    if os.path.lexists(home.identity_file) or os.path.lexists(home.service_state):
        return "lightkeeper_dir_is_an_installation"
    return None


def home_for(arguments: Mapping[str, Any]) -> Home:
    """The folder control asks for, which must be free or its own already. For every program that changes
    or runs something in it."""
    home = home_at(arguments["lightkeeper_dir"])
    reason = taken(home, arguments["owner"])
    if reason:
        raise Refused(reason, path=home.root)
    return home


def make_layout(home: Home) -> None:
    """The folders a worker needs, private to the account."""
    try:
        for folder in (home.root, home.state, home.worker_state, home.keys, home.logs, home.work, home.code):
            private_files.make_private_dir(folder)
    except (OSError, private_files.NotPrivate) as error:
        raise Refused("folders", reason=str(error))


@contextmanager
def one_at_a_time(home: Home) -> Iterator[None]:
    """Two starts at once would make two workers."""
    descriptor = os.open(os.path.join(home.worker_state, "control.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def worker_record(home: Home) -> Dict[str, Any]:
    """What was written when the worker was started here, or {}."""
    return read_object(home.worker_process_file)


# ---------------------------------------------------------------- the host


def is_locked(path: str) -> bool:
    """Whether some process holds the lock on this file. It makes nothing."""
    try:
        descriptor = os.open(path, os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(descriptor)


def read_object(path: str) -> Dict[str, Any]:
    """The JSON object in a file of ours, or {}."""
    try:
        found = private_files.read_json(path)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def code_in_use(home: Home) -> Optional[str]:
    """The hash of the code that `up` runs here, or ran last."""
    code = read_object(home.code_file).get("hash")
    try:
        return code if isinstance(code, str) and os.path.isdir(home.code_version(code)) else None
    except ValueError:
        return None


def host_at(folder: str) -> Tuple[Home, str]:
    """(its folders, the hash of its code) of a host that another machine reached over ssh."""
    home = Home(folder)
    identity = read_object(home.identity_file)
    if identity.get("role") != "host":
        raise Refused("not_a_host" if identity else "no_lightkeeper_there", path=home.root)
    code = code_in_use(home)
    if code is None:
        raise Refused("host_never_ran")
    return home, code
