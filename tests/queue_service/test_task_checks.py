"""Tasks checked against the code before your press (SPEC, Triage)."""
from __future__ import annotations

import hashlib
import unittest
from unittest import mock

from queue_service.config import ConfigError, load_config
from tests.queue_service.support import OTHER_REPO, REPO
from tests.queue_service.test_api import ServerTestCase
from tests.queue_service.test_preflight import answer

ALREADY = dict(verdict="reject", already_done=True, problem_exists="no", counter_evidence=["src/x.py:12: the guard is there"])


def order(ref="tracker:DEMO-1", **fields):
    return dict({"task_ref": ref, "title": "Add a guard", "prompt": "# Add a guard\n\n" + ref, "repo": REPO}, **fields)


class TaskChecksTests(ServerTestCase):
    config_overrides = {"preflight_mode": "enforce"}
    mode = "shadow"

    def setUp(self):
        super().setUp()
        self.triager = self.fixture.keys.create("auto-triage", "triager")
        self.beat()
        self.settings = self.fixture.config["task_checks"]
        if self.mode:
            self.assertEqual(self.request("POST", "/v1/triage/mode", self.approver, {"mode": self.mode})[0], 200)

    def beat(self, **fields):
        self.request("POST", "/v1/workers/heartbeat", self.buildbox,
                     dict({"repos": [REPO], "sessions_at_once": 2, "state": "ready"}, **fields))

    def put(self, *orders):
        status, data = self.request("POST", "/v1/task_checks", self.triager, {"orders": list(orders)})
        self.assertEqual(status, 200, data)

    def next(self, token=None):
        status, data = self.request("POST", "/v1/task_checks/next", token or self.buildbox, {})
        self.assertEqual(status, 200, data)
        return data["check"]

    def finish(self, offer, token=None, **verdict):
        return self.request("POST", "/v1/task_checks/result", token or self.buildbox,
                            answer(offer, **verdict)["preflight_result"])

    def checks(self):
        return self.request("GET", "/v1/task_checks", self.reader)[1]["checks"]

    def failed(self, offer):
        body = answer(offer)["preflight_result"]
        body["result"].update(error="fetch timed out", checked_sha=None)
        return self.request("POST", "/v1/task_checks/result", self.buildbox, body)


