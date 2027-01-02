"""Version 3: the step before a result is handed in (SPEC, Checks before and during a run)."""
import base64
import hashlib
import json
import uuid

from queue_service import execution_graph, finalize, review_gate
from queue_service.errors import ServiceError
from tests.queue_service.support import REPO
from tests.queue_service.test_execution_graph import BASE, HEAD, GraphCase

CI = dict(file=".github/workflows/ci.yml", name="tests", command="python3 -m unittest", result="passed", why="")
ANSWER = dict(status="done", summary="done", explanation="all", tests=["unit"], remaining_work=[], blockers=[],
              actions=[], risks=[], follow_ups=[])


class FinalizeCase(GraphCase):
    version = 3
    head = HEAD

    def to_finalize(self, **implement):
        self.start_graph()
        order = dict(verdict="confirmed", evidence="app.py:1", problem="p", approach="a", scope="s", risks=[],
                     ready=True, criteria=[dict(id="A", ref=self.id, expected="works", method="test")])
        self.assertEqual(self.advance(order), "cross_check")
        self.assertEqual(self.advance(dict(verdict="confirmed", evidence="app.py:2", order_holds=True)), "implement")
        self.assertEqual(self.advance(dict(ANSWER, **implement), HEAD), "verify")
        self.assertEqual(self.verify(), "finalize")

    def verify(self):
        return self.advance(dict(criteria=[dict(id="A", result="met", evidence="seen")], high_alert=False,
                                 summary="ok"), self.head)

    def account(self, ran=("python3 -m unittest",), ci=(CI,), ci_files=(".github/workflows/ci.yml",), gaps=None,
                follow_ups=(), related=(), failed=False, changed=False, shown=None, idle=(), base=None):
        """One finalize answer, with a transcript that shows the commands of `ran`."""
        step, sid = self.step, str(uuid.uuid4())
        if gaps is None:
            gaps = [dict(id=gap["id"], status="done", why="the commit does it") for gap in step["gaps"]]
        output = dict(ci=list(ci), ci_files_without_checks=list(idle), gaps=gaps, follow_ups=list(follow_ups),
                      related=list(related), summary="checked")
        raw = json.dumps({"structured_output": output}).encode()
        self.jobs.put_answer(self.f.buildbox, self.id, step["seq"],
                             dict(attempt=1, round=self.round, session_id=sid, offset=0, total=len(raw),
                                  data=base64.b64encode(raw).decode(), sha256=hashlib.sha256(raw).hexdigest()))
        rows = []
        for number, command in enumerate(ran):
            rows.append(dict(sessionId=sid, type="assistant", message=dict(content=[
                dict(type="tool_use", id="c%d" % number, name="Bash", input=dict(command=command))])))
            rows.append(dict(sessionId=sid, type="user", message=dict(content=[
                dict(type="tool_result", tool_use_id="c%d" % number, is_error=failed)])))
        log = "\n".join(json.dumps(row) for row in rows).encode()
        commands = []
        if ran:
            with self.f.store.transaction() as db:
                execution_graph.store_stream(db, self.jobs._load(db, self.id), step["seq"], 1, self.round, sid, log, None, 65536)
            commands = [dict(tool_use_id="c0", failed=failed, transcript_sha256=hashlib.sha256(log).hexdigest())]
        body = {k: step[k] for k in ("attempt", "round", "seq", "node", "assignment_id", "input_digest")}
        body.update(output=output, base_sha=self.base, head_sha=self.head, session_id=sid, cost_usd=self.cost,
                    duration_ms=200, commands=commands, ci_files=list(ci_files), changed=changed,
                    shown=shown if shown is not None else {t["ref"]: t["revision"] for t in step["open_tasks"]})
        if base is not None:
            body["baseline"] = self.on_base(step["seq"], **base)
        self.step = self.jobs.node_result(self.f.buildbox, self.id, body)
        return self.step["node"]

    def on_base(self, seq, command=CI["command"], fails=True, same=True, changed=False, ran=True):
        """The second session of the step, which runs what failed in a copy of the base commit."""
        sid = str(uuid.uuid4())
        rows = [dict(sessionId=sid, type="assistant", message=dict(content=[
            dict(type="tool_use", id="b", name="Bash", input=dict(command=command))])),
            dict(sessionId=sid, type="user", message=dict(content=[
                dict(type="tool_result", tool_use_id="b", is_error=fails)]))]
        log = "\n".join(json.dumps(row) for row in (rows if ran else [])).encode()
        with self.f.store.transaction() as db:
            execution_graph.store_stream(db, self.jobs._load(db, self.id), seq + execution_graph.BASE_SEQ, 1, 0, sid,
                                         log, None, 65536)
        return dict(session_id=sid, changed=changed, checks=[dict(command=command, same=same)])

    def skip(self, why="it ran out of time"):
        body = {k: self.step[k] for k in ("attempt", "round", "seq", "node", "assignment_id", "input_digest")}
        body.update(skipped=why, base_sha=BASE, head_sha=HEAD, session_id=str(uuid.uuid4()), cost_usd=self.cost,
                    duration_ms=200)
        self.step = self.jobs.node_result(self.f.buildbox, self.id, body)
        return self.step["node"]

    def packet(self):
        return self.jobs.review_packet(self.id)

    def final(self):
        return self.packet()["final"]


