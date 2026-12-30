"""Does the reading for Task Lake (SPEC, Task Lake): sorting one, researching a change, surveying a
proposal.

Each run is one read-only session. Sorting gets the dump and an empty folder; the others get copies of
the repos they are about, made as a scout's are. What the session answers is cut to size, its
quotes are looked up in the copy, and the service checks the rest. Prompts and answer shapes are in
task_lake.json; their hash goes with every answer, so a decision of the owner's can be traced to the
words that led to it.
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
from typing import Any, Callable, Dict, List, Sequence, Tuple

from . import read_only_session, run_settings
from . import snapshot
from .git_workspace import GitError
from .run_folder import RunFolder
from .service_client import ServiceError, ServiceUnreachable

log = logging.getLogger("lightkeeper.worker")

RUN_ID_PATTERN = re.compile(r"^br_[0-9a-f]{12}$")
COPY_PREFIX = "task-lake-"
DONE, FAILED = "done", "failed"
SORT, RESEARCH, SURVEY = "sort", "research", "survey"
STAGES = (SORT, RESEARCH, SURVEY)
NOTE_MAX = 500


class RunLost(Exception):
    """The run is no longer this machine's: its lease ran out."""


class _Lease:
    """What the lease renewer needs of the client, for a brain dump's run in a job's place."""

    def __init__(self, client: Any):
        self._client = client

    def heartbeat(self, repos: List[str]) -> Any:
        return self._client.heartbeat(repos)

    def renew(self, run_id: str) -> Any:
        return self._client.renew_dump_run(run_id)


def _one_line(text: Any) -> str:
    return " ".join(str(text).split())[:NOTE_MAX]


def fit(value: Any, shape: Dict[str, Any]) -> Any:
    """The answer cut to the sizes its shape allows: a long sentence is no reason to lose the run."""
    if shape["type"] == "string" and isinstance(value, str):
        return value.strip()[: shape.get("maxLength")]
    if shape["type"] == "array" and isinstance(value, list):
        return [fit(item, shape["items"]) for item in value[: shape.get("maxItems")]]
    if shape["type"] == "object" and isinstance(value, dict):
        return {key: fit(value[key], inner) for key, inner in shape["properties"].items() if key in value}
    return value


