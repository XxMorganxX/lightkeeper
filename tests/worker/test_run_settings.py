"""The generated settings file: the whole configuration of a run, and policy.json, the hook's rules."""

from __future__ import annotations

import json
import os
import shlex
from unittest import mock

from tests.worker.helpers import MachineTestCase
from worker import run_settings
from worker.config import MachineConfig
from worker.run_folder import RunFolder
from worker.run_settings import SettingsError, build_settings, machine_places, settings_fingerprint, write_run_files

READ = ["Read", "Glob", "Grep"]
NOTES = {"name": "notes", "tools": ["search"], "hide_tools": ["write"]}


class SettingsTestCase(MachineTestCase):
    def setUp(self):
        super().setUp()
        self.worktree = os.path.join(self.places.work_dir, "jb 1", "worktree")
        self.run_dir = os.path.join(self.places.state_dir, "runs", "jb 1")

    def build(self, config=None, places=None, worktree=None, **more):
        return build_settings(config or self.config, places or self.places, worktree or self.worktree, self.run_dir, **more)

    def denied(self, **more):
        settings = self.build(**more)
        return settings["sandbox"]["filesystem"]["denyRead"], settings["permissions"]["deny"]


class WorkSettingsTests(SettingsTestCase):
    def test_the_sandbox_is_on_and_nothing_runs_without_it(self):
        sandbox = self.build()["sandbox"]
        self.assertIs(sandbox["enabled"], True)
        self.assertIs(sandbox["failIfUnavailable"], True)
        self.assertIs(sandbox["allowUnsandboxedCommands"], False)

    def test_only_the_listed_hosts_are_reachable(self):
        self.assertEqual(self.build()["sandbox"]["network"],
                         {"allowedDomains": self.config["allowed_domains"], "strictAllowlist": True})
        self.assertNotIn("api.github.com", self.config["allowed_domains"])

    def test_nothing_about_an_agent_is_added_to_commits_and_nothing_is_kept_or_published(self):
        settings = self.build()
        self.assertEqual(settings["attribution"], {"commit": "", "pr": ""})
        self.assertIs(settings["autoMemoryEnabled"], False)
        self.assertIs(settings["enableArtifact"], False)

    def test_lightkeepers_own_files_and_the_code_folders_are_closed(self):
        paths, rules = self.denied()
        for path in (self.places.state_dir, self.places.key_dir, self.places.code_dirs[0], str(self.root / "lk-state")):
            self.assertIn(path, paths)
            for rule in ("Read(/%s)", "Read(/%s/**)", "Edit(/%s/**)"):
                self.assertIn(rule % path, rules)

    def test_the_places_of_credentials_on_both_systems_are_closed(self):
        paths, rules = self.denied()
        for path in ("~/.ssh", "~/.config/gh", "~/.git-credentials", "~/.gitconfig", "~/.config/git/config", "~/.npmrc",
                     "~/.aws", "~/.docker", "~/.claude/.credentials.json", "~/.claude.json", "~/.claude/skills", "~/.codex",
                     "~/Library/Keychains", "~/.local/share/keyrings", "~/.zsh_history"):
            self.assertIn(path, paths)
            self.assertIn("Read(%s/**)" % path, rules)

    def test_every_file_the_global_git_config_takes_in_is_closed(self):
        self.write("user/.gitconfig", '[include]\n\tpath = more/work.inc\n[includeIf "gitdir:~/elsewhere/"]\n\tpath = ~/other.inc\n')
        self.write("user/more/work.inc", "[include]\n\tpath = deeper.inc\n")
        self.write("user/more/deeper.inc", '[http]\n\textraHeader = "Authorization: x"\n')
        self.write("user/other.inc", "")
        paths, _ = self.denied()
        for name in ("more/work.inc", "more/deeper.inc", "other.inc"):
            self.assertIn(os.path.join(self.user_home, name), paths)

    def test_a_global_git_config_that_cannot_be_read_stops_the_run(self):
        self.write("user/.gitconfig", "[broken\n")
        with self.assertRaises(SettingsError):
            self.build()

    def test_the_inboxes_of_your_other_claude_sessions_are_closed_and_no_message_gets_in(self):
        paths, _ = self.denied()
        self.assertIn(self.inboxes, paths)
        self.assertEqual(self.build()["crossSessionInbound"], "refuse")

    def test_the_shell_gets_the_runs_own_caches_and_no_other_folder(self):
        filesystem = self.build()["sandbox"]["filesystem"]
        self.assertEqual((filesystem["allowRead"], filesystem["allowWrite"]), ([self.worktree + ".caches"], [self.worktree + ".caches"]))
        self.assertNotIn("allowWrite", self.build(tools=READ)["sandbox"]["filesystem"])

    def test_the_settings_folder_is_closed_wherever_it_is(self):
        machine = MachineConfig("http://127.0.0.1:1", self.folder("user", "lk", "keys") + "/worker.env", "/repos", {}, "/wt",
                                folders=["/code"], settings_folder="/srv/my-settings")
        self.assertEqual(machine_places(self.config, machine, "/state").code_dirs, ("/code", "/srv/my-settings"))

    def test_a_link_is_closed_at_both_ends(self):
        os.symlink(self.folder("elsewhere"), os.path.join(self.user_home, ".aws"))
        paths, _ = self.denied()
        self.assertIn("~/.aws", paths)
        self.assertIn(str(self.root / "elsewhere"), paths)

    def test_the_git_pointer_and_the_agents_own_settings_are_unwritable(self):
        settings = self.build()
        protected = [self.worktree + "/.git", self.worktree + "/.claude"]
        self.assertEqual(settings["sandbox"]["filesystem"]["denyWrite"], protected + ["~/.npm/_logs"])
        for path in protected:
            self.assertIn("Edit(/%s/**)" % path, settings["permissions"]["deny"])

    def test_each_worktree_of_a_fix_is_protected_like_a_runs_own(self):
        inner = self.worktree + "/1-demo"
        self.assertIn(inner + "/.git", self.build(inner_worktrees=[inner])["sandbox"]["filesystem"]["denyWrite"])

    def test_file_tools_are_kept_inside_the_working_directory(self):
        permissions = self.build()["permissions"]
        self.assertIs(permissions["blockReadsOutsideWorkingDirectories"], True)
        self.assertIs(permissions["blockWritesOutsideWorkingDirectories"], True)
        self.assertEqual(permissions["allow"], ["Bash", "Read", "Edit", "Write", "Glob", "Grep"])
        self.assertNotIn("additionalDirectories", permissions)

    def test_the_limits_in_force_are_the_ones_it_was_given(self):
        config = self.config_with(allowed_domains=[], denied_read_paths=["~/finance"])
        settings = self.build(config=config)
        self.assertEqual(settings["sandbox"]["network"]["allowedDomains"], [])
        self.assertIn("~/finance", settings["sandbox"]["filesystem"]["denyRead"])


