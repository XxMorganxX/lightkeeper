"""The PreToolUse policy for a research run: only Read, Glob and Grep (and the
structured answer), and only paths inside the worktree or the reading folder, symlinks followed."""

from __future__ import annotations

import os

from tests.worker.helpers import TempDirTestCase
from worker import config as worker_config
from worker import policy

CONFIG = worker_config.load_worker_config()


class ResearchPolicyTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.worktree = self.root / "worktrees" / "jb_0123456789ab-1"
        (self.worktree / "src").mkdir(parents=True)
        (self.worktree / "src" / "a.py").write_text("x\n")
        self.reading = self.root / "worktrees" / "jb_0123456789ab-1-reading"
        (self.reading / "notes").mkdir(parents=True)
        (self.reading / "notes" / "1-plan.md").write_text("plan\n")
        self.outside = self.root / "outside"
        self.outside.mkdir()
        (self.outside / "secret.md").write_text("secret\n")
        self.home = str(self.root / "home")
        os.makedirs(self.home)

    def decide(self, tool_name, tool_input, kind="research"):
        payload = {"session_id": "s", "cwd": str(self.worktree), "hook_event_name": "PreToolUse",
                   "tool_name": tool_name, "tool_input": tool_input, "tool_use_id": "toolu_1"}
        return policy.decide(payload, str(self.worktree), CONFIG, home=self.home, kind=kind,
                             read_roots=[str(self.reading)])

    def assert_allowed(self, tool_name, tool_input):
        decision = self.decide(tool_name, tool_input)
        self.assertTrue(decision.allowed, decision.reason)

    def assert_denied(self, tool_name, tool_input):
        decision = self.decide(tool_name, tool_input)
        self.assertFalse(decision.allowed, "expected a deny for %s %r" % (tool_name, tool_input))
        self.assertTrue(decision.reason)
        return decision

    def test_read_glob_and_grep_inside_the_worktree_are_allowed(self):
        self.assert_allowed("Read", {"file_path": str(self.worktree / "src" / "a.py")})
        self.assert_allowed("Glob", {"pattern": "**/*.py"})
        self.assert_allowed("Grep", {"pattern": "def ", "path": "src"})

    def test_reading_inside_the_reading_folder_is_allowed(self):
        self.assert_allowed("Read", {"file_path": str(self.reading / "notes" / "1-plan.md")})
        self.assert_allowed("Grep", {"pattern": "plan", "path": str(self.reading)})
        self.assert_allowed("Glob", {"pattern": "**/*.md", "path": str(self.reading / "notes")})

    def test_the_structured_answer_is_allowed(self):
        self.assert_allowed("StructuredOutput", {"summary": "s", "blocks": [], "left_out": []})

    def test_every_other_tool_is_refused(self):
        for tool in ("Bash", "Edit", "Write", "WebFetch", "WebSearch", "NotebookEdit", "Task", "mcp__x__y"):
            decision = self.assert_denied(tool, {"command": "ls", "file_path": str(self.worktree / "a")})
            self.assertIn("may only read", decision.reason)

    def test_a_path_outside_the_worktree_and_the_reading_folder_is_refused(self):
        self.assert_denied("Read", {"file_path": str(self.outside / "secret.md")})
        self.assert_denied("Grep", {"pattern": "x", "path": str(self.outside)})
        self.assert_denied("Read", {"file_path": str(self.reading / ".." / ".." / "outside" / "secret.md")})

    def test_a_symlink_out_of_the_reading_folder_is_refused(self):
        os.symlink(str(self.outside / "secret.md"), str(self.reading / "notes" / "2-link.md"))
        self.assert_denied("Read", {"file_path": str(self.reading / "notes" / "2-link.md")})
        os.symlink(str(self.outside), str(self.worktree / "escape"))
        self.assert_denied("Read", {"file_path": str(self.worktree / "escape" / "secret.md")})

    def test_a_folder_beside_the_reading_folder_with_its_name_as_prefix_is_refused(self):
        sibling = self.root / "worktrees" / "jb_0123456789ab-1-reading-other"
        sibling.mkdir()
        (sibling / "x.md").write_text("x\n")
        self.assert_denied("Read", {"file_path": str(sibling / "x.md")})

    def test_a_pattern_that_climbs_out_is_refused(self):
        self.assert_denied("Glob", {"pattern": "../../outside/*"})

    def test_a_missing_path_on_read_is_refused(self):
        self.assert_denied("Read", {})

    def test_the_coding_policy_is_unchanged_by_read_roots(self):
        payload = {"cwd": str(self.worktree), "tool_name": "Read",
                   "tool_input": {"file_path": str(self.reading / "notes" / "1-plan.md")}}
        self.assertFalse(policy.decide(payload, str(self.worktree), CONFIG, home=self.home, kind="code").allowed)
        payload = {"cwd": str(self.worktree), "tool_name": "Bash", "tool_input": {"command": "ls"}}
        self.assertTrue(policy.decide(payload, str(self.worktree), CONFIG, home=self.home, kind="code").allowed)

    def test_an_unknown_kind_is_refused(self):
        decision = self.decide("Read", {"file_path": str(self.worktree / "src" / "a.py")}, kind="other")
        self.assertFalse(decision.allowed)
