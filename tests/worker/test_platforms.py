"""What differs between macOS and Linux. The Linux side is tested against a made-up /proc, so these run
on both."""

from __future__ import annotations

import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from worker import platforms
from tests.worker.helpers import MachineTestCase


class ThisSystemTests(MachineTestCase):
    """Against the system the tests run on."""

    def start(self, code="import time; time.sleep(30)", cwd=None):
        process = subprocess.Popen([sys.executable, "-c", code], cwd=cwd or self.root, start_new_session=True)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def test_a_process_started_now_is_on_the_same_clock_as_now(self):
        before = platforms.clock_now()
        process = self.start()
        start = platforms.process_starts([process.pid])[process.pid]
        self.assertGreaterEqual(start.at, before - 2)
        self.assertLessEqual(start.at, platforms.clock_now() + 2)

    def test_the_start_of_a_process_is_the_same_each_time_it_is_asked(self):
        process = self.start()
        first, second = (platforms.process_starts([process.pid])[process.pid].identity for _ in range(2))
        self.assertTrue(platforms.same_start(first, second))

    def test_a_process_that_has_ended_has_no_start(self):
        process = subprocess.Popen([sys.executable, "-c", ""])
        process.wait()
        self.assertEqual(platforms.process_starts([process.pid]), {})

    def test_a_start_that_was_never_recorded_is_the_same_as_no_other(self):
        self.assertFalse(platforms.same_start(None, None))
        self.assertFalse(platforms.same_start(None, "x"))

    def test_each_start_of_the_machine_has_one_name(self):
        self.assertTrue(platforms.boot_id())
        self.assertEqual(platforms.boot_id(), platforms.boot_id())

    def test_the_members_of_a_group_are_found(self):
        process = self.start()
        self.assertEqual(platforms.group_members(process.pid), [process.pid])

    def test_a_process_is_inside_the_folder_it_works_in(self):
        inside, beside = self.folder("tree"), self.folder("tree-beside")
        process, other = self.start(cwd=inside), self.start(cwd=beside)
        deadline = time.monotonic() + 5
        while process.pid not in platforms.processes_inside(inside) and time.monotonic() < deadline:
            time.sleep(0.05)
        found = platforms.processes_inside(inside)
        self.assertIn(process.pid, found)
        self.assertNotIn(other.pid, found)

    def test_a_copied_tree_shares_no_file_with_the_first_and_keeps_links_as_links(self):
        source = self.folder("source")
        self.write("source/a.txt", "one\n")
        os.symlink("a.txt", os.path.join(source, "link"))
        copy = os.path.join(self.root, "copy")
        platforms.copy_tree(source, copy)
        self.write("copy/a.txt", "two\n")
        with open(os.path.join(source, "a.txt")) as handle:
            self.assertEqual(handle.read(), "one\n")
        self.assertEqual(os.readlink(os.path.join(copy, "link")), "a.txt")
        self.assertNotEqual(os.stat(os.path.join(source, "a.txt")).st_ino, os.stat(os.path.join(copy, "a.txt")).st_ino)

    def test_a_copy_that_cp_cannot_make_is_made_another_way(self):
        self.write("source/a.txt")
        with mock.patch.object(platforms, "_CP", "/nowhere/cp"):
            platforms.copy_tree(os.path.join(self.root, "source"), os.path.join(self.root, "copy"))
        self.assertTrue(os.path.isfile(os.path.join(self.root, "copy", "a.txt")))


