"""The triager role: it may record decisions and release a job it decided to
run, within a daily cap, and nothing else that writes."""
from __future__ import annotations

import unittest

from queue_service.keys import SERVICE_CALLER, Caller
from tests.queue_service.support import ServiceFixture
from tests.queue_service.test_api import ServerTestCase

KEY = "ab" * 32


def decision(**fields) -> dict:
    body = {"decision": "run", "key": KEY, "reason": "A small fix the owner asked for.", "confidence": 0.95,
            "size": "small", "outside_effects": False, "model": "claude-opus-5-5"}
    body.update(fields)
    return body


class TriagerTestCase(ServerTestCase):
    config_overrides = {"triage_release_daily_max": 2}
    # Most tests are about what a triager may do once the owner has let it act.
    start_in_act = True

    def setUp(self):
        super().setUp()
        self.triager = self.fixture.keys.create("buildbox-triage", "triager")
        self.other_triager = self.fixture.keys.create("other-triage", "triager")
        if self.start_in_act:
            self.assertEqual(self.set_mode("act")[0], 200)

    def set_mode(self, mode, token=None):
        return self.request("POST", "/v1/triage/mode", token or self.approver, {"mode": mode})

    def decide(self, job_id, token=None, **fields):
        return self.request("POST", "/v1/triage_reports", token or self.triager, decision(job_id=job_id, **fields))

    def release(self, job_id, token=None):
        return self.request("POST", "/v1/jobs/{}/release".format(job_id), token or self.triager, {})

    def triage_events(self):
        return [e for e in self.fixture.events() if e["kind"] == "triage.decided"]


class TriagerRoleTests(TriagerTestCase):
    def test_triager_cannot_add_accept_merge_send_back_reject_requeue_or_cancel(self):
        job = self.add_job()
        self.assertRefused("POST", "/v1/jobs", self.triager, "buildbox-triage",
                           body={"title": "t", "prompt": "p", "repo": "octo/x"})
        for action in ("accept", "withdraw", "merge", "send_back", "reject", "requeue", "cancel"):
            with self.subTest(action=action):
                self.assertRefused("POST", "/v1/jobs/{}/{}".format(job["id"], action), self.triager, "buildbox-triage")

    def test_triager_can_read(self):
        self.assertEqual(self.request("GET", "/v1/jobs", self.triager)[0], 200)
        self.assertEqual(self.request("GET", "/v1/whoami", self.triager)[1]["role"], "triager")

    def test_only_a_triager_records_a_decision(self):
        job = self.add_job()
        for token, actor in [(self.sender, "cli-sender"), (self.approver, "ui-approver"), (self.buildbox, "worker-buildbox")]:
            with self.subTest(actor=actor):
                self.assertRefused("POST", "/v1/triage_reports", token, actor, body=decision(job_id=job["id"]))


