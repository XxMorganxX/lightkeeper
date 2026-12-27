"""Research jobs (SPEC, Research, plans and checks): a read-only run that ends as a report, a plan
the owner approves in one press, the watch list, and the researcher role."""
from __future__ import annotations

import copy
import sqlite3

from tests.queue_service.support import REPO, OTHER_REPO, SESSION_A, SHA_1
from tests.queue_service.test_api import ServerTestCase

T1, T2, T3 = "tracker:ITEM-1", "tracker:ITEM-2", "tracker:ITEM-3"
CONTEXT = "tracker:ITEM-9"
KEY = "cd" * 32


def block(title="Tidy the importer", tickets=(T1,), **fields) -> dict:
    body = {"title": title, "explanation": "Two tasks ask for the same fix in the importer.",
            "tickets": list(tickets), "touches": ["importer/read.py"], "leaves_alone": "The exporter.",
            "done_when": ["The importer's tests pass."], "size": "small", "risk": "Low: one module.",
            "work_order": "Change importer/read.py so that empty rows are skipped.",
            "blast_radius": {"level": "narrow", "why": "Only the importer's row reader changes."},
            "todo": ["Skip empty rows in the reader", "Run the importer's tests"]}
    body.update(fields)
    return body


def report(**fields) -> dict:
    body = {"verdict": "consolidate", "reason": "",
            "summary": "The importer has three open tasks; two are one change.",
            "blocks": [block(tickets=(T1, T2)), block(title="Name the columns", tickets=(T3,))],
            "left_out": [{"ticket": CONTEXT, "why": "the owner's decision, not an agent's."}],
            "todo": ["Run block 1: tidy the importer", "Run block 2: name the columns", "Merge both pull requests"]}
    body.update(fields)
    return body


class ResearchTestCase(ServerTestCase):
    config_overrides = {"research_auto_daily_max": 2, "research_watches_max": 3}

    def setUp(self):
        super().setUp()
        self.researcher = self.fixture.keys.create("buildbox-research", "researcher")

    def research_body(self, **fields) -> dict:
        body = {"title": "Research: the importer", "prompt": "Topic: the importer.\n\nTasks: ...", "repo": REPO,
                "kind": "research", "ticket_refs": [T1, T2, T3], "context_refs": [CONTEXT],
                "note_paths": ["Projects/importer/notes.md"]}
        body.update(fields)
        return body

    def add_research(self, token=None, **fields):
        return self.request("POST", "/v1/jobs", token or self.sender, self.research_body(**fields))

    def running_research(self, **fields) -> dict:
        status, data = self.add_research(**fields)
        self.assertEqual(status, 201, data)
        job_id = data["job"]["id"]
        self.assertEqual(self.request("POST", "/v1/jobs/{}/release".format(job_id), self.approver, {})[0], 200)
        self.heartbeat(self.buildbox)
        claimed = self.request("POST", "/v1/claims", self.buildbox, {"kinds": ["code", "research"]})[1]["job"]
        self.assertEqual(claimed["id"], job_id)
        status, data = self.request("POST", "/v1/jobs/{}/start".format(job_id), self.buildbox,
                                    {"session_id": SESSION_A, "branch": claimed["branch"]})
        self.assertEqual(status, 200, data)
        return data["job"]

    def put_report(self, job_id, body=None, token=None):
        return self.request("PUT", "/v1/jobs/{}/research_report".format(job_id), token or self.buildbox,
                            report() if body is None else body)

    def reported(self, **fields) -> dict:
        job = self.running_research(**fields)
        self.assertEqual(self.put_report(job["id"])[0], 200)
        status, data = self.request("POST", "/v1/jobs/{}/report".format(job["id"]), self.buildbox, {"outcome": "research"})
        self.assertEqual(status, 200, data)
        return data["job"]

    def add_watch(self, repo=REPO, topic="The importer", token=None):
        return self.request("POST", "/v1/research/watches", token or self.approver, {"repo": repo, "topic": topic})


