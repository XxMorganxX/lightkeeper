"""What a run made, as one commit that nobody but this machine and the service has seen (SPEC, Results and delivery).

One commit, because only the net change is shown before it is accepted. The commits an agent made on the way, and
its messages, could hold text that would leave with the result and that nobody was shown. The commit is built on
the base and, once something was delivered, on what was delivered, so a later delivery is always a fast-forward.

`freeze` makes the commit, keeps it as a bundle (bundles.py) and checks it. `hand_in` describes it from the bundle
and gives the service the change to show. Nothing here speaks to anything but the service.
"""

from __future__ import annotations

import fnmatch
import json
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

from . import bundles, leak_check
from .git_workspace import SHA_PATTERN, GitError, GitTampered, WorktreeRecord
from .run_folder import RunFolder
from .service_client import ServiceError

_PLAIN = ["--no-ext-diff", "--no-textconv", "--no-color", "--no-renames"]


class Work(NamedTuple):
    """One worktree whose changes become a result, and where they belong."""
    job: Dict[str, Any]           # id, repo, title, and delivered_sha when something of it was delivered
    folder: RunFolder             # the run's folder, where the result is kept
    record: WorktreeRecord
    base_branch: str
    bases: Sequence[Optional[str]]  # the commits it may be built on, the newest first
    since_sha: str                # what it went on from: without a change after it there is no result
    round: int


class Made(NamedTuple):
    head_sha: str
    base_sha: str
    changed: bool


def for_run(worker: Any, prepared: Any) -> Work:
    folder = RunFolder.for_job(worker.state_dir, prepared.job_id, prepared.job["attempt"])
    meta = folder.read_meta()
    return Work(prepared.job, folder, prepared.record, prepared.base_branch,
                [_present_base(worker, prepared.job["repo"], prepared.base_branch), meta.get("base_sha"),
                 meta.get("result_base_sha")], prepared.since_sha, prepared.round_number)


def _source_clone(worker: Any, repo: str) -> str:
    return worker.repos.clone(repo)


def _present_base(worker: Any, repo: str, branch: str) -> Optional[str]:
    """The base branch now. An agent may have merged it in, and then it is no part of the agent's change. When
    nobody answers, the base the run started from has to do."""
    try:
        return worker.git.remote_branch_sha(_source_clone(worker, repo), branch)
    except (GitError, ValueError):
        return None


def message_of(worker: Any, work: Work) -> str:
    title = " ".join(str(work.job["title"]).split())
    return worker.config["result_commit_message"].format(title=title, job_id=work.job["id"], attempt=work.job["attempt"],
                                                         round=work.round)


def one_commit(worker: Any, work: Work, message: str, identity: Dict[str, str], even_unchanged: bool = False) -> Made:
    """Everything in the worktree as one commit with our message. The worktree has nothing uncommitted."""
    git, record = worker.git, work.record

    def said(args: List[str], **more: Any) -> str:
        return git.run(record.git_dir, record.path, args, isolated=True, **more).stdout.strip()
    head = git.head_sha(record)
    base = next((sha for sha in work.bases if sha and SHA_PATTERN.match(sha) and git.is_ancestor(record.git_dir, sha, head)), None)
    if base is None:
        raise GitError("the commits no longer follow the one the work started from")
    changed = said(["rev-parse", work.since_sha + "^{tree}"]) != said(["rev-parse", head + "^{tree}"])
    result = work.since_sha
    if changed or even_unchanged:
        delivered = work.job.get("delivered_sha")
        parents = [delivered] if delivered else []
        if not delivered or not git.is_ancestor(record.git_dir, base, delivered):
            parents.append(base)
        result = said(["commit-tree", head + "^{tree}", "-m", message] + [word for sha in parents for word in ("-p", sha)],
                      extra_config=["user.name=" + identity["name"], "user.email=" + identity["email"]])
        if not SHA_PATTERN.match(result):
            raise GitError("git commit-tree gave no commit")
    if record.branch:
        said(["symbolic-ref", "HEAD", "refs/heads/" + record.branch])
    said(["reset", "--quiet", "--soft", result])
    return Made(result, base, changed or even_unchanged)


def commit_leftovers(worker: Any, prepared: Any, record: WorktreeRecord, message: str, identity: Dict[str, str]) -> Optional[str]:
    """What the session changed and did not commit, or None. A merge it left half done is no result."""
    git = worker.git
    if git.unmerged_paths(record):
        raise GitError("a merge was left with conflicts that are not resolved")
    if not git.is_dirty(record):
        return None
    sha = git.commit_all(record, message, identity["name"], identity["email"])
    worker.check_record(prepared, record)
    return sha


