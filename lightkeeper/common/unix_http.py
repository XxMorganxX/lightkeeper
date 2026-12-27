"""HTTP to the service, over its Unix socket or a port of this machine.

The key goes into one header and nowhere else: not into an error, not into a log. Redirects are never
followed, and proxies named in the environment are never used: `http.client` does neither, and nothing
here adds it.
"""

from __future__ import annotations

import http.client
import json
import re
import socket
from typing import Any, Dict, Mapping, Optional, Tuple

from .address import parse_address

_ONE_WORD = re.compile(r"[!-~]+")


class ServiceError(Exception):
    """The service answered with an error status."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__("%d %s: %s" % (status, code, message))
        self.status = status
        self.code = code
        self.message = message

    @property
    def transient(self) -> bool:
        return self.status >= 500 or self.status in (408, 429)


class ServiceUnreachable(Exception):
    """No answer: nobody listens, a timeout, or a reply that is not the API's."""


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, timeout: Optional[float] = None):
        super().__init__("lightkeeper", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        connected = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connected.settimeout(self.timeout)
            connected.connect(self._socket_path)
        except BaseException:
            connected.close()
            raise
        self.sock = connected


class ServiceConnection:
    """Calls to the service with one key. Safe to share between threads: each call connects anew.
    `address` is `unix:/a/whole/path` or a loopback `http://` address; `BadAddress` for any other."""

    def __init__(self, address: str, key: str, timeout: float = 20.0):
        self._address = parse_address(address)
        # `http.client` would refuse a key with a line break too, with the key in its error.
        if not isinstance(key, str) or not _ONE_WORD.fullmatch(key):
            raise ValueError("the API key is not one word of plain characters")
        self._key = key
        self._timeout = timeout

    def _connection(self, timeout: float) -> http.client.HTTPConnection:
        if self._address.socket_path is not None:
            return UnixHTTPConnection(self._address.socket_path, timeout)
        return http.client.HTTPConnection(str(self._address.host), self._address.port, timeout=timeout)

    def open(self, method: str, path: str, body: Optional[bytes] = None,
             headers: Optional[Mapping[str, str]] = None, timeout: Optional[float] = None
             ) -> Tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
        """(connection, response), for a caller that reads the answer itself, such as a stream.
        The caller closes the connection."""
        connection = self._connection(self._timeout if timeout is None else timeout)
        sent = dict(headers or {})
        sent["Authorization"] = "Bearer " + self._key
        try:
            connection.request(method, path, body=body, headers=sent)
            return connection, connection.getresponse()
        except (OSError, http.client.HTTPException) as error:
            connection.close()
            raise ServiceUnreachable("the service did not answer (%s)" % type(error).__name__) from None

    def raw(self, method: str, path: str, body: Optional[bytes] = None,
            content_type: str = "application/json") -> bytes:
        headers = {"Content-Type": content_type} if body is not None else {}
        connection, response = self.open(method, path, body, headers)
        try:
            answer = response.read()
        except (OSError, http.client.HTTPException) as error:
            raise ServiceUnreachable("the service's answer broke off (%s)" % type(error).__name__) from None
        finally:
            connection.close()
        if 200 <= response.status < 300:
            return answer
        raise _error(response.status, answer)

    def json(self, method: str, path: str, body: Any = None) -> Dict[str, Any]:
        data = None if body is None else json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        answer = self.raw(method, path, data)
        try:
            decoded = json.loads(answer.decode("utf-8"))
        except ValueError:
            raise ServiceUnreachable("the service's answer is not JSON") from None
        if not isinstance(decoded, dict):
            raise ServiceUnreachable("the service's answer is not an object")
        return decoded


def _error(status: int, answer: bytes) -> ServiceError:
    try:
        error = json.loads(answer.decode("utf-8"))["error"]
        return ServiceError(status, str(error["code"]), str(error["message"]))
    except (ValueError, KeyError, TypeError):
        return ServiceError(status, "unknown", "the service answered %d" % status)
