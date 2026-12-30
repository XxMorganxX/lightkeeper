"""Task Lake (SPEC, Task Lake): saving a brain dump, giving its work to a machine, checking what came back,
and the owner's decisions.

The dump is the owner's words as they were taken down; everything after it was written by a
model. So each answer is checked here, each idea must quote the dump, and only an approver's press
turns an idea into a job. A change and its trace event share one transaction, as everywhere.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from queue_service import links, places, validation
from queue_service.body_checks import BodyChecks
from queue_service.task_lake.schema import (NOT_DELETED, REF, REF_PREFIX, RUN_ID, dump_ref, full_text, idea_ref, is_deleted,
                                             last_saved_at, origin, saves_since)
from queue_service.errors import ServiceError, render_template
from queue_service.jobs import QUEUED, JobService
from queue_service.premise import from_evidence
from queue_service.research import KIND_CODE
from queue_service.keys import APPROVER, SERVICE_CALLER, Caller, require_day_room

CHANGE, PROPOSAL, NOTE = "change", "proposal", "note"
KINDS = (CHANGE, PROPOSAL, NOTE)
SORT, RESEARCH, SURVEY = "sort", "research", "survey"
STAGE_OF = {CHANGE: RESEARCH, PROPOSAL: SURVEY}
VOICE, TYPED = "voice", "typed"
# A dump's states, then an idea's.
SAVED, SORTING, SORTED, FAILED = "saved", "sorting", "sorted", "failed"
WAITING, LOOKING, READY, SET_ASIDE, NEEDS_REPO, KEPT = "waiting", "looking", "ready", "set_aside", "needs_repo", "kept"
APPROVED, REJECTED = "approved", "rejected"
REPLACED = "replaced"  # its dump went on, so it was sorted again: on no list, and nothing can be done with it
UNDECIDED = (WAITING, READY, SET_ASIDE, NEEDS_REPO, KEPT, FAILED)
DECIDED = (APPROVED, REJECTED)
RUNNING, DONE = "running", "done"
SIZES = ("small", "medium", "large")
RESEARCH_VERDICTS = (READY, SET_ASIDE, PROPOSAL)
RECOMMENDATIONS = ("pursue", "later", "drop")
DAY = 24 * 3600
HELD, STEP = "held", "step"

SORTED_IDEA = ("title", "kind", "repo", "related", "ask", "said")
RESEARCHED = ("verdict", "reason", "sha", "outcome", "why", "approach", "risk", "size", "done_when", "evidence")
SURVEYED = ("recommendation", "summary", "today", "options", "choice", "size", "risks", "questions", "steps",
            "evidence", "read")
OPTION = ("name", "what", "gains", "costs")
FIRST_STEP = ("title", "repo", "ask")
EVIDENCE = ("path", "line", "quote", "shows")
READ_REPO = ("repo", "sha")
GENERATOR = ("model", "prompt_sha256", "commit")
FINISH = ("outcome", "note", "result", "generator", "session_id", "cost_usd", "duration_ms")


def words_of(text: str) -> str:
    """Words alone, so a quote still counts when only case, spacing or punctuation differ."""
    return " " + " ".join(re.findall(r"\w+", text.lower())) + " "


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, allow_nan=False)


def _one_line(text: str) -> str:
    return " ".join(text.split())


class TaskLake(BodyChecks):
    def __init__(self, jobs: JobService) -> None:
        self.jobs = jobs
        self.store = jobs.store
        self.config = jobs.config
        self.settings = jobs.config["task_lake"]
        self.limits = self.settings["limits"]

    # ------------------------------------------------------------------ helpers

    def _record(self, connection: sqlite3.Connection, caller: Caller, kind: str, subject: str, now: float,
                detail: Optional[Dict[str, Any]] = None, job_id: Optional[str] = None, **fields: Any) -> None:
        self.jobs._record(connection, caller, "task_lake." + kind, None, now, detail=dict(detail or {}, ref=subject),
                          fields=dict(fields, ref=subject.split(":")[1]), subject=subject, job_id=job_id)

    def _held_repos(self, connection: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
        """Each repo a machine says it holds, by lowercased slug: its own spelling and those machines."""
        held: Dict[str, Dict[str, Any]] = {}
        for worker in connection.execute("SELECT machine, repos FROM workers ORDER BY machine"):
            for repo in json.loads(worker["repos"]):
                held.setdefault(repo.lower(), {"repo": repo, "machines": []})["machines"].append(worker["machine"])
        return held

    @staticmethod
    def _open_to(dump: sqlite3.Row, held: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """Of these, the repos this dump's ideas may be placed in by an agent. You may still move an idea anywhere."""
        if dump["repos"] is None:
            return held
        named = {repo.lower() for repo in json.loads(dump["repos"])}
        return {repo: entry for repo, entry in held.items() if repo in named}

    @staticmethod
    def _spelled(held: Dict[str, Dict[str, Any]], repo: Any) -> Optional[str]:
        """The repo as the machines spell it, or None for one that none of them holds."""
        return held.get(repo.strip().lower(), {}).get("repo") if isinstance(repo, str) else None

    @staticmethod
    def _numbered(connection: sqlite3.Connection, sql: str, number: Any, missing: str) -> sqlite3.Row:
        found = validation.parse_non_negative_int(number)
        row = None if found is None else connection.execute(sql, (found,)).fetchone()
        if row is None:
            raise ServiceError(404, missing)
        return row

    @staticmethod
    def _require_kept(connection: sqlite3.Connection, dump_n: int) -> None:
        """Nothing is done with a deleted dump or its ideas before it is restored."""
        if is_deleted(connection, dump_n):
            raise ServiceError(409, "dump_deleted", {"dump": "BD-%d" % dump_n})

    def _idea(self, connection: sqlite3.Connection, number: Any) -> sqlite3.Row:
        idea = self._numbered(connection, "SELECT i.*, d.channel FROM task_lake_ideas i JOIN task_lake_dumps d"
                                          " ON d.n = i.dump_n WHERE i.n = ?", str(number), "idea_not_found")
        self._require_kept(connection, idea["dump_n"])
        return idea

    def _any_dump(self, connection: sqlite3.Connection, number: Any) -> sqlite3.Row:
        return self._numbered(connection, "SELECT * FROM task_lake_dumps WHERE n = ?", str(number), "dump_not_found")

    def _dump(self, connection: sqlite3.Connection, number: Any) -> sqlite3.Row:
        dump = self._any_dump(connection, number)
        self._require_kept(connection, dump["n"])
        return dump

    def _require_state(self, row: sqlite3.Row, allowed: Tuple[str, ...], code: str = "idea_wrong_state") -> None:
        if row["state"] not in allowed:
            raise ServiceError(409, code, {"state": row["state"].replace("_", " ")})

    def _change_idea(self, connection: sqlite3.Connection, n: int, now: float, **changes: Any) -> None:
        changes["changed_at"] = now
        connection.execute("UPDATE task_lake_ideas SET {} WHERE n = ?".format(
            ", ".join(column + " = ?" for column in changes)), list(changes.values()) + [n])

    # ------------------------------------------------------------------ saving a dump

    def save(self, caller: Caller, body: Any) -> Dict[str, Any]:
        body = dict(body) if isinstance(body, dict) else body
        channel = (body.pop("channel", None) if isinstance(body, dict) else None) or TYPED
        given = self._only(body, ("title", "text", "continues"), "body")
        if channel not in (VOICE, TYPED):
            raise self.jobs._bad("channel", "one_of", values=", ".join((VOICE, TYPED)))
        self._line(given["title"], "title", self.limits["dump_title_max"])
        self._text(given["text"], "text", self.limits["text_max"])
        continued = None if given["continues"] is None else self._dump_number(given["continues"])
        digest = hashlib.sha256(given["text"].strip().encode("utf-8")).hexdigest()
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            existing = self._with_words(connection, caller, digest)
            if existing is not None and continued in (None, existing["n"]):
                return {"dump": self._shown_to_saver(connection, existing), "duplicate": True}
            limit = self.settings["dumps_daily_max"]
            if saves_since(connection, now - DAY) >= limit:
                raise ServiceError(409, "dump_cap_reached", {"limit": limit})
            if continued is not None:
                return self._continue(connection, caller, continued, given["text"], digest, channel, now)
            n = connection.execute(
                "INSERT INTO task_lake_dumps (title, text, sha256, channel, saved_by, saved_at, state, repos)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (given["title"].strip(), given["text"], digest, channel, caller.holder, now, SAVED,
                 self._repos_of(caller))).lastrowid
            require_day_room(connection, caller, now)
            self._record(connection, caller, "saved", dump_ref(n), now,
                         {"channel": channel, "sha256": digest, "characters": len(given["text"])},
                         channel=channel, title=given["title"].strip())
            return {"dump": self._shown_to_saver(connection, self._dump(connection, n)), "duplicate": False}

    def _dump_number(self, ref: Any) -> int:
        match = REF.match("%s:%s" % (REF_PREFIX, ref)) if isinstance(ref, str) else None
        if match is None or match.group(1) != "BD":
            raise self.jobs._bad("continues", "dump_ref")
        return int(match.group(2))

    @staticmethod
    def _with_words(connection: sqlite3.Connection, caller: Caller, digest: str) -> Optional[sqlite3.Row]:
        """The caller's dump that holds these words already, as its first ones or as added ones."""
        return connection.execute(
            "SELECT * FROM task_lake_dumps WHERE saved_by = ? AND n " + NOT_DELETED + " AND (sha256 = ? OR n IN"
            " (SELECT dump_n FROM task_lake_additions WHERE sha256 = ?)) ORDER BY n DESC LIMIT 1",
            (caller.holder, digest, digest)).fetchone()

    def _continue(self, connection: sqlite3.Connection, caller: Caller, number: int, text: str, digest: str, channel: str,
                  now: float) -> Dict[str, Any]:
        """More of the same conversation. All of it is sorted again, because what came later may change what the first
        words meant. What the owner decided stays, with the first steps of an approved proposal; the rest is replaced."""
        dump = self._any_dump(connection, number)
        if dump["saved_by"] != caller.holder:
            raise ServiceError(404, "dump_not_found")
        self._require_kept(connection, number)
        if dump["repos"] != self._repos_of(caller):  # its words would lead where this key may not
            raise ServiceError(409, "dump_other_repos")
        if len(full_text(connection, dump)) + len(text) > self.limits["text_max"]:
            raise ServiceError(409, "dump_too_long", {"limit": self.limits["text_max"]})
        stale = [row["n"] for row in connection.execute(
            "SELECT n FROM task_lake_ideas WHERE dump_n = ? AND parent_n IS NULL AND state NOT IN (?, ?, ?)",
            (number, REPLACED) + DECIDED)]
        stopped = self._stop_runs(connection, number, now, self.settings["continued_note"], [None] + stale)
        for idea_n in stale:
            self._change_idea(connection, idea_n, now, state=REPLACED)
        connection.execute("INSERT INTO task_lake_additions (dump_n, text, sha256, channel, saved_by, saved_at)"
                           " VALUES (?, ?, ?, ?, ?, ?)", (number, text, digest, channel, caller.holder, now))
        connection.execute("UPDATE task_lake_dumps SET state = ?, tries = 0, note = NULL, summary = NULL WHERE n = ?",
                           (SAVED, number))
        require_day_room(connection, caller, now)
        self._record(connection, caller, "continued", dump_ref(number), now,
                     {"channel": channel, "sha256": digest, "characters": len(text), "stopped_runs": stopped,
                      "replaced": ["VI-%d" % idea_n for idea_n in stale]}, title=dump["title"])
        return {"dump": self._shown_to_saver(connection, self._dump(connection, number)), "duplicate": False}

    @staticmethod
    def _repos_of(caller: Caller) -> Optional[str]:
        return None if caller.repos is None else json.dumps(sorted(caller.repos))

    def _shown_to_saver(self, connection: sqlite3.Connection, dump: sqlite3.Row) -> Dict[str, Any]:
        """What the caller that saved it may read back: titles and states, no text and no findings."""
        ideas = connection.execute("SELECT i.*, j.status AS job_status FROM task_lake_ideas i LEFT JOIN jobs j"
                                   " ON j.id = i.job_id WHERE i.dump_n = ? AND i.state <> ? ORDER BY i.n", (dump["n"], REPLACED))
        return {"ref": "BD-%d" % dump["n"], "title": dump["title"], "state": dump["state"], "saved_at": dump["saved_at"],
                "last_saved_at": last_saved_at(connection, dump),
                "ideas": [{"ref": "VI-%d" % idea["n"], "title": idea["title"], "kind": idea["kind"],
                           "state": idea["state"], "job_status": idea["job_status"]} for idea in ideas]}

    def mine(self, caller: Caller) -> Dict[str, Any]:
        with self.store.reading() as connection:
            rows = connection.execute("SELECT * FROM task_lake_dumps WHERE saved_by = ? AND n " + NOT_DELETED + " ORDER BY n DESC LIMIT ?",
                                      (caller.holder, self.settings["mine_shown"])).fetchall()
            return {"dumps": [self._shown_to_saver(connection, row) for row in rows]}

    # ------------------------------------------------------------------ deleting a dump, and having it back

    def delete(self, caller: Caller, number: Any) -> Dict[str, Any]:
        """Off every list, with the ideas nobody decided on, and no more work goes into it. The owner may delete any;
        whoever saved one may take back that one. A job that an approved idea started goes on."""
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            dump = self._any_dump(connection, number)
            if caller.role != APPROVER and dump["saved_by"] != caller.holder:
                raise ServiceError(404, "dump_not_found")  # the same words as for none, so that a key learns nothing
            answer = {"deleted": {"ref": "BD-%d" % dump["n"], "title": dump["title"]}}
            if is_deleted(connection, dump["n"]):
                return answer
            stopped = self._stop_runs(connection, dump["n"], now, self.settings["deleted_note"])
            connection.execute("INSERT INTO task_lake_deleted (dump_n, deleted_at, deleted_by) VALUES (?, ?, ?)",
                               (dump["n"], now, caller.holder))
            self._record(connection, caller, "deleted", dump_ref(dump["n"]), now,
                         {"title": dump["title"], "stopped_runs": stopped}, title=dump["title"])
            return answer

    def _stop_runs(self, connection: sqlite3.Connection, dump_n: int, now: float, note: str,
                   ideas: Optional[List[Optional[int]]] = None) -> List[str]:
        """Ends what is under way for it, or only for these ideas, where None is the sorting. That was no
        failed try, so a restored one has as many left as before."""
        runs = connection.execute("SELECT * FROM task_lake_runs WHERE dump_n = ? AND state = ?", (dump_n, RUNNING)).fetchall()
        runs = [run for run in runs if ideas is None or run["idea_n"] in ideas]
        for run in runs:
            self._end_run(connection, run, FAILED, now, note=note)
            if run["idea_n"]:
                connection.execute("UPDATE task_lake_ideas SET state = ?, tries = tries - 1, changed_at = ?"
                                   " WHERE n = ? AND state = ?", (WAITING, now, run["idea_n"], LOOKING))
            else:
                connection.execute("UPDATE task_lake_dumps SET state = ?, tries = tries - 1 WHERE n = ? AND state = ?",
                                   (SAVED, dump_n, SORTING))
        return [run["id"] for run in runs]

    def restore(self, caller: Caller, number: Any) -> Dict[str, Any]:
        """Back as it was, with its ideas. It starts no code: they wait for their own yes, as before."""
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            dump = self._any_dump(connection, number)
            if connection.execute("DELETE FROM task_lake_deleted WHERE dump_n = ?", (dump["n"],)).rowcount:
                self._record(connection, caller, "restored", dump_ref(dump["n"]), now, {"title": dump["title"]},
                             title=dump["title"])
            return {"dump": self._shown_to_saver(connection, dump)}

    # ------------------------------------------------------------------ giving out a run

    def _failed_try(self, connection: sqlite3.Connection, caller: Caller, run: sqlite3.Row, note: str, now: float,
                    **stored: Any) -> None:
        self._end_run(connection, run, FAILED, now, note=note, **stored)
        subject = idea_ref(run["idea_n"]) if run["idea_n"] else dump_ref(run["dump_n"])
        if run["idea_n"]:
            idea = self._idea(connection, run["idea_n"])
            if idea["state"] == LOOKING:
                over = idea["tries"] >= self.settings["tries_max"]
                self._change_idea(connection, idea["n"], now, state=FAILED if over else WAITING, note=note)
        else:
            dump = self._dump(connection, run["dump_n"])
            if dump["state"] == SORTING:
                over = dump["tries"] >= self.settings["tries_max"]
                connection.execute("UPDATE task_lake_dumps SET state = ?, note = ? WHERE n = ?",
                                   (FAILED if over else SAVED, note, dump["n"]))
        self._record(connection, caller, "run_failed", subject, now, {"run_id": run["id"], "note": note},
                     stage=run["stage"], note=note)

    def _end_run(self, connection: sqlite3.Connection, run: sqlite3.Row, state: str, now: float, **stored: Any) -> None:
        stored.update(state=state, ended_at=now, lease_until=None)
        connection.execute("UPDATE task_lake_runs SET {} WHERE id = ?".format(
            ", ".join(column + " = ?" for column in stored)), list(stored.values()) + [run["id"]])

    def _settle(self, connection: sqlite3.Connection, now: float) -> None:
        for run in connection.execute("SELECT * FROM task_lake_runs WHERE state = ? AND lease_until < ?",
                                      (RUNNING, now)).fetchall():
            self._failed_try(connection, SERVICE_CALLER, run, self.settings["lease_note"], now)

    def _next(self, connection: sqlite3.Connection, machine: str, held: Dict[str, Dict[str, Any]]
              ) -> Optional[Tuple[str, sqlite3.Row, Optional[sqlite3.Row]]]:
        """(stage, dump, idea): the oldest dump to sort, else the oldest idea this machine can look at."""
        dump = connection.execute("SELECT * FROM task_lake_dumps WHERE state = ? AND n " + NOT_DELETED + " ORDER BY n LIMIT 1",
                                  (SAVED,)).fetchone()
        if dump is not None:
            return SORT, dump, None
        for idea in connection.execute("SELECT * FROM task_lake_ideas WHERE state = ? AND dump_n " + NOT_DELETED
                                       + " ORDER BY n", (WAITING,)):
            if idea["repo"] is None or machine in held.get(idea["repo"].lower(), {}).get("machines", []):
                return STAGE_OF[idea["kind"]], self._dump(connection, idea["dump_n"]), idea
        return None

    def claim(self, caller: Caller) -> Dict[str, Any]:
        now = self.jobs.clock()
        machine = caller.machine
        with self.store.transaction() as connection:
            self._settle(connection, now)
            may_claim = places.of(connection, machine, now).may_claim
            spent = connection.execute("SELECT COUNT(*) FROM task_lake_runs WHERE started_at > ?",
                                       (now - DAY,)).fetchone()[0] >= self.settings["runs_daily_max"]
            held = self._held_repos(connection)
            work = None if spent or not may_claim else self._next(connection, machine, held)
            if work is None:
                return {"run": None}
            stage, dump, idea = work
            run_id = "br_" + secrets.token_hex(6)
            connection.execute("INSERT INTO task_lake_runs (id, stage, dump_n, idea_n, machine, state, started_at,"
                               " lease_until) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                               (run_id, stage, dump["n"], idea["n"] if idea else None, machine, RUNNING, now,
                                now + self.settings["lease_seconds"]))
            run = {"id": run_id, "stage": stage, "model": self.settings["models"][stage],
                   "dump": {"ref": "BD-%d" % dump["n"], "title": dump["title"]},
                   "repos": sorted(entry["repo"] for entry in self._open_to(dump, held).values())}
            if idea is None:
                connection.execute("UPDATE task_lake_dumps SET state = ?, tries = tries + 1 WHERE n = ?",
                                   (SORTING, dump["n"]))
                run["dump"]["text"] = full_text(connection, dump)
                run["dump"]["decided"] = self._decided_in(connection, dump["n"])
                subject = dump_ref(dump["n"])
            else:
                self._change_idea(connection, idea["n"], now, state=LOOKING, tries=idea["tries"] + 1, note=None)
                run["idea"] = {"ref": "VI-%d" % idea["n"], "title": idea["title"], "ask": idea["ask"],
                               "said": json.loads(idea["said"]), "repo": idea["repo"],
                               "related": json.loads(idea["related"])}
                run["known"] = self._known(connection, idea["repo"], now)
                subject = idea_ref(idea["n"])
            self._record(connection, caller, "run_started", subject, now,
                         {"run_id": run_id, "stage": stage, "model": run["model"]}, on_machine=machine)
            return {"run": run}

    @staticmethod
    def _decided_in(connection: sqlite3.Connection, dump_n: int) -> List[Dict[str, str]]:
        """What the owner decided on before the dump went on: the sorter must not find it a second time."""
        rows = connection.execute("SELECT title, state FROM task_lake_ideas WHERE dump_n = ? AND state IN (?, ?) ORDER BY n",
                                  (dump_n,) + DECIDED)
        return [{"title": row["title"], "state": row["state"]} for row in rows]

    def _known(self, connection: sqlite3.Connection, repo: Optional[str], now: float) -> List[Dict[str, str]]:
        """What was asked for in this repo lately, so research can say an idea is already on its way."""
        if repo is None:
            return []
        rows = connection.execute("SELECT title, status FROM jobs WHERE repo = ? COLLATE NOCASE AND created_at > ?"
                                  " AND COALESCE(kind, ?) = ? ORDER BY created_at DESC LIMIT ?",
                                  (repo, now - self.settings["repo_jobs_days"] * DAY, KIND_CODE, KIND_CODE,
                                   self.settings["repo_jobs_shown"]))
        return [{"title": row["title"], "state": row["status"]} for row in rows]

    def _own_run(self, connection: sqlite3.Connection, caller: Caller, run_id: Any, live: bool = True) -> sqlite3.Row:
        run = connection.execute("SELECT * FROM task_lake_runs WHERE id = ?", (run_id,)).fetchone() \
            if isinstance(run_id, str) and RUN_ID.match(run_id) else None
        if run is None:
            raise ServiceError(404, "dump_run_not_found")
        if run["machine"] != caller.machine:
            raise ServiceError(403, "not_dump_run_owner")
        if live and run["state"] != RUNNING:
            raise ServiceError(409, "dump_run_over", {"state": run["state"]})
        return run

    def renew(self, caller: Caller, run_id: Any) -> Dict[str, Any]:
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            self._settle(connection, now)
            # Committed even when this run turns out to be the one that was settled.
            run = connection.execute("SELECT * FROM task_lake_runs WHERE id = ?", (run_id,)).fetchone()
            if run is not None and run["machine"] == caller.machine and run["state"] == RUNNING:
                until = now + self.settings["lease_seconds"]
                connection.execute("UPDATE task_lake_runs SET lease_until = ? WHERE id = ?", (until, run["id"]))
                return {"lease_until": until}
        with self.store.reading() as connection:
            self._own_run(connection, caller, run_id)
        raise ServiceError(409, "dump_run_over", {"state": FAILED})

    # ------------------------------------------------------------------ what a run answers

    def finish(self, caller: Caller, run_id: Any, body: Any) -> Dict[str, Any]:
        given = self._only(body, FINISH, "body")
        self._one_of(given["outcome"], "outcome", (DONE, FAILED))
        self._line(given["note"], "note", self.limits["note_max"], optional=given["outcome"] == DONE)
        stored = self._run_facts(given)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            run = self._own_run(connection, caller, run_id)
            if json.loads(stored["generator"] or "{}").get("model", self.settings["models"][run["stage"]]) \
                    != self.settings["models"][run["stage"]]:
                raise self.jobs._bad("generator.model", "model")
            if given["outcome"] == FAILED:
                self._failed_try(connection, caller, run, given["note"], now, **stored)
                return {"made": [], "refused": []}
            answer = {SORT: self._sorted, RESEARCH: self._researched, SURVEY: self._surveyed}[run["stage"]](
                connection, given["result"], self._open_to(self._dump(connection, run["dump_n"]), self._held_repos(connection)))
            self._end_run(connection, run, DONE, now, result=_canonical(answer), **stored)
            if run["stage"] == SORT:
                made, refused = self._keep_ideas(connection, caller, run, answer, now)
                connection.execute("UPDATE task_lake_runs SET refused = ? WHERE id = ?", (_canonical(refused), run["id"]))
                return {"made": made, "refused": refused}
            self._keep_look(connection, caller, run, answer, now)
            return {"made": [], "refused": []}

    def _run_facts(self, given: Dict[str, Any]) -> Dict[str, Any]:
        """Which prompt, model and commit answered, and what it cost."""
        generator = given["generator"]
        if generator is not None:
            generator = self._only(generator, GENERATOR, "generator")
            self._line(generator["model"], "generator.model", self.limits["model_max"])
            if not validation.is_sha256_hex(generator["prompt_sha256"]):
                raise self.jobs._bad("generator.prompt_sha256", "sha256")
            if generator["commit"] is not None and not validation.is_head_sha(generator["commit"]):
                raise self.jobs._bad("generator.commit", "head_sha")
        if given["session_id"] is not None and not validation.is_session_id(given["session_id"]):
            raise self.jobs._bad("session_id", "session_id")
        return {"generator": None if generator is None else _canonical(generator), "session_id": given["session_id"],
                "cost_usd": self._number(given["cost_usd"], "cost_usd"),
                "duration_ms": self._number(given["duration_ms"], "duration_ms")}

    def _sorted(self, connection: sqlite3.Connection, value: Any, held: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        answer = self._only(value, ("summary", "ideas"), "result")
        self._text(answer["summary"], "result.summary", self.limits["prose_max"])
        ideas = []
        for index, entry in enumerate(self._list(answer["ideas"], "result.ideas", 0, self.limits["ideas_max"])):
            where = "result.ideas[%d]" % index
            idea = self._only(entry, SORTED_IDEA, where)
            self._line(idea["title"], where + ".title", self.limits["title_max"])
            self._one_of(idea["kind"], where + ".kind", KINDS)
            self._text(idea["ask"], where + ".ask", self.limits["ask_max"])
            for quote in self._list(idea["said"], where + ".said", 0, self.limits["said_max"]):
                self._text(quote, where + ".said", self.limits["said_item_max"])
            self._repo(idea["repo"], where + ".repo")
            for repo in self._list(idea["related"] or [], where + ".related", 0, self.limits["related_max"]):
                self._repo(repo, where + ".related")
            # A repo no machine holds is no place to work: the idea asks the owner instead of guessing.
            idea["repo"] = self._spelled(held, idea["repo"])
            related = [self._spelled(held, repo) for repo in idea["related"] or []]
            idea["related"] = sorted({repo for repo in related if repo and repo != idea["repo"]})
            ideas.append(idea)
        return {"summary": answer["summary"], "ideas": ideas}

    def _keep_ideas(self, connection: sqlite3.Connection, caller: Caller, run: sqlite3.Row, answer: Dict[str, Any],
                    now: float) -> Tuple[List[str], List[Dict[str, str]]]:
        dump = self._dump(connection, run["dump_n"])
        said = words_of(dump["title"] + "\n" + full_text(connection, dump))
        titles = {words_of(idea["title"]) for idea in self._decided_in(connection, dump["n"])}
        made, refused = [], []
        for idea in answer["ideas"]:
            quotes = [quote for quote in idea["said"] if words_of(quote) in said
                      and len(words_of(quote).split()) >= self.limits["said_words_min"]]
            reason = "not_said" if not quotes else "same_title" if words_of(idea["title"]) in titles else None
            if reason:
                refused.append({"title": idea["title"], "reason": self.settings["refusals"][reason]})
                continue
            titles.add(words_of(idea["title"]))
            made.append(self._new_idea(connection, caller, dump, now, dict(idea, said=quotes), None))
        connection.execute("UPDATE task_lake_dumps SET state = ?, summary = ?, note = NULL WHERE n = ?",
                           (SORTED, answer["summary"], dump["n"]))
        self._record(connection, caller, "sorted", dump_ref(dump["n"]), now,
                     {"run_id": run["id"], "ideas": made, "refused": refused}, count=len(made))
        return made, refused

    @staticmethod
    def _first_state(kind: str, repo: Optional[str]) -> str:
        return KEPT if kind == NOTE else NEEDS_REPO if kind == CHANGE and repo is None else WAITING

    def _new_idea(self, connection: sqlite3.Connection, caller: Caller, dump: sqlite3.Row, now: float,
                  idea: Dict[str, Any], parent: Optional[int]) -> str:
        kind, repo = idea["kind"], idea["repo"]
        n = connection.execute(
            "INSERT INTO task_lake_ideas (dump_n, parent_n, title, ask, said, related, kind, repo, first_kind,"
            " first_repo, state, created_at, changed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (dump["n"], parent, _one_line(idea["title"]), idea["ask"], json.dumps(idea["said"]),
             json.dumps(idea["related"]), kind, repo, kind, repo, self._first_state(kind, repo), now, now)).lastrowid
        links.add(connection, now, idea_ref(parent) if parent else dump_ref(dump["n"]), idea_ref(n),
                  STEP if parent else HELD)
        self._record(connection, caller, "idea_found", idea_ref(n), now,
                     {"dump": dump_ref(dump["n"]), "parent": idea_ref(parent) if parent else None, "kind": kind,
                      "repo": repo, "title": _one_line(idea["title"])},
                     dump="BD-%d" % dump["n"], kind_words="%s, %s" % (kind, repo or "no repo"))
        return "VI-%d" % n

    def _evidence(self, value: Any, where: str) -> List[Dict[str, Any]]:
        kept = []
        for entry in self._list(value, where, 0, self.limits["evidence_max"]):
            entry = self._only(entry, EVIDENCE, where)
            self._line(entry["path"], where + ".path", self.limits["path_max"])
            self._whole(entry["line"], where + ".line", 1, 10 ** 9)
            self._text(entry["quote"], where + ".quote", self.limits["quote_max"])
            self._text(entry["shows"], where + ".shows", self.limits["shows_max"])
            kept.append(entry)
        return kept

    def _texts(self, value: Any, where: str, minimum: int, maximum: int, item_max: int) -> List[str]:
        return [self._text(item, where, item_max) for item in self._list(value, where, minimum, maximum)]

    def _researched(self, connection: sqlite3.Connection, value: Any, held: Dict[str, Any]) -> Dict[str, Any]:
        answer = self._only(value, RESEARCHED, "result")
        self._one_of(answer["verdict"], "result.verdict", RESEARCH_VERDICTS)
        self._text(answer["reason"], "result.reason", self.limits["prose_max"])
        if not validation.is_head_sha(answer["sha"]):
            raise self.jobs._bad("result.sha", "head_sha")
        answer["evidence"] = self._evidence(answer["evidence"] or [], "result.evidence")
        if answer["verdict"] != READY:
            return {key: answer[key] for key in ("verdict", "reason", "sha", "evidence")}
        for field in ("outcome", "why", "approach"):
            self._text(answer[field], "result." + field, self.limits["prose_max"])
        self._text(answer["risk"], "result.risk", self.limits["short_max"])
        self._one_of(answer["size"], "result.size", SIZES)
        self._texts(answer["done_when"], "result.done_when", 1, self.limits["done_when_max"],
                    self.limits["done_when_item_max"])
        return answer

    def _surveyed(self, connection: sqlite3.Connection, value: Any, held: Dict[str, Any]) -> Dict[str, Any]:
        answer = self._only(value, SURVEYED, "result")
        self._one_of(answer["recommendation"], "result.recommendation", RECOMMENDATIONS)
        for field in ("summary", "today", "choice"):
            self._text(answer[field], "result." + field, self.limits["prose_max"])
        self._one_of(answer["size"], "result.size", SIZES)
        for index, option in enumerate(self._list(answer["options"], "result.options", 0, self.limits["options_max"])):
            where = "result.options[%d]" % index
            self._only(option, OPTION, where)
            self._line(option.get("name"), where + ".name", self.limits["title_max"])
            for field in OPTION[1:]:
                self._text(option.get(field), where + "." + field, self.limits["short_max"])
        for field in ("risks", "questions"):
            self._texts(answer[field], "result." + field, 0, self.limits["list_max"], self.limits["short_max"])
        steps = []
        for index, step in enumerate(self._list(answer["steps"], "result.steps", 0, self.limits["steps_max"])):
            where = "result.steps[%d]" % index
            step = self._only(step, FIRST_STEP, where)
            self._line(step["title"], where + ".title", self.limits["title_max"])
            self._text(step["ask"], where + ".ask", self.limits["short_max"])
            self._repo(step["repo"], where + ".repo")
            steps.append(dict(step, repo=self._spelled(held, step["repo"])))
        read = [self._only(entry, READ_REPO, "result.read") for entry in
                self._list(answer["read"], "result.read", 0, self.limits["related_max"] + 1)]
        for entry in read:
            self._repo(entry["repo"], "result.read.repo")
            if not validation.is_head_sha(entry["sha"]):
                raise self.jobs._bad("result.read.sha", "head_sha")
        return dict(answer, steps=steps, read=read, evidence=self._evidence(answer["evidence"] or [], "result.evidence"))

    def _keep_look(self, connection: sqlite3.Connection, caller: Caller, run: sqlite3.Row, answer: Dict[str, Any],
                   now: float) -> None:
        idea = self._idea(connection, run["idea_n"])
        if idea["state"] != LOOKING:  # cannot happen while the run is live; never overwrite a decision
            raise ServiceError(409, "idea_wrong_state", {"state": idea["state"]})
        ref, detail = idea_ref(idea["n"]), {"run_id": run["id"]}
        moves = json.loads(idea["moves"])
        found = {"result": _canonical(answer), "result_run": run["id"], "note": None}
        if run["stage"] == SURVEY or answer["verdict"] == READY:
            self._change_idea(connection, idea["n"], now, state=READY, **found)
            self._record(connection, caller, "idea_ready", ref, now, detail, title=idea["title"])
        elif answer["verdict"] == PROPOSAL and not moves:
            moves.append({"by": RESEARCH, "at": now, "from": [idea["kind"], idea["repo"]], "to": [PROPOSAL, idea["repo"]]})
            self._change_idea(connection, idea["n"], now, kind=PROPOSAL, state=WAITING, tries=0, moves=json.dumps(moves))
            self._record(connection, caller, "idea_became_proposal", ref, now, detail, note=_one_line(answer["reason"]))
        else:
            # Set aside, or a proposal for the second time: moving it again would go round in circles.
            self._change_idea(connection, idea["n"], now, state=SET_ASIDE, **dict(found, note=answer["reason"]))
            self._record(connection, caller, "idea_set_aside", ref, now, detail, note=_one_line(answer["reason"]))

    # ------------------------------------------------------------------ transcripts

    def _transcript_path(self, run_id: str) -> str:
        return os.path.join(self.jobs.transcript_files.root_dir, "task_lake", run_id + ".jsonl")

    def store_transcript(self, caller: Caller, run_id: Any, data: bytes) -> Dict[str, Any]:
        """Taken whatever the run's state, as a job's is."""
        digest = hashlib.sha256(data).hexdigest()
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            run = self._own_run(connection, caller, run_id, live=False)
            if run["transcript_sha256"] is not None and run["transcript_sha256"] != digest:
                raise ServiceError(409, "dump_record_conflict")
            if run["transcript_sha256"] is None:
                self.jobs.transcript_files.write(self._transcript_path(run["id"]), data)
                connection.execute("UPDATE task_lake_runs SET transcript_bytes = ?, transcript_sha256 = ? WHERE id = ?",
                                   (len(data), digest, run["id"]))
                subject = idea_ref(run["idea_n"]) if run["idea_n"] else dump_ref(run["dump_n"])
                self._record(connection, caller, "transcript_stored", subject, now,
                             {"run_id": run["id"], "bytes": len(data), "sha256": digest}, stage=run["stage"])
        return {"stored": {"bytes": len(data), "sha256": digest}}

    def read_transcript(self, run_id: Any) -> bytes:
        with self.store.reading() as connection:
            run = connection.execute("SELECT * FROM task_lake_runs WHERE id = ? AND transcript_sha256 IS NOT NULL",
                                     (run_id,)).fetchone()
        if run is None:
            raise ServiceError(404, "transcript_not_found")
        return self.jobs.transcript_files.read(self._transcript_path(run["id"]))

    # ------------------------------------------------------------------ The owner's decisions

    def _note(self, given: Dict[str, Any]) -> Optional[str]:
        note = given["note"]
        if note is None or (isinstance(note, str) and not note.strip()):
            return None
        return self._text(note, "note", self.limits["note_max"]).strip()

    def approve(self, caller: Caller, number: Any, body: Any) -> Dict[str, Any]:
        """`result_run` names the look whose result was read: an idea that was moved and looked at again holds another
        one, and a page that is still open shows the old."""
        given = self._only(body, ("result_run", "note"), "body")
        read, note = self._line(given["result_run"], "result_run", 40), self._note(given)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            idea = self._idea(connection, number)
            self._require_state(idea, (READY,))
            if read != idea["result_run"]:
                raise ServiceError(409, "idea_looked_again", {"idea": idea_ref(idea["n"])})
            result = json.loads(idea["result"])
            answer = self._start_change(connection, caller, idea, result, note, now) if idea["kind"] == CHANGE \
                else self._start_steps(connection, caller, idea, result, note, now)
            job_id = answer["job"]["id"] if "job" in answer else None
            self._change_idea(connection, idea["n"], now, state=APPROVED, decided_by=caller.name, decided_at=now,
                              decision_note=note, job_id=job_id)
            self._record(connection, caller, "approved", idea_ref(idea["n"]), now,
                         dict({"note": note, "kind": idea["kind"], "result_run": read}, **({"ideas": answer["ideas"]} if "ideas" in answer else {})),
                         job_id=job_id, title=idea["title"])
            return dict(answer, idea=self._idea_dict(connection, self._idea(connection, number), {}))

    def _start_change(self, connection: sqlite3.Connection, caller: Caller, idea: sqlite3.Row, result: Dict[str, Any],
                      note: Optional[str], now: float) -> Dict[str, Any]:
        """One coding job, on the path every other takes: its text is screened as it is added and
        it is checked before it is given out."""
        if idea["repo"].lower() not in self._held_repos(connection):
            raise ServiceError(409, "idea_repo_not_held", {"repo": idea["repo"]})
        task_ref = idea_ref(idea["n"])
        job = self.jobs._insert_job(
            connection, caller, now, status=QUEUED, kind=KIND_CODE, title=idea["title"],
            prompt=self._work_order(idea, result, note), repo=idea["repo"], base_branch=None, pin_machine=None,
            task_ref=task_ref, required_checks=result["done_when"], origin=origin(idea),
            premise=from_evidence(result["sha"], result["evidence"], self.config["premise_limits"]))
        self.jobs._record(connection, caller, "job.enqueued", job, now, detail={
            "status": job["status"], "hold_exempt": False, "repo": job["repo"], "base_branch": None, "pin_machine": None,
            "task_ref": task_ref, "kind": KIND_CODE, "origin": origin(idea)})
        return {"job": self.jobs._job_dict(job, now)}

    def _work_order(self, idea: sqlite3.Row, result: Dict[str, Any], note: Optional[str]) -> str:
        """The coding run's prompt. It holds what research wrote, never the dump's words. Every
        line a model wrote is kept to one line or quoted, so none can pass for a heading."""
        words = self.settings["work_order"]
        seen = [render_template(words["evidence_line"], {
            "path": _one_line(entry["path"]), "line": entry["line"], "shows": _one_line(entry["shows"]),
            "quote": "\n".join("  > " + line for line in entry["quote"].splitlines()[: self.limits["quote_lines_shown"]])})
            for entry in result["evidence"]]
        return render_template(words["template"], {
            "title": idea["title"], "repo": idea["repo"], "short_sha": result["sha"][:12],
            "outcome": _one_line(result["outcome"]), "why": _one_line(result["why"]),
            "approach": _one_line(result["approach"]), "risk": _one_line(result["risk"]),
            "note": render_template(words["note"], {"note": _one_line(note)}) if note else "",
            "done_when": "\n".join("- [ ] " + _one_line(item) for item in result["done_when"]),
            "evidence": "\n".join(seen) or words["no_evidence"]})

    def _start_steps(self, connection: sqlite3.Connection, caller: Caller, idea: sqlite3.Row, result: Dict[str, Any],
                     note: Optional[str], now: float) -> Dict[str, Any]:
        """Research on each first step. No code: each comes back for its own approval."""
        if not result["steps"]:
            raise ServiceError(409, "proposal_without_steps")
        dump = self._dump(connection, idea["dump_n"])
        told = render_template(self.settings["step_note"], {"note": note}) if note else ""
        return {"ideas": [self._new_idea(connection, caller, dump, now, {
            "title": step["title"], "kind": CHANGE, "repo": step["repo"], "related": [], "said": json.loads(idea["said"]),
            "ask": render_template(self.settings["step_ask"], {"ask": step["ask"], "proposal": idea["title"], "note": told}),
        }, idea["n"]) for step in result["steps"]]}

    def reject(self, caller: Caller, number: Any, body: Any) -> Dict[str, Any]:
        given = self._only(body, ("reason", "note"), "body")
        self._one_of(given["reason"], "reason", tuple(entry["key"] for entry in self.settings["reasons"]))
        note = self._note(given)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            idea = self._idea(connection, number)
            self._require_state(idea, UNDECIDED)
            self._change_idea(connection, idea["n"], now, state=REJECTED, decided_by=caller.name, decided_at=now,
                              reason=given["reason"], decision_note=note)
            self._record(connection, caller, "rejected", idea_ref(idea["n"]), now,
                         {"reason": given["reason"], "note": note, "kind": idea["kind"], "was": idea["state"]},
                         title=idea["title"])
            return {"idea": self._idea_dict(connection, self._idea(connection, number), {})}

    def redirect(self, caller: Caller, number: Any, body: Any) -> Dict[str, Any]:
        """What it should have been. The correction is kept: it is the clearest label the sorter gets."""
        given = self._only(body, ("kind", "repo"), "body")
        self._one_of(given["kind"], "kind", KINDS)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            idea = self._idea(connection, number)
            self._require_state(idea, UNDECIDED)
            repo = self._spelled(self._held_repos(connection), given["repo"])
            if given["repo"] is not None and repo is None:
                raise self.jobs._bad("repo", "repo_not_held")
            if given["kind"] == CHANGE and repo is None:
                raise self.jobs._bad("repo", "needs_repo")
            if (given["kind"], repo) == (idea["kind"], idea["repo"]):
                raise ServiceError(409, "idea_not_moved")
            moves = json.loads(idea["moves"]) + [{"by": caller.name, "at": now, "from": [idea["kind"], idea["repo"]],
                                                  "to": [given["kind"], repo]}]
            self._change_idea(connection, idea["n"], now, kind=given["kind"], repo=repo, moves=json.dumps(moves),
                              state=self._first_state(given["kind"], repo), tries=0, note=None, result=None, result_run=None)
            self._record(connection, caller, "redirected", idea_ref(idea["n"]), now,
                         {"from": moves[-1]["from"], "to": moves[-1]["to"]},
                         kind_words="%s, %s" % (given["kind"], repo or "no repo"))
            return {"idea": self._idea_dict(connection, self._idea(connection, number), {})}

    def retry_idea(self, caller: Caller, number: Any) -> Dict[str, Any]:
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            idea = self._idea(connection, number)
            self._require_state(idea, (FAILED, SET_ASIDE))
            self._change_idea(connection, idea["n"], now, state=WAITING, tries=0, note=None)
            self._record(connection, caller, "retried", idea_ref(idea["n"]), now, {"was": idea["state"]})
            return {"idea": self._idea_dict(connection, self._idea(connection, number), {})}

    def retry_dump(self, caller: Caller, number: Any) -> Dict[str, Any]:
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            dump = self._dump(connection, number)
            self._require_state(dump, (FAILED,), "dump_wrong_state")
            connection.execute("UPDATE task_lake_dumps SET state = ?, tries = 0, note = NULL WHERE n = ?",
                               (SAVED, dump["n"]))
            self._record(connection, caller, "retried", dump_ref(dump["n"]), now, {"was": FAILED})
            return {"dump": self._shown_to_saver(connection, self._dump(connection, number))}

    # ------------------------------------------------------------------ reads

    def _idea_dict(self, connection: sqlite3.Connection, idea: sqlite3.Row, held: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        job = connection.execute("SELECT status, pr_url, head_sha FROM jobs WHERE id = ?", (idea["job_id"],)).fetchone() \
            if idea["job_id"] else None
        shown = {key: idea[key] for key in idea.keys() if key not in ("said", "related", "moves", "result")}
        shown.update({key: json.loads(idea[key]) for key in ("said", "related", "moves")},
                     ref="VI-%d" % idea["n"], dump="BD-%d" % idea["dump_n"],
                     parent="VI-%d" % idea["parent_n"] if idea["parent_n"] else None,
                     result=json.loads(idea["result"]) if idea["result"] else None,
                     machines=held.get((idea["repo"] or "").lower(), {}).get("machines", []),
                     job_status=job["status"] if job else None, pr_url=job["pr_url"] if job else None,
                     head_sha=job["head_sha"] if job else None)
        return shown

    def _run_dict(self, run: sqlite3.Row) -> Dict[str, Any]:
        shown = {key: run[key] for key in ("id", "stage", "machine", "state", "started_at", "ended_at", "note", "session_id",
                                           "cost_usd", "duration_ms", "transcript_bytes")}
        shown.update(dump="BD-%d" % run["dump_n"], idea="VI-%d" % run["idea_n"] if run["idea_n"] else None,
                     refused=json.loads(run["refused"]) if run["refused"] else [],
                     generator=json.loads(run["generator"]) if run["generator"] else None)
        return shown

    def overview(self) -> Dict[str, Any]:
        with self.store.reading() as connection:
            held = self._held_repos(connection)
            marks = ",".join("?" for _ in DECIDED)
            base = "SELECT i.*, d.channel FROM task_lake_ideas i JOIN task_lake_dumps d ON d.n = i.dump_n WHERE i.state "
            open_ideas = connection.execute(base + "NOT IN (?, %s) AND i.dump_n " % marks + NOT_DELETED + " ORDER BY i.n DESC",
                                            (REPLACED,) + DECIDED).fetchall()
            decided = connection.execute(base + "IN (%s) ORDER BY i.decided_at DESC, i.n DESC LIMIT ?" % marks,
                                         DECIDED + (self.settings["ideas_decided_shown"],)).fetchall()
            dumps = connection.execute("SELECT * FROM task_lake_dumps WHERE n " + NOT_DELETED + " ORDER BY n DESC LIMIT ?",
                                       (self.settings["dumps_shown"],)).fetchall()
            deleted = connection.execute("SELECT d.*, x.deleted_at, x.deleted_by FROM task_lake_deleted x"
                                         " JOIN task_lake_dumps d ON d.n = x.dump_n ORDER BY x.deleted_at DESC, d.n DESC"
                                         " LIMIT ?", (self.settings["deleted_shown"],)).fetchall()
            runs = connection.execute("SELECT * FROM task_lake_runs ORDER BY started_at DESC, rowid DESC LIMIT ?",
                                      (self.settings["runs_shown"],)).fetchall()
            return {"dumps": [dict({key: dump[key] for key in ("n", "title", "channel", "saved_by", "saved_at",
                                                               "state", "note", "summary")}, ref="BD-%d" % dump["n"],
                                   text=full_text(connection, dump))
                              for dump in dumps],
                    "deleted": [dict({key: dump[key] for key in ("n", "title", "channel", "saved_by", "saved_at",
                                                                 "deleted_at", "deleted_by")}, ref="BD-%d" % dump["n"],
                                     text=full_text(connection, dump))
                                for dump in deleted],
                    "ideas": [self._idea_dict(connection, idea, held) for idea in open_ideas + decided],
                    "runs": [self._run_dict(run) for run in runs], "reasons": self.settings["reasons"],
                    "repos": sorted(entry["repo"] for entry in held.values())}

    def decisions(self, since: Optional[float]) -> Dict[str, Any]:
        """Every decision with what produced the idea and what it came to: the record to tune on."""
        with self.store.reading() as connection:
            rows = connection.execute(
                "SELECT i.*, d.channel, j.status AS job_status, look.generator AS look_generator,"
                " (SELECT generator FROM task_lake_runs s WHERE s.dump_n = i.dump_n AND s.stage = ? AND s.state = ?"
                "  ORDER BY s.started_at DESC LIMIT 1) AS sort_generator,"
                " (SELECT SUM(cost_usd) FROM task_lake_runs c WHERE c.idea_n = i.n) AS cost_usd"
                " FROM task_lake_ideas i JOIN task_lake_dumps d ON d.n = i.dump_n"
                " LEFT JOIN jobs j ON j.id = i.job_id LEFT JOIN task_lake_runs look ON look.id = i.result_run"
                " WHERE i.state IN (?, ?) AND i.decided_at >= ? ORDER BY i.decided_at DESC LIMIT ?",
                (SORT, DONE) + DECIDED + (since or 0, self.settings["decisions_shown"])).fetchall()
        decisions = [{
            "idea": "VI-%d" % row["n"], "dump": "BD-%d" % row["dump_n"],
            "parent": "VI-%d" % row["parent_n"] if row["parent_n"] else None, "channel": row["channel"],
            "title": row["title"], "kind": row["kind"], "repo": row["repo"], "first_kind": row["first_kind"],
            "first_repo": row["first_repo"], "moves": json.loads(row["moves"]), "decision": row["state"],
            "reason": row["reason"], "note": row["decision_note"], "decided_by": row["decided_by"],
            "decided_at": row["decided_at"], "job_id": row["job_id"], "job_status": row["job_status"],
            "cost_usd": row["cost_usd"],
            "sorted_by": json.loads(row["sort_generator"]) if row["sort_generator"] and not row["parent_n"] else None,
            "looked_at_by": json.loads(row["look_generator"]) if row["look_generator"] else None} for row in rows]
        counts: Dict[str, Any] = {"approved": 0, "rejected": 0, "merged": 0, "delivered": 0, "moved": 0, "reasons": {}}
        for one in decisions:
            counts[one["decision"]] += 1
            counts["merged"] += one["job_status"] == "merged"
            counts["delivered"] += one["job_status"] == "delivered"
            counts["moved"] += any(move["by"] != RESEARCH for move in one["moves"])
            if one["reason"]:
                counts["reasons"][one["reason"]] = counts["reasons"].get(one["reason"], 0) + 1
        return {"decisions": decisions, "counts": counts}
