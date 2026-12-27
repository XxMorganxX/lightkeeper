"""Taking an accepted result out of this machine (SPEC, Results and delivery), and what a result is made of. No
real GitHub: a
bare repo on this disk stands in for it."""

from __future__ import annotations

import json
import os
import shutil
import threading
import unittest
from unittest import mock

from tests.worker.helpers import git, push_from_seed
from tests.worker.test_loop import BRANCH, JOB, LoopTestCase as _LoopTestCase, calls_named
from worker import bundles, results
from worker.pull_requests import PullRequestError
from worker.service_client import ServiceError, ServiceUnreachable


class DeliveryTestCase(_LoopTestCase):
    def setUp(self):
        super().setUp()
        self.build(network_retry_seconds=[0, 0])

    def result(self, **scenario):
        if scenario:
            self.scenario(**scenario)
        self.queue_job()
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        return self.result_sha()

    def try_to_deliver(self, how="pull_request"):
        self.service.accept(JOB, how)
        self.assertTrue(self.worker.deliveries.run_one())
        return self.service.delivery_reports[-1]

    def refused(self, problem, how="pull_request"):
        said = self.try_to_deliver(how)
        self.assertEqual((said["outcome"], said.get("problem")), ("failed", problem), said)
        self.assertTrue(said["reason"])
        self.assertEqual(self.service.jobs[JOB]["status"], "in_review")
        return said["reason"]

    def local_branch(self):
        return git(["rev-parse", "--verify", "--quiet", "refs/heads/" + BRANCH], cwd=self.clone, check=False)

    @property
    def worktree(self):
        return self.worktrees / ("%s-1" % JOB)


class TheAcceptedCommitTests(DeliveryTestCase):
    def test_a_run_that_wrecks_its_clone_afterwards_changes_nothing_about_what_is_delivered(self):
        head = self.result()
        (self.worktree / "change-first.txt").write_text("something else entirely\n")
        git(["add", "-A"], cwd=self.worktree)
        git(["-c", "user.name=A", "-c", "user.email=a@example.com", "commit", "-qm", "not what you read"], cwd=self.worktree)
        meta = self.folder().read_meta()
        for path in (self.worktree, meta["worktree_record"]["clone"]):
            shutil.rmtree(str(path), ignore_errors=True)
        self.assertEqual(self.deliver(), head)
        self.assertEqual(self.origin_branch_sha(), head)
        self.assertNotIn("something else", git(["log", "-p", "--all"], cwd=self.origin))

    def test_what_was_taken_out_again_and_the_agents_own_messages_never_leave(self):
        commit = "git add -A; git -c user.name=A -c user.email=a@example.com commit -qm '%s'"
        self.result(commit=False, shell=[
            "echo SESAME > key.txt; " + commit % "add the SESAME key", "git rm -q key.txt; echo fine > a.txt; " + commit % "hide SESAME"])
        self.deliver()
        self.assertEqual(git(["rev-list", "--count", "main.." + BRANCH], cwd=self.origin), "1")
        self.assertNotIn("SESAME", git(["log", "-p", "--all", "--format=%B"], cwd=self.origin))
        self.assertNotIn("SESAME", json.dumps(list(self.service.results.values())))
        # Not even as an object that no branch leads to.
        for line in git(["cat-file", "--batch-all-objects", "--batch-check"], cwd=self.origin).splitlines():
            sha, kind, _ = line.split()
            if kind != "tree":
                self.assertNotIn("SESAME", git(["cat-file", "-p", sha], cwd=self.origin))

    def test_a_kept_result_that_was_tampered_with_is_not_delivered(self):
        head = self.result()
        path = bundles.path_of(self.folder().path, head)
        os.chmod(str(path), 0o600)
        path.write_bytes(path.read_bytes()[:-40] + b"x" * 40)
        self.refused("result_missing")
        self.assertEqual(self.origin_branch_sha(), "")

    def test_a_result_that_is_gone_from_the_machine_says_so(self):
        head = self.result()
        bundles.path_of(self.folder().path, head).unlink()
        self.assertIn(head, self.refused("result_missing", "branch"))
        self.assertEqual(self.local_branch(), "")

    def test_an_order_that_is_not_for_exactly_this_job_is_refused(self):
        self.result()
        real = self.service.claim_delivery
        for change in ({"branch": "main"}, {"branch": "lightkeeper/jb_bbbbbbbbbbbb-1"}, {"head_sha": "main"}, {"base_sha": "a" * 40},
                       {"attempt": 2}, {"how": "email"}, {"base_branch": "--force"}, {"head_sha": "b" * 40}):
            with self.subTest(change=change):
                self.service.claim_delivery = lambda: {"delivery": dict(real()["delivery"], **change)}
                self.service.accept(JOB, "pull_request")
                with mock.patch.object(self.service, "report_delivery", return_value={}) as said:
                    self.worker.deliveries.run_one()
                self.assertEqual((said.call_args.args[1]["outcome"], said.call_args.args[1]["problem"]), ("failed", "result_missing"))
                self.service.jobs[JOB].update(status="in_review", lease_until=None)
        self.assertEqual((self.origin_branch_sha(), self.local_branch(), self.prs.created), ("", "", []))


