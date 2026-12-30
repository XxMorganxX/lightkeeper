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


class LearningTestCase(ServerTestCase):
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

    def keep(self, body=None, number=1, expect=200):
        return self.call("POST", ROOT + "/%d/keep" % number, self.approver, body or {}, expect).get("learning")

    def draft(self, number=1, expect=200):
        return self.call("GET", ROOT + "/%d/task" % number, self.approver, expect=expect)


class LearningTests(LearningTestCase):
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

    # ------------------------------------------------------------------ where it holds

    def test_the_agents_answer_suggests_where_it_holds(self):
        for number, applies_to in enumerate(("this_project", "other_projects", "every_project", "lightkeeper"), 1):
            self.propose(learning(learning="Rule %d." % number, applies_to=applies_to), number=number)
        held = {one["learning"]: one["scope"] for one in self.queue()["learnings"]}
        self.assertEqual([held["Rule %d." % n]["scope"] for n in (1, 2, 3, 4)], ["project", "kind", "global", "flow"])
        self.assertEqual(held["Rule 1."], {"scope": "project", "kind": None, "step": None, "confirmed": False})

    def test_keeping_confirms_the_suggestion_or_takes_the_owners_choice(self):
        self.propose()
        self.assertEqual(self.keep()["scope"], {"scope": "project", "kind": None, "step": None, "confirmed": True})
        changed = self.keep({"scope": "kind", "kind": "apps with a database", "step": "verify"})
        self.assertEqual(changed["scope"], {"scope": "kind", "kind": "apps with a database", "step": "verify", "confirmed": True})
        self.assertEqual(self.keep()["scope"], changed["scope"])
        self.assertEqual([kind for kind in self.kinds() if kind.startswith("learnings.")],
                         ["learnings.proposed", "learnings.kept", "learnings.scoped"])
        said = json.dumps(self.fixture.events())
        self.assertNotIn("apps with a database", said)
        self.assertIn('"scope": "kind"', said)
        self.assertEqual(self.queue()["learnings"][0]["applies_to"], "this_project")

    def test_a_scope_that_does_not_fit_is_refused(self):
        self.propose()
        for wrong in ({"scope": "everywhere"}, {"scope": "kind"}, {"scope": "kind", "kind": " "}, {"scope": "global", "kind": "apps"},
                      {"scope": "global", "step": "deploy"}, {"kind": "apps"}, {"step": "verify"}, {"apply": True}):
            with self.subTest(wrong=wrong):
                self.keep(wrong, expect=400)
        self.assertEqual(self.queue()["learnings"][0]["state"], "new")

    def test_a_learning_without_a_project_cannot_be_held_for_one(self):
        self.propose(learning(applies_to="every_project"))
        with self.fixture.store.transaction() as connection:
            connection.execute("DROP TRIGGER learnings_items_refuse_rewrite")
            connection.execute("UPDATE learnings_items SET repo = NULL")
        self.keep({"scope": "project"}, expect=409)

    def test_seen_in_two_repositories_suggests_every_project_and_only_the_owner_promotes(self):
        self.propose()
        self.assertEqual((self.queue()["learnings"][0]["repos"], self.queue()["learnings"][0]["suggest_global"]), (1, False))
        self.propose(number=2, job=self.job_at_work(OTHER_REPO))
        for one in self.queue()["learnings"]:
            self.assertEqual((one["repos"], one["suggest_global"], one["scope"]["scope"]), (2, True, "project"))
        kept = self.keep({"scope": "global"})
        self.assertEqual((kept["scope"]["scope"], kept["suggest_global"]), ("global", False))

    def test_the_step_that_will_look_back_over_a_run_can_report(self):
        self.propose(step="learn")
        self.assertEqual(self.queue()["learnings"][0]["sightings"][0]["step"], "learn")

    # ------------------------------------------------------------------ a task from it

    def make(self, prompt, number=1, expect=201):
        return self.call("POST", ROOT + "/%d/task" % number, self.approver, {"prompt": prompt}, expect)

    def test_only_a_learning_kept_for_one_project_becomes_a_task(self):
        self.propose()
        self.draft(expect=409)
        self.keep({"scope": "global"})
        self.draft(expect=409)
        self.make("Do it.", expect=409)
        self.keep({"scope": "project"})
        draft = self.draft()
        self.assertEqual(draft["repo"], REPO)
        for part in ("AGENTS.md", "CLAUDE.md", "> " + WORDS):
            self.assertIn(part, draft["prompt"])
        self.assertNotIn("missing column", draft["prompt"])

    def test_the_task_is_a_held_job_with_the_text_the_owner_read(self):
        self.propose()
        self.keep()
        made = self.make("Add this to AGENTS.md: run the migration first.")
        job = made["job"]
        self.assertEqual((job["status"], job["repo"], job["kind"], job["task_ref"], job["manual_release"]),
                         ("held", REPO, "code", "learnings:LN-1", True))
        self.assertEqual(job["prompt"], "Add this to AGENTS.md: run the migration first.")
        self.assertNotIn("LN-1: Run", job["title"])
        self.assertNotIn("migration", job["title"])
        self.assertEqual(made["learning"]["task"], {"job": job["id"], "status": "held"})
        self.assertEqual(self.queue()["learnings"][0]["task"]["job"], job["id"])
        self.assertIn("learnings.task_made", self.kinds())
        self.assertNotIn("migration", json.dumps(self.fixture.events()))

    def test_it_is_not_offered_twice_while_the_job_is_open(self):
        self.propose()
        self.keep()
        job = self.make("One.")["job"]["id"]
        self.make("Two.", expect=409)
        self.draft(expect=409)
        self.call("POST", "/v1/jobs/%s/cancel" % job, self.approver, {})
        self.assertNotEqual(self.make("Three.")["job"]["id"], job)

    def test_no_other_key_makes_a_job_from_a_learning(self):
        self.propose()
        self.keep()
        self.call("POST", ROOT + "/1/task", self.buildbox, {"prompt": "x"}, 403)
        self.call("GET", ROOT + "/1/task", self.buildbox, expect=403)
        self.make(" ", expect=400)
        self.make("x" * 100000, expect=400)

    def test_what_a_session_is_asked_for_is_what_the_service_takes(self):
        settings, asked = load_config()["learnings"], load_worker_config()["learnings"]["schema"]
        shape = asked["items"]["properties"]
        self.assertEqual((shape["applies_to"]["enum"], shape["belongs_in"]["enum"]), (settings["applies_to"], settings["belongs_in"]))
        self.assertEqual((asked["maxItems"], shape["learning"]["maxLength"], shape["evidence"]["maxLength"]),
                         tuple(settings["limits"][name] for name in ("per_session_max", "learning_max", "evidence_max")))


