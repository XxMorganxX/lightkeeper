"""What the worker finds for the project list, and a run that names its repo (SPEC, Scouts)."""
from __future__ import annotations

import os

from tests.worker.fake_claude import calls
from tests.worker.helpers import git
from tests.worker.test_scouts import ScoutTestCase, definition
from worker.projects import find_projects, read_readme


class ReadmeTests(ScoutTestCase):
    def read(self, text, name=60, about=200):
        return read_readme(text, name, about)

    def test_the_title_and_the_first_real_paragraph(self):
        text = ("---\nid: 7\n---\n<!-- note -->\n# **Lamp** `v2`\n\n[![ci](a.png)](b)\n\n- a list\n\n"
                "Keeps the [lamp](x.md) lit\nall night. More.\n\nLater words here too.")
        self.assertEqual(self.read(text), ("Lamp v2", "Keeps the lamp lit all night. More."))

    def test_a_long_one_is_cut_at_a_sentence(self):
        self.assertEqual(self.read("# T\n\nOne short sentence here. " + "word " * 60, about=60)[1], "One short sentence here.")
        self.assertEqual(self.read("# Lamp: the keeper of every light there is\n", name=10)[0], "Lamp")

    def test_a_readme_with_nothing_to_say(self):
        self.assertEqual(self.read(""), (None, None))
        self.assertEqual(self.read("```\n# not a title\n```\n"), (None, None))


class FindTests(ScoutTestCase):
    def find(self, held=None):
        return {entry["folder"]: entry for entry in find_projects([str(self.dev)], held or {}, self.git, self.config)}

    def test_a_repo_says_what_it_is_from_its_last_commit(self):
        path = self.repo("lamp", days_ago=(400, 2, 2, 1), files={"README.md": "# The Lamp\n\nAn agent that keeps the lamp lit.\n"})
        (path / "README.md").write_text("# Half written\n")
        entry = self.find()["lamp"]
        self.assertEqual((entry["name"], entry["about"], entry["kind"], entry["repo"], entry["days"]),
                         ("The Lamp", "An agent that keeps the lamp lit.", "agentic", "octo/lamp", 2))

    def test_what_it_depends_on_tells_an_agentic_system_too(self):
        self.repo("web", files={"package.json": '{"dependencies": {"express": "1"}}'})
        self.repo("bot", files={"app/pyproject.toml": 'dependencies = ["anthropic"]'})
        found = self.find()
        self.assertEqual((found["web"]["kind"], found["bot"]["kind"], found["bot"]["name"]), ("software", "agentic", "bot"))

    def test_a_documented_folder_that_is_no_repo_is_found_and_a_bare_one_is_not(self):
        (self.dev / "mail").mkdir()
        (self.dev / "mail" / "README.md").write_text("# Mail\n\nSends mail from the terminal.\n")
        (self.dev / "junk").mkdir()
        self.assertEqual({name: entry["repo"] for name, entry in self.find().items()}, {"mail": None})

    def test_links_worktrees_and_skipped_folders_are_not_projects(self):
        real = self.repo("real")
        git(["worktree", "add", "-q", str(self.dev / "extra"), "-b", "x"], cwd=real)
        os.symlink(str(real), str(self.dev / "linked"))
        outside = self.root / "secret.md"
        outside.write_text("# Secret\n\nNot for anyone else to read.\n")
        (self.dev / "trap").mkdir()
        os.symlink(str(outside), str(self.dev / "trap" / "README.md"))
        self.repo("node_modules/pkg")
        self.assertEqual(set(self.find()), {"real"})

    def test_a_repo_held_here_is_found_wherever_its_clone_is_and_only_once(self):
        clone = self.root / "clones" / "far"
        git(["clone", "-q", str(self.repo("near")), str(clone)])
        self.assertEqual(set(self.find({"octo/far": str(clone), "OCTO/near": str(clone)})), {"near", "far"})

    def test_one_that_cannot_be_read_does_not_end_the_look(self):
        self.repo("good")
        (self.dev / "broken" / ".git").mkdir(parents=True)
        self.assertEqual(set(self.find()), {"good"})


class ReportTests(ScoutTestCase):
    def test_the_code_folders_are_looked_through_once_and_one_that_is_gone_is_said(self):
        self.repo("lamp")
        self.machine.folders.append(str(self.root / "gone"))
        for _ in range(3):
            self.worker.run_once()
        report, = self.service.found
        self.assertEqual([p["repo"] for p in report["projects"]], ["octo/lamp"])
        self.assertIn(str(self.root / "gone"), report["problem"])

    def test_a_machine_looks_through_all_of_its_own(self):
        self.repo("lamp")
        second = self.root / "second"
        git(["clone", "-q", str(self.repo("desk")), str(second / "desk")])
        self.machine.folders.append(str(second))
        self.worker.run_once()
        self.worker.run_once()
        report, = self.service.found
        self.assertEqual((report["folder"], sorted(p["repo"] for p in report["projects"])),
                         ("%s, %s" % (self.dev, second), ["local.buildbox/desk", "octo/desk", "octo/lamp"]))

    def test_a_code_folder_that_is_a_repo_itself_is_reported(self):
        self.machine.folders[:] = [str(self.repo("app"))]
        self.worker.run_once()
        self.worker.run_once()
        report, = self.service.found
        self.assertEqual((report["problem"], [p["repo"] for p in report["projects"]]), (None, ["octo/app"]))

    def test_a_machine_with_no_folder_reports_nothing(self):
        self.machine.folders.clear()
        self.worker.run_once()
        self.worker.run_once()
        report, = self.service.found
        self.assertEqual((report["folder"], report["problem"], report["projects"]), (None, None, []))


class NamedRepoTests(ScoutTestCase):
    def go(self, repo):
        self.service.run = {"id": "sr_0123456789ab", "agent_id": 1, "definition": definition(by_project=True, machine=""),
                            "known": [], "repos": [], "intentions": [], "trigger": None, "repo": repo}
        self.worker.run_once()

    def test_it_reads_the_workers_own_clone(self):
        self.repo("app")
        self.go("octo/app")
        self.assertTrue(self.worker.repos.is_cloned("octo/app"))
        survey, = self.service.surveys
        self.assertEqual([(entry["name"], entry["repo"], entry["chosen"]) for entry in survey], [("app", "octo/app", True)])
        self.assertTrue(survey[0]["sha"])
        self.assertEqual(self.service.finished, [("done", None)])
        self.assertTrue(calls(self.bin)[-1]["cwd"].endswith("/app"))

    def test_a_repo_no_longer_held_fails_and_says_so(self):
        self.go("octo/gone")
        self.assertEqual(self.service.finished[0][0], "failed")
        self.assertIn("octo/gone", self.service.finished[0][1])
