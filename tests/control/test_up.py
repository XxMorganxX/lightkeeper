"""`lightkeeper up` as you run it: a process in the foreground, stopped with Ctrl-C or `down`."""

import json
import os
import signal
import subprocess
import time
import unittest
from unittest import mock

from lightkeeper.control import settings_edit
from lightkeeper.control.keys import ON_THE_HOST
from lightkeeper.control.supervisor import RESTART_NOW, RESTART_SOON, run_until_signalled
from lightkeeper.control.words import load_config
from tests.control.support import NODE, Installation, read, wait_until, write


class RunningCase(Installation):
    def setUp(self):
        super().setUp()
        self.init()
        self.kill_workers_after(self.their_home)

    def running(self, *arguments):
        process = self.up(*arguments)
        wait_until(lambda: "Running." in self.up_said() or process.poll() is not None, 20)
        self.assertIsNone(process.poll(), self.up_said())
        wait_until(lambda: self.did(self.home, "started") or "No worker" in self.up_said())
        return process

    def tracked(self):
        try:
            return json.loads(read(self.home.up_file))
        except FileNotFoundError:
            return {}

    def pids(self):
        return {name: one["pid"] for name, one in self.tracked().items()}

    def is_gone(self, pid):
        return subprocess.run(["/bin/ps", "-p", str(pid)], stdout=subprocess.DEVNULL).returncode != 0

    def change_settings(self, change):
        file = os.path.join(self.home.settings, "settings.json")
        value = json.loads(read(file))
        change(value)
        write(file, json.dumps(value))


