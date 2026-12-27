"""The one door to Codex (SPEC, Films): is this machine signed in to a subscription, and one
headless question at a time, answered as JSON.

Codex runs inside `codex.sb`, which macOS enforces: it can start no program and read nothing of
the owner's, whatever its prompt talks it into. This never reads its credentials.
"""

from __future__ import annotations

import json
import logging
import os
import select
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from . import json_lines
from .claude_logins import WINDOWS_MAX, one_line
from .claude_runner import kill_process_group

log = logging.getLogger("lightkeeper.worker")

PROFILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "codex.sb")
READY = "ready"
WINDOW_NAMES = {300: "five_hour", 10080: "seven_day"}


class CodexUnavailable(Exception):
    """There is no Codex to ask here, now. Skip what it was for."""


class CodexFailed(Exception):
    """Codex was asked and gave no usable answer."""


def _dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _events(output: str) -> List[Dict[str, Any]]:
    found = []
    for line in json_lines.lines(output):
        try:
            found.append(_dict(json.loads(line)))
        except ValueError:
            pass
    return found


def _number(value: Any) -> Optional[float]:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


def windows_from(limits: Mapping[str, Any]) -> List[Dict[str, Any]]:
    found = []
    for window in (_dict(limits.get("primary")), _dict(limits.get("secondary"))):
        used, minutes = _number(window.get("usedPercent")), window.get("windowDurationMins")
        if used is not None:
            found.append({"name": WINDOW_NAMES.get(minutes) or "%s minutes" % (minutes or "unknown"),
                          "used": used / 100, "resets_at": _number(window.get("resetsAt")), "status": None})
    return found[:WINDOWS_MAX]


def login_from(account: Optional[Mapping[str, Any]], limits: Optional[Mapping[str, Any]],
               models: Optional[Mapping[str, Any]], model: str) -> Dict[str, Any]:
    """The login in the answers to `account/read`, `account/rateLimits/read` and `model/list`; None
    is no answer. An older Codex signs in and then refuses a newer `model`."""
    login: Dict[str, Any] = {"windows": []}
    if account is None:
        return dict(login, state="unknown")
    if "error" in account:
        return dict(login, state=_failure(account))
    who = _dict(_dict(account.get("result")).get("account"))
    if not who:
        return dict(login, state="signed_out")
    login.update(email=one_line(who.get("email")), plan=one_line(who.get("planType")), method=one_line(who.get("type")))
    if who.get("type") != "chatgpt":
        return dict(login, state="no_subscription")
    if limits is None:
        return dict(login, state="unknown")
    if "error" in limits:
        return dict(login, state=_failure(limits))
    result = _dict(limits.get("result"))
    plan = _dict(result.get("rateLimits"))
    login["windows"] = windows_from(plan)
    refused = (result.get("ordinaryUsageAllowed") is False or plan.get("rateLimitReachedType")
               or plan.get("spendControlReached") is True)
    if refused:
        return dict(login, state="limited")
    if models is None or "error" in models:
        return dict(login, state="unknown" if models is None else _failure(models))
    offered = _dict(models.get("result")).get("data")
    if not isinstance(offered, list) or model not in [_dict(one).get("model") for one in offered]:
        return dict(login, state="no_model")
    return dict(login, state=READY)


def _failure(answer: Mapping[str, Any]) -> str:
    """Observed with 0.167.1: a sign-in that has ended says 401, or that it cannot be refreshed."""
    message = str(_dict(answer.get("error")).get("message"))
    return "expired" if "401" in message or "sign in again" in message else "error"


