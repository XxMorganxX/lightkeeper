"""Tasks checked against the code before your press (SPEC, Triage).

A waiting order is read by the same kind of session that checks a job before it is dispatched, and the answer is
kept beside the task. It makes no job, moves nothing and releases nothing. These functions take the JobService.
"""
from __future__ import annotations

import hashlib
import json
import secrets
from typing import Any, Dict, List

from queue_service import merge_watch, places, preflight, validation
from queue_service.errors import ServiceError, missing_field
from queue_service.research import canonical_json, sha256_of

DAY = 86400
LEASE = 900
CITATIONS_MAX = 5
CITATION_MAX = 350
ON = ("shadow", "act")  # the triage modes in which checking runs at all
NUMBERS = ("recheck_after_days", "tries_max", "retry_seconds", "orders_max", "listed_max", "max_body_bytes")

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_checks (
 task_ref TEXT NOT NULL, order_sha TEXT NOT NULL, id TEXT NOT NULL UNIQUE,
 body TEXT NOT NULL, place INTEGER, tries INTEGER NOT NULL DEFAULT 0, not_before REAL NOT NULL DEFAULT 0,
 checked_at REAL, machine TEXT, decision TEXT, reason TEXT, citations TEXT, checked_sha TEXT, answer TEXT,
 PRIMARY KEY (task_ref, order_sha));
