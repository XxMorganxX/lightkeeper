"""A merge that cannot work is known before the press (SPEC, Results and delivery)."""
from __future__ import annotations

import unittest

from queue_service import deliveries, results
from queue_service.errors import ServiceError
from tests.queue_service.support import REPO, SESSION_B, SHA_1, SHA_2, result_of
from tests.queue_service.test_fixes import ALL, REFUSED, FixTestCase


class WatchCase(FixTestCase):
    def setUp(self):
        super().setUp()
        self.slept = []
        self.jobs.sleep = self.slept.append

    def look(self, seconds=120):
        self.fx.clock.advance(seconds)
        return self.jobs.notice_merges()

    def now(self, job):
        return self.jobs.get_job(job["id"])

    def stops(self, job):
        return [one["kind"] for one in self.now(job)["merge_look"]["stops"]]

    def refused_merge(self, job, **body):
        with self.assertRaises(ServiceError) as caught:
            self.fx.press_merge(self.fx.approver, job["id"], body)
        self.assertEqual(self.host.calls_named("merge"), [])
        return caught.exception

    def items(self):
        return [item for item in self.jobs.attention()["items"] if item["kind"].startswith("merge")]

    def events_of(self, job, kind):
        return [event["detail"] for event in self.fx.events(job["id"]) if event["kind"] == kind]

    def open_one(self):
        return self.pull_request(1, SHA_1)


class StopTests(WatchCase):
    def test_a_job_not_looked_at_says_so_and_a_clean_one_has_no_stops(self):
        job = self.open_one()
        self.assertIsNone(self.now(job)["merge_look"])
        self.look()
        self.assertEqual(self.now(job)["merge_look"]["stops"], [])
        self.assertEqual(self.items(), [])

    def test_the_list_of_jobs_carries_the_look_as_one_job_does(self):
        job = self.open_one()
        self.look()
        listed, = [one for one in self.jobs.list_jobs() if one["id"] == job["id"]]
        self.assertEqual(listed["merge_look"], self.now(job)["merge_look"])

    def test_a_conflict_is_on_the_list_before_any_press_and_a_session_can_have_it(self):
        job = self.open_one()
        self.host.looks[job["pr_url"]] = {"conflicts": True}
        self.look()
        self.assertEqual(self.stops(job), ["conflicts"])
        item, = self.items()
        self.assertEqual((item["kind"], item["actions"], item["why"]), ("merge_stopped", ["fix", "open"], "It conflicts with main."))
        fix, = self.hand_over(job)["jobs"]
        self.assertEqual(fix["targets"][0]["reason"], "It conflicts with main.")
        self.assertEqual(self.items(), [])
        self.assertEqual(self.events_of(job, "job.merge_failed"), [])

    def test_a_stop_does_not_look_new_at_every_look(self):
        job = self.open_one()
        self.host.looks[job["pr_url"]] = {"conflicts": True}
        self.look()
        first, = self.items()
        self.look()
        again, = self.items()
        self.assertEqual((first["key"], first["at"]), (again["key"], again["at"]))

    def test_every_reason_it_is_blocked_is_named(self):
        job = self.open_one()
        self.host.required = ["build", "lint", "types", "docs"]
        self.host.looks[job["pr_url"]] = {
            "blocked": True, "changes_requested": True, "reviewers": ("ann",),
            "checks": (("build", "failed"), ("lint", "pending"), ("docs", "green"), ("preview", "failed"))}
        self.look()
        self.assertEqual([one["text"] for one in self.now(job)["merge_look"]["stops"]], [
            "ann asked for changes.", "Required checks failed: build.", "Required checks have not run on this commit: types.",
            "Required checks are still running: lint."])

    def test_checks_still_running_are_shown_and_are_not_on_the_list(self):
        job = self.open_one()
        self.host.required = ["build"]
        self.host.looks[job["pr_url"]] = {"blocked": True, "checks": (("build", "pending"),)}
        self.look()
        self.assertEqual((self.stops(job), self.items()), (["checks_pending"], []))

    def test_a_block_nobody_explains_is_still_said(self):
        job = self.open_one()
        self.host.looks[job["pr_url"]] = {"blocked": True}
        self.host.required_checks = lambda *_: (_ for _ in ()).throw(RuntimeError("HTTP 404"))
        self.look()
        self.assertEqual(self.stops(job), ["refused"])

    def test_a_pull_request_closed_on_github_can_be_rejected(self):
        job = self.open_one()
        self.host.add(job["pr_url"], job["branch"], SHA_1, state="closed")
        self.look()
        self.assertEqual((self.stops(job), self.items()[0]["actions"]), (["closed"], ["reject", "open"]))

    def test_accepting_a_branch_is_offered_only_when_nothing_else_stops_the_merge(self):
        job = self.open_one()
        self.host.add(job["pr_url"], job["branch"], SHA_1, base_branch="stage")
        self.look()
        self.assertEqual(self.items()[0]["actions"], ["accept_base", "fix", "open"])
        self.host.looks[job["pr_url"]] = {"draft": True}
        self.look()
        self.assertEqual((self.stops(job), self.items()[0]["actions"]), (["other_base", "draft"], ["fix", "open"]))

    def test_a_conflict_a_session_could_not_settle_is_yours(self):
        job = self.open_one()
        self.host.looks[job["pr_url"]] = {"conflicts": True}
        self.look()
        fix = self.running_fix(job)
        self.jobs.report(self.fx.buildbox, fix["id"], {"outcome": "fix", "fixes": [
            {"job": job["id"], "result": "unchanged", "head_sha": None, "base_branch": None, "note": "Both sides changed it."}]})
        self.look()
        self.assertEqual((self.items()[0]["what"], self.items()[0]["actions"]), ("It cannot merge, and a session cannot fix it.", ["open"]))

    def test_a_refusal_whose_cause_is_gone_leaves_the_list(self):
        job = self.open_one()
        self.jobs.config["fixes"]["automatic"] = False  # else a session has it, and it is not on the list
        self.host.looks[job["pr_url"]] = {"conflicts": True}
        self.refused_merge(job)
        self.assertEqual(len(self.items()), 1)
        self.host.looks.clear()
        self.look()
        self.assertEqual(self.items(), [])

    def test_a_refusal_no_look_can_explain_stays(self):
        job = self.open_one()
        self.fail_merge(job, "gh exited 1: something else")
        self.look()
        self.assertEqual([item["kind"] for item in self.items()], ["merge_failed"])

    def test_a_known_conflict_stays_while_github_works_it_out_again(self):
        job = self.open_one()
        self.host.looks[job["pr_url"]] = {"conflicts": True}
        self.look()
        self.host.looks[job["pr_url"]] = {"conflicts": None}
        self.look()
        self.assertEqual(self.stops(job), ["conflicts"])

    def test_only_the_first_answer_without_a_word_on_conflicts_asks_for_another_look(self):
        job = self.open_one()
        self.host.looks[job["pr_url"]] = {"conflicts": None}
        self.jobs.pull_request_news.clear()
        self.look()
        self.assertTrue(self.jobs.pull_request_news.is_set())
        self.jobs.pull_request_news.clear()
        self.look()
        self.assertFalse(self.jobs.pull_request_news.is_set())


