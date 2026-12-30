from dataclasses import replace

from queue_service.errors import ServiceError
from queue_service.keys import TRIAGER
from tests.queue_service.test_execution_graph import BASE, HEAD, GraphCase


class ReviewTests(GraphCase):
    def deliver(self, actions=None):
        order = self.define()
        self.advance(order)
        self.advance(dict(status="done", tests=["atomic"], explanation="new lock", actions=actions or []), HEAD)
        self.advance(dict(criteria=[dict(id="A", result="met", evidence="race passes")],
                          high_alert=False, summary="ok"), HEAD)
        self.f.host.branch_heads["main"] = BASE
        self.assertEqual(self.ready()["status"], "in_review")

    def open_pull_request(self):
        self.deliver()
        self.f.accept_and_deliver(self.f.buildbox, self.id, **self.proof())
        return self.proof()

    def proof(self):
        return dict(packet_digest=self.jobs.review_packet(self.id)["packet_digest"])

    def test_accept_and_merge_are_bound_to_the_packet_that_was_read(self):
        self.deliver()
        user, body = self.f.approver, self.proof()
        for denied in ({}, dict(packet_digest="bad")):
            with self.assertRaises(ServiceError):
                self.f.accept(self.id, **denied)
        self.assertEqual(self.f.accept_and_deliver(self.f.buildbox, self.id, **body)["status"], "pr_open")
        for denied in ({}, dict(packet_digest="bad")):
            with self.assertRaises(ServiceError):
                self.f.press_merge(user, self.id, denied)
        self.assertFalse(self.f.host.calls_named("merge"))
        self.assertEqual(self.f.press_merge(user, self.id, self.proof())["status"], "merged")

    def test_accepting_with_merge_uses_the_base_that_was_verified(self):
        self.deliver()
        # The worker is answered at once, and the merge follows.
        self.assertEqual(self.f.accept_and_deliver(self.f.buildbox, self.id, "merge", **self.proof())["status"], "merging")
        self.assertEqual(self.jobs.get_job(self.id)["status"], "merged")
        self.assertEqual(len(self.f.host.calls_named("merge")), 1)

    def test_what_blocks_a_merge_does_not_keep_the_work_from_being_accepted(self):
        self.deliver([dict(id="x", ref="", effect="blocks_merge", instruction="confirm", owner="the owner",
                           timing="before merge", reason="migration")])
        packet = self.jobs.review_packet(self.id)
        self.assertEqual((packet["accept_blockers"], len(packet["merge_blockers"])), ([], 1))
        with self.assertRaises(ServiceError):
            self.f.accept(self.id, "merge", **self.proof())
        self.assertEqual(self.f.accept_and_deliver(self.f.buildbox, self.id, "branch", **self.proof())["status"], "delivered")

    def test_a_later_round_that_was_stopped_keeps_the_verified_result(self):
        self.deliver()
        self.jobs.send_back(self.f.approver, self.id, {"note": "More."})
        self.assertEqual(self.jobs.cancel(self.f.approver, self.id, {})["status"], "in_review")
        self.assertEqual(self.jobs.review_packet(self.id)["accept_blockers"], [])
        self.assertEqual(self.f.accept(self.id, **self.proof())["status"], "delivering")

    def test_action_resolution_requires_new_packet(self):
        self.deliver([dict(id="x", ref="", effect="blocks_merge", instruction="confirm", owner="the owner",
                           timing="before merge", reason="migration")])
        old = self.proof()
        body = dict(old, head_sha=HEAD)
        self.jobs.graph_decision(self.f.approver, self.id, "actions", dict(body, id="x", state="resolved", reason="confirmed"))
        self.assertNotEqual(self.proof(), old)
        with self.assertRaises(ServiceError):
            self.f.accept(self.id, "merge", **old)

    def test_a_base_branch_that_moved_or_cannot_be_read_blocks_the_merge(self):
        # The live branch, not the base GitHub froze in the pull request at its last push.
        body = self.open_pull_request()
        self.jobs.config["fixes"]["automatic"] = False  # it would start over by itself, as the next test shows
        self.f.host.branch_heads["main"] = "3"*40
        with self.assertRaises(ServiceError):
            self.f.press_merge(self.f.approver, self.id, body)
        self.f.host.fail_branch_head_with = "GitHub is down"
        with self.assertRaises(ServiceError):
            self.f.press_merge(self.f.approver, self.id, body)
        self.assertFalse(self.f.host.calls_named("merge"))
        self.assertEqual(self.jobs.get_job(self.id)["status"], "pr_open")
        self.f.host.fail_branch_head_with = None
        self.f.host.branch_heads["main"] = BASE
        self.assertEqual(self.f.press_merge(self.f.approver, self.id, body)["status"], "merged")

    def test_a_checked_run_whose_base_moved_can_be_run_again_and_its_pull_request_is_closed(self):
        self.open_pull_request()
        with self.assertRaises(ServiceError):
            self.jobs.requeue(self.f.approver, self.id)  # nothing seen to stop it
        self.f.host.branch_heads["main"] = "3"*40
        self.f.clock.advance(400)
        self.jobs.notice_merges()
        item, = [one for one in self.jobs.attention()["items"] if one["kind"] == "merge_stopped"]
        self.assertEqual(item["actions"], ["requeue", "open"])
        again = self.jobs.requeue(self.f.approver, self.id)
        self.assertEqual((again["status"], again["attempt"], again["pr_url"]), ("queued", 2, None))
        self.assertEqual(len(self.f.host.calls_named("close")), 1)

    def test_a_merge_you_asked_for_over_a_moved_base_starts_the_run_over_by_itself(self):
        body = self.open_pull_request()
        self.f.host.branch_heads["main"] = "3"*40
        with self.assertRaises(ServiceError) as caught:
            self.f.press_merge(self.f.approver, self.id, body)
        now = self.jobs.get_job(self.id)
        self.assertEqual((now["status"], now["attempt"], now["pr_url"]), ("queued", 2, None))
        self.assertIn("starting over", caught.exception.details["reason"])
        self.assertEqual(self.f.host.calls_named("merge"), [])
        self.assertEqual(len(self.f.host.calls_named("close")), 1)

    def test_accepted_request_is_not_a_confirmed_merge(self):
        body = self.open_pull_request()
        self.f.host.merge = lambda *args: None
        with self.assertRaises(ServiceError):
            self.f.press_merge(self.f.approver, self.id, body)
        self.assertEqual(self.jobs.get_job(self.id)["status"], "pr_open")

    def test_expired_lease_cannot_certify(self):
        self.start_graph()
        for _ in range(2):
            self.advance(dict(verdict="resolved", evidence="Already landed in a1"))
        self.f.clock.advance(61)
        with self.assertRaises(ServiceError):
            self.report("no_change")
        self.jobs.renew(self.f.buildbox, self.id)
        self.assertEqual(self.report("no_change")["status"], "disposition_pending")
        self.assertEqual(self.report("no_change")["status"], "disposition_pending")
        with self.assertRaises(ServiceError):
            self.report("failed")


