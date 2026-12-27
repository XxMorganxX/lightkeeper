"""The hook: Claude Code runs it outside the sandbox for every tool call and session event.

PreToolUse decides allow (exit 0) or deny (exit 2, reason on stderr, a tool.denied event)
and fails closed. The other events are recorded and always exit 0."""

from __future__ import annotations

import json
import shutil
import subprocess
import time

from tests.worker.helpers import TempDirTestCase, test_config
from worker import hook, run_settings
from worker.outbox import Outbox
from worker.run_folder import RunFolder

NOTES = {"name": "notes", "tools": ["search"]}
SESSION = "00000000-0000-4000-8000-000000000001"


class ReduceTests(TempDirTestCase):
    """Payload reduction."""

    COMMON = {"session_id": SESSION, "transcript_path": "/t/%s.jsonl" % SESSION, "cwd": "/w"}

    def reduce(self, payload, limit=2000):
        return hook.reduce_payload(dict(self.COMMON, **payload), now_ns=1794272815786123000, summary_max_chars=limit)

    def test_stop_carries_the_last_assistant_message_and_pending_counts(self):
        record = self.reduce({"hook_event_name": "Stop", "last_assistant_message": "done", "permission_mode": "dontAsk",
                              "background_tasks": [{"id": "a"}], "session_crons": []})
        self.assertEqual(record["summary"], "done")
        self.assertEqual(record["detail"], {"permission_mode": "dontAsk", "background_tasks": 1, "session_crons": 0})
        self.assertEqual(record["transcript_path"], "/t/%s.jsonl" % SESSION)

    def test_stop_failure_carries_the_error(self):
        record = self.reduce({"hook_event_name": "StopFailure", "error": "authentication_failed",
                              "last_assistant_message": "Login expired"})
        self.assertEqual(record["detail"], {"error": "authentication_failed"})

    def test_notification_carries_its_text_and_type(self):
        record = self.reduce({"hook_event_name": "Notification", "message": "waiting", "notification_type": "idle_prompt"})
        self.assertEqual((record["summary"], record["detail"]), ("waiting", {"notification_type": "idle_prompt"}))

    def test_session_start_and_end_carry_source_and_reason(self):
        self.assertEqual(self.reduce({"hook_event_name": "SessionStart", "source": "resume"})["detail"], {"source": "resume"})
        self.assertEqual(self.reduce({"hook_event_name": "SessionEnd", "reason": "other"})["detail"], {"reason": "other"})

    def test_a_long_summary_is_cut(self):
        record = self.reduce({"hook_event_name": "Stop", "last_assistant_message": "x" * 50}, limit=10)
        self.assertEqual(record["summary"], "x" * 10 + "…")

    def test_fields_of_the_wrong_type_do_not_raise(self):
        record = self.reduce({"hook_event_name": "Stop", "last_assistant_message": None, "background_tasks": None})
        self.assertEqual((record["summary"], record["detail"]["background_tasks"]), ("", 0))

    def test_an_event_that_is_not_recorded_gives_none(self):
        self.assertIsNone(self.reduce({"hook_event_name": "UserPromptSubmit"}))


class FakeEvents:
    def __init__(self, sent):
        self.sent = sent

    def post_events(self, events):
        self.sent.extend(events)
        return {"results": [{"id": event["id"], "status": "accepted"} for event in events]}


