"""Merge says what is not right, and merges then only with a reason (SPEC, Results and delivery)."""
from __future__ import annotations

import json
import unittest

from queue_service import fixes
from queue_service.errors import ServiceError
from tests.queue_service.support import REPO, SHA_1, SHA_2, SESSION_A, ServiceFixture

PR = "https://github.com/octo/demo/pull/7"
DONE = {"status": "done", "summary": "Fixed.", "blockers": [], "follow_ups": []}
REASON = "The check is broken on main too."


class ConcernCase(unittest.TestCase):
    config_overrides: dict = {}

    def setUp(self):
        self.fx = ServiceFixture(self.config_overrides)
        self.addCleanup(self.fx.cleanup)
        self.jobs, self.host = self.fx.jobs, self.fx.host
        self.jobs.sleep = lambda seconds: None
        self.fx.heartbeat()

    def reviewed(self, run=None):
        job = self.fx.add_released_job()
        claimed = self.jobs.claim(self.fx.buildbox)["job"]
        self.jobs.start(self.fx.buildbox, job["id"], {"session_id": SESSION_A, "branch": claimed["branch"]})
        self.fx.hand_in(self.fx.buildbox, job["id"], SHA_1, run=run)
        return job["id"]

    def pull_request(self, run=None):
        job_id = self.reviewed(run)
        self.fx.accept_and_deliver(self.fx.buildbox, job_id)
        return job_id

    def concerns(self, job_id):
        return self.jobs.merge_concerns(job_id)["concerns"]

    def anyway(self, job_id, reason=REASON):
        return {"reason": reason, "seen": [one["key"] for one in self.concerns(job_id)]}

    def status(self, job_id):
        return self.jobs.get_job(job_id)["status"]

    def detail(self, job_id, kind):
        return [event["detail"] for event in self.fx.events(job_id) if event["kind"] == kind]


class MergePressTests(ConcernCase):
    def setUp(self):
        super().setUp()
        self.job = self.pull_request()

    def refused(self, **body):
        with self.assertRaises(ServiceError) as caught:
            self.fx.press_merge(self.fx.approver, self.job, body)
        self.assertEqual(self.host.calls_named("merge"), [])
        self.assertEqual(self.status(self.job), "pr_open")
        return caught.exception

    def test_green_checks_merge_with_no_reason(self):
        self.assertEqual(self.concerns(self.job), [])
        self.assertEqual(self.fx.press_merge(self.fx.approver, self.job)["status"], "merged")
        self.assertNotIn("merge_anyway", self.detail(self.job, "job.approved")[0])

    def test_a_failed_or_unfinished_check_is_named_and_refused_without_a_reason(self):
        self.host.not_green = {"ruff": "failed", "pytest": "failed", "docs": "pending"}
        error = self.refused()
        self.assertEqual((error.status, error.code), (409, "merge_needs_reason"))
        self.assertEqual(error.details["what"], "2 checks failed: ruff, pytest. 1 check is still running: docs.")
        self.assertEqual(self.detail(self.job, "job.approved"), [])

    def test_a_reason_merges_and_the_trace_keeps_it_with_what_was_wrong(self):
        self.host.not_green = {"ruff": "failed"}
        self.assertEqual(self.fx.press_merge(self.fx.approver, self.job, {"merge_anyway": self.anyway(self.job)})["status"], "merged")
        self.assertEqual(self.detail(self.job, "job.approved")[0]["merge_anyway"],
                         {"reason": REASON, "concerns": ["ruff failed."]})

    def test_a_concern_that_was_not_on_screen_is_refused_again(self):
        self.host.not_green = {"ruff": "failed"}
        seen = self.anyway(self.job)
        self.host.not_green["pytest"] = "pending"
        self.assertEqual(self.refused(merge_anyway=seen).code, "merge_needs_reason")

    def test_checks_that_cannot_be_read_are_a_concern(self):
        self.host.fail_checks_with = "gh exited 1: HTTP 502"
        self.assertEqual([one["kind"] for one in self.concerns(self.job)], ["checks_unread"])
        self.assertEqual(self.refused().code, "merge_needs_reason")

    def test_a_reason_is_one_line_and_names_what_was_seen(self):
        self.host.not_green = {"ruff": "failed"}
        self.assertEqual(self.refused(merge_anyway={"reason": "a\nb", "seen": []}).code, "invalid_field")
        self.assertEqual(self.refused(merge_anyway={"reason": "why"}).code, "missing_field")

    def test_a_job_that_changed_while_its_checks_were_read_is_not_merged(self):
        checks = self.host.checks

        def moved(pr_url):
            with self.fx.store.transaction() as db:
                db.execute("UPDATE jobs SET round = round + 1 WHERE id = ?", (self.job,))
            return checks(pr_url)
        self.host.checks = moved
        self.assertEqual(self.refused().code, "merge_not_checked")


