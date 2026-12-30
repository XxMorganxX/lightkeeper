"""The decision record and its long copy (SPEC, The trace)."""
import json
import os
import pathlib
import shutil
import sqlite3
import tempfile
import unittest
import unittest.mock

from queue_service import decisions, deliveries
from queue_service.api import ROUTES
from queue_service.decision_archive import DecisionArchive, on_a_mounted_drive
from queue_service.errors import ServiceError
from queue_service.store import Store
from queue_service.keys import APPROVER, Caller
from tests.queue_service.support import REPO, SHA_1, ServiceFixture

TASK = "tracker:ITEM-9"

# What each approver call records. A new one fails the test below until somebody has decided this.
RECORDED = {
    "learnings.post_keep": "learnings.kept", "learnings.post_dismiss": "learnings.dismissed", "learnings.post_reopen": "learnings.reopened", "learnings.post_task": "learnings.task_made",
    "learnings.post_confirm": "learnings.group_confirmed", "learnings.post_decline": "learnings.group_declined",
    "release": "job.released", "approve_plan": "job.plan_approved", "add_watch": "research.watch_added",
    "remove_watch": "research.watch_removed", "accept": "job.accepted", "withdraw": "job.delivery_withdrawn", "merge": "job.approved",
    "send_back": "job.sent_back",
    "prefer_machine": "machine.preferred", "set_triage_mode": "triage.mode_set", "reject": "job.rejected", "requeue": "job.requeued", "cancel": "job.cancelled",
    "restore_from_trash": "trash.restored", "graph_decision": "graph.decision", "scout_feedback": "scout.approved",
    "add_scout": "scout.added", "update_scout": "scout.changed",
    "pause_scout": "scout.paused", "resume_scout": "scout.resumed",
    "remove_scout": "scout.removed", "run_scout": "scout_run.queued",
    "change_projects": "scout_project.changed",
    "cancel_scout_run": "scout_run.cancelled", "approve_scout_task": "scout_task.approved",
    "dismiss_scout_task": "scout_task.dismissed",
    "task_lake.post_approve": "task_lake.approved", "task_lake.post_reject": "task_lake.rejected",
    "task_lake.post_redirect": "task_lake.redirected", "task_lake.post_idea_retry": "task_lake.retried",
    "task_lake.post_dump_retry": "task_lake.retried",
    "task_lake.post_dump_delete": "task_lake.deleted", "task_lake.post_dump_restore": "task_lake.restored",
    "discussions.post_keep": "discussions.detail_kept", "discussions.post_drop": "discussions.detail_dropped",
    "task_sources.post_source": "task_sources.added", "task_sources.post_settings": "task_sources.settings_changed",
    "task_sources.post_remove": "task_sources.removed", "task_sources.post_approve": "task_sources.approved",
    "task_sources.post_decline": "task_sources.declined", "task_sources.post_finish": "task_sources.finished",
    "task_sources.post_close_done": "task_sources.finished",
}
DECIDES_NOTHING = {"empty_trash", "start_fix", "post_scout_signal", "discussions.post_open", "discussions.post_ask",
                   "discussions.post_stop", "discussions.post_close", "discussions.post_detail",
                   "report_failed_action", "mark_notifications_seen", "create_key", "confirm_key", "rotate_key", "revoke_key"}


class DecisionCase(unittest.TestCase):
    def setUp(self):
        self.f = ServiceFixture()
        self.addCleanup(self.f.cleanup)
        self.triager = Caller("buildbox-triage", "triager", None)
        self.f.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": [REPO]})

    def recorded(self, **where):
        found = self.f.jobs.read_decisions(0, 0, 500)["decisions"]
        return [d for d in found if all(d[key] == value for key, value in where.items())]

    def advise(self, **fields):
        body = {"decision": "ask", "recommendation": "run", "key": "a" * 64, "reason": "Small and bounded", "confidence": 0.81,
                "size": "small", "outside_effects": False, "model": "opus"}
        self.f.jobs.triage_report(self.triager, dict(body, **fields))


