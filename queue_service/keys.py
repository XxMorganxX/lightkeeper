"""API keys (SPEC, API keys): one role each, stored only as SHA-256, never on a network.

A new key exists in exactly one place in this service: the return value of `create` or `rotate`. It is
never logged, traced or stored. What a key may do is fixed when it is made: to change it, make another.
So the list always says what a key could do for its whole life, and a name in the trace is one holder.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from lightkeeper.common import key_file
from queue_service import modules, trace, validation
from queue_service.errors import ServiceError, render_template
from queue_service.key_watch import KeyWatch
from queue_service.store import Store

APPROVER = "approver"
# Reads everything and adds held jobs, signals and brain dumps. The owner's own command line.
SENDER = "sender"
READER = "reader"
# Software outside Lightkeeper. It has no right of its own: only what `can` lists, for its own things.
SOURCE = "source"
WORKER = "worker"
# Releases a job it decided to run and records its decisions, nothing else that writes.
TRIAGER = "triager"
# Adds research jobs for a watched repo, under a daily cap, and nothing else that writes.
RESEARCHER = "researcher"
# None of these is in config.json: a settings file must not be able to loosen them.
ROLES = (APPROVER, SENDER, READER, SOURCE, WORKER, TRIAGER, RESEARCHER)
READS_ALL = (APPROVER, SENDER, READER)
# What a source key may be given: its tasks, what became of them, brain dumps, news for the scouts.
CAN = ("tasks", "results", "dumps", "signals")
CAN_BY_DEFAULT = ("tasks", "results")
# A reader key reads everything unless it is held to this: outcomes, jobs, results by task, machines and their sign-ins.
# No transcript, no diff, no trace.
READER_CAN = ("results",)
READS_RESULTS = "reader:results"
# Made and replaced from the page. The other roles only on the host, by whoever can open the state folder:
# a stolen approver key can then neither make another nor replace one to lock its owner out.
PAGE_ROLES = (SOURCE, SENDER, READER)
WITH_REPOS = (SOURCE, SENDER, WORKER)
# `jb` starts a job's id and `tasks` is a route. The others are who acts in the trace.
NOT_A_SOURCE = ("jb", "tasks", "scouts", "lightkeeper", "owner", "host", "service", "followups")
# Why a key stopped working, and what its holder is told.
OVER = {"revoked": "key_revoked", "expired": "key_expired", "replaced": "key_replaced"}
DAY = 86400
FIELDS = ("name", "role", "machine", "source", "can", "repos", "tasks_per_day", "expires_at", "note")

@dataclass(frozen=True)
class Caller:
    """Who is making a call, as the key says. `machine` is set only for a worker, because that is what
    makes a job its own; the machine another key lives on is a label, and only the list shows it."""
    name: str
    role: str
    machine: Optional[str] = None
    source: Optional[str] = None
    can: Tuple[str, ...] = ()
    repos: Optional[Tuple[str, ...]] = None
    tasks_per_day: Optional[int] = None

    @property
    def holder(self) -> str:
        """Whose a thing is that this caller saves. Two keys of one source share what they saved. No key's
        name holds a colon, so a source never gets what a key of the same name saved."""
        return "source:" + self.source if self.source else self.name

    def may_use(self, repo: str) -> bool:
        return self.repos is None or repo.lower() in {one.lower() for one in self.repos}


SERVICE_CALLER = Caller("service", "service")
# The command line on the host. Being able to open the state folder is its credential.
HOST = Caller("host", "admin")


def allowed(caller: Caller, roles: Iterable[str]) -> bool:
    """`source:<can>` in a route's roles lets in the source keys that were given that. A reader key that was given
    something may call only that, so `reader` alone does not let it in."""
    given = any("%s:%s" % (caller.role, one) in roles for one in caller.can)
    return given if caller.role == READER and caller.can else given or caller.role in roles


def route_roles() -> Tuple[str, ...]:
    return ROLES + tuple("source:" + one for one in CAN) + (READS_RESULTS,)


def require_repo(caller: Caller, repo: str) -> None:
    if not caller.may_use(repo):
        raise ServiceError(403, "key_repo_not_allowed", {"repo": repo})


def is_source_name(name: Any) -> bool:
    """The part of a ref before the colon, so it can be none that another part of the service uses there."""
    return validation.is_source_id(name) and name not in NOT_A_SOURCE and not any(
        name == module.ref_prefix for module in modules.installed())


def require_day_room(connection: sqlite3.Connection, caller: Caller, now: float) -> None:
    """The most new tasks and brain dumps that a source may send in 24 hours, over all its keys. Asked once the new
    ones are in, inside their transaction: a refusal undoes the whole call."""
    if caller.role == SOURCE and modules.sent_by(connection, caller.source, now - DAY) > caller.tasks_per_day:
        raise ServiceError(409, "source_cap_reached", {"limit": caller.tasks_per_day})


def _sha256(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _dump(value: Optional[Iterable[str]]) -> Optional[str]:
    return None if value is None else json.dumps(list(value))


class KeyRegistry:
    def __init__(self, store: Store, config: Dict[str, Any], clock: Callable[[], float] = time.time) -> None:
        self.store = store
        self.config = config
        self.settings = config["keys"]
        self.clock = clock
        self.watch = KeyWatch(store, config, clock)

    # ------------------------------------------------------------------ what may be asked for

    def _refuse(self, field: str, reason_key: str, **fields: Any) -> ServiceError:
        reason = render_template(self.config["field_reasons"][reason_key], fields)
        return ServiceError(400, "invalid_field", {"field": field, "reason": reason})

    def check(self, spec: Any) -> Dict[str, Any]:
        """The key as it would be made, every field there, or what is wrong with it."""
        if not isinstance(spec, dict):
            raise self._refuse("key", "key_spec")
        limits = self.config["limits"]
        for field in spec:
            if field not in FIELDS:
                raise self._refuse(str(field)[:40], "unknown_field")
        given = {field: spec.get(field) for field in FIELDS}
        role = given["role"]
        if not validation.is_key_name(given["name"], limits["key_name_max"]):
            raise self._refuse("name", "key_name")
        if role not in ROLES:
            raise self._refuse("role", "role", roles=", ".join(ROLES))
        if given["machine"] is None and role == WORKER:
            raise self._refuse("machine", "worker_needs_machine")
        if given["machine"] is not None and not validation.is_machine_name(given["machine"], limits["machine_max"]):
            raise self._refuse("machine", "machine")
        for field in ("source", "can", "tasks_per_day"):
            if given[field] is not None and role != SOURCE and (field, role) != ("can", READER):
                raise self._refuse(field, "only_for_source")
        if role == SOURCE:
            self._check_source(given)
        elif given["can"] is not None:
            given["can"] = self._check_can(given["can"], READER_CAN)
        given["can"] = list(given["can"] or [])
        self._check_repos(given)
        ends = given["expires_at"]
        if ends is not None and (not validation.is_number(ends) or ends <= self.clock()):
            raise self._refuse("expires_at", "later")
        given["note"] = given["note"] or ""
        if not validation.is_single_line_text(given["note"], 0, self.settings["note_max"]):
            raise self._refuse("note", "single_line", min=0, max=self.settings["note_max"])
        return given

    def _check_source(self, given: Dict[str, Any]) -> None:
        if not is_source_name(given["source"]):
            raise self._refuse("source", "source_name")
        given["can"] = self._check_can(list(CAN_BY_DEFAULT) if given["can"] is None else given["can"], CAN)
        cap = given["tasks_per_day"]
        if cap is not None and (type(cap) is not int or not 1 <= cap <= self.settings["tasks_per_day_max"]):
            raise self._refuse("tasks_per_day", "whole_number", min=1, max=self.settings["tasks_per_day_max"])

    def _check_can(self, can: Any, known: Tuple[str, ...]) -> List[str]:
        if (not isinstance(can, list) or not can or not all(isinstance(one, str) and one in known for one in can)
                or len(set(can)) != len(can)):
            raise self._refuse("can", "can", values=", ".join(known))
        return [one for one in known if one in can]

    def _check_repos(self, given: Dict[str, Any]) -> None:
        repos = given["repos"]
        if repos is None:
            return
        if given["role"] not in WITH_REPOS:
            raise self._refuse("repos", "not_for_this_role")
        if not isinstance(repos, list) or not 1 <= len(repos) <= self.settings["repos_max"]:
            raise self._refuse("repos", "list", min=1, max=self.settings["repos_max"])
        if not all(validation.is_repo_slug(repo, self.config["limits"]["repo_max"]) for repo in repos):
            raise self._refuse("repos", "repo")
        if len({repo.lower() for repo in repos}) != len(repos):
            raise self._refuse("repos", "no_repeats")

    def _only_here(self, actor: Caller, role: str) -> None:
        if actor != HOST and role not in PAGE_ROLES:
            raise ServiceError(403, "key_made_on_host", {"role": role})

    def check_new(self, spec: Any, actor: Caller) -> Dict[str, Any]:
        """Everything that would stop this key from being made now."""
        checked = self.check(spec)
        self._only_here(actor, checked["role"])
        with self.store.reading() as connection:
            self._require_free(connection, checked["name"])
        return checked

    def _require_free(self, connection: sqlite3.Connection, name: str) -> None:
        if connection.execute("SELECT 1 FROM api_keys WHERE name = ?", (name,)).fetchone():
            raise ServiceError(400, "key_name_taken", {"name": name})
        live = connection.execute("SELECT COUNT(*) FROM api_keys WHERE revoked_at IS NULL AND (expires_at IS NULL"
                                  " OR expires_at > ?)", (self.clock(),)).fetchone()[0]
        if live >= self.settings["active_max"]:
            raise ServiceError(409, "too_many_keys", {"limit": self.settings["active_max"]})

    def _live(self, connection: sqlite3.Connection, name: str) -> sqlite3.Row:
        row = connection.execute("SELECT * FROM api_keys WHERE name = ?", (name,)).fetchone()
        if row is None:
            raise ServiceError(404, "key_not_found", {"name": name})
        if row["revoked_at"] is not None or (row["expires_at"] is not None and row["expires_at"] <= self.clock()):
            raise ServiceError(409, "key_over", {"name": name})
        return row

    def check_overlap(self, seconds: Any) -> int:
        seconds = self.settings["overlap_seconds_default"] if seconds is None else seconds
        most = self.settings["overlap_seconds_max"]
        if type(seconds) is not int or not 0 <= seconds <= most:
            raise self._refuse("overlap_seconds", "whole_number", min=0, max=most)
        return seconds

    def check_rotate(self, name: str, overlap_seconds: Any, actor: Caller) -> int:
        seconds = self.check_overlap(overlap_seconds)
        with self.store.reading() as connection:
            self._only_here(actor, self._live(connection, name)["role"])
        return seconds

    # ------------------------------------------------------------------ making, replacing, taking away

    def create(self, name: str, role: str, actor: Caller = HOST, **limits: Any) -> str:
        """Answers the new key. `get(name)` says everything else about it."""
        return self.make(dict(limits, name=name, role=role), actor)

    def make(self, spec: Any, actor: Caller = HOST) -> str:
        spec = self.check_new(spec, actor)
        key, now = key_file.new_key(), self.clock()
        with self.store.transaction() as connection:
            self._require_free(connection, spec["name"])  # again: another may have been made since
            connection.execute(
                "INSERT INTO api_keys (name, role, machine, source, can, repos, tasks_per_day, note, created_at,"
                " created_by, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (spec["name"], spec["role"], spec["machine"], spec["source"], _dump(spec["can"]), _dump(spec["repos"]),
                 spec["tasks_per_day"], spec["note"], now, actor.name, spec["expires_at"]))
            connection.execute("INSERT INTO api_key_secrets (sha256, name, made_at) VALUES (?, ?, ?)",
                               (_sha256(key), spec["name"], now))
            self._trace(connection, actor, "key.created", now, spec)
        return key

    def rotate(self, name: str, overlap_seconds: Any = None, actor: Caller = HOST) -> str:
        """Another secret for the same key. The old one works for `overlap_seconds` more, so that nothing
        that holds it is cut off before its file is written."""
        seconds = self.check_overlap(overlap_seconds)
        key, now = key_file.new_key(), self.clock()
        with self.store.transaction() as connection:
            row = self._live(connection, name)
            self._only_here(actor, row["role"])
            # Also those an earlier rotation left: after a leak, 0 seconds must mean every one of them.
            connection.execute("UPDATE api_key_secrets SET ends_at = ? WHERE name = ? AND (ends_at IS NULL OR ends_at > ?)",
                               (now + seconds, name, now + seconds))
            connection.execute("INSERT INTO api_key_secrets (sha256, name, made_at) VALUES (?, ?, ?)", (_sha256(key), name, now))
            self._trace(connection, actor, "key.rotated", now, self._spec(row), old_ends_at=now + seconds)
        return key

    def revoke(self, name: str, actor: Caller = HOST) -> None:
        now = self.clock()
        with self.store.transaction() as connection:
            row = connection.execute("SELECT * FROM api_keys WHERE name = ? AND revoked_at IS NULL", (name,)).fetchone()
            if row is None:
                raise ServiceError(404, "key_not_found", {"name": name})
            if actor != HOST and name == actor.name:
                raise ServiceError(409, "key_in_use_here", {"name": name})
            if actor != HOST and row["role"] == APPROVER and not connection.execute(
                    "SELECT 1 FROM api_keys WHERE role = ? AND name != ? AND revoked_at IS NULL"
                    " AND (expires_at IS NULL OR expires_at > ?)", (APPROVER, name, now)).fetchone():
                raise ServiceError(409, "last_approver_key", {"name": name})
            self._revoke(connection, row, actor, now)

    def _revoke(self, connection: sqlite3.Connection, row: sqlite3.Row, actor: Caller, now: float) -> None:
        connection.execute("UPDATE api_keys SET revoked_at = ?, revoked_by = ? WHERE name = ?", (now, actor.name, row["name"]))
        self._trace(connection, actor, "key.revoked", now, self._spec(row))
        if row["role"] == WORKER and not connection.execute(
                "SELECT 1 FROM api_keys WHERE role = ? AND machine = ? AND revoked_at IS NULL", (WORKER, row["machine"])).fetchone():
            # The machine was let go, so it is no longer one of yours. What it did stays in the trace and with its jobs.
            for table in ("workers", "scout_found", "scout_heads", "preferred_machines"):
                connection.execute("DELETE FROM %s WHERE machine = ?" % table, (row["machine"],))

    # ------------------------------------------------------------------ reading

    @staticmethod
    def _spec(row: sqlite3.Row) -> Dict[str, Any]:
        spec = {field: row[field] for field in FIELDS}
        spec["can"] = json.loads(row["can"])
        spec["repos"] = json.loads(row["repos"]) if row["repos"] else None
        return spec

    def _shown(self, connection: sqlite3.Connection, row: sqlite3.Row) -> Dict[str, Any]:
        now = self.clock()
        made = connection.execute("SELECT made_at, ends_at FROM api_key_secrets WHERE name = ? ORDER BY made_at, rowid",
                                  (row["name"],)).fetchall()
        ends = row["expires_at"]
        state = ("revoked" if row["revoked_at"] is not None else "active" if ends is None
                 else "expired" if ends <= now
                 else "expiring" if ends <= now + self.settings["expiring_days"] * 86400 else "active")
        return dict(self._spec(row), state=state, created_at=row["created_at"], created_by=row["created_by"],
                    last_used_at=row["last_used_at"], rotated_at=made[-1]["made_at"] if len(made) > 1 else None,
                    old_ends_at=made[-2]["ends_at"] if len(made) > 1 else None,
                    revoked_at=row["revoked_at"], revoked_by=row["revoked_by"])

    def list(self) -> List[Dict[str, Any]]:
        with self.store.reading() as connection:
            return [self._shown(connection, row)
                    for row in connection.execute("SELECT * FROM api_keys ORDER BY created_at, rowid").fetchall()]

    def get(self, name: str) -> Dict[str, Any]:
        with self.store.reading() as connection:
            row = connection.execute("SELECT * FROM api_keys WHERE name = ?", (name,)).fetchone()
            if row is None:
                raise ServiceError(404, "key_not_found", {"name": name})
            return self._shown(connection, row)

    # ------------------------------------------------------------------ a call comes in

    def authenticate(self, key: Any) -> Caller:
        """Who holds this key. A holder of an old key is told why it stopped working: it has the key, so
        this tells nobody anything new."""
        now = self.clock()
        row = None
        if key_file.is_key(key):
            with self.store.reading() as connection:
                row = connection.execute("SELECT k.*, s.ends_at FROM api_key_secrets s JOIN api_keys k ON k.name = s.name"
                                         " WHERE s.sha256 = ?", (_sha256(key),)).fetchone()
        if row is None:
            if self.watch.unknown(now):
                raise ServiceError(429, "too_many_failed_keys")
            raise ServiceError(401, "unauthorized")
        why = ("revoked" if row["revoked_at"] is not None
               else "expired" if row["expires_at"] is not None and row["expires_at"] <= now
               else "replaced" if row["ends_at"] is not None and row["ends_at"] <= now else None)
        if why:
            self.watch.refused(row, why, now)
            raise ServiceError(401, OVER[why], {"name": row["name"]})
        spec = self._spec(row)
        cap = spec["tasks_per_day"]
        if row["role"] == SOURCE and cap is None:
            cap = self.settings["source_tasks_per_day"]
        return Caller(row["name"], row["role"], row["machine"] if row["role"] == WORKER else None, row["source"],
                      tuple(spec["can"]), None if spec["repos"] is None else tuple(spec["repos"]), cap)

    def _trace(self, connection: sqlite3.Connection, actor: Caller, kind: str, now: float, spec: Dict[str, Any],
               **more: Any) -> None:
        detail = {("key" if field == "name" else field): spec[field] for field in FIELDS if field != "note"}
        detail.update(more, via="host" if actor == HOST else "page")
        trace.append_event(connection, event_id=trace.new_service_event_id(), ts=now, received_at=now, job_id=None,
                           actor=actor.name, actor_role=actor.role, machine=None, attempt=None, round_number=None,
                           kind=kind, summary=render_template(self.config["event_summaries"][kind], detail), detail=detail)


def live_names_of_source(connection: sqlite3.Connection, source: str, now: float) -> List[str]:
    return [row["name"] for row in connection.execute(
        "SELECT name FROM api_keys WHERE source = ? AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at > ?)"
        " ORDER BY created_at, rowid", (source, now))]


def revoke_of_source(registry: KeyRegistry, connection: sqlite3.Connection, source: str, actor: Caller, now: float) -> List[str]:
    """For the caller that removes a source, inside its own transaction: every key of it ends with it."""
    rows = connection.execute("SELECT * FROM api_keys WHERE source = ? AND revoked_at IS NULL ORDER BY name", (source,)).fetchall()
    for row in rows:
        registry._revoke(connection, row, actor, now)
    return [row["name"] for row in rows]
