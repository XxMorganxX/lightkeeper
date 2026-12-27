"""`python3 -m worker run --home DIR [--once]` and `python3 -m worker hook --run-dir DIR`.

`run` reads `worker/config.json`, `machine.json` and the key file it names, asks the service which
machine the key belongs to (the machine always comes from the key) and which settings the owner made
there (`owner_settings.py`), and runs the claim loop. `--home` is Lightkeeper's own folder: every other
place is found in it. `--once` does one iteration and exits.

`hook` is what Claude Code calls. The generated settings run it through
`worker/hook_entry.py` in isolated mode instead (see run_settings.py); this form is for
running it by hand from a trusted directory.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time
from pathlib import Path
from typing import List, Optional, Sequence

from lightkeeper.common.paths import Home

REPO_ROOT = str(Path(__file__).resolve().parent.parent)
WAIT_FOR_SERVICE_SECONDS = 3


def runner_with(config, **asks):
    from .claude_runner import HeadlessClaudeRunner
    from .config import session_environment
    asks.setdefault("completion", config["completion_prompt"])
    return HeadlessClaudeRunner(config.path("claude_bin"), session_environment(config), config["work_tools"],
                                config["process_poll_seconds"], config["kill_grace_seconds"],
                                cache_variables=config["cache_variables"], sweep_rounds=config["sweep_rounds"], **asks)


def build_worker(home: Home):
    from .about import MachineReporter
    from .claude_logins import ClaudeLogins
    from .codex import Codex
    from .config import (ConfigError, child_environment, git_environment, load_machine_config,
                         load_worker_config, read_key)
    from .git_workspace import Git, GitError
    from .isolation_check import IsolationGate
    from .loop import Worker
    from .machine_tools import use_tools
    from .notes_server import NotesServer
    from .owner_settings import NotUsable, OwnerSettings, ask_host, read_own, remember
    from .outbox import Outbox
    from .pull_requests import GhPullRequestOpener
    from .run_settings import machine_places
    from .service_client import HttpServiceClient
    from .stamp import checkout_state

    state_dir = home.worker_state
    shipped = load_worker_config()
    machine = load_machine_config(Path(state_dir))
    client = HttpServiceClient(machine.service, read_key(machine.key_file), shipped["http_timeout_seconds"],
                               reread=lambda: read_key(machine.key_file))
    identity = client.whoami()
    if identity.get("role") != "worker" or not identity.get("machine"):
        raise ConfigError("the key in %s is not a worker's key" % machine.key_file)
    try:
        settings = OwnerSettings(read_own(home), ask_host(client))
        config = settings.config(home)
    except NotUsable as error:
        # The machine says so with every heartbeat, and the service gives it nothing.
        reason = shipped["settings_refused"][error.reason]
        client.why_blocked = lambda: reason
        client.heartbeat([])
        raise
    client.settings_digest = settings.host.digest
    use_tools(config, Path(state_dir))
    if machine.codex_home is not None:
        config.values["codex"]["home"] = machine.codex_home  # also what runs may not read
    tools_environment = git_environment()

    # The proof is one session of its own, which cannot be asked for a proof and needs no notes.
    proof = IsolationGate(config, machine_places(config, machine, state_dir), runner_with(config, notes=None, proof=None, completion=""))
    runner = runner_with(config, notes=NotesServer(config["notes"], config["notes_server_words"]), proof=proof)
    git = Git(config.path("git_bin"), tools_environment, config["git_timeout_seconds"])
    git.retry_waits = config["network_retry_seconds"]
    try:
        git.require_version(config["git_version_min"])
    except GitError as error:
        raise ConfigError(str(error))
    logins = ClaudeLogins(config.path("claude_bin"), child_environment(config), cwd=state_dir,
                          settings=config["claude_logins"])
    # Films are all Codex is for (SPEC, Films). With them off nothing asks it, or says whether it is there.
    codex = Codex(config.path("codex_bin"), child_environment(config), cwd=state_dir,
                  settings=config["codex"]) if config["films_on"] else None
    reporter = MachineReporter(client, logins, checkout_state(git, REPO_ROOT), config["about_refresh_seconds"],
                               config["about_retry_seconds"], codex=codex)
    worker = Worker(
        config=config, machine=machine, machine_name=identity["machine"], state_dir=state_dir,
        client=client, runner=runner,
        pr_opener=GhPullRequestOpener(config.path("gh_bin"), tools_environment, cwd=state_dir,
                                      timeout_seconds=config["gh_timeout_seconds"]),
        git=git,
        outbox=Outbox(os.path.join(state_dir, "outbox.jsonl")), repo_root=REPO_ROOT, reporter=reporter,
        codex=codex,
    )
    remember(home, settings, worker.record)
    return worker


def _build_when_it_can(home: Home, once: bool):
    """The service may start after the worker, or be on a machine that is off just now. And settings that
    cannot be used are looked at again: somebody is putting them right."""
    from .owner_settings import NotUsable
    from .service_client import ServiceUnreachable
    said = None
    while True:
        try:
            return build_worker(home)
        except (ServiceUnreachable, NotUsable) as error:
            if once:
                raise
            text = "waiting for the service: %s" % error if isinstance(error, ServiceUnreachable) \
                else "no agent runs until the settings are right: %s" % error
            if text != said:
                print("worker: " + text, file=sys.stderr)
            said = text
            time.sleep(WAIT_FOR_SERVICE_SECONDS)


def _start_again(argv: Sequence[str]) -> None:
    """This process, from the beginning, with its log and its place in the login session. On a Mac that is
    reached over ssh, one started anew could not open the keychain that holds Claude Code's sign-in."""
    print("worker: starting again with the settings as they are now", file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    os.execv(sys.executable, [sys.executable, "-m", "worker"] + list(argv))


def _stop_on_sigterm(signal_number, frame):
    # Raised in the main thread wherever it is, so a running turn's process group is killed
    # on the way out. The job stays `running`; the next start reports it failed.
    raise SystemExit(128 + signal_number)


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["hook"]:
        from .hook import main as hook_main
        return hook_main(argv[1:])
    parser = argparse.ArgumentParser(prog="python3 -m worker")
    commands = parser.add_subparsers(dest="command")
    run = commands.add_parser("run", help="run the claim loop")
    run.add_argument("--home", required=True, help="Lightkeeper's own folder; everything of the worker's is found in it")
    run.add_argument("--once", action="store_true", help="one loop iteration, then exit")
    check = commands.add_parser("check", help="prove that this machine holds an agent in, with one small real session")
    check.add_argument("--isolation", action="store_true", required=True)
    check.add_argument("--json", action="store_true", required=True, help="the only form of the answer")
    check.add_argument("--home", required=True)
    commands.add_parser("hook", help="called by Claude Code (reads the hook payload on stdin)")
    arguments = parser.parse_args(argv)
    if arguments.command == "check":
        from .check_command import main as check_main
        return check_main(Home(arguments.home))
    if arguments.command != "run":
        parser.print_help()
        return 2
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(message)s")
    from .config import ConfigError
    from .owner_settings import NotUsable
    from .service_client import ServiceError, ServiceUnreachable
    home = Home(arguments.home)
    os.makedirs(home.worker_state, mode=0o700, exist_ok=True)
    from lightkeeper.common.unix_server import CannotListen, hold_lock
    try:
        # Two workers in one folder would run one job twice, and each clear the other's work away.
        hold_lock(home.worker_lock)
    except CannotListen as error:
        print("worker: %s" % error, file=sys.stderr)
        return 4
    try:
        worker = _build_when_it_can(home, arguments.once)
    except (ConfigError, NotUsable) as error:
        print("worker: %s" % error, file=sys.stderr)
        return 2
    except (ServiceError, ServiceUnreachable) as error:
        print("worker: cannot reach the service to learn this machine's name: %s" % error, file=sys.stderr)
        return 3
    signal.signal(signal.SIGTERM, _stop_on_sigterm)
    # "Check again": the person put right what the isolation check found.
    signal.signal(signal.SIGHUP, lambda *_: worker.proof.recheck())
    if arguments.once:
        worker.reporter.report()
        worker.run_once()
    else:
        # SIGUSR1: another version waits to take over (lightkeeper/control/worker_tool.py).
        signal.signal(signal.SIGUSR1, lambda *_: worker.finish())
        worker.run_forever()
        if worker.starts_again:
            _start_again(argv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
