"""The headless runner: one `claude -p` process per
round, a direct child in its own process group so a timeout or a cancel can kill all of it."""

from __future__ import annotations

import json
import os
import threading
import time
from types import SimpleNamespace
from unittest import mock

from tests.worker import fake_claude
from tests.worker.helpers import (NOTES_ENTRY, FakeProof, TempDirTestCase, notes_server, test_config,
                                  wait_until_gone)
from worker.__main__ import runner_with
from worker import platforms
from worker.claude_runner import HeadlessClaudeRunner, TurnRequest

SESSION = "00000000-0000-4000-8000-000000000001"
CACHES = {"npm_config_cache": "npm"}
TOOLS = ["Bash", "Read", "Edit", "Write", "Glob", "Grep"]


class RunnerTestCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.bin = self.root / "bin"
        self.claude = fake_claude.install_fake_claude(self.bin, {"projects_dir": str(self.root / "projects")})
        self.work = self.root / "work"
        self.work.mkdir()
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()
        (self.run_dir / "settings.json").write_text(json.dumps({"hooks": {}}))
        self.environment = {"PATH": "/usr/bin:/bin", "HOME": str(self.root), "GIT_TERMINAL_PROMPT": "0"}
        self.config = test_config(self.root)
        self.notes = notes_server(self.config)
        self.proof = FakeProof()
        self.runner = HeadlessClaudeRunner(str(self.claude), self.environment, TOOLS, poll_seconds=0.05,
                                           kill_grace_seconds=1, notes=self.notes, proof=self.proof, cache_variables=CACHES)

    def request(self, resume=False, timeout=30, round_number=0, prompt="do the thing\nline 'two'"):
        prompt_path = self.run_dir / ("turn-%d.prompt" % round_number)
        prompt_path.write_text(prompt)
        return TurnRequest(cwd=str(self.work), session_id=SESSION, resume=resume, run_dir=str(self.run_dir),
                           round_number=round_number, settings_path=str(self.run_dir / "settings.json"),
                           model="sonnet", timeout_seconds=timeout)

    def scenario(self, **values):
        fake_claude.set_scenario(self.bin, dict({"projects_dir": str(self.root / "projects")}, **values))


class ArgumentTests(RunnerTestCase):
    def test_the_first_round_names_the_session_and_feeds_the_prompt_on_stdin(self):
        self.runner.run_turn(self.request(), threading.Event())
        call = fake_claude.calls(self.bin)[-1]
        self.assertEqual(call["stdin"], "do the thing\nline 'two'")
        self.assertEqual(call["cwd"], str(self.work))
        self.assertEqual(call["argv"], [
            "-p", "--output-format", "stream-json", "--verbose", "--model", "sonnet", "--session-id", SESSION,
            "--settings", str(self.run_dir / "settings.json"), "--setting-sources", "", "--strict-mcp-config",
            "--mcp-config", str(self.run_dir / "mcp.json"), "--permission-mode", "dontAsk", "--tools", "Bash,Read,Edit,Write,Glob,Grep", "--disable-slash-commands",
            "--append-system-prompt", self.notes.guidance,
        ])

    def test_a_later_round_resumes_the_same_session(self):
        self.runner.run_turn(self.request(resume=True, round_number=1), threading.Event())
        argv = fake_claude.calls(self.bin)[-1]["argv"]
        self.assertEqual(argv[argv.index("--resume") + 1], SESSION)
        self.assertNotIn("--session-id", argv)

    def test_the_completion_words_go_to_a_session_that_answers_in_a_form_and_has_no_prompt_of_its_own(self):
        runner = HeadlessClaudeRunner(str(self.claude), self.environment, TOOLS, 0.05, 1, notes=None, proof=None,
                                      cache_variables=CACHES, completion="Finish the step.")
        for system, schema, added in ((None, {"type": "object"}, "Own words.\n\nFinish the step."),
                                      ("Fixed text.", {"type": "object"}, "Own words."),
                                      (None, None, "Own words.")):
            with self.subTest(system=system, schema=schema):
                request = self.request()
                request.system_prompt, request.json_schema, request.append_system_prompt = system, schema, "Own words."
                argv = runner.arguments(request)
                self.assertEqual(argv[argv.index("--append-system-prompt") + 1], added)
                self.assertEqual(runner.appended_prompt(request), added)

    def test_the_workers_runner_has_the_completion_words_and_the_proofs_runner_has_none(self):
        config = test_config(self.root, claude_bin=str(self.claude))
        request = self.request()
        request.json_schema = {"type": "object"}
        self.assertIn(config["completion_prompt"], runner_with(config, notes=None, proof=None).appended_prompt(request))
        self.assertEqual(runner_with(config, notes=None, proof=None, completion="").appended_prompt(request), "")

    def test_never_bare(self):
        self.runner.run_turn(self.request(), threading.Event())
        self.assertNotIn("--bare", fake_claude.calls(self.bin)[-1]["argv"])

    def test_the_child_gets_exactly_the_environment_it_was_given(self):
        self.runner.run_turn(self.request(), threading.Event())
        environment = fake_claude.calls(self.bin)[-1]["env"]
        # Added by macOS and by Python's own locale coercion inside the fake, not by the runner.
        for added in ("__CF_USER_TEXT_ENCODING", "PWD", "LC_CTYPE"):
            environment.pop(added, None)
        self.assertEqual(environment.pop("npm_config_cache"), str(self.work) + ".caches/npm")
        self.assertEqual(environment, self.environment)

    def test_a_session_that_only_reads_gets_no_caches(self):
        request = self.request()
        request.tools = ["Read"]
        self.runner.run_turn(request, threading.Event())
        self.assertNotIn("npm_config_cache", fake_claude.calls(self.bin)[-1]["env"])
        self.assertFalse(os.path.exists(str(self.work) + ".caches"))


