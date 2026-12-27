"""One session for several pull requests that did not merge (SPEC, Results and delivery): the folder of
worktrees, what the session is told and may touch, and each pull request's new result, which stays here."""

from __future__ import annotations

import json

from tests.worker import fake_claude
from tests.worker.fakes import make_job
from tests.worker.helpers import git, make_origin_and_clone
from tests.worker.test_loop import BRANCH, IDENTITY, JOB, LoopTestCase, calls_named
from worker import bundles, policy, results
from worker.run_folder import RunFolder
from worker.service_client import ServiceError

A, B = "jb_aaaaaaaaaaaa", "jb_bbbbbbbbbbbb"


def entry(n, **fields):
    return dict({"n": n, "summary": "Put it right.", "change": "", "base_branch": "", "left": ""}, **fields)


class FixTestCase(LoopTestCase):
    def setUp(self):
        super().setUp()
        self.other_origin, self.other_clone, self.other_seed = make_origin_and_clone(self.root / "two", "octo/tools")
        self.build(folders=[self.clone, self.other_clone])
        self.sha_a = self.push(self.seed, A, "a.txt", "one\n")
        self.sha_b = self.push(self.other_seed, B, "b.txt", "two\n")
        self.parent = self.worktrees / ("%s-1" % JOB)
        for job, repo in ((A, "octo/demo"), (B, "octo/tools")):  # their own runs were on this machine
            folder = RunFolder.for_job(self.state_dir, job, 1)
            folder.create()
            folder.write_meta({"job_id": job, "attempt": 1, "round": 0, "cleaned_at": 1})

    def push(self, seed, job, name, text, base="main"):
        git(["checkout", "-q", "-B", "work", base], cwd=seed)
        (seed / name).parent.mkdir(parents=True, exist_ok=True)
        (seed / name).write_text(text)
        git(["add", "-A"], cwd=seed)
        git(["commit", "-qm", "work on " + name], cwd=seed)
        git(["push", "-q", "origin", "HEAD:refs/heads/lightkeeper/%s-1" % job], cwd=seed)
        sha = git(["rev-parse", "HEAD"], cwd=seed)
        git(["checkout", "-q", "main"], cwd=seed)
        return sha

    def move_main(self, seed, name, text):
        git(["checkout", "-q", "main"], cwd=seed)
        (seed / name).parent.mkdir(parents=True, exist_ok=True)
        (seed / name).write_text(text)
        git(["add", "-A"], cwd=seed)
        git(["commit", "-qm", "main moves"], cwd=seed)
        git(["push", "-q", "origin", "main"], cwd=seed)

    def target(self, n, job, repo, sha, **fields):
        return dict({"n": n, "job": job, "title": "Job %d" % n, "repo": repo, "branch": "lightkeeper/%s-1" % job,
                     "head_repo": None, "head_sha": sha, "attempt": 1, "round": 0, "base_branch": None, "reason": "1 review requesting changes",
                     "pr_url": "https://github.com/%s/pull/%d" % (repo, n), "facts": {}, "order": "Asked for %d." % n}, **fields)

    def queue_fix(self, *answers, first=None, second=None, **scenario):
        self.scenario(structured_output={"summary": "Looked at both.", "fixes": list(answers)}, **scenario)
        for job, repo in ((A, "octo/demo"), (B, "octo/tools")):
            self.service.add_job(make_job(job, repo=repo, status="pr_open", machine="buildbox"))
        return self.queue_job(kind="fix", title="Fix 2 merges", prompt="Robin asked for changes: rename it.", task_ref=None,
                              targets=[dict(self.target(1, A, "octo/demo", self.sha_a), **(first or {})),
                                       dict(self.target(2, B, "octo/tools", self.sha_b), **(second or {}))])

    def run_fix(self, *answers, **options):
        self.queue_fix(*answers, **options)
        self.assertTrue(self.worker.run_once())
        report = self.report()
        self.assertEqual(report["outcome"], "fix", report.get("note"))
        # Whatever came of it, nothing left this machine.
        self.assertEqual((self.head(self.origin, A), self.head(self.other_origin, B)), (self.sha_a, self.sha_b))
        self.assertEqual((self.prs.created, self.prs.comments, self.prs.bases), ([], [], []))
        return {one["job"]: one for one in report["fixes"]}

    def kept(self, job, clone, head):
        """The new result as its delivery will find it: in the folder of the job it belongs to."""
        folder = RunFolder.for_job(self.state_dir, job, 1)
        self.assertEqual(results.kept_result(folder.read_meta(), head)["head_sha"], head)
        return bundles.opened(self.worker.git, str(clone), folder.path, head)

    def head(self, origin, job):
        return git(["rev-parse", "refs/heads/lightkeeper/%s-1" % job], cwd=origin)


