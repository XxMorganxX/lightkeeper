"""The bell: what happened, read out of the trace, and how far it was read (SPEC, Trash, bell and what needs you)."""
from __future__ import annotations

import uuid

from queue_service import notifications
from queue_service.config import load_config
from queue_service.errors import ServiceError
from tests.queue_service.support import REPO, SESSION_A, SHA_2
from tests.queue_service.test_api import ServerTestCase
from tests.queue_service.test_failures import FailureCase
from tests.queue_service.test_fixes import ALL, FixTestCase


def press(**fields):
    return dict({"press": str(uuid.uuid4()), "message": "Merge failed."}, **fields)


class HistoryTests(FailureCase):
    def told(self, before=None, limit=30):
        return self.jobs.notifications(before, limit)

    def whats(self):
        return [item["what"] for item in self.told()["items"]]

    def test_a_run_tried_again_and_then_given_up_is_two_entries_newest_first(self):
        job = self.running()
        self.fail(job, "timed_out", note="ran `make` for an hour\nand more")
        self.fx.clock.advance(31)
        self.beat()
        self.fail(self.running(job), "timed_out")
        last, first, held = self.told()["items"]
        self.assertEqual((last["what"], last["tone"]), ("The run took too long and was stopped.", "bad"))
        self.assertEqual((first["what"], first["tone"]),
                         ("The run took too long and was stopped. Lightkeeper is trying it again.", "work"))
        self.assertEqual((first["title"], first["repo"], first["machine"], first["job"], first["why"]),
                         ("Fix the thing", REPO, "buildbox", job["id"], "ran make for an hour and more"))
        self.assertEqual(held["what"], "It waits for your release.")

    def test_an_unknown_failure_still_gets_words(self):
        self.fail(self.running(), "brand_new")
        self.assertEqual(self.whats()[0], "The run failed.")

    def test_a_failed_round_says_the_changes_were_not_made(self):
        job = self.fx.add_released_job()
        self.fx.run_to_review(self.fx.buildbox, job["id"])
        self.jobs.send_back(self.fx.approver, job["id"], {"note": "Rename it"})
        claimed = self.jobs.claim(self.fx.buildbox, ALL)["job"]
        self.jobs.start(self.fx.buildbox, job["id"], {"session_id": SESSION_A, "branch": claimed["branch"]})
        self.fail(job, "worker_restarted")
        self.assertEqual(self.whats()[0], "The changes you asked for were not made.")

    def test_pages_do_not_overlap_and_the_last_has_no_next(self):
        for number in range(5):
            self.fx.add_job(title="Job %d" % number)
        seen, before = [], None
        while True:
            page = self.told(before, 2)
            seen += [item["title"] for item in page["items"]]
            before = page["next"]
            if before is None:
                break
        self.assertEqual(seen, ["Job 4", "Job 3", "Job 2", "Job 1", "Job 0"])

    def test_more_untold_events_than_one_scan_do_not_hide_older_entries(self):
        self.fx.add_job(title="Old")
        with self.fx.store.transaction() as db:
            for _ in range(notifications.SCAN_ROWS + 5):
                self.jobs._record(db, self.fx.sender, "job.enqueued", None, 1.0, detail={"status": "queued"},
                                  fields={"job_id": "-", "repo": "-", "title": "-"})
        self.assertEqual([item["title"] for item in self.told()["items"]], ["Old"])

    def test_a_machine_that_stops_and_starts_taking_work_is_told_without_a_job(self):
        for number, kind in ((1, "worker.waiting"), (2, "worker.has_room")):
            self.jobs.append_worker_events(self.fx.buildbox, {"events": [
                {"id": "ev-%d" % number, "kind": kind, "ts": self.fx.clock.now, "job_id": None, "summary": "s",
                 "detail": {"reason": "Little memory left"}}]})
        self.assertEqual(self.whats(), ["buildbox takes work again.", "buildbox takes no new work."])
        self.assertIsNone(self.told()["items"][0]["job"])

    def test_a_machine_that_did_not_hold_an_agent_in_is_told_and_so_is_its_recovery(self):
        for number, kind, detail in ((1, "worker.isolation_passed", {"after_failure": False}),
                                     (2, "worker.isolation_failed", {"reason": "It got through: write into the home folder"}),
                                     (3, "worker.isolation_passed", {"after_failure": True})):
            self.jobs.append_worker_events(self.fx.buildbox, {"events": [
                {"id": "ev-%d" % number, "kind": kind, "ts": self.fx.clock.now, "job_id": None, "summary": "s", "detail": detail}]})
        self.assertEqual(self.whats(), ["buildbox takes work again.",
                                        "The isolation check did not pass on buildbox, so no agent runs there."])
        self.assertEqual(self.told()["items"][1]["why"], "It got through: write into the home folder")

    def test_every_kind_has_words(self):
        words = load_config()["notifications"]["words"]
        for kind, reads in notifications.KINDS.items():
            for detail in ({}, {"tries": 3}, {"retry_scheduled": True}, {"kept_in_review": True}, {"status": "held", "to_status": "held"},
                           {"result": "updated"}, {"fix_job": "jb_1"}, {"after_failure": True}):
                found = reads(detail)
                self.assertTrue(found is None or found in words, (kind, detail, found))