class HookProcessTestCase(TempDirTestCase):
    """The hook as Claude Code runs it: the generated command, through a shell, with the
    worktree as cwd."""

    def setUp(self):
        super().setUp()
        self.config = test_config(self.root)
        self.worktree = self.root / "worktrees" / "jb_0123456789ab-1"
        self.worktree.mkdir(parents=True)
        self.state_dir = self.root / "state"
        self.folder = RunFolder.for_job(self.state_dir, "jb_0123456789ab", 1)
        self.folder.create()
        self.outbox_path = self.state_dir / "outbox.jsonl"
        self.folder.write_meta({"job_id": "jb_0123456789ab", "attempt": 1, "round": 0, "kind": "code", "read_roots": [],
                                "worktree": str(self.worktree), "outbox_path": str(self.outbox_path)})
        run_settings.write_run_files(self.folder, self.config, {}, NOTES)

    def run_hook(self, event, payload, raw=None, run_dir=None, cwd=None, command=None):
        command = command or run_settings.hook_command(self.config, str(run_dir or self.folder.path), event)
        data = raw if raw is not None else json.dumps(payload).encode()
        return subprocess.run(command, shell=True, input=data, capture_output=True,
                              cwd=str(cwd or self.worktree), env={"PATH": "/usr/bin:/bin", "HOME": str(self.root)},
                              timeout=30)

    def pre_tool(self, tool_name, tool_input):
        return {"session_id": SESSION, "transcript_path": "/t", "cwd": str(self.worktree),
                "permission_mode": "dontAsk", "hook_event_name": "PreToolUse",
                "tool_name": tool_name, "tool_input": tool_input, "tool_use_id": "toolu_1"}

    def outbox_events(self):
        return Outbox(self.outbox_path).pending()


