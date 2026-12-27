"""Results and what is done with an accepted one, on the service's side (SPEC, Results and delivery)."""
from __future__ import annotations

import copy
import dataclasses
import unittest

from queue_service import deliveries, results
from queue_service.api import ROUTES
from queue_service.errors import ServiceError
from queue_service.keys import APPROVER, READER
from tests.queue_service.support import BASE_SHA, REPO, SESSION_A, SHA_1, SHA_2, ServiceFixture, result_of

BOTH = ["branch", "pull_request"]
LOCAL = "local.buildbox/notes"


class DeliveryTestCase(unittest.TestCase):
    config_overrides = None

    def setUp(self):
        self.f = ServiceFixture(self.config_overrides)
        self.addCleanup(self.f.cleanup)
        self.jobs = self.f.jobs
        self.beat({REPO: BOTH})

    def beat(self, ways=None, worker=None, repos=(REPO,)):
        body = {"state": "ready", "repos": list(repos)}
        self.jobs.heartbeat(worker or self.f.buildbox, dict(body, deliveries=ways) if ways is not None else body)

    def refused(self, code, call, *given):
        with self.assertRaises(ServiceError) as raised:
            call(*given)
        self.assertEqual(raised.exception.code, code)
        return raised.exception

    def ready(self, **fields):
        job = self.f.add_released_job(**fields)
        return self.f.run_to_review(self.f.buildbox, job["id"])

    def accept(self, job, how="pull_request", caller=None, **fields):
        return deliveries.accept(self.jobs, caller or self.f.approver, job["id"], dict({"head_sha": job["head_sha"], "how": how}, **fields))

    def claim(self, worker=None):
        return deliveries.claim(self.jobs, worker or self.f.buildbox)["delivery"]

    def report(self, job, worker=None, **fields):
        return deliveries.report(self.jobs, worker or self.f.buildbox, job["id"], dict({"head_sha": job["head_sha"]}, **fields))

    def failed(self, job, problem="origin_silent"):
        return self.report(job, outcome="failed", problem=problem, reason="GitHub did not answer")

    def last(self, job):
        return self.f.events(job["id"])[-1]


class ResultTests(DeliveryTestCase):
    def running(self):
        job = self.f.add_released_job()
        branch = self.jobs.claim(self.f.buildbox)["job"]["branch"]
        return self.jobs.start(self.f.buildbox, job["id"], {"session_id": SESSION_A, "branch": branch})

    def put(self, job, body, worker=None):
        return results.put(self.jobs, worker or self.f.buildbox, job["id"], body)

    def test_a_result_sent_twice_is_stored_once(self):
        job = self.running()
        self.assertEqual(self.put(job, result_of(job)), self.put(job, result_of(job)))
        self.assertEqual(self.f.event_kinds(job["id"]).count("run.result_stored"), 1)

    def test_the_trace_names_the_commit_that_was_stored(self):
        job = self.running()
        body = result_of(job)
        self.put(job, body)
        self.assertIn("The result %s of" % body["head_sha"][:12], self.last(job)["summary"])

    def test_another_result_for_the_same_commit_is_refused(self):
        job = self.running()
        self.put(job, result_of(job))
        self.refused("result_conflict", self.put, job, result_of(job, diff="+something else\n"))

    def test_only_the_machine_that_runs_the_job_hands_in_its_result(self):
        job = self.running()
        self.refused("not_job_owner", self.put, job, result_of(job), self.f.desk)

    def test_a_result_is_taken_only_for_the_round_that_runs(self):
        job = self.running()
        self.refused("stale_run", self.put, job, result_of(job, round=1))
        self.f.hand_in(self.f.buildbox, job["id"])
        self.refused("wrong_state", self.put, job, result_of(job, SHA_2))

    def test_a_body_in_another_shape_is_refused(self):
        job, good = self.running(), result_of(self.jobs.list_jobs()[0])
        for name in results.FIELDS:
            less = copy.deepcopy(good)
            del less[name]
            self.refused("missing_field", self.put, job, less)
        for wrong in ({"extra": 1}, {"head_sha": "main"}, {"base_sha": "--all"}, {"base_branch": "-x"}, {"title": "a\nb"},
                      {"files": [{"path": "a"}]}, {"files": [{"path": "a", "added": -1, "removed": 0}]},
                      {"files": [{"path": "a", "added": 1, "removed": 0}] * 2001}, {"remaining": "none"}, {"diff": None},
                      {"diff_truncated": "no"}, {"sensitive_paths": [""]}, {"summary": "x" * 20001}):
            with self.subTest(wrong=str(wrong)[:60]):
                self.refused("invalid_field", self.put, job, dict(good, **wrong))

    def test_a_binary_file_has_no_line_counts(self):
        job = self.running()
        self.put(job, result_of(job, files=[{"path": "logo.png", "added": None, "removed": None}]))

    def test_the_result_is_read_by_its_commit_with_what_accepting_can_do(self):
        job = self.ready()
        read = deliveries.read_result(self.jobs, job["id"], None)
        self.assertEqual((read["result"]["head_sha"], read["result"]["diff"], read["current"], read["branch"]),
                         (SHA_1, "+new line\n", True, job["branch"]))
        self.assertEqual([(way["how"], way["ok"]) for way in read["ways"]], [("branch", True), ("pull_request", True), ("merge", True)])
        self.refused("no_result", deliveries.read_result, self.jobs, job["id"], SHA_2)

    def test_an_earlier_result_can_still_be_read_and_offers_nothing(self):
        job = self.ready()
        self.jobs.send_back(self.f.approver, job["id"], {"note": "More."})
        branch = self.jobs.claim(self.f.buildbox)["job"]["branch"]
        self.jobs.start(self.f.buildbox, job["id"], {"session_id": SESSION_A, "branch": branch})
        self.f.hand_in(self.f.buildbox, job["id"], SHA_2)
        read = deliveries.read_result(self.jobs, job["id"], SHA_1)
        self.assertEqual((read["current"], read["ways"], read["result"]["round"]), (False, [], 0))


