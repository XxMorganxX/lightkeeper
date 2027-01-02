"""What failed and waits on someone (SPEC, When something fails).

One list, made from the service's own tables on every read. Nothing here stores or changes anything,
so an item is gone as soon as what it is about has changed. `what` and `next` are words from config
`attention`; `why` can quote a worker or an agent, and whoever shows it shows it as text.
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Dict, Iterator, List, Mapping, Optional

from queue_service import background, fixes, merge_repair, merge_watch, modules, owner_settings, places, preflight, refresh
from queue_service.errors import render_template
from queue_service.states import MERGED, RESTING

Item = Dict[str, Any]
_MARKS = re.compile(r"[*`#]+")


def one_line(text: Any, limit: int) -> str:
    """The first sentences of a reason, on one line."""
    line = " ".join(_MARKS.sub("", str(text or "")).split())
    return line if len(line) <= limit else line[:limit].rsplit(" ", 1)[0] + "…"


class _Reader:
    def __init__(self, db: sqlite3.Connection, config: Mapping[str, Any], now: float) -> None:
        self.db, self.config, self.now = db, config, now
        self.settings = config["attention"]
        self.workers = [dict(row, held={repo.lower() for repo in json.loads(row["repos"])},
                             on=row["last_seen"] >= now - config["worker_offline_after_seconds"])
                        for row in db.execute("SELECT * FROM workers ORDER BY machine")]

    def item(self, words: str, key: str, at: float, why: Any = "", job: Optional[sqlite3.Row] = None,
             actions: Optional[List[str]] = None, kind: Optional[str] = None, **given: Any) -> Item:
        said = self.settings["words"][words]
        fields = {"machine": "-", "repo": "-", "title": "-"}
        if job is not None:
            fields.update({name: job[name] or "-" for name in fields})
        fields.update({name: value for name, value in given.items() if value is not None})
        actions = said["actions"] if actions is None else actions

        def shown(name: str) -> Optional[str]:
            return None if fields[name] == "-" else fields[name]
        return {"key": key, "kind": kind or words, "at": at, "title": shown("title") or render_template(said["what"], fields),
                "repo": shown("repo"), "machine": shown("machine"), "job": job["id"] if job is not None else None,
                "ref": given.get("ref"), "what": render_template(said["what"], fields),
                "why": one_line(why, self.settings["why_max"]), "next": render_template(said["next"], fields),
                "action": actions[0], "actions": actions, "base": given.get("base"), "head_sha": job["head_sha"] if job is not None else None,
                "digest": given.get("digest")}

    def last_event(self, job: sqlite3.Row, *kinds: str) -> Optional[sqlite3.Row]:
        """The newest of these events in the job's current attempt."""
        return self.db.execute(
            "SELECT seq, received_at, round, kind, detail FROM events WHERE job_id = ? AND attempt = ? AND kind IN (%s)"
            " ORDER BY seq DESC LIMIT 1" % ", ".join("?" for _ in kinds), (job["id"], job["attempt"]) + kinds).fetchone()

    def repaired(self, job: sqlite3.Row, item: Item) -> Item:
        """With what the service itself tried to get it merged."""
        tried = merge_repair.tried_words(self.config, self.db, job)
        if tried:
            item["what"] += " " + tried
        return item

    # --- jobs

    def replaced(self, job: sqlite3.Row) -> bool:
        """A newer job is for the same thing, so this failure is history."""
        if job["kind"] == "check":
            return self.db.execute("SELECT 1 FROM jobs WHERE parent_job = ? AND kind = 'check' AND rowid > ? LIMIT 1",
                                   (job["parent_job"], job["n"])).fetchone() is not None
        if job["task_ref"]:
            where, values = "task_ref = ?", (job["task_ref"],)
        else:
            where, values = "repo = ? COLLATE NOCASE AND title = ?", (job["repo"], job["title"])
        return self.db.execute("SELECT 1 FROM jobs WHERE %s AND kind IS ? AND rowid > ? LIMIT 1" % where,
                               values + (job["kind"], job["n"])).fetchone() is not None

    def failed_runs(self) -> Iterator[Item]:
        # A fix that failed gave its pull requests back, and each of those is on the list itself.
        for job in self.db.execute("SELECT rowid AS n, * FROM jobs WHERE status = 'failed' AND kind IS NOT 'fix'").fetchall():
            if self.replaced(job):
                continue
            outcome = self.db.execute(
                "SELECT failure_mode, self_report FROM run_outcomes WHERE job_id = ? AND attempt = ? ORDER BY round DESC LIMIT 1",
                (job["id"], job["attempt"])).fetchone()
            mode = outcome["failure_mode"] if outcome else None
            if mode == "no_new_commit" and (json.loads(outcome["self_report"] or "null") or {}).get("status") == "done":
                mode = "nothing_to_change"
            words = "run_failed." + str(mode)
            event = self.last_event(job, "run.failed")
            stopped = json.loads(event["detail"]).get("retry_stopped") if event else None
            tries = (json.loads(job["recovery"] or "{}").get("counts") or {}).values()
            item = self.item(words if words in self.settings["words"] else "run_failed", "run_failed:%s:%d" % (job["id"], job["attempt"]),
                             event["received_at"] if event else job["updated_at"], job["note"], job, kind="run_failed")
            if sum(tries):
                item["what"] += " " + render_template(self.settings["tried_again"], {"times": sum(tries)})
            elif stopped:
                item["what"] += " " + stopped
            yield item

    def results(self) -> Iterator[Item]:
        for job in self.db.execute("SELECT * FROM jobs WHERE status IN (?, ?) AND fix_job IS NULL", RESTING).fetchall():
            look = merge_watch.kept(self.db, job)
            stops = [one for one in look["stops"] if one["kind"] != "checks_pending" and not one.get("by_itself")] if look else []
            if stops:
                yield self.repaired(job, self.stopped(job, look, stops))
                continue
            reason = fixes.failed_merge(self.db, job)
            event = self.last_event(job, "job.merge_failed") if reason is not None else None
            seen = json.loads(event["detail"]) if event else {}
            if event and look and look["looked_at"] >= event["received_at"] and seen.get("problem") in merge_watch.KINDS:
                reason = None  # what refused it is gone: it waits on Review & merge like any other
            if reason is not None and not fixes.checks_running(self.db, job):
                words = "merge_failed" if fixes.not_fixable(self.db, job)[0] is None else "merge_failed.by_hand"
                if seen.get("problem") == "needs_reason":
                    words = "merge_failed.needs_reason"
                if seen.get("state") == MERGED and (job["graph_version"] or seen["problem"] != "base_mismatch"):
                    words = "merge_failed.merged_otherwise"
                elif not job["graph_version"]:
                    if seen.get("problem") == "base_mismatch":
                        words = "merge_failed.merged_elsewhere" if seen["state"] == MERGED else "merge_failed.other_base"
                    elif seen.get("problem") == "not_open":
                        words = "merge_failed.closed"
                yield self.repaired(job, self.item(words, "merge_failed:%d" % event["seq"], event["received_at"], reason, job,
                                                   kind="merge_failed", base=seen.get("actual"), expected=seen.get("expected")))
                continue
            event = self.last_event(job, "run.failed", "run.ready", "graph.settled", "job.round_stopped", "job.delivery_failed",
                                    "job.delivery_withdrawn", "job.delivered")
            if event and event["kind"] == "job.delivery_failed":
                seen = json.loads(event["detail"])
                words = "delivery_failed." + str(seen["problem"])
                yield self.item(words if words in self.settings["words"] else "delivery_failed", "delivery_failed:%d" % event["seq"],
                                event["received_at"], seen["reason"], job, kind="delivery_failed", branch=job["branch"])
            elif event and event["kind"] == "run.failed" and event["round"] == job["round"]:
                yield self.item("round_failed.refresh" if refresh.of(job) else "round_failed", "round_failed:%d" % event["seq"],
                                event["received_at"], job["note"], job, kind="round_failed")
            elif event and event["kind"] == "graph.settled" and event["round"] == job["round"] and refresh.of(job):
                yield self.item("round_failed.refresh", "round_failed:%d" % event["seq"], event["received_at"], job["note"], job,
                                kind="round_failed")

    def stopped(self, job: sqlite3.Row, look: Mapping[str, Any], stops: List[Dict[str, Any]]) -> Item:
        """What stands in the way of its merge, pressed or not. The first stop has the first press."""
        first = stops[0]
        words = "merge_stopped." + first["kind"]
        if job["graph_version"] and first["kind"] in merge_watch.RUN_AGAIN:
            words += ".verified"
        cannot = set()
        # Accepting a branch presses Merge, so it is offered only when nothing else stops that, and never for a
        # branch the settings say work does not go into.
        base = first.get("base")
        # A checked run's merge takes no other branch either.
        if len(stops) > 1 or job["graph_version"] or (base and merge_watch.base_for(self.config, job["repo"], base) != base):
            cannot.add("accept_base")
        if fixes.not_fixable(self.db, job)[0] is not None:
            cannot.add("fix")
        actions = [name for name in self.settings["words"][words]["actions"] if name not in cannot]
        if actions == ["open"] and first["kind"] in merge_watch.FIXABLE:
            words = "merge_stopped.by_hand"
        elif first["kind"] == "other_base" and actions != self.settings["words"][words]["actions"]:
            words += ".session" if "fix" in actions else ".yourself"  # they name only the presses that are there
        return self.item(words, "merge_stopped:%s:%s:%s" % (job["id"], first["kind"], job["head_sha"][:8]), look["since"],
                         " ".join(one["text"] for one in stops), job, actions=actions, kind="merge_stopped", base=base,
                         expected=first.get("expected"))

    def unanswered(self) -> Iterator[Item]:
        silence = merge_watch.silence(self.db, self.config["pull_request_look"], self.now)
        if silence:
            yield self.item("merge_watch_silent", "merge_watch_silent:%d" % silence["at"], silence["at"], silence["why"])

    def stalled(self) -> Iterator[Item]:
        for job in self.db.execute("SELECT * FROM jobs WHERE status = 'running' AND lease_until < ?",
                                   (self.now - self.settings["stalled_after_seconds"],)).fetchall():
            on = any(worker["on"] for worker in self.workers if worker["machine"] == job["machine"])
            yield self.item("stalled.on" if on else "stalled", "stalled:%s:%d:%d" % (job["id"], job["attempt"], job["round"]),
                            job["lease_until"], "", job, kind="stalled")

    def waiting_deliveries(self) -> Iterator[Item]:
        """Accepted, and the machine that has the result does not come for it."""
        for job in self.db.execute("SELECT * FROM jobs WHERE status = 'delivering' AND (lease_until IS NULL OR lease_until < ?)"
                                   " AND updated_at < ?", (self.now, self.now - self.settings["unclaimed_after_seconds"])).fetchall():
            on = any(worker["on"] for worker in self.workers if worker["machine"] == job["machine"])
            # Once a machine began with it, nobody can say what has left, so it cannot be taken back any more.
            actions = ["withdraw", "requeue", "open"] if job["lease_until"] is None else ["requeue", "open"]
            yield self.item("delivery_waiting.on" if on else "delivery_waiting", "delivery_waiting:%s:%s" % (job["id"], job["head_sha"]),
                            job["updated_at"], "", job, kind="delivery_waiting", actions=actions)

    def cannot_start(self) -> Iterator[Item]:
        settings = self.settings
        for job in self.db.execute("SELECT * FROM jobs WHERE status IN ('queued', 'changes_requested') AND updated_at < ?",
                                   (self.now - settings["unclaimed_after_seconds"],)).fetchall():
            wanted = job["pin_machine"] if job["status"] == "queued" else job["machine"]
            holds = [w for w in self.workers if job["repo"].lower() in w["held"] and wanted in (None, w["machine"])]
            running = [w for w in holds if w["on"]]
            key = "cannot_start:%s:%d:%d" % (job["id"], job["attempt"], job["round"])
            if not holds:
                yield self.item("cannot_start.no_machine", key, job["updated_at"], "", job, kind="cannot_start",
                                machine=wanted or None)
            elif not running:
                names = " and ".join(w["machine"] for w in holds)
                yield self.item("cannot_start.off", key, job["updated_at"], "", job, kind="cannot_start", machine=names)
            elif job["updated_at"] < self.now - settings["ignored_after_seconds"]:
                free = [w["machine"] for w in running if places.of(self.db, w["machine"], self.now).takes_work]
                if free:
                    yield self.item("cannot_start.ignored", key, job["updated_at"], "", job, kind="cannot_start", machine=free[0])

    def failed_checks(self) -> Iterator[Item]:
        for job in self.db.execute("SELECT * FROM jobs WHERE status = 'held' AND preflight IS NOT NULL").fetchall():
            state = preflight.state(job)
            if state.get("held") and state.get("error"):
                yield self.item("check_failed", "check_failed:%s:%s" % (job["id"], state["digest"]), job["updated_at"],
                                state.get("reason"), job, digest=state["digest"])

    # --- everything else

    def scouts(self) -> Iterator[Item]:
        """The last look of a scout at a project, when it failed. A newer one that works clears it."""
        for run in self.db.execute(
                "SELECT r.*, a.name FROM scout_runs r JOIN scouts a ON a.id = r.agent_id WHERE r.status = 'failed'"
                " AND a.removed_at IS NULL AND a.enabled = 1 AND NOT EXISTS (SELECT 1 FROM scout_runs later WHERE"
                " later.agent_id = r.agent_id AND later.project IS r.project AND later.status != 'cancelled'"
                " AND later.rowid > r.rowid)").fetchall():
            yield self.item("scout_failed", "scout_failed:" + run["id"], run["ended_at"] or run["requested_at"], run["note"],
                            title=run["name"], repo=run["project"], machine=run["machine"], ref="scouts:" + run["id"])

    def of_modules(self) -> Iterator[Item]:
        for module in modules.installed():
            waiting = module.failures(self.db) if module.failures else []
            if module.tasks:
                waiting = waiting + module.tasks.waiting(self.db, self.config, self.now)
            for found in waiting:
                yield self.item(found["words"], "%s:%s:%s" % (found["words"], found["ref"], int(found["at"])), found["at"],
                                found["why"], title=found["title"], ref=found["ref"], repo=found.get("repo"),
                                source=found.get("source"))

    def machines(self) -> Iterator[Item]:
        for worker in self.workers:
            # Room first: with the sign-in gone the isolation check cannot run either, and that is what to put right.
            if worker["on"] and not worker["has_room"]:
                yield self.item("machine", "machine:%s:%s" % (worker["machine"], worker["waiting_for"] or "-"), self.now,
                                worker["waiting_for"], machine=worker["machine"])
            elif worker["on"] and worker["state"] != places.READY:
                yield self.item("machine.blocked", "machine:%s:blocked:%s" % (worker["machine"], worker["reason"] or "-"), self.now,
                                worker["reason"], kind="machine", machine=worker["machine"])

    def keys(self) -> Iterator[Item]:
        """A key that ends soon, while there is time, and a machine whose key has ended: it has stopped."""
        soon = self.now + self.config["keys"]["expiring_days"] * 86400
        for key in self.db.execute("SELECT * FROM api_keys WHERE revoked_at IS NULL AND expires_at < ?", (soon,)).fetchall():
            over = key["expires_at"] <= self.now
            if over and key["role"] != "worker":
                continue
            left = max(1, int((key["expires_at"] - self.now) / 86400 + 0.999))
            yield self.item("key_ended" if over else "key_ending", "key:%s:%s" % (key["name"], "ended" if over else "ending"),
                            key["expires_at"] if over else self.now, key["note"], title=key["name"], machine=key["machine"],
                            days="1 day" if left == 1 else "%d days" % left)

    def owner_settings(self) -> Iterator[Item]:
        since = owner_settings.refused_since(self.db)
        if since is not None:
            yield self.item("settings_refused", "settings_refused:%d" % since, since)

    def background(self) -> Iterator[Item]:
        settings = self.settings["background"]
        off = background.switched_off(self.db, self.config["triage_default_mode"])
        for found in background.troubles(self.db, self.now, settings, off):
            yield self.item(found["words"], "%s:%s:%d" % (found["words"], found["role"], found["at"]), found["at"], found["why"],
                            name=settings["names"].get(found["role"], found["role"]))

    def read(self) -> List[Item]:
        found: List[Item] = []
        for part in (self.failed_runs, self.results, self.stalled, self.waiting_deliveries, self.cannot_start, self.failed_checks,
                     self.unanswered,
                     self.scouts, self.of_modules, self.machines, self.keys, self.owner_settings, self.background):
            found += part()
        return sorted(found, key=lambda item: -item["at"])


def read(db: sqlite3.Connection, config: Mapping[str, Any], now: float) -> Dict[str, Any]:
    found = _Reader(db, config, now).read()
    return {"items": found[: config["attention"]["items_max"]], "count": len(found)}
