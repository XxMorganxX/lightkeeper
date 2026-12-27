"""Finding the settings folder and reading it, when all is well and when it is not."""

import os
import unittest
from unittest import mock

from lightkeeper import settings
from lightkeeper.common.paths import Home
from tests.settings.support import KEY, FolderTestCase


class FindingTheFolder(FolderTestCase):
    def test_it_is_the_one_given_else_the_variable_else_the_remembered_one_else_the_usual_one(self):
        self.assertEqual(settings.find_folder(environ=self.environ), self.folder)
        settings.remember_folder(Home(self.home), self.root + "/remembered")
        self.assertEqual(settings.find_folder(environ=self.environ), self.root + "/remembered")
        named = dict(self.environ, LIGHTKEEPER_SETTINGS=self.root + "/named")
        self.assertEqual(settings.find_folder(environ=named), self.root + "/named")
        self.assertEqual(settings.find_folder(self.root + "/given", named), self.root + "/given")
        settings.remember_folder(Home(self.home), None)
        self.assertEqual(settings.find_folder(environ=self.environ), self.folder)

    def test_a_folder_that_depends_on_where_a_program_starts_is_refused(self):
        self.assertEqual(self.problems(settings.find_folder, environ=dict(self.environ, LIGHTKEEPER_SETTINGS="mine")),
                         ["LIGHTKEEPER_SETTINGS must be a whole path, such as ~/my-settings."])
        with self.assertRaises(ValueError):
            settings.remember_folder(Home(self.home), "mine")
        self.write("home/state/settings-folder", "")
        self.assertIn("state/settings-folder must be a whole path", self.problems(settings.find_folder, environ=self.environ)[0])

    def test_no_file_in_the_usual_folder_is_the_normal_first_run(self):
        self.assertEqual(settings.load(environ=self.environ).values, {})
        os.makedirs(self.folder)
        self.assertEqual(settings.load(environ=self.environ).values, {})

    def test_a_named_folder_that_is_not_there_or_empty_stops_everything(self):
        settings.remember_folder(Home(self.home), self.root + "/mine")
        self.assertRegex(self.problems(settings.load, environ=self.environ)[0], r"mine is not there\. .*state/settings-folder names it")
        os.mkdir(self.root + "/mine")
        self.assertRegex(self.problems(settings.load, environ=self.environ)[0], r"There is no settings\.json in .*/mine")