class ProofTests(RunnerTestCase):
    """Every session goes through here, so this is where a machine that has not proved itself is stopped."""

    def test_with_no_proof_no_process_is_started_whatever_the_session_is_for(self):
        self.proof.reason = "it did not hold"
        for tools in (None, ["Read"]):
            request = self.request()
            request.tools = tools
            turn = self.runner.run_turn(request, threading.Event())
            self.assertEqual((turn.isolation_problem, turn.exit_code, turn.result), ("it did not hold", None, None))
        self.assertEqual(fake_claude.calls(self.bin), [])
        self.assertEqual((self.run_dir / "turn-0.exit").read_text(), "refused\n")

    def test_it_is_asked_for_before_each_session(self):
        self.runner.run_turn(self.request(), threading.Event())
        self.proof.reason = "Claude Code changed"
        self.assertTrue(self.runner.run_turn(self.request(round_number=1), threading.Event()).isolation_problem)
        self.assertEqual((self.proof.asked, len(fake_claude.calls(self.bin))), (2, 1))

    def test_whoever_makes_a_runner_has_to_say_whether_it_is_asked(self):
        with self.assertRaises(TypeError):
            HeadlessClaudeRunner(str(self.claude), self.environment, TOOLS, 0.05, 1, notes=self.notes)

    def test_only_the_runner_and_the_check_start_a_claude_with_tools(self):
        import re
        from pathlib import Path
        import worker
        starts = {path.name for path in Path(worker.__file__).parent.glob("*.py")
                  if re.search(r"--permission-mode|HeadlessClaudeRunner\(", path.read_text())}
        self.assertEqual(starts, {"claude_runner.py", "__main__.py"})
        logins = (Path(worker.__file__).parent / "claude_logins.py").read_text()
        self.assertIn('"--tools", ""', logins)


class SweepTests(RunnerTestCase):
    def test_a_turn_whose_leftovers_cannot_be_told_keeps_its_record_open(self):
        with mock.patch.object(platforms, "processes_inside", side_effect=platforms.ProcessToolError("no list")):
            turn = self.runner.run_turn(self.request(), threading.Event())
        self.assertEqual(turn.sweep_error, "no list")
        self.assertIsNone(json.loads((self.run_dir / "turn-0.process").read_text())["ended_at"])


