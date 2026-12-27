"""This machine and the host it joined: `join`, `leave`, and the link that `up` keeps to it.

The host decides the version. This machine runs the code that the host sends, not its own checkout, which
only gives it the command.
"""

from __future__ import annotations

import base64
import binascii
import io
import os
import threading
import time
from typing import Any, Callable, Dict, Mapping, Optional, Sequence

from lightkeeper import settings as settings_library
from lightkeeper.common import key_file
from lightkeeper.common.paths import DEFAULT_HOME, Home
from lightkeeper.common.unix_http import ServiceError, ServiceUnreachable
from lightkeeper.control import identity, keys, remote_call, service_tool, setup
from lightkeeper.control.identity import HostAddress, Identity
from lightkeeper.control.machines import Link
from lightkeeper.control.package import note_code
from lightkeeper.control.remote import install_code, shared
from lightkeeper.control.remote_call import MachineTrouble
from lightkeeper.control.ssh import Forward, Ssh
from lightkeeper.control.words import ControlError, refusal, refuse, words


class Host:
    """The programs of `remote/` that run on the host, asked from here."""

    def __init__(self, address: HostAddress, config: Mapping[str, Any], check: Sequence[str] = ()):
        self.address = address
        self.ssh = Ssh(config, check)
        self._config = config

    def _call(self, program: str, arguments: Mapping[str, Any], seconds: Optional[float] = None) -> Dict[str, Any]:
        given = dict({"lightkeeper_dir": self.address.lightkeeper_dir}, **arguments)
        return remote_call.call(self.ssh, self.address.ssh, program, given,
                                seconds or self._config["remote_timeout_seconds"])

    def look(self) -> Dict[str, Any]:
        """What the host is. Refused when it is not the one that this machine joined."""
        seen = self._call("host_look", {})
        if self.address.installation and seen["installation"] != self.address.installation:
            raise MachineTrouble(words("host_is_another", ssh=self.address.ssh))
        return seen

    def code(self, wanted: str) -> bytes:
        answer = self._call("send_code", {"code": wanted}, self._config["install_timeout_seconds"])
        try:
            return base64.b64decode(answer["tar"], validate=True)
        except (KeyError, TypeError, binascii.Error):
            raise MachineTrouble(words("refused_code_arrived_wrong")) from None

    def make_keys(self, machine: str, files: Sequence[str], again: bool) -> Dict[str, str]:
        found = self._call("mint_keys", {"machine": machine, "files": list(files), "again": again,
                                         "seconds": self._config["key_command_timeout_seconds"]})["keys"]
        if set(found) != set(files) or not all(key_file.is_key(key) for key in found.values()):
            raise MachineTrouble(words("refused_key_arrived_wrong"))
        return found

    def end_machine(self, machine: str, anyway: bool) -> None:
        self._call("end_machine", {"machine": machine, "anyway": anyway,
                                   "seconds": self._config["key_command_timeout_seconds"],
                                   "socket_timeout_seconds": self._config["socket_timeout_seconds"]})


# ---------------------------------------------------------------- the commands


def join(home: Home, environment: Mapping[str, str], config: Mapping[str, Any], ssh: str, folder: str,
         name: Optional[str], host_dir: Optional[str], page: bool, settings_folder: Optional[str] = None) -> Identity:
    """Repeating it for the same host is how a machine gets new keys after its own were revoked."""
    before = identity.find(home)
    if before and before.role != identity.JOINED:
        raise refuse("is_a_host")
    if before and before.host and (before.host.ssh != ssh or name not in (None, before.name)):
        raise refuse("joined_already", name=before.name, host=before.host.ssh)
    me = before.name if before else identity.checked_name(name)
    _check_ssh_host(me, ssh)
    path = setup.checked_folder(home, config, folder)
    host = Host(HostAddress(ssh, host_dir or (before.host.lightkeeper_dir if before and before.host else DEFAULT_HOME)),
                config)
    seen = host.look()
    setup.make_folders(home)
    if service_tool.has_data(home):
        raise refuse("is_a_host")
    setup.choose_settings(home, settings_folder)
    setup.add_folder(home, environment, me, path)
    holders = (keys.WORKER,) + (keys.FOR_A_PERSON if page else ())
    again = before is not None and before.host is not None and before.host.installation == seen["installation"]
    made = host.make_keys(me, [holder.file for holder in holders], again)
    # Before the keys: a machine with keys and no name could not say whose they are.
    joined = Identity(me, identity.JOINED, HostAddress(ssh, seen["root"], seen["installation"]), page)
    identity.save(home, joined)
    for file, key in made.items():
        keys.write(home, file, key)
    # The host has ended the keys that were not asked for this time. A key that can approve is not left lying about.
    keys.forget(home, [holder for holder in keys.FOR_A_PERSON if holder not in holders])
    return joined