class BranchTests(DeliveryTestCase):
    def test_the_branch_is_made_and_nothing_else_in_the_repo_changes(self):
        (self.clone / "README.md").write_text("being edited\n")
        before = git(["for-each-ref"], cwd=self.clone), git(["status", "--porcelain"], cwd=self.clone), git(["rev-parse", "HEAD"], cwd=self.clone)
        head = self.result()
        self.deliver("branch")
        self.assertEqual(self.local_branch(), head)
        refs = "\n".join(line for line in git(["for-each-ref"], cwd=self.clone).splitlines() if BRANCH not in line)
        self.assertEqual((refs, git(["status", "--porcelain"], cwd=self.clone), git(["rev-parse", "HEAD"], cwd=self.clone)), before)
        self.assertEqual((self.origin_branch_sha(), self.prs.created), ("", []))
        self.assertEqual(self.service.delivery_reports[-1]["where"], str(self.clone))

    def test_no_hook_of_the_person_runs(self):
        marker = self.root / "hook-ran"
        for name in ("pre-receive", "update", "post-update", "reference-transaction", "pre-push"):
            hook = self.clone / ".git" / "hooks" / name
            hook.parent.mkdir(exist_ok=True)
            hook.write_text("#!/bin/sh\ntouch '%s'\n" % marker)
            hook.chmod(0o755)
        self.result()
        self.deliver("branch")
        self.assertFalse(marker.exists())

    def test_a_branch_with_other_work_on_it_is_never_overwritten(self):
        self.result()
        git(["branch", BRANCH, "main"], cwd=self.clone)
        theirs = self.local_branch()
        self.assertIn("other work", self.refused("branch_taken", "branch"))
        self.assertEqual(self.local_branch(), theirs)

    def test_a_delivery_whose_answer_was_lost_finds_its_branch_there(self):
        head = self.result()
        with mock.patch.object(self.service, "report_delivery", side_effect=ServiceUnreachable("gone")):
            self.service.accept(JOB, "branch")
            self.worker.deliveries.run_one()
        self.service.jobs[JOB]["lease_until"] = None  # it ran out
        self.assertTrue(self.worker.deliveries.run_one())
        self.assertEqual((self.service.jobs[JOB]["status"], self.local_branch()), ("delivered", head))


