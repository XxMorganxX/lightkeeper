"""The check on one task a source sends. Its text is not trusted, only held to its limits."""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from queue_service import premise as premises, validation
from queue_service.body_checks import BodyChecks
from queue_service.task_sources.schema import TASK_REF

FIELDS = ("ref", "title", "repo", "base_branch", "outcome", "why", "done_when", "evidence", "premise", "actor", "work",
          "blocked", "closed", "purpose", "approved_there", "stage", "kind", "work_category", "project", "idea",
          "priority", "links", "blocked_by", "note_ids", "reading", "url", "updated_at")
ACTORS = ("agent", "owner", "owner_decides", "someone_else")
WORKS = ("code", "other", "unstated")
PURPOSES = ("protect", "requested", "surface", "idea", "own")
TRUSTS = ("owner", "observed", "derived")
IDEA_PARTS = ("insight", "today", "proposed", "first_test")
READING_PARTS = ("title", "kind", "when", "path", "why")
TIME_MAX = 10 ** 11


class TaskShape(BodyChecks):
    """`task()` answers the task with every field in place, or raises the ServiceError `invalid_field`."""

    def __init__(self, jobs: Any) -> None:
        self.jobs = jobs
        self.config = jobs.config
        self.limits = jobs.config["task_sources"]["limits"]

    def ref(self, value: Any) -> str:
        if not isinstance(value, str) or TASK_REF.match(value) is None:
            raise self.jobs._bad("ref", "task_ref")
        return value

    def task(self, given: Dict[str, Any]) -> Dict[str, Any]:
        limits = self.limits
        for field in given:
            if field not in FIELDS:
                raise self.jobs._bad(str(field)[:80], "not_a_task_field")
        broken = next((field for field in FIELDS if not validation.is_unicode(given.get(field))), None)
        if broken:
            raise self.jobs._bad(broken, "broken_character")
        task = {field: given.get(field) for field in FIELDS}
        self.ref(task["ref"])
        self._line(task["title"], "title", limits["title_max"])
        self._repo(task["repo"], "repo")
        if task["base_branch"] is not None and not validation.is_branch_name(task["base_branch"],
                                                                             self.config["limits"]["base_branch_max"]):
            raise self.jobs._bad("base_branch", "branch")
        task["outcome"] = self._prose(task["outcome"], "outcome", limits["outcome_max"])
        task["why"] = self._prose(task["why"], "why", limits["why_max"])
        task["done_when"] = self._lines(task["done_when"], "done_when", limits["done_when_max"], limits["line_max"])
        task["evidence"] = [self._evidence(line) for line in self._optional_list(task["evidence"], "evidence", limits["evidence_max"])]
        if task["premise"] is not None:
            wrong = premises.problem(task["premise"], self.config["premise_limits"])
            if wrong:
                raise self.jobs._bad(wrong, "premise")
        task["actor"] = self._one_of("agent" if task["actor"] is None else task["actor"], "actor", ACTORS)
        task["work"] = self._one_of("code" if task["work"] is None else task["work"], "work", WORKS)
        self._line(task["blocked"], "blocked", limits["line_max"], optional=True)
        task["closed"] = False if task["closed"] is None else self._boolean(task["closed"], "closed")
        if task["purpose"] is not None:
            self._one_of(task["purpose"], "purpose", PURPOSES)
        if task["approved_there"] is not None:
            there = self._only(task["approved_there"], ("by", "at"), "approved_there")
            self._line(there["by"], "approved_there.by", limits["label_max"], optional=True)
            self._time(there["at"], "approved_there.at")
            task["approved_there"] = there
        for field in ("stage", "kind", "work_category"):
            self._line(task[field], field, limits["label_max"], optional=True)
        self._line(task["project"], "project", limits["id_max"], optional=True)
        if task["idea"] is not None:
            idea = self._only(task["idea"], IDEA_PARTS, "idea")
            task["idea"] = {part: self._prose(idea[part], "idea." + part, limits["idea_max"]) for part in IDEA_PARTS}
        if task["priority"] is not None:
            self._whole(task["priority"], "priority", 1, 4)
        for field in ("links", "note_ids"):
            task[field] = self._lines(task[field], field, limits["ids_max"], limits["id_max"])
        task["blocked_by"] = self._optional_list(task["blocked_by"], "blocked_by", limits["ids_max"])
        if not all(isinstance(ref, str) and TASK_REF.match(ref) for ref in task["blocked_by"]):
            raise self.jobs._bad("blocked_by", "task_ref")
        task["reading"] = [self._reading(entry) for entry in self._optional_list(task["reading"], "reading", limits["reading_max"])]
        if task["url"] is not None and not _is_web_address(task["url"], limits["url_max"]):
            raise self.jobs._bad("url", "web_address", max=limits["url_max"])
        self._time(task["updated_at"], "updated_at")
        return task

    def _prose(self, value: Any, where: str, maximum: int) -> str:
        if value is None:
            return ""
        if not validation.is_text(value, 0, maximum):
            raise self.jobs._bad(where, "text_length", min=0, max=maximum)
        return value

    def _optional_list(self, value: Any, where: str, maximum: int) -> List[Any]:
        return [] if value is None else list(self._list(value, where, 0, maximum))

    def _lines(self, value: Any, where: str, most: int, maximum: int) -> List[str]:
        return [self._line(line, where, maximum) for line in self._optional_list(value, where, most)]

    def _evidence(self, line: Any) -> Dict[str, str]:
        given = self._only(line, ("text", "trust"), "evidence")
        self._text(given["text"], "evidence.text", self.limits["line_max"])
        self._one_of(given["trust"], "evidence.trust", TRUSTS)
        return given

    def _reading(self, entry: Any) -> Dict[str, Any]:
        given = self._only(entry, READING_PARTS, "reading")
        for part in ("title", "kind", "path", "why"):
            self._line(given[part], "reading." + part, self.limits["line_max"], optional=part != "title")
        self._time(given["when"], "reading.when")
        return given

    def _time(self, value: Any, where: str) -> Optional[float]:
        if value is not None and not (validation.is_non_negative_number(value) and value <= TIME_MAX):
            raise self.jobs._bad(where, "unix_seconds")
        return value


def _is_web_address(value: Any, maximum: int) -> bool:
    if not validation.is_single_line_text(value, 1, maximum) or any(char.isspace() for char in value):
        return False
    try:
        parts = urlsplit(value)
        return parts.scheme in ("https", "http") and bool(parts.hostname) and "@" not in parts.netloc
    except ValueError:
        return False
