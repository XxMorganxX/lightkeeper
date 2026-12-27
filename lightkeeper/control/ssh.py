"""The one place that builds an ssh command line, and puts ssh's failures in plain words.

User, port, key and jump host come from your own ssh config. What is set here is what must hold
whatever that config says: nothing is ever asked on a terminal, an unknown host key is never accepted,
and neither your agent nor your display is lent to the other machine.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
from typing import Any, List, Mapping, NamedTuple, Optional, Sequence, Set

from lightkeeper.control.words import ControlError, words

SSH_ITSELF_FAILED = 255
STDERR_KEPT = 20000
# ssh gives these a meaning of its own inside `-R` and `-L`: a separator, a variable, a token, an escape.
UNFORWARDABLE = re.compile(r"[\s:$%\\\[\]\x00-\x1f\x7f]")


class SshTrouble(ControlError):
    """ssh did not do it. The message says why, and what to do where that is known."""


class Completed(NamedTuple):
    code: int
    stdout: bytes
    stderr: str


class Ssh:
    """The way to one machine. `check` is that machine's `ssh_check`: a command to run before each ssh, for a
    host behind a gateway whose sign-in would open a browser tab at every try."""

    def __init__(self, config: Mapping[str, Any], check: Sequence[str] = ()):
        self._config = config
        self._check = list(check)
        self._running: Set["subprocess.Popen[bytes]"] = set()
        self._lock = threading.Lock()
        self._closed = False

    def command(self, host: str, remote_command: str) -> List[str]:
        """For one command there. Forwardings in your ssh config are left to your own sessions."""
        return self._base() + ["-o", "ClearAllForwardings=yes", "--", host, remote_command]

    def lend(self, host: str, remote_socket: str, local_socket: str) -> List[str]:
        """Holds this host's service open on another machine."""
        return self._forward(host, ["-R", _pair(remote_socket, local_socket)])

    def bring(self, host: str, remote_socket: str, local_socket: str) -> List[str]:
        """Holds the host's service open on this machine. ssh leaves its socket behind when it ends and could
        not make it again; only the one `up` of this machine does this, so what is there is never in use."""
        return self._forward(host, ["-o", "StreamLocalBindUnlink=yes", "-o", "StreamLocalBindMask=0177",
                                    "-L", _pair(local_socket, remote_socket)])

    def _forward(self, host: str, options: List[str]) -> List[str]:
        # `ClearAllForwardings` would clear this one too.
        return self._base() + ["-N", "-o", "ExitOnForwardFailure=yes", *options, "--", host]

    def _base(self) -> List[str]:
        config = self._config
        options = ["BatchMode=yes", "StrictHostKeyChecking=yes",
                   "ConnectTimeout=%d" % config["connect_timeout_seconds"],
                   "ServerAliveInterval=%d" % config["alive_interval_seconds"],
                   "ServerAliveCountMax=%d" % config["alive_count_max"],
                   # A connection of its own: a shared one would keep the forward after we let go of it.
                   "ControlMaster=no", "ControlPath=none",
                   # An alias that opens tmux or runs something here is meant for a person.
                   "RemoteCommand=none", "PermitLocalCommand=no", "LogLevel=ERROR"]
        argv = [config["ssh_program"], *config["ssh_options"], "-T", "-a", "-x"]
        for option in options:
            argv += ["-o", option]
        return argv

    def start(self, argv: List[str], **streams: Any) -> "subprocess.Popen[bytes]":
        """In a session of its own, so Ctrl-C reaches it only through `close`."""
        self._run_check()
        with self._lock:
            if self._closed:
                raise SshTrouble(words("ssh_stopping"))
            try:
                process = subprocess.Popen(argv, start_new_session=True, **streams)
            except OSError as error:
                raise SshTrouble(words("ssh_not_run", program=argv[0], reason=error.strerror)) from None
            self._running.add(process)
            return process

    def _run_check(self) -> None:
        if not self._check:
            return
        try:
            good = subprocess.run(self._check, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=self._config["ssh_check_timeout_seconds"],
                                  start_new_session=True).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            good = False
        if not good:
            raise SshTrouble(words("ssh_check_failed", program=self._check[0]))

    def ended(self, process: "subprocess.Popen[bytes]") -> None:
        with self._lock:
            self._running.discard(process)

    def run(self, host: str, remote_command: str, stdin: bytes, timeout: float) -> Completed:
        """One command, to its end. A failure of ssh itself raises SshTrouble; the command's own
        failure is in `code`."""
        process = self.start(self.command(host, remote_command), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            stdout, stderr = process.communicate(stdin, timeout=timeout)
        except subprocess.TimeoutExpired:
            signal_group(process, signal.SIGKILL)
            process.communicate()
            raise SshTrouble(words("ssh_no_answer", host=host, seconds=int(timeout))) from None
        finally:
            self.ended(process)
        complaint = stderr[-STDERR_KEPT:].decode("utf-8", "replace")
        if process.returncode == SSH_ITSELF_FAILED or process.returncode < 0:
            raise SshTrouble(self.explain(host, complaint))
        return Completed(process.returncode, stdout, complaint)

    def explain(self, host: str, complaint: str) -> str:
        for sign, message in self._config["ssh_failures"]:
            if sign.lower() in complaint.lower():
                return words(message, host=host, said=_last_line(complaint))
        return words("ssh_failed", host=host, said=_last_line(complaint) or words("ssh_said_nothing"))

    def close(self) -> None:
        """Ends every ssh this started, and starts no more."""
        with self._lock:
            self._closed = True
            running = list(self._running)
        for process in running:
            signal_group(process, signal.SIGTERM)


class Forward:
    """The forwarded socket, for as long as its ssh lives."""

    def __init__(self, ssh: Ssh, host: str, argv: List[str]):
        """`argv` comes from `Ssh.lend` or `Ssh.bring`."""
        self._ssh = ssh
        self._host = host
        self.process = ssh.start(argv, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self._complaint = b""
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        stderr = self.process.stderr
        assert stderr is not None
        while True:
            piece = os.read(stderr.fileno(), 4096)
            if not piece:
                return
            self._complaint = (self._complaint + piece)[-STDERR_KEPT:]

    def is_up(self, wait: float = 0) -> bool:
        try:
            self.process.wait(wait)
            return False
        except subprocess.TimeoutExpired:
            return True

    def trouble(self) -> SshTrouble:
        self._reader.join(1)
        return SshTrouble(self._ssh.explain(self._host, self._complaint.decode("utf-8", "replace")))

    def close(self) -> None:
        if self.process.poll() is None:
            signal_group(self.process, signal.SIGTERM)
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                signal_group(self.process, signal.SIGKILL)
                self.process.wait()
        self._ssh.ended(self.process)
        self._reader.join(1)
        if not self._reader.is_alive() and self.process.stderr:
            self.process.stderr.close()


def _pair(listening: str, target: str) -> str:
    for path in (listening, target):
        if UNFORWARDABLE.search(path):
            raise SshTrouble(words("ssh_bad_socket_path", path=path))
    return "%s:%s" % (listening, target)


def signal_group(process: "subprocess.Popen[bytes]", number: int) -> None:
    """ssh and the ProxyCommand it started, which would otherwise live on and hold ssh's streams."""
    try:
        os.killpg(process.pid, number)
    except (ProcessLookupError, PermissionError):
        pass


def _last_line(text: str) -> Optional[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else None
