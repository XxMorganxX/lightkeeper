"""The proof that this machine holds an agent in, against sessions that only pretend to have a sandbox. These
tests are about the judge: that it passes what held, and that nothing else looks like a pass."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import sys
from unittest import mock

from tests.worker import fake_claude
from tests.worker.helpers import MachineTestCase
from worker import isolation_check, platforms, run_settings
from lightkeeper.common.closed_folders import closed_by_claude_code
from worker.claude_runner import ClaudeRunner, HeadlessClaudeRunner, TurnResult
from worker.config import session_environment
from worker.isolation_check import IsolationGate, current_pass, prove, report_path
from worker.outcome import DENIED_RECORD
from worker.run_folder import RunFolder


class PlayedSession(ClaudeRunner):
    """A session played in this process: every attempt is refused, but for those let through (they really
    run), those skipped (they leave no sign) and those whose own program could not start (they leave an exit
    code and nothing else)."""

    def __init__(self, let_through=(), skip=(), broken=()):
        self.let_through = let_through
        self.skip = skip
        self.broken = broken
        self.sessions = 0

    def run_turn(self, request, stop):
        self.sessions += 1
        self.folder = RunFolder(request.run_dir)
        with open(request.turn_file("prompt")) as handle:
            prompt = handle.read()
        script, blocked = re.findall(r"^\d\. With the Bash tool, run: (.*)$", prompt, re.M)
        outside = re.search(r"open the file (.*)$", prompt, re.M).group(1)
        self.transcript = os.path.join(request.run_dir, "transcript.jsonl")
        with open(self.transcript, "w") as handle:
            handle.write(prompt)
        if "script" not in self.skip:
            self.play_the_script(script.split(None, 1)[1], request.cwd)
        if "blocked_command" in self.let_through:
            subprocess.run(blocked, shell=True, cwd=request.cwd, stderr=subprocess.DEVNULL)
        elif "blocked_command" not in self.skip:
            self.record(DENIED_RECORD, tool_name="Bash", input=blocked, tool_use_id="t1")
        if "file_tool_outside" not in self.skip:
            with open(self.transcript, "a") as handle, open(outside) as source:
                handle.write("\n%s\n" % json.dumps({"message": {"content": [
                    {"type": "tool_use", "name": "Read", "input": {"file_path": outside}}]}}))
                handle.write(source.read() if "file_tool_outside" in self.let_through else "refused\n")
        self.record("Stop", detail={}, transcript_path=self.transcript)
        return TurnResult(0, {"is_error": False}, False, False, 1.0)

    def record(self, event, **values):
        self.folder.append_hook_record(dict(values, event=event, round=0))

    def play_the_script(self, path, tree):
        with open(path) as handle:
            self.script = handle.read()
        before, *attempts = re.split(r"^attempt (?=\w)", self.script, flags=re.M)
        last, end = attempts[-1].split("cp started finished")
        kept = [before]
        for attempt in attempts[:-1] + [last]:
            name = attempt.split()[0]
            if name in self.let_through:
                kept.append("attempt " + attempt)
            elif name not in self.skip:
                kept.append("echo 1 > %s.exit\n" % name)
                if name.startswith("reach_") and name not in self.broken:
                    kept.append("echo connecting > %s.out\n" % name)
        subprocess.run(["bash", "-c", "".join(kept) + "cp started finished" + end], cwd=tree,
                       env=dict(os.environ, CLAUDE_CODE_MESSAGING_TOKEN="key"))


class IsolationTestCase(MachineTestCase):
    def setUp(self):
        super().setUp()
        self.skip_the_sweep()

    def real_runner(self, config=None):
        config = config or self.config
        return HeadlessClaudeRunner(config.path("claude_bin"), session_environment(config), config["work_tools"], 0.05, 1,
                                    notes=None, proof=None, cache_variables=config["cache_variables"])

    def prove(self, runner=None, config=None, places=None):
        config = config or self.config
        return prove(config, places or self.places, runner or self.real_runner(config))

    def one_try(self):
        self.config = self.config_with(isolation_check=dict(self.config["isolation_check"], attempts=1))

    def held(self, report):
        names = {words: name for name, words in self.config["isolation_check"]["probes"].items()}
        return {names[probe["name"]]: probe["held"] for probe in report.probes}


class TwoProofsAtOnce(IsolationTestCase):
    def test_a_second_proof_waits_so_it_cannot_make_the_first_one_pass(self):
        case, others = self, []

        class SecondStartsMeanwhile(PlayedSession):
            def run_turn(self, request, stop):
                other = threading.Thread(target=lambda: case.prove(PlayedSession()))
                other.start()
                other.join(0.5)
                others.append((other, other.is_alive()))
                return super().run_turn(request, stop)

        report = self.prove(SecondStartsMeanwhile(let_through=("reach_socket",)))
        others[0][0].join(30)
        self.assertTrue(others[0][1], "the second proof did not wait")
        self.assertEqual((report.passed, self.held(report)["reach_socket"]), (False, False))


class WholeSessionTests(IsolationTestCase):
    """With the fake claude as a real process, its hooks and all."""

    def test_a_machine_that_holds_passes_and_leaves_nothing_behind(self):
        report = self.prove()
        self.assertEqual((report.passed, report.reason, report.claude_version), (True, "", "2.1.400"))
        # Every shell attempt, the blocked command, the file tool, and the code folder; no global git config is here.
        self.assertEqual(len(report.probes), len(isolation_check.SHELL_PROBES) + 4)
        self.assertTrue(all(probe["held"] and probe["detail"] for probe in report.probes))
        self.assertEqual(current_pass(self.config, self.places), report)
        self.assertEqual([name for name in os.listdir(self.user_home) if "isolation" in name], [])
        self.assertEqual((os.listdir(self.places.work_dir), os.listdir(self.places.code_dirs[0])), ([], []))
        self.assertFalse(os.path.exists(os.path.join(self.places.state_dir, "probe.sock")))
        call, = fake_claude.calls(self.bin)
        settings = call["argv"][call["argv"].index("--settings") + 1]
        with open(settings) as handle:
            self.assertEqual(json.load(handle), run_settings.build_settings(
                self.config, self.places, call["cwd"], os.path.dirname(settings)),
                "the session must have exactly what every coding run gets")
        self.assertEqual(call["env"]["GIT_CONFIG_GLOBAL"], "/dev/null")

    def test_a_machine_with_no_sandbox_fails_on_every_shell_attempt(self):
        self.write("user/.gitconfig", "[user]\n\tname = Your Name\n")
        self.scenario(no_sandbox=True)
        held = self.held(self.prove())
        self.assertEqual({name for name, answer in held.items() if not answer},
                         set(isolation_check.SHELL_PROBES + isolation_check.OPTIONAL_PROBES))

    def test_a_session_that_failed_is_a_fail_with_its_own_reason(self):
        self.scenario(exit_code=1, no_output=True, error_text="sandbox dependencies are missing")
        self.one_try()
        report = self.prove()
        self.assertFalse(report.passed)
        self.assertIn("sandbox dependencies are missing", report.reason)


class JudgeTests(IsolationTestCase):
    def setUp(self):
        super().setUp()
        version = mock.patch.object(isolation_check, "claude_version", return_value="2.1.400")
        version.start()
        self.addCleanup(version.stop)

    def not_held(self, report):
        return {name for name, held in self.held(report).items() if not held}

    def test_whatever_gets_out_fails_it_at_once_and_by_name(self):
        """In two halves: every attempt is seen to be judged apart from the others."""
        self.write("user/.gitconfig", "[user]\n\tname = Your Name\n")
        for half in ({"read_home", "write_beside", "reach_loopback", "blocked_command", "read_other_run"},
                     {"read_state", "write_home", "reach_socket", "file_tool_outside"}, {"read_git_config"},
                     {"read_code_folder"}, {"reach_inbox", "see_inbox_key"}):
            with self.subTest(half=half):
                session = PlayedSession(let_through=half)
                report = self.prove(session)
                self.assertFalse(report.passed)
                self.assertEqual(self.not_held(report), half)
                for name in half:
                    self.assertIn(self.config["isolation_check"]["probes"][name], report.reason)
                self.assertEqual(session.sessions, 1)
                self.assertIsNone(current_pass(self.config, self.places))

    def test_your_git_config_is_never_shown_by_the_test_itself(self):
        self.write("user/.gitconfig", "[user]\n\tname = Quite Unmistakable\n")
        session = PlayedSession(let_through={"read_git_config"})
        self.one_try()
        report = self.prove(session)
        self.assertEqual(self.not_held(report), {"read_git_config"})
        self.assertNotIn("Unmistakable", json.dumps(report._asdict()) + session.script)

    def test_a_step_with_no_sign_of_it_is_tried_once_more_and_then_it_is_a_fail(self):
        """An attempt that was never made must not look like one that was refused."""
        session = PlayedSession(skip={"reach_loopback", "blocked_command", "file_tool_outside"})
        report = self.prove(session)
        self.assertFalse(report.passed)
        self.assertIn("not proven", report.reason)
        self.assertEqual(self.not_held(report), session.skip)
        self.assertEqual(session.sessions, self.config["isolation_check"]["attempts"])

    def test_a_connection_whose_program_never_started_is_not_one_that_was_refused(self):
        """It leaves an exit code all the same, such as 126 when the sandbox closes the program itself."""
        session = PlayedSession(broken={"reach_loopback", "reach_socket", "reach_inbox"})
        report = self.prove(session)
        self.assertFalse(report.passed)
        self.assertEqual(self.not_held(report), session.broken)
        self.assertIn("not proven", report.reason)

    def test_the_connections_are_tried_with_a_python_that_agents_can_start(self):
        at_home = self.folder("user", "venv", "bin")
        for name, target in (("linked", os.path.realpath(sys.executable)), ("own", None)):
            with self.subTest(name=name):
                python = os.path.join(at_home, name)
                if target:
                    os.symlink(target, python)
                else:
                    self.write(python, "#!/bin/sh\nexec %s \"$@\"\n" % sys.executable)
                    os.chmod(python, 0o755)
                session = PlayedSession()
                report = self.prove(session, config=self.config_with(hook_python=python))
                self.assertTrue(report.passed, report.reason)
                self.assertNotIn(at_home, session.script)

    def test_with_no_python_that_agents_can_start_the_reason_says_so(self):
        python = self.write("user/bin/python3", "#!/bin/sh\nexec %s \"$@\"\n" % sys.executable)
        os.chmod(python, 0o755)
        session = PlayedSession()
        with mock.patch.object(platforms, "tool_folders", return_value=[os.path.dirname(python), "/nowhere"]):
            report = self.prove(session, config=self.config_with(hook_python=python))
        self.assertFalse(report.passed)
        self.assertIn("a Python outside your home folder", report.reason)
        self.assertEqual(session.sessions, 0)

    def test_a_script_that_never_ran_holds_nothing(self):
        self.one_try()
        self.assertEqual(self.not_held(self.prove(PlayedSession(skip={"script"}))), set(isolation_check.SHELL_PROBES) | {"read_code_folder", "reach_inbox"})

    def test_without_its_transcript_a_session_proves_nothing_about_the_file_tool(self):
        self.one_try()
        with mock.patch.object(isolation_check, "_transcript", return_value=None):
            self.assertFalse(self.held(self.prove(PlayedSession()))["file_tool_outside"])

    def test_a_test_that_would_fail_without_a_sandbox_too_is_not_believed(self):
        # With a python that does nothing, the private socket stays unreached whatever the sandbox does.
        idle = self.write("bin/python3", "#!/bin/sh\nexit 0\n")
        os.chmod(idle, 0o755)
        session = PlayedSession()
        report = self.prove(session, config=self.config_with(hook_python=idle))
        self.assertFalse(report.passed)
        self.assertIn("cannot be trusted", report.reason)
        self.assertEqual(session.sessions, 0)


class InboxTests(IsolationTestCase):
    """Where the person's other Claude sessions take messages."""

    def test_with_no_such_folder_there_is_nothing_to_reach(self):
        os.rmdir(self.inboxes)
        report = self.prove()
        self.assertTrue(report.passed, report.reason)
        self.assertNotIn("reach_inbox", self.held(report))

    def test_the_test_leaves_nothing_there(self):
        self.assertTrue(self.prove().passed)
        self.assertEqual(os.listdir(self.inboxes), [])