class RecordTests(DecisionCase):
    def test_a_release_keeps_the_order_and_what_triage_had_advised(self):
        job = self.f.add_job(prompt="Fix the retry loop.")
        self.advise(job_id=job["id"], confidence=0.4)
        self.advise(job_id=job["id"])
        self.f.jobs.release(self.f.approver, job["id"])
        [row] = self.recorded()
        self.assertEqual((row["gate"], row["choice"], row["subject"], row["backfilled"], row["part_of"]),
                         ("start", "yes", job["id"], False, None))
        self.assertEqual(row["about"]["job"]["prompt"], "Fix the retry loop.")
        self.assertEqual((row["advice"]["recommendation"], row["advice"]["confidence"]), ("run", 0.81))

    def test_the_record_keeps_what_it_was_when_the_job_changes_afterwards(self):
        job = self.f.add_released_job()
        self.f.run_to_review(self.f.buildbox, job["id"])
        self.f.jobs.send_back(self.f.approver, job["id"], {"note": "Keep the old name."})
        self.f.jobs.cancel(self.f.approver, job["id"], {"note": "Not needed."})
        [back] = self.recorded(kind="job.sent_back")
        self.assertEqual((back["gate"], back["choice"], back["note"]), ("land", "change", "Keep the old name."))
        self.assertEqual(back["about"]["job"]["head_sha"], SHA_1)
        self.assertEqual(back["about"]["run"]["status"], "completed")
        self.assertEqual([(d["gate"], d["choice"]) for d in self.recorded()][-1:], [("run", "no")])

    def test_cancelling_what_never_ran_is_a_no_to_starting_it(self):
        job = self.f.add_job()
        self.f.jobs.cancel(self.f.approver, job["id"], {})
        self.assertEqual([(d["gate"], d["choice"]) for d in self.recorded()], [("start", "no")])

    def test_what_others_do_is_not_the_owners_decision(self):
        job = self.f.add_released_job()
        self.f.run_to_review(self.f.buildbox, job["id"])
        self.assertEqual([d["kind"] for d in self.recorded()], ["job.released"])

    def test_accepting_and_merging_are_decisions_and_their_results_none(self):
        job = self.f.add_released_job()
        self.f.run_to_pull_request(self.f.buildbox, job["id"])
        self.f.press_merge(self.f.approver, job["id"])
        self.assertIn("job.merged", self.f.event_kinds())
        self.assertEqual([(d["gate"], d["choice"]) for d in self.recorded()], [("start", "yes"), ("land", "yes"), ("land", "yes")])

    def test_taking_a_yes_back_is_a_change_of_mind(self):
        job = self.f.add_released_job()
        self.f.run_to_review(self.f.buildbox, job["id"])
        self.f.accept(job["id"])
        deliveries.withdraw(self.f.jobs, self.f.approver, job["id"], {})
        self.assertEqual([(d["gate"], d["choice"]) for d in self.recorded()][-2:], [("land", "yes"), ("land", "change")])

    def test_a_declined_task_is_a_no_with_its_text_and_the_advice_on_it(self):
        revision = self.f.offer("ITEM-9", title="Rename the button", why="It is unclear.")[TASK]
        self.advise(task_ref=TASK)
        for _ in range(2):  # pressed again when no answer came
            self.f.sources.decline(self.f.approver, "tracker", "ITEM-9", {"revision": revision, "reason": "Not now"})
        [row] = self.recorded()
        self.assertEqual((row["gate"], row["choice"], row["subject"]), ("start", "no", TASK))
        self.assertEqual((row["about"]["thing"]["title"], row["about"]["thing"]["text"]["why"]), ("Rename the button", "It is unclear."))
        self.assertEqual(row["advice"]["confidence"], 0.81)

    def test_an_approver_event_nobody_classified_is_still_kept(self):
        self.f.config["event_summaries"]["brand.new"] = "{actor} did a new thing"
        with self.f.store.transaction() as connection:
            self.f.jobs._record(connection, self.f.approver, "brand.new", None, self.f.clock(), detail={})
        self.assertEqual([(d["gate"], d["choice"]) for d in self.recorded()], [("other", "unknown")])

    def test_a_fault_in_reading_what_surrounds_a_press_never_stops_it(self):
        with unittest.mock.patch.object(decisions, "_about", side_effect=KeyError("gone")):
            self.f.add_released_job()
        self.assertEqual((self.recorded()[0]["choice"], self.recorded()[0]["about"]["problem"]), ("yes", "KeyError: 'gone'"))

    def test_the_record_cannot_be_changed_or_deleted(self):
        self.f.add_released_job()
        for statement in ("UPDATE decisions SET choice = 'no'", "DELETE FROM decisions"):
            with self.assertRaises(sqlite3.DatabaseError), self.f.store.transaction() as connection:
                connection.execute(statement)

    def test_every_call_only_the_owner_can_make_is_accounted_for(self):
        calls = {name for method, _, roles, name in ROUTES if method == "POST" and APPROVER in roles}
        self.assertEqual(calls - set(RECORDED) - DECIDES_NOTHING, set())
        for name in calls & set(RECORDED):
            self.assertNotEqual(decisions.classify(RECORDED[name], {"decision": "disposition"}, None), decisions.OTHER, name)

    def test_reading_goes_on_after_a_number_and_from_a_time(self):
        for _ in range(3):
            self.f.add_released_job()
            self.f.clock.advance(100)
        page = self.f.jobs.read_decisions(1, 0, 1)
        self.assertEqual(([d["n"] for d in page["decisions"]], page["last"], page["archive"]), ([2], 3, None))
        since = self.f.clock() - 150
        self.assertEqual([d["n"] for d in self.f.jobs.read_decisions(0, since, 9)["decisions"]], [3])


