"""An HTTP server that listens on a Unix socket and nowhere else.

A socket and not a port, because on a shared machine any account can connect to a port, or listen on
it while the service is down and collect the keys that are sent to it.
"""

from __future__ import annotations

import fcntl
import os
import socket
import stat
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from typing import Any, Tuple, Type

from .paths import check_socket_path


class CannotListen(Exception):
    """The server must not start. The text says why, for whoever started it."""


class UnixHTTPServer(ThreadingMixIn, HTTPServer):
    """The folder of `path` must be private already: that, not the socket's own mode, is what keeps
    others out between `bind` and `chmod`. Hold the folder's lock first (`hold_lock`), or two servers that
    start at once could each take the other's socket for a stale one."""

    address_family = socket.AF_UNIX
    daemon_threads = True  # An open stream must never hold up the end.
    block_on_close = False

    def __init__(self, path: str, handler: Type[BaseHTTPRequestHandler]):
        check_socket_path(path)
        folder = os.path.dirname(path)
        found = os.lstat(folder)
        if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.geteuid() or stat.S_IMODE(found.st_mode) & 0o077:
            raise CannotListen("%s must be a folder that only you can open. Run: chmod 700 %s" % (folder, folder))
        clear_stale_socket(path)
        super().__init__(path, handler)  # type: ignore[arg-type]

    def server_bind(self) -> None:
        # The parent class expects a host and a port, and looks up the host's name.
        self.socket.bind(self.server_address)
        os.chmod(str(self.server_address), 0o600)
        self.server_name, self.server_port = "lightkeeper", 0

    def get_request(self) -> Tuple[socket.socket, Any]:
        # A caller on a socket has no address. Handlers and logs read the first part of one.
        connection, _ = self.socket.accept()
        return connection, ("local", 0)


def hold_lock(path: str) -> int:
    """Holds the file's lock until the descriptor is closed. The system lets go of it when the process
    ends, however it ends. `CannotListen` when another process holds it."""
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(descriptor)
        raise CannotListen("Lightkeeper is already running in %s." % os.path.dirname(path)) from None
    return descriptor


def clear_stale_socket(path: str) -> None:
    """A server that was killed leaves its socket behind. It is replaced only when nothing answers."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(mode):
        raise CannotListen("%s is not a socket, so it was left alone. Move it away and start again." % path)
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        probe.settimeout(1)
        probe.connect(path)
    except ConnectionRefusedError:
        os.unlink(path)
        return
    except OSError:
        pass  # Not a clear "nobody is there", so leave it alone.
    finally:
        probe.close()
    raise CannotListen("Something already answers on %s." % path)
