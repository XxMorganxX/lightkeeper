"""Starting at login: one entry for launchd or for systemd's user part, `lightkeeper up --no-browser`.

It is your own account's, so it never needs root. `down` stops Lightkeeper and it stays down until the next
login, because it ended well; after a crash it is started again.
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import sys
import time
from typing import Any, Dict, List, Mapping, Sequence

from lightkeeper.common import private_files
from lightkeeper.common.paths import DEFAULT_HOME, HOME_VARIABLE, Home
from lightkeeper.control.remote import shared
from lightkeeper.control.words import refuse, words

NAME = "lightkeeper.up"


class Autostart:
    def __init__(self, home: Home, config: Mapping[str, Any], launcher: Sequence[str], path: Sequence[str],
                 passed: Mapping[str, str], platform: str = sys.platform):
        """`launcher` is the command that `up` is given to, `path` the folders where tools are found."""
        self._home = home
        self._config = config
        self._argv = list(launcher) + ["up", "--no-browser"]
        self._environment = dict(passed, PATH=os.pathsep.join(path), LIGHTKEEPER_PYTHON=sys.executable)
        self._environment[HOME_VARIABLE] = home.root
        self._mac = platform == "darwin"
        usual = home.root == Home(DEFAULT_HOME).root
        # A second installation in this account has an entry of its own.
        self.name = NAME if usual else "%s.%s" % (NAME, hashlib.sha256(home.root.encode()).hexdigest()[:8])

    @property
    def file(self) -> str:
        folder = os.path.expanduser(self._config["launchd_folder" if self._mac else "systemd_folder"])
        return os.path.join(folder, self.name + (".plist" if self._mac else ".service"))

    def is_on(self) -> bool:
        return os.path.exists(self.file)

    def text(self) -> bytes:
        return self._plist() if self._mac else self._unit().encode("utf-8")

    def _plist(self) -> bytes:
        return plistlib.dumps({
            "Label": self.name, "ProgramArguments": self._argv, "EnvironmentVariables": self._environment,
            "WorkingDirectory": self._home.root, "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False},
            "ThrottleInterval": 10,
            # launchd's own 20 seconds are less than a worker needs to end its agents.
            "ExitTimeOut": self._config["autostart_stop_seconds"], "ProcessType": "Interactive",
            "StandardOutPath": self._log, "StandardErrorPath": self._log})

    def _unit(self) -> str:
        # KillMode=mixed: only `up` is told to stop, and it stops the rest in order. The default would tell
        # all of them at once, and a worker could not report through a service that has gone.
        return "\n".join([
            "[Unit]", "Description=Lightkeeper: autonomous agents that keep your codebases healthy", "",
            "[Service]", "Type=exec", "ExecStart=" + " ".join(_unit_word(word) for word in self._argv),
            "WorkingDirectory=" + self._home.root.replace("%", "%%"),
            *("Environment=" + _unit_word("%s=%s" % pair, command=False) for pair in sorted(self._environment.items())),
            "Restart=on-failure", "RestartSec=10", "TimeoutStopSec=%d" % self._config["autostart_stop_seconds"],
            "KillMode=mixed", "StandardOutput=append:" + self._log.replace("%", "%%"), "StandardError=inherit", "",
            "[Install]", "WantedBy=default.target", ""])

    @property
    def _log(self) -> str:
        return os.path.join(self._home.logs, "up.log")

    # ------------------------------------------------------------ on and off

    def turn_on(self) -> List[str]:
        """What there is to say about it."""
        if not self._mac and not self._systemd_runs():
            raise refuse("autostart_no_systemd", command=" ".join(self._argv))
        os.makedirs(os.path.dirname(self.file), exist_ok=True)
        private_files.write_private(self.file, self.text())
        if self._mac:
            self._load()
            return [words("autostart_on", file=self.file)]
        if not self._ask(self._config["systemctl"], "--user", "daemon-reload") or \
                not self._ask(self._config["systemctl"], "--user", "enable", "--now", self.name + ".service"):
            self._ask(self._config["systemctl"], "--user", "disable", self.name + ".service")
            os.unlink(self.file)  # or it would count as on, though nothing starts at login
            raise refuse("autostart_not_loaded_linux", command=" ".join(self._argv))
        said = [words("autostart_on", file=self.file)]
        name, _ = shared.account()
        lingers = shared.ask([self._config["loginctl"], "show-user", name, "--property=Linger"], self._clean(), 10)[1]
        return said if "Linger=yes" in lingers else said + [words("autostart_linger")]

    def _systemd_runs(self) -> bool:
        """By the word and not by the code: `degraded`, which is fine, ends with 1 like `offline`, which is none at all."""
        said = shared.ask([self._config["systemctl"], "--user", "is-system-running"], self._clean(), 10)[1]
        return said.strip() in ("running", "degraded", "starting", "initializing", "maintenance")

    def _load(self) -> None:
        self._unload()
        launchctl = self._config["launchctl"]
        if not self._ask(launchctl, "bootstrap", self._domain, self.file) or \
                not self._ask(launchctl, "enable", self._target):
            raise refuse("autostart_not_loaded_mac", file=self.file)

    def _unload(self) -> None:
        launchctl = self._config["launchctl"]
        self._ask(launchctl, "bootout", self._target)
        # It returns before the old one has gone, and the new one cannot be loaded while it is there.
        ends = time.monotonic() + self._config["autostart_stop_seconds"]
        while self._ask(launchctl, "print", self._target) and time.monotonic() < ends:
            time.sleep(0.2)

    def turn_off(self) -> str:
        if not self.is_on():
            return words("autostart_was_off")
        if self._mac:
            self._unload()
        else:
            self._ask(self._config["systemctl"], "--user", "disable", "--now", self.name + ".service")
        os.unlink(self.file)
        if not self._mac:
            self._ask(self._config["systemctl"], "--user", "daemon-reload")
        return words("autostart_off")

    @property
    def _domain(self) -> str:
        return "gui/%d" % os.getuid()

    @property
    def _target(self) -> str:
        return "%s/%s" % (self._domain, self.name)

    def _ask(self, *argv: str, allowed: Sequence[int] = (0,)) -> bool:
        return shared.ask(argv, self._clean(), self._config["autostart_stop_seconds"] + 10)[0] in allowed

    @staticmethod
    def _clean() -> Dict[str, str]:
        """systemctl finds the account's own systemd through these two."""
        return shared.clean_environment(["/usr/bin", "/bin", "/usr/sbin", "/sbin"],
                                        ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"))


def _unit_word(word: str, command: bool = True) -> str:
    """systemd reads `%`, and `$` in a command, inside quotes too."""
    word = word.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return '"%s"' % (word.replace("$", "$$") if command else word)
