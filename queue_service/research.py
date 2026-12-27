"""Research reports (SPEC, Research, plans and checks): the shape the service accepts, the citations it checks,
and the coding job a block becomes. No HTTP and no database in here.

A report is written by a model, so nothing in it is trusted: every field is checked against a
limit, an unknown field is refused, and a ticket may be cited only if the job was given it.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Sequence, Set

from queue_service import validation
from queue_service.errors import ServiceError, render_template

KIND_CODE = "code"
KIND_RESEARCH = "research"
# The plan check. Only the service makes one, so it is a kind a worker may claim and not
# a kind anyone may add.
KIND_CHECK = "check"
# One session for a batch's failed merges (SPEC, Results and delivery). Made only by POST /v1/fixes.
KIND_FIX = "fix"
ADDABLE_KINDS = (KIND_CODE, KIND_RESEARCH)
JOB_KINDS = (KIND_CODE, KIND_RESEARCH, KIND_CHECK, KIND_FIX)

REPORT_FIELDS = ("verdict", "reason", "summary", "blocks", "left_out", "todo")
BLOCK_FIELDS = ("title", "explanation", "tickets", "touches", "leaves_alone", "done_when", "size", "risk",
                "blast_radius", "work_order", "todo")
LEFT_OUT_FIELDS = ("ticket", "why")
BLAST_RADIUS_FIELDS = ("level", "why")
CHECK_REPORT_FIELDS = ("summary", "runs", "conflicts", "merge_conflicts")
CHECK_RUN_FIELDS = ("block", "criteria", "alerts")
CRITERION_FIELDS = ("criterion", "result", "evidence")
ALERT_FIELDS = ("level", "what")
CONFLICT_FIELDS = ("blocks", "what")
MERGE_CONFLICT_FIELDS = ("block", "files")
MET, UNMET, UNVERIFIED = "met", "unmet", "unverified"
CRITERION_RESULTS = (MET, UNMET, UNVERIFIED)
ALERT_HIGH, ALERT_NOTE = "high", "note"
ALERT_LEVELS = (ALERT_HIGH, ALERT_NOTE)
PASS, FAIL = "pass", "fail"
# Research may say the tasks belong together or that they do not.
CONSOLIDATE = "consolidate"
DECLINE = "decline"
VERDICTS = (CONSOLIDATE, DECLINE)


def verdict_of(report: Dict[str, Any]) -> str:
    """A report stored before verdicts always planned blocks, so it reads as consolidate."""
    return report.get("verdict", CONSOLIDATE)


def canonical_json(value: Any) -> str:
    """One spelling per value, so the same report always has the same hash."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256_of(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


