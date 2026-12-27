"""What a machine has. It changes nothing, and runs on another machine or on your own."""

from __future__ import annotations

import json
import os
import shutil
import sys
from typing import Any, Dict, Mapping, Optional, Sequence

from lightkeeper.common.closed_folders import closed_by_claude_code
from lightkeeper.common.paths import SOCKET_PATH_MAX, Home
from lightkeeper.control.remote import shared

TOOLS = ("git", "claude", "gh", "node", "codex", "ffmpeg", "bwrap", "socat")


def main(arguments: Mapping[str, Any], payload: Any) -> Dict[str, Any]:
    home = Home(arguments["lightkeeper_dir"])
    path = shared.search_path(arguments["tool_folders"])
    searched = path + shared.search_path(arguments["also_search"])
    named = arguments["programs"]
    tools = {name: _tool(name, named, searched) for name in TOOLS}
    path = shared.child_path(path, tools)
    environment = shared.clean_environment(path)
    seconds = arguments["tool_timeout_seconds"]
    return {
        "platform": sys.platform, "python": _tool("python", named, []) or sys.executable,
        "python_version": "%d.%d" % sys.version_info[:2],
        "is_root": os.getuid() == 0, "lightkeeper_dir": home.root,
        "socket_path_fits": max(len(os.fsencode(one)) for one in (
            home.forwarded_socket, home.service_socket)) <= SOCKET_PATH_MAX,
        "agents_kept_apart": closed_by_claude_code(home.work, os.path.expanduser("~")),
        "free_bytes": _free_bytes(home.root), "tools": tools, "path": path,
        # A program that you named and that is not there. The one found by itself is not used in its place.
        "programs_missing": sorted(name for name in named if _tool(name, named, []) is None),
        "folders": [_folder(folder, home) for folder in arguments["folders"]],
        "git_works": _works(tools["git"], ["--version"], environment, seconds),
        "git_version": _git_version(tools["git"], environment, seconds),
        "git_has_your_name": arguments["git_identity"] is not None or all(
            _works(tools["git"], ["config", "--get", name], environment, seconds) for name in ("user.name", "user.email")),
        "node_version": _version(tools["node"], environment, seconds),
        "claude_version": _version(tools["claude"], environment, seconds),
        "claude_signed_in": _claude_signed_in(tools["claude"], environment, seconds),
        "gh_signed_in": _works(tools["gh"], ["auth", "status"], environment, seconds),
        "sandbox_starts": _sandbox_starts(tools["bwrap"], environment, seconds),
        "worker_running": shared.is_running(shared.worker_record(home)),
        # Asked for an added machine only: your own machine's folder is an installation, as it should be.
        "taken": shared.taken(home, arguments["owner"]) if "owner" in arguments else None,
    }


def _tool(name: str, named: Mapping[str, str], path: Sequence[str]) -> Optional[str]:
    if name not in named:
        return shared.find_tool(name, path)
    program = os.path.expanduser(named[name])
    return program if os.path.isabs(program) and os.access(program, os.X_OK) and os.path.isfile(program) else None


def _works(tool: Optional[str], arguments: Sequence[str], environment: Mapping[str, str], seconds: float) -> bool:
    """macOS has a `git` that only offers to install the real one, so finding a tool is not enough."""
    return tool is not None and shared.ask([tool, *arguments], environment, seconds)[0] == 0


def _version(tool: Optional[str], environment: Mapping[str, str], seconds: float) -> Optional[str]:
    if tool is None:
        return None
    code, said = shared.ask([tool, "--version"], environment, seconds)
    return said.split()[0].lstrip("v") if code == 0 and said.split() else None


def _git_version(git: Optional[str], environment: Mapping[str, str], seconds: float) -> Optional[str]:
    """It says `git version 2.39.5 (Apple Git-154)`."""
    words = [] if git is None else shared.ask([git, "--version"], environment, seconds)[1].split()
    return words[2] if words[:2] == ["git", "version"] and len(words) > 2 else None


def _claude_signed_in(claude: Optional[str], environment: Mapping[str, str], seconds: float) -> Optional[bool]:
    """What Claude Code says about itself, or None. It can say yes for a login that has ended; only
    a real call shows that, and the worker's isolation proof is one."""
    if claude is None:
        return None
    try:
        said = json.loads(shared.ask([claude, "auth", "status", "--json"], environment, seconds)[1])["loggedIn"]
    except (ValueError, KeyError, TypeError):
        return None
    return said if isinstance(said, bool) else None


def _sandbox_starts(bwrap: Optional[str], environment: Mapping[str, str], seconds: float) -> Optional[bool]:
    """Linux only. Some systems have bubblewrap and forbid the user namespaces it needs."""
    if not sys.platform.startswith("linux"):
        return None
    return _works(bwrap, ["--ro-bind", "/", "/", "--unshare-user", "--unshare-net", "--", "/bin/true"],
                  environment, seconds)


def _free_bytes(path: str) -> int:
    while not os.path.exists(path):
        path = os.path.dirname(path)
    return shutil.disk_usage(path).free


def _folder(named: str, home: Home) -> Dict[str, Any]:
    path = os.path.realpath(os.path.expanduser(named))
    return {"path": path, "exists": os.path.isdir(path), "readable": os.access(path, os.R_OK | os.X_OK),
            "overlaps": overlaps(path, home.root)}


def overlaps(one: str, other: str) -> bool:
    """Whether one folder holds the other. Agents are denied every code folder whole, so a run's own copy
    inside one would be denied to the run."""
    return os.path.commonpath([one, other]) in (one, other)
