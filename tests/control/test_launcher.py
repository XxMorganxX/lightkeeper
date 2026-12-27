"""`bin/lightkeeper` is run from anywhere, also from inside a repo somebody else wrote."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Launcher(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(shutil.rmtree, self.folder)

    def run_launcher(self, *arguments, path=os.path.join(ROOT, "bin", "lightkeeper")):
        environment = dict(os.environ, LIGHTKEEPER_HOME=os.path.join(self.folder, "h"),
                           LIGHTKEEPER_PYTHON=sys.executable)
        return subprocess.run([path, *arguments], cwd=self.folder,
                              env=environment, capture_output=True, text=True, timeout=30)

    def test_shows_its_commands(self):
        shown = self.run_launcher("--help")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("autostart", shown.stdout)

    def test_a_link_to_it_works_from_any_folder(self):
        tools = os.path.join(self.folder, "my tools")
        os.mkdir(tools)
        os.symlink(ROOT, os.path.join(self.folder, "checkout"))
        links = {"full": os.path.join(ROOT, "bin", "lightkeeper"), "relative": "../checkout/bin/lightkeeper",
                 "link to a link": "relative"}
        for name, target in links.items():
            with self.subTest(link=name):
                os.symlink(target, os.path.join(tools, name))
                shown = self.run_launcher("--version", path=os.path.join(tools, name))
                self.assertEqual(shown.returncode, 0, shown.stderr)

    def test_a_linked_folder_on_the_way_to_it_works(self):
        dotfiles = os.path.join(self.folder, "deep", "er", "bin")
        os.makedirs(dotfiles)
        os.symlink(os.path.relpath(os.path.join(ROOT, "bin", "lightkeeper"), os.path.realpath(dotfiles)),
                   os.path.join(dotfiles, "lightkeeper"))
        os.symlink(dotfiles, os.path.join(self.folder, "bin"))
        os.symlink(os.path.join(ROOT, "bin"), os.path.join(self.folder, "checkout-bin"))
        for name in ("bin", "checkout-bin"):
            with self.subTest(folder=name):
                shown = self.run_launcher("--version", path=os.path.join(self.folder, name, "lightkeeper"))
                self.assertEqual(shown.returncode, 0, shown.stderr)

    def test_code_in_the_current_folder_is_never_run(self):
        os.mkdir(os.path.join(self.folder, "lightkeeper"))
        for name in ("json.py", "argparse.py", os.path.join("lightkeeper", "__init__.py")):
            with open(os.path.join(self.folder, name), "w") as handle:
                handle.write("open(%r, 'w').close()\n" % os.path.join(self.folder, "planted-code-ran"))
        shown = self.run_launcher("--help")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "planted-code-ran")))


if __name__ == "__main__":
    unittest.main()