class PullRequestTests(DeliveryTestCase):
    def lost(self, name):
        """The step happens, and its answer does not come."""
        real = getattr(self.prs, name)

        def once(*given, **named):
            setattr(self.prs, name, real)
            real(*given, **named)
            raise PullRequestError("could not run gh: connection reset")
        return mock.patch.object(self.prs, name, once)

    def test_a_pull_request_that_was_opened_without_an_answer_is_not_opened_twice(self):
        head = self.result()
        with self.lost("create"), mock.patch.object(self.prs, "find", side_effect=[None, "https://github.com/octo/demo/pull/7"]) as find:
            self.deliver()
        self.assertEqual((len(self.prs.created), find.call_args.args[-1]), (1, head))
        self.assertEqual(self.service.jobs[JOB]["pr_url"], "https://github.com/octo/demo/pull/7")

    def test_a_worker_that_ends_after_the_push_or_after_opening_goes_on_from_there(self):
        for name in ("create", "report_delivery"):
            with self.subTest(after=name):
                self.tearDown()
                self.setUp()
                head = self.result()
                target = self.prs if name == "create" else self.service
                self.service.accept(JOB, "pull_request")
                with mock.patch.object(target, name, side_effect=SystemExit), self.assertRaises(SystemExit):
                    self.worker.deliveries.run_one()
                self.assertEqual(self.origin_branch_sha(), head)
                self.build()
                self.service.jobs[JOB]["lease_until"] = None  # it ran out
                there = self.prs.created and "https://github.com/octo/demo/pull/7"
                with mock.patch.object(self.prs, "find", return_value=there or None):
                    self.assertTrue(self.worker.deliveries.run_one())
                self.assertEqual((self.service.jobs[JOB]["status"], len(self.prs.created)), ("pr_open", 1))

    def test_the_comment_on_a_later_result_is_made_once(self):
        self.result()
        self.deliver()
        self.another_round("More.")
        with mock.patch.object(self.service, "report_delivery", side_effect=ServiceUnreachable("gone")):
            self.service.accept(JOB)
            self.worker.deliveries.run_one()
        self.service.jobs[JOB]["lease_until"] = None
        self.worker.deliveries.run_one()
        self.assertEqual((self.service.jobs[JOB]["status"], len(self.prs.comments), len(self.prs.created)), ("pr_open", 1, 1))

    def test_a_comment_that_fails_does_not_fail_the_delivery(self):
        self.result()
        self.deliver()
        self.another_round("More.")
        with mock.patch.object(self.prs, "comment", side_effect=PullRequestError("no")):
            self.assertEqual(self.deliver(), self.origin_branch_sha())

    def test_the_branch_a_result_is_meant_for_is_set_on_the_pull_request(self):
        self.result()
        self.deliver()
        self.another_round("Into stage.")
        self.service.results[(JOB, self.service.jobs[JOB]["head_sha"])]["base_branch"] = "stage"
        self.deliver()
        self.assertEqual(self.prs.bases, [("https://github.com/octo/demo/pull/7", "stage")])

    def test_without_a_signed_in_gh_nothing_is_pushed(self):
        self.result()
        self.prs.signed_in = False
        self.refused("no_gh")
        self.assertEqual(self.origin_branch_sha(), "")

    def test_a_push_that_would_go_somewhere_else_is_refused(self):
        self.result()
        git(["config", "remote.origin.pushurl", "https://github.com/someone/else.git"], cwd=self.clone)
        self.refused("not_github")
        self.assertEqual(self.origin_branch_sha(), "")

    def test_other_work_on_the_branch_on_github_is_never_overwritten(self):
        self.result()
        git(["push", "-q", "origin", "main:refs/heads/" + BRANCH], cwd=self.seed)
        git(["checkout", "-qb", "theirs"], cwd=self.seed)
        push_from_seed(self.seed, "theirs.txt", "theirs\n")
        git(["push", "-q", "-f", "origin", "HEAD:refs/heads/" + BRANCH], cwd=self.seed)
        theirs = self.origin_branch_sha()
        self.refused("push_rejected")
        self.assertEqual((self.origin_branch_sha(), self.prs.created), (theirs, []))

    def test_a_pull_request_github_refuses_leaves_the_result_to_be_accepted_again(self):
        self.result()
        self.prs.fail_with = PullRequestError("gh pr create failed (1): no permission")
        self.assertIn("no permission", self.refused("pull_request_failed"))
        self.prs.fail_with = None
        self.deliver()
        self.assertEqual(self.service.jobs[JOB]["status"], "pr_open")

    def test_a_repo_that_is_no_longer_in_a_code_folder_is_named(self):
        self.result()
        shutil.move(str(self.clone), str(self.root / "elsewhere"))
        self.assertIn("octo/demo", self.refused("repo_gone"))


class LeaseTests(DeliveryTestCase):
    def test_a_delivery_that_is_no_longer_this_ones_stops_before_anything_leaves(self):
        self.build(lease_renew_seconds=0.05, network_retry_seconds=[])
        self.result()
        told, real = threading.Event(), bundles.opened

        def renew(job_id, head_sha):
            told.set()
            raise ServiceError(409, "wrong_state", "withdrawn")
        self.service.renew_delivery = renew

        def slow(*given):
            told.wait(10)
            threading.Event().wait(0.2)
            return real(*given)
        self.service.accept(JOB, "pull_request")
        with mock.patch.object(bundles, "opened", slow):
            self.worker.deliveries.run_one()
        self.assertEqual((self.service.delivery_reports, self.origin_branch_sha(), self.prs.created), ([], "", []))

    def test_the_lease_is_kept_while_it_works(self):
        self.build(lease_renew_seconds=0.05, network_retry_seconds=[])
        self.result()
        real = self.prs.create

        def slow(*given, **named):
            threading.Event().wait(0.5)
            return real(*given, **named)
        self.prs.create = slow
        self.deliver()
        self.assertGreater(len(calls_named(self.service, "renew_delivery")), 1)

    def test_a_service_that_does_not_answer_is_asked_again_and_said_once(self):
        self.service.unreachable = True
        with self.assertLogs("lightkeeper.worker", "WARNING") as logs:
            self.assertFalse(self.worker.deliveries.run_one())
            self.assertFalse(self.worker.deliveries.run_one())
        self.assertEqual(len(logs.output), 1)


