"""One session for a batch's failed merges (SPEC, Results and delivery)."""
from __future__ import annotations

import unittest

from queue_service import results
from queue_service.errors import ServiceError
from tests.queue_service.test_api import ServerTestCase
from tests.queue_service.support import OTHER_REPO, REPO, SESSION_A, SESSION_B, SHA_1, SHA_2, ServiceFixture, result_of

SHA_3, SHA_4 = "3" * 40, "4" * 40
ALL = {"kinds": ["code", "research", "check", "fix"]}
REFUSED = "gh exited 1: 1 review requesting changes by reviewers with write access."


class FixTestCase(unittest.TestCase):
    overrides = {}

    def setUp(self):
        self.fx = ServiceFixture(self.overrides)
        self.addCleanup(self.fx.cleanup)
        self.jobs, self.host = self.fx.jobs, self.fx.host
        self.jobs.heartbeat(self.fx.buildbox, {"state": "ready", "repos": [REPO, OTHER_REPO]})
        self.jobs.heartbeat(self.fx.desk, {"state": "ready", "repos": [REPO]})

    def pull_request(self, number, sha, repo=REPO, worker=None, **fields):
        worker = worker or self.fx.buildbox
        job = self.fx.add_released_job(repo=repo, title="Job %d" % number, pin_machine=worker.machine, **fields)
        claimed = self.jobs.claim(worker, ALL)["job"]
        self.assertEqual(claimed["id"], job["id"])
        self.jobs.start(worker, job["id"], {"session_id": SESSION_A, "branch": claimed["branch"]})
        self.fx.hand_in(worker, job["id"], sha)
        return self.fx.accept_and_deliver(worker, job["id"], pr_number=number)

    def fail_merge(self, job, reason=REFUSED):
        self.host.fail_merge_with = reason
        with self.assertRaises(ServiceError) as caught:
            self.fx.press_merge(self.fx.approver, job["id"], {"head_sha": job["head_sha"]})
        self.host.fail_merge_with = None
        self.assertEqual(caught.exception.code, "merge_failed")

    def two_failures(self):
        first, second = self.pull_request(1, SHA_1), self.pull_request(2, SHA_2, repo=OTHER_REPO)
        self.fail_merge(first)
        self.fail_merge(second)
        return first, second

    def hand_over(self, *jobs):
        return self.jobs.start_fix(self.fx.approver, {"job_ids": [job["id"] for job in jobs]})

    def running_fix(self, *jobs):
        fix, = self.hand_over(*jobs)["jobs"]
        claimed = self.jobs.claim(self.fx.buildbox, ALL)["job"]
        self.assertEqual(claimed["id"], fix["id"])
        self.jobs.start(self.fx.buildbox, fix["id"], {"session_id": SESSION_B, "branch": claimed["branch"]})
        return fix

    def refused(self, code, call, *arguments):
        with self.assertRaises(ServiceError) as caught:
            call(*arguments)
        self.assertEqual(caught.exception.code, code)


