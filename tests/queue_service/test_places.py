"""Several things at once on one machine (SPEC, The worker)."""
from __future__ import annotations

import unittest

from tests.queue_service.support import OTHER_REPO, REPO, SESSION_A
from tests.queue_service.test_jobs import JobTestCase
from tests.queue_service.test_preflight import V1, answer

THIRD_REPO = "octo/third"
REPOS = [REPO, OTHER_REPO, THIRD_REPO]


class PlacesTestCase(JobTestCase):
    def room(self, places, caller=None, repos=REPOS):
        self.jobs.heartbeat(caller or self.f.buildbox, {"state": "ready", "repos": list(repos), "sessions_at_once": places})

    def claimed(self, caller=None, body=None):
        job = self.jobs.claim(caller or self.f.buildbox, body)["job"]
        return job and job["id"]


class PlacesTests(PlacesTestCase):
    def test_a_machine_takes_jobs_until_its_places_are_taken(self):
        jobs = [self.f.add_released_job(repo=repo)["id"] for repo in REPOS]
        self.room(2)
        self.assertEqual([self.claimed(), self.claimed(), self.claimed()], [jobs[0], jobs[1], None])

    def test_a_machine_that_does_not_say_has_one_place(self):
        first = self.f.add_released_job()["id"]
        self.f.add_released_job(repo=OTHER_REPO)
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": REPOS})
        self.assertEqual([self.claimed(), self.claimed()], [first, None])
        self.assertEqual(self.jobs.list_workers()[0]["sessions_at_once"], 1)


    def test_jobs_in_one_repo_go_on_side_by_side(self):
        jobs = [self.f.add_released_job()["id"] for _ in range(3)]
        self.room(3)
        self.assertEqual([self.claimed() for _ in range(4)], jobs + [None])

    def test_a_stalled_run_keeps_its_place(self):
        self.room(1)
        job = self.f.add_released_job()
        claimed = self.jobs.claim(self.f.buildbox)["job"]
        self.jobs.start(self.f.buildbox, job["id"], {"session_id": SESSION_A, "branch": claimed["branch"]})
        self.f.clock.advance(self.f.config["lease_seconds"] + 1)
        self.room(1)
        self.f.add_released_job()
        self.assertIsNone(self.claimed())

    def test_another_machine_may_work_in_the_same_repo(self):
        first, second = self.f.add_released_job()["id"], self.f.add_released_job(pin_machine="desk")["id"]
        self.room(3)
        self.room(3, self.f.desk)
        self.assertEqual([self.claimed(), self.claimed(self.f.desk)], [first, second])


    def test_a_number_of_places_out_of_range_is_refused(self):
        for places in (0, -1, self.f.config["sessions_at_once_max"] + 1, "3", True, 1.5, None):
            with self.subTest(places=places):
                self.assertServiceError(400, "invalid_field", self.jobs.heartbeat, self.f.buildbox,
                                        {"state": "ready", "repos": REPOS, "sessions_at_once": places})

    def test_the_page_is_told_how_many_places_a_machine_has(self):
        self.room(3)
        self.assertEqual(self.jobs.list_workers()[0]["sessions_at_once"], 3)


class CheckPlacesTests(PlacesTestCase):
    config_overrides = {"preflight_mode": "enforce"}

    def test_checks_for_two_repos_run_side_by_side_and_each_hands_in_its_own_job(self):
        first, second = self.f.add_released_job()["id"], self.f.add_released_job(repo=OTHER_REPO)["id"]
        self.room(2)
        one, two = self.jobs.claim(self.f.buildbox, V1)["preflight"], self.jobs.claim(self.f.buildbox, V1)["preflight"]
        self.assertEqual([one["job"]["id"], two["job"]["id"]], [first, second])
        # The later one is done first: it must not have to be first in line.
        self.assertEqual(self.claimed(body=answer(two)), second)
        self.assertEqual(self.claimed(body=answer(one)), first)

    def test_a_job_being_checked_is_not_offered_again_and_its_check_takes_a_place(self):
        first, second = self.f.add_released_job()["id"], self.f.add_released_job()["id"]
        self.room(3)
        self.assertEqual([self.jobs.claim(self.f.buildbox, V1)["preflight"]["job"]["id"] for _ in range(2)], [first, second])
        self.assertEqual(self.jobs.claim(self.f.buildbox, V1), {"job": None})
        self.f.add_released_job(repo=OTHER_REPO)
        self.room(2)
        self.assertEqual(self.jobs.claim(self.f.buildbox, V1), {"job": None})