class ReportChecker:
    def __init__(self, config: Dict[str, Any]) -> None:
        self.config_research = config["research"]
        self.limits = config["research"]["limits"]
        self.sizes = tuple(config["research"]["sizes"])
        self.problems = config["research"]["report_problems"]
        self.field_reasons = config["field_reasons"]

    def _bad(self, field: str, reason: str) -> ServiceError:
        return ServiceError(400, "invalid_field", {"field": field, "reason": reason})

    def _reason(self, key: str, **fields: Any) -> str:
        return render_template(self.field_reasons[key], fields)

    def _problem(self, key: str, **fields: Any) -> str:
        return render_template(self.problems[key], fields)

    def _only(self, value: Any, allowed: Sequence[str], field: str) -> Dict[str, Any]:
        if not isinstance(value, dict):
            raise self._bad(field, self._problem("not_object"))
        unknown = sorted(set(value) - set(allowed))
        if unknown:
            raise self._bad(field, self._problem("unknown_field", name=unknown[0]))
        missing = [name for name in allowed if name not in value]
        if missing:
            raise self._bad("{}.{}".format(field, missing[0]) if field != "report" else missing[0],
                            self._problem("missing"))
        return value

    def _text(self, value: Any, field: str, maximum: int, single_line: bool = False) -> None:
        check = validation.is_single_line_text if single_line else validation.is_text
        if not check(value, 1, maximum):
            raise self._bad(field, self._reason("single_line" if single_line else "text_length", min=1, max=maximum))

    def _list(self, value: Any, field: str, minimum: int, maximum: int) -> List[Any]:
        if not isinstance(value, list) or not minimum <= len(value) <= maximum:
            raise self._bad(field, self._reason("list", min=minimum, max=maximum))
        return value

    def _blast_radius(self, value: Any, field: str) -> None:
        value = self._only(value, BLAST_RADIUS_FIELDS, field)
        levels = tuple(self.config_research["blast_radius_levels"])
        if value["level"] not in levels:
            raise self._bad(field + ".level", self._reason("one_of", values=", ".join(levels)))
        # One sentence is asked for, but a model that breaks the line is not refused for it.
        self._text(value["why"], field + ".why", self.limits["blast_radius_why_max"], single_line=False)

    def check(self, report: Any, ticket_refs: Sequence[str], context_refs: Sequence[str]) -> Dict[str, int]:
        """Raises a 400 naming the field, or returns the counts that go in the trace."""
        limits = self.limits
        plannable, given = set(ticket_refs), set(ticket_refs) | set(context_refs)
        report = self._only(report, REPORT_FIELDS, "report")
        if report["verdict"] not in VERDICTS:
            raise self._bad("verdict", self._reason("one_of", values=", ".join(VERDICTS)))
        declining = report["verdict"] == DECLINE
        # A decline must say why in words; a plan may.
        if not validation.is_text(report["reason"], 1 if declining else 0, limits["reason_max"]):
            raise self._bad("reason", self._reason("text_length", min=1 if declining else 0, max=limits["reason_max"]))
        self._text(report["summary"], "summary", limits["summary_max"])
        cited: Set[str] = set()
        blocks_min, blocks_max = (0, 0) if declining else (1, limits["blocks_max"])
        for index, block in enumerate(self._list(report["blocks"], "blocks", blocks_min, blocks_max)):
            name = "blocks[{}]".format(index)
            block = self._only(block, BLOCK_FIELDS, name)
            self._text(block["title"], name + ".title", limits["title_max"], single_line=True)
            self._text(block["explanation"], name + ".explanation", limits["explanation_max"])
            self._text(block["leaves_alone"], name + ".leaves_alone", limits["leaves_alone_max"])
            self._text(block["risk"], name + ".risk", limits["risk_max"])
            self._text(block["work_order"], name + ".work_order", limits["work_order_max"])
            self._blast_radius(block["blast_radius"], name + ".blast_radius")
            if block["size"] not in self.sizes:
                raise self._bad(name + ".size", self._reason("one_of", values=", ".join(self.sizes)))
            for item in self._list(block["touches"], name + ".touches", 1, limits["touches_max"]):
                self._text(item, name + ".touches", limits["touch_max"], single_line=True)
            for item in self._list(block["done_when"], name + ".done_when", 1, limits["done_when_max"]):
                self._text(item, name + ".done_when", limits["done_when_item_max"], single_line=True)
            # The block's top-level steps: at least one, so no new plan arrives without them.
            for item in self._list(block["todo"], name + ".todo", 1, limits["todo_max"]):
                self._text(item, name + ".todo", limits["todo_item_max"], single_line=True)
            for ticket in self._list(block["tickets"], name + ".tickets", 1, limits["tickets_per_block_max"]):
                if not isinstance(ticket, str) or ticket not in plannable:
                    raise self._bad(name + ".tickets", self._problem("not_plannable", ticket=_shown(ticket)))
                if ticket in cited:
                    raise self._bad(name + ".tickets", self._problem("cited_twice", ticket=ticket))
                cited.add(ticket)
        # The whole plan's top-level steps; a decline plans nothing, so it has none.
        plan_todo_min, plan_todo_max = (0, 0) if declining else (1, limits["plan_todo_max"])
        for item in self._list(report["todo"], "todo", plan_todo_min, plan_todo_max):
            self._text(item, "todo", limits["plan_todo_item_max"], single_line=True)
        for index, entry in enumerate(self._list(report["left_out"], "left_out", 0, limits["left_out_max"])):
            name = "left_out[{}]".format(index)
            entry = self._only(entry, LEFT_OUT_FIELDS, name)
            if not isinstance(entry["ticket"], str) or entry["ticket"] not in given:
                raise self._bad(name + ".ticket", self._problem("not_given", ticket=_shown(entry["ticket"])))
            self._text(entry["why"], name + ".why", limits["why_max"])
        if declining:
            # Nothing is planned, so every task the job was given is accounted for as left out.
            named = {entry["ticket"] for entry in report["left_out"]}
            for ticket in ticket_refs:
                if ticket not in named:
                    raise self._bad("left_out", self._problem("not_left_out", ticket=ticket))
        return {"blocks": len(report["blocks"]), "tickets": len(cited)}


def _shown(value: Any) -> str:
    return value[:80] if isinstance(value, str) else type(value).__name__


