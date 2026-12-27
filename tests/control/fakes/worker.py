"""Stands in for the worker: notes how it was started and how it was told to stop, in `worker.jsonl`.

It ends at once if `worker-fails` is there, and after SIGUSR1 it goes on for as long as `worker-busy` is.
Told to stop, it takes the seconds that `worker-stops-slowly` holds, as one does that has agents to end.
"""

import json
import os
import signal
import sys
import time

from lightkeeper.common.paths import Home

HOME = Home.find()


def note(what, **more):
    with open(os.path.join(HOME.root, "worker.jsonl"), "a") as handle:
        handle.write(json.dumps(dict(more, what=what, pid=os.getpid())) + "\n")


def there(name):
    return os.path.exists(os.path.join(HOME.root, name))


def finish(*_):
    note("asked to finish")
    while there("worker-busy"):
        time.sleep(0.02)
    sys.exit(0)


def stop(*_):
    note("told to stop")
    if there("worker-stops-slowly"):
        with open(os.path.join(HOME.root, "worker-stops-slowly")) as seconds:
            time.sleep(float(seconds.read()))
        note("ended its agents")
    sys.exit(0)


assert sys.argv[-2:] == ["--home", HOME.root], sys.argv
if sys.argv[1] == "check":
    held = not there("proof-fails")
    print(json.dumps({"arguments": sys.argv[1:], "isolation": {
        "passed": held, "reason": None if held else "it got out",
        "probes": [{"name": "read_home", "held": held, "detail": "read the \x1b[2K secret"},
                   {"name": "write_home", "held": True, "detail": "nothing was written"}]}}))
    sys.exit(1)  # as when the service is not running, which is no part of the proof
signal.signal(signal.SIGUSR1, finish)
signal.signal(signal.SIGTERM, stop)
if there("worker-fails"):
    print("the settings are wrong")
    sys.exit(2)
with open(HOME.machine_file) as machine:
    note("started", environment=dict(os.environ), machine=json.load(machine), code=__file__,
         session_leader=os.getsid(0) == os.getpid())
print("worker: running", flush=True)
while os.path.isdir(HOME.root):  # a test removes it: detached, nothing else is sure to end this
    time.sleep(0.05)
