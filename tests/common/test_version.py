import io
import os
import shutil
import tarfile
import tempfile
import unittest

from lightkeeper.common import version
from lightkeeper.control.remote import send_code


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="lkw.", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.root)
        for path, text in {"VERSION": "1.2.3\n", "lightkeeper/a.py": "a", "queue_service/b.py": "b", "worker/c.py": "c",
                           "worker/prompts/work.md": "d", "ui/server.js": "e", "README.md": "f", "tests/t.py": "g"}.items():
            self.write(path, text)

    def write(self, path, text):
        path = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_the_version_is_the_one_in_the_file(self):
        self.assertEqual(version.version(self.root), "1.2.3")
        self.assertRegex(version.version(), r"^\d+\.\d+\.\d+$")
        self.write("VERSION", "soon")
        with self.assertRaises(ValueError):
            version.version(self.root)

    def test_only_what_runs_is_shipped_in_a_fixed_order(self):
        for path in ("ui/tests/x.js", "ui/node_modules/y/z.js", "ui/electron/main.js", "ui/README.md", "worker/__pycache__/c.pyc"):
            self.write(path, "left out")
        self.assertEqual([relative for relative, _ in version.tree_files(self.root)],
                         ["VERSION", "lightkeeper/a.py", "queue_service/b.py", "worker/c.py", "worker/prompts/work.md",
                          "ui/server.js"])

    def test_the_hash_changes_with_content_names_and_version_only(self):
        first = version.tree_hash(self.root)
        self.write("tests/t.py", "changed")
        self.write("ui/tests/x.js", "new")
        self.assertEqual(version.tree_hash(self.root), first)
        self.write("worker/c.py", "changed")
        second = version.tree_hash(self.root)
        self.assertNotEqual(second, first)
        os.rename(os.path.join(self.root, "worker/c.py"), os.path.join(self.root, "worker/d.py"))
        self.assertNotIn(version.tree_hash(self.root), (first, second))

    def test_private_of_a_private_copy_is_neither_shipped_nor_counted(self):
        first, shipped = version.tree_hash(self.root), list(version.tree_files(self.root))
        for path in ("private/settings.json", "private/connectors/ui/a.py", "private/checks/private-words.txt"):
            self.write(path, "one person's")
        self.assertEqual((version.tree_hash(self.root), list(version.tree_files(self.root))), (first, shipped))
        sent = tarfile.open(fileobj=io.BytesIO(send_code.packed(self.root))).getnames()
        self.assertEqual([name for name in sent if name.startswith("private")], [])
        self.assertEqual(len(sent), len(shipped))

    def test_a_copy_that_lacks_a_part_or_holds_a_link_has_no_hash(self):
        os.symlink("c.py", os.path.join(self.root, "worker", "link.py"))
        with self.assertRaisesRegex(ValueError, "link"):
            version.tree_hash(self.root)
        os.unlink(os.path.join(self.root, "worker", "link.py"))
        shutil.rmtree(os.path.join(self.root, "queue_service"))
        with self.assertRaisesRegex(ValueError, "queue_service"):
            version.tree_hash(self.root)

    def test_this_checkout_can_be_shipped(self):
        names = [relative for relative, _ in version.tree_files()]
        self.assertTrue({"lightkeeper/settings/load.js", "lightkeeper/package.json"} <= set(names))
        self.assertEqual([name for name in names if "/tests/" in name or "node_modules" in name], [])


if __name__ == "__main__":
    unittest.main()
