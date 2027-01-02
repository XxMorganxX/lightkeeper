"""Versions 1, 2 and 3. Pure routing over the immutable, ordered journal of node receipts."""
import hashlib
import json

from . import finalize, modules, validation
from .errors import ServiceError
from .final_reports import KEY, identity, require_round
from .research import canonical_json, sha256_of

SCHEMA = """
CREATE TABLE IF NOT EXISTS graph_steps (
 job_id TEXT, attempt INTEGER, round INTEGER, seq INTEGER, session_id TEXT UNIQUE,
 recorded_at REAL, request_digest TEXT, body TEXT, PRIMARY KEY(job_id,attempt,round,seq));
CREATE TRIGGER IF NOT EXISTS steps_no_update BEFORE UPDATE ON graph_steps
 BEGIN SELECT RAISE(ABORT, 'immutable execution'); END;
CREATE TRIGGER IF NOT EXISTS steps_no_delete BEFORE DELETE ON graph_steps
 BEGIN SELECT RAISE(ABORT, 'immutable execution'); END;
CREATE TABLE IF NOT EXISTS graph_streams (
 job_id TEXT, attempt INTEGER, round INTEGER, seq INTEGER, session_id TEXT,
 sealed INTEGER, data BLOB, PRIMARY KEY(job_id,attempt,round,seq));
"""
VERSIONS = (1, 2, 3)
LATEST = 3  # what a new job gets
ACTIONABLE = ("confirmed", "partially_resolved")
SETTLED = ("resolved", "duplicate", "superseded")
VERDICTS = ACTIONABLE + SETTLED + ("uncertain", "changed_requirements")
TERMINALS = {"deliver": "ready", "parked": "parked", "partial": "partial", "no_change": "no_change",
             "research_report": "research", "check_report": "check"}


# How much of one open point a sealed report keeps beside its steps. The whole of it stays in its step.
GAP_CHARS = 2000

# The last step before handing in may need a second session, in a copy of the base commit. Its transcript is kept
# beside the step's own, this far up in the numbering.
BASE_SEQ = 10000

# A look back at the end of a coding run (SPEC, Checks before and during a run). The run's ending is decided before
# it and stands, whatever the step gives: nothing of its answer is read here. A run that failed has no place for it in
# the graph, so its session's transcript is kept under a number of its own.
LEARN = "learn"
# The first step of a round that puts a finished result on its branch as it is now (refresh.py). No session runs: the
# machine merges, and says whether the two fit. So it is no place an agent can stand, and WAYS does not name it. The
# step carries the order and the account of the round before, which the checks after it are held to.
REFRESH = "refresh"
ENDINGS = ("deliver", "parked", "partial", "no_change")
AFTER_SEQ = 2 * BASE_SEQ

# The graph as it is told to whoever draws it (GET /v1/sessions): the steps of a new run of each kind, in order, and
# where each may lead. `route` decides; a test reads it and fails when the two differ.
WAYS = {
    "code": {"understand": ["cross_check", "parked", "learn"],
             "cross_check": ["implement", "understand", "no_change", "parked", "learn"],
             "implement": ["verify", "implement", "partial", "learn"],
             "verify": ["finalize", "deliver", "implement", "verify", "partial", "learn"],
             "finalize": ["deliver", "implement", "finalize", "partial", "learn"],
             "learn": ["deliver", "parked", "partial", "no_change"]},
    "research": {"research": ["plan_challenge", "research", "parked"],
                 "plan_challenge": ["research_report", "research", "parked"]},
    "check": {"check": ["check_report"]},
}


def told():
    """WAYS as a list, because the order of an object's names is no promise."""
    return [{"kind": kind, "steps": [{"node": node, "next": ways} for node, ways in steps.items()]}
            for kind, steps in WAYS.items()]


def worked(steps):
    """The steps that did the run's work: what a run came to is read from these alone."""
    return [step for step in steps if step["node"] != LEARN]


def require(condition, code="invalid_node_result"):
    if not condition:
        raise ServiceError(409, code)


def refs(job):
    if job["task_ref"]:
        return [job["task_ref"]]
    return json.loads(job["ticket_refs"] or "[]")


