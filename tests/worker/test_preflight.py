import json
from pathlib import Path
from unittest.mock import Mock

from tests.worker import fake_claude
from tests.worker.helpers import git
from tests.worker.test_loop import LoopTestCase
from worker import preflight
from worker.claude_runner import TurnResult
from worker.loop import RoundFailed


class PreflightTests(LoopTestCase):
    def setUp(self):
        super().setUp()
        from tests.queue_service.test_api import ServerTestCase
        from worker.service_client import HttpServiceClient
        self.server = ServerTestCase()
        self.server.config_overrides = {"graph": {"repos": ["*"]}, "preflight_mode": "enforce"}
        self.server.setUp()
        self.addCleanup(self.server.tearDown)
        self.service = HttpServiceClient("http://127.0.0.1:%d" % self.server.port, self.server.buildbox, 10)
        self.build(setup_commands={"octo/demo": "exit 1"})
        self.job = self.server.add_job(repo="octo/demo")
        self.verdict = dict(id=self.job["id"], verdict="reject", already_done=True, would_stop_agent=True,
                            problem_exists="no", false_claims=["demo is missing"], finishable_offline="yes",
                            needs_forbidden="none", done_when_checkable="all", size_realistic=True, duplicate_of="",
                            counter_evidence=["README.md:1: demo exists"], what_i_checked="README.md", note="done")
        self.scenario(structured_output=dict(verdicts=[self.verdict]))

    def test_compile_has_no_lease_setup_write_tools_or_delivery(self):
        self.assertFalse(self.worker.run_once())
        job = self.server.fixture.jobs.get_job(self.job["id"])
        self.assertEqual(job["status"], "held")
        self.assertEqual(job["preflight"]["decision"], "already_done")
        self.assertEqual(job["preflight"]["checked_sha"], self.origin_branch_sha("main"))
        self.assertIsNone(job["branch"])
        self.assertFalse(self.prs.created)
        self.assertFalse(list(self.worktrees.glob("*")))
        call, = fake_claude.calls(self.bin)
        argv = call["argv"]
        shipped = json.loads((Path(preflight.__file__).parent / "head_verify2.json").read_text())
        self.assertEqual(argv[argv.index("--system-prompt")+1], "\n".join(shipped["head_verify2"]))
        self.assertEqual(argv[argv.index("--model")+1], "opus")
        self.assertEqual(argv[argv.index("--tools")+1].split(","), ["Read", "Glob", "Grep"])
        settings = json.loads(Path(argv[argv.index("--settings")+1]).read_text())
        self.assertEqual(settings["sandbox"]["network"]["allowedDomains"], [])

    def test_the_machine_stays_online_while_a_check_runs(self):
        import threading
        self.build(poll_seconds=0.01)
        beats, seen, alive = threading.Event(), [], []
        heartbeat = self.service.heartbeat
        def beat(repos):
            seen.append(threading.current_thread().name)
            if len(seen) > 2:
                beats.set()
            return heartbeat(repos)
        def slow(*args):
            alive.append(beats.wait(5))
            return dict(error="stop here")
        self.service.heartbeat = beat
        from unittest.mock import patch
        with patch.object(preflight, "run", slow):
            preflight.evaluate(self.worker, dict(job=self.job, token="one", task_key="order", model="opus"))
        self.assertEqual(alive, [True], "no heartbeat while the check ran")
        count = len(seen)
        threading.Event().wait(0.1)
        self.assertEqual(len(seen), count, "the heartbeat outlived the check")

    def test_reuse_only_while_inputs_match(self):
        offer = dict(job=self.job, token="one", task_key="order", model="opus")
        def check():
            result = preflight.evaluate(self.worker, offer)["result"]
            self.assertNotIn("error", result)
            return result
        first = check()
        offer.update(token="next")
        self.assertTrue(check()["cached"])
        self.machine.setup_commands.clear()
        self.assertNotEqual(first["capabilities"], check()["capabilities"])
        offer["job"]["prompt"] += " More detail"
        self.assertFalse(check().get("cached"))
        git(["commit", "--allow-empty", "-m", "base moved"], cwd=self.seed)
        git(["push", "origin", "main"], cwd=self.seed)
        changed = check()
        self.assertNotEqual(first["checked_sha"], changed["checked_sha"])
        self.assertEqual(len(fake_claude.calls(self.bin)), 4)
        with self.assertRaises(RoundFailed):
            self.worker.check_preflight_head({"preflight": dict(first, mode="enforce")}, changed["checked_sha"])

    def test_explicitly_named_hidden_example_is_included_without_secret_values(self):
        for name in (".env", ".env.example", ".ignored"):
            (self.seed / name).write_text("DO_NOT_COPY")
        evidence = preflight.named_hidden_files(self.seed, {"title": "Copy .env.example to .env"})
        self.assertEqual(evidence, [".env.example"])

    def test_citations_resolve_to_lines_inside_the_checkout(self):
        (self.seed / "link").symlink_to(self.seed / "README.md")
        valid = "README.md:1: demo exists"
        self.assertEqual(preflight.verified_citations(self.seed, [
            valid, "README.md:2: missing", "link:1: symlink", ".git/config:1: metadata",
            "../seed/README.md:1: outside", "missing:1: no", "README.md:1-3: past end",
        ]), [valid])

    def test_invalid_answer_never_reaches_coding_or_the_cache(self):
        self.scenario(structured_output=dict(verdicts=[dict(id=self.job["id"], verdict="sound")]))
        self.assertFalse(self.worker.run_once())
        review = self.server.fixture.jobs.get_job(self.job["id"])["preflight"]
        self.assertTrue(review["error"])
        self.assertTrue(review["held"])
        self.assertFalse(list(self.state_dir.glob("preflight/*/assessment.json")))

    def test_dispatch_rechecks_head_and_does_not_repeat_a_matching_review(self):
        self.assertFalse(self.worker.run_once())
        path = "/v1/jobs/" + self.job["id"]
        reason = self.server.fixture.jobs.get_job(self.job["id"])["preflight"]
        status, _ = self.server.request("POST", path + "/release", self.server.approver,
                                        dict(preflight_digest=reason["digest"]))
        self.assertEqual(status, 200)
        # The second claim receives a real lease only after the cached answer has been checked.
        offer = self.service.claim()["preflight"]
        response = preflight.evaluate(self.worker, offer)
        self.assertTrue(response["result"]["cached"])
        claimed = self.service.claim(response)["job"]
        self.assertEqual(claimed["status"], "claimed")
        self.assertEqual(len(fake_claude.calls(self.bin)), 1)
        self.assertEqual(claimed["preflight"]["acknowledged"], reason["digest"])
        self.assertFalse(claimed["preflight"]["held"])

    def test_moving_base_during_check_repeats_on_new_commit(self):
        original = self.worker.runner.run_turn
        def run(request, stop):
            turn = original(request, stop)
            if len(fake_claude.calls(self.bin)) == 1:
                git(["commit", "--allow-empty", "-m", "update main"], cwd=self.seed)
                git(["push", "origin", "main"], cwd=self.seed)
            return turn
        self.worker.runner.run_turn = run
        self.assertFalse(self.worker.run_once())
        self.assertEqual(len(fake_claude.calls(self.bin)), 2)
        review = self.server.fixture.jobs.get_job(self.job["id"])["preflight"]
        self.assertEqual(review["checked_sha"], self.origin_branch_sha("main"))

    def test_a_refused_call_is_traced_and_the_check_that_went_on_counts(self):
        outside = {"tool_name": "Read", "tool_input": {"file_path": "/etc/passwd"}}
        self.scenario(structured_output=dict(verdicts=[self.verdict]), tool_calls=[outside],
                      permission_denials=[dict(outside, tool_use_id="toolu_rule")])
        self.worker.run_once()
        review = self.server.fixture.jobs.get_job(self.job["id"])["preflight"]
        self.assertFalse(review["error"])
        self.assertEqual(review["decision"], "already_done")
        _, answer = self.server.request("GET", "/v1/events?limit=500", self.server.approver)
        denied = [event for event in answer["events"] if event["kind"] == "tool.denied"]
        self.assertEqual([(one["subject"], one["detail"]["source"], one["detail"]["job"], one["detail"]["input"]) for one in denied],
                         [("machine:buildbox", source, self.job["id"], "/etc/passwd") for source in ("hook", "permission_rule")])

    def test_without_its_notes_server_the_check_is_made_all_the_same_and_the_machine_says_so(self):
        (self.root / "claude.json").write_text("{}")
        self.worker.run_once()
        review = self.server.fixture.jobs.get_job(self.job["id"])["preflight"]
        self.assertFalse(review["error"])
        _, answer = self.server.request("GET", "/v1/events?limit=500", self.server.approver)
        said, = [event for event in answer["events"] if event["kind"] == "worker.notes_unavailable"]
        self.assertEqual((said["job_id"], said["subject"], said["detail"]["job"]), (None, "machine:buildbox", self.job["id"]))

    def test_rate_limit_is_a_retryable_hold_without_raw_process_text(self):
        self.scenario(is_error=True, exit_code=1, stop="failure")
        original = self.worker.runner.run_turn

        def limited(request, stop):
            turn = original(request, stop)
            turn.result.update(api_error_status=429, api_error_type="rate_limit_error",
                               result="You've hit your 5-hour limit · resets 6:30am (Etc/UTC)")
            return turn

        self.worker.runner.run_turn = limited
        self.assertFalse(self.worker.run_once())
        job = self.server.fixture.jobs.get_job(self.job["id"])
        self.assertEqual(job["status"], "held")
        self.assertTrue(job["preflight"]["error"])
        self.assertIn("6:30am (Etc/UTC)", job["preflight"]["reason"])
        self.assertNotIn("You've hit", job["preflight"]["reason"])
        self.assertFalse(list(self.state_dir.glob("preflight/*/assessment.json")))
        self.assertNotIn("private", preflight.failure_reason(dict(api_error_status=429, result="private")))

    def test_only_a_passing_failure_of_a_session_that_refused_nothing_is_tried_again(self):
        turn = TurnResult(0, {}, False, False, 1)
        folder = Mock()
        folder.hook_records.return_value = []
        self.assertTrue(preflight.retryable(turn, {}, folder))
        self.assertTrue(preflight.retryable(turn, {"api_error_status": 503}, folder))
        for raw in ({"api_error_status": 429}, {"api_error_type": "rate_limit_error"},
                    {"permission_denials": ["Read"]}, {"api_error_status": 403}, {"is_error": True}):
            with self.subTest(raw=raw):
                self.assertFalse(preflight.retryable(turn, raw, folder))
        folder.hook_records.return_value = [{"event": preflight.DENIED_RECORD}]
        self.assertFalse(preflight.retryable(turn, {}, folder))

    def test_an_answer_that_is_not_an_object_is_no_verdict(self):
        self.scenario(structured_output=["nonsense"])
        self.assertFalse(self.worker.run_once())
        review = self.server.fixture.jobs.get_job(self.job["id"])["preflight"]
        self.assertTrue(review["error"])
        self.assertIn("read-only verification", review["reason"])

    def offer(self):
        """A task that waits for the person, shaped as a job and no job's."""
        job = dict(id="jb_00000000c0de", attempt=1, round=0, kind="code", status="held", title="Add a guard",
                   prompt="# Add a guard", repo="octo/demo", base_branch=None, required_checks=[],
                   task_ref="notes:N-1")
        return dict(job=job, token="t" * 32, task_key="k" * 64, model="haiku")

    def check_a_task(self):
        """With nothing queued: the worker is given a task to check and its answer is taken."""
        self.server.request("POST", "/v1/jobs/%s/cancel" % self.job["id"], self.server.approver, {})
        offers, answers = [self.offer()], []
        self.service.next_task_check = lambda: {"check": offers.pop() if offers else None}
        self.service.task_check_result = lambda body: answers.append(body) or {"recorded": True}
        self.scenario(structured_output=dict(verdicts=[dict(self.verdict, id="jb_00000000c0de")]))
        return answers

    def test_an_idle_worker_checks_a_task_that_is_no_job(self):
        answers = self.check_a_task()
        self.assertTrue(self.worker.run_once())
        answer, = answers
        self.assertEqual(sorted(answer), ["job_id", "result", "token"])
        self.assertEqual((answer["job_id"], answer["token"]), ("jb_00000000c0de", "t" * 32))
        self.assertEqual((answer["result"]["model"], answer["result"]["verified_citations"]),
                         ("haiku", ["README.md:1: demo exists"]))
        call, = fake_claude.calls(self.bin)
        self.assertEqual(call["argv"][call["argv"].index("--model") + 1], "haiku")
        self.assertTrue(call["stdin"].startswith(self.config["completion_prompt"]))
        self.assertNotIn(self.config["completion_prompt"], " ".join(call["argv"]))  # its system prompt is a fixed text
        self.assertFalse(list(self.worktrees.glob("*")))
        self.assertFalse(self.prs.created)
        self.assertFalse(self.worker.run_once())  # once

    def test_the_check_is_told_of_other_pull_requests_and_goes_on_without_them(self):
        other = dict(number=4, title="Add the guard", state="merged", base="dev",
                     url="https://github.com/octo/demo/pull/4")
        self.prs.lately = lambda *limits: [other, dict(other, number=9, url="https://github.com/octo/demo/pull/9")]
        self.assertEqual([one["number"] for one in preflight.pull_requests(self.worker, dict(self.job, pr_url=other["url"]))], [9])
        self.check_a_task()
        self.worker.run_once()
        told = fake_claude.calls(self.bin)[-1]["stdin"]
        self.assertIn(self.config["pull_requests_guidance"], told)
        self.assertIn('"title": "Add the guard"', told)
        self.assertEqual(preflight.pull_requests(self.worker, dict(self.job, repo="local.buildbox/demo")), [])
        self.prs.signed_in = False
        self.assertEqual(preflight.pull_requests(self.worker, self.job), [])
        self.prs.signed_in = True

        def broken(*limits):
            raise preflight.PullRequestError("gh said no")
        self.prs.lately = broken
        self.assertEqual(preflight.pull_requests(self.worker, self.job), [])
