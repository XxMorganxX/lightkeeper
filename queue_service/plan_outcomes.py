"""Consolidation checks are valid for a precise set of child outcomes and a tested base."""
import json

from . import execution_graph as graph
from .final_reports import evidence, identity
from .research import canonical_json, sha256_of
from .states import LANDED, RESTING, STANDING, on_github

SCHEMA = """
CREATE TABLE IF NOT EXISTS plan_assessments (
 parent TEXT, recorded_at REAL, digest TEXT PRIMARY KEY, body TEXT);
CREATE INDEX IF NOT EXISTS assessments_by_parent ON plan_assessments(parent);
CREATE TRIGGER IF NOT EXISTS assessments_no_update BEFORE UPDATE ON plan_assessments
 BEGIN SELECT RAISE(ABORT, 'immutable assessment'); END;
CREATE TRIGGER IF NOT EXISTS assessments_no_delete BEFORE DELETE ON plan_assessments
 BEGIN SELECT RAISE(ABORT, 'immutable assessment'); END;
"""


def approval_digest(job, steps):
    """Bind an approval to this precise proposal, challenge and original input set."""
    return sha256_of([*identity(job), job["source_keys"], steps[-2]["output"], steps[-1]["digest"]])


def validate_proposal(db, job, body, checker):
    steps = graph.history(db, job)
    graph.require(steps and steps[-1]["next"] == "research_report"
                  and steps[-2]["output"] == body, "unchallenged_plan")
    core = {k: v for k, v in body.items() if k not in ("shared_checks", "ticket_findings")}
    counts = checker.check(core, graph.refs(job), json.loads(job["context_refs"] or "[]")
                           + json.loads(job["prerequisite_refs"] or "[]"))
    shared = body.get("shared_checks")
    graph.require(isinstance(shared, list) and len(shared) <= 10 and all(graph.words(s) for s in shared))
    findings = {c["ref"]: c["verdict"] for c in body["ticket_findings"]}
    planned = {t for block in body["blocks"] for t in block["tickets"]}
    graph.require(all(findings.get(t) in ("confirmed", "partially_resolved") for t in planned))
    graph.require(set(findings) <= planned.union(item["ticket"] for item in body["left_out"]))
    graph.require(not planned or shared, "missing_shared_check")
    return counts


def validate_check(db, job, body, order, checker):
    steps = graph.history(db, job)
    graph.require(steps and steps[-1]["next"] == "check_report" and steps[-1]["output"] == body,
                  "wrong_check_evidence")
    counts = checker.check({k: v for k, v in body.items() if k != "shared_results"}, order["targets"])
    results = body.get("shared_results")
    graph.require(isinstance(results, list) and all(isinstance(r, dict) and graph.words(r.get("evidence"))
                  and type(r.get("criterion")) is int and r.get("result") in ("met", "unmet", "unverified")
                  for r in results))
    graph.require(sorted(r["criterion"] for r in results) == list(range(1, len(order["shared_checks"])+1)))
    for row in results:
        if row["result"] != "met":
            counts[row["result"]] += 1
    if counts["unmet"]:
        counts["verdict"] = "fail"
    elif counts["verdict"] == "pass" and counts["unverified"]:
        counts["verdict"] = "incomplete"
    return counts


def inputs(db, parent):
    rows = db.execute("SELECT * FROM jobs WHERE parent_job=? AND kind='code' ORDER BY block", (parent,))
    blocks = []
    for child in rows:
        receipt, report = evidence(db, child)
        result = report.get("task_result") if report else None
        blocks.append(dict(job=child["id"], attempt=child["attempt"], round=child["round"], block=child["block"],
                           head=child["head_sha"], status=child["status"], tickets=graph.refs(child), result=result, report=receipt and receipt["digest"]))
    plan = db.execute("SELECT * FROM research_reports WHERE job_id=? ORDER BY attempt DESC LIMIT 1", (parent,)).fetchone()
    # What a check says holds for these commits. Accepting one, or a round of it that came to nothing, changes none of
    # them, so neither a state between "waiting" and "merging" nor the round's number is part of the key.
    checked = [{key: "standing" if key == "status" and value in STANDING else value for key, value in block.items() if key != "round"}
               for block in blocks]
    return blocks, plan, sha256_of([plan["sha256"], checked])


