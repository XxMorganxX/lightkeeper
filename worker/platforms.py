"""Everything that differs between macOS and Linux.

A process's start is kept two ways. `identity` tells one process from a later one that got the same
number, across a restart of the worker. `at` is a time on the same clock as `clock_now()`, to tell
what started during a turn from what was there before it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Set

MACOS = "macos"
LINUX = "linux"

_PS = "/bin/ps"
_LSOF = "/usr/sbin/lsof"
_SYSCTL = "/usr/sbin/sysctl"
_CP = "/bin/cp"
_PROC = "/proc"
_TOOL_TIMEOUT_SECONDS = 30
_PLAIN_ENVIRONMENT = {"LC_ALL": "C", "LANG": "C", "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
_LSTART_FORMAT = "%a %b %d %H:%M:%S %Y"
# `ps` prints whole seconds, and the same process can be a second apart between two calls.
_MACOS_START_SLACK_SECONDS = 2
# Fields of /proc/<pid>/stat after the program's name, which is in brackets and may hold anything.
_STAT_GROUP = 2
_STAT_START_TICKS = 19


class ProcessToolError(Exception):
    """The system could not say which processes there are. What they hold is then unknown."""


class UnsupportedSystem(Exception):
    pass


class ProcessStart(NamedTuple):
    identity: str
    at: float


def system() -> str:
    if sys.platform == "darwin":
        return MACOS
    if sys.platform.startswith("linux"):
        return LINUX
    raise UnsupportedSystem("Lightkeeper runs on macOS and Linux, not on %s" % sys.platform)


def tool_folders() -> List[str]:
    """Where programs are installed for everybody, first the ones a person adds."""
    added = ["/opt/homebrew/bin", "/usr/local/bin"] if system() == MACOS else ["/usr/local/bin"]
    added.append("/usr/local/go/bin")  # where Go's own installer puts it, on both
    return added + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]


def claude_inbox_folders() -> List[str]:
    """Where Claude Code puts the socket of each session's inbox, which other sessions of the person write to."""
    return ["/tmp/cc-socks", "/tmp/cc-socks-%d" % os.getuid()]


def managed_settings_folder() -> str:
    """Where an organisation puts the Claude Code settings that no session can leave out. They can switch
    hooks off, so the isolation proof has to notice when they change."""
    return "/Library/Application Support/ClaudeCode" if system() == MACOS else "/etc/claude-code"


def copy_tree(source: str, destination: str) -> None:
    """Copy a folder to a path that does not exist yet, sharing disk blocks until one side changes where
    the disk can do that. Never hard links: those are one file, so an agent's change would reach the
    original."""
    share = ["-cR"] if system() == MACOS else ["-R", "--reflink=auto"]
    try:
        copied = subprocess.run([_CP] + share + ["--", source, destination], stdin=subprocess.DEVNULL,
                                capture_output=True).returncode == 0
    except OSError:
        copied = False
    if not copied:  # another disk, or a `cp` without the option
        shutil.rmtree(destination, ignore_errors=True)
        shutil.copytree(source, destination, symlinks=True)


# --- processes ----------------------------------------------------------------------------


def clock_now() -> float:
    """Now, on the clock that `ProcessStart.at` uses: the wall clock on macOS, time since the machine
    started on Linux, which setting the clock does not move."""
    if system() == MACOS:
        return time.time()
    return float(_read_proc("uptime").split()[0])


def boot_id() -> str:
    """Names this start of the machine. Process numbers begin anew with each."""
    if system() == MACOS:
        # Not `kern.boottime`: that moves when the clock is set.
        name = _run([_SYSCTL, "-n", "kern.bootsessionuuid"]).strip()
    else:
        name = _read_proc("sys", "kernel", "random", "boot_id").strip()
    if not name:
        raise ProcessToolError("the system did not say which start of the machine this is")
    return name


def same_start(recorded: Optional[str], seen: Optional[str]) -> bool:
    if not recorded or not seen:
        return False
    if recorded == seen:
        return True
    if system() == LINUX:
        return False
    first, second = _epoch(recorded), _epoch(seen)
    return first is not None and second is not None and abs(first - second) <= _MACOS_START_SLACK_SECONDS


def process_starts(pids: Iterable[int]) -> Dict[int, ProcessStart]:
    """The start of each of these processes that is still there."""
    wanted = sorted(set(pids))
    if not wanted:
        return {}
    return _starts_macos(wanted) if system() == MACOS else _starts_linux(wanted)


def group_members(group: int) -> List[int]:
    return _group_macos(group) if system() == MACOS else _group_linux(group)


def processes_inside(directory: str, since: float = 0.0) -> List[int]:
    """This user's processes whose current folder or any open file is inside `directory`, without this
    one. Raises when the system cannot say: an empty answer would read as nothing being there. A process
    that hides where it is counts as that only if its sandbox began at or after `since`."""
    places = {os.path.realpath(directory), os.path.abspath(directory)}
    found = _inside_macos(places) if system() == MACOS else _inside_linux(places, since)
    found.discard(os.getpid())
    return sorted(found)


def _is_inside(path: str, places: Set[str]) -> bool:
    return any(path == place or path.startswith(place.rstrip(os.sep) + os.sep) for place in places)


def _run(argv: Sequence[str]) -> str:
    try:
        return subprocess.run(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              env=_PLAIN_ENVIRONMENT, timeout=_TOOL_TIMEOUT_SECONDS).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ProcessToolError("could not run %s: %s" % (os.path.basename(argv[0]), error))


def _epoch(lstart: str) -> Optional[float]:
    try:
        return time.mktime(time.strptime(lstart, _LSTART_FORMAT))
    except (ValueError, OverflowError):
        return None


