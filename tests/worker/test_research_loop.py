"""A research job through the claim loop (SPEC, The worker; Research, plans and checks): a reading folder
beside the worktree, a read-only run that answers with the report, the report uploaded, outcome
`research`, nothing committed, pushed or opened, and every worktree removed at once, whatever
the ending."""

from __future__ import annotations

import json

from tests.worker import fake_claude
from tests.worker.helpers import git, make_origin_and_clone
from tests.worker.test_loop import BRANCH, JOB, LoopTestCase, calls_named
from worker.service_client import ServiceError

TICKETS = ["tracker:ITEM-1", "tracker:ITEM-2"]
REPORT = {
    "verdict": "consolidate", "reason": "",
    "summary": "Two tasks are one change.",
    "blocks": [{
        "title": "Greet in one place", "explanation": "Both tasks change the greeting.",
        "tickets": TICKETS, "touches": ["GREETING"], "leaves_alone": "Everything else.",
        "done_when": ["GREETING says hello"], "size": "small", "risk": "Low.", "work_order": "Add GREETING.",
        "blast_radius": {"level": "narrow", "why": "Only the greeting text changes; nothing calls it."},
        "todo": ["Add GREETING", "Run the tests"],
    }],
    "left_out": [],
    "todo": ["Run the one block"],
}
DECLINED = {
    "verdict": "decline", "reason": "The two tasks change different parts and gain nothing from one run.",
    "summary": "These should not be done together.", "blocks": [],
    "left_out": [{"ticket": ticket, "why": "Unrelated to the other task."} for ticket in TICKETS],
    "todo": [],
}


class ResearchLoopTestCase(LoopTestCase):
    def setUp(self):
        super().setUp()
        other_root = self.root / "other"
        other_root.mkdir()
        self.other_origin, self.other_clone, _ = make_origin_and_clone(other_root, "octo/other")
        self.notes_root = self.root / "notes"
        (self.notes_root / "Projects").mkdir(parents=True)
        (self.notes_root / "Projects" / "plan.md").write_text("the plan\n")
        (self.root / "private.md").write_text("private\n")
        self.reading = self.worktrees / ("%s-1-reading" % JOB)
        self.worktree = self.worktrees / ("%s-1" % JOB)
        self.research_scenario()
        self.build_research()

    def build_research(self, notes_root="default", **config_overrides):
        self.build(folders=[self.clone, self.other_clone], **config_overrides)
        self.machine.notes_root = str(self.notes_root) if notes_root == "default" else notes_root

    def research_scenario(self, **values):
        values.setdefault("structured_output", REPORT)
        values.setdefault("read_files", [str(self.reading / "notes" / "1-plan.md"),
                                         str(self.reading / "repos" / "octo--other" / "README.md")])
        self.scenario(**values)

    def queue_research(self, **fields):
        fields.setdefault("note_paths", ["Projects/plan.md", "../private.md"])
        fields.setdefault("prompt", "Plan the greeting tasks. Octo/other says them too.")
        return self.queue_job(kind="research", title="Research: greetings",
                              ticket_refs=TICKETS, context_refs=[], task_ref=None, **fields)

    def assert_cleaned_up(self):
        self.assertFalse(self.worktree.exists(), "the job worktree is still there")
        self.assertFalse(self.reading.exists(), "the reading folder is still there")
        clones = list((self.root / "repos").glob("*/*"))
        self.assertTrue(clones)
        for clone in clones + [self.clone, self.other_clone]:
            listed = git(["worktree", "list", "--porcelain"], cwd=clone)
            self.assertEqual(len(listed.split("\n\n")), 1, listed)
            self.assertEqual(git(["branch", "--list", BRANCH], cwd=clone), "")

    def assert_nothing_delivered(self):
        self.assertEqual(self.origin_branch_sha(), "")
        self.assertEqual(self.prs.created, [])
        self.assertEqual(self.prs.comments, [])
        self.assertEqual(self.service.events_of("worker.pushed"), [])
        self.assertEqual(self.service.events_of("worker.committed_leftovers"), [])


