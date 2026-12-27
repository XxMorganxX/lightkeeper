"""What a machine has and lacks, in words."""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Mapping, NamedTuple

from lightkeeper.common.paths import Home
from lightkeeper.control.remote import look
from lightkeeper.control.words import words

# How much a finding matters: nothing can run here; agents cannot, and the worker will say so on the
# page; or something is worth knowing.
STOPS = "stops"
LACKS = "lacks"
NOTE = "note"


class Finding(NamedTuple):
    weight: str
    text: str


def look_here(home: Home, machine: Mapping[str, Any], config: Mapping[str, Any]) -> Dict[str, Any]:
    """The facts about this machine. Your own PATH is searched too, after the usual places."""
    own_path = [folder for folder in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(folder)]
    return look.main(dict(look_arguments(machine, home.root, config), also_search=own_path), None)


def look_arguments(machine: Mapping[str, Any], lightkeeper_dir: str, config: Mapping[str, Any]) -> Dict[str, Any]:
    """`machine` is that machine's part of the settings."""
    return {"folders": machine["folders"], "programs": machine["programs"], "lightkeeper_dir": lightkeeper_dir,
            "git_identity": machine["git_identity"], "also_search": [], "tool_folders": config["tool_folders"],
            "tool_timeout_seconds": config["tool_timeout_seconds"]}


def cannot_be_closed(path: str, config: Mapping[str, Any]) -> bool:
    """Whether the rules that close a folder to agents would name another place than this path. The worker
    refuses every session then."""
    return re.search(config["unclosable_path_pattern"], path) is not None


def is_older(version: str, wanted: str) -> bool:
    """False for a version that is not plain numbers: the program itself says what is wrong with that one."""
    try:
        numbers, least = ([int(part) for part in one.split(".")] for one in (version, wanted))
    except ValueError:
        return False
    return numbers < least


def cannot_reach_keychain(facts: Mapping[str, Any]) -> bool:
    """On a Mac reached over ssh, Claude Code's login is in a keychain only that Mac's own login
    session can open, so a signed-in claude looks signed out."""
    return facts["platform"] == "darwin" and facts["claude_signed_in"] is False


def findings(facts: Mapping[str, Any], config: Mapping[str, Any], over_ssh: bool, page: bool = True) -> List[Finding]:
    """`page`: whether the page is to run there too."""
    tools, found = facts["tools"], []

    def add(weight: str, message: str, **values: Any) -> None:
        found.append(Finding(weight, words(message, **values)))

    if facts["is_root"]:
        add(STOPS, "lacks_not_root")
    if not facts["folders"]:
        add(LACKS, "lacks_folders")
    any_good = any(folder["exists"] and folder["readable"] for folder in facts["folders"])
    for folder in facts["folders"]:
        if not folder["exists"]:
            add(LACKS if any_good else STOPS, "lacks_folder", path=folder["path"])
        elif not folder["readable"]:
            add(LACKS if any_good else STOPS, "lacks_readable_folder", path=folder["path"])
        if folder["overlaps"]:
            add(STOPS, "lacks_apart_folders", path=folder["path"], other=facts["lightkeeper_dir"])
    for path in [folder["path"] for folder in facts["folders"]] + [facts["lightkeeper_dir"]]:
        if cannot_be_closed(path, config):
            add(STOPS, "lacks_closable_path", path=path)
    for name in facts["programs_missing"]:
        add(STOPS, "lacks_named_program", name=name)
    if facts["taken"]:
        add(STOPS, "refused_" + facts["taken"], path=facts["lightkeeper_dir"])
    if not facts["socket_path_fits"]:
        add(STOPS, "lacks_short_path", path=facts["lightkeeper_dir"])
    if not facts["agents_kept_apart"]:
        add(LACKS, "lacks_closed_home", path=facts["lightkeeper_dir"])
    if not facts["git_works"]:
        add(STOPS, "lacks_git")
    elif facts["git_version"] and is_older(facts["git_version"], config["git_version_min"]):
        add(STOPS, "lacks_newer_git", version=facts["git_version"], wanted=config["git_version_min"])
    elif not facts["git_has_your_name"]:
        add(NOTE, "lacks_git_name")
    if not tools["claude"]:
        add(STOPS, "lacks_claude")
    elif facts["claude_version"] is None:
        add(STOPS, "lacks_working_claude", path=tools["claude"])
    elif over_ssh and cannot_reach_keychain(facts):
        add(LACKS, "lacks_keychain")
    elif facts["claude_signed_in"] is False:
        add(LACKS, "lacks_claude_login")
    elif facts["claude_signed_in"] is None:
        add(NOTE, "claude_login_unknown")
    if facts["claude_version"] and is_older(facts["claude_version"], config["claude_version_min"]):
        add(LACKS, "lacks_newer_claude", version=facts["claude_version"], wanted=config["claude_version_min"])
    if facts["platform"].startswith("linux"):
        for name in ("bwrap", "socat"):
            if not tools[name]:
                add(LACKS, "lacks_" + name)
        if tools["bwrap"] and not facts["sandbox_starts"]:
            add(LACKS, "lacks_user_namespaces")
    elif facts["platform"] != "darwin":
        add(STOPS, "lacks_known_system", platform=facts["platform"])
    if facts["free_bytes"] < config["free_bytes_min"]:
        add(LACKS, "lacks_disk", free=_gigabytes(facts["free_bytes"]), wanted=_gigabytes(config["free_bytes_min"]))
    if page and is_older(facts["node_version"] or "0", config["node_version_min"]):
        add(LACKS, "lacks_node", wanted=config["node_version_min"], version=facts["node_version"] or "-")
    if not tools["gh"]:
        add(NOTE, "lacks_gh")
    elif not facts["gh_signed_in"]:
        add(NOTE, "lacks_gh_login")
    return found


def has(facts: Mapping[str, Any]) -> str:
    """One line of what is there."""
    return words("machine_has", python=facts["python_version"], platform=facts["platform"],
                 claude=facts["claude_version"] or "-", free=_gigabytes(facts["free_bytes"]),
                 folders=", ".join(folder["path"] for folder in facts["folders"]) or "-")


def _gigabytes(count: int) -> str:
    return "%.1f GB" % (count / 1e9)
