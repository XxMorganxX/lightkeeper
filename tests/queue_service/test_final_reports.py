import base64
import hashlib
import json
import sqlite3

from queue_service.errors import ServiceError
from queue_service.store import Store
from tests.queue_service.test_run_outcomes import OutcomeTestCase, SESSION_A


class ReportTests(OutcomeTestCase):
    def test_exact_answers_and_replay(self):
        job = self.running_job()
        text = "é\n" * 15000 + "last line"
        raw = json.dumps({"structured_output": {"summary": "short", "explanation": text}},
                         ensure_ascii=False).encode()
        for start, end in [(0, 81), (0, 81), (81, len(raw))]:
            chunk = dict(data=base64.b64encode(raw[start:end]).decode(), total=len(raw),
                         offset=start, sha256=hashlib.sha256(raw).hexdigest(),
                         session_id=SESSION_A, attempt=1, round=0)
            with self.assertRaises(ServiceError):
                self.jobs.put_answer(self.f.desk, job["id"], 0, chunk)
            self.jobs.put_answer(self.f.buildbox, job["id"], 0, chunk)
        self.jobs.report(self.f.buildbox, job["id"], {"outcome": "failed", "note": "push failed"})
        self.f.clock.advance(15 * 86400)
        Store(self.f.state_dir, self.f.config)
        self.assertNotIn("last line", str(self.jobs.final_reports(job["id"])))
        report = self.jobs.final_reports(job["id"], 1, 0)["report"]
        self.assertEqual(report["answers"][0]["structured_output"]["explanation"], text)
        self.assertEqual(report["health"], "failed")
        with self.f.store.transaction() as db:
            for table in ("final_reports", "final_answers"):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("DELETE FROM " + table)

    def test_cancel_and_stalled_requeue(self):
        for action in ("cancel", "requeue"):
            job = self.running_job()
            if action == "cancel":
                self.jobs.cancel(self.f.approver, job["id"], {})
            else:
                self.f.clock.advance(10000)
                self.jobs.requeue(self.f.approver, job["id"])
            rows = self.jobs.final_reports(job["id"])["reports"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["capture"], "missing")

    def test_late_upload_is_linked_without_rewriting_the_verdict(self):
        job = self.running_job()
        self.jobs.cancel(self.f.approver, job["id"], {})
        original = self.jobs.final_reports(job["id"], 1, 0)
        raw = json.dumps({"result": "Recovered original"}).encode()
        chunk = dict(session_id=SESSION_A, attempt=1, round=0, recovery=True,
                     data=base64.b64encode(raw).decode(), offset=0, total=len(raw),
                     sha256=hashlib.sha256(raw).hexdigest())
        with self.assertRaises(ServiceError):
            self.jobs.put_answer(self.f.desk, job["id"], 0, chunk)
        for _ in range(2):
            self.assertTrue(self.jobs.put_answer(self.f.buildbox, job["id"], 0, chunk)["stored"])
        latest = self.jobs.final_reports(job["id"], 1, 0)
        self.assertEqual(original["report"], latest["report"])
        self.assertEqual(latest["report"]["capture"], "missing")
        recovered, = latest["supplements"]
        self.assertEqual(recovered["report_digest"], original["digest"])
        self.assertEqual(recovered["answer"]["result"], "Recovered original")
