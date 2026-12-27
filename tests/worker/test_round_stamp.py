"""The round stamp: before each turn the worker records which Lightkeeper commit and
which generated settings the round runs under, so a transcript can be read against its rules."""
from __future__ import annotations

import hashlib
import json

from tests.worker import fake_claude
from tests.worker.helpers import GIT, TempDirTestCase, git
from tests.worker.test_loop import JOB, REPO, LoopTestCase, first_post_with
from worker import config as worker_config
from worker.git_workspace import Git
from worker.stamp import checkout_state


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CheckoutStateTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.git = Git(GIT, worker_config.git_environment(), timeout_seconds=30)
        self.repo = self.root / "lightkeeper"
        (self.repo / "worker").mkdir(parents=True)
        (self.repo / "ui").mkdir()
        (self.repo / "worker" / "hook.py").write_text("one\n")
        (self.repo / "ui" / "page.js").write_text("one\n")
        git(["init", "-q", "-b", "main"], cwd=self.repo)
        git(["add", "-A"], cwd=self.repo)
        git(["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "first"], cwd=self.repo)
        self.head = git(["rev-parse", "HEAD"], cwd=self.repo)

    def test_a_clean_checkout_gives_its_commit_and_not_dirty(self):
        self.assertEqual(checkout_state(self.git, str(self.repo)), {"commit": self.head, "dirty": False})

    def test_a_change_under_worker_is_dirty(self):
        (self.repo / "worker" / "hook.py").write_text("two\n")
        self.assertEqual(checkout_state(self.git, str(self.repo)), {"commit": self.head, "dirty": True})

    def test_a_change_elsewhere_or_an_untracked_file_is_not_the_worker_s(self):
        (self.repo / "ui" / "page.js").write_text("two\n")
        (self.repo / "worker" / "scratch.txt").write_text("new\n")
        self.assertEqual(checkout_state(self.git, str(self.repo)), {"commit": self.head, "dirty": False})

    def test_a_folder_that_is_not_a_checkout_gives_nothing(self):
        plain = self.root / "plain"
        plain.mkdir()
        self.assertEqual(checkout_state(self.git, str(plain)), {"commit": None, "dirty": None})


class RoundStampTests(LoopTestCase):
    def stamps(self):
        return self.service.events_of("worker.round_stamped")

    def test_each_round_is_stamped_with_its_commit_settings_and_prompt(self):
        self.service.settings_digest = "a" * 64
        self.queue_job()
        self.worker.run_once()
        stamps = self.stamps()
        self.assertEqual(len(stamps), 1)
        detail = stamps[0]["detail"]
        self.assertEqual(detail["owner_settings_digest"], "a" * 64)
        self.assertEqual(stamps[0]["job_id"], JOB)
        self.assertEqual(detail["round"], 0)
        self.assertEqual(detail["lightkeeper_commit"], git(["rev-parse", "HEAD"], cwd=REPO))
        self.assertIn(detail["lightkeeper_dirty"], (True, False))
        self.assertEqual(detail["worker_started_commit"], detail["lightkeeper_commit"])
        settings_bytes = self.folder().settings_path.read_bytes()
        self.assertEqual(detail["settings_sha256"], sha256(settings_bytes))
        self.assertEqual(detail["settings"], json.loads(settings_bytes))
        prompt = self.folder().turn_path(0, "prompt").read_bytes()
        self.assertEqual(detail["prompt_sha256"], sha256(prompt))
        argv = fake_claude.calls(self.bin)[0]["argv"]
        added = argv[argv.index("--append-system-prompt") + 1]
        self.assertIn(self.config["completion_prompt"], added)
        self.assertEqual(detail["appended_prompt_sha256"], sha256(added.encode()))
        self.assertEqual(detail["model"], self.config["model"])
        self.assertEqual(detail["tools"], list(self.config["work_tools"]))

    def test_the_stamp_reaches_the_service_before_the_turn_s_transcript(self):
        self.queue_job()
        self.worker.run_once()
        names = [call[0] for call in self.service.calls]
        self.assertLess(first_post_with(self.service, "worker.round_stamped"), names.index("put_transcript"))
        # It is sent as soon as it is made, not with the round's other events.
        self.assertLess(first_post_with(self.service, "worker.round_stamped"),
                        first_post_with(self.service, "session.Stop"))

    def test_a_feedback_round_gets_its_own_stamp(self):
        self.queue_job()
        self.worker.run_once()
        self.service.send_back(JOB, "Please also say goodbye.")
        self.service.offer(JOB, resume=True, feedback="Please also say goodbye.")
        self.worker.run_once()
        stamps = self.stamps()
        self.assertEqual([s["detail"]["round"] for s in stamps], [0, 1])
        prompts = [s["detail"]["prompt_sha256"] for s in stamps]
        self.assertNotEqual(prompts[0], prompts[1])
        self.assertEqual(len(fake_claude.calls(self.bin)), 2)
