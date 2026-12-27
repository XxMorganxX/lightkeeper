import json
import os
import threading
import unittest
from unittest import mock

from tests.worker.helpers import TempDirTestCase, places
from worker import run_settings
from worker.about import MachineReporter
from worker.claude_logins import ClaudeLogins, health_from, other_homes
from worker.config import load_worker_config
from worker.service_client import ServiceError, ServiceUnreachable

SETTINGS = dict(load_worker_config()["claude_logins"])
LIMITS = {"status": "allowed", "unifiedWindows": {"seven_day": {"utilization": 0.66, "resetsAt": 1798275600,
                                                                "status": "allowed"}}}


def stream(*events):
    return "\n".join(json.dumps(event) for event in events)


def failed(error):
    return stream({"type": "assistant", "error": error}, {"type": "result", "is_error": True})


class HealthTests(unittest.TestCase):
    def test_a_call_that_worked_is_ready_with_the_plans_windows(self):
        health = health_from(stream({"type": "rate_limit_event", "rate_limit_info": LIMITS},
                                    {"type": "result", "is_error": False}))
        self.assertEqual(health, {"state": "ready", "windows": [
            {"name": "seven_day", "used": 0.66, "resets_at": 1798275600, "status": "allowed"}]})

    def test_each_kind_of_failure_has_its_own_state(self):
        self.assertEqual(health_from(failed("authentication_failed"))["state"], "expired")
        self.assertEqual(health_from(failed("rate_limit"))["state"], "limited")
        self.assertEqual(health_from(failed("server_error"))["state"], "error")
        self.assertEqual(health_from(None)["state"], "unknown")

    def test_a_refusing_limit_is_limited_whatever_the_result_says(self):
        self.assertEqual(health_from(stream({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}},
                                            {"type": "result", "is_error": True})), {"state": "limited", "windows": []})

    def test_output_that_is_not_an_answer_is_an_error_not_ready(self):
        for output in ("", "not json", "[]", '{"type": "result"}'):
            self.assertEqual(health_from(output)["state"], "error", output)

    def test_a_window_with_odd_values_is_left_out(self):
        limits = {"unifiedWindows": {"a": {"utilization": "x"}, "b": None, "c": {"utilization": True}}}
        self.assertEqual(health_from(stream({"type": "rate_limit_event", "rate_limit_info": limits}))["windows"], [])


FAKE_CLAUDE = r'''#!/bin/sh
who="${CLAUDE_CONFIG_DIR:-main}"; who="${who##*/}"
case "$1" in
  --version) echo "2.1.356 (Claude Code)";;
  auth) if [ "$who" = .claude-out ]; then echo '{"loggedIn": false}'; exit 1; fi
        echo "{\"loggedIn\": true, \"email\": \"$who$LEAKED@example.com\", \"accessToken\": \"sk-secret\"}";;
  *) echo "$who" >> "$HOME/calls"
     if [ "$who" = .claude-two ]; then echo '{"type":"assistant","error":"authentication_failed"}'; echo '{"type":"result","is_error":true}'; exit 1; fi
     echo '{"type":"result","is_error":false}';;
esac
'''


class LoginsTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.home = self.root / "home"
        for name in (".claude", ".claude-two", ".claude-out", ".claude-empty", ".claude-Odd Name"):
            (self.home / name).mkdir(parents=True)
            if name != ".claude-empty":
                (self.home / name / ".claude.json").write_text("{}")
        self.claude = self.root / "claude"
        self.claude.write_text(FAKE_CLAUDE)
        self.claude.chmod(0o755)

    def logins(self):
        return ClaudeLogins(str(self.claude), {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}, str(self.root), SETTINGS)

    def test_only_folders_claude_code_has_used_are_logins(self):
        self.assertEqual([name for name, _ in other_homes(str(self.home))], ["out", "two"])

    def test_every_login_is_read_with_its_own_account_and_health(self):
        found = {login["id"]: login for login in self.logins().read()}
        self.assertEqual({name: login["state"] for name, login in found.items()},
                         {"default": "ready", "out": "signed_out", "two": "expired"})
        self.assertEqual(found["two"]["email"], ".claude-two@example.com")
        self.assertEqual([name for name, login in found.items() if login["runs"]], ["default"])
        self.assertNotIn("sk-secret", json.dumps(found))

    def test_a_signed_out_login_is_not_called(self):
        self.logins().read()
        self.assertEqual(sorted((self.home / "calls").read_text().split()), [".claude-two", "main"])

    def calls(self):
        path = self.home / "calls"
        return sorted(path.read_text().split()) if path.exists() else []

    def test_a_login_that_worked_is_asked_again_only_when_its_time_is_up(self):
        logins = self.logins()
        first = logins.read()[0]
        again = logins.read()[0]
        self.assertEqual(self.calls(), [".claude-two", ".claude-two", "main"])  # the one that has ended, each time
        self.assertEqual((again["state"], again["checked_at"], again["email"]), ("ready", first["checked_at"], first["email"]))
        with mock.patch("worker.claude_logins.time.time", return_value=first["checked_at"] + SETTINGS["ready_for_seconds"]):
            logins.read()
        self.assertEqual(self.calls().count("main"), 2)

    def test_a_refusal_or_another_account_is_a_reason_to_ask_at_once(self):
        logins = self.logins()
        read_at = logins.read()[0]["checked_at"]
        logins.read(doubted_at=read_at + 1)
        self.assertEqual(self.calls().count("main"), 2)
        self.claude.write_text(FAKE_CLAUDE.replace("@example.com", "@example.org"))
        logins.read()
        self.assertEqual(self.calls().count("main"), 3)

    def test_nothing_is_asked_while_the_machine_may_take_no_work(self):
        logins = self.logins()
        self.assertEqual([login["state"] for login in logins.read(may_call=False)], ["unknown", "signed_out", "unknown"])
        self.assertEqual(self.calls(), [])
        logins.read()
        calls = self.calls()
        self.assertEqual([login["state"] for login in logins.read(may_call=False)], ["ready", "signed_out", "expired"])
        self.assertEqual(self.calls(), calls)

    def test_the_calls_get_the_runs_environment_only(self):
        with mock.patch.dict(os.environ, {"LEAKED": "leaked", "CLAUDE_CONFIG_DIR": "/elsewhere"}):
            self.assertEqual(self.logins().read()[0]["email"], "main@example.com")

    def test_a_missing_claude_is_unknown(self):
        self.claude.unlink()
        self.assertEqual({login["state"] for login in self.logins().read()}, {"unknown"})

    def test_a_run_may_not_read_another_logins_folder(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            settings = run_settings.build_settings(
                load_worker_config(), places(self.root), worktree=str(self.root / "w"), run_dir=str(self.root / "r"))
        other = str(self.home / ".claude-two")
        self.assertIn(other, settings["sandbox"]["filesystem"]["denyRead"])
        self.assertIn("Read(/%s/**)" % other, settings["permissions"]["deny"])


class ReporterTests(unittest.TestCase):
    class Logins:
        def read(self, may_call=True, doubted_at=0.0):
            return []

        def version(self):
            return "1"

    def reporter(self, answers, **waits):
        test = self
        test.sent = []

        class Client:
            def describe_machine(self, about):
                test.sent.append(about)
                answer = answers[min(len(test.sent), len(answers)) - 1]
                if answer:
                    raise answer
        return MachineReporter(Client(), self.Logins(), {"commit": None, "dirty": None}, **waits)

    def test_a_service_that_refuses_or_is_down_is_only_a_failed_report(self):
        for error in (ServiceError(404, "not_found", "no"), ServiceUnreachable("down"), ValueError("odd")):
            self.assertFalse(self.reporter([error], refresh_seconds=1, retry_seconds=1).report())

    def test_a_failed_report_is_tried_again_sooner_than_the_next(self):
        waits = []

        class Stopping(threading.Event):
            def wait(self, timeout=None):
                waits.append(timeout)
                if len(waits) == 2:
                    self.set()
        self.reporter([ServiceUnreachable("down"), None], refresh_seconds=300, retry_seconds=60).run_until(Stopping())
        self.assertEqual(waits, [60, 300])


if __name__ == "__main__":
    unittest.main()
