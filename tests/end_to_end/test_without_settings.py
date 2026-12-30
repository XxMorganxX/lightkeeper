"""One person, one machine, no settings folder: every shipped default at once, from nothing to a result that is a
branch in their own clone.

The service and the worker are real programs in a home folder of their own, and they talk over the service's
socket. Only claude is a pretend one, which passes the isolation check because that is what it pretends."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from lightkeeper.common import key_file, private_files
from lightkeeper.common.paths import Home
from lightkeeper.common.unix_http import ServiceConnection
from lightkeeper.control import checks, setup, worker_tool
from lightkeeper.control.words import load_config
from lightkeeper.settings import Settings
from tests.worker import fake_claude
from tests.worker.helpers import git, make_origin_and_clone
from tests.worker.test_graph_runner import FINAL, HOLDS, IMPLEMENT, ORDER, PASS, UNDERSTOOD

ROOT = Path(__file__).resolve().parent.parent.parent
SOUND = {"problem_exists": "yes", "already_done": False, "false_claims": [], "finishable_offline": "yes",
         "needs_forbidden": "none", "done_when_checkable": "all", "size_realistic": True, "duplicate_of": "",
         "verdict": "sound", "what_i_checked": "README.md", "note": "", "counter_evidence": [], "would_stop_agent": False}

# Answers each session by the step it is for, which its own run folder says.
CLAUDE = r'''#!%s
import json, re, subprocess, sys
from pathlib import Path
here = Path(__file__).resolve().parent
argv = sys.argv[1:]
if "--settings" not in argv:
    if argv[:1] == ["auth"]:
        print(json.dumps({"loggedIn": True}))
        sys.exit(0)
    sys.exit(subprocess.run([str(here / "inner" / "claude")] + argv).returncode)
prompt = sys.stdin.read()
run = Path(argv[argv.index("--settings") + 1]).parent / "run.json"
meta = json.loads(run.read_text())
answers = json.loads((here / "answers.json").read_text())
answer = answers.get(meta["node"])
job = meta["job_id"]
answer = json.loads(json.dumps(answer).replace("JOB", job or ""))
(here / "inner" / "scenario.json").write_text(json.dumps({
    "projects_dir": answers["projects"], "commit": meta["node"] == "implement", "structured_output": answer}))
done = subprocess.run([str(here / "inner" / "claude")] + argv, input=prompt, stdout=subprocess.PIPE, text=True)
if meta["node"] == "verify":
    session = argv[argv.index("--session-id") + 1]
    with open(str(Path(answers["projects"]) / "-fake-project" / (session + ".jsonl")), "a") as transcript:
        for role, part in (("assistant", {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "true"}}),
                           ("user", {"type": "tool_result", "tool_use_id": "t1", "is_error": False})):
            transcript.write(json.dumps({"sessionId": session, "type": role, "message": {"content": [part]}}) + "\n")
sys.stdout.write(done.stdout)
sys.exit(done.returncode)
''' % sys.executable
# This computer may be short of memory or busy just now, which is not what this is about.
WORKER = ("import runpy, sys, worker.room; worker.room.Room.problem = lambda room: None; "
          "runpy.run_module('worker', run_name='__main__')")


class NoSettingsAtAll(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lkw.", dir="/tmp")).resolve()
        self.addCleanup(shutil.rmtree, str(self.root), ignore_errors=True)
        self.account = self.root / "account"
        self.account.mkdir()
        self.home = Home(str(self.account / ".lightkeeper"))
        # Where a person keeps code, and a repo of theirs that is on GitHub (a bare one stands in for it).
        self.clone = self.account / "code" / "demo"
        self.clone.parent.mkdir()
        shutil.move(str(make_origin_and_clone(self.root / "github")[1]), str(self.clone))
        git(["config", "user.name", "You"], cwd=self.clone)
        git(["config", "user.email", "you@example.com"], cwd=self.clone)
        tools = self.root / "tools"
        projects = self.account / ".claude" / "projects"
        fake_claude.install_fake_claude(tools / "inner", {"projects_dir": str(projects)})
        (tools / "claude").write_text(CLAUDE)
        (tools / "claude").chmod(stat.S_IRWXU)
        (tools / "answers.json").write_text(json.dumps({
            "projects": str(projects), "preflight": {"verdicts": [dict(SOUND, id="JOB")]},
            "understand": dict(UNDERSTOOD, criteria=[dict(ORDER["criteria"][0], ref="JOB")]),
            "cross_check": HOLDS, "implement": IMPLEMENT, "verify": PASS, "finalize": FINAL}))
        self.environment = {
            "HOME": str(self.account), "USER": "you", "LOGNAME": "you", "SHELL": "/bin/sh", "LANG": "C.UTF-8", "TMPDIR": "/tmp",
            "PATH": "%s:/usr/bin:/bin" % tools, "PYTHONPATH": str(ROOT), "PYTHONUNBUFFERED": "1", "LIGHTKEEPER_HOME": self.home.root}
        self.tools = tools
        self.processes = {}

    def start(self, name, *argv):
        with open(str(self.root / (name + ".log")), "w") as log:
            process = subprocess.Popen([sys.executable, *argv], cwd=str(self.root), env=self.environment, stdin=subprocess.DEVNULL,
                                       stdout=log, stderr=subprocess.STDOUT)
        self.processes[name] = process
        self.addCleanup(self.end, process)

    @staticmethod
    def end(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def logs(self):
        return "\n".join("== %s\n%s" % (name, (self.root / (name + ".log")).read_text()[-3000:]) for name in self.processes)

    def until(self, found, seconds=240):
        ends = time.time() + seconds
        while True:
            try:
                answer = found()
            except Exception as error:
                raise AssertionError("%r\n%s" % (error, self.logs()))
            if answer:
                return answer
            self.assertLess(time.time(), ends, self.logs())
            for name, process in self.processes.items():
                self.assertIsNone(process.poll(), "%s ended\n%s" % (name, self.logs()))
            time.sleep(0.2)

    def key(self, name, role, *more):
        made = subprocess.run([sys.executable, "-m", "queue_service", "keys", "create", name, "--role", role, "--out", "-", *more],
                              env=self.environment, cwd=str(self.root), stdout=subprocess.PIPE, text=True, check=True)
        return made.stdout.strip()

    def test_a_job_goes_from_the_queue_to_a_branch_you_accepted(self):
        setup.make_folders(self.home)
        key_file.write_key(self.home.key_file("worker"), self.key("desk-worker", "worker", "--machine", "desk"))
        you = ServiceConnection("unix:" + self.home.service_socket, self.key("desk-page", "approver", "--machine", "desk"), 20)
        sender = ServiceConnection("unix:" + self.home.service_socket, self.key("desk-cli", "sender", "--machine", "desk"), 20)

        # What `up` would write for a machine that no settings speak of, but for the code folder, which `init` asks for.
        machine = Settings().machine("desk")
        config = dict(load_config(), tool_folders=[str(self.tools), "/usr/bin", "/bin"])
        facts = checks.look_here(self.home, machine, config)
        written = worker_tool.machine_file("desk", self.home, self.home.service_socket, machine, facts)
        written.update(folders=[str(self.clone.parent)], path=[str(self.tools), "/usr/bin", "/bin"])
        written["tools"]["claude"] = str(self.tools / "claude")
        private_files.write_private_json(self.home.machine_file, written)

        self.start("service", "-m", "queue_service", "serve", "--home", self.home.root, "--port", "0")
        self.until(lambda: os.path.exists(self.home.service_socket))
        self.start("worker", "-c", WORKER, "run", "--home", self.home.root)

        def only_machine():
            found = [one for one in you.json("GET", "/v1/workers")["workers"] if one["online"]]
            # Both are said for a moment at every start: the check is still to come, or under way.
            starting = ("has not run yet", "check is running")
            self.assertFalse([one["reason"] for one in found
                              if one["reason"] and not any(words in one["reason"] for words in starting)])
            return [one for one in found if one["state"] == "ready"]
        here, = self.until(only_machine)
        self.assertEqual((here["machine"], here["repos"], here["sessions_at_once"]), ("desk", ["octo/demo"], 2))
        self.assertIs(here["settings_current"], True)

        job = sender.json("POST", "/v1/jobs", {"repo": "octo/demo", "title": "Add a greeting", "prompt": "Say hello."})["job"]
        self.assertEqual(job["status"], "held")
        you.json("POST", "/v1/jobs/%s/release" % job["id"], {})

        def ended():
            now = you.json("GET", "/v1/jobs/" + job["id"])["job"]
            self.assertNotIn(now["status"], ("failed", "cancelled"), "%s\n%s" % (now["note"], self.logs()))
            return now if now["status"] == "in_review" else None
        done = self.until(ended)
        branch = "refs/heads/" + done["branch"]
        self.assertEqual(git(["for-each-ref", branch], cwd=self.clone), "")

        packet = you.json("GET", "/v1/jobs/%s/review_packet" % job["id"])
        you.json("POST", "/v1/jobs/%s/accept" % job["id"], {"head_sha": done["head_sha"], "how": "branch",
                                                          "packet_digest": packet["packet_digest"]})
        self.until(lambda: you.json("GET", "/v1/jobs/" + job["id"])["job"]["status"] == "delivered")
        self.assertEqual(git(["rev-parse", branch], cwd=self.clone), done["head_sha"])

        # Nothing asked for a settings folder, made one, or spoke of settings.
        self.assertFalse(os.path.exists(self.home.settings))
        kinds = [event["kind"] for event in you.json("GET", "/v1/events?limit=500")["events"]]
        self.assertFalse([kind for kind in kinds if "settings" in kind])
        self.assertEqual(you.json("GET", "/v1/triage/mode")["mode"], "off")
        self.assertEqual(you.json("GET", "/v1/attention")["items"], [])


if __name__ == "__main__":
    unittest.main()
