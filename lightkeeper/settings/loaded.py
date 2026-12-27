"""Settings that were read and found right, and the part of them that travels to a joined machine.

What names a path or a program, or runs outside the sandbox, never travels: `setup_commands` sent by
the service would turn a bad service into a shell on every machine.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .checking import SettingsError, check, overlaps
from .schema import ANY_NAME, COMMENT, KEYS, SCHEMA, TREE, Branch, entries, key_at, message, where

FROM_THE_HOST = ("host", "both")
_WORKER_PARTS = ("worker:", "isolation:")
_DIGEST = re.compile(r"[0-9a-f]{64}")


class TooOld(SettingsError):
    """The host sets a limit that this machine's Lightkeeper does not know. It must take no work: running
    without that limit would be looser than the host asks for."""


class Settings:
    """What a person set, checked. Empty when they set nothing."""

    def __init__(self, values: Optional[Mapping[str, Any]] = None, folder: Optional[str] = None,
                 digest: Optional[str] = None, ignored: Sequence[str] = ()):
        self.values: Dict[str, Any] = copy.deepcopy(dict(values or {}))
        self.folder = folder
        self.digest = digest or _digest(self.values)
        self.ignored = list(ignored)  # keys from a newer host that change nothing about safety

    def names(self, of_a_joined_machine: bool = False) -> List[str]:
        """Which keys are set, for the trace. Never a value. `of_a_joined_machine`: only those that count in the
        file of a machine that has a host."""
        return [where(path) for key, path, _ in entries(self.values) if not of_a_joined_machine or KEYS[key]["from"] == "both"]

    def get(self, key: str) -> Any:
        """What was set, or the default. For one machine's keys use `machine`."""
        value: Any = self.values
        for step in key.split("."):
            value = value.get(step, _UNSET) if isinstance(value, dict) else _UNSET
        return copy.deepcopy(KEYS[key]["default"] if value is _UNSET else value)

    def machine(self, name: str) -> Dict[str, Any]:
        """Every setting of one machine, with the defaults of those that are not set."""
        start = "machines.%s." % ANY_NAME
        given = self.values.get("machines", {}).get(name, {})
        return {key[len(start):]: copy.deepcopy(given.get(key[len(start):], spec["default"]))
                for key, spec in KEYS.items() if key.startswith(start)}


_UNSET = object()


def _digest(values: Mapping[str, Any]) -> str:
    text = json.dumps(values, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def folder_problems(settings: Settings, machine: str, home: str) -> List[str]:
    """What is wrong with this machine's code folders, now that links can be followed. `check` compares
    only the words, because a folder may be on a machine that is not here."""
    own = os.path.realpath(home)
    return [message("folder_holds_lightkeeper", where=where(("machines", machine, "folders", number)), own=own)
            for number, folder in enumerate(settings.machine(machine)["folders"])
            if overlaps(os.path.realpath(os.path.expanduser(folder)), own)]


# ---------------------------------------------------------------- from the host to a joined machine


def for_worker(settings: Settings) -> Dict[str, Any]:
    """What a joined machine may be sent. The digest is of this part alone, so a change of the page's
    port does not restart every worker."""
    sent: Dict[str, Any] = {}
    for key, path, value in entries(settings.values):
        if _may_travel(key):
            at = sent
            for step in path[:-1]:
                at = at.setdefault(step, {})
            at[path[-1]] = copy.deepcopy(value)
    return {"digest": _digest(sent), "version": SCHEMA["version"], "settings": sent}


def _may_travel(key: str) -> bool:
    spec = KEYS[key]
    targets = spec.get("to", []) + spec.get("to_templates", [])
    return spec["from"] in FROM_THE_HOST and any(target.startswith(_WORKER_PARTS) for target in targets)


def from_host(answer: Any) -> Settings:
    """What the host sent, checked by this machine's own rules. The host is not trusted with more than
    its own file could say, and with nothing about this machine itself."""
    if (not isinstance(answer, dict) or not isinstance(answer.get("settings"), dict)
            or not isinstance(answer.get("digest"), str) or not _DIGEST.fullmatch(answer["digest"])):
        raise SettingsError([message("from_host_broken")])
    if answer.get("version") != SCHEMA["version"]:
        raise TooOld([message("from_host_too_new", where="version")])
    ignored: List[str] = []
    known = _known(answer["settings"], TREE, (), ignored)
    not_theirs = [message("from_host_not_yours_to_set", where=where(path))
                  for path in _paths(known, TREE, ()) if not _may_travel(str(key_at(path)))]
    if not_theirs:
        raise SettingsError(not_theirs)
    # The host's own digest is kept: with a newer host this machine would work out another one for ever.
    return Settings(check(known), digest=answer["digest"], ignored=ignored)


def _known(values: Mapping[str, Any], branch: Branch, path: Tuple[str, ...], ignored: List[str]) -> Dict[str, Any]:
    """Without the keys this version does not have. One about isolation is never dropped."""
    found = {}
    for name, value in values.items():
        below = branch.under.get(name, branch.under.get(ANY_NAME))
        if below is None:
            if name == COMMENT:
                continue
            if path[:1] == ("isolation",):
                raise TooOld([message("from_host_too_new", where=where(path + (name,)))])
            ignored.append(where(path + (name,)))
        elif isinstance(below, Branch) and isinstance(value, dict):
            found[name] = _known(value, below, path + (name,), ignored)
        else:
            found[name] = value
    return found


def _paths(values: Mapping[str, Any], branch: Branch, path: Tuple[str, ...]) -> List[Tuple[str, ...]]:
    found = []
    for name, value in values.items():
        below = branch.under.get(name, branch.under.get(ANY_NAME))
        if isinstance(below, Branch):
            found += _paths(value, below, path + (name,)) if isinstance(value, dict) else []
        else:
            found.append(path + (name,))
    return found
