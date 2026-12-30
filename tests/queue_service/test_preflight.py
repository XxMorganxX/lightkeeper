from queue_service.preflight import PROMPT_SHA256
from queue_service.errors import ServiceError
from tests.queue_service.test_research import ResearchTestCase, report
from tests.queue_service.test_run_outcomes import OutcomeTestCase

V1 = dict(graph_versions=[1, 2, 3], preflight_version=1)


def answer(offer, **changes):
    job = offer["job"]
    verdict = dict(id=job["id"], verdict="sound", problem_exists="yes", already_done=False, false_claims=[],
                   finishable_offline="yes", needs_forbidden="none", done_when_checkable="all", size_realistic=True,
                   counter_evidence=[], would_stop_agent=False, what_i_checked="main.py", note="reason")
    verdict.update(changes)
    result = dict(model="opus", prompt_digest=PROMPT_SHA256, capabilities="a"*64, checked_sha="1"*40, verdict=verdict,
                  verified_citations=verdict["counter_evidence"])
    return dict(V1, preflight_result=dict(token=offer["token"], job_id=job["id"], attempt=job["attempt"],
                                          round=job["round"], result=result))


class PreflightTests(OutcomeTestCase):
    config_overrides = dict(graph={"repos": ["*"]}, preflight_mode="enforce")

    def test_a_text_hold_cannot_be_released_implicitly(self):
        for prompt in ["Change .github/workflows/check.yml", "Deploy to production", "Rotate the API key",
                       "Run npm install", "pip install pytest", "Edit the CI workflow"]:
            job = self.f.add_job(prompt=prompt)
            self.assertEqual(job["status"], "held")
            digest = job["preflight"]["digest"]
            self.assertIsNone(self.jobs.claim(self.f.buildbox, V1)["job"])
            for opts in ({}, {"preflight_digest": "wrong"}):
                with self.assertRaises(ServiceError):
                    self.jobs.release(self.f.approver, job["id"], opts)
        released = self.jobs.release(self.f.approver, job["id"], {"preflight_digest": digest})
        self.assertEqual(released["status"], "queued")
        self.assertIn("preflight", self.jobs.claim(self.f.buildbox, V1))

    def test_a_check_that_could_not_be_done_is_done_again_and_only_then_held(self):
        job = self.f.add_released_job()

        def failed_check():
            reply = answer(self.jobs.claim(self.f.buildbox, V1)["preflight"])
            reply["preflight_result"]["result"].update(error="fetch timed out", checked_sha=None, retryable=True)
            self.assertIsNone(self.jobs.claim(self.f.buildbox, reply)["job"])
            return self.jobs.get_job(job["id"])
        for seconds in self.f.config["recovery"]["check_wait_seconds"]:
            waiting = failed_check()
            self.assertEqual((waiting["status"], waiting["preflight"]["retry_pending"]), ("queued", True))
            self.assertNotIn("preflight", self.jobs.claim(self.f.buildbox, V1))  # not at once
            self.assertEqual(self.jobs.attention()["items"], [])
            self.f.clock.advance(seconds + 1)
            self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [job["repo"]]})
        self.assertEqual(failed_check()["status"], "held")
        item, = self.jobs.attention()["items"]
        self.assertEqual((item["kind"], item["action"], item["why"]), ("check_failed", "recheck", "fetch timed out"))
        again = self.jobs.release(self.f.approver, job["id"], {"preflight_digest": item["digest"]})
        self.assertEqual(again["status"], "queued")
        self.assertIn("preflight", self.jobs.claim(self.f.buildbox, V1))

    def test_a_hold_names_every_matching_category(self):
        # Accepting one named request must never let another through unseen.
        job = self.f.add_job(title="Deploy to production", prompt="Then rotate the API key")
        self.assertIn("deployment", job["preflight"]["reason"])
        self.assertIn("secret or credential", job["preflight"]["reason"])
        job = self.jobs.release(self.f.approver, job["id"], {"preflight_digest": job["preflight"]["digest"]})
        self.assertEqual(job["status"], "queued")

    def test_no_keyword_veto_for_documenting_secrets_or_example_files(self):
        job = self.f.add_released_job(prompt="Document secrets in .env.example with fake placeholders")
        self.assertEqual(job["status"], "queued")
        self.assertIsNone(self.jobs.claim(self.f.buildbox, {"graph_versions": [2]})["job"])
        offer = self.jobs.claim(self.f.buildbox, V1)["preflight"]
        self.assertNotIn("job.claimed", self.f.event_kinds(job["id"]))
        self.assertEqual(self.jobs.get_job(job["id"])["status"], "queued")
        final = answer(offer)
        with self.assertRaises(ServiceError):
            self.jobs.claim(self.f.desk, final)
        final["preflight_result"]["result"]["prompt_digest"] = "0"*64
        with self.assertRaises(ServiceError):
            self.jobs.claim(self.f.buildbox, final)
        final["preflight_result"]["result"]["prompt_digest"] = PROMPT_SHA256
        leased = self.jobs.claim(self.f.buildbox, final)["job"]
        self.assertEqual(leased["status"], "claimed")
        self.assertEqual(leased["preflight"]["checked_sha"], "1"*40)
        self.assertEqual(leased["preflight"]["decision"], "sound")

    def test_compile_and_dispatch_require_current_evidence(self):
        job = self.f.add_job()
        offer = self.jobs.claim(self.f.buildbox, V1)["preflight"]
        self.assertIsNone(self.jobs.claim(self.f.buildbox, answer(offer))["job"])
        self.assertEqual(self.jobs.get_job(job["id"])["status"], "held")
        self.jobs.release(self.f.approver, job["id"])
        offer = self.jobs.claim(self.f.buildbox, V1)["preflight"]
        blocked = answer(offer, already_done=True, verdict="reject", counter_evidence=["main.py:21: already fixed"])
        blocked["preflight_result"]["result"]["checked_sha"] = "2"*40
        self.assertIsNone(self.jobs.claim(self.f.buildbox, blocked)["job"])
        finding = self.jobs.get_job(job["id"])["preflight"]
        self.assertEqual(finding["decision"], "already_done")
        self.assertIn("main.py:21", finding["reason"])
        self.assertNotIn("job.claimed", self.f.event_kinds(job["id"]))
        self.jobs.release(self.f.approver, job["id"], {"preflight_digest": finding["digest"]})
        fresh = self.jobs.claim(self.f.buildbox, V1)["preflight"]
        blocked["preflight_result"].update(token=fresh["token"])
        blocked["preflight_result"]["result"]["checked_sha"] = "3"*40
        self.assertIsNone(self.jobs.claim(self.f.buildbox, blocked)["job"])
        self.assertEqual(self.jobs.get_job(job["id"])["status"], "held")

    def test_uncited_rejection_is_uncertain_and_shadow_never_vetoes(self):
        self.f.config["preflight_mode"] = "shadow"
        self.f.add_released_job()
        offer = self.jobs.claim(self.f.buildbox, V1)["preflight"]
        result = self.jobs.claim(self.f.buildbox, answer(offer, verdict="reject", problem_exists="no"))["job"]
        self.assertEqual(result["preflight"]["decision"], "uncertain")
        self.assertFalse(result["preflight"]["held"])

    def test_uncertainty_reaches_the_graph_but_a_cited_blocker_holds(self):
        from queue_service.config import load_config
        self.assertEqual(load_config()["preflight_mode"], "enforce")
        job = self.f.add_released_job()
        reply = answer(self.jobs.claim(self.f.buildbox, V1)["preflight"], verdict="fixable", would_stop_agent=True,
                       counter_evidence=["main.py:1-3: validator caps the input at nine digits"])
        self.assertIsNone(self.jobs.claim(self.f.buildbox, reply)["job"])
        self.assertEqual(self.jobs.get_job(job["id"])["preflight"]["decision"], "blocked")
        second = self.f.add_released_job()
        uncertain = answer(self.jobs.claim(self.f.buildbox, V1)["preflight"], verdict="fixable", problem_exists="cannot_tell")
        leased = self.jobs.claim(self.f.buildbox, uncertain)["job"]
        self.assertEqual(leased["id"], second["id"])
        self.assertEqual(leased["preflight"]["decision"], "uncertain")
        self.assertTrue(leased["graph_version"])

    def test_offers_expire_and_cannot_survive_a_cancel(self):
        job = self.f.add_released_job()
        offer = self.jobs.claim(self.f.buildbox, V1)["preflight"]
        self.f.clock.advance(901)
        with self.assertRaises(ServiceError):
            self.jobs.claim(self.f.buildbox, answer(offer))
        next_offer = self.jobs.claim(self.f.buildbox, V1)["preflight"]
        self.jobs.cancel(self.f.approver, job["id"], {})
        with self.assertRaises(ServiceError):
            self.jobs.claim(self.f.buildbox, answer(next_offer))

    def test_review_requires_an_approver_and_a_retry_after_a_technical_failure(self):
        from queue_service.keys import Caller
        job = self.f.add_released_job()
        for _ in range(2):
            reply = answer(self.jobs.claim(self.f.buildbox, V1)["preflight"])
            reply["preflight_result"]["result"].update(error="fetch failed", checked_sha=None)
            self.assertIsNone(self.jobs.claim(self.f.buildbox, reply)["job"])
            review = self.jobs.get_job(job["id"])["preflight"]
            self.assertTrue(review["held"])
            ack = dict(preflight_digest=review["digest"])
            with self.assertRaises(ServiceError):
                self.jobs.release(Caller("triage", "triager", None), job["id"], ack)
            self.jobs.release(self.f.approver, job["id"], ack)
        history = self.jobs.preflight_history(job["id"])["records"]
        self.assertEqual([r["summary"]["decision"] for r in history],
                         ["uncertain", "acknowledged", "uncertain", "acknowledged"])
        self.assertNotIn("job.claimed", self.f.event_kinds(job["id"]))

    def test_unverified_citation_cannot_disprove_the_premise(self):
        job = self.f.add_released_job()
        reply = answer(self.jobs.claim(self.f.buildbox, V1)["preflight"], verdict="reject",
                       already_done=True, counter_evidence=["missing:1: already done"])
        reply["preflight_result"]["result"]["verified_citations"] = []
        self.jobs.claim(self.f.buildbox, reply)
        finding = self.jobs.get_job(job["id"])["preflight"]
        self.assertEqual(finding["decision"], "uncertain")
        self.assertFalse(finding["held"])

    def test_text_rule_screening_of_feedback_preserves_the_review_round(self):
        self.f.config["graph"]["repos"] = []
        self.f.config["preflight_mode"] = "off"
        job = self.f.add_released_job()
        self.f.run_to_review(self.f.buildbox, job["id"])
        job = self.jobs.send_back(self.f.approver, job["id"], {"note": "Run npm ci first"})
        self.assertEqual(job["status"], "held")
        job = self.jobs.release(self.f.approver, job["id"], dict(preflight_digest=job["preflight"]["digest"]))
        self.assertEqual(job["status"], "changes_requested")
        self.assertTrue(self.jobs.claim(self.f.buildbox)["resume"])

    def test_required_checks_use_the_same_rule_without_a_graph(self):
        self.f.config["graph"]["repos"] = []
        job = self.f.add_job(required_checks=["install pytest"])
        self.assertTrue(job["preflight"]["held"])