def related_of(db, job):
    """The other open tasks that the last step before handing in found this work to resolve, as it saw them."""
    if (job["graph_version"] or 0) < 3:
        return []
    for row in db.execute("SELECT body FROM graph_steps WHERE job_id=? AND attempt=? ORDER BY round DESC, seq DESC",
                          (job["id"], job["attempt"])):
        step = json.loads(row[0])
        if step["node"] == "finalize":
            return step["final"]["related"]
    return []


def changed(db, job, tickets=None):
    """{ref: its revision now} for each task that is not, or no longer, what this job was given. Only the task
    itself is asked, never how long ago its source called: a source that is silent has not told of a change. A
    scout's task, a module's own thing and a ref typed by hand have no source that could change them."""
    keys = dict({task["ref"]: task["revision"] for task in related_of(db, job)}, **json.loads(job["source_keys"] or "{}"))
    found = {}
    for ref in (refs(job) if tickets is None else tickets):
        tasks = modules.tasks_of(db, ref)
        now = tasks and tasks.revision(db, ref)
        if now and (now["revision"] != keys.get(ref) or (job["kind"] == "code" and not now["open"])):
            found[ref] = now["revision"]
    return found


def refreshes(job):
    said = json.loads(job["refresh"]) if job["refresh"] else None
    return bool(said and said["round"] == job["round"])


def history(db, job):
    return [json.loads(row[0]) for row in db.execute(
        "SELECT body FROM graph_steps WHERE " + KEY + " ORDER BY seq", identity(job))]


def first_node(job):
    if refreshes(job):
        return REFRESH
    return {"research": "research", "check": "check"}.get(
        job["kind"], "relevance" if job["graph_version"] == 1 else "understand")


def position(db, job):
    """The step a checked run is at: its node, its number, and when the step before it ended (None for the first).
    What `assignment` says, from the last step alone."""
    count, = db.execute("SELECT COUNT(*) FROM graph_steps WHERE " + KEY, identity(job)).fetchone()
    if not count:
        return first_node(job), 1, None
    last = json.loads(db.execute("SELECT body FROM graph_steps WHERE " + KEY + " ORDER BY seq DESC LIMIT 1",
                                 identity(job)).fetchone()[0])
    return last["next"], count + 1, last["at"]


def open_tasks(db, job, config):
    """The other open tasks of the job's repository, a bounded number, as the last session is shown them."""
    mine = set(refs(job))
    found = []
    for tasks in modules.with_tasks():
        if tasks.open_in:
            found += [task for task in tasks.open_in(db, job["repo"], config["open_tasks_max"] + len(mine))
                      if task["ref"] not in mine]
    return [dict(task, outcome=finalize.cut(task["outcome"], config["gap_chars"]))
            for task in found[:config["open_tasks_max"]]]


def assignment(db, job, steps=None, config=None):
    """With `config` the last step is also told what is left open and which other tasks are."""
    require(job["graph_version"] in VERSIONS, "no_graph")
    steps = history(db, job) if steps is None else steps
    node = steps[-1]["next"] if steps else first_node(job)
    digest = sha256_of([job["prompt"], job["feedback"], job["source_keys"], steps])
    said = dict(node=node, attempt=job["attempt"], round=job["round"], seq=len(steps)+1,
                assignment_id=sha256_of([*identity(job), job["session_id"], node, digest]),
                input_digest=digest, history=steps)
    if node == LEARN:
        said.update(ending=steps[-1]["ending"])
    if node == "finalize" and config:
        said.update(gaps=finalize.gaps_of(steps, config["gap_chars"]), open_tasks=open_tasks(db, job, config))
    return said


def words(value):
    return isinstance(value, str) and bool(value.strip())


def criteria_for(order, job):
    items = order.get("criteria")
    require(isinstance(items, list) and 0 < len(items) <= 100)
    require(all(isinstance(c, dict) and all(words(c.get(k)) for k in ("id", "ref", "expected", "method"))
                for c in items))
    require(len({c["id"] for c in items}) == len(items), "duplicate_criterion")
    require({c["ref"] for c in items} == set(refs(job) or [job["id"]]), "missing_ticket_coverage")
    required = json.loads(job["required_checks"] or "[]")
    require(set(required) <= {c["expected"] for c in items}, "omitted_requirement")
    return items


def work_order(steps):
    """The latest order: the define step's in version 1, the understanding's in version 2."""
    return next((s["output"] for s in reversed(steps) if s["node"] in ("define", REFRESH) or (
        s["node"] == "understand" and s["output"]["verdict"] in ACTIONABLE)), None)


