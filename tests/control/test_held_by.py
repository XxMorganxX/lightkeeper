"""What would be lost with a machine: the guard in front of `machine remove` and `leave` (SPEC, Machines)."""
from __future__ import annotations

import unittest

from lightkeeper.control.service_tool import held_by

FIRST, SECOND = "1" * 40, "2" * 40


class Service:
    def __init__(self, *jobs):
        self.jobs = [dict({"machine": "buildbox", "head_sha": None, "delivered_sha": None}, **job) for job in jobs]

    def json(self, method, path):
        return {"jobs": self.jobs}


class HeldByTests(unittest.TestCase):
    def held(self, **job):
        return bool(held_by(Service(job), "buildbox"))

    def test_a_result_that_was_sent_back_and_never_delivered_is_only_there(self):
        for status in ("changes_requested", "held"):  # held: the note is being checked
            self.assertTrue(self.held(status=status, head_sha=FIRST), status)
            self.assertTrue(self.held(status=status, head_sha=SECOND, delivered_sha=FIRST), status)

    def test_a_result_that_is_out_already_keeps_no_machine(self):
        for status in ("changes_requested", "held"):
            self.assertFalse(self.held(status=status, head_sha=FIRST, delivered_sha=FIRST), status)

    def test_work_without_a_result_or_that_was_given_up_keeps_no_machine(self):
        self.assertFalse(self.held(status="held"))
        self.assertFalse(self.held(status="rejected", head_sha=FIRST))

    def test_another_machines_result_is_not_counted(self):
        self.assertFalse(self.held(status="changes_requested", head_sha=FIRST, machine="desk"))


if __name__ == "__main__":
    unittest.main()
