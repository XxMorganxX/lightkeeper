"""Things broken on purpose, with the real service and a real worker over HTTP (SPEC, When something fails). After each,
the work is done after all, or Needs attention says what happened. Nothing is left `running` with no one on it."""
from __future__ import annotations

import unittest

from tests.queue_service.test_api import ServerTestCase
from tests.worker.test_loop import LoopTestCase as _LoopTestCase
from worker.pull_requests import PullRequestError
from worker.service_client import HttpServiceClient


class BrokenOnPurpose(_LoopTestCase):
    def setUp(self):
        super().setUp()
        self.api = ServerTestCase("request")
        self.api.setUp()
        self.addCleanup(self.api.tearDown)
        self.jobs = self.api.fixture.jobs
        self.jobs.config["recovery"]["wait_seconds"] = 0
        self.service = HttpServiceClient("http://127.0.0.1:%d" % self.api.port, self.api.buildbox, 10)
        self.new_worker()
        self.job = self.api.add_released_job(repo="octo/demo")

    def new_worker(self):
        self.build(network_retry_seconds=[0, 0], service_wait_seconds=[0, 0], report_retry_seconds=0)

    def state(self):
        job = self.jobs.get_job(self.job["id"])
        return job["status"], job["attempt"]

    def attention(self):
        status, body = self.api.request("GET", "/v1/attention", self.api.reader)
        self.assertEqual(status, 200)
        return body["items"]

    def test_a_worker_killed_in_the_middle_costs_nothing(self):
        self.service.heartbeat(["octo/demo"])
        claimed = self.service.claim()["job"]
        self.service.start(claimed["id"], "123e4567-e89b-12d3-a456-426614174000", claimed["branch"])
        self.new_worker()  # the one that had it is gone
        self.worker.run_once()
        if self.state()[0] == "queued":
            self.worker.run_once()
        self.assertEqual(self.state(), ("in_review", 2))
        self.assertEqual(self.attention(), [])

    def test_a_turn_the_plan_refused_runs_again(self):
        self.scenario(exit_code=1, is_error=True, api_error_status=429)
        self.worker.run_once()
        self.assertEqual(self.state(), ("queued", 2))
        self.assertEqual(self.jobs.read_run_outcomes()["outcomes"][0]["failure_mode"], "usage_limit")
        self.scenario(commit=True)
        self.new_worker()
        self.worker.run_once()
        self.assertEqual(self.state(), ("in_review", 2))

    def test_a_run_that_keeps_crashing_ends_on_the_list_and_one_press_starts_it_over(self):
        self.scenario(exit_code=1, is_error=True)
        self.worker.run_once()
        self.worker.run_once()
        self.assertEqual(self.state(), ("failed", 2))
        item, = self.attention()
        self.assertEqual((item["kind"], item["action"]), ("run_failed", "requeue"))
        self.assertIn("tried again by itself (1)", item["what"])
        self.scenario(commit=True)
        status, _ = self.api.request("POST", "/v1/jobs/%s/requeue" % item["job"], self.api.approver, {})
        self.assertEqual((status, self.attention()), (200, []))
        self.worker.run_once()
        self.assertEqual(self.state(), ("in_review", 3))

    def accept(self):
        path, job = "/v1/jobs/%s" % self.job["id"], self.jobs.get_job(self.job["id"])
        status, answer = self.api.request("POST", path + "/accept", self.api.approver, {"head_sha": job["head_sha"], "how": "pull_request"})
        self.assertEqual(status, 200, answer)
        self.assertTrue(self.worker.deliveries.run_one())

    def test_accepted_work_whose_pull_request_is_refused_is_kept_and_never_run_twice(self):
        real = self.prs.create

        def refused(*_, **__):
            raise PullRequestError("gh pr create failed (1): Resource not accessible by integration")
        self.prs.create = refused
        self.worker.run_once()
        self.accept()
        self.assertEqual(self.state(), ("in_review", 1))
        item, = self.attention()
        self.assertEqual((item["kind"], item["actions"]), ("delivery_failed", ["open"]))
        self.assertIn("could not be opened", item["what"])
        self.assertIn("Resource not accessible", item["why"])
        self.prs.create = real
        self.accept()
        self.assertEqual((self.state(), self.attention()), (("pr_open", 1), []))

    def test_a_machine_that_cannot_work_says_why_and_the_job_waits(self):
        self.worker.room.problem = lambda: ("disk", "Only 2 GB of disk is free.")
        self.assertFalse(self.worker.run_once())
        self.assertEqual(self.state(), ("queued", 1))
        item, = self.attention()
        self.assertEqual((item["what"], item["why"]), ("buildbox is taking no new work.", "Only 2 GB of disk is free."))
        self.new_worker()
        self.worker.run_once()
        self.assertEqual((self.state(), self.attention()), (("in_review", 1), []))


if __name__ == "__main__":
    unittest.main()