class WhichMachineTests(PlacesTestCase):
    def test_a_better_placed_machine_with_no_free_place_or_no_room_lets_the_next_one_work(self):
        self.room(1)
        self.room(2, self.f.desk)
        first, second = self.f.add_released_job()["id"], self.f.add_released_job()["id"]
        self.assertEqual([self.claimed(self.f.desk), self.claimed()], [None, first])
        self.assertEqual(self.claimed(self.f.desk), second)
        third = self.f.add_released_job()["id"]
        self.jobs.heartbeat(self.f.buildbox, {"state": "ready", "repos": REPOS, "sessions_at_once": 5, "has_room": False})
        self.assertFalse(self.jobs.list_workers()[0]["has_room"])
        self.assertEqual(self.claimed(self.f.desk), third)
        self.assertServiceError(400, "invalid_field", self.jobs.heartbeat, self.f.buildbox, {"state": "ready", "repos": REPOS, "has_room": 1})

    def prefer(self, machine, repo=REPO):
        return self.jobs.prefer_machine(self.f.approver, {"repo": repo, "machine": machine})

    def both(self):
        self.room(5)
        self.room(5, self.f.desk)

    def test_the_preferred_machine_gets_the_repo_and_only_that_repo(self):
        self.both()
        self.assertEqual(self.prefer("desk", REPO.upper()), {REPO.upper(): "desk"})
        job, other = self.f.add_released_job()["id"], self.f.add_released_job(repo=OTHER_REPO)["id"]
        self.assertEqual([self.claimed(), self.claimed(self.f.desk)], [other, job])

    def test_without_the_preferred_machine_the_next_one_works(self):
        self.both()
        self.prefer("desk")
        job = self.f.add_released_job()["id"]
        self.assertIsNone(self.claimed())
        self.f.clock.advance(self.f.config["worker_offline_after_seconds"] + 1)
        self.room(5)
        self.assertEqual(self.claimed(), job)

    def test_a_jobs_own_pin_wins_over_the_preference(self):
        self.both()
        self.prefer("desk")
        job = self.f.add_released_job(pin_machine="buildbox")["id"]
        self.assertEqual([self.claimed(self.f.desk), self.claimed()], [None, job])

    def test_a_choice_can_be_changed_and_taken_back_and_each_is_traced_once(self):
        self.both()
        self.prefer("desk")
        self.prefer("desk")
        self.assertEqual(self.prefer("buildbox"), {REPO: "buildbox"})
        self.assertEqual(self.prefer(None), {})
        self.assertEqual([(e["detail"]["machine"], e["detail"]["previous"]) for e in self.f.events()
                          if e["kind"] == "machine.preferred"], [("desk", None), ("buildbox", "desk"), (None, "buildbox")])

    def test_only_a_machine_that_holds_the_repo_can_be_preferred(self):
        self.room(5)
        self.room(5, self.f.desk, repos=[OTHER_REPO])
        for repo, machine in ((REPO, "desk"), (REPO, "spare"), (REPO, 3), ("odd", "buildbox"), (None, "buildbox")):
            with self.subTest(repo=repo, machine=machine):
                self.assertServiceError(400, "invalid_field", self.prefer, machine, repo)


if __name__ == "__main__":
    unittest.main()
