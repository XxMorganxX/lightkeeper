from __future__ import annotations

import json
import os
import unittest

from queue_service import deliveries, results
from queue_service.errors import ServiceError
from tests.queue_service.support import (
    BASE_SHA, OTHER_REPO, REPO, SESSION_A, SESSION_B, SHA_1, SHA_2, ServiceFixture, result_of,
)


class JobTestCase(unittest.TestCase):
    config_overrides = None

    def setUp(self):
        self.fixture = ServiceFixture(self.config_overrides)
        self.jobs = self.fixture.jobs
        self.f = self.fixture

    def tearDown(self):
        self.fixture.cleanup()

    def assertServiceError(self, status, code, function, *args):
        with self.assertRaises(ServiceError) as raised:
            function(*args)
        self.assertEqual((raised.exception.status, raised.exception.code), (status, code))
        return raised.exception

    def heartbeat_both(self, buildbox_repos=(REPO,), desk_repos=(REPO,)):
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": list(buildbox_repos)})
        self.jobs.heartbeat(self.f.desk, {"state": "ready", "repos": list(desk_repos)})


class AddJobTests(JobTestCase):
    def test_new_job_is_held(self):
        job = self.f.add_job()
        self.assertEqual(job["status"], "held")

    def test_new_job_records_the_sender_as_source(self):
        job = self.f.add_job()
        self.assertEqual(job["source"], "cli-sender")

    def test_job_id_is_jb_and_twelve_hex(self):
        self.assertRegex(self.f.add_job()["id"], r"^jb_[0-9a-f]{12}$")

    def test_adding_a_job_writes_job_enqueued_naming_the_sender(self):
        job = self.f.add_job()
        events = self.f.events(job["id"])
        self.assertEqual([(e["kind"], e["actor"], e["actor_role"]) for e in events],
                         [("job.enqueued", "cli-sender", "sender")])

    def test_rejects_bad_fields_with_400(self):
        bad_bodies = [
            {"repo": "../etc"},
            {"repo": "-x/y"},
            {"base_branch": "-main"},
            {"base_branch": "--delete"},
            {"pin_machine": "--buildbox"},
            {"title": ""},
            {"title": "x" * 201},
            {"title": "two\nlines"},
            {"prompt": ""},
            {"prompt": "x" * 20001},
            {"task_ref": 5},
        ]
        for fields in bad_bodies:
            with self.subTest(fields=fields):
                with self.assertRaises(ServiceError) as raised:
                    self.f.add_job(**fields)
                self.assertEqual(raised.exception.status, 400)

    def test_missing_title_is_400(self):
        with self.assertRaises(ServiceError) as raised:
            self.jobs.add_job(self.f.sender, {"prompt": "p", "repo": REPO})
        self.assertEqual((raised.exception.status, raised.exception.code), (400, "missing_field"))


class ReleaseTests(JobTestCase):
    def test_release_moves_held_to_queued(self):
        job = self.f.add_released_job()
        self.assertEqual(job["status"], "queued")
        self.assertIsNotNone(job["released_at"])

    def test_release_of_a_queued_job_is_409(self):
        job = self.f.add_released_job()
        self.assertServiceError(409, "wrong_state", self.jobs.release, self.f.approver, job["id"])

    def test_release_of_unknown_job_is_404(self):
        self.assertServiceError(404, "job_not_found", self.jobs.release, self.f.approver, "jb_000000000000")


class ClaimRoutingTests(JobTestCase):
    def test_held_job_is_never_claimable(self):
        self.heartbeat_both()
        self.f.add_job()
        self.assertIsNone(self.jobs.claim(self.f.buildbox)["job"])

    def test_released_job_is_claimable(self):
        self.heartbeat_both()
        job = self.f.add_released_job()
        claimed = self.jobs.claim(self.f.buildbox)
        self.assertEqual(claimed["job"]["id"], job["id"])
        self.assertFalse(claimed["resume"])
        self.assertIsNone(claimed["feedback"])

    def test_claim_fixes_machine_branch_and_lease(self):
        self.heartbeat_both()
        job = self.f.add_released_job()
        claimed = self.jobs.claim(self.f.buildbox)["job"]
        self.assertEqual(claimed["status"], "claimed")
        self.assertEqual(claimed["machine"], "buildbox")
        self.assertEqual(claimed["branch"], "lightkeeper/{}-1".format(job["id"]))
        self.assertEqual(claimed["lease_until"], self.f.clock.now + 60)

    def test_only_a_machine_that_holds_the_repo_can_claim(self):
        self.heartbeat_both(buildbox_repos=[OTHER_REPO], desk_repos=[REPO])
        job = self.f.add_released_job()
        self.assertIsNone(self.jobs.claim(self.f.buildbox)["job"])
        self.assertEqual(self.jobs.claim(self.f.desk)["job"]["id"], job["id"])

    def test_machine_that_never_reported_repos_cannot_claim(self):
        self.f.add_released_job()
        self.assertIsNone(self.jobs.claim(self.f.buildbox)["job"])

    def test_repo_match_ignores_case(self):
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO.lower()]})
        job = self.f.add_released_job()
        self.assertEqual(self.jobs.claim(self.f.buildbox)["job"]["id"], job["id"])

    def test_pin_machine_is_honoured(self):
        self.heartbeat_both()
        job = self.f.add_released_job(pin_machine="desk")
        self.assertIsNone(self.jobs.claim(self.f.buildbox)["job"])
        self.assertEqual(self.jobs.claim(self.f.desk)["job"]["id"], job["id"])

    def test_preferred_machine_online_keeps_the_job_from_a_later_machine(self):
        self.heartbeat_both()
        self.f.add_released_job()
        self.assertIsNone(self.jobs.claim(self.f.desk)["job"])

    def test_later_machine_may_claim_once_the_preferred_machine_is_offline(self):
        self.heartbeat_both()
        self.f.clock.advance(31)
        self.jobs.heartbeat(self.f.desk, {"state": "ready", "repos": [REPO]})
        job = self.f.add_released_job()
        self.assertEqual(self.jobs.claim(self.f.desk)["job"]["id"], job["id"])

    def test_preference_ignores_a_machine_that_does_not_hold_the_repo(self):
        self.heartbeat_both(buildbox_repos=[OTHER_REPO], desk_repos=[REPO])
        job = self.f.add_released_job()
        self.assertEqual(self.jobs.claim(self.f.desk)["job"]["id"], job["id"])

    def test_preference_ignores_a_machine_the_job_is_not_pinned_to(self):
        self.heartbeat_both()
        job = self.f.add_released_job(pin_machine="desk")
        self.assertEqual(self.jobs.claim(self.f.desk)["job"]["id"], job["id"])

    def test_one_job_at_a_time_per_machine(self):
        self.heartbeat_both()
        self.f.add_released_job()
        self.f.add_released_job()
        self.assertIsNotNone(self.jobs.claim(self.f.buildbox)["job"])
        self.assertIsNone(self.jobs.claim(self.f.buildbox)["job"])

    def test_oldest_queued_job_is_claimed_first(self):
        self.heartbeat_both()
        first = self.f.add_released_job()
        self.f.clock.advance(1)
        self.f.add_released_job()
        self.assertEqual(self.jobs.claim(self.f.buildbox)["job"]["id"], first["id"])

    def test_claim_is_traced_with_the_worker_machine(self):
        self.heartbeat_both()
        job = self.f.add_released_job()
        self.jobs.claim(self.f.buildbox)
        claimed = [e for e in self.f.events(job["id"]) if e["kind"] == "job.claimed"][0]
        self.assertEqual((claimed["actor"], claimed["machine"], claimed["attempt"], claimed["round"]),
                         ("worker-buildbox", "buildbox", 1, 0))


class LeaseTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()
        self.jobs.claim(self.f.buildbox)

    def test_claimed_job_whose_lease_runs_out_goes_back_to_queued(self):
        self.f.clock.advance(61)
        job = self.jobs.get_job(self.job["id"])
        self.assertEqual(job["status"], "queued")
        self.assertIsNone(job["machine"])

    def test_lease_expiry_is_traced_by_the_service(self):
        self.f.clock.advance(61)
        self.jobs.get_job(self.job["id"])
        expired = [e for e in self.f.events(self.job["id"]) if e["kind"] == "job.lease_expired"]
        self.assertEqual(len(expired), 1)
        self.assertEqual((expired[0]["actor"], expired[0]["actor_role"]), ("service", "service"))

    def test_lease_expiry_is_settled_before_a_claim(self):
        self.f.clock.advance(61)
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO]})
        self.assertEqual(self.jobs.claim(self.f.buildbox)["job"]["id"], self.job["id"])

    def test_renew_extends_the_lease(self):
        self.f.clock.advance(30)
        result = self.jobs.renew(self.f.buildbox, self.job["id"])
        self.assertEqual(result["lease_until"], self.f.clock.now + 60)

    def test_running_job_whose_lease_runs_out_stays_and_shows_stalled(self):
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A,
                                                          "branch": "lightkeeper/{}-1".format(self.job["id"])})
        self.f.clock.advance(61)
        job = self.jobs.get_job(self.job["id"])
        self.assertEqual((job["status"], job["machine"], job["stalled"]), ("running", "buildbox", True))

    def test_stalled_running_job_still_blocks_its_machine(self):
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A,
                                                          "branch": "lightkeeper/{}-1".format(self.job["id"])})
        self.f.add_released_job()
        self.f.clock.advance(61)
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO]})
        self.assertIsNone(self.jobs.claim(self.f.buildbox)["job"])

    def test_renew_after_the_lease_lapsed_on_a_claimed_job_is_409(self):
        self.f.clock.advance(61)
        self.assertServiceError(409, "not_this_machines_job", self.jobs.renew, self.f.buildbox, self.job["id"])


class OwnerTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()
        self.jobs.claim(self.f.buildbox)
        self.branch = "lightkeeper/{}-1".format(self.job["id"])

    def test_another_machine_cannot_renew(self):
        self.assertServiceError(403, "not_job_owner", self.jobs.renew, self.f.desk, self.job["id"])

    def test_another_machine_cannot_start(self):
        self.assertServiceError(403, "not_job_owner", self.jobs.start, self.f.desk, self.job["id"],
                                {"session_id": SESSION_A, "branch": self.branch})

    def test_another_machine_cannot_report(self):
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A, "branch": self.branch})
        self.assertServiceError(403, "not_job_owner", self.jobs.report, self.f.desk, self.job["id"],
                                {"outcome": "failed", "note": "x"})

    def test_another_machine_cannot_upload_a_transcript(self):
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A, "branch": self.branch})
        self.assertServiceError(403, "not_job_owner", self.jobs.store_transcript, self.f.desk,
                                self.job["id"], SESSION_A, 0, b"{}\n")


class StartTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()
        self.jobs.claim(self.f.buildbox)
        self.branch = "lightkeeper/{}-1".format(self.job["id"])

    def test_start_moves_claimed_to_running_and_stores_the_session(self):
        job = self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A, "branch": self.branch})
        self.assertEqual((job["status"], job["session_id"]), ("running", SESSION_A))
        self.assertIn("run.started", self.f.event_kinds(self.job["id"]))

    def test_start_with_another_branch_is_409(self):
        self.assertServiceError(409, "branch_mismatch", self.jobs.start, self.f.buildbox, self.job["id"],
                                {"session_id": SESSION_A, "branch": "main"})

    def test_start_with_a_malformed_session_is_400(self):
        self.assertServiceError(400, "invalid_field", self.jobs.start, self.f.buildbox, self.job["id"],
                                {"session_id": "../x", "branch": self.branch})

    def test_start_twice_is_409(self):
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A, "branch": self.branch})
        self.assertServiceError(409, "wrong_state", self.jobs.start, self.f.buildbox, self.job["id"],
                                {"session_id": SESSION_A, "branch": self.branch})


class ReportTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()
        self.jobs.claim(self.f.buildbox)
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A,
                                                          "branch": "lightkeeper/{}-1".format(self.job["id"])})

    def test_a_finished_run_waits_for_the_owner_with_its_result(self):
        job = self.f.hand_in(self.f.buildbox, self.job["id"])
        self.assertEqual((job["status"], job["pr_url"], job["head_sha"], job["base_sha"]), ("in_review", None, SHA_1, BASE_SHA))
        self.assertEqual(job["change"], {"files": 1, "added": 3, "removed": 1, "sensitive": 0, "truncated": False})
        self.assertIn("run.ready", self.f.event_kinds(self.job["id"]))

    def test_a_commit_without_a_stored_result_is_no_result(self):
        self.assertServiceError(409, "no_result", self.jobs.report, self.f.buildbox, self.job["id"],
                                {"outcome": "ready", "head_sha": SHA_1})
        self.assertEqual(self.jobs.get_job(self.job["id"])["status"], "running")

    def test_the_old_report_of_a_pull_request_is_refused(self):
        self.assertServiceError(400, "invalid_field", self.jobs.report, self.f.buildbox, self.job["id"],
                                {"outcome": "pr", "pr_url": "https://github.com/{}/pull/3".format(REPO), "head_sha": SHA_1})

    def test_report_with_a_malformed_head_sha_is_400(self):
        self.assertServiceError(400, "invalid_field", self.jobs.report, self.f.buildbox, self.job["id"],
                                {"outcome": "ready", "head_sha": "--force"})

    def test_failed_report_in_round_zero_fails_the_job(self):
        job = self.jobs.report(self.f.buildbox, self.job["id"], {"outcome": "failed", "note": "tests broke"})
        self.assertEqual((job["status"], job["note"]), ("failed", "tests broke"))
        self.assertIn("run.failed", self.f.event_kinds(self.job["id"]))

    def test_report_records_cost_and_duration_in_the_event(self):
        results.put(self.jobs, self.f.buildbox, self.job["id"], result_of(self.jobs.get_job(self.job["id"])))
        self.jobs.report(self.f.buildbox, self.job["id"], {"outcome": "ready", "head_sha": SHA_1, "cost_usd": 0.12, "duration_ms": 3400})
        ready = [e for e in self.f.events(self.job["id"]) if e["kind"] == "run.ready"][0]
        self.assertEqual((ready["detail"]["cost_usd"], ready["detail"]["duration_ms"]), (0.12, 3400))



class SendBackTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()
        self.f.run_to_review(self.f.buildbox, self.job["id"])

    def send_back(self, note="Please add a test."):
        return self.jobs.send_back(self.f.approver, self.job["id"], {"note": note})

    def test_send_back_needs_a_note(self):
        self.assertServiceError(400, "missing_field", self.jobs.send_back, self.f.approver, self.job["id"], {})

    def test_send_back_moves_to_changes_requested_in_the_next_round(self):
        job = self.send_back()
        self.assertEqual((job["status"], job["round"], job["feedback"]),
                         ("changes_requested", 1, "Please add a test."))

    def test_only_the_same_machine_can_claim_the_feedback_round(self):
        self.send_back()
        self.assertIsNone(self.jobs.claim(self.f.desk)["job"])
        claimed = self.jobs.claim(self.f.buildbox)
        self.assertEqual(claimed["job"]["id"], self.job["id"])
        self.assertTrue(claimed["resume"])
        self.assertEqual(claimed["feedback"], "Please add a test.")

    def test_feedback_round_must_resume_the_same_session(self):
        self.send_back()
        job = self.jobs.claim(self.f.buildbox)["job"]
        self.assertServiceError(409, "session_mismatch", self.jobs.start, self.f.buildbox, self.job["id"],
                                {"session_id": SESSION_B, "branch": job["branch"]})

    def test_feedback_round_updates_the_head_commit(self):
        self.send_back()
        job = self.jobs.claim(self.f.buildbox)["job"]
        started = self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A, "branch": job["branch"]})
        self.assertEqual(started["status"], "running")
        job = self.f.hand_in(self.f.buildbox, self.job["id"], SHA_2)
        self.assertEqual((job["status"], job["head_sha"], job["round"]), ("in_review", SHA_2, 1))
        kinds = self.f.event_kinds(self.job["id"])
        self.assertIn("run.resumed", kinds)
        self.assertIn("run.ready", kinds)

    def test_failed_feedback_round_leaves_the_job_in_review_with_the_old_head(self):
        self.send_back()
        job = self.jobs.claim(self.f.buildbox)["job"]
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A, "branch": job["branch"]})
        job = self.jobs.report(self.f.buildbox, self.job["id"], {"outcome": "failed", "note": "timed out"})
        self.assertEqual((job["status"], job["head_sha"]), ("in_review", SHA_1))

    def test_claimed_feedback_round_whose_lease_runs_out_goes_back_to_changes_requested(self):
        self.send_back()
        self.jobs.claim(self.f.buildbox)
        self.f.clock.advance(61)
        job = self.jobs.get_job(self.job["id"])
        self.assertEqual((job["status"], job["machine"]), ("changes_requested", "buildbox"))

    def test_events_carry_attempt_and_round(self):
        self.send_back()
        sent_back = [e for e in self.f.events(self.job["id"]) if e["kind"] == "job.sent_back"][0]
        self.assertEqual((sent_back["attempt"], sent_back["round"]), (1, 1))


class ApproveTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()
        self.f.run_to_pull_request(self.f.buildbox, self.job["id"])
        self.pr_url = "https://github.com/{}/pull/7".format(REPO)

    def test_approve_merges_exactly_the_reported_head(self):
        job = self.f.press_merge(self.f.approver, self.job["id"], {})
        self.assertEqual(job["status"], "merged")
        self.assertEqual(self.f.host.calls_named("merge"), [("merge", self.pr_url, SHA_1, "squash", True)])

    def test_approval_is_three_recorded_steps(self):
        self.f.press_merge(self.f.approver, self.job["id"], {})
        kinds = self.f.event_kinds(self.job["id"])
        self.assertEqual(kinds[-2:], ["job.approved", "job.merged"])

    def test_a_merge_names_the_commit_it_is_about(self):
        self.assertServiceError(400, "missing_field", deliveries.merge, self.jobs, self.f.approver, self.job["id"], {})

    def test_a_result_nobody_accepted_cannot_be_merged(self):
        job = self.f.add_released_job()
        self.f.run_to_review(self.f.buildbox, job["id"])
        self.assertServiceError(409, "wrong_state", self.f.press_merge, self.f.approver, job["id"], {})

    def test_approve_with_a_stale_head_sha_is_409_and_does_not_merge(self):
        self.assertServiceError(409, "stale_head_sha", self.f.press_merge, self.f.approver, self.job["id"],
                                {"head_sha": SHA_2})
        self.assertEqual(self.f.host.calls_named("merge"), [])

    def test_approve_with_the_current_head_sha_merges(self):
        self.assertEqual(self.f.press_merge(self.f.approver, self.job["id"], {"head_sha": SHA_1})["status"],
                         "merged")

    def test_merge_failure_leaves_the_pull_request_open_with_merge_failed(self):
        self.f.host.fail_merge_with = "merge conflict"
        error = self.assertServiceError(502, "merge_failed", self.f.press_merge, self.f.approver,
                                        self.job["id"], {})
        self.assertEqual(error.job["status"], "pr_open")
        self.assertEqual(self.jobs.get_job(self.job["id"])["status"], "pr_open")
        self.assertEqual(self.f.event_kinds(self.job["id"])[-1], "job.merge_failed")

    def test_pull_request_with_a_different_head_is_not_merged(self):
        self.f.host.add(self.pr_url, "lightkeeper/{}-1".format(self.job["id"]), SHA_2)
        self.assertServiceError(502, "merge_failed", self.f.press_merge, self.f.approver, self.job["id"], {})
        self.assertEqual(self.f.host.calls_named("merge"), [])

    def test_pull_request_on_a_different_branch_is_not_merged(self):
        self.f.host.add(self.pr_url, "someone-else", SHA_1)
        self.assertServiceError(502, "merge_failed", self.f.press_merge, self.f.approver, self.job["id"], {})
        self.assertEqual(self.f.host.calls_named("merge"), [])

    def test_closed_pull_request_is_not_merged(self):
        self.f.host.add(self.pr_url, "lightkeeper/{}-1".format(self.job["id"]), SHA_1, state="closed")
        self.assertServiceError(502, "merge_failed", self.f.press_merge, self.f.approver, self.job["id"], {})
        self.assertEqual(self.f.host.calls_named("merge"), [])

    def test_merge_that_reported_an_error_but_landed_is_recorded_as_merged(self):
        original_merge = self.f.host.merge

        def merge_then_fail(*args):
            original_merge(*args)
            raise __import__("queue_service.pull_requests", fromlist=["x"]).PullRequestHostError("branch delete failed")

        self.f.host.merge = merge_then_fail
        self.assertEqual(self.f.press_merge(self.f.approver, self.job["id"], {})["status"], "merged")

    def test_a_merge_without_an_open_pull_request_is_409(self):
        self.f.press_merge(self.f.approver, self.job["id"], {})
        self.assertServiceError(409, "wrong_state", self.f.press_merge, self.f.approver, self.job["id"], {})


class SettleMergingTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()
        self.f.run_to_pull_request(self.f.buildbox, self.job["id"])
        self.pr_url = "https://github.com/{}/pull/7".format(REPO)
        with self.f.store.transaction() as connection:
            connection.execute("UPDATE jobs SET status = 'merging' WHERE id = ?", (self.job["id"],))

    def test_job_left_merging_whose_pull_request_merged_is_settled_as_merged(self):
        self.f.host.add(self.pr_url, "lightkeeper/{}-1".format(self.job["id"]), SHA_1, state="merged")
        self.assertEqual(self.jobs.settle_merging_jobs(), 1)
        self.assertEqual(self.jobs.get_job(self.job["id"])["status"], "merged")

    def test_job_left_merging_whose_pull_request_is_open_is_open_again(self):
        self.assertEqual(self.jobs.settle_merging_jobs(), 1)
        self.assertEqual(self.jobs.get_job(self.job["id"])["status"], "pr_open")
        self.assertEqual(self.f.event_kinds(self.job["id"])[-1], "job.merge_failed")

    def test_job_left_merging_with_an_unreadable_pull_request_is_open_again(self):
        self.f.host.fail_view_with = "gh not reachable"
        self.jobs.settle_merging_jobs()
        self.assertEqual(self.jobs.get_job(self.job["id"])["status"], "pr_open")


class RejectRequeueCancelTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()
        self.pr_url = "https://github.com/{}/pull/7".format(REPO)

    def test_reject_closes_the_pull_request_with_the_note(self):
        self.f.run_to_pull_request(self.f.buildbox, self.job["id"])
        job = self.jobs.reject(self.f.approver, self.job["id"], {"note": "Wrong approach"})
        self.assertEqual((job["status"], job["note"]), ("rejected", "Wrong approach"))
        closes = self.f.host.calls_named("close")
        self.assertEqual(len(closes), 1)
        self.assertIn("Wrong approach", closes[0][2])
        self.assertEqual(self.f.event_kinds(self.job["id"])[-2:], ["job.rejected", "job.pr_closed"])

    def test_reject_whose_close_fails_is_still_rejected_and_traced(self):
        self.f.run_to_pull_request(self.f.buildbox, self.job["id"])
        self.f.host.fail_close_with = "gh down"
        job = self.jobs.reject(self.f.approver, self.job["id"], {})
        self.assertEqual(job["status"], "rejected")
        self.assertEqual(self.f.event_kinds(self.job["id"])[-1], "job.pr_close_failed")

    def test_requeue_of_a_failed_job_starts_a_new_attempt(self):
        self.jobs.claim(self.f.buildbox)
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A,
                                                          "branch": "lightkeeper/{}-1".format(self.job["id"])})
        self.jobs.report(self.f.buildbox, self.job["id"], {"outcome": "failed", "note": "x"})
        job = self.jobs.requeue(self.f.approver, self.job["id"])
        self.assertEqual((job["status"], job["attempt"], job["round"], job["session_id"], job["machine"]),
                         ("queued", 2, 0, None, None))
        claimed = self.jobs.claim(self.f.buildbox)["job"]
        self.assertEqual(claimed["branch"], "lightkeeper/{}-2".format(self.job["id"]))

    def test_requeue_clears_the_failure_note_of_the_abandoned_attempt(self):
        self.jobs.claim(self.f.buildbox)
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A,
                                                          "branch": "lightkeeper/{}-1".format(self.job["id"])})
        self.jobs.report(self.f.buildbox, self.job["id"], {"outcome": "failed", "note": "it broke"})
        job = self.jobs.requeue(self.f.approver, self.job["id"])
        self.assertIsNone(job["note"])
        self.assertEqual(self.f.events(self.job["id"])[-1]["detail"]["abandoned_note"], "it broke")

    def test_requeue_of_a_rejected_job_does_not_close_again(self):
        self.f.run_to_pull_request(self.f.buildbox, self.job["id"])
        self.jobs.reject(self.f.approver, self.job["id"], {})
        self.jobs.requeue(self.f.approver, self.job["id"])
        self.assertEqual(len(self.f.host.calls_named("close")), 1)

    def test_requeue_of_a_stalled_running_job_is_allowed_and_closes_nothing_without_a_pr(self):
        self.jobs.claim(self.f.buildbox)
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A,
                                                          "branch": "lightkeeper/{}-1".format(self.job["id"])})
        self.f.clock.advance(61)
        job = self.jobs.requeue(self.f.approver, self.job["id"])
        self.assertEqual(job["status"], "queued")
        self.assertEqual(self.f.host.calls_named("close"), [])

    def test_requeue_of_a_running_job_with_a_live_lease_is_409(self):
        self.jobs.claim(self.f.buildbox)
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A,
                                                          "branch": "lightkeeper/{}-1".format(self.job["id"])})
        self.assertServiceError(409, "wrong_state", self.jobs.requeue, self.f.approver, self.job["id"])

    def test_requeue_of_in_review_is_409(self):
        self.f.run_to_review(self.f.buildbox, self.job["id"])
        self.assertServiceError(409, "wrong_state", self.jobs.requeue, self.f.approver, self.job["id"])

    def test_old_owner_renew_after_requeue_and_reclaim_is_409(self):
        self.jobs.claim(self.f.buildbox)
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A,
                                                          "branch": "lightkeeper/{}-1".format(self.job["id"])})
        self.f.clock.advance(61)
        self.jobs.requeue(self.f.approver, self.job["id"])
        self.f.clock.advance(31)
        self.jobs.heartbeat(self.f.desk, {"state": "ready", "repos": [REPO]})
        self.jobs.claim(self.f.desk)
        self.assertServiceError(409, "not_this_machines_job", self.jobs.renew, self.f.buildbox, self.job["id"])

    def test_cancel_during_a_run_makes_the_next_renew_409(self):
        self.jobs.claim(self.f.buildbox)
        self.jobs.cancel(self.f.approver, self.job["id"], {"note": "not needed"})
        self.assertServiceError(409, "wrong_state", self.jobs.renew, self.f.buildbox, self.job["id"])

    def test_stopping_a_later_round_leaves_the_result_before_it(self):
        self.f.run_to_review(self.f.buildbox, self.job["id"])
        self.jobs.send_back(self.f.approver, self.job["id"], {"note": "more"})
        job = self.jobs.cancel(self.f.approver, self.job["id"], {})
        self.assertEqual((job["status"], job["head_sha"], job["round"]), ("in_review", SHA_1, 2))
        self.assertEqual(self.f.event_kinds(self.job["id"])[-1], "job.round_stopped")

    def test_stopping_a_later_round_leaves_an_open_pull_request_open(self):
        self.f.run_to_pull_request(self.f.buildbox, self.job["id"])
        self.jobs.send_back(self.f.approver, self.job["id"], {"note": "more"})
        self.assertEqual(self.jobs.cancel(self.f.approver, self.job["id"], {})["status"], "pr_open")
        self.assertEqual(self.f.host.calls_named("close"), [])

    def test_what_still_runs_of_a_stopped_round_cannot_report_into_the_job(self):
        self.f.run_to_review(self.f.buildbox, self.job["id"])
        self.jobs.send_back(self.f.approver, self.job["id"], {"note": "more"})
        branch = self.jobs.claim(self.f.buildbox)["job"]["branch"]
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A, "branch": branch})
        self.jobs.cancel(self.f.approver, self.job["id"], {})
        self.assertServiceError(409, "wrong_state", self.jobs.renew, self.f.buildbox, self.job["id"])
        self.assertServiceError(409, "wrong_state", self.jobs.report, self.f.buildbox, self.job["id"],
                                {"outcome": "ready", "head_sha": SHA_1})

    def test_requeue_of_a_job_cancelled_before_release_goes_back_to_held(self):
        held = self.f.add_job()
        self.jobs.cancel(self.f.approver, held["id"], {})
        job = self.jobs.requeue(self.f.approver, held["id"])
        self.assertEqual((job["status"], job["attempt"], job["released_at"]), ("held", 2, None))
        requeued = [e for e in self.f.events(held["id"]) if e["kind"] == "job.requeued"][-1]
        self.assertEqual(requeued["detail"]["to_status"], "held")
        self.jobs.cancel(self.f.approver, self.job["id"], {})  # leave only the requeued job to claim
        self.assertIsNone(self.jobs.claim(self.f.buildbox)["job"])
        self.assertEqual(self.jobs.release(self.f.approver, held["id"])["status"], "queued")

    def test_requeue_of_a_released_job_goes_to_queued(self):
        self.jobs.cancel(self.f.approver, self.job["id"], {})
        job = self.jobs.requeue(self.f.approver, self.job["id"])
        self.assertEqual(job["status"], "queued")
        requeued = [e for e in self.f.events(self.job["id"]) if e["kind"] == "job.requeued"][-1]
        self.assertEqual(requeued["detail"]["to_status"], "queued")

    def test_cancel_of_in_review_is_409(self):
        self.f.run_to_review(self.f.buildbox, self.job["id"])
        self.assertServiceError(409, "wrong_state", self.jobs.cancel, self.f.approver, self.job["id"], {})


class WorkerEventTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()
        self.jobs.claim(self.f.buildbox)

    def event(self, **fields):
        event = {"id": "ev-1", "ts": self.f.clock.now, "job_id": self.job["id"], "kind": "worker.pushed",
                 "summary": "pushed", "detail": {"branch": "x"}}
        event.update(fields)
        return event

    def test_allowed_kinds_are_accepted_with_the_service_setting_actor_and_machine(self):
        answers = self.jobs.append_worker_events(self.f.buildbox, {"events": [self.event(actor="someone", machine="desk")]})
        self.assertEqual(answers, [{"id": "ev-1", "status": "accepted", "reason": None}])
        stored = [e for e in self.f.events(self.job["id"]) if e["id"] == "ev-1"][0]
        self.assertEqual((stored["actor"], stored["actor_role"], stored["machine"]), ("worker-buildbox", "worker", "buildbox"))

    def test_duplicate_id_is_reported_and_changes_nothing(self):
        self.jobs.append_worker_events(self.f.buildbox, {"events": [self.event()]})
        answers = self.jobs.append_worker_events(self.f.buildbox, {"events": [self.event(summary="changed")]})
        self.assertEqual(answers[0]["status"], "duplicate")
        stored = [e for e in self.f.events(self.job["id"]) if e["id"] == "ev-1"]
        self.assertEqual([e["summary"] for e in stored], ["pushed"])

    def test_service_kinds_are_rejected_and_the_attempt_is_traced(self):
        forged = ["job.approved", "job.merged", "run.ready", "access.refused", "transcript.stored"]
        events = [self.event(id="ev-{}".format(i), kind=kind) for i, kind in enumerate(forged)]
        answers = self.jobs.append_worker_events(self.f.buildbox, {"events": events})
        self.assertEqual({r["status"] for r in answers}, {"rejected"})
        kinds = self.f.event_kinds(self.job["id"])
        for kind in forged[:3]:
            self.assertNotIn(kind, kinds)
        self.assertEqual(kinds.count("access.refused"), len(forged))

    def test_events_for_a_job_this_machine_never_claimed_are_rejected(self):
        answers = self.jobs.append_worker_events(self.f.desk, {"events": [self.event()]})
        self.assertEqual(answers[0]["status"], "rejected")
        self.assertNotIn("ev-1", [e["id"] for e in self.f.events(self.job["id"])])

    def test_late_events_from_a_former_owner_are_still_accepted(self):
        self.f.clock.advance(61)
        self.jobs.get_job(self.job["id"])
        self.f.clock.advance(31)
        self.jobs.heartbeat(self.f.desk, {"state": "ready", "repos": [REPO]})
        self.jobs.claim(self.f.desk)
        answers = self.jobs.append_worker_events(self.f.buildbox, {"events": [self.event()]})
        self.assertEqual(answers[0]["status"], "accepted")

    def stored(self, event_id="ev-1"):
        return [e for e in self.f.events(self.job["id"]) if e["id"] == event_id][0]

    def test_oversized_detail_is_accepted_shrunk_with_its_keys_kept(self):
        detail = {"x": "y" * 20000, "small": 3, "nested": {"list": ["z" * 100] * 300}}
        answers = self.jobs.append_worker_events(self.f.buildbox, {"events": [self.event(detail=detail)]})
        self.assertEqual(answers[0]["status"], "accepted")
        stored = self.stored()["detail"]
        self.assertTrue(stored["detail_truncated"])
        self.assertGreater(stored["detail_bytes"], self.f.config["limits"]["event_detail_max_bytes"])
        self.assertEqual(stored["small"], 3)
        self.assertTrue(stored["x"].startswith("yyy"))
        self.assertIn("nested", stored)
        encoded = json.dumps(stored, sort_keys=True).encode("utf-8")
        self.assertLessEqual(len(encoded), self.f.config["limits"]["event_detail_max_bytes"])

    def test_oversized_detail_of_many_keys_or_wide_characters_still_fits(self):
        maximum = self.f.config["limits"]["event_detail_max_bytes"]
        for index, detail in enumerate([{"k{}".format(i): "v" * 50 for i in range(2000)},
                                        {"emoji": "\U0001F600" * 5000}, {"k" * 20000: 1}]):
            with self.subTest(index=index):
                event_id = "ev-big-{}".format(index)
                answers = self.jobs.append_worker_events(self.f.buildbox, {"events": [self.event(id=event_id,
                                                                                                 detail=detail)]})
                self.assertEqual(answers[0]["status"], "accepted")
                stored = self.stored(event_id)["detail"]
                self.assertTrue(stored["detail_truncated"])
                self.assertLessEqual(len(json.dumps(stored, sort_keys=True).encode("utf-8")), maximum)

    def test_long_summary_is_cut_and_kept_in_full_in_the_detail(self):
        summary = "s" * 600
        answers = self.jobs.append_worker_events(self.f.buildbox, {"events": [self.event(kind="worker.error",
                                                                                         summary=summary)]})
        self.assertEqual(answers[0]["status"], "accepted")
        stored = self.stored()
        self.assertEqual(len(stored["summary"]), self.f.config["limits"]["event_summary_max"])
        self.assertTrue(stored["detail"]["summary_truncated"])
        self.assertEqual(stored["detail"]["summary_full"], summary)
        self.assertEqual(stored["detail"]["branch"], "x")

    def test_summary_that_is_not_text_is_rejected(self):
        answers = self.jobs.append_worker_events(self.f.buildbox, {"events": [self.event(summary=5)]})
        self.assertEqual(answers[0]["status"], "rejected")

    def test_ts_outside_a_sane_window_is_replaced_by_received_at_and_kept_in_the_detail(self):
        for index, ts in enumerate([1e20, -5.0, self.f.clock.now + 10 ** 7]):
            with self.subTest(ts=ts):
                event_id = "ev-ts-{}".format(index)
                answers = self.jobs.append_worker_events(self.f.buildbox, {"events": [self.event(id=event_id, ts=ts)]})
                self.assertEqual(answers[0]["status"], "accepted")
                stored = self.stored(event_id)
                self.assertEqual(stored["ts"], self.f.clock.now)
                self.assertEqual(stored["detail"]["ts_given"], ts)

    def test_a_ts_in_the_past_or_slightly_ahead_is_kept(self):
        for index, ts in enumerate([1.0, self.f.clock.now + 60]):
            event_id = "ev-ok-{}".format(index)
            self.jobs.append_worker_events(self.f.buildbox, {"events": [self.event(id=event_id, ts=ts)]})
            self.assertEqual(self.stored(event_id)["ts"], ts)
            self.assertNotIn("ts_given", self.stored(event_id)["detail"])

    def test_forged_kind_with_a_malformed_id_is_still_traced(self):
        for bad_id in ["!!bad", None, 7, "x" * 500]:
            with self.subTest(bad_id=bad_id):
                before = self.f.event_kinds(self.job["id"]).count("access.refused")
                answers = self.jobs.append_worker_events(self.f.buildbox, {"events": [self.event(id=bad_id,
                                                                                                 kind="job.merged")]})
                self.assertEqual(answers[0]["status"], "rejected")
                refusals = [e for e in self.f.events(self.job["id"]) if e["kind"] == "access.refused"]
                self.assertEqual(len(refusals), before + 1)
                self.assertIsNone(refusals[-1]["detail"]["rejected_event_id"])
                self.assertEqual(refusals[-1]["detail"]["rejected_kind"], "job.merged")
        self.assertNotIn("job.merged", self.f.event_kinds(self.job["id"]))

    def test_events_list_must_be_present(self):
        self.assertServiceError(400, "invalid_field", self.jobs.append_worker_events, self.f.buildbox, {"events": "x"})


class EventReadTests(JobTestCase):
    def test_after_job_and_limit_filter_the_trace(self):
        first = self.f.add_job()
        second = self.f.add_job()
        everything = self.f.events()
        self.assertEqual([e["seq"] for e in everything], sorted(e["seq"] for e in everything))
        after_first = self.jobs.read_events(after=everything[0]["seq"], job_id=None, limit=100)
        self.assertEqual([e["job_id"] for e in after_first], [second["id"]])
        self.assertEqual([e["job_id"] for e in self.jobs.read_events(0, first["id"], 100)], [first["id"]])
        self.assertEqual(len(self.jobs.read_events(0, None, 1)), 1)


class TranscriptTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()
        claimed = self.jobs.claim(self.f.buildbox)["job"]
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A, "branch": claimed["branch"]})

    def test_store_returns_attempt_round_size_and_digest(self):
        stored = self.jobs.store_transcript(self.f.buildbox, self.job["id"], SESSION_A, 0, b'{"a":1}\n')
        self.assertEqual((stored["attempt"], stored["round"], stored["bytes"]), (1, 0, 8))
        self.assertRegex(stored["sha256"], r"^[0-9a-f]{64}$")
        self.assertIn("transcript.stored", self.f.event_kinds(self.job["id"]))

    def test_same_bytes_again_is_accepted_without_a_second_event(self):
        self.jobs.store_transcript(self.f.buildbox, self.job["id"], SESSION_A, 0, b"x\n")
        self.jobs.store_transcript(self.f.buildbox, self.job["id"], SESSION_A, 0, b"x\n")
        self.assertEqual(self.f.event_kinds(self.job["id"]).count("transcript.stored"), 1)

    def test_different_bytes_for_a_stored_round_is_409(self):
        self.jobs.store_transcript(self.f.buildbox, self.job["id"], SESSION_A, 0, b"x\n")
        self.assertServiceError(409, "transcript_conflict", self.jobs.store_transcript, self.f.buildbox,
                                self.job["id"], SESSION_A, 0, b"y\n")
        self.assertEqual(self.jobs.read_transcript(self.job["id"], None, None), b"x\n")

    def test_another_session_is_409(self):
        self.assertServiceError(409, "session_mismatch", self.jobs.store_transcript, self.f.buildbox,
                                self.job["id"], SESSION_B, 0, b"x\n")

    def test_a_round_not_yet_reached_is_409(self):
        self.assertServiceError(409, "round_not_reached", self.jobs.store_transcript, self.f.buildbox,
                                self.job["id"], SESSION_A, 1, b"x\n")

    def test_list_and_fetch_latest_and_by_round(self):
        self.jobs.store_transcript(self.f.buildbox, self.job["id"], SESSION_A, 0, b"round0\n")
        self.f.hand_in(self.f.buildbox, self.job["id"])
        self.jobs.send_back(self.f.approver, self.job["id"], {"note": "again"})
        self.jobs.claim(self.f.buildbox)
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A,
                                                          "branch": "lightkeeper/{}-1".format(self.job["id"])})
        self.jobs.store_transcript(self.f.buildbox, self.job["id"], SESSION_A, 1, b"round1\n")
        listed = self.jobs.list_transcripts(self.job["id"])
        self.assertEqual([(t["attempt"], t["round"], t["session_id"]) for t in listed],
                         [(1, 0, SESSION_A), (1, 1, SESSION_A)])
        self.assertEqual(self.jobs.read_transcript(self.job["id"], None, None), b"round1\n")
        self.assertEqual(self.jobs.read_transcript(self.job["id"], 1, 0), b"round0\n")

    def test_fetch_with_nothing_stored_is_404(self):
        self.assertServiceError(404, "transcript_not_found", self.jobs.read_transcript, self.job["id"], None, None)

    def test_transcript_is_stored_under_job_attempt_and_round(self):
        import os
        self.jobs.store_transcript(self.f.buildbox, self.job["id"], SESSION_A, 0, b"x\n")
        path = os.path.join(self.f.state_dir, "transcripts", self.job["id"], "a1-r0.jsonl")
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), b"x\n")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)


