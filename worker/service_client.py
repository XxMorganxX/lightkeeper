"""The only place that knows the queue service's HTTP API (SPEC, The API).

The loop depends on `ServiceClient`; `HttpServiceClient` is the real one and tests use a
fake. How a call travels (this machine only, no redirect, no proxy, the key in one header) is in
`lightkeeper/common/unix_http.py`.
"""

from __future__ import annotations

import json
import urllib.parse
from typing import Any, Callable, Dict, List, Optional

from lightkeeper.common import unix_http

from . import json_lines


# The kinds of job this worker can run (SPEC, A job and its states). Sent with every claim.
JOB_KINDS = ("code", "research", "check", "fix")

class ServiceError(Exception):
    """The service answered with an error status."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__("%s %s: %s" % (status, code, message))
        self.status = status
        self.code = code
        self.message = message

    @property
    def transient(self):
        return self.status >= 500 or self.status in (408, 429) or self.code == "expired_lease"


class ServiceUnreachable(Exception):
    """No answer: connection refused, timeout, or a reply that is not the API's."""


class ServiceClient:
    """The calls a worker makes. Every method returns the decoded JSON body."""

    # Sent with every heartbeat, whichever thread it comes from. The worker sets it.
    sessions_at_once = 1
    has_room = True  # whether this machine takes on work now
    waiting_for: Optional[str] = None  # why not, in words
    settings_digest: Optional[str] = None  # the host's settings this worker runs under
    deliveries: Dict[str, List[str]] = {}  # what accepting a result can do here, for each repo it holds

    @staticmethod
    def why_blocked() -> Optional[str]:
        """Why no agent may run on this machine, in words, or None. The worker sets it to its own."""
        return None

    @staticmethod
    def settings_changed() -> None:
        """The host has other settings than the ones this worker runs under. The worker sets it to its own."""

    def whoami(self) -> Dict[str, Any]:
        raise NotImplementedError

    def worker_settings(self) -> Dict[str, Any]:
        raise NotImplementedError

    def heartbeat(self, repos: List[str]) -> Dict[str, Any]:
        raise NotImplementedError

    def describe_machine(self, about: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def claim(self, preflight_result=None) -> Dict[str, Any]:
        raise NotImplementedError

    def get_job(self, job_id: str) -> Dict[str, Any]:
        raise NotImplementedError

    def list_jobs(self, statuses: Optional[List[str]] = None, machine: Optional[str] = None) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def renew(self, job_id: str) -> Dict[str, Any]:
        raise NotImplementedError

    def start(self, job_id: str, session_id: str, branch: str) -> Dict[str, Any]:
        raise NotImplementedError

    def report(self, job_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    # Checks of tasks that wait for the person (SPEC, Checks before and during a run).

    def next_task_check(self) -> Dict[str, Any]:
        raise NotImplementedError

    def task_check_result(self, body: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def assignment(self, job_id: str) -> Dict[str, Any]:
        raise NotImplementedError

    def node_result(self, job_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def put_answer(self, job_id: str, seq: int, body: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def put_transcript(self, job_id: str, session_id: str, round_number: int, data: bytes, **execution) -> Dict[str, Any]:
        raise NotImplementedError

    def post_live(self, job_id: str, round_number: int, offset: int, data: bytes, **execution) -> Dict[str, Any]:
        raise NotImplementedError

    def put_research_report(self, job_id: str, report: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def get_research_report(self, job_id: str) -> Dict[str, Any]:
        raise NotImplementedError

    def get_check_order(self, job_id: str) -> Dict[str, Any]:
        raise NotImplementedError

    def put_check_report(self, job_id: str, report: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    # Results and what is done with an accepted one (SPEC, Results and delivery).

    def put_result(self, job_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def base_looks(self) -> Dict[str, Any]:
        raise NotImplementedError

    def base_conflicts(self, job_id: str, head_sha: str) -> Dict[str, Any]:
        raise NotImplementedError

    def claim_delivery(self) -> Dict[str, Any]:
        raise NotImplementedError

    def renew_delivery(self, job_id: str, head_sha: str) -> Dict[str, Any]:
        raise NotImplementedError

    def report_delivery(self, job_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def post_events(self, events: List[Dict[str, Any]]) -> Dict[str, Any]:
        raise NotImplementedError

    # Scout runs (SPEC, Scouts).

    def claim_scout_run(self, heads: Optional[Dict[str, str]] = None,
                        found: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        raise NotImplementedError

    def renew_scout_run(self, run_id: str) -> Dict[str, Any]:
        raise NotImplementedError

    def put_scout_survey(self, run_id: str, projects: List[Dict[str, Any]]) -> Dict[str, Any]:
        raise NotImplementedError

    def put_scout_session(self, run_id: str, number: int, body: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def put_scout_transcript(self, run_id: str, number: int, data: bytes) -> Dict[str, Any]:
        raise NotImplementedError

    def finish_scout_run(self, run_id: str, outcome: str, note: Optional[str]) -> Dict[str, Any]:
        raise NotImplementedError

    # Films (SPEC, Films).

    def put_film_video(self, kind: str, subject_id: str, data: bytes) -> Dict[str, Any]:
        raise NotImplementedError

    def put_film(self, kind: str, subject_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    # Task Lake (SPEC, Task Lake).

    def claim_dump_run(self) -> Dict[str, Any]:
        raise NotImplementedError

    def renew_dump_run(self, run_id: str) -> Dict[str, Any]:
        raise NotImplementedError

    def finish_dump_run(self, run_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def put_dump_transcript(self, run_id: str, data: bytes) -> Dict[str, Any]:
        raise NotImplementedError

    # Turns of a discussion (SPEC, Discussions).

    def claim_discussion_turn(self) -> Dict[str, Any]:
        raise NotImplementedError

    def renew_discussion_turn(self, turn_id: str, doing: Optional[str]) -> Dict[str, Any]:
        raise NotImplementedError

    def finish_discussion_turn(self, turn_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def put_discussion_transcript(self, turn_id: str, data: bytes) -> Dict[str, Any]:
        raise NotImplementedError

    def post_learnings(self, body: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError


class HttpServiceClient(ServiceClient):
    """`reread` answers the key as its file holds it now. A key that is replaced (`keys rotate`) would
    otherwise end the running turn: a 401 counts as a lost lease."""

    def __init__(self, address: str, key: str, timeout_seconds: float, reread: Optional[Callable[[], str]] = None):
        self._address = address
        self._timeout = timeout_seconds
        self._reread = reread
        self._key = key
        self._service = unix_http.ServiceConnection(address, key, timeout_seconds)

    def _call(self, method: str, path: str, body: Any = None, raw: Optional[bytes] = None,
              query: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        data, content_type = raw, "application/x-ndjson"
        if raw is None and body is not None:
            data, content_type = json_lines.to_bytes(json.dumps(body, ensure_ascii=False)), "application/json"
        target = path + ("?" + urllib.parse.urlencode(query) if query else "")
        used = self._key
        try:
            try:
                answer = self._service.raw(method, target, data, content_type)
            except unix_http.ServiceError as error:
                if error.status != 401 or not self._has_another_key(used):
                    raise
                answer = self._service.raw(method, target, data, content_type)
        except unix_http.ServiceError as error:
            raise ServiceError(error.status, error.code, error.message) from None
        except unix_http.ServiceUnreachable as error:
            raise ServiceUnreachable("%s %s: %s" % (method, path, error)) from None
        try:
            decoded = json.loads(answer.decode("utf-8")) if answer else {}
        except ValueError:
            raise ServiceUnreachable("%s %s: the answer was not JSON" % (method, path)) from None
        if not isinstance(decoded, dict):
            raise ServiceUnreachable("%s %s: the answer was not a JSON object" % (method, path))
        return decoded

    def _has_another_key(self, refused: str) -> bool:
        """True when there is a key to try that is not the refused one. Another thread may have read it already."""
        if self._key != refused:
            return True
        try:
            key = self._reread() if self._reread else refused
        except Exception:  # noqa: BLE001 - a file that cannot be read leaves the service's own answer standing
            return False
        if key == refused:
            return False
        self._service, self._key = unix_http.ServiceConnection(self._address, key, self._timeout), key
        return True

    @staticmethod
    def _job_path(job_id: str, suffix: str = "") -> str:
        return "/v1/jobs/" + urllib.parse.quote(job_id, safe="") + suffix

    def whoami(self) -> Dict[str, Any]:
        return self._call("GET", "/v1/whoami")

    def worker_settings(self) -> Dict[str, Any]:
        return self._call("GET", "/v1/settings/worker")

    def heartbeat(self, repos: List[str]) -> Dict[str, Any]:
        body = {"repos": repos, "sessions_at_once": self.sessions_at_once, "has_room": self.has_room,
                "deliveries": self.deliveries}
        if not self.has_room and self.waiting_for:
            body["waiting_for"] = self.waiting_for
        reason = self.why_blocked()
        body["state"] = "blocked" if reason else "ready"
        if reason:
            body["reason"] = reason
        if self.settings_digest:
            body["settings_digest"] = self.settings_digest
        answer = self._call("POST", "/v1/workers/heartbeat", body)
        if self.settings_digest and answer.get("settings_digest") not in (None, self.settings_digest):
            self.settings_changed()
        return answer

    def describe_machine(self, about: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("POST", "/v1/workers/about", about)

    def claim(self, preflight_result=None) -> Dict[str, Any]:
        # Says which kinds of job this worker can run: the service gives a research job only to a
        # worker that names it, so an older worker never runs one as a coding job.
        body = {"kinds": list(JOB_KINDS), "graph_versions": [1, 2, 3], "preflight_version": 1,
                "fix_moves_base": True, "refreshes": True}
        if preflight_result is not None:
            body["preflight_result"] = preflight_result
        return self._call("POST", "/v1/claims", body)

    def get_job(self, job_id: str) -> Dict[str, Any]:
        return self._call("GET", self._job_path(job_id))["job"]

    def list_jobs(self, statuses: Optional[List[str]] = None, machine: Optional[str] = None) -> List[Dict[str, Any]]:
        query = {}
        if statuses:
            query["status"] = ",".join(statuses)
        if machine:
            query["machine"] = machine
        return self._call("GET", "/v1/jobs", query=query).get("jobs", [])

    def renew(self, job_id: str) -> Dict[str, Any]:
        return self._call("POST", self._job_path(job_id, "/renew"), {})

    def start(self, job_id: str, session_id: str, branch: str) -> Dict[str, Any]:
        return self._call("POST", self._job_path(job_id, "/start"), {"session_id": session_id, "branch": branch})

    def report(self, job_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("POST", self._job_path(job_id, "/report"), body)

    def next_task_check(self) -> Dict[str, Any]:
        return self._call("POST", "/v1/task_checks/next", {})

    def task_check_result(self, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("POST", "/v1/task_checks/result", body)

    def assignment(self, job_id: str) -> Dict[str, Any]:
        return self._call("GET", self._job_path(job_id, "/assignment"))

    def node_result(self, job_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("POST", self._job_path(job_id, "/node_result"), body)

    def put_answer(self, job_id: str, seq: int, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("PUT", self._job_path(job_id, "/answers/%d" % seq), body)

    def put_transcript(self, job_id: str, session_id: str, round_number: int, data: bytes, **execution) -> Dict[str, Any]:
        return self._call("PUT", self._job_path(job_id, "/transcript"), raw=data,
                          query={"session_id": session_id, "round": round_number, **execution})

    def post_live(self, job_id: str, round_number: int, offset: int, data: bytes, **execution) -> Dict[str, Any]:
        """The running round's new transcript lines. Answers `{"size"}`, where to send from next."""
        return self._call("POST", self._job_path(job_id, "/live"), raw=data,
                          query={"round": round_number, "offset": offset, **execution})

    def put_research_report(self, job_id: str, report: Dict[str, Any]) -> Dict[str, Any]:
        """SPEC, The API: the report of the job's current attempt. A 400 names the field it broke."""
        return self._call("PUT", self._job_path(job_id, "/research_report"), report)

    def get_research_report(self, job_id: str) -> Dict[str, Any]:
        """The stored report, with its attempt and hash, as every reader sees it."""
        return self._call("GET", self._job_path(job_id, "/research_report"))

    def get_check_order(self, job_id: str) -> Dict[str, Any]:
        """SPEC, Research, plans and checks: the commits a check job checks and the plan's criteria for each."""
        return self._call("GET", self._job_path(job_id, "/check_order"))

    def put_check_report(self, job_id: str, report: Dict[str, Any]) -> Dict[str, Any]:
        """SPEC, Research, plans and checks: the check run's answer for the job's current attempt."""
        return self._call("PUT", self._job_path(job_id, "/check_report"), report)

    def put_result(self, job_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        """The change of one finished commit, for whoever is to read it."""
        return self._call("PUT", self._job_path(job_id, "/result"), body)

    def base_looks(self) -> Dict[str, Any]:
        return self._call("POST", "/v1/base_looks", {})

    def base_conflicts(self, job_id: str, head_sha: str) -> Dict[str, Any]:
        return self._call("POST", self._job_path(job_id, "/base_conflicts"), {"head_sha": head_sha})

    def claim_delivery(self) -> Dict[str, Any]:
        return self._call("POST", "/v1/deliveries", {})

    def renew_delivery(self, job_id: str, head_sha: str) -> Dict[str, Any]:
        return self._call("POST", self._job_path(job_id, "/delivery/renew"), {"head_sha": head_sha})

    def report_delivery(self, job_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("POST", self._job_path(job_id, "/delivery/report"), body)

    def post_events(self, events: List[Dict[str, Any]]) -> Dict[str, Any]:
        return self._call("POST", "/v1/events", {"events": events})

    @staticmethod
    def _scout_path(run_id: str, suffix: str) -> str:
        return "/v1/scout_runs/" + urllib.parse.quote(run_id, safe="") + suffix

    def claim_scout_run(self, heads: Optional[Dict[str, str]] = None,
                        found: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        body = {"heads": heads or None, "found": found}
        return self._call("POST", "/v1/scout_claims", {key: value for key, value in body.items() if value is not None})

    def renew_scout_run(self, run_id: str) -> Dict[str, Any]:
        return self._call("POST", self._scout_path(run_id, "/renew"), {})

    def put_scout_survey(self, run_id: str, projects: List[Dict[str, Any]]) -> Dict[str, Any]:
        return self._call("PUT", self._scout_path(run_id, "/survey"), {"projects": projects})

    def put_scout_session(self, run_id: str, number: int, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("PUT", self._scout_path(run_id, "/sessions/%d" % number), body)

    def put_scout_transcript(self, run_id: str, number: int, data: bytes) -> Dict[str, Any]:
        return self._call("PUT", self._scout_path(run_id, "/sessions/%d/transcript" % number), raw=data)

    def put_film_video(self, kind: str, subject_id: str, data: bytes) -> Dict[str, Any]:
        return self._call("PUT", "/v1/films/%s/%s/video" % (kind, urllib.parse.quote(subject_id, safe="")), raw=data)

    def put_film(self, kind: str, subject_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("PUT", "/v1/films/%s/%s" % (kind, urllib.parse.quote(subject_id, safe="")), body)

    def finish_scout_run(self, run_id: str, outcome: str, note: Optional[str]) -> Dict[str, Any]:
        return self._call("POST", self._scout_path(run_id, "/finish"), {"outcome": outcome, "note": note})

    @staticmethod
    def _dump_run_path(run_id: str, suffix: str) -> str:
        return "/v1/task_lake/runs/" + urllib.parse.quote(run_id, safe="") + suffix

    def claim_dump_run(self) -> Dict[str, Any]:
        return self._call("POST", "/v1/task_lake/claims", {})

    def renew_dump_run(self, run_id: str) -> Dict[str, Any]:
        return self._call("POST", self._dump_run_path(run_id, "/renew"), {})

    def finish_dump_run(self, run_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("POST", self._dump_run_path(run_id, "/finish"), body)

    def put_dump_transcript(self, run_id: str, data: bytes) -> Dict[str, Any]:
        return self._call("PUT", self._dump_run_path(run_id, "/transcript"), raw=data)

    @staticmethod
    def _discussion_turn_path(turn_id: str, suffix: str) -> str:
        return "/v1/discussions/turns/" + urllib.parse.quote(turn_id, safe="") + suffix

    def claim_discussion_turn(self) -> Dict[str, Any]:
        return self._call("POST", "/v1/discussions/claims", {})

    def renew_discussion_turn(self, turn_id: str, doing: Optional[str]) -> Dict[str, Any]:
        return self._call("POST", self._discussion_turn_path(turn_id, "/renew"), {"doing": doing})

    def finish_discussion_turn(self, turn_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("POST", self._discussion_turn_path(turn_id, "/finish"), body)

    def put_discussion_transcript(self, turn_id: str, data: bytes) -> Dict[str, Any]:
        return self._call("PUT", self._discussion_turn_path(turn_id, "/transcript"), raw=data)

    def post_learnings(self, body: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("POST", "/v1/learnings", body)
