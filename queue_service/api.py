"""The HTTP API (SPEC, The API): the calls, who may make each, and one thin answer each.

Order of checks for every request, in server.py: the Host (421), then the key (401), then the route
(404/405), then the role (403, traced as access.refused), then the body size for that route (413),
then the rules in jobs.py. No body is read before the caller is known to be allowed the call. The
request log names the key's holder, never the key: no header is ever written to it.
"""
from __future__ import annotations

import datetime
import json
import math
import re
import select
import socket
import threading
import time
from typing import Any, Dict, List, Optional, TextIO, Tuple

from queue_service import task_checks
from queue_service import modules, validation
from queue_service.errors import ServiceError
from queue_service.jobs import JobService
from queue_service.delivery_routes import DELIVERY_ROUTES, RESULT_HANDLER, DeliveryHandlers
from queue_service.key_routes import KEY_ROUTES, Confirmations, KeyHandlers
from queue_service.scouts import Scouts
from queue_service.sessions import Sessions
from queue_service.scout_routes import FILM_HANDLER, SCOUT_ROUTES, TRANSCRIPT_HANDLER, ScoutHandlers
from queue_service.keys import (APPROVER, READER, READS_ALL, READS_RESULTS, RESEARCHER, ROLES, SENDER, SOURCE, TRIAGER,
                                WORKER, Caller, KeyRegistry, route_roles)

# Refusals of the watcher that are not about its role but are still written to the trace, so a
# watcher that keeps asking can be seen.
TRACED_REFUSALS = ("no_such_watch", "research_cap_reached", "proposal_job_mismatch", "candidate_already_researched")
JOB = r"(?P<job_id>[^/]+)"  # checked against jb_ + 12 hex before use; anything else is a 404

