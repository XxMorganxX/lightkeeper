"""What a run is given of a task, and the digest of exactly that.

The digest (the task's `revision`) binds an approval to the text that was read. It covers what a run is given and
nothing else, so a task that was only moved, tagged or blocked is still the same task. The page can work it out too:
`lightkeeper/common/task_digest_cases.json` holds cases that both languages must answer alike.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List

from queue_service.errors import render_template

# What JavaScript's \s and trim() take for white space. Python's own set differs in both directions.
SPACE = "\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
_SPACES = re.compile("[" + SPACE + "]+")
# Evidence of any other trust is shown on the page and never given to a run.
GIVEN = ("owner", "observed")


def trim(text: str) -> str:
    return re.sub(r"\A[%s]+|[%s]+\Z" % (SPACE, SPACE), "", text)


def one_line(text: str) -> str:
    """A line break inside an item could pass for a new heading."""
    return trim(_SPACES.sub(" ", text))


def given_evidence(task: Dict[str, Any]) -> List[Dict[str, str]]:
    return [line for line in task["evidence"] if line["trust"] in GIVEN]


def revision(task: Dict[str, Any]) -> str:
    says = {"ref": task["ref"], "title": one_line(task["title"]), "outcome": trim(task["outcome"]), "why": trim(task["why"]),
            "done_when": [one_line(line) for line in task["done_when"]],
            "evidence": [[line["trust"], one_line(line["text"])] for line in given_evidence(task)]}
    parts = [task["repo"], task["base_branch"], says]
    if task["premise"]:
        premise = task["premise"]
        parts.append([premise["checked_sha"], [[place[name] for name in ("path", "line", "quote", "shows")]
                                               for place in premise["seen"]]])
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def order(task: Dict[str, Any], source_name: str, words: Dict[str, Any]) -> str:
    """The work order of the run, in Markdown. Its headings are config; every line of the task is held to its place."""
    sections = ["# " + one_line(task["title"])]
    for heading, text in (("outcome_heading", trim(task["outcome"])), ("why_heading", trim(task["why"]))):
        if text:
            sections.append("## %s\n%s" % (words[heading], text))
    if task["done_when"]:
        sections.append("## %s\n%s" % (words["done_when_heading"],
                                       "\n".join("- [ ] " + one_line(line) for line in task["done_when"])))
    by_trust: Dict[str, List[str]] = {}
    for line in given_evidence(task):
        by_trust.setdefault(line["trust"], []).append("  - " + one_line(line["text"]))
    if by_trust:
        said = {"source": source_name, "ref": task["ref"]}
        points = ["- %s\n%s" % (render_template(words["trust_labels"][trust], said), "\n".join(lines))
                  for trust, lines in by_trust.items()]
        sections.append("## %s\n%s\n%s" % (words["background_heading"], render_template(words["background_note"], said),
                                           "\n".join(points)))
    return "\n\n".join(sections)
