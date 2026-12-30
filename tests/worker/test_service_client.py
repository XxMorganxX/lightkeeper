"""The HTTP client against a tiny local server on an ephemeral port."""

from __future__ import annotations

import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from worker.service_client import HttpServiceClient, ServiceError, ServiceUnreachable

KEY = "lk_" + "cd" * 32
NEW_KEY = "lk_" + "ef" * 32


class Recorder(BaseHTTPRequestHandler):
    calls = []
    answers = {}
    only_key = None

    def log_message(self, *args):  # keep test output quiet
        pass

    def _handle(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        Recorder.calls.append({"method": self.command, "path": self.path, "body": body,
                               "auth": self.headers.get("Authorization"),
                               "type": self.headers.get("Content-Type")})
        status, headers, payload = Recorder.answers.get((self.command, self.path.split("?")[0]),
                                                        (200, {}, {"ok": True}))
        if Recorder.only_key and self.headers.get("Authorization") != "Bearer " + Recorder.only_key:
            status, headers, payload = 401, {}, {"error": {"code": "key_revoked", "message": "This key was taken away."}}
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        data = json.dumps(payload).encode()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = _handle


class HttpServiceClientTests(unittest.TestCase):
    def setUp(self):
        Recorder.calls = []
        Recorder.answers = {}
        Recorder.only_key = None
        self.server = HTTPServer(("127.0.0.1", 0), Recorder)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.client = HttpServiceClient(self.url, KEY, timeout_seconds=5)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_every_call_carries_the_key(self):
        self.client.heartbeat(["octo/demo"])
        self.assertEqual(Recorder.calls[0]["auth"], "Bearer " + KEY)
        self.assertEqual(json.loads(Recorder.calls[0]["body"]), {"repos": ["octo/demo"], "sessions_at_once": 1, "has_room": True, "deliveries": {}, "state": "ready"})

    def test_a_check_of_a_waiting_task_has_its_own_two_calls(self):
        self.client.next_task_check()
        self.client.task_check_result({"job_id": "jb_0123456789ab", "token": "t", "result": {}})
        self.assertEqual([(call["method"], call["path"]) for call in Recorder.calls],
                         [("POST", "/v1/task_checks/next"), ("POST", "/v1/task_checks/result")])

    def test_results_and_deliveries_have_their_own_calls(self):
        job, sha = "jb_0123456789ab", "a" * 40
        self.client.put_result(job, {"head_sha": sha})
        self.client.claim_delivery()
        self.client.renew_delivery(job, sha)
        self.client.report_delivery(job, {"head_sha": sha, "outcome": "delivered"})
        self.assertEqual([(call["method"], call["path"], json.loads(call["body"])) for call in Recorder.calls], [
            ("PUT", "/v1/jobs/%s/result" % job, {"head_sha": sha}), ("POST", "/v1/deliveries", {}),
            ("POST", "/v1/jobs/%s/delivery/renew" % job, {"head_sha": sha}),
            ("POST", "/v1/jobs/%s/delivery/report" % job, {"head_sha": sha, "outcome": "delivered"})])

    def test_start_sends_session_and_branch(self):
        self.client.start("jb_0123456789ab", "sid", "lightkeeper/jb_0123456789ab-1")
        call = Recorder.calls[0]
        self.assertEqual((call["method"], call["path"]), ("POST", "/v1/jobs/jb_0123456789ab/start"))
        self.assertEqual(json.loads(call["body"]), {"session_id": "sid", "branch": "lightkeeper/jb_0123456789ab-1"})

    def test_transcript_is_put_raw_with_session_and_round_in_the_query(self):
        self.client.put_transcript("jb_0123456789ab", "sid", 2, b'{"a":1}\n')
        call = Recorder.calls[0]
        self.assertEqual(call["method"], "PUT")
        self.assertEqual(call["path"], "/v1/jobs/jb_0123456789ab/transcript?session_id=sid&round=2")
        self.assertEqual(call["body"], b'{"a":1}\n')

    def test_list_jobs_filters_by_status_and_machine(self):
        Recorder.answers[("GET", "/v1/jobs")] = (200, {}, {"jobs": [{"id": "jb_1"}]})
        self.assertEqual(self.client.list_jobs(["claimed", "running"], "buildbox"), [{"id": "jb_1"}])
        self.assertEqual(Recorder.calls[0]["path"], "/v1/jobs?status=claimed%2Crunning&machine=buildbox")

    def test_an_error_answer_becomes_a_service_error_with_its_code(self):
        Recorder.answers[("POST", "/v1/jobs/jb_0123456789ab/renew")] = (
            409, {}, {"error": {"code": "not_owner", "message": "no longer yours"}})
        with self.assertRaises(ServiceError) as raised:
            self.client.renew("jb_0123456789ab")
        self.assertEqual((raised.exception.status, raised.exception.code), (409, "not_owner"))
        self.assertNotIn(KEY, str(raised.exception))

    def test_a_redirect_is_not_followed(self):
        Recorder.answers[("POST", "/v1/claims")] = (302, {"Location": self.url + "/elsewhere"}, {})
        with self.assertRaises(ServiceError) as raised:
            self.client.claim()
        self.assertEqual(raised.exception.status, 302)
        self.assertEqual([call["path"] for call in Recorder.calls], ["/v1/claims"])

    def test_a_proxy_named_in_the_environment_never_sees_the_key(self):
        proxy = "http://127.0.0.1:1"  # nothing listens there: a call through it could not succeed
        with mock.patch.dict(os.environ, {"http_proxy": proxy, "HTTP_PROXY": proxy, "all_proxy": proxy, "no_proxy": ""}):
            HttpServiceClient(self.url, KEY, timeout_seconds=5).whoami()
        self.assertEqual([call["path"] for call in Recorder.calls], ["/v1/whoami"])

    def test_no_address_but_this_machines_is_taken(self):
        for address in ("http://desk.example.com:8747", "https://127.0.0.1:8747", "http://0.0.0.0:8747"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                HttpServiceClient(address, KEY, timeout_seconds=5)

    def test_a_replaced_key_is_read_again_once_and_the_call_goes_through(self):
        Recorder.only_key = NEW_KEY
        reads = []
        client = HttpServiceClient(self.url, KEY, 5, reread=lambda: reads.append(1) or NEW_KEY)
        self.assertEqual(client.renew("jb_0123456789ab"), {"ok": True})
        client.renew("jb_0123456789ab")
        self.assertEqual([call["auth"] for call in Recorder.calls], ["Bearer " + key for key in (KEY, NEW_KEY, NEW_KEY)])
        self.assertEqual(len(reads), 1)

    def test_a_key_that_is_over_is_refused_when_its_file_has_no_other(self):
        Recorder.only_key = NEW_KEY

        def unreadable():
            raise OSError("gone")

        for reread in (None, lambda: KEY, unreadable):
            Recorder.calls = []
            with self.subTest(reread=reread), self.assertRaises(ServiceError) as raised:
                HttpServiceClient(self.url, KEY, 5, reread=reread).renew("jb_0123456789ab")
            self.assertEqual((raised.exception.status, raised.exception.code), (401, "key_revoked"))
            self.assertEqual(len(Recorder.calls), 1)

    def test_no_server_is_unreachable_and_the_message_holds_no_key(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        client = HttpServiceClient(self.url, KEY, timeout_seconds=2)
        with self.assertRaises(ServiceUnreachable) as raised:
            client.claim()
        self.assertNotIn(KEY, str(raised.exception))
        # setUp's server is gone; give tearDown a fresh one to stop.
        self.server = HTTPServer(("127.0.0.1", 0), Recorder)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()


if __name__ == "__main__":
    unittest.main()


class ResearchReportClientTests(HttpServiceClientTests):
    def test_graph_capability_answer_and_execution_identity(self):
        job = "jb_0123456789ab"
        prefix = "/v1/jobs/" + job
        self.client.claim()
        self.client.assignment(job)
        self.client.put_answer(job, 3, {"data": "YQ=="})
        self.client.post_live(job, 2, 0, b"a", attempt=1, seq=3, session_id="sid")
        self.client.put_transcript(job, "sid", 2, b"a", attempt=1, seq=3)
        self.client.node_result(job, {"seq": 3})
        claim, *calls = Recorder.calls
        self.assertEqual(json.loads(claim["body"])["graph_versions"], [1, 2, 3])
        self.assertIs(json.loads(claim["body"])["fix_moves_base"], True)
        self.assertEqual([(c["method"], c["path"]) for c in calls], [
            ("GET", prefix + "/assignment"), ("PUT", prefix + "/answers/3"),
            ("POST", prefix + "/live?round=2&offset=0&attempt=1&seq=3&session_id=sid"),
            ("PUT", prefix + "/transcript?session_id=sid&round=2&attempt=1&seq=3"),
            ("POST", prefix + "/node_result")])

    def test_the_research_report_is_put_as_json(self):
        Recorder.answers[("PUT", "/v1/jobs/jb_0123456789ab/research_report")] = (
            200, {}, {"stored": {"attempt": 1, "sha256": "a" * 64, "blocks": 1, "tickets": 2}})
        answer = self.client.put_research_report("jb_0123456789ab", {"summary": "s", "blocks": [], "left_out": []})
        call = Recorder.calls[0]
        self.assertEqual((call["method"], call["path"], call["type"]),
                         ("PUT", "/v1/jobs/jb_0123456789ab/research_report", "application/json"))
        self.assertEqual(json.loads(call["body"]), {"summary": "s", "blocks": [], "left_out": []})
        self.assertEqual(answer["stored"]["blocks"], 1)

    def test_a_refused_report_names_the_field(self):
        Recorder.answers[("PUT", "/v1/jobs/jb_0123456789ab/research_report")] = (
            400, {}, {"error": {"code": "invalid_field", "message": "blocks[0].tickets: cites X"}})
        with self.assertRaises(ServiceError) as raised:
            self.client.put_research_report("jb_0123456789ab", {})
        self.assertEqual((raised.exception.status, raised.exception.code), (400, "invalid_field"))
        self.assertIn("cites X", raised.exception.message)
