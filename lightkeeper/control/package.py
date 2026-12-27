"""The code itself: which version this checkout is, and its copy in `code/<hash>/`.

Every part runs from such a copy, on the host too. The checkout is yours to pull into and to edit, and the
hook that guards a run is read from disk on every tool call.
"""

from __future__ import annotations

import io
import sys
from typing import Any, Dict, Mapping, Sequence

from lightkeeper.common import private_files, version
from lightkeeper.common.paths import Home
from lightkeeper.control.keys import KeyRing
from lightkeeper.control.remote import install_code, shared
from lightkeeper.control.remote.send_code import packed
from lightkeeper.control.service_tool import KeyCommands
from lightkeeper.control.words import refuse


class Package:
    def __init__(self, home: Home, config: Mapping[str, Any], root: str = version.ROOT):
        self._home = home
        self._config = config
        self.root = root
        try:
            self.hash = version.tree_hash(root)
            self.version = version.version(root)
        except (OSError, ValueError) as error:
            raise refuse("checkout_not_whole", reason=error) from None

    @property
    def folder(self) -> str:
        """Where this version runs from, once it is installed."""
        return self._home.code_version(self.hash)

    def archive(self) -> bytes:
        """The code as it was when this was made. The checkout can have changed since, by a `git pull`; the installed
        copy has not."""
        return packed(self.folder if install_code.holds_exactly(self._home, self.hash) else self.root)

    def install(self) -> None:
        install_code.put(self._home, self.hash, io.BytesIO(self.archive()), self._config["unfinished_code_seconds"])

    def use(self) -> None:
        """From now on this is the code in use here: joined machines ask for it by this hash."""
        note_code(self._home, self.hash, self.version)


def note_code(home: Home, code: str, version_text: Any) -> None:
    private_files.write_private_json(home.code_file, {"hash": code, "version": version_text})


def code_folder(home: Home, package: Package) -> str:
    """The code that runs here, or this checkout before the first `up`. A newer checkout must not open the
    database of a service that is still running older code."""
    code = shared.code_in_use(home)
    return home.code_version(code) if code else package.root


def environment(home: Home, config: Mapping[str, Any], folder: str, path: Sequence[str] = ()) -> Dict[str, str]:
    return shared.part_environment(home, folder, list(path) or shared.search_path(config["tool_folders"]),
                                   config["environment_passed"])


def key_ring(home: Home, config: Mapping[str, Any], package: Package) -> KeyRing:
    folder = code_folder(home, package)
    return KeyRing(home, KeyCommands(home, sys.executable, environment(home, config, folder),
                                     config["key_command_timeout_seconds"]))
