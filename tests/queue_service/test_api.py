"""HTTP-level tests: the real server on 127.0.0.1, port 0, in a temp state dir, with a fake
pull request host and a clock the tests move."""
from __future__ import annotations

import http.client
import io
import json
import os
import socket
import threading
import time
import unittest
from typing import Any, Dict, Optional, Tuple

from queue_service.server import build_server
from tests.queue_service.support import (OTHER_REPO, REPO, START_TIME, SESSION_A, SESSION_B, SHA_1, SHA_2, ServiceFixture,
                                         result_of)


class ServerTestCase(unittest.TestCase):
    config_overrides: Optional[dict] = None

    def setUp(self):
        self.fixture = ServiceFixture(self.config_overrides)
        self.log = io.StringIO()
        self.server = build_server(self.fixture.config, self.fixture.jobs, self.fixture.keys, self.log, port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.05), daemon=True)
        self.thread.start()
        keys = self.fixture.keys
        self.sender = keys.create("cli-sender", "sender")
        self.approver = keys.create("ui-approver", "approver")
        self.reader = keys.create("dash-reader", "reader")
        self.buildbox = keys.create("worker-buildbox", "worker", machine="buildbox")
        self.desk = keys.create("worker-desk", "worker", machine="desk")
        self.all_keys = [self.sender, self.approver, self.reader, self.buildbox, self.desk]

    def tearDown(self):
        self.server.stop()
        self.thread.join(timeout=5)
        self.fixture.cleanup()

    def request(self, method: str, path: str, token: Optional[str] = None, body: Any = None,
                headers: Optional[Dict[str, str]] = None, raw: bool = False) -> Tuple[int, Any]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        all_headers = dict(headers or {})
        if token is not None:
            all_headers["Authorization"] = "Bearer " + token
        payload = None
        if isinstance(body, (bytes, bytearray)):
            payload = bytes(body)
        elif body is not None:
            payload = json.dumps(body).encode()
            all_headers.setdefault("Content-Type", "application/json")
        try:
            connection.request(method, path, body=payload, headers=all_headers)
            response = connection.getresponse()
            data = response.read()
        finally:
            connection.close()
        if raw:
            return response.status, data
        return response.status, json.loads(data) if data else None

    def kinds(self, job_id=None):
        return self.fixture.event_kinds(job_id)

    def refusals(self):
        return [e for e in self.fixture.events() if e["kind"] == "access.refused"]

    def assertRefused(self, method, path, token, actor, body=None):
        before = len(self.refusals())
        status, data = self.request(method, path, token, body if body is not None else {})
        self.assertEqual(status, 403, (method, path, data))
        self.assertEqual(data["error"]["code"], "forbidden")
        refusals = self.refusals()
        self.assertEqual(len(refusals), before + 1)
        self.assertEqual(refusals[-1]["actor"], actor)
        self.assertEqual(refusals[-1]["detail"]["path"], path.split("?")[0])

    def add_job(self, **fields) -> dict:
        body = {"title": "Fix it", "prompt": "Fix the thing", "repo": REPO}
        body.update(fields)
        status, data = self.request("POST", "/v1/jobs", self.sender, body)
        self.assertEqual(status, 201, data)
        return data["job"]

    def add_released_job(self, **fields) -> dict:
        job = self.add_job(**fields)
        status, data = self.request("POST", "/v1/jobs/{}/release".format(job["id"]), self.approver, {})
        self.assertEqual(status, 200, data)
        return data["job"]

    def heartbeat(self, token, repos=(REPO,)):
        status, data = self.request("POST", "/v1/workers/heartbeat", token, {"state": "ready", "repos": list(repos)})
        self.assertEqual(status, 200, data)

    def claim(self, token):
        status, data = self.request("POST", "/v1/claims", token, {})
        self.assertEqual(status, 200, data)
        return data

    def start(self, token, job, session_id=SESSION_A):
        return self.request("POST", "/v1/jobs/{}/start".format(job["id"]), token,
                            {"session_id": session_id, "branch": job["branch"]})

    def pr_url(self, number=7, repo=REPO):
        return "https://github.com/{}/pull/{}".format(repo, number)

    def run_to_review(self, token, job_id, head_sha=SHA_1):
        claimed = self.claim(token)["job"]
        self.assertEqual(claimed["id"], job_id)
        self.assertEqual(self.start(token, claimed)[0], 200)
        status, data = self.request("PUT", "/v1/jobs/{}/result".format(job_id), token, result_of(claimed, head_sha))
        self.assertEqual(status, 200, data)
        status, data = self.request("POST", "/v1/jobs/{}/report".format(job_id), token, {"outcome": "ready", "head_sha": head_sha})
        self.assertEqual(status, 200, data)
        return data["job"]

    def accept_and_deliver(self, token, job_id, how="pull_request", number=7):
        """The owner's yes, and the machine that takes the work out."""
        self.request("POST", "/v1/workers/heartbeat", token,
                     {"state": "ready", "repos": [REPO], "deliveries": {REPO: ["branch", "pull_request"]}})
        path = "/v1/jobs/{}".format(job_id)
        head = self.request("GET", path, self.reader)[1]["job"]["head_sha"]
        status, data = self.request("POST", path + "/accept", self.approver, {"head_sha": head, "how": how})
        self.assertEqual((status, data["job"]["status"]), (200, "delivering"), data)
        item = self.request("POST", "/v1/deliveries", token, {})[1]["delivery"]
        self.assertEqual(item["job_id"], job_id)
        body = {"head_sha": head, "outcome": "delivered", "where": REPO, "base_branch": item["base_branch"]}
        if how != "branch":
            body["pr_url"] = item["pr_url"] or self.pr_url(number)
            self.fixture.host.add(body["pr_url"], item["branch"], head)
        status, data = self.request("POST", path + "/delivery/report", token, body)
        self.assertEqual(status, 200, data)
        return data["job"]