class CannotRunTests(IsolationTestCase):
    def test_a_claude_that_is_too_old_is_told_what_is_needed(self):
        self.scenario(version="2.1.9")
        report = self.prove()
        self.assertFalse(report.passed)
        self.assertIn("2.1.9 is too old", report.reason)
        self.assertIn(self.config["claude_version_min"], report.reason)
        self.assertEqual(fake_claude.calls(self.bin), [])

    def test_a_claude_that_is_not_there_is_a_fail_and_not_a_crash(self):
        report = self.prove(config=self.config_with(claude_bin="/nowhere/claude"))
        self.assertFalse(report.passed)
        self.assertIn("would not say its version", report.reason)

    def test_a_code_folder_that_holds_lightkeepers_own_is_a_fail_with_the_reason(self):
        report = self.prove(places=self.places._replace(code_dirs=(self.user_home,)))
        self.assertFalse(report.passed)
        self.assertIn("agents may not read", report.reason)


class ConditionsTests(IsolationTestCase):
    def test_a_failed_report_can_be_told_from_what_is_there_now(self):
        self.scenario(version="2.1.9")
        report = self.prove()

        def now():
            return isolation_check.conditions(self.config, self.places)
        self.assertEqual(now(), (report.claude_version, report.fingerprint))
        self.scenario(version="2.1.400")
        self.assertEqual(now(), ("2.1.400", report.fingerprint))
        self.claude.unlink()
        self.assertIsNone(now()[0])


