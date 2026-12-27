"""Finding the repos in the code folders without touching them, and what is said of each."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from tests.worker.helpers import GIT, TempDirTestCase, git
from worker import config as worker_config
from worker import discovery
from worker.git_workspace import Git

GITHUB = "https://github.com/octo/demo.git"


def contents(folder: Path):
    return {str(path): (path.stat().st_mtime_ns, path.read_bytes()) for path in folder.rglob("*") if path.is_file()}


class DiscoveryTestCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.code = self.root / "code"
        self.code.mkdir()
        self.config = worker_config.load_worker_config()
        self.limits = dict(self.config["discovery"])
        self.git = Git(GIT, worker_config.git_environment(), timeout_seconds=60)

    def repo(self, name="demo", origin=None, commits=1) -> Path:
        path = self.code / name
        git(["init", "-q", "-b", "main", str(path)])
        for number in range(commits):
            (path / "README.md").write_text("demo %d\n" % number)
            git(["add", "-A"], cwd=path)
            git(["commit", "-qm", "work"], cwd=path)
        if origin:
            git(["remote", "add", "origin", origin], cwd=path)
        return path

    def names(self, *roots, skip=()):
        return [os.path.relpath(path, str(self.code)) for path in
                discovery.repo_folders([str(root) for root in roots or [self.code]], skip, self.limits)]

    def say(self, path) -> discovery.Found:
        return discovery.describe(str(path), self.git, self.config["repo_problems"])


class FolderTests(DiscoveryTestCase):
    def test_repos_are_found_a_few_folders_down_the_nearest_first_and_not_inside_each_other(self):
        for name in ("top", "group/inner", "a/b/deep", "a/b/c/too-deep", "top/vendored"):
            self.repo(name, commits=0)
        self.assertEqual(self.names(), ["top", "group/inner", "a/b/deep"])

    def test_hidden_and_dependency_folders_links_and_extra_worktrees_are_not_repos(self):
        for name in (".cache/a", "node_modules/b", ".hidden", "two\nlines"):
            self.repo(name, commits=0)
        real = self.repo("real")
        os.symlink(str(real), str(self.code / "linked"))
        git(["worktree", "add", "-q", str(self.code / "extra")], cwd=real)
        self.assertEqual(self.names(), ["real"])

    def test_what_a_person_skips_is_left_alone_wherever_it_is(self):
        for name in ("one", "group/two", "old/three"):
            self.repo(name, commits=0)
        self.assertEqual(self.names(skip=["Two", "old"]), ["one"])

    def test_a_code_folder_may_be_a_repo_itself_or_hold_another_code_folder(self):
        one = self.repo("one", commits=0)
        self.assertEqual(self.names(one, self.code, one), ["one"])

    def test_a_folder_that_is_not_there_or_may_not_be_read_does_not_stop_the_look(self):
        self.repo("fine", commits=0)
        locked = self.code / "locked"
        locked.mkdir(0o000)
        try:
            self.assertEqual(self.names(self.root / "nowhere", self.code), ["fine"])
        finally:
            locked.chmod(0o700)

    def test_a_folder_with_too_much_in_it_ends_the_look(self):
        for name in ("a/one", "b/two"):
            self.repo(name, commits=0)
        self.limits["folders_max"] = 2
        self.assertEqual(self.names(), ["a/one"])


class DescribeTests(DiscoveryTestCase):
    def test_what_is_on_github_has_its_name_there_and_anything_else_has_none(self):
        self.assertEqual(self.say(self.repo("a", GITHUB))[1:], ("octo/demo", None, True))
        for number, origin in enumerate((None, "https://git.example.com/octo/demo.git", "/srv/demo.git")):
            self.assertEqual(self.say(self.repo("b%d" % number, origin))[1:], (None, None, True))

    def test_looking_changes_no_file(self):
        path = self.repo("demo", GITHUB)
        (path / "README.md").write_text("being edited\n")
        before = contents(self.code)
        self.say(path)
        discovery.stamp(str(path))
        self.assertEqual(contents(self.code), before)

    def test_the_stamp_changes_with_what_was_asked_and_with_nothing_else(self):
        path = self.repo()
        stamps = [discovery.stamp(str(path))]
        (path / "README.md").write_text("being edited\n")
        self.assertEqual(discovery.stamp(str(path)), stamps[0])
        for change in (["commit", "-qam", "more"], ["remote", "add", "origin", GITHUB], ["checkout", "-qb", "side"],
                       ["pack-refs", "--all"]):
            git(change, cwd=path)
            stamps.append(discovery.stamp(str(path)))
        self.assertEqual(len(set(stamps)), len(stamps))


class ProblemTests(DiscoveryTestCase):
    def problem(self, path):
        return self.say(path).problem or ""

    def test_what_stops_work_is_said_in_words(self):
        self.assertIn("no commits", self.problem(self.repo("empty", commits=0)))
        submodule = self.repo("submodule")
        git(["update-index", "--add", "--cacheinfo", "160000,%s,lib" % ("a" * 40)], cwd=submodule)
        git(["commit", "-qm", "lib"], cwd=submodule)
        self.assertIn("submodules", self.problem(submodule))
        filtered = self.repo("filtered")
        git(["config", "filter.crypt.clean", "crypt"], cwd=filtered)
        self.assertIn("filter", self.problem(filtered))
        odd = self.repo("odd")
        git(["branch", "-m", "main", "spaß"], cwd=odd)
        self.assertIn("default branch", self.problem(odd))
        broken = self.repo("broken")
        (broken / ".git" / "config").write_text("[core\n")
        self.assertIn("cannot read it", self.problem(broken))

    def test_sha256_names_are_not_supported(self):
        path = self.code / "sha256"
        if subprocess.run([GIT, "init", "-q", "--object-format=sha256", str(path)], stderr=subprocess.DEVNULL).returncode:
            self.skipTest("this git has no sha256")
        self.assertIn("SHA-256", self.problem(path))

    def test_missing_history_stops_work_only_where_github_does_not_have_it(self):
        origin = self.repo("whole", commits=2)
        git(["config", "uploadpack.allowFilter", "true"], cwd=origin)
        for name, how, words in (("shallow", "--depth=1", "--unshallow"), ("partial", "--filter=blob:none", "partial clone")):
            clone = self.code / name
            git(["clone", "-q", how, "file://%s" % origin, str(clone)])
            self.assertIn(words, self.problem(clone))
            git(["remote", "set-url", "origin", GITHUB], cwd=clone)
            self.assertEqual(self.say(clone)[1:], ("octo/demo", None, False))
