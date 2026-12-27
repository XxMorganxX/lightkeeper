"""Another machine through the real ssh, in both directions: added by the host, and joining it.

It starts a private sshd as you, on a free loopback port, with keys made for this test, and stops it
afterwards. Lightkeeper's folder on the pretend machine is a temporary one too, so nothing in your home
folder is read or written. Run it with:

    LIGHTKEEPER_TEST_SSHD=1 python3 -m unittest tests.end_to_end.test_ssh
"""

import getpass
import json
import os
import shutil
import signal
import socket
import subprocess
import unittest

from lightkeeper.control import settings_edit, setup
from lightkeeper.control.machines import RemoteMachine
from lightkeeper.control.remote_call import MachineTrouble
from lightkeeper.control.ssh import Ssh, SshTrouble
from tests.control.support import NODE, Installation, read, wait_until, write

SSHD = "/usr/sbin/sshd"
WANTED = os.environ.get("LIGHTKEEPER_TEST_SSHD") == "1"

SSHD_CONFIG = """
ListenAddress 127.0.0.1
Port {port}
HostKey {root}/host_key
AuthorizedKeysFile {root}/authorized_keys
PidFile {root}/sshd.pid
StrictModes no
UsePAM no
PasswordAuthentication no
KbdInteractiveAuthentication no
{more}
"""

SSH_CONFIG = """
Host buildbox
  HostName 127.0.0.1
  Port {port}
  User {user}
  IdentityFile {root}/user_key
  IdentitiesOnly yes
  UserKnownHostsFile {root}/known_hosts
"""


