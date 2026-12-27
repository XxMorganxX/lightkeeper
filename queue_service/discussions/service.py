"""Discussions (SPEC, Discussions): opening one, asking, giving each question to a machine, and what
the owner keeps of it.

Claude's answers and suggestions are a model's text: they are checked for shape and size, shown to
the owner, and go no further. The only way from here into a job is order.py. The trace gets counts and
hashes, never the words.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Tuple

from queue_service import modules, places, validation
from queue_service.body_checks import BodyChecks
from queue_service.discussions.order import (CLOSED, DROPPED, JOB, KEPT, OPEN, PLAN, PROJECT, SENT, SUGGESTED,
                                             TASK)
from queue_service.discussions.schema import TURN_ID, talk_ref
from queue_service.errors import ServiceError, render_template
from queue_service.jobs import HELD, REPORTED, JobService
from queue_service.research import KIND_CODE, KIND_RESEARCH
from queue_service.keys import SERVICE_CALLER, Caller

WAITING, RUNNING, ANSWERED, FAILED, STOPPED = "waiting", "running", "answered", "failed", "stopped"
LIVE = (WAITING, RUNNING)
CLAUDE, OWNER = "claude", "owner"
DAY = 24 * 3600
GENERATOR = ("model", "prompt_sha256", "commit")
FINISH = ("outcome", "note", "answer", "details", "session_id", "resumed", "read_sha", "generator", "cost_usd", "duration_ms")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Discussions(BodyChecks):
    def __init__(self, jobs: JobService) -> None:
        self.jobs = jobs
        self.store = jobs.store
        self.config = jobs.config
        self.settings = jobs.config["discussions"]
        self.limits = self.settings["limits"]
        # When each machine last asked for a turn. Not kept over a restart: they ask every few seconds.
        self._asked: Dict[str, float] = {}
        self._asked_lock = threading.Lock()

    # ------------------------------------------------------------------ helpers

    def _record(self, connection: sqlite3.Connection, caller: Caller, kind: str, talk_n: int, now: float,
                detail: Optional[Dict[str, Any]] = None, **fields: Any) -> None:
        self.jobs._record(connection, caller, "discussions." + kind, None, now, detail=dict(detail or {}, ref=talk_ref(talk_n)),
                          fields=dict(fields, ref="DS-%d" % talk_n), subject=talk_ref(talk_n))

    def _talk(self, connection: sqlite3.Connection, number: Any, open_only: bool = False) -> sqlite3.Row:
        n = validation.parse_non_negative_int(str(number))
        talk = None if n is None else connection.execute("SELECT * FROM discussions_talks WHERE n = ?", (n,)).fetchone()
        if talk is None:
            raise ServiceError(404, "discussion_not_found")
        if open_only and talk["state"] != OPEN:
            raise ServiceError(409, "discussion_closed")
        return talk

    @staticmethod
    def _live_turn(connection: sqlite3.Connection, talk_n: int) -> Optional[sqlite3.Row]:
        return connection.execute("SELECT * FROM discussions_turns WHERE talk_n = ? AND state IN (?, ?)",
                                  (talk_n,) + LIVE).fetchone()

    def _change_talk(self, connection: sqlite3.Connection, n: int, now: float, **changes: Any) -> None:
        changes["changed_at"] = now
        connection.execute("UPDATE discussions_talks SET {} WHERE n = ?".format(
            ", ".join(column + " = ?" for column in changes)), list(changes.values()) + [n])

    def _workers(self, connection: sqlite3.Connection) -> Dict[str, Tuple[float, set]]:
        return {row["machine"]: (row["last_seen"], {repo.lower() for repo in json.loads(row["repos"])})
                for row in connection.execute("SELECT * FROM workers")}

    def _listening(self, now: float) -> set:
        """The machines that asked for a turn just now: a worker from before discussions never does."""
        with self._asked_lock:
            return {machine for machine, at in self._asked.items() if at >= now - self.settings["listening_seconds"]}

    # ------------------------------------------------------------------ opening one

    def open(self, caller: Caller, body: Any) -> Dict[str, Any]:
        given = self._only(body, ("job_id", "task_ref", "repo", "title", "text"), "body")
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            kind, refs, repo, title, about = self._about(connection, given)
            marks = ",".join("?" for _ in refs)
            found = connection.execute(
                "SELECT * FROM discussions_talks WHERE state = ? AND kind != ? AND about_ref IN ({}) ORDER BY n DESC".format(marks),
                [OPEN, PROJECT] + refs).fetchone() if refs else None
            if found is None:
                n = connection.execute(
                    "INSERT INTO discussions_talks (kind, about_ref, repo, title, about, about_sha256, state, opened_by,"
                    " opened_at, changed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (kind, refs[0] if refs else None, repo, title, about, _sha256(about), OPEN, caller.name, now, now)).lastrowid
                self._record(connection, caller, "opened", n, now, {"kind": kind, "about": refs[0] if refs else repo,
                                                                   "about_sha256": _sha256(about)}, title=title)
                return dict(self._shown(connection, self._talk(connection, n), now), new=True)
            if found["about_sha256"] != _sha256(about):
                self._change_talk(connection, found["n"], now, about=about, about_sha256=_sha256(about), title=title, repo=repo)
                self._record(connection, caller, "about_changed", found["n"], now, {"about_sha256": _sha256(about)})
            return dict(self._shown(connection, self._talk(connection, found["n"]), now), new=False)

    def _about(self, connection: sqlite3.Connection, given: Dict[str, Any]
               ) -> Tuple[str, List[str], Optional[str], str, str]:
        """(kind, the refs that name it, repo, title, text)."""
        if given["job_id"] is not None:
            job = self.jobs._load(connection, given["job_id"])
            if job["kind"] == KIND_RESEARCH and job["status"] == REPORTED:
                return PLAN, [job["id"]], job["repo"], job["title"], self._plan_text(connection, job)
            if job["status"] != HELD or (job["kind"] or KIND_CODE) != KIND_CODE:
                raise ServiceError(409, "discussion_job_not_held", {"status": job["status"].replace("_", " ")})
            return JOB, [job["id"]] + ([job["task_ref"]] if job["task_ref"] else []), job["repo"], job["title"], job["prompt"]
        repo = self._repo(given["repo"], "repo")
        if given["task_ref"] is None:
            if repo is None:
                raise self.jobs._bad("repo", "repo")
            text = given["text"] if given["text"] is not None else ""
            if text and not validation.is_text(text, 1, self.limits["about_max"]):
                raise self.jobs._bad("text", "text_length", min=1, max=self.limits["about_max"])
            return PROJECT, [], repo, repo.split("/")[-1], text
        ref = self._line(given["task_ref"], "task_ref", self.config["limits"]["task_ref_max"])
        tasks = modules.tasks_of(connection, ref)
        if tasks:
            # What a run would be given, as it is now. The caller has nothing to add to it.
            task = tasks.order(connection, self.config, ref)
            if task is None:
                raise ServiceError(404, "task_not_found", {"ref": ref})
            return TASK, [ref], task["repo"], task["title"], task["prompt"]
        if modules.owns_ref(connection, ref) or validation.is_job_id(ref):
            raise self.jobs._bad("task_ref", "module_ref")
        return TASK, [ref], repo, self._line(given["title"], "title", self.limits["title_max"]), \
            self._text(given["text"], "text", self.limits["about_max"])

    def _plan_text(self, connection: sqlite3.Connection, job: sqlite3.Row) -> str:
        """Every run the plan would queue, as each one's agent would be given it."""
        orders = self.jobs.plan_orders(connection, job)
        if not orders:
            raise ServiceError(409, "discussion_plan_empty")
        text = "\n\n".join(render_template(self.settings["plan_run"], {
            "number": number, "count": len(orders), "order": order}) for number, order in enumerate(orders, start=1))
        most = self.limits["plan_about_max"]
        return text if len(text) <= most else text[:most] + self.settings["plan_cut"]

    # ------------------------------------------------------------------ The owner's side

    def ask(self, caller: Caller, number: Any, body: Any) -> Dict[str, Any]:
        text = self._text(self._only(body, ("text",), "body")["text"], "text", self.limits["question_max"]).strip()
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            self._settle(connection, now)
            talk = self._talk(connection, number, open_only=True)
            if self._live_turn(connection, talk["n"]):
                raise ServiceError(409, "discussion_busy")
            limit = self.settings["turns_daily_max"]
            if connection.execute("SELECT COUNT(*) FROM discussions_turns WHERE asked_at > ?",
                                  (now - DAY,)).fetchone()[0] >= limit:
                raise ServiceError(409, "discussion_cap_reached", {"limit": limit})
            turn_id = "dt_" + secrets.token_hex(6)
            connection.execute(
                "INSERT INTO discussions_turns (id, talk_n, seq, question, asked_by, asked_at, about_sha256, state)"
                " SELECT ?, ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ?, ?, ? FROM discussions_turns WHERE talk_n = ?",
                (turn_id, talk["n"], text, caller.name, now, talk["about_sha256"], WAITING, talk["n"]))
            self._change_talk(connection, talk["n"], now)
            self._record(connection, caller, "asked", talk["n"], now,
                         {"turn": turn_id, "characters": len(text), "sha256": _sha256(text)})
            return self._shown(connection, self._talk(connection, number), now)

    def stop(self, caller: Caller, number: Any) -> Dict[str, Any]:
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            talk = self._talk(connection, number)
            turn = self._live_turn(connection, talk["n"])
            if turn is None:
                raise ServiceError(409, "discussion_idle")
            self._stop_turn(connection, caller, turn, now)
            return self._shown(connection, self._talk(connection, number), now)

    def _stop_turn(self, connection: sqlite3.Connection, caller: Caller, turn: sqlite3.Row, now: float) -> None:
        self._end_turn(connection, turn, STOPPED, now, note=self.settings["stop_note"])
        self._record(connection, caller, "turn_stopped", turn["talk_n"], now, {"turn": turn["id"]})

    def close(self, caller: Caller, number: Any) -> Dict[str, Any]:
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            talk = self._talk(connection, number, open_only=True)
            turn = self._live_turn(connection, talk["n"])
            if turn is not None:
                self._stop_turn(connection, caller, turn, now)
            self._change_talk(connection, talk["n"], now, state=CLOSED)
            self._record(connection, caller, "closed", talk["n"], now)
            return self._shown(connection, self._talk(connection, number), now)

    def _detail(self, connection: sqlite3.Connection, number: Any) -> sqlite3.Row:
        n = validation.parse_non_negative_int(str(number))
        detail = None if n is None else connection.execute("SELECT * FROM discussions_details WHERE n = ?", (n,)).fetchone()
        if detail is None:
            raise ServiceError(404, "detail_not_found")
        if detail["state"] == SENT:
            raise ServiceError(409, "detail_sent")
        self._talk(connection, detail["talk_n"], open_only=True)
        return detail

    def add_detail(self, caller: Caller, number: Any, body: Any) -> Dict[str, Any]:
        given = self._only(body, ("text", "replaces"), "body")
        text = self._text(given["text"], "text", self.limits["detail_max"]).strip()
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            talk = self._talk(connection, number, open_only=True)
            if given["replaces"] is not None:
                old = self._detail(connection, given["replaces"])
                if old["talk_n"] != talk["n"]:
                    raise ServiceError(404, "detail_not_found")
                self._set_detail(connection, old["n"], DROPPED, now)
            n = self._new_detail(connection, talk["n"], None, OWNER, text, KEPT, now, given["replaces"])
            self._change_talk(connection, talk["n"], now)
            self._record(connection, caller, "detail_added", talk["n"], now,
                         {"detail": n, "replaces": given["replaces"], "sha256": _sha256(text)})
            return self._shown(connection, self._talk(connection, number), now)

    @staticmethod
    def _new_detail(connection: sqlite3.Connection, talk_n: int, turn_id: Optional[str], author: str, text: str,
                    state: str, now: float, replaces: Optional[int] = None) -> int:
        return connection.execute(
            "INSERT INTO discussions_details (talk_n, turn_id, author, text, replaces, state, added_at, changed_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (talk_n, turn_id, author, text, replaces, state, now, now)).lastrowid

    @staticmethod
    def _set_detail(connection: sqlite3.Connection, n: int, state: str, now: float) -> None:
        connection.execute("UPDATE discussions_details SET state = ?, changed_at = ? WHERE n = ?", (state, now, n))

    def pick(self, caller: Caller, number: Any, keep: bool) -> Dict[str, Any]:
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            detail = self._detail(connection, number)
            state = KEPT if keep else DROPPED
            if detail["state"] != state:
                self._set_detail(connection, detail["n"], state, now)
                self._change_talk(connection, detail["talk_n"], now)
                self._record(connection, caller, "detail_kept" if keep else "detail_dropped", detail["talk_n"], now,
                             {"detail": detail["n"], "sha256": _sha256(detail["text"])})
            return self._shown(connection, self._talk(connection, detail["talk_n"]), now)

    # ------------------------------------------------------------------ a machine's side

    def _end_turn(self, connection: sqlite3.Connection, turn: sqlite3.Row, state: str, now: float, **stored: Any) -> None:
        stored.update(state=state, ended_at=now, lease_until=None, doing=None)
        connection.execute("UPDATE discussions_turns SET {} WHERE id = ?".format(
            ", ".join(column + " = ?" for column in stored)), list(stored.values()) + [turn["id"]])
        if state != ANSWERED and turn["state"] == RUNNING:
            # Its session may hold half an answer, or be the reason it failed: the next one starts afresh.
            connection.execute("UPDATE discussions_talks SET session_id = NULL WHERE n = ?", (turn["talk_n"],))

    def _fail(self, connection: sqlite3.Connection, caller: Caller, turn: sqlite3.Row, note: str, now: float,
              **stored: Any) -> None:
        self._end_turn(connection, turn, FAILED, now, note=note, **stored)
        self._record(connection, caller, "turn_failed", turn["talk_n"], now, {"turn": turn["id"], "note": note}, note=note)

    def _settle(self, connection: sqlite3.Connection, now: float) -> None:
        for turn in connection.execute("SELECT * FROM discussions_turns WHERE state = ? AND lease_until < ?",
                                       (RUNNING, now)).fetchall():
            self._fail(connection, SERVICE_CALLER, turn, self.settings["lease_note"], now)

    def _may_take(self, connection: sqlite3.Connection, talk: sqlite3.Row, machine: str, workers: Dict[str, Tuple[float, set]],
                  listening: set, now: float) -> bool:
        """The machine that has the session, while it is there; else the best placed of those that hold
        the repo. With a repo no machine holds, or none, any machine: Claude then has no code to read."""
        repo = (talk["repo"] or "").lower()
        holders = {name for name, (_, repos) in workers.items() if repo in repos} & (listening | {machine})
        if not holders:
            held_somewhere = any(repo in repos for _, repos in workers.values())
            return not held_somewhere
        if machine not in holders:
            return False
        if talk["session_id"] and talk["machine"] in holders:
            return talk["machine"] == machine
        rank = places.order_for(connection, self.config, talk["repo"])
        return machine == min(holders, key=lambda name: (rank(name), name))

    def claim(self, caller: Caller) -> Dict[str, Any]:
        now, machine = self.jobs.clock(), caller.machine
        with self.store.reading() as connection:
            if places.is_blocked(connection, machine):  # nor does it count as one that is listening
                return {"turn": None, "keep": self._keep(connection, machine, now)}
        with self._asked_lock:
            self._asked[machine] = now
        with self.store.reading() as connection:
            # Asked every few seconds by every machine, so a quiet answer takes no write lock.
            due = connection.execute("SELECT 1 FROM discussions_turns WHERE state = ? OR (state = ? AND lease_until < ?) LIMIT 1",
                                     (WAITING, RUNNING, now)).fetchone()
            if due is None:
                return {"turn": None, "keep": self._keep(connection, machine, now)}
        with self.store.transaction() as connection:
            self._settle(connection, now)
            answer: Dict[str, Any] = {"turn": None}
            if not connection.execute("SELECT 1 FROM discussions_turns WHERE machine = ? AND state = ?",
                                      (machine, RUNNING)).fetchone():
                workers, listening = self._workers(connection), self._listening(now)
                for turn in connection.execute("SELECT * FROM discussions_turns WHERE state = ? ORDER BY asked_at", (WAITING,)).fetchall():
                    talk = self._talk(connection, turn["talk_n"])
                    if self._may_take(connection, talk, machine, workers, listening, now):
                        answer["turn"] = self._give(connection, caller, talk, turn, workers, now)
                        break
            return dict(answer, keep=self._keep(connection, machine, now))

    def _keep(self, connection: sqlite3.Connection, machine: str, now: float) -> List[int]:
        """The discussions whose copy of the code this machine should not remove yet."""
        rows = connection.execute("SELECT n FROM discussions_talks WHERE machine = ? AND state = ? AND changed_at > ?",
                                  (machine, OPEN, now - self.settings["idle_hours"] * 3600))
        return [row["n"] for row in rows]

    def _give(self, connection: sqlite3.Connection, caller: Caller, talk: sqlite3.Row, turn: sqlite3.Row,
              workers: Dict[str, Tuple[float, set]], now: float) -> Dict[str, Any]:
        connection.execute("UPDATE discussions_turns SET state = ?, machine = ?, started_at = ?, lease_until = ? WHERE id = ?",
                           (RUNNING, caller.machine, now, now + self.settings["lease_seconds"], turn["id"]))
        resumes = talk["session_id"] is not None and talk["machine"] == caller.machine
        self._change_talk(connection, talk["n"], now, machine=caller.machine)
        self._record(connection, caller, "turn_started", talk["n"], now,
                     {"turn": turn["id"], "model": self.settings["model"]}, on_machine=caller.machine)
        repo = talk["repo"]
        return {"id": turn["id"], "model": self.settings["model"], "question": turn["question"],
                "discussion": {"n": talk["n"], "kind": talk["kind"], "title": talk["title"], "repo": repo,
                               "held": (repo or "").lower() in workers.get(caller.machine, (0, set()))[1]},
                "about": talk["about"],
                # A resumed session has read an earlier text of the task, or this one already.
                "about_changed": talk["session_about_sha256"] != talk["about_sha256"],
                "session_id": talk["session_id"] if resumes else None,
                "history": self._history(connection, talk["n"], turn["seq"]), "known": self._known(connection, repo, now)}

    def _history(self, connection: sqlite3.Connection, talk_n: int, before: int) -> List[Dict[str, str]]:
        """What was said so far, for a session that was not there. The newest that fit."""
        left, said = self.settings["history_max_chars"], []
        for row in connection.execute("SELECT question, answer FROM discussions_turns WHERE talk_n = ? AND seq < ? AND state = ?"
                                      " ORDER BY seq DESC", (talk_n, before, ANSWERED)):
            left -= len(row["question"]) + len(row["answer"])
            if left < 0:
                break
            said.append({"question": row["question"], "answer": row["answer"]})
        return said[::-1]

    def _known(self, connection: sqlite3.Connection, repo: Optional[str], now: float) -> List[Dict[str, str]]:
        rows = connection.execute("SELECT title, status FROM jobs WHERE repo = ? COLLATE NOCASE AND created_at > ?"
                                  " AND COALESCE(kind, ?) = ? ORDER BY created_at DESC LIMIT ?",
                                  (repo, now - self.settings["repo_jobs_days"] * DAY, KIND_CODE, KIND_CODE,
                                   self.settings["repo_jobs_shown"])) if repo else []
        return [{"title": row["title"], "state": row["status"].replace("_", " ")} for row in rows]

    def _own_turn(self, connection: sqlite3.Connection, caller: Caller, turn_id: Any, live: bool = True) -> sqlite3.Row:
        turn = connection.execute("SELECT * FROM discussions_turns WHERE id = ?", (turn_id,)).fetchone() \
            if isinstance(turn_id, str) and TURN_ID.match(turn_id) else None
        if turn is None:
            raise ServiceError(404, "discussion_turn_not_found")
        if turn["machine"] != caller.machine:
            raise ServiceError(403, "not_discussion_turn_owner")
        if live and turn["state"] != RUNNING:
            raise ServiceError(409, "discussion_turn_over", {"state": turn["state"]})
        return turn

    def renew(self, caller: Caller, turn_id: Any, body: Any) -> Dict[str, Any]:
        doing = self._line(self._only(body, ("doing",), "body")["doing"], "doing", self.limits["doing_max"], optional=True)
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            self._settle(connection, now)
        with self.store.transaction() as connection:
            turn = self._own_turn(connection, caller, turn_id)
            until = now + self.settings["lease_seconds"]
            connection.execute("UPDATE discussions_turns SET lease_until = ?, doing = COALESCE(?, doing) WHERE id = ?",
                               (until, doing, turn["id"]))
            return {"lease_until": until}

    def finish(self, caller: Caller, turn_id: Any, body: Any) -> Dict[str, Any]:
        given = self._only(body, FINISH, "body")
        self._one_of(given["outcome"], "outcome", (ANSWERED, FAILED))
        answered = given["outcome"] == ANSWERED
        self._line(given["note"], "note", self.limits["note_max"], optional=answered)
        stored = self._turn_facts(given)
        details: List[str] = []
        if answered:
            self._text(given["answer"], "answer", self.limits["answer_max"])
            details = [self._text(text, "details", self.limits["detail_max"]).strip()
                       for text in self._list(given["details"] or [], "details", 0, self.limits["suggested_max"])]
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            turn = self._own_turn(connection, caller, turn_id)
            if not answered:
                self._fail(connection, caller, turn, given["note"], now, **stored)
                return {"suggested": 0}
            self._end_turn(connection, turn, ANSWERED, now, answer=given["answer"], **stored)
            said = {" ".join(row["text"].lower().split()) for row in connection.execute(
                "SELECT text FROM discussions_details WHERE talk_n = ?", (turn["talk_n"],))}
            fresh = [text for text in dict.fromkeys(details) if " ".join(text.lower().split()) not in said]
            for text in fresh:
                self._new_detail(connection, turn["talk_n"], turn["id"], CLAUDE, text, SUGGESTED, now)
            self._change_talk(connection, turn["talk_n"], now, session_id=given["session_id"], read_sha=given["read_sha"],
                              session_about_sha256=turn["about_sha256"])
            self._record(connection, caller, "answered", turn["talk_n"], now, {
                "turn": turn["id"], "characters": len(given["answer"]), "sha256": _sha256(given["answer"]),
                "suggested": len(fresh), "resumed": given["resumed"], "read_sha": given["read_sha"]})
            return {"suggested": len(fresh)}

    def _turn_facts(self, given: Dict[str, Any]) -> Dict[str, Any]:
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
        if given["read_sha"] is not None and not validation.is_head_sha(given["read_sha"]):
            raise self.jobs._bad("read_sha", "head_sha")
        return {"generator": None if generator is None else json.dumps(generator, sort_keys=True),
                "session_id": given["session_id"], "read_sha": given["read_sha"],
                "resumed": int(self._boolean(given["resumed"], "resumed")) if given["resumed"] is not None else None,
                "cost_usd": self._number(given["cost_usd"], "cost_usd"),
                "duration_ms": self._number(given["duration_ms"], "duration_ms")}

    # ------------------------------------------------------------------ transcripts

    def _transcript_path(self, turn_id: str) -> str:
        return os.path.join(self.jobs.transcript_files.root_dir, "discussions", turn_id + ".jsonl")

    def store_transcript(self, caller: Caller, turn_id: Any, data: bytes) -> Dict[str, Any]:
        """Taken whatever the turn's state, as a job's is."""
        digest = hashlib.sha256(data).hexdigest()
        now = self.jobs.clock()
        with self.store.transaction() as connection:
            turn = self._own_turn(connection, caller, turn_id, live=False)
            if turn["transcript_sha256"] is not None and turn["transcript_sha256"] != digest:
                raise ServiceError(409, "discussion_record_conflict")
            if turn["transcript_sha256"] is None:
                self.jobs.transcript_files.write(self._transcript_path(turn["id"]), data)
                connection.execute("UPDATE discussions_turns SET transcript_bytes = ?, transcript_sha256 = ? WHERE id = ?",
                                   (len(data), digest, turn["id"]))
                self._record(connection, caller, "transcript_stored", turn["talk_n"], now,
                             {"turn": turn["id"], "bytes": len(data), "sha256": digest})
        return {"stored": {"bytes": len(data), "sha256": digest}}

    def read_transcript(self, turn_id: Any) -> bytes:
        with self.store.reading() as connection:
            turn = connection.execute("SELECT id FROM discussions_turns WHERE id = ? AND transcript_sha256 IS NOT NULL",
                                      (turn_id,)).fetchone()
        if turn is None:
            raise ServiceError(404, "transcript_not_found")
        return self.jobs.transcript_files.read(self._transcript_path(turn["id"]))

    # ------------------------------------------------------------------ reads

    def _summary(self, connection: sqlite3.Connection, talk: sqlite3.Row) -> Dict[str, Any]:
        turn = connection.execute("SELECT state FROM discussions_turns WHERE talk_n = ? ORDER BY seq DESC LIMIT 1",
                                  (talk["n"],)).fetchone()
        kept = [row["n"] for row in connection.execute(
            "SELECT n FROM discussions_details WHERE talk_n = ? AND state = ? ORDER BY n", (talk["n"], KEPT))]
        return {"n": talk["n"], "ref": "DS-%d" % talk["n"], "kind": talk["kind"], "about_ref": talk["about_ref"],
                "repo": talk["repo"], "title": talk["title"], "state": talk["state"], "opened_at": talk["opened_at"],
                "changed_at": talk["changed_at"], "last_turn": turn["state"] if turn else None, "kept": kept}

    def _shown(self, connection: sqlite3.Connection, talk: sqlite3.Row, now: float) -> Dict[str, Any]:
        workers, listening = self._workers(connection), self._listening(now)
        repo = (talk["repo"] or "").lower()
        holders = {name for name, (_, repos) in workers.items() if repo in repos}
        turns = connection.execute("SELECT * FROM discussions_turns WHERE talk_n = ? ORDER BY seq", (talk["n"],)).fetchall()
        details = connection.execute("SELECT * FROM discussions_details WHERE talk_n = ? ORDER BY n", (talk["n"],)).fetchall()
        return {
            "discussion": dict(self._summary(connection, talk), about=talk["about"], machine=talk["machine"],
                               read_sha=talk["read_sha"], reads_code=bool(holders),
                               listening=bool((holders or set(workers)) & listening)),
            "turns": [{key: turn[key] for key in ("id", "seq", "question", "asked_at", "state", "doing", "answer", "note",
                                                  "machine", "started_at", "ended_at", "cost_usd", "read_sha")} for turn in turns],
            "details": [{key: detail[key] for key in ("n", "turn_id", "author", "text", "replaces", "state", "job_id")}
                        for detail in details]}

    def read(self, number: Any) -> Dict[str, Any]:
        with self.store.reading() as connection:
            return self._shown(connection, self._talk(connection, number), self.jobs.clock())

    def latest(self) -> Dict[str, Any]:
        """Without the words. An open one is never the one left out."""
        with self.store.reading() as connection:
            rows = connection.execute("SELECT * FROM discussions_talks ORDER BY state = ? DESC, changed_at DESC LIMIT ?",
                                      (OPEN, self.settings["discussions_shown"])).fetchall()
            return {"discussions": [self._summary(connection, row) for row in rows]}
