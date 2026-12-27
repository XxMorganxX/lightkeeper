"""A fix (SPEC, Results and delivery): one session with every pull request of a batch that did not merge.

The session starts in a private folder that holds one detached worktree per pull request, each at
the commit that did not merge. It can write in those and in no clone's git folder, so it commits nothing:
after it ends the worker makes a new result of each by itself, kept in the folder of the job it belongs
to, and one that cannot be made does not hold back the others. Nothing is sent to GitHub: the owner reads
and accepts each result like any other. These functions take the Worker, as scout.py's do.
"""

from __future__ import annotations

import os
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from . import notes_server, results, run_settings
from .git_workspace import JOB_BRANCH_PATTERN, SHA_PATTERN, GitError, GitTampered, WorktreeRecord, is_safe_branch_name
from .pull_requests import is_pull_request_url
from .repos import is_github, same_slug, setup_command_for
from .run_folder import RunFolder

UPDATED, UNCHANGED = "updated", "unchanged"
CONFLICT_MARKERS = (b"<<<<<<< ", b">>>>>>> ")


def targets_problem(worker, job: Dict[str, Any]) -> Optional[str]:
    """Why this fix must not run here, or None. Its values reach git and gh only after this."""
    targets = job.get("targets")
    if not isinstance(targets, list) or not targets or not all(isinstance(t, dict) for t in targets):
        return worker.reason("bad_fix_targets")
    seen = set()
    for number, target in enumerate(targets, start=1):
        repo, fork, base = target.get("repo"), target.get("head_repo"), target.get("base_branch")
        if (target.get("n") != number or target.get("job") in seen or not is_github(repo)
                or not SHA_PATTERN.fullmatch(str(target.get("head_sha")))
                or not JOB_BRANCH_PATTERN.fullmatch(str(target.get("branch")))
                or not is_pull_request_url(target.get("pr_url"), repo)
                or type(target.get("attempt")) is not int or type(target.get("round")) is not int
                or target["branch"] != "lightkeeper/%s-%d" % (target["job"], target["attempt"])
                or (fork is not None and (not is_github(fork) or same_slug(fork, repo)))
                or (base is not None and not is_safe_branch_name(base))
                or not all(isinstance(target.get(key), str) for key in ("title", "reason", "order"))
                or not isinstance(target.get("facts"), dict)):
            return worker.reason("bad_fix_targets")
        seen.add(target["job"])
        if not worker.repos.is_still_there(repo):
            return worker.reason("repo_not_held", repo=repo)
    return None


def _folder_name(target: Dict[str, Any]) -> str:
    return "%d-%s" % (target["n"], target["repo"].split("/")[1])


