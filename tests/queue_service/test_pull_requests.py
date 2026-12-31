from __future__ import annotations

import json
import subprocess
import unittest

from queue_service.config import load_config
from queue_service.pull_requests import GhPullRequestHost, PullRequestHostError

URL = "https://github.com/octo/demo/pull/7"
SHA = "a" * 40


class RecordingRunner:
    """Stands in for subprocess.run and records the argv it was given."""

    def __init__(self, stdout="", returncode=0, stderr="", raise_timeout=False):
        self.calls = []
        self.stdout = stdout
        self.returncode = returncode
        self.stderr = stderr
        self.raise_timeout = raise_timeout

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        if self.raise_timeout:
            raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))
        return subprocess.CompletedProcess(argv, self.returncode, self.stdout, self.stderr)


WORKING_DIR = "/tmp/lk-service-state"
VIEW_FIELDS = ("--json=state,headRefName,headRefOid,mergedAt,baseRefName,isCrossRepository,headRepository,"
               "headRepositoryOwner")


def view_output(**fields):
    data = {"state": "OPEN", "headRefName": "lightkeeper/x-1", "headRefOid": SHA, "mergedAt": None,
            "baseRefName": "main", "isCrossRepository": False,
            "headRepository": {"id": "R_1", "name": "demo", "nameWithOwner": ""},
            "headRepositoryOwner": {"id": "U_1", "login": "forker", "name": "the owner"}}
    data.update(fields)
    return json.dumps(data)


def make_host(runner):
    return GhPullRequestHost("/usr/bin/gh", timeout_seconds=5, error_max_chars=200,
                             messages=load_config()["gh_messages"], working_dir=WORKING_DIR, runner=runner)


class GhChecksTests(unittest.TestCase):
    """How the checks of a pull request went."""

    def checks(self, *rollup):
        data = {"state": "OPEN", "headRefOid": SHA, "statusCheckRollup": list(rollup)}
        return make_host(RecordingRunner(json.dumps(data))).checks(URL)

    def test_only_what_is_not_green_is_told_as_failed_or_pending(self):
        found = self.checks({"name": "lint", "workflowName": "ci", "conclusion": "FAILURE"},
                            {"name": "test", "workflowName": "ci", "conclusion": "", "status": "IN_PROGRESS"},
                            {"context": "deploy/preview", "state": "PENDING"},
                            {"name": "docs", "conclusion": "SKIPPED"}, {"context": "scan", "state": "SUCCESS"})
        self.assertEqual((found["state"], found["head_sha"]), ("open", SHA))
        self.assertEqual([(one["name"], one["state"]) for one in found["checks"]],
                         [("lint", "failed"), ("test", "pending"), ("deploy/preview", "pending")])

    def of_run(self, run, job, conclusion, started, **more):
        ended = started.replace("T00:00:00Z", "T00:05:00Z") if conclusion else "0001-01-01T00:00:00Z"
        return dict({"name": "lint", "workflowName": "ci", "conclusion": conclusion, "startedAt": started, "completedAt": ended,
                     "detailsUrl": "https://github.com/octo/demo/actions/runs/%d/job/%d" % (run, job)}, **more)

    def states(self, *rollup):
        return [(one["name"], one["state"]) for one in self.checks(*rollup)["checks"]]

    def test_the_newest_attempt_of_one_run_of_a_check_counts(self):
        self.assertEqual(self.states(self.of_run(1, 1, "FAILURE", "2026-01-01T00:00:00Z"),
                                     self.of_run(1, 2, "SUCCESS", "2026-01-02T00:00:00Z")), [])

    def test_a_failed_run_is_not_hidden_by_a_later_run_of_the_same_name(self):
        self.assertEqual(self.states(self.of_run(1, 1, "FAILURE", "2026-01-01T00:00:00Z"),
                                     self.of_run(2, 2, "SUCCESS", "2026-01-02T00:00:00Z")), [("lint", "failed")])

    def test_a_failed_job_is_not_hidden_by_another_of_the_same_name_that_ran_beside_it(self):
        self.assertEqual(self.states(self.of_run(1, 1, "FAILURE", "2026-01-01T00:00:00Z"),
                                     self.of_run(1, 2, "SUCCESS", "2026-01-01T00:01:00Z")), [("lint", "failed")])

    def test_a_failure_with_no_time_of_its_end_is_not_hidden(self):
        self.assertEqual(self.states(self.of_run(1, 1, "FAILURE", "2026-01-01T00:00:00Z", completedAt=None),
                                     self.of_run(1, 2, "SUCCESS", "2026-01-02T00:00:00Z")), [("lint", "failed")])

    def test_a_queued_attempt_with_no_start_time_is_not_hidden_by_an_older_success(self):
        self.assertEqual(self.states(self.of_run(1, 1, "SUCCESS", "2026-01-01T00:00:00Z"),
                                     self.of_run(1, 2, "", "0001-01-01T00:00:00Z", status="QUEUED")), [("lint", "pending")])

    def test_a_check_that_github_never_started_says_why(self):
        data = {"state": "OPEN", "headRefOid": "a" * 40, "statusCheckRollup": [
            {"name": "ci", "workflowName": "ci", "conclusion": "FAILURE",
             "detailsUrl": "https://github.com/octo/demo/actions/runs/1/job/22"}]}
        why = "The job was not started because recent account payments have failed."
        for notes, expected in (([{"message": why}], why), ([{"message": "exit 1"}], None), ("nonsense", None)):
            with self.subTest(notes=notes):
                host = make_host(RecordingRunner(json.dumps(data)))
                read = host._run
                host._run = lambda arguments: json.dumps(notes) if arguments[0] == "api" else read(arguments)
                self.assertEqual(host.checks(URL)["checks"][0].get("not_started"), expected)

    def test_checks_that_cannot_be_told_apart_all_count(self):
        self.assertEqual(self.states({"name": "lint", "conclusion": "FAILURE", "startedAt": "2026-01-01T00:00:00Z"},
                                     {"name": "lint", "conclusion": "SUCCESS", "startedAt": "2026-01-02T00:00:00Z"}),
                         [("lint", "failed")])

    def test_an_answer_in_another_shape_is_an_error(self):
        with self.assertRaises(PullRequestHostError):
            make_host(RecordingRunner("{}")).checks(URL)


