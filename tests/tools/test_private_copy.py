"""A private copy of this repository (docs/public-and-private.md): the whole public repository plus one folder, private/,
with everything of one person's. These run tools/boundary.py and its hooks against real git repositories on disk, all
invented. As in test_boundary.py, every private-looking text is put together while the test runs."""

import json
import os
import re
import shutil
import subprocess
import unittest
import unittest.mock

from tests.tools.test_boundary import BoundaryTest, HOME, MAIL, OUR_KEY, PERSON, REPO_ROOT, URL

MARKER = "private/private-copy.json"
PUBLIC = URL + "github.com/octo/lightkeeper.git"
MINE = URL + "github.com/you/my-lightkeeper.git"
OTHER = URL + "github.com/octo/elsewhere.git"
WORD = "zeb" + "rafish"
GUIDE = os.path.join(REPO_ROOT, "docs", "public-and-private.md")


def rules_naming(folder, public):
    """The rules of this checkout, with another address for the public repository."""
    path = os.path.join(folder, "tools", "boundary.json")
    with open(path, encoding="utf-8") as handle:
        rules = json.load(handle)
    rules["public_repositories"] = [public]
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(rules, handle, indent=2)


def documented(name):
    """The shell lines of the guide that stand under `<!-- try: name -->`, so that what it tells people to type is tried."""
    with open(GUIDE, encoding="utf-8") as handle:
        found = re.search(r"^<!-- try: %s -->\n+```sh\n(.*?)^```$" % name, handle.read(), re.S | re.M)
    if found is None:
        raise AssertionError("the guide has no block named %s" % name)
    return found.group(1)


class InOneClone(BoundaryTest):
    """One scratch repository, checked by this checkout's script."""

    def setUp(self):
        super().setUp()
        self.git("remote", "add", "origin", MINE)

    def mark(self, remote=MINE, text=None):
        self.add(MARKER, text if text is not None else json.dumps({"private_copy": 1, "remote": remote}))

    def words(self):
        self.add("private/checks/private-words.txt", WORD + "\n")

    def assert_refused(self, rule, *args, **options):
        code, said = self.check(*args, **options)
        self.assertEqual(code, 1, said)
        self.assertIn(rule, said)
        return said

    def push(self, url, remote="origin", ours=None):
        line = "refs/heads/main %s refs/heads/main %s\n" % (ours or self.git("rev-parse", "HEAD"), "0" * 40)
        return self.check("--push", remote, url, stdin=line)