class CheckTests(FinalizeCase):
    def test_a_check_that_the_transcript_shows_passing_makes_the_result_ready(self):
        self.to_finalize()
        self.assertEqual(self.account(), "deliver")
        self.assertEqual(self.ready()["status"], "in_review")
        self.assertEqual([(c["name"], c["result"]) for c in self.final()["ci"]], [("tests", "passed")])

    def test_a_pass_without_its_command_is_asked_for_again_and_then_counts_as_not_run(self):
        self.to_finalize()
        self.assertEqual(self.account(ran=("python3 -m unittest || true",)), "finalize")
        self.assertEqual(self.account(ran=()), "deliver")
        self.ready()
        self.assertEqual(self.final()["ci"][0]["result"], "not_run")
        self.assertIn("transcript", self.final()["ci"][0]["why"])

    def test_a_command_that_failed_or_ran_on_changed_files_never_counts_as_passed(self):
        for fields in (dict(failed=True), dict(changed=True)):
            with self.subTest(fields=fields):
                self.tearDown()
                self.setUp()
                self.to_finalize()
                self.assertEqual(self.account(**fields), "finalize")

    def test_a_list_is_told_what_has_to_be_seen_before_a_yes(self):
        words = self.jobs.config["graph"]["words"]
        clean = dict(ci=[dict(CI)], gaps=[dict(status="done")])
        said = lambda related=(), **final: review_gate._open_first(dict(clean, **final), list(related), words)
        self.assertIsNone(said())
        self.assertEqual(said(not_done="It broke."), words["open_checks"])
        for result in ("not_run", "failed_before"):
            self.assertEqual(said(ci=[dict(CI, result=result)]), words["open_ci"])
        self.assertEqual(said(gaps=[dict(status="unaccounted")]), words["open_gaps"])
        self.assertEqual(said(related=[dict(ref="tracker:T-1")]), words["open_related"])

    def test_the_board_carries_it_and_leaves_the_rest_of_the_account_out(self):
        self.to_finalize()
        self.skip()
        self.skip()
        self.ready()
        with self.f.store.reading() as db:
            job = self.jobs._load(db, self.id)
            listed = review_gate.summary(db, job, self.jobs.clock(), self.jobs.config["graph"], None)
        self.assertEqual(listed["open_first"], self.jobs.config["graph"]["words"]["open_checks"])
        self.assertNotIn("final", listed)

    def test_a_ci_file_nobody_looked_at_is_named_as_not_run(self):
        self.to_finalize()
        self.assertEqual(self.account(ci=(), ran=()), "finalize")
        self.assertEqual(self.account(ci=(), ran=()), "deliver")
        self.ready()
        self.assertEqual([(c["file"], c["result"]) for c in self.final()["ci"]],
                         [(".github/workflows/ci.yml", "not_run")])

    def test_a_failing_check_goes_back_to_implement_within_the_limit(self):
        self.to_finalize()
        failing = dict(CI, result="failed", why="two tests fail")
        for repair in (True, True, False):
            said = self.account(ci=(failing,), failed=True)
            self.assertEqual(said, "implement" if repair else "partial")
            if repair:
                self.assertEqual(self.advance(ANSWER, HEAD), "verify")
                self.assertEqual(self.verify(), "finalize")
        self.assertEqual(self.report("partial")["status"], "partial")

    def test_a_session_that_gave_nothing_is_tried_once_more_and_never_loses_the_result(self):
        self.to_finalize()
        self.assertEqual(self.skip(), "finalize")
        self.assertEqual(self.skip(), "deliver")
        self.ready()
        self.assertIn("out of time", self.final()["not_done"])

    def test_a_budget_that_ends_with_the_check_keeps_the_verified_result(self):
        self.cost = 2.6  # the fourth step reaches the 10 dollars
        self.start_graph()
        order = dict(verdict="confirmed", evidence="e", problem="p", approach="a", scope="s", risks=[], ready=True,
                     criteria=[dict(id="A", ref=self.id, expected="works", method="test")])
        self.advance(order)
        self.advance(dict(verdict="confirmed", evidence="e", order_holds=True))
        self.advance(ANSWER, HEAD)
        self.assertEqual(self.verify(), "deliver")
        self.assertEqual(self.ready()["status"], "in_review")
        self.assertTrue(self.final()["not_done"])


