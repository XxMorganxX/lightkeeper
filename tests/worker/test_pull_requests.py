"""The gh boundary, against a fake gh that records how it was called. No real GitHub."""

from __future__ import annotations

import json
import stat
import sys

from tests.worker.helpers import TempDirTestCase
from worker.pull_requests import (GhPullRequestOpener, PullRequestError, as_code_block, as_code_span,
                                   is_pull_request_url)

FAKE_GH = r'''
import json, os, sys
from pathlib import Path
here = Path(__file__).resolve().parent
with open(str(here / "gh.calls"), "a") as log:
    log.write(json.dumps({"argv": sys.argv[1:], "stdin": sys.stdin.read(), "cwd": os.getcwd()}) + "\n")
if (here / "gh-fails").exists():
    sys.stderr.write("GraphQL: something went wrong\n"); sys.exit(1)
if sys.argv[1:3] == ["pr", "list"]:
    print((here / "matches.json").read_text())
if sys.argv[1:3] == ["pr", "create"]:
    print("https://github.com/octo/demo/pull/7")
sys.exit(0)
'''


class GhPullRequestOpenerTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.gh = self.root / "gh"
        self.gh.write_text("#!%s\n%s" % (sys.executable, FAKE_GH))
        self.gh.chmod(self.gh.stat().st_mode | stat.S_IEXEC)
        self.opener = GhPullRequestOpener(str(self.gh), {"PATH": "/usr/bin:/bin"}, cwd=str(self.root),
                                          timeout_seconds=30)

    def test_open_and_lately_merged_ones_are_listed_as_plain_data(self):
        (self.root / "matches.json").write_text(json.dumps([
            {"number": 4, "title": "Fix\nthe guard " + "x" * 50, "baseRefName": "dev",
             "url": "https://github.com/octo/demo/pull/4"}]))
        found = self.opener.lately("octo/demo", 30, 20, 20)
        self.assertEqual([(one["number"], one["state"], one["base"], one["title"]) for one in found],
                         [(4, "open", "dev", "Fix the guard xxxxxx"), (4, "merged", "dev", "Fix the guard xxxxxx")])
        self.assertEqual(self.calls()[0]["argv"], ["pr", "list", "--repo=octo/demo", "--state=open", "--limit=30",
                                                   "--json=number,title,baseRefName,url"])
        with self.assertRaises(ValueError):
            self.opener.lately("--repo=x", 1, 1, 9)

    def calls(self):
        return [json.loads(line) for line in (self.root / "gh.calls").read_text().splitlines()]

    def test_create_passes_every_job_value_in_flag_equals_form_and_the_body_on_stdin(self):
        url = self.opener.create("octo/demo", "main", "lightkeeper/jb_0123456789ab-1", "--title-looks-like-a-flag",
                                 "the body")
        self.assertEqual(url, "https://github.com/octo/demo/pull/7")
        call = self.calls()[0]
        self.assertEqual(call["argv"], ["pr", "create", "--repo=octo/demo", "--base=main",
                                        "--head=lightkeeper/jb_0123456789ab-1",
                                        "--title=--title-looks-like-a-flag", "--body-file=-"])
        self.assertEqual(call["stdin"], "the body")

    def test_a_pull_request_from_a_fork_names_the_forks_owner_with_the_branch(self):
        self.opener.create("octo/demo", "main", "lightkeeper/jb_0123456789ab-1", "t", "b", head_owner="forker")
        self.assertIn("--head=forker:lightkeeper/jb_0123456789ab-1", self.calls()[0]["argv"])
        self.assertIn("--repo=octo/demo", self.calls()[0]["argv"])

    def test_a_fork_owner_that_is_not_a_plain_name_is_refused_before_gh_runs(self):
        for owner in ["-x", "a:b", "a/b", "", "a b"]:
            with self.subTest(owner=owner):
                with self.assertRaises(ValueError):
                    self.opener.create("octo/demo", "main", "lightkeeper/jb_0123456789ab-1", "t", "b", head_owner=owner)
        self.assertFalse((self.root / "gh.calls").exists())

    def test_recovery_matches_only_the_exact_head_repo_branch_base_and_commit(self):
        branch = "lightkeeper/jb_0123456789ab-1"
        match = dict(url="https://github.com/octo/demo/pull/7", headRefName=branch,
                     headRepositoryOwner=dict(login="fork"), headRepository=dict(name="copy"),
                     headRefOid="a"*40, baseRefName="main")
        path = self.root / "matches.json"
        path.write_text(json.dumps([match]))
        args = ("octo/demo", "main", "fork/copy", branch, "a"*40)
        self.assertEqual(self.opener.find(*args), match["url"])
        for changes in (dict(baseRefName="other"), dict(headRepositoryOwner=dict(login="unknown")),
                        dict(headRefOid="b"*40), dict(headRefName="other")):
            path.write_text(json.dumps([dict(match, **changes)]))
            self.assertIsNone(self.opener.find(*args))

    def test_create_never_runs_inside_a_worktree(self):
        self.opener.create("octo/demo", "main", "lightkeeper/jb_0123456789ab-1", "t", "b")
        self.assertEqual(self.calls()[0]["cwd"], str(self.root))

    def test_a_title_with_newlines_is_flattened(self):
        self.opener.create("octo/demo", "main", "lightkeeper/jb_0123456789ab-1", "one\ntwo", "b")
        self.assertIn("--title=one two", self.calls()[0]["argv"])

    def test_comment_ends_options_before_the_url(self):
        self.opener.comment("https://github.com/octo/demo/pull/7", "feedback done")
        call = self.calls()[0]
        self.assertEqual(call["argv"], ["pr", "comment", "--body-file=-", "--", "https://github.com/octo/demo/pull/7"])
        self.assertEqual(call["stdin"], "feedback done")

    def test_a_failing_gh_raises_with_its_message(self):
        (self.root / "gh-fails").touch()
        with self.assertRaises(PullRequestError) as raised:
            self.opener.create("octo/demo", "main", "lightkeeper/jb_0123456789ab-1", "t", "b")
        self.assertIn("GraphQL", str(raised.exception))

    def test_values_that_could_be_options_are_refused_before_gh_runs(self):
        with self.assertRaises(ValueError):
            self.opener.create("octo/demo", "-main", "lightkeeper/jb_0123456789ab-1", "t", "b")
        with self.assertRaises(ValueError):
            self.opener.comment("--repo=evil/repo", "x")
        self.assertFalse((self.root / "gh.calls").exists())

    def test_pull_request_urls_must_be_in_the_jobs_repo(self):
        self.assertTrue(is_pull_request_url("https://github.com/octo/demo/pull/7", "octo/demo"))
        self.assertFalse(is_pull_request_url("https://github.com/octo/other/pull/7", "octo/demo"))
        self.assertFalse(is_pull_request_url("https://github.com/octo/demo/pull/7x", "octo/demo"))
        self.assertFalse(is_pull_request_url("http://github.com/octo/demo/pull/7", "octo/demo"))

    def test_the_repo_in_a_pull_request_url_compares_ignoring_case(self):
        # gh prints the canonical case; the job may spell the slug differently.
        self.assertTrue(is_pull_request_url("https://github.com/octo/demo/pull/7", "Octo/Demo"))
        self.assertTrue(is_pull_request_url("https://github.com/Octo/Demo/pull/7", "octo/demo"))
        self.assertFalse(is_pull_request_url("https://github.com/octo/demo/x/pull/7", "octo/demo"))


class UntrustedTextTests(TempDirTestCase):
    """Run text goes on GitHub as code, so an image or link in it never loads or renders."""

    def test_a_code_block_fence_is_longer_than_any_backtick_run_in_the_text(self):
        block = as_code_block("before\n````\n![x](https://evil.example/)\n")
        lines = block.splitlines()
        self.assertEqual(lines[0], "`````")
        self.assertEqual(lines[-1], "`````")
        self.assertEqual(lines[1:-1], ["before", "````", "![x](https://evil.example/)"])

    def test_plain_text_gets_a_three_backtick_fence(self):
        self.assertEqual(as_code_block("hello"), "```\nhello\n```")

    def test_a_code_span_is_one_line_with_pipes_escaped(self):
        self.assertEqual(as_code_span("ABC-1 | x\n![y](u)"), "`ABC-1 \\| x ![y](u)`")

    def test_a_code_span_outlasts_backticks_in_the_text(self):
        self.assertEqual(as_code_span("a `b` c"), "``a `b` c``")
        self.assertEqual(as_code_span("`edge`"), "`` `edge` ``")