class CostTests(WatchCase):
    def test_nothing_is_asked_without_a_signed_in_gh_and_an_old_look_is_dropped(self):
        job = self.open_one()
        self.host.looks[job["pr_url"]] = {"conflicts": True}
        self.look()
        self.host.signed_in = False
        self.jobs.host_ready.look()
        del self.host.calls[:]
        self.look()
        self.assertEqual((self.host.calls, self.stops(job)), ([], ["conflicts"]))
        self.look(seconds=4000)
        self.assertIsNone(self.now(job)["merge_look"])

    def test_a_look_only_reads(self):
        job = self.open_one()
        self.host.looks[job["pr_url"]] = {"blocked": True}
        del self.host.calls[:]
        self.look()
        self.assertEqual({call[0] for call in self.host.calls}, {"view", "default_branch", "required_checks"})


class MovedTests(WatchCase):
    def test_commits_no_run_made_are_written_on_the_job_and_merging_them_takes_a_reason(self):
        job = self.open_one()
        self.host.add(job["pr_url"], job["branch"], SHA_2)
        self.look()
        now = self.now(job)
        self.assertEqual((now["status"], now["head_sha"]), ("pr_open", SHA_2))
        self.assertIn("you have not accepted", now["note"])
        moved, = self.events_of(job, "job.head_moved")
        self.assertEqual(moved["found_by"], "merge_watch")
        self.assertEqual(self.refused_merge(job).code, "merge_needs_reason")
        concerns = self.jobs.merge_concerns(job["id"])["concerns"]
        self.assertEqual([one["kind"] for one in concerns], ["commits"])
        done = self.fx.press_merge(self.fx.approver, job["id"], {"merge_anyway": {
            "reason": "I read them.", "seen": [one["key"] for one in concerns]}})
        self.assertEqual(done["status"], "merged")

    def test_a_commit_pushed_a_moment_ago_is_left_where_it_is(self):
        """GitHub can answer with the commit before a push for some seconds."""
        job = self.open_one()
        self.host.add(job["pr_url"], job["branch"], SHA_2)
        self.look(seconds=5)
        self.assertEqual(self.now(job)["head_sha"], SHA_1)

    def test_a_pull_request_from_another_branch_or_repo_moves_nothing(self):
        job = self.open_one()
        for changes in ({"head_branch": "someone-elses"}, {"cross_repository": True, "head_repo": "eve/demo"}):
            with self.subTest(changes=changes):
                self.host.add(job["pr_url"], **dict({"head_branch": job["branch"], "head_sha": SHA_2}, **changes))
                self.look()
                self.assertEqual(self.now(job)["head_sha"], SHA_1)


