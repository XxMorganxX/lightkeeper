"""The checks every part of the service makes on a body it was sent. Each names the field that is wrong."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from queue_service import validation


class BodyChecks:
    """Mixed into a class that holds `jobs` (a JobService) and `config`."""

    jobs: Any
    config: Dict[str, Any]

    def _only(self, value: Any, fields: Tuple[str, ...], where: str) -> Dict[str, Any]:
        """The object with exactly these fields; an absent one is None."""
        if not isinstance(value, dict) or any(key not in fields for key in value):
            raise self.jobs._bad(where, "one_of", values=", ".join(fields))
        return {field: value.get(field) for field in fields}

    def _line(self, value: Any, where: str, maximum: int, optional: bool = False) -> Optional[str]:
        if value is None and optional:
            return None
        if not validation.is_single_line_text(value, 1, maximum) or not value.strip():
            raise self.jobs._bad(where, "single_line", min=1, max=maximum)
        return value

    def _text(self, value: Any, where: str, maximum: int) -> str:
        if not validation.is_text(value, 1, maximum) or not value.strip():
            raise self.jobs._bad(where, "text_length", min=1, max=maximum)
        return value

    def _whole(self, value: Any, where: str, minimum: int, maximum: int) -> int:
        if not validation.is_non_negative_int(value) or not minimum <= value <= maximum:
            raise self.jobs._bad(where, "whole_number", min=minimum, max=maximum)
        return value

    def _list(self, value: Any, where: str, minimum: int, maximum: int) -> List[Any]:
        if not isinstance(value, list) or not minimum <= len(value) <= maximum:
            raise self.jobs._bad(where, "list", min=minimum, max=maximum)
        return value

    def _one_of(self, value: Any, where: str, values: Any) -> str:
        if not isinstance(value, str) or value not in values:
            raise self.jobs._bad(where, "one_of", values=", ".join(values))
        return value

    def _boolean(self, value: Any, where: str) -> bool:
        if not isinstance(value, bool):
            raise self.jobs._bad(where, "boolean")
        return value

    def _number(self, value: Any, where: str) -> Any:
        if value is not None and not validation.is_non_negative_number(value):
            raise self.jobs._bad(where, "non_negative_number")
        return value

    def _repo(self, value: Any, where: str) -> Optional[str]:
        if value is not None and not validation.is_repo_slug(value, self.config["limits"]["repo_max"]):
            raise self.jobs._bad(where, "repo")
        return value
