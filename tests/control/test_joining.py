"""A machine that joins a host. Here `desk` joins, and the host is the other account, `buildbox`."""

import errno
import json
import os
import signal
import unittest
from types import SimpleNamespace
from unittest import mock

from lightkeeper.control import identity, joining
from lightkeeper.control.keys import ON_THE_HOST
from tests.control.support import NODE, Installation, mode_of, read, wait_until, write


class JoiningCase(Installation):
    """The host is set up but does not run, unless a test starts it."""

    def setUp(self):
        super().setUp()
        self.their_code = os.path.join(self.there, "home", "src")
        code, _, err = self.command("init", self.their_code, "--name", "buildbox", home=self.their_home)
        self.assertEqual(code, 0, err)

    def host_up(self):
        process = self.up(home=self.their_home, log="host.log")
        wait_until(lambda: "Running." in self.up_said("host.log") or process.poll() is not None, 20)
        self.assertIsNone(process.poll(), self.up_said("host.log"))
        return process

    def ran_once(self):
        """As after an `up` that has ended."""
        self.end(self.host_up())

    def join(self, *more):
        return self.command("join", "buildbox", "--dir", self.code_dir, "--name", "desk", *more)

    def joined_up(self):
        process = self.up(log="joined.log")
        wait_until(lambda: self.did(self.home, "started") or process.poll() is not None, 30,
                   lambda: self.up_said("joined.log"))
        self.assertIsNone(process.poll(), self.up_said("joined.log"))
        return process

    def joined_said(self):
        return self.up_said("joined.log")


class TheLinkToTheHost(unittest.TestCase):
    def test_a_full_disk_while_the_link_is_noted_closes_the_link(self):
        # Left open, it would hold the socket's place there, and every later try would be refused.
        def track(_name, pid):
            if pid is not None:
                raise OSError(errno.ENOSPC, "No space left on device")
        me = SimpleNamespace(name="desk", host=SimpleNamespace(ssh="buildbox"))
        with mock.patch.object(joining, "Host"), mock.patch.object(joining, "Forward") as forward:
            link = joining.HostLink(me, mock.MagicMock(), mock.MagicMock(), (), mock.Mock(), mock.Mock(), mock.Mock(), track)
            with mock.patch.object(link, "_look", return_value={"socket": "/there/queue.sock"}):
                self.assertRaises(OSError, link._connect_and_stay)
        forward.return_value.close.assert_called_once_with()

    def link(self, greetings, waits=5):
        """A link whose forward stays up, and whose service gives these answers one after another."""
        me = SimpleNamespace(name="desk", host=SimpleNamespace(ssh="buildbox"))
        config = {"forward_settle_seconds": 0.01, "link_wait_seconds": waits, "socket_timeout_seconds": 1, "loop_seconds": 0.01,
                  "host_look_seconds": 0.01}
        self.ready, self.removed = mock.Mock(), mock.Mock()
        with mock.patch.object(joining, "Host"):
            link = joining.HostLink(me, mock.MagicMock(), config, (), mock.Mock(), self.ready, self.removed)
        self.ready.side_effect = lambda _code: link._stop.set()
        service = mock.Mock()
        service.json.side_effect = greetings
        for patched in (mock.patch.object(joining.keys, "read"), mock.patch.object(joining.service_tool, "connection", return_value=service)):
            patched.start()
            self.addCleanup(patched.stop)
        self.forward = mock.Mock()
        self.forward.is_up.return_value = True
        self.forward.trouble.return_value = joining.MachineTrouble("ssh ended")
        return link

    def test_a_link_that_is_slow_to_open_is_waited_for(self):
        # Through a proxy, ssh runs for seconds before it brings the socket.
        link = self.link([joining.ServiceUnreachable("not yet")] * 4 + [{"machine": "desk"}])
        link._stay(self.forward, {"code": "c0de", "version": "1"})
        self.ready.assert_called_once_with("c0de")

    def test_a_service_that_never_answers_is_said_after_the_wait(self):
        link = self.link(lambda *_: (_ for _ in ()).throw(joining.ServiceUnreachable("no")), waits=0.1)
        with self.assertRaisesRegex(joining.MachineTrouble, "does not answer through it"):
            link._stay(self.forward, {"code": "c0de", "version": "1"})
        self.ready.assert_not_called()

    def test_an_ssh_that_ends_while_it_is_waited_for_says_why(self):
        link = self.link(lambda *_: (_ for _ in ()).throw(joining.ServiceUnreachable("no")))
        self.forward.is_up.side_effect = [True, True, True, False, False, False]
        with self.assertRaisesRegex(joining.MachineTrouble, "ssh ended"):
            link._stay(self.forward, {"code": "c0de", "version": "1"})

    def test_a_host_that_does_not_know_this_machine_is_not_asked_again(self):
        link = self.link([{"machine": "other"}])
        with self.assertRaises(joining.MachineTrouble):
            link._stay(self.forward, {"code": "c0de", "version": "1"})
        self.removed.assert_called_once_with()