@unittest.skipUnless(NODE, "the page's programs need node")
class Up(RunningCase):
    def test_it_starts_everything_and_ctrl_c_stops_it_all(self):
        process = self.running()
        started, = self.did(self.home, "started")
        self.assertNotIn("UNWANTED", started["environment"])
        self.assertEqual(started["machine"]["machine"], "desk")
        self.assertEqual(started["machine"]["folders"], [self.code_dir])
        self.assertEqual(started["machine"]["key_file"], self.home.key_file("worker"))
        self.assertEqual(started["machine"]["service"], "unix:" + self.home.service_socket)
        self.assertIn("service: listening", read(os.path.join(self.home.logs, "service.log")))
        pids = self.pids()
        self.assertEqual(sorted(pids), ["page", "service", "up", "worker"])

        second = self.command("up", "--no-browser")
        self.assertEqual(second[0], 1)
        self.assertIn("already running", second[2])

        process.send_signal(signal.SIGINT)
        self.assertEqual(process.wait(15), 0)
        self.assertEqual(len(self.did(self.home, "told to stop")), 1)
        self.assertTrue(all(self.is_gone(pid) for pid in pids.values()))

    def test_every_part_runs_from_its_own_copy_of_the_code_and_never_from_the_checkout(self):
        self.running()
        folder = self.home.code_version(self.package().hash)
        started, = self.did(self.home, "started")
        page, = self.notes(self.home, "serve")
        for part in (started, page):
            self.assertTrue(part["code"].startswith(folder + "/"), part["code"])
            self.assertEqual(part["environment"]["LIGHTKEEPER_CODE"], self.package().hash)
        self.assertEqual(json.loads(read(self.home.code_file)),
                         {"hash": self.package().hash, "version": self.package().version})

    def test_the_worker_is_told_where_the_settings_are_so_that_no_agent_gets_there(self):
        self.running()
        self.assertEqual(self.did(self.home, "started")[0]["machine"]["settings_folder"], self.home.settings)

    def test_old_versions_of_the_code_go_and_one_that_just_came_stays(self):
        old, new = (self.home.code_version(letter * 64) for letter in "ab")
        for folder in (old, new):
            os.makedirs(os.path.join(folder, "worker"))
        os.utime(old, (1, 1))
        self.running()
        self.assertEqual(sorted(os.listdir(self.home.code)), sorted([os.path.basename(new), self.package().hash]))

    def test_the_link_lets_its_holder_in_so_it_is_not_written_into_a_log(self):
        self.running()
        self.assertNotIn("key=once", self.up_said())
        self.assertIn("lightkeeper open", self.up_said())
        self.assertIn("http://127.0.0.1:1/enter?key=once", self.command("open", "--no-browser")[1])

    def ctrl_c_twice(self, worker_takes):
        """How long it then took to end."""
        process = self.running()
        write(os.path.join(self.home.root, "worker-stops-slowly"), str(worker_takes))
        process.send_signal(signal.SIGINT)
        wait_until(lambda: self.did(self.home, "told to stop"))
        began = time.monotonic()
        process.send_signal(signal.SIGINT)
        self.assertEqual(process.wait(20), 0)
        self.assertIn("ending its agents", self.up_said())
        return time.monotonic() - began

    def test_a_second_ctrl_c_still_lets_the_worker_end_its_agents(self):
        self.ctrl_c_twice(worker_takes=1)
        self.assertEqual(len(self.did(self.home, "ended its agents")), 1)

    def test_a_second_ctrl_c_does_not_wait_for_a_worker_that_does_not_end(self):
        # Two seconds in this config, where one Ctrl-C would wait for fifteen.
        self.assertLess(self.ctrl_c_twice(worker_takes=60), 8)
        self.assertEqual(self.did(self.home, "ended its agents"), [])

    def test_the_waits_are_longer_than_a_worker_needs_to_end_its_agents(self):
        """The worker's own numbers are in its config; launchd and systemd must wait for longer than `up`."""
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "worker", "config.json")) as handle:
            worker = json.load(handle)
        ours = load_config()
        self.assertGreater(ours["hurried_stop_seconds"]["worker"], worker["kill_grace_seconds"] + 3)
        self.assertGreater(ours["stop_seconds"]["worker"], worker["stop_wait_seconds"] + worker["kill_grace_seconds"])
        self.assertGreaterEqual(ours["autostart_stop_seconds"], sum(ours["stop_seconds"].values()))
        self.assertGreaterEqual(ours["down_wait_seconds"], sum(ours["stop_seconds"].values()))

    def test_triage_and_the_proposer_run_only_while_they_are_on(self):
        self.running()
        self.assertEqual(self.notes(self.home, "triage") + self.notes(self.home, "research"), [])
        self.tell_service("triage-mode", "shadow")
        wait_until(lambda: self.notes(self.home, "triage"))
        self.assertNotIn("research", self.pids())
        self.tell_service("triage-mode", "off")
        self.tell_service("watches", [{"id": 1}])
        wait_until(lambda: "triage" not in self.pids() and "research" in self.pids())
        self.assertNotIn("The triage stopped", self.up_said())

    def test_research_also_runs_while_the_settings_want_plans_drawn(self):
        self.running()
        self.change_settings(lambda settings: settings.update(page={"draw_plans": True}))
        wait_until(lambda: "research" in self.pids())
        self.change_settings(lambda settings: settings.pop("page"))
        wait_until(lambda: "research" not in self.pids())

    def test_a_child_that_dies_is_said_and_started_again(self):
        self.running()
        os.kill(self.pids()["worker"], signal.SIGKILL)
        wait_until(lambda: len(self.did(self.home, "started")) == 2)
        self.assertIn("The worker stopped (exit code -9)", self.up_said())

    def ends_the_page(self, before, after):
        """Kills the page when something has gone. `up` and its worker must not end for it, and the page must come back."""
        process = self.running()
        page, worker = self.pids()["page"], self.pids()["worker"]
        before()
        os.kill(page, signal.SIGKILL)
        wait_until(lambda: "The page stopped" in self.up_said())
        time.sleep(1)
        self.assertIsNone(process.poll(), self.up_said())
        after()
        wait_until(lambda: self.pids().get("page") not in (None, page), 20)
        self.assertEqual(self.pids()["worker"], worker)
        self.assertIsNone(process.poll())

    def test_a_page_whose_node_has_gone_does_not_end_the_rest(self):
        node = os.path.join(self.tools, "node")
        self.ends_the_page(lambda: os.rename(node, node + "-away"), lambda: os.rename(node + "-away", node))
        self.assertIn("The page could not be started again", self.up_said())

    def test_logs_that_somebody_cleared_away_do_not_end_it(self):
        self.ends_the_page(lambda: [os.unlink(os.path.join(self.home.logs, name)) for name in os.listdir(self.home.logs)],
                           lambda: None)

    def test_a_record_that_cannot_be_written_does_not_end_it(self):
        self.addCleanup(os.chmod, self.home.state, 0o700)
        process = self.running()
        worker = self.pids()["worker"]
        os.chmod(self.home.state, 0o500)
        os.kill(self.pids()["page"], signal.SIGKILL)
        wait_until(lambda: "The page stopped" in self.up_said())
        time.sleep(1.5)
        self.assertIsNone(process.poll(), self.up_said())
        self.assertFalse(self.is_gone(worker))

    def test_the_next_up_ends_what_a_killed_one_left_behind(self):
        first = self.running()
        left = self.pids()
        first.kill()
        first.wait()
        self.running()
        self.assertIn("left behind: page, service, worker", self.up_said())
        self.assertTrue(self.is_gone(left["service"]) and self.is_gone(left["worker"]))

    def test_a_machine_is_connected_when_it_is_added_and_let_go_when_it_is_removed(self):
        process = self.running()
        self.assertEqual(self.command("machine", "add", "buildbox", "--ssh", "buildbox", "--dir", "~/src")[0], 0)
        wait_until(lambda: "buildbox: connected, worker running" in self.up_said(), 30)
        self.assertIn("forward-buildbox", self.pids())
        code, out, err = self.command("machine", "remove", "buildbox")
        self.assertEqual(code, 0, out + err)
        self.assertIn("buildbox: its worker stopped", out)
        wait_until(lambda: "forward-buildbox" not in self.pids())
        self.assertEqual(self.service_keys()["buildbox-worker"]["state"], "revoked")
        self.assertNotIn("buildbox-worker-2", self.service_keys())
        self.assertEqual(settings_edit.added_machines(self.settings()), {})
        self.assertNotIn("Your settings changed", self.up_said())
        self.assertEqual(self.command("down"), (0, "Stopped.\n", ""))
        self.assertEqual(process.wait(10), 0)

    def test_a_machine_that_holds_work_is_not_removed_without_a_word(self):
        self.running()
        self.add_machine()
        self.tell_service("jobs", [{"id": "jb_1", "machine": "buildbox", "status": "in_review"},
                                   {"id": "jb_2", "machine": "desk", "status": "in_review"},
                                   {"id": "jb_3", "machine": "buildbox", "status": "merged"}])
        code, _, err = self.command("machine", "remove", "buildbox")
        self.assertEqual(code, 1)
        self.assertIn("jb_1 (in_review)", err)
        self.assertNotIn("jb_2", err)
        self.assertNotIn("jb_3", err)
        self.assertIn("buildbox", settings_edit.added_machines(self.settings()))
        self.assertEqual(self.command("machine", "remove", "buildbox", "--anyway")[0], 0)

    def test_a_service_that_cannot_start_ends_it_with_its_last_words(self):
        write(os.path.join(self.home.root, "service-fails"))
        process = self.up()
        self.assertEqual(process.wait(15), 1)
        self.assertIn("the database is broken", self.up_said())

    def test_without_what_a_worker_needs_the_page_still_comes_up(self):
        os.unlink(os.path.join(self.tools, "claude"))
        self.config["tool_folders"] = [self.tools]
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            self.running()
        self.assertIn("claude was not found", self.up_said())
        self.assertIn("No worker was started", self.up_said())
        self.assertEqual(self.notes(self.home), [])
        self.assertTrue(self.notes(self.home, "serve"))
        self.assertIn("To see why: lightkeeper check", self.command("status")[1])
        said = "".join(self.command("check", "--isolation")[1:])
        self.assertNotIn("lightkeeper up first", said)  # it is up: what is lacking is the worker
        self.assertIn("The worker on this machine has not started", said)

    def test_without_node_the_rest_runs(self):
        os.unlink(os.path.join(self.tools, "node"))
        self.config["tool_folders"] = [self.tools]
        # Not the system's folders: on many Linux systems Node is in /usr/bin.
        with mock.patch.dict(os.environ, {"PATH": self.tools}):
            self.running()
        self.assertIn("Node", self.up_said())
        self.assertEqual(sorted(self.pids()), ["service", "up", "worker"])

    def test_keys_the_service_lost_are_made_again(self):
        write(os.path.join(self.home.service_state, "keys.json"), "[]")
        self.running()
        self.assertEqual(sorted(self.service_keys()), sorted("desk-" + holder.file for holder in ON_THE_HOST))

    def test_status_says_what_runs_and_what_the_service_knows(self):
        code, out, err = self.command("status")
        self.assertEqual(code, 1)
        self.assertIn("desk: not running", out)
        self.running()
        self.tell_service("workers", [{"machine": "desk", "online": True, "repos": ["octo/demo"], "last_seen": 1, "about": {"repo_facts": [
            {"repo": "octo/demo", "path": "/code/demo", "ways": ["branch"], "problem": None},
            {"repo": "octo/lib", "path": "/code/lib", "ways": [], "problem": "It has submodules."}]}},
                                      {"machine": "buildbox", "online": False, "repos": [], "last_seen": 1}])
        self.tell_service("jobs", [{"id": "jb_1", "status": "held"}, {"id": "jb_2", "status": "held"}])
        code, out, err = self.command("status")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("desk: running, the host, version", out)
        self.assertIn("page, service, worker", out)
        self.assertIn("desk: online; 1 repository: octo/demo", out)
        self.assertIn("desk: no job can run in /code/lib. It has submodules.", out)
        self.assertNotIn("/code/demo", out)
        self.assertRegex(out, "buildbox: not connected since .*; no repository found yet")
        self.assertIn("jobs: 2 held", out)


