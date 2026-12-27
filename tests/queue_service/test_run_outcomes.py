"""Run outcomes (SPEC, The trace): what each run came to, kept where it can be
counted, read as a 14 day window and written to a file for The tracker."""
from __future__ import annotations

import json
import os
import sqlite3
import stat
import tempfile
import unittest

from queue_service import results, run_outcomes
from queue_service.errors import ServiceError
from tests.queue_service.support import REPO, SESSION_A, SHA_1, SHA_2, ServiceFixture, result_of
from tests.queue_service.test_api import ServerTestCase

DAY = 24 * 3600
SELF_REPORT = {"status": "done", "summary": "Fixed the thing. Tests pass.", "blockers": [], "follow_ups": ["Deploy it"]}
RUN = {"final_response": "Fixed the thing. Tests pass.", "final_response_source": "answer", "self_report": SELF_REPORT}


class OutcomeTestCase(unittest.TestCase):
    config_overrides = None

    def setUp(self):
        self.f = ServiceFixture(self.config_overrides)
        self.jobs = self.f.jobs
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO]})

    def tearDown(self):
        self.f.cleanup()

    def running_job(self, **fields) -> dict:
        job = self.f.add_released_job(**fields)
        claimed = self.jobs.claim(self.f.buildbox)["job"]
        assert claimed["id"] == job["id"]
        self.jobs.start(self.f.buildbox, job["id"], {"session_id": SESSION_A, "branch": claimed["branch"]})
        return claimed

    def report_ready(self, job: dict, run=None, head_sha: str = SHA_1) -> dict:
        results.put(self.jobs, self.f.buildbox, job["id"], result_of(self.jobs.get_job(job["id"]), head_sha))
        body = {"outcome": "ready", "head_sha": head_sha, "cost_usd": 0.5, "duration_ms": 1200}
        if run is not None:
            body["run"] = run
        return self.jobs.report(self.f.buildbox, job["id"], body)

    def report_failed(self, job: dict, failure_mode: str, note: str = "it broke", **run) -> dict:
        return self.jobs.report(self.f.buildbox, job["id"], {"outcome": "failed", "note": note,
                                                             "run": dict(run, failure_mode=failure_mode)})

    def outcomes(self, **query) -> list:
        return self.jobs.read_run_outcomes(**query)["outcomes"]


class StatusTests(unittest.TestCase):
    LISTS = {"paused_failure_modes": ["paused"], "blocked_failure_modes": ["needs_attention", "ci_config_changed"]}

    def status(self, outcome, failure_mode=None, self_report=None):
        return run_outcomes.status_of(outcome, failure_mode, self_report, self.LISTS)

    def test_a_delivered_run_is_completed(self):
        self.assertEqual(self.status("ready"), "completed")
        self.assertEqual(self.status("research"), "completed")

    def test_a_failed_run_is_failed(self):
        self.assertEqual(self.status("failed", "timed_out"), "failed")
        self.assertEqual(self.status("failed"), "failed")

    def test_a_turn_that_stopped_with_work_outstanding_is_paused(self):
        self.assertEqual(self.status("failed", "paused"), "paused")

    def test_a_failure_on_the_blocked_list_is_blocked(self):
        self.assertEqual(self.status("failed", "needs_attention"), "blocked")
        self.assertEqual(self.status("failed", "ci_config_changed"), "blocked")

    def test_a_finished_run_that_says_it_was_blocked_is_blocked(self):
        self.assertEqual(self.status("ready", None, {"status": "blocked"}), "blocked")

    def test_a_finished_run_that_says_partial_is_completed(self):
        self.assertEqual(self.status("ready", None, {"status": "partial"}), "completed")

    def test_a_failed_run_cannot_call_itself_done(self):
        self.assertEqual(self.status("failed", "timed_out", {"status": "done"}), "failed")


