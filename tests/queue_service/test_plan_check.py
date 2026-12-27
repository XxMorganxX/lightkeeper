"""The plan check (SPEC, Research, plans and checks): when every run of an approved plan is settled the
service queues one check job, validates its answer against the plan's own success criteria,
derives the verdict itself, and sends failing runs back once per plan."""
from __future__ import annotations

import sqlite3

from tests.queue_service.support import BASE_SHA, REPO, SESSION_A, SESSION_B, result_of
from tests.queue_service.test_research import ResearchTestCase, T1, T2, T3, block, report

SHA_A, SHA_B, SHA_C = "a" * 40, "b" * 40, "c" * 40
SESSION_C = "323e4567-e89b-12d3-a456-426614174000"
SESSION_D = "423e4567-e89b-12d3-a456-426614174000"
ALL_KINDS = {"kinds": ["code", "research", "check"]}


def plan() -> dict:
    """Two blocks; the first has two success criteria."""
    return report(blocks=[
        block(tickets=(T1, T2), done_when=["The importer's tests pass.", "Empty rows are skipped."]),
        block(title="Name the columns", tickets=(T3,), done_when=["Every column has a header."]),
    ])


def answer(first=("met", "met"), second=("met",), **fields) -> dict:
    def criteria(results):
        return [{"criterion": number, "result": result, "evidence": "Ran the tests: {}.".format(result)}
                for number, result in enumerate(results, start=1)]
    body = {"summary": "Ran each run's tests and read both diffs.",
            "runs": [{"block": 1, "criteria": criteria(first), "alerts": []},
                     {"block": 2, "criteria": criteria(second), "alerts": []}],
            "conflicts": [], "merge_conflicts": []}
    body.update(fields)
    return body


class PlanCheckTestCase(ResearchTestCase):
    def approved_plan(self):
        job = self.running_research()
        self.assertEqual(self.put_report(job["id"], plan())[0], 200)
        self.assertEqual(self.request("POST", "/v1/jobs/{}/report".format(job["id"]), self.buildbox,
                                      {"outcome": "research"})[0], 200)
        sha = self.request("GET", "/v1/jobs/{}/research_report".format(job["id"]), self.reader)[1]["sha256"]
        status, data = self.request("POST", "/v1/jobs/{}/approve_plan".format(job["id"]), self.approver,
                                    {"sha256": sha})
        self.assertEqual(status, 200, data)
        return job["id"], data["jobs"]

    def run_to_review(self, job, sha, session):
        claimed = self.request("POST", "/v1/claims", self.buildbox, ALL_KINDS)[1]
        self.assertEqual(claimed["job"]["id"], job["id"])
        self.assertEqual(self.start(self.buildbox, claimed["job"], session)[0], 200)
        return self.hand_in(job, sha)

    def hand_in(self, job, sha):
        path = "/v1/jobs/{}".format(job["id"])
        status, data = self.request("PUT", path + "/result", self.buildbox, result_of(self.job(job["id"]), sha))
        self.assertEqual(status, 200, data)
        status, data = self.request("POST", path + "/report", self.buildbox, {"outcome": "ready", "head_sha": sha})
        self.assertEqual(status, 200, data)
        return data["job"]

    def checks_of(self, research_id):
        jobs = self.request("GET", "/v1/jobs", self.reader)[1]["jobs"]
        # The list is newest first; the tests want the order the checks were made in.
        return [job for job in reversed(jobs) if job["kind"] == "check" and job["parent_job"] == research_id]

    def both_in_review(self):
        research_id, (first, second) = self.approved_plan()
        self.run_to_review(first, SHA_A, SESSION_A)
        self.run_to_review(second, SHA_B, SESSION_B)
        return research_id, first, second

    def running_check(self, research_id, session=SESSION_C):
        check = self.checks_of(research_id)[-1]
        claimed = self.request("POST", "/v1/claims", self.buildbox, ALL_KINDS)[1]
        self.assertEqual(claimed["job"]["id"], check["id"])
        self.assertEqual(self.start(self.buildbox, claimed["job"], session)[0], 200)
        return check

    def finish_check(self, check, body):
        status, data = self.request("PUT", "/v1/jobs/{}/check_report".format(check["id"]), self.buildbox, body)
        self.assertEqual(status, 200, data)
        status, reported = self.request("POST", "/v1/jobs/{}/report".format(check["id"]), self.buildbox,
                                        {"outcome": "check"})
        self.assertEqual(status, 200, reported)
        return data["stored"], reported["job"]

    def job(self, job_id):
        return self.request("GET", "/v1/jobs/{}".format(job_id), self.reader)[1]["job"]


