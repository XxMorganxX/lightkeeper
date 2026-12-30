"""A merge the owner asked for that fails is put right without another press (SPEC, Results and delivery)."""
from __future__ import annotations

import unittest

from lightkeeper.settings import Settings
from queue_service import fixes, merge_concerns, results
from queue_service.errors import ServiceError
from tests.queue_service.support import SESSION_B, SHA_1, SHA_2, result_of
from tests.queue_service.test_fixes import ALL, SHA_3, SHA_4
from tests.queue_service.test_merge_watch import WatchCase

CONFLICT = "gh exited 1: the pull request is not mergeable"


class RepairCase(WatchCase):
    def fixes(self):
        return [job for job in self.jobs.list_jobs() if job["kind"] == "fix"]

    def conflicting(self, job):
        self.host.looks[job["pr_url"]] = {"conflicts": True}

    def press(self, job):
        with self.assertRaises(ServiceError) as caught:
            self.fx.press_merge(self.fx.approver, job["id"])
        return caught.exception

    def checked(self, job):
        """As if its repository ran graphs: its result is bound to a verified commit."""
        with self.fx.store.transaction() as db:
            db.execute("UPDATE jobs SET graph_version = 2 WHERE id = ?", (job["id"],))

    def asked_earlier(self, job):
        """A merge that was asked for and refused while the checks ran."""
        self.host.not_green = {"tests": "pending"}
        self.host.required = ["tests"]
        self.host.looks[job["pr_url"]] = {"blocked": True}
        seen = [one["key"] for one in self.jobs.merge_concerns(job["id"])["concerns"]]
        self.host.fail_merge_with = "gh exited 1: required checks are expected"
        with self.assertRaises(ServiceError):
            self.fx.press_merge(self.fx.approver, job["id"], {"merge_anyway": {"reason": "They pass here.", "seen": seen}})
        self.host.fail_merge_with = None

    def finish_fix(self, job, sha=None):
        claimed = self.jobs.claim(self.fx.buildbox, ALL)["job"]
        self.jobs.start(self.fx.buildbox, claimed["id"], {"session_id": SESSION_B, "branch": claimed["branch"]})
        if sha:
            results.put(self.jobs, self.fx.buildbox, job["id"], result_of(self.now(job), sha))
        self.jobs.report(self.fx.buildbox, claimed["id"], {"outcome": "fix", "fixes": [
            {"job": job["id"], "result": "updated" if sha else "unchanged", "head_sha": sha, "base_branch": None,
             "note": "Done."}]})


class HandedOverTests(RepairCase):
    def test_a_refused_merge_starts_a_session_and_the_answer_says_so(self):
        job = self.open_one()
        self.conflicting(job)
        error = self.press(job)
        fix, = self.fixes()
        self.assertEqual(self.now(job)["fix_job"], fix["id"])
        self.assertIn("session", error.details["reason"])
        self.assertEqual(error.job["fix_job"], fix["id"])
        self.assertEqual(self.items(), [])

    def test_the_trace_says_that_the_service_started_it_and_why(self):
        job = self.open_one()
        self.conflicting(job)
        self.press(job)
        started, = [e for e in self.fx.events(job["id"]) if e["kind"] == "job.fix_started"]
        self.assertEqual(started["actor"], "service")
        self.assertEqual((started["detail"]["automatic"], started["detail"]["cause"]), (True, ["conflicts"]))
        self.assertIn("by itself", started["summary"])
        queued = self.fx.events(self.fixes()[0]["id"])[0]
        self.assertEqual((queued["actor"], queued["detail"]["automatic"]), ("service", True))

    def test_accept_and_merge_is_handed_over_too(self):
        job = self.fx.add_released_job(title="Merged at once", pin_machine="buildbox")
        claimed = self.jobs.claim(self.fx.buildbox, ALL)["job"]
        self.jobs.start(self.fx.buildbox, job["id"], {"session_id": SESSION_B, "branch": claimed["branch"]})
        self.fx.hand_in(self.fx.buildbox, job["id"], SHA_1)
        url = "https://github.com/octo/demo/pull/7"
        self.host.looks[url] = {"conflicts": True}
        self.host.fail_merge_with = CONFLICT
        self.fx.accept_and_deliver(self.fx.buildbox, job["id"], how="merge")
        self.assertEqual(self.now(job)["fix_job"], self.fixes()[0]["id"])

    def test_checks_still_running_are_waited_for_and_then_acted_on(self):
        job = self.open_one()
        self.asked_earlier(job)
        self.look()
        self.assertEqual(self.fixes(), [])
        self.host.not_green = {"tests": "failed"}
        self.look()
        fix, = self.fixes()
        self.assertEqual(fix["targets"][0]["reason"], "Required checks failed: tests.")

    def test_a_stop_nobody_asked_to_merge_past_is_left_alone(self):
        job = self.open_one()
        self.conflicting(job)
        self.look()
        self.assertEqual(self.fixes(), [])
        self.assertEqual([item["actions"] for item in self.items()], [["fix", "open"]])

    def test_a_failure_recorded_before_a_restart_is_handed_over_by_the_next_look_and_only_once(self):
        job = self.open_one()
        self.asked_earlier(job)
        self.host.not_green, self.host.looks[job["pr_url"]] = {}, {"conflicts": True}
        self.look()
        self.look()
        self.press_again_is_refused(job)
        self.assertEqual(len(self.fixes()), 1)

    def press_again_is_refused(self, job):
        self.refused("being_fixed", self.fx.press_merge, self.fx.approver, job["id"], {})


