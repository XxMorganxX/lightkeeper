"""`lightkeeper job` against a tiny fake service on the socket of a temporary home."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from typing import Any, Dict, List, Tuple
from unittest import mock
from urllib.parse import urlsplit

from lightkeeper.common.paths import Home
from lightkeeper.common.unix_server import UnixHTTPServer
from lightkeeper.control import cli, identity, jobs, keys, setup

KEY = "lk_" + "ab" * 32
JOB_ID = "jb_0123456789ab"
JOB = {
    "id": JOB_ID, "title": "Fix the flaky test", "prompt": "Make test_x stable.", "repo": "octo/scratch",
    "base_branch": None, "pin_machine": None, "task_ref": "ABC-12", "source": "desk-cli", "status": "running",
    "stalled": True, "machine": "buildbox", "lease_until": 1800000060.0, "attempt": 1, "round": 0,
    "branch": "lightkeeper/jb_0123456789ab-1", "session_id": None, "pr_url": None, "head_sha": None,
    "feedback": None, "note": None, "created_at": 1800000000.0, "updated_at": 1800000000.0,
    "released_at": 1800000001.0, "started_at": 1800000002.0,
}


def event(seq, kind, actor="buildbox-worker", machine="buildbox", summary="did a thing"):
    return {"seq": seq, "id": "e{}".format(seq), "ts": 1800000000.0 + seq, "received_at": 1800000000.0 + seq,
            "job_id": JOB_ID, "actor": actor, "actor_role": "worker", "machine": machine, "attempt": 1,
            "round": 0, "kind": kind, "summary": summary, "detail": {}}


class FakeService:
    """Answers from a table of (method, path) -> (status, body) and records every request."""

    def __init__(self, socket_path: str) -> None:
        self.routes: Dict[Tuple[str, str], Any] = {}
        self.requests: List[Dict[str, Any]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def _answer(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                split = urlsplit(self.path)
                fake.requests.append({"method": self.command, "path": split.path, "query": split.query,
                                      "authorization": self.headers.get("Authorization"),
                                      "body": json.loads(body) if body else None})
                answer = fake.routes.get((self.command, split.path))
                if callable(answer):
                    answer = answer(split.query)
                status, payload = answer if answer else (404, {"error": {"code": "not_found", "message": "No."}})
                data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _answer

        self.server = UnixHTTPServer(socket_path, Handler)
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.05), daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class JobTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = os.path.realpath(tempfile.mkdtemp(prefix="lk", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.temp, ignore_errors=True)
        self.home = Home(os.path.join(self.temp, "home"))
        setup.make_folders(self.home)
        identity.save(self.home, identity.Identity("desk", identity.HOST))
        keys.write(self.home, "cli", KEY)
        self.service = FakeService(self.home.service_socket)
        self.addCleanup(self.service.stop)

    def run_job(self, *argv, out=None):
        stdout, stderr = out or io.StringIO(), io.StringIO()
        code = cli.main(["job", *argv], {"LIGHTKEEPER_HOME": self.home.root}, stdout, stderr)
        self.assertNotIn(KEY, stdout.getvalue() + stderr.getvalue())
        return code, stdout.getvalue(), stderr.getvalue()


class AddTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.service.routes[("POST", "/v1/jobs")] = (201, {"job": dict(JOB, status="held")})
        self.machines_have("octo/scratch", "local.desk/notes")

    def machines_have(self, *repos):
        self.service.routes[("GET", "/v1/workers")] = (200, {"workers": [{"machine": "desk", "repos": [repo]} for repo in repos]})

    def test_add_says_when_no_machine_has_the_repo_and_what_there_is(self):
        code, out, err = self.run_job("add", "--repo", "Octo/Scratch", "--title", "Fix it", "--prompt", "Do it")
        self.assertNotIn("No machine", out)
        code, out, err = self.run_job("add", "--repo", "notes", "--title", "Fix it", "--prompt", "Do it")
        self.assertEqual(code, 0, err)
        self.assertIn("No machine of yours has notes, so this cannot start. They have: local.desk/notes, octo/scratch", out)
        self.machines_have()
        self.assertIn("No machine has found a repository yet", self.run_job("add", "--repo", "a/b", "--title", "t", "--prompt", "p")[1])

    def test_add_posts_the_job_with_the_command_lines_own_key(self):
        code, out, err = self.run_job("add", "--repo", "octo/scratch", "--title", "Fix it", "--prompt", "Do it")
        self.assertEqual(code, 0, err)
        request = self.service.requests[0]
        self.assertEqual((request["method"], request["path"], request["authorization"]),
                         ("POST", "/v1/jobs", "Bearer " + KEY))
        self.assertEqual(request["body"], {"repo": "octo/scratch", "title": "Fix it", "prompt": "Do it"})
        self.assertIn(JOB_ID, out)
        self.assertIn("held", out)

    def test_a_brain_dump_is_saved_from_a_file_and_said_to_be_there_already_the_second_time(self):
        path = os.path.join(self.temp, "walk.txt")
        with open(path, "w") as handle:
            handle.write("Show ages.")
        for duplicate, words in ((False, "Saved as BD-1."), (True, "Already saved as BD-1.")):
            self.service.routes[("POST", "/v1/task_lake")] = (201, {"duplicate": duplicate, "dump": {"ref": "BD-1"}})
            code, out, err = self.run_job("dump", path, "--title", "Walk")
            self.assertEqual((code, out.startswith(words)), (0, True), out + err)

    def test_a_trail_marks_the_thing_asked_about(self):
        node = {"kind": "change", "state": "ready", "title": "Ages", "cost_usd": 0.5}
        self.service.routes[("GET", "/v1/trajectory")] = (200, {"ref": "x:B-1", "nodes": [dict(node, ref="x:A-1"), dict(node, ref="x:B-1")]})
        code, out, _ = self.run_job("trail", "x:B-1")
        self.assertEqual([line[0] for line in out.splitlines()], [" ", ">"])

    def test_decisions_end_with_the_counts(self):
        one = {"idea": "VI-1", "decision": "rejected", "reason": "misheard", "job_status": None, "kind": "change", "repo": None, "title": "Ages"}
        self.service.routes[("GET", "/v1/task_lake/decisions")] = (200, {"decisions": [one], "counts": {"rejected": 1}})
        code, out, _ = self.run_job("decisions")
        self.assertEqual((code, out), (0, 'VI-1  rejected  misheard  change  -  Ages\n{"rejected": 1}\n'))

    def test_signal_tells_the_service_and_says_who_will_look(self):
        for watchers, words in ((["Codebase scouts"], "Codebase scouts will look"), ([], "no scout watches")):
            self.service.routes[("POST", "/v1/scout_signals")] = (201, {"signal": {"id": 1, "watchers": watchers}})
            code, out, err = self.run_job("signal", "--repo", "a/b", "--kind", "incident", "--note", "It fell over.")
            self.assertEqual(code, 0, err)
            self.assertIn(words, out)
        self.assertEqual(self.service.requests[0]["body"], {"repo": "a/b", "kind": "incident", "note": "It fell over."})

    def test_add_sends_base_pin_and_task_ref(self):
        self.run_job("add", "--repo", "o/n", "--title", "T", "--prompt", "P", "--base", "dev", "--pin", "desk",
                    "--task-ref", "ABC-3")
        body = self.service.requests[0]["body"]
        self.assertEqual((body["base_branch"], body["pin_machine"], body["task_ref"]), ("dev", "desk", "ABC-3"))

    def test_add_reads_the_prompt_from_a_file(self):
        path = os.path.join(self.temp, "prompt.md")
        with open(path, "w") as handle:
            handle.write("Line one\nLine two\n")
        self.run_job("add", "--repo", "o/n", "--title", "T", "--prompt-file", path)
        self.assertEqual(self.service.requests[0]["body"]["prompt"], "Line one\nLine two\n")

    def checkout(self):
        path = os.path.join(self.temp, "clone")
        os.mkdir(path)
        with open(os.path.join(path, "a.py"), "w") as handle:
            handle.write("one = 1\ntwo = 2\nthree = 3\n")
        for arguments in (["init", "-q"], ["add", "a.py"],
                          ["-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", "A"]):
            subprocess.run(["git", "-C", path, *arguments], check=True)
        head = subprocess.run(["git", "-C", path, "rev-parse", "HEAD"], check=True, capture_output=True, text=True)
        return path, head.stdout.strip()

    def test_add_reads_what_was_seen_from_the_last_commit(self):
        path, head = self.checkout()
        with open(os.path.join(path, "a.py"), "w") as handle:
            handle.write("not committed\n")
        code, _, err = self.run_job("add", "--repo", "o/n", "--title", "T", "--prompt", "P", "--checkout", path,
                                   "--seen", "a.py:2-3=Two = and three.", "--seen", "a.py:1=One.")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.service.requests[0]["body"]["premise"], {"checked_sha": head, "seen": [
            {"path": "a.py", "line": 2, "quote": "two = 2\nthree = 3", "shows": "Two = and three."},
            {"path": "a.py", "line": 1, "quote": "one = 1", "shows": "One."}]})

    def test_add_sends_nothing_when_what_was_seen_is_not_there(self):
        path, _ = self.checkout()
        for place in ("a.py", "a.py:2", "a.py:9=Past the end.", "b.py:1=No such file."):
            code, _, err = self.run_job("add", "--repo", "o/n", "--title", "T", "--prompt", "P", "--checkout", path,
                                       "--seen", place)
            self.assertNotEqual(code, 0, place)
            self.assertTrue(err)
        self.assertEqual(self.service.requests, [])

    def test_add_needs_a_prompt(self):
        code, out, err = self.run_job("add", "--repo", "o/n", "--title", "T")
        self.assertNotEqual(code, 0)
        self.assertEqual(self.service.requests, [])


class ReadCommandTests(JobTestCase):
    def test_list_passes_the_status_filter_and_prints_one_row_per_job(self):
        self.service.routes[("GET", "/v1/jobs")] = (200, {"jobs": [JOB]})
        code, out, err = self.run_job("list", "--status", "running,queued")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.service.requests[0]["query"], "status=running%2Cqueued")
        row = [line for line in out.splitlines() if JOB_ID in line][0]
        for text in ["running", "stalled", "buildbox", "octo/scratch", "Fix the flaky test"]:
            self.assertIn(text, row)

    def test_show_prints_the_job_fields_and_prompt(self):
        self.service.routes[("GET", "/v1/jobs/" + JOB_ID)] = (200, {"job": JOB})
        code, out, err = self.run_job("show", JOB_ID)
        self.assertEqual(code, 0, err)
        for text in ["status", "running", "ABC-12", "lightkeeper/jb_0123456789ab-1", "Make test_x stable."]:
            self.assertIn(text, out)

    def test_trace_prints_seq_time_actor_machine_kind_and_summary_across_pages(self):
        pages = {0: [event(1, "job.enqueued", "desk-cli", None, "added"), event(2, "job.claimed")],
                 2: [event(3, "run.started", summary="started on branch")], 3: []}

        def answer(query):
            params = dict(part.split("=") for part in query.split("&"))
            events = pages[int(params.get("after", "0"))]
            return 200, {"events": events, "last_seq": events[-1]["seq"] if events else int(params["after"])}

        self.service.routes[("GET", "/v1/events")] = answer
        with mock.patch.object(jobs, "load_config", return_value=dict(jobs.load_config(), trace_page_size=2)):
            code, out, err = self.run_job("trace", JOB_ID)
        self.assertEqual(code, 0, err)
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(len(lines), 3)
        first = lines[0].split()
        self.assertEqual(first[0], "1")
        self.assertIn("desk-cli", lines[0])
        self.assertIn("job.enqueued", lines[0])
        self.assertIn("added", lines[0])
        self.assertIn("buildbox", lines[2])
        self.assertIn("started on branch", lines[2])
        self.assertTrue(all("job=" + JOB_ID in r["query"] for r in self.service.requests))

    def test_transcript_prints_the_raw_lines(self):
        self.service.routes[("GET", "/v1/jobs/{}/transcript".format(JOB_ID))] = (200, b'{"type":"user"}\n')
        code, out, err = self.run_job("transcript", JOB_ID, "--attempt", "1", "--round", "0")
        self.assertEqual((code, out), (0, '{"type":"user"}\n'))
        self.assertEqual(self.service.requests[0]["query"], "attempt=1&round=0")

    def test_trace_shows_the_role_and_the_attempt_and_round_of_each_event(self):
        approved = dict(event(4, "job.approved", "desk-page", None, "approved"),
                        actor_role="approver", attempt=2, round=1)
        self.service.routes[("GET", "/v1/events")] = (200, {"events": [approved], "last_seq": 4})
        code, out, err = self.run_job("trace", JOB_ID)
        self.assertEqual(code, 0, err)
        self.assertIn("desk-page (approver)", out)
        self.assertIn("a2/r1", out)

    def test_transcripts_lists_each_stored_attempt_and_round(self):
        self.service.routes[("GET", "/v1/jobs/{}/transcripts".format(JOB_ID))] = (200, {"transcripts": [
            {"attempt": 1, "round": 0, "session_id": "s-one", "bytes": 120, "sha256": "ab" * 32, "stored_at": 1800000000.0},
            {"attempt": 1, "round": 1, "session_id": "s-one", "bytes": 300, "sha256": "cd" * 32, "stored_at": 1800000100.0}]})
        code, out, err = self.run_job("transcripts", JOB_ID)
        self.assertEqual(code, 0, err)
        rows = [line.split("\t") for line in out.splitlines()[1:]]
        self.assertEqual([(row[0], row[1], row[2]) for row in rows], [("1", "0", "s-one"), ("1", "1", "s-one")])

    def test_transcript_on_a_terminal_escapes_control_characters(self):
        self.service.routes[("GET", "/v1/jobs/{}/transcript".format(JOB_ID))] = (200, b'{"a":1}\n\x1b[2Jboo\n')

        class Terminal(io.StringIO):
            def isatty(self):
                return True

        out = Terminal()
        self.run_job("transcript", JOB_ID, out=out)
        self.assertNotIn("\x1b", out.getvalue())
        self.assertEqual(out.getvalue().splitlines()[0], '{"a":1}')

    def test_outcomes_prints_each_run_with_its_status_failure_and_last_words(self):
        self.service.routes[("GET", "/v1/run_outcomes")] = (200, {
            "window_days": 14, "counts": {"completed": 1, "failed": 1, "paused": 0, "blocked": 0},
            "failure_modes": [{"mode": "timed_out", "status": "failed", "count": 1, "last_at": 1800000000.0}],
            "truncated": False, "outcomes": [
                {"job_id": JOB_ID, "attempt": 1, "round": 0, "recorded_at": 1800000000.0, "machine": "buildbox",
                 "status": "failed", "failure_mode": "timed_out", "repo": "o/a", "title": "Fix the thing",
                 "note": "the turn ran past 3600 seconds", "final_response": "Still running\x1b[31m the tests"},
                {"job_id": JOB_ID, "attempt": 2, "round": 0, "recorded_at": 1800000100.0, "machine": "buildbox",
                 "status": "completed", "failure_mode": None, "repo": "o/a", "title": "Fix the thing",
                 "note": None, "final_response": None}]})
        code, out, err = self.run_job("outcomes")
        self.assertEqual(code, 0, err)
        self.assertIn("1 completed, 1 failed, 0 paused, 0 blocked in the last 14 days", out)
        self.assertIn("timed_out\t1", out)
        failed_line = [line for line in out.splitlines() if JOB_ID in line and "\tfailed\t" in line][0]
        self.assertIn("timed_out", failed_line)
        self.assertIn("Fix the thing", failed_line)
        self.assertIn("Still running", out)
        self.assertNotIn("\x1b", out)

    def test_outcomes_passes_the_status_filter_to_the_service(self):
        self.service.routes[("GET", "/v1/run_outcomes")] = (200, {
            "window_days": 14, "counts": {"completed": 0, "failed": 0, "paused": 0, "blocked": 0},
            "failure_modes": [], "truncated": False, "outcomes": []})
        code, out, err = self.run_job("outcomes", "--status", "failed,blocked")
        self.assertEqual(code, 0, err)
        self.assertIn("No run outcomes.", out)
        self.assertEqual(self.service.requests[-1]["query"], "status=failed%2Cblocked")


class ModelCallTests(JobTestCase):
    """The model calls triage and the proposer made, listed and read whole."""

    CALL = {"n": 4, "recorded_at": 1800000000.0, "actor": "buildbox-triage", "purpose": "triage",
            "model": "claude-opus-5-5", "effort": "low", "ok": False, "reason": "claude exited 1: not logged in",
            "exit_code": 1, "cost_usd": None, "started_at": 1799999990.0, "duration_ms": 800,
            "client_commit": "a" * 40, "client_dirty": False, "cut": []}

    def test_calls_lists_each_call_with_its_purpose_model_and_how_it_ended(self):
        self.service.routes[("GET", "/v1/model_calls")] = (200, {"calls": [self.CALL], "since": 1798790400.0})
        code, out, err = self.run_job("calls", "--purpose", "triage")
        self.assertEqual(code, 0, err)
        line = [line for line in out.splitlines() if line.startswith("4\t")][0]
        for part in ("triage", "claude-opus-5-5", "buildbox-triage", "aaaaaaaaaaaa"):
            self.assertIn(part, line)
        self.assertIn("not logged in", out)
        self.assertEqual(self.service.requests[-1]["query"], "purpose=triage")

    def test_calls_says_so_when_there_are_none(self):
        self.service.routes[("GET", "/v1/model_calls")] = (200, {"calls": [], "since": 0})
        code, out, err = self.run_job("calls")
        self.assertEqual(code, 0, err)
        self.assertIn("No model calls.", out)

    def test_call_prints_what_the_model_was_given_and_what_it_said_escaped(self):
        call = dict(self.CALL, system_prompt="You judge.\nAsk when unsure.", input="Repository: o/a\x1b[2J",
                    schema={"type": "object"}, output="{}", stderr="not logged in")
        self.service.routes[("GET", "/v1/model_calls/4")] = (200, {"call": call})
        code, out, err = self.run_job("call", "4")
        self.assertEqual(code, 0, err)
        for part in ("You judge.\nAsk when unsure.", "Repository: o/a", '"type": "object"', "not logged in"):
            self.assertIn(part, out)
        self.assertNotIn("\x1b", out)

    def test_call_refuses_a_number_that_is_not_one(self):
        code, out, err = self.run_job("call", "../jobs")
        self.assertNotEqual(code, 0)
        self.assertEqual(self.service.requests, [])


class UntrustedTextTests(JobTestCase):
    """Text from the service can hold what an agent wrote. It must never reach the terminal
    as control sequences."""

    PLANTED = "hi\x1b[2K\x1b[1Ahidden\x1b]52;c;ZXZpbA==\x07\r‮end\x9b"

    def assertNoControlCharacters(self, text):
        for character in text:
            if character in "\n\t":  # the CLI's own layout: rows and tab-separated columns
                continue
            self.assertFalse(ord(character) < 0x20 or 0x7f <= ord(character) <= 0x9f
                             or character in "‪‫‬‭‮⁦⁧⁨⁩",
                             repr(text))

    def test_trace_shows_control_characters_as_visible_escapes(self):
        events = [event(1, "session.Notification", summary=self.PLANTED)]
        self.service.routes[("GET", "/v1/events")] = (200, {"events": events, "last_seq": 1})
        code, out, err = self.run_job("trace", JOB_ID)
        self.assertEqual(code, 0, err)
        self.assertNoControlCharacters(out)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("\\x1b[2K", out)
        self.assertIn("\\u202e", out)

    def test_show_keeps_prompt_lines_but_escapes_everything_else(self):
        job = dict(JOB, prompt="line one\nline two " + self.PLANTED, note="bad\nnote\x1b[1A",
                   title="t\x1b]0;x\x07")
        self.service.routes[("GET", "/v1/jobs/" + JOB_ID)] = (200, {"job": job})
        code, out, err = self.run_job("show", JOB_ID)
        self.assertEqual(code, 0, err)
        self.assertNoControlCharacters(out)
        self.assertIn("line one\nline two", out)
        note_line = [line for line in out.splitlines() if line.startswith("note")][0]
        self.assertIn("bad\\nnote\\x1b[1A", note_line)

    def test_the_list_and_what_the_service_refuses_are_escaped(self):
        self.service.routes[("GET", "/v1/jobs")] = (200, {"jobs": [dict(JOB, title=self.PLANTED)]})
        self.service.routes[("GET", "/v1/jobs/" + JOB_ID)] = (409, {"error": {"code": "x\x1b", "message": "m\x1b[2K"}})
        for argv in (["list"], ["show", JOB_ID]):
            with self.subTest(argv=argv):
                code, out, err = self.run_job(*argv)
                self.assertNoControlCharacters(out + err)

    def test_an_out_of_range_time_is_printed_as_the_raw_number(self):
        events = [dict(event(1, "worker.error"), ts=1e20)]
        self.service.routes[("GET", "/v1/events")] = (200, {"events": events, "last_seq": 1})
        code, out, err = self.run_job("trace", JOB_ID)
        self.assertEqual(code, 0, err)
        self.assertIn("1e+20", out)


class ErrorTests(JobTestCase):
    def test_service_error_prints_code_and_message_and_exits_1(self):
        self.service.routes[("GET", "/v1/jobs/" + JOB_ID)] = (404, {"error": {"code": "job_not_found",
                                                                              "message": "No such job."}})
        code, out, err = self.run_job("show", JOB_ID)
        self.assertEqual(code, 1)
        self.assertIn("job_not_found", err)
        self.assertIn("No such job.", err)

    def test_malformed_job_id_is_refused_before_any_request(self):
        code, out, err = self.run_job("show", "../../v1/claims")
        self.assertEqual(code, 1)
        self.assertIn("not a job id", err)
        self.assertEqual(self.service.requests, [])

    def test_a_service_that_is_off_is_reported_plainly(self):
        os.unlink(self.home.service_socket)
        code, out, err = self.run_job("list")
        self.assertEqual(code, 1)
        self.assertIn("lightkeeper up", err)

    def test_a_machine_without_a_key_for_the_command_line_says_so(self):
        os.unlink(self.home.key_file("cli"))
        code, out, err = self.run_job("list")
        self.assertEqual(code, 1)
        self.assertIn("no key for the command line", err)
        self.assertEqual(self.service.requests, [])


RESEARCH_ID = "jb_00000000aaaa"
RESEARCH_JOB = dict(JOB, id=RESEARCH_ID, title="Tidy the importer", kind="research", status="reported",
                    ticket_refs=["tracker:ITEM-4", "tracker:ITEM-7"], parent_job=None, block=None)
BLOCK_JOB = dict(JOB, kind="code", parent_job=RESEARCH_ID, block=2, ticket_refs=["tracker:ITEM-7"])
REPORT = {
    "verdict": "consolidate", "reason": "",
    "summary": "The importer repeats itself.\nTwo tasks are one change.",
    "blocks": [{
        "title": "One parser for both formats", "explanation": "Both formats go through one parser.",
        "tickets": ["tracker:ITEM-4"], "touches": ["importer/parse.py"],
        "blast_radius": {"level": "narrow", "why": "Only the importer reads these files."},
        "leaves_alone": "The exporter.", "done_when": ["Both formats load", "Old tests pass"],
        "size": "small", "risk": "A format edge case breaks; a test would fail.", "work_order": "Do it."}],
    "left_out": [{"ticket": "tracker:ITEM-7", "why": "Needs a decision first."}],
}


class ResearchTests(JobTestCase):
    assertNoControlCharacters = UntrustedTextTests.assertNoControlCharacters

    def test_list_shows_each_jobs_kind(self):
        self.service.routes[("GET", "/v1/jobs")] = (200, {"jobs": [RESEARCH_JOB, JOB]})
        code, out, err = self.run_job("list")
        self.assertEqual(code, 0, err)
        self.assertIn("KIND", out.splitlines()[0])
        research_row = [line for line in out.splitlines() if RESEARCH_ID in line][0]
        self.assertIn("research", research_row.split("\t"))
        code_row = [line for line in out.splitlines() if JOB_ID in line][0]
        self.assertIn("code", code_row.split("\t"))

    def test_list_shows_a_blocks_parent_and_number(self):
        self.service.routes[("GET", "/v1/jobs")] = (200, {"jobs": [BLOCK_JOB]})
        code, out, err = self.run_job("list")
        self.assertEqual(code, 0, err)
        row = [line for line in out.splitlines() if JOB_ID in line][0]
        self.assertIn(RESEARCH_ID + " #2", row)

    def test_show_prints_kind_parent_block_and_ticket_refs(self):
        self.service.routes[("GET", "/v1/jobs/" + JOB_ID)] = (200, {"job": BLOCK_JOB})
        code, out, err = self.run_job("show", JOB_ID)
        self.assertEqual(code, 0, err)
        lines = {line.split()[0]: line for line in out.splitlines() if line.strip()}
        self.assertIn("code", lines["kind"])
        self.assertIn(RESEARCH_ID, lines["parent_job"])
        self.assertIn("2", lines["block"])
        self.assertIn("tracker:ITEM-7", lines["ticket_refs"])

    def test_show_of_a_job_from_before_research_reads_as_code(self):
        self.service.routes[("GET", "/v1/jobs/" + JOB_ID)] = (200, {"job": JOB})
        code, out, err = self.run_job("show", JOB_ID)
        self.assertEqual(code, 0, err)
        kind_line = [line for line in out.splitlines() if line.startswith("kind")][0]
        self.assertIn("code", kind_line)

    def test_report_prints_summary_blocks_and_left_out(self):
        self.service.routes[("GET", "/v1/jobs/" + RESEARCH_ID + "/research_report")] = (200, {
            "report": REPORT, "attempt": 1, "sha256": "c" * 64, "stored_at": 1800000000.0})
        code, out, err = self.run_job("report", RESEARCH_ID)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.service.requests[0]["path"], "/v1/jobs/" + RESEARCH_ID + "/research_report")
        for text in ["The importer repeats itself.\nTwo tasks are one change.", "Block 1", "One parser for both formats",
                     "tracker:ITEM-4", "The exporter.", "[ ] Both formats load",
                     "small", "A format edge case", "Do it.", "tracker:ITEM-7", "Needs a decision first.",
                     "c" * 64]:
            self.assertIn(text, out)
        self.assertLess(out.index("One parser"), out.index("Needs a decision first."))

    def test_report_passes_the_attempt(self):
        self.service.routes[("GET", "/v1/jobs/" + RESEARCH_ID + "/research_report")] = (200, {
            "report": REPORT, "attempt": 1, "sha256": "c" * 64, "stored_at": 1800000000.0})
        code, out, err = self.run_job("report", RESEARCH_ID, "--attempt", "1")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.service.requests[0]["query"], "attempt=1")

    def test_report_escapes_control_characters_but_keeps_summary_lines(self):
        report = dict(REPORT, summary="one\ntwo\x1b[2K", blocks=[dict(REPORT["blocks"][0], title="t\x1b]0;x\x07")])
        self.service.routes[("GET", "/v1/jobs/" + RESEARCH_ID + "/research_report")] = (200, {
            "report": report, "attempt": 1, "sha256": "c" * 64, "stored_at": 1800000000.0})
        code, out, err = self.run_job("report", RESEARCH_ID)
        self.assertEqual(code, 0, err)
        self.assertNoControlCharacters(out)
        self.assertIn("one\ntwo", out)

    def test_report_not_found_is_a_plain_error(self):
        self.service.routes[("GET", "/v1/jobs/" + RESEARCH_ID + "/research_report")] = (
            404, {"error": {"code": "report_not_found", "message": "No report."}})
        code, out, err = self.run_job("report", RESEARCH_ID)
        self.assertEqual(code, 1)
        self.assertIn("report_not_found", err)


DECLINED_REPORT = {
    "verdict": "decline", "reason": "The two tasks change unrelated parts; together they would be harder to review.",
    "summary": "Looked at both.", "blocks": [],
    "left_out": [{"ticket": "tracker:ITEM-4", "why": "Stands alone."},
                 {"ticket": "tracker:ITEM-7", "why": "Stands alone."}],
}


class ResearchVerdictTests(JobTestCase):
    def report(self, report):
        self.service.routes[("GET", "/v1/jobs/" + RESEARCH_ID + "/research_report")] = (200, {
            "report": report, "attempt": 1, "sha256": "c" * 64, "stored_at": 1800000000.0})
        code, out, err = self.run_job("report", RESEARCH_ID)
        self.assertEqual(code, 0, err)
        return out

    def test_report_says_the_verdict(self):
        out = self.report(REPORT)
        self.assertIn("Verdict: do these together", out)

    def test_report_tells_blast_radius_in_words(self):
        out = self.report(REPORT)
        self.assertIn("Blast radius: narrow. Only the importer reads these files.", out)

    def test_report_does_not_list_what_a_block_touches(self):
        out = self.report(REPORT)
        self.assertNotIn("importer/parse.py", out)
        self.assertNotIn("Touches", out)

    def test_declined_report_gives_the_reason_and_no_blocks(self):
        out = self.report(DECLINED_REPORT)
        self.assertIn("Verdict: keep these separate", out)
        self.assertIn("The two tasks change unrelated parts", out)
        self.assertNotIn("Block 1", out)
        self.assertIn("Stands alone.", out)

    def test_report_from_before_verdicts_reads_as_consolidate(self):
        old = {key: value for key, value in REPORT.items() if key not in ("verdict", "reason")}
        out = self.report(old)
        self.assertIn("Verdict: do these together", out)

    def test_unknown_verdict_is_escaped_and_block_without_blast_radius_skips_the_line(self):
        block = {key: value for key, value in REPORT["blocks"][0].items() if key != "blast_radius"}
        out = self.report(dict(REPORT, verdict="maybe\x1b[31m", blocks=[block]))
        self.assertNotIn("\x1b", out)
        self.assertIn("Verdict: maybe", out)
        self.assertNotIn("Blast radius", out)
        self.assertIn("Block 1", out)

    def test_list_and_show_say_declined(self):
        declined = dict(RESEARCH_JOB, status="declined", stalled=False)
        self.service.routes[("GET", "/v1/jobs")] = (200, {"jobs": [declined]})
        self.service.routes[("GET", "/v1/jobs/" + RESEARCH_ID)] = (200, {"job": declined})
        code, out, err = self.run_job("list")
        self.assertEqual(code, 0, err)
        self.assertIn("declined", [line for line in out.splitlines() if RESEARCH_ID in line][0].split("\t"))
        code, out, err = self.run_job("show", RESEARCH_ID)
        self.assertEqual(code, 0, err)
        self.assertIn("declined", [line for line in out.splitlines() if line.startswith("status")][0])


if __name__ == "__main__":
    unittest.main()