class PreflightPlanTests(ResearchTestCase):
    config_overrides = {"preflight_mode": "enforce"}

    def test_plan_approval_does_not_override_a_hold_and_history_is_private(self):
        parent = self.running_research()
        path = "/v1/jobs/" + parent["id"]
        proposal = report()
        proposal["blocks"][0]["work_order"] = "Change .github/workflows/check.yml"
        self.assertEqual(self.put_report(parent["id"], proposal)[0], 200)
        self.assertEqual(self.request("POST", path + "/report", self.buildbox, {"outcome": "research"})[0], 200)
        sha = self.request("GET", path + "/research_report", self.reader)[1]["sha256"]
        status, response = self.request("POST", path + "/approve_plan", self.approver, {"sha256": sha})
        self.assertEqual(status, 200, response)
        held, queued = response["jobs"]
        self.assertEqual(held["status"], "held")
        self.assertEqual(queued["status"], "queued")
        audit = "/v1/jobs/" + held["id"] + "/preflight"
        self.assertEqual(self.request("GET", audit, self.sender)[0], 403)
        data = self.request("GET", audit, self.approver)[1]
        self.assertEqual(data["records"][0]["summary"]["category"], "CI configuration")
        check = self.request("POST", "/v1/claims", self.buildbox, V1)[1]["preflight"]
        self.assertEqual(check["job"]["id"], queued["id"])
