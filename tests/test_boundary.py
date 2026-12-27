"""This repository holds nothing that belongs to one person (docs/public-and-private.md). The same check runs in the git
hooks and in CI; it is a test too, so that somebody who has not installed the hooks hears of a leak as well."""

import os
import subprocess
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class BoundaryTest(unittest.TestCase):
    def test_nothing_private_is_in_this_repository(self):
        if not os.path.exists(os.path.join(REPO_ROOT, ".git")):
            self.skipTest("not a git checkout")
        # A test run started by a git hook has that hook's index in its environment.
        environ = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        done = subprocess.run([sys.executable, "-I", os.path.join(REPO_ROOT, "tools", "boundary.py")], cwd=REPO_ROOT, env=environ,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(done.returncode, 0, "\n" + done.stdout)


if __name__ == "__main__":
    unittest.main()