class TriageStartedGraphTests(GraphCase):
    """How a graph run that triage started counts toward its misses."""

    def setUp(self):
        super().setUp()
        self.triager = replace(self.f.approver, name="buildbox-triage", role=TRIAGER)
        self.jobs.set_triage_mode(self.f.approver, {"mode": "act"})
        self.f.add_released_job = self.add_job_released_by_triage

    def add_job_released_by_triage(self, **fields):
        job = self.f.add_job(**fields)
        self.jobs.triage_report(self.triager, dict(
            job_id=job["id"], decision="run", key="ab" * 32, reason="A small fix.", confidence=0.9,
            size="small", outside_effects=False, model="claude-opus-5-5"))
        return self.jobs.release(self.triager, job["id"])

    def counted(self):
        misses = self.jobs.triage_mode()["misses"]
        return misses["settled"], misses["not_worth"]

    def end_with_nothing_to_change(self):
        self.start_graph()
        for _ in range(2):
            self.advance(dict(verdict="resolved", evidence="Already landed in a1"))
        self.assertEqual(self.report("no_change")["status"], "disposition_pending")

    def end_partial(self):
        self.advance(self.define())
        self.assertEqual(self.advance(dict(status="partial", explanation="half", tests=[])), "partial")
        self.assertEqual(self.report("partial")["status"], "partial")

    def decide(self, state):
        packet = self.jobs.review_packet(self.id)
        self.jobs.graph_decision(self.f.approver, self.id, "disposition",
                                 dict(packet_digest=packet["packet_digest"], state=state))

    def test_nothing_to_change_is_a_miss_only_once_the_owner_accepts_it(self):
        self.end_with_nothing_to_change()
        self.assertEqual(self.counted(), (0, 0))
        self.decide("keep_open")
        self.assertEqual(self.counted(), (0, 0))
        self.decide("accept")
        self.assertEqual(self.jobs.get_job(self.id)["status"], "archived")
        self.assertEqual(self.counted(), (1, 1))
        self.assertEqual([e["detail"].get("state") for e in self.f.events() if e["kind"] == "graph.decision"],
                         ["keep_open", "accept"])

    def test_nothing_to_change_cancelled_instead_is_one_miss(self):
        self.end_with_nothing_to_change()
        self.decide("keep_open")
        self.jobs.cancel(self.f.approver, self.id, {})
        self.assertEqual(self.counted(), (1, 1))

    def test_a_parked_run_is_a_miss_only_once_the_owner_closes_it(self):
        self.start_graph()
        for _ in range(4):
            self.advance(dict(verdict="uncertain", evidence="missing fixture"))
        self.assertEqual(self.report("parked")["status"], "parked")
        self.assertEqual(self.counted(), (0, 0))
        self.jobs.cancel(self.f.approver, self.id, {})
        self.assertEqual(self.counted(), (1, 1))

    def test_a_partial_run_is_a_miss_only_once_the_owner_closes_it(self):
        self.end_partial()
        self.assertEqual(self.counted(), (0, 0))
        self.jobs.cancel(self.f.approver, self.id, {})
        self.assertEqual(self.counted(), (1, 1))

    def test_a_run_whose_result_is_accepted_was_worth_it(self):
        self.advance(self.define())
        self.advance(dict(status="done", tests=["atomic"], explanation="new lock", actions=[]), HEAD)
        self.advance(dict(criteria=[dict(id="A", result="met", evidence="race passes")], high_alert=False, summary="ok"), HEAD)
        self.ready()
        self.assertEqual(self.counted(), (0, 0))
        self.f.accept(self.id, "branch", packet_digest=self.jobs.review_packet(self.id)["packet_digest"])
        self.assertEqual(self.counted(), (1, 0))
