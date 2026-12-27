"""What a machine says about itself: every Claude login on it with its
health, its Codex login, the versions it runs, and the repos in its code folders with what stops work in
one. Shown on the Machines page and handed to other software as a file.

Only the fields named here are kept, so a worker that sent more (a token, say) could not get it
stored. An unknown field is refused rather than dropped, so the mistake is seen.
"""
from __future__ import annotations

import os
import re
from typing import Any, Callable, Dict, List, Mapping, Optional

from . import validation
from .states import WAYS

STATES = ("ready", "limited", "signed_out", "expired", "error", "unknown")
# Codex's sign-in can also be missing, too old for the model, on an API key, or without its sandbox.
CODEX_STATES = STATES + ("not_installed", "no_subscription", "no_model", "not_confined")
LOGIN_ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}\Z")
CODE_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
LOGIN_TEXTS = ("email", "organization", "plan", "method")
LOGIN_FIELDS = ("id", "runs", "state", "expires_at", "checked_at", "windows") + LOGIN_TEXTS
CODEX_TEXTS = ("email", "plan", "method", "version")
CODEX_FIELDS = ("state", "checked_at", "windows") + CODEX_TEXTS
WINDOW_FIELDS = ("name", "used", "resets_at", "status")
TEXTS = ("claude_version", "os_version")
REPO_FIELDS = ("repo", "path", "ways", "problem")
FIELDS = ("logins", "commit", "dirty", "code", "started_at", "codex", "repo_facts") + TEXTS

Bad = Callable[..., Exception]


def check(body: Dict[str, Any], settings: Mapping[str, Any], bad: Bad) -> Dict[str, Any]:
    """The report with every field present, absent ones as None. `bad(field, reason, **values)`
    makes the error to raise."""
    text_max = settings["text_max"]
    _only(body, FIELDS, "body", bad)
    logins = _list(body.get("logins"), "logins", settings["logins_max"], bad)
    kept: Dict[str, Any] = {"logins": [_login(login, "logins[%d]" % n, settings, bad) for n, login in enumerate(logins)]}
    if len({login["id"] for login in kept["logins"]}) != len(logins):
        raise bad("logins", "login_id")
    for field in TEXTS:
        kept[field] = _text(body.get(field), field, text_max, bad)
    commit = body.get("commit")
    if commit is not None and not validation.is_head_sha(commit):
        raise bad("commit", "head_sha")
    code = body.get("code")
    if code is not None and not (isinstance(code, str) and CODE_PATTERN.match(code)):
        raise bad("code", "sha256")
    kept.update(commit=commit, code=code, dirty=_boolean(body.get("dirty"), "dirty", bad),
                started_at=_number(body.get("started_at"), "started_at", bad),
                # None from an older worker.
                codex=None if body.get("codex") is None else _codex(body["codex"], "codex", settings, bad),
                repo_facts=[_repo(repo, "repo_facts[%d]" % n, settings, bad) for n, repo in enumerate(
                    _list(body.get("repo_facts", []), "repo_facts", settings["repos_max"], bad))])
    return kept


def _repo(value: Any, where: str, settings: Mapping[str, Any], bad: Bad) -> Dict[str, Any]:
    """One repo found on the machine: its folder, what a result in it can become, or why no job runs in it."""
    _only(value, REPO_FIELDS, where, bad)
    if not validation.is_repo_slug(value.get("repo"), settings["text_max"]):
        raise bad(where + ".repo", "repo")
    ways = _list(value.get("ways", []), where + ".ways", len(WAYS), bad)
    if not all(way in WAYS for way in ways):
        raise bad(where + ".ways", "one_of", values=", ".join(WAYS))
    return {"repo": value["repo"], "path": _text(value.get("path"), where + ".path", settings["path_max"], bad),
            "ways": ways, "problem": _text(value.get("problem"), where + ".problem", settings["problem_max"], bad)}


