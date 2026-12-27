from __future__ import annotations

import unittest

from queue_service import validation


class JobIdTests(unittest.TestCase):
    def test_accepts_jb_and_twelve_lowercase_hex(self):
        self.assertTrue(validation.is_job_id("jb_0123456789ab"))

    def test_rejects_anything_that_could_reach_outside_the_transcripts_folder(self):
        for value in ["jb_../../etc", "../jb_0123456789ab", "jb_0123456789AB", "jb_0123456789abc",
                      "jb_0123456789a", "jb_0123456789ab/", "", None, 5, "jb_01234567%2e"]:
            self.assertFalse(validation.is_job_id(value), value)


class RepoSlugTests(unittest.TestCase):
    def test_accepts_owner_and_name(self):
        for value in ["octo/demo", "a/b", "org.name/repo_1", "owner/.github"]:
            self.assertTrue(validation.is_repo_slug(value, 140), value)

    def test_rejects_dot_tricks_options_and_extra_segments(self):
        for value in ["../x", "a/..", "a/.", "./b", "a/b/c", "a", "-x/y", "x/-y", "a..b/c", "a/b..c",
                      "a/b c", "a/b;rm", "", None, "a/" + "b" * 200]:
            self.assertFalse(validation.is_repo_slug(value, 140), value)


class BranchNameTests(unittest.TestCase):
    def test_accepts_ordinary_branch_names(self):
        for value in ["main", "release/1.2", "feature_x-y"]:
            self.assertTrue(validation.is_branch_name(value, 200), value)

    def test_rejects_option_like_and_git_unsafe_names(self):
        for value in ["-main", "--delete", "a..b", "a//b", "a/", "a.lock", "a@{1}", "a b", "/a",
                      "a/.b", ".a", "a.", "", None, "x" * 201]:
            self.assertFalse(validation.is_branch_name(value, 200), value)


class MachineNameTests(unittest.TestCase):
    def test_accepts_short_lowercase_names(self):
        for value in ["buildbox", "desk", "build-box_2"]:
            self.assertTrue(validation.is_machine_name(value, 64), value)

    def test_rejects_option_like_or_odd_names(self):
        for value in ["-buildbox", "Buildbox", "buildbox/x", "", None, "h" * 65, "buildbox "]:
            self.assertFalse(validation.is_machine_name(value, 64), value)


class PullRequestUrlTests(unittest.TestCase):
    def test_accepts_a_pull_request_inside_the_job_repo(self):
        self.assertTrue(validation.pr_url_belongs_to_repo(
            "https://github.com/octo/demo/pull/12", "octo/demo"))

    def test_repo_comparison_ignores_case_like_github_does(self):
        self.assertTrue(validation.pr_url_belongs_to_repo(
            "https://github.com/Octo/Demo/pull/12", "octo/demo"))

    def test_rejects_other_repos_hosts_and_shapes(self):
        repo = "octo/demo"
        for value in [
            "https://github.com/someone/else/pull/12",
            "https://github.com/octo/demo/pull/12/files",
            "https://github.com/octo/demo/pull/0",
            "https://github.com/octo/demo/pull/-1",
            "https://github.com/octo/demo/issues/12",
            "http://github.com/octo/demo/pull/12",
            "https://evil.example/octo/demo/pull/12",
            "https://github.com/octo/demo/pull/12?x=1",
            "--repo=x",
            "",
            None,
        ]:
            self.assertFalse(validation.pr_url_belongs_to_repo(value, repo), value)


class ShaAndSessionTests(unittest.TestCase):
    def test_head_sha_is_forty_lowercase_hex(self):
        self.assertTrue(validation.is_head_sha("a" * 40))
        for value in ["A" * 40, "a" * 39, "a" * 41, "-" + "a" * 39, None]:
            self.assertFalse(validation.is_head_sha(value), value)

    def test_session_id_is_a_lowercase_uuid(self):
        self.assertTrue(validation.is_session_id("123e4567-e89b-12d3-a456-426614174000"))
        for value in ["123E4567-E89B-12D3-A456-426614174000", "123e4567e89b12d3a456426614174000",
                      "../x", "", None]:
            self.assertFalse(validation.is_session_id(value), value)


class IntegerTextTests(unittest.TestCase):
    def test_parses_plain_non_negative_integers_only(self):
        self.assertEqual(validation.parse_non_negative_int("0"), 0)
        self.assertEqual(validation.parse_non_negative_int("12"), 12)
        for value in ["-1", "1.5", "../1", "", " 1", "1e3", None, "9" * 20]:
            self.assertIsNone(validation.parse_non_negative_int(value), value)


class WorkerEventKindTests(unittest.TestCase):
    def test_allows_session_worker_and_tool_denied(self):
        for value in ["session.Stop", "session.SessionStart", "worker.pushed", "tool.denied"]:
            self.assertTrue(validation.is_worker_event_kind(value, 80), value)

    def test_refuses_service_written_kinds(self):
        for value in ["job.approved", "job.merged", "run.pr_opened", "access.refused", "transcript.stored",
                      "tool.allowed", "session.", "worker", "Session.Stop", "worker.a b"]:
            self.assertFalse(validation.is_worker_event_kind(value, 80), value)


class SingleLineTextTests(unittest.TestCase):
    def test_single_line_text_refuses_control_characters(self):
        self.assertTrue(validation.is_single_line_text("A title", 1, 200))
        self.assertFalse(validation.is_single_line_text("two\nlines", 1, 200))
        self.assertFalse(validation.is_single_line_text("", 1, 200))
        self.assertFalse(validation.is_single_line_text("x" * 201, 1, 200))


if __name__ == "__main__":
    unittest.main()