class RunConcernTests(ConcernCase):
    def test_what_the_run_said_is_a_concern_in_review_with_no_call_to_github(self):
        job = self.reviewed({"self_report": dict(DONE, status="partial", blockers=["No access to the data."])})
        self.assertEqual([one["kind"] for one in self.concerns(job)], ["run"])
        self.assertIn("No access to the data.", self.concerns(job)[0]["text"])
        self.assertEqual(self.host.calls_named("checks"), [])

    def test_a_job_with_nothing_to_merge_has_no_concerns_to_read(self):
        job = self.fx.add_released_job()["id"]
        with self.assertRaises(ServiceError) as caught:
            self.jobs.merge_concerns(job)
        self.assertEqual(caught.exception.code, "wrong_state")


class AcceptAndMergeTests(ConcernCase):
    def test_it_merges_at_once_when_the_checks_are_green(self):
        job = self.reviewed()
        self.fx.accept_and_deliver(self.fx.buildbox, job, how="merge")
        self.assertEqual(self.status(job), "merged")

    def held(self, state):
        job = self.reviewed()
        self.host.not_green = {"ruff": state}
        self.fx.accept_and_deliver(self.fx.buildbox, job, how="merge")
        self.assertEqual(self.host.calls_named("merge"), [])
        self.assertEqual(self.status(job), "pr_open")
        return job

    def test_a_failing_check_holds_it_as_an_open_pull_request(self):
        job = self.held("failed")
        self.assertEqual(self.jobs.get_job(job)["note"], "1 check failed: ruff.")
        failure = self.detail(job, "job.merge_failed")[0]
        self.assertEqual((failure["problem"], failure["state"]), ("needs_reason", "open"))

    def test_a_pending_check_holds_it_and_a_later_press_with_a_reason_merges(self):
        job = self.held("pending")
        with self.assertRaises(ServiceError):
            self.fx.press_merge(self.fx.approver, job)
        merged = self.fx.press_merge(self.fx.approver, job, {"merge_anyway": self.anyway(job)})
        self.assertEqual((merged["status"], merged["note"]), ("merged", None))

    def test_no_session_is_given_a_merge_that_waits_for_your_reason(self):
        job = self.held("failed")
        with self.fx.store.reading() as db:
            self.assertEqual(fixes.not_fixable(db, self.jobs._load(db, job))[0], "graph" if self.jobs.get_job(job).get("graph_version") else "needs_reason")
        fixes.start(self.jobs, self.fx.approver, {"job_ids": [job]})
        self.assertIsNone(self.jobs.get_job(job)["fix_job"])
        self.assertNotIn("checks", [call[0] for call in self.host.calls_named("merge_facts")])
        self.assertEqual(self.status(job), "pr_open")

    def test_a_check_github_lists_only_a_little_later_still_holds_it(self):
        job = self.reviewed()
        waited = []

        def later(seconds):
            waited.append(seconds)
            self.host.not_green = {"ruff": "pending"}

        self.jobs.sleep = later
        self.fx.accept_and_deliver(self.fx.buildbox, job, how="merge")
        self.assertEqual((self.host.calls_named("merge"), self.status(job)), ([], "pr_open"))
        self.assertEqual(waited, [self.fx.config["merge_concerns"]["settle_seconds"]])

    def test_checks_that_cannot_be_read_hold_it(self):
        job = self.reviewed()
        self.host.fail_checks_with = "gh exited 1: nope"
        self.fx.accept_and_deliver(self.fx.buildbox, job, how="merge")
        self.assertEqual((self.host.calls_named("merge"), self.status(job)), ([], "pr_open"))

    def test_what_the_run_said_needs_a_reason_on_the_accept_press(self):
        job = self.reviewed({"self_report": dict(DONE, status="blocked", blockers=["No key."])})
        with self.assertRaises(ServiceError) as caught:
            self.fx.accept(job, "merge")
        self.assertEqual(caught.exception.code, "merge_needs_reason")
        self.assertEqual(self.status(job), "in_review")
        self.assertEqual(self.host.calls_named("checks"), [])
        self.fx.accept_and_deliver(self.fx.buildbox, job, how="merge", merge_anyway=self.anyway(job))
        self.assertEqual(self.status(job), "merged")  # the run's concern is not asked twice
        self.assertEqual(self.detail(job, "job.accepted")[0]["merge_anyway"]["reason"], REASON)

    def test_what_the_run_said_does_not_hold_an_accept_that_does_not_merge(self):
        job = self.reviewed({"self_report": dict(DONE, status="blocked", blockers=["No key."])})
        self.assertEqual(self.fx.accept(job, "pull_request")["status"], "delivering")


class TickedTasksTests(ConcernCase):
    def test_a_held_merge_keeps_the_ticks_for_the_press_that_merges(self):
        revisions = self.fx.offer("demo-1")
        answer = self.fx.sources.approve(self.fx.approver, "tracker", "demo-1", {"revision": revisions["tracker:demo-1"]})
        job = answer["job"]["id"]
        self.fx.run_to_review(self.fx.buildbox, job)
        self.host.not_green = {"ruff": "failed"}
        self.fx.accept_and_deliver(self.fx.buildbox, job, how="merge", refs=["tracker:demo-1"])
        self.assertEqual(self.detail(job, "task_sources.finished"), [])
        self.fx.press_merge(self.fx.approver, job, {"merge_anyway": self.anyway(job)})
        self.assertEqual(len(self.detail(job, "task_sources.finished")), 1)


if __name__ == "__main__":
    unittest.main()
