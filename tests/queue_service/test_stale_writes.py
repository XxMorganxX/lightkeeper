"""What was asked, read or begun can be out of date by the time its answer is written (SPEC, The states of a job).

Each test lets the other side act in the middle: a source while a job waits or runs, the owner while GitHub is asked,
the service stopping between a decision and what follows from it.
"""
from __future__ import annotations

import dataclasses
import unittest

from queue_service.errors import ServiceError
from tests.queue_service.support import REPO, SESSION_A, SHA_1, SHA_2, ServiceFixture

ALL = {"kinds": ["code", "research", "check", "fix"], "graph_versions": [1, 2, 3]}
REF = "tracker:t-1"
CHECKED = {"graph": {"repos": [REPO]}}


class Stopped(BaseException):
    """The process ends here. Nothing in the service may catch it."""


class StaleWriteCase(unittest.TestCase):
    def setUp(self):
        self.use({})

    def use(self, overrides):
        self.fx = ServiceFixture(overrides)
        self.addCleanup(self.fx.cleanup)
        self.jobs, self.host, self.owner, self.machine = self.fx.jobs, self.fx.host, self.fx.approver, self.fx.buildbox
        self.beat()

    def beat(self):
        self.fx.heartbeat(REPO)

    def approved(self, **fields):
        """A task of a source, and the job that was approved for it."""
        revision = self.fx.offer("t-1", outcome="OLD TEXT", **fields)[REF]
        return self.fx.sources.approve(self.owner, "tracker", "t-1", {"revision": revision, "details": None})["job"]

    def change(self):
        self.fx.offer("t-1", outcome="NEW TEXT")

    def withdraw(self):
        self.fx.sources.withdraw(self.fx.source_key(), "tracker", "t-1")

    def claim(self):
        return self.jobs.claim(self.machine, ALL)["job"]

    def task(self):
        return self.fx.sources.task("tracker", "t-1")["task"]

    def kinds(self, job):
        return self.fx.event_kinds(job["id"])

    def meanwhile(self, act, method="view", after=False):
        """`act` lands while GitHub is asked, once."""
        asked, left = getattr(self.host, method), [act]

        def answer(*given):
            if after:
                result = asked(*given)
            if left:
                left.pop()()
            return result if after else asked(*given)
        setattr(self.host, method, answer)
        self.addCleanup(setattr, self.host, method, asked)

    def stop_when_asked(self, call, method="view"):
        asked = getattr(self.host, method)

        def stop(*_):
            raise Stopped()
        setattr(self.host, method, stop)
        with self.assertRaises(Stopped):
            call()
        setattr(self.host, method, asked)