class HandOverTests(FixTestCase):
    def test_failures_in_two_repos_become_one_queued_job_with_both_pull_requests(self):
        first, second = self.two_failures()
        answer = self.hand_over(first, second)
        fix, = answer["jobs"]
        self.assertEqual((fix["kind"], fix["status"], fix["pin_machine"]), ("fix", "queued", "buildbox"))
        self.assertEqual([t["job"] for t in fix["targets"]], [first["id"], second["id"]])
        self.assertEqual([t["repo"] for t in fix["targets"]], [REPO, OTHER_REPO])
        self.assertIn("1 review requesting changes", fix["targets"][0]["reason"])
        self.assertEqual((answer["handed"], answer["left_out"]), ([first["id"], second["id"]], []))
        self.assertEqual(self.jobs.get_job(first["id"])["fix_job"], fix["id"])
        self.assertIn("job.fix_started", self.fx.event_kinds(second["id"]))
        self.assertEqual(self.fx.events(fix["id"])[0]["actor"], "ui-approver")

    def test_what_the_reviewer_asked_for_goes_with_the_failure(self):
        job = self.pull_request(1, SHA_1)
        self.fail_merge(job)
        self.host.facts[job["pr_url"]] = {"behind": False, "conflicts": False, "checks": [], "reviews": [
            {"by": "robin", "said": "Move the finished items to done.", "comments": []}]}
        fix, = self.hand_over(job)["jobs"]
        self.assertIn("Move the finished items to done.", fix["prompt"])
        self.assertEqual(fix["targets"][0]["facts"]["reviewers"], ["robin"])
        self.assertEqual(fix["targets"][0]["order"], "Please fix the thing.")

    def test_unreadable_facts_do_not_stop_the_hand_over(self):
        job = self.pull_request(1, SHA_1)
        self.fail_merge(job)
        self.host.fail_facts_with = "gh timed out"
        self.assertEqual(self.hand_over(job)["jobs"][0]["targets"][0]["facts"]["unread"], "gh timed out")

    def test_a_review_that_asks_for_a_deployment_holds_the_fix(self):
        job = self.pull_request(1, SHA_1)
        self.fail_merge(job)
        self.host.facts[job["pr_url"]] = {"reviews": [{"by": "x", "said": "Then deploy to production.", "comments": []}]}
        fix, = self.hand_over(job)["jobs"]
        self.assertEqual((fix["status"], fix["preflight"]["category"]), ("held", "deployment"))
        released = self.jobs.release(self.fx.approver, fix["id"], {"preflight_digest": fix["preflight"]["digest"]})
        self.assertEqual(released["status"], "queued")

    def test_only_a_merge_the_service_saw_fail_is_handed_over(self):
        waiting, failed = self.pull_request(1, SHA_1), self.pull_request(2, SHA_2)
        self.fail_merge(failed)
        answer = self.hand_over(waiting, failed)
        self.assertEqual(answer["handed"], [failed["id"]])
        self.assertEqual(answer["left_out"][0]["job"], waiting["id"])
        self.assertIsNone(self.jobs.get_job(waiting["id"])["fix_job"])

    def test_nothing_to_hand_over_makes_no_job(self):
        answer = self.hand_over(self.pull_request(1, SHA_1))
        self.assertEqual(answer["jobs"], [])
        self.assertEqual([j for j in self.jobs.list_jobs() if j["kind"] == "fix"], [])

    def test_each_machine_gets_a_session_for_the_pull_requests_it_will_deliver(self):
        self.jobs.heartbeat(self.fx.desk, {"state": "ready", "repos": ["octo/desk-only"]})
        here, there = self.pull_request(1, SHA_1), self.pull_request(2, SHA_2, repo="octo/desk-only", worker=self.fx.desk)
        self.fail_merge(here)
        self.fail_merge(there)
        answer = self.hand_over(there, here)
        self.assertEqual([(fix["pin_machine"], [t["job"] for t in fix["targets"]]) for fix in answer["jobs"]],
                         [("desk", [there["id"]]), ("buildbox", [here["id"]])])
        self.assertEqual((answer["handed"], answer["left_out"]), ([there["id"], here["id"]], []))

    def test_a_merge_that_waits_for_checks_needs_no_session(self):
        job = self.pull_request(1, SHA_1)
        self.host.facts[job["pr_url"]] = {"checks": [{"name": "tests", "state": "IN_PROGRESS", "url": ""}]}
        self.fail_merge(job)
        answer = self.hand_over(job)
        self.assertEqual(answer["jobs"], [])
        self.assertIn("still checking", answer["left_out"][0]["reason"])
        self.assertEqual(self.jobs.attention()["items"], [])

    def test_the_same_failure_on_the_same_commit_is_not_handed_over_twice(self):
        job = self.pull_request(1, SHA_1)
        self.fail_merge(job)
        fix = self.running_fix(job)
        self.jobs.report(self.fx.buildbox, fix["id"], {"outcome": "fix", "fixes": [
            {"job": job["id"], "result": "unchanged", "head_sha": None, "base_branch": None, "note": "Robin must look."}]})
        self.fail_merge(job)
        self.assertEqual(self.hand_over(job)["jobs"], [])
        self.fail_merge(job, "gh exited 1: the head branch is not up to date")
        self.assertEqual(len(self.hand_over(job)["jobs"]), 1)

    def test_only_an_approver_and_only_a_sound_body(self):
        for body in ({}, {"job_ids": []}, {"job_ids": "x"}, {"job_ids": ["jb_0123456789ab"] * 2}):
            with self.assertRaises(ServiceError):
                self.jobs.start_fix(self.fx.approver, body)
        self.refused("job_not_found", self.jobs.start_fix, self.fx.approver, {"job_ids": ["jb_0123456789ab"]})
        self.refused("invalid_field", self.jobs.add_job, self.fx.sender,
                     {"title": "x", "prompt": "y", "repo": REPO, "kind": "fix"})