def block_prompt(config: Dict[str, Any], block: Dict[str, Any]) -> str:
    """The work order of the coding job a block becomes: the block, written out. Written by
    the service from the stored report, so nothing between the report and the run can alter it."""
    bullets = lambda items, mark: "\n".join(mark + item for item in items)  # noqa: E731
    return render_template(config["research"]["block_work_order_template"], {
        "title": block["title"], "explanation": block["explanation"],
        "tickets": bullets(block["tickets"], "- "), "touches": bullets(block["touches"], "- "),
        "leaves_alone": block["leaves_alone"], "done_when": bullets(block["done_when"], "- [ ] "),
        "work_order": block["work_order"], "blast_radius": _blast_radius_sentence(config, block),
        "todo": bullets(block["todo"], "- [ ] ") if "todo" in block else config["research"]["todo_missing"],
    })


def _blast_radius_sentence(config: Dict[str, Any], block: Dict[str, Any]) -> str:
    """The block's blast radius for the coding agent. A block from a report stored before
    blast radius was asked for has none, and says so."""
    templates = config["research"]
    if "blast_radius" not in block:
        return templates["blast_radius_missing"]
    return render_template(templates["blast_radius_sentence"], block["blast_radius"])


def longest_block_prompt(config: Dict[str, Any]) -> int:
    """An upper bound on block_prompt's length for a report within the limits, so the config can
    be refused at start if a block could outgrow a job's prompt."""
    limits = config["research"]["limits"]
    lists = (limits["tickets_per_block_max"] * (limits["ref_max"] + 3)
             + limits["touches_max"] * (limits["touch_max"] + 3)
             + limits["done_when_max"] * (limits["done_when_item_max"] + 7)
             + max(limits["todo_max"] * (limits["todo_item_max"] + 7), len(config["research"]["todo_missing"])))
    return (len(config["research"]["block_work_order_template"]) + limits["title_max"] + limits["explanation_max"]
            + limits["leaves_alone_max"] + limits["work_order_max"] + lists
            + max(len(config["research"]["blast_radius_sentence"]) + max(map(len, config["research"]["blast_radius_levels"]))
                  + limits["blast_radius_why_max"], len(config["research"]["blast_radius_missing"])))


