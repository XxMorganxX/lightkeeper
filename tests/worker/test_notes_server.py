"""The notes server a person may connect (SPEC, Sources and connectors): what a session may do there, that nothing waits for
it or fails without it, what is recorded, and the check that keeps its words out of what is published."""

from __future__ import annotations

import json

from tests.worker import fake_claude
from tests.worker.helpers import (NOTES, NOTES_ENTRY, TempDirTestCase, git, notes_server, places, push_from_seed, test_config)
from tests.worker.test_fixes import A, B, FixTestCase, entry
from tests.worker.test_graph_runner import SUCCESS_2, script
from tests.worker.test_hook import SESSION, HookProcessTestCase
from tests.worker.test_loop import JOB, LoopTestCase
from worker import policy, run_settings
from worker.config import ConfigError, load_worker_config
from worker.leak_check import copied_from
from worker.notes_server import check_setting, notes_of

SEARCH, WRITE = "mcp__notes__search", "mcp__notes__write"
SECRET = "The supplier agreed to lower the delivery fee by four dollars from March"
NOTE = json.dumps({"results": [{"path": "Notes.Supplier", "title": "Delivery", "snippet": "<untrusted-ab12>Called.\n%s.</untrusted-ab12>" % SECRET}]})


class NoServerTests(LoopTestCase):
    """As shipped."""

    def build(self, **overrides):
        super().build(**dict({"notes": None}, **overrides))

    def test_none_is_shipped(self):
        self.assertIsNone(load_worker_config()["notes"])

    def test_work_is_done_without_one_and_neither_the_session_nor_the_trace_hears_of_it(self):
        self.queue_job()
        self.assertTrue(self.worker.run_once())
        self.assertEqual(self.report()["outcome"], "ready")
        argv = fake_claude.calls(self.bin)[-1]["argv"]
        # What every session is told, and not a word of a server.
        self.assertEqual(argv[argv.index("--append-system-prompt") + 1],
                         self.config["learnings"]["prompt"] + "\n\n" + self.config["completion_prompt"])
        self.assertEqual(json.loads((self.folder().path / "mcp.json").read_text()), {"mcpServers": {}})
        self.assertNotIn("PostToolUse", json.loads(self.folder().settings_path.read_text())["hooks"])
        self.assertNotIn("worker.notes_unavailable", self.service.kinds())

    def test_no_tool_of_any_server_is_allowed(self):
        settings = run_settings.build_settings(self.config, places(self.root), worktree=str(self.root / "w"),
                                               run_dir=str(self.root / "state" / "r"), notes=notes_of(self.config))
        self.assertEqual(settings["permissions"]["allow"], self.config["work_tools"])
        for tool in (SEARCH, WRITE, "mcp__(none)__search"):
            decided = policy.decide({"tool_name": tool, "tool_input": {}, "cwd": str(self.root)}, str(self.root), self.config, kind="code")
            self.assertFalse(decided.allowed, tool)


class UnreachableTests(LoopTestCase):
    """Set, and not there: the work is done all the same, and the trace says so once."""

    def assert_said_once(self, why):
        said, = self.service.events_of("worker.notes_unavailable")
        self.assertEqual((said["job_id"], said["detail"]["name"]), (JOB, "notes"))
        self.assertIn(why, said["detail"]["reason"])
        self.assertEqual(self.report()["outcome"], "ready")

    def test_a_server_that_does_not_connect(self):
        self.scenario(commit=True, notes_status="failed")
        self.queue_job()
        self.assertTrue(self.worker.run_once())
        self.assert_said_once("failed")
        self.assertNotIn("worker.waiting", self.service.kinds())

    def test_a_server_claude_code_does_not_know(self):
        (self.root / "claude.json").write_text("{}")
        self.queue_job()
        self.worker.run_once()
        self.assert_said_once("claude mcp add")

    def test_once_for_a_run_of_many_sessions(self):
        script(self, SUCCESS_2)
        (self.root / "claude.json").write_text("{}")
        self.queue_job(graph_version=2)
        self.worker.run_once()
        self.assert_said_once("claude mcp add")


