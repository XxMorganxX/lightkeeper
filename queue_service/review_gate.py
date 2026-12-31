"""Rebuild a human review packet from sealed evidence, never from a worker recommendation."""
import json

from . import execution_graph as graph, finalize, modules
from .errors import ServiceError, missing_field
from .final_reports import KEY, evidence, identity
from .research import canonical_json, sha256_of
from .states import LANDED, STANDING

SCHEMA = """
CREATE TABLE IF NOT EXISTS graph_decisions (
 n INTEGER PRIMARY KEY, job_id TEXT, attempt INTEGER, round INTEGER, recorded_at REAL,
 actor TEXT, kind TEXT, digest TEXT, body TEXT);
CREATE INDEX IF NOT EXISTS decisions_job ON graph_decisions(job_id, attempt, round);
CREATE TRIGGER IF NOT EXISTS decisions_no_update BEFORE UPDATE ON graph_decisions
 BEGIN SELECT RAISE(ABORT, 'immutable decision'); END;
CREATE TRIGGER IF NOT EXISTS decisions_no_delete BEFORE DELETE ON graph_decisions
 BEGIN SELECT RAISE(ABORT, 'immutable decision'); END;
"""


# What the owner may answer by saying which version of the tasks they have seen. No other blocker can be answered:
# without this one, a source that keeps rewriting its text could keep finished work from ever being merged.
TASK_CHANGED = "The task changed, or was taken back, since this work was approved."
SIBLINGS_CHANGED = "Another task covered by the combined check changed, or was taken back."
ANSWERED_BY_READING = (TASK_CHANGED, SIBLINGS_CHANGED)


def record(db, job, now, actor, kind, digest, body):
    db.execute("INSERT INTO graph_decisions VALUES(NULL,?,?,?,?,?,?,?,?)",
               (*identity(job), now, actor, kind, digest, canonical_json(body)))


def latest(db, job, *kinds):
    return db.execute("SELECT * FROM graph_decisions WHERE " + KEY + " AND kind IN (%s) ORDER BY n DESC LIMIT 1"
                      % ", ".join("?" for _ in kinds), (*identity(job), *kinds)).fetchone()


def actions(db, job):
    items = {}
    for r in db.execute("SELECT body FROM graph_steps WHERE job_id=? AND attempt=? ORDER BY round, seq",
                        (job["id"], job["attempt"])):
        step = json.loads(r[0])
        if step["node"] != "implement":
            continue
        for action in step["output"].get("actions", []):
            items[sha256_of(action)] = dict(action, state="open", key=sha256_of(action))
    revision = 0
    for r in db.execute("SELECT n,body FROM graph_decisions WHERE job_id=? AND kind='actions' ORDER BY n",
                        (job["id"],)):
        revision = r["n"]
        result = json.loads(r["body"])
        if result["key"] in items:
            items[result["key"]].update(state=result["state"], resolution=result["reason"])
    return revision, list(items.values())