def require_order(out, job):
    require(all(words(out.get(k)) for k in ("scope", "problem", "approach")))
    require(isinstance(out.get("risks"), list))
    criteria_for(out, job)


def route(job, steps, node, out, head, final=None):
    if node == "learn":
        return steps[-1]["ending"]
    names = [s["node"] for s in steps]
    if node in ("understand", "cross_check"):
        verdict = out.get("verdict")
        require(words(out.get("evidence")) and verdict in VERDICTS)
        if node == "understand":
            require(type(out.get("ready")) is bool)
            if verdict in ACTIONABLE:
                if not out["ready"]:
                    return "parked"
                require_order(out, job)
            return "cross_check"
        require(type(out.get("order_holds")) is bool)
        understood = steps[-1]["output"]["verdict"]
        if verdict == "changed_requirements":
            return "parked"
        if verdict in SETTLED and understood == verdict:
            return "no_change"
        if verdict in ACTIONABLE and understood in ACTIONABLE and out["order_holds"]:
            return "implement"
        return "parked" if names.count("understand") > 1 else "understand"
    if node in ("relevance", "challenge", "reinvestigate"):
        verdict = out.get("verdict")
        require(words(out.get("evidence")) and verdict in VERDICTS)
        if node != "challenge":
            return "challenge"
        previous = steps[-1]["output"]["verdict"]
        actionable = {"confirmed", "partially_resolved"}
        disputed = verdict in actionable and previous not in actionable
        if verdict == "uncertain" or disputed:
            return "parked" if "reinvestigate" in names else "reinvestigate"
        if verdict == "changed_requirements":
            return "parked"
        if verdict in ("resolved", "duplicate", "superseded"):
            return "no_change" if steps[-1]["output"]["verdict"] == verdict else (
                "parked" if "reinvestigate" in names else "reinvestigate")
        return "define"
    if node == "define":
        require(words(out.get("evidence")) and type(out.get("ready")) is bool)
        if not out["ready"]:
            return "parked"
        require_order(out, job)
        return "implement"
    if node == "implement":
        actions = out.get("actions", [])
        require(isinstance(actions, list) and all(
            isinstance(a, dict) and words(a.get("id")) and words(a.get("instruction"))
            and a.get("effect") in ("blocks_merge", "blocks_closure", "follow_up") for a in actions))
        require(out.get("status") in ("done", "blocked", "partial"))
        if out["status"] == "blocked" or out.get("blockers"):
            return "partial"
        if (out["status"] != "done" or not out.get("tests") or not words(out.get("explanation"))
                or (job["graph_version"] >= 2 and out.get("remaining_work"))):
            # Unfinished, with a commit to go on from and nothing said to stand in the way: coded once or twice more.
            if job["graph_version"] >= 2 and validation.is_head_sha(head) and names.count("implement") < 2:
                return "implement"
            return "partial"
        require(validation.is_head_sha(head) and isinstance(out.get("tests"), list) and all(words(t) for t in out["tests"]))
        return "verify"
    if node == "verify":
        require(head == steps[-1]["head_sha"], "stale_head_sha")
        required = work_order(steps)["criteria"]
        results = out.get("criteria")
        require(isinstance(results, list) and len(results) == len(required))
        require(all(isinstance(c, dict) and words(c.get("id")) and words(c.get("evidence"))
                    and c.get("result") in ("met", "unmet", "unverified") for c in results))
        require({c["id"] for c in results} == {c["id"] for c in required}, "missing_criteria")
        require(type(out.get("high_alert")) is bool and words(out.get("summary")))
        unverified = any(c["result"] == "unverified" for c in results)
        if unverified and job["graph_version"] == 1:
            return "partial"
        if out["high_alert"] or any(c["result"] == "unmet" for c in results):
            return "implement" if names.count("implement") < 3 else "partial"
        if unverified:
            return retry_verification(job, steps)
        return "finalize" if job["graph_version"] >= 3 else "deliver"
    if node == "finalize":
        require(head == steps[-1]["head_sha"], "stale_head_sha")
        require(final is not None)
        if any(one["result"] == "failed" for one in final["ci"]):
            return "implement" if names.count("implement") < 3 else "partial"
        # An account with holes, or a session that gave none, is asked for once more, never a third time.
        if (final["problems"] or final.get("not_done")) and steps[-1]["node"] == "verify":
            return "finalize"
        # What has to come before a merge and is not done means that the work is not finished.
        if final.get("unready"):
            return "implement" if names.count("implement") < 3 else "partial"
        return "deliver"
    if node == "research":
        findings = out.get("ticket_findings")
        require(isinstance(findings, list) and len(findings) == len(refs(job)))
        require(all(isinstance(c, dict) and words(c.get("ref")) and words(c.get("evidence"))
                    and words(c.get("verdict")) for c in findings))
        require({c["ref"] for c in findings} == set(refs(job)))
        pending = {c["ref"] for c in findings if c["verdict"] == "uncertain"}
        if pending:
            if "research" not in names:
                return "research"
            # An unsupported ticket can remain open while unrelated, proven work continues.
            left_out = {item.get("ticket") for item in out.get("left_out", []) if isinstance(item, dict)}
            if not pending <= left_out or not out.get("blocks"):
                return "parked"
        return "plan_challenge"
    if node == "plan_challenge":
        require(words(out.get("evidence")) and out.get("verdict") in ("sound", "revise", "park"))
        cleared = out.get("independent_blocks", [])
        require(isinstance(cleared, list) and all(type(i) is int and
                1 <= i <= len(steps[-1]["output"].get("blocks", [])) for i in cleared))
        require(not cleared or words(out.get("independence")))
        if out["verdict"] == "sound":
            return "research_report"
        return "research" if out["verdict"] == "revise" and "plan_challenge" not in names else "parked"
    if node == "check":
        return "check_report"
    raise ServiceError(409, "graph_finished")


