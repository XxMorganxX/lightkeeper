"""The command with the real service, page and worker: one machine alone, and one that joins it.

Everything is in a temporary home folder, claude and ssh are pretend ones, and no session is run."""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from lightkeeper.common.version import ROOT
from lightkeeper.common.unix_http import ServiceUnreachable
from lightkeeper.control import keys, service_tool
from lightkeeper.control.words import load_config
from tests.control.support import NODE, Installation, free_ports, read, wait_until, write

HAS_KEYS = subprocess.run([sys.executable, "-m", "queue_service", "keys", "--help"], cwd=ROOT, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0


@unittest.skipUnless(NODE, "the page needs node")
@unittest.skipUnless(HAS_KEYS, "the service in this tree has no keys command yet")
class RealParts(Installation):
    def setUp(self):
        super().setUp()
        self.tree = ROOT
        for name in ("restart_first_seconds", "restart_most_seconds", "stop_seconds", "hurried_stop_seconds",
                     "restart_wait_seconds"):
            self.config[name] = load_config()[name]
        self.account = os.path.join(self.root, "account")
        os.mkdir(self.account)
        patch = mock.patch.dict(os.environ, {"HOME": self.account})
        patch.start()
        self.addCleanup(patch.stop)
        for home in (self.home, self.their_home):
            service, page = free_ports(2)
            write(os.path.join(home.settings, "settings.json"),
                  json.dumps({"service": {"port": service}, "page": {"port": page}}))

    def logs(self, home):
        return lambda: "\n".join("== %s\n%s" % (name, read(os.path.join(home.logs, name))[-3000:])
                                 for name in sorted(os.listdir(home.logs)))

    def start(self, home, log):
        process = self.up(home=home, log=log)
        wait_until(lambda: "Running." in self.up_said(log) or process.poll() is not None, 60, lambda: self.up_said(log))
        self.assertIsNone(process.poll(), self.up_said(log))
        return process

    def change_settings(self, home, **sections):
        file = os.path.join(home.settings, "settings.json")
        write(file, json.dumps(dict(json.loads(read(file)), **sections)))

    def follows(self, home, machine, log):
        """The service starts again with the settings that were just changed, and that machine's worker after it."""
        you = service_tool.connection(home.service_socket, keys.read(home, keys.PAGE.file), 5)

        def done():
            try:
                told = [event for event in you.json("GET", "/v1/events?limit=1000")["events"]
                        if event["kind"] == "worker.settings_applied" and event["machine"] == machine]
                current = {one["machine"]: one["settings_current"] for one in you.json("GET", "/v1/workers")["workers"]}
            except ServiceUnreachable:
                return False
            return told and current[machine]
        wait_until(done, 90, lambda: self.up_said(log) + self.logs(home)())

    def test_one_machine_from_nothing_to_a_job_that_waits_for_you(self):
        self.init()
        process = self.start(self.home, "up.log")
        wait_until(lambda: "desk: online" in self.command("status")[1], 60, self.logs(self.home))
        code, out, err = self.command("job", "add", "--repo", "octo/demo", "--title", "Average", "--prompt", "Fix it.")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("no agent works on it until you release it", out)
        self.assertIn("held", self.command("job", "list")[1])
        self.assertIn("http://127.0.0.1:", self.command("open", "--no-browser")[1])
        self.change_settings(self.home, models={"coding": "opus"}, isolation={"block_commands": ["terraform"]})
        self.follows(self.home, "desk", "up.log")
        code, out, err = self.command("restart")
        self.assertEqual((code, out), (0, "Restarted. To see that each machine takes work: lightkeeper status\n"), err + self.logs(self.home)())
        self.assertIn("Average", self.command("job", "list")[1])
        self.assertEqual(self.command("down")[0], 0)
        self.assertEqual(process.wait(20), 0)
        # Nothing was written beside Lightkeeper's own folder.
        self.assertEqual([name for name in os.listdir(self.account) if name != "Library"], [])

    def test_a_machine_that_joins_works_for_the_host_until_it_is_removed(self):
        their_code = os.path.join(self.there, "home", "src")
        self.assertEqual(self.command("init", their_code, "--name", "buildbox", home=self.their_home)[0], 0)
        self.start(self.their_home, "host.log")
        code, out, err = self.command("join", "buildbox", "--dir", self.code_dir, "--name", "desk")
        self.assertEqual((code, err), (0, ""), out)
        self.start(self.home, "joined.log")
        wait_until(lambda: "desk: online" in self.command("status")[1], 60, lambda: self.up_said("joined.log"))
        self.assertIn("http://127.0.0.1:", wait_until(lambda: self.command("open", "--no-browser")[1], 30))
        self.change_settings(self.their_home, isolation={"deny_read": ["~/finance"]})
        self.follows(self.their_home, "desk", "joined.log")
        code, _, err = self.command("machine", "remove", "desk", home=self.their_home)
        self.assertEqual(code, 0, err)
        wait_until(lambda: "no longer works" in self.up_said("joined.log"), 60, lambda: self.up_said("joined.log"))
        self.assertNotIn("desk-worker-2", self.command_lines("keys", "list"))

    def command_lines(self, *arguments):
        done = subprocess.run([sys.executable, "-m", "queue_service", *arguments, "--home", self.their_home.root],
                              cwd=ROOT, stdout=subprocess.PIPE, text=True)
        return done.stdout


if __name__ == "__main__":
    unittest.main()
