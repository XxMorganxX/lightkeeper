"""`init`, `check`, `machine`, `down` and `open`, and what the command line cannot do."""

import glob
import json
import os

from lightkeeper.control import cli, identity, settings_edit, setup
from lightkeeper.control.keys import CLI, WORKER
from lightkeeper.control.machines import RemoteMachine
from lightkeeper.control.ssh import Ssh
from lightkeeper.control.worker_tool import read_proof
from tests.control.support import Installation, mode_of, read, wait_until, write


class Init(Installation):
    def test_it_makes_private_folders_keys_settings_and_a_name_and_can_be_repeated(self):
        code, out, err = self.command("init", self.code_dir, "--name", "desk")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, "Start it with: (/.*/bin/)?lightkeeper up")
        self.assertIn("it is the host", out)
        for folder in (self.home.root, self.home.state, self.home.keys, self.home.service_state, self.home.work,
                       self.home.settings):
            self.assertEqual(mode_of(folder), 0o700, folder)
        self.assertEqual(json.loads(read(self.home.identity_file)), {"name": "desk", "role": "host"})
        self.assertEqual(json.loads(read(os.path.join(self.home.settings, "settings.json"))),
                         {"version": 1, "machines": {"desk": {"folders": ["~/code"]}}})
        before = self.service_keys()
        self.assertEqual(self.command("init", self.code_dir)[0], 0)
        self.assertEqual(self.command("init")[0], 0)
        self.assertEqual(self.service_keys(), before)
        self.assertEqual(self.settings().machine("desk")["folders"], ["~/code"])

    def test_another_folder_is_added_and_one_inside_a_known_one_is_not(self):
        self.init()
        other, inside = os.path.join(self.root, "other"), os.path.join(self.code_dir, "deep")
        os.mkdir(other)
        os.mkdir(inside)
        for folder in (other, inside, other + "/"):
            self.assertEqual(self.command("init", folder)[0], 0)
        self.assertEqual(self.settings().machine("desk")["folders"], ["~/code", "~/other"])

    def test_a_machine_keeps_its_name(self):
        self.init()
        code, _, err = self.command("init", self.code_dir, "--name", "other")
        self.assertEqual(code, 1)
        self.assertIn("is called desk", err)
        self.assertEqual(self.command("init", self.code_dir, "--name", "desk")[0], 0)

    def test_a_folder_that_cannot_work_is_refused_and_nothing_is_written(self):
        odd = os.path.join(self.root, "Code (work)")
        os.mkdir(odd)
        for folder, said in ((os.path.join(self.root, "missing"), "not there"), (self.root, "must be apart"),
                             ("/", "must be apart"), (odd, "* ? [ ] { } ( ) !")):
            with self.subTest(folder=folder):
                code, _, err = self.command("init", folder)
                self.assertEqual(code, 1)
                self.assertIn(said, err)
        self.assertFalse(os.path.exists(self.home.root))

    def test_a_name_is_made_from_the_computers_own_and_a_bad_one_is_refused(self):
        self.assertTrue(identity.NAME.fullmatch(identity.default_name()))
        for name in ("Desk", "a b", "-x", "", "x" * 41, "a/b"):
            with self.subTest(name=name):
                self.assertEqual(self.command("init", self.code_dir, "--name=" + name)[0], 1)
        self.assertFalse(os.path.exists(self.home.root))

    def test_an_installation_has_one_id(self):
        self.init()
        made = setup.installation_id(self.home)
        self.assertRegex(made, r"\A[0-9a-f]{32}\Z")
        self.init()
        self.assertEqual(setup.installation_id(self.home), made)

    def test_a_folder_that_another_host_uses_for_a_machine_is_refused(self):
        write(self.home.owner_file, "b" * 32 + "\n")
        code, _, err = self.command("init", self.code_dir)
        self.assertEqual(code, 1)
        self.assertIn("LIGHTKEEPER_HOME", err)
        self.assertEqual(os.listdir(self.home.state), ["owner"])

    def test_no_command_works_before_it(self):
        for command in (["up"], ["down"], ["check"], ["status"], ["open"], ["job", "list"], ["machine", "list"],
                        ["keys"], ["autostart"], ["autostart", "on"], ["leave"]):
            with self.subTest(command=command):
                code, _, err = self.command(*command)
                self.assertEqual(code, 1)
                self.assertIn("lightkeeper init", err)
        self.assertFalse(os.path.exists(self.home.root))


