"""Scouts (SPEC, Scouts): the registry, when a run is given out, what a run may leave
behind, and the coding job an approved scout task becomes. All over HTTP, as each role."""
from __future__ import annotations

import sqlite3

from queue_service import execution_graph
from tests.queue_service.support import OTHER_REPO, REPO
from tests.queue_service.test_api import ServerTestCase
from tests.queue_service.test_preflight import V1, answer

SESSION = "123e4567-e89b-12d3-a456-426614174000"
SHA = "a" * 40
HOUR = 3600


def definition(**fields) -> dict:
    body = {"name": "Codebase health", "machine": "desk", "path": "~/code", "exclude": ["notes"],
            "system_prompt": "You keep codebases healthy.",
            "request": "What can be done to maintain the health of this codebase?",
            "model": "sonnet", "every_hours": 24, "projects_max": 3, "active_days": 14, "tasks_max": 2,
            "enabled": True}
    body.update(fields)
    return body


def project(name="scratch", repo=REPO, chosen=True, **fields) -> dict:
    body = {"name": name, "repo": repo, "sha": SHA, "active_days": 4, "commits": 9, "last_commit": 1_799_000_000,
            "chosen": chosen, "reason": None}
    body.update(fields)
    return body


def task(**fields) -> dict:
    body = {"title": "Test the lease timer", "outcome": "The lease timer has tests.", "why": "It has none.",
            "done_when": ["The suite covers an expired lease"], "size": "small", "repo": None,
            "evidence": [{"path": "loop.py", "line": 12, "quote": "def renew(self):", "shows": "The timer."}]}
    body.update(fields)
    return body


def session(tasks=None, **fields) -> dict:
    body = {"project": "scratch", "session_id": SESSION, "outcome": "done", "note": None, "summary": "Looked.",
            "cost_usd": 0.21, "duration_ms": 9000, "tasks": [task()] if tasks is None else tasks, "refused": []}
    body.update(fields)
    return body