class OneSessionTests(FixTestCase):
    def test_one_session_changes_two_repos_and_each_job_gets_a_result_on_top_of_its_pull_request(self):
        done = self.run_fix(entry(1, change="Rename the greeting"), entry(2, change="Say more"),
                            shell=["echo better > 1-demo/a.txt", "echo longer > 2-tools/b.txt"])
        self.assertEqual(len(fake_claude.calls(self.bin)), 1)
        self.assertEqual({one["result"] for one in done.values()}, {"updated"})
        for clone, job, before, subject in ((self.clone, A, self.sha_a, "Rename the greeting"),
                                            (self.other_clone, B, self.sha_b, "Say more")):
            head = done[job]["head_sha"]
            with self.kept(job, clone, head) as copy:
                self.assertEqual(git(["log", "-1", "--format=%P|%s|%an|%ae", head], cwd=copy),
                                 "%s|%s|%s|%s" % (before, subject, IDENTITY["name"], IDENTITY["email"]))
            self.assertEqual(self.service.results[(job, head)]["summary"], "Put it right.")
        self.assertLess(calls_named(self.service, "put_result")[-1], calls_named(self.service, "report")[-1])

    def test_the_session_is_told_of_every_failure_and_where_it_is(self):
        self.run_fix(entry(1), entry(2), first={"facts": {"checks": [{"name": "tests", "state": "FAILURE"}]}})
        call = fake_claude.calls(self.bin)[0]
        self.assertEqual(call["cwd"], str(self.parent))
        self.assertIn(self.config["completion_prompt"], call["argv"][call["argv"].index("--append-system-prompt") + 1])
        for words in ("Robin asked for changes: rename it.", "Folder: 1-demo", "Folder: 2-tools", "- tests: FAILURE",
                      "Asked for 1.", "Asked for 2."):
            self.assertIn(words, call["stdin"])

    def test_the_folder_and_its_worktrees_are_gone_afterwards(self):
        self.run_fix(entry(1), entry(2))
        self.assertFalse(self.parent.exists())
        for clone in (self.clone, self.other_clone):
            self.assertEqual(git(["worktree", "list", "--porcelain"], cwd=clone).count("worktree "), 1)
        self.assertEqual(self.service.events_of("worker.error"), [])

    def test_nothing_changed_is_reported_with_what_is_left(self):
        done = self.run_fix(entry(1, left="Robin has to look again."), entry(2))
        self.assertEqual((done[A]["result"], done[A]["note"]), ("unchanged", "Robin has to look again."))

    def test_a_pull_request_the_session_did_not_answer_for_is_still_reported(self):
        done = self.run_fix(entry(1), shell=["echo stray > 2-tools/b.txt"])
        self.assertEqual(done[B]["result"], "unchanged")
        self.assertIn("did not say anything", done[B]["note"])
        self.assertNotIn((B, done[B]["head_sha"]), self.service.results)

    def test_two_answers_or_half_an_answer_for_one_pull_request_count_as_none(self):
        half = {key: value for key, value in entry(2).items() if key != "change"}
        for answers in ((entry(1), entry(2), entry(2)), (entry(1), half), (entry(1), entry(2, summary=" "))):
            with self.subTest(answers=answers):
                self.tearDown()
                self.setUp()
                done = self.run_fix(*answers, shell=["echo better > 1-demo/a.txt", "echo longer > 2-tools/b.txt"])
                self.assertEqual((done[A]["result"], done[B]["result"]), ("updated", "unchanged"))
                self.assertIn("did not say anything", done[B]["note"])


