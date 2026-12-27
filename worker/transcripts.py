"""Finds a session's transcript (Claude Code's own JSON-lines file) to upload.

The hook records the `transcript_path` every payload carries. It is used only if it really
is `<session id>.jsonl` under Claude Code's projects dir, after symlinks are followed, so a
bad path can never make the worker upload some other file. Otherwise the projects dir is
searched.
"""

from __future__ import annotations

import datetime
import glob
import json
import os
import re
from typing import List, Optional

from . import json_lines

UUID_PATTERN = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _is_session_transcript(path: str, projects_dir: str, session_id: str) -> bool:
    real = os.path.realpath(path)
    real_projects = os.path.realpath(projects_dir)
    return (real.startswith(real_projects + os.sep)
            and os.path.basename(real) == session_id + ".jsonl"
            and os.path.isfile(real))


def find_transcript(projects_dir: str, session_id: str, recorded_paths: List[str]) -> Optional[str]:
    if not UUID_PATTERN.match(session_id or ""):
        return None
    for path in reversed(recorded_paths):
        if path and _is_session_transcript(path, projects_dir, session_id):
            return os.path.realpath(path)
    for path in sorted(glob.glob(os.path.join(glob.escape(projects_dir), "*", session_id + ".jsonl"))):
        if _is_session_transcript(path, projects_dir, session_id):
            return os.path.realpath(path)
    return None


def _written_at(record: dict) -> Optional[float]:
    """A transcript line's `timestamp` (ISO 8601, as Claude Code writes it) as Unix seconds."""
    stamp = record.get("timestamp")
    if not isinstance(stamp, str):
        return None
    try:
        parsed = datetime.datetime.fromisoformat(stamp[:-1] + "+00:00" if stamp.endswith("Z") else stamp)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.timestamp()


def last_assistant_text(path: str, tail_bytes: int, not_before: Optional[float] = None,
                        start_offset: int = 0, session_id: Optional[str] = None) -> Optional[str]:
    """The last words the agent wrote in a session transcript, or None. Used when a turn printed
    no result (killed, timed out), where they are all there is of a final response.
    Only the file's last `tail_bytes` are read; a line cut by that is skipped like any line
    that is not JSON. A session's transcript holds every round, so with `not_before` (Unix
    seconds) the search stops at the first line written earlier: that is an earlier round's."""
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(start_offset, handle.tell() - tail_bytes))
            lines = json_lines.lines(handle.read().decode("utf-8", errors="replace"))
    except OSError:
        return None
    for line in reversed(lines):
        try:
            record = json_lines.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if session_id and (record.get("sessionId", session_id) != session_id or record.get("isSidechain")):
            continue
        written_at = _written_at(record)
        if not_before is not None and written_at is not None and written_at < not_before:
            return None
        if record.get("type") != "assistant":
            continue
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        parts = [part.get("text") for part in content if isinstance(part, dict) and part.get("type") == "text"
                 ] if isinstance(content, list) else []
        text = "\n".join(part for part in parts if isinstance(part, str) and part.strip())
        if text:
            return text
    return None


def command_receipts(data: bytes, session_id: str, sha256: str) -> List[dict]:
    """Only matched Bash calls in the sealed session. Raw command and output stay private."""
    calls = set()
    receipts = []
    for line in data.splitlines():
        try:
            row = json_lines.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("sessionId") != session_id or row.get("isSidechain"):
            continue
        message = row.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict):
                continue
            if (row.get("type") == "assistant" and part.get("type") == "tool_use" and part.get("name") == "Bash"
                    and isinstance(part.get("id"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", part["id"])):
                calls.add(part["id"])
            tool_id = part.get("tool_use_id")
            if (row.get("type") == "user" and part.get("type") == "tool_result" and isinstance(tool_id, str)
                    and tool_id in calls):
                calls.remove(tool_id)
                failed = part.get("is_error")
                receipts.append(dict(tool_use_id=tool_id, transcript_sha256=sha256,
                                     failed=failed if type(failed) is bool else None))
    return receipts
