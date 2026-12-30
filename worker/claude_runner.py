"""Runs one agent turn as one headless `claude -p` process.

Graph nodes each start a new session, including during feedback rounds.
A job without a graph runs as one session, and can resume it on feedback.

The prompt comes from a file on stdin, so it never passes through a shell. The
`turn-N.prompt`, `.json`, `.err` and `.exit` files live together. The worker supplies
an explicit PATH and runs Claude Code directly as its child, in a process
group of its own, so a timeout or a cancel kills the turn and everything it started.
Background processes a finished turn leaves in its group are killed too: nothing from a
run may keep changing the worktree while the worker commits and pushes it. A process that
left the group (setsid) is found by the sweep in `processes.py`, and each turn's group is
recorded in `turn-N.process` so a restarted worker can kill a turn its predecessor left
running.

Every session that has tools starts here, whatever it is for. So this is the one place that asks
whether this machine has proved that it holds an agent in: without that no process is started.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from . import again, caches, json_lines, platforms, processes
from .notes_server import NotesServer

_GROUP_POLL_SECONDS = 0.05
_ERROR_TEXT_MAX = 1000


class TurnRequest:
    def __init__(self, cwd: str, session_id: str, resume: bool, run_dir: str, round_number: int,
                 settings_path: str, model: str, timeout_seconds: float,
                 tools: Optional[List[str]] = None, json_schema: Optional[Dict[str, Any]] = None,
                 system_prompt: Optional[str] = None,
                 append_system_prompt: Optional[str] = None, max_budget_usd: Optional[float] = None):
        self.cwd = cwd
        self.session_id = session_id
        self.resume = resume
        self.run_dir = run_dir
        self.round_number = round_number
        self.settings_path = settings_path
        self.model = model
        self.timeout_seconds = timeout_seconds
        # A research turn (SPEC, Research, plans and checks): its own tool list, and the report's schema. With
        # --json-schema the answer arrives as `structured_output` in the result object.
        self.tools = tools
        self.json_schema = json_schema
        self.system_prompt = system_prompt
        # A source session's own words (SPEC, Scouts), added after Claude Code's.
        self.append_system_prompt = append_system_prompt
        # The most this one turn may cost; Claude Code ends it there.
        self.max_budget_usd = max_budget_usd

    def turn_file(self, suffix: str) -> str:
        return os.path.join(self.run_dir, "turn-%d.%s" % (self.round_number, suffix))


class TurnResult:
    def __init__(self, exit_code: Optional[int], result: Optional[Dict[str, Any]], timed_out: bool,
                 stopped: bool, duration_seconds: float,
                 leftover_processes: Optional[List[Dict[str, Any]]] = None, sweep_error: Optional[str] = None,
                 notes_problem: Optional[str] = None, isolation_problem: Optional[str] = None, error_text: str = ""):
        self.exit_code = exit_code
        self.result = result
        self.timed_out = timed_out
        self.stopped = stopped
        self.duration_seconds = duration_seconds
        # Processes that had left the turn's group and were killed by the sweep.
        self.leftover_processes = leftover_processes or []
        # Why it is not known whether anything is still running. The turn has then failed.
        self.sweep_error = sweep_error
        # Why the session did not have the notes server that is set. It went on without it.
        self.notes_problem = notes_problem
        # Why this machine may not run an agent now. Then nothing was started.
        self.isolation_problem = isolation_problem
        # The end of what the program wrote to its error output, such as why the sandbox would not start.
        self.error_text = error_text


class IsolationProof:
    """What a worker asks before it takes on work, and a runner before each session.
    `isolation_check.IsolationGate` is the real one."""
    # Why no agent may run on this machine, None when it has proved that it holds one in.
    reason: Optional[str] = None

    def __init__(self) -> None:
        # Traces an event of this machine. The worker sets it to its own.
        self.tell: Callable[..., None] = lambda kind, **detail: None

    def ready(self, stop: Optional[threading.Event] = None) -> bool:
        """Whether agents may run here now. Makes the proof when one is due, which can take minutes."""
        raise NotImplementedError

    def problem(self) -> Optional[str]:
        """The last look before a session starts: `reason` as it is this moment. It proves nothing itself."""
        raise NotImplementedError

    def recheck(self) -> None:
        """The person put something right: the next `ready` looks again, and proves again if it has to."""
        raise NotImplementedError


class ClaudeRunner:
    """The place to add another agent program. What it runs must pass the isolation check."""
    # Without a pass no session is started, and the worker asks for no work. None: nobody asks.
    proof: Optional[IsolationProof] = None
    # Set by the worker when it is told to end now: a running turn is killed and its lane ends
    # there, as the whole process did with one lane. The next start says what became of the job.
    abandoned: Optional[threading.Event] = None

    # When a turn was last refused because the plan's limit is used up.
    limited_at: Optional[float] = None
    # When Claude last refused a turn for that, or because the sign-in has ended.
    refused_at: Optional[float] = None

    def leave_if_abandoned(self) -> None:
        if self.abandoned is not None and self.abandoned.is_set():
            raise SystemExit("the worker is stopping")

    def appended_prompt(self, request: TurnRequest) -> str:
        """All that is added after the program's own words. A round's stamp is made from this."""
        return request.append_system_prompt or ""

    def run_turn(self, request: TurnRequest, stop_requested: threading.Event) -> TurnResult:
        raise NotImplementedError


def _group_exists(group: int) -> bool:
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def kill_process_group(process: subprocess.Popen, grace_seconds: float) -> None:
    """SIGTERM the process's group, then SIGKILL whatever is left after the grace period.

    The leader is reaped while waiting: an unreaped (zombie) leader keeps the group alive,
    and macOS answers a signal to a group of zombies with EPERM."""
    group = process.pid
    try:
        os.killpg(group, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        process.poll()
        return
    deadline = time.monotonic() + grace_seconds
    while time.monotonic() < deadline:
        process.poll()
        if not _group_exists(group):
            return
        time.sleep(_GROUP_POLL_SECONDS)
    try:
        os.killpg(group, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def mcp_path(request: TurnRequest) -> str:
    return os.path.join(request.run_dir, "mcp.json")


def _write_private(path: str, text: str) -> None:
    descriptor = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)


def _private_file(path: str) -> Any:
    return os.fdopen(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "wb")


def _tail(path: str, max_bytes: int) -> str:
    with open(path, "rb") as handle:
        handle.seek(max(0, os.fstat(handle.fileno()).st_size - max_bytes))
        return handle.read().decode("utf-8", "replace").strip()


def result_in(path: str) -> Optional[Dict[str, Any]]:
    """The result object in a session's stream: its last message, or None."""
    result = None
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                message = _message(line)
                if message is not None and message.get("type") == "result":
                    result = message
    except OSError:
        return None
    return result