class YourSettings(Installation):
    def setUp(self):
        super().setUp()
        self.mine = os.path.join(self.root, "my-settings")
        self.file = os.path.join(self.mine, "settings.json")

    def test_a_folder_of_your_own_is_made_remembered_and_used(self):
        code, out, err = self.command("init", self.code_dir, "--name", "desk", "--settings", self.mine)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(self.mine, out)
        self.assertEqual(read(self.home.settings_folder_file), self.mine + "\n")
        self.assertIn("desk", json.loads(read(self.file))["machines"])
        self.assertFalse(os.path.exists(self.home.settings))
        # Without the option it stays the one in use.
        self.assertEqual(self.command("init", self.code_dir)[0], 0)
        self.assertEqual(settings_edit.folder_of(self.home, self.environment), self.mine)

    def test_one_that_holds_settings_already_is_used_as_it_is(self):
        """As when you clone your settings on a new machine."""
        write(self.file, json.dumps({"machines": {"desk": {"folders": [self.code_dir], "sessions_at_once": 7}}}))
        self.assertEqual(self.command("init", "--name", "desk", "--settings", self.mine)[0], 0)
        self.assertEqual(self.settings().machine("desk")["sessions_at_once"], 7)

    def test_a_folder_lightkeeper_keeps_agents_work_in_is_refused(self):
        for folder in (self.home.state, os.path.join(self.home.work, "x"), self.home.root, "/", "~"):
            with self.subTest(folder=folder):
                code, _, err = self.command("init", self.code_dir, "--settings", folder)
                self.assertEqual(code, 1)
                self.assertIn("cannot be your settings folder", err)

    def test_an_edit_keeps_what_you_wrote(self):
        text = {"//": "mine", "models": {"coding": "opus"}, "machines": {"desk": {"//": "the big one", "folders": ["~/elsewhere"]}}}
        write(self.file, json.dumps(text))
        os.chmod(self.file, 0o644)
        self.command("init", self.code_dir, "--name", "desk", "--settings", self.mine)
        text["machines"]["desk"]["folders"].append("~/code")
        self.assertEqual(json.loads(read(self.file)), text)
        self.assertEqual(list(json.loads(read(self.file))), ["//", "models", "machines"])

    def test_two_comments_side_by_side_would_lose_one_so_the_edit_is_refused(self):
        text = '{"//": "one", "//": "two", "version": 1}'
        write(self.file, text)
        code, _, err = self.command("init", self.code_dir, "--name", "desk", "--settings", self.mine)
        self.assertEqual(code, 1)
        self.assertIn("comments", err)
        self.assertEqual(read(self.file), text)

    def test_settings_that_are_wrong_are_all_said_and_not_touched(self):
        text = '{"modles": {}, "machines": {"desk": {"folders": "x"}}}'
        write(self.file, text)
        code, _, err = self.command("init", self.code_dir, "--name", "desk", "--settings", self.mine)
        self.assertEqual(code, 1)
        self.assertIn("modles", err)
        self.assertIn("machines.desk.folders", err)
        self.assertEqual(read(self.file), text)

    def test_a_machine_that_would_be_wrong_changes_nothing(self):
        self.init()
        file = os.path.join(self.home.settings, "settings.json")
        before = read(file)
        for name, ssh, folder in (("box", "-oProxyCommand=x", "~/src"), ("box", "box rm", "~/src"), ("box", "box", "src"),
                                  ("Box", "box", "~/src"), ("desk", "box", "~/src")):
            with self.subTest(name=name, ssh=ssh, folder=folder):
                code, _, err = self.command("machine", "add", name, "--ssh=" + ssh, "--dir", folder)
                self.assertEqual(code, 1, err)
        self.assertEqual(read(file), before)

    def test_adding_a_machine_twice_is_refused_and_a_note_about_it_stays(self):
        self.init()
        add = ("machine", "add", "box", "--ssh", "me@box.example.com", "--dir", "~/src", "--lightkeeper-dir", "~/.lk-two")
        self.assertEqual(self.command(*add)[0], 0)
        self.assertEqual(self.added("box").settings["lightkeeper_dir"], "~/.lk-two")
        self.assertIn("already", self.command(*add)[2])


