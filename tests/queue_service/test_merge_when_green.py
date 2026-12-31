"""A merge the owner asked for waits for GitHub's checks and then happens (SPEC, A merge waits for its checks)."""
from __future__ import annotations

import unittest

from queue_service import deliveries
from queue_service.errors import ServiceError
from tests.queue_service.support import SESSION_B, SHA_1, SHA_2
from tests.queue_service.test_fixes import ALL
from tests.queue_service.test_merge_watch import WatchCase

URL = "https://github.com/octo/demo/pull/7"


class WaitCase(WatchCase):
    def accepted(self, checks=None):
        """Accept and merge was pressed, and its pull request was opened while GitHub's checks were like this."""
        job = self.fx.add_released_job(title="Merged when green", pin_machine="buildbox")
        claimed = self.jobs.claim(self.fx.buildbox, ALL)["job"]
        self.jobs.start(self.fx.buildbox, job["id"], {"session_id": SESSION_B, "branch": claimed["branch"]})
        self.fx.hand_in(self.fx.buildbox, job["id"], SHA_1)
        self.host.not_green = {"tests": "pending"} if checks is None else checks
        self.fx.accept_and_deliver(self.fx.buildbox, job["id"], how="merge")
        return self.now(job)

    def merges(self):
        return self.host.calls_named("merge")

    def waits(self, job):
        return bool(self.now(job).get("merges_when_green"))


class WaitingTests(WaitCase):
    def test_it_waits_while_a_check_runs_and_says_so(self):
        job = self.accepted()
        self.assertEqual((job["status"], job["note"], self.merges()), ("pr_open", None, []))
        self.assertTrue(self.waits(job))
        self.look()
        self.assertEqual((self.merges(), self.items()), ([], []))
        self.assertTrue(self.waits(job))

    def test_the_list_of_jobs_says_it_too(self):
        job = self.accepted()
        listed, = [one for one in self.jobs.list_jobs() if one["id"] == job["id"]]
        self.assertEqual(listed["merges_when_green"], self.now(job)["merges_when_green"])

    def test_it_merges_the_accepted_commit_once_the_checks_pass(self):
        job = self.accepted()
        self.host.not_green = {}
        self.look()
        self.assertEqual(self.now(job)["status"], "merged")
        self.assertEqual([call[2] for call in self.merges()], [SHA_1])
        passed, = [e for e in self.fx.events(job["id"]) if e["kind"] == "job.checks_passed"]
        self.assertEqual((passed["actor"], passed["detail"]["head_sha"]), ("service", SHA_1))

    def test_a_check_that_starts_after_the_others_passed_is_waited_for(self):
        job = self.accepted()
        self.host.not_green = {}

        def later(seconds):
            self.host.not_green = {"deploy": "pending"}

        self.jobs.sleep = later
        self.look()
        self.assertEqual((self.merges(), self.now(job)["status"]), ([], "pr_open"))
        self.assertTrue(self.waits(job))

    def test_a_failed_check_ends_the_wait_and_needs_a_reason(self):
        job = self.accepted()
        self.host.not_green = {"tests": "failed"}
        self.look()
        self.assertEqual(self.merges(), [])
        self.assertFalse(self.waits(job))
        self.assertEqual(self.now(job)["note"], "1 check failed: tests.")
        self.assertEqual([item["kind"] for item in self.items()], ["merge_failed"])
        self.host.not_green = {}
        self.look()
        self.assertEqual(self.merges(), [])

    def test_checks_that_cannot_be_read_for_a_moment_are_asked_again(self):
        job = self.accepted()
        self.host.fail_checks_with = "gh exited 1: nope"
        self.look()
        self.assertTrue(self.waits(job))
        self.host.fail_checks_with, self.host.not_green = None, {}
        self.look()
        self.assertEqual(self.now(job)["status"], "merged")

    def test_it_does_not_wait_for_ever(self):
        job = self.accepted()
        self.look(self.fx.config["merge_when_green"]["wait_seconds_max"] + 1)
        self.assertFalse(self.waits(job))
        self.assertIn("did not finish", self.now(job)["note"])
        self.assertEqual([item["kind"] for item in self.items()], ["merge_failed"])

    def test_a_conflict_found_once_the_checks_pass_is_a_refused_merge(self):
        job = self.accepted()
        self.host.not_green, self.host.looks[URL] = {}, {"conflicts": True}
        self.look()
        self.assertEqual(self.merges(), [])
        self.assertFalse(self.waits(job))
        self.assertIsNotNone(self.now(job)["fix_job"])  # and it is put right like any other

    def test_a_pull_request_with_other_commits_is_not_merged(self):
        job = self.accepted()
        self.host.add(URL, job["branch"], SHA_2)
        self.host.not_green = {}
        self.look()
        self.look()
        self.assertEqual(self.merges(), [])
        self.assertFalse(self.waits(job))

    def test_a_closed_pull_request_is_not_merged(self):
        job = self.accepted()
        self.host.add(URL, job["branch"], SHA_1, state="closed")
        self.look()
        self.assertEqual(self.merges(), [])
        self.assertFalse(self.waits(job))

    def test_a_check_that_already_failed_is_not_waited_for(self):
        job = self.accepted({"tests": "pending", "lint": "failed"})
        self.assertFalse(self.waits(job))
        self.assertIn("lint", job["note"])

    def test_a_refused_press_waits_when_github_only_has_checks_to_run(self):
        job = self.open_one()
        self.host.not_green = {"tests": "pending"}
        self.host.fail_merge_with = "gh exited 1: required checks are expected"
        self.host.facts[job["pr_url"]] = {"checks": [{"name": "tests", "state": "IN_PROGRESS"}]}
        seen = [one["key"] for one in self.jobs.merge_concerns(job["id"])["concerns"]]
        with self.assertRaises(ServiceError) as caught:
            self.fx.press_merge(self.fx.approver, job["id"], {"merge_anyway": {"reason": "They pass here.", "seen": seen}})
        self.assertIn("by itself", caught.exception.details["reason"])
        self.assertTrue(self.waits(job))
        self.host.not_green, self.host.fail_merge_with = {}, None
        self.look()
        self.assertEqual(self.now(job)["status"], "merged")

    def test_a_pull_request_nobody_asked_to_merge_is_left_alone(self):
        job = self.open_one()
        self.look()
        self.assertEqual((self.merges(), self.now(job)["status"]), ([], "pr_open"))

    def test_a_merge_that_was_not_told_to_wait_is_not_picked_up_later(self):
        self.fx.config["merge_when_green"]["automatic"] = False
        job = self.accepted()
        self.fx.config["merge_when_green"]["automatic"] = True
        self.host.not_green = {}
        self.look()
        self.assertEqual((self.merges(), self.waits(job)), ([], False))


