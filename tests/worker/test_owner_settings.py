"""The owner's settings in a worker: which sessions their words reach, that they can only tighten what agents may do,
and that this holds in the files of a session itself."""

from __future__ import annotations

import json
import os
import random

from lightkeeper import settings as owners
from lightkeeper.common.paths import Home
from tests.worker.helpers import TempDirTestCase
from worker import owner_settings, run_settings
from worker.config import load_worker_config
from worker.owner_settings import NotUsable, OwnerSettings
from worker.run_folder import RunFolder

DIRECTION = "Win back the {bakery}."
ABOUT = "Reads code at breakfast."
RULES = {name: {"append": "Rule for %s, with a {brace}." % name} for name in ("coding", "research", "scouts", "discussion", "film")}


def chosen(values):
    return owners.Settings(owners.check(values))


class ConfigTestCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.home = Home(str(self.root / "lk"))

    def config(self, own=None, host=None):
        return OwnerSettings(chosen(own or {}), None if host is None else chosen(host)).config(self.home)


class WhoReadsTheWords(ConfigTestCase):
    """What a session writes may be published only if it codes. So nothing private goes there."""

    def places(self, config, words):
        found = set()

        def look(value, path):
            if isinstance(value, dict):
                for name, below in value.items():
                    look(below, path + (name,))
            elif isinstance(value, str) and words in value:
                found.add(".".join(path))
        look({name: value for name, value in config.values.items() if name not in ("owner_about", "owner_direction")}, ())
        return found

    def test_the_direction_reaches_scouts_alone_and_about_you_only_what_stays_in_the_app(self):
        config = self.config(host={"owner": {"direction": DIRECTION, "about": ABOUT}})
        self.assertEqual(self.places(config, "Win back the"), {"scout_system_template"})
        self.assertEqual(self.places(config, ABOUT),
                         {"film_prompt", "film_plan_prompt", "discussions.system",
                          "task_lake.system.sort", "task_lake.system.research", "task_lake.system.survey"})
        self.assertIn(DIRECTION, config["scout_system_template"].format(system_prompt="x", tasks_max=1))

    def test_each_rule_is_added_after_the_app_s_own_words_where_it_belongs(self):
        shipped, config = self.config(), self.config(host={"prompts": RULES})
        expected = {
            "coding": {"work_order_template", "feedback_template", "fix_work_order_template"},
            "research": {"research_work_order_template"}, "scouts": {"scout_system_template", "scout_look_template"},
            "discussion": {"discussions.system"}, "film": {"film_prompt", "film_plan_prompt"}}
        for name, places in expected.items():
            self.assertEqual(self.places(config, "Rule for %s," % name), places)
        for name in ("work_order_template", "feedback_template", "research_work_order_template"):
            self.assertTrue(config[name].startswith(shipped[name].rstrip("\n")), name)
            self.assertIn("They never widen what you may do.", config[name])
        order = config["work_order_template"].format(worktree="/w", title="T", prompt="P", branch="b")
        self.assertIn("Rule for coding, with a {brace}.", order)

    def test_without_any_every_prompt_reads_as_it_is_shipped(self):
        config = self.config()
        shipped = load_worker_config()
        self.assertEqual({key: value for key, value in config.values.items() if key != "own_folders"},
                         {key: value for key, value in shipped.values.items() if key != "own_folders"})
        for mark in ("{owner_about}", "{owner_direction}"):
            self.assertNotIn(mark, json.dumps(config.values))