class WaysTests(DeliveryTestCase):
    def reason(self, job, how):
        return next(way["reason"] for way in deliveries.read_result(self.jobs, job["id"], None)["ways"] if way["how"] == how)

    def test_the_job_says_what_can_be_done_with_it(self):
        job = self.ready()
        self.assertEqual(job["can_deliver"], ["branch", "pull_request", "merge"])
        self.assertEqual(self.accept(job)["can_deliver"], [])

    def test_a_machine_that_did_not_say_so_can_deliver_nothing(self):
        self.beat()
        self.assertEqual(self.ready()["can_deliver"], [])

    def test_without_a_signed_in_gh_there_is_only_a_branch(self):
        self.beat({REPO: ["branch"]})
        job = self.ready()
        self.assertEqual(job["can_deliver"], ["branch"])
        self.assertIn("cannot open pull requests", self.reason(job, "pull_request"))
        self.assertIn("cannot open pull requests", self.refused("cannot_deliver", self.accept, job).details["reason"])

    def test_a_host_that_cannot_merge_does_not_offer_it(self):
        self.f.host.signed_in = False
        self.f.clock.advance(301)
        self.beat({REPO: BOTH})
        job = self.ready()  # asked beside a read, which does not wait for it
        self.assertEqual(self.jobs.get_job(job["id"])["can_deliver"], BOTH)
        self.assertIn("The host", self.reason(job, "merge"))

    def test_a_repo_that_is_not_on_github_offers_a_branch(self):
        self.beat({LOCAL: BOTH}, repos=(LOCAL,))
        job = self.ready(repo=LOCAL)
        self.assertEqual(job["can_deliver"], ["branch"])
        self.assertEqual(self.reason(job, "pull_request"), "This repo is not on GitHub.")

    def test_a_local_repo_belongs_to_its_own_machine(self):
        self.beat({LOCAL: ["branch"]}, self.f.desk, (LOCAL, REPO))
        self.assertEqual([w["repos"] for w in self.jobs.list_workers() if w["machine"] == "desk"], [[REPO]])

    def test_what_a_machine_can_do_is_still_known_after_a_restart(self):
        job = self.ready()
        again = type(self.jobs)(self.f.store, self.f.config, self.f.host, clock=self.f.clock)
        self.assertEqual(again.get_job(job["id"])["can_deliver"], ["branch", "pull_request", "merge"])

    def test_a_malformed_list_of_ways_is_refused(self):
        for wrong in ([], {REPO: "branch"}, {REPO: ["push"]}):
            self.refused("invalid_field", self.beat, wrong)