class SeenTests(FailureCase):
    def state(self):
        answer = self.jobs.notifications(None, 30)
        return answer["seen"], answer["unread"]

    def test_reading_clears_the_number_and_not_the_list(self):
        self.fx.add_job(title="A")
        self.fx.add_job(title="B")
        newest, older = [item["seq"] for item in self.jobs.notifications(None, 30)["items"]]
        self.assertEqual(self.state(), (0, 2))
        self.assertEqual(self.jobs.mark_notifications_seen(self.fx.approver, {"seq": older}), {"seen": older, "unread": 1})
        self.jobs.mark_notifications_seen(self.fx.approver, {"seq": newest})
        self.assertEqual(self.state(), (newest, 0))
        self.assertEqual(len(self.jobs.notifications(None, 30)["items"]), 2)

    def test_the_mark_only_moves_forward_and_only_then_leaves_an_event(self):
        self.fx.add_job()
        seq = self.jobs.notifications(None, 1)["items"][0]["seq"]
        for given in (seq, seq, 1):
            self.assertEqual(self.jobs.mark_notifications_seen(self.fx.approver, {"seq": given})["seen"], seq)
        self.assertEqual(self.fx.event_kinds().count("notifications.seen"), 1)

    def test_a_mark_past_the_end_does_not_hide_what_comes_later(self):
        self.fx.add_job()
        self.jobs.mark_notifications_seen(self.fx.approver, {"seq": 10 ** 12})
        self.fx.add_job()
        self.assertEqual(self.state()[1], 1)

    def test_only_a_whole_number_is_a_mark(self):
        for wrong in (None, 0, -1, True, "4", 1.5):
            with self.assertRaises(ServiceError):
                self.jobs.mark_notifications_seen(self.fx.approver, {"seq": wrong})

    def test_the_count_stops_at_its_limit(self):
        self.fx.config["notifications"]["unread_max"] = 2
        for _ in range(4):
            self.fx.add_job()
        self.assertEqual(self.state()[1], 2)


class FailedPressTests(FailureCase):
    def test_a_press_that_failed_is_kept_with_its_diagnosis_once(self):
        job = self.fx.add_job()
        told = press(message="Merge failed.\nCheck `ci`", explanation="The branch may be behind.", next="Check the pull request.",
                     job_id=job["id"])
        for _ in range(2):  # the page tells it again when no answer came
            self.assertEqual(self.jobs.report_failed_action(self.fx.approver, told), {"recorded": True})
        item, _ = self.jobs.notifications(None, 30)["items"]
        self.assertEqual((item["kind"], item["what"], item["why"], item["next"], item["job"], item["title"]),
                         ("action_failed", "Merge failed. Check ci", "The branch may be behind.", "Check the pull request.",
                          job["id"], "Fix the thing"))
        self.assertEqual(self.jobs.get_job(job["id"])["status"], "held")

    def test_neither_reading_nor_a_failed_press_is_a_decision(self):
        self.jobs.report_failed_action(self.fx.approver, press())
        self.jobs.mark_notifications_seen(self.fx.approver, {"seq": 1})
        self.assertEqual(self.jobs.read_decisions(0, 0, 10)["decisions"], [])

    def test_a_press_about_no_job_is_kept_too_and_an_unsound_one_is_refused(self):
        self.jobs.report_failed_action(self.fx.approver, press())
        self.assertIsNone(self.jobs.notifications(None, 30)["items"][0]["job"])
        for wrong in ({"press": "x"}, {"message": None}, {"message": "x" * 1001}, {"job_id": "jb_000000000000"}, {"next": 4}):
            with self.assertRaises(ServiceError):
                self.jobs.report_failed_action(self.fx.approver, press(**wrong))


class MergeTests(FixTestCase):
    def test_a_refused_merge_its_session_and_the_end_of_it_are_told_once_each(self):
        job = self.pull_request(1, SHA_2)
        self.fail_merge(job)
        fix = self.running_fix(job)
        self.jobs.report(self.fx.buildbox, fix["id"], {"outcome": "fix", "fixes": [
            {"job": job["id"], "result": "unchanged", "note": "Needs a decision"}]})
        items = [item for item in self.jobs.notifications(None, 30)["items"] if item["job"] == job["id"]]
        self.assertEqual([item["kind"] for item in items][:3], ["fix_unchanged", "fix_started", "merge_failed"])
        self.assertEqual((items[0]["why"], items[1]["session"], items[2]["tone"]), ("Needs a decision", fix["id"], "bad"))

    def test_a_merge_that_got_no_answer_says_how_often_it_was_tried(self):
        self.jobs.sleep = lambda seconds: None
        job = self.pull_request(1, SHA_2)
        self.fail_merge(job, "error connecting to api.github.com")
        self.assertEqual(self.jobs.notifications(None, 1)["items"][0]["what"], "The merge failed after 3 tries.")
        self.fx.press_merge(self.fx.approver, job["id"], {"head_sha": SHA_2})
        self.assertEqual(self.jobs.notifications(None, 1)["items"][0]["what"], "Merged.")


class HttpTests(ServerTestCase):
    def test_who_reads_everything_reads_it_and_only_an_approver_writes(self):
        for token in (self.sender, self.reader, self.approver):
            status, answer = self.request("GET", "/v1/notifications?limit=5", token)
            self.assertEqual((status, answer), (200, {"items": [], "next": None, "seen": 0, "unread": 0}))
        for path, body in (("/v1/notifications", press()), ("/v1/notifications/seen", {"seq": 1})):
            self.assertEqual(self.request("POST", path, self.buildbox, body)[0], 403)
            self.assertEqual(self.request("POST", path, self.approver, body)[0], 200)
        for query in ("limit=0", "before=x"):
            self.assertEqual(self.request("GET", "/v1/notifications?" + query, self.approver)[0], 400)