class Codex:
    def __init__(self, codex_bin: str, environment: Mapping[str, str], cwd: str, settings: Mapping[str, Any],
                 home: Optional[str] = None, record: Optional[Callable[..., None]] = None):
        """`environment` is a run's, so no API key is in it. `record(kind, job_id, **detail)`
        takes the event of each call."""
        self._bin = codex_bin
        self._cwd = os.path.realpath(cwd)
        self._settings = settings
        self._user_home = os.path.realpath(environment.get("HOME") or os.path.expanduser("~"))
        self._home = os.path.realpath(os.path.expanduser(home or settings["home"]))
        self._environment = dict(environment, CODEX_HOME=self._home)
        self.record = record
        self._lock = threading.Lock()
        self._login: Optional[Dict[str, Any]] = None

    # --- the login ----------------------------------------------------------------------

    def read(self) -> Dict[str, Any]:
        """This machine's Codex login now, for the Machines page. Never raises."""
        with self._lock:
            return self._read()

    def _read(self) -> Dict[str, Any]:
        state = self._missing()
        login: Dict[str, Any] = {"state": state, "windows": []}
        if state is None:
            try:
                login = self._ask_login()
            except OSError as error:
                log.warning("could not ask codex about this machine: %s", type(error).__name__)
                login["state"] = "unknown"
        login["checked_at"] = time.time()
        self._login = login
        return dict(login)

    def _missing(self) -> Optional[str]:
        if not os.access(os.path.realpath(self._bin), os.X_OK):
            return "not_installed"
        if not os.access(self._settings["sandbox_bin"], os.X_OK):
            return "not_confined"
        return None

    def available(self) -> Tuple[bool, str]:
        """(True, "ready"), or False and why, in words. A recent reading is used again."""
        with self._lock:
            login = self._login
            if login is None or time.time() - login["checked_at"] > self._settings["login_fresh_seconds"]:
                login = self._read()
        state = login["state"]
        return state == READY, self._settings["reasons"].get(state, state)

    def _ask_login(self) -> Dict[str, Any]:
        calls = [{"id": 1, "method": "initialize",
                  "params": {"clientInfo": {"name": "lightkeeper", "version": "1"}}},
                 {"method": "initialized"},
                 {"id": 2, "method": "account/read", "params": {"refreshToken": False}},
                 {"id": 3, "method": "account/rateLimits/read"},
                 {"id": 4, "method": "model/list", "params": {"limit": 100}}]
        answers: Dict[Any, Dict[str, Any]] = {}
        work = self._work_folder()
        try:
            process = self._start(["app-server"], work, subprocess.DEVNULL)
            try:
                process.stdin.write("".join(json.dumps(call) + "\n" for call in calls).encode())
                process.stdin.flush()
                deadline, rest = time.time() + self._settings["login_timeout_seconds"], b""
                # It stays up for more questions, so the end is every answer, not end of file.
                while not {2, 3, 4} <= set(answers) and time.time() < deadline:
                    if not select.select([process.stdout], [], [], 0.2)[0]:
                        continue
                    chunk = os.read(process.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    *lines, rest = (rest + chunk).split(b"\n")
                    for event in _events(b"\n".join(lines).decode("utf-8", "replace")):
                        if "result" in event or "error" in event:
                            answers[event.get("id")] = event
            finally:
                self._end(process)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        login = login_from(answers.get(2), answers.get(3), answers.get(4), self._settings["model"])
        agent = str(_dict(_dict(answers.get(1)).get("result")).get("userAgent") or "")
        login["version"] = one_line(agent.partition("/")[2].partition(" ")[0])
        return login

    # --- one question -------------------------------------------------------------------

    def ask(self, prompt: str, schema: Mapping[str, Any], *, job_id: str, purpose: str = "film",
            stop: Optional[threading.Event] = None) -> Dict[str, Any]:
        """`job_id` is the job or scout run it is for: the trace takes no event without one.

        The answer, an object in the shape of `schema` as far as OpenAI holds the model to it:
        check it. Raises CodexUnavailable or CodexFailed, whose text can be shown."""
        started = time.time()
        detail = {"purpose": purpose, "model": self._settings["model"], "prompt_bytes": len(prompt.encode()),
                  "input_tokens": None, "output_tokens": None}
        outcome, reason = "failed", "interrupted"
        try:
            ready, reason = self.available()
            if not ready:
                outcome = "unavailable"
                raise CodexUnavailable(reason)
            try:
                answer = self._answer(prompt, schema, stop, detail)
            except CodexFailed as error:
                reason = str(error)
                with self._lock:
                    self._login = None  # a limit or an ended sign-in shows at the next look
                raise
            outcome, reason = "answered", ""
            return answer
        finally:
            if self.record is not None:
                self.record("worker.codex_called", job_id, outcome=outcome, reason=reason,
                            seconds=round(time.time() - started, 1), **detail)

    def _answer(self, prompt: str, schema: Mapping[str, Any], stop: Optional[threading.Event],
                detail: Dict[str, Any]) -> Dict[str, Any]:
        reasons = self._settings["reasons"]
        work = self._work_folder()
        try:
            for name, text in (("schema.json", json.dumps(schema)), ("prompt", prompt)):
                with open(os.path.join(work, name), "w", encoding="utf-8") as handle:
                    handle.write(text)
            arguments = ["exec", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check",
                         "--sandbox", "read-only", "--json", "--model", self._settings["model"],
                         "-c", "model_reasoning_effort=%s" % json.dumps(self._settings["effort"]),
                         "-c", 'web_search="disabled"', "--output-schema", os.path.join(work, "schema.json"), "-"]
            with open(os.path.join(work, "prompt"), "rb") as given, open(os.path.join(work, "out"), "w+b") as output:
                try:
                    process = self._start(arguments, work, output, given)
                except OSError as error:
                    raise CodexFailed("%s: %s" % (reasons["not_started"], type(error).__name__))
                try:
                    deadline = time.time() + self._settings["call_timeout_seconds"]
                    while process.poll() is None:
                        if stop is not None and stop.is_set():
                            raise CodexFailed(reasons["stopped"])
                        if time.time() >= deadline:
                            raise CodexFailed(reasons["timed_out"])
                        time.sleep(self._settings["poll_seconds"])
                finally:
                    self._end(process)
                output.seek(0)
                events = _events(output.read(self._settings["max_output_bytes"]).decode("utf-8", "replace"))
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return self._result(events, detail)

    def _result(self, events: List[Dict[str, Any]], detail: Dict[str, Any]) -> Dict[str, Any]:
        reasons = self._settings["reasons"]
        text = failure = None
        finished = False
        for event in events:
            item = _dict(event.get("item"))
            if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                text = item.get("text")
            elif event.get("type") == "turn.failed":
                failure = one_line(_dict(event.get("error")).get("message"))
            elif event.get("type") == "turn.completed":
                finished = True
                usage = _dict(event.get("usage"))
                detail.update(input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"))
        if not finished:
            raise CodexFailed("%s: %s" % (reasons["no_answer"], failure) if failure else reasons["no_answer"])
        try:
            answer = json.loads(text or "")
        except (TypeError, ValueError):
            answer = None
        if not isinstance(answer, dict):
            raise CodexFailed(reasons["not_json"])
        return answer

    # --- the process --------------------------------------------------------------------

    def _work_folder(self) -> str:
        return os.path.realpath(tempfile.mkdtemp(prefix="codex-", dir=self._cwd))

    def _start(self, arguments: List[str], work: str, output: Any, given: Any = subprocess.PIPE) -> subprocess.Popen:
        real = os.path.realpath(self._bin)
        command = [self._settings["sandbox_bin"]]
        for name, value in (("BIN", real), ("HOME", self._user_home), ("CODEX_HOME", self._home), ("WORK", work)):
            command += ["-D", "%s=%s" % (name, value)]
        command += ["-f", PROFILE, real] + arguments[:1]
        for feature in self._settings["features_off"]:
            # Not --disable: that refuses a name this version of Codex does not have.
            command += ["-c", "features.%s=false" % feature]
        # app-server answers on stdout as it goes; exec's goes to a file, so a full pipe cannot hang it.
        login = output is subprocess.DEVNULL
        return subprocess.Popen(command + arguments[1:], stdin=given, stdout=subprocess.PIPE if login else output,
                                stderr=subprocess.DEVNULL, cwd=work, env=dict(self._environment, TMPDIR=work),
                                start_new_session=True)

    def _end(self, process: subprocess.Popen) -> None:
        kill_process_group(process, self._settings["kill_grace_seconds"])
        if process.poll() is None:
            process.wait()
        for pipe in (process.stdin, process.stdout):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