class NeverHandedOverTests(RepairCase):
    def left_alone(self, job):
        self.look()
        self.assertEqual(self.fixes(), [])
        self.assertIsNone(self.now(job)["fix_job"])

    def test_a_missing_review_a_draft_and_an_unexplained_refusal(self):
        for said in ({"review_required": True}, {"draft": True}, {"blocked": True}, {}):
            job = self.open_one()
            self.host.looks[job["pr_url"]] = said
            self.fail_merge(job, "gh exited 1: Resource not accessible by integration")
            self.left_alone(job)

    def test_a_closed_pull_request(self):
        job = self.open_one()
        self.host.add(job["pr_url"], job["branch"], SHA_1, state="closed")
        self.press(job)
        self.left_alone(job)

    def test_commits_of_somebody_else_on_the_branch(self):
        job = self.open_one()
        self.host.add(job["pr_url"], job["branch"], SHA_2)
        self.conflicting(job)
        self.press(job)
        self.left_alone(job)

    def test_a_check_that_only_needs_your_reason(self):
        job = self.fx.add_released_job(title="Red but not required", pin_machine="buildbox")
        claimed = self.jobs.claim(self.fx.buildbox, ALL)["job"]
        self.jobs.start(self.fx.buildbox, job["id"], {"session_id": SESSION_B, "branch": claimed["branch"]})
        self.fx.hand_in(self.fx.buildbox, job["id"], SHA_1)
        self.host.not_green = {"lint": "failed"}
        self.fx.accept_and_deliver(self.fx.buildbox, job["id"], how="merge")
        self.assertEqual(self.host.calls_named("merge"), [])
        self.left_alone(job)


class BoundedTests(RepairCase):
    def test_a_session_that_changed_nothing_is_not_repeated(self):
        job = self.open_one()
        self.conflicting(job)
        self.press(job)
        self.finish_fix(job)
        self.look()
        self.look()
        self.assertEqual(len(self.fixes()), 1)
        self.assertEqual(len(self.items()), 1)

    def test_a_cancelled_session_is_not_started_again(self):
        job = self.open_one()
        self.conflicting(job)
        self.press(job)
        self.jobs.cancel(self.fx.approver, self.fixes()[0]["id"], {})
        self.host.not_green = {"tests": "failed"}
        self.host.required = ["tests"]
        self.host.looks[job["pr_url"]] = {"conflicts": True, "blocked": True}
        self.look()
        self.assertEqual(len(self.fixes()), 1)

    def test_after_the_last_try_it_is_yours_with_what_was_tried(self):
        job = self.open_one()
        self.conflicting(job)
        for number, sha in enumerate((SHA_3, SHA_4)):
            self.press(job)
            self.assertEqual(len(self.fixes()), number + 1)
            self.finish_fix(job, sha)
            # The owner reads the new result and accepts it.
            self.assertEqual(self.now(job)["status"], "in_review")
            self.assertEqual(self.host.calls_named("merge"), [])
            self.fx.accept_and_deliver(self.fx.buildbox, job["id"])
            job = self.now(job)
        self.press(job)
        self.assertEqual(len(self.fixes()), 2)
        item, = self.items()
        self.assertIn("2 of 2", item["what"])

    def test_the_setting_turns_it_off(self):
        self.jobs.config["fixes"]["automatic"] = False
        job = self.open_one()
        self.conflicting(job)
        self.press(job)
        self.look()
        self.assertEqual(self.fixes(), [])


