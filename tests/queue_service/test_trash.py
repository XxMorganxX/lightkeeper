"""The Trash (SPEC, Trash, bell and what needs you): what the owner said no to, back when they want it and gone
when they say so."""
import sqlite3
import unittest

from queue_service.errors import ServiceError
from queue_service.store import Store
from queue_service.keys import Caller
from tests.queue_service.support import REPO, ServiceFixture
from tests.queue_service.test_research import ResearchTestCase
from tests.queue_service.test_scouts import ScoutTestCase
from tests.queue_service.test_task_lake import TaskLakeTestCase

TASK = "tracker:ITEM-9"
SHOWN = {"title": "Rename the button", "stage": "proposed", "purpose": "protect", "outcome": "It says Save.", "why": "It is unclear."}


class JobTrashTests(unittest.TestCase):
    def setUp(self):
        self.f = ServiceFixture()
        self.addCleanup(self.f.cleanup)
        self.f.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO]})
        self.triager = Caller("buildbox-triage", "triager", None)

    def items(self):
        return self.f.jobs.read_trash()["items"]

    def restore(self, n=1):
        return self.f.jobs.restore_from_trash(self.f.approver, n)

    def refused(self, code, call, *given):
        with self.assertRaises(ServiceError) as caught:
            call(*given)
        self.assertEqual(caught.exception.code, code)

    def decline(self, ref="ITEM-9"):
        [revision] = self.f.offer(ref, **SHOWN).values()
        self.f.sources.decline(self.f.approver, "tracker", ref, {"revision": revision})

    def triage_run(self, job):
        self.f.jobs.triage_report(self.triager, {
            "decision": "run", "key": "a" * 64, "reason": "Small", "confidence": 0.9, "size": "small",
            "outside_effects": False, "model": "opus", "job_id": job["id"]})
        return self.f.jobs.release(self.triager, job["id"])

    def test_a_declined_task_waits_in_the_trash_with_what_it_said(self):
        self.decline()
        [item] = self.items()
        self.assertEqual((item["kind"], item["ref"], item["title"], item["repo"], item["was"], item["text"]),
                         ("task", TASK, "Rename the button", REPO, "proposed", "It says Save.\n\nIt is unclear."))

    def test_a_job_cancelled_before_it_ran_comes_back_held_even_if_it_had_been_released(self):
        job = self.f.add_released_job(prompt="Mend it.")
        self.f.jobs.cancel(self.f.approver, job["id"], {"note": "Not now."})
        [item] = self.items()
        self.assertEqual((item["kind"], item["note"], item["text"]), ("job", "Not now.", "Mend it."))
        self.restore()
        back = self.f.jobs.get_job(job["id"])
        self.assertEqual((back["status"], back["attempt"], self.items()), ("held", 2, []))
        self.assertIsNone(self.f.jobs.claim(self.f.buildbox)["job"])
        decided = [(d["kind"], d["choice"]) for d in self.f.jobs.read_decisions(0, 0, 9)["decisions"]]
        self.assertEqual(decided, [("job.released", "yes"), ("job.cancelled", "no"), ("trash.restored", "back")])

    def test_a_stopped_run_and_a_rejected_pull_request_are_not_trash(self):
        job = self.f.add_released_job()
        self.f.run_to_review(self.f.buildbox, job["id"])
        self.f.jobs.reject(self.f.approver, job["id"], {})
        self.assertEqual(self.items(), [])

    def test_triage_never_starts_what_was_restored(self):
        self.f.jobs.set_triage_mode(self.f.approver, {"mode": "act"})
        self.assertEqual(self.triage_run(self.f.add_job())["status"], "queued")
        job = self.f.add_job()
        self.f.jobs.cancel(self.f.approver, job["id"], {})
        self.restore()
        self.refused("restored_needs_owner", self.triage_run, job)
        self.decline()
        self.restore(2)
        self.f.sources.change_settings(self.f.approver, "tracker", {"triage": "may_start"})
        [revision] = self.f.offer("ITEM-9", **SHOWN).values()
        made = self.f.sources.approve(self.triager, "tracker", "ITEM-9", {"revision": revision})["job"]
        self.refused("restored_needs_owner", self.triage_run, made)
        self.assertEqual(self.f.jobs.release(self.f.approver, job["id"])["status"], "queued")

    def test_restoring_twice_is_one_restore(self):
        self.decline()
        self.assertEqual(self.restore(), self.restore())
        self.assertEqual(self.f.event_kinds().count("trash.restored"), 1)

    def test_emptying_takes_only_what_was_named_and_for_good(self):
        for number in range(7, 10):
            self.decline("ITEM-%d" % number)
        self.assertEqual(self.f.jobs.empty_trash(self.f.approver, {"items": [1, 3, 99]}), {"emptied": [1, 3]})
        self.assertEqual([item["n"] for item in self.items()], [2])
        self.refused("trash_emptied", self.restore, 1)
        self.refused("not_found", self.restore, 99)
        self.assertEqual(len(self.f.jobs.read_decisions(0, 0, 9)["decisions"]), 3)
        for bad in ({}, {"items": []}, {"items": "all"}, {"items": [True]}, {"items": [0]}):
            self.refused("invalid_field", self.f.jobs.empty_trash, self.f.approver, bad)

    def test_a_row_can_be_neither_deleted_nor_taken_back_once_settled(self):
        self.decline()
        self.restore()
        for statement in ("DELETE FROM trash", "UPDATE trash SET state = 'in_trash'"):
            with self.assertRaises(sqlite3.DatabaseError), self.f.store.transaction() as connection:
                connection.execute(statement)

    def test_what_comes_back_another_way_leaves_the_trash(self):
        job = self.f.add_job()
        self.f.jobs.cancel(self.f.approver, job["id"], {})
        self.f.jobs.requeue(self.f.approver, job["id"])
        self.assertEqual(self.items(), [])
        self.decline()
        self.restore(2)
        self.decline()
        self.assertEqual([item["n"] for item in self.items()], [3])

    def test_a_database_from_before_the_trash_gets_what_is_still_refused_once(self):
        self.decline()
        again = self.f.add_job()
        self.f.jobs.cancel(self.f.approver, again["id"], {})
        self.f.jobs.requeue(self.f.approver, again["id"])
        with self.f.store.transaction() as connection:
            connection.execute("DROP TABLE trash")
        Store(self.f.state_dir, self.f.config)
        self.assertEqual([item["ref"] for item in self.items()], [TASK])
        self.f.jobs.empty_trash(self.f.approver, {"items": [self.items()[0]["n"]]})
        Store(self.f.state_dir, self.f.config)
        self.assertEqual(self.items(), [])


