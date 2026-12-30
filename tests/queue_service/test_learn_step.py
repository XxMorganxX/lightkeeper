"""The look back at the end of a coding run (SPEC, Checks before and during a run): the ending is decided before it
and stands, whatever the step gives."""
import uuid

from queue_service import execution_graph
from queue_service.errors import ServiceError
from tests.queue_service.support import REPO
from tests.queue_service.test_execution_graph import BASE, HEAD
from tests.queue_service.test_finalize import ANSWER, FinalizeCase


class LearnCase(FinalizeCase):
    """A machine that looks back says so with each step it hands on."""

    def setUp(self):
        super().setUp()
        handed = self.jobs.node_result
        self.jobs.node_result = lambda caller, job_id, body: handed(caller, job_id, dict({"learn": True}, **body))

    def look_back(self, **fields):
        body = {k: self.step[k] for k in ("attempt", "round", "seq", "node", "assignment_id", "input_digest")}
        body.update(dict(base_sha=BASE, head_sha=HEAD, session_id=str(uuid.uuid4()), cost_usd=0.02, duration_ms=50,
                         output={}, proposed=2), **fields)
        self.step = self.jobs.node_result(self.f.buildbox, self.id, body)
        return self.step["node"]

    def steps(self):
        with self.f.store.reading() as db:
            return execution_graph.history(db, self.jobs._load(db, self.id))


class RouteTests(LearnCase):
    def test_a_finished_run_looks_back_and_is_then_handed_in(self):
        self.to_finalize()
        self.assertEqual(self.account(), "learn")
        self.assertEqual(self.step["ending"], "deliver")
        self.assertEqual(self.look_back(), "deliver")
        self.assertEqual(self.ready()["status"], "in_review")
        self.assertEqual([step["node"] for step in self.steps()][-2:], ["finalize", "learn"])
        self.assertEqual(self.packet()["learned"], 2)
        self.assertEqual(self.packet()["accept_blockers"], [])
        self.assertEqual(self.final()["ci"][0]["result"], "passed")

    def test_each_ending_passes_through_unchanged(self):
        order = dict(verdict="resolved", evidence="already there")
        endings = (
            ("parked", [dict(verdict="confirmed", evidence="x", ready=False)]),
            ("no_change", [dict(verdict="resolved", evidence="x", ready=False),
                           dict(verdict="resolved", evidence="y", order_holds=False)]),
        )
        for outcome, answers in endings:
            with self.subTest(outcome=outcome):
                self.tearDown()
                self.setUp()
                self.start_graph()
                for answer in answers:
                    node = self.advance(answer)
                self.assertEqual(node, "learn")
                self.assertEqual(self.look_back(head_sha=None, output={"evidence": "something else"}), outcome)
                self.assertEqual(self.report(outcome)["status"],
                                 "disposition_pending" if outcome == "no_change" else outcome)
                # What the job says is left is the last working step's, not the look back's.
                self.assertNotIn("something else", str(self.jobs.final_reports(self.id, 1, 0)))

    def test_a_partial_run_looks_back_and_keeps_what_was_missing(self):
        self.start_graph()
        order = dict(verdict="confirmed", evidence="app.py:1", problem="p", approach="a", scope="s", risks=[],
                     ready=True, criteria=[dict(id="A", ref=self.id, expected="works", method="test")])
        self.advance(order)
        self.advance(dict(verdict="confirmed", evidence="y", order_holds=True))
        self.assertEqual(self.advance(dict(ANSWER, status="blocked", blockers=["no network"]), HEAD), "learn")
        self.assertEqual(self.look_back(), "partial")
        self.assertEqual(self.report("partial")["status"], "partial")
        report = self.jobs.final_reports(self.id, 1, 0)
        self.assertIn("no network", str(report))

    def test_a_look_back_that_was_left_undone_or_is_nonsense_changes_nothing(self):
        for fields in (dict(skipped="the session timed out"), dict(cost_usd="lots", duration_ms=-1, proposed="many"),
                       dict(head_sha="3" * 40, base_sha="4" * 40, output="nonsense")):
            with self.subTest(fields=fields):
                self.tearDown()
                self.setUp()
                self.to_finalize()
                self.account()
                self.assertEqual(self.look_back(**fields), "deliver")
                self.assertEqual(self.ready()["status"], "in_review")

    def test_an_ending_may_be_handed_in_without_the_receipt(self):
        self.to_finalize()
        self.account()
        self.assertEqual(self.ready()["status"], "in_review")
        self.assertEqual(self.final()["ci"][0]["result"], "passed")

    def test_a_run_that_has_used_what_it_may_does_not_look_back(self):
        self.to_finalize()
        self.cost = self.jobs.config["graph"]["max_cost_usd"]
        self.assertEqual(self.account(), "deliver")

    def test_a_machine_that_does_not_look_back_goes_straight_to_the_ending(self):
        self.jobs.node_result = type(self.jobs).node_result.__get__(self.jobs)
        self.to_finalize()
        self.assertEqual(self.account(), "deliver")
        self.ready()
        self.assertNotIn("learned", self.packet())

    def test_a_run_waiting_on_its_look_back_is_not_given_up_as_lost(self):
        self.to_finalize()
        self.account()
        with self.f.store.reading() as db:
            self.assertTrue(execution_graph.awaits_hand_in(db, self.jobs._load(db, self.id)))


class AfterFailureTests(LearnCase):
    def test_the_transcript_of_a_look_back_at_a_failed_run_is_kept_once(self):
        self.to_finalize()
        sid = str(uuid.uuid4())

        def keep(data=b"{}\n", caller=None):
            with self.f.store.transaction() as db:
                return execution_graph.store_after(db, self.jobs._load(db, self.id), (caller or self.f.buildbox).machine,
                                                   1, 0, sid, data, 4096)
        with self.assertRaises(ServiceError):  # the run has not failed
            keep()
        self.report("failed", note="it broke")
        self.assertEqual(keep()["stored"]["bytes"], 3)
        keep()
        with self.assertRaises(ServiceError):
            keep(b"other\n")