class OnlyHereTests(ResearchLoopTestCase):
    def test_a_repo_that_is_not_on_github_is_researched_like_any_other(self):
        git(["remote", "remove", "origin"], cwd=self.clone)
        self.build_research()
        before = git(["for-each-ref"], cwd=self.clone)
        self.queue_research(repo="local.buildbox/octo__demo")
        self.worker.run_once()
        self.assertEqual((self.report()["outcome"], self.service.jobs[JOB]["status"]), ("research", "reported"), self.report())
        self.assertEqual(self.service.events_of("worker.reading_prepared")[0]["detail"]["repos"], ["octo/other"])
        self.assertEqual(git(["for-each-ref"], cwd=self.clone), before)
        self.assert_cleaned_up()


class ResearchHappyPathTests(ResearchLoopTestCase):
    def test_the_report_is_uploaded_and_reported_as_research_with_nothing_pushed(self):
        self.queue_research()
        self.assertTrue(self.worker.run_once())
        stored = self.service.research_reports[(JOB, 1)]
        self.assertEqual(stored["report"], REPORT)
        report = self.report()
        self.assertEqual(report["outcome"], "research")
        self.assertNotIn("head_sha", report)
        self.assertEqual(self.service.jobs[JOB]["status"], "reported")
        self.assert_nothing_delivered()
        self.assertLess(calls_named(self.service, "put_research_report")[0], calls_named(self.service, "report")[0])
        self.assertLess(calls_named(self.service, "put_transcript")[0], calls_named(self.service, "report")[0])

    def test_a_declined_report_is_uploaded_reported_as_research_and_cleaned_up(self):
        self.research_scenario(structured_output=DECLINED)
        self.queue_research()
        self.assertTrue(self.worker.run_once())
        self.assertEqual(self.service.research_reports[(JOB, 1)]["report"], DECLINED)
        report = self.report()
        self.assertEqual(report["outcome"], "research")
        self.assertIsNone(report["note"])
        self.assertEqual(self.service.jobs[JOB]["status"], "declined")
        self.assertEqual(self.service.events_of("worker.error"), [])
        self.assert_nothing_delivered()
        self.assert_cleaned_up()

    def test_the_run_gets_the_read_only_tools_the_research_model_and_the_schema(self):
        self.queue_research()
        self.worker.run_once()
        argv = fake_claude.calls(self.bin)[0]["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Glob,Grep")
        self.assertEqual(argv[argv.index("--model") + 1], self.config["research_model"])
        self.assertEqual(json.loads(argv[argv.index("--json-schema") + 1]), self.config["research_report_schema"])

    def test_the_reading_folder_holds_the_other_repo_and_the_allowed_note_only(self):
        self.queue_research()
        self.worker.run_once()
        seen = fake_claude.read_files(self.bin)
        self.assertEqual(seen[str(self.reading / "notes" / "1-plan.md")], "the plan\n")
        self.assertEqual(seen[str(self.reading / "repos" / "octo--other" / "README.md")], "demo\n")
        refused = self.service.events_of("worker.note_refused")
        self.assertEqual([(e["detail"]["path"], e["detail"]["reason_key"]) for e in refused],
                         [("../private.md", "outside_root")])
        prepared = self.service.events_of("worker.reading_prepared")[0]["detail"]
        self.assertEqual((prepared["repo_count"], prepared["note_count"], prepared["refused_count"]), (1, 1, 1))
        self.assertEqual(prepared["repos"], ["octo/other"])

    def test_it_reads_the_repos_its_order_names_and_the_ones_worked_in_here_and_not_every_repo_there_is(self):
        self.queue_research(prompt="Plan the greeting tasks.")
        self.worker.run_once()
        self.assertEqual(self.service.events_of("worker.reading_prepared")[0]["detail"]["repos"], [])
        self.worker.repos.clone("octo/other")
        job = {"repo": "octo/demo", "prompt": "Plan the greeting tasks."}
        self.assertEqual(self.worker.repos_to_read(job), ["octo/other"])
        self.config.values["research_repos_max"] = 0
        self.assertEqual(self.worker.repos_to_read(job), [])

    def test_the_work_order_names_the_reading_folder_and_what_is_in_it(self):
        self.queue_research()
        self.worker.run_once()
        prompt = fake_claude.calls(self.bin)[0]["stdin"]
        self.assertIn(str(self.reading), prompt)
        self.assertIn("repos/octo--other", prompt)
        self.assertIn("notes/1-plan.md", prompt)
        self.assertIn("Plan the greeting tasks.", prompt)

    def test_the_settings_let_the_run_read_the_reading_folder(self):
        self.queue_research()
        self.worker.run_once()
        settings = json.loads(self.folder().settings_path.read_text())
        self.assertEqual(settings["permissions"]["additionalDirectories"], [str(self.reading)])
        self.assertEqual(settings["permissions"]["allow"], ["Read", "Glob", "Grep", "mcp__notes__search", "mcp__notes__read"])

    def test_every_worktree_is_removed_at_once(self):
        self.queue_research()
        self.worker.run_once()
        self.assert_cleaned_up()
        self.assertTrue(self.folder().read_meta().get("cleaned_at"))
        self.assertTrue(self.service.events_of("worker.cleaned_up"))

    def test_the_upload_is_traced(self):
        self.queue_research()
        self.worker.run_once()
        uploaded = self.service.events_of("worker.report_uploaded")[0]["detail"]
        self.assertEqual((uploaded["blocks"], uploaded["tickets"]), (1, 2))

    def test_a_shell_or_write_call_is_refused_by_the_hook(self):
        self.research_scenario(tool_calls=[
            {"tool_name": "Bash", "tool_input": {"command": "curl example.com"}},
            {"tool_name": "Write", "tool_input": {"file_path": "x.txt", "content": "y"}},
            {"tool_name": "Read", "tool_input": {"file_path": str(self.root / "private.md")}},
            {"tool_name": "Read", "tool_input": {"file_path": str(self.reading / "notes" / "1-plan.md")}},
        ])
        self.queue_research()
        self.worker.run_once()
        exits = [entry["codes"] for entry in fake_claude.calls(self.bin)[0]["hook_exits"]
                 if entry["event"] == "PreToolUse"]
        self.assertEqual(exits, [[2], [2], [2], [0]])
        self.assertEqual(len([e for e in self.service.events_of("tool.denied") if e["detail"]["source"] == "hook"]), 3)

    def test_without_a_notes_root_no_note_is_copied(self):
        self.build_research(notes_root=None)
        self.queue_research()
        self.worker.run_once()
        refused = self.service.events_of("worker.note_refused")
        self.assertEqual({e["detail"]["reason_key"] for e in refused}, {"no_notes_root"})
        self.assertEqual(self.report()["outcome"], "research")


