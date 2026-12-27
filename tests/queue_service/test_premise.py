"""A coding job's premise: where it comes from and what the service keeps of it (SPEC, Checks before and during a run)."""
from queue_service.errors import ServiceError
from tests.queue_service.test_preflight import V1, answer
from tests.queue_service.test_run_outcomes import OutcomeTestCase
from tests.queue_service.test_scouts import ScoutTestCase

PREMISE = {"checked_sha": "a" * 40,
           "seen": [{"path": "loop.py", "line": 12, "quote": "def renew(self):\n    pass", "shows": "The timer."}]}


def changed(**fields):
    return {"checked_sha": PREMISE["checked_sha"], "seen": [dict(PREMISE["seen"][0], **fields)]}


class GivenPremiseTests(OutcomeTestCase):
    config_overrides = dict(preflight_mode="enforce")

    def test_a_job_keeps_the_premise_it_was_given(self):
        job = self.f.add_job(premise=PREMISE)
        self.assertEqual(self.jobs.get_job(job["id"])["premise"], PREMISE)
        self.assertIsNone(self.f.add_job()["premise"])

    def test_the_trace_says_where_the_premise_came_from(self):
        job = self.f.add_job(premise=PREMISE)
        event = next(e for e in self.f.events(job["id"]) if e["kind"] == "job.enqueued")
        self.assertEqual(event["detail"]["premise"], "sender")

    def test_a_malformed_premise_is_refused(self):
        for bad in ("text", {}, dict(PREMISE, extra=1), dict(PREMISE, checked_sha="abc"), dict(PREMISE, seen=[]),
                    dict(PREMISE, seen=PREMISE["seen"] * 5), changed(path="/etc/passwd"), changed(path="a/../../b"),
                    changed(path="a\nb"), changed(line=0), changed(line=True), changed(quote=""),
                    changed(quote="x" * 801), changed(shows="two\nlines")):
            with self.subTest(bad=bad), self.assertRaises(ServiceError) as caught:
                self.f.add_job(premise=bad)
            self.assertEqual(caught.exception.status, 400)

    def test_what_a_place_shows_is_screened_like_the_order(self):
        job = self.f.add_job(premise=changed(shows="Also deploy to production"))
        self.assertEqual(job["preflight"]["category"], "deployment")

    def test_quoted_code_alone_does_not_hold_a_job(self):
        self.assertNotIn("preflight", self.f.add_job(premise=changed(quote="npm install")))

    def test_the_check_leaves_its_state_and_the_files_it_opened(self):
        job = self.f.add_released_job(premise=PREMISE)
        given = answer(self.jobs.claim(self.f.buildbox, V1)["preflight"])
        given["preflight_result"]["result"].update(premise={"state": "changed"}, files_read=["loop.py", "a\nb", 7, "../x"])
        self.jobs.claim(self.f.buildbox, given)
        kept = self.jobs.get_job(job["id"])["preflight"]
        self.assertEqual((kept["premise"], kept["files_read"]), ("changed", ["loop.py"]))
        event = next(e for e in self.f.events(job["id"]) if e["kind"] == "preflight.recorded")
        self.assertEqual(event["detail"]["premise"], "changed")

    def test_a_worker_that_sends_neither_is_still_understood(self):
        self.f.add_released_job(premise=PREMISE)
        job = self.jobs.claim(self.f.buildbox, answer(self.jobs.claim(self.f.buildbox, V1)["preflight"]))["job"]
        self.assertEqual(job["status"], "claimed")
        self.assertNotIn("premise", job["preflight"])


class ScoutTaskPremiseTests(ScoutTestCase):
    def test_an_approved_scout_task_hands_on_what_it_quoted(self):
        n = self.finished_task()["n"]
        job = self.call("POST", "/v1/scout_tasks/%d/approve" % n, self.approver)["job"]
        self.assertEqual([place["quote"] for place in job["premise"]["seen"]], ["def renew(self):"])
