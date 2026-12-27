"""The outbox: events are written locally first and leave only once the service answered for
them (SPEC, Machines)."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys

from tests.worker.helpers import TempDirTestCase
from worker import outbox
from worker.service_client import ServiceUnreachable

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class ScriptedEventsClient:
    """Answers post_events from a function of the batch; records every batch."""

    def __init__(self, answer):
        self.answer = answer
        self.batches = []

    def post_events(self, events):
        self.batches.append([event["id"] for event in events])
        return self.answer(events)


def accept_all(events):
    return {"results": [{"id": event["id"], "status": "accepted"} for event in events]}


class NewEventTests(TempDirTestCase):
    def test_an_event_gets_an_ev_id_a_timestamp_and_its_fields(self):
        event = outbox.new_event("worker.pushed", "jb_0123456789ab", "pushed", {"sha": "a" * 40}, now=1794272815.5)
        self.assertRegex(event["id"], r"^ev_[0-9a-f]{32}$")
        self.assertEqual(event["ts"], 1794272815.5)
        self.assertEqual((event["job_id"], event["kind"], event["summary"]), ("jb_0123456789ab", "worker.pushed", "pushed"))
        self.assertEqual(event["detail"], {"sha": "a" * 40})

    def test_two_events_never_share_an_id(self):
        self.assertNotEqual(outbox.new_event("worker.x", None)["id"], outbox.new_event("worker.x", None)["id"])


class OutboxTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.box = outbox.Outbox(self.root / "state" / "outbox.jsonl")

    def add(self, count):
        return [self.box.record("worker.step", "jb_0123456789ab", "step %d" % n) for n in range(count)]

    def test_the_outbox_file_is_private_to_the_user(self):
        self.add(1)
        self.assertEqual(stat.S_IMODE(os.stat(str(self.box.path)).st_mode), 0o600)

    def test_a_line_mark_or_half_a_pair_in_an_event_loses_neither_it_nor_the_next(self):
        for mark in ("\u2028", "\u2029", "\u0085", "\ud800"):
            self.box.record("tool.denied", "jb_0123456789ab", "git push #" + mark)
        self.add(1)
        client = ScriptedEventsClient(accept_all)
        result = self.box.flush(client, 10)
        self.assertEqual((result.accepted, result.error, self.box.pending()), (5, None, []))
        self.assertFalse(self.box.dead_letter_path.exists())

    def test_append_writes_one_json_line_per_event(self):
        events = self.add(2)
        self.assertEqual([e["id"] for e in self.box.pending()], [e["id"] for e in events])

    def test_flush_removes_events_the_service_accepted(self):
        self.add(3)
        result = self.box.flush(ScriptedEventsClient(accept_all), batch_size=100)
        self.assertEqual(result.accepted, 3)
        self.assertEqual(self.box.pending(), [])

    def test_flush_removes_duplicates_too(self):
        self.add(1)
        client = ScriptedEventsClient(lambda events: {"results": [{"id": events[0]["id"], "status": "duplicate"}]})
        self.box.flush(client, batch_size=100)
        self.assertEqual(self.box.pending(), [])

    def test_events_the_service_did_not_answer_for_stay(self):
        events = self.add(3)
        client = ScriptedEventsClient(lambda batch: {"results": [{"id": batch[0]["id"], "status": "accepted"}]})
        self.box.flush(client, batch_size=100)
        self.assertEqual([e["id"] for e in self.box.pending()], [e["id"] for e in events[1:]])

    def test_rejected_events_move_to_the_dead_letter_file_with_the_reason(self):
        events = self.add(2)
        client = ScriptedEventsClient(lambda batch: {"results": [
            {"id": batch[0]["id"], "status": "rejected", "reason": "kind not allowed"},
            {"id": batch[1]["id"], "status": "accepted"}]})
        self.box.flush(client, batch_size=100)
        self.assertEqual(self.box.pending(), [])
        dead = [json.loads(line) for line in self.box.dead_letter_path.read_text().splitlines()]
        self.assertEqual(dead[0]["event"]["id"], events[0]["id"])
        self.assertEqual(dead[0]["reason"], "kind not allowed")

    def test_a_failed_call_leaves_everything_in_place(self):
        events = self.add(2)

        def unreachable(batch):
            raise ServiceUnreachable("connection refused")

        result = self.box.flush(ScriptedEventsClient(unreachable), batch_size=100)
        self.assertIsNotNone(result.error)
        self.assertEqual([e["id"] for e in self.box.pending()], [e["id"] for e in events])

    def test_an_answer_with_an_unknown_status_leaves_the_event(self):
        self.add(1)
        client = ScriptedEventsClient(lambda batch: {"results": [{"id": batch[0]["id"], "status": "maybe"}]})
        self.box.flush(client, batch_size=100)
        self.assertEqual(len(self.box.pending()), 1)

    def test_events_appended_while_a_batch_is_in_flight_are_kept(self):
        self.add(1)
        late = []

        def answer_and_append(batch):
            late.append(self.box.record("session.Stop", "jb_0123456789ab"))
            return accept_all(batch)

        self.box.flush(ScriptedEventsClient(answer_and_append), batch_size=1)
        # A flush sends what was there when it began, so it always ends; the late one waits.
        self.assertEqual([e["id"] for e in self.box.pending()], [e["id"] for e in late])

    def test_flush_sends_in_batches(self):
        self.add(5)
        client = ScriptedEventsClient(accept_all)
        self.box.flush(client, batch_size=2)
        self.assertEqual([len(batch) for batch in client.batches], [2, 2, 1])

    def test_a_torn_line_goes_to_the_dead_letter_file_and_does_not_block_the_rest(self):
        self.add(1)
        with open(str(self.box.path), "a") as handle:
            handle.write("{not json\n")
        self.add(1)
        self.box.flush(ScriptedEventsClient(accept_all), batch_size=100)
        self.assertEqual(self.box.pending(), [])
        self.assertIn("{not json", self.box.dead_letter_path.read_text())

    def test_concurrent_appenders_from_several_processes_lose_nothing(self):
        script = (
            "import sys; sys.path.insert(0, %r)\n"
            "from worker import outbox\n"
            "box = outbox.Outbox(%r)\n"
            "for n in range(50):\n"
            "    box.record('session.Stop', 'jb_0123456789ab', 'x' * 3000)\n"
        ) % (REPO, str(self.box.path))
        processes = [subprocess.Popen([sys.executable, "-c", script]) for _ in range(4)]
        self.add(50)
        for process in processes:
            self.assertEqual(process.wait(timeout=60), 0)
        pending = self.box.pending()
        self.assertEqual(len(pending), 250)
        self.assertEqual(len({event["id"] for event in pending}), 250)

    def test_flush_racing_appenders_keeps_every_unsent_event(self):
        script = (
            "import sys; sys.path.insert(0, %r)\n"
            "from worker import outbox\n"
            "box = outbox.Outbox(%r)\n"
            "for n in range(100):\n"
            "    box.record('session.Stop', 'jb_0123456789ab')\n"
        ) % (REPO, str(self.box.path))
        writer = subprocess.Popen([sys.executable, "-c", script])
        client = ScriptedEventsClient(accept_all)
        while writer.poll() is None:
            self.box.flush(client, batch_size=7)
        self.box.flush(client, batch_size=7)
        sent = [event_id for batch in client.batches for event_id in batch]
        self.assertEqual(len(sent), 100)
        self.assertEqual(len(set(sent)), 100)
        self.assertEqual(self.box.pending(), [])
        self.assertTrue(all(re.match(r"^ev_[0-9a-f]{32}$", event_id) for event_id in sent))
