"""The version, and a hash of the code that is running.

People read the version. Machines compare the hash: a worker is replaced when the code of the host
differs from the code it was started from, whether or not anyone raised the number.
"""

from __future__ import annotations

import hashlib
import os
import re
from typing import Iterator, List, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VERSION_FILE = "VERSION"
# What runs on a machine.
SHIPPED = (VERSION_FILE, "lightkeeper", "queue_service", "worker", "ui")
# What stays behind, by its place: the optional desktop shell and its tools run from a checkout.
_LEFT_OUT_PLACES = {"ui/app", "ui/design", "ui/dist", "ui/electron", "ui/tests"}
_LEFT_OUT_NAMES = {"__pycache__", "node_modules", ".DS_Store", "README.md", "package-lock.json"}


def version(root: str = ROOT) -> str:
    with open(os.path.join(root, VERSION_FILE), encoding="utf-8") as handle:
        text = handle.read().strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", text):
        raise ValueError("%s does not hold a version like 1.2.3" % VERSION_FILE)
    return text


def tree_files(root: str = ROOT) -> Iterator[Tuple[str, str]]:
    """(path under `root` with `/`, whole path) of every shipped file, in a fixed order."""
    for name in SHIPPED:
        path = os.path.join(root, name)
        if not os.path.lexists(path):
            raise ValueError("%s is missing from %s, so this is not a whole copy of Lightkeeper" % (name, root))
        yield from _under(name, path)


def _under(relative: str, path: str) -> List[Tuple[str, str]]:
    if os.path.basename(relative) in _LEFT_OUT_NAMES or relative.endswith(".pyc") or relative in _LEFT_OUT_PLACES:
        return []
    # Its target could change, or be missing on the next machine, while the hash stays the same.
    if os.path.islink(path):
        raise ValueError("%s is a link, and links are not sent to other machines" % relative)
    if not os.path.isdir(path):
        return [(relative, path)]
    found: List[Tuple[str, str]] = []
    for name in sorted(os.listdir(path)):
        found += _under(relative + "/" + name, os.path.join(path, name))
    return found


def tree_hash(root: str = ROOT) -> str:
    digest = hashlib.sha256()
    for relative, path in tree_files(root):
        with open(path, "rb") as handle:
            content = handle.read()
        digest.update(("%s\0%d\0" % (relative, len(content))).encode("utf-8"))
        digest.update(content)
    return digest.hexdigest()