def packet(db, job, now, config, assessed=None):
    """`assessed`: asked in place of the plan's current assessment, by a reader of many jobs of one plan."""
    graph.require(job["graph_version"] in graph.VERSIONS, "no_graph")
    sealed, report = evidence(db, job)
    graph.require(sealed, "no_final_report")
    revision, items = actions(db, job)
    # Without a checked result there is nothing to accept, in any way. The others only keep it out of the base branch.
    unverified, blockers = [], []
    if (report.get("task_result") != "verified" or report["capture"] != "complete"
            or report["health"] != "finished" or report["head_sha"] != job["head_sha"]
            or report["outcome"] != "ready"):
        unverified.append("This work has no verified result.")
    landed = job["status"] in LANDED
    changed = graph.changed(db, job)
    excluded = set(changed)
    if landed:
        changed = {}
    if changed:
        blockers.append(TASK_CHANGED)
    final, related = None, []
    if job["graph_version"] >= 3:
        final = next((step["final"] for step in reversed(report.get("steps", [])) if step["node"] == "finalize"), None) \
            or {"not_done": config["words"]["not_done"], "ci": [], "gaps": report.get("gaps", []), "follow_ups": [],
                "related": [], "dropped": [], "ci_files_without_checks": []}
        _settle(items, final, config)
        if not landed:
            blockers += ([config["words"]["not_certified"]] if final.get("not_done") else []) + final.get("unready", [])
    excluded |= {ref for ref in graph.refs(job) if not modules.tasks_of(db, ref)}  # nowhere to close it
    for item in items:
        if item["state"] in ("resolved", "superseded"):
            continue
        if item["effect"] == "blocks_merge":
            blockers.append(item["instruction"])
        if item["effect"] == "blocks_closure":
            excluded.update([item["ref"]] if item.get("ref") in graph.refs(job) else graph.refs(job))
    for task in final["related"] if final else []:
        now_is = modules.tasks_of(db, task["ref"])
        now_is = now_is and now_is.revision(db, task["ref"])
        if now_is and now_is["open"] and now_is["revision"] == task["revision"]:
            related.append(task)
    parent = None
    verified_base = report.get("base_sha")
    if job["parent_job"] and job["kind"] == "code" and not landed:
        from . import plan_outcomes
        parent = (assessed or (lambda plan: plan_outcomes.current(db, plan)))(job["parent_job"])
        if not parent or job["id"] not in parent["eligible_jobs"]:
            blockers.append("A current integration check is required.")
        else:
            verified_base = parent["base_sha"]
            siblings = db.execute("SELECT * FROM jobs WHERE parent_job=? AND kind='code' AND status IN (%s)"
                                  % ", ".join("?" for _ in STANDING), (job["parent_job"], *STANDING))
            theirs = {}
            for sibling in siblings:
                if sibling["id"] != job["id"]:
                    theirs.update(graph.changed(db, sibling))
            if theirs:
                blockers.append(SIBLINGS_CHANGED)
                changed = dict(theirs, **changed)
    blockers = unverified + blockers
    core = dict(job_id=job["id"], attempt=job["attempt"], round=job["round"], head_sha=job["head_sha"],
                verified_base=verified_base, report_digest=sealed["digest"], action_revision=revision,
                source_keys=report.get("source_keys", {}), accept_blockers=unverified, merge_blockers=blockers,
                changed_tasks=changed,
                parent_evidence_digest=parent and parent["digest"],
                eligible_refs_after_merge=[] if _unanswerable(blockers) else sorted(
                    (set(graph.refs(job)) - excluded) | {task["ref"] for task in related}))
    if related:
        core["related"] = related
    digest = sha256_of(core)
    if final:
        core = dict(core, final=final, open_first=_open_first(final, related, config["words"]))
    # Outside the digest, and a number alone: the words are read on the Learnings page, by who may read them.
    learned = graph.learned_count(report.get("steps"))
    if learned is not None:
        core = dict(core, learned=learned)
    return dict(core, packet_digest=digest, actions=items, parent=parent, summary=report["run"].get("final_response"),
                authorized_refs=sorted(chosen_refs(db, job).intersection(core["eligible_refs_after_merge"])),
                lifted_by_reading=[blocker for blocker in blockers if blocker in ANSWERED_BY_READING])


def _settle(items, final, config):
    """A step before the merge that the last session took, with a command its transcript shows, is done."""
    done = {gap["id"]: gap["why"] for gap in final["gaps"] if gap.get("blocks") and gap.get("status") == "done"}
    for item in items:
        why = done.get(finalize.gap_id("action", item["instruction"], config["gap_chars"]))
        if why and item["state"] == "open":
            item.update(state="resolved", resolution=why)