class ResearchFailureTests(ResearchLoopTestCase):
    def test_a_report_the_service_refuses_fails_the_run_with_its_reason(self):
        self.service.research_report_error = ServiceError(400, "invalid_field", "blocks[0].tickets: cites ITEM-9")
        self.queue_research()
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("cites ITEM-9", report["note"])
        self.assert_nothing_delivered()
        self.assert_cleaned_up()

    def test_a_decline_the_service_refuses_fails_the_run_with_a_traced_reason(self):
        # A decline that still carries blocks breaks the rule; the service's checker refuses
        # it, and the worker must report the job failed, trace why, and leave nothing behind.
        bad = dict(DECLINED, blocks=REPORT["blocks"])
        self.research_scenario(structured_output=bad)
        self.service.research_report_error = ServiceError(400, "invalid_field", "blocks: a decline has no blocks")
        self.queue_research()
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("a decline has no blocks", report["note"])
        self.assertTrue(calls_named(self.service, "put_research_report"))
        errors = [e["detail"] for e in self.service.events_of("worker.error") if e["detail"]["step"] == "research_report"]
        self.assertEqual([(e["code"], e["status"]) for e in errors], [("invalid_field", 400)])
        self.assertIn("a decline has no blocks", errors[0]["reason"])
        self.assertNotIn((JOB, 1), self.service.research_reports)
        self.assert_nothing_delivered()
        self.assert_cleaned_up()

    def test_a_report_the_service_could_not_take_is_kept_and_sent_on_the_next_iteration(self):
        self.build_research(report_retry_attempts=1)
        self.service.unreachable_calls = {"put_research_report"}
        self.queue_research()
        self.worker.run_once()
        self.assertEqual(self.service.reports, [])
        self.assertEqual(self.service.jobs[JOB]["status"], "running")
        self.assert_cleaned_up()  # the report waits in the worker's state, not in a worktree
        self.service.unreachable_calls = set()
        self.worker.run_once()
        self.assertEqual(self.service.research_reports[(JOB, 1)]["report"], REPORT)
        self.assertEqual(self.report()["outcome"], "research")
        self.assertTrue(self.service.events_of("worker.report_uploaded"))
        self.assertLess(calls_named(self.service, "put_research_report")[-1], calls_named(self.service, "report")[0])

    def test_a_kept_report_is_sent_by_a_restarted_worker_before_startup_reports_the_job(self):
        self.build_research(report_retry_attempts=1)
        self.service.unreachable_calls = {"put_research_report"}
        self.queue_research()
        self.worker.run_once()
        self.service.unreachable_calls = set()
        self.build_research()  # a new worker process
        self.worker.run_once()
        self.assertEqual([r["outcome"] for r in self.service.reports], ["research"])

    def test_a_kept_report_the_service_later_refuses_is_reported_failed_with_its_reason(self):
        self.build_research(report_retry_attempts=1)
        self.service.unreachable_calls = {"put_research_report"}
        self.queue_research()
        self.worker.run_once()
        self.service.unreachable_calls = set()
        self.service.research_report_error = ServiceError(400, "invalid_field", "blocks[0].tickets: cites ITEM-9")
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("cites ITEM-9", report["note"])

    def test_a_run_with_no_structured_answer_fails(self):
        self.research_scenario(structured_output=None)
        self.queue_research()
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("no report", report["note"])
        self.assertEqual(calls_named(self.service, "put_research_report"), [])
        self.assert_cleaned_up()

    def test_a_run_past_its_timeout_is_killed_reported_failed_and_cleaned_up(self):
        self.research_scenario(sleep_seconds=30)
        self.build_research(research_turn_timeout_seconds=1)
        self.queue_research()
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("1 seconds", report["note"])
        self.assert_cleaned_up()

    def test_a_failed_turn_is_reported_failed_and_cleaned_up(self):
        self.research_scenario(exit_code=1, stop="failure")
        self.queue_research()
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "failed")
        self.assert_nothing_delivered()
        self.assert_cleaned_up()

    def test_a_crash_inside_the_worker_still_cleans_up(self):
        def boom(*args, **kwargs):
            raise RuntimeError("boom")

        self.worker.deliver_research = boom
        self.queue_research()
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "failed")
        self.assert_cleaned_up()

    def test_a_research_job_sent_back_for_feedback_is_refused(self):
        self.queue_research()
        self.service.claims[0]["resume"] = True
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("feedback", report["note"])
        self.assertEqual(fake_claude.calls(self.bin), [])

    def test_a_kind_the_worker_does_not_know_is_refused(self):
        self.queue_job(kind="poem")
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertEqual(fake_claude.calls(self.bin), [])


