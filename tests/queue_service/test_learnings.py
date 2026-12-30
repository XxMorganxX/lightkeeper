"""Learnings (SPEC, Learnings): what a machine may propose, how the same one is counted, and that the owner's
opinion of one changes nothing else. All over HTTP, as each role."""
from __future__ import annotations

import json
import sqlite3

from queue_service.config import load_config
from tests.queue_service.support import OTHER_REPO, REPO, SESSION_A
from tests.queue_service.test_api import ServerTestCase
from worker.config import load_worker_config

ROOT = "/v1/learnings"
WORDS = "Run the migration before the tests: they read the new column."


def learning(**fields) -> dict:
    return dict({"learning": WORDS, "evidence": "The first test run failed on a missing column.",
                 "applies_to": "this_project", "belongs_in": "project_instructions"}, **fields)


class LearningTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.job = self.job_at_work()

    def call(self, method, path, token, body=None, expect=200):
        status, data = self.request(method, path, token, body)
        self.assertEqual(status, expect, data)
        return data

    def job_at_work(self, repo=REPO):
        """A job the machine buildbox had."""
        job = self.fixture.add_job(repo=repo)["id"]
        with self.fixture.store.transaction() as connection:
            connection.execute("INSERT INTO claims (job_id, machine, attempt, round, claimed_at) VALUES (?, 'buildbox', 1, 0, 1)", (job,))
        return job

    def propose(self, *learnings, number=1, job=None, token=None, expect=200, **fields):
        body = {"id": "ls_%024x" % number, "run_id": job or self.job, "session_id": SESSION_A, "step": "verify", "repo": None,
                "learnings": list(learnings) or [learning()]}
        return self.call("POST", ROOT, token or self.buildbox, dict(body, **fields), expect)

    def queue(self):
        return self.call("GET", ROOT, self.approver)

    def test_a_proposal_waits_in_the_queue_with_where_it_came_from(self):
        self.propose()
        queue = self.queue()
        self.assertEqual(queue["counts"], {"new": 1, "kept": 0, "dismissed": 0})
        one = queue["learnings"][0]
        self.assertEqual((one["ref"], one["learning"], one["state"], one["repo"], one["seen"]), ("LN-1", WORDS, "new", REPO, 1))
        seen = one["sightings"][0]
        self.assertEqual((seen["subject"], seen["step"], seen["machine"]), (self.job, "verify", "buildbox"))
        self.assertIn("missing column", seen["evidence"])

    def test_the_same_submission_again_adds_nothing(self):
        self.assertEqual(self.propose(), self.propose())
        self.assertEqual(self.queue()["learnings"][0]["seen"], 1)
        self.assertEqual(self.kinds().count("learnings.proposed"), 1)

    def test_the_same_words_from_another_session_are_counted_and_not_listed_twice(self):
        self.propose()
        self.propose(learning(learning=WORDS.upper().replace(" ", "  "), evidence="Again."), number=2)
        one, = self.queue()["learnings"]
        self.assertEqual((one["proposed"], one["learning"], one["sightings"][0]["evidence"]), (2, WORDS, "Again."))

    def test_one_run_that_proposes_it_again_is_still_one_run(self):
        for number in (1, 2, 3):
            self.propose(number=number)
        self.propose(learning(learning="Read the lock file first."), number=4)
        self.propose(learning(learning="Read the lock file first."), number=5, job=self.job_at_work())
        self.assertEqual(sorted((one["seen"], one["proposed"]) for one in self.queue()["learnings"]), [(1, 3), (2, 2)])

    def test_the_same_words_from_another_session_are_counted_and_not_listed_twice_over_runs(self):
        self.propose()
        self.propose(number=2, job=self.job_at_work())
        self.assertEqual(self.queue()["learnings"][0]["seen"], 2)

    def test_what_is_true_of_one_project_is_not_taken_for_another(self):
        other = self.job_at_work(OTHER_REPO)
        self.propose()
        self.propose(number=2, job=other)
        self.propose(learning(applies_to="every_project"), number=3)
        self.propose(learning(applies_to="every_project"), number=4, job=other)
        self.assertEqual(sorted(one["seen"] for one in self.queue()["learnings"]), [1, 1, 2])
        self.assertEqual(sorted(one["proposed"] for one in self.queue()["learnings"]), [1, 1, 2])

    def test_one_that_was_dismissed_stays_so_when_it_is_proposed_again(self):
        self.propose()
        self.call("POST", ROOT + "/1/dismiss", self.approver, {})
        self.propose(number=2)
        one, = self.queue()["learnings"]
        self.assertEqual((one["state"], one["proposed"]), ("dismissed", 2))

    def test_the_owners_opinion_is_recorded_and_changes_nothing_else(self):
        self.propose()
        jobs = self.call("GET", "/v1/jobs", self.approver)
        self.assertEqual(self.call("POST", ROOT + "/1/keep", self.approver, {})["learning"]["decided_by"], "ui-approver")
        self.call("POST", ROOT + "/1/keep", self.approver, {})
        self.call("POST", ROOT + "/1/reopen", self.approver, {})
        self.assertIsNone(self.queue()["learnings"][0]["decided_by"])
        self.assertEqual([kind for kind in self.kinds() if kind.startswith("learnings.")],
                         ["learnings.proposed", "learnings.kept", "learnings.reopened"])
        self.assertEqual(self.call("GET", "/v1/jobs", self.approver), jobs)
        kept = [one for one in self.call("GET", "/v1/decisions", self.approver)["decisions"] if one["gate"] == "learning"]
        self.assertEqual([one["choice"] for one in kept], ["yes", "back"])
        self.assertEqual(kept[0]["about"]["thing"]["text"]["learning"], WORDS)

    def test_the_words_are_never_in_the_trace(self):
        self.propose()
        self.call("POST", ROOT + "/1/keep", self.approver, {})
        self.assertNotIn("migration", json.dumps(self.fixture.events()))

    def test_a_machine_can_only_speak_for_work_it_had(self):
        self.propose(token=self.desk, expect=404)
        self.propose(job="jb_ffffffffffff", expect=404)
        self.propose(run_id=None, expect=404)
        self.assertEqual(self.queue()["learnings"], [])

    def test_a_malformed_proposal_is_refused_whole(self):
        for wrong in (learning(applies_to="everyone"), learning(belongs_in="CLAUDE.md"), learning(learning=" "),
                      learning(learning="x" * 501), learning(evidence=""), learning(apply_now=True)):
            with self.subTest(wrong=wrong):
                self.propose(learning(), wrong, expect=400)
        self.propose(*[learning()] * 4, expect=400)
        self.propose(id="mine", expect=400)
        self.assertEqual(self.queue()["learnings"], [])

    def test_a_number_nobody_has_is_not_found(self):
        self.call("POST", ROOT + "/7/keep", self.approver, {}, 404)

    def test_what_was_proposed_cannot_be_rewritten(self):
        self.propose()
        with self.fixture.store.transaction() as connection:
            for statement in ("UPDATE learnings_items SET learning = 'x'", "DELETE FROM learnings_items",
                              "UPDATE learnings_sightings SET evidence = 'x'", "DELETE FROM learnings_sightings"):
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(statement)

    def test_what_a_session_is_asked_for_is_what_the_service_takes(self):
        settings, asked = load_config()["learnings"], load_worker_config()["learnings"]["schema"]
        shape = asked["items"]["properties"]
        self.assertEqual((shape["applies_to"]["enum"], shape["belongs_in"]["enum"]), (settings["applies_to"], settings["belongs_in"]))
        self.assertEqual((asked["maxItems"], shape["learning"]["maxLength"], shape["evidence"]["maxLength"]),
                         tuple(settings["limits"][name] for name in ("per_session_max", "learning_max", "evidence_max")))