def retry_verification(job, steps):
    """One verifier that starts fresh, for a commit whose check proved nothing either way."""
    return "verify" if job["graph_version"] >= 2 and steps[-1]["node"] in ("implement", REFRESH) else "partial"


def advance(db, job, b, now, config):
    require_round(job, b)
    steps = history(db, job)
    seq = b.get("seq")
    require(type(seq) is int and 1 <= seq <= len(steps)+1, "wrong_sequence")
    request_digest = sha256_of(b)
    if seq <= len(steps):
        old = db.execute("SELECT request_digest FROM graph_steps WHERE " + KEY + " AND seq=?",
                         (*identity(job), seq)).fetchone()
        require(old[0] == request_digest, "conflicting_replay")
        return assignment(db, job, steps[:seq], config), False
    a = assignment(db, job, steps, config)
    require(all(b.get(k) == a[k] for k in ("node", "input_digest", "assignment_id")), "stale_assignment")
    sid = b.get("session_id")
    require(validation.is_session_id(sid) and not db.execute(
        "SELECT 1 FROM graph_steps WHERE session_id=?", (sid,)).fetchone(), "session_mismatch")
    if a["node"] == REFRESH:
        return _refreshed(db, job, steps, b, request_digest, now, config), True
    if a["node"] == LEARN:
        return _learned(db, job, steps, b, request_digest, now, config), True
    # The last step before handing in may be given up: the work is verified by then, and must not be lost to it.
    skipped = a["node"] == "finalize" and b.get("skipped")
    require(not skipped or words(skipped))
    answer = db.execute("SELECT * FROM final_answers WHERE " + KEY + " AND seq=?", (*identity(job), seq)).fetchone()
    if skipped:
        out, answer = {}, {"sha256": None}
    else:
        require(answer and answer["session_id"] == sid, "missing_answer")
        out = json.loads(answer["body"]).get("structured_output")
        require(isinstance(out, dict))
    if a["node"] == "check":
        require(isinstance(b.get("output"), dict))
        out = dict(out, merge_conflicts=b["output"].get("merge_conflicts", []))
    base, head = b.get("base_sha"), b.get("head_sha")
    require(validation.is_head_sha(base) and (not steps or base == steps[0]["base_sha"]), "changed_base")
    cost, duration = b.get("cost_usd") or 0, b.get("duration_ms") or 0
    require(validation.is_non_negative_number(cost) and validation.is_non_negative_int(duration))
    # A task that changes meanwhile does not stop the work: a source may not. It shows when the result is reviewed.
    commands = b.get("commands", [])
    require(isinstance(commands, list) and len(commands) <= 256)
    transcript = None
    if commands:
        stream = db.execute("SELECT data FROM graph_streams WHERE " + KEY + " AND seq=? AND session_id=? AND sealed=1",
                            (*identity(job), seq, sid)).fetchone()
        require(stream, "missing_transcript")
        transcript = bytes(stream["data"])
        digest = hashlib.sha256(transcript).hexdigest()
        require(all(isinstance(c, dict) and c.get("transcript_sha256") == digest
                    and words(c.get("tool_use_id")) and c.get("failed") in (True, False, None) for c in commands))
    final = None
    if a["node"] == "finalize":
        final = finalize.not_done(steps, finalize.cut(skipped, config["gap_chars"]), config) if skipped else \
            _account(db, job, a, b, out, finalize.commands_of(transcript or b"", sid), config,
                     _failing_on_base(db, job, seq, sid, b))
    next_node = route(job, steps, a["node"], out, head, final)
    missing = []
    if a["node"] == "verify" and next_node in ("deliver", "finalize") and not any(c.get("failed") is False for c in commands):
        next_node = retry_verification(job, steps)
        missing.append("Independent verification needs a successful command recorded on the candidate.")
    if a["node"] == "verify":
        missing.extend(c["id"] + ": " + c["evidence"] for c in out["criteria"] if c["result"] == "unverified")
    if a["node"] == "implement" and next_node == "implement":
        missing.append("Complete the remaining scope, run the checks and report the results on this candidate.")
    # The limit keeps a further session from starting, counted over every attempt at this job. An answer that ends
    # the run has been paid for.
    from .recovery import prior_budget
    spent, elapsed = prior_budget(job)
    spent += sum(s["cost_usd"] for s in steps) + cost
    elapsed += now - (steps[0]["started_at"] if steps else job["graph_started"])
    if final:
        missing.extend([final["not_done"]] if final.get("not_done") else final["problems"])
    if next_node not in TERMINALS and (spent >= config["max_cost_usd"] or elapsed >= config["max_seconds"]):
        if next_node == "finalize" or (a["node"] == "finalize" and next_node != "implement"):
            next_node = "deliver"  # the verified result is kept; what was not done is said with it
        else:
            next_node = "partial" if a["node"] in ("implement", "verify", "finalize") else "parked"
        missing.append("The execution budget is exhausted.")
    # A machine that looks back says so with each step. No step starts once the run has used what it may.
    ending = None
    if (next_node in ENDINGS and b.get("learn") is True and job["graph_version"] >= 3 and (job["kind"] or "code") == "code"
            and spent < config["max_cost_usd"] and elapsed < config["max_seconds"]):
        ending, next_node = next_node, LEARN
    item = dict(seq=seq, commands=commands, missing_evidence=missing, node=a["node"], output=out, next=next_node, session_id=sid, base_sha=base,
                head_sha=head, cost_usd=cost, duration_ms=duration, at=now, started_at=job["graph_started"],
                digest=answer["sha256"])
    if final:
        item["final"] = final
    if ending:
        item["ending"] = ending
    return _record(db, job, steps, item, request_digest, now, config), True


