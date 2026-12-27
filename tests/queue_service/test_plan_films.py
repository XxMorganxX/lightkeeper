"""Films of a consolidation (SPEC, Films): who may write one, when, and where it shows."""
from __future__ import annotations

from tests.queue_service.test_plan_check import PlanCheckTestCase, plan

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"film" * 20


class PlanFilmTests(PlanCheckTestCase):
    def reported(self):
        job = self.running_research()["id"]
        self.assertEqual(self.put_report(job, plan())[0], 200)
        self.assertEqual(self.video(job), 409)  # still running: the plan comes first
        self.assertEqual(self.request("POST", "/v1/jobs/{}/report".format(job), self.buildbox, {"outcome": "research"})[0], 200)
        return job

    def video(self, job, token=None, attempt="-1"):
        return self.request("PUT", "/v1/films/research_plan/{}{}/video".format(job, attempt), token or self.buildbox, MP4)[0]

    def stored(self, job):
        return self.request("GET", "/v1/jobs/{}/research_report".format(job), self.reader)[1]

    def record(self, job, sha):
        return self.request("PUT", "/v1/films/research_plan/{}-1".format(job), self.buildbox, {
            "outcome": "made", "note": None, "subject_sha256": sha, "storyboard": {"title": "T", "scenes": []},
            "seconds": 41.5, "model": "gpt-6.3-astra"})[0]

    def test_the_film_shows_beside_the_report_and_changes_nothing_in_it(self):
        job = self.reported()
        before = self.stored(job)
        self.assertIsNone(before["film"])
        self.assertEqual((self.video(job), self.record(job, before["sha256"])), (200, 200))
        after = self.stored(job)
        self.assertEqual((after["film"]["outcome"], after["film"]["seconds"]), ("made", 41.5))
        self.assertEqual((after["sha256"], after["report"]), (before["sha256"], before["report"]))
        approved = self.request("POST", "/v1/jobs/{}/approve_plan".format(job), self.approver, {"sha256": before["sha256"]})
        self.assertEqual(approved[0], 200)

    def test_only_the_machine_that_researched_that_attempt_writes_one(self):
        job = self.reported()
        self.assertEqual(self.video(job, token=self.desk), 403)
        self.assertEqual(self.video(job, token=self.approver), 403)
        for attempt in ("-2", "", "-01"):
            self.assertEqual(self.video(job, attempt=attempt), 404, attempt)
        self.assertEqual(self.video("jb_ffffffffffff"), 404)
        self.assertEqual(self.video(job), 200)