def _message(line: str) -> Optional[Dict[str, Any]]:
    try:
        message = json_lines.loads(line)
    except ValueError:
        return None
    return message if isinstance(message, dict) else None


def servers_at_start(path: str) -> Tuple[bool, Any]:
    """(whether the session said what it started with, its servers): its first message."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                message = _message(line)
                if message is not None and message.get("type") == "system" and message.get("subtype") == "init":
                    return True, message.get("mcp_servers")
    except OSError:
        pass
    return False, None


class HeadlessClaudeRunner(ClaudeRunner):
    def __init__(self, claude_bin: str, environment: Dict[str, str], tools: List[str], poll_seconds: float,
                 kill_grace_seconds: float, *, notes: Optional[NotesServer],
                 proof: Optional[IsolationProof], cache_variables: Mapping[str, str],
                 sweep_rounds: int = 10, completion: str = ""):
        """`environment` is the agent's own (`config.session_environment`). `proof` has no default: whoever
        makes a runner says whether this machine is asked to prove itself. None means that it is not, which
        is right only for the check itself."""
        self._notes = notes
        self._completion = completion
        self.proof = proof
        self._cache_variables = cache_variables
        self._sweep_rounds = sweep_rounds
        self._claude_bin = claude_bin
        self._environment = environment
        self._tools = tools
        self._poll_seconds = poll_seconds
        self._kill_grace_seconds = kill_grace_seconds

    def arguments(self, request: TurnRequest, guidance: str = "") -> List[str]:
        """`guidance` is what the session is told of the notes server, when it has one."""
        # Never --bare: it skips hooks, and the hooks are part of the isolation.
        session = ["--resume", request.session_id] if request.resume else ["--session-id", request.session_id]
        added = self._added(request, guidance)
        return [self._claude_bin, "-p", "--output-format", "stream-json", "--verbose", "--model", request.model] + session + [
            "--settings", request.settings_path, "--setting-sources", "", "--strict-mcp-config",
            "--mcp-config", mcp_path(request), "--permission-mode", "dontAsk", "--tools", ",".join(self._tools if request.tools is None else request.tools),
            "--disable-slash-commands",
        ] + (["--max-budget-usd", "%g" % request.max_budget_usd] if request.max_budget_usd is not None else []) + (["--system-prompt", request.system_prompt] if request.system_prompt is not None else []) + (
            ["--json-schema", json.dumps(request.json_schema)] if request.json_schema is not None else []) \
            + (["--append-system-prompt", added] if added else [])

    def _added(self, request: TurnRequest, guidance: str) -> str:
        # A session with a system prompt of its own has a fixed text: it gets these words in its user turn.
        completion = self._completion if request.json_schema is not None and request.system_prompt is None else ""
        return "\n\n".join(part for part in (request.append_system_prompt, completion, guidance) if part)

    def appended_prompt(self, request: TurnRequest) -> str:
        servers = self._notes.for_session()[0]["mcpServers"] if self._notes else {}
        return self._added(request, self._notes.guidance if servers else "")

    def run_turn(self, request: TurnRequest, stop_requested: threading.Event) -> TurnResult:
        self.leave_if_abandoned()
        if self.proof is not None:
            problem = self.proof.problem()
            if problem:
                return self._refused(request, isolation_problem=problem)
        # Both clocks: one for how long it took, which must not count a laptop's sleep, and the one
        # that the start of a process is told in.
        began, since = time.monotonic(), platforms.clock_now()
        timed_out = stopped = False
        exit_code: Optional[int] = None
        servers, notes_problem = self._notes.for_session() if self._notes else ({"mcpServers": {}}, None)
        _write_private(mcp_path(request), json.dumps(servers))
        guidance = self._notes.guidance if servers["mcpServers"] else ""
        environment = self._environment
        if request.tools is None:  # it has a shell, and may install what the project needs
            caches.make(request.cwd)
            environment = dict(environment, **caches.environment(request.cwd, self._cache_variables))
        with open(request.turn_file("prompt"), "rb") as prompt, \
                _private_file(request.turn_file("stream")) as result_file, \
                _private_file(request.turn_file("err")) as errors:
            try:
                process = subprocess.Popen(self.arguments(request, guidance), cwd=request.cwd, stdin=prompt,
                                           stdout=result_file, stderr=errors, env=environment,
                                           start_new_session=True)
            except OSError as error:
                errors.write(("could not run claude: %s\n" % error).encode())
                exit_code = 127
                process = None
            if process is not None:
                try:
                    processes.record_turn(request.turn_file("process"), process.pid, request.cwd, since)
                    while True:
                        try:
                            exit_code = process.wait(timeout=self._poll_seconds)
                            break
                        except subprocess.TimeoutExpired:
                            pass
                        self.leave_if_abandoned()
                        if stop_requested.is_set():
                            stopped = True
                            break
                        if time.monotonic() - began >= request.timeout_seconds:
                            timed_out = True
                            break
                finally:
                    # Always: a killed turn, an interrupted worker, or children a finished
                    # turn left behind in its group.
                    kill_process_group(process, self._kill_grace_seconds)
                    if process.poll() is None:
                        process.wait()
                if timed_out or stopped:
                    exit_code = None
        leftovers: List[Dict[str, Any]] = []
        sweep_error = None
        try:
            leftovers = processes.sweep(request.cwd, since, self._sweep_rounds)
            processes.mark_ended(request.turn_file("process"))
        except processes.ProcessToolError as error:
            sweep_error = str(error)  # the record stays open: the next start of the worker looks again
        with open(request.turn_file("exit"), "w") as exit_file:
            exit_file.write("killed\n" if exit_code is None else "%d\n" % exit_code)
        if servers["mcpServers"]:
            said, had = servers_at_start(request.turn_file("stream"))  # before it is reduced to its result
            notes_problem = self._notes.state_in(had) if said else None
        result = self._keep_result(request)
        if result is not None and (result.get("api_error_status") == 429
                                   or result.get("api_error_type") == "rate_limit_error"):
            self.limited_at = self.refused_at = time.time()
        elif again.why_it_ended(result)[0] == "login_failed":
            self.refused_at = time.time()
        return TurnResult(exit_code, result, timed_out, stopped, time.monotonic() - began,
                          leftover_processes=leftovers, sweep_error=sweep_error, notes_problem=notes_problem,
                          error_text=_tail(request.turn_file("err"), _ERROR_TEXT_MAX))

    @staticmethod
    def _refused(request: TurnRequest, **problem: str) -> TurnResult:
        """Nothing was started. The one keyword says why."""
        _write_private(request.turn_file("err"), "\n".join(problem.values()) + "\n")
        _write_private(request.turn_file("exit"), "refused\n")
        return TurnResult(None, None, False, False, 0.0, **problem)

    @staticmethod
    def _keep_result(request: TurnRequest) -> Optional[Dict[str, Any]]:
        """The result alone is kept, as `turn-N.json`: the transcript has the rest of the stream."""
        result = result_in(request.turn_file("stream"))
        _write_private(request.turn_file("json"), json.dumps(result) if result is not None else "")
        os.unlink(request.turn_file("stream"))
        return result