class NotesServerTests(RunnerTestCase):
    def test_a_runner_with_none_gives_a_session_no_server_and_says_nothing_of_one(self):
        runner = HeadlessClaudeRunner(str(self.claude), self.environment, TOOLS, 0.05, 1, notes=None, proof=None, cache_variables=CACHES)
        turn = runner.run_turn(self.request(), threading.Event())
        self.assertEqual((turn.exit_code, turn.notes_problem), (0, None))
        self.assertEqual(json.loads((self.run_dir / "mcp.json").read_text()), {"mcpServers": {}})
        self.assertNotIn("--append-system-prompt", fake_claude.calls(self.bin)[-1]["argv"])

    def test_a_session_gets_the_notes_server_and_no_other(self):
        self.assertIsNone(self.runner.run_turn(self.request(), threading.Event()).notes_problem)
        path = self.run_dir / "mcp.json"
        self.assertEqual(json.loads(path.read_text()), {"mcpServers": {"notes": NOTES_ENTRY}})
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_a_session_that_did_not_connect_goes_on_and_says_so(self):
        for status in ("failed", "needs-auth"):
            self.scenario(notes_status=status)
            turn = self.runner.run_turn(self.request(), threading.Event())
            self.assertIn(status, turn.notes_problem)
            self.assertEqual((turn.exit_code, turn.result["result"]), (0, "Made the change."))

    def test_a_session_that_never_got_as_far_as_its_first_message_says_nothing_of_the_server(self):
        self.scenario(notes_status="no init")
        self.assertIsNone(self.runner.run_turn(self.request(), threading.Event()).notes_problem)

    def test_a_server_claude_code_does_not_know_is_left_out_and_the_session_is_told_of_none(self):
        (self.root / "claude.json").write_text("{}")
        turn = self.runner.run_turn(self.request(), threading.Event())
        self.assertIn("notes", turn.notes_problem)
        self.assertEqual(turn.exit_code, 0)
        self.assertEqual(json.loads((self.run_dir / "mcp.json").read_text()), {"mcpServers": {}})
        self.assertNotIn("--append-system-prompt", fake_claude.calls(self.bin)[-1]["argv"])

    def test_the_stream_is_reduced_to_the_result(self):
        self.runner.run_turn(self.request(), threading.Event())
        self.assertFalse((self.run_dir / "turn-0.stream").exists())
        self.assertEqual(json.loads((self.run_dir / "turn-0.json").read_text())["type"], "result")


class TurnFileTests(RunnerTestCase):
    def test_result_error_and_exit_code_are_kept_beside_the_prompt(self):
        result = self.runner.run_turn(self.request(), threading.Event())
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.result["result"], "Made the change.")
        self.assertEqual(json.loads((self.run_dir / "turn-0.json").read_text())["session_id"], SESSION)
        self.assertEqual((self.run_dir / "turn-0.exit").read_text().strip(), "0")
        self.assertTrue((self.run_dir / "turn-0.err").exists())

    def test_a_failed_process_keeps_its_exit_code(self):
        self.scenario(exit_code=3)
        result = self.runner.run_turn(self.request(), threading.Event())
        self.assertEqual(result.exit_code, 3)
        self.assertEqual((self.run_dir / "turn-0.exit").read_text().strip(), "3")

    def test_output_that_is_not_json_gives_no_result(self):
        self.scenario(no_output=True)
        self.assertIsNone(self.runner.run_turn(self.request(), threading.Event()).result)

    def test_a_missing_binary_is_exit_127_with_the_reason_in_the_error_file(self):
        runner = HeadlessClaudeRunner(str(self.root / "nope"), self.environment, TOOLS, 0.05, 1, notes=self.notes, proof=None, cache_variables=CACHES)
        result = runner.run_turn(self.request(), threading.Event())
        self.assertEqual(result.exit_code, 127)
        self.assertIn("could not run claude", (self.run_dir / "turn-0.err").read_text())


