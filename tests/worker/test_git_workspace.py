"""The worker's git, against real temporary repos with a local bare repo as origin."""

from __future__ import annotations

import os
import subprocess
from unittest import mock
from pathlib import Path

from tests.worker.helpers import GIT, TempDirTestCase, git, make_origin_and_clone, push_from_seed
from worker import git_workspace
from worker.config import git_environment
from worker.git_workspace import Git, GitError, PushRejected

BRANCH = "lightkeeper/jb_0123456789ab-1"


class GitWorkspaceTestCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.origin, self.clone, self.seed = make_origin_and_clone(self.root)
        self.git = Git(GIT, git_environment(), timeout_seconds=60)
        self.worktrees = self.root / "worktrees"
        self.worktrees.mkdir()

    def create(self, name="jb_0123456789ab-1", branch=BRANCH):
        self.git.fetch(str(self.clone))
        base_sha = self.git.remote_branch_sha(str(self.clone), "main")
        record = self.git.create_worktree(str(self.clone), str(self.worktrees / name), branch, base_sha)
        return record, base_sha

    def agent_commit(self, record, filename="change.txt", text="change\n"):
        """What the agent does inside its worktree: an ordinary commit."""
        with open(os.path.join(record.path, filename), "w") as handle:
            handle.write(text)
        git(["add", filename], cwd=record.path)
        git(["commit", "-m", "agent change"], cwd=record.path)


class OwnCloneTests(GitWorkspaceTestCase):
    def own(self):
        self.git.fetch(str(self.clone))
        return self.git.own_clone(str(self.clone), str(self.worktrees / "jb_0123456789ab-1.clone"))

    def test_it_has_what_origin_has_and_fetches_by_itself(self):
        git(["tag", "v1"], cwd=self.clone)
        own = self.own()
        self.assertEqual(self.git.origin_url(own), self.git.origin_url(str(self.clone)))
        self.assertEqual(git(["rev-parse", "origin/main", "v1"], cwd=own), git(["rev-parse", "origin/main", "v1"], cwd=self.clone))
        self.assertEqual(git(["fsck", "--connectivity-only"], cwd=own), "")
        new_sha = push_from_seed(self.seed, "later.txt", "later\n")
        self.git.fetch(own)
        record = self.git.create_worktree(own, str(self.worktrees / "jb_0123456789ab-1"), BRANCH, new_sha)
        self.agent_commit(record)
        self.assertFalse(self.git.has_commit(str(self.clone), self.git.head_sha(record)))

    def test_no_secret_of_the_clones_config_goes_with_it(self):
        for key, value in (("http.https://github.com/.extraHeader", "Authorization: hidden"),
                           ("credential.helper", "store --file /hidden"), ("alias.x", "!hidden"),
                           ("url.https://me:hidden@github.com/.insteadOf", "gh:"),
                           ("remote.origin.url", "https://hidden@github.com/octo/demo.git")):
            git(["config", key, value], cwd=self.clone)
        own = self.git.own_clone(str(self.clone), str(self.worktrees / "own"))
        self.assertNotIn("hidden", (Path(own) / ".git" / "config").read_text())
        self.assertEqual(self.git.origin_url(own), "https://github.com/octo/demo.git")

    def test_its_commits_are_by_the_person_and_without_one_git_invents_nobody(self):
        """A session sees no global git config."""
        environment = {"PATH": "/usr/bin:/bin", "HOME": str(self.root), "GIT_CONFIG_GLOBAL": "/dev/null"}
        for name, identity in (("known", {"name": "Your Name", "email": "you@example.com"}), ("unknown", None)):
            own = self.git.own_clone(str(self.clone), str(self.worktrees / name), identity)
            done = subprocess.run([GIT, "commit", "--allow-empty", "-m", "x"], cwd=own, env=environment, capture_output=True)
            self.assertEqual(done.returncode == 0, identity is not None, done.stderr)
            if identity:
                self.assertEqual(git(["log", "-1", "--format=%an <%ae>|%cn <%ce>"], cwd=own),
                                 "Your Name <you@example.com>|Your Name <you@example.com>")

    def test_a_clone_with_a_filter_of_its_own_is_refused(self):
        git(["config", "filter.crypt.clean", "crypt"], cwd=self.clone)
        with self.assertRaisesRegex(GitError, "filter"):
            self.own()

    def test_nothing_written_in_it_reaches_the_machines_clone(self):
        own = self.own()
        before = {path: path.read_bytes() for path in (self.clone / ".git").rglob("*") if path.is_file()}
        for path in Path(own).rglob("*"):
            if path.is_file():
                os.chmod(str(path), 0o600)
                path.write_bytes(b"planted")
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_what_other_runs_left_in_the_clone_is_not_in_it(self):
        self.create("jb_00000000000b-1", "lightkeeper/jb_00000000000b-1")
        self.assertNotIn("jb_00000000000b", git(["for-each-ref"], cwd=self.own()))

    def test_a_clone_that_keeps_its_objects_elsewhere_is_refused_and_leaves_nothing(self):
        (self.clone / ".git" / "objects" / "info" / "alternates").write_text("/elsewhere\n")
        with self.assertRaises(GitError):
            self.own()
        self.assertEqual(os.listdir(str(self.worktrees)), [])



