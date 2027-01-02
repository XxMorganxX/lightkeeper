import base64
import hashlib
import json
import uuid

from queue_service import execution_graph, results
from queue_service.errors import ServiceError
from tests.queue_service.support import result_of
from tests.queue_service.test_run_outcomes import OutcomeTestCase, SESSION_A, REPO

BASE, HEAD = "1" * 40, "2" * 40


def as_version(fixture, job_id, version):
    with fixture.store.transaction() as db:
        db.execute("UPDATE jobs SET graph_version = ? WHERE id = ?", (version, job_id))


def as_version_1(fixture, job_id):
    as_version(fixture, job_id, 1)


class GraphCase(OutcomeTestCase):
    config_overrides = {"graph": {"repos": [REPO]}}
    version = 1
    cost = 0.1
    round, base = 0, BASE

    def start_graph(self, **fields):
        self.job = self.f.add_released_job(**fields)
        self.id = self.job["id"]
        if self.version < execution_graph.LATEST:  # a job made by an earlier version
            as_version_1(self.f, self.id) if self.version == 1 else as_version(self.f, self.id, self.version)
        self.assertIsNone(self.jobs.claim(self.f.buildbox)["job"])
        claimed = self.jobs.claim(self.f.buildbox, {"graph_versions": [self.version]})["job"]
        self.branch = claimed["branch"]
        self.jobs.start(self.f.buildbox, self.id, {"session_id": SESSION_A, "branch": self.branch})
        self.step = self.jobs.assignment(self.f.buildbox, self.id)

    def advance(self, output, head=None, observed=True):
        step = self.step
        sid = str(uuid.uuid4())
        raw = json.dumps({"structured_output": output}).encode()
        self.jobs.put_answer(self.f.buildbox, self.id, step["seq"],
                             dict(attempt=1, round=self.round, session_id=sid, offset=0, total=len(raw),
                                  data=base64.b64encode(raw).decode(), sha256=hashlib.sha256(raw).hexdigest()))
        self.body = dict(step, output=output, base_sha=self.base, head_sha=head, session_id=sid,
                         cost_usd=self.cost, duration_ms=200)
        if step["node"] == "verify" and observed:
            with self.f.store.transaction() as db:
                job = self.jobs._load(db, self.id)
                raw_log = json.dumps(dict(sessionId=sid, type="user", message=dict(content=[
                    dict(type="tool_result", tool_use_id="test", is_error=False)]))).encode()
                execution_graph.store_stream(db, job, step["seq"], 1, self.round, sid, raw_log, None, 4096)
                self.body["commands"] = [dict(tool_use_id="test", failed=False,
                                              transcript_sha256=hashlib.sha256(raw_log).hexdigest())]
        self.step = self.jobs.node_result(self.f.buildbox, self.id, self.body)
        return self.step["node"]

    def report(self, outcome, **fields):
        return self.jobs.report(self.f.buildbox, self.id, dict(outcome=outcome, attempt=1, round=self.round,
                                                               session_id=SESSION_A, **fields))

    def ready(self, head=HEAD):
        """The verified commit is handed in."""
        results.put(self.jobs, self.f.buildbox, self.id, result_of(self.jobs.get_job(self.id), head, base_sha=self.base))
        return self.report("ready", head_sha=head)

    def define(self):
        self.start_graph()
        self.assertEqual(self.advance(dict(verdict="confirmed", evidence="reproduced")), "challenge")
        self.assertEqual(self.advance(dict(verdict="confirmed", evidence="counterexample")), "define")
        return dict(problem="race", approach="lock", scope="imports", risks=["timeout"], ready=True,
                    evidence="test", criteria=[dict(id="A", ref=self.id, expected="atomic", method="test race")])


