"""The cases that Python and JavaScript share (`ui/tests/settings_load.test.js` runs them too)."""

import json
import unittest

from lightkeeper import settings
from tests.settings.support import FolderTestCase, cases


class SharedCases(FolderTestCase):
    maxDiff = None

    def test_every_file_is_read_or_refused_as_the_case_says(self):
        for number, case in enumerate(cases("checks")):
            with self.subTest(case["name"]):
                folder = "case%d" % number
                self.write_settings(json.dumps(case["settings"]), folder)
                for name, text in case.get("files", {}).items():
                    self.write(folder + "/" + name, text)
                load = lambda: settings.load(self.root + "/" + folder, self.environ)  # noqa: E731
                if "problems" in case:
                    self.assertEqual(self.problems(load), case["problems"])
                else:
                    self.assertEqual(load().values, case["values"])

    def test_every_config_becomes_what_the_case_says(self):
        for case in cases("applies"):
            with self.subTest(case["name"]):
                given = settings.Settings(settings.check(case["settings"]))
                before = json.dumps(case["shipped"])
                if "problems" in case:
                    self.assertEqual(self.problems(settings.apply, case["part"], case["shipped"], given), case["problems"])
                else:
                    self.assertEqual(settings.apply(case["part"], case["shipped"], given), case["result"])
                self.assertEqual(json.dumps(case["shipped"]), before)


if __name__ == "__main__":
    unittest.main()
