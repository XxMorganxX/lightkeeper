"""What a coding job rests on, as whoever wrote it saw the code (SPEC, Checks before and during a run).

The service keeps the places and where they came from. It cannot see a repo, so the worker is
the one that checks each quote before an agent reads it.
"""
import json

from . import validation

STATES = ("unchanged", "present", "changed", "unsupported")
PLACE_FIELDS = {"path", "line", "quote", "shows"}


def is_repo_path(value, maximum):
    return (validation.is_single_line_text(value, 1, maximum) and not value.startswith("/") and "\\" not in value
            and not {"", ".", "..", ".git"} & set(value.split("/")))


def problem(value, limits):
    """Which field of a premise is wrong, or None."""
    if not isinstance(value, dict) or set(value) != {"checked_sha", "seen"}:
        return "premise"
    if not validation.is_head_sha(value["checked_sha"]):
        return "premise.checked_sha"
    if not isinstance(value["seen"], list) or not 1 <= len(value["seen"]) <= limits["places_max"]:
        return "premise.seen"
    for place in value["seen"]:
        if not isinstance(place, dict) or set(place) != PLACE_FIELDS:
            return "premise.seen"
        if not is_repo_path(place["path"], limits["path_max"]):
            return "premise.seen.path"
        if type(place["line"]) is not int or not 1 <= place["line"] <= 10 ** 9:
            return "premise.seen.line"
        if not validation.is_text(place["quote"], 1, limits["quote_max"]):
            return "premise.seen.quote"
        if not validation.is_single_line_text(place["shows"], 1, limits["shows_max"]):
            return "premise.seen.shows"
    return None


def fit_quote(quote, maximum):
    """Whole lines only, so what is kept can still be found in the file."""
    kept = ""
    for line in quote.strip("\n").splitlines():
        longer = kept + "\n" + line if kept else line
        if len(longer) > maximum:
            break
        kept = longer
    return kept or quote.strip()[:maximum].splitlines()[0]


def from_evidence(checked_sha, evidence, limits):
    """A premise from evidence the service already holds, or None when it makes no valid one."""
    seen = []
    for entry in evidence[:limits["places_max"]]:
        if entry["quote"].strip():
            seen.append({"path": entry["path"], "line": entry.get("line", entry.get("line_start")),
                         "quote": fit_quote(entry["quote"], limits["quote_max"]),
                         "shows": " ".join(entry["shows"].split())[:limits["shows_max"]]})
    premise = {"checked_sha": checked_sha, "seen": seen}
    return None if problem(premise, limits) else premise


def texts_to_screen(job):
    """What someone wrote about each place. The quotes are code, and the worker checks them."""
    premise = job["premise"] if "premise" in job.keys() else None
    return [place["shows"] for place in json.loads(premise)["seen"]] if premise else []


def from_check(result, limits):
    """What a pre-flight check found out about where to look: the state, and files by name."""
    kept = {}
    found = result.get("premise")
    if isinstance(found, dict) and found.get("state") in STATES:
        kept["premise"] = found["state"]
    files = result.get("files_read")
    if isinstance(files, list):
        names = [name for name in files if is_repo_path(name, limits["path_max"])][:limits["files_read_max"]]
        if names:
            kept["files_read"] = names
    return kept