class WhatPrivateMayHold(InOneClone):
    def test_what_is_one_persons_is_fine_in_private(self):
        self.mark()
        self.add("private/settings.json", '{"machines": {"buildbox": {"folders": ["%s/code"]}}}' % HOME)
        self.add("private/AGENTS.md", "Ask %s%sfastmail.com about %s\n" % (PERSON, "@", URL + PERSON + "-labs.com"))
        self.add("private/checks/private-words.txt", WORD + "\n")
        self.add("private/notes/plan.md", "The %s project\n" % WORD)
        self.add("private/tasks/idea.md", "x\n")
        self.add("private/machines/plan.png", b"\x89PNG\0\0")
        self.add("private/phone.env.example", "TOKEN=\n")
        self.assert_clean()
        self.assert_clean("--staged")
        self.commit("About " + WORD)
        self.assert_clean("--history")

    def test_what_no_repository_may_hold_is_refused_in_private_too(self):
        self.mark()
        for path in ("private/.env", "private/phone.env", "private/x.sqlite3", "private/up.log", "private/run.jsonl",
                     "private/server.pem", "private/id_ed25519", "private/identity.json", "private/machine.json",
                     "private/queue.sock", "private/state/notes.md", "private/keys/page", "private/a/tokens/x",
                     "private/transcripts/1.txt", "private/logs/up.txt", "private/.netrc", "private/auth.json",
                     "private/.credentials.json"):
            with self.subTest(path=path):
                self.add(path, "x\n")
                self.assertIn("%s  file-name" % path, self.assert_refused("file-name", "--staged"))
                self.git("rm", "-qf", "--cached", path)
                os.remove(os.path.join(self.repo, path))

    def test_a_key_is_refused_in_private_whatever_holds_it(self):
        self.mark()
        for path, content, rule in (("private/notes.md", "KEY=%s\n" % OUR_KEY, "api-key"),
                                    ("private/blob", b"\0\0" + OUR_KEY.encode(), "api-key"),
                                    ("private/key.txt", "-----BEGIN " + "PRIV" + "ATE KEY-----\n", "private-key"),
                                    ("private/store", b"SQLite format 3\0" + b"\0" * 20, "file-name")):
            with self.subTest(path=path):
                self.add(path, content)
                self.assert_refused(rule, "--staged")
                self.git("rm", "-qf", "--cached", path)
                os.remove(os.path.join(self.repo, path))

    def test_a_key_is_refused_in_the_message_of_a_commit_of_private_things(self):
        self.mark()
        message = self.write("message.txt", "Use %s\n" % OUR_KEY, folder=self.folder)
        self.assert_refused("api-key", "--message", message)

    def test_everything_outside_private_is_still_checked_as_for_the_public(self):
        self.mark()
        self.words()
        self.commit()
        self.add("notes.md", "The %s project in %s\n" % (WORD, HOME))
        said = self.assert_refused("private-word", "--staged")
        self.assertIn("notes.md:1  home-path", said)
        self.assertNotIn(WORD, said)

    def test_a_message_is_free_only_when_the_commit_is_all_private(self):
        self.mark()
        self.words()
        self.commit()
        message = self.write("message.txt", "For the %s machine\n" % WORD, folder=self.folder)
        self.add("private/a.md", "x\n")
        self.assert_clean("--message", message)
        self.add("notes.md", "fine\n")
        self.assert_refused("private-word", "--message", message)
        self.git("reset", "-q")
        self.assert_refused("private-word", "--message", message)  # nothing staged: what it is about is not known

    def test_the_words_in_private_are_found_without_a_variable(self):
        self.mark()
        self.words()
        self.assertNotIn("LIGHTKEEPER_PRIVATE_WORDS", self.environ)
        self.add("notes.md", "The %s project\n" % WORD)
        self.assert_refused("notes.md:1  private-word", "--staged")
        self.environ["LIGHTKEEPER_PRIVATE_WORDS"] = os.path.join(self.repo, "private", "checks", "private-words.txt")
        self.assert_refused("notes.md:1  private-word", "--staged")

    def test_the_names_in_the_settings_in_private_are_looked_for_outside_it(self):
        del self.environ["CI"]
        self.mark()
        self.add("private/settings.json", '{"machines": {"rosebud": {}}}')
        self.add("notes.md", "The run on rosebud failed\n")
        code, said = self.check("--staged")
        self.assertEqual(code, 1)
        self.assertIn("notes.md:1  private-word", said)
        self.assertNotIn("Note: The names in your settings", said)

    def test_private_is_the_one_settings_folder_the_checkout_may_hold(self):
        self.mark()
        self.add("private/settings.json", "{}")
        self.environ["LIGHTKEEPER_SETTINGS"] = os.path.join(self.repo, "private")
        self.assert_clean()
        self.assert_clean("--staged")
        for folder in ("mine", "private/deeper", "."):
            with self.subTest(folder=folder):
                self.environ["LIGHTKEEPER_SETTINGS"] = os.path.join(self.repo, folder)
                self.assert_refused("LIGHTKEEPER_SETTINGS  settings-folder", "--staged")
        del self.environ["LIGHTKEEPER_SETTINGS"]
        self.write("mine/settings.json", "{}")
        self.assert_refused("mine/  settings-folder")

    def test_a_state_folder_in_private_is_refused_even_when_git_ignores_it(self):
        self.mark()
        self.write("private/state/keys/page.env", "")
        self.assert_refused("private/state/  state-folder")
        shutil.rmtree(os.path.join(self.repo, "private", "state"))
        self.environ["LIGHTKEEPER_HOME"] = os.path.join(self.repo, "private")
        self.assert_refused("LIGHTKEEPER_HOME  state-folder")

    def test_only_the_folder_at_the_root_spelled_so_is_private(self):
        self.mark()
        sha = self.git("hash-object", "-w", self.write("blob", "x\n", folder=self.folder))
        for path in ("docs/private/a.md", "Private/b.md"):
            with self.subTest(path=path):
                # Written into the index, because a disk that ignores capitals would put Private/ into private/.
                self.git("update-index", "--add", "--cacheinfo", "100644,%s,%s" % (sha, path))
                self.assert_refused("%s  file-name" % path, "--staged")
                self.git("update-index", "--force-remove", path)


