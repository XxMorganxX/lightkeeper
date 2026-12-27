"""Sees to it that one worker runs here, on the right code and the right settings.

Over ssh it is sent on stdin like the others. It can also be run by hand from the code folder, by the
small script it leaves behind (`start-worker`): on a Mac, only a process started in the Mac's own login
session can reach the keychain Claude Code keeps its login in.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, List, Mapping, Optional

from lightkeeper.common import private_files
from lightkeeper.common.paths import Home
from lightkeeper.common.unix_http import ServiceError, ServiceUnreachable
from lightkeeper.control import keys, service_tool, worker_tool
from lightkeeper.control.remote import shared
from lightkeeper.control.remote.install_code import drop_old, holds_exactly


def main(arguments: Mapping[str, Any], payload: Any) -> Dict[str, Any]:
    home = shared.home_for(arguments)
    shared.make_layout(home)
    link = _link(home, arguments)
    if link != "ok":
        return {"link": link}
    if not holds_exactly(home, arguments["code"]):
        raise shared.Refused("code_missing")
    if not arguments["may_start"]:
        _leave_script(home, arguments)
    with shared.one_at_a_time(home):
        return dict(_ensure(home, arguments), link=link)


def _link(home: Home, arguments: Mapping[str, Any]) -> str:
    """`ok`, `down`, `ended` when somebody revoked the key here, or `refused` when the service never knew
    it, as after its data was deleted. sshd may need a moment to open the socket, so it is asked for a while."""
    service = service_tool.connection(home.forwarded_socket, keys.read(home, "worker"),
                                      arguments["socket_timeout_seconds"])
    ends = time.monotonic() + arguments["link_wait_seconds"]
    while True:
        try:
            who = service.json("GET", "/v1/whoami")
            return "ok" if who.get("machine") == arguments["machine"]["machine"] else "refused"
        except ServiceError as error:
            if error.status == 401:
                return "ended" if error.code in service_tool.ENDED_CODES else "refused"
        except ServiceUnreachable:
            pass
        if time.monotonic() >= ends:
            return "down"
        time.sleep(0.2)


def _ensure(home: Home, arguments: Mapping[str, Any]) -> Dict[str, Any]:
    record = shared.worker_record(home)
    wanted = _fingerprint(home, arguments)
    if shared.is_running(record):
        if record.get("fingerprint") == wanted:
            _bound_log(_log_file(home), arguments["log_bytes_max"])
            drop_old(home, arguments["code"], arguments["unfinished_code_seconds"])
            return {"worker": "running"}
        if arguments["may_start"]:
            # It ends by itself after what it is doing. The next look starts the new one.
            os.kill(record["pid"], worker_tool.FINISH)
        return {"worker": "finishing" if arguments["may_start"] else "old"}
    if not arguments["may_start"]:
        return {"worker": "not_running"}
    return _start(home, arguments, wanted)


def _fingerprint(home: Home, arguments: Mapping[str, Any]) -> str:
    """Of the code, the settings and the key: a worker reads them once, when it starts."""
    text = json.dumps([arguments["code"], arguments["machine"], arguments["path"], keys.read(home, "worker")],
                      sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _start(home: Home, arguments: Mapping[str, Any], fingerprint: str) -> Dict[str, Any]:
    private_files.write_private_json(home.machine_file, arguments["machine"])
    log_file = _log_file(home)
    _bound_log(log_file, arguments["log_bytes_max"])
    environment = shared.part_environment(home, home.code_version(arguments["code"]), arguments["path"])
    log = os.open(log_file, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        # A session of its own, and none of ssh's streams, so it outlives the connection.
        worker = subprocess.Popen(worker_tool.run_command(arguments["machine"]["tools"]["python"], home),
                                  stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=environment,
                                  cwd=home.root, start_new_session=True)
    finally:
        os.close(log)
    private_files.write_private_json(home.worker_process_file, {
        "pid": worker.pid, "started": shared.start_mark(worker.pid), "fingerprint": fingerprint})
    try:
        worker.wait(arguments["start_watch_seconds"])
    except subprocess.TimeoutExpired:
        return {"worker": "started"}
    return {"worker": "died", "log": _last_line(log_file)}


def _log_file(home: Home) -> str:
    return os.path.join(home.logs, "worker.log")


def _bound_log(path: str, most: int) -> None:
    """The worker holds the file open to append, so emptying it in place is safe; moving it is not."""
    if os.path.exists(path) and os.path.getsize(path) > most:
        shutil.copyfile(path, path + ".1")
        os.truncate(path, 0)


def _last_line(path: str) -> str:
    with open(path, "rb") as handle:
        handle.seek(max(0, os.path.getsize(path) - 4000))
        lines = [line for line in handle.read().decode("utf-8", "replace").splitlines() if line.strip()]
    return lines[-1][:500] if lines else ""


# ---------------------------------------------------------------- started by hand


def script_file(home: Home) -> str:
    return os.path.join(home.root, "start-worker")


def _arguments_file(home: Home) -> str:
    return os.path.join(home.worker_state, "start-worker.json")


def _leave_script(home: Home, arguments: Mapping[str, Any]) -> None:
    private_files.write_private_json(_arguments_file(home), dict(arguments, may_start=True))
    parent = home.code_version(arguments["code"])
    command = ["/usr/bin/env", "PYTHONPATH=" + parent, "PYTHONDONTWRITEBYTECODE=1",
               arguments["machine"]["tools"]["python"], "-m", "lightkeeper.control.remote.start_worker",
               _arguments_file(home)]
    text = "#!/bin/sh\ncd %s && exec %s\n" % (shlex.quote(home.root), " ".join(shlex.quote(word) for word in command))
    private_files.write_private(script_file(home), text)
    os.chmod(script_file(home), 0o700)


def by_hand(argv: List[str]) -> int:
    os.umask(0o077)
    arguments = private_files.read_json(argv[0])
    said: Optional[str] = None
    while True:
        try:
            answer = main(arguments, None)
        except shared.Refused as refusal:
            print("start-worker: %s" % arguments["words"].get(refusal.code, refusal.code), file=sys.stderr)
            return 1
        state = answer.get("worker") or "link_" + answer["link"]
        if state != said:
            print("start-worker: %s %s" % (arguments["words"].get(state, state), answer.get("log", "")))
        said = state
        if state != "finishing":
            return 0 if state in ("running", "started") else 1
        time.sleep(arguments["finishing_look_seconds"])


if __name__ == "__main__":
    sys.exit(by_hand(sys.argv[1:]))