class TaskLakeRuns:
    def __init__(self, worker: Any, renewer_class: Callable[..., Any]):
        self.worker = worker
        self.config = worker.config
        self.settings = worker.config["task_lake"]
        self._renewer_class = renewer_class

    def run_one(self, held: Sequence[str]) -> bool:
        """Ask for one run and do it. True when there was one."""
        self._remove_leftovers()
        try:
            answer = self.worker.client.claim_dump_run()
        except ServiceError as error:
            if error.status != 404:  # a service from before Task Lake
                log.warning("Task Lake claim failed: %s", error)
            return False
        except ServiceUnreachable as error:
            log.warning("Task Lake claim failed: %s", error)
            return False
        run = answer.get("run")
        if not isinstance(run, dict) or not RUN_ID_PATTERN.match(str(run.get("id"))) or run.get("stage") not in STAGES:
            return False
        with self.worker.working_on(run["id"]):
            self._run(run, held)
        self._remove_leftovers()
        return True

    def _run(self, run: Dict[str, Any], held: Sequence[str]) -> None:
        stop = threading.Event()
        renewer = self._renewer_class(_Lease(self.worker.client), run["id"], self.config["lease_renew_seconds"], stop,
                                      heartbeat_repos=held, on_tick=self.worker.flush)
        renewer.start()
        try:
            self._work(run, stop)
        except RunLost:
            log.warning("brain dump run %s is no longer this machine's", run["id"])
        except (ServiceError, ServiceUnreachable) as error:
            log.warning("could not finish brain dump run %s: %s", run["id"], error)
        finally:
            renewer.halt()
        self.worker.flush()

    def _work(self, run: Dict[str, Any], stop: threading.Event) -> None:
        session_id = str(uuid.uuid4())
        body: Dict[str, Any] = {"outcome": FAILED, "note": None, "result": None, "session_id": session_id,
                                "generator": self._generator(run), "cost_usd": None, "duration_ms": None}
        holder = os.path.join(self.worker.machine.worktrees_dir, COPY_PREFIX + run["id"])
        folder = RunFolder(os.path.join(self.worker.state_dir, "runs", run["id"]))
        timeout = self.settings["timeout_seconds"][run["stage"]]
        try:
            os.makedirs(self.worker.machine.worktrees_dir, exist_ok=True)
            os.mkdir(holder, 0o700)
            cwd, prompt, read = self._prepare(run, os.path.realpath(holder))
            turn = read_only_session.run(self.worker, read_only_session.Session(
                run_id=run["id"], session_id=session_id, cwd=cwd, prompt=prompt, model=run["model"],
                system=self.settings["system"][run["stage"]], schema=self.settings["schema"][run["stage"]],
                timeout_seconds=timeout, step="task_lake_" + run["stage"], repo=(run.get("idea") or {}).get("repo")), folder, stop)
            if stop.is_set():
                raise RunLost()
            result = turn.result or {}
            body["cost_usd"], body["duration_ms"] = result.get("total_cost_usd"), result.get("duration_ms")
            body["note"] = read_only_session.failure(self.worker, turn, folder, timeout)
            answer = result.get("structured_output")
            if body["note"] is None and not isinstance(answer, dict):
                body["note"] = str(self.worker.note("no_result"))
            if body["note"] is None:
                body.update(outcome=DONE, result=self._checked(run["stage"], answer, cwd, read))
        except (snapshot.SnapshotError, GitError, ValueError, OSError, run_settings.SettingsError) as error:
            body["note"] = str(error) or type(error).__name__
        finally:
            shutil.rmtree(holder, ignore_errors=True)
            self.worker.flush()  # the session's own events land before the service's record of it
            self._upload_transcript(run["id"], folder, session_id)
        if body["note"] is not None:
            body["note"] = _one_line(body["note"])
        try:
            self._send(lambda: self.worker.client.finish_dump_run(run["id"], body))
        except ServiceError as error:
            if error.status != 400:
                raise
            note = _one_line(self.settings["words"]["not_stored"].format(reason=error.message))
            self._send(lambda: self.worker.client.finish_dump_run(run["id"], dict(body, outcome=FAILED, note=note, result=None)))

    def _generator(self, run: Dict[str, Any]) -> Dict[str, Any]:
        stage = run["stage"]
        words = json.dumps([self.settings["system"][stage], self.config["completion_prompt"], self.config["learnings"],
                            self.settings["order"][stage], self.settings["schema"][stage]],
                           sort_keys=True)
        return {"model": run["model"], "prompt_sha256": hashlib.sha256(words.encode("utf-8")).hexdigest(),
                "commit": self.worker.started_checkout["commit"]}

    # --- what the session is given --------------------------------------------------------

    def _listed(self, lines: Sequence[str]) -> str:
        return "\n".join(lines) or self.settings["words"]["none"]

    def _copy(self, run: Dict[str, Any], repo: str, holder: str) -> Tuple[str, Any, Any]:
        project = snapshot.held_project(repo, self.worker.git, self.worker.repos, self.config)
        target = os.path.join(holder, project.name)
        if os.path.exists(target):  # two owners' repos of one name
            target = os.path.join(holder, repo.replace("/", "--"))
        copied = snapshot.copy_project(project, target, self.worker.git, self.config)
        self.worker.record("worker.task_lake_copied", run["id"], repo=repo, sha=project.sha, **copied._asdict())
        return target, project, copied

    def _prepare(self, run: Dict[str, Any], holder: str) -> Tuple[str, str, List[Dict[str, str]]]:
        """(the session's folder, its prompt, the repos and commits it can read)."""
        words, order = self.settings["words"], self.settings["order"][run["stage"]]
        repos = self._listed(["- " + repo for repo in run["repos"]])
        if run["stage"] == SORT:
            # Nothing in the dump may close the block it sits in.
            text = run["dump"]["text"].replace("</brain_dump>", "")
            decided = self._listed([words["decided"].format(**idea) for idea in run["dump"].get("decided", [])])
            return holder, order.format(repos=repos, decided=decided, title=json.dumps(run["dump"]["title"], ensure_ascii=False), text=text), []
        idea = run["idea"]
        given = {"title": idea["title"], "ask": idea["ask"], "repos": repos,
                 "said": self._listed(["> " + _one_line(quote) for quote in idea["said"]]),
                 "known": self._listed([words["known"].format(**entry) for entry in run["known"]])}
        if run["stage"] == RESEARCH:
            target, project, copied = self._copy(run, idea["repo"], holder)
            return target, order.format(folder=target, repo=idea["repo"], sha=project.sha[:12],
                                        left_out=words["left_out"].format(**copied._asdict()), **given), \
                [{"repo": idea["repo"], "sha": project.sha}]
        read, lines = [], []
        for repo in ([idea["repo"]] if idea["repo"] else []) + list(idea["related"]):
            if self.worker.repos.spelled(repo) is None:
                lines.append(words["not_here"].format(repo=repo))
                continue
            target, project, _ = self._copy(run, repo, holder)
            read.append({"repo": repo, "sha": project.sha})
            lines.append(words["project"].format(name=os.path.basename(target), repo=repo, sha=project.sha[:12]))
        return holder, order.format(folder=holder, projects="\n".join(lines) or words["no_projects"], **given), read

    # --- what it answered -----------------------------------------------------------------

    def _checked(self, stage: str, answer: Dict[str, Any], cwd: str, read: List[Dict[str, str]]) -> Dict[str, Any]:
        result = fit(answer, self.settings["schema"][stage])
        if stage == SORT:
            for idea in result["ideas"]:
                idea["repo"] = idea["repo"] or None
            return result
        evidence = []
        for entry in result["evidence"]:
            place = snapshot.locate_quote(cwd, entry["path"], entry["quote"], self.config["quote_min_chars"],
                                          self.config["copy_limits"]["file_max_bytes"])
            if place is not None:
                evidence.append(dict(entry, path=place[0], line=place[1]))
        result["evidence"] = evidence
        if stage == RESEARCH:
            return dict(result, sha=read[0]["sha"])
        for step in result["steps"]:
            step["repo"] = step["repo"] or None
        return dict(result, read=read)

    # --- sending --------------------------------------------------------------------------

    def _send(self, call: Callable[[], Any]) -> Any:
        """Tried again while the service is unreachable. A run that is over is not an error to report."""
        for attempt in range(self.config["report_retry_attempts"]):
            if attempt:
                time.sleep(self.config["report_retry_seconds"])
            try:
                return call()
            except ServiceUnreachable as error:
                unreachable = error
            except ServiceError as error:
                if error.status == 409 and error.code == "dump_run_over":
                    raise RunLost()
                raise
        raise unreachable

    def _upload_transcript(self, run_id: str, folder: RunFolder, session_id: str) -> None:
        path = self.worker._session_transcript(folder, session_id)
        if path is None:
            return
        try:
            with open(path, "rb") as handle:
                data = handle.read()
            self._send(lambda: self.worker.client.put_dump_transcript(run_id, data))
        except (OSError, ServiceError, ServiceUnreachable, RunLost) as error:
            self.worker.record("worker.error", run_id, step="transcript", reason=str(error), session_id=session_id)

    def _remove_leftovers(self) -> None:
        self.worker.at_work.remove_leftover_copies(self.worker.machine.worktrees_dir, COPY_PREFIX)
