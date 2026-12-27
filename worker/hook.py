"""What Claude Code runs for each hook event: `--run-dir DIR --event EVENT --deadline SECONDS`.

PreToolUse is a decision. Allowed: exit 0, print nothing. Denied: exit 2 with the reason on
stderr (Claude Code shows it to the agent) and a `tool.denied` event in the outbox. If
anything at all goes wrong, it exits 2: a check that cannot run must refuse (fail closed).

The other events are observations. Each becomes one record in the run folder's
hook-events.jsonl (the worker decides the round's outcome from it) and one `session.<event>`
event in the outbox. They print nothing and always exit 0, because a Stop hook that exits 2
would keep the session from stopping.

The rules are the run folder's own `policy.json`, and what the session is comes from its `run.json`.
The worker writes both before the turn and the agent cannot reach them. No other file is read, so a
change of the config, or a mistake in it, cannot reach a session under way.
"""

from __future__ import annotations

import argparse
import json
import re
import signal
import sys
import time
import traceback
from typing import Any, Dict, List, Mapping, Optional, Tuple

from . import policy
from .outcome import DENIED_RECORD, tool_input_summary
from .run_folder import RunFolder

DENY_EXIT = 2
# After a call to the notes server, whose tools are the only ones these two are asked about.
ANSWER_EVENTS = ("PostToolUse", "PostToolUseFailure")
_LAST_RESORT = "Lightkeeper refused this tool call: its safety check failed."
_SERVER_NAME = re.compile(r"[A-Za-z0-9-]{1,64}\Z")


class _Unknown(dict):
    def __missing__(self, key: str) -> str:
        return "unknown"


def session_summary(record: Dict[str, Any], templates: Mapping[str, str]) -> str:
    """The record's own text, or the configured summary for its event when it has none."""
    if record["summary"]:
        return record["summary"]
    template = templates.get("session." + record["event"])
    if not template:
        return ""
    try:
        return template.format_map(_Unknown(record["detail"], round=record.get("round")))
    except (ValueError, IndexError, AttributeError):
        return ""


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _truncate(text: str, max_chars: int) -> str:
    return text if len(text) <= max_chars else text[:max_chars] + "…"


def _count(value: Any) -> int:
    return len(value) if isinstance(value, list) else 0


def _without_empty(detail: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in detail.items() if value not in (None, "")}


