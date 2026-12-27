"""The service's command line, run as a real subprocess in a home folder of its own."""
from __future__ import annotations

import io
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

from lightkeeper.common import key_file
from lightkeeper.common.paths import Home
from lightkeeper.common.unix_http import ServiceConnection, ServiceError
from queue_service import __main__ as command_line

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class CommandLineTestCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="lkw.", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.home = Home(self.root)

    def run_cli(self, *args, env=None):
        environment = {name: value for name, value in os.environ.items() if not name.startswith("LIGHTKEEPER")}
        environment.update({"LIGHTKEEPER_HOME": self.root} if env is None else env)
        return subprocess.run([sys.executable, "-m", "queue_service"] + list(args), cwd=REPO_ROOT,
                              capture_output=True, text=True, env=environment, timeout=30)

    def keys(self, *args, **more):
        return self.run_cli("keys", *args, **more)

    def make(self, *args):
        """The key itself, handed over as a program would take it."""
        result = self.keys("create", *args, "--out", "-")
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()


class KeyCommandTests(CommandLineTestCase):
    def test_a_new_key_goes_to_a_private_file_and_only_the_path_is_printed(self):
        result = self.keys("create", "home-tasks", "--role", "source", "--source", "home-tasks", "--can", "tasks,results",
                           "--repo", "octo/demo", "--repo", "octo/tools", "--tasks-per-day", "9", "--expires", "90d", "--note", "chores")
        self.assertEqual(result.returncode, 0, result.stderr)
        path = result.stdout.strip()
        self.assertEqual(path, self.home.issued_key_file("home-tasks"))
        key = key_file.read_key(path)
        self.assertNotIn(key[3:], result.stdout + result.stderr)
        listed = self.keys("list").stdout
        for part in ("home-tasks", "tasks, results", "octo/demo, octo/tools", "9 a day", "never", "active"):
            self.assertIn(part, listed)
        self.assertNotIn(key[3:], listed)

    def test_out_names_the_file_or_hands_the_key_to_another_program(self):
        path = os.path.join(self.root, "elsewhere", "worker.env")
        self.assertEqual(self.keys("create", "desk-worker", "--role", "worker", "--machine", "desk", "--out", path).stdout.strip(), path)
        self.assertTrue(key_file.is_key(key_file.read_key(path)))
        self.assertRegex(self.make("cli", "--role", "sender"), r"\Alk_[0-9a-f]{64}\Z")

    def test_a_file_that_is_there_is_never_written_over_by_a_new_key(self):
        path = os.path.join(self.root, "mine.env")
        with open(path, "w") as handle:
            handle.write("mine")
        result = self.keys("create", "cli", "--role", "sender", "--out", path)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        with open(path) as handle:
            self.assertEqual(handle.read(), "mine")
        self.assertNotIn("cli", self.keys("list").stdout)

    def test_a_key_that_could_not_be_written_down_is_taken_away_again(self):
        with open(os.path.join(self.root, "a-file"), "w"):
            pass
        result = self.keys("create", "cli", "--role", "sender", "--out", os.path.join(self.root, "a-file", "cli.env"))
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("revoked", self.keys("list").stdout)

    def test_a_key_is_shown_only_on_a_terminal(self):
        result = self.keys("create", "cli", "--role", "sender", "--show")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertNotIn("cli", self.keys("list").stdout)

        class Terminal(io.StringIO):
            def isatty(self):
                return True

        out = Terminal()
        self.assertEqual(command_line.main(["keys", "create", "cli", "--role", "sender", "--show", "--home", self.root], out, io.StringIO()), 0)
        self.assertTrue(key_file.is_key(out.getvalue().strip()))

    def test_replacing_a_key_replaces_its_file(self):
        self.keys("create", "home-tasks", "--role", "source", "--source", "home-tasks")
        path = self.home.issued_key_file("home-tasks")
        old = key_file.read_key(path)
        result = self.keys("rotate", "home-tasks", "--overlap", "0")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, path), result.stderr)
        self.assertNotEqual(key_file.read_key(path), old)

    def test_taking_a_key_away(self):
        self.keys("create", "cli", "--role", "sender")
        self.assertEqual(self.keys("revoke", "cli").returncode, 0)
        self.assertIn("revoked", self.keys("list").stdout)
        self.assertFalse(os.path.exists(self.home.issued_key_file("cli")))
        again = self.keys("revoke", "cli")
        self.assertEqual(again.returncode, 2)
        self.assertIn("cli", again.stderr)

    def test_roles_says_what_each_can_and_cannot(self):
        said = self.keys("roles").stdout
        for role in ("approver", "sender", "reader", "source", "worker", "triager", "researcher"):
            self.assertIn("\n%s: " % role, "\n" + said)

    def test_a_worker_without_a_machine_is_refused_with_nothing_on_stdout(self):
        result = self.keys("create", "w", "--role", "worker", "--out", "-")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("machine", result.stderr)

    def test_the_state_folder_is_private_and_so_is_the_database(self):
        self.make("a", "--role", "reader")
        for path, mode in ((self.home.state, 0o700), (self.home.service_state, 0o700),
                           (os.path.join(self.home.service_state, "lightkeeper.sqlite3"), 0o600)):
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), mode, path)

    def test_the_folder_can_be_named_on_the_command_line(self):
        self.assertEqual(self.keys("create", "a", "--role", "reader", "--home", self.root, env={"LIGHTKEEPER_HOME": "/nowhere"}).returncode, 0)
        self.assertIn("a\treader", self.keys("list").stdout)

    def test_a_folder_that_depends_on_where_you_stand_is_refused(self):
        result = self.keys("list", "--home", "here")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)


