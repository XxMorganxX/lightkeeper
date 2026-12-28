"""Decide dispatch before the worker receives any coding authority."""
import json
import re
import secrets

from . import premise, validation
from .errors import ServiceError
from .research import sha256_of

# The exact UTF-8 system prompt of head_verify2, pinned by its digest.
PROMPT_SHA256 = "000d7523209771fc5b797db70d36e3577189f4115b7ce8f6b454ead7be374ad2"

SCHEMA = """
CREATE TABLE IF NOT EXISTS preflight_offers (
 job_id TEXT PRIMARY KEY, machine TEXT, task_key TEXT, token TEXT, expires REAL);
CREATE TABLE IF NOT EXISTS preflight_records (
 n INTEGER PRIMARY KEY, job_id TEXT, attempt INTEGER, round INTEGER, actor TEXT,
 recorded_at REAL, task_key TEXT, review_key TEXT, body TEXT);
CREATE INDEX IF NOT EXISTS preflight_job ON preflight_records(job_id,n);
CREATE TRIGGER IF NOT EXISTS preflight_no_update BEFORE UPDATE ON preflight_records
 BEGIN SELECT RAISE(ABORT, 'immutable preflight'); END;
CREATE TRIGGER IF NOT EXISTS preflight_no_delete BEFORE DELETE ON preflight_records
 BEGIN SELECT RAISE(ABORT, 'immutable preflight'); END;
"""

# Narrow on purpose: a mention of secrets or .env.example alone is not enough.
RULES = {
    "CI configuration": r"\.github/|\b(?:edit|modify|change|configure|update) (?:the )?CI\b|\bworkflow file\b|\bCI (?:config(?:uration)?|workflow|step|job|pipeline)\b|\bGitHub Actions?\b|\bci\.ya?ml\b",
    "deployment": r"\bdeploy(?:ment)? (?:script|step|pipeline|config(?:uration)?)\b|\bredeploy\b|\bdeploy(?:$|[.!]| (?:to|the|this|it|on|production|staging)\b)|\brelease to (?:prod|production)\b",
    "secret or credential": r"\b(?:API|secret) key\b.{0,60}\b(?:set|add|rotate|mint)\b|\b(?:rotate|mint)\b.{0,48}\bkey\b|\b(?:rotate|mint|set|add|supply|provide|create|configure|use)\b.{0,48}\b(?:API key|secret key|access token|token|secrets?|credentials?)\b",
    "install or download": r"\b(?:pip3? install|npm (?:install|ci|i)|uv (?:sync|add|pip)|brew install|(?:yarn|pnpm) (?:install|add)|download|install(?:ing)? (?:new |the )?[\w.-]+)\b",
}
OFFER_SECONDS = 900  # how long a machine has for one check
PATTERNS = {name: re.compile(rule, re.I) for name, rule in RULES.items()}


def text_hit(job):
    """Every category the order asks for, as one phrase: a release accepts exactly what it names."""
    texts = [" ".join(value.split()) for value in [
        job["title"], job["prompt"], job["feedback"] or "", *json.loads(job["required_checks"] or "[]"),
        *premise.texts_to_screen(job)]]
    hits = [name for name, pattern in PATTERNS.items() if any(pattern.search(text) for text in texts)]
    return " and ".join(hits) or None


def task_key(job):
    return sha256_of([job[k] for k in ("repo", "base_branch", "title", "prompt", "feedback",
                                        "required_checks", "task_ref", "ticket_refs", "source_keys")])


def state(job):
    previous = json.loads(job["preflight"] or "{}")
    return previous if previous and previous.get("task_key") == task_key(job) else {}


def text_hold(job):
    hit = text_hit(job)
    if not hit or state(job).get("text_allowed") == hit:
        return None
    identity = [job["id"], job["attempt"], job["round"], task_key(job), hit]
    return dict(task_key=task_key(job), held=True, decision="text", category=hit,
                reason="Review a possible request for " + hit + ".", digest=sha256_of(identity))