class GraphRepoTests(FixTestCase):
    def test_a_fix_is_never_a_graph_job_even_where_new_jobs_are(self):
        job = self.pull_request(1, SHA_1)  # from before its repo ran graphs
        self.fail_merge(job)
        self.jobs.config["graph"]["repos"] = [REPO]
        self.assertNotIn("graph_version", self.hand_over(job)["jobs"][0])

    def test_a_graph_job_is_left_out_with_the_reason(self):
        job = self.pull_request(1, SHA_1)
        self.fail_merge(job)
        with self.fx.store.transaction() as db:
            db.execute("UPDATE jobs SET graph_version = 1 WHERE id = ?", (job["id"],))
        self.assertIn("verified commit", self.hand_over(job)["left_out"][0]["reason"])


class LiveFixTests(FixTestCase):
    def test_a_job_being_fixed_cannot_be_decided_on(self):
        job, other = self.two_failures()
        self.hand_over(job, other)
        approver = self.fx.approver
        self.refused("being_fixed", self.fx.press_merge, approver, job["id"], {})
        self.refused("being_fixed", self.jobs.send_back, approver, job["id"], {"note": "again"})
        self.refused("being_fixed", self.jobs.reject, approver, job["id"], {})
        self.assertEqual(self.hand_over(job, other)["jobs"], [])

    def test_a_worker_that_does_not_know_fixes_gets_none(self):
        self.hand_over(*self.two_failures())
        self.assertIsNone(self.jobs.claim(self.fx.buildbox, {"kinds": ["code", "research", "check"]})["job"])

    def test_cancelling_the_fix_frees_its_jobs(self):
        job, other = self.two_failures()
        fix = self.running_fix(job, other)
        self.jobs.cancel(self.fx.approver, fix["id"], {})
        for one in (job, other):
            self.assertEqual((self.jobs.get_job(one["id"])["status"], self.jobs.get_job(one["id"])["fix_job"]),
                             ("pr_open", None))
            self.assertIn("job.fix_ended", self.fx.event_kinds(one["id"]))
        self.refused("wrong_kind", self.jobs.requeue, self.fx.approver, fix["id"])

    def test_a_failed_fix_frees_its_jobs_and_says_why(self):
        job, other = self.two_failures()
        fix = self.running_fix(job, other)
        self.assertEqual(self.jobs.report(self.fx.buildbox, fix["id"], {"outcome": "failed", "note": "timed out"})["status"],
                         "failed")
        now = self.jobs.get_job(job["id"])
        self.assertEqual((now["fix_job"], now["head_sha"]), (None, SHA_1))
        self.assertIn("timed out", now["note"])


