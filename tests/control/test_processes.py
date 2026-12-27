import os
import shutil
import tempfile
import unittest
from unittest import mock

from lightkeeper.control.processes import BoundedLog, Child
from lightkeeper.control.remote import shared
from tests.control.support import executable, mode_of, wait_until


class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(shutil.rmtree, self.root)
        self.path = os.path.join(self.root, "part.log")

    def read(self, path):
        with open(path, "rb") as handle:
            return handle.read()


class TheLog(Case):
    def test_it_starts_over_when_full_and_keeps_one_earlier_file(self):
        log = BoundedLog(self.path, 10)
        for piece in (b"first\n", b"second\n", b"third\n"):
            log.write(piece)
        log.close()
        self.assertEqual(self.read(self.path), b"third\n")
        self.assertEqual(self.read(self.path + ".1"), b"second\n")
        self.assertEqual(sorted(os.listdir(self.root)), ["part.log", "part.log.1"])

    def test_it_goes_on_where_it_was_and_only_you_can_read_it(self):
        for piece in (b"one\n", b"two\n\n"):
            log = BoundedLog(self.path, 100)
            log.write(piece)
            log.close()
        self.assertEqual(self.read(self.path), b"one\ntwo\n\n")
        self.assertEqual(mode_of(self.path), 0o600)
        self.assertEqual(log.last_line(), "two")


    def test_a_log_that_somebody_cleared_away_has_no_last_line(self):
        log = BoundedLog(self.path, 100)
        self.addCleanup(log.close)
        os.unlink(self.path)
        self.assertEqual(log.last_line(), "")


class AChild(Case):
    def child(self, body, settled_after=60):
        program = executable(os.path.join(self.root, "part"), "#!/bin/sh\n" + body)
        log = BoundedLog(self.path, 1000)
        self.addCleanup(log.close)
        child = Child("part", [program], {"PATH": "/bin:/usr/bin"}, self.root, log, 0.05, 0.4, settled_after)
        self.addCleanup(child.kill)
        child.start()
        return child

    def test_its_output_goes_to_the_log(self):
        child = self.child("echo out; echo err >&2; exit 3")
        wait_until(lambda: child.look() == "died")
        self.assertEqual(self.read(self.path), b"out\nerr\n")
        self.assertEqual(child.exit_code(), 3)

    def test_a_death_is_told_once_and_the_wait_doubles_up_to_a_limit(self):
        child = self.child("exit 1")
        wait_until(lambda: child.look() == "died")
        self.assertEqual(child.look(), "waiting")
        self.assertEqual(child._wait, 0.1)
        for _ in range(4):
            wait_until(lambda: child.look() == "died")
        self.assertEqual(child._wait, 0.4)

    def test_a_program_that_has_gone_is_told_once_and_starts_when_it_is_back(self):
        child = self.child("exit 1")
        wait_until(lambda: child.look() == "died")
        program = os.path.join(self.root, "part")
        os.rename(program, program + ".away")
        wait_until(lambda: child.look() == "not_started")
        self.assertIn("No such file", child.trouble)
        seen = set()
        wait_until(lambda: seen.add(child.look()) or child._wait == 0.4)
        self.assertEqual(seen, {"waiting"})
        os.rename(program + ".away", program)
        wait_until(lambda: child.look() == "restarted")
        self.assertIsNone(child.trouble)

    def test_one_that_had_run_for_a_while_starts_with_a_short_wait_again(self):
        child = self.child("exit 1", settled_after=0)
        for _ in range(3):
            wait_until(lambda: child.look() == "died")
        self.assertEqual(child._wait, 0.1)

    def test_it_is_in_a_session_of_its_own_so_ctrl_c_does_not_reach_it(self):
        child = self.child("sleep 30")
        self.assertEqual(os.getsid(child.pid), child.pid)

    def test_stopping_is_asked_first(self):
        child = self.child("trap 'echo bye; exit 0' TERM; echo ready; while :; do sleep 0.02; done")
        wait_until(lambda: b"ready" in self.read(self.path))
        child.ask_to_stop()
        self.assertTrue(child.wait(5))
        self.assertEqual(child.exit_code(), 0)


class WhichProcess(unittest.TestCase):
    def test_a_process_has_a_start_mark_and_one_that_is_gone_has_none(self):
        mark = shared.start_mark(os.getpid())
        self.assertTrue(mark)
        self.assertEqual(shared.start_mark(os.getpid()), mark)
        self.assertIsNone(shared.start_mark(2 ** 22 + 12345))

    def test_a_record_must_name_the_same_process_and_not_only_its_pid(self):
        mark = shared.start_mark(os.getpid())
        self.assertTrue(shared.is_running({"pid": os.getpid(), "started": mark}))
        for record in ({"pid": os.getpid(), "started": "another"}, {"pid": os.getpid(), "started": None},
                       {"pid": os.getpid()}, {"pid": 1, "started": mark}, {"pid": "x"}, {}, None, []):
            with self.subTest(record=record):
                self.assertFalse(shared.is_running(record))


class TheEnvironmentOfAChild(unittest.TestCase):
    def test_only_known_variables_are_in_it(self):
        with mock.patch.dict(os.environ, {"A_SECRET": "x", "SSH_AUTH_SOCK": "/agent", "PATH": "/planted"}):
            plain = shared.clean_environment(["/usr/bin", "/bin"])
            passed = shared.clean_environment(["/usr/bin"], ["SSH_AUTH_SOCK", "NOT_SET"])
        self.assertEqual(set(plain), {"HOME", "USER", "LOGNAME", "SHELL", "LANG", "TMPDIR", "PATH"})
        self.assertEqual(plain["PATH"], "/usr/bin:/bin")
        self.assertEqual(passed["SSH_AUTH_SOCK"], "/agent")
        self.assertIn(os.path.basename(plain["SHELL"]), ("bash", "zsh"))

    def test_tools_are_found_in_the_newest_folder_that_matches(self):
        root = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(shutil.rmtree, root)
        for version in ("v9.1", "v20.2", "v18.0"):
            executable(os.path.join(root, version, "bin", "claude"), "#!/bin/sh\n")
        path = shared.search_path([os.path.join(root, "*", "bin"), os.path.join(root, "missing"), "relative"])
        self.assertEqual([one.split("/")[-2] for one in path], ["v20.2", "v18.0", "v9.1"])
        tool = shared.find_tool("claude", path)
        self.assertIn("v20.2", tool)
        self.assertEqual(shared.child_path(["/bin"], {"claude": tool, "gh": None}), ["/bin", os.path.dirname(tool)])


if __name__ == "__main__":
    unittest.main()