class BaseTests(FinalizeCase):
    """A check that fails on the base commit too was broken before this change."""
    FAILING = dict(CI, result="failed", why="two tests fail")

    def failing(self, **base):
        self.to_finalize()
        return self.account(ci=(self.FAILING,), failed=True, base=base)

    def test_a_check_that_fails_on_the_base_too_neither_sends_the_work_back_nor_blocks_it(self):
        self.assertEqual(self.failing(), "deliver")
        self.assertEqual(self.ready()["status"], "in_review")
        final = self.final()
        self.assertEqual(final["ci"][0]["result"], "failed_before")
        self.assertIn("two tests fail", final["ci"][0]["why"])
        one, = final["follow_ups"]
        self.assertIn("tests", one["title"])
        self.assertEqual(len([t for t in self.f.sources.tasks(False, False)["tasks"] if t["source"] == "followups"]), 1)

    def test_it_stays_failed_unless_the_base_is_shown_to_fail_the_same_way(self):
        for base in (dict(fails=False), dict(same=False), dict(changed=True), dict(ran=False),
                     dict(command="python3 -m unittest || false")):
            with self.subTest(base=base):
                self.tearDown()
                self.setUp()
                self.assertEqual(self.failing(**base), "implement")

    def test_the_second_session_has_a_transcript_only_at_the_last_step(self):
        self.start_graph()
        with self.assertRaises(execution_graph.ServiceError):
            self.on_base(1)


class LostLeaseTests(FinalizeCase):
    def silent_for(self, seconds):
        self.f.clock.advance(seconds)
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO]})
        self.jobs._settle_expired_leases(self.f.clock())
        return self.jobs.get_job(self.id)

    def test_a_machine_that_comes_back_hands_in_the_work_it_had_verified(self):
        self.to_finalize()
        gone = self.jobs.config["lease_seconds"] + self.jobs.config["lost_run_after_seconds"] + 60
        self.assertEqual((self.silent_for(gone)["status"], self.jobs.get_job(self.id)["attempt"]), ("running", 1))
        self.jobs.renew(self.f.buildbox, self.id)
        self.assertEqual(self.skip(), "finalize")
        self.assertEqual(self.skip(), "deliver")
        self.assertEqual(self.ready()["status"], "in_review")

    def test_it_is_still_given_up_once_the_time_of_the_run_is_over(self):
        self.to_finalize()
        job = self.silent_for(self.jobs.config["graph"]["max_seconds"] + 60)
        self.assertNotEqual((job["status"], job["attempt"]), ("running", 1))
        with self.assertRaises(ServiceError):
            self.jobs.renew(self.f.buildbox, self.id)


