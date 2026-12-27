"""Runs the worker's own isolation proof on the code that is installed here."""

from __future__ import annotations

import os
import subprocess
from typing import Any, Dict, Mapping

from lightkeeper.common import private_files
from lightkeeper.common.paths import Home
from lightkeeper.control import worker_tool
from lightkeeper.control.remote import shared
from lightkeeper.control.remote.install_code import holds_exactly

OUTPUT_MAX = 20000
STOP_SECONDS = 15


def main(arguments: Mapping[str, Any], payload: Any) -> Dict[str, Any]:
    home = shared.home_for(arguments)
    if not holds_exactly(home, arguments["code"]) or not os.path.isfile(home.machine_file):
        raise shared.Refused("not_set_up")
    return prove(home, home.code_version(arguments["code"]), arguments["path"], arguments["proof_timeout_seconds"])


def prove(home: Home, code_folder: str, path: Any, seconds: float) -> Dict[str, Any]:
    python = private_files.read_json(home.machine_file)["tools"]["python"]
    try:
        proof = subprocess.Popen(worker_tool.proof_command(python, home), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 env=shared.part_environment(home, code_folder, path), cwd=home.root)
    except OSError as error:
        raise shared.Refused("proof_did_not_run", reason=str(error))
    try:
        said, complained = proof.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        # Asked to stop first: killed outright, it would leave its agent running.
        proof.terminate()
        try:
            proof.communicate(timeout=STOP_SECONDS)
        except subprocess.TimeoutExpired:
            proof.kill()
            proof.communicate()
        raise shared.Refused("proof_took_too_long")
    return {"exit": proof.returncode, "stdout": said.decode("utf-8", "replace")[:OUTPUT_MAX],
            "stderr": complained.decode("utf-8", "replace")[-OUTPUT_MAX:]}