# (method, path pattern, roles allowed, handler name). This table is the whole access policy.
ROUTES: List[Tuple[str, str, Tuple[str, ...], str]] = [
    ("GET", r"/v1/jobs/" + JOB + r"/plan_assessment", (APPROVER, READER), "plan_assessment"),
    ("GET", r"/v1/jobs/" + JOB + r"/review_packet", (APPROVER, READER), "review_packet"),
    ("POST", r"/v1/jobs/" + JOB + r"/(?P<decision>actions|disposition|closure_intents)",
     (APPROVER,), "graph_decision"),
    ("GET", r"/v1/jobs/" + JOB + r"/assignment", (WORKER,), "assignment"),
    ("POST", r"/v1/jobs/" + JOB + r"/node_result", (WORKER,), "node_result"),
    ("PUT", r"/v1/jobs/" + JOB + r"/answers/(?P<seq>[0-9]{1,8})", (WORKER,), "answer"),
    ("GET", r"/v1/jobs/" + JOB + r"/preflight", (APPROVER, READER), "preflight"),
    ("POST", r"/v1/task_checks", (TRIAGER,), "put_task_checks"),
    ("POST", r"/v1/task_checks/next", (WORKER,), "next_task_check"),
    ("POST", r"/v1/task_checks/result", (WORKER,), "task_check_result"),
    ("GET", r"/v1/task_checks", (APPROVER, READER, TRIAGER), "task_checks"),
    ("GET", r"/v1/jobs/" + JOB + r"/merge_concerns", (APPROVER, READER), "merge_concerns"),
    ("GET", r"/v1/jobs/" + JOB + r"/final_reports", (APPROVER, READER), "final_reports"),
    ("GET", r"/v1/jobs/" + JOB + r"/final_reports/(?P<attempt>[0-9]{1,9})/(?P<round>[0-9]{1,9})",
     (APPROVER, READER), "final_report"),
    ("GET", r"/v1/whoami", ROLES + (READS_RESULTS,), "whoami"),
    # A researcher adds research jobs for a watched repo only, within a daily cap (jobs.py).
    ("POST", r"/v1/jobs", (SENDER, RESEARCHER), "add_job"),
    # A worker sees only the jobs of its own machine, here and in the two reads of reports it may make.
    ("GET", r"/v1/jobs", READS_ALL + (READS_RESULTS, TRIAGER, RESEARCHER, WORKER), "list_jobs"),
    ("GET", r"/v1/jobs/" + JOB, READS_ALL + (READS_RESULTS, TRIAGER, RESEARCHER, WORKER), "get_job"),
    # A triager releases only a job it decided to run, within a daily cap (jobs.py).
    ("POST", r"/v1/jobs/" + JOB + r"/release", (APPROVER, TRIAGER), "release"),
    ("POST", r"/v1/workers/heartbeat", (WORKER,), "heartbeat"),
    ("POST", r"/v1/workers/about", (WORKER,), "describe_machine"),
    # The part of the owner's settings that every machine works by, for the worker alone.
    ("GET", r"/v1/settings/worker", (WORKER,), "worker_settings"),
    ("GET", r"/v1/workers", READS_ALL + (READS_RESULTS,), "list_workers"),
    ("POST", r"/v1/workers/preferred", (APPROVER,), "prefer_machine"),
    ("POST", r"/v1/claims", (WORKER,), "claim"),
    ("POST", r"/v1/jobs/" + JOB + r"/renew", (WORKER,), "renew"),
    ("POST", r"/v1/jobs/" + JOB + r"/start", (WORKER,), "start"),
    ("POST", r"/v1/jobs/" + JOB + r"/report", (WORKER,), "report"),
    ("PUT", r"/v1/jobs/" + JOB + r"/transcript", (WORKER,), "put_transcript"),
    ("GET", r"/v1/jobs/" + JOB + r"/transcripts", READS_ALL, "list_transcripts"),
    ("GET", r"/v1/jobs/" + JOB + r"/transcript", READS_ALL, "get_transcript"),
    # Live output: the running round's transcript lines, posted as they appear.
    ("POST", r"/v1/jobs/" + JOB + r"/live", (WORKER,), "post_live"),
    ("GET", r"/v1/jobs/" + JOB + r"/live", READS_ALL, "get_live"),
    # Every session at work and how it is going, for the map in Terminals. The approver only, like the output of
    # a checked run's step: each answer holds lines of it.
    ("GET", r"/v1/sessions", (APPROVER,), "list_sessions"),
    ("PUT", r"/v1/jobs/" + JOB + r"/research_report", (WORKER,), "put_research_report"),
    ("GET", r"/v1/jobs/" + JOB + r"/research_report", READS_ALL + (RESEARCHER, WORKER), "get_research_report"),
    ("POST", r"/v1/jobs/" + JOB + r"/approve_plan", (APPROVER,), "approve_plan"),
    # The plan check (SPEC, Research, plans and checks). Only the service makes a check job; its worker stores the answer.
    ("PUT", r"/v1/jobs/" + JOB + r"/check_report", (WORKER,), "put_check_report"),
    ("GET", r"/v1/jobs/" + JOB + r"/check_report", READS_ALL, "get_check_report"),
    ("GET", r"/v1/jobs/" + JOB + r"/check_order", READS_ALL + (WORKER,), "get_check_order"),
    # The proposer records every candidate it looked at, added or skipped.
    ("POST", r"/v1/research_proposals", (RESEARCHER,), "research_proposal"),
    ("GET", r"/v1/research/watches", READS_ALL + (RESEARCHER,), "list_watches"),
    ("POST", r"/v1/research/watches", (APPROVER,), "add_watch"),
    ("POST", r"/v1/research/watches/(?P<watch_id>[^/]+)/remove", (APPROVER,), "remove_watch"),
    ("POST", r"/v1/events", (WORKER,), "post_events"),
    ("GET", r"/v1/events", READS_ALL + (TRIAGER,), "get_events"),
    ("GET", r"/v1/events/stream", READS_ALL, "stream_events"),
    ("GET", r"/v1/trajectory", READS_ALL, "get_trajectory"),
    # The Trash (SPEC, Trash, bell and what needs you).
    ("GET", r"/v1/trash", (APPROVER, READER), "get_trash"),
    ("POST", r"/v1/trash/(?P<trash_n>[0-9]{1,9})/restore", (APPROVER,), "restore_from_trash"),
    ("POST", r"/v1/trash/empty", (APPROVER,), "empty_trash"),
    # What the owner decided, and on what (SPEC, The trace).
    ("GET", r"/v1/decisions", READS_ALL, "get_decisions"),
    # What each run came to, over the last 14 days by default (SPEC, The trace).
    ("GET", r"/v1/run_outcomes", READS_ALL + (READS_RESULTS,), "get_run_outcomes"),
    # What failed and waits on someone (SPEC, When something fails).
    ("GET", r"/v1/attention", READS_ALL, "attention"),
    # What happened, for the bell, and how far it was read (SPEC, Trash, bell and what needs you).
    ("GET", r"/v1/notifications", READS_ALL, "get_notifications"),
    ("POST", r"/v1/notifications", (APPROVER,), "report_failed_action"),
    ("POST", r"/v1/notifications/seen", (APPROVER,), "mark_notifications_seen"),
    # One session for the merges a batch could not make (SPEC, Results and delivery).
    ("POST", r"/v1/fixes", (APPROVER,), "start_fix"),
    ("POST", r"/v1/jobs/" + JOB + r"/send_back", (APPROVER,), "send_back"),
    ("POST", r"/v1/triage_reports", (TRIAGER,), "triage_report"),
    # Every call triage and the proposer make, kept whole; the purpose is the role's.
    ("POST", r"/v1/background_passes", (TRIAGER, RESEARCHER), "background_pass"),
    ("POST", r"/v1/model_calls", (TRIAGER, RESEARCHER), "record_model_call"),
    ("GET", r"/v1/model_calls", READS_ALL, "list_model_calls"),
    ("GET", r"/v1/model_calls/(?P<call_n>[^/]+)", READS_ALL, "get_model_call"),
    ("GET", r"/v1/triage/mode", READS_ALL + (TRIAGER,), "get_triage_mode"),
    ("POST", r"/v1/triage/mode", (APPROVER,), "set_triage_mode"),
    ("POST", r"/v1/jobs/" + JOB + r"/reject", (APPROVER,), "reject"),
    ("POST", r"/v1/jobs/" + JOB + r"/requeue", (APPROVER,), "requeue"),
    ("POST", r"/v1/jobs/" + JOB + r"/cancel", (APPROVER,), "cancel"),
] + KEY_ROUTES + DELIVERY_ROUTES + SCOUT_ROUTES
modules.check(modules.installed(), route_roles(), [pattern for _, pattern, _, _ in ROUTES])
# A module's call is answered by its own service: `<module>.<method>`.
ROUTES += [(method, pattern, roles, module.name + "." + name)
           for module in modules.installed() for method, pattern, roles, name in module.service().ROUTES]
