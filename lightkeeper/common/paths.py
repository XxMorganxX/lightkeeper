"""Where everything is.

One folder holds it all, so one entry in the deny list covers what agents may not see. `work/` is
outside `state/` because agents are denied `state/`, and a denied folder that held a run's own
worktree would break the run.

No other file writes one of these paths down. `home.js` is the same list for the page, and
`cases.json` holds both to it.
"""

from __future__ import annotations

import json
import os
import re
from typing import Mapping, Optional

HOME_VARIABLE = "LIGHTKEEPER_HOME"
DEFAULT_HOME = "~/.lightkeeper"
# A Unix socket's path has a hard limit: 104 bytes on macOS, 108 on Linux, with the closing NUL.
SOCKET_PATH_MAX = 103
_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_CODE_HASH = re.compile(r"[0-9a-f]{64}")


def whole_path(text: str, what: str, home: Optional[str] = None) -> str:
    """The path with `~` filled in. One that depends on the folder a program was started in is refused:
    each part starts somewhere else, so they would not agree on it."""
    if text == "~" or text.startswith("~/"):
        text = (os.path.expanduser("~") if home is None else home) + text[1:]
    if not text.startswith("/") or "\0" in text:
        raise ValueError("%s must be a whole path, such as /srv/lightkeeper or ~/lightkeeper" % what)
    # `normpath` leaves two slashes at the front alone.
    return "/" + os.path.normpath(text).lstrip("/")