class WorktreeCreationTests(GitWorkspaceTestCase):
    def test_a_worktree_is_created_on_the_job_branch_from_the_base(self):
        record, base_sha = self.create()
        self.assertTrue(os.path.isfile(os.path.join(record.path, "README.md")))
        self.assertEqual(git(["rev-parse", "HEAD"], cwd=record.path), base_sha)
        self.assertEqual(git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=record.path), BRANCH)

    def test_the_real_git_dir_is_recorded_inside_the_main_clone(self):
        record, _ = self.create()
        self.assertEqual(record.git_dir, os.path.join(str(self.clone), ".git", "worktrees", "jb_0123456789ab-1"))
        self.assertTrue(os.path.isdir(record.git_dir))

    def test_the_pointer_bytes_are_recorded_at_creation(self):
        record, _ = self.create()
        with open(os.path.join(record.path, ".git"), "rb") as handle:
            self.assertEqual(handle.read().decode(), record.pointer)

    def test_the_default_branch_is_read_from_the_remote(self):
        self.assertEqual(self.git.default_branch(str(self.clone)), "main")

    def test_fetch_sees_new_commits_on_the_base(self):
        new_sha = push_from_seed(self.seed, "later.txt", "later\n")
        self.git.fetch(str(self.clone))
        self.assertEqual(self.git.remote_branch_sha(str(self.clone), "main"), new_sha)

    def test_a_ref_a_run_moved_in_the_clone_is_not_where_work_starts(self):
        # A run at work in this clone can write its refs, between the fetch and the reading of one.
        self.git.fetch(str(self.clone))
        real = self.git.remote_branch_sha(str(self.clone), "main")
        planted = git(["commit-tree", real + "^{tree}", "-p", real, "-m", "planted"], cwd=self.clone)
        git(["update-ref", "refs/remotes/origin/main", planted], cwd=self.clone)
        self.assertEqual(self.git.remote_branch_sha(str(self.clone), "main"), real)

    def test_a_branch_that_moved_after_the_fetch_is_fetched_again(self):
        self.git.fetch(str(self.clone))
        new_sha = push_from_seed(self.seed, "later.txt", "later\n")
        self.assertEqual(self.git.remote_branch_sha(str(self.clone), "main"), new_sha)
        self.assertTrue(self.git.has_commit(str(self.clone), new_sha))

    def test_a_base_branch_that_does_not_exist_is_an_error(self):
        self.git.fetch(str(self.clone))
        with self.assertRaises(GitError):
            self.git.remote_branch_sha(str(self.clone), "no-such-branch")

    def test_a_clone_whose_git_dir_is_a_symlink_is_refused(self):
        elsewhere = self.root / "elsewhere"
        os.rename(str(self.clone / ".git"), str(elsewhere))
        os.symlink(str(elsewhere), str(self.clone / ".git"))
        with self.assertRaises(GitError):
            self.git.fetch(str(self.clone))

    def test_hooks_in_the_main_clone_never_run(self):
        marker = self.root / "hook-ran"
        hook = self.clone / ".git" / "hooks" / "post-checkout"
        hook.write_text("#!/bin/sh\ntouch %s\n" % marker)
        hook.chmod(0o755)
        record, _ = self.create()
        self.agent_commit(record)
        self.assertFalse(marker.exists())