class DecisionRecordTests(TriagerTestCase):
    def test_a_decision_on_a_job_is_traced_on_the_job_with_its_task_ref(self):
        job = self.add_job(task_ref="tracker:ITEM-4")
        self.assertEqual(self.decide(job["id"], decision="ask", reason="A redesign; the owner should pick."),
                         (200, {"recorded": True}))
        event = self.triage_events()[-1]
        self.assertEqual(event["job_id"], job["id"])
        self.assertEqual(event["actor"], "buildbox-triage")
        self.assertEqual(event["actor_role"], "triager")
        self.assertEqual(event["detail"]["decision"], "ask")
        self.assertEqual(event["detail"]["task_ref"], "tracker:ITEM-4")
        self.assertEqual(event["detail"]["key"], KEY)
        self.assertIn("A redesign; the owner should pick.", event["summary"])
        self.assertEqual(self.fixture.jobs.get_job(job["id"])["status"], "held")

    def test_work_category_is_recorded_on_a_suggestion_without_granting_approval(self):
        fields = dict(decision="would_run", task_ref="tracker:ITEM-9")
        status, _ = self.decide(None, work_category="Data analysis", **fields)
        self.assertEqual(status, 200)
        detail = self.triage_events()[-1]["detail"]
        self.assertEqual(detail["work_category"], "Data analysis")
        for bad in ("x" * 41, "Bad\nlabel", 42):
            self.assertEqual(self.decide(None, work_category=bad, **fields)[0], 400)

    def test_recommendation_is_distinct_from_permission_to_run(self):
        job = self.add_job(task_ref="tracker:ITEM-4")
        for value in ("run", "ask", "unavailable"):
            self.assertEqual(self.decide(job["id"], decision="ask", recommendation=value)[0], 200)
            self.assertEqual(self.triage_events()[-1]["detail"]["recommendation"], value)
        self.assertEqual(self.decide(job["id"], recommendation="maybe")[0], 400)
        self.assertEqual(self.fixture.jobs.get_job(job["id"])["status"], "held")

    def test_a_decision_on_a_task_without_a_job_is_traced_without_one(self):
        status, data = self.request("POST", "/v1/triage_reports", self.triager,
                                    decision(decision="ask", task_ref="tracker:ITEM-9"))
        self.assertEqual(status, 200, data)
        event = self.triage_events()[-1]
        self.assertIsNone(event["job_id"])
        self.assertEqual(event["detail"]["task_ref"], "tracker:ITEM-9")

    def test_a_decision_needs_a_job_or_a_task_ref(self):
        status, data = self.request("POST", "/v1/triage_reports", self.triager, decision())
        self.assertEqual(status, 400, data)

    def test_a_decision_on_an_unknown_job_is_404(self):
        self.assertEqual(self.decide("jb_000000000000")[0], 404)

    def test_bad_fields_are_400(self):
        job = self.add_job()
        bad = [
            {"decision": "merge"}, {"key": "nothex"}, {"confidence": 1.5}, {"confidence": "high"},
            {"size": "huge"}, {"outside_effects": "no"}, {"reason": ""}, {"reason": "two\nlines"},
            {"model": ""},
        ]
        for fields in bad:
            with self.subTest(fields=fields):
                self.assertEqual(self.decide(job["id"], **fields)[0], 400)
        self.assertEqual(self.triage_events(), [])


class TriagerReleaseTests(TriagerTestCase):
    def test_triager_releases_a_job_it_decided_to_run(self):
        job = self.add_job()
        self.assertEqual(self.decide(job["id"])[0], 200)
        status, data = self.release(job["id"])
        self.assertEqual(status, 200, data)
        self.assertEqual(data["job"]["status"], "queued")
        released = [e for e in self.fixture.events(job["id"]) if e["kind"] == "job.released"][-1]
        self.assertEqual(released["actor"], "buildbox-triage")
        self.assertEqual(released["actor_role"], "triager")

    def test_triager_cannot_release_without_a_run_decision(self):
        job = self.add_job()
        status, data = self.release(job["id"])
        self.assertEqual((status, data["error"]["code"]), (409, "no_triage_decision"))
        for kind in ("ask", "would_run", "capped"):
            with self.subTest(decision=kind):
                self.assertEqual(self.decide(job["id"], decision=kind)[0], 200)
                self.assertEqual(self.release(job["id"])[1]["error"]["code"], "no_triage_decision")
        self.assertEqual(self.fixture.jobs.get_job(job["id"])["status"], "held")

    def test_another_triagers_decision_does_not_count(self):
        job = self.add_job()
        self.assertEqual(self.decide(job["id"], token=self.other_triager)[0], 200)
        self.assertEqual(self.release(job["id"])[1]["error"]["code"], "no_triage_decision")

    def test_a_decision_on_an_earlier_attempt_does_not_count(self):
        job = self.add_job()
        self.assertEqual(self.decide(job["id"])[0], 200)
        # Cancelled while held and requeued goes back to held as attempt 2.
        self.assertEqual(self.request("POST", "/v1/jobs/{}/cancel".format(job["id"]), self.approver, {})[0], 200)
        status, data = self.request("POST", "/v1/jobs/{}/requeue".format(job["id"]), self.approver, {})
        self.assertEqual((status, data["job"]["status"], data["job"]["attempt"]), (200, "held", 2))
        self.assertEqual(self.release(job["id"])[1]["error"]["code"], "no_triage_decision")

    def test_triage_releases_stop_at_the_daily_cap(self):
        jobs = [self.add_job() for _ in range(3)]
        for job in jobs:
            self.assertEqual(self.decide(job["id"])[0], 200)
        self.assertEqual(self.release(jobs[0]["id"])[0], 200)
        self.assertEqual(self.release(jobs[1]["id"])[0], 200)
        status, data = self.release(jobs[2]["id"])
        self.assertEqual((status, data["error"]["code"]), (409, "triage_cap_reached"))
        self.assertEqual(self.fixture.jobs.get_job(jobs[2]["id"])["status"], "held")
        # The owner's own releases are not capped and do not count.
        self.assertEqual(self.request("POST", "/v1/jobs/{}/release".format(jobs[2]["id"]), self.approver, {})[0], 200)

    def test_the_cap_counts_the_last_24_hours(self):
        jobs = [self.add_job() for _ in range(3)]
        for job in jobs:
            self.decide(job["id"])
        self.release(jobs[0]["id"])
        self.release(jobs[1]["id"])
        self.fixture.clock.advance(24 * 3600 + 1)
        self.assertEqual(self.release(jobs[2]["id"])[0], 200)

    def test_approver_release_is_unchanged(self):
        job = self.add_job()
        self.assertEqual(self.request("POST", "/v1/jobs/{}/release".format(job["id"]), self.approver, {})[0], 200)