def _open_first(final, related, words):
    """What the last step found that forbids nothing but is to be seen before a yes, so that no list accepts past it."""
    if final.get("not_done"):
        return words["open_checks"]
    if any(one["result"] in ("not_run", "failed_before") for one in final["ci"]):
        return words["open_ci"]
    if any(gap.get("status") == "unaccounted" for gap in final["gaps"]):
        return words["open_gaps"]
    return words["open_related"] if related else None


def summary(db, job, now, config, assessed):
    """What a list needs of the packet, or None when there is no packet to build."""
    try:
        found = packet(db, job, now, config, assessed)
    except ServiceError:
        return None
    found = {name: value for name, value in found.items() if name not in ("parent", "summary", "final")}
    return dict(found, actions=[{key: action[key] for key in ("id", "state", "effect")} for action in found["actions"]])


def chosen_refs(db, job):
    """The tasks the owner said this work finishes: ticked when it was accepted or merged, or afterwards."""
    told, chosen = set(), set()  # `told`: finished when the pull request was opened, whatever the merge then says
    for r in db.execute("SELECT kind,body FROM graph_decisions WHERE " + KEY + " AND kind IN ('accept', 'merge', 'closure_intents')"
                        " ORDER BY n", identity(job)):
        body = json.loads(r["body"])
        refs = set(body["refs"])
        if r["kind"] == "accept":
            told = refs if body["how"] == "pull_request" else set()
        chosen = chosen | refs if r["kind"] == "closure_intents" else told | refs
    return chosen


def merged_elsewhere(db, job, now, config):
    """The owner merged checked work on GitHub, where there was nothing to tick: it finishes what the checks cleared."""
    p = packet(db, job, now, config)
    # Another task that the run named is closed only by the owner's own tick, and there was none here.
    refs = [ref for ref in p["eligible_refs_after_merge"] if ref not in {task["ref"] for task in p.get("related", [])}]
    record(db, job, now, "service", "closure_intents", p["packet_digest"], dict(refs=refs, merged_on_github=True))
    return refs


def _unanswerable(blockers):
    return [blocker for blocker in blockers if blocker not in ANSWERED_BY_READING]


def require_no_blocker(body, packet, how):
    """`changed_tasks_seen` names each changed task with its revision now, so the owner has read what it says today.
    A merge needs that answer. On its way to a branch or a pull request the work is not in the base yet."""
    graph.require(not _unanswerable(packet["merge_blockers" if how == "merge" else "accept_blockers"]), "review_blocked")
    seen = body.get("changed_tasks_seen") or {}
    if seen != packet["changed_tasks"] and (seen or how == "merge"):
        raise ServiceError(409, "changed_tasks_not_seen", {"refs": ", ".join(sorted(packet["changed_tasks"]))})


def selected_refs(body, packet):
    refs = body.get("refs", [])
    graph.require(isinstance(refs, list) and all(isinstance(r, str) for r in refs)
                  and len(refs) == len(set(refs)) and set(refs) <= set(packet["eligible_refs_after_merge"]),
                  "invalid_closure_selection")
    return refs


def check_digest(body, packet):
    if not body.get("packet_digest"):
        raise missing_field("packet_digest")
    graph.require(body["packet_digest"] == packet["packet_digest"], "stale_review_packet")


def authorize(db, job, now, config, caller, kind, body, how):
    """The receipt of a press on checked work: `kind` is accept or merge, `how` what is to become of it."""
    p = packet(db, job, now, config)
    check_digest(body, p)
    if not body.get("head_sha"):
        raise missing_field("head_sha")
    graph.require(p["head_sha"] == body["head_sha"], "review_blocked")
    require_no_blocker(body, p, how)
    record(db, job, now, caller.name, kind, p["packet_digest"],
           dict(report_digest=p["report_digest"], head_sha=job["head_sha"], verified_base=p["verified_base"], how=how,
                changed_tasks_seen=body.get("changed_tasks_seen") or {}, refs=selected_refs(body, p)))
    return p