class ListingFailsTests(unittest.TestCase):
    """An answer that cannot be the whole truth is an error, never `nothing is there`."""

    def on_macos(self, answer):
        for patch in (mock.patch.object(platforms, "system", return_value=platforms.MACOS),
                      mock.patch.object(platforms, "_run", return_value=answer)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_list_of_open_files_without_this_process_in_it(self):
        self.on_macos("")
        with self.assertRaises(platforms.ProcessToolError):
            platforms.processes_inside("/tmp")

    def test_a_list_of_starts_without_this_process_in_it(self):
        self.on_macos("")
        with self.assertRaises(platforms.ProcessToolError):
            platforms.process_starts([1])

    def test_an_empty_list_of_groups(self):
        self.on_macos("\n")
        with self.assertRaises(platforms.ProcessToolError):
            platforms.group_members(5)

    def test_no_answer_to_which_start_of_the_machine_this_is(self):
        self.on_macos("\n")
        with self.assertRaises(platforms.ProcessToolError):
            platforms.boot_id()

    def test_a_program_that_is_not_there(self):
        with mock.patch.object(platforms, "system", return_value=platforms.MACOS), \
                mock.patch.object(platforms, "_LSOF", "/nowhere/lsof"):
            with self.assertRaisesRegex(platforms.ProcessToolError, "lsof"):
                platforms.processes_inside("/tmp")

    def test_a_second_between_two_answers_about_one_process_is_no_difference_on_macos(self):
        self.on_macos("")
        self.assertTrue(platforms.same_start("Thu Dec 24 10:00:00 2026", "Thu Dec 24 10:00:01 2026"))
        self.assertFalse(platforms.same_start("Thu Dec 24 10:00:00 2026", "Thu Dec 24 10:01:00 2026"))


class LinuxTests(MachineTestCase):
    def setUp(self):
        super().setUp()
        self.proc = self.folder("proc")
        self.write("proc/uptime", "5000.25 9000.00\n")
        self.write("proc/sys/kernel/random/boot_id", "boot-1\n")
        for patch in (mock.patch.object(platforms, "system", return_value=platforms.LINUX),
                      mock.patch.object(platforms, "_PROC", self.proc),
                      mock.patch.object(platforms.os, "sysconf", return_value=100)):
            patch.start()
            self.addCleanup(patch.stop)
        self.tree = self.folder("tree")
        self.add(os.getpid(), cwd="/")

    def add(self, pid, cwd, opened=(), group=1, ticks=1000, uid=None, name="a program (1) x", nested=False, parent=1):
        fields = ["S", "1", str(group)] + ["0"] * 16 + [str(ticks), "0"]
        self.write("proc/%d/stat" % pid, "%d (%s) %s\n" % (pid, name, " ".join(fields)))
        user = os.getuid() if uid is None else uid
        self.write("proc/%d/status" % pid, "Name:\tx\nPPid:\t%d\nUid:\t%d\t%d\t%d\t%d\nNSpid:\t%d%s\n" % (
            parent, user, user, user, user, pid, "\t2" if nested else ""))
        os.symlink(cwd, os.path.join(self.proc, str(pid), "cwd"))
        files = self.folder("proc", str(pid), "fd")
        for number, path in enumerate(opened):
            os.symlink(path, os.path.join(files, str(number)))
        return files

    def test_the_clock_counts_from_the_machines_start(self):
        self.assertEqual(platforms.clock_now(), 5000.25)

    def test_a_start_is_read_past_a_program_name_with_brackets_and_spaces(self):
        self.add(40, cwd="/", ticks=12345)
        self.assertEqual(platforms.process_starts([40, 41]), {40: ("boot-1:12345", 123.45)})

    def test_the_same_ticks_after_another_start_of_the_machine_are_another_process(self):
        self.assertFalse(platforms.same_start("boot-1:12345", "boot-2:12345"))
        self.assertTrue(platforms.same_start("boot-1:12345", "boot-1:12345"))

    def test_the_members_of_a_group_are_found(self):
        self.add(40, cwd="/", group=77)
        self.add(41, cwd="/", group=78)
        self.assertEqual(platforms.group_members(77), [40])

    def test_a_process_is_inside_by_its_folder_or_by_an_open_file(self):
        self.add(40, cwd=self.tree + "/src")
        self.add(41, cwd="/", opened=["/dev/null", self.tree + "/a.log (deleted)"])
        self.add(42, cwd=self.tree + "-beside")
        self.assertEqual(platforms.processes_inside(self.tree), [40, 41])

    def test_another_users_process_is_not_looked_at(self):
        self.add(40, cwd=self.tree, uid=os.getuid() + 1)
        self.assertEqual(platforms.processes_inside(self.tree), [])

    def hidden(self, nested, pid=40, **more):
        files = self.add(pid, cwd="/", nested=nested, **more)
        os.chmod(files, 0)
        self.addCleanup(os.chmod, files, 0o700)

    @unittest.skipIf(os.getuid() == 0, "root reads everything")
    def test_a_login_that_hides_its_files_is_passed_over(self):
        self.hidden(nested=False)
        self.assertEqual(platforms.processes_inside(self.tree), [])

    @unittest.skipIf(os.getuid() == 0, "root reads everything")
    def test_a_sandboxed_process_that_hides_its_files_is_an_error(self):
        self.hidden(nested=True)
        with self.assertRaises(platforms.ProcessToolError):
            platforms.processes_inside(self.tree)

    @unittest.skipIf(os.getuid() == 0, "root reads everything")
    def test_a_browser_that_was_open_before_the_step_is_passed_over_with_its_new_tabs(self):
        """Its sandboxed processes hide like a run's own. What tells them apart is when their sandbox began."""
        self.add(38, cwd="/", ticks=900)
        self.hidden(nested=True, pid=39, parent=38, ticks=1000)
        self.hidden(nested=True, pid=40, parent=39, ticks=400000)
        self.assertEqual(platforms.processes_inside(self.tree, 3000.0), [])

    @unittest.skipIf(os.getuid() == 0, "root reads everything")
    def test_a_sandbox_that_began_during_the_step_and_hides_is_an_error(self):
        self.add(38, cwd="/", ticks=900)
        self.hidden(nested=True, pid=39, parent=38, ticks=300000)
        self.hidden(nested=True, pid=40, parent=39, ticks=400000)
        with self.assertRaises(platforms.ProcessToolError):
            platforms.processes_inside(self.tree, 3000.0)

    def test_a_proc_that_does_not_show_this_process_is_an_error(self):
        with mock.patch.object(platforms, "_PROC", self.folder("empty")):
            for ask in (lambda: platforms.processes_inside(self.tree), lambda: platforms.group_members(5)):
                with self.assertRaises(platforms.ProcessToolError):
                    ask()