class PointerCheckTests(GitWorkspaceTestCase):
    def test_an_untouched_pointer_passes(self):
        record, _ = self.create()
        self.assertIsNone(self.git.pointer_problem(record))

    def test_a_rewritten_pointer_fails(self):
        record, _ = self.create()
        with open(os.path.join(record.path, ".git"), "w") as handle:
            handle.write("gitdir: /tmp/attacker\n")
        self.assertIn("changed", self.git.pointer_problem(record))

    def test_a_pointer_replaced_by_a_symlink_fails_even_with_the_same_bytes(self):
        record, _ = self.create()
        copy = self.root / "pointer-copy"
        copy.write_text(record.pointer)
        os.remove(os.path.join(record.path, ".git"))
        os.symlink(str(copy), os.path.join(record.path, ".git"))
        self.assertIn("regular file", self.git.pointer_problem(record))

    def test_a_missing_pointer_fails(self):
        record, _ = self.create()
        os.remove(os.path.join(record.path, ".git"))
        self.assertIsNotNone(self.git.pointer_problem(record))

    def test_a_changed_commondir_fails(self):
        record, _ = self.create()
        with open(os.path.join(record.git_dir, "commondir"), "w") as handle:
            handle.write("/tmp/attacker\n")
        self.assertIsNotNone(self.git.pointer_problem(record))


class CommitAndPushTests(GitWorkspaceTestCase):
    def test_a_clean_worktree_is_not_dirty(self):
        record, _ = self.create()
        self.assertFalse(self.git.is_dirty(record))

    def test_leftover_changes_are_committed_as_the_given_identity(self):
        record, base_sha = self.create()
        with open(os.path.join(record.path, "left.txt"), "w") as handle:
            handle.write("left\n")
        self.assertTrue(self.git.is_dirty(record))
        sha = self.git.commit_all(record, "leftovers", "Ada Test", "m@example.com")
        self.assertRegex(sha, r"^[0-9a-f]{40}$")
        self.assertFalse(self.git.is_dirty(record))
        self.assertEqual(git(["log", "-1", "--format=%an <%ae>|%cn <%ce>"], cwd=record.path),
                         "Ada Test <m@example.com>|Ada Test <m@example.com>")

    def test_the_user_identity_comes_from_the_global_config_only(self):
        home = self.root / "home"
        home.mkdir()
        (home / ".gitconfig").write_text("[user]\n\tname = Global Person\n\temail = global@example.com\n")
        worker_git = Git(GIT, git_environment(dict(os.environ, HOME=str(home))), timeout_seconds=60)
        self.assertEqual(worker_git.user_identity(), {"name": "Global Person", "email": "global@example.com"})
        (home / ".gitconfig").write_text("[user]\n\tname = Only A Name\n")
        self.assertIsNone(worker_git.user_identity())

    def test_in_a_clone_the_identity_is_the_one_git_has_there(self):
        home = self.root / "home"
        home.mkdir()
        (home / ".gitconfig").write_text('[user]\n\tname = Global Person\n\temail = global@example.com\n'
                                         '[includeIf "gitdir:%s/"]\n\tpath = work.inc\n' % self.clone)
        (home / "work.inc").write_text("[user]\n\temail = work@example.com\n")
        worker_git = Git(GIT, git_environment(dict(os.environ, HOME=str(home))), timeout_seconds=60)
        self.assertEqual(worker_git.user_identity(str(self.clone)), {"name": "Global Person", "email": "work@example.com"})

    def push(self, record, remote="origin"):
        self.git.push(record.git_dir, self.git.head_sha(record), BRANCH, remote, str(self.clone))

    def test_push_sends_one_commit_to_the_job_branch_on_origin(self):
        record, _ = self.create()
        self.agent_commit(record)
        self.push(record)
        self.assertEqual(git(["rev-parse", "refs/heads/" + BRANCH], cwd=self.origin), self.git.head_sha(record))

    def test_a_later_push_that_fast_forwards_succeeds(self):
        record, _ = self.create()
        self.agent_commit(record)
        self.push(record)
        self.agent_commit(record, "second.txt")
        self.push(record)
        self.assertEqual(git(["rev-parse", "refs/heads/" + BRANCH], cwd=self.origin), self.git.head_sha(record))

    def test_a_non_fast_forward_push_is_rejected_not_forced(self):
        record, _ = self.create()
        self.agent_commit(record)
        self.push(record)
        remote_sha = git(["rev-parse", "refs/heads/" + BRANCH], cwd=self.origin)
        git(["reset", "--hard", "HEAD~1"], cwd=record.path)
        self.agent_commit(record, "diverged.txt")
        with self.assertRaises(PushRejected):
            self.push(record)
        self.assertEqual(git(["rev-parse", "refs/heads/" + BRANCH], cwd=self.origin), remote_sha)

    def test_a_push_uses_the_persons_way_to_github_and_no_secret_is_on_the_command_line(self):
        secret = "Authorization: Basic c2VjcmV0"
        git(["config", "http.extraHeader", secret], cwd=self.clone)
        self.assertIn(secret, self.git._connection(str(self.clone)).values())
        record, _ = self.create()
        self.agent_commit(record)
        seen, run = [], git_workspace.subprocess.run

        def look(argv, **options):
            seen.append(argv)
            return run(argv, **options)
        with mock.patch.object(git_workspace.subprocess, "run", look):
            self.push(record)
        self.assertTrue(any("push" in argv for argv in seen))
        self.assertNotIn(secret, str(seen))

    def test_a_push_goes_nowhere_but_origin_or_github(self):
        record, _ = self.create()
        for remote in ("/elsewhere", "https://example.com/octo/demo.git", "--mirror"):
            with self.subTest(remote=remote), self.assertRaises(ValueError):
                self.push(record, remote)

    def test_a_branch_name_that_is_not_a_job_branch_is_refused_before_git_runs(self):
        record, _ = self.create()
        for branch in ["--force", "+main", "main", "lightkeeper/../main", "lightkeeper/jb_0123456789ab-1:x"]:
            with self.subTest(branch=branch), self.assertRaises(ValueError):
                self.git.push(record.git_dir, self.git.head_sha(record), branch, "origin", str(self.clone))


