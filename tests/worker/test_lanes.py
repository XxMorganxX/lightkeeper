"""Several things at once in one worker (SPEC, The worker)."""

from __future__ import annotations

import json
import os
import signal
import threading
import time
import unittest
from unittest.mock import patch

from tests.worker import fake_claude
from tests.worker.fakes import make_job
from tests.worker.helpers import git, make_origin_and_clone
from tests.worker.test_loop import LoopTestCase as _LoopTestCase
from worker.lanes import AtWork, Asking
from worker.room import Room
from worker.run_folder import RunFolder
from worker.service_client import ServiceError

ONE, TWO, THREE = "jb_00000000000a", "jb_00000000000b", "jb_00000000000c"
LIMIT = 60  # far more than anything here needs, for a busy machine


def eventually(true, what):
    deadline = time.time() + LIMIT
    while not true():
        if time.time() > deadline:
            raise AssertionError("never happened: " + what)
        time.sleep(0.02)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class Overlap:
    """Stands in for the work on a job. Says how many were under way together."""

    def __init__(self, wait_for=1):
        self.lock, self.now, self.most, self.seen = threading.Lock(), [], 0, []
        self.together = threading.Event()
        self.wait_for = wait_for

    def __call__(self, job, *_):
        with self.lock:
            self.now.append((job["id"], job["repo"].lower()))
            self.seen.append(job["id"])
            self.most = max(self.most, len(self.now))
            if len(self.now) >= self.wait_for:
                self.together.set()
        self.together.wait(LIMIT)
        time.sleep(0.05)
        with self.lock:
            self.now.remove((job["id"], job["repo"].lower()))


class LanesTestCase(_LoopTestCase):
    def setUp(self):
        super().setUp()
        (self.root / "other").mkdir()
        self.other_origin, self.other_clone, _ = make_origin_and_clone(self.root / "other", "octo/other")

    def lanes(self, places, **config):
        self.build(folders=[self.clone, self.other_clone],
                   sessions_at_once=places, **dict({"poll_seconds": 0.02}, **config))

    def offer(self, job_id, repo="octo/demo", **fields):
        self.service.add_job(make_job(job_id, repo=repo, **fields))
        self.service.offer(job_id)

    def without_the_work(self, wait_for=1):
        work = Overlap(wait_for)

        self.worker.process = lambda job, resume, feedback, held: work(job)
        return work

    def run_until(self, true, what):
        """The worker as it runs, until `true()`; then a stop that lets the work in hand end."""
        running = threading.Thread(target=self.worker.run_forever, daemon=True)
        running.start()
        try:
            eventually(true, what)
        finally:
            self.worker.stop()
            running.join(LIMIT)
        self.assertFalse(running.is_alive())