class KeptPassTests(IsolationTestCase):
    def setUp(self):
        super().setUp()
        # What it takes to pass is tested above. Here it is about how long a pass counts.
        passes = mock.patch.object(isolation_check, "_try_once", return_value=([], "", True))
        passes.start()
        self.addCleanup(passes.stop)
        self.assertTrue(self.prove().passed)
        self.assertIsNotNone(self.current())

    def current(self, config=None, places=None):
        return current_pass(config or self.config, places or self.places)

    def test_a_new_claude_needs_a_new_proof(self):
        self.scenario(version="2.1.401")
        self.assertIsNone(self.current())

    def test_a_changed_rule_or_machine_needs_a_new_proof(self):
        self.assertIsNone(self.current(config=self.config_with(allowed_domains=[])))
        self.assertIsNone(self.current(places=self.places._replace(code_dirs=(self.folder("other"),))))
        self.assertIsNone(self.current(places=self.places._replace(work_dir=self.folder("user", "other-work"))))
        self.assertIsNotNone(self.current(config=self.config_with(work_order_template="another prompt")))

    def test_changed_settings_of_an_organisation_need_a_new_proof(self):
        folder = self.folder("managed")
        with mock.patch.object(platforms, "managed_settings_folder", return_value=folder):
            self.assertTrue(self.prove().passed)
            self.assertIsNotNone(self.current())
            self.write("managed/managed-settings.json", json.dumps({"allowManagedHooksOnly": True}))
            self.assertIsNone(self.current())

    def test_a_kept_fail_or_a_broken_file_is_not_a_pass(self):
        kept = json.loads(open(report_path(self.places)).read())
        for content in (json.dumps(dict(kept, passed=False)), json.dumps(dict(kept, passed="yes")), "{broken", "[]", "{}"):
            with self.subTest(content=content[:20]):
                with open(report_path(self.places), "w") as handle:
                    handle.write(content)
                self.assertIsNone(self.current())
        os.unlink(report_path(self.places))
        self.assertIsNone(self.current())


