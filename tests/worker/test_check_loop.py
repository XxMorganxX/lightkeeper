"""A plan check through the claim loop (SPEC, Research, plans and checks): a worktree at the base branch
with no branch, the plan's runs merged with git's object commands, a sandboxed run that answers
with the check report, the worker's own merge conflicts added to it, outcome `check`, nothing
committed, pushed or opened, and the worktree removed at once."""

from __future__ import annotations

import os

import json

from tests.worker import fake_claude
from tests.worker.helpers import git
from tests.worker.test_loop import JOB, LoopTestCase, calls_named
from worker import config as worker_config
from worker import plan_check
from worker.service_client import ServiceError

RUN_1, RUN_2, RUN_3 = ("lightkeeper/jb_aaaaaaaaaaa%d-1" % number for number in (1, 2, 3))
ANSWER = {
    "summary": "Ran the tests of both runs.",
    "runs": [{"block": 1, "criteria": [{"criterion": 1, "result": "met", "evidence": "GREETING says hello."}],
              "alerts": []},
             {"block": 2, "criteria": [{"criterion": 1, "result": "unmet", "evidence": "No FAREWELL file."}],
              "alerts": [{"level": "note", "what": "A new file at the top level."}]}],
    "conflicts": [],
}


class CheckLoopTestCase(LoopTestCase):
    def setUp(self):
        super().setUp()
        self.base = git(["rev-parse", "HEAD"], cwd=self.seed)
        self.worktree = self.worktrees / ("%s-1" % JOB)
        self.sha_1 = self.run_branch(RUN_1, "GREETING", "hello\n")
        self.sha_2 = self.run_branch(RUN_2, "FAREWELL", "bye\n")
        self.scenario(structured_output=ANSWER, shell=["echo scratch > scratch.txt"])
        self.build()
        self.service.check_order = self.order((1, RUN_1, self.sha_1), (2, RUN_2, self.sha_2))

    def run_branch(self, branch, filename, text):
        """A run's branch on origin, one commit on top of main, as a coding run would leave it."""
        git(["checkout", "-B", "run", self.base], cwd=self.seed)
        (self.seed / filename).write_text(text)
        git(["add", filename], cwd=self.seed)
        git(["commit", "-m", "run: " + filename], cwd=self.seed)
        git(["push", "origin", "HEAD:refs/heads/" + branch], cwd=self.seed)
        return git(["rev-parse", "HEAD"], cwd=self.seed)

    def order(self, *runs):
        return {"report_sha256": "ab" * 32, "base_branch": None, "targets": [
            {"block": block, "job": "jb_aaaaaaaaaaa%d" % block, "branch": branch, "head_repo": None, "head_sha": sha,
             "pr_url": None, "title": "Run %d" % block, "done_when": ["Criterion of run %d" % block],
             "leaves_alone": "Everything else.", "touches": ["A file"], "risk": "Low.",
             "blast_radius": {"level": "narrow", "why": "One file."}} for block, branch, sha in runs]}

    def queue_check(self):
        return self.queue_job(kind="check", title="Check the plan: greetings", prompt="Check the plan.",
                              parent_job="jb_bbbbbbbbbbbb", task_ref=None)

    def assert_nothing_landed(self):
        self.assertEqual(self.origin_branch_sha(), "")
        self.assertEqual((self.prs.created, self.prs.comments), ([], []))
        for kind in ("worker.pushed", "worker.committed_leftovers", "worker.pr_created"):
            self.assertEqual(self.service.events_of(kind), [])
        self.assertFalse(self.worktree.exists(), "the check's worktree is still there")
        for clone in (self.clone, self.root / "repos" / "octo" / "demo"):
            self.assertEqual(len(git(["worktree", "list", "--porcelain"], cwd=clone).split("\n\n")), 1)


