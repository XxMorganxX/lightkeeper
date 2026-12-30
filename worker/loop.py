"""The worker's claim loop (SPEC, The worker), run by several lanes side by side. Each lane:

1. Heartbeat, flush the outbox, clean up worktrees of finished jobs, claim.
2. New run: fetch, add a worktree on the job's branch from origin/<base>, run the setup
   command, write settings and prompt, pick a session, start. Feedback round: same
   worktree, same session, the feedback prompt.
3. Run claude with the turn timeout, renewing the lease and heartbeating on a timer. A
   refused renewal (409, 404) kills the run, uploads the transcript if a turn ran, removes
   the worktree and stops without reporting.
4. Decide the outcome (SPEC, The trace); record permission_denials as tool.denied.
5. On success: check the .git pointer, make everything that changed into one commit, keep it as a
   bundle in the run's folder and give the service the change to show (results.py). Nothing leaves.
6. Upload the transcript, then report the run as ready. What was accepted is taken out of this
   machine by a thread of its own (delivery.py), and by nothing else.

A plan check (SPEC, Research, plans and checks) takes steps 1 to 4 in a worktree at the base branch with no
branch of its own, after the worker has merged the plan's runs with git's object commands and
written what it found into the work order. Step 5 is replaced by uploading the check report. It
has a coding run's sandbox and tools; nothing it changes is kept, and its worktree is removed as
soon as the job is reported.

A research job (SPEC, Research, plans and checks) takes steps 1 to 4 with a reading folder beside the worktree, the
read-only tool list and the report's schema; step 5 is replaced by uploading the report, and its
worktrees are removed as soon as the job is reported, whatever the ending. It never commits.

Every step is a worker.* event with machine-readable detail. On start, a turn an earlier
worker process left running is killed, and a job this machine had claimed or was running is
reported failed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence

from . import outcome as outcomes
from . import again
from . import bundles
from . import caches
from . import fixes
from . import notes_server
from . import plan_check
from . import premise
from . import processes
from . import research
from . import results
from . import run_settings
from .about import MachineReporter
from .claude_runner import ClaudeRunner, TurnRequest, TurnResult, kill_process_group, result_in
from .codex import Codex
from .lanes import AtWork, Asking
from .final_answer import AnswerSpool, original
from .config import PUBLIC_REPORT_FIELDS, MachineConfig, WorkerConfig, child_environment
from .delivery import Deliveries
from .git_workspace import (JOB_BRANCH_PATTERN, SHA_PATTERN, Git, GitError, GitTampered, WorktreeRecord,
                            is_safe_branch_name)
from .outbox import Outbox
from .plan_films import PlanFilms
from .hook import DENIED_RECORD
from .pull_requests import PullRequestOpener
from .held_repos import HeldRepos, named_in
from .repos import fork_url, same_slug, setup_command_for
from .room import Room
from .run_folder import RunFolder
from .slugs import is_valid_slug
from .stamp import checkout_state, code_version
from .service_client import ServiceClient, ServiceError, ServiceUnreachable
from .task_lake import TaskLakeRuns
from .scouts import ScoutRuns
from .discussions import DiscussionTurns
from .learnings import Learnings
from .live_output import LiveOutputTail
from .transcripts import command_receipts, find_transcript, last_assistant_text

log = logging.getLogger("lightkeeper.worker")

# The end of the name of a run's own clone, beside its worktree in worktrees_dir.
OWN_CLONE = ".clone"
JOB_ID_PATTERN = re.compile(r"^jb_[0-9a-f]{12}$")
FINISHED_STATUSES = ("merged", "delivered", "rejected", "cancelled")
# While a job is in one of these its attempt has a result that somebody may still accept, or already did.
KEPT_STATUSES = ("in_review", "delivering", "pr_open", "merging", "changes_requested")
KIND_CODE, KIND_RESEARCH, KIND_CHECK, KIND_FIX = "code", "research", "check", "fix"
# The kinds that end as a stored answer and land nothing: research and the plan check. For each: the outcome
# reported, the key its answer waits under when the service is
# down, where the run folder notes that it was stored, and its words in config.json.
ANSWER_KINDS = {
    KIND_RESEARCH: {"outcome": "research", "pending": "research_report", "stored": "research_report_sha256",
                    "step": "research_report", "no_answer": "research_no_answer",
                    "refused": "research_report_refused", "restarted": "worker_restarted_after_report",
                    "done": "cleanup_research_done", "resumed": "research_resumed", "config": "research_"},
    KIND_CHECK: {"outcome": "check", "pending": "check_report", "stored": "check_report_sha256",
                 "step": "check_report", "no_answer": "check_no_answer",
                 "refused": "check_report_refused", "restarted": "worker_restarted_after_check_report",
                 "done": "cleanup_check_done", "resumed": "check_resumed", "config": "check_"},
}
# Such a run's worktrees outlive its report only while the job is still this machine's.
ACTIVE_STATUSES = ("claimed", "running")
# The kinds with one round, whose worktrees go when it ends. For each, the reason given.
ONE_ROUND_KINDS = dict({kind: words["done"] for kind, words in ANSWER_KINDS.items()}, **{KIND_FIX: "cleanup_fix_done"})


def job_kind(job: Dict[str, Any]) -> str:
    """`code` when the job does not say."""
    return job.get("kind") or KIND_CODE
# A renewal answered with one of these means the job is no longer this machine's to run.
LEASE_LOST_STATUSES = (401, 403, 404, 409)


class FailureNote(str):
    """The sentence a failed report carries, with the key of that sentence in config
    `failure_notes`. The service keeps the key as the run's failure mode, so failures can be
    counted by kind and not only read (SPEC, The trace)."""

    def __new__(cls, text: str, key: str) -> "FailureNote":
        note = super().__new__(cls, text)
        note.key = key
        return note

    def __getnewargs__(self):
        # A copy (a report body is copied and written to disk as JSON) keeps the key.
        return (str(self), self.key)


class RoundFailed(Exception):
    """A round that cannot succeed, with the note to report."""

    def __init__(self, note: str):
        super().__init__(note)
        self.note = note


class LeaseLost(Exception):
    """The service said the job is no longer this machine's: stop, and hand nothing in."""


class PreparedRun:
    def __init__(self, job: Dict[str, Any], folder: RunFolder, record: WorktreeRecord, session_id: str,
                 resume: bool, base_branch: str, since_sha: str, feedback: str):
        self.job = job
        self.folder = folder
        self.record = record
        self.session_id = session_id
        self.resume = resume
        self.base_branch = base_branch
        self.since_sha = since_sha
        self.feedback = feedback
        self.round_number = int(job["round"])
        self.kind = job_kind(job)
        self.execution = {}
        self.pending_failure: Optional[str] = None
        self.started = False
        # When this round's turn began: what the agent wrote before it belongs to an earlier round.
        self.turn_started_at: Optional[float] = None
        self.renewer: Optional["LeaseRenewer"] = None
        self.stop_turn = threading.Event()

    @property
    def job_id(self) -> str:
        return self.job["id"]

    @property
    def is_research(self) -> bool:
        return self.kind == KIND_RESEARCH

    @property
    def answers(self) -> Optional[Dict[str, str]]:
        """Set for a run that ends as a stored answer and lands nothing (research, plan check)."""
        return ANSWER_KINDS.get(self.kind)


class LeaseRenewer(threading.Thread):
    """Renews the lease while the job is worked on. If the service says the job is no
    longer ours, it asks the runner to kill the turn. It also heartbeats, so a machine busy
    with a long turn still shows as on (SPEC, Machines, best placed) rather than as silent, and
    calls `on_tick` (the outbox flush), so the hook's events reach the lantern room while
    the turn runs instead of after the round."""

    def __init__(self, client: ServiceClient, job_id: str, interval_seconds: float, stop_turn: threading.Event,
                 heartbeat_repos: Optional[Sequence[str]] = None, on_tick: Optional[Callable[[], None]] = None,
                 renews: bool = True):
        super().__init__(daemon=True, name="lease-renewer")
        self._renews = renews  # False for work after its job is over: the machine only says that it is here
        self._client = client
        self._job_id = job_id
        self._interval = interval_seconds
        self._stop_turn = stop_turn
        self._heartbeat_repos = list(heartbeat_repos) if heartbeat_repos is not None else None
        self._on_tick = on_tick
        self._halt = threading.Event()
        self.lost_status: Optional[int] = None
        self.failures = 0

    def run(self) -> None:
        while not self._halt.wait(self._interval):
            if self._heartbeat_repos is not None:
                try:
                    self._client.heartbeat(self._heartbeat_repos)
                except Exception:  # noqa: BLE001 - a missed heartbeat only makes the machine look off
                    pass
            try:
                if self._renews:
                    self._client.renew(self._job_id)
            except ServiceError as error:
                if error.status in LEASE_LOST_STATUSES:
                    self.lost_status = error.status
                    self._stop_turn.set()
                    return
                self.failures += 1
            except Exception:  # noqa: BLE001 - unreachable: keep working; a running job only stalls
                self.failures += 1
            if self._on_tick is not None:
                try:
                    self._on_tick()
                except Exception:  # noqa: BLE001 - events wait in the outbox for the next flush
                    log.exception("flush on the renewal timer failed")

    def halt(self) -> None:
        self._halt.set()
        self.join()