class LimitTests(GraphCase):
    """A run may cost 50 dollars and take one minute here."""
    config_overrides = {"graph": {"repos": [REPO], "max_cost_usd": 50, "max_seconds": 60}}
    ANSWER = dict(summary="done", explanation="All of it", status="done", tests=["passed"], actions=[], blockers=[])

    def to_the_last_check(self):
        self.assertEqual(self.advance(self.define()), "implement")
        self.assertEqual(self.advance(self.ANSWER, HEAD), "verify")

    def check(self, result="met"):
        return self.advance(dict(criteria=[dict(id="A", result=result, evidence="seen")], high_alert=False,
                                 summary="checked"), HEAD)

    def test_the_last_check_may_cross_the_cost_limit_and_the_result_is_kept(self):
        self.cost = 10.1
        self.to_the_last_check()
        self.assertEqual(self.check(), "deliver")
        self.assertEqual(self.ready()["status"], "in_review")

    def test_the_last_check_may_cross_the_time_limit_and_the_result_is_kept(self):
        self.to_the_last_check()
        self.f.clock.advance(40)
        self.jobs.renew(self.f.buildbox, self.id)
        self.f.clock.advance(40)
        self.assertEqual(self.check(), "deliver")

    def test_no_further_session_starts_over_the_limit(self):
        self.cost = 10.1
        self.to_the_last_check()
        self.assertEqual(self.check("unmet"), "partial")

    def test_done_with_a_blocker_is_partial(self):
        self.assertEqual(self.advance(self.define()), "implement")
        self.assertEqual(self.advance(dict(self.ANSWER, blockers=["No access to the data"]), HEAD), "partial")

    def test_a_refused_call_does_not_keep_a_failed_run_from_being_tried_again(self):
        self.start_graph()
        self.jobs.append_worker_events(self.f.buildbox, {"events": [dict(
            id="ev_" + "a" * 32, ts=self.f.clock(), job_id=self.id, kind="tool.denied", summary="no", detail={})]})
        failed = self.jobs.report(self.f.buildbox, self.id, dict(
            outcome="failed", attempt=1, round=0, session_id=SESSION_A, note="it took too long", run={"failure_mode": "timed_out"}))
        self.assertEqual((failed["status"], failed["attempt"]), ("queued", 2))


class GraphTests(GraphCase):
    def test_no_skip_and_bounded_investigation(self):
        self.start_graph()
        with self.assertRaises(ServiceError):
            self.ready()
        self.assertEqual(self.advance(dict(verdict="confirmed", evidence="file")), "challenge")
        self.assertEqual(self.jobs.node_result(self.f.buildbox, self.id, self.body), self.step)
        with self.assertRaises(ServiceError):
            self.jobs.node_result(self.f.buildbox, self.id, dict(self.body, node="implement"))
        for expected in ("reinvestigate", "challenge", "parked"):
            self.assertEqual(self.advance(dict(verdict="uncertain", evidence="missing fixture")), expected)
        self.assertEqual(self.report("parked")["status"], "parked")

    def test_unverified_and_repairs(self):
        order = self.define()
        self.assertEqual(self.advance(order), "implement")
        for i in range(3):
            self.assertEqual(self.advance(dict(status="done", explanation="fixed", tests=["unit"]), HEAD), "verify")
            verdict = dict(criteria=[dict(id="A", result="unmet", evidence="fails")],
                           high_alert=False, summary="found race")
            self.assertEqual(self.advance(verdict, HEAD), "implement" if i < 2 else "partial")
        self.assertEqual(self.report("partial")["status"], "partial")

    def test_no_empty_criteria(self):
        order = self.define()
        with self.assertRaises(ServiceError):
            self.advance(dict(order, criteria=[]))

    def test_passing_claim_without_observed_verification_stays_partial(self):
        self.advance(self.define())
        self.advance(dict(status="done", explanation="fix", tests=["claimed pass"]), HEAD)
        result = self.advance(dict(criteria=[dict(id="A", result="met", evidence="claims pass")],
                                   high_alert=False, summary="ok"), HEAD, observed=False)
        self.assertEqual(result, "partial")
        self.report("partial")
        self.assertIn("successful command", self.jobs.final_reports(self.id, 1, 0)["report"]["missing_evidence"][0])

    def test_challenge_cannot_silently_reverse_a_resolution(self):
        self.start_graph()
        self.advance(dict(verdict="resolved", evidence="found a prior fix"))
        self.assertEqual(self.advance(dict(verdict="confirmed", evidence="appears broken")), "reinvestigate")

    def test_read_only_shadow_replay(self):
        # Stop at the implementation boundary. This fixture has no model, Git or source adapter.
        from queue_service.execution_graph import route
        cases = [
            (["confirmed", "confirmed"], "define"),
            (["resolved", "resolved"], "no_change"),
            (["uncertain", "uncertain", "uncertain", "uncertain"], "parked"),
            (["uncertain", "uncertain", "confirmed", "confirmed"], "define"),
            (["resolved", "confirmed", "resolved", "confirmed"], "parked"),
        ]
        for findings, expected in cases:
            with self.subTest(findings=findings):
                node, history = "relevance", []
                for finding in findings:
                    self.assertIn(node, ("relevance", "challenge", "reinvestigate"))
                    output = dict(verdict=finding, evidence="fixture line 42")
                    following = route({}, history, node, output, None)
                    history.append(dict(node=node, output=output))
                    node = following
                self.assertEqual(node, expected)
                self.assertLessEqual(sum(s["node"] == "reinvestigate" for s in history), 1)
        self.assertEqual(self.f.host.calls, [])