class PressTests(WatchCase):
    def test_a_stop_refuses_in_words_without_calling_the_merge(self):
        self.jobs.config["fixes"]["automatic"] = False  # else the answer says too that a session is on it
        job = self.open_one()
        self.host.looks[job["pr_url"]] = {"conflicts": True}
        error = self.refused_merge(job)
        self.assertEqual((error.code, error.details["reason"]), ("merge_failed", "It conflicts with main."))
        self.assertEqual(self.events_of(job, "job.merge_failed")[0]["problem"], "conflicts")
        self.assertEqual(self.items()[0]["actions"], ["fix", "open"])

    def test_a_stop_is_said_before_a_reason_is_asked_for(self):
        job = self.open_one()
        self.host.not_green = {"lint": "failed"}
        self.host.looks[job["pr_url"]] = {"conflicts": True}
        self.assertEqual(self.refused_merge(job).code, "merge_failed")

    def test_a_look_that_cannot_be_made_does_not_stop_a_merge(self):
        job = self.open_one()
        self.host.fail_look_with = "gh exited 1: unknown field"
        self.assertEqual(self.fx.press_merge(self.fx.approver, job["id"])["status"], "merged")

    def test_it_waits_for_github_to_work_out_a_conflict(self):
        job, answers = self.open_one(), [None, True]
        real = self.host.look

        def look(url):
            self.host.looks[url] = {"conflicts": answers.pop(0) if answers else True}
            return real(url)
        self.host.look = look
        self.refused_merge(job)
        self.assertEqual(self.slept, [2])

    def test_a_reviewer_who_asks_for_changes_where_none_is_required_needs_a_reason(self):
        job, checks = self.open_one(), self.host.checks
        self.host.checks = lambda url: dict(checks(url), reviewers=["ann"])
        self.assertEqual(self.refused_merge(job).code, "merge_needs_reason")
        concerns = self.jobs.merge_concerns(job["id"])["concerns"]
        self.assertEqual([one["text"] for one in concerns], ["ann asked for changes."])

    def test_reading_the_concerns_reads_the_stops_as_they_are_now(self):
        job = self.open_one()
        self.look()
        self.host.looks[job["pr_url"]] = {"draft": True}
        self.assertEqual([one["kind"] for one in self.jobs.merge_concerns(job["id"])["stops"]], ["draft"])
        self.assertEqual(self.stops(job), ["draft"])


