"""Fakes for the loop's boundaries: the service's HTTP API and the pull request opener.

FakeService keeps jobs in memory and applies the state rules (SPEC, A job and its states) that a
worker can observe (start, report, renew), so the loop is tested against the contract
rather than against canned answers."""

from __future__ import annotations

import copy
import hashlib
import json
import time
from typing import Any, Dict, List, Optional

from worker.pull_requests import PullRequestOpener
from worker.service_client import ServiceClient, ServiceError


def make_job(job_id="jb_0123456789ab", attempt=1, repo="octo/demo", **fields) -> Dict[str, Any]:
    job = {
        "id": job_id, "title": "Add a greeting", "prompt": "Add a GREETING file that says hello.",
        "repo": repo, "base_branch": None, "pin_machine": None, "task_ref": "ABC-1", "source": "cli",
        "status": "queued", "stalled": False, "machine": None, "lease_until": None, "attempt": attempt,
        "round": 0, "branch": "lightkeeper/%s-%d" % (job_id, attempt), "session_id": None,
        "pr_url": None, "head_sha": None, "head_repo": None, "feedback": None, "note": None,
        "how": None, "delivered_sha": None, "base_sha": None, "delivered_as": None,
        "created_at": 1, "updated_at": 1, "released_at": 1, "started_at": None,
    }
    job.update(fields)
    return job


