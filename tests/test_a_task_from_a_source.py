"""One task of a connected source, from the program that sends it to the news that it is done: the real service and a
real worker over HTTP, with the source's own key. What each part does by itself is tested beside that part."""
from __future__ import annotations

import unittest

from tests import test_nothing_leaves_before_accept as promise

REPO, TASK = "octo/demo", "home-tasks:demo-1"


class ATaskFromASource(promise.CheckedRunTestCase):
    def setUp(self):
        super().setUp()
        self.key = self.api.fixture.keys.create("home-tasks", "source", source="home-tasks", repos=[REPO])
        self.offer("The page shows the reason.")

    def call(self, method, path, key=None, body=None, expect=200):
        status, answer = self.api.request(method, path, key or self.api.approver, body)
        self.assertEqual(status, expect, answer)
        return answer

    def offer(self, outcome):
        answer = self.call("POST", "/v1/sources/home-tasks/sync", self.key, {"complete": True, "tasks": [
            {"ref": "demo-1", "title": "Say why a sign-in failed", "repo": REPO, "outcome": outcome, "done_when": ["It says why"]}]})
        self.assertEqual(answer["refused"], [])

    def task(self):
        return self.call("GET", "/v1/sources/home-tasks/tasks/demo-1")["task"]

    def news(self):
        return [item["what"] for item in self.call("GET", "/v1/sources/home-tasks/news", self.key)["news"]]

    def run_the_task(self):
        self.worker.client.heartbeat([REPO])  # a task can start once a machine says that it holds the repository
        job = self.call("POST", "/v1/sources/home-tasks/tasks/demo-1/approve", body={"revision": self.task()["revision"]}, expect=201)["job"]
        return self.run_checked(job["id"], ref=TASK, expected="It says why")

    def packet(self, job):
        return self.call("GET", "/v1/jobs/%s/review_packet" % job["id"])

    def test_it_is_done_for_its_source_when_the_work_lands_and_it_was_ticked(self):
        job = self.run_the_task()
        self.assert_nothing_left()
        packet = self.packet(job)
        self.assertEqual(packet["eligible_refs_after_merge"], [TASK])
        self.assertEqual(self.accept(job["id"], "branch", packet_digest=packet["packet_digest"], refs=[TASK])["status"], "delivered")
        self.assertEqual(self.news(), ["approved", "started", "delivered", "accepted", "accepted", "finished"])
        self.assertEqual(self.task()["state"], "finished")

    def test_a_task_that_changed_meanwhile_is_merged_only_by_who_has_seen_the_change(self):
        job = self.run_the_task()
        job = self.accept(job["id"], "pull_request", packet_digest=self.packet(job)["packet_digest"])
        self.host.add(job["pr_url"], job["branch"], job["head_sha"])
        self.host.branch_heads["main"] = job["base_sha"]
        self.offer("Something else entirely.")
        packet = self.packet(job)
        press = {"head_sha": job["head_sha"], "packet_digest": packet["packet_digest"]}
        path = "/v1/jobs/%s/merge" % job["id"]
        self.assertEqual(self.call("POST", path, body=press, expect=409)["error"]["code"], "changed_tasks_not_seen")
        self.assertEqual(self.call("POST", path, body=dict(press, changed_tasks_seen=packet["changed_tasks"]))["job"]["status"], "merged")
        # It asks for something this work did not do, so it is not done, and can be started again.
        self.assertEqual(self.news()[-1], "merged")
        self.assertEqual((self.task()["state"], self.task()["can_start"]), ("open", True))


if __name__ == "__main__":
    unittest.main()