def freeze(worker: Any, prepared: Any, answer: Any = None, allow_unchanged: bool = False,
           even_unchanged: bool = False) -> Tuple[str, bool]:
    """(the result's commit, whether this round changed anything)."""
    from .loop import RoundFailed
    worker.check_workspace(prepared)
    identity = worker.git_identity(prepared.job["repo"])
    if not identity:
        raise RoundFailed(worker.note("no_git_identity"))
    try:
        sha = commit_leftovers(worker, prepared, prepared.record, worker.config["leftover_commit_message"].format(
            job_id=prepared.job_id, attempt=prepared.job["attempt"], round=prepared.round_number), identity)
        if sha:
            worker.record("worker.committed_leftovers", prepared.job_id, sha=sha, round=prepared.round_number)
        work = for_run(worker, prepared)
        made = one_commit(worker, work, message_of(worker, work), identity, even_unchanged=even_unchanged)
        if not made.changed:
            if not allow_unchanged:
                raise RoundFailed(worker.no_commit_note(answer))
            return made.head_sha, False
        keep(worker, prepared, work, made)
        worker.check_workspace(prepared)
        return made.head_sha, True
    except GitTampered as error:
        raise RoundFailed(worker.note("git_tampered", reason=str(error)))
    except GitError as error:
        raise RoundFailed(worker.note("result_failed", reason=str(error)))


def keep(worker: Any, prepared: Any, work: Work, made: Made) -> None:
    """The bundle, and what has to hold before the result is a result at all. One that fails is not kept."""
    git, folder = worker.git, work.folder
    bundles.write(git, work.record.git_dir, folder.path, made.head_sha, made.base_sha)
    try:
        with bundles.opened(git, _source_clone(worker, work.job["repo"]), folder.path, made.head_sha) as copy:
            check_ci_paths(worker, prepared, copy, made.head_sha, made.base_sha)
            check_leaks(worker, prepared, work, copy, made.head_sha, made.base_sha)
    except BaseException:
        bundles.path_of(folder.path, made.head_sha).unlink()
        raise
    entry = {"round": work.round, "head_sha": made.head_sha, "base_sha": made.base_sha, "base_branch": work.base_branch,
             "uploaded": False}
    kept = [one for one in folder.read_meta().get("results") or [] if one["head_sha"] != made.head_sha]
    folder.update_meta(results=kept + [entry], result_base_sha=made.base_sha)


def kept_result(meta: Dict[str, Any], head_sha: Any) -> Optional[Dict[str, Any]]:
    return next((one for one in meta.get("results") or [] if one["head_sha"] == head_sha), None)


# --- what may not be in it ----------------------------------------------------------------------


def ci_paths(config: Any, paths: Any) -> List[str]:
    protected = [entry.lower() for entry in config["ci_protected_paths"]]
    return sorted({path for path in paths
                   if any(path.lower().startswith(entry) if entry.endswith("/") else path.lower() == entry
                          for entry in protected)})


def touched_ci_paths(worker: Any, copy: str, head_sha: str, base_sha: str) -> List[str]:
    """CI files this result changes. What differs from only one of the commits it is built on came from another:
    a merged base brings its own, and what was delivered before was looked at then."""
    git, record = worker.git, bundles.as_record(copy)
    built_on = dict.fromkeys([base_sha] + bundles.parents(git, copy, head_sha))
    return ci_paths(worker.config, set.intersection(*(set(git.differing_paths(record, sha, head_sha)) for sha in built_on)))


def check_ci_paths(worker: Any, prepared: Any, copy: str, head_sha: str, base_sha: str) -> None:
    """A changed CI file runs with the repo's secrets as soon as it is pushed. Accepting a change is one thing and
    giving an agent those is another, so such a result is refused. Only you put CI files in, by hand."""
    from .loop import RoundFailed
    touched = touched_ci_paths(worker, copy, head_sha, base_sha)
    if touched:
        worker.record("worker.error", prepared.job_id, step="ci_check", reason="the run changed CI configuration",
                      paths=touched[:50], head_sha=head_sha)
        raise RoundFailed(worker.note("ci_config_changed", paths=", ".join(touched[:10])))


