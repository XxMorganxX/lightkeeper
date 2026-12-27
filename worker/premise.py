"""What a task rests on, compared with the code as it is now (SPEC, Checks before and during a run).

Whoever wrote the task quoted the lines that show the problem. This says whether those lines are
still there and what touched those files since, from git alone. It gives a fresh agent places to
start, never a verdict: unchanged lines do not prove the problem is still real.
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .git_workspace import Git, GitError
from .snapshot import find_quote, looks_secret

log = logging.getLogger(__name__)

UNCHANGED, PRESENT, CHANGED, UNSUPPORTED = "unchanged", "present", "changed", "unsupported"
SAME, ABSENT, FILE_GONE = "same", "absent", "file_gone"  # and PRESENT, for one place
LINE_CHARS = 300
NEVER_NAMED = (".env", ".netrc")


class _Commit:
    """The plain files of one commit, read from the object store."""

    def __init__(self, git: Git, clone: str, sha: str) -> None:
        self.git, self.clone = git, clone
        self.blobs = {path: blob for path, _, blob in git.tree_files(clone, sha)}

    def text(self, path: str) -> str:
        blob = self.blobs.get(path)
        return next(self.git.blobs(self.clone, [blob])).decode("utf-8", errors="replace") if blob else ""

    def line_of(self, path: str, quote: str, min_chars: int) -> Optional[int]:
        return find_quote(self.text(path), quote, min_chars)

    def around(self, path: str, line: int, length: int, context: int) -> List[str]:
        """The numbered lines at a place, so that reading it takes no tool call."""
        lines = self.text(path).splitlines()
        first = max(1, min(line, len(lines)) - context)
        return ["%d: %s" % (number, text[:LINE_CHARS])
                for number, text in enumerate(lines[first - 1:line + length - 1 + context], start=first)]


def look_again(git: Git, clone: str, premise: Dict[str, Any], base_sha: str, config: Any) -> Dict[str, Any]:
    """Each place that git can vouch for, what became of it, and the commits in between."""
    checked_sha = premise["checked_sha"]
    now = _Commit(git, clone, base_sha)
    # A commit this clone never had (a rewritten branch) can vouch for nothing.
    then = _Commit(git, clone, checked_sha) if git.has_commit(clone, checked_sha) else None
    places: List[Dict[str, Any]] = []
    for seen in premise["seen"]:
        path, quote = seen["path"], seen["quote"]
        if looks_secret(path, config):
            continue  # the lines around it would go into a prompt, past the sandbox's own rules
        line_then = then.line_of(path, quote, config["quote_min_chars"]) if then else None
        line_now = now.line_of(path, quote, config["quote_min_chars"])
        if line_then is None and line_now is None:
            continue  # never seen in the repo, so not evidence and not passed on
        if path not in now.blobs:
            found = FILE_GONE
        elif then and then.blobs.get(path) == now.blobs[path]:
            found = SAME
        else:
            found = PRESENT if line_now else ABSENT
        line = line_now or line_then
        places.append({"path": path, "line": line, "quote": quote, "shows": seen["shows"], "found": found,
                       "code_now": now.around(path, line, len(quote.splitlines()), config["premise_context_lines"])})
    kinds = {place["found"] for place in places}
    state = (UNSUPPORTED if not kinds else CHANGED if kinds & {ABSENT, FILE_GONE}
             else PRESENT if PRESENT in kinds else UNCHANGED)
    commits = None
    if then:
        commits = git.commits_touching(clone, checked_sha, base_sha, sorted({place["path"] for place in places}),
                                       config["premise_commits_max"]) if places else []
    return {"state": state, "checked_sha": checked_sha, "base_sha": base_sha, "places": places,
            "dropped": len(premise["seen"]) - len(places), "commits": commits}


def look(worker: Any, job: Dict[str, Any], clone: str, base_sha: str) -> Optional[Dict[str, Any]]:
    """`look_again` for a job, or None. A hint that cannot be worked out never stops the work."""
    if not job.get("premise"):
        return None
    try:
        return look_again(worker.git, clone, job["premise"], base_sha, worker.config)
    except (GitError, ValueError, KeyError, TypeError) as error:
        log.warning("the premise of %s could not be compared: %s", job.get("id"), error)
        return None


def record_of(found: Dict[str, Any]) -> Dict[str, Any]:
    """What is kept with the check: the quotes are already on the job."""
    return dict(found, places=[{key: place[key] for key in ("path", "line", "found")} for place in found["places"]])


def files_named(root: str, text: str, maximum: int) -> List[str]:
    """The files of the checkout that a text names, in the order it names them."""
    top = Path(root).resolve()
    names: List[str] = []
    for word in re.findall(r"[\w./@+-]+", text):
        name = os.path.normpath(word.rstrip("."))
        path = top / name
        if (name in names or name.startswith(("/", "..")) or ".git" in Path(name).parts
                or Path(name).name in NEVER_NAMED):
            continue
        try:
            if path.is_file() and path.resolve() == path:
                names.append(name)
        except (OSError, ValueError):
            continue
        if len(names) == maximum:
            break
    return names


def starting_points(worker: Any, job: Dict[str, Any], clone: str, base_sha: str) -> Optional[Dict[str, Any]]:
    """What a run is told about where to look: the premise, else the files pre-flight opened."""
    found = look(worker, job, clone, base_sha)
    if found and found["places"]:
        return {"how_to_use": worker.config["premise_guidance"], "premise": found}
    files = (job.get("preflight") or {}).get("files_read")
    if files:
        return {"how_to_use": worker.config["files_read_guidance"], "files": files}
    return None


def section(worker: Any, job: Dict[str, Any], clone: str, base_sha: str) -> str:
    """The same, as a part of a coding run's order. Quoted code cannot close it."""
    points = starting_points(worker, job, clone, base_sha)
    if not points:
        return ""
    guidance = points.pop("how_to_use")
    data = json.dumps(points, ensure_ascii=False).replace("<", "\\u003c")
    return worker.config["starting_points_template"].format(guidance=guidance, data=data)