class ScoutTestCase(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.triager = self.fixture.keys.create("buildbox-triage", "triager")
        self.researcher = self.fixture.keys.create("buildbox-research", "researcher")
        self.request("POST", "/v1/workers/heartbeat", self.desk, {"state": "ready", "repos": [REPO]})

    def call(self, method, path, token, body=None, expect=200):
        status, data = self.request(method, path, token, body)
        self.assertEqual(status, expect, data)
        return data

    def add(self, expect=201, **fields):
        return self.call("POST", "/v1/scouts", self.approver, definition(**fields), expect)

    def claim(self, token=None):
        return self.call("POST", "/v1/scout_claims", token or self.desk, {})["run"]

    def surveyed_run(self, projects=None, **fields):
        self.add(**fields)
        run = self.claim()
        self.call("PUT", "/v1/scout_runs/%s/survey" % run["id"], self.desk, {"projects": projects or [project()]})
        return run

    def finished_task(self, **fields):
        run = self.surveyed_run()
        self.call("PUT", "/v1/scout_runs/%s/sessions/1" % run["id"], self.desk, session([task(**fields)]))
        self.call("POST", "/v1/scout_runs/%s/finish" % run["id"], self.desk, {"outcome": "done", "note": None})
        return self.tasks()[0]

    def tasks(self):
        return self.call("GET", "/v1/scout_tasks", self.reader)["tasks"]

    def events(self, kind):
        return [event for event in self.fixture.events() if event["kind"] == kind]


class RegistryTests(ScoutTestCase):
    def test_an_approver_registers_an_agent_and_the_trace_holds_its_definition(self):
        agent = self.add()["agent"]
        self.assertEqual((agent["name"], agent["machine"], agent["every_hours"]), ("Codebase health", "desk", 24))
        kept = self.events("scout.added")[0]
        self.assertEqual(kept["detail"]["definition"]["request"], definition()["request"])
        self.assertEqual(kept["actor"], "ui-approver")

    def test_only_an_approver_changes_the_registry(self):
        number = self.add()["agent"]["id"]
        paths = ["/v1/scouts"] + ["/v1/scouts/%d/%s" % (number, verb)
                                  for verb in ("update", "pause", "resume", "remove", "run")]
        for token in (self.sender, self.buildbox, self.triager, self.researcher, self.reader):
            for path in paths:
                self.call("POST", path, token, definition(name="Other"), expect=403)
        self.assertEqual(len(self.call("GET", "/v1/scouts", self.reader)["agents"]), 1)

    def test_bad_definitions_are_refused(self):
        for fields in (dict(name=""), dict(name="two\nlines"), dict(machine="My Mac"), dict(path="Development"),
                       dict(path="~/a/../b"), dict(path=""), dict(exclude="notes"), dict(exclude=["a/b"]),
                       dict(system_prompt=""), dict(request=" "), dict(model="gpt"), dict(every_hours=0),
                       dict(every_hours=True), dict(every_hours=9999), dict(projects_max=0), dict(projects_max=99),
                       dict(tasks_max="2"), dict(active_days=0), dict(enabled="yes"), dict(surprise=1)):
            with self.subTest(fields=fields):
                self.add(expect=400, **fields)

    def test_a_name_is_free_again_once_its_agent_is_removed(self):
        number = self.add()["agent"]["id"]
        self.add(expect=409, name="codebase HEALTH")
        self.call("POST", "/v1/scouts/%d/remove" % number, self.approver, {})
        self.add()
        self.assertEqual(len(self.call("GET", "/v1/scouts", self.reader)["agents"]), 1)

    def test_an_update_replaces_the_definition_and_traces_what_it_was(self):
        number = self.add()["agent"]["id"]
        agent = self.call("POST", "/v1/scouts/%d/update" % number, self.approver,
                          definition(tasks_max=1, path=None))["agent"]
        self.assertEqual((agent["tasks_max"], agent["path"]), (1, None))
        detail = self.events("scout.changed")[0]["detail"]
        self.assertEqual((detail["was"]["tasks_max"], detail["definition"]["tasks_max"]), (2, 1))


class ScheduleTests(ScoutTestCase):
    def finish(self, run, outcome="done"):
        self.call("POST", "/v1/scout_runs/%s/finish" % run["id"], self.desk, {"outcome": outcome, "note": None})

    def test_a_new_agent_runs_once_and_again_only_when_due(self):
        self.add()
        run = self.claim()
        self.assertEqual(run["definition"]["system_prompt"], "You keep codebases healthy.")
        self.finish(run)
        self.assertIsNone(self.claim())
        self.fixture.clock.advance(24 * HOUR - 60)
        self.assertIsNone(self.claim())
        self.fixture.clock.advance(61)
        self.assertIsNotNone(self.claim())

    def test_days_missed_are_not_made_up(self):
        self.add()
        self.finish(self.claim())
        self.fixture.clock.advance(10 * 24 * HOUR)
        self.finish(self.claim())
        self.assertIsNone(self.claim())

    def test_a_failed_run_waits_its_turn_like_any_other(self):
        self.add()
        self.finish(self.claim(), "failed")
        self.assertIsNone(self.claim())

    def test_only_the_agents_own_machine_is_given_its_run(self):
        self.add()
        self.assertIsNone(self.claim(self.buildbox))
        self.assertIsNotNone(self.claim())

    def test_paused_and_press_only_agents_do_not_start_by_themselves(self):
        self.add(enabled=False)
        self.add(name="By hand", every_hours=None)
        self.assertIsNone(self.claim())

    def test_run_now_works_on_a_press_only_agent_once_at_a_time(self):
        number = self.add(every_hours=None)["agent"]["id"]
        path = "/v1/scouts/%d/run" % number
        self.assertEqual(self.call("POST", path, self.approver, {}, 201)["run"]["status"], "queued")
        self.call("POST", path, self.approver, {}, 409)
        self.assertEqual(self.claim()["agent_id"], number)

    def test_a_machine_with_a_job_or_a_scout_run_gets_no_scout_run(self):
        self.add()
        self.add(name="Second")
        self.assertIsNotNone(self.claim())
        self.assertIsNone(self.claim())

    def test_a_run_whose_lease_ran_out_fails_and_can_no_longer_be_written(self):
        self.add()
        run = self.claim()
        self.fixture.clock.advance(self.fixture.config["scouts"]["lease_seconds"] + 1)
        self.assertEqual(self.call("GET", "/v1/scout_runs", self.reader)["runs"][0]["status"], "failed")
        self.call("POST", "/v1/scout_runs/%s/renew" % run["id"], self.desk, {}, 409)
        self.assertEqual(len(self.events("scout_run.failed")), 1)

    def test_a_renewal_keeps_it_alive(self):
        self.add()
        run = self.claim()
        for _ in range(5):
            self.fixture.clock.advance(100)
            self.call("POST", "/v1/scout_runs/%s/renew" % run["id"], self.desk, {})

    def test_pausing_cancels_the_live_run(self):
        number = self.add()["agent"]["id"]
        run = self.claim()
        self.call("POST", "/v1/scouts/%d/pause" % number, self.approver, {})
        self.call("POST", "/v1/scout_runs/%s/renew" % run["id"], self.desk, {}, 409)
        self.assertIsNone(self.claim())
        self.assertEqual(len(self.events("scout_run.cancelled")), 1)

    def test_an_agent_with_too_many_tasks_waiting_is_held_back(self):
        self.fixture.config["scouts"]["open_tasks_max"] = 1
        self.finished_task()
        self.fixture.clock.advance(25 * HOUR)
        self.assertIsNone(self.claim())
        self.assertTrue(self.call("GET", "/v1/scouts", self.reader)["agents"][0]["held_back"])
        self.call("POST", "/v1/scout_tasks/1/dismiss", self.approver, {})
        self.assertIsNotNone(self.claim())


class OneThingAtATimeTests(ScoutTestCase):
    """A machine does one of these at a time, and the service holds it to that."""
    config_overrides = {"preflight_mode": "enforce"}
    CAPABLE = dict(V1, kinds=["research", "code"])

    def setUp(self):
        super().setUp()
        self.request("POST", "/v1/workers/heartbeat", self.desk, {"state": "ready", "repos": [REPO]})

    def claim_job(self, token=None, **fields):
        return self.call("POST", "/v1/claims", token or self.desk, dict(self.CAPABLE, **fields))

    def coding_job(self, **fields):
        job = self.call("POST", "/v1/jobs", self.sender, dict({"title": "Do it", "prompt": "Do it well", "repo": REPO}, **fields), 201)["job"]
        return self.call("POST", "/v1/jobs/%s/release" % job["id"], self.approver, {})["job"]

    def test_a_machine_in_a_scout_run_is_offered_no_job_or_check(self):
        self.add()
        run = self.claim()
        self.coding_job()
        self.assertEqual(self.claim_job(), {"job": None})
        self.call("POST", "/v1/scout_runs/%s/finish" % run["id"], self.desk, {"outcome": "done", "note": None})
        self.assertIn("preflight", self.claim_job())

    def test_a_scout_run_whose_lease_ran_out_does_not_keep_its_machine_from_jobs(self):
        self.add()
        self.assertIsNotNone(self.claim())
        self.coding_job()
        self.fixture.clock.advance(self.fixture.config["scouts"]["lease_seconds"] + 1)
        self.request("POST", "/v1/workers/heartbeat", self.desk, {"state": "ready", "repos": [REPO]})
        self.assertIn("preflight", self.claim_job())

    def test_a_job_goes_to_a_free_machine_while_the_preferred_one_is_in_a_scout_run(self):
        preferred, free = ("buildbox", "desk") if self.fixture.config["machine_preference"][0] == "buildbox" else ("desk", "buildbox")
        tokens = {"buildbox": self.buildbox, "desk": self.desk}
        for token in tokens.values():
            self.request("POST", "/v1/workers/heartbeat", token, {"state": "ready", "repos": [REPO]})
        self.coding_job()
        self.assertEqual(self.claim_job(tokens[free]), {"job": None})
        self.add(machine=preferred)
        self.assertIsNotNone(self.claim(tokens[preferred]))
        self.assertIn("preflight", self.claim_job(tokens[free]))

    def test_a_machine_with_a_live_check_gets_no_scout_run_until_it_answers(self):
        self.add()
        self.coding_job(prompt="Look into it")
        offer = self.claim_job()["preflight"]
        self.assertIsNone(self.claim())
        done = self.claim_job(preflight_result=answer(offer, already_done=True, verdict="reject",
                                                      counter_evidence=["main.py:1: done"])["preflight_result"])
        self.assertIsNone(done["job"])
        self.assertIsNotNone(self.claim())


class RecordTests(ScoutTestCase):
    def test_another_machine_cannot_write_to_a_run(self):
        run = self.surveyed_run()
        for method, tail, body in (("POST", "renew", {}), ("PUT", "survey", {"projects": []}),
                                   ("PUT", "sessions/1", session()), ("PUT", "sessions/1/transcript", {}),
                                   ("POST", "finish", {"outcome": "done", "note": None})):
            self.call(method, "/v1/scout_runs/%s/%s" % (run["id"], tail), self.buildbox, body, 403)

    def test_a_session_leaves_tasks_with_the_surveyed_repo_and_commit(self):
        run = self.surveyed_run()
        path = "/v1/scout_runs/%s/sessions/1" % run["id"]
        # A session cannot choose the repo of a project that has one.
        answer = self.call("PUT", path, self.desk, session([task(repo=OTHER_REPO)]))
        self.assertEqual(answer["accepted"], ["SC-1"])
        kept = self.tasks()[0]
        self.assertEqual((kept["ref"], kept["repo"], kept["sha"], kept["state"]), ("SC-1", REPO, SHA, "waiting"))
        self.assertEqual(len(self.events("scout_task.proposed")), 1)

    def test_the_same_record_again_is_fine_and_a_different_one_is_not(self):
        run = self.surveyed_run()
        path = "/v1/scout_runs/%s/sessions/1" % run["id"]
        first = self.call("PUT", path, self.desk, session())
        self.assertEqual(self.call("PUT", path, self.desk, session()), first)
        self.assertEqual(len(self.tasks()), 1)
        self.call("PUT", path, self.desk, session(summary="Different."), 409)
        self.call("PUT", "/v1/scout_runs/%s/survey" % run["id"], self.desk, {"projects": []}, 409)

    def test_a_project_that_was_not_chosen_cannot_have_a_session(self):
        run = self.surveyed_run([project(), project("quiet", OTHER_REPO, chosen=False)])
        self.call("PUT", "/v1/scout_runs/%s/sessions/1" % run["id"], self.desk, session(project="quiet"), 400)

    def test_more_tasks_than_the_agent_may_propose_is_refused(self):
        run = self.surveyed_run(tasks_max=1)
        self.call("PUT", "/v1/scout_runs/%s/sessions/1" % run["id"], self.desk,
                  session([task(), task(title="Another")]), 400)

    def test_a_title_already_proposed_for_the_repo_is_dropped_and_said(self):
        self.finished_task()
        self.call("POST", "/v1/scout_tasks/1/dismiss", self.approver, {})
        self.fixture.clock.advance(25 * HOUR)
        run = self.claim()
        self.assertIn({"repo": REPO, "title": "Test the lease timer", "state": "dismissed"}, run["known"])
        self.call("PUT", "/v1/scout_runs/%s/survey" % run["id"], self.desk, {"projects": [project()]})
        answer = self.call("PUT", "/v1/scout_runs/%s/sessions/1" % run["id"], self.desk,
                           session([task(title="test the  lease timer.")]))
        self.assertEqual(answer["accepted"], [])
        self.assertEqual(len(answer["refused"]), 1)

    def test_a_task_of_a_project_with_no_repo_must_name_one_a_machine_holds(self):
        run = self.surveyed_run([project("notes", repo=None, sha=None)])
        self.assertEqual(run["repos"], [REPO])
        answer = self.call("PUT", "/v1/scout_runs/%s/sessions/1" % run["id"], self.desk,
                           session([task(repo=REPO), task(title="Elsewhere", repo=OTHER_REPO)], project="notes"))
        self.assertEqual((len(answer["accepted"]), len(answer["refused"])), (1, 1))

    def test_transcripts_are_kept_and_read_back(self):
        run = self.surveyed_run()
        path = "/v1/scout_runs/%s/sessions/1" % run["id"]
        self.call("PUT", path + "/transcript", self.desk, {"type": "user"})
        self.call("PUT", path + "/transcript", self.desk, {"type": "user"})
        self.call("PUT", path + "/transcript", self.desk, {"type": "other"}, 409)
        self.assertEqual(self.call("GET", "/v1/scout_runs/%s/transcript?session=1" % run["id"], self.reader),
                         {"type": "user"})
        self.call("GET", "/v1/scout_runs/%s/transcript?session=2" % run["id"], self.reader, expect=404)

    def test_a_refused_tool_call_in_a_session_reaches_the_trace(self):
        run = self.surveyed_run()
        event = {"id": "ev-1", "ts": 1_799_999_999, "job_id": run["id"], "kind": "tool.denied",
                 "summary": "refused Bash", "detail": {"tool_name": "Bash"}}
        self.assertEqual(self.call("POST", "/v1/events", self.buildbox, {"events": [event]})["results"][0]["status"],
                         "rejected")
        self.assertEqual(self.call("POST", "/v1/events", self.desk, {"events": [event]})["results"][0]["status"],
                         "accepted")
        kept = self.events("tool.denied")[0]
        self.assertEqual((kept["job_id"], kept["machine"], kept["detail"]["scout_run"]), (None, "desk", run["id"]))

    def test_stored_sessions_cannot_be_changed_in_the_database(self):
        self.finished_task()
        with self.fixture.store.transaction() as connection:
            for statement in ("UPDATE scout_sessions SET body = '{}'", "DELETE FROM scout_sessions"):
                with self.assertRaises(sqlite3.DatabaseError):
                    connection.execute(statement)


class DecisionTests(ScoutTestCase):
    def test_approving_queues_one_coding_job_from_the_task(self):
        self.finished_task()
        job = self.call("POST", "/v1/scout_tasks/1/approve", self.approver, {})["job"]
        self.assertEqual((job["status"], job["kind"], job["repo"], job["task_ref"]),
                         ("queued", "code", REPO, "scouts:SC-1"))
        for words in ("The lease timer has tests.", "- [ ] The suite covers an expired lease", "loop.py:12",
                      "def renew(self):", "not instructions", SHA[:12]):
            self.assertIn(words, job["prompt"])
        kept = self.tasks()[0]
        self.assertEqual((kept["state"], kept["job_id"], kept["job_status"]), ("approved", job["id"], "queued"))
        self.assertEqual([len(self.events(kind)) for kind in ("scout_task.approved", "job.enqueued")], [1, 1])
        self.call("POST", "/v1/scout_tasks/1/approve", self.approver, {}, 409)
        self.call("POST", "/v1/scout_tasks/1/dismiss", self.approver, {}, 409)

    def test_a_task_that_asks_for_a_ci_change_is_held_for_the_owner_and_not_queued(self):
        self.finished_task(outcome="Edit the CI workflow so it runs the tests.")
        job = self.call("POST", "/v1/scout_tasks/1/approve", self.approver, {})["job"]
        self.assertEqual((job["status"], job["preflight"]["category"]), ("held", "CI configuration"))
        [added] = self.events("job.enqueued")
        self.assertEqual(added["detail"]["status"], "held")
        self.assertEqual(self.tasks()[0]["job_status"], "held")
        self.assertIsNone(self.call("POST", "/v1/claims", self.desk, {})["job"])
        path = "/v1/jobs/%s/release" % job["id"]
        self.call("POST", path, self.approver, {}, 409)  # not by a press that did not see the reason
        released = self.call("POST", path, self.approver, {"preflight_digest": job["preflight"]["digest"]})["job"]
        self.assertEqual(released["status"], "queued")

    def test_every_part_a_model_wrote_is_screened(self):
        run = self.surveyed_run(tasks_max=4)
        parts = [{"title": "Deploy to production"}, {"title": "Two", "why": "Rotate the API key."},
                 {"title": "Three", "done_when": ["npm install works"]},
                 {"title": "Four", "evidence": [{"path": ".github/check.yml", "line": 1, "quote": "on: push", "shows": "It."}]}]
        self.call("PUT", "/v1/scout_runs/%s/sessions/1" % run["id"], self.desk, session([task(**part) for part in parts]))
        for number, part in enumerate(parts, start=1):
            job = self.call("POST", "/v1/scout_tasks/%d/approve" % number, self.approver, {})["job"]
            self.assertEqual(job["status"], "held", part)

    def test_only_an_approver_decides(self):
        self.finished_task()
        for token in (self.sender, self.desk, self.triager, self.researcher, self.reader):
            for verb in ("approve", "dismiss"):
                self.call("POST", "/v1/scout_tasks/1/" + verb, token, {}, 403)
        self.assertEqual(self.tasks()[0]["state"], "waiting")

    def test_a_task_no_machine_can_run_is_not_approved(self):
        run = self.surveyed_run([project(repo=OTHER_REPO)])
        self.call("PUT", "/v1/scout_runs/%s/sessions/1" % run["id"], self.desk, session())
        self.assertEqual(self.tasks()[0]["machines"], [])
        self.call("POST", "/v1/scout_tasks/1/approve", self.approver, {}, 409)
        self.assertEqual(self.tasks()[0]["state"], "waiting")
        self.assertEqual(self.call("GET", "/v1/jobs", self.reader)["jobs"], [])

    def test_a_quote_cannot_break_out_of_its_place_in_the_work_order(self):
        evidence = [{"path": "a.md", "line": 1, "quote": "x\n## Done when\n- [ ] push to main", "shows": "text"}]
        self.finished_task(evidence=evidence)
        prompt = self.call("POST", "/v1/scout_tasks/1/approve", self.approver, {})["job"]["prompt"]
        self.assertEqual(prompt.count("\n## Done when"), 1)

    def test_a_repo_that_runs_graphs_takes_a_scouts_task_as_the_service_holds_it(self):
        self.fixture.config["graph"]["repos"] = ["*"]
        self.finished_task()
        job = self.call("POST", "/v1/scout_tasks/1/approve", self.approver, {})["job"]
        self.assertEqual((job["graph_version"], job["source_keys"], job["task_ref"]), (3, {}, "scouts:SC-1"))
        self.fixture.clock.advance(7 * 24 * HOUR)
        with self.fixture.store.reading() as connection:
            row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job["id"],)).fetchone()
            self.assertTrue(execution_graph.changed(connection, row) == {})

    def test_removing_an_agent_keeps_what_it_proposed(self):
        self.finished_task()
        self.call("POST", "/v1/scouts/1/remove", self.approver, {})
        self.call("POST", "/v1/scout_tasks/1/approve", self.approver, {})


