"""What a round's hook events and its process say about how it ended.

Three rules were learned from real runs:

- An `idle_prompt` notification is not a request for attention. About a minute after any
  turn ends Claude Code raises one ("Claude is waiting for your input"); counting it would
  overwrite the turn's real outcome. It is simply not in `attention_types`.
- A `Stop` with background tasks or scheduled wakeups outstanding is a pause, not the end.
- A `SessionEnd` ends a run only if the turn it closes reported no outcome: every headless
  turn ends its process after reporting, so an end after a Stop says nothing new.

`round_outcome` is the worker's own use of them (SPEC, The trace).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

FINISHED = "finished"
PAUSED = "paused"
FAILED = "failed"
NEEDS_ATTENTION = "needs_attention"
ENDED = "ended"

# The hook's record of a tool call it refused. It says nothing about how the round ended.
DENIED_RECORD = "PreToolUseDenied"

_OUTCOME_BY_EVENT = {"StopFailure": FAILED, "SessionEnd": ENDED}


def pending_work(record: Dict[str, Any]) -> Dict[str, int]:
    """What a Stop left running: {"background_tasks": n, "session_crons": n}, non-zero only."""
    detail = record.get("detail") or {}
    counts = {key: detail.get(key) for key in ("background_tasks", "session_crons")}
    return {key: count for key, count in counts.items() if isinstance(count, int) and count > 0}


def outcome(record: Dict[str, Any], attention_types: Sequence[str]) -> Optional[str]:
    """What one event means for whoever waits on the turn, or None if it means nothing."""
    event = record.get("event")
    detail = record.get("detail") or {}
    if event == "Notification":
        return NEEDS_ATTENTION if detail.get("notification_type") in attention_types else None
    if event == "Stop":
        return PAUSED if pending_work(record) else FINISHED
    return _OUTCOME_BY_EVENT.get(event) if isinstance(event, str) else None


def _settled(
    records: List[Dict[str, Any]], attention_types: Sequence[str]
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Read a round's records, oldest first.

    Returns (decisive, pending_end). `decisive` is the first event that settles the turn:
    finished, failed or needs attention. `pending_end` is a SessionEnd nothing has followed yet.
    """
    pending_end = None
    for record in records:
        result = outcome(record, attention_types)
        if result in (FINISHED, FAILED, NEEDS_ATTENTION):
            return record, None
        if result == ENDED:
            pending_end = record
        elif record.get("event") == "SessionStart":
            pending_end = None
    return None, pending_end


class RoundOutcome:
    """Success, or a failure with the key of its note in config `failure_notes` and the
    values that fill it."""

    def __init__(self, succeeded: bool, reason_key: Optional[str] = None, values: Optional[Dict[str, Any]] = None):
        self.succeeded = succeeded
        self.reason_key = reason_key
        self.values = values or {}

    def __repr__(self) -> str:
        return "RoundOutcome(%r, %r, %r)" % (self.succeeded, self.reason_key, self.values)


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def round_outcome(
    exit_code: Optional[int],
    result: Optional[Dict[str, Any]],
    hook_records: List[Dict[str, Any]],
    timed_out: bool,
    attention_types: Sequence[str],
    sweep_error: Optional[str] = None,
    error_text: str = "",
) -> RoundOutcome:
    """A round succeeded when the process exited 0, its result is not an error, the round's hook
    events contain a finished Stop, and nothing it started can still be running (`sweep_error` is why
    that is not known). Everything else is a failed round.

    Exit code 0 alone is not enough: a session whose hooks never ran exits 0 too, and then nothing
    checked its commands.

    The process is gone by the time this is asked, so pauses are read through: a pause
    that later finished in the same process is a finish, and a pause that is the last
    word is a failure (nothing will carry the work on).
    """
    if timed_out:
        return RoundOutcome(False, "timed_out")
    if sweep_error:
        return RoundOutcome(False, "sweep_failed", {"reason": sweep_error})
    if exit_code != 0:
        reason = _text((result or {}).get("result")) or error_text or "no error text"
        return RoundOutcome(False, "exit_nonzero", {"code": exit_code, "reason": reason})
    if not isinstance(result, dict):
        return RoundOutcome(False, "no_result")
    if result.get("is_error") is not False:
        return RoundOutcome(
            False, "result_error",
            {"subtype": _text(result.get("subtype")) or "unknown", "reason": _text(result.get("result")) or "no text"},
        )
    decisive, pending_end = _settled(hook_records, attention_types)
    if decisive is not None:
        settled = outcome(decisive, attention_types)
        if settled == FINISHED:
            return RoundOutcome(True)
        if settled == FAILED:
            detail = decisive.get("detail") or {}
            reason = _text(detail.get("error")) or _text(decisive.get("summary")) or "StopFailure"
            return RoundOutcome(False, "stop_failure", {"reason": reason})
        detail = decisive.get("detail") or {}
        return RoundOutcome(False, "needs_attention", {"type": detail.get("notification_type")})
    # A pause is the more telling note: the turn said it would carry on, then the process
    # ended (or was never seen to end) with nothing to carry it on.
    if any(outcome(record, attention_types) == PAUSED for record in hook_records):
        return RoundOutcome(False, "paused")
    if pending_end is not None:
        return RoundOutcome(False, "ended_without_outcome")
    return RoundOutcome(False, "no_stop")


def tool_input_summary(tool_input: Any, max_chars: int) -> str:
    """What a refused call was about, short: the command or the path, never a file's content."""
    if not isinstance(tool_input, dict):
        return ""
    for key in ("command", "file_path", "path", "pattern"):
        if isinstance(tool_input.get(key), str):
            text = tool_input[key]
            return text if len(text) <= max_chars else text[:max_chars] + "…"
    return ""