class GapTests(FinalizeCase):
    OPEN = dict(risks=["slow on big files"], follow_ups=["choose a cache"],
                actions=[dict(id="n", instruction="rotate the key", effect="follow_up", ref="x")])

    def test_every_open_point_of_every_step_is_listed_and_must_be_accounted_for(self):
        self.to_finalize(**self.OPEN)
        self.assertEqual({gap["kind"] for gap in self.step["gaps"]}, {"risk", "follow_up", "action"})
        self.assertEqual(self.account(gaps=[]), "finalize")
        self.assertEqual(self.account(gaps=[]), "deliver")
        self.ready()
        self.assertEqual({gap["status"] for gap in self.final()["gaps"]}, {"unaccounted"})

    def test_a_gap_said_to_be_a_follow_up_needs_one(self):
        self.to_finalize(follow_ups=["choose a cache"])
        claimed = [dict(id=self.step["gaps"][0]["id"], status="follow_up", why="later")]
        self.assertEqual(self.account(gaps=claimed), "finalize")

    def test_what_an_earlier_step_left_is_not_lost_after_a_repair(self):
        self.to_finalize(risks=["slow on big files"])
        self.assertEqual(self.account(ci=(dict(CI, result="failed", why="x"),), failed=True), "implement")
        self.advance(ANSWER, HEAD)
        self.verify()
        self.assertEqual([gap["text"] for gap in self.step["gaps"]], ["slow on big files"])

    def test_a_run_that_ends_early_keeps_its_open_points_in_its_report(self):
        self.start_graph()
        order = dict(verdict="confirmed", evidence="e", problem="p", approach="a", scope="s", risks=[], ready=True,
                     criteria=[dict(id="A", ref=self.id, expected="works", method="test")])
        self.advance(order)
        self.advance(dict(verdict="confirmed", evidence="e", order_holds=True))
        self.advance(dict(ANSWER, status="partial", remaining_work=["the second half"]), HEAD)
        self.advance(dict(ANSWER, status="blocked", blockers=["no database here"]), HEAD)
        self.report("partial")
        said = [gap["text"] for gap in self.jobs.final_reports(self.id, 1, 0)["report"]["gaps"]]
        self.assertEqual(said[:2], ["the second half", "no database here"])


class ReadyTests(FinalizeCase):
    """A run is finished only when nothing has to be done before the merge that an agent could have done."""
    TEST = "python3 -m unittest"
    FIRST = dict(id="t", ref="", instruction="Run the tests outside the sandbox.", owner="owner", timing="before merge",
                 effect="blocks_merge", reason="not run here")

    def said(self, **fields):
        return [dict(dict(id=self.step["gaps"][0]["id"], why="seen", command=""), **fields)]

    def merge_blockers(self):
        self.ready()
        return self.packet()["merge_blockers"]

    def test_a_step_before_merging_that_a_command_settled_no_longer_holds_the_merge(self):
        self.to_finalize(actions=[self.FIRST])
        self.assertEqual(self.account(gaps=self.said(status="done", command=self.TEST)), "deliver")
        self.assertEqual(self.merge_blockers(), [])
        self.assertEqual(self.packet()["actions"][0]["state"], "resolved")

    def test_a_word_alone_does_not_settle_it_and_the_work_goes_back(self):
        for fields in (dict(status="done"), dict(status="done", command="make test"), dict(status="not_needed"),
                       dict(status="follow_up")):
            with self.subTest(fields=fields):
                self.tearDown()
                self.setUp()
                self.to_finalize(actions=[self.FIRST])
                self.assertEqual(self.account(gaps=self.said(**fields)), "finalize")
                self.assertEqual(self.account(gaps=self.said(**fields)), "implement")

    def test_work_that_never_gets_ready_ends_unfinished(self):
        self.to_finalize(actions=[self.FIRST])
        for ending in ("implement", "implement", "partial"):
            self.assertEqual(self.account(gaps=self.said(status="done")), "finalize")
            self.assertEqual(self.account(gaps=self.said(status="done")), ending)
            if ending == "implement":
                self.assertEqual(self.advance(ANSWER, HEAD), "verify")
                self.assertEqual(self.verify(), "finalize")
        self.assertEqual(self.report("partial")["status"], "partial")

    def test_what_only_the_owner_can_do_is_handed_over_and_holds_the_merge(self):
        self.to_finalize(actions=[self.FIRST])
        self.assertEqual(self.account(gaps=self.said(status="owner", why="It needs the live key.")), "deliver")
        self.assertEqual(self.merge_blockers(), [self.FIRST["instruction"]])

    def test_a_repository_without_ci_needs_its_own_tests_run(self):
        self.to_finalize()
        self.assertEqual(self.account(ci=(), ran=(), ci_files=()), "finalize")
        self.assertEqual(self.account(ci=(), ran=(), ci_files=()), "implement")

    def test_tests_that_were_not_run_count_as_open_only_where_github_will_not_run_them(self):
        left = dict(CI, result="not_run", why="no time")
        self.to_finalize()
        self.assertEqual(self.account(ci=(left,), ran=()), "deliver")
        self.tearDown()
        self.setUp()
        self.to_finalize()
        self.assertEqual(self.account(ci=(left,), ran=(), ci_files=()), "finalize")

    def test_a_repository_that_has_no_tests_says_so(self):
        self.to_finalize()
        self.assertEqual(self.account(ci=(), ran=(), ci_files=(), idle=[dict(file="README.md", why="It has no tests.")]), "deliver")

    def test_a_result_whose_last_checks_were_not_made_is_kept_but_not_merged(self):
        self.to_finalize()
        self.skip()
        self.skip()
        self.assertEqual(self.merge_blockers(), [self.jobs.config["graph"]["words"]["not_certified"]])
        self.assertEqual(self.packet()["accept_blockers"], [])

    def test_run_again_puts_a_job_from_before_through_the_steps(self):
        self.jobs.config["graph"]["repos"] = []
        job = self.f.add_job(title="old")
        self.assertNotIn("graph_version", job)
        self.jobs.cancel(self.f.approver, job["id"], {})
        self.jobs.config["graph"]["repos"] = ["*"]
        self.assertEqual(self.jobs.requeue(self.f.approver, job["id"])["graph_version"], execution_graph.LATEST)


