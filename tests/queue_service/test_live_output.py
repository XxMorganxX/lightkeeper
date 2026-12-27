"""Live output: a worker posts a running round's transcript lines as they appear, and
anyone with a token reads them by byte offset. The copy is provisional: the stored transcript
is the record, and takes over once it exists."""
from __future__ import annotations

import os

from tests.queue_service.support import SESSION_A
from tests.queue_service.test_api import ServerTestCase


class LiveOutputHttpTests(ServerTestCase):
    config_overrides = {"live_read_max_bytes": 16, "live_chunk_max_bytes": 64}

    def setUp(self):
        super().setUp()
        self.heartbeat(self.buildbox)
        self.heartbeat(self.desk)
        self.job = self.add_released_job()
        self.claimed = self.claim(self.buildbox)["job"]
        self.start(self.buildbox, self.claimed)
        self.path = "/v1/jobs/{}".format(self.job["id"])

    def post(self, data, offset=0, round_text="0", token=None):
        return self.request("POST", self.path + "/live?round={}&offset={}".format(round_text, offset),
                            token or self.buildbox, data)

    def read(self, query=""):
        status, data = self.request("GET", self.path + "/live" + query, self.reader)
        self.assertEqual(status, 200, data)
        return data

    def test_lines_are_appended_in_order_and_read_back_by_offset(self):
        self.assertEqual(self.post(b"one\n"), (200, {"size": 4}))
        self.assertEqual(self.post(b"two\n", offset=4), (200, {"size": 8}))
        got = self.read()
        self.assertEqual((got["attempt"], got["round"], got["after"], got["next"], got["size"]), (1, 0, 0, 8, 8))
        self.assertEqual((got["text"], got["source"], got["running"]), ("one\ntwo\n", "live", True))
        self.assertEqual(self.read("?after=4")["text"], "two\n")
        caught_up = self.read("?after=8")
        self.assertEqual((caught_up["text"], caught_up["next"]), ("", 8))

    def test_a_chunk_at_the_wrong_offset_is_not_appended_and_the_answer_says_where_to_send_from(self):
        self.post(b"one\n")
        self.assertEqual(self.post(b"one\n"), (200, {"size": 4}))  # sent again after a lost answer
        self.assertEqual(self.post(b"three\n", offset=9), (200, {"size": 4}))  # a gap
        self.assertEqual(self.read()["text"], "one\n")

    def test_a_read_returns_whole_lines_and_never_cuts_one(self):
        self.post(b"aaaa\nbbbb\ncccc\ndddd\n")  # 20 bytes, read limit 16
        first = self.read()
        self.assertEqual((first["text"], first["next"], first["size"]), ("aaaa\nbbbb\ncccc\n", 15, 20))
        self.assertEqual(self.read("?after=15")["text"], "dddd\n")

    def test_a_line_longer_than_the_read_limit_comes_whole(self):
        line = b"x" * 40 + b"\n"
        self.post(line)
        got = self.read()
        self.assertEqual((got["text"], got["next"]), (line.decode(), 41))

    def test_only_the_jobs_own_machine_may_post_and_no_other_role(self):
        status, data = self.post(b"x\n", token=self.desk)
        self.assertEqual((status, data["error"]["code"]), (403, "not_job_owner"))
        self.assertRefused("POST", self.path + "/live?round=0&offset=0", self.approver, "ui-approver")
        self.assertRefused("POST", self.path + "/live?round=0&offset=0", self.reader, "dash-reader")
        self.assertEqual(self.read()["size"], 0)

    def test_posting_needs_a_running_job_and_its_current_round(self):
        status, data = self.post(b"x\n", round_text="1")
        self.assertEqual((status, data["error"]["code"]), (409, "round_not_current"))
        self.request("POST", self.path + "/cancel", self.approver, {})
        status, data = self.post(b"x\n")
        self.assertEqual(status, 409, data)

    def test_bad_queries_and_oversized_chunks_are_refused(self):
        self.assertEqual(self.post(b"x\n", round_text="../0")[0], 400)
        self.assertEqual(self.request("POST", self.path + "/live?round=0", self.buildbox, b"x\n")[0], 400)
        self.assertEqual(self.post(b"y" * 65)[0], 413)
        self.assertEqual(self.request("GET", self.path + "/live?after=-1", self.reader)[0], 400)
        self.assertEqual(self.request("GET", "/v1/jobs/..%2F..%2Fetc/live", self.reader)[0], 404)
        self.assertEqual(self.request("GET", "/v1/jobs/jb_000000000000/live", self.reader)[0], 404)

    def test_the_copy_stops_growing_at_the_transcript_limit(self):
        self.fixture.config["transcript_max_bytes"] = 10
        self.assertEqual(self.post(b"12345678\n")[0], 200)
        status, data = self.post(b"12\n", offset=9)
        self.assertEqual((status, data["error"]["code"]), (413, "live_full"))

    def test_no_event_is_written_for_a_chunk(self):
        before = self.kinds(self.job["id"])
        self.post(b"one\n")
        self.assertEqual(self.kinds(self.job["id"]), before)

    def test_nothing_posted_yet_reads_as_empty(self):
        got = self.read()
        self.assertEqual((got["text"], got["size"], got["source"], got["running"]), ("", 0, "none", True))

    def test_the_stored_transcript_takes_over_and_the_copy_is_removed(self):
        self.post(b"one\n")
        live_file = os.path.join(self.fixture.state_dir, "live", self.job["id"], "a1-r0.jsonl")
        self.assertTrue(os.path.exists(live_file))
        status, _ = self.request("PUT", self.path + "/transcript?session_id={}&round=0".format(SESSION_A),
                                 self.buildbox, b"one\ntwo\n")
        self.assertEqual(status, 200)
        self.assertFalse(os.path.exists(live_file))
        got = self.read("?after=4")
        self.assertEqual((got["text"], got["source"], got["size"]), ("two\n", "transcript", 8))

    def test_a_round_that_ended_reads_as_not_running(self):
        self.post(b"one\n")
        self.request("POST", self.path + "/report", self.buildbox, {"outcome": "failed", "note": "no"})
        got = self.read("?attempt=1&round=0")
        self.assertEqual((got["text"], got["running"]), ("one\n", False))

    def test_text_that_is_not_utf8_is_still_readable(self):
        self.post(b"caf\xff\n")
        self.assertEqual(self.read()["text"], "caf\ufffd\n")