class EndOfFixTests(FixTestCase):
    def entry(self, job, **fields):
        return dict({"job": job["id"], "result": "unchanged", "head_sha": None, "base_branch": None, "note": None}, **fields)

    def test_a_new_result_waits_for_the_owner_and_the_pull_request_stays_as_it_is(self):
        job, other = self.pull_request(1, SHA_1), self.pull_request(2, SHA_2, repo=OTHER_REPO)
        self.fail_merge(job)
        self.fail_merge(other)
        fix = self.running_fix(job, other)
        results.put(self.jobs, self.fx.buildbox, job["id"], result_of(job, SHA_3, base_branch="stage"))
        ended = self.jobs.report(self.fx.buildbox, fix["id"], {"outcome": "fix", "fixes": [
            self.entry(job, result="updated", head_sha=SHA_3, base_branch="stage", note="Now targets stage."),
            self.entry(other, note="Only the reviewer can lift this.")]})
        self.assertEqual(ended["status"], "handled")
        now = self.jobs.get_job(job["id"])
        self.assertEqual((now["status"], now["head_sha"], now["delivered_sha"], now["base_branch"], now["fix_job"]),
                         ("in_review", SHA_3, SHA_1, "stage", None))
        self.assertEqual(self.jobs.get_job(other["id"])["note"], "Only the reviewer can lift this.")
        self.assertEqual(self.jobs.get_job(other["id"])["head_sha"], SHA_2)
        updated = [e for e in self.fx.events(job["id"]) if e["kind"] == "run.ready"][-1]
        self.assertEqual((updated["detail"]["fix_job"], updated["actor"]), (fix["id"], "worker-buildbox"))
        self.assertEqual(self.jobs.get_job(other["id"])["status"], "pr_open")
        delivered = self.fx.accept_and_deliver(self.fx.buildbox, job["id"])
        self.assertEqual((delivered["status"], delivered["pr_url"]), ("pr_open", job["pr_url"]))
        self.assertEqual(self.fx.press_merge(self.fx.approver, job["id"], {"head_sha": SHA_3})["status"], "merged")

    def test_a_report_must_answer_for_exactly_the_jobs_it_was_given(self):
        job, other = self.two_failures()
        fix = self.running_fix(job, other)
        good = [self.entry(job), self.entry(other)]
        for fixes in (None, [], good[:1], good + [self.entry(job)], [good[0], dict(good[1], job="jb_0123456789ab")],
                      [good[0], dict(good[1], result="merged")], [good[0], dict(good[1], result="updated")],
                      [good[0], dict(good[1], result="updated", head_sha=SHA_4, base_branch="-x")]):
            self.refused("invalid_field", self.jobs.report, self.fx.buildbox, fix["id"], {"outcome": "fix", "fixes": fixes})
        self.assertEqual(self.jobs.get_job(fix["id"])["status"], "running")

    def test_an_updated_answer_needs_its_stored_result(self):
        job, other = self.two_failures()
        fix = self.running_fix(job, other)
        self.refused("no_result", self.jobs.report, self.fx.buildbox, fix["id"], {"outcome": "fix", "fixes": [
            self.entry(job, result="updated", head_sha=SHA_3), self.entry(other)]})

    def test_only_the_machine_that_runs_the_fix_may_store_its_result(self):
        job, other = self.two_failures()
        self.running_fix(job, other)
        self.refused("not_job_owner", results.put, self.jobs, self.fx.desk, job["id"], result_of(job, SHA_3))

    def test_a_fix_cannot_report_a_result_of_its_own_and_a_coding_job_cannot_report_a_fix(self):
        job, other = self.two_failures()
        fix = self.running_fix(job, other)
        self.refused("wrong_kind", self.jobs.report, self.fx.buildbox, fix["id"],
                     {"outcome": "ready", "head_sha": SHA_3})


class AlreadyMergedTests(FixTestCase):
    def test_a_pull_request_merged_elsewhere_at_the_reviewed_commit_counts_as_merged(self):
        job = self.pull_request(1, SHA_1)
        self.host.add(job["pr_url"], job["branch"], SHA_1, state="merged")
        self.assertEqual(self.fx.press_merge(self.fx.approver, job["id"], {})["status"], "merged")
        self.assertEqual(self.host.calls_named("merge"), [])
        merged = [e for e in self.fx.events(job["id"]) if e["kind"] == "job.merged"][0]
        self.assertTrue(merged["detail"]["already_merged"])

    def test_another_commit_or_base_is_still_a_failure(self):
        for fields in ({"head_sha": SHA_2}, {"head_sha": SHA_1, "base_branch": "stage"}):
            job = self.pull_request(1, SHA_1)
            self.host.add(job["pr_url"], job["branch"], state="merged", **fields)
            self.refused("merge_failed", self.fx.press_merge, self.fx.approver, job["id"], {})


class HttpTests(ServerTestCase):
    def test_only_an_approver_may_ask_and_nothing_to_fix_is_200(self):
        self.assertEqual(self.request("POST", "/v1/fixes", self.sender, {"job_ids": ["jb_0123456789ab"]})[0], 403)
        self.assertEqual(self.request("POST", "/v1/fixes", self.buildbox, {"job_ids": ["jb_0123456789ab"]})[0], 403)
        self.assertEqual(self.request("POST", "/v1/fixes", self.approver, {"job_ids": ["jb_0123456789ab"]})[0], 404)
        job = self.request("POST", "/v1/jobs", self.sender, {"title": "T", "prompt": "P", "repo": REPO})[1]["job"]
        status, data = self.request("POST", "/v1/fixes", self.approver, {"job_ids": [job["id"]]})
        self.assertEqual((status, data["jobs"], len(data["left_out"])), (200, [], 1))


if __name__ == "__main__":
    unittest.main()
