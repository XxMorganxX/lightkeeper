"""The programs as they really run: sent on stdin, by a shell, in an account that has nothing yet."""

import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import unittest

from lightkeeper.common.private_files import read_json
from lightkeeper.control import remote_call, setup
from lightkeeper.control.keys import WORKER
from lightkeeper.control.machines import Added, RemoteMachine
from lightkeeper.control.remote_call import MachineTrouble
from lightkeeper.control.ssh import Forward, Ssh
from lightkeeper.settings import Settings
from tests.control.support import A_KEY, Installation, executable, mode_of, wait_until, write


class RemoteCase(Installation):
    def setUp(self):
        super().setUp()
        self.ssh = Ssh(self.config)
        self.addCleanup(self.ssh.close)
        self.kill_workers_after(self.their_home)
        self.remote = self.machine()

    def machine(self, owner=None, **changes):
        settings = dict(Settings().machine("buildbox"), ssh="buildbox", folders=["~/src"], **changes)
        return RemoteMachine(Added("buildbox", settings), self.ssh, self.package(), self.config,
                             owner or setup.installation_id(self.home))

    def machine_with(self, folder):
        settings = dict(Settings().machine("buildbox"), ssh="buildbox", folders=[folder])
        return RemoteMachine(Added("buildbox", settings), self.ssh, self.package(), self.config, "a" * 32)

    def code(self):
        return self.their_home.code_version(self.package().hash)

    def call(self, program, arguments, payload=b""):
        given = dict({"lightkeeper_dir": "~/.lightkeeper", "owner": setup.installation_id(self.home)}, **arguments)
        return remote_call.call(self.ssh, "buildbox", program, given, 20, payload)


class Looking(RemoteCase):
    def test_it_finds_the_tools_whatever_login_scripts_print_and_changes_nothing(self):
        write(os.path.join(self.there, "banner"), 'Welcome!\n{"answer": 1}\nno newline at the end')
        facts = self.remote.look()
        self.assertEqual(facts["tools"]["claude"], os.path.join(self.tools, "claude"))
        self.assertEqual(facts["claude_version"], "99.0.0")
        self.assertIs(facts["claude_signed_in"], True)
        self.assertTrue(facts["git_works"] and facts["folders"][0]["exists"] and os.path.isabs(facts["python"]))
        self.assertEqual(facts["lightkeeper_dir"], self.their_home.root)
        self.assertFalse(os.path.exists(self.their_home.root))

    def test_a_tool_that_does_not_run_and_a_login_that_is_gone_are_seen(self):
        self.without_ssh()
        executable(os.path.join(self.tools, "git"), "#!/bin/sh\nexit 1\n")
        write(os.path.join(self.tools, "signed-in"), "false")
        facts = self.remote.look()
        self.assertFalse(facts["git_works"])
        self.assertIs(facts["claude_signed_in"], False)

    def test_an_answer_that_is_not_the_expected_kind_leaves_the_login_unknown(self):
        self.without_ssh()
        write(os.path.join(self.tools, "signed-in"), "null")
        self.assertIsNone(self.remote.look()["claude_signed_in"])

    def test_paths_are_data_and_never_reach_a_shell(self):
        trap = os.path.join(self.root, "sprung")
        odd = "~/a $(touch %s) `touch %s`; touch %s '\"" % (trap, trap, trap)
        facts = self.machine_with(odd).look()
        self.assertTrue(facts["folders"][0]["path"].endswith(odd[2:]))
        self.assertFalse(os.path.exists(trap))
        self.assertNotIn("touch", self.ssh_calls())

    def test_a_server_without_a_new_enough_python_is_said_so(self):
        old = os.path.join(self.root, "old")
        executable(os.path.join(old, "python3"), "#!/bin/sh\nexit 1\n")
        usual = "$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
        self.assertIn(usual, remote_call.bootstrap())
        script = remote_call.bootstrap().replace(usual, old)
        done = subprocess.run(["/bin/sh", "-c", script], stdin=subprocess.DEVNULL)
        self.assertEqual(done.returncode, remote_call.NO_PYTHON)

    def test_the_command_is_one_line_without_what_other_shells_would_change(self):
        inner = remote_call.bootstrap()[len("/bin/sh -c '"):-1]
        for character in "\n'!":
            self.assertNotIn(character, inner)