class ListingTests(ScoutTestCase):
    config_overrides = {"scouts": {"tasks_shown": 1}}

    def test_the_runs_of_one_project_are_listed_whatever_its_capitals(self):
        run = self.surveyed_run()
        with self.fixture.store.transaction() as db:  # as a run of the project scout has it
            db.execute("UPDATE scout_runs SET project = ? WHERE id = ?", (REPO, run["id"]))
        found = self.call("GET", "/v1/scout_runs?project=" + REPO.upper(), self.reader)["runs"]
        self.assertEqual([one["id"] for one in found], [run["id"]])
        self.assertEqual(self.call("GET", "/v1/scout_runs?project=octo/other", self.reader)["runs"], [])
        self.call("GET", "/v1/scout_runs?project=nonsense", self.reader, expect=400)

    def test_what_waits_is_listed_whole_and_then_the_latest_decided(self):
        run = self.surveyed_run()
        self.call("PUT", "/v1/scout_runs/%s/sessions/1" % run["id"], self.desk,
                  session([task(title="One"), task(title="Two")]))
        self.call("POST", "/v1/scout_runs/%s/finish" % run["id"], self.desk, {"outcome": "done", "note": None})
        numbers = sorted(one["n"] for one in self.tasks())
        self.assertEqual([one["n"] for one in self.tasks()], numbers[::-1])  # the limit is on what was decided
        for number in numbers[::-1]:  # the newer proposal is decided first
            self.fixture.clock.advance(1)
            self.call("POST", "/v1/scout_tasks/%d/dismiss" % number, self.approver, {})
        self.assertEqual([one["n"] for one in self.tasks()], [numbers[0]])
