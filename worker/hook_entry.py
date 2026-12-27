"""Bootstrap for the hook command. Run it as `python3 -I -S <repo>/worker/hook_entry.py ...`.

The hook runs outside the sandbox with cwd = the agent's worktree. In isolated mode (-I)
Python puts neither the cwd nor this file's folder on sys.path, so nothing the agent wrote
can be imported in place of the standard library or of this package. -S leaves out installed
packages as well: another version of Lightkeeper installed there would be found first, and its
rules used instead of these. The Lightkeeper repo is added at the END of sys.path, after the
standard library, for the same reason.

If even the import fails, a tool call is refused (exit 2) and any other event is let through
(exit 0), as the hook itself would.
"""

import os
import signal
import sys

OBSERVED_EVENTS = ("SessionStart", "Stop", "StopFailure", "Notification", "SessionEnd", "PostToolUse",
                   "PostToolUseFailure")


def _value_of(argv, name):
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None


if __name__ == "__main__":
    arguments = sys.argv[1:]
    observed = _value_of(arguments, "--event") in OBSERVED_EVENTS
    try:
        if not observed:
            # Claude Code lets a call through when its hook takes too long. So this process ends itself
            # well before that, whatever holds it up: the signal kills it, and the command's `|| exit 2`
            # turns that into a refusal.
            signal.alarm(int(_value_of(arguments, "--deadline")))
        sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from worker.hook import main
    except BaseException:  # noqa: BLE001
        sys.exit(0 if observed else 2)
    sys.exit(main(arguments))