def check_leaks(worker: Any, prepared: Any, work: Work, copy: str, head_sha: str, base_sha: str, said: Sequence[str] = ()) -> None:
    """A result never holds words that a session of this job read in the owner's notes."""
    from .loop import RoundFailed
    job = prepared.job
    words = [str(job.get("title") or ""), str(job.get("prompt") or ""), str(prepared.feedback or "")]
    for target in job.get("targets") or []:
        words += [target["title"], target["reason"], target["order"]]
    known = list(dict.fromkeys([base_sha] + ([work.job["delivered_sha"]] if work.job.get("delivered_sha") else [])))
    # The notes were read by the sessions of the job that did the work: for a fix that is another than the result's.
    read_in = RunFolder.for_job(worker.state_dir, prepared.job_id, job["attempt"])
    leak = leak_check.find(worker.git, read_in, bundles.as_record(copy), head_sha, known,
                           [(worker.reason("leak_summary"), text) for text in said if text], words,
                           worker.config["notes_server_words"]["leak_words"])
    if not leak.places and not leak.unrecorded:
        return
    places = [worker.reason("leak_place", place=place, note=note) for place, note in leak.places[:10]]
    if leak.unrecorded:
        places.append(worker.reason("leak_unrecorded", count=leak.unrecorded))
    shown = "; ".join(places)
    worker.record("worker.leak_blocked", prepared.job_id, places=shown, head_sha=head_sha,
                  found=[{"place": place, "note": note} for place, note in leak.places[:50]], unrecorded=leak.unrecorded)
    raise RoundFailed(worker.note("notes_leak", places=shown))


# --- what is shown before it is accepted --------------------------------------------------------


def describe(worker: Any, copy: str, base_sha: str, head_sha: str) -> Dict[str, Any]:
    git, config = worker.git, worker.config
    files = []
    for entry in git.run(copy, copy, ["diff", "--numstat", "-z"] + _PLAIN + [base_sha, head_sha], isolated=True).stdout.split("\0"):
        if entry:
            added, removed, path = entry.split("\t", 2)
            files.append({"path": path, "added": _count(added), "removed": _count(removed)})
    diff, cut = git.first_bytes(copy, ["diff"] + _PLAIN + [base_sha, head_sha], config["diff_max_bytes"])
    if cut:
        diff = diff[:diff.rfind(b"\n") + 1]
    limits = config["result_limits"]
    sensitive = sorted(file["path"] for file in files if is_sensitive(config, file["path"]))
    return {"files": files[:limits["files_max"]], "sensitive_paths": sensitive[:limits["sensitive_max"]],
            "diff": diff.decode("utf-8", "replace"), "diff_truncated": cut or len(files) > limits["files_max"]
            or len(sensitive) > limits["sensitive_max"]}


def _count(number: str) -> Optional[int]:
    """None for a file that is not text, where git counts no lines."""
    return int(number) if number.isdigit() else None


def is_sensitive(config: Any, path: str) -> bool:
    """Would it run, or steer a tool, by itself once pushed or opened? It is only marked, for whoever reads the
    change. A pattern without a slash is for the name of the file or of any folder above it; one with a slash is
    for the end of the path."""
    path = path.lower()
    return any(fnmatch.fnmatchcase("/" + path, "*/" + pattern) if "/" in pattern
               else any(fnmatch.fnmatchcase(part, pattern) for part in path.split("/"))
               for pattern in config["sensitive_paths"])