class BackfillTests(DecisionCase):
    def test_a_database_from_before_the_record_gets_its_past_decisions_once(self):
        job = self.f.add_job()
        self.advise(job_id=job["id"])
        self.f.jobs.release(self.f.approver, job["id"])
        with self.f.store.transaction() as connection:
            connection.execute("DROP TABLE decisions")
        for _ in range(2):
            Store(self.f.state_dir, self.f.config)
        [row] = self.recorded()
        self.assertEqual((row["backfilled"], row["decided_at"], row["advice"]["confidence"]), (True, self.f.clock(), 0.81))


class ArchiveTests(DecisionCase):
    def setUp(self):
        super().setUp()
        self.drive = tempfile.mkdtemp(prefix="lk-drive-")
        self.addCleanup(shutil.rmtree, self.drive, True)
        self.is_mounted = True
        self.archive = self.new_archive()

    def new_archive(self):
        settings = dict(self.f.config["decisions"]["archive"], batch_rows=2)
        return DecisionArchive(self.f.store, os.path.join(self.drive, "lightkeeper"), settings, self.f.clock,
                               self.f.jobs.tell_archive, mounted=lambda path: self.is_mounted)

    def lines(self, folder):
        return [json.loads(line) for path in sorted(pathlib.Path(self.drive, "lightkeeper", folder).glob("2*.jsonl"))
                for line in path.read_text(encoding="utf-8").splitlines()]

    def test_everything_is_copied_once_however_often_it_runs(self):
        for _ in range(5):
            self.f.add_released_job(title="Mend the caf\u00e9")
        self.assertTrue(self.archive.copy())
        self.f.add_released_job()
        for _ in range(2):
            self.assertTrue(self.new_archive().copy())
        self.assertEqual(self.lines("decisions"), self.f.jobs.read_decisions(0, 0, 500)["decisions"])
        self.assertEqual(self.lines("trace"), self.f.events())

    def test_each_month_has_a_file_and_an_older_one_is_never_added_to(self):
        self.f.add_released_job()
        self.archive.copy()
        self.f.clock.advance(40 * 86400)
        self.f.add_released_job()
        self.archive.copy()
        self.f.clock.advance(-40 * 86400)
        self.f.add_released_job()
        self.archive.copy()
        self.assertEqual(sorted(os.listdir(os.path.join(self.drive, "lightkeeper", "decisions"))),
                         ["2027-01.jsonl", "2027-02.jsonl"])
        self.assertEqual([d["n"] for d in self.lines("decisions")], [1, 2, 3])

    def test_a_line_cut_off_when_the_drive_was_pulled_is_written_again(self):
        self.f.add_released_job(prompt="x" * 19000)
        self.f.add_released_job(prompt="y" * 19000)
        self.archive.copy()
        path = pathlib.Path(self.drive, "lightkeeper", "decisions", "2027-01.jsonl")
        path.with_name("._2027-01.jsonl").write_text("macOS")
        for left in (30000, 10):
            os.truncate(path, left)
            self.assertTrue(self.new_archive().copy())
            self.assertEqual([d["n"] for d in self.lines("decisions")], [1, 2])

    def test_another_databases_archive_is_left_alone(self):
        self.f.add_released_job()
        self.archive.copy()
        before = self.lines("decisions")
        other = ServiceFixture()
        self.addCleanup(other.cleanup)
        other.add_released_job()
        archive = DecisionArchive(other.store, self.archive.path, self.archive.settings, other.clock, other.jobs.tell_archive,
                                  mounted=lambda path: True)
        self.assertFalse(archive.copy())
        self.assertIn("does not have", archive.status()["problem"])
        self.assertEqual(self.lines("decisions"), before)

    def test_an_absent_drive_gets_nothing_and_is_told_once_until_it_is_back(self):
        self.f.add_released_job()
        self.is_mounted = False
        for _ in range(4):
            self.assertFalse(self.archive.copy())
        self.assertFalse(self.new_archive().copy() or self.new_archive().copy())
        self.assertEqual(os.listdir(self.drive), [])
        self.f.jobs.decision_archive = self.archive
        self.assertIs(self.f.jobs.read_decisions(0, 0, 1)["archive"]["ok"], False)
        self.is_mounted = True
        self.assertTrue(self.archive.copy() and self.archive.copy())
        self.assertEqual([k for k in self.f.event_kinds() if k.startswith("archive.")], ["archive.stopped", "archive.resumed"])

    def test_a_plain_folder_on_the_system_disk_is_not_a_drive(self):
        self.assertFalse(on_a_mounted_drive("/no such drive/lightkeeper"))


if __name__ == "__main__":
    unittest.main()