class AddingTests(ResearchTestCase):
    def test_a_sender_adds_a_research_job_held_with_what_it_was_given(self):
        status, data = self.add_research()
        self.assertEqual(status, 201, data)
        job = data["job"]
        self.assertEqual((job["kind"], job["status"]), ("research", "held"))
        self.assertEqual(job["ticket_refs"], [T1, T2, T3])
        self.assertEqual(job["context_refs"], [CONTEXT])
        self.assertEqual(job["note_paths"], ["Projects/importer/notes.md"])
        event = [e for e in self.fixture.events(job["id"]) if e["kind"] == "job.enqueued"][0]
        self.assertEqual(event["detail"]["kind"], "research")
        self.assertEqual(event["detail"]["ticket_refs"], [T1, T2, T3])

    def test_a_job_without_a_kind_is_a_coding_job(self):
        job = self.add_job()
        self.assertEqual(job["kind"], "code")
        self.assertIsNone(job["ticket_refs"])

    def test_a_research_job_needs_tickets_once_each(self):
        for refs in (None, [], [T1, T1], "ITEM-1", [1], ["two\nlines"]):
            with self.subTest(refs=refs):
                status, data = self.add_research(ticket_refs=refs)
                self.assertEqual(status, 400, data)

    def test_a_ticket_cannot_be_both_plannable_and_context(self):
        self.assertEqual(self.add_research(context_refs=[T1])[0], 400)

    def test_a_coding_job_takes_no_research_fields(self):
        for field, value in (("ticket_refs", [T1]), ("context_refs", [T1]), ("note_paths", ["a.md"]),
                             ("watch_id", 1), ("input_key", KEY)):
            with self.subTest(field=field):
                status, data = self.request("POST", "/v1/jobs", self.sender,
                                            {"title": "t", "prompt": "p", "repo": REPO, field: value})
                self.assertEqual(status, 400, data)

    def test_an_unknown_kind_is_refused(self):
        self.assertEqual(self.add_research(kind="deploy")[0], 400)


class ResearcherRoleTests(ResearchTestCase):
    def test_a_researcher_adds_research_for_a_watched_repo_and_it_arrives_queued(self):
        watch = self.add_watch()[1]["watch"]
        status, data = self.add_research(self.researcher, watch_id=watch["id"], input_key=KEY)
        self.assertEqual(status, 201, data)
        job = data["job"]
        self.assertEqual((job["status"], job["source"], job["watch_id"], job["input_key"]),
                         ("queued", "buildbox-research", watch["id"], KEY))
        self.assertIsNotNone(job["released_at"])

    def test_a_researcher_cannot_add_a_coding_job(self):
        status, data = self.request("POST", "/v1/jobs", self.researcher, {"title": "t", "prompt": "p", "repo": REPO})
        self.assertEqual((status, data["error"]["code"]), (403, "researcher_only_research"))
        self.assertEqual(self.refusals()[-1]["actor"], "buildbox-research")
        self.assertEqual(self.fixture.jobs.list_jobs(), [])

    def test_a_researcher_needs_an_active_watch_for_the_same_repo(self):
        self.assertEqual(self.add_research(self.researcher)[1]["error"]["code"], "no_such_watch")
        self.assertEqual(self.add_research(self.researcher, watch_id=7)[1]["error"]["code"], "no_such_watch")
        other = self.add_watch(repo=OTHER_REPO)[1]["watch"]
        self.assertEqual(self.add_research(self.researcher, watch_id=other["id"])[0], 409)
        watch = self.add_watch()[1]["watch"]
        self.request("POST", "/v1/research/watches/{}/remove".format(watch["id"]), self.approver, {})
        self.assertEqual(self.add_research(self.researcher, watch_id=watch["id"])[0], 409)
        self.assertEqual(self.fixture.jobs.list_jobs(), [])

    def test_researchers_add_at_most_the_daily_cap_in_24_hours(self):
        watch = self.add_watch()[1]["watch"]
        def tickets(number):  # a ticket that already has a job is not sent again
            return ["tracker:CAP-%d" % (number * 2), "tracker:CAP-%d" % (number * 2 + 1)]
        for number in range(2):
            self.assertEqual(self.add_research(self.researcher, watch_id=watch["id"], input_key=str(number) * 64,
                                               ticket_refs=tickets(number))[0], 201)
        status, data = self.add_research(self.researcher, watch_id=watch["id"], input_key="2" * 64,
                                         ticket_refs=tickets(2))
        self.assertEqual((status, data["error"]["code"]), (409, "research_cap_reached"))
        self.assertEqual(self.add_research(ticket_refs=tickets(3))[0], 201)  # the owner's own press is not capped
        self.fixture.clock.advance(24 * 3600 + 1)
        self.assertEqual(self.add_research(self.researcher, watch_id=watch["id"], input_key="2" * 64,
                                           ticket_refs=tickets(2))[0], 201)

    def test_a_researcher_can_do_nothing_else_that_writes(self):
        job = self.add_job()
        for action in ("release", "accept", "withdraw", "merge", "approve_plan", "send_back", "reject", "requeue", "cancel"):
            with self.subTest(action=action):
                self.assertRefused("POST", "/v1/jobs/{}/{}".format(job["id"], action), self.researcher, "buildbox-research")
        self.assertRefused("POST", "/v1/research/watches", self.researcher, "buildbox-research",
                           body={"repo": REPO, "topic": "x"})
        self.assertRefused("POST", "/v1/claims", self.researcher, "buildbox-research")
        self.assertEqual(self.request("GET", "/v1/research/watches", self.researcher)[0], 200)


