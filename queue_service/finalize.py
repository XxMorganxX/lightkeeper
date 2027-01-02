"""What a run leaves open, and what the step before handing in came to (SPEC, Checks before and during a run).

Plain functions over the recorded steps and one answer. Code reads what every step left open, so that nothing is
lost because a later step did not repeat it, and holds the last session's account against that list and against the
commands its transcript shows."""
import json
import re

from .research import sha256_of

FOLLOW_UP_KINDS = ("gap", "decision", "trade-off", "information")
STATUSES = ("done", "not_needed", "follow_up")
# Of a step that has to come before the merge: only the owner can take it. It stays in the way of the merge.
OWNER = "owner"
RESULTS = ("passed", "failed", "not_run")
# Not one a session may answer: code alone says that a failed check was failing before the change.
BEFORE = "failed_before"
# What an implement answer holds that is still open, or worth knowing, when the step is over.
SAID_BY_IMPLEMENT = (("remaining_work", "remaining_work"), ("blockers", "blocker"), ("follow_ups", "follow_up"),
                     ("risks", "risk"))


def cut(text, limit):
    text = str(text or "").strip()
    return text if len(text) <= limit else text[:limit - 1] + "\u2026"


def one_line(text, limit):
    return cut(" ".join(str(text or "").split()), limit)


def texts(value):
    return [item for item in value if isinstance(item, str) and item.strip()] if isinstance(value, list) else []