class CheckHappyPathTests(CheckLoopTestCase):
    def test_the_answer_is_uploaded_and_reported_as_check_with_nothing_landed(self):
        self.queue_check()
        self.assertTrue(self.worker.run_once())
        stored = self.service.check_reports[(JOB, 1)]
        self.assertEqual(stored["report"], dict(ANSWER, merge_conflicts=[]))
        report = self.report()
        self.assertEqual((report["outcome"], "head_sha" in report), ("check", False))
        self.assertEqual(self.service.jobs[JOB]["status"], "checked")
        self.assertEqual(self.service.events_of("worker.error"), [])
        self.assertLess(calls_named(self.service, "put_check_report")[0], calls_named(self.service, "report")[0])
        self.assertEqual(self.service.events_of("worker.check_report_uploaded")[0]["detail"]["verdict"], "fail")
        self.assert_nothing_landed()

    def test_the_run_starts_at_the_base_branch_with_the_coding_tools_and_the_check_schema(self):
        self.scenario(structured_output=ANSWER, shell=["git rev-parse HEAD > head.txt; cp head.txt %s" % (
            self.root / "head.txt")])
        self.queue_check()
        self.worker.run_once()
        call = fake_claude.calls(self.bin)[0]
        argv = call["argv"]
        self.assertEqual(call["cwd"], str(self.worktree))
        self.assertEqual((self.root / "head.txt").read_text().strip(), self.base)
        self.assertEqual(argv[argv.index("--tools") + 1], ",".join(self.config["work_tools"]))
        self.assertEqual(argv[argv.index("--model") + 1], self.config["check_model"])
        self.assertEqual(json.loads(argv[argv.index("--json-schema") + 1]), self.config["check_report_schema"])
        self.assertNotIn("merge_conflicts", self.config["check_report_schema"]["properties"])

    def test_the_work_order_names_each_commit_its_criteria_and_the_combined_commit(self):
        self.queue_check()
        # The combined commit is in the check's own clone, which goes with the check: look before that.
        remove, seen = self.worker.remove_run, {}

        def look_first(folder, meta, reason):
            own, combined = meta["worktree_record"]["clone"], meta["check_combined"]
            seen.update(files=git(["ls-tree", "--name-only", combined], cwd=own).split(),
                        branches=git(["branch", "--contains", combined], cwd=own), own=own)
            return remove(folder, meta, reason)
        self.worker.remove_run = look_first
        self.worker.run_once()
        prompt = fake_claude.calls(self.bin)[0]["stdin"]
        merged = self.service.events_of("worker.plan_merged")[0]["detail"]
        self.assertEqual((merged["merged"], merged["conflicts"]), ([1, 2], []))
        for text in (self.sha_1, self.sha_2, "1. Criterion of run 1", "1. Criterion of run 2", "Everything else.",
                     merged["combined"], str(self.worktree), "prove that it is NOT met", "Do not fix anything"):
            self.assertIn(text, prompt)
        # The combined commit holds both runs' files and no ref points at it.
        files = seen["files"]
        self.assertEqual(sorted(files), ["FAREWELL", "GREETING", "README.md"])
        self.assertEqual(seen["branches"], "")
        self.assertFalse(os.path.exists(seen["own"]))

    def test_runs_that_do_not_merge_are_reported_by_the_worker_whatever_the_run_answers(self):
        sha_3 = self.run_branch(RUN_3, "GREETING", "good day\n")
        self.service.check_order = self.order((1, RUN_1, self.sha_1), (2, RUN_2, self.sha_2), (3, RUN_3, sha_3))
        answer = dict(ANSWER, runs=ANSWER["runs"] + [
            {"block": 3, "criteria": [{"criterion": 1, "result": "met", "evidence": "It says good day."}], "alerts": []}],
            merge_conflicts=[])
        self.scenario(structured_output=answer)
        self.queue_check()
        self.worker.run_once()
        conflicts = [{"block": 3, "files": ["GREETING"]}]
        self.assertEqual(self.service.check_reports[(JOB, 1)]["report"]["merge_conflicts"], conflicts)
        merged = self.service.events_of("worker.plan_merged")[0]["detail"]
        self.assertEqual((merged["merged"], merged["conflicts"]), ([1, 2], conflicts))
        self.assertIn("run 3 (GREETING)", fake_claude.calls(self.bin)[0]["stdin"])

    def test_the_hook_gives_a_check_a_coding_runs_policy(self):
        self.scenario(structured_output=ANSWER, tool_calls=[
            {"tool_name": "Bash", "tool_input": {"command": "git checkout --detach %s" % self.sha_1}},
            {"tool_name": "Bash", "tool_input": {"command": "git push origin HEAD"}}])
        self.queue_check()
        self.worker.run_once()
        denied = self.service.events_of("tool.denied")
        self.assertEqual(len(denied), 1, denied)
        self.assertIn("git push", denied[0]["detail"]["input"])
        self.assertEqual(self.report()["outcome"], "check")