class CleanRunTests(unittest.TestCase):
    LIMITS = {"final_response_max": 20, "self_report_summary_max": 10, "self_report_item_max": 8,
              "self_report_items_max": 2, "failure_mode_max": 60}

    def clean(self, run):
        return run_outcomes.clean_run(run, self.LIMITS)

    def test_no_run_gives_empty_fields_and_no_problems(self):
        cleaned = self.clean(None)
        self.assertEqual((cleaned["final_response"], cleaned["self_report"], cleaned["failure_mode"],
                          cleaned["problems"]), (None, None, None, []))

    def test_a_run_that_is_not_an_object_is_dropped_and_named(self):
        self.assertEqual(self.clean("nonsense")["problems"], ["run"])

    def test_a_long_final_response_is_cut_and_marked(self):
        cleaned = self.clean({"final_response": "x" * 50, "final_response_source": "result"})
        self.assertEqual((len(cleaned["final_response"]), cleaned["final_response_cut"]), (20, True))

    def test_bad_fields_are_dropped_and_named_and_good_ones_kept(self):
        cleaned = self.clean({"final_response": 7, "final_response_source": "elsewhere", "failure_mode": "Bad Mode!",
                              "self_report": {"status": "winning"}})
        self.assertEqual(sorted(cleaned["problems"]),
                         ["failure_mode", "final_response", "final_response_source", "self_report"])
        self.assertIsNone(cleaned["self_report"])

    def test_a_self_report_keeps_its_four_fields_cut_to_size(self):
        cleaned = self.clean({"self_report": {"status": "partial", "summary": "s" * 30, "extra": 1,
                                              "blockers": ["b" * 20, "two", "three"], "follow_ups": []}})
        self.assertEqual(cleaned["self_report"], {"status": "partial", "summary": "s" * 10,
                                                  "blockers": ["b" * 8, "two"], "follow_ups": []})
        self.assertEqual(cleaned["problems"], [])