def _record(db, job, steps, item, request_digest, now, config):
    db.execute("INSERT INTO graph_steps VALUES(?,?,?,?,?,?,?,?)",
               (*identity(job), item["seq"], item["session_id"], now, request_digest, canonical_json(item)))
    return assignment(db, job, steps+[item], config)


def _refreshed(db, job, steps, b, request_digest, now, config):
    """The change on the branch as it is now, or that the two do not fit: then a session puts that right."""
    base, head, files = b.get("base_sha"), b.get("head_sha"), b.get("conflicts")
    require(validation.is_head_sha(base) and isinstance(files, list) and all(words(path) for path in files))
    require(bool(files) != validation.is_head_sha(head))
    earlier = [json.loads(row[0]) for row in db.execute(
        "SELECT body FROM graph_steps WHERE job_id=? AND attempt=? AND round<? ORDER BY round, seq",
        (job["id"], job["attempt"], job["round"]))]
    order = work_order(earlier)
    implementation = next((s.get("implementation") or s["output"] for s in reversed(earlier)
                           if s["node"] in ("implement", REFRESH)), None)
    require(order and implementation, "no_graph")
    item = dict(seq=1, commands=[], missing_evidence=[], node=REFRESH, output=order, implementation=implementation,
                conflicts=[finalize.cut(path, 300) for path in files[:50]], next="implement" if files else "verify",
                session_id=b["session_id"], base_sha=base, head_sha=head or None, cost_usd=0, duration_ms=0, at=now,
                started_at=job["graph_started"], digest=None)
    return _record(db, job, steps, item, request_digest, now, config)


