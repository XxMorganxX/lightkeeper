"""The first thing Python runs on another machine: takes the program and its arguments off stdin.

Stdin holds one JSON line, then the payload (a key, the code) to its end. The modules get their
real names, so a program is the same file here, there and in the tests. The answer goes between two
marker lines, because login scripts may print to the same stream.
"""

import json
import os
import sys
import types


def load(modules):
    for name, source, is_package in modules:
        module = types.ModuleType(name)
        module.__file__ = "/sent-over-ssh/" + name.replace(".", "/") + (".py" if not is_package else "/__init__.py")
        module.__package__ = name if is_package else name.rpartition(".")[0]
        if is_package:
            module.__path__ = []
        sys.modules[name] = module
        exec(compile(source, module.__file__, "exec", dont_inherit=True), module.__dict__)
        parent, _, child = name.rpartition(".")
        if parent:
            setattr(sys.modules[parent], child, module)


def answer(request, payload):
    load(request["modules"])
    refused = sys.modules["lightkeeper.control.remote.shared"].Refused
    try:
        return {"answer": sys.modules[request["program"]].main(request["arguments"], payload)}
    except refused as refusal:
        return {"refused": refusal.code, "values": refusal.values}
    except Exception as error:
        return {"crashed": "%s: %s" % (type(error).__name__, error)}


def run():
    os.umask(0o077)
    request = json.loads(sys.stdin.buffer.readline().decode("utf-8"))
    said = json.dumps(answer(request, sys.stdin.buffer))
    sys.stdout.write("\n%s\n%s\n%s\n" % (request["marker"], said, request["marker"]))
    sys.stdout.flush()


run()