def records(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def gap_id(kind, text, limit):
    return sha256_of([kind, cut(text, limit)])[:12]


def gaps_of(steps, limit):
    """[{id, kind, seq, text}] of everything the steps left open. None is dropped for its number; a long one is cut,
    and the whole of it stays in its step."""
    steps = [step for step in steps if step["node"] != "learn"]  # the look back leaves nothing open
    found = {}

    def add(kind, step, text, blocks=False):
        text = cut(text, limit)
        if text:
            identity = gap_id(kind, text, limit)
            gap = found.setdefault(identity, dict(id=identity, kind=kind, seq=step["seq"], text=text))
            if blocks:
                gap["blocks"] = True
    for step in steps:
        if step["node"] not in ("implement", "refresh"):
            continue
        out = step.get("implementation") or step["output"]
        for field, kind in SAID_BY_IMPLEMENT:
            for text in texts(out.get(field)):
                add(kind, step, text)
        for action in records(out.get("actions")):
            add("action", step, action.get("instruction"), action.get("effect") == "blocks_merge")
    # A criterion that a later check met is no longer open: only the last word on each counts.
    check = next((step for step in reversed(steps) if step["node"] == "verify"), None)
    for one in records(check and check["output"].get("criteria")):
        if one.get("result") != "met":
            add("criterion", check, "%s %s: %s" % (one.get("id"), one.get("result"), one.get("evidence")))
    if steps and steps[-1]["node"] != "finalize":
        said = [gap["text"] for gap in found.values()]
        for text in texts(steps[-1].get("missing_evidence")):
            if not any(text.split(": ", 1)[-1] in one for one in said):
                add("missing_evidence", steps[-1], text)
    return list(found.values())


def commands_of(data, session_id):
    """{command: whether its last call in this session succeeded}, from the sealed transcript. A call left running
    in the background says nothing about how it ended."""
    calls, ran = {}, {}
    for line in bytes(data).decode("utf-8", "replace").split("\n"):
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(row, dict) or row.get("sessionId") != session_id or row.get("isSidechain"):
            continue
        message = row.get("message")
        for part in records(message.get("content") if isinstance(message, dict) else None):
            given = part.get("input")
            if (row.get("type") == "assistant" and part.get("type") == "tool_use" and part.get("name") == "Bash"
                    and isinstance(given, dict) and isinstance(given.get("command"), str)
                    and not given.get("run_in_background")):
                calls[str(part.get("id"))] = given["command"].strip()
            elif row.get("type") == "user" and part.get("type") == "tool_result":
                command = calls.pop(str(part.get("tool_use_id")), None)
                if command is not None:
                    ran[command] = part.get("is_error") is not True
    return ran


def _title_key(title):
    return " ".join(re.findall(r"\w+", str(title).casefold()))


def assess(steps, answer, ci_files, changed, ran, known_titles, open_tasks, config, before=()):
    """What the last session's answer is worth. `ran` is `commands_of` its transcript, `changed` whether it changed
    tracked files of its copy, `ci_files` the CI files of the commit as the worker saw them, `known_titles` what is
    already listed or in hand for this repository, `open_tasks` the tasks it was shown, `before` the commands shown
    to fail on the base commit too."""
    words, limit = config["words"], config["gap_chars"]
    # `unready`: what still has to be done before a merge, and an agent could do. With any, the run is not finished.
    problems, unready, ci = [], [], []
    covered = set()
    for one in records(answer.get("ci")):
        command = str(one.get("command") or "").strip()
        result = one.get("result") if one.get("result") in RESULTS else "not_run"
        why = cut(one.get("why"), limit)
        covered.add(one.get("file"))
        if result == "passed" and (changed or ran.get(command) is not True):
            why = words["changed" if changed else "unbacked"]
            result = "not_run"
            problems.append("%s: %s" % (one_line(one.get("name"), 200), why))
        elif result == "failed" and command in before:
            why = cut(words["failed_before"] + (" " + why if why else ""), limit)
            result = BEFORE
        elif result == "not_run" and not why:
            why = words["no_reason"]
            problems.append("%s: %s" % (one_line(one.get("name"), 200), why))
        ci.append(dict(file=cut(one.get("file"), 300), name=one_line(one.get("name"), 200), command=cut(command, limit),
                       result=result, why=why))
    idle = [dict(file=cut(one.get("file"), 300), why=cut(one.get("why"), limit))
            for one in records(answer.get("ci_files_without_checks"))]
    covered.update(one["file"] for one in idle)
    for path in ci_files:
        if path not in covered:
            ci.append(dict(file=path, name=path, command="", result="not_run", why=words["not_looked_at"]))
            problems.append("%s: %s" % (path, words["not_looked_at"]))

    # GitHub runs the checks of a CI file before a merge. Without one, what was not run here is run by nobody.
    if not ci_files:
        unready += ["%s: %s" % (one["name"], one["why"]) for one in ci if one["result"] == "not_run"]
        if not ci and not idle:
            unready.append(words["no_suite"])

    gaps = gaps_of(steps, limit)
    said = {one.get("id"): one for one in records(answer.get("gaps"))}
    proposed = records(answer.get("follow_ups"))
    named = {gap for one in proposed for gap in texts(one.get("gaps"))}
    for gap in gaps:
        one = said.get(gap["id"], {})
        status, why = one.get("status"), cut(one.get("why"), limit)
        if gap.get("blocks"):
            # Somebody said that this comes first, so a word alone does not settle it.
            command = str(one.get("command") or "").strip()
            shown = command in before or (ran.get(command) is True and not changed)
            if not why or not (status == OWNER or status == "done" and shown):
                status, why = "unaccounted", ""
                unready.append("%s %s" % (words["comes_first"], one_line(gap["text"], 200)))
        elif status not in STATUSES or not why or (status == "follow_up" and gap["id"] not in named):
            status, why = "unaccounted", ""
            problems.append("%s %s: %s" % (gap["id"], words["unaccounted"], one_line(gap["text"], 200)))
        gap.update(status=status, why=why)

    # What was broken already is worth one task, whatever the session proposed.
    broken = [one for one in ci if one["result"] == BEFORE]
    if broken:
        names = ", ".join(sorted({one["name"] for one in broken}))
        proposed = [dict(title=words["broken_title"].format(names=names), kind="gap", reason=words["broken_reason"],
                         evidence="; ".join(one["command"] for one in broken), gaps=[])] + proposed

    kept, dropped = [], []
    taken = {_title_key(title) for title in known_titles}
    for one in proposed:
        title = one_line(one.get("title"), config["title_chars"])
        key = _title_key(title)
        if not key or not str(one.get("reason") or "").strip():
            dropped.append(dict(title=title, why=words["empty"]))
        elif key in taken:
            dropped.append(dict(title=title, why=words["repeats"]))
        elif len(kept) >= config["follow_ups_max"]:
            dropped.append(dict(title=title, why=words["too_many"]))
        else:
            taken.add(key)
            kept.append(dict(title=title, kind=one.get("kind") if one.get("kind") in FOLLOW_UP_KINDS else "gap",
                             reason=cut(one.get("reason"), limit), evidence=cut(one.get("evidence"), limit),
                             gaps=texts(one.get("gaps"))))

    offered, related = {task["ref"]: task for task in open_tasks}, {}
    for one in records(answer.get("related")):
        task = offered.get(one.get("ref"))
        if task and str(one.get("evidence") or "").strip():
            related[task["ref"]] = dict(ref=task["ref"], title=task["title"], revision=task["revision"],
                                        evidence=cut(one["evidence"], limit))
    return dict(ci=ci, ci_files_without_checks=idle, gaps=gaps, follow_ups=kept, dropped=dropped,
                related=list(related.values()), unready=unready,
                problems=problems + [one for one in unready if one not in problems])


def not_done(steps, reason, config):
    """The record of a last step that did not happen: nothing was run, and nothing was accounted for."""
    return dict(not_done=reason, ci=[], ci_files_without_checks=[], follow_ups=[], dropped=[], related=[], problems=[],
                gaps=[dict(gap, status="unaccounted", why="") for gap in gaps_of(steps, config["gap_chars"])])
