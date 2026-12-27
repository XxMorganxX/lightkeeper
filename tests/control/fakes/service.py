"""Stands in for the service: its `keys` commands, and the few calls that the command makes."""

import json
import os
import secrets
import signal
import sys

from lightkeeper.common.paths import Home

HOME = Home.find()
FILE = os.path.join(HOME.service_state, "keys.json")


def load():
    if not os.path.exists(FILE):
        return []
    with open(FILE) as handle:
        return json.load(handle)


def save(keys):
    with open(FILE, "w") as handle:
        json.dump(keys, handle)


def told(name):
    """What a test put into a file of the home folder, as JSON."""
    try:
        with open(os.path.join(HOME.root, name)) as handle:
            return json.load(handle)
    except FileNotFoundError:
        return None


def refuse(text):
    sys.stderr.write(text + "\n")
    return 2


def keys_command(what, *rest):
    keys = load()
    name = rest[0] if rest and not rest[0].startswith("--") else None
    options = dict(zip(rest[1::2], rest[2::2]))
    named = [one for one in keys if one["name"] == name]
    if what == "list":
        print("NAME\tROLE\tFOR\tLIMITS\tLAST USED\tENDS\tSTATE")
        for one in keys:
            print("\t".join([one["name"], one["role"], one["machine"], "-", "never", "-", one["state"]]))
        return 0
    if what == "revoke":
        if not named:
            return refuse("no key has that name")
        named[0]["state"] = "revoked"
        save(keys)
        return 0
    if options.get("--out") != "-":
        return refuse("a test must take the key from the pipe")
    made = "lk_" + secrets.token_hex(32)
    if what == "create":
        if named:
            return refuse("the name was used before")
        keys.append({"name": name, "role": options["--role"], "machine": options["--machine"], "state": "active",
                     "key": made})
    elif what == "rotate" and options.get("--overlap") == "0" and named and named[0]["state"] == "active":
        named[0]["key"] = made
    else:
        return refuse("that key cannot be rotated")
    save(keys)
    print(made)
    return 0


def serve():
    # Imported here only, because the keys command runs often and these are slow to load.
    from http.server import BaseHTTPRequestHandler

    from lightkeeper.common.unix_server import UnixHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path == "/healthz":
                return self.answer(200, {"ok": True})
            given = (self.headers.get("Authorization") or "").replace("Bearer ", "")
            caller = [one for one in load() if one["key"] == given]
            if not caller:
                return self.answer(401, {"error": {"code": "unauthorized", "message": "no"}})
            if caller[0]["state"] != "active":
                return self.answer(401, {"error": {"code": "key_revoked", "message": "it was taken away"}})
            answers = {
                "/v1/whoami": {name: caller[0][name] for name in ("name", "role", "machine")},
                "/v1/triage/mode": {"mode": told("triage-mode") or "off"},
                "/v1/research/watches": {"watches": told("watches") or []},
                "/v1/jobs": {"jobs": told("jobs") or []}, "/v1/workers": {"workers": told("workers") or []}}
            if self.path in answers:
                return self.answer(200, answers[self.path])
            return self.answer(404, {"error": {"code": "not_found", "message": "no"}})

        def answer(self, status, value):
            data = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if os.path.exists(os.path.join(HOME.root, "service-fails")):
        print("the database is broken")
        return 1
    print("service: listening", flush=True)
    UnixHTTPServer(HOME.service_socket, Handler).serve_forever()


if sys.argv[1] == "serve":
    assert sys.argv[2:] == ["--home", HOME.root], sys.argv
    sys.exit(serve())
assert sys.argv[1] == "keys", sys.argv
sys.exit(keys_command(*sys.argv[2:]))