class GroupingTests(LearningTestCase):
    """A pass with no tools suggests which learnings go together; the owner says whether they do."""

    def setUp(self):
        super().setUp()
        self.proposer = self.fixture.keys.create("buildbox-research", "researcher")
        self.settings = self.fixture.config["learnings"]["grouping"]
        self.settings["enabled"] = True
        for number, words in enumerate(("Run the migration first.", "Migrate before testing.", "Never run the migration first."), 1):
            self.propose(learning(learning=words), number=number, job=self.job_at_work())

    def given(self):
        return self.call("GET", ROOT + "/grouping", self.proposer)

    def grouped(self, *groups, given=(1, 2, 3), expect=201, **fields):
        body = dict({"given": list(given), "groups": [{"relation": relation, "learnings": list(numbers)} for relation, numbers in groups],
                     "ok": True, "reason": None, "model": "sonnet", "cost_usd": 0.01, "duration_ms": 900}, **fields)
        return self.call("POST", ROOT + "/grouping", self.proposer, body, expect)

    def judge(self, verb, group=1, expect=200):
        return self.call("POST", ROOT + "/groups/%d/%s" % (group, verb), self.approver, {}, expect)

    def listed(self):
        return {one["ref"]: one for one in self.queue()["learnings"]}

    def test_the_pass_is_given_the_words_only_when_there_is_something_new(self):
        given = self.given()
        self.assertEqual((given["due"], [one["n"] for one in given["learnings"]]), (True, [1, 2, 3]))
        self.assertEqual(sorted(given["learnings"][0]), ["learning", "n", "project", "scope", "state"])
        self.grouped()
        self.assertEqual(self.given(), {"due": False, "learnings": []})
        self.propose(learning(learning="Something else."), number=9)
        self.assertEqual(sorted(one["n"] for one in self.given()["learnings"]), [1, 2, 3, 4])

    def test_it_is_off_until_it_is_turned_on(self):
        self.settings["enabled"] = False
        self.assertEqual(self.given(), {"due": False, "learnings": []})
        self.grouped(("same", (1, 2)), expect=409)

    def test_only_so_many_passes_a_day_and_a_failed_one_counts(self):
        self.settings["daily_max"] = 2
        self.grouped(ok=False, reason="claude did not answer")
        self.assertTrue(self.given()["due"])
        self.grouped(ok=False, reason="again")
        self.assertFalse(self.given()["due"])
        self.grouped(expect=409)
        self.fixture.clock.advance(86_401)
        self.assertTrue(self.given()["due"])

    def test_code_keeps_only_groups_of_numbers_it_gave(self):
        answer = self.grouped(("same", (1, 2)), ("same", (2, 1)), ("same", (1, 99)), ("same", (1,)), ("same", (1, 1)),
                              ("merges", (1, 3)), ("contradicts", (1, 3)))
        self.assertEqual((answer["suggested"], answer["dropped"]), ([1, 2], 5))
        suggested = self.queue()["suggestions"]
        self.assertEqual([(one["relation"], [member["n"] for member in one["learnings"]]) for one in suggested],
                         [("same", [1, 2]), ("contradicts", [1, 3])])
        self.assertEqual(len(self.listed()), 3)

    def test_confirmed_paraphrases_are_one_learning_and_nothing_is_rewritten(self):
        self.grouped(("same", (1, 2)))
        self.judge("confirm")
        listed = self.listed()
        self.assertEqual(sorted(listed), ["LN-1", "LN-3"])
        lead = listed["LN-1"]
        self.assertEqual((lead["seen"], lead["proposed"], [one["ref"] for one in lead["also"]]), (2, 2, ["LN-2"]))
        self.assertEqual(len(lead["sightings"]), 2)
        self.assertEqual(self.queue()["counts"]["new"], 2)
        self.assertEqual(self.queue()["suggestions"], [])
        with self.fixture.store.reading() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM learnings_items").fetchone()[0], 3)
        self.judge("decline")
        self.assertEqual(sorted(self.listed()), ["LN-1", "LN-2", "LN-3"])

    def test_a_paraphrase_of_a_dismissed_one_goes_with_it_once_confirmed(self):
        self.call("POST", ROOT + "/2/dismiss", self.approver, {})
        self.grouped(("same", (1, 2)))
        self.judge("confirm")
        self.assertEqual((self.listed()["LN-2"]["state"], "LN-1" in self.listed()), ("dismissed", False))
        self.assertEqual(self.queue()["counts"], {"new": 1, "kept": 0, "dismissed": 1})

    def test_a_contradiction_and_a_replacement_are_marked(self):
        self.grouped(("contradicts", (1, 3)), ("replaces", (3, 2)))
        self.judge("confirm", 1)
        self.judge("confirm", 2)
        listed = self.listed()
        self.assertEqual((listed["LN-1"]["contradicts"], listed["LN-3"]["contradicts"]), (["LN-3"], ["LN-1"]))
        self.assertEqual((listed["LN-2"]["replaced_by"], listed["LN-3"]["replaced_by"]), (["LN-3"], []))
        self.keep(number=2)
        self.draft(number=2, expect=409)

    def test_a_declined_suggestion_is_not_made_again(self):
        self.grouped(("same", (1, 2)))
        self.judge("decline")
        self.assertEqual(self.grouped(("same", (1, 2)))["suggested"], [])

    def test_the_trace_has_numbers_and_the_owner_alone_confirms(self):
        self.grouped(("same", (1, 2)))
        self.call("POST", ROOT + "/groups/1/confirm", self.proposer, {}, 403)
        self.call("GET", ROOT, self.proposer, expect=403)
        self.judge("confirm")
        self.judge("confirm", 9, expect=404)
        self.assertEqual([kind for kind in self.kinds() if "group" in kind], ["learnings.grouped", "learnings.group_confirmed"])
        self.assertNotIn("migrat", json.dumps(self.fixture.events()).lower())
