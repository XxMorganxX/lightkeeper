"""Worker config, the per-machine config, the key file, and the environments children get."""

from __future__ import annotations

import json
import os
import subprocess
import unittest
from pathlib import Path

from tests.worker.helpers import TempDirTestCase
from worker import config, graph_runner

KEY = "lk_" + "ab" * 32
from worker.config import load_worker_config
from worker import config as worker_config


class GraphTextTests(unittest.TestCase):
    def test_prompts_ask_only_for_what_a_run_can_do_and_prove(self):
        config = load_worker_config()
        self.assertIn("Edit and Write tools, not with a heredoc", config["work_order_template"])
        self.assertIn("Before merging, run <command>", config["scout_system_template"])
        self.assertNotIn("cannot install", config["scout_system_template"])
        lake = json.loads((Path(worker_config.__file__).with_name("task_lake.json")).read_text())
        self.assertIn("Before merging, run <command>", lake["system"]["research"])
        self.assertIn("at least one shared check, at most ten", config["graph_instructions"]["research"])
        self.assertIn("On a repair pass", config["graph_instructions"]["implement"])

    def test_every_step_of_a_checked_run_has_its_words(self):
        texts = config.load_worker_config()["graph_instructions"]
        self.assertEqual(set(texts), set().union(*graph_runner.NODES.values()))
        self.assertTrue(all(text.strip() for text in texts.values()))


class KeyFileTests(TempDirTestCase):
    def test_a_key_file_that_cannot_be_used_is_a_config_error_that_holds_no_key(self):
        path = self.root / "worker.env"
        path.write_text("LIGHTKEEPER_KEY=%s\n" % KEY)
        os.chmod(str(path), 0o600)
        self.assertEqual(config.read_key(path), KEY)
        os.chmod(str(path), 0o644)
        with self.assertRaises(config.ConfigError) as raised:
            config.read_key(path)
        self.assertIn("600", str(raised.exception))
        self.assertNotIn(KEY, str(raised.exception))


class MachineConfigTests(TempDirTestCase):
    def write(self, **overrides):
        values = {
            "service": "unix:/srv/lk/queue.sock",
            "key_file": str(self.root / "worker.env"),
            "repos_dir": str(self.root / "repos"),
            "worktrees_dir": str(self.root / "worktrees"),
        }
        values.update(overrides)
        (self.root / "machine.json").write_text(json.dumps(values))

    def test_a_machine_may_say_how_many_things_it_does_at_once(self):
        self.write()
        self.assertIsNone(config.load_machine_config(self.root).sessions_at_once)
        self.write(sessions_at_once=5)
        self.assertEqual(config.load_machine_config(self.root).sessions_at_once, 5)
        for wrong in (0, 1001, "3", True, 2.5):
            with self.subTest(wrong=wrong), self.assertRaises(config.ConfigError):
                self.write(sessions_at_once=wrong)
                config.load_machine_config(self.root)

    def test_the_worker_and_the_service_agree_on_the_most(self):
        service = Path(config.__file__).resolve().parent.parent / "queue_service" / "config.json"
        self.assertEqual(json.loads(service.read_text())["sessions_at_once_max"], config.SESSIONS_AT_ONCE_MAX)
        self.assertLessEqual(config.load_worker_config()["sessions_at_once"], config.SESSIONS_AT_ONCE_MAX)
        # It refuses a heartbeat with more repos, and a machine that is refused gets no work at all.
        said = json.loads(service.read_text())
        self.assertEqual({said["limits"]["repos_per_heartbeat_max"], said["worker_about"]["repos_max"]},
                         {config.load_worker_config()["discovery"]["repos_max"]})

    def test_loads_a_valid_machine_config(self):
        self.write(setup_commands={"octo/demo": "make deps"})
        machine = config.load_machine_config(self.root)
        self.assertEqual((machine.repos_dir, machine.folders, machine.skip, machine.settings_folder),
                         (str(self.root / "repos"), None, [], None))
        self.assertEqual(machine.setup_commands, {"octo/demo": "make deps"})

    def test_setup_commands_are_optional(self):
        self.write()
        self.assertEqual(config.load_machine_config(self.root).setup_commands, {})

    def test_the_service_is_only_ever_on_this_machine(self):
        for service in ("unix:/srv/lk/queue.sock", "http://127.0.0.1:8747"):
            self.write(service=service)
            self.assertEqual(config.load_machine_config(self.root).service, service)
        for service in ("http://desk.example.com:8747", "https://desk.example.com", "https://127.0.0.1:8747", None):
            self.write(service=service)
            with self.subTest(service=service), self.assertRaises(config.ConfigError):
                config.load_machine_config(self.root)

    def test_what_to_skip_is_a_list_of_names(self):
        self.write(skip=["old-stuff"], settings_folder=str(self.root / "settings"))
        machine = config.load_machine_config(self.root)
        self.assertEqual((machine.skip, machine.settings_folder), (["old-stuff"], str(self.root / "settings")))
        for wrong in ("old-stuff", [1]):
            self.write(skip=wrong)
            with self.subTest(wrong=wrong), self.assertRaises(config.ConfigError):
                config.load_machine_config(self.root)

    def test_a_git_identity_is_optional_and_read_when_given(self):
        self.write()
        self.assertIsNone(config.load_machine_config(self.root).git_identity)
        self.write(git_identity={"name": "the owner", "email": "m@example.com"})
        self.assertEqual(config.load_machine_config(self.root).git_identity, {"name": "the owner", "email": "m@example.com"})

    def test_a_malformed_git_identity_is_refused(self):
        for identity in [{"name": "the owner"}, {"name": "", "email": "m@e"}, {"name": "M\nx", "email": "m@e"},
                         {"name": "M", "email": "<m@e>"}, "the owner"]:
            with self.subTest(identity=identity):
                self.write(git_identity=identity)
                with self.assertRaises(config.ConfigError):
                    config.load_machine_config(self.root)

    def test_relative_paths_are_refused(self):
        self.write(worktrees_dir="worktrees")
        with self.assertRaises(config.ConfigError):
            config.load_machine_config(self.root)


