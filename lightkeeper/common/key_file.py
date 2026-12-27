"""What an API key looks like, and the file it is kept in: `0600`, with one line `LIGHTKEEPER_KEY=lk_...`.

`ui/server/env_file.js` reads the same form. No error here repeats what a file holds: a half-written or
mistyped secret is still a secret.
"""

from __future__ import annotations

import os
import re
import secrets

from . import private_files

VARIABLE = "LIGHTKEEPER_KEY"
PREFIX = "lk_"
_KEY = re.compile(r"lk_[0-9a-f]{64}")


class BadKeyFile(Exception):
    """No key could be read. The text names the file, never what is in it."""


def new_key() -> str:
    return PREFIX + secrets.token_hex(32)


def is_key(value: object) -> bool:
    return isinstance(value, str) and _KEY.fullmatch(value) is not None


def hide_keys(text: str, instead: str = "[redacted]") -> str:
    """The text without anything that looks like a key, whoever it belongs to."""
    return _KEY.sub(instead, text)


def read_key(path: str) -> str:
    try:
        text = private_files.read_secret(path)
    except private_files.NotPrivate as error:
        raise BadKeyFile(str(error)) from None
    except UnicodeDecodeError:
        raise BadKeyFile("the key file %s is not text" % path) from None
    except OSError as error:
        raise BadKeyFile("cannot read the key file %s: %s" % (path, error.strerror)) from None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[len("export "):].strip()
        name, separator, value = line.partition("=")
        if separator and name.strip() == VARIABLE:
            value = value.strip().strip("'\"")
            if not is_key(value):
                raise BadKeyFile("the key file %s holds something that is not a Lightkeeper key" % path)
            return value
    raise BadKeyFile("the key file %s has no %s line" % (path, VARIABLE))


def write_key(path: str, key: str) -> None:
    """In one step, so a program that reads the file again finds the old key or the new one."""
    if not is_key(key):
        raise ValueError("not a Lightkeeper key")
    private_files.make_private_dir(os.path.dirname(path))
    private_files.write_private(path, "%s=%s\n" % (VARIABLE, key))
