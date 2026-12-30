"""Which of the two passes beside the page run: what the service says, and what the settings say."""
from __future__ import annotations

import unittest

from lightkeeper.control import page_tool


class Service:
    def json(self, method, path):
        return {"/v1/triage/mode": {"mode": "off"}, "/v1/research/watches": {"watches": []}}[path]


class PassesTests(unittest.TestCase):
    def test_the_research_process_runs_for_grouping_learnings_too(self):
        self.assertEqual(page_tool.passes_wanted(Service(), {}), {"triage": False, "research": False})
        self.assertEqual(page_tool.passes_wanted(Service(), {"learnings.group": True}), {"triage": False, "research": True})


if __name__ == "__main__":
    unittest.main()
