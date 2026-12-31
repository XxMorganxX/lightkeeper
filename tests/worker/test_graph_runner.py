"""Graph turns with scratch git, a fake queue and the real headless worker."""
import json
import time
from unittest.mock import patch

from tests.worker.helpers import push_from_seed
from worker.run_folder import RunFolder
from worker.service_client import ServiceError
from tests.worker import fake_claude
from tests.worker.test_loop import JOB, LoopTestCase

CONFIRMED = dict(verdict="confirmed", evidence="README.md lacks a greeting")
ORDER = dict(problem="Missing greeting", approach="Add it", scope="GREETING", risks=[], ready=True,
             evidence="See README", criteria=[dict(id="A", ref="ABC-1", expected="hello", method="read")])
IMPLEMENT = dict(status="done", summary="Added greeting", explanation="Private account", remaining_work=[],
                 tests=["read file"], actions=[], blockers=[], risks=[], follow_ups=[])
PASS = dict(criteria=[dict(id="A", result="met", evidence="read greeting")], high_alert=False, summary="checked")
UNDERSTOOD = dict(CONFIRMED, **ORDER)
HOLDS = dict(CONFIRMED, order_holds=True)
READY = [("relevance", CONFIRMED), ("challenge", CONFIRMED), ("define", ORDER)]
BUILD = [("implement", IMPLEMENT), ("verify", PASS), ("deliver", None)]
FINAL = dict(ci=[], ci_files_without_checks=[dict(file="README.md", why="It has no tests.")], gaps=[], follow_ups=[], related=[], summary="checked")
SUCCESS = READY + BUILD  # version 1
SUCCESS_2 = [("understand", UNDERSTOOD), ("cross_check", HOLDS)] + BUILD
SUCCESS_3 = SUCCESS_2[:-1] + [("finalize", FINAL), ("deliver", None)]


def script(case, steps, on_base=None):
    results = []
    def assignment(job_id):
        seq = len(results) + 1
        ending = {"ending": steps[seq][0]} if steps[seq-1][0] == "learn" else {}
        return dict(ending, node=steps[seq-1][0], attempt=1, round=case.service.jobs[job_id]["round"], seq=seq,
                    input_digest="a"*64, assignment_id="id%d" % seq, gaps=[], open_tasks=[],
                    history=[dict(node=r["node"], output=r.get("output", {})) for r in results])

    def result(job_id, body):
        step = assignment(job_id)
        case.assertEqual(body["seq"], step["seq"])
        case.assertEqual(body["node"], step["node"])
        if "skipped" not in body and body["node"] != "learn":
            case.assertIn(step["seq"], [seq for _, seq, _ in case.service.answers])
        results.append(body)
        return assignment(job_id)

    original = case.worker.runner.run_turn
    def turn(request, stop):
        from worker.run_folder import RunFolder
        if RunFolder(request.run_dir).read_meta()["node"] == "baseline":
            case.scenario(structured_output=on_base, by_node={})
            return original(request, stop)
        node, output = steps[len(results)]
        case.scenario(commit=node == "implement", structured_output=output)
        return original(request, stop)
    case.worker.runner.run_turn = turn
    case.service.assignment = assignment
    case.service.node_result = result
    return results