class CheckReportChecker(ReportChecker):
    """A check run's answer (SPEC, Research, plans and checks). It is a model's reading of code no one has
    reviewed, so it is held to the plan: only the runs the check was given, every success
    criterion of each answered exactly once. The verdict is worked out here, never taken."""

    def __init__(self, config: Dict[str, Any]) -> None:
        super().__init__(config)
        self.check_limits = config["research"]["check_limits"]

    def _block_number(self, value: Any, field: str, targets: Dict[int, Any]) -> int:
        if not validation.is_non_negative_int(value) or value not in targets:
            raise self._bad(field, self._problem("not_a_target", block=value if isinstance(value, int) else "?"))
        return value

    def check(self, report: Any, targets: Sequence[Dict[str, Any]]) -> Dict[str, Any]:  # type: ignore[override]
        """Raises a 400 naming the field, or returns the verdict and the counts for the trace."""
        limits = self.check_limits
        by_block = {target["block"]: target for target in targets}
        report = self._only(report, CHECK_REPORT_FIELDS, "report")
        self._text(report["summary"], "summary", limits["summary_max"])
        counts = {UNMET: 0, UNVERIFIED: 0, "high_alerts": 0}
        seen: Set[int] = set()
        for index, run in enumerate(self._list(report["runs"], "runs", len(by_block), len(by_block))):
            name = "runs[{}]".format(index)
            run = self._only(run, CHECK_RUN_FIELDS, name)
            number = self._block_number(run["block"], name + ".block", by_block)
            if number in seen:
                raise self._bad(name + ".block", self._problem("run_twice", block=number))
            seen.add(number)
            wanted = len(by_block[number]["done_when"])
            answered: Set[int] = set()
            for entry in self._list(run["criteria"], name + ".criteria", 0, wanted):
                entry = self._only(entry, CRITERION_FIELDS, name + ".criteria")
                criterion = entry["criterion"]
                if not validation.is_non_negative_int(criterion) or not 1 <= criterion <= wanted:
                    raise self._bad(name + ".criteria", self._problem(
                        "criterion_unknown", criterion=criterion if isinstance(criterion, int) else "?", block=number))
                if criterion in answered:
                    raise self._bad(name + ".criteria", self._problem("criterion_twice", criterion=criterion, block=number))
                answered.add(criterion)
                if entry["result"] not in CRITERION_RESULTS:
                    raise self._bad(name + ".criteria", self._reason("one_of", values=", ".join(CRITERION_RESULTS)))
                self._text(entry["evidence"], name + ".criteria", limits["evidence_max"])
                if entry["result"] != MET:
                    counts[entry["result"]] += 1
            for criterion in range(1, wanted + 1):
                if criterion not in answered:
                    raise self._bad(name + ".criteria", self._problem("criterion_missing", criterion=criterion, block=number))
            for alert in self._list(run["alerts"], name + ".alerts", 0, limits["alerts_max"]):
                alert = self._only(alert, ALERT_FIELDS, name + ".alerts")
                if alert["level"] not in ALERT_LEVELS:
                    raise self._bad(name + ".alerts", self._reason("one_of", values=", ".join(ALERT_LEVELS)))
                self._text(alert["what"], name + ".alerts", limits["alert_max"])
                counts["high_alerts"] += alert["level"] == ALERT_HIGH
        for index, conflict in enumerate(self._list(report["conflicts"], "conflicts", 0, limits["conflicts_max"])):
            name = "conflicts[{}]".format(index)
            conflict = self._only(conflict, CONFLICT_FIELDS, name)
            # With one run checked there is nothing to conflict with, and this refuses any entry.
            blocks = self._list(conflict["blocks"], name + ".blocks", 2, len(by_block))
            for number in blocks:
                self._block_number(number, name + ".blocks", by_block)
            if len(set(blocks)) != len(blocks):
                raise self._bad(name + ".blocks", self._problem("run_twice", block=blocks[0]))
            self._text(conflict["what"], name + ".what", limits["conflict_max"])
        merged: Set[int] = set()
        for index, entry in enumerate(self._list(report["merge_conflicts"], "merge_conflicts", 0, len(by_block))):
            name = "merge_conflicts[{}]".format(index)
            entry = self._only(entry, MERGE_CONFLICT_FIELDS, name)
            number = self._block_number(entry["block"], name + ".block", by_block)
            if number in merged:
                raise self._bad(name + ".block", self._problem("run_twice", block=number))
            merged.add(number)
            for path in self._list(entry["files"], name + ".files", 0, limits["merge_files_max"]):
                self._text(path, name + ".files", limits["merge_file_max"], single_line=True)
        failed = counts[UNMET] or counts["high_alerts"] or report["conflicts"] or report["merge_conflicts"]
        return {"verdict": FAIL if failed else PASS, "unmet": counts[UNMET], "unverified": counts[UNVERIFIED],
                "high_alerts": counts["high_alerts"], "conflicts": len(report["conflicts"]),
                "merge_conflicts": len(report["merge_conflicts"])}


def plan_check_key(targets: Sequence[Dict[str, Any]]) -> str:
    """Names exactly which commits a check looks at, so the same ones are not checked twice."""
    return sha256_of([[target["block"], target["head_sha"]] for target in targets])


def check_feedback(config: Dict[str, Any], check_job_id: str, report: Dict[str, Any],
                   target: Dict[str, Any]) -> str:
    """What one run is told when the plan's check sends it back, written here from the
    stored findings, or "" when the check found nothing against this run."""
    lines_for = config["research"]["check_feedback_lines"]
    number = target["block"]
    lines: List[str] = []
    for run in report["runs"]:
        if run["block"] != number:
            continue
        for entry in sorted(run["criteria"], key=lambda item: item["criterion"]):
            if entry["result"] == UNMET:
                lines.append(render_template(lines_for["unmet"], {
                    "criterion": target["done_when"][entry["criterion"] - 1], "evidence": entry["evidence"]}))
        lines.extend(render_template(lines_for["alert"], {"what": alert["what"]})
                     for alert in run["alerts"] if alert["level"] == ALERT_HIGH)
    for conflict in report["conflicts"]:
        if number in conflict["blocks"]:
            others = ", ".join(str(other) for other in conflict["blocks"] if other != number)
            lines.append(render_template(lines_for["conflict"], {"blocks": others, "what": conflict["what"]}))
    for entry in report["merge_conflicts"]:
        if entry["block"] == number:
            lines.append(render_template(lines_for["merge"], {
                "files": ", ".join(entry["files"]) or lines_for["no_files"]}))
    if not lines:
        return ""
    return render_template(config["research"]["check_feedback_template"], {
        "check_job": check_job_id, "block": number, "short_sha": target["head_sha"][:12],
        "findings": "\n".join(lines)})