class AuthenticationTests(ServerTestCase):
    def test_healthz_needs_no_key_and_returns_no_data(self):
        self.assertEqual(self.request("GET", "/healthz"), (200, {"ok": True}))

    def test_a_missing_key_is_401_and_not_traced(self):
        before = len(self.fixture.events())
        status, data = self.request("GET", "/v1/jobs")
        self.assertEqual(status, 401)
        self.assertEqual(data["error"]["code"], "unauthorized")
        self.assertEqual(len(self.fixture.events()), before)

    def test_an_unknown_key_is_401(self):
        self.assertEqual(self.request("GET", "/v1/jobs", "lk_" + "0" * 64)[0], 401)

    def test_a_key_that_is_over_is_401_and_says_why(self):
        self.fixture.keys.revoke("dash-reader")
        status, data = self.request("GET", "/v1/jobs", self.reader)
        self.assertEqual((status, data["error"]["code"]), (401, "key_revoked"))

    def test_whoami_says_who_the_key_is_and_what_it_may(self):
        self.assertEqual(self.request("GET", "/v1/whoami", self.buildbox),
                         (200, {"name": "worker-buildbox", "role": "worker", "machine": "buildbox", "source": None, "can": [],
                                "repos": None, "tasks_per_day": None, "expires_at": None, "installation": self.fixture.store.installation}))
        self.assertEqual(self.request("GET", "/v1/whoami", self.sender)[1]["machine"], None)
        source = self.fixture.keys.create("home-tasks", "source", source="home-tasks", repos=[REPO], expires_at=START_TIME + 60)
        self.assertEqual(self.request("GET", "/v1/whoami", source)[1],
                         {"name": "home-tasks", "role": "source", "machine": None, "source": "home-tasks",
                          "can": ["tasks", "results"], "repos": [REPO], "tasks_per_day": 1000, "expires_at": START_TIME + 60,
                          "installation": self.fixture.store.installation})

    def test_401_is_logged_without_the_presented_key(self):
        bogus = "lk_" + "9" * 64
        self.request("GET", "/v1/jobs", bogus)
        # The request line is logged after the answer is sent, on the server's thread.
        deadline = time.monotonic() + 5
        while "401" not in self.log.getvalue() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIn("401", self.log.getvalue())
        self.assertNotIn(bogus, self.log.getvalue())


class RoleTests(ServerTestCase):
    def test_only_an_approver_chooses_where_a_repo_is_worked_on(self):
        self.heartbeat(self.buildbox)
        body = {"repo": REPO, "machine": "buildbox"}
        for token, actor in ((self.sender, "cli-sender"), (self.reader, "dash-reader"), (self.buildbox, "worker-buildbox")):
            self.assertRefused("POST", "/v1/workers/preferred", token, actor, body)
        self.assertEqual(self.request("POST", "/v1/workers/preferred", self.approver, body), (200, {"preferred": {REPO: "buildbox"}}))
        self.assertEqual(self.request("GET", "/v1/workers", self.reader)[1]["preferred"], {REPO: "buildbox"})

    def setUp(self):
        super().setUp()
        self.heartbeat(self.buildbox)
        self.job = self.add_released_job()

    def test_sender_cannot_claim(self):
        self.assertRefused("POST", "/v1/claims", self.sender, "cli-sender")
        self.assertEqual(self.fixture.jobs.get_job(self.job["id"])["status"], "queued")

    def test_sender_cannot_accept_and_the_refusal_names_the_job(self):
        path = "/v1/jobs/{}/accept".format(self.job["id"])
        self.assertRefused("POST", path, self.sender, "cli-sender")
        self.assertEqual(self.refusals()[-1]["job_id"], self.job["id"])

    def test_sender_cannot_release(self):
        self.assertRefused("POST", "/v1/jobs/{}/release".format(self.job["id"]), self.sender, "cli-sender")

    def test_reader_can_only_read(self):
        job_path = "/v1/jobs/{}".format(self.job["id"])
        for method, path in [("POST", "/v1/jobs"), ("POST", job_path + "/release"), ("POST", "/v1/claims"),
                             ("POST", "/v1/events"), ("POST", "/v1/workers/heartbeat"), ("POST", "/v1/workers/about"),
                             ("POST", job_path + "/accept"), ("POST", job_path + "/cancel"),
                             ("POST", job_path + "/renew"), ("PUT", job_path + "/transcript?session_id={}&round=0"
                                                             .format(SESSION_A))]:
            with self.subTest(path=path):
                self.assertRefused(method, path, self.reader, "dash-reader")
        for path in ["/v1/jobs", job_path, "/v1/workers", "/v1/events", job_path + "/transcripts", "/v1/whoami"]:
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path, self.reader)[0], 200)

    def test_approver_cannot_claim_or_post_worker_events(self):
        self.assertRefused("POST", "/v1/claims", self.approver, "ui-approver")
        self.assertRefused("POST", "/v1/events", self.approver, "ui-approver",
                           body={"events": [{"id": "x", "ts": 1, "job_id": self.job["id"], "kind": "worker.pushed",
                                             "summary": "", "detail": {}}]})
        self.assertRefused("POST", "/v1/workers/heartbeat", self.approver, "ui-approver", body={"state": "ready", "repos": []})

    def test_worker_cannot_add_release_or_accept(self):
        self.assertRefused("POST", "/v1/jobs", self.buildbox, "worker-buildbox",
                           body={"title": "t", "prompt": "p", "repo": REPO})
        self.assertRefused("POST", "/v1/jobs/{}/release".format(self.job["id"]), self.buildbox, "worker-buildbox")
        self.assertRefused("POST", "/v1/jobs/{}/accept".format(self.job["id"]), self.buildbox, "worker-buildbox")

    def test_refusal_from_a_worker_records_its_machine(self):
        self.request("POST", "/v1/jobs/{}/accept".format(self.job["id"]), self.buildbox, {})
        self.assertEqual(self.refusals()[-1]["machine"], "buildbox")


class WorkerIdentityTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat(self.buildbox)
        self.heartbeat(self.desk)
        self.job = self.add_released_job()

    def test_machine_in_the_heartbeat_body_is_ignored(self):
        self.request("POST", "/v1/workers/heartbeat", self.buildbox, {"state": "ready", "repos": [OTHER_REPO], "machine": "desk"})
        workers = {w["machine"]: w for w in self.request("GET", "/v1/workers", self.reader)[1]["workers"]}
        self.assertEqual(workers["desk"]["repos"], [REPO])
        self.assertEqual(workers["buildbox"]["repos"], [OTHER_REPO])

    def test_machine_in_the_claim_body_is_ignored(self):
        status, data = self.request("POST", "/v1/claims", self.buildbox, {"machine": "desk"})
        self.assertEqual(data["job"]["machine"], "buildbox")

    def test_other_worker_cannot_renew_start_report_or_upload(self):
        job = self.claim(self.buildbox)["job"]
        base = "/v1/jobs/{}".format(job["id"])
        attempts = [
            ("POST", base + "/renew", {}),
            ("POST", base + "/start", {"session_id": SESSION_A, "branch": job["branch"], "machine": "buildbox"}),
        ]
        for method, path, body in attempts:
            with self.subTest(path=path):
                status, data = self.request(method, path, self.desk, body)
                self.assertEqual((status, data["error"]["code"]), (403, "not_job_owner"))
        self.assertEqual(self.start(self.buildbox, job)[0], 200)
        status, data = self.request("POST", base + "/report", self.desk,
                                    {"outcome": "ready", "head_sha": SHA_1, "machine": "buildbox"})
        self.assertEqual(status, 403)
        status, data = self.request("PUT", base + "/transcript?session_id={}&round=0".format(SESSION_A),
                                    self.desk, b"{}\n")
        self.assertEqual(status, 403)
        refused_by_desk = [e for e in self.refusals() if e["actor"] == "worker-desk"]
        self.assertEqual(len(refused_by_desk), 4)
        self.assertEqual(self.fixture.jobs.get_job(job["id"])["status"], "running")

    def test_worker_cannot_forge_service_events(self):
        job = self.claim(self.buildbox)["job"]
        forged = ["job.approved", "job.merged", "run.ready", "run.started", "job.released", "access.refused"]
        events = [{"id": "f{}".format(i), "ts": 1.0, "job_id": job["id"], "kind": kind, "summary": "forged",
                   "detail": {}} for i, kind in enumerate(forged)]
        status, data = self.request("POST", "/v1/events", self.buildbox, {"events": events})
        self.assertEqual(status, 200)
        self.assertEqual([r["status"] for r in data["results"]], ["rejected"] * len(forged))
        stored_ids = {e["id"] for e in self.fixture.events()}
        self.assertFalse(stored_ids & {"f{}".format(i) for i in range(len(forged))})
        self.assertEqual(self.fixture.jobs.get_job(job["id"])["status"], "claimed")

    def test_half_a_character_in_one_event_does_not_hold_back_the_others(self):
        job = self.claim(self.buildbox)["job"]
        for number, broken in enumerate(({"summary": "cut \ud800"}, {"kind": "worker.\ud800"}, {"id": "e\ud800"}, {"job_id": "jb_\ud800"})):
            with self.subTest(broken):
                good = {"id": "good-%d" % number, "ts": 1.0, "job_id": job["id"], "kind": "worker.note", "summary": "fine", "detail": {}}
                status, data = self.request("POST", "/v1/events", self.buildbox, {"events": [dict(good, **dict({"id": "bad-%d" % number}, **broken)), good]})
                self.assertEqual((status, [one["status"] for one in data["results"]]), (200, ["rejected", "accepted"]))

    def test_half_a_character_in_a_field_is_refused_by_its_name(self):
        for field in ("title", "prompt"):
            status, data = self.request("POST", "/v1/jobs", self.sender, dict({"title": "T", "prompt": "P", "repo": REPO}, **{field: "cut \ud800"}))
            self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"))
            self.assertIn(field, data["error"]["message"])

    def test_worker_cannot_append_events_for_a_job_it_never_claimed(self):
        self.claim(self.buildbox)
        event = {"id": "e1", "ts": 1.0, "job_id": self.job["id"], "kind": "worker.pushed", "summary": "x"}
        status, data = self.request("POST", "/v1/events", self.desk, {"events": [event]})
        self.assertEqual(data["results"][0]["status"], "rejected")
        status, data = self.request("POST", "/v1/events", self.buildbox, {"events": [event]})
        self.assertEqual(data["results"][0]["status"], "accepted")

    def test_a_full_batch_of_individually_valid_events_is_not_too_large(self):
        self.claim(self.buildbox)
        limits = self.fixture.config["limits"]
        events = [{"id": "big-{}".format(i), "ts": 1.0, "job_id": self.job["id"], "kind": "session.Stop",
                   "summary": "s" * limits["event_summary_max"], "detail": {"text": "d" * 2048}}
                  for i in range(limits["events_per_request_max"])]
        status, data = self.request("POST", "/v1/events", self.buildbox, {"events": events})
        self.assertEqual(status, 200, data)
        self.assertEqual({r["status"] for r in data["results"]}, {"accepted"})

    def test_worker_event_actor_and_machine_come_from_the_key(self):
        self.claim(self.buildbox)
        event = {"id": "e1", "ts": 1.0, "job_id": self.job["id"], "kind": "session.Stop", "summary": "stopped",
                 "actor": "ui-approver", "actor_role": "approver", "machine": "desk"}
        self.request("POST", "/v1/events", self.buildbox, {"events": [event]})
        stored = [e for e in self.fixture.events() if e["id"] == "e1"][0]
        self.assertEqual((stored["actor"], stored["actor_role"], stored["machine"]), ("worker-buildbox", "worker", "buildbox"))