class ReadingTheFile(FolderTestCase):
    def load(self):
        return settings.load(environ=self.environ)

    def refused(self, pattern):
        problems = self.problems(self.load)
        self.assertRegex(problems[0], pattern)
        return problems

    def test_what_was_set_is_read_and_the_rest_has_its_default(self):
        self.write_settings({"service": {"port": None}, "machines": {"buildbox": {"folders": ["~/code"]}}})
        found = self.load()
        self.assertEqual((found.get("service.port"), found.get("page.port"), found.folder), (None, 8748, self.folder))
        self.assertEqual(found.names(), ["service.port", "machines.buildbox.folders"])
        machine = found.machine("buildbox")
        self.assertEqual((machine["folders"], machine["sessions_at_once"], machine["ssh"]), (["~/code"], 2, None))
        self.assertEqual(found.machine("desk")["folders"], [])
        with self.assertRaises(KeyError):
            found.get("service.host")

    def test_a_default_that_was_handed_out_can_be_changed_without_harm(self):
        settings.Settings().machine("desk")["folders"].append("/x")
        settings.Settings().get("triage.rules").append("x")
        self.assertEqual((settings.Settings().machine("desk")["folders"], settings.Settings().get("triage.rules")), ([], []))

    def test_the_digest_follows_what_is_set_and_not_how_it_is_written(self):
        self.write_settings('{"limits": {"turn_minutes": 90, "disk_free_gb": 5}}')
        first = self.load().digest
        self.write_settings('{"//": "note", "limits": {"disk_free_gb": 5,\n "turn_minutes": 90}, "version": 1}')
        self.assertEqual(self.load().digest, first)
        self.write_settings('{"limits": {"disk_free_gb": 5, "turn_minutes": 91}}')
        self.assertNotEqual(self.load().digest, first)

    def test_a_mistake_in_the_json_is_shown_with_its_line_and_without_its_text(self):
        self.write_settings('{\n  "models": {"coding": "%s"\n  "limits": {}\n}' % KEY)
        self.assertEqual(self.problems(self.load), [
            "settings.json line 3: a comma, a quote or a bracket is missing here or just before, or there is one too many."])
        for text in ("", "{", '{"limits": NaN}', "[" * 100000):
            with self.subTest(text[:20]):
                self.write_settings(text)
                self.refused("a comma, a quote or a bracket is missing")

    def test_a_name_that_is_twice_is_refused_beside_everything_else(self):
        self.write_settings('{"isolation": {"deny_read": ["~/finance"]}, "//": 1, "//": 2, "isolation": {}, "modles": {}}')
        self.assertEqual(self.problems(self.load), [
            'settings.json has "isolation" twice in one place. Keep one.',
            "settings.json: modles is not a setting. Did you mean models?"])
        self.write_settings('{"films": {"on": true, "on": false}}')
        self.assertEqual(len(self.problems(self.load)), 1)

    def test_others_may_not_be_able_to_change_the_file_or_what_it_names(self):
        path = self.write_settings({"owner": {"about": {"file": "prompts/about.md"}}})
        about = self.write("home/settings/prompts/about.md", "Short.")
        self.assertEqual(self.load().get("owner.about"), "Short.")
        for target in (self.folder, path, about, os.path.dirname(about)):
            with self.subTest(target):
                mode = os.stat(target).st_mode & 0o777
                os.chmod(target, mode | 0o002)
                self.refused("^Others can change %s.*chmod o-w" % target)
                os.chmod(target, mode | 0o020)
                self.load()  # a group of one's own is usual on Linux
                os.chmod(target, mode)

    def test_a_file_of_another_account_is_refused(self):
        self.write_settings({})
        with mock.patch.object(os, "geteuid", return_value=os.geteuid() + 1):
            self.refused("belongs to another account")

    def test_links_out_pipes_and_folders_are_refused(self):
        path = self.write_settings({"owner": {"about": {"file": "about.md"}}})
        about = os.path.join(self.folder, "about.md")
        os.symlink(self.write("outside.md", "secret of someone"), about)
        self.assertNotIn("secret", self.refused("a link out of your settings folder")[0])
        os.unlink(about)
        os.mkfifo(about)
        self.refused("which is not a file")
        os.unlink(about)
        os.mkdir(about)
        self.refused("which is not a file")
        os.unlink(path)
        os.symlink(self.write("outside.json", "{}"), path)
        self.refused(r"settings\.json is a link out of")

    def test_a_link_to_the_whole_folder_is_fine(self):
        self.write_settings({"limits": {"turn_minutes": 90}}, "real")
        os.makedirs(self.home)
        os.symlink(self.root + "/real", self.folder)
        found = self.load()
        self.assertEqual((found.get("limits.turn_minutes"), found.folder), (90, self.root + "/real"))

    def test_files_that_are_too_large_or_no_text_are_refused(self):
        self.write_settings({"owner": {"about": {"file": "about.md"}}})
        self.write("home/settings/about.md", "a" * 65537)
        self.refused("larger than 64 KB")
        self.write("home/settings/about.md", b"\xff\xfe")
        self.refused("not plain UTF-8")
        self.write_settings(b"\xff")
        self.refused(r"settings\.json is not plain UTF-8")
        self.write_settings('{"//": "%s"}' % ("a" * 262144))
        self.refused(r"settings\.json is larger than 256 KB")

    def test_code_folders_are_looked_at_again_with_links_followed(self):
        os.makedirs(self.home + "/work")
        os.symlink(self.home + "/work", self.root + "/code")
        self.write_settings({"machines": {"buildbox": {"folders": [self.root + "/code", self.root + "/other"]}}})
        problems = settings.folder_problems(self.load(), "buildbox", self.home)
        self.assertEqual(len(problems), 1)
        self.assertIn("machines.buildbox.folders, item 1 holds Lightkeeper's own folder", problems[0])


if __name__ == "__main__":
    unittest.main()