class ResearchRestartTests(ResearchLoopTestCase):
    def die_after(self, method_name):
        """The worker process dies (SIGKILL) at `method_name`: nothing after it runs, so not
        the cleanup either."""
        def die(*args, **kwargs):
            raise SystemExit(137)

        setattr(self.worker, method_name, die)
        self.worker.remove_run = lambda *args, **kwargs: False

    def test_a_restarted_worker_reports_the_run_failed_and_removes_its_worktrees(self):
        self.die_after("deliver_research")
        self.queue_research()
        with self.assertRaises(SystemExit):
            self.worker.run_once()
        self.assertTrue(self.reading.exists())
        self.build_research()
        self.worker.run_once()
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("worker restarted", report["note"])
        self.assert_cleaned_up()

    def test_a_restart_after_the_report_was_stored_reports_research(self):
        self.die_after("upload_transcript")
        self.queue_research()
        with self.assertRaises(SystemExit):
            self.worker.run_once()
        self.assertIn((JOB, 1), self.service.research_reports)
        self.build_research()
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "research")
        self.assertEqual(self.service.jobs[JOB]["status"], "reported")
        self.assert_cleaned_up()

    def test_a_restart_after_a_declined_report_was_stored_reports_research(self):
        self.research_scenario(structured_output=DECLINED)
        self.die_after("upload_transcript")
        self.queue_research()
        with self.assertRaises(SystemExit):
            self.worker.run_once()
        self.build_research()
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "research")
        self.assertEqual(self.service.jobs[JOB]["status"], "declined")
        self.assert_cleaned_up()

    def test_a_left_over_reading_folder_of_a_declined_job_is_cleaned_up(self):
        self.research_scenario(structured_output=DECLINED)
        self.worker.remove_run = lambda *args, **kwargs: False
        self.queue_research()
        self.worker.run_once()
        self.assertTrue(self.reading.exists())
        self.build_research()
        self.worker.run_once()
        self.assert_cleaned_up()

    def test_a_left_over_reading_folder_of_a_finished_job_is_cleaned_up(self):
        self.worker.remove_run = lambda *args, **kwargs: False
        self.queue_research()
        self.worker.run_once()
        self.assertTrue(self.reading.exists())
        self.build_research()
        self.worker.run_once()
        self.assert_cleaned_up()