class RoutingAndLeaseTests(ServerTestCase):
    def test_held_job_cannot_be_claimed_until_released(self):
        self.heartbeat(self.buildbox)
        job = self.add_job()
        self.assertIsNone(self.claim(self.buildbox)["job"])
        self.request("POST", "/v1/jobs/{}/release".format(job["id"]), self.approver, {})
        self.assertEqual(self.claim(self.buildbox)["job"]["id"], job["id"])

    def test_only_a_machine_holding_the_repo_claims(self):
        self.heartbeat(self.buildbox, [OTHER_REPO])
        self.heartbeat(self.desk, [REPO])
        job = self.add_released_job()
        self.assertIsNone(self.claim(self.buildbox)["job"])
        self.assertEqual(self.claim(self.desk)["job"]["id"], job["id"])

    def test_pin_machine_and_preference_are_honoured(self):
        self.heartbeat(self.buildbox)
        self.heartbeat(self.desk)
        unpinned = self.add_released_job()
        pinned = self.add_released_job(pin_machine="desk")
        self.assertEqual(self.claim(self.desk)["job"]["id"], pinned["id"])
        self.assertEqual(self.claim(self.buildbox)["job"]["id"], unpinned["id"])

    def test_desk_gets_the_job_when_the_buildbox_is_offline(self):
        self.heartbeat(self.buildbox)
        self.fixture.clock.advance(31)
        self.heartbeat(self.desk)
        job = self.add_released_job()
        self.assertEqual(self.claim(self.desk)["job"]["id"], job["id"])

    def test_one_job_at_a_time_per_machine(self):
        self.heartbeat(self.buildbox)
        self.add_released_job()
        self.add_released_job()
        self.assertIsNotNone(self.claim(self.buildbox)["job"])
        self.assertIsNone(self.claim(self.buildbox)["job"])

    def test_claimed_lease_expiry_returns_to_queued_and_running_expiry_stalls(self):
        self.heartbeat(self.buildbox)
        first = self.add_released_job()
        self.claim(self.buildbox)
        self.fixture.clock.advance(61)
        status, data = self.request("GET", "/v1/jobs/{}".format(first["id"]), self.reader)
        self.assertEqual(data["job"]["status"], "queued")
        self.assertIn("job.lease_expired", self.kinds(first["id"]))
        self.heartbeat(self.buildbox)
        job = self.claim(self.buildbox)["job"]
        self.start(self.buildbox, job)
        self.fixture.clock.advance(61)
        data = self.request("GET", "/v1/jobs?status=running", self.reader)[1]
        self.assertEqual([(j["id"], j["stalled"], j["machine"]) for j in data["jobs"]], [(first["id"], True, "buildbox")])

    def test_cancel_during_a_run_makes_renew_409(self):
        self.heartbeat(self.buildbox)
        job = self.add_released_job()
        self.claim(self.buildbox)
        self.request("POST", "/v1/jobs/{}/cancel".format(job["id"]), self.approver, {"note": "stop"})
        status, data = self.request("POST", "/v1/jobs/{}/renew".format(job["id"]), self.buildbox, {})
        self.assertEqual(status, 409)

    def test_jobs_list_filters_by_status_and_machine(self):
        self.heartbeat(self.buildbox)
        held = self.add_job()
        queued = self.add_released_job()
        data = self.request("GET", "/v1/jobs?status=held,queued", self.reader)[1]
        self.assertEqual([j["id"] for j in data["jobs"]], [queued["id"], held["id"]])
        self.claim(self.buildbox)
        data = self.request("GET", "/v1/jobs?machine=buildbox", self.reader)[1]
        self.assertEqual([j["id"] for j in data["jobs"]], [queued["id"]])
        self.assertEqual(self.request("GET", "/v1/jobs?status=bogus", self.reader)[0], 400)


