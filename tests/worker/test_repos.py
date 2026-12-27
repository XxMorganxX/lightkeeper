"""What a repo is called, and what can be done with a result in it."""

from __future__ import annotations

import unittest

from worker import repos
from worker.config import MachineConfig
from worker.slugs import is_valid_slug


class SlugFromUrlTests(unittest.TestCase):
    def test_github_urls_in_https_and_ssh_forms_give_the_slug(self):
        for url in ["https://github.com/octo/demo", "https://github.com/octo/demo.git",
                    "https://github.com/octo/demo/", "git@github.com:octo/demo.git", "git@github.com:octo/demo",
                    "ssh://git@github.com/octo/demo.git", "https://GitHub.com/octo/demo.git"]:
            with self.subTest(url=url):
                self.assertEqual(repos.github_slug_from_url(url), "octo/demo")

    def test_urls_that_are_not_plainly_github_give_nothing(self):
        for url in ["http://github.com/octo/demo", "https://github.com.evil.example/octo/demo",
                    "https://evil.example/github.com/octo/demo", "https://user:secret@github.com/octo/demo",
                    "https://github.com/octo/demo/extra", "github.com:octo/demo", "/srv/git/demo.git",
                    "file:///srv/git/demo.git", "ssh://git@github.com:2222/octo/demo", "https://github.com/octo",
                    "git@github.com:octo/../demo", "", None]:
            with self.subTest(url=url):
                self.assertIsNone(repos.github_slug_from_url(url))


class ForkUrlTests(unittest.TestCase):
    """The fork is pushed to in the form the clone's origin uses, so the same credentials apply."""

    def test_the_fork_url_keeps_the_origins_form(self):
        for origin, expected in [("https://github.com/octo/demo.git", "https://github.com/forker/demo.git"),
                                 ("https://github.com/octo/demo", "https://github.com/forker/demo.git"),
                                 ("git@github.com:octo/demo.git", "git@github.com:forker/demo.git"),
                                 ("ssh://git@github.com/octo/demo.git", "ssh://git@github.com/forker/demo.git")]:
            with self.subTest(origin=origin):
                self.assertEqual(repos.fork_url(origin, "forker/demo"), expected)
                self.assertEqual(repos.github_slug_from_url(expected), "forker/demo")

    def test_an_origin_that_is_not_plainly_github_or_a_fork_that_is_not_a_slug_gives_nothing(self):
        self.assertIsNone(repos.fork_url("/srv/git/demo.git", "forker/demo"))
        self.assertIsNone(repos.fork_url("https://github.com/octo/demo.git", "--upload-pack=x"))
        self.assertIsNone(repos.fork_url(None, "forker/demo"))


class LocalNameTests(unittest.TestCase):
    def test_a_repo_that_is_not_on_github_is_named_after_its_machine_and_folder(self):
        self.assertEqual(repos.local_slug("buildbox", "notes", []), "local.buildbox/notes")

    def test_a_second_folder_of_the_same_name_gets_a_number(self):
        self.assertEqual(repos.local_slug("buildbox", "notes", ["local.buildbox/notes"]), "local.buildbox/notes-2")
        self.assertEqual(repos.local_slug("buildbox", "Notes", ["local.buildbox/notes", "local.buildbox/notes-2"]).lower(),
                         "local.buildbox/notes-3")

    def test_whatever_the_folder_is_called_the_name_is_one_that_works(self):
        for folder in ("my notes", "caf\u00e9", "...", "-x", "", "a" * 300):
            with self.subTest(folder=folder):
                name = repos.local_slug("buildbox", folder, [])
                self.assertTrue(is_valid_slug(name) and repos.is_local(name) and not repos.is_github(name), name)


class WhatCanBeDoneTests(unittest.TestCase):
    def test_a_branch_always_and_a_pull_request_only_on_github_with_gh_signed_in(self):
        self.assertEqual(repos.ways_out(["local.buildbox/demo", "octo/demo"], True),
                         {"local.buildbox/demo": ["branch"], "octo/demo": ["branch", "pull_request"]})
        self.assertEqual(repos.ways_out(["octo/demo"], False), {"octo/demo": ["branch"]})

    def test_a_setup_command_is_found_whatever_the_case(self):
        machine = MachineConfig("http://127.0.0.1:1", "/t", "/repos", {"Octo/Demo": "make deps"}, "/wt")
        self.assertEqual(repos.setup_command_for(machine, "octo/DEMO"), "make deps")
        self.assertIsNone(repos.setup_command_for(machine, "octo/other"))
