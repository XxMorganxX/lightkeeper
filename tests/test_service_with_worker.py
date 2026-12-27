"""The queue service and a worker together, over HTTP, with a stand-in for Claude Code. Their own tests
each use a fake of the other; this is where the two halves of a rule meet (SPEC, The worker)."""

from __future__ import annotations

import threading
import time

from tests.queue_service.test_api import ServerTestCase
from tests.worker.fakes import FakePullRequestOpener
from tests.worker.helpers import make_origin_and_clone
from tests.worker.test_loop import LoopTestCase as _LoopTestCase
from worker.service_client import HttpServiceClient

LIMIT = 90


class NumberedPullRequests(FakePullRequestOpener):
    """Each its own number, as on GitHub."""

    def __init__(self):
        super().__init__()
        self._lock = threading.Lock()

    def create(self, *args, **fields):
        with self._lock:
            self.number += 1
            return super().create(*args, **fields)


class ManySessionsTests(_LoopTestCase):
    def setUp(self):
        super().setUp()
        self.api = ServerTestCase("request")
        self.api.setUp()
        self.addCleanup(self.api.tearDown)
        (self.root / "other").mkdir()
        _, self.other_clone, _ = make_origin_and_clone(self.root / "other", "octo/other")
        # Every session leaves when it started and when it was done.
        self.scenario(commit=True, shell=["date +%s >> {0}/$(basename $PWD).times; sleep 5; date +%s >> {0}/$(basename $PWD).times"
                                          .format(self.root)])
        self.service = HttpServiceClient("http://127.0.0.1:%d" % self.api.port, self.api.buildbox, 10)
        self.prs = NumberedPullRequests()
        self.build(folders=[self.clone, self.other_clone], sessions_at_once=30,
                   poll_seconds=0.05)

    def times(self, job):
        start, end = (self.root / (job["id"] + "-1.times")).read_text().split()
        return int(start), int(end)

    def test_jobs_in_one_repo_and_in_another_all_go_on_together(self):
        first, same_repo, other = (self.api.add_released_job(repo=repo) for repo in ("octo/demo", "octo/demo", "octo/other"))
        jobs = self.api.fixture.jobs
        running = threading.Thread(target=self.worker.run_forever, daemon=True)
        running.start()
        deadline, together = time.time() + LIMIT, set()
        while time.time() < deadline:
            status = {job["id"]: jobs.get_job(job["id"])["status"] for job in (first, same_repo, other)}
            together.add(frozenset(job_id for job_id, state in status.items() if state in ("claimed", "running")))
            if set(status.values()) == {"in_review"}:
                break
            time.sleep(0.05)
        self.worker.stop()
        running.join(LIMIT)
        self.assertEqual(set(status.values()), {"in_review"}, status)
        self.assertIn(frozenset((first["id"], same_repo["id"], other["id"])), together)
        starts, ends = zip(*(self.times(job) for job in (first, same_repo, other)))
        self.assertLess(max(starts), min(ends))
        self.assertEqual(jobs.list_workers()[0]["sessions_at_once"], 30)
        self.assertEqual((self.prs.created, [jobs.get_job(job["id"])["pr_url"] for job in (first, other)]), ([], [None, None]))

    def test_a_plan_is_checked_here_before_anything_is_accepted_and_accepting_one_run_keeps_the_check(self):
        from tests.worker.test_check_loop import ANSWER
        from tests.worker.test_research_loop import REPORT, TICKETS
        fixture, jobs = self.api.fixture, self.api.fixture.jobs
        self.build(network_retry_seconds=[])
        block = REPORT["blocks"][0]
        plan = dict(REPORT, blocks=[dict(block, tickets=[ticket], title="Block %d" % n) for n, ticket in enumerate(TICKETS)])
        parent = self.api.add_released_job(repo="octo/demo", kind="research", ticket_refs=TICKETS)["id"]
        self.scenario(structured_output=plan)
        self.assertTrue(self.worker.run_once())
        self.assertEqual(jobs.get_job(parent)["status"], "reported", jobs.get_job(parent)["note"])
        stored = jobs.read_research_report(parent, 1)
        blocks = [job["id"] for job in jobs.approve_plan(fixture.approver, parent, {"sha256": stored["sha256"]})["jobs"]]
        for number, _ in enumerate(blocks):
            self.scenario(commit=False, shell=["echo %d > block-%d.txt" % (number, number)])
            self.assertTrue(self.worker.run_once())
        self.assertEqual([jobs.get_job(job)["status"] for job in blocks], ["in_review"] * len(blocks))
        criteria = [{"criterion": n + 1, "result": "met", "evidence": "seen"} for n in range(len(block["done_when"]))]
        self.scenario(structured_output=dict(ANSWER, runs=[{"block": n + 1, "criteria": criteria, "alerts": []} for n in range(len(blocks))],
                                             conflicts=[]))
        self.assertTrue(self.worker.run_once())  # the check finds commits that are nowhere but here
        [check] = [job for job in jobs.list_jobs() if job["kind"] == "check"]
        self.assertEqual((check["status"], jobs.read_check_report(check["id"], None)["verdict"]), ("checked", "pass"), check["note"])
        self.assertEqual(self.prs.created, [])
        head = jobs.get_job(blocks[0])["head_sha"]
        status, answer = self.api.request("POST", "/v1/jobs/%s/accept" % blocks[0], self.api.approver, {"head_sha": head, "how": "branch"})
        self.assertEqual(status, 200, answer)
        self.assertTrue(self.worker.deliveries.run_one())
        self.assertEqual(jobs.get_job(blocks[0])["status"], "delivered")
        self.assertEqual(len([job for job in jobs.list_jobs() if job["kind"] == "check"]), 1)