CREATE TABLE IF NOT EXISTS task_check_offers (n INTEGER PRIMARY KEY, id TEXT NOT NULL, machine TEXT NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS task_check_offers_by_time ON task_check_offers(at);
"""


def problem(settings: Any) -> str:
    """What is wrong with the config block, or an empty text."""
    if not isinstance(settings, dict) or not isinstance(settings.get("enabled"), bool):
        return "task_checks.enabled must be true or false"
    for name, least in (("daily_max", 0), *((name, 1) for name in NUMBERS)):
        value = settings.get(name)
        if type(value) is not int or value < least:
            return "task_checks.%s must be a whole number, %d or more" % (name, least)
    return ""


def order_sha(prompt: str) -> str:
    return hashlib.sha256(prompt.encode()).hexdigest()


def _order(service: Any, value: Any) -> Dict[str, Any]:
    """One waiting order, held to the limits a job is held to, in the shape a check reads a job."""
    value = service._require_object(value)
    limits = service.limits
    repo = value.get("repo")
    if not validation.is_repo_slug(repo, limits["repo_max"]):
        raise service._bad("repo", "repo")
    base = value.get("base_branch")
    if base is not None and not validation.is_branch_name(base, limits["base_branch_max"]):
        raise service._bad("base_branch", "branch")
    checks = value.get("required_checks") or []
    if not isinstance(checks, list) or not all(isinstance(check, str) and check.strip() for check in checks):
        raise ServiceError(400, "invalid_criteria")
    return {"title": service._text(value, "title", limits["title_max"], required=True, single_line=True),
            "prompt": service._text(value, "prompt", limits["prompt_max"], required=True, single_line=False),
            "repo": repo, "base_branch": merge_watch.base_for(service.config, repo, base), "required_checks": json.dumps(checks),
            "task_ref": service._text(value, "task_ref", limits["task_ref_max"], required=True, single_line=True),
            "feedback": None, "ticket_refs": None, "source_keys": None}


def _new_id(db: Any) -> str:
    while True:
        made = "jb_" + secrets.token_hex(6)
        if not db.execute("SELECT 1 FROM jobs WHERE id = ? UNION SELECT 1 FROM task_checks WHERE id = ?",
                          (made, made)).fetchone():
            return made


def _as_job(row: Any) -> Dict[str, Any]:
    return dict(json.loads(row["body"]), id=row["id"], attempt=1, round=0, kind="code", status="held")


def put_orders(service: Any, body: Any) -> Dict[str, Any]:
    """`POST /v1/task_checks`: the orders that wait now, the first to be checked first."""
    orders = service._require_object(body).get("orders")
    if orders is None:
        raise missing_field("orders")
    most = service.config["task_checks"]["orders_max"]
    if not isinstance(orders, list) or len(orders) > most:
        raise service._bad("orders", "list", min=0, max=most)
    parsed = [_order(service, value) for value in orders]
    with service.store.transaction() as db:
        db.execute("UPDATE task_checks SET place = NULL")
        for place, order in enumerate(parsed):
            sha, text = order_sha(order["prompt"]), canonical_json(order)
            row = db.execute("SELECT body FROM task_checks WHERE task_ref = ? AND order_sha = ?",
                             (order["task_ref"], sha)).fetchone()
            if row and row["body"] != text:  # the same words for another repository or branch: not the same check
                db.execute("DELETE FROM task_checks WHERE task_ref = ? AND order_sha = ?", (order["task_ref"], sha))
                row = None
            if not row:
                db.execute("INSERT INTO task_checks (task_ref, order_sha, id, body) VALUES (?, ?, ?, ?)",
                           (order["task_ref"], sha, _new_id(db), text))
            db.execute("UPDATE task_checks SET place = ? WHERE task_ref = ? AND order_sha = ?",
                       (place, order["task_ref"], sha))
    return {"waiting": len(parsed)}


def next_for(service: Any, caller: Any) -> Dict[str, Any]:
    """`POST /v1/task_checks/next`. A check is a paid session nobody pressed for, so every switch must allow it: it
    runs only while triage is shadowing or acting, which you turn on, within the day's number, and on a machine that
    has proved it holds an agent in and has a place free."""
    settings = service.config["task_checks"]
    now = service.clock()
    nothing = {"check": None}
    if not settings["enabled"] or not settings["daily_max"] or service.config["preflight_mode"] == "off":
        return nothing
    with service.store.transaction() as db:
        triage = service._triage_mode_in(db)
        if triage["mode"] not in ON or (triage["mode"] == "act" and triage["misses"]["paused"]):
            return nothing
        worker = db.execute("SELECT repos FROM workers WHERE machine = ?", (caller.machine,)).fetchone()
        here = places.of(db, caller.machine, now)
        if worker is None or not here.may_claim:
            return nothing
        given = db.execute("SELECT COUNT(*) FROM task_check_offers WHERE at > ?", (now - DAY,)).fetchone()[0]
        if given >= settings["daily_max"]:
            return nothing
        held = {repo.lower() for repo in json.loads(worker["repos"] or "[]")}
        for row in db.execute(
                "SELECT * FROM task_checks WHERE place IS NOT NULL AND tries < ? AND not_before <= ?"
                " AND (checked_at IS NULL OR checked_at < ?) ORDER BY place",
                (settings["tries_max"], now, now - settings["recheck_after_days"] * DAY)).fetchall():
            job = _as_job(row)
            if job["repo"].lower() not in held or row["id"] in here.checking:
                continue
            token = secrets.token_hex(24)
            db.execute("INSERT OR REPLACE INTO preflight_offers VALUES (?, ?, ?, ?, ?)",
                       (row["id"], caller.machine, preflight.offer_key(job, caller), token, now + LEASE))
            db.execute("INSERT INTO task_check_offers (id, machine, at) VALUES (?, ?, ?)", (row["id"], caller.machine, now))
            db.execute("UPDATE task_checks SET tries = tries + 1, not_before = ? WHERE id = ?",
                       (now + settings["retry_seconds"], row["id"]))
            # A paid session starts here: it is in the trace even if no answer ever comes.
            service._record(db, caller, "task.check_offered", None, now, subject=job["task_ref"],
                            detail={"task_ref": job["task_ref"], "repo": job["repo"], "order_sha": row["order_sha"],
                                    "model": service.config["preflight_model"]})
            return {"check": {"job": dict(job, required_checks=json.loads(job["required_checks"])), "token": token,
                              "task_key": preflight.task_key(job), "model": service.config["preflight_model"]}}
    return nothing


def finish(service: Any, caller: Any, body: Any) -> Dict[str, Any]:
    """`POST /v1/task_checks/result`, from the machine that was given the check, once and in time."""
    body = service._require_object(body)
    words = service.config["task_checks"]["decision_words"]
    now = service.clock()
    with service.store.transaction() as db:
        row = db.execute("SELECT * FROM task_checks WHERE id = ?", (str(body.get("job_id")),)).fetchone()
        offer = row and db.execute("SELECT * FROM preflight_offers WHERE job_id = ?", (row["id"],)).fetchone()
        if not offer or offer["machine"] != caller.machine or offer["token"] != body.get("token") \
                or offer["expires"] <= now or offer["task_key"] != preflight.offer_key(_as_job(row), caller):
            raise ServiceError(409, "stale_preflight")
        job, result = _as_job(row), body.get("result")
        _, decision, reason = preflight.validate(result, job, caller.machine, service.config["preflight_model"])
        db.execute("DELETE FROM preflight_offers WHERE job_id = ?", (row["id"],))
        detail = {"task_ref": job["task_ref"], "repo": job["repo"], "checked_sha": result.get("checked_sha"),
                  "cost_usd": result.get("cost_usd") if isinstance(result.get("cost_usd"), (int, float)) else None}
        if result.get("error"):
            service._record(db, caller, "task.check_failed", None, now, subject=job["task_ref"],
                            detail=dict(detail, reason=reason))
            return {"recorded": False}
        verified = result.get("verified_citations")
        citations: List[str] = [cite[:CITATION_MAX] for cite in (verified if isinstance(verified, list) else [])
                                if isinstance(cite, str)][:CITATIONS_MAX]
        db.execute("UPDATE task_checks SET tries = 0, not_before = 0, checked_at = ?, machine = ?, decision = ?,"
                   " reason = ?, citations = ?, checked_sha = ?, answer = ? WHERE id = ?",
                   (now, caller.machine, decision, reason, json.dumps(citations), result.get("checked_sha"),
                    canonical_json(result), row["id"]))
        service._record(db, caller, "task.checked", None, now, subject=job["task_ref"],
                        detail=dict(detail, decision=decision, reason=reason, citations=citations,
                                    order_sha=row["order_sha"], found=words.get(decision, decision)))
    return {"recorded": True}


def _view(row: Any) -> Dict[str, Any]:
    return {"task_ref": row["task_ref"], "order_sha": row["order_sha"], "decision": row["decision"],
            "reason": row["reason"], "citations": json.loads(row["citations"] or "[]"),
            "checked_sha": row["checked_sha"], "checked_at": row["checked_at"], "machine": row["machine"]}


def latest(db: Any, limit: int) -> Dict[str, Dict[str, Any]]:
    """The newest answer about each task, by its ref."""
    found: Dict[str, Dict[str, Any]] = {}
    for row in db.execute("SELECT * FROM task_checks WHERE decision IS NOT NULL ORDER BY checked_at DESC LIMIT ?", (limit,)):
        found.setdefault(row["task_ref"], _view(row))
    return found


def listed(service: Any) -> Dict[str, Any]:
    with service.store.reading() as db:
        return {"checks": list(latest(db, service.config["task_checks"]["listed_max"]).values())}