def _stop(payload: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    detail = _without_empty({"permission_mode": payload.get("permission_mode")})
    detail["background_tasks"] = _count(payload.get("background_tasks"))
    detail["session_crons"] = _count(payload.get("session_crons"))
    return _text(payload.get("last_assistant_message")), detail


def _stop_failure(payload: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    error = _text(payload.get("error"))
    code = error if error.isidentifier() and len(error) < 100 else "unknown"
    return _text(payload.get("last_assistant_message")), {"error": code}


def _notification(payload: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    return _text(payload.get("message")), _without_empty(
        {"notification_type": payload.get("notification_type"), "title": payload.get("title")})


def _session_start(payload: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    return "", _without_empty({"source": payload.get("source"), "model": payload.get("model")})


def _session_end(payload: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    return "", _without_empty({"reason": payload.get("reason")})


_REDUCERS = {
    "Stop": _stop,
    "StopFailure": _stop_failure,
    "Notification": _notification,
    "SessionStart": _session_start,
    "SessionEnd": _session_end,
}


def reduce_payload(payload: Any, now_ns: int, summary_max_chars: int) -> Optional[Dict[str, Any]]:
    """A hook payload as one small record, or None if it is not an event we record."""
    if not isinstance(payload, dict):
        return None
    event = payload.get("hook_event_name")
    if event not in _REDUCERS:
        return None
    summary, detail = _REDUCERS[event](payload)
    return {
        "ts_ns": now_ns,
        "event": event,
        "session_id": _text(payload.get("session_id")),
        "transcript_path": _text(payload.get("transcript_path")),
        "summary": _truncate(summary, summary_max_chars),
        "detail": detail,
    }


def _parse_arguments(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="worker hook", add_help=False)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--event")
    arguments, _ = parser.parse_known_args(argv)
    return arguments


def _event_from_argv(argv: List[str]) -> Optional[str]:
    if "--event" in argv:
        index = argv.index("--event")
        return argv[index + 1] if index + 1 < len(argv) else None
    return None


def main(argv: List[str], stdin: Any = None, stderr: Any = None) -> int:
    stdin = sys.stdin.buffer if stdin is None else stdin
    stderr = sys.stderr if stderr is None else stderr
    event_flag = _event_from_argv(argv)
    observed = event_flag in _REDUCERS or event_flag in ANSWER_EVENTS
    payload: Any = None
    problem: Optional[str] = None
    if not observed:
        # hook_entry set the alarm. From here on it ends in a refusal that says why and is traced.
        signal.signal(signal.SIGALRM, _too_slow)
    try:
        payload = json.loads(stdin.read().decode("utf-8"))
    except TimeoutError:
        problem = "it took too long"
    except Exception:  # noqa: BLE001 - unreadable input is handled per event below
        payload = None
    payload_event = payload.get("hook_event_name") if isinstance(payload, dict) else None
    # Either source saying it is a tool call makes it a decision; so does not knowing.
    if not observed or payload_event == "PreToolUse":
        try:
            return _pre_tool_use(argv, payload, problem, stderr)
        except BaseException:  # noqa: BLE001 - fail closed, whatever happened
            stderr.write(_LAST_RESORT + "\n")
            return DENY_EXIT
    try:
        _observe(argv, payload)
    except BaseException:  # noqa: BLE001 - observation must never change the session
        try:
            RunFolder(_parse_arguments(argv).run_dir).log_hook_error(traceback.format_exc(limit=3))
        except BaseException:  # noqa: BLE001
            pass
    return 0


def _too_slow(_signal: int, _frame: Any) -> None:
    raise TimeoutError("the check took too long")


def _notes_in(meta: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The notes server of this session, None for none. Anything that is not clearly one is an error."""
    notes = meta["notes"]
    if notes is None:
        return None
    if not isinstance(notes, dict) or not _SERVER_NAME.match(str(notes.get("name"))) \
            or not isinstance(notes.get("tools"), list) or not all(isinstance(tool, str) for tool in notes["tools"]):
        raise ValueError("notes is not a server and its tools")
    return notes


def _decide(folder: RunFolder, rules: Mapping[str, Any], payload: Any) -> policy.Decision:
    # A field that is missing from run.json is a refusal, not a default.
    meta = folder.read_meta()
    read_roots, notes = meta["read_roots"], _notes_in(meta)
    if not isinstance(read_roots, list) or not all(isinstance(root, str) for root in read_roots):
        raise ValueError("read_roots is not a list of paths")
    decision = policy.decide(payload, meta["worktree"], rules, kind=meta["kind"], read_roots=read_roots, notes=notes)
    if decision.allowed and policy.is_notes_tool(payload["tool_name"], notes):
        # Before the lookup runs. If this cannot be written, the lookup is refused.
        folder.append_notes_record(dict(_lookup(payload, meta), event="asked"))
    return decision


def _pre_tool_use(argv: List[str], payload: Any, problem: Optional[str], stderr: Any) -> int:
    folder = RunFolder(_parse_arguments(argv).run_dir)
    rules: Dict[str, Any] = {}
    try:
        if problem:
            raise TimeoutError(problem)
        rules = folder.read_policy()
        decision = _decide(folder, rules, payload)
    except Exception as error:  # noqa: BLE001 - a check that failed is a refusal
        folder.log_hook_error(traceback.format_exc(limit=3))
        try:
            reason = rules["policy_messages"]["hook_failed"].format(problem=type(error).__name__)
        except Exception:  # noqa: BLE001 - there are no words either
            reason = _LAST_RESORT
        decision = policy.Decision(False, reason)
    if decision.allowed:
        return 0
    stderr.write(decision.reason + "\n")
    stderr.flush()
    try:
        _record_refusal(folder, payload if isinstance(payload, dict) else {}, decision.reason, rules)
    except Exception:  # noqa: BLE001 - the call is refused either way; note why it is not traced
        folder.log_hook_error("could not record a refusal:\n" + traceback.format_exc(limit=3))
    return DENY_EXIT


def _record_refusal(folder: RunFolder, payload: Dict[str, Any], reason: str, rules: Mapping[str, Any]) -> None:
    """In the run folder, and in the trace. The run's result lists this call among its denials too; the
    record's `tool_use_id` lets the worker trace each refusal once, with the reason."""
    meta = folder.read_meta()
    call = {
        "tool_name": _text(payload.get("tool_name")),
        "tool_use_id": _text(payload.get("tool_use_id")),
        "session_id": _text(payload.get("session_id")),
        "input": tool_input_summary(payload.get("tool_input"), rules.get("hook_input_max_chars", 500)),
        "round": meta.get("round"),
    }
    folder.append_hook_record(dict(call, ts_ns=time.time_ns(), event=DENIED_RECORD))
    _trace(meta, "tool.denied", _truncate(reason, rules.get("hook_summary_max_chars", 2000)),
           dict(call, source="hook", **_step_of(meta)))


def _step_of(meta: Dict[str, Any]) -> Dict[str, Any]:
    """Which step of a graph this is, when it is one."""
    return {key: meta[key] for key in ("seq", "attempt", "node")} if "seq" in meta else {}


def _trace(meta: Dict[str, Any], kind: str, summary: str, detail: Dict[str, Any]) -> None:
    # Imported only here: every allowed call waits for this process to start.
    from .outbox import Outbox, new_event
    Outbox(meta["outbox_path"]).append(new_event(kind, meta.get("job_id"), summary, detail))


def _lookup(payload: Dict[str, Any], meta: Dict[str, Any]) -> Dict[str, Any]:
    if not _text(payload.get("tool_use_id")):
        raise ValueError("a lookup with no id")
    return {"ts_ns": time.time_ns(), "tool_use_id": payload["tool_use_id"], "tool_name": payload["tool_name"],
            "session_id": _text(payload.get("session_id")), "round": meta.get("round"),
            "input": payload.get("tool_input")}


def _notes_answered(rules: Mapping[str, Any], folder: RunFolder, payload: Dict[str, Any]) -> None:
    """The whole answer stays in the run folder, for the leak check. The trace gets what was asked
    and which notes came back."""
    meta = folder.read_meta()
    if not policy.is_notes_tool(payload.get("tool_name"), _notes_in(meta)):
        return
    from .notes_server import notes_named
    failed = payload["hook_event_name"] == "PostToolUseFailure"
    response = payload.get("error") if failed else payload.get("tool_response")
    record = dict(_lookup(payload, meta), event="answered", failed=failed, response=response)
    folder.append_notes_record(record)
    asked = _truncate(json.dumps(record["input"], ensure_ascii=False), rules["hook_input_max_chars"])
    detail = {key: record[key] for key in ("tool_name", "tool_use_id", "session_id", "round", "failed")}
    detail.update(input=asked, notes=[] if failed else notes_named(response, rules["hook_notes_max"]),
                  chars=len(json.dumps(response, ensure_ascii=False)), **_step_of(meta))
    summary = rules["hook_summaries"]["worker.notes_read"].format(**detail)
    _trace(meta, "worker.notes_read", _truncate(summary, rules["hook_summary_max_chars"]), detail)


def _observe(argv: List[str], payload: Any) -> None:
    folder = RunFolder(_parse_arguments(argv).run_dir)
    rules = folder.read_policy()
    if isinstance(payload, dict) and payload.get("hook_event_name") in ANSWER_EVENTS:
        return _notes_answered(rules, folder, payload)
    record = reduce_payload(payload, time.time_ns(), rules["hook_summary_max_chars"])
    if record is None:
        return
    meta = folder.read_meta()
    record.update(round=meta.get("round"), **_step_of(meta))
    folder.append_hook_record(record)
    detail = dict(record["detail"], session_id=record["session_id"], round=record["round"], **_step_of(meta))
    # A stop can contain the complete private answer. Keep it only in the local hook record.
    public = dict(record, summary="") if record["event"] in ("Stop", "StopFailure") else record
    summary = _truncate(session_summary(public, rules["hook_summaries"]), rules["hook_summary_max_chars"])
    _trace(meta, "session." + record["event"], summary, detail)
