"""A run's own package caches."""
from __future__ import annotations

import os

from tests.worker.helpers import TempDirTestCase
from tests.worker.test_loop import LoopTestCase
from worker import caches


class CacheTests(TempDirTestCase):
    def test_each_tool_is_sent_to_a_folder_of_its_own_beside_the_worktree(self):
        self.assertEqual(caches.environment("/work/run", {"PIP_CACHE_DIR": "pip"}), {"PIP_CACHE_DIR": "/work/run.caches/pip"})

    def test_what_cannot_be_written_in_is_removed_all_the_same_and_no_link_is_followed(self):
        tree, kept = str(self.root / "run"), self.root / "kept"
        kept.mkdir()
        (kept / "file").write_text("x")
        caches.make(tree)
        module = os.path.join(caches.folder_of(tree), "go", "pkg", "module")
        os.makedirs(module)
        open(os.path.join(module, "a.go"), "w").close()
        os.symlink(str(kept), os.path.join(module, "link"))
        for folder in (module, os.path.dirname(module)):
            os.chmod(folder, 0o555)
        caches.remove(tree)
        self.assertFalse(os.path.exists(caches.folder_of(tree)))
        self.assertTrue((kept / "file").exists())

    def test_removing_what_is_not_there_is_nothing(self):
        caches.remove(str(self.root / "none"))


class RunTests(LoopTestCase):
    def test_a_runs_caches_go_with_it(self):
        self.scenario(commit=True, shell=['mkdir -p "$npm_config_cache" && echo x > "$npm_config_cache/kept"'])
        job = self.queue_job()
        self.worker.run_once()
        folder = self.worktrees / (job["id"] + "-1.caches")
        self.assertTrue((folder / "npm" / "kept").exists())
        self.service.jobs[job["id"]]["status"] = "merged"
        self.worker.clean_up_finished_runs()
        self.assertFalse(folder.exists())