class AbandonedAttemptTranscriptTests(JobTestCase):
    """SPEC, The API: a transcript may be uploaded in any status by the machine that ran that
    session. A requeue must not throw away the record of the attempt it abandoned."""

    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()
        claimed = self.jobs.claim(self.f.buildbox)["job"]
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A, "branch": claimed["branch"]})
        self.f.clock.advance(61)  # the running job stalls
        self.jobs.requeue(self.f.approver, self.job["id"])

    def test_the_old_machine_uploads_the_abandoned_attempts_transcript_under_that_attempt(self):
        stored = self.jobs.store_transcript(self.f.buildbox, self.job["id"], SESSION_A, 0, b"attempt one\n")
        self.assertEqual((stored["attempt"], stored["round"]), (1, 0))
        self.assertEqual([(t["attempt"], t["round"], t["session_id"]) for t in self.jobs.list_transcripts(self.job["id"])],
                         [(1, 0, SESSION_A)])
        self.assertEqual(self.jobs.read_transcript(self.job["id"], 1, 0), b"attempt one\n")
        stored_event = [e for e in self.f.events(self.job["id"]) if e["kind"] == "transcript.stored"][-1]
        self.assertEqual((stored_event["attempt"], stored_event["round"], stored_event["machine"]), (1, 0, "buildbox"))

    def test_the_abandoned_upload_still_lands_under_attempt_1_once_another_machine_runs_attempt_2(self):
        self.jobs.heartbeat(self.f.desk, {"state": "ready", "repos": [REPO]})
        claimed = self.jobs.claim(self.f.desk)["job"]
        self.jobs.start(self.f.desk, self.job["id"], {"session_id": SESSION_B, "branch": claimed["branch"]})
        self.assertEqual(self.jobs.store_transcript(self.f.buildbox, self.job["id"], SESSION_A, 0, b"a1\n")["attempt"], 1)
        self.assertEqual(self.jobs.store_transcript(self.f.desk, self.job["id"], SESSION_B, 0, b"a2\n")["attempt"], 2)
        self.assertEqual(self.jobs.read_transcript(self.job["id"], 1, 0), b"a1\n")
        self.assertEqual(self.jobs.read_transcript(self.job["id"], 2, 0), b"a2\n")

    def test_no_other_machine_may_upload_the_abandoned_session(self):
        self.assertServiceError(403, "not_job_owner", self.jobs.store_transcript, self.f.desk,
                                self.job["id"], SESSION_A, 0, b"x\n")
        self.jobs.heartbeat(self.f.desk, {"state": "ready", "repos": [REPO]})
        claimed = self.jobs.claim(self.f.desk)["job"]
        self.jobs.start(self.f.desk, self.job["id"], {"session_id": SESSION_B, "branch": claimed["branch"]})
        self.assertServiceError(409, "session_mismatch", self.jobs.store_transcript, self.f.desk,
                                self.job["id"], SESSION_A, 0, b"x\n")
        self.assertEqual(self.jobs.list_transcripts(self.job["id"]), [])

    def test_a_round_the_abandoned_attempt_never_reached_is_409(self):
        self.assertServiceError(409, "round_not_reached", self.jobs.store_transcript, self.f.buildbox,
                                self.job["id"], SESSION_A, 1, b"x\n")


class LateWorkerEventStampTests(JobTestCase):
    """Late events from an outbox are filed under the attempt and round of this machine's
    claim, not under whatever the job moved on to before they arrived."""

    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()

    def post(self, worker, event_id):
        answers = self.jobs.append_worker_events(worker, {"events": [
            {"id": event_id, "ts": self.f.clock.now, "job_id": self.job["id"], "kind": "worker.cleaned_up",
             "summary": "late", "detail": {}}]})
        self.assertEqual(answers[0]["status"], "accepted")
        return [e for e in self.f.events(self.job["id"]) if e["id"] == event_id][0]

    def test_events_arriving_after_a_requeue_keep_the_abandoned_attempt(self):
        claimed = self.jobs.claim(self.f.buildbox)["job"]
        self.jobs.start(self.f.buildbox, self.job["id"], {"session_id": SESSION_A, "branch": claimed["branch"]})
        self.f.clock.advance(61)
        self.assertEqual(self.jobs.requeue(self.f.approver, self.job["id"])["attempt"], 2)
        stored = self.post(self.f.buildbox, "ev-late-1")
        self.assertEqual((stored["attempt"], stored["round"]), (1, 0))

    def test_events_arriving_after_a_send_back_keep_the_round_they_happened_in(self):
        self.f.run_to_review(self.f.buildbox, self.job["id"])
        self.assertEqual(self.jobs.send_back(self.f.approver, self.job["id"], {"note": "more"})["round"], 1)
        stored = self.post(self.f.buildbox, "ev-late-2")
        self.assertEqual((stored["attempt"], stored["round"]), (1, 0))
        self.jobs.claim(self.f.buildbox)
        self.assertEqual(self.post(self.f.buildbox, "ev-now")["round"], 1)


class BranchDeletionOnCloseTests(JobTestCase):
    """Closing a pull request on reject, requeue or cancel also deletes its branch."""

    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.job = self.f.add_released_job()
        self.pr_url = "https://github.com/{}/pull/7".format(REPO)
        self.branch = "lightkeeper/{}-1".format(self.job["id"])

    def closed_event(self):
        return [e for e in self.f.events(self.job["id"]) if e["kind"].startswith("job.pr_close")][-1]

    def test_reject_closes_the_pull_request_and_deletes_its_branch(self):
        self.f.run_to_pull_request(self.f.buildbox, self.job["id"])
        self.jobs.reject(self.f.approver, self.job["id"], {"note": "no"})
        self.assertEqual([call[3] for call in self.f.host.calls_named("close")], [True])
        event = self.closed_event()
        self.assertEqual(event["kind"], "job.pr_closed")
        self.assertEqual((event["detail"]["branch"], event["detail"]["branch_deleted"]), (self.branch, True))
        self.assertIn("deleted", event["summary"])
        self.assertIn(self.branch, event["summary"])

    def test_the_branch_is_kept_when_config_turns_deletion_off(self):
        fixture = ServiceFixture({"delete_branch_on_close": False})
        self.addCleanup(fixture.cleanup)
        fixture.jobs.heartbeat(fixture.buildbox, {"state": "ready", "repos": [REPO]})
        job = fixture.add_released_job()
        fixture.run_to_pull_request(fixture.buildbox, job["id"])
        fixture.jobs.reject(fixture.approver, job["id"], {})
        self.assertEqual([call[3] for call in fixture.host.calls_named("close")], [False])
        event = [e for e in fixture.events(job["id"]) if e["kind"] == "job.pr_closed"][-1]
        self.assertEqual(event["detail"]["branch_deleted"], False)
        self.assertNotIn("deleted", event["summary"])

    def test_a_pull_request_whose_head_is_not_the_jobs_branch_is_never_closed(self):
        # A worker may only report a URL inside the job's repo. If it named someone else's pull
        # request, reject must not close it, let alone delete that person's branch.
        self.f.run_to_pull_request(self.f.buildbox, self.job["id"])
        self.f.host.add(self.pr_url, "another-feature", SHA_1)
        self.jobs.reject(self.f.approver, self.job["id"], {})
        self.assertEqual(self.f.host.calls_named("close"), [])
        event = self.closed_event()
        self.assertEqual(event["kind"], "job.pr_close_failed")
        self.assertIn("another-feature", event["detail"]["reason"])

    def test_a_close_that_landed_but_whose_branch_delete_failed_is_recorded_as_closed_with_the_branch_kept(self):
        self.f.run_to_pull_request(self.f.buildbox, self.job["id"])
        self.f.host.fail_branch_delete_after_close_with = "could not delete branch"
        self.jobs.reject(self.f.approver, self.job["id"], {})
        event = self.closed_event()
        self.assertEqual(event["kind"], "job.pr_closed")
        self.assertEqual(event["detail"]["branch_deleted"], False)
        self.assertIn("could not delete branch", event["detail"]["branch_delete_error"])
        self.assertIn("not deleted", event["summary"])

    def test_a_fork_pull_request_is_not_closed(self):
        self.f.run_to_pull_request(self.f.buildbox, self.job["id"])
        self.f.host.add(self.pr_url, self.branch, SHA_1, cross_repository=True)
        self.jobs.reject(self.f.approver, self.job["id"], {})
        self.assertEqual(self.f.host.calls_named("close"), [])
        self.assertEqual(self.closed_event()["kind"], "job.pr_close_failed")