class HappyPathTests(ServerTestCase):
    def test_add_release_run_send_back_resume_and_approve(self):
        self.heartbeat(self.buildbox)
        self.heartbeat(self.desk)
        job = self.add_released_job()
        job_path = "/v1/jobs/{}".format(job["id"])

        claimed = self.claim(self.buildbox)
        self.assertFalse(claimed["resume"])
        branch = claimed["job"]["branch"]
        self.assertEqual(branch, "lightkeeper/{}-1".format(job["id"]))
        self.assertEqual(self.start(self.buildbox, claimed["job"])[0], 200)
        status, stored = self.request("PUT", job_path + "/transcript?session_id={}&round=0".format(SESSION_A),
                                      self.buildbox, b'{"type":"user"}\n')
        self.assertEqual(status, 200, stored)
        ready = {"outcome": "ready", "head_sha": SHA_1, "cost_usd": 0.1}
        status, data = self.request("POST", job_path + "/report", self.buildbox, ready)
        self.assertEqual((status, data["error"]["code"]), (409, "no_result"))
        status, data = self.request("PUT", job_path + "/result", self.buildbox, result_of(claimed["job"], SHA_1))
        self.assertEqual((status, data["stored"]["head_sha"]), (200, SHA_1))
        status, data = self.request("POST", job_path + "/report", self.buildbox, ready)
        self.assertEqual((status, data["job"]["status"], data["job"]["pr_url"]), (200, "in_review", None))
        self.assertEqual(self.request("GET", job_path + "/result", self.reader)[1]["result"]["diff"], "+new line\n")

        status, data = self.request("POST", job_path + "/accept", self.buildbox, {"head_sha": SHA_1, "how": "branch"})
        self.assertEqual(status, 403)  # a worker cannot accept its own work

        status, data = self.request("POST", job_path + "/send_back", self.approver, {"note": "Add a test"})
        self.assertEqual((status, data["job"]["status"], data["job"]["round"]), (200, "changes_requested", 1))

        self.assertIsNone(self.claim(self.desk)["job"])  # same machine only
        resumed = self.claim(self.buildbox)
        self.assertTrue(resumed["resume"])
        self.assertEqual(resumed["feedback"], "Add a test")
        status, data = self.start(self.buildbox, resumed["job"], session_id=SESSION_B)
        self.assertEqual((status, data["error"]["code"]), (409, "session_mismatch"))
        self.assertEqual(self.start(self.buildbox, resumed["job"], session_id=SESSION_A)[0], 200)
        self.request("PUT", job_path + "/result", self.buildbox, result_of(resumed["job"], SHA_2))
        status, data = self.request("POST", job_path + "/report", self.buildbox, {"outcome": "ready", "head_sha": SHA_2})
        self.assertEqual((status, data["job"]["head_sha"]), (200, SHA_2))

        self.assertEqual(self.accept_and_deliver(self.buildbox, job["id"])["status"], "pr_open")
        status, data = self.request("POST", job_path + "/merge", self.approver, {"head_sha": SHA_2})
        self.assertEqual((status, data["job"]["status"]), (200, "merged"))
        self.assertEqual(self.fixture.host.calls_named("merge"), [("merge", self.pr_url(), SHA_2, "squash", True)])
        self.assertEqual(self.kinds(job["id"]), [
            "job.enqueued", "job.released", "job.claimed", "run.started", "transcript.stored", "run.result_stored", "run.ready",
            "access.refused", "job.sent_back", "job.claimed", "run.resumed", "run.result_stored", "run.ready", "job.accepted",
            "job.delivery_started", "job.delivered", "job.approved", "job.merged",
        ])


class PullRequestGateTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat(self.buildbox)
        self.job = self.add_released_job()
        self.path = "/v1/jobs/{}".format(self.job["id"])

    def open_pull_request(self):
        self.run_to_review(self.buildbox, self.job["id"])
        self.accept_and_deliver(self.buildbox, self.job["id"])

    def test_a_delivery_with_a_pr_in_another_repo_is_refused(self):
        self.run_to_review(self.buildbox, self.job["id"])
        self.fixture.accept(self.job["id"])
        self.request("POST", "/v1/deliveries", self.buildbox, {})
        status, data = self.request("POST", self.path + "/delivery/report", self.buildbox, {
            "outcome": "delivered", "pr_url": self.pr_url(repo=OTHER_REPO), "head_sha": SHA_1, "where": REPO, "base_branch": "main"})
        self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"))

    def test_merge_with_a_stale_head_sha_is_409(self):
        self.open_pull_request()
        status, data = self.request("POST", self.path + "/merge", self.approver, {"head_sha": SHA_2})
        self.assertEqual((status, data["error"]["code"]), (409, "stale_head_sha"))
        self.assertEqual(self.fixture.host.calls_named("merge"), [])

    def test_merge_failure_is_502_and_leaves_the_pull_request_open(self):
        self.open_pull_request()
        self.fixture.host.fail_merge_with = "not mergeable"
        status, data = self.request("POST", self.path + "/merge", self.approver, {"head_sha": SHA_1})
        self.assertEqual((status, data["error"]["code"], data["job"]["status"]), (502, "merge_failed", "pr_open"))
        self.assertEqual(self.kinds(self.job["id"])[-1], "job.merge_failed")

    def test_reject_closes_the_pull_request(self):
        self.open_pull_request()
        status, data = self.request("POST", self.path + "/reject", self.approver, {"note": "no"})
        self.assertEqual((status, data["job"]["status"]), (200, "rejected"))
        self.assertEqual(len(self.fixture.host.calls_named("close")), 1)

    def test_requeue_starts_a_new_attempt(self):
        self.open_pull_request()
        self.request("POST", self.path + "/reject", self.approver, {})
        status, data = self.request("POST", self.path + "/requeue", self.approver, {})
        self.assertEqual((status, data["job"]["status"], data["job"]["attempt"]), (200, "queued", 2))


