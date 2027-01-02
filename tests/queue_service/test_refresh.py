"""Finished work follows the branch it goes into, and one press lands it (SPEC, Results and delivery)."""
import json
import uuid

from queue_service import deliveries, refresh, results
from queue_service.errors import ServiceError
from tests.queue_service.support import result_of
from tests.queue_service.test_execution_graph import BASE, HEAD, SESSION_A
from tests.queue_service.test_finalize import ANSWER, FinalizeCase

MOVED, NEW_HEAD = "3" * 40, "4" * 40
DIFF = "diff --git a/app.py b/app.py\nindex 1111111..2222222 100644\n--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n one\n-old\n+new\n"
# The same lines, further down and beside others.
SAME = DIFF.replace("1111111..2222222", "3333333..4444444").replace("@@ -1,2 +1,2 @@\n one", "@@ -9,2 +9,2 @@\n other")
OTHER = DIFF.replace("+new\n", "+new\n+more\n")


class RefreshCase(FinalizeCase):
    def finished(self, diff=DIFF):
        self.to_finalize()
        self.assertEqual(self.account(), "deliver")
        self.f.host.branch_heads["main"] = BASE
        self.hand_in(diff)
        self.assertEqual(self.job_now()["status"], "in_review")

    def hand_in(self, diff):
        results.put(self.jobs, self.f.buildbox, self.id,
                    result_of(self.jobs.get_job(self.id), self.head, base_sha=self.base, diff=diff))
        return self.report("ready", head_sha=self.head)

    def job_now(self):
        return self.jobs.get_job(self.id)

    def proof(self):
        return dict(packet_digest=self.jobs.review_packet(self.id)["packet_digest"])

    def moves(self):
        self.f.host.branch_heads["main"] = MOVED

    def opened(self, diff=DIFF):
        """An open pull request whose base then moved."""
        self.finished(diff)
        self.f.accept_and_deliver(self.f.buildbox, self.id, **self.proof())
        self.moves()

    def press(self):
        return self.f.press_merge(self.f.approver, self.id, self.proof())

    def refreshed(self, conflicts=()):
        """The machine takes the round and puts the change on the branch."""
        job = self.jobs.claim(self.f.buildbox, {"graph_versions": [3], "refreshes": True})["job"]
        self.assertEqual(job["id"], self.id)
        self.round, self.base, self.head = job["round"], MOVED, NEW_HEAD
        self.jobs.start(self.f.buildbox, self.id, {"session_id": SESSION_A, "branch": self.branch})
        self.step = self.jobs.assignment(self.f.buildbox, self.id)
        self.assertEqual(self.step["node"], "refresh")
        body = {k: self.step[k] for k in ("attempt", "round", "seq", "node", "assignment_id", "input_digest")}
        self.step = self.jobs.node_result(self.f.buildbox, self.id, dict(
            body, base_sha=MOVED, head_sha=None if conflicts else NEW_HEAD, conflicts=list(conflicts), session_id=str(uuid.uuid4())))
        return self.step["node"]

    def checked(self, diff):
        self.assertEqual(self.verify(), "finalize")
        self.assertEqual(self.account(), "deliver")
        return self.hand_in(diff)

    def kinds(self, kind):
        with self.f.store.reading() as db:
            return [json.loads(row["detail"]) for row in db.execute(
                "SELECT detail FROM events WHERE job_id = ? AND kind = ? ORDER BY seq", (self.id, kind))]


class OnePressTests(RefreshCase):
    def test_a_merge_over_a_moved_base_goes_on_from_the_finished_work(self):
        self.opened()
        now = self.press()
        self.assertEqual((now["status"], now["attempt"], now["round"]), ("changes_requested", 1, 1))
        self.assertEqual(now["refresh"], {"cause": ["base_moved"], "asked": True})
        self.assertTrue(now["pr_url"])
        self.assertEqual(self.f.host.calls_named("close") + self.f.host.calls_named("merge"), [])

    def test_an_unchanged_change_lands_without_another_press(self):
        self.opened()
        self.press()
        self.assertEqual(self.refreshed(), "verify")
        self.assertEqual(self.checked(SAME)["status"], "delivering")
        self.f.deliver(self.f.buildbox, self.id)
        self.assertEqual(self.job_now()["status"], "merged")
        self.assertEqual(self.f.host.calls_named("merge")[0][2], NEW_HEAD)
        self.assertEqual(self.kinds("job.accepted_unchanged")[0]["accepted_as"], HEAD)

    def test_a_change_with_other_lines_waits_for_the_owner(self):
        self.opened()
        self.press()
        self.refreshed()
        now = self.checked(OTHER)
        self.assertIn(now["status"], ("in_review", "pr_open"))
        self.assertIn("Read it", now["note"])
        self.assertEqual(self.f.host.calls_named("merge"), [])

    def test_code_a_session_wrote_waits_for_the_owner_even_if_the_lines_are_the_same(self):
        self.opened()
        self.press()
        self.assertEqual(self.refreshed(["app.py"]), "implement")
        self.assertEqual(self.advance(ANSWER, NEW_HEAD), "verify")
        self.assertIn(self.checked(SAME)["status"], ("in_review", "pr_open"))
        self.assertEqual(self.kinds("job.accepted_unchanged"), [])

    def test_accept_and_merge_over_a_base_that_moved_first_puts_it_on_the_branch(self):
        self.finished()
        self.moves()
        now = self.f.accept(self.id, how="merge", **self.proof())
        self.assertEqual((now["status"], now["refresh"]["asked"]), ("changes_requested", True))
        self.assertEqual(len(self.kinds("job.accepted")), 1)
        self.refreshed()
        self.assertEqual(self.checked(SAME)["how"], "merge")

    def test_an_older_worker_never_gets_such_a_round(self):
        self.opened()
        self.press()
        self.assertIsNone(self.jobs.claim(self.f.buildbox, {"graph_versions": [3]})["job"])

    def test_the_rounds_are_limited_and_then_it_is_the_owners(self):
        self.opened()
        self.jobs.config["refresh"]["rounds_max"] = 0
        with self.assertRaises(ServiceError):
            self.press()
        self.assertEqual(self.kinds("job.refresh_started"), [])


