"""The example settings folder is one that Lightkeeper would run with."""

import json
import os
import shutil
import unittest

from lightkeeper import settings
from lightkeeper.settings import schema
from tests.settings.support import ROOT, FolderTestCase
from tests.settings.test_schema import shipped_configs

EXAMPLE = os.path.join(ROOT, "examples", "settings")


class TheExampleFolder(FolderTestCase):
    def setUp(self):
        super().setUp()
        shutil.copytree(EXAMPLE, self.folder)
        os.rename(os.path.join(self.folder, "settings.example.json"), os.path.join(self.folder, "settings.json"))
        self.settings = settings.load(environ=self.environ)

    def test_it_is_read_with_its_text_files_and_fits_every_part(self):
        self.assertIn("never lose an order", self.settings.get("owner.direction"))
        self.assertIn("Write the test first", self.settings.get("prompts.coding.append"))
        self.assertEqual(self.settings.machine("buildbox")["ssh"], "buildbox")
        for part, shipped in shipped_configs().items():
            with self.subTest(part):
                self.assertTrue(settings.apply(part, shipped, self.settings) != shipped, "nothing in it is for this part")

    def test_the_part_for_a_joined_machine_would_be_taken_there(self):
        there = settings.from_host(json.loads(json.dumps(settings.for_worker(self.settings))))
        self.assertIn("isolation.block_commands", there.names())
        self.assertFalse([name for name in there.names() if name.startswith("machines.")])

    def test_it_shows_every_section_and_names_every_text_file_it_has(self):
        with open(os.path.join(EXAMPLE, "settings.example.json"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual({name for name in json.loads(text) if name not in ("//", "version")}, set(schema.SCHEMA["sections"]))
        for name in os.listdir(os.path.join(EXAMPLE, "prompts")):
            self.assertIn('{"file": "prompts/%s"}' % name, text)


if __name__ == "__main__":
    unittest.main()