def prepare(worker, job: Dict[str, Any]):
    """The folder, its worktrees and the work order. Any pull request that cannot be laid out fails
    the fix: a session that is told of one it cannot see would guess."""
    from .loop import PreparedRun, RoundFailed
    git, config = worker.git, worker.config
    folder = RunFolder.for_job(worker.state_dir, job["id"], job["attempt"])
    worker.set_aside_old_folder(folder)
    parent = os.path.join(worker.machine.worktrees_dir, "%s-%d" % (job["id"], job["attempt"]))
    if os.path.lexists(parent):
        raise RoundFailed(worker.note("preparation_failed", reason=worker.reason("reading_exists", path=parent)))
    session_id = str(uuid.uuid4())
    folder.create()
    # Written before anything is made, and after each worktree, so every exit removes them all.
    folder.write_meta({
        "job_id": job["id"], "attempt": job["attempt"], "round": 0, "repo": job["repo"], "kind": "fix",
        "machine": worker.machine_name, "session_id": session_id, "worktree": parent, "reading_dir": parent,
        "outbox_path": str(worker.outbox.path), "created_at": round(time.time(), 3), "fix_worktrees": [], "fixes": [],
        "read_roots": []})
    os.makedirs(parent, mode=0o700)
    records: List[WorktreeRecord] = []
    works: List[Dict[str, Any]] = []
    pending = None
    for target in job["targets"]:
        clone, path = None, os.path.join(parent, _folder_name(target))
        try:
            clone = worker.repos.clone(target["repo"])
            git.fetch(clone)
            base = target["base_branch"] or git.default_branch(clone)
            base_sha = git.remote_branch_sha(clone, base)
            git.fetch_branch(clone, worker.remote_for(clone, target["head_repo"]), target["branch"])
            if not git.has_commit(clone, target["head_sha"]):
                raise GitError(worker.reason("fix_commit_missing", head_sha=target["head_sha"]))
            # At the base first: a setup command runs outside the sandbox, so only on merged code.
            record = git.create_detached_worktree(clone, path, base_sha)
        except GitTampered as error:
            worker.record("worker.error", job["id"], step="git_check", reason=str(error), clone=clone)
            raise RoundFailed(worker.note("git_tampered", reason=str(error)))
        except (GitError, ValueError) as error:
            raise RoundFailed(worker.note("preparation_failed", reason="%s: %s" % (target["pr_url"], error)))
        records.append(record)
        folder.update_meta(fix_worktrees=[one.to_dict() for one in records], worktree_record=records[0].to_dict(),
                           reading_records=[one.to_dict() for one in records[1:]])
        worker.record("worker.worktree_created", job["id"], worktree=record.path, git_dir=record.git_dir, clone=clone,
                      branch=target["branch"], base_branch=base, base_sha=base_sha, target=target["job"])
        try:
            if setup_command_for(worker.machine, target["repo"]):
                pending = pending or worker.run_setup(PreparedRun(dict(job, repo=target["repo"]), folder, record,
                                                                  session_id, False, base, base_sha, ""))
            git.check_filters(record)
            git.checkout_detached(record, target["head_sha"])
            merges = git.merge_in_order(clone, base_sha, [(target["n"], target["head_sha"])])
            merging, conflicts = False, []
            if merges["conflicts"] or target["facts"].get("behind"):
                merging, conflicts = True, git.begin_merge(record, base_sha)
        except GitTampered as error:
            raise RoundFailed(worker.note("git_tampered", reason=str(error)))
        except (GitError, ValueError) as error:
            raise RoundFailed(worker.note("preparation_failed", reason="%s: %s" % (target["pr_url"], error)))
        works.append({"base": base, "base_sha": base_sha, "merging": merging, "conflicts": conflicts})
    folder.update_meta(fix_works=works)
    # The run's own record is the folder: it has no git of its own.
    whole = WorktreeRecord(parent, "", "", "", "", "", "")
    prepared = PreparedRun(job, folder, whole, session_id, False, "", "", "")
    prepared.pending_failure = pending
    try:
        notes = notes_server.notes_of(config)
        settings = run_settings.build_settings(
            config, run_settings.places_of(worker), worktree=parent, run_dir=str(folder.path), notes=notes,
            readable_paths=[record.main_git_dir for record in records], inner_worktrees=[r.path for r in records])
        run_settings.write_run_files(folder, config, settings, notes)
    except run_settings.SettingsError as error:
        raise RoundFailed(worker.note("preparation_failed", reason=str(error)))
    folder.write_text(folder.turn_path(0, "prompt"), work_order(config, parent, job, records, works))
    return prepared


def work_order(config, parent: str, job: Dict[str, Any], records, works) -> str:
    """The failures and the reviewers' words come from the job's own prompt, which the service
    screened. The rest is what the worker and GitHub's status fields say."""
    words, sections = config["fix_words"], []
    for target, record, work in zip(job["targets"], records, works):
        facts, lines = target["facts"], []
        if work["conflicts"]:
            lines.append(words["conflicts"].format(base=work["base"], files="\n".join("- " + f for f in work["conflicts"])))
        elif work["merging"]:
            lines.append(words["merged_base"].format(base=work["base"]))
        checks = [c for c in facts.get("checks") or [] if isinstance(c, dict)]
        if checks:
            lines.append(words["checks"].format(checks="\n".join("- %s: %s" % (c.get("name"), c.get("state")) for c in checks)))
        if facts.get("unread"):
            lines.append(words["unread"].format(reason=facts["unread"]))
        sections.append(config["fix_target_template"].format(
            n=target["n"], title=target["title"], folder=os.path.basename(record.path), repo=target["repo"],
            pr_url=target["pr_url"], base=work["base"], facts="\n\n".join(lines) or words["nothing"], order=target["order"]))
    return config["fix_work_order_template"].format(worktree=parent, prompt=job["prompt"], targets="\n\n".join(sections))


