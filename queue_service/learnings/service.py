"""Learnings (SPEC, Learnings): taking what a session proposed, counting what is proposed again, and the
owner's keep or dismiss.

A learning is a model's text. It is checked for shape and size and shown to the owner. Nothing here, or anywhere,
puts it into a session's prompt by itself: the one way on is a held job that the owner makes, whose text they have
read, and which writes it into its repository's own instruction file. The trace gets numbers, never the words.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Tuple

from queue_service import modules, validation
from queue_service.body_checks import BodyChecks
from queue_service.errors import ServiceError, render_template
from queue_service.jobs import CANCELLED, FAILED, HELD, REJECTED, JobService
from queue_service.keys import Caller
from queue_service.learnings.schema import item_ref
from queue_service.research import KIND_CODE

NEW, KEPT, DISMISSED = "new", "kept", "dismissed"
STATES = (NEW, KEPT, DISMISSED)
# Which of several that say the same stands for them: what the owner decided counts before what waits.
LEADS = (KEPT, DISMISSED, NEW)
# A job made from a learning that ended this way left nothing behind, so another may be made.
DEAD = (FAILED, REJECTED, CANCELLED)
EVENTS = {KEPT: "learnings.kept", DISMISSED: "learnings.dismissed", NEW: "learnings.reopened"}
THIS_PROJECT = "this_project"
SUBMISSION = re.compile(r"ls_[0-9a-f]{24}\Z")
SUGGESTED, CONFIRMED, DECLINED = "suggested", "confirmed", "declined"
SAME, CONTRADICTS, REPLACES = "same", "contradicts", "replaces"
RELATIONS = (SAME, CONTRADICTS, REPLACES)
DAY_SECONDS = 86400
PASS_BODY = ("given", "groups", "ok", "reason", "model", "cost_usd", "duration_ms")
BODY = ("id", "run_id", "session_id", "step", "repo", "learnings")
FIELDS = ("learning", "evidence", "applies_to", "belongs_in")


def words_of(learning: str) -> str:
    """Case, spacing and a last full stop do not count."""
    return " ".join(learning.lower().split()).rstrip(".")


def same_words(learning: str, applies_to: str, repo: Optional[str]) -> str:
    """What two sessions must share for theirs to be one learning."""
    words = words_of(learning)
    where = (repo or "").lower() if applies_to == THIS_PROJECT else ""
    return hashlib.sha256(json.dumps([words, applies_to, where]).encode("utf-8")).hexdigest()


class Learnings(BodyChecks):
    def __init__(self, jobs: JobService) -> None:
        self.jobs = jobs
        self.store = jobs.store
        self.config = jobs.config
        self.settings = jobs.config["learnings"]
        self.limits = self.settings["limits"]

    # ------------------------------------------------------------------ from a machine

    def propose(self, caller: Caller, body: Any) -> Dict[str, Any]:
        given = self._only(body, BODY, "body")
        if not isinstance(given["id"], str) or not SUBMISSION.match(given["id"]):
            raise self.jobs._bad("id", "single_line", min=27, max=27)
        session_id = self._line(given["session_id"], "session_id", self.limits["session_id_max"])
        step = self._line(given["step"], "step", self.limits["step_max"])
        repo = self._repo(given["repo"], "repo")
        proposed = []
        for entry in self._list(given["learnings"], "learnings", 1, self.limits["per_session_max"]):
            entry = self._only(entry, FIELDS, "learnings")
            proposed.append({"learning": self._text(entry["learning"], "learning", self.limits["learning_max"]),
                             "evidence": self._text(entry["evidence"], "evidence", self.limits["evidence_max"]),
                             "applies_to": self._one_of(entry["applies_to"], "applies_to", self.settings["applies_to"]),
                             "belongs_in": self._one_of(entry["belongs_in"], "belongs_in", self.settings["belongs_in"])})
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            subject, repo = self._came_from(connection, caller, given["run_id"], repo)
            numbers = []
            for entry in proposed:
                n = self._add(connection, entry, repo, now)
                # The same submission again, after an answer was lost, adds nothing.
                added = connection.execute(
                    "INSERT OR IGNORE INTO learnings_sightings (submission, item_n, evidence, subject, step, repo, machine,"
                    " session_id, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (given["id"], n, entry["evidence"], subject, step, repo, caller.machine, session_id, now)).rowcount
                if added:
                    connection.execute("UPDATE learnings_items SET last_at = ? WHERE n = ?", (now, n))
                    seen = self._counts(connection, n)[0]
                    self._record(connection, caller, "learnings.proposed", n, now,
                                 {"from": subject, "step": step, "seen": seen, "applies_to": entry["applies_to"],
                                  "belongs_in": entry["belongs_in"]})
                numbers.append(n)
        return {"learnings": numbers}

    @staticmethod
    def _came_from(connection: sqlite3.Connection, caller: Caller, run_id: Any, repo: Optional[str]):
        """(the ref of the work the session did, its repo). Only work this machine had: it may be over by now."""
        if isinstance(run_id, str):
            job = connection.execute("SELECT j.id, j.repo FROM jobs j WHERE j.id = ? AND EXISTS (SELECT 1 FROM claims c"
                                     " WHERE c.job_id = j.id AND c.machine = ?)", (run_id, caller.machine)).fetchone()
            if job is not None:
                return job["id"], job["repo"]
            if connection.execute("SELECT 1 FROM scout_runs WHERE id = ? AND machine = ?", (run_id, caller.machine)).fetchone():
                return "scouts:" + run_id, repo
            subject = modules.run_subject(connection, run_id, caller.machine)
            if subject is not None:
                return subject, repo
        raise ServiceError(404, "learning_run_unknown")

    @staticmethod
    def _add(connection: sqlite3.Connection, entry: Dict[str, Any], repo: Optional[str], now: float) -> int:
        digest = same_words(entry["learning"], entry["applies_to"], repo)
        connection.execute(
            "INSERT OR IGNORE INTO learnings_items (sha256, learning, applies_to, belongs_in, repo, state, first_at, last_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (digest, entry["learning"], entry["applies_to"], entry["belongs_in"], repo, NEW, now, now))
        return connection.execute("SELECT n FROM learnings_items WHERE sha256 = ?", (digest,)).fetchone()["n"]

    @staticmethod
    def _counts(connection: sqlite3.Connection, *numbers: int) -> Tuple[int, int]:
        """(how many pieces of work met these, how often they were proposed). One run with repair steps is one run."""
        return tuple(connection.execute(
            "SELECT COUNT(DISTINCT subject), COUNT(*) FROM learnings_sightings WHERE item_n IN (%s)"
            % ", ".join("?" for _ in numbers), numbers).fetchone())

    # ------------------------------------------------------------------ the owner

    def read(self) -> Dict[str, Any]:
        """One row for each learning, where those that the owner confirmed to be the same are one row."""
        with self.store.reading() as connection:
            items = {row["n"]: row for row in connection.execute("SELECT * FROM learnings_items")}
            confirmed = self._groups(connection, CONFIRMED)
            counts = dict.fromkeys(STATES, 0)
            rows: Dict[str, List[List[sqlite3.Row]]] = {state: [] for state in STATES}
            for members in self._together(items, confirmed):
                family = [items[n] for n in members]
                lead = family[0] if len(family) == 1 else min(family, key=lambda item: (
                    LEADS.index(item["state"]), -self._counts(connection, item["n"])[0], item["n"]))
                counts[lead["state"]] += 1
                rows[lead["state"]].append([lead] + [item for item in family if item["n"] != lead["n"]])
            repos = self._repos(connection, confirmed)
            shown = []
            for state in STATES:
                rows[state].sort(key=lambda family: (max(item["last_at"] for item in family), family[0]["n"]), reverse=True)
                shown += [self._shown(connection, family, confirmed, repos) for family in rows[state][: self.settings["shown"]]]
            suggestions = [{"n": group["n"], "relation": group["relation"], "learnings": [
                {"n": n, "ref": "LN-%d" % n, "learning": items[n]["learning"], "state": items[n]["state"]} for n in group["members"]]}
                for group in self._groups(connection, SUGGESTED)]
            return {"learnings": shown, "counts": counts, "suggestions": suggestions}

    # ------------------------------------------------------------------ what goes together

    @staticmethod
    def _groups(connection: sqlite3.Connection, state: Optional[str] = None) -> List[Dict[str, Any]]:
        groups = {row["n"]: dict(row, members=[]) for row in connection.execute(
            "SELECT n, relation, state FROM learnings_groups WHERE ? IS NULL OR state = ? ORDER BY n", (state, state))}
        for row in connection.execute("SELECT group_n, item_n FROM learnings_links ORDER BY group_n, position"):
            if row["group_n"] in groups:
                groups[row["group_n"]]["members"].append(row["item_n"])
        return list(groups.values())

    @staticmethod
    def _together(numbers: Iterable[int], groups: List[Dict[str, Any]]) -> List[List[int]]:
        """The numbers in families: what a confirmed `same` group joins, directly or through another, is one."""
        family = {n: {n} for n in numbers}
        for group in groups:
            if group["relation"] != SAME:
                continue
            joined = set().union(*(family[n] for n in group["members"]))
            for n in joined:
                family[n] = joined
        return sorted({id(members): sorted(members) for members in family.values()}.values())

    def _family(self, connection: sqlite3.Connection, n: int) -> List[sqlite3.Row]:
        """The rows of a learning's family, its own first."""
        every = [row["n"] for row in connection.execute("SELECT n FROM learnings_items")]
        members = next(members for members in self._together(every, self._groups(connection, CONFIRMED)) if n in members)
        return [self._item(connection, one) for one in [n] + [one for one in members if one != n]]

    def _repos(self, connection: sqlite3.Connection, groups: List[Dict[str, Any]]) -> Dict[int, set]:
        """For each learning, the repositories its rule was seen in: by any item with the same words, or by one the
        owner confirmed to be the same."""
        words = {row["n"]: words_of(row["learning"]) for row in connection.execute("SELECT n, learning FROM learnings_items")}
        of_words: Dict[str, set] = {}
        for row in connection.execute("SELECT DISTINCT item_n, LOWER(repo) AS repo FROM learnings_sightings WHERE repo IS NOT NULL"):
            of_words.setdefault(words[row["item_n"]], set()).add(row["repo"])
        found: Dict[int, set] = {}
        for members in self._together(words, groups):
            seen = set().union(*(of_words.get(words[n], set()) for n in members))
            found.update(dict.fromkeys(members, seen))
        return found

    def _scope(self, connection: sqlite3.Connection, item: sqlite3.Row) -> Dict[str, Any]:
        row = connection.execute("SELECT scope, kind, step FROM learnings_scopes WHERE item_n = ?", (item["n"],)).fetchone()
        held = dict(row) if row else {"scope": self.settings["suggested_scope"][item["applies_to"]], "kind": None, "step": None}
        return dict(held, confirmed=row is not None and item["state"] == KEPT)

    def _shown(self, connection: sqlite3.Connection, family: List[sqlite3.Row], groups: List[Dict[str, Any]],
               repos: Dict[int, set]) -> Dict[str, Any]:
        """`family` is the learning's own row, then those confirmed to say the same. Their runs and grounds count
        together; each row stays as it was proposed."""
        item = family[0]
        numbers = [row["n"] for row in family]
        marks = ", ".join("?" for _ in numbers)
        sightings = connection.execute(
            "SELECT evidence, subject, step, repo, machine, session_id, at FROM learnings_sightings WHERE item_n IN (%s)"
            " ORDER BY at DESC, rowid DESC LIMIT ?" % marks, numbers + [self.settings["sightings_shown"]]).fetchall()
        seen, proposed = self._counts(connection, *numbers)
        scope = self._scope(connection, item)
        in_repos = len(repos.get(item["n"], ()))
        also = [{"n": row["n"], "ref": "LN-%d" % row["n"], "learning": row["learning"], "state": row["state"],
                 "group": next(group["n"] for group in groups if group["relation"] == SAME and row["n"] in group["members"])}
                for row in family[1:]]
        contradicts = sorted({n for group in groups if group["relation"] == CONTRADICTS and set(group["members"]) & set(numbers)
                              for n in group["members"] if n not in numbers})
        replaced_by = sorted({group["members"][0] for group in groups if group["relation"] == REPLACES
                              and set(group["members"][1:]) & set(numbers) and group["members"][0] not in numbers})
        task = next((found for found in (self._task(connection, n) for n in numbers) if found and found["status"] not in DEAD),
                    None) or self._task(connection, item["n"])
        shown = {name: item[name] for name in item.keys() if name != "sha256"}
        return dict(shown, ref="LN-%d" % item["n"], seen=seen, proposed=proposed, scope=scope, repos=in_repos,
                    suggest_global=scope["scope"] != "global" and in_repos >= self.settings["global_after_repos"],
                    task=task, also=also, contradicts=["LN-%d" % n for n in contradicts],
                    replaced_by=["LN-%d" % n for n in replaced_by], sightings=[dict(row) for row in sightings])

    def _one(self, connection: sqlite3.Connection, n: int) -> Dict[str, Any]:
        confirmed = self._groups(connection, CONFIRMED)
        return self._shown(connection, self._family(connection, n), confirmed, self._repos(connection, confirmed))

    def _item(self, connection: sqlite3.Connection, number: Any) -> sqlite3.Row:
        n = validation.parse_non_negative_int(str(number))
        item = None if n is None else connection.execute("SELECT * FROM learnings_items WHERE n = ?", (n,)).fetchone()
        if item is None:
            raise ServiceError(404, "learning_not_found")
        return item

    def decide(self, caller: Caller, number: Any, state: str, body: Any = None) -> Dict[str, Any]:
        """The owner's opinion of it, and with Keep, where it holds. Neither gives it to a session."""
        chosen = self._chosen_scope(body) if state == KEPT else None
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            item = self._item(connection, number)
            n = item["n"]
            said = {"was": item["state"]}
            if state == KEPT:
                before = connection.execute("SELECT scope, kind, step FROM learnings_scopes WHERE item_n = ?", (n,)).fetchone()
                scope = chosen or (dict(before) if before else
                                   {"scope": self.settings["suggested_scope"][item["applies_to"]], "kind": None, "step": None})
                if scope["scope"] == "project" and not item["repo"]:
                    raise ServiceError(409, "learning_no_project")
                changed = before is None or dict(before) != scope
                if changed:
                    connection.execute("INSERT OR REPLACE INTO learnings_scopes (item_n, scope, kind, step, decided_by, decided_at)"
                                       " VALUES (?, ?, ?, ?, ?, ?)", (n, scope["scope"], scope["kind"], scope["step"], caller.name, now))
                # Where it holds, never the kind's name: words are not for the trace.
                said.update(scope=scope["scope"], step=scope["step"])
                if changed and item["state"] == KEPT:
                    self._record(connection, caller, "learnings.scoped", n, now, {"scope": scope["scope"], "step": scope["step"]})
            if item["state"] != state:
                decided = (None, None) if state == NEW else (caller.name, now)
                connection.execute("UPDATE learnings_items SET state = ?, decided_by = ?, decided_at = ? WHERE n = ?",
                                   (state,) + decided + (n,))
                self._record(connection, caller, EVENTS[state], n, now, said)
            return {"learning": self._one(connection, n)}

    def _chosen_scope(self, body: Any) -> Optional[Dict[str, Any]]:
        """What the owner picked, or None when Keep was pressed with no word about it."""
        given = self._only(body or {}, ("scope", "kind", "step"), "body")
        if all(value is None for value in given.values()):
            return None
        scope = self._one_of(given["scope"], "scope", self.settings["scopes"])
        if (given["kind"] is not None) != (scope == "kind"):
            raise self.jobs._bad("kind", "single_line", min=1, max=self.limits["kind_max"])
        return {"scope": scope,
                "kind": self._line(given["kind"], "kind", self.limits["kind_max"], optional=True),
                "step": None if given["step"] is None else self._one_of(given["step"], "step", self.settings["steps"])}

    # ------------------------------------------------------------------ a task from one

    @staticmethod
    def _task(connection: sqlite3.Connection, n: int) -> Optional[Dict[str, str]]:
        """The latest job made from it, or None."""
        row = connection.execute("SELECT j.id AS job, j.status FROM learnings_tasks t JOIN jobs j ON j.id = t.job_id"
                                 " WHERE t.item_n = ? ORDER BY t.made_at DESC, t.rowid DESC LIMIT 1", (n,)).fetchone()
        return None if row is None else dict(row)

    def _for_task(self, connection: sqlite3.Connection, number: Any) -> sqlite3.Row:
        """The learning, when a job may be made from it: kept for its one project, and no such job open."""
        item = self._item(connection, number)
        scope = self._scope(connection, item)
        if not (scope["confirmed"] and scope["scope"] == "project" and item["repo"]):
            raise ServiceError(409, "learning_not_for_task")
        family = self._family(connection, item["n"])
        if any(group["relation"] == REPLACES and item["n"] in group["members"][1:] for group in self._groups(connection, CONFIRMED)):
            raise ServiceError(409, "learning_not_for_task")
        for row in family:
            task = self._task(connection, row["n"])
            if task is not None and task["status"] not in DEAD:
                raise ServiceError(409, "learning_task_open")
        return item

    def task_draft(self, number: Any) -> Dict[str, str]:
        """What the owner reads and changes before there is any job. The evidence is left out: it can hold private
        detail, and they can add what they want of it."""
        with self.store.reading() as connection:
            item = self._for_task(connection, number)
        words = self.settings["task"]
        # One line, so that nothing in it can pass for a part of the order.
        rule = " ".join(item["learning"].split())
        return {"repo": item["repo"], "title": render_template(words["title"], {"ref": "LN-%d" % item["n"]}),
                "prompt": render_template(words["order"], {"rule": rule})}

    def make_task(self, caller: Caller, number: Any, body: Any) -> Dict[str, Any]:
        """An ordinary job, held until the owner starts it. Its result is read and accepted like any other."""
        given = self._only(body, ("prompt",), "body")
        prompt = self._text(given["prompt"], "prompt", self.config["limits"]["prompt_max"])
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            item = self._for_task(connection, number)
            n, ref = item["n"], item_ref(item["n"])
            title = render_template(self.settings["task"]["title"], {"ref": "LN-%d" % n})
            # Saved on hold for the owner's own press: triage never releases it.
            job = self.jobs._insert_job(connection, caller, now, status=HELD, kind=KIND_CODE, title=title, prompt=prompt,
                                        repo=item["repo"], base_branch=None, pin_machine=None, task_ref=ref,
                                        manual_release=1)
            self.jobs._record(connection, caller, "job.enqueued", job, now, detail={
                "status": job["status"], "hold_exempt": False, "repo": job["repo"], "base_branch": None,
                "pin_machine": None, "task_ref": ref, "kind": KIND_CODE, "manual_release": True})
            connection.execute("INSERT INTO learnings_tasks (job_id, item_n, made_by, made_at) VALUES (?, ?, ?, ?)",
                               (job["id"], n, caller.name, now))
            self._record(connection, caller, "learnings.task_made", n, now, {"job": job["id"]})
            return {"job": self.jobs._job_dict(job, now), "learning": self._one(connection, n)}

    # ------------------------------------------------------------------ the pass that suggests groups

    def _passes_left(self, connection: sqlite3.Connection, now: float) -> int:
        had = connection.execute("SELECT COUNT(*) FROM learnings_passes WHERE at > ?", (now - DAY_SECONDS,)).fetchone()[0]
        return max(0, self.settings["grouping"]["daily_max"] - had)

    def grouping_input(self) -> Dict[str, Any]:
        """What the next pass compares. Nothing, when it is off, has had its day's passes, or nothing is new."""
        limits = self.settings["grouping"]
        nothing = {"due": False, "learnings": []}
        with self.store.reading() as connection:
            if not limits["enabled"] or not self._passes_left(connection, self.jobs.clock()):
                return nothing
            upto = connection.execute("SELECT COALESCE(MAX(upto), 0) FROM learnings_passes WHERE ok = 1").fetchone()[0]
            new = connection.execute("SELECT * FROM learnings_items WHERE n > ? ORDER BY n LIMIT ?",
                                     (upto, limits["given_max"])).fetchall()
            if not new:
                return nothing
            # The oldest of the new first, so that none is passed over, then what was seen latest.
            rows = new + connection.execute("SELECT * FROM learnings_items WHERE n <= ? ORDER BY last_at DESC, n DESC LIMIT ?",
                                            (upto, limits["given_max"] - len(new))).fetchall()
            if len(rows) < 2:
                return nothing
            return {"due": True, "learnings": [
                {"n": row["n"], "learning": row["learning"], "state": row["state"], "project": row["repo"],
                 "scope": self._scope(connection, row)["scope"]} for row in sorted(rows, key=lambda row: row["n"])]}

    def take_groups(self, caller: Caller, body: Any) -> Dict[str, Any]:
        """What a pass answered. A model wrote the groups, so code keeps only those of numbers that the pass was given,
        and each waits for the owner."""
        limits = self.settings["grouping"]
        given = self._only(body, PASS_BODY, "body")
        numbers = self._list(given["given"], "given", 1, limits["given_max"])
        if not all(type(n) is int and n > 0 for n in numbers):
            raise self.jobs._bad("given", "list", min=1, max=limits["given_max"])
        ok = self._boolean(given["ok"], "ok")
        reason = None if given["reason"] is None else self._line(given["reason"], "reason", self.limits["reason_max"])
        model = self._line(given["model"], "model", self.limits["model_max"])
        cost, duration = self._number(given["cost_usd"], "cost_usd"), self._number(given["duration_ms"], "duration_ms")
        proposed = given["groups"] if isinstance(given["groups"], list) else []
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            if not limits["enabled"]:
                raise ServiceError(409, "learning_grouping_off")
            if not self._passes_left(connection, now):
                raise ServiceError(409, "learning_grouping_full")
            known = {row["n"] for row in connection.execute("SELECT n FROM learnings_items")}
            if not set(numbers) <= known:
                raise ServiceError(404, "learning_not_found")
            made = connection.execute(
                "INSERT INTO learnings_passes (at, by, ok, reason, model, cost_usd, duration_ms, upto, given, answer)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (now, caller.name, int(ok), reason, model, cost, duration, max(numbers), json.dumps(numbers),
                 json.dumps(proposed)[: limits["answer_max"]])).lastrowid
            had = {(group["relation"], frozenset(group["members"])) for group in self._groups(connection)}
            suggested = []
            for group in proposed if ok else []:
                members = group.get("learnings") if isinstance(group, dict) else None
                if not (isinstance(members, list) and group.get("relation") in RELATIONS
                        and all(type(n) is int and n in numbers for n in members)
                        and 2 <= len(set(members)) == len(members) <= limits["members_max"]
                        and len(suggested) < limits["groups_max"]):
                    continue
                key = (group["relation"], frozenset(members))
                if key in had:
                    continue
                had.add(key)
                n = connection.execute("INSERT INTO learnings_groups (pass_n, relation, state) VALUES (?, ?, ?)",
                                       (made, group["relation"], SUGGESTED)).lastrowid
                connection.executemany("INSERT INTO learnings_links (group_n, item_n, position) VALUES (?, ?, ?)",
                                       [(n, member, position) for position, member in enumerate(members)])
                self._record(connection, caller, "learnings.grouped", members[0], now,
                             {"relation": group["relation"], "learnings": members})
                suggested.append(n)
        return {"suggested": suggested, "dropped": len(proposed) - len(suggested)}

    def judge_group(self, caller: Caller, number: Any, state: str) -> Dict[str, Any]:
        """The owner's word on a suggestion. A confirmed one can be declined later, which takes it apart again."""
        n = validation.parse_non_negative_int(str(number))
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            group = next((group for group in self._groups(connection) if group["n"] == n), None)
            if group is None:
                raise ServiceError(404, "learning_group_not_found")
            if group["state"] != state:
                connection.execute("UPDATE learnings_groups SET state = ?, decided_by = ?, decided_at = ? WHERE n = ?",
                                   (state, caller.name, now, n))
                kind = "learnings.group_confirmed" if state == CONFIRMED else "learnings.group_declined"
                self._record(connection, caller, kind, group["members"][0], now,
                             {"relation": group["relation"], "learnings": group["members"]})
        return {"group": {"n": n, "state": state}}

    def _record(self, connection: sqlite3.Connection, caller: Caller, kind: str, n: int, now: float,
                detail: Dict[str, Any]) -> None:
        self.jobs._record(connection, caller, kind, None, now, detail=dict(detail, ref=item_ref(n)),
                          fields={"ref": "LN-%d" % n}, subject=item_ref(n))
