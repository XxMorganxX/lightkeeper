"""The API keys that Lightkeeper's own parts use: one file for each, `state/keys/<file>.env`.

A key is shown once, so its file is the only copy. When the file is lost, the same key gets a new secret.
A key that was revoked is never brought back: the next one is `buildbox-worker-2`, so that a name in the
trace always means one holder.
"""

from __future__ import annotations

import fcntl
import os
import re
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Sequence

from lightkeeper.common import key_file, private_files
from lightkeeper.common.paths import Home
from lightkeeper.control.remote import shared
from lightkeeper.control.service_tool import Key, KeyCommands

class Holder(NamedTuple):
    """Who uses a key: the name of its file, which is also in the key's name, and its role."""
    file: str
    role: str


WORKER = Holder("worker", "worker")
PAGE = Holder("page", "approver")
PAGE_ADD = Holder("page-add", "sender")
# It may add and read. The command line gets no key that approves, on purpose.
CLI = Holder("cli", "sender")
TRIAGE = Holder("triage", "triager")
RESEARCH = Holder("research", "researcher")

FOR_A_PERSON = (PAGE, PAGE_ADD, CLI)
ON_THE_HOST = (WORKER,) + FOR_A_PERSON + (TRIAGE, RESEARCH)


# ---------------------------------------------------------------- the files


def read(home: Home, file: str) -> str:
    """The key, or FileNotFoundError, or Refused. No message ever holds what is in the file."""
    path = home.key_file(file)
    if not os.path.lexists(path):
        raise FileNotFoundError(path)
    try:
        return key_file.read_key(path)
    except key_file.BadKeyFile as error:
        raise shared.Refused("key_unreadable", reason=str(error)) from None


def has(home: Home, file: str) -> bool:
    try:
        return bool(read(home, file))
    except FileNotFoundError:
        return False


def write(home: Home, file: str, key: str) -> None:
    key_file.write_key(home.key_file(file), key)


def forget(home: Home, holders: Sequence[Holder] = ON_THE_HOST) -> None:
    """Deletes the files of this machine's own keys."""
    for holder in holders:
        if os.path.lexists(home.key_file(holder.file)):
            os.unlink(home.key_file(holder.file))


# ---------------------------------------------------------------- making them, on the host


class KeyRing:
    def __init__(self, home: Home, service: KeyCommands):
        self._home = home
        self._service = service

    def ensure(self, machine: str, holders: Sequence[Holder]) -> None:
        """A key in the file of each holder on the host itself. One that is there is kept."""
        missing = [holder for holder in holders if not has(self._home, holder.file)]
        if missing:
            with self._alone():
                known = self._service.known()
                for holder in missing:
                    write(self._home, holder.file, self._next(machine, holder, known))

    def make(self, machine: str, holder: Holder, still_wanted: Callable[[], bool] = lambda: True) -> str:
        """A key for a holder on another machine. `still_wanted` is asked while no other command can
        revoke, so a machine that is being removed cannot get one behind its back."""
        with self._alone():
            if not still_wanted():
                raise shared.Refused("key_not_wanted", machine=machine)
            key = self._next(machine, holder, self._service.known())
            self._set_ended([name for name in self._ended() if name != machine])
            return key

    def is_live(self, machine: str, holder: Holder) -> bool:
        return any(key.live and key.role == holder.role and key.machine == machine for key in self._service.known())

    def ever_had(self, machine: str, holder: Holder) -> bool:
        """Whether a key was ever made for this holder on a machine of this name, revoked ones included."""
        return any(key.role == holder.role and key.machine == machine for key in self._service.known())

    def end_holders(self, machine: str, holders: Sequence[Holder]) -> None:
        """Revokes the keys that Lightkeeper made for these holders on the machine. It keeps its other keys, and any
        that you made yourself under a name of your own."""
        with self._alone():
            for key in self._service.known():
                for holder in holders:
                    ours = re.fullmatch(r"%s-%s(-\d+)?" % (re.escape(machine), re.escape(holder.file)), key.name)
                    if ours and self._is(key, machine, holder):
                        self._service.revoke(key.name)

    def end(self, machine: str) -> List[str]:
        """Revokes every key that lives on the machine."""
        with self._alone():
            ending = [key.name for key in self._service.known() if key.live and key.machine == machine]
            for name in ending:
                self._service.revoke(name)
            self._set_ended(sorted(set(self._ended()) | {machine}))
            return ending

    def was_ended_here(self, machine: str) -> bool:
        """Whether Lightkeeper ended this machine's keys when it was removed. A key that you revoked
        yourself is another matter: no new one is made for that."""
        return machine in self._ended()

    def _next(self, machine: str, holder: Holder, known: Sequence[Key]) -> str:
        by_name: Dict[str, Key] = {key.name: key for key in known}
        first = "%s-%s" % (machine, holder.file)
        name, number = first, 1
        while name in by_name and not self._is(by_name[name], machine, holder):
            number += 1
            name = "%s-%d" % (first, number)
        key = self._service.rotate(name) if name in by_name else self._service.create(name, holder.role, machine)
        if not key_file.is_key(key):
            raise shared.Refused("key_not_made", name=name)
        return key

    @staticmethod
    def _is(key: Key, machine: str, holder: Holder) -> bool:
        return key.live and key.role == holder.role and key.machine == machine

    def _ended(self) -> List[str]:
        try:
            found: Any = private_files.read_json(self._home.ended_keys_file)
        except (OSError, ValueError):
            return []
        return [name for name in found if isinstance(name, str)] if isinstance(found, list) else []

    def _set_ended(self, machines: Sequence[str]) -> None:
        if machines or os.path.exists(self._home.ended_keys_file):
            private_files.write_private_json(self._home.ended_keys_file, list(machines))

    @contextmanager
    def _alone(self) -> Iterator[None]:
        descriptor = os.open(self._home.keys_lock, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)