class InTurnTests(RefreshCase):
    """Two finished changes of one repo. Each merge moves the branch under the other."""

    def another_on_its_way(self, updated_at=None):
        job = self.f.add_released_job(title="Another")
        with self.f.store.transaction() as db:
            db.execute("UPDATE jobs SET status = 'delivering', how = 'merge', updated_at = ? WHERE id = ?",
                       (self.f.clock.now if updated_at is None else updated_at, job["id"]))
        return job["id"]

    def test_the_second_waits_for_the_first_and_then_goes_by_itself(self):
        self.opened()
        other = self.another_on_its_way()
        now = self.press()
        self.assertEqual(now["status"], "pr_open")
        self.assertTrue(now["lands_in_turn"])
        with self.f.store.transaction() as db:
            db.execute("UPDATE jobs SET status = 'merged' WHERE id = ?", (other,))
        self.f.clock.advance(600)
        self.jobs.notice_merges()
        self.assertEqual(self.job_now()["status"], "changes_requested")
        self.assertTrue(self.job_now()["refresh"]["asked"])

    def test_one_that_stands_still_holds_nobody_up(self):
        self.opened()
        self.another_on_its_way(updated_at=self.f.clock.now - self.jobs.config["refresh"]["line_seconds"] - 1)
        self.assertEqual(self.press()["status"], "changes_requested")

    def test_a_merge_that_waits_its_turn_can_be_called_off(self):
        self.opened()
        other = self.another_on_its_way()
        self.press()
        deliveries.withdraw(self.jobs, self.f.approver, self.id, {})
        self.assertIsNone(self.job_now()["lands_in_turn"])
        with self.f.store.transaction() as db:
            db.execute("UPDATE jobs SET status = 'merged' WHERE id = ?", (other,))
        self.f.clock.advance(600)
        self.jobs.notice_merges()
        self.assertEqual(self.job_now()["status"], "pr_open")


class BeforeThePressTests(RefreshCase):
    def conflict(self, head=HEAD):
        return refresh.conflicts(self.jobs, self.f.buildbox, self.id, {"head_sha": head})

    def test_the_machine_is_told_what_to_try(self):
        self.finished()
        [one] = refresh.to_look_at(self.jobs, self.f.buildbox)["results"]
        self.assertEqual((one["job_id"], one["head_sha"], one["base_sha"], one["base_branch"]), (self.id, HEAD, BASE, "main"))

    def test_a_conflict_is_put_right_before_it_is_read_and_nothing_is_accepted(self):
        self.finished()
        self.assertEqual(self.conflict(), {"started": True})
        self.assertFalse(self.job_now()["refresh"]["asked"])
        self.refreshed(["app.py"])
        self.advance(ANSWER, NEW_HEAD)
        self.assertEqual(self.checked(SAME)["status"], "in_review")
        self.assertEqual(self.kinds("job.accepted") + self.kinds("job.accepted_unchanged"), [])

    def test_another_commit_or_another_machine_is_refused(self):
        self.finished()
        with self.assertRaises(ServiceError):
            self.conflict(MOVED)
        with self.assertRaises(ServiceError):
            refresh.conflicts(self.jobs, self.f.desk, self.id, {"head_sha": HEAD})

    def test_a_round_that_fails_leaves_the_result_and_is_not_started_again_for_it(self):
        self.finished()
        self.conflict()
        job = self.jobs.claim(self.f.buildbox, {"graph_versions": [3], "refreshes": True})["job"]
        self.round = job["round"]
        self.jobs.start(self.f.buildbox, self.id, {"session_id": SESSION_A, "branch": self.branch})
        self.report("failed", note="no room")
        self.assertEqual((self.job_now()["status"], self.job_now()["head_sha"]), ("in_review", HEAD))
        self.assertEqual(self.conflict(), {"started": False})


class SameChangeTests(RefreshCase):
    def same(self, before, after, **fields):
        one = dict(diff=before, diff_truncated=False, base_branch="main")
        return refresh.same_change(one, dict(one, diff=after, **fields))

    def test_place_and_surroundings_may_differ_and_lines_may_not(self):
        self.assertTrue(self.same(DIFF, SAME))
        self.assertFalse(self.same(DIFF, OTHER))
        self.assertFalse(self.same(DIFF, DIFF.replace("app.py", "b.py")))

    def test_what_cannot_be_compared_is_not_the_same(self):
        self.assertFalse(self.same(DIFF, SAME, diff_truncated=True))
        self.assertFalse(self.same("", ""))

    def test_a_binary_file_is_compared_by_its_content(self):
        binary = "diff --git a/x b/x\nindex 111..222 100644\nBinary files a/x and b/x differ\n"
        self.assertTrue(self.same(binary, binary.replace("111..", "333..")))
        self.assertFalse(self.same(binary, binary.replace("..222", "..444")))

    def test_an_added_line_that_looks_like_a_header_still_counts(self):
        self.assertFalse(self.same(DIFF, DIFF + "+++ b/app.py\n"))
