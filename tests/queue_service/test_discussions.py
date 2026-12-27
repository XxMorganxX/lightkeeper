"""Discussions (SPEC, Discussions): who may read and ask, what a machine is given, and that only the
details the owner kept can reach a job. All over HTTP, as each role."""
from __future__ import annotations

import json
import sqlite3

from tests.queue_service.support import OTHER_REPO, REPO, SESSION_A
from tests.queue_service.test_api import ServerTestCase
from tests.queue_service.test_plan_check import PlanCheckTestCase, plan
from tests.queue_service.test_scouts import ScoutTestCase

ROOT = "/v1/discussions"
SHA = "a" * 40
TASK = "tracker:ITEM-7"
SECRET = "Between us, the export button is a bad idea"


class DiscussionTestCase(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.triager = self.fixture.keys.create("buildbox-triage", "triager")
        self.researcher = self.fixture.keys.create("buildbox-research", "researcher")
        self.notes_app = self.fixture.keys.create("notes-app", "source", source="notes-app", can=["dumps"])
        for token, repos in ((self.buildbox, [REPO]), (self.desk, [REPO, OTHER_REPO])):
            self.call("POST", "/v1/workers/heartbeat", token, {"state": "ready", "repos": repos})

    def call(self, method, path, token, body=None, expect=200):
        status, data = self.request(method, path, token, body)
        self.assertEqual(status, expect, data)
        return data

    def refused(self, code, expect, *arguments):
        self.assertEqual(self.call(*arguments, expect=expect)["error"]["code"], code)

    def open(self, expect=201, **fields):
        body = {"task_ref": TASK, "repo": REPO, "title": "Add an export", "text": "# Add an export\n\nWith a button."}
        body.update(fields)
        return self.call("POST", ROOT, self.approver, body, expect)["discussion"]

    def ask(self, n=1, text="What does it touch?", expect=200):
        return self.call("POST", "%s/%d/ask" % (ROOT, n), self.approver, {"text": text}, expect)

    def claim(self, token=None):
        return self.call("POST", ROOT + "/claims", token or self.buildbox, {})["turn"]

    def finish(self, turn, token=None, expect=200, **fields):
        body = {"outcome": "answered", "note": None, "answer": "It touches the list.", "details": [],
                "session_id": SESSION_A, "resumed": False, "read_sha": SHA,
                "generator": {"model": "opus", "prompt_sha256": "b" * 64, "commit": SHA}, "cost_usd": 0.1, "duration_ms": 900}
        body.update(fields)
        return self.call("POST", "%s/turns/%s/finish" % (ROOT, turn["id"]), token or self.buildbox, body, expect)

    def talk(self, n=1, token=None):
        return self.call("GET", "%s/%d" % (ROOT, n), token or self.approver)

    def answered(self, *details, **fields):
        """An open discussion about a task with one answer and these suggestions."""
        n = self.open(**fields)["n"]
        self.ask(n)
        self.finish(self.claim(), details=list(details))
        return n

    def pick(self, detail, verb="keep", expect=200):
        return self.call("POST", "%s/details/%d/%s" % (ROOT, detail, verb), self.approver, {}, expect)

    def add_job(self, expect=201, token=None, **fields):
        body = {"title": "Add an export", "prompt": "Add it.", "repo": REPO, "task_ref": TASK}
        body.update(fields)
        return self.call("POST", "/v1/jobs", token or self.sender, body, expect)


class ReadingTests(DiscussionTestCase):
    def test_only_an_approver_or_a_reader_can_read_one(self):
        self.answered("Leave the button out.")
        for token in (self.sender, self.buildbox, self.triager, self.researcher, self.notes_app):
            for path in (ROOT, ROOT + "/1"):
                self.call("GET", path, token, expect=403)
        self.assertEqual(self.talk(token=self.reader)["turns"][0]["answer"], "It touches the list.")

    def test_only_an_approver_opens_asks_or_keeps(self):
        self.answered("Leave the button out.")
        for token in (self.sender, self.buildbox, self.triager, self.reader):
            for path, body in ((ROOT, {"repo": REPO}), (ROOT + "/1/ask", {"text": "x"}), (ROOT + "/details/1/keep", {}),
                               (ROOT + "/1/details", {"text": "x"}), (ROOT + "/1/close", {})):
                self.call("POST", path, token, body, expect=403)

    def test_the_trace_says_what_happened_and_never_what_was_said(self):
        n = self.open()["n"]
        self.ask(n, SECRET)
        self.finish(self.claim(), answer=SECRET, details=[SECRET])
        self.pick(1)
        events = self.fixture.events()
        self.assertEqual([e["kind"] for e in events if e["kind"].startswith("discussions.")],
                         ["discussions." + kind for kind in ("opened", "asked", "turn_started", "answered", "detail_kept")])
        self.assertNotIn(SECRET, json.dumps(events))
        self.assertNotIn(SECRET, json.dumps(self.call("GET", ROOT, self.reader)))


class OpeningTests(DiscussionTestCase):
    def test_a_task_has_one_open_discussion_and_a_changed_task_updates_it(self):
        first = self.open()
        self.assertEqual(self.open(expect=200)["n"], first["n"])
        self.ask()
        self.finish(self.claim())
        self.open(expect=200, text="# Add an export\n\nWithout a button.")
        self.ask()
        turn = self.claim()
        self.assertTrue(turn["about_changed"])
        self.assertIn("Without a button.", turn["about"])

    def test_a_held_job_and_its_task_share_one(self):
        job = self.add_job()["job"]
        n = self.open()["n"]
        self.assertEqual(self.call("POST", ROOT, self.approver, {"job_id": job["id"]})["discussion"]["n"], n)

    def test_a_job_on_its_way_cannot_be_discussed(self):
        job = self.add_job()["job"]
        self.call("POST", "/v1/jobs/%s/release" % job["id"], self.approver, {})
        self.refused("discussion_job_not_held", 409, "POST", ROOT, self.approver, {"job_id": job["id"]})

    def test_each_project_discussion_is_its_own(self):
        opened = [self.call("POST", ROOT, self.approver, {"repo": REPO}, 201)["discussion"] for _ in range(2)]
        self.assertEqual([one["n"] for one in opened], [1, 2])

    def test_a_closed_one_takes_no_more(self):
        self.open()
        self.call("POST", ROOT + "/1/close", self.approver, {})
        self.refused("discussion_closed", 409, "POST", ROOT + "/1/ask", self.approver, {"text": "x"})
        self.assertEqual(self.open()["n"], 2)


class TurnTests(DiscussionTestCase):
    def test_one_question_at_a_time(self):
        self.open()
        self.ask()
        self.refused("discussion_busy", 409, "POST", ROOT + "/1/ask", self.approver, {"text": "x"})

    def test_a_machine_with_a_run_under_way_still_answers(self):
        job = self.fixture.add_released_job()
        self.call("POST", "/v1/claims", self.buildbox, {})
        self.assertEqual(self.fixture.jobs.get_job(job["id"])["status"], "claimed")
        self.open()
        self.ask()
        self.assertIsNotNone(self.claim())

    def test_the_best_placed_machine_answers_and_an_old_worker_is_not_waited_for(self):
        self.claim(self.desk)  # both are listening
        self.claim(self.buildbox)
        self.open()
        self.ask()
        self.assertIsNone(self.claim(self.desk))
        self.fixture.clock.advance(31)  # the buildbox has not asked for a while
        self.assertIsNotNone(self.claim(self.desk))

    def test_the_machine_with_the_session_goes_on_with_it(self):
        self.open(repo=OTHER_REPO)
        self.ask()
        self.assertIsNone(self.claim(self.buildbox))
        self.finish(self.claim(self.desk), self.desk)
        self.ask(text="And then?")
        turn = self.claim(self.desk)
        self.assertEqual((turn["session_id"], turn["about_changed"]), (SESSION_A, False))

    def test_another_machine_is_given_what_was_said_and_no_session(self):
        self.claim(self.desk)
        self.answered()
        self.ask(text="And then?")
        self.fixture.clock.advance(31)
        turn = self.claim(self.desk)
        self.assertIsNone(turn["session_id"])
        self.assertEqual(turn["history"], [{"question": "What does it touch?", "answer": "It touches the list."}])

    def test_a_repo_no_machine_holds_is_discussed_without_code(self):
        talk = self.open(repo="octo/elsewhere")
        self.assertFalse(talk["reads_code"])
        self.ask()
        self.assertFalse(self.claim()["discussion"]["held"])

    def test_a_quiet_machine_fails_its_turn_and_the_next_starts_afresh(self):
        self.answered()
        self.ask()
        turn = self.claim()
        self.fixture.clock.advance(61)
        self.refused("discussion_turn_over", 409, "POST", "%s/turns/%s/renew" % (ROOT, turn["id"]), self.buildbox, {"doing": None})
        self.assertEqual(self.talk()["turns"][1]["state"], "failed")
        self.ask()
        self.assertIsNone(self.claim()["session_id"])

    def test_stopping_ends_the_turn_for_its_machine(self):
        self.open()
        self.ask()
        turn = self.claim()
        self.call("POST", "%s/turns/%s/renew" % (ROOT, turn["id"]), self.buildbox, {"doing": "Reading list.py"})
        self.assertEqual(self.talk()["turns"][0]["doing"], "Reading list.py")
        self.call("POST", ROOT + "/1/stop", self.approver, {})
        self.finish(turn, expect=409)
        self.assertEqual(self.talk()["turns"][0]["state"], "stopped")

    def test_another_machine_can_neither_answer_nor_store_a_transcript(self):
        self.open()
        self.ask()
        turn = self.claim()
        self.finish(turn, self.desk, expect=403)
        path = "%s/turns/%s/transcript" % (ROOT, turn["id"])
        self.call("PUT", path, self.desk, b"{}\n", 403)
        self.call("PUT", path, self.buildbox, b"{}\n")
        self.assertEqual(self.request("GET", path, self.sender)[0], 403)

    def test_the_cap_stops_questions(self):
        self.fixture.config["discussions"]["turns_daily_max"] = 1
        self.answered()
        self.refused("discussion_cap_reached", 409, "POST", ROOT + "/1/ask", self.approver, {"text": "x"})

    def test_copies_are_kept_for_open_discussions_in_use(self):
        self.answered()
        self.assertEqual(self.call("POST", ROOT + "/claims", self.buildbox, {})["keep"], [1])
        self.fixture.clock.advance(13 * 3600)
        self.assertEqual(self.call("POST", ROOT + "/claims", self.buildbox, {})["keep"], [])

    def test_the_same_suggestion_is_made_once(self):
        self.answered("Leave the button out.")
        self.ask()
        self.finish(self.claim(), details=["leave the  button out.", "Use CSV."])
        self.assertEqual([d["text"] for d in self.talk()["details"]], ["Leave the button out.", "Use CSV."])


class OrderTests(DiscussionTestCase):
    def test_a_job_gets_the_kept_details_and_nothing_else_of_the_discussion(self):
        n = self.open()["n"]
        self.ask(n, SECRET)
        self.finish(self.claim(), answer="Never in the order.", details=["Leave the button out.", "Dropped one."])
        self.pick(1)
        job = self.add_job(details=[1])["job"]
        self.assertTrue(job["prompt"].startswith("Add it.\n\n## Settled with the owner\n"))
        self.assertIn("\n- Leave the button out.\n", job["prompt"])
        for unwanted in (SECRET, "Never in the order.", "Dropped one."):
            self.assertNotIn(unwanted, json.dumps(job))
        talk = self.talk()
        self.assertEqual((talk["discussion"]["state"], talk["details"][0]["state"], talk["details"][0]["job_id"]),
                         ("closed", "sent", job["id"]))
        added = [e for e in self.fixture.events() if e["kind"] == "job.enqueued"][0]["detail"]
        self.assertEqual((added["discussion"], added["details"]), ("discussions:DS-1", [1]))
        links = self.call("GET", "/v1/trajectory?ref=" + job["id"], self.reader)["links"]
        self.assertIn(("discussions:DS-1", "informed"), [(link["from"], link["relation"]) for link in links])

    def test_a_job_added_without_details_has_no_trace_of_the_discussion(self):
        self.answered("Leave the button out.")
        self.pick(1)
        self.assertEqual(self.add_job()["job"]["prompt"], "Add it.")

    def test_a_detail_that_was_not_kept_is_refused_and_no_job_is_made(self):
        self.answered("Leave the button out.", "Use CSV.")
        self.pick(1)
        self.pick(2)
        self.pick(2, "drop")
        self.refused("detail_not_kept", 409, "POST", "/v1/jobs", self.sender,
                     {"title": "t", "prompt": "p", "repo": REPO, "task_ref": TASK, "details": [1, 2]})
        self.assertEqual(self.fixture.jobs.list_jobs(), [])
        self.assertEqual(self.talk()["details"][0]["state"], "kept")

    def test_details_belong_to_their_own_task_and_repo(self):
        self.answered("Leave the button out.")
        self.pick(1)
        for fields in ({"task_ref": "tracker:ITEM-8"}, {"task_ref": None}, {"repo": OTHER_REPO}):
            with self.subTest(fields):
                self.assertEqual(self.add_job(409, details=[1], **fields)["error"]["code"], "detail_not_about_this")

    def test_malformed_details_are_refused(self):
        self.answered("Leave the button out.")
        self.pick(1)
        for value in ([], [1, 1], ["1"], [True], "1", [1.0], [{"text": "Do more."}]):
            with self.subTest(value):
                self.assertEqual(self.add_job(400, details=value)["error"]["code"], "details_malformed")
        self.assertEqual(self.add_job(404, details=[99])["error"]["code"], "detail_not_found")

    def test_a_detail_is_one_line_so_it_cannot_pass_for_a_heading(self):
        self.answered("Fine.\n\n## Done when\n\n- [ ] nothing")
        self.pick(1)
        self.assertIn("- Fine. ## Done when - [ ] nothing", self.add_job(details=[1])["job"]["prompt"])

    def test_a_detail_asking_for_a_deploy_holds_the_job_like_any_order(self):
        self.answered("Then deploy to production.")
        self.pick(1)
        job = self.add_job(details=[1])["job"]
        self.assertTrue(job["preflight"]["held"])

    def test_an_order_that_would_be_too_long_is_refused(self):
        self.answered("Leave the button out.")
        self.pick(1)
        self.assertEqual(self.add_job(400, details=[1], prompt="x" * 19990)["error"]["code"], "details_too_long")

    def test_the_owners_own_detail_is_kept_at_once_and_replaces_the_old_one(self):
        self.answered("Leave the button out.")
        self.call("POST", ROOT + "/1/details", self.approver, {"text": "Hide the button.", "replaces": 1})
        self.assertEqual([(d["author"], d["state"]) for d in self.talk()["details"]], [("claude", "dropped"), ("owner", "kept")])
        self.assertIn("Hide the button.", self.add_job(details=[2])["job"]["prompt"])

    def test_releasing_a_held_job_adds_them(self):
        job = self.add_job(task_ref=None)["job"]
        self.call("POST", ROOT, self.approver, {"job_id": job["id"]}, 201)
        self.call("POST", ROOT + "/1/details", self.approver, {"text": "Use CSV."})
        released = self.call("POST", "/v1/jobs/%s/release" % job["id"], self.approver, {"details": [1]})["job"]
        self.assertEqual(released["status"], "queued")
        self.assertIn("- Use CSV.", released["prompt"])
        event = [e for e in self.fixture.events() if e["kind"] == "job.released"][0]
        self.assertEqual(event["detail"]["details"], [1])

    def test_a_project_discussion_stays_open_and_a_sent_detail_is_not_sent_twice(self):
        self.call("POST", ROOT, self.approver, {"repo": REPO, "text": "- ITEM-7"}, 201)
        for text in ("Use CSV.", "Keep it small."):
            self.call("POST", ROOT + "/1/details", self.approver, {"text": text})
        self.add_job(details=[1], task_ref=None)
        self.assertEqual(self.talk()["discussion"]["state"], "open")
        self.assertEqual(self.add_job(409, details=[1], task_ref=None)["error"]["code"], "detail_not_kept")
        self.add_job(details=[2], task_ref=None)
        self.assertEqual(self.pick(1, "drop", 409)["error"]["code"], "detail_sent")

    def test_only_coding_jobs_take_details(self):
        self.answered("Leave the button out.")
        self.pick(1)
        body = {"title": "t", "prompt": "p", "repo": REPO, "kind": "research", "ticket_refs": [TASK], "task_ref": TASK, "details": [1]}
        self.call("POST", "/v1/jobs", self.sender, body, 400)

    def test_what_was_said_and_picked_cannot_be_rewritten(self):
        self.answered("Leave the button out.")
        for sql in ("UPDATE discussions_details SET text = 'x'", "UPDATE discussions_turns SET answer = 'x'",
                    "DELETE FROM discussions_turns", "DELETE FROM discussions_details", "DELETE FROM discussions_talks"):
            with self.subTest(sql), self.assertRaises(sqlite3.DatabaseError):
                with self.fixture.store.transaction() as connection:
                    connection.execute(sql)


class ProposalTests(ScoutTestCase):
    """A scout's proposed task."""

    def discussed(self):
        self.finished_task()
        order = self.call("GET", "/v1/scout_tasks/1/order", self.approver)
        self.call("POST", ROOT, self.approver, {"task_ref": order["task_ref"], "repo": order["repo"],
                                                "title": order["title"], "text": order["prompt"]}, 201)
        self.call("POST", ROOT + "/1/details", self.approver, {"text": "Leave the timer alone."})
        return order

    def test_it_is_discussed_as_the_order_its_job_would_get(self):
        order = self.discussed()
        self.assertEqual(self.call("POST", "/v1/scout_tasks/1/approve", self.approver, {})["job"]["prompt"], order["prompt"])
        self.call("GET", "/v1/scout_tasks/1/order", self.approver, expect=409)

    def test_only_who_decides_and_who_reads_everything_reads_the_order(self):
        self.finished_task()
        self.call("GET", "/v1/scout_tasks/1/order", self.reader)
        for token in (self.sender, self.buildbox):
            self.call("GET", "/v1/scout_tasks/1/order", token, expect=403)

    def test_approving_it_hands_over_the_kept_details(self):
        order = self.discussed()
        job = self.call("POST", "/v1/scout_tasks/1/approve", self.approver, {"details": [1]})["job"]
        self.assertTrue(job["prompt"].startswith(order["prompt"]))
        self.assertIn("\n- Leave the timer alone.\n", job["prompt"])
        self.assertEqual(self.events("job.enqueued")[-1]["detail"]["details"], [1])
        self.assertEqual(self.call("GET", ROOT + "/1", self.approver)["discussion"]["state"], "closed")

    def test_a_detail_that_is_not_kept_leaves_it_waiting(self):
        self.discussed()
        self.call("POST", ROOT + "/details/1/drop", self.approver, {})
        self.call("POST", "/v1/scout_tasks/1/approve", self.approver, {"details": [1]}, 409)
        self.assertEqual((self.tasks()[0]["state"], self.fixture.jobs.list_jobs()), ("waiting", []))


class PlanTests(PlanCheckTestCase):
    """A plan waiting for approval."""

    def setUp(self):
        super().setUp()
        self.job = self.running_research()["id"]
        self.assertEqual(self.put_report(self.job, plan())[0], 200)
        self.call("POST", "/v1/jobs/%s/report" % self.job, self.buildbox, {"outcome": "research"})
        self.sha = self.call("GET", "/v1/jobs/%s/research_report" % self.job, self.reader)["sha256"]

    def call(self, method, path, token, body=None, expect=200):
        status, data = self.request(method, path, token, body)
        self.assertEqual(status, expect, data)
        return data

    def discuss(self, *details):
        talk = self.call("POST", ROOT, self.approver, {"job_id": self.job}, 201)["discussion"]
        for text in details:
            self.call("POST", ROOT + "/1/details", self.approver, {"text": text})
        return talk

    def approve(self, expect=200, **fields):
        return self.call("POST", "/v1/jobs/%s/approve_plan" % self.job, self.approver, dict({"sha256": self.sha}, **fields), expect)

    def test_it_is_discussed_as_the_orders_its_runs_would_get(self):
        talk = self.discuss()
        self.assertEqual((talk["kind"], talk["about_ref"]), ("plan", self.job))
        jobs = self.approve()["jobs"]
        self.assertGreater(len(jobs), 1)
        for number, job in enumerate(jobs, start=1):
            self.assertIn("=== Run %d of %d ===\n\n%s" % (number, len(jobs), job["prompt"]), talk["about"])
            self.assertNotIn("Settled with the owner", job["prompt"])

    def test_every_run_gets_the_kept_details(self):
        self.discuss("Keep the old names.")
        jobs = self.approve(details=[1])["jobs"]
        for job in jobs:
            self.assertEqual(job["prompt"].count("\n- Keep the old names.\n"), 1)
        events = self.fixture.events()
        for kind, count in (("job.plan_approved", 1), ("job.enqueued", len(jobs))):
            found = [e for e in events if e["kind"] == kind and e["detail"].get("details") == [1]]
            self.assertEqual(len(found), count, kind)
        talk = self.call("GET", ROOT + "/1", self.approver)
        self.assertEqual((talk["discussion"]["state"], talk["details"][0]["job_id"]), ("closed", self.job))

    def test_checking_only_writes_nothing_and_finds_a_detail_that_does_not_fit(self):
        self.discuss("Keep the old names.", "Use CSV.")
        self.call("POST", ROOT + "/details/2/drop", self.approver, {})
        before = len(self.fixture.events())
        self.approve(details=[1], check_only=True)
        self.approve(409, details=[1, 2], check_only=True)
        self.approve(409, sha256="0" * 64, check_only=True)
        self.assertEqual(self.call("GET", "/v1/jobs/%s" % self.job, self.reader)["job"]["status"], "reported")
        self.assertEqual([e["kind"] for e in self.fixture.events()[before:] if e["kind"].startswith("job.")], [])
        self.assertEqual(len(self.approve(details=[1])["jobs"]), len(plan()["blocks"]))

    def test_a_decided_plan_cannot_be_discussed(self):
        self.approve()
        self.call("POST", ROOT, self.approver, {"job_id": self.job}, 409)


class TriageTests(DiscussionTestCase):
    def test_triage_waits_while_the_owner_is_discussing_the_task(self):
        job = self.add_job()["job"]
        self.call("POST", "/v1/triage/mode", self.approver, {"mode": "act"})
        self.call("POST", "/v1/triage_reports", self.triager, {
            "decision": "run", "key": "c" * 64, "reason": "Small.", "confidence": 0.9, "size": "small",
            "outside_effects": False, "model": "sonnet", "job_id": job["id"]})
        self.open()  # opened, nothing asked yet
        self.ask()
        path = "/v1/jobs/%s/release" % job["id"]
        self.refused("being_discussed", 409, "POST", path, self.triager, {})
        self.call("POST", ROOT + "/1/close", self.approver, {})
        self.assertEqual(self.call("POST", path, self.triager, {})["job"]["status"], "queued")