class ProposalTrashTests(ScoutTestCase):
    def test_a_dismissed_proposal_waits_again_and_can_be_approved(self):
        self.finished_task()
        self.call("POST", "/v1/scout_tasks/1/dismiss", self.approver, {})
        [item] = self.call("GET", "/v1/trash", self.reader)["items"]
        self.assertEqual((item["kind"], item["ref"], item["repo"]), ("proposal", "scouts:SC-1", REPO))
        self.assertTrue(item["title"] and item["text"])
        self.call("POST", "/v1/trash/1/restore", self.triager, {}, 403)
        self.call("POST", "/v1/trash/1/restore", self.approver, {})
        self.assertEqual((self.tasks()[0]["state"], self.tasks()[0]["decided_by"]), ("waiting", None))
        self.call("POST", "/v1/scout_tasks/1/approve", self.approver, {})


class IdeaTrashTests(TaskLakeTestCase):
    def test_a_rejected_idea_is_back_as_it_was_with_what_was_found(self):
        before = self.ready_change()
        self.press("reject", body={"reason": "not_now", "note": "In spring."})
        [item] = self.call("GET", "/v1/trash", self.approver)["items"]
        self.assertEqual((item["kind"], item["was"], item["reason"], item["note"]), ("idea", "ready", "not_now", "In spring."))
        self.assertIn(before["said"][0], item["text"])
        self.call("POST", "/v1/trash/1/restore", self.approver, {})
        after = self.ideas()["VI-1"]
        self.assertEqual({k: v for k, v in after.items() if k != "changed_at"},
                         {k: v for k, v in before.items() if k != "changed_at"})
        self.press("approve")


class PlanTrashTests(ResearchTestCase):
    def test_a_dismissed_plan_waits_for_approval_again(self):
        job = self.reported()
        self.fixture.jobs.reject(self.fixture.approver, job["id"], {})
        [item] = self.fixture.jobs.read_trash()["items"]
        self.assertEqual((item["kind"], item["title"]), ("plan", job["title"]))
        self.fixture.jobs.restore_from_trash(self.fixture.approver, 1)
        self.assertEqual(self.fixture.jobs.get_job(job["id"])["status"], "reported")


del ResearchTestCase, ScoutTestCase, TaskLakeTestCase  # their own tests run in their own files

if __name__ == "__main__":
    unittest.main()
