"""Trying once more what failed for a passing reason.

Only for calls that can be repeated without harm: a fetch, a push of one exact commit, a pull request
that GitHub refuses to open twice. A refusal is an answer and is never retried.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable, Dict, Optional, Sequence, Tuple, Type

NO_ANSWER = re.compile(
    r"timed out|timeout|could not resolve host|couldn't resolve host|no such host|connection (?:reset|refused|closed|timed)"
    r"|error connecting|failed to connect|unexpected (?:EOF|disconnect)|early EOF|remote end hung up|TLS|SSL_ERROR"
    r"|network is (?:unreachable|down)|temporar(?:y|ily)|HTTP 5\d\d|error: 5\d\d|HTTP 429|rate limit"
    r"|something went wrong|internal server error", re.I)


def is_passing(error: BaseException) -> bool:
    return NO_ANSWER.search(str(error)) is not None


def trying(call: Callable[[], Any], errors: Tuple[Type[BaseException], ...], waits: Sequence[float],
           sleep: Callable[[float], None] = time.sleep, passing: Callable[[BaseException], bool] = is_passing) -> Any:
    """The answer of `call`, tried again after each of `waits` while it fails with a passing error."""
    for seconds in waits:
        try:
            return call()
        except errors as error:
            if not passing(error):
                raise
        sleep(seconds)
    return call()


# What Claude Code's own fields say of a failed turn. Its free text can hold private output, so only
# these known words and a reset time are ever passed on.
_RESET = re.compile(r"\bresets ((?:1[0-2]|[1-9])(?::[0-5][0-9])?[ap]m \([A-Za-z_]{1,24}/[A-Za-z_]{1,32}\))$")
_LIMIT = ("rate_limit_error", "rate_limit")
_LOGIN = ("authentication_error", "permission_error", "authentication_failed", "billing_error")
_SERVER = ("overloaded_error", "api_error", "server_error", "timeout_error")


def why_it_ended(result: Optional[Dict[str, Any]], hook_error: str = "") -> Tuple[Optional[str], Dict[str, Any]]:
    """(the failure note's key, its values) for a turn Claude Code could not finish, or (None, {})."""
    raw = result or {}
    status, kind = raw.get("api_error_status"), raw.get("api_error_type") or hook_error
    if status == 429 or kind in _LIMIT:
        reset = _RESET.search(str(raw.get("result", "")))
        return "usage_limit", {"reset": " (it resets at %s)" % reset[1] if reset else ""}
    if status in (401, 403) or kind in _LOGIN:
        return "login_failed", {}
    if (type(status) is int and status >= 500) or kind in _SERVER:
        return "claude_unavailable", {"status": status if type(status) is int else "no answer"}
    if raw.get("subtype") == "error_max_structured_output_retries":
        return "no_structured_answer", {}
    return None, {}
