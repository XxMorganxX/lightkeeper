"""A machine that this host added and reaches by ssh: check, code, key, forward, worker, and again after
every drop."""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Dict, Mapping, NamedTuple, Optional

from lightkeeper.common.paths import Home
from lightkeeper.control import checks, keys, remote_call, setup, worker_tool
from lightkeeper.control.keys import KeyRing
from lightkeeper.control.package import Package
from lightkeeper.control.remote import shared
from lightkeeper.control.remote_call import MachineTrouble
from lightkeeper.control.ssh import Forward, Ssh
from lightkeeper.control.words import ControlError, messages, refusal, words

# What the script on a Mac may have to say, in words it carries with it.
_BY_HAND = ("running", "started", "finishing", "died", "link_down", "link_refused", "link_ended", "code_missing",
            "code_changed")


class Added(NamedTuple):
    """A machine in your settings that has `ssh`."""
    name: str
    settings: Mapping[str, Any]

    @property
    def ssh(self) -> str:
        return self.settings["ssh"]


class RemoteMachine:
    """The programs of `remote/`, for one added machine."""

    def __init__(self, machine: Added, ssh: Ssh, package: Package, config: Mapping[str, Any], owner: str):
        """`owner` is this installation's id. The machine's folder is used by one installation only."""
        self.machine = machine
        self._ssh = ssh
        self._package = package
        self._config = config
        self._owner = owner

    def _call(self, program: str, arguments: Mapping[str, Any], payload: bytes = b"",
              seconds: Optional[float] = None) -> Dict[str, Any]:
        given = dict({"lightkeeper_dir": self.machine.settings["lightkeeper_dir"], "owner": self._owner}, **arguments)
        return remote_call.call(self._ssh, self.machine.ssh, program, given,
                                seconds or self._config["remote_timeout_seconds"], payload)

    def look(self) -> Dict[str, Any]:
        return self._call("look", checks.look_arguments(self.machine.settings, self.machine.settings["lightkeeper_dir"],
                                                        self._config))

    def prepare(self) -> Dict[str, Any]:
        return self._call("prepare", {"code": self._package.hash,
                                      "socket_timeout_seconds": self._config["socket_timeout_seconds"]})

    def install_code(self) -> None:
        self._call("install_code", {"code": self._package.hash,
                                    "unfinished_seconds": self._config["unfinished_code_seconds"]},
                   self._package.archive(), self._config["install_timeout_seconds"])

    def send_key(self, key: str) -> None:
        self._call("receive_key", {}, key.encode("ascii"))

    def start_worker(self, facts: Mapping[str, Any]) -> Dict[str, Any]:
        config, there = self._config, Home.elsewhere(facts["lightkeeper_dir"])
        machine = worker_tool.machine_file(self.machine.name, there, there.forwarded_socket, self.machine.settings, facts)
        arguments = {name: config[name] for name in ("socket_timeout_seconds", "link_wait_seconds", "log_bytes_max",
                                                     "start_watch_seconds", "finishing_look_seconds", "unfinished_code_seconds")}
        return self._call("start_worker", dict(
            arguments, code=self._package.hash, machine=machine, path=facts["path"],
            may_start=not checks.cannot_reach_keychain(facts),
            words={state: messages()["by_hand_" + state] for state in _BY_HAND}))

    def stop_worker(self) -> str:
        return self._call("stop_worker", {"stop_wait_seconds": self._config["stop_wait_seconds"]})["worker"]

    def prove_isolation(self, facts: Mapping[str, Any]) -> Dict[str, Any]:
        seconds = self._config["proof_timeout_seconds"]
        return self._call("prove_isolation", {"code": self._package.hash, "path": facts["path"],
                                              "proof_timeout_seconds": seconds}, seconds=seconds + 60)