class SideBySideTests(LanesTestCase):
    def test_runs_in_one_repo_and_another_go_on_together_and_all_have_results(self):
        # Each run waits, up to a limit, until it sees that the other has started.
        started, met = self.root / "started", self.root / "met"
        self.scenario(commit=True, shell=[
            "echo x >> %s; n=0; while [ $(wc -l < %s) -lt 3 ] && [ $n -lt 250 ]; do sleep 0.1; n=$((n+1)); done;"
            " [ $(wc -l < %s) -lt 3 ] || echo x >> %s" % (started, started, started, met)])
        self.lanes(100, turn_timeout_seconds=LIMIT)
        self.offer(ONE)
        self.offer(TWO)
        self.offer(THREE, "octo/other")
        self.run_until(lambda: len(self.service.reports) == 3, "three reports")
        self.assertEqual(met.read_text(), "x\nx\nx\n")
        self.assertEqual({report["job_id"]: report["outcome"] for report in self.service.reports}, {ONE: "ready", TWO: "ready", THREE: "ready"})
        homes = {call["cwd"] for call in fake_claude.calls(self.bin)}
        self.assertEqual(homes, {str(self.worktrees / (job + "-1")) for job in (ONE, TWO, THREE)})
        # Nothing of any run is in the machine's own clone.
        for clone in (self.clone, self.root / "repos" / "octo" / "demo"):
            self.assertEqual(git(["for-each-ref", "refs/heads"], cwd=clone).count("lightkeeper/"), 0)

    def test_no_more_run_together_than_there_are_places(self):
        self.lanes(2)
        work = self.without_the_work(wait_for=2)
        for number, job_id in enumerate((ONE, TWO, THREE)):
            self.offer(job_id, "octo/r%d" % number)
        self.run_until(lambda: len(work.seen) == 3 and not work.now, "three jobs")
        self.assertEqual(work.most, 2)

    def test_lanes_are_started_as_there_is_work_and_end_after_it(self):
        self.lanes(1000)
        work = self.without_the_work(wait_for=12)
        most = []
        for number in range(12):
            self.offer("jb_%012x" % number)
        self.run_until(lambda: most.append(len(self.worker._lanes)) or (
            len(work.seen) == 12 and not work.now and len(self.worker._lanes) == 1), "twelve jobs, then one lane")
        self.assertEqual((work.most, max(most)), (12, 13))

    def test_starts_are_a_moment_apart(self):
        self.lanes(10, start_gap_seconds=0.3)
        work, at = self.without_the_work(), []
        self.worker.process = lambda job, *_: at.append(time.monotonic()) or work(job)
        for job_id in (ONE, TWO, THREE):
            self.offer(job_id)
        self.run_until(lambda: len(at) == 3, "three starts")
        self.assertGreaterEqual(min(b - a for a, b in zip(at, at[1:])), 0.25)

    def test_free_lanes_ask_one_at_a_time(self):
        self.lanes(3)
        asking, most, claims = [], [], []
        claim = self.service.claim

        def slow_claim():
            asking.append(1)
            most.append(len(asking))
            time.sleep(0.02)
            asking.pop()
            claims.append(1)
            return claim()
        self.service.claim = slow_claim
        self.run_until(lambda: len(claims) > 10, "ten claims")
        self.assertEqual(max(most), 1)

    def test_what_goes_wrong_in_one_lane_leaves_the_worker_running(self):
        self.lanes(2)
        broken = [RuntimeError("odd")]
        clean = self.worker.clean_up_finished_runs

        def once_broken():
            if broken:
                raise broken.pop()
            clean()
        self.worker.clean_up_finished_runs = once_broken
        work = self.without_the_work()
        self.offer(ONE)
        with self.assertLogs("lightkeeper.worker", "ERROR"):
            self.run_until(lambda: work.seen == [ONE], "the job")

    def test_the_number_of_places_is_the_machines_own_or_the_configs(self):
        self.lanes(2)
        self.assertEqual((self.worker.places, self.service.sessions_at_once), (2, 2))
        self.machine.sessions_at_once = 5
        own = type(self.worker)(self.config, self.machine, "buildbox", str(self.state_dir), self.service, self.worker.runner,
                                self.prs, self.worker.git, self.worker.outbox, self.worker.repo_root)
        self.assertEqual((own.places, self.service.sessions_at_once), (5, 5))


