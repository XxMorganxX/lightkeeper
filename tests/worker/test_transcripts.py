"""Finding a session's transcript to upload. A path from a hook payload is used only if it
really is that session's transcript under Claude Code's projects dir."""

from __future__ import annotations

import os
import unittest

from tests.worker.helpers import TempDirTestCase
from worker import transcripts

SESSION = "00000000-0000-4000-8000-000000000001"


class FindTranscriptTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.projects = self.root / "projects"
        self.project = self.projects / "-Users-x-worktrees-jb"
        self.project.mkdir(parents=True)
        self.transcript = self.project / (SESSION + ".jsonl")
        self.transcript.write_text('{"type":"user"}\n')

    def find(self, recorded=()):
        return transcripts.find_transcript(str(self.projects), SESSION, list(recorded))

    def test_the_recorded_path_is_used_when_it_is_the_sessions_transcript(self):
        self.assertEqual(self.find([str(self.transcript)]), str(self.transcript))

    def test_without_a_recorded_path_the_projects_dir_is_searched(self):
        self.assertEqual(self.find(), str(self.transcript))

    def test_a_recorded_path_outside_the_projects_dir_is_ignored(self):
        secret = self.root / "tokens" / (SESSION + ".jsonl")
        secret.parent.mkdir()
        secret.write_text("LIGHTKEEPER_TOKEN=x\n")
        self.assertEqual(self.find([str(secret)]), str(self.transcript))

    def test_a_recorded_path_for_another_session_is_ignored(self):
        other = self.project / "00000000-0000-4000-8000-000000000000.jsonl"
        other.write_text("{}\n")
        self.assertEqual(self.find([str(other)]), str(self.transcript))

    def test_a_symlink_in_the_projects_dir_pointing_out_is_ignored(self):
        self.transcript.unlink()
        outside = self.root / "outside.jsonl"
        outside.write_text("secret\n")
        os.symlink(str(outside), str(self.transcript))
        self.assertIsNone(self.find([str(self.transcript)]))

    def test_a_session_id_that_is_not_a_uuid_finds_nothing(self):
        self.assertIsNone(transcripts.find_transcript(str(self.projects), "../../etc/passwd", []))

    def test_no_transcript_at_all_is_none(self):
        self.transcript.unlink()
        self.assertIsNone(self.find())


class CommandReceiptTests(unittest.TestCase):
    def test_only_matching_bash_results_and_never_raw_command_or_guessed_status(self):
        import json
        from worker.transcripts import command_receipts
        def line(role, **part):
            return json.dumps(dict(sessionId="s", type=role, message=dict(content=[part]))).encode() + b"\n"
        data = (line("assistant", type="tool_use", name="Bash", id="t", input={"command": "private"})
                + line("user", type="tool_result", tool_use_id="other", is_error=False)
                + line("user", type="tool_result", tool_use_id="t", content="sensitive"))
        self.assertEqual(command_receipts(data, "s", "digest"),
                         [dict(tool_use_id="t", failed=None, transcript_sha256="digest")])
        self.assertEqual(command_receipts(data, "different", "digest"), [])