class FollowUpTests(FinalizeCase):
    FOLLOW = dict(title="Add a cache", kind="gap", reason="reads are slow", evidence="app.py:9", gaps=[])

    def listed(self):
        return [t for t in self.f.sources.tasks(False, False)["tasks"] if t["source"] == "followups"]

    def test_a_follow_up_waits_for_the_owner_and_links_to_its_job(self):
        self.to_finalize()
        self.assertEqual(self.account(follow_ups=[self.FOLLOW]), "deliver")
        self.assertEqual(self.listed(), [])  # nothing before there is a result
        self.ready()
        task, = self.listed()
        self.assertEqual((task["title"], task["links"], task["job"]), ("Add a cache", [self.id], None))
        with self.assertRaises(ServiceError):
            self.f.sources.change_settings(self.f.approver, "followups", {"triage": "may_start"})

    def test_repeats_and_anything_over_the_limit_are_dropped_and_said(self):
        self.f.offer("T-1", title="Add a cache!")
        self.to_finalize()
        more = [dict(self.FOLLOW, title="Thing %d" % n) for n in range(7)]
        self.account(follow_ups=[self.FOLLOW] + more)
        self.ready()
        self.assertEqual(len(self.final()["follow_ups"]), 5)
        self.assertEqual([one["title"] for one in self.final()["dropped"]], ["Add a cache", "Thing 5", "Thing 6"])


class RelatedTests(FinalizeCase):
    def test_a_related_task_is_offered_to_tick_and_closed_only_by_that_tick(self):
        self.f.offer("T-1", title="Other fault", repo=REPO)
        self.f.offer("T-2", title="Elsewhere", repo="octo/other")
        self.to_finalize()
        self.assertEqual([t["ref"] for t in self.step["open_tasks"]], ["tracker:T-1"])
        self.account(related=[dict(ref="tracker:T-1", evidence="same line"), dict(ref="tracker:T-2", evidence="no")])
        self.ready()
        packet = self.packet()
        self.assertEqual([t["ref"] for t in packet["related"]], ["tracker:T-1"])
        self.assertIn("tracker:T-1", packet["eligible_refs_after_merge"])
        self.assertEqual(packet["authorized_refs"], [])
        self.assertIsNone(self.f.sources.task("tracker", "T-1")["task"]["finished_at"])
        self.f.accept(self.id, packet_digest=packet["packet_digest"], refs=["tracker:T-1"])
        self.assertIsNone(self.f.sources.task("tracker", "T-1")["task"]["finished_at"])  # not before it is out
        self.f.deliver(self.f.buildbox, self.id)
        self.assertIsNotNone(self.f.sources.task("tracker", "T-1")["task"]["finished_at"])

    def test_a_task_that_changed_since_it_was_read_is_not_offered(self):
        self.f.offer("T-1", title="Other fault", repo=REPO)
        self.to_finalize()
        self.account(related=[dict(ref="tracker:T-1", evidence="same line")], shown={"tracker:T-1": "0" * 64})
        self.ready()
        self.assertNotIn("related", self.packet())
