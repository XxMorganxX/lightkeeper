"""Whether the results that wait here to be read still fit the branch they go into (SPEC, Results and delivery).

Nobody else can tell: until it is accepted, a result is only on the machine that made it. git tries the merge with
objects alone. No session runs, and nothing is checked out or written beside a folder that is gone afterwards. What
conflicts is told to the service, which has the work put right before the owner reads it.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

from . import bundles
from .git_workspace import SHA_PATTERN, GitError, is_safe_branch_name
from .run_folder import RunFolder
from .service_client import ServiceError, ServiceUnreachable

log = logging.getLogger("lightkeeper.worker")


class BaseLooks:
    def __init__(self, worker: Any):
        self.worker = worker
        self._looked: Optional[float] = None

    def when_due(self) -> None:
        """Called between deliveries, in their thread. It never gets in the way of one."""
        if self._looked is not None and time.monotonic() - self._looked < self.worker.config["base_look_seconds"]:
            return
        self._looked = time.monotonic()
        try:
            waiting = self.worker.client.base_looks().get("results") or []
        except (ServiceError, ServiceUnreachable):
            return  # an older service, or none now: asked again later
        for item in waiting:
            try:
                self.look(item)
            except (GitError, OSError, ValueError, KeyError, TypeError, ServiceError, ServiceUnreachable) as error:
                log.info("could not try %s on its branch: %s", item.get("job_id"), error)

    def look(self, item: Dict[str, Any]) -> bool:
        """True when it conflicts, which was told."""
        worker, git, head = self.worker, self.worker.git, item["head_sha"]
        if not SHA_PATTERN.match(head) or not is_safe_branch_name(item["base_branch"]) or not worker.repos.is_still_there(item["repo"]):
            return False
        clone = worker.repos.clone(item["repo"])
        now = git.remote_branch_sha(clone, item["base_branch"])
        if now == item["base_sha"]:
            return False
        folder = RunFolder.for_job(worker.state_dir, item["job_id"], item["attempt"])
        with bundles.opened(git, clone, folder.path, head) as copy:
            if not git.conflicts_in(copy, now, head):
                return False
        worker.client.base_conflicts(item["job_id"], head)
        return True