class Link:
    """Keeps something connected over ssh, in a thread of its own: `_connect_and_stay`, again after each
    trouble, with a wait that grows."""

    def __init__(self, name: str, config: Mapping[str, Any], say: Callable[[str], None]):
        self.name = name
        self._config = config
        self._say = say
        self._stop = threading.Event()
        self._last_said: Optional[str] = None
        self._thread = threading.Thread(target=self._run, name="link-" + name, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def join(self, seconds: float) -> None:
        self._thread.join(seconds)

    def _tell(self, text: str) -> None:
        """Once, however often it is found again: a machine that is off is tried every minute."""
        if text != self._last_said and not self._stop.is_set():
            self._say(words("about_machine", name=self.name, text=text))
        self._last_said = text

    def _run(self) -> None:
        wait = self._config["retry_first_seconds"]
        while not self._stop.is_set():
            began = time.monotonic()
            try:
                self._connect_and_stay()
            except ControlError as error:
                self._tell(str(error))
            except shared.Refused as refused:
                self._tell(str(refusal(refused)))
            except Exception as error:  # one surprise must not end the thread without a word
                self._tell(words("there_was_a_surprise", reason="%s: %s" % (type(error).__name__, error)))
            if time.monotonic() - began > self._config["settled_after_seconds"]:
                wait = self._config["retry_first_seconds"]
            self._stop.wait(wait)
            wait = min(wait * 2, self._config["retry_most_seconds"])

    def _connect_and_stay(self) -> None:
        raise NotImplementedError

    def _forward_lasts(self, forward: Forward, seconds: float) -> bool:
        ends = time.monotonic() + seconds
        while time.monotonic() < ends and not self._stop.is_set():
            if not forward.is_up():
                return False
            self._stop.wait(min(self._config["loop_seconds"], max(0.0, ends - time.monotonic())))
        return forward.is_up()


class MachineLink(Link):
    def __init__(self, machine: Added, home: Home, package: Package, ring: KeyRing, config: Mapping[str, Any],
                 say: Callable[[str], None], still_listed: Callable[[Added], bool],
                 track: Callable[[str, Optional[int]], None] = lambda name, pid: None):
        super().__init__(machine.name, config, say)
        self.machine = machine
        self._home = home
        self._ring = ring
        self._still_listed = still_listed
        self._track = track
        self._ssh = Ssh(config, machine.settings["ssh_check"])
        self._remote = RemoteMachine(machine, self._ssh, package, config, setup.installation_id(home))
        # Whether a worker may be running there, as far as is known here.
        self.has_worker = False

    def stop(self) -> None:
        super().stop()
        self._ssh.close()

    def _connect_and_stay(self) -> None:
        facts = self._remote.look()
        self.has_worker = facts["worker_running"] and not facts["taken"]
        stops = [finding.text for finding in checks.findings(facts, self._config, over_ssh=True, page=False)
                 if finding.weight == checks.STOPS]
        if stops:
            raise MachineTrouble(" ".join(stops))
        ready = self._remote.prepare()
        if not ready["has_code"]:
            self._remote.install_code()
        if not ready["has_key"]:
            self._new_key()
        forward = Forward(self._ssh, self.machine.ssh, self._ssh.lend(
            self.machine.ssh, Home.elsewhere(facts["lightkeeper_dir"]).forwarded_socket, self._home.service_socket))
        try:
            self._track("forward-" + self.name, forward.process.pid)
            self._stay(forward, facts)
        finally:
            forward.close()
            self._track("forward-" + self.name, None)

    def _stay(self, forward: Forward, facts: Mapping[str, Any]) -> None:
        """Looks again now and then, because a worker can die, and the other side of the socket can
        vanish, while the link itself stays up."""
        wait = self._config["forward_settle_seconds"]
        while not self._stop.is_set():
            if not self._forward_lasts(forward, wait):
                raise forward.trouble()
            if not self._stop.is_set():
                wait = self._see_to_worker(facts)

    def _see_to_worker(self, facts: Mapping[str, Any]) -> float:
        """Has the worker started if need be. Returns how long to wait before looking again."""
        answer = self._remote.start_worker(facts)
        # A service that never knew the key has lost its data. A key that you revoked is not replaced. One that ended
        # before this name ever had a key belonged to the same machine under an earlier name.
        if answer["link"] == "refused" or answer["link"] == "ended" and (
                self._ring.was_ended_here(self.name) or not self._ring.ever_had(self.name, keys.WORKER)):
            self._new_key()
            answer = self._remote.start_worker(facts)
        if answer["link"] != "ok":
            raise MachineTrouble(words("link_" + answer["link"], name=self.name))
        state = answer["worker"]
        self.has_worker = state in ("running", "started", "finishing", "old")
        script = os.path.join(facts["lightkeeper_dir"], "start-worker")
        hint = words("linger_hint") if state == "died" and facts["platform"].startswith("linux") else ""
        # "started" and "running" read the same, so a look that finds it running says nothing new.
        self._tell(words("worker_" + state, script=script, log=answer.get("log", ""), hint=hint))
        soon = state not in ("running", "started")
        return self._config["finishing_look_seconds" if soon else "look_again_seconds"]

    def _new_key(self) -> None:
        self._remote.send_key(self._ring.make(self.name, keys.WORKER, self._still_wanted))

    def _still_wanted(self) -> bool:
        return not self._stop.is_set() and self._still_listed(self.machine)
