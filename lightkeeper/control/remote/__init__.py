"""What control runs on another machine.

Each program is a module with `main(arguments, payload)`, which returns a dict. Control sends the
modules it needs on ssh's stdin (`remote_call.py`), so nothing has to be installed there first. They
import only each other and `lightkeeper.common`. `look` and the helpers also run on your own machine.
"""
