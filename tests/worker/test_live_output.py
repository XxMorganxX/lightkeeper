"""Live output: while a turn runs, the worker posts the session transcript's new
whole lines. Nothing it meets may fail the round."""

from __future__ import annotations

from typing import List, Optional

from tests.worker.helpers import TempDirTestCase
from tests.worker.test_loop import JOB, LoopTestCase
from worker.live_output import LiveOutputTail
from worker.service_client import ServiceError, ServiceUnreachable


class RecordingService:
    """Holds what was posted, as the service would: appended only at the right offset."""

    def __init__(self):
        self.held = b""
        self.posts: List[tuple] = []
        self.fail_with: Optional[Exception] = None

    def post_live(self, job_id, round_number, offset, data):
        self.posts.append((job_id, round_number, offset, data))
        if self.fail_with is not None:
            raise self.fail_with
        if offset == len(self.held):
            self.held += data
        return {"size": len(self.held)}


class LiveOutputTailTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.file = self.root / "session.jsonl"
        self.service = RecordingService()
        self.found = str(self.file)

    def tail(self, chunk_bytes=1024, post_max_bytes=4096):
        return LiveOutputTail(self.service, JOB, 0, lambda: self.found, interval_seconds=3600,
                              chunk_bytes=chunk_bytes, post_max_bytes=post_max_bytes)

    def test_new_whole_lines_are_posted_from_where_the_last_post_ended(self):
        tail = self.tail()
        self.file.write_bytes(b"one\ntwo\n")
        tail.send_new()
        with open(str(self.file), "ab") as handle:
            handle.write(b"three\n")
        tail.send_new()
        self.assertEqual(self.service.posts, [(JOB, 0, 0, b"one\ntwo\n"), (JOB, 0, 8, b"three\n")])

    def test_a_line_still_being_written_waits_for_its_newline(self):
        tail = self.tail()
        self.file.write_bytes(b"one\ntw")
        tail.send_new()
        self.assertEqual(self.service.held, b"one\n")
        with open(str(self.file), "ab") as handle:
            handle.write(b"o\n")
        tail.send_new()
        self.assertEqual(self.service.held, b"one\ntwo\n")

    def test_nothing_new_posts_nothing(self):
        tail = self.tail()
        self.file.write_bytes(b"one\n")
        tail.send_new()
        tail.send_new()
        self.assertEqual(len(self.service.posts), 1)

    def test_a_long_backlog_goes_in_chunks_of_whole_lines(self):
        tail = self.tail(chunk_bytes=10)
        self.file.write_bytes(b"aaaa\nbbbb\ncccc\n")
        tail.send_new()
        self.assertEqual([post[3] for post in self.service.posts], [b"aaaa\nbbbb\n", b"cccc\n"])

    def test_a_line_longer_than_a_chunk_is_posted_whole(self):
        tail = self.tail(chunk_bytes=4)
        self.file.write_bytes(b"x" * 20 + b"\nend\n")
        tail.send_new()
        self.assertEqual(self.service.held, b"x" * 20 + b"\nend\n")

    def test_a_line_longer_than_a_post_may_be_ends_the_posting(self):
        tail = self.tail(chunk_bytes=4, post_max_bytes=8)
        self.file.write_bytes(b"x" * 20 + b"\nend\n")
        tail.send_new()
        tail.send_new()
        self.assertEqual(self.service.posts, [])

    def test_no_transcript_yet_posts_nothing_and_is_looked_for_again(self):
        self.found = None
        tail = self.tail()
        tail.send_new()
        self.file.write_bytes(b"one\n")
        self.found = str(self.file)
        tail.send_new()
        self.assertEqual(self.service.held, b"one\n")

    def test_an_unreachable_service_is_tried_again_from_the_same_place(self):
        tail = self.tail()
        self.file.write_bytes(b"one\n")
        self.service.fail_with = ServiceUnreachable("down")
        tail.send_new()
        self.service.fail_with = None
        tail.send_new()
        self.assertEqual(self.service.held, b"one\n")

    def test_a_refusal_ends_the_posting_for_the_round(self):
        tail = self.tail()
        self.file.write_bytes(b"one\n")
        self.service.fail_with = ServiceError(409, "wrong_state", "not running")
        tail.send_new()
        self.service.fail_with = None
        tail.send_new()
        self.assertEqual(len(self.service.posts), 1)

    def test_the_services_answer_decides_where_to_send_from(self):
        tail = self.tail()
        self.service.held = b"one\n"  # an earlier post landed but its answer was lost
        self.file.write_bytes(b"one\ntwo\n")
        tail.send_new()
        tail.send_new()
        self.assertEqual(self.service.held, b"one\ntwo\n")

    def test_halting_sends_what_the_turn_wrote_last(self):
        tail = self.tail()
        tail.start()
        self.file.write_bytes(b"one\n")
        tail.halt()
        self.assertEqual(self.service.held, b"one\n")
        self.assertFalse(tail.is_alive())

    def test_an_unexpected_error_never_leaves_the_tail(self):
        tail = self.tail()
        self.file.write_bytes(b"one\n")
        self.service.fail_with = RuntimeError("boom")
        tail.send_new()  # must not raise


class LiveOutputInARunTests(LoopTestCase):
    def test_a_run_posts_its_transcript_as_live_output_before_the_transcript_upload(self):
        self.queue_job()
        self.worker.run_once()
        live = [call for call in self.service.calls if call[0] == "post_live"]
        self.assertTrue(live, "the run posted no live output")
        self.assertEqual(self.service.live[(JOB, 0)], self.service.transcripts[0]["data"])
        names = [call[0] for call in self.service.calls]
        self.assertLess(names.index("post_live"), names.index("put_transcript"))
        self.assertEqual(self.report()["outcome"], "ready")

    def test_a_service_that_refuses_live_output_does_not_fail_the_run(self):
        self.service.live_error = ServiceError(409, "wrong_state", "not running")
        self.queue_job()
        self.worker.run_once()
        self.assertEqual(self.report()["outcome"], "ready")