class IsolationTests(FixTestCase):
    def test_every_worktree_is_protected_as_a_runs_own_is(self):
        self.run_fix(entry(1), entry(2))
        settings = json.loads(RunFolder.for_job(self.state_dir, JOB, 1).settings_path.read_text())
        for name in ("1-demo", "2-tools"):
            for part in (".git", ".claude"):
                self.assertIn(str(self.parent / name / part), settings["sandbox"]["filesystem"]["denyWrite"])
                self.assertIn("Edit(/%s)" % (self.parent / name / part), settings["permissions"]["deny"])

    def test_the_hook_refuses_the_git_pointer_and_settings_of_each_worktree(self):
        def allowed(path, kind="fix"):
            return policy.decide({"tool_name": "Write", "tool_input": {"file_path": path}, "cwd": "/w"}, "/w",
                                 self.config, kind=kind).allowed
        self.assertTrue(allowed("/w/1-demo/a.txt"))
        for path in ("/w/1-demo/.git", "/w/2-tools/.claude/settings.json", "/w/1-demo/.GIT", "/elsewhere"):
            self.assertFalse(allowed(path), path)

    def test_a_ci_file_stops_that_pull_request_and_not_the_other(self):
        done = self.run_fix(entry(1), entry(2), shell=["mkdir -p 1-demo/.github/workflows",
                                                       "echo x > 1-demo/.github/workflows/ci.yml", "echo y > 2-tools/b.txt"])
        self.assertEqual((done[A]["result"], done[B]["result"]), ("unchanged", "updated"))
        self.assertIn("changed CI files", done[A]["note"])

    def test_a_changed_git_pointer_stops_that_pull_request(self):
        done = self.run_fix(entry(1), entry(2), shell=["echo 'gitdir: /tmp/x' > 1-demo/.git", "echo y > 2-tools/b.txt"])
        self.assertEqual((done[A]["result"], done[B]["result"]), ("unchanged", "updated"))

    def test_targets_that_are_not_sound_never_reach_git(self):
        for bad in ({"branch": "main"}, {"branch": "lightkeeper/%s-1" % B}, {"head_sha": "x"}, {"repo": "octo/none"},
                    {"pr_url": "https://github.com/octo/other/pull/1"}, {"base_branch": "--x"},
                    {"attempt": 2}, {"round": "0"}):
            self.service.jobs.clear()
            self.queue_fix(entry(1), entry(2), first=bad)
            self.worker.run_once()
            self.assertEqual(self.report()["outcome"], "failed", bad)
        self.assertEqual(fake_claude.calls(self.bin), [])

    def test_a_cancelled_fix_hands_nothing_in(self):
        self.service.renew_error = ServiceError(409, "not_this_machines_job", "cancelled")
        self.service.renew_error_only_while_running = True
        self.queue_fix(entry(1), entry(2), shell=["echo better > 1-demo/a.txt"], sleep_seconds=5)
        self.worker.run_once()
        self.assertEqual((self.service.reports, self.head(self.origin, A)), ([], self.sha_a))
        self.assertEqual(self.service.results, {})
        self.assertFalse(self.parent.exists())