class ChangedTaskTests(StaleWriteCase):
    def expired_claim(self, meanwhile):
        job = self.approved()
        self.assertEqual(self.claim()["id"], job["id"])
        meanwhile()
        self.fx.clock.advance(self.jobs.config["lease_seconds"] + 1)
        self.beat()
        self.assertIsNone(self.claim())
        job = self.jobs.get_job(job["id"])
        self.assertEqual(job["status"], "cancelled")
        self.assertEqual(self.kinds(job)[-3:], ["job.lease_expired", "job.cancelled", "task_sources.lapsed"])
        self.assertTrue(self.task()["lapsed"])
        return job

    def test_a_claim_that_ran_out_does_not_start_a_task_that_changed(self):
        for overrides in ({}, CHECKED):
            with self.subTest(overrides):
                self.use(overrides)
                self.assertIn("changed", self.expired_claim(self.change)["note"])

    def test_a_claim_that_ran_out_does_not_start_a_task_that_was_withdrawn(self):
        for overrides in ({}, CHECKED):
            with self.subTest(overrides):
                self.use(overrides)
                self.assertEqual(self.expired_claim(self.withdraw)["note"], self.jobs.config["task_sources"]["lapsed"]["withdrawn"]
                                 .replace("{source}", "tracker"))

    def test_a_claim_that_ran_out_waits_again_when_its_task_stands(self):
        job = self.approved()
        self.claim()
        self.fx.clock.advance(self.jobs.config["lease_seconds"] + 1)
        self.beat()
        self.assertEqual(self.claim()["id"], job["id"])

    def test_a_failed_run_is_not_tried_again_on_a_text_that_is_gone(self):
        for meanwhile in (self.change, self.withdraw):
            with self.subTest(meanwhile.__name__):
                self.use({})
                job = self.approved()
                self.jobs.start(self.machine, job["id"], {"session_id": SESSION_A, "branch": self.claim()["branch"]})
                getattr(self, meanwhile.__name__)()
                self.jobs.report(self.machine, job["id"], {"outcome": "failed", "note": "slow", "run": {"failure_mode": "timed_out"}})
                self.assertEqual(self.jobs.get_job(job["id"])["status"], "failed")
                self.assertEqual(self.fx.events(job["id"])[-1]["detail"]["retry_stopped"], self.jobs.config["recovery"]["stopped"]["source"])

    def reviewed(self):
        job = self.approved()
        return self.fx.run_to_review(self.machine, job["id"])

    def test_a_merge_does_not_finish_a_task_that_changed_unless_it_is_named(self):
        for refs, state in ((None, "open"), ([REF], "finished")):
            with self.subTest(refs):
                self.use({})
                job = self.reviewed()
                self.change()
                self.fx.clock.advance(1)
                said = {"refs": refs, "changed_tasks_seen": {REF: self.task()["revision"]}} if refs else {}
                merged = self.fx.accept_and_deliver(self.machine, job["id"], "merge", **said)
                self.assertEqual(self.jobs.get_job(merged["id"])["status"], "merged")
                self.assertEqual(self.task()["state"], state)
                event, = [e for e in self.fx.events(job["id"]) if e["kind"] == "job.merged"]
                self.assertEqual(event["detail"]["refs"], refs or [])

    def test_naming_a_changed_task_needs_the_version_it_has_now(self):
        job = self.reviewed()
        self.change()
        read = self.task()["revision"]
        self.fx.offer("t-1", outcome="NEWER TEXT")  # while you were reading the one before
        for said in ({}, {"changed_tasks_seen": {REF: read}}):
            with self.assertRaises(ServiceError) as caught:
                self.fx.accept(job["id"], "merge", refs=[REF], **said)
            self.assertEqual(caught.exception.code, "changed_tasks_not_seen")
        now = {REF: self.task()["revision"]}
        self.fx.accept(job["id"], "merge", refs=[REF], changed_tasks_seen=now)
        self.assertEqual(self.fx.events(job["id"])[-1]["detail"]["changed_tasks_seen"], now)

    def test_a_task_named_at_the_press_that_changes_before_the_merge_lands_stays_open(self):
        job = self.reviewed()
        self.fx.accept(job["id"], "merge", refs=[REF])
        self.fx.clock.advance(1)
        self.change()
        self.fx.deliver(self.machine, job["id"])
        self.assertEqual((self.jobs.get_job(job["id"])["status"], self.task()["state"]), ("merged", "open"))

    def test_a_merge_noticed_on_github_leaves_a_changed_task_open(self):
        job = self.reviewed()
        job = self.fx.accept_and_deliver(self.machine, job["id"])
        self.change()
        self.host.pull_requests[job["pr_url"]] = dataclasses.replace(self.host.pull_requests[job["pr_url"]], state="merged")
        self.assertEqual(self.jobs.notice_merges(), 1)
        self.assertEqual((self.jobs.get_job(job["id"])["status"], self.task()["state"]), ("merged", "open"))

    def test_unchecked_work_says_which_of_its_tasks_changed(self):
        job = self.reviewed()
        listed = lambda: self.jobs.list_jobs()[0].get("changed_tasks")  # noqa: E731
        self.assertEqual((listed(), self.jobs.get_job(job["id"])["changed_tasks"]), ({}, {}))
        self.change()
        now = {REF: self.task()["revision"]}
        self.assertEqual((listed(), self.jobs.get_job(job["id"])["changed_tasks"]), (now, now))

    def test_work_that_can_be_started_over_says_which_of_its_tasks_changed(self):
        job = self.reviewed()
        self.jobs.reject(self.fx.approver, job["id"], {})
        self.assertEqual(self.jobs.get_job(job["id"])["changed_tasks"], {})
        self.change()
        now = {REF: self.task()["revision"]}
        self.assertEqual((self.jobs.get_job(job["id"])["changed_tasks"], self.jobs.list_jobs()[0]["changed_tasks"]), (now, now))


