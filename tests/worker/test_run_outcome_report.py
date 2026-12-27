"""What a round's report says about the run itself (SPEC, The trace): the run's
structured answer, what it said last and where that text came from, and the key of a failure."""

from __future__ import annotations

import base64
import hashlib
import json
import unittest

from tests.worker.fakes import make_job
from tests.worker.helpers import TempDirTestCase, test_config
from tests.worker.test_loop import JOB, LoopTestCase
from tests.worker.test_research_loop import REPORT, ResearchLoopTestCase
from worker import config as worker_config
from worker import policy
from worker.transcripts import last_assistant_text

ANSWER = {"status": "partial", "summary": "Added the importer. The exporter is not done.",
          "blockers": ["The exporter needs an API key the run does not have"], "follow_ups": ["Decide on the key"]}


class StructuredAnswerTests(LoopTestCase):
    def test_a_coding_turn_is_asked_for_the_structured_answer(self):
        self.queue_job()
        self.worker.run_once()
        [call] = [json.loads(line) for line in (self.bin / "claude.calls").read_text().splitlines()]
        schema = json.loads(call["argv"][call["argv"].index("--json-schema") + 1])
        self.assertEqual(sorted(schema["properties"]), sorted(worker_config.RUN_REPORT_FIELDS))

    def test_the_answer_is_reported_as_the_runs_self_report_and_its_summary_as_the_final_response(self):
        self.scenario(commit=True, structured_output=ANSWER)
        self.queue_job()
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "ready")
        self.assertEqual(report["run"], {"failure_mode": None, "final_response": ANSWER["summary"],
                                         "final_response_source": "answer", "self_report": ANSWER})

    def test_the_pull_request_shows_the_summary_in_words_not_the_answer_as_json(self):
        self.scenario(commit=True, structured_output=ANSWER)
        self.queue_job()
        self.worker.run_once()
        self.deliver()
        body = self.prs.created[0]["body"]
        self.assertIn(ANSWER["summary"], body)
        self.assertNotIn('"blockers"', body)

    def test_a_run_that_gives_no_structured_answer_still_has_a_result(self):
        self.scenario(commit=True, summary="Made the change in prose.")
        self.queue_job()
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "ready")
        self.deliver()
        self.assertNotIn("Made the change in prose.", json.dumps([self.prs.created, self.service.events, list(self.service.results.values())]))
        self.assertEqual(report["run"], {"failure_mode": None, "final_response": "Made the change in prose.",
                                         "final_response_source": "result", "self_report": None})

    def test_a_feedback_round_is_asked_for_the_structured_answer_too(self):
        self.queue_job()
        self.worker.run_once()
        self.service.send_back(JOB, "Also fix the other thing")
        self.service.offer(JOB, resume=True, feedback="Also fix the other thing")
        self.worker.run_once()
        calls = [json.loads(line) for line in (self.bin / "claude.calls").read_text().splitlines()]
        self.assertTrue(all("--json-schema" in call["argv"] for call in calls))
        self.assertEqual(len(calls), 2)

    def test_a_long_final_response_is_cut_to_the_workers_limit(self):
        self.scenario(commit=True, summary="x" * 500)
        self.build(final_response_max_chars=100)
        self.queue_job()
        self.worker.run_once()
        self.assertEqual(len(self.report()["run"]["final_response"]), 100)