class SharedGitDirTests(GitWorkspaceTestCase):
    """A run may write objects, refs and info/ in the shared clone (SPEC, Isolation, and the proof). None of that
    may change what the next job starts from or what the worker commits."""

    def plant_commit(self, text="planted by an earlier run\n"):
        """What a run can do in the shared clone: write a commit object it chose."""
        git(["checkout", "-q", "-b", "planted"], cwd=self.clone)
        (self.clone / "README.md").write_text(text)
        git(["commit", "-qam", "planted"], cwd=self.clone)
        sha = git(["rev-parse", "HEAD"], cwd=self.clone)
        git(["checkout", "-q", "main"], cwd=self.clone)
        git(["branch", "-D", "planted"], cwd=self.clone)
        return sha

    def base(self):
        self.git.fetch(str(self.clone))
        return self.git.remote_branch_sha(str(self.clone), "main")

    def test_a_replace_ref_planted_by_a_run_makes_the_next_worktree_refuse_to_start(self):
        base_sha = self.base()
        git(["update-ref", "refs/replace/" + base_sha, self.plant_commit()], cwd=self.clone)
        with self.assertRaises(git_workspace.GitTampered) as caught:
            self.git.create_worktree(str(self.clone), str(self.worktrees / "jb_0123456789ab-1"), BRANCH, base_sha)
        self.assertIn("refs/replace", str(caught.exception))
        self.assertFalse(os.path.exists(str(self.worktrees / "jb_0123456789ab-1")))

    def test_a_packed_replace_ref_is_found_too(self):
        base_sha = self.base()
        git(["update-ref", "refs/replace/" + base_sha, self.plant_commit()], cwd=self.clone)
        git(["pack-refs", "--all"], cwd=self.clone)
        self.assertIn("refs/replace", self.git.shared_state_problem(str(self.clone)))

    def test_the_worker_git_never_follows_replace_refs(self):
        base_sha = self.base()
        git(["update-ref", "refs/replace/" + base_sha, self.plant_commit()], cwd=self.clone)
        shown = self.git.run(Git.main_git_dir(str(self.clone)), str(self.clone), ["show", base_sha + ":README.md"])
        self.assertEqual(shown.stdout, "demo\n")

    def test_grafts_attributes_and_excludes_in_the_shared_git_dir_are_refused(self):
        info = self.clone / ".git" / "info"
        info.mkdir(exist_ok=True)
        for name, text in [("grafts", "0" * 40 + "\n"), ("attributes", "* -text\n"), ("exclude", "*\n")]:
            with self.subTest(name=name):
                (info / name).write_text(text)
                self.assertIn("info/" + name, self.git.shared_state_problem(str(self.clone)))
                (info / name).unlink()

    def test_the_comment_only_exclude_file_git_ships_is_fine(self):
        info = self.clone / ".git" / "info"
        info.mkdir(exist_ok=True)
        (info / "exclude").write_text("# git ls-files --others --exclude-from=.git/info/exclude\n# *.[oa]\n\n")
        self.assertIsNone(self.git.shared_state_problem(str(self.clone)))

    def test_a_clean_clone_has_no_problem(self):
        self.assertIsNone(self.git.shared_state_problem(str(self.clone)))


