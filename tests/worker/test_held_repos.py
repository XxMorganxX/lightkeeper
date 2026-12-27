"""The repos a machine can work in, their names, and the worker's own clones of them."""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from unittest import mock

from tests.worker.helpers import TempDirTestCase, git, held_repos, make_origin_and_clone, push_from_seed
from tests.worker.test_discovery import contents
from worker import discovery
from worker.git_workspace import GitError
from worker.held_repos import named_in

LOCAL = "local.buildbox/notes"
DAY = 86400


class HeldReposTestCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.origin, self.person, self.seed = make_origin_and_clone(self.root, "octo/demo")
        self.code = self.person.parent
        self.told = []
        self.repos = self.held(self.code)

    def held(self, *folders, **machine):
        repos = held_repos(self.root, *folders, **machine)
        repos._record = lambda kind, job_id, **detail: self.told.append((kind, detail))
        self.git = repos._git
        return repos

    def notes(self, name="notes"):
        """A repo of the person's that is nowhere else."""
        path = self.code / name
        git(["init", "-q", "-b", "main", str(path)])
        (path / "a.md").write_text("a\n")
        git(["add", "-A"], cwd=path)
        git(["commit", "-qm", "first"], cwd=path)
        return path

    def run_folder(self, name="jb_0123456789ab-1", **meta):
        folder = self.root / "state" / "runs" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "run.json").write_text(json.dumps(meta))
        return folder

    def use_nothing_for(self, days, clone):
        os.utime(clone, (time.time() - days * DAY,) * 2)


class NameTests(HeldReposTestCase):
    def test_every_repo_in_the_code_folders_is_held_by_name(self):
        notes = self.notes()
        self.assertEqual(self.repos.slugs(), [LOCAL, "octo/demo"])
        self.assertEqual((self.repos.folder("OCTO/demo"), self.repos.spelled("OCTO/demo")), (str(self.person), "octo/demo"))
        self.assertEqual(self.repos.slug_at(str(notes)), LOCAL)
        self.assertIsNone(self.repos.spelled("octo/other"))
        with self.assertRaises(GitError):
            self.repos.folder("octo/other")

    def test_what_no_job_can_run_in_is_named_with_the_reason_and_not_offered(self):
        git(["init", "-q", str(self.code / "empty")])
        shutil.copytree(str(self.person), str(self.code / "zz-copy"))
        facts = {os.path.basename(fact["path"]): fact for fact in self.repos.facts()}
        self.assertEqual(self.repos.slugs(), ["octo/demo"])
        self.assertIn("no commits", facts["empty"]["problem"])
        self.assertIn(str(self.person), facts["zz-copy"]["problem"])
        self.assertEqual(facts["octo__demo"], {"repo": "octo/demo", "path": str(self.person), "problem": None})

    def test_no_clone_of_a_private_copy_is_offered_whatever_is_checked_out(self):
        other = self.notes("second-clone")
        (other / "private").mkdir()
        (other / "private" / "private-copy.json").write_text("{}")
        git(["checkout", "-qb", "mine"], cwd=other)
        git(["add", "-A"], cwd=other)
        git(["commit", "-qm", "mine"], cwd=other)
        git(["checkout", "-q", "main"], cwd=other)
        repos = self.held(self.code)
        self.assertEqual(repos.slugs(), ["octo/demo"])
        self.assertIn("private copy", next(fact["problem"] for fact in repos.facts() if fact["path"] == str(other)))

    def test_the_repo_that_holds_the_settings_is_never_offered(self):
        settings = self.notes("dotfiles") / "lightkeeper"
        settings.mkdir()
        repos = self.held(self.code, settings_folder=str(settings))
        self.assertEqual(repos.slugs(), ["octo/demo"])
        self.assertIn("settings", next(fact["problem"] for fact in repos.facts() if fact["path"].endswith("dotfiles")))

    def test_two_folders_of_one_name_keep_the_names_they_got_first(self):
        second = self.notes("z/notes")
        self.assertEqual(self.repos.slug_at(str(second)), LOCAL)
        first = self.notes("notes")
        repos = self.held(self.code)
        self.assertEqual((repos.slug_at(str(first)), repos.slug_at(str(second))), (LOCAL + "-2", LOCAL))

    def test_a_folder_that_was_moved_keeps_its_name_and_is_found_when_it_is_next_needed(self):
        path = self.notes()
        self.assertTrue(self.repos.is_still_there(LOCAL))
        shutil.move(str(path), str(self.code / "group" / "notes"))
        self.assertTrue(self.repos.is_still_there(LOCAL))
        self.assertEqual(self.repos.folder(LOCAL), str(self.code / "group" / "notes"))

    def test_a_repo_with_another_origin_since_the_last_look_is_no_longer_the_one_it_was(self):
        self.assertTrue(self.repos.is_still_there("octo/demo"))
        git(["remote", "set-url", "origin", "https://github.com/octo/other.git"], cwd=self.person)
        self.assertFalse(self.repos.is_still_there("octo/demo"))
        self.assertEqual(self.repos.slugs(), ["octo/other"])

    def test_after_a_repo_gets_a_github_origin_its_old_name_lasts_as_long_as_a_job_needs_it(self):
        path = self.notes()
        self.repos.look()
        run = dict(repo=LOCAL, worktree_record={"clone": "/x"}, results=[{"head_sha": "a" * 40}])
        self.run_folder(**run)
        git(["remote", "add", "origin", "https://github.com/octo/notes.git"], cwd=path)
        self.repos.look()
        self.assertEqual(self.repos.slugs(), [LOCAL, "octo/demo", "octo/notes"])
        self.assertEqual((self.repos.renamed(), self.repos.slug_at(str(path))), ({LOCAL: "octo/notes"}, "octo/notes"))
        self.assertTrue(self.repos.is_still_there(LOCAL))
        self.run_folder(cleaned_at=1, **run)
        self.repos.look()
        self.assertEqual((self.repos.slugs(), self.repos.renamed()), (["octo/demo", "octo/notes"], {}))

    def test_the_repos_a_text_names_are_whole_names(self):
        slugs = ["octo/demo", "octo/demo-two", "octo/x.y"]
        self.assertEqual(named_in("See Octo/Demo, and https://github.com/octo/x.y.", slugs), ["octo/demo"])
        self.assertEqual(named_in("octo/demo-two.", slugs), ["octo/demo-two"])


