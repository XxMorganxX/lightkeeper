"""Which failed runs start again by themselves (SPEC, When something fails).

Only a failure named in config `recovery.modes` qualifies, and only while the run has no result. The next attempt is told why in the service's own words: a worker's note can
quote an agent, so it stays in the failed run's record and never becomes part of a new order.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, Mapping, Optional, Tuple

from queue_service import execution_graph as graph, plan_outcomes

INTERRUPTED, TECHNICAL = "interrupted", "technical"
RETRIED_KINDS = ("code", "research", "check")


def _read(job: sqlite3.Row) -> Dict[str, Any]:
    return json.loads(job["recovery"] or "{}") if not job["round"] else {}


def prior_budget(job: sqlite3.Row) -> Tuple[float, float]:
    """What earlier automatic attempts of a graph job spent: (usd, seconds). They share one budget."""
    prior = _read(job)
    return prior.get("spent_usd", 0), prior.get("elapsed_seconds", 0)


def waits(job: sqlite3.Row, now: float) -> bool:
    """A retry is not claimed at once: what broke the last attempt may need a moment to pass."""
    return bool(job["recovery"]) and _read(job).get("not_before", 0) > now


def _stop(words: Mapping[str, Any], key: str) -> Tuple[None, str]:
    return None, words["stopped"][key]


def decide(db: sqlite3.Connection, job: sqlite3.Row, now: float, config: Mapping[str, Any], mode: Optional[str],
           self_report: Optional[Mapping[str, Any]], steps: Any, body: Mapping[str, Any]
           ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """(what the fresh attempt carries, None), or (None, why it stops here, when that is worth saying).
    `job` is the row as the failure left it."""
    words = config["recovery"]
    if job["round"] or job["head_sha"] or job["released_at"] is None or (job["kind"] or "code") not in RETRIED_KINDS:
        return None, None
    rule = words["modes"].get(mode)
    if rule is None:
        return None, None
    # A run that says it finished, or that it is blocked, will say so again.
    if self_report and self_report.get("status") in ("done", "blocked"):
        return None, None
    if job["kind"] in ("research", "check") and db.execute(
            "SELECT 1 FROM research_reports WHERE job_id = ? AND attempt = ? UNION ALL "
            "SELECT 1 FROM check_reports WHERE job_id = ? AND attempt = ?", (job["id"], job["attempt"]) * 2).fetchone():
        return None, None
    if job["kind"] == "check" and job["graph_version"] and job["input_key"] != plan_outcomes.inputs(db, job["parent_job"])[2]:
        return _stop(words, "plan")
    if graph.changed(db, job):
        # What was approved is not what the task says now: a new start needs a new press.
        return _stop(words, "source")
    group = rule["group"]
    prior = _read(job)
    counts = dict(prior.get("counts") or {})
    limit = words[group + "_limit"]
    if counts.get(group, 0) >= limit:
        return _stop(words, "exhausted") if limit else (None, None)
    counts[group] = counts.get(group, 0) + 1
    context = dict(retry=counts[group], limit=limit, counts=counts, failure_mode=mode, guidance=words["guidance"][rule["guidance"]],
                   not_before=now + words["wait_seconds"])
    if job["graph_version"]:
        if (steps[-1]["next"] if steps else None) in ("deliver", "parked", "partial", "no_change", "learn"):
            return _stop(words, "ended")
        budgets = config["graph"]
        spent, elapsed = prior_budget(job)
        # A failed worker's total can hold a turn that never handed in its receipt.
        spent += max(body.get("cost_usd") or 0, sum(step["cost_usd"] for step in steps or []))
        elapsed += max(now - (job["graph_started"] or now), (body.get("duration_ms") or 0) / 1000, 0)
        if spent >= budgets["max_cost_usd"] or elapsed >= budgets["max_seconds"]:
            return _stop(words, "budget")
        context.update(spent_usd=spent, elapsed_seconds=elapsed)
    return context, None