def _check_ssh_host(name: str, ssh: str) -> None:
    """The rule that the settings have for `machines.<name>.ssh`."""
    try:
        settings_library.check({"machines": {name: {"ssh": ssh}}})
    except settings_library.SettingsError:
        raise refuse("bad_ssh_host", value=ssh) from None


def leave(home: Home, config: Mapping[str, Any], me: Identity, check: Sequence[str], anyway: bool) -> bool:
    """False when the host could not be asked, so that its keys for this machine still work there."""
    assert me.host is not None
    told = True
    try:
        host = Host(me.host, config, check)
        host.look()
        host.end_machine(me.name, anyway)
    except ControlError:
        if not anyway:
            raise
        told = False
    keys.forget(home)
    os.unlink(home.identity_file)
    return told


# ---------------------------------------------------------------- the link


class HostSilent(MachineTrouble):
    """Nothing answers through the link, or not yet."""


class HostLink(Link):
    """Brings the host's service here, and says which code to run once it answers. `on_ready(code)` is called
    from this thread each time the host is found, `on_removed()` when it no longer knows this machine."""

    def __init__(self, me: Identity, home: Home, config: Mapping[str, Any], check: Sequence[str],
                 say: Callable[[str], None], on_ready: Callable[[str], None], on_removed: Callable[[], None],
                 track: Callable[[str, Optional[int]], None] = lambda name, pid: None):
        assert me.host is not None
        super().__init__(me.host.ssh, config, say)
        self._me = me
        self._home = home
        self._host = Host(me.host, config, check)
        self._on_ready = on_ready
        self._on_removed = on_removed
        self._track = track
        self.connected = threading.Event()

    def stop(self) -> None:
        super().stop()
        self._host.ssh.close()

    def _connect_and_stay(self) -> None:
        seen = self._look()
        forward = Forward(self._host.ssh, self._host.address.ssh, self._host.ssh.bring(
            self._host.address.ssh, seen["socket"], self._home.forwarded_socket))
        try:
            self._track("forward-" + self.name, forward.process.pid)
            self._stay(forward, seen)
        finally:
            self.connected.clear()
            forward.close()
            self._track("forward-" + self.name, None)

    def _look(self) -> Dict[str, Any]:
        """The host, up, and its code here."""
        seen = self._host.look()
        if not seen["up"] or not seen["code"]:
            raise MachineTrouble(words("host_is_not_up"))
        self._fetch(seen["code"], seen["version"])
        return seen

    def _fetch(self, code: str, version: Any) -> None:
        try:
            if not install_code.holds_exactly(self._home, code):
                install_code.put(self._home, code, io.BytesIO(self._host.code(code)),
                                 self._config["unfinished_code_seconds"])
        except shared.Refused as error:
            raise refusal(error) from None
        note_code(self._home, code, version)

    def _stay(self, forward: Forward, seen: Dict[str, Any]) -> None:
        """Asks the host again now and then: it may run newer code, which this machine must run too."""
        self._wait_on(forward, self._config["forward_settle_seconds"])
        while not self._stop.is_set():
            self._greet_when_it_answers(forward)
            if self._stop.is_set():
                return
            self.connected.set()
            self._on_ready(seen["code"])
            self._tell(words("host_connected", version=seen["version"]))
            self._wait_on(forward, self._config["host_look_seconds"])
            if not self._stop.is_set():
                seen = self._look()

    def _wait_on(self, forward: Forward, seconds: float) -> None:
        if not self._forward_lasts(forward, seconds):
            raise forward.trouble()

    def _greet_when_it_answers(self, forward: Forward) -> None:
        """ssh runs before it is connected, and through a proxy that takes seconds. Until then nothing answers here."""
        ends = time.monotonic() + self._config["link_wait_seconds"]
        while not self._stop.is_set():
            try:
                return self._greet()
            except HostSilent:
                if time.monotonic() >= ends:
                    raise
            self._wait_on(forward, self._config["forward_settle_seconds"])

    def _greet(self) -> None:
        """The service answers, and it knows this machine by its key."""
        try:
            service = service_tool.connection(self._home.forwarded_socket, keys.read(self._home, keys.WORKER.file),
                                              self._config["socket_timeout_seconds"])
            who = service.json("GET", "/v1/whoami")
        except FileNotFoundError:
            who = {}
        except ServiceUnreachable:
            raise HostSilent(words("host_does_not_answer")) from None
        except ServiceError as error:
            if error.status != 401:
                raise MachineTrouble(words("service_says", message=error.message, code=error.code)) from None
            who = {}
        if who.get("machine") != self._me.name:
            # Never made again by itself: that would undo what somebody revoked.
            self._on_removed()
            raise MachineTrouble(words("host_does_not_know_us", host=self.name))