COMPILED_ROUTES = [(method, re.compile("^" + pattern + r"\Z"), roles, name) for method, pattern, roles, name in ROUTES]

CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")
UNIX_TIME_TEXT = re.compile(r"^[0-9]{1,11}\Z")


class NotStrictJson:
    """Stands in for a number strict JSON cannot carry (NaN, Infinity, a float that overflows,
    an integer too long to be a real value). No check accepts it, and json.dumps refuses it."""

    def __init__(self, text: str) -> None:
        self.text = text


def parse_json_body(text: str, int_max_digits: int, per_event: bool) -> Any:
    """json.loads without the parts of Python's JSON that browsers refuse.

    Everywhere a non-strict number makes the body bad JSON (400). On POST /v1/events it is
    replaced by NotStrictJson, so only the event that carries it is rejected and one bad event
    cannot hold a worker's outbox back behind it.
    """

    def not_strict(literal: str) -> Any:
        if per_event:
            return NotStrictJson(literal)
        raise ValueError("not strict JSON: " + literal)

    def parse_float(literal: str) -> Any:
        value = float(literal)
        return value if math.isfinite(value) else not_strict(literal)

    def parse_int(literal: str) -> Any:
        # Python 3.9 parses a long integer in quadratic time; nothing in the API needs one.
        return int(literal) if len(literal.lstrip("-")) <= int_max_digits else not_strict(literal)

    return json.loads(text, parse_constant=not_strict, parse_float=parse_float, parse_int=parse_int)


