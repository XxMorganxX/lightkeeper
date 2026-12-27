"""The owner's settings in the service: what they change, what a worker may read of them, and what the trace
says about them."""
from __future__ import annotations

import json
import os
import time
import unittest

from lightkeeper import settings as owners
from queue_service import attention
from queue_service.config import ConfigError, load_config
from queue_service.owner_settings import OwnerSettings
from tests.queue_service.support import ServiceFixture
from tests.queue_service.test_main import ServeTestCase

SECRETIVE = {
    "owner": {"direction": "Win back the bakery."},
    "service": {"port": 8755},
    "machines": {"desk": {"setup_commands": {"octo/demo": "make secret-thing"}, "folders": ["~/hidden-place"]}},
    "models": {"coding": "opus", "discussion": "haiku"},
    "isolation": {"block_commands": ["terraform"], "deny_read": ["~/finance"]},
}


def chosen(values):
    return owners.Settings(owners.check(values))


class WhatTheyChange(unittest.TestCase):
    def test_each_goes_to_its_place_and_the_rest_stays_as_shipped(self):
        shipped = load_config()
        config = load_config(settings=chosen({
            "service": {"port": None, "merge_method": "rebase"}, "machine_order": ["buildbox"],
            "projects": {"octo/demo": {"fork": "forker/demo", "scouts": {"level": "weekly", "intentions": ["security"]}}},
            "models": {"check_before_run": "sonnet", "discussion": "sonnet", "dump_sort": "opus"},
            "limits": {"dumps_per_day": 2}, "triage": {"mode": "shadow", "starts_per_day": 1},
            "verified_runs": {"repos": []}, "delivery": {"default_how": "branch"}}))
        self.assertIsNone(config["port"])
        self.assertEqual((config["merge_method"], config["machine_preference"]), ("rebase", ["buildbox"]))
        self.assertEqual(config["forks"], {"octo/demo": "forker/demo"})
        self.assertEqual(config["scouts"]["project_starts"]["octo/demo"]["level"], "weekly")
        self.assertEqual((config["preflight_model"], config["discussions"]["model"]), ("sonnet", "sonnet"))
        self.assertEqual((config["task_lake"]["models"]["sort"], config["task_lake"]["dumps_daily_max"]), ("opus", 2))
        self.assertEqual((config["triage_default_mode"], config["triage_release_daily_max"]), ("shadow", 1))
        self.assertEqual((config["graph"]["repos"], config["delivery"]["default_how"]), ([], "branch"))
        self.assertEqual(config["scouts"]["levels"], shipped["scouts"]["levels"])

    def test_without_any_the_config_is_the_shipped_one(self):
        self.assertEqual(load_config(settings=owners.Settings()), load_config())


class ForAWorker(unittest.TestCase):
    def test_a_projects_work_branch_reaches_the_service(self):
        config = load_config(settings=chosen({"projects": {"Octo/Demo": {"work_branch": {"branch": "stage", "never": ["main"]}}}}))
        self.assertEqual(config["base_branches"], {"octo/demo": {"branch": "stage", "never": ["main"]}})
        with self.assertRaises(ConfigError):
            load_config(settings=chosen({"projects": {"octo/demo": {"work_branch": {"branch": "main", "never": ["main"]}}}}))

    def setUp(self):
        self.fixture = ServiceFixture(settings=chosen(SECRETIVE))
        self.addCleanup(self.fixture.cleanup)
        self.jobs = self.fixture.jobs

    def test_it_reads_what_every_machine_works_by_and_nothing_about_a_machine_or_the_host(self):
        answer = self.jobs.owner_settings.for_worker
        self.assertEqual(answer["settings"], {
            "owner": SECRETIVE["owner"], "models": {"coding": "opus"}, "isolation": SECRETIVE["isolation"]})
        self.assertEqual(owners.from_host(json.loads(json.dumps(answer))).digest, answer["digest"])

    def test_every_heartbeat_is_answered_with_the_settings_that_count(self):
        digest = self.jobs.owner_settings.worker_digest

        def say(**more):
            return self.jobs.heartbeat(self.fixture.desk, dict({"state": "ready", "repos": []}, **more))

        self.assertEqual(say()["settings_digest"], digest)
        self.assertIsNone(self.jobs.list_workers()[0]["settings_current"])
        say(settings_digest="0" * 64)
        self.assertIs(self.jobs.list_workers()[0]["settings_current"], False)
        say(settings_digest=digest)
        self.assertIs(self.jobs.list_workers()[0]["settings_current"], True)