class ValidationOverHttpTests(ServerTestCase):
    def test_option_like_values_are_rejected_at_the_api(self):
        for fields in [{"repo": "-o/x"}, {"base_branch": "-D"}, {"base_branch": "--force"}, {"pin_machine": "-x"}]:
            body = {"title": "t", "prompt": "p", "repo": REPO}
            body.update(fields)
            with self.subTest(fields=fields):
                status, data = self.request("POST", "/v1/jobs", self.sender, body)
                self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"))

    def test_error_bodies_have_code_and_message(self):
        status, data = self.request("POST", "/v1/jobs", self.sender, {"title": "t"})
        self.assertEqual(status, 400)
        self.assertEqual(set(data["error"]), {"code", "message"})
        self.assertTrue(data["error"]["message"])

    def test_body_that_is_not_a_json_object_is_400(self):
        for payload in [b"not json", b"[1,2]", b'"x"']:
            status, data = self.request("POST", "/v1/jobs", self.sender, payload)
            self.assertEqual((status, data["error"]["code"]), (400, "bad_json"))

    def test_body_over_the_limit_is_413(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.putrequest("POST", "/v1/jobs")
            connection.putheader("Authorization", "Bearer " + self.sender)
            connection.putheader("Content-Length", str(10 ** 9))
            connection.endheaders()
            response = connection.getresponse()
            self.assertEqual(response.status, 413)
            self.assertEqual(json.loads(response.read())["error"]["code"], "body_too_large")
        finally:
            connection.close()

    def send_headers_only(self, method, path, token, length):
        """Declare a body of `length` bytes and send none of it; return the status, or None if
        the server waited for the body instead of answering."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            connection.putrequest(method, path)
            if token is not None:
                connection.putheader("Authorization", "Bearer " + token)
            connection.putheader("Content-Length", str(length))
            connection.endheaders()
            try:
                return connection.getresponse().status
            except socket.timeout:
                return None
        finally:
            connection.close()

    def test_no_key_is_401_before_the_body_is_read(self):
        status = self.send_headers_only("PUT", "/v1/jobs/jb_0123456789ab/transcript?session_id={}&round=0"
                                        .format(SESSION_A), None, 10 ** 7)
        self.assertEqual(status, 401)

    def test_the_transcript_limit_is_only_for_a_worker_on_the_transcript_route(self):
        large = self.fixture.config["max_body_bytes"] + 1
        path = "/v1/jobs/jb_0123456789ab/transcript?session_id={}&round=0".format(SESSION_A)
        self.assertEqual(self.send_headers_only("PUT", path, self.reader, large), 403)
        self.assertEqual(self.send_headers_only("PUT", "/v1/nothing/transcript", self.buildbox, large), 404)
        self.assertEqual(self.send_headers_only("POST", "/v1/claims", self.buildbox, large), 413)

    def test_unknown_route_is_404_and_unknown_job_is_404(self):
        self.assertEqual(self.request("GET", "/v1/nothing", self.reader)[0], 404)
        self.assertEqual(self.request("GET", "/v1/jobs/jb_000000000000", self.reader)[0], 404)
        self.assertEqual(self.request("GET", "/v1/jobs/not-a-job", self.reader)[0], 404)

    def test_wrong_method_is_405(self):
        self.assertEqual(self.request("DELETE", "/v1/jobs", self.reader)[0], 405)


class TranscriptHttpTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat(self.buildbox)
        self.job = self.add_released_job()
        claimed = self.claim(self.buildbox)["job"]
        self.start(self.buildbox, claimed)
        self.path = "/v1/jobs/{}".format(self.job["id"])

    def put(self, data, session_id=SESSION_A, round_text="0"):
        return self.request("PUT", self.path + "/transcript?session_id={}&round={}".format(session_id, round_text),
                            self.buildbox, data)

    def test_store_reupload_conflict_list_and_fetch(self):
        status, data = self.put(b"line 1\n")
        self.assertEqual((status, data["stored"]["attempt"], data["stored"]["round"], data["stored"]["bytes"]),
                         (200, 1, 0, 7))
        self.assertEqual(self.put(b"line 1\n")[0], 200)
        status, data = self.put(b"line 2\n")
        self.assertEqual((status, data["error"]["code"]), (409, "transcript_conflict"))
        listed = self.request("GET", self.path + "/transcripts", self.reader)[1]["transcripts"]
        self.assertEqual([(t["attempt"], t["round"], t["session_id"], t["bytes"]) for t in listed],
                         [(1, 0, SESSION_A, 7)])
        self.assertEqual(self.request("GET", self.path + "/transcript", self.reader, raw=True), (200, b"line 1\n"))
        self.assertEqual(self.request("GET", self.path + "/transcript?attempt=1&round=0", self.reader, raw=True),
                         (200, b"line 1\n"))
        self.assertEqual(self.request("GET", self.path + "/transcript?attempt=2", self.reader)[0], 404)

    def test_path_traversal_attempts_are_refused_before_the_filesystem(self):
        for path in ["/v1/jobs/..%2F..%2Fetc/transcript", "/v1/jobs/../transcript", "/v1/jobs/jb_../transcript",
                     "/v1/jobs/jb_0123456789ab%2F..%2F../transcript", "/v1/jobs/%2e%2e/transcripts"]:
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path, self.reader)[0], 404)
        self.assertEqual(self.request("GET", self.path + "/transcript?attempt=../1", self.reader)[0], 400)
        self.assertEqual(self.request("GET", self.path + "/transcript?round=-1", self.reader)[0], 400)
        self.assertEqual(self.put(b"x", round_text="../../0")[0], 400)
        self.assertEqual(self.put(b"x", session_id="../../etc")[0], 400)
        status, data = self.request("PUT", "/v1/jobs/..%2Fjb_x/transcript?session_id={}&round=0".format(SESSION_A),
                                    self.buildbox, b"x")
        self.assertEqual(status, 404)
        transcripts_root = os.path.join(self.fixture.state_dir, "transcripts")
        self.assertEqual(os.listdir(transcripts_root), [])

    def test_transcript_over_the_limit_is_413(self):
        self.server.app.config["transcript_max_bytes"] = 4
        self.assertEqual(self.put(b"12345")[0], 413)


class EventReadHttpTests(ServerTestCase):
    def test_events_support_after_job_and_limit(self):
        first = self.add_job()
        second = self.add_job()
        data = self.request("GET", "/v1/events", self.reader)[1]
        seqs = [e["seq"] for e in data["events"]]
        self.assertEqual(data["last_seq"], seqs[-1])
        after = self.request("GET", "/v1/events?after={}".format(seqs[-2]), self.reader)[1]
        self.assertEqual([e["seq"] for e in after["events"]], seqs[-1:])
        by_job = self.request("GET", "/v1/events?job={}".format(first["id"]), self.reader)[1]
        self.assertEqual({e["job_id"] for e in by_job["events"]}, {first["id"]})
        limited = self.request("GET", "/v1/events?limit=1", self.reader)[1]
        self.assertEqual(len(limited["events"]), 1)
        self.assertEqual(self.request("GET", "/v1/events?after=x", self.reader)[0], 400)
        self.assertEqual(self.request("GET", "/v1/events?job=../x", self.reader)[0], 400)
        self.assertNotEqual(second["id"], first["id"])


class StreamHelpers:
    def open_stream(self, path, token, headers=None):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        lines = ["GET {} HTTP/1.1".format(path), "Host: 127.0.0.1", "Authorization: Bearer " + token]
        for name, value in (headers or {}).items():
            lines.append("{}: {}".format(name, value))
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        return sock

    def read_until(self, sock, needle: bytes, timeout=5.0) -> bytes:
        deadline = time.time() + timeout
        buffer = b""
        while needle not in buffer and time.time() < deadline:
            sock.settimeout(max(0.05, deadline - time.time()))
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                break
            if not chunk:
                break
            buffer += chunk
        return buffer


class EventStreamTests(StreamHelpers, ServerTestCase):

    def test_stream_sends_existing_and_new_events_with_ids(self):
        job = self.add_job()
        sock = self.open_stream("/v1/events/stream?job={}".format(job["id"]), self.reader)
        try:
            received = self.read_until(sock, b"job.enqueued")
            self.assertIn(b"text/event-stream", received)
            self.assertIn(b"id: ", received)
            self.request("POST", "/v1/jobs/{}/release".format(job["id"]), self.approver, {})
            received = self.read_until(sock, b"job.released")
            self.assertIn(b"job.released", received)
        finally:
            sock.close()

    def test_stream_honours_last_event_id(self):
        self.add_job()
        with self.fixture.jobs.store.reading() as connection:
            last, = connection.execute("SELECT MAX(seq) FROM events").fetchone()
        second = self.add_job()
        sock = self.open_stream("/v1/events/stream", self.reader, {"Last-Event-ID": str(last)})
        try:
            received = self.read_until(sock, second["id"].encode())
            self.assertIn(second["id"].encode(), received)
            self.assertNotIn("id: {}\n".format(last).encode(), received)
        finally:
            sock.close()

    def test_stream_thread_stops_after_the_client_disconnects(self):
        before = threading.active_count()
        sock = self.open_stream("/v1/events/stream", self.reader)
        self.read_until(sock, b"text/event-stream")
        self.assertGreater(threading.active_count(), before)
        sock.close()
        deadline = time.time() + 5
        while threading.active_count() > before and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(threading.active_count(), before)

    def test_open_stream_does_not_block_shutdown_or_other_writes(self):
        sock = self.open_stream("/v1/events/stream", self.reader)
        try:
            self.read_until(sock, b"text/event-stream")
            started = time.time()
            self.add_job()  # a write while the stream is open must not wait on it
            self.assertLess(time.time() - started, 2)
            started = time.time()
            self.server.stop()
            self.thread.join(timeout=5)
            self.assertFalse(self.thread.is_alive())
            self.assertLess(time.time() - started, 5)
        finally:
            sock.close()

    def test_stream_with_a_bad_query_is_400_and_logged_once_as_400(self):
        self.assertEqual(self.request("GET", "/v1/events/stream?after=x", self.reader)[0], 400)
        stream_lines = [line for line in self.log.getvalue().splitlines() if "/v1/events/stream" in line]
        self.assertEqual(len(stream_lines), 1)
        self.assertIn(" 400 ", stream_lines[0])

    def test_stream_requires_a_key(self):
        self.assertEqual(self.request("GET", "/v1/events/stream")[0], 401)


def refuse_constant(name):
    raise ValueError("not strict JSON: " + name)


def strict_json(data: bytes):
    """Parse the way a browser's JSON.parse does: NaN and Infinity are not JSON."""
    return json.loads(data, parse_constant=refuse_constant)


class NonFiniteNumberTests(ServerTestCase):
    """One worker event with NaN or Infinity must never make the trace unreadable to the UI."""

    def setUp(self):
        super().setUp()
        self.heartbeat(self.buildbox)
        self.job = self.add_released_job()
        self.claim(self.buildbox)

    def post_text(self, path, token, text):
        return self.request("POST", path, token, text.encode(), headers={"Content-Type": "application/json"})

    def event_text(self, event_id, detail_value="1", ts="1"):
        return ('{{"id":"{}","ts":{},"job_id":"{}","kind":"worker.note","summary":"x","detail":{{"x":{}}}}}'
                .format(event_id, ts, self.job["id"], detail_value))

    def test_worker_events_with_non_finite_numbers_are_rejected_one_by_one(self):
        literals = ["NaN", "Infinity", "-Infinity", "1e400", "-1e999", "1" * 100]
        events = [self.event_text("ev-nf-{}".format(i), value) for i, value in enumerate(literals)]
        events.append(self.event_text("ev-nf-ts", ts="NaN"))
        events.append(self.event_text("ev-good"))
        status, data = self.post_text("/v1/events", self.buildbox, '{{"events":[{}]}}'.format(",".join(events)))
        self.assertEqual(status, 200, data)
        # Rejected per event, so one bad event cannot wedge a worker's outbox behind it.
        self.assertEqual([r["status"] for r in data["results"]], ["rejected"] * (len(literals) + 1) + ["accepted"])
        status, body = self.request("GET", "/v1/events?after=0", self.reader, raw=True)
        self.assertEqual(status, 200)
        ids = [e["id"] for e in strict_json(body)["events"]]
        self.assertIn("ev-good", ids)
        self.assertFalse([i for i in ids if i.startswith("ev-nf")])

    def test_other_calls_with_non_finite_numbers_are_bad_json(self):
        for value in ["NaN", "Infinity", "1e400", "9" * 100]:
            with self.subTest(value=value):
                text = '{{"title":"t","prompt":"p","repo":"{}","extra":{}}}'.format(REPO, value)
                status, data = self.post_text("/v1/jobs", self.sender, text)
                self.assertEqual((status, data["error"]["code"]), (400, "bad_json"))

    def test_an_event_stored_before_this_check_is_served_as_valid_json(self):
        with self.fixture.store.transaction() as connection:
            connection.execute(
                "INSERT INTO events (id, ts, received_at, job_id, actor, actor_role, machine, attempt, round, kind,"
                " summary, detail) VALUES ('ev-legacy', 1, 1, ?, 'worker-buildbox', 'worker', 'buildbox', 1, 0, 'worker.note',"
                " 'x', '{\"x\": NaN, \"y\": Infinity}')", (self.job["id"],))
        status, body = self.request("GET", "/v1/events?after=0", self.reader, raw=True)
        self.assertEqual(status, 200)
        legacy = [e for e in strict_json(body)["events"] if e["id"] == "ev-legacy"][0]
        self.assertEqual(legacy["detail"], {"x": "NaN", "y": "Infinity"})


class SlowClientTests(ServerTestCase):
    """A local process with no key must not be able to hold a connection open forever."""

    config_overrides = {"request_timeout_seconds": 0.5}

    def closed_by_server_within(self, sock, seconds) -> bool:
        deadline = time.time() + seconds
        while time.time() < deadline:
            sock.settimeout(max(0.05, deadline - time.time()))
            try:
                if not sock.recv(4096):
                    return True
            except socket.timeout:
                return False
            except ConnectionResetError:
                return True
        return False

    def test_a_half_sent_request_line_is_dropped_after_the_timeout(self):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            sock.sendall(b"GET /v1/jobs HTTP/1.0\r\n")
            self.assertTrue(self.closed_by_server_within(sock, 3))
        finally:
            sock.close()

    def test_an_announced_body_that_never_comes_is_dropped_after_the_timeout(self):
        for token in [None, self.sender]:
            with self.subTest(with_key=token is not None):
                sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
                try:
                    lines = ["POST /v1/jobs HTTP/1.0", "Content-Length: 1000"]
                    if token:
                        lines.append("Authorization: Bearer " + token)
                    sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
                    self.assertTrue(self.closed_by_server_within(sock, 3))
                finally:
                    sock.close()
        self.assertNotIn("Traceback", self.log.getvalue())


class ConnectionLimitTests(ServerTestCase):
    config_overrides = {"max_connections": 2, "request_timeout_seconds": 10}

    def healthz_status(self):
        try:
            return self.request("GET", "/healthz")[0]
        except (ConnectionError, http.client.HTTPException, socket.timeout):
            return None  # turned away before the answer could be read

    def test_connections_over_the_cap_are_turned_away_and_the_service_recovers(self):
        idle = []
        try:
            for _ in range(2):
                sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
                sock.sendall(b"GET /v1/jobs HTTP/1.0\r\n")
                idle.append(sock)
            time.sleep(0.2)
            self.assertIn(self.healthz_status(), (503, None))
        finally:
            for sock in idle:
                sock.close()
        deadline = time.time() + 5
        while self.healthz_status() != 200 and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(self.healthz_status(), 200)


class StreamLimitTests(StreamHelpers, ServerTestCase):
    config_overrides = {"max_event_streams_per_key": 1, "sse_poll_seconds": 5}

    def test_the_stream_sends_its_headers_at_once_before_any_event(self):
        started = time.time()
        sock = self.open_stream("/v1/events/stream?job=jb_000000000000", self.reader)
        try:
            received = self.read_until(sock, b"\r\n\r\n", timeout=3)
            self.assertTrue(received.startswith(b"HTTP/1.0 200"), received)
            self.assertIn(b"text/event-stream", received)
            self.assertLess(time.time() - started, 1.0)
        finally:
            sock.close()

    def test_a_key_over_its_stream_cap_gets_503_and_others_still_stream(self):
        first = self.open_stream("/v1/events/stream", self.reader)
        try:
            self.assertIn(b"text/event-stream", self.read_until(first, b"text/event-stream"))
            status, data = self.request("GET", "/v1/events/stream", self.reader)
            self.assertEqual((status, data["error"]["code"]), (503, "too_many_streams"))
            other = self.open_stream("/v1/events/stream", self.approver)
            try:
                self.assertIn(b"text/event-stream", self.read_until(other, b"text/event-stream"))
            finally:
                other.close()
        finally:
            first.close()
        deadline = time.time() + 8
        reopened = b""
        while b"text/event-stream" not in reopened and time.time() < deadline:
            sock = self.open_stream("/v1/events/stream", self.reader)
            try:
                reopened = self.read_until(sock, b"text/event-stream", timeout=1)
            finally:
                sock.close()
            time.sleep(0.1)
        self.assertIn(b"text/event-stream", reopened)


class SecretHandlingTests(ServerTestCase):
    def test_keys_never_reach_the_database_files_or_the_log(self):
        self.heartbeat(self.buildbox)
        job = self.add_released_job()
        self.run_to_review(self.buildbox, job["id"])
        self.request("POST", "/v1/jobs/{}/accept".format(job["id"]), self.sender, {})  # 403
        self.request("GET", "/v1/jobs", "lk_" + "f" * 64)  # 401
        self.accept_and_deliver(self.buildbox, job["id"])
        database_bytes = b""
        for name in os.listdir(self.fixture.state_dir):
            path = os.path.join(self.fixture.state_dir, name)
            if os.path.isfile(path):
                with open(path, "rb") as handle:
                    database_bytes += handle.read()
        log = self.log.getvalue()
        self.assertTrue(log)
        for token in self.all_keys:
            self.assertNotIn(token.encode(), database_bytes)
            self.assertNotIn(token[3:].encode(), database_bytes)
            self.assertNotIn(token, log)
            self.assertNotIn(token[3:], log)
        self.assertNotIn("Authorization", log)
        self.assertNotIn("Bearer", log)


if __name__ == "__main__":
    unittest.main()