@unittest.skipUnless(WANTED and os.path.exists(SSHD), "set LIGHTKEEPER_TEST_SSHD=1 to run a private sshd")
class ThroughRealSsh(Installation):
    def setUp(self):
        super().setUp()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        for name in ("host_key", "user_key"):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.path(name)], check=True)
        shutil.copy(self.path("user_key.pub"), self.path("authorized_keys"))
        self.trust_host()
        write(self.path("ssh_config"), SSH_CONFIG.format(port=self.port, user=getpass.getuser(), root=self.root))
        self.start_sshd()
        self.addCleanup(self.stop_sshd)
        self.config.update(ssh_program="ssh", ssh_options=["-F", self.path("ssh_config")], retry_first_seconds=0.2,
                           retry_most_seconds=1, look_again_seconds=5, finishing_look_seconds=1, link_wait_seconds=10,
                           forward_settle_seconds=0.5, host_look_seconds=2)
        self.kill_workers_after(self.their_home)

    def path(self, name):
        return os.path.join(self.root, name)

    def trust_host(self):
        write(self.path("known_hosts"), "[127.0.0.1]:%d %s" % (self.port, read(self.path("host_key.pub"))))

    def start_sshd(self, more=""):
        write(self.path("sshd_config"), SSHD_CONFIG.format(port=self.port, root=self.root, more=more))
        with open(self.path("sshd.log"), "a") as log:
            self.sshd = subprocess.Popen([SSHD, "-D", "-e", "-f", self.path("sshd_config")], stderr=log)

        def answers():
            with socket.socket() as probe:
                return probe.connect_ex(("127.0.0.1", self.port)) == 0
        wait_until(answers, 10)

    def stop_sshd(self):
        """The listener and each connection's own process, which would go on without it."""
        subprocess.run(["pkill", "-TERM", "-P", str(self.sshd.pid)])
        self.sshd.terminate()
        self.sshd.wait()

    def add(self):
        settings_edit.add_machine(self.home, self.environment, "buildbox", {
            "ssh": "buildbox", "folders": [os.path.join(self.there, "home", "src")],
            "lightkeeper_dir": self.their_home.root})
        return self.added("buildbox")

    def remote(self, owner=None):
        return RemoteMachine(self.added("buildbox") or self.add(), Ssh(self.config), self.package(), self.config,
                             owner or setup.installation_id(self.home))

    def running(self):
        self.init()
        if self.added("buildbox") is None:
            self.add()
        process = self.up()
        self.addCleanup(lambda: self.end(process))
        return process

    def wait_for_words(self, *any_of, after=""):
        wait_until(lambda: any(words in self.up_said()[len(after):] for words in any_of), 60,
                   lambda: "nobody said %s, only %s" % (any_of, self.up_said()))

    # ------------------------------------------------------------ added by the host

    def test_a_bare_machine_is_added_and_lives_through_a_drop(self):
        facts = self.remote().look()
        self.assertEqual(facts["folders"][0]["path"], os.path.join(self.there, "home", "src"))
        self.assertFalse(os.path.exists(self.their_home.root))
        self.running()
        self.wait_for_words("buildbox: connected, worker running")
        wait_until(lambda: self.did(self.their_home, "started"))
        key = self.key_of("worker", self.their_home)
        self.assertEqual(self.service_keys()["buildbox-worker"]["key"], key)
        self.assertEqual(os.listdir(self.their_home.code), [self.package().hash])

        # Another installation that lists the same machine is kept out of its folder.
        another = self.remote(owner="b" * 32)
        with self.assertRaisesRegex(MachineTrouble, "belongs to another Lightkeeper"):
            another.prepare()
        self.assertEqual(another.stop_worker(), "not_ours")

        # The link drops and the machine is away for a moment. The worker lives through it.
        before = self.up_said()
        self.stop_sshd()
        self.wait_for_words("nothing answers", "closed", after=before)
        self.start_sshd()
        self.wait_for_words("worker running", after=before)
        self.assertEqual(len(self.did(self.their_home, "started")), 1)
        self.assertEqual(self.key_of("worker", self.their_home), key)
        self.assertEqual(self.command("down")[0], 0)

    def test_an_unknown_host_is_refused_and_not_remembered(self):
        write(self.path("known_hosts"), "")
        with self.assertRaisesRegex(SshTrouble, "Run ssh buildbox once"):
            self.remote().look()
        self.assertEqual(os.path.getsize(self.path("known_hosts")), 0)

    def test_a_host_whose_key_changed_is_refused(self):
        write(self.path("known_hosts"), "[127.0.0.1]:%d %s" % (self.port, read(self.path("user_key.pub"))))
        with self.assertRaisesRegex(SshTrouble, "not the one ssh knows"):
            self.remote().look()

    def test_a_key_that_is_not_let_in_is_said_so(self):
        write(self.path("authorized_keys"), "")
        with self.assertRaisesRegex(SshTrouble, "not let in"):
            self.remote().look()

    def test_a_machine_that_forbids_the_forward_is_said_so(self):
        self.stop_sshd()
        self.start_sshd("AllowStreamLocalForwarding no")
        self.running()
        self.wait_for_words("AllowStreamLocalForwarding")

    def test_a_folder_that_is_not_there_is_no_reason_to_make_anything(self):
        remote = self.remote()
        with self.assertRaises(MachineTrouble):
            remote.prove_isolation(remote.look())
        self.assertFalse(os.path.exists(self.their_home.root))

    # ------------------------------------------------------------ joining the host

    @unittest.skipUnless(NODE, "the page's programs need node")
    def test_a_machine_joins_and_brings_the_hosts_socket_here_again_after_a_drop(self):
        """Here the pretend machine is the host, and this one joins it."""
        host_code = os.path.join(self.there, "home", "src")
        self.assertEqual(self.command("init", host_code, "--name", "buildbox", home=self.their_home)[0], 0)
        self.up(home=self.their_home, log="host.log")
        wait_until(lambda: "Running." in self.up_said("host.log"), 60)
        code, out, err = self.command("join", "buildbox", "--dir", self.code_dir, "--name", "desk",
                                      "--host-dir", self.their_home.root)
        self.assertEqual((code, err), (0, ""), out)
        self.up()
        self.wait_for_words("buildbox: connected, running version")
        wait_until(lambda: self.did(self.home, "started"), 20)
        self.assertEqual(self.command("status")[0], 0)
        self.assertEqual(os.stat(self.home.forwarded_socket).st_mode & 0o777, 0o600)

        # ssh is killed and leaves its socket behind. The next one takes its place.
        os.kill(json.loads(read(self.home.up_file))["forward-buildbox"]["pid"], signal.SIGKILL)
        wait_until(lambda: self.command("status")[0] != 0, 20)
        wait_until(lambda: self.command("status")[0] == 0, 60, self.up_said)
        self.assertEqual(len(self.did(self.home, "started")), 1)
        self.assertEqual(self.command("down")[0], 0)
        self.assertEqual(self.command("leave")[0], 0)
        self.assertEqual(self.service_keys(self.their_home)["desk-worker"]["state"], "revoked")


if __name__ == "__main__":
    unittest.main()