class QueueingTests(PlanCheckTestCase):
    def test_a_check_is_queued_only_when_every_run_of_the_plan_is_settled(self):
        research_id, (first, second) = self.approved_plan()
        self.run_to_review(first, SHA_A, SESSION_A)
        self.assertEqual(self.checks_of(research_id), [])
        self.run_to_review(second, SHA_B, SESSION_B)
        (check,) = self.checks_of(research_id)
        self.assertEqual((check["status"], check["source"], check["repo"], check["block"]),
                         ("queued", "service", REPO, None))
        self.assertEqual([(t["block"], t["job"], t["head_sha"]) for t in check["targets"]],
                         [(1, first["id"], SHA_A), (2, second["id"], SHA_B)])
        event = [e for e in self.fixture.events(research_id) if e["kind"] == "plan.check_queued"][0]
        self.assertEqual((event["actor"], event["detail"]["check_job"]), ("service", check["id"]))

    def test_the_order_gives_each_run_its_commit_and_the_plans_own_criteria(self):
        research_id, first, second = self.both_in_review()
        check = self.checks_of(research_id)[0]
        status, order = self.request("GET", "/v1/jobs/{}/check_order".format(check["id"]), self.reader)
        self.assertEqual(status, 200, order)
        self.assertEqual(order["targets"][0]["done_when"], ["The importer's tests pass.", "Empty rows are skipped."])
        self.assertEqual((order["targets"][1]["head_sha"], order["targets"][1]["title"]), (SHA_B, "Name the columns"))
        self.assertEqual(order["targets"][0]["leaves_alone"], "The exporter.")
        stored = self.request("GET", "/v1/jobs/{}/research_report".format(research_id), self.reader)[1]
        self.assertEqual(order["report_sha256"], stored["sha256"])
        self.assertEqual(self.request("GET", "/v1/jobs/{}/check_order".format(first["id"]), self.reader)[0], 409)

    def test_no_key_can_add_a_check_job(self):
        for token in (self.sender, self.researcher):
            status, data = self.request("POST", "/v1/jobs", token,
                                        {"title": "Check", "prompt": "Check it.", "repo": REPO, "kind": "check"})
            self.assertIn(status, (400, 403), data)

    def test_a_worker_that_does_not_say_it_runs_checks_is_never_given_one(self):
        research_id, _, _ = self.both_in_review()
        self.assertIsNone(self.request("POST", "/v1/claims", self.buildbox, {"kinds": ["code", "research"]})[1]["job"])
        self.assertEqual(self.request("POST", "/v1/claims", self.buildbox, ALL_KINDS)[1]["job"]["id"],
                         self.checks_of(research_id)[0]["id"])

    def test_a_run_that_ended_is_not_a_target_and_does_not_hold_the_check_up(self):
        research_id, (first, second) = self.approved_plan()
        self.run_to_review(first, SHA_A, SESSION_A)
        self.assertEqual(self.request("POST", "/v1/jobs/{}/cancel".format(second["id"]), self.approver, {})[0], 200)
        (check,) = self.checks_of(research_id)
        self.assertEqual([t["block"] for t in check["targets"]], [1])

    def test_a_plan_with_nothing_in_review_is_not_checked(self):
        research_id, (first, second) = self.approved_plan()
        for job in (first, second):
            self.assertEqual(self.request("POST", "/v1/jobs/{}/cancel".format(job["id"]), self.approver, {})[0], 200)
        self.assertEqual(self.checks_of(research_id), [])

    def test_a_coding_job_outside_a_plan_is_never_checked(self):
        status, data = self.request("POST", "/v1/jobs", self.sender,
                                    {"title": "Fix", "prompt": "Fix it.", "repo": REPO})
        self.request("POST", "/v1/jobs/{}/release".format(data["job"]["id"]), self.approver, {})
        self.heartbeat(self.buildbox)
        self.run_to_review(data["job"], SHA_A, SESSION_A)
        self.assertEqual([job for job in self.request("GET", "/v1/jobs", self.reader)[1]["jobs"]
                          if job["kind"] == "check"], [])


    def test_the_runs_of_a_plan_stay_on_the_machine_that_took_the_first(self):
        _, (first, second) = self.approved_plan()
        self.request("POST", "/v1/claims", self.buildbox, ALL_KINDS)
        self.assertEqual(self.job(second["id"])["pin_machine"], "buildbox")
        self.fixture.jobs.cancel(self.fixture.approver, second["id"], {})
        self.assertEqual(self.fixture.jobs.requeue(self.fixture.approver, second["id"])["pin_machine"], "buildbox")

    def test_a_run_of_a_plan_whose_machine_is_gone_may_go_elsewhere(self):
        _, (first, second) = self.approved_plan()
        self.request("POST", "/v1/claims", self.buildbox, ALL_KINDS)
        self.fixture.jobs.cancel(self.fixture.approver, second["id"], {})
        self.fixture.clock.advance(3600)
        self.assertIsNone(self.fixture.jobs.requeue(self.fixture.approver, second["id"])["pin_machine"])

    def test_the_check_goes_where_the_results_are(self):
        research_id, _, _ = self.both_in_review()
        (check,) = self.checks_of(research_id)
        self.assertEqual(check["pin_machine"], "buildbox")
        self.assertEqual([(t["machine"], t["local"], t["base_sha"]) for t in check["targets"]], [("buildbox", True, BASE_SHA)] * 2)

    def test_results_on_two_machines_are_not_checked_and_the_trace_says_so_once(self):
        research_id, (first, second) = self.approved_plan()
        self.run_to_review(first, SHA_A, SESSION_A)
        with self.fixture.store.transaction() as db:
            db.execute("UPDATE jobs SET machine = 'desk' WHERE id = ?", (first["id"],))
        self.run_to_review(second, SHA_B, SESSION_B)
        self.assertEqual(self.checks_of(research_id), [])
        skipped = [e for e in self.fixture.events(research_id) if e["kind"] == "plan.check_skipped"]
        self.assertEqual([e["detail"]["machines"] for e in skipped], [["buildbox", "desk"]])


