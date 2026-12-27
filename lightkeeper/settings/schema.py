"""`schema.json` and `messages.json`, and the small questions everything here asks of them."""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

_HERE = os.path.dirname(os.path.abspath(__file__))


def _read(name: str) -> Dict[str, Any]:
    with open(os.path.join(_HERE, name), encoding="utf-8") as handle:
        return json.load(handle)


SCHEMA = _read("schema.json")
MESSAGES = _read("messages.json")
FILE = SCHEMA["file"]
KEYS: Dict[str, Dict[str, Any]] = SCHEMA["keys"]
COMMENT = "//"
ANY_NAME = "*"

_LOOKS_LIKE_A_KEY = re.compile("|".join("(?:%s)" % pattern for pattern in SCHEMA["looks_like_a_key"]))
_BLANK = re.compile(r"\{([a-z_]+)\}")
_UNSEEN = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069\ufeff\ud800-\udfff]")

Path = Tuple[Any, ...]


def fill(text: str, values: Mapping[str, Any]) -> str:
    """Fills `{name}` in one pass, so a `{name}` inside a value stays what it is."""
    return _BLANK.sub(lambda match: str(values[match.group(1)]) if match.group(1) in values else match.group(0), text)


def message(which: str, **values: Any) -> str:
    return fill(MESSAGES[which], dict({"file": FILE}, **values))


def holds_a_key(text: str) -> bool:
    return _LOOKS_LIKE_A_KEY.search(text) is not None


def shown(value: Any) -> str:
    """What a person wrote, for a message: never a key, never what would garble a terminal, never long."""
    text = value if isinstance(value, str) else json.dumps(value)
    if holds_a_key(text):
        return "(hidden)"
    text = _UNSEEN.sub("?", text)
    most = SCHEMA["limits"]["shown_chars"]
    return text if len(text) <= most else text[:most] + "..."


def where(path: Path) -> str:
    """A place in the file, in words: `machines.buildbox.folders, item 2`."""
    text = ""
    for step in path:
        if isinstance(step, int):
            text += ", item %d" % (step + 1)
        elif ", item " in text and not text.endswith(","):
            text += ", " + shown(step)
        else:
            text += ("." if text else "") + shown(step)
    return text


class Branch:
    """A place in the file that holds other places. The tree of them is made once, from the dotted keys."""

    def __init__(self) -> None:
        self.under: Dict[str, Any] = {}  # name -> Branch, or the dotted key


def _tree() -> Branch:
    root = Branch()
    for key in KEYS:
        at = root
        steps = key.split(".")
        for step in steps[:-1]:
            at = at.under.setdefault(step, Branch())
        at.under[steps[-1]] = key
    return root


TREE = _tree()


def key_at(path: Sequence[str]) -> Optional[str]:
    """The schema's key for a path in the file, such as `machines.*.folders`; None when it is no key."""
    at: Any = TREE
    for step in path:
        if not isinstance(at, Branch):
            return None
        at = at.under.get(step, at.under.get(ANY_NAME))
    return at if isinstance(at, str) else None


def entries(values: Mapping[str, Any], at: Branch = TREE, path: Tuple[str, ...] = ()) -> Iterator[Tuple[str, Tuple[str, ...], Any]]:
    """(the schema's key, its path in the file, the value) of everything set in checked values."""
    for name, value in values.items():
        below = at.under.get(name, at.under.get(ANY_NAME))
        if isinstance(below, Branch):
            yield from entries(value, below, path + (name,))
        elif below is not None:
            yield below, path + (name,), value


def nearest(name: str, known: Sequence[str]) -> Optional[str]:
    """The known name a person most likely meant: at most two letters off, and fewer for a short one."""
    best = min(known, key=lambda candidate: _distance(name.lower(), candidate), default=None)
    if best is None or _distance(name.lower(), best) > min(2, len(name) // 2):
        return None
    return best


def _distance(one: str, two: str) -> int:
    if abs(len(one) - len(two)) > 2:
        return 3
    row = list(range(len(two) + 1))
    for i, letter in enumerate(one, 1):
        previous, row[0] = row[0], i
        for j, other in enumerate(two, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (letter != other))
    return row[-1]


def options_text(options: List[str]) -> str:
    return ", ".join(options)