class OfferTests(TaskChecksTests):
    def test_a_check_is_recorded_beside_the_task_and_makes_no_job(self):
        self.put(order())
        offer = self.next()
        self.assertEqual((offer["job"]["title"], offer["job"]["kind"], offer["model"]), ("Add a guard", "code", "opus"))
        self.assertEqual(self.finish(offer, **ALREADY), (200, {"recorded": True}))
        check, = self.checks()
        self.assertEqual((check["task_ref"], check["decision"], check["citations"], check["checked_sha"], check["machine"]),
                         ("tracker:DEMO-1", "already_done", ["src/x.py:12: the guard is there"], "1" * 40, "buildbox"))
        self.assertEqual(check["order_sha"], hashlib.sha256(order()["prompt"].encode()).hexdigest())
        self.assertEqual(self.fixture.jobs.list_jobs(), [])
        event, = [e for e in self.fixture.events() if e["kind"] == "task.checked"]
        self.assertEqual((event["job_id"], event["detail"]["task_ref"], event["detail"]["decision"]),
                         (None, "tracker:DEMO-1", "already_done"))

    def test_an_offered_check_is_in_the_trace_before_any_answer(self):
        self.put(order())
        offer = self.next()
        event, = [e for e in self.fixture.events() if e["kind"] == "task.check_offered"]
        self.assertEqual((event["subject"], event["detail"]["model"]), ("tracker:DEMO-1", offer["model"]))

    def test_nothing_is_offered_while_triage_is_paused_for_its_misses(self):
        self.put(order())
        self.assertEqual(self.request("POST", "/v1/triage/mode", self.approver, {"mode": "act"})[0], 200)
        paused = {"paused": True, "not_worth": 3, "settled": 3, "allowed": 2}
        with mock.patch.object(type(self.fixture.jobs), "_triage_misses_in", lambda *_: paused):
            self.assertIsNone(self.next())
        self.assertIsNotNone(self.next())

    def test_the_first_in_line_is_checked_first_and_once(self):
        self.put(order("tracker:DEMO-2"), order())
        for ref in ("DEMO-2", "DEMO-1"):
            offer = self.next()
            self.assertTrue(offer["job"]["task_ref"].endswith(ref))
            self.finish(offer)
        self.assertIsNone(self.next())
        self.put(order("tracker:DEMO-2"), order())  # said again on every pass
        self.assertIsNone(self.next())

    def test_a_changed_order_or_an_old_answer_is_checked_again(self):
        self.put(order())
        self.finish(self.next())
        self.put(order(prompt="# Add another guard"))
        self.assertEqual(self.next()["job"]["prompt"], "# Add another guard")
        self.put(order())
        self.assertIsNone(self.next())
        self.fixture.clock.advance(self.settings["recheck_after_days"] * 86400 + 1)
        self.beat()
        self.assertIsNotNone(self.next())

    def test_only_what_still_waits_and_only_a_repository_the_machine_holds(self):
        self.put(order())
        self.put()
        self.assertIsNone(self.next())
        self.put(order(repo=OTHER_REPO))
        self.assertIsNone(self.next())

    def test_the_day_has_a_most(self):
        self.settings["daily_max"] = 1
        self.put(order(), order("tracker:DEMO-2"))
        self.finish(self.next())
        self.assertIsNone(self.next())
        self.fixture.clock.advance(86401)
        self.beat()
        self.assertIsNotNone(self.next())

    def test_nothing_is_offered_when_it_is_switched_off(self):
        self.put(order())
        for change in ({"daily_max": 0}, {"enabled": False}):
            before = dict(self.settings)
            self.settings.update(change)
            self.assertIsNone(self.next(), change)
            self.settings.update(before)
        self.request("POST", "/v1/triage/mode", self.approver, {"mode": "off"})
        self.assertIsNone(self.next())
        self.request("POST", "/v1/triage/mode", self.approver, {"mode": "act"})
        self.fixture.config["preflight_mode"] = "off"
        self.assertIsNone(self.next())

    def test_a_machine_that_has_not_proved_it_holds_agents_in_gets_nothing(self):
        self.put(order())
        self.beat(state="blocked")
        self.assertIsNone(self.next())

    def test_a_check_takes_a_place_and_waits_for_one(self):
        self.beat(sessions_at_once=1)
        self.put(order(), order("tracker:DEMO-2"))
        offer = self.next()
        self.assertIsNone(self.next())
        self.finish(offer)
        self.assertIsNotNone(self.next())

    def test_one_that_could_not_be_done_is_tried_again_later_and_then_left(self):
        self.put(order())
        for _ in range(self.settings["tries_max"]):
            self.assertEqual(self.failed(self.next()), (200, {"recorded": False}))
            self.assertIsNone(self.next())
            self.fixture.clock.advance(self.settings["retry_seconds"] + 1)
            self.beat()
        self.assertIsNone(self.next())
        self.assertEqual(self.checks(), [])
        self.assertEqual([e["kind"] for e in self.fixture.events() if e["kind"].startswith("task.")],
                         ["task.check_offered", "task.check_failed"] * 2)

    def test_only_the_machine_that_was_given_it_may_answer_once_and_in_time(self):
        self.put(order())
        offer = self.next()
        other = self.desk
        self.assertEqual(self.finish(offer, token=other)[0], 409)
        self.assertEqual(self.finish(dict(offer, token="other"))[0], 409)
        self.assertEqual(self.finish(offer)[0], 200)
        self.assertEqual(self.finish(offer)[0], 409)
        self.put(order(prompt="# Another"))
        late = self.next()
        self.fixture.clock.advance(901)
        self.assertEqual(self.finish(late)[0], 409)

    def test_no_other_route_treats_one_as_a_job(self):
        self.put(order())
        offer = self.next()
        self.assertEqual(self.request("POST", "/v1/claims", self.buildbox, {"preflight_version": 1})[1], {"job": None})
        self.assertEqual(self.request("POST", "/v1/claims", self.buildbox, answer(offer))[0], 404)
        job_id = offer["job"]["id"]
        self.assertEqual(self.request("GET", "/v1/jobs/" + job_id, self.approver)[0], 404)
        self.assertEqual(self.request("POST", "/v1/jobs/%s/release" % job_id, self.approver, {})[0], 404)

    def test_each_call_has_its_role(self):
        self.assertEqual(self.request("POST", "/v1/task_checks", self.approver, {"orders": []})[0], 403)
        self.assertEqual(self.request("POST", "/v1/task_checks/next", self.triager, {})[0], 403)
        self.assertEqual(self.request("POST", "/v1/task_checks/result", self.triager, {})[0], 403)

    def test_an_order_is_held_to_a_jobs_limits(self):
        for bad in (order(repo="../x"), order(title=""), order(prompt=None), order(base_branch="-x"), order(task_ref="a\nb"),
                    order(required_checks=[1])):
            self.assertEqual(self.request("POST", "/v1/task_checks", self.triager, {"orders": [bad]})[0], 400, bad)
        self.assertEqual(self.request("POST", "/v1/task_checks", self.triager, {"orders": [order()] * 61})[0], 400)

    def test_as_many_full_orders_as_are_allowed_fit_in_one_call(self):
        self.put(*[order("tracker:DEMO-%d" % n, prompt="x" * 20000) for n in range(60)])


class FreshInstallTests(TaskChecksTests):
    mode = ""  # triage is off until you turn it on

    def test_nothing_starts_a_session(self):
        self.put(order())
        self.assertIsNone(self.next())


class ConfigTests(unittest.TestCase):
    def test_the_day_may_be_none_at_all_and_is_a_whole_number(self):
        self.assertEqual(load_config({"task_checks": {"daily_max": 0}})["task_checks"]["daily_max"], 0)
        for value in (-1, 1.5, True, "3"):
            with self.assertRaises(ConfigError):
                load_config({"task_checks": {"daily_max": value}})




if __name__ == "__main__":
    unittest.main()