class DefaultWayTests(DeliveryTestCase):
    config_overrides = {"delivery": {"default_how": "branch", "repos": {REPO.upper(): "merge"}}}

    def test_the_setting_for_a_repo_wins_over_the_general_one(self):
        self.beat({REPO: BOTH, "octo/tools": BOTH}, repos=(REPO, "octo/tools"))
        self.assertEqual(deliveries.read_result(self.jobs, self.ready()["id"], None)["default_how"], "merge")
        self.assertEqual(deliveries.read_result(self.jobs, self.ready(repo="octo/tools")["id"], None)["default_how"], "branch")


class AcceptTests(DeliveryTestCase):
    def test_accepting_names_the_commit_and_the_way(self):
        job = self.ready()
        for less in ({"how": "branch"}, {"head_sha": SHA_1}):
            self.refused("missing_field", deliveries.accept, self.jobs, self.f.approver, job["id"], less)
        self.refused("stale_head_sha", self.accept, dict(job, head_sha=SHA_2))
        self.refused("invalid_field", self.accept, job, "force_push")
        self.assertEqual(self.jobs.get_job(job["id"])["status"], "in_review")

    def test_accepting_records_what_was_accepted_and_where_it_is(self):
        job = self.accept(self.ready(), "branch")
        self.assertEqual((job["status"], job["how"], job["lease_until"]), ("delivering", "branch", None))
        self.assertEqual({key: self.last(job)["detail"][key] for key in ("head_sha", "how", "machine", "machine_online")},
                         {"head_sha": SHA_1, "how": "branch", "machine": "buildbox", "machine_online": True})

    def test_accepting_work_on_a_machine_that_is_off_says_that_it_waits(self):
        job = self.ready()
        self.f.clock.advance(3600)
        self.accept(job)
        self.assertIn("It waits for buildbox, which is off", self.last(job)["summary"])

    def test_a_result_is_accepted_once(self):
        job = self.accept(self.ready())
        self.refused("wrong_state", self.accept, job)

    def test_while_it_is_delivered_nothing_else_is_decided_on_it(self):
        job = self.accept(self.ready())
        approver = self.f.approver
        for call, body in ((self.jobs.send_back, {"note": "x"}), (self.jobs.reject, {}), (self.jobs.cancel, {})):
            self.refused("wrong_state", call, approver, job["id"], body)
        self.claim()
        self.refused("wrong_state", self.jobs.requeue, approver, job["id"])

    def test_only_the_owner_reaches_what_publishes(self):
        table = {name: roles for _, _, roles, name in ROUTES}
        for name in ("accept", "withdraw", "merge"):
            self.assertEqual(tuple(table[name]), (APPROVER,), name)
        self.assertEqual(set(table["get_result"]), {APPROVER, READER})

    def test_the_tasks_a_result_finishes_are_the_jobs_own(self):
        job = self.ready(task_ref="tracker:ITEM-1")
        self.refused("invalid_field", lambda: self.accept(job, "branch", refs=["tracker:ITEM-2"]))
        self.accept(job, "branch", refs=["tracker:ITEM-1"])
        self.claim()
        self.report(job, outcome="delivered", where="~/code/demo", base_branch="main")
        self.assertEqual(self.last(job)["detail"]["refs"], ["tracker:ITEM-1"])

    def test_a_branch_finishes_no_task_unless_the_owner_says_so_and_a_merge_does(self):
        branch, merge = self.ready(task_ref="tracker:ITEM-1"), self.ready(task_ref="tracker:ITEM-2")
        self.f.accept_and_deliver(self.f.buildbox, branch["id"], "branch")
        self.assertEqual(self.last(branch)["detail"]["refs"], [])
        self.f.accept_and_deliver(self.f.buildbox, merge["id"], "merge")
        self.assertEqual(self.last(merge)["kind"], "job.merged")
        self.assertEqual(self.last(merge)["detail"]["refs"], ["tracker:ITEM-2"])


    def test_a_pull_request_finishes_what_the_owner_named_and_its_merge_the_rest(self):
        job = self.ready(task_ref="tracker:ITEM-1")
        self.f.accept_and_deliver(self.f.buildbox, job["id"], refs=["tracker:ITEM-1"])
        self.assertEqual(self.last(job)["detail"]["refs"], ["tracker:ITEM-1"])
        self.assertIsNone(self.jobs.get_job(job["id"])["finishes"])
        self.f.press_merge(self.f.approver, job["id"])
        self.assertEqual(self.last(job)["detail"]["refs"], ["tracker:ITEM-1"])
        unsaid = self.ready(task_ref="tracker:ITEM-2")
        self.f.accept_and_deliver(self.f.buildbox, unsaid["id"], refs=[], pr_number=8)
        self.assertEqual(self.last(unsaid)["detail"]["refs"], [])
        self.f.press_merge(self.f.approver, unsaid["id"])
        self.assertEqual(self.last(unsaid)["detail"]["refs"], ["tracker:ITEM-2"])