class HowItKnows(InOneClone):
    """The marker. Whenever in doubt, the check is the one of a public clone."""

    def assert_strict(self):
        self.add("private/a.md", "x\n")
        self.environ["LIGHTKEEPER_SETTINGS"] = os.path.join(self.repo, "private")
        said = self.assert_refused("private/a.md  file-name", "--staged")
        self.assertIn("settings-folder", said)
        return said

    def test_without_a_marker_private_is_refused(self):
        self.assert_strict()

    def test_a_marker_that_is_not_tracked_does_not_count(self):
        self.write(MARKER, json.dumps({"private_copy": 1, "remote": MINE}))
        self.assert_strict()

    def test_a_damaged_marker_does_not_count_and_that_is_said(self):
        for text in ("", "{", "[]", "{}", '{"private_copy": 1}', '{"private_copy": 1, "remote": ""}',
                     '{"private_copy": "yes", "remote": "%s"}' % MINE, '{"private_copy": 1, "remote": 5}'):
            with self.subTest(text=text):
                self.mark(text=text)
                self.assertIn("Note: %s" % MARKER, self.assert_strict())

    def test_a_marker_that_is_a_link_does_not_count(self):
        self.write("marker.json", json.dumps({"private_copy": 1, "remote": MINE}))
        os.makedirs(os.path.join(self.repo, "private"))
        os.symlink("../marker.json", os.path.join(self.repo, MARKER))
        self.git("add", "-f", MARKER)
        self.assert_strict()

    def test_a_marker_that_names_the_public_repository_does_not_count(self):
        rules = boundary_rules()
        public = rules["public_repositories"][0]
        owner_and_name = public.split("github.com/")[1]
        for remote in (public, public.upper().replace("HTTPS", "https"), "git@github.com:%s.git" % owner_and_name,
                       "ssh://git@ssh.github.com:443/%s" % owner_and_name, "git@some-alias:%s" % owner_and_name):
            with self.subTest(remote=remote):
                self.mark(remote)
                self.assert_strict()

    def test_a_marker_added_in_a_public_clone_does_not_count(self):
        self.git("remote", "set-url", "origin", boundary_rules()["public_repositories"][0])
        self.mark()
        self.assertIn("Note: %s" % MARKER, self.assert_strict())