class WatchTests(ResearchTestCase):
    def test_an_approver_adds_lists_and_removes_a_watch_and_each_is_traced(self):
        status, data = self.add_watch(topic="Importer bugs")
        self.assertEqual(status, 201, data)
        watch = data["watch"]
        self.assertEqual((watch["repo"], watch["topic"], watch["added_by"]), (REPO, "Importer bugs", "ui-approver"))
        listed = self.request("GET", "/v1/research/watches", self.reader)[1]
        self.assertEqual([w["id"] for w in listed["watches"]], [watch["id"]])
        self.assertEqual(listed["auto_daily_max"], 2)
        status, data = self.request("POST", "/v1/research/watches/{}/remove".format(watch["id"]), self.approver, {})
        self.assertEqual(status, 200, data)
        self.assertEqual(self.request("GET", "/v1/research/watches", self.reader)[1]["watches"], [])
        again = self.request("POST", "/v1/research/watches/{}/remove".format(watch["id"]), self.approver, {})
        self.assertEqual((again[0], again[1]["error"]["code"]), (404, "watch_not_found"))
        kinds = [e["kind"] for e in self.fixture.events() if e["kind"].startswith("research.watch")]
        self.assertEqual(kinds, ["research.watch_added", "research.watch_removed"])

    def test_only_an_approver_sets_the_watch_list(self):
        self.assertRefused("POST", "/v1/research/watches", self.sender, "cli-sender", body={"repo": REPO, "topic": "x"})
        watch = self.add_watch()[1]["watch"]
        self.assertRefused("POST", "/v1/research/watches/{}/remove".format(watch["id"]), self.buildbox, "worker-buildbox")

    def test_a_watch_needs_a_repo_and_a_one_line_topic_and_the_list_is_capped(self):
        self.assertEqual(self.add_watch(repo="not a slug")[0], 400)
        self.assertEqual(self.add_watch(topic="two\nlines")[0], 400)
        for number in range(3):
            self.assertEqual(self.add_watch(topic="t{}".format(number))[0], 201)
        status, data = self.add_watch(topic="one more")
        self.assertEqual((status, data["error"]["code"]), (409, "too_many_watches"))