class MergedOnGitHubTests(DeliveryTestCase):
    """The owner may merge the pull request on GitHub instead of here."""

    config_overrides = {"pull_request_look": {"most": 2}}

    def setUp(self):
        super().setUp()
        self.numbers = iter(range(7, 99))

    def open(self, **fields):
        job = self.ready(**fields)
        return self.f.accept_and_deliver(self.f.buildbox, job["id"], pr_number=next(self.numbers))

    def on_github(self, job, **changes):
        states = self.f.host.pull_requests
        states[job["pr_url"]] = dataclasses.replace(states[job["pr_url"]], **dict({"state": "merged"}, **changes))

    def status(self, job):
        return self.jobs.get_job(job["id"])["status"]

    def test_it_is_noticed_and_finishes_the_task(self):
        job = self.open(task_ref="tracker:ITEM-1")
        self.assertEqual((self.jobs.notice_merges(), self.status(job)), (0, "pr_open"))
        self.on_github(job)
        self.assertEqual((self.jobs.notice_merges(), self.status(job)), (1, "merged"))
        last = self.last(job)
        self.assertEqual((last["kind"], last["actor"], last["detail"]["refs"], last["detail"]["merged_on_github"]),
                         ("job.merged", "service", ["tracker:ITEM-1"], True))
        self.assertIn("on GitHub itself", last["summary"])
        self.assertEqual(self.jobs.notice_merges(), 0)
        self.assertEqual(self.f.host.calls_named("merge"), [])

    def test_a_merge_of_something_else_is_put_on_the_list_once(self):
        elsewhere, more = self.open(), self.open()
        self.on_github(elsewhere, base_branch="next")
        self.on_github(more, head_sha=SHA_2)
        self.jobs.notice_merges()
        self.jobs.notice_merges()
        for job in (elsewhere, more):
            self.assertEqual(self.status(job), "pr_open")
            self.assertEqual(self.f.event_kinds(job["id"]).count("job.merge_failed"), 1)
        items = {item["job"]: item for item in self.jobs.attention()["items"]}
        self.assertIn("accept_base", items[elsewhere["id"]]["actions"])
        self.assertEqual(items[more["id"]]["what"], "It was merged on GitHub, but not as you accepted it.")

    def test_only_a_few_are_asked_about_at_a_time_and_each_gets_its_turn(self):
        jobs = [self.open() for _ in range(3)]
        for job in jobs:
            self.on_github(job, state="open")
        self.f.host.calls.clear()
        for _ in range(3):
            self.f.clock.advance(300)
            self.jobs.notice_merges()
        asked = [url for _, url in self.f.host.calls_named("view")]
        self.assertEqual([asked.count(job["pr_url"]) for job in jobs], [2, 2, 2])

    def test_nothing_is_asked_without_a_signed_in_gh_and_a_silent_github_is_left_alone(self):
        self.on_github(self.open())
        self.on_github(self.open())
        self.f.host.calls.clear()
        self.f.host.fail_view_with = "error connecting to api.github.com"
        self.assertEqual(self.jobs.notice_merges(), 0)
        self.assertEqual(len(self.f.host.calls_named("view")), 1)
        self.f.host.fail_view_with, self.f.host.signed_in = None, False
        self.f.clock.advance(1000)
        bool(self.jobs.host_ready)  # looks, beside the call
        self.f.host.calls.clear()
        self.assertEqual((self.jobs.notice_merges(), self.f.host.calls), (0, []))

    def test_what_you_did_meanwhile_stands(self):
        job = self.open()
        self.on_github(job)
        view = self.f.host.view

        def view_and_send_back(url):
            state = view(url)
            self.jobs.send_back(self.f.approver, job["id"], {"note": "One more thing"})
            return state
        self.f.host.view = view_and_send_back
        self.jobs.notice_merges()
        self.assertEqual(self.status(job), "changes_requested")