class HookProcessTests(HookProcessTestCase):
    def test_an_allowed_call_exits_0_silently_and_records_nothing(self):
        done = self.run_hook("PreToolUse", self.pre_tool("Read", {"file_path": "README.md"}))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b"", b""))
        self.assertEqual(self.outbox_events(), [])

    def test_a_denied_call_exits_2_with_the_reason_on_stderr_and_a_tool_denied_event(self):
        done = self.run_hook("PreToolUse", self.pre_tool("Bash", {"command": "git push origin HEAD", "description": "d"}))
        self.assertEqual(done.returncode, 2)
        self.assertIn(b"not allowed", done.stderr)
        events = self.outbox_events()
        self.assertEqual([e["kind"] for e in events], ["tool.denied"])
        self.assertEqual(events[0]["job_id"], "jb_0123456789ab")
        self.assertEqual(events[0]["detail"]["tool_name"], "Bash")
        self.assertEqual(events[0]["detail"]["input"], "git push origin HEAD")
        self.assertEqual(events[0]["detail"]["source"], "hook")

    def test_a_refusal_is_traced_whatever_characters_the_command_holds(self):
        # The marks that Python, but not JSON lines, takes for the end of a line; and half of a pair, no text at all.
        for mark in ("\u2028", "\u2029", "\u0085", "\x0b", "\x1c", "\ud800"):
            with self.subTest(mark=ascii(mark)):
                done = self.run_hook("PreToolUse", self.pre_tool("Bash", {"command": "git push evil HEAD #" + mark}))
                self.assertEqual(done.returncode, 2)
                self.assertEqual(self.folder.hook_records(0)[-1]["event"], "PreToolUseDenied")
                sent = []
                Outbox(self.outbox_path).flush(FakeEvents(sent), 10)
                self.assertEqual([event["kind"] for event in sent], ["tool.denied"])
                self.assertIn("git push evil HEAD #", sent[0]["detail"]["input"])

    def test_a_denied_call_is_also_noted_in_the_run_folder_by_its_tool_use_id(self):
        self.run_hook("PreToolUse", self.pre_tool("Bash", {"command": "gh auth token"}))
        records = self.folder.hook_records(0)
        self.assertEqual([(r["event"], r["tool_use_id"]) for r in records], [("PreToolUseDenied", "toolu_1")])

    def test_an_allowed_call_leaves_no_record_in_the_run_folder(self):
        self.run_hook("PreToolUse", self.pre_tool("Read", {"file_path": "README.md"}))
        self.assertEqual(self.folder.hook_records(), [])

    def test_session_start_and_end_get_a_readable_summary(self):
        self.run_hook("SessionStart", {"session_id": SESSION, "hook_event_name": "SessionStart", "source": "startup"})
        self.run_hook("SessionEnd", {"session_id": SESSION, "hook_event_name": "SessionEnd", "reason": "other"})
        summaries = [e["summary"] for e in self.outbox_events()]
        self.assertEqual(summaries, ["Session started (startup) for round 0", "Session ended (other)"])

    def test_unreadable_json_on_pre_tool_use_is_denied(self):
        done = self.run_hook("PreToolUse", None, raw=b"{not json")
        self.assertEqual(done.returncode, 2)

    def test_a_refusal_that_cannot_be_traced_is_still_a_refusal(self):
        self.folder.update_meta(outbox_path=str(self.root / "none" / "x" / "outbox.jsonl"))
        (self.root / "none").write_text("a file where a folder should be\n")
        self.assertEqual(self.run_hook("PreToolUse", self.pre_tool("Bash", {"command": "gh"})).returncode, 2)
        self.assertIn("could not record", self.folder.hook_errors_path.read_text())

    def test_a_run_that_does_not_say_what_it_is_gets_nothing(self):
        whole = self.folder.read_meta()
        for key in ("kind", "worktree", "read_roots", "notes"):
            with self.subTest(key=key):
                self.folder.write_meta({name: value for name, value in whole.items() if name != key})
                self.assertEqual(self.run_hook("PreToolUse", self.pre_tool("Read", {"file_path": "README.md"})).returncode, 2)

    def test_the_rules_are_the_runs_own_and_without_them_every_call_is_refused(self):
        read = self.pre_tool("Read", {"file_path": "README.md"})
        rules = self.folder.read_policy()
        rules["work_tools"].remove("Read")
        self.folder.write_json(self.folder.policy_path, rules)
        self.assertEqual(self.run_hook("PreToolUse", read).returncode, 2)
        for text in ("{}", "{broken", "[]"):
            self.folder.policy_path.write_text(text)
            self.assertEqual(self.run_hook("PreToolUse", read).returncode, 2)
        self.folder.policy_path.unlink()
        done = self.run_hook("PreToolUse", read)
        self.assertEqual((done.returncode, b"safety check failed" in done.stderr), (2, True))
        self.assertEqual([event["kind"] for event in self.outbox_events()], ["tool.denied"] * 5)

    def test_a_check_that_takes_too_long_denies_before_claude_code_gives_up_on_it(self):
        command = run_settings.hook_command(test_config(self.root, hook_deadline_seconds=1), str(self.folder.path), "PreToolUse")
        began = time.monotonic()
        process = subprocess.Popen(command, shell=True, stdin=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(self.worktree))
        self.assertEqual(process.wait(timeout=20), 2)  # its input never ended
        self.assertLess(time.monotonic() - began, 10)
        self.assertIn(b"safety check failed", process.stderr.read())
        process.stdin.close()
        process.stderr.close()
        self.assertEqual([event["kind"] for event in self.outbox_events()], ["tool.denied"])

    def test_a_package_that_cannot_be_imported_denies_a_call_and_passes_over_an_event(self):
        alone = self.root / "alone" / "worker" / "hook_entry.py"
        alone.parent.mkdir(parents=True)
        shutil.copy(run_settings.HOOK_ENTRY, str(alone))
        for event, code in (("PreToolUse", 2), ("Stop", 0), ("PostToolUse", 0)):
            command = run_settings.hook_command(self.config, str(self.folder.path), event)
            done = self.run_hook(event, None, raw=b"{}", command=command.replace(run_settings.HOOK_ENTRY, str(alone)))
            self.assertEqual(done.returncode, code, event)

    def test_a_missing_run_folder_on_pre_tool_use_is_denied(self):
        done = self.run_hook("PreToolUse", self.pre_tool("Read", {"file_path": "README.md"}),
                             run_dir=self.root / "no-such-run")
        self.assertEqual(done.returncode, 2)

    def test_a_payload_claiming_pre_tool_use_under_another_event_flag_is_still_checked(self):
        done = self.run_hook("Stop", self.pre_tool("Bash", {"command": "gh auth token", "description": "d"}))
        self.assertEqual(done.returncode, 2)

    def test_a_python_that_cannot_start_still_denies(self):
        config = test_config(self.root, hook_python=str(self.root / "no-python"))
        command = run_settings.hook_command(config, str(self.folder.path), "PreToolUse")
        done = subprocess.run(command, shell=True, input=b"{}", capture_output=True, cwd=str(self.worktree))
        self.assertEqual(done.returncode, 2)

    def test_code_planted_in_the_worktree_does_not_run_in_the_hook(self):
        # The hook runs outside the sandbox with cwd = the worktree. `python -m worker`
        # would import a planted worker/ package or json.py from there.
        marker = self.root / "planted-code-ran"
        (self.worktree / "worker").mkdir()
        for name in ("worker/__init__.py", "worker/__main__.py", "worker/hook.py", "json.py", "os.py",
                     "signal.py"):
            (self.worktree / name).write_text("open(%r, 'w').write('x')\n" % str(marker))
        done = self.run_hook("PreToolUse", self.pre_tool("Read", {"file_path": "README.md"}))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(marker.exists())

    def test_stop_is_recorded_in_the_run_folder_and_the_outbox_and_exits_0(self):
        payload = {"session_id": SESSION, "transcript_path": "/p/%s.jsonl" % SESSION, "cwd": str(self.worktree),
                   "hook_event_name": "Stop", "stop_hook_active": False, "last_assistant_message": "All done.",
                   "background_tasks": [], "session_crons": []}
        done = self.run_hook("Stop", payload)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b"", b""))
        records = self.folder.hook_records(0)
        self.assertEqual([r["event"] for r in records], ["Stop"])
        self.assertEqual(records[0]["transcript_path"], "/p/%s.jsonl" % SESSION)
        events = self.outbox_events()
        self.assertEqual([e["kind"] for e in events], ["session.Stop"])
        self.assertEqual(events[0]["summary"], "The turn stopped")
        self.assertEqual(events[0]["detail"]["round"], 0)

    def test_records_carry_the_current_round(self):
        self.folder.update_meta(round=2)
        self.run_hook("SessionStart", {"session_id": SESSION, "hook_event_name": "SessionStart", "source": "resume"})
        self.assertEqual([r["round"] for r in self.folder.hook_records()], [2])

    def test_an_observational_hook_with_garbage_input_still_exits_0(self):
        done = self.run_hook("Stop", None, raw=b"\xff\xfe garbage")
        self.assertEqual((done.returncode, done.stdout), (0, b""))

    def test_an_observational_hook_with_no_run_folder_exits_0(self):
        done = self.run_hook("SessionEnd", {"session_id": SESSION, "hook_event_name": "SessionEnd"},
                             run_dir=self.root / "missing")
        self.assertEqual(done.returncode, 0)


