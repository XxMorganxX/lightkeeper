"""Which notes a research run may read: each path is resolved inside notes_root with
symlinks followed, must be a Markdown file under the size cap, and is copied, never linked."""

from __future__ import annotations

import os

from tests.worker.helpers import TempDirTestCase, test_config
from worker import research


class NoteResolutionTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.config = test_config(self.root, research_note_max_bytes=100)
        self.notes_root = self.root / "notes"
        (self.notes_root / "Projects").mkdir(parents=True)
        (self.notes_root / "Projects" / "plan.md").write_text("the plan\n")
        self.outside = self.root / "private.md"
        self.outside.write_text("private\n")

    def resolve(self, path, root="default"):
        return research.resolve_note(str(self.notes_root) if root == "default" else root, path, self.config)

    def test_a_markdown_file_inside_the_root_is_taken(self):
        real, reason = self.resolve("Projects/plan.md")
        self.assertIsNone(reason)
        self.assertEqual(real, os.path.realpath(str(self.notes_root / "Projects" / "plan.md")))

    def test_a_dot_dot_escape_is_refused(self):
        self.assertEqual(self.resolve("../private.md"), (None, "outside_root"))
        self.assertEqual(self.resolve("Projects/../../private.md"), (None, "outside_root"))

    def test_an_absolute_path_outside_the_root_is_refused(self):
        self.assertEqual(self.resolve(str(self.outside)), (None, "outside_root"))

    def test_a_symlink_that_leaves_the_root_is_refused(self):
        os.symlink(str(self.outside), str(self.notes_root / "Projects" / "link.md"))
        self.assertEqual(self.resolve("Projects/link.md"), (None, "outside_root"))

    def test_a_root_with_its_name_as_prefix_is_not_the_root(self):
        sibling = self.root / "notes-other"
        sibling.mkdir()
        (sibling / "x.md").write_text("x\n")
        self.assertEqual(self.resolve("../notes-other/x.md"), (None, "outside_root"))

    def test_no_notes_root_refuses_every_note(self):
        self.assertEqual(self.resolve("Projects/plan.md", root=None), (None, "no_notes_root"))

    def test_a_file_over_the_size_cap_is_refused(self):
        (self.notes_root / "big.md").write_text("x" * 101)
        self.assertEqual(self.resolve("big.md"), (None, "too_large"))

    def test_a_file_that_is_not_markdown_is_refused(self):
        (self.notes_root / "data.json").write_text("{}")
        self.assertEqual(self.resolve("data.json"), (None, "not_markdown"))

    def test_a_missing_file_or_a_folder_is_refused(self):
        self.assertEqual(self.resolve("Projects/none.md"), (None, "not_found"))
        os.mkdir(str(self.notes_root / "dir.md"))
        self.assertEqual(self.resolve("dir.md"), (None, "not_found"))

    def test_a_value_that_is_not_a_path_is_refused(self):
        for value in (None, "", 7, "a\x00b"):
            self.assertEqual(self.resolve(value), (None, "not_a_path"))

    def test_copy_notes_copies_taken_notes_and_lists_refusals(self):
        (self.notes_root / "big.md").write_text("x" * 101)
        notes_dir = self.root / "reading" / "notes"
        copied, refused = research.copy_notes(str(self.notes_root), ["Projects/plan.md", "../private.md", "big.md"],
                                              str(notes_dir), self.config)
        self.assertEqual([entry["file"] for entry in copied], ["1-plan.md"])
        self.assertEqual(copied[0]["path"], "Projects/plan.md")
        self.assertEqual((notes_dir / "1-plan.md").read_text(), "the plan\n")
        self.assertFalse(os.path.islink(str(notes_dir / "1-plan.md")))
        self.assertEqual([(entry["path"], entry["reason"]) for entry in refused],
                         [("../private.md", "outside_root"), ("big.md", "too_large")])
