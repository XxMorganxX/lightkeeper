import os
import shutil
import tempfile
import time
import unittest

from lightkeeper.control.ssh import Forward, Ssh, SshTrouble
from lightkeeper.control.words import load_config
from tests.control.support import executable


def options_of(argv):
    return [argv[index + 1] for index, word in enumerate(argv) if word == "-o"]


class CommandLines(unittest.TestCase):
    def setUp(self):
        self.ssh = Ssh(load_config())
        self.lines = {"command": self.ssh.command("box", "true"),
                      "lend": self.ssh.lend("box", "/there/queue.sock", "/here/queue.sock"),
                      "bring": self.ssh.bring("box", "/there/queue.sock", "/here/queue.sock")}

    def test_every_line_refuses_to_ask_and_never_accepts_an_unknown_key(self):
        for name, argv in self.lines.items():
            with self.subTest(line=name):
                options = options_of(argv)
                for wanted in ("BatchMode=yes", "StrictHostKeyChecking=yes", "ConnectTimeout=15",
                               "ServerAliveInterval=15", "ServerAliveCountMax=4", "ControlMaster=no",
                               "ControlPath=none", "PermitLocalCommand=no", "RemoteCommand=none"):
                    self.assertIn(wanted, options)

    def test_neither_the_agent_nor_the_display_is_lent(self):
        for argv in self.lines.values():
            self.assertIn("-a", argv)
            self.assertIn("-x", argv)
            self.assertNotIn("-A", argv)

    def test_the_host_comes_after_the_end_of_the_options(self):
        self.assertEqual(self.lines["command"][-3:], ["--", "box", "true"])
        for forward in ("lend", "bring"):
            self.assertEqual(self.lines[forward][-2:], ["--", "box"])

    def test_only_a_forward_forwards_and_it_ends_if_it_cannot(self):
        self.assertIn("ClearAllForwardings=yes", options_of(self.lines["command"]))
        for flag in ("-R", "-L"):
            self.assertNotIn(flag, self.lines["command"])
        for name, flag, pair in (("lend", "-R", "/there/queue.sock:/here/queue.sock"),
                                 ("bring", "-L", "/here/queue.sock:/there/queue.sock")):
            forward = self.lines[name]
            self.assertEqual(forward[forward.index(flag) + 1], pair)
            self.assertIn("ExitOnForwardFailure=yes", options_of(forward))
            self.assertNotIn("ClearAllForwardings=yes", options_of(forward))
        # ssh leaves its socket behind here, and could not make it again.
        self.assertIn("StreamLocalBindUnlink=yes", options_of(self.lines["bring"]))
        self.assertNotIn("StreamLocalBindUnlink=yes", options_of(self.lines["lend"]))

    def test_a_path_ssh_would_read_as_something_else_is_refused(self):
        for path in ("/a b/s", "/a:22/s", "/a/%h", "/a/${HOME}", "/a\\b", "/[a]"):
            for pair in ((path, "/ok"), ("/ok", path)):
                with self.subTest(pair=pair), self.assertRaises(SshTrouble):
                    self.ssh.lend("box", *pair)
                with self.subTest(pair=pair, way="bring"), self.assertRaises(SshTrouble):
                    self.ssh.bring("box", *pair)


class Failures(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(shutil.rmtree, self.root)

    def ssh(self, body):
        program = executable(os.path.join(self.root, "ssh"), "#!/bin/sh\n" + body)
        return Ssh(dict(load_config(), ssh_program=program))

    def said(self, body):
        with self.assertRaises(SshTrouble) as caught:
            self.ssh(body).run("box", "true", b"", 10)
        return str(caught.exception)

    def test_common_failures_say_what_to_do(self):
        for complaint, words in (
                ("Host key verification failed.", "Run ssh box once"),
                ("@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @\nHost key verification failed.", "not the one"),
                ("me@box: Permission denied (publickey).", "ssh-add"),
                ("ssh: Could not resolve hostname box: nodename nor servname provided", "cannot find"),
                ("ssh: connect to host box port 22: Connection refused", "nothing answers"),
                ("ssh: connect to host box port 22: Operation timed out", "cannot be reached")):
            with self.subTest(complaint=complaint):
                self.assertIn(words, self.said("cat >&2 <<'END'\n%s\nEND\nexit 255" % complaint))

    def test_an_unknown_failure_quotes_sshs_last_line_safely(self):
        said = self.said("printf 'first\\nodd \\033[2Kthing\\n' >&2; exit 255")
        self.assertIn("odd \\x1b[2Kthing", said)
        self.assertNotIn("first", said)

    def test_a_failure_without_a_word_is_still_reported(self):
        self.assertIn("nothing", self.said("exit 255"))

    def test_the_commands_own_failure_is_not_sshs(self):
        self.assertEqual(self.ssh("echo out; exit 3").run("box", "true", b"", 10).code, 3)

    def test_an_answer_that_takes_too_long_ends_ssh_and_what_it_started(self):
        ssh = self.ssh("sleep 30 & sleep 30")
        began = time.monotonic()
        with self.assertRaisesRegex(SshTrouble, "box did not finish"):
            ssh.run("box", "true", b"", 0.3)
        self.assertLess(time.monotonic() - began, 5)

    def test_your_own_check_is_run_first_and_ssh_only_when_it_succeeds(self):
        """For a gateway that would open a browser tab at every try."""
        ran = os.path.join(self.root, "ran")
        program = executable(os.path.join(self.root, "ssh"), "#!/bin/sh\ntouch %s\n" % ran)
        config = dict(load_config(), ssh_program=program)
        with self.assertRaisesRegex(SshTrouble, "ssh_check"):
            Ssh(config, ["/bin/sh", "-c", "exit 1"]).run("box", "true", b"", 10)
        self.assertFalse(os.path.exists(ran))
        Ssh(config, ["/bin/sh", "-c", "exit 0"]).run("box", "true", b"", 10)
        self.assertTrue(os.path.exists(ran))

    def test_a_missing_program_is_said_in_words(self):
        with self.assertRaisesRegex(SshTrouble, "could not be started"):
            Ssh(dict(load_config(), ssh_program="/nonexistent/ssh")).run("box", "true", b"", 1)

    def test_a_forward_that_ends_says_why(self):
        ssh = self.ssh("echo 'Error: remote port forwarding failed for listen path /s' >&2; exit 255")
        forward = Forward(ssh, "box", ssh.lend("box", "/s", "/t"))
        self.assertFalse(forward.is_up(5))
        self.assertIn("AllowStreamLocalForwarding", str(forward.trouble()))
        forward.close()

    def test_close_ends_a_forward_and_starts_nothing_more(self):
        ssh = self.ssh("exec sleep 30")
        forward = Forward(ssh, "box", ssh.lend("box", "/s", "/t"))
        self.assertTrue(forward.is_up())
        ssh.close()
        self.assertFalse(forward.is_up(5))
        forward.close()
        with self.assertRaises(SshTrouble):
            ssh.run("box", "true", b"", 1)


if __name__ == "__main__":
    unittest.main()
