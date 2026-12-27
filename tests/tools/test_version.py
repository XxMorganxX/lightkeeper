"""tools/version.py against a scratch repository with a remote of its own."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO_ROOT, "tools", "version.py")


class VersionTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="lk-version-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.remote = os.path.join(self.root, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.remote], check=True)
        self.repo = self.clone("one")
        self.git("checkout", "-q", "-b", "main")
        with open(SCRIPT, encoding="utf-8") as handle:
            self.commit("tools/version.py", handle.read(), "The script")
        self.commit("VERSION", "1.4.2\n", "Version 1.4.2: the start")
        self.git("push", "-q", "-u", "origin", "main")

    def clone(self, name):
        path = os.path.join(self.root, name)
        subprocess.run(["git", "clone", "-q", self.remote, path], check=True, capture_output=True)
        for key, value in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.git("config", key, value, repo=path)
        return path

    def git(self, *arguments, repo=None):
        done = subprocess.run(["git", "-C", repo or self.repo] + list(arguments), check=True, capture_output=True, text=True)
        return done.stdout.strip()

    def commit(self, path, text, message, repo=None):
        full = os.path.join(repo or self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(text)
        self.git("add", path, repo=repo)
        self.git("commit", "-q", "-m", message, repo=repo)

    def run_script(self, *arguments):
        return subprocess.run([sys.executable, os.path.join(self.repo, "tools", "version.py")] + list(arguments),
                              capture_output=True, text=True)

    def version(self):
        with open(os.path.join(self.repo, "VERSION"), encoding="utf-8") as handle:
            return handle.read()

    def test_each_level_raises_its_own_part_and_resets_the_lower_ones(self):
        for level, expected in (("patch", "1.4.3"), ("minor", "1.5.0"), ("major", "2.0.0")):
            with self.subTest(level=level):
                self.git("reset", "-q", "--hard", "origin/main")
                done = self.run_script("bump", level, "A change")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.version(), expected + "\n")

    def test_the_raise_is_a_commit_of_version_alone(self):
        self.commit("ui/server.js", "1", "Work")
        with open(os.path.join(self.repo, "staged.txt"), "w", encoding="utf-8") as handle:
            handle.write("someone else's")
        self.git("add", "staged.txt")
        self.assertEqual(self.run_script("bump", "minor", "Scouts have a page").returncode, 0)
        self.assertEqual(self.git("log", "-1", "--format=%s"), "Version 1.5.0: Scouts have a page")
        self.assertEqual(self.git("show", "--name-only", "--format=", "HEAD"), "VERSION")
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "staged.txt")

    def test_a_second_raise_before_the_push_is_refused(self):
        self.assertEqual(self.run_script("bump", "minor", "A").returncode, 0)
        done = self.run_script("bump", "minor", "B")
        self.assertEqual(done.returncode, 1)
        self.assertIn("already", done.stderr)
        self.assertEqual(self.version(), "1.5.0\n")

    def test_a_raise_is_refused_while_the_remote_has_commits_this_checkout_lacks(self):
        other = self.clone("two")
        self.commit("VERSION", "1.5.0\n", "Version 1.5.0: theirs", repo=other)
        self.git("push", "-q", "origin", "main", repo=other)
        done = self.run_script("bump", "patch", "Mine")
        self.assertEqual(done.returncode, 1)
        self.assertIn("origin/main", done.stderr)
        self.assertEqual(self.version(), "1.4.2\n")

    def test_two_sessions_raising_at_once_end_on_different_numbers(self):
        self.assertEqual(self.run_script("bump", "minor", "Mine").returncode, 0)
        other = self.clone("two")
        self.commit("VERSION", "1.4.3\n", "Version 1.4.3: theirs", repo=other)
        self.git("push", "-q", "origin", "main", repo=other)
        self.git("fetch", "-q")
        merge = subprocess.run(["git", "-C", self.repo, "merge", "-q", "origin/main"], capture_output=True, text=True)
        self.assertNotEqual(merge.returncode, 0)
        self.git("checkout", "--theirs", "VERSION")
        self.git("add", "VERSION")
        self.git("commit", "-q", "--no-edit")
        self.assertEqual(self.run_script("bump", "minor", "Mine").returncode, 0)
        self.assertEqual(self.version(), "1.5.0\n")
        self.git("push", "-q", "origin", "main")

    def test_status_lists_commits_to_what_runs_since_the_last_raise(self):
        self.commit("ui/server.js", "1", "The page is faster")
        self.commit("docs/a.md", "1", "A doc")
        self.commit("ui/README.md", "1", "A readme beside code")
        self.commit("ui/tests/a.test.js", "1", "A test beside code")
        self.commit("tests/worker/test_a.py", "1", "A test")
        done = self.run_script()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith("1.4.2\n"), done.stdout)
        self.assertIn("The page is faster", done.stdout)
        for quiet in ("A doc", "A readme", "A test", "The script"):
            self.assertNotIn(quiet, done.stdout)

    def test_status_counts_branch_work_merged_after_the_last_raise(self):
        self.git("checkout", "-q", "-b", "side")
        self.commit("worker/a.py", "1", "Side work")
        self.git("checkout", "-q", "main")
        self.assertEqual(self.run_script("bump", "patch", "Other").returncode, 0)
        self.git("merge", "-q", "--no-edit", "side")
        self.assertIn("Side work", self.run_script().stdout)

    def test_status_says_when_nothing_is_waiting(self):
        self.assertIn("Nothing that runs has changed", self.run_script().stdout)


class RepositoryTest(unittest.TestCase):
    def test_version_file_holds_one_number(self):
        with open(os.path.join(REPO_ROOT, "VERSION"), encoding="utf-8") as handle:
            self.assertRegex(handle.read(), re.compile(r"\A\d+\.\d+\.\d+\n\Z"))


if __name__ == "__main__":
    unittest.main()