def _to_fit(body: Dict[str, Any], maximum: int) -> Dict[str, Any]:
    """A diff of odd characters grows a lot as JSON. It is cut until the whole fits."""
    while len(json.dumps(body, ensure_ascii=False).encode("utf-8", "surrogatepass")) > maximum and body["diff"]:
        half = body["diff"][: len(body["diff"]) // 2]
        body = dict(body, diff=half[: half.rfind("\n") + 1], diff_truncated=True)
    return body


def body_of(worker: Any, prepared: Any, work: Work, entry: Dict[str, Any], summary: str, remaining: Sequence[str]) -> Dict[str, Any]:
    git, head, base = worker.git, entry["head_sha"], entry["base_sha"]
    limits = worker.config["result_limits"]
    with bundles.opened(git, _source_clone(worker, work.job["repo"]), work.folder.path, head) as copy:
        check_leaks(worker, prepared, work, copy, head, base, said=[summary] + list(remaining))
        message = git.run(copy, copy, ["log", "-1", "--no-show-signature", "--format=%B", head], isolated=True).stdout.strip()
        left = [one[: limits["remaining_item_max"]] for one in remaining]
        if len(left) > limits["remaining_max"]:  # said, so that nobody takes the list for the whole of it
            cut = len(left) - limits["remaining_max"] + 1
            left = left[: limits["remaining_max"] - 1] + [worker.config["remaining_cut"].format(count=cut)]
        body = {"attempt": work.job["attempt"], "round": entry["round"], "base_branch": entry["base_branch"], "base_sha": base,
                "head_sha": head, "title": " ".join(str(work.job["title"]).split()), "message": message,
                "summary": summary[: limits["summary_max"]], "remaining": left}
        body.update(describe(worker, copy, base, head))
    # A name or a line that is not UTF-8 cannot be sent as JSON.
    body = json.loads(json.dumps(body).encode("ascii").decode("ascii"), object_hook=_sendable)
    return _to_fit(body, worker.config["result_max_bytes"])


def _sendable(values: Dict[str, Any]) -> Dict[str, Any]:
    def clean(value: Any) -> Any:
        if isinstance(value, str):
            return value.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
        return [clean(one) for one in value] if isinstance(value, list) else value
    return {key: clean(value) for key, value in values.items()}


def body_path(folder: RunFolder, head_sha: str) -> Any:
    return bundles.path_of(folder.path, head_sha).with_suffix(".json")


def words_of(run: Dict[str, Any], answer: Any) -> Tuple[str, List[str]]:
    """(the run's own summary, what it says is left), from its structured answer. Its private account stays out."""
    summary = run.get("final_response") if run.get("final_response_source") == "answer" else None
    said = answer if isinstance(answer, dict) else {}
    return summary or "", [text for name in ("blockers", "remaining_work", "follow_ups") for text in said.get(name) or []
                           if isinstance(text, str) and text.strip()]


def prepare_hand_in(worker: Any, prepared: Any, head_sha: str, run: Dict[str, Any], answer: Any) -> None:
    folder = RunFolder.for_job(worker.state_dir, prepared.job_id, prepared.job["attempt"])
    work = Work(prepared.job, folder, prepared.record, prepared.base_branch, (), prepared.since_sha, prepared.round_number)
    write_down(worker, prepared, work, head_sha, *words_of(run, answer))


def write_down(worker: Any, prepared: Any, work: Work, head_sha: str, summary: str, remaining: Sequence[str]) -> None:
    """The change as it will be shown, written down first: a worker that restarts sends the same."""
    entry = kept_result(work.folder.read_meta(), head_sha)
    if entry is None:
        raise GitError("the result %s is not on this machine any more" % head_sha)
    path = body_path(work.folder, head_sha)
    if path.is_file():
        return
    body = body_of(worker, prepared, work, entry, summary, remaining)
    work.folder.write_text(path, json.dumps(body, ensure_ascii=False))
    counted = [file for file in body["files"] if file["added"] is not None]
    worker.record("worker.result_made", work.job["id"], head_sha=head_sha, base_sha=entry["base_sha"], round=entry["round"],
                  files=len(body["files"]), added=sum(file["added"] for file in counted),
                  removed=sum(file["removed"] for file in counted), sensitive=len(body["sensitive_paths"]),
                  diff_truncated=body["diff_truncated"])


def upload(worker: Any, job_id: str, folder: RunFolder, head_sha: str) -> None:
    """Give the service the change. Sent twice it is the same bytes, which the service knows."""
    entry = kept_result(folder.read_meta(), head_sha)
    if entry is None or entry["uploaded"]:
        return
    worker.client.put_result(job_id, json.loads(body_path(folder, head_sha).read_text(encoding="utf-8")))
    folder.update_meta(results=[dict(one, uploaded=True) if one["head_sha"] == head_sha else one
                                for one in folder.read_meta()["results"]])


def refused(worker: Any, job_id: str, error: ServiceError) -> Any:
    worker.record("worker.error", job_id, step="result", reason=str(error), code=error.code, status=error.status)
    return worker.note("result_refused", reason=error.message or error.code)


# --- going on from one --------------------------------------------------------------------------


def go_back_to(worker: Any, record: WorktreeRecord, folder: RunFolder, job: Dict[str, Any], sha: str) -> None:
    """The worktree as it was at `sha`, a result that was seen. What a stopped or failed round left behind would
    otherwise come back inside the next result. Ignored files stay: installed packages."""
    git = worker.git
    if not git.has_commit(record.clone, sha):
        bring(worker, record, folder, job, sha)
    git.check_filters(record)
    git.put_back(record, sha)


def bring(worker: Any, record: WorktreeRecord, folder: RunFolder, job: Dict[str, Any], sha: str) -> None:
    """A fix made the commit, or somebody added to the pull request on GitHub."""
    git = worker.git
    if bundles.path_of(folder.path, sha).is_file():
        # Its base may be newer than what the run's clone has.
        base = kept_result(folder.read_meta(), sha)
        if base and not git.has_commit(record.clone, base["base_sha"]):
            git.fetch_base(record.clone, _source_clone(worker, job["repo"]), base["base_branch"])
        bundles.bring_into(git, record.git_dir, folder.path, sha)
    else:
        git.fetch(record.clone)
        git.fetch_branch(record.clone, worker.remote_for(record.clone, job.get("head_repo")), job["branch"])
    if not git.has_commit(record.clone, sha):
        raise GitError(worker.reason("commit_missing", head_sha=sha))
