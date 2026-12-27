"""How the worker is started, told to finish and asked for its isolation proof: the one place in the
command that knows, on the host, on a joined machine and on one the host added.

    python -m worker run --home DIR                       reads DIR/state/worker/machine.json and the settings
    python -m worker check --isolation --json --home DIR  one small real session
    SIGUSR1: take nothing new, end once what runs is done        SIGTERM: end the agents, and stop

When the host's settings change it does the first by itself and begins anew, as the same process.
"""

from __future__ import annotations

import json
import signal
from typing import Any, Dict, List, Mapping, Optional, Tuple

from lightkeeper.common.paths import Home

FINISH = signal.SIGUSR1
PROOF_LINES_SHOWN = 20


def run_command(python: str, home: Home) -> List[str]:
    return [python, "-m", "worker", "run", "--home", home.root]


def proof_command(python: str, home: Home) -> List[str]:
    return [python, "-m", "worker", "check", "--isolation", "--json", "--home", home.root]


def machine_file(name: str, home: Home, service_socket: str, machine: Mapping[str, Any],
                 facts: Mapping[str, Any], settings_folder: Optional[str] = None) -> Dict[str, Any]:
    """`machine.json`: all the worker must know about its machine, every path whole. An agent's environment
    must not decide what runs. `machine` is that machine's part of the settings, `facts` what `look` saw.
    `settings_folder` is where your settings are, when they are on that machine: agents are kept out of it."""
    tools = facts["tools"]
    return {
        "machine": name, "service": "unix:" + service_socket, "key_file": home.key_file("worker"),
        "folders": [folder["path"] for folder in facts["folders"]], "skip": list(machine["skip"]),
        "settings_folder": settings_folder, "repos_dir": home.repos, "worktrees_dir": home.worktrees,
        "sessions_at_once": machine["sessions_at_once"], "setup_commands": dict(machine["setup_commands"]),
        "git_identity": machine["git_identity"], "notes_root": machine["notes_folder"],
        "tools": {"python": facts["python"], "git": tools["git"], "claude": tools["claude"],
                  # A gh that is signed out is no gh: a pull request would fail after its branch was pushed.
                  "gh": tools["gh"] if facts["gh_signed_in"] else None,
                  "codex": tools["codex"], "ffmpeg": tools["ffmpeg"], "node": tools["node"]},
        "path": list(facts["path"])}


def read_proof(answer: Mapping[str, Any]) -> Tuple[bool, List[str]]:
    """Whether the proof held, and what did not. Only a report that says so is a pass: the exit code is
    also about other things, such as the service not running."""
    try:
        report = json.loads(answer["stdout"])["isolation"]
        passed = report["passed"] is True
        details = [report["reason"]] if report.get("reason") else []
        details += ["%s: %s" % (probe["name"], probe["detail"]) for probe in report["probes"] if not probe["held"]]
        return passed, details
    except (ValueError, KeyError, TypeError):
        return False, (answer["stdout"] + answer["stderr"]).strip().splitlines()[-PROOF_LINES_SHOWN:]