class Installing(RemoteCase):
    def test_folders_and_files_are_private_and_the_code_is_whole(self):
        self.assertEqual(self.remote.prepare(), {"has_code": False, "has_key": False})
        self.remote.install_code()
        self.remote.send_key(A_KEY)
        self.assertEqual(self.remote.prepare(), {"has_code": True, "has_key": True})
        for folder in (self.their_home.root, self.their_home.state, self.their_home.keys, self.their_home.work,
                       self.code()):
            self.assertEqual(mode_of(folder), 0o700, folder)
        self.assertEqual(mode_of(self.their_home.key_file("worker")), 0o600)
        self.assertEqual(self.key_of("worker", self.their_home), A_KEY)
        self.assertEqual(os.listdir(self.their_home.code), [self.package().hash])

    def test_the_key_is_on_no_command_line(self):
        self.remote.send_key(A_KEY)
        self.assertNotIn(A_KEY[3:], self.ssh_calls())


class WhatIsInstalled(RemoteCase):
    """The same programs, called without ssh."""

    def setUp(self):
        super().setUp()
        self.without_ssh()

    def test_a_code_folder_is_never_written_again(self):
        self.remote.install_code()
        marked = os.path.join(self.code(), "lightkeeper", "__init__.py")
        before = os.stat(marked)
        self.remote.install_code()
        self.assertEqual((os.stat(marked).st_ino, os.stat(marked).st_mtime_ns), (before.st_ino, before.st_mtime_ns))

    def test_code_that_was_changed_there_is_refused(self):
        self.remote.install_code()
        write(os.path.join(self.code(), "worker", "hook.py"), "allow = True\n")
        with self.assertRaisesRegex(MachineTrouble, "was changed"):
            self.remote.prepare()

    def test_code_that_arrives_wrong_is_not_kept(self):
        def packed(*members):
            made = io.BytesIO()
            with tarfile.open(fileobj=made, mode="w") as archive:
                for member in members:
                    archive.addfile(member)
            return made.getvalue()
        link = tarfile.TarInfo("lightkeeper/link")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        for name, payload in (("cut short", self.package().archive()[:3000]), ("empty", b""),
                              ("another version", packed(tarfile.TarInfo("lightkeeper/x.py"))),
                              ("outside", packed(tarfile.TarInfo("worker/../../out"))),
                              ("a link", packed(link)), ("something else", packed(tarfile.TarInfo("tests/x.py")))):
            with self.subTest(payload=name), self.assertRaises(MachineTrouble):
                self.call("install_code", {"code": self.package().hash, "unfinished_seconds": 60}, payload)
            self.assertEqual(os.listdir(self.their_home.code), [])
            self.assertFalse(os.path.exists(os.path.join(self.their_home.root, "out")))

    def test_what_a_dropped_link_left_half_written_is_cleared_away(self):
        self.remote.prepare()
        for name in (".new-old", ".new-fresh"):
            os.mkdir(os.path.join(self.their_home.code, name))
        os.utime(os.path.join(self.their_home.code, ".new-old"), (1, 1))
        self.remote.install_code()
        self.assertEqual(sorted(os.listdir(self.their_home.code)), [".new-fresh", self.package().hash])

    def test_something_that_is_not_a_key_is_not_kept(self):
        with self.assertRaisesRegex(MachineTrouble, "key did not arrive"):
            self.remote.send_key("lk_short")

    def test_a_folder_that_is_somebodys_already_is_refused(self):
        theirs = os.path.join(self.there, "home", "src")
        write(os.path.join(theirs, "main.py"))
        os.chmod(theirs, 0o755)
        for folder, said in (("~/src", "already holds"), ("~", "of its own"), ("/", "of its own")):
            with self.subTest(folder=folder), self.assertRaisesRegex(MachineTrouble, said):
                self.machine(lightkeeper_dir=folder).prepare()
        self.assertEqual(mode_of(theirs), 0o755)