class Checking(Installation):
    def test_it_says_what_each_machine_lacks_and_fails_if_one_does(self):
        self.init()
        self.add_machine()
        self.without_ssh()
        code, out, _ = self.command("check")
        self.assertEqual(code, 0, out)
        self.assertIn("buildbox: Python", out)
        self.assertEqual(out.count("has all it needs"), 2)
        write(os.path.join(self.tools, "signed-in"), "false")
        code, out, _ = self.command("check", "desk")
        self.assertEqual(code, 1)
        self.assertIn("not signed in", out)
        self.assertNotIn("buildbox", out)
        self.assertEqual(self.command("check", "nobody")[0], 1)
        # A look is only a look.
        self.assertFalse(os.path.exists(self.their_home.root))

    def test_the_isolation_proof_runs_on_the_code_in_use_and_shows_why_it_failed(self):
        self.init()
        self.assertIn("lightkeeper up first", self.command("check", "desk", "--isolation")[1] +
                      self.command("check", "desk", "--isolation")[2])
        self.package().install()
        self.package().use()
        write(self.home.machine_file, json.dumps({"tools": {"python": "/usr/bin/python3"}}))
        code, out, _ = self.command("check", "desk", "--isolation")
        self.assertEqual(code, 0, out)
        self.assertIn("cannot get out", out)
        write(os.path.join(self.home.root, "proof-fails"))
        code, out, _ = self.command("check", "desk", "--isolation")
        self.assertEqual(code, 1)
        self.assertIn("FAILED", out)
        self.assertIn("read_home: read the \\x1b[2K secret", out)
        self.assertNotIn("write_home", out)

    def test_a_proof_that_cannot_be_read_is_not_a_pass(self):
        for said in ("", "{}", "[]", '{"isolation": null}', '{"isolation": {"passed": "yes", "probes": []}}'):
            passed, _ = read_proof({"exit": 0, "stdout": said, "stderr": "Traceback\nit broke"})
            self.assertFalse(passed, said)