class TriageModeTests(TriagerTestCase):
    start_in_act = False

    def test_triage_starts_off(self):
        status, data = self.request("GET", "/v1/triage/mode", self.triager)
        self.assertEqual(status, 200)
        self.assertEqual(data, {"mode": "off", "set_by": None, "set_at": None, "release_daily_max": 2,
                                "misses": {"window": 10, "allowed": 3, "settled": 0, "not_worth": 0, "paused": False}})

    def test_who_reads_everything_and_triage_read_the_mode(self):
        for token in (self.sender, self.reader, self.triager, self.approver):
            self.assertEqual(self.request("GET", "/v1/triage/mode", token)[1]["mode"], "off")

    def test_the_approver_sets_act_mode_and_it_is_traced(self):
        self.fixture.clock.advance(10)
        status, data = self.set_mode("act")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["mode"], "act")
        self.assertEqual(data["set_by"], "ui-approver")
        self.assertEqual(data["set_at"], self.fixture.clock.now)
        event = [e for e in self.fixture.events() if e["kind"] == "triage.mode_set"][-1]
        self.assertEqual(event["actor"], "ui-approver")
        self.assertIsNone(event["job_id"])
        self.assertEqual(event["detail"], {"mode": "act", "previous": "off"})
        self.assertEqual(self.request("GET", "/v1/triage/mode", self.triager)[1]["mode"], "act")

    def test_setting_the_mode_it_already_has_is_409(self):
        status, data = self.set_mode("off")
        self.assertEqual((status, data["error"]["code"]), (409, "triage_mode_unchanged"))
        self.assertEqual([e for e in self.fixture.events() if e["kind"] == "triage.mode_set"], [])

    def test_setting_act_again_is_recorded_because_it_restarts_the_count(self):
        self.set_mode("act")
        self.fixture.clock.advance(10)
        status, data = self.set_mode("act")
        self.assertEqual((status, data["set_at"]), (200, self.fixture.clock.now))
        self.assertEqual([e["detail"] for e in self.fixture.events() if e["kind"] == "triage.mode_set"],
                         [{"mode": "act", "previous": "off"}, {"mode": "act", "previous": "act"}])

    def test_the_approver_can_set_every_mode_again(self):
        for mode in ("act", "shadow", "off", "shadow"):
            self.assertEqual(self.set_mode(mode)[1]["mode"], mode)

    def test_only_the_approver_sets_the_mode(self):
        for token, actor in [(self.sender, "cli-sender"), (self.triager, "buildbox-triage"), (self.buildbox, "worker-buildbox"), (self.reader, "dash-reader")]:
            with self.subTest(actor=actor):
                self.assertRefused("POST", "/v1/triage/mode", token, actor, body={"mode": "act"})
        self.assertEqual(self.request("GET", "/v1/triage/mode", self.approver)[1]["mode"], "off")

    def test_an_unknown_mode_is_400(self):
        for body in ({"mode": "auto"}, {}, {"mode": True}):
            with self.subTest(body=body):
                self.assertEqual(self.request("POST", "/v1/triage/mode", self.approver, body)[0], 400)

    def test_off_or_in_shadow_mode_a_triager_cannot_release_even_a_run_decision(self):
        job = self.add_job()
        self.assertEqual(self.decide(job["id"])[0], 200)
        status, data = self.release(job["id"])
        self.assertEqual((status, data["error"]["code"]), (409, "triage_off"))
        self.set_mode("shadow")
        status, data = self.release(job["id"])
        self.assertEqual((status, data["error"]["code"]), (409, "triage_in_shadow"))
        self.set_mode("act")
        self.assertEqual(self.release(job["id"])[0], 200)

    def test_back_in_shadow_releases_stop_again(self):
        job = self.add_job()
        self.decide(job["id"])
        self.set_mode("act")
        self.set_mode("shadow")
        self.assertEqual(self.release(job["id"])[1]["error"]["code"], "triage_in_shadow")


