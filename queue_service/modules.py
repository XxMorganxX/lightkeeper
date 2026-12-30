"""What a module is, and the list of them (SPEC, The trace).

A module is a folder in queue_service/ that adds one kind of thing to the platform. To add one: write
the folder, build its MODULE, and put it in `installed()`. The rest of the service reads that list and
names no module. `check` keeps each inside its own name; the service does not start when it fails.

`service` is a function because a module's service needs the JobService, which needs this file.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

# (method, path pattern, roles allowed, name of the service's method that answers it)
Route = Tuple[str, str, Tuple[str, ...], str]


class ModuleError(Exception):
    """A module reaches outside its own name. Nothing should start."""


@dataclass(frozen=True)
class Tasks:
    """What the service asks of a module that holds tasks written elsewhere, which can change while a job is under way."""
    # Whether this ref is one of its own.
    owns: Callable[[sqlite3.Connection, str], bool]
    # {"revision": the digest of what a run is given of it, "open": whether it still stands, "changed_at": when its
    # source last changed it or took it back}, or None for no such task.
    revision: Callable[[sqlite3.Connection, str], Optional[Dict[str, Any]]]
    # (connection, jobs, research job, refs): raises ServiceError when a plan's task may not be started as it was read.
    check: Callable[..., None]
    # (connection, jobs, caller, ref, job, now): this job was approved for the task.
    approved: Callable[..., None]
    # (connection, jobs, ref, now): cancels the work for this task that nobody has begun. Its text is not what was approved.
    lapse: Callable[..., None]
    # (connection, jobs, caller, refs, job, now): the owner's word that these are done.
    finished: Callable[..., None]
    # (connection, config, ref): {"title", "repo", "prompt"}, what a run would be given, or None.
    order: Callable[..., Optional[Dict[str, Any]]]
    # The open tasks, as {"repo", "title", "state"}, so that a scout does not propose one again.
    known: Callable[[sqlite3.Connection], List[Dict[str, Any]]]
    # (connection, config, now): what waits on someone, in the shape of `failures`.
    waiting: Callable[..., List[Dict[str, Any]]]
    # (connection, repo, limit): the newest open tasks of one repository, as {"ref", "title", "outcome",
    # "revision"}, for a run to say which of them its work also resolves. None: it lists none.
    open_in: Optional[Callable[[sqlite3.Connection, str, int], List[Dict[str, Any]]]] = None


@dataclass(frozen=True)
class Module:
    name: str                 # its folder; every table, index and trigger starts with this
    path: str                 # every route starts with this
    # Its things are `<ref_prefix>:<ref>`; only it may use the prefix in a job. None when `tasks` says what it owns.
    ref_prefix: Optional[str]
    schema: str
    # The machine of each of its runs under way, once for each run.
    run_machines: Callable[[sqlite3.Connection, float], List[str]]
    # The ref a worker's event is about, when `run_id` is a run of this module held by `machine`.
    run_subject: Callable[[sqlite3.Connection, str, str], Optional[str]]
    # What a trajectory shows of one of its refs: any of links._describe's fields, or None.
    describe: Callable[[sqlite3.Connection, str], Optional[Dict[str, Any]]]
    # The class built on the JobService. It has ROUTES and, for bodies over the usual size,
    # LARGE_BODIES: {method name: the config key that holds the limit}.
    service: Callable[[], Any]
    # A module whose text may enter a job's order names the field a job body carries for it, and answers
    # (the text, what to call once the job has it) from (connection, config, the field's value, the job).
    order_field: Optional[str] = None
    order_part: Optional[Callable[..., Any]] = None
    # The error code while a job must wait for the owner's own press, whatever triage decided, else None.
    holds_job: Optional[Callable[[sqlite3.Connection, Any], Optional[str]]] = None
    # Puts one of its refs back as it was before the owner refused it: (connection, ref, was, now). False
    # when it is no longer refused.
    restore: Optional[Callable[[sqlite3.Connection, str, Optional[str], float], bool]] = None
    # The text the owner judged when they decided on one of its refs, for the decision record.
    decided_text: Optional[Callable[[sqlite3.Connection, str], Optional[Dict[str, Any]]]] = None
    # What of its own it gave up on and the owner has not decided: `words` (a key of config
    # `attention.words`), `ref`, `at`, `title`, `why` and, when there is one, `repo`.
    failures: Optional[Callable[[sqlite3.Connection], List[Dict[str, Any]]]] = None
    tasks: Optional[Tasks] = None
    # How many new things this source (role `source`) sent it since then: (connection, source, since).
    sent_by: Optional[Callable[[sqlite3.Connection, str, float], int]] = None
    # Takes tasks that a run proposes and lists them for the owner: (connection, jobs, job, items, now), each item
    # {"title", "kind", "reason", "evidence"}. Nothing may start by itself from one.
    propose: Optional[Callable[..., None]] = None


def installed() -> Tuple[Module, ...]:
    from queue_service.discussions import MODULE as discussions
    from queue_service.learnings import MODULE as learnings
    from queue_service.task_lake import MODULE as task_lake
    from queue_service.task_sources import MODULE as task_sources
    return (task_lake, discussions, learnings, task_sources)


def runs_on(connection: sqlite3.Connection, machine: str, now: float) -> int:
    return sum(module.run_machines(connection, now).count(machine) for module in installed())


def run_subject(connection: sqlite3.Connection, run_id: Any, machine: Optional[str]) -> Optional[str]:
    if not isinstance(run_id, str) or machine is None:
        return None
    return next((subject for subject in (module.run_subject(connection, run_id, machine) for module in installed())
                 if subject), None)


def order_parts(connection: sqlite3.Connection, config: Dict[str, Any], body: Dict[str, Any], job: Dict[str, Any]
                ) -> Tuple[str, Callable[[str, float], Dict[str, Any]]]:
    """What this body asks modules to add to a job's order: the text, and what to call once the job has it."""
    parts = [module.order_part(connection, config, body[module.order_field], job) for module in installed()
             if module.order_part is not None and body.get(module.order_field) is not None]

    def taken(job_id: str, now: float) -> Dict[str, Any]:
        said: Dict[str, Any] = {}
        for _, done in parts:
            said.update(done(job_id, now))
        return said

    return "".join(text for text, _ in parts), taken