class UnderstandTests(GraphCase):
    """Version 2: whether the problem is still there and what it is, in one pass."""
    version = 2

    def understood(self, verdict="confirmed", **fields):
        return dict(dict(verdict=verdict, evidence="imports.py:4", problem="race", approach="lock", scope="imports",
                         risks=[], ready=True,
                         criteria=[dict(id="A", ref=self.id, expected="atomic", method="test race")]), **fields)

    def checked(self, verdict="confirmed", order_holds=True):
        return dict(verdict=verdict, evidence="imports.py:9", order_holds=order_holds)

    def ready_to_code(self):
        self.start_graph()
        self.advance(self.understood())
        self.assertEqual(self.advance(self.checked()), "implement")

    def passing(self, result="met"):
        return dict(criteria=[dict(id="A", result=result, evidence="unit tests pass")], high_alert=False, summary="ok")

    def coded(self):
        self.ready_to_code()
        self.advance(dict(status="done", explanation="fix", tests=["unit"]), HEAD)

    def test_partial_candidate_gets_bounded_repair_attempts(self):
        self.ready_to_code()
        for expected in ("implement", "implement", "partial"):
            self.assertEqual(self.advance(dict(status="partial", tests=[], explanation="race remains"), HEAD), expected)
        self.assertEqual(self.report("partial")["status"], "partial")

    def test_an_explicit_blocker_never_loops(self):
        self.ready_to_code()
        self.assertEqual(self.advance(dict(status="partial", blockers=["needs credentials"]), HEAD), "partial")

    def test_a_fresh_verifier_must_supply_its_own_proof(self):
        self.coded()
        self.assertEqual(self.advance(self.passing("unverified"), HEAD), "verify")
        self.assertIn("unit tests pass", self.step["history"][-1]["missing_evidence"][0])
        self.assertEqual(self.advance(self.passing(), HEAD, observed=False), "partial")
        self.report("partial")
        self.assertIn("successful command", self.jobs.final_reports(self.id, 1, 0)["report"]["missing_evidence"][0])

    def test_a_missing_command_gets_one_more_independent_verification(self):
        self.coded()
        self.assertEqual(self.advance(self.passing(), HEAD, observed=False), "verify")
        self.assertIn("successful command", self.step["history"][-1]["missing_evidence"][0])
        self.assertEqual(self.advance(self.passing(), HEAD), "deliver")

    def test_a_second_verifier_cannot_switch_the_candidate(self):
        self.coded()
        self.assertEqual(self.advance(self.passing(), HEAD, observed=False), "verify")
        with self.assertRaises(ServiceError) as refused:
            self.advance(self.passing(), "4" * 40)
        self.assertEqual(refused.exception.code, "stale_head_sha")

    def test_what_earlier_attempts_cost_stops_a_fresh_verifier(self):
        self.coded()
        with self.f.store.transaction() as db:
            db.execute("UPDATE jobs SET recovery = ? WHERE id = ?", (json.dumps({"spent_usd": 9.8}), self.id))
        self.assertEqual(self.advance(self.passing(), HEAD, observed=False), "partial")
        self.assertIn("The execution budget is exhausted.", self.step["history"][-1]["missing_evidence"])

    def test_an_order_that_both_sessions_support_goes_to_coding(self):
        self.start_graph()
        self.assertEqual(self.step["node"], "understand")
        self.assertEqual(self.advance(self.understood()), "cross_check")
        self.assertEqual(self.advance(self.checked()), "implement")
        self.assertEqual(self.advance(dict(status="done", explanation="fixed", tests=["unit"]), HEAD), "verify")
        self.assertEqual(self.advance(dict(criteria=[dict(id="A", result="met", evidence="ran it")],
                                           high_alert=False, summary="ok"), HEAD), "deliver")

    def test_a_fixed_problem_needs_no_order_and_both_must_say_so(self):
        self.start_graph()
        nothing = dict(ready=False, criteria=[], problem="", approach="", scope="")
        self.advance(self.understood("resolved", **nothing))
        self.assertEqual(self.advance(self.checked("resolved", False)), "no_change")
        self.report("no_change")
        self.assertIsNone(self.jobs.final_reports(self.id, 1, 0)["report"]["work_order_digest"])

    def test_every_disagreement_gets_one_more_pass_and_then_parks(self):
        from queue_service.execution_graph import route
        self.id = "jb_1"
        job = dict(id="jb_1", task_ref=None, ticket_refs=None, required_checks=None, graph_version=2)
        cases = [(self.understood(), self.checked(order_holds=False)),
                 (self.understood(), self.checked("resolved")),
                 (self.understood("resolved"), self.checked()),
                 (self.understood("uncertain"), self.checked()),
                 (self.understood(), self.checked("uncertain"))]
        for first, second in cases:
            with self.subTest(first=first["verdict"], second=second):
                steps, node, seen = [], "understand", []
                while node in ("understand", "cross_check"):
                    seen.append(node)
                    output = first if node == "understand" else second
                    following = route(job, steps, node, output, None)
                    steps.append(dict(node=node, output=output))
                    node = following
                self.assertEqual((seen, node), (["understand", "cross_check"] * 2, "parked"))

    def test_changed_requirements_park_at_once(self):
        self.start_graph()
        self.advance(self.understood())
        self.assertEqual(self.advance(self.checked("changed_requirements")), "parked")

    def test_work_that_cannot_be_done_here_parks_before_the_cross_check(self):
        self.start_graph()
        self.assertEqual(self.advance(self.understood(ready=False)), "parked")

    def test_an_order_must_cover_what_was_approved(self):
        self.start_graph(required_checks=["atomic", "documented"])
        with self.assertRaises(ServiceError):
            self.advance(self.understood())
        for missing in (dict(scope=""), dict(criteria=[]), dict(ready=None)):
            with self.subTest(missing=missing), self.assertRaises(ServiceError):
                self.advance(self.understood(**missing))

    def test_a_cross_check_must_say_whether_the_order_holds(self):
        self.start_graph()
        self.advance(self.understood())
        with self.assertRaises(ServiceError):
            self.advance(dict(verdict="confirmed", evidence="imports.py:9"))

    def test_the_second_order_is_the_one_verified_against(self):
        self.start_graph()
        self.advance(self.understood())
        self.assertEqual(self.advance(self.checked(order_holds=False)), "understand")
        self.advance(self.understood(criteria=[dict(id="B", ref=self.id, expected="atomic", method="m")]))
        self.assertEqual(self.advance(self.checked()), "implement")
        self.advance(dict(status="done", explanation="fixed", tests=["unit"]), HEAD)
        with self.assertRaises(ServiceError):
            self.advance(dict(criteria=[dict(id="A", result="met", evidence="x")], high_alert=False, summary="ok"), HEAD)

    def test_a_worker_that_knows_only_version_1_still_gets_a_version_1_job(self):
        old, new = self.f.add_released_job(), self.f.add_released_job()
        as_version_1(self.f, new["id"])
        self.assertEqual(self.jobs.claim(self.f.buildbox, {"graph_versions": [1]})["job"]["id"], new["id"])
        self.assertEqual(self.jobs.get_job(old["id"])["status"], "queued")


