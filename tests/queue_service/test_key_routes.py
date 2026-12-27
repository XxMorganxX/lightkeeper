"""Keys over HTTP: the two calls that make or replace one, what the page may not do, and what a call with
each kind of key gets."""
from __future__ import annotations

import json
import socket
import time

from lightkeeper.common.key_file import is_key
from tests.queue_service.support import OTHER_REPO, REPO, START_TIME
from tests.queue_service.test_api import ServerTestCase, StreamHelpers

SPEC = {"name": "home-tasks", "role": "source", "source": "home-tasks", "repos": [REPO], "tasks_per_day": 20}


class KeyCallTests(ServerTestCase):
    def post(self, path, body, key=None):
        return self.request("POST", path, key or self.approver, body)

    def confirm(self, body, key=None):
        status, data = self.post("/v1/keys/confirmations", body, key)
        self.assertEqual(status, 201, data)
        return data

    def make(self, spec=SPEC):
        confirmation = self.confirm({"do": "create", "key": spec})["confirmation"]
        status, data = self.post("/v1/keys", {"key": spec, "confirmation": confirmation})
        self.assertEqual(status, 201, data)
        return data

    def assertCode(self, answer, status, code):
        self.assertEqual((answer[0], answer[1].get("error", {}).get("code")), (status, code))

    def test_a_key_is_made_after_its_abilities_were_said_and_works(self):
        said = self.confirm({"do": "create", "key": SPEC})
        self.assertRegex(said["confirmation"], r"\Akc_[0-9a-f]{64}\Z")
        self.assertEqual(said["expires_at"], START_TIME + 120)
        words = " ".join(said["says"])
        for part in ("never approve or accept", REPO, "20 new tasks and brain dumps a day"):
            self.assertIn(part, words)
        status, made = self.post("/v1/keys", {"key": SPEC, "confirmation": said["confirmation"]})
        self.assertEqual(status, 201)
        self.assertTrue(is_key(made["secret"]))
        self.assertEqual((made["key"]["created_by"], made["key"]["can"], made["key"]["state"]),
                         ("ui-approver", ["tasks", "results"], "active"))
        self.assertEqual(self.request("GET", "/v1/whoami", made["secret"])[1]["source"], "home-tasks")

    def test_a_confirmation_is_for_one_press_of_exactly_that_by_that_key(self):
        other = self.fixture.keys.create("couch-page", "approver")
        body = {"do": "create", "key": SPEC}
        once = self.confirm(body)["confirmation"]
        self.post("/v1/keys", {"key": dict(SPEC, name="first"), "confirmation": self.confirm(
            {"do": "create", "key": dict(SPEC, name="first")})["confirmation"]})
        for key, spec, confirmation in ((self.approver, dict(SPEC, repos=[OTHER_REPO]), once), (self.approver, SPEC, once),
                                        (other, SPEC, self.confirm(body)["confirmation"]), (self.approver, SPEC, "kc_" + "0" * 64),
                                        (self.approver, SPEC, None)):
            self.assertCode(self.post("/v1/keys", {"key": spec, "confirmation": confirmation}, key), 409, "key_not_confirmed")
        late = self.confirm(body)["confirmation"]
        self.fixture.clock.advance(120)
        self.assertCode(self.post("/v1/keys", {"key": SPEC, "confirmation": late}), 409, "key_not_confirmed")
        self.assertEqual([key["name"] for key in self.fixture.keys.list() if key["role"] == "source"], ["first"])

    def test_a_reader_key_held_to_results_reads_no_transcript_and_says_so_first(self):
        spec = {"name": "results", "role": "reader", "can": ["results"]}
        status, said = self.post("/v1/keys/confirmations", {"do": "create", "key": spec}, self.approver)
        self.assertEqual(status, 201)
        self.assertIn("cannot read transcripts", " ".join(said["says"]))
        job, key = self.fixture.add_job()["id"], self.fixture.keys.make(spec)
        for path in ("/v1/whoami", "/v1/run_outcomes", "/v1/jobs", "/v1/jobs/" + job, "/v1/workers"):
            self.assertEqual(self.request("GET", path, key)[0], 200, path)
        for path in ("/v1/jobs/%s/transcript" % job, "/v1/jobs/%s/live" % job, "/v1/jobs/%s/result" % job, "/v1/events",
                     "/v1/sources/tasks", "/v1/model_calls"):
            self.assertRefused("GET", path, key, "results")

    def test_only_a_few_confirmations_wait_at_once(self):
        first = self.confirm({"do": "create", "key": SPEC})["confirmation"]
        for _ in range(16):
            self.confirm({"do": "create", "key": SPEC})
        self.assertCode(self.post("/v1/keys", {"key": SPEC, "confirmation": first}), 409, "key_not_confirmed")

    def test_replacing_a_key(self):
        old = self.make()["secret"]
        said = self.confirm({"do": "rotate", "name": "home-tasks", "overlap_seconds": 0})
        self.assertIn("at once", " ".join(said["says"]))
        self.assertCode(self.post("/v1/keys/home-tasks/rotate", {"overlap_seconds": 60, "confirmation": said["confirmation"]}),
                        409, "key_not_confirmed")
        said = self.confirm({"do": "rotate", "name": "home-tasks", "overlap_seconds": 0})
        status, data = self.post("/v1/keys/home-tasks/rotate", {"overlap_seconds": 0, "confirmation": said["confirmation"]})
        self.assertEqual((status, data["old_ends_at"]), (200, START_TIME))
        self.assertCode(self.request("GET", "/v1/whoami", old), 401, "key_replaced")
        self.assertEqual(self.request("GET", "/v1/whoami", data["secret"])[0], 200)

    def test_the_page_makes_no_key_that_decides_or_runs_work_and_the_try_is_traced(self):
        for role in ("approver", "worker", "triager", "researcher"):
            spec = dict({"name": "x", "role": role}, **({"machine": "desk"} if role == "worker" else {}))
            for path, body in (("/v1/keys/confirmations", {"do": "create", "key": spec}), ("/v1/keys", {"key": spec, "confirmation": "x"})):
                self.assertCode(self.post(path, body), 403, "key_made_on_host")
        for name in ("ui-approver", "worker-desk"):
            self.assertCode(self.post("/v1/keys/confirmations", {"do": "rotate", "name": name}), 403, "key_made_on_host")
            self.assertCode(self.post("/v1/keys/%s/rotate" % name, {}), 403, "key_made_on_host")
        self.assertEqual(len(self.refusals()), 12)
        self.assertIn("only on the host", self.refusals()[-1]["summary"])

    def test_taking_a_key_away_needs_no_confirmation_but_not_the_key_in_use(self):
        secret = self.make()["secret"]
        status, data = self.post("/v1/keys/home-tasks/revoke", {})
        self.assertEqual((status, data["key"]["state"], data["key"]["revoked_by"]), (200, "revoked", "ui-approver"))
        self.assertCode(self.request("GET", "/v1/whoami", secret), 401, "key_revoked")
        self.assertCode(self.post("/v1/keys/ui-approver/revoke", {}), 409, "key_in_use_here")
        self.assertCode(self.post("/v1/keys/nobody/revoke", {}), 404, "key_not_found")
        self.assertEqual(self.post("/v1/keys/worker-desk/revoke", {})[0], 200)

    def test_the_list_says_everything_but_the_keys(self):
        secret = self.make()["secret"]
        status, data = self.request("GET", "/v1/keys", self.approver)
        self.assertEqual(status, 200)
        self.assertEqual([(role["role"], role["page"]) for role in data["roles"]],
                         [("approver", False), ("sender", True), ("reader", True), ("source", True), ("worker", False),
                          ("triager", False), ("researcher", False)])
        self.assertIn("home-tasks", [key["name"] for key in data["keys"]])
        for one in self.all_keys + [secret]:
            self.assertNotIn(one[3:], json.dumps(data))
        self.assertNotIn("sha256", json.dumps(data))

    def test_unknown_fields_are_refused(self):
        for path, body in (("/v1/keys/confirmations", {"do": "create", "key": dict(SPEC, admin=True)}), ("/v1/keys/confirmations", {"do": "x"}),
                           ("/v1/keys/confirmations", {"do": "create", "key": SPEC, "now": 1}), ("/v1/keys", {"key": SPEC, "sure": True}),
                           ("/v1/keys/ui-approver/revoke", {"note": "x"}), ("/v1/keys/confirmations", {"do": "create"})):
            with self.subTest(body=body):
                self.assertCode(self.post(path, body), 400, "invalid_field")

    def test_a_key_that_is_used_says_when(self):
        self.request("GET", "/v1/jobs", self.reader)
        deadline = time.time() + 5
        while self.fixture.keys.get("dash-reader")["last_used_at"] is None and time.time() < deadline:
            time.sleep(0.01)  # written after the answer, on the server's thread
        self.assertEqual(self.fixture.keys.get("dash-reader")["last_used_at"], START_TIME)

    def test_making_and_removing_keys_is_no_decision_about_work(self):
        self.make()
        self.post("/v1/keys/home-tasks/revoke", {})
        self.assertEqual(self.request("GET", "/v1/decisions", self.approver)[1]["decisions"], [])


