"""The film of a consolidation (SPEC, Films): made by the machine that researched it,
once the plan is with the owner, from the report the service keeps.

The plan never waits for it and nothing that goes wrong here may touch it.
"""

from __future__ import annotations

import logging
import os
import shutil
from typing import Any, Callable, Dict, Optional, Sequence

from . import films
from .config import WorkerConfig, child_environment
from .service_client import ServiceError, ServiceUnreachable
from .scouts import COPY_PREFIX

log = logging.getLogger("lightkeeper.worker")

RESEARCH_PLAN = "research_plan"
WAITING = "reported"
RUN_FIELDS = ("title", "explanation", "todo", "done_when", "leaves_alone", "risk", "blast_radius", "size")


def subject_of(job_id: str, attempt: int) -> str:
    return "%s-%d" % (job_id, attempt)


def brief_of(job: Dict[str, Any], report: Dict[str, Any], label: str) -> Dict[str, Any]:
    """What is filmed. No work order: it is for an agent, and long. A report has no checked quotes,
    so `evidence` is empty and no slide can show code."""
    return {"label": label.format(project=job["repo"].split("/")[-1]), "repo": job["repo"], "title": job["title"],
            "summary": report["summary"], "steps": report.get("todo") or [],
            "runs": [dict({field: block.get(field) for field in RUN_FIELDS}, number=number, tasks=len(block["tickets"]))
                     for number, block in enumerate(report["blocks"], start=1)],
            "tasks_left_out": [item["why"] for item in report.get("left_out") or []], "evidence": []}


class _Alive:
    """For LeaseRenewer: the machine still says it is on. There is no lease left to renew."""

    def __init__(self, client: Any):
        self.heartbeat = client.heartbeat

    def renew(self, job_id: str) -> None:
        pass


class PlanFilms:
    def __init__(self, worker: Any, renewer: Callable[..., Any]):
        self.worker = worker
        self._renewer = renewer
        # The same maker, asked for the story of a plan and not of a fault.
        self.config = WorkerConfig(dict(worker.config.values, film_prompt=worker.config["film_plan_prompt"]))

    def film(self, job_id: str, held: Optional[Sequence[str]]) -> None:
        """A film of the job's plan, or a record of why there is none. Nothing for a job that did
        not end as a plan. Never raises."""
        worker = self.worker
        try:
            job = worker.client.get_job(job_id)
            job = job.get("job", job)
            if job.get("status") != WAITING:
                return
            stored = worker.client.get_research_report(job_id)
        except (ServiceError, ServiceUnreachable) as error:
            self._failed(job_id, error)
            return
        alive = self._renewer(_Alive(worker.client), job_id, worker.config["lease_renew_seconds"], worker._stopping,
                              heartbeat_repos=held, on_tick=worker.flush)
        alive.start()
        subject = subject_of(job_id, stored["attempt"])
        # The prefix has a folder a dead worker left removed at the next loop.
        folder = os.path.join(worker.machine.worktrees_dir, "%s%s-film" % (COPY_PREFIX, subject))
        try:
            maker = films.FilmMaker(self.config, worker.codex, films.Renderer(self.config, child_environment(self.config)))
            film = maker.make(brief_of(job, stored["report"], self.config["film_plan_label"]), job["repo"],
                              films.make_folder(folder), worker._stopping, job_id)
            if worker._stopping.is_set():
                return
            if film.path is not None:
                with open(film.path, "rb") as handle:
                    data = handle.read()
                self._send(lambda: worker.client.put_film_video(RESEARCH_PLAN, subject, data))
            self._send(lambda: worker.client.put_film(RESEARCH_PLAN, subject, {
                "outcome": film.outcome, "note": film.note, "subject_sha256": stored["sha256"],
                "storyboard": film.storyboard, "seconds": film.seconds, "model": film.model}))
        except Exception as error:  # noqa: BLE001 - the plan is delivered; a film is an extra
            self._failed(job_id, error)
        finally:
            alive.halt()
            shutil.rmtree(folder, ignore_errors=True)

    def _send(self, call: Callable[[], Any]) -> None:
        attempts = self.worker.config["report_retry_attempts"]
        for attempt in range(1, attempts + 1):
            try:
                call()
                return
            except ServiceUnreachable:
                if attempt == attempts:
                    raise
                self.worker._stopping.wait(self.worker.config["report_retry_seconds"])

    def _failed(self, job_id: str, error: Exception) -> None:
        log.warning("no film of %s: %s", job_id, error)
        reason = " ".join(str(error).split())[:500] or type(error).__name__
        self.worker.record("worker.error", job_id, step="film", reason=reason)