class StoredOutcomeTests(OutcomeTestCase):
    def test_a_result_leaves_a_completed_outcome_with_what_the_run_said(self):
        job = self.running_job(task_ref="tracker:ITEM-9")
        self.report_ready(job, RUN)
        [outcome] = self.outcomes()
        self.assertEqual(
            {key: outcome[key] for key in ("job_id", "attempt", "round", "status", "outcome", "job_status", "machine",
                                           "session_id", "final_response", "final_response_source", "self_report",
                                           "head_sha", "cost_usd", "duration_ms", "failure_mode", "problems")},
            {"job_id": job["id"], "attempt": 1, "round": 0, "status": "completed", "outcome": "ready",
             "job_status": "in_review", "machine": "buildbox", "session_id": SESSION_A,
             "final_response": RUN["final_response"], "final_response_source": "answer", "self_report": SELF_REPORT,
             "head_sha": SHA_1, "cost_usd": 0.5, "duration_ms": 1200, "failure_mode": None, "problems": []})
        self.assertEqual((outcome["repo"], outcome["title"], outcome["kind"], outcome["task_ref"]),
                         (REPO, "Fix the thing", "code", "tracker:ITEM-9"))

    def test_a_failed_report_keeps_its_failure_mode_and_sentence(self):
        job = self.running_job()
        self.report_failed(job, "timed_out", note="the turn ran past 3600 seconds and was killed",
                           final_response="Still running the tests", final_response_source="transcript")
        [outcome] = self.outcomes()
        self.assertEqual((outcome["status"], outcome["failure_mode"], outcome["note"], outcome["job_status"],
                          outcome["final_response_source"]),
                         ("failed", "timed_out", "the turn ran past 3600 seconds and was killed", "failed", "transcript"))

    def test_the_report_event_carries_the_status_and_failure_mode(self):
        job = self.running_job()
        self.report_failed(job, "paused")
        event = [e for e in self.f.events(job["id"]) if e["kind"] == "run.failed"][0]
        self.assertEqual((event["detail"]["run_status"], event["detail"]["failure_mode"]), ("paused", "paused"))

    def test_a_report_from_a_worker_that_sends_no_run_still_leaves_an_outcome(self):
        job = self.running_job()
        self.report_ready(job)
        [outcome] = self.outcomes()
        self.assertEqual((outcome["status"], outcome["final_response"], outcome["self_report"]),
                         ("completed", None, None))

    def test_a_malformed_run_never_refuses_the_report(self):
        job = self.running_job()
        reported = self.report_ready(job, {"final_response": ["not", "text"], "self_report": "nope"})
        self.assertEqual(reported["status"], "in_review")
        self.assertEqual(sorted(self.outcomes()[0]["problems"]), ["final_response", "self_report"])

    def test_a_finished_run_that_says_blocked_is_blocked_and_still_in_review(self):
        job = self.running_job()
        reported = self.report_ready(job, {"self_report": dict(SELF_REPORT, status="blocked", blockers=["No API key"])})
        self.assertEqual((reported["status"], self.outcomes()[0]["status"]), ("in_review", "blocked"))

    def test_each_round_leaves_its_own_outcome(self):
        job = self.running_job()
        self.report_ready(job, RUN)
        self.jobs.send_back(self.f.approver, job["id"], {"note": "Also fix the other thing"})
        self.f.clock.advance(5)
        self.jobs.claim(self.f.buildbox)
        self.jobs.start(self.f.buildbox, job["id"], {"session_id": SESSION_A, "branch": job["branch"]})
        self.report_ready(job, dict(RUN, final_response="Fixed the other thing too."), head_sha=SHA_2)
        self.assertEqual([(o["round"], o["final_response"]) for o in self.outcomes()],
                         [(1, "Fixed the other thing too."), (0, RUN["final_response"])])

    def test_it_says_how_that_very_commit_went_out_once_it_did(self):
        job = self.running_job()
        self.report_ready(job, RUN)
        self.f.accept(job["id"])
        self.assertEqual([(o["how"], o["pr_url"]) for o in self.outcomes()], [(None, None)])
        url = self.f.deliver(self.f.buildbox, job["id"])["pr_url"]
        self.assertEqual([(o["how"], o["pr_url"]) for o in self.outcomes()], [("pull_request", url)])
        self.jobs.send_back(self.f.approver, job["id"], {"note": "Also fix the other thing"})
        self.f.clock.advance(5)
        self.jobs.claim(self.f.buildbox)
        self.jobs.start(self.f.buildbox, job["id"], {"session_id": SESSION_A, "branch": job["branch"]})
        self.report_ready(job, RUN, head_sha=SHA_2)
        self.assertEqual([(o["round"], o["pr_url"]) for o in self.outcomes()], [(1, None), (0, url)])

    def test_an_outcome_cannot_be_changed_or_removed(self):
        self.report_ready(self.running_job(), RUN)
        connection = sqlite3.connect(self.f.store.database_path)
        try:
            for statement in ("UPDATE run_outcomes SET status = 'completed'", "DELETE FROM run_outcomes"):
                with self.assertRaises(sqlite3.DatabaseError) as raised:
                    connection.execute(statement)
                self.assertIn("append-only", str(raised.exception))
        finally:
            connection.close()


class WindowTests(OutcomeTestCase):
    # These count failures. Starting one again by itself is tested in test_failures.py.
    config_overrides = {"recovery": {"technical_limit": 0, "interrupted_limit": 0}}

    def fail_a_job(self, failure_mode: str) -> dict:
        job = self.running_job()
        self.report_failed(job, failure_mode)
        return job

    def test_the_default_read_is_the_last_fourteen_days(self):
        old = self.fail_a_job("timed_out")
        self.f.clock.advance(15 * DAY)
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO]})
        recent = self.fail_a_job("no_new_commit")
        answer = self.jobs.read_run_outcomes()
        self.assertEqual([o["job_id"] for o in answer["outcomes"]], [recent["id"]])
        self.assertEqual((answer["window_days"], answer["since"]), (14, self.f.clock.now - 14 * DAY))
        self.assertEqual([o["job_id"] for o in self.outcomes(since=0)], [recent["id"], old["id"]])

    def test_counts_and_failure_modes_cover_the_window(self):
        for mode in ("timed_out", "no_new_commit", "timed_out", "paused"):
            self.fail_a_job(mode)
            self.f.clock.advance(60)
        self.report_ready(self.running_job(), RUN)
        answer = self.jobs.read_run_outcomes()
        self.assertEqual(answer["counts"], {"completed": 1, "failed": 3, "paused": 1, "blocked": 0})
        self.assertEqual([(m["mode"], m["status"], m["count"]) for m in answer["failure_modes"]],
                         [("timed_out", "failed", 2), ("no_new_commit", "failed", 1), ("paused", "paused", 1)])
        self.assertEqual(answer["failure_modes"][0]["last_at"], self.f.clock.now - 2 * 60)

    def test_a_blocked_run_with_no_failure_mode_counts_as_self_reported(self):
        self.report_ready(self.running_job(), {"self_report": dict(SELF_REPORT, status="blocked")})
        self.assertEqual([(m["mode"], m["status"]) for m in self.jobs.read_run_outcomes()["failure_modes"]],
                         [("self_reported", "blocked")])

    def test_outcomes_can_be_read_by_status_and_by_job(self):
        failed = self.fail_a_job("timed_out")
        self.report_ready(self.running_job(), RUN)
        self.assertEqual([o["job_id"] for o in self.outcomes(statuses=["failed", "paused"])], [failed["id"]])
        self.assertEqual([o["job_id"] for o in self.outcomes(job_id=failed["id"])], [failed["id"]])

    def test_an_unknown_status_is_refused(self):
        with self.assertRaises(ServiceError) as raised:
            self.jobs.read_run_outcomes(statuses=["winning"])
        self.assertEqual((raised.exception.status, raised.exception.code), (400, "invalid_query"))


