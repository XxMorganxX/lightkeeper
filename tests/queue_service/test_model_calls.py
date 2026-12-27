"""Model calls (SPEC, The trace): triage's classifier and the proposer keep every call
they make, whole, append-only, with the purpose taken from the token's role."""
from __future__ import annotations

import sqlite3

from tests.queue_service.test_api import ServerTestCase

COMMIT = "c0ffee" * 6 + "abcd"


def call(**fields) -> dict:
    body = {"model": "claude-sonnet-5-5", "effort": "low", "system_prompt": "You judge work orders.",
            "input": "Repository: octo/x\nTitle: Fix it", "schema": {"type": "object"},
            "output": '{"is_error": false, "structured_output": {"decision": "ask"}}', "stderr": None,
            "exit_code": 0, "ok": True, "reason": None, "cost_usd": 0.012, "started_at": 1766000000.5,
            "duration_ms": 4200, "client_commit": COMMIT, "client_dirty": False}
    body.update(fields)
    return body


class ModelCallTestCase(ServerTestCase):
    config_overrides = {"model_calls": {"window_days": 14, "text_max_chars": 64, "max_body_bytes": 65536,
                                        "page_default": 50, "page_max": 100}}

    def setUp(self):
        super().setUp()
        self.triager = self.fixture.keys.create("buildbox-triage", "triager")
        self.researcher = self.fixture.keys.create("buildbox-research", "researcher")

    def record(self, token=None, **fields):
        return self.request("POST", "/v1/model_calls", token or self.triager, call(**fields))


class RecordingTests(ModelCallTestCase):
    def test_a_triager_call_is_kept_whole_as_triage(self):
        status, data = self.record(system_prompt="short", input="also short")
        self.assertEqual(status, 201, data)
        self.assertEqual(data["call"]["purpose"], "triage")
        status, data = self.request("GET", "/v1/model_calls/{}".format(data["call"]["n"]), self.reader)
        self.assertEqual(status, 200, data)
        kept = data["call"]
        self.assertEqual(kept["actor"], "buildbox-triage")
        self.assertEqual(kept["system_prompt"], "short")
        self.assertEqual(kept["input"], "also short")
        self.assertEqual(kept["schema"], {"type": "object"})
        self.assertEqual(kept["client_commit"], COMMIT)
        self.assertIs(kept["ok"], True)
        self.assertEqual(kept["cut"], [])

    def test_a_researcher_call_is_propose_whatever_the_body_says(self):
        status, data = self.record(self.researcher, purpose="triage")
        self.assertEqual(status, 201, data)
        self.assertEqual(data["call"]["purpose"], "propose")

    def test_other_roles_cannot_record_and_are_traced(self):
        for token, actor in [(self.sender, "cli-sender"), (self.approver, "ui-approver"),
                             (self.buildbox, "worker-buildbox"), (self.reader, "dash-reader")]:
            with self.subTest(actor=actor):
                self.assertRefused("POST", "/v1/model_calls", token, actor, body=call())

    def test_each_call_writes_a_trace_event_with_no_job(self):
        status, data = self.record(ok=False, reason="timed out after 120000 ms", exit_code=None, output="")
        self.assertEqual(status, 201, data)
        events = [e for e in self.fixture.events() if e["kind"] == "model_call.recorded"]
        self.assertEqual(len(events), 1)
        self.assertIsNone(events[0]["job_id"])
        self.assertEqual(events[0]["detail"]["n"], data["call"]["n"])
        self.assertEqual(events[0]["detail"]["purpose"], "triage")
        self.assertIs(events[0]["detail"]["ok"], False)
        self.assertIn("timed out", events[0]["summary"])

    def test_long_texts_are_cut_and_named(self):
        status, data = self.record(input="x" * 200, output="y" * 200)
        self.assertEqual(status, 201, data)
        kept = self.request("GET", "/v1/model_calls/{}".format(data["call"]["n"]), self.reader)[1]["call"]
        self.assertLessEqual(len(kept["input"]), 64)
        self.assertEqual(sorted(kept["cut"]), ["input", "output"])

    def test_bad_bodies_are_refused(self):
        bad = [dict(model=""), dict(model="a\nb"), dict(ok="yes"), dict(ok=False, reason=None),
               dict(exit_code="0"), dict(cost_usd="free"), dict(duration_ms=-1), dict(client_commit="abc"),
               dict(client_dirty="no"), dict(schema=[1]), dict(input=None), dict(output=5),
               dict(reason="two\nlines", ok=False)]
        for fields in bad:
            with self.subTest(fields=fields):
                self.assertEqual(self.record(**fields)[0], 400)
        self.assertEqual(self.request("GET", "/v1/model_calls", self.reader)[1]["calls"], [])

    def test_calls_cannot_be_changed_or_deleted(self):
        self.assertEqual(self.record()[0], 201)
        connection = sqlite3.connect(self.fixture.store.database_path)
        try:
            for statement in ("UPDATE model_calls SET model = 'x'", "DELETE FROM model_calls"):
                with self.subTest(statement=statement):
                    with self.assertRaises(sqlite3.DatabaseError):
                        connection.execute(statement)
        finally:
            connection.close()


class ReadingTests(ModelCallTestCase):
    def test_the_list_is_newest_first_without_texts(self):
        self.record(input="first")
        self.record(self.researcher, input="second")
        status, data = self.request("GET", "/v1/model_calls", self.reader)
        self.assertEqual(status, 200, data)
        calls = data["calls"]
        self.assertEqual([c["purpose"] for c in calls], ["propose", "triage"])
        for name in ("system_prompt", "input", "schema", "output", "stderr"):
            self.assertNotIn(name, calls[0])
        self.assertIn("model", calls[0])

    def test_the_list_filters_by_purpose_and_time(self):
        self.record()
        self.record(self.researcher)
        data = self.request("GET", "/v1/model_calls?purpose=propose", self.reader)[1]
        self.assertEqual([c["purpose"] for c in data["calls"]], ["propose"])
        future = self.fixture.clock() + 3600
        data = self.request("GET", "/v1/model_calls?since={}".format(int(future)), self.reader)[1]
        self.assertEqual(data["calls"], [])
        self.assertEqual(self.request("GET", "/v1/model_calls?purpose=guess", self.reader)[0], 400)

    def test_an_unknown_call_is_404(self):
        for n in ("999", "abc", "-1"):
            with self.subTest(n=n):
                status, data = self.request("GET", "/v1/model_calls/" + n, self.reader)
                self.assertEqual(status, 404, data)
                self.assertEqual(data["error"]["code"], "model_call_not_found")
