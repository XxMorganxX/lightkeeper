"""Starting at login. The entries are written into a temporary folder, and pretend programs stand in for
launchctl, systemctl and loginctl: no real one is ever asked."""

import os
import plistlib
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from lightkeeper.common.paths import DEFAULT_HOME, Home
from lightkeeper.control.autostart import Autostart
from lightkeeper.control.words import ControlError, load_config
from tests.control.support import Installation, executable, mode_of, read

LAUNCHER = ["/bin/sh", "/srv/code/light keeper/bin/lightkeeper"]


class Entry(Installation):
    def setUp(self):
        super().setUp()
        self.system = os.path.dirname(self.config["launchctl"])
        self.calls = os.path.join(self.system, "calls")

    def program(self, name, body="exit 0"):
        executable(self.config[name], '#!/bin/sh\necho "%s $*" >> "%s"\n%s\n' % (name, self.calls, body))

    def launchctl(self, body=""):
        """`print` finds the entry while it is loaded, as the real one does."""
        self.program("launchctl", 'loaded="%s/loaded"\ncase "$1" in\n%s\nbootstrap) touch "$loaded" ;;\nbootout) rm -f "$loaded" ;;\n'
                                  'print) [ -e "$loaded" ] ;;\nesac' % (self.system, body))

    def entry(self, platform, **passed):
        return Autostart(self.home, self.config, LAUNCHER, ["/opt/tools/bin", "/usr/bin"], passed, platform)

    def test_on_a_mac_it_is_an_agent_that_stays_down_when_you_stop_it(self):
        self.launchctl()
        entry = self.entry("darwin", LIGHTKEEPER_SETTINGS="/srv/settings")
        self.assertFalse(entry.is_on())
        self.assertEqual(len(entry.turn_on()), 1)
        self.assertTrue(entry.is_on())
        self.assertEqual(os.path.dirname(entry.file), self.config["launchd_folder"])
        self.assertEqual(mode_of(entry.file), 0o600)
        with open(entry.file, "rb") as handle:
            written = plistlib.load(handle)
        self.assertEqual(written["ProgramArguments"], LAUNCHER + ["up", "--no-browser"])
        self.assertEqual(written["KeepAlive"], {"SuccessfulExit": False})
        self.assertTrue(written["RunAtLoad"])
        self.assertGreater(written["ExitTimeOut"], 60)
        self.assertEqual(written["EnvironmentVariables"], {
            "PATH": "/opt/tools/bin:/usr/bin", "LIGHTKEEPER_HOME": self.home.root,
            "LIGHTKEEPER_PYTHON": sys.executable, "LIGHTKEEPER_SETTINGS": "/srv/settings"})
        entry.turn_on()  # again, with the old one put away first
        said = read(self.calls).splitlines()
        self.assertEqual([line.split()[1] for line in said if "print" not in line],
                         ["bootout", "bootstrap", "enable", "bootout", "bootstrap", "enable"])
        entry.turn_off()
        self.assertFalse(entry.is_on())
        self.assertEqual(os.listdir(self.config["launchd_folder"]), [])
        self.assertIn("does not start", entry.turn_off())

    @unittest.skipUnless(shutil.which("plutil"), "only a Mac has plutil")
    def test_macos_itself_finds_the_file_right(self):
        path = os.path.join(self.root, "a.plist")
        with open(path, "wb") as handle:
            handle.write(self.entry("darwin").text())
        subprocess.run(["plutil", "-lint", "-s", path], check=True)

    def test_a_mac_that_will_not_load_it_over_ssh_is_said(self):
        self.launchctl("bootstrap) exit 5 ;;")
        with self.assertRaisesRegex(ControlError, "own Terminal"):
            self.entry("darwin").turn_on()

    def test_on_linux_it_is_a_user_unit_whose_parts_are_stopped_in_order(self):
        self.program("systemctl", "echo degraded")
        self.program("loginctl", "echo Linger=no")
        entry = self.entry("linux")
        said = entry.turn_on()
        self.assertIn("enable-linger", said[-1])
        text = read(entry.file)
        for line in ('ExecStart="/bin/sh" "/srv/code/light keeper/bin/lightkeeper" "up" "--no-browser"', "KillMode=mixed",
                     "Restart=on-failure", 'Environment="LIGHTKEEPER_HOME=%s"' % self.home.root, "WantedBy=default.target"):
            self.assertIn(line, text.splitlines())
        self.assertIn("--user enable --now %s.service" % entry.name, read(self.calls))
        entry.turn_off()
        self.assertFalse(entry.is_on())
        self.assertIn("--user disable --now", read(self.calls))
        self.program("loginctl", "echo Linger=yes")
        self.assertEqual(len(entry.turn_on()), 1)

    def test_what_systemd_would_read_as_its_own_is_escaped(self):
        entry = Autostart(self.home, self.config, ["/a%b/$c/\"d\"\\e"], ["/x%y"], {}, "linux")
        self.assertIn(r'ExecStart="/a%%b/$$c/\"d\"\\e" "up"', entry.text().decode())
        self.assertIn('Environment="PATH=/x%%y"', entry.text().decode())

    def test_without_systemd_it_says_what_to_run_and_writes_nothing(self):
        with self.assertRaisesRegex(ControlError, "up --no-browser"):
            self.entry("linux").turn_on()
        self.assertFalse(os.path.exists(self.config["systemd_folder"]))

    def test_a_systemd_that_is_offline_is_none_at_all(self):
        self.program("systemctl", "echo offline; exit 1")
        with self.assertRaisesRegex(ControlError, "up --no-browser"):
            self.entry("linux").turn_on()
        self.assertFalse(self.entry("linux").is_on())

    def test_an_entry_that_systemd_does_not_take_does_not_count_as_on(self):
        self.program("systemctl", 'echo running; [ "$2" != enable ]')
        with self.assertRaisesRegex(ControlError, "nothing starts at login"):
            self.entry("linux").turn_on()
        self.assertFalse(self.entry("linux").is_on())

    def test_a_second_installation_has_an_entry_of_its_own(self):
        self.assertRegex(self.entry("darwin").name, r"\Alightkeeper\.up\.[0-9a-f]{8}\Z")
        usual = Autostart(Home(DEFAULT_HOME), self.config, LAUNCHER, [], {}, "darwin")
        self.assertEqual(usual.name, "lightkeeper.up")

    def test_the_command_turns_it_on_and_off_and_says_which(self):
        self.init()
        self.launchctl()
        self.program("systemctl", "echo running")
        self.program("loginctl", "echo Linger=yes")
        self.assertIn("does not start", self.command("autostart")[1])
        code, out, err = self.command("autostart", "on")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("starts at your login from now on", out)
        self.assertIn("The entry is " + self.system, self.command("autostart")[1])
        self.assertIn("starts again at your next login", self.command("down")[1])
        self.assertIn("no longer", self.command("autostart", "off")[1])

    def test_the_real_places_are_your_own_accounts_and_not_the_systems(self):
        """And no test may reach them: the pretend installation names others."""
        real = load_config()
        for name in ("launchd_folder", "systemd_folder"):
            self.assertTrue(real[name].startswith("~/"))
            self.assertTrue(self.config[name].startswith(self.root))
        for name in ("launchctl", "systemctl", "loginctl"):
            self.assertTrue(self.config[name].startswith(self.root))


class Links(unittest.TestCase):
    def test_a_browser_is_asked_only_on_a_mac_and_never_over_ssh_and_the_link_is_on_no_command_line(self):
        from lightkeeper.control import page_link
        with mock.patch.object(page_link.sys, "platform", "linux"):
            self.assertFalse(page_link.open_in_browser("http://127.0.0.1:1/", {}))
        with mock.patch.object(page_link.sys, "platform", "darwin"), \
                mock.patch.object(page_link.subprocess, "run") as run:
            self.assertFalse(page_link.open_in_browser("http://127.0.0.1:1/", {"SSH_CONNECTION": "a b c d"}))
            run.assert_not_called()
            page_link.open_in_browser("http://127.0.0.1:1/enter?key=once", {})
            self.assertEqual(run.call_args[0][0], ["/usr/bin/osascript"])
            self.assertIn(b"key=once", run.call_args[1]["input"])


if __name__ == "__main__":
    unittest.main()