class ReportTests(ResearchTestCase):
    def test_a_reported_research_run_leaves_a_completed_outcome(self):
        job = self.reported()
        [outcome] = self.request("GET", "/v1/run_outcomes?job=" + job["id"], self.reader)[1]["outcomes"]
        self.assertEqual((outcome["status"], outcome["outcome"], outcome["job_status"], outcome["kind"]),
                         ("completed", "research", "reported", "research"))

    def test_the_worker_stores_the_report_and_then_reports_the_job_reported(self):
        job = self.running_research()
        status, data = self.put_report(job["id"])
        self.assertEqual(status, 200, data)
        self.assertEqual((data["stored"]["attempt"], data["stored"]["blocks"], data["stored"]["tickets"]), (1, 2, 3))
        status, data = self.request("POST", "/v1/jobs/{}/report".format(job["id"]), self.buildbox,
                                    {"outcome": "research", "cost_usd": 1.5, "duration_ms": 9000})
        self.assertEqual((status, data["job"]["status"]), (200, "reported"))
        self.assertIsNone(data["job"]["lease_until"])
        kinds = self.kinds(job["id"])
        self.assertLess(kinds.index("research.report_stored"), kinds.index("run.reported"))
        status, data = self.request("GET", "/v1/jobs/{}/research_report".format(job["id"]), self.reader)
        self.assertEqual(status, 200)
        self.assertEqual(data["report"], report())
        self.assertEqual(data["attempt"], 1)
        self.assertEqual(len(data["sha256"]), 64)

    def test_the_same_report_again_is_fine_and_a_different_one_is_refused(self):
        job = self.running_research()
        self.assertEqual(self.put_report(job["id"])[0], 200)
        self.assertEqual(self.put_report(job["id"])[0], 200)
        status, data = self.put_report(job["id"], report(summary="Something else."))
        self.assertEqual((status, data["error"]["code"]), (409, "report_conflict"))
        self.assertEqual(self.kinds(job["id"]).count("research.report_stored"), 1)

    def test_a_stored_report_cannot_be_changed_or_deleted_in_the_database(self):
        job = self.running_research()
        self.put_report(job["id"])
        for statement in ("UPDATE research_reports SET body = '{}'", "DELETE FROM research_reports"):
            with self.subTest(statement=statement):
                with self.assertRaises(sqlite3.DatabaseError):
                    with self.fixture.store.transaction() as connection:
                        connection.execute(statement)

    def test_every_citation_is_checked(self):
        bad = {
            "a ticket the job was not given": report(blocks=[block(tickets=("tracker:ITEM-77",))]),
            "a context ticket in a block": report(blocks=[block(tickets=(CONTEXT,))]),
            "one ticket in two blocks": report(blocks=[block(tickets=(T1,)), block(tickets=(T1, T2))]),
            "one ticket twice in a block": report(blocks=[block(tickets=(T1, T1))]),
            "a block with no ticket": report(blocks=[block(tickets=())]),
            "no blocks": report(blocks=[]),
            "left out names an unknown ticket": report(left_out=[{"ticket": "tracker:ITEM-77", "why": "x"}]),
        }
        job = self.running_research()
        for name, body in bad.items():
            with self.subTest(name):
                status, data = self.put_report(job["id"], body)
                self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"), data)
        self.assertNotIn("research.report_stored", self.kinds(job["id"]))

    def test_the_shape_and_the_limits_are_checked(self):
        job = self.running_research()
        bad = [report(summary=""), report(summary="x" * 6001), report(blocks="none"),
               report(blocks=[block(size="huge")]), report(blocks=[block(title="two\nlines")]),
               report(blocks=[block(touches=[])]), report(blocks=[block(done_when=["x" * 301])]),
               report(blocks=[block(work_order="")]), report(blocks=[block(tickets=(T1,))] * 9),
               report(left_out="none"), report(extra="field"), report(blocks=[block(extra="field")])]
        bad += [report(todo=[]), report(todo=["x"] * 13), report(todo=["x" * 161]), report(todo=["two\nlines"]),
                report(todo="one step"), report(blocks=[block(todo=[])]), report(blocks=[block(todo=["x"] * 9)]),
                report(blocks=[block(todo=["x" * 121])]), report(blocks=[block(todo=[""])])]
        missing_plan_todo = report()
        del missing_plan_todo["todo"]
        missing_block_todo = report(blocks=[block()])
        del missing_block_todo["blocks"][0]["todo"]
        bad += [missing_plan_todo, missing_block_todo]
        for body in bad:
            with self.subTest(body=str(body)[:60]):
                self.assertEqual(self.put_report(job["id"], body)[0], 400)

    def test_only_the_machine_running_a_research_job_stores_its_report(self):
        job = self.running_research()
        self.heartbeat(self.desk)
        self.assertEqual(self.put_report(job["id"], token=self.desk)[0], 403)
        self.assertRefused("PUT", "/v1/jobs/{}/research_report".format(job["id"]), self.approver, "ui-approver",
                           body=report())

    def test_a_coding_job_takes_no_report_and_no_research_outcome(self):
        job = self.add_released_job()
        self.heartbeat(self.buildbox)
        claimed = self.request("POST", "/v1/claims", self.buildbox, {})[1]["job"]
        self.request("POST", "/v1/jobs/{}/start".format(job["id"]), self.buildbox,
                     {"session_id": SESSION_A, "branch": claimed["branch"]})
        status, data = self.put_report(job["id"])
        self.assertEqual((status, data["error"]["code"]), (409, "wrong_kind"))
        status, data = self.request("POST", "/v1/jobs/{}/report".format(job["id"]), self.buildbox, {"outcome": "research"})
        self.assertEqual((status, data["error"]["code"]), (409, "wrong_kind"))

    def test_a_research_job_cannot_hand_in_a_result_or_finish_without_a_report(self):
        job = self.running_research()
        status, data = self.request("POST", "/v1/jobs/{}/report".format(job["id"]), self.buildbox, {
            "outcome": "ready", "head_sha": SHA_1})
        self.assertEqual((status, data["error"]["code"]), (409, "wrong_kind"))
        status, data = self.request("POST", "/v1/jobs/{}/report".format(job["id"]), self.buildbox, {"outcome": "research"})
        self.assertEqual((status, data["error"]["code"]), (409, "no_research_report"))
        status, data = self.request("POST", "/v1/jobs/{}/report".format(job["id"]), self.buildbox,
                                    {"outcome": "failed", "note": "nothing to plan"})
        self.assertEqual(data["job"]["status"], "failed")

    def test_a_job_with_no_report_answers_404(self):
        job = self.running_research()
        status, data = self.request("GET", "/v1/jobs/{}/research_report".format(job["id"]), self.reader)
        self.assertEqual((status, data["error"]["code"]), (404, "report_not_found"))


