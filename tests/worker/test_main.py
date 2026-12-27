"""`python3 -m worker run --once` as a real process, against a minimal local service on an
ephemeral port: config, machine.json, the key file and the HTTP client wired together."""

from __future__ import annotations

import fcntl
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from lightkeeper import settings as owners
from lightkeeper.common.key_file import write_key
from lightkeeper.common.paths import Home
from tests.worker.helpers import TempDirTestCase

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KEY = "lk_" + "12" * 32
# `python3 -m worker`, on a machine that always has room: whether the one running the tests has any
# memory, disk or processor time to spare is not what these tests are about.
WITH_ROOM = ("import runpy, worker.room; worker.room.Room.problem = lambda room: None; %s"
             "runpy.run_module('worker', run_name='__main__')")
# And one that has proved that it holds an agent in, which takes a real claude.
PROVED = ("import worker.isolation_check as c; "
          "c.IsolationGate.ready = lambda gate, stop=None: setattr(gate, 'reason', None) or True; ")


class MinimalService(BaseHTTPRequestHandler):
    calls = []
    settings = {}  # the host's

    def log_message(self, *args):
        pass

    @staticmethod
    def for_worker():
        given = MinimalService.settings
        return given if "digest" in given else owners.for_worker(owners.Settings(owners.check(given)))

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        MinimalService.calls.append((self.command, self.path.split("?")[0], self.headers.get("Authorization"), body))
        if self.headers.get("Authorization") != "Bearer " + KEY:
            status, payload = 401, {"error": {"code": "unauthorized", "message": "no"}}
        else:
            path = self.path.split("?")[0]
            payload = {
                "/v1/whoami": {"name": "worker-buildbox", "role": "worker", "machine": "buildbox"},
                "/v1/workers/heartbeat": {"machine": "buildbox", "now": 1, "settings_digest": self.for_worker()["digest"]},
                "/v1/settings/worker": self.for_worker(),
                "/v1/jobs": {"jobs": []},
                "/v1/claims": {"job": None},
            }.get(path, {"results": []})
            status = 200
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _answer


class MainTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        MinimalService.calls, MinimalService.settings = [], {}
        self.server = HTTPServer(("127.0.0.1", 0), MinimalService)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.home = Home(str(self.root / "lk"))
        self.state_dir = Path(self.home.worker_state)
        self.state_dir.mkdir(parents=True)
        self.key_file = self.home.key_file("worker")
        write_key(self.key_file, KEY)
        (self.state_dir / "machine.json").write_text(json.dumps({
            "service": "http://127.0.0.1:%d" % self.server.server_address[1],
            "key_file": self.key_file,
            "repos_dir": str(self.root / "repos"),
            "worktrees_dir": str(self.root / "worktrees"),
        }))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        super().tearDown()

    def run_worker(self, proved=True):
        return subprocess.run([sys.executable, "-c", WITH_ROOM % (PROVED if proved else ""), "run", "--home", self.home.root, "--once"],
                              cwd=REPO, capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, HOME=str(self.root)))  # no real claude or account

    def test_with_nothing_set_up_beyond_its_key_it_asks_for_work(self):
        done = self.run_worker()
        self.assertEqual(done.returncode, 0, done.stderr)
        paths = [call[1] for call in MinimalService.calls]
        # A machine given no job then asks for a brain dump's work (SPEC, Task Lake), then a scout run.
        self.assertEqual(paths[-4:], ["/v1/claims", "/v1/task_lake/claims", "/v1/scout_claims", "/v1/task_checks/next"])

    def test_one_iteration_says_who_it_is_and_what_the_machine_is(self):
        done = self.run_worker()
        self.assertEqual(done.returncode, 0, done.stderr)
        paths = [call[1] for call in MinimalService.calls]
        self.assertEqual(paths[0], "/v1/whoami")
        self.assertIn("/v1/workers/heartbeat", paths)
        heartbeat = next(call for call in MinimalService.calls if call[1] == "/v1/workers/heartbeat")
        body = json.loads(heartbeat[3])
        self.assertEqual(body, {"repos": [], "sessions_at_once": 2, "has_room": True, "deliveries": {}, "state": "ready",
                                "settings_digest": MinimalService.for_worker()["digest"]})  # the clone does not exist
        about = next(call for call in MinimalService.calls if call[1] == "/v1/workers/about")
        self.assertEqual([(login["id"], login["state"]) for login in json.loads(about[3])["logins"]],
                         [("default", "unknown")])  # nor does a claude
        self.assertIsNone(json.loads(about[3]).get("codex"))  # films are off, so nothing asks about it

    def test_a_machine_that_has_not_proved_that_it_holds_an_agent_in_says_so_and_asks_for_nothing(self):
        done = self.run_worker(proved=False)  # there is no claude here to prove it with
        self.assertEqual(done.returncode, 0, done.stderr)
        paths = [call[1] for call in MinimalService.calls]
        self.assertFalse([path for path in paths if path.endswith("claims")])
        body = json.loads(next(call for call in MinimalService.calls if call[1] == "/v1/workers/heartbeat")[3])
        self.assertEqual(body["state"], "blocked")
        self.assertIn("version", body["reason"])
        events = [event for call in MinimalService.calls if call[1] == "/v1/events" for event in json.loads(call[3])["events"]]
        self.assertEqual([(event["kind"], event["job_id"]) for event in events], [("worker.isolation_failed", None)])

    def test_the_key_never_appears_in_the_worker_output(self):
        done = self.run_worker()
        self.assertNotIn(KEY, done.stdout + done.stderr)

    def test_a_key_file_others_can_read_stops_the_worker_before_any_call(self):
        os.chmod(self.key_file, 0o644)
        done = self.run_worker()
        self.assertEqual(done.returncode, 2)
        self.assertEqual(MinimalService.calls, [])
        self.assertNotIn(KEY, done.stderr)

    def test_a_second_worker_in_the_same_folder_does_not_start(self):
        with open(str(self.state_dir / "worker.lock"), "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            done = self.run_worker()
        self.assertEqual(done.returncode, 4)
        self.assertIn("already running", done.stderr)
        self.assertEqual(MinimalService.calls, [])

    def test_it_waits_for_a_service_that_starts_later_and_ends_when_told_to_finish(self):
        machine = json.loads((self.state_dir / "machine.json").read_text())
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        address = next(name for name in machine if name.startswith("service"))
        (self.state_dir / "machine.json").write_text(json.dumps(dict(machine, **{address: "http://127.0.0.1:%d" % port})))
        worker = subprocess.Popen([sys.executable, "-c", WITH_ROOM % PROVED, "run", "--home", self.home.root], cwd=REPO,
                                  stderr=subprocess.PIPE, text=True, env=dict(os.environ, HOME=str(self.root)))
        self.addCleanup(worker.stderr.close)
        self.addCleanup(worker.kill)
        self.assertIn("waiting for the service", worker.stderr.readline())
        late = HTTPServer(("127.0.0.1", port), MinimalService)
        self.addCleanup(late.server_close)
        self.addCleanup(late.shutdown)
        threading.Thread(target=late.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        deadline = time.time() + 30
        while not any(call[1] == "/v1/workers/heartbeat" for call in MinimalService.calls):
            self.assertLess(time.time(), deadline, "it never reached the service")
            time.sleep(0.05)
        worker.send_signal(signal.SIGUSR1)
        self.assertEqual(worker.wait(30), 0)

    def own_settings(self, value):
        os.makedirs(self.home.settings, exist_ok=True)
        Path(self.home.settings, "settings.json").write_text(json.dumps(value))

    def start(self):
        """The worker as `up` runs it, and what it says."""
        log = self.root / "worker.log"
        with open(str(log), "w") as handle:
            worker = subprocess.Popen([sys.executable, "-c", WITH_ROOM % PROVED, "run", "--home", self.home.root], cwd=REPO,
                                      stderr=handle, text=True, env=dict(os.environ, HOME=str(self.root), PYTHONPATH=REPO))
        self.addCleanup(worker.wait)
        self.addCleanup(worker.kill)
        return worker, log.read_text

    def until(self, found, said):
        deadline = time.time() + 40
        while not found():
            self.assertLess(time.time(), deadline, said())
            time.sleep(0.05)

    def heartbeats(self):
        return [json.loads(call[3]) for call in MinimalService.calls if call[1] == "/v1/workers/heartbeat"]

    def test_other_settings_on_the_host_have_it_start_again_with_them_as_the_same_process(self):
        worker, said = self.start()
        self.until(self.heartbeats, said)
        before = MinimalService.for_worker()["digest"]
        MinimalService.settings = {"isolation": {"block_commands": ["terraform"]}, "limits": {"disk_free_gb": 77}}
        after = MinimalService.for_worker()["digest"]
        self.until(lambda: self.heartbeats()[-1]["settings_digest"] == after, said)
        self.assertEqual({beat["settings_digest"] for beat in self.heartbeats()}, {before, after})
        self.assertIn("starting again with the settings", said())
        self.assertIsNone(worker.poll())
        events = lambda: [event for call in MinimalService.calls if call[1] == "/v1/events" for event in json.loads(call[3])["events"]]
        self.until(lambda: any(event["kind"] == "worker.settings_applied" for event in events()), said)
        worker.send_signal(signal.SIGUSR1)
        self.assertEqual(worker.wait(30), 0)

    def test_settings_that_cannot_be_used_leave_the_machine_blocked_with_the_reason_until_they_can(self):
        self.own_settings({"models": {"codeing": "opus"}})
        worker, said = self.start()
        self.until(self.heartbeats, said)
        self.assertEqual(self.heartbeats()[0]["state"], "blocked")
        self.assertIn("Run lightkeeper check", self.heartbeats()[0]["reason"])
        self.assertNotIn("codeing", json.dumps(self.heartbeats()))
        self.assertIn("models.codeing is not a setting", said())
        self.assertFalse([call for call in MinimalService.calls if call[1].endswith("claims")])
        self.own_settings({"models": {"coding": "opus"}})
        self.until(lambda: self.heartbeats()[-1]["state"] == "ready", said)
        self.assertIsNone(worker.poll())

    def test_a_limit_this_version_does_not_know_stops_it(self):
        MinimalService.settings = {"digest": "a" * 64, "version": 1, "settings": {"isolation": {"no_talking": True}}}
        done = self.run_worker()
        self.assertEqual(done.returncode, 2)
        self.assertIn("older than the host", self.heartbeats()[0]["reason"])

    def test_the_isolation_proof_can_be_asked_for_and_one_that_could_not_run_is_no_pass(self):
        """`lightkeeper check --isolation` reads this. There is no claude in this home."""
        done = subprocess.run([sys.executable, "-m", "worker", "check", "--isolation", "--json", "--home",
                               self.home.root], cwd=REPO, capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, HOME=str(self.root)))
        self.assertEqual(done.returncode, 1, done.stderr)
        report = json.loads(done.stdout)["isolation"]
        self.assertIs(report["passed"], False)
        self.assertTrue(report["reason"])
        self.assertEqual(MinimalService.calls, [])

    def test_the_hook_subcommand_is_reachable(self):
        done = subprocess.run([sys.executable, "-m", "worker", "hook", "--run-dir", str(self.root / "none"),
                               "--event", "Stop"], cwd=REPO, input=b"{}", capture_output=True, timeout=30)
        self.assertEqual(done.returncode, 0)
