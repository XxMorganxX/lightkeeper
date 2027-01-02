"""Every session at work and how it is going (SPEC, The page: the map of sessions)."""
from __future__ import annotations

import datetime
import json
import os
import unittest
from unittest import mock

from queue_service import execution_graph, live_digest
from queue_service.sessions import Sessions
from tests.queue_service.support import SESSION_A, START_TIME
from tests.queue_service.test_api import ServerTestCase


def stamp(seconds):
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def entry(kind, content, at, **more):
    return (json.dumps({"type": kind, "timestamp": stamp(at), "message": {"content": content}, **more}) + "\n").encode()


def say(text, at, **more):
    return entry("assistant", [{"type": "text", "text": text}], at, **more)


def use(name, given, at, call="t1"):
    return entry("assistant", [{"type": "tool_use", "id": call, "name": name, "input": given}], at)


def answer(text, at, call="t1", error=False):
    return entry("user", [{"type": "tool_result", "tool_use_id": call, "content": text, "is_error": error}], at)


class DigestTests(unittest.TestCase):
    def digest(self, *chunks, keep=3, longest=40):
        digest = live_digest.Digest(keep, longest)
        for chunk in chunks:
            digest.feed(chunk)
        return digest

    def test_keeps_words_commands_changes_and_failures_and_leaves_out_the_rest(self):
        digest = self.digest(
            entry("user", "The work order", 1), say("Reading first.", 2), use("Read", {"file_path": "a.py"}, 3),
            answer("contents", 4), use("Edit", {"file_path": "/r/src/a.py"}, 5), answer("ok", 6),
            use("Bash", {"command": "pytest -q\nsecond line"}, 7), answer("1 failed\nmore", 8, error=True), keep=9)
        self.assertEqual(digest.lines(), [
            {"kind": "say", "text": "Reading first."}, {"kind": "change", "text": "/r/src/a.py"},
            {"kind": "command", "text": "pytest -q"}, {"kind": "error", "text": "1 failed"}])

    def test_keeps_the_newest_lines_and_cuts_long_ones(self):
        digest = self.digest(say("one", 1), say("two", 2), say("x" * 60, 3), keep=2, longest=10)
        self.assertEqual([line["text"] for line in digest.lines()], ["two", "x" * 9 + "\u2026"])

    def test_the_step_is_the_newest_call_that_has_not_returned(self):
        digest = self.digest(use("Bash", {"command": "npm test"}, 5))
        self.assertEqual(digest.step(), {"text": "npm test", "since": 5.0})
        digest.feed(answer("fine", 9))
        self.assertIsNone(digest.step())
        self.assertEqual(digest.last_output_at, 9.0)

    def test_a_subagents_entries_count_as_life_but_are_not_shown(self):
        digest = self.digest(use("Agent", {"description": "Look around"}, 5), say("inside", 50, isSidechain=True))
        self.assertEqual((digest.last_output_at, digest.lines()), (50.0, []))
        self.assertEqual(digest.step()["text"], "Look around")

    def test_what_cannot_be_read_is_skipped(self):
        digest = self.digest(b"not json\n", b"[1]\n", b"\xff\xfe\n", b'{"type":"assistant","message":7}\n',
                             b'{"type":"assistant","timestamp":"soon","message":{"content":[{"type":"text","text":5},3]}}\n',
                             b"[" * 5000 + b"\n", say("still here", 3))
        self.assertEqual(digest.lines(), [{"kind": "say", "text": "still here"}])