class RoomTests(LanesTestCase):
    def test_a_machine_with_no_room_takes_nothing_says_so_once_and_starts_again(self):
        self.lanes(5)
        work, short = self.without_the_work(), [("memory", "3% of memory is free")]
        self.worker.room.problem = lambda: short[0]
        self.offer(ONE)
        for _ in range(3):
            self.assertFalse(self.worker.run_once())
        self.assertEqual((work.seen, self.service.has_room), ([], False))
        short[0] = None
        self.worker.run_once()
        self.assertEqual((work.seen, self.service.has_room), ([ONE], True))
        self.assertEqual([kind for kind in self.service.kinds() if kind in ("worker.waiting", "worker.has_room")],
                         ["worker.waiting", "worker.has_room"])

    def test_a_turn_the_plans_limit_refused_stops_new_work_until_the_login_is_read_again(self):
        self.lanes(1)
        self.worker.reporter = type("Reporter", (), {"runs_login": ("ready", 100.0)})()
        self.assertTrue(self.worker.has_room())
        self.worker.runner.limited_at = 200.0
        self.assertFalse(self.worker.has_room())
        self.worker.reporter.runs_login = ("ready", 300.0)
        self.assertTrue(self.worker.has_room())
        self.worker.reporter.runs_login = ("expired", 400.0)
        self.assertFalse(self.worker.has_room())

    def room(self, memory=90.0, disk=900.0, load=0.1, state="ready"):
        settings = dict(self.config["room"], memory_free_percent_min=20, disk_free_gb_min=20, load_per_core_max=2, margin=1.5)
        seen = {"memory": memory, "disk": disk, "load": load}
        for name, what in (("memory_free_percent", "memory"), ("load_per_core", "load")):
            self.enterContextManager(patch("worker.room." + name, lambda what=what: seen[what]))
        self.enterContextManager(patch("worker.room.disk_free_gb", lambda folder: seen["disk"]))
        return Room(settings, "/", lambda: state), seen

    def enterContextManager(self, manager):
        manager.start()
        self.addCleanup(manager.stop)

    def test_each_shortage_is_found_and_what_cannot_be_asked_is_none(self):
        for short, fields in ((None, {}), ("memory", {"memory": 19}), ("disk", {"disk": 19}), ("load", {"load": 2.1}),
                              ("login", {"state": "limited"}), ("login", {"state": "signed_out"}), (None, {"state": "error"}),
                              (None, {"memory": None, "disk": None, "load": None, "state": None})):
            with self.subTest(**fields):
                self.assertEqual((self.room(**fields)[0].problem() or (None,))[0], short)

    def test_a_full_disk_says_how_much_is_wanted(self):
        room, seen = self.room(disk=8)
        self.assertEqual(room.problem()[1], "8 GB of disk is free, and work starts at 20 GB")
        seen["disk"] = 25  # above the limit, and not yet far enough above it to start again
        self.assertEqual(room.problem()[1], "25 GB of disk is free, and work starts at 30 GB")

    def test_it_starts_again_only_with_some_to_spare(self):
        room, seen = self.room(memory=19)
        found = [room.problem()[0]]
        for seen["memory"] in (25, 31, 25):
            found.append((room.problem() or (None,))[0])
        self.assertEqual(found, ["memory", "memory", None, None])


class HousekeepingTests(LanesTestCase):
    def test_the_asking_lane_leaves_alone_what_another_lane_has(self):
        self.lanes(2)
        self.offer(ONE)
        self.worker.run_once()
        self.service.jobs[ONE]["status"] = "cancelled"
        worktree = self.worktrees / (ONE + "-1")
        self.worker._write_pending(ONE, {"job_id": ONE, "body": {"outcome": "failed"}, "transcript": None})

        def reports():
            return len([call for call in self.service.calls if call[0] == "report"])
        before = reports()
        with self.worker.at_work.on(ONE):
            self.worker.run_once()
            self.assertTrue(worktree.is_dir())
            self.assertEqual(reports(), before)
        self.worker.run_once()
        self.assertFalse(worktree.exists())
        self.assertFalse(os.path.exists(self.worker._pending_path(ONE)))

    def test_only_copies_of_runs_that_are_over_are_removed(self):
        at_work, copies = AtWork(), self.root / "copies"
        for name in ("scout-sr_a-1", "scout-sr_a-film-1", "scout-sr_b-1", "other-sr_b"):
            (copies / name).mkdir(parents=True)
        with at_work.on("sr_a"):
            at_work.remove_leftover_copies(str(copies), "scout-")
        self.assertEqual(sorted(os.listdir(str(copies))), ["other-sr_b", "scout-sr_a-1", "scout-sr_a-film-1"])


