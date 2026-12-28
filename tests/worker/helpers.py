"""Shared fixtures for the worker tests: temp dirs, real git repos, the shipped config with
every path moved into the temp dir."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.worker import fake_claude
from worker import config as worker_config
from worker import platforms
from worker.claude_runner import IsolationProof
from worker.git_workspace import Git
from worker.held_repos import HeldRepos
from worker.notes_server import NotesServer
from worker.run_folder import RunFolder
from worker.run_settings import Places, write_run_files

GIT = "/usr/bin/git"
NOTES_ENTRY = {"type": "http", "url": "http://127.0.0.1:9/mcp"}
# A notes server as a person would set one. None is shipped.
NOTES = {"server": "notes", "tools": ["search", "read"], "hide_tools": ["write", "delete"], "guidance": "Search for the project's name first."}
# Identity for commits the tests make themselves (not the worker's leftover commits).
TEST_GIT_IDENTITY = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]


def git(args, cwd=None, check=True) -> str:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    completed = subprocess.run(
        [GIT] + TEST_GIT_IDENTITY + list(args),
        cwd=cwd, capture_output=True, text=True, env=environment,
    )
    if check and completed.returncode != 0:
        raise AssertionError("git %s failed: %s" % (args, completed.stderr))
    return completed.stdout.strip()


def make_origin_and_clone(root: Path, slug: str = "octo/demo"):
    """A bare repo standing in for GitHub, and a clone whose origin URL reads as the GitHub
    URL for `slug` but resolves (insteadOf) to the bare repo, so fetch and push stay local."""
    origin = root / "origin.git"
    git(["init", "--bare", "-b", "main", str(origin)])
    seed = root / "seed"
    git(["init", "-b", "main", str(seed)])
    (seed / "README.md").write_text("demo\n")
    git(["add", "README.md"], cwd=seed)
    git(["commit", "-m", "initial"], cwd=seed)
    git(["remote", "add", "origin", str(origin)], cwd=seed)
    git(["push", "origin", "main"], cwd=seed)
    clone = root / "clones" / slug.replace("/", "__")
    git(["clone", str(origin), str(clone)])
    github_url = "https://github.com/%s.git" % slug
    git(["remote", "set-url", "origin", github_url], cwd=clone)
    git(["config", "url.%s.insteadOf" % origin, github_url], cwd=clone)
    return origin, clone, seed


def held_repos(root: Path, *folders, machine_name="buildbox", **machine) -> HeldRepos:
    """The repos in these code folders, for a test that needs no worker."""
    state = root / "state"
    state.mkdir(exist_ok=True)
    configured = worker_config.MachineConfig("http://127.0.0.1:1", str(root / "keys" / "worker.env"), str(root / "repos"), {},
                                             str(root / "worktrees"), folders=[str(folder) for folder in folders], **machine)
    return HeldRepos(worker_config.load_worker_config(), configured, machine_name, str(state),
                     Git(GIT, worker_config.git_environment(), timeout_seconds=60))


def push_from_seed(seed: Path, filename: str, text: str, branch: str = "main") -> str:
    (seed / filename).write_text(text)
    git(["add", filename], cwd=seed)
    git(["commit", "-m", "seed " + filename], cwd=seed)
    git(["push", "origin", "HEAD:refs/heads/" + branch], cwd=seed)
    return git(["rev-parse", "HEAD"], cwd=seed)


def test_config(root: Path, **overrides) -> worker_config.WorkerConfig:
    values = dict(worker_config.load_worker_config().values)
    values.update(
        claude_projects_dir=str(root / "projects"),
        own_folders=[str(root / "lk-state")],
        hook_python=sys.executable,
        git_bin=GIT,
        poll_seconds=0,
        lease_renew_seconds=0.2,
        kill_grace_seconds=1,
        folders=[],
        process_poll_seconds=0.05,
        turn_timeout_seconds=30,
        start_gap_seconds=0,
        # Not what this computer happens to be doing.
        room=dict(values["room"], memory_free_percent_min=0, disk_free_gb_min=0, load_per_core_max=1e9),
        notes=NOTES,
        notes_server_words=dict(values["notes_server_words"], claude_config=str(root / "claude.json")),
    )
    # Claude Code's own user config, where the person added the notes server.
    (root / "claude.json").write_text(json.dumps({"mcpServers": {"notes": NOTES_ENTRY, "other": NOTES_ENTRY}}))
    values.update(overrides)
    return worker_config.WorkerConfig(values)


def form_asked(argv, config) -> dict:
    """The answer form a session was given, without what every form gets for its learnings (SPEC, Learnings)."""
    form = json.loads(argv[argv.index("--json-schema") + 1])
    assert form["properties"].pop("learnings") == config["learnings"]["schema"]
    form["required"].remove("learnings")
    return form


def notes_server(config) -> NotesServer:
    return NotesServer(config["notes"], config["notes_server_words"])


class FakeProof(IsolationProof):
    """A machine that has proved itself, until `reason` says otherwise. The real one is `IsolationGate`."""

    def __init__(self, reason=None):
        super().__init__()
        self.reason = reason
        self.asked = self.proofs = self.rechecks = 0

    def ready(self, stop=None):
        self.proofs += 1
        return self.reason is None

    def recheck(self):
        self.rechecks += 1

    def problem(self):
        self.asked += 1
        return self.reason


def places(root: Path, **changes) -> Places:
    """Where a worker under `root` keeps its things."""
    return Places(str(root / "state"), str(root / "keys"), str(root / "worktrees"), ())._replace(**changes)


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        # Asked for first, so done last: after tearDown, and after every process a test started has stopped.
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(os.path.realpath(self._tmp.name))


class MachineTestCase(unittest.TestCase):
    """One machine in a fresh folder with a short path, for what a session may reach on it: $HOME points into
    it, for this process too, and its state, work and code folders are all inside."""

    def setUp(self):
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix="lk-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.root), ignore_errors=True)
        self.user_home = self.folder("user")
        environment = mock.patch.dict(os.environ, {"HOME": self.user_home})
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("XDG_CONFIG_HOME", None)
        # Not the inboxes of the Claude sessions of whoever runs the tests.
        self.inboxes = self.folder("cc-socks")
        inboxes = mock.patch.object(platforms, "claude_inbox_folders", return_value=[self.inboxes])
        inboxes.start()
        self.addCleanup(inboxes.stop)
        self.bin = self.root / "bin"
        self.claude = fake_claude.install_fake_claude(self.bin, {"projects_dir": self.folder("projects")})
        self.places = Places(self.folder("user", "lk", "state"), self.folder("user", "lk", "keys"),
                             self.folder("user", "lk", "work"), (self.folder("user", "code"),))
        self.config = self.config_with()

    def config_with(self, **changes) -> worker_config.WorkerConfig:
        return test_config(self.root, **dict({"claude_bin": str(self.claude)}, **changes))

    def folder(self, *parts) -> str:
        path = self.root.joinpath(*parts)
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    def write(self, path, text="x\n") -> str:
        whole = self.root / path
        whole.parent.mkdir(parents=True, exist_ok=True)
        whole.write_text(text, encoding="utf-8")
        return str(whole)

    def scenario(self, **values) -> None:
        fake_claude.set_scenario(self.bin, dict({"projects_dir": str(self.root / "projects")}, **values))

    def skip_the_sweep(self) -> None:
        """Listing every open file takes most of a second. For tests that are not about what is left."""
        patch = mock.patch.object(platforms, "processes_inside", return_value=[])
        patch.start()
        self.addCleanup(patch.stop)

    def make_run(self, worktree, **changes) -> RunFolder:
        """A run folder as the hook finds it, with the rules in force."""
        folder = RunFolder(Path(self.places.state_dir) / "runs" / "jb_0123456789ab-1")
        folder.create()
        folder.write_meta(dict({"job_id": "jb_0123456789ab", "attempt": 1, "round": 0, "kind": "code",
                                "worktree": str(worktree), "read_roots": [],
                                "outbox_path": os.path.join(self.places.state_dir, "outbox.jsonl")}, **changes))
        write_run_files(folder, self.config, {})
        return folder


def process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_until_gone(pid: int, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while process_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    return not process_alive(pid)
