"""Checks for every value a caller controls.

These values end up in SQL parameters, file paths (job ids, attempts, rounds) and `gh`
arguments (pull request URLs, commit ids). Each check is deliberately narrower than what
git or GitHub would accept, so nothing can be read as a path segment or a command option.
"""
from __future__ import annotations

import math
import re
from typing import Any, Optional

JOB_ID_PATTERN = re.compile(r"^jb_[0-9a-f]{12}\Z")
REPO_SLUG_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
BRANCH_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*\Z")
MACHINE_NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*\Z")
KEY_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
# The part of a ref before the colon (links.REF), so a task of any source can be named in the trace.
SOURCE_ID_PATTERN = re.compile(r"^[a-z][a-z0-9-]{1,39}\Z")
HEAD_SHA_PATTERN = re.compile(r"^[0-9a-f]{40}\Z")
SESSION_ID_PATTERN = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
PULL_REQUEST_URL_PATTERN = re.compile(
    r"^https://github\.com/(?P<repo>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/(?P<number>[1-9][0-9]{0,9})\Z"
)
EVENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*\Z")
WORKER_EVENT_KIND_PATTERN = re.compile(r"^(session|worker)\.[A-Za-z0-9_]+\Z")
NON_NEGATIVE_INT_TEXT_PATTERN = re.compile(r"^[0-9]{1,9}\Z")
CONTROL_CHARACTERS_PATTERN = re.compile(r"[\x00-\x1f\x7f]")

TOOL_DENIED_KIND = "tool.denied"


def is_job_id(value: Any) -> bool:
    return isinstance(value, str) and JOB_ID_PATTERN.match(value) is not None


def is_repo_slug(value: Any, max_length: int) -> bool:
    if not isinstance(value, str) or len(value) > max_length:
        return False
    if REPO_SLUG_PATTERN.match(value) is None or ".." in value:
        return False
    owner, name = value.split("/")
    for part in (owner, name):
        if part in (".", "..") or part.startswith("-"):
            return False
    return not owner.startswith(".")


def same_repo(first: str, second: str) -> bool:
    # GitHub slugs are case-insensitive; the same repo may be typed in either case.
    return first.lower() == second.lower()


def is_branch_name(value: Any, max_length: int) -> bool:
    if not isinstance(value, str) or len(value) > max_length:
        return False
    if BRANCH_NAME_PATTERN.match(value) is None:
        return False
    if ".." in value or "//" in value or "/." in value or "@{" in value:
        return False
    return not (value.endswith("/") or value.endswith(".") or value.endswith(".lock"))


def is_machine_name(value: Any, max_length: int) -> bool:
    return isinstance(value, str) and len(value) <= max_length and MACHINE_NAME_PATTERN.match(value) is not None


def is_source_id(value: Any) -> bool:
    return isinstance(value, str) and SOURCE_ID_PATTERN.match(value) is not None


def is_key_name(value: Any, max_length: int) -> bool:
    return isinstance(value, str) and len(value) <= max_length and KEY_NAME_PATTERN.match(value) is not None


def is_head_sha(value: Any) -> bool:
    return isinstance(value, str) and HEAD_SHA_PATTERN.match(value) is not None


def is_session_id(value: Any) -> bool:
    return isinstance(value, str) and SESSION_ID_PATTERN.match(value) is not None


def pull_request_repo(url: Any) -> Optional[str]:
    if not isinstance(url, str):
        return None
    match = PULL_REQUEST_URL_PATTERN.match(url)
    return match.group("repo") if match else None


def pr_url_belongs_to_repo(url: Any, repo: str) -> bool:
    url_repo = pull_request_repo(url)
    return url_repo is not None and same_repo(url_repo, repo)


def is_event_id(value: Any, max_length: int) -> bool:
    return isinstance(value, str) and len(value) <= max_length and EVENT_ID_PATTERN.match(value) is not None


def is_worker_event_kind(value: Any, max_length: int) -> bool:
    if not isinstance(value, str) or len(value) > max_length:
        return False
    return value == TOOL_DENIED_KIND or WORKER_EVENT_KIND_PATTERN.match(value) is not None


def parse_non_negative_int(text: Any) -> Optional[int]:
    if not isinstance(text, str) or NON_NEGATIVE_INT_TEXT_PATTERN.match(text) is None:
        return None
    return int(text)


def is_unicode(value: Any) -> bool:
    """JSON can carry half of a surrogate pair, in a string or deep inside a value. Neither SQLite nor a digest can."""
    if isinstance(value, dict):
        return all(is_unicode(key) and is_unicode(one) for key, one in value.items())
    if isinstance(value, list):
        return all(is_unicode(one) for one in value)
    if not isinstance(value, str):
        return True
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def is_text(value: Any, min_length: int, max_length: int) -> bool:
    return isinstance(value, str) and min_length <= len(value) <= max_length and is_unicode(value)


def is_single_line_text(value: Any, min_length: int, max_length: int) -> bool:
    return is_text(value, min_length, max_length) and CONTROL_CHARACTERS_PATTERN.search(value) is None


def is_number(value: Any) -> bool:
    # bool is a subclass of int in Python; true/false are not numbers here.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def is_non_negative_number(value: Any) -> bool:
    return is_number(value) and value >= 0


def is_non_negative_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def is_sha256_hex(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None
