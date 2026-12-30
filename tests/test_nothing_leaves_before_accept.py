"""The promise (SECURITY.md): nothing an agent made is published until it is accepted. No branch, no pull
request, no comment.

The real service and a real worker, over HTTP, against a real origin that writes down every push it gets and
a `gh` that writes down every call. Whatever kind of work is done, both lists stay empty until somebody
accepts, and what then arrives is only what was accepted.
"""
from __future__ import annotations

import json
import re
import stat
import sys
import unittest
from pathlib import Path

from tests.queue_service.test_api import ServerTestCase
from tests.worker.helpers import git, push_from_seed
from tests.worker.test_check_loop import ANSWER
from tests.worker.test_graph_runner import IMPLEMENT, ORDER, PASS, SUCCESS_3, UNDERSTOOD
from tests.worker.test_loop import LoopTestCase as _LoopTestCase
from tests.worker.test_research_loop import REPORT
from worker import config as worker_config
from worker.pull_requests import GhPullRequestOpener
from worker.service_client import HttpServiceClient

ROOT = Path(__file__).resolve().parent.parent
GH = r'''#!%s
import json, sys
from pathlib import Path
here = Path(__file__).resolve().parent
args, body = sys.argv[1:], sys.stdin.read()
if args[:2] == ["auth", "token"]:
    sys.exit(0)  # asked on this machine only: is somebody signed in?
with open(str(here / "gh.calls"), "a") as handle:
    handle.write(json.dumps({"args": args, "body": body}) + "\n")
if args[:2] == ["pr", "list"]:
    print("[]")
elif args[:2] == ["pr", "view"]:
    print(json.dumps({"baseRefName": "main"}))
elif args[:2] == ["pr", "create"]:
    print("https://github.com/octo/demo/pull/7")
''' % sys.executable
PUBLISHING = ("worker.pushed", "worker.branch_made", "worker.pr_created", "worker.pr_commented", "worker.pr_base_changed")


class PromiseTestCase(_LoopTestCase):
    config_overrides = {}

    def setUp(self):
        super().setUp()
        self.api = ServerTestCase("request")
        self.api.config_overrides = self.config_overrides
        self.api.setUp()
        self.addCleanup(self.api.tearDown)
        self.jobs, self.host = self.api.fixture.jobs, self.api.fixture.host
        self.service = HttpServiceClient("http://127.0.0.1:%d" % self.api.port, self.api.buildbox, 10)
        self.outside = self.root / "outside"
        self.outside.mkdir()
        self.program(self.outside / "gh", GH)
        self.program(self.origin / "hooks" / "pre-receive", "#!/bin/sh\ncat >> '%s'\n" % (self.outside / "pushes"))
        self.new_worker()

    @staticmethod
    def program(path, text):
        path.write_text(text)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)

    def new_worker(self):
        self.prs = GhPullRequestOpener(str(self.outside / "gh"), worker_config.git_environment(), str(self.outside), 30)
        self.build(report_retry_seconds=0, network_retry_seconds=[], service_wait_seconds=[0, 0])

    def lines(self, name):
        path = self.outside / name
        return path.read_text().splitlines() if path.exists() else []

    def pushes(self):
        return self.lines("pushes")

    def gh_calls(self):
        return [json.loads(line) for line in self.lines("gh.calls")]

    def job(self, job_id):
        return self.jobs.get_job(job_id)

    def refs(self, repo):
        return git(["for-each-ref", "--format=%(refname)", "refs/heads/"], cwd=repo).split()

    def assert_nothing_left(self):
        self.assertEqual(self.pushes(), [])
        self.assertEqual(self.gh_calls(), [])
        self.assertEqual(self.host.calls, [])
        self.assertEqual(self.refs(self.origin), ["refs/heads/main"])
        self.assertEqual(self.refs(self.clone), ["refs/heads/main"])
        kinds = {event["kind"] for event in self.api.fixture.events()}
        self.assertEqual(kinds & set(PUBLISHING), set())

    def work(self, times=1):
        for _ in range(times):
            self.assertTrue(self.worker.run_once())
            # Beside the lanes the worker asks for something to deliver, all the time.
            self.assertFalse(self.worker.deliveries.run_one())

    def post(self, job_id, what, **body):
        status, answer = self.api.request("POST", "/v1/jobs/%s/%s" % (job_id, what), self.api.approver, body)
        self.assertEqual(status, 200, answer)
        return answer["job"]

    def accept(self, job_id, how, **body):
        job = self.post(job_id, "accept", head_sha=self.job(job_id)["head_sha"], how=how, **body)
        self.assertEqual(job["status"], "delivering")
        self.assertTrue(self.worker.deliveries.run_one())
        return self.job(job_id)