class ReadSettingsTests(SettingsTestCase):
    """A research run's settings (SPEC, Research, plans and checks), and every other session that only reads."""

    def test_a_reading_session_has_its_three_tools_and_no_network(self):
        settings = self.build(tools=READ)
        self.assertEqual(settings["permissions"]["allow"], READ)
        self.assertEqual(settings["sandbox"]["network"], {"allowedDomains": [], "strictAllowlist": True})
        self.assertIs(settings["permissions"]["blockReadsOutsideWorkingDirectories"], True)

    def test_the_reading_folder_is_opened_to_its_file_tools(self):
        settings = self.build(tools=READ, extra_read_dirs=["/some/copy"])
        self.assertEqual(settings["permissions"]["additionalDirectories"], ["/some/copy"])

    def test_a_tool_that_is_on_no_list_is_refused(self):
        with self.assertRaises(SettingsError):
            self.build(tools=["Read", "WebFetch"])


class PlacesThatCannotWorkTests(SettingsTestCase):
    """Found end to end: a denied folder that held the worktree made every read fail, with only `denied by
    your permission settings` to go by."""

    def test_a_worktree_in_a_folder_of_ours(self):
        for name in ("state_dir", "key_dir", "code_dirs"):
            value = self.places.work_dir if name != "code_dirs" else (self.places.work_dir,)
            with self.subTest(name=name), self.assertRaises(SettingsError):
                self.build(places=self.places._replace(**{name: value}))
        with self.assertRaises(SettingsError):
            self.build(config=self.config_with(own_folders=[str(self.root)]))

    def test_a_worktree_reached_by_a_link_out_of_a_denied_folder(self):
        os.symlink(self.folder("user", ".aws", "tree"), str(self.root / "link"))
        with self.assertRaises(SettingsError):
            self.build(worktree=str(self.root / "link"))

    def test_a_clone_or_a_further_folder_in_a_denied_one(self):
        inside = os.path.join(self.places.state_dir, "clone")
        for more in ({"readable_paths": [inside]}, {"extra_read_dirs": [inside]}, {"inner_worktrees": [inside]}):
            with self.subTest(more=more), self.assertRaises(SettingsError):
                self.build(**more)

    def test_a_path_that_a_rule_would_read_as_a_pattern(self):
        # Claude Code does not close the home folder to the shell when the session's folder has one.
        for name in ("a*b", "a[1]", "a?"):
            with self.subTest(name=name), self.assertRaises(SettingsError):
                self.build(worktree=os.path.join(self.places.work_dir, name))
        with self.assertRaises(SettingsError):
            self.build(places=self.places._replace(code_dirs=("/code [old]",)))