class CheckFailureTests(CheckLoopTestCase):
    def test_a_commit_that_is_not_on_the_remote_fails_the_check(self):
        self.service.check_order = self.order((1, RUN_1, self.sha_1), (2, RUN_2, "f" * 40))
        self.queue_check()
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("run 2", report["note"])
        self.assertEqual(fake_claude.calls(self.bin), [])
        self.assert_nothing_landed()

    def test_an_order_the_worker_cannot_read_fails_the_check_before_any_git(self):
        for order in (None, {"targets": []}, self.order((1, "main", self.sha_1)),
                      self.order((1, RUN_1, "not-a-sha")), self.order((1, RUN_1, self.sha_1), (1, RUN_2, self.sha_2))):
            self.assertIsNone(plan_check.valid_targets(order))
        self.service.check_order = {"targets": []}
        self.queue_check()
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertFalse(self.worktree.exists())

    def test_no_structured_answer_fails_the_check(self):
        self.scenario()
        self.queue_check()
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("no report", report["note"])
        self.assert_nothing_landed()

    def test_a_refused_report_fails_the_check_with_the_services_reason(self):
        self.service.check_report_error = ServiceError(400, "invalid_field", "runs[0].criteria does not answer criterion 2")
        self.queue_check()
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("does not answer criterion 2", report["note"])
        self.assert_nothing_landed()

    def test_a_report_the_service_could_not_take_is_sent_again_before_the_next_claim(self):
        self.service.unreachable_calls = {"put_check_report"}
        self.queue_check()
        self.worker.run_once()
        self.assertEqual(self.service.reports, [])
        self.service.unreachable_calls = set()
        self.assertTrue(self.worker.send_pending_reports())
        self.assertEqual(self.report()["outcome"], "check")
        self.assertEqual(self.service.jobs[JOB]["status"], "checked")

    def test_a_check_job_is_never_resumed(self):
        job = self.service.add_job(dict(self.queue_check()))
        self.service.claims.clear()
        self.service.offer(job["id"], resume=True, feedback="again")
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertEqual(fake_claude.calls(self.bin), [])


class CheckConfigTests(CheckLoopTestCase):
    def test_the_shipped_schema_must_keep_the_fields_the_service_checks(self):
        values = json.loads(json.dumps(worker_config.load_worker_config().values))
        values["check_report_schema"]["properties"]["verdict"] = {"type": "string"}
        values["check_report_schema"]["required"].append("verdict")
        with self.assertRaises(worker_config.ConfigError):
            worker_config.check_plan_check_config(values)


class GraphCheckTests(CheckLoopTestCase):
    def test_combined_check_receives_shared_criteria(self):
        from tests.worker.test_graph_runner import script
        self.service.check_order.update(shared_checks=["Check them together"])
        answer = dict(ANSWER, shared_results=[dict(criterion=1, result="unverified", evidence="missing")])
        script(self, [("check", answer), ("check_report", None)])
        self.queue_job(kind="check", graph_version=1, task_ref=None)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "check")
        self.assertEqual(self.service.check_reports[(JOB, 1)]["report"], dict(answer, merge_conflicts=[]))
        self.assertIn("Check them together", fake_claude.calls(self.bin)[0]["stdin"])
        self.assert_nothing_landed()
