"""What a session learned (SPEC, Learnings): every session that answers in a form is asked, the answer is as if it
had not been, and what was learned reaches the service or waits."""
from __future__ import annotations

import json

from tests.worker import fake_claude
from tests.worker.test_graph_runner import SUCCESS_2, script
from tests.worker.test_loop import JOB, LoopTestCase
from tests.worker.test_scouts import ScoutTestCase, found
from worker.claude_runner import TurnRequest
from worker.service_client import ServiceError

LEARNED = {"learning": "Run the migration before the tests.", "evidence": "The first run failed on a missing column.",
           "applies_to": "this_project", "belongs_in": "project_instructions"}


def asked(call):
    argv = call["argv"]
    return json.loads(argv[argv.index("--json-schema") + 1]), argv[argv.index("--append-system-prompt") + 1]


def with_learnings(steps, **fields):
    return [(node, output and dict(output, learnings=[dict(LEARNED, learning="From " + node, **fields)])) for node, output in steps]


class CheckedJobTests(LoopTestCase):
    def test_each_step_is_asked_and_says_which_step_it_was(self):
        script(self, with_learnings(SUCCESS_2))
        self.queue_job(graph_version=2)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        for call in fake_claude.calls(self.bin):
            form, words = asked(call)
            self.assertIn("learnings", form["required"])
            self.assertIn(self.config["learnings"]["prompt"], words)
        self.assertEqual([(one["run_id"], one["step"], one["learnings"][0]["learning"]) for one in
                          sorted(self.service.learnings, key=lambda one: one["learnings"][0]["learning"])],
                         [(JOB, step, "From " + step) for step in ("cross_check", "implement", "understand", "verify")])

    def test_no_answer_report_or_event_has_what_was_learned(self):
        results = script(self, with_learnings(SUCCESS_2))
        self.queue_job(graph_version=2)
        self.worker.run_once()
        self.deliver()
        seen = json.dumps([results, self.service.reports, self.service.answers, self.service.events, self.prs.created,
                           list(self.service.results.values())], default=str)
        for words in ("missing column", "belongs_in", "From implement"):
            self.assertNotIn(words, seen)

    def test_with_the_setting_off_nobody_is_asked(self):
        self.build(learnings=dict(self.config["learnings"], collect=False))
        script(self, SUCCESS_2)
        self.queue_job(graph_version=2)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready")
        for call in fake_claude.calls(self.bin):
            form, words = asked(call)
            self.assertNotIn("learnings", form["properties"])
            self.assertNotIn("learnings", words)

    def test_the_form_of_the_config_is_left_as_it_is(self):
        before = json.dumps(self.config["run_report_schema"])
        self.worker.learnings.ask(self.request(self.config["run_report_schema"]))
        self.assertEqual(json.dumps(self.config["run_report_schema"]), before)

    def test_a_session_with_a_fixed_prompt_or_no_form_is_not_asked(self):
        for request in (self.request({"properties": {}}, system_prompt="Fixed."), self.request(None)):
            form = json.dumps(request.json_schema)
            self.worker.learnings.ask(request)
            self.assertEqual((json.dumps(request.json_schema), request.append_system_prompt), (form, None))

    @staticmethod
    def request(form, **fields):
        return TurnRequest("/w", "s", False, "/r", 0, "/r/settings.json", "sonnet", 60, json_schema=form, **fields)


class SendingTests(LoopTestCase):
    def learned(self, *learnings, session="s1"):
        class Turn:
            result = {"structured_output": {"summary": "x", "learnings": list(learnings)}}
        self.worker.learnings.take(Turn, JOB, session, 0, "code", None)
        return Turn.result["structured_output"]

    def waiting(self):
        return list((self.state_dir / "pending-learnings").glob("*"))

    def test_what_cannot_be_sent_waits_and_is_sent_once(self):
        self.learned(LEARNED)
        self.service.unreachable = True
        self.worker.flush()
        self.worker.learnings.flush()
        self.assertEqual((self.service.learnings, len(self.waiting())), ([], 1))
        self.service.unreachable = False
        self.worker.flush()
        self.worker.flush()
        self.assertEqual((len(self.service.learnings), self.waiting()), (1, []))

    def test_a_turn_read_again_after_a_restart_has_the_same_id(self):
        for _ in range(2):
            self.learned(LEARNED)
            self.worker.flush()
        self.learned(LEARNED, session="s2")
        self.worker.flush()
        first, again, other = [one["id"] for one in self.service.learnings]
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)

    def test_what_the_service_refuses_is_dropped_and_told(self):
        self.service.learnings_refused = ServiceError(400, "invalid_field", "no")
        self.learned(LEARNED)
        self.worker.flush()
        self.worker.flush()
        self.assertEqual(self.waiting(), [])
        self.assertEqual([event["detail"]["step"] for event in self.service.events_of("worker.error")], ["learnings"])

    def test_only_what_the_service_would_take_is_kept_and_long_text_is_cut(self):
        rest = self.learned("text", dict(LEARNED, applies_to="all"), dict(LEARNED, learning=" "), {"learning": "x"},
                            dict(LEARNED, learning="a\nb\x00" + "c" * 900, evidence="half \ud800"))
        self.assertEqual(rest, {"summary": "x"})
        self.worker.flush()
        one, = self.service.learnings[0]["learnings"]
        self.assertEqual((len(one["learning"]), one["learning"][:4], one["evidence"]), (500, "a b ", "half ?"))

    def test_nothing_learned_sends_nothing(self):
        self.learned()
        self.worker.flush()
        self.assertEqual((self.service.learnings, self.waiting()), ([], []))


class ScoutLearningTests(ScoutTestCase):
    def test_a_scout_is_asked_too_and_names_the_project_it_read(self):
        self.repo("web", slug="octo/web", files={"app.py": "def timer():\n    pass\n"})
        self.scenario["structured_output"] = {"summary": "Looked.", "tasks": [found()], "learnings": [LEARNED]}
        fake_claude.set_scenario(self.bin, self.scenario)
        self.run_agent()
        self.assertEqual([one["outcome"] for one in self.service.sessions], ["done"], self.service.sessions)
        self.worker.flush()
        one, = self.service.learnings
        self.assertEqual((one["run_id"], one["step"], one["repo"]), ("sr_0123456789ab", "chooser", "octo/web"))
        self.assertNotIn("learnings", self.service.sessions[0])
