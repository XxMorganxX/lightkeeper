"""`python3 -m worker check --isolation --json --home DIR`: the isolation proof, asked for by a person
with `lightkeeper check --isolation`.

It works while the worker runs: two proofs wait for each other, and the worker finds the new report by
itself. The service is not needed: the settings are this machine's own, and what the host sent last. The answer is one JSON object on stdout, `{"isolation": {...}}`.
"""

from __future__ import annotations

import json
import signal
import sys
import threading
from pathlib import Path

from lightkeeper.common.paths import Home


def main(home: Home) -> int:
    from .__main__ import runner_with
    from .config import ConfigError, load_machine_config
    from .isolation_check import prove
    from .machine_tools import use_tools
    from .owner_settings import NotUsable, OwnerSettings, last_from_host, read_own
    from .run_settings import machine_places
    state_dir = home.worker_state
    try:
        config = OwnerSettings(read_own(home), last_from_host(home)).config(home)
        machine = load_machine_config(Path(state_dir))
        use_tools(config, Path(state_dir))
    except (ConfigError, NotUsable) as error:
        print("worker: %s" % error, file=sys.stderr)
        return 2
    if machine.codex_home is not None:
        config.values["codex"]["home"] = machine.codex_home  # closed to a run, so part of what is proved
    # Told to stop, it ends its session first: killed outright, it would leave the session running.
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    report = prove(config, machine_places(config, machine, state_dir), runner_with(config, notes=None, proof=None), stop)
    print(json.dumps({"isolation": report._asdict()}))
    return 0 if report.passed else 1
