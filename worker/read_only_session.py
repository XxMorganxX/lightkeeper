"""One session that may only read: read, glob and grep, in one folder of copies.

Scouts and Task Lake both run on this. It writes the run folder and the settings, then runs
the turn under a research run's hook policy. The caller makes the folder and removes it.
"""

from __future__ import annotations

import time
from typing import Any, Dict, NamedTuple, Optional

from . import outcome as outcomes
from . import notes_server, run_settings
from .claude_runner import TurnRequest, TurnResult
from .policy import KIND_RESEARCH
from .run_folder import RunFolder


class Session(NamedTuple):
    run_id: str
    session_id: str
    cwd: str
    prompt: str
    system: str
    schema: Dict[str, Any]
    model: str
    timeout_seconds: float
    step: str  # what the session is for, as its learnings say it
    repo: Optional[str] = None
    resume: bool = False


def run(worker: Any, session: Session, folder: RunFolder, stop: Any) -> TurnResult:
    config = worker.config
    folder.create()
    # The hook reads this: a research run's policy, and the run's id on every event.
    folder.write_meta({"job_id": session.run_id, "round": 0, "kind": KIND_RESEARCH, "worktree": session.cwd, "read_roots": [],
                       "session_id": session.session_id, "outbox_path": str(worker.outbox.path),
                       "created_at": round(time.time(), 3)})
    tools, notes = list(config["read_tools"]), notes_server.notes_of(config)
    run_settings.write_run_files(folder, config, run_settings.build_settings(
        config, run_settings.places_of(worker), worktree=session.cwd, run_dir=str(folder.path), tools=tools,
        notes=notes), notes)
    folder.write_text(folder.turn_path(0, "prompt"), session.prompt)
    request = TurnRequest(
        cwd=session.cwd, session_id=session.session_id, resume=session.resume, run_dir=str(folder.path), round_number=0,
        settings_path=str(folder.settings_path), model=session.model, timeout_seconds=session.timeout_seconds,
        tools=tools, json_schema=session.schema, append_system_prompt=session.system)
    worker.learnings.ask(request)
    turn = worker.runner.run_turn(request, stop)
    worker.learnings.take(turn, session.run_id, session.session_id, 0, session.step, session.repo)
    worker.tell_without_notes(session.run_id, turn)
    return turn


def failure(worker: Any, turn: TurnResult, folder: RunFolder, timeout_seconds: float) -> Optional[str]:
    """Why the turn failed, in the worker's own words, or None."""
    if turn.isolation_problem:
        return str(worker.note("isolation_not_proven", reason=turn.isolation_problem))
    decided = outcomes.round_outcome(turn.exit_code, turn.result, folder.hook_records(0), turn.timed_out,
                                     worker.config["attention_notification_types"], sweep_error=turn.sweep_error)
    if decided.succeeded:
        return None
    values = dict(decided.values)
    if decided.reason_key == "timed_out":
        values["seconds"] = timeout_seconds
    return str(worker.note(decided.reason_key, **values))
