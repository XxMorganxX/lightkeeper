"""The project list (SPEC, Scouts): every agentic system and piece of software the
workers find, and where the owner has placed each.

The workers say what exists. Only a press in the app says what is looked at, how often and for what:
a place is standing permission to read a repo and to spend.
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from queue_service.errors import ServiceError
from queue_service.keys import Caller

NOT_PLACED = "not placed"
UNPLACED, OF_A_FOLDER = "unplaced", "folder"  # the runs of no level
SECONDS_PER_HOUR = 3600
FOUND_FIELDS = ("folder", "repo", "name", "about", "kind", "days", "last_commit")
SEEN_FIELDS = ("folder", "repo", "name", "about", "kind")
CHANGE_FIELDS = ("key", "level", "intentions", "kind", "listed")


def project_key(folder: str, repo: Optional[str]) -> str:
    """What tells one project from another on every machine: its repo, else its folder's name."""
    return repo.lower() if repo else re.sub(r"[^a-z0-9]+", "-", folder.lower()).strip("-")


class Projects:
    """Used by Scouts, which owns the runs, and by the routes of the page."""

    def __init__(self, agents: Any) -> None:
        self.agents = agents
        self.jobs = agents.jobs
        self.store = agents.store
        self.settings = agents.settings
        self.levels = {level["key"]: level for level in self.settings["levels"]}
        self.kinds = tuple(kind["key"] for kind in self.settings["project_kinds"])

    # ------------------------------------------------------------------ reading the list

    def _found(self, connection: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
        """What the machines last reported, one entry a project: described as where it was worked on
        last, with the most days any machine counted (each knows the owner by the git name set there)."""
        found: Dict[str, Dict[str, Any]] = {}
        for row in connection.execute("SELECT machine, body FROM scout_found ORDER BY machine"):
            for entry in json.loads(row["body"])["projects"]:
                key = project_key(entry["folder"], entry["repo"])
                if not key:
                    continue
                known = found.get(key)
                newer = known is None or (entry["last_commit"] or 0) > (known["last_commit"] or 0)
                merged = dict(entry if newer else known)
                merged["days"] = max(entry["days"], known["days"] if known else 0)
                merged["found_on"] = sorted(set((known or {}).get("found_on", [])) | {row["machine"]})
                found[key] = merged
        return found

    def _all(self, connection: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
        """Every project by key, the last worked on first. One the owner placed stays when no machine
        finds it any more, as it was seen last."""
        held = self.agents._held_repos(connection)
        rows = {row["key"]: row for row in connection.execute("SELECT * FROM scout_projects")}
        found = self._found(connection)
        for key, row in rows.items():
            if key not in found:
                found[key] = dict(json.loads(row["seen"]), days=0, last_commit=None, found_on=[])
        # Two projects whose READMEs carry one title are told apart by their folders.
        names = [entry["name"].lower() for entry in found.values()]
        for entry in found.values():
            if names.count(entry["name"].lower()) > 1 and entry["folder"].lower() != entry["name"].lower():
                entry["name"] = "%s (%s)" % (entry["name"], entry["folder"])
        projects = {}
        for key, entry in sorted(found.items(), key=lambda pair: (-(pair[1]["last_commit"] or 0), pair[0])):
            row, start = rows.get(key), self.settings["project_starts"].get(key)
            level = row["level"] if row and row["level"] in self.levels else None
            wanted = json.loads(row["intentions"]) if row and row["intentions"] else (start or {}).get("intentions")
            machines = held.get(entry["repo"].lower(), [None])[1:] if entry["repo"] else []
            by_itself = bool(level or machines or entry["days"] >= self.settings["project_days_min"])
            projects[key] = dict(
                entry, key=key, start=start, level=level, machines=machines,
                kind=row["kind"] if row and row["kind"] in self.kinds else entry["kind"],
                listed=by_itself if row is None or row["listed"] is None else bool(row["listed"]),
                intentions=[name for name in self.agents.intentions if name in (wanted or self.agents.intentions)],
                placed_at=row["placed_at"] if row else None)
        return projects

    def scout(self, connection: sqlite3.Connection) -> Optional[sqlite3.Row]:
        """The scout that looks at the placed projects, if the owner has registered one."""
        return next((row for row in connection.execute("SELECT * FROM scouts WHERE removed_at IS NULL ORDER BY id")
                     if json.loads(row["definition"]).get("by_project")), None)

    def _is_on(self, level: Optional[str]) -> bool:
        return level is not None and self.levels[level]["every_hours"] is not None

    def places(self, connection: sqlite3.Connection, machine: Optional[str] = None) -> List[Dict[str, Any]]:
        """The projects that are looked at, those placed most often first. With `machine`, only the
        ones it holds."""
        order = list(self.levels)
        placed = [dict(project, events=self.levels[project["level"]]["events"],
                       every_hours=self.levels[project["level"]]["every_hours"])
                  for project in self._all(connection).values()
                  if project["repo"] and self._is_on(project["level"])
                  and (machine is None or machine in project["machines"])]
        return sorted(placed, key=lambda project: order.index(project["level"]))

    def repos_at(self, connection: sqlite3.Connection, place: str) -> List[str]:
        """The repos of one page of the app: those at a level, or those not placed."""
        return [project["repo"] for project in self._all(connection).values()
                if project["repo"] and (project["level"] or UNPLACED) == place]

    @staticmethod
    def next_look_at(place: Dict[str, Any], last: Optional[sqlite3.Row]) -> float:
        return place["placed_at"] if last is None else last["requested_at"] + place["every_hours"] * SECONDS_PER_HOUR

    def to_look_at(self, connection: sqlite3.Connection, key: Any) -> Tuple[Dict[str, Any], str]:
        """The project of a press, wherever it is placed, and the machine that will do it: of those
        that hold it, the one heard from last."""
        project = self._all(connection).get(key) if isinstance(key, str) else None
        if project is None:
            raise ServiceError(404, "scout_project_not_found")
        if not project["machines"]:
            raise ServiceError(409, "scout_project_not_held", {"name": project["name"]})
        seen = {row["machine"]: row["last_seen"] for row in connection.execute("SELECT machine, last_seen FROM workers")}
        return project, max(project["machines"], key=lambda machine: seen[machine])

    def list(self) -> Dict[str, Any]:
        self.agents._settle(self.jobs.clock())
        with self.store.reading() as connection:
            scout = self.scout(connection)
            looked_at = {place["key"]: place for place in self.places(connection)}
            projects = []
            for key, project in self._all(connection).items():
                last, outcome, waiting = None, None, 0
                if scout and project["repo"]:
                    last = self.agents._last_run(connection, scout["id"], project["repo"])
                    outcome = self.agents._last_outcome(connection, scout["id"], project["repo"])
                    waiting = self.agents._waiting(connection, scout["id"], project["repo"])
                place = looked_at.get(key)
                projects.append(dict(
                    project, waiting=waiting, held_back=waiting >= self.settings["open_tasks_project_max"],
                    last_look=None if last is None else {field: last[field] for field in (
                        "id", "status", "requested_at", "started_at", "ended_at", "machine", "note")},
                    last_outcome=outcome,
                    next_look_at=self.next_look_at(place, last)
                    if place and project["machines"] and scout and scout["enabled"] else None))
            reports = [dict({field: json.loads(row["body"])[field] for field in ("folder", "problem")},
                            machine=row["machine"], seen_at=row["seen_at"])
                       for row in connection.execute("SELECT * FROM scout_found ORDER BY machine")]
            return {"projects": projects, "reports": reports,
                    "levels": self.settings["levels"], "kinds": self.settings["project_kinds"],
                    "scout": {"id": scout["id"], "name": scout["name"], "enabled": bool(scout["enabled"])} if scout else None}

    # ------------------------------------------------------------------ The owner's presses

    def change(self, caller: Caller, body: Any) -> Dict[str, Any]:
        """Place projects, say what is looked for there, correct a kind, or list and unlist. All of
        the changes or none; what a change leaves out stays."""
        agents = self.agents
        given = agents._only(body, ("changes",), "body")
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            known, keys = self._all(connection), []
            for index, value in enumerate(agents._list(given["changes"], "changes", 1, self.settings["limits"]["survey_max"])):
                where = "changes[%d]" % index
                entry = agents._only(value, CHANGE_FIELDS, where)
                project = known.get(entry["key"]) if isinstance(entry["key"], str) else None
                if project is None:
                    raise ServiceError(404, "scout_project_not_found")
                self._change(connection, caller, project, entry, where, now)
                known = self._all(connection)
                keys.append(project["key"])
            return {"projects": [known[key] for key in keys]}

    def _change(self, connection: sqlite3.Connection, caller: Caller, project: Dict[str, Any], entry: Dict[str, Any],
                where: str, now: float) -> None:
        agents, level, kind, listed = self.agents, project["level"], project["kind"], project["listed"]
        wanted = project["intentions"]
        if entry["kind"] is not None:
            kind = agents._one_of(entry["kind"], where + ".kind", self.kinds)
        if entry["listed"] is not None:
            listed = agents._boolean(entry["listed"], where + ".listed")
        if entry["intentions"] is not None:
            chosen = [agents._one_of(name, where + ".intentions", tuple(agents.intentions)) for name in
                      agents._list(entry["intentions"], where + ".intentions", 1, len(agents.intentions))]
            wanted = [name for name in agents.intentions if name in chosen]
        if entry["level"] is not None:
            level = agents._one_of(entry["level"], where + ".level", tuple(self.levels))
            listed = True
        if not listed:
            level = None
        if self._is_on(level) and not project["repo"]:
            raise ServiceError(409, "scout_project_no_repo", {"name": project["name"]})
        # The clock of a project never looked at starts when it is turned on, not at a later move.
        placed_at = project["placed_at"] if self._is_on(project["level"]) else now
        connection.execute(
            "INSERT OR REPLACE INTO scout_projects (key, seen, listed, kind, level, intentions, placed_at, updated_by,"
            " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (project["key"], json.dumps({field: project[field] for field in SEEN_FIELDS}), int(listed), kind, level,
             json.dumps(wanted), placed_at, caller.name, now))
        was = {"level": project["level"], "intentions": project["intentions"], "kind": project["kind"],
               "listed": project["listed"]}
        detail = {"key": project["key"], "level": level, "intentions": wanted, "kind": kind, "listed": listed, "was": was}
        if level != project["level"]:
            agents._record(connection, caller, "scout_project.placed", now, detail, name=project["name"],
                           level=level or NOT_PLACED, was=project["level"] or NOT_PLACED)
        changed = [field for field in ("intentions", "kind", "listed") if detail[field] != was[field]]
        if changed:
            agents._record(connection, caller, "scout_project.changed", now, detail, name=project["name"],
                           what=", ".join(changed))
        if self._is_on(project["level"]) and not self._is_on(level):
            self._cancel(connection, caller, project["repo"], now)

    def _cancel(self, connection: sqlite3.Connection, caller: Caller, repo: str, now: float) -> None:
        scout = self.scout(connection)
        run = self.agents._live_run(connection, scout["id"], repo) if scout else None
        if run is not None:
            self.agents._end(connection, caller, run, "cancelled", None, now)

    # ------------------------------------------------------------------ what the machines find

    def store_found(self, connection: sqlite3.Connection, caller: Caller, found: Any, now: float) -> None:
        """One machine's look through the folder, replaced whole. Not traced: it says what is on a
        disk, every hour, and changes nothing that is looked at."""
        if found is None:
            return
        agents, limits, kept = self.agents, self.settings["limits"], []
        given = agents._only(found, ("folder", "problem", "projects"), "found")
        agents._line(given["folder"], "found.folder", limits["path_max"], optional=True)
        agents._line(given["problem"], "found.problem", limits["note_max"], optional=True)
        for index, value in enumerate(agents._list(given["projects"], "found.projects", 0, limits["survey_max"])):
            where = "found.projects[%d]" % index
            entry = agents._only(value, FOUND_FIELDS, where)
            agents._line(entry["folder"], where + ".folder", limits["project_max"])
            agents._line(entry["name"], where + ".name", limits["project_max"])
            agents._line(entry["about"], where + ".about", limits["about_max"], optional=True)
            agents._repo(entry["repo"], where + ".repo")
            agents._one_of(entry["kind"], where + ".kind", self.kinds)
            agents._whole(entry["days"], where + ".days", 0, 366)
            agents._number(entry["last_commit"], where + ".last_commit")
            kept.append(entry)
        connection.execute("INSERT OR REPLACE INTO scout_found (machine, body, seen_at) VALUES (?, ?, ?)",
                           (caller.machine, json.dumps(dict(given, projects=kept)), now))
