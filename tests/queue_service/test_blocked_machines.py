"""A machine that has not proved that it holds an agent in is given no work, whatever it asks for."""
from __future__ import annotations

from queue_service import api
from tests.queue_service.support import REPO
from tests.queue_service.test_discussions import ROOT as DISCUSSIONS
from tests.queue_service.test_discussions import DiscussionTestCase
from tests.queue_service.test_scouts import definition
from tests.queue_service.test_task_lake import ROOT as TASK_LAKE

CLAIMS = {"/v1/claims": "job", "/v1/scout_claims": "run", TASK_LAKE + "/claims": "run", DISCUSSIONS + "/claims": "turn"}


class BlockedMachineTests(DiscussionTestCase):
    def say(self, state, **more):
        return self.call("POST", "/v1/workers/heartbeat", self.desk, dict({"state": state, "repos": [REPO]}, **more))

    def work_for_every_route(self):
        self.fixture.add_released_job(pin_machine="desk")
        self.call("POST", "/v1/scouts", self.approver, definition(machine="desk"), 201)
        self.call("POST", TASK_LAKE, self.notes_app, {"title": "A walk", "text": "Show how old each task is."}, 201)
        self.open()
        self.ask()

    def given(self, path):
        return self.call("POST", path, self.desk, {})[CLAIMS[path]]

    def test_it_gets_nothing_from_any_claim_route_and_everything_once_it_is_ready(self):
        self.call("POST", "/v1/workers/heartbeat", self.buildbox, {"state": "ready", "repos": []})
        self.say("blocked", reason="It has not run yet", sessions_at_once=9)
        self.work_for_every_route()
        for path in CLAIMS:
            self.assertIsNone(self.given(path), path)
        self.say("ready", sessions_at_once=9)
        for path in CLAIMS:
            self.assertIsNotNone(self.given(path), path)

    def test_there_is_no_other_route_that_gives_out_work(self):
        # A new one has to ask places.may_claim too, and to be added to the test above.
        self.assertEqual({pattern for _, pattern, *_ in api.ROUTES if "claims" in pattern}, set(CLAIMS))

    def test_a_machine_that_never_said_how_it_is_gets_nothing(self):
        self.call("POST", TASK_LAKE, self.notes_app, {"title": "A walk", "text": "Show how old each task is."}, 201)
        laptop = self.fixture.keys.create("worker-spare", "worker", machine="spare")
        self.assertIsNone(self.call("POST", TASK_LAKE + "/claims", laptop, {})["run"])

    def test_it_must_say_how_it_is(self):
        for state in (None, "fine", True):
            self.refused("invalid_field", 400, "POST", "/v1/workers/heartbeat", self.desk, {"state": state, "repos": [REPO]})

    def test_its_state_and_reason_are_shown_and_each_change_is_in_the_trace_once(self):
        for _ in range(2):
            self.say("blocked", reason="Read a file in the home folder")
        shown = next(one for one in self.call("GET", "/v1/workers", self.reader)["workers"] if one["machine"] == "desk")
        self.assertEqual((shown["state"], shown["reason"]), ("blocked", "Read a file in the home folder"))
        self.say("ready", reason="left over")
        shown = next(one for one in self.call("GET", "/v1/workers", self.reader)["workers"] if one["machine"] == "desk")
        self.assertEqual((shown["state"], shown["reason"]), ("ready", None))
        changes = [event for event in self.fixture.events() if event["kind"] == "machine.state_changed"]
        self.assertEqual([(event["detail"]["from"], event["detail"]["to"], event["detail"]["reason"], event["subject"]) for event in changes],
                         [("ready", "blocked", "Read a file in the home folder", "machine:desk"), ("blocked", "ready", None, "machine:desk")])

    def test_another_machine_takes_what_a_better_placed_one_may_not(self):
        self.call("POST", "/v1/workers/preferred", self.approver, {"repo": REPO, "machine": "desk"})
        self.say("blocked", reason="x")
        job = self.fixture.add_released_job()
        self.assertEqual(self.claim_job(self.buildbox)["id"], job["id"])

    def claim_job(self, token):
        return self.call("POST", "/v1/claims", token, {})["job"]