class ServeTestCase(CommandLineTestCase):
    def setUp(self):
        super().setUp()
        self.sender = self.make("cli", "--role", "sender")
        self.worker = self.make("desk-worker", "--role", "worker", "--machine", "buildbox")

    def serve(self, *args):
        self.log_path = os.path.join(self.root, "server.log")
        with open(self.log_path, "w") as log:
            process = subprocess.Popen([sys.executable, "-m", "queue_service", "serve", "--home", self.root] + list(args),
                                       cwd=REPO_ROOT, stdout=log, stderr=subprocess.STDOUT)
        self.addCleanup(self.end, process)
        return process

    def end(self, process):
        if process.poll() is None:
            process.kill()
        process.wait()

    def log(self):
        with open(self.log_path) as handle:
            return handle.read()

    def wait_for(self, pattern, process):
        deadline = time.time() + 15
        while time.time() < deadline and process.poll() is None:
            match = re.search(pattern, self.log())
            if match:
                return match
            time.sleep(0.05)
        self.fail("it did not start: " + self.log())

    def call(self, address, key, method, path, body=None):
        try:
            return 200, ServiceConnection(address, key).json(method, path, body)
        except ServiceError as error:
            return error.status, error.code


class ServeCommandTests(ServeTestCase):
    def test_the_real_service_answers_on_both_ends_and_leaks_no_key(self):
        process = self.serve("--port", "0")
        port = self.wait_for(r"on (http://127\.0\.0\.1:\d+)\n", process).group(1)
        socket_address = "unix:" + self.home.service_socket
        for address in (socket_address, port):
            self.assertEqual(self.call(address, "lk_" + "0" * 64, "GET", "/v1/jobs"), (401, "unauthorized"))
            self.assertEqual(self.call(address, self.sender, "POST", "/v1/claims", {}), (403, "forbidden"))
            status, data = self.call(address, self.sender, "POST", "/v1/jobs", {"title": "t", "prompt": "p", "repo": "octo/demo"})
            self.assertEqual((status, data["job"]["source"]), (200, "cli"))
        self.assertEqual(self.call(socket_address, self.worker, "POST", "/v1/claims", {"machine": "desk"}), (200, {"job": None}))

        second = self.run_cli("serve", "--port", "0")
        self.assertEqual(second.returncode, 2)
        self.assertIn("already running", second.stderr)

        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(timeout=10), 0)
        self.assertFalse(os.path.exists(self.home.service_socket))
        log = self.log()
        self.assertIn("/v1/claims 403 cli", log)
        stored = b""
        for name in os.listdir(self.home.service_state):
            path = os.path.join(self.home.service_state, name)
            if os.path.isfile(path):
                with open(path, "rb") as handle:
                    stored += handle.read()
        self.assertIn(b"keys.unknown", stored)  # written when it stopped, though the minute was not over
        for key in (self.sender, self.worker):
            self.assertNotIn(key[3:], log)
            self.assertNotIn(key[3:].encode(), stored)

    def test_a_port_somebody_else_has_is_said_plainly(self):
        import socket
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen(1)
            process = self.serve("--port", str(taken.getsockname()[1]))
            self.assertEqual(process.wait(timeout=15), 2)
        self.assertIn("cannot be used", self.log())
        self.assertNotIn("Traceback", self.log())
        self.assertFalse(os.path.exists(self.home.service_socket))


if __name__ == "__main__":
    unittest.main()
