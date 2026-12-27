import json
import re
import unittest

from lightkeeper import settings
from lightkeeper.settings import schema
from tools import settings_doc


class TheDocument(unittest.TestCase):
    def setUp(self):
        self.text = settings_doc.DOCUMENT.read_text(encoding="utf-8")

    def test_it_is_current(self):
        self.assertEqual(self.text, settings_doc.document(), "run: python3 tools/settings_doc.py")

    def test_every_setting_is_in_it(self):
        for key in schema.KEYS:
            self.assertIn("| `%s` |" % settings_doc.shown_name(key), self.text)

    def test_every_example_in_it_is_a_file_that_would_be_read(self):
        examples = [json.loads(text) for text in re.findall(r"```json\n(.*?)\n```", self.text, re.S)]
        self.assertEqual(examples[-1], settings_doc.whole_file("example"))
        for example in examples:
            settings.check(example, lambda name, path: ("Reliable first.", None))


if __name__ == "__main__":
    unittest.main()