class CostTests(HeldReposTestCase):
    def test_a_poll_asks_git_nothing_and_a_look_asks_only_of_what_changed(self):
        notes = self.notes()
        self.repos.look()
        with mock.patch.object(self.git, "run", side_effect=AssertionError("git was asked")), \
                mock.patch.object(self.git, "_config_file", side_effect=AssertionError("git was asked")):
            self.repos.slugs(), self.repos.facts(), self.repos.renamed()
            self.repos.look()
        with mock.patch.object(discovery, "describe", side_effect=discovery.describe) as asked:
            git(["commit", "-q", "--allow-empty", "-m", "more"], cwd=notes)
            self.repos.look()
        self.assertEqual([call.args[0] for call in asked.call_args_list], [str(notes)])

    def test_finding_a_repo_makes_no_clone(self):
        self.repos.look()
        self.assertFalse((self.root / "repos").exists())


class CloneTests(HeldReposTestCase):
    def base(self, slug):
        clone = self.repos.clone(slug)
        self.git.fetch(clone)
        return self.git.remote_branch_sha(clone, self.git.default_branch(clone))

    def test_the_first_need_makes_a_clone_that_follows_github_and_the_persons_folder_stays_as_it_was(self):
        pushed = push_from_seed(self.seed, "new.txt", "new\n")
        before = contents(self.person)
        self.assertEqual(self.base("octo/demo"), pushed)
        clone = self.repos.clone("Octo/Demo")
        self.assertEqual(clone, str(self.root / "repos" / "octo" / "demo"))
        self.assertEqual(self.git.origin_url(clone), "https://github.com/octo/demo.git")
        self.assertEqual(contents(self.person), before)
        self.assertEqual([kind for kind, _ in self.told], ["worker.clone_made"])

    def test_nothing_the_person_has_not_published_gets_into_the_clone(self):
        (self.person / "README.md").write_text("a password\n")
        git(["commit", "-qam", "not for anyone"], cwd=self.person)
        private = git(["rev-parse", "HEAD"], cwd=self.person)
        (self.person / "README.md").write_text("another\n")
        git(["stash"], cwd=self.person)
        stashed = git(["rev-parse", "stash@{0}"], cwd=self.person)
        clone = self.repos.clone("octo/demo")
        self.git.fetch(clone)
        self.assertFalse(self.git.has_commit(clone, private) or self.git.has_commit(clone, stashed))

    def test_a_repo_that_is_nowhere_else_follows_the_persons_own_branches(self):
        path = self.notes()
        self.assertEqual(self.base(LOCAL), git(["rev-parse", "main"], cwd=path))
        (path / "a.md").write_text("b\n")
        git(["commit", "-qam", "second"], cwd=path)
        git(["branch", "side"], cwd=path)
        before = contents(path)
        self.assertEqual(self.base(LOCAL), git(["rev-parse", "main"], cwd=path))
        clone = self.repos.clone(LOCAL)
        self.assertEqual(self.git.remote_branch_sha(clone, "side"), git(["rev-parse", "side"], cwd=path))
        self.assertEqual(contents(path), before)

    def test_origin_is_reached_the_way_the_persons_folder_reaches_it_also_after_that_changed(self):
        self.repos.clone("octo/demo")
        moved = self.root / "moved.git"
        shutil.move(str(self.origin), str(moved))
        url = "https://github.com/octo/demo.git"
        git(["config", "--unset", "url.%s.insteadOf" % self.origin], cwd=self.person)
        git(["config", "url.%s.insteadOf" % moved, url], cwd=self.person)
        git(["remote", "set-url", "origin", str(moved)], cwd=self.seed)
        pushed = push_from_seed(self.seed, "new.txt", "new\n")
        self.assertEqual(self.base("octo/demo"), pushed)

    def test_a_secret_in_the_persons_config_is_used_and_not_written_into_the_clone(self):
        git(["config", "http.https://github.com/.extraHeader", "Authorization: hidden"], cwd=self.person)
        clone = self.repos.clone("octo/demo")
        self.assertIn("Authorization: hidden", self.git._asking_origin(clone)["connection"].values())
        with open(os.path.join(clone, ".git", "config")) as handle:
            self.assertNotIn("hidden", handle.read())

    def test_a_folder_with_part_of_its_history_missing_gets_all_of_it_from_github(self):
        push_from_seed(self.seed, "new.txt", "new\n")
        shutil.rmtree(str(self.person))
        git(["clone", "-q", "--depth=1", "file://%s" % self.origin, str(self.person)])
        url = "https://github.com/octo/demo.git"
        git(["remote", "set-url", "origin", url], cwd=self.person)
        git(["config", "url.%s.insteadOf" % self.origin, url], cwd=self.person)
        clone = self.repos.clone("octo/demo")
        self.assertEqual(git(["rev-list", "--count", "origin/main"], cwd=clone), "2")

    def test_a_clone_that_could_not_be_made_leaves_nothing_and_is_tried_again(self):
        with mock.patch.object(self.git, "_write_clone_config", side_effect=GitError("no")), self.assertRaises(GitError):
            self.repos.clone("octo/demo")
        self.assertEqual(os.listdir(str(self.root / "repos" / "octo")), [])
        self.assertTrue(discovery.is_repo(self.repos.clone("octo/demo")))

    def test_many_that_need_one_at_once_make_one(self):
        self.repos.look()
        threads = [threading.Thread(target=self.repos.clone, args=("octo/demo",)) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(self.told), 1)

    def test_what_a_killed_worker_left_half_made_goes_with_the_next_start(self):
        left = self.root / "repos" / "octo" / ".new-abc"
        left.mkdir(parents=True)
        self.held(self.code).look()
        self.assertFalse(left.exists())


