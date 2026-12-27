"""Runs one of the programs in `remote/` on another machine: all of it goes in on ssh's stdin, one dict comes back.

Arguments are data on that stdin. None of them is ever part of a command line, there or here, so none
can be read as an option or by a shell.
"""

from __future__ import annotations

import json
import os
import secrets
import shlex
from typing import Any, Dict, List, Mapping, Optional

from lightkeeper.common.version import ROOT
from lightkeeper.control.ssh import Ssh
from lightkeeper.control.words import ControlError, refusal_text, words

NO_PYTHON = 41
# In the order they import each other.
MODULES = ("lightkeeper", "lightkeeper.common", "lightkeeper.common.private_files", "lightkeeper.common.key_file",
           "lightkeeper.common.paths", "lightkeeper.common.address", "lightkeeper.common.unix_http", "lightkeeper.common.version",
           "lightkeeper.common.closed_folders",
           "lightkeeper.control", "lightkeeper.control.remote", "lightkeeper.control.remote.shared",
           "lightkeeper.control.service_tool", "lightkeeper.control.worker_tool", "lightkeeper.control.keys",
           "lightkeeper.control.remote.install_code", "lightkeeper.control.remote.mint_keys")
PROGRAMS = "lightkeeper.control.remote."


def _read_sources() -> Dict[str, str]:
    """Everything that is ever sent, by its path. Read once, when this process starts: a `git pull` under a running
    `up` must not mix the programs of one version with the arguments of another."""
    paths = {_path_of(name) for name in MODULES}
    remote = os.path.join(ROOT, "lightkeeper", "control", "remote")
    paths.update("lightkeeper/control/remote/" + name for name in os.listdir(remote) if name.endswith((".py", ".sh")))
    sources = {}
    for path in paths:
        with open(os.path.join(ROOT, *path.split("/")), encoding="utf-8") as handle:
            sources[path] = handle.read()
    return sources


def _path_of(module: str) -> str:
    path = module.replace(".", "/")
    return path + ("/__init__.py" if os.path.isdir(os.path.join(ROOT, path)) else ".py")


SOURCES = _read_sources()


class MachineTrouble(ControlError):
    """Another machine could not be used, in words that say what to do."""


def call(ssh: Ssh, host: str, program: str, arguments: Mapping[str, Any], timeout: float,
         payload: bytes = b"") -> Dict[str, Any]:
    marker = "lightkeeper-answer-" + secrets.token_hex(8)
    done = ssh.run(host, bootstrap(), request(program, arguments, marker) + payload, timeout)
    if done.code == NO_PYTHON:
        raise MachineTrouble(words("there_no_python"))
    answer = read_answer(done.stdout, marker)
    if answer is None:
        said = done.stderr.strip().splitlines()[-1:] or [words("ssh_said_nothing")]
        raise MachineTrouble(words("there_no_answer", program=program, code=done.code, said=said[0]))
    if "refused" in answer:
        raise MachineTrouble(refusal_text(answer["refused"], answer.get("values") or {}))
    if "answer" not in answer:
        raise MachineTrouble(words("there_program_failed", program=program, reason=answer.get("crashed")))
    return answer["answer"]


def bootstrap() -> str:
    """The constant command that finds Python there."""
    lines = SOURCES["lightkeeper/control/remote/find_python.sh"].splitlines()
    script = " ".join(line.strip() for line in lines if line.strip() and not line.startswith("#"))
    return "/bin/sh -c " + shlex.quote(script)


def request(program: str, arguments: Mapping[str, Any], marker: str) -> bytes:
    loader = SOURCES["lightkeeper/control/remote/loader.py"].encode("utf-8")
    name = PROGRAMS + program
    names = MODULES if name in MODULES else MODULES + (name,)
    sent = json.dumps({"marker": marker, "program": name, "arguments": arguments,
                       "modules": [_module(module) for module in names]}).encode("utf-8")
    return b"%d\n" % len(loader) + loader + sent + b"\n"


def read_answer(stdout: bytes, marker: str) -> Optional[Dict[str, Any]]:
    """What is between the marker lines. Login scripts may have printed around it."""
    lines = stdout.decode("utf-8", "replace").splitlines()
    if lines.count(marker) != 2:
        return None
    first = lines.index(marker)
    try:
        answer = json.loads("".join(lines[first + 1:lines.index(marker, first + 1)]))
    except ValueError:
        return None
    return answer if isinstance(answer, dict) else None


def _module(name: str) -> List[Any]:
    package = name.replace(".", "/") + "/__init__.py"
    is_package = package in SOURCES
    return [name, SOURCES[package if is_package else name.replace(".", "/") + ".py"], is_package]