class SourceKeyTests(ServerTestCase):
    config_overrides = {"keys": {"source_requests_per_minute": 3}}

    def test_a_source_that_calls_too_often_gets_429_and_when_to_come_back(self):
        key = self.fixture.keys.create("home-tasks", "source", source="home-tasks")
        for _ in range(3):
            self.assertEqual(self.request("GET", "/v1/whoami", key)[0], 200)
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(("GET /v1/whoami HTTP/1.0\r\nHost: localhost\r\nAuthorization: Bearer %s\r\n\r\n" % key).encode())
            answer = b"".join(iter(lambda: sock.recv(4096), b"")).decode()
        self.assertIn(" 429 ", answer.splitlines()[0])
        self.assertIn("Retry-After: 60", answer)
        self.assertEqual(self.request("GET", "/v1/whoami", self.reader)[0], 200)

    def test_it_may_do_only_what_it_was_given(self):
        dumps = self.fixture.keys.create("notes", "source", source="notes-app", can=["dumps"])
        news = self.fixture.keys.create("alerts", "source", source="alerts", can=["signals"], repos=[REPO])
        dump, signal = {"title": "t", "text": "words"}, {"repo": REPO, "kind": "incident", "note": "It fell over."}
        self.assertEqual(self.request("POST", "/v1/task_lake", dumps, dump)[0], 201)
        self.assertRefused("POST", "/v1/scout_signals", dumps, "notes", signal)
        self.assertEqual(self.request("POST", "/v1/scout_signals", news, signal)[0], 201)
        status, data = self.request("POST", "/v1/scout_signals", news, dict(signal, repo=OTHER_REPO))
        self.assertEqual((status, data["error"]["code"]), (403, "key_repo_not_allowed"))
        self.assertIn(OTHER_REPO, self.refusals()[-1]["summary"])


class WorkerSeesItsOwnTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat(self.buildbox)
        self.heartbeat(self.desk)
        self.mine = self.add_released_job(pin_machine="buildbox")
        self.other = self.add_released_job(pin_machine="desk")
        self.claim(self.buildbox)
        self.claim(self.desk)

    def test_the_list_holds_only_its_own_jobs_whatever_it_asks_for(self):
        for query in ("", "?machine=desk", "?machine=buildbox"):
            jobs = self.request("GET", "/v1/jobs" + query, self.buildbox)[1]["jobs"]
            self.assertEqual([job["id"] for job in jobs], [self.mine["id"]], query)
        self.assertEqual(len(self.request("GET", "/v1/jobs", self.reader)[1]["jobs"]), 2)

    def test_the_job_of_another_machine_is_not_there(self):
        path = "/v1/jobs/{}"
        self.assertEqual(self.request("GET", path.format(self.mine["id"]), self.buildbox)[0], 200)
        for more in ("", "/research_report", "/check_order"):
            status, data = self.request("GET", path.format(self.other["id"]) + more, self.buildbox)
            self.assertEqual((status, data["error"]["code"]), (404, "job_not_found"), more)

    def test_a_job_it_lost_is_still_its_to_ask_about(self):
        self.request("POST", "/v1/jobs/{}/requeue".format(self.mine["id"]), self.approver, {})
        self.assertEqual(self.request("GET", "/v1/jobs/" + self.mine["id"], self.buildbox)[0], 200)


class StreamEndsWithItsKeyTests(StreamHelpers, ServerTestCase):
    config_overrides = {"sse_poll_seconds": 0.02, "sse_keepalive_seconds": 0.2}

    def ended(self, sock):
        sock.settimeout(5)
        rest = b""
        try:
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    return rest
                rest += chunk
        except socket.timeout:
            self.fail("the stream was still open")

    def test_a_revoked_key_gets_no_further_event(self):
        with self.open_stream("/v1/events/stream", self.reader) as sock:
            self.read_until(sock, b"key.created")
            self.fixture.keys.revoke("dash-reader")
            self.add_job()
            self.assertNotIn(b"job.enqueued", self.ended(sock))

    def test_a_quiet_stream_ends_too(self):
        self.fixture.keys.rotate("dash-reader", 60)
        with self.open_stream("/v1/events/stream", self.reader) as sock:
            self.read_until(sock, b"key.rotated")
            self.fixture.clock.advance(60)
            self.ended(sock)