FORK = "forker/demo"


class ForkTests(JobTestCase):
    """A repo listed in `forks` has its agents push to that fork, and its pull requests come
    from there."""

    config_overrides = {"forks": {REPO: FORK}}

    def setUp(self):
        super().setUp()
        self.heartbeat_both(buildbox_repos=(REPO, OTHER_REPO), desk_repos=())
        self.pr_url = "https://github.com/{}/pull/7".format(REPO)

    def review(self, **fields):
        job = self.f.add_released_job(**fields)
        self.f.run_to_pull_request(self.f.buildbox, job["id"])
        branch = "lightkeeper/{}-1".format(job["id"])
        self.f.host.add(self.pr_url, branch, SHA_1, cross_repository=True, head_repo=FORK)
        return job, branch

    def events_of(self, job, kind):
        return [e for e in self.f.events(job["id"]) if e["kind"] == kind]

    def test_accepting_gives_the_job_the_fork_its_repo_pushes_to(self):
        job = self.f.add_released_job()
        self.assertIsNone(self.f.run_to_review(self.f.buildbox, job["id"])["head_repo"])
        self.assertEqual(self.f.accept(job["id"])["head_repo"], FORK)

    def test_the_fork_is_found_whatever_the_case_the_job_wrote_its_repo_in(self):
        job = self.f.add_released_job(repo=REPO.upper())
        self.f.run_to_review(self.f.buildbox, job["id"])
        self.assertEqual(self.f.accept(job["id"])["head_repo"], FORK)

    def test_a_repo_without_a_fork_pushes_to_itself(self):
        job = self.f.add_released_job(repo=OTHER_REPO)
        self.f.run_to_review(self.f.buildbox, job["id"])
        self.assertIsNone(self.f.accept(job["id"])["head_repo"])

    def test_a_branch_in_your_own_repo_needs_no_fork(self):
        job = self.f.add_released_job()
        self.f.run_to_review(self.f.buildbox, job["id"])
        self.assertIsNone(self.f.accept(job["id"], "branch")["head_repo"])

    def test_a_pull_request_from_the_jobs_fork_is_merged_and_its_branch_deleted_in_the_fork(self):
        job, branch = self.review()
        self.assertEqual(self.f.press_merge(self.f.approver, job["id"], {})["status"], "merged")
        # gh skips a fork's branch, so the service deletes it there itself.
        self.assertEqual([call[4] for call in self.f.host.calls_named("merge")], [False])
        self.assertEqual(self.f.host.calls_named("delete_branch"), [("delete_branch", FORK, branch)])
        merged = self.events_of(job, "job.merged")[0]
        self.assertEqual((merged["detail"]["head_repo"], merged["detail"]["branch_deleted"]), (FORK, True))

    def test_a_fork_branch_that_cannot_be_deleted_leaves_the_job_merged_and_says_so(self):
        job, _ = self.review()
        self.f.host.fail_delete_branch_with = "HTTP 422"
        self.assertEqual(self.f.press_merge(self.f.approver, job["id"], {})["status"], "merged")
        merged = self.events_of(job, "job.merged")[0]
        self.assertEqual(merged["detail"]["branch_deleted"], False)
        self.assertIn("HTTP 422", merged["detail"]["branch_delete_error"])

    def test_a_pull_request_from_another_fork_is_not_merged(self):
        job, branch = self.review()
        self.f.host.add(self.pr_url, branch, SHA_1, cross_repository=True, head_repo="someone/demo")
        error = self.assertServiceError(502, "merge_failed", self.f.press_merge, self.f.approver, job["id"], {})
        self.assertIn("someone/demo", error.details["reason"])
        self.assertEqual(self.f.host.calls_named("merge"), [])

    def test_a_same_repo_pull_request_is_not_merged_for_a_job_given_a_fork(self):
        job, branch = self.review()
        self.f.host.add(self.pr_url, branch, SHA_1)
        self.assertServiceError(502, "merge_failed", self.f.press_merge, self.f.approver, job["id"], {})
        self.assertEqual(self.f.host.calls_named("merge"), [])

    def test_the_fork_compares_case_blind(self):
        job, branch = self.review()
        self.f.host.add(self.pr_url, branch, SHA_1, cross_repository=True, head_repo=FORK.upper())
        self.assertEqual(self.f.press_merge(self.f.approver, job["id"], {})["status"], "merged")

    def test_reject_closes_the_fork_pull_request_and_deletes_the_branch_in_the_fork(self):
        job, branch = self.review()
        self.jobs.reject(self.f.approver, job["id"], {"note": "no"})
        self.assertEqual([call[3] for call in self.f.host.calls_named("close")], [False])
        self.assertEqual(self.f.host.calls_named("delete_branch"), [("delete_branch", FORK, branch)])
        closed = self.events_of(job, "job.pr_closed")[0]
        self.assertEqual(closed["detail"]["branch_deleted"], True)
        self.assertIn("deleted", closed["summary"])

    def test_a_pull_request_from_another_fork_is_never_closed(self):
        job, branch = self.review()
        self.f.host.add(self.pr_url, branch, SHA_1, cross_repository=True, head_repo="someone/demo")
        self.jobs.reject(self.f.approver, job["id"], {})
        self.assertEqual(self.f.host.calls_named("close"), [])
        self.assertEqual(self.events_of(job, "job.pr_close_failed")[0]["kind"], "job.pr_close_failed")

    def test_a_resumed_round_keeps_its_fork(self):
        job, _ = self.review()
        self.jobs.send_back(self.f.approver, job["id"], {"note": "More tests."})
        self.f.config["forks"] = {}
        self.assertEqual(self.jobs.claim(self.f.buildbox)["job"]["head_repo"], FORK)

    def test_a_requeued_attempt_takes_the_fork_the_config_names_then(self):
        job, _ = self.review()
        self.jobs.reject(self.f.approver, job["id"], {})
        self.f.config["forks"] = {}
        self.assertIsNone(self.jobs.requeue(self.f.approver, job["id"])["head_repo"])
        self.f.run_to_review(self.f.buildbox, job["id"], head_sha=SHA_2)
        self.assertIsNone(self.f.accept(job["id"])["head_repo"])


class MergeTargetTests(JobTestCase):
    """Approve merges only a same-repo pull request into the base the job named."""

    def setUp(self):
        super().setUp()
        self.heartbeat_both()
        self.pr_url = "https://github.com/{}/pull/7".format(REPO)

    def review(self, **fields):
        job = self.f.add_released_job(**fields)
        self.f.run_to_pull_request(self.f.buildbox, job["id"])
        return job

    def test_a_pull_request_from_a_fork_is_not_merged(self):
        job = self.review()
        self.f.host.add(self.pr_url, "lightkeeper/{}-1".format(job["id"]), SHA_1, cross_repository=True)
        error = self.assertServiceError(502, "merge_failed", self.f.press_merge, self.f.approver, job["id"], {})
        self.assertIn("fork", error.details["reason"])
        self.assertEqual(self.f.host.calls_named("merge"), [])

    def test_a_pull_request_into_another_base_than_the_job_named_is_not_merged(self):
        job = self.review(base_branch="release")
        self.f.host.add(self.pr_url, "lightkeeper/{}-1".format(job["id"]), SHA_1, base_branch="main")
        self.f.jobs.config["fixes"]["automatic"] = False  # the branch is put right by hand here
        error = self.assertServiceError(502, "merge_failed", self.f.press_merge, self.f.approver, job["id"], {})
        self.assertIn("release", error.details["reason"])
        self.assertEqual(self.f.host.calls_named("merge"), [])
        self.f.host.add(self.pr_url, "lightkeeper/{}-1".format(job["id"]), SHA_1, base_branch="release")
        self.assertEqual(self.f.press_merge(self.f.approver, job["id"], {})["status"], "merged")

    def test_with_no_base_branch_the_pull_request_must_target_the_repo_default(self):
        job = self.review()
        self.f.jobs.config["fixes"]["automatic"] = False  # the branch is put right by hand here
        self.f.host.default_branches[REPO.lower()] = "trunk"
        self.f.host.add(self.pr_url, "lightkeeper/{}-1".format(job["id"]), SHA_1, base_branch="main")
        self.assertServiceError(502, "merge_failed", self.f.press_merge, self.f.approver, job["id"], {})
        self.assertEqual(self.f.host.calls_named("merge"), [])
        self.f.host.add(self.pr_url, "lightkeeper/{}-1".format(job["id"]), SHA_1, base_branch="trunk")
        self.assertEqual(self.f.press_merge(self.f.approver, job["id"], {})["status"], "merged")

    def test_an_unknown_repo_default_refuses_the_merge(self):
        job = self.review()
        self.f.host.fail_default_branch_with = "gh down"
        self.assertServiceError(502, "merge_failed", self.f.press_merge, self.f.approver, job["id"], {})
        self.assertEqual(self.f.host.calls_named("merge"), [])


