import dataclasses
import json
import tempfile
from pathlib import Path

from queue_service.errors import ServiceError
from tests.queue_service.test_execution_graph import BASE, HEAD, GraphCase, SESSION_A, as_version_1
from tests.queue_service.test_research import T1

DEPLOY = dict(id="deploy", ref=T1, instruction="Restart service", effect="blocks_closure")


class TicketTests(GraphCase):
    def start_task(self):
        self.f.heartbeat()
        self.key = self.f.offer("ITEM-1", done_when=["atomic"])[T1]
        job = self.f.sources.approve(self.f.approver, "tracker", "ITEM-1", {"revision": self.key})["job"]
        self.id = job["id"]
        as_version_1(self.f, self.id)
        self.branch = self.jobs.claim(self.f.buildbox, {"graph_versions": [1]})["job"]["branch"]
        self.jobs.start(self.f.buildbox, self.id, {"session_id": SESSION_A, "branch": self.branch})
        self.step = self.jobs.assignment(self.f.buildbox, self.id)
        self.advance(dict(verdict="confirmed", evidence="import.py"))
        self.advance(dict(verdict="confirmed", evidence="race reproduced"))

    def test_a_source_cannot_stop_work_under_way(self):
        self.start_task()
        self.f.sources.withdraw(self.f.source_key(), "tracker", "ITEM-1")
        self.assertEqual(self.jobs.get_job(self.id)["status"], "running")
        self.assertEqual(self.advance(dict(
            ready=True, evidence="observed", problem="race", approach="lock", scope="import", risks=[],
            criteria=[dict(id="A", ref=T1, expected="atomic", method="test")])), "implement")

    def verified(self, *actions):
        """The task's work is done and checked."""
        self.start_task()
        self.advance(dict(ready=True, evidence="observed", problem="race", approach="lock", scope="import",
                          risks=[], criteria=[dict(id="A", ref=T1, expected="atomic", method="test")]))
        self.advance(dict(status="done", explanation="private sentinel", summary="Fixed import", tests=["unit"],
                          actions=list(actions)), HEAD)
        self.advance(dict(criteria=[dict(id="A", result="met", evidence="race passes")],
                          high_alert=False, summary="ok"), HEAD)
        self.f.host.branch_heads["main"] = BASE
        self.ready()

    def accept_as_a_pull_request(self, **said):
        job = self.f.accept_and_deliver(self.f.buildbox, self.id,
                                        packet_digest=self.jobs.review_packet(self.id)["packet_digest"], **said)
        return job["pr_url"]

    def where_it_stands(self):
        return (self.f.sources.task("tracker", "ITEM-1")["task"]["state"], self.jobs.review_packet(self.id)["authorized_refs"])

    def test_a_task_ticked_for_the_pull_request_stays_finished_whatever_the_merge_says(self):
        self.verified()
        self.accept_as_a_pull_request(refs=[T1])
        self.assertEqual(self.where_it_stands(), ("finished", [T1]))
        self.f.press_merge(self.f.approver, self.id, dict(packet_digest=self.jobs.review_packet(self.id)["packet_digest"], refs=[]))
        self.assertEqual(self.where_it_stands(), ("finished", [T1]))

    def merged_on_github(self, *actions):
        self.verified(*actions)
        url, states = self.accept_as_a_pull_request(), self.f.host.pull_requests
        self.assertEqual(self.where_it_stands(), ("open", []))
        states[url] = dataclasses.replace(states[url], state="merged")
        self.assertEqual(self.jobs.notice_merges(), 1)
        self.assertEqual(self.jobs.get_job(self.id)["status"], "merged")
        return self.where_it_stands()

    def test_a_merge_on_github_finishes_what_the_checks_cleared(self):
        self.assertEqual(self.merged_on_github(), ("finished", [T1]))

    def test_a_merge_on_github_leaves_a_task_open_that_waits_for_something_else(self):
        self.assertEqual(self.merged_on_github(DEPLOY), ("open", []))

    def test_obligations_survive_merge_and_close_is_explicit(self):
        self.verified(DEPLOY)
        user = self.f.approver
        def packet():
            return self.jobs.review_packet(self.id)
        def decide(kind, **body):
            return self.jobs.graph_decision(user, self.id, kind, dict(body, packet_digest=packet()["packet_digest"]))
        self.f.accept_and_deliver(self.f.buildbox, self.id, packet_digest=packet()["packet_digest"])
        proof = dict(head_sha=HEAD, packet_digest=packet()["packet_digest"])
        with self.assertRaises(ServiceError):
            self.f.press_merge(user, self.id, dict(proof, refs=[T1]))
        self.f.press_merge(user, self.id, proof)
        self.assertEqual(packet()["authorized_refs"], [])
        decide("actions", id="deploy", state="resolved", reason="restarted")
        self.assertEqual(packet()["authorized_refs"], [])
        [row] = self.f.sources.results("tracker")["tasks"]
        self.assertEqual((row["delivery"], row["closure"]), ("merged", "open"))
        decide("closure_intents", refs=[T1])
        self.assertEqual(packet()["authorized_refs"], [T1])
        self.assertEqual(self.f.sources.task("tracker", "ITEM-1")["task"]["state"], "finished")
        self.f.sources.withdraw(self.f.source_key(), "tracker", "ITEM-1")
        with tempfile.TemporaryDirectory() as folder:
            self.jobs.run_outcomes_export_path = str(Path(folder) / "legacy.json")
            self.assertIsNone(self.jobs.export_run_outcomes())
            text = (Path(folder) / "task-results.json").read_text()
            self.assertNotIn("private sentinel", text)
            row = json.loads(text)["tasks"][0]
            self.assertEqual((row["ref"], row["closure"], row["open_actions"]), (T1, "closed", 0))
        self.assertEqual([task["ref"] for task in self.f.sources.results("tracker")["tasks"]], [T1])
        self.f.offer("ITEM-1", source="other")
        self.assertEqual(self.f.sources.results("other")["tasks"], [])
