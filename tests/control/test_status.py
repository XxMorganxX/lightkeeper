"""What `lightkeeper status` says of a machine."""

import unittest
from unittest import mock

from lightkeeper.control import status
from lightkeeper.control.words import load_config


class WhyAMachineTakesNoWork(unittest.TestCase):
    def said(self, reason):
        service = mock.Mock()
        service.json.return_value = {"workers": [{"machine": "buildbox", "online": True, "reason": reason, "repos": []}]}
        return status.machines(service, load_config())["buildbox"]

    def test_a_reason_of_one_line_is_said_whole(self):
        self.assertIn("The isolation check is running.", self.said("The isolation check is running."))

    def test_of_a_crash_only_the_beginning_and_the_end_are_said(self):
        said = self.said("The test session failed: Traceback (most recent call last):\n  File \"x.py\", line 3\n    go()\nOSError: no room\n")
        self.assertIn("The test session failed: OSError: no room", said)
        self.assertNotIn("x.py", said)
        self.assertNotIn("\n", said)


if __name__ == "__main__":
    unittest.main()