def holds_job(connection: sqlite3.Connection, job: sqlite3.Row) -> Optional[str]:
    return next((code for code in (module.holds_job(connection, job) for module in installed() if module.holds_job)
                 if code), None)


def owner_of(connection: sqlite3.Connection, ref: Any, listed: Optional[Iterable[Module]] = None) -> Optional[Module]:
    """The module this ref belongs to. Case does not make it another one."""
    if not isinstance(ref, str):
        return None
    ref = ref.strip().lower()
    return next((module for module in (installed() if listed is None else listed)
                 if (ref.startswith(module.ref_prefix + ":") if module.ref_prefix else module.tasks.owns(connection, ref))),
                None)


def owns_ref(connection: sqlite3.Connection, task_ref: Any) -> bool:
    """True for a ref only a module may put on a job."""
    return owner_of(connection, task_ref) is not None


def tasks_of(connection: sqlite3.Connection, ref: Any) -> Optional[Tasks]:
    """Who holds the task behind this ref, when it was written elsewhere and can change."""
    module = owner_of(connection, ref)
    return module.tasks if module else None


def with_tasks() -> List[Tasks]:
    return [module.tasks for module in installed() if module.tasks]


def propose(connection: sqlite3.Connection, jobs: Any, job: sqlite3.Row, items: List[Dict[str, Any]], now: float) -> None:
    if items:
        for module in installed():
            if module.propose:
                module.propose(connection, jobs, job, items, now)


def sent_by(connection: sqlite3.Connection, source: str, since: float) -> int:
    return sum(module.sent_by(connection, source, since) for module in installed() if module.sent_by)


def _names(schema: str) -> List[str]:
    with_only_it = sqlite3.connect(":memory:")
    try:
        with_only_it.executescript(schema)
        return [row[0] for row in with_only_it.execute(
            "SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")]
    finally:
        with_only_it.close()


def check(modules: Sequence[Module], known_roles: Iterable[str], core_paths: Iterable[str]) -> None:
    roles, core = set(known_roles), list(core_paths)
    for index, module in enumerate(modules):
        for other in modules[:index]:
            for mine, theirs in ((module.name, other.name), (module.path, other.path), (module.ref_prefix, other.ref_prefix)):
                if mine and theirs and (mine.startswith(theirs) or theirs.startswith(mine)):
                    raise ModuleError("modules %s and %s overlap (%s)" % (module.name, other.name, mine))
        if not module.ref_prefix and not module.tasks:
            raise ModuleError("module %s does not say which refs are its own" % module.name)
        if any(path.startswith(module.path) for path in core):
            raise ModuleError("module %s takes a path the service has" % module.name)
        for name in _names(module.schema):
            if not name.startswith(module.name + "_"):
                raise ModuleError("module %s makes %s, which is not under its name" % (module.name, name))
        seen = set()
        for method, path, allowed, answer in module.service().ROUTES:
            where = "%s %s" % (method, path)
            if not (path == module.path or path.startswith(module.path + "/")):
                raise ModuleError("module %s has a route outside %s: %s" % (module.name, module.path, where))
            if not allowed or not set(allowed) <= roles:
                raise ModuleError("module %s does not say who may call %s" % (module.name, where))
            if where in seen or not callable(getattr(module.service(), answer, None)):
                raise ModuleError("module %s cannot answer %s" % (module.name, where))
            seen.add(where)
