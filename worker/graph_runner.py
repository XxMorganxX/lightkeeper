"""Execute only the current service assignment. The model never decides transitions."""
from __future__ import annotations

import copy
import json
import math
import os
import threading
import time
import uuid

from . import again, caches, premise, results
from .claude_runner import TurnRequest, TurnResult
from .git_workspace import GitError, WorktreeRecord
from .loop import LeaseLost, LeaseRenewer, PreparedRun, RoundFailed
from .run_folder import RunFolder
from .service_client import ServiceError, ServiceUnreachable


READ_ONLY = {"understand", "cross_check", "relevance", "challenge", "reinvestigate", "define", "research", "plan_challenge"}
# The coding steps that are told to read the repository's own instruction files (SPEC, Learnings).
FOLLOWS_THE_REPOSITORY = ("understand", "cross_check", "implement", "verify", "finalize")
NODES = {"code": {"understand", "cross_check",
                  "relevance", "challenge", "reinvestigate", "define", "implement", "verify", "finalize", "learn", "refresh"},
         "check": {"check"}, "research": {"research", "plan_challenge"}}
# The steps that judge whether the problem is still there: they are told where to look first.
PREMISE_NODES = ("relevance", "challenge", "reinvestigate", "understand", "cross_check")
# The first step of a round that puts a finished result on its branch as it is now. It carries the order.
REFRESH = "refresh"
ORDER_NODES = ("define", "understand", REFRESH)
# What the service refuses a step's receipt for when the answer did not hold what was asked.
EVIDENCE_ERRORS = ("invalid_node_result", "duplicate_criterion", "missing_ticket_coverage", "omitted_requirement",
                   "missing_criteria")
FINDINGS = ["confirmed", "partially_resolved", "uncertain", "resolved", "duplicate", "superseded",
            "changed_requirements"]
TEXT = {"type": "string", "minLength": 1}
BOOL = {"type": "boolean"}