class WithdrawTests(DeliveryTestCase):
    def withdraw(self, job):
        return deliveries.withdraw(self.jobs, self.f.approver, job["id"], {})

    def test_a_yes_can_be_taken_back_before_a_machine_began(self):
        job = self.accept(self.ready())
        self.assertEqual(self.withdraw(job)["status"], "in_review")
        self.assertIsNone(self.claim())

    def test_not_after_a_machine_began_even_when_it_went_silent(self):
        job = self.accept(self.ready())
        self.claim()
        self.f.clock.advance(3600)
        self.refused("delivery_under_way", self.withdraw, job)

    def test_there_is_nothing_to_take_back_from_a_result_nobody_accepted(self):
        self.refused("wrong_state", self.withdraw, self.ready())


class ClaimTests(DeliveryTestCase):
    def test_a_machine_gets_only_what_it_holds_and_only_once_accepted(self):
        job = self.ready()
        self.assertIsNone(self.claim())
        self.accept(job)
        self.assertIsNone(self.claim(self.f.desk))
        item = self.claim()
        self.assertEqual((item["job_id"], item["head_sha"], item["base_sha"], item["how"], item["branch"]),
                         (job["id"], SHA_1, BASE_SHA, "pull_request", job["branch"]))
        self.assertEqual((item["title"], item["summary"], item["pr_url"]), (job["title"], "Did the thing.", None))
        self.assertIsNone(self.claim())  # one machine, once

    def test_it_is_given_while_the_only_place_is_busy_and_there_is_no_room(self):
        job, other = self.ready(), self.f.add_released_job()
        self.assertEqual(self.jobs.claim(self.f.buildbox)["job"]["id"], other["id"])
        self.accept(job)
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO], "has_room": False,
                                              "deliveries": {REPO: BOTH}})
        self.assertEqual(self.claim()["job_id"], job["id"])

    def test_one_whose_machine_went_silent_is_given_again(self):
        job = self.accept(self.ready())
        self.claim()
        self.f.clock.advance(3600)
        self.assertEqual(self.claim()["job_id"], job["id"])
        self.assertTrue(self.last(job)["detail"]["again"])

    def test_renewing_keeps_it_and_ends_with_the_delivery(self):
        job = self.accept(self.ready())
        body = {"head_sha": SHA_1}
        self.refused("wrong_state", deliveries.renew, self.jobs, self.f.buildbox, job["id"], body)
        self.claim()
        self.f.clock.advance(30)
        self.assertGreater(deliveries.renew(self.jobs, self.f.buildbox, job["id"], body)["lease_until"], self.f.clock.now + 30)
        self.refused("not_job_owner", deliveries.renew, self.jobs, self.f.desk, job["id"], body)
        self.refused("stale_head_sha", deliveries.renew, self.jobs, self.f.buildbox, job["id"], {"head_sha": SHA_2})
        self.failed(job)
        self.refused("wrong_state", deliveries.renew, self.jobs, self.f.buildbox, job["id"], body)

    def test_a_later_result_goes_with_the_feedback_it_answers(self):
        job = self.ready()
        self.jobs.send_back(self.f.approver, job["id"], {"note": "Rename it."})
        branch = self.jobs.claim(self.f.buildbox)["job"]["branch"]
        self.jobs.start(self.f.buildbox, job["id"], {"session_id": SESSION_A, "branch": branch})
        self.accept(self.f.hand_in(self.f.buildbox, job["id"], SHA_2))
        self.assertEqual((lambda item: (item["round"], item["feedback"]))(self.claim()), (1, "Rename it."))