@unittest.skipUnless(NODE, "the page's programs need node")
class Join(JoiningCase):
    def test_it_gets_keys_of_its_own_and_knows_its_host(self):
        self.ran_once()
        code, out, err = self.join()
        self.assertEqual((code, err), (0, ""), out)
        me = identity.load(self.home)
        self.assertEqual((me.name, me.role, me.page), ("desk", "joined", True))
        self.assertEqual((me.host.ssh, me.host.lightkeeper_dir), ("buildbox", self.their_home.root))
        there = self.service_keys(self.their_home)
        self.assertEqual({name: one["role"] for name, one in there.items() if name.startswith("desk")}, {
            "desk-worker": "worker", "desk-page": "approver", "desk-page-add": "sender", "desk-cli": "sender"})
        for file in ("worker", "page", "page-add", "cli"):
            self.assertEqual(self.key_of(file), there["desk-" + file]["key"])
            self.assertEqual(mode_of(self.home.key_file(file)), 0o600)
        self.assertEqual(self.settings().machine("desk")["folders"], ["~/code"])
        # A key is on no command line, and this machine holds no queue.
        self.assertNotIn(self.key_of("page")[3:], self.ssh_calls())
        self.assertEqual(os.listdir(self.home.service_state), [])

    def test_it_may_have_a_settings_folder_of_your_own_too(self):
        self.ran_once()
        mine = os.path.join(self.root, "my-settings")
        self.assertEqual(self.join("--settings", mine)[0], 0)
        self.assertEqual(self.settings().folder, mine)
        self.assertEqual(self.settings().machine("desk")["folders"], ["~/code"])

    def test_without_a_page_it_gets_no_key_that_can_approve(self):
        self.ran_once()
        self.assertEqual(self.join("--no-page")[0], 0)
        self.assertEqual(os.listdir(self.home.keys), ["worker.env"])
        self.assertNotIn("desk-page", self.service_keys(self.their_home))

    def test_joining_again_without_a_page_ends_the_keys_that_could_approve(self):
        self.ran_once()
        self.assertEqual(self.join()[0], 0)
        code, out, err = self.join("--no-page")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(os.listdir(self.home.keys), ["worker.env"])
        there = self.service_keys(self.their_home)
        self.assertEqual({name: one["state"] for name, one in there.items() if name.startswith("desk")}, {
            "desk-worker": "active", "desk-page": "revoked", "desk-page-add": "revoked", "desk-cli": "revoked"})
        self.assertEqual(there["desk-worker"]["key"], self.key_of("worker"))

    def test_a_host_that_never_ran_or_is_not_there_is_said_and_nothing_is_kept(self):
        self.assertIn("never run there", self.join()[2])
        os.unlink(self.their_home.identity_file)
        self.assertIn("lightkeeper init on that machine", self.join()[2])
        write(os.path.join(self.there, "fails"), "ssh: connect to host buildbox: Connection refused\n")
        self.assertIn("nothing answers ssh", self.join()[2])
        self.assertIsNone(identity.find(self.home))

    def test_a_name_that_is_taken_is_refused(self):
        self.ran_once()
        self.assertEqual(self.command("join", "buildbox", "--dir", self.code_dir, "--name", "buildbox")[0], 1)
        self.change_key("desk-worker", self.their_home, role="worker", machine="desk", state="active")
        code, _, err = self.join()
        self.assertEqual(code, 1)
        self.assertIn("Another machine is called desk", err)
        self.assertIsNone(identity.find(self.home))

    def test_a_host_cannot_join_and_a_joined_machine_cannot_be_a_host(self):
        self.ran_once()
        self.assertEqual(self.join()[0], 0)
        self.assertIn("has joined buildbox", self.command("init", self.code_dir)[2])
        self.assertIn("joined buildbox already", self.command("join", "other", "--dir", self.code_dir)[2])
        self.assertIn("done on the host", self.command("machine", "add", "x", "--ssh", "x", "--dir", "~/src")[2])
        self.assertIn("done on the host", self.command("keys", "list")[2])
        self.assertIn("A host cannot join", self.command("join", "x", "--dir", self.their_code, home=self.their_home)[2])

    def test_an_address_that_ssh_would_read_as_something_else_is_refused(self):
        for host in ("box rm", "box\nx", "-oProxyCommand=x"):
            with self.subTest(host=host):
                code, _, err = self.command("join", "--dir", self.code_dir, "--name", "desk", "--", host)
                self.assertEqual(code, 1)
                self.assertIn("not one host", err)

    def test_leaving_ends_its_keys_there_and_keeps_its_files(self):
        self.ran_once()
        self.join()
        self.assertIn("--anyway", self.command("leave")[2])  # the host does not run, so nobody can say what is lost
        self.host_up()
        self.tell_service("jobs", [{"id": "jb_1", "machine": "desk", "status": "in_review"}], self.their_home)
        code, _, err = self.command("leave")
        self.assertEqual(code, 1)
        self.assertIn("jb_1 (in_review)", err)
        self.tell_service("jobs", [], self.their_home)
        code, out, err = self.command("leave")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIsNone(identity.find(self.home))
        self.assertEqual(os.listdir(self.home.keys), [])
        there = self.service_keys(self.their_home)
        self.assertEqual({one["state"] for name, one in there.items() if name.startswith("desk")}, {"revoked"})
        self.assertEqual({one["state"] for name, one in there.items() if name.startswith("buildbox")}, {"active"})
        # And back again, under the next names.
        self.assertEqual(self.join()[0], 0)
        self.assertEqual(self.key_of("worker"), self.service_keys(self.their_home)["desk-worker-2"]["key"])

    def test_leaving_a_host_that_is_gone_says_that_its_keys_still_work(self):
        self.ran_once()
        self.join()
        write(os.path.join(self.there, "fails"), "ssh: connect to host buildbox: Connection refused\n")
        self.assertEqual(self.command("leave")[0], 1)
        code, out, _ = self.command("leave", "--anyway")
        self.assertEqual(code, 0)
        self.assertIn("lightkeeper machine remove desk", out)