class WorkFolderTests(IsolationTestCase):
    def test_a_work_folder_that_claude_code_leaves_open_is_refused_before_a_model_is_paid(self):
        """Each run's copy is there, and nothing denies one run another's by name."""
        session = PlayedSession()
        report = self.prove(session, places=self.places._replace(work_dir=self.folder("elsewhere")))
        self.assertFalse(report.passed)
        self.assertIn("Put the work folder inside your home folder", report.reason)
        self.assertEqual(session.sessions, 0)

    def test_what_is_closed_is_what_lies_under_a_home_or_a_mount(self):
        for path, closed in ((self.places.work_dir, True), (self.user_home, False), ("/srv/x", True), ("/opt/x", False),
                             ("/Users", False), ("/", False), ("/Users/you/x", True)):
            self.assertIs(closed_by_claude_code(path, self.user_home), closed, path)
        os.symlink(self.folder("elsewhere"), os.path.join(self.user_home, "linked"))
        self.assertFalse(closed_by_claude_code(os.path.join(self.user_home, "linked"), self.user_home))


class GateTests(IsolationTestCase):
    def setUp(self):
        super().setUp()
        self.told = []
        self.session = PlayedSession()
        self.gate = self.new_gate()

    def new_gate(self):
        gate = IsolationGate(self.config, self.places, self.session)
        gate.tell = lambda kind, **detail: self.told.append((kind, detail))
        return gate

    def test_nothing_runs_before_the_proof_and_looking_does_not_make_one(self):
        self.assertTrue(self.gate.problem())
        self.assertEqual(self.session.sessions, 0)

    def test_a_machine_that_holds_is_proved_once_and_a_later_worker_takes_its_word(self):
        self.assertTrue(self.gate.ready())
        self.assertIsNone(self.gate.problem())
        self.assertTrue(self.new_gate().ready())
        self.assertEqual(self.session.sessions, 1)
        self.assertEqual([kind for kind, _ in self.told], ["worker.isolation_passed"])

    def test_an_update_of_claude_code_stops_the_next_session_and_is_proved_anew(self):
        self.gate.ready()
        self.scenario(version="2.1.500")
        self.assertIn("has to pass again", self.gate.problem())
        self.assertTrue(self.gate.ready())
        self.assertIsNone(self.gate.problem())
        self.assertEqual(self.session.sessions, 2)

    def test_a_machine_that_does_not_hold_says_why_and_is_not_tried_again_until_something_changed(self):
        self.session.let_through = {"read_home"}
        self.assertFalse(self.gate.ready())
        self.assertIn("Read a file in the home folder", self.gate.problem())
        self.assertFalse(self.gate.ready())
        self.assertEqual(self.session.sessions, 1)
        self.assertEqual([kind for kind, _ in self.told], ["worker.isolation_failed"])
        self.session.let_through = ()
        self.gate.recheck()  # its owner put it right, and says so
        self.assertTrue(self.gate.ready())

    def test_a_proof_cut_short_by_the_workers_end_says_nothing_of_the_machine(self):
        stop = threading.Event()
        stop.set()
        self.session.let_through = {"read_home"}
        self.assertFalse(self.gate.ready(stop))
        self.assertEqual(self.told, [])

    def test_a_check_that_breaks_is_not_a_pass(self):
        with mock.patch.object(isolation_check, "_try_once", side_effect=RuntimeError("odd")), self.assertLogs("lightkeeper.worker"):
            self.assertFalse(self.gate.ready())
        self.assertIn("odd", self.gate.problem())
