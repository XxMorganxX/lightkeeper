"""Answers the owner's questions about a ticket or a project (SPEC, Discussions), one at a time, on a thread
of its own so that a question never waits for a coding run.

Each question is one turn of a read-only session in a copy of the repo. The session and its copy are kept
between turns while the service says so, and a turn resumes them. When either is gone a new session starts
from a fresh copy and is given what was said so far. Prompts are in discussions.json.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

from . import json_lines, read_only_session, run_settings, snapshot
from .git_workspace import GitError
from .run_folder import RunFolder
from .service_client import ServiceError, ServiceUnreachable
from .task_lake import fit
from .transcripts import find_transcript

log = logging.getLogger("lightkeeper.worker")

TURN_ID = re.compile(r"^dt_[0-9a-f]{12}$")
COPY_PREFIX = "discussion-"
ANSWERED, FAILED = "answered", "failed"
NOTE_MAX, DOING_MAX = 500, 200
TAIL_BYTES = 65536


class TurnLost(Exception):
    """The owner stopped it, or its lease ran out."""


def _one_line(text: Any, limit: int = NOTE_MAX) -> str:
    return " ".join(str(text).split())[:limit]


def _as_data(text: str) -> str:
    """Nothing in the ticket may close the block it sits in."""
    return text.replace("</ticket>", "")


def last_step(path: Optional[str], cwd: str, words: Dict[str, str]) -> Optional[str]:
    """What the session did last, from its transcript: the file it read or what it searched for."""
    if path is None:
        return None
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - TAIL_BYTES))
            lines = json_lines.lines(handle.read().decode("utf-8", errors="replace"))
    except OSError:
        return None
    for line in reversed(lines):
        try:
            content = json_lines.loads(line)["message"]["content"]
            calls = [part for part in content if part.get("type") == "tool_use"]
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        for call in reversed(calls):
            given = call.get("input") if isinstance(call.get("input"), dict) else {}
            if call.get("name") == "Read" and given.get("file_path"):
                what = os.path.relpath(str(given["file_path"]), cwd)
                return _one_line(words["reading"].format(what=what), DOING_MAX)
            if call.get("name") in ("Grep", "Glob") and given.get("pattern"):
                return _one_line(words["searching"].format(what=given["pattern"]), DOING_MAX)
    return None


class DiscussionTurns:
    def __init__(self, worker: Any):
        self.worker = worker
        self.config = worker.config
        self.settings = worker.config["discussions"]
        self.words = self.settings["words"]
        self._unreachable = False
        self.at_work = False  # a worker that finishes waits for the turn under way

    # --- the lane -------------------------------------------------------------------------

    def start(self, stopping: threading.Event) -> None:
        threading.Thread(target=self._run, args=(stopping,), daemon=True, name="discussions").start()

    def _run(self, stopping: threading.Event) -> None:
        while not stopping.is_set():
            worked, self.at_work = False, True
            try:
                if stopping.is_set():
                    return
                if self.worker._recovered and self.worker.blocked is None:
                    worked = self.run_one()
            except Exception:  # noqa: BLE001 - one odd turn must not end the lane
                log.exception("a discussion's turn failed")
            finally:
                self.at_work = False
            if not worked:
                stopping.wait(self.settings["poll_seconds"])

    def run_one(self) -> bool:
        """Ask for one turn and answer it. True when there was one."""
        try:
            answer = self.worker.client.claim_discussion_turn()
        except (ServiceError, ServiceUnreachable) as error:
            # Asked every few seconds: said once, not each time. 404 is a service from before discussions.
            if not self._unreachable and getattr(error, "status", None) != 404:
                log.warning("discussion claim failed: %s", error)
            self._unreachable = True
            return False
        self._unreachable = False
        self._remove_copies(answer.get("keep") or [])
        turn = answer.get("turn")
        if not isinstance(turn, dict) or not TURN_ID.match(str(turn.get("id"))):
            return False
        try:
            self._answer(turn)
        except TurnLost:
            log.info("discussion turn %s is over", turn["id"])
        except (ServiceError, ServiceUnreachable) as error:
            log.warning("could not finish discussion turn %s: %s", turn["id"], error)
        self.worker.flush()
        return True

    def _holder(self, n: Any) -> str:
        return os.path.join(self.worker.machine.worktrees_dir, "%s%d" % (COPY_PREFIX, int(n)))

    def _remove_copies(self, keep: Sequence[int]) -> None:
        root, kept = self.worker.machine.worktrees_dir, {"%s%d" % (COPY_PREFIX, int(n)) for n in keep}
        try:
            names = [name for name in os.listdir(root) if name.startswith(COPY_PREFIX) and name not in kept]
        except OSError:
            return
        for name in names:
            shutil.rmtree(os.path.join(root, name), ignore_errors=True)

    # --- one turn -------------------------------------------------------------------------

    def _answer(self, turn: Dict[str, Any]) -> None:
        folder = RunFolder(os.path.join(self.worker.state_dir, "runs", turn["id"]))
        body: Dict[str, Any] = {"outcome": FAILED, "note": None, "answer": None, "details": [], "session_id": None,
                                "resumed": None, "read_sha": None, "generator": self._generator(turn),
                                "cost_usd": None, "duration_ms": None}
        stop, done, at = threading.Event(), threading.Event(), {"session": None, "cwd": None}
        renewing = threading.Thread(target=self._renew, args=(turn["id"], at, stop, done), daemon=True, name="discussion-lease")
        renewing.start()
        try:
            cwd, prompt, session_id, sha = self._prepare(turn)
            resumed = session_id is not None
            session_id = session_id or str(uuid.uuid4())
            at.update(session=session_id, cwd=cwd)
            body.update(session_id=session_id, resumed=resumed, read_sha=sha)
            timeout = self.settings["timeout_seconds"]
            ran = read_only_session.run(self.worker, read_only_session.Session(
                run_id=turn["id"], session_id=session_id, cwd=cwd, prompt=prompt, model=turn["model"],
                system=self.settings["system"], schema=self.settings["schema"], timeout_seconds=timeout,
                step="discussion", repo=turn["discussion"]["repo"], resume=resumed), folder, stop)
            result = ran.result or {}
            body["cost_usd"], body["duration_ms"] = result.get("total_cost_usd"), result.get("duration_ms")
            if not stop.is_set():
                body["note"] = read_only_session.failure(self.worker, ran, folder, timeout)
                said = result.get("structured_output")
                if body["note"] is None and not isinstance(said, dict):
                    body["note"] = str(self.worker.note("no_result"))
                if body["note"] is None:
                    said = fit(said, self.settings["schema"])
                    body.update(outcome=ANSWERED, answer=said["answer"], details=[text for text in said["details"] if text])
        except (snapshot.SnapshotError, GitError, ValueError, KeyError, OSError, run_settings.SettingsError) as error:
            body.update(outcome=FAILED, note=str(error) or type(error).__name__)
        finally:
            done.set()
            renewing.join()
            self.worker.flush()  # the session's own events land before the service's record of it
            self._upload_transcript(turn["id"], body["session_id"])
        if stop.is_set():
            raise TurnLost()
        if body["note"] is not None:
            body["note"] = _one_line(body["note"])
        try:
            self._send(lambda: self.worker.client.finish_discussion_turn(turn["id"], body))
        except ServiceError as error:
            if error.status != 400:
                raise
            note = _one_line(self.words["not_stored"].format(reason=error.message))
            self._send(lambda: self.worker.client.finish_discussion_turn(
                turn["id"], dict(body, outcome=FAILED, note=note, answer=None, details=[])))

    def _renew(self, turn_id: str, at: Dict[str, Any], stop: threading.Event, done: threading.Event) -> None:
        """Keeps the lease and says what the session is reading. A refusal ends the turn."""
        while not done.wait(self.settings["renew_seconds"]):
            path = self._transcript(at["session"]) if at["session"] else None
            try:
                self.worker.client.renew_discussion_turn(turn_id, last_step(path, at["cwd"], self.words) if path else None)
            except ServiceError as error:
                if error.status in (401, 403, 404, 409):
                    stop.set()
                    return
            except ServiceUnreachable:
                pass  # the lease outlasts a short gap

    def _generator(self, turn: Dict[str, Any]) -> Dict[str, Any]:
        words = json.dumps([self.settings[key] for key in ("system", "first", "next", "words", "schema")]
                           + [self.config["completion_prompt"], self.config["learnings"]], sort_keys=True)
        return {"model": turn["model"], "prompt_sha256": hashlib.sha256(words.encode("utf-8")).hexdigest(),
                "commit": self.worker.started_checkout["commit"]}

    # --- what the session is given ----------------------------------------------------------

    def _prepare(self, turn: Dict[str, Any]) -> Tuple[str, str, Optional[str], Optional[str]]:
        """(the session's folder, its prompt, the session to resume or None, the commit it reads)."""
        talk = turn["discussion"]
        holder = self._holder(talk["n"])
        note = os.path.join(holder, "copy.json")  # beside the copy, where the session cannot see it
        if turn["session_id"] and self._transcript(turn["session_id"]):
            try:
                with open(note, encoding="utf-8") as handle:
                    copy = json.load(handle)
                if os.path.isdir(copy["cwd"]):
                    changed = self.words["changed"].format(about=_as_data(turn["about"])) if turn["about_changed"] else ""
                    return copy["cwd"], self.settings["next"].format(changed=changed, question=turn["question"]), \
                        turn["session_id"], copy["sha"]
            except (OSError, ValueError, KeyError):
                pass  # a copy half removed is no copy
        shutil.rmtree(holder, ignore_errors=True)
        os.makedirs(holder, mode=0o700)
        cwd, sha, place = self._copy(turn, os.path.realpath(holder))
        with open(note, "w", encoding="utf-8") as handle:
            json.dump({"cwd": cwd, "sha": sha}, handle)
        return cwd, self._first(turn, place), None, sha

    def _copy(self, turn: Dict[str, Any], holder: str) -> Tuple[str, Optional[str], str]:
        repo = turn["discussion"]["repo"]
        if not turn["discussion"]["held"]:
            empty = os.path.join(holder, "empty")
            os.mkdir(empty, 0o700)
            return empty, None, self.words["no_code"].format(repo=repo) if repo else self.words["no_repo"]
        project = snapshot.held_project(repo, self.worker.git, self.worker.repos, self.config)
        target = os.path.join(holder, project.name)
        copied = snapshot.copy_project(project, target, self.worker.git, self.config)
        self.worker.record("worker.discussion_copied", turn["id"], repo=repo, sha=project.sha, **copied._asdict())
        return target, project.sha, self.words["copy"].format(folder=target, repo=repo, sha=project.sha[:12], **copied._asdict())

    def _first(self, turn: Dict[str, Any], place: str) -> str:
        words, talk, about = self.words, turn["discussion"], _as_data(turn["about"])
        shown = words["nothing_open"] if not about.strip() else \
            words[talk["kind"] if talk["kind"] in ("project", "plan") else "ticket"].format(title=_one_line(talk["title"]), about=about)
        known = "\n".join(words["known_line"].format(**entry) for entry in turn["known"])
        history = "\n\n".join(words["history_line"].format(**entry) for entry in turn["history"])
        return self.settings["first"].format(
            place=place, about=shown, known=words["known"].format(lines=known) if known else "",
            history=words["history"].format(lines=history) if history else "", question=turn["question"])

    # --- sending ----------------------------------------------------------------------------

    def _transcript(self, session_id: Optional[str]) -> Optional[str]:
        return find_transcript(os.path.expanduser(self.config["claude_projects_dir"]), session_id or "", [])

    def _send(self, call: Callable[[], Any]) -> Any:
        """Tried again while the service is unreachable. A turn that is over is not an error to report."""
        for attempt in range(self.config["report_retry_attempts"]):
            if attempt:
                time.sleep(self.config["report_retry_seconds"])
            try:
                return call()
            except ServiceUnreachable as error:
                unreachable = error
            except ServiceError as error:
                if error.status == 409 and error.code == "discussion_turn_over":
                    raise TurnLost()
                raise
        raise unreachable

    def _upload_transcript(self, turn_id: str, session_id: Optional[str]) -> None:
        path = self._transcript(session_id)
        if path is None:
            return
        try:
            with open(path, "rb") as handle:
                data = handle.read()
            self._send(lambda: self.worker.client.put_discussion_transcript(turn_id, data))
        except (OSError, ServiceError, ServiceUnreachable, TurnLost) as error:
            self.worker.record("worker.error", turn_id, step="transcript", reason=str(error), session_id=session_id)