class StartedOverTests(RepairCase):
    def test_checked_work_that_conflicts_starts_over_and_waits_again(self):
        job = self.open_one()
        self.checked(job)
        self.conflicting(job)
        self.asked(job)
        now = self.now(job)
        self.assertEqual((now["status"], now["attempt"], now["pr_url"]), ("queued", 2, None))
        (_, _, _, delete_branch), = self.host.calls_named("close")
        self.assertTrue(delete_branch)
        again, = [e for e in self.fx.events(job["id"]) if e["kind"] == "job.requeued"]
        self.assertEqual((again["actor"], again["detail"]["automatic"], again["detail"]["cause"]), ("service", True, ["conflicts"]))
        self.assertEqual(self.host.calls_named("merge"), [])
        self.assertEqual(self.items(), [])

    def asked(self, job):
        """The owner's Merge press on a checked run, as the trace keeps it."""
        with self.fx.store.transaction() as db:
            row = self.jobs._load(db, job["id"])
            self.jobs._record(db, self.fx.approver, "job.approved", row, self.fx.clock(), detail={"pr_url": row["pr_url"], "head_sha": row["head_sha"]})
            self.jobs._record(db, self.fx.approver, "job.merge_failed", row, self.fx.clock(),
                              detail={"pr_url": row["pr_url"], "head_sha": row["head_sha"], "reason": CONFLICT})
        self.look()

    def test_checked_work_with_somebody_elses_commit_is_left_and_its_pull_request_stays(self):
        job = self.open_one()
        self.checked(job)
        self.host.add(job["pr_url"], job["branch"], SHA_2)
        self.conflicting(job)
        self.asked(job)
        self.assertEqual((self.now(job)["attempt"], self.host.calls_named("close")), (1, []))

    def test_a_check_that_failed_on_checked_work_is_not_a_reason_to_start_over(self):
        job = self.open_one()
        self.checked(job)
        self.host.not_green, self.host.required = {"tests": "failed"}, ["tests"]
        self.host.looks[job["pr_url"]] = {"blocked": True}
        self.asked(job)
        self.assertEqual((self.now(job)["attempt"], self.fixes()), (1, []))


class RaceTests(RepairCase):
    """The owner acts between what was decided and the doing of it. What was decided then no longer holds."""

    def meanwhile(self, target, name, act):
        original = getattr(target, name)

        def later(*arguments, **named):
            setattr(target, name, original)
            act()
            return original(*arguments, **named)
        setattr(target, name, later)
        self.addCleanup(setattr, target, name, original)

    def changed(self, job, **columns):
        with self.fx.store.transaction() as db:
            self.jobs._update(db, job["id"], self.fx.clock(), **columns)

    def asked_on_a_conflict(self, checked):
        job = self.open_one()
        if checked:
            self.checked(job)
        self.conflicting(job)
        with self.fx.store.transaction() as db:
            row = self.jobs._load(db, job["id"])
            said = {"pr_url": row["pr_url"], "head_sha": row["head_sha"]}
            self.jobs._record(db, self.fx.approver, "job.approved", row, self.fx.clock(), detail=said)
            self.jobs._record(db, self.fx.approver, "job.merge_failed", row, self.fx.clock(), detail=dict(said, reason=CONFLICT))
        return job

    def test_you_ran_it_again_first_so_it_is_not_run_a_second_time(self):
        job = self.asked_on_a_conflict(checked=True)
        self.meanwhile(self.jobs, "requeue", lambda: self.jobs.requeue(self.fx.approver, job["id"]))
        self.look()
        self.assertEqual(self.now(job)["attempt"], 2)

    def test_a_job_that_is_merging_or_has_another_result_is_not_started_over(self):
        for columns in ({"status": "merging"}, {"head_sha": SHA_2}, {"status": "in_review"}):
            job = self.asked_on_a_conflict(checked=True)

            def act(job=job, columns=columns):
                self.changed(job, **columns)
                if "head_sha" in columns:  # GitHub was looked at again, and the new commit conflicts too
                    with self.fx.store.transaction() as db:
                        db.execute("UPDATE pull_request_looks SET head_sha = ? WHERE job_id = ?", (columns["head_sha"], job["id"]))
            self.meanwhile(self.jobs, "requeue", act)
            self.look()
            self.assertEqual((self.now(job)["attempt"], self.host.calls_named("close")), (1, []), columns)
            self.changed(job, status="rejected")

    def test_a_session_is_not_started_for_a_commit_that_was_not_decided_on(self):
        job = self.asked_on_a_conflict(checked=False)

        def act():
            self.changed(job, head_sha=SHA_2)
            self.host.add(job["pr_url"], job["branch"], SHA_2)
            with self.fx.store.transaction() as db:
                db.execute("UPDATE pull_request_looks SET head_sha = ? WHERE job_id = ?", (SHA_2, job["id"]))
        self.meanwhile(fixes, "start", act)
        self.look()
        self.assertEqual(self.fixes(), [])
        self.assertIsNone(self.now(job)["fix_job"])