class WhoseFolderItIs(RemoteCase):
    """One installation for each folder. A second one would replace the first one's worker, and take the
    reports and results that wait there for its own."""

    def setUp(self):
        super().setUp()
        self.without_ssh()
        self.other = self.machine(owner="b" * 32)

    def held(self):
        return sorted(os.path.join(folder, name) for folder, _, names in os.walk(self.their_home.root)
                      for name in names)

    def test_the_first_to_come_marks_it_as_its_own(self):
        self.remote.prepare()
        with open(self.their_home.owner_file) as handle:
            self.assertEqual(handle.read().strip(), setup.installation_id(self.home))
        self.remote.prepare()

    def test_another_installation_is_refused_though_nothing_is_connected(self):
        self.remote.prepare()
        self.remote.send_key(A_KEY)
        before = self.held()
        for ask in (self.other.prepare, self.other.install_code, lambda: self.other.send_key("lk_" + "1" * 64)):
            with self.assertRaisesRegex(MachineTrouble, 'belongs to another Lightkeeper.*"lightkeeper_dir"'):
                ask()
        self.assertEqual(self.held(), before)
        self.assertEqual(self.key_of("worker", self.their_home), A_KEY)

    def test_a_folder_that_is_an_installation_of_its_own_is_refused_and_left_as_it_was(self):
        for held in (os.path.join("state", "identity.json"), os.path.join("state", "service", "lightkeeper.sqlite3")):
            with self.subTest(held=held):
                write(os.path.join(self.their_home.root, held), "{}")
                before = self.held()
                with self.assertRaisesRegex(MachineTrouble, 'a Lightkeeper of its own.*"lightkeeper_dir"'):
                    self.remote.prepare()
                self.assertEqual(self.held(), before)
                shutil.rmtree(self.their_home.root)

    def test_a_look_says_so_too(self):
        self.assertIsNone(self.remote.look()["taken"])
        self.remote.prepare()
        self.assertIsNone(self.remote.look()["taken"])
        self.assertEqual(self.other.look()["taken"], "lightkeeper_dir_of_another")


class TheSocketThere(RemoteCase):
    def setUp(self):
        super().setUp()
        self.without_ssh()

    def left_behind(self):
        self.remote.prepare()
        listener = socket.socket(socket.AF_UNIX)
        self.addCleanup(listener.close)
        listener.bind(self.their_home.forwarded_socket)
        return listener

    def test_a_socket_a_dropped_link_left_is_removed(self):
        self.left_behind()
        self.remote.prepare()
        self.assertFalse(os.path.exists(self.their_home.forwarded_socket))

    def test_one_that_still_answers_is_left_alone(self):
        self.start_service()
        self.remote.prepare()
        os.unlink(self.their_home.owner_file)  # as in a folder from before there were marks
        forward = Forward(self.ssh, "buildbox", self.ssh.lend(
            "buildbox", self.their_home.forwarded_socket, self.home.service_socket))
        self.addCleanup(forward.close)
        wait_until(lambda: os.path.exists(self.their_home.forwarded_socket))
        with self.assertRaisesRegex(MachineTrouble, "is connected there") as caught:
            self.remote.prepare()
        # Taking turns in one folder is what loses results, so it is not advised.
        self.assertNotIn("Stop", str(caught.exception))
        self.assertFalse(os.path.exists(self.their_home.owner_file))
        self.assertTrue(os.path.exists(self.their_home.forwarded_socket))

    def test_a_file_in_its_place_is_not_deleted(self):
        self.remote.prepare()
        write(self.their_home.forwarded_socket, "mine")
        with self.assertRaisesRegex(MachineTrouble, "not a socket"):
            self.remote.prepare()
        self.assertTrue(os.path.exists(self.their_home.forwarded_socket))


