"""The few lines that say how a session is going (SPEC, The page), from its transcript as it grows.

Reads the JSON lines Claude Code writes, which the tabs of Terminals read too. Everything in them is
untrusted: a line that is not what it should be is skipped, and every text answered is cut to a length.
"""
from __future__ import annotations

import collections
import datetime
import json
from typing import Any, Deque, Dict, List, Optional, Tuple

CHANGES = {"Edit": "file_path", "Write": "file_path", "NotebookEdit": "notebook_path"}
SUBAGENTS = ("Agent", "Task")


def read_from(path: str, start: int) -> bytes:
    """The file's bytes from `start`; empty when it is not there."""
    try:
        with open(path, "rb") as handle:
            handle.seek(start)
            return handle.read()
    except OSError:
        return b""


def _time(value: Any) -> Optional[float]:
    try:
        # Python 3.9 reads neither the Z nor other than three or six digits after the point.
        return datetime.datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc).timestamp()
    except (TypeError, ValueError, OverflowError):
        return None


def _words(content: Any) -> str:
    if isinstance(content, list):
        return "\n".join(part["text"] for part in content if isinstance(part, dict) and isinstance(part.get("text"), str))
    return content if isinstance(content, str) else ""


class Digest:
    def __init__(self, keep: int, longest: int) -> None:
        self.longest = longest
        self.last_output_at: Optional[float] = None
        self._lines: Deque[Dict[str, str]] = collections.deque(maxlen=keep)
        self._open: Dict[str, Tuple[str, Optional[float]]] = {}  # calls that have not returned

    def lines(self) -> List[Dict[str, str]]:
        return list(self._lines)

    def step(self) -> Optional[Dict[str, Any]]:
        if not self._open:
            return None
        text, since = list(self._open.values())[-1]
        return {"text": text, "since": since}

    def skipped(self) -> None:
        """Part of the transcript was passed over, so which calls returned in it is not known."""
        self._open.clear()

    def feed(self, data: bytes) -> None:
        """Whole transcript lines."""
        for line in data.split(b"\n"):
            try:
                entry = json.loads(line.decode("utf-8"))
            except (ValueError, RecursionError):
                continue
            if isinstance(entry, dict) and entry.get("type") in ("user", "assistant"):
                self._take(entry)

    def _take(self, entry: Dict[str, Any]) -> None:
        at = _time(entry.get("timestamp"))
        if at is not None:
            self.last_output_at = at
        message = entry.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if entry.get("isMeta") or entry.get("isSidechain"):
            return
        if entry["type"] == "assistant" and isinstance(content, str):
            self._add("say", content)
        for block in content if isinstance(content, list) else ():
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and entry["type"] == "assistant":
                self._add("say", block.get("text"))
            elif block.get("type") == "tool_use":
                self._call(block, at)
            elif block.get("type") == "tool_result":
                self._open.pop(str(block.get("tool_use_id")), None)
                if block.get("is_error") is True:
                    self._add("error", _words(block.get("content")))

    def _call(self, block: Dict[str, Any], at: Optional[float]) -> None:
        name, given = str(block.get("name") or ""), block.get("input")
        given = given if isinstance(given, dict) else {}
        if name == "Bash":
            shown = self._add("command", given.get("command"))
        elif name in CHANGES:
            shown = self._add("change", given.get(CHANGES[name]))
        else:
            shown = self._cut(given.get("description")) if name in SUBAGENTS else ""
        self._open[str(block.get("id"))] = (shown or self._cut(name), at)

    def _cut(self, text: Any) -> str:
        first = next((line.strip() for line in text.split("\n") if line.strip()), "") if isinstance(text, str) else ""
        return first if len(first) <= self.longest else first[: self.longest - 1] + "\u2026"

    def _add(self, kind: str, text: Any) -> str:
        shown = self._cut(text)
        if shown:
            self._lines.append({"kind": kind, "text": shown})
        return shown
