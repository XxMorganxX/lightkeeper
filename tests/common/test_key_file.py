import os
import shutil
import stat
import tempfile
import unittest

from lightkeeper.common import key_file

KEY = "lk_" + "ab" * 32


class KeyFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="lkw.", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.folder)
        self.path = os.path.join(self.folder, "keys", "page.env")

    def write(self, text, mode=0o600):
        path = os.path.join(self.folder, "k.env")
        with open(path, "w") as handle:
            handle.write(text)
        os.chmod(path, mode)
        return path

    def test_a_key_that_was_written_is_read_back_from_a_private_file(self):
        key_file.write_key(self.path, KEY)
        self.assertEqual(key_file.read_key(self.path), KEY)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.path)).st_mode), 0o700)

    def test_a_new_key_has_the_shape_and_is_never_the_same(self):
        first, second = key_file.new_key(), key_file.new_key()
        self.assertTrue(key_file.is_key(first))
        self.assertNotEqual(first, second)

    def test_comments_quotes_and_export_are_read(self):
        self.assertEqual(key_file.read_key(self.write("# mine\nexport LIGHTKEEPER_KEY='%s'\n" % KEY)), KEY)

    def test_a_bad_file_is_named_and_what_it_holds_is_not(self):
        for text, mode in (("LIGHTKEEPER_KEY=%s\n" % KEY, 0o640), ("LIGHTKEEPER_KEY=secret-thing\n", 0o600),
                           ("OTHER=%s\n" % KEY, 0o600), ("", 0o600)):
            path = self.write(text, mode)
            with self.subTest(text=text, mode=mode), self.assertRaises(key_file.BadKeyFile) as raised:
                key_file.read_key(path)
            self.assertIn(path, str(raised.exception))
            self.assertNotIn("secret-thing", str(raised.exception))
            self.assertNotIn(KEY, str(raised.exception))

    def test_a_missing_file_is_named(self):
        with self.assertRaises(key_file.BadKeyFile) as raised:
            key_file.read_key(self.path)
        self.assertIn(self.path, str(raised.exception))

    def test_anything_like_a_key_is_hidden(self):
        self.assertEqual(key_file.hide_keys("a %s b" % KEY), "a [redacted] b")


if __name__ == "__main__":
    unittest.main()