class GraphTests(LoopTestCase):
    def test_fresh_read_only_sessions_then_distinct_verified_checkout(self):
        results = script(self, SUCCESS)
        job = self.queue_job(graph_version=1)
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "ready", report)
        self.assertEqual(report["session_id"], job["session_id"])
        self.assertEqual(report["attempt"], 1)
        self.assertEqual(len({r["session_id"] for r in results}), 5)
        calls = fake_claude.calls(self.bin)
        for call in calls[:3]:
            args = call["argv"]
            self.assertEqual(args[args.index("--tools")+1].split(","), self.config["read_tools"])
        self.assertNotEqual(calls[-1]["cwd"], calls[-2]["cwd"])
        self.assertEqual(len({call["argv"][call["argv"].index("--settings")+1] for call in calls}), 5)
        self.assertEqual(len(self.service.transcripts), 5)
        self.assertEqual((results[-1]["head_sha"], results[-2]["head_sha"]), (self.result_sha(),) * 2)
        self.deliver()
        self.assertNotIn("Private account", json.dumps([self.prs.created, self.service.events, list(self.service.results.values())]))

    def test_recovery_context_and_completion_instructions_reach_all_steps(self):
        script(self, SUCCESS_2)
        self.queue_job(graph_version=2, recovery=dict(failure_mode="graph_evidence_missing", retry=1, limit=1,
                                                     guidance="Recheck each missing criterion."))
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        for call in fake_claude.calls(self.bin):
            self.assertIn("Recheck each missing criterion.", call["stdin"])
            self.assertIn(self.config["completion_prompt"],
                          call["argv"][call["argv"].index("--append-system-prompt") + 1])

    def test_recovery_cannot_reset_the_money_or_the_time(self):
        for spent in (dict(spent_usd="graph_cost_limit_usd"), dict(elapsed_seconds="graph_timeout_seconds")):
            with self.subTest(spent=spent):
                self.tearDown()
                self.setUp()
                script(self, SUCCESS_2)
                self.queue_job(graph_version=2, recovery={k: self.config[v] for k, v in spent.items()})
                self.worker.run_once()
                self.assertEqual(self.report()["outcome"], "failed")
                self.assertIn("budget", self.report()["note"])
                self.assertFalse(fake_claude.calls(self.bin))

    def test_setup_is_held_to_the_deadline_of_the_run(self):
        # The deadline leaves room for the two sessions before setup on a busy machine, and is far short of the setup.
        self.build(setup_commands={"octo/demo": "sleep 120"}, graph_timeout_seconds=30)
        script(self, SUCCESS_2)
        self.queue_job(graph_version=2)
        began = time.time()
        self.worker.run_once()
        self.assertLess(time.time() - began, 90)
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertIn("budget", self.report()["note"])
        self.assertEqual(len(fake_claude.calls(self.bin)), 2)

    def test_a_missing_answer_keeps_the_spend_and_says_what_is_missing(self):
        script(self, [("understand", UNDERSTOOD), ("cross_check", None)])
        self.queue_job(graph_version=2)
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["run"]["failure_mode"], "graph_evidence_missing", report)
        self.assertAlmostEqual(report["cost_usd"], 0.24)

    def test_a_repair_pass_and_a_second_verification_reuse_the_candidate_in_fresh_sessions(self):
        # A commit was made but the first turn did not finish testing it. The repair finishes on that
        # exact commit, without an empty one.
        steps = SUCCESS_2[:2] + [("implement", dict(IMPLEMENT, status="partial")),
                                 ("implement", IMPLEMENT), ("verify", PASS), ("verify", PASS), ("deliver", None)]
        results = script(self, steps)
        first = self.scenario
        self.scenario = lambda **kwargs: first(**dict(kwargs, commit=kwargs["commit"] and len(results) == 2))
        self.queue_job(graph_version=2)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        self.assertEqual({r["head_sha"] for r in results[2:]}, {self.report()["head_sha"]})
        self.assertEqual(len({r["session_id"] for r in results}), 6)
        first_check, second_check = fake_claude.calls(self.bin)[-2:]
        self.assertNotEqual(first_check["cwd"], second_check["cwd"])

    def test_version_2_understands_and_cross_checks_read_only_before_any_write(self):
        results = script(self, SUCCESS_2)
        self.queue_job(graph_version=2)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        self.assertEqual([r["node"] for r in results], ["understand", "cross_check", "implement", "verify"])
        self.assertEqual(len({r["session_id"] for r in results}), 4)
        for call in fake_claude.calls(self.bin)[:2]:
            args = call["argv"]
            self.assertEqual(args[args.index("--tools")+1].split(","), self.config["read_tools"])

    def test_version_2_both_judges_are_told_where_the_problem_was_seen(self):
        script(self, SUCCESS_2)
        self.queue_job(graph_version=2, preflight=dict(decision="sound", files_read=["README.md"]))
        self.worker.run_once()
        told = [self.config["files_read_guidance"] in call["stdin"] for call in fake_claude.calls(self.bin)]
        self.assertEqual(told[:3], [True, True, False])

    def test_a_base_that_moved_during_the_run_matters_only_if_the_change_conflicts(self):
        for filename, outcome in (("elsewhere.txt", "ready"), ("change-first.txt", "failed")):
            with self.subTest(filename=filename):
                self.tearDown()
                self.setUp()
                script(self, SUCCESS)
                self.queue_job(graph_version=1)
                result = self.service.node_result

                def others_are_merged(job_id, body):
                    if body["node"] == "verify":
                        push_from_seed(self.seed, filename, "someone else's\n")
                    return result(job_id, body)
                self.service.node_result = others_are_merged
                self.worker.run_once()
                self.assertEqual(self.report()["outcome"], outcome, self.report())
                self.assertEqual("worker.base_moved" in self.service.kinds(), outcome == "ready")

    def test_a_restart_after_the_result_was_made_hands_in_the_same_one(self):
        script(self, SUCCESS)
        self.queue_job(graph_version=1)
        with patch.object(self.worker, "_report", side_effect=SystemExit), self.assertRaises(SystemExit):
            self.worker.run_once()
        self.worker.recover_on_startup()
        self.worker.run_once()  # a lane takes the graph that was left
        self.assertEqual((self.report()["outcome"], self.report()["head_sha"]), ("ready", self.result_sha()))
        self.assertEqual(len(self.service.results), 1)

    def test_missing_approved_criterion_is_not_ready(self):
        script(self, SUCCESS)
        self.queue_job(graph_version=1, required_checks=["different requirement"])
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertEqual(len(fake_claude.calls(self.bin)), 3)

    def test_feedback_can_reverify_exact_head_without_a_new_commit(self):
        script(self, SUCCESS)
        self.queue_job(graph_version=1)
        self.worker.run_once()
        head = self.deliver()
        self.service.send_back(JOB, "Verify once more")
        self.service.offer(JOB, resume=True)
        self.build()
        script(self, SUCCESS)
        scenario = self.scenario
        self.scenario = lambda **kwargs: scenario(**dict(kwargs, commit=False))
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        self.assertEqual(self.report()["head_sha"], head)
        self.assertEqual(self.report()["round"], 1)
        self.assertEqual((len(self.prs.created), self.prs.comments), (1, []))
        self.assertEqual(self.service.jobs[JOB]["status"], "pr_open")  # it is that commit already
        self.assertFalse(any("--resume" in c["argv"] for c in fake_claude.calls(self.bin)))

    def test_one_lost_answer_retries_the_same_chunk_before_advancing(self):
        from worker.service_client import ServiceError
        self.build(report_retry_seconds=0)
        results = script(self, READY[:2] + [("parked", None)])
        put = self.service.put_answer
        lost = []
        def retry(job_id, seq, body):
            if not lost:
                lost.append(body)
                raise ServiceError(503, "temporary", "try later")
            return put(job_id, seq, body)
        self.service.put_answer = retry
        self.queue_job(graph_version=1)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "parked")
        self.assertEqual(lost[0], self.service.answers[0][-1])
        self.assertEqual(len(results), 2)

    def test_a_service_restarted_in_the_middle_does_not_cost_the_run(self):
        from worker.service_client import ServiceUnreachable
        self.build(service_wait_seconds=[0, 0, 0])
        results = script(self, READY[:2] + [("parked", None)])
        for name in ("assignment", "node_result"):
            real, away = getattr(self.service, name), [1, 2, 3]

            def call(*given, real=real, away=away):
                if away:
                    away.pop()
                    raise ServiceUnreachable("connection refused")
                return real(*given)
            setattr(self.service, name, call)
        self.queue_job(graph_version=1)
        self.worker.run_once()
        self.assertEqual((self.report()["outcome"], len(results)), ("parked", 2))

    def test_park_no_code_or_setup(self):
        script(self, READY[:2] + [("parked", None)])
        self.queue_job(graph_version=1)
        with patch.object(self.worker, "run_setup", side_effect=AssertionError("early setup")):
            self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "parked")
        self.assertEqual(self.origin_branch_sha(), "")
        self.assertFalse(self.prs.created)

    def test_no_implementation_without_definition(self):
        script(self, SUCCESS[3:])
        self.queue_job(graph_version=1)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertFalse(fake_claude.calls(self.bin))

    def test_dirty_implementation_after_verification_cannot_ship(self):
        script(self, SUCCESS)
        result = self.service.node_result
        def tamper(job_id, body):
            if body["node"] == "verify":
                (self.worktrees / (JOB + "-1") / "new.txt").write_text("oops")
            return result(job_id, body)
        self.service.node_result = tamper
        self.queue_job(graph_version=1)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertEqual(self.origin_branch_sha(), "")

    def test_recovery_after_committed_step_does_not_run_it_twice(self):
        results = script(self, SUCCESS)
        self.queue_job(graph_version=1)
        original = self.service.node_result
        def killed(job_id, body):
            receipt = original(job_id, body)
            if body["node"] == "implement":
                raise SystemExit
            return receipt
        self.service.node_result = killed
        with self.assertRaises(SystemExit):
            self.worker.run_once()
        self.service.node_result = original
        self.worker.recover_on_startup()
        self.worker.run_once()  # a lane takes the graph that was left
        self.assertEqual(self.report()["outcome"], "ready")
        self.assertEqual(len(fake_claude.calls(self.bin)), len(results))
        self.assertEqual(len(self.service.results), 1)

    def test_unchanged_blocked_attempt_is_not_falsely_a_failure(self):
        script(self, READY + [("implement", dict(IMPLEMENT, status="blocked")), ("partial", None)])
        scenario = self.scenario
        def no_commit(**kwargs):
            scenario(**dict(kwargs, commit=False))
        self.scenario = no_commit
        self.queue_job(graph_version=1)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "partial")
        self.assertFalse(self.prs.created)

    def refusing(self, by_hook):
        """The run of SUCCESS_2 in which every session has one call refused and does its work all the same."""
        call = {"tool_name": "Bash", "tool_input": {"command": "git push origin HEAD"}}
        scenario = self.scenario
        self.scenario = lambda **fields: scenario(**dict(
            fields, **({"tool_calls": [call]} if by_hook else {"permission_denials": [dict(call, tool_use_id="toolu_1")]})))
        script(self, SUCCESS_2)

    def assert_it_goes_on(self, source):
        self.queue_job(graph_version=2)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        denied = self.service.events_of("tool.denied")
        self.assertEqual([(event["detail"]["source"], event["detail"]["input"]) for event in denied],
                         [(source, "git push origin HEAD")] * 4)

    def test_a_call_the_hook_refused_is_traced_and_does_not_end_a_run_whose_agent_went_on(self):
        self.refusing(by_hook=True)
        self.assert_it_goes_on("hook")

    def test_a_call_a_permission_rule_refused_is_traced_and_does_not_end_a_run_whose_agent_went_on(self):
        self.refusing(by_hook=False)
        self.assert_it_goes_on("permission_rule")

    def test_a_step_that_was_refused_and_gave_no_answer_fails(self):
        script(self, [("understand", None)])
        original = self.scenario
        self.scenario = lambda **fields: original(tool_calls=[
            {"tool_name": "Bash", "tool_input": {"command": "git push origin HEAD"}}])
        self.queue_job(graph_version=2)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertEqual(len(self.service.events_of("tool.denied")), 1)

    def test_a_ci_file_in_the_work_still_gives_no_result(self):
        script(self, SUCCESS_2)
        original = self.scenario
        self.scenario = lambda **fields: original(**dict(fields, shell=[
            "mkdir -p .github/workflows && echo 'on: push' > .github/workflows/ci.yml"] if fields["commit"] else []))
        self.queue_job(graph_version=2)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertIn("CI files", self.report()["note"])

    def test_the_package_caches_of_a_step_go_with_its_copy(self):
        script(self, SUCCESS_2)
        self.queue_job(graph_version=2)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready")
        self.assertEqual([path.name for path in self.worktrees.glob("*-verify-*")], [])

    def test_the_caches_of_a_step_that_was_cut_off_go_with_its_run(self):
        script(self, SUCCESS_2)
        job = self.queue_job(graph_version=2)
        self.worker.run_once()
        left = self.worktrees / (JOB + "-1-verify-0-4.caches")
        left.mkdir()
        (left / "kept").write_text("x")
        self.service.jobs[job["id"]]["status"] = "merged"
        self.worker.clean_up_finished_runs()
        self.assertFalse(left.exists())

    def test_repeated_unmet_repaired_only_on_service_request(self):
        unmet = dict(PASS, criteria=[dict(id="A", result="unmet", evidence="not yet")])
        steps = READY + [("implement", IMPLEMENT), ("verify", unmet)] * 3 + [("partial", None)]
        results = script(self, steps)
        self.queue_job(graph_version=1)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "partial")
        self.assertEqual(len([r for r in results if r["node"] == "verify"]), 3)
        self.assertEqual(self.origin_branch_sha(), "")
        self.assertTrue((self.worktrees / (JOB + "-1")).exists())