class HookSettingsTests(SettingsTestCase):
    def test_every_event_runs_this_packages_hook_for_this_run(self):
        hooks = self.build()["hooks"]
        self.assertEqual(sorted(hooks), ["Notification", "PreToolUse", "SessionEnd", "SessionStart", "Stop", "StopFailure"])
        for event, entries in hooks.items():
            hook = entries[0]["hooks"][0]
            words = shlex.split(hook["command"].split(" || ")[0])
            self.assertEqual(words, [self.config["hook_python"], "-I", "-S", run_settings.HOOK_ENTRY,
                                     "--run-dir", self.run_dir, "--event", event, "--deadline", "20"])
            self.assertEqual(hook["type"], "command")

    def test_a_check_of_a_tool_call_refuses_when_it_fails_or_runs_out_of_time(self):
        entry = self.build()["hooks"]["PreToolUse"][0]
        self.assertEqual(entry["matcher"], "")
        self.assertTrue(entry["hooks"][0]["command"].endswith(" || exit 2"))
        self.assertEqual(entry["hooks"][0]["onFailure"], "block")

    def test_it_gives_up_by_itself_before_claude_code_gives_up_on_it(self):
        self.assertLess(self.config["hook_deadline_seconds"], self.config["hook_timeout_seconds"])

    def test_the_other_events_never_hold_a_session_up(self):
        for event, entries in self.build(notes=NOTES)["hooks"].items():
            if event != "PreToolUse":
                self.assertNotIn("exit 2", entries[0]["hooks"][0]["command"])
                self.assertNotIn("onFailure", entries[0]["hooks"][0])

    def test_a_notes_server_brings_its_named_tools_and_the_record_of_its_answers(self):
        settings = self.build(notes=NOTES)
        self.assertIn("mcp__notes__search", settings["permissions"]["allow"])
        self.assertIn("mcp__notes__write", settings["permissions"]["deny"])
        for event in ("PostToolUse", "PostToolUseFailure"):
            self.assertEqual(settings["hooks"][event][0]["matcher"], "mcp__notes__.*")


class RunFilesTests(SettingsTestCase):
    def folder_with(self, **changes):
        folder = RunFolder(self.run_dir)
        folder.create()
        folder.write_meta(dict({"job_id": "jb_0123456789ab", "round": 0, "kind": "code", "worktree": self.worktree,
                                "read_roots": [], "outbox_path": "/o"}, **changes))
        return folder

    def test_the_hook_gets_the_rules_in_force_and_the_session_its_notes_server(self):
        config = self.config_with(work_tools=["Read"])
        folder = self.folder_with()
        write_run_files(folder, config, {"a": 1}, NOTES)
        self.assertEqual(folder.read_policy(), json.loads(json.dumps({key: config[key] for key in run_settings.HOOK_KEYS})))
        self.assertEqual(folder.read_policy()["work_tools"], ["Read"])
        self.assertEqual(folder.read_meta()["notes"], {"name": "notes", "tools": ["search"]})
        self.assertEqual(json.loads(folder.settings_path.read_text()), {"a": 1})
        for path in (folder.policy_path, folder.settings_path):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        write_run_files(folder, config, {})
        self.assertIsNone(folder.read_meta()["notes"])

    def test_every_rule_of_the_hook_is_one_the_proof_covers(self):
        self.assertEqual(set(run_settings.HOOK_KEYS) - set(self.config.isolation), set())

    def test_a_run_that_does_not_say_what_it_is_is_refused_before_it_starts(self):
        folder = self.folder_with()
        folder.write_meta({"job_id": "jb_0123456789ab", "round": 0, "worktree": self.worktree})
        with self.assertRaisesRegex(SettingsError, "kind, read_roots, outbox_path"):
            write_run_files(folder, self.config, {})


class FingerprintTests(SettingsTestCase):
    def test_it_is_the_same_until_a_limit_changes(self):
        first = settings_fingerprint(self.config)
        self.assertEqual(settings_fingerprint(self.config), first)
        self.assertEqual(settings_fingerprint(self.config_with(poll_seconds=99, work_order_template="x")), first)
        self.assertNotEqual(settings_fingerprint(self.config_with(allowed_domains=[])), first)

    def test_a_change_to_the_code_behind_the_rules_changes_it(self):
        first = settings_fingerprint(self.config)
        copy = self.folder("worker")
        for name in run_settings.ISOLATION_CODE:
            with open(os.path.join(run_settings.WORKER_DIR, name)) as handle:
                self.write("worker/" + name, handle.read())
        with mock.patch.object(run_settings, "WORKER_DIR", copy):
            self.assertEqual(settings_fingerprint(self.config), first)
            self.write("worker/policy.py", "# other rules\n")
            self.assertNotEqual(settings_fingerprint(self.config), first)
