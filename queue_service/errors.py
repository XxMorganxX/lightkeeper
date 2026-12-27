"""The one error type the rules raise. The HTTP layer turns it into a status and a JSON body.

The message text is not built here: `code` keys into `error_messages` in config.json and
`details` fills the template, so every message a caller sees lives in one file.
"""
from __future__ import annotations

from typing import Any, Dict, Optional


class ServiceError(Exception):
    def __init__(self, status: int, code: str, details: Optional[Dict[str, Any]] = None,
                 job: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.details = details or {}
        self.job = job


class _KeepMissing(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def render_template(template: str, fields: Dict[str, Any]) -> str:
    """Fill a config template; a field the caller did not supply stays visible as {name}."""
    return template.format_map(_KeepMissing(fields))


def error_message(config: Dict[str, Any], error: ServiceError) -> str:
    template = config["error_messages"].get(error.code)
    if template is None:
        return error.code.replace("_", " ")
    return render_template(template, error.details)


def bad_field(field: str, reason: str) -> ServiceError:
    return ServiceError(400, "invalid_field", {"field": field, "reason": reason})


def missing_field(field: str) -> ServiceError:
    return ServiceError(400, "missing_field", {"field": field})