class FinalizeTests(LoopTestCase):
    """Version 3: the step before handing in, in a copy of its own."""

    def with_ci_file(self):
        (self.seed / ".github" / "workflows").mkdir(parents=True)
        push_from_seed(self.seed, ".github/workflows/ci.yml", "on: pull_request\n")

    def at_finalize(self, results, **said):
        """What the last session does, besides what `script` says."""
        original = self.scenario
        self.scenario = lambda **fields: original(**dict(fields, **(said if len(results) == 4 else {})))

    def test_it_runs_in_a_fresh_copy_is_told_the_ci_files_and_nothing_it_writes_is_handed_in(self):
        self.with_ci_file()
        results = script(self, SUCCESS_3)
        self.at_finalize(results, seen_shell=["echo built > left-beside.txt"])
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        verify, last = fake_claude.calls(self.bin)[-2:]
        self.assertNotEqual(verify["cwd"], last["cwd"])
        self.assertIn(".github/workflows/ci.yml", last["stdin"])
        self.assertEqual((results[-1]["ci_files"], results[-1]["changed"]), ([".github/workflows/ci.yml"], False))
        self.assertEqual(results[-1]["head_sha"], self.result_sha())
        self.assertEqual(list(self.worktrees.glob("*-finalize-*")), [])

    def test_it_says_when_it_changed_the_files_it_was_checking(self):
        results = script(self, SUCCESS_3)
        self.at_finalize(results, shell=["echo edited >> README.md"])
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        self.assertTrue(results[-1]["changed"])

    def test_a_check_that_failed_is_run_again_in_a_copy_of_the_base_commit(self):
        from queue_service import execution_graph
        from worker import graph_runner
        self.assertEqual(graph_runner.BASE_SEQ, execution_graph.BASE_SEQ)
        self.assertEqual(graph_runner.AFTER_SEQ, execution_graph.AFTER_SEQ)
        failing = dict(FINAL, ci=[dict(file="ci.yml", name="tests", command="false", result="failed", why="broken")])
        results = script(self, SUCCESS_2[:-1] + [("finalize", failing), ("deliver", None)],
                         on_base=dict(checks=[dict(command="false", same=True, why="fails here too")]))
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        last, base = fake_claude.calls(self.bin)[-2:]
        self.assertNotEqual(last["cwd"], base["cwd"])
        self.assertIn('"command": "false"', base["stdin"])
        said = results[-1]["baseline"]
        self.assertEqual((said["changed"], said["checks"]), (False, [dict(command="false", same=True)]))
        self.assertNotEqual(said["session_id"], results[-1]["session_id"])
        self.assertIn(said["session_id"], [one["session_id"] for one in self.service.transcripts
                                           if one.get("seq") == results[-1]["seq"] + graph_runner.BASE_SEQ])
        self.assertAlmostEqual(results[-1]["cost_usd"], 0.24)
        self.assertEqual(list(self.worktrees.glob("*-base-*")), [])

    def test_a_lease_that_ran_out_while_cut_off_is_renewed_before_the_last_step_is_handed_in(self):
        results = script(self, SUCCESS_3)
        live = []
        renew, advance, turn = self.service.renew, self.service.node_result, self.worker.runner.run_turn

        def renewed(job_id):
            live.append(True)
            return renew(job_id)

        def cut_off(request, stop):
            answer = turn(request, stop)
            del live[:]  # nothing reached the service while this session ran
            return answer

        def result(job_id, body):
            if body["node"] == "finalize" and not live:
                raise ServiceError(409, "inactive_graph")
            return advance(job_id, body)
        self.service.renew, self.service.node_result, self.worker.runner.run_turn = renewed, result, cut_off
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        self.assertEqual(results[-1]["node"], "finalize")

    def test_no_second_session_when_nothing_failed(self):
        results = script(self, SUCCESS_3)
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(len(fake_claude.calls(self.bin)), 5)
        self.assertNotIn("baseline", results[-1])

    def test_without_an_answer_it_is_given_up_and_the_verified_work_is_handed_in(self):
        results = script(self, SUCCESS_2[:-1] + [("finalize", None), ("deliver", None)])
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        self.assertIn("No usable answer", results[-1]["skipped"])
        self.assertEqual(results[-1]["head_sha"], self.result_sha())

    def test_a_session_that_runs_out_of_its_time_is_given_up_too(self):
        # Long enough for the check before it on a busy machine, and far shorter than what this one does.
        self.build(check_turn_timeout_seconds=45)
        results = script(self, SUCCESS_3)
        self.at_finalize(results, sleep_seconds=600)
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        self.assertIn("skipped", results[-1])