def _login(value: Any, where: str, settings: Mapping[str, Any], bad: Bad) -> Dict[str, Any]:
    _only(value, LOGIN_FIELDS, where, bad)
    if not isinstance(value.get("id"), str) or not LOGIN_ID_PATTERN.match(value["id"]):
        raise bad(where + ".id", "login_id")
    return dict(_health(value, STATES, LOGIN_TEXTS, where, settings, bad), id=value["id"],
                runs=bool(_boolean(value.get("runs"), where + ".runs", bad)),
                expires_at=_number(value.get("expires_at"), where + ".expires_at", bad))


def _codex(value: Any, where: str, settings: Mapping[str, Any], bad: Bad) -> Dict[str, Any]:
    _only(value, CODEX_FIELDS, where, bad)
    return _health(value, CODEX_STATES, CODEX_TEXTS, where, settings, bad)


def _health(value: Dict[str, Any], states: tuple, texts: tuple, where: str, settings: Mapping[str, Any],
            bad: Bad) -> Dict[str, Any]:
    if value.get("state") not in states:
        raise bad(where + ".state", "one_of", values=", ".join(states))
    kept: Dict[str, Any] = {"state": value["state"]}
    for field in texts:
        kept[field] = _text(value.get(field), where + "." + field, settings["text_max"], bad)
    kept["checked_at"] = _number(value.get("checked_at"), where + ".checked_at", bad)
    kept["windows"] = []
    for n, window in enumerate(_list(value.get("windows", []), where + ".windows", settings["windows_max"], bad)):
        place = "%s.windows[%d]" % (where, n)
        _only(window, WINDOW_FIELDS, place, bad)
        name, used = window.get("name"), window.get("used")
        if name is None or used is None:
            raise bad(place, "one_of", values=", ".join(WINDOW_FIELDS))
        kept["windows"].append({"name": _text(name, place + ".name", settings["text_max"], bad),
                                "used": _number(used, place + ".used", bad),
                                "resets_at": _number(window.get("resets_at"), place + ".resets_at", bad),
                                "status": _text(window.get("status"), place + ".status", settings["text_max"], bad)})
    return kept


def _only(values: Any, known: tuple, where: str, bad: Bad) -> None:
    if not isinstance(values, dict) or any(key not in known for key in values):
        # The names allowed, not the one sent: it is the caller's text and may be anything.
        raise bad(where, "one_of", values=", ".join(known))


def _list(value: Any, field: str, maximum: int, bad: Bad) -> List[Any]:
    if not isinstance(value, list) or len(value) > maximum:
        raise bad(field, "list", min=0, max=maximum)
    return value


def _text(value: Any, field: str, text_max: int, bad: Bad) -> Optional[str]:
    if value is not None and not validation.is_single_line_text(value, 1, text_max):
        raise bad(field, "single_line", min=1, max=text_max)
    return value


def _number(value: Any, field: str, bad: Bad) -> Optional[float]:
    if value is not None and (not validation.is_number(value) or value < 0):
        raise bad(field, "non_negative_number")
    return value


def _boolean(value: Any, field: str, bad: Bad) -> Optional[bool]:
    if value is not None and not isinstance(value, bool):
        raise bad(field, "boolean")
    return value


def export_path(settings: Mapping[str, Any], environ: Mapping[str, str]) -> Optional[str]:
    """Where the logins file goes, from the environment. None (unset, empty or relative) means no
    file: an extra copy for another program must not keep the queue from starting."""
    path = os.path.expanduser(environ.get(settings["export_path_env"]) or "")
    return os.path.normpath(path) if os.path.isabs(path) else None


def export_body(workers: List[Dict[str, Any]], settings: Mapping[str, Any], now: float) -> Dict[str, Any]:
    """The logins of every machine that has reported, for other software."""
    return {"contract": settings["export_contract"], "generated_at": now,
            "stale_after_seconds": settings["stale_after_seconds"],
            "machines": [{"machine": worker["machine"], "reported_at": worker["about_at"],
                          "logins": worker["about"]["logins"]} for worker in workers if worker["about"]]}