def fields(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def array(items):
    return {"type": "array", "items": items}


# Where the second session of the last step keeps its transcript: this far above the step's own number. The service
# has the same number (execution_graph.BASE_SEQ), and a test holds the two to each other.
BASE_SEQ = 10000
# Where the look back at a run that failed keeps its transcript: it has no step of the graph (execution_graph.AFTER_SEQ).
AFTER_SEQ = 2 * BASE_SEQ


def schema(config, node):
    if node == "implement":
        return config["run_report_schema"]
    if node == "finalize":
        words = {"type": "string"}
        return fields(
            ci=array(fields(file=TEXT, name=TEXT, command=words, result=dict(TEXT, enum=["passed", "failed", "not_run"]),
                            why=words)),
            ci_files_without_checks=array(fields(file=TEXT, why=TEXT)),
            gaps=array(fields(id=TEXT, status=dict(TEXT, enum=["done", "not_needed", "follow_up", "owner"]), why=TEXT,
                              command=words)),
            follow_ups=array(fields(title=TEXT, kind=dict(TEXT, enum=["gap", "decision", "trade-off", "information"]),
                                    reason=TEXT, evidence=words, gaps=array(TEXT))),
            related=array(fields(ref=TEXT, evidence=TEXT)), summary=TEXT)
    if node == "learn":
        return fields(learnings=config["learnings"]["schema"])
    if node == "baseline":
        return fields(checks=array(fields(command=TEXT, same={"type": "boolean"}, why={"type": "string"})))
    if node == "verify":
        result = dict(TEXT, enum=["met", "unmet", "unverified"])
        return fields(criteria=array(fields(id=TEXT, result=result, evidence=TEXT)), summary=TEXT, high_alert=BOOL)
    if node in ORDER_NODES:
        # An understanding that finds nothing left to do has no order to give.
        text = TEXT if node == "define" else {"type": "string"}
        order = dict(problem=text, approach=text, scope=text, risks=array(TEXT), ready=BOOL, evidence=TEXT,
                     criteria=array(fields(id=TEXT, ref=TEXT, expected=TEXT, method=TEXT)))
        return fields(**(order if node == "define" else dict(verdict=dict(TEXT, enum=FINDINGS), **order)))
    if node == "cross_check":
        return fields(verdict=dict(TEXT, enum=FINDINGS), order_holds=BOOL, evidence=TEXT)
    if node == "plan_challenge":
        return fields(verdict=dict(TEXT, enum=["sound", "revise", "park"]), evidence=TEXT,
                      independence={"type": "string"}, independent_blocks=array({"type": "integer", "minimum": 1}))
    if node in ("research", "check"):
        report = copy.deepcopy(config[node + "_report_schema"])
        if node == "research":
            additions = dict(ticket_findings=array(fields(ref=TEXT, verdict=dict(TEXT, enum=FINDINGS), evidence=TEXT)),
                             shared_checks=array(TEXT))
        else:
            criterion = report["properties"]["runs"]["items"]["properties"]["criteria"]["items"]
            additions = dict(shared_results=array(criterion))
        report["properties"].update(additions)
        report["required"].extend(additions)
        return report
    return fields(verdict=dict(TEXT, enum=FINDINGS), evidence=TEXT)


class GraphRunner:
    def __init__(self, worker, prepared: PreparedRun):
        self.worker = worker
        self.run_info = prepared
        self.job = prepared.job
        self.config = worker.config
        self.git = worker.git
        self.client = worker.client
        self.root = prepared.folder
        self.base = self.root.read_meta()["base_sha"]
        self.round = prepared.round_number
        # What earlier attempts of an automatic retry used counts against this one. Feedback is its own budget.
        self.recovery = (self.job.get("recovery") or {}) if not self.round else {}
        self.prefix = "round-%d-" % self.round
        self.assigned = None  # the last assignment, for the look back at a run that fails

    def looks_back(self):
        """Whether this run ends with a session that looks back over it for learnings (learnings.collect)."""
        return bool(self.config["learnings"]["collect"] and self.run_info.kind == "code"
                    and (self.job.get("graph_version") or 0) >= 3)

    def fail(self, reason):
        raise RoundFailed(self.worker.note("graph_failed", reason=reason))

    def run(self):
        run = self.run_info
        try:
            self._drive()
        except LeaseLost:
            self.worker.lease_lost(run)
        except RoundFailed as error:
            if not self.worker.lease_lost(run):
                self.report_failed(error.note)
        except (GitError, ServiceError, ServiceUnreachable) as error:
            if not self.worker.lease_lost(run):
                reason = error.code if isinstance(error, ServiceError) else type(error).__name__
                key = "graph_evidence_missing" if reason in EVIDENCE_ERRORS else "graph_failed"
                self.report_failed(self.worker.note(key, reason=reason))

    def report_failed(self, note):
        self.worker.report_failed(self.run_info, note)
        self.look_back_after(note)

    def _drive(self):
        run = self.run_info
        meta = self.root.read_meta()
        if meta.get("disposable"):
            self.remove_disposable(WorktreeRecord.from_dict(meta["disposable"]))
        if meta.get("graph_round") != self.round:
            self.root.update_meta(graph_round=self.round, graph_start=time.time(), cost=0, duration=0,
                                  candidate=None, verified=None, implementation=None)
        assignment = self.asking(lambda: self.client.assignment(run.job_id))
        while not run.stop_turn.is_set():
            if (assignment.get("attempt") != self.job["attempt"] or assignment.get("round") != self.round
                    or type(assignment.get("seq")) is not int or assignment["seq"] < 1):
                self.fail("Invalid assignment or stale run.")
            node = assignment["node"]
            self.assigned = assignment
            if node not in NODES[run.kind]:
                return self.finish(assignment)
            body = (self.learn(assignment) if node == "learn" else self.refresh(assignment) if node == REFRESH
                    else self.execute(assignment))
            if run.stop_turn.is_set():
                break
            self.worker.flush()
            try:
                assignment = self.asking(lambda: self.hand_on(body))
            except (ServiceError, ServiceUnreachable) as error:
                # The ending was decided before the look back, and is handed in without its receipt.
                if node != "learn" or run.renewer.lost_status is not None:
                    raise
                self.worker.record("worker.error", run.job_id, step="learn", reason=str(error))
                return self.finish(dict(assignment, node=assignment["ending"]))
            if assignment.get("seq", 0) <= body["seq"]:
                self.fail("The service did not advance the assignment.")
        raise LeaseLost()

    def asking(self, call):
        """The service may restart at any time, and what it is asked here may be asked twice: a step's
        receipt is on disk and a repeated one is known by its digest."""
        def wait(seconds):
            if self.run_info.stop_turn.wait(seconds):
                raise LeaseLost()
            try:
                self.client.renew(self.run_info.job_id)  # an outage can outlast the lease, and a step needs a live one
            except (ServiceUnreachable, ServiceError):
                pass  # the call itself says what is wrong
        return again.trying(call, (ServiceUnreachable, ServiceError), self.config["service_wait_seconds"], wait,
                            passing=lambda error: isinstance(error, ServiceUnreachable) or error.transient)

    def hand_on(self, body):
        """A step's receipt, to the service. A machine that was cut off during the last step still holds its attempt
        for a while, and its lease may have run out: it is renewed first, or the verified work would be refused."""
        if body["node"] in ("finalize", "learn"):
            self.renew()
        return self.client.node_result(self.run_info.job_id, body)

    def renew(self):
        try:
            self.client.renew(self.run_info.job_id)
        except (ServiceUnreachable, ServiceError):
            pass  # the call that follows says what is wrong

    def check_base(self, candidate):
        """The base may have moved during the run: others are merged meanwhile."""
        run = self.run_info
        try:
            source = self.worker.repos.clone(self.job["repo"])
            self.git.fetch(source)
            now = self.git.remote_branch_sha(source, run.base_branch)
        except GitError as error:
            # Nobody answers. The result is as good as it was, and a merge looks at the base again.
            self.worker.record("worker.error", run.job_id, step="base", reason=str(error))
            return
        if now == self.base:
            return
        if not self.git.has_commit(run.record.clone, now):
            self.git.fetch_base(run.record.clone, source, run.base_branch)
        conflicts = self.git.merge_in_order(run.record.clone, now, [(1, candidate)])["conflicts"]
        if conflicts and (self.job.get("graph_version") or 0) < 3:
            raise RoundFailed(self.worker.note("base_changed"))
        # Finished work of today's steps is handed in all the same: a round of its own puts it on the branch.
        self.worker.record("worker.base_conflicts" if conflicts else "worker.base_moved", run.job_id, base_sha=now, was=self.base, candidate=candidate)

    def require_clean(self, run, sha):
        self.worker.check_workspace(run)
        if not sha or self.git.head_sha(run.record) != sha or self.git.is_dirty(run.record):
            self.fail("The checkout differs from the expected commit.")

    def prompt(self, assignment, step, meta):
        node = assignment["node"]
        refs = self.job.get("ticket_refs") or [self.job.get("task_ref") or self.job["id"]]
        context = dict(original=self.job["prompt"], feedback=self.run_info.feedback, refs=refs, base=self.base,
                       candidate=meta.get("candidate"), required_checks=self.job.get("required_checks", []),
                       history=assignment["history"])
        if self.recovery:
            context["recovery"] = {k: self.recovery.get(k) for k in ("retry", "limit", "failure_mode", "guidance")}
        review = self.job.get("preflight")
        if (node in PREMISE_NODES and review
                and review.get("decision") != "sound" and review.get("mode") == "enforce"):
            context["preflight_finding_to_check_independently"] = review["reason"]
        if node in PREMISE_NODES:
            points = premise.starting_points(self.worker, self.job, self.run_info.record.clone, self.base)
            if points:
                context["starting_points"] = points
        extra = ""
        if node in ("research", "check"):
            extra = self.root.turn_path(self.round, "prompt").read_text()
            context["shared_checks"] = meta.get("shared_checks", [])
        elif node == "implement":
            extra = self.config["work_order_template"].format(worktree=step.record.path, title=self.job["title"],
                                                              prompt=self.job["prompt"], branch=step.record.branch)
        elif node == "finalize":
            context.update(gaps=assignment["gaps"], ci_files=self.ci_files(step.record),
                           open_tasks=[{k: task[k] for k in ("ref", "title", "outcome", "done_when")}
                                       for task in assignment["open_tasks"]])
        elif node in READ_ONLY:
            extra = self.config["graph_read_only_words"]
            if node == "plan_challenge":
                context["reading"] = meta.get("reading_dir")
        instructions = self.config["graph_instructions"][node]
        if node in FOLLOWS_THE_REPOSITORY:
            instructions += "\n" + self.config["graph_instruction_files_words"]
        return self.config["graph_step_template"].format(
            order=extra, step=node, worktree=step.record.path, instructions=instructions,
            evidence=json.dumps(context, ensure_ascii=False))

    def execute(self, assignment):
        run = self.run_info
        node, seq = assignment["node"], assignment["seq"]
        folder = RunFolder(self.root.path / (self.prefix + "node-%d" % seq))
        receipt = folder.path / "node-result.json"
        # The last step before handing in may be given up: the work is verified by then, and must not be lost to it.
        last = node == "finalize"
        if receipt.exists():
            body = json.loads(receipt.read_text())
            if any(body[k] != assignment[k] for k in ("assignment_id", "node", "input_digest")):
                self.fail("Stored node no longer matches the assignment.")
            return body
        if folder.exists():
            self.worker.recover_turn(self.job, folder, folder.read_meta()["session_id"], seq)
            self.worker.upload_transcript(run.job_id, folder, folder.read_meta()["session_id"], self.round)
            if last:
                return self.skip(assignment, folder, folder.read_meta()["session_id"], "The session was interrupted.")
            self.fail("Interrupted turn. Preserved existing work for inspection.")
        meta = self.root.read_meta()
        deadline = (meta["graph_start"] + self.config["graph_timeout_seconds"]
                    - (self.recovery.get("elapsed_seconds") or 0))
        spent = meta["cost"] + (self.recovery.get("spent_usd") or 0)
        if time.time() >= deadline or spent >= self.config["graph_cost_limit_usd"]:
            if last:
                folder.create()
                return self.skip(assignment, folder, str(uuid.uuid4()), "Execution budget exhausted.")
            self.fail("Execution budget exhausted.")
        history = assignment["history"]
        if node == "implement":
            orders = [h["output"] for h in history if h["node"] in ORDER_NODES]
            if not orders or orders[-1].get("ready") is not True or not orders[-1].get("criteria"):
                self.fail("No ready work order.")
            criteria = orders[-1]["criteria"]
            expected = {c["expected"] for c in criteria}
            refs = self.job.get("ticket_refs") or [self.job.get("task_ref") or self.job["id"]]
            if (not set(self.job.get("required_checks") or []) <= expected
                    or {c["ref"] for c in criteria} != set(refs)):
                self.fail("Work order omits an approved requirement.")
            self.require_clean(run, meta["candidate"] or run.since_sha)
            if not meta["candidate"] and not self.round:
                failure = self.worker.run_setup(run, deadline=deadline)
                if time.time() >= deadline:
                    self.fail("Execution budget exhausted during setup.")
                if failure:
                    raise RoundFailed(failure)
        record = run.record
        if node in READ_ONLY and self.round:
            self.require_clean(run, run.since_sha)
            path = record.path + "-evaluate-%d-%d" % (self.round, seq)
            record = self.git.create_detached_worktree(record.clone, path, self.base)
        if node in ("verify", "finalize"):
            self.require_clean(run, meta["candidate"])
            path = record.path + "-%s-%d-%d" % (node, self.round, seq)
            record = self.git.create_detached_worktree(record.clone, path, meta["candidate"])
        try:
            if record != run.record:
                self.root.update_meta(disposable=record.to_dict())
            role = "research" if node in READ_ONLY else ("code" if node == "implement" else "check")
            session = str(uuid.uuid4())
            folder.create()
            folder.write_meta(dict(job_id=run.job_id, attempt=self.job["attempt"], round=self.round, seq=seq,
                                   session_id=session, node=node, kind=role, worktree=record.path,
                                   outbox_path=str(self.worker.outbox.path), read_roots=meta.get("read_roots", [])))
            step = PreparedRun(dict(self.job, kind=role), folder, record, session, False, run.base_branch,
                               meta["candidate"] or run.since_sha, run.feedback)
            step.execution = dict(attempt=self.job["attempt"], seq=seq, session_id=session)
            step.renewer, step.stop_turn = run.renewer, run.stop_turn
            tools = self.config["read_tools"] if step.is_research else None
            self.worker.write_round_files(step, self.prompt(assignment, step, meta), tools, meta.get("read_roots", []))
            prefix = step.answers["config"] if step.answers else ""
            # Git, setup and the copies all count against the one deadline.
            timeout = min(deadline - time.time(), self.config[prefix + "turn_timeout_seconds"])
            if timeout <= 0:
                if last:
                    return self.skip(assignment, folder, session, "Execution budget exhausted.")
                self.fail("Execution budget exhausted.")
            request = TurnRequest(record.path, session, False, str(folder.path), self.round, str(folder.settings_path),
                                  self.config[prefix + "model"], timeout, tools=tools, json_schema=schema(self.config, node))
            if run.stop_turn.is_set():
                raise LeaseLost()
            turn, capture, failure = self.worker.execute_turn(step, request)
            # A turn is paid for even if its evidence cannot be used or the service refuses the receipt.
            cost = self.worker._cost(turn)
            cost["duration_ms"] = int(turn.duration_seconds * 1000)
            amount = cost["cost_usd"]
            valid_cost = type(amount) in (int, float) and math.isfinite(amount) and amount >= 0
            self.root.update_meta(cost=meta["cost"] + (amount if valid_cost else 0),
                                  duration=meta["duration"] + cost["duration_ms"])
            commands = []
            for attempt in range(self.config["report_retry_attempts"]):
                if last:
                    self.renew()
                if self.worker.upload_transcript(run.job_id, folder, session, self.round, commands=commands):
                    break
                if attempt + 1 == self.config["report_retry_attempts"]:
                    if last:  # the work is verified: it is not to be lost over a record of what came after
                        return self.skip(assignment, folder, session, "The execution transcript could not be uploaded.",
                                         run, cost)
                    self.fail("The execution transcript could not be uploaded.")
                if run.stop_turn.wait(self.config["report_retry_seconds"]):
                    raise LeaseLost()
            if run.stop_turn.is_set():
                raise LeaseLost()
            if failure:
                if last and not turn.isolation_problem:
                    return self.skip(assignment, folder, session, failure, run, cost)
                raise RoundFailed(failure)
            if not valid_cost:
                if last:
                    return self.skip(assignment, folder, session, "No usable cost returned.", run)
                self.fail("No usable cost returned.")
            if capture == "pending":
                # A lost chunk acknowledgement is replayable at the same cursor. Keep the
                # assignment until the original is safe, even when the model turn finished.
                for _ in range(self.config["report_retry_attempts"] - 1):
                    if run.stop_turn.wait(self.config["report_retry_seconds"]):
                        raise LeaseLost()
                    capture = self.worker.spool.retry(self.job, seq)
                    if capture != "pending":
                        folder.update_meta(capture=capture)
                        break
            output = turn.result.get("structured_output")
            if last and (capture != "stored" or not isinstance(output, dict)):
                return self.skip(assignment, folder, session, "No usable answer was captured.", run, cost)
            if capture == "missing":
                raise RoundFailed(self.worker.note("graph_evidence_missing", reason="No answer was captured."))
            if capture != "stored":
                self.fail("The original answer is %s." % capture)
            if not isinstance(output, dict):
                raise RoundFailed(self.worker.note("graph_evidence_missing", reason="No structured answer."))
            # A refused call does not end the step: it did not happen, it is in the trace, and what the agent made
            # is checked by itself (its files, its git folder, its commit).
            head, extra = None, {}
            if node == "implement":
                done = output.get("status") == "done"
                # A repair pass may only have to prove what the candidate already holds.
                allow_unchanged = not done or bool(self.round or meta["candidate"])
                head, changed = results.freeze(self.worker, step, output, allow_unchanged=allow_unchanged)
                if not changed and done and head != step.since_sha:
                    self.fail("The checked out revision does not match the submitted candidate.")
                if done and not self.git.is_ancestor(record.git_dir, self.base, "HEAD"):
                    self.fail("Candidate does not include the evaluated base.")
                if not changed and not done and not meta["candidate"]:
                    head = None
                if head:
                    self.require_clean(step, head)
                self.root.update_meta(candidate=head, verified=None, implementation=seq)
                output = self.worker.run_facts("code", turn)["self_report"]
            elif node == "verify":
                head = meta["candidate"]
                self.require_clean(step, head)
                self.require_clean(run, head)
                self.root.update_meta(verified=head if verified(history, output) else None)
            elif node == "finalize":
                head = meta["candidate"]
                self.require_clean(run, head)
                self.worker.check_record(step, record)
                # A check that ran on other files than the commit's says nothing about the commit.
                extra = dict(changed=self.git.head_sha(record) != head or self.git.has_tracked_changes(record),
                             ci_files=self.ci_files(record),
                             shown={task["ref"]: task["revision"] for task in assignment["open_tasks"]})
            elif node == "check":
                output = dict(output, merge_conflicts=meta["check_merge_conflicts"])
            else:
                self.require_clean(step, self.base)
            body = {k: assignment[k] for k in ("attempt", "round", "seq", "node", "assignment_id", "input_digest")}
            # The service reads the full output from the sealed answer. Avoid sending large
            # text again or expanding the ordinary request limit.
            body.update(session_id=session, base_sha=self.base, head_sha=head, output=output, commands=commands[:256],
                        **cost, **extra)
            if self.looks_back():
                body["learn"] = True
            if len(json.dumps(body, ensure_ascii=False).encode()) > 250 * 1024:
                body["output"] = {"merge_conflicts": meta["check_merge_conflicts"]} if node == "check" else {}
            folder.write_text(receipt, json.dumps(body))
        finally:
            if record != run.record:
                self.remove_disposable(record)
        # The receipt is on disk already: a restart from here on hands it in as it is, and a failed check stays one.
        return self.on_base(assignment, body, receipt, deadline) if last else body

    def on_base(self, assignment, body, receipt, deadline):
        """A check that failed is run once more on the base commit, by a second session in a copy of that commit and
        in the same sandbox: what fails there too was not broken by this work. Where that cannot be done, the check
        stays failed. The service reads the outcome from the transcript (SPEC, Checks before and during a run)."""
        failed = [one for one in body["output"].get("ci", [])
                  if one.get("result") == "failed" and str(one.get("command") or "").strip()]
        run, meta = self.run_info, self.root.read_meta()
        spent = meta["cost"] + (self.recovery.get("spent_usd") or 0)
        timeout = min(deadline - time.time(), self.config["check_turn_timeout_seconds"])
        if not failed or timeout <= 0 or spent >= self.config["graph_cost_limit_usd"]:
            return body
        seq = assignment["seq"] + BASE_SEQ
        try:
            record = self.git.create_detached_worktree(run.record.clone, "%s-base-%d-%d" % (
                run.record.path, self.round, assignment["seq"]), self.base)
        except (GitError, OSError):
            return body  # no copy of the base, so nothing is shown about it: the check stays failed
        try:
            self.root.update_meta(disposable=record.to_dict())
            session = str(uuid.uuid4())
            folder = RunFolder(self.root.path / (self.prefix + "node-%d-base" % assignment["seq"]))
            folder.create()
            folder.write_meta(dict(job_id=run.job_id, attempt=self.job["attempt"], round=self.round, seq=seq,
                                   session_id=session, node="baseline", kind="check", worktree=record.path,
                                   outbox_path=str(self.worker.outbox.path), read_roots=meta.get("read_roots", [])))
            step = PreparedRun(dict(self.job, kind="check"), folder, record, session, False, run.base_branch,
                               self.base, run.feedback)
            step.execution = dict(attempt=self.job["attempt"], seq=seq, session_id=session)
            step.renewer, step.stop_turn = run.renewer, run.stop_turn
            asked = [dict(name=one.get("name"), command=one["command"], seen_on_the_change=one.get("why")) for one in failed]
            try:
                self.worker.write_round_files(step, self.config["graph_step_template"].format(
                    order="", step="baseline", worktree=record.path,
                    instructions=self.config["baseline_instructions"],
                    evidence=json.dumps(dict(base=self.base, checks=asked), ensure_ascii=False)),
                    None, meta.get("read_roots", []))
            except RoundFailed:
                return body
            request = TurnRequest(record.path, session, False, str(folder.path), self.round, str(folder.settings_path),
                                  self.config["check_model"], timeout, tools=None,
                                  json_schema=schema(self.config, "baseline"))
            if run.stop_turn.is_set():
                raise LeaseLost()
            turn, _, failure = self.worker.execute_turn(step, request)
            amount = self.worker._cost(turn)["cost_usd"]
            amount = amount if type(amount) in (int, float) and math.isfinite(amount) and amount >= 0 else 0
            duration = int(turn.duration_seconds * 1000)
            self.root.update_meta(cost=meta["cost"] + amount, duration=meta["duration"] + duration)
            body.update(cost_usd=body["cost_usd"] + amount, duration_ms=body["duration_ms"] + duration)
            uploaded = self.worker.upload_transcript(run.job_id, folder, session, self.round)
            if run.stop_turn.is_set():
                raise LeaseLost()
            if turn.isolation_problem:
                raise RoundFailed(failure)
            # The copy that is handed in is the one that was verified, whatever this session ran.
            self.require_clean(run, meta["candidate"])
            self.worker.check_record(step, record)
            answer = (turn.result or {}).get("structured_output")
            if uploaded and not failure and isinstance(answer, dict):
                body["baseline"] = dict(
                    session_id=session,
                    changed=self.git.head_sha(record) != self.base or self.git.has_tracked_changes(record),
                    checks=[dict(command=one.get("command"), same=one.get("same")) for one in answer.get("checks", [])])
            folder.write_text(receipt, json.dumps(body))
            return body
        finally:
            self.remove_disposable(record)

    def refresh(self, assignment):
        """Puts the result on its branch as it is now, without a session: the same change, or the files in which the two
        do not fit. Done again after a restart it starts from the same commits."""
        run = self.run_info
        folder = RunFolder(self.root.path / (self.prefix + "node-%d" % assignment["seq"]))
        receipt = folder.path / "node-result.json"
        if receipt.exists():
            return json.loads(receipt.read_text())
        self.worker.check_workspace(run)
        results.go_back_to(self.worker, run.record, self.root, self.job, run.since_sha)
        merge = self.git.merge_in_order(run.record.clone, self.base, [(1, run.since_sha)])
        files, head = [path for one in merge["conflicts"] for path in one["files"]], None
        if merge["conflicts"]:
            files = files or ["-"]
        else:
            self.git.put_back(run.record, merge["combined"])
            head, _ = results.freeze(self.worker, run, even_unchanged=True)
            self.require_clean(run, head)
        self.root.update_meta(candidate=head)
        self.worker.record("worker.base_merged", run.job_id, base_sha=self.base, was=run.since_sha, head_sha=head,
                           conflicts=files[:50], conflict_count=len(files))
        body = {k: assignment[k] for k in ("attempt", "round", "seq", "node", "assignment_id", "input_digest")}
        body.update(session_id=str(uuid.uuid4()), base_sha=self.base, head_sha=head, conflicts=files)
        folder.create()
        folder.write_text(receipt, json.dumps(body))
        return body

    def skip(self, assignment, folder, session, reason, run=None, cost=None):
        """The receipt of a last step that gave nothing. The service asks once more, then hands in what was verified
        and says that this was not done."""
        meta = self.root.read_meta()
        if run is not None:  # its session ran commands: the copy that is handed in must still be what was verified
            self.require_clean(run, meta["candidate"])
        cost = cost or {}
        amount = cost.get("cost_usd")
        body = {k: assignment[k] for k in ("attempt", "round", "seq", "node", "assignment_id", "input_digest")}
        body.update(session_id=session, base_sha=self.base, head_sha=meta["candidate"], skipped=str(reason),
                    cost_usd=amount if type(amount) in (int, float) and math.isfinite(amount) and amount >= 0 else 0,
                    duration_ms=cost.get("duration_ms") or 0)
        if self.looks_back():
            body["learn"] = True
        folder.write_text(folder.path / "node-result.json", json.dumps(body))
        return body

    def learn(self, assignment):
        """The receipt of the look back at the end of the run. Nothing here may end the run: whatever goes wrong,
        the receipt says why the step was left undone, and the ending that was decided before it stands."""
        seq, meta = assignment["seq"], self.root.read_meta()
        folder = RunFolder(self.root.path / (self.prefix + "node-%d" % seq))
        receipt = folder.path / "node-result.json"
        if receipt.exists():
            body = json.loads(receipt.read_text())
            if all(body[k] == assignment[k] for k in ("assignment_id", "node", "input_digest")):
                return body
        session, done = str(uuid.uuid4()), dict(skipped="The session was interrupted.")
        try:
            if folder.exists() and folder.read_meta().get("session_id"):  # a restart: what it gave is taken, once
                session = folder.read_meta()["session_id"]
                self.worker.recover_turn(self.job, folder, session, seq)
                self.renew()
                self.worker.upload_transcript(self.run_info.job_id, folder, session, self.round)
            else:
                done = self.look_back(assignment["history"], seq, session, folder, ending=assignment["ending"])
        except LeaseLost:
            raise
        except Exception as error:  # noqa: BLE001 - a look back never costs a run anything
            done = dict(skipped="It broke: %s" % type(error).__name__)
            self.worker.record("worker.error", self.run_info.job_id, step="learn",
                               reason="%s: %s" % (type(error).__name__, error))
        body = {k: assignment[k] for k in ("attempt", "round", "seq", "node", "assignment_id", "input_digest")}
        body.update(session_id=session, base_sha=self.base, head_sha=meta.get("candidate"), output={},
                    cost_usd=0, duration_ms=0, proposed=len(self.proposed(seq)))
        body.update(done)
        folder.create()
        folder.write_text(receipt, json.dumps(body))
        return body

    def look_back_after(self, note):
        """A run that failed has no step for it: it looks back once the failure is reported, where the kind of
        failure leaves a login and a copy to read (learn_after_failures). Best effort, and nothing is changed."""
        run = self.run_info
        renewer = None
        try:
            if (not self.looks_back() or getattr(note, "key", None) not in self.config["learn_after_failures"]
                    or self.worker._finishing.is_set() or os.path.exists(self.worker._pending_path(run.job_id))
                    or self.client.get_job(run.job_id).get("status") == "cancelled"):
                return
            assigned = self.assigned or {}
            run.renewer.halt()
            renewer = LeaseRenewer(self.client, run.job_id, self.config["lease_renew_seconds"], threading.Event(),
                                   heartbeat_repos=self.worker.repos.slugs(), on_tick=self.worker.flush, renews=False)
            renewer.start()
            session = str(uuid.uuid4())
            folder = RunFolder(self.root.path / (self.prefix + "after-failure"))
            done = self.look_back(assigned.get("history") or [], AFTER_SEQ, session, folder, ending="failed",
                                  failed=dict(step=assigned.get("node"), reason=str(note)))
            self.worker.record("worker.looked_back", run.job_id, session_id=session, proposed=len(folder_proposed(folder)),
                               cost_usd=done.get("cost_usd") or 0, skipped=done.get("skipped"))
            self.worker.flush()
        except Exception as error:  # noqa: BLE001 - the failure is reported: nothing more may come of this
            self.worker.record("worker.error", run.job_id, step="learn", reason="%s: %s" % (type(error).__name__, error))
        finally:
            if renewer is not None:
                renewer.halt()

    def look_back(self, history, seq, session, folder, **ending):
        """One read-only session that is given the record of the run and proposes learnings. Returns what its
        receipt says of it: what it cost, or why it was left undone."""
        run, meta = self.run_info, self.root.read_meta()
        if not self.config["learnings"]["collect"]:
            return dict(skipped="Learnings are switched off.")
        deadline = (meta["graph_start"] + self.config["graph_timeout_seconds"]
                    - (self.recovery.get("elapsed_seconds") or 0))
        timeout = min(deadline - time.time(), self.config["learn_turn_timeout_seconds"])
        if timeout <= 0 or meta["cost"] + (self.recovery.get("spent_usd") or 0) >= self.config["graph_cost_limit_usd"]:
            return dict(skipped="Execution budget exhausted.")
        self.worker.check_workspace(run)  # no git in a clone that holds something a session could have planted
        after = seq == AFTER_SEQ
        candidate = meta.get("candidate")
        record = self.git.create_detached_worktree(run.record.clone, "%s-learn-%d-%d" % (run.record.path, self.round, seq),
                                                   candidate or self.base)
        try:
            self.root.update_meta(disposable=record.to_dict())
            folder.create()
            folder.write_meta(dict(job_id=run.job_id, attempt=self.job["attempt"], round=self.round, seq=seq,
                                   session_id=session, node="learn", kind="research", worktree=record.path,
                                   outbox_path=str(self.worker.outbox.path), read_roots=meta.get("read_roots", [])))
            step = PreparedRun(dict(self.job, kind="research"), folder, record, session, False, run.base_branch,
                               candidate or run.since_sha, run.feedback)
            step.execution = dict(attempt=self.job["attempt"], seq=seq, session_id=session)
            step.renewer = None if after else run.renewer
            step.stop_turn = threading.Event() if after else run.stop_turn
            proposed = self.proposed(seq if not after else len(history) + 1)
            context = dict(task=self.job["prompt"], feedback=run.feedback, required_checks=self.job.get("required_checks", []),
                           base=self.base, candidate=candidate, already_proposed=proposed,
                           steps=record_of(history), **ending)
            tools = self.config["read_tools"]
            self.worker.write_round_files(step, self.config["graph_step_template"].format(
                order=self.config["graph_read_only_words"], step="learn", worktree=record.path,
                instructions=self.config["graph_instructions"]["learn"],
                evidence=json.dumps(context, ensure_ascii=False)), tools, meta.get("read_roots", []))
            request = TurnRequest(record.path, session, False, str(folder.path), self.round, str(folder.settings_path),
                                  self.config["learn_model"], timeout, tools=tools,
                                  json_schema=schema(self.config, "learn"),
                                  max_budget_usd=self.config["learn_cost_limit_usd"])
            if step.stop_turn.is_set():
                raise LeaseLost()
            turn, _, failure = self.worker.execute_turn(step, request, keep_answer=False)
            cost = self.worker._cost(turn)["cost_usd"]
            cost = cost if type(cost) in (int, float) and math.isfinite(cost) and cost >= 0 else 0
            duration = int(turn.duration_seconds * 1000)
            self.root.update_meta(cost=meta["cost"] + cost, duration=meta["duration"] + duration)
            if step.stop_turn.is_set():
                raise LeaseLost()
            if not after:
                self.renew()
            self.worker.upload_transcript(run.job_id, folder, session, self.round)
            done = dict(cost_usd=cost, duration_ms=duration)
            if failure:
                done["skipped"] = str(failure)
            elif not isinstance((turn.result or {}).get("structured_output"), dict):
                done["skipped"] = "No usable answer was given."
            return done
        finally:
            self.remove_disposable(record)

    def proposed(self, seq):
        """What this round's steps up to `seq` proposed to be remembered, each once, as far as their folders say."""
        found = {}
        for number in range(1, seq + 1):
            for text in folder_proposed(RunFolder(self.root.path / (self.prefix + "node-%d" % number))):
                found.setdefault(" ".join(text.lower().split()).rstrip("."), text)
        return list(found.values())

    def ci_files(self, record):
        """The files of the commit that tell a CI service what to run (config finalize_ci_files)."""
        named = self.config["finalize_ci_files"]
        return [path for path in self.git.tracked_files(record)
                if any(path.startswith(one) if one.endswith("/") else path == one for one in named)]

    def remove_disposable(self, record):
        """A step's own copy, with the package caches it had."""
        self.git.remove_worktree(record, self.worker.machine.worktrees_dir)
        caches.remove(record.path)
        self.root.update_meta(disposable=None)

    def finish(self, assignment):
        run = self.run_info
        node = assignment["node"]
        meta = self.root.read_meta()
        history = assignment["history"]
        if node in ("research_report", "check_report") and node == run.kind + "_report":
            output = next(h["output"] for h in reversed(history) if h["node"] == run.kind)
            return self.worker.deliver_research(run, self.report_turn(output, meta))
        worked = [h for h in history if h["node"] != "learn"]
        if len(worked) != len(history):
            self.renew()  # the report needs a live lease, and the look back took its time
        implementation = next((h.get("implementation") or h["output"] for h in reversed(history)
                               if h["node"] in ("implement", REFRESH)), None)
        turn = self.report_turn(implementation, meta)
        if node == "deliver" and run.kind == "code":
            if (not meta["candidate"] or meta["verified"] != meta["candidate"] or not implementation
                    or implementation.get("status") != "done" or worked[-1]["node"] not in ("verify", "finalize")):
                self.fail("The candidate lacks independent verification.")
            self.check_base(meta["verified"])
            self.require_clean(run, meta["verified"])  # nothing was added after it was verified
            self.asking(lambda: self.client.renew(run.job_id))
            return self.worker.hand_in(run, meta["verified"], turn, implementation)
        elif node not in ("parked", "partial", "no_change"):
            self.fail("Unknown terminal assignment.")
        note = None
        if node == "partial" and meta.get("candidate"):
            note = ("Candidate %s retained on the worker until cleanup or a new attempt. "
                    "It is no result, because the work is not finished." % meta["candidate"])
        body = dict(outcome=node, note=note, run=self.worker.run_facts(run.kind, turn),
                    **self.worker._cost(turn))
        self.worker._report(run.job_id, body, prepared=run)

    @staticmethod
    def report_turn(output, meta):
        return TurnResult(0, dict(structured_output=output, total_cost_usd=meta["cost"], duration_ms=meta["duration"]),
                          False, False, 0)


def folder_proposed(folder):
    try:
        return folder.read_meta().get("proposed", []) if folder.exists() else []
    except (OSError, ValueError):
        return []


def record_of(history):
    """The run as the look back is told it: each step's answer, what it left open or failed, and what it took."""
    steps = []
    for step in history:
        if step.get("node") == "learn":
            continue
        one = {name: step[name] for name in ("seq", "node", "next", "output", "missing_evidence", "cost_usd") if step.get(name)}
        if step.get("duration_ms"):
            one["seconds"] = step["duration_ms"] // 1000
        failed = sum(call.get("failed") is True for call in step.get("commands") or [])
        if failed:
            one["commands_that_failed"] = failed
        final = step.get("final") or {}
        checked = {name: final[name] for name in ("ci", "gaps", "problems", "not_done") if final.get(name)}
        if checked:
            one["last_checks"] = checked
        steps.append(one)
    return steps


def verified(history, output):
    order = next((h["output"] for h in reversed(history) if h["node"] in ORDER_NODES), {})
    required = [c["id"] for c in order.get("criteria", [])]
    results = output.get("criteria", [])
    return (bool(required) and len(required) == len(set(required)) == len(results)
            and set(required) == {r["id"] for r in results} and output.get("high_alert") is False
            and all(r["result"] == "met" and r["evidence"].strip() for r in results))