class ReportTests(DeliveryTestCase):
    def test_nothing_can_be_reported_that_was_not_accepted_and_taken(self):
        job = self.ready()
        done = {"outcome": "delivered", "where": "~/code/demo", "base_branch": "main"}
        self.refused("wrong_state", lambda: self.report(job, **done))
        self.accept(job, "branch")
        self.refused("wrong_state", lambda: self.report(job, **done))
        self.claim()
        self.assertEqual(self.report(job, **done)["status"], "delivered")

    def test_a_report_whose_answer_was_lost_is_taken_as_it_was(self):
        job = self.ready()
        done = self.f.accept_and_deliver(self.f.buildbox, job["id"])
        again = self.report(job, outcome="delivered", where=REPO, base_branch="main", pr_url=done["pr_url"])
        self.assertEqual((again["status"], again["pr_url"]), ("pr_open", done["pr_url"]))
        self.assertEqual(self.f.event_kinds(job["id"]).count("job.delivered"), 1)

    def test_a_failed_delivery_leaves_the_result_to_be_accepted_again(self):
        job = self.accept(self.ready())
        self.claim()
        kept = self.failed(job)
        self.assertEqual((kept["status"], kept["head_sha"], kept["lease_until"]), ("in_review", SHA_1, None))
        self.assertEqual(self.failed(job)["status"], "in_review")  # said twice
        item, = self.jobs.attention()["items"]
        self.assertEqual((item["kind"], item["what"], item["why"]), ("delivery_failed", "GitHub did not answer.", "GitHub did not answer"))
        self.accept(kept)
        self.assertEqual(self.jobs.attention()["items"], [])

    def test_a_later_result_goes_to_the_same_pull_request(self):
        job = self.ready()
        first = self.f.accept_and_deliver(self.f.buildbox, job["id"])
        self.jobs.send_back(self.f.approver, job["id"], {"note": "More."})
        branch = self.jobs.claim(self.f.buildbox)["job"]["branch"]
        self.jobs.start(self.f.buildbox, job["id"], {"session_id": SESSION_A, "branch": branch})
        second = self.f.hand_in(self.f.buildbox, job["id"], SHA_2)
        self.assertEqual((second["status"], second["delivered_sha"], second["can_deliver"]), ("in_review", SHA_1, ["pull_request", "merge"]))
        self.accept(second)
        self.assertEqual(self.claim()["pr_url"], first["pr_url"])
        self.refused("pr_url_mismatch", lambda: self.report(second, outcome="delivered", where=REPO, base_branch="main",
                                                            pr_url="https://github.com/octo/demo/pull/8"))
        self.assertEqual(self.report(second, outcome="delivered", where=REPO, base_branch="main", pr_url=first["pr_url"])["status"], "pr_open")

    def test_accepting_with_merge_merges_what_was_delivered(self):
        job = self.ready()
        self.assertEqual(self.f.accept_and_deliver(self.f.buildbox, job["id"], "merge")["status"], "merging")
        self.assertEqual(self.jobs.get_job(job["id"])["status"], "merged")
        self.assertEqual([call[2] for call in self.f.host.calls_named("merge")], [SHA_1])
        self.assertEqual((self.last(job)["kind"], self.last(job)["actor"]), ("job.merged", "service"))

    def test_the_merge_does_not_hold_up_the_answer_to_the_worker(self):
        job, later = self.ready(), []
        self.jobs.beside = later.append
        self.f.accept_and_deliver(self.f.buildbox, job["id"], "merge")
        self.assertEqual((self.jobs.get_job(job["id"])["status"], self.f.host.calls_named("merge")), ("merging", []))
        later.pop()()
        self.assertEqual(self.jobs.get_job(job["id"])["status"], "merged")

    def test_a_merge_github_still_checks_leaves_an_open_pull_request_and_no_failure(self):
        job = self.ready()
        self.f.host.fail_merge_with = "gh exited 1: Required status check is expected"
        self.f.host.facts["https://github.com/octo/demo/pull/7"] = {"checks": [{"name": "tests", "state": "QUEUED", "url": ""}]}
        self.f.accept_and_deliver(self.f.buildbox, job["id"], "merge")
        self.assertEqual(self.jobs.get_job(job["id"])["status"], "pr_open")
        self.assertEqual(self.jobs.attention()["items"], [])
        self.assertIn("still checking", self.jobs.notifications(None, 5)["items"][0]["what"])


class WaitingTests(DeliveryTestCase):
    def test_accepted_work_on_a_machine_that_is_off_is_on_the_list(self):
        job = self.accept(self.ready())
        self.f.clock.advance(301)
        item, = self.jobs.attention()["items"]
        self.assertEqual((item["kind"], item["job"], item["actions"]), ("delivery_waiting", job["id"], ["withdraw", "requeue", "open"]))
        self.assertIn("which is off", item["what"])

    def test_a_new_run_gives_up_work_whose_machine_never_comes_back(self):
        job = self.accept(self.ready())
        self.f.clock.advance(3600)
        again = self.jobs.requeue(self.f.approver, job["id"])
        self.assertEqual((again["status"], again["attempt"], again["head_sha"], again["how"], again["change"]), ("queued", 2, None, None, None))


if __name__ == "__main__":
    unittest.main()