class TriageMissTests(TriagerTestCase):
    """The service measures what triage started and pauses it past the bar."""
    config_overrides = {"triage_release_daily_max": 100, "triage_miss": {"window": 4, "allowed": 1}}

    def misses(self):
        return self.request("GET", "/v1/triage/mode", self.triager)[1]["misses"]

    def counted(self):
        found = self.misses()
        return found["settled"], found["not_worth"], found["paused"]

    def post(self, job_id, action, token=None, body=None):
        status, data = self.request("POST", "/v1/jobs/{}/{}".format(job_id, action), token or self.approver, body or {})
        self.assertEqual(status, 200, data)
        return data["job"]

    def started(self, by=None):
        job = self.add_job()
        if by is None:
            self.decide(job["id"])
        self.assertEqual(self.release(job["id"], by)[0], 200)
        return job["id"]

    def cancelled(self, by=None):
        job_id = self.started(by)
        self.post(job_id, "cancel")
        return job_id

    def merged(self):
        job_id = self.started()
        self.settle(job_id, "job.accepted", how_words="a branch in your repo")
        return job_id

    def settle(self, job_id, kind, **detail):
        """The event the service writes when a run ends that way, without playing a whole run."""
        jobs = self.fixture.jobs
        with jobs.store.transaction() as connection:
            jobs._record(connection, SERVICE_CALLER, kind, jobs._load(connection, job_id), self.fixture.clock.now,
                         detail=detail, fields={"note": "-"})

    def test_the_mode_says_how_what_triage_started_turned_out(self):
        self.assertEqual(self.misses(), {"window": 4, "allowed": 1, "settled": 0, "not_worth": 0, "paused": False})
        self.merged()
        self.cancelled()
        self.assertEqual(self.misses(), {"window": 4, "allowed": 1, "settled": 2, "not_worth": 1, "paused": False})

    def test_one_miss_over_the_allowance_refuses_a_triagers_release_and_not_the_owners(self):
        self.cancelled()
        self.cancelled()
        self.assertTrue(self.misses()["paused"])
        job = self.add_job()
        self.decide(job["id"])
        status, data = self.release(job["id"])
        self.assertEqual((status, data["error"]["code"]), (409, "triage_paused"))
        self.assertEqual(self.release(job["id"], self.approver)[0], 200)

    def test_rejected_and_failed_count_and_a_failed_feedback_round_does_not(self):
        self.settle(self.started(), "job.rejected")
        self.assertEqual(self.counted(), (1, 1, False))
        self.settle(self.started(), "run.failed", kept_in_review=True)
        self.assertEqual(self.counted(), (1, 1, False))
        self.settle(self.started(), "run.failed", kept_in_review=False)
        self.assertEqual(self.counted(), (2, 2, True))

    def test_only_the_last_window_of_settled_jobs_counts(self):
        self.cancelled()
        for _ in range(4):
            self.merged()
        self.cancelled()
        self.assertEqual(self.counted(), (4, 1, False))

    def test_the_owners_own_releases_never_count(self):
        for _ in range(3):
            self.cancelled(by=self.approver)
        self.assertEqual(self.counted(), (0, 0, False))

    def test_a_failure_later_cancelled_is_one_miss(self):
        job_id = self.started()
        self.settle(job_id, "run.failed", kept_in_review=False)
        self.post(job_id, "cancel")
        self.assertEqual(self.counted(), (1, 1, False))

    def test_the_owners_rerun_neither_counts_nor_clears_the_miss(self):
        job_id = self.cancelled()
        self.post(job_id, "requeue")
        self.settle(job_id, "job.accepted", how_words="a branch in your repo")
        self.assertEqual(self.counted(), (1, 1, False))

    def test_a_job_held_again_and_released_by_the_owner_is_his(self):
        job_id = self.started()
        jobs = self.fixture.jobs
        with jobs.store.transaction() as connection:
            jobs._update(connection, job_id, self.fixture.clock.now, status="held")
        self.assertEqual(self.release(job_id, self.approver)[0], 200)
        self.post(job_id, "cancel")
        self.assertEqual(self.counted(), (0, 0, False))

    def test_only_an_approver_setting_act_restarts_the_count(self):
        self.cancelled()
        self.cancelled()
        self.set_mode("shadow")
        self.assertEqual(self.counted(), (2, 2, True))
        self.assertRefused("POST", "/v1/triage/mode", self.triager, "buildbox-triage", body={"mode": "act"})
        self.assertEqual(self.set_mode("act")[1]["misses"]["paused"], False)
        self.assertEqual(self.counted(), (0, 0, False))
        self.cancelled()
        self.cancelled()
        self.assertTrue(self.misses()["paused"])
        self.assertEqual(self.set_mode("act")[1]["misses"]["settled"], 0)
        self.cancelled()
        self.assertEqual(self.counted(), (1, 1, False))