class Home:
    def __init__(self, root: str):
        self.root = os.path.realpath(whole_path(root, HOME_VARIABLE))

    @classmethod
    def find(cls, environment: Optional[Mapping[str, str]] = None) -> "Home":
        environment = os.environ if environment is None else environment
        return cls(environment.get(HOME_VARIABLE) or DEFAULT_HOME)

    @classmethod
    def elsewhere(cls, root: str) -> "Home":
        """The folder of another machine, as that machine resolved it. Looking its path up here would give
        this machine's answer: on macOS `/home` is a link to somewhere else."""
        home = cls.__new__(cls)
        home.root = root
        return home

    def _in(self, *parts: str) -> str:
        return os.path.join(self.root, *parts)

    # --- the four folders -------------------------------------------------------------------------

    @property
    def settings(self) -> str:
        """The settings folder when no other is named. Ask `lightkeeper.settings.find_folder` for the
        one in use."""
        return self._in("settings")

    @property
    def state(self) -> str:
        return self._in("state")

    @property
    def work(self) -> str:
        return self._in("work")

    @property
    def code(self) -> str:
        """One folder for each version of the code. The parts run from here, never from a checkout: a
        `git pull` would change the rules in the middle of a run."""
        return self._in("code")

    def code_version(self, tree_hash: str) -> str:
        if not _CODE_HASH.fullmatch(tree_hash):
            raise ValueError("a version of the code is named by its hash")
        return self._in("code", tree_hash)

    # --- work/ ------------------------------------------------------------------------------------

    @property
    def repos(self) -> str:
        """The worker's own clones, `<owner>/<name>`."""
        return self._in("work", "repos")

    @property
    def worktrees(self) -> str:
        return self._in("work", "worktrees")

    # --- state/, this machine ---------------------------------------------------------------------

    @property
    def identity_file(self) -> str:
        """What this machine is called, and whether it is the host. Not a setting: one settings folder
        may be cloned on every machine, and an identity in it would be wrong on all but one."""
        return self._in("state", "identity.json")

    @property
    def settings_folder_file(self) -> str:
        """One line: the settings folder in use, when it is not `settings/`. Written down because an app
        opened from the dock sees no shell variables."""
        return self._in("state", "settings-folder")

    @property
    def installation_file(self) -> str:
        """The random name of this installation, for the machines it uses."""
        return self._in("state", "installation")

    @property
    def owner_file(self) -> str:
        """On a machine the host added: the one installation that may use this folder."""
        return self._in("state", "owner")

    @property
    def up_lock(self) -> str:
        return self._in("state", "up.lock")

    @property
    def up_file(self) -> str:
        return self._in("state", "up.json")

    @property
    def code_file(self) -> str:
        """The version of the code in use here."""
        return self._in("state", "code.json")

    @property
    def logs(self) -> str:
        return self._in("state", "logs")

    # --- state/keys -------------------------------------------------------------------------------

    @property
    def keys(self) -> str:
        return self._in("state", "keys")

    @property
    def keys_lock(self) -> str:
        return self._in("state", "keys.lock")

    @property
    def issued_keys(self) -> str:
        """Keys made for a person's other software, until they are taken away."""
        return self._in("state", "keys", "issued")

    def key_file(self, name: str) -> str:
        return self._in("state", "keys", _file_name(name) + ".env")

    def issued_key_file(self, name: str) -> str:
        return self._in("state", "keys", "issued", _file_name(name) + ".env")

    @property
    def ended_keys_file(self) -> str:
        """The keys that `lightkeeper` itself took away from a machine. Only these may be made anew when
        the machine is added again: one that you revoked stays revoked."""
        return self._in("state", "keys", "ended.json")

    # --- state/service, on the host ---------------------------------------------------------------

    @property
    def service_state(self) -> str:
        return self._in("state", "service")

    @property
    def service_lock(self) -> str:
        return self._in("state", "service", "lock")

    @property
    def service_socket(self) -> str:
        """Where the service listens, on the host."""
        return self._in("state", "service", "queue.sock")

    @property
    def forwarded_socket(self) -> str:
        """Where ssh puts the host's socket, on every other machine."""
        return self._in("state", "queue.sock")

    def service_address(self) -> str:
        """Where the service answers on this machine: its own socket on the host, the one ssh made on a
        machine that joined it or was added by it."""
        try:
            with open(self.identity_file, encoding="utf-8") as handle:
                joined = json.load(handle).get("role") == "joined"
        except (OSError, ValueError, AttributeError):
            joined = os.path.exists(self.owner_file)
        return "unix:" + (self.forwarded_socket if joined else self.service_socket)

    # --- state/worker -----------------------------------------------------------------------------

    @property
    def worker_state(self) -> str:
        return self._in("state", "worker")

    @property
    def worker_lock(self) -> str:
        return self._in("state", "worker", "worker.lock")

    @property
    def worker_process_file(self) -> str:
        return self._in("state", "worker", "process.json")

    @property
    def machine_file(self) -> str:
        """Everything the worker must know about this machine, every path in it whole. Written by
        `lightkeeper up`, never by hand."""
        return self._in("state", "worker", "machine.json")

    @property
    def isolation_file(self) -> str:
        """The proof that this machine keeps agents in."""
        return self._in("state", "worker", "isolation.json")

    @property
    def outbox(self) -> str:
        return self._in("state", "worker", "outbox")

    @property
    def runs(self) -> str:
        return self._in("state", "worker", "runs")

    # --- state/page -------------------------------------------------------------------------------

    @property
    def page_state(self) -> str:
        return self._in("state", "page")

    @property
    def page_socket(self) -> str:
        return self._in("state", "page", "page.sock")

    @property
    def refusals_file(self) -> str:
        return self._in("state", "page", "refusals.jsonl")

    @property
    def visual_reports(self) -> str:
        return self._in("state", "page", "visual-reports")

    @property
    def triage_state(self) -> str:
        return self._in("state", "page", "triage")

    @property
    def research_state(self) -> str:
        return self._in("state", "page", "research")


def _file_name(name: str) -> str:
    if not isinstance(name, str) or not _FILE_NAME.fullmatch(name):
        raise ValueError("a key's file is named with letters, digits, dots, - and _ only")
    return name


def check_socket_path(path: str) -> str:
    if len(os.fsencode(path)) > SOCKET_PATH_MAX:
        raise ValueError("the socket path is too long for this system (%d bytes, at most %d): %s. "
                         "Set %s to a shorter folder." % (len(os.fsencode(path)), SOCKET_PATH_MAX, path, HOME_VARIABLE))
    return path