class ResearchHookTests(HookProcessTestCase):
    """A research run's meta carries its kind and read roots; the hook applies the research
    policy from them."""

    def setUp(self):
        super().setUp()
        self.reading = self.root / "worktrees" / "jb_0123456789ab-1-reading"
        (self.reading / "notes").mkdir(parents=True)
        (self.reading / "notes" / "1-a.md").write_text("a\n")
        self.folder.update_meta(kind="research", read_roots=[str(self.reading)])

    def test_reading_a_note_in_the_reading_folder_is_allowed(self):
        done = self.run_hook("PreToolUse", self.pre_tool("Read", {"file_path": str(self.reading / "notes" / "1-a.md")}))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_bash_and_write_are_refused_and_traced(self):
        for tool, tool_input in (("Bash", {"command": "ls"}), ("Write", {"file_path": "x", "content": "y"})):
            done = self.run_hook("PreToolUse", self.pre_tool(tool, tool_input))
            self.assertEqual(done.returncode, 2)
            self.assertIn(b"may only read", done.stderr)
        self.assertEqual([e["kind"] for e in self.outbox_events()], ["tool.denied", "tool.denied"])

    def test_an_unknown_kind_in_the_meta_is_refused(self):
        self.folder.update_meta(kind="other")
        done = self.run_hook("PreToolUse", self.pre_tool("Read", {"file_path": "README.md"}))
        self.assertEqual(done.returncode, 2)