class EveryRepoTests(OutcomeTestCase):
    config_overrides = {"graph": {"repos": ["*"]}}

    def test_new_jobs_use_graph_and_require_a_capable_worker(self):
        job = self.f.add_released_job()
        self.assertEqual(job["graph_version"], 3)
        for versions in (None, [], [1], [2], [True], [3.0]):
            self.assertIsNone(self.jobs.claim(self.f.buildbox, {"graph_versions": versions})["job"])
        claimed = self.jobs.claim(self.f.buildbox, {"graph_versions": [3, 2, 1]})["job"]
        self.assertEqual(claimed["id"], job["id"])
        self.assertEqual(claimed["graph_version"], 3)

    def test_a_ref_no_source_holds_is_taken_as_it_is_and_never_holds_the_work_up(self):
        ref = "somewhere:ITEM-1"
        from queue_service import execution_graph
        for keys in ({}, {"source_keys": {}}, {"source_keys": {ref: "a" * 64}}):
            with self.subTest(keys=keys):
                job = self.f.add_job(task_ref=ref, **keys)
                self.assertEqual((job["status"], job["graph_version"]), ("held", 3))
                with self.f.store.reading() as db:
                    self.assertEqual(execution_graph.changed(db, self.jobs._load(db, job["id"])), {})
                self.jobs.cancel(self.f.approver, job["id"], {})  # one job at a time may hold it
        with self.assertRaises(ServiceError) as refused:
            self.f.add_job(task_ref=ref, source_keys={ref: "short"})
        self.assertEqual(refused.exception.code, "invalid_source_keys")

    def test_rollout_only_affects_future_jobs(self):
        all_repos = self.f.add_released_job()
        self.f.config["graph"]["repos"] = ["org/elsewhere"]
        legacy = self.f.add_released_job()
        self.f.config["graph"]["repos"] = [REPO.upper()]
        scoped = self.f.add_released_job()
        self.f.config["graph"]["repos"] = []
        disabled = self.f.add_released_job()
        for job in [all_repos, scoped]:
            self.assertEqual(self.jobs.get_job(job["id"])["graph_version"], 3)
        for job in [legacy, disabled]:
            self.assertNotIn("graph_version", self.jobs.get_job(job["id"]))
        self.assertEqual(self.jobs.claim(self.f.buildbox)["job"]["id"], legacy["id"])