def check_targets(runs):
    """The commits of a plan that a check can look at: made, and not merged. `local` is one that only its machine has."""
    return [dict(block=run["block"], job=run["id"], branch=run["branch"], head_repo=run["head_repo"], head_sha=run["head_sha"],
                 pr_url=run["pr_url"], machine=run["machine"], local=not on_github(run), base_sha=run["base_sha"])
            for run in runs if run["status"] in RESTING and run["head_sha"] and run["branch"]]


def keep_on_one_machine(db, job):
    """The first run of a plan that a machine takes brings the others to it: before anything is accepted their results are
    only there, and only there can the whole plan be checked."""
    if job["parent_job"] and job["kind"] == "code":
        db.execute("UPDATE jobs SET pin_machine=? WHERE parent_job=? AND kind='code' AND machine IS NULL AND pin_machine IS NULL",
                   (job["machine"], job["parent_job"]))


def pin_of_new_attempt(db, job, online_since):
    """A run of a plan stays with its plan's machine, unless that machine is gone."""
    if not job["parent_job"] or job["kind"] != "code" or job["pin_machine"] is None:
        return job["pin_machine"]
    here = db.execute("SELECT 1 FROM workers WHERE machine=? AND last_seen>=?", (job["pin_machine"], online_since)).fetchone()
    return job["pin_machine"] if here else db.execute("SELECT pin_machine FROM jobs WHERE id=?", (job["parent_job"],)).fetchone()[0]


def current(db, parent):
    row = db.execute("SELECT body,digest FROM plan_assessments WHERE parent=? ORDER BY rowid DESC LIMIT 1",
                     (parent,)).fetchone()
    if row:
        body = json.loads(row["body"])
        if body["inputs"] == inputs(db, parent)[2]:
            return dict(body, digest=row["digest"])
    return None


def snapshot(db, parent, now, state, check=None, verdict=None):
    blocks, plan, key = inputs(db, parent)
    valid = bool(check and check["input_key"] == key)
    if check and not valid:
        return
    eligible = []
    base = None
    findings = None
    if valid:
        history = graph.history(db, check)
        if history:
            base, findings = history[-1]["base_sha"], history[-1]["output"]
        # The independent challenge must have explicitly cleared the proposed blocks.
        parent_job = db.execute("SELECT * FROM jobs WHERE id=?", (parent,)).fetchone()
        challenge = graph.history(db, parent_job)[-1]["output"]
        all_present = all(b["status"] == "merged" or (b["status"] in STANDING and b["result"] == "verified")
                          for b in blocks)
        independent = set(challenge.get("independent_blocks", []))
        if verdict == "pass":
            eligible = [b["job"] for b in blocks if b["status"] in STANDING and b["result"] == "verified"
                        and (all_present or b["block"] in independent)]
    original_refs = {finding["ref"] for finding in json.loads(plan["body"])["ticket_findings"]}
    tickets = {item["ticket"]: {"status": "left_out", "why": item["why"]}
               for item in json.loads(plan["body"])["left_out"] if item["ticket"] in original_refs}
    for b in blocks:
        for ref in b["tickets"]:
            tickets[ref] = dict(job=b["job"], result=b["result"], status=b["status"],
                                eligible_for_review=b["job"] in eligible)
    complete = all(b["status"] in LANDED or b["job"] in eligible for b in blocks)
    if state == "pass" and not complete:
        state = "partial"
    body = dict(parent=parent, inputs=key, plan_digest=plan["sha256"], blocks=blocks, tickets=tickets,
                state=state, eligible_jobs=eligible, base_sha=base, findings=findings,
                check_id=check["id"] if check else None)
    digest = sha256_of(body)
    db.execute("INSERT OR IGNORE INTO plan_assessments VALUES(?,?,?,?)",
               (parent, now, digest, canonical_json(body)))