class PolicyTests(TempDirTestCase):
    def decide(self, tool, kind, tool_input=None, **changes):
        config = test_config(self.root, notes=dict(NOTES, **changes))
        payload = {"tool_name": tool, "tool_input": {"query": "x"} if tool_input is None else tool_input, "cwd": str(self.root)}
        return policy.decide(payload, str(self.root), config, kind=kind, notes=notes_of(config)).allowed

    def test_every_kind_of_run_may_use_the_tools_you_named_and_no_other(self):
        for kind in ("code", "check", "fix", "research"):
            for tool in NOTES["tools"]:
                self.assertTrue(self.decide("mcp__notes__" + tool, kind), (kind, tool))
            for tool in ("write", "delete", "a_new_tool", "searchx", ""):
                self.assertFalse(self.decide("mcp__notes__" + tool, kind), (kind, tool))

    def test_no_other_server_and_no_unknown_kind_gets_through(self):
        self.assertFalse(self.decide("mcp__tracker__search", "code"))
        self.assertFalse(self.decide(SEARCH, "surprise"))
        self.assertFalse(self.decide(SEARCH, "code", tool_input="not an object"))

    def test_a_tool_that_is_both_named_and_hidden_is_hidden(self):
        self.assertFalse(self.decide(SEARCH, "code", hide_tools=["search"]))


class SettingTests(TempDirTestCase):
    def test_a_server_and_its_tools_are_enough(self):
        for good in (None, {"server": "notes", "tools": ["search"]}, NOTES):
            check_setting(good)

    def test_what_is_not_one_server_and_its_named_tools_is_refused(self):
        for changes in ({"server": "No Such"}, {"server": "a__b"}, {"server": None}, {"tools": []}, {"tools": ["*"]}, {"tools": "search"},
                        {"tools": ["t%d" % n for n in range(21)]}, {"hide_tools": ["a b"]}, {"guidance": "x" * 2001},
                        {"url": "https://notes.example.com"}):
            with self.subTest(changes=changes), self.assertRaises(ConfigError):
                check_setting(dict(NOTES, **changes))
        with self.assertRaises(ConfigError):
            check_setting({"server": "notes"})

    def test_a_setting_that_cannot_be_used_stops_the_worker(self):
        with self.assertRaises(ConfigError):
            load_worker_config(apply=lambda values: dict(values, notes={"server": "notes", "tools": ["*"]}))
        self.assertEqual(load_worker_config(apply=lambda values: dict(values, notes=NOTES))["notes"], NOTES)

    def test_the_settings_allow_the_named_tools_and_hide_the_others(self):
        config = test_config(self.root)
        settings = run_settings.build_settings(config, places(self.root), worktree=str(self.root / "w"),
                                               run_dir=str(self.root / "state" / "r"), tools=["Read"], notes=notes_of(config))
        self.assertIn(SEARCH, settings["permissions"]["allow"])
        self.assertNotIn(WRITE, settings["permissions"]["allow"])
        self.assertIn(WRITE, settings["permissions"]["deny"])
        for event in ("PostToolUse", "PostToolUseFailure"):
            self.assertEqual(settings["hooks"][event][0]["matcher"], "mcp__notes__.*")

    def test_a_session_is_told_the_shipped_words_and_then_yours(self):
        config = test_config(self.root)
        shipped = config["notes_server_words"]["guidance"]
        self.assertEqual(notes_server(config).guidance, shipped + "\n\n" + NOTES["guidance"])
        self.assertEqual(notes_server(test_config(self.root, notes=dict(NOTES, guidance=" "))).guidance, shipped)


class EntryTests(TempDirTestCase):
    """The address and the sign-in stay where the person put them, in Claude Code's own user config."""

    def for_session(self, entry):
        config = test_config(self.root)
        (self.root / "claude.json").write_text(entry if isinstance(entry, str) else json.dumps({"mcpServers": {"notes": entry}}))
        return notes_server(config).for_session()

    def test_a_web_server_is_given_as_it_stands_there(self):
        for entry_ in (NOTES_ENTRY, {"type": "http", "url": "https://notes.example.com/mcp", "headers": {"X-Key": "k"}}):
            self.assertEqual(self.for_session(entry_), ({"mcpServers": {"notes": entry_}}, None))

    def test_no_other_kind_of_server_is(self):
        # A command would run outside the sandbox; plain http to another machine would show the sign-in.
        for entry_ in ("{}", "not json", {"command": "/bin/sh"}, {"type": "stdio", "url": "https://notes.example.com"},
                       {"type": "http", "url": "http://notes.example.com"}, {"type": "http", "url": "https://"}, {"type": "http"}):
            servers, problem = self.for_session(entry_)
            self.assertEqual(servers, {"mcpServers": {}}, entry_)
            self.assertIn("notes", problem)


