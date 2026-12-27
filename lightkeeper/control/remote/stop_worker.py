"""Stops the worker here. It kills the agents it is running on its way out."""

from __future__ import annotations

import os
import signal
import time
from typing import Any, Dict, Mapping

from lightkeeper.common.paths import Home
from lightkeeper.control.remote import shared


def main(arguments: Mapping[str, Any], payload: Any) -> Dict[str, Any]:
    home = Home(arguments["lightkeeper_dir"])
    if shared.taken(home, arguments["owner"]):
        return {"worker": "not_ours"}
    if not os.path.isdir(home.worker_state):
        return {"worker": "not_running"}
    with shared.one_at_a_time(home):
        record = shared.worker_record(home)
        if not shared.is_running(record):
            return {"worker": "not_running"}
        os.kill(record["pid"], signal.SIGTERM)
        ends = time.monotonic() + arguments["stop_wait_seconds"]
        while time.monotonic() < ends:
            if not shared.is_running(record):
                return {"worker": "stopped"}
            time.sleep(0.1)
    # Not killed harder: that would leave its agents running with nobody to end them.
    return {"worker": "still_stopping"}