class ReportTests(PlanCheckTestCase):
    def test_a_finished_check_leaves_a_completed_outcome(self):
        research_id, _, _ = self.both_in_review()
        check = self.running_check(research_id)
        self.finish_check(check, answer())
        [outcome] = self.request("GET", "/v1/run_outcomes?job=" + check["id"], self.reader)[1]["outcomes"]
        self.assertEqual((outcome["status"], outcome["outcome"], outcome["job_status"], outcome["kind"]),
                         ("completed", "check", "checked", "check"))

    def test_a_check_that_meets_every_criterion_passes_and_sends_nothing_back(self):
        research_id, first, second = self.both_in_review()
        check = self.running_check(research_id)
        stored, job = self.finish_check(check, answer())
        self.assertEqual((stored["verdict"], job["status"]), ("pass", "checked"))
        self.assertEqual((self.job(first["id"])["status"], self.job(second["id"])["status"]),
                         ("in_review", "in_review"))
        read = self.request("GET", "/v1/jobs/{}/check_report".format(check["id"]), self.reader)[1]
        self.assertEqual((read["verdict"], read["report"]["summary"]), ("pass", answer()["summary"]))
        event = [e for e in self.fixture.events(check["id"]) if e["kind"] == "run.checked"][0]
        self.assertEqual((event["detail"]["verdict"], event["detail"]["sent_back"]), ("pass", []))

    def test_the_service_derives_the_verdict_and_takes_none_from_the_run(self):
        research_id, _, _ = self.both_in_review()
        check = self.running_check(research_id)
        path = "/v1/jobs/{}/check_report".format(check["id"])
        status, data = self.request("PUT", path, self.buildbox, answer(verdict="pass"))
        self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"))
        for body in (answer(first=("met", "unmet")),
                     answer(conflicts=[{"blocks": [1, 2], "what": "Both rename the same column."}]),
                     answer(merge_conflicts=[{"block": 2, "files": ["importer/read.py"]}])):
            self.assertEqual(self.fixture.jobs.check_report_checker.check(body, self.order(check))["verdict"], "fail")
        high = answer()
        high["runs"][0]["alerts"] = [{"level": "high", "what": "Changes the exporter, which the block leaves alone."}]
        self.assertEqual(self.fixture.jobs.check_report_checker.check(high, self.order(check))["verdict"], "fail")
        noted = answer(first=("met", "unverified"))
        noted["runs"][0]["alerts"] = [{"level": "note", "what": "A new helper file."}]
        self.assertEqual(self.fixture.jobs.check_report_checker.check(noted, self.order(check))["verdict"], "pass")

    def order(self, check):
        return self.request("GET", "/v1/jobs/{}/check_order".format(check["id"]), self.reader)[1]["targets"]

    def test_every_criterion_of_every_target_is_answered_exactly_once(self):
        research_id, _, _ = self.both_in_review()
        check = self.running_check(research_id)
        path = "/v1/jobs/{}/check_report".format(check["id"])
        skipped = answer(first=("met",))
        repeated = answer()
        repeated["runs"][0]["criteria"][1]["criterion"] = 1
        unknown = answer()
        unknown["runs"][1]["criteria"][0]["criterion"] = 4
        one_run = answer()
        one_run["runs"].pop()
        stranger = answer()
        stranger["runs"][1]["block"] = 7
        vague = answer()
        vague["runs"][0]["criteria"][0]["result"] = "probably"
        for body in (skipped, repeated, unknown, one_run, stranger, vague, answer(extra="x")):
            status, data = self.request("PUT", path, self.buildbox, body)
            self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"), body)

    def test_a_stored_check_report_is_kept_once_and_cannot_be_changed(self):
        research_id, _, _ = self.both_in_review()
        check = self.running_check(research_id)
        path = "/v1/jobs/{}/check_report".format(check["id"])
        self.assertEqual(self.request("PUT", path, self.buildbox, answer())[0], 200)
        self.assertEqual(self.request("PUT", path, self.buildbox, answer())[0], 200)
        status, data = self.request("PUT", path, self.buildbox, answer(summary="Another story."))
        self.assertEqual((status, data["error"]["code"]), (409, "report_conflict"))
        connection = sqlite3.connect(self.fixture.store.database_path)
        try:
            for statement in ("UPDATE check_reports SET verdict = 'pass'", "DELETE FROM check_reports"):
                with self.assertRaises(sqlite3.DatabaseError):
                    connection.execute(statement)
        finally:
            connection.close()

    def test_a_check_job_lands_nothing_and_other_jobs_take_no_check_report(self):
        research_id, first, _ = self.both_in_review()
        check = self.running_check(research_id)
        path = "/v1/jobs/{}/report".format(check["id"])
        status, data = self.request("POST", path, self.buildbox, {
            "outcome": "ready", "head_sha": SHA_C})
        self.assertEqual((status, data["error"]["code"]), (409, "wrong_kind"))
        status, data = self.request("POST", path, self.buildbox, {"outcome": "check"})
        self.assertEqual((status, data["error"]["code"]), (409, "no_check_report"))
        status, data = self.request("PUT", "/v1/jobs/{}/check_report".format(first["id"]), self.buildbox, answer())
        self.assertIn(status, (403, 409), data)
        self.assertEqual(self.request("PUT", "/v1/jobs/{}/check_report".format(check["id"]), self.desk,
                                      answer())[0], 403)
        for call in ("accept", "merge", "send_back"):
            status, _ = self.request("POST", "/v1/jobs/{}/{}".format(check["id"], call), self.approver,
                                     {"note": "x", "how": "branch", "head_sha": SHA_C})
            self.assertEqual(status, 409, call)


