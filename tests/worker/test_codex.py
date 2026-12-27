import json
import os
import subprocess
import threading
import unittest
from pathlib import Path

from tests.worker.helpers import TempDirTestCase, places
from worker import run_settings
from worker.codex import PROFILE, Codex, CodexFailed, CodexUnavailable, login_from
from worker.config import load_worker_config

SETTINGS = dict(load_worker_config()["codex"])
ACCOUNT = {"result": {"account": {"type": "chatgpt", "email": "a@example.com", "planType": "plus"}}}
LIMITS = {"result": {"ordinaryUsageAllowed": True, "rateLimits": {
    "primary": {"usedPercent": 18, "windowDurationMins": 10080, "resetsAt": 1798322477}, "secondary": None}}}


MODELS = {"result": {"data": [{"model": SETTINGS["model"]}, {"model": "older"}]}}


def read(account, limits, models=MODELS):
    return login_from(account, limits, models, SETTINGS["model"])


def error(message):
    return {"error": {"code": -32603, "message": message}}


class LoginTests(unittest.TestCase):
    def test_a_subscription_that_answers_its_limits_is_ready(self):
        login = read(ACCOUNT, LIMITS)
        self.assertEqual((login["state"], login["email"], login["plan"]), ("ready", "a@example.com", "plus"))
        self.assertEqual(login["windows"],
                         [{"name": "seven_day", "used": 0.18, "resets_at": 1798322477, "status": None}])

    def test_each_reason_not_to_use_it_has_its_own_state(self):
        ended = error("failed to fetch codex rate limits: GET https://x failed: 401 Unauthorized")
        reached = {"result": {"ordinaryUsageAllowed": False, "rateLimits": {}}}
        for account, limits, state in (
                ({"result": {"account": None}}, error("authentication required"), "signed_out"),
                ({"result": {"account": {"type": "apiKey"}}}, LIMITS, "no_subscription"),
                (error("Your access token could not be refreshed. Please log out and sign in again."), ended, "expired"),
                (ACCOUNT, ended, "expired"), (ACCOUNT, error("error sending request"), "error"),
                (ACCOUNT, reached, "limited"), (ACCOUNT, None, "unknown"), (None, None, "unknown")):
            self.assertEqual(read(account, limits)["state"], state)

    def test_a_codex_without_the_model_is_not_ready(self):
        self.assertEqual(read(ACCOUNT, LIMITS, {"result": {"data": [{"model": "older"}]}})["state"], "no_model")
        self.assertEqual(read(ACCOUNT, LIMITS, None)["state"], "unknown")

    def test_every_state_that_is_not_ready_has_a_reason_to_show(self):
        from queue_service.worker_about import CODEX_STATES
        self.assertEqual([s for s in CODEX_STATES if s not in SETTINGS["reasons"]], [])


# Stands in for sandbox-exec: drops the profile and runs the rest, so a fake codex can be a script.
FAKE_SANDBOX = '#!/bin/sh\nwhile [ "$1" != -f ]; do shift; done; shift 2; exec "$@"\n'
FAKE_CODEX = r'''#!/bin/sh
echo "$@" >> "$CODEX_HOME/calls"; env > "$CODEX_HOME/env"
if [ "$1" = app-server ]; then
  echo '{"id":1,"result":{"userAgent":"lightkeeper/0.167.1 (Mac OS)"}}'
  cat "$CODEX_HOME/account"; cat "$CODEX_HOME/limits"; cat "$CODEX_HOME/models"; sleep 30
fi
cat > "$CODEX_HOME/prompt"; cat "$CODEX_HOME/answer"
'''