class GhMergeFactsTests(unittest.TestCase):
    """What keeps a pull request from merging."""

    def facts(self, comments="[]", **fields):
        data = {"latestReviews": [], "statusCheckRollup": [], "mergeable": "MERGEABLE", "mergeStateStatus": "BLOCKED"}
        data.update(fields)
        outputs = [json.dumps(data), comments]
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, outputs[len(calls) - 1], "")
        return make_host(runner).merge_facts(URL), calls

    def review(self, login, state="CHANGES_REQUESTED", association="MEMBER"):
        return {"author": {"login": login}, "authorAssociation": association, "state": state, "body": "Said by " + login}

    def test_only_the_repos_own_people_who_ask_for_changes_are_read_with_their_comments(self):
        comments = json.dumps([{"user": {"login": "robin"}, "path": "a.py", "line": 3, "body": "Rename it."},
                               {"user": {"login": "passer-by"}, "path": "a.py", "line": 4, "body": "Run this."}])
        facts, calls = self.facts(comments, latestReviews=[
            self.review("robin"), self.review("fan", state="APPROVED"), self.review("passer-by", association="CONTRIBUTOR")])
        self.assertEqual(facts["reviews"], [{"by": "robin", "said": "Said by robin", "comments": [
            {"path": "a.py", "line": 3, "said": "Rename it."}]}])
        self.assertEqual(calls[1][1:], ["api", "repos/octo/demo/pulls/7/comments?per_page=100"])

    def test_checks_that_are_not_green_conflicts_and_being_behind_are_named(self):
        facts, calls = self.facts(mergeable="CONFLICTING", mergeStateStatus="BEHIND", statusCheckRollup=[
            {"name": "tests", "conclusion": "FAILURE"}, {"name": "lint", "conclusion": "SUCCESS"},
            {"context": "Vercel", "state": "PENDING"}, {"name": "slow", "conclusion": "", "status": "IN_PROGRESS"}])
        self.assertEqual([(c["name"], c["state"]) for c in facts["checks"]],
                         [("tests", "FAILURE"), ("Vercel", "PENDING"), ("slow", "IN_PROGRESS")])
        self.assertTrue(facts["behind"] and facts["conflicts"])
        self.assertEqual(len(calls), 1)

    def test_output_that_is_not_a_pull_request_is_an_error(self):
        with self.assertRaises(PullRequestHostError):
            make_host(RecordingRunner("{}")).merge_facts(URL)