class WhileGitHubIsAskedTests(StaleWriteCase):
    def failed_merge(self):
        job = self.fx.run_to_pull_request(self.machine, self.fx.add_released_job()["id"])
        self.host.fail_merge_with = "gh exited 1: 1 review requesting changes"
        with self.assertRaises(ServiceError):
            self.fx.press_merge(self.owner, job["id"])
        self.host.fail_merge_with = None
        return job

    def hand_over(self, job):
        before = self.kinds(job).count("job.merge_failed")
        answer = self.jobs.start_fix(self.owner, {"job_ids": [job["id"]]})
        self.assertEqual((answer["jobs"], len(answer["left_out"])), ([], 1))
        self.assertEqual(self.kinds(job).count("job.merge_failed"), before)
        return self.jobs.get_job(job["id"])["status"]

    def test_a_reject_while_a_hand_over_asks_stays_a_reject(self):
        job = self.failed_merge()
        self.meanwhile(lambda: self.jobs.reject(self.owner, job["id"], {}))
        self.assertEqual(self.hand_over(job), "rejected")

    def test_a_merge_while_a_hand_over_asks_stays_merged(self):
        job = self.failed_merge()
        self.meanwhile(lambda: self.fx.press_merge(self.owner, job["id"]))
        self.assertEqual(self.hand_over(job), "merged")

    def test_a_round_sent_back_while_a_hand_over_asks_goes_on(self):
        job = self.failed_merge()
        moved = dataclasses.replace(self.host.pull_requests[job["pr_url"]], head_sha="9" * 40)

        def act():
            self.jobs.send_back(self.owner, job["id"], {"note": "Do it again"})
            self.host.pull_requests[job["pr_url"]] = moved
        self.meanwhile(act)
        self.assertEqual(self.hand_over(job), "changes_requested")

    def test_a_merge_is_counted_as_noticed_only_when_it_was_written(self):
        job = self.fx.run_to_pull_request(self.machine, self.fx.add_released_job()["id"])
        self.host.pull_requests[job["pr_url"]] = dataclasses.replace(self.host.pull_requests[job["pr_url"]], state="merged")
        self.meanwhile(lambda: self.jobs.reject(self.owner, job["id"], {}))
        self.assertEqual(self.jobs.notice_merges(), 0)
        self.assertEqual(self.jobs.get_job(job["id"])["status"], "rejected")

    def second_round(self):
        job = self.fx.run_to_pull_request(self.machine, self.fx.add_released_job()["id"])
        self.jobs.send_back(self.owner, job["id"], {"note": "Do it again"})
        self.fx.run_to_review(self.machine, job["id"], SESSION_A, SHA_2)
        return job

    def test_github_that_still_shows_the_round_before_moves_nothing(self):
        job = self.second_round()
        shown = self.host.pull_requests[job["pr_url"]]
        caught_up = []

        def lag():
            caught_up.append(self.host.pull_requests[job["pr_url"]])
            self.host.pull_requests[job["pr_url"]] = shown
        self.meanwhile(lag)
        self.fx.accept_and_deliver(self.machine, job["id"], "merge")
        now = self.jobs.get_job(job["id"])
        self.assertEqual((now["status"], now["head_sha"], now["delivered_sha"]), ("pr_open", SHA_2, SHA_2))
        self.assertNotIn("job.head_moved", self.kinds(job))
        self.assertIn("still shows", self.fx.events(job["id"])[-1]["detail"]["reason"])
        self.host.pull_requests[job["pr_url"]], = caught_up
        self.assertEqual(self.fx.press_merge(self.owner, job["id"])["status"], "merged")

    def test_a_commit_from_elsewhere_still_moves_the_head(self):
        job = self.second_round()
        self.meanwhile(lambda: self.host.pull_requests.update({job["pr_url"]: dataclasses.replace(
            self.host.pull_requests[job["pr_url"]], head_sha="9" * 40)}))
        self.fx.accept_and_deliver(self.machine, job["id"], "merge")
        self.assertEqual(self.jobs.get_job(job["id"])["head_sha"], "9" * 40)
        self.assertIn("job.head_moved", self.kinds(job))


class StoppedBeforeTheCloseTests(StaleWriteCase):
    def open_job(self):
        return self.fx.run_to_pull_request(self.machine, self.fx.add_released_job()["id"])

    def closed(self, job):
        return [event for event in self.fx.events(job["id"]) if event["kind"] == "job.pr_closed"]

    def settled_once(self, job, attempt=1):
        self.assertEqual(self.jobs.settle_closing_pull_requests(), 1)
        self.assertEqual(self.host.pull_requests[job["pr_url"]].state, "closed")
        event, = self.closed(job)
        self.assertEqual((event["actor"], event["attempt"], event["detail"]["pr_url"]), ("service", attempt, job["pr_url"]))
        asked = len(self.host.calls)
        self.assertEqual(self.jobs.settle_closing_pull_requests(), 0)
        self.assertEqual(len(self.host.calls), asked)

    def test_a_reject_closes_its_pull_request_at_the_next_start(self):
        job = self.open_job()
        self.stop_when_asked(lambda: self.jobs.reject(self.owner, job["id"], {"note": "No"}))
        self.assertEqual((self.jobs.get_job(job["id"])["status"], self.closed(job)), ("rejected", []))
        self.settled_once(job)

    def test_a_requeue_closes_the_pull_request_it_gave_up(self):
        job = self.open_job()
        self.jobs.send_back(self.owner, job["id"], {"note": "Again"})
        self.stop_when_asked(lambda: self.jobs.reject(self.owner, self.sent_and_back(job), {}))
        self.stop_when_asked(lambda: self.jobs.requeue(self.owner, job["id"]))
        self.assertIsNone(self.jobs.get_job(job["id"])["pr_url"])
        self.settled_once(job)

    def sent_and_back(self, job):
        self.fx.run_to_review(self.machine, job["id"], SESSION_A, SHA_2)
        return job["id"]

    def test_a_close_that_landed_before_the_stop_is_recorded_and_not_done_again(self):
        job = self.open_job()
        close = self.host.close

        def close_and_stop(*given):
            close(*given)
            raise Stopped()
        self.host.close = close_and_stop
        with self.assertRaises(Stopped):
            self.jobs.reject(self.owner, job["id"], {})
        self.host.close = close
        self.settled_once(job)
        self.assertEqual(len(self.host.calls_named("close")), 1)

    def test_a_close_that_was_done_or_failed_is_not_asked_about_again(self):
        for failure in (None, "gh exited 1: no"):
            with self.subTest(failure):
                self.use({})
                job = self.open_job()
                self.host.fail_close_with = failure
                self.jobs.reject(self.owner, job["id"], {})
                self.assertEqual(self.jobs.settle_closing_pull_requests(), 0)


if __name__ == "__main__":
    unittest.main()
