"""Finding and killing what a turn left behind."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
from unittest import mock

from worker import platforms, processes
from worker.platforms import ProcessToolError
from tests.worker.helpers import MachineTestCase, process_alive, wait_until_gone


class ProcessTestCase(MachineTestCase):
    def setUp(self):
        super().setUp()
        self.tree = self.folder("tree")

    def start(self, cwd=None):
        process = subprocess.Popen([sys.executable, "-c", "print('up', flush=True)\nimport time\ntime.sleep(60)"],
                                   cwd=cwd or self.tree, start_new_session=True, stdout=subprocess.PIPE)
        process.stdout.readline()
        process.stdout.close()
        # Reaped as it ends: nobody else will, and a process that is not reaped does not go away.
        reaper = threading.Thread(target=process.wait, daemon=True)
        reaper.start()
        self.addCleanup(reaper.join)
        self.addCleanup(process.kill)
        return process.pid


class SweepTests(ProcessTestCase):
    def test_what_started_since_is_killed(self):
        since = platforms.clock_now()
        pid = self.start()
        self.assertEqual([entry["pid"] for entry in processes.sweep(self.tree, since, 10)], [pid])
        self.assertTrue(wait_until_gone(pid))

    def test_what_was_there_before_or_is_elsewhere_is_left_alone(self):
        before, elsewhere = self.start(), self.start(cwd=self.root)
        self.assertEqual(processes.sweep(self.tree, platforms.clock_now() + 60, 10), [])
        self.assertEqual(processes.sweep(self.folder("other"), 0, 10), [])
        self.assertTrue(process_alive(before) and process_alive(elsewhere))

    def test_not_being_able_to_tell_is_an_error(self):
        with mock.patch.object(platforms, "processes_inside", side_effect=ProcessToolError("no list")):
            with self.assertRaises(ProcessToolError):
                processes.sweep(self.tree, 0, 10)

    def test_a_process_that_will_not_end_is_an_error(self):
        self.start()
        with mock.patch.object(processes.os, "kill"):
            with self.assertRaisesRegex(ProcessToolError, "would not end"):
                processes.sweep(self.tree, 0, 2)


class RecordedGroupTests(ProcessTestCase):
    def test_the_recorded_group_is_killed(self):
        pid = self.start()
        start = platforms.process_starts([pid])[pid].identity
        self.assertEqual(processes.kill_recorded_group(pid, start, 0), [pid])
        self.assertTrue(wait_until_gone(pid))

    def without_its_leader(self):
        """A group whose first process has ended: its number, and the process that is left."""
        shell = subprocess.Popen(["/bin/sh", "-c", "sleep 60 >/dev/null & echo $!"], start_new_session=True,
                                 stdout=subprocess.PIPE)
        left = int(shell.communicate()[0])
        self.addCleanup(lambda: process_alive(left) and os.kill(left, signal.SIGKILL))
        return shell.pid, left

    def test_what_is_left_of_a_group_is_killed_when_it_began_during_the_turn(self):
        since = platforms.clock_now()
        group, left = self.without_its_leader()
        self.assertEqual(processes.kill_recorded_group(group, "a start", since), [left])
        self.assertTrue(wait_until_gone(left))

    def test_a_group_without_its_leader_that_is_not_the_turns_is_left_alone(self):
        group, left = self.without_its_leader()
        for since in (platforms.clock_now() + 60, None, "x"):
            self.assertEqual(processes.kill_recorded_group(group, "a start", since), [])
        self.assertTrue(process_alive(left))

    def test_a_number_that_belongs_to_another_process_now_is_left_alone(self):
        pid = self.start()
        self.assertEqual(processes.kill_recorded_group(pid, "another start", 0), [])
        self.assertEqual(processes.kill_recorded_group(pid, None, 0), [])
        self.assertTrue(process_alive(pid))

    def test_a_number_that_is_no_group_of_a_turn_is_left_alone(self):
        for group in (None, 0, 1, -1, "5", True, os.getpgrp()):
            self.assertEqual(processes.kill_recorded_group(group, "x", 0), [])


class LeftRunningTests(ProcessTestCase):
    def setUp(self):
        super().setUp()
        self.path = str(self.root / "turn-0.process")

    def record(self, pid):
        processes.record_turn(self.path, pid, self.tree, platforms.clock_now() - 5)

    def test_a_turn_whose_worker_died_is_killed_once(self):
        pid = self.start()
        self.record(pid)
        self.assertEqual(processes.kill_left_running(self.path, 10), [pid])
        self.assertTrue(wait_until_gone(pid))
        self.assertEqual(processes.kill_left_running(self.path, 10), [])

    def test_a_turn_that_ended_is_not_looked_for(self):
        pid = self.start()
        self.record(pid)
        processes.mark_ended(self.path)
        self.assertEqual(processes.kill_left_running(self.path, 10), [])
        self.assertTrue(process_alive(pid))

    def test_nothing_is_looked_for_once_the_machine_was_started_again(self):
        """The numbers and, on Linux, the clock began anew: whatever they fit now is not the turn's."""
        pid = self.start()
        self.record(pid)
        with mock.patch.object(platforms, "boot_id", return_value="a later start"):
            self.assertEqual(processes.kill_left_running(self.path, 10), [])
        self.assertTrue(process_alive(pid))
        self.assertEqual(processes.kill_left_running(self.path, 10), [], "it was settled")

    def test_when_it_cannot_be_told_the_record_stays_for_another_try(self):
        pid = self.start()
        self.record(pid)
        with mock.patch.object(platforms, "group_members", side_effect=ProcessToolError("no list")):
            with self.assertRaises(ProcessToolError):
                processes.kill_left_running(self.path, 10)
        self.assertEqual(processes.kill_left_running(self.path, 10), [pid])

    def test_a_record_that_cannot_be_read_names_nothing(self):
        for text in ("{broken", json.dumps([1])):
            self.write("turn-0.process", text)
            self.assertEqual(processes.kill_left_running(self.path, 10), [])
        self.assertEqual(processes.kill_left_running(str(self.root / "none"), 10), [])
