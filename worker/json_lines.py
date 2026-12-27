"""One JSON object per line, as the hook, the outbox and Claude Code write them.

Two things must never lose a line, because a refused call may hold them and a refusal has to reach the trace.
A command can hold a mark such as U+2028: Python's `splitlines` takes it for the end of a line, JSON does not. And
JSON can name half of a surrogate pair, which is no character and cannot be written as UTF-8: it becomes a `?`.
"""

from __future__ import annotations

import json
from typing import Any, List


def lines(text: str) -> List[str]:
    return text.split("\n")


def to_bytes(text: str) -> bytes:
    return text.encode("utf-8", "replace")


def line(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"


def loads(text: Any) -> Any:
    """The value of one line, with nothing in it that could not be written again."""
    return _writable(json.loads(text))


def _writable(value: Any) -> Any:
    if isinstance(value, str):
        return to_bytes(value).decode("utf-8")
    if isinstance(value, list):
        return [_writable(item) for item in value]
    if isinstance(value, dict):
        return {_writable(key): _writable(item) for key, item in value.items()}
    return value