class TruncatedReadTests(OutcomeTestCase):
    config_overrides = {"run_outcomes": {"read_max": 2}}

    def test_a_read_past_the_maximum_says_it_left_older_ones_out_and_still_counts_them(self):
        for _ in range(3):
            self.report_failed(self.running_job(), "timed_out")
            self.f.clock.advance(1)
        answer = self.jobs.read_run_outcomes()
        self.assertEqual((len(answer["outcomes"]), answer["truncated"], answer["counts"]["failed"]), (2, True, 3))


class ExportTests(OutcomeTestCase):
    config_overrides = {"run_outcomes": {"export_final_response_max": 12}}

    def setUp(self):
        super().setUp()
        self.folder = tempfile.mkdtemp(prefix="lk-export-test-")
        self.path = os.path.join(self.folder, "tracker", "lightkeeper", "run-outcomes.json")

    def tearDown(self):
        super().tearDown()
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)

    def exported(self) -> dict:
        with open(self.path, encoding="utf-8") as handle:
            return json.load(handle)

    def test_no_path_means_no_file_and_no_problem(self):
        self.report_ready(self.running_job(), RUN)
        self.assertIsNone(self.jobs.export_run_outcomes())
        self.assertFalse(os.path.exists(self.path))

    def test_the_window_is_written_under_its_contract_private_to_the_owner(self):
        self.jobs.run_outcomes_export_path = self.path
        job = self.running_job()
        self.report_ready(job, RUN)
        self.assertIsNone(self.jobs.export_run_outcomes())
        exported = self.exported()
        self.assertEqual((exported["contract"], exported["window_days"], exported["counts"]["completed"]),
                         ("lk-run-outcomes/1", 14, 1))
        self.assertEqual(exported["outcomes"][0]["job_id"], job["id"])
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.path)).st_mode), 0o700)
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["run-outcomes.json"])

    def test_the_file_carries_a_shorter_final_response_and_says_so(self):
        self.jobs.run_outcomes_export_path = self.path
        self.report_ready(self.running_job(), RUN)
        self.jobs.export_run_outcomes()
        outcome = self.exported()["outcomes"][0]
        self.assertEqual((outcome["final_response"], outcome["final_response_cut"]), ("Fixed the th", True))
        self.assertEqual(self.outcomes()[0]["final_response"], RUN["final_response"])

    def test_a_lightkeeper_token_in_what_a_run_wrote_is_redacted_in_the_file(self):
        self.jobs.run_outcomes_export_path = self.path
        token = "lk_" + "ab" * 32
        self.report_failed(self.running_job(), "result_error", note="saw " + token,
                           self_report={"status": "blocked", "summary": "x", "blockers": [token], "follow_ups": []})
        self.jobs.export_run_outcomes()
        with open(self.path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn(token, text)
        self.assertIn("[redacted]", text)

    def test_a_write_that_fails_is_answered_as_a_problem_and_raises_nothing(self):
        blocker = os.path.join(self.folder, "a-file")
        with open(blocker, "w") as handle:
            handle.write("in the way")
        self.jobs.run_outcomes_export_path = os.path.join(blocker, "run-outcomes.json")
        self.report_ready(self.running_job(), RUN)
        self.assertIn("run-outcomes.json", self.jobs.export_run_outcomes())


class ExportPathTests(unittest.TestCase):
    def test_the_path_comes_from_the_environment_and_must_be_absolute(self):
        config = ServiceFixture().config
        name = config["run_outcomes"]["export_path_env"]
        self.assertEqual(name, "LIGHTKEEPER_RUN_OUTCOMES_EXPORT")
        self.assertIsNone(run_outcomes.export_path(config, {}))
        self.assertIsNone(run_outcomes.export_path(config, {name: ""}))
        self.assertEqual(run_outcomes.export_path(config, {name: "/tmp/x/run-outcomes.json"}), "/tmp/x/run-outcomes.json")
        with self.assertRaises(ValueError):
            run_outcomes.export_path(config, {name: "relative/run-outcomes.json"})


class RunOutcomesApiTests(ServerTestCase):
    def test_who_reads_everything_reads_the_window_and_a_bad_status_is_400(self):
        fixture = self.fixture
        fixture.jobs.heartbeat(fixture.buildbox, {"state": "ready", "repos": [REPO]})
        job = fixture.add_released_job()
        fixture.run_to_review(fixture.buildbox, job["id"])
        for token in (self.sender, self.reader, self.approver):
            status, data = self.request("GET", "/v1/run_outcomes", token)
            self.assertEqual((status, [o["job_id"] for o in data["outcomes"]]), (200, [job["id"]]))
        status, data = self.request("GET", "/v1/run_outcomes?status=failed&job=" + job["id"], self.reader)
        self.assertEqual((status, data["outcomes"]), (200, []))
        status, data = self.request("GET", "/v1/run_outcomes?status=winning", self.reader)
        self.assertEqual((status, data["error"]["code"]), (400, "invalid_query"))

    def test_since_takes_a_real_unix_time(self):
        # Every unix time since 2001 has ten digits; the service once refused them all.
        fixture = self.fixture
        fixture.jobs.heartbeat(fixture.buildbox, {"state": "ready", "repos": [REPO]})
        job = fixture.add_released_job()
        fixture.run_to_review(fixture.buildbox, job["id"])
        hour_ago, hour_ahead = int(fixture.clock() - 3600), int(fixture.clock() + 3600)
        status, data = self.request("GET", "/v1/run_outcomes?since={}".format(hour_ago), self.reader)
        self.assertEqual((status, [o["job_id"] for o in data["outcomes"]]), (200, [job["id"]]))
        status, data = self.request("GET", "/v1/run_outcomes?since={}".format(hour_ahead), self.reader)
        self.assertEqual((status, data["outcomes"]), (200, []))
        self.assertEqual(self.request("GET", "/v1/run_outcomes?since=1e9", self.reader)[0], 400)

    def test_a_report_over_http_writes_the_file(self):
        fixture = self.fixture
        folder = tempfile.mkdtemp(prefix="lk-export-http-")
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        fixture.jobs.run_outcomes_export_path = os.path.join(folder, "run-outcomes.json")
        fixture.jobs.heartbeat(fixture.buildbox, {"state": "ready", "repos": [REPO]})
        job = fixture.add_released_job()
        self.request("POST", "/v1/claims", self.buildbox, {})
        claimed = fixture.jobs.get_job(job["id"])
        self.request("POST", "/v1/jobs/%s/start" % job["id"], self.buildbox, {"session_id": SESSION_A, "branch": claimed["branch"]})
        status, _ = self.request("POST", "/v1/jobs/%s/report" % job["id"], self.buildbox,
                                 {"outcome": "failed", "note": "it broke", "run": {"failure_mode": "timed_out"}})
        self.assertEqual(status, 200)
        with open(fixture.jobs.run_outcomes_export_path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["failure_modes"][0]["mode"], "timed_out")


if __name__ == "__main__":
    unittest.main()