class HeartbeatTests(JobTestCase):
    def test_heartbeat_with_a_bad_repo_is_400(self):
        self.assertServiceError(400, "invalid_field", self.jobs.heartbeat, self.f.buildbox, {"state": "ready", "repos": ["../x"]})

    def test_workers_show_online_state_from_last_seen(self):
        self.heartbeat_both()
        self.f.clock.advance(31)
        self.jobs.heartbeat(self.f.desk, {"state": "ready", "repos": [REPO]})
        workers = {w["machine"]: w for w in self.jobs.list_workers()}
        self.assertEqual((workers["buildbox"]["online"], workers["desk"]["online"]), (False, True))
        self.assertEqual(workers["desk"]["repos"], [REPO])

    def test_heartbeat_takes_the_machine_from_the_token_not_the_body(self):
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO], "machine": "desk"})
        self.assertEqual([w["machine"] for w in self.jobs.list_workers()], ["buildbox"])


class MachineAboutTests(JobTestCase):
    LOGIN = {"id": "default", "runs": True, "state": "ready", "email": "a@example.com", "checked_at": 5,
             "windows": [{"name": "seven_day", "used": 0.66, "resets_at": 9}]}
    ABOUT = {"logins": [LOGIN, {"id": "work", "state": "expired"}], "claude_version": "2.1.356"}

    def worker(self):
        return self.jobs.list_workers()[0]

    def test_a_machine_that_has_not_said_is_null_and_not_stale(self):
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO]})
        worker = self.worker()
        self.assertEqual((worker["about"], worker["about_at"], worker["about_stale"]), (None, None, False))

    def test_what_a_machine_says_survives_its_next_heartbeat(self):
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO]})
        self.jobs.describe_machine(self.f.buildbox, self.ABOUT)
        self.f.clock.advance(5)
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO]})
        self.assertEqual([(l["id"], l["state"], l["email"]) for l in self.worker()["about"]["logins"]],
                         [("default", "ready", "a@example.com"), ("work", "expired", None)])
        self.assertEqual(self.worker()["repos"], [REPO])

    def test_it_does_not_count_as_a_heartbeat(self):
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO]})
        self.f.clock.advance(31)
        self.jobs.describe_machine(self.f.buildbox, self.ABOUT)
        self.assertFalse(self.worker()["online"])

    def test_a_new_account_replaces_the_old_one(self):
        self.jobs.describe_machine(self.f.buildbox, self.ABOUT)
        self.jobs.describe_machine(self.f.buildbox, {"logins": [{"id": "default", "state": "signed_out"}]})
        self.assertEqual([(l["state"], l["email"]) for l in self.worker()["about"]["logins"]], [("signed_out", None)])

    def test_health_goes_stale_when_the_machine_stops_reporting(self):
        self.jobs.describe_machine(self.f.buildbox, self.ABOUT)
        self.assertFalse(self.worker()["about_stale"])
        self.f.clock.advance(self.jobs.config["worker_about"]["stale_after_seconds"] + 1)
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO]})
        self.assertTrue(self.worker()["about_stale"])

    def test_it_says_which_repos_it_found_and_what_stops_work_in_one(self):
        repo = {"repo": REPO, "path": "/code/demo", "ways": ["branch"], "problem": None}
        empty = {"repo": "local.buildbox/new", "path": "/code/new", "ways": [], "problem": "It has no commits yet."}
        self.jobs.describe_machine(self.f.buildbox, dict(self.ABOUT, repo_facts=[repo, empty], code="a" * 64))
        about = self.jobs.list_workers()[0]["about"]
        self.assertEqual((about["repo_facts"], about["code"]), ([repo, empty], "a" * 64))
        for wrong in ({"ways": ["shout"]}, {"repo": "x"}, {"path": "a\nb"}, {"more": 1}):
            with self.subTest(wrong=wrong), self.assertRaises(ServiceError):
                self.jobs.describe_machine(self.f.buildbox, dict(self.ABOUT, repo_facts=[dict(repo, **wrong)]))

    def test_a_field_it_does_not_know_is_refused_and_nothing_is_stored(self):
        login = self.LOGIN
        for body in ({}, {"logins": "x"}, dict(self.ABOUT, machine="desk"), dict(self.ABOUT, commit="abc"),
                     {"logins": [dict(login, accessToken="sk-x")]}, {"logins": [dict(login, state="maybe")]},
                     {"logins": [login, login]}, {"logins": [dict(login, id="../x")]},
                     {"logins": [dict(login, email="a\nb")]}, {"logins": [dict(login, windows=[{"name": "x"}])]},
                     {"logins": [dict(login, windows=[{"name": "x", "used": 1, "token": "y"}])]}):
            self.assertServiceError(400, "invalid_field", self.jobs.describe_machine, self.f.buildbox, body)
        self.assertEqual(self.jobs.list_workers(), [])

    def test_a_codex_login_is_kept_and_only_its_known_fields_are_taken(self):
        codex = {"state": "not_installed", "email": None, "windows": [{"name": "seven_day", "used": 0.18}]}
        self.jobs.describe_machine(self.f.buildbox, dict(self.ABOUT, codex=codex))
        kept = self.worker()["about"]["codex"]
        self.assertEqual((kept["state"], kept["windows"][0]["used"], kept["plan"]), ("not_installed", 0.18, None))
        for wrong in ({}, "ready", dict(codex, state="maybe"), dict(codex, access_token="x"), dict(codex, id="a")):
            self.assertServiceError(400, "invalid_field", self.jobs.describe_machine, self.f.buildbox,
                                    dict(self.ABOUT, codex=wrong))
        # A Claude login has no such state, and a worker from before Codex says nothing of it.
        self.assertServiceError(400, "invalid_field", self.jobs.describe_machine, self.f.buildbox,
                                {"logins": [dict(self.LOGIN, state="not_installed")]})
        self.jobs.describe_machine(self.f.buildbox, self.ABOUT)
        self.assertIsNone(self.worker()["about"]["codex"])

    def test_the_file_for_tracker_holds_the_machines_that_reported(self):
        self.jobs.heartbeat(self.f.desk, {"state": "ready", "repos": [REPO]})
        self.jobs.describe_machine(self.f.buildbox, self.ABOUT)
        path = os.path.join(self.f.state_dir, "out", "claude-logins.json")
        self.assertIsNone(self.jobs.export_claude_logins())  # no path, no file
        self.jobs.claude_logins_export_path = path
        self.assertIsNone(self.jobs.export_claude_logins())
        with open(path) as handle:
            body = json.load(handle)
        self.assertEqual((body["contract"], body["stale_after_seconds"]), ("lk-claude-logins/1", 900))
        self.assertEqual([(m["machine"], len(m["logins"])) for m in body["machines"]], [("buildbox", 2)])
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_a_file_that_cannot_be_written_is_said_not_raised(self):
        self.jobs.claude_logins_export_path = os.path.join(self.f.state_dir, self.jobs.config["database_file"], "x.json")
        self.assertIn("x.json", self.jobs.export_claude_logins())


if __name__ == "__main__":
    unittest.main()