class InTheTrace(unittest.TestCase):
    def setUp(self):
        self.fixture = ServiceFixture()
        self.addCleanup(self.fixture.cleanup)
        self.jobs = self.fixture.jobs

    def start(self, values):
        started = OwnerSettings(chosen(values))
        started.note_start(self.jobs)
        return started

    def told(self):
        return [event for event in self.fixture.events() if event["kind"].startswith("settings.")]

    def waiting(self):
        with self.jobs.store.reading() as connection:
            return [item["kind"] for item in attention.read(connection, self.jobs.config, self.jobs.clock())["items"]]

    def test_somebody_who_never_had_any_reads_nothing_about_them(self):
        self.start({})
        self.start({})
        self.assertEqual(self.told(), [])

    def test_other_settings_are_told_once_by_the_names_of_the_keys_and_never_a_value(self):
        self.start(SECRETIVE)
        self.start(SECRETIVE)
        self.start({})
        first, second = self.told()
        self.assertIn("isolation.block_commands", first["detail"]["keys"])
        self.assertIn("machines.desk.setup_commands", first["detail"]["keys"])
        self.assertEqual((second["detail"]["keys"], second["detail"]["previous"]), ([], first["detail"]["digest"]))
        said = json.dumps(first)
        for value in ("bakery", "secret-thing", "hidden-place", "terraform", "finance", "opus", "8755"):
            self.assertNotIn(value, said)

    def test_a_file_that_went_wrong_waits_for_you_until_it_is_right(self):
        wrong = owners.SettingsError(["settings.json: models.codeing is not a setting."])
        answers = [None, wrong, wrong, None, None]

        def read():
            answer = answers.pop(0)
            if answer:
                raise answer

        watched = OwnerSettings(read=read)
        watched.note_start(self.jobs)
        watched.look(self.jobs)
        self.assertEqual(self.waiting(), [])
        watched.look(self.jobs)
        watched.look(self.jobs)
        self.assertEqual(self.waiting(), ["settings_refused"])
        self.assertEqual([event["detail"] for event in self.told()], [{"problems": 1}])
        watched.look(self.jobs)
        watched.look(self.jobs)
        self.assertEqual(self.waiting(), [])
        self.assertEqual([event["kind"] for event in self.told()], ["settings.refused", "settings.right_again"])

    def test_a_start_with_a_right_file_ends_what_the_last_one_said(self):
        with self.jobs.store.transaction() as connection:
            OwnerSettings._record(self.jobs, connection, "settings.refused", {"problems": 2}, {})
        self.assertEqual(self.waiting(), ["settings_refused"])
        self.start({})
        self.assertEqual(self.waiting(), [])


class TheRealService(ServeTestCase):
    """`serve` in a home folder that has a settings file."""

    def settings(self, values):
        os.makedirs(self.home.settings, exist_ok=True)
        with open(os.path.join(self.home.settings, "settings.json"), "w") as handle:
            handle.write(values if isinstance(values, str) else json.dumps(values))

    def test_it_runs_by_them_and_gives_a_worker_its_part(self):
        self.settings({"service": {"port": None}, "models": {"coding": "opus"}})
        self.wait_for(r"on (unix:.*)\n", self.serve())
        status, answer = self.call("unix:" + self.home.service_socket, self.worker, "GET", "/v1/settings/worker")
        self.assertEqual((status, answer["settings"]), (200, {"models": {"coding": "opus"}}))
        self.assertEqual(self.call("unix:" + self.home.service_socket, self.sender, "GET", "/v1/settings/worker"),
                         (403, "forbidden"))
        self.assertNotIn("127.0.0.1", self.log())

    def test_a_file_that_goes_wrong_while_it_runs_stops_nothing_and_waits_for_you(self):
        self.settings({"service": {"port": None}})
        process = self.serve()
        self.wait_for(r"on (unix:.*)\n", process)
        self.settings("{")

        def waiting():
            answer = self.call("unix:" + self.home.service_socket, self.sender, "GET", "/v1/attention")[1]
            return [item["kind"] for item in answer["items"]]
        for expected in (["settings_refused"], []):
            ends = time.time() + 30
            while waiting() != expected:
                self.assertLess(time.time(), ends, self.log())
                time.sleep(0.1)
            self.settings({"service": {"port": None}})
        self.assertIsNone(process.poll())

    def test_it_does_not_start_with_a_mistake_and_names_each(self):
        self.settings({"service": {"host": "0.0.0.0"}, "models": {"codeing": "opus"}})
        done = self.run_cli("serve")
        self.assertEqual(done.returncode, 2)
        self.assertIn("Lightkeeper only listens on this machine", done.stderr)
        self.assertIn("Did you mean models.coding?", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        # A key can still be taken away.
        self.assertEqual(self.keys("revoke", "cli").returncode, 0)


if __name__ == "__main__":
    unittest.main()
