"""From nothing to an accepted branch, on one machine: the real command, service, worker and git, a real program that
sends tasks, and a pretend `claude`.

One repo is on GitHub (a bare repo stands in for it, and writes down every push) and one is nowhere else. Both go the
same way: found in the code folder, given as a task, approved, worked on, kept here, accepted as a branch, and told to
the program that sent them.
"""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from lightkeeper.common.unix_http import ServiceConnection, ServiceUnreachable
from lightkeeper.common.version import ROOT, tree_files
from lightkeeper.control import keys
from tests.control.support import NODE, Installation, executable, free_ports, read, wait_until, write
from tests.worker.fake_claude import calls, install_fake_claude, set_scenario
from tests.worker.helpers import git, make_origin_and_clone

ON_GITHUB, ONLY_HERE = "octo/demo", "local.desk/notes"
DONE_WHEN = "A file says hello"
LIMIT = 120


def step_answers(ref):
    """What the pretend agent answers in each step of a run, when it all goes well."""
    criterion = {"id": "A", "ref": ref, "expected": DONE_WHEN, "method": "read it"}
    return {
        "preflight": {"structured_output": {"verdicts": [{
            "id": "JOB_ID", "problem_exists": "yes", "already_done": False, "false_claims": [], "finishable_offline": "yes",
            "needs_forbidden": "none", "done_when_checkable": "all", "size_realistic": True, "duplicate_of": "",
            "verdict": "sound", "what_i_checked": "README.md", "note": "", "counter_evidence": [], "would_stop_agent": False}]}},
        "understand": {"structured_output": {
            "verdict": "confirmed", "evidence": "README.md", "problem": "No greeting", "approach": "Add one", "scope": "one file",
            "risks": [], "ready": True, "criteria": [criterion]}},
        "cross_check": {"structured_output": {"verdict": "confirmed", "evidence": "README.md", "order_holds": True}},
        "implement": {"commit": True, "structured_output": {
            "status": "done", "summary": "Added a greeting", "explanation": "One file", "remaining_work": [], "tests": ["read it"],
            "actions": [], "blockers": [], "risks": [], "follow_ups": []}},
        "verify": {"seen_shell": ["true"], "structured_output": {
            "criteria": [{"id": "A", "result": "met", "evidence": "read it"}], "high_alert": False, "summary": "checked"}},
        "finalize": {"structured_output": {
            "ci": [], "ci_files_without_checks": [{"file": "README.md", "why": "It has no tests."}], "gaps": [], "follow_ups": [], "related": [], "summary": "checked"}}}