class BranchRuleTests(WatchCase):
    overrides = {"base_branches": {REPO: {"branch": "stage", "never": ["main"]}}}

    def open_one(self):
        self.host.default_branches[REPO.lower()] = "main"
        job = self.pull_request(1, SHA_1)
        self.host.add(job["pr_url"], job["branch"], SHA_1, base_branch="stage")
        return job

    def test_a_job_that_names_none_or_a_branch_never_used_goes_into_the_repos_branch(self):
        for asked, given in ((None, "stage"), ("main", "stage"), ("stage", "stage"), ("release-2", "release-2")):
            with self.subTest(asked=asked):
                job = self.fx.add_job(base_branch=asked)
                self.assertEqual(job["base_branch"], given)
                queued, = self.events_of(job, "job.enqueued")
                self.assertEqual((queued["base_branch"], queued.get("base_asked")), (given, asked if asked != given else None))

    def older(self, job):
        with self.fx.store.transaction() as db:
            db.execute("UPDATE jobs SET base_branch = 'main' WHERE id = ?", (job["id"],))
        return job

    def test_an_older_job_merged_on_github_into_the_repos_branch_is_settled(self):
        job = self.older(self.open_one())
        self.host.add(job["pr_url"], job["branch"], SHA_1, state="merged", base_branch="stage")
        self.look()
        self.assertEqual(self.now(job)["status"], "merged")

    def test_an_older_job_still_aimed_at_the_wrong_branch_is_stopped(self):
        job = self.older(self.open_one())
        self.host.add(job["pr_url"], job["branch"], SHA_1, base_branch="main")
        self.look()
        self.assertEqual(self.now(job)["merge_look"]["stops"][0]["text"], "It goes into main, not stage.")
        self.assertEqual(self.items()[0]["actions"], ["fix", "open"])  # main is never merged into, so it is not offered
        self.assertEqual(self.hand_over(job)["jobs"][0]["targets"][0]["base_branch"], "stage")

    def test_an_older_held_job_takes_the_rule_when_it_is_released(self):
        job = self.older(self.fx.add_job())
        self.assertEqual(self.jobs.release(self.fx.approver, job["id"])["base_branch"], "stage")
        self.assertEqual(self.events_of(job, "job.released")[0]["base_branch"], "stage")


class SilenceTests(WatchCase):
    def test_a_github_that_does_not_answer_is_one_item_after_a_while(self):
        self.open_one()
        self.look()
        self.host.fail_look_with = "gh exited 4: HTTP 401"
        self.look()
        self.assertEqual(self.items(), [])
        self.look(seconds=2000)
        item, = self.items()
        self.assertEqual((item["kind"], item["why"]), ("merge_watch_silent", "gh exited 4: HTTP 401"))
        self.host.fail_look_with = None
        self.look()
        self.assertEqual(self.items(), [])

    def test_one_that_cannot_be_read_does_not_hide_the_others(self):
        first, second = self.pull_request(1, SHA_1), self.pull_request(2, SHA_2)
        self.host.looks[second["pr_url"]] = {"conflicts": True}
        del self.host.pull_requests[first["pr_url"]]
        self.look()
        self.assertEqual(self.stops(second), ["conflicts"])


class NotAcceptedTests(WatchCase):
    """A commit that no run made and nobody pressed about is never recorded as merged as you accepted it."""

    def open_with_task(self):
        return self.pull_request(1, SHA_1, task_ref="ABC-1")

    def pushed(self, job):
        self.host.add(job["pr_url"], job["branch"], SHA_2)

    def merged_there(self, job):
        self.host.add(job["pr_url"], job["branch"], SHA_2, state="merged")
        self.look()

    def assert_not_taken_for_yours(self, job):
        self.assertEqual(self.now(job)["status"], "pr_open")
        self.assertEqual(self.events_of(job, "job.merged"), [])
        item, = self.items()
        self.assertEqual((item["what"], item["actions"]),
                         ("It was merged on GitHub, but not as you accepted it.", ["reject", "open"]))

    def test_commits_a_look_wrote_on_the_job_and_merged_on_github_are_not_yours(self):
        job = self.open_with_task()
        self.pushed(job)
        self.look()
        self.assertEqual(self.now(job)["head_sha"], SHA_2)
        self.merged_there(job)
        self.assert_not_taken_for_yours(job)
        self.look()  # and it is said once, however often it is looked at
        self.assertEqual(len(self.events_of(job, "job.merge_failed")), 1)

    def test_commits_a_refused_press_wrote_on_the_job_and_merged_on_github_are_not_yours(self):
        job = self.open_with_task()
        self.pushed(job)
        with self.assertRaises(ServiceError):
            self.fx.press_merge(self.fx.approver, job["id"])
        self.merged_there(job)
        self.assert_not_taken_for_yours(job)

    def test_after_a_refused_press_merging_the_new_commits_takes_a_reason(self):
        job = self.open_with_task()
        self.pushed(job)
        with self.assertRaises(ServiceError):
            self.fx.press_merge(self.fx.approver, job["id"])
        calls = len(self.host.calls_named("merge"))
        with self.assertRaises(ServiceError) as caught:
            self.fx.press_merge(self.fx.approver, job["id"])
        self.assertEqual(caught.exception.code, "merge_needs_reason")
        self.assertEqual(len(self.host.calls_named("merge")), calls)

    def test_commits_you_gave_a_reason_for_are_yours_when_merged_on_github(self):
        job = self.open_with_task()
        self.pushed(job)
        self.look()
        seen = [one["key"] for one in self.jobs.merge_concerns(job["id"])["concerns"]]
        self.host.fail_merge_with = REFUSED
        with self.assertRaises(ServiceError):
            self.fx.press_merge(self.fx.approver, job["id"], {"merge_anyway": {"reason": "I read them.", "seen": seen}})
        self.merged_there(job)
        self.assertEqual(self.now(job)["status"], "merged")

    def test_a_merge_with_other_commits_is_not_hidden_by_what_the_look_before_it_found(self):
        job = self.open_with_task()
        self.pushed(job)
        self.look(seconds=5)  # too soon to move the job, so the look keeps a stop
        self.assertEqual(self.stops(job), ["new_commits"])
        self.merged_there(job)
        self.assert_not_taken_for_yours(job)