def _answers(turn) -> Dict[int, Dict[str, Any]]:
    answer = (turn.result or {}).get("structured_output")
    entries = answer.get("fixes") if isinstance(answer, dict) else None
    seen, complete = set(), {}
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or type(entry.get("n")) is not int:
            continue
        n = entry["n"]
        if n in seen:  # two answers for one pull request: neither counts
            complete.pop(n, None)
            continue
        seen.add(n)
        if _text(entry.get("summary")) and all(isinstance(entry.get(k), str) for k in ("change", "base_branch", "left")):
            complete[n] = entry
    return complete


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _unresolved(record: WorktreeRecord, files: List[str]) -> List[str]:
    found = []
    for name in files:
        path = os.path.join(record.path, name)
        if os.path.isfile(path) and not os.path.islink(path):
            with open(path, "rb") as handle:
                if any(line.startswith(CONFLICT_MARKERS) for line in handle):
                    found.append(name)
    return found


class _Left(Exception):
    """This pull request is not updated; the text says why, for the owner."""


def _make_one(worker, prepared, target, record, work, answer) -> Dict[str, Any]:
    from .loop import LeaseLost, RoundFailed
    git, config = worker.git, worker.config
    left, notes = _text(answer.get("left")), []  # type: ignore[var-annotated]
    folder = RunFolder.for_job(worker.state_dir, target["job"], target["attempt"])

    def as_it_was(*said: Any) -> Dict[str, Any]:
        return _entry(worker, target, UNCHANGED, None, None, list(said) + [left])
    try:
        worker.check_record(prepared, record)
        git.check_filters(record)
        if not folder.exists():
            raise _Left(worker.note("worktree_missing"))
        still = _unresolved(record, work["conflicts"])
        if still:
            raise _Left(worker.reason("fix_unresolved", files=", ".join(still[:10])))
        identity = worker.git_identity(target["repo"])
        if not identity:
            raise _Left(worker.note("no_git_identity"))
        subject = " ".join(_text(answer.get("change")).split())[: config["fix_subject_max_chars"]]
        message = config["fix_commit_message"].format(
            subject=subject or worker.reason("fix_subject"), job_id=prepared.job_id, target=target["job"])
        if work["merging"] or git.is_dirty(record):
            git.commit_all(record, message, identity["name"], identity["email"])
        base, bases = _new_base(worker, record, work, answer, notes, target["facts"].get("goes_into"))
        kept = results.kept_result(folder.read_meta(), target["head_sha"])
        job = {"id": target["job"], "repo": target["repo"], "title": target["title"], "attempt": target["attempt"],
               "delivered_sha": target["head_sha"]}
        head = git.head_sha(record)
        making = results.Work(job, folder, record, base or work["base"], bases + [
            work["base_sha"], kept and kept["base_sha"], git.merge_base(record.git_dir, work["base_sha"], head)],
            target["head_sha"], target["round"])
        made = results.one_commit(worker, making, message, identity, even_unchanged=base is not None)
        if not made.changed:
            return as_it_was(*notes, "" if left else _text(answer.get("summary")) or worker.reason("fix_no_answer"))
        results.keep(worker, prepared, making, made)
        summary = _text(answer.get("summary"))
        results.write_down(worker, prepared, making, made.head_sha, summary, [left] if left else [])
        if prepared.renewer is not None and prepared.renewer.lost_status is not None:
            raise LeaseLost()
    except (GitError, OSError, ValueError) as error:
        return as_it_was(worker.note("result_failed", reason=str(error)))
    except RoundFailed as failure:
        return as_it_was(failure.note)
    except _Left as problem:
        return as_it_was(str(problem))
    return _entry(worker, target, UPDATED, made.head_sha, base, [summary] + notes + [left])