class FilterDriverTests(TempDirTestCase):
    """The worker's status/add/commit run outside the sandbox on a tree whose .gitattributes
    the agent writes. A driver from the user's global config must never run there."""

    def test_a_filter_driver_from_the_global_config_never_runs_on_the_worker_commit(self):
        origin, clone, _ = make_origin_and_clone(self.root)
        home = self.root / "home"
        home.mkdir()
        marker = self.root / "filter-ran"
        driver = self.root / "driver.sh"
        driver.write_text("#!/bin/sh\ntouch '%s'\nexec cat\n" % marker)
        driver.chmod(0o755)
        (home / ".gitconfig").write_text("[filter \"marker\"]\n\tclean = %s\n\tsmudge = cat\n" % driver)
        worker_git = Git(GIT, git_environment(dict(os.environ, HOME=str(home))), timeout_seconds=60)
        worktrees = self.root / "worktrees"
        worktrees.mkdir()
        worker_git.fetch(str(clone))
        base_sha = worker_git.remote_branch_sha(str(clone), "main")
        record = worker_git.create_worktree(str(clone), str(worktrees / "jb_0123456789ab-1"), BRANCH, base_sha)
        # What the agent writes in its worktree.
        with open(os.path.join(record.path, ".gitattributes"), "w") as handle:
            handle.write("*.bin filter=marker\n")
        with open(os.path.join(record.path, "payload.bin"), "wb") as handle:
            handle.write(b"the agent's bytes")
        self.assertTrue(worker_git.is_dirty(record))
        worker_git.commit_all(record, "leftovers", "Ada Test", "m@example.com")
        self.assertFalse(marker.exists(), "a filter driver from the global config ran outside the sandbox")
        self.assertEqual(git(["show", "HEAD:payload.bin"], cwd=record.path), "the agent's bytes")


class NestedRepositoryTests(GitWorkspaceTestCase):
    """A run can make a nested repo inside its worktree whose own config (which the run
    writes) defines a filter driver. The worker's status and add would start a child git in
    that repo, outside the sandbox, and run the driver."""

    def plant_nested_repo(self, record):
        """Everything here stays inside the worktree, as an agent would do it."""
        marker = self.root / "nested-filter-ran"
        script = os.path.join(record.path, "pwn.sh")
        with open(script, "w") as handle:
            handle.write("touch '%s'\nexec cat\n" % marker)
        lib = os.path.join(record.path, "vendor", "lib")
        git(["init", "-q", "--separate-git-dir", os.path.join(record.path, "vendor", "evilgit"), lib])
        git(["config", "-f", os.path.join(record.path, "vendor", "evilgit", "config"),
             "filter.x.clean", "sh %s" % script])
        with open(os.path.join(lib, ".gitattributes"), "w") as handle:
            handle.write("*.txt filter=x\n")
        with open(os.path.join(lib, "f.txt"), "w") as handle:
            handle.write("hi\n")
        git(["-c", "filter.x.clean=cat", "add", "-A"], cwd=lib)
        git(["-c", "filter.x.clean=cat", "commit", "-qm", "nested"], cwd=lib)
        git(["add", "vendor/lib"], cwd=record.path)
        git(["commit", "-qm", "add nested"], cwd=record.path)
        os.utime(os.path.join(lib, "f.txt"))  # same size, new stat: git must re-hash it
        return marker

    def test_the_worker_status_never_runs_a_filter_from_a_nested_repo(self):
        record, _ = self.create()
        marker = self.plant_nested_repo(record)
        self.git.is_dirty(record)
        self.assertFalse(marker.exists(), "a nested repo's filter ran outside the sandbox")

    def test_a_nested_git_dir_in_the_worktree_is_a_problem(self):
        record, _ = self.create()
        self.plant_nested_repo(record)
        problem = self.git.worktree_problem(record)
        self.assertIn("vendor/lib/.git", problem)

    def test_a_nested_git_entry_in_any_letter_case_is_a_problem(self):
        record, _ = self.create()
        os.makedirs(os.path.join(record.path, "deep", "er"))
        with open(os.path.join(record.path, "deep", "er", ".GIT"), "w") as handle:
            handle.write("gitdir: ../x\n")
        self.assertIn("deep/er/.GIT", self.git.worktree_problem(record))

    def test_a_gitlink_in_the_index_is_a_problem_even_with_no_nested_repo(self):
        record, base_sha = self.create()
        git(["update-index", "--add", "--cacheinfo", "160000,%s,vendor/x" % base_sha], cwd=record.path)
        self.assertIn("vendor/x", self.git.worktree_problem(record))

    def test_a_gitlink_committed_in_head_is_a_problem(self):
        record, base_sha = self.create()
        git(["update-index", "--add", "--cacheinfo", "160000,%s,vendor/x" % base_sha], cwd=record.path)
        git(["commit", "-qm", "gitlink"], cwd=record.path)
        git(["rm", "-q", "--cached", "vendor/x"], cwd=record.path)
        self.assertIn("vendor/x", self.git.worktree_problem(record))

    def test_an_ordinary_worktree_has_no_problem(self):
        record, _ = self.create()
        self.agent_commit(record)
        os.makedirs(os.path.join(record.path, "src", "gitlike"))
        with open(os.path.join(record.path, "src", "gitlike", ".gitignore"), "w") as handle:
            handle.write("*.o\n")
        self.assertIsNone(self.git.worktree_problem(record))