class NothingLeaves(PromiseTestCase):
    def test_a_first_round_stays_here_until_it_is_accepted_and_then_only_that_commit_goes(self):
        job_id = self.api.add_released_job()["id"]
        self.work()
        job = self.job(job_id)
        self.assertEqual((job["status"], job["pr_url"]), ("in_review", None))
        self.assert_nothing_left()
        job = self.accept(job_id, "pull_request")
        self.assertEqual((job["status"], job["pr_url"]), ("pr_open", "https://github.com/octo/demo/pull/7"))
        self.assertEqual(self.pushes(), ["%s %s refs/heads/%s" % ("0" * 40, job["head_sha"], job["branch"])])
        self.assertEqual([call["args"][:2] for call in self.gh_calls()], [["pr", "list"], ["pr", "create"]])

    def test_a_branch_goes_into_your_own_repo_and_nowhere_else(self):
        job_id = self.api.add_released_job()["id"]
        self.work()
        self.assert_nothing_left()
        job = self.accept(job_id, "branch")
        self.assertEqual(job["status"], "delivered")
        self.assertEqual(git(["rev-parse", "refs/heads/" + job["branch"]], cwd=self.clone), job["head_sha"])
        self.assertEqual((self.pushes(), self.gh_calls(), self.host.calls), ([], [], []))

    def test_the_rounds_after_a_send_back_stay_here_too(self):
        job_id = self.api.add_released_job()["id"]
        self.work()
        self.post(job_id, "send_back", note="Say it differently.")
        self.work()
        self.assertEqual((self.job(job_id)["status"], self.job(job_id)["round"]), ("in_review", 1))
        self.assert_nothing_left()

    def test_work_on_an_open_pull_request_does_not_reach_it_before_the_next_accept(self):
        job_id = self.api.add_released_job()["id"]
        self.work()
        first = self.accept(job_id, "pull_request")
        left = self.pushes(), self.gh_calls()
        self.post(job_id, "send_back", note="Say it differently.")
        self.work()
        again = self.job(job_id)
        self.assertEqual((again["status"], again["pr_url"]), ("in_review", first["pr_url"]))
        self.assertNotEqual(again["head_sha"], first["head_sha"])
        self.assertEqual((self.pushes(), self.gh_calls()), left)
        done = self.accept(job_id, "pull_request")
        self.assertEqual(done["status"], "pr_open")
        self.assertEqual(self.pushes()[1:], ["%s %s refs/heads/%s" % (first["head_sha"], done["head_sha"], done["branch"])])

    def test_a_session_that_fixes_a_refused_merge_publishes_nothing_itself(self):
        job_id = self.api.add_released_job()["id"]
        self.work()
        job = self.accept(job_id, "pull_request")
        push_from_seed(self.seed, "change-first.txt", "someone else's\n")
        self.host.add(job["pr_url"], job["branch"], job["head_sha"])
        self.host.fail_merge_with = "the merge commit cannot be cleanly created"
        status, _ = self.api.request("POST", "/v1/jobs/%s/merge" % job_id, self.api.approver, {"head_sha": job["head_sha"]})
        self.assertEqual(status, 502)
        status, answer = self.api.request("POST", "/v1/fixes", self.api.approver, {"job_ids": [job_id]})
        self.assertEqual((status, answer["handed"]), (201, [job_id]), answer)
        left, kinds = (self.pushes(), self.gh_calls()), len(self.api.fixture.events())
        self.scenario(structured_output={"summary": "Both kept.", "fixes": [
            {"n": 1, "summary": "Kept both.", "change": "Keep both", "base_branch": "", "left": ""}]},
            shell=["printf 'both\\n' > 1-demo/change-first.txt"])
        self.work()
        fixed = self.job(job_id)
        self.assertEqual((fixed["status"], fixed["fix_job"]), ("in_review", None), fixed["note"])
        self.assertNotEqual(fixed["head_sha"], job["head_sha"])
        self.assertEqual((self.pushes(), self.gh_calls()), left)
        self.assertEqual({event["kind"] for event in self.api.fixture.events()[kinds:]} & set(PUBLISHING), set())

    def test_a_plan_its_runs_and_its_check_stay_here(self):
        block = REPORT["blocks"][0]
        report = dict(REPORT, blocks=[dict(block, tickets=block["tickets"][:1]),
                                      dict(block, title="Say goodbye", tickets=block["tickets"][1:])])
        parent = self.api.add_released_job(kind="research", ticket_refs=block["tickets"])["id"]
        self.scenario(structured_output=report)
        self.work()
        stored = self.jobs.read_research_report(parent, 1)
        runs = self.jobs.approve_plan(self.api.fixture.approver, parent, {"sha256": stored["sha256"]})["jobs"]
        self.scenario(shell=["echo $PWD > $(basename $PWD).txt"])
        self.work(2)
        self.assertEqual({self.job(run["id"])["status"] for run in runs}, {"in_review"})
        met = dict(ANSWER["runs"][0]["criteria"][0])
        self.scenario(structured_output=dict(ANSWER, runs=[{"block": n, "criteria": [met], "alerts": []} for n in (1, 2)]))
        self.work()
        check, = self.jobs.list_jobs(["checked"])
        self.assertEqual(self.jobs.read_check_report(check["id"], 1)["verdict"], "pass")
        self.assert_nothing_left()

    def test_a_worker_that_restarts_with_a_finished_result_publishes_nothing(self):
        job_id = self.api.add_released_job()["id"]
        report = self.service.report
        self.service.report = lambda *_: (_ for _ in ()).throw(SystemExit(1))
        with self.assertRaises(SystemExit):
            self.worker.run_once()
        self.service.report = report
        self.new_worker()
        self.worker.run_once()
        self.assertFalse(self.worker.deliveries.run_one())
        self.assertEqual(self.job(job_id)["status"], "in_review", self.job(job_id)["note"])
        self.assert_nothing_left()

    def test_what_was_rejected_or_cancelled_never_leaves(self):
        rejected, cancelled = (self.api.add_released_job()["id"] for _ in range(2))
        self.work(2)
        self.post(rejected, "reject")
        self.post(cancelled, "send_back", note="Again.")
        self.post(cancelled, "cancel")
        self.post(cancelled, "reject")
        self.worker.run_once()
        self.assertFalse(self.worker.deliveries.run_one())
        self.assert_nothing_left()