def validate(result, job, machine, model):
    if not isinstance(result, dict) or len(json.dumps(result)) > 120000:
        raise ServiceError(409, "stale_preflight")
    sha, capabilities = result.get("checked_sha"), result.get("capabilities")
    if (not validation.is_sha256_hex(capabilities) or result.get("model") != model
            or result.get("prompt_digest") != PROMPT_SHA256):
        raise ServiceError(409, "stale_preflight")
    key = sha256_of([task_key(job), sha, machine, capabilities])
    if result.get("error"):
        if not isinstance(result["error"], str) or (sha is not None and not validation.is_head_sha(sha)):
            raise ServiceError(409, "stale_preflight")
        return key, "uncertain", result["error"][:500]
    if not validation.is_head_sha(sha):
        raise ServiceError(409, "stale_preflight")
    v = result.get("verdict")
    if (not isinstance(v, dict) or v.get("id") != job["id"]
            or v.get("verdict") not in ("sound", "fixable", "reject")
            or v.get("problem_exists") not in ("yes", "partly", "no", "cannot_tell")
            or v.get("finishable_offline") not in ("yes", "partly", "no")
            or v.get("done_when_checkable") not in ("all", "some", "none")
            or not all(type(v.get(k)) is bool for k in ("already_done", "would_stop_agent", "size_realistic"))
            or not all(isinstance(v.get(k), str) for k in ("what_i_checked", "note", "needs_forbidden"))
            or not isinstance(v.get("false_claims"), list)):
        raise ServiceError(409, "stale_preflight")
    evidence = v.get("counter_evidence")
    if not isinstance(evidence, list) or not all(isinstance(s, str) for s in evidence):
        raise ServiceError(409, "stale_preflight")
    if (v.get("verdict") == "sound" and v.get("problem_exists") == "yes"
            and v.get("already_done") is False and v.get("would_stop_agent") is False
            and v.get("done_when_checkable") == "all" and v.get("needs_forbidden") == "none"
            and v.get("finishable_offline") == "yes" and v.get("size_realistic") is True
            and v.get("false_claims") == [] and isinstance(v.get("what_i_checked"), str)
            and v["what_i_checked"].strip()):
        return key, "sound", v["what_i_checked"][:500]
    verified = result.get("verified_citations")
    cites = [s for s in evidence if isinstance(verified, list) and s in verified
             and re.match(r"^[^:\n]+:[1-9][0-9]*(?:-[1-9][0-9]*)?:\s*\S", s)]
    note = v.get("note")
    reason = (note.strip() if isinstance(note, str) else "") or "The evidence is incomplete."
    if not cites or v.get("problem_exists") == "cannot_tell":
        return key, "uncertain", reason[:500]
    if v.get("already_done") is True:
        decision = "already_done"
    elif v.get("problem_exists") == "no":
        decision = "disproved"
    elif (v.get("would_stop_agent") is True or v.get("needs_forbidden") not in (None, "none")
          or v.get("finishable_offline") == "no" or v.get("done_when_checkable") == "none"):
        decision = "blocked"
    else:
        decision = "uncertain"
    return key, decision, (cites[0][:350] + " — " + reason[:300])


def record(db, job, actor, now, summary, evidence=None):
    order = {k: job[k] for k in ("repo", "base_branch", "title", "prompt", "feedback")}
    order["required_checks"] = json.loads(job["required_checks"] or "[]")
    db.execute("INSERT INTO preflight_records VALUES(NULL,?,?,?,?,?,?,?,?)",
               (job["id"], job["attempt"], job["round"], actor, now, task_key(job),
                summary.get("digest"), json.dumps(dict(summary=summary, evidence=evidence, order=order))))


def save(service, db, job, caller, now, summary, evidence=None, **changes):
    if summary.get("held"):
        changes.update(status="held", released_at=None)
    record(db, job, caller.name, now, summary, evidence)
    updated = service._update(db, job["id"], now, preflight=json.dumps(summary), **changes)
    service._record(db, caller, "preflight.recorded", updated, now, detail={
        k: summary[k] for k in ("decision", "digest", "held", "checked_sha", "category", "premise",
                                "retry_pending") if k in summary})
    return updated


