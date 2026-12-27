"""The service's client and server ends, against real sockets."""

import json
import os
import shutil
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from lightkeeper.common import unix_http, unix_server

KEY = "lk_" + "0" * 64


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.seen.append((self.command, self.path, dict(self.headers), body, self.client_address))
        status, answer, headers = self.server.answer
        data = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = answer


class SocketTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="lkw.", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.folder)
        self.path = os.path.join(self.folder, "s.sock")

    def serve(self, server):
        server.seen, server.answer = [], (200, {}, {})
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def on_a_socket(self):
        return self.serve(unix_server.UnixHTTPServer(self.path, Handler)), unix_http.ServiceConnection("unix:" + self.path, KEY, 5)


class ClientTests(SocketTests):
    def test_a_call_over_the_socket_carries_the_key_and_the_body(self):
        server, client = self.on_a_socket()
        server.answer = (200, {"ok": "é"}, {})
        self.assertEqual(client.json("POST", "/v1/x", {"a": "ü"}), {"ok": "é"})
        method, path, headers, body, caller = server.seen[0]
        self.assertEqual((method, path, json.loads(body.decode("utf-8"))), ("POST", "/v1/x", {"a": "ü"}))
        self.assertEqual((headers["Authorization"], headers["Host"]), ("Bearer " + KEY, "lightkeeper"))
        self.assertEqual(caller, ("local", 0))

    def test_a_call_over_a_port_of_this_machine_ignores_every_proxy(self):
        server = self.serve(HTTPServer(("127.0.0.1", 0), Handler))
        proxies = {name: "http://127.0.0.1:1" for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY")}
        with mock.patch.dict(os.environ, proxies):
            client = unix_http.ServiceConnection("http://localhost:%d" % server.server_port, KEY, 5)
            self.assertEqual(client.json("GET", "/v1/x"), {})
        self.assertEqual(server.seen[0][1], "/v1/x")

    def test_a_redirect_is_an_error_and_is_not_followed(self):
        server, client = self.on_a_socket()
        server.answer = (302, {}, {"Location": "/elsewhere"})
        with self.assertRaises(unix_http.ServiceError) as raised:
            client.json("GET", "/v1/x")
        self.assertEqual((raised.exception.status, len(server.seen)), (302, 1))

    def test_a_refusal_keeps_its_code_and_message(self):
        server, client = self.on_a_socket()
        server.answer = (409, {"error": {"code": "wrong_state", "message": "It has ended."}}, {})
        with self.assertRaises(unix_http.ServiceError) as raised:
            client.json("GET", "/v1/x")
        self.assertEqual((raised.exception.code, raised.exception.message, raised.exception.transient),
                         ("wrong_state", "It has ended.", False))
        server.answer = (503, b"not json", {})
        with self.assertRaises(unix_http.ServiceError) as raised:
            client.json("GET", "/v1/x")
        self.assertTrue(raised.exception.transient)

    def test_no_answer_and_a_strange_answer_are_the_same_kind_of_trouble(self):
        with self.assertRaises(unix_http.ServiceUnreachable):
            unix_http.ServiceConnection("unix:" + self.path, KEY, 5).json("GET", "/v1/x")
        server, client = self.on_a_socket()
        for answer in (b"<html>", b"[]", b"\xff"):
            server.answer = (200, answer, {})
            with self.subTest(answer), self.assertRaises(unix_http.ServiceUnreachable):
                client.json("GET", "/v1/x")

    def test_a_bad_address_or_key_is_refused_before_any_call_and_the_key_is_not_shown(self):
        with self.assertRaises(ValueError):
            unix_http.ServiceConnection("https://example.com", KEY)
        for key in (KEY + "\n", "two words", "", None, "clé"):
            with self.subTest(key), self.assertRaises(ValueError) as raised:
                unix_http.ServiceConnection("unix:" + self.path, key)
            self.assertNotIn(KEY, str(raised.exception))


class ServerTests(SocketTests):
    def test_only_the_owner_can_connect(self):
        self.on_a_socket()
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_a_folder_others_can_open_is_refused(self):
        os.chmod(self.folder, 0o755)
        with self.assertRaisesRegex(unix_server.CannotListen, "chmod 700"):
            unix_server.UnixHTTPServer(self.path, Handler)

    def test_a_socket_left_by_a_killed_server_is_replaced(self):
        left = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        left.bind(self.path)
        left.close()
        _, client = self.on_a_socket()
        self.assertEqual(client.json("GET", "/v1/x"), {})

    def test_a_socket_that_answers_or_another_file_is_left_alone(self):
        self.on_a_socket()
        with self.assertRaisesRegex(unix_server.CannotListen, "already answers"):
            unix_server.UnixHTTPServer(self.path, Handler)
        other = os.path.join(self.folder, "file")
        with open(other, "w", encoding="utf-8") as handle:
            handle.write("mine")
        with self.assertRaisesRegex(unix_server.CannotListen, "not a socket"):
            unix_server.UnixHTTPServer(other, Handler)
        self.assertTrue(os.path.exists(other))

    def test_a_lock_is_held_by_one_at_a_time(self):
        path = os.path.join(self.folder, "lock")
        held = unix_server.hold_lock(path)
        with self.assertRaisesRegex(unix_server.CannotListen, "already running"):
            unix_server.hold_lock(path)
        os.close(held)
        os.close(unix_server.hold_lock(path))


if __name__ == "__main__":
    unittest.main()