@unittest.skipUnless(NODE, "the page needs node")
class WholePath(Installation):
    def setUp(self):
        super().setUp()
        port, page = free_ports(2)
        self.url = "http://127.0.0.1:%d" % port
        self.tree = self.quick_code(port)
        # Everything is in this person's home folder, as the isolation check wants it.
        patch = mock.patch.dict(os.environ, {"HOME": self.root})
        patch.start()
        self.addCleanup(patch.stop)
        os.unlink(os.path.join(self.tools, "git"))  # the real one is in /usr/bin
        self.bin = Path(self.tools)
        install_fake_claude(self.bin, {"projects_dir": self.transcripts()})
        self.gh_calls = os.path.join(self.root, "gh.calls")
        # The check before a job reads the repository's pull requests. A read is kept apart; anything else is a call.
        self.gh_reads = os.path.join(self.root, "gh.reads")
        executable(os.path.join(self.tools, "gh"),
                   '#!/bin/sh\n[ "$1" = auth ] && exit 0\n'
                   'if [ "$1 $2" = "pr list" ]; then echo "$@" >> "%s"; echo "[]"; else echo "$@" >> "%s"; fi\n'
                   % (self.gh_reads, self.gh_calls))
        self.make_repos()
        write(os.path.join(self.home.settings, "settings.json"), json.dumps({"service": {"port": port}, "page": {"port": page}}))

    def quick_code(self, port):
        """All that is shipped, with a worker that asks often and does not mind what else this computer is doing."""
        tree = os.path.join(self.root, "whole-tree")
        for relative, path in tree_files(ROOT):
            os.makedirs(os.path.dirname(os.path.join(tree, relative)), exist_ok=True)
            shutil.copyfile(path, os.path.join(tree, relative))
        def change(part, **values):
            file = os.path.join(tree, part, "config.json")
            write(file, json.dumps(dict(json.loads(read(file)), **values)))
        change("queue_service", port=port)
        room = dict(json.loads(read(os.path.join(tree, "worker", "config.json")))["room"], memory_free_percent_min=0,
                    disk_free_gb_min=0, load_per_core_max=1e9)
        change("worker", poll_seconds=0.5, start_gap_seconds=0, delivery_poll_seconds=0.5, live_output_seconds=0.5, room=room)
        return tree

    def make_repos(self):
        self.pushes = os.path.join(self.root, "pushes")
        origin, clone, _ = make_origin_and_clone(Path(self.root) / "github", ON_GITHUB)
        executable(str(origin / "hooks" / "pre-receive"), "#!/bin/sh\ncat >> '%s'\n" % self.pushes)
        self.demo = os.path.join(self.code_dir, "work", "demo")
        os.mkdir(os.path.dirname(self.demo))
        shutil.move(str(clone), self.demo)
        self.notes = os.path.join(self.code_dir, "notes")
        git(["init", "-q", "-b", "main", self.notes])
        write(os.path.join(self.notes, "README.md"), "notes\n")
        git(["add", "-A"], cwd=self.notes)
        git(["commit", "-qm", "first"], cwd=self.notes)
        for repo in (self.demo, self.notes):
            git(["config", "user.name", "You"], cwd=repo)
            git(["config", "user.email", "you@example.com"], cwd=repo)
        git(["init", "-q", os.path.join(self.code_dir, "empty")])

    # ------------------------------------------------------------ the people and programs around it

    def transcripts(self):
        return os.path.join(self.root, ".claude", "projects")

    def agent_will(self, by_node):
        set_scenario(self.bin, {"projects_dir": self.transcripts(), "by_node": by_node})

    def everything_said(self):
        logs = [os.path.join(self.root, "up.log"), os.path.join(self.home.logs, "worker.log")]
        said = ["== %s\n%s" % (path, read(path)[-4000:]) for path in logs]
        events = [event["summary"] for event in self.ask("GET", "/v1/events?limit=1000")["events"]][-30:]
        return "\n".join(said + ["== trace"] + events + [json.dumps(self.ask("GET", "/v1/workers"))])

    def ask(self, method, path, body=None):
        """As the page does, with the owner's key."""
        return ServiceConnection("unix:" + self.home.service_socket, keys.read(self.home, "page"), 20).json(method, path, body)

    def job(self, job_id):
        return self.ask("GET", "/v1/jobs/" + job_id)["job"]

    def ends_up(self, job_id, status):
        """The job, once it got there."""
        def there():
            try:
                job = self.job(job_id)
            except ServiceUnreachable:
                return None  # everything is being restarted
            if job["status"] in ("failed", "disposition_pending"):
                # Only now: it asks the service, which a restart can take away in the middle of a passing wait.
                self.fail("%s\n%s\n%s" % (job["status"], job["note"], self.everything_said()))
            return job["status"] == status and job
        return wait_until(there, LIMIT, lambda: "%s\n%s" % (self.job(job_id), self.everything_said()))

    def start_a_source(self):
        """The example that is in the repository, with a folder of tasks and a key of its own."""
        made = subprocess.run([sys.executable, "-m", "queue_service", "keys", "create", "folder", "--role", "source",
                               "--source", "folder", "--out", os.path.join(self.root, "folder.env"), "--home", self.home.root],
                              cwd=self.tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertEqual(made.returncode, 0, made.stdout)
        self.tasks = os.path.join(self.root, "my-tasks")

    def offer(self, ref, repo):
        write(os.path.join(self.tasks, ref + ".md"),
              "# Say hello\nRepo: %s\n\nThere is a greeting.\n\n## Done when\n- %s\n" % (repo, DONE_WHEN))

    def sync(self):
        """One round of that program: what it said."""
        done = subprocess.run([sys.executable, os.path.join(ROOT, "examples", "folder_connector.py"), self.tasks], text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60,
                              env={"PATH": "/usr/bin:/bin", "LIGHTKEEPER_URL": self.url,
                                   "LIGHTKEEPER_KEY_FILE": os.path.join(self.root, "folder.env")})
        self.assertEqual(done.returncode, 0, done.stdout)
        return done.stdout.splitlines()

    def approve(self, ref):
        path = "/v1/sources/folder/tasks/" + ref
        task = self.ask("GET", path)["task"]
        self.assertTrue(task["can_start"], task["why_not"])
        return self.ask("POST", path + "/approve", {"revision": task["revision"]})["job"]["id"]

    def accept_as_branch(self, job):
        packet = self.ask("GET", "/v1/jobs/%s/review_packet" % job["id"])
        self.assertEqual(packet["accept_blockers"], [])
        self.ask("POST", "/v1/jobs/%s/accept" % job["id"], {
            "head_sha": job["head_sha"], "how": "branch", "packet_digest": packet["packet_digest"],
            "refs": packet["eligible_refs_after_merge"]})
        return self.ends_up(job["id"], "delivered")

    def branches(self, repo):
        return git(["for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads/"], cwd=repo).splitlines()

    def running(self):
        """`init` and `up`, until this machine has proved itself and said what it holds."""
        self.init()
        process = self.up()
        wait_until(lambda: "Running." in self.up_said() or process.poll() is not None, 60, self.up_said)
        self.assertIsNone(process.poll(), self.up_said())

        def ready():
            workers = self.ask("GET", "/v1/workers")["workers"]
            return workers and workers[0]["state"] == "ready" and workers[0]["about"] and workers[0]
        return wait_until(ready, LIMIT, self.everything_said)

    # ------------------------------------------------------------ the tests

    def test_from_nothing_to_a_branch_you_accepted_and_a_source_that_knows(self):
        machine = self.running()
        self.assertEqual(machine["repos"], [ONLY_HERE, ON_GITHUB])
        facts = {fact["path"]: (fact["repo"], fact["ways"]) for fact in machine["about"]["repo_facts"] if not fact["problem"]}
        self.assertEqual(facts, {self.demo: (ON_GITHUB, ["branch", "pull_request"]), self.notes: (ONLY_HERE, ["branch"])})
        self.assertIn("It has no commits yet", self.command("status")[1])

        self.start_a_source()
        self.offer("greet-demo", ON_GITHUB)
        self.offer("greet-notes", ONLY_HERE)
        self.assertEqual(self.sync(), [])
        before = {repo: self.branches(repo) for repo in (self.demo, self.notes)}
        for ref, repo in (("greet-demo", self.demo), ("greet-notes", self.notes)):
            with self.subTest(ref=ref):
                self.agent_will(step_answers("folder:" + ref))
                job = self.ends_up(self.approve(ref), "in_review")
                # Nothing is anywhere but on this machine, and the person's own folder is as it was.
                self.assertFalse(os.path.exists(self.pushes) or os.path.exists(self.gh_calls))
                self.assertEqual(self.branches(repo), before[repo])
                self.assertEqual(git(["worktree", "list"], cwd=repo).count("\n"), 0)
                self.assertIn("change-first.txt", self.ask("GET", "/v1/jobs/%s/result" % job["id"])["result"]["diff"])
                self.assertIn("%s delivered " % ref, self.sync())

                job = self.accept_as_branch(job)
                self.assertEqual(set(self.branches(repo)) - set(before[repo]), {"%s %s" % (job["branch"], job["head_sha"])})
                self.assertEqual(git(["show", "--stat", "--format=%an <%ae>", job["head_sha"]], cwd=repo).splitlines()[0],
                                 "You <you@example.com>")
                self.assertEqual(git(["status", "--porcelain"], cwd=repo), "")
                self.assertEqual(self.sync()[-1], "%s finished " % ref)
                self.assertTrue(os.path.exists(os.path.join(self.tasks, "done", ref + ".md")))
        self.assertFalse(os.path.exists(self.pushes) or os.path.exists(self.gh_calls), "a branch goes nowhere else")
        # Only the repository on GitHub was asked about, and only for its list.
        for line in read(self.gh_reads).splitlines():
            self.assertRegex(line, r"^pr list --repo=%s --state=(open|merged) --limit=[0-9]+ --json=[A-Za-z,]+$" % ON_GITHUB)
        self.assertEqual(self.command("down")[0], 0)
        for call in calls(self.bin):
            self.assertFalse(call["cwd"].startswith(self.code_dir), "no agent works in a person's folder")

    def test_a_restart_waits_for_the_agent_and_its_work_is_kept(self):
        self.running()
        answers = step_answers("JOB_ID")
        answers["implement"]["sleep_seconds"] = 6
        answers["understand"]["structured_output"]["criteria"][0]["expected"] = "Say hello."
        self.agent_will(answers)
        added = ServiceConnection("unix:" + self.home.service_socket, keys.read(self.home, "cli"), 20).json(
            "POST", "/v1/jobs", {"repo": ONLY_HERE, "title": "Greet", "prompt": "Say hello."})["job"]
        self.ask("POST", "/v1/jobs/%s/release" % added["id"], {})
        self.ends_up(added["id"], "running")
        worker = json.loads(read(self.home.up_file))["worker"]["pid"]
        code, out, err = self.command("restart")
        self.assertEqual((code, err), (0, ""), out)
        job = self.ends_up(added["id"], "in_review")
        self.assertEqual(job["attempt"], 1)
        wait_until(lambda: json.loads(read(self.home.up_file)).get("worker", {}).get("pid") not in (None, worker), LIMIT, self.everything_said)
        self.accept_as_branch(job)
        self.assertIn(job["branch"], " ".join(self.branches(self.notes)))


if __name__ == "__main__":
    unittest.main()