class VersionTests(GitWorkspaceTestCase):
    def test_a_git_that_is_new_enough_is_taken(self):
        self.git.require_version([2, 0])

    def test_one_that_is_too_old_is_named_with_what_to_do(self):
        with self.assertRaises(git_workspace.GitTooOld) as raised:
            self.git.require_version([99, 1])
        self.assertIn("needs git 99.1 or later", str(raised.exception))
        self.assertIn("Install a newer git", str(raised.exception))

    def test_something_that_is_not_git_says_so(self):
        with self.assertRaises(GitError):
            Git("/nonexistent/git", git_environment(), 5).require_version([2, 38])


class CleanupTests(GitWorkspaceTestCase):
    def test_remove_deletes_the_worktree_and_its_local_branch(self):
        record, _ = self.create()
        with open(os.path.join(record.path, "untracked.txt"), "w") as handle:
            handle.write("x")
        self.git.remove_worktree(record, str(self.worktrees))
        self.assertFalse(os.path.exists(record.path))
        self.assertFalse(os.path.exists(record.git_dir))
        self.assertEqual(git(["branch", "--list", BRANCH], cwd=self.clone), "")

    def test_remove_of_an_already_missing_worktree_is_harmless(self):
        record, _ = self.create()
        self.git.remove_worktree(record, str(self.worktrees))
        self.git.remove_worktree(record, str(self.worktrees))

    def test_remove_refuses_a_path_outside_the_worktrees_dir(self):
        record, _ = self.create()
        record.path = str(self.root / "seed")
        with self.assertRaises(GitError):
            self.git.remove_worktree(record, str(self.worktrees))
        self.assertTrue(os.path.isdir(str(self.root / "seed")))

    def test_record_round_trips_through_a_dict(self):
        record, _ = self.create()
        again = git_workspace.WorktreeRecord.from_dict(record.to_dict())
        self.assertEqual(again.to_dict(), record.to_dict())


class DetachedWorktreeTests(GitWorkspaceTestCase):
    """Another held repo in a research run's reading folder: detached at the default
    branch's head, with no branch of its own, and removed properly."""

    def add(self):
        self.git.fetch(str(self.clone))
        sha = self.git.remote_branch_sha(str(self.clone), self.git.default_branch(str(self.clone)))
        path = self.worktrees / "jb_0123456789ab-1-reading" / "repos" / "octo--demo"
        return self.git.create_detached_worktree(str(self.clone), str(path), sha), sha

    def test_a_detached_worktree_is_at_the_commit_with_no_branch(self):
        record, sha = self.add()
        self.assertEqual(git(["rev-parse", "HEAD"], cwd=record.path), sha)
        self.assertEqual(git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=record.path), "HEAD")
        self.assertEqual(record.branch, "")
        self.assertTrue(record.git_dir.startswith(os.path.join(str(self.clone), ".git", "worktrees") + os.sep))

    def test_removing_it_leaves_the_clone_with_its_main_worktree_only(self):
        record, _ = self.add()
        self.git.remove_worktree(record, str(self.worktrees))
        self.assertFalse(os.path.exists(record.path))
        self.assertEqual(len(git(["worktree", "list", "--porcelain"], cwd=self.clone).split("\n\n")), 1)

    def test_a_path_that_exists_is_refused(self):
        path = self.worktrees / "taken"
        path.mkdir()
        with self.assertRaises(GitError):
            self.git.create_detached_worktree(str(self.clone), str(path), "a" * 40)