class RecordTests(HookProcessTestCase):
    def post(self, event, **fields):
        return dict({"session_id": SESSION, "cwd": str(self.worktree), "hook_event_name": event, "tool_name": SEARCH,
                     "tool_input": {"query": "fee"}, "tool_use_id": "toolu_1"}, **fields)

    def test_a_lookup_is_recorded_before_it_runs_and_again_with_its_answer(self):
        done = self.run_hook("PreToolUse", self.pre_tool(SEARCH, {"query": "fee"}))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([r["event"] for r in self.folder.notes_records()], ["asked"])
        self.run_hook("PostToolUse", self.post("PostToolUse", tool_response=NOTE))
        records = self.folder.notes_records()
        self.assertEqual([r["event"] for r in records], ["asked", "answered"])
        self.assertEqual(records[1]["response"], NOTE)

    def test_the_trace_says_what_was_asked_and_which_notes_came_back_but_not_their_words(self):
        self.run_hook("PostToolUse", self.post("PostToolUse", tool_response=NOTE))
        event, = self.outbox_events()
        self.assertEqual(event["kind"], "worker.notes_read")
        self.assertEqual((event["detail"]["tool_name"], event["detail"]["notes"]), (SEARCH, ["Notes.Supplier"]))
        self.assertIn("fee", event["detail"]["input"])
        self.assertNotIn("supplier agreed", json.dumps(event))

    def test_a_failed_lookup_is_an_answer_too(self):
        self.run_hook("PostToolUseFailure", self.post("PostToolUseFailure", error="no such note"))
        self.assertEqual([r["event"] for r in self.folder.notes_records()], ["answered"])
        self.assertTrue(self.outbox_events()[0]["detail"]["failed"])

    def test_a_lookup_that_cannot_be_recorded_is_refused(self):
        (self.folder.path / "notes.jsonl").mkdir()
        self.assertEqual(self.run_hook("PreToolUse", self.pre_tool(SEARCH, {"query": "fee"})).returncode, 2)

    def test_a_refused_lookup_is_traced_like_any_other_refusal(self):
        self.assertEqual(self.run_hook("PreToolUse", self.pre_tool(WRITE, {"path": "x"})).returncode, 2)
        self.assertEqual([e["kind"] for e in self.outbox_events()], ["tool.denied"])
        self.assertEqual(self.folder.notes_records(), [])


class CopiedTests(TempDirTestCase):
    def test_words_are_compared_whatever_their_case_spacing_and_marks(self):
        found = copied_from([("Notes.Supplier", SECRET)], [("README.md", "# the SUPPLIER, agreed\n> to lower: the   delivery fee by four dollars")], [], 8)
        self.assertEqual(found, [("README.md", "Notes.Supplier")])

    def test_fewer_words_than_the_limit_or_other_words_are_not_a_copy(self):
        for text in ("the supplier agreed to lower the delivery", "Delivery costs less from spring after a call with the owner"):
            self.assertEqual(copied_from([("n", SECRET)], [("a", text)], [], 8), [])

    def test_words_that_were_already_there_do_not_count(self):
        self.assertEqual(copied_from([("n", SECRET)], [("a", "New line. " + SECRET)], ["old " + SECRET], 8), [])