def _learned(db, job, steps, b, request_digest, now, config):
    """The receipt of the look back. Nothing in it can fail the run or change its ending: the commit and the ending
    are the step before's, and no answer is read. It keeps what it cost, how many learnings the whole run proposed,
    and why it was left undone."""
    before = steps[-1]
    cost, duration, proposed = b.get("cost_usd"), b.get("duration_ms"), b.get("proposed")
    item = dict(seq=len(steps)+1, commands=[], missing_evidence=[], node=LEARN, output={}, next=before["ending"],
                session_id=b["session_id"], base_sha=before["base_sha"], head_sha=before["head_sha"],
                cost_usd=cost if validation.is_non_negative_number(cost) else 0,
                duration_ms=duration if validation.is_non_negative_int(duration) else 0,
                proposed=proposed if validation.is_non_negative_int(proposed) else 0,
                at=now, started_at=job["graph_started"], digest=None)
    if words(b.get("skipped")):
        item["skipped"] = finalize.cut(b["skipped"], config["gap_chars"])
    return _record(db, job, steps, item, request_digest, now, config)


def _failing_on_base(db, job, seq, sid, b):
    """The commands that the second session of the last step is shown to have run on the base commit and seen fail,
    and of which it says that nothing fails on the candidate that passes there. Its word alone proves nothing: the
    sealed transcript must hold the call."""
    base = b.get("baseline")
    if base is None:
        return set()
    require(isinstance(base, dict) and validation.is_session_id(base.get("session_id"))
            and base["session_id"] != sid and isinstance(base.get("checks"), list))
    stream = db.execute("SELECT data FROM graph_streams WHERE " + KEY + " AND seq=? AND session_id=? AND sealed=1",
                        (*identity(job), seq + BASE_SEQ, base["session_id"])).fetchone()
    if not stream or base.get("changed"):
        return set()
    ran = finalize.commands_of(stream["data"], base["session_id"])
    return {one["command"].strip() for one in base["checks"] if isinstance(one, dict) and one.get("same") is True
            and words(one.get("command")) and ran.get(one["command"].strip()) is False}


def _account(db, job, a, b, out, ran, config, before=()):
    """The last session's answer, held against the steps, its transcript and what is already listed."""
    ci_files = b.get("ci_files", [])
    require(isinstance(ci_files, list) and all(words(path) for path in ci_files))
    listed = [task["title"] for tasks in modules.with_tasks() for task in tasks.known(db)
              if task["repo"].lower() == job["repo"].lower()]
    jobs = db.execute("SELECT title FROM jobs WHERE repo = ? COLLATE NOCASE AND status NOT IN"
                      " ('failed', 'rejected', 'cancelled')", (job["repo"],)).fetchall()
    listed += [row[0] for row in jobs]
    listed += [json.loads(row[0])["title"] for row in db.execute(
        "SELECT body FROM scout_tasks WHERE state = 'waiting' AND repo = ? COLLATE NOCASE", (job["repo"],))]
    # Only a task whose text is still the one the session was given can be called resolved by it.
    shown = b.get("shown") if isinstance(b.get("shown"), dict) else {}
    seen = [task for task in a["open_tasks"] if shown.get(task["ref"]) == task["revision"]]
    return finalize.assess(a["history"], out, ci_files, bool(b.get("changed")), ran, listed, seen, config, before)


def proposals(steps):
    """The follow-up tasks of the run that just ended: the last account's."""
    return next((s["final"]["follow_ups"] for s in reversed(steps or []) if s["node"] == "finalize"), [])


def awaits_hand_in(db, job):
    """Whether only the steps after the check, and handing in what the run came to, are left. The work is verified
    then, or the run's ending is decided and it is looking back: neither may be lost with a lease."""
    steps = history(db, job)
    return bool(steps) and (steps[-1]["next"] in ("finalize", "deliver", LEARN) or steps[-1]["node"] == LEARN)


def learned_count(steps):
    """How many learnings the run proposed, as its look back counted them; None when it had none."""
    return next((step["proposed"] for step in reversed(steps or []) if step["node"] == LEARN), None)