class NoLimitTests(unittest.TestCase):
    def test_with_no_limit_set_nothing_is_capped_and_the_mode_says_so(self):
        fx = ServiceFixture({"triage_release_daily_max": None})
        self.addCleanup(fx.cleanup)
        self.assertIsNone(fx.jobs.set_triage_mode(fx.approver, {"mode": "act"})["release_daily_max"])
        triager = Caller("triage", "triager", None)
        fx.heartbeat()
        for number in range(7):
            job = fx.add_job()
            fx.jobs.triage_report(triager, {"job_id": job["id"], "decision": "run", "key": "%064d" % number,
                                            "reason": "Small.", "confidence": 0.99, "size": "small",
                                            "outside_effects": False, "model": "m"})
            self.assertEqual(fx.jobs.release(triager, job["id"])["status"], "queued")


if __name__ == "__main__":
    import unittest
    unittest.main()

class TriageAndResearchTests(TriagerTestCase):
    def test_a_triager_cannot_release_a_research_job_even_after_deciding_run(self):
        status, data = self.request("POST", "/v1/jobs", self.sender, {
            "title": "Research", "prompt": "Plan it", "repo": "octo/repo", "kind": "research",
            "ticket_refs": ["tracker:ITEM-1"]})
        self.assertEqual(status, 201, data)
        job_id = data["job"]["id"]
        self.request("POST", "/v1/triage_reports", self.triager, decision(job_id=job_id))
        status, data = self.request("POST", "/v1/jobs/{}/release".format(job_id), self.triager, {})
        self.assertEqual((status, data["error"]["code"]), (409, "wrong_kind"))
        self.assertEqual(self.request("GET", "/v1/jobs/{}".format(job_id), self.reader)[1]["job"]["status"], "held")
