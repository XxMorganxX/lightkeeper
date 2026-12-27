"""tests/run_shard.py leaves no test out, whatever way the work is split."""

import subprocess
import sys
import unittest

from tests import run_shard


class RunShardTest(unittest.TestCase):
    def test_every_file_is_in_exactly_one_part(self):
        files = run_shard.test_files()
        self.assertIn("tests/tools/test_run_shard.py", files)
        for count in (1, 2, 3, 5):
            parts = [run_shard.shard(files, number, count) for number in range(1, count + 1)]
            self.assertEqual(sorted(path for part in parts for path in part), files)

    def test_every_file_is_in_exactly_one_group(self):
        for path in run_shard.test_files():
            self.assertEqual([run_shard.in_group(path, group) for group in ("quick", "worker")].count(True), 1)

    def test_a_pattern_that_matches_nothing_is_no_pass(self):
        done = subprocess.run([sys.executable, run_shard.__file__, "no-such-test"], stdout=subprocess.PIPE)
        self.assertEqual(done.returncode, 2)

    def test_a_file_that_fails_fails_the_run(self):
        self.assertNotEqual(run_shard.run("tests/no_such_test.py")[1], 0)

    def test_skipped_tests_are_said_although_the_file_passed(self):
        self.assertEqual(run_shard.skipped("..ss\n----\nRan 4 tests in 0.1s\n\nOK (skipped=2)\n"), 2)
        self.assertEqual(run_shard.skipped("....\n----\nRan 4 tests in 0.1s\n\nOK\n"), 0)
        self.assertEqual(run_shard.skipped("OK (skipped=1, expected failures=1)\n"), 1)


if __name__ == "__main__":
    unittest.main()