def settlement(db, job, body):
    steps = history(db, job)
    outcome = body["outcome"]
    done = worked(steps)
    if outcome != "failed":
        # A machine may hand in an ending without a receipt of the look back: the ending was decided before it.
        require(steps and TERMINALS.get(steps[-1].get("ending") if steps[-1]["next"] == LEARN else steps[-1]["next"])
                == outcome, "unfinished_graph")
        if outcome == "ready":
            require(done[-1]["head_sha"] == body.get("head_sha"), "stale_head_sha")
    order = work_order(steps)
    result = {"ready": "verified", "failed": "unknown", "research": "assessed", "check": "assessed"}.get(outcome, outcome)
    implementation = next((s.get("implementation") or s["output"] for s in reversed(steps) if s["node"] in ("implement", REFRESH)), {})
    missing = [] if outcome != "parked" else [done[-1]["output"].get("evidence", "Required evidence unavailable")]
    if done:
        missing.extend(done[-1].get("missing_evidence", []))
    if outcome == "check":
        stored = db.execute("SELECT verdict FROM check_reports WHERE job_id=? AND attempt=?", identity(job)[:2]).fetchone()
        result = stored["verdict"] if stored else "unknown"
    if outcome == "research":
        result = steps[-2]["output"]["verdict"]
    return dict(steps=steps, gaps=finalize.gaps_of(steps, GAP_CHARS), task_result=result, work_order_digest=sha256_of(order) if order else None,
                missing_evidence=missing, actions=implementation.get("actions", []),
                delivery="local" if outcome == "ready" else ("preserved" if implementation else "none"),
                base_sha=steps[0]["base_sha"] if steps else None, source_keys=json.loads(job["source_keys"] or "{}"))


def store_after(db, job, machine, attempt, rnd, sid, data, limit):
    """The transcript of the look back at a run that failed, from the machine that ran it, kept once and whole. The
    job may have gone on by then, so it is held to the failed round and not to the job as it is now."""
    require(validation.is_session_id(sid) and db.execute(
        "SELECT 1 FROM claims WHERE job_id=? AND attempt=? AND round=? AND machine=?",
        (job["id"], attempt, rnd, machine)).fetchone(), "stale_assignment")
    report = db.execute("SELECT body FROM final_reports WHERE " + KEY, (job["id"], attempt, rnd)).fetchone()
    require(report and json.loads(report[0])["outcome"] == "failed", "stale_assignment")
    key = (job["id"], attempt, rnd, AFTER_SEQ)
    old = db.execute("SELECT data FROM graph_streams WHERE " + KEY + " AND seq=?", key).fetchone()
    if old:
        require(bytes(old[0]) == data, "transcript_conflict")
    elif len(data) > limit:
        raise ServiceError(413, "live_full", {"limit": limit})
    else:
        db.execute("INSERT INTO graph_streams VALUES(?,?,?,?,?,1,?)", (*key, sid, data))
    return {"stored": dict(attempt=attempt, round=rnd, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())}


def store_stream(db, job, seq, attempt, rnd, sid, data, offset, limit):
    require(attempt == job["attempt"] and rnd == job["round"] and validation.is_session_id(sid))
    key = (*identity(job), seq)
    where = KEY + " AND seq=?"
    old = db.execute("SELECT * FROM graph_streams WHERE " + where, key).fetchone()
    if old:
        require(old["session_id"] == sid, "session_mismatch")
    if not old or not old["sealed"]:
        expected = assignment(db, job)
        require(seq == expected["seq"] or (expected["node"] == "finalize" and seq == expected["seq"] + BASE_SEQ),
                "stale_assignment")
    prior = old["data"] if old else b""
    if offset is not None:
        if offset != len(prior) or (old and old["sealed"]):
            return {"size": len(prior)}
        data = prior + data
    elif old and old["sealed"]:
        require(prior == data, "transcript_conflict")
    if len(data) > limit:
        raise ServiceError(413, "live_full", {"limit": limit})
    db.execute("INSERT OR REPLACE INTO graph_streams VALUES(?,?,?,?,?,?,?)",
               (*key, sid, int(offset is None), data))
    if offset is not None:
        return {"size": len(data)}
    return {"stored": dict(attempt=attempt, round=rnd, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())}