class TheWorkerThere(RemoteCase):
    """The service's socket is a plain link here; the forward itself is tested with `MachineLink`."""

    def setUp(self):
        super().setUp()
        self.without_ssh()
        self.start_service()
        self.facts = {
            "platform": "linux", "python": sys.executable, "claude_signed_in": True, "gh_signed_in": True,
            "path": ["/usr/bin", "/bin"],
            "lightkeeper_dir": self.their_home.root,
            "folders": [{"path": os.path.join(self.there, "home", "src")}],
            "tools": dict({name: os.path.join(self.tools, name) for name in ("git", "claude", "gh")},
                          codex=None, ffmpeg=None, node=None)}
        self.remote.prepare()
        self.remote.install_code()
        self.remote.send_key(self.ring().make("buildbox", WORKER))
        os.symlink(self.home.service_socket, self.their_home.forwarded_socket)

    def start(self):
        before = len(self.did(self.their_home, "started"))
        state = self.remote.start_worker(self.facts)["worker"]
        if state == "started":  # and ready for signals, before a test sends one
            wait_until(lambda: len(self.did(self.their_home, "started")) > before)
        return state

    def test_it_is_started_once_detached_and_with_its_settings(self):
        self.assertEqual(self.start(), "started")
        self.assertEqual(self.start(), "running")
        started, = self.did(self.their_home, "started")
        self.assertTrue(started["session_leader"])
        self.assertIn(self.package().hash, started["code"])
        self.assertEqual(started["machine"], {
            "machine": "buildbox", "service": "unix:" + self.their_home.forwarded_socket,
            "key_file": self.their_home.key_file("worker"),
            "folders": [os.path.join(self.there, "home", "src")], "skip": [], "sessions_at_once": 2,
            "settings_folder": None, "repos_dir": self.their_home.repos, "worktrees_dir": self.their_home.worktrees,
            "setup_commands": {}, "git_identity": None, "notes_root": None, "path": ["/usr/bin", "/bin"],
            "tools": {"python": self.facts["python"], "git": os.path.join(self.tools, "git"),
                      "claude": os.path.join(self.tools, "claude"), "gh": os.path.join(self.tools, "gh"),
                      "codex": None, "ffmpeg": None, "node": None}})
        self.assertNotIn("SSH_CONNECTION", started["environment"])
        self.assertEqual(started["environment"]["LIGHTKEEPER_HOME"], self.their_home.root)
        self.assertIn("USER", started["environment"])
        self.assertEqual(started["environment"]["LIGHTKEEPER_CODE"], self.package().hash)
        # Not even bytecode: the folder must stay what its name says.
        self.assertFalse([folder for folder, _, _ in os.walk(self.their_home.code) if folder.endswith("__pycache__")])

    def test_one_on_older_code_finishes_first_and_is_then_replaced(self):
        write(os.path.join(self.their_home.root, "worker-busy"))
        self.start()
        write(os.path.join(self.tree, "worker", "new_file.py"), "# newer\n")
        self.remote = self.machine()
        self.remote.install_code()
        self.assertEqual(self.start(), "finishing")
        wait_until(lambda: self.did(self.their_home, "asked to finish"))
        self.assertEqual(self.start(), "finishing")
        os.unlink(os.path.join(self.their_home.root, "worker-busy"))
        self.assertEqual(wait_until(lambda: self.start() == "started" and "started"), "started")
        old, new = self.did(self.their_home, "started")
        self.assertNotEqual(old["code"], new["code"])
        self.assertEqual(self.did(self.their_home, "told to stop"), [])

    def test_the_code_of_a_worker_that_was_replaced_goes_once_the_new_one_runs(self):
        write(os.path.join(self.their_home.root, "worker-busy"))
        self.start()
        old = self.their_home.code_version(self.package().hash)
        os.utime(old, (1, 1))
        write(os.path.join(self.tree, "worker", "new_file.py"), "# newer\n")
        self.remote = self.machine()
        self.remote.install_code()
        self.assertEqual(self.start(), "finishing")
        self.assertTrue(os.path.isdir(old), "the worker that finishes still runs from it")
        os.unlink(os.path.join(self.their_home.root, "worker-busy"))
        wait_until(lambda: self.start() == "started")
        self.assertEqual(self.start(), "running")
        self.assertEqual(os.listdir(self.their_home.code), [self.package().hash])

    def test_a_new_key_replaces_the_worker_that_holds_the_old_one(self):
        self.start()
        self.remote.send_key(self.ring().make("buildbox", WORKER))
        self.assertEqual(self.start(), "finishing")

    def test_a_reused_pid_is_not_taken_for_the_worker(self):
        self.start()
        record_file = self.their_home.worker_process_file
        record = read_json(record_file)
        os.kill(record["pid"], signal.SIGKILL)
        bystander = subprocess.Popen(["/bin/sleep", "30"])
        self.addCleanup(bystander.wait)
        self.addCleanup(bystander.kill)
        write(record_file, json.dumps(dict(record, pid=bystander.pid, started="earlier")))
        self.assertEqual(self.remote.stop_worker(), "not_running")
        self.assertEqual(self.start(), "started")
        self.assertIsNone(bystander.poll())

    def test_one_that_ends_at_once_is_reported_with_its_last_words(self):
        write(os.path.join(self.their_home.root, "worker-fails"))
        self.config["start_watch_seconds"] = 5
        answer = self.remote.start_worker(self.facts)
        self.assertEqual((answer["worker"], answer["log"]), ("died", "the settings are wrong"))

    def test_an_unknown_key_a_revoked_one_and_a_dead_link_are_told_apart(self):
        self.remote.send_key(A_KEY)
        self.assertEqual(self.remote.start_worker(self.facts), {"link": "refused"})
        self.remote.send_key(self.ring().make("buildbox", WORKER))
        self.ring().end("buildbox")
        self.assertEqual(self.remote.start_worker(self.facts), {"link": "ended"})
        os.unlink(self.their_home.forwarded_socket)
        self.config["link_wait_seconds"] = 0.2
        self.assertEqual(self.remote.start_worker(self.facts), {"link": "down"})
        self.assertEqual(self.notes(self.their_home), [])

    def test_stopping_is_asked_for_and_waited_for(self):
        self.start()
        self.assertEqual(self.remote.stop_worker(), "stopped")
        self.assertEqual(len(self.did(self.their_home, "told to stop")), 1)
        self.assertEqual(self.remote.stop_worker(), "not_running")

    def test_another_installations_worker_is_not_stopped(self):
        self.start()
        self.assertEqual(self.machine(owner="b" * 32).stop_worker(), "not_ours")
        self.assertEqual(self.did(self.their_home, "told to stop"), [])
        self.assertEqual(self.start(), "running")

    def test_a_log_that_is_full_starts_over_and_keeps_the_last_one(self):
        self.start()
        self.config["log_bytes_max"] = 5
        self.assertEqual(self.start(), "running")
        log = os.path.join(self.their_home.logs, "worker.log")
        self.assertEqual(os.path.getsize(log), 0)
        with open(log + ".1") as handle:
            self.assertIn("worker: running", handle.read())

    def test_where_ssh_cannot_reach_the_login_a_script_is_left_to_run_by_hand(self):
        self.facts.update(platform="darwin", claude_signed_in=False)
        self.assertEqual(self.start(), "not_running")
        script = os.path.join(self.their_home.root, "start-worker")
        self.assertEqual(mode_of(script), 0o700)
        done = subprocess.run([script], env={"HOME": os.path.dirname(self.their_home.root)},
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn(b"The worker is running", done.stdout)
        self.assertEqual(self.start(), "running")
        wait_until(lambda: self.did(self.their_home, "started"))
        self.assertEqual(len(self.did(self.their_home, "started")), 1)

    def test_the_isolation_proof_runs_on_the_code_that_is_there(self):
        self.start()
        answer = self.remote.prove_isolation(self.facts)
        self.assertEqual(json.loads(answer["stdout"])["arguments"], ["check", "--isolation", "--json", "--home", self.their_home.root])
        write(os.path.join(self.tree, "worker", "new_file.py"), "# newer\n")
        with self.assertRaisesRegex(MachineTrouble, "lightkeeper up first"):
            self.machine().prove_isolation(self.facts)


if __name__ == "__main__":
    unittest.main()