class CodingRunsUnchangedTests(LoopTestCase):
    def test_a_coding_job_gets_no_reading_folder_and_its_own_schema_not_the_reports(self):
        self.queue_job()
        self.worker.run_once()
        argv = fake_claude.calls(self.bin)[0]["argv"]
        # A coding run answers in a structured form too: how it went, not a plan.
        self.assertEqual(json.loads(argv[argv.index("--json-schema") + 1]), self.config["run_report_schema"])
        self.assertEqual(argv[argv.index("--tools") + 1], "Bash,Read,Edit,Write,Glob,Grep")
        self.assertFalse((self.worktrees / ("%s-1-reading" % JOB)).exists())
        self.assertEqual(self.service.events_of("worker.reading_prepared"), [])
        self.assertEqual(self.folder().read_meta().get("kind"), "code")
        self.assertEqual(self.report()["outcome"], "ready")


class GraphResearchTests(ResearchLoopTestCase):
    def test_plan_is_challenged_in_its_own_read_only_session(self):
        from tests.worker.test_graph_runner import script
        findings = [dict(ref=t, verdict="confirmed", evidence="See README") for t in TICKETS]
        report = dict(REPORT, ticket_findings=findings, shared_checks=["integrate both"])
        results = script(self, [("research", report), ("plan_challenge", dict(verdict="sound", evidence="ok", independence="")),
                                ("research_report", None)])
        self.queue_research(graph_version=1)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "research")
        self.assertEqual(self.service.research_reports[(JOB, 1)]["report"], report)
        self.assertNotEqual(results[0]["session_id"], results[1]["session_id"])
        for call in fake_claude.calls(self.bin):
            self.assertEqual(call["argv"][call["argv"].index("--tools")+1].split(","), self.config["read_tools"])
        self.assert_nothing_delivered()
        self.assert_cleaned_up()