class Request:
    def __init__(self, handler: "RequestHandler", method: str, path: str, query: Dict[str, List[str]],
                 body: bytes) -> None:
        self.handler = handler
        self.method = method
        self.path = path
        self.query = query
        self.body = body
        self.caller: Optional[Caller] = None
        self.params: Dict[str, str] = {}
        self.stream_opened = False  # set once an event stream has sent its headers and logged itself

    def query_value(self, name: str) -> Optional[str]:
        values = self.query.get(name)
        if not values:
            return None
        if len(values) > 1:
            raise ServiceError(400, "invalid_query", {"param": name})
        return values[0]

    def query_int(self, name: str) -> Optional[int]:
        text = self.query_value(name)
        if text is None:
            return None
        value = validation.parse_non_negative_int(text)
        if value is None:
            raise ServiceError(400, "invalid_query", {"param": name})
        return value

    def query_unix_time(self, name: str) -> Optional[int]:
        """A unix time in seconds. query_int stops at 9 digits, and every time since 2001 has 10."""
        text = self.query_value(name)
        if text is None:
            return None
        if UNIX_TIME_TEXT.match(text) is None:
            raise ServiceError(400, "invalid_query", {"param": name})
        return int(text)

    def json_body(self, per_event: bool = False) -> Dict[str, Any]:
        if not self.body:
            return {}
        int_max_digits = int(self.handler.server.app.config["limits"]["json_int_max_digits"])  # type: ignore[attr-defined]
        try:
            value = parse_json_body(self.body.decode("utf-8"), int_max_digits, per_event)
        except (UnicodeDecodeError, ValueError):
            raise ServiceError(400, "bad_json")
        if not isinstance(value, dict):
            raise ServiceError(400, "bad_json")
        return value