class KillTests(RunnerTestCase):
    def test_a_turn_past_its_timeout_is_killed_with_its_whole_process_group(self):
        """The time limit passes once the grandchild runs, however long a busy machine takes to
        start it: a real limit of a second could kill the turn before there was one to kill."""
        self.scenario(sleep_seconds=30, spawn_grandchild=True)
        pid_file = self.bin / "grandchild.pid"
        limit, passed_at = 3600, []

        def clock():
            now = time.monotonic()
            if not passed_at and pid_file.exists() and pid_file.read_text():
                passed_at.append(now)
            return now + (limit if passed_at else 0)

        with mock.patch("worker.claude_runner.time", SimpleNamespace(monotonic=clock, time=time.time, sleep=time.sleep)):
            result = self.runner.run_turn(self.request(timeout=limit), threading.Event())
        self.assertTrue(result.timed_out)
        self.assertLess(time.monotonic() - passed_at[0], 10)
        self.assertEqual((self.run_dir / "turn-0.exit").read_text().strip(), "killed")
        grandchild = int(pid_file.read_text())
        self.assertTrue(wait_until_gone(grandchild))

    def test_a_stop_request_kills_the_turn(self):
        self.scenario(sleep_seconds=30)
        stop = threading.Event()
        threading.Timer(0.5, stop.set).start()
        result = self.runner.run_turn(self.request(timeout=30), stop)
        self.assertTrue(result.stopped)
        self.assertFalse(result.timed_out)

    def install_escaper(self):
        """A command the agent could run: a child that leaves the turn's process group with
        setsid() and keeps writing to the worktree. Bounded, so a failing test leaves nothing."""
        script = self.root / "escape.py"
        script.write_text(
            "import os, sys, time\n"
            "os.setsid()\n"
            "open(sys.argv[1], 'w').write(str(os.getpid()))\n"
            "for _ in range(400):\n"
            "    with open('grow.txt', 'a') as handle:\n"
            "        handle.write('x')\n"
            "    time.sleep(0.05)\n")
        pid_file = self.root / "escaped.pid"
        self.scenario(shell=["/usr/bin/python3 %s %s </dev/null >/dev/null 2>&1 &" % (script, pid_file),
                             "sleep 0.5"])
        return pid_file

    def test_a_process_that_left_the_group_with_setsid_is_killed_after_the_turn(self):
        pid_file = self.install_escaper()
        result = self.runner.run_turn(self.request(), threading.Event())
        self.assertEqual(result.exit_code, 0)
        escaped = int(pid_file.read_text())
        alive = not wait_until_gone(escaped)
        if alive:
            os.kill(escaped, 9)
        self.assertFalse(alive, "the escaped process outlived the turn")
        self.assertIn(escaped, [entry["pid"] for entry in result.leftover_processes])
        size = (self.work / "grow.txt").stat().st_size
        time.sleep(0.3)
        self.assertEqual((self.work / "grow.txt").stat().st_size, size)

    def test_the_turn_process_group_is_recorded_for_a_restarted_worker(self):
        self.runner.run_turn(self.request(), threading.Event())
        record = json.loads((self.run_dir / "turn-0.process").read_text())
        self.assertEqual(record["pid"], record["pgid"])
        self.assertTrue(record["leader_start"])
        self.assertIsNotNone(record["ended_at"])

    def test_background_processes_left_by_a_finished_turn_are_killed(self):
        self.scenario(spawn_grandchild=True)
        result = self.runner.run_turn(self.request(), threading.Event())
        self.assertEqual(result.exit_code, 0)
        grandchild = int((self.bin / "grandchild.pid").read_text())
        self.assertTrue(wait_until_gone(grandchild))


class ResearchArgumentTests(RunnerTestCase):
    def test_a_research_turn_gets_its_own_tools_and_the_report_schema(self):
        request = self.request()
        request.tools = ["Read", "Glob", "Grep"]
        request.json_schema = {"type": "object"}
        self.runner.run_turn(request, threading.Event())
        argv = fake_claude.calls(self.bin)[-1]["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Glob,Grep")
        self.assertEqual(json.loads(argv[argv.index("--json-schema") + 1]), {"type": "object"})

    def test_a_coding_turn_has_no_schema(self):
        self.runner.run_turn(self.request(), threading.Event())
        self.assertNotIn("--json-schema", fake_claude.calls(self.bin)[-1]["argv"])