class BaseTests(FixTestCase):
    def conflict(self):
        self.move_main(self.seed, "a.txt", "main's own\n")

    def test_a_conflict_is_left_in_the_files_and_its_resolution_is_a_merge(self):
        self.conflict()
        done = self.run_fix(entry(1, change="Merge main"), entry(2), shell=[
            "cp 1-demo/a.txt %s" % (self.root / "seen.txt"), "echo both > 1-demo/a.txt"])
        self.assertIn("<<<<<<< ", (self.root / "seen.txt").read_text())
        self.assertIn("- a.txt", fake_claude.calls(self.bin)[0]["stdin"])
        with self.kept(A, self.worker.repos.clone("octo/demo"), done[A]["head_sha"]) as copy:
            parents = git(["log", "-1", "--format=%P", done[A]["head_sha"]], cwd=copy).split()
        self.assertEqual(parents, [self.sha_a, git(["rev-parse", "main"], cwd=self.origin)])

    def test_conflict_marks_left_in_a_file_mean_there_is_no_result(self):
        self.conflict()
        done = self.run_fix(entry(1), entry(2))
        self.assertEqual(done[A]["result"], "unchanged")
        self.assertIn("a.txt", done[A]["note"])

    def test_a_branch_that_is_behind_gets_its_base_even_with_ci_changes_from_there(self):
        self.move_main(self.seed, ".github/workflows/ci.yml", "main's\n")
        done = self.run_fix(entry(1), entry(2), first={"facts": {"behind": True}})
        self.assertEqual(done[A]["result"], "updated", done[A]["note"])
        # What main brought is not part of the change that is shown.
        self.assertEqual([file["path"] for file in self.service.results[(A, done[A]["head_sha"])]["files"]], ["a.txt"])

    def test_the_base_a_reviewer_asked_for_is_part_of_the_new_result_when_it_exists(self):
        git(["push", "-q", "origin", "main:refs/heads/stage"], cwd=self.seed)
        done = self.run_fix(entry(1, base_branch="stage"), entry(2, base_branch="nowhere"))
        self.assertEqual((done[A]["result"], done[A]["base_branch"]), ("updated", "stage"))
        self.assertNotEqual(done[A]["head_sha"], self.sha_a)  # a commit nobody has accepted for that branch yet
        self.assertEqual(self.service.results[(A, done[A]["head_sha"])]["base_branch"], "stage")
        self.assertIn("meant for stage now, not main", done[A]["note"])
        self.assertEqual((done[B]["result"], done[B]["base_branch"]), ("unchanged", None))
        self.assertIn("nowhere", done[B]["note"])

    def test_a_pull_request_that_goes_into_another_branch_than_its_job_gets_a_result_for_the_jobs(self):
        done = self.run_fix(entry(1), entry(2), first={"facts": {"goes_into": "other"}})
        self.assertEqual((done[A]["result"], done[A]["base_branch"]), ("updated", "main"))


class AroundAFixTests(FixTestCase):
    def test_a_restart_after_a_result_was_made_reports_and_uploads_it(self):
        self.queue_fix(entry(1), entry(2), shell=["echo better > 1-demo/a.txt"])

        def die(*args, **kwargs):
            raise SystemExit(143)
        self.worker.upload_transcript = die
        with self.assertRaises(SystemExit):
            self.worker.run_once()
        self.assertEqual((self.service.reports, self.service.results), ([], {}))
        self.build(folders=[self.clone, self.other_clone])
        self.worker.run_once()
        done = {one["job"]: one for one in self.report()["fixes"]}
        self.assertEqual((done[A]["result"], done[B]["result"]), ("updated", "unchanged"))
        self.assertIn((A, done[A]["head_sha"]), self.service.results)

    def test_a_result_the_service_refuses_leaves_that_pull_request_as_it_was(self):
        self.service.result_error = ServiceError(409, "wrong_state", "no")
        done = self.run_fix(entry(1), entry(2), shell=["echo better > 1-demo/a.txt"])
        self.assertEqual((done[A]["result"], done[A]["head_sha"]), ("unchanged", None))
        self.assertIn("refused the result", done[A]["note"])

    def test_a_later_round_starts_from_what_somebody_added_to_the_pull_request(self):
        self.scenario(commit=True)
        self.queue_job()
        self.worker.run_once()
        self.deliver()
        clone = self.root / "elsewhere"
        git(["clone", "-q", "-b", BRANCH, str(self.origin), str(clone)])
        (clone / "fixed.txt").write_text("by somebody\n")
        git(["add", "-A"], cwd=clone)
        git(["commit", "-qm", "by hand"], cwd=clone)
        git(["push", "-q", "origin", BRANCH], cwd=clone)
        fixed = git(["rev-parse", "HEAD"], cwd=clone)
        self.service.jobs[JOB].update(head_sha=fixed, delivered_sha=fixed)
        self.another_round("One more thing.")
        report = self.report()
        self.assertEqual(report["outcome"], "ready", report["note"])
        self.assertEqual(self.commit(report["head_sha"], "%P").split()[0], fixed)


del LoopTestCase