class StopTests(LanesTestCase):
    def test_a_stop_kills_every_session_and_reports_none_of_them(self):
        self.scenario(sleep_seconds=300)
        self.lanes(2, turn_timeout_seconds=300)
        self.offer(ONE)
        self.offer(TWO, "octo/other")
        pids = []

        def stop_when_both_run():
            try:
                eventually(lambda: (self.bin / "claude.calls").exists() and len(fake_claude.calls(self.bin)) == 2,
                           "two sessions")
                pids.extend(json.loads(path.read_text())["pid"]
                            for path in (self.state_dir / "runs").glob("*/turn-0.process"))
            finally:
                os.kill(os.getpid(), signal.SIGUSR1)

        def told_to_stop(*_):
            raise SystemExit(143)
        self.addCleanup(signal.signal, signal.SIGUSR1, signal.signal(signal.SIGUSR1, told_to_stop))
        threading.Thread(target=stop_when_both_run, daemon=True).start()
        with self.assertRaises(SystemExit):
            self.worker.run_forever()
        self.assertEqual(len(pids), 2)
        self.assertEqual([alive(pid) for pid in pids], [False, False])
        self.assertEqual([job["status"] for job in self.service.jobs.values()], ["running", "running"])
        self.assertEqual(self.service.reports, [])

    def test_a_stop_ends_a_setup_command_and_what_it_started(self):
        self.lanes(1)
        child = self.root / "child"

        def stop_once_started():
            eventually(lambda: child.exists() and child.read_text().strip(), "the command's own child")
            self.worker._abandoned.set()
        threading.Thread(target=stop_once_started, daemon=True).start()
        with self.assertRaises(SystemExit):
            self.worker._run_to_end(["/bin/sh", "-c", "sleep 300 & echo $! > child; wait"], str(self.root), 200)
        eventually(lambda: not alive(int(child.read_text())), "the end of what the command started")


class FinishTests(LanesTestCase):
    """What an update and `lightkeeper restart` ask of a worker."""

    def test_what_runs_is_finished_and_nothing_new_is_taken(self):
        self.lanes(1)
        work, may_end = [], threading.Event()
        self.worker.process = lambda job, *_: (work.append(job["id"]), may_end.wait(LIMIT))
        self.offer(ONE)
        running = threading.Thread(target=self.worker.run_forever, daemon=True)
        running.start()
        eventually(lambda: work == [ONE], "the first job")
        self.worker.finish()
        self.assertFalse(self.service.has_room, "or the service would keep work for this machine")
        self.assertIn("newer Lightkeeper", self.service.waiting_for)
        self.offer(TWO, "octo/other")
        time.sleep(0.2)
        self.assertTrue(running.is_alive())
        may_end.set()
        running.join(LIMIT)
        self.assertFalse(running.is_alive())
        self.assertEqual(work, [ONE])

    def test_a_worker_with_nothing_to_do_ends_at_once(self):
        self.lanes(3)
        running = threading.Thread(target=self.worker.run_forever, daemon=True)
        running.start()
        eventually(lambda: self.worker._recovered, "the start")
        self.worker.finish()
        running.join(LIMIT)
        self.assertFalse(running.is_alive())

    def test_an_answer_in_a_discussion_is_waited_for(self):
        self.lanes(1)
        self.worker.discussion_turns.start = lambda stopping: setattr(self.worker.discussion_turns, "at_work", True)
        running = threading.Thread(target=self.worker.run_forever, daemon=True)
        running.start()
        self.worker.finish()
        time.sleep(0.2)
        self.assertTrue(running.is_alive())
        self.worker.discussion_turns.at_work = False
        running.join(LIMIT)
        self.assertFalse(running.is_alive())


