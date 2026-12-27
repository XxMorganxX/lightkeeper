"""Where the service listens and who it answers there: the socket, the port of this machine, and the Host."""
from __future__ import annotations

import http.client
import io
import json
import os
import shutil
import tempfile
import threading
import unittest

from lightkeeper.common.unix_http import ServiceConnection, ServiceError
from lightkeeper.common.unix_server import CannotListen
from queue_service import server as serving
from queue_service.api import QueueApp
from tests.queue_service.support import ServiceFixture


class ServingTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ServiceFixture()
        self.addCleanup(self.fixture.cleanup)
        self.folder = tempfile.mkdtemp(prefix="lkw.", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.folder)
        self.path = os.path.join(self.folder, "queue.sock")
        self.log = io.StringIO()
        self.app = QueueApp(self.fixture.config, self.fixture.jobs, self.fixture.keys, self.log)
        self.reader = self.fixture.keys.create("dash", "reader")

    def start(self, server):
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.assertTrue(server.serving.wait(5))
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.stop)
        return server

    def healthz(self, server, host):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.putrequest("GET", "/healthz", skip_host=True)
        if host is not None:
            connection.putheader("Host", host)
        connection.endheaders()
        answer = connection.getresponse()
        return answer.status, json.loads(answer.read())

    def test_one_app_answers_on_the_socket_and_on_the_port(self):
        self.start(serving.SocketServer(self.path, self.app))
        port = self.start(serving.PortServer(0, self.app))
        for address in ("unix:" + self.path, port.address):
            said = ServiceConnection(address, self.reader).json("GET", "/v1/whoami")
            self.assertEqual((said["name"], said["installation"]), ("dash", self.fixture.store.installation), address)

    def test_the_socket_is_gone_when_the_service_has_stopped(self):
        server = serving.SocketServer(self.path, self.app)
        self.assertTrue(os.path.exists(self.path))
        server.stop()
        self.assertFalse(os.path.exists(self.path))

    def test_a_network_address_is_never_listened_on(self):
        with self.assertRaises(CannotListen):
            serving.PortServer(0, self.app, host="0.0.0.0")

    def test_a_call_that_names_another_host_is_refused_before_anything_else(self):
        port = self.start(serving.PortServer(0, self.app))
        for host in ("127.0.0.1", "localhost:9999", "[::1]:8747", "LOCALHOST"):
            self.assertEqual(self.healthz(port, host), (200, {"ok": True}), host)
        for host in ("evil.example", "127.0.0.1.evil.example", "lightkeeper", "", "0.0.0.0:8747", "localhost@evil.example", None):
            status, data = self.healthz(port, host)
            self.assertEqual((status, data["error"]["code"]), (421, "wrong_host"), host)
        self.assertIn("/healthz 421", self.log.getvalue())

    def test_over_the_socket_the_name_is_checked_too(self):
        self.start(serving.SocketServer(self.path, self.app))
        client = ServiceConnection("unix:" + self.path, self.reader)
        connection, answer = client.open("GET", "/healthz", headers={"Host": "evil.example"})
        self.addCleanup(connection.close)
        self.assertEqual(answer.status, 421)
        with self.assertRaises(ServiceError) as raised:
            ServiceConnection("unix:" + self.path, "lk_" + "0" * 64).json("GET", "/v1/whoami")
        self.assertEqual(raised.exception.status, 401)


if __name__ == "__main__":
    unittest.main()