class QueueApp(ScoutHandlers, DeliveryHandlers, KeyHandlers):
    """Routing, authentication and the role table. Holds no socket state."""

    def __init__(self, config: Dict[str, Any], jobs: JobService, keys: KeyRegistry, log_stream: TextIO) -> None:
        self.config = config
        self.jobs = jobs
        self.scouts = Scouts(jobs)
        self.films = self.scouts.films
        self.sessions = Sessions(jobs)
        self.modules = {module.name: module.service()(jobs) for module in modules.installed()}
        self.keys = keys
        self.confirmations = Confirmations(config["keys"], keys.clock)
        self.log_stream = log_stream
        self.log_lock = threading.Lock()
        self.stopping = threading.Event()
        self.streams_lock = threading.Lock()
        self.streams_open = 0
        # One thread per connection, and at most this many at once over the socket and the port together,
        # so open connections can never use up the process's threads or file descriptors.
        self.connection_slots = threading.BoundedSemaphore(int(config["max_connections"]))
        self.streams_by_key: Dict[str, int] = {}

    # -------------------------------------------------------------- logging

    def log(self, line: str) -> None:
        with self.log_lock:
            self.log_stream.write(line + "\n")
            self.log_stream.flush()

    def log_request(self, client: str, method: str, path: str, status: int, actor: str) -> None:
        shown_path = CONTROL_CHARACTERS.sub("?", path)[: self.config["log_path_max_chars"]]
        stamp = datetime.datetime.utcfromtimestamp(time.time()).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.log("{} {} {} {} {} {}".format(stamp, client, method, shown_path, status, actor))

    # -------------------------------------------------------------- dispatch

    def body_limit(self, handler_name: str) -> int:
        """Called only after the key and its role passed, so the large limits are open only to
        the role each route allows (worker for both)."""
        module, _, answer = handler_name.partition(".")
        if module in self.modules:
            return int(self.config[self.modules[module].LARGE_BODIES.get(answer, "max_body_bytes")])
        if handler_name in ("put_transcript", TRANSCRIPT_HANDLER):
            return int(self.config["transcript_max_bytes"])
        if handler_name == FILM_HANDLER:
            return int(self.config["films"]["video_max_bytes"])
        if handler_name == RESULT_HANDLER:
            return int(self.config["result_max_body_bytes"])
        if handler_name == "put_task_checks":
            return int(self.config["task_checks"]["max_body_bytes"])
        if handler_name == "post_live":
            return int(self.config["live_chunk_max_bytes"])
        if handler_name == "record_model_call":
            return int(self.config["model_calls"]["max_body_bytes"])
        if handler_name == "post_events":
            return int(self.config["events_max_body_bytes"])
        return int(self.config["max_body_bytes"])

    def authenticate(self, header: Optional[str]) -> Caller:
        if not header or not header.startswith("Bearer "):
            raise ServiceError(401, "unauthorized")
        caller = self.keys.authenticate(header[len("Bearer "):].strip())
        wait = self.keys.watch.wait_before_next(caller.source) if caller.role == SOURCE else None
        if wait is not None:
            raise ServiceError(429, "slow_down", {"retry_after": wait})
        return caller

    def _still_good(self, request: Request) -> bool:
        """Whether the key of an open stream still works. A stream lives for hours, a key may end meanwhile."""
        try:
            return self.keys.authenticate(request.handler.headers["Authorization"][len("Bearer "):].strip()) == request.caller
        except ServiceError:
            return False

    def route(self, method: str, path: str) -> Tuple[Tuple[str, ...], str, Dict[str, str]]:
        path_matched = False
        for route_method, pattern, roles, name in COMPILED_ROUTES:
            match = pattern.match(path)
            if match is None:
                continue
            path_matched = True
            if route_method == method:
                return roles, name, match.groupdict()
        if path_matched:
            raise ServiceError(405, "method_not_allowed")
        raise ServiceError(404, "not_found")

    def answer(self, handler_name: str, request: Request) -> Tuple[int, Any]:
        module, _, name = handler_name.partition(".")
        return getattr(self.modules[module], name)(request) if module in self.modules \
            else getattr(self, "h_" + handler_name)(request)

    def refuse(self, request: Request, reason_key: str, **fields: Any) -> None:
        self.jobs.record_access_refused(request.caller, request.method, request.path,
                                        request.params.get("job_id"), reason_key, **fields)

    # -------------------------------------------------------------- handlers

    def h_whoami(self, request: Request):
        caller = request.caller
        return 200, {"name": caller.name, "role": caller.role, "machine": caller.machine, "source": caller.source,
                     "can": list(caller.can), "repos": None if caller.repos is None else list(caller.repos),
                     "tasks_per_day": caller.tasks_per_day, "expires_at": self.keys.get(caller.name)["expires_at"],
                     "installation": self.jobs.store.installation}

    def h_add_job(self, request: Request):
        return 201, {"job": self.jobs.add_job(request.caller, request.json_body())}

    def h_list_jobs(self, request: Request):
        status_text = request.query_value("status")
        statuses = [s for s in status_text.split(",") if s] if status_text is not None else None
        machine = request.query_value("machine")
        view = request.query_value("view")
        return 200, {"jobs": self.jobs.list_jobs(statuses, request.caller.machine or machine, view)}

    def h_background_pass(self, request: Request):
        return 200, self.jobs.background_pass(request.caller, request.json_body())

    def h_attention(self, request: Request):
        return 200, self.jobs.attention()

    def h_get_notifications(self, request: Request):
        page = self.config["notifications"]
        limit = request.query_int("limit")
        limit = page["page_default"] if limit is None else limit
        if limit < 1:
            raise ServiceError(400, "invalid_query", {"param": "limit"})
        return 200, self.jobs.notifications(request.query_int("before"), min(limit, page["page_max"]))

    def h_report_failed_action(self, request: Request):
        return 200, self.jobs.report_failed_action(request.caller, request.json_body())

    def h_mark_notifications_seen(self, request: Request):
        return 200, self.jobs.mark_notifications_seen(request.caller, request.json_body())

    def h_list_sessions(self, request: Request):
        return 200, self.sessions.at_work()

    def _own_job(self, request: Request) -> str:
        """The job's id, for a caller that may see it. To a worker another machine's job is not there."""
        job_id = request.params["job_id"]
        if request.caller.machine is not None:
            self.jobs.require_seen_by(job_id, request.caller.machine)
        return job_id

    def h_get_job(self, request: Request):
        return 200, {"job": self.jobs.get_job(self._own_job(request))}

    def h_release(self, request: Request):
        return 200, {"job": self.jobs.release(request.caller, request.params["job_id"], request.json_body())}

    def h_worker_settings(self, request: Request):
        return 200, self.jobs.owner_settings.for_worker

    def h_heartbeat(self, request: Request):
        return 200, self.jobs.heartbeat(request.caller, request.json_body())

    def h_describe_machine(self, request: Request):
        answer = self.jobs.describe_machine(request.caller, request.json_body())
        problem = self.jobs.export_claude_logins()
        if problem:
            self.log(problem)
        return 200, answer

    def h_list_workers(self, request: Request):
        return 200, {"workers": self.jobs.list_workers(), "preferred": self.jobs.preferred_machines()}

    def h_prefer_machine(self, request: Request):
        return 200, {"preferred": self.jobs.prefer_machine(request.caller, request.json_body())}

    def h_claim(self, request: Request):
        # The machine is the key's; the body only says which kinds of job this worker can run.
        return 200, self.jobs.claim(request.caller, request.json_body())

    def h_renew(self, request: Request):
        return 200, self.jobs.renew(request.caller, request.params["job_id"])

    def h_start(self, request: Request):
        return 200, {"job": self.jobs.start(request.caller, request.params["job_id"], request.json_body())}

    def h_plan_assessment(self, request):
        return 200, self.jobs.plan_assessment(request.params["job_id"])

    def h_review_packet(self, request):
        return 200, self.jobs.review_packet(request.params["job_id"])

    def _after_decision(self, result):
        problem = self.jobs.export_run_outcomes()
        if problem:
            self.log(problem)
        return 200, result

    def h_graph_decision(self, request):
        return self._after_decision(self.jobs.graph_decision(
            request.caller, request.params["job_id"], request.params["decision"], request.json_body()))

    def h_assignment(self, request):
        return 200, self.jobs.assignment(request.caller, request.params["job_id"])

    def h_node_result(self, request):
        return 200, self.jobs.node_result(request.caller, request.params["job_id"], request.json_body())

    def h_answer(self, request):
        return 200, self.jobs.put_answer(request.caller, request.params["job_id"],
                                         int(request.params["seq"]), request.json_body())

    def h_preflight(self, request):
        return 200, self.jobs.preflight_history(request.params["job_id"])

    def h_put_task_checks(self, request):
        return 200, task_checks.put_orders(self.jobs, request.json_body())

    def h_next_task_check(self, request):
        return 200, task_checks.next_for(self.jobs, request.caller)

    def h_task_check_result(self, request):
        return 200, task_checks.finish(self.jobs, request.caller, request.json_body())

    def h_task_checks(self, request):
        return 200, task_checks.listed(self.jobs)

    def h_merge_concerns(self, request):
        return 200, self.jobs.merge_concerns(request.params["job_id"])

    def h_final_reports(self, request):
        return 200, self.jobs.final_reports(request.params["job_id"])

    def h_final_report(self, request):
        return 200, self.jobs.final_reports(request.params["job_id"], int(request.params["attempt"]),
                                            int(request.params["round"]))

    def h_report(self, request: Request):
        job = self.jobs.report(request.caller, request.params["job_id"], request.json_body())
        # The file other software reads follows every report. The report has landed
        # either way: a file that cannot be written is logged and written again with the next.
        problem = self.jobs.export_run_outcomes()
        if problem:
            self.log(problem)
        return 200, {"job": job}

    def h_get_run_outcomes(self, request: Request):
        statuses = request.query_value("status")
        return 200, self.jobs.read_run_outcomes(
            since=request.query_unix_time("since"), statuses=statuses.split(",") if statuses else None,
            job_id=request.query_value("job"))

    def h_put_transcript(self, request: Request):
        job_id = request.params["job_id"]
        if not validation.is_job_id(job_id):
            raise ServiceError(404, "job_not_found")
        session_id = request.query_value("session_id")
        if session_id is None or not validation.is_session_id(session_id):
            raise ServiceError(400, "invalid_query", {"param": "session_id"})
        round_number = request.query_int("round")
        if round_number is None:
            raise ServiceError(400, "invalid_query", {"param": "round"})
        if request.query_int("seq") is not None:
            return 200, self.jobs.graph_stream(request, None)
        stored = self.jobs.store_transcript(request.caller, job_id, session_id, round_number, request.body)
        return 200, {"stored": stored}

    def h_list_transcripts(self, request: Request):
        return 200, {"transcripts": self.jobs.list_transcripts(request.params["job_id"])}

    def h_get_transcript(self, request: Request):
        job_id = request.params["job_id"]
        if not validation.is_job_id(job_id):
            raise ServiceError(404, "job_not_found")
        if request.query_int("seq") is not None:
            return 200, self.jobs.read_graph_stream(request, True)
        data = self.jobs.read_transcript(job_id, request.query_int("attempt"), request.query_int("round"))
        return 200, data

    def h_post_live(self, request: Request):
        round_number, offset = request.query_int("round"), request.query_int("offset")
        if round_number is None:
            raise ServiceError(400, "invalid_query", {"param": "round"})
        if offset is None:
            raise ServiceError(400, "invalid_query", {"param": "offset"})
        if request.query_int("seq") is not None:
            return 200, self.jobs.graph_stream(request, offset)
        return 200, self.jobs.store_live_output(request.caller, request.params["job_id"], round_number, offset,
                                                request.body)

    def h_get_live(self, request: Request):
        if request.query_int("seq") is not None:
            return 200, self.jobs.read_graph_stream(request, False)
        return 200, self.jobs.read_live_output(request.params["job_id"], request.query_int("attempt"),
                                               request.query_int("round"), request.query_int("after") or 0)

    def h_post_events(self, request: Request):
        return 200, {"results": self.jobs.append_worker_events(request.caller, request.json_body(per_event=True))}

    def _event_query(self, request: Request) -> Tuple[int, Optional[str]]:
        after = request.query_int("after") or 0
        job_id = request.query_value("job")
        if job_id is not None and not validation.is_job_id(job_id):
            raise ServiceError(400, "invalid_query", {"param": "job"})
        return after, job_id

    def h_get_events(self, request: Request):
        after, job_id = self._event_query(request)
        limit = request.query_int("limit")
        if limit is None:
            limit = self.config["events_page_default"]
        if limit < 1:
            raise ServiceError(400, "invalid_query", {"param": "limit"})
        events = self.jobs.read_events(after, job_id, min(limit, self.config["events_page_max"]),
                                       request.query_value("subject"))
        return 200, {"events": events, "last_seq": events[-1]["seq"] if events else after}

    def h_get_trash(self, request: Request):
        return 200, self.jobs.read_trash()

    def h_restore_from_trash(self, request: Request):
        return 200, self.jobs.restore_from_trash(request.caller, request.params["trash_n"])

    def h_empty_trash(self, request: Request):
        return 200, self.jobs.empty_trash(request.caller, request.json_body())

    def h_get_decisions(self, request: Request):
        page = self.config["decisions"]
        limit = request.query_int("limit")
        limit = page["page_default"] if limit is None else limit
        if limit < 1:
            raise ServiceError(400, "invalid_query", {"param": "limit"})
        return 200, self.jobs.read_decisions(request.query_int("after") or 0, request.query_unix_time("since") or 0,
                                             min(limit, page["page_max"]))

    def h_get_trajectory(self, request: Request):
        return 200, self.jobs.trajectory(request.query_value("ref"))

    def h_start_fix(self, request: Request):
        answer = self.jobs.start_fix(request.caller, request.json_body())
        return (201 if answer["jobs"] else 200), answer

    def h_put_research_report(self, request: Request):
        stored = self.jobs.store_research_report(request.caller, request.params["job_id"], request.json_body())
        return 200, {"stored": stored}

    def h_get_research_report(self, request: Request):
        answer = self.jobs.read_research_report(self._own_job(request), request.query_int("attempt"))
        return 200, dict(answer, film=self.films.of_plan(request.params["job_id"], answer["attempt"]))

    def h_put_check_report(self, request: Request):
        stored = self.jobs.store_check_report(request.caller, request.params["job_id"], request.json_body())
        return 200, {"stored": stored}

    def h_get_check_report(self, request: Request):
        return 200, self.jobs.read_check_report(request.params["job_id"], request.query_int("attempt"))

    def h_get_check_order(self, request: Request):
        return 200, self.jobs.read_check_order(self._own_job(request))

    def h_approve_plan(self, request: Request):
        return 200, self.jobs.approve_plan(request.caller, request.params["job_id"], request.json_body())

    def h_research_proposal(self, request: Request):
        return 201, self.jobs.record_proposal(request.caller, request.json_body())

    def h_list_watches(self, request: Request):
        return 200, self.jobs.list_watches()

    def h_add_watch(self, request: Request):
        return 201, {"watch": self.jobs.add_watch(request.caller, request.json_body())}

    def h_remove_watch(self, request: Request):
        request.json_body()
        return 200, {"watch": self.jobs.remove_watch(request.caller, request.params["watch_id"])}

    def h_get_triage_mode(self, request: Request):
        return 200, self.jobs.triage_mode()

    def h_set_triage_mode(self, request: Request):
        return 200, self.jobs.set_triage_mode(request.caller, request.json_body())

    def h_triage_report(self, request: Request):
        return 200, self.jobs.triage_report(request.caller, request.json_body())

    def h_record_model_call(self, request: Request):
        return 201, self.jobs.record_model_call(request.caller, request.json_body())

    def h_list_model_calls(self, request: Request):
        purposes = request.query_value("purpose")
        return 200, self.jobs.list_model_calls(request.query_unix_time("since"),
                                               purposes.split(",") if purposes else None, request.query_int("limit"))

    def h_get_model_call(self, request: Request):
        return 200, self.jobs.read_model_call(request.params["call_n"])

    def h_send_back(self, request: Request):
        return 200, {"job": self.jobs.send_back(request.caller, request.params["job_id"], request.json_body())}

    def h_reject(self, request: Request):
        return self._after_decision({"job": self.jobs.reject(request.caller, request.params["job_id"], request.json_body())})

    def h_requeue(self, request: Request):
        request.json_body()
        return self._after_decision({"job": self.jobs.requeue(request.caller, request.params["job_id"])})

    def h_cancel(self, request: Request):
        return self._after_decision({"job": self.jobs.cancel(request.caller, request.params["job_id"], request.json_body())})

    def stream_events(self, request: Request) -> None:
        """Server-sent events. Each poll opens a short read and closes it, so the stream never
        holds a database lock while it waits. It ends when the client goes or the server stops."""
        after, job_id = self._event_query(request)
        last_event_id = request.handler.headers.get("Last-Event-ID")
        if last_event_id is not None:
            parsed = validation.parse_non_negative_int(last_event_id.strip())
            if parsed is None:
                raise ServiceError(400, "invalid_query", {"param": "Last-Event-ID"})
            after = parsed
        key_name = request.caller.name
        with self.streams_lock:
            # Streams are long-lived, so they get a cap of their own below the connection cap:
            # short calls (renew, approve) always find a free connection.
            if (self.streams_open >= int(self.config["max_event_streams"])
                    or self.streams_by_key.get(key_name, 0) >= int(self.config["max_event_streams_per_key"])):
                raise ServiceError(503, "too_many_streams")
            self.streams_open += 1
            self.streams_by_key[key_name] = self.streams_by_key.get(key_name, 0) + 1
        try:
            self._stream_events(request, after, job_id)
        finally:
            with self.streams_lock:
                self.streams_open -= 1
                self.streams_by_key[key_name] -= 1
                if not self.streams_by_key[key_name]:
                    del self.streams_by_key[key_name]

    def _stream_events(self, request: Request, after: int, job_id: Optional[str]) -> None:
        handler = request.handler
        # Headers go out at once, before the first read of the trace, so a client (and the UI's
        # proxy) knows the stream is open even when there is nothing to send yet.
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("X-Accel-Buffering", "no")
        handler.end_headers()
        request.stream_opened = True
        self.log_request(handler.client_address[0], request.method, request.path, 200, request.caller.name)
        connection: socket.socket = handler.connection
        page = int(self.config["events_page_max"])
        poll_seconds = float(self.config["sse_poll_seconds"])
        keepalive_seconds = float(self.config["sse_keepalive_seconds"])
        try:
            handler.wfile.write(b": connected\n\n")
            next_keepalive = time.monotonic() + keepalive_seconds
            while not self.stopping.is_set():
                events = self.jobs.read_events(after, job_id, page)
                quiet = time.monotonic() >= next_keepalive
                if (events or quiet) and not self._still_good(request):
                    return
                for event in events:
                    payload = "id: {}\ndata: {}\n\n".format(
                        event["seq"], json.dumps(event, separators=(",", ":"), allow_nan=False))
                    handler.wfile.write(payload.encode("utf-8"))
                    after = event["seq"]
                if quiet:
                    self.keys.watch.used(request.caller.name)
                    handler.wfile.write(b": keepalive\n\n")
                    next_keepalive = time.monotonic() + keepalive_seconds
                if len(events) == page:
                    continue
                readable, _, _ = select.select([connection], [], [], poll_seconds)
                if readable and not connection.recv(4096):
                    return  # the client closed its side
        except (BrokenPipeError, ConnectionResetError, OSError):
            return
