"""The pretend worker is started detached, so it must not outlive the test whose folder it was started in."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from tests.control.support import HERE, ROOT


class FakeWorkerTests(unittest.TestCase):
    def test_it_ends_by_itself_once_its_folder_is_gone(self):
        home = os.path.realpath(tempfile.mkdtemp(prefix="lk-fake-worker-"))
        self.addCleanup(shutil.rmtree, home, True)
        os.makedirs(os.path.join(home, "state", "worker"))
        with open(os.path.join(home, "state", "worker", "machine.json"), "w") as handle:
            handle.write("{}")
        worker = subprocess.Popen([sys.executable, os.path.join(HERE, "fakes", "worker.py"), "run", "--home", home],
                                  env=dict(os.environ, LIGHTKEEPER_HOME=home, PYTHONPATH=ROOT),
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.addCleanup(worker.stdout.close)
        self.addCleanup(worker.wait)
        self.addCleanup(worker.kill)
        self.assertEqual(worker.stdout.readline().strip(), b"worker: running")
        shutil.rmtree(home)
        deadline = time.time() + 10
        while worker.poll() is None and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(worker.poll(), 0)


if __name__ == "__main__":
    unittest.main()