class BlockedTests(LanesTestCase):
    """A machine that has not proved that it holds an agent in (`isolation_check`)."""

    def setUp(self):
        super().setUp()
        self.lanes(2)
        self.proof.reason = "Isolation does not hold on this machine"

    def test_it_asks_for_no_work_and_each_heartbeat_says_why(self):
        work, said = self.without_the_work(), []
        heartbeat = self.service.heartbeat
        self.service.heartbeat = lambda held: said.append(self.service.why_blocked()) or heartbeat(held)
        self.offer(ONE)
        self.assertFalse(self.worker.run_once())
        self.assertNotIn("claim", [call[0] for call in self.service.calls])
        self.proof.reason = None
        self.assertTrue(self.worker.run_once())
        self.assertEqual((work.seen, said), ([ONE], ["Isolation does not hold on this machine", None]))

    def test_a_graph_left_by_the_last_process_waits_for_the_proof(self):
        self.worker._recovered = True
        self.worker._to_resume = [(make_job(ONE), None, {})]
        resumed = []
        self.worker._resume_graph = lambda job, folder, meta: resumed.append(job["id"])
        self.service.add_job(make_job(ONE, status="running", machine="buildbox"))
        self.worker.run_once()
        self.assertEqual((resumed, len(self.worker._to_resume)), ([], 1))
        self.proof.reason = None
        self.worker.run_once()
        self.assertEqual(resumed, [ONE])

    def test_no_discussion_is_asked_for_either(self):
        self.worker._recovered = True
        asked, stopping = [], threading.Event()
        self.worker.discussion_turns.settings = dict(self.worker.discussion_turns.settings, poll_seconds=0.01)
        self.worker.discussion_turns.run_one = lambda: asked.append(1) or stopping.set()
        lane = threading.Thread(target=self.worker.discussion_turns._run, args=(stopping,), daemon=True)
        lane.start()
        lane.join(0.3)
        self.assertEqual(asked, [])
        self.proof.reason = None
        lane.join(LIMIT)
        self.assertEqual(asked, [1])

    def test_it_goes_on_saying_that_it_is_here_while_the_proof_runs(self):
        beats = threading.Event()
        heartbeat = self.service.heartbeat
        self.service.heartbeat = lambda held: beats.set() or heartbeat(held)
        self.config.values["proof_heartbeat_seconds"] = 0.01

        def slow(stop=None):
            beats.wait(LIMIT)
            self.proof.reason = None
        self.proof.ready = slow
        self.without_the_work()
        self.offer(ONE)
        self.assertTrue(self.worker.run_once())

    def test_the_proof_waits_for_a_sign_in_and_is_made_anew_after_one(self):
        self.without_the_work()
        signed_out = [("login", "Claude is signed out")]
        self.worker.room.problem = lambda: signed_out[0]
        self.worker.run_once()
        self.assertEqual((self.proof.proofs, self.proof.rechecks), (0, 0))
        signed_out[0] = None
        self.worker.run_once()
        self.assertEqual((self.proof.proofs, self.proof.rechecks), (1, 1))

    def test_what_the_proof_tells_is_traced_as_this_machines(self):
        self.proof.tell("worker.isolation_failed", reason="it got out")
        self.worker.flush()
        event, = self.service.events_of("worker.isolation_failed")
        self.assertEqual((event["job_id"], event["detail"]["reason"]), (None, "it got out"))


class ResumeTests(LanesTestCase):
    def test_graphs_left_by_the_last_process_go_on_side_by_side(self):
        self.lanes(2)
        work = Overlap(wait_for=2)
        self.worker._resume_graph = lambda job, folder, meta: work(job)
        self.worker.clean_up_finished_runs = lambda: None
        for job_id, repo in ((ONE, "octo/demo"), (TWO, "octo/other")):
            self.service.add_job(make_job(job_id, repo=repo, graph_version=2, status="running", machine="buildbox", session_id="s"))
            folder = RunFolder.for_job(self.state_dir, job_id, 1)
            folder.create()
            folder.write_meta({"job_id": job_id, "attempt": 1, "graph_round": 0, "session_id": "s",
                               "worktree_record": {"path": "x"}})
        self.run_until(lambda: len(work.seen) == 2 and not work.now, "both graphs")
        self.assertEqual(work.most, 2)

    def test_a_graph_that_is_no_longer_this_machines_is_dropped(self):
        self.lanes(1)
        self.worker._recovered = True
        self.worker._to_resume = [(make_job(ONE), None, {})]
        self.service.renew_error = ServiceError(409, "not_owner", "requeued")
        self.worker.run_once()
        self.assertEqual(self.worker._to_resume, [])


class LanePartsTests(unittest.TestCase):
    def test_giving_up_the_turn_twice_or_without_having_it_is_harmless(self):
        asking = Asking()
        asking.give_up()
        with asking:
            self.assertTrue(asking.is_mine)
            asking.give_up()
            self.assertFalse(asking.is_mine)
            asking.give_up()
        with asking:
            pass


if __name__ == "__main__":
    unittest.main()