@unittest.skipUnless(NODE, "the page's programs need node")
class JoinedUp(JoiningCase):
    def test_it_runs_the_hosts_code_against_the_hosts_service(self):
        self.host_up()
        self.join()
        hosts = self.package().hash
        write(os.path.join(self.tree, "worker", "newer.py"), "# this checkout has moved on\n")
        self.joined_up()
        started, = self.did(self.home, "started")
        self.assertIn(hosts, started["code"])
        self.assertEqual(started["machine"]["service"], "unix:" + self.home.forwarded_socket)
        self.assertEqual(started["machine"]["machine"], "desk")
        wait_until(lambda: self.notes(self.home, "serve"))
        wait_until(lambda: "buildbox: connected" in self.joined_said())
        self.assertEqual(self.command("open", "--no-browser")[0], 0)
        code, out, err = self.command("status")
        self.assertEqual(code, 0, err)
        self.assertIn("joined to buildbox", out)

    def test_it_waits_for_a_host_that_does_not_run_and_says_it_once(self):
        self.ran_once()
        self.join()
        process = self.up(log="joined.log")
        wait_until(lambda: "not running on the host" in self.joined_said())
        self.host_up()
        wait_until(lambda: self.did(self.home, "started"), 30, self.joined_said)
        self.assertEqual(self.joined_said().count("not running on the host"), 1)
        self.assertIsNone(process.poll())

    def test_when_the_host_goes_away_what_runs_goes_on_and_connects_again(self):
        host = self.host_up()
        self.join()
        self.joined_up()
        wait_until(lambda: "connected, running" in self.joined_said())
        self.end(host)
        wait_until(lambda: "not running on the host" in self.joined_said() or "does not answer" in self.joined_said(), 20)
        self.assertEqual(self.did(self.home, "told to stop") + self.did(self.home, "asked to finish"), [])
        self.host_up()
        wait_until(lambda: self.joined_said().count("connected, running") == 2, 20)
        self.assertEqual(len(self.did(self.home, "started")), 1)

    def test_newer_code_on_the_host_is_fetched_and_the_worker_finishes_first(self):
        host = self.host_up()
        self.join()
        self.joined_up()
        write(os.path.join(self.home.root, "worker-busy"))
        old = self.home.code_version(self.package().hash)
        os.utime(old, (1, 1))
        self.end(host)
        write(os.path.join(self.tree, "worker", "newer.py"), "# newer\n")
        self.host_up()
        wait_until(lambda: self.did(self.home, "asked to finish"), 20, self.joined_said)
        self.assertEqual(self.did(self.home, "told to stop"), [])
        self.assertTrue(os.path.isdir(old), "the worker that finishes still runs from it")
        os.unlink(os.path.join(self.home.root, "worker-busy"))
        _, new = wait_until(lambda: len(self.did(self.home, "started")) == 2 and self.did(self.home, "started"), 20, self.joined_said)
        self.assertIn(self.package().hash, new["code"])
        wait_until(lambda: os.listdir(self.home.code) == [self.package().hash], 20, self.joined_said)

    def test_its_own_limits_on_agents_have_its_worker_replaced_and_what_is_the_hosts_to_say_does_not(self):
        self.host_up()
        self.join()
        self.joined_up()
        file = os.path.join(self.home.settings, "settings.json")
        value = json.loads(read(file))
        write(file, json.dumps(dict(value, models={"coding": "opus"})))
        wait_until(lambda: self.pids_of(self.home).get("page"))
        write(file, json.dumps(dict(value, isolation={"block_commands": ["terraform"]})))
        wait_until(lambda: len(self.did(self.home, "started")) == 2, 20, self.joined_said)
        self.assertEqual(len(self.did(self.home, "asked to finish")), 1)
        self.assertEqual(self.joined_said().count("Your settings changed"), 1)

    def pids_of(self, home):
        return json.loads(read(home.up_file))

    def test_when_its_key_is_revoked_everything_stops_and_it_makes_no_new_one(self):
        self.host_up()
        self.join()
        self.joined_up()
        code, _, err = self.command("machine", "remove", "desk", home=self.their_home)
        self.assertEqual(code, 0, err)
        wait_until(lambda: "no longer works on buildbox" in self.joined_said(), 20, self.joined_said)
        wait_until(lambda: self.did(self.home, "told to stop"))
        names = sorted(self.service_keys(self.their_home))
        self.assertNotIn("desk-worker-2", names)
        # Only your own `join` brings it back, and the `up` that still runs takes it from there.
        code, _, err = self.join()
        self.assertEqual(code, 0, err)
        wait_until(lambda: len(self.did(self.home, "started")) == 2, 20, self.joined_said)

    def test_another_host_in_the_same_place_is_not_taken_for_the_first(self):
        self.ran_once()
        self.join()
        write(self.their_home.installation_file, "c" * 32 + "\n")
        self.host_up()
        self.up(log="joined.log")
        wait_until(lambda: "Another Lightkeeper answers" in self.joined_said(), 20, self.joined_said)
        self.assertEqual(self.notes(self.home), [])

    def test_a_socket_that_ssh_left_behind_is_replaced(self):
        self.host_up()
        self.join()
        self.joined_up()
        forward = json.loads(read(self.home.up_file))["forward-buildbox"]["pid"]
        os.kill(forward, signal.SIGKILL)
        wait_until(lambda: json.loads(read(self.home.up_file)).get("forward-buildbox", {}).get("pid") not in (None, forward), 20)
        wait_until(lambda: self.command("status")[0] == 0, 20)

    def test_the_host_has_a_key_for_each_of_its_own_parts_still(self):
        self.host_up()
        self.join()
        there = self.service_keys(self.their_home)
        self.assertEqual({name for name in there if name.startswith("buildbox")}, {"buildbox-" + one.file for one in ON_THE_HOST})


if __name__ == "__main__":
    unittest.main()