class UnusedCloneTests(HeldReposTestCase):
    def setUp(self):
        super().setUp()
        self.clone = self.repos.clone("octo/demo")
        self.use_nothing_for(30, self.clone)

    def assert_kept(self):
        self.assertEqual(self.repos.throw_away_unused(), [])
        self.assertTrue(discovery.is_repo(self.clone))

    def test_one_that_nothing_used_for_a_while_goes_and_is_made_again_when_needed(self):
        self.assertEqual(self.repos.throw_away_unused(), ["octo/demo"])
        self.assertEqual(os.listdir(str(self.root / "repos" / "octo")), [])
        self.assertEqual(self.told[-1][0], "worker.clone_removed")
        self.assertTrue(discovery.is_repo(self.repos.clone("octo/demo")))

    def test_one_that_was_used_lately_stays(self):
        self.repos.clone("octo/demo")
        self.assert_kept()

    def test_one_with_a_result_that_is_not_delivered_stays_however_old_it_is(self):
        self.run_folder(repo="Octo/Demo", results=[{"head_sha": "a" * 40}], worktree_record={"clone": "/x"})
        self.assert_kept()
        self.run_folder(repo="Octo/Demo", results=[{"head_sha": "a" * 40}], worktree_record={"clone": "/x"}, cleaned_at=1)
        self.assertEqual(self.repos.throw_away_unused(), ["octo/demo"])

    def test_one_that_a_worktree_of_another_repos_run_is_in_stays(self):
        self.run_folder(repo="octo/other", worktree_record={"clone": "/x"}, reading_records=[{"clone": self.clone}])
        self.assert_kept()

    def test_nothing_goes_while_a_run_cannot_say_what_it_needs(self):
        (self.run_folder() / "run.json").write_text("{half")
        self.assert_kept()

    def test_one_with_a_worktree_nobody_wrote_down_stays(self):
        git(["worktree", "add", "-q", "--detach", str(self.root / "wt"), "origin/main"], cwd=self.clone)
        self.use_nothing_for(30, self.clone)
        self.assert_kept()
        shutil.rmtree(str(self.root / "wt"))
        self.assertEqual(self.repos.throw_away_unused(), ["octo/demo"])

    def test_one_of_a_repo_that_is_no_longer_here_goes_too(self):
        shutil.rmtree(str(self.person))
        self.repos.look()
        self.assertEqual(self.repos.throw_away_unused(), ["octo/demo"])
