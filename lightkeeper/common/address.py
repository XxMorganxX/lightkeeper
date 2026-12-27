"""The one address of the service, and the only two forms it may have.

    unix:/home/you/.lightkeeper/state/service/queue.sock
    http://127.0.0.1:8747      (or localhost, or [::1])

Lightkeeper is reached from the same machine or over ssh, and an address that says anything else is
refused here, so no part can be pointed at a network by a setting or a variable. The text is matched
whole and never handed to a URL parser: two parsers that read `http://127.0.0.1@example.com` in two
ways are how such a rule gets broken. `address.js` reads the same forms, held to it by `cases.json`.
"""

from __future__ import annotations

import os
import re
from typing import NamedTuple, Optional

from .paths import SOCKET_PATH_MAX

_LOOPBACK = re.compile(r"http://(127\.0\.0\.1|localhost|\[::1\]):([1-9][0-9]{0,4})/?")
# `localhost` is never looked up: a changed hosts file must not decide where a key is sent.
_HOSTS = {"127.0.0.1": "127.0.0.1", "localhost": "127.0.0.1", "[::1]": "::1"}
_NOT_IN_A_PATH = re.compile(r"[\x00-\x1f\x7f]")


class BadAddress(ValueError):
    """Not an address on this machine. The text says what is, and never repeats what was given: people
    paste keys into the wrong place."""


class Address(NamedTuple):
    socket_path: Optional[str]
    host: Optional[str] = None
    port: Optional[int] = None

    def __str__(self) -> str:
        if self.socket_path is not None:
            return "unix:" + self.socket_path
        return "http://%s:%d" % ("[::1]" if self.host == "::1" else self.host, self.port or 0)


def parse_address(text: object) -> Address:
    if isinstance(text, str):
        if text.startswith("unix:"):
            path = text[len("unix:"):]
            if (path.startswith("/") and path != "/" and os.path.normpath(path) == path and not path.startswith("//")
                    and not _NOT_IN_A_PATH.search(path)):
                if len(os.fsencode(path)) > SOCKET_PATH_MAX:
                    raise BadAddress("The socket's path is too long for this system: at most %d bytes." % SOCKET_PATH_MAX)
                return Address(path)
        match = _LOOPBACK.fullmatch(text)
        if match and int(match.group(2)) <= 65535:
            return Address(None, _HOSTS[match.group(1)], int(match.group(2)))
    raise BadAddress("Lightkeeper is reached only on this machine: unix:/a/whole/path or http://127.0.0.1:PORT. "
                     "Other machines reach it over ssh.")
