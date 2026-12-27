from __future__ import annotations

import glob
import os
import re
import copy
import json
import tempfile
import unittest

from queue_service.config import CONFIG_PATH, ConfigError, load_config

SOURCE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                          "queue_service")


def source_text() -> str:
    text = ""
    for path in glob.glob(os.path.join(SOURCE_DIR, "*.py")):
        with open(path, encoding="utf-8") as handle:
            text += handle.read()
    return text


class ConfigCompletenessTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config()
        self.source = source_text()

    def test_every_error_code_raised_has_a_message(self):
        codes = set(re.findall(r'ServiceError\(\s*\d{3},\s*"([a-z_]+)"', self.source))
        self.assertTrue(codes)
        self.assertEqual(sorted(codes - set(self.config["error_messages"])), [])

    def test_every_service_event_kind_has_a_summary_template(self):
        kinds = set(re.findall(r'"((?:job|run|transcript|access|key|keys)\.[a-z_]+)"', self.source))
        self.assertTrue(kinds)
        self.assertEqual(sorted(kinds - set(self.config["event_summaries"])), [])

    def test_every_field_reason_used_exists(self):
        keys = set(re.findall(r'_(?:bad|refuse)\("[a-z_]+", "([a-z_]+)"', self.source))
        self.assertTrue(keys)
        self.assertEqual(sorted(keys - set(self.config["field_reasons"])), [])


class ConfigLoadTests(unittest.TestCase):
    def test_the_port_is_a_number_or_none_and_no_setting_names_an_address(self):
        self.assertIsNone(load_config({"port": None})["port"])
        for port in ("8747", True, 70000, -1):
            with self.subTest(port=port), self.assertRaises(ConfigError):
                load_config({"port": port})
        self.assertFalse({"host", "bind", "loopback_hosts", "address"} & set(load_config()))

    def test_a_fork_must_map_a_repo_slug_to_another_repo_slug(self):
        for forks in [{"octo/a": "--web"}, {"not a slug": "octo/a"}, {"octo/a": "octo/A"},
                      {"octo/a": None}, ["octo/a"]]:
            with self.subTest(forks=forks):
                with self.assertRaises(ConfigError):
                    load_config({"forks": forks})

    def test_forks_name_a_fork_per_repo(self):
        self.assertEqual(load_config({"forks": {"octo/demo": "forker/demo"}})["forks"]["octo/demo"], "forker/demo")

    def test_nothing_shipped_is_one_persons(self):
        config = load_config()
        self.assertEqual((config["forks"], config["machine_preference"], config["scouts"]["project_starts"],
                          config["graph"]["repos"]), ({}, [], {}, ["*"]))

    def test_triage_ships_off_and_only_a_press_lets_it_act(self):
        self.assertEqual(load_config()["triage_default_mode"], "off")
        self.assertEqual(load_config({"triage_default_mode": "shadow"})["triage_default_mode"], "shadow")
        for mode in ("act", "on", None):
            with self.subTest(mode=mode), self.assertRaises(ConfigError):
                load_config({"triage_default_mode": mode})

    def test_unknown_merge_method_is_refused(self):
        with self.assertRaises(ConfigError):
            load_config({"merge_method": "--admin"})

    def test_an_events_body_limit_too_small_for_a_full_batch_is_refused(self):
        # A batch of events that are each within the per-event limits must never be a 413.
        with self.assertRaises(ConfigError):
            load_config({"events_max_body_bytes": 262144})

    def test_a_work_branch_rule_names_a_branch_that_is_not_one_of_those_never_used(self):
        for rules in ([], {"demo": {"branch": "stage"}}, {"octo/demo": "stage"}, {"octo/demo": {"never": ["main"]}},
                      {"octo/demo": {"branch": "main", "never": ["main"]}}, {"octo/demo": {"branch": "stage", "never": "main"}},
                      {"octo/demo": {"branch": "a b"}}, {"octo/demo": {"branch": "stage", "into": "main"}}):
            with self.subTest(rules=rules), self.assertRaises(ConfigError):
                load_config({"base_branches": rules})
        rules = {"octo/demo": {"branch": "stage", "never": ["main"]}}
        self.assertEqual(load_config({"base_branches": rules})["base_branches"], rules)

    def test_looks_at_pull_requests_need_whole_times(self):
        look = load_config()["pull_request_look"]
        for changes in ({"gap_seconds": -1}, {"most": 1.5}, {"stale_after_seconds": None}):
            with self.subTest(changes=changes), self.assertRaises(ConfigError):
                load_config({"pull_request_look": dict(look, **changes)})

    def test_every_stop_has_words(self):
        with open(CONFIG_PATH) as handle:
            written = json.load(handle)
        for table, gone in (("stops", "draft"), ("words", "merge_stopped.by_hand"), ("words", "merge_stopped.conflicts.verified"),
                            ("words", "merge_stopped.other_base.session"), ("words", "merge_stopped.other_base.yourself")):
            changed = copy.deepcopy(written)
            del changed["pull_request_look" if table == "stops" else "attention"][table][gone]
            with self.subTest(gone=gone), tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, "config.json")
                with open(path, "w") as handle:
                    json.dump(changed, handle)
                with self.assertRaises(ConfigError):
                    load_config(path=path)

    def test_headless_graph_policy(self):
        for repos in ([], ["*"], ["example/one", "Example/TWO"]):
            self.assertEqual(load_config({"graph": {"repos": repos}})["graph"]["repos"], repos)
        for invalid in ("*", ["*", "org/repo"], ["org/*"], ["*", "*"], [False]):
            with self.subTest(repos=invalid), self.assertRaises(ConfigError):
                load_config({"graph": {"repos": invalid}})

    def test_prototype_defaults_match_the_spec(self):
        config = load_config()
        self.assertEqual((config["port"], config["lease_seconds"],
                          config["worker_offline_after_seconds"], config["machine_preference"],
                          config["merge_method"], config["delete_branch_on_merge"]),
                         (8747, 60, 30, [], "squash", True))


if __name__ == "__main__":
    unittest.main()
