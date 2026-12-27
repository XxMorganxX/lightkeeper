import unittest

from lightkeeper.common.paths import Home
from lightkeeper.control import checks, worker_tool
from lightkeeper.control.words import load_config
from lightkeeper.settings import Settings, SettingsError, check


def facts(**changes):
    whole = {
        "platform": "darwin", "python": "/usr/bin/python3", "python_version": "3.9", "is_root": False,
        "lightkeeper_dir": "/h/.lightkeeper", "socket_path_fits": True, "free_bytes": 5e10,
        "tools": {name: "/bin/" + name for name in ("git", "claude", "gh", "node", "codex", "ffmpeg", "bwrap", "socat")},
        "path": ["/bin"], "programs_missing": [], "node_version": "22.1.0",
        "folders": [{"path": "/h/src", "exists": True, "readable": True, "overlaps": False}],
        "git_works": True, "git_version": "2.39.5", "agents_kept_apart": True, "git_has_your_name": True, "claude_version": "99.0.0", "claude_signed_in": True, "gh_signed_in": True,
        "sandbox_starts": True, "worker_running": False, "taken": None}
    whole.update(changes)
    return whole


def without(tool):
    return dict(facts()["tools"], **{tool: None})


def folder(**changes):
    return dict(facts()["folders"][0], **changes)


class WhatAMachineLacks(unittest.TestCase):
    def found(self, over_ssh=False, **changes):
        return checks.findings(facts(**changes), load_config(), over_ssh)

    def one(self, over_ssh=False, **changes):
        finding, = self.found(over_ssh, **changes)
        return finding

    def test_a_machine_that_has_everything_has_no_findings(self):
        self.assertEqual(self.found(), [])
        self.assertEqual(self.found(platform="linux"), [])

    def test_what_nothing_can_run_without_stops_it(self):
        for changes in ({"is_root": True}, {"git_works": False}, {"git_version": "2.37.9"}, {"tools": without("claude")}, {"claude_version": None},
                        {"socket_path_fits": False}, {"platform": "freebsd14"},
                        {"folders": [folder(exists=False)]}, {"folders": [folder(readable=False)]},
                        {"folders": [folder(overlaps=True)]}, {"programs_missing": ["gh"]}):
            with self.subTest(changes=changes):
                self.assertEqual(self.one(**changes).weight, checks.STOPS)

    def test_a_folder_that_claude_code_leaves_open_is_said_before_the_worker_refuses_it(self):
        finding = self.one(agents_kept_apart=False)
        self.assertEqual(finding.weight, checks.LACKS)  # the page and the queue still work there
        self.assertIn("inside your home folder", finding.text)

    def test_a_git_without_a_name_is_said_before_a_job_fails_of_it(self):
        self.assertEqual(self.one(git_has_your_name=False).weight, checks.NOTE)
        self.assertEqual([one.weight for one in self.found(git_works=False, git_has_your_name=False)], [checks.STOPS])

    def test_what_the_sandbox_needs_is_asked_of_linux_only(self):
        for changes, word in (({"tools": without("bwrap")}, "bubblewrap"), ({"tools": without("socat")}, "socat"),
                              ({"sandbox_starts": False}, "namespaces")):
            with self.subTest(word=word):
                finding = self.one(platform="linux", **changes)
                self.assertEqual(finding.weight, checks.LACKS)
                self.assertIn(word, finding.text)
                self.assertEqual(self.found(**changes), [])

    def test_a_mac_over_ssh_that_looks_signed_out_is_told_about_the_keychain(self):
        self.assertIn("keychain", self.one(over_ssh=True, claude_signed_in=False).text)
        self.assertNotIn("keychain", self.one(over_ssh=False, claude_signed_in=False).text)
        self.assertNotIn("keychain", self.one(over_ssh=True, platform="linux", claude_signed_in=False).text)

    def test_a_claude_that_is_too_old_is_a_lack_even_when_it_is_signed_out_too(self):
        finding = self.one(claude_version="2.0.5")
        self.assertEqual(finding.weight, checks.LACKS)
        self.assertIn("2.0.5", finding.text)
        self.assertIn(load_config()["claude_version_min"], finding.text)
        self.assertEqual(len(self.found(claude_version="2.0.5", claude_signed_in=False)), 2)
        self.assertEqual(self.found(claude_version=load_config()["claude_version_min"]), [])
        # Numbers are compared as numbers, and a version nobody can read is left to the worker.
        self.assertEqual(self.found(claude_version="2.10.0"), [])
        self.assertEqual(self.found(claude_version="nightly"), [])

    def test_a_folder_that_cannot_be_closed_to_agents_stops_it(self):
        for changes in ({"folders": [folder(path="/h/Code (work)")]}, {"lightkeeper_dir": "/h/[lk]"}):
            with self.subTest(changes=changes):
                finding = self.one(**changes)
                self.assertEqual(finding.weight, checks.STOPS)
                self.assertIn("* ? [ ] { } ( ) !", finding.text)

    def test_what_is_refused_here_is_what_the_settings_refuse(self):
        """Every character of a path that the settings would take, and none that they refuse."""
        for number in range(32, 127):
            path = "/h/a%sb" % chr(number)
            taken = True
            try:
                check({"machines": {"desk": {"folders": [path]}}})
            except SettingsError:
                taken = False
            self.assertEqual(taken, not checks.cannot_be_closed(path, load_config()), path)

    def test_one_missing_folder_of_several_does_not_stop_the_others(self):
        finding = self.one(folders=[folder(), folder(path="/h/gone", exists=False)])
        self.assertEqual(finding.weight, checks.LACKS)
        self.assertIn("/h/gone", finding.text)

    def test_the_page_needs_node_and_an_added_machine_does_not(self):
        for version in (None, "16.20.0", "18.1.9"):
            finding = self.one(node_version=version)
            self.assertEqual(finding.weight, checks.LACKS)
            self.assertIn("Node", finding.text)
            self.assertEqual(checks.findings(facts(node_version=version), load_config(), True, page=False), [])

    def test_a_folder_there_that_is_somebody_elses_stops_it(self):
        for taken in ("lightkeeper_dir_of_another", "lightkeeper_dir_is_an_installation"):
            finding = self.one(taken=taken)
            self.assertEqual(finding.weight, checks.STOPS)
            self.assertIn("lightkeeper_dir", finding.text)

    def test_signed_out_says_that_a_key_in_the_environment_does_not_count(self):
        self.assertIn("ANTHROPIC_API_KEY", self.one(claude_signed_in=False).text)

    def test_no_gh_is_only_a_note(self):
        self.assertEqual(self.one(tools=without("gh")).weight, checks.NOTE)
        self.assertEqual(self.one(gh_signed_in=False).weight, checks.NOTE)

    def test_a_worker_is_given_gh_only_when_it_is_signed_in(self):
        # Offered while signed out, a pull request would fail after its branch had been pushed.
        for signed_in, given in ((True, "/bin/gh"), (False, None)):
            with self.subTest(signed_in=signed_in):
                machine = worker_tool.machine_file("desk", Home.elsewhere("/h/.lightkeeper"), "/s",
                                                   Settings().machine("desk"), facts(gh_signed_in=signed_in))
                self.assertEqual(machine["tools"]["gh"], given)

    def test_a_nearly_full_disk_is_a_lack(self):
        self.assertIn("0.5 GB", self.one(free_bytes=5e8).text)


if __name__ == "__main__":
    unittest.main()