LEARNED = dict(learning="Run the migration before the tests.", evidence="The first run failed on a missing column.",
               applies_to="this_project", belongs_in="project_instructions")
LOOKED = dict(learnings=[LEARNED])


class LearnTests(LoopTestCase):
    """The look back at the end of a coding run: the ending is decided before it, and nothing it does changes it."""

    def steps(self, learn=LOOKED, ending="deliver", **scenario):
        steps = SUCCESS_3[:-1] + [("learn", learn), (ending, None)]
        results = script(self, steps)
        if scenario:  # how the session of the look back goes wrong
            self.breaks("learn", **scenario)
        return results

    def breaks(self, node, **scenario):
        """The session of one step behaves as `scenario` says."""
        run = self.worker.runner.run_turn

        def turn(request, stop):
            before = self.scenario
            if RunFolder(request.run_dir).read_meta()["node"] == node:
                self.scenario = lambda **kwargs: before(**dict(kwargs, **scenario))
            try:
                return run(request, stop)
            finally:
                self.scenario = before
        self.worker.runner.run_turn = turn

    def learn_call(self):
        return fake_claude.calls(self.bin)[-1]

    def test_the_coding_steps_are_sent_to_the_repositorys_own_instruction_files(self):
        self.steps()
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        words = self.config["graph_instruction_files_words"]
        for name in ("AGENTS.md", "CLAUDE.md", "never"):
            self.assertIn(name, words)
        calls = fake_claude.calls(self.bin)
        self.assertEqual([words in call["stdin"] for call in calls], [True] * 5 + [False])
        for call in calls:  # read with the Read tool, never loaded by Claude Code
            self.assertEqual(call["argv"][call["argv"].index("--setting-sources") + 1], "")

    def test_it_is_read_only_is_given_the_run_and_its_answer_goes_only_to_the_learnings(self):
        results = self.steps()
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        argv = self.learn_call()["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1].split(","), self.config["read_tools"])
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "%g" % self.config["learn_cost_limit_usd"])
        self.assertEqual(argv[argv.index("--model") + 1], self.config["learn_model"])
        self.assertIn('"ending": "deliver"', self.learn_call()["stdin"])
        self.assertIn('"node": "verify"', self.learn_call()["stdin"])
        self.assertEqual([(one["step"], one["run_id"], one["learnings"]) for one in self.service.learnings],
                         [("learn", JOB, [LEARNED])])
        self.assertEqual(results[-1]["proposed"], 1)
        self.assertNotIn("skipped", results[-1])
        self.assertTrue(all(result["learn"] for result in results[:-1]))
        self.assertEqual([seq for _, seq, _ in self.service.answers], [1, 2, 3, 4, 5])  # its answer is not kept
        self.assertEqual(len(self.service.transcripts), 6)  # its session is
        self.deliver()
        seen = json.dumps([results, self.service.reports, self.service.events, self.prs.created,
                           list(self.service.results.values())], default=str)
        self.assertNotIn("missing column", seen)

    def test_it_is_told_what_the_steps_of_this_run_already_proposed(self):
        steps = SUCCESS_3[:2] + [("implement", dict(IMPLEMENT, learnings=[LEARNED]))] + SUCCESS_3[3:-1]
        results = script(self, steps + [("learn", LOOKED), ("deliver", None)])
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertIn('"already_proposed": ["%s"]' % LEARNED["learning"], self.learn_call()["stdin"])
        self.assertEqual(results[-1]["proposed"], 1)  # the same words are one

    def test_whatever_it_does_the_ending_stands(self):
        wrong = (("an error", dict(is_error=True, exit_code=1)), ("no time", dict(sleep_seconds=60)),
                 ("nonsense", dict(structured_output="nonsense")), ("no result", dict(no_output=True)),
                 ("more than it may cost", dict(is_error=True, subtype="error_max_budget_usd", structured_output=None)))
        for name, scenario in wrong:
            with self.subTest(name):
                self.tearDown()
                self.setUp()
                self.build(learn_turn_timeout_seconds=3)
                results = self.steps(**scenario)
                self.queue_job(graph_version=3)
                self.worker.run_once()
                self.assertEqual(self.report()["outcome"], "ready", self.report())
                self.assertEqual(self.report()["head_sha"], self.result_sha())
                self.assertIn("skipped", results[-1])

    def test_each_ending_is_handed_in_after_it(self):
        for ending, steps in (("parked", [("understand", dict(UNDERSTOOD, ready=False))]),
                              ("no_change", [("understand", UNDERSTOOD), ("cross_check", HOLDS)]),
                              ("partial", SUCCESS_3[:2] + [("implement", dict(IMPLEMENT, status="blocked"))])):
            with self.subTest(ending):
                self.tearDown()
                self.setUp()
                script(self, steps + [("learn", LOOKED), (ending, None)])
                self.queue_job(graph_version=3)
                self.worker.run_once()
                self.assertEqual(self.report()["outcome"], ending, self.report())
                self.assertEqual(len(self.service.learnings), 1)

    def test_switched_off_it_is_left_out(self):
        self.build(learnings=dict(self.config["learnings"], collect=False))
        results = script(self, SUCCESS_3)
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        self.assertFalse(any("learn" in result for result in results))

    def test_with_the_run_s_time_or_money_gone_no_session_is_started(self):
        results = self.steps()
        hand_on = self.service.node_result

        def costly(job_id, body):
            if body["node"] == "finalize":
                RunFolder.for_job(self.worker.state_dir, JOB, 1).update_meta(cost=self.config["graph_cost_limit_usd"])
            return hand_on(job_id, body)
        self.service.node_result = costly
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        self.assertIn("budget", results[-1]["skipped"])
        self.assertEqual(len(fake_claude.calls(self.bin)), 5)

    def test_a_restart_during_it_hands_in_the_ending(self):
        results = self.steps()
        run = self.worker.runner.run_turn

        def turn(request, stop):
            if RunFolder(request.run_dir).read_meta()["node"] == "learn":
                raise SystemExit
            return run(request, stop)
        self.worker.runner.run_turn = turn
        self.queue_job(graph_version=3)
        with self.assertRaises(SystemExit):
            self.worker.run_once()
        self.worker.runner.run_turn = run
        self.worker.recover_on_startup()
        self.worker.run_once()
        self.assertEqual((self.report()["outcome"], self.report()["head_sha"]), ("ready", self.result_sha()))
        self.assertIn("interrupted", results[-1]["skipped"])
        self.assertEqual(len(fake_claude.calls(self.bin)), 5)

    def test_a_lease_that_ran_out_while_cut_off_is_renewed_and_the_ending_is_handed_in(self):
        self.steps()
        self.queue_job(graph_version=3)
        renewals = []
        renew = self.service.renew
        self.service.renew = lambda job_id: (renewals.append(1), renew(job_id))[1]
        hand_on = self.service.node_result
        at = []

        def watched(job_id, body):
            at.append((body["node"], len(renewals)))
            return hand_on(job_id, body)
        self.service.node_result = watched
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        self.assertGreater(dict(at)["learn"], dict(at)["finalize"])

    def test_a_receipt_the_service_will_not_take_does_not_cost_the_ending(self):
        self.steps()
        hand_on = self.service.node_result

        def refuses(job_id, body):
            if body["node"] == "learn":
                raise ServiceError(409, "stale_assignment", "stale")
            return hand_on(job_id, body)
        self.service.node_result = refuses
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())

    def test_a_run_that_failed_looks_back_once_the_failure_is_reported(self):
        original = self.worker.runner.run_turn
        script(self, [("understand", UNDERSTOOD), ("cross_check", None)])
        run = self.worker.runner.run_turn
        asked = []

        def turn(request, stop):
            if RunFolder(request.run_dir).read_meta()["node"] == "learn":
                asked.append(len(self.service.reports))
                self.scenario(structured_output=LOOKED, by_node={})
                return original(request, stop)
            return run(request, stop)
        self.worker.runner.run_turn = turn
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertEqual(asked, [1])
        self.assertIn('"ending": "failed"', self.learn_call()["stdin"])
        self.assertEqual([one["step"] for one in self.service.learnings], ["learn"])
        self.assertIn("worker.looked_back", self.service.kinds())

    def test_a_failure_that_leaves_no_login_or_copy_is_not_looked_back_on(self):
        for scenario in (dict(api_error_status=429, is_error=True), dict(api_error_status=401, is_error=True)):
            with self.subTest(scenario=scenario):
                self.tearDown()
                self.setUp()
                script(self, [("understand", UNDERSTOOD)])
                self.breaks("understand", **scenario)
                self.queue_job(graph_version=3)
                self.worker.run_once()
                self.assertEqual(self.report()["outcome"], "failed")
                self.assertEqual(len(fake_claude.calls(self.bin)), 1)