class OnlyTighter(ConfigTestCase):
    HOST = {"isolation": {"deny_read": ["~/finance"], "block_commands": ["terraform"], "allow_domains": ["pypi.org", "github.com"],
                          "secret_names": ["*.vault"]}, "models": {"coding": "opus"}, "limits": {"turn_minutes": 90}}
    OWN = {"isolation": {"deny_read": ["~/diary"], "block_subcommands": {"npm": ["run deploy"]}, "allow_domains": ["pypi.org"],
                         "ci_paths": ["deploy/"], "sandbox_tools": ["Read", "Edit", "Bash"]},
           "models": {"coding": "haiku"}, "owner": {"direction": "Mine."}}

    def test_a_joined_machine_keeps_the_strictest_of_all_and_leaves_the_rest_to_the_host(self):
        config = self.config(own=self.OWN, host=self.HOST)
        self.assertLessEqual({"~/finance", "~/diary"}, set(config["denied_read_paths"]))
        self.assertEqual(config["allowed_domains"], ["pypi.org"])
        self.assertIn("terraform", config["bash_blocklist"]["commands"])
        self.assertIn("run deploy", config["bash_blocklist"]["subcommands"]["npm"])
        self.assertEqual(set(config["work_tools"]), {"Read", "Edit", "Bash"})
        self.assertIn("deploy/", config["ci_protected_paths"])
        self.assertIn("*.vault", config["source_secret_names"])
        self.assertEqual((config["model"], config["turn_timeout_seconds"]), ("opus", 5400))
        self.assertNotIn("Mine.", config["scout_system_template"])

    def test_they_reach_the_files_that_a_session_is_held_by(self):
        config = self.config(own=self.OWN, host=self.HOST)
        folder = RunFolder(self.root / "run")
        folder.create()
        folder.write_meta({"job_id": "jb_0123456789ab", "round": 0, "kind": "code", "read_roots": [],
                           "worktree": os.path.join(self.home.work, "w"), "outbox_path": "/o"})
        places = run_settings.Places(self.home.worker_state, self.home.keys, self.home.work, ())
        settings = run_settings.build_settings(config, places, os.path.join(self.home.work, "w"), str(folder.path))
        run_settings.write_run_files(folder, config, settings)
        written, policy = json.loads(folder.settings_path.read_text()), json.loads(folder.policy_path.read_text())
        self.assertEqual(written["sandbox"]["network"]["allowedDomains"], ["pypi.org"])
        self.assertLessEqual({"~/finance", "~/diary"}, set(written["sandbox"]["filesystem"]["denyRead"]))
        self.assertEqual(set(written["permissions"]["allow"]), {"Read", "Edit", "Bash"})
        self.assertIn("terraform", policy["bash_blocklist"]["commands"])
        self.assertEqual(set(policy["work_tools"]), {"Read", "Edit", "Bash"})

    def test_a_looser_value_stops_the_worker_whoever_asks_for_it(self):
        looser = {"isolation": {"allow_domains": ["example.com"]}}
        with self.assertRaises(NotUsable) as own:
            self.config(own=looser)
        with self.assertRaises(NotUsable) as host:
            self.config(host=looser)
        self.assertEqual((own.exception.reason, host.exception.reason), ("own", "host"))
        self.assertIn("example.com", str(host.exception))

    def test_a_mistake_in_the_code_that_lays_them_on_is_still_seen(self):
        """The second check shares nothing with the first."""
        class Broken(OwnerSettings):
            def lay_over(self, shipped):
                real, owners.apply = owners.apply, lambda part, values, *_: dict(values, **changes)
                try:
                    return super().lay_over(shipped)
                finally:
                    owners.apply = real

        shipped = load_worker_config()
        for changes in ({"allowed_domains": shipped["allowed_domains"] + ["example.com"]}, {"denied_read_paths": []},
                        {"ci_protected_paths": []}, {"source_secret_names": ["x"]}, {"bash_max_nesting": 99},
                        {"answer_tool": "Bash"}):
            with self.subTest(changes=list(changes)), self.assertRaises(NotUsable):
                Broken(host=chosen({})).config(self.home)

    def test_whatever_is_set_no_session_may_do_more_than_the_app_ships(self):
        shipped = load_worker_config()
        choose = random.Random(7)
        for _ in range(60):
            def some(names):
                return choose.sample(names, choose.randint(0, len(names)))

            def layer():
                return {"isolation": {"deny_read": some(["~/a", "~/b", "/srv/c"]), "block_commands": some(["terraform", "zip"]),
                                      "allow_domains": choose.choice([None, some(shipped["allowed_domains"])]),
                                      "sandbox_tools": ["Read"] + some([t for t in shipped["work_tools"] if t != "Read"]),
                                      "secret_names": some(["*.vault"]), "ci_paths": some(["deploy/"])}}
            config = self.config(own=layer(), host=layer())
            self.assertEqual(owners.looser(shipped.values, config.values), [])


class ClosedFolders(ConfigTestCase):
    def test_the_state_and_the_settings_are_closed_wherever_they_are(self):
        settings = str(self.root / "my-settings")
        os.makedirs(settings)
        with open(os.path.join(settings, "settings.json"), "w") as handle:
            handle.write('{"version": 1}')
        os.makedirs(self.home.state)
        owners.remember_folder(self.home, settings)
        config = OwnerSettings(owner_settings.read_own(self.home)).config(self.home)
        places = run_settings.Places(self.home.worker_state, self.home.keys, self.home.work, ())
        denied = run_settings.denied_read_paths(config, places)
        for folder in (self.home.state, self.home.settings, os.path.realpath(settings)):
            self.assertIn(folder, denied)
        self.assertNotIn(self.home.work, denied)


class Remembered(ConfigTestCase):
    def setUp(self):
        super().setUp()
        os.makedirs(self.home.worker_state)
        self.told = []

    def start(self, own=None, host=None):
        answer = OwnerSettings(chosen(own or {}), owners.from_host(owners.for_worker(chosen(host or {}))))
        owner_settings.remember(self.home, answer, lambda kind, job, **detail: self.told.append((kind, detail)))
        return answer

    def test_the_trace_hears_of_each_change_once_with_names_and_no_values(self):
        self.start()
        self.start()
        self.assertEqual(self.told, [])
        host = {"owner": {"direction": DIRECTION}, "isolation": {"deny_read": ["~/finance"]}}
        self.start(host=host)
        self.start(host=host)
        self.start(host=host, own={"isolation": {"block_commands": ["terraform"]}})
        self.assertEqual([kind for kind, _ in self.told], ["worker.settings_applied"] * 2)
        self.assertEqual(self.told[0][1]["keys"], ["owner.direction", "isolation.deny_read"])
        self.assertEqual(self.told[1][1]["own_keys"], ["isolation.block_commands"])
        for value in ("bakery", "finance", "terraform"):
            self.assertNotIn(value, json.dumps(self.told))

    def test_the_isolation_check_finds_what_the_host_sent_last(self):
        self.assertIsNone(owner_settings.last_from_host(self.home))
        answer = self.start(host={"isolation": {"block_commands": ["terraform"]}})
        kept = owner_settings.last_from_host(self.home)
        self.assertEqual((kept.values, kept.digest), (answer.host.values, answer.host.digest))
        with open(owner_settings._file(self.home), "w") as handle:
            handle.write("[")
        self.assertIsNone(owner_settings.last_from_host(self.home))