class CheckedRunTestCase(PromiseTestCase):
    """As shipped: a job is understood, built and checked in sessions of its own."""
    config_overrides = {"graph": {"repos": ["*"]}}

    def run_checked(self, job_id, **criterion):
        """The one run, from its first session to a result to read."""
        answers = dict(SUCCESS_3, understand=dict(UNDERSTOOD, criteria=[dict(ORDER["criteria"][0], **criterion)]),
                       implement=IMPLEMENT, verify=PASS)
        original = self.worker.runner.run_turn

        def turn(request, stop):
            node = self.service.assignment(job_id)["node"]
            self.scenario(commit=node == "implement", structured_output=answers[node])
            done = original(request, stop)
            if node == "verify":
                path = self.root / "projects" / "-fake-project" / (request.session_id + ".jsonl")
                with path.open("a") as transcript:
                    for role, part in (("assistant", dict(type="tool_use", id="t1", name="Bash", input=dict(command="true"))),
                                       ("user", dict(type="tool_result", tool_use_id="t1", is_error=False))):
                        transcript.write(json.dumps(dict(sessionId=request.session_id, type=role,
                                                         message=dict(content=[part]))) + "\n")
            return done
        self.worker.runner.run_turn = turn
        self.work()
        job = self.job(job_id)
        self.assertEqual(job["status"], "in_review", job["note"])
        return job


class NothingLeavesAVerifiedRun(CheckedRunTestCase):
    def test_a_run_that_is_checked_at_every_step_stays_here_until_it_is_accepted(self):
        job_id = self.api.add_released_job()["id"]
        self.run_checked(job_id, ref=job_id)
        self.assert_nothing_left()
        packet = self.jobs.review_packet(job_id)
        self.assertEqual(packet["accept_blockers"], [])
        self.assertEqual(self.accept(job_id, "pull_request", packet_digest=packet["packet_digest"])["status"], "pr_open")
        self.assertEqual(len(self.pushes()), 1)


class NoOtherWayOut(unittest.TestCase):
    """What publishes is in one file, and only an accepted delivery reaches it."""

    ALLOWED = {"delivery.py", "pull_requests.py", "git_workspace.py"}

    def sources(self):
        for path in sorted((ROOT / "worker").glob("**/*.py")):
            yield path, path.read_text(encoding="utf-8")

    def test_only_the_delivery_pushes_or_speaks_to_github(self):
        out = re.compile(r"\.push\(|[\"']push[\"']|send-pack|pr_opener\.|[\"']gh[\"']|gh_bin|\[\"pr\"|\.set_base\(|api\.github\.com")
        found = {path.name for path, text in self.sources() if out.search(text)}
        # __main__ builds the opener, and machine_tools reads where gh is: neither asks it for anything.
        self.assertEqual(found - self.ALLOWED - {"__main__.py", "machine_tools.py"}, set())

    def test_the_delivery_is_started_only_by_the_claim_of_an_accepted_one(self):
        named = {path.name for path, text in self.sources() if re.search(r"\bdelivery\b.*import|import.*\bdelivery\b", text)}
        self.assertEqual(named, {"loop.py"})
        loop = (ROOT / "worker" / "loop.py").read_text(encoding="utf-8")
        code = re.sub(r"#.*", "", loop)
        for known in ("self.deliveries.start(", "self.deliveries.ways_out(", "self.deliveries.at_work", "Deliveries(self)"):
            code = code.replace(known, "")
        self.assertEqual(re.findall(r"[^\n]*deliver(?:y|ies)[^\n]*\(", code), [])
        delivery = (ROOT / "worker" / "delivery.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"\bdeliver\(", delivery)), 2, "one definition and one call")


if __name__ == "__main__":
    unittest.main()
