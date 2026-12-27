"""The API on a Unix socket in the state folder and, for a person's other software, on one port of this
machine. Never on a network: other machines reach the socket over ssh.

One QueueApp answers on both, so the limits and the keys are one thing whichever way a call came.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import threading
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from typing import Any, Dict, Optional, TextIO
from urllib.parse import parse_qs, urlsplit

from lightkeeper.common.unix_server import CannotListen, UnixHTTPServer
from queue_service import validation
from queue_service.api import APPROVER, TRACED_REFUSALS, QueueApp, Request
from queue_service.errors import ServiceError, error_message, render_template
from queue_service.jobs import JobService
from queue_service.keys import KeyRegistry, allowed

# A constant and not a setting: no config can put the service on a network.
LOOPBACK = "127.0.0.1"
# The name in `Host`, whatever the port: an ssh forward may use another one. A page of another site that has
# its name resolve to this machine still sends its own name, and so does a tunnel or proxy put in front by
# mistake. A tripwire and not a wall: what keeps others out is where the service listens, and the key.
HOST_NAMES = ("127.0.0.1", "localhost", "[::1]")
SOCKET_NAME = "lightkeeper"
_HOST = re.compile(r"(\[[0-9A-Fa-f:.]+\]|[^:]+)(?::[0-9]{1,5})?")


def host_name(header: Optional[str]) -> str:
    match = _HOST.fullmatch((header or "").strip())
    return match.group(1).lower() if match else ""


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "lightkeeper-queue"
    sys_version = ""
    protocol_version = "HTTP/1.0"  # one request per connection; the event stream ends with the socket

    def setup(self) -> None:
        # Every read and write on the socket gives up after request_timeout_seconds, so a client
        # that sends half a request, or announces a body and never sends it, cannot hold a
        # thread and a file descriptor forever. The event stream keeps it too: it waits in
        # select(), and a write that blocks that long means the client stopped reading.
        self.timeout = float(self.server.app.config["request_timeout_seconds"])  # type: ignore[attr-defined]
        super().setup()

    def log_message(self, format: str, *args: Any) -> None:
        # The default would log the raw request line; QueueApp.log_request writes our own line,
        # which never includes a header.
        return

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def do_DELETE(self) -> None:
        self._handle("DELETE")

    def do_PATCH(self) -> None:
        self._handle("PATCH")

    def _send(self, status: int, payload: Any, retry_after: Optional[int] = None) -> None:
        if isinstance(payload, bytes):
            body, content_type = payload, getattr(payload, "content_type", "application/x-ndjson")
        else:
            body, content_type = json.dumps(payload, allow_nan=False).encode("utf-8"), "application/json"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if retry_after is not None:
            self.send_header("Retry-After", str(retry_after))
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, app: QueueApp, error: ServiceError) -> None:
        payload: Dict[str, Any] = {"error": {"code": error.code, "message": error_message(app.config, error)}}
        if error.job is not None:
            payload["job"] = error.job
        self._send(error.status, payload, error.details.get("retry_after"))

    def _discard_small_body(self, app: QueueApp) -> None:
        """Before an early error answer: read and drop a body of at most max_body_bytes, so
        closing the socket does not reset the connection before the client reads the answer.
        A larger or unannounced body is left unread; the connection closes anyway."""
        if self.headers.get("Transfer-Encoding"):
            return
        length = validation.parse_non_negative_int((self.headers.get("Content-Length") or "0").strip())
        if length is None or length > int(app.config["max_body_bytes"]):
            return
        try:
            while length > 0:
                chunk = self.rfile.read(min(length, 65536))
                if not chunk:
                    return
                length -= len(chunk)
        except socket.timeout:
            return

    def _read_body(self, app: QueueApp, handler_name: str) -> bytes:
        if self.headers.get("Transfer-Encoding"):
            raise ServiceError(400, "chunked_not_supported")
        length_text = self.headers.get("Content-Length")
        if length_text is None:
            return b""
        length = validation.parse_non_negative_int(length_text.strip())
        limit = app.body_limit(handler_name)
        if length is None:
            if length_text.strip().isdigit():
                raise ServiceError(413, "body_too_large", {"limit": limit})
            raise ServiceError(400, "length_required")
        if length > limit:
            raise ServiceError(413, "body_too_large", {"limit": limit})
        body = self.rfile.read(length) if length else b""
        if len(body) != length:
            raise ServiceError(400, "length_required")
        return body

    def _handle(self, method: str) -> None:
        app: QueueApp = self.server.app  # type: ignore[attr-defined]
        self.close_connection = True
        split = urlsplit(self.path)
        path = split.path
        status = 500
        actor = "-"
        request: Optional[Request] = None
        body_read = False
        try:
            try:
                if host_name(self.headers.get("Host")) not in self.server.host_names:  # type: ignore[attr-defined]
                    raise ServiceError(421, "wrong_host")
                if method == "GET" and path == "/healthz":
                    status = 200
                    self._send(200, {"ok": True})
                    return
                # Key, route and role come from the request line and headers alone, so nothing
                # is buffered for a caller who may not make the call.
                caller = app.authenticate(self.headers.get("Authorization"))
                actor = caller.name
                request = Request(self, method, path, parse_qs(split.query, keep_blank_values=True), b"")
                request.caller = caller
                roles, name, params = app.route(method, path)
                request.params = params
                if name == "list_jobs" and request.query.get("view") == ["today"]:
                    roles = (APPROVER,)  # the view carries what only your press uses
                if not allowed(caller, roles):
                    app.refuse(request, "wrong_role", required=" or ".join(roles))
                    raise ServiceError(403, "forbidden", {"role": caller.role})
                body_read = True
                request.body = self._read_body(app, name)
                if name == "stream_events":
                    app.stream_events(request)
                    return
                try:
                    status, payload = app.answer(name, request)
                except ServiceError as error:
                    if error.status == 403 or error.code in TRACED_REFUSALS:
                        app.refuse(request, error.code, **error.details)
                    raise
                self._send(status, payload)
            except ServiceError as error:
                status = error.status
                if not body_read:
                    self._discard_small_body(app)
                self._send_error(app, error)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except socket.timeout:
            status = 408  # the client stopped sending (or reading); the connection is dropped
        except Exception:
            status = 500
            app.log(render_template(app.config["messages"]["internal_error_log"], {"method": method, "path": path}))
            app.log(traceback.format_exc())
            try:
                self._send_error(app, ServiceError(500, "internal_error"))
            except OSError:
                pass
        finally:
            if request is None or not request.stream_opened:
                app.log_request(self.client_address[0], method, path, status, actor)
                if request is not None:
                    app.keys.watch.used(actor)


class _Serving:
    """What both ends have in common: how many connections at once, and an end that waits for none."""

    app: QueueApp
    serving: threading.Event
    host_names = HOST_NAMES

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self.app.connection_slots.acquire(blocking=False):
            self._turn_away(request, client_address)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.app.connection_slots.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.app.connection_slots.release()

    def _turn_away(self, request: socket.socket, client_address: Any) -> None:
        """Runs on the accepting thread, so it never waits on the client: one short write, then close."""
        payload = json.dumps({"error": {"code": "server_busy",
                                        "message": error_message(self.app.config, ServiceError(503, "server_busy"))}})
        answer = ("HTTP/1.0 503 Service Unavailable\r\nContent-Type: application/json\r\n"
                  "Content-Length: {}\r\nRetry-After: 1\r\nConnection: close\r\n\r\n{}").format(
                      len(payload.encode("utf-8")), payload)
        try:
            request.setblocking(False)
            request.send(answer.encode("utf-8"))
        except OSError:
            pass
        self.shutdown_request(request)
        self.app.log_request(client_address[0] if client_address else "-", "-", "-", 503, "-")

    def handle_error(self, request: Any, client_address: Any) -> None:
        self.app.log(traceback.format_exc())

    def serve_forever(self, poll_interval: float = 0.5) -> None:
        self.serving.set()
        try:
            super().serve_forever(poll_interval)  # type: ignore[misc]
        finally:
            self.serving.clear()

    def stop(self) -> None:
        self.app.stopping.set()
        if self.serving.is_set():  # `shutdown` would wait for ever on a server that never began
            self.shutdown()  # type: ignore[attr-defined]
        self.server_close()  # type: ignore[attr-defined]


class SocketServer(_Serving, UnixHTTPServer):
    host_names = HOST_NAMES + (SOCKET_NAME,)

    def __init__(self, path: str, app: QueueApp) -> None:
        self.app, self.serving = app, threading.Event()
        super().__init__(path, RequestHandler)

    def server_close(self) -> None:
        super().server_close()
        try:
            os.unlink(str(self.server_address))
        except FileNotFoundError:
            pass


class PortServer(_Serving, ThreadingMixIn, HTTPServer):
    daemon_threads = True  # an open event stream must never hold up the end
    block_on_close = False
    allow_reuse_address = True

    def __init__(self, port: int, app: QueueApp, host: str = LOOPBACK) -> None:
        self.app, self.serving = app, threading.Event()
        super().__init__((host, port), RequestHandler)

    def server_bind(self) -> None:
        # The parent class looks up the machine's name, which can wait on a network.
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        # What the system bound, not what was asked for, and before anything can connect.
        if not ipaddress.ip_address(self.server_address[0]).is_loopback:
            raise CannotListen(render_template(self.app.config["messages"]["not_loopback"], {"host": self.server_address[0]}))
        self.server_name, self.server_port = str(self.server_address[0]), int(self.server_address[1])

    @property
    def address(self) -> str:
        return "http://%s:%d" % self.server_address[:2]


def build_server(config: Dict[str, Any], jobs: JobService, keys: KeyRegistry, log_stream: TextIO,
                 port: Optional[int] = None) -> PortServer:
    """The port alone, which is all most tests need."""
    return PortServer(config["port"] if port is None else port, QueueApp(config, jobs, keys, log_stream))
