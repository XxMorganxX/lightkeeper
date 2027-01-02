"""The machine's part of following the branch: real git, a fake queue, and no session where none is needed."""
from tests.worker import fake_claude
from tests.worker.helpers import git, push_from_seed
from tests.worker.test_graph_runner import FINAL, IMPLEMENT, PASS, SUCCESS_3, UNDERSTOOD, script
from tests.worker.test_loop import JOB, LoopTestCase


class FinishedCase(LoopTestCase):
    def finished(self):
        self.turn = self.worker.runner.run_turn
        script(self, SUCCESS_3)
        self.queue_job(graph_version=3)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        return self.result_sha()

    def git_says(self, *args):
        return git(list(args), cwd=str(self.worktrees / (JOB + "-1")))


class RefreshRoundTests(FinishedCase):
    def round(self, steps, **edits):
        """The next round: what the service would carry over stands in the history of its first step."""
        self.before = len(fake_claude.calls(self.bin))
        self.worker.runner.run_turn = self.turn
        results = script(self, [("refresh", None)] + steps)
        asked = self.service.assignment

        def assignment(job_id):
            step = asked(job_id)
            for entry in step["history"]:
                if entry["node"] == "refresh":
                    entry.update(output=UNDERSTOOD, implementation=IMPLEMENT)
            return step
        self.service.assignment = assignment
        put = self.service.node_result
        self.service.node_result = lambda job_id, body: put(job_id, body) and assignment(job_id)
        self.service.send_back(JOB, "The branch moved")
        self.service.offer(JOB, resume=True, feedback="The branch moved")
        self.worker.run_once()
        return results

    def test_a_change_that_still_fits_is_put_on_the_branch_without_a_session(self):
        old = self.finished()
        push_from_seed(self.seed, "elsewhere.txt", "someone else's\n")
        results = self.round([("verify", PASS), ("finalize", FINAL), ("deliver", None)])
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        new = self.report()["head_sha"]
        self.assertNotEqual(new, old)
        self.assertEqual((results[0]["head_sha"], results[0]["conflicts"]), (new, []))
        self.assertEqual(len(fake_claude.calls(self.bin)) - self.before, 2)  # the two checks
        self.assertEqual(self.git_says("show", new + ":elsewhere.txt"), "someone else's")
        before, after = self.service.results[(JOB, old)], self.service.results[(JOB, new)]
        self.assertEqual([f["path"] for f in before["files"]], [f["path"] for f in after["files"]])
        self.assertEqual(before["diff"], after["diff"])
        self.assertNotEqual(before["base_sha"], after["base_sha"])

    def test_a_change_that_conflicts_goes_to_a_session(self):
        old = self.finished()
        name = self.service.results[(JOB, old)]["files"][0]["path"]
        push_from_seed(self.seed, name, "someone else's\n")
        results = self.round([("parked", None)])
        self.assertEqual((results[0]["head_sha"], results[0]["conflicts"]), (None, [name]))
        self.assertEqual(self.git_says("status", "--porcelain"), "")
        self.assertEqual(self.git_says("rev-parse", "HEAD"), old)

    def test_a_conflict_that_came_up_during_the_run_does_not_cost_the_work(self):
        script(self, SUCCESS_3)
        self.queue_job(graph_version=3)
        result = self.service.node_result

        def others_are_merged(job_id, body):
            if body["node"] == "verify":
                push_from_seed(self.seed, "change-first.txt", "someone else's\n")
            return result(job_id, body)
        self.service.node_result = others_are_merged
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        self.assertIn("worker.base_conflicts", self.service.kinds())


class BaseLookTests(FinishedCase):
    def look(self, filename):
        head = self.finished()
        made = self.service.results[(JOB, head)]
        if filename:
            push_from_seed(self.seed, filename if filename != "same" else made["files"][0]["path"], "someone else's\n")
        told = []
        self.service.base_looks = lambda: {"results": [dict(job_id=JOB, attempt=1, repo="octo/demo", head_sha=head,
                                                           base_branch="main", base_sha=made["base_sha"])]}
        self.service.base_conflicts = lambda job_id, sha: told.append((job_id, sha))
        self.worker.deliveries.base_looks.when_due()
        self.assertEqual(self.git_says("rev-parse", "HEAD"), head)
        return told == [(JOB, head)], told

    def test_only_a_conflict_is_told(self):
        for filename, conflicts in ((None, False), ("elsewhere.txt", False), ("same", True)):
            with self.subTest(filename=filename):
                self.tearDown()
                self.setUp()
                self.assertEqual(self.look(filename)[0], conflicts)

    def test_it_looks_now_and_then_and_an_older_service_is_no_trouble(self):
        from worker.service_client import ServiceError
        asked = []

        def unknown():
            asked.append(1)
            raise ServiceError(404, "not_found", "no such call")
        self.service.base_looks = unknown
        self.worker.deliveries.base_looks.when_due()
        self.worker.deliveries.base_looks.when_due()
        self.assertEqual(len(asked), 1)