class Machines(Installation):
    def setUp(self):
        super().setUp()
        self.init()

    def test_removing_one_that_is_off_still_ends_its_key(self):
        self.start_service()
        self.add_machine()
        self.ring().make("buildbox", WORKER)
        write(os.path.join(self.there, "fails"), "ssh: connect to host buildbox: Connection refused\n")
        code, out, _ = self.command("machine", "remove", "buildbox")
        self.assertEqual(code, 1)
        self.assertIn("could not be asked to stop", out)
        self.assertEqual(self.service_keys()["buildbox-worker"]["state"], "revoked")
        self.assertEqual(settings_edit.added_machines(self.settings()), {})

    def test_while_the_service_is_off_nobody_knows_what_is_lost(self):
        self.add_machine()
        code, _, err = self.command("machine", "remove", "buildbox")
        self.assertEqual(code, 1)
        self.assertIn("--anyway", err)
        self.assertIn("buildbox", settings_edit.added_machines(self.settings()))

    def test_one_that_joined_by_itself_can_be_removed_too_and_not_added(self):
        for holder in (WORKER, CLI):
            self.ring().make("couch", holder)
        code, _, err = self.command("machine", "add", "couch", "--ssh", "couch", "--dir", "~/src")
        self.assertEqual(code, 1)
        self.assertIn("joined by itself", err)
        self.assertEqual(self.command("machine", "remove", "couch", "--anyway")[0], 0)
        self.assertEqual({one["state"] for name, one in self.service_keys().items() if name.startswith("couch")}, {"revoked"})
        self.assertEqual(self.service_keys()["desk-worker"]["state"], "active")

    def test_this_machine_and_one_nobody_knows_cannot_be_removed(self):
        self.assertIn("this machine", self.command("machine", "remove", "desk", "--anyway")[2])
        self.assertIn("no machine called", self.command("machine", "remove", "nobody", "--anyway")[2])

    def test_the_list_shows_every_machine_with_the_service_on_or_off(self):
        self.add_machine()
        _, out, _ = self.command("machine", "list")
        self.assertIn("buildbox  added, over ssh buildbox  not heard from  ~/src", out)
        self.assertIn("desk  this machine  not heard from  ~/code", out)
        self.start_service()
        self.tell_service("workers", [{"machine": "couch", "online": True, "repos": [], "waiting_for": "memory"}])
        self.assertIn("couch  joined  online; takes no work: memory", self.command("machine", "list")[1])

    def test_down_stops_the_workers_on_the_added_machines_too(self):
        self.add_machine()
        self.kill_workers_after(self.their_home)
        self.start_service()
        self.without_ssh()
        remote = RemoteMachine(self.add_machine("other"), Ssh(self.config), self.package(), self.config,
                               setup.installation_id(self.home))
        remote.prepare()
        remote.install_code()
        remote.send_key(self.ring().make("other", WORKER))
        os.symlink(self.home.service_socket, self.their_home.forwarded_socket)
        remote.start_worker(remote.look())
        wait_until(lambda: self.did(self.their_home, "started"))
        code, out, _ = self.command("down")
        self.assertEqual(code, 0)
        # Both names are the same account here, so the second finds nothing left to stop.
        self.assertIn("buildbox: its worker stopped\nother: no worker was running", out)

    def test_down_open_and_restart_say_so_when_nothing_runs(self):
        self.assertEqual(self.command("down")[:2], (0, "Lightkeeper was not running here.\n"))
        for command in ("open", "restart"):
            code, _, err = self.command(command)
            self.assertEqual(code, 1)
            self.assertIn("lightkeeper up", err)

    def test_the_keys_command_is_the_services_own_with_your_words(self):
        # What it prints goes straight to the terminal and not through this command, so its effect is looked at.
        self.assertEqual(self.command("keys", "revoke", "desk-research")[0], 0)
        self.assertEqual(self.service_keys()["desk-research"]["state"], "revoked")
        self.assertEqual(self.command("keys", "revoke", "nobody")[0], 2)


class WhatItCannotDo(Installation):
    def test_no_command_approves_accepts_or_merges(self):
        commands = cli.build_parser()._subparsers._group_actions[0].choices
        self.assertEqual(set(commands), {"init", "check", "up", "down", "restart", "status", "open", "autostart", "keys",
                                         "job", "machine", "join", "leave"})
        jobs = commands["job"]._subparsers._group_actions[0].choices
        self.assertEqual(set(jobs), {"add", "list", "show", "trace", "transcript", "transcripts", "report", "outcomes",
                                     "trail", "calls", "call", "dump", "decisions", "signal"})

    def test_the_key_that_approves_is_read_for_the_page_alone(self):
        """It is made for the page here, and nothing in the command asks the service anything with it."""
        folder = os.path.dirname(cli.__file__)
        for path in glob.glob(os.path.join(folder, "**", "*.py"), recursive=True):
            if os.path.basename(path) != "keys.py":
                self.assertNotIn("keys.PAGE", read(path), path)
                self.assertNotIn('"approver"', read(path), path)