class RunAgainTests(WatchCase):
    def checked(self, job):
        with self.fx.store.transaction() as db:
            db.execute("UPDATE jobs SET graph_version = 2 WHERE id = ?", (job["id"],))

    def test_running_again_keeps_a_branch_that_has_commits_the_job_did_not_make(self):
        job = self.open_one()
        self.checked(job)
        self.host.add(job["pr_url"], job["branch"], SHA_2)
        self.look()
        self.assertEqual(self.items()[0]["actions"], ["requeue", "open"])
        self.assertIn("stay on its branch", self.items()[0]["next"])
        self.jobs.requeue(self.fx.approver, job["id"])
        (_, _, _, delete_branch), = self.host.calls_named("close")
        self.assertFalse(delete_branch)

    def test_rejecting_keeps_that_branch_too(self):
        job = self.open_one()
        self.host.add(job["pr_url"], job["branch"], SHA_2)
        self.look()
        self.jobs.reject(self.fx.approver, job["id"], {})
        (_, _, _, delete_branch), = self.host.calls_named("close")
        self.assertFalse(delete_branch)

    def test_running_again_deletes_a_branch_that_holds_only_the_jobs_own_work(self):
        job = self.open_one()
        self.checked(job)
        self.host.looks[job["pr_url"]] = {"conflicts": True}
        self.look()
        self.jobs.requeue(self.fx.approver, job["id"])
        (_, _, _, delete_branch), = self.host.calls_named("close")
        self.assertTrue(delete_branch)


class OfferedWordsTests(WatchCase):
    """The words name only the presses that are there."""

    def other_base(self, checked=False):
        job = self.open_one()
        if checked:
            with self.fx.store.transaction() as db:
                db.execute("UPDATE jobs SET graph_version = 2 WHERE id = ?", (job["id"],))
        self.host.add(job["pr_url"], job["branch"], SHA_1, base_branch="release")
        return job

    def said(self):
        item, = self.items()
        return item["actions"], item["next"]

    def test_both_presses(self):
        self.other_base()
        self.look()
        self.assertEqual(self.said(), (["accept_base", "fix", "open"],
                                       "Merge it into release, or have a session move it to main."))

    def test_only_a_session(self):
        job = self.other_base()
        self.host.looks[job["pr_url"]] = {"draft": True}
        self.look()
        self.assertEqual(self.said(), (["fix", "open"], "Have a session move it to main."))

    def test_only_accepting_the_branch(self):
        job = self.other_base()
        self.look()
        fix = self.running_fix(job)
        self.jobs.report(self.fx.buildbox, fix["id"], {"outcome": "fix", "fixes": [
            {"job": job["id"], "result": "unchanged", "head_sha": None, "base_branch": None, "note": "no"}]})
        self.look()
        self.assertEqual(self.said(), (["accept_base", "open"],
                                       "Merge it into release, or change the branch on GitHub."))

    def test_a_checked_run_can_do_neither(self):
        self.other_base(checked=True)
        self.look()
        actions, words = self.said()
        self.assertEqual(actions, ["open"])
        self.assertNotIn("session move", words)


