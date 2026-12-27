"""What one machine reports about its own login, read the way every login is."""
import json
import os
import threading
import unittest
from unittest import mock

from tests.worker.helpers import TempDirTestCase
from tests.worker.test_loop import LoopTestCase
from worker.about import MachineReporter
from worker.claude_logins import ClaudeLogins
from worker.config import load_worker_config
from worker.loop import Worker
from worker.service_client import ServiceError, ServiceUnreachable

SIGNED_IN = {"loggedIn": True, "authMethod": "claude.ai", "email": "a@example.com", "orgName": "Acme", "orgId": "x",
             "subscriptionType": "max", "planTier": "max_20x", "loginExpiresAt": "2030-01-01T00:00:00.000Z",
             "accessToken": "sk-secret"}
WORKED = '{"type": "result", "is_error": false}'


class MainLoginTestCase(TempDirTestCase):
    def logins(self, script="", environment=None):
        claude = self.root / "claude"
        claude.write_text("#!/bin/sh\n" + script)
        claude.chmod(0o755)
        (self.root / "home").mkdir(exist_ok=True)
        return ClaudeLogins(str(claude), dict({"HOME": str(self.root / "home")}, **(environment or {})), str(self.root),
                            load_worker_config()["claude_logins"])

    def account(self, answer):
        (self.root / "answer").write_text(answer)
        script = 'if [ "$1" = auth ]; then /bin/cat "%s"; else echo \'%s\'; fi\n' % (self.root / "answer", WORKED)
        account = self.logins(script).read()[0]
        self.assertIsNotNone(account.pop("checked_at"))
        return account


class AccountTests(MainLoginTestCase):
    def test_only_the_named_fields_leave_the_answer(self):
        self.assertEqual(self.account(json.dumps(SIGNED_IN)),
                         {"id": "default", "runs": True, "windows": [], "state": "ready", "email": "a@example.com",
                          "organization": "Acme", "plan": "max_20x", "method": "claude.ai", "expires_at": 1893456000.0})

    def test_signed_out_is_told_from_an_unreadable_answer(self):
        self.assertEqual(self.account('{"loggedIn": false}')["state"], "signed_out")
        for answer in ("", "error: unknown command", "[]", '{"loggedIn": "yes"}'):
            self.assertEqual(self.account(answer)["state"], "unknown", answer)

    def test_an_odd_field_is_cut_to_one_short_line_or_dropped(self):
        account = self.account(json.dumps(dict(SIGNED_IN, email="a\n" + "b" * 500, orgName=7, loginExpiresAt="soon")))
        self.assertEqual(len(account["email"]), 200)
        self.assertNotIn("\n", account["email"])
        self.assertIsNone(account["organization"])
        self.assertIsNone(account["expires_at"])


class Client:
    def __init__(self, error=None):
        self.sent = []
        self.error = error

    def describe_machine(self, about):
        self.sent.append(about)
        if self.error:
            raise self.error


class ReporterTests(MainLoginTestCase):
    def reporter(self, client, script="", environment=None):
        return MachineReporter(client, self.logins(script, environment), {"commit": None, "dirty": None},
                               refresh_seconds=300, retry_seconds=60)

    def test_the_account_is_read_in_the_runs_environment_even_when_claude_exits_1(self):
        client = Client()
        script = 'if [ "$1" = --version ]; then echo "2.1.356 (Claude Code)"; exit; fi\n' \
                 'echo "{\\"loggedIn\\": true, \\"email\\": \\"$WHO$LEAKED\\"}"; exit 1\n'
        with mock.patch.dict(os.environ, {"LEAKED": "leaked"}):
            self.assertTrue(self.reporter(client, script, {"WHO": "run@example.com"}).report())
        self.assertEqual(client.sent[0]["logins"][0]["email"], "run@example.com")
        self.assertEqual(client.sent[0]["claude_version"], "2.1.356")

    def test_a_missing_claude_is_reported_as_unknown(self):
        client = Client()
        reporter = self.reporter(client)
        (self.root / "claude").unlink()
        reporter.report()
        self.assertEqual([login["state"] for login in client.sent[0]["logins"]], ["unknown"])

    def test_it_reports_once_per_interval(self):
        client, waits = Client(), []

        class Stopping(threading.Event):
            def wait(self, timeout=None):
                waits.append(timeout)
                if len(waits) == 2:
                    self.set()
        self.reporter(client).run_until(Stopping())
        self.assertEqual((len(client.sent), waits), (2, [300, 300]))

    def test_a_service_that_refuses_or_is_down_does_not_stop_the_worker(self):
        for error in (ServiceError(404, "not_found", "no"), ServiceUnreachable("down")):
            self.assertFalse(self.reporter(Client(error)).report())


if __name__ == "__main__":
    unittest.main()


class WorkerAndLoginsTests(LoopTestCase):
    """What the worker tells the reading of the logins: whether it may take work, and that a session was refused."""

    def test_the_worker_says_when_a_login_may_be_asked_and_when_its_reading_is_in_doubt(self):
        asked = []

        class Logins:
            def read(self, may_call, doubted_at):
                asked.append((may_call, doubted_at > 0))
                return []

            def version(self):
                return "1"

        reporter = MachineReporter(Client(None), Logins(), {"commit": None, "dirty": None}, 1, 1)
        self.worker = Worker(
            config=self.config, machine=self.machine, machine_name="buildbox", state_dir=str(self.state_dir),
            client=self.service, runner=self.worker.runner, pr_opener=self.prs, git=self.worker.git,
            outbox=self.worker.outbox, repo_root=str(self.root), reporter=reporter)
        self.proof.reason = "not proven"
        reporter.facts()
        self.proof.reason = None
        reporter.facts()
        self.scenario(api_error_status=401, is_error=True)
        self.queue_job()
        self.worker.run_once()
        reporter.facts()
        self.assertEqual(asked, [(False, False), (True, False), (True, True)])
