"""Scout runs on the worker (SPEC, Scouts): which projects are picked, what a session can see,
and which of its tasks survive the check against the files. Real git repos, a fake `claude`."""
from __future__ import annotations

import copy
import json
import os
import time
from pathlib import Path
from unittest import mock

from tests.worker.fake_claude import calls, install_fake_claude, set_scenario
from tests.worker.fakes import FakePullRequestOpener, FakeService
from tests.worker.helpers import GIT, TEST_GIT_IDENTITY, FakeProof, TempDirTestCase, git, notes_server, test_config
from worker.claude_runner import HeadlessClaudeRunner
from worker.config import MachineConfig, git_environment, session_environment
from worker.git_workspace import Git
from worker.loop import Worker
from worker.outbox import Outbox
from worker.service_client import ServiceError, ServiceUnreachable
from worker.snapshot import SnapshotError, resolve_folder


def definition(**fields):
    body = {"name": "Codebase health", "machine": "buildbox", "path": None, "exclude": [],
            "system_prompt": "You keep codebases healthy.", "request": "What would keep this healthy?",
            "model": "sonnet", "every_hours": 24, "projects_max": 2, "active_days": 14, "tasks_max": 2,
            "enabled": True}
    body.update(fields)
    return body


def found(**fields):
    task = {"title": "Test the timer", "outcome": "It has tests.", "why": "It has none.",
            "done_when": ["A test covers it"], "size": "small", "repo": "",
            "evidence": [{"path": "app.py", "quote": "def timer():", "shows": "No test names it."}]}
    task.update(fields)
    return task


class FakeScoutService(FakeService):
    """The scouts' calls (SPEC, Scouts), in memory."""

    def __init__(self):
        super().__init__()
        self.run = None
        self.surveys, self.sessions, self.scout_transcripts, self.finished = [], [], [], []
        self.scout_claim_error = None
        self.heads, self.film_videos, self.films = [], [], []
        self.answers = []  # what put_scout_session says, in turn; else nothing accepted
        self.cancel_after_survey = False
        self.found, self.heads_for = [], []

    def claim_scout_run(self, heads=None, found=None):
        self._check("claim_scout_run")
        self.heads.append(heads)
        if found is not None:
            self.found.append(found)
        if self.scout_claim_error:
            raise self.scout_claim_error
        run, self.run = self.run, None
        return {"run": copy.deepcopy(run), "heads_for": self.heads_for}

    def renew_scout_run(self, run_id):
        self._check("renew_scout_run", run_id)
        if self.cancel_after_survey and self.surveys:
            raise ServiceError(409, "scout_run_over", "cancelled")
        return {"lease_until": time.time() + 60}

    def put_scout_survey(self, run_id, projects):
        self._check("put_scout_survey", run_id)
        self.surveys.append(projects)
        return {"stored": {}}

    def put_scout_session(self, run_id, number, body):
        self._check("put_scout_session", run_id, number)
        self.sessions.append(body)
        return self.answers.pop(0) if self.answers else {"accepted": [], "refused": []}

    def put_scout_transcript(self, run_id, number, data):
        self._check("put_scout_transcript", run_id, number)
        self.scout_transcripts.append((number, data))
        return {"stored": {}}

    def put_film_video(self, kind, subject_id, data):
        self._check("put_film_video", kind, subject_id)
        self.film_videos.append((subject_id, data))
        return {"stored": {}}

    def put_film(self, kind, subject_id, body):
        self._check("put_film", kind, subject_id)
        self.films.append((subject_id, body))
        return {"film": {}}

    def finish_scout_run(self, run_id, outcome, note):
        self._check("finish_scout_run", run_id)
        self.finished.append((outcome, note))
        return {"run": {}}


class ScoutTestCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.dev = self.root / "dev"
        self.dev.mkdir()
        self.bin = self.root / "bin"
        self.scenario = {"projects_dir": str(self.root / "projects"),
                         "structured_output": {"summary": "Looked.", "tasks": [found()]}}
        claude = install_fake_claude(self.bin, self.scenario)
        self.config = test_config(self.root)
        self.service = FakeScoutService()
        self.state = self.root / "lk-state" / "worker-buildbox"
        self.state.mkdir(parents=True)
        self.machine = MachineConfig("http://127.0.0.1:1", str(self.root / "lk-state" / "tokens" / "w.env"),
                                     str(self.root / "repos"), {},
                                     str(self.root / "worktrees"), folders=[str(self.dev)])
        self.git = Git(GIT, git_environment(), 60)
        runner = HeadlessClaudeRunner(str(claude), session_environment(self.config), self.config["work_tools"], 0.05, 1,
                                      notes=notes_server(self.config), proof=FakeProof(), cache_variables=self.config["cache_variables"],
                                      completion=self.config["completion_prompt"])
        self.worker = Worker(self.config, self.machine, "buildbox", str(self.state), self.service, runner,
                             FakePullRequestOpener(), self.git, Outbox(self.state / "outbox.jsonl"),
                             str(Path(__file__).resolve().parents[2]))

    def repo(self, name, commits=1, days_ago=(1,), slug=None, files=None, author=None, remote=True):
        path = self.dev / name
        path.mkdir(parents=True)
        git(["init", "-q", "-b", "main", str(path)])
        # This repo's own user is who counts as the owner here.
        git(["config", "user.name", "Test"], cwd=path)
        git(["config", "user.email", "test@example.com"], cwd=path)
        if remote:
            url = "https://github.com/%s.git" % (slug or "octo/" + path.name)
            git(["remote", "add", "origin", url], cwd=path)
            git(["config", "url.%s.insteadOf" % path, url], cwd=path)  # its own GitHub, so that nothing leaves
        for file, text in (files or {"app.py": "import time\n\ndef timer():\n    pass\n"}).items():
            (path / file).parent.mkdir(parents=True, exist_ok=True)
            (path / file).write_text(text)
        git(["add", "-A", "-f"], cwd=path)
        for ago in days_ago:
            for number in range(commits):
                stamp = "%d +0000" % (time.time() - ago * 86400 + number)
                environment = dict(os.environ, GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
                import subprocess
                subprocess.run([GIT] + TEST_GIT_IDENTITY + ["commit", "-q", "--allow-empty", "-m", "work"]
                               + (["--author", author] if author else []), cwd=str(path), env=environment, check=True)
        return path

    def run_agent(self, **fields):
        fields.setdefault("path", str(self.dev))
        self.service.run = {"id": "sr_0123456789ab", "agent_id": 1, "definition": definition(**fields),
                            "known": [], "repos": ["octo/held"]}
        self.worker.run_once()
        return self.service.sessions


class PickingTests(ScoutTestCase):
    def chosen(self):
        return [project["name"] for project in self.service.surveys[0] if project["chosen"]]

    def test_projects_rank_by_days_worked_and_not_by_commit_count(self):
        self.repo("noisy", commits=20, days_ago=(1,))
        self.repo("steady", commits=1, days_ago=(1, 2, 3))
        self.repo("slow", commits=1, days_ago=(5,))
        self.run_agent()
        self.assertEqual(self.chosen(), ["steady", "noisy"])
        self.assertEqual(len(self.service.surveys[0]), 3)
        self.assertEqual([session["project"] for session in self.service.sessions], ["steady", "noisy"])

    def test_what_cannot_or_should_not_be_picked_is_left_out_with_a_reason(self):
        self.repo("good")
        submodule = self.repo("no-job", remote=False)
        git(["update-index", "--add", "--cacheinfo", "160000,%s,lib" % ("a" * 40)], cwd=submodule)
        git(["commit", "-qm", "lib"], cwd=submodule)
        self.repo("vault", days_ago=(1, 2, 3))
        self.repo("old", days_ago=(60,))
        self.repo("someone-elses", days_ago=(1, 2, 3, 4), author="Other <other@example.com>")
        self.run_agent(exclude=["VAULT"], projects_max=5)
        self.assertEqual(self.chosen(), ["good"])
        reasons = {project["name"]: project["reason"] for project in self.service.surveys[0] if not project["chosen"]}
        self.assertIn("no job could run there", reasons["no-job"])
        self.assertNotIn("vault", reasons)
        self.assertTrue(reasons["old"] and reasons["someone-elses"])

    def test_a_repo_that_is_not_on_github_is_looked_at_like_any_other(self):
        path = self.repo("notes", remote=False)
        self.run_agent()
        survey, = self.service.surveys
        self.assertEqual([(entry["repo"], entry["chosen"], entry["sha"]) for entry in survey],
                         [("local.buildbox/notes", True, git(["rev-parse", "main"], cwd=path))])
        self.assertEqual(self.service.finished, [("done", None)])

    def test_an_extra_worktree_is_not_a_second_project(self):
        path = self.repo("one")
        git(["worktree", "add", "-q", "-b", "side", str(self.dev / "one-side")], cwd=path)
        self.run_agent(projects_max=5)
        self.assertEqual([project["name"] for project in self.service.surveys[0]], ["one"])

    def test_repos_one_folder_down_are_found_and_hidden_folders_are_not(self):
        self.repo("deep/nested")
        self.repo(".cache/thing")
        self.run_agent()
        self.assertEqual([project["name"] for project in self.service.surveys[0]], ["deep/nested"])

    def test_a_path_that_is_a_repo_is_the_one_project(self):
        self.repo("solo", days_ago=(90,))
        self.run_agent(path=str(self.dev / "solo"))
        self.assertEqual(self.chosen(), ["solo"])

    def test_nothing_active_is_a_finished_run_with_no_session(self):
        self.repo("old", days_ago=(60,))
        self.run_agent()
        self.assertEqual(self.service.sessions, [])
        self.assertEqual(self.service.finished[0][0], "done")


class SeeingTests(ScoutTestCase):
    def test_a_session_reads_a_copy_without_secrets_links_or_uncommitted_files(self):
        path = self.repo("app", files={"app.py": "def timer():\n", ".env": "KEY=1", ".env.example": "KEY=",
                                       "conf/server.pem": "x", "deep/ok.txt": "fine"})
        (path / "untracked.txt").write_text("not committed")
        (path / "app.py").write_text("changed but not committed")
        os.symlink("/etc/hosts", str(path / "link"))
        git(["add", "link"], cwd=path)
        git(["commit", "-q", "-m", "link"], cwd=path)
        seen = {}
        original = self.worker.runner.run_turn

        def look(request, stop):
            seen["cwd"] = request.cwd
            seen["files"] = sorted(str(file.relative_to(request.cwd)) for file in Path(request.cwd).rglob("*")
                                   if not file.is_dir())
            seen["app"] = (Path(request.cwd) / "app.py").read_text()
            return original(request, stop)

        self.worker.runner.run_turn = look
        self.run_agent()
        self.assertEqual(seen["files"], [".env.example", "app.py", "deep/ok.txt"])
        self.assertEqual(seen["app"], "def timer():\n")
        self.assertFalse(seen["cwd"].startswith(str(self.dev)))
        self.assertFalse(os.path.exists(seen["cwd"]), "the copy is removed after the session")

    def test_the_session_is_read_only_and_carries_the_agents_words(self):
        self.repo("app")
        set_scenario(self.bin, dict(self.scenario, tool_calls=[
            {"tool_name": "Read", "tool_input": {"file_path": str(self.dev / "app" / "app.py")}},
            {"tool_name": "Bash", "tool_input": {"command": "ls"}},
            {"tool_name": "Read", "tool_input": {"file_path": "app.py"}}]))
        self.run_agent()
        call = calls(self.bin)[0]
        argv = call["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Glob,Grep")
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")
        self.assertIn("You keep codebases healthy.", argv[argv.index("--append-system-prompt") + 1])
        self.assertIn("What would keep this healthy?", call["stdin"])
        codes = [entry["codes"] for entry in call["hook_exits"] if entry["event"] == "PreToolUse"]
        self.assertEqual(codes, [[2], [2], [0]], "the live folder and the shell are refused, the copy is not")

    def test_a_plain_folder_is_copied_too(self):
        notes = self.dev / "notes"
        notes.mkdir()
        (notes / "app.py").write_text("def timer():\n")
        (notes / "id_rsa").write_text("secret")
        self.run_agent(path=str(notes))
        project = self.service.surveys[0][0]
        self.assertEqual((project["name"], project["repo"], project["chosen"]), ("notes", None, True))
        self.assertEqual(len(self.service.sessions[0]["tasks"]), 1)

    def test_an_agent_with_no_path_still_runs_and_is_told_the_repos(self):
        set_scenario(self.bin, dict(self.scenario, structured_output={
            "summary": "s", "tasks": [found(repo="octo/held", evidence=[])]}))
        self.run_agent(path=None)
        self.assertIn("octo/held", calls(self.bin)[0]["stdin"])
        self.assertEqual(self.service.sessions[0]["tasks"][0]["repo"], "octo/held")

    def test_a_folder_outside_the_allowed_roots_is_refused(self):
        outside = self.root / "elsewhere"
        outside.mkdir()
        os.symlink(str(outside), str(self.dev / "sneaky"))
        for path in (outside, self.dev / "sneaky", self.dev / "missing"):
            with self.assertRaises(SnapshotError):
                resolve_folder(str(path), self.machine.folders, self.config)
        self.run_agent(path=str(self.dev / "sneaky"))
        self.assertEqual(self.service.finished[0][0], "failed")
        self.assertEqual(calls(self.bin), [])


    def test_a_root_denied_to_sessions_can_be_copied_from_and_still_not_read(self):
        # As at a start: every folder of the machine is a denied path too.
        self.worker.config = self.worker.scout_runs.config = test_config(self.root, denied_read_paths=[str(self.dev)])
        self.repo("app")
        self.run_agent()
        self.assertEqual(self.service.sessions[0]["outcome"], "done", self.service.sessions[0]["note"])
        settings = json.loads((self.state / "runs" / "sr_0123456789ab-1" / "settings.json").read_text())
        self.assertIn(str(self.dev), settings["sandbox"]["filesystem"]["denyRead"])
        # Allowing a wider folder does not open a denied one inside it.
        with self.assertRaises(SnapshotError):
            resolve_folder(str(self.dev), [str(self.root)], self.worker.config)


class AnswerTests(ScoutTestCase):
    def answer(self, *tasks, **fields):
        set_scenario(self.bin, dict(self.scenario, structured_output={"summary": "Looked.", "tasks": list(tasks)}))
        self.repo("app")
        return self.run_agent(**fields)[0]

    def test_quotes_are_found_and_given_their_line(self):
        session = self.answer(found())
        self.assertEqual(session["tasks"][0]["evidence"][0]["line"], 3)
        self.assertEqual((session["outcome"], session["cost_usd"]), ("done", 0.12))

    def test_a_task_whose_quotes_are_not_in_the_files_is_refused(self):
        bad = [{"path": "app.py", "quote": "def nothing_like_it():", "shows": "x"},
               {"path": "../../etc/hosts", "quote": "localhost", "shows": "x"}]
        session = self.answer(found(), found(title="Made up", evidence=bad))
        self.assertEqual([task["title"] for task in session["tasks"]], ["Test the timer"])
        self.assertEqual(session["refused"][0]["title"], "Made up")

    def test_only_as_many_tasks_as_allowed_are_kept(self):
        session = self.answer(found(), found(title="B"), found(title="C"))
        self.assertEqual(len(session["tasks"]), 2)
        self.assertEqual(len(session["refused"]), 1)

    def test_a_session_that_fails_is_recorded_and_the_next_project_still_runs(self):
        set_scenario(self.bin, dict(self.scenario, stop="failure", is_error=True, exit_code=1))
        self.repo("a")
        self.repo("b")
        sessions = self.run_agent()
        self.assertEqual([session["outcome"] for session in sessions], ["failed", "failed"])
        self.assertTrue(sessions[0]["note"])
        self.assertEqual(self.service.finished[0][0], "failed")

    def test_the_transcript_is_sent(self):
        self.answer(found())
        number, data = self.service.scout_transcripts[0]
        self.assertEqual(number, 1)
        self.assertIn(b"sessionId", data)


class LoopTests(ScoutTestCase):
    def test_a_service_that_does_not_know_scouts_is_left_alone(self):
        self.service.scout_claim_error = ServiceError(404, "not_found", "No such resource.")
        self.assertFalse(self.worker.run_once())
        self.assertFalse(self.worker.run_once())
        self.assertEqual(self.service.events, [])

    def test_cancelling_kills_the_session_and_removes_the_copy(self):
        self.repo("a")
        self.repo("b")
        self.service.cancel_after_survey = True
        set_scenario(self.bin, dict(self.scenario, sleep_seconds=30))
        started = time.time()
        self.run_agent()
        self.assertLess(time.time() - started, 15)
        self.assertEqual(self.service.sessions, [])
        self.assertEqual(self.service.finished, [])
        self.assertEqual(os.listdir(str(self.root / "worktrees")), [])

    def test_a_copy_left_by_a_crash_is_removed_at_the_next_start(self):
        left = self.root / "worktrees" / "scout-sr_000000000000-1"
        left.mkdir(parents=True)
        self.worker.run_once()
        self.assertFalse(left.exists())


class OrderTests(ScoutTestCase):
    """Jobs, then a pre-dispatch check, then a scout run, one at a time."""

    def asked_for_a_scout_run(self, *answers):
        given = list(answers)

        def claim(*_, **__):
            answer = given.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        self.service.claim = claim
        self.checked = []
        with mock.patch("worker.preflight.evaluate", lambda _, offer: self.checked.append(offer)), \
                mock.patch.object(self.worker.scout_runs, "run_one", return_value=True) as run_one:
            self.worked = self.worker.run_once()
        return run_one.called

    def test_a_machine_given_nothing_asks_for_a_scout_run(self):
        self.assertTrue(self.asked_for_a_scout_run({"job": None}))
        self.assertTrue(self.worked)

    def test_a_check_comes_before_a_scout_run(self):
        offer = {"token": "t", "job": {"id": "jb_0123456789ab", "repo": "octo/demo"}}
        self.assertFalse(self.asked_for_a_scout_run({"job": None, "preflight": offer}, {"job": None}))
        self.assertEqual((self.checked, self.worked), ([offer], False))

    def test_a_claim_that_failed_is_not_a_machine_with_nothing_to_do(self):
        self.assertFalse(self.asked_for_a_scout_run(ServiceUnreachable("down")))