def _starts_macos(pids: Sequence[int]) -> Dict[int, ProcessStart]:
    # This process is asked for too: it is certainly there, so an answer without it is no answer.
    asked = sorted(set(pids) | {os.getpid()})
    found: Dict[int, ProcessStart] = {}
    for line in _run([_PS, "-o", "pid=,lstart=", "-p", ",".join(str(pid) for pid in asked)]).splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            identity = " ".join(parts[1].split())
            at = _epoch(identity)
            if at is not None:
                found[int(parts[0])] = ProcessStart(identity, at)
    if os.getpid() not in found:
        raise ProcessToolError("ps did not list the processes it was asked for")
    return {pid: start for pid, start in found.items() if pid in pids}


def _group_macos(group: int) -> List[int]:
    members, listed = [], 0
    for line in _run([_PS, "-axo", "pid=,pgid="]).splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            listed += 1
            if int(parts[1]) == group:
                members.append(int(parts[0]))
    if not listed:
        raise ProcessToolError("ps listed no process")
    return members


def _inside_macos(places: Set[str]) -> Set[int]:
    found: Set[int] = set()
    seen: Set[int] = set()
    pid = -1
    for line in _run([_LSOF, "-n", "-P", "-w", "-F", "pn", "-u", str(os.getuid())]).splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
            seen.add(pid)
        elif line.startswith("n") and _is_inside(line[1:], places):
            found.add(pid)
    # lsof ends with an error whenever one process would not be read, so its exit code says little. This
    # process is certainly there: a list without it is not the whole list.
    if os.getpid() not in seen:
        raise ProcessToolError("lsof did not list this user's processes")
    return found


def _read_proc(*parts: str) -> str:
    try:
        with open(os.path.join(_PROC, *parts), encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as error:
        raise ProcessToolError("could not read %s: %s" % (os.path.join(_PROC, *parts), error.strerror))


def _pids_linux() -> List[int]:
    try:
        pids = [int(name) for name in os.listdir(_PROC) if name.isdigit()]
    except OSError as error:
        raise ProcessToolError("could not list %s: %s" % (_PROC, error.strerror))
    if os.getpid() not in pids:
        raise ProcessToolError("%s does not list this process" % _PROC)
    return pids


def _stat_linux(pid: int) -> Optional[List[str]]:
    try:
        return _read_proc(str(pid), "stat").rpartition(")")[2].split()
    except ProcessToolError:
        return None  # it has ended


def _starts_linux(pids: Sequence[int]) -> Dict[int, ProcessStart]:
    # Ticks count from the last start of the machine, so the identity says which start that was.
    boot = boot_id()
    ticks_per_second = os.sysconf("SC_CLK_TCK")
    found = {}
    for pid in pids:
        fields = _stat_linux(pid)
        if fields and len(fields) > _STAT_START_TICKS:
            ticks = fields[_STAT_START_TICKS]
            found[pid] = ProcessStart("%s:%s" % (boot, ticks), int(ticks) / ticks_per_second)
    return found


def _group_linux(group: int) -> List[int]:
    members = []
    for pid in _pids_linux():
        fields = _stat_linux(pid)
        if fields and len(fields) > _STAT_GROUP and fields[_STAT_GROUP] == str(group):
            members.append(pid)
    return members


def _inside_linux(places: Set[str], since: float) -> Set[int]:
    found = set()
    for pid in _pids_linux():
        status = _status_linux(pid)
        if status.get("Uid", [""])[0] != str(os.getuid()):
            continue
        folder = os.path.join(_PROC, str(pid))
        links = [os.path.join(folder, "cwd")]
        try:
            links += [os.path.join(folder, "fd", name) for name in os.listdir(os.path.join(folder, "fd"))]
        except PermissionError:
            # A few of a user's own processes hide from that user, such as a login's sshd. One with a
            # second number, in a sandbox's own list of processes, may be a run's: it cannot be called
            # gone when it would not be read, unless its sandbox is older than the run. A browser's is.
            if _has_own_numbers(status) and _sandbox_began_since(pid, status, since):
                raise ProcessToolError("process %d (%s) would not be read, and it can be the session's" % (
                    pid, " ".join(status.get("Name", [])) or "?"))
            continue
        except OSError:
            continue  # it has ended
        if any(_is_inside(target, places) for target in map(_link_target, links) if target):
            found.add(pid)
    return found


def _has_own_numbers(status: Dict[str, List[str]]) -> bool:
    """Whether it is in a process list of its own, as what runs in a sandbox is."""
    return len(status.get("NSpid", [])) > 1


def _sandbox_began_since(pid: int, status: Dict[str, List[str]], since: float) -> bool:
    """Whether the sandbox this process is in began at or after `since`. Not the process itself: a tab
    opened during a turn is new, and its browser is not. The first process of the list is the last one up
    the line of parents that is still in one, and its start, unlike its files, everybody may read."""
    first = pid
    while True:
        parent = int((status.get("PPid") or ["0"])[0])
        status = _status_linux(parent)
        if not _has_own_numbers(status):
            break
        first = parent
    start = _starts_linux([first]).get(first)
    if start is None:  # it ended meanwhile, which says nothing of the others
        return _stat_linux(pid) is not None
    return start.at >= since


def _status_linux(pid: int) -> Dict[str, List[str]]:
    """/proc/<pid>/status, which everybody may read: name -> words. Empty when the process has ended."""
    try:
        lines = _read_proc(str(pid), "status").splitlines()
    except ProcessToolError:
        return {}
    return {name: value.split() for name, colon, value in (line.partition(":") for line in lines) if colon}


def _link_target(link: str) -> Optional[str]:
    try:
        return os.readlink(link)
    except OSError:
        return None