@unittest.skipUnless(NODE, "the page's programs need node")
class FollowingChanges(RunningCase):
    def starts(self, part):
        """How often the page or a pass was started."""
        return len(read(os.path.join(self.home.root, part + ".jsonl")).splitlines())

    def test_a_change_starts_again_what_it_concerns_and_nothing_else(self):
        self.running()
        write(os.path.join(self.home.root, "worker-busy"))
        before = self.pids()
        self.change_settings(lambda value: value.update(page={"port": 8799}))
        wait_until(lambda: self.starts("serve") == 2)
        wait_until(lambda: self.pids()["page"] != before["page"])
        self.assertEqual({name: self.pids()[name] for name in ("service", "worker")}, {name: before[name] for name in ("service", "worker")})

        # What a worker asks the service for is no reason to touch the worker here: it starts again by itself.
        self.change_settings(lambda value: value.update(models={"coding": "opus"}))
        wait_until(lambda: self.pids()["service"] != before["service"])
        self.assertEqual(self.pids()["worker"], before["worker"])
        self.assertEqual(self.did(self.home, "asked to finish"), [])

        # What `up` gives it is, once it has finished.
        self.change_settings(lambda value: value["machines"]["desk"].update(skip=["private"]))
        wait_until(lambda: self.did(self.home, "asked to finish"))
        self.assertEqual(len(self.did(self.home, "started")), 1)
        os.unlink(os.path.join(self.home.root, "worker-busy"))
        _, new = wait_until(lambda: len(self.did(self.home, "started")) == 2 and self.did(self.home, "started"), 20)
        self.assertEqual(new["machine"]["skip"], ["private"])
        self.assertEqual(self.did(self.home, "told to stop"), [])

    def test_an_added_machine_is_followed_without_a_word_about_the_parts_here(self):
        self.running()
        self.add_machine()
        wait_until(lambda: "buildbox: " in self.up_said())
        self.change_settings(lambda value: value["machines"].pop("buildbox"))
        wait_until(lambda: "forward-buildbox" not in self.pids())
        self.assertNotIn("Your settings changed", self.up_said())

    def test_settings_that_are_wrong_change_nothing_and_are_said(self):
        process = self.running()
        self.change_settings(lambda value: value.update(sesions=3))
        wait_until(lambda: "sesions" in self.up_said())
        self.assertNotIn("\\n", self.up_said())
        self.assertIsNone(process.poll())
        self.assertEqual(len(self.did(self.home, "started")), 1)

    def test_a_restart_runs_the_new_code_and_lets_the_worker_finish_first(self):
        process = self.running()
        write(os.path.join(self.home.root, "worker-busy"))
        write(os.path.join(self.tree, "worker", "new_file.py"), "# newer\n")
        code, out, _ = self.command("restart")
        self.assertEqual(code, 0)
        self.assertIn("once the agents here have finished", out)
        self.assertTrue(self.did(self.home, "asked to finish"))
        self.assertEqual(self.did(self.home, "told to stop"), [])
        os.unlink(os.path.join(self.home.root, "worker-busy"))
        old, new = wait_until(lambda: len(self.did(self.home, "started")) == 2 and self.did(self.home, "started"), 20)
        self.assertIn(self.package().hash, new["code"])
        self.assertNotEqual(old["code"], new["code"])
        # The same process, so launchd or systemd notices nothing.
        self.assertIsNone(process.poll())
        self.assertEqual(self.pids()["up"], process.pid)

    def test_a_restart_now_does_not_wait(self):
        self.running()
        write(os.path.join(self.home.root, "worker-busy"))
        self.config["down_wait_seconds"] = 20
        self.assertEqual(self.command("restart", "--now")[:2], (0, "Restarted. To see that each machine takes work: lightkeeper status\n"))
        self.assertEqual(self.did(self.home, "asked to finish"), [])
        self.assertEqual(len(self.did(self.home, "told to stop")), 1)

    def test_a_restart_that_waits_can_still_be_stopped(self):
        process = self.running()
        write(os.path.join(self.home.root, "worker-busy"))
        self.command("restart")
        self.assertEqual(self.command("down")[0], 0)
        self.assertEqual(process.wait(5), 0)
        self.assertEqual(len(self.did(self.home, "started")), 1)

    def test_init_says_that_a_running_up_goes_by_what_it_changed(self):
        self.running()
        other = os.path.join(self.root, "other-code")
        os.mkdir(other)
        code, out, _ = self.command("init", other)
        self.assertEqual(code, 0)
        self.assertIn("goes by what you changed", out)
        self.assertNotIn("Start it with", out)


class Signals(unittest.TestCase):
    class Asked:
        def __init__(self, *numbers):
            self.numbers, self.asked = numbers, []

        def stop(self):
            self.asked.append("stop")

        def restart(self, number):
            self.asked.append(number)

        def run(self):
            for number in self.numbers:
                os.kill(os.getpid(), number)
            return False

    def test_each_signal_does_its_own_thing(self):
        asked = self.Asked(signal.SIGTERM, RESTART_SOON, RESTART_NOW, signal.SIGINT)
        run_until_signalled(asked)
        self.assertEqual(asked.asked, ["stop", RESTART_SOON, RESTART_NOW, "stop"])

    def test_under_nohup_a_closed_terminal_does_not_stop_it(self):
        asked, earlier = self.Asked(signal.SIGHUP, signal.SIGTERM), signal.signal(signal.SIGHUP, signal.SIG_IGN)
        try:
            run_until_signalled(asked)
            self.assertEqual(asked.asked, ["stop"])
            self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
        finally:
            signal.signal(signal.SIGHUP, earlier)


if __name__ == "__main__":
    unittest.main()