def screen(service, db, job, caller, now):
    # A fix brings reviewers' words to a session that writes code, as feedback does.
    if (job["kind"] or "code") in ("code", "fix"):
        hit = text_hold(job)
        if hit and hit != state(job):
            return save(service, db, job, caller, now, hit)
    return job


def acknowledge(service, db, job, caller, now, body):
    summary = state(job)
    if not summary.get("held"):
        return job
    if caller.role != "approver" or body.get("preflight_digest") != summary["digest"]:
        raise ServiceError(409, "preflight_held")
    # Technical failure is retryable. It can never be waived into a coding lease.
    summary.update(held=False, decision="acknowledged",
                   acknowledged=None if summary.get("error") else summary["digest"])
    if summary.get("category"):
        summary["text_allowed"] = summary["category"]
    return save(service, db, job, caller, now, summary)


def offer_key(job, caller):
    return sha256_of([task_key(job), job["attempt"], job["round"], caller.name])


def offer(service, db, job, caller, now):
    old = db.execute("SELECT * FROM preflight_offers WHERE job_id=?", (job["id"],)).fetchone()
    key = offer_key(job, caller)
    if old and old["expires"] > now:
        return {"job": None}
    token = secrets.token_hex(24)
    db.execute("INSERT OR REPLACE INTO preflight_offers VALUES (?,?,?,?,?)",
               (job["id"], caller.machine, key, token, now + OFFER_SECONDS))
    return {"job": None, "preflight": dict(
        job=service._job_dict(job, now), token=token, task_key=task_key(job), model=service.config["preflight_model"])}


def finish(service, db, caller, now, body):
    if not isinstance(body, dict):
        raise ServiceError(409, "stale_preflight")
    job = service._load(db, body.get("job_id"))
    pending = db.execute("SELECT * FROM preflight_offers WHERE job_id=?", (job["id"],)).fetchone()
    if (not pending or pending["machine"] != caller.machine or pending["token"] != body.get("token")
            or pending["expires"] <= now or pending["task_key"] != offer_key(job, caller)
            or job["status"] not in ("held", "queued", "changes_requested")
            or job["attempt"] != body.get("attempt") or job["round"] != body.get("round")):
        raise ServiceError(409, "stale_preflight")
    result = body.get("result")
    key, decision, reason = validate(result, job, caller.machine, service.config["preflight_model"])
    db.execute("DELETE FROM preflight_offers WHERE job_id=?", (job["id"],))
    prior = state(job)
    digest = sha256_of([job["id"], job["attempt"], job["round"], key, decision, reason,
                        result.get("prompt_digest"), result.get("verdict"), result.get("verified_citations")])
    needs_review = decision in ("already_done", "disproved", "blocked") or (
        decision == "uncertain" and not job["graph_version"])
    # A check that could not be done says nothing about the job. A released one is checked again after
    # a wait; only when that keeps failing does it wait on the owner. It never becomes a coding lease.
    waits = service.config["recovery"]["check_wait_seconds"]
    tried = prior.get("tries", 0)
    again = (service.config["preflight_mode"] == "enforce" and bool(result.get("error")) and result.get("retryable") is True
             and job["status"] != "held" and tried < len(waits))
    held = service.config["preflight_mode"] == "enforce" and not again and (
        bool(result.get("error")) or (needs_review and prior.get("acknowledged") != digest))
    summary = dict(task_key=task_key(job), checked_sha=result.get("checked_sha"), decision=decision,
                   model=result["model"], capabilities=result["capabilities"],
                   reason=reason, digest=digest, held=held, error=bool(result.get("error")),
                   text_allowed=prior.get("text_allowed"),
                   acknowledged=prior.get("acknowledged"), mode=service.config["preflight_mode"],
                   **premise.from_check(result, service.config["premise_limits"]))
    if again:
        summary.update(retry_pending=True, tries=tried + 1, not_before=now + waits[tried])
    return save(service, db, job, caller, now, summary, result)
