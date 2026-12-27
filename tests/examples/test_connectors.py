"""The example connectors, run as a person runs them: programs of their own, against the real service, with a `gh` that
is a script of ours."""
from __future__ import annotations

import http.client
import json
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from lightkeeper.common.key_file import read_key
from queue_service.config import load_config

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
REPO = "octo/demo"

GH = """#!%s
import json, os, sys
words = sys.argv[1:]
with open(os.environ["GH_LOG"], "a") as log:
    log.write(json.dumps(words) + "\\n")
if words[:2] == ["issue", "list"]:
    if not os.path.exists(os.environ["GH_ISSUES"]):
        sys.exit("gh: not signed in")
    print(open(os.environ["GH_ISSUES"]).read())
elif os.environ.get("GH_CANNOT_CLOSE"):
    sys.exit("gh: not allowed")
""" % sys.executable


class ExampleCase(unittest.TestCase):
    """The service is a process of its own here, and every key is made by the command a person would use."""

    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp(prefix="lkw.", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(self.folder), True)
        self.home = str(self.folder / "home")
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        self.approver = self.make_key("page", "--role", "approver")
        self.reader = self.make_key("reader", "--role", "reader")
        worker = self.make_key("buildbox-worker", "--role", "worker", "--machine", "buildbox")
        self.service_log = open(str(self.folder / "service.log"), "wb")
        self.addCleanup(self.service_log.close)
        service = subprocess.Popen([sys.executable, "-m", "queue_service", "serve", "--home", self.home, "--port", str(self.port)],
                                   cwd=str(ROOT), stderr=self.service_log, stdout=self.service_log)
        self.addCleanup(service.wait, 20)
        self.addCleanup(service.terminate)
        self.wait_for_service(service)
        self.request("POST", "/v1/workers/heartbeat", worker, {"state": "ready", "repos": [REPO]})
        # A proxy that would be given the key, if any of them asked it.
        self.environ = {"PATH": "%s:/usr/bin:/bin" % (self.folder / "bin"),
                        "LIGHTKEEPER_URL": "http://127.0.0.1:%d" % self.port, "http_proxy": "http://127.0.0.1:9"}
        self.use_key("example-key", "--role", "source", "--source", "example")

    def wait_for_service(self, service):
        ends = time.monotonic() + 30
        while time.monotonic() < ends and service.poll() is None:
            try:
                return self.request("GET", "/healthz", None)
            except OSError:
                time.sleep(0.05)
        self.fail((self.folder / "service.log").read_text())

    def make_key(self, name, *words):
        """The file that the command wrote, whose path it prints."""
        done = subprocess.run([sys.executable, "-m", "queue_service", "keys", "create", name, *words, "--home", self.home],
                              cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return pathlib.Path(done.stdout.decode().strip())

    def use_key(self, name, *words):
        self.source = self.make_key(name, *words)
        self.environ["LIGHTKEEPER_KEY_FILE"] = str(self.source)

    def request(self, method, path, key, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        self.addCleanup(connection.close)
        connection.request(method, path, None if body is None else json.dumps(body).encode(), dict(
            {"Authorization": "Bearer " + read_key(str(key))} if key else {}, **{"Content-Type": "application/json"}))
        answer = connection.getresponse()
        return answer.status, json.loads(answer.read())

    def run_example(self, name, *words, text="", expect=0):
        done = subprocess.run([sys.executable, str(EXAMPLES / name)] + [str(word) for word in words], env=self.environ,
                              input=text.encode(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        said = done.stdout.decode()
        self.assertEqual(done.returncode, expect, said)
        self.assertNotIn(read_key(str(self.source)), said)
        return said

    def tasks(self):
        status, data = self.request("GET", "/v1/sources/tasks?closed=1", self.reader)
        self.assertEqual(status, 200, data)
        return {task["ref"]: task for task in data["tasks"]}

    def press(self, ref, what):
        body = {"revision": self.tasks()[ref]["revision"]} if what in ("approve", "decline") else {}
        status, data = self.request("POST", "/v1/sources/example/tasks/%s/%s" % (ref, what), self.approver, body)
        self.assertIn(status, (200, 201), data)
        return data


class FolderTests(ExampleCase):
    def setUp(self):
        super().setUp()
        self.inbox = self.folder / "tasks"
        self.inbox.mkdir()
        (self.inbox / "login.md").write_text(
            "# Say why a sign-in failed\nRepo: %s\n\nThe page shows the reason.\n\n## Done when\n- A wrong password shows a message\n" % REPO)
        (self.inbox / "tidy.json").write_text(json.dumps({"title": "Tidy up", "repo": REPO, "actor": "owner"}))

    def test_a_file_is_offered_and_moves_away_once_it_is_done(self):
        self.run_example("folder_connector.py", self.inbox)
        login, tidy = self.tasks()["login"], self.tasks()["tidy"]
        self.assertEqual((login["title"], login["repo"], login["outcome"], login["done_when"], login["can_start"]),
                         ("Say why a sign-in failed", REPO, "The page shows the reason.", ["A wrong password shows a message"], True))
        self.assertFalse(tidy["can_start"])
        self.press("login", "approve")
        self.press("tidy", "finish")
        said = self.run_example("folder_connector.py", self.inbox)
        self.assertIn("login approved", said)
        self.assertEqual(sorted(path.name for path in self.inbox.glob("*.*") if path.suffix), ["login.md"])
        self.assertTrue((self.inbox / "done" / "tidy.json").exists())
        self.assertEqual(self.run_example("folder_connector.py", self.inbox), "")  # news is read once

    def test_a_declined_file_stays_on_offer_so_that_it_can_be_restored(self):
        self.run_example("folder_connector.py", self.inbox)
        self.press("login", "decline")
        self.run_example("folder_connector.py", self.inbox)
        item, = self.request("GET", "/v1/trash", self.approver)[1]["items"]
        self.assertEqual(self.request("POST", "/v1/trash/%d/restore" % item["n"], self.approver, {})[0], 200)
        self.assertEqual(self.tasks()["login"]["state"], "open")

    def test_a_cursor_of_another_database_is_not_used(self):
        for kept in ("in_0123456789abcdef 99999", "99999"):
            (self.inbox / ".lightkeeper-cursor").write_text(kept)
            self.run_example("folder_connector.py", self.inbox)
            ref = "login" if kept.startswith("in_") else "tidy"
            self.press(ref, "decline")
            self.assertIn(ref + " declined", self.run_example("folder_connector.py", self.inbox))

    def test_a_deleted_file_is_taken_back_and_a_bad_one_is_named(self):
        self.run_example("folder_connector.py", self.inbox)
        (self.inbox / "tidy.json").unlink()
        (self.inbox / "odd.json").write_text(json.dumps({"title": "Odd", "repo": "no-slash"}))
        self.assertIn("not taken: odd: repo", self.run_example("folder_connector.py", self.inbox))
        self.assertEqual({ref: task["state"] for ref, task in self.tasks().items()}, {"login": "open", "tidy": "withdrawn"})

    def test_without_a_key_or_a_service_it_says_so_in_words(self):
        self.environ["LIGHTKEEPER_URL"] = "http://127.0.0.1:9"
        for name in ("folder_connector.py", "github_issues_connector.py", "send_a_brain_dump.py"):
            self.assertIn("nothing answers at http://127.0.0.1:9", self.run_example(name, self.inbox, expect=1).lower(), name)
        self.environ["LIGHTKEEPER_KEY_FILE"] = str(self.folder / "gone.env")
        for name in ("folder_connector.py", "github_issues_connector.py", "send_a_brain_dump.py"):
            said = self.run_example(name, self.inbox, expect=1)
            self.assertIn("There is no key to use", said, name)
            self.assertNotIn("Traceback", said, name)

    def test_a_refusal_is_said_in_the_services_own_words(self):
        self.use_key("wrong", "--role", "sender")
        self.assertIn("/v1", self.run_example("folder_connector.py", self.inbox, expect=1))


class GithubTests(ExampleCase):
    def setUp(self):
        super().setUp()
        (self.folder / "bin").mkdir()
        gh = self.folder / "bin" / "gh"
        gh.write_text(GH)
        gh.chmod(0o755)
        self.issues, self.log_of_gh = self.folder / "issues.json", self.folder / "gh.log"
        self.environ.update(GH_ISSUES=str(self.issues), GH_LOG=str(self.log_of_gh))
        self.issues.write_text(json.dumps([
            {"number": 12, "title": "Sign-in fails", "body": "It says nothing.", "url": "https://github.com/octo/demo/issues/12"},
            {"number": 13, "title": "No body", "body": None, "url": "https://github.com/octo/demo/issues/13"}]))

    def calls(self):
        return [json.loads(line) for line in self.log_of_gh.read_text().splitlines()]

    def test_issues_are_offered_and_closed_when_their_work_is_accepted(self):
        self.run_example("github_issues_connector.py", REPO)
        task = self.tasks()["octo.demo-12"]
        self.assertEqual((task["title"], task["outcome"], task["repo"], task["can_start"]),
                         ("Sign-in fails", "It says nothing.", REPO, True))
        self.press("octo.demo-13", "finish")
        self.run_example("github_issues_connector.py", REPO)
        self.assertEqual(self.calls()[-1][:5], ["issue", "close", "13", "-R", REPO])
        self.assertEqual(len([call for call in self.calls() if call[1] == "close"]), 1)

    def test_an_issue_that_could_not_be_closed_is_said_on_its_task(self):
        self.run_example("github_issues_connector.py", REPO)
        self.press("octo.demo-13", "finish")
        self.environ["GH_CANNOT_CLOSE"] = "1"
        self.run_example("github_issues_connector.py", REPO)
        self.assertIn("could not close the issue", self.tasks()["octo.demo-13"]["problem"])
        source, = self.request("GET", "/v1/sources", self.reader)[1]["sources"]
        self.assertEqual((source["name"], source["state"]), ("GitHub issues", "connected"))

    def test_a_sign_in_that_ran_out_takes_nothing_back_and_shows_on_the_page(self):
        self.run_example("github_issues_connector.py", REPO)
        saved = self.issues.read_text()
        self.issues.unlink()
        self.assertIn("signed in", self.run_example("github_issues_connector.py", REPO, expect=1))
        self.assertEqual({task["state"] for task in self.tasks().values()}, {"open"})
        self.assertEqual(self.request("GET", "/v1/sources", self.reader)[1]["sources"][0]["state"], "trouble")
        self.issues.write_text(saved)
        self.run_example("github_issues_connector.py", REPO)
        self.assertEqual(self.request("GET", "/v1/sources", self.reader)[1]["sources"][0]["state"], "connected")


class DocsTests(ExampleCase):
    """The page that teaches this is run as it stands."""
    page = (EXAMPLES.parent / "docs" / "connections.md").read_text(encoding="utf-8")

    def test_the_connector_on_the_page_works(self):
        self.use_key("home-tasks", "--role", "source", "--source", "home-tasks")
        program = self.folder / "my_connector.py"
        program.write_text(re.search(r"^```python\n(.*?)^```$", self.page, re.S | re.M).group(1))
        self.assertIn("'accepted': ['demo-1']", self.run_example(program))
        task = self.tasks()["demo-1"]
        self.assertTrue(task["can_start"])
        status, data = self.request("POST", "/v1/sources/home-tasks/tasks/demo-1/approve", self.approver,
                                    {"revision": task["revision"]})
        self.assertEqual(status, 201, data)
        self.assertIn("'what': 'approved'", self.run_example(program))

    def test_every_field_state_and_limit_is_on_the_page(self):
        from queue_service.task_sources.shape import ACTORS, FIELDS, PURPOSES, TRUSTS, WORKS
        settings = load_config()["task_sources"]
        for word in FIELDS + ACTORS + PURPOSES + TRUSTS + WORKS:
            self.assertIn("`%s`" % word, self.page)
        for key in ("sync_tasks_max", "open_max", "changes_daily_max", "sources_max"):
            self.assertIn("{:,}".format(settings[key]), self.page)
        for key in ("title_max", "outcome_max", "why_max", "url_max", "id_max", "label_max", "line_max", "idea_max"):
            self.assertIn("{:,}".format(settings["limits"][key]), self.page)


class BrainDumpTests(ExampleCase):
    def test_a_text_is_saved_once(self):
        self.use_key("dumps", "--role", "source", "--source", "dumps", "--can", "dumps")
        self.assertEqual(self.run_example("send_a_brain_dump.py", "After the meeting", text="Make the login page say why."), "Saved.\n")
        self.assertIn("already", self.run_example("send_a_brain_dump.py", "After the meeting", text="Make the login page say why."))
        dumps = self.request("GET", "/v1/task_lake", self.reader)[1]["dumps"]
        self.assertEqual([(dump["title"], dump["text"]) for dump in dumps], [("After the meeting", "Make the login page say why.")])

    def test_it_says_when_nothing_answers(self):
        self.environ["LIGHTKEEPER_URL"] = "http://127.0.0.1:9"
        self.assertIn("Is Lightkeeper running?", self.run_example("send_a_brain_dump.py", "x", text="y", expect=1))