def _new_base(worker, record, work, answer, notes, goes_into=None) -> Tuple[Optional[str], List[Optional[str]]]:
    """(the branch the pull request is to go into when that is another than now, and exists; the commits the result
    may then be built on). With none named by the session, one that goes into another branch than the job's is moved
    to the job's. The pull request itself is changed when the result is accepted, not here."""
    wanted = _text(answer.get("base_branch")) or work["base"]
    was = goes_into or work["base"]
    if wanted == was:
        return None, []
    try:
        if work["merging"] and wanted != work["base"]:
            raise GitError(worker.reason("fix_base_after_merge", base=work["base"]))
        if not is_safe_branch_name(wanted):
            raise GitError(worker.reason("bad_base_branch"))
        base_sha = worker.git.remote_branch_sha(record.clone, wanted)
    except (GitError, ValueError) as error:
        notes.append(worker.reason("fix_base_not_changed", base=wanted, reason=error))
        return None, []
    notes.append(worker.reason("fix_base_changed", base=wanted, was=was))
    head = worker.git.head_sha(record)
    try:
        if worker.git.merge_in_order(record.clone, base_sha, [(1, head)])["conflicts"]:
            notes.append(worker.reason("fix_base_conflicts", base=wanted))
    except (GitError, ValueError):
        pass  # only a remark: GitHub says so too when the merge is tried
    return wanted, [base_sha, worker.git.merge_base(record.git_dir, base_sha, head)]


def _entry(worker, target, result, head_sha, base, notes) -> Dict[str, Any]:
    note = " ".join(note for note in notes if note)
    return {"job": target["job"], "result": result, "head_sha": head_sha, "base_branch": base,
            "note": worker._cut(note, "note_max_chars") or None}


def left_as_it_was(entry: Dict[str, Any], note: str) -> Dict[str, Any]:
    """An answer whose result the service would not take."""
    return {"job": entry["job"], "result": UNCHANGED, "head_sha": None, "base_branch": None, "note": str(note)}


def make_results(worker, prepared, turn) -> Tuple[List[Dict[str, Any]], List[tuple]]:
    """Each pull request by itself: (the answers, the results to hand in). What is done is written down at once, so
    a restarted worker reports a result it already has."""
    meta = prepared.folder.read_meta()
    answers, entries = _answers(turn), []
    for target, values, work in zip(prepared.job["targets"], meta["fix_worktrees"], meta["fix_works"]):
        # A stray edit or a base merge the worker started is not a repair: without one whole answer, no result.
        if target["n"] not in answers:
            entries.append(_entry(worker, target, UNCHANGED, None, None, [worker.reason("fix_no_answer")]))
        else:
            entries.append(_make_one(worker, prepared, target, WorktreeRecord.from_dict(values), work,
                                     answers[target["n"]]))
        prepared.folder.update_meta(fixes=entries)
    return entries, made_of(worker, prepared.job, entries)


def made_of(worker, job: Dict[str, Any], entries: List[Dict[str, Any]]) -> List[tuple]:
    attempts = {target["job"]: target["attempt"] for target in job["targets"]}
    return [(entry["job"], RunFolder.for_job(worker.state_dir, entry["job"], attempts[entry["job"]]), entry["head_sha"])
            for entry in entries if entry["result"] == UPDATED]


def after_restart(worker, job: Dict[str, Any], meta: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """What the last process had made, or None when it had made nothing."""
    done = [entry for entry in meta.get("fixes") or [] if isinstance(entry, dict)]
    if not any(entry.get("result") == UPDATED for entry in done):
        return None
    named = {entry.get("job") for entry in done}
    return done + [_entry(worker, target, UNCHANGED, None, None, [worker.reason("fix_interrupted")])
                   for target in job["targets"] if target["job"] not in named]