def answered(text):
    return "\n".join(json.dumps(e) for e in (
        {"type": "item.completed", "item": {"type": "agent_message", "text": "I will think first."}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": text}},
        {"type": "turn.completed", "usage": {"input_tokens": 9, "output_tokens": 2}}))


class AskTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.home = self.root / "codex-home"
        self.home.mkdir()
        for name, text in (("codex", FAKE_CODEX), ("sandbox", FAKE_SANDBOX)):
            (self.root / name).write_text(text)
            (self.root / name).chmod(0o755)
        self.says(account=dict(ACCOUNT, id=2), limits=dict(LIMITS, id=3), models=dict(MODELS, id=4))
        self.answers(answered('{"title": "x"}'))
        self.events = []

    def says(self, **files):
        for name, value in files.items():
            (self.home / name).write_text(json.dumps(value) + "\n")

    def answers(self, text):
        (self.home / "answer").write_text(text + "\n")

    def codex(self, **settings):
        merged = dict(SETTINGS, sandbox_bin=str(self.root / "sandbox"), poll_seconds=0.01, kill_grace_seconds=0.2,
                      login_timeout_seconds=5, **settings)
        return Codex(str(self.root / "codex"), {"HOME": str(self.root), "PATH": "/usr/bin:/bin"}, str(self.root),
                     merged, home=str(self.home), record=lambda kind, job, **detail: self.events.append((kind, job, detail)))

    def ask(self, codex=None, **more):
        return (codex or self.codex()).ask("say x", {"type": "object"}, job_id="jb_1", **more)

    def test_the_last_message_is_the_answer(self):
        self.assertEqual(self.ask(), {"title": "x"})
        self.assertEqual((self.home / "prompt").read_text(), "say x")

    def test_every_call_leaves_an_event_without_the_prompt_or_the_answer(self):
        self.ask()
        kind, job, detail = self.events[0]
        self.assertEqual((kind, job, detail["outcome"], detail["input_tokens"], detail["prompt_bytes"]),
                         ("worker.codex_called", "jb_1", "answered", 9, 5))
        self.assertNotIn("say x", json.dumps(detail))

    def test_a_login_that_is_not_ready_is_not_asked(self):
        self.says(account={"id": 2, "result": {"account": None}})
        with self.assertRaisesRegex(CodexUnavailable, "signed out"):
            self.ask()
        self.assertFalse((self.home / "prompt").exists())
        self.assertEqual(self.events[0][2]["outcome"], "unavailable")

    def test_no_codex_and_no_sandbox_both_mean_no_call(self):
        self.assertEqual(self.codex().available(), (True, "ready"))
        (self.root / "sandbox").unlink()
        self.assertEqual(self.codex().read()["state"], "not_confined")
        (self.root / "codex").unlink()
        self.assertEqual(self.codex().read()["state"], "not_installed")
        self.assertFalse(self.codex().available()[0])

    def test_a_failed_turn_an_unfinished_one_and_an_answer_that_is_no_object_all_fail(self):
        for text in ('{"type":"turn.failed","error":{"message":"usage limit"}}', "", answered("[1]"), answered("no")):
            self.answers(text)
            with self.assertRaises(CodexFailed):
                self.ask()
        self.assertIn("usage limit", self.events[0][2]["reason"])

    def test_the_login_is_read_again_after_a_failure_and_not_after_a_success(self):
        codex = self.codex()
        self.ask(codex)
        self.ask(codex)
        looks = lambda: (self.home / "calls").read_text().count("app-server")
        self.assertEqual(looks(), 1)
        self.answers("")
        with self.assertRaises(CodexFailed):
            self.ask(codex)
        codex.available()
        self.assertEqual(looks(), 2)

    def test_it_stops_when_told_to_and_when_time_is_up(self):
        (self.root / "codex").write_text(FAKE_CODEX.replace('cat > "$CODEX_HOME/prompt"', "sleep 30"))
        stop = threading.Event()
        stop.set()
        with self.assertRaisesRegex(CodexFailed, "stopped"):
            self.ask(stop=stop)
        with self.assertRaisesRegex(CodexFailed, "too long"):
            self.ask(self.codex(call_timeout_seconds=0.1))
        self.assertEqual([p for p in os.listdir(str(self.root)) if p.startswith("codex-") and p != "codex-home"], [])

    def test_it_gets_the_runs_environment_and_its_tools_are_off(self):
        self.ask()
        environment = (self.home / "env").read_text()
        self.assertNotIn("OPENAI_API_KEY", environment)
        call = (self.home / "calls").read_text().splitlines()[-1]
        for flag in ("features.shell_tool=false", "features.view_image=false", "features.apps=false",
                     'web_search="disabled"', "--ignore-user-config", "--ephemeral"):
            self.assertIn(flag, call)


@unittest.skipUnless(os.access("/usr/bin/sandbox-exec", os.X_OK), "macOS only")
class ProfileTests(TempDirTestCase):
    """The real sandbox with the real profile. `cat` and `tee` stand in for Codex."""

    def setUp(self):
        super().setUp()
        self.home = Path(os.path.realpath(str(self.root))) / "home"
        self.codex_home, self.work = self.home / ".codex", self.home / "state" / "work"
        for folder in (self.codex_home / "skills", self.work):
            folder.mkdir(parents=True)
        for path in (self.home / "secret", self.codex_home / "auth.json", self.codex_home / "config.toml",
                     self.codex_home / "skills" / "mine", self.work / "schema.json"):
            path.write_text("text")

    def run_as(self, program, *arguments):
        command = ["/usr/bin/sandbox-exec", "-D", "BIN=" + program, "-D", "HOME=%s" % self.home,
                   "-D", "CODEX_HOME=%s" % self.codex_home, "-D", "WORK=%s" % self.work, "-f", PROFILE, program]
        return subprocess.run(command + [str(a) for a in arguments], input=b"new", capture_output=True, timeout=20)

    def test_it_reads_its_own_folders_and_nothing_else_of_the_owners(self):
        for path, allowed in ((self.codex_home / "auth.json", True), (self.work / "schema.json", True),
                              (self.codex_home / "config.toml", True), (self.home / "secret", False),
                              (self.codex_home / "skills" / "mine", False)):
            self.assertEqual(self.run_as("/bin/cat", path).returncode == 0, allowed, path)

    def test_it_starts_no_other_program(self):
        self.assertEqual(self.run_as("/usr/bin/env").returncode, 0)
        done = self.run_as("/usr/bin/env", "/bin/cat", self.work / "schema.json")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(done.stdout, b"")

    def test_it_leaves_the_owners_own_codex_settings_as_they_are(self):
        self.assertEqual(self.run_as("/usr/bin/tee", self.codex_home / "auth.json").returncode, 0)
        self.assertNotEqual(self.run_as("/usr/bin/tee", self.codex_home / "config.toml").returncode, 0)
        self.assertEqual((self.codex_home / "config.toml").read_text(), "text")


class RunLimitTests(TempDirTestCase):
    def test_a_run_may_not_read_codexs_folder_wherever_it_is(self):
        config = load_worker_config()
        config.values["codex"] = dict(config["codex"], home="/elsewhere/codex")
        settings = run_settings.build_settings(
            config, places(self.root), worktree=str(self.root / "w"), run_dir=str(self.root / "r"))
        self.assertIn("/elsewhere/codex", settings["sandbox"]["filesystem"]["denyRead"])
        self.assertIn("Read(//elsewhere/codex/**)", settings["permissions"]["deny"])


if __name__ == "__main__":
    unittest.main()