class PrivateAnswerTests(LoopTestCase):
    def uploaded(self):
        chunks = self.service.answers
        self.assertTrue(chunks)
        raw = b""
        for job_id, seq, body in chunks:
            self.assertEqual((job_id, seq, body["attempt"], body["round"]), (JOB, 0, 1, 0))
            self.assertEqual(body["offset"], len(raw))
            part = base64.b64decode(body["data"])
            self.assertLessEqual(len(part), 100 * 1024)
            raw += part
        self.assertEqual((len(raw), hashlib.sha256(raw).hexdigest()), (body["total"], body["sha256"]))
        return json.loads(raw)

    def test_preserves_both_originals_of_a_run_that_came_to_no_result(self):
        answer = dict(ANSWER, explanation="☀" * 25000 + "\n\nEND-private")
        self.scenario(commit=False, structured_output=answer)
        self.queue_job()
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertGreater(len(self.service.answers), 1)
        self.assertEqual(self.uploaded(), dict(structured_output=answer, result=json.dumps(answer), fallback=None))
        self.assertNotIn("END-private", json.dumps([self.service.events, self.report()]))

    def test_outage_retries_private_spool_before_reporting_after_restart(self):
        self.scenario(commit=True, summary="words")
        self.queue_job()
        self.service.unreachable_calls.add("put_answer")
        self.worker.run_once()
        self.assertFalse(self.service.reports)
        [path] = (self.state_dir / "pending-answers").glob("*.json")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.service.unreachable_calls.clear()
        self.build()
        self.worker.run_once()
        self.assertEqual(self.uploaded(), dict(structured_output=None, result="words", fallback=None))
        self.assertEqual(self.report()["outcome"], "ready")
        self.assertFalse(path.exists())
        self.assertEqual(len(self.service.results), 1)

    def test_fallback_stays_labelled_and_is_never_the_previous_round(self):
        self.scenario(commit=True, summary="Old reply")
        self.queue_job()
        self.worker.run_once()
        self.service.send_back(JOB, "again")
        self.service.offer(JOB, resume=True)
        self.scenario(no_output=True, summary="")
        self.worker.run_once()
        self.assertEqual(len(self.service.answers), 1)
        self.assertIsNone(self.report()["run"]["final_response"])

    def test_recovery_between_turn_and_spool_reads_the_original_result_file(self):
        from unittest.mock import patch
        self.scenario(commit=True, structured_output=dict(ANSWER, explanation="kept"))
        self.queue_job()
        with patch.object(self.worker, "_capture", side_effect=SystemExit), self.assertRaises(SystemExit):
            self.worker.run_once()
        self.build()
        self.worker.run_once()
        self.assertEqual(self.uploaded()["structured_output"]["explanation"], "kept")
        self.assertEqual(self.report()["run"]["failure_mode"], "worker_restarted")

    def test_refusal_retains_private_answer_and_marks_report(self):
        from unittest.mock import patch
        from worker.service_client import ServiceError
        self.queue_job()
        with patch.object(self.service, "put_answer", side_effect=ServiceError(413, "too_large", "secret")):
            self.worker.run_once()
        self.assertIn("refused", self.report()["capture_error"])
        self.assertTrue(list((self.state_dir / "pending-answers").glob("*.refused")))
        self.assertNotIn("secret", json.dumps(self.service.events))

    def test_empty_reply_is_missing(self):
        self.scenario(commit=False, summary="")
        self.queue_job()
        self.worker.run_once()
        self.assertFalse(self.service.answers)


class FailureModeTests(LoopTestCase):
    def failed_run(self, **scenario):
        self.scenario(**scenario)
        self.queue_job()
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        return report["run"]

    def test_a_turn_that_failed_names_its_failure(self):
        # The hook says why in a known word (`authentication_failed`), so the failure is named for it.
        self.assertEqual(self.failed_run(commit=True, stop="failure")["failure_mode"], "login_failed")

    def test_a_paused_turn_is_named_paused(self):
        self.assertEqual(self.failed_run(commit=True, stop="paused")["failure_mode"], "paused")

    def test_a_run_with_no_new_commit_names_it_and_keeps_what_the_run_said(self):
        run = self.failed_run(commit=False, summary="Nothing needed changing.")
        self.assertEqual((run["failure_mode"], run["final_response"], run["final_response_source"]),
                         ("no_new_commit", "Nothing needed changing.", "result"))

    def test_a_killed_turn_reports_the_last_thing_the_agent_wrote_from_its_transcript(self):
        # Long enough for the agent to start and speak on a busy machine, well short of its sleep.
        self.build(turn_timeout_seconds=10)
        run = self.failed_run(commit=False, say_before_sleep="Running the slow tests now.", sleep_seconds=30)
        data = json.loads(base64.b64decode(self.service.answers[-1][2]["data"]))
        self.assertEqual(data, dict(result=None, structured_output=None, fallback="Running the slow tests now."))
        self.assertEqual((run["failure_mode"], run["final_response"], run["final_response_source"]),
                         ("timed_out", "Running the slow tests now.", "transcript"))

    def test_a_job_that_cannot_run_here_names_why_and_has_no_final_response(self):
        job = self.service.add_job(make_job(JOB, repo="octo/elsewhere"))
        self.service.offer(job["id"])
        self.worker.run_once()
        self.assertEqual(self.report()["run"], {"failure_mode": "invalid_job", "final_response": None,
                                                "final_response_source": None, "self_report": None})

    def test_a_restarted_worker_names_the_restart(self):
        job = self.service.add_job(make_job(JOB, status="running", machine="buildbox", session_id=None))
        self.worker.recover_on_startup()
        self.assertEqual(self.report()["run"]["failure_mode"], "worker_restarted")
        self.assertEqual(job["id"], JOB)


