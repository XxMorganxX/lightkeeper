"""An added machine's whole cycle, through the pretend ssh: its forward really carries the socket."""

import errno
import os
import signal
from unittest import mock

from lightkeeper.control import checks, remote_call, settings_edit
from lightkeeper.control.keys import CLI, ON_THE_HOST, PAGE, WORKER
from lightkeeper.control.machines import MachineLink, RemoteMachine
from lightkeeper.control.remote import shared
from lightkeeper.control.ssh import Ssh
from tests.control.support import Installation, wait_until, write


class ConnectingAMachine(Installation):
    def setUp(self):
        super().setUp()
        self.start_service()
        self.machine = self.add_machine()
        self.kill_workers_after(self.their_home)
        self.tracked = {}

    def connect(self, without_ssh=True):
        """The forward is always a process of its own; the programs go through ssh in one test only."""
        if without_ssh:
            self.without_ssh()
        link = self.link()

        def end():
            link.stop()
            link.join(10)
        self.addCleanup(end)
        link.start()
        return link

    def link(self):
        return MachineLink(self.machine, self.home, self.package(), self.ring(), self.config, self.said.append,
                           lambda machine: self.added(machine.name) == machine, self.tracked.__setitem__)

    def wait_for_words(self, words, seconds=15):
        wait_until(lambda: any(words in line for line in self.said), seconds, "nobody said %r" % words)

    def wait_for_worker(self):
        self.wait_for_words("buildbox: connected, worker running")
        wait_until(lambda: self.did(self.their_home, "started"))

    def drop(self):
        with open(os.path.join(self.there, "forward.pid")) as handle:
            os.kill(int(handle.read()), signal.SIGKILL)

    def test_a_bare_server_ends_up_with_one_worker_that_reaches_the_service(self):
        link = self.connect(without_ssh=False)
        self.wait_for_worker()
        started, = self.did(self.their_home, "started")
        self.assertEqual(started["machine"]["service"], "unix:" + self.their_home.forwarded_socket)
        self.assertTrue(link.has_worker)
        self.assertEqual(self.service_keys()["buildbox-worker"]["machine"], "buildbox")
        self.assertIsNotNone(self.tracked["forward-buildbox"])
        # No key, and no path of yours but the socket's, on any command line.
        lines = self.ssh_calls()
        self.assertNotIn(self.service_keys()["buildbox-worker"]["key"][3:], lines)
        self.assertNotIn("~/src", lines)

    def test_after_a_drop_it_connects_again_and_leaves_the_worker_alone(self):
        self.connect()
        self.wait_for_worker()
        self.said.clear()
        self.drop()
        self.wait_for_worker()
        self.assertEqual(len(self.did(self.their_home, "started")), 1)
        self.assertEqual(list(self.service_keys()), ["buildbox-worker"])

    def test_a_worker_that_died_is_started_again_though_the_link_held(self):
        self.config["look_again_seconds"] = 0.3
        self.connect()
        self.wait_for_worker()
        os.kill(self.did(self.their_home, "started")[0]["pid"], signal.SIGKILL)
        wait_until(lambda: len(self.did(self.their_home, "started")) == 2)

    def test_a_full_disk_while_the_link_is_made_again_does_not_cut_the_machine_off(self):
        self.config["retry_first_seconds"] = 0.1
        full = []

        def track(name, pid):
            if full and pid is not None:
                full.clear()
                raise OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(self, "tracked", mock.MagicMock()) as tracked:
            tracked.__setitem__.side_effect = track
            self.connect()
            self.wait_for_worker()
            full.append(True)
            self.drop()
            self.wait_for_words("No space left")
            self.said.clear()
            self.wait_for_words("buildbox: connected, worker running")

    def test_a_machine_added_after_the_checkout_changed_still_gets_the_code_that_runs_here(self):
        package = self.package()
        package.install()
        write(os.path.join(self.tree, "VERSION"), "99.0.0\n")
        with mock.patch.object(self, "package", return_value=package):
            self.connect()
            self.wait_for_worker()

    def test_what_is_sent_is_what_was_there_when_this_process_started(self):
        with mock.patch.object(remote_call, "ROOT", "/nowhere"):
            for program in ("look", "start_worker", "prove_isolation"):
                self.assertIn(b"def main", remote_call.request(program, {}, "m"))
            self.assertIn("/bin/sh -c", remote_call.bootstrap())

    def test_a_machine_added_again_under_another_name_gets_a_key(self):
        first = self.connect()
        self.wait_for_worker()
        first.stop()
        first.join(10)
        self.ring().end("buildbox")
        settings_edit.remove_machine(self.home, self.environment, "buildbox")
        settings_edit.add_machine(self.home, self.environment, "builder", {"ssh": "buildbox", "folders": ["~/src"]})
        self.machine = self.added("builder")
        self.connect()
        self.wait_for_words("builder: connected, worker")
        self.assertEqual(self.service_keys()["builder-worker"]["state"], "active")

    def test_a_key_the_service_never_knew_is_replaced(self):
        self.config["look_again_seconds"] = 0.3
        self.connect()
        self.wait_for_worker()
        write(os.path.join(self.home.service_state, "keys.json"), "[]")  # as when its data was deleted
        wait_until(lambda: len(self.did(self.their_home, "started")) == 2)
        self.assertEqual(sorted(self.service_keys()), ["buildbox-worker"])

    def test_a_key_that_you_revoked_is_not_replaced(self):
        self.config["look_again_seconds"] = 0.3
        self.connect()
        self.wait_for_worker()
        self.change_key("buildbox-worker", state="revoked")
        self.wait_for_words("its key was revoked")
        self.assertEqual(list(self.service_keys()), ["buildbox-worker"])
        self.assertEqual(self.service_keys()["buildbox-worker"]["state"], "revoked")

    def test_a_machine_that_was_removed_and_added_again_gets_the_next_name(self):
        self.ring().make("buildbox", WORKER)
        self.ring().end("buildbox")
        self.connect()
        self.wait_for_worker()
        self.assertEqual(sorted(self.service_keys()), ["buildbox-worker", "buildbox-worker-2"])
        self.assertFalse(self.ring().was_ended_here("buildbox"))

    def test_a_machine_that_cannot_be_used_is_said_once_and_tried_again(self):
        write(os.path.join(self.there, "fails"), "ssh: connect to host buildbox port 22: Connection refused\n")
        self.connect()
        self.wait_for_words("nothing answers ssh on buildbox")
        wait_until(lambda: len(self.called) > 3)
        self.assertEqual(len(self.said), 1)
        os.unlink(os.path.join(self.there, "fails"))
        self.wait_for_worker()

    def test_what_stops_it_is_said_before_anything_is_put_there(self):
        os.rmdir(os.path.join(self.there, "home", "src"))
        self.connect()
        self.wait_for_words("code folder is not there")
        self.assertFalse(os.path.exists(self.their_home.root))

    def test_a_mac_that_looks_signed_out_gets_a_script_and_no_worker(self):
        with mock.patch.object(checks, "cannot_reach_keychain", lambda facts: True):
            self.connect()
            self.wait_for_words(os.path.join(self.their_home.root, "start-worker"))
        self.assertEqual(self.notes(self.their_home), [])

    def test_another_machines_own_path_is_never_looked_up_on_this_machine(self):
        """On a Mac `/home` and `/var` are links to somewhere else, so a Linux machine's path would be changed."""
        os.symlink(self.root, os.path.join(self.root, "a-link-here"))
        for folder in (os.path.join(self.root, "a-link-here", "bob", ".lightkeeper"), "/var/lib/bob/.lightkeeper"):
            facts = dict(checks.look_here(self.home, dict(self.machine.settings, folders=[self.code_dir]), self.config),
                         lightkeeper_dir=folder)
            sent = []

            def call(ssh, host, program, arguments, timeout, payload=b""):
                sent.append(arguments)
                return facts if program == "look" else {"has_code": True, "has_key": True}
            with self.subTest(folder=folder), mock.patch.object(remote_call, "call", call):
                link = self.link()
                try:
                    link.start()
                    calls = os.path.join(self.there, "calls")
                    wait_until(lambda: os.path.exists(calls) and " %s/state/queue.sock:" % folder in self.ssh_calls())
                finally:
                    link.stop()
                    link.join(10)
                RemoteMachine(self.machine, Ssh(self.config), self.package(), self.config, "a" * 32).start_worker(facts)
                machine = sent[-1]["machine"]
                self.assertEqual(machine["service"], "unix:" + folder + "/state/queue.sock")
                self.assertEqual(machine["key_file"], folder + "/state/keys/worker.env")
                self.assertEqual(machine["worktrees_dir"], folder + "/work/worktrees")

    def test_a_machine_taken_off_the_list_gets_no_key(self):
        settings_edit.remove_machine(self.home, self.environment, "buildbox")
        self.connect()
        self.wait_for_words("no longer in your settings")
        self.assertNotIn("buildbox-worker", self.service_keys())