class TakenBackTests(WaitCase):
    def test_the_owner_can_call_it_off_and_merge_later(self):
        job = self.accepted()
        answer = self.jobs_withdraw(job)
        self.assertEqual(answer["status"], "pr_open")
        self.assertFalse(self.waits(job))
        self.host.not_green = {}
        self.look()
        self.assertEqual(self.merges(), [])
        self.assertEqual(self.fx.press_merge(self.fx.approver, job["id"])["status"], "merged")

    def jobs_withdraw(self, job):
        return deliveries.withdraw(self.jobs, self.fx.approver, job["id"], {})

    def test_work_that_was_sent_back_does_not_wait_again_when_that_round_is_stopped(self):
        job = self.accepted()
        self.jobs.send_back(self.fx.approver, job["id"], {"note": "Name it better."})
        self.jobs.cancel(self.fx.approver, job["id"], {})
        self.assertEqual((self.now(job)["status"], self.now(job)["head_sha"]), ("pr_open", SHA_1))
        self.host.not_green = {}
        self.look()
        self.assertEqual((self.merges(), self.waits(job)), ([], False))

    def test_an_open_pull_request_that_waits_for_nothing_has_nothing_to_take_back(self):
        job = self.open_one()
        with self.assertRaises(ServiceError) as caught:
            self.jobs_withdraw(job)
        self.assertEqual(caught.exception.code, "wrong_state")

    def test_a_press_while_it_waits_merges_at_once_with_a_reason(self):
        job = self.accepted()
        seen = [one["key"] for one in self.jobs.merge_concerns(job["id"])["concerns"]]
        done = self.fx.press_merge(self.fx.approver, job["id"], {"merge_anyway": {"reason": "They pass here.", "seen": seen}})
        self.assertEqual(done["status"], "merged")
        self.look()
        self.assertEqual(len(self.merges()), 1)


class TurnedOffTests(WaitCase):
    def test_with_the_setting_off_it_stops_and_asks(self):
        self.fx.config["merge_when_green"]["automatic"] = False
        job = self.accepted()
        self.assertFalse(self.waits(job))
        self.assertEqual(job["note"], "1 check is still running: tests.")
        self.host.not_green = {}
        self.look()
        self.assertEqual(self.merges(), [])


if __name__ == "__main__":
    unittest.main()