class PlanTests(ResearchTestCase):
    def approve_plan(self, job_id, body=None, token=None):
        """Approves with the stored report's hash unless the test gives its own body."""
        if body is None or "sha256" not in body:
            status, data = self.request("GET", "/v1/jobs/{}/research_report".format(job_id), self.reader)
            body = dict(body or {}, sha256=data["sha256"] if status == 200 else "0" * 64)
        return self.request("POST", "/v1/jobs/{}/approve_plan".format(job_id), token or self.approver, body)

    def test_a_plan_is_not_approved_without_the_hash_of_the_report_that_was_read(self):
        research = self.reported()
        path = "/v1/jobs/{}/approve_plan".format(research["id"])
        status, data = self.request("POST", path, self.approver, {})
        self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"))
        self.assertEqual(self.request("GET", "/v1/jobs/{}".format(research["id"]), self.reader)[1]["job"]["status"],
                         "reported")

    def test_a_worker_that_does_not_say_it_runs_research_is_never_given_a_research_job(self):
        status, data = self.add_research()
        job_id = data["job"]["id"]
        self.assertEqual(self.request("POST", "/v1/jobs/{}/release".format(job_id), self.approver, {})[0], 200)
        self.heartbeat(self.buildbox)
        self.assertIsNone(self.request("POST", "/v1/claims", self.buildbox, {})[1]["job"])
        self.assertIsNone(self.request("POST", "/v1/claims", self.buildbox, {"kinds": ["code"]})[1]["job"])
        status, data = self.request("POST", "/v1/claims", self.buildbox, {"kinds": ["nonsense"]})
        self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"))
        claimed = self.request("POST", "/v1/claims", self.buildbox, {"kinds": ["code", "research"]})[1]["job"]
        self.assertEqual(claimed["id"], job_id)

    def test_the_watchers_refused_adds_are_traced(self):
        status, data = self.add_research(self.researcher)
        self.assertEqual((status, data["error"]["code"]), (409, "no_such_watch"))
        refusal = [e for e in self.fixture.events() if e["kind"] == "access.refused"][-1]
        self.assertEqual(refusal["detail"]["reason_code"], "no_such_watch")

    def test_approving_a_plan_queues_one_coding_job_per_block_in_order(self):
        research = self.reported(base_branch="develop")
        sha = self.request("GET", "/v1/jobs/{}/research_report".format(research["id"]), self.reader)[1]["sha256"]
        status, data = self.approve_plan(research["id"], {"sha256": sha})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["job"]["status"], "planned")
        first, second = data["jobs"]
        self.assertEqual((first["title"], second["title"]), ("Tidy the importer", "Name the columns"))
        for number, made in enumerate((first, second), start=1):
            self.assertEqual((made["kind"], made["status"], made["repo"], made["base_branch"], made["source"]),
                             ("code", "queued", REPO, "develop", "ui-approver"))
            self.assertEqual((made["parent_job"], made["block"]), (research["id"], number))
            self.assertIsNotNone(made["released_at"])
        self.assertEqual((first["ticket_refs"], second["ticket_refs"]), ([T1, T2], [T3]))
        for text in ("Two tasks ask for the same fix", "importer/read.py", "The exporter.", "ITEM-1",
                     "- [ ] The importer's tests pass.", "empty rows are skipped",
                     "- [ ] Skip empty rows in the reader\n- [ ] Run the importer's tests"):
            self.assertIn(text, first["prompt"])
        # The plan's own to-do is not a run's work: a run does only its block.
        self.assertNotIn("Merge both pull requests", first["prompt"])
        event = [e for e in self.fixture.events(research["id"]) if e["kind"] == "job.plan_approved"][0]
        self.assertEqual(event["actor"], "ui-approver")
        self.assertEqual(event["detail"]["jobs"], [first["id"], second["id"]])
        self.assertEqual(event["detail"]["sha256"], sha)
        enqueued = [e for e in self.fixture.events(first["id"]) if e["kind"] == "job.enqueued"][0]
        self.assertEqual((enqueued["detail"]["parent_job"], enqueued["detail"]["block"]), (research["id"], 1))
        # Machines take the oldest queued job first, so the plan runs in its order.
        self.assertEqual(self.request("POST", "/v1/claims", self.buildbox, {})[1]["job"]["id"], first["id"])

    def test_a_plan_is_approved_once_and_only_as_it_was_read(self):
        research = self.reported()
        status, data = self.approve_plan(research["id"], {"sha256": "0" * 64})
        self.assertEqual((status, data["error"]["code"]), (409, "stale_report"))
        self.assertEqual(self.approve_plan(research["id"])[0], 200)
        self.assertEqual(self.approve_plan(research["id"])[0], 409)
        self.assertEqual(len(self.fixture.jobs.list_jobs()), 3)

    def test_only_an_approver_approves_a_plan_and_only_a_reported_research_job_has_one(self):
        research = self.reported()
        for token, actor in ((self.sender, "cli-sender"), (self.buildbox, "worker-buildbox")):
            self.assertRefused("POST", "/v1/jobs/{}/approve_plan".format(research["id"]), token, actor)
        coding = self.add_job()
        status, data = self.approve_plan(coding["id"])
        self.assertEqual((status, data["error"]["code"]), (409, "wrong_kind"))
        held = self.add_research(ticket_refs=["tracker:ITEM-20", "tracker:ITEM-21"])[1]["job"]
        self.assertEqual(self.approve_plan(held["id"])[0], 409)

    def test_rejecting_a_reported_plan_dismisses_it_and_touches_no_pull_request(self):
        research = self.reported()
        status, data = self.request("POST", "/v1/jobs/{}/reject".format(research["id"]), self.approver,
                                    {"note": "Too broad."})
        self.assertEqual((status, data["job"]["status"]), (200, "rejected"))
        self.assertEqual(self.fixture.host.calls, [])
        self.assertEqual(self.approve_plan(research["id"])[0], 409)

    def test_a_research_job_is_never_accepted_merged_or_sent_back(self):
        research = self.reported()
        for action, body in (("accept", {"head_sha": SHA_1, "how": "branch"}), ("withdraw", {}), ("merge", {"head_sha": SHA_1}),
                             ("send_back", {"note": "again"})):
            with self.subTest(action=action):
                self.assertEqual(self.request("POST", "/v1/jobs/{}/{}".format(research["id"], action),
                                              self.approver, body)[0], 409)


class OldDatabaseTests(ResearchTestCase):
    def test_a_job_row_from_before_research_reads_as_a_coding_job(self):
        job = self.add_job()
        with self.fixture.store.transaction() as connection:
            connection.execute("UPDATE jobs SET kind = NULL WHERE id = ?", (job["id"],))
        self.assertEqual(self.request("GET", "/v1/jobs/{}".format(job["id"]), self.reader)[1]["job"]["kind"], "code")
        self.assertEqual(copy.deepcopy(self.fixture.jobs.get_job(job["id"]))["ticket_refs"], None)