class SendBackTests(PlanCheckTestCase):
    def failed_first_check(self, body=None):
        research_id, first, second = self.both_in_review()
        check = self.running_check(research_id)
        stored, job = self.finish_check(check, body or answer(first=("met", "unmet")))
        self.assertEqual(stored["verdict"], "fail")
        return research_id, first, second, check

    def test_the_first_failed_check_sends_the_failing_run_back_with_the_findings(self):
        research_id, first, second, check = self.failed_first_check()
        sent = self.job(first["id"])
        self.assertEqual((sent["status"], sent["round"]), ("changes_requested", 1))
        for text in ("not from the owner", "Empty rows are skipped.", "Ran the tests: unmet.", check["id"]):
            self.assertIn(text, sent["feedback"])
        self.assertNotIn("The importer's tests pass.", sent["feedback"])
        self.assertEqual(self.job(second["id"])["status"], "in_review")
        event = [e for e in self.fixture.events(first["id"]) if e["kind"] == "job.sent_back"][0]
        self.assertEqual((event["actor"], event["actor_role"], event["detail"]["check_job"]),
                         ("service", "service", check["id"]))
        plan_event = [e for e in self.fixture.events(research_id) if e["kind"] == "plan.check_sent_back"][0]
        self.assertEqual([entry["job"] for entry in plan_event["detail"]["sent"]], [first["id"]])
        checked = [e for e in self.fixture.events(check["id"]) if e["kind"] == "run.checked"][0]
        self.assertEqual(checked["detail"]["sent_back"], [first["id"]])

    def test_the_plan_is_checked_again_when_the_run_returns_and_that_check_only_flags(self):
        research_id, first, second, _ = self.failed_first_check()
        self.assertEqual(len(self.checks_of(research_id)), 1)
        resumed = self.request("POST", "/v1/claims", self.buildbox, ALL_KINDS)[1]
        self.assertEqual((resumed["job"]["id"], resumed["resume"]), (first["id"], True))
        self.assertEqual(self.start(self.buildbox, resumed["job"], SESSION_A)[0], 200)
        self.hand_in(first, SHA_C)
        self.assertEqual(len(self.checks_of(research_id)), 2)
        second_check = self.running_check(research_id, SESSION_D)
        self.assertEqual(second_check["targets"][0]["head_sha"], SHA_C)
        stored, _ = self.finish_check(second_check, answer(first=("unmet", "unmet")))
        self.assertEqual(stored["verdict"], "fail")
        self.assertEqual((self.job(first["id"])["status"], self.job(first["id"])["round"]), ("in_review", 1))
        event = [e for e in self.fixture.events(second_check["id"]) if e["kind"] == "run.checked"][0]
        self.assertEqual((event["detail"]["sent_back"], event["detail"]["flag_only"]), ([], True))

    def test_a_run_the_owner_accepted_or_that_moved_on_is_flagged_and_not_sent_back(self):
        research_id, first, second = self.both_in_review()
        check = self.running_check(research_id)
        self.fixture.accept(first["id"])
        self.assertEqual(self.request("POST", "/v1/jobs/{}/send_back".format(second["id"]), self.approver,
                                      {"note": "Rename it."})[0], 200)
        self.finish_check(check, answer(first=("unmet", "met"), second=("unmet",)))
        self.assertEqual(self.job(first["id"])["status"], "delivering")
        self.assertEqual(self.job(second["id"])["feedback"], "Rename it.")
        event = [e for e in self.fixture.events(check["id"]) if e["kind"] == "run.checked"][0]
        self.assertEqual(sorted((entry["job"], entry["reason"]) for entry in event["detail"]["skipped"]),
                         sorted([(first["id"], "not_in_review"), (second["id"], "not_in_review")]))
        self.assertEqual([e for e in self.fixture.events(research_id) if e["kind"] == "plan.check_sent_back"], [])

    def test_a_conflict_sends_back_every_run_it_names(self):
        _, first, second, _ = self.failed_first_check(
            answer(conflicts=[{"blocks": [1, 2], "what": "Both rename the same column."}]))
        for job in (first, second):
            sent = self.job(job["id"])
            self.assertEqual(sent["status"], "changes_requested")
            self.assertIn("Both rename the same column.", sent["feedback"])

    def test_the_same_commits_are_not_checked_twice_and_checks_are_capped(self):
        research_id, first, second = self.both_in_review()
        check = self.running_check(research_id)
        self.finish_check(check, answer())
        # A failed feedback round leaves the pull request as it was: nothing new to check.
        self.assertEqual(self.request("POST", "/v1/jobs/{}/send_back".format(first["id"]), self.approver,
                                      {"note": "Again."})[0], 200)
        resumed = self.request("POST", "/v1/claims", self.buildbox, ALL_KINDS)[1]["job"]
        self.assertEqual(self.start(self.buildbox, resumed, SESSION_A)[0], 200)
        self.assertEqual(self.request("POST", "/v1/jobs/{}/report".format(first["id"]), self.buildbox,
                                      {"outcome": "failed", "note": "no new commit"})[0], 200)
        self.assertEqual(len(self.checks_of(research_id)), 1)


class CapTests(PlanCheckTestCase):
    config_overrides = dict(ResearchTestCase.config_overrides, plan_check_max=1)

    def test_a_plan_is_checked_at_most_plan_check_max_times(self):
        research_id, first, second = self.both_in_review()
        check = self.running_check(research_id)
        self.finish_check(check, answer(first=("met", "unmet")))
        resumed = self.request("POST", "/v1/claims", self.buildbox, ALL_KINDS)[1]["job"]
        self.assertEqual(self.start(self.buildbox, resumed, SESSION_A)[0], 200)
        self.hand_in(first, SHA_C)
        self.assertEqual(len(self.checks_of(research_id)), 1)