class FakeService(ServiceClient):
    def __init__(self, machine: str = "buildbox"):
        self.machine = machine
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self.claims: List[Dict[str, Any]] = []
        self.calls: List[tuple] = []
        self.answers = []
        self.events: List[Dict[str, Any]] = []
        self.transcripts: List[Dict[str, Any]] = []
        self.reports: List[Dict[str, Any]] = []
        # Research reports stored per (job, attempt), and a refusal to answer with instead.
        self.research_reports: Dict[tuple, Dict[str, Any]] = {}
        self.research_report_error: Optional[ServiceError] = None
        # The plan check: the order a check job is given, and its stored reports.
        self.check_order: Optional[Dict[str, Any]] = None
        self.check_reports: Dict[tuple, Dict[str, Any]] = {}
        self.check_report_error: Optional[ServiceError] = None
        # Results by (job, commit), a refusal to answer with instead, and what the deliveries were reported as.
        self.results: Dict[tuple, Dict[str, Any]] = {}
        self.result_error: Optional[ServiceError] = None
        self.delivery_reports: List[Dict[str, Any]] = []
        self.films: List[tuple] = []
        self.film_videos: List[tuple] = []
        self.renew_error: Optional[ServiceError] = None
        self.renew_error_only_while_running = False
        self.renew_count = 0
        self.unreachable = False
        # Names of calls that fail as unreachable while the rest answer (a flaky link).
        self.unreachable_calls: set = set()
        self.learnings: List[Dict[str, Any]] = []
        self.learnings_refused: Optional[ServiceError] = None

    # --- test setup -------------------------------------------------------------------

    def add_job(self, job: Dict[str, Any]) -> Dict[str, Any]:
        self.jobs[job["id"]] = job
        return job

    def offer(self, job_id: str, resume: bool = False, feedback: Optional[str] = None) -> None:
        self.claims.append({"job_id": job_id, "resume": resume, "feedback": feedback})

    def kinds(self) -> List[str]:
        return [event["kind"] for event in self.events]

    def events_of(self, kind: str) -> List[Dict[str, Any]]:
        return [event for event in self.events if event["kind"] == kind]

    # --- the API ----------------------------------------------------------------------

    def _check(self, name, *args):
        self.calls.append((name,) + args)
        if self.unreachable or name in self.unreachable_calls:
            from worker.service_client import ServiceUnreachable
            raise ServiceUnreachable("fake service is down")

    def _job(self, job_id: str) -> Dict[str, Any]:
        if job_id not in self.jobs:
            raise ServiceError(404, "not_found", "no such job")
        return self.jobs[job_id]

    def whoami(self):
        self._check("whoami")
        return {"name": "worker-" + self.machine, "role": "worker", "machine": self.machine}

    def heartbeat(self, repos):
        self._check("heartbeat", list(repos))
        return {"machine": self.machine, "now": time.time()}

    def claim(self):
        self._check("claim")
        if not self.claims:
            return {"job": None}
        offer = self.claims.pop(0)
        job = self._job(offer["job_id"])
        job.update(status="claimed", machine=self.machine, lease_until=time.time() + 60)
        if offer["feedback"] is not None:
            job["feedback"] = offer["feedback"]
        return {"job": copy.deepcopy(job), "resume": offer["resume"], "feedback": offer["feedback"]}

    def get_job(self, job_id):
        self._check("get_job", job_id)
        return copy.deepcopy(self._job(job_id))

    def list_jobs(self, statuses=None, machine=None):
        self._check("list_jobs", statuses, machine)
        return [copy.deepcopy(job) for job in self.jobs.values()
                if (not statuses or job["status"] in statuses) and (machine is None or job["machine"] == machine)]

    def renew(self, job_id):
        self._check("renew", job_id)
        self.renew_count += 1
        running = self.jobs.get(job_id, {}).get("status") == "running"
        if self.renew_error is not None and (running or not self.renew_error_only_while_running):
            raise self.renew_error
        return {"lease_until": time.time() + 60}

    def start(self, job_id, session_id, branch):
        self._check("start", job_id, session_id, branch)
        job = self._job(job_id)
        if job["status"] != "claimed" or job["machine"] != self.machine:
            raise ServiceError(409, "wrong_state", "job is %s" % job["status"])
        if branch != job["branch"]:
            raise ServiceError(400, "bad_branch", "branch must be the job's")
        if job["round"] > 0 and session_id != job["session_id"]:
            raise ServiceError(400, "bad_session", "session must be the stored one")
        job.update(status="running", session_id=session_id)
        return {"job": copy.deepcopy(job)}

    def report(self, job_id, body):
        self._check("report", job_id, copy.deepcopy(body))
        job = self._job(job_id)
        if job["status"] != "running":
            raise ServiceError(409, "wrong_state", "job is %s" % job["status"])
        self.reports.append(dict(body, job_id=job_id, round=job["round"]))
        if body["outcome"] == "research":
            if job.get("kind") != "research":
                raise ServiceError(409, "wrong_kind", "not a research job")
            if (job_id, job["attempt"]) not in self.research_reports:
                raise ServiceError(409, "no_research_report", "no report stored")
            # The service decides the status from the stored report's verdict.
            verdict = self.research_reports[(job_id, job["attempt"])]["report"].get("verdict")
            job.update(status="declined" if verdict == "decline" else "reported", note=body.get("note"))
            return {"job": copy.deepcopy(job)}
        if body["outcome"] == "check":
            if job.get("kind") != "check":
                raise ServiceError(409, "wrong_kind", "not a check job")
            if (job_id, job["attempt"]) not in self.check_reports:
                raise ServiceError(409, "no_check_report", "no check report stored")
            job.update(status="checked", note=body.get("note"))
            return {"job": copy.deepcopy(job)}
        if body["outcome"] == "fix":
            if job.get("kind") != "fix":
                raise ServiceError(409, "wrong_kind", "not a fix")
            job.update(status="handled")
            return {"job": copy.deepcopy(job)}
        if job.get("kind", "code") != "code" and body["outcome"] == "ready":
            raise ServiceError(409, "wrong_kind", "only a coding job ends as a result")
        if body["outcome"] == "ready":
            stored = self.results.get((job_id, body["head_sha"]))
            if stored is None:
                raise ServiceError(409, "no_result", "no result stored for that commit")
            job.update(head_sha=body["head_sha"], base_sha=stored["base_sha"])
            job.update(status=self.resting(job))
        else:
            job.update(status=self.resting(job) if job["round"] > 0 else "failed", note=body.get("note"))
        return {"job": copy.deepcopy(job)}

    @staticmethod
    def resting(job):
        return "pr_open" if job["pr_url"] and job["delivered_sha"] == job["head_sha"] else "in_review"

    def put_result(self, job_id, body):
        self._check("put_result", job_id, copy.deepcopy(body))
        self._job(job_id)
        if self.result_error is not None:
            raise self.result_error
        stored = self.results.setdefault((job_id, body["head_sha"]), copy.deepcopy(body))
        if stored != body:
            raise ServiceError(409, "result_conflict", "another result is stored for that commit")
        return {"stored": {"head_sha": body["head_sha"], "sha256": "ab" * 32}}

    def claim_delivery(self):
        self._check("claim_delivery")
        job = next((job for job in self.jobs.values() if job["status"] == "delivering" and not job["lease_until"]), None)
        if job is None:
            return {"delivery": None}
        job["lease_until"] = time.time() + 60
        result = self.results[(job["id"], job["head_sha"])]
        return {"delivery": dict(
            {key: job[key] for key in ("attempt", "round", "repo", "head_repo", "branch", "how", "base_sha", "head_sha",
                                       "delivered_sha", "pr_url", "feedback", "prompt", "task_ref")},
            job_id=job["id"], origin=job.get("origin"), title=result["title"], summary=result["summary"],
            base_branch=result["base_branch"], lease_until=job["lease_until"])}

    def renew_delivery(self, job_id, head_sha):
        self._check("renew_delivery", job_id, head_sha)
        if self._job(job_id)["status"] != "delivering":
            raise ServiceError(409, "wrong_state", "no longer delivering")
        return {"lease_until": time.time() + 60}

    def report_delivery(self, job_id, body):
        self._check("report_delivery", job_id, copy.deepcopy(body))
        job = self._job(job_id)
        self.delivery_reports.append(dict(body, job_id=job_id))
        job["lease_until"] = None
        if body["outcome"] == "failed":
            job.update(status=self.resting(job), note=body["reason"])
        else:
            job.update(delivered_sha=body["head_sha"], pr_url=body.get("pr_url") or job["pr_url"],
                       status={"branch": "delivered", "pull_request": "pr_open", "merge": "merging"}[job["how"]])
        return {"job": copy.deepcopy(job)}

    def post_live(self, job_id, round_number, offset, data, **execution):
        """Live output: held per (job, round), appended only at the right offset."""
        self._check("post_live", job_id, round_number, offset)
        error = getattr(self, "live_error", None)
        if error is not None:
            raise error
        if not hasattr(self, "live"):
            self.live = {}
        key = (job_id, round_number) + tuple(execution.values())
        held = self.live.get(key, b"")
        if offset == len(held):
            held += data
            self.live[key] = held
        return {"size": len(held)}

    def put_answer(self, job_id, seq, body):
        self._check("put_answer", job_id, seq)
        self.answers.append((job_id, seq, body))
        import base64
        offset = body["offset"] + len(base64.b64decode(body["data"]))
        return {"stored": offset == body["total"], "offset": offset}

    def put_transcript(self, job_id, session_id, round_number, data, **execution):
        self._check("put_transcript", job_id, session_id, round_number)
        job = self._job(job_id)
        stored = {"attempt": job["attempt"], "round": round_number, "bytes": len(data),
                  "sha256": hashlib.sha256(data).hexdigest()}
        self.transcripts.append(dict(stored, job_id=job_id, session_id=session_id, data=data, **execution))
        return {"stored": stored}

    def put_research_report(self, job_id, report):
        self._check("put_research_report", job_id, copy.deepcopy(report))
        job = self._job(job_id)
        if job.get("kind") != "research" or job["status"] != "running":
            raise ServiceError(409, "wrong_state", "job is %s" % job["status"])
        if self.research_report_error is not None:
            raise self.research_report_error
        digest = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
        stored = {"attempt": job["attempt"], "sha256": digest, "blocks": len(report.get("blocks") or []),
                  "tickets": sum(len(block.get("tickets") or []) for block in report.get("blocks") or [])}
        existing = self.research_reports.get((job_id, job["attempt"]))
        if existing is not None and existing["sha256"] != digest:
            raise ServiceError(409, "report_conflict", "a different report is stored")
        self.research_reports[(job_id, job["attempt"])] = dict(stored, report=copy.deepcopy(report))
        return {"stored": stored}

    def get_research_report(self, job_id):
        self._check("get_research_report", job_id)
        stored = self.research_reports.get((job_id, self._job(job_id)["attempt"]))
        if stored is None:
            raise ServiceError(404, "report_not_found", "none")
        return copy.deepcopy(stored)

    def put_film_video(self, kind, subject_id, data):
        self._check("put_film_video", kind, subject_id)
        self.film_videos.append((kind, subject_id, data))
        return {"stored": {}}

    def put_film(self, kind, subject_id, body):
        self._check("put_film", kind, subject_id)
        self.films.append((kind, subject_id, body))
        return {"film": {}}

    def get_check_order(self, job_id):
        self._check("get_check_order", job_id)
        self._job(job_id)
        if self.check_order is None:
            raise ServiceError(409, "wrong_kind", "not a check job")
        return copy.deepcopy(self.check_order)

    def put_check_report(self, job_id, report):
        self._check("put_check_report", job_id, copy.deepcopy(report))
        job = self._job(job_id)
        if job.get("kind") != "check" or job["status"] != "running":
            raise ServiceError(409, "wrong_state", "job is %s" % job["status"])
        if self.check_report_error is not None:
            raise self.check_report_error
        digest = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
        failed = (report.get("merge_conflicts") or report.get("conflicts") or any(
            entry["result"] == "unmet" for run in report["runs"] for entry in run["criteria"]))
        stored = {"attempt": job["attempt"], "sha256": digest, "verdict": "fail" if failed else "pass"}
        self.check_reports[(job_id, job["attempt"])] = dict(stored, report=copy.deepcopy(report))
        return {"stored": stored}

    def post_events(self, events):
        # The kinds go into the call log so a test can tell what arrived before which call.
        self._check("post_events", len(events), [event["kind"] for event in events])
        received_at = time.time()
        self.events.extend(dict(copy.deepcopy(event), received_at=received_at) for event in events)
        return {"results": [{"id": event["id"], "status": "accepted"} for event in events]}

    def post_learnings(self, body):
        self._check("post_learnings")
        if self.learnings_refused:
            raise self.learnings_refused
        self.learnings.append(copy.deepcopy(body))
        return {"learnings": [1]}

    def next_task_check(self):
        # Nothing to check; tests/worker/test_loop.py and test_preflight.py give it one.
        return {"check": None}

    def task_check_result(self, body):
        return {"recorded": True}

    def claim_dump_run(self):
        # Nor brain dumps; tests/worker/test_task_lake.py has theirs.
        return {"run": None}

    def claim_scout_run(self, heads=None, found=None):
        # No scouts here; tests/worker/test_scouts.py has the fake that has them.
        return {"run": None}

    # --- what approvers do between rounds ---------------------------------------------

    def accept(self, job_id: str, how: str = "pull_request") -> None:
        job = self._job(job_id)
        assert job["status"] == "in_review", job["status"]
        job.update(status="delivering", how=how, lease_until=None)

    def send_back(self, job_id: str, note: str) -> None:
        job = self._job(job_id)
        job.update(status="changes_requested", round=job["round"] + 1, feedback=note)


class FakePullRequestOpener(PullRequestOpener):
    def __init__(self, number: int = 7):
        self.number = number
        self.created: List[Dict[str, str]] = []
        self.comments: List[Dict[str, str]] = []
        self.bases: List[tuple] = []
        self.fail_with: Optional[Exception] = None
        self.signed_in = True

    def available(self):
        return self.signed_in

    def base_of(self, pr_url):
        return self.bases[-1][1] if self.bases else "main"

    def create(self, repo, base, head, title, body, head_owner=None):
        if self.fail_with:
            raise self.fail_with
        self.created.append({"repo": repo, "base": base, "head": head, "title": title, "body": body,
                             "head_owner": head_owner})
        return "https://github.com/%s/pull/%d" % (repo, self.number)

    def comment(self, pr_url, body):
        if self.fail_with:
            raise self.fail_with
        self.comments.append({"pr_url": pr_url, "body": body})

    def set_base(self, pr_url, base):
        if self.fail_with:
            raise self.fail_with
        self.bases.append((pr_url, base))
