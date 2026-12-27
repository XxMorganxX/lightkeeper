"""What the worker does with a failure that need not end the run (SPEC, When something fails)."""
import os
import unittest
from unittest import mock

from tests.worker.test_loop import JOB, LoopTestCase
from worker.pull_requests import PullRequestError
from worker.service_client import ServiceError, ServiceUnreachable

OTHER = "jb_00000000000f"


class FailureTests(LoopTestCase):
    def setUp(self):
        super().setUp()
        self.scenario(commit=True)

    def build(self, **overrides):
        super().build(**dict({"network_retry_seconds": [0, 0], "report_retry_seconds": 0}, **overrides))

    def test_a_fresh_attempt_is_told_what_the_service_says_of_the_last_one(self):
        self.build()
        self.queue_job(recovery={"retry": 1, "guidance": "The last attempt ran out of time."})
        self.worker.run_once()
        prompt = self.folder().turn_path(0, "prompt").read_text()
        self.assertIn("## An earlier attempt", prompt)
        self.assertIn("The last attempt ran out of time.", prompt)

    def test_a_folder_that_cannot_be_removed_does_not_stop_the_next_job(self):
        self.build()
        self.queue_job()
        self.worker.run_once()
        self.service.jobs[JOB]["status"] = "merged"
        self.queue_job(id=OTHER, branch="lightkeeper/%s-1" % OTHER)
        with mock.patch.object(self.worker.git, "remove_worktree", side_effect=PermissionError("read-only folder")):
            self.assertTrue(self.worker.run_once())
        self.assertEqual(self.service.jobs[OTHER]["status"], "in_review")
        self.assertIn("read-only folder", str(self.service.events_of("worker.error")))

    def test_an_answer_lost_after_the_service_started_the_job_does_not_strand_it(self):
        self.build()
        self.queue_job()
        real, lost = self.service.start, []

        def start(*given):
            answer = real(*given)
            if not lost:
                lost.append(1)
                raise ServiceUnreachable("connection reset")
            return answer
        self.service.start = start
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready")

    def test_a_pull_request_github_did_not_answer_for_is_asked_for_again(self):
        self.build()
        self.queue_job()
        real, tries = self.prs.create, []

        def create(*given, **named):
            tries.append(1)
            if len(tries) == 1:
                raise PullRequestError("could not run gh: error connecting to api.github.com")
            return real(*given, **named)
        self.prs.create = create
        self.worker.run_once()
        self.deliver()
        self.assertEqual((len(tries), len(self.prs.created)), (2, 1))

    def test_a_refused_report_still_tells_the_service_that_the_run_is_over(self):
        self.build()
        self.queue_job()
        real, bodies = self.service.report, []

        def report(job_id, body):
            bodies.append(body)
            if len(bodies) == 1:
                raise ServiceError(400, "invalid_field", "note is too long")
            return real(job_id, body)
        self.service.report = report
        self.worker.run_once()
        self.assertEqual([body["outcome"] for body in bodies], ["ready", "failed"])
        self.assertIn("note is too long", bodies[1]["note"])
        self.assertEqual(os.listdir(os.path.join(self.worker.state_dir, "pending-reports")), [])


if __name__ == "__main__":
    unittest.main()
