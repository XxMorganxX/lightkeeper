"""The HTTP calls that manage API keys (SPEC, API keys), and the confirmation two of them need.

Making or replacing a key takes two calls: the first says in words what the key will be able to do and
answers a confirmation, the second must be the same request with that confirmation. This stops a slip, a
replay and a page that shows something old. It does not stop somebody who holds the approver key, who can
ask for a confirmation too: what stops them is that no key that decides can be made here (keys.PAGE_ROLES).
"""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from typing import Any, Callable, Dict, List, Tuple

from queue_service.errors import ServiceError, render_template
from queue_service.keys import APPROVER, PAGE_ROLES, READER, ROLES, SOURCE, Caller

KEY = r"/v1/keys/(?P<key_name>[^/]+)"
CONFIRMATION_PREFIX = "kc_"

KEY_ROUTES = [
    ("GET", r"/v1/keys", (APPROVER,), "list_keys"),
    ("POST", r"/v1/keys", (APPROVER,), "create_key"),
    ("POST", r"/v1/keys/confirmations", (APPROVER,), "confirm_key"),
    ("POST", KEY + r"/rotate", (APPROVER,), "rotate_key"),
    # No confirmation: it only takes access away.
    ("POST", KEY + r"/revoke", (APPROVER,), "revoke_key"),
]


def roles_in_words(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    words = config["keys"]["roles"]
    return [dict(words[role], role=role, page=role in PAGE_ROLES) for role in ROLES]


def date_of(seconds: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(seconds))


def in_words(config: Dict[str, Any], spec: Dict[str, Any]) -> List[str]:
    """What the key will be able to do, one sentence each, for whoever confirms it."""
    says = config["keys"]["says"]
    if spec["role"] == SOURCE:
        said = [says[one] for one in spec["can"]] + [says["never"]]
        if {"tasks", "dumps"} & set(spec["can"]):
            count = spec["tasks_per_day"] or config["keys"]["source_tasks_per_day"]
            said.append(render_template(says["tasks_per_day"], {"count": count}))
    elif spec["role"] == READER and spec["can"]:
        said = [says["reader_results"], says["reader_not"]]
    else:
        words = config["keys"]["roles"][spec["role"]]
        said = [text + "." for text in words["can_do"]] + ["Not: " + text[0].lower() + text[1:] + "." for text in words["cannot"]]
    if spec["repos"]:
        said.append(render_template(says["repos"], {"repos": ", ".join(spec["repos"])}))
    elif spec["role"] == SOURCE:
        said.append(says["any_repo"])
    said.append(says["no_end"] if spec["expires_at"] is None
                else render_template(says["ends"], {"date": date_of(spec["expires_at"])}))
    return said


class Confirmations:
    """In memory, a few at most: each is one press on its way."""

    def __init__(self, settings: Dict[str, Any], clock: Callable[[], float]) -> None:
        self.settings, self.clock = settings, clock
        self.lock = threading.Lock()
        self.waiting: Dict[str, Tuple[str, str, float]] = {}

    @staticmethod
    def _digest(what: Dict[str, Any]) -> str:
        return hashlib.sha256(json.dumps(what, sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()

    def give(self, caller: Caller, what: Dict[str, Any]) -> Tuple[str, float]:
        confirmation, ends = CONFIRMATION_PREFIX + secrets.token_hex(32), self.clock() + self.settings["confirm_seconds"]
        with self.lock:
            while len(self.waiting) >= self.settings["confirmations_max"]:
                del self.waiting[next(iter(self.waiting))]
            self.waiting[confirmation] = (caller.name, self._digest(what), ends)
        return confirmation, ends

    def take(self, caller: Caller, what: Dict[str, Any], confirmation: Any) -> None:
        """Used up by being shown, whether or not it fits."""
        with self.lock:
            found = self.waiting.pop(confirmation, None) if isinstance(confirmation, str) else None
        if found is None or found[:2] != (caller.name, self._digest(what)) or found[2] <= self.clock():
            raise ServiceError(409, "key_not_confirmed")


def _only(body: Dict[str, Any], *fields: str) -> None:
    for field in body:
        if field not in fields:
            raise ServiceError(400, "invalid_field", {"field": str(field)[:40], "reason": "is not known here"})


class KeyHandlers:
    """Mixed into QueueApp, which holds `keys` and `confirmations`."""

    def h_list_keys(self, request):
        return 200, {"keys": self.keys.list(), "roles": roles_in_words(self.config),
                     "expiring_days": self.config["keys"]["expiring_days"]}

    def _rotation(self, name, overlap_seconds, caller):
        return {"do": "rotate", "name": name,
                "overlap_seconds": self.keys.check_rotate(name, overlap_seconds, caller)}

    def h_confirm_key(self, request):
        body, says = request.json_body(), self.config["keys"]["says"]
        if body.get("do") == "create":
            _only(body, "do", "key")
            spec = self.keys.check_new(body.get("key"), request.caller)
            what, said = {"do": "create", "key": spec}, in_words(self.config, spec)
        elif body.get("do") == "rotate":
            _only(body, "do", "name", "overlap_seconds")
            what = self._rotation(str(body.get("name")), body.get("overlap_seconds"), request.caller)
            said = [render_template(says["rotate"], what), render_template(
                says["old_ends" if what["overlap_seconds"] else "old_ends_now"], {"seconds": what["overlap_seconds"]})]
        else:
            raise ServiceError(400, "invalid_field", {"field": "do", "reason": "must be create or rotate"})
        confirmation, ends = self.confirmations.give(request.caller, what)
        return 201, {"confirmation": confirmation, "expires_at": ends, "says": said}

    def h_create_key(self, request):
        body = request.json_body()
        _only(body, "key", "confirmation")
        spec = self.keys.check_new(body.get("key"), request.caller)
        self.confirmations.take(request.caller, {"do": "create", "key": spec}, body.get("confirmation"))
        secret = self.keys.make(spec, request.caller)
        return 201, {"key": self.keys.get(spec["name"]), "secret": secret}

    def h_rotate_key(self, request):
        body, name = request.json_body(), request.params["key_name"]
        _only(body, "overlap_seconds", "confirmation")
        what = self._rotation(name, body.get("overlap_seconds"), request.caller)
        self.confirmations.take(request.caller, what, body.get("confirmation"))
        secret = self.keys.rotate(name, what["overlap_seconds"], request.caller)
        key = self.keys.get(name)
        return 200, {"key": key, "secret": secret, "old_ends_at": key["old_ends_at"]}

    def h_revoke_key(self, request):
        _only(request.json_body())
        name = request.params["key_name"]
        self.keys.revoke(name, request.caller)
        return 200, {"key": self.keys.get(name)}