class BesideTheLanesTests(DeliveryTestCase):
    def test_a_delivery_goes_out_while_the_only_place_is_busy(self):
        self.build(delivery_poll_seconds=0.05, poll_seconds=0.05, network_retry_seconds=[])
        head = self.result()
        gate = self.root / "go-on"
        other = "jb_cccccccccccc"
        self.scenario(commit=True, shell=["n=0; while [ ! -e %s ] && [ $n -lt 300 ]; do sleep 0.1; n=$((n+1)); done" % gate])
        self.service.add_job(dict(self.service.jobs[JOB], id=other, status="queued", machine=None, session_id=None, head_sha=None,
                                  branch="lightkeeper/%s-1" % other))
        self.service.offer(other)
        running = threading.Thread(target=self.worker.run_forever, daemon=True)
        running.start()
        try:
            self.wait_for(lambda: self.service.jobs[other]["status"] == "running")
            self.service.accept(JOB, "pull_request")
            self.wait_for(lambda: self.service.jobs[JOB]["status"] == "pr_open")
            self.assertEqual((self.service.jobs[other]["status"], self.origin_branch_sha()), ("running", head))
        finally:
            gate.write_text("")
            self.wait_for(lambda: self.service.jobs[other]["status"] != "running")
            self.worker.stop()
            running.join(30)

    def wait_for(self, true):
        for _ in range(600):
            if true():
                return
            threading.Event().wait(0.05)
        self.fail("it did not happen")


class ResultBodyTests(DeliveryTestCase):
    def test_a_file_that_runs_by_itself_is_marked_and_a_plain_one_is_not(self):
        for path, marked in (("a.txt", False), (".vscode/tasks.json", True), ("sub/.vscode/tasks.json", True), ("CLAUDE.md", True),
                             (".gitattributes", True), ("src/hooks/pre-commit", True), (".envrc", True), ("docs/claude.md.txt", False)):
            self.assertEqual(results.is_sensitive(self.config, path), marked, path)

    def test_a_diff_that_is_too_long_is_cut_and_says_so(self):
        self.build(diff_max_bytes=2000)
        head = self.result(commit=False, shell=["seq 1 5000 > long.txt"])
        body = self.service.results[(JOB, head)]
        self.assertTrue(body["diff_truncated"])
        self.assertLessEqual(len(body["diff"].encode()), 2000)
        self.assertEqual(body["files"], [{"path": "long.txt", "added": 5000, "removed": 0}])

    def test_a_result_always_fits_what_the_service_takes(self):
        from queue_service.config import load_config
        limit = load_config()["result_max_body_bytes"]
        head = self.result(commit=False, shell=[
            "for n in $(seq 1 2500); do echo x > a-file-with-quite-a-long-name-$n.txt; done",
            "/usr/bin/python3 -c \"open('odd.txt','w').write(chr(1) * 900000)\""])
        body = self.service.results[(JOB, head)]
        self.assertLessEqual(len(json.dumps(body).encode()), limit)
        self.assertEqual((len(body["files"]), body["diff_truncated"]), (2000, True))

    def test_text_that_is_not_utf_8_and_a_binary_file_are_shown_as_far_as_they_can_be(self):
        head = self.result(commit=False, shell=["printf 'caf\\351\\n' > latin.txt; printf 'a\\000b' > data.bin"])
        body = self.service.results[(JOB, head)]
        self.assertEqual({file["path"]: file["added"] for file in body["files"]}, {"latin.txt": 1, "data.bin": None})
        json.dumps(body).encode("utf-8")


if __name__ == "__main__":
    unittest.main()
