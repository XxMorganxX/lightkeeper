"""What may become a job: work that was saved on hold, and a task that already has one (SPEC, A job and its states)."""
from __future__ import annotations

import sqlite3
import unittest

from queue_service.errors import ServiceError
from queue_service.keys import Caller
from queue_service.store import Store
from tests.queue_service.support import REPO, SESSION_A, ServiceFixture

TICKET = "tracker:DEMO-12"


class AdmissionCase(unittest.TestCase):
    config_overrides: dict = {}

    def setUp(self):
        self.fx = ServiceFixture(self.config_overrides)
        self.addCleanup(self.fx.cleanup)
        self.jobs = self.fx.jobs
        self.fx.heartbeat()

    def refused(self, code, call, *given, **named):
        with self.assertRaises(ServiceError) as caught:
            call(*given, **named)
        self.assertEqual(caught.exception.code, code, caught.exception.details)
        return caught.exception


class SavedOnHoldTests(AdmissionCase):
    def test_the_job_says_so_and_the_trace_keeps_it(self):
        job = self.fx.add_job(manual_release=True)
        self.assertEqual((job["status"], job["manual_release"]), ("held", True))
        self.assertTrue(self.fx.events(job["id"])[0]["detail"]["manual_release"])
        self.assertNotIn("manual_release", self.fx.add_job())

    def test_your_press_releases_it(self):
        job = self.fx.add_job(manual_release=True)
        self.assertEqual(self.jobs.release(self.fx.approver, job["id"])["status"], "queued")

    def test_triage_never_releases_it(self):
        triager = Caller("triage", "triager", None)
        self.jobs.set_triage_mode(self.fx.approver, {"mode": "act"})
        job = self.fx.add_job(manual_release=True)
        self.jobs.triage_report(triager, {"job_id": job["id"], "decision": "run", "key": "a" * 64, "reason": "Small.",
                                          "confidence": 0.99, "size": "small", "outside_effects": False, "model": "m"})
        self.refused("manual_release_required", self.jobs.release, triager, job["id"])
        self.assertEqual(self.jobs.get_job(job["id"])["status"], "held")

    def test_it_is_yes_or_no_and_only_for_a_coding_job(self):
        self.refused("invalid_field", self.fx.add_job, manual_release="yes")
        self.refused("invalid_field", self.fx.add_job, manual_release=True, kind="research",
                     ticket_refs=[TICKET, "tracker:DEMO-13"])

    def test_a_database_from_before_gets_the_column(self):
        path = self.fx.store.database_path
        connection = sqlite3.connect(path)
        connection.execute("ALTER TABLE jobs DROP COLUMN manual_release") if sqlite3.sqlite_version_info >= (3, 35) else None
        connection.commit()
        connection.close()
        Store(self.fx.state_dir, self.fx.config)
        connection = sqlite3.connect(path)
        self.assertIn("manual_release", [row[1] for row in connection.execute("PRAGMA table_info(jobs)")])
        connection.close()

    def test_research_takes_no_single_task_ref(self):
        error = self.refused("invalid_field", self.fx.add_job, kind="research", task_ref=TICKET,
                             ticket_refs=[TICKET, "tracker:DEMO-13"])
        self.assertEqual(error.details["field"], "task_ref")


class OneJobForATaskTests(AdmissionCase):
    def test_a_ticket_that_has_a_job_is_not_sent_again(self):
        self.fx.add_job(task_ref=TICKET)
        self.assertEqual(self.refused("task_already_sent", self.fx.add_job, task_ref=TICKET).details["ref"], TICKET)

    def test_research_and_code_hold_the_same_ticket(self):
        self.fx.add_job(kind="research", ticket_refs=[TICKET, "tracker:DEMO-13"])
        self.refused("task_already_sent", self.fx.add_job, task_ref="tracker:DEMO-13")

    def test_free_text_may_be_used_again(self):
        for ref in ("the login page", "notes:login"):
            self.fx.add_job(task_ref=ref)
            self.fx.add_job(task_ref=ref)

    def test_a_job_that_was_cancelled_holds_nothing_and_is_not_revived_beside_a_newer_one(self):
        old = self.fx.add_job(task_ref=TICKET)
        self.jobs.cancel(self.fx.approver, old["id"], {})
        new = self.fx.add_job(task_ref=TICKET)
        self.refused("task_already_sent", self.jobs.requeue, self.fx.approver, old["id"])
        self.jobs.cancel(self.fx.approver, new["id"], {})
        self.assertEqual(self.jobs.requeue(self.fx.approver, old["id"])["status"], "held")

    def test_nor_by_restoring_it_from_the_trash(self):
        old = self.fx.add_job(task_ref=TICKET)
        self.jobs.cancel(self.fx.approver, old["id"], {})
        self.fx.add_job(task_ref=TICKET)
        number = next(item["n"] for item in self.jobs.read_trash()["items"] if item["ref"] == old["id"])
        self.refused("task_already_sent", self.jobs.restore_from_trash, self.fx.approver, str(number))
        self.assertEqual(self.jobs.get_job(old["id"])["status"], "cancelled")

    def test_an_old_failed_job_of_a_sources_task_is_not_revived_beside_the_one_that_holds_it(self):
        revision = self.fx.offer("demo-1")["tracker:demo-1"]
        old = self.fx.sources.approve(self.fx.approver, "tracker", "demo-1", {"revision": revision})["job"]
        self.jobs.cancel(self.fx.approver, old["id"], {})
        self.fx.sources.approve(self.fx.approver, "tracker", "demo-1", {"revision": revision})
        self.refused("task_already_sent", self.jobs.requeue, self.fx.approver, old["id"])


if __name__ == "__main__":
    unittest.main()
