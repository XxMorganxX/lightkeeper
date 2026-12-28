"""Runs a scout when the service gives one out (SPEC, Scouts).

One run: find the projects in the agent's folder and pick the most active (or the one an event was
in), tell the service, then look at each. With intentions that is one scout for each, at the same
time, and then a chooser that turns their findings into tasks; without, one session. Every
session reads a copy of its own. Quotes are checked here before anything is handed over. A critical
task gets a film (SPEC, Films). The lease is renewed all the while; a refused renewal means the run
was cancelled, so the sessions are killed and nothing more is reported.

The session runs under a research run's settings and hook policy (read, glob and grep, in its own
folder only). What differs is where the folder comes from and what the answer is for.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import films, read_only_session, run_settings
from . import snapshot
from .projects import find_projects
from .claude_runner import TurnResult
from .config import child_environment
from .git_workspace import GitError
from .run_folder import RunFolder
from .service_client import ServiceError, ServiceUnreachable

log = logging.getLogger("lightkeeper.worker")

RUN_ID_PATTERN = re.compile(r"^sr_[0-9a-f]{12}$")
COPY_PREFIX = "scout-"
DONE, FAILED = "done", "failed"
SCOUT, CHOOSER = "scout", "chooser"
CRITICAL = "critical"
SCOUT_TASK = "scout_task"


class RunLost(Exception):
    """The service said this run is no longer ours to work on (cancelled, or its lease ran out)."""


class _RunLease:
    """What the lease renewer needs of the client, for a scout run in a job's place."""

    def __init__(self, client: Any):
        self._client = client

    def heartbeat(self, repos: List[str]) -> Any:
        return self._client.heartbeat(repos)

    def renew(self, run_id: str) -> Any:
        return self._client.renew_scout_run(run_id)


def _one_line(text: Any, limit: int) -> str:
    return " ".join(str(text).split())[:limit]


