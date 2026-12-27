"""The job list Today reads (SPEC, The API): what your press is about comes with it, in one answer."""
from __future__ import annotations

import unittest

from queue_service import review_gate
from tests.queue_service.support import REPO
from tests.queue_service.test_api import ServerTestCase
from tests.queue_service.test_execution_graph import GraphCase


class SummaryTests(GraphCase):
    version = 2

    def verified_job(self):
        self.start_graph()
        self.advance(dict(verdict="confirmed", evidence="imports.py:4", problem="race", approach="lock",
                          scope="imports", risks=[], ready=True,
                          criteria=[dict(id="A", ref=self.id, expected="atomic", method="test race")]))
        self.advance(dict(verdict="confirmed", evidence="imports.py:9", order_holds=True))
        self.advance(dict(status="done", explanation="Locked the import.", blockers=[], tests=["test race"], actions=[
            {"id": "migrate", "instruction": "Run the migration first.", "effect": "blocks_merge"}]), head="2" * 40)
        self.advance(dict(criteria=[dict(id="A", result="met", evidence="ran it")], high_alert=False,
                          summary="ok"), head="2" * 40)
        self.ready()
        return self.id

    def today(self):
        return {job["id"]: job for job in self.jobs.list_jobs(view="today")}

    def test_the_summary_says_what_the_review_packet_says(self):
        job_id = self.verified_job()
        summary = self.today()[job_id]["review_summary"]
        with self.f.store.reading() as db:
            packet = review_gate.packet(db, self.jobs._load(db, job_id), self.f.clock(), self.jobs.config["graph"])
        self.assertEqual(set(summary), set(packet) - {"parent", "summary"})
        for name in summary:
            if name == "actions":
                self.assertEqual(summary[name], [{key: a[key] for key in ("id", "state", "effect")}
                                                 for a in packet[name] if "id" in a])
            else:
                self.assertEqual(summary[name], packet[name], name)

    def test_the_plain_list_carries_none_of_it(self):
        self.verified_job()
        self.assertNotIn("review_summary", self.jobs.list_jobs()[0])

    def test_a_job_with_no_report_has_no_summary(self):
        self.start_graph()
        with self.f.store.transaction() as db:
            db.execute("UPDATE jobs SET status = 'in_review' WHERE id = ?", (self.id,))
        self.assertNotIn("review_summary", self.today()[self.id])

    def test_a_planned_research_job_brings_the_check_of_its_runs(self):
        job = self.f.add_job(kind="research", ticket_refs=["tracker:DEMO-1", "tracker:DEMO-2"])
        with self.f.store.transaction() as db:
            db.execute("UPDATE jobs SET status = 'planned' WHERE id = ?", (job["id"],))
        self.assertEqual(self.today()[job["id"]]["assessment"], self.jobs.plan_assessment(job["id"]))


class RoleTests(ServerTestCase):
    def get(self, query, token):
        status, data = self.request("GET", "/v1/jobs?" + query, token)
        return status, data

    def test_the_view_is_the_approvers_alone(self):
        self.assertEqual(self.get("view=today", self.approver)[0], 200)
        for token in (self.buildbox, self.sender):
            self.assertEqual(self.get("view=today", token)[0], 403)

    def test_no_other_view_exists(self):
        status, data = self.get("view=all", self.approver)
        self.assertEqual((status, data["error"]["code"]), (400, "invalid_query"))


if __name__ == "__main__":
    unittest.main()
