import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from lightkeeper.common import private_files


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


class PrivateFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="lkw.", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.folder)

    def path(self, name):
        return os.path.join(self.folder, name)

    def test_a_folder_is_made_private_or_made_private_again(self):
        path = private_files.make_private_dir(self.path("a/b"))
        self.assertEqual(mode(path), 0o700)
        os.chmod(path, 0o755)
        private_files.make_private_dir(path)
        self.assertEqual(mode(path), 0o700)

    def test_a_link_in_place_of_the_folder_is_refused(self):
        os.mkdir(self.path("real"))
        os.symlink("real", self.path("link"))
        with self.assertRaises(private_files.NotPrivate):
            private_files.make_private_dir(self.path("link"))

    def test_a_file_is_replaced_whole_and_only_its_owner_can_read_it(self):
        private_files.write_private(self.path("x"), "one")
        os.chmod(self.path("x"), 0o644)
        private_files.write_private_json(self.path("x"), {"b": 1, "a": "é"})
        self.assertEqual(mode(self.path("x")), 0o600)
        self.assertEqual(private_files.read_json(self.path("x")), {"a": "é", "b": 1})
        self.assertEqual(os.listdir(self.folder), ["x"])

    def test_a_write_that_fails_leaves_the_old_file_and_nothing_else(self):
        private_files.write_private(self.path("x"), "one")
        with mock.patch.object(os, "fsync", side_effect=OSError("the disk is full")), self.assertRaises(OSError):
            private_files.write_private(self.path("x"), "two")
        with open(self.path("x"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "one")
        self.assertEqual(os.listdir(self.folder), ["x"])

    def test_a_secret_others_can_read_is_refused_without_showing_it(self):
        private_files.write_private(self.path("x"), "a-secret\n")
        self.assertEqual(private_files.read_secret(self.path("x")), "a-secret")
        os.chmod(self.path("x"), 0o640)
        with self.assertRaises(private_files.NotPrivate) as raised:
            private_files.read_secret(self.path("x"))
        self.assertIn("chmod 600", str(raised.exception))
        self.assertNotIn("a-secret", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