class SessionsHttpTests(ServerTestCase):
    config_overrides = {"sessions": {"tail_bytes": 2000, "lines": 3, "line_max": 160}}

    def setUp(self):
        super().setUp()
        self.heartbeat(self.buildbox)
        self.job = self.add_released_job()

    def begin(self):
        claimed = self.claim(self.buildbox)["job"]
        self.start(self.buildbox, claimed)
        return claimed

    def post(self, data, offset=0):
        status, got = self.request("POST", "/v1/jobs/{}/live?round=0&offset={}".format(self.job["id"], offset), self.buildbox, data)
        self.assertEqual(status, 200, got)
        return got["size"]

    def sessions(self):
        status, data = self.request("GET", "/v1/sessions", self.approver)
        self.assertEqual(status, 200, data)
        self.assertEqual(data["now"], self.fixture.clock.now)
        return data["sessions"]

    def test_a_queued_job_is_no_session_and_a_claimed_one_is_starting(self):
        self.assertEqual(self.sessions(), [])
        self.claim(self.buildbox)
        [one] = self.sessions()
        self.assertEqual((one["kind"], one["id"], one["state"], one["machine"], one["claimed_at"], one["last_output_at"], one["lines"]),
                         ("job", self.job["id"], "starting", "buildbox", START_TIME, None, []))

    def test_a_running_job_says_what_it_did_last_and_what_it_waits_on(self):
        self.begin()
        self.post(say("On it.", START_TIME + 1) + use("Bash", {"command": "npm test"}, START_TIME + 2))
        self.fixture.clock.advance(10)
        [one] = self.sessions()
        self.assertEqual((one["state"], one["last_output_at"]), ("running", START_TIME + 2))
        self.assertEqual(one["step"], {"text": "npm test", "since": START_TIME + 2})
        self.assertEqual([line["kind"] for line in one["lines"]], ["say", "command"])
        self.assertEqual((one["title"], one["project"], one["parent_title"]), ("Fix it", self.job["repo"], None))

    def test_a_time_in_the_future_counts_as_now(self):
        self.begin()
        self.post(say("early", START_TIME + 500))
        self.assertEqual(self.sessions()[0]["last_output_at"], START_TIME)

    def test_a_machine_that_stopped_reporting_makes_it_stalled(self):
        self.begin()
        self.fixture.clock.advance(self.fixture.config["lease_seconds"] + 1)
        [one] = self.sessions()
        self.assertEqual((one["state"], one["lease_until"]), ("stalled", START_TIME + self.fixture.config["lease_seconds"]))

    def test_only_what_was_added_is_read(self):
        self.begin()
        size = self.post(say("one", START_TIME))
        self.sessions()
        with mock.patch.object(live_digest, "read_from", wraps=live_digest.read_from) as read:
            self.sessions()
            read.assert_not_called()
            self.post(say("two", START_TIME), offset=size)
            self.assertEqual([line["text"] for line in self.sessions()[0]["lines"]], ["one", "two"])
            self.assertEqual([call.args[1] for call in read.call_args_list], [size])

    def test_a_long_backlog_is_read_from_its_end_only(self):
        self.begin()
        self.post(b"".join(say("line %d" % n, START_TIME + n) for n in range(100)))
        with mock.patch.object(live_digest, "read_from", wraps=live_digest.read_from) as read:
            [one] = self.sessions()
        self.assertEqual([line["text"] for line in one["lines"]], ["line 97", "line 98", "line 99"])
        size = os.path.getsize(self.fixture.jobs.live_files.path_for(self.job["id"], 1, 0))
        self.assertEqual(read.call_args.args[1], size - 2000)

    def test_a_newest_line_longer_than_the_tail_is_still_read(self):
        self.begin()
        self.post(say("before", START_TIME) + answer("x" * 9000, START_TIME + 700))
        self.fixture.clock.advance(710)
        [one] = self.sessions()
        self.assertEqual(one["last_output_at"], START_TIME + 700)

    def test_the_stored_transcript_answers_while_the_job_has_not_been_reported_yet(self):
        # Storing it removes the live copy. Without this the session would look silent since its claim.
        self.begin()
        data = say("nearly done", START_TIME + 5)
        self.post(data)
        self.fixture.clock.advance(5)
        self.assertEqual(self.sessions()[0]["last_output_at"], START_TIME + 5)
        status, got = self.request("PUT", "/v1/jobs/{}/transcript?round=0&session_id={}".format(self.job["id"], SESSION_A), self.buildbox, data)
        self.assertEqual(status, 200, got)
        self.fixture.clock.advance(900)
        for asked in (self.sessions, lambda: Sessions(self.fixture.jobs).at_work()["sessions"]):  # the second: after a restart
            [one] = asked()
            self.assertEqual((one["last_output_at"], [line["text"] for line in one["lines"]]), (START_TIME + 5, ["nearly done"]))

    def test_a_session_that_ended_is_gone_and_forgotten(self):
        self.begin()
        self.post(say("one", START_TIME))
        self.sessions()
        self.request("POST", "/v1/jobs/{}/cancel".format(self.job["id"]), self.approver, {})
        self.assertEqual(self.sessions(), [])
        self.assertEqual(self.server.app.sessions.held(), 0)

    def test_only_the_approver_may_read_it_and_nothing_is_written(self):
        self.begin()
        before = len(self.fixture.events())
        self.sessions()
        self.assertEqual(len(self.fixture.events()), before)
        self.assertRefused("GET", "/v1/sessions", self.reader, "dash-reader")
        self.assertRefused("GET", "/v1/sessions", self.buildbox, "worker-buildbox")

    def test_a_graph_runs_output_and_node_are_read_from_its_current_step(self):
        claimed = self.begin()
        store = self.fixture.jobs.store
        with store.transaction() as db:
            db.execute("UPDATE jobs SET graph_version = 2, graph_started = ? WHERE id = ?", (START_TIME, claimed["id"]))
            db.execute("INSERT INTO graph_streams VALUES (?, 1, 0, 1, 's', 0, ?)", (claimed["id"], say("understanding", START_TIME + 3)))
        self.fixture.clock.advance(10)
        [one] = self.sessions()
        self.assertEqual((one["node"], one["lines"], one["last_output_at"]),
                         ("understand", [{"kind": "say", "text": "understanding"}], START_TIME + 3))

    def test_the_place_in_a_checked_run_is_what_its_assignment_says(self):
        claimed = self.begin()
        with self.fixture.jobs.store.transaction() as db:
            db.execute("UPDATE jobs SET graph_version = 2, graph_started = ? WHERE id = ?", (START_TIME, claimed["id"]))
            for seq, step in enumerate((None, ("understand", "cross_check"), ("cross_check", "implement"))):
                if step:
                    db.execute("INSERT INTO graph_steps VALUES (?, 1, 0, ?, ?, 0, 'd', ?)", (claimed["id"], seq, "s%d" % seq, json.dumps(
                        {"node": step[0], "next": step[1], "at": START_TIME + seq})))
                job = db.execute("SELECT * FROM jobs WHERE id = ?", (claimed["id"],)).fetchone()
                said = execution_graph.assignment(db, job)
                self.assertEqual(execution_graph.position(db, job), (said["node"], said["seq"], START_TIME + seq if step else None))
        [one] = self.sessions()
        self.assertEqual((one["node"], one["claimed_at"]), ("implement", START_TIME + 2))

    def test_a_waiting_job_that_is_being_checked_is_named_until_the_check_is_over(self):
        def checks():
            return self.request("GET", "/v1/sessions", self.approver)[1]["checks"]

        def offer(job, expires):
            with self.fixture.jobs.store.transaction() as db:
                db.execute("INSERT OR REPLACE INTO preflight_offers VALUES (?, 'buildbox', 'k', 't', ?)", (job, expires))
        self.assertEqual(checks(), [])
        offer("tc_not_a_job", START_TIME + 900)
        offer(self.job["id"], START_TIME + 900)
        self.fixture.clock.advance(10)
        self.assertEqual(checks(), [{"id": self.job["id"], "machine": "buildbox", "since": START_TIME}])
        self.assertEqual(self.sessions(), [])  # it is no session of the job: nothing of it can be watched
        self.fixture.clock.advance(890)
        self.assertEqual(checks(), [])
        offer(self.job["id"], self.fixture.clock.now + 900)
        self.request("POST", "/v1/jobs/{}/cancel".format(self.job["id"]), self.approver, {})
        self.assertEqual(checks(), [])

    def test_the_graph_is_told_as_the_runs_really_go(self):
        """Every step that `route` can answer for a node, read from its code, is in WAYS, and nothing else is."""
        import ast
        import inspect
        route = ast.parse(inspect.getsource(execution_graph.route)).body[0]
        retry = {"verify", "partial"}  # retry_verification
        found = {}
        for block in route.body:
            if not isinstance(block, ast.If) or not (isinstance(block.test, ast.Compare) and getattr(block.test.left, "id", "") == "node"):
                continue
            if getattr(block.test.comparators[0], "value", "") == "learn":
                continue
            nodes = ast.literal_eval(block.test.comparators[0])
            for node in [nodes] if isinstance(nodes, str) else nodes:
                body = block.body
                if node in ("understand", "cross_check"):  # one block for two steps: the inner one is understand's
                    inner = next(one for one in body if isinstance(one, ast.If))
                    body = inner.body if node == "understand" else [one for one in body if one is not inner]
                answers = set()
                for one in (each for part in body for each in ast.walk(part) if isinstance(each, ast.Return)):
                    if isinstance(one.value, ast.Call):
                        answers |= retry
                        continue
                    values = [one.value]
                    while values:
                        value = values.pop()
                        if isinstance(value, ast.IfExp):
                            values += [value.body, value.orelse]
                        else:
                            answers.add(ast.literal_eval(value))
                found[node] = answers
        # The look back at the end of a coding run is not a route of a step: `advance` puts it in front of an ending
        # that `route` chose, and it passes that ending on.
        for node, ways in execution_graph.WAYS["code"].items():
            if node != "learn":
                self.assertIn("learn", ways, node)
        self.assertEqual(set(execution_graph.WAYS["code"]["learn"]), set(execution_graph.ENDINGS))
        for kind, steps in execution_graph.WAYS.items():
            for node, ways in steps.items():
                if node != "learn":
                    self.assertEqual(set(ways) - {"learn"}, found[node], node)
            self.assertEqual(execution_graph.first_node({"kind": kind, "graph_version": execution_graph.LATEST, "refresh": None}), next(iter(steps)))
            for ways in steps.values():
                self.assertTrue(set(ways) <= set(steps) | set(execution_graph.TERMINALS))
        self.assertEqual(self.request("GET", "/v1/sessions", self.approver)[1]["graph"], execution_graph.told())

    def test_a_scout_at_work_is_a_session_without_lines(self):
        now = self.fixture.clock.now
        with self.fixture.jobs.store.transaction() as db:
            agent = db.execute("INSERT INTO scouts (name, machine, enabled, definition, added_by, added_at, updated_at)"
                               " VALUES ('Project scout', 'buildbox', 1, '{}', 'x', 1, 1)").lastrowid
            for run, status, lease in (("sr_" + "a" * 12, "running", now + 60), ("sr_" + "b" * 12, "done", None)):
                db.execute("INSERT INTO scout_runs (id, agent_id, machine, definition, started_by, status, requested_at, started_at,"
                           " lease_until, project) VALUES (?, ?, 'buildbox', ?, 'x', ?, 1, ?, ?, 'octo/demo')",
                           (run, agent, json.dumps({"name": "Project scout"}), status, now - 90, lease))
        [one] = self.sessions()
        self.assertEqual((one["kind"], one["title"], one["project"], one["state"], one["started_at"]),
                         ("scout", "Project scout", "octo/demo", "running", now - 90))
