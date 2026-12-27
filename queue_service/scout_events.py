"""What can start a scout besides its clock, and what is already known elsewhere (SPEC, Scouts): new commits,
failed runs and signals in the repos a scout watches,
and the open tasks other lists hold. Every rule here is about when to look. None starts a job."""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from queue_service import modules, validation
from queue_service.research import KIND_CODE
from queue_service.keys import Caller, require_repo

COMMIT, FAILED_RUN, SIGNAL = "commit", "failed_run", "signal"
EVENTS = (COMMIT, FAILED_RUN, SIGNAL)
SECONDS_PER_HOUR = 3600
SECONDS_PER_DAY = 24 * SECONDS_PER_HOUR
LOOKS_READ = 200  # an agent's runs read back to find when it last looked at a repo


class ScoutEvents:
    """Used by Scouts, inside its transactions."""

    def __init__(self, agents: Any) -> None:
        self.agents = agents
        self.jobs = agents.jobs
        self.settings = agents.settings

    # ------------------------------------------------------------------ what comes in

    def store_heads(self, connection: sqlite3.Connection, caller: Caller, heads: Any, now: float) -> None:
        """The default branches a worker sees. The first sight of one is no event; a change is."""
        if heads is None:
            return
        if not isinstance(heads, dict) or len(heads) > self.settings["limits"]["heads_max"]:
            raise self.jobs._bad("heads", "one_of", values="{repo: sha}")
        for repo, sha in heads.items():
            if not validation.is_repo_slug(repo, self.jobs.config["limits"]["repo_max"]):
                raise self.jobs._bad("heads", "repo")
            if not validation.is_head_sha(sha):
                raise self.jobs._bad("heads", "head_sha")
            row = connection.execute("SELECT sha FROM scout_heads WHERE repo = ? AND machine = ?",
                                     (repo.lower(), caller.machine)).fetchone()
            if row is None:
                connection.execute("INSERT INTO scout_heads (repo, machine, sha, changed_at) VALUES (?, ?, ?, NULL)",
                                   (repo.lower(), caller.machine, sha))
            elif row["sha"] != sha:
                connection.execute("UPDATE scout_heads SET sha = ?, changed_at = ? WHERE repo = ? AND machine = ?",
                                   (sha, now, repo.lower(), caller.machine))

    def heads_for(self, connection: sqlite3.Connection, machine: str) -> List[str]:
        """The repos on this machine whose commits a scout waits for. The machine asks after those and no others:
        it may hold hundreds."""
        wanted: Dict[str, str] = {}
        for agent in connection.execute("SELECT * FROM scouts WHERE machine IN (?, '') AND enabled = 1"
                                        " AND removed_at IS NULL ORDER BY id", (machine,)).fetchall():
            definition = json.loads(agent["definition"])
            if definition.get("by_project"):
                wanted.update({place["repo"].lower(): place["repo"] for place in
                               self.agents.projects.places(connection, machine) if COMMIT in place["events"]})
            elif COMMIT in (definition.get("events") or []):
                held = self.agents._held_repos(connection)
                wanted.update({key: repo for key, repo in self.watched(connection, agent["id"]).items() if machine in held[key]})
        return sorted(wanted.values())[: self.settings["limits"]["heads_max"]]

    def signal(self, caller: Caller, body: Any) -> Dict[str, Any]:
        limits = self.settings["limits"]
        given = self.agents._only(body, ("repo", "kind", "note"), "body")
        if not validation.is_repo_slug(given["repo"], self.jobs.config["limits"]["repo_max"]):
            raise self.jobs._bad("repo", "repo")
        require_repo(caller, given["repo"])
        self.agents._line(given["kind"], "kind", limits["signal_kind_max"])
        self.agents._line(given["note"], "note", limits["note_max"])
        now = self.jobs.clock()
        with self.jobs.store.transaction() as connection:
            number = connection.execute(
                "INSERT INTO scout_signals (repo, kind, note, sender, at) VALUES (?, ?, ?, ?, ?)",
                (given["repo"], given["kind"], given["note"], caller.name, now)).lastrowid
            watchers = [agent["name"] for agent in connection.execute(
                "SELECT * FROM scouts WHERE enabled = 1 AND removed_at IS NULL ORDER BY id").fetchall()
                if self._hears(connection, agent, given["repo"].lower())]
            self.agents._record(connection, caller, "scout_signal.received", now,
                                dict(given, id=number, watchers=watchers), where=given["repo"],
                                signal=given["kind"], note=given["note"])
        return {"signal": {"id": number, "watchers": watchers}}

    def known(self, connection: sqlite3.Connection) -> List[Dict[str, Any]]:
        """The open tasks of the connected sources."""
        return [entry for tasks in modules.with_tasks() for entry in tasks.known(connection)]

    # ------------------------------------------------------------------ what is due

    def watched(self, connection: sqlite3.Connection, agent_id: int) -> Dict[str, str]:
        """{lowercased slug: slug} of the repos in the agent's latest survey that a machine holds."""
        row = connection.execute("SELECT survey FROM scout_runs WHERE agent_id = ? AND survey IS NOT NULL"
                                 " ORDER BY requested_at DESC, rowid DESC LIMIT 1", (agent_id,)).fetchone()
        held = self.agents._held_repos(connection)
        return {project["repo"].lower(): project["repo"] for project in (json.loads(row["survey"]) if row else [])
                if project["repo"] and project["repo"].lower() in held}

    def _hears(self, connection: sqlite3.Connection, agent: sqlite3.Row, repo: str) -> bool:
        """Whether a signal in this repo can wake the agent."""
        definition = json.loads(agent["definition"])
        if definition.get("by_project"):
            return any(place["repo"].lower() == repo and SIGNAL in place["events"]
                       for place in self.agents.projects.places(connection))
        return SIGNAL in (definition.get("events") or []) and repo in self.watched(connection, agent["id"])

    def _last_looks(self, connection: sqlite3.Connection, agent: sqlite3.Row) -> Dict[str, Tuple[float, Optional[str]]]:
        """When the agent last went to each repo, whatever became of it, and the commit it read."""
        looks: Dict[str, Tuple[float, Optional[str]]] = {}
        for run in connection.execute("SELECT requested_at, survey, cause, project FROM scout_runs WHERE agent_id = ?"
                                      " ORDER BY requested_at DESC, rowid DESC LIMIT ?", (agent["id"], LOOKS_READ)):
            for project in json.loads(run["survey"] or "[]"):
                if project["chosen"] and project["repo"]:
                    looks.setdefault(project["repo"].lower(), (run["requested_at"], project["sha"]))
            if run["cause"]:
                looks.setdefault(json.loads(run["cause"])["repo"].lower(), (run["requested_at"], None))
            if run["project"]:
                looks.setdefault(run["project"].lower(), (run["requested_at"], None))
        return looks

    def due(self, connection: sqlite3.Connection, agent: sqlite3.Row, last: Optional[sqlite3.Row],
            now: float, place: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        """The oldest event this agent has not looked into yet, or None. With `place`, of that one
        project, which has its own events and its own last run."""
        wanted = place["events"] if place else json.loads(agent["definition"]).get("events") or []
        if not wanted or last is None or last["requested_at"] + self.settings["event_gap_hours"] * SECONDS_PER_HOUR > now:
            return None
        today = connection.execute("SELECT COUNT(*) FROM scout_runs WHERE cause IS NOT NULL AND requested_at > ?",
                                   (now - SECONDS_PER_DAY,)).fetchone()[0]
        if today >= self.settings["event_runs_daily_max"]:
            return None
        looks = self._last_looks(connection, agent)
        found: List[Dict[str, Any]] = []
        watched = {place["repo"].lower(): place["repo"]} if place else self.watched(connection, agent["id"])
        for key, repo in watched.items():
            since, sha = looks.get(key, (agent["added_at"], None))
            if COMMIT in wanted:
                for row in connection.execute("SELECT * FROM scout_heads WHERE repo = ? AND changed_at > ?"
                                              " AND changed_at <= ?",
                                              (key, since, now - self.settings["event_settle_minutes"] * 60)):
                    if row["sha"] != sha:
                        found.append({"kind": COMMIT, "repo": repo, "at": row["changed_at"],
                                      "note": self.settings["commit_note"].format(sha=row["sha"][:12])})
            if FAILED_RUN in wanted:
                for row in connection.execute(
                        "SELECT title, note, updated_at FROM jobs WHERE repo = ? COLLATE NOCASE AND status = 'failed'"
                        " AND COALESCE(kind, ?) = ? AND updated_at > ?", (repo, KIND_CODE, KIND_CODE, since)):
                    found.append({"kind": FAILED_RUN, "repo": repo, "at": row["updated_at"],
                                  "note": self._line("%s: %s" % (row["title"], row["note"] or "no reason given"))})
            if SIGNAL in wanted:
                for row in connection.execute("SELECT * FROM scout_signals WHERE repo = ? COLLATE NOCASE AND at > ?",
                                              (repo, since)):
                    found.append({"kind": SIGNAL, "repo": repo, "at": row["at"],
                                  "note": self._line("%s: %s" % (row["kind"], row["note"]))})
        return min(found, key=lambda event: (event["at"], event["repo"])) if found else None

    def _line(self, text: str) -> str:
        return " ".join(text.split())[: self.settings["limits"]["note_max"]]