class BehindTests(RepairCase):
    """GitHub says that the branch has to be brought up to date first."""

    def behind(self, job):
        self.host.looks[job["pr_url"]] = {"behind": True}

    def test_merge_says_so_and_hands_it_to_a_session(self):
        job = self.open_one()
        self.behind(job)
        error = self.press(job)
        self.assertIn("behind", error.details["reason"])
        self.assertEqual(self.host.calls_named("merge"), [])
        started, = [e for e in self.fx.events(job["id"]) if e["kind"] == "job.fix_started"]
        self.assertEqual((started["actor"], started["detail"]["cause"]), ("service", ["behind"]))

    def test_nobody_is_given_it_before_you_asked_to_merge(self):
        job = self.open_one()
        self.behind(job)
        self.look()
        self.assertEqual(self.fixes(), [])
        item, = self.items()
        self.assertEqual(item["actions"], ["fix", "open"])

    def test_the_same_limits_hold(self):
        job = self.open_one()
        self.behind(job)
        self.press(job)
        self.finish_fix(job)
        self.look()
        self.assertEqual(len(self.fixes()), 1)

    def test_checked_work_starts_over(self):
        job = self.open_one()
        self.checked(job)
        with self.fx.store.transaction() as db:
            row = self.jobs._load(db, job["id"])
            said = {"pr_url": row["pr_url"], "head_sha": row["head_sha"]}
            self.jobs._record(db, self.fx.approver, "job.approved", row, self.fx.clock(), detail=said)
            self.jobs._record(db, self.fx.approver, "job.merge_failed", row, self.fx.clock(), detail=dict(said, reason="behind"))
        self.behind(job)
        self.look()
        self.assertEqual((self.now(job)["attempt"], self.fixes()), (2, []))


class CutOffTests(RepairCase):
    def cut_off(self, job):
        """Something breaks after the press is written down and before its result is."""
        original = self.jobs.carry_out_merge

        def broken(*arguments, **named):
            self.jobs.carry_out_merge = original
            raise RuntimeError("database is locked")
        self.jobs.carry_out_merge = broken
        with self.assertRaises(RuntimeError):
            self.fx.press_merge(self.fx.approver, job["id"])
        self.assertEqual(self.now(job)["status"], "merging")

    def test_a_merge_cut_off_before_its_result_was_written_does_not_stay_merging(self):
        job = self.open_one()
        self.cut_off(job)
        self.look()
        self.assertEqual(self.now(job)["status"], "pr_open")
        self.assertEqual([item["kind"] for item in self.items()], ["merge_failed"])

    def test_one_that_had_landed_is_recorded_as_merged(self):
        job = self.open_one()
        self.cut_off(job)
        self.host.add(job["pr_url"], job["branch"], SHA_1, state="merged")
        self.look()
        self.assertEqual(self.now(job)["status"], "merged")

    def test_one_still_under_way_is_left_alone(self):
        job = self.open_one()
        self.cut_off(job)
        self.jobs.merges_under_way.add(job["id"])
        self.look()
        self.assertEqual(self.now(job)["status"], "merging")


if __name__ == "__main__":
    unittest.main()
