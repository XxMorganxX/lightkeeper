"""Finding the settings folder and reading it.

A folder that someone named and that is not there stops everything. Going on with the app's own
settings would quietly drop the limits the person put on their agents.
"""

from __future__ import annotations

import json
import os
import stat
from typing import Any, Dict, List, Mapping, Optional, Tuple

from lightkeeper.common.paths import Home, whole_path
from lightkeeper.common.private_files import make_private_dir, write_private

from .checking import SettingsError, check
from .loaded import Settings
from .schema import COMMENT, FILE, MESSAGES, SCHEMA, Path, fill, message, shown, where

SETTINGS_VARIABLE = "LIGHTKEEPER_SETTINGS"


def find_folder(given: Optional[str] = None, environ: Optional[Mapping[str, str]] = None) -> str:
    """The settings folder: the one given, else LIGHTKEEPER_SETTINGS, else the one that
    `state/settings-folder` names, else `settings/` under LIGHTKEEPER_HOME."""
    return _find(given, environ)[0]


def load(given: Optional[str] = None, environ: Optional[Mapping[str, str]] = None) -> Settings:
    """Reads and checks the whole file. `SettingsError` with everything that is wrong. With no folder
    named and no file there, the settings are empty: that is the normal first run."""
    folder, named_by = _find(given, environ)
    if not os.path.isdir(folder):
        if named_by is None and not os.path.lexists(folder):
            return Settings(folder=folder)
        raise SettingsError([message("folder_missing", folder=folder, named_by=named_by or folder)])
    if not os.path.lexists(os.path.join(folder, FILE)):
        if named_by is None:
            return Settings(folder=folder)
        raise SettingsError([message("folder_empty", folder=folder, named_by=named_by)])
    raw, twice = _parse(_read_settings_file(folder))
    try:
        values = check(raw, lambda name, path: _read_text(folder, name, path))
    except SettingsError as error:
        raise SettingsError(twice + error.problems) from None
    if twice:
        raise SettingsError(twice)
    return Settings(values, folder=folder)


def remember_folder(home: Home, folder: Optional[str]) -> None:
    """Writes down which folder is in use, for programs that see no shell variables. None: the usual one."""
    if folder is None:
        if os.path.lexists(home.settings_folder_file):
            os.unlink(home.settings_folder_file)
        return
    make_private_dir(home.state)
    write_private(home.settings_folder_file, whole_path(folder, "The settings folder") + "\n")


def _find(given: Optional[str], environ: Optional[Mapping[str, str]]) -> Tuple[str, Optional[str]]:
    """(the folder, what names it, or None when nothing does)"""
    environ = os.environ if environ is None else environ
    words = MESSAGES["named_by"]
    if given:
        # Typed by a person standing in some folder, so it may be written from there.
        return os.path.realpath(os.path.expanduser(given)), words["argument"]
    if environ.get(SETTINGS_VARIABLE):
        return _named(environ[SETTINGS_VARIABLE], words["environment"])
    home = Home.find(environ)
    try:
        with open(home.settings_folder_file, encoding="utf-8") as handle:
            written = handle.read().rstrip("\n")
    except FileNotFoundError:
        return os.path.realpath(home.settings), None
    except (OSError, UnicodeDecodeError):
        written = ""
    return _named(written, fill(words["remembered"], {"path": home.settings_folder_file}))


def _named(text: str, named_by: str) -> Tuple[str, str]:
    try:
        return os.path.realpath(whole_path(text, named_by)), named_by
    except ValueError:
        raise SettingsError([message("folder_not_whole", named_by=named_by)]) from None


# ---------------------------------------------------------------- files


class _Refused(Exception):
    """The name of a reason, or a whole sentence when `said` is set."""

    def __init__(self, reason: str, said: Optional[str] = None):
        super().__init__(reason)
        self.reason, self.said = reason, said


def _read_inside(folder: str, name: str, most: int) -> str:
    """The text of a file that is in the folder, belongs to the person, and that nobody else can change."""
    path = os.path.join(folder, name)
    real = os.path.realpath(path)
    if not os.path.lexists(path):
        raise _Refused("missing")
    # Agents are kept out of this folder, and a link leads to where they are not.
    if not real.startswith(folder.rstrip("/") + "/"):
        raise _Refused("link")
    try:
        inside = folder
        _check_owner(inside, os.stat(inside))
        for step in os.path.relpath(os.path.dirname(real), folder).split(os.sep):
            inside = os.path.normpath(os.path.join(inside, step))
            _check_owner(inside, os.stat(inside))
        # Not blocking, or a pipe in place of the file would hold the program for ever.
        descriptor = os.open(real, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            found = os.fstat(descriptor)
            if not stat.S_ISREG(found.st_mode):
                raise _Refused("not_plain")
            _check_owner(real, found)
            with os.fdopen(descriptor, "rb", closefd=False) as handle:
                content = handle.read(most + 1)
        finally:
            os.close(descriptor)
    except FileNotFoundError:
        raise _Refused("missing") from None
    except OSError:
        raise _Refused("unreadable") from None
    if len(content) > most:
        raise _Refused("too_large")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _Refused("not_text") from None


def _check_owner(path: str, found: os.stat_result) -> None:
    """The settings name commands that run as the person. Writing by the group is fine: many systems
    give each account a group of its own and let it write."""
    if found.st_uid not in (os.geteuid(), 0):
        raise _Refused("owner", message("not_yours", path=path))
    if found.st_mode & stat.S_IWOTH:
        raise _Refused("owner", message("others_can_change", path=path))


def _read_settings_file(folder: str) -> str:
    most = SCHEMA["limits"]["settings_file_bytes"]
    try:
        return _read_inside(folder, FILE, most)
    except _Refused as refused:
        name = "unreadable" if refused.reason == "missing" else refused.reason
        raise SettingsError([refused.said or message("settings_" + name, folder=folder, most=most // 1024)]) from None


def _read_text(folder: str, name: str, path: Path) -> Tuple[Optional[str], Optional[str]]:
    most = SCHEMA["limits"]["text_file_bytes"]
    try:
        return _read_inside(folder, name, most), None
    except _Refused as refused:
        return None, refused.said or message("file_" + refused.reason, where=where(path), name=shown(name), most=most // 1024)


def _parse(text: str) -> Tuple[Any, List[str]]:
    """(what the file holds, a problem for each name that is there twice). JSON lets the last one win, and
    a limit written first would be lost without a word."""
    twice: List[str] = []

    def once(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        found: Dict[str, Any] = {}
        for name, value in pairs:
            if name in found and name != COMMENT:
                twice.append(message("twice", name=shown(name)))
            found[name] = value
        return found

    def no_such_number(_: str) -> None:
        raise ValueError("not a JSON number")

    try:
        return json.loads(text, object_pairs_hook=once, parse_constant=no_such_number), twice
    except json.JSONDecodeError as error:
        raise SettingsError([message("not_json", line=error.lineno)]) from None
    except (ValueError, RecursionError):
        raise SettingsError([message("not_json_no_line")]) from None