class WhereItMayBePushed(InOneClone):
    def test_a_private_copy_is_pushed_to_the_address_in_its_marker_and_nowhere_else(self):
        self.mark()
        self.add("private/a.md", "x\n")
        self.commit()
        for url in (MINE, "git@github.com:you/my-lightkeeper.git", "ssh://git@github.com/You/My-Lightkeeper"):
            with self.subTest(url=url):
                self.assertEqual(self.push(url)[0], 0, self.push(url)[1])
        for url in (boundary_rules()["public_repositories"][0], OTHER, MINE.replace("you/", "someone/"),
                    URL + "gitlab.com/you/my-lightkeeper.git", os.path.join(self.folder, "a-folder.git")):
            with self.subTest(url=url):
                code, said = self.push(url)
                self.assertEqual(code, 1, said)
                self.assertIn("private-remote", said)

    def test_the_history_of_a_private_copy_stays_even_when_a_branch_without_private_is_checked_out(self):
        self.add("notes.md", "clean\n")
        first = self.commit()
        self.mark()
        self.commit()
        self.git("checkout", "-q", "-b", "for-everyone", first)
        for url in (boundary_rules()["public_repositories"][0], OTHER):
            code, said = self.push(url)
            self.assertEqual(code, 1, said)
            self.assertIn("private-remote", said)
        self.assertEqual(self.push(MINE)[0], 0)

    def test_nothing_is_pushed_from_a_copy_whose_marker_names_no_address(self):
        self.mark(text="{")
        self.commit()
        self.assertIn("private-remote", self.push(MINE)[1])

    def test_a_fetched_branch_does_not_choose_where_a_copy_may_go(self):
        self.add("notes.md", "clean\n")
        first = self.commit()
        self.mark()
        self.commit()
        self.git("checkout", "-q", "-b", "theirs")
        self.mark(OTHER)
        with unittest.mock.patch.dict(os.environ, {"GIT_COMMITTER_DATE": "2037-01-01T00:00:00Z"}):
            theirs = self.commit()
        self.git("checkout", "-q", "-b", "old", first)
        self.git("branch", "-q", "-D", "theirs")
        self.git("update-ref", "refs/remotes/friend/main", theirs)
        self.assertIn("private-remote", self.push(OTHER)[1])
        self.assertEqual(self.push(MINE)[0], 0)

    def test_a_list_of_words_that_is_a_link_to_nothing_stops_the_check(self):
        place = os.path.join(os.environ["HOME"], ".config", "lightkeeper")
        os.makedirs(place)
        os.symlink(os.path.join(self.folder, "gone.txt"), os.path.join(place, "private-words.txt"))
        self.add("notes.md", "fine\n")
        code, said = self.check("--staged")
        self.assertEqual(code, 2, said)

    def test_a_public_clone_pushes_nothing_that_has_private_in_it(self):
        self.add("notes.md", "clean\n")
        self.commit()
        self.assertEqual(self.push(OTHER), (0, ""))
        self.add("private/a.md", "x\n")
        self.commit()
        self.git("rm", "-rqf", "private")
        self.commit("Take it out again")
        for url in (boundary_rules()["public_repositories"][0], OTHER):
            code, said = self.push(url)
            self.assertEqual(code, 1, said)
            self.assertIn("private/a.md  file-name", said)


def boundary_rules():
    with open(os.path.join(REPO_ROOT, "tools", "boundary.json"), encoding="utf-8") as handle:
        return json.load(handle)


