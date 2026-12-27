"""A part of Lightkeeper running as a child of `up`: started, watched, started again, logged, stopped."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from typing import IO, List, Mapping, Optional

READ_BYTES = 65536


class BoundedLog:
    """Appends to a private file, and starts it over once it is full, keeping one earlier file."""

    def __init__(self, path: str, bytes_max: int):
        self.path = path
        self._bytes_max = bytes_max
        self._handle = self._open()

    def _open(self) -> IO[bytes]:
        descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        return os.fdopen(descriptor, "ab", buffering=0)

    def write(self, data: bytes) -> None:
        if self._handle.tell() + len(data) > self._bytes_max:
            self._handle.close()
            os.replace(self.path, self.path + ".1")
            self._handle = self._open()
        self._handle.write(data)

    def close(self) -> None:
        self._handle.close()

    def last_line(self) -> str:
        """Nothing when the file has gone: somebody may have cleared the folder."""
        try:
            with open(self.path, "rb") as handle:
                handle.seek(max(0, os.path.getsize(self.path) - 4000))
                lines = [line for line in handle.read().decode("utf-8", "replace").splitlines() if line.strip()]
        except OSError:
            return ""
        return lines[-1][:500] if lines else ""


class Child:
    def __init__(self, name: str, argv: List[str], environment: Mapping[str, str], folder: str, log: BoundedLog,
                 restart_first: float, restart_most: float, settled_after: float):
        self.name = name
        self.log = log
        self._argv = argv
        self._environment = dict(environment)
        self._folder = folder
        self._first, self._most, self._settled_after = restart_first, restart_most, settled_after
        self._wait = restart_first
        self._process: Optional["subprocess.Popen[bytes]"] = None
        self._pump: Optional[threading.Thread] = None
        self._began = 0.0
        self._start_again_at: Optional[float] = None
        self._replacing = False
        # Why it could not be started the last time, or None when it could.
        self.trouble: Optional[str] = None

    @property
    def pid(self) -> Optional[int]:
        return self._process.pid if self._process else None

    @property
    def waits_to_be_replaced(self) -> bool:
        """Whether what runs now is still what ran before `replace`."""
        return self._replacing

    def start(self) -> None:
        self._began = time.monotonic()
        self._start_again_at = None
        # A session of its own: Ctrl-C in the terminal is for `up`, which stops its children in order.
        self._process = subprocess.Popen(self._argv, env=self._environment, cwd=self._folder,
                                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, start_new_session=True)
        self._pump = threading.Thread(target=self._keep_log, args=(self._process.stdout,), daemon=True)
        self._pump.start()

    def _keep_log(self, output: IO[bytes]) -> None:
        with output:
            while True:
                data = os.read(output.fileno(), READ_BYTES)
                if not data:
                    return
                try:
                    self.log.write(data)
                except (OSError, ValueError):
                    pass  # a full disk must not block the child on its own output

    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def look(self) -> str:
        """`running`, `died` once for each death, `waiting` until it is time, then `restarted`, or `not_started`
        when the program cannot be started, once for each reason."""
        if self.is_running():
            return "running"
        if self._replacing:
            self._replacing = False
            return self._start_again()
        if self._start_again_at is None:
            if time.monotonic() - self._began > self._settled_after:
                self._wait = self._first
            self._wait_longer()
            if self._pump:
                self._pump.join(1)
            return "died"
        if time.monotonic() < self._start_again_at:
            return "waiting"
        return self._start_again()

    def _start_again(self) -> str:
        """The program can have gone since `up` began, as when an old Node is removed. That is no reason to end the rest."""
        try:
            self.start()
        except OSError as error:
            self._wait_longer()
            before, self.trouble = self.trouble, "%s: %s" % (error.filename or self._argv[0], error.strerror)
            return "waiting" if self.trouble == before else "not_started"
        self.trouble = None
        return "restarted"

    def _wait_longer(self) -> None:
        self._start_again_at = time.monotonic() + self._wait
        self._wait = min(self._wait * 2, self._most)

    def replace(self, argv: List[str], environment: Mapping[str, str], signal_number: int = signal.SIGTERM) -> None:
        """Runs this from now on: once the process that runs now has ended, as `signal_number` asks it to.
        A worker takes its time, because it finishes what it is doing first."""
        self._argv, self._environment = argv, dict(environment)
        if self.is_running():
            self._replacing = True
        self.signal(signal_number)

    def exit_code(self) -> Optional[int]:
        return self._process.poll() if self._process else None

    def ask_to_stop(self) -> None:
        self._replacing = False
        self.signal(signal.SIGTERM)

    def signal(self, number: int) -> None:
        if self.is_running() and self._process:
            self._process.send_signal(number)

    def wait(self, seconds: float) -> bool:
        if self._process is None:
            return True
        try:
            self._process.wait(seconds)
            return True
        except subprocess.TimeoutExpired:
            return False

    def kill(self) -> None:
        if self.is_running() and self._process:
            self._process.kill()
            self._process.wait()
