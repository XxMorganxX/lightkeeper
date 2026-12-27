"""Reading your settings, and the few edits that the command makes in them.

`lightkeeper.settings` says what may be in the file and reads it. Here is only what `init`, `join` and
`machine` write: a machine's entry. What you wrote stays, your `"//"` comments too.
"""

from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, List, Mapping, Tuple

from lightkeeper import settings as settings_library
from lightkeeper.common import private_files
from lightkeeper.common.paths import Home
from lightkeeper.control.remote.look import overlaps
from lightkeeper.control.words import ControlError, refuse
from lightkeeper.settings import Settings, SettingsError

FILE = "settings.json"
COMMENT = "//"
VERSION = 1


def load(home: Home, environment: Mapping[str, str]) -> Settings:
    try:
        return settings_library.load(environ=_for(home, environment))
    except SettingsError as error:
        raise _in_words(error) from None


def folder_of(home: Home, environment: Mapping[str, str]) -> str:
    try:
        return settings_library.find_folder(environ=_for(home, environment))
    except SettingsError as error:
        raise _in_words(error) from None


def _for(home: Home, environment: Mapping[str, str]) -> Dict[str, str]:
    """The folder in use belongs to this home, whatever the environment says."""
    return dict(environment, LIGHTKEEPER_HOME=home.root)


def _in_words(error: SettingsError) -> ControlError:
    return ControlError("\n  ".join(["your settings are not right, so nothing was changed or started:"] + list(error.problems)))


def added_machines(settings: Settings) -> Dict[str, Dict[str, Any]]:
    """The machines that this host reaches by ssh."""
    machines = {name: settings.machine(name) for name in sorted(settings.values.get("machines", {}))}
    return {name: machine for name, machine in machines.items() if machine["ssh"]}


# ---------------------------------------------------------------- choosing the folder


def choose_folder(home: Home, folder: str) -> str:
    """Your own settings folder, named with `--settings`. It is made when it is not there."""
    path = os.path.realpath(os.path.expanduser(folder))
    if path in ("/", os.path.realpath(os.path.expanduser("~"))) or any(
            overlaps(path, ours) for ours in (home.state, home.work, home.code)):
        raise refuse("bad_settings_folder", path=path)
    try:
        os.makedirs(path, mode=0o700, exist_ok=True)
    except OSError as error:
        raise refuse("folders_not_made", reason=error) from None
    return path


def remember(home: Home, folder: str) -> None:
    settings_library.remember_folder(home, None if folder == os.path.realpath(home.settings) else folder)


def start_file(folder: str) -> None:
    """An empty `settings.json` where there is none, because a folder that is named and has none stops
    everything."""
    if not os.path.lexists(os.path.join(folder, FILE)):
        private_files.write_private(os.path.join(folder, FILE), _text({"version": VERSION}))


# ---------------------------------------------------------------- editing


def set_folders(home: Home, environment: Mapping[str, str], machine: str, folders: List[str]) -> None:
    def change(entry: Dict[str, Any]) -> None:
        entry["folders"] = folders
    _change(home, environment, lambda machines: change(machines.setdefault(machine, {})))


def add_machine(home: Home, environment: Mapping[str, str], name: str, entry: Dict[str, Any]) -> None:
    def change(machines: Dict[str, Any]) -> None:
        there = machines.setdefault(name, {})
        if isinstance(there, dict) and there.get("ssh"):
            raise refuse("machine_twice", name=name)
        there.update(entry)
    _change(home, environment, change)


def remove_machine(home: Home, environment: Mapping[str, str], name: str) -> None:
    _change(home, environment, lambda machines: machines.pop(name, None))


def _change(home: Home, environment: Mapping[str, str], change: Callable[[Dict[str, Any]], Any]) -> None:
    """Writes the file only if the whole of it is right, before and after."""
    with _alone(home):
        load(home, environment)
        folder = folder_of(home, environment)
        if folder == os.path.realpath(home.settings):
            private_files.make_private_dir(folder)
        value, comments_twice = _read(folder)
        if comments_twice:
            raise refuse("comments_twice", path=os.path.join(folder, FILE))
        machines = value.setdefault("machines", {})
        change(machines)
        if not machines:
            del value["machines"]
        try:
            settings_library.check({"version": VERSION, "machines": machines})
        except SettingsError as error:
            raise _in_words(error) from None
        private_files.write_private(os.path.realpath(os.path.join(folder, FILE)), _text(value))


def _read(folder: str) -> Tuple[Dict[str, Any], bool]:
    """(what the file holds, whether two comments stand side by side: only one of them would survive)"""
    twice = []

    def pairs(found: List[Tuple[str, Any]]) -> Dict[str, Any]:
        if [name for name, _ in found].count(COMMENT) > 1:
            twice.append(True)
        return dict(found)
    try:
        with open(os.path.join(folder, FILE), encoding="utf-8-sig") as handle:
            return json.load(handle, object_pairs_hook=pairs), bool(twice)
    except FileNotFoundError:
        return {"version": VERSION}, False


def _text(value: Mapping[str, Any]) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


@contextmanager
def _alone(home: Home) -> Iterator[None]:
    """Two commands that edit at once must not lose one of the edits."""
    private_files.make_private_dir(home.state)
    descriptor = os.open(os.path.join(home.state, "settings.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def with_tilde(path: str) -> str:
    """With `~` where it fits, so the file reads the same on your other machines."""
    own = os.path.realpath(os.path.expanduser("~"))
    return "~" + path[len(own):] if path.startswith(own + os.sep) else path