class FoldersTests(TempDirTestCase):
    def test_no_folder_is_shipped(self):
        self.assertEqual(config.load_worker_config()["folders"], [])


class ChildEnvironmentTests(TempDirTestCase):
    def test_only_allowlisted_variables_reach_the_run(self):
        worker_config = config.load_worker_config()
        source = {"HOME": "/Users/x", "USER": "x", "LIGHTKEEPER_KEY": KEY, "AWS_SECRET": "s",
                  "PATH": "/evil", "TMPDIR": "/tmp/x"}
        environment = config.child_environment(worker_config, source)
        self.assertNotIn("LIGHTKEEPER_KEY", environment)
        self.assertNotIn("AWS_SECRET", environment)
        self.assertEqual(environment["HOME"], "/Users/x")
        self.assertEqual(environment["GIT_TERMINAL_PROMPT"], "0")

    def test_a_sessions_shell_is_told_to_forget_the_inbox_key_and_a_setup_commands_is_not(self):
        worker_config = config.load_worker_config()
        with open(config.session_environment(worker_config, {})["CLAUDE_ENV_FILE"]) as handle:
            script = handle.read()
        done = subprocess.run(["/bin/sh", "-c", script + "\nenv"], capture_output=True, text=True,
                              env={"CLAUDE_CODE_MESSAGING_SOCKET": "/s", "CLAUDE_CODE_MESSAGING_TOKEN": "t"})
        self.assertNotIn("MESSAGING", done.stdout)
        self.assertNotIn("CLAUDE_ENV_FILE", config.child_environment(worker_config, {}))

    def test_path_is_set_from_config_not_inherited(self):
        worker_config = config.load_worker_config()
        environment = config.child_environment(worker_config, {"HOME": "/Users/x", "PATH": "/evil"})
        self.assertNotIn("/evil", environment["PATH"])
        self.assertIn("/usr/bin", environment["PATH"].split(":"))
        self.assertIn("/Users/x/.local/bin", environment["PATH"].split(":"))

    def test_git_environment_drops_variables_that_could_redirect_git(self):
        environment = config.git_environment({"GIT_DIR": "/elsewhere", "GIT_WORK_TREE": "/w", "HOME": "/h"})
        self.assertNotIn("GIT_DIR", environment)
        self.assertNotIn("GIT_WORK_TREE", environment)
        self.assertEqual(environment["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(environment["HOME"], "/h")


    def test_only_a_session_has_the_global_git_config_closed(self):
        worker_config = config.load_worker_config()
        source = {"HOME": "/Users/x"}
        self.assertEqual(config.session_environment(worker_config, source),
                         dict(config.child_environment(worker_config, source), GIT_CONFIG_GLOBAL="/dev/null",
                              CLAUDE_ENV_FILE=str(config.SESSION_SHELL_PATH)))
        self.assertNotIn("GIT_CONFIG_GLOBAL", config.child_environment(worker_config, source))


class EffectiveSettingsTests(TempDirTestCase):
    """A person's settings are laid over the shipped values, and may only tighten a limit."""

    def load(self, change):
        def apply(values):
            change(values)
            return values
        return config.load_worker_config(apply=apply)

    def test_a_tighter_limit_is_in_force(self):
        def tighten(values):
            values["denied_read_paths"].append("~/finance")
            values["bash_blocklist"]["commands"].append("terraform")
            values["bash_blocklist"]["subcommands"]["terraform"] = ["apply"]
            values["bash_blocklist"]["subcommands"]["git"].append("clone")
            values["allowed_domains"] = ["pypi.org"]
            values["work_tools"].remove("Bash")
        in_force = self.load(tighten)
        self.assertIn("~/finance", in_force.isolation["denied_read_paths"])
        self.assertEqual(in_force["allowed_domains"], ["pypi.org"])

    def test_a_looser_limit_is_refused_whatever_it_is(self):
        looser = {
            "allowed_domains": lambda values: values["allowed_domains"].append("example.com"),
            "denied_read_paths": lambda values: values["denied_read_paths"].remove("~/.ssh"),
            "bash_blocklist": lambda values: values["bash_blocklist"]["subcommands"].pop("git"),
            "work_tools": lambda values: values["work_tools"].append("WebFetch"),
            "protected_names": lambda values: values["protected_names"].clear(),
            "session_environment": lambda values: values["session_environment"].clear(),
            "hook_deadline_seconds": lambda values: values.update(hook_deadline_seconds=300),
            "policy_messages": lambda values: values.pop("policy_messages"),
        }
        for key, change in looser.items():
            with self.subTest(key=key), self.assertRaisesRegex(config.ConfigError, key):
                self.load(change)

    def test_a_limit_has_one_place(self):
        path = self.root / "config.json"
        path.write_text(json.dumps(dict(config.load_worker_config().values, allowed_domains=["example.com"])))
        with self.assertRaisesRegex(config.ConfigError, "both"):
            config.load_worker_config(path)


class NotesRootTests(MachineConfigTests):
    def test_notes_root_is_optional(self):
        self.write()
        self.assertIsNone(config.load_machine_config(self.root).notes_root)

    def test_notes_root_is_read_as_an_absolute_path(self):
        self.write(notes_root=str(self.root / "notes"))
        self.assertEqual(config.load_machine_config(self.root).notes_root, str(self.root / "notes"))

    def test_a_relative_notes_root_is_refused(self):
        self.write(notes_root="notes")
        with self.assertRaises(config.ConfigError):
            config.load_machine_config(self.root)


class ResearchConfigTests(TempDirTestCase):
    """The research keys are checked on load: a config that would widen a research run, or
    whose report schema no longer matches the service's report, refuses to load."""

    @staticmethod
    def own_values():
        """What config.json holds: without the limits, which are isolation.json's."""
        shipped = config.load_worker_config()
        return {key: value for key, value in shipped.values.items() if key not in shipped.isolation}

    def load_with(self, **changes):
        values = self.own_values()
        values.update(changes)
        path = self.root / "config.json"
        path.write_text(json.dumps(values))
        return config.load_worker_config(path)

    def test_the_shipped_config_loads(self):
        self.assertEqual(config.load_worker_config()["read_tools"], ["Read", "Glob", "Grep"])

    def test_a_research_tool_that_can_write_or_run_is_refused(self):
        for tool in ("Bash", "Edit", "Write", "WebFetch"):
            with self.subTest(tool=tool):
                values = dict(config.load_worker_config().values, read_tools=["Read", tool])
                with self.assertRaises(config.ConfigError):
                    config.check_isolation_config(values)

    def test_a_schema_whose_fields_differ_from_the_report_is_refused(self):
        schema = json.loads(json.dumps(config.load_worker_config()["research_report_schema"]))
        schema["properties"]["extra"] = {"type": "string"}
        with self.assertRaises(config.ConfigError):
            self.load_with(research_report_schema=schema)
        schema = json.loads(json.dumps(config.load_worker_config()["research_report_schema"]))
        del schema["properties"]["blocks"]["items"]["properties"]["risk"]
        with self.assertRaises(config.ConfigError):
            self.load_with(research_report_schema=schema)

    def test_the_shipped_schema_carries_the_verdict_reason_and_blast_radius(self):
        schema = config.load_worker_config()["research_report_schema"]
        self.assertEqual(schema["properties"]["verdict"]["enum"], ["consolidate", "decline"])
        self.assertEqual(schema["properties"]["reason"]["type"], "string")
        # A declined report has no blocks; the service checks that a consolidation has one.
        self.assertEqual(schema["properties"]["blocks"].get("minItems", 0), 0)
        blast = schema["properties"]["blocks"]["items"]["properties"]["blast_radius"]
        self.assertEqual(blast["properties"]["level"]["enum"], ["narrow", "moderate", "broad"])
        self.assertIn("why", blast["required"])

    def test_the_shipped_schema_carries_a_plan_and_a_block_todo_within_the_services_limits(self):
        schema = config.load_worker_config()["research_report_schema"]
        plan, block = schema["properties"]["todo"], schema["properties"]["blocks"]["items"]["properties"]["todo"]
        # A decline has no to-do, so only the service can require one for a plan.
        self.assertEqual((plan.get("minItems", 0), plan["maxItems"], plan["items"]["maxLength"]), (0, 12, 160))
        self.assertEqual((block["minItems"], block["maxItems"], block["items"]["maxLength"]), (1, 8, 120))

    def test_a_schema_without_the_verdict_or_blast_radius_is_refused(self):
        for path in (("verdict",), ("reason",), ("todo",), ("blocks", "items", "properties", "todo"),
                     ("blocks", "items", "properties", "blast_radius"),
                     ("blocks", "items", "properties", "blast_radius", "properties", "why")):
            with self.subTest(path=path):
                schema = json.loads(json.dumps(config.load_worker_config()["research_report_schema"]))
                node = schema["properties"]
                for key in path[:-1]:
                    node = node[key]
                del node[path[-1]]
                with self.assertRaises(config.ConfigError):
                    self.load_with(research_report_schema=schema)

    def test_a_verdict_or_level_outside_the_contract_is_refused(self):
        schema = json.loads(json.dumps(config.load_worker_config()["research_report_schema"]))
        schema["properties"]["verdict"]["enum"].append("maybe")
        with self.assertRaises(config.ConfigError):
            self.load_with(research_report_schema=schema)
        schema = json.loads(json.dumps(config.load_worker_config()["research_report_schema"]))
        schema["properties"]["blocks"]["items"]["properties"]["blast_radius"]["properties"]["level"]["enum"] = ["tiny"]
        with self.assertRaises(config.ConfigError):
            self.load_with(research_report_schema=schema)

    def test_the_research_work_order_explains_declining_blast_radius_and_touches(self):
        template = config.load_worker_config()["research_work_order_template"]
        for phrase in ("ONE proposed set", "No, these should not be done together", "decline", "blast_radius",
                       "touches", "stand alone", "todo"):
            self.assertIn(phrase, template)

    def test_a_missing_research_key_is_refused(self):
        values = self.own_values()
        del values["research_model"]
        path = self.root / "config.json"
        path.write_text(json.dumps(values))
        with self.assertRaises(config.ConfigError):
            config.load_worker_config(path)

    def test_a_research_timeout_that_is_not_positive_is_refused(self):
        with self.assertRaises(config.ConfigError):
            self.load_with(research_turn_timeout_seconds=0)


class WhoReadsTests(TempDirTestCase):
    """What the owner says of themselves goes only where the answer stays in the app (docs/settings.md)."""
    ABOUT, DIRECTION = "Reads {braces} at breakfast.", "Reliable first, {new} later."

    def prompts(self, **changes):
        values = config.load_worker_config(apply=lambda shipped: dict(shipped, **changes)).values
        about = [values["film_prompt"].format(**values["film_limits"]), values["film_plan_prompt"].format(**values["film_limits"]),
                 values["discussions"]["system"], values["task_lake"]["system"]["survey"]]
        return values, about, values["scout_system_template"].format(system_prompt="", tasks_max=1)

    def test_it_is_in_the_prompts_that_are_for_it(self):
        _, about, scout = self.prompts(owner_about=self.ABOUT, owner_direction=self.DIRECTION)
        for prompt in about:
            self.assertIn(self.ABOUT, prompt)
        self.assertIn(self.DIRECTION, scout)

    def test_it_is_in_no_other(self):
        values, _, _ = self.prompts(owner_about=self.ABOUT, owner_direction=self.DIRECTION)
        holds = {key for key, value in values.items() if any(
            words in json.dumps(value) for words in ("at breakfast", "Reliable first", "{owner_"))}
        self.assertEqual(holds, {"owner_about", "owner_direction", "film_prompt", "film_plan_prompt", "discussions", "task_lake",
                                 "scout_system_template"})

    def test_without_a_direction_a_scout_judges_by_the_repository(self):
        self.assertIn("wrote down no direction", self.prompts()[2])


class PromptTests(unittest.TestCase):
    def test_the_work_orders_say_what_a_blocker_is_and_what_it_does(self):
        # The service makes a run with any blocker partial (tests/queue_service/test_execution_graph.py).
        values = config.load_worker_config()
        for key in ("work_order_template", "feedback_template", "check_feedback_template"):
            if key in values.values:
                self.assertIn("any blocker makes the run partial", values[key], key)
                self.assertIn("is not a blocker: put it in explanation", values[key], key)
                self.assertNotIn("fails the run", values[key], key)