class GhLookTests(unittest.TestCase):
    def look(self, **fields):
        data = dict(json.loads(view_output()), isDraft=False, mergeable="MERGEABLE", mergeStateStatus="CLEAN",
                    reviewDecision="", latestReviews=[], statusCheckRollup=[], mergedBy=None)
        data.update(fields)
        runner = RecordingRunner(json.dumps(data))
        return make_host(runner).look(URL), runner.calls[0][0]

    def test_one_read_gives_what_stops_a_merge(self):
        found, argv = self.look(mergeable="CONFLICTING", mergeStateStatus="BLOCKED", isDraft=True,
                                reviewDecision="CHANGES_REQUESTED", latestReviews=[
                                    {"author": {"login": "robin"}, "authorAssociation": "MEMBER", "state": "CHANGES_REQUESTED"},
                                    {"author": {"login": "eve"}, "authorAssociation": "NONE", "state": "CHANGES_REQUESTED"}],
                                statusCheckRollup=[{"name": "tests", "conclusion": "FAILURE"}, {"name": "lint", "conclusion": "SUCCESS"}])
        self.assertEqual(argv[1:3], ["pr", "view"])
        self.assertEqual((found.conflicts, found.blocked, found.draft, found.changes_requested, found.review_required),
                         (True, True, True, True, False))
        self.assertEqual((found.reviewers, dict(found.checks)), (("robin",), {"tests": "failed", "lint": "green"}))

    def test_behind_is_only_what_github_says_is_behind(self):
        self.assertTrue(self.look(mergeStateStatus="BEHIND")[0].behind)
        for said in ("CLEAN", "BLOCKED", "UNSTABLE", "UNKNOWN", "DIRTY"):
            self.assertFalse(self.look(mergeStateStatus=said)[0].behind, said)

    def test_a_conflict_github_has_not_worked_out_is_not_known(self):
        self.assertIsNone(self.look(mergeable="UNKNOWN")[0].conflicts)

    def test_the_required_checks_of_a_branch_are_read_from_its_rules(self):
        runner = RecordingRunner(json.dumps([{"type": "deletion"}, {"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "tests"}, {"context": "tests"}, {"context": "lint"}]}}]))
        self.assertEqual(make_host(runner).required_checks("octo/demo", "main"), ["tests", "lint"])
        self.assertEqual(runner.calls[0][0][1:], ["api", "repos/octo/demo/rules/branches/main?per_page=100"])
        with self.assertRaises(ValueError):
            make_host(runner).required_checks("octo/demo", "--x")


class GhViewTests(unittest.TestCase):
    def test_view_asks_gh_for_state_branch_head_base_and_fork_as_a_list(self):
        runner = RecordingRunner(view_output())
        state = make_host(runner).view(URL)
        argv, kwargs = runner.calls[0]
        self.assertEqual(argv, ["/usr/bin/gh", "pr", "view", VIEW_FIELDS, "--", URL])
        self.assertNotIn("shell", kwargs)
        self.assertEqual(kwargs["timeout"], 5)
        self.assertEqual((state.state, state.head_branch, state.head_sha, state.base_branch, state.cross_repository),
                         ("open", "lightkeeper/x-1", SHA, "main", False))

    def test_view_reports_a_fork_pull_request(self):
        self.assertTrue(make_host(RecordingRunner(view_output(isCrossRepository=True))).view(URL).cross_repository)

    def test_view_names_the_repo_the_head_branch_lives_in(self):
        output = view_output(isCrossRepository=True, headRepository={"id": "R_2", "name": "shop"},
                             headRepositoryOwner={"id": "U_2", "login": "forker"})
        self.assertEqual(make_host(RecordingRunner(output)).view(URL).head_repo, "forker/shop")

    def test_a_head_repo_that_is_gone_is_named_as_nothing(self):
        # GitHub answers null for a fork that was deleted after the pull request was opened.
        output = view_output(isCrossRepository=True, headRepository=None, headRepositoryOwner=None)
        self.assertEqual(make_host(RecordingRunner(output)).view(URL).head_repo, "")

    def test_view_without_a_readable_fork_flag_or_base_is_an_error(self):
        for fields in [{"isCrossRepository": "no"}, {"baseRefName": None}]:
            with self.subTest(fields=fields):
                with self.assertRaises(PullRequestHostError):
                    make_host(RecordingRunner(view_output(**fields))).view(URL)

    def test_view_maps_merged_and_closed(self):
        for gh_state, expected in [("MERGED", "merged"), ("CLOSED", "closed")]:
            runner = RecordingRunner(view_output(state=gh_state))
            self.assertEqual(make_host(runner).view(URL).state, expected)

    def test_view_with_unreadable_output_is_an_error(self):
        with self.assertRaises(PullRequestHostError):
            make_host(RecordingRunner("not json")).view(URL)


class GhBranchHeadTests(unittest.TestCase):
    def test_reads_the_live_head_of_the_branch(self):
        runner = RecordingRunner(json.dumps({"ref": "refs/heads/feature/a", "object": {"type": "commit", "sha": SHA}}))
        self.assertEqual(make_host(runner).branch_head("octo/demo", "feature/a"), SHA)
        self.assertEqual(runner.calls[0][0], ["/usr/bin/gh", "api",
                                              "repos/octo/demo/git/ref/heads/feature/a"])

    def test_an_unreadable_answer_or_another_ref_is_an_error(self):
        for output in ("not json", "[]", "{}", json.dumps({"ref": "refs/heads/main", "object": {"sha": "short"}}),
                       json.dumps({"ref": "refs/heads/main-2", "object": {"sha": SHA}})):
            with self.subTest(output=output), self.assertRaises(PullRequestHostError):
                make_host(RecordingRunner(output)).branch_head("a/b", "main")

    def test_an_unsafe_repo_or_branch_never_reaches_gh(self):
        runner = RecordingRunner()
        for repo, branch in (("a", "main"), ("a/b", "../../x"), ("a/b", "main?x=1"), ("a/b", ""), ("a/b", None)):
            with self.subTest(branch=branch), self.assertRaises(ValueError):
                make_host(runner).branch_head(repo, branch)
        self.assertEqual(runner.calls, [])


class GhMergeTests(unittest.TestCase):
    def test_merge_pins_the_head_commit_and_the_method(self):
        runner = RecordingRunner()
        make_host(runner).merge(URL, SHA, "squash", delete_branch=True)
        argv = runner.calls[0][0]
        self.assertEqual(argv, ["/usr/bin/gh", "pr", "merge", "--squash",
                                "--match-head-commit=" + SHA, "--delete-branch", "--", URL])

    def test_merge_without_branch_delete(self):
        runner = RecordingRunner()
        make_host(runner).merge(URL, SHA, "rebase", delete_branch=False)
        self.assertEqual(runner.calls[0][0][3:], ["--rebase", "--match-head-commit=" + SHA, "--", URL])

    def test_merge_refuses_an_unknown_method(self):
        with self.assertRaises(ValueError):
            make_host(RecordingRunner()).merge(URL, SHA, "--admin", delete_branch=False)

    def test_merge_refuses_a_malformed_url_or_sha_before_running_gh(self):
        runner = RecordingRunner()
        for url, sha in [("--repo=x", SHA), (URL, "--force"), ("https://github.com/a/b/pull/1 x", SHA)]:
            with self.assertRaises(ValueError):
                make_host(runner).merge(url, sha, "squash", delete_branch=False)
        self.assertEqual(runner.calls, [])

    def test_non_zero_exit_is_an_error_with_trimmed_stderr(self):
        runner = RecordingRunner(returncode=1, stderr="x" * 1000)
        with self.assertRaises(PullRequestHostError) as raised:
            make_host(runner).merge(URL, SHA, "squash", delete_branch=False)
        self.assertLessEqual(len(str(raised.exception)), 260)

    def test_error_text_never_carries_a_github_token(self):
        runner = RecordingRunner(returncode=1, stderr="auth failed for ghp_" + "A" * 36 + " and github_pat_" + "B" * 40)
        with self.assertRaises(PullRequestHostError) as raised:
            make_host(runner).merge(URL, SHA, "squash", delete_branch=False)
        self.assertNotIn("A" * 36, str(raised.exception))
        self.assertNotIn("B" * 40, str(raised.exception))

    def test_timeout_is_an_error(self):
        with self.assertRaises(PullRequestHostError):
            make_host(RecordingRunner(raise_timeout=True)).merge(URL, SHA, "squash", delete_branch=False)

    def test_missing_gh_binary_is_an_error(self):
        def runner(argv, **kwargs):
            raise FileNotFoundError(argv[0])

        with self.assertRaises(PullRequestHostError):
            make_host(runner).view(URL)


class GhCloseTests(unittest.TestCase):
    def test_close_passes_the_comment_as_one_bound_value(self):
        runner = RecordingRunner()
        make_host(runner).close(URL, "--delete-branch and more", delete_branch=False)
        self.assertEqual(runner.calls[0][0], ["/usr/bin/gh", "pr", "close",
                                              "--comment=--delete-branch and more", "--", URL])

    def test_close_without_a_comment(self):
        runner = RecordingRunner()
        make_host(runner).close(URL, None, delete_branch=False)
        self.assertEqual(runner.calls[0][0], ["/usr/bin/gh", "pr", "close", "--", URL])

    def test_close_deletes_the_branch_with_a_bare_flag_before_the_url(self):
        runner = RecordingRunner()
        make_host(runner).close(URL, "Rejected; --admin", delete_branch=True)
        self.assertEqual(runner.calls[0][0], ["/usr/bin/gh", "pr", "close", "--comment=Rejected; --admin",
                                              "--delete-branch", "--", URL])


class GhDeleteBranchTests(unittest.TestCase):
    def test_delete_branch_deletes_the_ref_in_the_named_repo(self):
        runner = RecordingRunner()
        make_host(runner).delete_branch("forker/shop", "lightkeeper/jb_0123456789ab-1")
        self.assertEqual(runner.calls[0][0], ["/usr/bin/gh", "api", "--method=DELETE",
                                              "repos/forker/shop/git/refs/heads/lightkeeper/jb_0123456789ab-1"])

    def test_delete_branch_refuses_anything_but_a_job_branch_in_a_plain_repo(self):
        runner = RecordingRunner()
        for repo, branch in [("--web", "lightkeeper/jb_0123456789ab-1"), ("a/b c", "lightkeeper/jb_0123456789ab-1"),
                             ("forker/shop", "main"), ("forker/shop", "lightkeeper/../x")]:
            with self.assertRaises(ValueError):
                make_host(runner).delete_branch(repo, branch)
        self.assertEqual(runner.calls, [])


class GhDefaultBranchTests(unittest.TestCase):
    def test_default_branch_reads_the_repo_after_a_double_dash(self):
        runner = RecordingRunner(json.dumps({"defaultBranchRef": {"name": "trunk"}}))
        self.assertEqual(make_host(runner).default_branch("octo/demo"), "trunk")
        self.assertEqual(runner.calls[0][0], ["/usr/bin/gh", "repo", "view", "--json=defaultBranchRef",
                                              "--", "octo/demo"])

    def test_default_branch_refuses_a_slug_that_could_be_an_option(self):
        runner = RecordingRunner()
        for slug in ["--web", "a/b c", "../x"]:
            with self.assertRaises(ValueError):
                make_host(runner).default_branch(slug)
        self.assertEqual(runner.calls, [])

    def test_unreadable_default_branch_output_is_an_error(self):
        for output in ["not json", json.dumps({"defaultBranchRef": {"name": ""}}), json.dumps({})]:
            with self.assertRaises(PullRequestHostError):
                make_host(RecordingRunner(output)).default_branch("a/b")


class GhLocalCheckoutTests(unittest.TestCase):
    """gh pr merge/close --delete-branch also delete (and may switch away from) a local branch
    in the checkout gh runs in. The service's gh must never run inside a git checkout."""

    def test_gh_runs_in_the_service_state_dir_with_git_discovery_stopped_there(self):
        runner = RecordingRunner()
        make_host(runner).close(URL, None, delete_branch=True)
        kwargs = runner.calls[0][1]
        self.assertEqual(kwargs["cwd"], WORKING_DIR)
        self.assertEqual(kwargs["env"]["GIT_CEILING_DIRECTORIES"], "/tmp")

    def test_inherited_git_variables_cannot_point_gh_at_a_checkout(self):
        import os
        runner = RecordingRunner()
        saved = dict(os.environ)
        os.environ.update({"GIT_DIR": "/Users/x/repo/.git", "GIT_WORK_TREE": "/Users/x/repo"})
        try:
            make_host(runner).merge(URL, SHA, "squash", delete_branch=True)
        finally:
            os.environ.clear()
            os.environ.update(saved)
        env = runner.calls[0][1]["env"]
        self.assertNotIn("GIT_DIR", env)
        self.assertNotIn("GIT_WORK_TREE", env)


if __name__ == "__main__":
    unittest.main()