class GraphHttpTests(LoopTestCase):
    def server(self):
        from tests.queue_service.test_api import ServerTestCase
        from worker.service_client import HttpServiceClient
        server = ServerTestCase()
        # Graphs for every repository. No per-repo opt-in or graph flag on the job.
        server.config_overrides = {"graph": {"repos": ["*"]}}
        server.setUp()
        self.addCleanup(server.tearDown)
        self.service = HttpServiceClient("http://127.0.0.1:%d" % server.port, server.buildbox, 10)
        self.build()
        return server

    def test_headless_default_reinvestigates_once_then_parks_without_writes(self):
        server = self.server()
        job = server.add_released_job(repo="octo/demo")
        self.assertEqual(job.get("graph_version"), 3)
        self.scenario(structured_output=dict(
            UNDERSTOOD, verdict="uncertain", evidence="Missing production fixture", order_holds=False))
        self.assertTrue(self.worker.run_once())
        self.assertEqual(self.service.get_job(job["id"])["status"], "parked")
        calls = fake_claude.calls(self.bin)
        self.assertEqual(len(calls), 5)  # the four steps, and the look back at the parked run
        sessions = []
        for call in calls:
            argv = call["argv"]
            self.assertEqual(argv[:4], ["-p", "--output-format", "stream-json", "--verbose"])
            self.assertIn("--mcp-config", argv)
            self.assertNotIn("--resume", argv)
            self.assertIn("--json-schema", argv)
            self.assertEqual(argv[argv.index("--tools")+1].split(","), self.config["read_tools"])
            sessions.append(argv[argv.index("--session-id")+1])
        self.assertEqual(len(set(sessions)), 5)
        report = server.fixture.jobs.final_reports(job["id"], 1, 0)["report"]
        self.assertEqual([s["node"] for s in report["steps"]],
                         ["understand", "cross_check"] * 2 + ["learn"])
        # What the look back said is proposed as learnings, and kept nowhere with the run's answers.
        self.assertEqual([a["session_id"] for a in report["answers"]], sessions[:4])
        self.assertEqual(report["missing_evidence"], ["Missing production fixture"])
        self.assertFalse(self.prs.created)
        self.assertFalse(self.origin_branch_sha(self.service.get_job(job["id"])["branch"]))

    def record_command(self, request):
        path = self.root / "projects" / "-fake-project" / (request.session_id + ".jsonl")
        with path.open("a") as transcript:
            for role, part in [("assistant", dict(type="tool_use", id="tool_1", name="Bash",
                                                  input=dict(command="synthetic-test"))),
                               ("user", dict(type="tool_result", tool_use_id="tool_1", is_error=False))]:
                transcript.write(json.dumps(dict(sessionId=request.session_id, type=role,
                                                 message=dict(content=[part]))) + "\n")

    def test_research_through_approval_code_and_incomplete_combined_check(self):
        from tests.worker.test_research_loop import REPORT, TICKETS
        from tests.worker.test_check_loop import ANSWER
        server = self.server()
        jobs = server.fixture.jobs
        server.fixture.offer(*(ref.split(":")[1] for ref in TICKETS))
        job = server.add_released_job(repo="octo/demo", kind="research", ticket_refs=TICKETS)
        parent = job["id"]
        proposal = dict(REPORT, ticket_findings=[dict(CONFIRMED, ref=ref) for ref in TICKETS],
                        shared_checks=["Try both greetings together"])
        criteria = [dict(ORDER["criteria"][0], ref=ref, id=ref, expected=REPORT["blocks"][0]["done_when"][0])
                    for ref in TICKETS]
        check = dict(ANSWER, runs=ANSWER["runs"][:1], shared_results=[
            dict(criterion=1, result="unverified", evidence="missing fixture")])
        responses = dict(SUCCESS_3)
        responses.update(research=proposal, plan_challenge=dict(verdict="sound", evidence="one change", independence=""),
                         understand=dict(UNDERSTOOD, criteria=criteria), verify=dict(PASS, criteria=[
                             dict(PASS["criteria"][0], id=ref) for ref in TICKETS]), check=check)
        original = self.worker.runner.run_turn
        def turn(request, stop):
            from worker.run_folder import RunFolder
            node = RunFolder(request.run_dir).read_meta()["node"]
            self.scenario(commit=node == "implement", structured_output=responses[node])
            result = original(request, stop)
            if node == "verify":
                self.record_command(request)
            return result
        self.worker.runner.run_turn = turn
        self.assertTrue(self.worker.run_once())
        self.assertEqual(self.service.get_job(parent)["status"], "reported", self.service.get_job(parent)["note"])
        stored = jobs.read_research_report(parent, 1)
        self.assertEqual(stored["report"], proposal)
        approved = jobs.approve_plan(server.fixture.approver, parent, dict(sha256=stored["sha256"]))
        child = approved["jobs"][0]["id"]
        self.assertTrue(self.worker.run_once())
        self.assertEqual(self.service.get_job(child)["status"], "in_review", self.service.get_job(child)["note"])
        self.assertTrue(self.worker.run_once())
        assessment = jobs.plan_assessment(parent)
        self.assertEqual(assessment["state"], "incomplete", assessment)
        self.assertEqual(assessment["findings"], dict(check, merge_conflicts=[]))
        self.assertEqual(assessment["eligible_jobs"], [])
        self.assertEqual((self.prs.created, self.origin_branch_sha("lightkeeper/%s-1" % child)), ([], ""))

    def test_complete_versioned_run_through_real_http_and_sqlite(self):
        server = self.server()
        job = server.add_released_job(repo="octo/demo")
        job_id = job["id"]
        original = self.worker.runner.run_turn
        explanation = "é☀" * 25000 + "\n\nPrivate last line"
        responses = dict(SUCCESS_3)
        responses["understand"] = dict(UNDERSTOOD, criteria=[dict(ORDER["criteria"][0], ref=job_id)])
        responses["implement"] = dict(IMPLEMENT, explanation=explanation)
        responses["learn"] = dict(learnings=[])
        def turn(request, stop):
            node = self.service.assignment(job_id)["node"]
            self.scenario(commit=node == "implement", structured_output=responses[node])
            result = original(request, stop)
            if node == "verify":
                self.record_command(request)
            return result
        self.worker.runner.run_turn = turn
        self.assertTrue(self.worker.run_once())
        settled = self.service.get_job(job_id)
        self.assertEqual(settled["status"], "in_review", settled.get("note"))
        self.assertEqual((self.origin_branch_sha(settled["branch"]), self.prs.created), ("", []))
        report = server.fixture.jobs.final_reports(job_id, 1, 0)
        self.assertEqual(report["report"]["answers"][2]["structured_output"]["explanation"], explanation)
        self.assertNotIn("Private last line", json.dumps(server.fixture.events(job_id) + self.prs.created))
        look_back = report["report"]["steps"][-1]
        self.assertEqual((look_back["node"], look_back.get("skipped")), ("learn", None))
        [command] = report["report"]["steps"][-3]["commands"]  # the check before the last step
        self.assertEqual(command["tool_use_id"], "tool_1")
        self.assertIs(command["failed"], False)
        for seq in range(1, 6):
            path = "/v1/jobs/%s/transcript?attempt=1&round=0&seq=%d" % (job_id, seq)
            status, data = server.request("GET", path, server.approver, raw=True)
            self.assertEqual(status, 200)
            self.assertTrue(data)

        # The receipt produced by those headless turns is the one the approver sees.
        root = "/v1/jobs/" + job_id
        server.assertRefused("GET", root + "/final_reports/1/0", server.buildbox, "worker-buildbox")
        status, filed = server.request("GET", root + "/final_reports/1/0", server.approver)
        self.assertEqual(status, 200)
        self.assertEqual(filed["report"]["answers"][2]["structured_output"]["explanation"], explanation)
        status, packet = server.request("GET", root + "/review_packet", server.approver)
        self.assertEqual(status, 200)
        self.assertEqual(packet["report_digest"], filed["digest"])
        proof = dict(packet_digest=packet["packet_digest"], head_sha=settled["head_sha"])
        proof["how"] = "merge"
        for denied in (dict(proof, packet_digest="0" * 64), dict(proof, head_sha="0" * 40), {}):
            self.assertIn(server.request("POST", root + "/accept", server.approver, denied)[0], (400, 409))
        self.assertFalse(self.worker.deliveries.run_one())
        host = server.fixture.host
        host.branch_heads["main"] = packet["verified_base"]
        create = self.prs.create

        def create_there_too(repo, base, head, *given, **named):
            url = create(repo, base, head, *given, **named)
            host.add(url, head, settled["head_sha"], base_branch=base)
            return url
        self.prs.create = create_there_too
        status, accepted = server.request("POST", root + "/accept", server.approver, proof)
        self.assertEqual((status, accepted.get("job", accepted).get("status")), (200, "delivering"), accepted)
        self.assertTrue(self.worker.deliveries.run_one())
        self.assertEqual(self.origin_branch_sha(settled["branch"]), settled["head_sha"])
        status, merged = server.request("GET", root, server.approver)
        self.assertEqual(merged["job"]["status"], "merged")
        self.assertEqual(status, 200, merged)
        self.assertEqual(len(host.calls_named("merge")), 1)