class Worker:
    def __init__(self, config: WorkerConfig, machine: MachineConfig, machine_name: str, state_dir: str,
                 client: ServiceClient, runner: ClaudeRunner, pr_opener: PullRequestOpener, git: Git,
                 outbox: Outbox, repo_root: str, reporter: Optional[MachineReporter] = None,
                 codex: Optional[Codex] = None):
        self.config = config
        self.machine = machine
        self.machine_name = machine_name
        self.state_dir = os.path.abspath(state_dir)
        self.client = client
        self.runner = runner
        self.pr_opener = pr_opener
        self.git = git
        self.outbox = outbox
        self.repo_root = repo_root
        self.reporter = reporter
        self.codex = codex
        if codex is not None:
            codex.record = self.record
        self.repos = HeldRepos(config, machine, machine_name, self.state_dir, git, self.record)
        if reporter is not None:
            reporter.repos = self.repo_facts
            reporter.may_take_work = lambda: self.blocked is None
            reporter.doubted_at = lambda: getattr(self.runner, "refused_at", None) or 0.0
        self.spool = AnswerSpool(self.state_dir, client, config["answer_chunk_bytes"], self.record)
        self.learnings = Learnings(self.state_dir, client, config["learnings"], self.record)
        self._recovered = False  # until then a turn the last process left could be mistaken for a live one
        # The commit this process started at; each round reads the checkout again.
        self.started_checkout = checkout_state(git, repo_root)
        self._stopping = threading.Event()
        # Set when the process is told to end now: sessions are killed, not waited for.
        self._abandoned = threading.Event()
        runner.abandoned = self._abandoned
        # Set first: nothing new is taken from here on, and what runs is finished.
        self._finishing = threading.Event()
        # Set as well when it is to start again after that, with the settings the host has now.
        self.starts_again = False
        self._told_to_finish = False
        client.settings_changed = self.start_again
        self.proof = runner.proof
        client.why_blocked = lambda: self.blocked  # every heartbeat says it, whichever thread sends it
        if self.proof is not None:
            self.proof.tell = lambda kind, **detail: self.record(kind, None, **detail)
        self.places = machine.sessions_at_once or config["sessions_at_once"]
        client.sessions_at_once = self.places
        self.asking = Asking()
        self.at_work = AtWork()
        self.room = Room(config["room"], machine.worktrees_dir, self._login_state)
        self._short_of: Optional[str] = None
        self._lanes: set = set()
        self._free_lanes = 0
        self._lanes_lock = threading.Lock()
        self._next_start = 0.0
        self._to_resume: List[tuple] = []  # graphs an earlier process left running, for the lanes to go on with
        # The renewal timers and the lanes all flush. One at a time, so batches reach
        # the service in outbox order (seq is arrival order; SPEC, The trace). The hook processes only
        # append; the outbox's flock keeps them and the threads apart on the file.
        self._flush_lock = threading.Lock()
        self.scout_runs = ScoutRuns(self, LeaseRenewer)
        self.task_lake_runs = TaskLakeRuns(self, LeaseRenewer)
        self.plan_films = PlanFilms(self, LeaseRenewer)
        self.discussion_turns = DiscussionTurns(self)
        self.deliveries = Deliveries(self)
        self._said_renamed: Dict[str, str] = {}

    # --- the loop -----------------------------------------------------------------------

    def stop(self) -> None:
        self._stopping.set()
        self._finishing.set()

    def finish(self) -> None:
        """For a newer version that waits to take over: take nothing new, and end by itself once everything
        that runs now is done."""
        self._told_to_finish, self.starts_again = True, False
        self._finishing.set()
        self._say_finishing()

    def _say_finishing(self) -> None:
        """So that no job is kept for this machine meanwhile."""
        self.client.has_room, self.client.waiting_for = False, self.config["room"]["words"]["finishing"]

    def start_again(self) -> None:
        """The same, and then this process begins anew: settings are read once, when a worker starts. One
        that was told to finish stays finished, because something else waits to take its place."""
        if not self._finishing.is_set():
            log.info("the host has other settings: taking nothing new, and starting again with them once this is done")
            self.starts_again = not self._told_to_finish
            self._finishing.set()
            self._say_finishing()

    def run_forever(self) -> None:
        if self.reporter is not None:
            self.reporter.start(self._stopping)
        self.repos.start(self._finishing)
        self.discussion_turns.start(self._finishing)  # beside the lanes, and in no place
        self.deliveries.start(self._finishing)  # the same
        self._start_lane()
        try:
            while not self._finishing.wait(self.config["poll_seconds"]):
                pass
            self._join_lanes(None)
            while (self.discussion_turns.at_work or self.deliveries.at_work) and not self._stopping.wait(0.1):
                pass
            self._stopping.set()
        except BaseException:  # SIGTERM raises SystemExit here, in the main thread
            self.stop()
            self._abandoned.set()
            self._join_lanes(time.monotonic() + self.config["stop_wait_seconds"])
            raise

    def _join_lanes(self, deadline: Optional[float]) -> None:
        with self._lanes_lock:
            lanes = list(self._lanes)
        for lane in lanes:
            lane.join(None if deadline is None else max(0.0, deadline - time.monotonic()))

    def _start_lane(self) -> None:
        """One more lane, to ask for work, unless there are as many as this machine has places."""
        with self._lanes_lock:
            if self._finishing.is_set() or len(self._lanes) >= self.places:
                return
            lane = threading.Thread(target=self._lane, daemon=True, name="lane")
            self._lanes.add(lane)
            self._free_lanes += 1
            try:
                lane.start()
            except RuntimeError:  # the system gives no more threads: the next lane to be done asks
                log.exception("could not start another lane")
                self._lanes.discard(lane)
                self._free_lanes -= 1

    def _lane(self) -> None:
        try:
            while not self._finishing.is_set():
                with self.asking:
                    self._finishing.wait(max(0.0, self._next_start - time.monotonic()))
                    while self.asking.is_mine and not self._finishing.is_set():
                        try:
                            worked = self.run_once()
                        except Exception:  # noqa: BLE001 - what one lane meets must not end the others' runs
                            log.exception("a lane's turn failed")
                            worked = False
                        if not worked and self.asking.is_mine:
                            self._finishing.wait(self.config["poll_seconds"])
                    was_asking = self.asking.is_mine
                if not was_asking:
                    with self._lanes_lock:
                        if self._free_lanes:
                            return  # another one asks
                        self._free_lanes += 1
        finally:
            with self._lanes_lock:
                self._lanes.discard(threading.current_thread())

    @contextmanager
    def working_on(self, work_id: str) -> Iterator[None]:
        """This lane has something to do: it is no longer up for housekeeping, and another lane asks."""
        with self.at_work.on(work_id):
            if self.asking.is_mine:
                with self._lanes_lock:
                    self._free_lanes -= 1
                self._next_start = time.monotonic() + self.config["start_gap_seconds"]
                self.asking.give_up()
                self._start_lane()
            yield

    def _login_state(self) -> Optional[str]:
        """The state of the login runs use. A turn its plan's limit refused counts until the next reading."""
        state, read_at = self.reporter.runs_login if self.reporter is not None else (None, 0.0)
        return "limited" if (getattr(self.runner, "limited_at", None) or 0.0) > read_at else state

    def has_room(self) -> bool:
        """Said in the trace when it changes, and to the service with every heartbeat."""
        found = self.room.problem()
        short_of = found[0] if found else None
        if short_of != self._short_of:
            if found:
                log.warning("no work is taken on: %s", found[1])
                self.record("worker.waiting", None, short_of=short_of, reason=found[1], at_work=len(self._lanes) - 1)
            else:
                self.record("worker.has_room", None, was_short_of=self._short_of)
                if self._short_of == "login" and self.proof is not None:
                    self.proof.recheck()  # a proof fails without a sign-in, and would not be tried again for long
        self._short_of = short_of
        self.client.has_room, self.client.waiting_for = found is None, found[1] if found else None
        if self._finishing.is_set():  # looked at last: it may have been said while this was asked
            self._say_finishing()
        return self.client.has_room

    def look_at_repos(self) -> List[str]:
        """The repos this machine holds, with what a result in each can become here."""
        held = self.repos.slugs()
        self.client.deliveries = self.deliveries.ways_out(held)
        renamed = self.repos.renamed()
        for slug in set(renamed) - set(self._said_renamed):
            self.record("worker.error", None, step="repos", reason=self.reason("repo_now_on_github", repo=slug, origin=renamed[slug]))
        self._said_renamed = renamed
        return held

    def repo_facts(self) -> List[Dict[str, Any]]:
        """Every repo found here, with what a result in it can become, or what stops work in it."""
        facts = self.repos.facts()
        ways = self.deliveries.ways_out([fact["repo"] for fact in facts if fact["problem"] is None])
        return [dict(fact, ways=ways.get(fact["repo"], []) if fact["problem"] is None else []) for fact in facts]

    def remote_for(self, clone: str, fork: Optional[str]) -> str:
        """Where a job's branch is on GitHub: origin, or the job's fork in the form origin is written in."""
        if not fork:
            return "origin"
        url = fork_url(self.git.origin_url(clone), fork)
        if url is None:
            raise GitError(self.reason("no_fork_url", fork=fork))
        return url

    @property
    def blocked(self) -> Optional[str]:
        """Why no agent may run on this machine, None when it has proved that it holds one in."""
        return self.proof.reason if self.proof is not None else None

    def may_run_agents(self, held: List[str]) -> bool:
        """Asked before any work is taken on. A proof is a session of its own and can take minutes: the
        machine goes on saying that it is here, and why it takes no work yet."""
        if self.proof is None:
            return True
        if self._short_of == "login":
            return False  # the proof is a session too
        asked = threading.Thread(target=self.proof.ready, args=(self._abandoned,), daemon=True, name="isolation")
        asked.start()
        try:
            asked.join(self.config["proof_heartbeat_seconds"])
            while asked.is_alive():
                try:
                    self.client.heartbeat(held)
                except (ServiceUnreachable, ServiceError) as error:
                    log.warning("service not available: %s", error)
                asked.join(self.config["proof_heartbeat_seconds"])
        except BaseException:  # SIGTERM with --once: the proof's session must not outlive the worker
            self._abandoned.set()
            asked.join(self.config["stop_wait_seconds"])
            raise
        return self.blocked is None

    def run_once(self) -> bool:
        """One iteration. True when a job was worked on."""
        try:
            if not self._recovered:
                self.recover_on_startup()
                self._recovered = True
            held = self.look_at_repos()
            has_room = self.has_room()
            may_run = self.may_run_agents(held)
            self.client.heartbeat(held)
            if self.starts_again:
                return False  # what an earlier process left is found again then
            if self._to_resume and may_run:
                self._resume_next()
                return True
        except (ServiceUnreachable, ServiceError) as error:
            log.warning("service not available: %s", error)
            return False
        self.flush()
        # A report the service never answered keeps its job `running` here, and its place and repo
        # taken, until it lands (SPEC, The worker).
        self.send_pending_reports()
        self.clean_up_finished_runs()
        if not has_room or not may_run:
            return False
        # Only a machine the service had nothing for looks for more work. A claim that
        # failed, or that gave a pre-dispatch check, is not that: the next claim comes first.
        nothing_to_do = False
        try:
            claim = self.client.claim()
            if claim and claim.get("preflight"):
                from .preflight import evaluate
                with self.working_on(claim["preflight"]["job"]["id"]):
                    claim = self.client.claim(evaluate(self, claim["preflight"]))
            else:
                nothing_to_do = not (claim and claim.get("job"))
        except (ServiceUnreachable, ServiceError) as error:
            log.warning("claim failed: %s", error)
            claim = None
        job = claim.get("job") if isinstance(claim, dict) else None
        if isinstance(job, dict):
            with self.working_on(str(job.get("id"))):
                self.process(job, bool(claim.get("resume")), claim.get("feedback"), held)
                if self.codex is not None and job_kind(job) == KIND_RESEARCH and JOB_ID_PATTERN.match(str(job.get("id"))):
                    self.plan_films.film(job["id"], held)  # the plan is already with the owner
        worked = isinstance(job, dict) or (nothing_to_do and (
            self.task_lake_runs.run_one(held) or self.scout_runs.run_one(held)  # the owner waits for the first
            or self.check_a_task()))
        self.flush()  # cleanup and the job's own steps both leave events to send
        return worked

    def check_a_task(self) -> bool:
        """With nothing else to do: is a task that waits for the person still worth doing (SPEC, Checks before and
        during a run)? The service offers one only where the settings allow it. True when one was checked."""
        from .preflight import evaluate
        try:
            offer = self.client.next_task_check().get("check")
            if not isinstance(offer, dict):
                return False
            with self.working_on(str(offer["job"]["id"])):
                answer = evaluate(self, offer)
                self.client.task_check_result({key: answer[key] for key in ("job_id", "token", "result")})
            return True
        except ServiceError as error:
            if error.status != 404:  # a service from before task checks
                log.warning("a task could not be checked: %s", error)
        except ServiceUnreachable as error:
            log.warning("a task could not be checked: %s", error)
        return False

    def flush(self) -> None:
        with self._flush_lock:
            result = self.outbox.flush(self.client, self.config["outbox_batch_size"])
        if result.error:
            log.warning("outbox flush stopped: %s", result.error)
        if result.rejected:
            log.warning("the service refused %d events; they are in outbox-dead.jsonl", result.rejected)
        if not result.error:
            self.learnings.flush()

    # --- events and notes ---------------------------------------------------------------

    def record(self, kind: str, job_id: Optional[str], **detail: Any) -> None:
        template = self.config["event_summaries"].get(kind, kind)
        try:
            summary = template.format(**detail)
        except (KeyError, IndexError, ValueError):
            summary = kind
        self.outbox.record(kind, job_id, self._cut(summary, "event_summary_max_chars"), detail)

    def tell_without_notes(self, run_id: Optional[str], turn: TurnResult, **detail: Any) -> bool:
        """A session went on without the notes server that is set. That stops nothing, and is only said."""
        if turn.notes_problem:
            self.record("worker.notes_unavailable", run_id, name=self.config["notes"]["server"],
                        reason=turn.notes_problem, **detail)
        return bool(turn.notes_problem)

    def _tell_without_notes_once(self, prepared: PreparedRun, turn: TurnResult) -> None:
        """Once for a run, however many sessions its steps and rounds have."""
        folder = RunFolder.for_job(self.state_dir, prepared.job_id, prepared.job["attempt"])
        if not self._read_meta(folder).get("said_without_notes") and self.tell_without_notes(prepared.job_id, turn):
            folder.update_meta(said_without_notes=True)

    def note(self, key: str, **values: Any) -> FailureNote:
        return FailureNote(self._cut(self.config["failure_notes"][key].format(**values), "note_max_chars"), key)

    def run_facts(self, kind: str, turn: Optional[TurnResult] = None, folder: Optional[RunFolder] = None,
                  session_id: Optional[str] = None, failure_note: Optional[str] = None,
                  not_before: Optional[float] = None) -> Dict[str, Any]:
        """The `run` of a report (SPEC, The trace): the failure's key, what the run said last and
        where that text came from, and a coding run's own structured answer. The final response is
        the answer's summary, else the result's text, else (given a folder) the last thing the
        agent wrote in the session transcript at or after `not_before`."""
        result = (turn.result if turn else None) or {}
        answer = result.get("structured_output") if isinstance(result.get("structured_output"), dict) else None
        text, source = None, None
        if answer is not None and isinstance(answer.get("summary"), str) and answer["summary"].strip():
            text, source = answer["summary"], "answer"
        elif answer is None and isinstance(result.get("result"), str) and result["result"].strip():
            text, source = result["result"], "result"
        elif answer is None and folder is not None and session_id:
            path = self._session_transcript(folder, session_id)
            offset = self._read_meta(folder).get("transcript_offset", 0)
            if path and offset is not None:
                text = last_assistant_text(path, self.config["transcript_tail_bytes"], not_before, offset, session_id)
            source = "transcript" if text else None
        return {"failure_mode": getattr(failure_note, "key", None),
                "final_response": text[: self.config["final_response_max_chars"]] if text else None,
                "final_response_source": source,
                # A research or check run's answer is its stored report, not a self-report.
                "self_report": ({k: answer[k] for k in PUBLIC_REPORT_FIELDS if k in answer}
                                if kind == KIND_CODE and answer else None)}

    def reason(self, key: str, **values: Any) -> str:
        return self.config["worker_reasons"][key].format(**values)

    def _cut(self, text: str, limit_key: str) -> str:
        limit = self.config[limit_key]
        return text if len(text) <= limit else text[:limit] + "…"

    # --- startup ------------------------------------------------------------------

    def recover_on_startup(self) -> None:
        self.kill_orphaned_turns()
        # A report the last process wrote down but never got answered is the truth about its
        # job; send it before anything below would report that job failed.
        if not self.send_pending_reports():
            raise ServiceUnreachable("reports from before the restart are not sent yet")
        self._to_resume = []
        for job in self.client.list_jobs(["claimed", "running"], self.machine_name):
            if job.get("machine") != self.machine_name or job.get("status") not in ("claimed", "running"):
                continue
            if not JOB_ID_PATTERN.match(str(job.get("id"))):
                continue
            try:
                if job["status"] == "claimed":
                    # Nothing ran. Its lease runs out within the minute and it goes back to where it waited.
                    self.record("worker.error", job["id"], step="startup", reason=self.reason("claim_left"))
                    continue
                self.client.renew(job["id"])
                self._report_restarted(job)
            except (ServiceUnreachable, ServiceError):
                raise  # retried on the next iteration
            except Exception as error:  # noqa: BLE001 - one odd job must not block the others
                self.record("worker.error", job["id"], step="startup", reason="%s: %s" % (type(error).__name__, error))

    def recover_turn(self, job, folder, session_id, seq=0):
        """Read only files from the interrupted execution, never earlier feedback."""
        meta = self._read_meta(folder)
        if (meta.get("round") != job["round"] or meta.get("session_id") != session_id
                or not meta.get("turn_started_at") or meta.get("turn_round") != job["round"]):
            return None
        try:
            result = json.loads(folder.turn_path(job["round"], "json").read_text())
        except (OSError, ValueError):
            result = None
        if not isinstance(result, dict):
            # The worker died before it kept the result out of the session's stream.
            result = result_in(str(folder.turn_path(job["round"], "stream")))
        turn = TurnResult(None, result if isinstance(result, dict) else None, False, True, 0)
        self._take_learnings(job, folder, session_id, job["round"], turn)
        if not meta.get("capture") and meta.get("node") != "learn":
            self._capture(job, folder, session_id, turn, seq)
        return turn

    def _resume_next(self) -> None:
        """Go on with one graph the last process left. Each free lane takes one."""
        job, folder, meta = self._to_resume[0]
        try:
            self.client.renew(job["id"])  # it may have waited for a lane
        except ServiceError as error:
            if error.transient:
                raise
            self._to_resume.pop(0)
            self.record("worker.error", job["id"], step="startup", reason=str(error))
            return
        self._to_resume.pop(0)
        with self.working_on(job["id"]):
            try:
                self._resume_graph(job, folder, meta)
            except Exception as error:  # noqa: BLE001 - as for any job found at startup
                log.exception("job %s could not go on after a restart", job["id"])
                self.record("worker.error", job["id"], step="startup", reason="%s: %s" % (type(error).__name__, error))
                # Left as it is, it would stay `running` with no one on it.
                note = self.note("internal_error", reason="%s: %s" % (type(error).__name__, error))
                self._report(job["id"], {"outcome": "failed", "note": note, "cost_usd": None,
                                         "duration_ms": None, "run": self.run_facts(job_kind(job), failure_note=note)},
                             job=job, session_id=job["session_id"])

    def _resume_graph(self, job, folder, meta):
        from .graph_runner import GraphRunner
        record = WorktreeRecord.from_dict(meta["worktree_record"])
        prepared = PreparedRun(job, folder, record, job["session_id"], False, meta["base_branch"],
                               meta["since_sha"], job.get("feedback") or "")
        prepared.started = True
        prepared.renewer = LeaseRenewer(self.client, job["id"], self.config["lease_renew_seconds"],
                                       prepared.stop_turn, heartbeat_repos=self.repos.slugs(),
                                       on_tick=self.flush)
        prepared.renewer.start()
        try:
            GraphRunner(self, prepared).run()
        finally:
            prepared.renewer.halt()
            if prepared.answers:
                self._remove_one_round_worktrees(folder)

    def _report_restarted(self, job: Dict[str, Any]) -> None:
        """A job the last process left claimed or running is reported. When that process had already made
        this round's result, the round is reported as ready; otherwise it is reported failed."""
        round_number = int(job.get("round") or 0)
        folder = RunFolder.for_job(self.state_dir, job["id"], int(job.get("attempt") or 1))
        meta = self._read_meta(folder)
        session_id = job.get("session_id") or meta.get("session_id") or str(uuid.uuid4())
        if (job.get("graph_version") and job["status"] == "running" and meta.get("worktree_record")
                and not meta.get("cleaned_at") and meta.get("graph_round") == round_number
                and session_id == meta.get("session_id") and not self.job_problem(job)):
            self._to_resume.append((job, folder, meta))
            return
        turn = self.recover_turn(job, folder, session_id) if job["status"] == "running" else None
        if job_kind(job) in ANSWER_KINDS:
            self._report_restarted_research(job, folder, meta, session_id, turn)
            return
        fixed = made = None
        if job_kind(job) == KIND_FIX and job["status"] == "running" and not fixes.targets_problem(self, job):
            fixed = fixes.after_restart(self, job, meta)
        elif job_kind(job) == KIND_CODE and job["status"] == "running" and not job.get("graph_version"):
            made = next((one["head_sha"] for one in reversed(meta.get("results") or []) if one["round"] == round_number), None)
        note = (self.note("worker_restarted_after_result", status=job["status"], head_sha=made) if made
                else self.note("worker_restarted", status=job["status"]))
        if job["status"] == "claimed":
            self.flush()
            try:
                self.client.start(job["id"], session_id, str(job.get("branch") or ""))
            except (ServiceError, ServiceUnreachable) as error:
                self.record("worker.error", job["id"], step="startup", reason=str(error))
                return
        self.record("worker.error", job["id"], step="startup", reason=note, status=job["status"])
        run = self.run_facts(job_kind(job), turn=turn, folder=folder if turn else None, session_id=session_id,
                             failure_note=None if made else note, not_before=meta.get("turn_started_at"))
        if made:
            try:
                answer = ((turn.result if turn else None) or {}).get("structured_output")
                prepared = PreparedRun(job, folder, WorktreeRecord.from_dict(meta["worktree_record"]), session_id, True,
                                       meta["base_branch"], meta["since_sha"], job.get("feedback") or "")
                results.prepare_hand_in(self, prepared, made, run, answer)
            except (GitError, OSError, ValueError, RoundFailed) as error:
                made, note = None, error.note if isinstance(error, RoundFailed) else self.note("result_failed", reason=str(error))
                run["failure_mode"] = note.key
        transcript = None
        if meta and not self.upload_transcript(job["id"], folder, session_id, round_number, all_rounds=True):
            transcript = self._transcript_retry(folder, session_id, round_number, all_rounds=True)
        body = {"outcome": "failed", "note": note, "cost_usd": None, "duration_ms": None, "run": run}
        if fixed:
            body.update(outcome="fix", fixes=fixed, run=dict(run, failure_mode=None))
        elif made:
            body.update(outcome="ready", head_sha=made)
        kept = [(job["id"], folder, made)] if made else fixes.made_of(self, job, fixed) if fixed else None
        self._report(job["id"], body, transcript, results_of=kept,
                     job=job, session_id=session_id)
        if job_kind(job) == KIND_FIX:
            self._remove_one_round_worktrees(folder)

    def _report_restarted_research(self, job: Dict[str, Any], folder: RunFolder, meta: Dict[str, Any],
                                   session_id: str, turn: Optional[TurnResult]) -> None:
        """After a restart, for a research job or a plan check: if the report was stored before the restart
        the job is reported as what it is (the service holds the report), otherwise failed.
        Either way its worktrees are removed now; nothing was ever pushed."""
        words = ANSWER_KINDS[job_kind(job)]
        stored = job["status"] == "running" and bool(meta.get(words["stored"]))
        note = self.note(words["restarted"] if stored else "worker_restarted", status=job["status"])
        if job["status"] == "claimed":
            self.flush()
            try:
                self.client.start(job["id"], session_id, str(job.get("branch") or ""))
            except (ServiceError, ServiceUnreachable) as error:
                self.record("worker.error", job["id"], step="startup", reason=str(error))
                self._remove_one_round_worktrees(folder)
                return
        self.record("worker.error", job["id"], step="startup", reason=note, status=job["status"])
        transcript = None
        if meta and not self.upload_transcript(job["id"], folder, session_id, 0, all_rounds=True):
            transcript = self._transcript_retry(folder, session_id, 0, all_rounds=True)
        run = self.run_facts(job_kind(job), turn=turn, folder=folder if turn else None, session_id=session_id,
                             failure_note=None if stored else note, not_before=meta.get("turn_started_at"))
        self._report(job["id"], {"outcome": words["outcome"] if stored else "failed",
                                 "note": note, "cost_usd": None, "duration_ms": None, "run": run}, transcript,
                     job=job, session_id=session_id)
        self._remove_one_round_worktrees(folder)

    def _remove_one_round_worktrees(self, folder: RunFolder) -> None:
        meta = self._read_meta(folder)
        if meta.get("worktree_record") and not meta.get("cleaned_at"):
            self.remove_run(folder, meta, self.reason(ONE_ROUND_KINDS.get(meta.get("kind"), "cleanup_research_done")))
        elif meta.get("kind") == KIND_FIX and not meta.get("cleaned_at"):
            self.remove_reading(meta)  # it failed before its first worktree: only the empty folder is there

    def kill_orphaned_turns(self) -> None:
        """A turn whose worker died without cleaning up (SIGKILL, a crash) keeps running in
        its own process group, with no timeout and no lease. This worker has no turn of its
        own yet, so every recorded turn not marked ended is an orphan: kill its group and
        whatever it left inside its worktree. Idempotent: each record is marked ended."""
        runs_dir = os.path.join(self.state_dir, "runs")
        if not os.path.isdir(runs_dir):
            return
        for name in sorted(os.listdir(runs_dir)):
            folder = RunFolder(os.path.join(runs_dir, name))
            for path in sorted(folder.path.rglob("turn-*.process")):
                job_id = self._read_meta(folder).get("job_id")
                try:
                    killed = processes.kill_left_running(str(path), self.config["sweep_rounds"])
                except processes.ProcessToolError as error:
                    self.record("worker.error", job_id, step="startup",
                                reason=self.reason("leftover_turn_unchecked", error=error), turn=path.name)
                    continue
                if killed:
                    self.record("worker.run_killed", job_id, turn=path.name, pids=killed,
                                reason=self.config["run_killed_reasons"]["orphaned"])

    @staticmethod
    def _read_meta(folder: RunFolder) -> Dict[str, Any]:
        try:
            return folder.read_meta() if folder.exists() else {}
        except (OSError, ValueError):
            return {}

    # --- cleanup ------------------------------------------------------------------------

    def clean_up_finished_runs(self) -> None:
        runs_dir = os.path.join(self.state_dir, "runs")
        if not os.path.isdir(runs_dir):
            return
        for name in sorted(os.listdir(runs_dir)):
            folder = RunFolder(os.path.join(runs_dir, name))
            meta = self._read_meta(folder)
            if not meta or meta.get("cleaned_at") or not meta.get("worktree_record") or meta.get("job_id") in self.at_work:
                continue
            try:
                job = self.client.get_job(meta["job_id"])
            except ServiceError as error:
                if error.status == 404:
                    continue
                return
            except ServiceUnreachable:
                return
            reason = None
            if job.get("status") in FINISHED_STATUSES:
                reason = job["status"]
            elif meta.get("kind") in ONE_ROUND_KINDS and job.get("status") not in ACTIVE_STATUSES:
                reason = self.reason(ONE_ROUND_KINDS[meta["kind"]])
            elif int(job.get("attempt") or 0) > int(meta.get("attempt") or 0):
                reason = self.reason("cleanup_newer_attempt")
            if reason:
                try:
                    if self.remove_run(folder, meta, reason):
                        bundles.remove_all(folder.path)
                except Exception as error:  # noqa: BLE001 - one folder must not stop this machine claiming work
                    log.exception("could not clean up %s", folder.path)
                    self.record("worker.error", meta.get("job_id"), step="cleanup", reason="%s: %s" % (type(error).__name__, error))

    def remove_run(self, folder: RunFolder, meta: Dict[str, Any], reason: str) -> bool:
        record = WorktreeRecord.from_dict(meta["worktree_record"])
        if not self.remove_reading(meta):
            return False
        try:
            self.git.remove_worktree(record, self.machine.worktrees_dir)
        except (GitError, OSError) as error:
            self.record("worker.error", meta.get("job_id"), step="cleanup", reason=str(error), worktree=record.path)
            return False
        if self._is_own_clone(record.clone):
            shutil.rmtree(record.clone, ignore_errors=True)
        caches.remove_of_run(record.path)
        self.record("worker.cleaned_up", meta.get("job_id"), worktree=record.path, branch=record.branch,
                    reason=reason, attempt=meta.get("attempt"), reading=meta.get("reading_dir"))
        folder.update_meta(cleaned_at=round(time.time(), 3), cleaned_reason=reason)
        return True

    def _is_own_clone(self, clone: str) -> bool:
        """A run's own, which goes with it. Never one of the machine's."""
        return clone.endswith(OWN_CLONE) and os.path.dirname(os.path.realpath(clone)) == os.path.realpath(self.machine.worktrees_dir)

    def remove_reading(self, meta: Dict[str, Any]) -> bool:
        """A research run's reading folder: each other repo's detached worktree through git
        (remove, then prune), then the folder with the copied notes. Only inside worktrees_dir."""
        removed = True
        for values in meta.get("reading_records") or []:
            record = WorktreeRecord.from_dict(values)
            try:
                self.git.remove_worktree(record, self.machine.worktrees_dir)
            except (GitError, OSError) as error:
                self.record("worker.error", meta.get("job_id"), step="cleanup", reason=str(error), worktree=record.path)
                removed = False
        reading = meta.get("reading_dir")
        if removed and reading and os.path.lexists(reading):
            inside = os.path.realpath(reading).startswith(os.path.realpath(self.machine.worktrees_dir) + os.sep)
            if not inside:
                self.record("worker.error", meta.get("job_id"), step="cleanup", worktree=reading,
                            reason=self.reason("reading_outside_worktrees", path=reading))
                return False
            try:
                shutil.rmtree(reading)
            except OSError as error:
                self.record("worker.error", meta.get("job_id"), step="cleanup", reason=str(error), worktree=reading)
                return False
        return removed

    # --- one claimed job ----------------------------------------------------------------

    def job_problem(self, job: Dict[str, Any]) -> Optional[str]:
        """Why this job must not run here, or None. Job values reach git and gh only after
        this, and never through a shell."""
        attempt, round_number = job.get("attempt"), job.get("round")
        if not isinstance(attempt, int) or attempt < 1 or not isinstance(round_number, int) or round_number < 0:
            return self.reason("bad_attempt_or_round")
        # The format is fixed; the worker refuses any other, whatever a config says.
        if job.get("branch") != "lightkeeper/%s-%d" % (job["id"], attempt) or not JOB_BRANCH_PATTERN.match(job["branch"]):
            return self.reason("bad_branch")
        repo = job.get("repo")
        # GitHub slugs are case-blind, and so is the service's routing.
        if not is_valid_slug(repo) or not self.repos.is_still_there(repo):
            return self.reason("repo_not_held", repo=repo)
        if job.get("base_branch") is not None and not is_safe_branch_name(job["base_branch"]):
            return self.reason("bad_base_branch")
        head_repo = job.get("head_repo")
        if head_repo is not None and (not is_valid_slug(head_repo) or same_slug(head_repo, repo)):
            return self.reason("bad_head_repo")
        title = job.get("title")
        if not isinstance(title, str) or not title.strip() or not isinstance(job.get("prompt"), str):
            return self.reason("no_title_or_prompt")
        kind = job_kind(job)
        if kind not in (KIND_CODE, KIND_RESEARCH, KIND_CHECK, KIND_FIX):
            return self.reason("bad_kind")
        if kind == KIND_FIX:
            return fixes.targets_problem(self, job)
        note_paths = job.get("note_paths")
        if kind == KIND_RESEARCH and note_paths is not None and not (
                isinstance(note_paths, list) and all(isinstance(path, str) for path in note_paths)):
            return self.reason("bad_note_paths")
        return None

    def process(self, job: Dict[str, Any], resume: bool, feedback: Optional[str],
                held: Optional[Sequence[str]] = None) -> None:
        if not JOB_ID_PATTERN.match(str(job.get("id"))):
            self.record("worker.error", None, step="claim", reason=self.reason("malformed_job_id"))
            return
        feedback = feedback if isinstance(feedback, str) else (job.get("feedback") or "")
        # One renewer for the whole claim: preparation (fetch, setup) and delivery (push,
        # gh) can take long too, and a cancel may land during either. It heartbeats with
        # the repos held at claim time.
        stop_turn = threading.Event()
        renewer = LeaseRenewer(self.client, job["id"], self.config["lease_renew_seconds"], stop_turn,
                               heartbeat_repos=held, on_tick=self.flush)
        renewer.start()
        prepared: Optional[PreparedRun] = None
        try:
            problem = self.job_problem(job)
            if job.get("graph_version") is not None and (
                    type(job["graph_version"]) is not int or job["graph_version"] not in self.config["graph_versions"]):
                problem = "unsupported graph version"
            if problem is None and resume and job_kind(job) in ANSWER_KINDS:
                problem = self.reason(ANSWER_KINDS[job_kind(job)]["resumed"])
            if problem is None and resume and job_kind(job) == KIND_FIX:
                problem = self.reason("fix_resumed")
            if problem:
                self.fail_unstarted(job, self.note("invalid_job", reason=problem))
                return
            try:
                prepared = (self.prepare_feedback_round(job, feedback) if resume else
                            fixes.prepare(self, job) if job_kind(job) == KIND_FIX else self.prepare_new_run(job))
            except RoundFailed as failure:
                self.fail_unstarted(job, failure.note)
                return
            prepared.renewer, prepared.stop_turn = renewer, stop_turn
            if self.lease_lost(prepared) or not self.start(prepared) or self.lease_lost(prepared):
                return
            if prepared.pending_failure:
                self.report_failed(prepared, prepared.pending_failure)
                return
            if job.get("graph_version"):
                from .graph_runner import GraphRunner
                GraphRunner(self, prepared).run()
            else:
                self.run_round(prepared)
        except Exception as error:  # noqa: BLE001 - one job must never take the worker down
            log.exception("job %s failed inside the worker", job.get("id"))
            reason = "%s: %s" % (type(error).__name__, error)
            self.record("worker.error", job["id"], step="process", reason=reason)
            if prepared is not None and prepared.started:
                self.report_failed(prepared, self.note("internal_error", reason=reason))
            elif prepared is None:
                self.fail_unstarted(job, self.note("internal_error", reason=reason))
        finally:
            renewer.halt()
            if job_kind(job) in ONE_ROUND_KINDS and isinstance(job.get("attempt"), int):
                # Whatever the ending: such a run's worktrees go as soon as it is over.
                try:
                    self._remove_one_round_worktrees(RunFolder.for_job(self.state_dir, job["id"], job["attempt"]))
                except Exception as error:  # noqa: BLE001 - retried by clean_up_finished_runs
                    self.record("worker.error", job["id"], step="cleanup", reason="%s: %s" % (type(error).__name__, error))

    def lease_lost(self, prepared: PreparedRun, turn_ran: bool = False) -> bool:
        """If the service said the job is no longer ours: record it, upload the round's
        transcript if a turn ran (a cancelled run is often the one worth reading), and stop
        without reporting (SPEC, Machines, cancel during a run). The worktree goes, unless an earlier
        round of this attempt left a result: then it goes back to that, for the next round or for whoever
        accepts it."""
        status = prepared.renewer.lost_status if prepared.renewer else None
        if status is None:
            return False
        self.record("worker.run_killed", prepared.job_id, round=prepared.round_number, status=status,
                    turn_ran=turn_ran,
                    reason=self.config["run_killed_reasons"]["lease_lost"].format(status=status))
        if turn_ran:
            self.upload_transcript(prepared.job_id, prepared.folder, prepared.session_id, prepared.round_number)
        meta = self._read_meta(prepared.folder)
        if meta.get("worktree_record") and not meta.get("cleaned_at"):
            if prepared.kind == KIND_CODE and self.has_result(prepared.job, meta):
                self.back_to_result(prepared.job, prepared.folder, prepared.record)
            else:
                self.remove_run(prepared.folder, meta, self.reason("cleanup_lease_lost"))
        return True

    def has_result(self, job: Dict[str, Any], meta: Dict[str, Any]) -> bool:
        """Is there an earlier result of this attempt that is still wanted? When the service cannot say, there is:
        the worktree of a job that is over is cleaned up later, and one that was removed is gone."""
        if not meta.get("results"):
            return False
        try:
            now = self.client.get_job(job["id"])
        except ServiceError as error:
            return error.status != 404
        except ServiceUnreachable:
            return True
        return now.get("attempt") == job["attempt"] and now.get("status") in KEPT_STATUSES

    def back_to_result(self, job: Dict[str, Any], folder: RunFolder, record: WorktreeRecord) -> None:
        """Best effort: the next round begins with the same."""
        try:
            sha = self.client.get_job(job["id"]).get("head_sha")
            if self.git.pointer_problem(record) or self.git.worktree_problem(record) or not SHA_PATTERN.match(str(sha)):
                return
            results.go_back_to(self, record, folder, job, sha)
        except (GitError, OSError, ValueError, ServiceError, ServiceUnreachable) as error:
            self.record("worker.error", job["id"], step="cleanup", reason=str(error), worktree=record.path)

    def fail_unstarted(self, job: Dict[str, Any], note: str) -> None:
        """Report a failure for a job the run never started: the service only takes a
        report from a running job, so start it first (with the stored session in a later
        round, as the service requires)."""
        session_id = job.get("session_id") or str(uuid.uuid4())
        self.flush()  # the worker's steps so far land ahead of the service's run.* event
        try:
            self._start_job(job["id"], session_id, job.get("branch") or "")
        except (ServiceError, ServiceUnreachable) as error:
            self.record("worker.error", job["id"], step="start", reason=str(error), note=note)
            return
        self._report(job["id"], {"outcome": "failed", "note": note,
                                 "cost_usd": None, "duration_ms": None,
                                 "run": self.run_facts(job_kind(job), failure_note=note)}, job=job, session_id=session_id)

    def _start_job(self, job_id: str, session_id: str, branch: str) -> None:
        """Asked again when no answer came. The service may have started it before the answer was lost:
        then the job is running with this very session, which is what was asked for."""
        def once() -> None:
            try:
                self.client.start(job_id, session_id, branch)
            except ServiceError as error:
                if error.status == 409:
                    now = self.client.get_job(job_id)
                    if (now.get("status"), now.get("session_id"), now.get("machine")) == ("running", session_id, self.machine_name):
                        return
                raise
        again.trying(once, (ServiceUnreachable, ServiceError), self.config["network_retry_seconds"], self._stopping.wait,
                     passing=lambda error: isinstance(error, ServiceUnreachable) or error.transient)

    def start(self, prepared: PreparedRun) -> bool:
        self.flush()  # worker.worktree_created and setup land before run.started
        try:
            self._start_job(prepared.job_id, prepared.session_id, prepared.job["branch"])
        except (ServiceError, ServiceUnreachable) as error:
            self.record("worker.error", prepared.job_id, step="start", reason=str(error))
            if not prepared.resume:
                self.remove_run(prepared.folder, prepared.folder.read_meta(), self.reason("cleanup_start_refused"))
            return False
        prepared.started = True
        return True

    # --- preparing a round --------------------------------------------------------------

    def git_identity(self, repo: Optional[str]) -> Optional[Dict[str, str]]:
        """Who a run's commits are by: this machine's setting, else what git says in the person's own clone
        of the repo, never in a run's."""
        return getattr(self.machine, "git_identity", None) or self.git.user_identity(
            self.repos.folder(repo) if repo and self.repos.spelled(repo) else None)

    def check_preflight_head(self, job, sha):
        review = job.get("preflight") or {}
        if review.get("mode") == "enforce" and review.get("checked_sha") != sha:
            raise RoundFailed(self.note("base_changed"))

    def retry_words(self, job: Dict[str, Any]) -> str:
        """What the service says of the attempt before, when it started this one by itself."""
        guidance = (job.get("recovery") or {}).get("guidance")
        return self.config["retry_template"].format(guidance=guidance) if isinstance(guidance, str) and guidance else ""

    def set_aside_old_folder(self, folder: RunFolder) -> None:
        old_meta = self._read_meta(folder)
        if old_meta:
            # The same attempt claimed again (an earlier claim's lease ran out): start over,
            # keeping the old folder beside the new one for the record.
            if old_meta.get("worktree_record") and not old_meta.get("cleaned_at"):
                self.remove_run(folder, old_meta, self.reason("cleanup_claimed_again"))
            first = aside = "%s-superseded-%d" % (folder.path, int(time.time()))
            count = 1
            while os.path.exists(aside):  # claimed again within the same second
                count += 1
                aside = "%s-%d" % (first, count)
            os.rename(str(folder.path), aside)

    def prepare_new_run(self, job: Dict[str, Any]) -> PreparedRun:
        folder = RunFolder.for_job(self.state_dir, job["id"], job["attempt"])
        self.set_aside_old_folder(folder)
        clone = ""
        path = os.path.join(self.machine.worktrees_dir, "%s-%d" % (job["id"], job["attempt"]))
        targets: List[Dict[str, Any]] = []
        try:
            if job_kind(job) == KIND_CHECK:
                targets = self.check_targets(job)
            source = clone = self.repos.clone(job["repo"])
            self.git.fetch(clone)
            base_branch = job.get("base_branch") or self.git.default_branch(clone)
            base_sha = self.git.remote_branch_sha(clone, base_branch)
            self.check_preflight_head(job, base_sha)
            if job_kind(job) != KIND_RESEARCH:  # it has a shell, so it gets a clone no other run uses
                identity = self.git_identity(job["repo"])
                if identity is None and job_kind(job) == KIND_CODE:
                    raise RoundFailed(self.note("no_git_identity"))  # before a model is paid
                clone = self.git.own_clone(clone, path + OWN_CLONE, identity)
            if job_kind(job) == KIND_CHECK:
                # No branch of its own: a check lands nothing.
                self.fetch_check_commits(source, clone, targets)
                record = self.git.create_detached_worktree(clone, path, base_sha)
            else:
                record = self.git.create_worktree(clone, path, job["branch"], base_sha)
        except (GitError, ValueError, RoundFailed) as error:
            if self._is_own_clone(clone):
                shutil.rmtree(clone, ignore_errors=True)
            if isinstance(error, RoundFailed):
                raise
            if isinstance(error, GitTampered):
                self.record("worker.error", job["id"], step="git_check", reason=str(error), clone=clone)
                raise RoundFailed(self.note("git_tampered", reason=str(error)))
            raise RoundFailed(self.note("preparation_failed", reason=str(error)))
        session_id = str(uuid.uuid4())
        folder.create()
        folder.write_meta({
            "job_id": job["id"], "attempt": job["attempt"], "round": 0, "repo": job["repo"],
            "machine": self.machine_name, "base_branch": base_branch, "base_sha": base_sha, "since_sha": base_sha,
            "session_id": session_id, "worktree": record.path, "worktree_record": record.to_dict(),
            "outbox_path": str(self.outbox.path), "created_at": round(time.time(), 3), "kind": job_kind(job),
            "read_roots": [],
        })
        self.record("worker.worktree_created", job["id"], worktree=record.path, git_dir=record.git_dir,
                    clone=clone, branch=record.branch, base_branch=base_branch, base_sha=base_sha)
        prepared = PreparedRun(job, folder, record, session_id, False, base_branch, base_sha, "")
        if prepared.is_research:
            # No setup command: a research run runs nothing, and the command runs unsandboxed.
            self.prepare_research(prepared)
            return prepared
        if job.get("graph_version") and prepared.kind == KIND_CODE:
            return prepared  # no setup or coding tools until the service acknowledges readiness
        # At the base branch, so the setup command only ever runs merged code, for a check too.
        prepared.pending_failure = self.run_setup(prepared)
        if prepared.kind == KIND_CHECK:
            self.prepare_check(prepared, clone, targets)
            return prepared
        self.write_round_files(prepared, self.config["work_order_template"].format(
            worktree=record.path, title=job["title"], branch=record.branch,
            prompt=job["prompt"] + self.retry_words(job) + premise.section(self, job, clone, base_sha)))
        return prepared

    def check_targets(self, job: Dict[str, Any]) -> List[Dict[str, Any]]:
        """The runs a check job checks, from the service's check order (SPEC, Research, plans and checks)."""
        try:
            order = self.client.get_check_order(job["id"])
        except (ServiceError, ServiceUnreachable) as error:
            raise RoundFailed(self.note("check_order_unreadable", reason=str(error)))
        targets = plan_check.valid_targets(order)
        if targets is None:
            raise RoundFailed(self.note("check_order_unreadable", reason=self.reason("bad_check_order")))
        if job.get("graph_version"):
            job["shared_checks"] = order.get("shared_checks", [])
        return targets

    def fetch_check_commits(self, source: str, clone: str, targets: Sequence[Dict[str, Any]]) -> None:
        """Every commit to check must be in the check's own clone. A result nobody accepted yet is only on this
        machine, in the folder of its run; one with a pull request is on GitHub, in the repo or its fork. A
        missing one fails the check; it is not skipped."""
        for target in targets:
            job_id, attempt = target["branch"][len("lightkeeper/"):].rsplit("-", 1)
            kept = RunFolder.for_job(self.state_dir, job_id, int(attempt)).path
            if bundles.path_of(kept, target["head_sha"]).is_file():
                with bundles.opened(self.git, source, kept, target["head_sha"]):
                    bundles.bring_into(self.git, self.git.main_git_dir(clone), kept, target["head_sha"])
            elif not target.get("local"):
                self.git.fetch_branch(clone, self.remote_for(clone, target.get("head_repo")), target["branch"])
            if not self.git.has_commit(clone, target["head_sha"]):
                raise RoundFailed(self.note("check_commit_missing", block=target["block"], head_sha=target["head_sha"]))

    def prepare_check(self, prepared: PreparedRun, clone: str, targets: List[Dict[str, Any]]) -> None:
        """Merge the runs with git's object commands, trace what did and did not merge, and write
        the check's work order. What git found is a fact the worker adds to the report itself."""
        try:
            merge = self.git.merge_in_order(clone, prepared.since_sha,
                                            [(target["block"], target["head_sha"]) for target in targets])
        except (GitError, ValueError) as error:
            # The check still runs; it is told the merge was not tried and judges by reading.
            merge = {"combined": None, "merged": [], "conflicts": [], "error": str(error)}
        limits = self.config["check_merge_limits"]
        conflicts = [{"block": entry["block"],
                      "files": [path[:limits["file_max_chars"]] for path in entry["files"][:limits["files_max"]]]}
                     for entry in merge["conflicts"]]
        prepared.folder.update_meta(check_merge_conflicts=conflicts, check_combined=merge["combined"],
                                    shared_checks=prepared.job.get("shared_checks", []))
        if prepared.job.get("graph_version") and merge.get("error"):
            raise RoundFailed(self.note("graph_failed", reason="Could not assemble the candidate."))
        self.record("worker.plan_merged", prepared.job_id, base_sha=prepared.since_sha, combined=merge["combined"],
                    merged=merge["merged"], merged_count=len(merge["merged"]), conflicts=conflicts,
                    conflict_count=len(conflicts), error=merge.get("error"),
                    targets=[{"block": target["block"], "head_sha": target["head_sha"]} for target in targets])
        self.write_round_files(prepared, plan_check.work_order(
            self.config, prepared.record.path, prepared.job["title"], prepared.base_branch, prepared.since_sha,
            targets, dict(merge, conflicts=conflicts)))

    def prepare_feedback_round(self, job: Dict[str, Any], feedback: str) -> PreparedRun:
        folder = RunFolder.for_job(self.state_dir, job["id"], job["attempt"])
        meta = self._read_meta(folder)
        if not meta or meta.get("cleaned_at") or not meta.get("worktree_record"):
            raise RoundFailed(self.note("worktree_missing"))
        record = WorktreeRecord.from_dict(meta["worktree_record"])
        if not os.path.isdir(record.path):
            raise RoundFailed(self.note("worktree_missing"))
        session_id = meta["session_id"]
        if job.get("session_id") and job["session_id"] != session_id:
            raise RoundFailed(self.note("internal_error", reason=self.reason("session_mismatch")))
        problem = self.git.pointer_problem(record)
        if problem:
            raise RoundFailed(self.note("pointer_changed"))
        since_sha = job.get("head_sha")
        if not SHA_PATTERN.match(str(since_sha)):
            raise RoundFailed(self.note("internal_error", reason=self.reason("no_reviewed_commit")))
        # --resume needs the session's transcript; Claude Code deletes old ones on its own
        # schedule, and claude would then exit with nothing that says why.
        if not job.get("graph_version") and self._session_transcript(folder, session_id) is None:
            raise RoundFailed(self.note("session_transcript_missing"))
        prepared = PreparedRun(job, folder, record, session_id, True, job.get("base_branch") or meta["base_branch"],
                               since_sha, feedback)
        # From the last result, whatever a round that failed or was stopped has left.
        self.check_workspace(prepared)
        try:
            results.go_back_to(self, record, folder, job, since_sha)
        except (GitError, OSError, ValueError) as error:
            raise RoundFailed(self.note("preparation_failed", reason=str(error)))
        kept = results.kept_result(meta, since_sha)
        folder.update_meta(round=job["round"], since_sha=since_sha, base_branch=prepared.base_branch,
                           **({"result_base_sha": kept["base_sha"]} if kept else {}))
        if job.get("graph_version") or job.get("preflight"):
            try:
                source = self.repos.clone(job["repo"])
                self.git.fetch(source)
                base_sha = self.git.remote_branch_sha(source, prepared.base_branch)
                self.check_preflight_head(job, base_sha)
                if not self.git.has_commit(record.clone, base_sha):
                    self.git.fetch_base(record.clone, source, prepared.base_branch)
                folder.update_meta(base_sha=base_sha)
            except GitError as error:
                raise RoundFailed(self.note("preparation_failed", reason=str(error)))
            if job.get("graph_version"):
                return prepared
        self.write_round_files(prepared, self.config["feedback_template"].format(
            feedback=feedback, worktree=record.path, branch=record.branch))
        return prepared

    def prepare_research(self, prepared: PreparedRun) -> None:
        """The reading folder, then the research work order and settings."""
        job = prepared.job
        reading = os.path.join(self.machine.worktrees_dir, research.reading_folder_name(job["id"], job["attempt"]))
        if os.path.lexists(reading):
            raise RoundFailed(self.note("preparation_failed", reason=self.reason("reading_exists", path=reading)))
        # Written before anything is made, so every exit (and a restarted worker) removes it.
        prepared.folder.update_meta(reading_dir=reading, read_roots=[reading], reading_records=[])
        os.makedirs(os.path.join(reading, "repos"), mode=0o700)
        records: List[Dict[str, str]] = []
        repos: List[str] = []
        for slug in self.repos_to_read(job):
            path = os.path.join(reading, "repos", research.repo_folder_name(slug))
            try:
                clone = self.repos.clone(slug)
                self.git.fetch(clone)
                sha = self.git.remote_branch_sha(clone, self.git.default_branch(clone))
                record = self.git.create_detached_worktree(clone, path, sha)
            except (GitError, ValueError) as error:
                self.record("worker.error", job["id"], step="reading",
                            reason=self.reason("reading_repo_skipped", repo=slug, error=error))
                continue
            records.append(record.to_dict())
            prepared.folder.update_meta(reading_records=records)
            repos.append(slug)
        copied, refused = research.copy_notes(self.machine.notes_root, job.get("note_paths") or [],
                                              os.path.join(reading, "notes"), self.config)
        for entry in refused:
            self.record("worker.note_refused", job["id"], path=self._cut(entry["path"], "tool_input_max_chars"),
                        reason_key=entry["reason"], reason=self.config["research_note_refusals"][entry["reason"]])
        self.record("worker.reading_prepared", job["id"], reading=reading, repos=repos, repo_count=len(repos),
                    notes=[entry["file"] for entry in copied], note_count=len(copied), refused_count=len(refused),
                    notes_root=self.machine.notes_root)
        repo_lines = [self.config["research_repos_line"].format(folder=research.repo_folder_name(slug), repo=slug)
                      for slug in repos] or [self.config["research_no_repos"]]
        note_lines = [self.config["research_notes_line"].format(file=entry["file"], path=entry["path"])
                      for entry in copied] or [self.config["research_no_notes"]]
        prompt = self.config["research_work_order_template"].format(
            worktree=prepared.record.path, reading=reading, repos="\n".join(repo_lines), notes="\n".join(note_lines),
            title=job["title"], prompt=job["prompt"] + self.retry_words(job))
        self.write_round_files(prepared, prompt, tools=self.config["read_tools"], extra_read_dirs=[reading])

    def repos_to_read(self, job: Dict[str, Any]) -> List[str]:
        """The other repos a research run gets to read beside its own: those its order names, then those worked in
        here before, the latest first. Not every repo here: each costs a fetch and a checkout."""
        others = [slug for slug in self.repos.slugs() if not same_slug(slug, job["repo"])]
        named = named_in(job["prompt"], others)
        cloned = sorted((slug for slug in others if slug not in named and self.repos.is_cloned(slug)),
                        key=self.repos.last_used, reverse=True)
        return sorted((named + cloned)[: self.config["research_repos_max"]])

    def write_round_files(self, prepared: PreparedRun, prompt: str, tools: Optional[Sequence[str]] = None,
                          extra_read_dirs: Sequence[str] = ()) -> None:
        try:
            notes = notes_server.notes_of(self.config)
            settings = run_settings.build_settings(
                self.config, run_settings.places_of(self), worktree=prepared.record.path,
                run_dir=str(prepared.folder.path), readable_paths=[] if tools else [prepared.record.main_git_dir], tools=tools,
                extra_read_dirs=extra_read_dirs, notes=notes)
            run_settings.write_run_files(prepared.folder, self.config, settings, notes)
        except run_settings.SettingsError as error:
            raise RoundFailed(self.note("preparation_failed", reason=str(error)))
        prepared.folder.write_text(prepared.folder.turn_path(prepared.round_number, "prompt"), prompt)

    def run_setup(self, prepared: PreparedRun, *, deadline: Optional[float] = None) -> Optional[str]:
        """The repo's setup command, if one is configured. It comes from machine.json (only
        the owner writes it) and runs outside the sandbox with the run's environment (SPEC, Isolation, and the proof)."""
        command = setup_command_for(self.machine, prepared.job["repo"])
        if not command:
            return None
        argv = list(command) if isinstance(command, list) else ["/bin/sh", "-c", command]
        started = time.time()
        timeout = self.config["setup_timeout_seconds"]
        if deadline is not None:  # a graph run's setup counts against the run's own time
            timeout = min(timeout, deadline - started)
            if timeout <= 0:
                return self.note("graph_failed", reason="Execution budget exhausted before setup.")
        try:
            exit_code, output = self._run_to_end(argv, prepared.record.path, timeout)
        except subprocess.TimeoutExpired:
            exit_code, output = -1, b"timed out\n"
        except OSError as error:
            exit_code, output = 127, str(error).encode()
        prepared.folder.write_text(prepared.folder.path / "setup.log", output.decode("utf-8", errors="replace"))
        self.record("worker.setup_ran", prepared.job_id, repo=prepared.job["repo"], exit_code=exit_code,
                    duration_ms=int((time.time() - started) * 1000), log=str(prepared.folder.path / "setup.log"))
        return None if exit_code == 0 else self.note("setup_failed", code=exit_code)

    def _run_to_end(self, argv: Sequence[str], cwd: str, timeout: float) -> tuple:
        """(exit code, output) of a command outside the sandbox. It ends with its timeout or with the
        worker, and takes what it started with it."""
        process = subprocess.Popen(argv, cwd=cwd, env=child_environment(self.config), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        deadline = time.monotonic() + timeout
        try:
            while True:
                try:
                    out, errors = process.communicate(timeout=self.config["process_poll_seconds"])
                    return process.returncode, out + errors
                except subprocess.TimeoutExpired:
                    if self._abandoned.is_set():
                        raise SystemExit("the worker is stopping")
                    if time.monotonic() >= deadline:
                        raise
        except BaseException:
            kill_process_group(process, self.config["kill_grace_seconds"])
            process.stdout.close()
            process.stderr.close()
            process.wait()
            raise

    # --- running a round ----------------------------------------------------------------

    def stamp_round(self, prepared: PreparedRun, request: TurnRequest) -> None:
        """The rules this round runs under, sent before the turn so a run killed before it
        reports is still stamped."""
        settings_bytes = prepared.folder.settings_path.read_bytes()
        policy_bytes = prepared.folder.policy_path.read_bytes()
        prompt_bytes = prepared.folder.turn_path(prepared.round_number, "prompt").read_bytes()
        try:
            settings: Any = json.loads(settings_bytes.decode("utf-8"))
        except ValueError:
            settings = None
        checkout = checkout_state(self.git, self.repo_root)
        self.record("worker.round_stamped", prepared.job_id, round=prepared.round_number,
                    lightkeeper=code_version() or checkout["commit"] or "of an unknown version",
                    lightkeeper_code=code_version(), lightkeeper_commit=checkout["commit"], lightkeeper_dirty=checkout["dirty"],
                    worker_started_commit=self.started_checkout["commit"],
                    worker_started_dirty=self.started_checkout["dirty"],
                    settings_sha256=hashlib.sha256(settings_bytes).hexdigest(),
                    policy_sha256=hashlib.sha256(policy_bytes).hexdigest(),
                    prompt_sha256=hashlib.sha256(prompt_bytes).hexdigest(),
                    appended_prompt_sha256=hashlib.sha256(
                        self.runner.appended_prompt(request).encode("utf-8")).hexdigest(),
                    owner_settings_digest=self.client.settings_digest,
                    model=request.model, tools=list(request.tools or self.config["work_tools"]),
                    settings=settings, **prepared.execution)
        self.flush()

    def _take_learnings(self, job, folder, session_id: str, round_number: int, turn: TurnResult) -> None:
        node = self._read_meta(folder).get("node")
        learned = self.learnings.take(turn, job["id"], session_id, round_number, node or job_kind(job))
        if node and learned:  # for the look back at the end of the run, which is told what its steps proposed
            folder.update_meta(proposed=[one["learning"] for one in learned])

    def _capture(self, job, folder, session_id, turn: TurnResult, seq: int) -> str:
        answer = original(turn.result, None)
        if not answer:
            path = self._session_transcript(folder, session_id)
            offset = folder.read_meta().get("transcript_offset")
            # For a resumed session an unknown boundary cannot prove which round spoke.
            if path and offset is not None:
                fallback = last_assistant_text(path, self.config["transcript_tail_bytes"], folder.read_meta()["turn_started_at"],
                                               offset, session_id)
                answer = original(turn.result, fallback)
        state = self.spool.capture(job, seq, session_id, answer)
        folder.update_meta(capture=state)
        return state

    def execute_turn(self, prepared: PreparedRun, request: TurnRequest, *, keep_answer: bool = True):
        """Common sandbox, live output, private capture and exit checks for every turn. An answer that is only
        learnings is not kept: they are taken out and sent where learnings go."""
        timeout = request.timeout_seconds
        prepared.turn_started_at = round(time.time(), 3)
        path = self._session_transcript(prepared.folder, prepared.session_id) if prepared.resume else None
        offset = os.path.getsize(path) if path else (None if prepared.resume else 0)
        prepared.folder.update_meta(round=prepared.round_number, turn_started_at=prepared.turn_started_at,
                                    transcript_offset=offset, turn_round=prepared.round_number, capture=None)
        self.learnings.ask(request)
        self.stamp_round(prepared, request)
        # Live output: the session's new transcript lines go up while the turn runs.
        live = LiveOutputTail(self.client, prepared.job_id, prepared.round_number,
                              lambda: self._session_transcript(prepared.folder, prepared.session_id),
                              self.config["live_output_seconds"], self.config["live_output_chunk_bytes"],
                              self.config["live_output_post_max_bytes"], **prepared.execution)
        live.start()
        try:
            turn = self.runner.run_turn(request, prepared.stop_turn)
        finally:
            live.halt()
        self._take_learnings(prepared.job, prepared.folder, prepared.session_id, prepared.round_number, turn)
        capture = self._capture(prepared.job, prepared.folder, prepared.session_id, turn,
                                prepared.execution.get("seq", 0)) if keep_answer else None
        self.record_leftover_processes(prepared, turn)
        self._tell_without_notes_once(prepared, turn)
        if turn.timed_out:
            self.record("worker.run_killed", prepared.job_id, round=prepared.round_number,
                        seconds=timeout,
                        reason=self.config["run_killed_reasons"]["timeout"])
        if turn.isolation_problem:
            return turn, capture, self.note("isolation_not_proven", reason=turn.isolation_problem)
        self.record_permission_denials(prepared, turn.result)
        decided = outcomes.round_outcome(turn.exit_code, turn.result, prepared.folder.hook_records(prepared.round_number),
                                         turn.timed_out, self.config["attention_notification_types"],
                                         sweep_error=turn.sweep_error)
        if not decided.succeeded:
            known, said = again.why_it_ended(turn.result, str(decided.values.get("reason") or ""))
            if known and decided.reason_key in ("exit_nonzero", "result_error", "stop_failure"):
                return turn, capture, self.note(known, machine=self.machine_name, **said)
            values = dict(decided.values)
            if decided.reason_key == "timed_out":
                values["seconds"] = timeout
            if decided.reason_key in ("exit_nonzero", "result_error", "stop_failure"):
                values["reason"] = "see the private run record"
            return turn, capture, self.note(decided.reason_key, **values)
        return turn, capture, None

    def run_round(self, prepared: PreparedRun) -> None:
        prefix = "fix_" if prepared.kind == KIND_FIX else prepared.answers["config"] if prepared.answers else ""
        timeout = self.config[prefix + "turn_timeout_seconds"]
        request = TurnRequest(cwd=prepared.record.path, session_id=prepared.session_id, resume=prepared.resume,
                              run_dir=str(prepared.folder.path), round_number=prepared.round_number,
                              settings_path=str(prepared.folder.settings_path), model=self.config[prefix + "model"],
                              timeout_seconds=timeout,
                              tools=list(self.config["read_tools"]) if prepared.is_research else None,
                              # Every kind of run answers in a structured form; a coding run's is
                              # its own report of how it went.
                              json_schema=self.config[(prefix or "run_") + "report_schema"])
        turn, _, failure = self.execute_turn(prepared, request)
        if self.lease_lost(prepared, turn_ran=True):
            return
        if failure:
            self.report_failed(prepared, failure, turn)
            return
        if prepared.answers:
            self.deliver_research(prepared, turn)
            return
        if prepared.kind == KIND_FIX:
            self.deliver_fix(prepared, turn)
            return
        answer = (turn.result or {}).get("structured_output")
        try:
            head_sha, _ = results.freeze(self, prepared, answer)
            self.hand_in(prepared, head_sha, turn, answer)
        except RoundFailed as failure:
            self.report_failed(prepared, failure.note, turn)
        except LeaseLost:
            self.lease_lost(prepared, turn_ran=True)

    def hand_in(self, prepared: PreparedRun, head_sha: str, turn: TurnResult, answer: Any) -> None:
        """The round has a result: the change goes to the service to be read, and the round is reported."""
        run = self._round_facts(prepared, turn)
        folder = RunFolder.for_job(self.state_dir, prepared.job_id, prepared.job["attempt"])
        try:
            results.prepare_hand_in(self, prepared, head_sha, run, answer)
        except (GitError, OSError, ValueError) as error:
            raise RoundFailed(self.note("result_failed", reason=str(error)))
        if prepared.renewer is not None and prepared.renewer.lost_status is not None:
            raise LeaseLost()
        self._report(prepared.job_id, dict({"outcome": "ready", "head_sha": head_sha, "note": None, "run": run}, **self._cost(turn)),
                     self._upload_round_transcript(prepared), results_of=[(prepared.job_id, folder, head_sha)], prepared=prepared)

    def deliver_fix(self, prepared: PreparedRun, turn: TurnResult) -> None:
        try:
            entries, made = fixes.make_results(self, prepared, turn)
        except LeaseLost:
            self.lease_lost(prepared, turn_ran=True)
            return
        transcript = self._upload_round_transcript(prepared)
        self._report(prepared.job_id, dict({"outcome": "fix", "fixes": entries, "note": None,
                                            "run": self._round_facts(prepared, turn)}, **self._cost(turn)), transcript,
                     results_of=made, prepared=prepared)

    @staticmethod
    def _cost(turn: Optional[TurnResult]) -> Dict[str, Any]:
        result = (turn.result if turn else None) or {}
        cost = result.get("total_cost_usd")
        duration = result.get("duration_ms")
        return {"cost_usd": cost if isinstance(cost, (int, float)) else None,
                "duration_ms": int(duration) if isinstance(duration, (int, float)) else None}

    def record_leftover_processes(self, prepared: PreparedRun, turn: TurnResult) -> None:
        """Processes that left the turn's group and were killed after it (SPEC, Isolation, and the proof)."""
        for entry in getattr(turn, "leftover_processes", None) or []:
            self.record("worker.run_killed", prepared.job_id, round=prepared.round_number, pid=entry.get("pid"),
                        started=entry.get("started"), reason=self.config["run_killed_reasons"]["escaped"])
        if getattr(turn, "sweep_error", None):
            self.record("worker.error", prepared.job_id, step="sweep", reason=turn.sweep_error,
                        round=prepared.round_number)

    def record_permission_denials(self, prepared: PreparedRun, result: Optional[Dict[str, Any]]) -> None:
        """Permission rules refuse before the hook runs, so these refusals reach the trace
        only from the result. The result lists the hook's refusals too; those are already
        traced by the hook, with the reason, so each refused call is recorded once."""
        refused_by_hook = {record.get("tool_use_id") for record in prepared.folder.hook_records(prepared.round_number)
                           if record.get("event") == DENIED_RECORD and record.get("tool_use_id")}
        denials = (result or {}).get("permission_denials")
        for denial in denials if isinstance(denials, list) else []:
            if not isinstance(denial, dict):
                continue
            if denial.get("tool_use_id") and denial.get("tool_use_id") in refused_by_hook:
                continue
            tool_input = denial.get("tool_input") if isinstance(denial.get("tool_input"), dict) else {}
            shown = next((tool_input[key] for key in ("command", "file_path", "path", "pattern")
                          if isinstance(tool_input.get(key), str)), "")
            self.record("tool.denied", prepared.job_id, source="permission_rule",
                        tool_name=str(denial.get("tool_name") or ""), tool_use_id=str(denial.get("tool_use_id") or ""),
                        input=self._cut(shown, "tool_input_max_chars"), round=prepared.round_number,
                        session_id=prepared.session_id)

    def check_workspace(self, prepared: PreparedRun) -> None:
        self.check_record(prepared, prepared.record)

    def check_record(self, prepared: PreparedRun, record: WorktreeRecord) -> None:
        if self.git.pointer_problem(record):
            raise RoundFailed(self.note("pointer_changed"))
        try:
            self.git.check_shared_state(record.clone)
            if prepared.job.get("graph_version"):
                self.git.check_filters(record)
        except GitTampered as error:
            self.record("worker.error", prepared.job_id, step="git_check", reason=str(error), clone=record.clone)
            raise RoundFailed(self.note("git_tampered", reason=str(error)))
        except GitError as error:
            raise RoundFailed(self.note("result_failed", reason=str(error)))
        try:
            # Before any git call that reads the worktree's files (status, add, commit).
            problem = self.git.worktree_problem(record)
        except GitError as error:
            problem = str(error)
        if problem:
            self.record("worker.error", prepared.job_id, step="git_check", reason=problem, worktree=record.path)
            raise RoundFailed(self.note("worktree_tampered", reason=problem))

    def no_commit_note(self, answer: Any) -> FailureNote:
        """A run that finished its job by finding nothing to change made no commit
        either. The failure's key is the same; the note says what it found."""
        summary = answer.get("summary") if isinstance(answer, dict) and answer.get("status") == "done" else None
        if not isinstance(summary, str) or not summary.strip():
            return self.note("no_new_commit")
        return FailureNote(self.note("no_new_commit_done", summary=summary.strip()), "no_new_commit")

    def deliver_research(self, prepared: PreparedRun, turn: TurnResult) -> None:
        """Step 5 for a research run or a plan check: the run's structured answer goes to the
        service as the report, which checks it. A refusal is the run's failure, with
        the service's reason. Nothing is committed."""
        words = prepared.answers or ANSWER_KINDS[KIND_RESEARCH]
        report = (turn.result or {}).get("structured_output")
        if not isinstance(report, dict):
            self.report_failed(prepared, self.note(words["no_answer"]), turn)
            return
        if prepared.kind == KIND_CHECK:
            # What the worker's own git found goes in beside the run's answer, whatever the run said.
            report = dict(report, merge_conflicts=prepared.folder.read_meta().get("check_merge_conflicts") or [])
        done = {"outcome": words["outcome"], "note": None,
                "run": self._round_facts(prepared, turn)}
        attempts = self.config["report_retry_attempts"]
        answer: Dict[str, Any] = {}
        for attempt in range(1, attempts + 1):
            try:
                answer = self._put_answer(prepared.kind, prepared.job_id, report)
                break
            except ServiceUnreachable as error:
                if attempt == attempts:
                    # Written down with the report that follows it; the next iteration (or a
                    # restarted worker) uploads it before claiming, like any unanswered report.
                    self.record("worker.error", prepared.job_id, step=words["step"], reason=str(error),
                                kept_to_send_again=True)
                    transcript = self._upload_round_transcript(prepared)
                    self._report(prepared.job_id, dict(done, **self._cost(turn)), transcript,
                                 answer_report=(words["pending"], report), prepared=prepared)
                    return
                self._stopping.wait(self.config["report_retry_seconds"])
            except ServiceError as error:
                if error.transient:
                    self._report(prepared.job_id, dict(done, **self._cost(turn)),
                                 self._upload_round_transcript(prepared),
                                 answer_report=(words["pending"], report), prepared=prepared)
                    return
                self._answer_refused(prepared.kind, prepared.job_id, error)
                self.report_failed(prepared, self._refused_note(error, prepared.kind), turn)
                return
        stored = self._answer_uploaded(prepared.kind, prepared.job_id, answer)
        # A restarted worker reads this to report the job as the report it is.
        prepared.folder.update_meta(**{words["stored"]: stored.get("sha256") or "unknown"})
        transcript = self._upload_round_transcript(prepared)
        self._report(prepared.job_id, dict(done, **self._cost(turn)), transcript, prepared=prepared)

    def _put_answer(self, kind: str, job_id: str, report: Dict[str, Any]) -> Dict[str, Any]:
        if kind == KIND_CHECK:
            return self.client.put_check_report(job_id, report)
        return self.client.put_research_report(job_id, report)

    def _answer_uploaded(self, kind: str, job_id: str, answer: Dict[str, Any]) -> Dict[str, Any]:
        stored = answer.get("stored") if isinstance(answer, dict) and isinstance(answer.get("stored"), dict) else {}
        if kind == KIND_CHECK:
            self.record("worker.check_report_uploaded", job_id, verdict=stored.get("verdict"),
                        unmet=stored.get("unmet"), high_alerts=stored.get("high_alerts"),
                        sha256=stored.get("sha256"), attempt=stored.get("attempt"))
        else:
            self.record("worker.report_uploaded", job_id, blocks=stored.get("blocks"), tickets=stored.get("tickets"),
                        sha256=stored.get("sha256"), attempt=stored.get("attempt"))
        return stored

    def _answer_refused(self, kind: str, job_id: str, error: ServiceError) -> None:
        self.record("worker.error", job_id, step=ANSWER_KINDS[kind]["step"], reason=str(error),
                    code=error.code, status=error.status)

    def _refused_note(self, error: ServiceError, kind: str = KIND_RESEARCH) -> FailureNote:
        return self.note(ANSWER_KINDS[kind]["refused"], reason=error.message or error.code)

    # --- transcript and report ----------------------------------------------------------

    def _session_transcript(self, folder: RunFolder, session_id: str) -> Optional[str]:
        recorded = [r.get("transcript_path") for r in folder.hook_records() if r.get("session_id") == session_id]
        return find_transcript(self.config.path("claude_projects_dir"), session_id, [p for p in recorded if p])

    def upload_transcript(self, job_id: str, folder: RunFolder, session_id: str, round_number: int,
                          all_rounds: bool = False, commands: Optional[list] = None) -> bool:
        """Upload the session's transcript as this round's. False only when the service could
        not be reached, so the upload is worth trying again; every other outcome is traced."""
        records = folder.hook_records(None if all_rounds else round_number)
        recorded = [r.get("transcript_path") for r in records if r.get("session_id") == session_id]
        path = find_transcript(self.config.path("claude_projects_dir"), session_id, [p for p in recorded if p])
        if path is None:
            self.record("worker.error", job_id, step="transcript", reason=self.reason("no_transcript"),
                        session_id=session_id, round=round_number)
            return True
        self.flush()  # the round's events land before transcript.stored
        try:
            with open(path, "rb") as handle:
                data = handle.read()
            meta = self._read_meta(folder)
            execution = dict(attempt=meta["attempt"], seq=meta["seq"]) if "seq" in meta else {}
            answer = self.client.put_transcript(job_id, session_id, round_number, data, **execution)
        except ServiceUnreachable as error:
            self.record("worker.error", job_id, step="transcript", reason=str(error), round=round_number)
            return False
        except (OSError, ServiceError) as error:
            self.record("worker.error", job_id, step="transcript", reason=str(error), round=round_number)
            return not (isinstance(error, ServiceError) and error.transient)
        stored = answer.get("stored") if isinstance(answer, dict) else None
        if commands is not None and stored and stored.get("sha256") == hashlib.sha256(data).hexdigest():
            commands.extend(command_receipts(data, session_id, stored["sha256"]))
        self.record("worker.transcript_uploaded", job_id, round=round_number, bytes=len(data), path=path,
                    session_id=session_id, sha256=(stored or {}).get("sha256"))
        return True

    @staticmethod
    def _transcript_retry(folder: RunFolder, session_id: str, round_number: int,
                          all_rounds: bool = False) -> Dict[str, Any]:
        return {"folder": str(folder.path), "session_id": session_id, "round": round_number, "all_rounds": all_rounds}

    def _upload_round_transcript(self, prepared: PreparedRun) -> Optional[Dict[str, Any]]:
        """Upload the round's transcript; what to retry later if the service was unreachable."""
        if prepared.job.get("graph_version"):
            return None  # each node uploads its own transcript
        if self.upload_transcript(prepared.job_id, prepared.folder, prepared.session_id, prepared.round_number):
            return None
        return self._transcript_retry(prepared.folder, prepared.session_id, prepared.round_number)

    def _round_facts(self, prepared: PreparedRun, turn: Optional[TurnResult],
                     failure_note: Optional[str] = None) -> Dict[str, Any]:
        """`run_facts` for a round of this process. The transcript is read only when a turn ran:
        before that, the last words in it are an earlier round's."""
        ran = turn is not None
        return self.run_facts(prepared.kind, turn, prepared.folder if ran else None, prepared.session_id,
                              failure_note=failure_note, not_before=prepared.turn_started_at)

    def report_failed(self, prepared: PreparedRun, note: str, turn: Optional[TurnResult] = None) -> None:
        transcript = self._upload_round_transcript(prepared)
        cost = self._cost(turn)
        if prepared.job.get("graph_version"):  # every step of the round was paid for, not only the last
            meta = prepared.folder.read_meta()
            if meta.get("graph_round") == prepared.round_number:
                cost = {"cost_usd": meta["cost"], "duration_ms": meta["duration"]}
        self._report(prepared.job_id, dict({"outcome": "failed", "note": note,
                                            "run": self._round_facts(prepared, turn, failure_note=note)},
                                           **cost), transcript, prepared=prepared)

    # --- reports the service has not answered -------------------------------------------

    def _pending_dir(self) -> str:
        return os.path.join(self.state_dir, "pending-reports")

    def _pending_path(self, job_id: str) -> str:
        return os.path.join(self._pending_dir(), job_id + ".json")

    def _write_pending(self, job_id: str, pending: Dict[str, Any]) -> None:
        os.makedirs(self._pending_dir(), mode=0o700, exist_ok=True)
        path = self._pending_path(job_id)
        temporary = path + ".tmp"
        descriptor = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as handle:
            json.dump(pending, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)

    def _drop_pending(self, job_id: str) -> None:
        try:
            os.remove(self._pending_path(job_id))
        except FileNotFoundError:
            pass

    def _report(self, job_id: str, body: Dict[str, Any], transcript: Optional[Dict[str, Any]] = None,
                answer_report: Optional[tuple] = None, results_of: Optional[List[tuple]] = None, *,
                prepared=None, job=None, session_id=None) -> None:
        """Persist the finished run before sending. After an outage or a transient refusal, retry
        the saved report before claiming work, even across a worker restart. Until it
        lands the job stays `running` and keeps its place."""
        if prepared is not None:
            job, session_id = prepared.job, prepared.session_id
        if job:
            body = dict(body, session_id=session_id, attempt=job["attempt"], round=job["round"])
            self.spool.mark_refusal(job_id, body)
        pending = {"job_id": job_id, "body": body, "transcript": transcript, "written_at": round(time.time(), 3)}
        if answer_report is not None:
            # (key, report): a research report or a check report the service has not taken yet.
            pending[answer_report[0]] = answer_report[1]
        # What was made, for the service to show. The changes themselves are in the runs' folders.
        pending["results"] = [{"job_id": of, "folder": str(folder.path), "head_sha": sha} for of, folder, sha in results_of or []]
        self._write_pending(job_id, pending)
        if transcript is not None or answer_report is not None or self.spool.pending(job_id):
            return  # the transcript and a stored report go first; all are retried together
        body = self._upload_results(job_id, pending)
        if body is None:
            return
        self.flush()  # the round's worker.* events land before the service's run.* event
        attempts = self.config["report_retry_attempts"]
        for attempt in range(1, attempts + 1):
            try:
                self.client.report(job_id, body)
                self._drop_pending(job_id)
                return
            except ServiceUnreachable as error:
                if attempt == attempts:
                    self.record("worker.error", job_id, step="report", reason=str(error), outcome=body["outcome"],
                                kept_to_send_again=True)
                    return
                self._stopping.wait(self.config["report_retry_seconds"])
            except ServiceError as error:
                if error.transient:
                    self.record("worker.error", job_id, step="report", status=error.status, outcome=body["outcome"],
                                kept_to_send_again=True)
                    return
                self.record("worker.error", job_id, step="report", reason=str(error), outcome=body["outcome"])
                self._refused_report(job_id, body, error)
                return

    def _upload_results(self, job_id: str, pending: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """The report's body once the service has every change it names, or None to try again later. A change the
        service will not take makes the round a failed one; in a fix it only leaves that pull request as it was."""
        body = pending["body"]
        for one in pending.get("results") or []:
            try:
                results.upload(self, one["job_id"], RunFolder(one["folder"]), one["head_sha"])
            except ServiceUnreachable:
                return None
            except (ServiceError, OSError, ValueError) as error:
                if isinstance(error, ServiceError) and error.transient:
                    return None
                note = results.refused(self, one["job_id"], error)
                if body["outcome"] == "fix":
                    body = dict(body, fixes=[fixes.left_as_it_was(entry, note) if entry["job"] == one["job_id"] else entry
                                             for entry in body["fixes"]])
                else:
                    body = dict({key: value for key, value in body.items() if key != "head_sha"}, outcome="failed", note=note,
                                run=dict(body.get("run") or {}, failure_mode=note.key))
        self._write_pending(job_id, dict(pending, body=body, results=[]))
        return body

    def _refused_report(self, job_id: str, body: Dict[str, Any], error: ServiceError) -> None:
        """The service will not take this report. 409 can mean the job moved on, and then there is nothing to
        say. Otherwise the job would stay `running` with no one on it, so it is told once, as plainly as
        can be, that the run is over."""
        self._drop_pending(job_id)
        if body.get("outcome") == "failed" and "run" not in body:
            return  # this was that plain report
        note = self.note("report_refused", reason=error.message or error.code)
        plain = {"outcome": "failed", "note": note}
        plain.update({key: body[key] for key in ("session_id", "attempt", "round") if key in body})
        try:
            self.client.report(job_id, plain)
        except (ServiceError, ServiceUnreachable) as refused:
            self.record("worker.error", job_id, step="report", reason=str(refused), outcome="failed")

    def send_pending_reports(self) -> bool:
        """Retry pending reports oldest first, each after its
        transcript if that upload had failed too. True when none is left waiting."""
        if not self.spool.flush(self.at_work):
            return False
        try:
            names = sorted(name for name in os.listdir(self._pending_dir()) if name.endswith(".json"))
        except FileNotFoundError:
            return True
        for name in names:
            job_id = name[:-len(".json")]
            if job_id in self.at_work:
                continue  # its own lane is sending it
            try:
                with open(os.path.join(self._pending_dir(), name)) as handle:
                    pending = json.load(handle)
                body = pending["body"]
                if not JOB_ID_PATTERN.match(job_id) or pending.get("job_id") != job_id or not isinstance(body, dict):
                    raise ValueError("not a pending report")
            except (OSError, ValueError, KeyError, TypeError) as error:
                self.record("worker.error", job_id if JOB_ID_PATTERN.match(job_id) else None, step="report",
                            reason=self.reason("pending_report_unreadable", name=name, error=error))
                os.replace(os.path.join(self._pending_dir(), name), os.path.join(self._pending_dir(), name + ".bad"))
                continue
            self.spool.mark_refusal(job_id, body)
            if "session_id" in body:
                try:
                    current = self.client.get_job(job_id)
                    if (current.get("machine") != self.machine_name or any(
                            body.get(k) != current.get(k) for k in ("attempt", "round", "session_id"))):
                        # A replaced run cannot accept an unkeyed domain report or transcript.
                        self.record("worker.error", job_id, step="report", reason="Stale pending report")
                        self._drop_pending(job_id)
                        continue
                    if current.get("status") == "running":
                        self.client.renew(job_id)
                except ServiceUnreachable:
                    return False
                except ServiceError as error:
                    if error.transient:
                        return False
                    self.record("worker.error", job_id, step="report", reason="Pending run no longer owned")
                    self._drop_pending(job_id)
                    continue
            for kind, words in ANSWER_KINDS.items():
                waiting = pending.get(words["pending"])
                if not isinstance(waiting, dict):
                    continue
                try:
                    answer = self._put_answer(kind, job_id, waiting)
                except ServiceUnreachable:
                    return False
                except ServiceError as error:
                    if error.transient:
                        return False
                    self._answer_refused(kind, job_id, error)
                    refused = self._refused_note(error, kind)
                    body = dict(body, outcome="failed", note=refused,
                                run=dict(body.get("run") or {}, failure_mode=refused.key))
                else:
                    self._answer_uploaded(kind, job_id, answer)
                pending = dict(pending, body=body)
                pending.pop(words["pending"])
                self._write_pending(job_id, pending)
            transcript = pending.get("transcript")
            if isinstance(transcript, dict):
                if not self.upload_transcript(job_id, RunFolder(transcript["folder"]), transcript["session_id"],
                                              int(transcript["round"]), all_rounds=bool(transcript.get("all_rounds"))):
                    return False
                pending = dict(pending, transcript=None)
                self._write_pending(job_id, pending)
            body = self._upload_results(job_id, dict(pending, body=body))
            if body is None:
                return False
            self.flush()
            try:
                self.client.report(job_id, body)
            except ServiceUnreachable:
                return False
            except ServiceError as error:
                if error.transient:
                    return False
                # A definitive refusal can mean the job moved on while the report waited.
                self.record("worker.error", job_id, step="report", outcome=body.get("outcome"),
                            reason=self.reason("pending_report_refused", error=error))
                self._refused_report(job_id, body, error)
            self._drop_pending(job_id)
        return True