class WorkBranchResultTests(WatchCase):
    overrides = {"base_branches": {REPO: {"branch": "stage", "never": ["main"]}}}

    def waiting(self, base, asked="main"):
        job = self.fx.add_released_job(pin_machine=self.fx.buildbox.machine)
        with self.fx.store.transaction() as db:
            db.execute("UPDATE jobs SET base_branch = ? WHERE id = ?", (asked, job["id"]))
        self.fx.run_to_review(self.fx.buildbox, job["id"], base_branch=base)
        return job

    def test_work_built_from_a_branch_never_used_is_not_opened_into_it(self):
        for asked in ("main", None):
            job = self.waiting("main", asked)
            for how in ("pull_request", "merge"):
                with self.subTest(asked=asked, how=how):
                    with self.assertRaises(ServiceError) as caught:
                        self.fx.accept(job["id"], how)
                    self.assertEqual(caught.exception.code, "cannot_deliver")
                    self.assertIn("stage", caught.exception.details["reason"])
            self.jobs.reject(self.fx.approver, job["id"], {})

    def test_it_can_still_be_taken_as_a_branch_and_work_built_from_the_work_branch_goes_out(self):
        job = self.waiting("main")
        self.fx.jobs.machine_ways = {self.fx.buildbox.machine: {REPO.lower(): ["branch", "pull_request"]}}
        offered = [way["how"] for way in deliveries.ways(self.jobs, self.jobs_row(job)) if way["ok"]]
        self.assertEqual(offered, ["branch"])
        self.jobs.reject(self.fx.approver, job["id"], {})
        other = self.waiting("stage", "stage")
        self.assertEqual(self.fx.accept(other["id"])["status"], "delivering")

    def jobs_row(self, job):
        with self.fx.store.reading() as db:
            return self.jobs._load(db, job["id"])


class OlderWorkerTests(WatchCase):
    def answered_unchanged(self, claimed_with):
        job = self.open_one()
        self.host.add(job["pr_url"], job["branch"], SHA_1, base_branch="release")
        self.look()
        facts = self.host.merge_facts
        self.host.merge_facts = lambda url: dict(facts(url), goes_into="release")
        fix, = self.hand_over(job)["jobs"]
        claimed = self.jobs.claim(self.fx.buildbox, claimed_with)["job"]
        self.jobs.start(self.fx.buildbox, fix["id"], {"session_id": SESSION_B, "branch": claimed["branch"]})
        self.jobs.report(self.fx.buildbox, fix["id"], {"outcome": "fix", "fixes": [
            {"job": job["id"], "result": "unchanged", "head_sha": None, "base_branch": None, "note": "no"}]})
        self.look()
        return job

    def test_an_older_worker_that_cannot_move_a_pull_request_does_not_use_up_the_try(self):
        job = self.answered_unchanged(ALL)
        self.assertIn("older", self.now(job)["note"])
        self.assertIn("fix", self.items()[0]["actions"])

    def test_a_worker_that_can_move_one_and_did_not_has_tried(self):
        job = self.answered_unchanged(dict(ALL, fix_moves_base=True))
        self.assertNotIn("fix", self.items()[0]["actions"])


class FixBranchTests(WatchCase):
    overrides = {"base_branches": {REPO: {"branch": "stage", "never": ["main"]}}}

    def conflicted(self):
        self.host.default_branches[REPO.lower()] = "main"
        job = self.pull_request(1, SHA_1)
        self.host.add(job["pr_url"], job["branch"], SHA_1, base_branch="stage")
        self.host.looks[job["pr_url"]] = {"conflicts": True}
        self.look()
        return job

    def test_a_session_cannot_move_work_into_a_branch_never_used(self):
        job = self.conflicted()
        fix = self.running_fix(job)
        results.put(self.jobs, self.fx.buildbox, job["id"], result_of(self.now(job), SHA_2, base_branch="main"))
        self.jobs.report(self.fx.buildbox, fix["id"], {"outcome": "fix", "fixes": [
            {"job": job["id"], "result": "updated", "head_sha": SHA_2, "base_branch": "main", "note": "moved"}]})
        now = self.now(job)
        self.assertEqual((now["status"], now["head_sha"], now["base_branch"]), ("pr_open", SHA_1, "stage"))
        self.assertIn("main", now["note"])


if __name__ == "__main__":
    unittest.main()