class ResearchRunTests(ResearchLoopTestCase):
    def test_a_research_run_reports_its_reports_summary_and_no_self_report(self):
        self.research_scenario()
        self.queue_research()
        self.worker.run_once()
        self.assertEqual(self.report()["run"], {"failure_mode": None, "final_response": REPORT["summary"],
                                                "final_response_source": "answer", "self_report": None})


class AnswerToolPolicyTests(unittest.TestCase):
    def test_the_hook_lets_the_answer_tool_through_in_a_coding_run_and_a_plan_check(self):
        config = worker_config.load_worker_config()
        for kind in (policy.KIND_CODE, policy.KIND_CHECK):
            decision = policy.decide({"tool_name": "StructuredOutput", "tool_input": dict(ANSWER)}, "/tmp/worktree",
                                     config, kind=kind)
            self.assertTrue(decision.allowed, (kind, decision))

    def test_any_other_unlisted_tool_is_still_refused(self):
        config = worker_config.load_worker_config()
        self.assertFalse(policy.decide({"tool_name": "WebFetch", "tool_input": {}}, "/tmp/worktree", config).allowed)


class RunReportConfigTests(TempDirTestCase):
    def test_the_schema_rejects_extra_fields(self):
        values = dict(test_config(self.root).values)
        schema = json.loads(json.dumps(values["run_report_schema"]))
        schema["properties"]["mood"] = {"type": "string"}
        schema["required"].append("mood")
        with self.assertRaises(worker_config.ConfigError):
            worker_config.check_run_report_config(dict(values, run_report_schema=schema))

    def test_the_status_must_be_the_three_the_service_reads(self):
        values = dict(test_config(self.root).values)
        schema = json.loads(json.dumps(values["run_report_schema"]))
        schema["properties"]["status"]["enum"] = ["done", "stuck"]
        with self.assertRaises(worker_config.ConfigError):
            worker_config.check_run_report_config(dict(values, run_report_schema=schema))


class LastAssistantTextTests(TempDirTestCase):
    def write(self, *records) -> str:
        path = self.root / "session.jsonl"
        path.write_text("".join(json.dumps(record) + "\n" for record in records))
        return str(path)

    def said(self, text):
        return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}

    def test_it_is_the_last_text_the_agent_wrote(self):
        path = self.write(self.said("first"), {"type": "user", "message": {"content": "more"}}, self.said("last"),
                          {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}})
        self.assertEqual(last_assistant_text(path, 1 << 20), "last")

    def test_a_transcript_with_no_words_from_the_agent_gives_none(self):
        self.assertIsNone(last_assistant_text(self.write({"type": "user", "message": {"content": "hi"}}), 1 << 20))

    def test_a_missing_or_broken_file_gives_none(self):
        self.assertIsNone(last_assistant_text(str(self.root / "absent.jsonl"), 1 << 20))
        (self.root / "broken.jsonl").write_text("{not json\n")
        self.assertIsNone(last_assistant_text(str(self.root / "broken.jsonl"), 1 << 20))

    def test_only_the_end_of_a_long_transcript_is_read(self):
        path = self.write(self.said("early"), {"type": "user", "message": {"content": "x" * 5000}}, self.said("late"))
        self.assertEqual(last_assistant_text(path, 300), "late")

    def test_words_written_before_this_round_began_are_not_this_rounds(self):
        earlier = dict(self.said("from the round before"), timestamp="2026-12-20T10:00:00.000Z")
        later = dict(self.said("from this round"), timestamp="2026-12-20T11:00:00.000Z")
        this_round_began = 1797762600.0  # 2026-12-20T10:30:00Z
        self.assertIsNone(last_assistant_text(self.write(earlier), 1 << 20, this_round_began))
        self.assertEqual(last_assistant_text(self.write(earlier, later), 1 << 20, this_round_began), "from this round")


if __name__ == "__main__":
    unittest.main()