class MakingKeys(Installation):
    def setUp(self):
        super().setUp()
        self.init()

    def test_the_host_has_a_key_for_each_of_its_parts_and_each_has_its_own_role(self):
        self.assertEqual({one["name"]: one["role"] for one in self.service_keys().values()}, {
            "desk-worker": "worker", "desk-page": "approver", "desk-page-add": "sender", "desk-cli": "sender",
            "desk-triage": "triager", "desk-research": "researcher"})
        for holder in ON_THE_HOST:
            self.assertEqual(self.key_of(holder.file), self.service_keys()["desk-" + holder.file]["key"])

    def test_a_lost_file_gives_the_same_key_a_new_secret(self):
        before = self.key_of("page")
        os.unlink(self.home.key_file("page"))
        self.init()
        self.assertNotEqual(self.key_of("page"), before)
        self.assertEqual(self.key_of("page"), self.service_keys()["desk-page"]["key"])
        self.assertEqual(len(self.service_keys()), len(ON_THE_HOST))

    def test_a_revoked_key_is_never_brought_back(self):
        self.change_key("desk-page", state="revoked")
        os.unlink(self.home.key_file("page"))
        self.init()
        self.assertEqual(self.service_keys()["desk-page"]["state"], "revoked")
        self.assertEqual(self.key_of("page"), self.service_keys()["desk-page-2"]["key"])

    def test_a_name_that_somebody_else_holds_is_passed_over_and_not_touched(self):
        """`box` with the file `worker-2` would be the second key of `box`."""
        ring = self.ring()
        ring.make("box", WORKER)
        self.change_key("box-worker", state="revoked")
        self.change_key("box-worker-2", role="reader", machine="box", state="active")
        ring.make("box", WORKER)
        found = self.service_keys()
        self.assertEqual((found["box-worker-2"]["role"], found["box-worker-2"]["state"]), ("reader", "active"))
        self.assertEqual(found["box-worker-3"]["role"], "worker")

    def test_a_key_others_can_read_is_not_used(self):
        os.chmod(self.home.key_file(CLI.file), 0o644)
        with self.assertRaises(shared.Refused) as caught:
            self.ring().ensure("desk", [CLI])
        self.assertIn("chmod 600", str(caught.exception.values))
        self.assertIn("chmod 600", self.command("job", "list")[2])

    def test_a_file_that_holds_something_else_is_not_quoted(self):
        write(self.home.key_file(PAGE.file), "LIGHTKEEPER_KEY=hunter2\n")
        os.chmod(self.home.key_file(PAGE.file), 0o600)
        _, _, said = self.command("init", self.code_dir)
        self.assertIn("not a Lightkeeper key", said)
        self.assertNotIn("hunter2", said)