class WholeRunTests(LoopTestCase):
    def lookup(self, response=NOTE):
        return [{"tool_name": SEARCH, "tool_input": {"query": "fee"}, "response": response}]

    def assert_blocked(self, place):
        report = self.report()
        self.assertEqual((report["outcome"], report["run"]["failure_mode"]), ("failed", "notes_leak"), report)
        self.assertIn(place, report["note"])
        self.assertIn("Notes.Supplier", report["note"])
        self.assertEqual(self.origin_branch_sha(), "")
        self.assertEqual(self.prs.created, [])
        self.assertIn("worker.leak_blocked", self.service.kinds())
        self.assertNotIn("supplier agreed", json.dumps(self.service.events).lower())

    def test_a_run_that_looked_and_copied_nothing_has_a_result(self):
        self.scenario(commit=True, tool_calls=self.lookup())
        self.queue_job()
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready")
        self.assertIn("worker.notes_read", self.service.kinds())

    def test_a_note_copied_into_a_file_makes_no_result(self):
        self.scenario(tool_calls=self.lookup(), shell=["echo '%s' > notes.txt" % SECRET])
        self.queue_job()
        self.worker.run_once()
        self.assert_blocked("notes.txt")

    def test_what_a_later_commit_took_out_again_and_the_agents_own_messages_are_in_no_result(self):
        commit = "git -c user.name=A -c user.email=a@example.com commit -qam '%s'" % SECRET
        self.scenario(commit=True, tool_calls=self.lookup(), shell=[
            "echo '%s' > notes.txt; git add notes.txt; %s; echo gone > notes.txt; %s" % (SECRET, commit, commit)])
        self.queue_job()
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready", self.report())
        self.deliver()
        sent = git(["log", "-p", "--all", "--format=%B"], cwd=self.origin)
        self.assertIn("gone", sent)
        self.assertNotIn(SECRET.lower()[:20], sent.lower())
        self.assertNotIn(SECRET, json.dumps(list(self.service.results.values())))

    def test_a_note_in_the_summary_makes_no_result(self):
        self.scenario(commit=True, tool_calls=self.lookup(), summary=SECRET, structured_output={
            "status": "done", "summary": SECRET, "blockers": [], "follow_ups": [], "explanation": "x", "tests": [],
            "remaining_work": [], "risks": [], "actions": []})
        self.queue_job()
        self.worker.run_once()
        self.assert_blocked("summary")

    def test_words_from_the_job_itself_are_no_leak(self):
        self.scenario(tool_calls=self.lookup(), shell=["echo '%s' > notes.txt" % SECRET])
        self.queue_job(prompt="Write this down: " + SECRET)
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready")

    def test_words_already_in_the_repo_are_no_leak(self):
        push_from_seed(self.seed, "old.txt", SECRET + "\n")
        self.scenario(tool_calls=self.lookup(), shell=["cp old.txt new.txt"])
        self.queue_job()
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready")

    def test_a_lookup_whose_answer_was_not_recorded_makes_no_result(self):
        self.scenario(commit=True, tool_calls=[{"tool_name": SEARCH, "tool_input": {"query": "fee"}}])
        self.queue_job()
        self.worker.run_once()
        self.assertEqual(self.report()["run"]["failure_mode"], "notes_leak")
        self.assertEqual(self.origin_branch_sha(), "")


class AcrossStepsTests(LoopTestCase):
    def test_a_note_one_step_read_is_in_no_result_of_the_step_that_wrote_the_code(self):
        results = script(self, SUCCESS_2)
        scenario = self.scenario

        def by_step(**values):
            if len(results) == 0:  # understand reads the note
                values["tool_calls"] = [{"tool_name": SEARCH, "tool_input": {"query": "fee"}, "response": NOTE}]
            if len(results) == 2:  # implement, in another session, writes it
                values["shell"] = ["echo '%s' > notes.txt" % SECRET]
            scenario(**values)

        self.scenario = by_step
        self.queue_job(graph_version=2)
        self.worker.run_once()
        report = self.report()
        self.assertEqual((report["outcome"], report["run"]["failure_mode"]), ("failed", "notes_leak"), report)
        self.assertEqual([r["node"] for r in results], ["understand", "cross_check"])  # not even verified
        self.assertEqual(self.origin_branch_sha(), "")


class FixLeakTests(FixTestCase):
    def test_a_note_in_one_pull_request_stops_that_one_and_not_the_other(self):
        done = self.run_fix(entry(1, change="Fix"), entry(2, change="Say more"),
                            tool_calls=[{"tool_name": SEARCH, "tool_input": {"query": "fee"}, "response": NOTE}],
                            shell=["echo '%s' > 1-demo/a.txt" % SECRET, "echo longer > 2-tools/b.txt"])
        self.assertEqual((done[A]["result"], done[B]["result"]), ("unchanged", "updated"))
        self.assertIn("Notes.Supplier", done[A]["note"])
        self.assertEqual(self.head(self.origin, A), self.sha_a)