class ScoutRuns:
    def __init__(self, worker: Any, renewer_class: Callable[..., Any]):
        self.worker = worker
        self.config = worker.config
        self._renewer_class = renewer_class
        self._heads: Dict[str, str] = {}
        self._heads_at: Optional[float] = None
        # The repos whose new commits a scout waits for. Only those are asked after.
        self._heads_for: List[str] = []
        # When this machine last looked through its code folders for projects.
        self._found_at: Optional[float] = None

    # --- one run --------------------------------------------------------------------------

    def run_one(self, held: Sequence[str]) -> bool:
        """Ask for a scout run and do it. True when there was one."""
        self.remove_leftover_copies()
        found = self._find_projects(held)
        try:
            answer = self.worker.client.claim_scout_run(self._branch_heads(), found)
        except ServiceError as error:
            # A service from before scouts has no such call: nothing to do, nothing wrong.
            if error.status != 404:
                log.warning("scout claim failed: %s", error)
            return False
        except ServiceUnreachable as error:
            log.warning("scout claim failed: %s", error)
            return False
        if found is not None:
            self._found_at = time.monotonic()  # only once the service has it
        self._watch(answer.get("heads_for") or [])
        run = answer.get("run")
        if not isinstance(run, dict) or not RUN_ID_PATTERN.match(str(run.get("id"))):
            return False
        with self.worker.working_on(run["id"]):
            self._run(run, held)
        self.remove_leftover_copies()
        return True

    def _run(self, run: Dict[str, Any], held: Sequence[str]) -> None:
        stop = threading.Event()
        renewer = self._renewer_class(_RunLease(self.worker.client), run["id"], self.config["lease_renew_seconds"],
                                      stop, heartbeat_repos=held, on_tick=self.worker.flush)
        renewer.start()
        try:
            outcome, note = self._work(run, stop)
        except RunLost:
            return
        except Exception as error:  # noqa: BLE001 - one run must never take the worker down
            log.exception("scout run %s failed inside the worker", run["id"])
            outcome, note = FAILED, "%s: %s" % (type(error).__name__, error)
        finally:
            renewer.halt()
        self.worker.flush()
        try:
            self._send(lambda: self.worker.client.finish_scout_run(run["id"], outcome,
                                                                   _one_line(note, 500) if note else None))
        except (ServiceError, ServiceUnreachable, RunLost) as error:
            log.warning("could not finish scout run %s: %s", run["id"], error)

    def _watch(self, repos: List[str]) -> None:
        if set(repos) - set(self._heads_for):
            self._heads_at = None  # one that nobody asked after so far
        self._heads_for = repos
        self._heads = {repo: sha for repo, sha in self._heads.items() if repo in repos}

    def _branch_heads(self) -> Dict[str, str]:
        """Where the default branch is of each repo that a scout watches for commits, so the service can tell a new
        one. Asked every `scout_heads_seconds`, with one call each that fetches nothing; one that cannot be
        read keeps its last."""
        now = time.monotonic()
        if self._heads_at is None or now - self._heads_at >= self.config["scout_heads_seconds"]:
            self._heads_at = now
            for repo in self._heads_for:
                try:
                    self._heads[repo] = self.worker.git.default_head(self.worker.repos.folder(repo))
                except (GitError, ValueError, OSError) as error:
                    log.warning("could not read the default branch of %s: %s", repo, error)
        return dict(self._heads)

    def _folders(self) -> Sequence[str]:
        """The folders of this machine that may be looked in."""
        own = self.worker.machine.folders
        return self.config["folders"] if own is None else own

    def _folder_here(self, path: str) -> str:
        return snapshot.resolve_folder(path, self._folders(), self.config)

    def _find_projects(self, held: Sequence[str]) -> Optional[Dict[str, Any]]:
        """What is in the code folders here, when it is time to look again. A folder that cannot be looked in is
        reported as such, with the repos held here all the same. With no folder at all those are the whole list."""
        if self._found_at is not None and time.monotonic() - self._found_at < self.config["scout_found_seconds"]:
            return None
        roots, problems = [], []
        folders = list(self._folders())
        for folder in folders:
            try:
                roots.append(self._folder_here(folder))
            except snapshot.SnapshotError as error:
                problems.append(_one_line(error, 500))
        here = {repo: folder for repo, folder in self.worker.repos.folders().items() if repo in held}
        return {"folder": _one_line(", ".join(folders), 300) or None, "problem": _one_line("; ".join(problems), 500) or None,
                "projects": find_projects(roots, here, self.worker.git, self.config)}

    def _work(self, run: Dict[str, Any], stop: threading.Event):
        definition, client = run["definition"], self.worker.client
        problems = self.config["scout_problems"]
        trigger, repo = run.get("trigger"), run.get("repo")
        try:
            if repo:
                projects = [snapshot.held_project(repo, self.worker.git, self.worker.repos, self.config)]
            else:
                folder = None if definition["path"] is None else self._folder_here(definition["path"])
                projects = snapshot.survey(folder, definition, self.worker.git, self.worker.repos, self.config,
                                           only=trigger["repo"] if trigger else None)
        except snapshot.SnapshotError as error:
            return FAILED, str(error)
        self._send(lambda: client.put_scout_survey(run["id"], [project.to_dict() for project in projects]))
        chosen = [project for project in projects if project.chosen]
        if not chosen and trigger:
            return FAILED, problems["event_repo_gone"].format(repo=trigger["repo"])
        if not chosen:
            return DONE, problems["nothing_to_look_at"]
        failures: List[str] = []
        critical: List[Tuple[str, Dict[str, Any], Any]] = []
        numbers = itertools.count(1)
        for project in chosen:
            if stop.is_set():
                raise RunLost()
            note = self._look_at(run, project, numbers, stop, critical)
            if note:
                failures.append(note)
        if definition.get("film") and self.config["films_on"]:
            self._film(run, critical, stop)
        if len(failures) == len(chosen):
            return FAILED, problems["all_failed"].format(note=failures[0])
        return DONE, None

    def _look_at(self, run: Dict[str, Any], project: Any, numbers: Any, stop: threading.Event,
                 critical: List[Tuple[str, Dict[str, Any], Any]]) -> Optional[str]:
        """One project, scouts first when the run has intentions. Returns why it failed, or None."""
        intentions = run.get("intentions") or []
        pool: Optional[List[Dict[str, Any]]] = None
        if intentions:
            pairs = [(next(numbers), intention) for intention in intentions]
            with ThreadPoolExecutor(self.config["scout_parallel_sessions"]) as workers:
                looks = list(workers.map(lambda pair: self._session(run, pair[0], project, stop, intention=pair[1])[0], pairs))
            if stop.is_set():
                raise RunLost()
            pool = [dict(finding, intention=look["intention"]) for look in looks for finding in look["findings"]]
            if not pool:
                failed = [look["note"] for look in looks if look["outcome"] == FAILED]
                return failed[0] if len(failed) == len(looks) else None
        body, stored = self._session(run, next(numbers), project, stop, pool=pool)
        refused = {entry["title"] for entry in stored.get("refused") or []}
        kept = [task for task in body["tasks"] if task["title"] not in refused]
        refs = stored.get("accepted") or []
        if len(kept) == len(refs):
            critical += [(ref, task, project) for ref, task in zip(refs, kept) if task["importance"] == CRITICAL]
        return body["note"] if body["outcome"] == FAILED else None

    # --- films (SPEC, Films) ----------------------------------------------------------

    def _film(self, run: Dict[str, Any], critical: List[Tuple[str, Dict[str, Any], Any]], stop: threading.Event) -> None:
        """A film for each critical task, or a record of why there is none. The tasks are already
        stored, so nothing that goes wrong here may fail the run."""
        if not critical:
            return
        maker = films.FilmMaker(self.config, getattr(self.worker, "codex", None),
                                films.Renderer(self.config, child_environment(self.config)))
        names = {entry["key"]: entry["name"] for entry in run.get("intentions") or []}
        for number, (ref, task, project) in enumerate(critical[: self.config["films_per_run"]], start=1):
            if stop.is_set():
                raise RunLost()
            name = os.path.basename(project.name)
            label = self.config["film_label"].format(project=name, intention=names[task["intention"]]) \
                if task.get("intention") in names else self.config["film_label_plain"].format(project=name)
            brief = {"label": label, "project": name, "title": task["title"], "what_would_change": task["outcome"],
                     "why": task["why"], "why_critical": task["critical_why"], "done_when": task["done_when"],
                     "evidence": task["evidence"]}
            holder = os.path.join(self.worker.machine.worktrees_dir, "%s%s-film-%d" % (COPY_PREFIX, run["id"], number))
            try:
                folder = films.make_folder(holder)
                film = maker.make(brief, project.repo or task["repo"], folder, stop, run["id"])
                if stop.is_set():
                    raise RunLost()
                if film.path is not None:
                    with open(film.path, "rb") as handle:
                        data = handle.read()
                    self._send(lambda: self.worker.client.put_film_video(SCOUT_TASK, ref, data))
                digest = hashlib.sha256(json.dumps(brief, sort_keys=True).encode()).hexdigest()
                self._send(lambda: self.worker.client.put_film(SCOUT_TASK, ref, {
                    "outcome": film.outcome, "note": film.note, "subject_sha256": digest, "storyboard": film.storyboard,
                    "seconds": film.seconds, "model": film.model}))
            except (OSError, ServiceError, ServiceUnreachable) as error:
                log.warning("no film of %s: %s", ref, error)
                self.worker.record("worker.error", run["id"], step="film", reason=_one_line(error, 500), subject=ref)
            finally:
                shutil.rmtree(holder, ignore_errors=True)

    def _send(self, call: Callable[[], Any]) -> Any:
        """A call that must land: tried again while the service is unreachable. The run being over
        is not an error to report, it is the end of the work."""
        for attempt in range(self.config["report_retry_attempts"]):
            if attempt:
                time.sleep(self.config["report_retry_seconds"])
            try:
                return call()
            except ServiceUnreachable as error:
                unreachable = error
            except ServiceError as error:
                if error.status == 409 and error.code == "scout_run_over":
                    raise RunLost()
                raise
        raise unreachable

    # --- one session ----------------------------------------------------------------------

    def _session(self, run: Dict[str, Any], number: int, project: Any, stop: threading.Event,
                 intention: Optional[Dict[str, Any]] = None,
                 pool: Optional[List[Dict[str, Any]]] = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """One session in one project: a scout with its intention, a chooser with its pool, or one
        that does both. Returns its record and what the service said to it."""
        session_id = str(uuid.uuid4())
        body: Dict[str, Any] = {"project": project.name, "session_id": session_id, "outcome": FAILED, "note": None,
                                "summary": None, "cost_usd": None, "duration_ms": None, "tasks": [], "refused": [],
                                "role": SCOUT if intention else CHOOSER if pool else None,
                                "intention": intention["key"] if intention else None, "findings": []}
        holder = os.path.join(self.worker.machine.worktrees_dir, "%s%s-%d" % (COPY_PREFIX, run["id"], number))
        folder = RunFolder(os.path.join(self.worker.state_dir, "runs", "%s-%d" % (run["id"], number)))
        try:
            turn = self._turn(run, number, project, session_id, holder, folder, stop, intention, pool)
            if stop.is_set():
                self._upload_transcript(run["id"], number, folder, session_id)
                raise RunLost()
            result = turn.result or {}
            body["cost_usd"], body["duration_ms"] = result.get("total_cost_usd"), result.get("duration_ms")
            body["note"] = self._failure(turn, folder)
            answer = result.get("structured_output")
            if body["note"] is None and not isinstance(answer, dict):
                body["note"] = self._note("no_result")
            if body["note"] is None:
                copy = self._copy_path(holder, project)
                body.update(outcome=DONE, **(self._findings(answer, copy) if intention
                                             else self._checked(answer, run, project, copy)))
        except (snapshot.SnapshotError, GitError, ValueError, OSError, run_settings.SettingsError) as error:
            body["note"] = _one_line("%s" % error, 500) or type(error).__name__
        finally:
            shutil.rmtree(holder, ignore_errors=True)
        self.worker.flush()  # the session's own events land before the service's record of it
        self._upload_transcript(run["id"], number, folder, session_id)
        try:
            stored = self._send(lambda: self.worker.client.put_scout_session(run["id"], number, body))
        except ServiceError as error:
            # The answer did not pass the service's checks. Say so in its place.
            note = _one_line(self.config["scout_problems"]["stored_nothing"].format(reason=error.message), 500)
            body.update(outcome=FAILED, note=note, summary=None, tasks=[], refused=[], findings=[])
            stored = self._send(lambda: self.worker.client.put_scout_session(run["id"], number, body))
        return body, stored

    @staticmethod
    def _copy_path(holder: str, project: Any) -> str:
        # Named after the project, so what the session sees and quotes reads naturally.
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.basename(project.name)).strip(".-") or "project"
        return os.path.join(holder, name)

    def _turn(self, run: Dict[str, Any], number: int, project: Any, session_id: str, holder: str,
              folder: RunFolder, stop: threading.Event, intention: Optional[Dict[str, Any]],
              pool: Optional[List[Dict[str, Any]]]) -> TurnResult:
        definition = run["definition"]
        os.makedirs(self.worker.machine.worktrees_dir, exist_ok=True)
        os.mkdir(holder, 0o700)
        copy = self._copy_path(holder, project)
        copied = snapshot.copy_project(project, copy, self.worker.git, self.config, definition["exclude"])
        copy = os.path.realpath(copy)
        self.worker.record("worker.scout_copied", run["id"], project=project.name, repo=project.repo, sha=project.sha,
                           read_from=project.read_from, session_id=session_id, **copied._asdict())
        prompt = definition["system_prompt"].strip()
        system = self.config["scout_look_template"].format(
            system_prompt=prompt, name=intention["name"], looks_for=intention["looks_for"],
            findings_max=self.config["scout_look_schema"]["properties"]["findings"]["maxItems"]) if intention \
            else self.config["scout_system_template"].format(system_prompt=prompt, tasks_max=definition["tasks_max"])
        return read_only_session.run(self.worker, read_only_session.Session(
            run_id=run["id"], session_id=session_id, cwd=copy, system=system, model=definition["model"],
            prompt=self._work_order(run, project, copy, copied, intention, pool),
            schema=self.config["scout_look_schema" if intention else "scout_report_schema"],
            timeout_seconds=self.config["scout_turn_timeout_seconds"], step=SCOUT if intention else CHOOSER,
            repo=project.repo), folder, stop)

    def _work_order(self, run: Dict[str, Any], project: Any, copy: str, copied: Any,
                    intention: Optional[Dict[str, Any]], pool: Optional[List[Dict[str, Any]]]) -> str:
        words = self.config["scout_words"]
        if project.folder is None:
            line = words["empty_line"]
        elif project.repo:
            line = words["repo_line"].format(name=project.name, repo=project.repo, sha=(project.sha or "")[:12])
        else:
            line = words["folder_line"].format(name=project.name)
        repo = (project.repo or "").lower()
        known = [entry for entry in run.get("known") or [] if not repo or str(entry["repo"]).lower() == repo]
        template = words["known_line"] if repo else words["known_line_with_repo"]
        trigger = run.get("trigger")
        why_now = self.config["scout_trigger_template"].format(
            kind=self.config["scout_trigger_kinds"].get(trigger["kind"], trigger["kind"]),
            note=json.dumps(trigger["note"], ensure_ascii=False)) if trigger else ""
        found = self.config["scout_pool_template"].format(
            keys=", ".join(sorted({entry["intention"] for entry in pool})),
            # As JSON, and with nothing in it that could close the block.
            pool=json.dumps(pool, ensure_ascii=False, indent=1).replace("</findings>", "")) if pool else ""
        return self.config["scout_look_order" if intention else "scout_work_order_template"].format(
            request=run["definition"]["request"].strip(), folder=copy, project_line=line, trigger=why_now, pool=found,
            left_out="" if project.folder is None else words["left_out"].format(**copied._asdict()),
            repo_rule=words["repo_is_known"] if repo else words["repo_choice"].format(
                repos=", ".join(run.get("repos") or []) or words["none"]),
            known="\n".join(template.format(**entry) for entry in known[: self.config["scout_known_shown"]])
            or words["none"])

    def _note(self, key: str, **values: Any) -> str:
        return _one_line(self.worker.note(key, **values), 500)

    def _failure(self, turn: TurnResult, folder: RunFolder) -> Optional[str]:
        reason = read_only_session.failure(self.worker, turn, folder, self.config["scout_turn_timeout_seconds"])
        return None if reason is None else _one_line(reason, 500)

    @staticmethod
    def _cut(value: Any, rule: Dict[str, Any]) -> str:
        return str(value).strip()[: rule["maxLength"]]

    def _quotes(self, given: Sequence[Dict[str, Any]], shape: Dict[str, Any], copy: str) -> List[Dict[str, Any]]:
        """The quotes that are really in the copy, each with its line."""
        parts = shape["items"]["properties"]
        evidence = []
        for entry in given[: shape["maxItems"]]:
            place = snapshot.locate_quote(copy, entry["path"], entry["quote"], self.config["quote_min_chars"],
                                          self.config["copy_limits"]["file_max_bytes"])
            if place is not None:
                evidence.append({"path": place[0], "line": place[1], "quote": self._cut(entry["quote"], parts["quote"]),
                                 "shows": self._cut(entry["shows"], parts["shows"])})
        return evidence

    def _findings(self, answer: Dict[str, Any], copy: str) -> Dict[str, Any]:
        """A scout's answer. A finding whose quotes are all false is dropped; one with none is kept,
        for the chooser opens the code for each of them anyway."""
        fields = self.config["scout_look_schema"]["properties"]
        shape = fields["findings"]["items"]["properties"]
        findings = []
        for given in (answer.get("findings") or [])[: fields["findings"]["maxItems"]]:
            evidence = self._quotes(given["evidence"], shape["evidence"], copy)
            if evidence or not given["evidence"]:
                findings.append(dict({key: self._cut(given[key], shape[key]) for key in ("finding", "who_when", "consequence")},
                                     evidence=evidence))
        return {"summary": self._cut(answer["summary"], fields["summary"]), "findings": findings}

    def _checked(self, answer: Dict[str, Any], run: Dict[str, Any], project: Any, copy: str) -> Dict[str, Any]:
        """The answer in the service's shape, each quote found in the copy and given its line. A task
        all of whose quotes are false is refused here, with the reason; one with none is kept."""
        definition = run["definition"]
        keys = [entry["key"] for entry in run.get("intentions") or []]
        fields = self.config["scout_report_schema"]["properties"]
        shape = fields["tasks"]["items"]["properties"]
        problems = self.config["scout_problems"]
        cut = self._cut
        tasks: List[Dict[str, Any]] = []
        refused: List[Dict[str, str]] = []
        for given in answer.get("tasks") or []:
            title = _one_line(given["title"], shape["title"]["maxLength"])
            evidence = self._quotes(given["evidence"], shape["evidence"], copy)
            why = cut(given.get("critical_why") or "", shape["critical_why"]) or None
            importance = given.get("importance") or "normal"
            if importance == CRITICAL and why is None:
                importance = "high"  # said, but not shown: it does not interrupt the owner
            if given["evidence"] and not evidence:
                refused.append({"title": title, "reason": problems["no_quote"]})
            elif len(tasks) >= definition["tasks_max"]:
                refused.append({"title": title, "reason": problems["over_count"]})
            else:
                tasks.append({"title": title, "outcome": cut(given["outcome"], shape["outcome"]),
                              "why": cut(given["why"], shape["why"]),
                              "done_when": [cut(item, shape["done_when"]["items"]) for item in
                                            given["done_when"][: shape["done_when"]["maxItems"]]],
                              "size": given["size"], "repo": given["repo"].strip() or None, "evidence": evidence,
                              "intention": given.get("intention") if given.get("intention") in keys else None,
                              "importance": importance, "critical_why": why if importance == CRITICAL else None})
        return {"summary": cut(answer["summary"], fields["summary"]), "tasks": tasks, "refused": refused}

    def _upload_transcript(self, run_id: str, number: int, folder: RunFolder, session_id: str) -> None:
        path = self.worker._session_transcript(folder, session_id)
        if path is None:
            return
        try:
            with open(path, "rb") as handle:
                data = handle.read()
            self._send(lambda: self.worker.client.put_scout_transcript(run_id, number, data))
        except (OSError, ServiceError, ServiceUnreachable) as error:
            self.worker.record("worker.error", run_id, step="transcript", reason=str(error), session_id=session_id)

    # --- copies ---------------------------------------------------------------------------

    def remove_leftover_copies(self) -> None:
        self.worker.at_work.remove_leftover_copies(self.worker.machine.worktrees_dir, COPY_PREFIX)