class WithRealRepositories(BoundaryTest):
    """A public repository on disk, a clone of it, and private copies made by the guide's own lines."""

    def setUp(self):
        super().setUp()
        os.environ["LIGHTKEEPER_HOME"] = self.environ["LIGHTKEEPER_HOME"]
        os.environ["CI"] = "true"
        os.environ.update({"GIT_AUTHOR_NAME": "You", "GIT_COMMITTER_NAME": "You",
                           "GIT_AUTHOR_EMAIL": MAIL,
                           "GIT_COMMITTER_EMAIL": MAIL})
        self.public, self.mine, self.unknown = (os.path.join(self.folder, name) for name in ("public.git", "mine.git", "unknown.git"))
        for bare in (self.public, self.mine, self.unknown):
            self.git("init", "-q", "--bare", "-b", "main", bare)
        seed = os.path.join(self.folder, "seed")
        os.mkdir(seed)
        shutil.copytree(os.path.join(REPO_ROOT, "tools"), os.path.join(seed, "tools"), ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(os.path.join(REPO_ROOT, ".gitignore"), seed)
        rules_naming(seed, self.public)
        self.write("tools/boundary-allow.txt", "", folder=seed)
        self.write("app.py", "print('one')\n", folder=seed)
        for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-q", "-m", "Start"),
                     ("push", "-q", self.public, "main")):
            self.git(*args, folder=seed)

    def shell(self, script, folder):
        done = subprocess.run(["sh", "-e", "-c", script], cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True)
        self.assertEqual(done.returncode, 0, done.stdout)
        return done.stdout

    def documented(self, name):
        script = documented(name)
        public = boundary_rules()["public_repositories"][0]
        return script.replace(public + ".git", self.public).replace(public, self.public).replace(MINE, self.mine)

    def private_copy(self):
        self.shell(self.documented("make"), self.folder)
        return os.path.join(self.folder, "my-lightkeeper")

    def public_clone(self):
        clone = os.path.join(self.folder, "clone")
        self.git("clone", "-q", self.public, clone)
        self.shell("python3 tools/boundary.py install", clone)
        return clone

    def stage_and_commit(self, folder, message="A change", add="."):
        self.git("add", add, folder=folder)
        return self.git("commit", "-m", message, folder=folder, check=False)

    def refused_push(self, folder, *args):
        done = self.git("push", *args, folder=folder, check=False)
        self.assertNotEqual(done.returncode, 0, done.stdout)
        return done.stdout

    def on_server(self, bare):
        return self.git("ls-tree", "-r", "--name-only", "main", folder=bare, check=False).stdout

    def test_the_guide_makes_a_private_copy_that_takes_in_updates_and_gives_nothing_away(self):
        copy = self.private_copy()
        self.assertIn(MARKER, self.on_server(self.mine))
        self.assertNotIn("private", self.on_server(self.public))
        # Its own things, committed and pushed with the hooks on.
        self.write("private/settings.json", '{"note": "%s"}' % HOME, folder=copy)
        self.assertEqual(self.stage_and_commit(copy).returncode, 0)
        self.git("push", "-q", folder=copy)
        # A change for everyone is made in a public clone, by anybody.
        friend = self.public_clone()
        self.write("app.py", "print('two')\n", folder=friend)
        self.assertEqual(self.stage_and_commit(friend).returncode, 0)
        self.git("push", "-q", "origin", "main", folder=friend)
        self.shell(self.documented("update"), copy)
        self.assertIn("two", self.git("show", "main:app.py", folder=self.mine))
        self.assertEqual(self.shell(self.documented("compare"), copy), "")
        # Nothing goes the other way.
        self.assertIn("private-remote", self.refused_push(copy, self.public, "main"))
        self.assertIn("private-remote", self.refused_push(copy, self.unknown, "main"))
        self.refused_push(copy, "public", "main")
        self.assertNotIn("private", self.on_server(self.public))
        self.assertEqual(self.on_server(self.unknown).find("app.py"), -1)

    def test_a_second_machine_gets_the_same_private_copy(self):
        self.private_copy()
        second = os.path.join(self.folder, "second")
        os.mkdir(second)
        self.shell(self.documented("another-machine"), second)
        copy = os.path.join(second, "my-lightkeeper")
        self.assertIn("private-remote", self.refused_push(copy, self.public, "main"))
        self.without_the_tool(copy)
        self.assertIn("private-remote", self.refused_push(copy, self.public, "main"))

    def without_the_tool(self, copy):
        """Check out a branch that has neither tools/ nor private/, as an old one has."""
        self.git("checkout", "-q", "--orphan", "old", folder=copy)
        self.git("rm", "-rqf", ".", folder=copy)
        shutil.rmtree(os.path.join(copy, "tools"), ignore_errors=True)
        self.assertFalse(os.path.exists(os.path.join(copy, "tools", "boundary.py")))

    def test_no_checkout_takes_the_hooks_of_a_private_copy_away(self):
        copy = self.private_copy()
        self.without_the_tool(copy)
        for where in (self.public, self.unknown):
            self.assertIn("private-remote", self.refused_push(copy, where, "main"))
        self.assertEqual(self.on_server(self.unknown).find("app.py"), -1)
        self.git("push", "-q", "origin", "main", folder=copy)
        self.write("notes.md", OUR_KEY + "\n", folder=copy)
        self.assertNotEqual(self.stage_and_commit(copy, add="notes.md").returncode, 0)

    def test_installing_in_a_copy_takes_over_from_the_public_hooks_and_no_others(self):
        copy = self.private_copy()
        self.git("config", "core.hooksPath", "tools/hooks", folder=copy)
        self.shell("python3 tools/boundary.py install", copy)
        self.assertEqual(self.git("config", "--get", "core.hooksPath", folder=copy, check=False).stdout.strip(), "")
        self.write(".git/hooks/pre-push", "#!/bin/sh\nexit 0\n", folder=copy)
        done = subprocess.run(["python3", "tools/boundary.py", "install"], cwd=copy, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(done.returncode, 2, done.stdout)

    def test_a_persons_own_check_runs_before_a_commit(self):
        copy = self.private_copy()
        self.write("private/hooks/pre-commit", "#!/bin/sh\necho my own check says no\nexit 1\n", folder=copy)
        os.chmod(os.path.join(copy, "private", "hooks", "pre-commit"), 0o755)
        done = self.stage_and_commit(copy)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("my own check says no", done.stdout)

    def test_the_guides_gitignore_leaves_out_every_file_that_no_repository_may_hold(self):
        copy = self.private_copy()
        rules = boundary_rules()
        paths = ["private/a/" + name.replace("*", "x") for name in rules["private_names_refused"]]
        paths += ["private/%s/x" % folder for folder in rules["private_folders_refused"]]
        for path in paths:
            self.write(path, "x\n", folder=copy)
        self.git("add", "-A", folder=copy)
        self.assertEqual(self.git("diff", "--cached", "--name-only", folder=copy).split(), [])

    def test_a_key_in_private_is_stopped_at_the_commit(self):
        copy = self.private_copy()
        self.write("private/notes.md", OUR_KEY + "\n", folder=copy)
        done = self.stage_and_commit(copy)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("private/notes.md:1  api-key", done.stdout)

    def test_git_takes_the_persons_own_things_in_private_and_leaves_what_no_repository_holds(self):
        copy = self.private_copy()
        kept = ["private/settings.json", "private/checks/private-words.txt", "private/prompts/notes.md",
                "private/machines/lightkeeper.json", "private/phone.env.example", "private/connectors/settings.js"]
        left = ["private/.env", "private/phone.env", "private/up.log", "private/x.sqlite3", "private/server.pem",
                "private/a.key", "private/state/keys/page", "private/keys/x", "private/logs/x", "private/machine.json",
                "private/identity.json", "private/connectors/node_modules/x.js", "private/__pycache__/a.pyc",
                "private/.DS_Store"]
        for path in kept + left:
            self.write(path, "x\n", folder=copy)
        self.git("add", "-A", folder=copy)
        staged = self.git("diff", "--cached", "--name-only", folder=copy).split()
        self.assertEqual(sorted(staged), sorted(kept))

    def test_somebody_who_makes_private_in_a_public_clone_gets_nothing_of_it_in(self):
        clone = self.public_clone()
        self.write("private/notes.md", "x\n", folder=clone)
        self.write("docs/private/notes.md", "x\n", folder=clone)
        self.assertEqual(self.git("status", "--porcelain", folder=clone), "")
        self.git("add", "-f", "private/notes.md", folder=clone)
        done = self.git("commit", "-m", "Notes", folder=clone, check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("private/notes.md  file-name", done.stdout)

    def test_a_marker_added_in_a_public_clone_opens_nothing(self):
        clone = self.public_clone()
        self.write(MARKER, json.dumps({"private_copy": 1, "remote": self.mine}), folder=clone)
        self.write("private/notes.md", "x\n", folder=clone)
        self.git("add", "-f", "private", folder=clone)
        self.assertNotEqual(self.git("commit", "-m", "Notes", folder=clone, check=False).returncode, 0)
        self.git("commit", "-q", "--no-verify", "-m", "Notes", folder=clone)
        self.assertIn("private-remote", self.refused_push(clone, "origin", "main"))
        self.assertNotIn("private", self.on_server(self.public))

    def test_a_clash_free_merge_needs_nothing_and_the_push_after_it_goes(self):
        copy = self.private_copy()
        self.write("private/a.md", "mine\n", folder=copy)
        self.stage_and_commit(copy)
        # A word of this person's that the public already has, in what somebody else wrote there.
        friend = self.public_clone()
        self.write("app.py", "print('%s')\n" % WORD, folder=friend)
        self.stage_and_commit(friend, "About the %s" % WORD)
        self.git("push", "-q", "origin", "main", folder=friend)
        self.write("private/checks/private-words.txt", WORD + "\n", folder=copy)
        self.stage_and_commit(copy)
        self.git("fetch", "-q", "public", folder=copy)
        self.git("merge", "-q", "--no-edit", "public/main", folder=copy)
        self.git("push", "-q", "origin", "main", folder=copy)
        self.assertIn("app.py", self.on_server(self.mine))


if __name__ == "__main__":
    unittest.main()
